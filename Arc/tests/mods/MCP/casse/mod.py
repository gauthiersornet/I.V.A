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
