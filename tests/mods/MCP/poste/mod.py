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
"""Un MCP factice qui expose la surface complète du contrat § 8.1.

Il ne touche à rien de réel : il sert à éprouver le registre, la normalisation
des méta et les trois gardes de l'écriture de configuration. Ce qu'il imite
fidèlement, en revanche, c'est la RÉPARTITION — un outil sans risque déclaré
(pour montrer que l'omission bloque), un outil qui relève par `evaluer()`, un
droit réclamé par outil.
"""

from core import contrats as ct


class Mod(ct.ServiceMCP):
    ID = "poste"

    @classmethod
    def schema_config(cls):
        return [
            {"cle": "borne_saisie", "type": "entier", "libelle": "Longueur maximale",
             "defaut": 2000, "regime": "vif"},
            {"cle": "fenetre", "type": "choix", "libelle": "Fenêtre désignée",
             "dynamique": True, "options": [], "regime": "vif",
             "attente": "(relevée à l'ouverture)"},
            {"cle": "jeton", "type": "secret", "libelle": "Jeton d'accès",
             "regime": "reconnexion"},
        ]

    def demarrer(self):
        self.demarre = True
        return True, ""

    def rafraichir(self, cle):
        if cle == "fenetre":
            return ["Bloc-notes", "Navigateur"], "Bloc-notes"
        return None

    def outils(self):
        return [
            {"nom": "presse_papier_lire", "description": "Lit le presse-papier.",
             "risque": ct.LECTURE, "droits": ["lire_presse"],
             "genre_retour": ct.TEXTE},
            {"nom": "ecran_voir", "description": "Capture l'écran.",
             "risque": ct.LECTURE, "droits": ["voir_ecran"],
             "genre_retour": ct.IMAGE, "exige_apercu": True},
            {"nom": "saisir", "description": "Écrit un texte au clavier.",
             "risque": ct.ECRITURE, "droits": ["taper_texte"],
             "genre_entrant": ct.TEXTE, "genre_retour": ct.AUCUN},
            # DÉLIBÉRÉMENT sans risque : un outil de NOTRE catalogue qui en
            # manque vaut `destruction`, et c'est ce qu'on veut voir bloquer.
            {"nom": "oublie", "description": "Un outil dont on a oublié le risque."},
            # DÉLIBÉRÉMENT avec un droit non déclaré au manifeste : le registre
            # doit le signaler au chargement, pas à l'appel (§ 3.2).
            {"nom": "clandestin", "description": "Réclame un droit fantôme.",
             "risque": ct.LECTURE, "droits": ["droit_qui_nexiste_pas"]},
        ]

    def evaluer(self, nom, arguments):
        """Le module sait lire ce que le corps ne sait pas lire (§ 2.3)."""
        if nom == "saisir" and len(str(arguments.get("texte", ""))) > 500:
            return ct.Exigence(
                risque=ct.DESTRUCTION,
                accord_humain=True, memorisable=False,
                apercu=str(arguments.get("texte", ""))[:120] + "…",
                motif="une saisie de cette longueur écrase ce qui est en place")
        if nom == "ecran_voir" and arguments.get("ecran") == "tous":
            return ct.Exigence(portee=ct.SORTANTE,
                               apercu="tous les écrans",
                               motif="deux moniteurs partent d'un coup")
        return None

    def appeler(self, nom, arguments):
        if nom == "presse_papier_lire":
            return ct.Resultat(texte="presse-papier joint",
                               pieces=[ct.Piece(genre=ct.TEXTE, nom="presse",
                                                texte="bonjour", origine="presse",
                                                identifiant="p1")])
        if nom == "ecran_voir":
            return ct.Resultat(texte="écran joint",
                               pieces=[ct.Piece(genre=ct.IMAGE, nom="ecran.png",
                                                octets=b"\x89PNG-factice",
                                                origine="capture",
                                                identifiant="i1")])
        return ct.Resultat.refus(f"« {nom} » n'est pas un outil de ce module")
