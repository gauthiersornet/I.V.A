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
"""La capture d'écran — UNE IMAGE PAR MONITEUR, et jamais sur le disque.

Deux décisions portent tout le fichier.

**Une image par moniteur.** Sur trois écrans — un 1366×768 et deux 1920×1080 —
l'écran virtuel fait 3840×1856. Réduit à 1280 de large, il tombe à 1280×619, où
chaque 1080p occupe 640×310 : plus aucun texte ne s'y lit. Or c'est justement le
texte qu'on capture pour le faire lire. Capturés séparément, chacun garde sa
propre réduction, et un 1080p devient 1280×720, où l'on lit. Le prix est le
nombre d'images, et il est plus faible qu'il n'y paraît : un modèle traite
plusieurs images, il ne tire rien d'une seule illisible.

**Rien ne touche le disque.** L'image sort en octets PNG et voyage ainsi
jusqu'au connecteur, qui la matérialise au dernier moment s'il ne sait pas
faire autrement. Un dossier de captures est un dossier qu'on oublie de vider —
et sur ce poste, ce qu'il contiendrait n'a rien à faire sur un disque.

Les moniteurs s'énumèrent par `EnumDisplayMonitors`, pas par un PowerShell : la
version archivée lançait un sous-processus à chaque capture, avec quinze
secondes de patience au cas où. Un geste censé être instantané ne peut pas
attendre un interpréteur.
"""

from __future__ import annotations

import io
import logging
import time
from dataclasses import dataclass
from typing import Optional, Sequence

logger = logging.getLogger("core.sources.ecran")

# Au-delà, on réduit. C'est la largeur à laquelle un 1080p reste lisible une
# fois transmis, et en deçà de laquelle le texte commence à se perdre.
LARGEUR_MAX = 1280


@dataclass(frozen=True)
class Moniteur:
    numero: int                  # 1 = le principal, TOUJOURS
    nom: str
    cadre: tuple[int, int, int, int]      # (gauche, haut, droite, bas)
    principal: bool = False

    @property
    def largeur(self) -> int:
        return self.cadre[2] - self.cadre[0]

    @property
    def hauteur(self) -> int:
        return self.cadre[3] - self.cadre[1]


@dataclass(frozen=True)
class Capture:
    """Une image, en RAM, et de quoi retraduire un clic.

    `echelle` et `origine` ne sont pas décoratifs : sans l'origine du moniteur,
    une coordonnée relevée sur l'écran de gauche désignerait le même point sur
    le principal — un clic à côté, silencieux, et d'autant plus loin que les
    écrans sont écartés.
    """
    nom: str
    octets: bytes
    numero: int
    largeur: int
    hauteur: int
    echelle: float = 1.0
    origine: tuple[int, int] = (0, 0)


def moniteurs() -> list[Moniteur]:
    """Les écrans, relus à CHAQUE appel.

    Jamais mis en cache : on débranche un écran, on change de station
    d'accueil, on bascule en présentation — et un cadre périmé ferait capturer
    du vide, ou pire, la moitié d'un autre écran sans que rien ne le dise.

    Liste vide si l'énumération échoue ; l'appelant retombe alors sur l'écran
    virtuel entier, qui marche toujours.
    """
    try:
        import ctypes
        from ctypes import wintypes
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🖥 énumération indisponible : %s", e)
        return []

    u32 = ctypes.windll.user32
    trouves: list[tuple[tuple[int, int, int, int], str, bool]] = []

    class _INFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]

    PROTO = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HMONITOR,
                               wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                               wintypes.LPARAM)

    def _voir(h, _hdc, _rect, _param):
        info = _INFO()
        info.cbSize = ctypes.sizeof(_INFO)
        if u32.GetMonitorInfoW(h, ctypes.byref(info)):
            r = info.rcMonitor
            trouves.append(((r.left, r.top, r.right, r.bottom),
                            info.szDevice.replace("\\\\.\\", ""),
                            bool(info.dwFlags & 1)))     # MONITORINFOF_PRIMARY
        return True

    try:
        u32.EnumDisplayMonitors(None, None, PROTO(_voir), 0)
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🖥 énumération interrompue : %s", e)
        return []

    # Le PRINCIPAL d'abord : c'est celui qu'on regarde, donc celui qui répond
    # le plus souvent à la question posée, et un modèle qui reçoit trois images
    # traite mieux la bonne en premier. Numérotés APRÈS le tri, donc l'écran 1
    # est toujours le principal — c'est ce numéro que l'outil redemande, et il
    # doit désigner la même chose des deux côtés.
    trouves.sort(key=lambda t: not t[2])
    return [Moniteur(numero=i, nom=nom or f"ecran{i}", cadre=cadre,
                     principal=principal)
            for i, (cadre, nom, principal) in enumerate(trouves, start=1)]


def numeros_voulus(demande: str) -> set[int]:
    """« 2 », « 1,3 », « 1 3 » → {2} / {1,3}. Vide = tous.

    Tolérante par construction : un modèle écrit « écran 2 » aussi bien que
    « 2 », et refuser sur la forme ferait perdre un tour pour rien.
    """
    voulus: set[int] = set()
    for bout in str(demande or "").replace(";", ",").replace(" ", ",").split(","):
        chiffres = "".join(c for c in bout if c.isdigit())
        if chiffres:
            voulus.add(int(chiffres))
    return voulus


def capturer(demande: str = "", largeur_max: int = LARGEUR_MAX,
             ecrans: Optional[Sequence[Moniteur]] = None) -> list[Capture]:
    """Une capture par moniteur voulu. Rien n'est écrit sur le disque.

    Liste vide si Pillow manque ou si tout a échoué — jamais une image vide :
    une capture ratée qui rendrait des octets vides ferait un envoi qui paraît
    avoir marché.
    """
    try:
        from PIL import ImageGrab
    except ImportError:
        logger.warning("🖥 capture impossible : Pillow n'est pas installé. "
                       "La dépendance est VÉRIFIÉE, jamais installée en "
                       "silence.")
        return []

    liste = list(ecrans) if ecrans is not None else moniteurs()
    voulus = numeros_voulus(demande)
    if voulus:
        # LES ÉCRANS CHOISIS — le second temps de l'usage normal : on prend
        # tout une fois pour savoir où regarder, puis on ne redemande que ceux
        # qui portaient la réponse. Moins d'images à chaque tour, et les bonnes.
        manquants = sorted(voulus - {e.numero for e in liste})
        if manquants:
            logger.warning("🖥 écran(s) %s inexistant(s) — %d disponible(s)",
                           ", ".join(str(n) for n in manquants), len(liste))
        liste = [e for e in liste if e.numero in voulus]
    if not liste:
        return []

    horodatage = time.strftime("%Y%m%d-%H%M%S")
    captures: list[Capture] = []
    for e in liste:
        try:
            img = ImageGrab.grab(bbox=e.cadre, all_screens=True)
        except Exception as ex:                               # noqa: BLE001
            logger.warning("🖥 %s non capturé : %s", e.nom, ex)
            continue
        echelle = 1.0
        if img.width > largeur_max:
            echelle = largeur_max / img.width
            img = img.resize((largeur_max, max(1, round(img.height * echelle))))
        tampon = io.BytesIO()
        try:
            img.save(tampon, format="PNG")
        except Exception as ex:                               # noqa: BLE001
            logger.warning("🖥 %s non encodé : %s", e.nom, ex)
            continue
        octets = tampon.getvalue()
        if not octets:
            continue
        # LE NUMÉRO EN TÊTE : c'est lui qu'on redemande à l'outil, donc c'est
        # lui qui doit sauter aux yeux. Le modèle voit « ecran-…-2-DISPLAY2 »
        # et sait quoi écrire pour la revoir seule.
        suffixe = "principal" if e.principal else e.nom
        captures.append(Capture(
            nom=f"ecran-{horodatage}-{e.numero}-{suffixe}.png",
            octets=octets, numero=e.numero,
            largeur=img.width, hauteur=img.height,
            echelle=echelle, origine=(e.cadre[0], e.cadre[1])))
    return captures


__all__ = ["Moniteur", "Capture", "moniteurs", "numeros_voulus", "capturer",
           "LARGEUR_MAX"]
