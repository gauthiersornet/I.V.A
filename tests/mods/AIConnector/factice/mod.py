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
"""Un connecteur factice — la surface du § 7.1, sans réseau.

Il porte les deux choses qui distinguent un connecteur d'un MCP :

  • `garanties()`, le VERROU de la session sans trace (§ 7.3) — un fait
    déclaré, pas une question posée ;
  • `OUTILS_INTERNES`, les outils de son SDK, déclarés avec leurs MÉTA et non
    comme des noms nus (§ 3.6). Un nom nu ne dirait ni le risque, ni le genre
    remonté, ni ce qu'il faut afficher — exactement ce que le § 3.3 interdit au
    corps de deviner.
"""

from core import contrats as ct


class Mod(ct.ConnecteurIA):
    ID = "factice"

    OUTILS_INTERNES = [
        {"nom": "Bash", "risque": ct.EXECUTION, "portee": ct.LOCALE,
         "droits": ["executer"], "genre_retour": ct.TEXTE,
         "hors_sas": True, "accord_humain": True, "memorisable": False},
        {"nom": "Read", "risque": ct.LECTURE, "portee": ct.LOCALE,
         "droits": ["lire_fichier"], "genre_retour": ct.TEXTE,
         "hors_sas": True},
    ]

    @classmethod
    def schema_config(cls):
        return [
            {"cle": "modele", "type": "choix", "libelle": "Modèle",
             "dynamique": True, "options": [], "regime": "reconnexion",
             "attente": "(relevé à l'ouverture)"},
            {"cle": "sans_trace", "type": "booleen",
             "libelle": "Exiger une session sans trace", "defaut": True,
             "regime": "reconnexion"},
        ]

    def demarrer(self):
        self.outils_recus = []
        self.tours = 0
        return True, ""

    def garanties(self):
        # Si l'utilisateur exige la session sans trace et que le service ne
        # sait pas la donner, le corps ne déclare rien et DÉTRUIT la
        # passerelle (§ 7.3). Ici on obéit au réglage pour que le banc puisse
        # éprouver les deux branches.
        exige = self.config.get("sans_trace", True)
        return {"sans_trace": True if exige else "impossible"}

    def capacites_media(self):
        return {"texte": "natif", "image": "natif", "fichier": "non"}

    def rafraichir(self, cle):
        if cle == "modele":
            return ["petit", "grand"], "grand"
        return None

    def declarer_outils(self, outils):
        # Chez un connecteur textuel, déclarer coûte plusieurs tours et peut
        # ÉCHOUER : d'où le tuple, et non `None` (§ 7.1).
        self.outils_recus = list(outils)
        return True, f"{len(self.outils_recus)} outil(s) déclarés"

    def envoyer(self, tour):
        self.tours += 1
        yield ct.Parole(f"reçu : {tour.texte}")
        if "outil" in tour.texte:
            yield ct.AppelOutil(id=f"a{self.tours}", nom="poste.presse_papier_lire",
                                arguments={})
        yield ct.Fin("")

    def repondre_outils(self, resultats):
        # Renvoyer un résultat PRODUIT la suite de la conversation : d'où un
        # flux en retour, le même que `envoyer()` (§ 7.1).
        for id_appel, res in resultats:
            yield ct.Parole(f"{id_appel} → {res.texte or res.motif}")
        yield ct.Fin("")

    def coller_media(self, genre, octets, nom):
        # Ni fichier écrit, ni presse-papier du poste touché (§ 7.4).
        self.dernier_media = (genre, len(octets), nom)
        return True, "collé en mémoire"
