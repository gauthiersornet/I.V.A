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
"""L'ÉCHELLE D'INTERRUPTION — § 6.2 de `docs/briefing_tour_decouple.md`.

Aujourd'hui, interrompre la voix est un interrupteur : 1,2 s de parole lèvent
une coupure FERME du tour entier, outils compris. Un « ah d'accord » dit par
politesse coûte donc la réponse, et l'on apprend à se taire pendant que la
machine parle — c'est-à-dire à renoncer au plein duplex.

Ce module est l'échelle qui remplace cet interrupteur, **derrière une case
décochée**. Quatre gestes, dans cet ordre :

    BAISSER     dès la collision. La voix baisse, elle ne s'arrête pas. Un
                mot d'écoute ne coûte alors rien du tout.
    PAUSE       si la parole dure plus que `interruption_ecoute_ms`. La voix
                se tait POUR ENTENDRE : voix tue, il n'y a plus de collision,
                et c'est le seul moment où l'on sait vraiment qui parle.
    REPRENDRE   la parole a cessé, ou c'était un bruit. La lecture repart à la
                phrase qu'elle venait de dire.
    SAUTER      l'utilisateur insiste. Ce qui restait à lire est jeté, et ce
                qu'il a dit part au modèle sous l'enveloppe du § 6.2.

**Deux critères font sauter la lecture, et le premier atteint décide** (§ 6.2,
points 4 et 5) :

  • le **CUMUL** de la durée de parole confirmée sur cette lecture dépasse
    `interruption_cumul_ms` ;
  • le **NOMBRE** de coupures atteint `interruption_coupures_max`.

Trois choix que le briefing laissait ouverts, et qui sont tranchés ici :

**① Ce qui n'a pas été confirmé ne compte pour rien.** Ni dans le cumul, ni
dans le compte. C'est la règle du § 6.2 ter : une salve qui s'arrête avant la
pause, ou qui ne reprend pas après elle, était un bruit ou notre propre voix
captée par le micro. La compter ferait jeter des lectures sur de la
réverbération — c'est-à-dire exactement le défaut que la pause existe pour
supprimer.

**② La salve confirmée compte ENTIÈRE**, y compris les quelques centaines de
millisecondes dites avant la pause. « Le cumul de la durée de parole dite
par-dessus cette lecture » se lit ainsi, et sans cela une parole d'une seconde
et demie ne dépasserait jamais un seuil à neuf cents millisecondes.

**③ À l'instant de la confirmation, c'est le COMPTE qui est regardé d'abord.**
Les deux critères se croisent là : la confirmation est l'événement qui fait
avancer le compte d'une unité, et c'est au même instant que la durée de la
salve entre au cumul. Le compte est une grandeur discrète, atteinte À CET
INSTANT ; le cumul, lui, n'est connu qu'au fil des trames. On nomme donc celui
qui vient d'être atteint.

    CONSÉQUENCE MESURÉE, ET ELLE INTÉRESSE LE RÉGLAGE : avec les défauts
    (400 / 900 / 3), le plafond de coupures ne tranche que si les deux
    premières coupures tiennent ensemble sous le cumul — soit moins de 450 ms
    chacune, quand il en faut déjà plus de 400 pour provoquer une pause. La
    bande est étroite : 0,42 s à 0,45 s. Au-delà, le cumul arrive toujours le
    premier. Pour que les DEUX critères servent vraiment, il faut relever
    `interruption_cumul_ms` ou abaisser `interruption_coupures_max` à 2.
    (§ 6.2 point 5 : « pour savoir après quelques séances si les deux
    servent ».)

**Et le cumul FUIT** (§ 6.2 point 4) : il s'oublie pendant que la voix lit sans
être coupée. Sans cela, trois « mm » espacés sur une réponse d'une minute
finiraient par la jeter.

Enfin, la transcription confirme ce que la durée a décidé (§ 6.4 point 1) :
`classer()` reconnaît trois classes de parole — arrêt, attente, mot d'écoute —
sur le modèle de `voix/arbitrage.py`, et avec sa normalisation.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

# RE-EXPORTÉ, et c'est délibéré : le vocabulaire du risque
# appartient aux contrats, mais c'est ici qu'on s'en sert.
from core.contrats import a_effet                   # noqa: F401
from core.voix import moteurs as mt
from core.voix.arbitrage import normaliser

logger = logging.getLogger("core.voix.echelle")

# LES GESTES. Ce que la VOIX fait — et rien d'autre : ce que le modèle devient
# est une décision séparée (§ 6.2 point 8), prise ailleurs.
RIEN, BAISSER, PAUSE, REPRENDRE, REMONTER, SAUTER = (
    "rien", "baisser", "pause", "reprendre", "remonter", "sauter")

# LEQUEL DES DEUX CRITÈRES A TRANCHÉ. Il part au journal : sans lui, on ne
# saura jamais après quelques séances si les deux servent.
CUMUL, COMPTE = "cumul", "compte"

# LES CLASSES DE PAROLE — § 6.4 point 1.
ECOUTE, ARRET, ATTENTE, AUTRE = "écoute", "arrêt", "attente", "autre"

# Les états de la machine. `TENUE` est celui qui manquait à ma première
# version : « en pause » et « en pause, et l'on sait que c'est bien
# l'utilisateur » ne sont pas le même état, et les confondre faisait compter
# les fausses alertes.
LIBRE, BAISSE, EN_PAUSE, TENUE = "libre", "baisse", "en_pause", "tenue"

# UNE TRAME DURE 32 MS, et c'est un fait d'audio, pas un réglage : 512
# échantillons à 16 kHz. C'est la granularité de tout ce qui se mesure ici.
TRAME_MS = mt.TRAME * 1000 // mt.SR

# CE QU'ON ENTEND, classe par classe, en forme NORMALISÉE (voir
# `arbitrage.normaliser`) : minuscules, sans accent, sans ponctuation. Les
# tournures à plusieurs mots passent avant les mots seuls.
MOTS_ARRET = ("tais toi", "taisez vous", "ca suffit", "la ferme",
              "stop", "chut", "silence", "arrete", "arretez", "non")
MOTS_ATTENTE = ("une seconde", "deux secondes", "une minute", "un instant",
                "attends", "attendez", "patiente", "seconde", "minute")
MOTS_ECOUTE = ("ah d accord", "ah oui", "d accord", "je vois", "tres bien",
               "oui", "ouais", "ok", "okay", "mm", "mmh", "hmm", "hum",
               "mhm", "voila", "exact")


def classer(texte: str, *, arret=MOTS_ARRET, attente=MOTS_ATTENTE,
            ecoute=MOTS_ECOUTE) -> str:
    """La classe d'un segment BREF — `AUTRE` quand ce n'en est aucune.

    **La classe ne se reconnaît que sur un segment qui ne contient RIEN
    d'autre**, et c'est la garde qui rend la règle utilisable. « Non » seul
    veut dire « arrête-toi » ; « non, ce n'est pas du tout ce que je voulais »
    est une demande, et la jeter sans rien envoyer serait perdre exactement ce
    que l'utilisateur tenait à dire. On retire donc les tournures reconnues du
    texte, et la classe n'est rendue que s'il ne reste plus rien.

    L'ARRÊT passe en premier : « ok stop » veut dire stop. Dans le doute entre
    se taire et continuer de parler, on se tait — c'est réversible, et
    continuer de parler par-dessus quelqu'un ne l'est pas.
    """
    t = normaliser(texte)
    if not t:
        return AUTRE
    # ON RETIRE LES TROIS LISTES, PUIS ON REGARDE CE QUI RESTE. La garde porte
    # sur le RESTE, la classe sur ce qu'on y a trouvé : « ok stop » veut dire
    # stop, et un mot d'écoute collé devant ne doit pas faire perdre l'arrêt.
    #
    # Première version : une liste à la fois, « rien ne doit rester ». Elle
    # rendait « autre » sur « ok stop » — le « ok » survivait au retrait des
    # mots d'arrêt et comptait pour du contenu. Mesuré au banc.
    if _reste_apres(t, tuple(arret or ()) + tuple(attente or ())
                    + tuple(ecoute or ())).strip():
        return AUTRE
    # DANS L'ORDRE D'URGENCE. Entre se taire et continuer de parler, on se
    # tait : c'est réversible, et l'inverse ne l'est pas.
    for classe, mots in ((ARRET, arret), (ATTENTE, attente),
                         (ECOUTE, ecoute)):
        if _reste_apres(t, mots).strip() != t.strip():
            return classe
    return AUTRE


def _reste_apres(normalise: str, mots) -> str:
    """Le texte privé des tournures de cette classe, les plus longues d'abord.

    Les plus longues d'abord, sinon « une seconde » laisserait traîner
    « une » — et le reste non vide ferait rater la classe.
    """
    t = normalise
    for mot in sorted((str(m).strip() for m in (mots or ()) if str(m).strip()),
                      key=len, reverse=True):
        cle = f" {normaliser(mot).strip()} "
        if cle.strip():
            while cle in t:
                t = t.replace(cle, " ")
    return t


def _entier(cfg, cle: str, defaut: int) -> int:
    try:
        return int(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _decimal(cfg, cle: str, defaut: float) -> float:
    try:
        return float(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _liste(cfg, cle: str, defaut) -> tuple:
    """Une liste de mots tapée à la main, séparée par des virgules.

    Vide ou illisible rend un tuple VIDE, et non le défaut : vider la case est
    une décision — « je ne veux pas de mots d'arrêt » — et la remplacer par le
    défaut ferait un réglage qu'on tourne et que rien ne lit.
    """
    try:
        brut = cfg.lire(f"core.{cle}", None)
    except Exception:                                         # noqa: BLE001
        return tuple(defaut)
    if brut is None:
        return tuple(defaut)
    if isinstance(brut, (list, tuple)):
        mots = [str(m).strip() for m in brut]
    else:
        mots = [m.strip() for m in str(brut).split(",")]
    return tuple(m for m in mots if m)


@dataclass
class Geste:
    """Ce que la voix doit faire, et pourquoi."""
    quoi: str = RIEN
    motif: str = ""
    ms_salve: int = 0
    cumul_ms: int = 0
    coupures: int = 0
    critere: str = ""


@dataclass
class Interrompue:
    """Ce qu'on dira au modèle d'une lecture jetée — § 6.2 point 3.

    Saisi À L'INSTANT DE LA COUPURE, et pas une trame plus tard : la lecture
    continue d'avancer, et `en_cours` n'existe plus une fois le pipeline rendu.
    """
    critere: str = ""
    motif: str = ""
    lues: list = field(default_factory=list)
    en_cours: str = ""
    restantes: list = field(default_factory=list)
    cumul_ms: int = 0
    coupures: int = 0


class Echelle:
    """La machine à états de l'interruption graduée. Une trame à la fois.

    Elle ne touche à rien : elle rend un geste, et c'est `Chaine._agir_echelle`
    qui parle au lecteur et au pipeline. C'est ce qui permet d'éprouver les
    onze scénarios du § 6.2 sans carte son ni modèle de voix.
    """

    def __init__(self, cfg, *, horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self._horloge = horloge
        self.journal = journal or logger
        self.ouvrir_lecture()

    # -- les réglages, relus à chaque fois ----------------------------------
    #
    # RELUS, ET NON FIGÉS À LA CONSTRUCTION. La chaîne naît au démarrage de la
    # session et vit jusqu'à son arrêt : un seuil résolu ici une fois pour
    # toutes serait un réglage qu'on tourne sans effet jusqu'au prochain
    # lancement. Ce dépôt a déjà payé cette faute trois fois.
    @property
    def seuil_ecoute_ms(self) -> int:
        return _entier(self.cfg, "interruption_ecoute_ms", 400)

    @property
    def seuil_cumul_ms(self) -> int:
        return _entier(self.cfg, "interruption_cumul_ms", 900)

    @property
    def coupures_max(self) -> int:
        return _entier(self.cfg, "interruption_coupures_max", 3)

    @property
    def oubli_s(self) -> float:
        return _decimal(self.cfg, "interruption_oubli_s", 10.0)

    @property
    def baisse(self) -> float:
        """Le niveau de la voix pendant une collision. Borné à [0, 1]."""
        return min(1.0, max(0.0, _decimal(self.cfg, "interruption_baisse",
                                          0.3)))

    @property
    def mots_arret(self) -> tuple:
        return _liste(self.cfg, "interruption_mots_arret", MOTS_ARRET)

    @property
    def mots_attente(self) -> tuple:
        return _liste(self.cfg, "interruption_mots_attente", MOTS_ATTENTE)

    @property
    def mots_ecoute(self) -> tuple:
        return _liste(self.cfg, "interruption_mots_ecoute", MOTS_ECOUTE)

    def classer(self, texte: str) -> str:
        """`classer()` avec les listes de CETTE configuration-ci."""
        return classer(texte, arret=self.mots_arret,
                       attente=self.mots_attente, ecoute=self.mots_ecoute)

    # -- l'état --------------------------------------------------------------
    def ouvrir_lecture(self) -> None:
        """Une lecture NEUVE. Cumul et compte repartent de zéro (§ 6.2 pt 4).

        C'est la lecture qui les porte, pas le tour : une réponse qu'on a
        laissée finir n'a pas à léguer ses trois « mm » à la suivante. Et c'est
        le seul endroit où ils se remettent à zéro, hors de l'oubli — y compris
        `_rouvrir_le_tour`, qui ne doit RIEN effacer ici : les phrases d'une
        même lecture se succèdent pendant qu'on la coupe, et chacune rouvre le
        tour du barge-in.
        """
        self._etat = LIBRE
        self._trames_salve = 0
        self._cumul = 0
        self._coupures = 0
        self._t_derniere = self._horloge()

    @property
    def etat(self) -> str:
        return self._etat

    @property
    def active(self) -> bool:
        """Une interruption est-elle en cours ? La voix n'est alors pas à son
        état de repos — baissée, ou tue — et quelqu'un doit la remettre."""
        return self._etat != LIBRE

    @property
    def baissee(self) -> bool:
        return self._etat == BAISSE

    @property
    def en_pause(self) -> bool:
        return self._etat in (EN_PAUSE, TENUE)

    @property
    def cumul(self) -> int:
        """Les millisecondes de parole CONFIRMÉE sur cette lecture."""
        return self._cumul

    @property
    def coupures(self) -> int:
        return self._coupures

    @property
    def ms_salve(self) -> int:
        return self._trames_salve * TRAME_MS

    # -- le cœur -------------------------------------------------------------
    def trame(self, parle: bool, *, assistant_parle: bool,
              nous: Optional[bool] = False,
              droit: Optional[bool] = None,
              vad: Optional[bool] = None) -> Geste:
        """Une trame de plus. Rend le geste à faire — souvent `RIEN`.

        Les trois entrées de jugement sont celles du barge-in, et elles se
        lisent de la même façon (`core/voix/bargein.py`) :

          `nous`  — `True` notre écho, `False` quelqu'un d'autre, `None` doute.
                    Le doute COMPTE ici comme de la parole : pendant la
                    lecture, presque toute trame est douteuse — le micro
                    entend un mélange des deux voix — et exiger la certitude
                    reviendrait à demander la réponse avant d'avoir posé la
                    question. C'est tout le propos de la pause.
          `droit` — celui qu'on entend a-t-il le droit d'interrompre.
          `vad`   — cette trame-ci SONNE-t-elle. `parle` dit seulement qu'un
                    segment est ouvert, et il le reste pendant toute la traîne
                    de silence : le compter pour de la parole remplissait le
                    cumul aussi vite qu'un vrai mot.
        """
        if nous is True:
            # Notre propre écho. On ne compte rien et l'on n'efface rien :
            # l'utilisateur peut parler PAR-DESSUS.
            return self._geste(RIEN, "écho de la synthèse")

        if droit is False and (assistant_parle or self.active):
            # UNE VOIX SANS DROIT NE FAIT PAS MÊME BAISSER LA VOIX. Ce serait
            # lui donner par le bruit ce qu'on lui refuse au carnet.
            #
            # `self.active` en plus d'`assistant_parle`, et c'est la
            # différence avec le barge-in : pendant la pause, l'assistant NE
            # PARLE PLUS — c'est nous qui l'avons tu. Sans cette seconde
            # moitié, la voix refusée reprendrait la main à l'instant précis
            # où la pause lui ouvre une fenêtre propre.
            return self._geste(RIEN, "voix sans droit d'interrompre")

        # LA TRAÎNE DE SILENCE N'EST PAS DE LA PAROLE. Absent, `vad` retombe
        # sur `parle` : un appelant sans VAD sous la main n'est pas rendu
        # sourd, c'est le comportement d'avant.
        actif = parle if vad is None else bool(vad)

        if self._etat == LIBRE:
            return self._au_repos(parle, assistant_parle, actif)
        if self._etat == BAISSE:
            return self._baissee(parle, actif)
        if self._etat == EN_PAUSE:
            return self._en_pause_(parle, actif)
        return self._tenue(parle, actif)

    # -- les quatre états ----------------------------------------------------
    def _au_repos(self, parle: bool, assistant_parle: bool,
                  actif: bool) -> Geste:
        """Rien en cours. On guette la COLLISION, et l'on oublie en attendant."""
        if not actif:
            self._oublier_le_temps_passant(assistant_parle)
            return self._geste(RIEN)
        if not assistant_parle:
            # HORS LECTURE, RIEN NE CHANGE DANS CE CHANTIER (§ 6.1) : une
            # parole dite pendant que l'assistant se tait est un AJOUT, pas une
            # interruption, et elle suit le chemin d'aujourd'hui.
            return self._geste(RIEN, "hors lecture")
        self._etat = BAISSE
        self._trames_salve = 1
        return self._geste(BAISSER, "collision")

    def _baissee(self, parle: bool, actif: bool) -> Geste:
        """La voix a baissé. Reste-t-on sous le mot d'écoute, ou faut-il taire ?"""
        if not actif:
            if parle:
                # Un creux entre deux mots : on ne remonte pas pour autant, la
                # salve n'est pas finie.
                return self._geste(RIEN)
            # LA SALVE S'ARRÊTE AVANT LA PAUSE : c'était un mot d'écoute. La
            # voix REMONTE, et elle ne répète rien — on ne l'avait pas tue.
            self._etat = LIBRE
            self._trames_salve = 0
            self._t_derniere = self._horloge()
            return self._geste(REMONTER, "mot d'écoute — rien n'est compté")
        self._trames_salve += 1
        if self.ms_salve >= self.seuil_ecoute_ms:
            self._etat = EN_PAUSE
            self.journal.info("🎚 pause — %d ms de parole par-dessus la "
                              "lecture ; on se tait pour entendre",
                              self.ms_salve)
            return self._geste(PAUSE, "on se tait pour entendre")
        return self._geste(RIEN)

    def _en_pause_(self, parle: bool, actif: bool) -> Geste:
        """LA PAUSE SERT À VÉRIFIER — § 6.2 ter. Voix tue, plus de collision."""
        if not actif:
            if parle:
                return self._geste(RIEN)
            # PLUS RIEN APRÈS LA PAUSE : c'était un bruit, ou notre propre voix
            # captée par le micro. Rien n'entre ni dans le cumul ni dans le
            # compte, et la lecture reprend la phrase qu'elle venait de dire.
            self._etat = LIBRE
            self._trames_salve = 0
            self._t_derniere = self._horloge()
            self.journal.info("🎚 fausse alerte — rien après la pause ; la "
                              "lecture reprend et rien n'est compté")
            return self._geste(REPRENDRE, "fausse alerte — on reprend")
        # ENCORE DE LA PAROLE : c'est bien l'utilisateur. On écoute, et tout ce
        # qu'il dit est gardé — y compris ce qui a été capté pendant la baisse.
        self._etat = TENUE
        self._trames_salve += 1
        self._coupures += 1
        if self._coupures >= self.coupures_max:
            # LE COMPTE EST REGARDÉ D'ABORD, et le docstring du module dit
            # pourquoi : il est atteint À CET INSTANT, le cumul de cette
            # salve-ci ne l'est qu'au fil des trames.
            return self._sauter(COMPTE)
        # LA SALVE COMPTE ENTIÈRE, les millisecondes d'avant la pause comprises.
        self._cumul += self.ms_salve
        self.journal.info("🎚 interruption confirmée — coupure %d, cumul "
                          "%d ms", self._coupures, self._cumul)
        if self._cumul > self.seuil_cumul_ms:
            return self._sauter(CUMUL)
        return self._geste(RIEN, "interruption confirmée")

    def _tenue(self, parle: bool, actif: bool) -> Geste:
        """On écoute l'utilisateur. Le cumul monte, trame à trame."""
        if not actif:
            if parle:
                return self._geste(RIEN)
            # LA PAROLE EST FINIE et aucun critère n'a sauté : la lecture
            # reprend à la phrase qu'elle venait de dire, et ce qui a été dit
            # est GARDÉ, pas envoyé (§ 6.2 point 3).
            self._etat = LIBRE
            self._trames_salve = 0
            self._t_derniere = self._horloge()
            return self._geste(REPRENDRE, "fin de la parole — on reprend")
        self._trames_salve += 1
        self._cumul += TRAME_MS
        if self._cumul > self.seuil_cumul_ms:
            return self._sauter(CUMUL)
        return self._geste(RIEN)

    # -- sauter, et oublier --------------------------------------------------
    def _sauter(self, critere: str) -> Geste:
        """La lecture saute. On DIT lequel des deux critères a tranché."""
        self.journal.info(
            "🎚 la lecture saute — critère « %s » (cumul %d ms, %d coupure(s) ;"
            " seuils %d ms / %d)", critere, self._cumul, self._coupures,
            self.seuil_cumul_ms, self.coupures_max)
        g = self._geste(SAUTER, f"critère « {critere} »", critere=critere)
        # ON REPART AU REPOS. Sans cela le saut se redéclarerait à chaque
        # trame : trente lignes « la lecture saute » pour une seule décision,
        # et autant de messages envoyés au modèle.
        self._etat = LIBRE
        self._trames_salve = 0
        self._t_derniere = self._horloge()
        return g

    def _oublier_le_temps_passant(self, assistant_parle: bool) -> None:
        """LE CUMUL FUIT — § 6.2 point 4.

        Il se vide pendant que la voix lit SANS ÊTRE COUPÉE. Sans cela, trois
        « mm » espacés sur une réponse d'une minute finiraient par la jeter :
        le cumul mesurerait la durée de la réponse autant que l'insistance de
        l'utilisateur.

        Le délai ne court que pendant la lecture, et c'est voulu : si
        l'assistant se tait, il n'y a rien à interrompre et rien à oublier.
        """
        if not assistant_parle:
            return
        if not (self._cumul or self._coupures):
            return
        if self._horloge() - self._t_derniere < self.oubli_s:
            return
        self.journal.info("🎚 %d ms et %d coupure(s) oubliées — la voix a lu "
                          "%.0f s sans être coupée", self._cumul,
                          self._coupures, self.oubli_s)
        self._cumul = 0
        self._coupures = 0
        self._t_derniere = self._horloge()

    def _geste(self, quoi_: str, motif: str = "", critere: str = "") -> Geste:
        return Geste(quoi=quoi_, motif=motif, ms_salve=self.ms_salve,
                     cumul_ms=self._cumul, coupures=self._coupures,
                     critere=critere)


__all__ = ["Echelle", "Geste", "Interrompue", "a_effet", "classer",
           "RIEN", "BAISSER", "PAUSE", "REPRENDRE", "REMONTER", "SAUTER",
           "CUMUL", "COMPTE", "ECOUTE", "ARRET", "ATTENTE", "AUTRE",
           "LIBRE", "BAISSE", "EN_PAUSE", "TENUE", "TRAME_MS",
           "MOTS_ARRET", "MOTS_ATTENTE", "MOTS_ECOUTE"]
