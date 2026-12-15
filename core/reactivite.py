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
"""COMBIEN DE TEMPS ENTRE LE DERNIER MOT ET LE PREMIER SON — l'instrument.

`docs/briefing_envoi_speculatif.md` § 6, étape 1 de son § 7. **Il observe et
il journalise. Il ne décide de rien, et aucune ligne de l'application ne lit
ce qu'il mesure.**

---- POURQUOI UN INSTRUMENT, ET PAS UNE MESURE DANS CHAQUE COUCHE ---------

Le gain qu'on cherche se formule en une soustraction — `t_premier_son(après)
− t_premier_son(avant)` — et il traverse QUATRE couches qui ne se connaissent
pas : la capture sait quand la personne s'est tue, la fenêtre quand la phrase
est partie, l'orchestrateur quand le modèle a commencé à répondre, le lecteur
quand un son est vraiment sorti de la carte. Aucune de ces quatre n'a de
raison légitime de connaître les trois autres, et leur faire passer un objet
de mesure de main en main changerait quatre signatures pour quelque chose qui
ne décide rien.

D'où la forme : **un point d'observation partagé**, branché une fois par
séance sur le journal, et que chacune des quatre appelle sans rien savoir des
autres. C'est assumé, et c'est le seul endroit du corps où un état global est
le bon choix — précisément parce qu'il est sans conséquence. Si demain une
décision devait se prendre sur ces chiffres, il faudrait les faire voyager
pour de bon.

---- LE ZÉRO EST LE DERNIER MOT ------------------------------------------

Les cinq instants s'écrivent en **millisecondes depuis la fin de parole**, et
`t_fin_parole` vaut donc zéro par construction. C'est voulu : le seul zéro que
l'utilisateur VIVE est l'instant où il a fini de parler. Compté depuis l'envoi,
on mesurerait la vivacité du modèle et l'on perdrait exactement la part qu'on
cherche à réduire — l'attente de la capture, qui est la plus longue.

Les quatre intervalles se lisent par soustraction, et chacun nomme son
responsable :

    t_confirmation                   la capture (silence_ms + décodage
                                     + rassemblement)
    t_envoi − t_confirmation         l'application
    t_premier_token − t_envoi        le modèle
    t_premier_son − t_premier_token  la synthèse
    t_premier_son                    **ce que la personne a attendu**

Ce qui n'est pas arrivé vaut `None`, jamais zéro. Un tour muet qui annoncerait
zéro milliseconde de latence serait la meilleure mesure du relevé, et elle
serait fausse — « je n'ai pas regardé » n'est pas « il n'y a rien »
(`REPRISE.md` § 4.5).

---- DEUX TOURS NE SE MANGENT PAS ----------------------------------------

Deux phrases rapprochées mettent le second message en attente pendant que le
premier vole. Le chronomètre tient donc DEUX états : celui qu'on parle
(`_prochain`, où s'accumulent les compteurs de l'étape 2) et celui qui vole
(`_courant`, qui reçoit les jetons et les sons). Un envoi qui survient avant la
fin du précédent **verse le précédent** avec le mot `doublé`, au lieu de
l'effacer en silence : les tours les plus intéressants de la séance de
référence sont précisément ceux où la personne a dû reparler.

---- IL NE FAIT JAMAIS TOMBER LA SÉANCE ----------------------------------

Même règle que `core/journal_session.py`, et pour la même raison : un
instrument qui fait tomber ce qu'il observe est une panne ajoutée à un outil
de diagnostic. On finirait par le décocher, ce qui est la seule façon sûre de
n'avoir aucune mesure.

---- ET JAMAIS DE CONTENU -------------------------------------------------

Ces lignes s'écrivent quoi que dise `core.journal_contenu`, qui est DÉCOCHÉ
sur ce poste. Elles n'ont donc pas le droit de porter un signe de ce qui a été
dit : les champs sont des nombres, à deux exceptions près — `depuis` et
`clos` — qui ne prennent leurs valeurs que dans les listes déclarées ici.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

logger = logging.getLogger("core.reactivite")

# Le nom de la ligne dans le journal de session.
QUOI = "reactivite"

# LES CINQ INSTANTS DU § 6, DANS L'ORDRE OÙ ILS ARRIVENT. L'ordre n'est pas
# cosmétique : c'est celui dans lequel on cherche une origine quand le premier
# manque, et c'est dans cet ordre qu'une ligne se lit.
INSTANTS = ("t_fin_parole", "t_confirmation", "t_envoi",
            "t_premier_token", "t_premiere_phrase", "t_premier_son")

# Ce qui se compte pendant que la personne parle — étape 2, § 4.1.
# `suites` et `reponses_interrompues` sont le PRIX du mode : une suite est un
# message de plus, et une réponse interrompue est un paquet de jetons de sortie
# payés pour rien. Le gain se lit sur `t_premier_son` ; sans ces deux-là, on ne
# saurait pas ce qu'il a coûté — et c'est la question du § 5 point 1.
COMPTEURS = ("envois_anticipes", "reprises", "suites",
             "reponses_interrompues")

# LESQUELS SE COMPTENT SUR LE TOUR QUI VOLE, et non sur celui qu'on parle.
#
# La distinction n'est pas cosmétique, et elle m'a coûté un critère rouge.
# `envois_anticipes` et `reprises` s'observent PENDANT qu'on parle, donc avant
# que ce tour-là ne parte : ils vont sur `_prochain`. Une suite et une réponse
# interrompue, elles, n'existent qu'APRÈS le premier envoi — le tour est déjà
# en vol, et `_prochain` a été consommé. Comptées sur `_prochain`, elles en
# recréaient un et atterrissaient sur la ligne du tour SUIVANT, qui n'avait
# rien interrompu du tout.
#
# Router par le NOM et non par un argument : un appelant qui oublie le drapeau
# écrit silencieusement dans la mauvaise ligne, et c'est le genre de faute
# qu'aucun banc ne voit si l'on ne l'éprouve pas exprès.
COMPTEURS_EN_VOL = ("suites", "reponses_interrompues")

# ----------------------------------------------------------------------------
# CE QUE LA LIGNE DIT DU SCELLEMENT — § 9.4 point 1
# ----------------------------------------------------------------------------
# La première séance mesurée a buté sur un chiffre qui ne dit pas sa cause.
# Entre le dernier mot et la confirmation : 8,5 à 9,6 s. Or DEUX mécanismes
# produisent cette durée-là, et ils appellent des réglages opposés :
#
#   • le rassembleur, qui accorde `rassemblement_inacheve_ms` (8 s) quand la
#     dernière phrase s'arrête au milieu ;
#   • la capture, qui prolonge le segment de `eou_patience_ms` (2,5 s) jusqu'à
#     `eou_max_prolongations` fois — soit jusqu'à 10 s de silence avant même
#     que le segment se ferme.
#
# Sans ces deux mots, on règle au hasard l'un des deux en croyant régler
# l'autre. Avec eux, la ligne nomme son coupable.
PATIENCE_NORMALE, PATIENCE_INACHEVEE = "normale", "inachevée"
PATIENCES = (PATIENCE_NORMALE, PATIENCE_INACHEVEE)

# LES TROIS INDICES DE `Chaine._phrase_inachevee`, dans leur ordre de
# consultation — du moins cher au plus cher.
CRITERE_FORME = "forme"            # les « … » que Whisper pose lui-même
CRITERE_CHUTE = "chute"            # la probabilité des derniers jetons
CRITERE_DETECTEUR = "détecteur"    # le modèle de fin de tour
CRITERES = (CRITERE_FORME, CRITERE_CHUTE, CRITERE_DETECTEUR)

# LES MOTS DE LA LIGNE, ET LEUR VOCABULAIRE. C'est la même garantie que `CLOS`
# et elle vaut plus encore ici : ces deux champs sont les SEULS de la ligne qui
# ne soient pas des nombres. Un mot libre y écrirait un jour ce qui vient
# d'être dit — et le journal de réactivité est précisément celui qui ne porte
# jamais de contenu.
MOTS = {"patience": PATIENCES, "critere_inacheve": CRITERES}

# Pourquoi la ligne s'est close. Un vocabulaire FERMÉ, et c'est ce qui garantit
# qu'aucune phrase de l'utilisateur ne peut s'y glisser.
CLOS_FINI = "fini"
CLOS_DOUBLE = "doublé"
CLOS_SEANCE = "séance terminée"
CLOS = (CLOS_FINI, CLOS_DOUBLE, CLOS_SEANCE)


class Chronometre:
    """Les instants d'un tour, et rien de plus. **Ne lève jamais.**

    Chaque méthode publique est appelée depuis un fil différent — capture,
    travail du tour, atelier de lecture — d'où le verrou. Il ne protège qu'un
    petit dictionnaire : l'écriture au journal se fait HORS du verrou, parce
    qu'elle touche le disque et que personne ne doit attendre derrière elle.
    """

    def __init__(self, trace=None, horloge=None,
                 journal: Optional[logging.Logger] = None):
        self.trace = trace
        self._horloge = horloge or time.monotonic
        self.journal = journal or logger
        self._verrou = threading.Lock()
        # Le tour qu'on PARLE : il n'existe parfois que par ses compteurs, si
        # la pause a été observée avant même que la phrase soit scellée.
        self._prochain: Optional[dict] = None
        # Le tour qui VOLE : celui qui recevra les jetons et les sons.
        self._courant: Optional[dict] = None
        # La dernière ligne versée — pour relire sans rouvrir le journal.
        self.dernier: dict = {}

    # ------------------------------------------------------------------
    @staticmethod
    def _neuf() -> dict:
        return {"instants": {}, "compteurs": {c: 0 for c in COMPTEURS},
                "mots": {m: "" for m in MOTS}}

    def _mien(self) -> dict:
        """Le tour en cours de parole, créé au besoin. **Sous verrou.**"""
        if self._prochain is None:
            self._prochain = self._neuf()
        return self._prochain

    # -- étape 2 : ce qui se compte pendant qu'on parle -----------------
    def compter(self, nom: str, n: int = 1) -> None:
        """Un événement de plus sur le tour qu'on est en train de dire.

        Un nom inconnu est journalisé et ignoré : une faute de frappe dans un
        compteur ne doit pas coûter la mesure de tout le tour.
        """
        try:
            with self._verrou:
                if nom in COMPTEURS_EN_VOL and self._courant is not None:
                    quel = self._courant
                else:
                    quel = self._mien()
                compteurs = quel["compteurs"]
                if nom not in compteurs:
                    self.journal.debug("⏱ compteur inconnu : %s", nom)
                    return
                compteurs[nom] += int(n)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ compteur %s : %s", nom, e)

    # -- § 9.4 : pourquoi le scellement a pris ce temps-là ---------------
    def scellement(self, patience: str = "", critere: str = "") -> None:
        """Quelle patience a servi, et quel indice l'a décidée.

        Appelé par la chaîne à l'instant du scellement, AVANT `parole_finie` :
        les deux décrivent le même battement, et celui-ci en donne la raison.

        **Un mot hors vocabulaire est refusé, pas corrigé.** C'est tout
        l'intérêt d'un vocabulaire fermé : il n'existe aucun chemin par lequel
        une phrase de l'utilisateur entre dans la mesure, pas même une faute de
        frappe dans un appelant. Le champ reste vide, et le journal dit lequel.
        """
        try:
            with self._verrou:
                mots = self._mien().setdefault(
                    "mots", {m: "" for m in MOTS})
                for nom, valeur in (("patience", patience),
                                    ("critere_inacheve", critere)):
                    v = str(valeur or "")
                    if not v:
                        continue
                    if v not in MOTS[nom]:
                        self.journal.debug("⏱ %s hors vocabulaire : %r",
                                           nom, v[:30])
                        continue
                    mots[nom] = v
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ scellement : %s", e)

    # -- étape 1 : les instants ------------------------------------------
    def parole_finie(self, silence_s: float = 0.0) -> None:
        """Le rassembleur vient de sceller. Pose la fin de parole ET la
        confirmation, qui sont le même battement vu de deux côtés.

        `silence_s` est le silence RÉEL, compté par l'écouteur en temps audio
        (§ 5.3 de `docs/scellement_en_vol.md`) : la fin de parole se déduit de
        lui, et non d'une horloge murale qui compterait le retard du fil de
        capture comme du silence.

        Un silence non fini — personne n'a jamais parlé — ne date rien : la
        fin de parole reste inconnue, et la confirmation devient l'origine.
        """
        try:
            maintenant = float(self._horloge())
            with self._verrou:
                instants = self._mien()["instants"]
                instants["t_confirmation"] = maintenant
                silence = float(silence_s)
                if silence == silence and 0.0 <= silence < 1e6:
                    instants["t_fin_parole"] = maintenant - silence
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ fin de parole : %s", e)

    def envoi(self, *, anticipe: bool = False) -> None:
        """La phrase part au modèle. C'est ici que le tour parlé devient le
        tour en vol — et que le précédent, s'il volait encore, est versé.

        `anticipe` — UN MORCEAU DE PLUS DU MÊME TOUR PARLÉ (§ 9.3, point 8 de
        la directive). Sans ce drapeau, chaque pause verserait une ligne sous
        le mot « doublé » : une phrase dite en cinq morceaux produirait cinq
        mesures, toutes fausses, et la séance deviendrait illisible. Avec lui,
        il n'y a toujours qu'UNE ligne par tour parlé, et `t_envoi` reste
        l'instant du PREMIER envoi — celui qu'on cherche, puisque c'est le
        moment où le modèle a commencé à travailler.

        Le compte des suites, lui, passe par `compter("suites")` : l'instant et
        le dénombrement sont deux faits distincts, et les mêler ferait du
        drapeau un compteur déguisé.
        """
        ligne = None
        try:
            with self._verrou:
                if anticipe and self._courant is not None:
                    # Le tour vole déjà : on ne le verse pas, et `setdefault`
                    # laisse `t_envoi` au premier morceau.
                    self._courant["instants"].setdefault(
                        "t_envoi", float(self._horloge()))
                    return
                if self._courant is not None:
                    ligne = self._rendre(self._courant, CLOS_DOUBLE)
                self._courant = self._prochain or self._neuf()
                self._prochain = None
                self._courant["instants"].setdefault(
                    "t_envoi", float(self._horloge()))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ envoi : %s", e)
        if ligne is not None:
            self._ecrire(ligne)

    def abandon(self) -> None:
        """La phrase ne partira pas — session arrêtée, cerveau absent.

        Ce qui était mesuré du côté de la parole est JETÉ, et rien n'est
        journalisé : il n'y a pas eu de tour. Le laisser en place le ferait
        hériter par le tour suivant, qui afficherait alors la latence de deux
        phrases — une mesure fausse, c'est-à-dire pire qu'une mesure absente.
        """
        try:
            with self._verrou:
                self._prochain = None
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ abandon : %s", e)

    def premier_token(self) -> None:
        """Le connecteur a rendu son premier événement — le modèle a commencé."""
        self._premier("t_premier_token")

    def premiere_phrase(self) -> None:
        """La première phrase ENTIÈRE est versée à la synthèse — § 9.4 point 2.

        Il sépare les deux attentes que `t_premier_son` additionnait : celle
        d'une phrase complète, pendant que le modèle écrit mot à mot, et celle
        du moteur de synthèse. Mesuré 1,7 à 3,8 s entre le premier jeton et le
        premier son : sans cet instant, on ne sait pas laquelle des deux on
        paie, donc on ne sait pas s'il faut toucher au découpage ou à Kokoro.
        """
        self._premier("t_premiere_phrase")

    def premier_son(self) -> None:
        """Un son sort vraiment de la carte. Daté au lecteur, pas à l'appel
        qui le demande : entre les deux il y a la synthèse, et c'est
        justement ce qu'on mesure."""
        self._premier("t_premier_son")

    def _premier(self, nom: str) -> None:
        # LE PREMIER GAGNE, et le tour doit déjà être parti. Un son prononcé
        # hors tour — la phrase d'accueil, un message du panneau — fausserait
        # la toute première mesure de chaque séance, celle qu'on lit en premier.
        try:
            with self._verrou:
                if self._courant is None:
                    return
                self._courant["instants"].setdefault(nom,
                                                     float(self._horloge()))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ %s : %s", nom, e)

    def fini(self, clos: str = CLOS_FINI) -> None:
        """Le tour est terminé : la ligne part au journal."""
        ligne = None
        try:
            with self._verrou:
                if self._courant is not None:
                    ligne = self._rendre(self._courant, clos)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ clôture : %s", e)
        if ligne is not None:
            self._ecrire(ligne)

    # -- quand la mesure survit à son tour ------------------------------
    #
    # `t_premier_son` se date au lecteur, DERRIÈRE la synthèse. Tant que
    # `tour()` attendait la voix, il était forcément posé avant la clôture.
    # Le tour découplé (`docs/briefing_tour_decouple.md` § 3.1) rend la main à
    # la fin de GÉNÉRATION : sur une réponse courte, ou derrière une lecture
    # précédente qui tient encore le verrou de parole, le tour finit avant le
    # premier son. Clore là écrirait `t_premier_son: null` sur un tour qui a
    # parlé — c'est-à-dire exactement la mesure qu'on cherche, perdue.
    #
    # La lecture clôt donc elle-même, plus tard. Mais entre-temps un second
    # tour a pu partir, et son envoi a déjà versé celui-ci sous le mot `doublé`
    # : une clôture tardive qui ne regarderait pas DE QUI elle parle fermerait
    # la ligne du tour suivant, à sa place et avant l'heure. D'où ces deux
    # méthodes, et le `is` qui les relie.
    def en_vol(self):
        """Le tour qui vole, pour celui qui s'engage à le clore plus tard."""
        try:
            with self._verrou:
                return self._courant
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ relevé du tour en vol : %s", e)
            return None

    def fini_de(self, tour, clos: str = CLOS_FINI) -> None:
        """Clôt CE tour-là — et seulement s'il vole encore. Sans effet sinon."""
        ligne = None
        try:
            with self._verrou:
                if tour is not None and self._courant is tour:
                    ligne = self._rendre(self._courant, clos)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏱ clôture différée : %s", e)
        if ligne is not None:
            self._ecrire(ligne)

    # ------------------------------------------------------------------
    def _rendre(self, tour: dict, clos: str) -> dict:
        """Le tour, en millisecondes depuis son origine. **Sous verrou.**"""
        self._courant = None
        instants = tour["instants"]
        # L'ORIGINE SE CHERCHE DANS L'ORDRE DU § 6. La fin de parole est le
        # bon zéro ; à défaut la confirmation, à défaut l'envoi. Sans aucun des
        # trois il n'y a pas de tour à mesurer.
        origine, depart = "", 0.0
        for nom in INSTANTS:
            if nom in instants:
                origine, depart = nom, instants[nom]
                break
        ligne = {nom: (None if nom not in instants
                       else int(round((instants[nom] - depart) * 1000.0)))
                 for nom in INSTANTS}
        ligne.update(tour["compteurs"])
        # LES MOTS APRÈS LES NOMBRES, et avec un repli : une ligne héritée
        # d'avant ce champ se rend quand même, vide, plutôt que de faire
        # tomber la clôture du tour qu'elle décrit.
        mots = tour.get("mots") or {}
        ligne.update({m: str(mots.get(m, "") or "") for m in MOTS})
        ligne["depuis"] = origine or INSTANTS[0]
        ligne["clos"] = clos if clos in CLOS else CLOS_FINI
        return ligne

    def _ecrire(self, ligne: dict) -> None:
        self.dernier = dict(ligne)
        trace = self.trace
        if trace is None:
            return
        try:
            trace.tracer(QUOI, **ligne)
        except Exception as e:                                # noqa: BLE001
            # MÊME RÈGLE QUE LE JOURNAL DE SESSION : un instrument qui fait
            # tomber la séance qu'il observe finit par être décoché, et c'est
            # la seule façon sûre de n'avoir aucune mesure.
            self.journal.debug("⏱ la mesure n'a pas pu s'écrire : %s", e)


# ============================================================================
# Le point d'observation de la séance
# ============================================================================
_LE = Chronometre()


def chrono() -> Chronometre:
    """Le chronomètre de la séance. Toujours un objet, jamais `None` : les
    quatre couches l'appellent sans avoir à se demander s'il existe."""
    return _LE


def brancher(trace, horloge=None, journal: Optional[logging.Logger] = None
             ) -> Chronometre:
    """Branche les mesures sur le journal de la séance qui s'ouvre.

    Rebranche sur un chronomètre NEUF plutôt que de remplacer la trace de
    l'ancien : une mesure à cheval sur deux séances n'a pas de sens, et son
    tour en vol appartenait à la séance d'avant.
    """
    global _LE
    _LE = Chronometre(trace=trace, horloge=horloge, journal=journal)
    return _LE


def debrancher() -> None:
    """Fin de séance : ce qui volait encore est versé, puis plus rien n'est
    mesuré jusqu'à la prochaine ouverture."""
    global _LE
    try:
        _LE.fini(CLOS_SEANCE)
    except Exception:                                         # noqa: BLE001
        pass
    _LE = Chronometre()


__all__ = ["Chronometre", "chrono", "brancher", "debrancher",
           "INSTANTS", "COMPTEURS", "CLOS", "CLOS_FINI", "CLOS_DOUBLE",
           "CLOS_SEANCE", "QUOI"]
