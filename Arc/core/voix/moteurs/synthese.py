#!/usr/bin/env python3
"""La VOIX de l'assistant — Kokoro, Piper, XTTS.

Trois moteurs, un contrat. Ils ne se remplacent PAS l'un l'autre en cas
d'absence : quelqu'un qui a choisi une voix et en entend une autre croit à un
réglage perdu, et va la rechercher là où elle n'est pas. Un moteur absent le
dit, et la réponse part à l'écran.

`prononcer` rend un signal à 16 kHz, ou `None`. **`None` n'est pas du
silence** : l'appelant doit pouvoir dire « je n'ai pas pu le dire » plutôt que
de laisser croire à un blanc.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.synthese")

KOKORO, PIPER, XTTS = "kokoro", "piper", "xtts"


def charger_synthese(cfg, journal: Optional[logging.Logger] = None):
    """Le moteur RÉGLÉ, et lui seul."""
    j = journal or logger
    choisi = str(cfg.lire("core.tts_engine", KOKORO) or KOKORO).lower()
    if choisi == PIPER:
        return SynthesePiper(cfg, journal=j)
    if choisi == XTTS:
        return SyntheseXtts(cfg, journal=j)
    if choisi != KOKORO:
        # On ne devine pas : un moteur inconnu est un réglage à corriger, pas
        # une occasion de choisir à la place de quelqu'un.
        raise ValueError(f"moteur de synthèse inconnu : « {choisi} »")
    return SyntheseKokoro(cfg, journal=j)


class SyntheseKokoro(mt.Synthese):
    """Kokoro — CPU, français, rapide."""

    nom = KOKORO

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from kokoro import KPipeline
        self.journal = journal or logger
        self.langue = str(cfg.lire("core.kokoro_lang", "f") or "f")
        self.voix_reglee = str(cfg.lire("core.kokoro_voice", "ff_siwis")
                               or "ff_siwis")
        # Le dépôt est NOMMÉ : sans lui, Kokoro le devine et l'annonce par un
        # avertissement à chaque démarrage. Un avertissement qu'on lit tous les
        # jours est un avertissement qu'on ne lit plus.
        self._pipeline = KPipeline(lang_code=self.langue,
                                   repo_id="hexgrad/Kokoro-82M")
        self.journal.info("🔊 Kokoro chargé (%s, voix %s)", self.langue,
                          self.voix_reglee)

    def prononcer(self, texte: str):
        import numpy as np
        morceaux = []
        for _g, _p, audio in self._pipeline(texte, voice=self.voix_reglee):
            if audio is None:
                continue
            morceaux.append(np.asarray(audio, dtype="float32").reshape(-1))
        if not morceaux:
            return None
        # Kokoro rend du 24 kHz ; le reste de la chaîne travaille à 16.
        return _reechantillonner(np.concatenate(morceaux), 24000, mt.SR)

    def voix(self) -> list[str]:
        """Les voix en CACHE, jamais le catalogue complet.

        Proposer une voix non téléchargée ferait choisir un réglage qui
        déclenche un téléchargement au premier mot — c'est-à-dire au pire
        moment, et sans l'avoir demandé.
        """
        try:
            racine = Path.home() / ".cache" / "huggingface" / "hub"
            return sorted({f.stem for f in racine.rglob("*.pt")
                           if f.parent.name == "voices"})
        except Exception:                                     # noqa: BLE001
            return []


class SynthesePiper(mt.Synthese):
    """Piper — CPU, une voix par fichier ONNX."""

    nom = PIPER

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from piper import PiperVoice
        self.journal = journal or logger
        chemin = str(cfg.lire("core.piper_voice", "") or "")
        if not chemin or not Path(chemin).is_file():
            raise FileNotFoundError(
                "aucune voix Piper n'est réglée. Télécharge-en une : "
                "python -m piper.download_voices fr_FR-siwis-medium "
                "--data-dir models/piper")
        self._voix = PiperVoice.load(chemin)
        self.journal.info("🔊 Piper chargé (%s)", Path(chemin).name)

    def prononcer(self, texte: str):
        import numpy as np
        morceaux = [np.frombuffer(bloc.audio_int16_bytes, dtype="int16")
                    for bloc in self._voix.synthesize(texte)]
        if not morceaux:
            return None
        brut = np.concatenate(morceaux).astype("float32") / 32768.0
        return _reechantillonner(brut, self._voix.config.sample_rate, mt.SR)


class SyntheseXtts(mt.Synthese):
    """XTTS — clonage de voix, GPU recommandé."""

    nom = XTTS

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from TTS.api import TTS
        self.journal = journal or logger
        self._reference = str(cfg.lire("core.xtts_reference", "") or "")
        self._tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2")
        self.langue = str(cfg.lire("core.language", "fr") or "fr")
        self.journal.info("🔊 XTTS chargé")

    def prononcer(self, texte: str):
        import numpy as np
        brut = self._tts.tts(text=texte, language=self.langue,
                             speaker_wav=self._reference or None)
        if brut is None:
            return None
        return _reechantillonner(np.asarray(brut, dtype="float32"), 24000,
                                 mt.SR)


def _reechantillonner(signal, depuis: int, vers: int):
    """Ramène le signal à la fréquence de la chaîne.

    Toute la chaîne travaille à 16 kHz — Silero, Whisper et pyannote
    l'attendent. Laisser passer du 24 kHz ferait entendre l'assistant une fois
    et demie trop grave à qui le réécoute, et fausserait la comparaison de voix
    qui sert à ne pas s'entendre soi-même.
    """
    import numpy as np
    if depuis == vers or signal is None or len(signal) == 0:
        return signal
    n = int(round(len(signal) * vers / float(depuis)))
    if n <= 0:
        return None
    x = np.linspace(0.0, 1.0, num=len(signal), endpoint=False)
    y = np.linspace(0.0, 1.0, num=n, endpoint=False)
    return np.interp(y, x, signal).astype("float32")


__all__ = ["charger_synthese", "SyntheseKokoro", "SynthesePiper",
           "SyntheseXtts", "KOKORO", "PIPER", "XTTS"]
