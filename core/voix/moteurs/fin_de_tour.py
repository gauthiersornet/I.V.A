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
"""La fin de tour SÉMANTIQUE — a-t-on fini de parler ?

Se fier au seul silence coupe la parole à qui réfléchit : « et ensuite il
faudrait… » suivi de deux secondes de pause n'est pas une phrase finie. Ce
modèle-ci lit le TEXTE et rend la probabilité que le tour soit terminé.

Il tourne sur le processeur, en quelques millisecondes, et il complète le
minuteur de silence — il ne le remplace pas : la patience reste bornée, sans
quoi une phrase jugée éternellement inachevée ne partirait jamais.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.voix.moteurs.fin_de_tour")

from core.voix import moteurs as mt


class Semantique(mt.FinDeTour):
    nom = "turn-detector"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        import onnxruntime as ort
        from transformers import AutoTokenizer
        self.journal = journal or logger
        dossier = Path(str(cfg.lire("core.turn_detector_path",
                                    "models/turn-detector")))
        if not dossier.is_dir():
            raise FileNotFoundError(
                f"le détecteur de fin de tour est absent de « {dossier} »")
        onnx = next(dossier.glob("*.onnx"), None)
        if onnx is None:
            raise FileNotFoundError(f"aucun .onnx dans « {dossier} »")
        # `local_files_only` : sans lui, un dossier incomplet part en
        # téléchargement silencieux et gèle le démarrage sans un mot.
        self._tok = AutoTokenizer.from_pretrained(str(dossier),
                                                  local_files_only=True)
        # On garde la FIN de la conversation : c'est elle qui dit si la phrase
        # est finie, pas son début.
        self._tok.truncation_side = "left"
        self._session = ort.InferenceSession(
            str(onnx), providers=["CPUExecutionProvider"])
        self._fin = self._tok.convert_tokens_to_ids("<|im_end|>")
        self.journal.info("🎧 détecteur de fin de tour chargé (%s)", onnx.name)

    @staticmethod
    def normaliser(texte: str) -> str:
        """La normalisation du modèle : NFKC, minuscules, ponctuation retirée
        — apostrophes et tirets gardés, parce qu'ils font partie des mots."""
        t = unicodedata.normalize("NFKC", str(texte or "").lower())
        t = re.sub(r"[^\w\s'\-]", "", t)
        return re.sub(r"\s+", " ", t).strip()

    def probabilite(self, texte: str, precedent: str = "") -> float:
        import numpy as np
        messages = []
        if precedent:
            messages.append({"role": "assistant",
                             "content": self.normaliser(precedent)})
        messages.append({"role": "user", "content": self.normaliser(texte)})
        try:
            entree = self._tok.apply_chat_template(
                messages, add_generation_prompt=False, tokenize=True,
                return_tensors="np")
            sortie = self._session.run(
                None, {"input_ids": entree.astype("int64")})[0]
            logits = sortie[0, -1, :]
            exp = np.exp(logits - logits.max())
            return float((exp / exp.sum())[self._fin])
        except Exception as e:                                # noqa: BLE001
            # On ne SAIT pas : on rend « fini », donc on retombe sur le
            # comportement d'avant — se fier au silence — plutôt que sur une
            # attente qui ne finit jamais.
            self.journal.debug("🎧 fin de tour : %s", e)
            return 1.0


__all__ = ["Semantique"]
