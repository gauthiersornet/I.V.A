#!/usr/bin/env python3
"""
Pont vers Microsoft 365 Copilot via Playwright (Edge à profil persistant).

Puisque l'API Graph n'expose PAS le chat Copilot en délégué (cf. nos tests
test_copilot_graph.py : /copilot/retrieval demande Sites.Read.All, la Chat API
n'est pas disponible sans app déclarée + consentement admin), on pilote l'UI
web https://m365.cloud.microsoft/chat comme le ferait un humain — même principe
que ton RPA Selenium @GIRH, mais sur l'interface Microsoft.

Expose CopilotEdgeLLM avec la MÊME interface que ClaudeLLM/FakeLLM de
voice_agent.py :  stream(user_text) -> Iterator[str] (phrases),  interrupt(),
close(). Il se branche donc dans le pipeline vocal sans rien changer d'autre.

Auth : profil Edge dédié. Au 1er lancement (mode HEADED, fenêtre visible), tu
te connectes à la main (login + MFA) ; le cookie de session est réutilisé
ensuite, y compris en headless, tant qu'il tient (~heures/jours selon le tenant).

⚠️  PROTOTYPE : l'UI Copilot est obfusquée (classes Fluent aléatoires) et change
    régulièrement. Les sélecteurs sont donc PARAMÉTRABLES et calibrables à chaud.
    Utilise le mode standalone pour les régler avant de câbler dans le vocal :

        python copilot_playwright.py --headed "Bonjour, présente-toi."
        python copilot_playwright.py --probe            # aide au réglage des sélecteurs

Prérequis :
    pip install playwright
    playwright install msedge        # ou : --channel chrome / chromium
"""

import argparse
import logging
import re
import sys
import time
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger("copilot_playwright")

ROOT = Path(__file__).parent
DEFAULT_URL = "https://m365.cloud.microsoft/chat"
DEFAULT_PROFILE = str(ROOT / "edge_profile_copilot")

# Instruction de style « lu à voix haute » préfixée à chaque message (comme les
# SPEECH_RULES de ClaudeLLM). Copilot n'accepte pas de system prompt via l'UI,
# donc on la glisse en tête de requête. Désactivable (preamble="").
DEFAULT_PREAMBLE = (
    "Réponds en français, en phrases courtes et naturelles à lire à voix haute, "
    "sans markdown, sans listes à puces, sans URL ni section Sources. "
)

_SENTINEL = object()   # marque la fin d'un flux de phrases dans la queue stream()


def _print_disclaimer():
    """Avertissement affiché au démarrage du backend Copilot."""
    rule = "─" * 72
    banner = "\n".join((
        "",
        rule,
        "⚠️  AVERTISSEMENT — BACKEND COPILOT EXPÉRIMENTAL",
        rule,
        "Ce mode pilote l'interface web Microsoft 365 Copilot par automation de",
        "navigateur (Playwright/Edge). Cet usage n'est PAS officiellement approuvé",
        "ni supporté par Microsoft 365.",
        "",
        "  • Fonctionnalité expérimentale, susceptible de bugs et de casser à",
        "    chaque évolution de l'interface Copilot.",
        "  • Usage à tes propres risques ; vérifie qu'il respecte les règles",
        "    d'usage de ton organisation.",
        "  • À réserver à un test personnel / faible volume ; ne pas déployer en",
        "    production sans validation (DSI / conformité).",
        rule,
        "",
    ))
    logger.warning(banner)

# Bruit d'UI capté par le diff quand aucun response_selector n'est calibré :
# placeholder de saisie, disclaimer, invites suggérées. Filtre de secours en
# attendant --probe → --copilot-response-selector (qui, lui, élimine tout ça).
_UI_NOISE = (
    "message copilot",
    "il est possible que le contenu généré",
    "ai-generated content may be incorrect",
    "le contenu généré par l’ia",
    "le contenu généré par l'ia",
)


class CopilotEdgeLLM:
    SENTENCE_END = ".!?…:\n"

    def __init__(self,
                 url: str = DEFAULT_URL,
                 profile_dir: str = DEFAULT_PROFILE,
                 headless: bool = True,
                 channel: str = "msedge",
                 account: Optional[str] = None,     # email à pré-sélectionner au login
                 preamble: str = DEFAULT_PREAMBLE,
                 resume_text: Optional[str] = None, # conversation précédente (--resume)
                 input_selector: Optional[str] = None,
                 response_selector: Optional[str] = None,
                 log_selector: str = "main",
                 stop_selector: Optional[str] = None,
                 send_key: str = "Enter",
                 poll_interval: float = 0.25,
                 stable_polls: int = 8,
                 answer_timeout: float = 120.0,
                 login_timeout: float = 300.0,
                 silent_timeout: float = 25.0):
        import queue as _queue
        import threading

        self.url = url
        self.account = account
        self.preamble = preamble or ""
        self.resume_text = resume_text or ""
        self.input_selector = input_selector
        self.response_selector = response_selector   # None => sélecteur auto ci-dessous
        # Sélecteur par défaut : le CONTENU de la réponse Copilot porte le
        # data-testid stable « markdown-reply » (les classes Fluent, elles, sont
        # obfusquées/instables). On lit son innerText propre (les <p> de la
        # réponse) → pas de diff, pas d'écho de TON message, pas de placeholder,
        # pas de disclaimer ni de suggestions. .last = la réponse la plus récente.
        self._auto_selector = '[data-testid="markdown-reply"]'
        self.log_selector = log_selector
        self.stop_selector = stop_selector
        self.send_key = send_key
        self.poll_interval = poll_interval
        self.stable_polls = stable_polls
        self.answer_timeout = answer_timeout
        self.silent_timeout = silent_timeout   # attente max du login headless silencieux
        self.first_bubble_timeout = 15.0       # attente max de la 1ère bulle avant d'abandonner
        self._stop = False
        self._primed = False   # le préambule de style n'est envoyé qu'au 1er tour
        self._pending_files = []           # fichiers à joindre au prochain message
        self._files_lock = threading.Lock()  # queue_files (thread clavier) vs worker
        # Downloads : fichiers produits par Copilot, catchés → workspace local.
        self._downloads_dir = ROOT / "copilot_files" / "out"
        self._received = []                # chemins reçus (drainés par pop_received_files)
        self._recv_lock = threading.Lock()
        self._profile_dir = str(profile_dir)
        self._channel = channel
        self._login_timeout = login_timeout
        self._headless_wanted = headless

        _print_disclaimer()

        # Playwright (API sync) est lié au thread qui crée le navigateur. On
        # confine donc TOUTES les opérations Playwright à un thread WORKER dédié,
        # et stream() dialogue avec lui par queues (comme ClaudeLLM avec son
        # event loop). Sinon : « greenlet: Cannot switch to a different thread ».
        self._cmd_q: "_queue.Queue" = _queue.Queue()
        self._ready = threading.Event()
        self._init_error: Optional[Exception] = None
        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()
        self._ready.wait()                      # bloque jusqu'à connexion (ou échec)
        if self._init_error:
            raise self._init_error

    # ---- thread worker : propriétaire exclusif de Playwright ----
    def _worker_loop(self):
        from playwright.sync_api import sync_playwright
        try:
            Path(self._profile_dir).mkdir(parents=True, exist_ok=True)
            self._pw = sync_playwright().start()
            self._connect(self._headless_wanted)
        except Exception as e:
            self._init_error = e
            self._ready.set()
            return
        self._ready.set()

        # Boucle de commandes. interrupt() ne passe PAS par ici (il pose juste un
        # flag booléen, thread-safe) pour pouvoir couper pendant un _do_stream.
        while True:
            cmd = self._cmd_q.get()
            if cmd is None:
                break
            kind, payload, out_q = cmd
            if kind == "stream":
                try:
                    self._do_stream(payload, out_q)
                except Exception as e:
                    logger.error(f"❌ Copilot stream : {e}")
                finally:
                    out_q.put(_SENTINEL)
            elif kind == "probe":
                try:
                    _probe(self._page)
                except Exception as e:
                    logger.error(f"❌ probe : {e}")
                finally:
                    out_q.put(_SENTINEL)
        # Teardown tolérant : à l'arrêt (Ctrl+C), le driver Playwright reçoit le
        # signal en même temps et peut déjà être coupé → on avale l'erreur.
        try:
            self._ctx.close()
        except Exception:
            pass
        try:
            self._pw.stop()
        except Exception:
            pass

    def _connect(self, headless: bool):
        """Lance Edge + login (silencieux headless, fenêtre en dernier recours).
        Exécuté SUR LE THREAD WORKER uniquement."""
        self._launch(headless)
        self._page.goto(self.url, wait_until="domcontentloaded")

        if not headless:
            if self._wait_for_input(self._login_timeout):
                logger.info("✅ Copilot prêt (session active).")
                return
            raise RuntimeError("Connexion non terminée dans la fenêtre Edge.")

        # HEADLESS : tentative silencieuse (compte pré-sélectionné + Windows SSO).
        if self._wait_for_input(self.silent_timeout):
            logger.info("✅ Copilot prêt (headless, session active).")
            return

        # Interaction requise : on réaffiche la fenêtre Edge (relance headed).
        logger.warning("🔓 Connexion interactive requise → réaffichage de la fenêtre Edge…")
        self._relaunch(headless=False)
        self._page.goto(self.url, wait_until="domcontentloaded")
        if not self._wait_for_input(self._login_timeout):
            raise RuntimeError("Connexion non terminée dans la fenêtre Edge.")
        logger.info("✅ Connecté (cookie mémorisé).")

        # On avait demandé le headless : on y retourne, la session existe.
        logger.info("🙈 Retour en mode headless…")
        self._relaunch(headless=True)
        self._page.goto(self.url, wait_until="domcontentloaded")
        if self._wait_for_input(self.silent_timeout):
            logger.info("✅ Copilot prêt (headless, session active).")
            return
        logger.warning("Le headless n'a pas repris la session → on reste en fenêtre visible.")
        self._relaunch(headless=False)
        self._page.goto(self.url, wait_until="domcontentloaded")
        if not self._wait_for_input(self._login_timeout):
            raise RuntimeError("Session Copilot indisponible.")

    # ---- (re)lancement du navigateur (headless <-> visible via le profil) ----
    def _launch(self, headless: bool):
        self._headless = headless
        logger.info(f"🌐 Edge {'headless' if headless else 'visible'} — profil : {self._profile_dir}")
        args = ["--disable-blink-features=AutomationControlled"]
        if headless:
            # Un contexte persistant avec un channel réel (msedge/chrome) ne passe
            # pas toujours TOTALEMENT en headless sous Windows → une fenêtre
            # « fantôme » peut apparaître. On la pousse hors écran + taille 1×1 :
            # inoffensif si le vrai headless marche, invisible sinon.
            args += ["--window-position=-32000,-32000", "--window-size=1,1"]
        self._ctx = self._pw.chromium.launch_persistent_context(
            user_data_dir=self._profile_dir,
            channel=self._channel,
            headless=headless,
            args=args,
            viewport={"width": 1400, "height": 900},
        )
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        # Catch des fichiers produits par Copilot → workspace local.
        self._page.on("download", self._on_download)

    def _on_download(self, download):
        """Copilot a généré un fichier téléchargeable → on le sauve en local."""
        try:
            self._downloads_dir.mkdir(parents=True, exist_ok=True)
            name = download.suggested_filename or "copilot_download"
            target = self._downloads_dir / f"{time.strftime('%H%M%S')}_{name}"
            download.save_as(str(target))
            with self._recv_lock:
                self._received.append(str(target))
            logger.info(f"📥 Fichier reçu de Copilot → {target}")
        except Exception as e:
            logger.error(f"❌ Téléchargement Copilot échoué : {e}")

    def pop_received_files(self):
        """Retourne et vide la liste des fichiers reçus depuis le dernier appel."""
        with self._recv_lock:
            files, self._received = self._received, []
            return files

    def _relaunch(self, headless: bool):
        """Ferme le contexte courant et le rouvre dans l'autre mode (même profil,
        donc mêmes cookies : bascule headless<->visible « à chaud » côté usage)."""
        try:
            self._ctx.close()
        except Exception:
            pass
        self._launch(headless)

    # ---- localisation des éléments (robuste, plusieurs stratégies) ----
    def _input(self):
        if self.input_selector:
            return self._page.locator(self.input_selector).last
        # L'éditeur Copilot est un contenteditable (Fluent EditorInput).
        ce = self._page.locator('[contenteditable="true"]')
        if ce.count() > 0:
            return ce.last
        return self._page.get_by_role("textbox").last

    # Domaines où l'utilisateur se connecte (pas encore sur Copilot) : tant qu'on
    # y est, un champ « textbox » est un champ de LOGIN, pas la saisie Copilot.
    _AUTH_HOSTS = ("login.microsoftonline.com", "login.live.com",
                   "login.microsoft.com", "msauth", "adfs")

    def _on_auth_page(self) -> bool:
        url = (self._page.url or "").lower()
        return any(h in url for h in self._AUTH_HOSTS)

    def _advance_login(self):
        """Sur les pages d'auth : pré-sélectionne le compte configuré et coche
        « rester connecté » (prolonge la session → meilleur headless ensuite).

        Le MFA lui-même reste manuel (non automatisable par design)."""
        # 1. Sélecteur de compte : clique la tuile portant l'email configuré.
        if self.account:
            try:
                tile = self._page.get_by_text(self.account, exact=False).first
                if tile.count() > 0 and tile.is_visible():
                    tile.click(timeout=1000)
                    logger.info(f"👤 Compte pré-sélectionné : {self.account}")
                    return
            except Exception:
                pass
        # 2. « Rester connecté ? » → Oui (prolonge la persistance de session).
        for label in ("Oui", "Yes"):
            try:
                btn = self._page.get_by_role("button", name=label)
                if btn.count() > 0 and btn.is_visible():
                    btn.click(timeout=1000)
                    return
            except Exception:
                pass

    def _wait_for_input(self, timeout_s: float) -> bool:
        deadline = time.time() + timeout_s
        logged_hint = False
        while time.time() < deadline:
            try:
                if self._on_auth_page():
                    self._advance_login()
                    if not logged_hint:
                        if self._headless:
                            logger.info("🔐 Connexion Microsoft — tentative silencieuse "
                                        "(compte pré-sélectionné / Windows SSO)…")
                        else:
                            hint = "complète le MFA" if self.account else "choisis ton compte et complète le MFA"
                            logger.info(f"🔐 Page de connexion Microsoft : {hint} dans la fenêtre Edge…")
                        logged_hint = True
                elif self._input().count() > 0 and self._input().is_visible():
                    return True     # revenu sur Copilot ET saisie visible
            except Exception:
                pass
            self._page.wait_for_timeout(500)
        return False

    def _last_reply_text(self) -> str:
        """innerText de la DERNIÈRE bulle de réponse Copilot (markdown-reply)."""
        sel = self.response_selector or self._auto_selector
        try:
            loc = self._page.locator(sel)
            if loc.count() == 0:
                return ""
            return (loc.last.inner_text(timeout=1000) or "").strip()
        except Exception:
            return ""

    def _answer_text(self, prev_reply: str) -> str:
        """Texte de la NOUVELLE réponse Copilot depuis l'envoi.

        Détection par CHANGEMENT DE TEXTE (et non par comptage d'éléments, trop
        fragile avec les barge-ins rapides : le compteur ratait des tours et on
        abandonnait à tort alors que Copilot avait répondu). Tant que la dernière
        bulle est identique au texte d'AVANT l'envoi, on renvoie "" (pas encore
        de nouvelle réponse) ; dès qu'elle diffère, c'est la réponse courante.
        """
        cur = self._last_reply_text()
        return cur if (cur and cur != prev_reply) else ""

    # ---- interface LLM (identique à ClaudeLLM) : générateur SYNCHRONE de phrases ----
    def stream(self, user_text: str) -> Iterator[str]:
        """Thread-safe : poste la requête au worker et rend les phrases via queue.

        Peut donc être itéré depuis N'IMPORTE quel thread (ex. synth_producer),
        alors que Playwright ne tourne, lui, que sur le thread worker.
        """
        import queue as _queue
        out_q: "_queue.Queue" = _queue.Queue()
        self._cmd_q.put(("stream", user_text, out_q))
        while True:
            item = out_q.get()
            if item is _SENTINEL:
                break
            yield item

    # Bouton « Arrêter la génération » (le bouton d'envoi bascule en stop pendant
    # que Copilot répond). Le bouton contient un div .fai-SendButton__stopBackground
    # (classe fai- STABLE). On vise le bouton parent (cliquable), div en repli.
    _STOP_CANDIDATES = (
        'button:has(.fai-SendButton__stopBackground)',
        '.fai-SendButton__stopBackground',
        'button[aria-label*="Arrêter" i]',
        'button[aria-label*="Stop" i]',
        '[data-testid*="stop" i]',
    )

    def _is_generating(self) -> bool:
        """True si Copilot est en train de répondre (bouton stop présent)."""
        try:
            return self._page.locator(".fai-SendButton__stopBackground").count() > 0
        except Exception:
            return False

    def _stop_generation(self) -> bool:
        """Clique le bouton stop de Copilot s'il est présent (worker thread).
        Libère l'UI pour que le message suivant puisse partir tout de suite."""
        sels = [self.stop_selector] if self.stop_selector else list(self._STOP_CANDIDATES)
        for s in sels:
            try:
                btn = self._page.locator(s).last
                if btn.count() > 0 and btn.is_visible():
                    btn.click(timeout=800)
                    self._page.wait_for_timeout(200)
                    return True
            except Exception:
                pass
        return False

    def _do_stream(self, user_text: str, out_q):
        """Exécuté SUR LE THREAD WORKER : pilote l'UI et pousse les phrases."""
        self._stop = False
        # Si Copilot génère encore (barge-in précédent : on avait juste cessé de
        # LIRE, pas de générer), on l'arrête d'abord — sinon l'UI est occupée et
        # le nouveau message ne part pas → attente vaine jusqu'au timeout.
        self._stop_generation()
        # Fichiers en attente (touche F) → joints AVANT l'envoi du message.
        with self._files_lock:
            files, self._pending_files = self._pending_files, []
        if files:
            self._attach_files(files)
        # Amorçage envoyé au PREMIER tour seulement (session Copilot persistante,
        # le contexte reste ensuite) : préambule de style + éventuelle reprise de
        # la conversation précédente (--resume). Les tours suivants sont propres.
        if not self._primed:
            prime = self.preamble
            if self.resume_text:
                prime += (
                    "Voici notre conversation PRÉCÉDENTE ; reprends-la naturellement "
                    "là où elle s'était arrêtée, sans la répéter.\n\n"
                    + self.resume_text + "\n\n---\n\n"
                )
            msg = prime + user_text
            self._primed = True
        else:
            msg = user_text
        logger.info(f"🤖 Copilot reçoit : « {user_text} »")

        inp = self._input()
        inp.click()
        try:                                  # vider un éventuel reliquat
            self._page.keyboard.press("Control+A")
            self._page.keyboard.press("Delete")
        except Exception:
            pass
        # Texte de la dernière réponse AVANT l'envoi : la nouvelle réponse sera
        # celle qui en diffère (détection par changement de texte, robuste).
        prev_reply = self._last_reply_text()
        # insert_text : injecte tout le texte d'un coup (comme un collage) via
        # CDP, en déclenchant les événements input attendus par l'éditeur React.
        # Instantané, et SANS toucher au presse-papier de l'utilisateur.
        self._page.keyboard.insert_text(msg)
        self._page.keyboard.press(self.send_key)

        emitted = 0
        stable = 0
        ans = ""
        sent_at = time.time()
        deadline = sent_at + self.answer_timeout
        while time.time() < deadline and not self._stop:
            self._page.wait_for_timeout(int(self.poll_interval * 1000))
            new = self._answer_text(prev_reply)
            if not new:
                # Aucune bulle nouvelle. Si le bouton stop est là, Copilot génère
                # (peut être long sur une recherche web) → on patiente. Sinon on
                # borne l'attente pour ne JAMAIS rester bloqué (envoi ignoré…).
                if not self._is_generating() and time.time() - sent_at > self.first_bubble_timeout:
                    logger.warning("⏱️  Pas de réponse Copilot (UI occupée ?) → on abandonne ce tour.")
                    break
                continue
            if new == ans:
                stable += 1
                if ans and stable >= self.stable_polls:
                    break                     # texte figé => réponse terminée
                continue
            stable = 0
            ans = new
            while True:                        # émet les phrases nouvellement complètes
                idx = self._sentence_boundary(ans[emitted:])
                if idx is None:
                    break
                sentence = self._clean_for_speech(ans[emitted:emitted + idx + 1])
                emitted += idx + 1
                if sentence and not self._is_ui_noise(sentence):
                    out_q.put(sentence)

        if self._stop:
            # Barge-in : on a cessé de lire → on arrête AUSSI la génération côté
            # Copilot pour libérer l'UI (sinon le prochain message reste coincé).
            self._stop_generation()
        else:
            tail = self._clean_for_speech(ans[emitted:])
            if tail and not self._is_ui_noise(tail):
                out_q.put(tail)

    @staticmethod
    def _is_ui_noise(sentence: str) -> bool:
        low = sentence.lower()
        return any(pat in low for pat in _UI_NOISE)

    def probe(self):
        """Dump les sélecteurs candidats (exécuté sur le worker Playwright)."""
        import queue as _queue
        out_q: "_queue.Queue" = _queue.Queue()
        self._cmd_q.put(("probe", None, out_q))
        while out_q.get() is not _SENTINEL:
            pass

    def queue_files(self, paths):
        """Met des fichiers en attente ; ils seront joints au PROCHAIN message.
        Appelé depuis le thread clavier (VoiceAgent) → protégé par un lock."""
        with self._files_lock:
            self._pending_files.extend(paths)

    def _attach_files(self, paths):
        """Joint des fichiers à la conversation Copilot (worker thread).

        On remplit directement l'<input type=file> (fonctionne même caché) :
        pas besoin de connaître le sélecteur exact du bouton « + », et Playwright
        n'a pas à piloter de dialogue OS.
        """
        try:
            inp = self._page.locator('input[type="file"]').last
            inp.set_input_files(paths, timeout=5000)
            self._page.wait_for_timeout(1500)   # laisse l'upload se faire
            names = ", ".join(Path(p).name for p in paths)
            logger.info(f"📎 {len(paths)} fichier(s) joint(s) : {names}")
        except Exception as e:
            logger.error(f"❌ Attachement fichier échoué ({e}). Le message part sans pièce jointe.")

    def interrupt(self):
        """Barge-in : simple flag booléen (thread-safe), lu par la boucle de
        _do_stream sur le worker. On NE fait PAS d'appel Playwright ici (autre
        thread) : on cesse juste de consommer la réponse."""
        self._stop = True

    def close(self):
        self._cmd_q.put(None)                 # demande l'arrêt du worker
        self._worker.join(timeout=10)

    @classmethod
    def _sentence_boundary(cls, s: str):
        for i, ch in enumerate(s):
            if ch in cls.SENTENCE_END:
                return i
        return None

    @staticmethod
    def _clean_for_speech(s: str) -> str:
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)   # [texte](url) -> texte
        s = re.sub(r"https?://\S+", "", s)               # URL nues
        s = re.sub(r"`+", "", s)
        s = re.sub(r"[*#_]{1,3}", "", s)
        s = re.sub(r"\s{2,}", " ", s)
        return s.strip()


# ----------------------------------------------------------------------------
# Mode standalone : calibrer les sélecteurs et tester le pont sans le vocal
# ----------------------------------------------------------------------------
def _probe(page):
    """Dump les gros blocs de texte + zones de saisie pour trouver les sélecteurs."""
    print("\n=== ZONES DE SAISIE candidates ===")
    for sel in ('[contenteditable="true"]', '[role="textbox"]', "textarea"):
        try:
            print(f"  {sel} : {page.locator(sel).count()} trouvé(s)")
        except Exception as e:
            print(f"  {sel} : erreur {e}")
    print("\n=== plus gros blocs de texte (candidats réponse) ===")
    js = """() => {
        const out = [];
        document.querySelectorAll('div,article,section,li').forEach(el => {
            const t = (el.innerText||'').trim();
            if (t.length > 40 && el.children.length < 25) {
                out.push({len: t.length, tag: el.tagName,
                          testid: el.getAttribute('data-testid'),
                          tid: el.getAttribute('data-tid'),
                          role: el.getAttribute('role'),
                          cls: (el.className||'').toString().slice(0,60),
                          text: t.slice(0,70)});
            }
        });
        return out.sort((a,b)=>b.len-a.len).slice(0,12);
    }"""
    for b in page.evaluate(js):
        print(f"  [{b['len']:>5}] <{b['tag']} testid={b['testid']} tid={b['tid']} "
              f"role={b['role']} class='{b['cls']}'>  {b['text']!r}")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
                        datefmt="%H:%M:%S")
    p = argparse.ArgumentParser(description="Pont Copilot via Playwright (test standalone)")
    p.add_argument("prompt", nargs="?", default="Bonjour, présente-toi en une phrase.")
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--profile", default=DEFAULT_PROFILE)
    p.add_argument("--headed", action="store_true",
                   help="Fenêtre visible (obligatoire au 1er lancement pour login + MFA)")
    p.add_argument("--channel", default="msedge", choices=["msedge", "chrome", "chromium"])
    p.add_argument("--account", help="Email du compte à pré-sélectionner au login (ex: PNex0000@chr-orleans.fr)")
    p.add_argument("--probe", action="store_true",
                   help="Ouvre la page, attend login, dump les sélecteurs candidats et quitte")
    p.add_argument("--input-selector")
    p.add_argument("--response-selector")
    p.add_argument("--no-preamble", action="store_true")
    args = p.parse_args()

    if args.probe:
        args.headed = True

    llm = CopilotEdgeLLM(
        url=args.url, profile_dir=args.profile, headless=not args.headed,
        channel=args.channel, account=args.account,
        preamble="" if args.no_preamble else DEFAULT_PREAMBLE,
        input_selector=args.input_selector, response_selector=args.response_selector,
    )
    try:
        if args.probe:
            llm.probe()
            return
        print(f"\n>>> {args.prompt}\n")
        for sentence in llm.stream(args.prompt):
            print("🔊", sentence)
        print("\n--- fin de réponse ---")
    finally:
        llm.close()


if __name__ == "__main__":
    main()
