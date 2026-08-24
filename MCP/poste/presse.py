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


def _poignee(u32, format_):
    """La poignée du presse-papier, **ENTIÈRE**. `0` s'il n'y en a pas.

    SANS CETTE FONCTION, LE PRESSE-PAPIER REND VIDE. `ctypes` donne à toute
    fonction non déclarée un `restype` de `c_int` — quatre octets, signés. Or
    `GetClipboardData` rend un HANDLE, qui vaut huit octets sur un Python 64
    bits : les quatre de poids fort sont perdus, et le reste est étendu en
    négatif.

    Mesuré sur ce poste le 23 août 2026, presse-papier contenant 74 signes :

        poignée réelle     0x00000171ae095a90
        tronquée en c_int  0xffffffffae095a90   (-1375118704)
        GlobalLock         → NULL → `lire()` rend ""

    La poignée tronquée n'est PAS nulle : elle passe la garde `if not poignee`
    et ne meurt qu'au `GlobalLock`, sans erreur, sur un chemin qui rend « rien
    à lire ». C'est ce qui rendait le défaut si difficile à voir — et ce qui le
    rendait INTERMITTENT : la poignée est allouée par l'application SOURCE, et
    elle survit à la troncature dans le cas rare où elle tient sous 4 Gio.

    `GlobalLock` avait bien son `restype`, ici comme chez le veilleur. Un seul
    des deux appels de pointeur l'avait — la classe « une branche sur quatre
    qui diffère », § 4.3 de `REPRISE.md`.

    **UNE COPIE CHEZ LE VEILLEUR** (`core/sources/presse.py`), qui lit les
    trois formats par le même chemin. Les deux fichiers sont séparés à dessein
    — celui-ci se charge hors application — mais ce défaut-ci était dans les
    deux, et un correctif qui n'irait que dans l'un laisserait le bouton 📋 et
    le ramassage automatique aveugles.
    """
    import ctypes
    u32.GetClipboardData.restype = ctypes.c_void_p
    return u32.GetClipboardData(format_) or 0


def scelle() -> str:
    """Le motif du scellé du coffre, ou "". **Une seule source, chez le corps.**

    CE FICHIER A SON PROPRE `lire()`, distinct de celui du veilleur — et c'est
    exactement le genre d'écart qui fait passer une protection à côté de la
    moitié des chemins qu'elle croit couvrir. Le coffre pose son scellé sur
    `core.sources.presse.Presse` ; s'il fallait le poser deux fois, il y aurait
    un jour un endroit où on ne l'aurait pas fait, et ce serait celui-là.

    On INTERROGE donc le corps plutôt que de tenir un second drapeau. L'import
    est tardif à dessein : ce module se charge aussi hors application, dans les
    bancs, où le corps n'a pas à être là.

    Illisible ⇒ SCELLÉ. Un coffre dont on ne peut pas vérifier l'état ne doit
    pas ouvrir la lecture : c'est l'invariant 1, et il coûte ici une lecture
    refusée là où l'on aurait pu lire.
    """
    try:
        from core.sources.presse import Presse
        return Presse.scelle()
    except Exception as e:                                    # noqa: BLE001
        logger.info("🔐 état du scellé illisible (%s) — on refuse la lecture",
                    e)
        return "l'état du coffre n'a pas pu être vérifié"


def lire() -> str:
    """Le texte du presse-papier. Chaîne vide s'il n'y en a pas.

    Lève `PresseIndisponible` si on n'a pas pu l'ouvrir : le distinguer du vide
    évite de faire croire au modèle que l'utilisateur n'a rien copié.

    **REFUSE TANT QUE LE COFFRE TIENT SON SCELLÉ.** Voir `scelle()` : quand un
    mot de passe vient d'être déposé au tampon, le laisser lire ici rendrait le
    reste inutile — c'est précisément le chemin par lequel le modèle demande à
    voir le presse-papier.
    """
    verrou = scelle()
    if verrou:
        raise PresseIndisponible(
            f"le presse-papier est scellé : {verrou}. Le contenu déposé est "
            f"destiné à l'utilisateur, pas à toi.")
    import ctypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    _ouvrir(u32)
    try:
        if not u32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""                     # une image, un fichier : pas du texte
        poignee = _poignee(u32, CF_UNICODETEXT)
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
