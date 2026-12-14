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

from core import peripheriques as per
from core import reactivite as rea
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
        # UN APPAREIL, OU DE QUOI LE RETROUVER — et la seconde forme est celle
        # qui compte. Voir `sortie` : le lecteur naît au démarrage de la
        # session et vivait avec l'appareil de cet instant-là.
        self.peripherique = peripherique
        self._interrompu = interrompu or (lambda: "")
        # De quoi retrouver l'appareil s'il s'en va en cours de séance. Créée
        # au premier échec seulement : tant que tout va bien, elle n'existe pas.
        self._reprise: Optional[per.Reprise] = None
        self._horloge = horloge
        self.journal = journal or logger
        self._arret = threading.Event()
        # UN SEUL FLUX AUDIO OUVERT À LA FOIS. Voir `jouer` : sans lui, deux
        # appelants ouvrent deux `OutputStream` et l'assistant se superpose à
        # lui-même — ce que le micro entend comme deux voix, donc comme un
        # barge-in.
        self._verrou_flux = threading.Lock()
        self._parle = False
        self._fin_a = 0.0
        self._flux = None
        # LE NIVEAU, ET IL N'EXISTAIT PAS — § 6.3 du tour découplé, en toutes
        # lettres : « la baisse de volume n'existe pas ». Seul le palier pause
        # était codé, c'est-à-dire tout ou rien.
        #
        # Il se pose depuis un AUTRE fil que celui qui joue — le rappel de
        # capture, quand une collision commence — et se lit dans le rappel
        # audio. Un flottant lu et écrit sans verrou : en Python c'est
        # atomique, et un verrou sur le fil audio du pilote se paierait en
        # craquements.
        self._gain = 1.0

    # -- le niveau -----------------------------------------------------------
    @property
    def gain(self) -> float:
        return self._gain

    def attenuer(self, gain: float) -> None:
        """Baisse la voix SANS l'arrêter — l'échelle d'interruption, palier 1.

        Elle prend effet au milieu d'une phrase, et c'est tout son intérêt :
        dès la collision, pas à la phrase suivante. Un niveau hors de [0, 1]
        est ramené dans l'intervalle plutôt qu'appliqué — au-dessus de 1 on
        sature, en dessous de 0 on inverse la phase, et aucun des deux n'est
        ce qu'on demandait.
        """
        try:
            g = float(gain)
        except (TypeError, ValueError):
            return
        self._gain = min(1.0, max(0.0, g))

    def _appliquer(self, bout):
        """Le niveau, appliqué à une bouchée. **Sur le fil audio du pilote.**

        À plein, on rend le tableau TEL QUEL : une multiplication par 1,0 sur
        chaque bouchée de chaque phrase, pour rien, sur le fil où tout ce
        qu'on ajoute se paie en craquements.
        """
        g = self._gain
        return bout if g >= 1.0 else bout * g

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

        **UN SEUL FLUX À LA FOIS, ET C'EST GARANTI ICI**, au dernier endroit
        où la garantie peut être tenue. Chaque appel ouvre son propre
        `OutputStream` : deux appels concurrents ouvrent deux flux, et
        l'assistant se lit par-dessus lui-même. Constaté en séance, par la
        reprise après fausse alerte qui jouait depuis le fil audio pendant que
        la boucle de lecture jouait depuis le sien.

        La cause a été traitée chez l'appelant — `Pipeline.rejouer` ne joue
        plus — mais la garantie appartient à ce niveau-ci : plus haut, elle
        dépend de la discipline de chacun, et il a suffi d'un appelant pour la
        perdre. Ici, elle ne peut plus se perdre.

        Le second appelant ATTEND, il n'est pas refusé : `arreter()` reste
        libre pendant ce temps, donc la phrase en cours se coupe normalement et
        celui qui attend démarre juste après.
        """
        audio = getattr(morceau, "audio", morceau)
        if audio is None or len(audio) == 0:
            return
        with self._verrou_flux:
            self._jouer_seul(audio)

    def _jouer_seul(self, audio) -> None:
        self._arret.clear()
        self._parle = True
        # LE PREMIER SON DU TOUR SE DATE ICI, au dernier endroit où il est
        # vrai — § 6 de `docs/briefing_envoi_speculatif.md`. Entre l'appel qui
        # demande une phrase et l'échantillon qui sort, il y a la synthèse :
        # dater plus haut mesurerait le modèle et pas l'attente. Observation
        # pure, et le chronomètre ignore un son prononcé hors tour.
        rea.chrono().premier_son()
        try:
            self._ecrire(audio)
        except Exception as e:                                # noqa: BLE001
            # Une panne de carte son ne doit pas arrêter le tour : on le DIT et
            # la réponse reste lisible à l'écran.
            self.journal.warning("🔊 lecture impossible : %s", e)
        finally:
            self._parle = False
            self._fin_a = self._horloge()

    @property
    def sortie(self):
        """L'appareil à ouvrir MAINTENANT, et non celui d'il y a une heure.

        `peripherique` peut être un index ou UNE FONCTION qui le rend. La
        seconde forme existe parce que le lecteur naît au démarrage de la
        session et vit jusqu'à son arrêt : l'index résolu à sa construction
        était figé là, et changer la sortie dans l'onglet Périphériques ne
        touchait plus rien.

        Constaté en séance : le casque est choisi, le bouton d'essai joue bien
        dedans — il résout le nom À CHAQUE APPUI — et la synthèse continue de
        sortir ailleurs. Le seul endroit qui disait vrai était, une fois de
        plus, celui qui servait à vérifier.

        Résoudre coûte un dixième de milliseconde, mesuré ; on le paie par
        morceau, ce qui est gratuit devant une phrase qui dure des secondes.

        `None` reste `None` : « le système décide », et surtout pas « le
        premier appareil venu ».
        """
        cible = self.peripherique
        if not callable(cible):
            return cible
        try:
            return cible()
        except Exception as e:                                # noqa: BLE001
            # On ne se tait pas parce qu'un réglage est illisible : on retombe
            # sur la sortie du système, qui vaut mieux que le silence.
            self.journal.warning("🔊 sortie introuvable (%s) — on prend celle "
                                 "du système", e)
            return None

    def _ouvrir(self, sd, rappel, fini):
        """Le flux, sur l'appareil choisi — ou sur celui du système, en le DISANT.

        Deux appareils sur quatre REFUSENT de s'ouvrir à 16 kHz mono, et ils le
        disent franchement : WASAPI rend « Invalid sample rate », WDM-KS rend
        « Invalid device ». Se taire là-dessus ferait chercher la panne dans la
        synthèse — c'est-à-dire partout sauf à l'endroit qui a refusé.

        On retombe alors sur la sortie du système, qui joue : mieux vaut
        entendre l'assistant dans le mauvais haut-parleur, et savoir pourquoi,
        que ne rien entendre du tout.
        """
        cible = self.sortie
        # EN REPLI, on regarde de soi-même si l'appareil est revenu. Sans cela
        # rien ne le ferait : la sortie du système s'ouvre toujours, donc plus
        # aucune exception ne survient, et le casque rallumé resterait ignoré
        # jusqu'à la fin de la séance. C'était le cœur de la panne.
        if cible is None and self._reprise is not None                 and self._reprise.degradee() and self._reprise.retrouver():
            cible = self.sortie
        try:
            flux = sd.OutputStream(samplerate=mt.SR, channels=1,
                                   dtype="float32", device=cible,
                                   callback=rappel, finished_callback=fini)
        except Exception as e:                                # noqa: BLE001
            if cible is None:
                raise
            return self._reprendre(sd, cible, e, rappel, fini)
        if self._reprise is not None:
            self._reprise.reussite()
        return flux

    def _reprendre(self, sd, cible, erreur, rappel, fini):
        """L'appareil a refusé : est-il PARTI, ou refuse-t-il cette fréquence ?

        La distinction décide de tout. Un refus de format se répète à
        l'identique et la sortie du système fera l'affaire. Une DISPARITION —
        casque sans fil qui s'éteint, dongle retiré — ne se répare que par une
        réinitialisation de PortAudio, qui fige son énumération au lancement :
        sans elle, l'appareil rebranché reste invisible jusqu'à ce qu'on relance
        toute la séance. C'est ce qui s'est produit en usage réel.

        On est ici sans aucun flux ouvert, donc c'est le seul endroit où la
        réinitialisation est sûre.
        """
        nom = self._nom_seul(sd, cible)
        if self._reprise is None or self._reprise.nom != nom:
            self._reprise = per.Reprise(nom, per.SORTIE, journal=self.journal)
        if self._reprise.echec(erreur):
            # Les index ont changé : on RÉSOUT à nouveau, on ne réutilise pas
            # celui d'avant — c'est précisément ce qui ne marchait plus.
            try:
                return sd.OutputStream(samplerate=mt.SR, channels=1,
                                       dtype="float32", device=self.sortie,
                                       callback=rappel, finished_callback=fini)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🎧 « %s » retrouvé mais toujours "
                                     "inutilisable (%s)", nom, e)
        return sd.OutputStream(samplerate=mt.SR, channels=1,
                               dtype="float32", device=None,
                               callback=rappel, finished_callback=fini)

    @staticmethod
    def _nom_seul(sd, index) -> str:
        """Le nom NU de l'appareil — c'est lui qu'on cherchera après coup."""
        try:
            return str(sd.query_devices(index).get("name", "")).strip()
        except Exception:                                     # noqa: BLE001
            return ""

    @staticmethod
    def _nommer(sd, index) -> str:
        """« Haut-parleurs (…) · Windows DirectSound » — l'API COMPTE ici."""
        try:
            a = sd.query_devices(index)
            api = sd.query_hostapis(a["hostapi"])["name"]
            return f"« {a['name']} · {api} »"
        except Exception:                                     # noqa: BLE001
            return f"n° {index}"

    def _ecrire(self, audio) -> None:
        """Joue le signal par un flux À RAPPEL, et vérifie qu'il a joué.

        **L'ÉCRITURE BLOQUANTE NE MARCHE QUE SUR UNE API SUR QUATRE**, et c'est
        la découverte qui a coûté trois séances. Mesuré sur le poste, une
        seconde de son :

            MME .............. write() 1.06 s → joue
            DirectSound ...... write() 0.06 s → N'A RIEN JOUÉ
            WASAPI ........... refuse d'ouvrir à 16 kHz
            WDM-KS ........... « Blocking API not supported yet »

        DirectSound accepte les échantillons, rend la main aussitôt, ferme, et
        **jette tout** — sans erreur, sans avertissement, sans un octet de son.
        Or le même haut-parleur porte son nom COMPLET sous DirectSound et un
        nom tronqué à 31 caractères sous MME : choisir son casque dans la
        liste, c'était choisir la seule API qui ne joue pas. Tant qu'on laissait
        le réglage vide, la sortie du système — MME — jouait, et l'on croyait
        que le choix d'un appareil était sans effet. C'était l'inverse : le
        choix était pris, et il menait au silence.

        Le rappel, lui, joue partout où le flux s'ouvre — c'est ce que fait
        `sd.play`, et c'est pourquoi le bouton d'essai a toujours marché.

        LA COUPURE RESTE, et elle est même plus fine : le rappel rend la main
        toutes les quelques millisecondes, là où l'on regardait le drapeau
        toutes les 40 ms. On l'ARME depuis ce fil-ci plutôt que de consulter le
        drapeau dans le rappel : celui-ci tourne sur le fil audio du pilote, où
        tout ce qu'on ajoute se paie en craquements.
        """
        import numpy as np
        import sounddevice as sd

        signal = np.asarray(audio, dtype="float32").reshape(-1)
        duree = len(signal) / float(mt.SR)
        pose = {"i": 0}
        fini = threading.Event()

        def rappel(sortie, trames, _temps, _statut):
            # LE FIL AUDIO DU PILOTE. On y fait le strict minimum : une lecture
            # d'événement et une copie. Voir le commentaire de `_chauffer` dans
            # la fenêtre — du Python qui traîne ici, et le pilote jette l'entrée.
            if self._arret.is_set():
                raise sd.CallbackAbort
            i = pose["i"]
            bout = signal[i:i + trames]
            n = len(bout)
            # LE NIVEAU S'APPLIQUE ICI, et nulle part ailleurs : c'est le seul
            # endroit où une baisse se fait entendre AU MILIEU d'une phrase.
            # Posée plus haut, elle ne prendrait qu'à la phrase suivante —
            # c'est-à-dire trop tard pour une collision.
            sortie[:n, 0] = self._appliquer(bout)
            pose["i"] = i + n
            if n < trames:
                sortie[n:, 0] = 0.0
                raise sd.CallbackStop

        flux = self._ouvrir(sd, rappel, fini.set)
        self._flux = flux
        debut = self._horloge()
        flux.start()
        try:
            # ON SCRUTE ICI, PAS DANS LE RAPPEL. Le pas est celui d'une bouchée
            # d'autrefois : c'est lui qui décide en combien de temps un ⏹ se
            # fait sentir.
            while not fini.wait(BOUCHEE_MS / 1000.0):
                motif = self._interrompu()
                if motif:
                    # ON DIT LEQUEL DES DEUX. « lecture coupée » tout court ne
                    # permet pas de distinguer un barge-in d'un ⏹, ni de
                    # savoir qu'on s'est coupé soi-même — et c'est justement
                    # ce qu'il fallait savoir.
                    reste = max(0.0, duree - (self._horloge() - debut))
                    self.journal.info(
                        "🔊 lecture coupée à %.1f s de la fin (%s)", reste,
                        motif)
                    self._arret.set()
                    fini.wait(1.0)
                    return
                if self._arret.is_set():
                    fini.wait(1.0)
                    return
        finally:
            joue = self._horloge() - debut
            self._flux = None
            try:
                flux.stop()
                flux.close()
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🔊 fermeture du flux : %s", e)
            # ET L'ON VÉRIFIE QU'IL A JOUÉ. C'est tout ce qui manquait pour que
            # la panne se nomme au lieu de se chercher : un appareil qui rend
            # la main en un dixième de seconde pour trois secondes de parole
            # n'a pas parlé, et il n'existe aucune raison légitime à cela. Le
            # silence, lui, ne se remarque pas — on l'attribue à la synthèse.
            if (duree > 0.3 and joue < duree * 0.5
                    and not self._arret.is_set() and not self._interrompu()):
                self.journal.warning(
                    "🔊 %s a rendu la main en %.2f s pour %.1f s de son — il "
                    "n'a PAS joué. Choisis le même appareil sous une autre API "
                    "dans l'onglet Périphériques.",
                    self._nommer(sd, self.sortie), joue, duree)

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
