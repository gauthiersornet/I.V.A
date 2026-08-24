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
"""Whisper — qu'est-ce qui a été dit ?

`faster-whisper`, en local. Le modèle est un DOSSIER réglé dans l'onglet
Périphériques ; s'il manque, on le dit et l'on ne télécharge rien : un poste
de soin n'installe pas un demi-gigaoctet parce qu'une application en avait
besoin.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.transcription")


class Whisper(mt.Transcription):
    nom = "faster-whisper"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from faster_whisper import WhisperModel
        self.journal = journal or logger
        chemin = str(cfg.lire("core.whisper_path", "models/whisper-fast-base"))
        if not Path(chemin).is_dir() and bool(
                cfg.lire("core.offline_models", True)):
            raise FileNotFoundError(
                f"le modèle Whisper est absent de « {chemin} ». Il se pose à "
                "la main : rien n'est téléchargé en silence.")
        materiel, calcul = _materiel()
        self.model = WhisperModel(chemin, device=materiel, compute_type=calcul)
        self.langue = str(cfg.lire("core.language", "fr") or "fr")
        # LE FAISCEAU EST LE SIEN, et rien ne l'écrase. J'avais écrit l'inverse
        # exact de l'archive : « faisceau 1 au fil de l'eau, la latence prime ».
        #
        # Les deux réglages ne diffèrent pas par gourmandise mais par OÙ PASSE
        # LA LATENCE. Sans carte, le décodage est le goulot : on découpe la
        # parole en phrases et on décode pendant que l'utilisateur parle encore
        # — le temps de calcul se cache derrière la parole, et **comme il est
        # caché, on peut se payer un beam LARGE**, donc une transcription plus
        # juste. Le profil de l'archive dit `streaming: True, beam: 5` sur CPU
        # et `False, 1` avec une carte : le contraire de ce que je forçais.
        #
        # Cocher « décoder au fil de la parole » — ce qu'il FAUT faire sur ce
        # poste — rabattait donc le faisceau à 1 et perdait la précision que
        # l'archive déclare gratuite. Et cela écrasait en silence le réglage
        # voisin : on posait 5, on ne l'obtenait jamais (invariant 8).
        self.faisceau = max(1, int(cfg.lire("core.stt_beam_size", 5) or 5))
        self.journal.info("🎧 Whisper chargé (%s, %s, faisceau %d)",
                          Path(chemin).name, calcul, self.faisceau)

    def transcrire(self, audio, amorce: str = "") -> str:
        """Exactement l'appel de la version archivée, et rien de plus.

        J'avais coupé `vad_filter` et ajouté une normalisation de niveau, en
        expliquant que la seconde VAD jetait ce que la première avait retenu.
        Le raisonnement se tenait ; la PRÉMISSE était fausse. Whisper recevait
        du silence pour une tout autre raison — une trame empilée sans copie,
        sur un tampon que PortAudio réutilise — et l'archive, elle, marchait
        avec ce même `vad_filter=True` depuis toujours.

        **Règle retenue : là où l'archive marchait, on prend l'archive.** On ne
        s'en écarte qu'avec une mesure, jamais avec une explication.
        """
        segments, _info = self.model.transcribe(
            audio.astype("float32"), language=self.langue,
            beam_size=self.faisceau, vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
            # Le contexte des segments précédents : sans lui, chaque morceau
            # est transcrit comme s'il commençait une phrase.
            initial_prompt=amorce or None)
        return " ".join(s.text.strip() for s in segments).strip()


def _materiel() -> tuple[str, str]:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda", "float16"
    except Exception:                                         # noqa: BLE001
        pass
    return "cpu", "int8"


__all__ = ["Whisper"]
