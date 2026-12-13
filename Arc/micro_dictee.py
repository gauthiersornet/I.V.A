#!/usr/bin/env python3
"""
La dictée : le micro-LLM arme un débouché, l'application écrit mot pour mot.

Le micro-LLM ne recopie JAMAIS ce qu'il a entendu (§ F.1). La première raison
de cet invariant est la fidélité : un 3B qui retranscrit deux mille caractères
en hallucine une partie — et dans une dictée, l'utilisateur collerait le
résultat sans le relire. Or la transcription existe déjà, exacte, à la sortie
de Whisper.

D'où deux phases, qui ne sont pas un contournement mais ce qui rend la règle
vivable :

    1. « je te dicte une saisie clavier »  → le modèle ARME un débouché,
                                              et accuse réception à sa façon
                                              (nœud `question`, mode modèle)
    2. le tour SUIVANT                     → l'application écrit sa
                                              transcription, octet pour octet

Le module ne détient que la phase 2 : l'état d'armement, la garde de fenêtre,
et les deux débouchés. Le choix du débouché est un pas de plan (§ B), pas une
décision de ce fichier.

**La garde de fenêtre est la pièce importante.** Taper va dans ce qui a le
focus. Un alt-tab mal placé et la phrase part dans un terminal ou un champ de
mot de passe. On mémorise donc la fenêtre au moment de l'armement, et on
refuse d'écrire ailleurs — c'est trois lignes, et c'est ce qui sépare une
fonction utile d'une fonction dangereuse.
"""

import ctypes
import logging
import sys
from dataclasses import dataclass, replace
from typing import Callable, Optional, Tuple

logger = logging.getLogger("micro_dictee")

DEBOUCHES = ("presse_papier", "clavier", "fichier")

# L'étiquette de locuteur ne se met pas partout : coller « [Gauthier] » devant
# une requête SQL la casse, alors qu'un compte rendu de réunion sans les noms
# ne vaut rien. C'est donc un réglage PAR DÉBOUCHÉ, avec des défauts qui
# correspondent à l'usage.
ETIQUETTE_DEFAUT = {"presse_papier": False, "clavier": False, "fichier": True}

# Jusqu'où va la dictée, décidé À L'ARMEMENT d'après la formulation.
# « saisis ma prochaine phrase » ne demande pas qu'on dise « stop » ensuite —
# et le décider une fois évite de re-trancher à chaque tour.
PORTEES = ("une_phrase", "jusqu_a_stop")

# Lexique de fin, en PUR CODE — même politique que les mots-stop (§ Q.2) : un
# ensemble fermé, insensible à la casse, jamais un jugement de modèle.
FINS = ("fin de dictée", "fin de dictee", "fin de la dictée", "c'est bon",
        "termine", "terminé", "stop dictée", "stop dictee", "stop la saisie",
        "arrête la saisie", "arrete la saisie", "stop la dictée",
        "fin de saisie", "voilà c'est tout", "rends-moi la main",
        "je reprends la main")


def _est_fin(texte: str) -> bool:
    t = (texte or "").strip().lower().rstrip(".!?")
    return any(t == f or t.endswith(" " + f) for f in FINS)


# Ce qu'on NE fait PAS, et pourquoi : découper l'énoncé pour n'en garder que
# la seconde demande (« ok, arrête la saisie, regarde mon écran » → « regarde
# mon écran »). Même en pur code, la découpe est risquée — « arrête la saisie
# de sang » y perdrait son sens. L'énoncé repart donc ENTIER au routage, et
# c'est la NOTE DE SORTIE du processus qui explique que la clôture est déjà
# faite. Le contexte voyage, le texte ne se retouche pas.


# ----------------------------------------------------------------------------
# La fenêtre visée
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Cible:
    """La fenêtre sur laquelle la dictée a été armée."""
    handle: int
    titre: str

    def __str__(self):
        return self.titre or f"fenêtre {self.handle}"


def fenetre_active() -> Optional[Cible]:
    """La fenêtre au premier plan, ou None si on ne sait pas le dire.

    Ne sait pas le dire ⇒ on ne tape pas : sur une plateforme où l'on ne peut
    pas vérifier la cible, la frappe est refusée plutôt que tentée à l'aveugle.
    """
    if not sys.platform.startswith("win"):
        return None
    try:
        u32 = ctypes.windll.user32
        h = u32.GetForegroundWindow()
        if not h:
            return None
        n = u32.GetWindowTextLengthW(h)
        tampon = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(h, tampon, n + 1)
        return Cible(handle=int(h), titre=tampon.value)
    except Exception as e:
        logger.debug("fenêtre active : %s", e)
        return None


# ----------------------------------------------------------------------------
# La frappe clavier
# ----------------------------------------------------------------------------
_KEYEVENTF_UNICODE = 0x0004
_KEYEVENTF_KEYUP = 0x0002
_INPUT_KEYBOARD = 1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def taper(texte: str) -> int:
    """Tape `texte` dans la fenêtre au premier plan. Rend le nombre de frappes.

    En UNICODE (`KEYEVENTF_UNICODE`) : la disposition du clavier n'intervient
    pas, donc les accents et la ponctuation française passent tels quels — ce
    qu'une simulation par codes de touches ne garantirait pas.
    """
    if not sys.platform.startswith("win") or not texte:
        return 0
    envois = []
    for car in texte:
        for flags in (_KEYEVENTF_UNICODE, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP):
            e = _INPUT(type=_INPUT_KEYBOARD)
            e.ki = _KEYBDINPUT(wVk=0, wScan=ord(car), dwFlags=flags, time=0,
                               dwExtraInfo=None)
            envois.append(e)
    tableau = (_INPUT * len(envois))(*envois)
    envoyes = ctypes.windll.user32.SendInput(
        len(envois), tableau, ctypes.sizeof(_INPUT))
    return int(envoyes) // 2


# ----------------------------------------------------------------------------
# L'état d'armement
# ----------------------------------------------------------------------------
@dataclass
class Dictee:
    """Un débouché armé, sa cible, et ce qui y a été écrit.

    `ecrire_presse` et `frapper` sont injectés : le module reste testable sans
    toucher au vrai presse-papier ni au vrai clavier, ce qui compte quand la
    fonction sous test consiste précisément à taper partout.
    """
    ecrire_presse: Optional[Callable[[str], bool]] = None
    frapper: Callable[[str], int] = taper
    regarder: Callable[[], Optional[Cible]] = fenetre_active

    ajouter_fichier: Optional[Callable[[str], bool]] = None

    debouche: str = ""
    cible: Optional[Cible] = None
    segments: Tuple[str, ...] = ()
    etiqueter: bool = False
    locuteur: str = ""
    portee: str = "jusqu_a_stop"

    @property
    def actif(self) -> bool:
        return bool(self.debouche)

    # -- phase 1 -------------------------------------------------------------
    def armer(self, debouche: str, locuteur: str = "",
              etiqueter: Optional[bool] = None,
              portee: str = "jusqu_a_stop") -> Tuple[bool, str]:
        if debouche not in DEBOUCHES:
            return False, f"débouché « {debouche} » inconnu"
        cible = self.regarder()
        if debouche == "clavier" and cible is None:
            # Impossible de vérifier où l'on tape ⇒ on ne tape pas.
            return False, ("impossible d'identifier la fenêtre visée : la "
                           "frappe est refusée, essaie le presse-papier")
        self.debouche, self.cible, self.segments = debouche, cible, ()
        self.locuteur = locuteur
        self.portee = portee if portee in PORTEES else "jusqu_a_stop"
        self.etiqueter = (ETIQUETTE_DEFAUT.get(debouche, False)
                          if etiqueter is None else bool(etiqueter))
        logger.info("🎙️  dictée armée → %s%s", debouche,
                    f" (fenêtre : {cible})" if cible else "")
        return True, f"dictée armée vers {debouche}"

    def mettre_en_forme(self, texte: str) -> str:
        """Le texte tel qu'il sera écrit — étiquette comprise si demandée.

        Le seul endroit où l'application AJOUTE quelque chose à la
        transcription. Elle n'en retire ni n'en reformule jamais rien.
        """
        texte = (texte or "").strip()
        if self.etiqueter and self.locuteur:
            return f"[{self.locuteur}] {texte}"
        return texte

    # -- phase 2 -------------------------------------------------------------
    def ecrire(self, texte: str) -> Tuple[bool, str]:
        """Écrit la transcription VERBATIM dans le débouché armé."""
        if not self.actif:
            return False, "aucune dictée armée"
        if not (texte or "").strip():
            return False, "rien à écrire"
        texte = self.mettre_en_forme(texte)

        if self.debouche == "clavier":
            ok, motif = self._verifier_cible()
            if not ok:
                self.desarmer()
                return False, motif
            frappes = self.frapper(texte)
            if frappes <= 0:
                return False, "la frappe n'a rien produit"
        elif self.debouche == "fichier":
            if self.ajouter_fichier is None:
                return False, "aucun fichier de destination"
            if not self.ajouter_fichier(texte):
                return False, "écriture du fichier refusée"
        else:
            if self.ecrire_presse is None:
                return False, "aucun accès au presse-papier"
            if not self.ecrire_presse(texte):
                return False, "écriture du presse-papier refusée"

        self.segments = self.segments + (texte,)
        return True, f"{len(texte)} caractère(s) écrit(s)"

    def _verifier_cible(self) -> Tuple[bool, str]:
        """La fenêtre visée est-elle TOUJOURS au premier plan ?

        C'est la seule garde qui compte. Sans elle, un changement de fenêtre
        entre deux phrases enverrait la suite de la dictée ailleurs — dans un
        terminal, une conversation, un champ de mot de passe.
        """
        actuelle = self.regarder()
        if actuelle is None:
            return False, "fenêtre visée introuvable, dictée interrompue"
        if self.cible and actuelle.handle != self.cible.handle:
            return False, (f"la fenêtre a changé ({actuelle} au lieu de "
                           f"{self.cible}) — dictée interrompue, rien n'a été "
                           f"tapé")
        return True, ""

    def est_fin(self, texte: str) -> bool:
        return _est_fin(texte)

    def doit_clore(self) -> bool:
        """La portée est-elle épuisée ? (« saisis ma prochaine phrase »)"""
        return self.portee == "une_phrase" and len(self.segments) >= 1

    def desarmer(self) -> str:
        """Rend un résumé lisible, et oublie tout."""
        n, car = len(self.segments), sum(len(s) for s in self.segments)
        debouche = self.debouche
        self.debouche, self.cible, self.segments = "", None, ()
        self.etiqueter, self.locuteur = False, ""
        if not n:
            return "dictée terminée, rien n'a été écrit"
        ou = {"presse_papier": "le presse-papier", "clavier": "le clavier",
              "fichier": "le fichier"}.get(debouche, debouche)
        return f"dictée terminée : {n} passage(s), {car} caractère(s) vers {ou}"
