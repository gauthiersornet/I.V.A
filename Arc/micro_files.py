#!/usr/bin/env python3
"""
Les deux files : une seule en amont, une file de travaux en aval (§ L.3).

Étage 6 du plan. Le mauvais réflexe serait deux files d'entrée parallèles — une
pour le micro-LLM, une pour le principal. Ce serait une course permanente et un
ordre d'arrivée à réconcilier. La bonne forme est asymétrique :

    paroles ┐
    presse-papier ┤                    ┌─► traité localement (règle, processus)
    fichiers ├─► FILE D'ÉVÉNEMENTS ─► routage ─┤
    courriels ┤   (unique, typée,     └─► FILE DU PRINCIPAL ─► cerveau
    retours LLM ┘  priorisée)            (travaux assemblés)   (séquentiel)

L'invariant qui relie les deux : **rien n'entre en aval sans être passé par le
routage amont**. Le micro-LLM ne « possède » pas de file — il est un
consommateur du routage, comme les processus. Une seule origine, un seul ordre,
deux destinations.

Trois propriétés de l'amont, et chacune répond à une panne précise :

  • **priorité par nature**, pas seulement ordre d'arrivée — sinon dix courriels
    de fond feraient attendre la parole de l'utilisateur ;
  • **coalescence par type** pour les capteurs de fond — deux collages avant
    traitement, seul le dernier compte ; la PAROLE, elle, ne se coalesce
    jamais : chaque énoncé est traité, ou explicitement signalé perdu ;
  • **borne et débordement** — en débordement on jette du fond, journalisé ;
    jamais de la parole.
"""

import heapq
import logging
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("micro_files")

# Natures d'événement, de la plus prioritaire à la moins (§ L.3). Le hors-bande
# n'y figure pas : il n'entre même pas en file — c'est du pur code testé avant
# chaque appel au modèle (§ B.3). Une interruption qui ferait la queue derrière
# dix courriels ne serait plus une interruption.
NATURES = ("parole", "retour_principal", "capteur_arme", "capteur_fond")
PRIORITE = {n: i for i, n in enumerate(NATURES)}

# Ce qui ne se coalesce JAMAIS, quoi qu'on déclare.
INCOALESCABLES = ("parole", "retour_principal")

BORNE_DEFAUT = 200


@dataclass(frozen=True)
class Evenement:
    """Ce qui est arrivé, typé et horodaté. La charge est le brut de la palette."""
    nature: str
    type: str                       # nom d'événement du socle
    charge: Mapping[str, Any] = field(default_factory=dict)
    horodatage: float = 0.0
    compte: int = 1                 # occurrences fusionnées par coalescence

    @property
    def coalescable(self) -> bool:
        return self.nature not in INCOALESCABLES

    def __str__(self):
        suite = f" ×{self.compte}" if self.compte > 1 else ""
        return f"{self.type}[{self.nature}]{suite}"


class FileEvenements:
    """La file unique d'entrée. Bornée, priorisée, coalescente, atomique."""

    def __init__(self, borne: int = BORNE_DEFAUT, horloge=time.monotonic):
        self._verrou = threading.Lock()
        self._tas: List[tuple] = []       # (priorité, rang, Evenement)
        self._rang = 0
        self.borne = borne
        self.horloge = horloge
        self.jetes = 0                    # capteurs de fond sacrifiés
        self.refuses = 0                  # entrées refusées faute de place

    # -- dépôt ---------------------------------------------------------------
    def deposer(self, ev: Evenement) -> Tuple[bool, str]:
        """(accepté, motif). Refusé ⇒ l'appelant DOIT le signaler.

        Une parole perdue en silence est la pire défaillance de cette file :
        l'utilisateur croirait avoir été entendu.
        """
        if ev.nature not in PRIORITE:
            return False, f"nature « {ev.nature} » inconnue"
        ev = replace(ev, horodatage=ev.horodatage or self.horloge())
        with self._verrou:
            if ev.coalescable and self._fusionner(ev):
                return True, "fusionné avec l'événement de même type"
            if len(self._tas) >= self.borne and not self._faire_place(ev):
                self.refuses += 1
                return False, (f"file pleine ({self.borne}) et rien de moins "
                               f"prioritaire à sacrifier")
            self._rang += 1
            heapq.heappush(self._tas, (PRIORITE[ev.nature], self._rang, ev))
            return True, ""

    def _fusionner(self, ev: Evenement) -> bool:
        """Un événement de même type attend déjà ? Le dernier gagne.

        Deux changements de presse-papier avant traitement : seul le contenu
        courant a un sens. Dix courriels : un seul événement, porteur de dix.
        """
        for i, (prio, rang, ancien) in enumerate(self._tas):
            if ancien.type != ev.type or not ancien.coalescable:
                continue
            self._tas[i] = (prio, rang,
                            replace(ev, compte=ancien.compte + ev.compte,
                                    horodatage=ancien.horodatage))
            heapq.heapify(self._tas)
            return True
        return False

    def _faire_place(self, entrant: Evenement) -> bool:
        """Sacrifie le fond le moins prioritaire. La parole n'est jamais jetée."""
        candidats = [i for i, (_p, _r, e) in enumerate(self._tas)
                     if e.nature == "capteur_fond"]
        if not candidats:
            return False
        # Le plus ancien du fond : il a déjà eu sa chance.
        victime = min(candidats, key=lambda i: self._tas[i][1])
        _p, _r, jete = self._tas.pop(victime)
        heapq.heapify(self._tas)
        self.jetes += 1
        logger.warning("file pleine : « %s » jeté pour laisser passer « %s »",
                       jete, entrant)
        return True

    # -- prélèvement ---------------------------------------------------------
    def prelever(self) -> Optional[Evenement]:
        """Le plus prioritaire, le plus ancien d'abord à priorité égale."""
        with self._verrou:
            if not self._tas:
                return None
            return heapq.heappop(self._tas)[2]

    def apercu(self) -> Tuple[Evenement, ...]:
        """Ce qui attend, dans l'ordre de traitement — pour le moniteur."""
        with self._verrou:
            return tuple(e for _p, _r, e in sorted(self._tas))

    def vider(self) -> int:
        with self._verrou:
            n, self._tas = len(self._tas), []
            return n

    def __len__(self):
        with self._verrou:
            return len(self._tas)


# ----------------------------------------------------------------------------
# L'aval : des travaux FINIS d'assemblage
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Travail:
    """Un tour prêt à partir : prompt assemblé, pièces DÉJÀ intégrées.

    Ce n'est pas une « demande brute ». Quand un travail entre ici,
    `integrer_contexte` a déjà eu lieu (§ F.3) : le cerveau n'a plus qu'à
    parler. C'est ce qui rend la consommation strictement séquentielle sans
    faire attendre le filtrage.
    """
    prompt: str
    origine: str = ""                       # règle ou processus qui l'a produit
    pieces_integrees: int = 0
    rendues: Tuple = ()                     # pièces que le cerveau n'a pas prises
    horodatage: float = 0.0


class FileTravaux:
    """L'aval. Profondeur faible par nature (0–1 en usage normal).

    Les cerveaux — Claude, Copilot, un GGUF — ne tournent qu'un tour à la fois.
    Cette file n'existe donc pas pour paralléliser, mais pour que le routage
    amont n'ait jamais à attendre qu'un tour se termine.
    """

    def __init__(self, horloge=time.monotonic):
        self._verrou = threading.Lock()
        self._file: List[Travail] = []
        self.horloge = horloge

    def deposer(self, travail: Travail) -> Travail:
        travail = replace(travail,
                          horodatage=travail.horodatage or self.horloge())
        with self._verrou:
            self._file.append(travail)
            return travail

    def prendre(self) -> Optional[Travail]:
        with self._verrou:
            return self._file.pop(0) if self._file else None

    def profondeur(self) -> int:
        with self._verrou:
            return len(self._file)

    def vider(self) -> int:
        with self._verrou:
            n, self._file = len(self._file), []
            return n


# ----------------------------------------------------------------------------
# Le routage : le seul chemin de l'amont vers l'aval
# ----------------------------------------------------------------------------
class Routage:
    """Relie les deux files, et garantit qu'il n'existe pas d'autre chemin.

    `router` est une fonction fournie par l'application : elle reçoit un
    événement et rend soit un `Travail` (ça part au principal), soit None (ça a
    été traité localement — règle, processus, ou rien à faire).
    """

    def __init__(self, amont: FileEvenements, aval: FileTravaux, router):
        self.amont, self.aval, self.router = amont, aval, router
        self.traites_localement = 0

    def tourner(self, maxi: int = 1) -> int:
        """Draine jusqu'à `maxi` événements. Rend le nombre traité."""
        n = 0
        for _ in range(maxi):
            ev = self.amont.prelever()
            if ev is None:
                break
            n += 1
            try:
                travail = self.router(ev)
            except Exception as e:
                logger.exception("routage de « %s » : %s", ev, e)
                continue
            if travail is None:
                self.traites_localement += 1
            else:
                self.aval.deposer(travail)
        return n
