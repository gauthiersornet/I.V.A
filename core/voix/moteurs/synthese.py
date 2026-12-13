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
import os
from pathlib import Path
from typing import Optional

from core.racine import racine_installation
from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.synthese")

KOKORO, PIPER, XTTS = "kokoro", "piper", "xtts"


def voix_kokoro_en_cache(racine: Optional[Path] = None) -> list[str]:
    """Les voix Kokoro EN CACHE, jamais le catalogue complet.

    Proposer une voix non téléchargée ferait choisir un réglage qui déclenche
    un téléchargement au premier mot — c'est-à-dire au pire moment, et sans
    l'avoir demandé. C'est aussi ce que la liste FIGÉE de `core/config.py`
    faisait : elle nommait quatre voix, dont trois ne sont pas sur ce poste.

    **Pourquoi on ne regarde pas que `~/.cache`.** Ce paquet redirige `HF_HOME`
    sous l'installation (`_poser_environnement()`, § 4.4) : « un modèle rangé
    dans le profil de l'utilisateur suit la personne, pas le poste ». Chercher
    dans le seul cache du profil rendait donc ZÉRO voix ici — mesuré : le
    dossier n'existe même pas — alors que `ff_siwis.pt` est bien là, sous
    `models/huggingface/hub/…/voices/`. La liste serait restée vide en laissant
    croire que rien n'est installé.

    Le relevé est SORTI de la classe parce que l'écran de réglages en a besoin
    sans charger Kokoro : instancier le moteur pour peupler une liste
    déroulante ferait payer le chargement du modèle à l'ouverture d'un onglet.

    On parcourt tout le cache à chaque ouverture du déroulé, et c'est assumé :
    mesuré à 25 ms sur ce poste, cache pyannote compris. Une liste figée au
    montage aurait ignoré la voix téléchargée entre-temps — le défaut que
    `postcommand` corrige déjà pour les micros.
    """
    base = Path(racine) if racine else racine_installation()
    caches, vus = [], set()
    for candidat in (os.environ.get("HF_HUB_CACHE"), os.environ.get("HF_HOME"),
                     base / "models" / "huggingface",
                     Path.home() / ".cache" / "huggingface"):
        if not candidat:
            continue
        d = Path(candidat)
        # `HF_HUB_CACHE` désigne déjà le `hub`, `HF_HOME` son parent.
        d = d if d.name == "hub" else d / "hub"
        cle = str(d).lower()
        if cle not in vus:
            vus.add(cle)
            caches.append(d)
    noms: set[str] = set()
    for cache in caches:
        try:
            noms.update(f.stem for f in cache.rglob("*.pt")
                        if f.parent.name == "voices")
        except Exception:                                     # noqa: BLE001
            # Un cache illisible n'est pas une panne : les autres répondent, et
            # une liste vide se dit à l'écran.
            continue
    return sorted(noms)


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
        """Les voix en cache — le MÊME relevé que la liste déroulante.

        Deux relevés qui divergeraient feraient choisir à l'écran une voix que
        le moteur ne trouve pas : le réglage aurait l'air posé, et la synthèse
        échouerait au premier mot.
        """
        return voix_kokoro_en_cache()

    def signature(self) -> str:
        return f"{KOKORO}:{self.voix_reglee}"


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
        self._nom_voix = Path(chemin).stem
        self.journal.info("🔊 Piper chargé (%s)", Path(chemin).name)

    def signature(self) -> str:
        return f"{PIPER}:{self._nom_voix}"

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

    def signature(self) -> str:
        # XTTS CLONE une voix : c'est le fichier de référence qui décide du
        # timbre, pas le moteur. Sans référence, il garde la sienne.
        return f"{XTTS}:{Path(self._reference).stem or 'origine'}"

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
