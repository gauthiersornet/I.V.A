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
"""La file UNIQUE de questions — § 3.5, règles 2 à 5.

Une seule file, **tous demandeurs et tous canaux confondus**. Le canal — écran
ou voix — est un ATTRIBUT de la question, pas une file séparée.

Ce fichier existe pour empêcher quatre défauts, tous constatés :

  • **Deux files.** L'archive en avait une pour l'écran et un créneau unique
    pour la voix. Deux questions pouvaient être posées ensemble, et l'on
    répondait à la seconde ce qui était destiné à la première.

  • **L'écrasement.** Armer une question vocale écrasait la précédente sans la
    résoudre : elle n'était ni annulée ni répondue, elle EXPIRAIT. Écraser
    n'est pas sérialiser.

  • **L'attente sans réveil.** La porte à l'écran attendait cinq minutes sur un
    verrou que rien n'interrompait, pendant que l'arbitrage, juste à côté,
    savait déjà se faire couper. Deux attentes du corps, deux comportements —
    et c'est la pièce de sécurité qui avait le mauvais.

  • **Le fil bloqué.** Une méthode bloquante appelée depuis le fil d'interface
    arrête la boucle qui devait justement afficher la question. Ici, celui qui
    POSE attend ; celui qui PRÉSENTE ne fait que passer.

Le contrat de fil, en une phrase : **`poser()` bloque son appelant, jamais
l'interface ; `prochaine()` et `repondre()` ne bloquent personne ; et aucun
verrou n'est tenu pendant une attente.**
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("core.porte.questions")

ECRAN, VOCAL = "ecran", "vocal"

# Genres de question — ils ne suivent pas les mêmes règles de silence (§ 4.5).
AUTORISATION = "autorisation"     # le silence ne vaut JAMAIS accord
ARBITRAGE = "arbitrage"           # idem : personne n'a choisi
EMBARQUEMENT = "embarquement"     # le silence retient un défaut PROTECTEUR
CONFIDENTIALITE = "confidentialite"

# UNE ANNONCE N'EST PAS UNE QUESTION, et c'est pourquoi elle a son genre.
#
# Elle ne demande rien, elle ne bloque personne, et son silence ne retient
# aucun défaut : elle MONTRE, puis s'efface. On l'a ajoutée le jour où le
# nombre à taper sur le téléphone — celui de la double authentification
# Microsoft, valable une minute — se perdait dans un journal qui défile.
# `arbitrer` aurait bloqué le fil qui doit continuer à surveiller la page ;
# `sonner` exige un droit que le connecteur ne déclare pas. Il manquait le
# geste le plus simple : dire quelque chose à l'écran.
ANNONCE = "annonce"

# Le pas de scrutation d'une attente. Court, parce que c'est lui qui décide en
# combien de temps un ⏹ se fait sentir ; pas trop, parce qu'on réveille un fil.
PAS_S = 0.02

# Le garde-fou d'une attente sans échéance déclarée. Ce n'est pas un délai de
# réponse : c'est la borne au-delà de laquelle on considère que personne ne
# viendra, pour qu'aucun fil ne reste pendu jusqu'à la fin de la session.
ECHEANCE_MAX_S = 300.0


@dataclass
class Question:
    """Ce qu'on demande, et par quel canal — le canal est un ATTRIBUT."""
    genre: str                        # AUTORISATION | ARBITRAGE | …
    titre: str = ""
    message: str = ""
    options: list[str] = field(default_factory=list)
    defaut: Optional[str] = None      # ce que le silence retient, si le genre
                                      # l'autorise (§ 4.5)
    apercu: str = ""                  # CE QUE L'UTILISATEUR VA LIRE (§ 2.3)
    motif: str = ""
    # LA LIGNE DE GRILLE QUI A SERVI À CHOISIR LE CANAL — déjà consommée.
    #
    # Elle se lit dans le vocabulaire FERMÉ du § 9 (`validation.ORIGINES`),
    # jamais dans celui, libre, d'une provenance de pièce. Le commentaire disait
    # « pour la grille » et laissait croire que la grille lisait ce champ : elle
    # ne l'a jamais lu — `mode_pour` est appelé AVANT, et rien ne relit ce qui
    # est rangé ici. Le garder sert au journal et à la relecture d'une décision ;
    # le laisser mentir a coûté un diagnostic entier.
    #
    # Vide = la question ne dépend d'aucune ligne. C'est le cas de
    # l'embarquement, dont le canal est l'écran par décision.
    origine: str = ""
    demandeur: str = "llm"            # llm | auto
    module: str = "core"              # qui demande — pour le journal (§ 3.5)
    canal: str = ECRAN
    delai: Optional[float] = None
    memorisable: bool = False         # peut-on proposer « toujours » ?
    id: int = 0
    # UNE ANNONCE PEUT AVOIR À ÊTRE RETIRÉE, et il faut alors savoir laquelle.
    #
    # Le nombre de la double authentification en est le cas : il vaut une
    # minute, et une fois la connexion approuvée il ne veut plus rien dire. La
    # bulle restait pourtant à l'écran jusqu'à son échéance, réclamant un geste
    # déjà fait — le genre de message qui apprend à ne plus lire les messages.
    #
    # `id` ne peut pas servir : il est attribué par la file, l'appelant ne le
    # connaît pas au moment de poser. La clé, elle, est CHOISIE par celui qui
    # annonce — c'est le même vocabulaire que la sonnette, qui s'en sert déjà
    # pour dédoublonner.
    cle: str = ""


@dataclass
class _Attente:
    question: Question
    fini: threading.Event
    boite: dict
    echeance: float
    presentee: bool = False


class Interrompue(Exception):
    """Non levée : documentée ici pour dire qu'on ne lève PAS.

    Une interruption rend `None`. Lever obligerait chaque module à savoir
    attraper quelque chose pour rester correct, et un module qui l'oublierait
    tomberait EN PANNE alors qu'il a simplement été interrompu — l'invariant 9
    exige que les trois issues restent distinctes.
    """


class _DrapeauLocal:
    """Le drapeau d'arrêt quand personne n'en fournit un. Deux niveaux (§ 4.2).

    Il existe pour que `FileQuestions` reste utilisable seule — dans un banc,
    dans un outil — sans traîner la moitié de l'application derrière elle. En
    séance, c'est l'`Interruption` de la voix qui est passée à sa place, et
    c'est tout l'objet du paramètre : **un seul drapeau dans l'application.**
    """

    def __init__(self):
        self._verrou = threading.Lock()
        self._tour = ""
        self._session = ""
        self._numero = 0

    def lever(self, motif: str, definitif: bool = False) -> None:
        with self._verrou:
            if definitif:
                self._session = motif or "interrompu"
            else:
                self._tour = motif or "interrompu"

    def ouvrir_tour(self) -> int:
        with self._verrou:
            if self._session:
                return -1
            self._tour = ""
            self._numero += 1
            return self._numero

    def leve(self) -> str:
        with self._verrou:
            return self._session or self._tour


class FileQuestions:
    """UNE file. Une question présentée à la fois. Jamais d'écrasement.

    **UN SEUL DRAPEAU D'ARRÊT DANS L'APPLICATION**, et il n'est pas ici.

    Cette file en tenait un deuxième, pour son compte, avec exactement la même
    règle des deux niveaux que l'`Interruption` de la voix. Deux drapeaux pour
    un seul fait, et il n'en existait qu'un seul moyen de les baisser tous les
    deux : personne ne l'avait câblé. Un ⏹ levait donc les deux, l'ouverture
    du tour suivant n'en baissait qu'un, et celui-ci restait levé **pour le
    reste de la séance**.

    Ce que ça donnait, constaté en séance et tenu pour trois pannes distinctes
    tant qu'on ne les avait pas rapprochées : chaque phrase de synthèse coupée
    à l'instant où elle commençait — on n'entendait plus rien ; la confirmation
    de 🔄 résolue toute seule en « Annuler » — on ne pouvait plus repartir ; et
    la question d'embarquement d'une capture d'écran rendue avant d'être posée
    — l'image ne partait jamais, sans que le collage y soit pour rien.

    Le drapeau se reçoit donc du dehors. La règle des deux niveaux vit à un
    seul endroit, et celui qui ouvre un tour les baisse tous.
    """

    def __init__(self, horloge: Callable[[], float] = time.monotonic,
                 pas: float = PAS_S, echeance_max: float = ECHEANCE_MAX_S,
                 interruption=None):
        self._verrou = threading.Lock()
        self._attentes: list[_Attente] = []
        self._en_cours: Optional[_Attente] = None
        self._ids = itertools.count(1)
        self._horloge = horloge
        self._pas = pas
        self._echeance_max = echeance_max
        # `lever(motif, definitif)`, `ouvrir_tour() -> int`, `leve() -> str` :
        # c'est tout ce qu'on lui demande, et `voix.parole.Interruption` les a.
        self._drapeau = interruption if interruption is not None \
            else _DrapeauLocal()

    # -- côté MODULE : on pose, et on attend ---------------------------------
    def poser(self, q: Question) -> Optional[str]:
        """Pose une question et attend. **Appelé depuis un fil de travail.**

        Rend l'option choisie, ou `None` — interrompu ou expiré. `None` n'est
        ni un accord ni un refus imputé à l'utilisateur (invariant 9).
        """
        motif = self.interrompu()
        if motif:
            # Rien ne s'ouvre pendant une coupure : la question apparaîtrait
            # après le ⏹ et paraîtrait en être la conséquence.
            return None

        fini = threading.Event()
        boite: dict[str, Any] = {"reponse": None, "motif": ""}
        delai = q.delai if q.delai is not None else self._echeance_max
        with self._verrou:
            q.id = next(self._ids)
            a = _Attente(q, fini, boite, self._horloge() + delai)
            self._attentes.append(a)

        # ─── AUCUN VERROU TENU À PARTIR D'ICI ───────────────────────────────
        # C'est la règle 1 du § 3.5, et c'est ici qu'elle se joue : le fil qui
        # présentera la question a besoin du verrou, et le tenir pendant
        # l'attente produirait l'interblocage qui ne se voit qu'en production.
        while not fini.wait(self._pas):
            if self.interrompu():
                self._resoudre(a, None, "interrompu")
                break
            if self._horloge() >= a.echeance:
                self._resoudre(a, None, "expiré")
                break
        return boite["reponse"]

    # -- côté INTERFACE : on prend, on présente, on répond --------------------
    def prochaine(self) -> Optional[Question]:
        """Confie AU PLUS UNE question, et rend la main immédiatement.

        Le présentateur affiche ou prononce, puis appellera `repondre()`. Rien
        n'est bloquant ici : c'est ce qui permet à la boucle d'interface de
        continuer à tourner pendant qu'un module attend.
        """
        with self._verrou:
            if self._en_cours is not None:
                # Une question en cours en BLOQUE une autre. Elle n'est jamais
                # écrasée : c'est toute la différence entre sérialiser et
                # remplacer.
                return None
            maintenant = self._horloge()
            while self._attentes:
                a = self._attentes[0]
                if a.fini.is_set():
                    self._attentes.pop(0)
                    continue
                if maintenant >= a.echeance:
                    self._attentes.pop(0)
                    self._poser_reponse(a, None, "expiré")
                    continue
                a.presentee = True
                self._en_cours = a
                self._attentes.pop(0)
                return a.question
            return None

    def repondre(self, id_question: int, choix: Optional[str]) -> bool:
        """Résout la question présentée. Rend faux si elle n'est plus là."""
        with self._verrou:
            a = self._en_cours
            if a is None or a.question.id != id_question:
                return False
            self._en_cours = None
        self._poser_reponse(a, choix, "")
        return True

    def en_cours(self) -> Optional[Question]:
        with self._verrou:
            return self._en_cours.question if self._en_cours else None

    def en_attente(self) -> int:
        with self._verrou:
            return len(self._attentes) + (1 if self._en_cours else 0)

    def entete(self) -> str:
        """« 2 sur 6 » — sans quoi on répond aux dernières sans lire (§ 10)."""
        with self._verrou:
            total = len(self._attentes) + (1 if self._en_cours else 0)
            return f"1 sur {total}" if total > 1 else ""

    # -- l'interruption ------------------------------------------------------
    def interrompre(self, motif: str, definitif: bool = False) -> int:
        """⏹ ou barge-in : résout TOUTES les questions pendantes.

        Rend le nombre de questions résolues. Chacune rend `None` à son
        appelant — **ni accord, ni refus** —, et le module lira le motif par
        `interrompu()`.

        Deux niveaux (§ 4.2) : `definitif` est l'arrêt de session, qui ne se
        relève jamais ; sinon c'est la coupure de tour, que l'ouverture du tour
        suivant lève. Les fondre ferait qu'une phrase efface un ordre d'arrêt.
        """
        motif = motif or "interrompu par l'utilisateur"
        self._drapeau.lever(motif, definitif)
        with self._verrou:
            a_resoudre = list(self._attentes)
            if self._en_cours is not None:
                a_resoudre.append(self._en_cours)
            self._attentes.clear()
            self._en_cours = None
        for a in a_resoudre:
            self._poser_reponse(a, None, motif)
        if a_resoudre:
            logger.info("⏹ %d question(s) pendante(s) résolue(s) : %s",
                        len(a_resoudre), motif)
        return len(a_resoudre)

    def reprendre(self) -> bool:
        """Ouvre un nouveau tour. L'arrêt de SESSION ne se relève pas.

        Quand le drapeau est partagé, ouvrir le tour ici l'ouvre AUSSI pour la
        voix et pour le reste : c'est le but, et c'est ce qui manquait.
        """
        return self._drapeau.ouvrir_tour() >= 0

    def interrompu(self) -> str:
        """Le motif, ou "". L'arrêt de session prime sur la coupure de tour."""
        return self._drapeau.leve()

    # -- interne -------------------------------------------------------------
    def _resoudre(self, a: _Attente, choix: Optional[str], motif: str) -> None:
        with self._verrou:
            if a in self._attentes:
                self._attentes.remove(a)
            if self._en_cours is a:
                self._en_cours = None
        self._poser_reponse(a, choix, motif)

    @staticmethod
    def _poser_reponse(a: _Attente, choix: Optional[str], motif: str) -> None:
        # Hors verrou : réveiller l'appelant ne doit rien tenir.
        if a.fini.is_set():
            return
        a.boite["reponse"] = choix
        a.boite["motif"] = motif
        a.fini.set()


__all__ = ["FileQuestions", "Question", "ECRAN", "VOCAL",
           "AUTORISATION", "ARBITRAGE", "EMBARQUEMENT", "CONFIDENTIALITE",
           "ANNONCE",
           "PAS_S", "ECHEANCE_MAX_S"]
