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
"""Le FICHIER ISOLÉ — § 6.1.

Un MCP de quarante lignes ne mérite pas trois fichiers, et refuser le cas
simple ferait écrire des mods hors du système. En échange il n'a pas de
manifeste sur le disque : le registre en synthétise un, minimal, et **il
n'obtient AUCUN droit**. Un mod qui veut des droits écrit un manifeste — c'est
le prix de la Règle 2, et il est modique.
"""

from core import contrats as ct


class Mod(ct.ServiceMCP):
    ID = "horodateur"

    def outils(self):
        return [{"nom": "maintenant", "description": "Rend l'heure.",
                 "risque": ct.LECTURE, "genre_retour": ct.TEXTE}]

    def appeler(self, nom, arguments):
        return ct.Resultat(texte="il est l'heure")
