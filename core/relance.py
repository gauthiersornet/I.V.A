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
"""LA SONNETTE — quand un module réclame la parole. § 3.6, § 3.7, § 12.

Jusqu'ici la boucle ne tournait que si l'utilisateur parlait. C'est une
limite qui se voit à l'usage : un cerveau qui lance un travail de fond — un
sous-agent, une commande longue — ne peut pas tenir la promesse qu'il vient de
faire (« je lance ça et je reviens vers toi »). Il n'a aucun moyen de revenir.
L'utilisateur, lui, doit se souvenir de relancer, et il finit par ne plus
croire ce qu'on lui annonce.

**Ce fichier n'ouvre pas cette porte, il l'encadre.**

    un module SONNE  →  la porte décide  →  la sonnette met en file
                                        →  le corps draine QUAND IL EST LIBRE

Quatre règles, et chacune ferme une panne qu'on peut nommer.

  • **Sonner n'est pas parler.** La sonnette ne prononce rien et ne lance aucun
    tour : elle met en file et prévient. C'est le CORPS qui sait si
    l'utilisateur est en train de parler, si une session tourne, si un tour est
    déjà en vol. Laisser un module décider du moment reviendrait à lui donner
    la parole, pas à la lui accorder.

  • **La file est BORNÉE.** Le § 18.2 assume qu'un module puisse être bavard —
    « un mod pénible se décoche ». Mais un mod bavard ne doit pas pouvoir
    fabriquer cent tours en file pendant qu'on regarde ailleurs : au-delà du
    plafond, on refuse et on le DIT, avec le nom du coupable.

  • **On dédoublonne.** Un même travail peut se signaler deux fois — le SDK
    Claude annonce la fin d'une tâche par deux messages différents selon les
    cas, et prévient lui-même qu'aucun des deux n'est garanti seul. Sans clé de
    dédoublonnage, l'assistant sonnerait deux fois pour un seul résultat.

  • **Le ⏹ vide la file.** Une sonnerie déposée avant un arrêt ne doit pas
    partir après : elle ressemblerait à une conséquence de l'arrêt, et
    l'utilisateur qui vient de couper verrait l'assistant repartir tout seul.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

logger = logging.getLogger("core.relance")

# Le droit qu'un module doit DÉCLARER à son manifeste pour pouvoir sonner
# (§ 3.2). Un nom unique, ici, pour que le corps et les mods ne puissent pas en
# écrire deux orthographes.
DROIT = "prendre_la_parole"

# Ce qu'on garde en file. Petit à dessein : au-delà, ce n'est plus une reprise
# de conversation, c'est un module qui déraille — et le dire vaut mieux que
# d'empiler.
PLAFOND = 8


@dataclass(frozen=True)
class Relance:
    """Un coup de sonnette accordé, prêt à ouvrir un tour.

    `motif` est pour L'HUMAIN — ce que le fil affiche. `texte` est pour le
    MODÈLE : ce qu'on lui remet pour ouvrir le tour. Les confondre donnerait à
    lire une phrase écrite pour un modèle, ou à un modèle une phrase écrite
    pour un écran.
    """
    source: str
    espace: str = "ai"
    motif: str = ""
    texte: str = ""
    cle: str = ""
    pose_a: float = 0.0

    @property
    def identite(self) -> str:
        """De quoi dédoublonner. Sans clé, deux sonneries du même module pour
        deux travaux différents se confondraient — et l'une serait perdue."""
        return f"{self.espace}.{self.source}|{self.cle}" if self.cle else ""


class Sonnette:
    """La file des demandes de parole. Elle attend ; elle ne déclenche rien."""

    def __init__(self, *, plafond: int = PLAFOND,
                 prevenir: Optional[Callable[[Relance], None]] = None,
                 journal: Optional[logging.Logger] = None,
                 horloge: Callable[[], float] = time.monotonic):
        self._file: list[Relance] = []
        self._vues: set[str] = set()
        self._verrou = threading.Lock()
        self.plafond = max(1, int(plafond))
        self._prevenir = prevenir
        self.journal = journal or logger
        self._horloge = horloge

    # ------------------------------------------------------------------
    def deposer(self, relance: Relance) -> tuple[bool, str]:
        """Met en file. Rend `(accepté, motif)` — un refus se DIT au module.

        Le module a déjà passé la porte quand on arrive ici : ce refus-ci n'est
        pas une question de politique, c'est une question de mesure. Le lui
        rendre plutôt que de l'avaler lui permet de ne pas croire que sa
        promesse tient.
        """
        if not relance.source:
            return False, "une sonnerie sans source ne se range nulle part"
        with self._verrou:
            identite = relance.identite
            if identite and identite in self._vues:
                # Ce n'est pas une panne : c'est le cas NORMAL quand une même
                # fin de travail se signale par deux voies.
                return False, "déjà signalé"
            if len(self._file) >= self.plafond:
                self.journal.warning(
                    "🔔 %s sonne plus vite qu'on ne décroche — %d en file, "
                    "celle-ci est écartée. Si cela dure, décoche le module.",
                    relance.source, len(self._file))
                return False, (f"{len(self._file)} sonnerie(s) déjà en "
                               "attente — celle-ci est écartée")
            if identite:
                self._vues.add(identite)
            posee = Relance(source=relance.source, espace=relance.espace,
                            motif=relance.motif, texte=relance.texte,
                            cle=relance.cle, pose_a=self._horloge())
            self._file.append(posee)
        self.journal.info("🔔 %s demande la parole : %s", posee.source,
                          posee.motif or "(sans motif)")
        self._avertir(posee)
        return True, ""

    def prochaine(self) -> Optional[Relance]:
        """La plus ancienne, et elle SORT de la file. `None` s'il n'y a rien."""
        with self._verrou:
            return self._file.pop(0) if self._file else None

    def en_attente(self) -> int:
        with self._verrou:
            return len(self._file)

    def vider(self, motif: str) -> int:
        """Au ⏹, et à l'arrêt de session. **Les clés vues repartent aussi.**

        Ne garder que la file laisserait le dédoublonnage en travers du chemin :
        après un arrêt, un travail qui se resignale serait pris pour un doublon
        et l'assistant ne reviendrait jamais.
        """
        with self._verrou:
            n = len(self._file)
            self._file.clear()
            self._vues.clear()
        if n:
            self.journal.info("🔔 %d sonnerie(s) écartée(s) : %s", n, motif)
        return n

    # ------------------------------------------------------------------
    def _avertir(self, relance: Relance) -> None:
        if self._prevenir is None:
            return
        try:
            self._prevenir(relance)
        except Exception as e:                                # noqa: BLE001
            # Prévenir est un CONFORT : le corps peut aussi draîner de
            # lui-même à la fin d'un tour. Une panne d'écran ne doit pas
            # perdre la sonnerie qui est déjà en file.
            self.journal.warning("🔔 avis de sonnerie impossible : %s", e)


__all__ = ["Relance", "Sonnette", "DROIT", "PLAFOND"]
