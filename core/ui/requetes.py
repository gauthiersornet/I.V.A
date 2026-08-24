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
"""Le passage de fil des OUTILS de confidentialité. § 3.5, § 5.2.

Un outil de confidentialité est appelé depuis un fil de TRAVAIL — le sas, qui
fait traverser une pièce pendant qu'un mod attend son résultat. Il doit ouvrir
une fenêtre, donc parler au fil d'INTERFACE, et rendre ce que l'utilisateur a
décidé.

C'est exactement le contrat de fil : **dépôt dans une file, puis attente bornée
et scrutée** côté travail ; **prise sans blocage** côté interface. Ce que le
fil d'interface ne fait jamais, c'est attendre — `wait_window()` arrêterait la
boucle qui devait justement afficher la fenêtre suivante, pomper la file de
questions et laisser le ⏹ agir.

Séparé de `FileQuestions` pour une raison de fond : une question rend un CHOIX
parmi des options offertes, un outil rend un CONTENU. Les faire passer par le
même canal obligerait à traiter une chaîne comme un choix, et un texte
caviardé qui vaudrait « Oui » n'est pas une confusion qu'on veut pouvoir faire.

Les trois issues du § 5.2 sont préservées de bout en bout : le contenu retenu,
`None` (rejeté — une DÉCISION), et `SANS_OUTIL` (personne n'a pu répondre —
une PANNE, et l'appelant applique le repli de son genre).
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core import contrats as ct

logger = logging.getLogger("core.ui.requetes")

# Le pas de scrutation. Court, parce que c'est lui qui décide en combien de
# temps un ⏹ se fait sentir ; pas trop, parce qu'on réveille un fil.
PAS_S = 0.02

# Une garde, pas un délai de politesse. Sans échéance, un outil dont la fenêtre
# n'a jamais été montée retiendrait le fil de travail pour toujours — et le
# mod qui l'attend paraîtrait planté sans qu'on sache où.
ECHEANCE_MAX_S = 900.0


@dataclass
class Requete:
    """Une pièce à faire passer par un outil, et la place pour la réponse."""
    genre: str
    contenu: Any
    apercu: str = ""
    motif: str = ""
    id: int = 0
    # LA FENÊTRE EST-ELLE MONTÉE ? C'est ce qui décide si l'échéance a encore
    # un objet. Voir `demander` : une fois la question POSÉE, le temps que met
    # la personne à répondre ne regarde plus la machine.
    presentee: bool = False
    _fini: threading.Event = field(default_factory=threading.Event, repr=False)
    _boite: dict = field(default_factory=dict, repr=False)

    def repondre(self, valeur) -> None:
        """Appelée par la fenêtre, depuis le fil d'interface.

        Idempotente : deux clics rapides sur deux boutons différents ne doivent
        pas faire dépendre le résultat de l'ordre d'arrivée. Le PREMIER gagne,
        et sur un écran de confidentialité c'est la bonne règle — la seconde
        réponse arrive après que l'utilisateur a déjà tranché.
        """
        if self._fini.is_set():
            return
        self._boite["valeur"] = valeur
        self._fini.set()


class FileOutils:
    """Les demandes d'outil en attente. Une file, comme les questions."""

    def __init__(self, horloge: Callable[[], float] = time.monotonic,
                 pas: float = PAS_S, echeance_max: float = ECHEANCE_MAX_S,
                 journal: Optional[logging.Logger] = None):
        self._verrou = threading.Lock()
        self._attentes: list[Requete] = []
        self._ids = itertools.count(1)
        self._horloge = horloge
        self._pas = pas
        self._echeance_max = echeance_max
        self.journal = journal or logger

    # -- côté TRAVAIL : on dépose et on attend ------------------------------
    def demander(self, genre: str, contenu, *, apercu: str = "",
                 motif: str = "",
                 interrompu: Optional[Callable[[], str]] = None):
        """Fait passer un contenu par l'outil de son genre. **Fil de travail.**

        Rend le contenu retenu, `None` (rejeté), ou `SANS_OUTIL`.
        """
        arret = interrompu or (lambda: "")
        if arret():
            # Rien ne s'ouvre pendant une coupure : la fenêtre apparaîtrait
            # après le ⏹ et paraîtrait en être la conséquence.
            return None

        r = Requete(genre=genre, contenu=contenu, apercu=apercu, motif=motif,
                    id=next(self._ids))
        with self._verrou:
            self._attentes.append(r)

        fin = self._horloge() + self._echeance_max
        while not r._fini.wait(self._pas):
            motif_arret = arret()
            if motif_arret:
                self._retirer(r)
                self.journal.info("🛡️  outil interrompu (%s) — rien ne part",
                                  motif_arret)
                # Interrompu n'est ni un accord ni un rejet imputé à
                # l'utilisateur (invariant 9) ; mais rien ne part, et c'est ce
                # que `None` dit à l'appelant.
                return None
            # L'ÉCHÉANCE NE COURT QUE TANT QUE LA FENÊTRE N'EST PAS MONTÉE, et
            # c'est exactement ce que dit le commentaire d'`ECHEANCE_MAX_S` :
            # elle protège du cas « jamais présenté ». Une fois la question À
            # L'ÉCRAN, elle ne protège plus de rien — elle transforme « il n'a
            # pas encore répondu » en « pas d'outil », et le message d'expira-
            # tion affirme alors « n'a jamais été présenté », ce qui est faux.
            #
            # Constaté : la console Copilot demande le mot de passe, personne
            # ne répond, et un quart d'heure plus tard le connecteur reçoit
            # « pas d'outil », le lit comme un renoncement, et OUVRE UNE
            # FENÊTRE EDGE VISIBLE sur une page d'authentification Microsoft —
            # sur un poste que son propriétaire a quitté.
            #
            # Le ⏹ reste couvert : il passe par la scrutation d'`arret()`
            # ci-dessus, pas par l'échéance. Une question posée attend donc
            # aussi longtemps qu'il faut, et rien d'autre que l'arrêt ne la
            # lève.
            if not r.presentee and self._horloge() > fin:
                self._retirer(r)
                self.journal.warning(
                    "🛡️  l'outil de confidentialité n'a jamais été présenté — "
                    "on rend « pas d'outil », l'appelant appliquera son repli")
                return ct.SANS_OUTIL
        return r._boite.get("valeur", ct.SANS_OUTIL)

    def _retirer(self, r: Requete) -> None:
        with self._verrou:
            if r in self._attentes:
                self._attentes.remove(r)

    # -- côté INTERFACE : on prend, on ne bloque pas ------------------------
    def prochaine(self) -> Optional[Requete]:
        """La plus ancienne en attente, ou `None`. **Ne bloque jamais.**"""
        with self._verrou:
            if not self._attentes:
                return None
            r = self._attentes.pop(0)
            # ELLE PART À L'ÉCRAN : l'échéance a cessé d'avoir un objet. Voir
            # `demander` — la laisser courir ferait rendre « pas d'outil » à
            # quelqu'un qui a simplement pris son temps.
            r.presentee = True
            return r

    def interrompre(self, motif: str = "") -> int:
        """Le ⏹ résout les demandes pendantes — comme pour les questions.

        Sans cela, un ⏹ laisserait le fil de travail attendre une fenêtre que
        plus personne n'ouvrira.
        """
        with self._verrou:
            attentes, self._attentes = self._attentes, []
        for r in attentes:
            r.repondre(None)
        if attentes:
            self.journal.info("🛡️  %d demande(s) d'outil résolue(s) : %s",
                              len(attentes), motif or "interrompu")
        return len(attentes)

    def __len__(self) -> int:
        with self._verrou:
            return len(self._attentes)


__all__ = ["Requete", "FileOutils", "PAS_S", "ECHEANCE_MAX_S"]
