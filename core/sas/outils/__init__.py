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
"""Les OUTILS DE CONFIDENTIALITÉ — § 5.2, § 13.2.

Le feutre pour le texte, le recadrage pour l'image, la confirmation pour le
fichier. Ils vivent dans le corps et **jamais dans un mod** : un module capable
de remplacer le feutre est un module capable de ne rien masquer.

Chacun rend TROIS issues, et les fondre produit les deux fautes symétriques :

    le contenu retenu   l'utilisateur a masqué ce qu'il fallait
    None                il a rejeté — rien ne part, et c'est une DÉCISION
    ct.SANS_OUTIL       personne n'a pu répondre — c'est une PANNE, et
                        l'appelant applique le repli de son genre
"""

from core.sas.outils import caviardage_texte, image

__all__ = ["caviardage_texte", "image"]
