#!/usr/bin/env python3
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
                 surveiller_micro: Optional[Callable[[bool], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self._synthetiser = synthetiser
        self._jouer = jouer
        self.interruption = interruption or Interruption(journal)
        self.profondeur = max(1, int(profondeur))
        self._surveiller = surveiller_micro
        self.journal = journal or logger
        self._courant: Optional[Morceau] = None
        self._verrou = threading.Lock()

    # ------------------------------------------------------------------
    def dire(self, phrases: Iterable[str]) -> str:
        """Prononce une suite de phrases. Rend le motif d'arrêt, ou "".

        La synthèse court DEVANT la lecture, d'au plus `profondeur` phrases.
        La lecture s'arrête entre deux phrases dès que le drapeau est levé — et
        aussi *pendant* une phrase si le lecteur injecté le sait faire.
        """
        motif = self.interruption.leve()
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
                    if self.interruption.leve():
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
                        if self.interruption.leve():
                            return
                        try:
                            fait.put(Morceau(texte, audio, True, rang),
                                     timeout=0.05)
                            break
                        except queue.Full:
                            continue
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
                motif = self.interruption.leve()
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
                with self._verrou:
                    self._courant = m
                self._jouer(m)
        finally:
            self._micro(False)
            with self._verrou:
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
        return self.interruption.leve()

    def rejouer(self) -> bool:
        """Rejoue la phrase courante DEPUIS LE DÉBUT — après une pause réflexe.

        C'est à quoi sert le marqueur : reprendre au milieu d'un mot donnerait
        l'air d'avoir bafouillé, et l'utilisateur qui a bougé sa chaise ne
        comprendrait pas ce qu'on lui répète.
        """
        with self._verrou:
            m = self._courant
        if m is None:
            return False
        self._jouer(Morceau(m.texte, m.audio, True, m.rang))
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
