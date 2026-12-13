#!/usr/bin/env python3
"""
Script de transcription audio avec diarisation de speakers.

Usage:
    python transcribe_audio_file.py <audio_file> [output_file]

Description:
    Ce script charge un fichier audio complet, effectue une diarisation des speakers
    avec Pyannote, puis transcrit l'audio avec Whisper-faster en tenant compte des
    segments de parole détectés. Le résultat est un fichier markdown avec timestamps
    et identification des speakers.

Exemple:
    python transcribe_audio_file.py meeting.wav transcription.md
"""

import argparse
import logging
import os
import sys
from pathlib import Path
from datetime import timedelta
from typing import List, Tuple, Dict

import numpy as np
import torch

# Configuration du logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class AudioTranscriber:
    """Classe pour transcription audio avec diarisation de speakers."""

    def __init__(self, device: str = None):
        """
        Initialise les modèles Pyannote et Whisper.

        Args:
            device: 'cuda' ou 'cpu'. Si None, détecte automatiquement.
        """
        if device is None:
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        else:
            self.device = device

        logger.info(f"Using device: {self.device}")

        # Configurer le cache local pour Pyannote
        pyannote_cache = Path(__file__).parent / "models" / "huggingface"
        pyannote_cache.mkdir(parents=True, exist_ok=True)
        os.environ['HF_HOME'] = str(pyannote_cache)

        # Charger Whisper AVANT d'activer le mode offline
        # (pour permettre le téléchargement initial si nécessaire)
        self._load_whisper()

        # Activer le mode offline APRÈS le chargement de Whisper
        # (uniquement pour Pyannote qui est déjà téléchargé)
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'

        # Charger Pyannote
        self._load_pyannote()

    def _load_pyannote(self):
        """Charge le modèle Pyannote pour la diarisation."""
        logger.info("Loading Pyannote speaker diarization model...")
        try:
            from pyannote.audio import Pipeline

            self.diarization_pipeline = Pipeline.from_pretrained(
                "pyannote/speaker-diarization-3.1"
            )

            # Déplacer sur le device approprié
            if self.device == "cuda":
                self.diarization_pipeline.to(torch.device("cuda"))

            logger.info("✅ Pyannote model loaded successfully")
        except Exception as e:
            logger.error(f"❌ Failed to load Pyannote model: {e}")
            logger.error("Make sure to run: python download_pyannote.py")
            raise

    def _load_whisper(self):
        """Charge le modèle Whisper pour la transcription."""
        logger.info("Loading Whisper model (faster-whisper)...")
        try:
            from faster_whisper import WhisperModel

            # Chercher d'abord un modèle local
            local_model_path = Path(__file__).parent / "models" / "whisper-fast"

            if local_model_path.exists():
                # Utiliser le modèle local déjà téléchargé
                model_path = str(local_model_path)
                logger.info(f"Using local Whisper model: {model_path}")
            else:
                # Fallback: télécharger le modèle "medium"
                model_path = "medium"
                logger.info(f"Local model not found, will download '{model_path}' (~1.5 GB)")

            self.whisper_model = WhisperModel(
                model_path,
                device=self.device,
                compute_type="float16" if self.device == "cuda" else "int8"
            )

            logger.info(f"✅ Whisper model loaded successfully")
        except Exception as e:
            logger.error(f"❌ Failed to load Whisper model: {e}")
            logger.error("Install with: pip install faster-whisper")
            raise

    def load_audio(self, audio_path: str) -> Tuple[np.ndarray, int]:
        """
        Charge un fichier audio et le convertit au format attendu.

        Args:
            audio_path: Chemin vers le fichier audio

        Returns:
            Tuple (audio_array, sample_rate)
        """
        logger.info(f"Loading audio file: {audio_path}")

        try:
            import librosa

            # Charger l'audio avec librosa (convertit automatiquement au bon format)
            # Pyannote et Whisper attendent du 16kHz mono
            audio_array, sample_rate = librosa.load(audio_path, sr=16000, mono=True)

            duration = len(audio_array) / sample_rate
            logger.info(f"✅ Audio loaded: {duration:.1f}s @ {sample_rate}Hz")

            return audio_array, sample_rate

        except Exception as e:
            logger.error(f"❌ Failed to load audio: {e}")
            logger.error("Install librosa with: pip install librosa")
            raise

    def diarize(self, audio_array: np.ndarray, sample_rate: int = 16000) -> List[Tuple[float, float, str]]:
        """
        Effectue la diarisation sur l'audio complet.

        Args:
            audio_array: Tableau numpy de l'audio
            sample_rate: Fréquence d'échantillonnage

        Returns:
            Liste de tuples (start_time, end_time, speaker_label)
        """
        logger.info("Starting speaker diarization...")

        # Convertir en tenseur PyTorch
        waveform = torch.from_numpy(audio_array).unsqueeze(0).float()

        # Créer le dict audio pour Pyannote
        audio_dict = {
            'waveform': waveform,
            'sample_rate': sample_rate
        }

        # Lancer la diarisation
        diarization = self.diarization_pipeline(audio_dict)

        # Extraire l'annotation
        if hasattr(diarization, 'speaker_diarization'):
            annotation = diarization.speaker_diarization
        elif hasattr(diarization, 'exclusive_speaker_diarization'):
            annotation = diarization.exclusive_speaker_diarization
        else:
            annotation = diarization

        # Convertir en liste de segments
        segments = []
        for segment, track, speaker in annotation.itertracks(yield_label=True):
            segments.append((segment.start, segment.end, speaker))

        logger.info(f"✅ Diarization complete: {len(segments)} segments found")

        # Afficher les speakers détectés
        unique_speakers = set(speaker for _, _, speaker in segments)
        logger.info(f"   Speakers detected: {', '.join(sorted(unique_speakers))}")

        return segments

    def transcribe_segment(self, audio_array: np.ndarray, start_time: float, end_time: float,
                          sample_rate: int = 16000) -> str:
        """
        Transcrit un segment audio spécifique.

        Args:
            audio_array: Tableau numpy de l'audio complet
            start_time: Temps de début du segment (secondes)
            end_time: Temps de fin du segment (secondes)
            sample_rate: Fréquence d'échantillonnage

        Returns:
            Texte transcrit
        """
        # Extraire le segment audio
        start_sample = int(start_time * sample_rate)
        end_sample = int(end_time * sample_rate)
        segment_audio = audio_array[start_sample:end_sample]

        # Whisper-faster attend un tableau numpy float32
        segment_audio = segment_audio.astype(np.float32)

        # Transcription avec Whisper
        segments, info = self.whisper_model.transcribe(
            segment_audio,
            language="fr",  # Forcer le français
            beam_size=5,
            vad_filter=True,  # Filtre de détection de voix
            vad_parameters=dict(min_silence_duration_ms=500)
        )

        # Concaténer tous les segments de texte
        text = " ".join(segment.text.strip() for segment in segments)

        return text

    def transcribe_full_audio(self, audio_array: np.ndarray, sample_rate: int = 16000) -> List[Dict]:
        """
        Transcrit l'audio complet avec Whisper et retourne tous les segments avec timestamps.

        Args:
            audio_array: Tableau numpy de l'audio
            sample_rate: Fréquence d'échantillonnage

        Returns:
            Liste de dictionnaires avec start, end, text
        """
        logger.info("Transcribing full audio with Whisper...")

        # Whisper-faster attend un tableau numpy float32
        audio_array = audio_array.astype(np.float32)

        # Transcription complète
        segments, info = self.whisper_model.transcribe(
            audio_array,
            language="fr",
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500)
        )

        # Extraire tous les segments avec leurs timestamps
        whisper_segments = []
        for segment in segments:
            whisper_segments.append({
                'start': segment.start,
                'end': segment.end,
                'text': segment.text.strip()
            })

        logger.info(f"✅ Whisper transcription complete: {len(whisper_segments)} segments")
        return whisper_segments

    def assign_speakers_to_segments(self, whisper_segments: List[Dict], speaker_segments: List[Tuple]) -> List[Dict]:
        """
        Associe chaque segment Whisper au speaker correspondant basé sur le temps.

        Args:
            whisper_segments: Liste de segments Whisper (start, end, text)
            speaker_segments: Liste de segments speaker (start, end, speaker)

        Returns:
            Liste de segments avec speaker assigné
        """
        logger.info("Assigning speakers to transcription segments...")

        result = []
        for wseg in whisper_segments:
            # Trouver le speaker qui parle au milieu de ce segment Whisper
            mid_time = (wseg['start'] + wseg['end']) / 2

            # Trouver le segment de speaker qui contient ce temps
            assigned_speaker = "Unknown"
            for s_start, s_end, speaker in speaker_segments:
                if s_start <= mid_time <= s_end:
                    assigned_speaker = speaker
                    break

            result.append({
                'start': wseg['start'],
                'end': wseg['end'],
                'speaker': assigned_speaker,
                'text': wseg['text']
            })

        logger.info(f"✅ Speaker assignment complete: {len(result)} segments")
        return result

    def transcribe_with_speakers(self, audio_path: str, output_path: str = None):
        """
        Transcrit un fichier audio complet avec identification des speakers.

        Args:
            audio_path: Chemin vers le fichier audio
            output_path: Chemin du fichier markdown de sortie (optionnel)
        """
        # Charger l'audio
        audio_array, sample_rate = self.load_audio(audio_path)

        # 1. Diarisation avec Pyannote (qui parle quand)
        speaker_segments = self.diarize(audio_array, sample_rate)

        # 2. Transcription complète avec Whisper (découpage intelligent en phrases)
        whisper_segments = self.transcribe_full_audio(audio_array, sample_rate)

        # 3. Fusion: assigner les speakers aux segments Whisper
        transcriptions = self.assign_speakers_to_segments(whisper_segments, speaker_segments)

        logger.info(f"✅ Processing complete: {len(transcriptions)} segments")

        # Générer le markdown
        markdown = self._generate_markdown(transcriptions, audio_path)

        # Sauvegarder ou afficher
        if output_path:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(markdown)
            logger.info(f"✅ Transcription saved to: {output_path}")
        else:
            print("\n" + "="*80)
            print(markdown)
            print("="*80)

        return transcriptions

    def _generate_markdown(self, transcriptions: List[Dict], audio_path: str) -> str:
        """
        Génère un fichier markdown à partir des transcriptions.

        Args:
            transcriptions: Liste de dictionnaires avec start, end, speaker, text
            audio_path: Chemin du fichier audio source

        Returns:
            Contenu markdown
        """
        lines = []

        # En-tête
        lines.append(f"# Transcription: {Path(audio_path).name}")
        lines.append("")
        lines.append(f"**Date**: {self._get_current_datetime()}")
        lines.append(f"**Fichier source**: `{audio_path}`")

        # Statistiques
        if transcriptions:
            duration = transcriptions[-1]['end']
            speakers = set(t['speaker'] for t in transcriptions)
            lines.append(f"**Durée**: {self._format_time(duration)}")
            lines.append(f"**Speakers**: {len(speakers)} ({', '.join(sorted(speakers))})")

        lines.append("")
        lines.append("---")
        lines.append("")

        # Transcription
        lines.append("## Transcription")
        lines.append("")

        for trans in transcriptions:
            time_range = f"{self._format_time(trans['start'])} - {self._format_time(trans['end'])}"
            speaker = trans['speaker']
            text = trans['text']

            lines.append(f"### [{time_range}] **{speaker}**")
            lines.append("")
            lines.append(text)
            lines.append("")

        return "\n".join(lines)

    @staticmethod
    def _format_time(seconds: float) -> str:
        """Formate un temps en secondes au format HH:MM:SS."""
        td = timedelta(seconds=seconds)
        hours = td.seconds // 3600
        minutes = (td.seconds % 3600) // 60
        secs = td.seconds % 60

        if hours > 0:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        else:
            return f"{minutes:02d}:{secs:02d}"

    @staticmethod
    def _get_current_datetime() -> str:
        """Retourne la date et heure actuelle formatée."""
        from datetime import datetime
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    """Point d'entrée du script."""
    parser = argparse.ArgumentParser(
        description="Transcription audio avec diarisation de speakers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemples:
  python transcribe_audio_file.py meeting.wav
  python transcribe_audio_file.py meeting.mp3 transcription.md
  python transcribe_audio_file.py audio.wav output.md --device cuda
        """
    )

    parser.add_argument(
        "audio_file",
        help="Chemin vers le fichier audio à transcrire"
    )

    parser.add_argument(
        "output_file",
        nargs="?",
        help="Chemin du fichier markdown de sortie (optionnel, affiche à l'écran sinon)"
    )

    parser.add_argument(
        "--device",
        choices=["cuda", "cpu"],
        help="Device à utiliser (détection automatique par défaut)"
    )

    args = parser.parse_args()

    # Vérifier que le fichier existe
    if not Path(args.audio_file).exists():
        logger.error(f"❌ File not found: {args.audio_file}")
        sys.exit(1)

    # Créer le transcripteur
    try:
        transcriber = AudioTranscriber(device=args.device)
    except Exception as e:
        logger.error(f"❌ Failed to initialize transcriber: {e}")
        sys.exit(1)

    # Lancer la transcription
    try:
        transcriber.transcribe_with_speakers(args.audio_file, args.output_file)
    except KeyboardInterrupt:
        logger.info("\n⚠️  Interrupted by user")
        sys.exit(130)
    except Exception as e:
        logger.error(f"❌ Transcription failed: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
