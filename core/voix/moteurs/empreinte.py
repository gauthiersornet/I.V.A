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
"""L'EMPREINTE d'une voix — pyannote. § 4.2.

**On ne garde que les VECTEURS.** L'audio d'enrôlement ne touche jamais le
disque : ce qui est écrit dans le carnet est un vecteur, dont on ne réentend
pas la voix. C'est la seule façon de tenir la promesse faite à quelqu'un qui
accepte d'être reconnu.

Et une contrainte qui n'a l'air de rien : **une demi-seconde au minimum.**
En deçà, l'embedding n'a pas de sens — il n'est pas faux, il est instable, ce
qui est pire : il rendrait des similarités qu'on croirait mesurées. Sous ce
seuil on rend `None`, c'est-à-dire « je ne sais pas », et l'échelle des voix
en fait un DOUTE, jamais un refus.
"""

from __future__ import annotations

import logging
from typing import Optional, Sequence

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.empreinte")

# La demi-seconde. « oui » dure environ 250 ms : trop court pour être
# identifié, assez pour être entendu — et c'est exactement pourquoi la réponse
# est un doute et non un refus.
MINIMUM_S = 0.5


class Pyannote(mt.Empreinteur):
    nom = "pyannote"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        import torch
        from pyannote.audio import Inference, Model
        self.journal = journal or logger
        # Le défaut vient du SCHÉMA, pas d'une copie ici : l'écran ouvre le même
        # carnet avec le même nom de modèle, et deux copies finiraient par
        # diverger — l'un jugerait l'estampille bonne et l'autre non.
        from core import config as cf
        nom_modele = str(cfg.lire("core.embedding_model",
                                  cf.defaut_de("embedding_model")))
        modele = Model.from_pretrained(nom_modele)
        # pyannote exige un `torch.device` : il lit `device.type` en interne,
        # et une chaîne « cuda » le fait tomber au fond de sa pile.
        appareil = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self._inference = Inference(modele, window="whole", device=appareil)
        self.modele = nom_modele
        self.journal.info("🔑 empreintes vocales chargées (%s, %s)",
                          nom_modele, appareil.type)

    def empreinte(self, audio) -> Optional[Sequence[float]]:
        import numpy as np
        if audio is None or len(audio) < int(MINIMUM_S * mt.SR):
            # « Je ne sais pas » — et surtout PAS un vecteur nul, qui serait
            # comparé et rendrait des similarités.
            return None
        signal = np.asarray(audio, dtype="float32").reshape(1, -1)
        try:
            import torch
            v = self._inference({"waveform": torch.from_numpy(signal),
                                 "sample_rate": mt.SR})
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔑 empreinte impossible : %s", e)
            return None
        v = np.asarray(v, dtype="float32").reshape(-1)
        return None if v.size == 0 else v.tolist()


__all__ = ["Pyannote", "MINIMUM_S"]
