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
"""LA CHAÎNE VOCALE ASSEMBLÉE — § 4.2.

Toutes les pièces existent et se prouvent une par une ; celle-ci les fait
jouer ensemble. Elle est à part de la fenêtre pour la même raison que
l'`Ecouteur` est à part du `Micro` : ce qui décide doit s'éprouver sans écran,
sans carte son et sans modèle.

Ce qu'elle assemble, et dans quel ordre les choses se passent :

    micro ─► écouteur ─► segment ─► QUI parle ─► son RÔLE ─► la phrase part
      │                                │
      └─► barge-in ◄── écho ◄──────────┘
              │
              └─► pause réflexe / coupure du lecteur

**Trois gardes qui ne se déduisent pas du schéma.**

1. **Le rôle du locuteur décide si la phrase part** (§ 4.5, règle 1). Locuteur
   inconnu ⇒ rien ne part. C'est la garde qui compte le plus de toute cette
   couche : sans elle, n'importe qui passant près du poste commande l'agent.
   Sans carnet ni modèle d'empreinte, on présume UN SEUL utilisateur — c'est
   le comportement d'avant et il est correct sur un poste personnel.
2. **Le barge-in n'écoute pas trame par trame.** Une empreinte demande une
   demi-seconde ; on décide donc par FENÊTRE, et la réponse vaut pour les
   trames qui suivent. Recalculer à chaque trame coûterait un embedding
   soixante fois par seconde pour un verdict qui ne peut pas changer si vite.
3. **Ce qui remonte du micro ne remonte pas par le fil audio.** Le rappel de
   capture tourne en temps réel : on y décide, on n'y transcrit pas, et l'on
   ne parle surtout pas à l'interface. Le segment part dans une file, et un
   fil de travail le ramasse.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import math
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core import reactivite as rea
from core.voix import bargein as bg
from core.voix import anticipation as an
from core.voix import echelle as ec
from core.voix import diarisation as di
from core.voix import filtre_parole as fp
from core.voix import micro as mi
from core.voix import moteurs as mt
from core.voix import rassemblement as ra
from core.voix import roles as rl
from core.voix.parole import Interruption, Pipeline

logger = logging.getLogger("core.voix.chaine")

# CE QU'ON DIT EN OUVRANT LA SESSION, et pourquoi c'est là plutôt que dans la
# fenêtre : c'est une propriété de la CHAÎNE VOCALE — quiconque la démarre doit
# la prononcer, y compris un banc ou un lancement sans écran.
#
# Elle nomme la synthèse. Quelqu'un qui entre dans le bureau, entend une phrase
# et répond a le droit de savoir qu'il parle à un programme et que le micro est
# ouvert. C'est aussi ce que demande un poste de soin : la voix qui accueille
# ne doit jamais pouvoir se prendre pour une personne.
PHRASE_ACCUEIL = (
    "Bonjour. La voix que vous entendez est une voix de synthèse : je suis un "
    "assistant, pas une personne. Le micro est ouvert, je vous écoute.")

#: Ce qu'on donne à la transcription du tour déjà décodé : la FIN, en signes.
#: Voir `Chaine._amorce`.
AMORCE_SIGNES = 240


def emp_minimum() -> float:
    """La demi-seconde qu'exige une empreinte. Importée tard : ce module se
    charge sans torch, et le banc des contrats en dépend."""
    from core.voix.moteurs.empreinte import MINIMUM_S
    return MINIMUM_S


def _mots(texte: str) -> set:
    """Les mots d'une phrase, dépouillés de quoi les comparer.

    Whisper et la synthèse n'écrivent pas pareil — « Ravi d'être » revient en
    « Ravid être », « Gauthier » en « Gautier ». On compare donc des mots nus,
    sans accents ni ponctuation, et l'on ignore les plus courts : « de », « à »
    et « le » se retrouvent dans toutes les phrases et feraient ressembler
    n'importe quoi à n'importe quoi.
    """
    import unicodedata
    plat = unicodedata.normalize("NFD", texte.lower())
    plat = "".join(c if c.isalnum() or c.isspace() else " "
                   for c in plat if not unicodedata.combining(c))
    return {m for m in plat.split() if len(m) > 3}


def _coche(cfg, cle: str, defaut: bool) -> bool:
    """Une case du corps. Illisible ⇒ le défaut, jamais une exception ici."""
    v = cfg.lire(f"core.{cle}", defaut)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
    return bool(v)


def _entier(cfg, cle: str, defaut: int) -> int:
    """Un nombre du corps. Vide ou illisible ⇒ le défaut, jamais une exception."""
    try:
        return int(float(cfg.lire(f"core.{cle}", defaut)))
    except (TypeError, ValueError):
        return defaut


def _decimal(cfg, cle: str, defaut: float) -> float:
    """Idem, en virgule. Le défaut plutôt qu'une exception au fil de la parole."""
    try:
        return float(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


@dataclass
class Phrase:
    """Ce que la chaîne remonte : une phrase, et de qui."""
    texte: str = ""
    locuteur: Optional[str] = None
    role: str = rl.DEFAUT
    provisoire: bool = False
    # LA PHRASE S'ARRÊTE-T-ELLE AU MILIEU ? C'est la réponse à Q1 (§ 1.8 du
    # briefing), et elle ne dit RIEN de « le prompt est-il fini » — c'est
    # l'accumulateur qui tranche cela, et seulement en conjonction avec le
    # silence. Ici on ne répond qu'à « faut-il espérer d'autres chunks ».
    inachevee: bool = False
    # LEQUEL DES TROIS INDICES A RÉPONDU « OUI » — § 9.4 point 1. Un mot du
    # vocabulaire fermé de `core.reactivite.CRITERES`, ou `""`. Il voyage avec
    # la phrase parce qu'il se CONNAÎT ici, à la transcription, et ne se lit
    # que bien plus tard, au scellement : entre les deux, il n'y a aucun autre
    # porteur. Jamais de contenu, jamais un morceau du texte.
    motif_inacheve: str = ""
    ms_parole: int = 0
    audio: object = None

    @property
    def peut_embarquer(self) -> bool:
        return rl.peut_embarquer(self.role)


@dataclass
class Morceau:
    """UN BOUT DE PAROLE À ENVOYER SANS ATTENDRE LA FIN — § 4.1.

    Il voyage dans la MÊME file que les segments, et ce n'est pas une économie
    de code : c'est la garde 2 du § 8.1. « Rien ne part tant qu'une
    transcription est en cours » devient vrai sans rien écrire, parce que le
    fil de travail ne fait qu'une chose à la fois et dans l'ordre. Deux files
    auraient demandé un verrou de plus, et ce verrou aurait eu à connaître
    l'ordre d'arrivée — qu'une file FIFO sait déjà.

    `depuis` et `jusqu_a` sont des rangs de trames dans le tampon de l'écouteur.
    Ils ne servent qu'au journal : la coupure tombe dans un silence d'au moins
    une seconde, donc aucun mot n'est à cheval et il n'y a rien à recoller.
    """
    audio: object = None
    depuis: int = 0
    jusqu_a: int = 0


@dataclass
class Qui:
    """Ce qu'on a su d'une voix AVANT de transcrire — et qu'on ne recalcule
    pas après. C'est exactement ce que rend `Chaine._qui`, porté par le
    segment jusqu'à `_traiter`."""
    nom: Optional[str] = None
    provisoire: bool = False
    echo: bool = False


#: Combien de marques de capture on garde — une par trame. Très au-delà du plus
#: long segment (`segment_max_ms`, quinze secondes) : la borne ne mord jamais
#: sur un segment réel, elle empêche seulement la mémoire de monter.
MARQUES_MAX = 4096


@dataclass
class Instantane:
    """L'état de la synthèse PENDANT qu'un son était capté. Porté par le
    segment, lu à l'attribution.

    **C'est la réponse à « dans quelle situation cette parole a-t-elle été
    dite ? », et elle ne se relit pas après coup.** Jusqu'au 2026-11-19
    l'attribution posait la question au lecteur au moment où elle TRAITAIT le
    segment — une à plusieurs secondes après la capture. Une phrase dite
    pendant que le modèle réfléchissait, traitée alors que la lecture venait
    de commencer, était jugée « pendant la synthèse » : exigence durcie, écho
    présumé, et parfois jetée comme notre propre voix.

    Deux faits, et ils ne se remplacent pas :

      • la SYNTHÈSE — sur combien de trames du segment elle jouait, et depuis
        combien de temps elle s'était tue quand il a commencé ;
      • la SORTIE — le micro entend-il l'assistant (haut-parleur) ou non
        (casque). Le barge-in en tenait compte ; l'attribution, non.

    De ces deux faits sort la seule question qui compte : **notre voix
    peut-elle être dans ce son ?** Si non, l'assistant ne concourt pas, rien
    ne se durcit, et le filet par le texte ne s'applique pas.
    """
    trames: int = 0
    trames_synthese: int = 0
    # Très grand = la synthèse n'avait jamais parlé (même convention que
    # `Lecteur.depuis_la_fin_s`).
    depuis_debut_s: float = 1e9
    # `True` haut-parleur, `False` casque, `None` pas encore établi.
    on_s_entend: Optional[bool] = None
    # La sortie est-elle DITE par le réglage, ou seulement constatée ? Un
    # constat peut se tromper, un réglage engage celui qui l'a posé.
    sortie_reglee: bool = False

    @property
    def part_synthese(self) -> float:
        return self.trames_synthese / self.trames if self.trames else 0.0

    def synthese_en_jeu(self, garde_s: float) -> bool:
        """La synthèse jouait pendant le segment, ou venait de se taire."""
        return self.trames_synthese > 0 or self.depuis_debut_s <= garde_s

    def echo_possible(self, garde_s: float) -> bool:
        """Notre voix peut-elle être dans ce son ? Au doute sur la sortie,
        oui : c'est le côté qui ne renvoie pas l'écho au modèle."""
        return self.on_s_entend is not False and self.synthese_en_jeu(garde_s)

    def filet_texte(self, garde_s: float) -> bool:
        """Le filet par le texte a-t-il quelque chose à attraper ?

        Il reste tendu quand le casque n'est que CONSTATÉ : si le constat est
        faux, c'est lui qui rattrape l'écho que l'acoustique ne regarde plus.
        Casque RÉGLÉ, il se retire — sinon répéter à l'assistant ce qu'il
        vient de dire resterait impossible.
        """
        if self.on_s_entend is False and self.sortie_reglee:
            return False
        return self.synthese_en_jeu(garde_s)

    def dit(self, garde_s: float) -> str:
        """En clair, pour le journal."""
        if self.trames_synthese:
            synthese = (f"synthèse sur {self.part_synthese * 100:.0f} % du "
                        f"segment")
        elif self.depuis_debut_s <= garde_s:
            synthese = (f"synthèse tue depuis {self.depuis_debut_s:.1f} s au "
                        f"départ")
        else:
            synthese = "synthèse muette"
        sortie = {True: "haut-parleur", False: "casque",
                  None: "sortie non établie"}[self.on_s_entend]
        if self.on_s_entend is not None:
            sortie += " (réglé)" if self.sortie_reglee else " (constaté)"
        echo = ("écho possible" if self.echo_possible(garde_s)
                else "écho impossible")
        return f"{synthese} · {sortie} · {echo}"


class Chaine:

    """Le montage. Les moteurs et le carnet lui sont DONNÉS.

    Rien n'est construit ici : c'est le corps qui charge les moteurs et ouvre
    le carnet du micro courant, et c'est ce qui permet au banc de tout doubler.
    """

    # LE DROIT DE S'ENGAGER NAÎT FERMÉ, ET IL VIT SUR LA CLASSE.
    #
    # MESURÉ, séance du 2026-12-15 23:30 : la synthèse ne se faisait plus
    # entendre du tout, sauf la phrase d'intro. Au journal,
    # `t_premiere_phrase` et `t_premier_son` nuls sur TOUS les tours vocaux, et
    # un outil refusé avec « la réponse n'a jamais été engagée ».
    #
    # La cause : `silence_s` vaut `inf` tant que personne n'a jamais parlé, et
    # le battement tourne cinq fois par seconde dès le ▶. Le tout premier
    # battement tirait donc l'engagement dans le vide — il n'y avait aucune
    # réponse à engager — et posait « déjà dit ». Or ce drapeau ne retombait
    # qu'à une REPRISE de parole, qui n'arrive jamais sur une phrase dite d'un
    # trait. Toutes les réponses retenues le restaient, pour la séance entière.
    #
    # D'où la règle : **c'est le MORCEAU ENVOYÉ qui ouvre le droit de
    # s'engager**, pas le temps qui passe. Tant qu'aucun morceau n'est parti,
    # il n'y a rien à engager, et un silence de dix minutes ne change rien à
    # cela. Sur la classe, parce qu'une chaîne se monte aussi sans son
    # constructeur — les bancs le font — et qu'un `AttributeError` tomberait
    # alors dans le battement, c'est-à-dire sur tout le produit.
    _engagement_dit = True

    def __init__(self, cfg, *, ecoute=None, transcription=None, synthese=None,
                 empreinte=None, fin_de_tour=None, chevauchement=None,
                 roles: Optional[rl.Roles] = None,
                 voix: Optional[dict] = None,
                 generosites: Optional[dict] = None,
                 assistant=None,
                 sur_phrase: Optional[Callable[[Phrase], None]] = None,
                 sur_rejet: Optional[Callable[[str], None]] = None,
                 sur_segment: Optional[Callable] = None,
                 # L'ÉCHELLE A PRÉVENU QUE LA LECTURE SAUTE — § 6.2 point 3.
                 # Appelé DEPUIS LE FIL AUDIO : l'application doit repasser par
                 # `after()`. Elle y compose l'enveloppe et décide du sort du
                 # modèle ; la chaîne, elle, ne sait pas ce qu'est un tour.
                 sur_interruption: Optional[Callable] = None,
                 # UNE LECTURE VIENT DE S'ACHEVER, quelle qu'en soit la cause.
                 # C'est le moment où une parole GARDÉE part enfin (point 6).
                 sur_fin_de_lecture: Optional[Callable[[], None]] = None,
                 # L'ENVOI ANTICIPÉ — § 4.1 et § 9.3. Deux rappels, et ils
                 # partent tous deux DU FIL DE TRAVAIL, jamais de la trame :
                 # ce qu'ils déclenchent — un tour, une interruption — n'a
                 # rien à faire dans un rappel de carte son.
                 sur_morceau: Optional[Callable[[str], None]] = None,
                 sur_engagement: Optional[Callable[[], None]] = None,
                 # LA REPRISE DE PAROLE, remontée au corps. Elle existait déjà
                 # pour le COMPTE (étape 2) ; elle doit maintenant pouvoir
                 # interrompre une réponse, et c'est la fenêtre qui sait si
                 # une réponse retenue existe.
                 sur_reprise_parole: Optional[Callable[[], None]] = None,
                 interruption: Optional[Interruption] = None,
                 lecteur=None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.journal = journal or logger
        self._horloge = horloge
        self.moteurs = {mt.ECOUTE: ecoute, mt.TRANSCRIPTION: transcription,
                        mt.SYNTHESE: synthese, mt.EMPREINTE: empreinte,
                        mt.FIN_DE_TOUR: fin_de_tour,
                        mt.CHEVAUCHEMENT: chevauchement}
        self.roles = roles if roles is not None else rl.Roles()
        self._sur_phrase = sur_phrase or (lambda _p: None)
        self._sur_rejet = sur_rejet or (lambda _m: None)
        # TOUT segment fermé, avant le moindre filtrage. Sans ce fil, une
        # phrase transcrite en chaîne vide disparaissait sans un mot : on
        # parlait, rien ne remontait, et rien ne disait si c'était l'écoute,
        # la transcription ou le rôle qui avait écarté.
        self._sur_segment = sur_segment or (lambda _s: None)
        self._sur_interruption = sur_interruption or (lambda _i: None)
        self._sur_fin_de_lecture = sur_fin_de_lecture or (lambda: None)
        self._sur_morceau = sur_morceau or (lambda _t: None)
        self._sur_engagement = sur_engagement or (lambda: None)
        self._sur_reprise_parole = sur_reprise_parole or (lambda: None)
        # L'ENGAGEMENT SE DIT UNE FOIS PAR MORCEAU ENVOYÉ. Voir le défaut
        # mesuré au-dessus de l'attribut de classe : il naît FERMÉ.
        self._engagement_dit = True
        self.interruption = interruption if interruption is not None \
            else Interruption(self.journal)

        # LA VOIX DE L'ASSISTANT VIENT DU CARNET quand il en garde une.
        # C'est ce que faisait l'archive, et c'est meilleur que de la
        # RÉAPPRENDRE à chaque démarrage : une empreinte prise sur la sortie
        # PROPRE de la synthèse ne ressemble pas à ce que le micro entend
        # après le haut-parleur et la pièce. L'assistant ne se reconnaissait
        # donc pas lui-même, et se coupait la parole tout seul.
        self.echo = bg.Echo(cfg, empreinteur=empreinte, reference=assistant,
                            journal=self.journal)
        self.bargein = bg.BargeIn(cfg, echo=self.echo, horloge=horloge,
                                  journal=self.journal)
        # L'ÉCHELLE D'INTERRUPTION — § 6.2. Elle vit À CÔTÉ du barge-in et
        # non à sa place : la case `interruption_graduee` choisit laquelle des
        # deux tranche, et décochée c'est le barge-in, à la ligne près.
        self.echelle = ec.Echelle(cfg, horloge=horloge, journal=self.journal)
        self.suivi = di.Suivi(cfg, empreinteur=empreinte, voix=voix or {},
                              generosites=generosites or {},
                              assistant=assistant,
                              # LA MÊME MÉMOIRE que le barge-in, et non la même
                              # valeur de départ. C'est toute la différence, et
                              # elle s'est payée : la voix de synthèse s'apprend
                              # EN SÉANCE quand le carnet n'en a pas encore pour
                              # ce timbre, et elle n'était posée QUE dans
                              # l'écho. Le suivi gardait son `None` de démarrage
                              # pour toute la session, l'assistant ne concourait
                              # donc plus, et sa propre voix repartait au modèle
                              # sous le nom de l'utilisateur.
                              source_assistant=lambda: self.echo.reference,
                              horloge=horloge, journal=self.journal)
        self.lecteur = lecteur
        # LES SEGMENTS EN VOL — § 5.2 de `docs/scellement_en_vol.md`.
        #
        # Un segment est « en vol » entre l'instant où l'écouteur DÉCIDE de le
        # fermer et l'instant où le fil de travail a fini de le traiter. Dans
        # cet intervalle — deux à onze secondes, le temps de Whisper —
        # `ecouteur.parle` dit « silence » alors que la personne parle encore.
        # C'est là que le tour se scellait en plein milieu.
        #
        # UN ENTIER SOUS VERROU, et non un drapeau porté par l'écouteur. Un
        # drapeau que l'écouteur baisserait en sortant de `_fermer()` laisse un
        # trou entre `return segment` et `_segments.put()` — le fil audio passe
        # par `Micro._livrer` → `_sur_segment` → `_deposer`. Un battement dans
        # ce trou scelle. C'est court, et c'est exactement la classe de défaut
        # dont on se méfie. Décrémenté par CELUI QUI CONSOMME, le compteur n'a
        # pas de trou.
        #
        # Le verrou n'est pas une précaution de style : `+= 1` n'est pas
        # atomique, et deux fils y touchent — celui qui moud et celui qui
        # travaille.
        self._verrou_vol = threading.Lock()
        self._en_vol = 0
        # Le dernier silence annoncé au rassembleur. **Mesure seulement** — il
        # n'entre dans aucune décision ; voir `_battre` et `_livrer`.
        self._dernier_silence = 0.0
        # Le moteur de transcription prend-il une amorce ? Voir
        # `_prend_une_amorce` — relevé une fois par moteur.
        self._amorces_prises: dict = {}
        # LE SUIVI DES VOIX A DEUX FILS DEPUIS QUE L'ATTRIBUTION PASSE AVANT
        # LE TEXTE : celui qui moud identifie, celui qui travaille ouvre les
        # tours. Le suivi tient un état en plusieurs gestes — voix courante,
        # votes — et deux fils qui s'y croisent le laisseraient à moitié écrit.
        self._verrou_suivi = threading.RLock()
        self.ecouteur = mi.Ecouteur(
            cfg, ecoute or _EcouteSourde(),
            transcrire=self._transcrire, fin_de_tour=self._fin_de_tour,
            sur_fermeture=self._segment_ferme,
            # LES DEUX ANNONCES DE PAUSE — étape 2 du § 7 de
            # `docs/briefing_envoi_speculatif.md`. Elles ne font RIEN partir :
            # elles comptent, pour qu'on sache sur de vraies séances combien de
            # fois un envoi anticipé aurait tiré et combien de fois la parole a
            # repris derrière.
            sur_envoi_anticipe=self._pause_reperee,
            sur_reprise=self._parole_reprise,
            identifier=self._identifier,
            # Le seuil que le détecteur publie pour la langue réglée — le
            # multilingue en a un par langue (`languages.json`), l'anglais
            # aucun. L'écouteur ne s'en sert que si `eou_threshold` vaut 0.
            seuil_modele=getattr(self.moteurs.get(mt.FIN_DE_TOUR), "seuil",
                                 None),
            horloge=horloge, journal=self.journal)
        self.micro: Optional[mi.Micro] = None

        self._segments: queue.Queue = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._arret = threading.Event()
        # ON NE LIVRE PAS UN TOUR DE PAROLE DÈS QU'IL SE FERME. La capture
        # ferme sur un silence, et un silence d'hésitation ressemble trait pour
        # trait à un silence de fin. Le rassembleur laisse au locuteur le temps
        # de reprendre : s'il reprend, les deux morceaux ne font qu'un message.
        self.rassembleur = ra.Rassembleur(
            self._livrer,
            delai_s=self._patience_reelle(cfg),
            # `tour_max_ms`, PAS `segment_max_ms` : le premier borne ce qu'on
            # accumule, le second un morceau capté. Les confondre coupait la
            # parole à quinze secondes — la valeur juste pour un segment, très
            # loin de l'être pour quelqu'un qui explique ce qu'il veut.
            plafond_s=_entier(cfg, "tour_max_ms", 120000) / 1000.0,
            # LA PATIENCE EN PLUS quand la dernière phrase s'arrête au milieu.
            # Elle ne coupe personne — on est dans le silence — elle borne
            # seulement l'espoir d'une suite qui ne vient peut-être pas.
            delai_inacheve_s=_entier(cfg, "rassemblement_inacheve_ms",
                                     8000) / 1000.0,
            horloge=horloge, journal=self.journal)
        # Des consommateurs SUPPLÉMENTAIRES de trames — l'enrôlement. Ils
        # s'ajoutent et se retirent en séance, alors que le barge-in est là
        # tout le temps : les mêler ferait que fermer la fenêtre d'enrôlement
        # débrancherait aussi la surveillance.
        self._observateurs: list = []
        # UNE SEULE LECTURE À LA FOIS. Voir `dire` : deux réponses lues en même
        # temps sont inaudibles, et le micro les entend comme deux voix
        # superposées — donc comme un barge-in.
        self._verrou_parole = threading.Lock()
        self._fenetre_echo: list = []
        # Quelles trames de cette fenêtre portent de la PAROLE. La fenêtre
        # reste entière — la segmentation a besoin d'audio contigu — mais
        # l'empreinte ne voit que celles-ci : un souffle n'a pas de signature.
        self._fenetre_parle: list = []
        # `False` = « c'est l'utilisateur ». C'est le bon défaut TANT QU'ON NE
        # PEUT PAS JUGER — sans modèle d'empreinte ni voix de synthèse apprise,
        # tout ce qu'on entend est l'utilisateur, et c'est le comportement de
        # l'archive. Mais dès qu'on PEUT juger, le défaut devient le DOUTE le
        # temps de mesurer : voir `_surveiller`.
        self._verdict_echo: Optional[bool] = False
        # Celui qu'on entend a-t-il le droit d'interrompre l'assistant ?
        # `None` = on ne sait pas, et le doute LAISSE PASSER : refuser toute
        # coupure sur un poste sans carnet ferait régresser ce qui marchait.
        self._droit_de_couper: Optional[bool] = None
        # Combien de fenêtres D'AFFILÉE portent la preuve qu'on nous coupe. La
        # preuve change avec la sortie — superposition au haut-parleur, voix
        # autorisée reconnue au casque — mais la DURÉE exigée est la même, et
        # une fenêtre isolée ne suffit jamais : la mesure se trompe parfois
        # d'une fenêtre, et couper est irréversible.
        self._preuves = 0
        # Dit UNE FOIS par lecture pourquoi le barge-in au casque ne prend pas.
        self._dit_refus_casque = False
        self._derniere_mesure = None
        # LE MICRO NOUS ENTEND-IL ? `None` = on ne sait pas encore.
        #
        # Ce fait commande tout le régime du barge-in, et il change d'un poste
        # à l'autre sans qu'aucun réglage ne le dise :
        #
        #   • HAUT-PARLEURS — la synthèse revient au micro. Quelqu'un qui parle
        #     par-dessus produit donc une SUPERPOSITION, et c'est elle qui doit
        #     déclencher la pause ;
        #   • CASQUE — elle n'y revient jamais. Il n'y a jamais de
        #     superposition, et attendre celle-ci rendrait le barge-in
        #     impossible. La pause doit alors s'appuyer directement sur la
        #     reconnaissance d'une voix DU CARNET ayant le droit d'interrompre.
        #
        # On ne le devine pas : on le CONSTATE. Entendre notre propre voix
        # pendant que nous lisons le prouve ; ne jamais rien entendre d'une
        # lecture entière prouve l'inverse.
        self._couplage_constate: Optional[bool] = None
        # Combien de lectures se sont achevées sans que le micro capte quoi que
        # ce soit. Une seule ne prouve rien — une phrase courte dans une pièce
        # calme peut passer inaperçue.
        self._lectures_muettes = 0
        # Combien de fenêtres la lecture en cours a fournies, et sur combien on
        # s'est reconnu. C'est la PART qui distingue notre écho — présent du
        # premier au dernier mot — de quelqu'un qui coupe, présent un instant.
        self._fenetres_lecture = 0
        self._fenetres_nous = 0
        # La voix de l'assistant TELLE QUE LE MICRO L'ENTEND, apprise pendant
        # l'annonce d'ouverture. Elle vaut mieux que celle prise sur le signal
        # propre de la synthèse, et c'est elle qu'on écrit au carnet.
        self.assistant_entendu: Optional[list] = None
        self._parlait = False
        # Le pipeline EN COURS, le temps d'une phrase. C'est par lui que la
        # phrase se rejoue apres une fausse alerte.
        self._pipeline = None
        # CE QU'ON A FINI DE DIRE, UNE FOIS LE PIPELINE PARTI. Sans ce relevé,
        # `etat_de_lecture()` répondrait « rien n'a été entendu » à l'instant
        # précis où tout vient de l'être — et le § 3.3 écrirait au modèle que sa
        # réponse n'a pas été entendue alors qu'elle vient d'être lue en entier.
        self._lues_apres_coup: list = []
        self._dernier_assistant = ""
        # LE VERROU DE ⏭. Vrai : TOUTE synthèse à venir est passée — rien n'est
        # synthétisé, rien n'est lu, le texte s'écrit quand même au fil —
        # jusqu'à ce qu'on le lève. Voir `sauter`.
        self.sauter_tout = False
        # UNE MARQUE PAR TRAME : ce que faisait la synthèse quand la trame a
        # été captée. Écrites et lues par le SEUL fil qui moud — c'est ce qui
        # dispense de verrou — et alignées sur les trames : la queue de cette
        # file, sur la longueur d'un segment, EST l'histoire de ce segment.
        # Voir `Instantane`.
        self._marques: collections.deque = collections.deque(
            maxlen=MARQUES_MAX)
        # CE QUE LA SURVEILLANCE LIT DE L'ÉCOUTE quand elle a son propre fil —
        # voir `mi.Veille`. `None` : elle lit l'écouteur, comme avant, et c'est
        # ce que fait tout banc qui conduit la chaîne sans micro.
        self._veille: Optional[mi.Veille] = None
        # L'instantané du segment qu'on est en train d'attribuer. PAR FIL :
        # celui qui moud identifie pendant que celui qui travaille traite, et
        # chacun a le sien. Il voyage ainsi jusqu'à `_qui_par_zones` sans
        # changer la signature de `_qui`, que les bancs doublent.
        self._local = threading.local()

    # ==================================================================
    # ⏭ — passer, et passer TOUT
    # ==================================================================
    def sauter(self, tout: Optional[bool] = None) -> bool:
        """Passe la phrase en cours ; `tout` pose ou lève le VERROU. Rend l'état
        du verrou.

        Demandé tel quel : « ce bouton, il faut pouvoir le bloquer pour zapper
        toutes les synthèses qui arrivent ». ⏭ ne passait qu'une phrase : la
        suivante enchaînait, et sur une réponse de vingt phrases on appuyait
        vingt fois. Verrouillé, plus rien ne se dit — ni ce qui est en cours,
        ni ce qui est déjà synthétisé d'avance dans le pipeline, ni ce qui
        arrivera — et le fil continue de s'écrire : on lit au lieu d'écouter.

        Le verrou vit sur la chaîne et non sur un pipeline : un pipeline ne
        dure qu'une lecture, le verrou doit tenir d'une réponse à l'autre.
        """
        if tout is not None:
            self.sauter_tout = bool(tout)
        lecteur = self.lecteur
        if lecteur is not None and getattr(lecteur, "parle", False):
            try:
                lecteur.arreter()
            except Exception as e:                            # noqa: BLE001
                self.journal.info("⏭ la phrase n'a pas pu être passée : %s", e)
        return self.sauter_tout

    # ==================================================================
    # Ce que l'écouteur emprunte aux moteurs
    # ==================================================================
    def _transcrire(self, audio) -> str:
        """Transcrit — sauf ce qui est ÉTABLI comme notre propre voix.

        LA TRANSCRIPTION EST CE QUI COÛTE, ET ON LA PAYAIT POUR RIEN. Relevé en
        séance, douze fois dans une conversation :

            🎙 15 s de parole sans pause — on ferme d'office
            Processing audio with duration 00:14.976
            VAD filter removed 00:00.256 of audio
            🔇 c'était ma propre voix — rien ne remonte

        Quinze secondes de notre propre lecture, passées à Whisper en entier,
        puis jetées par le filtre d'écho — qui se trouvait APRÈS. On payait le
        plus cher pour apprendre ce qu'une empreinte de quelques dizaines de
        millisecondes disait déjà.

        **ON NE COUPE QUE SUR UNE CERTITUDE.** `est_nous` rend trois réponses,
        et seule `True` écarte : au doute on transcrit, parce qu'un morceau
        mêlé — la voix de quelqu'un qui nous coupe — rend précisément ce
        doute-là, et que ses mots sont ce qu'on veut le plus au monde à cet
        instant. Le prix d'une transcription inutile est du temps ; celui d'une
        parole perdue est un tour de conversation.

        Le filtre d'aval n'est pas retiré pour autant : il attrape ce qui passe
        ici — le doute, justement — et il le fait sur le texte autant que sur
        l'empreinte.
        """
        m = self.moteurs.get(mt.TRANSCRIPTION)
        if m is None:
            return ""
        try:
            if self.echo.est_nous(
                    audio, depuis_la_fin_s=self.lecteur.depuis_la_fin_s
                    if self.lecteur is not None else 1e9,
                    voix_connues=self.suivi.voix) is True:
                self.journal.info(
                    "🔇 %.1f s de notre propre voix — rien à transcrire",
                    len(audio) / mt.SR)
                return ""
        except Exception as e:                                # noqa: BLE001
            # Un défaut d'empreinte ne doit pas faire perdre une parole : on
            # transcrit, et le filtre d'aval fera son travail comme avant.
            self.journal.debug("🔇 pré-filtre d'écho indisponible : %s", e)
        texte = (m.transcrire(audio, amorce=self._amorce())
                 if self._prend_une_amorce(m) else m.transcrire(audio)) or ""
        # LE DOUTE DU DÉCODEUR VOYAGE AVEC LE TEXTE. Le moteur le pose sur
        # lui-même à chaque passage (`derniere_chute`) ; on le relit ICI, sur
        # le même fil et à l'instant — une phrase plus tard il décrirait un
        # autre texte. Un moteur qui ne le mesure pas rend `None`, et
        # l'indice se tait.
        return mi.Texte(texte, getattr(m, "derniere_chute", None))

    @property
    def voix_avant_texte(self) -> bool:
        """Le réglage, relu à chaque phrase — il est déclaré « vif »."""
        return _coche(self.cfg, "voix_avant_texte", True)

    def _identifier(self, audio) -> tuple:
        """LA VOIX AVANT LE TEXTE. Rend `(transcrire, qui)`.

        **Reconnaître une voix ne demande que le son.** Jusqu'au 2026-09-29
        l'ordre était : transcrire, PUIS identifier, PUIS vérifier le droit de
        parole. Une voix qui n'avait pas la parole était donc décodée en
        entier avant d'être écartée — du calcul pour rien, et surtout les
        paroles d'un passant transcrites, et leurs quarante premiers signes
        écrits au journal. Sur un poste de soin, c'est ce dernier point qui
        compte.

        **C'EST LA MÊME ATTRIBUTION, PAS UNE SECONDE.** `_qui` est appelé ici,
        une fois, et son verdict voyage avec le segment jusqu'à `_traiter`,
        qui ne le recalcule pas. Un contrôle rapide de plus — une empreinte
        sur tout le segment, comparée au carnet — aurait coûté 35 à 150 ms à
        CHAQUE phrase, et se serait trompé là où `_qui` ne se trompe pas : un
        segment où deux voix se suivent donne une empreinte mêlée, alors que
        l'attribution par zones rend la phrase à qui a le plus parlé.

        Ce qui part au modèle NE CHANGE PAS : les mêmes voix sont acceptées,
        les mêmes refusées, par le même code. Seul l'ordre change.

        Ne lève pas — l'écouteur rattrape et transcrit. Décoché, on rend
        « transcris » sans rien savoir, et tout se passe comme avant.
        """
        if not self.voix_avant_texte:
            return True, None
        # L'INSTANTANÉ SE PREND ICI, sur le fil qui moud, tant que la queue
        # des marques est encore celle de ce son.
        instantane = self._instantane_de(audio)
        with self._verrou_suivi:
            with self._sous(instantane):
                nom, provisoire, echo = self._qui(audio)
        qui = Qui(nom=nom, provisoire=provisoire, echo=echo)
        if echo:
            return False, qui
        return rl.peut_parler(self._role(nom)), qui

    def _prend_une_amorce(self, moteur) -> bool:
        """Ce moteur accepte-t-il le contexte ? Lu sur sa SIGNATURE, une fois.

        Le contrat la déclare (`Transcription.transcrire(audio, amorce)`),
        mais un moteur déposé — ou un double de banc — écrit avant elle ne la
        connaît pas, et lui passer un argument qu'il ignore lèverait à CHAQUE
        phrase : plus rien ne serait transcrit, pour un contexte dont il se
        passait très bien. On regarde donc avant d'appeler, plutôt que de
        rattraper un `TypeError` qui pourrait aussi bien venir de l'intérieur
        du moteur.
        """
        cle = id(moteur)
        if self._amorces_prises.get("moteur") != cle:
            import inspect
            try:
                parametres = inspect.signature(moteur.transcrire).parameters
                prend = "amorce" in parametres or any(
                    p.kind is inspect.Parameter.VAR_KEYWORD
                    for p in parametres.values())
            except (TypeError, ValueError):
                prend = False
            if not prend:
                self.journal.info(
                    "🎧 le moteur « %s » ne prend pas d'amorce : chaque "
                    "morceau est transcrit sans le contexte du tour",
                    getattr(moteur, "nom", type(moteur).__name__))
            self._amorces_prises = {"moteur": cle, "prend": prend}
        return bool(self._amorces_prises.get("prend"))

    def _amorce(self) -> str:
        """Ce que le tour en cours a DÉJÀ décodé — la fin seulement.

        **L'AMORCE EXISTAIT ET PERSONNE NE LA PASSAIT.** Le contrat du moteur
        la déclare (« le contexte des segments précédents »), Whisper la reçoit
        en `initial_prompt` — et la chaîne appelait `transcrire(audio)` tout
        court. Chaque morceau était donc décodé comme s'il commençait une
        phrase. Tant que le silence de fin de phrase valait 2,5 s, un tour
        tenait presque toujours en un morceau et cela ne se voyait pas ; à
        700 ms, un tour en fait trois ou quatre, et la continuité compte.

        Le contexte est ce que le RASSEMBLEUR retient : les morceaux déjà
        transcrits du tour qui n'est pas encore parti. Un tour envoyé vide le
        rassembleur, donc l'amorce — le tour suivant repart de rien, et c'est
        voulu : ce qui a été dit au modèle ne doit pas teinter ce qu'on lui
        dira.

        **La fin seulement** (`AMORCE_SIGNES`) : ce qui éclaire un morceau est
        ce qui le précède immédiatement, et le décodeur paie chaque jeton
        d'amorce — mesuré, 0,19 s pour une trentaine de mots sur small.

        Ne lève jamais : un contexte qu'on n'a pas su lire ne vaut pas une
        parole perdue.
        """
        try:
            rassembleur = getattr(self, "rassembleur", None)
            texte = (rassembleur.texte_en_attente()
                     if rassembleur is not None else "").strip()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 amorce indisponible : %s", e)
            return ""
        if len(texte) <= AMORCE_SIGNES:
            return texte
        # On repart d'un MOT ENTIER : une amorce qui commence au milieu d'un
        # mot donne au décodeur un jeton qui n'existe pas.
        return texte[-AMORCE_SIGNES:].split(" ", 1)[-1]

    def _fin_de_tour(self, texte: str) -> float:
        m = self.moteurs.get(mt.FIN_DE_TOUR)
        if m is None:
            # Sans détecteur, on se fie au silence — le comportement d'avant.
            return 1.0
        return m.probabilite(texte, self._dernier_assistant)

    # ==================================================================
    # Écouter
    # ==================================================================
    def demarrer(self, peripherique=None) -> tuple[bool, str]:
        if self.moteurs.get(mt.ECOUTE) is None:
            return False, ("aucune détection de parole n'est chargée — le "
                           "micro ne servirait à rien")
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="chaine-voix",
                                     daemon=True)
        self._fil.start()
        # LA SURVEILLANCE SUR SON PROPRE FIL, sauf si l'on a décoché la case.
        # Sans cela elle est gelée pendant chaque décodage — voir `mi.Veille`.
        self._veille = (mi.Veille(self.cfg)
                        if _coche(self.cfg, "veille_separee", True) else None)
        self.journal.info(
            "🎙 surveillance du barge-in : %s",
            "sur son propre fil — elle ne dépend plus du décodage"
            if self._veille is not None else
            "sur le fil du découpage (case décochée) — gelée pendant chaque "
            "décodage")
        self.micro = mi.Micro(self.ecouteur, self._deposer,
                              peripherique=peripherique,
                              sur_trame=self._surveiller,
                              horodater=self._horodater,
                              veille=self._veille,
                              avant_decoupe=self._marquer_la_trame,
                              journal=self.journal)
        return self.micro.demarrer()

    def arreter(self) -> None:
        self._arret.set()
        if self.micro is not None:
            self.micro.arreter()
            self.micro = None
            # Une phrase en cours au moment de l'arrêt a bien été DITE.
            dernier = self.ecouteur.conclure()
            if dernier is not None:
                self._segments.put(dernier)
                # On laisse au ramasseur le temps de la prendre avant de le
                # réveiller pour la sortie, sinon elle part avec lui.
                time.sleep(0.05)
        if self.lecteur is not None:
            self.lecteur.arreter()
        fil, self._fil = self._fil, None
        if fil is not None:
            # On réveille le ramasseur : sans ce jeton il dort sur sa file
            # jusqu'au bout de son délai, et l'arrêt paraît lent.
            self._segments.put(None)
            fil.join(timeout=2.0)
        # CE QUI ATTEND PART QUAND MÊME, et c'est le contrat d'au-dessus : une
        # phrase en cours au moment de l'arrêt A BIEN ÉTÉ DITE. Le rassembleur
        # ne fait que la retenir le temps d'une reprise possible ; l'arrêt est
        # une fin de message comme une autre, et plus sûre que le silence.
        #
        # APRÈS le `join`, jamais avant : sinon le ramasseur y dépose le
        # dernier segment pendant qu'on vide, et il repart avec lui.
        self.rassembleur.battre(occupe=False, silence_s=float("inf"),
                                forcer=True)

    def vider(self) -> int:
        """Jette ce qui est en cours et ce qui attend. Rend le compte jeté.

        Sans elle, une phrase commencée pendant l'étape précédente se fermait
        au début de la suivante et la validait toute seule : on n'avait rien
        dit, et l'essai passait au vert. Un banc qui se valide lui-même ne
        prouve rien, et il rassure — ce qui est pire.
        """
        n = 0
        self.ecouteur.reinitialiser()
        while True:
            try:
                self._segments.get_nowait()
                n += 1
            except queue.Empty:
                break
        # LE COMPTEUR AVEC. On vide la file SANS traiter : les segments qu'elle
        # portait n'atteindront jamais leur `finally`, et le compte resterait
        # en l'air — donc la chaîne « occupée » pour le reste de la séance,
        # c'est-à-dire un message retenu sans fin.
        with self._verrou_vol:
            self._en_vol = 0
        # Y COMPRIS LE MESSAGE RETENU : « ce qui attend » est exactement ce que
        # le rassembleur garde. L'oublier ici, et non le livrer : c'est le sens
        # de `vider`, à l'inverse de l'arrêt.
        if self.rassembleur.oublier():
            n += 1
        self._rouvrir_le_tour()
        return n

    @property
    def niveau_db(self) -> float:
        return self.micro.niveau_db if self.micro is not None else -99.0

    def couper_micro(self, oui: bool = True) -> None:
        if self.micro is not None:
            self.micro.couper(oui)

    def ecouter_pendant(self, ecoute: bool) -> None:
        """Le crochet de `Pipeline` — et il ne DOIT rien faire au micro.

        `ecoute=True` en commençant à parler, `False` en finissant. Le nom dit
        « surveille », pas « coupe » : il sert à ARMER une surveillance dans
        les montages où elle ne tourne pas en permanence. Chez nous le
        barge-in reçoit toutes les trames, tout le temps.

        Je l'ai câblé deux fois de travers — d'abord sur `couper_micro`, qui
        fermait le micro au premier mot de l'assistant ; puis sur son inverse,
        qui le fermait à la dernière syllabe et le laissait fermé pour le
        reste de la séance. Les deux fois, le symptôme était le même et
        illisible : « micro coupé » dans le journal, puis plus une phrase.
        **Ce crochet ne touche donc à rien**, et cette méthode existe pour le
        DIRE plutôt que de laisser un `None` qu'on rebranchera un jour.
        """
        return None

    # -- le fil audio : décider, jamais travailler --------------------------
    def observer(self, rappel: Callable[[object], None]) -> Callable[[], None]:
        """Fait suivre les trames à quelqu'un d'autre. Rend de quoi le retirer.

        C'est par là que passe l'enrôlement : il a besoin du son brut, il ne
        doit rien décider, et il doit pouvoir se retirer sans toucher au reste.
        """
        self._observateurs.append(rappel)

        def retirer():
            if rappel in self._observateurs:
                self._observateurs.remove(rappel)
        return retirer

    def _surveiller(self, trame) -> None:
        """Le barge-in, depuis le rappel de capture. **Temps réel.**

        On n'y calcule une empreinte que par FENÊTRE, jamais par trame : une
        empreinte demande une demi-seconde d'audio, et le verdict ne peut pas
        changer soixante fois par seconde.
        """
        # CE QU'ON LIT DE L'ÉCOUTE : la veille quand la surveillance a son
        # propre fil, l'écouteur sinon. Jamais un mélange des deux — en veille
        # séparée, l'écouteur a du retard, et c'est justement ce retard qu'on
        # ne veut plus voir ici.
        vive = self._veille if self._veille is not None else self.ecouteur
        for rappel in list(self._observateurs):
            try:
                rappel(trame)
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🎧 observateur : %s", e)
        if self.lecteur is None:
            return
        # `il_parle`, et non `assistant` : ce fichier recoit AUSSI un
        # parametre `assistant` qui est le VECTEUR de la voix de synthese.
        # Deux choses differentes sous le meme nom dans le meme fichier,
        # c'est une confusion qu'on finit toujours par payer (invariant 8).
        il_parle = self.lecteur.parle
        depuis = self.lecteur.depuis_la_fin_s

        if il_parle and not self._parlait:
            # L'ASSISTANT VIENT D'OUVRIR LA BOUCHE. Le verdict d'avant ne vaut
            # plus rien, et il faut une demi-seconde d'audio pour en former un
            # neuf. Pendant ce temps-là, le défaut décide de tout :
            #
            #   • `False` — « c'est l'utilisateur » — faisait compter notre
            #     PROPRE voix comme une interruption. À sept cents
            #     millisecondes, la pause réflexe se déclenchait et la synthèse
            #     se coupait au milieu de sa phrase, sans que personne ait
            #     parlé ;
            #   • `None` — le DOUTE — ne compte pas et n'efface pas. La pause
            #     ne part donc pas sur du vide, et qui parle vraiment sera
            #     entendu dès la première fenêtre mesurée.
            #
            # Mais on ne doute QUE si l'on saura trancher ensuite : sans modèle
            # d'empreinte ni voix de synthèse apprise, douter pour toujours
            # rendrait le barge-in impossible. Là, on garde `False`.
            self._verdict_echo = None if self._peut_juger_echo() else False
            # Et l'on ne sait pas encore QUI parle : le doute laisse passer,
            # sans quoi la première demi-seconde serait un veto systématique.
            self._droit_de_couper = None
            self._fenetre_echo = []
            self._fenetre_parle = []
            # Et la preuve repart : elle porte sur la phrase qu'on est en train
            # de lire, pas sur la précédente.
            self._preuves = 0
            self._dit_refus_casque = False
            self._fenetres_lecture = self._fenetres_nous = 0
        if not il_parle and self._parlait:
            # LA LECTURE VIENT DE S'ACHEVER : on sait si le micro nous a
            # entendus. C'est ce fait, et lui seul, qui décide du régime du
            # barge-in — superposition au haut-parleur, reconnaissance directe
            # au casque.
            self._conclure_sur_le_couplage()
        self._parlait = il_parle

        if not il_parle and depuis > self.echo.garde_s and \
                not self.bargein.en_pause and self.bargein.ms_parole == 0 \
                and not self.echelle.active:
            # Rien à surveiller : ni lecture en cours, ni traîne, ni parole
            # déjà commencée. On ne paie rien.
            self._fenetre_echo = []
            self._fenetre_parle = []
            return

        # UN SOUFFLE N'A PAS DE SIGNATURE, et c'est le fond de l'affaire.
        #
        # On accumulait toutes les trames, silences compris, puis on tirait une
        # empreinte de l'ensemble. Une fenêtre à moitié muette ne désigne
        # personne — elle rend un vecteur qu'on croit mesuré et qui ne l'est
        # pas — et c'est pourtant lui qui décidait du droit de couper.
        #
        # **Mais on ne peut pas simplement JETER les silences**, et c'est le
        # piège : la segmentation a besoin d'audio CONTIGU pour placer ses
        # bornes à dix-sept millisecondes près. Recoller des morceaux de parole
        # lui fabriquerait des frontières qui n'existent pas.
        #
        # On garde donc la fenêtre entière POUR ELLE, et l'on note à part
        # quelles trames portent de la parole : c'est sur celles-là seules
        # qu'on empreinte.
        self._fenetre_echo.append(trame)
        self._fenetre_parle.append(vive.derniere_proba >= vive.seuil)
        besoin = self._trames_fenetre_echo()
        if len(self._fenetre_echo) >= besoin:
            import numpy as np
            fenetre = np.concatenate(self._fenetre_echo)
            # LA PAROLE SEULE, pour tout ce qui identifie.
            parlees = [t for t, p in zip(self._fenetre_echo,
                                         self._fenetre_parle) if p]
            voix = (np.concatenate(parlees) if parlees
                    else np.zeros(0, dtype="float32"))
            if len(voix) < int(emp_minimum() * mt.SR):
                # PAS ASSEZ DE PAROLE POUR IDENTIFIER QUOI QUE CE SOIT. On ne
                # juge pas — et l'on n'efface pas : la fenêtre continue de
                # s'allonger jusqu'à en contenir assez, ou jusqu'à sa borne.
                if len(self._fenetre_echo) >= self._trames_fenetre_max():
                    self._fenetre_echo = []
                    self._fenetre_parle = []
                return
            # LE CARNET ENTRE DANS LE DUEL, et c'est ce qui manquait.
            #
            # `est_nous` sait comparer la fenêtre à NOTRE voix ET à celles
            # qu'on connaît, puis trancher par CONTRASTE — « de qui est-ce le
            # plus proche, et de combien ». On l'appelait sans lui donner le
            # carnet : il retombait donc sur un seuil absolu, « ressemble-t-il
            # assez à l'assistant », qui ne sait rien dire quand deux voix se
            # ressemblent.
            #
            # Or on SAIT si elles se ressemblent : les deux empreintes sont
            # là. Une voix d'utilisateur proche de celle de la synthèse est
            # exactement le cas que le seuil absolu tranchait au hasard, et
            # que le contraste tranche bien — et quand l'écart est trop mince
            # pour conclure, il rend un DOUTE plutôt qu'une réponse fausse.
            self._verdict_echo = self.echo.est_nous(
                voix, depuis_la_fin_s=depuis,
                voix_connues=self.suivi.voix)
            # LA SEULE QUESTION QUI DÉCIDE DU RÉGIME : le micro entend-il
            # l'ASSISTANT ?
            #
            # Pas « le micro entend-il quelque chose » — au casque, ce quelque
            # chose serait l'utilisateur, et l'on conclurait exactement à
            # l'envers. Il faut avoir RECONNU notre propre voix pendant qu'on
            # lisait : c'est la seule observation qui prouve que la synthèse
            # revient au micro.
            if il_parle:
                self._fenetres_lecture += 1
                if self._verdict_echo is True:
                    self._fenetres_nous += 1
            # ET QUI C'EST, dans la même fenêtre. On a déjà payé l'empreinte.
            #
            # `pendant_tts` durcit l'exigence parce que le signal est alors un
            # MÉLANGE — notre voix plus, peut-être, quelqu'un. Au casque il n'y
            # a pas de mélange : la fenêtre est propre, la mesure vaut ce
            # qu'elle vaut d'ordinaire, et durcir reviendrait à refuser une
            # reconnaissance parfaitement bonne. On ne durcit donc que là où il
            # y a vraiment de quoi douter.
            self._droit_de_couper = self._droit_de_couper_de(
                voix,
                pendant_tts=il_parle and self._on_s_entend is not False)

            # EN CAS DE DOUTE, ON ACCUMULE — on ne jette pas la fenêtre.
            #
            # C'est la seconde ressource quand l'acoustique ne tranche plus, et
            # elle ne coûte que du temps. Une demi-seconde d'audio suffit à
            # faire une empreinte, pas à la rendre STABLE : une voix change de
            # timbre sur un mot, une syllabe sourde ressemble à tout le monde.
            # Rejuger sur la fenêtre suivante, aussi courte, ne ferait que
            # retirer le même dé.
            #
            # Tant qu'on doute, la fenêtre s'ALLONGE donc — et la mesure
            # suivante porte sur tout ce qu'on a entendu, pas sur le dernier
            # fragment. Dès qu'un verdict tombe, on repart de zéro : ce qui est
            # tranché n'a plus à peser sur la suite.
            #
            # Bornée, parce qu'une fenêtre qui grandit sans fin finirait par
            # mêler deux locuteurs et par coûter une empreinte de plus en plus
            # chère à chaque trame.
            doute = (self._droit_de_couper is None
                     or self._verdict_echo is None)
            if doute and len(self._fenetre_echo) < self._trames_fenetre_max():
                self.journal.debug(
                    "🎙 doute — on garde les %.1f s de parole déjà entendues "
                    "et l'on attend la suite plutôt que de rejuger sur un "
                    "fragment", len(voix) / mt.SR)
            else:
                self._fenetre_echo = []
                self._fenetre_parle = []
            # DEUX VOIX PENDANT QUE NOUS PARLONS : L'UNE EST LA NÔTRE.
            #
            # C'est le seul raisonnement de ce fichier qui ne dépende d'aucune
            # ressemblance, et c'est pour cela qu'il vaut. Quand la synthèse
            # lit, elle est forcément l'une des deux voix entendues — donc
            # l'autre est quelqu'un, et ce quelqu'un est en train de la couper.
            # On tranche sans avoir eu à identifier personne dans le mélange,
            # là où l'empreinte, elle, ne ressemble plus à rien.
            #
            # Le morceau mêlé, lui, ne s'attribue pas : on ne le détricote pas,
            # donc il ne sert qu'à cette décision-là.
            if il_parle:
                melange = self._melange(fenetre)
                # UNE SEULE FENÊTRE NE COUPE PAS — ON CONFIRME.
                #
                # La segmentation se trompe parfois d'une fenêtre : un
                # claquement, une syllabe explosive, une réverbération un peu
                # forte, et elle voit deux locuteurs là où il n'y en a qu'un.
                # Sur cette seule mesure, on couperait l'assistant en pleine
                # phrase — et couper est irréversible, contrairement à la
                # pause.
                #
                # On exige donc que le chevauchement TIENNE sur plusieurs
                # fenêtres d'affilée. Un défaut de mesure dure une fenêtre ;
                # quelqu'un qui parle par-dessus dure tout le temps qu'il
                # parle. C'est la même prudence qu'ailleurs dans ce fichier —
                # on ne pose un geste irréversible que sur une mesure qui a
                # survécu à la suivante.
                # LA PREUVE N'EST PAS LA MÊME SELON LA SORTIE, LA DURÉE SI.
                #
                #   • HAUT-PARLEUR — la synthèse revient au micro. Quelqu'un
                #     qui parle par-dessus produit une SUPERPOSITION, et c'est
                #     elle qui fait preuve ;
                #   • CASQUE — elle n'y revient jamais, aucune superposition ne
                #     se produira. Ce qu'on entend pendant la lecture n'est
                #     donc JAMAIS notre écho : c'est quelqu'un. La preuve est
                #     alors la reconnaissance d'une voix DU CARNET portant le
                #     droit d'interrompre — pas une voix inconnue, pas un
                #     bruit : le carnet, et le rôle.
                #
                # Dans les deux cas la preuve doit TENIR, et tenir la même
                # durée : `overlap_hold_ms`. Une fenêtre isolée ne met pas la
                # synthèse en pause.
                if self._on_s_entend is False:
                    preuve = self._droit_de_couper is True
                    # ON DIT POURQUOI ON NE COUPE PAS. Au casque, la preuve
                    # exigée est la RECONNAISSANCE : si la voix ne bat pas
                    # l'inconnu, le barge-in ne se déclenche jamais — et les
                    # motifs qui l'expliquent sont en `debug`, alors que
                    # l'application tourne en `info`. Le système savait
                    # exactement pourquoi il refusait, et ne le disait pas :
                    # on constatait « le barge-in ne marche pas au casque »
                    # sans le moindre fil à tirer.
                    #
                    # UNE FOIS PAR LECTURE, pas par trame — c'est ce qui avait
                    # fait choisir `debug` : à cinquante trames par seconde, le
                    # fil deviendrait illisible et l'on cesserait de le lire,
                    # ce qui revient à ne rien dire.
                    if not preuve and not self._dit_refus_casque:
                        self._dit_refus_casque = True
                        m = self._derniere_mesure
                        self.journal.info(
                            "🎙 barge-in au casque : pas encore de droit de "
                            "couper (%s) — mesure %s ; il faut %.1f s de "
                            "parole reconnue d'affilée (overlap_hold_ms)",
                            {None: "on ne sait pas encore",
                             False: "voix refusée"}.get(
                                 self._droit_de_couper, "?"),
                            ("%s à %.2f, seuil %.2f" % m) if m else
                            "aucune (pas assez de parole dans la fenêtre)",
                            self._preuves_requises
                            * self._trames_fenetre_echo() * mt.TRAME / mt.SR)
                else:
                    preuve = melange is True
                self._preuves = self._preuves + 1 if preuve else 0
                if self._preuves >= self._preuves_requises:
                    self._droit_de_couper = True
                    self._verdict_echo = False
                    if self._on_s_entend is False:
                        # AU CASQUE, LA COUPURE EST DIRECTE — et c'est la même
                        # raison qui l'explique et qui explique la pause
                        # ailleurs.
                        #
                        # La pause réflexe existe pour DÉSAMBIGUÏSER : elle
                        # retire notre voix du mélange et rend une fenêtre
                        # propre, sur laquelle on saura enfin dire qui parle.
                        # Au casque, il n'y a pas de mélange à défaire. La
                        # fenêtre est déjà propre, la voix est déjà reconnue,
                        # et elle porte déjà le droit d'interrompre : la mettre
                        # en pause pour vérifier ce qui est établi n'ajouterait
                        # qu'un délai avant de rendre la parole à quelqu'un qui
                        # l'a demandée.
                        self._couper_net("voix autorisée reconnue "
                                         "(sortie au casque)")
                        return
                elif il_parle and self._on_s_entend is False:
                    # LE DOUTE PENDANT QU'ON RASSEMBLE LA PREUVE. Il ne compte
                    # pas et n'efface pas — c'est exactement ce qu'il faut ici :
                    # laisser passer ferait partir la pause au bout des sept
                    # cents millisecondes du réflexe, avant que la preuve soit
                    # faite.
                    self._verdict_echo = None
                # ET L'INVERSE N'EST PAS VRAI — LE CASQUE LE PROUVE.
                #
                # J'avais écrit la règle miroir : « une seule voix pendant que
                # nous lisons, donc c'est la nôtre ». Elle semble aussi
                # certaine que celle du dessus, et elle est FAUSSE.
                #
                # Elle suppose que la synthèse revient au micro. Au casque,
                # elle n'y revient jamais : quand quelqu'un parle par-dessus,
                # le micro n'entend QUE lui, sans aucune superposition. La
                # règle conclurait « c'est nous », et le barge-in ne
                # fonctionnerait plus du tout sur un casque — c'est-à-dire dans
                # la configuration où il sert le plus.
                #
                # Ce que l'absence de superposition apporte vraiment est plus
                # modeste et plus utile : la fenêtre est PROPRE. Une empreinte
                # prise dessus vaut quelque chose, alors qu'une empreinte prise
                # sur un mélange ne vaut rien. On garde donc le verdict d'écho
                # tel qu'il a été mesuré — c'est le moment où il est fiable.

        if self.graduee:
            # L'ÉCHELLE PREND LA MAIN — § 6.2, et le barge-in n'est pas
            # consulté DU TOUT. Ses deux verdicts — pause réflexe et coupure
            # ferme — sont précisément ce que l'échelle remplace : les laisser
            # courir en parallèle ferait agir deux machines sur la même voix,
            # et la coupure ferme lèverait le drapeau du tour entier que le
            # point 8 veut justement laisser tranquille.
            self._agir_echelle(self.echelle.trame(
                vive.parle, assistant_parle=il_parle,
                vad=vive.derniere_proba >= vive.seuil,
                nous=self._verdict_echo, droit=self._droit_de_couper))
            return

        v = self.bargein.trame(vive.parle, assistant_parle=il_parle,
                               # LE VERDICT DE CETTE TRAME-CI, à côté de
                               # « un segment est ouvert ». Le second enjambe
                               # les creux entre deux mots — c'est son métier —
                               # mais il reste vrai pendant toute la traîne de
                               # silence, et le barge-in la comptait pour de la
                               # parole. Voir `BargeIn.trame`.
                               vad=vive.derniere_proba >= vive.seuil,
                               nous=self._verdict_echo,
                               # LE DROIT PART AVEC LA TRAME, et pas seulement
                               # en veto après coup. Le barge-in accumule des
                               # millisecondes de parole ; les lui laisser
                               # compter pour une voix qui n'a pas le droit de
                               # couper, puis annuler sa décision ensuite,
                               # faisait repartir le compte à la trame suivante
                               # et le journal se remplissait d'« IGNORÉ ».
                               droit=self._droit_de_couper)

        # LE DROIT DE COUPER EST UN RÔLE, pas un niveau sonore. Le barge-in ne
        # décidait que sur l'écho : n'importe quelle voix passant près du poste
        # — un collègue dans le couloir, quelqu'un qui entre — coupait la
        # synthèse en cours, alors qu'elle n'a pas même le droit d'alimenter le
        # modèle. Une voix qu'on refuse d'écouter ne peut pas faire taire
        # l'assistant : ce serait lui donner par le bruit ce qu'on lui refuse
        # par le carnet (§ 4.2, échelle des rôles).
        #
        # `None` — on ne sait pas trancher — laisse passer : sans modèle
        # d'empreinte ni voix enrôlée, refuser toute coupure rendrait le
        # barge-in impossible sur un poste personnel qui marchait.
        # ET SEULEMENT SI L'ASSISTANT PARLE. Un droit d'INTERROMPRE ne se
        # demande que s'il y a quelque chose à interrompre.
        #
        # Le barge-in rend le même verdict COUPURE dans deux situations que
        # rien ne distingue ensuite : « on m'a coupé la parole » quand
        # l'assistant parlait, et « quelqu'un parle depuis 1,2 s, rends-lui la
        # main » quand il se taisait. Le veto de rôle s'appliquait aux deux —
        # et la parole d'un inconnu était donc JETÉE alors que personne n'était
        # en train de parler. Mesuré en séance : « coupure ferme (1184 ms de
        # parole, l'assistant se taisait) » suivi de « coupure IGNORÉ ».
        #
        # Refuser d'ÉCOUTER quelqu'un est un autre réglage — le rôle « ignorée »
        # du carnet — et il s'applique ailleurs, sur la phrase. Ici on ne juge
        # que le droit de couper.
        if (il_parle and v.quoi in (bg.PAUSE, bg.COUPURE)
                and self._droit_de_couper is False):
            self.journal.info("🎙 %s IGNORÉ — cette voix n'a pas le droit "
                              "d'interrompre l'assistant", v.quoi)
            # ON REMET LE COMPTEUR À ZÉRO. Sans cela la parole continue de
            # s'accumuler et la coupure repart à la trame suivante : le veto
            # ne ferait que la retarder d'une image.
            self._rouvrir_le_tour()
            return

        if v.quoi in (bg.PAUSE, bg.COUPURE):
            # ON DIT CE QU'ON A CRU ENTENDRE. Sans le verdict d'écho dans le
            # journal, une coupure sur sa propre voix se lit exactement comme
            # une coupure légitime.
            qui = {True: "notre écho", False: "quelqu'un d'autre",
                   None: "on ne sait pas"}[self._verdict_echo]
            self.journal.info("🎙 %s : %d ms de parole attribuée à « %s »",
                              v.quoi, v.ms_parole, qui)
        if v.quoi == bg.PAUSE:
            # RÉVERSIBLE : on se tait, la génération continue. Si l'utilisateur
            # se ravise, la phrase se rejoue depuis son début.
            #
            # ET L'ON SE TAIT VRAIMENT. `arreter()` seul ne coupe que le
            # morceau en cours : la boucle de lecture enchaînait aussitôt sur
            # le suivant, et l'assistant n'a jamais cessé de parler. Le micro
            # restait donc sur un mélange, où rien ne s'identifie — c'est ce
            # qui empêchait la coupure ferme de partir tant que l'utilisateur
            # parlait. Voir `Pipeline.suspendre`.
            self.lecteur.arreter()
            p = self._pipeline
            if p is not None:
                p.suspendre()
        elif v.motif == "fausse alerte — on rejoue":
            # ET ON REJOUE VRAIMENT. Je m'étais arrêté à la moitié du contrat :
            # la pause coupait la lecture et personne ne la reprenait jamais.
            # Une pause réflexe déclenchée par un bruit — ou par notre propre
            # écho — tronquait donc la phrase DÉFINITIVEMENT, et l'on croyait
            # à une synthèse qui s'arrête toute seule.
            self._rejouer()
        elif v.quoi == bg.COUPURE:
            self.lecteur.arreter()
            self.interruption.lever(f"barge-in — {v.motif}")
            # ON SORT DE LA PAUSE, sinon la lecture attendrait une reprise qui
            # ne viendra pas. L'interruption suffirait — `_attendre_la_reprise`
            # la consulte — mais laisser un drapeau posé derrière soi est une
            # dette qu'on finit par payer ailleurs.
            p = self._pipeline
            if p is not None:
                p.reprendre()
            # ET L'ÉCOUTE TOLÈRE UN SILENCE D'AMORÇAGE. Qui vient de couper a
            # interrompu pour DIRE quelque chose, et il lui faut un instant
            # pour le formuler. Sans cela, ce temps-là ferme le segment et
            # coupe sa demande en deux — c'est l'origine des deux réponses
            # revenues ensemble. (Mécanisme de l'archive,
            # `bargein_tail_patience_ms`.)
            self.ecouteur.apres_coupure()
            # ON NE ROUVRE PAS LE TOUR ICI. Je l'avais ajouté en croyant que le
            # compteur de parole restait armé — il ne l'est pas, `trame()` le
            # remet à zéro en rendant la coupure. Ce qui se répétait à
            # l'identique venait du SEUIL, pas du compteur : une pause était
            # prise pour un silence, et la coupure repassait à 1,2 s au lieu de
            # 3 s. Voir `BargeIn.trame`.
            #
            # Et rouvrir le tour ici effacerait aussi le plafond de fausses
            # alertes — donc rearmerait la pause réflexe que ce plafond venait
            # justement de couper.

    # ==================================================================
    # L'échelle d'interruption — § 6.2 du tour découplé
    # ==================================================================
    @property
    def graduee(self) -> bool:
        """La case `interruption_graduee` est-elle cochée ?

        **Relue à chaque trame**, et non figée à la construction : on la coche
        en séance pour essayer, et un réglage qui ne prendrait qu'au prochain
        lancement serait un réglage qu'on tourne sans effet. Ne lève jamais —
        une configuration illisible rend le comportement d'aujourd'hui, pas une
        panne de voix.
        """
        try:
            return bool(self.cfg.lire("core.interruption_graduee", False))
        except Exception:                                     # noqa: BLE001
            return False

    @property
    def en_lecture(self) -> bool:
        """Une lecture est-elle en cours ? Lu depuis le fil de Tk, donc sans
        le moindre verrou : c'est un attribut, posé et retiré par `_dire_seul`.
        """
        return self._pipeline is not None

    def _agir_echelle(self, geste) -> None:
        """Le geste de l'échelle, traduit en actes sur la voix.

        **L'échelle ne touche à rien elle-même**, et c'est ce qui permet
        d'éprouver les onze scénarios du § 6.2 sans carte son. Elle rend un
        geste ; la traduction est ici, au seul endroit qui connaît à la fois le
        lecteur et le pipeline.
        """
        quoi = getattr(geste, "quoi", ec.RIEN)
        if quoi == ec.RIEN:
            return
        p = self._pipeline
        if quoi == ec.BAISSER:
            # LA VOIX BAISSE, ELLE NE S'ARRÊTE PAS. Un mot d'écoute ne coûte
            # alors rien du tout : ni phrase répétée, ni blanc.
            self.lecteur.attenuer(self.echelle.baisse)
        elif quoi == ec.REMONTER:
            # Elle remonte SANS RIEN RÉPÉTER : on ne l'avait pas tue.
            self.lecteur.attenuer(1.0)
        elif quoi == ec.PAUSE:
            # LA PAUSE SERT À VÉRIFIER (§ 6.2 ter). Les deux gestes, et le
            # second est celui qu'on oublie : `arreter()` seul coupe le morceau
            # en cours, puis la boucle de lecture enchaîne sur le suivant.
            self.lecteur.arreter()
            if p is not None:
                p.suspendre()
        elif quoi == ec.REPRENDRE:
            # ON REMONTE AVANT DE RELIRE, jamais après : la phrase repartirait
            # sinon à voix basse, c'est-à-dire inaudible au moment même où l'on
            # veut qu'elle soit entendue.
            self.lecteur.attenuer(1.0)
            self._rejouer(getattr(geste, "motif", ""))
        elif quoi == ec.SAUTER:
            self._jeter_la_lecture(
                f"interruption graduée — {getattr(geste, 'critere', '')}",
                critere=getattr(geste, "critere", ""))

    def jeter_la_lecture(self, motif: str) -> bool:
        """Jette ce qui restait à lire. Rend `False` s'il n'y avait rien.

        Publique parce que la transcription s'en sert : un mot d'arrêt dit
        par-dessus la lecture arrive des secondes après que la durée a décidé,
        et c'est lui qui tranche alors (§ 6.4 point 1).
        """
        return self._jeter_la_lecture(motif)

    def _jeter_la_lecture(self, motif: str, critere: str = "") -> bool:
        """Le corps du saut — § 6.2 point 3.

        **Sans attendre la fin de la phrase de l'utilisateur**, et sans
        toucher au drapeau d'interruption : jeter la voix n'est pas interrompre
        le modèle (point 8). Deux gestes, dans cet ordre : la phrase en cours
        se coupe net (`arreter`), ce qui RESTE est jeté (`jeter`).
        """
        p = self._pipeline
        if p is None:
            return False
        # LE RELEVÉ SE PREND AVANT DE JETER, et c'est la seule fenêtre où il
        # est juste : le `finally` du pipeline verse la phrase en cours aux
        # lues, et `en_cours` n'existe plus. Or c'est précisément elle que
        # l'enveloppe cite avec ses points de suspension.
        try:
            lues, en_cours, restantes = p.etat_de_lecture()
        except Exception:                                     # noqa: BLE001
            lues, en_cours, restantes = [], "", []
        self.lecteur.attenuer(1.0)
        self.lecteur.arreter()
        p.jeter(motif)
        # ET L'ÉCOUTE TOLÈRE UN SILENCE D'AMORÇAGE. Qui vient de couper a
        # interrompu pour DIRE quelque chose, et il lui faut un instant pour le
        # formuler — sans quoi ce temps-là ferme le segment et coupe sa
        # demande en deux.
        try:
            self.ecouteur.apres_coupure()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("\U0001f3a7 apres coupure : %s", e)
        self._prevenir(ec.Interrompue(
            critere=critere, motif=motif, lues=list(lues), en_cours=en_cours,
            restantes=list(restantes), cumul_ms=self.echelle.cumul,
            coupures=self.echelle.coupures))
        return True

    def suspendre_la_lecture(self) -> bool:
        """La voix RESTE tue — la classe « attente » du § 6.4 point 1."""
        p = self._pipeline
        if p is None:
            return False
        self.lecteur.arreter()
        p.suspendre()
        return True

    def reprendre_la_lecture(self) -> bool:
        """La voix repart à la phrase qu'elle venait de dire."""
        if self._pipeline is None:
            return False
        self.lecteur.attenuer(1.0)
        self._rejouer("on reprend")
        return True

    def _prevenir(self, interrompue) -> None:
        """Prévient l'application. **Ne lève jamais, et ne bloque pas.**

        Un afficheur qui casse ne doit pas coûter la voix : on est sur le fil
        audio, et une exception qui remonte d'ici tuerait la capture.
        """
        try:
            self._sur_interruption(interrompue)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("\U0001f39a interruption non rapportee : %s", e)

    def _droit_de_couper_de(self, fenetre,
                            pendant_tts: bool = False) -> Optional[bool]:
        """Celui qu'on entend a-t-il le droit d'interrompre ? `None` = on ne sait.

        **Sans effet de bord.** On ne passe surtout pas par `Suivi.fenetre()` :
        il tient des votes, une inertie et un locuteur courant, et le nourrir
        depuis le rappel temps réel ferait basculer le locuteur de la
        CONVERSATION au rythme de l'écho de l'assistant.

        Trois issues, jamais deux : oui, non, et « on ne sait pas ». Le doute
        laisse passer — sur un poste sans carnet ni modèle d'empreinte, refuser
        toute coupure rendrait le barge-in impossible, c'est-à-dire ferait
        régresser ce qui marchait.
        """
        emp = self.moteurs.get(mt.EMPREINTE)
        # ON COMPARE DÈS QU'ON A DE QUOI COMPARER — le carnet OU l'assistant.
        #
        # `not self.suivi.voix` renonçait avant même d'atteindre la ligne qui
        # compare à l'empreinte de l'assistant, quelques lignes plus bas. Sur un
        # micro sans voix enrôlée — le cas de tout micro qu'on vient de
        # brancher — la voix de la SYNTHÈSE ressortait donc « inconnue » : on ne
        # l'avait comparée à rien. Elle obtenait le doute, le doute laisse
        # passer, et l'assistant se coupait lui-même.
        if emp is None or (not self.suivi.voix
                           and self.suivi.assistant is None):
            return None
        try:
            v = emp.empreinte(fenetre)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎙 empreinte de coupure : %s", e)
            return None
        if v is None:
            return None
        scores = {n: bg.similarite(v, r) for n, r in self.suivi.voix.items()}
        # NOTRE PROPRE ÉCHO NE COUPE RIEN — et il concourt dans le MÊME
        # contraste, sans seuil particulier. Absent du lot, il ressemblait
        # forcément à quelqu'un du carnet, cette personne avait le droit
        # d'interrompre, et l'assistant se coupait lui-même au milieu de sa
        # phrase au nom d'un droit accordé à quelqu'un d'autre. L'annonce
        # d'ouverture ne dépassait pas « bonjour ».
        if self.suivi.assistant is not None:
            scores[di.ASSISTANT] = bg.similarite(v, self.suivi.assistant)
        if not scores:
            return None
        qui = max(scores, key=lambda n: scores[n])
        # ON GARDE LA MESURE POUR POUVOIR LA DIRE. Un refus qui ne montre pas
        # son chiffre n'apprend rien : « le barge-in ne marche pas » et « ma
        # voix sort a 0,31 quand il en faut 0,15 » ne se diagnostiquent pas du
        # tout de la meme facon.
        self._derniere_mesure = (qui, float(scores[qui]),
                                 float(self.suivi.seuil_inconnu))
        if qui == di.ASSISTANT:
            return False
        # LE SEUIL N'EST PAS LE MÊME SELON QUE LA SYNTHÈSE PARLE OU NON, et
        # c'est le fond de l'affaire.
        #
        # Pendant la lecture, le micro entend un MÉLANGE : la voix de
        # l'assistant à travers le haut-parleur et la pièce, plus, peut-être,
        # quelqu'un. Une empreinte prise là-dessus ressemble à tout et à rien —
        # elle tombe sous le seuil, on la déclare « inconnue », et c'est presque
        # toujours notre propre voix mal mesurée. Une inconnue qui apparaît
        # PENDANT que la synthèse parle est donc, très probablement, la
        # synthèse.
        #
        # On exige donc BIEN PLUS pour accorder le droit de couper pendant la
        # lecture que dans le silence. Le même coefficient dans les deux
        # situations, c'était traiter un signal propre et un signal mêlé comme
        # s'ils se valaient.
        # L'INCONNU CONCOURT ICI AUSSI, et c'est le duel qui compte le plus sur
        # un poste en open space : la plupart des voix entendues ne sont dans
        # aucun carnet — un collègue au téléphone, quelqu'un qui passe. Aucune
        # n'a le droit d'interrompre l'assistant.
        #
        # Son score n'est pas un seuil posé à la main : c'est ce qu'un étranger
        # obtient contre cette voix-là, déduit des ressemblances mutuelles du
        # carnet (`Suivi.score_inconnu`). La barre est donc celle que CE
        # carnet rend plausible, et non un chiffre qui ne sait rien de lui.
        if not self.suivi.bat_l_inconnu(qui, scores[qui]):
            if pendant_tts:
                self.journal.debug(
                    "🎙 %s (%.2f) ne devance pas assez l'inconnu (%.2f) "
                    "pendant la synthèse — on doute, la pause rendra une "
                    "fenêtre propre",
                    qui, scores[qui], self.suivi.score_inconnu(qui))
                return None
            return False

        exigence = (self.suivi.seuil_inconnu * self._durcissement_pendant_tts
                    if pendant_tts else self.suivi.seuil_inconnu)
        if scores[qui] < exigence:
            if pendant_tts:
                # UNE INCONNUE PENDANT LA LECTURE EST UN DOUTE, PAS UN REFUS.
                #
                # C'est le piège de ce raisonnement, et il faut l'écrire :
                # DEUX situations opposées donnent la même mesure. Notre propre
                # voix mal mesurée dans le mélange sort « inconnue » — mais
                # l'utilisateur qui parle PAR-DESSUS aussi, puisque la fenêtre
                # porte alors les deux voix. Refuser sur « inconnue » tuerait
                # le barge-in légitime, c'est-à-dire exactement ce qu'on veut
                # préserver.
                #
                # On rend donc le DOUTE. Le doute laisse la pause réflexe se
                # poser — elle est réversible — et la pause retire la voix de
                # l'assistant du mélange : la fenêtre suivante est propre, et
                # c'est ELLE qui tranche. Si personne ne parlait, le silence
                # rend « fausse alerte » et la phrase se rejoue.
                self.journal.debug(
                    "🎙 voix indistincte pendant la synthèse (%.2f < %.2f) — "
                    "on doute, la pause rendra une fenêtre propre",
                    scores[qui], exigence)
                return None
            # DANS LE SILENCE, la mesure est propre : rien de connu ne
            # ressemble, c'est un inconnu, et un inconnu ne coupe pas.
            # Au-dessus du seuil on raccroche à la plus proche et c'est son
            # rôle qui tranche (reconnaissance par CONTRASTE, § 4.2).
            return False

        # ÊTRE LE PLUS PROCHE NE SUFFIT PAS : IL FAUT L'ÊTRE D'ASSEZ LOIN.
        #
        # Le plancher au-dessus répond à « quelqu'un de connu ressemble-t-il à
        # cette voix ». Il ne répond PAS à « lequel », et c'est pourtant la
        # question qui décide ici — parce que les rôles diffèrent d'une
        # personne à l'autre.
        #
        #   A à 0,80 contre B à 0,30 — l'écart est franc, c'est A ;
        #   A à 0,60 contre B à 0,50 — c'est pile ou face, et si A peut
        #     interrompre quand B ne le peut pas, on vient d'accorder à B les
        #     droits de A sur un dixième de point.
        #
        # La marge exigée dépend de la PAIRE : entre deux voix déjà proches
        # l'une de l'autre, un même écart vaut moins. Sous cette marge on ne
        # tranche pas — le doute laisse la pause faire son travail, et c'est
        # elle qui rendra une fenêtre où l'écart sera net.
        classes = sorted(scores, key=lambda n: scores[n], reverse=True)
        second = classes[1] if len(classes) > 1 else None
        if second is not None:
            ecart = scores[qui] - scores[second]
            if self.suivi.doute_entre(ecart, qui, second):
                # LE DOUTE APPELLE D'AUTRES FAITS, il ne s'arrête pas là.
                #
                # L'acoustique n'a plus rien à dire ; d'autres choses, si. La
                # CONTINUITÉ d'abord : de deux candidats qu'on ne sait pas
                # séparer, celui qui menait déjà la conversation est le plus
                # probable, et il ne coûte rien de le savoir. C'est aussi ce
                # qui rattrape une voix qui change de timbre sur un mot — la
                # même personne, mesurée un instant comme une autre.
                if self.suivi.courant in (qui, second):
                    retenu = self.suivi.courant
                    self.journal.debug(
                        "🎙 %s (%.2f) et %s (%.2f) trop proches — c'est %s qui "
                        "menait, on lui laisse la parole",
                        qui, scores[qui], second, scores[second], retenu)
                    return rl.peut_interrompre(self.roles.role(retenu))
                # PERSONNE NE MENAIT : ON NE COUPE PAS.
                #
                # Et c'est `False`, pas `None`. Les deux doutes de cette
                # fonction n'ont rien à voir, et les confondre coûtait cher :
                #
                #   • `None` — « je n'ai pas pu juger » : ni modèle
                #     d'empreinte, ni carnet, ni empreinte tirable. Là, laisser
                #     passer est juste, sinon un poste sans carnet perdrait son
                #     barge-in, qui marchait ;
                #   • ICI — « j'ai jugé, et c'est ambigu ». On a mesuré, on
                #     sait que deux personnes se disputent la fenêtre, et l'on
                #     ne sait pas laquelle parle. Couper reviendrait à trancher
                #     à pile ou face une décision irréversible, en prêtant
                #     peut-être à l'un les droits que l'autre n'a pas.
                #
                # Rien n'est perdu : la fenêtre continue de s'allonger, et
                # celle d'après tranchera peut-être. Une coupure manquée se
                # rattrape en une seconde ; une coupure fausse jette un tour.
                self.journal.debug(
                    "🎙 %s (%.2f) et %s (%.2f) trop proches pour trancher — on "
                    "ne coupe pas, et l'on accumule",
                    qui, scores[qui], second, scores[second])
                return False
        return rl.peut_interrompre(self.roles.role(qui))

    @property
    def _durcissement_pendant_tts(self) -> float:
        """De combien on relève l'exigence quand la synthèse parle.

        1,0 = même seuil qu'au silence. Au-dessus, il faut ressembler
        davantage à quelqu'un de connu pour avoir le droit de le couper.
        """
        return max(1.0, bg._decimal(self.cfg, "echo_durcissement", 1.3))

    def _peut_juger_echo(self) -> bool:
        """A-t-on de quoi reconnaître notre propre voix ?"""
        return (self.moteurs.get(mt.EMPREINTE) is not None
                and self.echo.reference is not None)

    def _trames_fenetre_echo(self) -> int:
        """La fenêtre d'analyse, RACCOURCIE pour tenir avant la pause réflexe.

        Une empreinte demande une demi-seconde ; la pause réflexe se déclenche
        à sept cents millisecondes. Une fenêtre de neuf cents — le réglage par
        défaut, pensé pour la diarisation — arrive donc TOUJOURS après la
        décision qu'elle devait éclairer. On la rogne ici, sans descendre sous
        le minimum de l'empreinte : en deçà elle n'est pas fausse, elle est
        instable, ce qui est pire.
        """
        from core.voix.moteurs.empreinte import MINIMUM_S
        large = bg._decimal(self.cfg, "speaker_window_ms", 900) / 1000.0
        pause = bg._decimal(self.cfg, "bargein_pause_ms", 700) / 1000.0
        secondes = max(MINIMUM_S, min(large, pause * 0.7 if pause else large))
        # On ARRONDIT VERS LE HAUT : tronquer rendait 0,48 s là où l'empreinte
        # en exige 0,50, et une empreinte trop courte n'est pas fausse, elle
        # est instable — elle rendrait des similarités qu'on croirait mesurées.
        import math
        return max(1, math.ceil(secondes * mt.SR / mt.TRAME))

    def _rouvrir_le_tour(self) -> None:
        """Remet le barge-in à zéro — ET LÈVE LA PAUSE DE LECTURE AVEC LUI.

        LES DEUX NE PEUVENT PAS SE DÉSYNCHRONISER, et les avoir laissés
        indépendants a coûté toute la voix d'une séance.

        `BargeIn.ouvrir_tour()` remet `_en_pause` à `False`. Or la reprise de
        la lecture ne part que de deux endroits : la fausse alerte — qui exige
        `_en_pause` — et la coupure ferme. Une remise à zéro entre les deux
        efface donc le souvenir de la pause SANS lever la suspension : plus
        aucune fausse alerte n'est possible, aucune coupure n'arrive, et la
        lecture attend indéfiniment. L'assistant ne dit plus un mot de la
        session, et rien à l'écran ne le dit.

        Le chemin le plus court y menait en un seul barge-in : on coupe, la
        pause se pose, la phrase se ferme, elle est livrée — et `_livrer`
        rouvre le tour.
        """
        self.bargein.ouvrir_tour()
        if self.graduee:
            # **COCHÉE, LA LECTURE NE REPART PAS D'ICI.** C'est l'échelle qui
            # décide quand reprendre, et elle a un cas que ce filet-ci casse :
            # « attends » met la voix en pause ET LA Y LAISSE (§ 6.4 point 1).
            # Or `_livrer` passe par ici juste avant que la phrase arrive à la
            # fenêtre — la lecture repartirait donc pour être retue aussitôt
            # après, c'est-à-dire un mot prononcé par-dessus quelqu'un qui
            # vient de demander le silence.
            #
            # Le filet n'est pas perdu pour autant : `Pipeline`
            # `_attendre_la_reprise` borne la pause à `segment_max_ms`, et une
            # pause que personne ne lève coûte un blanc, pas la séance.
            return
        p = self._pipeline
        if p is not None and p.suspendu:
            self.journal.debug("🔊 le tour repart — la lecture aussi")
            p.reprendre()

    def _rejouer(self, motif: str = "") -> None:
        """Reprend la phrase interrompue DEPUIS SON DÉBUT.

        Reprendre au milieu d'un mot donnerait l'air d'avoir bafouillé, et
        celui qui a bougé sa chaise ne comprendrait pas ce qu'on lui répète.
        """
        p = self._pipeline
        if p is None:
            return
        try:
            demande = p.rejouer()
            # ON LÈVE LA PAUSE APRÈS avoir posé la demande, jamais avant : la
            # boucle de lecture sort de son attente et lit aussitôt le drapeau.
            # Dans l'autre ordre, elle repartirait sur le morceau SUIVANT et la
            # phrase interrompue serait perdue — ce que la reprise existe
            # précisément pour éviter.
            p.reprendre()
            if demande:
                # LE MOTIF VIENT DE L'APPELANT depuis l'échelle : « fausse
                # alerte » et « fin de la parole » mènent au même geste, et
                # l'un dit « personne n'avait parlé », l'autre « il a fini de
                # parler ». Les confondre au journal rendrait le réglage des
                # seuils illisible.
                self.journal.info("🔊 %s — on reprend la phrase depuis "
                                  "son début",
                                  motif or "fausse alerte")
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔊 reprise : %s", e)

    def _patience_reelle(self, cfg) -> float:
        """`rassemblement_ms`, RELEVÉ s'il est plus court que `silence_ms`.

        CONTRAINTE DÉRIVÉE, PAS RÉGLAGE NEUF — § 5.3 de
        `docs/scellement_en_vol.md`. Depuis que le silence est compté par
        l'écouteur en temps audio, il court DÉJÀ pendant que le segment se
        ferme : `silence_ms` de silence sont écoulés à l'instant même où la
        phrase arrive. Une patience plus courte que ce seuil tirerait donc à la
        fermeture même, avant que le retard du fil de capture ait été lu — et
        l'on retrouverait la coupure qu'on vient de fermer, par un autre
        chemin.

        En une phrase : **on ne décide pas d'un tour plus vite que la capture
        ne ferme une phrase.**

        Le battement en plus (200 ms, la période de `_boucle`) évite le cas
        limite exact où les deux valeurs sont égales.

        On le DIT une fois : un réglage qu'on relève dans le dos de celui qui
        l'a posé est un réglage qui ment à l'écran.
        """
        patience = _entier(cfg, "rassemblement_ms", 3000) / 1000.0
        # ZÉRO N'EST PAS UNE PATIENCE TROP COURTE, C'EST L'ABSENCE DE PATIENCE.
        #
        # Le relever serait ajouter un délai là où l'on a explicitement demandé
        # qu'il n'y en ait aucun : à zéro, `accueillir()` livre sans même
        # attendre un battement — c'est le comportement d'avant le rassembleur,
        # et il se règle. La contrainte ne porte que sur une patience POSITIVE
        # mais trop courte pour le seuil de capture. (Attrapé par
        # `etape15_qui_parle`, qui monte la chaîne sans rassemblement.)
        if patience <= 0.0:
            return patience
        plancher = _entier(cfg, "silence_ms", 1500) / 1000.0 + 0.2
        if patience >= plancher:
            return patience
        self.journal.warning(
            "🧩 « Silence à tenir avant d'envoyer » (%.1f s) est plus court "
            "que « Silence de fin de phrase » (%.1f s) : on le relève à "
            "%.1f s. En dessous, le tour partirait à l'instant où la capture "
            "ferme la phrase — c'est-à-dire au milieu de ce que tu dis.",
            patience, plancher - 0.2, plancher)
        return plancher

    def _segment_ferme(self) -> None:
        """L'écouteur vient de DÉCIDER de fermer. **Avant toute transcription.**

        Appelé depuis le fil audio, en tête de `Ecouteur._fermer()`. À partir
        d'ici et jusqu'à la fin de `_traiter()`, la chaîne est OCCUPÉE, même si
        `parle` dit le contraire.
        """
        with self._verrou_vol:
            self._en_vol += 1

    @property
    def en_vol(self) -> int:
        """Combien de segments fermés n'ont pas encore été livrés."""
        with self._verrou_vol:
            return self._en_vol

    def _atterri(self) -> None:
        """Un segment de moins en vol. Jamais en dessous de zéro."""
        with self._verrou_vol:
            self._en_vol = max(0, self._en_vol - 1)

    # -- ce qu'on OBSERVE des pauses, et rien de plus -----------------------
    def _pause_reperee(self, audio, depuis: int, jusqu_a: int) -> None:
        """Une pause d'au moins `speculation_ms` au milieu d'une phrase.

        **PERSONNE N'ENVOIE RIEN.** C'est l'étape 2 du § 7 de
        `docs/briefing_envoi_speculatif.md` : on compte, pour savoir sur de
        vraies séances combien de fois un envoi anticipé aurait tiré — et, par
        la ligne de l'étape suivante, combien de fois la parole a repris
        derrière, c'est-à-dire combien de réponses auraient été jetées.

        Appelé depuis le fil audio, dans la trame. Il ne doit donc rien faire
        de long : une ligne de journal et un compteur.
        """
        rea.chrono().compter("envois_anticipes")
        if not self.anticipe:
            self.journal.info(
                "🔭 pause repérée — %d trame(s) de parole depuis la "
                "précédente [%d, %d) ; rien n'est envoyé, on compte",
                jusqu_a - depuis, depuis, jusqu_a)
            return
        # LE MORCEAU PART EN FILE, IL NE SE TRANSCRIT PAS ICI. On est dans la
        # trame : Whisper y prendrait deux à trois dixièmes de seconde, et ce
        # sont précisément les dixièmes pendant lesquels l'utilisateur
        # recommence à parler. Le fil de travail s'en charge, dans l'ordre.
        self.journal.info(
            "🔭 pause repérée — %d trame(s) de parole [%d, %d) partent au "
            "modèle", jusqu_a - depuis, depuis, jusqu_a)
        # LE DROIT DE S'ENGAGER S'OUVRE ICI, et c'est le seul endroit avec la
        # reprise de parole. Un morceau part : il y aura donc une réponse à
        # engager, et le seuil de silence a de nouveau un sens.
        self._engagement_dit = False
        try:
            self._segments.put(Morceau(audio=audio, depuis=depuis,
                                       jusqu_a=jusqu_a))
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔭 le morceau n'a pas pu être mis en "
                                 "file (%s) — la phrase entière partira "
                                 "comme avant", e)

    # -- l'envoi anticipé : ce que le fil de travail en fait --------------
    @property
    def anticipe(self) -> bool:
        """La case « Envoyer dès la première pause » est-elle cochée ?

        Relue À CHAQUE PAUSE, comme toutes les cases vives : on la coche et on
        la décoche en pleine séance pour comparer les deux comportements sur la
        même conversation. Ne lève jamais — une configuration illisible rend le
        comportement d'aujourd'hui, pas une panne de capture.
        """
        try:
            return bool(self.cfg.lire("core.envoi_speculatif", False))
        except Exception:                                     # noqa: BLE001
            return False

    @property
    def seuil_engagement_s(self) -> float:
        """`engagement_ms`, en secondes. Zéro ou moins = jamais d'engagement
        automatique, et c'est une réponse : la voix attendra la confirmation du
        rassembleur, comme avant la case."""
        try:
            return max(0.0, _entier(self.cfg, "engagement_ms", 2000) / 1000.0)
        except Exception:                                     # noqa: BLE001
            return 0.0

    @property
    def engagement_atteint(self) -> bool:
        """Le seuil est-il DÉJÀ franchi, à l'instant où on demande ?

        **L'engagement est un ÉVÉNEMENT ; la retenue est un ÉTAT.** Transcrire
        un morceau prend des dixièmes, parfois des secondes : quand le seuil
        tombe avant que le tour soit retenu, `engager()` ne trouve rien à
        engager, et la retenue posée juste après n'est plus jamais levée. La
        fenêtre doit donc pouvoir LIRE l'état au moment où elle ouvre un tour,
        plutôt que d'attendre un événement déjà passé.

        Ne lève jamais, et **le doute dit « retiens »** : retenir à tort se
        rattrape au battement suivant, engager à tort fait parler par-dessus
        quelqu'un qui n'a pas fini.
        """
        try:
            seuil = self.seuil_engagement_s
            if seuil <= 0.0:
                return False
            return float(self.ecouteur.silence_s) >= seuil
        except Exception:                                     # noqa: BLE001
            return False

    def _voir_l_engagement(self, silence_s: float) -> None:
        """Le silence a-t-il tenu `engagement_ms` ? — § 9.3. **Fil de travail.**

        UNE SEULE FOIS PAR PAUSE, et le drapeau ne retombe qu'à la reprise de
        la parole (`_parole_reprise`). Sans cette règle, le battement
        engagerait vingt fois par seconde pendant tout le silence qui suit une
        phrase — et chaque appel traverserait la fenêtre puis l'orchestrateur
        pour n'y rien changer.

        Ne lève jamais : l'engagement est un confort de réactivité, pas une
        condition de la conversation. S'il manque, la voix parlera à la
        confirmation du rassembleur, c'est-à-dire comme aujourd'hui.
        """
        if self._engagement_dit or not self.anticipe:
            return
        seuil = self.seuil_engagement_s
        if seuil <= 0.0 or silence_s < seuil:
            return
        self._engagement_dit = True
        self.journal.info("🔭 engagement — %.1f s de silence : la réponse "
                          "part vraiment, les outils aussi", silence_s)
        try:
            self._sur_engagement()
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔭 engagement : %s", e)

    def _moudre_le_morceau(self, morceau: "Morceau") -> None:
        """Transcrire CE MORCEAU SEUL et le remettre. **Fil de travail.**

        **Seul, sans recouvrement, et sans comparer aucun texte.** C'est ce que
        garantissent les bornes de l'annonce : la coupure tombe dans un silence
        d'au moins `speculation_ms`, donc aucun mot n'est à cheval entre deux
        morceaux, et la suite ne répète jamais le début (§ 4.1).

        Ce décodage est **en plus**, pas à la place : celui du segment entier
        reste nécessaire pour l'affichage et le journal de conversation
        (§ 8.4 point 2). Une phrase en trois morceaux coûte donc trois
        décodages de morceau plus celui du segment. C'est le prix du mode, et
        il se lit dans `passages` du moteur.
        """
        texte = (self._transcrire(morceau.audio) or "").strip()
        if not texte:
            # Du bruit, ou notre propre voix. Rien ne part, et rien ne
            # manque : le segment entier passera par le chemin ordinaire.
            self.journal.info("🔭 morceau sans texte — rien ne part")
            return
        self.journal.info("🔭 morceau transcrit (%d signe(s)) — il part au "
                          "modèle", len(texte))
        try:
            self._sur_morceau(texte)
        except Exception as e:                                # noqa: BLE001
            # Le morceau est perdu, pas la phrase : le segment entier suivra
            # son chemin et la demande ne disparaît pas.
            self.journal.warning("🔭 le morceau n'a pas pu être remis : %s", e)

    def _parole_reprise(self) -> None:
        """La parole a repris après une pause repérée. Comptée, et c'est tout.

        C'est LE chiffre qui décidera de l'étape suivante : chaque reprise est
        une réponse qu'il aurait fallu interrompre, donc des jetons payés pour
        rien. S'il est rare, l'envoi anticipé est presque gratuit ; s'il est
        fréquent, il se paie — et le réglage se discute avec un chiffre plutôt
        qu'avec une impression.
        """
        rea.chrono().compter("reprises")
        # LE DROIT DE S'ENGAGER SE ROUVRE ICI AUSSI. Sans cela, une phrase
        # dite en cinq morceaux n'engagerait qu'une seule fois : la deuxième
        # réponse retenue le resterait pour toujours, et la voix ne reviendrait
        # qu'au tour suivant.
        self._engagement_dit = False
        self.journal.info("🔭 la parole a repris après la pause repérée")
        if not self.anticipe:
            return
        # ET ON LE DIT AU CORPS, TOUT DE SUITE. « La génération est interrompue
        # tout de suite » (§ 9.3) : attendre la pause suivante ferait payer
        # tous les jetons écrits entre les deux, et ce sont les jetons de
        # SORTIE, les plus chers.
        try:
            self._sur_reprise_parole()
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔭 reprise de parole : %s", e)

    # -- l'instantané : dans quelle situation ce son a-t-il été capté ? ------
    def _horodater(self) -> object:
        """`(la synthèse parle, depuis combien de temps elle s'est tue)`.

        Appelé dans le RAPPEL DE CAPTURE par `Micro` : deux lectures
        d'attribut, aucun calcul, aucun verrou. `None` sans lecteur.
        """
        lecteur = self.lecteur
        if lecteur is None:
            return None
        return bool(lecteur.parle), float(lecteur.depuis_la_fin_s)

    def _marquer_la_trame(self, _trame=None) -> None:
        """Range la marque de la trame qu'on est en train de moudre. **Sur le
        fil du DÉCOUPAGE** — `Micro` l'appelle juste avant de tendre la trame à
        l'écouteur, et c'est ce qui tient les marques alignées sur le son que
        l'écouteur empile. La surveillance, elle, peut tourner sur un autre
        fil, en avance : elle ne marque pas.

        Celle de la CAPTURE quand le micro la porte ; à défaut — un banc, un
        faux micro — l'état de maintenant, qui est ce qu'on lisait avant. `None`
        se range aussi : une marque absente occupe sa place, sinon les marques
        glisseraient d'une trame par rapport au son.
        """
        marque = getattr(self.micro, "marque", None)
        if marque is None:
            try:
                marque = self._horodater()
            except Exception:                                 # noqa: BLE001
                marque = None
        self._marques.append(marque)

    def _instantane_de(self, audio) -> Optional[Instantane]:
        """L'instantané d'un son qui S'ACHÈVE À L'INSTANT. **Fil qui moud.**

        Ne vaut que là : entre la dernière trame du son et cet appel, aucune
        autre n'a été moulue, donc la queue des marques est exactement son
        histoire. Le fil de travail, lui, lit `segment.instantane` — la queue
        a bougé depuis longtemps quand il arrive.

        `None` quand rien n'a été relevé : l'appelant juge alors comme avant.
        """
        try:
            n = -(-len(audio) // mt.TRAME)
        except TypeError:
            return None
        if n <= 0 or not self._marques:
            return None
        queue_ = [m for m in list(self._marques)[-n:] if m is not None]
        if not queue_:
            return None
        reglage = str(self.cfg.lire("core.sortie_audio", "auto")
                      or "auto").lower()
        return Instantane(
            trames=len(queue_),
            trames_synthese=sum(1 for parle, _ in queue_ if parle),
            depuis_debut_s=float(queue_[0][1]),
            on_s_entend=self._on_s_entend,
            sortie_reglee=reglage.startswith(("haut", "casque")))

    @contextlib.contextmanager
    def _sous(self, instantane: Optional[Instantane]):
        """Le temps d'une attribution, l'instantané du son qu'on attribue."""
        avant = getattr(self._local, "instantane", None)
        self._local.instantane = instantane
        try:
            yield
        finally:
            self._local.instantane = avant

    def _instantane_courant(self) -> Optional[Instantane]:
        return getattr(self._local, "instantane", None)

    def _sans_assistant(self) -> dict:
        """De quoi dire au suivi que l'assistant ne concourt pas — ou rien.

        Un dictionnaire VIDE quand l'écho est possible ou qu'on ne sait pas :
        l'appel reste alors exactement celui d'avant.
        """
        inst = self._instantane_courant()
        if inst is None or inst.echo_possible(self.echo.garde_s):
            return {}
        return {"sans_assistant": True}

    def _noter_sort(self, segment, sort: str, discret: bool = False) -> None:
        """UNE LIGNE PAR SEGMENT FERMÉ : sa situation, et ce qu'il est devenu.

        « Le micro n'est pris en compte qu'à moitié » ne se démontrait pas : un
        segment pouvait sortir par six portes — bruit, rien de transcrit, écho
        au texte, écho à la voix, voix sans la parole, rien à livrer — et
        chacune écrivait sa ligne à elle, sans dire dans quel état était la
        synthèse quand la personne parlait. Ici les deux sont côte à côte, et
        un segment qui ne laisse pas cette ligne n'a pas été traité.

        Ne lève jamais : un journal qui tombe n'emporte pas une parole.
        """
        try:
            inst = getattr(segment, "instantane", None)
            etat = (inst.dit(self.echo.garde_s) if inst is not None
                    else "état de la synthèse non relevé")
            (self.journal.debug if discret else self.journal.info)(
                "📒 segment de %d ms · %s → %s",
                int(getattr(segment, "ms_parole", 0) or 0), etat, sort)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("📒 sort du segment : %s", e)

    def _deposer(self, segment: mi.Segment) -> None:
        """Appelé depuis le fil AUDIO. On dépose et l'on rend la main."""
        # L'INSTANTANÉ PART AVEC LE SEGMENT. C'est le dernier moment où la
        # queue des marques est encore la sienne ; le fil de travail le lira
        # tel quel, des secondes plus tard.
        try:
            if segment is not None and \
                    getattr(segment, "instantane", None) is None:
                segment.instantane = self._instantane_de(segment.audio)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("📒 instantané du segment : %s", e)
        self._segments.put(segment)

    # -- le fil de travail : identifier, puis livrer ------------------------
    def _boucle(self) -> None:
        while not self._arret.is_set():
            try:
                segment = self._segments.get(timeout=0.2)
            except queue.Empty:
                # LE BATTEMENT. C'est ici que le message retenu finit par
                # partir : le rassembleur n'a pas de fil à lui, et c'est voulu
                # — livrer depuis son côté ferait entrer une phrase dans la
                # conversation pendant qu'une autre s'y trouve déjà.
                self._battre()
                continue
            if segment is None:
                return
            if isinstance(segment, Morceau):
                # PAS DE `_atterri()` NI DE `finally` ICI : un morceau n'a
                # jamais été compté « en vol ». Il n'occupe pas la chaîne au
                # sens du rassembleur — le segment dont il est tiré vit
                # toujours, et c'est lui qui porte l'occupation.
                try:
                    self._moudre_le_morceau(segment)
                except Exception as e:                        # noqa: BLE001
                    self.journal.warning("🔭 morceau ignoré : %s", e)
                self._battre()
                continue
            try:
                self._traiter(segment)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🎧 segment ignoré : %s", e)
            finally:
                # DANS UN `finally`, ET QUEL QUE SOIT LE VERDICT — § 5.2.
                # Bruit, segment trop court, écho, rôle sans droit de parole,
                # exception : tout segment fermé par l'écouteur passe ici. Un
                # décrément qu'on saute sur un cas rare laisse la chaîne
                # « occupée » pour toujours, c'est-à-dire un message retenu
                # sans fin — la panne inverse, et tout aussi silencieuse.
                #
                # APRÈS `_traiter()`, jamais avant `accueillir()` : sinon la
                # fenêtre se rouvre entre les deux.
                self._atterri()
            self._battre()

    def _battre(self) -> None:
        """Un tour d'horloge du rassembleur. Ne lève jamais : le fil doit vivre.

        Deux faits, et pas une horloge à nous — § 5.4 :

          **occupé** := quelqu'un parle, OU un segment fermé n'a pas encore été
          livré. Le second membre est celui qui manquait : pendant que Whisper
          transcrit, `parle` est faux et la personne parle encore.

          **le silence réel**, compté par l'écouteur en temps audio depuis la
          dernière trame de parole. Jamais l'horloge murale : le fil qui moud
          est bloqué pendant la transcription, et le retard qu'il accumule
          serait compté comme du silence — le défaut d'aujourd'hui sous une
          autre forme.

        LE MICRO COUPÉ EST UN CAS À PART — § 5.5. Plus aucune trame n'arrive,
        donc `silence_s` GÈLE : une phrase retenue attendrait la réouverture du
        micro, c'est-à-dire indéfiniment. Or un micro coupé ne peut plus
        produire de parole : le silence est CERTAIN, et on l'annonce infini. Ce
        qui attend part ; ce qui est en vol arrive d'abord, puis part au
        battement suivant.
        """
        try:
            en_vol = self.en_vol
            if self._micro_coupe():
                occupe, silence = en_vol > 0, float("inf")
            else:
                occupe = self.ecouteur.parle or en_vol > 0
                silence = self.ecouteur.silence_s
            # LE SILENCE QU'ON VIENT DE LIRE, retenu pour la MESURE seulement.
            # Le scellement se décide dans `battre()` et nulle part ailleurs ;
            # ici on garde de quoi dater la fin de parole si `_livrer` tire
            # dans la foulée — c'est la seule valeur qui dise « il a cessé de
            # parler il y a tant », et `_livrer` ne la reçoit pas.
            self._dernier_silence = silence
            # L'ENGAGEMENT SE LIT ICI, et nulle part ailleurs. C'est le seul
            # endroit qui voie le silence en temps audio HORS du fil de
            # capture : le mettre dans la trame ferait partir une interruption
            # de tour depuis un rappel de carte son.
            self._voir_l_engagement(silence)
            self.rassembleur.battre(occupe, silence)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🧩 rassemblement : %s", e)

    def _micro_coupe(self) -> bool:
        """Le micro est-il coupé ? Ne lève jamais ; le doute dit « non ».

        « Non » est le côté prudent : un micro qu'on croirait coupé à tort
        ferait annoncer un silence infini, donc sceller un tour pendant que
        quelqu'un parle. L'inverse ne fait que retenir un peu plus longtemps.
        """
        try:
            return self.micro is not None and bool(self.micro.coupe)
        except Exception:                                     # noqa: BLE001
            return False

    def _traiter(self, segment: mi.Segment) -> None:
        self._sur_segment(segment)
        # TU : la voix n'avait pas la parole et l'on n'a pas transcrit. Le
        # segment n'a donc pas de texte, et il faut pourtant aller jusqu'au
        # refus — sinon quelqu'un parle, rien ne se passe, et rien ne dit
        # pourquoi.
        tu = bool(getattr(segment, "tu", False))
        inst = getattr(segment, "instantane", None)
        if not segment.retenu or not (segment.texte or tu):
            if segment.retenu:
                self._noter_sort(segment, "rien de transcrit — rien ne part")
            else:
                self._noter_sort(segment, "bruit", discret=True)
            return
        # LA SEGMENTATION S'OCCUPE DES ZONES MÊLÉES, et elle le fait mieux
        # qu'un rejet en bloc. Je jetais d'abord tout segment où une
        # superposition apparaissait : une phrase de dix secondes partait à la
        # poubelle parce qu'un « oui » l'avait chevauchée sur trois dixièmes.
        # Les zones NETTES sont parfaitement attribuables ; seules les zones
        # mêlées ne le sont pas, et `_qui_par_zones` ne nomme que sur les
        # premières.
        #
        # ON NE L'ATTRIBUE PAS DEUX FOIS. Quand la voix a été relevée avant le
        # texte, le segment porte le verdict : le recalculer ferait voter le
        # suivi deux fois pour une seule prise de parole.
        qui = getattr(segment, "qui", None)
        if isinstance(qui, Qui):
            nom, provisoire, echo = qui.nom, qui.provisoire, qui.echo
        else:
            with self._verrou_suivi:
                with self._sous(inst):
                    nom, provisoire, echo = self._qui(segment.audio)
        # LE FILET PAR LE TEXTE, et il est indépendant de toute empreinte.
        #
        # On SAIT ce qu'on vient de dire. Quand la transcription rend, mot pour
        # mot, la phrase que la synthèse était en train de lire, aucune mesure
        # acoustique n'a besoin d'entrer en jeu : c'est notre écho. Mesuré en
        # séance, l'application a transcrit sa propre réponse — « Bonsoir,
        # Gautier. Ravid être votre copilote ce soir. » — l'a attribuée à
        # l'utilisateur et l'a RENVOYÉE AU MODÈLE, qui a répondu à sa propre
        # phrase. Deux tours de conversation perdus, et une confusion que le
        # modèle a lui-même remarquée.
        #
        # Ce filet ne remplace pas l'empreinte : il rattrape ce qu'elle laisse
        # passer quand elle est prise sur un signal mêlé, c'est-à-dire
        # précisément quand elle est le moins fiable.
        if (segment.texte and not echo
                and self._est_notre_texte(segment.texte, inst)):
            self.journal.info("🔇 « %s » est ce que je viens de dire — c'est "
                              "mon écho, rien ne remonte", segment.texte[:60])
            self._noter_sort(segment, "écarté — écho reconnu au TEXTE")
            return
        # NOTRE PROPRE VOIX NE FAIT PAS UN TOUR DE PAROLE. Le contraste l'a
        # désignée : elle ressemble plus à elle-même qu'à quiconque du carnet,
        # ce qui est la seule chose à vérifier. Tant qu'elle n'était pas dans
        # le lot, elle prenait le nom de la personne qui lui ressemblait le
        # plus, avec ses droits — et la réponse de l'assistant repartait au
        # modèle comme une question.
        if echo:
            # AU JOURNAL, PAS DANS LA CONVERSATION. C'est un non-événement : à
            # chaque phrase que l'assistant prononce, son écho revient et l'on
            # écrit une ligne. Le fil se remplit de « ce n'était pas quelqu'un »
            # entre deux tours de parole, et l'on finit par ne plus lire les
            # lignes qui, elles, disent quelque chose. Ce qui vaut d'être vu,
            # c'est un rejet qu'on ne s'explique pas — pas celui qu'on attend.
            self.journal.info("🔇 c'était ma propre voix — rien ne remonte")
            self._noter_sort(segment, "écarté — écho reconnu à la VOIX")
            return
        role = self._role(nom)

        # LA GARDE QUI COMPTE LE PLUS. Sans elle, n'importe qui passant près du
        # poste commande l'agent (§ 4.5, règle 1).
        if not rl.peut_parler(role):
            # ON DIT DE COMBIEN ON A MANQUÉ. « Un inconnu n'a pas la parole »
            # ne permet pas de savoir s'il faut enrôler, baisser le seuil, ou
            # chercher un défaut : le chiffre, lui, tranche.
            # LE CHIFFRE PART À L'ÉCRAN, pas seulement au journal — et pour un
            # locuteur PROVISOIRE autant que pour un anonyme. Le diagnostic
            # était conditionné à `nom is None`, or `_personne()` rend
            # « Inconnu 1 » : le seul cas où l'on voulait le chiffre était
            # justement celui où il ne s'affichait pas. On lisait « une voix
            # inconnue n'a pas la parole » sans jamais savoir si le seuil était
            # manqué de deux centièmes ou de moitié.
            with self._sous(inst):
                pourquoi, notre_echo = (
                    self._pourquoi_inconnu(segment.audio)
                    if nom is None or provisoire else ("", False))
            # CE QUI N'A PAS ÉTÉ TRANSCRIT NE S'ÉCRIT PAS. La voix relevée
            # avant le texte, il n'y a plus de paroles à journaliser — et
            # c'est le but : celles d'un passant n'ont rien à faire ici.
            self.journal.info(
                "🗣 %s : %s n'a pas la parole — rien ne part.%s",
                f"« {segment.texte[:40]} »" if segment.texte
                else f"{segment.ms_parole} ms, non transcrits",
                nom or "un inconnu", pourquoi)
            # NOTRE PROPRE ÉCHO NE S'AFFICHE PAS — IL SE JOURNALISE.
            #
            # Un écho refusé est le fonctionnement normal, pas un incident : à
            # chaque phrase que l'assistant prononce, sa voix revient au micro.
            # L'écrire dans le fil de conversation le remplit de « une voix
            # inconnue n'a pas la parole » entre deux tours — relevé en séance,
            # une douzaine de fois pour une seule conversation — et l'on finit
            # par ne plus lire les lignes qui, elles, disent quelque chose.
            #
            # Le diagnostic complet reste au journal : rien n'est perdu, c'est
            # sa PLACE qui change.
            if not notre_echo:
                self._sur_rejet(f"🔇 {nom or 'une voix inconnue'} n'a pas la "
                                f"parole — rien n'est parti au modèle."
                                + (f"\n  {pourquoi.strip()}"
                                   if pourquoi else ""))
            self._noter_sort(segment, f"refusé — {nom or 'un inconnu'} n'a "
                                      f"pas la parole")
            return

        if not segment.texte:
            # La voix A la parole, et l'on n'a pourtant rien transcrit : ses
            # droits ont changé entre l'identification et ici. Il n'y a rien
            # à livrer, et on le dit plutôt que d'envoyer une phrase vide.
            self.journal.info("🗣 %s a la parole, mais ce segment n'avait "
                              "pas été transcrit — rien à livrer",
                              nom or "cette voix")
            self._noter_sort(segment, "rien à livrer — la voix a la parole, "
                                      "le segment n'avait pas été transcrit")
            return
        # ON NE LIVRE PAS ENCORE. La phrase est attribuée et elle a la parole,
        # mais rien ne dit qu'elle est FINIE : le rassembleur laisse au
        # locuteur le temps de reprendre son souffle avant qu'elle ne parte.
        # UN SEUL CALCUL POUR LES DEUX CHAMPS. Appeler `_phrase_inachevee`
        # puis `_critere_inacheve` consulterait le détecteur de fin de tour
        # DEUX FOIS par phrase — un passage de modèle de langue payé pour
        # écrire un mot dans un journal.
        critere = self._critere_inacheve(segment.texte,
                                         getattr(segment, "chute", None))
        self.rassembleur.accueillir(
            Phrase(texte=segment.texte, locuteur=nom, role=role,
                   provisoire=provisoire,
                   inachevee=bool(critere), motif_inacheve=critere,
                   ms_parole=segment.ms_parole,
                   audio=segment.audio))
        self._noter_sort(segment, f"remis au rassembleur — "
                                  f"{nom or 'voix non nommée'}")

    def _phrase_inachevee(self, texte: str,
                          chute: Optional[float] = None) -> bool:
        """Q1 : cette phrase s'arrête-t-elle au milieu ? **Le OUI ou NON.**

        Conservé parce que c'est la question qu'on pose, et parce qu'il a des
        appelants qui n'ont que faire du détail. Le détail est dans
        `_critere_inacheve`, qui fait tout le travail.
        """
        return bool(self._critere_inacheve(texte, chute))

    def _critere_inacheve(self, texte: str,
                          chute: Optional[float] = None) -> str:
        """LEQUEL des trois indices répond « oui » — `""` si aucun.

        Même question que `_phrase_inachevee`, même ordre, mêmes seuils : on
        ne change pas une décision, on la fait PARLER. Le mot rendu est du
        vocabulaire fermé de `core.reactivite.CRITERES`, et il va jusqu'à la
        ligne du journal par la phrase puis par le rassembleur.

        § 9.4 point 1. Sans lui, la ligne dit « huit secondes et demie » et
        laisse deviner entre deux mécanismes qui appellent des réglages
        opposés — le rassembleur ou la capture.

        TROIS INDICES, DANS CET ORDRE, ET ILS NE SE REMPLACENT PAS.

        • LA FORME — Whisper marque d'une ellipse ce qu'il n'a pas vu finir.
          Gratuit, sûr, et disponible aujourd'hui ;
        • LE DOUTE — la probabilité des derniers jetons chute quand la phrase
          s'arrête au milieu d'un groupe de mots. Gratuit lui aussi : il sort
          du décodage. C'est l'indice des tokens faibles (`Whisper._chute`) ;
        • LE SENS — « fin sur un connecteur, une préposition en suspens » ne se
          lit dans aucune ponctuation. C'est le travail du détecteur de fin de
          tour, le dernier filet : il rattrape ce que les deux autres laissent
          passer.

        **Le détecteur est consulté ici alors qu'il l'est déjà à la capture, et
        ce n'est pas un doublon.** Là-bas il décide s'il faut PROLONGER le
        segment — garder le micro ouvert. Ici il décide si la phrase, une fois
        transcrite, peut SCELLER le tour. Deux décisions, deux moments : la
        première porte sur de l'audio qu'on n'a pas encore, la seconde sur du
        texte qu'on a. Et lorsqu'il est neutralisé — variant anglais sur une
        autre langue — il rend « fini », donc il n'ajoute rien et ne retient
        rien : la forme reste seule à répondre, ce qui était le cas d'avant.
        """
        if ra.texte_inacheve(texte):
            return rea.CRITERE_FORME
        if chute is None:
            chute = getattr(texte, "chute", None)
        seuil = self.ecouteur.seuil_chute
        if seuil > 0.0 and chute is not None and chute >= seuil:
            self.journal.info("🧩 la fin de la phrase perd %.2f de "
                              "probabilité (%.2f toléré) — on espère la suite",
                              chute, seuil)
            return rea.CRITERE_CHUTE
        m = self.moteurs.get(mt.FIN_DE_TOUR)
        if m is None or getattr(m, "muet", False) or not (texte or "").strip():
            return ""
        try:
            if float(self._fin_de_tour(texte)) < self.ecouteur.seuil_fin_de_tour:
                return rea.CRITERE_DETECTEUR
            return ""
        except Exception as e:                                # noqa: BLE001
            # UN DÉTECTEUR QUI TOMBE NE RETIENT PAS LA PAROLE. Rendre « peut-
            # être inachevée » sur une panne ferait attendre le délai long à
            # chaque phrase, et l'on chercherait la lenteur ailleurs.
            self.journal.debug("🎧 fin de tour (scellement) : %s", e)
            return ""

    def _livrer(self, phrase: Phrase) -> None:
        """Le message est complet : il entre dans la conversation.

        L'ouverture du tour est ICI et non à l'attribution : elle prépare la
        réponse de l'assistant. L'ouvrir dès le premier morceau remettrait à
        zéro la surveillance du barge-in pendant que l'utilisateur parle
        encore, c'est-à-dire précisément quand elle sert.
        """
        # LA MESURE D'ABORD, parce que c'est ICI que la fin de parole est
        # connue et nulle part plus tard — § 6 du briefing de l'envoi
        # spéculatif. `_sur_phrase` part vers la fenêtre, puis vers un fil, et
        # le silence mesuré par l'écoute n'y voyage pas. Elle ne décide rien et
        # ne lève jamais.
        # POURQUOI CE SCELLEMENT A PRIS CE TEMPS-LÀ, avant de le dater : le
        # rassembleur vient de choisir, et son choix s'efface au prochain
        # battement. Ne lève jamais — c'est l'instrument, pas le tour.
        rea.chrono().scellement(
            getattr(self.rassembleur, "derniere_patience", ""),
            getattr(self.rassembleur, "dernier_critere", ""))
        # ---- ET LA FIN DE PAROLE, MAIS SEULEMENT SI LA PHRASE PART D'ICI ---
        #
        # MESURÉ, séance du 2026-12-15 (§ 10.6 du briefing) : en mode anticipé
        # la ligne `reactivite` mêlait DEUX tours. Sur le deuxième tour de la
        # séance elle annonçait `t_fin_parole: 0`, `t_confirmation: 7584` et
        # `t_envoi: 23303` — or un envoi anticipé part à une seconde de
        # silence, jamais à vingt-trois. Les trois instants ne décrivaient pas
        # la même phrase.
        #
        # LE MÉCANISME. En mode anticipé, la fenêtre n'envoie PLUS la phrase
        # entière (`_phrase_entendue`, point 6 de la directive) : le modèle l'a
        # déjà reçue morceau par morceau. Mais le rassembleur, lui, scelle
        # toujours — c'est son rôle, et le journal de conversation en dépend.
        # Ce scellement arrive donc alors qu'un tour VOLE DÉJÀ : le chronomètre
        # écrit ses dates sur `_prochain`, et `_prochain` est, par
        # construction, la ligne du tour SUIVANT. La fin de parole d'une phrase
        # se retrouvait collée à l'envoi de la suivante.
        #
        # POURQUOI NE RIEN DATER PLUTÔT QUE DE DATER AILLEURS. Porter ces deux
        # instants sur le tour qui vole aurait été la solution symétrique, et
        # elle est fausse : la phrase a fini APRÈS que le tour est parti, donc
        # `t_fin_parole` tomberait après `t_envoi`. L'origine de la ligne se
        # cherche dans l'ordre du § 6 (`Chronometre._rendre`) : elle serait
        # devenue la fin de parole, et `t_envoi` se lirait en négatif. Une
        # ligne dont tous les intervalles changent de signe est pire
        # qu'illisible, elle est crédible.
        #
        # CE QU'ON PERD, ET CE QUI RESTE. On perd la part de la capture —
        # `t_confirmation`, c'est-à-dire ce que l'envoi anticipé est
        # précisément en train de rendre caduc, puisqu'il n'attend plus la
        # confirmation pour partir. Il reste ce qui a du sens dans ce mode :
        # `t_envoi` devient l'origine (le champ `depuis` le dit, et c'est à ça
        # qu'il sert), puis le modèle, la synthèse et le premier son. C'est
        # l'option (a) des trois proposées au § 10.6, et celle qui a été
        # retenue.
        #
        # LE COIN CONNU. `anticipe` ne lit que la case ; la fenêtre, elle,
        # exige EN PLUS que le cerveau déclare `envoi_anticipe`. Case cochée
        # sous un cerveau qui ne sait pas interrompre — `local` aujourd'hui —
        # la phrase entière repart donc, et l'on perd ici deux dates qui
        # étaient justes. C'est assumé : cette configuration-là est déjà
        # dégradée (ses morceaux sont transcrits puis jetés) et la case y est
        # grisée au panneau. Entre perdre deux dates dans un coin et en écrire
        # deux fausses dans le cas courant, on choisit sans hésiter.
        if self.anticipe:
            self.journal.debug(
                "⏱ mode anticipé — la fin de parole ne se date pas : la "
                "phrase est déjà partie en morceaux (§ 10.6)")
        else:
            rea.chrono().parole_finie(self._dernier_silence)
        with self._verrou_suivi:
            self.suivi.ouvrir_tour()
        self._rouvrir_le_tour()
        self._sur_phrase(phrase)

    def _melange(self, audio) -> Optional[bool]:
        """Deux voix portent-elles ce morceau ? **`None` = on ne sait pas.**

        Les trois réponses sont utilisées, et c'est pour cela qu'il en faut
        trois. `True` prouve qu'on nous coupe pendant que nous lisons ; `False`
        prouve l'inverse — une seule voix, et si nous lisons, c'est la nôtre.
        Un `False` fabriqué à partir d'un doute donnerait donc cette seconde
        certitude sans l'avoir mesurée, et ferait taire un vrai barge-in.
        """
        moteur = self.moteurs.get(mt.CHEVAUCHEMENT)
        if moteur is None:
            return None
        try:
            part = moteur.part_melangee(audio)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👥 superposition : %s", e)
            return None
        if part is None:
            return None
        if part >= self._seuil_melange:
            self.journal.info("👥 deux voix en même temps (%.0f %% des "
                              "trames) — quelqu'un parle par-dessus", part * 100)
            return True
        return False

    def _est_melange(self, audio) -> bool:
        """La même question, quand le doute doit valoir « non ».

        Sert au fil de TRAVAIL, où l'on décide d'attribuer ou de jeter : là,
        ne pas savoir ne doit pas faire jeter la parole de quelqu'un.
        """
        return self._melange(audio) is True

    @property
    def _seuil_melange(self) -> float:
        return min(1.0, max(0.05, bg._decimal(self.cfg, "overlap_min", 0.3)))

    def voix_proches_de_l_assistant(self) -> list[tuple[str, float]]:
        """Les voix du carnet qui ressemblent à celle de la synthèse.

        **On peut le SAVOIR, donc on doit le dire.** Les deux empreintes sont
        là ; les comparer ne coûte rien et répond à la seule question qui
        décide si la détection automatique est fiable pour cette personne.

        C'est le cas que le mode « auto » ne sait pas trancher : quelqu'un dont
        la voix ressemble à celle de la synthèse, au casque, qui parle par-
        dessus. On le reconnaît comme étant nous, on en conclut que le micro
        nous entend, et le barge-in se met à attendre une superposition qui ne
        viendra jamais.

        Plutôt que de se tromper en silence, on le dit à l'ouverture — et le
        réglage « haut-parleur / casque » est là pour trancher à la main.

        **PAR CONTRASTE, comme tout le reste.** « Ressemble à la synthèse » ne
        veut rien dire dans l'absolu : 0,55 est énorme entre deux timbres que
        tout sépare, et négligeable entre deux voix du même registre. La
        question qui a un sens est relative — *la synthèse ressemble-t-elle à
        cette personne AUTANT QUE les autres personnes lui ressemblent ?* Si
        oui, rien ne permettra de les distinguer, et c'est cela qu'il faut
        dire.
        """
        ref = self.suivi.assistant
        voix = self.suivi.voix
        if ref is None or not voix:
            return []
        proches = [(nom, bg.similarite(v, ref)) for nom, v in voix.items()]
        # L'ÉTALON : ce que « se ressembler » vaut DANS CE CARNET. On le
        # mesure sur les voix elles-mêmes, entre elles.
        entre_elles = [bg.similarite(a, b)
                       for i, a in enumerate(voix.values())
                       for b in list(voix.values())[i + 1:]]
        if entre_elles:
            etalon = max(entre_elles)
        else:
            # UNE SEULE VOIX ENRÔLÉE : il n'y a rien à quoi comparer, et le
            # dire vaut mieux que d'inventer un étalon. On retombe alors sur le
            # seuil déclaré, faute de mieux — et parce qu'un carnet d'une seule
            # voix est justement le cas où la confusion coûte le plus.
            etalon = self.suivi.seuil
        return sorted(((n, s) for n, s in proches if s >= etalon),
                      key=lambda x: x[1], reverse=True)

    def _couper_net(self, motif: str) -> None:
        """Coupe la lecture SANS passer par la pause réflexe.

        Réservé au cas où il n'y a rien à désambiguïser : la fenêtre est
        propre, la voix est au carnet, et son rôle l'autorise à interrompre.
        Tout ce que la pause aurait servi à établir l'est déjà.
        """
        self.journal.info("🎙 coupure directe — %s", motif)
        self.lecteur.arreter()
        self.interruption.lever(f"barge-in — {motif}")
        # Le silence d'amorçage : qui coupe a interrompu pour DIRE quelque
        # chose, et il lui faut un instant pour le formuler.
        self.ecouteur.apres_coupure()
        # ET LE TOUR REPART À ZÉRO, sans quoi la preuve resterait faite et la
        # coupure se relèverait à la trame suivante.
        self._rouvrir_le_tour()
        self._preuves = 0

    @property
    def _on_s_entend(self) -> Optional[bool]:
        """LE MICRO ENTEND-IL L'ASSISTANT ? C'est toute la question.

        `True` = haut-parleur : la synthèse revient au micro, donc une voix qui
        s'y ajoute produit une SUPERPOSITION. `False` = casque : elle n'y
        revient jamais, aucune superposition ne se produira, et l'attendre
        rendrait le barge-in impossible. `None` = on ne sait pas encore.

        **Le réglage prime sur la mesure**, et c'est sa raison d'être : la
        reconnaissance de notre propre voix peut se tromper, et une détection
        fausse ferait taire le barge-in ou le rendrait nerveux sans qu'on
        comprenne pourquoi. Qui sait ce qu'il a branché doit pouvoir le dire.
        """
        dit = str(self.cfg.lire("core.sortie_audio", "auto") or "auto").lower()
        if dit.startswith("haut"):
            return True
        if dit.startswith("casque"):
            return False
        return self._couplage_constate

    def _conclure_sur_le_couplage(self) -> None:
        """Ce qu'on a constaté pendant la lecture qui s'achève.

        **Reconnaître notre voix le PROUVE ; ne pas la reconnaître le
        suggère.** Une lecture pendant laquelle on ne s'est pas reconnu peut
        être une phrase courte, un passage couvert, une empreinte mal prise ;
        trois de suite, c'est que la synthèse ne revient pas au micro. On
        n'inverse donc pas la conclusion sur une seule.
        """
        mesurees, nous = self._fenetres_lecture, self._fenetres_nous
        self._fenetres_lecture = self._fenetres_nous = 0

        # LE RELEVÉ PAR LECTURE, INCONDITIONNEL — M1 du § 4 de
        # `docs/echo_dans_le_decodage.md`.
        #
        # Les deux lignes qui suivent ne parlent QUE lorsque la conclusion
        # CHANGE, et c'est juste pour elles : une conclusion réaffirmée à
        # chaque phrase noierait le fil. Mais cela les rend inutilisables comme
        # MESURE. Trois lectures qui franchissent toutes le seuil produisent
        # une seule ligne, à la première ; trois lectures en dessous n'en
        # produisent aucune qui porte un chiffre, seulement « n'entend PAS » à
        # la troisième. Autrement dit : le chiffre dont on a besoin pour
        # décider s'il faut construire le § 5 n'existe nulle part.
        #
        # Celle-ci est le FAIT BRUT, une par lecture, sans jugement : combien
        # de fenêtres ont été mesurées, combien nous ont été reconnues.
        #
        # EN `info`, ET SANS UN SEUL CARACTÈRE NON-ASCII. Deux raisons, et la
        # seconde vient d'une mesure. `debug` ne serait jamais imprimé : la
        # fenêtre monte le journal à `INFO` et n'offre aucun niveau plus bas —
        # une ligne qu'aucune option ne peut allumer n'est pas un instrument,
        # c'est du code mort. Et l'ASCII parce que, capturé dans un tube sous
        # Windows, `stdout` est en cp1252 : une ligne qui porte un émoji ne
        # part PAS — `logging` échoue et rejette un traceback sur stderr, si
        # bien qu'un relevé compterait zéro sans le dire. `PYTHONUTF8=1` le
        # règle, mais une mesure ne doit pas dépendre d'une variable
        # d'environnement qu'on oublie.
        #
        # « aucune fenêtre mesurée » se dit AUSSI, et c'est le cas qu'on
        # perdrait le plus volontiers : une lecture trop courte pour être
        # jugée, ou un couplage jamais éprouvé, se lit alors comme un silence
        # de l'instrument plutôt que comme une absence de mesure.
        if mesurees:
            self.journal.info(
                "M1 lecture achevee : %d fenetres mesurees, %d reconnues "
                "comme nous (%.0f %%)", mesurees, nous,
                nous * 100.0 / mesurees)
        else:
            self.journal.info(
                "M1 lecture achevee : aucune fenetre mesuree")

        if not mesurees:
            return
        part = nous / mesurees
        # ON EXIGE QUE CE SOIT NOUS PRESQUE TOUT DU LONG, et c'est ce qui ferme
        # le seul trou qui restait au mode automatique.
        #
        # Le cas : un utilisateur AU CASQUE dont la voix ressemble à celle de
        # la synthèse, et qui coupe pendant qu'elle lit. On le reconnaît comme
        # étant « nous », on en conclut que le micro nous entend, et le
        # barge-in se met alors à attendre une superposition qui ne se
        # produira JAMAIS — un seul faux positif tuait la fonction pour toute
        # la session.
        #
        # Ce qui les sépare n'est pas la ressemblance, c'est la DURÉE. Notre
        # écho est là du premier au dernier mot de la lecture, puisque c'est le
        # haut-parleur qui le produit. Quelqu'un qui coupe n'est là qu'un
        # instant — une seconde ou deux sur dix. Une fraction suffit donc à les
        # distinguer, là où un seul « oui » ne le pouvait pas.
        #
        # Il reste un cas qu'aucune mesure ne tranchera : cette même personne
        # parlant par-dessus la lecture ENTIÈRE. C'est précisément à cela que
        # servent les positions « haut-parleur » et « casque » du réglage.
        if part >= self._part_echo_requise:
            if self._couplage_constate is not True:
                self.journal.info(
                    "🎧 le micro entend l'assistant (%.0f %% de la lecture) — "
                    "le barge-in attendra une SUPERPOSITION pour mettre la "
                    "synthèse en pause", part * 100)
            self._couplage_constate = True
            self._lectures_muettes = 0
            return
        self._lectures_muettes += 1
        if self._couplage_constate is not False and self._lectures_muettes >= 3:
            self._couplage_constate = False
            self.journal.info(
                "🎧 le micro n'entend PAS l'assistant (casque, ou sortie "
                "séparée) — aucune superposition ne se produira jamais : le "
                "barge-in s'appuiera directement sur la reconnaissance d'une "
                "voix autorisée du carnet")

    def _trames_fenetre_max(self) -> int:
        """Jusqu'où la fenêtre peut s'allonger quand on doute.

        L'accumulation ne coûte que du temps, mais elle en coûte de deux
        façons : une empreinte se paie à chaque fois sur TOUT ce qu'on a
        gardé, et une fenêtre trop large finit par mêler deux locuteurs — donc
        par rendre exactement le doute qu'elle devait lever.

        Trois secondes : bien au-delà de ce qu'il faut pour une empreinte
        stable, bien en deçà de ce qu'il faut pour changer de locuteur.
        """
        large = max(0.5, bg._decimal(self.cfg, "echo_accumul_max_s", 3.0))
        return max(1, int(large * mt.SR / mt.TRAME))

    @property
    def _part_echo_requise(self) -> float:
        """Quelle part d'une lecture doit être reconnue comme la nôtre.

        C'est une PART, donc déjà une mesure relative : elle se compare à la
        lecture elle-même, pas à une échelle. Notre écho occupe une lecture du
        premier au dernier mot ; quelqu'un qui coupe n'en occupe qu'un
        fragment. La moitié sépare les deux avec une marge confortable des deux
        côtés.
        """
        return min(1.0, max(0.1, bg._decimal(self.cfg,
                                             "echo_part_lecture", 0.5)))

    @property
    def _preuves_requises(self) -> int:
        """Combien de fenêtres d'affilée font la DURÉE de preuve exigée.

        On règle une DURÉE — « il faut une seconde deux » — et non un nombre de
        fenêtres. Un compte de fenêtres ne veut rien dire tant qu'on ne sait
        pas ce que dure une fenêtre, et cette taille suit la pause réflexe : le
        même « 2 » vaudrait une seconde ici et deux secondes ailleurs.

        **Au haut-parleur, le barge-in ajoute SON délai après le nôtre.** La
        preuve lève le veto ; la pause réflexe part ensuite, au bout de
        `bargein_pause_ms`. Le temps total avant que la synthèse se taise est
        donc la somme des deux, et c'est ce total que l'utilisateur règle. On
        ne garde ici que le reste.

        Au casque il n'y a pas de reste à retrancher : la coupure est directe,
        et la durée exigée est exactement celle qui est réglée.
        """
        fenetre_s = self._trames_fenetre_echo() * mt.TRAME / mt.SR
        tenue_s = max(0.0, bg._decimal(self.cfg, "overlap_hold_ms", 1200)) / 1000
        if self._on_s_entend is not False:
            reflexe_s = max(0.0, bg._decimal(self.cfg,
                                             "bargein_pause_ms", 700)) / 1000
            tenue_s = max(0.0, tenue_s - reflexe_s)
        if fenetre_s <= 0:
            return 1
        return max(1, math.ceil(tenue_s / fenetre_s))

    def _est_notre_texte(self, texte: str,
                         instantane: Optional[Instantane] = None) -> bool:
        """Ce qu'on vient de transcrire est-il ce que la synthèse lisait ?

        **On ne compare qu'à la phrase EN COURS ou toute fraîche.** Comparer à
        tout l'historique ferait taire l'utilisateur qui répète à l'assistant
        ce qu'il vient de dire — ce qui arrive tout le temps, et légitimement.
        """
        dit = (self._dernier_assistant or "").strip()
        if not dit or not texte:
            return False
        if instantane is not None:
            # ON SAIT CE QUE FAISAIT LA SYNTHÈSE PENDANT LA CAPTURE, et c'est
            # la seule réponse qui vaille : l'état du lecteur à l'instant où
            # l'on traite n'est pas celui où la personne parlait. Casque réglé
            # ou synthèse muette pendant tout le segment : il n'y a pas d'écho
            # à attraper, et qui répète à l'assistant ce qu'il vient de dire
            # doit être entendu.
            if not instantane.filet_texte(self.echo.garde_s):
                return False
        elif not self.lecteur.parle and \
                self.lecteur.depuis_la_fin_s > self.echo.garde_s:
            # La synthèse s'est tue depuis un moment : ce n'est plus un écho,
            # c'est quelqu'un qui parle. La garde d'écho est la même que celle
            # du barge-in, et pour la même raison — la traîne d'un
            # haut-parleur et la réverbération d'une pièce.
            return False
        a, b = _mots(texte), _mots(dit)
        if len(a) < 3:
            # Trop court pour conclure. « oui » se retrouve dans n'importe
            # quelle phrase, et le jeter ferait perdre les réponses les plus
            # utiles — ce sont les plus brèves.
            return False
        communs = len(a & b)
        return communs / len(a) >= self._recouvrement_echo

    @property
    def _recouvrement_echo(self) -> float:
        """Quelle part des mots entendus doit venir de ce qu'on lisait."""
        return min(1.0, max(0.5, bg._decimal(self.cfg,
                                             "echo_text_overlap", 0.7)))

    def _pourquoi_inconnu(self, audio) -> tuple[str, bool]:
        """De combien la meilleure voix connue a-t-elle manqué le seuil ?

        Rend `(diagnostic, c'est notre écho)`. Le second sert à décider OÙ le
        dire : un écho qu'on refuse n'est pas un rejet, c'est le fonctionnement
        normal, et il n'a rien à faire dans le fil de conversation. Le calcul
        est ici parce que l'empreinte y est déjà tirée — la refaire chez
        l'appelant coûterait un second passage du modèle par segment.

        **Le classement doit être celui de la DÉCISION, pas un autre.** Deux
        écarts s'étaient glissés ici, et ensemble ils rendaient le diagnostic
        trompeur au point de faire chercher la panne ailleurs :

        • l'assistant ne figurait pas au classement, alors qu'il CONCOURT dans
          `Suivi.fenetre`. On lisait « le plus proche est Lucas à 0,10 » d'un
          segment qui était la voix de synthèse — et rien ne le disait ;
        • le seuil affiché était `user_similarity_min` (0,45), qui ne refuse
          personne : il ne fait que signaler une voix atypique. Celui qui
          refuse est `new_voice_max_similarity` (0,15). Manquer 0,15 de cinq
          centièmes et manquer 0,45 de trente-cinq ne se corrigent pas de la
          même façon.
        """
        emp = self.moteurs.get(mt.EMPREINTE)
        if emp is None or (not self.suivi.voix and self.suivi.assistant is None):
            return "", False
        v = emp.empreinte(audio)
        if v is None:
            return "  (empreinte indisponible — segment trop court ?)", False
        candidats = dict(self.suivi.voix)
        # LE MÊME LOT QUE LA DÉCISION : quand l'écho est impossible,
        # l'assistant n'a pas concouru — il ne figure donc pas non plus au
        # diagnostic, qui dirait sinon « c'est notre propre voix » d'une
        # parole qu'on vient justement de refuser d'attribuer à l'écho.
        if self.suivi.assistant is not None and not self._sans_assistant():
            candidats[di.ASSISTANT] = self.suivi.assistant
        proches = sorted(((bg.similarite(v, ref), nom)
                          for nom, ref in candidats.items()),
                         reverse=True)
        if not proches:
            return "", False
        score, qui = proches[0]
        dit = (f"  Le plus proche est {qui} à {score:.2f}, et le seuil "
               f"au-dessous duquel on déclare une voix inédite est à "
               f"{self.suivi.seuil_inconnu:.2f}.")
        if qui == di.ASSISTANT:
            # ON LE DIT EN CLAIR. Un écho qu'on refuse est le comportement
            # ATTENDU, pas un rejet à corriger — et confondre les deux fait
            # chercher un défaut de reconnaissance là où tout fonctionne.
            dit += "  (c'est notre propre voix : rien à corriger.)"
        return dit, qui == di.ASSISTANT

    def _role(self, nom: Optional[str]) -> str:
        """Le rang de ce locuteur — ou la présomption d'utilisateur unique.

        **Un carnet VIDE n'est pas un carnet qui refuse.** Sans aucune voix
        enrôlée, il n'y a personne à distinguer : ne pas savoir NOMMER
        quelqu'un n'est pas savoir qu'il n'a pas le droit de parler. Rendre
        `ignoree` faisait taire l'application d'autant plus sûrement qu'elle
        était mieux équipée — modèle d'empreinte chargé, carnet neuf, et plus
        une phrase ne passait, sans que rien ne dise pourquoi.

        Dès qu'UNE voix est enrôlée, en revanche, la règle reprend : on ne
        prête pas à un inconnu les droits d'un habitué.
        """
        if not self.suivi.voix and not self.roles.voix():
            return rl.DEFAUT
        return self.roles.role(nom)

    def _qui(self, audio) -> tuple[Optional[str], bool, bool]:
        """Le locuteur, s'il est provisoire, et si c'est NOTRE écho.

        Sans carnet ni modèle, on présume UN SEUL utilisateur : c'est le
        comportement d'avant, et il est correct sur un poste personnel. Rendre
        « inconnu » ferait taire une application qui marchait.
        """
        # « Reconnaître les voix » DÉCOCHÉE vaut « pas de modèle » : la case
        # promet qu'on ne cherche plus qui parle, et l'ignorer faisait
        # reconnaître quand même — donc taire quelqu'un au nom d'un réglage
        # qu'il venait de décocher.
        if (not self.suivi.reconnait
                or self.moteurs.get(mt.EMPREINTE) is None):
            return (self.roles.autorite()
                    or (self.roles.voix()[0] if self.roles.voix() else None),
                    False, False)
        # UN CARNET VIDE VEUT DIRE « JE NE SAIS PAS QUI C'EST », JAMAIS « ce
        # n'est pas moi ». `not self.suivi.voix` figurait dans ce test, et il
        # rendait `echo=False` par construction : le veto « c'était ma propre
        # voix » était mort dès qu'aucune voix n'était enrôlée. La phrase
        # d'accueil de l'assistant repartait alors au cerveau comme un tour de
        # parole de « quelqu'un » — constaté en séance, journal à l'appui.
        #
        # Or l'empreinte de l'assistant, elle, est posée à part et suffit à
        # trancher : `Suivi.fenetre` sait répondre avec `voix={}` dès que
        # `assistant` existe. Sans elle non plus, on retombe sur la présomption
        # d'utilisateur unique — mais on ne la prend plus pour une certitude.
        if not self.suivi.voix and self.suivi.assistant is None:
            return (self.roles.autorite()
                    or (self.roles.voix()[0] if self.roles.voix() else None),
                    False, False)
        # LA SEGMENTATION D'ABORD, quand elle est là : elle rend les BORNES du
        # segment — qui parle où, et où ça se superpose — à dix-sept
        # millisecondes près. Sans elle, on retombe sur la fenêtre unique, qui
        # est ce que faisait l'application avant.
        par_zones = self._qui_par_zones(audio)
        if par_zones is not None:
            return par_zones
        a = self.suivi.fenetre(audio, **self._sans_assistant())
        return a.nom, a.provisoire, a.echo

    def _zones(self, audio):
        """Les tranches du segment, ou `None` si l'on ne sait pas découper."""
        moteur = self.moteurs.get(mt.CHEVAUCHEMENT)
        if moteur is None:
            return None
        try:
            return moteur.decouper(audio, lissage_s=self._lissage_zones)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👥 découpe du segment : %s", e)
            return None

    @property
    def _lissage_zones(self) -> float:
        return max(0.0, bg._decimal(self.cfg, "overlap_smoothing_s", 0.15))

    def _qui_par_zones(self, audio):
        """Le locuteur du segment, décidé sur les zones que le modèle isole.

        **Chaque voix se nomme sur TOUT ce qu'elle a dit seule**, pas sur une
        fenêtre d'une seconde prise au hasard dans la phrase. C'est le fond du
        symptôme le plus visible de ce défaut : « le plus proche est Lucas à
        0,10 » sur un segment parfaitement reconnaissable. L'empreinte n'était
        pas mauvaise, elle était COURTE — et une empreinte courte n'est pas
        fausse, elle est instable, ce qui est pire.

        Les zones mêlées ne nomment personne : deux voix superposées ne se
        détricotent pas, et toute attribution y serait un pari.

        Rend `None` quand la découpe n'apprend rien — l'appelant retombe alors
        sur la fenêtre unique.
        """
        zones = self._zones(audio)
        emp = self.moteurs.get(mt.EMPREINTE)
        if not zones or emp is None:
            return None
        import numpy as np
        exclusives: dict = {}
        for z in zones:
            if len(z.locuteurs) != 1:
                continue
            local = next(iter(z.locuteurs))
            a = int(z.debut_s * mt.SR)
            b = min(len(audio), int(z.fin_s * mt.SR))
            if b > a:
                exclusives.setdefault(local, []).append(audio[a:b])
        if not exclusives:
            # DES ZONES, MAIS PAS UNE SECONDE DE VOIX SEULE : tout le segment
            # est mêlé. Retomber sur la fenêtre unique reviendrait à attribuer
            # au hasard exactement le cas qu'on voulait écarter — on rend donc
            # « quelqu'un qu'on ne sait pas nommer », et la politique des
            # inconnus s'applique.
            self.journal.info("👥 tout le segment porte plusieurs voix — "
                              "inattribuable")
            return None, True, False
        # LA SITUATION DE LA CAPTURE, pas celle de maintenant — voir
        # `Instantane`. Sans instantané (un banc, un écouteur conduit seul),
        # on retombe sur l'état du lecteur, qui est ce qu'on lisait avant.
        #
        # ET LE DURCISSEMENT SUIT LA MÊME RÈGLE QUE LE BARGE-IN : il existe
        # parce que le son est un MÉLANGE — notre voix plus, peut-être,
        # quelqu'un. Au casque il n'y a pas de mélange, synthèse en cours ou
        # non ; durcir reviendrait à refuser une reconnaissance parfaitement
        # bonne. `_surveiller` le savait, l'attribution non.
        inst = self._instantane_courant()
        if inst is None:
            pendant_tts = self.lecteur is not None and self.lecteur.parle
        else:
            pendant_tts = (inst.trames_synthese > 0
                           and inst.echo_possible(self.echo.garde_s))
        sans = self._sans_assistant()
        voisins = []
        for local, morceaux in exclusives.items():
            bout = np.concatenate(morceaux)
            secondes = len(bout) / mt.SR
            if secondes < emp_minimum():
                # Trop peu de parole SEULE pour tirer une empreinte stable. On
                # ne devine pas : cette voix reste anonyme et ne pèse que par
                # sa durée.
                voisins.append(di.Voisin(local=local, secondes=secondes))
                continue
            v = self.suivi.nommer(emp.empreinte(bout),
                                  pendant_tts=pendant_tts, **sans)
            v.local, v.secondes = local, secondes
            voisins.append(v)
        voisins.sort(key=lambda v: v.secondes, reverse=True)
        chef = voisins[0]
        total = sum(v.secondes for v in voisins)
        if len(voisins) > 1:
            part = chef.secondes / total if total else 0.0
            if part < self.suivi.confiance_minimale:
                # PLUSIEURS VOIX SE PARTAGENT LA PHRASE, à parts trop égales
                # pour trancher. Lui coller un nom donnerait à l'une les droits
                # de l'autre — on ne l'attribue à personne.
                self.journal.info("👥 %d voix se partagent la phrase (la plus "
                                  "présente n'a que %.0f %%) — on n'attribue "
                                  "pas", len(voisins), part * 100)
                return None, False, False
            self.journal.info("👥 %d voix dans la phrase — elle va à la plus "
                              "présente (%.0f %% du temps de parole)",
                              len(voisins), part * 100)
        if chef.doute:
            # ON A MESURÉ, ET ÇA NE TRANCHE PAS. Le nom que porte `chef` dit
            # qui était devant, pas qui parle — s'en servir donnerait à l'un
            # les droits de l'autre. On rend « quelqu'un qu'on ne sait pas
            # nommer », et la politique des inconnus s'applique.
            self.journal.info("🗣 %s — rien n'est attribué",
                              chef.motif or "voix indistincte")
            return None, True, False
        if chef.motif:
            # Départagé, mais pas d'un écart franc : on le DIT, sinon une
            # attribution par continuité se lit comme une reconnaissance.
            self.journal.info("🗣 %s", chef.motif)
        if chef.nom == di.ASSISTANT:
            return None, False, True
        return chef.nom, chef.nom is None, False

    # ==================================================================
    # Parler
    # ==================================================================
    def dire(self, phrases) -> str:
        """Prononce. Rend le motif d'arrêt, ou "".

        Sans synthèse, on ne fait pas semblant : on rend un motif, et
        l'appelant sait qu'il doit se contenter de l'écran.
        """
        synthese = self.moteurs.get(mt.SYNTHESE)
        if synthese is None or self.lecteur is None:
            return "aucune synthèse n'est chargée"
        # UNE SEULE VOIX À LA FOIS, ET C'EST UNE GARANTIE, pas une politesse.
        #
        # Constaté en séance : une phrase de l'utilisateur s'est fermée trop
        # tôt, la moitié est partie au modèle, le reste a formé un second tour
        # — et les DEUX réponses sont revenues. Elles ont été lues EN MÊME
        # TEMPS, l'une par-dessus l'autre. Le micro a entendu deux voix
        # superposées, ce qui est exactement le signal du barge-in : il a
        # coupé, et l'assistant s'est interrompu lui-même.
        #
        # Rien de tout cela ne se répare en aval. Deux lectures simultanées
        # sont inaudibles, et le détecteur de superposition a raison de les
        # signaler : il ne peut pas savoir qu'elles viennent toutes deux de
        # nous. On les rend donc IMPOSSIBLES, ici, où l'on parle.
        #
        # Le second appelant ATTEND son tour plutôt que d'être refusé : sa
        # réponse est légitime, elle a seulement à se placer après. Et le
        # barge-in continue de fonctionner — il agit sur la lecture EN COURS,
        # pas sur ce verrou.
        with self._verrou_parole:
            return self._dire_seul(synthese, phrases)

    def etat_de_lecture(self) -> tuple[list, str, list]:
        """`(lues, en_cours, restantes)` — § 3.2 du tour découplé.

        **Répond toujours, et sans faire attendre.** L'appelant vit sur le fil
        de Tk : il compose l'enveloppe du § 3.3 au moment de poser une phrase
        qui a attendu, et il ne peut pas se permettre de bloquer derrière la
        phrase en cours de lecture.

        Hors lecture, le relevé n'est pas vide pour autant : ce qui a été dit au
        dernier passage reste « lu ». « Je n'ai rien entendu » et « j'ai tout
        entendu » sont deux réponses opposées, et les confondre ferait dire au
        modèle « comme je le disais » sur une réponse que personne n'a reçue —
        ou l'inverse.
        """
        p = self._pipeline
        if p is not None:
            try:
                return p.etat_de_lecture()
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🔊 état de lecture : %s", e)
        return list(self._lues_apres_coup), "", []

    def _retenir_ce_qu_on_dit(self, morceaux):
        """Tient `_dernier_assistant` À JOUR PENDANT qu'on parle.

        C'est le filet par le texte qui en dépend (`_est_notre_texte`) : quand
        la transcription rend, mot pour mot, ce que la synthèse est en train de
        lire, aucune mesure acoustique n'a besoin d'entrer en jeu.

        Il se remplissait d'un coup, avant de parler — ce qui n'était possible
        qu'en connaissant la réponse entière. Sur un flux qui s'écrit encore,
        il n'y a rien à connaître d'avance : on retient ce qui PASSE, au moment
        où ça passe, et le filet est armé pile quand il sert.
        """
        for m in morceaux:
            if m:
                self._dernier_assistant = f"{self._dernier_assistant} {m}"[-400:]
            yield m

    def _dire_seul(self, synthese, phrases) -> str:
        """Le corps de `dire`, sous le verrou de parole. Ne s'appelle pas seul."""
        # ON DÉCOUPE ICI, ET C'EST CE QUI REND LA SYNTHÈSE ANTICIPÉE POSSIBLE.
        #
        # `Pipeline` synthétise deux morceaux d'avance pendant qu'il lit le
        # précédent — c'est tout son objet. Encore faut-il lui donner plusieurs
        # morceaux : avec UN SEUL, il n'anticipe rien, on attend que la réponse
        # entière soit synthétisée avant d'entendre le premier mot, et elle se
        # lit ensuite d'un trait, sans la pause qui sépare deux phrases.
        #
        # Mesuré en séance : « Compris : … » suivi d'une longue phrase, un long
        # silence, puis tout lu d'une traite. Les appelants passaient la réponse
        # en un bloc — `dire([texte])` — parce que l'orchestrateur recolle les
        # phrases du connecteur avec des retours à la ligne. Ces retours à la
        # ligne SONT les frontières de phrases, déjà trouvées ; il ne restait
        # qu'à ne pas les perdre.
        #
        # Le découpage est ici plutôt que chez chaque appelant : la phrase
        # d'accueil, les messages du panneau et les réponses du modèle y ont
        # tous droit, et aucun n'a à s'en souvenir.
        #
        # PUIS ON RÉÉQUILIBRE, et sans cela le découpage ne fait que DÉPLACER
        # le silence : « Compris : » se lit en une seconde pendant que la
        # longue phrase suivante en demande trois à synthétiser. Voir
        # `fp.equilibrer` — un morceau trop court DEVANT ce qu'il doit couvrir
        # absorbe son suivant.
        #
        # ET RIEN N'EST MATÉRIALISÉ : `phrases` peut être un flux qui s'écrit
        # encore. `Pipeline` consomme cet itérable depuis son fil d'atelier, ce
        # qui permet de commencer à lire pendant que le modèle écrit la suite.
        # En faire une liste ici attendrait la fin du flux avant le premier
        # mot — c'est-à-dire tout le contraire.
        # ET LA FRONTIÈRE PASSE. Un texte vide dans `phrases` n'est pas un
        # déchet : c'est la bouche qui dit « le flux marque une pause » — voir
        # `Bouche.relacher` et `fp.equilibrer`. `fp.phrases("")` ne rend rien,
        # et la frontière disparaissait ici, avant d'atteindre l'équilibrage
        # qu'elle doit libérer.
        def _decouper(flux):
            for t in flux:
                if not (t or "").strip():
                    yield ""
                    continue
                yield from fp.phrases(t)
        textes = fp.equilibrer(_decouper(phrases),
                               part=_decimal(self.cfg, "tts_equilibre", 0.34))
        textes = self._retenir_ce_qu_on_dit(textes)
        # SOUS LE VERROU DE ⏭, RIEN NE SE SYNTHÉTISE NI NE SE LIT — voir
        # `sauter`. Les deux gestes sont gardés, pas un seul : le verrou peut
        # se poser pendant qu'une phrase joue, alors que les deux suivantes
        # sont déjà synthétisées d'avance ; ne garder que la synthèse les
        # laisserait se lire. `None` rendu à l'atelier vaut « rien à jouer »,
        # c'est son contrat.
        def _synthetiser(texte):
            return None if self.sauter_tout else synthese.prononcer(texte)

        def _jouer(morceau):
            if not self.sauter_tout:
                self.lecteur.jouer(morceau)
        pipeline = Pipeline(synthetiser=_synthetiser,
                            jouer=_jouer,
                            interruption=self.interruption,
                            # ON NE SE TAIT JAMAIS PLUS LONGTEMPS QU'UN TOUR
                            # DE PAROLE. Pas un réglage de plus : c'est
                            # `segment_max_ms`, qu'on connaît déjà. Voir
                            # `Pipeline._attendre_la_reprise` — la borne existe
                            # pour qu'une pause qu'on oublie de lever coûte un
                            # blanc, et non l'application entière.
                            pause_max_s=_entier(self.cfg, "segment_max_ms",
                                                30000) / 1000.0,
                            # **On ne branche RIEN sur le micro ici.** Le
                            # crochet de `Pipeline` sert à ARMER une
                            # surveillance ; chez nous elle est permanente,
                            # puisque le barge-in reçoit toutes les trames.
                            # J'y ai câblé `couper_micro`, puis son inverse :
                            # les deux fois le micro s'est retrouvé fermé d'un
                            # côté de la phrase, et l'on ne coupe pas la parole
                            # à quelqu'un qui ne vous entend pas.
                            journal=self.journal)
        self._pipeline = pipeline
        # UNE LECTURE NEUVE PART D'UNE ÉCHELLE NEUVE (§ 6.2 point 4) : cumul
        # et compte appartiennent à la lecture, pas au tour. Une réponse qu'on
        # a laissée finir ne lègue pas ses trois « mm » à la suivante.
        self.echelle.ouvrir_lecture()
        # ET À PLEIN VOLUME. Une baisse laissée derrière elle par
        # l'interruption d'avant rendrait la lecture suivante inaudible, sans
        # qu'une ligne du journal le dise — on chercherait la panne dans la
        # synthèse, c'est-à-dire partout sauf à l'endroit qui a baissé le son.
        try:
            self.lecteur.attenuer(1.0)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔊 niveau non remis à plein : %s", e)
        # ON ÉCOUTE PENDANT QU'ON PARLE, dès qu'on ne se connaît pas encore
        # SOUS CETTE VOIX-LÀ. C'était réservé à la phrase d'accueil ; or
        # l'empreinte dépend du moteur ET de la voix choisie, et basculer de
        # Kokoro à Piper en cours de session laissait l'assistant comparé à un
        # timbre qui n'est plus le sien — donc pris pour un inconnu, donc
        # capable de se couper lui-même.
        #
        # Quand l'assistant parle et qu'on entend une voix qui n'est dans aucun
        # carnet, c'est la sienne : c'est la seule qui puisse être là à cet
        # instant. Le garde est le même que pour l'accueil — on n'apprend PAS
        # d'une parole coupée, sans quoi on prendrait la voix de celui qui a
        # coupé pour celle de l'assistant, et l'on ne le laisserait plus jamais
        # interrompre.
        apprendre = self.echo.reference is None
        entendu: list = []
        retirer = self.observer(entendu.append) if apprendre else None
        try:
            motif = pipeline.dire(textes)
        finally:
            # ON RELÈVE AVANT DE LÂCHER LE PIPELINE. Dans l'autre ordre il y a
            # un instant — court, mais exactement celui où la fenêtre interroge,
            # puisqu'elle le fait à la fin d'un tour — où plus personne ne sait
            # ce qui vient d'être prononcé.
            try:
                self._lues_apres_coup = pipeline.etat_de_lecture()[0]
            except Exception:                                 # noqa: BLE001
                pass
            self._pipeline = None
            if retirer is not None:
                retirer()
            # LA LECTURE EST FINIE, quelle qu'en soit la cause — menée au
            # bout, jetée, ou coupée. C'est le moment où une parole GARDÉE par
            # l'échelle part enfin (§ 6.2 point 6), et personne d'autre ne le
            # sait : le tour, lui, peut être fini depuis une minute.
            try:
                self._sur_fin_de_lecture()
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🔊 fin de lecture non "
                                     "rapportee : %s", e)
        if apprendre:
            # Rien capté — casque, micro coupé, pièce sourde — n'est pas un
            # échec : sans écho entendu, il n'y a rien à filtrer.
            dit = self._apprendre_de_ce_qu_on_entend(entendu, motif)
            if dit and entendu:
                self.journal.info("🔊 voix de l'assistant non apprise : %s", dit)
        return motif

    def annoncer(self, phrase: str = "") -> str:
        """DIT À VOIX HAUTE que cette voix est une voix de synthèse.

        Ce n'est pas une politesse d'accueil, c'est une déclaration. Sur un
        poste de soin, quelqu'un entre, entend une phrase et répond — il a le
        droit de savoir, avant de parler, qu'il s'adresse à un programme et que
        le micro est ouvert. Le dire une fois, au moment où la session s'ouvre,
        est le seul instant où tout le monde est là pour l'entendre.

        Elle sert une seconde fois, techniquement : c'est le premier passage de
        la synthèse par le haut-parleur, donc l'occasion pour le micro
        d'entendre la voix de l'assistant telle qu'elle lui revient.

        Rend "" quand elle a été prononcée en entier, sinon le motif —
        « aucune synthèse », ou la coupure si quelqu'un l'a interrompue. Se
        laisser couper est voulu : une annonce qu'on ne peut pas interrompre
        est un message, pas une parole.
        """
        if _coche(self.cfg, "tts_silent", False):
            # « Répondre à l'écran seulement » : on se tait, et l'appelant écrit
            # l'annonce dans le fil. La parler quand même ferait mentir la case.
            return "la synthèse est réglée en silence"
        # ON ÉCOUTE PENDANT QU'ON PARLE, et c'est tout l'intérêt de cette
        # phrase-là. L'empreinte de l'assistant était prise sur le signal PROPRE
        # de la synthèse — un pis-aller documenté comme tel — alors que le micro
        # entendra ce signal APRÈS le haut-parleur, la pièce et sa propre chaîne
        # de capture. Les deux ne se ressemblent pas assez : l'assistant ne se
        # reconnaissait pas, se prenait pour un inconnu, et se coupait la parole
        # à lui-même dès sa première phrase.
        #
        # Ici, on capte ce qui revient VRAIMENT, et l'on en tire la référence.
        # `dire()` écoute désormais de lui-même quand il ne se connaît pas sous
        # la voix courante — l'accueil n'a donc plus rien de particulier à
        # faire, et le doubler prendrait deux fois la même empreinte.
        return self.dire([phrase or PHRASE_ACCUEIL])

    def _apprendre_de_ce_qu_on_entend(self, trames: list, motif: str) -> str:
        """La voix de l'assistant TELLE QUE LE MICRO L'ENTEND. Rend un motif.

        On refuse d'apprendre sur une annonce COUPÉE : ce qu'on aurait capté
        serait pour moitié la voix de celui qui a coupé, et la référence
        d'écho servirait ensuite à prendre cette personne pour l'assistant —
        c'est-à-dire à ne plus jamais la laisser interrompre.
        """
        if motif:
            return "annonce interrompue — rien n'est appris"
        emp = self.moteurs.get(mt.EMPREINTE)
        if emp is None or not trames:
            return "aucune empreinte à tirer"
        import numpy as np
        audio = np.concatenate([np.asarray(t, dtype="float32").reshape(-1)
                                for t in trames])
        if len(audio) < mt.SR // 2:
            return "trop court pour une empreinte"
        # `poser_reference` prend l'AUDIO et calcule l'empreinte lui-même : lui
        # passer un vecteur ferait empreinte d'une empreinte, et rendrait des
        # similarités qu'on croirait mesurées.
        if not self.echo.poser_reference(audio):
            return "le modèle n'a pas su tirer d'empreinte"
        self.assistant_entendu = list(self.echo.reference or [])
        self.journal.info("🔊 la voix de l'assistant est apprise DEPUIS LE "
                          "MICRO (%.1f s) — l'empreinte prise sur le signal "
                          "propre de la synthèse ne lui ressemblait pas assez",
                          len(audio) / mt.SR)
        return ""

    def apprendre_ma_voix(self, forcer: bool = False) -> bool:
        """Fait dire une phrase à la synthèse pour en tirer l'empreinte.

        **Le pis-aller**, et il faut le dire : cette empreinte est prise sur le
        signal PROPRE de la synthèse, alors que le micro entendra ce même
        signal après le haut-parleur, la pièce et le micro. Les deux
        empreintes ne se ressemblent pas assez, et l'assistant ne se reconnaît
        pas — il se coupe la parole tout seul.

        La bonne référence est celle du CARNET, enregistrée depuis ce qu'on a
        vraiment ENTENDU. On ne réapprend donc que s'il n'y en a pas.
        """
        if self.echo.reference is not None and not forcer:
            return True
        synthese = self.moteurs.get(mt.SYNTHESE)
        if synthese is None or self.moteurs.get(mt.EMPREINTE) is None:
            return False
        audio = synthese.prononcer(
            "Voici ma voix, pour que je ne me coupe pas moi-même la parole.")
        return False if audio is None else self.echo.poser_reference(audio)


class _EcouteSourde(mt.Ecoute):
    """Rien n'est jamais de la parole. Sert quand aucune VAD n'est chargée :
    l'`Ecouteur` se construit quand même, et le reste de la chaîne aussi."""

    nom = "sourde"

    def probabilite(self, trame) -> float:
        return 0.0


__all__ = ["Chaine", "Phrase", "PHRASE_ACCUEIL"]
