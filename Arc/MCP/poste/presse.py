#!/usr/bin/env python3
"""Le presse-papier de Windows — lire, déposer.

Ce fichier ne fait que LIRE. Déposer passe par `hote.ecrire_presse()` : le
corps y marque l'écriture pour que son veilleur ne se relance pas sur son
propre collage.

Deux précautions qui n'ont l'air de rien :

  • **on réessaye d'ouvrir.** Le presse-papier est une ressource EXCLUSIVE :
    un éditeur ou un navigateur peut la tenir une fraction de seconde, et
    échouer du premier coup ferait rendre « vide » un presse-papier plein ;
  • **on referme toujours**, y compris en cas d'erreur. Le laisser ouvert
    gèlerait tout copier-coller de la machine jusqu'au redémarrage —
    l'utilisateur croirait son clavier cassé.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

logger = logging.getLogger("mod.mcp.poste.presse")

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
ESSAIS, PAUSE_S = 6, 0.05


class PresseIndisponible(RuntimeError):
    """Une autre application le tient. Ce n'est pas « vide »."""


def _ouvrir(u32) -> None:
    for _ in range(ESSAIS):
        if u32.OpenClipboard(None):
            return
        time.sleep(PAUSE_S)
    raise PresseIndisponible(
        "une autre application tient le presse-papier — réessaie dans un "
        "instant")


def lire() -> str:
    """Le texte du presse-papier. Chaîne vide s'il n'y en a pas.

    Lève `PresseIndisponible` si on n'a pas pu l'ouvrir : le distinguer du vide
    évite de faire croire au modèle que l'utilisateur n'a rien copié.
    """
    import ctypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    _ouvrir(u32)
    try:
        if not u32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""                     # une image, un fichier : pas du texte
        poignee = u32.GetClipboardData(CF_UNICODETEXT)
        if not poignee:
            return ""
        k32.GlobalLock.restype = ctypes.c_void_p
        adresse = k32.GlobalLock(ctypes.c_void_p(poignee))
        if not adresse:
            return ""
        try:
            return ctypes.c_wchar_p(adresse).value or ""
        finally:
            k32.GlobalUnlock(ctypes.c_void_p(poignee))
    finally:
        u32.CloseClipboard()


# Il n'y a PAS d'`ecrire` ici, et c'est délibéré. Le corps marque ce qu'il
# dépose pour que son veilleur ne le ramasse pas ; un mod qui écrirait
# directement contournerait ce marquage, et le collage que le modèle vient de
# faire lui reviendrait au tour suivant comme s'il venait de l'utilisateur.
# L'unique chemin est `hote.ecrire_presse()` — § 4.5.
__all__ = ["PresseIndisponible", "lire"]
