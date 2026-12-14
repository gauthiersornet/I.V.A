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
"""Les sources de l'utilisateur — § 4.5.

Veilleur de presse-papier, capture d'écran, file d'embarquement.

**Elles restent dans le corps parce qu'elles n'ont besoin d'aucun MCP.**
L'utilisateur copie, il parle, ça part : c'est le geste le plus fréquent de
l'application, et il ne peut pas dépendre d'un module décoché. `MCP/poste`
n'est pas le presse-papier de l'utilisateur — c'est le droit donné au MODÈLE
d'aller le lire de sa propre initiative. Couper `MCP/poste` ne retire rien au
bouton 📥.
"""

from core.sources.ecran import (LARGEUR_MAX, Capture, Moniteur, capturer,
                                moniteurs, numeros_voulus)
from core.sources.file import (DUREE_MAX_S, TOURS_MAX, Article,
                               FileEmbarquement, apercu_de)
from core.sources.presse import (FENETRE_DOUBLE_S, MEMOIRE_BATTEMENTS,
                                 PERIODE_S, Battement, Presse, Veilleur)

__all__ = ["Article", "Battement", "Capture", "FileEmbarquement", "Moniteur",
           "Presse", "Veilleur", "apercu_de", "capturer", "moniteurs",
           "numeros_voulus", "LARGEUR_MAX", "DUREE_MAX_S", "TOURS_MAX",
           "PERIODE_S", "MEMOIRE_BATTEMENTS", "FENETRE_DOUBLE_S"]
