#!/usr/bin/env python3
"""Le LECTEUR — prononcer, et se taire à l'instant où on le demande. § 4.2.

C'est le `jouer(morceau)` que `Pipeline` réclame. Tout son propos tient dans
une contrainte : **s'arrêter au milieu d'une phrase.**

Jouer un signal d'un bloc — `sd.play()` puis `sd.wait()` — rend la coupure
impossible : l'utilisateur parle, l'assistant continue sa phrase jusqu'au bout,
et le barge-in ne coupe qu'à la phrase suivante. On écrit donc par petits
morceaux, en regardant le drapeau entre chacun. C'est plus de code pour un
résultat qu'on n'entend pas — sauf le jour où l'on veut couper la parole à une
machine, c'est-à-dire tout le temps.

Et il tient deux choses dont le filtrage d'écho a besoin, et que lui seul
sait : **est-ce qu'on parle en ce moment**, et **quand a-t-on fini**. La traîne
de réverbération dure au-delà du dernier échantillon ; sans cette date, on
prendrait son propre écho pour l'utilisateur juste après s'être tu.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.lecteur")

# La taille d'un morceau écrit d'un coup. C'est elle qui décide en combien de
# temps une coupure se fait entendre : trop long, on continue de parler après
# le ⏹ ; trop court, on réveille le fil audio pour rien.
BOUCHEE_MS = 40


class Lecteur:
    """Prononce un signal, et s'interrompt."""

    def __init__(self, *, peripherique=None,
                 interrompu: Optional[Callable[[], str]] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.peripherique = peripherique
        self._interrompu = interrompu or (lambda: "")
        self._horloge = horloge
        self.journal = journal or logger
        self._arret = threading.Event()
        self._parle = False
        self._fin_a = 0.0
        self._flux = None

    # -- ce que le filtrage d'écho a besoin de savoir -----------------------
    @property
    def parle(self) -> bool:
        return self._parle

    @property
    def depuis_la_fin_s(self) -> float:
        """Le temps écoulé depuis le dernier échantillon prononcé.

        Très grand quand on n'a jamais parlé : le garde d'écho compare cette
        valeur à un délai, et rendre zéro ferait suspecter d'écho une
        application qui n'a pas encore ouvert la bouche.
        """
        if self._parle:
            return 0.0
        return 1e9 if not self._fin_a else self._horloge() - self._fin_a

    # -- jouer ---------------------------------------------------------------
    def jouer(self, morceau: Any) -> None:
        """Prononce `morceau.audio`. **Bloque le fil APPELANT**, jamais Tk.

        `Pipeline` l'appelle depuis son propre fil ; c'est ce qui permet à la
        synthèse de courir devant pendant que la lecture avance.
        """
        audio = getattr(morceau, "audio", morceau)
        if audio is None or len(audio) == 0:
            return
        self._arret.clear()
        self._parle = True
        try:
            self._ecrire(audio)
        except Exception as e:                                # noqa: BLE001
            # Une panne de carte son ne doit pas arrêter le tour : on le DIT et
            # la réponse reste lisible à l'écran.
            self.journal.warning("🔊 lecture impossible : %s", e)
        finally:
            self._parle = False
            self._fin_a = self._horloge()

    def _ecrire(self, audio) -> None:
        import numpy as np
        import sounddevice as sd

        signal = np.asarray(audio, dtype="float32").reshape(-1)
        bouchee = max(1, BOUCHEE_MS * mt.SR // 1000)
        flux = sd.OutputStream(samplerate=mt.SR, channels=1, dtype="float32",
                               device=self.peripherique)
        self._flux = flux
        flux.start()
        try:
            for debut in range(0, len(signal), bouchee):
                # LE POINT DU FICHIER : on regarde le drapeau ENTRE deux
                # bouchées. Jouer d'un bloc rendrait la coupure impossible
                # avant la fin de la phrase.
                motif = self._interrompu()
                if self._arret.is_set() or motif:
                    # ON DIT LEQUEL DES DEUX. « lecture coupée » tout court ne
                    # permet pas de distinguer un barge-in d'un ⏹, ni de
                    # savoir qu'on s'est coupé soi-même — et c'est justement
                    # ce qu'il fallait savoir.
                    reste = (len(signal) - debut) / float(mt.SR)
                    self.journal.info(
                        "🔊 lecture coupée à %.1f s de la fin (%s)", reste,
                        motif or "arrêt demandé par le barge-in")
                    break
                flux.write(signal[debut:debut + bouchee])
        finally:
            self._flux = None
            try:
                flux.stop()
                flux.close()
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🔊 fermeture du flux : %s", e)

    def arreter(self) -> None:
        """Coupe la phrase en cours. Sans effet si l'on ne parlait pas."""
        self._arret.set()


class LecteurMuet(Lecteur):
    """Ne prononce rien, et le sait.

    Sert au réglage « synthèse muette » et aux bancs. Il n'est PAS un lecteur
    qui échoue : `parle` et `depuis_la_fin_s` restent justes, donc le garde
    d'écho continue de se comporter comme en séance.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.dits: list = []

    def _ecrire(self, audio) -> None:
        self.dits.append(len(audio))
        # On simule la durée, sinon un banc de barge-in ne mesurerait rien et
        # la pause réflexe paraîtrait instantanée.
        duree = len(audio) / float(mt.SR)
        fin = self._horloge() + duree
        while self._horloge() < fin:
            if self._arret.is_set() or self._interrompu():
                return
            time.sleep(0.005)


__all__ = ["Lecteur", "LecteurMuet", "BOUCHEE_MS"]
