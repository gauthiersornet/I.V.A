#!/usr/bin/env python3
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
            self.journal.info("🔑 « %s » enrôlé (%.1f s) — seul le vecteur est "
                              "gardé, l'audio est effacé", self.nom,
                              self.duree_s)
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
            role: Optional[str] = None) -> tuple[bool, str]:
    """Écrit le vecteur au carnet DU MICRO courant, et l'enregistre.

    Le carnet est par microphone (§ 4.2) : une empreinte prise sur un casque ne
    vaut pas sur le micro de la salle, et les mélanger fait reconnaître la
    mauvaise personne — ou plus personne.
    """
    # Ni `not vecteur` ni `if vecteur` : un tableau numpy fait lever les deux.
    if vecteur is None or not len(vecteur):
        return False, "aucun vecteur à écrire"
    carnet.enroler(nom, vecteur, role)
    return carnet.enregistrer()


__all__ = ["Enrolement", "enroler", "MINIMUM_S", "CONSEILLE_S", "MAXIMUM_S"]
