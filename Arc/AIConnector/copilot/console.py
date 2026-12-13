#!/usr/bin/env python3
"""Les GESTES dans la console Copilot — la seule partie qui touche Edge.

Elle est séparée du connecteur pour une raison précise : **ces gestes ne se
prouvent qu'en séance réelle**, contre une page qui change sans prévenir, alors
que la logique du connecteur — le protocole, le débit, le verrou de la session
sans trace — se prouve au banc en une seconde. Les mêler ferait qu'aucun des
deux ne s'éprouve.

Deux lois de Playwright, apprises à leurs dépens :

  • **l'API synchrone est liée au fil qui l'a créée.** L'appeler depuis le fil
    d'interface ne rend pas un résultat faux : elle LÈVE. D'où le fil de
    travail unique, et une file de commandes pour lui parler ;
  • **un état Fluent s'applique APRÈS son cycle de rendu.** Relire l'attribut
    juste après le clic voit encore l'ancienne valeur, et l'on rebascule un
    bouton qu'on venait d'allumer. On relocalise et l'on attend.

Tout ce qui dépend de la page — les sélecteurs, les libellés — est ICI, dans
des tables. La console changera ; ce fichier changera avec elle, et rien
d'autre.
"""

from __future__ import annotations

import base64
import logging
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("mod.ai.copilot.console")

# Ce qui dépend de la page. À recalibrer quand elle change — et nulle part
# ailleurs.
# RELEVÉ SUR LA VRAIE PAGE (m365.cloud.microsoft/chat/, session ouverte, le
# 10 août 2026). La zone de saisie est un **SPAN** :
#
#   span#m365-chat-editor-target-element[role="textbox"]
#        [aria-label="Message Copilot"][contenteditable="true"]
#
# D'où l'échec des trois sélecteurs d'avant, tous les trois à zéro :
# `textarea[data-testid="chat-input"]`, `div[contenteditable="true"]` et
# `textarea`. On cherchait la bonne chose sous la mauvaise balise, et le
# message — « aucune zone de saisie trouvée » — se lisait comme une panne de
# connexion alors que la page était la bonne.
#
# L'id d'abord, le rôle ensuite : `role="textbox"` survivrait à un changement
# d'identifiant, et l'inverse est vrai aussi. Les anciens restent en dernier —
# ils ne coûtent rien et couvrent un retour en arrière de la page.
SAISIE = ('#m365-chat-editor-target-element',
          '[role="textbox"][contenteditable="true"]',
          'span[contenteditable="true"]',
          'div[contenteditable="true"]',
          'textarea[data-testid="chat-input"]', 'textarea')

# Le CONTENU d'une réponse porte le `data-testid` stable « markdown-reply » —
# les classes Fluent, elles, sont obfusquées et changent à chaque déploiement.
# On lit son texte propre : pas d'écho de notre propre message, pas de
# marque-page, pas de phrase de non-responsabilité, pas de suggestions.
REPONSE = ('[data-testid="markdown-reply"]',
           '[data-testid="chat-message-assistant"]',
           '[data-content="ai-message"]', 'div[role="article"]')
ENVOYER = ("Envoyer", "Send", "Envoyer le message", "Send message")
TEMPORAIRE = ("Conversation temporaire", "Temporary chat", "Chat temporaire")
FICHIER = 'input[type="file"]'
PASTILLE = '[data-testid="attachment"], [aria-label*="ièce jointe"]'

# ============================================================================
# LE SÉLECTEUR DE COMPTE MICROSOFT — repris de l'archive, mesures comprises
# ============================================================================
# Sans compte réglé, la console reste plantée sur « Choisir un compte » : pas de
# zone de saisie, pas de bouton de conversation temporaire, donc canal désarmé.
# Et comme elle tourne invisible, rien ne le dit — on lit « la page a peut-être
# changé » et l'on part recalibrer des sélecteurs pour une page qui demandait
# seulement qui l'on est.
#
# L'archive posait la question DANS L'APPLICATION plutôt que de jeter une
# fenêtre Edge à la figure de l'utilisateur, et retenait la réponse.

# Les domaines où l'on se CONNECTE. Tant qu'on y est, un champ de saisie est un
# champ de login, jamais la saisie de Copilot.
AUTH_HOTES = ("login.microsoftonline.com", "login.live.com",
              "login.microsoft.com", "msauth", "adfs")

# Motif d'adresse volontairement LARGE : on ne cherche pas à valider un
# courriel, seulement à repérer ce qui en a la forme dans une page qu'on ne
# contrôle pas et dont le balisage change sans prévenir.
RE_COURRIEL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

# RELEVÉ SUR LA VRAIE PAGE (login.microsoftonline.com, « Choisir un compte »,
# deux comptes professionnels). Par ordre de précision ; le premier qui donne
# quelque chose gagne, et le dernier recours est le texte entier de la page
# passé au motif d'adresse.
#
#   • `[data-test-id*="@"]` — LE bon. Exactement une entrée par compte, et rien
#     d'autre : la tuile « Utiliser un autre compte » n'a pas d'attribut ;
#   • `#tilesHolder [role="button"]` et `.table` ramènent la même chose PLUS
#     « Utiliser un autre compte » — sans conséquence, ce libellé ne contient
#     pas d'adresse et le motif l'écarte ;
#   • `.tile-container` est l'enveloppe, sans rôle.
#
# Mesuré aussi : ce ne sont PAS des `<button>`. La page n'en contient aucun —
# ce sont des `div[role="button"]`. Chercher par rôle ou par balise n'aurait
# rien trouvé.
TUILES_COMPTE = ('[data-test-id*="@"]', '#tilesHolder [role="button"]',
                 '#tilesHolder .table', '.tile-container')

# Le JS qui colle une image SANS fichier ni presse-papier. C'est la voie que
# l'archive a trouvée, et sa vertu tient en deux points : aucun fichier n'est
# écrit sur le disque, et le presse-papier du POSTE reste intact — sans quoi
# l'agent écraserait ce que l'utilisateur venait de copier.
JS_COLLER = """
([b64, nom, mime]) => {
  const cible = document.querySelector('textarea, div[contenteditable="true"]');
  if (!cible) return "aucune zone de saisie";
  const bin = atob(b64);
  const octets = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) octets[i] = bin.charCodeAt(i);
  const fichier = new File([octets], nom, {type: mime});
  const dt = new DataTransfer();
  dt.items.add(fichier);
  cible.focus();
  cible.dispatchEvent(new ClipboardEvent('paste',
      {clipboardData: dt, bubbles: true, cancelable: true}));
  return "";
}
"""

_SENTINELLE = object()


class Console:
    """Un fil de travail qui possède Playwright, et une file pour lui parler.

    Rien d'autre ne touche la page. `sur(geste)` dépose un travail et attend
    son résultat — l'attente est bornée, parce qu'une page qui ne répond plus
    ne doit pas pendre l'appelant (invariant 10).
    """

    def __init__(self, *, profil: Path, compte: str = "", visible: bool = False,
                 journal: Optional[logging.Logger] = None):
        self.profil = Path(profil)
        self.compte = compte
        self.visible = visible
        self.journal = journal or logger
        self._travaux: "queue.Queue" = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._prete = threading.Event()
        self._motif = ""
        self.page = None

    # ------------------------------------------------------------------
    def ouvrir(self, delai: float = 90.0) -> tuple[bool, str]:
        """Lance le fil, ouvre Edge. Rend (ok, motif)."""
        if self._fil is not None:
            return True, "déjà ouverte"
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()
        if not self._prete.wait(delai):
            return False, "la console n'a pas répondu à temps"
        return (not self._motif), self._motif or "console ouverte"

    def _boucle(self) -> None:
        """LE fil qui possède Playwright. Tout passe par lui."""
        pw = navigateur = None
        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
            self.profil.mkdir(parents=True, exist_ok=True)
            navigateur = pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profil), channel="msedge",
                headless=not self.visible,
                args=["--disable-blink-features=AutomationControlled"])
            self.page = (navigateur.pages[0] if navigateur.pages
                         else navigateur.new_page())
            self.page.goto("https://m365.cloud.microsoft/chat/",
                           wait_until="domcontentloaded", timeout=60000)
        except Exception as e:                                # noqa: BLE001
            self._motif = f"Edge n'a pas pu s'ouvrir : {e}"
            self.journal.warning("🌐 %s", self._motif)
            self._prete.set()
            return
        self._prete.set()

        while True:
            travail, sortie = self._travaux.get()
            if travail is _SENTINELLE:
                break
            try:
                sortie.put((True, travail(self.page)))
            except Exception as e:                            # noqa: BLE001
                sortie.put((False, e))
        for quoi in (navigateur, pw):
            try:
                (quoi.close if hasattr(quoi, "close") else quoi.stop)()
            except Exception:                                 # noqa: BLE001
                pass

    def sur(self, geste: Callable, delai: float = 30.0) -> Any:
        """Exécute `geste(page)` SUR LE FIL de la console, et rend son résultat.

        L'API synchrone de Playwright est liée au fil qui l'a créée : appeler
        depuis ailleurs LÈVE. C'est la raison d'être de cette file.
        """
        if self._fil is None or not self._fil.is_alive():
            raise RuntimeError("la console n'est pas ouverte")
        sortie: "queue.Queue" = queue.Queue()
        self._travaux.put((geste, sortie))
        try:
            ok, valeur = sortie.get(timeout=delai)
        except queue.Empty:
            raise TimeoutError(f"la console n'a pas répondu en {delai:.0f} s")
        if not ok:
            raise valeur
        return valeur

    def fermer(self) -> None:
        if self._fil is None:
            return
        self._travaux.put((_SENTINELLE, None))
        self._fil.join(10)
        self._fil = None

    # ------------------------------------------------------------------
    # Les gestes. Chacun est une fonction de `page` — jamais d'état caché.
    # ------------------------------------------------------------------
    def conversation_temporaire(self, actif: bool = True) -> tuple[bool, str]:
        """Bascule le mode « conversation temporaire ». **Échoue bruyamment.**

        C'est la garantie qui compte le plus sur un poste hospitalier : sans
        elle, chaque presse-papier remonté et chaque capture restent dans
        l'historique M365 — des mois plus tard, dans une conversation que
        personne ne relira mais que tout le monde peut rouvrir.

        Si le bouton est introuvable, on REFUSE plutôt que de laisser croire.
        Un utilisateur qui croit la session éphémère envoie des données qu'il
        n'aurait pas envoyées.
        """
        def geste(page):
            for libelle in TEMPORAIRE:
                boutons = page.locator(f'[aria-label="{libelle}"]')
                if boutons.count() == 0:
                    continue
                el = boutons.first
                etat = _etat(el)
                if etat is actif:
                    return True, f"« {libelle} » déjà {'activée' if actif else 'éteinte'}"
                el.click()
                # Fluent applique l'état APRÈS son cycle de rendu : relire tout
                # de suite verrait encore l'ancienne valeur, et l'on
                # rebasculerait un bouton qu'on venait d'allumer.
                fin = time.time() + 3.0
                while time.time() < fin:
                    page.wait_for_timeout(150)
                    frais = page.locator(f'[aria-label="{libelle}"]')
                    if frais.count() and _etat(frais.first) is actif:
                        return True, f"« {libelle} » basculée"
                return False, (f"« {libelle} » n'a pas changé d'état en 3 s")
            return False, ("aucun bouton de conversation temporaire trouvé — "
                           + _ou_suis_je(page))
        return self.sur(geste)

    # ------------------------------------------------------------------
    # Le compte Microsoft — § 7.5
    # ------------------------------------------------------------------
    def sur_page_de_connexion(self) -> bool:
        def geste(page):
            return any(h in (page.url or "").lower() for h in AUTH_HOTES)
        try:
            return bool(self.sur(geste, delai=10.0))
        except Exception:                                     # noqa: BLE001
            return False

    def comptes_proposes(self) -> list:
        """Les adresses que le sélecteur de compte affiche. `[]` si autre chose.

        Lu SANS jamais montrer la fenêtre : c'est tout l'intérêt. On ne se fie
        pas à un balisage précis — la page d'authentification Microsoft change
        sans prévenir, et un sélecteur qui casse ferait retomber en fenêtre
        visible sans qu'on comprenne pourquoi. On tente donc plusieurs
        conteneurs, puis le texte entier de la page.
        """
        def geste(page):
            if not any(h in (page.url or "").lower() for h in AUTH_HOTES):
                return []
            textes = []
            for sel in TUILES_COMPTE:
                try:
                    for el in page.query_selector_all(sel):
                        t = (el.inner_text() or "").strip()
                        if t:
                            textes.append(t)
                except Exception:                             # noqa: BLE001
                    continue
                if textes:
                    break
            if not textes:
                try:
                    textes = [page.inner_text("body") or ""]
                except Exception:                             # noqa: BLE001
                    return []
            vus, comptes = set(), []
            for bloc in textes:
                for m in RE_COURRIEL.findall(bloc):
                    if m.lower() not in vus:
                        vus.add(m.lower())
                        comptes.append(m)
            return comptes

        try:
            return list(self.sur(geste, delai=20.0) or [])
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👤 relevé des comptes : %s", e)
            return []

    def attendre_les_comptes(self, delai: float = 20.0) -> list:
        """Sonde jusqu'à ce que les tuiles paraissent. `[]` au bout du délai.

        RIEN LU N'EST PAS RIEN À LIRE : on arrive ici juste après un
        `goto(domcontentloaded)`, et les tuiles d'une application monopage ne
        sont pas encore rendues. Conclure au premier sondage ferait dire « la
        page a changé » d'une page qui allait s'afficher.
        """
        fin = time.time() + delai
        while time.time() < fin:
            comptes = self.comptes_proposes()
            if comptes:
                return comptes
            time.sleep(0.5)
        return []

    def cliquer_compte(self, courriel: str) -> tuple[bool, str]:
        """Clique la tuile du compte. Par l'attribut d'abord, par le texte après.

        L'attribut `data-test-id` porte l'adresse EN MINUSCULES quand le texte
        affiché garde sa casse (« pnex0000@… » contre « PNex0000@… ») : relevé
        sur la page, et c'est le genre d'écart qu'on ne devine pas. D'où les
        trois formes — le drapeau `i` a échoué sous observation là où la forme
        minuscule exacte passait, sans qu'on sache si c'est la version du
        moteur ou le moment du chargement. On ne s'en remet donc pas à lui seul.
        """
        def geste(page):
            # Les adresses ne contiennent pas de guillemet ; on écarte quand
            # même ce qui en contiendrait plutôt que de fabriquer un sélecteur
            # cassé.
            if '"' not in courriel:
                for sel in (f'[data-test-id="{courriel.lower()}"]',
                            f'[data-test-id="{courriel}"]',
                            f'[data-test-id="{courriel}" i]'):
                    try:
                        tuile = page.locator(sel).first
                        if tuile.count() > 0:
                            tuile.click(timeout=3000)
                            return sel
                    except Exception as e:                    # noqa: BLE001
                        self.journal.debug("👤 clic par « %s » : %s", sel, e)
            page.get_by_text(courriel, exact=False).first.click(timeout=3000)
            return "par le texte"

        try:
            par = self.sur(geste, delai=20.0)
        except Exception as e:                                # noqa: BLE001
            return False, f"la tuile « {courriel} » n'a pas pu être cliquée : {e}"
        self.journal.info("👤 compte choisi dans l'application : %s (%s)",
                          courriel, par)
        return True, f"compte « {courriel} » choisi"

    def envoyer(self, texte: str) -> None:
        def geste(page):
            champ = _saisie(page)
            champ.click()
            try:
                champ.fill(texte)
            except Exception as e:                            # noqa: BLE001
                # UN `span[contenteditable]` N'EST PAS UN CHAMP DE FORMULAIRE.
                # `fill` y réussit selon les versions de Playwright et échoue
                # selon d'autres ; on tape alors comme un humain, ce qui marche
                # partout. Sans ce repli, le message ne partait pas et l'erreur
                # parlait de la zone de saisie, qu'on venait pourtant de
                # trouver.
                self.journal.debug("💬 `fill` refusé (%s) — on tape", e)
                champ.press("Control+a")
                page.keyboard.type(texte)
            page.keyboard.press("Enter")
        self.sur(geste)

    def reponse(self) -> str:
        """Le texte de la dernière réponse. "" si rien encore."""
        def geste(page):
            for sel in REPONSE:
                blocs = page.locator(sel)
                if blocs.count():
                    return blocs.last.inner_text()
            return ""
        return self.sur(geste)

    def compter_reponses(self) -> Optional[int]:
        """Combien de réponses la page porte. `None` quand on ne sait pas.

        C'est ce qui permet d'attendre la RÉPONSE NEUVE plutôt que de relire la
        dernière — qui est encore la précédente tant que Copilot n'a pas
        commencé à écrire. Sans ce compte, chaque tour reprononçait
        l'intégralité du tour d'avant, et de plus en plus long.

        **`None` et non `0`.** Rendre zéro dans les deux cas mettait « aucune
        réponse » et « je ne sais pas compter » sous la même valeur — deux
        choses différentes sous un même nom, l'invariant 8 sur un entier. Une
        conversation neuve porte légitimement zéro réponse, et l'appelant qui
        lisait cela pour « on ne sait pas » repartait lire le bloc d'avant.
        """
        def geste(page):
            for sel in REPONSE:
                n = page.locator(sel).count()
                if n:
                    return n
            return 0
        try:
            return int(self.sur(geste, delai=20.0) or 0)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("💬 comptage des réponses : %s", e)
            return None

    def en_cours(self) -> bool:
        """La console est-elle encore en train d'écrire ?"""
        def geste(page):
            for libelle in ("Arrêter", "Stop", "Stop generating"):
                if page.locator(f'[aria-label="{libelle}"]').count():
                    return True
            return False
        return self.sur(geste)

    def coller(self, octets: bytes, nom: str, mime: str) -> tuple[bool, str]:
        """Colle une image SANS fichier ni presse-papier.

        On attend la PASTILLE avant de rendre la main : le collage est traité
        par l'application de la page, de façon asynchrone. Rendre trop tôt
        ferait envoyer le message avant que la pièce n'y soit rattachée.
        """
        b64 = base64.b64encode(octets).decode("ascii")

        def geste(page):
            erreur = page.evaluate(JS_COLLER, [b64, nom, mime])
            if erreur:
                return False, erreur
            fin = time.time() + 15
            while time.time() < fin:
                if page.locator(PASTILLE).count() > 0:
                    return True, "image collée en mémoire"
                page.wait_for_timeout(200)
            return False, "aucune pastille de pièce jointe n'est apparue"
        return self.sur(geste, delai=30.0)

    def joindre(self, chemins: list) -> tuple[bool, str]:
        """Remplit le champ de fichier caché — pas de dialogue système."""
        def geste(page):
            page.locator(FICHIER).last.set_input_files(
                [str(c) for c in chemins], timeout=5000)
            return True, f"{len(chemins)} fichier(s) joint(s)"
        return self.sur(geste)

    def axes(self, libelle_menu: str) -> list:
        """Les options d'un axe de la console — modèle, vitesse.

        Deux axes INDÉPENDANTS : relever l'un ne doit pas faire perdre l'autre
        (§ 6.5). D'où un relevé par axe plutôt qu'un seul qui rendrait tout.
        """
        def geste(page):
            menu = page.locator(f'[aria-label="{libelle_menu}"]')
            if not menu.count():
                return []
            menu.first.click()
            page.wait_for_timeout(400)
            items = page.locator('[role="menuitem"], [role="option"]')
            noms = [items.nth(i).inner_text().strip()
                    for i in range(items.count())]
            page.keyboard.press("Escape")
            return [n for n in noms if n]
        return self.sur(geste)

    def interrompre(self) -> None:
        def geste(page):
            for libelle in ("Arrêter", "Stop", "Stop generating"):
                b = page.locator(f'[aria-label="{libelle}"]')
                if b.count():
                    b.first.click()
                    return
        try:
            self.sur(geste, delai=5.0)
        except Exception:                                     # noqa: BLE001
            pass


def _etat(el) -> Optional[bool]:
    """L'état d'une bascule Fluent. `None` quand on ne sait pas.

    Deux attributs selon le composant retenu, essayés dans cet ordre plutôt
    qu'un supposé : se tromper rend `None`, qu'on lisait comme « éteint » — et
    un bouton déjà allumé se faisait alors éteindre.
    """
    for attr in ("aria-pressed", "aria-checked"):
        v = el.get_attribute(attr)
        if v is not None:
            return v.lower() == "true"
    return None


def _saisie(page):
    for sel in SAISIE:
        champ = page.locator(sel)
        if champ.count():
            return champ.last
    # ON DIT OÙ L'ON EST. « Aucune zone de saisie trouvée » se lit comme un
    # sélecteur périmé, et l'on part recalibrer la page — alors que neuf fois
    # sur dix la console attend simplement qu'on se connecte. Les deux erreurs
    # portaient le même texte et ne se corrigent pas au même endroit.
    raise RuntimeError("aucune zone de saisie trouvée — " + _ou_suis_je(page))


def _ou_suis_je(page) -> str:
    """L'adresse, et le verdict qui va avec. Ne lève jamais."""
    try:
        adresse = page.url or "?"
    except Exception:                                         # noqa: BLE001
        return "et la page ne dit même pas son adresse"
    if any(m in adresse.lower()
           for m in ("login", "signin", "sign-in", "oauth", "authorize")):
        return (f"la console est sur la page de CONNEXION ({adresse}). "
                "Coche « Fenêtre visible » dans l'onglet Cerveau, ou lance "
                "`python outils/inspecter_copilot.py`, et connecte-toi une "
                "fois : le profil Edge retiendra la session.")
    return (f"la console est sur {adresse} — la page a peut-être changé. "
            "`python outils/inspecter_copilot.py` relève les sélecteurs "
            "réellement présents.")


__all__ = ["Console", "SAISIE", "REPONSE", "TEMPORAIRE", "JS_COLLER",
           "AUTH_HOTES", "RE_COURRIEL", "TUILES_COMPTE"]
