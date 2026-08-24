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
"""Il démarre mal, et c'est tout l'intérêt.

Le catalogue part à l'ouverture de session et ne change plus. Si un mod dont
`demarrer()` a rendu (False, motif) restait au catalogue, le modèle appellerait
des outils qui échouent tous et conclurait à une panne réseau. « Griser dans
l'onglet » n'est pas « ne pas déclarer » — § 6.3.
"""

from core import contrats as ct


class Mod(ct.ServiceMCP):
    ID = "muet"

    def demarrer(self):
        return False, "le service distant n'a pas répondu"

    def outils(self):
        return [{"nom": "parler", "description": "Ne devrait jamais être déclaré.",
                 "risque": ct.LECTURE, "droits": ["parler"]}]

    def appeler(self, nom, arguments):
        return ct.Resultat.refus("jamais appelé")
