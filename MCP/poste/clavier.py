#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# Usage libre pour un établissement de santé, pour son propre fonctionnement.
# Toute prestation, intégration ou revente par un tiers requiert une licence
# commerciale : gauthier.sornet@gmail.com
# Bascule automatique sous AGPL-3.0 le 2030-08-24.
# ============================================================================
"""Les GESTES sur la machine — clavier, fenêtres, écrans.

Séparés du mod pour la même raison que les gestes Copilot le sont de leur
connecteur : ils ne se prouvent qu'en séance, contre un vrai Windows, alors que
la garde de fenêtre et l'ensemble fermé de touches se prouvent au banc. Les
mêler ferait qu'aucun des deux ne s'éprouve.

**L'ensemble des touches est FERMÉ**, et c'est le point du fichier. Tout ce qui
n'y figure pas est refusé, y compris ce qui semblerait anodin : on préfère une
lacune qu'on comble sur demande à une porte qu'on découvre ouverte. Et une
courte liste explicite d'interdits par-dessus, pour ce qui échappe à la garde
de fenêtre — changer d'application, fermer une session, ouvrir une porte
système.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("mod.mcp.poste.clavier")

# Refusées quoi qu'il arrive. Elles ne relèvent pas de l'assistance : elles
# CHANGENT DE CONTEXTE — donc échappent à la garde de fenêtre —, ferment une
# session, ou ouvrent une porte système. Une liste fermée, en pur code, jamais
# un jugement.
INTERDITES = frozenset({
    "ctrl+alt+suppr", "ctrl+alt+delete", "alt+tab", "alt+f4", "win", "win+l",
    "win+r", "win+e", "win+x", "ctrl+shift+esc", "ctrl+echap", "ctrl+esc",
})

# Ce qu'on accepte de frapper. Ensemble FERMÉ.
PERMISES = frozenset({
    "tab", "entree", "enter", "echap", "escape", "retour", "backspace",
    "suppr", "delete", "haut", "bas", "gauche", "droite", "debut", "home",
    "fin", "end", "pageup", "pagedown",
    "ctrl+a", "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+z", "ctrl+y", "ctrl+s",
    "ctrl+f", "shift+tab",
})

_CODES = {
    "tab": 0x09, "entree": 0x0D, "enter": 0x0D, "echap": 0x1B,
    "escape": 0x1B, "retour": 0x08, "backspace": 0x08, "suppr": 0x2E,
    "delete": 0x2E, "haut": 0x26, "bas": 0x28, "gauche": 0x25,
    "droite": 0x27, "debut": 0x24, "home": 0x24, "fin": 0x23, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12,
    "a": 0x41, "c": 0x43, "v": 0x56, "x": 0x58, "z": 0x5A, "y": 0x59,
    "s": 0x53, "f": 0x46,
}


@dataclass(frozen=True)
class Fenetre:
    """Une fenêtre, par son POIGNÉE — le titre change, la poignée non.

    Comparer les titres ferait passer deux documents du même éditeur pour la
    même fenêtre, et changer de document suffirait à tromper la garde.
    """
    handle: int
    titre: str = ""

    def __str__(self) -> str:
        return self.titre or f"fenêtre {self.handle}"


def normaliser(combinaison: str) -> str:
    """« Ctrl-A », « ctrl + a » et « CTRL+A » sont la même combinaison.

    Normaliser AVANT de comparer aux ensembles : sinon « Alt-Tab » passerait
    la liste des interdits, qui ne connaît que « alt+tab ».
    """
    return str(combinaison).strip().lower().replace(" ", "").replace("-", "+")


def jugeable(combinaison: str) -> tuple[bool, str]:
    """Cette combinaison est-elle frappable ? (ok, motif de refus)."""
    c = normaliser(combinaison)
    if not c:
        return False, "aucune combinaison"
    if c in INTERDITES:
        return False, (f"« {c} » est refusée : elle change de contexte ou "
                       "touche au système")
    if c not in PERMISES:
        return False, (f"« {c} » n'est pas dans l'ensemble permis — demande à "
                       "l'utilisateur de le faire lui-même")
    return True, ""


# ============================================================================
# Ce qui touche vraiment Windows
# ============================================================================
def _u32():
    import ctypes
    return ctypes.windll.user32


def fenetre_active() -> Optional[Fenetre]:
    """La fenêtre au premier plan, ou None si l'on ne sait pas.

    `None` n'est pas « aucune » : c'est « je ne sais pas », et la garde le
    traite comme un refus. Deviner ferait taper à l'aveugle.
    """
    try:
        import ctypes
        u32 = _u32()
        h = u32.GetForegroundWindow()
        if not h:
            return None
        n = u32.GetWindowTextLengthW(h)
        tampon = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(h, tampon, n + 1)
        return Fenetre(handle=int(h), titre=tampon.value)
    except Exception as e:                                    # noqa: BLE001
        logger.debug("⌨ fenêtre active illisible : %s", e)
        return None


def rendre_focus(cible: Fenetre) -> bool:
    """Remet la fenêtre désignée au premier plan.

    Windows n'accorde pas `SetForegroundWindow` à n'importe qui — mais c'est
    NOUS qui venons de prendre le focus pour poser une question, et le rendre
    est le cas que le système autorise. Un échec n'est pas fatal : c'est la
    vérification qui suit qui tranche.
    """
    try:
        _u32().SetForegroundWindow(cible.handle)
        return True
    except Exception as e:                                    # noqa: BLE001
        logger.info("⌨ restitution du focus : %s", e)
        return False


def taper(texte: str) -> int:
    """Écrit le texte caractère par caractère. Rend le nombre tapé.

    Par `KEYEVENTF_UNICODE` plutôt que par les codes de touches : une
    disposition AZERTY, un accent ou une apostrophe typographique n'ont pas de
    code virtuel, et les taper par leur code enverrait autre chose.
    """
    import ctypes
    from ctypes import wintypes

    KEYEVENTF_UNICODE, KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x0004, 0x0002, 1

    class _KB(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _U(ctypes.Union):
        _fields_ = [("ki", _KB)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    u32 = _u32()
    envoyes = 0
    for ch in texte:
        evenements = []
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            e = _INPUT(type=INPUT_KEYBOARD)
            e.u.ki = _KB(wVk=0, wScan=ord(ch), dwFlags=flags, time=0,
                         dwExtraInfo=None)
            evenements.append(e)
        tableau = (_INPUT * len(evenements))(*evenements)
        if u32.SendInput(len(evenements), tableau,
                         ctypes.sizeof(_INPUT)):
            envoyes += 1
    return envoyes


def frapper(combinaison: str) -> None:
    """Enfonce puis relâche, DANS L'ORDRE INVERSE.

    Relâcher dans le même ordre laisserait `ctrl` enfoncé après un `ctrl+a` :
    la frappe suivante de l'utilisateur deviendrait un raccourci.
    """
    u32 = _u32()
    touches = [t for t in normaliser(combinaison).split("+") if t]
    codes = [_CODES[t] for t in touches]      # KeyError = défaut de programme
    for c in codes:
        u32.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        u32.keybd_event(c, 0, 2, 0)           # KEYEVENTF_KEYUP


__all__ = ["Fenetre", "INTERDITES", "PERMISES", "normaliser", "jugeable",
           "fenetre_active", "rendre_focus", "taper", "frapper"]
