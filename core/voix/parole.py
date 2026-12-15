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
"""Le pipeline de synthèse ANTICIPÉE, et le drapeau d'interruption. § 4.2.

On synthétise la phrase suivante pendant qu'on lit la précédente. C'est ce qui
rend la parole fluide, et cela porte un contrat qui traverse tout le reste :

  1. **La file d'audio est BORNÉE.** Une avance trop grande tue la réactivité
     du barge-in : ce qui est déjà synthétisé sera dit, et couper n'annule pas
     ce qu'on a pris de l'avance. La profondeur est donc un réglage de
     RÉACTIVITÉ, pas de performance.
  2. **Un marqueur de début de phrase** permet de rejouer depuis le début après
     une pause réflexe. Sans lui, reprendre au milieu d'un mot donne l'air
     d'avoir bafouillé.
  3. **La lecture se fait en RAPPEL**, pas en écriture bloquante : le fil qui
     dit n'est pas le fil qui synthétise, et aucun des deux n'est le fil
     d'interface.
  4. **Le drapeau d'interruption appartient à la PORTE, pas au lecteur.**

Le quatrième est celui qui a coûté. Le lecteur audio faisait `interrupt.clear()`
en début de lecture — geste anodin, qui remet le drapeau à zéro. Une question
d'autorisation prononcée au milieu d'une salve d'appels d'outils EFFAÇAIT donc
le « coupure demandée » que la passerelle lisait juste après, et les appels
suivants s'exécutaient malgré le ⏹.

D'où la forme retenue ici : **le lever est permis à tous ; le baisser n'est
possible que par `ouvrir_tour()`.** Ce n'est pas une convention commentée, c'est
la seule méthode qui remette le drapeau à zéro, et elle porte un nom qui dit à
quel moment on a le droit de l'appeler.

Enfin : **toute parole du corps** — question d'autorisation et relance
comprises — **est prononcée AVEC surveillance du micro**, faute de quoi la
règle 5 du § 3.5 ne peut pas tenir. On ne coupe pas une question qu'on n'écoute
pas pendant qu'on la pose.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger("core.voix.parole")

# Deux phrases d'avance. Assez pour masquer la synthèse derrière la lecture,
# pas assez pour qu'un ⏹ laisse trois phrases dans le tuyau.
PROFONDEUR = 2


class Interruption:
    """Le drapeau d'arrêt, et QUI a le droit d'y toucher.

    Deux niveaux (§ 4.2) : la coupure de TOUR se lève à l'ouverture du tour
    suivant ; l'arrêt de SESSION ne se lève jamais.

    Il n'existe **aucune** méthode « baisser » : la seule façon de remettre le
    drapeau à zéro est d'ouvrir un nouveau tour. Un lecteur audio, une synthèse
    ou un module n'en ont donc pas le moyen — et le défaut où prononcer une
    phrase effaçait un ⏹ n'est plus exprimable.
    """

    def __init__(self, journal: Optional[logging.Logger] = None):
        self._verrou = threading.Lock()
        self._tour = ""
        self._session = ""
        self._numero = 0
        self.journal = journal or logger

    def lever(self, motif: str, definitif: bool = False) -> None:
        """Permis à tous : le ⏹, le barge-in, un module, la porte."""
        motif = motif or "interrompu"
        with self._verrou:
            if definitif:
                self._session = motif
            else:
                self._tour = motif
        self.journal.info("⏹ %s%s", motif, " (session)" if definitif else "")

    def ouvrir_tour(self) -> int:
        """**La seule façon de baisser le drapeau.** Rend le numéro du tour.

        L'arrêt de session résiste : on ne rouvre pas un tour après lui, et
        c'est ce qui empêche une phrase d'effacer un ordre d'arrêt.
        """
        with self._verrou:
            if self._session:
                return -1
            self._tour = ""
            self._numero += 1
            return self._numero

    def leve(self) -> str:
        """Le motif, ou "". L'arrêt de session prime."""
        with self._verrou:
            return self._session or self._tour

    def definitif(self) -> bool:
        with self._verrou:
            return bool(self._session)

    @property
    def tour(self) -> int:
        with self._verrou:
            return self._numero


@dataclass
class Morceau:
    """Une phrase synthétisée, prête à être dite."""
    texte: str
    audio: Any
    debut: bool = True        # le marqueur du § 4.2, point 2
    rang: int = 0


class Pipeline:
    """Synthétise en avance, lit en rappel, et s'arrête quand on le lui dit.

    `synthetiser(texte) -> audio` et `jouer(morceau) -> None` sont INJECTÉS :
    c'est ce qui permet d'éprouver le contrat sans charger un modèle de voix ni
    ouvrir une carte son.
    """

    def __init__(self, synthetiser: Callable[[str], Any],
                 jouer: Callable[[Morceau], None], *,
                 interruption: Optional[Interruption] = None,
                 profondeur: int = PROFONDEUR,
                 # La borne de la pause réflexe. Voir `_attendre_la_reprise` :
                 # elle ne sert qu'à ce qu'un oubli coûte un blanc plutôt que
                 # l'application. Trente secondes par défaut, la durée d'un
                 # tour de parole.
                 pause_max_s: float = 30.0,
                 surveiller_micro: Optional[Callable[[bool], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self._synthetiser = synthetiser
        self._jouer = jouer
        self.interruption = interruption or Interruption(journal)
        self.profondeur = max(1, int(profondeur))
        self.pause_max_s = max(1.0, float(pause_max_s))
        self._surveiller = surveiller_micro
        self.journal = journal or logger
        self._courant: Optional[Morceau] = None
        # Une reprise DEMANDÉE depuis un autre fil. Voir `rejouer` : elle se
        # pose ici et se consomme dans la boucle de lecture, jamais ailleurs.
        self._reprise = False
        # LA PAUSE RÉFLEXE. Voir `suspendre` — sans elle, « mettre en pause »
        # ne faisait que sauter une phrase.
        self._suspendu = threading.Event()
        self._verrou = threading.Lock()
        # CE QUI A ÉTÉ PRONONCÉ, ET CE QUI ATTEND ENCORE — § 3.2 du briefing du
        # tour découplé. Trois états par phrase VERSÉE : elle attend (l'atelier
        # l'a synthétisée, la lecture n'y est pas), elle se lit (`_courant`), ou
        # elle est lue. La vérité est ici et non dans `Bouche._dit`, qui retient
        # ce qui est parti à la synthèse — c'est-à-dire, sur une longue réponse,
        # plusieurs phrases d'avance sur ce que l'oreille a reçu.
        self._lues: list[str] = []
        self._attente: list[str] = []
        # LE VERROU DE COUPURE, LOCAL À UNE LECTURE. Voir `_arret_leve` : il
        # n'existe que parce que le tour peut désormais finir avant la voix.
        self._coupe = ""

    # ------------------------------------------------------------------
    def _arret_leve(self) -> str:
        """Le motif d'arrêt de CETTE lecture-ci. **Une fois coupée, coupée.**

        `Interruption.leve()` dit ce qu'il en est de la SESSION, et son drapeau
        de tour se baisse à l'ouverture du tour suivant — c'est sa seule façon
        de se baisser, et c'était jusqu'ici sans conséquence : tant que `tour()`
        attendait la voix, aucun tour ne pouvait s'ouvrir pendant une lecture.

        Le tour découplé rend cela possible. Un ⏹ coupe la lecture du tour 1 ;
        la phrase suivante part ; `ouvrir_tour()` baisse le drapeau ; et la
        boucle de lecture du tour 1, qui scrute toutes les cinquante
        millisecondes, repartirait là où on venait de l'arrêter. On retient
        donc le motif ICI, pour la durée de cette lecture — troisième invariant
        du § 3.1.

        Le verrou meurt avec la lecture : `dire()` le remet à zéro à l'entrée.
        Un verrou qui survivrait à son tour rendrait l'assistant définitivement
        muet après le premier ⏹.
        """
        if self._coupe:
            return self._coupe
        motif = self.interruption.leve()
        if motif:
            self._coupe = motif
        return motif

    def etat_de_lecture(self) -> tuple[list[str], str, list[str]]:
        """`(lues, en_cours, restantes)` — § 3.2. **Ne tient pas le verrou.**

        Trois listes disjointes, et c'est ce qui permet de dire « entendue
        jusqu'à … ; il reste N phrase(s) » sans compter deux fois.

        Une phrase coupée en plein milieu compte comme LUE : l'utilisateur l'a
        entendue, au moins en partie, et c'est bien jusque-là qu'il a suivi. La
        dire « en attente » ferait croire qu'il ne l'a pas reçue du tout.
        """
        with self._verrou:
            courant = self._courant
            return (list(self._lues),
                    getattr(courant, "texte", "") if courant else "",
                    list(self._attente))

    def dire(self, phrases: Iterable[str]) -> str:
        """Prononce une suite de phrases. Rend le motif d'arrêt, ou "".

        La synthèse court DEVANT la lecture, d'au plus `profondeur` phrases.
        La lecture s'arrête entre deux phrases dès que le drapeau est levé — et
        aussi *pendant* une phrase si le lecteur injecté le sait faire.
        """
        # UNE LECTURE NEUVE PART D'UN VERROU NEUF — voir `_arret_leve`. Et d'un
        # relevé neuf : les phrases de la lecture précédente ne sont pas celles
        # qu'on s'apprête à dire.
        with self._verrou:
            self._coupe = ""
            self._lues, self._attente = [], []
        motif = self._arret_leve()
        if motif:
            return motif

        fait = queue.Queue(maxsize=self.profondeur)
        panne: dict[str, BaseException] = {}
        FIN = object()

        def atelier():
            """Le fil de synthèse. Il court devant, jamais trop loin."""
            rang = 0
            try:
                for texte in phrases:
                    if self._arret_leve():
                        break
                    if not str(texte).strip():
                        continue
                    audio = self._synthetiser(texte)
                    if audio is None:
                        continue
                    rang += 1
                    # `put` BLOQUE quand la file est pleine : c'est là que la
                    # borne agit. Sans elle, tout serait synthétisé d'avance et
                    # un ⏹ ne couperait plus rien de ce qui reste à dire.
                    while True:
                        if self._arret_leve():
                            return
                        try:
                            fait.put(Morceau(texte, audio, True, rang),
                                     timeout=0.05)
                            break
                        except queue.Full:
                            continue
                    # ELLE ATTEND SON TOUR — et elle l'annonce APRÈS le `put`,
                    # pas avant : annoncée d'abord, une phrase qu'un ⏹ empêche
                    # d'entrer dans la file resterait inscrite comme « à dire »
                    # et le relevé promettrait une voix qui ne viendra pas.
                    with self._verrou:
                        self._attente.append(texte)
            except BaseException as e:                        # noqa: BLE001
                panne["e"] = e
            finally:
                try:
                    fait.put(FIN, timeout=1.0)
                except queue.Full:
                    pass

        fil = threading.Thread(target=atelier, daemon=True)
        fil.start()
        self._micro(True)
        try:
            while True:
                motif = self._arret_leve()
                if motif:
                    return motif
                try:
                    m = fait.get(timeout=0.05)
                except queue.Empty:
                    if not fil.is_alive() and fait.empty():
                        break
                    continue
                if m is FIN:
                    break
                # SUSPENDU, ON NE COMMENCE PAS NON PLUS. La pause se pose
                # pendant qu'un morceau se lit, mais elle doit tenir aussi
                # entre deux : sans cette garde, le morceau suivant partait
                # dans l'intervalle et la pause n'aurait duré qu'une phrase.
                motif = self._attendre_la_reprise()
                if motif:
                    return motif
                with self._verrou:
                    self._courant = m
                    self._reprise = False
                    # ELLE QUITTE L'ATTENTE AU MOMENT OÙ ELLE SE LIT, et pas
                    # avant : les deux gestes sont dans le même verrou pour
                    # qu'aucun relevé ne la voie nulle part, ni dans les deux.
                    if m.texte in self._attente:
                        self._attente.remove(m.texte)
                self._jouer(m)
                # LA REPRISE SE FAIT ICI, SUR CE FIL, et nulle part ailleurs :
                # c'est ce qui rend deux lectures simultanées impossibles. Voir
                # `rejouer` — une pause réflexe démentie par le silence rejoue
                # la phrase depuis son début plutôt que de la tronquer.
                while True:
                    motif = self._attendre_la_reprise()
                    if motif:
                        return motif
                    with self._verrou:
                        encore, self._reprise = self._reprise, False
                    if not encore or self._arret_leve():
                        break
                    self._jouer(m)
                # DITE. Une seule fois, après la boucle de reprise : une phrase
                # rejouée n'a pas été entendue deux fois, elle a été entendue
                # une fois — correctement.
                with self._verrou:
                    self._lues.append(m.texte)
                    self._courant = None
        finally:
            self._micro(False)
            with self._verrou:
                # COUPÉE EN PLEIN MILIEU, ELLE RESTE ENTENDUE. C'est jusque-là
                # que l'utilisateur a suivi ; la reverser à l'attente ferait
                # croire qu'il ne l'a pas reçue du tout, et le § 3.3 lui dirait
                # « tu n'as pas encore entendu » une phrase qu'il a entendue.
                if self._courant is not None:
                    self._lues.append(self._courant.texte)
                self._courant = None
            # On draine, sinon l'atelier reste bloqué sur un `put` plein et le
            # fil ne meurt jamais.
            while not fait.empty():
                try:
                    fait.get_nowait()
                except queue.Empty:
                    break
            fil.join(2.0)

        if "e" in panne:
            self.journal.warning("🔊 la synthèse a échoué : %s", panne["e"])
        return self._arret_leve()

    def jeter(self, motif: str) -> None:
        """JETER CETTE LECTURE-CI, **sans toucher au drapeau d'interruption.**

        C'est le dernier palier de l'échelle du § 6.2, et il demandait une
        chose qui n'existait pas : arrêter la voix sans arrêter le modèle.

        Jusqu'ici, la seule façon d'arrêter une lecture était de lever
        `Interruption` — le drapeau du TOUR. Or le § 6.2 point 8 sépare
        explicitement les trois décisions : ce que fait la voix, ce que devient
        le modèle, et ce qu'on lui dit. Jeter la lecture n'interrompt pas un
        agent qui a fini de générer, et cela n'interrompt pas non plus un outil
        à effet déjà parti. Lever le drapeau ferait les trois d'un coup.

        Le verrou de coupure LOCAL à la lecture existait déjà pour une autre
        raison — qu'un ⏹ du tour 1 ne soit pas effacé par l'ouverture du tour 2
        (voir `_arret_leve`). C'est exactement le bon outil : on le pose ici
        directement, et cette lecture-ci s'arrête, celle-là seule.

        **La phrase en cours, elle, ne s'arrête pas d'elle-même** : la boucle
        de lecture est dans `_jouer(m)`, qui bloque. C'est à l'appelant
        d'appeler aussi `Lecteur.arreter()` — « sans attendre la fin de la
        phrase ». Ici on jette ce qui RESTE.
        """
        with self._verrou:
            if not self._coupe:
                self._coupe = motif or "lecture jetée"
        self.journal.info("🔊 lecture jetée — %s", motif)
        # ON SORT DE LA PAUSE. Une lecture jetée pendant qu'elle est tue
        # attendrait sinon une reprise qui ne viendra jamais : `_arret_leve`
        # est consulté dans l'attente, mais laisser le drapeau de suspension
        # posé derrière soi est une dette qu'on paie ailleurs.
        self._suspendu.clear()

    def suspendre(self) -> None:
        """LA PAUSE RÉFLEXE — la vraie. La lecture s'arrête et ATTEND.

        Elle ne s'arrêtait pas. `arreter()` coupe le morceau en cours, puis la
        boucle de lecture enchaînait sur le suivant : la « pause » ne faisait
        que sauter une phrase, et l'assistant continuait de parler.

        Ce n'était pas qu'un défaut de confort, c'est ce qui rendait le
        barge-in inutilisable pendant qu'on parle. La synthèse repartant
        aussitôt, le micro restait sur un MÉLANGE des deux voix ; l'empreinte
        n'y tranche rien, donc `est_nous` rendait un doute, donc le compteur de
        la coupure FERME — qui n'avance que sur une parole établie comme n'étant
        pas la nôtre — n'avançait jamais. Il fallait que l'utilisateur SE TAISE
        pour que la fenêtre redevienne propre et que la coupure parte enfin.
        Relevé en séance : « ça oblige l'utilisateur à parler durant le TTS ».

        Une vraie pause retire notre voix du mélange. La fenêtre suivante ne
        porte plus que celui qui coupe, on le reconnaît, et la coupure ferme
        part pendant qu'il parle — ce qui est le seul moment où elle sert.

        **La synthèse, elle, continue en fond** : l'atelier garde son avance,
        et seule la LECTURE attend. C'est ce qui permet de reprendre sans
        délai — ou de rejouer la phrase depuis son début si l'alerte était
        fausse.
        """
        self._suspendu.set()

    def reprendre(self) -> None:
        """L'alerte est levée : la lecture repart."""
        self._suspendu.clear()

    @property
    def suspendu(self) -> bool:
        return self._suspendu.is_set()

    def _attendre_la_reprise(self) -> str:
        """Bloque tant que la pause tient. Rend le motif d'arrêt, ou "".

        Le drapeau d'interruption est consulté PENDANT l'attente : une coupure
        ferme, ou un ⏹, doit sortir d'une pause aussi bien que d'une lecture.

        **ET L'ATTENTE EST BORNÉE.** Une pause réflexe est par nature
        temporaire : elle se lève sur le silence de celui qui coupait, ou sur
        la coupure ferme. Mais elle se lève par un AUTRE fil, et un fil qui
        oublie de la lever gèle celui-ci pour toujours — donc le tour, donc la
        conversation. Ça s'est produit : une remise à zéro du barge-in effaçait
        le souvenir de la pause sans lever la suspension, et l'assistant se
        taisait pour le reste de la session.

        La cause a été traitée chez l'appelant. La borne, elle, garantit que la
        prochaine cause — car il y en aura une — coûtera un blanc et non une
        application morte. On ne se tait jamais plus longtemps qu'un tour de
        parole : `pause_max_s` vaut `segment_max_ms`, qu'on connaît déjà.
        """
        debut = time.monotonic()
        while self._suspendu.is_set():
            motif = self._arret_leve()
            if motif:
                return motif
            if time.monotonic() - debut >= self.pause_max_s:
                self.journal.warning(
                    "🔊 la pause dure depuis %.0f s sans que personne la lève "
                    "— on reprend la lecture", self.pause_max_s)
                self._suspendu.clear()
                break
            time.sleep(0.02)
        return ""

    def rejouer(self) -> bool:
        """DEMANDE la reprise de la phrase courante depuis son début.

        C'est à quoi sert le marqueur : reprendre au milieu d'un mot donnerait
        l'air d'avoir bafouillé, et l'utilisateur qui a bougé sa chaise ne
        comprendrait pas ce qu'on lui répète.

        **ELLE NE JOUE PAS ELLE-MÊME, ET C'EST TOUT L'OBJET DE CETTE VERSION.**

        Elle appelait `jouer()` sur le fil de SON appelant — le fil audio, qui
        surveille le barge-in — pendant que la boucle de lecture, sur le sien,
        continuait d'appeler `jouer()` pour la suite. `Lecteur.jouer` ouvre un
        flux `sounddevice` par appel : deux flux s'ouvraient donc en même
        temps, et l'assistant se lisait par-dessus lui-même. Le micro entendait
        deux voix superposées — c'est-à-dire le signal même du barge-in — et
        coupait.

        Le défaut dormait tant que les fausses alertes étaient rares. Rendre la
        pause réflexe plus sensible l'a réveillé : plus de pauses, donc plus de
        reprises, donc plus d'occasions de jouer à deux.

        LA LECTURE APPARTIENT À UN SEUL FIL. On pose un drapeau, et la boucle
        de `dire` rejoue le morceau qu'elle vient de lire.
        """
        with self._verrou:
            if self._courant is None:
                return False
            self._reprise = True
            return True

    def _micro(self, ecoute: bool) -> None:
        """Toute parole du corps est prononcée AVEC surveillance du micro.

        Sinon on ne peut pas couper une question pendant qu'on la pose, et la
        règle 5 du § 3.5 ne tient pas.
        """
        if self._surveiller is None:
            return
        try:
            self._surveiller(ecoute)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔊 surveillance du micro : %s", e)


__all__ = ["Pipeline", "Interruption", "Morceau", "PROFONDEUR"]
