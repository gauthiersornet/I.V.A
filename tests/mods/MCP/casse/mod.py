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
"""Il lève à la construction. Un mod qui plante tombe SEUL — § 18.2.

Aucune exception ne doit remonter du registre : elle deviendrait la panne de la
session, alors que c'est la panne d'un module — et l'utilisateur chercherait le
remède au mauvais endroit.
"""

from core import contrats as ct


class Mod(ct.ServiceMCP):
    ID = "casse"

    def __init__(self, config, hote):
        raise RuntimeError("pilote introuvable")

    def outils(self):
        return []

    def appeler(self, nom, arguments):
        return ct.Resultat.refus("jamais construit")
