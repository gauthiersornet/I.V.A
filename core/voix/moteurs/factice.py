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
"""Des moteurs FACTICES, pour que la chaîne s'éprouve sans modèle.

Ils ne simulent pas la parole : ils rendent ce qu'on leur dit de rendre. C'est
tout leur intérêt — un banc doit pouvoir provoquer exactement la situation qui
casse (le silence au mauvais moment, la phrase inachevée, l'écho de sa propre
voix), et aucun vrai modèle ne se laisse conduire à ce point.
"""

from __future__ import annotations

from typing import Optional, Sequence

from core.voix import moteurs as mt


class EcouteFactice(mt.Ecoute):
    """La probabilité est LUE dans une liste : c'est le banc qui décide où il
    y a de la parole."""

    nom = "factice"

    def __init__(self, suite: Optional[Sequence[float]] = None,
                 defaut: float = 0.0):
        self.suite = list(suite or [])
        self.defaut = defaut
        self.trames = 0
        self.reinitialisations = 0

    def probabilite(self, trame) -> float:
        self.trames += 1
        return self.suite.pop(0) if self.suite else self.defaut

    def reinitialiser(self) -> None:
        self.reinitialisations += 1


class TranscriptionFactice(mt.Transcription):
    nom = "factice"

    def __init__(self, textes: Optional[Sequence[str]] = None):
        self.textes = list(textes or [])
        self.appels: list[tuple[int, str]] = []

    def transcrire(self, audio, amorce: str = "") -> str:
        self.appels.append((len(audio), amorce))
        return self.textes.pop(0) if self.textes else ""


class SyntheseFactice(mt.Synthese):
    nom = "factice"

    def __init__(self, muette: bool = False):
        self.dits: list[str] = []
        self.muette = muette

    def prononcer(self, texte: str):
        self.dits.append(texte)
        if self.muette:
            return None
        import numpy as np
        return np.zeros(mt.SR // 10, dtype="float32")

    def voix(self) -> list[str]:
        return ["factice"]


class EmpreinteurFactice(mt.Empreinteur):
    """Rend le vecteur qu'on lui a posé. `None` tant qu'on n'en a posé aucun —
    « je ne sais pas » doit rester distinct d'un vecteur nul."""

    nom = "factice"

    def __init__(self, vecteur: Optional[Sequence[float]] = None):
        self.vecteur = vecteur
        self.appels = 0

    def empreinte(self, audio) -> Optional[Sequence[float]]:
        self.appels += 1
        return self.vecteur


class FinDeTourFactice(mt.FinDeTour):
    nom = "factice"

    def __init__(self, suite: Optional[Sequence[float]] = None,
                 defaut: float = 1.0):
        self.suite = list(suite or [])
        self.defaut = defaut
        self.vus: list[tuple[str, str]] = []

    def probabilite(self, texte: str, precedent: str = "") -> float:
        self.vus.append((texte, precedent))
        return self.suite.pop(0) if self.suite else self.defaut


__all__ = ["EcouteFactice", "TranscriptionFactice", "SyntheseFactice",
           "EmpreinteurFactice", "FinDeTourFactice"]
