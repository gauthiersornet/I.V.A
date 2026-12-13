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
"""ENRÔLER UNE VOIX — et n'en garder que le VECTEUR. § 4.2.

C'est la promesse la plus forte de cette couche, et la plus facile à trahir
sans le vouloir : **l'audio d'enrôlement ne touche jamais le disque.** On
enregistre quelques secondes, on en calcule un vecteur, on écrit le vecteur, et
le son est oublié. Ce qui est dans le carnet ne permet pas de réentendre la
voix de quelqu'un.

La tentation est réelle et raisonnable — garder le `.wav` permettrait de
recalculer l'empreinte le jour où l'on change de modèle. Mais quelqu'un qui
accepte d'être reconnu n'accepte pas d'être enregistré, et un dossier de voix
sur un poste de soin ne se justifie devant personne. On préfère refaire
l'enrôlement.

**La logique est ici, sans écran** : accumuler, savoir quand on en a assez,
calculer, et se PURGER. Ce qui reste à la fenêtre est de montrer un compteur et
un bouton.

Trois secondes au minimum, et ce n'est pas la demi-seconde de l'identification :
reconnaître demande peu, apprendre demande plus. Une empreinte calculée sur un
« bonjour » reconnaîtrait la moitié du service.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional, Sequence

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.enrolement")

# Assez pour que l'empreinte soit stable, assez court pour qu'on accepte de le
# faire. En deçà, on apprend surtout le bruit de la pièce.
MINIMUM_S = 3.0
CONSEILLE_S = 6.0
MAXIMUM_S = 20.0

# LA FENÊTRE SUR LAQUELLE ON MESURE LA GÉNÉROSITÉ. Une seconde, et non la
# demi-seconde qui est le MINIMUM absolu de l'empreinte : à ce plancher-là elle
# n'est pas fausse, elle est instable, et mesurer la stabilité d'une voix sur
# des fenêtres instables ne mesure que l'instabilité de l'outil.
#
# Une seconde est aussi l'ordre de grandeur de ce que le système juge vraiment
# — la fenêtre du barge-in, les zones exclusives d'un segment. On mesure donc
# ce qui sert.
FENETRE_GENEROSITE_S = 1.0

# Sous cette part de l'énergie MÉDIANE de l'énoncé, une fenêtre est du souffle
# ou du silence, pas de la parole. Relatif à l'énoncé lui-même : un seuil en
# décibels ne voudrait rien dire d'un micro à l'autre.
PART_ENERGIE_PAROLE = 0.35


class Enrolement:
    """Un enrôlement en cours. **Rien ne va sur le disque.**"""

    def __init__(self, nom: str, empreinteur, *,
                 minimum_s: float = MINIMUM_S, maximum_s: float = MAXIMUM_S,
                 journal: Optional[logging.Logger] = None):
        self.nom = str(nom or "").strip()
        self._empreinteur = empreinteur
        self.minimum_s = float(minimum_s)
        self.maximum_s = float(maximum_s)
        self.journal = journal or logger
        self._morceaux: list = []
        self._echantillons = 0
        self._verrou = threading.Lock()
        self._fini = False
        # Ce que cette voix délivre contre sa propre référence — mesuré à la
        # conclusion, et c'est l'échelle sur laquelle se place la barre de
        # l'inconnu. Zéro tant qu'on n'a pas conclu.
        self.generosite_mesuree = 0.0

    # -- accumuler -----------------------------------------------------------
    def ajouter(self, trame) -> float:
        """Une trame de plus. Rend la durée accumulée, en secondes.

        Au-delà du maximum, on cesse d'accumuler plutôt que de grossir sans
        fin : un enrôlement qu'on oublie ouvert finirait par tenir la mémoire
        d'une réunion entière.
        """
        if self._fini or trame is None or len(trame) == 0:
            return self.duree_s
        with self._verrou:
            if self._echantillons >= self.maximum_s * mt.SR:
                return self.duree_s
            self._morceaux.append(trame)
            self._echantillons += len(trame)
            return self._echantillons / float(mt.SR)

    @property
    def duree_s(self) -> float:
        return self._echantillons / float(mt.SR)

    @property
    def assez(self) -> bool:
        return self.duree_s >= self.minimum_s

    @property
    def conseille(self) -> bool:
        return self.duree_s >= CONSEILLE_S

    def etat(self) -> str:
        """Ce que la fenêtre affiche. Il dit quoi FAIRE, pas où l'on en est."""
        if not self.assez:
            manque = self.minimum_s - self.duree_s
            return f"parle encore {manque:.0f} s…"
        if not self.conseille:
            return (f"{self.duree_s:.0f} s — c'est assez, quelques secondes de "
                    "plus rendront la reconnaissance plus sûre")
        return f"{self.duree_s:.0f} s — c'est bon"

    # -- conclure ------------------------------------------------------------
    def generosite(self, audio, reference) -> float:
        """Ce que cette voix DÉLIVRE réellement contre sa propre référence.

        **La quantité qui manquait, et elle se mesure gratuitement ici.**

        On comparait un score mesuré à une constante en supposant qu'une voix
        authentique tende vers 1. C'est faux : sur ce type d'empreinte et à
        travers une vraie chaîne de capture, une voix contre sa propre
        référence vit plutôt entre 0,5 et 0,75. Une barre calculée « à
        mi-chemin de 1 » était donc placée sur une échelle imaginaire — et
        c'est ce qui la rendait inatteignable.

        Le duel entre deux voix y échappait : il compare deux mesures sur le
        MÊME extrait, et le bruit commun s'annule. Le duel contre l'inconnu,
        lui, compare une mesure à une constante — le niveau absolu compte, et
        il fallait le connaître.

        On découpe donc l'enrôlement en sous-fenêtres, on mesure chacune contre
        la référence de l'ensemble, et l'on garde le **décile bas** : pas la
        meilleure prononciation, celle des mauvais jours. C'est elle qui doit
        passer la barre.

        **Tout se fait en RAM et rien n'en sort qu'un scalaire.** L'audio est
        purgé comme d'habitude ; on ne garde ni les sous-fenêtres ni leurs
        vecteurs — la promesse du § 11.3 tient inchangée.
        """
        import numpy as np
        from core.voix.bargein import similarite

        pas = int(FENETRE_GENEROSITE_S * mt.SR)
        if reference is None or audio is None or len(audio) < 2 * pas:
            return 0.0

        # LES FENÊTRES QUI NE PORTENT PAS DE PAROLE NE COMPTENT PAS.
        #
        # C'est le défaut que cette mesure a d'abord eu, et il donnait un
        # chiffre trois fois trop bas — 0,21 là où la voix se reconnaît sans
        # difficulté en séance. On découpait l'enrôlement à l'aveugle, or on
        # fait des PAUSES en parlant : certaines fenêtres n'étaient que du
        # souffle. Leur empreinte ne vaut rien, et comme on retient le décile
        # BAS, c'étaient elles qui fixaient le résultat.
        #
        # On écarte donc ce qui est nettement sous le niveau de la parole —
        # relatif à l'énoncé lui-même, jamais un seuil en décibels.
        fenetres = [audio[d:d + pas]
                    for d in range(0, len(audio) - pas + 1, pas)]
        energies = [float(np.sqrt(np.mean(np.square(
            np.asarray(f, dtype="float64"))))) for f in fenetres]
        vivantes = [e for e in energies if e > 0]
        if not vivantes:
            return 0.0
        plancher = float(np.median(vivantes)) * PART_ENERGIE_PAROLE

        scores = []
        for f, e in zip(fenetres, energies):
            if e < plancher:
                continue
            v = self._empreinteur.empreinte(f)
            if v is not None:
                s = similarite(v, reference)
                if s >= 0:
                    scores.append(s)
        if len(scores) < 3:
            # Trop peu de fenêtres parlées pour un décile : on ne prétend pas
            # avoir mesuré. L'appelant retombera sur l'extrapolation ou le
            # repli, ce qui est honnête.
            self.journal.info("🔑 générosité non mesurée : %d fenêtre(s) "
                              "parlée(s) seulement — parle plus longtemps",
                              len(scores))
            return 0.0
        scores.sort()
        # Le décile bas : pas la meilleure prononciation, celle des mauvais
        # jours. C'est elle qui devra passer la barre. La moyenne la placerait
        # au-dessus de la moitié des prononciations de la personne.
        rang = max(0, int(len(scores) * 0.1) - 1) if len(scores) >= 10 else 0
        valeur = float(scores[rang])
        # ON DIT LA DISTRIBUTION, parce qu'un seul chiffre ne se diagnostique
        # pas : c'est en la regardant qu'on a vu que les fenêtres muettes
        # tiraient tout vers le bas.
        self.journal.info(
            "🔑 générosité %.2f — %d fenêtres parlées sur %d "
            "(min %.2f, médiane %.2f, max %.2f)",
            valeur, len(scores), len(fenetres), scores[0],
            scores[len(scores) // 2], scores[-1])
        return valeur

    def conclure(self) -> tuple[Optional[Sequence[float]], str]:
        """Calcule le vecteur, PUIS purge l'audio. Rend `(vecteur, motif)`.

        La purge est dans le `finally` : une exception au calcul laisserait
        sinon plusieurs secondes de voix en mémoire, sans rien pour dire
        qu'elles y sont ni personne pour les effacer.
        """
        try:
            if not self.nom:
                return None, "il faut un nom"
            if self._empreinteur is None:
                return None, ("aucun modèle d'empreinte n'est chargé — la "
                              "voix ne peut pas être apprise")
            if not self.assez:
                return None, (f"il faut au moins {self.minimum_s:.0f} s de "
                              f"parole, on en a {self.duree_s:.1f}")
            audio = self._audio()
            vecteur = self._empreinteur.empreinte(audio)
            if vecteur is None:
                return None, ("le modèle n'a pas su tirer d'empreinte de cet "
                              "enregistrement — recommence en parlant plus "
                              "près du micro")
            self.generosite_mesuree = self.generosite(audio, vecteur)
            self.journal.info("🔑 « %s » enrôlé (%.1f s, générosité %.2f) — "
                              "seuls le vecteur et ce chiffre sont gardés, "
                              "l'audio est effacé", self.nom, self.duree_s,
                              self.generosite_mesuree)
            return list(vecteur), ""
        finally:
            self.purger()

    def annuler(self) -> None:
        self.purger()
        self.journal.info("🔑 enrôlement abandonné — l'audio est effacé")

    def purger(self) -> int:
        """Efface l'audio accumulé. Rend le nombre d'échantillons oubliés.

        Idempotente : on l'appelle à la conclusion, à l'annulation et à la
        fermeture de la fenêtre, et aucun de ces chemins ne doit dépendre des
        autres.
        """
        with self._verrou:
            n, self._morceaux, self._echantillons = self._echantillons, [], 0
            self._fini = True
        return n

    def _audio(self):
        import numpy as np
        with self._verrou:
            return (np.concatenate(self._morceaux) if self._morceaux
                    else np.zeros(0, dtype="float32"))


def enroler(carnet, nom: str, vecteur: Sequence[float],
            role: Optional[str] = None,
            generosite: float = 0.0) -> tuple[bool, str]:
    """Écrit le vecteur au carnet DU MICRO courant, et l'enregistre.

    Le carnet est par microphone (§ 4.2) : une empreinte prise sur un casque ne
    vaut pas sur le micro de la salle, et les mélanger fait reconnaître la
    mauvaise personne — ou plus personne.

    `generosite` est le scalaire mesuré à la conclusion : ce que cette voix
    délivre contre sa propre référence. Il n'y a rien de plus dedans — on ne
    réentend pas une voix depuis un nombre — et c'est lui qui donne son échelle
    à la barre de l'inconnu.
    """
    # Ni `not vecteur` ni `if vecteur` : un tableau numpy fait lever les deux.
    if vecteur is None or not len(vecteur):
        return False, "aucun vecteur à écrire"
    carnet.enroler(nom, vecteur, role)
    if generosite > 0:
        carnet.generosites[nom] = float(generosite)
    else:
        # RÉ-ENRÔLER SANS MESURE EFFACE L'ANCIENNE. Garder un chiffre mesuré
        # sur une empreinte qu'on vient de remplacer le ferait porter sur autre
        # chose que ce qu'il décrit.
        carnet.generosites.pop(nom, None)
    return carnet.enregistrer()


__all__ = ["Enrolement", "enroler", "MINIMUM_S", "CONSEILLE_S", "MAXIMUM_S"]
