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
"""COUPER LA PAROLE À LA MACHINE — et ne pas se couper soi-même. § 4.2.

Deux problèmes distincts, et les confondre donne une application soit sourde,
soit bègue.

**① Est-ce bien l'utilisateur ?** Le micro entend l'assistant. Sans garde, la
première syllabe prononcée coupe la phrase qu'on est en train de prononcer, et
l'application s'interrompt elle-même en boucle. `Echo` répond à cette question
seule, en comparant l'empreinte de ce qu'on entend à celle de la voix de
synthèse — et il ne suspecte l'écho que PENDANT la lecture et juste après : la
traîne de réverbération dure au-delà du dernier échantillon, mais pas dix
secondes. Passé ce délai, plus d'écho possible, et douter davantage rendrait
sourd.

**② Faut-il couper ?** `BargeIn` répond à celle-là, et en DEUX temps :

    pause RÉFLEXE      dès ~700 ms de parole, l'assistant se TAIT. Réversible :
                       la génération et la synthèse continuent en fond.
    coupure FERME      à ~3 s de parole effective, on coupe pour de bon.

Entre les deux, si l'utilisateur se tait, **la phrase interrompue se rejoue
depuis son début.** Un « oui », un « mhm » ou une chaise qui grince ne coûtent
plus la réponse — et reprendre au milieu d'un mot donnerait l'air d'avoir
bafouillé.

Et l'anti-oscillation, qui n'a l'air de rien : une pause annulée est une
FAUSSE ALERTE. Après chacune, plus aucune pause pendant un délai ; au-delà d'un
plafond, la pause réflexe est coupée pour le reste du tour. Sans cela, le micro
qui réentend la phrase rejouée produit pause / reprise / pause / reprise, en
boucle, jusqu'à ce qu'on éteigne.

Le seuil n'est pas le même selon que l'assistant PARLE ou se tait : quand il
réfléchit entre deux phrases, la main doit revenir plus vite — mais pas au
point qu'un bruit de 400 ms tue une réponse en cours de génération.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.bargein")

RIEN, PAUSE, COUPURE = "rien", "pause", "coupure"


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


# ============================================================================
# ① Est-ce bien l'utilisateur ?
# ============================================================================
class Echo:
    """Ce qu'on entend est-il notre propre voix ?

    Trois issues, comme partout où l'on identifie quelqu'un (invariant 9) :
    `True` (c'est nous), `False` (c'est quelqu'un d'autre), `None` (on ne sait
    pas). Fondre le doute dans l'un des deux donne les deux fautes
    symétriques : couper sa propre phrase, ou ne jamais laisser parler.
    """

    def __init__(self, cfg, *, empreinteur=None,
                 reference: Optional[Sequence[float]] = None,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self._empreinteur = empreinteur
        # L'empreinte de la voix de SYNTHÈSE. Sans elle, aucune comparaison
        # n'est possible et l'on s'en remet à la seule VAD.
        # `if reference` LÈVE sur un tableau numpy de plus d'un élément, et
        # c'est exactement ce que porte le carnet. Deuxième fois que cette
        # faute m'échappe dans ce fichier : on teste donc l'absence et la
        # LONGUEUR, jamais la vérité d'un tableau.
        self.reference = (list(reference) if reference is not None
                          and len(reference) else None)
        self.journal = journal or logger

    @property
    def veto(self) -> float:
        return _decimal(self.cfg, "echo_veto_similarity", 0.65)

    @property
    def garde_s(self) -> float:
        return _decimal(self.cfg, "echo_guard_s", 1.5)

    @property
    def marge(self) -> float:
        return _decimal(self.cfg, "bargein_contrast_margin", 0.10)

    def poser_reference(self, audio) -> bool:
        """Apprend la voix de synthèse à partir d'un extrait qu'ELLE a produit.

        À rappeler quand la voix change : garder l'empreinte de l'ancienne
        ferait prendre la nouvelle pour l'utilisateur, donc couper à chaque
        phrase.
        """
        if self._empreinteur is None:
            return False
        v = self._empreinteur.empreinte(audio)
        if v is None:
            return False
        self.reference = list(v)
        self.journal.info("🔊 voix de synthèse apprise — l'écho sera reconnu")
        return True

    def est_nous(self, audio, *, depuis_la_fin_s: float,
                 voix_connues: Optional[dict] = None) -> Optional[bool]:
        """`True` = notre écho. `False` = quelqu'un d'autre. `None` = doute."""
        if depuis_la_fin_s > self.garde_s:
            # **Plus d'écho possible.** L'assistant n'est suspecté que pendant
            # sa lecture et le temps de la réverbération. Douter au-delà
            # rendrait sourd à tout ce qui suit une réponse.
            return False
        if self.reference is None or self._empreinteur is None:
            # Aucune comparaison possible : on ne DÉCIDE pas. C'est à
            # l'appelant de choisir sa prudence, pas à ce module d'inventer.
            return None
        v = self._empreinteur.empreinte(audio)
        if v is None:
            return None
        sim_nous = similarite(v, self.reference)

        if voix_connues:
            # MODE DUEL : on connaît des voix d'utilisateurs. Le morceau va à
            # celle dont il est le plus proche, et l'écart tranche. Sous la
            # marge, c'est un DOUTE — on attend plus d'audio plutôt que de
            # parier.
            meilleure = max((similarite(v, ref)
                             for ref in voix_connues.values()), default=-1.0)
            ecart = meilleure - sim_nous
            if abs(ecart) < self.marge:
                return None
            if ecart >= 0:
                # L'utilisateur l'emporte : ce n'est pas nous. Aucun plancher
                # à exiger — « ce n'est pas l'assistant » reste vrai même si
                # celui qui parle n'est personne de connu.
                return False
            # NOUS L'EMPORTONS — MAIS ÊTRE LE PLUS PROCHE NE FAIT PAS ÊTRE LE
            # BON.
            #
            # Un `argmax` rend toujours quelqu'un, y compris quand personne ne
            # correspond. Une voix inconnue peut se trouver un peu plus proche
            # de la synthèse que des voix du carnet sans lui ressembler pour
            # autant — et conclure « c'est nous » ferait alors taire un
            # barge-in parfaitement légitime, au motif que le perdant était
            # encore plus loin.
            #
            # Le contraste départage ENTRE des candidats ; il ne dit pas si
            # l'un d'eux est réel. C'est le rôle du plancher, et il n'y a que
            # là qu'un seuil absolu ait un sens. En dessous, on ne conclut
            # pas : le doute laisse la pause faire son travail.
            return True if sim_nous >= self.veto else None

        if sim_nous >= self.veto:
            return True
        return False


def similarite(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosinus. `-1` quand l'un des deux est vide ou nul — jamais zéro, qui se
    lirait comme « orthogonaux », donc comme une mesure.

    **On teste la LONGUEUR, jamais la vérité du tableau.** `if not a` sur un
    `numpy.ndarray` de plus d'un élément lève « The truth value of an array
    with more than one element is ambiguous » — et pyannote rend justement des
    tableaux. Toute identification tombait donc dans le rattrapage de
    `Suivi.fenetre`, qui rendait « panne » : plus personne n'était reconnu,
    donc plus personne n'avait la parole, et l'on cherchait un défaut de
    carnet là où il n'y avait qu'un test écrit pour des listes.
    """
    if a is None or b is None:
        return -1.0
    n = len(a)
    if n == 0 or n != len(b):
        return -1.0
    produit = sum(float(x) * float(y) for x, y in zip(a, b))
    na = sum(float(x) * float(x) for x in a) ** 0.5
    nb = sum(float(y) * float(y) for y in b) ** 0.5
    if na <= 0.0 or nb <= 0.0:
        return -1.0
    return produit / (na * nb)


# ============================================================================
# ② Faut-il couper ?
# ============================================================================
@dataclass
class Verdict:
    quoi: str = RIEN
    motif: str = ""
    ms_parole: int = 0


class BargeIn:
    """La machine à états de l'interruption. Une trame à la fois."""

    def __init__(self, cfg, *, echo: Optional[Echo] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.echo = echo
        self._horloge = horloge
        self.journal = journal or logger
        self.ouvrir_tour()

    # -- les réglages, relus à chaque tour ----------------------------------
    @property
    def trames_reflexe(self) -> int:
        ms = _entier(self.cfg, "bargein_pause_ms", 700)
        return 0 if ms <= 0 else max(1, ms * mt.SR // 1000 // mt.TRAME)

    @property
    def trames_ferme(self) -> int:
        return max(1, _entier(self.cfg, "bargein_min_speech_ms", 3000)
                   * mt.SR // 1000 // mt.TRAME)

    @property
    def trames_silencieux(self) -> int:
        return max(1, _entier(self.cfg, "bargein_silent_min_ms", 1200)
                   * mt.SR // 1000 // mt.TRAME)

    @property
    def refroidissement_s(self) -> float:
        return _entier(self.cfg, "bargein_pause_cooldown_ms", 1500) / 1000.0

    @property
    def fausses_max(self) -> int:
        return _entier(self.cfg, "bargein_max_false_pauses", 2)

    # -- l'état --------------------------------------------------------------
    def ouvrir_tour(self) -> None:
        """Un tour commence. Le compteur de fausses alertes repart à zéro —
        c'est le SEUL endroit, sinon la pause réflexe coupée le resterait pour
        toute la session."""
        self._trames = 0
        # DEUX COMPTEURS, PARCE QU'IL Y A DEUX DÉCISIONS. Voir `trame` : la
        # pause est réversible et se contente d'une présomption ; la coupure
        # est définitive et exige une preuve.
        self._actives = 0
        self._en_pause = False
        self._fausses = 0
        self._reflexe_coupe = False
        self._refroidi_jusqu_a = 0.0
        # Le refus se DIT une fois par tour, pas à chaque trame : c'est ce qui
        # remplissait le fil de treize lignes identiques pour une seule
        # personne qui parlait.
        self._dit_sans_droit = False

    @property
    def en_pause(self) -> bool:
        return self._en_pause

    @property
    def ms_parole(self) -> int:
        return self._trames * mt.TRAME * 1000 // mt.SR

    @property
    def ms_actives(self) -> int:
        """Le temps où QUELQU'UN parlait sans que ce soit établi comme nous."""
        return self._actives * mt.TRAME * 1000 // mt.SR

    # -- le cœur -------------------------------------------------------------
    def trame(self, parle: bool, *, assistant_parle: bool,
              nous: Optional[bool] = False,
              droit: Optional[bool] = None,
              vad: Optional[bool] = None) -> Verdict:
        """Une trame de plus. `nous` vient d'`Echo` : `True`, `False`, `None`.

        `droit` dit si CELUI QU'ON ENTEND a le droit d'interrompre l'assistant :
        `True`, `False`, ou `None` quand on ne sait pas encore.

        **Le droit est une ENTRÉE, plus un filtre de sortie**, et c'est ce qui
        supprime la boucle. Il était consulté par l'appelant APRÈS coup : la
        pause réflexe était posée, journalisée, puis ignorée — et reposée à la
        trame suivante, treize fois de suite dans une seule séance. Une voix
        qu'on refuse d'écouter ne doit pas même faire hésiter la synthèse.

        **Le doute, lui, laisse passer la pause.** C'est délibéré : pendant que
        la synthèse joue, le micro entend un MÉLANGE des deux voix, et une
        empreinte prise là-dessus ne tranche rien. La pause est réversible et
        rend une fenêtre propre — c'est elle qui permet d'identifier, puis de
        rejouer la phrase si l'on s'est trompé.

        **Le défaut est `False` et non `None`**, et la distinction a coûté un
        banc rouge : `None` veut dire DOUTE — l'écho n'a pas su trancher — et
        non « personne n'a posé la question ». Les confondre faisait qu'un
        appelant sans filtre d'écho voyait chacune de ses trames traitée comme
        douteuse, donc jamais comptée : le barge-in ne coupait plus rien.
        Sans filtre d'écho, tout ce qu'on entend est l'utilisateur — c'est le
        comportement d'avant, et il est correct.

        Un DOUTE, lui, ne compte pas comme de la parole utilisateur et
        n'annule pas ce qui a été compté : c'est la seule lecture qui ne fasse
        ni couper à tort, ni ignorer quelqu'un qui insiste.
        """
        if nous is True:
            # Notre propre écho. On ne compte rien, et surtout on ne remet pas
            # à zéro : l'utilisateur peut parler PAR-DESSUS, et effacer son
            # avance à chaque bribe d'écho l'empêcherait de couper.
            return Verdict(RIEN, "écho de la synthèse", self.ms_parole)

        if droit is False and assistant_parle:
            # UNE VOIX SANS DROIT NE COUPE NI NE MET EN PAUSE. Traitée comme
            # l'écho : rien compté, rien remis à zéro — quelqu'un d'autorisé
            # peut parler par-dessus, et effacer son avance l'en empêcherait.
            #
            # `assistant_parle` seulement : le droit d'INTERROMPRE ne se
            # demande que s'il y a quelque chose à interrompre. Quand
            # l'assistant se tait, cette voix a le droit de PARLER — refuser de
            # l'écouter est un autre réglage, celui du rôle « ignorée », et il
            # s'applique sur la phrase, pas ici.
            if not self._dit_sans_droit:
                self._dit_sans_droit = True
                # LE MESSAGE COUVRE LES DEUX CAS, parce que l'appelant en a
                # deux : la voix est reconnue et son rôle ne l'autorise pas, OU
                # deux voix se disputent la fenêtre et l'on refuse de trancher
                # à pile ou face. Dire « pas le droit » dans le second ferait
                # chercher un réglage de rôle là où il n'y a qu'une hésitation.
                self.journal.info(
                    "🎙 on n'interrompt pas l'assistant : cette voix n'est pas "
                    "établie comme autorisée à le faire")
            return Verdict(RIEN, "voix sans droit d'interrompre",
                           self.ms_parole)

        if not parle:
            # Le SILENCE est du silence, quelle qu'ait pu être son origine —
            # et c'est lui qui décide qu'une pause était une fausse alerte.
            # Le traiter à part quand on doutait empêchait la phrase
            # interrompue de se rejouer.
            return self._silence()

        # LA TRAÎNE DE SILENCE N'EST PAS DE LA PAROLE, et les confondre faisait
        # couper la synthèse au moindre bruit.
        #
        # `parle` vient d'`Ecouteur.parle`, c'est-à-dire « un segment est
        # OUVERT ». Il le reste pendant toute la traîne — jusqu'à
        # `silence_ms`, une seconde et demie par défaut — parce que c'est ainsi
        # que l'écoute enjambe les creux entre deux mots. Compté ici, ce silence
        # remplissait le compteur aussi vite que de la parole. Relevé en séance,
        # et les trois lignes se suivent :
        #
        #   🎙 pause : 704 ms de parole attribuée à « on ne sait pas »
        #   🎧 bruit ignoré (96 ms de parole)
        #   🔊 fausse alerte — on reprend la phrase depuis son début
        #
        # Quatre-vingt-seize millisecondes de bruit, six cents de silence, et la
        # synthèse s'arrête puis se rejoue depuis le début. Un compteur qui
        # s'appelle `ms_parole` mesurait l'ouverture du segment.
        #
        # `vad` porte le verdict de la trame ELLE-MÊME. On continue de se fier à
        # `parle` pour la remise à zéro — c'est lui qui enjambe les creux, et
        # remettre à zéro sur chaque plosive empêcherait d'atteindre les trois
        # secondes d'une coupure ferme — mais on ne COMPTE que ce qui sonne.
        #
        # Absent, on retombe sur l'ancien comportement : l'appelant qui n'a pas
        # de VAD sous la main n'est pas rendu sourd.
        actif = parle if vad is None else bool(vad)

        if nous is None:
            # LE DOUTE NE COUPE PAS, MAIS IL PEUT FAIRE TAIRE — et c'est le
            # renversement qui rend le barge-in utilisable.
            #
            # Le doute ne comptait pour rien. Or PENDANT LA LECTURE, presque
            # toute trame est douteuse : le micro entend un mélange de la
            # synthèse et de la pièce, et l'empreinte prise là-dessus ne
            # ressemble à rien de net. Le compteur n'avançait donc quasiment
            # pas, et les sept cents millisecondes du réflexe demandaient
            # plusieurs secondes de parole réelle pour être atteintes. Mesuré
            # en séance : « le barge-in est assez dur à déclencher ».
            #
            # Et c'était à l'envers. LA PAUSE RÉFLEXE EXISTE POUR LEVER LE
            # DOUTE : elle retire notre voix du mélange et rend une fenêtre
            # propre. La conditionner à des trames SANS doute, c'était exiger
            # d'avoir déjà la réponse pour poser la question.
            #
            # Les deux décisions ne demandent donc pas la même preuve, parce
            # qu'elles ne coûtent pas la même chose : la pause est réversible
            # — si personne ne parlait, le silence la déclare fausse alerte et
            # la phrase se rejoue depuis son début — là où la coupure jette
            # une réponse. Une présomption suffit à faire taire ; il faut une
            # preuve pour couper.
            if actif:
                self._actives += 1
            return self._reflexe(assistant_parle) or Verdict(
                RIEN, "doute", self.ms_parole)

        if actif:
            self._trames += 1
            self._actives += 1
        # UNE PAUSE N'EST PAS UN SILENCE, et les confondre faisait couper
        # l'assistant tout seul, en boucle.
        #
        # La pause réflexe arrête la lecture — c'est son rôle, elle est
        # réversible. Mais l'appelant lit alors « le haut-parleur ne joue
        # plus » et le rapporte ici comme `assistant_parle=False`. Le seuil
        # bascule donc de la coupure FERME (trois secondes, « on m'a coupé la
        # parole ») à la coupure EN SILENCE (1,2 s, « quelqu'un parle depuis un
        # moment, rends-lui la main ») — que la parole en cours franchit
        # aussitôt.
        #
        # Lu dans le journal, et c'est exactement cet enchaînement :
        #
        #   🎙 pause réflexe (672 ms) — réversible
        #   🔊 lecture coupée à 2.2 s de la fin
        #   🎙 coupure ferme (1184 ms de parole, l'assistant se taisait)
        #   ⏹ barge-in — l'assistant se taisait
        #
        # L'assistant ne se taisait pas : NOUS venions de le mettre en pause,
        # et il lui restait 2,2 secondes à dire. Tant que la pause tient, il
        # GARDE la parole — c'est tout le sens d'une pause réversible.
        tient_la_parole = assistant_parle or self._en_pause
        seuil = (self.trames_ferme if tient_la_parole
                 else self.trames_silencieux)
        if self._trames >= seuil:
            quoi = "l'assistant parlait" if tient_la_parole else \
                "l'assistant se taisait"
            self.journal.info("🎙 coupure ferme (%d ms de parole, %s)",
                              self.ms_parole, quoi)
            ms = self.ms_parole
            # ON REPART DE ZÉRO. Sans cela le compteur restait au-dessus du
            # seuil et la coupure se redéclarait à CHAQUE trame : trente
            # lignes « coupure ferme » par phrase, et autant d'interruptions
            # levées sur une décision déjà prise.
            #
            # LES DEUX COMPTEURS, et l'oubli du second a été rouge au banc :
            # `_actives` restait au-dessus du seuil du réflexe, et la trame
            # suivant la coupure reposait aussitôt une pause sur une lecture
            # qui venait d'être abandonnée.
            self._trames = 0
            self._actives = 0
            self._en_pause = False
            return Verdict(COUPURE, quoi, ms)

        return self._reflexe(assistant_parle) or Verdict(RIEN, "",
                                                         self.ms_parole)

    def _reflexe(self, assistant_parle: bool) -> Optional[Verdict]:
        """La pause réversible. `None` = il n'y a pas lieu de la poser.

        Elle se compte sur `_actives` — tout ce qui n'est pas établi comme
        notre écho — et non sur `_trames`. Voir `trame` : c'est elle qui rend
        la fenêtre propre sur laquelle `_trames`, ensuite, se remplit vraiment.
        """
        if (assistant_parle and not self._en_pause
                and not self._reflexe_coupe and self.trames_reflexe
                and self._actives >= self.trames_reflexe
                and self._horloge() >= self._refroidi_jusqu_a):
            self._en_pause = True
            self.journal.info("🎙 pause réflexe (%d ms) — réversible",
                              self.ms_actives)
            return Verdict(PAUSE, "pause réflexe", self.ms_actives)
        return None

    def _silence(self) -> Verdict:
        """L'utilisateur s'est tu. Si l'on avait mis en pause, c'était une
        FAUSSE ALERTE : la phrase se rejoue depuis son début."""
        if not self._en_pause:
            self._trames = 0
            self._actives = 0
            return Verdict(RIEN, "", 0)
        self._en_pause = False
        self._trames = 0
        self._actives = 0
        self._fausses += 1
        self._refroidi_jusqu_a = self._horloge() + self.refroidissement_s
        if self._fausses > self.fausses_max:
            # Le micro réentend la phrase rejouée, ou un bruit revient : sans
            # ce plafond, pause / reprise / pause / reprise jusqu'à ce qu'on
            # éteigne. La coupure FERME, elle, reste active.
            self._reflexe_coupe = True
            self.journal.info("🎙 pause réflexe coupée pour le reste du tour "
                              "(%d fausses alertes) — la coupure ferme reste",
                              self._fausses)
        return Verdict(RIEN, "fausse alerte — on rejoue", 0)


__all__ = ["Echo", "BargeIn", "Verdict", "similarite", "RIEN", "PAUSE",
           "COUPURE"]
