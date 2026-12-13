#!/usr/bin/env python3
"""
Acceptation du PONT VERS LA PAGE — étage 15. Aucun navigateur, aucun réseau.

Playwright en API synchrone appartient au thread qui a créé le navigateur :
l'appeler d'ailleurs ne rend pas un résultat faux, il lève. Tout ce qui touche
la page depuis la GUI doit donc passer par la file du worker.

Ce banc existe parce que ce chemin ne se voit qu'à l'exécution, une session
ouverte, un navigateur lancé — c'est-à-dire au pire moment. Deux pannes y sont
déjà passées : une méthode appelée mais jamais définie, puis un module importé
localement partout sauf là. Ni l'une ni l'autre n'était visible à la
compilation. Un faux worker suffit à les attraper toutes les deux.

    python tests/etage15_pont_page.py
"""

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_playwright as cp

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


class FauxLocator:
    """Un locator réduit à ce que le module lui demande vraiment.

    Il connaît son sélecteur et interroge la page : c'est ce qui permet de
    scénariser une interface qui CHANGE dans le temps (une pastille de pièce
    jointe qui apparaît à t+1 s, un champ qui se vide au clic) — les deux
    pannes que ce banc doit reproduire sans navigateur.
    """

    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    # Playwright rend un locator pour ces trois-là : on se rend nous-mêmes.
    @property
    def last(self):
        return self

    @property
    def first(self):
        return self

    def nth(self, i):
        return self

    def count(self):
        return self.page.compteur(self.sel)

    def is_visible(self):
        return self.count() > 0

    def inner_text(self, timeout=None):
        return self.page.texte(self.sel)

    def inner_html(self, timeout=None):
        return ""

    def click(self, timeout=None):
        self.page.clic(self.sel)

    def set_input_files(self, paths, timeout=None):
        self.page.fichiers = list(paths)

    def get_attribute(self, nom):
        return None

    def evaluate(self, expression):
        return ""


class FauxClavier:
    def __init__(self, page):
        self.page = page

    def press(self, touche):
        self.page.frappes.append(touche)

    def insert_text(self, texte):
        self.page.frappes.append(f"texte:{texte}")


class FauxPage:
    """Ce que Playwright nous donnerait, réduit à ce qu'on lui demande.

    Les trois crochets (`compteur`, `texte`, `clic`) sont la seule façon de
    rejouer une UI qui évolue pendant qu'on l'observe. Par défaut : une page
    vide et muette — ce qui suffit à faire traverser `_do_stream` en une
    demi-seconde.
    """

    def __init__(self):
        self.thread = None
        self.frappes = []
        self.fichiers = []
        self.compteur = lambda sel: 0
        self.texte = lambda sel: ""
        self.clic = lambda sel: None

    def evaluate(self, expression, arg=None):
        self.thread = threading.current_thread().name
        return f"évalué:{expression}:{arg}"

    def locator(self, sel):
        return FauxLocator(self, sel)

    def get_by_role(self, role, name=None):
        return FauxLocator(self, f"role={role}")

    def get_by_text(self, texte, exact=False):
        return FauxLocator(self, f"text={texte}")

    @property
    def keyboard(self):
        return FauxClavier(self)

    def wait_for_timeout(self, ms):
        time.sleep(ms / 1000.0)


class FauxLLM(cp.CopilotEdgeLLM):
    """La mécanique file + worker, sans navigateur ni Playwright.

    On hérite pour exercer le VRAI `sur_page` et le vrai `_PageDeportee` —
    les réécrire ici ne testerait que la copie.
    """

    def __init__(self):
        self._page = FauxPage()
        # Recopie du VRAI __init__ moins le navigateur. Si un champ manque, le
        # banc casse bruyamment — c'est le but : ce fake ne doit pas diverger
        # en silence de l'objet qu'il prétend imiter.
        self._stop = False
        self._arret = False
        self.last_raw = ""
        self._primed = True             # pas d'amorçage : on teste la mécanique
        self.preamble = ""
        self.resume_text = ""
        self.input_selector = None
        self.response_selector = None
        self._auto_selector = '[data-testid="markdown-reply"]'
        self.stop_selector = None
        self.send_key = "Enter"
        self.poll_interval = 0.05
        self.stable_polls = 2
        self.answer_timeout = 3.0
        self.first_bubble_timeout = 0.0   # aucune bulle attendue : on sort tout de suite
        self._pending_files = []
        self._files_lock = threading.Lock()
        self._cmd_q = cp._queue.Queue()
        self._worker = threading.Thread(target=self._boucle, daemon=True,
                                        name="faux-worker")
        self._worker.start()

    def _boucle(self):
        # Reproduit les branches « appel » et « stream » de _worker_loop.
        while True:
            cmd = self._cmd_q.get()
            if cmd is None:
                break
            kind, payload, out_q = cmd
            if kind == "appel":
                try:
                    out_q.put(("ok", payload(self._page)))
                except Exception as e:
                    out_q.put(("err", e))
            elif kind == "stream":
                try:
                    self._do_stream(payload, out_q)
                finally:
                    out_q.put(cp._SENTINEL)


print("=" * 72)
print("PONT VERS LA PAGE — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le module se tient debout tout seul —")
cas("`queue` est importé au niveau du module, pas dans une méthode",
    hasattr(cp, "_queue"))
cas("`sur_page` existe (et non un `_call` hérité d'ailleurs)",
    callable(getattr(cp.CopilotEdgeLLM, "sur_page", None)))
manquants = [n for n in ("conversation_temporaire", "last_reply_html", "page")
             if not callable(getattr(cp.CopilotEdgeLLM, n, None))]
cas("les trois entrées vers la page sont là", not manquants,
    detail=str(manquants))

# Aucune de ces trois ne doit toucher `self._page` en direct : c'est
# exactement la faute que le pont existe pour empêcher.
import inspect
for nom in ("conversation_temporaire", "last_reply_html"):
    src = inspect.getsource(getattr(cp.CopilotEdgeLLM, nom))
    cas(f"« {nom} » ne touche pas self._page en direct",
        "self._page" not in src)

# ----------------------------------------------------------------------------
print("\n— L'aller-retour —")
llm = FauxLLM()
egal("le résultat revient", llm.sur_page(lambda p: 40 + 2), 42)
egal("… et le geste s'est exécuté SUR le worker",
     llm.sur_page(lambda p: threading.current_thread().name), "faux-worker")

# ----------------------------------------------------------------------------
print("\n— Ce qui tourne mal revient quand même —")
try:
    llm.sur_page(lambda p: 1 / 0)
    cas("une erreur dans le geste est relevée", False, detail="rien levé")
except ZeroDivisionError:
    cas("une erreur dans le geste est relevée à l'appelant", True)
except Exception as e:
    cas("une erreur dans le geste est relevée à l'appelant", False,
        detail=f"levé {type(e).__name__}")

try:
    llm.sur_page(lambda p: time.sleep(2), timeout=0.2)
    cas("une page muette finit par rendre la main", False, detail="rien levé")
except TimeoutError as e:
    cas("une page muette finit par rendre la main", True)
    cas("… et le délai est lisible", "0.2 s" in str(e), detail=str(e))

# ----------------------------------------------------------------------------
print("\n— Le report de page —")
report = llm.page()
cas("`page()` ne rend PAS l'objet Playwright brut",
    not isinstance(report, FauxPage), detail=type(report).__name__)
egal("`evaluate` traverse le pont", report.evaluate("js", "arg"),
     "évalué:js:arg")
egal("… et s'exécute sur le worker", llm._page.thread, "faux-worker")
cas("le report reste pauvre : rien d'autre n'est exposé",
    not hasattr(report, "locator") and not hasattr(report, "goto"))

# ----------------------------------------------------------------------------
print("\n— Le tour de parole traverse la file —")
# `_do_stream` complet, sans navigateur : c'est ce qui permet d'exercer les
# drapeaux d'arrêt et l'envoi dans les conditions réelles de la file.
def scenario(page, versions):
    """Fait grandir (ou réviser) la bulle de réponse d'un relevé à l'autre."""
    etat = {"i": 0}

    def texte(sel):
        if "markdown-reply" not in sel:
            return ""            # zone de saisie vide → envoi confirmé
        i = min(etat["i"], len(versions) - 1)
        etat["i"] += 1
        return versions[i]

    page.compteur = lambda sel: 1 if "markdown-reply" in sel else 0
    page.texte = texte


llm2 = FauxLLM()
scenario(llm2._page, ["", "Bonjour tout le monde.",
                      "Bonjour tout le monde. Comment vas-tu ?"])
dites = list(llm2.stream("salut"))
egal("les phrases complètes sortent une à une", dites,
     ["Bonjour tout le monde.", "Comment vas-tu ?"])
cas("le message a bien été frappé dans la page",
    any("texte:salut" in f for f in llm2._page.frappes),
    detail=str(llm2._page.frappes))

# ----------------------------------------------------------------------------
print("\n— Une réponse RÉVISÉE ne coupe pas les mots —")
L = cp.CopilotEdgeLLM
egal("le cas normal : le texte ne fait que s'allonger",
     L._reste_a_dire("Bonjour.", "Bonjour. Et voilà."),
     ("Bonjour.", " Et voilà."))
egal("révision dans la phrase en cours : on la redit en entier",
     L._reste_a_dire("Salut. Bonjour tout le monde.",
                     "Salut. Bonjour à tous. Comment vas-tu ?"),
     ("Salut.", " Bonjour à tous. Comment vas-tu ?"))
cas("… et jamais un fragment qui commence au milieu d'un mot",
    not L._reste_a_dire("Bonjour tout le monde.",
                        "Salut à toutes et à tous ! Comment vas-tu ?")[1]
    .startswith("t vas-tu"))
egal("une réponse entièrement réécrite repart de zéro",
     L._reste_a_dire("Bonjour tout le monde.", "Salut à tous ! Comment vas-tu ?"),
     ("", "Salut à tous ! Comment vas-tu ?"))

llm3 = FauxLLM()
scenario(llm3._page, ["", "Bonjour tout le monde.",
                      "Salut à toutes et à tous ! Comment vas-tu ?"])
dites = list(llm3.stream("salut"))
entier = ["Bonjour tout le monde.", "Salut à toutes et à tous !",
          "Comment vas-tu ?"]
cas("tout ce qui est prononcé est une phrase ENTIÈRE",
    all(d in entier for d in dites), detail=repr(dites))
llm3.close()

# ----------------------------------------------------------------------------
print("\n— Deux drapeaux, et un seul est définitif —")
llm4 = FauxLLM()
q = cp._queue.Queue()
llm4._stop = True                       # barge-in du tour PRÉCÉDENT
llm4._do_stream("bonjour", q)
cas("un barge-in se remet à zéro au tour suivant", llm4._stop is False)

llm4._arret = True
llm4._page.frappes.clear()
llm4._do_stream("bonjour", q)
cas("la session qui ferme, elle, ne se remet JAMAIS à zéro", llm4._arret is True)
cas("… et le tour en file ne commence même pas", not llm4._page.frappes,
    detail=str(llm4._page.frappes))
llm4.close()

# Le scénario complet : une commande DÉJÀ en file quand close() tombe. La file
# est FIFO, elle passe donc AVANT la sentinelle — c'est là que l'ancien
# `self._stop = False` effaçait la demande d'arrêt et repartait pour
# `answer_timeout`, laissant Edge (et son verrou de profil) derrière lui.
llm5 = FauxLLM()
llm5.first_bubble_timeout = 5.0         # un tour qui DÉMARRE prendrait 5 s
llm5._cmd_q.put(("appel", lambda p: time.sleep(0.3), cp._queue.Queue()))
sortie = cp._queue.Queue()
llm5._cmd_q.put(("stream", "bonjour", sortie))
t0 = time.time()
llm5.close()
ecoule = time.time() - t0
cas("close() n'attend pas le tour resté en file", ecoule < 2.0,
    detail=f"{ecoule:.1f} s")
cas("… le worker s'est bien arrêté", not llm5._worker.is_alive())
cas("… la demande d'arrêt a survécu au tour en file", llm5._arret is True)
cas("… et rien n'a été prononcé", sortie.get_nowait() is cp._SENTINEL)

# ----------------------------------------------------------------------------
print("\n— close() appelé DEPUIS le worker —")
# Un geste `sur_page` qui décide de fermer : se joindre soi-même lève
# « cannot join current thread », que la file renvoyait déguisé en erreur de
# la page.
llm6 = FauxLLM()
try:
    llm6.sur_page(lambda p: llm6.close())
    cas("fermer depuis le worker ne lève pas", True)
except Exception as e:
    cas("fermer depuis le worker ne lève pas", False,
        detail=f"{type(e).__name__}: {e}")
llm6._worker.join(timeout=2)
cas("… et le worker s'arrête quand même", not llm6._worker.is_alive())

# ----------------------------------------------------------------------------
print("\n— La pièce jointe : prouvée, ou déclarée invérifiable —")
llm7 = FauxLLM()
# Le défaut d'origine : l'indicateur d'upload n'apparaît qu'à t+1 s, mais deux
# relevés calmes de 200 ms suffisaient à déclarer le téléversement fini. Le
# message partait 400 ms plus tard, sans pièce jointe.
t0 = time.time()
llm7._page.compteur = lambda sel: (
    2 if ("attachment" in sel and time.time() - t0 > 1.0) else 0)
ok = llm7._attendre_televersement(2, limite=8.0)
ecoule = time.time() - t0
cas("deux pastilles présentes = téléversement confirmé", ok)
cas("… et jamais avant que le travail n'ait pu commencer", ecoule >= 2.0,
    detail=f"{ecoule:.1f} s")

t0 = time.time()
llm7._page.compteur = lambda sel: (
    1 if ("attachment" in sel and time.time() - t0 > 1.0) else 0)
cas("une pastille sur deux n'est PAS une confirmation",
    not llm7._attendre_televersement(2, limite=3.0))

t0 = time.time()
llm7._page.compteur = lambda sel: 0
cas("une UI qui ne montre rien est déclarée invérifiable, pas « prête »",
    not llm7._attendre_televersement(1, limite=30.0))
cas("… et sans y passer les 30 s", time.time() - t0 < 6.0,
    detail=f"{time.time() - t0:.1f} s")

# ----------------------------------------------------------------------------
print("\n— L'envoi : confirmé, ou refusé —")
saisie = {"texte": "mon message"}
llm7._page.texte = lambda sel: saisie["texte"]
llm7._page.compteur = lambda sel: 0        # aucun bouton d'envoi
cas("un champ qui ne se vide jamais = envoi NON confirmé",
    not llm7._confirmer_envoi(llm7._input(), limite=0.6))

llm7._page.compteur = lambda sel: 1 if "Envoyer" in sel else 0
llm7._page.clic = lambda sel: saisie.__setitem__("texte", "")
cas("le bouton d'envoi vide le champ = envoi confirmé",
    llm7._confirmer_envoi(llm7._input(), limite=0.6))

saisie["texte"] = "toujours là"
llm7._page.clic = lambda sel: None          # le clic part, rien ne se passe
cas("un clic qui ne vide pas le champ ne vaut PAS confirmation",
    not llm7._confirmer_envoi(llm7._input(), limite=0.6))

# L'appelant doit s'en servir : savoir l'envoi raté ET attendre quand même la
# réponse, c'est quinze secondes à guetter une bulle impossible.
src = inspect.getsource(cp.CopilotEdgeLLM._do_stream)
cas("`_do_stream` lit le retour de `_confirmer_envoi`",
    "if not self._confirmer_envoi" in src)
llm7.close()

# ----------------------------------------------------------------------------
print("\n— Le filtre de parole ne fait plus taire les chiffres —")
cas("« 2 + 2 = 4. » est prononcé", not L._is_ui_noise("2 + 2 = 4."))
cas("« 12/05/2026. » aussi", not L._is_ui_noise("12/05/2026."))
cas("« 1 234,56 €. » aussi", not L._is_ui_noise("1 234,56 €."))
cas("mais le « 1 » de gouttière reste muet", L._is_ui_noise("1"))
cas("… et une ponctuation orpheline aussi", L._is_ui_noise(" — …"))
cas("le placeholder « Message Copilot » reste muet",
    L._is_ui_noise("Message Copilot"))
cas("… ponctué aussi", L._is_ui_noise("Message Copilot."))
cas("mais une phrase qui PARLE du message Copilot est dite",
    not L._is_ui_noise("Je t'ai envoyé le message Copilot hier."))
cas("le disclaimer, lui, reste filtré en sous-chaîne",
    L._is_ui_noise("Il est possible que le contenu généré par l'IA soit incorrect."))

# ----------------------------------------------------------------------------
print("\n— Worker éteint —")
llm._cmd_q.put(None)
llm._worker.join(timeout=2)
try:
    llm.sur_page(lambda p: p)
    cas("sans worker, on refuse au lieu d'attendre", False, detail="rien levé")
except RuntimeError:
    cas("sans worker, on refuse au lieu d'attendre pour rien", True)
except Exception as e:
    cas("sans worker, on refuse au lieu d'attendre pour rien", False,
        detail=f"levé {type(e).__name__}")

# `stream()` avait, lui, un `out_q.get()` sans délai ET sans ce garde : la
# commande partait dans une file que plus personne ne lit, et le thread
# appelant (la synthèse) figeait pour de bon — sans exception, sans trace.
t0 = time.time()
try:
    dites = list(llm.stream("bonjour ?"))
    cas("sans worker, `stream()` refuse au lieu de figer", False,
        detail=f"rendu {dites!r}")
except RuntimeError:
    cas("sans worker, `stream()` refuse au lieu de figer", True)
except Exception as e:
    cas("sans worker, `stream()` refuse au lieu de figer", False,
        detail=f"levé {type(e).__name__}")
cas("… immédiatement", time.time() - t0 < 1.0)

# Et si le worker meurt PENDANT le tour, la boucle de lecture doit rendre la
# main au lieu d'attendre une phrase que personne n'écrira jamais.
t0 = time.time()
reste = list(llm._phrases(cp._queue.Queue()))
cas("un worker qui meurt en cours de tour libère l'appelant", reste == [],
    detail=repr(reste))
cas("… en quelques secondes, pas jamais", time.time() - t0 < 5.0,
    detail=f"{time.time() - t0:.1f} s")

# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
