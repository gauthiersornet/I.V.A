#!/usr/bin/env python3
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

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core.voix import bargein as bg
from core.voix import diarisation as di
from core.voix import micro as mi
from core.voix import moteurs as mt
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


def _coche(cfg, cle: str, defaut: bool) -> bool:
    """Une case du corps. Illisible ⇒ le défaut, jamais une exception ici."""
    v = cfg.lire(f"core.{cle}", defaut)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
    return bool(v)


@dataclass
class Phrase:
    """Ce que la chaîne remonte : une phrase, et de qui."""
    texte: str = ""
    locuteur: Optional[str] = None
    role: str = rl.DEFAUT
    provisoire: bool = False
    ms_parole: int = 0
    audio: object = None

    @property
    def peut_embarquer(self) -> bool:
        return rl.peut_embarquer(self.role)


class Chaine:
    """Le montage. Les moteurs et le carnet lui sont DONNÉS.

    Rien n'est construit ici : c'est le corps qui charge les moteurs et ouvre
    le carnet du micro courant, et c'est ce qui permet au banc de tout doubler.
    """

    def __init__(self, cfg, *, ecoute=None, transcription=None, synthese=None,
                 empreinte=None, fin_de_tour=None,
                 roles: Optional[rl.Roles] = None,
                 voix: Optional[dict] = None,
                 assistant=None,
                 sur_phrase: Optional[Callable[[Phrase], None]] = None,
                 sur_rejet: Optional[Callable[[str], None]] = None,
                 sur_segment: Optional[Callable] = None,
                 interruption: Optional[Interruption] = None,
                 lecteur=None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.journal = journal or logger
        self._horloge = horloge
        self.moteurs = {mt.ECOUTE: ecoute, mt.TRANSCRIPTION: transcription,
                        mt.SYNTHESE: synthese, mt.EMPREINTE: empreinte,
                        mt.FIN_DE_TOUR: fin_de_tour}
        self.roles = roles if roles is not None else rl.Roles()
        self._sur_phrase = sur_phrase or (lambda _p: None)
        self._sur_rejet = sur_rejet or (lambda _m: None)
        # TOUT segment fermé, avant le moindre filtrage. Sans ce fil, une
        # phrase transcrite en chaîne vide disparaissait sans un mot : on
        # parlait, rien ne remontait, et rien ne disait si c'était l'écoute,
        # la transcription ou le rôle qui avait écarté.
        self._sur_segment = sur_segment or (lambda _s: None)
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
        self.suivi = di.Suivi(cfg, empreinteur=empreinte, voix=voix or {},
                              # LA MÊME référence que le barge-in. Deux
                              # mémoires de la même voix finiraient par
                              # diverger, et l'une des deux se tairait.
                              assistant=assistant,
                              horloge=horloge, journal=self.journal)
        self.lecteur = lecteur
        self.ecouteur = mi.Ecouteur(
            cfg, ecoute or _EcouteSourde(),
            transcrire=self._transcrire, fin_de_tour=self._fin_de_tour,
            horloge=horloge, journal=self.journal)
        self.micro: Optional[mi.Micro] = None

        self._segments: queue.Queue = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._arret = threading.Event()
        # Des consommateurs SUPPLÉMENTAIRES de trames — l'enrôlement. Ils
        # s'ajoutent et se retirent en séance, alors que le barge-in est là
        # tout le temps : les mêler ferait que fermer la fenêtre d'enrôlement
        # débrancherait aussi la surveillance.
        self._observateurs: list = []
        self._fenetre_echo: list = []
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
        # La voix de l'assistant TELLE QUE LE MICRO L'ENTEND, apprise pendant
        # l'annonce d'ouverture. Elle vaut mieux que celle prise sur le signal
        # propre de la synthèse, et c'est elle qu'on écrit au carnet.
        self.assistant_entendu: Optional[list] = None
        self._parlait = False
        # Le pipeline EN COURS, le temps d'une phrase. C'est par lui que la
        # phrase se rejoue apres une fausse alerte.
        self._pipeline = None
        self._dernier_assistant = ""

    # ==================================================================
    # Ce que l'écouteur emprunte aux moteurs
    # ==================================================================
    def _transcrire(self, audio) -> str:
        m = self.moteurs.get(mt.TRANSCRIPTION)
        return "" if m is None else (m.transcrire(audio) or "")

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
        self.micro = mi.Micro(self.ecouteur, self._deposer,
                              peripherique=peripherique,
                              sur_trame=self._surveiller,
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
        self.bargein.ouvrir_tour()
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
        self._parlait = il_parle

        if not il_parle and depuis > self.echo.garde_s and \
                not self.bargein.en_pause and self.bargein.ms_parole == 0:
            # Rien à surveiller : ni lecture en cours, ni traîne, ni parole
            # déjà commencée. On ne paie rien.
            self._fenetre_echo = []
            return

        self._fenetre_echo.append(trame)
        besoin = self._trames_fenetre_echo()
        if len(self._fenetre_echo) >= besoin:
            import numpy as np
            fenetre = np.concatenate(self._fenetre_echo)
            self._fenetre_echo = []
            self._verdict_echo = self.echo.est_nous(
                fenetre, depuis_la_fin_s=depuis)
            # ET QUI C'EST, dans la même fenêtre. On a déjà payé l'empreinte.
            self._droit_de_couper = self._droit_de_couper_de(fenetre)

        v = self.bargein.trame(self.ecouteur.parle, assistant_parle=il_parle,
                               nous=self._verdict_echo)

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
        if v.quoi in (bg.PAUSE, bg.COUPURE) and self._droit_de_couper is False:
            self.journal.info("🎙 %s IGNORÉ — cette voix n'a pas le droit "
                              "d'interrompre l'assistant", v.quoi)
            # ON REMET LE COMPTEUR À ZÉRO. Sans cela la parole continue de
            # s'accumuler et la coupure repart à la trame suivante : le veto
            # ne ferait que la retarder d'une image.
            self.bargein.ouvrir_tour()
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
            self.lecteur.arreter()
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

    def _droit_de_couper_de(self, fenetre) -> Optional[bool]:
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
        if emp is None or not self.suivi.voix:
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
        if qui == di.ASSISTANT:
            return False
        if scores[qui] < self.suivi.seuil_inconnu:
            # RIEN de connu ne ressemble, même de loin : c'est un inconnu, et
            # un inconnu ne coupe pas. Même seuil que la création d'une voix —
            # au-dessus, on raccroche à la plus proche et c'est son rôle qui
            # tranche (reconnaissance par CONTRASTE, § 4.2).
            return False
        return rl.peut_interrompre(self.roles.role(qui))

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

    def _rejouer(self) -> None:
        """Reprend la phrase interrompue DEPUIS SON DÉBUT.

        Reprendre au milieu d'un mot donnerait l'air d'avoir bafouillé, et
        celui qui a bougé sa chaise ne comprendrait pas ce qu'on lui répète.
        """
        p = self._pipeline
        if p is None:
            return
        try:
            if p.rejouer():
                self.journal.info("🔊 fausse alerte — on reprend la phrase "
                                  "depuis son début")
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔊 reprise : %s", e)

    def _deposer(self, segment: mi.Segment) -> None:
        """Appelé depuis le fil AUDIO. On dépose et l'on rend la main."""
        self._segments.put(segment)

    # -- le fil de travail : identifier, puis livrer ------------------------
    def _boucle(self) -> None:
        while not self._arret.is_set():
            try:
                segment = self._segments.get(timeout=0.2)
            except queue.Empty:
                continue
            if segment is None:
                return
            try:
                self._traiter(segment)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🎧 segment ignoré : %s", e)

    def _traiter(self, segment: mi.Segment) -> None:
        self._sur_segment(segment)
        if not segment.retenu or not segment.texte:
            return
        nom, provisoire, echo = self._qui(segment.audio)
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
            pourquoi = (self._pourquoi_inconnu(segment.audio)
                        if nom is None or provisoire else "")
            self.journal.info(
                "🗣 « %s » : %s n'a pas la parole — rien ne part.%s",
                segment.texte[:40], nom or "un inconnu", pourquoi)
            self._sur_rejet(f"🔇 {nom or 'une voix inconnue'} n'a pas la "
                            f"parole — rien n'est parti au modèle."
                            + (f"\n  {pourquoi.strip()}" if pourquoi else ""))
            return

        self.suivi.ouvrir_tour()
        self.bargein.ouvrir_tour()
        self._sur_phrase(Phrase(texte=segment.texte, locuteur=nom, role=role,
                                provisoire=provisoire,
                                ms_parole=segment.ms_parole,
                                audio=segment.audio))

    def _pourquoi_inconnu(self, audio) -> str:
        """De combien la meilleure voix connue a-t-elle manqué le seuil ?"""
        emp = self.moteurs.get(mt.EMPREINTE)
        if emp is None or not self.suivi.voix:
            return ""
        v = emp.empreinte(audio)
        if v is None:
            return "  (empreinte indisponible — segment trop court ?)"
        proches = sorted(((bg.similarite(v, ref), nom)
                          for nom, ref in self.suivi.voix.items()),
                         reverse=True)
        if not proches:
            return ""
        score, qui = proches[0]
        return (f"  Le plus proche est {qui} à {score:.2f}, et le seuil est à "
                f"{self.suivi.seuil:.2f}.")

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
                or self.moteurs.get(mt.EMPREINTE) is None
                or not self.suivi.voix):
            return (self.roles.autorite()
                    or (self.roles.voix()[0] if self.roles.voix() else None),
                    False, False)
        a = self.suivi.fenetre(audio)
        return a.nom, a.provisoire, a.echo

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
        textes = list(phrases)
        self._dernier_assistant = " ".join(textes)[-400:]
        pipeline = Pipeline(synthetiser=synthese.prononcer,
                            jouer=self.lecteur.jouer,
                            interruption=self.interruption,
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
        try:
            return pipeline.dire(textes)
        finally:
            self._pipeline = None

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
        entendu: list = []
        retirer = self.observer(entendu.append)
        try:
            motif = self.dire([phrase or PHRASE_ACCUEIL])
        finally:
            retirer()
        self._apprendre_de_ce_qu_on_entend(entendu, motif)
        return motif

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
