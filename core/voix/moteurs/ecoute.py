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
"""Silero VAD — y a-t-il de la parole dans cette trame ?

Mince à dessein : tout ce qui décide est dans `core/voix/micro.py`, qui
s'éprouve sans modèle. Ici il n'y a qu'un appel et une porte de niveau.
"""

from __future__ import annotations

import logging
from typing import Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.ecoute")


class SileroVAD(mt.Ecoute):
    """La VAD. Chargée à la construction, jamais au premier appel.

    Charger tardivement mettrait la seconde de chargement dans la boucle de
    capture — donc un trou dans l'audio au moment précis où quelqu'un parle.
    """

    nom = "silero"

    def __init__(self, seuil_db: float = -55.0,
                 journal: Optional[logging.Logger] = None):
        from silero_vad import load_silero_vad
        import torch
        self._torch = torch
        self.model = load_silero_vad()
        # Sous ce niveau, la trame n'est même pas soumise au modèle : souffle,
        # ventilation, voix lointaine. C'est aussi ce qui évite de faire
        # tourner un réseau soixante fois par seconde pour du silence.
        self.seuil_db = float(seuil_db)
        self.journal = journal or logger
        self.journal.info("🎧 Silero VAD chargé (porte micro %.0f dB)",
                          self.seuil_db)

    def probabilite(self, trame) -> float:
        from core.voix.micro import _niveau_db
        if _niveau_db(trame) < self.seuil_db:
            return 0.0
        t = self._torch.from_numpy(trame).float()
        with self._torch.no_grad():
            return float(self.model(t, mt.SR).item())

    def reinitialiser(self) -> None:
        # Silero garde un état récurrent : le traîner d'un tour à l'autre fait
        # entendre la fin du précédent au début du suivant.
        self.model.reset_states()


__all__ = ["SileroVAD"]
