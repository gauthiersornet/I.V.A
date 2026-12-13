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
"""RETOUCHER UNE IMAGE — recadrer, caviarder, annoter. § 5.2.

La logique, séparée de la fenêtre qui la pilote : c'est ce qui rend éprouvable
sans écran la seule chose qui puisse vraiment mal tourner ici — **le retour à
la pleine résolution.**

L'aperçu est réduit pour tenir sur l'écran ; le geste, lui, doit s'appliquer à
l'image d'origine. Appliquer le rectangle aux coordonnées de l'aperçu
masquerait à côté, d'autant plus loin que l'image est grande. Et **un
caviardage à côté est pire que pas de caviardage**, parce qu'on le croit fait.

Trois gestes, trois intentions distinctes :

    ⬛ caviarder  les pixels sont REMPLACÉS, pas recouverts d'un calque qu'un
                  lecteur curieux retirerait. Destructif à dessein.
    ✂ recadrer    ne garder qu'une zone. Ce qui sort du cadre ne part pas —
                  le moyen le plus sûr de ne pas transmettre quelque chose.
    🖍 annoter     un rectangle rouge et un libellé, pour DÉSIGNER sans masquer.
                  Ce n'est pas une protection, et il ne faut pas le croire.

Tout se passe en RAM : l'image entre en octets et ressort en octets. Un dossier
de captures est un dossier qu'on oublie de vider, et ce qu'il contiendrait n'a
rien à faire sur ce disque.
"""

from __future__ import annotations

import io
import logging
from typing import Optional, Sequence

logger = logging.getLogger("core.sas.outils.image")

CAVIARDER, RECADRER, ANNOTER = "caviarder", "recadrer", "annoter"
OUTILS = (CAVIARDER, RECADRER, ANNOTER)

LIBELLES = {
    CAVIARDER: "⬛ Caviarder",
    RECADRER: "✂ Recadrer",
    ANNOTER: "🖍 Annoter",
}

AIDES = {
    CAVIARDER: "Trace un rectangle : la zone est NOIRCIE définitivement dans "
               "l'image envoyée. Les pixels sont remplacés, pas recouverts.",
    RECADRER: "Trace un rectangle : SEULE cette zone est conservée. Le reste "
              "de l'image ne partira pas du tout.",
    ANNOTER: "Trace un rectangle : il est encadré en rouge avec un libellé, "
             "pour désigner sans rien masquer. Ce n'est PAS une protection.",
}

# En deçà, c'est un clic et non un tracé. Sans ce seuil, un clic maladroit
# poserait un rectangle d'un pixel qu'on ne verrait pas et qui compterait
# pourtant comme un geste.
COTE_MIN = 4
UNDO_MAX = 20


def ouvrir(octets: bytes):
    """L'image, en pleine résolution. Lève si elle est illisible."""
    from PIL import Image
    return Image.open(io.BytesIO(octets)).convert("RGB")


def encoder(img) -> bytes:
    """En PNG, sans passer par le disque."""
    tampon = io.BytesIO()
    img.save(tampon, format="PNG")
    return tampon.getvalue()


def echelle_de(largeur: int, hauteur: int, max_l: int, max_h: int) -> float:
    """Le facteur d'affichage. Jamais > 1 : on ne grossit pas une image."""
    if largeur <= 0 or hauteur <= 0:
        return 1.0
    return min(max_l / largeur, max_h / hauteur, 1.0)


def boite_pleine(x0: float, y0: float, x1: float, y1: float, *,
                 echelle: float, largeur: int, hauteur: int
                 ) -> Optional[tuple[int, int, int, int]]:
    """Deux points de l'APERÇU → un rectangle de l'image d'origine.

    Rend `None` quand c'était un clic. Le rectangle est normalisé (on peut
    tracer dans n'importe quel sens) et borné à l'image : un tracé qui déborde
    du cadre ne doit pas produire de coordonnées négatives, que Pillow
    interprète depuis l'autre bord — le masque se poserait alors à l'opposé de
    ce qu'on visait.
    """
    if abs(x1 - x0) < COTE_MIN or abs(y1 - y0) < COTE_MIN:
        return None
    s = echelle or 1.0
    gauche = max(0, min(x0, x1) / s)
    haut = max(0, min(y0, y1) / s)
    droite = min(largeur, max(x0, x1) / s)
    bas = min(hauteur, max(y0, y1) / s)
    if droite <= gauche or bas <= haut:
        return None
    return (int(round(gauche)), int(round(haut)),
            int(round(droite)), int(round(bas)))


def caviarder(img, boite: Sequence[int]):
    """Noircit la zone. **Les pixels sont remplacés.**"""
    from PIL import ImageDraw
    copie = img.copy()
    ImageDraw.Draw(copie).rectangle(tuple(boite), fill="black")
    return copie


def recadrer(img, boite: Sequence[int]):
    """Ne garde que la zone. Ce qui sort du cadre ne part pas."""
    return img.crop(tuple(int(v) for v in boite))


def annoter(img, boite: Sequence[int], libelle: str = ""):
    """Encadre en rouge, et écrit le libellé au-dessus.

    Ne masque RIEN : c'est un outil de désignation, et le confondre avec le
    caviardage ferait envoyer en clair ce qu'on croyait avoir couvert.
    """
    from PIL import ImageDraw
    copie = img.copy()
    d = ImageDraw.Draw(copie)
    d.rectangle(tuple(boite), outline="red", width=3)
    if libelle:
        d.text((boite[0], max(0, boite[1] - 14)), str(libelle), fill="red")
    return copie


def appliquer(img, outil: str, boite: Sequence[int], libelle: str = ""):
    """Le geste demandé. Un outil inconnu ne touche à RIEN.

    Retomber sur `caviarder` paraîtrait prudent et serait faux : l'utilisateur
    verrait un masque là où il voulait recadrer, et croirait le reste envoyé.
    """
    if outil == CAVIARDER:
        return caviarder(img, boite)
    if outil == RECADRER:
        return recadrer(img, boite)
    if outil == ANNOTER:
        return annoter(img, boite, libelle)
    logger.warning("🖼 geste inconnu « %s » — l'image n'est pas touchée", outil)
    return img


__all__ = ["CAVIARDER", "RECADRER", "ANNOTER", "OUTILS", "LIBELLES", "AIDES",
           "COTE_MIN", "UNDO_MAX", "ouvrir", "encoder", "echelle_de",
           "boite_pleine", "caviarder", "recadrer", "annoter", "appliquer"]
