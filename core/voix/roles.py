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
"""L'échelle des voix, et l'autorité. § 4.2.

Quatre rangs, et ils sont **INCLUSIFS** :

    ignorée  →  participante  →  interruptrice  →  AUTORITÉ

Chacun peut tout ce que le précédent peut, et une chose de plus. D'où la règle
qui gouverne ce fichier :

> **Une garde s'écrit « rôle ∈ ensemble », jamais « rôle == valeur ».**
> (invariant 11)

Ce n'est pas une préférence de style. La garde qui décidait si un tour de
parole pouvait faire partir la file d'embarquement s'écrivait
`role != ROLE_FULL` — une égalité. Elle excluait donc le barreau du HAUT : la
voix désignée AUTORITÉ ne déclenchait pas l'embarquement, tandis qu'une simple
voix interruptrice le faisait. La garde la plus importante de toute la couche
était inversée, et une égalité suffisait à le faire.

**L'autorité est unique, et elle se DÉSIGNE — elle ne se déduit jamais.** Ni la
première voix enrôlée, ni la plus fréquente, ni celle qui parle le plus fort.
Sans autorité désignée, le canal vocal des autorisations ne s'ouvre pas du tout
(§ 9.4) : mieux vaut poser la question à l'écran que la poser à une voix dont
on a supposé les droits.
"""

from __future__ import annotations

import logging
from typing import Iterable, Mapping, Optional

logger = logging.getLogger("core.voix.roles")

IGNOREE = "ignoree"          # reconnue, jamais transmise
PARTICIPANTE = "participante"  # ne parle que si INVITÉE — une voix d'à côté
INTERRUPTRICE = "interruptrice"  # interpelle l'agent, l'alimente, l'interrompt
AUTORITE = "autorite"        # tout cela, ET peut ACCORDER une permission

# Du plus faible au plus fort. L'ordre EST le contrat : ajouter un rang se fait
# ici, et toutes les gardes suivent, parce qu'aucune ne teste une égalité.
ECHELLE = (IGNOREE, PARTICIPANTE, INTERRUPTRICE, AUTORITE)
_RANG = {r: i for i, r in enumerate(ECHELLE)}

LIBELLES = {IGNOREE: "désactivée", PARTICIPANTE: "participante",
            INTERRUPTRICE: "interruptrice", AUTORITE: "autorité"}

# Anciens noms, tolérés EN LECTURE (§ 11.4). Jamais réécrits.
ANCIENS = {"ignored": IGNOREE, "partial": PARTICIPANTE, "full": INTERRUPTRICE,
           "authority": AUTORITE}

# Le rôle d'une voix connue mais non réglée. `interruptrice` et non `autorite` :
# on hérite du droit de parler, jamais de celui d'accorder.
DEFAUT = INTERRUPTRICE


def lire(role) -> str:
    """Un rôle, y compris sous son ancien nom. Illisible ⇒ le défaut."""
    if isinstance(role, str):
        r = role.strip().lower()
        if r in _RANG:
            return r
        if r in ANCIENS:
            return ANCIENS[r]
    return DEFAUT


def rang(role) -> int:
    return _RANG.get(lire(role), _RANG[DEFAUT])


def au_moins(role, plancher: str) -> bool:
    """« rôle ∈ ensemble », écrit une fois pour toutes.

    C'est LA fonction du fichier. Toute garde de la chaîne vocale passe par
    elle, et aucune n'écrit d'égalité : c'est ainsi qu'on ne peut plus exclure
    le barreau du haut par distraction.
    """
    return rang(role) >= _RANG.get(plancher, _RANG[AUTORITE])


def peut_parler(role) -> bool:
    """Cette voix alimente-t-elle le modèle ?

    `participante` en fait partie : elle ne s'adresse pas à l'agent d'ordinaire,
    mais ce qu'elle dit compte quand on l'invite.
    """
    return au_moins(role, PARTICIPANTE)


def peut_interrompre(role) -> bool:
    return au_moins(role, INTERRUPTRICE)


def peut_embarquer(role) -> bool:
    """Cette voix peut-elle faire PARTIR la file d'embarquement ? § 4.5.

    « La garde qui compte le plus de toute cette couche » : elle décide si le
    tour de parole de quelqu'un fait sortir des données du poste. Un locuteur
    inconnu ne la franchit pas.
    """
    return au_moins(role, INTERRUPTRICE)


def peut_accorder(role) -> bool:
    """Cette voix peut-elle ACCORDER une permission ? Elle seule."""
    return au_moins(role, AUTORITE)


class Roles:
    """Qui parle, et à quel rang. L'autorité y est UNIQUE et DÉSIGNÉE.

    Elle s'appelait `Carnet` — le mot désigne maintenant le CARNET DE VOIX
    (`core/voix/carnet.py`), qui porte les empreintes ET les rôles d'un micro
    donné. Deux classes du même nom dans le même paquet sont exactement le
    piège de l'invariant 8 : on renomme plutôt que de réutiliser.
    """

    def __init__(self, roles: Optional[Mapping[str, str]] = None,
                 journal: Optional[logging.Logger] = None):
        self._roles: dict[str, str] = {n: lire(r)
                                       for n, r in (roles or {}).items()}
        self.journal = journal or logger
        self._normaliser()

    # -- lecture -------------------------------------------------------------
    def role(self, nom: Optional[str]) -> str:
        """Le rôle d'une voix. Un locuteur INCONNU n'a pas de rang.

        `ignoree` et non le défaut : on ne prête pas à un inconnu les droits
        d'un habitué. Sans cela, il suffirait de ne pas être reconnu pour être
        traité comme une voix de plein droit.
        """
        if not nom:
            return IGNOREE
        return self._roles.get(nom, IGNOREE)

    def connait(self, nom: str) -> bool:
        return nom in self._roles

    def voix(self) -> tuple[str, ...]:
        return tuple(self._roles)

    def autorite(self) -> Optional[str]:
        """La voix désignée autorité, ou None. Il n'y en a jamais deux."""
        for nom, r in self._roles.items():
            if r == AUTORITE:
                return nom
        return None

    def resume(self) -> str:
        return ", ".join(f"{n} ({LIBELLES[r]})" for n, r in self._roles.items())

    # -- écriture ------------------------------------------------------------
    def enroler(self, nom: str, role: str = DEFAUT) -> None:
        """Ajoute une voix. **Jamais avec le rang d'autorité** : celui-là se
        désigne d'un geste explicite, il ne s'attribue pas au passage."""
        r = lire(role)
        if r == AUTORITE:
            self.journal.warning(
                "🔑 %s ne peut pas être enrôlée directement comme autorité — "
                "elle se DÉSIGNE, elle ne se déduit pas", nom)
            r = INTERRUPTRICE
        self._roles[nom] = r

    def designer_autorite(self, nom: Optional[str]) -> tuple[bool, str]:
        """Le geste explicite. `None` retire l'autorité sans rien d'autre.

        **Retirer l'autorité ne rabat QUE la voix**, jamais la politique de
        validation : quelqu'un qui refuse de désigner une autorité au démarrage
        veut parler sans accorder, pas revenir à « tout automatique ».
        """
        if nom is None:
            ancienne = self.autorite()
            if ancienne:
                self._roles[ancienne] = INTERRUPTRICE
                self.journal.info("🔑 %s n'est plus l'autorité — le canal "
                                  "vocal des autorisations se referme, la "
                                  "politique de validation ne bouge pas",
                                  ancienne)
            return True, ""
        if nom not in self._roles:
            return False, f"« {nom} » n'est pas au carnet des voix"
        for autre, r in list(self._roles.items()):
            if r == AUTORITE and autre != nom:
                # Unique : la précédente redescend d'un rang, elle ne
                # disparaît pas.
                self._roles[autre] = INTERRUPTRICE
        self._roles[nom] = AUTORITE
        self.journal.info("🔑 %s est désormais l'autorité", nom)
        return True, ""

    def regler(self, nom: str, role: str) -> tuple[bool, str]:
        """Change le rang d'une voix. Passer à `autorite` passe par la
        désignation, pour que l'unicité reste vraie par construction."""
        if nom not in self._roles:
            return False, f"« {nom} » n'est pas au carnet des voix"
        r = lire(role)
        if r == AUTORITE:
            return self.designer_autorite(nom)
        self._roles[nom] = r
        return True, ""

    def oublier(self, nom: str) -> None:
        self._roles.pop(nom, None)

    def table(self) -> dict[str, str]:
        return dict(self._roles)

    # -- interne -------------------------------------------------------------
    def _normaliser(self) -> None:
        """Deux autorités dans un fichier réglé à la main : on n'en garde
        qu'une, et on le DIT. Choisir en silence ferait dépendre le droit
        d'accorder de l'ordre des clés d'un JSON."""
        chefs = [n for n, r in self._roles.items() if r == AUTORITE]
        if len(chefs) > 1:
            garde = chefs[0]
            for autre in chefs[1:]:
                self._roles[autre] = INTERRUPTRICE
            self.journal.warning(
                "🔑 %d voix se déclaraient autorité (%s) — seule « %s » la "
                "garde ; l'autorité est unique", len(chefs),
                ", ".join(chefs), garde)


__all__ = ["IGNOREE", "PARTICIPANTE", "INTERRUPTRICE", "AUTORITE", "ECHELLE",
           "LIBELLES", "DEFAUT", "Roles", "lire", "rang", "au_moins",
           "peut_parler", "peut_interrompre", "peut_embarquer", "peut_accorder"]
