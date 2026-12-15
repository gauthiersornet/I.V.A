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
from core.voix import rassemblement as ra

logger = logging.getLogger("core.voix.micro")

CHUTE_DEFAUT = mt.CHUTE_DEFAUT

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


class Texte(str):
    """Un texte transcrit, et le DOUTE que le décodeur avait sur sa fin.

    `chute` dit de combien la probabilité des derniers jetons tombe sous
    celle du reste de la phrase. Quelqu'un qui s'arrête au milieu d'un groupe
    de mots laisse une fin que le décodeur écrit sans y croire : mesuré,
    « …du document que » donne 0,47 aux derniers jetons quand le reste de la
    phrase dépasse 0,95. `None` = non mesuré — le moteur ne le sait pas, ou
    la phrase est trop courte pour avoir un « reste ».

    Une sous-classe de `str`, pour que tout ce qui attend du texte continue
    de recevoir du texte : le doute voyage AVEC lui, sans changer le contrat
    de la transcription.
    """

    chute: Optional[float] = None

    def __new__(cls, texte="", chute: Optional[float] = None):
        t = super().__new__(cls, str(texte or ""))
        t.chute = chute
        return t


@dataclass
class Segment:
    """Un morceau de parole, et ce qu'on en a conclu."""
    audio: object = None
    verdict: str = BRUIT
    texte: str = ""
    ms_parole: int = 0
    prolonge: bool = False        # la fin de tour sémantique a-t-elle joué ?
    # CE QU'ON A SU DE LA VOIX AVANT DE TRANSCRIRE — opaque pour l'écouteur,
    # c'est la chaîne qui l'a rendu et c'est elle qui le relira. `None` =
    # personne n'a identifié (pas de chaîne, réglage décoché, zone grise) :
    # l'attribution se fera après, comme avant le 2026-09-29.
    qui: object = None
    # TU : la voix n'avait pas la parole, on n'a PAS transcrit. Le segment
    # remonte quand même — sans texte — pour que le refus se dise. Un segment
    # sans texte ET sans ce drapeau, c'est du silence que Whisper a rendu.
    tu: bool = False
    # LE DOUTE DU DÉCODEUR SUR LA FIN — voir `Texte`. `None` = non mesuré.
    chute: Optional[float] = None
    # L'ÉTAT DE LA SYNTHÈSE PENDANT QUE CE SON ÉTAIT CAPTÉ — opaque ici aussi :
    # c'est la chaîne qui le relève, trame par trame, et c'est elle qui le
    # relira à l'attribution. `None` = personne ne l'a relevé (écouteur conduit
    # seul, banc) : on juge alors comme avant le 2026-11-19, sur l'état lu au
    # moment du traitement.
    instantane: object = None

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
                 # LE RAPPEL DE FERMETURE — § 5.2 de `docs/scellement_en_vol.md`.
                 #
                 # Il est tiré à l'instant où l'écouteur DÉCIDE de fermer, avant
                 # toute transcription. C'est ce qui permet à la chaîne de savoir
                 # qu'un segment est en vol PENDANT que Whisper travaille — les
                 # secondes exactes où `parle` dit « silence » alors que la
                 # personne parle encore.
                 #
                 # Optionnel : le banc conduit l'écouteur seul, sans chaîne.
                 sur_fermeture: Optional[Callable[[], None]] = None,
                 # LES DEUX RAPPELS DE LA PAUSE — § 4.1 de
                 # `docs/briefing_envoi_speculatif.md`, étape 2 de son § 7.
                 #
                 # **ILS N'ONT AUCUN EFFET SUR LA CAPTURE.** Ils disent ce qui
                 # se passe ; ils ne ferment rien, ne prolongent rien, ne
                 # transcrivent rien. Tout le point de l'étape est là : on veut
                 # savoir, sur de vraies séances, combien de fois une pause
                 # d'une seconde s'installe au milieu d'une phrase et combien
                 # de fois la parole reprend derrière — AVANT de décider
                 # d'envoyer quoi que ce soit par anticipation.
                 #
                 # `sur_envoi_anticipe(audio, depuis, jusqu_a)` : l'audio parlé
                 # depuis le rappel précédent, et ses bornes en trames dans le
                 # segment. `sur_reprise()` : la parole a repris après un tel
                 # rappel. Optionnels, comme `sur_fermeture` : le banc conduit
                 # l'écouteur seul.
                 sur_envoi_anticipe: Optional[
                     Callable[[object, int, int], None]] = None,
                 sur_reprise: Optional[Callable[[], None]] = None,
                 # LA VOIX AVANT LE TEXTE. `identifier(audio)` rend
                 # `(transcrire, qui)` : faut-il transcrire ce son, et ce
                 # qu'on a su de la voix. Reconnaître une voix ne demande que
                 # le son ; la transcrire d'abord faisait décoder — et
                 # journaliser — les paroles de quelqu'un qui n'avait pas la
                 # parole. Optionnel : sans lui, tout se transcrit.
                 identifier: Optional[Callable[[object], tuple]] = None,
                 # LE SEUIL QUE LE MODÈLE PUBLIE POUR LA LANGUE RÉGLÉE, ou
                 # `None`. Voir `seuil_fin_de_tour` : il ne sert que si le
                 # réglage `eou_threshold` le laisse (0).
                 seuil_modele: Optional[float] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.ecoute = ecoute
        # Injectés plutôt que construits : sans transcription on garde tout le
        # reste, et le banc conduit la zone grise au doigt.
        self._transcrire = transcrire
        self._fin_de_tour = fin_de_tour
        self._seuil_modele = seuil_modele
        self._sur_fermeture = sur_fermeture
        self._sur_envoi_anticipe = sur_envoi_anticipe
        self._sur_reprise = sur_reprise
        self._identifier = identifier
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
        # LE SILENCE RÉEL, COMPTÉ EN TRAMES — § 5.3 de
        # `docs/scellement_en_vol.md`. `None` = on n'a jamais entendu parler,
        # c'est-à-dire un silence infini.
        #
        # POURQUOI LE TEMPS AUDIO ET NON L'HORLOGE MURALE. Le fil qui moud est
        # BLOQUÉ pendant que Whisper transcrit — deux à onze secondes mesurées
        # sur ce poste — et les trames s'empilent derrière lui. Une horloge
        # murale lue depuis le fil de travail compterait ce retard comme du
        # silence : c'est exactement le défaut qu'on corrige, sous une autre
        # forme.
        #
        # En temps audio, **une trame non traitée n'est pas comptée**. Le
        # retard ne peut donc que RETARDER un scellement, jamais l'avancer. À
        # la borne dure, la dernière trame lue était de la parole : le silence
        # vaut zéro, et rien ne part tant que le retard n'est pas rattrapé ET
        # que la personne ne s'est pas vraiment tue.
        #
        # **`reinitialiser()` n'y touche pas**, et c'est le point : entre deux
        # segments, le silence de l'utilisateur ne se remet pas à zéro parce
        # qu'on a fermé une phrase. C'est la même personne, qui se tait depuis
        # le même moment.
        self._trames_depuis_parole: Optional[int] = None
        # LA PAUSE DÉJÀ ANNONCÉE, ET JUSQU'OÙ — § 4.1 du briefing de l'envoi
        # spéculatif. Deux états, et aucun des deux n'entre dans une décision
        # de capture :
        #
        #   `_pause_annoncee`  une annonce a déjà été faite pour CETTE pause.
        #                      « Une seule fois par pause » : sans ce drapeau,
        #                      une prolongation remet le compte de silence à
        #                      zéro et l'annonce repartirait sur le même son.
        #   `_annonce_jusqu_a` la borne haute de la dernière annonce, en trames
        #                      dans le tampon. C'est elle qui garantit que deux
        #                      morceaux consécutifs ne se recouvrent pas : le
        #                      suivant part exactement là où l'autre s'arrête.
        #
        # Les deux meurent avec le segment (`reinitialiser`) : les bornes sont
        # des indices DANS LE TAMPON, et le tampon repart de zéro.
        self._pause_annoncee = False
        self._annonce_jusqu_a = 0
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
        # (nombre de trames de parole, (transcrire, qui)) — la voix, relevée
        # une fois par PAROLE, comme le texte : du silence en plus ne change
        # pas qui a parlé.
        self._cache_voix: Optional[tuple[int, tuple]] = None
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
    def trames_speculation(self) -> int:
        """La pause au bout de laquelle on ANNONCE — zéro = on n'annonce rien.

        Zéro n'est pas « une pause très courte » : c'est l'absence d'annonce,
        et c'est le filet de l'étape. Décochée, la capture doit se comporter
        exactement comme avant — à la trame près, pas « à peu près ».

        Elle se relit à chaque trame comme les autres : un réglage recopié à
        la construction garderait celui du jour où la session s'est ouverte, et
        l'on ne pourrait pas l'essayer en séance (§ 6.3).
        """
        ms = _entier(self.cfg, "speculation_ms", 1000)
        if ms <= 0:
            return 0
        return max(1, ms * mt.SR // 1000 // mt.TRAME)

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

    # Le seuil quand ni le réglage ni le modèle n'en donnent : celui de
    # l'anglais d'origine, mesuré au § 1.8 du briefing.
    SEUIL_REPLI = 0.01

    @property
    def seuil_fin_de_tour(self) -> float:
        """En dessous de quelle probabilité une phrase est tenue pour
        inachevée.

        LE RÉGLAGE D'ABORD, LE MODÈLE ENSUITE, LE REPLI EN DERNIER. Le variant
        multilingue publie un seuil PAR LANGUE (`languages.json`), calibré sur
        ses propres sorties — 0,006 à 0,011 selon la langue. Le réglage
        `eou_threshold` valait 0,01 en dur, chiffre pris sur l'anglais et
        jamais remesuré : à 0 (le défaut), c'est le seuil du modèle qui
        s'applique ; une valeur strictement positive reste le choix de
        l'utilisateur, et le journal la montre à côté de chaque verdict.
        """
        regle = _decimal(self.cfg, "eou_threshold", 0.0)
        if regle > 0:
            return regle
        if self._seuil_modele:
            return float(self._seuil_modele)
        return self.SEUIL_REPLI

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

    @property
    def silence_s(self) -> float:
        """Depuis combien de temps PERSONNE ne parle, en temps audio.

        C'est la seule horloge que le rassembleur ait le droit de consulter
        (§ 7.3). `inf` tant qu'aucune parole n'a jamais été entendue : rien ne
        justifierait de retenir un message avant d'avoir entendu quoi que ce
        soit.
        """
        n = self._trames_depuis_parole
        return float("inf") if n is None else n * mt.TRAME / mt.SR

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
            # LES BORNES D'ANNONCE SONT DES INDICES DANS LE TAMPON, et le
            # tampon repart de zéro : les garder ferait annoncer le prochain
            # morceau à partir d'une borne qui ne désigne plus rien.
            self._pause_annoncee = False
            self._annonce_jusqu_a = 0
            # LA TOLÉRANCE D'AMORÇAGE NE SERT QU'UNE FOIS. Le segment qui
            # suivait la coupure l'a consommée ; la garder ferait traîner tous
            # les suivants de deux secondes et demie.
            self._apres_coupure = False
            self._cache = None
            self._cache_voix = None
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

        # ICI, ET AVANT LES DEUX BRANCHES. Le compte doit valoir pour chaque
        # trame TRAITÉE, qu'un segment soit ouvert ou non : le silence entre
        # deux segments est du silence au même titre que celui qui les ferme.
        # Placé dans les branches, il aurait fallu l'écrire deux fois — et deux
        # copies d'une même règle finissent toujours par diverger.
        self._compter_le_silence(parle)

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
            # Une phrase neuve ne doit RIEN à la précédente, texte compris —
            # et voix comprise.
            self._cache = None
            self._cache_voix = None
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
            self._reprise_de_parole()
            return None

        self._trames_silence += 1
        # L'ANNONCE DE PAUSE, ET ELLE NE DÉCIDE DE RIEN. Elle est ici, avant la
        # limite de fermeture, parce que la pause qu'on veut repérer est plus
        # COURTE qu'elle : placée après, elle n'arriverait jamais à temps.
        self._annoncer_la_pause()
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

    @property
    def seuil_chute(self) -> float:
        """La chute de probabilité en fin de phrase qui fait ATTENDRE.
        Zéro éteint l'indice. Relu à chaque phrase — le réglage est vif."""
        return max(0.0, _decimal(self.cfg, "chute_fin_de_phrase",
                                 CHUTE_DEFAUT))

    def inachevee(self, texte, *, juge: bool = True) -> str:
        """Pourquoi cette phrase semble inachevée — ou `""` si elle ne l'est
        pas. **Trois indices, DANS CET ORDRE**, du moins cher au plus cher :

          ① les « … » que Whisper pose quand il n'a pas entendu la fin ;
          ② la chute des probabilités sur les derniers jetons ;
          ③ le détecteur de fin de tour — le dernier filet.

        Les deux premiers sont GRATUITS : ils sortent du décodage qu'on fait
        de toute façon. Ils suffisent à retenir une hésitation sans le
        détecteur, et c'est ce qui permet des délais courts sur un poste qui
        n'a pas la mémoire de le charger. Le détecteur n'est pas une fin en
        soi : il rattrape ce que les deux autres laissent passer.

        `juge` = faut-il consulter le détecteur. Faux quand la case est
        décochée ou qu'il n'est pas chargé.
        """
        if not texte:
            return ""
        if ra.texte_inacheve(texte):
            return "Whisper a posé ses points de suspension"
        chute, seuil = getattr(texte, "chute", None), self.seuil_chute
        if seuil > 0.0 and chute is not None and chute >= seuil:
            return (f"la fin perd {chute:.2f} de probabilité, pour "
                    f"{seuil:.2f} toléré")
        if not juge or self._fin_de_tour is None:
            return ""
        try:
            p = float(self._fin_de_tour(texte))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 fin de tour : %s", e)
            return ""
        if p >= self.seuil_fin_de_tour:
            return ""
        return f"le détecteur dit {p:.3f} < {self.seuil_fin_de_tour:.3f}"

    def _prolonger(self) -> bool:
        """La phrase semble-t-elle inachevée ? Sur le SENS, pas sur le silence.

        Faux dès qu'on ne sait pas : sans transcription ou sur une phrase
        vide, on retombe sur le comportement d'avant — se fier au silence —
        plutôt que sur une attente qui ne finit jamais.

        **ON TRANSCRIT ICI MÊME SANS DÉTECTEUR, et cela ne coûte rien.** La
        case décochée faisait sortir avant la transcription, « pour ne pas
        payer un passage de Whisper au milieu de la phrase ». Mais ce passage
        n'est pas EN PLUS : son texte est retenu, et `_fermer()` le réemploie
        à l'instant. Un passage par phrase dans les deux cas — et sans lui,
        les deux indices gratuits n'avaient rien à lire.
        """
        if self._transcrire is None:
            return False
        if self._trames_parole < self.trames_minimum:
            # Trop court pour qu'un modèle de langue en dise quoi que ce soit.
            return False
        juge = self.attendre_la_fin and self._fin_de_tour is not None
        # ON NE REDÉCODE PAS CE QUI N'A PAS CHANGÉ. La clé du cache est le
        # nombre de trames de PAROLE, pas la longueur du tampon.
        #
        # Elle était la longueur du tampon, et le commentaire d'à côté disait
        # pourtant juste : « seul du silence a pu s'ajouter, et il n'ajoute
        # rien au texte ». Mais le silence ALLONGE le tampon — donc la clé
        # changeait, le cache manquait, et Whisper repassait sur la même
        # parole. Mesuré le 2026-09-29, phrase jugée inachevée puis plus rien :
        # TROIS décodages du même son, un à chaque échéance et un à la
        # fermeture. C'est le cas où l'on fait déjà attendre la personne ; on
        # lui faisait payer en plus deux passages pour réapprendre son texte.
        cle = self._trames_parole
        # LA VOIX D'ABORD. Une voix qui n'a pas la parole ne se transcrit pas,
        # et ne se prolonge pas non plus : on n'attend pas la suite de ce
        # qu'on n'écoutera pas.
        if self._cache_voix is None or self._cache_voix[0] != cle:
            self._cache_voix = (cle, self._identifie(self._audio()))
        if not self._cache_voix[1][0]:
            return False
        if self._cache is not None and self._cache[0] == cle:
            texte = self._cache[1]
        else:
            texte = self._texte_du_tampon()
            if not texte:
                return False
            # ON RETIENT CE QU'ON VIENT DE TRANSCRIRE. Sans ce cache, la
            # phrase jugée ACHEVÉE partait aussitôt dans `_fermer()`, qui
            # retranscrivait EXACTEMENT le même tampon : deux passages de
            # Whisper par phrase, et le second inutile.
            self._cache = (cle, texte)
        motif = self.inachevee(texte, juge=juge)
        if not motif:
            return False
        self.journal.info("🎧 phrase jugée inachevée (%s) — on prolonge : se "
                          "fier au seul silence coupe la parole à qui "
                          "réfléchit", motif)
        return True

    def _compter_le_silence(self, parle: bool) -> None:
        """L'horloge de silence, en temps audio — § 5.3.

        Une méthode et non trois lignes dans `_trame` : la borne dure doit
        rester la PREMIÈRE chose qu'on lit dans le corps de `_trame` après le
        départ d'un segment, et un banc découpe ce corps pour le vérifier. Une
        règle secondaire glissée au milieu déplace ce que ce banc lit — et l'on
        se retrouve à affaiblir un critère juste pour faire passer du code.

        `None` SURVIT tant qu'on n'a rien entendu : incrémenter depuis zéro
        ferait passer un silence infini pour un silence de 32 ms, et le premier
        battement scellerait un tour qui n'existe pas encore.
        """
        if parle:
            self._trames_depuis_parole = 0
        elif self._trames_depuis_parole is not None:
            self._trames_depuis_parole += 1

    # -- l'annonce de pause : elle observe, elle ne ferme rien --------------
    def _annoncer_la_pause(self) -> None:
        """Une pause s'installe au milieu de la phrase — § 4.1 du briefing.

        **Elle ne touche à RIEN.** Pas de fermeture, pas de prolongation, pas
        de transcription, pas même le compte de silence : le segment poursuit
        sa vie exactement comme si cette méthode n'existait pas. C'est la règle
        absolue de l'étape, et c'est pour cela qu'elle est séparée de la
        décision de fermer — mêlée à elle, la première retouche de l'une
        atteindrait l'autre sans qu'on le voie.

        **Une seule fois par pause.** Le drapeau se lève ici et ne retombe
        qu'à la REPRISE DE LA PAROLE. Sans lui, une prolongation — qui remet le
        compte de silence à zéro sans qu'un mot ait été dit — ferait annoncer
        une deuxième fois le même son.

        **La borne haute est le dernier mot, pas le bout de la pause.** La
        coupure tombe dans un silence d'au moins une seconde : aucun mot n'est
        à cheval, et la suite n'aura donc jamais à répéter le début. C'est ce
        qui permettra, plus tard, de transcrire chaque morceau seul — sans
        recouvrement et sans comparer des textes.

        `len(tampon) − trames_silence` donne cette borne exactement, et elle
        est juste ici parce que l'annonce précède toujours la première
        prolongation de la pause (le seuil d'annonce est plus court que celui
        de fermeture). Après une prolongation, le compte de silence est remis à
        zéro et cette soustraction ne vaudrait plus — mais le drapeau interdit
        déjà une seconde annonce.
        """
        if self._pause_annoncee or self._sur_envoi_anticipe is None:
            return
        seuil = self.trames_speculation
        if seuil <= 0 or self._trames_silence < seuil:
            return
        self._pause_annoncee = True
        depuis = self._annonce_jusqu_a
        jusqu_a = len(self._tampon) - self._trames_silence
        if jusqu_a <= depuis:
            return
        self._annonce_jusqu_a = jusqu_a
        try:
            self._sur_envoi_anticipe(self._audio_entre(depuis, jusqu_a),
                                     depuis, jusqu_a)
        except Exception as e:                                # noqa: BLE001
            # Un observateur qui tombe ne rend pas sourd : la phrase se capte,
            # se ferme et se transcrit comme si de rien n'était.
            self.journal.warning("🎧 annonce de pause : %s", e)

    def _annoncer_le_reste(self) -> None:
        """Ce qui n'a pas encore été annoncé, à la FERMETURE du segment.

        **La borne haute n'est pas celle de `_annoncer_la_pause`, et c'est le
        point délicat.** Là-bas, `len(tampon) − trames_silence` désigne le
        dernier mot, et la docstring explique pourquoi : l'annonce précède
        toujours la première prolongation. Ici, non — on arrive après zéro, une
        ou trois prolongations, et chacune a remis `_trames_silence` à zéro. La
        soustraction désignerait alors un point au milieu de la pause, et le
        morceau emporterait plusieurs secondes de silence.

        `_trames_depuis_parole` est le bon compteur : il n'est JAMAIS remis à
        zéro par une prolongation, seulement par une trame de parole. Il dit
        donc exactement combien de trames de silence terminent le tampon.

        Ne lève jamais, et ne touche à rien d'autre : un segment se ferme même
        si personne n'écoute son dernier morceau.
        """
        if self._sur_envoi_anticipe is None:
            return
        depuis = self._annonce_jusqu_a
        silence = self._trames_depuis_parole or 0
        jusqu_a = max(0, len(self._tampon) - silence)
        if jusqu_a <= depuis:
            # Tout a déjà été annoncé, ou il n'y a pas eu de parole du tout.
            return
        self._annonce_jusqu_a = jusqu_a
        try:
            self._sur_envoi_anticipe(self._audio_entre(depuis, jusqu_a),
                                     depuis, jusqu_a)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 annonce du reste : %s", e)

    def _reprise_de_parole(self) -> None:
        """La parole a repris après une annonce. Rouvre le droit d'annoncer.

        Le drapeau tombe ICI et nulle part ailleurs : c'est la parole qui
        termine une pause, pas une durée ni une prolongation.
        """
        if not self._pause_annoncee:
            return
        self._pause_annoncee = False
        if self._sur_reprise is None:
            return
        try:
            self._sur_reprise()
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 reprise de parole : %s", e)

    def _audio_entre(self, depuis: int, jusqu_a: int):
        import numpy as np
        morceau = self._tampon[depuis:jusqu_a]
        return np.concatenate(morceau) if morceau else np.zeros(0)

    def _texte_du_tampon(self) -> str:
        if self._transcrire is None:
            return ""
        try:
            return self._lire(self._audio())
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
        # LE RAPPEL D'ABORD, AVANT TOUT LE RESTE — § 5.2, critère B-2.
        #
        # Avant `reinitialiser()` (qui fait tomber `parle`) et avant la
        # transcription (qui bloque ce fil pendant des secondes). C'est
        # précisément cette fenêtre-là qui faisait sceller le tour en plein
        # milieu : entre les deux, la chaîne croyait que plus personne ne
        # parlait, et livrait.
        #
        # Il ne lève jamais : la capture d'une phrase ne se perd pas parce
        # qu'un compteur a mal tourné.
        if self._sur_fermeture is not None:
            try:
                self._sur_fermeture()
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🎧 rappel de fermeture : %s", e)
        # LE RESTE DE LA PAROLE, ANNONCÉ AVANT TOUTE REMISE À ZÉRO.
        #
        # Sans lui, l'envoi anticipé perdrait une parole, et pas une parole
        # rare : celle qu'on dit d'un trait sans pause au milieu, ou tout ce
        # qui a été dit APRÈS la dernière annonce. Le rassembleur n'envoie plus
        # rien quand le mode est actif (point 6 de la directive) — il faut donc
        # que tout morceau de parole soit couvert par une annonce, et c'est ici
        # la dernière chance de le garantir.
        self._annoncer_le_reste()
        audio = self._audio()
        trames, prolonge = self._trames_parole, self._prolonge
        ms = trames * mt.TRAME * 1000 // mt.SR
        # TOUT CE QU'ON GARDE SE PREND AVANT LA REMISE À ZÉRO. Le nombre de
        # trames et le cache de la fin de tour vivent dans l'état qu'on
        # s'apprête à effacer : les lire après rendait zéro et rien, donc le
        # cache ne correspondait jamais et Whisper repassait quand même.
        #
        # LE CACHE NE SURVIT PAS À LA FERMETURE. On le lit ici, on s'en sert
        # plus bas, et il n'est JAMAIS reposé sur l'écouteur : sa clé est un
        # nombre de trames de parole, et la phrase suivante peut très bien en
        # compter autant — elle recevrait alors le texte de celle-ci.
        cache, voix = self._cache, self._cache_voix
        self.reinitialiser()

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
            #
            # ICI LE TEXTE PASSE AVANT LA VOIX, et c'est voulu. Dans la zone
            # grise, la question n'est pas « qui parle » mais « est-ce de la
            # parole » — et c'est Whisper qui le sait. Identifier d'abord
            # ferait dire « une voix inconnue n'a pas la parole » à chaque
            # toux. L'attribution se fera après, comme avant.
            texte = self._transcrire_audio(audio, trames, cache)
            if texte:
                self.journal.info("🎧 réponse courte acceptée (%d ms) : « %s »",
                                  ms, texte)
                return Segment(audio=audio, verdict=COURT, texte=texte,
                               ms_parole=ms, prolonge=prolonge)
            self.journal.info("🎧 bruit ignoré (%d ms, rien de transcrit)", ms)
            return Segment(audio=audio, verdict=BRUIT, ms_parole=ms)

        # LA VOIX D'ABORD. Relevée à l'échéance si la fin de tour a joué —
        # même parole, même voix — et sinon maintenant.
        transcrire, qui = (voix[1] if voix is not None and voix[0] == trames
                           else self._identifie(audio))
        if not transcrire:
            self.journal.info("🎧 voix sans droit de parole — %d ms NON "
                              "transcrits", ms)
            return Segment(audio=audio, verdict=PAROLE, ms_parole=ms,
                           prolonge=prolonge, qui=qui, tu=True)
        texte = self._transcrire_audio(audio, trames, cache)
        return Segment(audio=audio, verdict=PAROLE, texte=texte,
                       ms_parole=ms, prolonge=prolonge, qui=qui,
                       chute=getattr(texte, "chute", None))

    def _identifie(self, audio) -> tuple:
        """`(transcrire, qui)`. **Ne lève jamais, et au doute on transcrit.**

        Une identification qui tombe ne doit pas faire perdre une parole : on
        rend « transcris, et je ne sais pas qui c'est », et la chaîne
        attribuera après, comme elle le faisait.
        """
        if self._identifier is None:
            return True, None
        try:
            rendu = self._identifier(audio)
            return bool(rendu[0]), rendu[1]
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 identification impossible (%s) — on "
                                 "transcrit, l'attribution se fera après", e)
            return True, None

    def _transcrire_audio(self, audio, parole: int = -1,
                          cache: Optional[tuple] = None) -> str:
        # Le cache de la fin de tour, s'il porte sur LA MÊME PAROLE. Comparer
        # le nombre de trames de parole suffit : entre les deux appels, seul
        # du silence a pu s'ajouter, et il n'ajoute rien au texte.
        if cache is not None and cache[0] == parole:
            return cache[1]
        if self._transcrire is None:
            return ""
        try:
            return self._lire(audio)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🎧 transcription impossible : %s", e)
            return ""

    def _lire(self, audio) -> Texte:
        """Transcrit, et GARDE le doute du décodeur. `.strip()` rend une
        chaîne nue : le doute se relit donc avant, et se repose après."""
        brut = self._transcrire(audio) or ""
        return Texte(str(brut).strip(), getattr(brut, "chute", None))


# ============================================================================
# La veille : ce que la surveillance lit de l'écoute, sans attendre personne
# ============================================================================
class Veille:
    """L'état de la détection de parole, tenu À JOUR quoi que fasse le
    découpage.

    **LA SURVEILLANCE DU BARGE-IN ÉTAIT GELÉE PENDANT CHAQUE DÉCODAGE.** Elle
    partageait le fil du découpage : une trame passait par elle, PUIS par
    l'écouteur — et l'écouteur, à la fermeture d'une phrase, décode. Deux à
    onze secondes pendant lesquelles aucune trame n'atteignait la
    surveillance ; elles lui arrivaient ensuite d'un bloc, en retard, et
    jugées sur l'état du lecteur de l'instant. Quelqu'un qui reprenait la
    parole par-dessus la synthèse à ce moment-là n'était entendu qu'une fois
    le décodage rendu.

    La surveillance a besoin de trois choses de l'écoute, et d'aucune qui
    demande d'avoir découpé quoi que ce soit : la probabilité de la trame, le
    seuil, et « quelqu'un parle-t-il encore ». Les voici, calculées sur le fil
    rapide. C'est le même contrat que lit `Chaine._surveiller` sur un
    `Ecouteur` — un banc qui conduit l'écouteur seul n'a donc rien à changer.

    `parle` enjambe les creux entre deux mots, comme le fait un segment
    ouvert : vrai de la première trame parlée jusqu'à `silence_ms` de silence.
    Il ne suit PAS les prolongations de l'écouteur — elles tiennent à un texte
    que ce fil n'a pas — et c'est sans conséquence ici : passé `silence_ms`
    sans un son, une pause réflexe est une fausse alerte, prolongation ou non.
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.derniere_proba = 0.0
        # Trames écoulées depuis la dernière trame PARLÉE. `None` = on n'a
        # encore rien entendu.
        self._depuis: Optional[int] = None

    @property
    def seuil(self) -> float:
        return _decimal(self.cfg, "vad_threshold", 0.5)

    @property
    def _trames_de_silence(self) -> int:
        return max(1, _entier(self.cfg, "silence_ms", 1500) * mt.SR
                   // 1000 // mt.TRAME)

    @property
    def parle(self) -> bool:
        n = self._depuis
        return n is not None and n < self._trames_de_silence

    def noter(self, p: float) -> bool:
        """Une trame de plus. Rend `True` à l'instant où l'on TOMBE dans le
        silence — c'est là que l'écouteur, avant, remettait la détection à
        zéro en fermant sa phrase."""
        self.derniere_proba = p
        if p >= self.seuil:
            self._depuis = 0
            return False
        if self._depuis is None:
            return False
        parlait = self.parle
        self._depuis += 1
        return parlait and not self.parle

    def reinitialiser(self) -> None:
        self.derniere_proba = 0.0
        self._depuis = None


class _Relais:
    """Ce que l'écouteur croit être sa détection de parole, en veille séparée.

    La VRAIE détection tourne sur le fil rapide — elle garde un état d'une
    trame à l'autre, et deux fils ne peuvent pas la nourrir chacun de son
    côté. L'écouteur reçoit donc la probabilité DÉJÀ calculée pour la trame
    qu'on lui tend. Ses remises à zéro ne touchent à rien : c'est le fil
    rapide qui les fait, au même instant audio (voir `Veille.noter`).
    """

    def __init__(self, vraie):
        self.vraie = vraie
        self.p = 0.0

    def probabilite(self, trame) -> float:
        return self.p

    def reinitialiser(self) -> None:
        return None

    def __getattr__(self, nom):
        return getattr(self.vraie, nom)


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
                 horodater: Optional[Callable[[], object]] = None,
                 veille: Optional[Veille] = None,
                 avant_decoupe: Optional[Callable[[object], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self.ecouteur = ecouteur
        self._sur_segment = sur_segment
        # LA VEILLE SÉPARÉE — voir `Veille`. Donnée, le micro tourne sur DEUX
        # fils : le rapide (détection de parole + second consommateur) et le
        # lent (découpage + décodage). Absente, un seul fil fait tout, comme
        # avant le 2026-11-19.
        self.veille = veille
        # Appelé sur le fil du DÉCOUPAGE, juste avant de tendre la trame à
        # l'écouteur : c'est là que la chaîne range la marque de capture, pour
        # qu'elle reste alignée sur ce que l'écouteur empile.
        self._avant_decoupe = avant_decoupe
        self._relais: Optional[_Relais] = None
        self._veilleur: Optional[threading.Thread] = None
        self._veille_a_vider = False
        # CE QU'ON SAVAIT À L'INSTANT DE LA CAPTURE, pas à celui du traitement.
        #
        # Le fil qui moud prend du retard — le décodage d'une phrase le bloque
        # des secondes, et les trames s'empilent derrière. Une question posée à
        # ce moment-là (« la synthèse parle-t-elle ? ») reçoit la réponse de
        # MAINTENANT pour un son capté AVANT : une phrase dite pendant que le
        # modèle réfléchissait se retrouvait jugée « pendant la synthèse »
        # parce que la lecture avait commencé entre-temps.
        #
        # `horodater` est appelé dans le rappel de capture et ne doit donc RIEN
        # coûter : il lit un état, il ne calcule pas. Ce qu'il rend voyage avec
        # la trame ; `marque` est celle de la trame qu'on est en train de
        # moudre. Absent, rien ne change.
        self._horodater = horodater
        self.marque: object = None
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
        # Entre le fil rapide et le fil lent, en veille séparée. Même borne et
        # même règle que `_attente` : c'est ELLE qui se remplit pendant un
        # décodage, et c'est le plus ancien qu'on jette.
        self._a_moudre: queue.Queue = queue.Queue(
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
            # En veille séparée, la remise à zéro de l'écouteur ne touche plus
            # la vraie détection : on la demande au fil qui la tient.
            self._veille_a_vider = True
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
            colis = (trame if self._horodater is None
                     else (trame, self._marquer()))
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
                self._attente.put_nowait(colis)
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
                    self._attente.put_nowait(colis)
                except queue.Full:                            # pragma: no cover
                    self.retardees += 1

        # L'ouvrier DÉMARRE AVANT le flux : sinon les premières trames
        # s'empilent sans personne pour les prendre.
        self._lancer_les_fils()
        try:
            self._flux = sd.InputStream(
                samplerate=mt.SR, channels=1, dtype="float32",
                blocksize=mt.TRAME, device=self.peripherique, callback=rappel)
            self._flux.start()
        except Exception as e:                                # noqa: BLE001
            self._flux = None
            self._arret.set()
            self._rendre_la_detection()
            return False, f"le micro n'a pas pu s'ouvrir : {e}"
        # ON NOMME L'APPAREIL. Un index est instable — il désigne un autre
        # micro dès qu'on débranche quelque chose — et sans son nom dans le
        # journal on ne sait pas, après coup, dans quoi l'on a parlé.
        self.journal.info("🎙 micro ouvert : %s (%d Hz, trames de %d)",
                          self._nom_ouvert(), mt.SR, mt.TRAME)
        return True, ""

    def _marquer(self) -> object:
        """La marque de capture. **Ne lève jamais** : on est dans le rappel
        temps réel, et une marque manquante ne vaut pas une trame perdue."""
        try:
            return self._horodater()
        except Exception:                                     # noqa: BLE001
            return None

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

    def _lancer_les_fils(self) -> None:
        """Un fil, ou deux en veille séparée. À part de `demarrer` pour qu'un
        banc puisse les lancer sans carte son."""
        if self.veille is not None:
            # DEUX FILS. Le rapide prend les trames à la capture, le lent
            # reçoit du rapide — et l'écouteur lit la probabilité par le
            # relais. `vraie` au cas où un micro précédent n'aurait pas rendu
            # la détection : on n'enveloppe jamais un relais dans un relais.
            vraie = self.ecouteur.ecoute
            self._relais = _Relais(getattr(vraie, "vraie", vraie))
            self.ecouteur.ecoute = self._relais
            self.veille.reinitialiser()
            self._veilleur = threading.Thread(target=self._veiller,
                                              name="micro-veille", daemon=True)
            self._ouvrier = threading.Thread(target=self._moudre,
                                             args=(self._a_moudre,),
                                             name="micro-moud", daemon=True)
            self._veilleur.start()
        else:
            self._ouvrier = threading.Thread(target=self._moudre,
                                             name="micro-moud", daemon=True)
        self._ouvrier.start()

    def _rendre_la_detection(self) -> None:
        """L'écouteur retrouve sa vraie détection de parole. Sans effet hors
        veille séparée, et sans effet deux fois."""
        relais, self._relais = self._relais, None
        if relais is not None and self.ecouteur.ecoute is relais:
            self.ecouteur.ecoute = relais.vraie

    def _pousser(self, colis) -> None:
        """Du fil rapide au fil lent. Jamais bloquant : le rapide ne doit
        attendre personne, c'est sa raison d'être."""
        try:
            self._a_moudre.put_nowait(colis)
            return
        except queue.Full:
            pass
        try:
            self._a_moudre.get_nowait()
            self.retardees += 1
        except queue.Empty:                                   # pragma: no cover
            pass
        try:
            self._a_moudre.put_nowait(colis)
        except queue.Full:                                    # pragma: no cover
            self.retardees += 1

    def _veiller(self) -> None:
        """Le fil RAPIDE, en veille séparée. Rien n'y bloque.

        La détection de parole, le second consommateur — le barge-in — puis on
        passe la trame au fil lent avec ce qu'on en sait. Tout ce qui prend du
        temps est de l'autre côté.
        """
        relais = self._relais
        vraie = relais.vraie if relais is not None else self.ecouteur.ecoute
        while True:
            try:
                colis = self._attente.get(timeout=0.2)
            except queue.Empty:
                if self._arret.is_set():
                    self._pousser(None)
                    return
                continue
            if colis is None:
                self._pousser(None)
                return
            trame, marque = (colis if isinstance(colis, tuple)
                             else (colis, None))
            if self._veille_a_vider:
                self._veille_a_vider = False
                self.veille.reinitialiser()
                try:
                    vraie.reinitialiser()
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎧 réinitialisation de la VAD : %s", e)
            try:
                p = float(vraie.probabilite(trame))
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🎧 VAD : %s", e)
                p = 0.0
            if self.veille.noter(p):
                # On vient de tomber dans le silence : la détection repart de
                # zéro, comme elle le faisait à chaque fermeture de phrase.
                try:
                    vraie.reinitialiser()
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎧 réinitialisation de la VAD : %s", e)
            if self._sur_trame is not None:
                try:
                    self._sur_trame(trame)
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎙 second consommateur : %s", e)
            self._pousser((trame, marque, p))

    def _moudre(self, source: Optional[queue.Queue] = None) -> None:
        """Le fil de travail. Il fait EXACTEMENT ce que faisait le rappel.

        Tout est ici — la VAD, le découpage, la transcription — et rien n'y
        est urgent : au pire on rend une phrase avec un peu de retard, ce que
        personne ne remarque. Dans le rappel, la même seconde de travail
        s'achetait avec une seconde de son jamais capté.
        """
        source = source if source is not None else self._attente
        while True:
            try:
                trame = source.get(timeout=0.2)
            except queue.Empty:
                if self._arret.is_set():
                    return
                continue
            if trame is None:
                return
            deja_veillee = False
            if isinstance(trame, tuple):
                if len(trame) == 3:
                    # VEILLE SÉPARÉE : le fil rapide a déjà fait la détection
                    # et servi le second consommateur. Il ne reste ici que le
                    # découpage, avec la probabilité qu'il a calculée.
                    trame, self.marque, p = trame
                    deja_veillee = True
                    if self._relais is not None:
                        self._relais.p = p
                else:
                    # La trame et ce qu'on savait en la captant — voir
                    # `horodater`.
                    trame, self.marque = trame
            if self._sur_trame is not None and not deja_veillee:
                try:
                    self._sur_trame(trame)
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎙 second consommateur : %s", e)
            if self._avant_decoupe is not None:
                try:
                    self._avant_decoupe(trame)
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🎙 avant le découpage : %s", e)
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
        veilleur, self._veilleur = self._veilleur, None
        if veilleur is not None:
            veilleur.join(timeout=2.0)
        self._rendre_la_detection()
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
