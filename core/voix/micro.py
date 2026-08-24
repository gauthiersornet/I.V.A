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
"""L'ÉCOUTE — de la trame au segment de parole. § 4.2.

Deux objets, et la séparation est le point du fichier :

    Ecouteur   la machine à états. Aucun fil, aucun périphérique, une horloge
               injectée. **C'est elle qui décide**, et c'est donc elle qu'un
               banc doit pouvoir conduire au cas exact qui casse.
    Micro      le fil de capture. Il lit le périphérique et donne les trames
               à l'Ecouteur. Il ne décide de rien.

Les fondre donnerait un objet qu'on ne peut éprouver qu'en parlant dans un
micro, c'est-à-dire jamais deux fois pareil.

**Ce que l'Ecouteur sait, et qui ne se devine pas :**

  • **le pré-roll.** La VAD réagit APRÈS le début du mot. Sans les trois
    cents millisecondes qui précèdent, la première syllabe manque — et
    « stop » devient « top » ;
  • **on ne compte que la PAROLE.** Le silence de fin ne compte pas dans la
    durée d'un segment. Sinon toute phrase suivie d'une longue pause
    paraîtrait longue, et le plancher ne filtrerait plus rien ;
  • **la zone grise.** Entre le plancher dur et le plancher normal — de 150 à
    400 ms — on ne tranche pas soi-même : on transcrit, et **Whisper
    arbitre**. Un vrai mot ressort en texte, une toux ressort vide. C'est ce
    qui fait qu'un « oui » de 250 ms passe alors qu'un claquement de porte
    non ;
  • **la fin de tour se juge sur le SENS.** À l'échéance de silence, si la
    phrase semble inachevée — « et ensuite il faudrait… » — on prolonge, dans
    la limite d'une patience. Se fier au seul silence coupe la parole à qui
    réfléchit.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.micro")

# Ce qu'on garde AVANT le déclenchement. La VAD réagit après le début du mot ;
# sans ce contexte, la première syllabe manque.
PRE_ROLL_MS = 300

# Combien de son la file de capture retient au plus, en secondes. Au-delà, la
# trame la plus ANCIENNE est jetée pour faire place à celle qui arrive.
#
# Trente secondes est très au-delà de tout retard normal — une phrase et son
# décodage tiennent dans quelques secondes — donc la borne ne mord que lorsque
# le fil de traitement a décroché pour de bon. Elle existe pour que la parole
# reste ACTUELLE : transcrire ce qui a été dit une demi-minute plus tôt ne
# retarde pas la réponse, cela la rend fausse.
ATTENTE_MAX_S = 30.0

BRUIT, COURT, PAROLE = "bruit", "court", "parole"


@dataclass
class Segment:
    """Un morceau de parole, et ce qu'on en a conclu."""
    audio: object = None
    verdict: str = BRUIT
    texte: str = ""
    ms_parole: int = 0
    prolonge: bool = False        # la fin de tour sémantique a-t-elle joué ?

    @property
    def retenu(self) -> bool:
        return self.verdict in (COURT, PAROLE)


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


def _coche(cfg, cle: str, defaut: bool) -> bool:
    """Une case du corps. Illisible ⇒ le défaut, jamais une exception ici."""
    v = cfg.lire(f"core.{cle}", defaut)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
    return bool(v)


class Ecouteur:
    """De la trame au segment. Elle décide ; elle ne capture pas."""

    def __init__(self, cfg, ecoute: mt.Ecoute, *,
                 transcrire: Optional[Callable[[object], str]] = None,
                 fin_de_tour: Optional[Callable[[str], float]] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.ecoute = ecoute
        # Injectés plutôt que construits : sans transcription on garde tout le
        # reste, et le banc conduit la zone grise au doigt.
        self._transcrire = transcrire
        self._fin_de_tour = fin_de_tour
        self._horloge = horloge
        self.journal = journal or logger

        self._tampon: list = []
        self._preroll: list = []
        self._trames_parole = 0
        self._trames_silence = 0
        self._en_parole = False
        self._patience_ouverte = False
        self._prolonge = False
        self._prolongations = 0
        # VIENT-ON DE COUPER LA SYNTHÈSE ? On tolère alors un silence
        # d'amorçage plus long — le temps de formuler. Voir `trames_pour_clore`.
        self._apres_coupure = False
        # La dernière probabilité rendue par la VAD. Elle ne sert à aucune
        # décision — elle sert à COMPRENDRE, au calibrage : c'est le seul
        # chiffre qui distingue « le micro n'entend rien » de « la VAD ne
        # reconnaît pas cette voix ».
        self.derniere_proba = 0.0
        # (nombre de trames, texte) — ce que la fin de tour a déjà transcrit.
        self._cache: Optional[tuple[int, str]] = None
        self._verrou = threading.Lock()

    # -- les réglages, relus à CHAQUE tour ----------------------------------
    # Un réglage recopié à la construction garde celui du jour où la session
    # s'est ouverte, et le durcir en séance ne mordrait plus (§ 6.3).
    @property
    def seuil(self) -> float:
        return _decimal(self.cfg, "vad_threshold", 0.5)

    @property
    def trames_pour_clore(self) -> int:
        # LE SILENCE D'AMORÇAGE APRÈS UNE COUPURE — repris de l'archive.
        #
        # Elle l'écrivait ainsi : « Après avoir coupé le TTS, on marque souvent
        # une pause (le temps de formuler) AVANT de poursuivre. Tant que la
        # parole n'a pas (re)pris, on tolère ce silence d'amorçage plus long ;
        # ensuite on repasse à silence_ms. »
        #
        # C'est exactement ce qui manquait. On coupe la synthèse d'un « attends
        # — », on prend deux secondes pour formuler, et le segment se referme
        # sur ces deux mots : la moitié de la demande part au modèle, le reste
        # forme un second tour. Deux réponses reviennent, lues l'une sur
        # l'autre.
        #
        # La tolérance ne vaut QUE tant que la parole n'a pas vraiment repris —
        # sinon toute phrase suivant un barge-in traînerait de deux secondes et
        # demie avant de partir.
        if self._apres_coupure and self._trames_parole < self.trames_minimum:
            return max(1, _entier(self.cfg, "bargein_tail_patience_ms", 2500)
                       * mt.SR // 1000 // mt.TRAME)
        return max(1, _entier(self.cfg, "silence_ms", 1500) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def trames_minimum(self) -> int:
        return max(1, _entier(self.cfg, "min_speech_ms", 400) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def trames_plancher(self) -> int:
        return max(1, _entier(self.cfg, "min_speech_hard_ms", 150) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def trames_patience(self) -> int:
        return max(1, _entier(self.cfg, "eou_patience_ms", 2500) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def trames_max(self) -> int:
        """La borne DURE d'un segment, en trames. Réglable, jamais infinie.

        Quinze secondes : très au-delà d'un tour de parole ordinaire — une
        phrase et sa pause tiennent dans quelques secondes — donc elle ne mord
        que lorsque plus rien ne ferme le segment. C'est arrivé : 92 secondes
        d'un coup à Whisper, retranscrites en entier à chaque prolongation.
        """
        return max(1, _entier(self.cfg, "segment_max_ms", 15000) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def prolongations_max(self) -> int:
        """Combien de fois on redonne sa chance à une phrase qui hésite.

        La borne existe parce que la prolongation se demande au SENS, et qu'un
        sens peut se tromper indéfiniment : une télévision, notre propre écho
        ou un dialogue de fond ne finissent jamais leur phrase. Sans compte,
        ils nous tiendraient jusqu'à la borne dure du segment.

        Trois : quelqu'un qui cherche ses mots s'arrête deux ou trois fois, pas
        dix. Au-delà, ce n'est plus une hésitation.
        """
        return max(1, _entier(self.cfg, "eou_max_prolongations", 3))

    @property
    def seuil_fin_de_tour(self) -> float:
        return _decimal(self.cfg, "eou_threshold", 0.01)

    @property
    def trames_preroll(self) -> int:
        return max(1, PRE_ROLL_MS * mt.SR // 1000 // mt.TRAME)

    # -- l'état --------------------------------------------------------------
    @property
    def parle(self) -> bool:
        return self._en_parole

    @property
    def ms_parole(self) -> int:
        return self._trames_parole * mt.TRAME * 1000 // mt.SR

    def apres_coupure(self) -> None:
        """On vient de couper la synthèse. **Depuis le fil audio.**

        La personne qui coupe marque presque toujours une pause avant de
        poursuivre : elle a interrompu pour dire quelque chose, et il lui faut
        un instant pour le formuler. Sans cette tolérance, ce temps-là ferme le
        segment et coupe sa demande en deux.
        """
        self._apres_coupure = True

    def reinitialiser(self) -> None:
        """Entre deux tours. Le pré-roll SURVIT : ce qui vient d'être capté
        appartient déjà au tour suivant, et le jeter ferait perdre le début
        d'une phrase enchaînée."""
        with self._verrou:
            self._tampon = []
            self._trames_parole = 0
            self._trames_silence = 0
            self._en_parole = False
            self._patience_ouverte = False
            self._prolonge = False
            self._prolongations = 0
            # LA TOLÉRANCE D'AMORÇAGE NE SERT QU'UNE FOIS. Le segment qui
            # suivait la coupure l'a consommée ; la garder ferait traîner tous
            # les suivants de deux secondes et demie.
            self._apres_coupure = False
            self._cache = None
        try:
            self.ecoute.reinitialiser()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 réinitialisation de la VAD : %s", e)

    # -- le cœur -------------------------------------------------------------
    def trame(self, trame) -> Optional[Segment]:
        """Une trame de plus. Rend un `Segment` quand la phrase se ferme.

        Ne lève jamais : une exception ici arrêterait la boucle de capture,
        c'est-à-dire l'écoute, sans que personne ne le voie.
        """
        try:
            return self._trame(trame)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 trame ignorée : %s", e)
            return None

    def _trame(self, trame) -> Optional[Segment]:
        try:
            p = float(self.ecoute.probabilite(trame))
        except Exception as e:                                # noqa: BLE001
            # Une VAD qui tombe ne doit pas rendre l'application sourde ni
            # bavarde : on compte la trame comme du silence et l'on continue.
            self.journal.debug("🎧 VAD : %s", e)
            p = 0.0
        self.derniere_proba = p
        parle = p >= self.seuil

        if not self._en_parole:
            # Le pré-roll GLISSE tant qu'on n'a rien entendu.
            self._preroll.append(trame)
            if len(self._preroll) > self.trames_preroll:
                self._preroll.pop(0)
            if not parle:
                return None
            # Départ : le pré-roll devient le début du tampon.
            self._tampon = list(self._preroll)
            self._preroll = []
            self._en_parole = True
            self._trames_parole = 0
            self._trames_silence = 0
            self._patience_ouverte = False
            self._prolonge = False
            self._prolongations = 0

        self._tampon.append(trame)
        # LA BORNE DURE, ET ELLE EST ICI PARCE QUE C'EST LE SEUL ENDROIT QU'ON
        # ATTEINT PENDANT QU'ON PARLE.
        #
        # Toute la logique de fermeture vit dans la branche SILENCE, quelques
        # lignes plus bas — donc inatteignable tant que la VAD dit « parole ».
        # La « patience » compte des trames de SILENCE et borne le nombre de
        # PROLONGATIONS : elle ne peut rien contre une phrase qui ne s'arrête
        # jamais. Mesuré en séance : Whisper a reçu 92 secondes d'un coup, puis
        # 93, puis 94 — tout retranscrit à chaque fois, le fil de traitement a
        # décroché de trente secondes et la capture a jeté 875 trames.
        #
        # Personne ne parle deux minutes sans une pause d'une seconde et demie.
        # Au-delà de cette borne, ce n'est plus un tour de parole : c'est notre
        # propre écho, une télévision, ou la pièce. On ferme d'office — la
        # parole part à la transcription au lieu d'être perdue, et le tampon
        # cesse de croître.
        if len(self._tampon) >= self.trames_max:
            self.journal.info(
                "🎙 %.0f s de parole sans pause — on ferme d'office : "
                "au-delà, ce n'est plus un tour de parole",
                len(self._tampon) * mt.TRAME / mt.SR)
            segment = self._fermer()
            # ON N'A PAS FERMÉ PARCE QUE LA PHRASE ÉTAIT FINIE. On l'a coupée
            # en plein milieu, et la personne va poursuivre — peut-être après
            # une seconde de flottement, le temps de comprendre qu'on ne
            # l'écoutait plus. Le segment qui suit hérite donc de la même
            # tolérance qu'après un barge-in, pour ne pas se refermer sur ses
            # trois premiers mots.
            self._apres_coupure = True
            return segment
        if parle:
            # **On ne compte que la parole.** Le silence de fin ne compte pas :
            # sinon toute phrase suivie d'une longue pause paraîtrait longue,
            # et le plancher ne filtrerait plus rien.
            self._trames_parole += 1
            self._trames_silence = 0
            return None

        self._trames_silence += 1
        limite = (self.trames_patience if self._patience_ouverte
                  else self.trames_pour_clore)
        if self._trames_silence < limite:
            return None
        # LA PATIENCE SE RENOUVELLE, elle ne s'accorde pas une fois pour
        # toutes — et c'est tout le défaut corrigé ici.
        #
        # La garde disait `not self._patience_ouverte` : passé la première
        # prolongation, on refermait sur le SEUL silence, sans jamais
        # redemander si la phrase était finie. Or l'argument qui justifie la
        # première prolongation — « se fier au seul silence coupe la parole à
        # qui réfléchit » — vaut exactement autant à la deuxième pause qu'à la
        # première. Quelqu'un qui cherche ses mots s'arrête plusieurs fois.
        #
        # Constaté en séance : la phrase s'est fermée alors que la personne
        # n'avait pas fini, la moitié est partie au modèle, le reste a formé un
        # second tour — et les deux réponses sont revenues en même temps.
        #
        # Le compte de prolongations remplace la garde : on prolonge tant que
        # le SENS le demande, mais un nombre borné de fois. Sans borne, une
        # phrase qui ne se termine jamais — un écho, une télévision — nous
        # tiendrait indéfiniment.
        if self._prolongations < self.prolongations_max and self._prolonger():
            self._patience_ouverte = True
            self._prolonge = True
            self._prolongations += 1
            self._trames_silence = 0
            return None
        return self._fermer()

    @property
    def attendre_la_fin(self) -> bool:
        """La case « Attendre la fin de ma phrase » — § 11.2, invariant 1.

        Elle était DÉCLARÉE au schéma, collectée, écrite dans le fichier… et
        LUE PAR PERSONNE. Le détecteur jouait dès qu'il était chargé, et
        décocher la case ne changeait rien : le réglage s'affichait, se
        sauvegardait, et n'agissait pas. C'est le même défaut que celui qui a
        rendu la validation vocale inatteignable, pris par l'autre bout —
        « déclaré ⇒ collecté » était vrai, « collecté ⇒ LU » ne l'était pas.
        """
        return _coche(self.cfg, "use_turn_detector", True)

    def _prolonger(self) -> bool:
        """La phrase semble-t-elle inachevée ? Sur le SENS, pas sur le silence.

        Faux dès qu'on ne sait pas : sans détecteur, sans transcription ou sur
        une phrase vide, on retombe sur le comportement d'avant — se fier au
        silence — plutôt que sur une attente qui ne finit jamais.

        **La case se lit AVANT la transcription**, pas après : juger puis jeter
        le verdict ferait payer un passage de Whisper au milieu de chaque
        phrase à quelqu'un qui a justement décoché pour ne pas le payer.
        """
        if not self.attendre_la_fin:
            return False
        if self._fin_de_tour is None or self._transcrire is None:
            return False
        if self._trames_parole < self.trames_minimum:
            # Trop court pour qu'un modèle de langue en dise quoi que ce soit.
            return False
        texte = self._texte_du_tampon()
        if not texte:
            return False
        # ON RETIENT CE QU'ON VIENT DE TRANSCRIRE. Sans ce cache, la phrase
        # jugée ACHEVÉE partait aussitôt dans `_fermer()`, qui retranscrivait
        # EXACTEMENT le même tampon : deux passages de Whisper par phrase, et
        # le second inutile. Sur un modèle qui met plusieurs secondes, c'est
        # ce qui faisait durer le blocage plus longtemps que la phrase.
        self._cache = (len(self._tampon), texte)
        try:
            p = float(self._fin_de_tour(texte))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 fin de tour : %s", e)
            return False
        if p >= self.seuil_fin_de_tour:
            return False
        self.journal.info("🎧 phrase jugée inachevée (%.3f < %.3f) — on "
                          "prolonge : se fier au seul silence coupe la parole "
                          "à qui réfléchit", p, self.seuil_fin_de_tour)
        return True

    def _texte_du_tampon(self) -> str:
        if self._transcrire is None:
            return ""
        try:
            return (self._transcrire(self._audio()) or "").strip()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 transcription : %s", e)
            return ""

    def _audio(self):
        import numpy as np
        return np.concatenate(self._tampon) if self._tampon else np.zeros(0)

    def conclure(self) -> Optional[Segment]:
        """Ferme une phrase EN COURS, sans attendre le silence.

        Sert à l'arrêt de session et au calibrage : quelqu'un qui parle quand
        on referme le micro a dit quelque chose, et le jeter donne l'impression
        que rien n'a été entendu — c'est exactement ce qu'on croit quand
        l'écoute ne marche pas. Rend `None` si personne ne parlait.
        """
        if not self._en_parole:
            return None
        return self._fermer()

    def _fermer(self) -> Segment:
        audio = self._audio()
        trames, prolonge = self._trames_parole, self._prolonge
        ms = trames * mt.TRAME * 1000 // mt.SR
        # TOUT CE QU'ON GARDE SE PREND AVANT LA REMISE À ZÉRO. Le nombre de
        # trames et le cache de la fin de tour vivent dans l'état qu'on
        # s'apprête à effacer : les lire après rendait zéro et rien, donc le
        # cache ne correspondait jamais et Whisper repassait quand même.
        n_trames, cache = len(self._tampon), self._cache
        self.reinitialiser()
        self._cache = cache

        if trames < self.trames_plancher:
            # Sous le plancher DUR : c'est du bruit, et on ne le transcrit même
            # pas. Demander à Whisper ce qu'il entend dans 80 ms de claquement
            # ne rend pas du silence, ça rend un mot au hasard.
            self.journal.info("🎧 bruit ignoré (%d ms de parole)", ms)
            return Segment(audio=audio, verdict=BRUIT, ms_parole=ms)

        if trames < self.trames_minimum:
            # ZONE GRISE. On ne tranche pas : **Whisper arbitre.** Un vrai mot
            # ressort en texte, une toux ressort vide — et c'est ce qui fait
            # qu'un « oui » de 250 ms passe.
            texte = self._transcrire_audio(audio, n_trames)
            if texte:
                self.journal.info("🎧 réponse courte acceptée (%d ms) : « %s »",
                                  ms, texte)
                return Segment(audio=audio, verdict=COURT, texte=texte,
                               ms_parole=ms, prolonge=prolonge)
            self.journal.info("🎧 bruit ignoré (%d ms, rien de transcrit)", ms)
            return Segment(audio=audio, verdict=BRUIT, ms_parole=ms)

        texte = self._transcrire_audio(audio, n_trames)
        self._cache = None      # consommé : il ne vaut plus pour la suite
        return Segment(audio=audio, verdict=PAROLE, texte=texte,
                       ms_parole=ms, prolonge=prolonge)

    def _transcrire_audio(self, audio, trames: int = -1) -> str:
        # Le cache de la fin de tour, s'il porte sur LE MÊME tampon. Comparer
        # le nombre de trames suffit : entre les deux appels, seul du silence
        # a pu s'ajouter, et il n'ajoute rien au texte.
        if self._cache is not None and self._cache[0] == trames:
            return self._cache[1]
        if self._transcrire is None:
            return ""
        try:
            return (self._transcrire(audio) or "").strip()
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 transcription impossible : %s", e)
            return ""


# ============================================================================
# Le fil de capture
# ============================================================================
class Micro:
    """Le fil qui lit le périphérique. Il ne décide de rien.

    Il ne construit pas l'Ecouteur : on le lui donne. C'est ce qui permet à
    l'écoute de continuer de se prouver au banc pendant que ce fil-ci ne peut
    s'éprouver qu'avec un vrai micro.
    """

    def __init__(self, ecouteur: Ecouteur, sur_segment: Callable[[Segment], None],
                 *, peripherique=None,
                 sur_trame: Optional[Callable[[object], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self.ecouteur = ecouteur
        self._sur_segment = sur_segment
        # Un SECOND consommateur des trames — le barge-in. Il a besoin des
        # mêmes trames que l'écoute mais n'en fait pas la même chose : l'une
        # découpe des phrases, l'autre décide s'il faut se taire. Les faire
        # passer par le même objet mêlerait deux machines à états qui n'ont
        # ni le même rythme ni les mêmes remises à zéro.
        self._sur_trame = sur_trame
        self.peripherique = peripherique
        self.journal = journal or logger
        self._flux = None
        self._arret = threading.Event()
        self._coupe = False
        self.niveau_db = -99.0
        # BORNÉE, ET L'ON JETTE LE PLUS ANCIEN. La règle d'avant — « sans
        # borne, retarder vaut mieux que perdre » — était juste tant qu'on
        # parlait de secondes. Elle cesse de l'être au-delà : une file qui
        # grossit sans fin ne retarde pas, elle rend la parole INUTILISABLE.
        # On transcrit alors ce qui a été dit une demi-minute plus tôt, on
        # répond à côté, et la mémoire monte avec.
        #
        # **Et c'est le plus VIEUX qu'on jette, jamais tout.** Purger la file
        # couperait la phrase en cours au milieu, c'est-à-dire précisément ce
        # que l'utilisateur est en train de dire. Le son le plus ancien, lui,
        # est le moins utile : il est déjà derrière.
        #
        # Trente secondes : très au-delà de tout retard normal — une phrase
        # longue et son décodage tiennent dans quelques secondes — donc la
        # borne ne mord que lorsque quelque chose ne va pas.
        self._attente: queue.Queue = queue.Queue(
            maxsize=max(1, int(mt.SR * ATTENTE_MAX_S / mt.TRAME)))
        self._ouvrier: Optional[threading.Thread] = None
        self.perdues = 0
        # Distinct de `perdues` : là, c'est la carte son qui n'a pas été
        # servie ; ici, c'est NOUS qui n'avons pas suivi. Les deux se
        # corrigent à des endroits différents.
        self.retardees = 0

    @property
    def coupe(self) -> bool:
        return self._coupe

    def couper(self, oui: bool = True) -> None:
        """Le micro COUPÉ continue de tourner mais ne transmet rien.

        Fermer le flux serait plus économe et bien pire : le rouvrir prend
        parfois une seconde, et l'utilisateur qui reprend la parole verrait sa
        première phrase perdue.
        """
        self._coupe = bool(oui)
        if self._coupe:
            # L'écoute repart de zéro. Sans cela, l'état GÈLE : l'écran a
            # affiché « PAROLE 2048 ms » avec une VAD à 0,00 pendant que le
            # micro était muet, et l'on cherchait un défaut d'écoute là où il
            # n'y avait qu'un reliquat.
            self.ecouteur.reinitialiser()
            self.niveau_db = -99.0
        self.journal.info("🎙 micro %s", "coupé" if oui else "rouvert")

    # -- le fil --------------------------------------------------------------
    def demarrer(self) -> tuple[bool, str]:
        if self._flux is not None:
            return True, "déjà ouvert"
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError as e:
            return False, (f"la capture audio n'est pas disponible ({e}) — la "
                           "dépendance se pose à la main, jamais en silence")
        self._arret.clear()

        def rappel(donnees, _trames, _temps, etat):
            if etat:
                # AU NIVEAU « avertissement ». C'était le SEUL message disant
                # « je viens de perdre du son », et il était sous le seuil
                # d'affichage : on mesurait une écoute trouée sans le savoir.
                self.perdues += 1
                self.journal.warning("🎙 %s — de l'audio a été PERDU", etat)
            if self._coupe or self._arret.is_set():
                return
            # **UNE COPIE, et c'est tout le fichier.** `donnees` enveloppe le
            # tampon de PortAudio, que la bibliothèque RÉUTILISE d'un rappel
            # au suivant. `np.asarray` sur du float32 déjà typé ne copie pas :
            # il rend une VUE. Chaque trame empilée dans le tampon de phrase
            # pointait donc la même mémoire, et à la fermeture les cinq cents
            # trames valaient toutes la DERNIÈRE — c'est-à-dire le silence qui
            # venait de clore la phrase.
            #
            # Le symptôme était parfaitement trompeur : la VAD voyait la
            # parole (elle lit la trame tout de suite), le vumètre s'agitait
            # (même raison), les segments se fermaient avec des durées justes
            # — et Whisper recevait cinq secondes de silence. On cherchait un
            # défaut d'écoute là où l'écoute était parfaite.
            trame = np.array(donnees, dtype="float32", copy=True).reshape(-1)
            # LE NIVEAU RESTE ICI, et lui seul : c'est ce qui fait que le
            # vumètre continue de bouger pendant que le fil de travail moud.
            self.niveau_db = _niveau_db(trame)
            # **ET RIEN D'AUTRE.** Tout le reste — la VAD, le découpage, et
            # surtout Whisper — part sur un fil ordinaire. Ce rappel tourne en
            # TEMPS RÉEL : mesuré sur cette machine, douze secondes de travail
            # ici coûtent onze secondes NEUF d'audio perdu. Et au pire moment
            # possible, puisque le blocage commence une seconde et demie après
            # la fin de la phrase précédente — c'est-à-dire quand on vient de
            # demander à quelqu'un de répondre. Son « oui » n'était pas mal
            # entendu : il n'était pas capté.
            # `put_nowait` ET JAMAIS `put` : bloquer ici bloquerait le rappel
            # temps réel, donc provoquerait l'overflow qu'on cherche à éviter.
            try:
                self._attente.put_nowait(trame)
            except queue.Full:
                # La file est pleine : on fait de la place en jetant la trame
                # la PLUS ANCIENNE, et l'on garde celle qui vient d'arriver.
                # L'inverse — refuser la neuve — garderait une file de son
                # périmé et jetterait ce qui se dit à l'instant.
                try:
                    self._attente.get_nowait()
                    self.retardees += 1
                except queue.Empty:                           # pragma: no cover
                    pass
                try:
                    self._attente.put_nowait(trame)
                except queue.Full:                            # pragma: no cover
                    self.retardees += 1

        # L'ouvrier DÉMARRE AVANT le flux : sinon les premières trames
        # s'empilent sans personne pour les prendre.
        self._ouvrier = threading.Thread(target=self._moudre,
                                         name="micro-moud", daemon=True)
        self._ouvrier.start()
        try:
            self._flux = sd.InputStream(
                samplerate=mt.SR, channels=1, dtype="float32",
                blocksize=mt.TRAME, device=self.peripherique, callback=rappel)
            self._flux.start()
        except Exception as e:                                # noqa: BLE001
            self._flux = None
            self._arret.set()
            return False, f"le micro n'a pas pu s'ouvrir : {e}"
        # ON NOMME L'APPAREIL. Un index est instable — il désigne un autre
        # micro dès qu'on débranche quelque chose — et sans son nom dans le
        # journal on ne sait pas, après coup, dans quoi l'on a parlé.
        self.journal.info("🎙 micro ouvert : %s (%d Hz, trames de %d)",
                          self._nom_ouvert(), mt.SR, mt.TRAME)
        return True, ""

    def _nom_ouvert(self) -> str:
        """Le nom de l'appareil réellement ouvert, index compris."""
        try:
            import sounddevice as sd
            i = self.peripherique
            if i is None:
                i = sd.default.device[0]
            return f"[{i}] {sd.query_devices(i)['name']}".strip()
        except Exception:                                     # noqa: BLE001
            return "appareil inconnu"

    def _moudre(self) -> None:
        """Le fil de travail. Il fait EXACTEMENT ce que faisait le rappel.

        Tout est ici — la VAD, le découpage, la transcription — et rien n'y
        est urgent : au pire on rend une phrase avec un peu de retard, ce que
        personne ne remarque. Dans le rappel, la même seconde de travail
        s'achetait avec une seconde de son jamais capté.
        """
        while True:
            try:
                trame = self._attente.get(timeout=0.2)
            except queue.Empty:
                if self._arret.is_set():
                    return
                continue
            if trame is None:
                return
            if self._sur_trame is not None:
                try:
                    self._sur_trame(trame)
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎙 second consommateur : %s", e)
            try:
                segment = self.ecouteur.trame(trame)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🎙 découpage : %s", e)
                continue
            if segment is not None:
                self._livrer(segment)

    def _livrer(self, segment: Segment) -> None:
        # Le rappel audio de `sounddevice` tourne sur un fil TEMPS RÉEL : tout
        # ce qui y prend du temps produit des trous dans la capture. On ne
        # transcrit donc pas ici — on remet le segment, et l'appelant travaille
        # ailleurs.
        try:
            self._sur_segment(segment)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎙 traitement du segment : %s", e)

    def arreter(self) -> None:
        self._arret.set()
        flux, self._flux = self._flux, None
        if flux is not None:
            try:
                flux.stop()
                flux.close()
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🎙 fermeture : %s", e)
        ouvrier, self._ouvrier = self._ouvrier, None
        if ouvrier is not None:
            # Le jeton réveille l'ouvrier tout de suite ; sans lui il dort
            # jusqu'au bout de son délai et l'arrêt paraît lent.
            #
            # `put_nowait` avec repli : la file est BORNÉE depuis qu'elle jette
            # le plus ancien, et un `put` bloquant sur une file pleine ferait
            # pendre l'arrêt — c'est-à-dire le ⏹, celui qui doit toujours
            # répondre.
            try:
                self._attente.put_nowait(None)
            except queue.Full:
                try:
                    self._attente.get_nowait()
                    self._attente.put_nowait(None)
                except Exception:                             # noqa: BLE001
                    pass
            ouvrier.join(timeout=2.0)
        if self.retardees:
            # DEUX PERTES DIFFÉRENTES, deux messages. Celle-ci dit que NOUS
            # n'avons pas suivi — le fil de traitement a décroché de plus de
            # trente secondes — et elle se corrige en allégeant le travail, pas
            # en changeant de carte son.
            self.journal.warning(
                "🎙 %d trame(s) jetée(s) : le traitement avait plus de %.0f s "
                "de retard — c'est le son le plus ANCIEN qui part, jamais la "
                "phrase en cours", self.retardees, ATTENTE_MAX_S)
        if self.perdues:
            # On le DIT à la fin, en clair : « la séance a perdu du son » est
            # la première chose à savoir avant d'interpréter quoi que ce soit
            # de ce qu'on vient de mesurer.
            self.journal.warning("🎙 %d incident(s) de capture — du son a été "
                                 "perdu pendant la séance", self.perdues)
        if flux is not None:
            self.journal.info("🎙 micro fermé")


def _niveau_db(trame) -> float:
    """Le niveau, en dB. `-99` pour le silence absolu — jamais `-inf`, qui se
    propage en `nan` dès qu'on en fait une moyenne."""
    import numpy as np
    if trame is None or len(trame) == 0:
        return -99.0
    rms = float(np.sqrt(np.mean(np.square(trame, dtype="float64"))))
    return -99.0 if rms <= 1e-9 else max(-99.0, 20.0 * np.log10(rms))


__all__ = ["Ecouteur", "Micro", "Segment", "BRUIT", "COURT", "PAROLE",
           "PRE_ROLL_MS"]
