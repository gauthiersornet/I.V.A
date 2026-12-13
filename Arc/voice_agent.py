#!/usr/bin/env python3
"""
Agent vocal full-duplex avec barge-in (interruption en cours de parole).

Pipeline temps réel :

    Micro ──► Silero VAD ──► SpeakerGate (embedding) ──► décision barge-in
      │                         ç)=                             │
      └─► [parole utilisateur] ──► Whisper turbo ──► texte   │
                                                      │       │
                                              FakeLLM (stream phrase/phrase)
                                                      │
                                          XTTS-v2 streaming ──► lecture audio
                                                      ▲                │
                                                      └── interruptible ┘

Idée clé (barge-in sur haut-parleurs) :
    Le micro réentend la voix du TTS (écho). Plutôt que de l'annulation
    d'écho (AEC), on utilise un embedding de speaker pour savoir SI la voix
    captée est celle du TTS (→ écho, on ignore) ou celle de l'utilisateur
    (→ vraie interruption, on coupe le TTS).

    ⚠️  Pour que ça marche, la voix clonée du TTS doit être DIFFÉRENTE de
        la voix de l'utilisateur. Si tu clones ta propre voix, l'embedding
        ne pourra pas les distinguer.

États :
    LISTENING  : on accumule la parole de l'utilisateur jusqu'au silence
    THINKING   : transcription + appel LLM (ici simulé)
    SPEAKING   : synthèse + lecture, tout en surveillant un barge-in

Usage :
    python voice_agent.py run --speaker-ref voix_tts.wav
    python voice_agent.py --list-devices
    python voice_agent.py test-tts --speaker-ref voix_tts.wav --text "Bonjour."
    python voice_agent.py test-mic            # vérifie VAD + transcription seuls
    python voice_agent.py run --agent --tts kokoro                    # voix : voices/ (Assistant.wav + <Prénom>.wav)
    python voice_agent.py run --agent --tts kokoro --add-user Lucas   # enregistre un nouvel interlocuteur au démarrage
    python voice_agent.py run --llm copilot --copilot-account PNex0000@chr-orleans.fr --tts kokoro --streaming-stt --beam-size 5
    python voice_agent.py calibrate --tts kokoro

Ce script est un PROTOTYPE : les seuils (barge-in, silence, similarité) sont
à régler sur ta machine et ton acoustique. Voir la dataclass Config.
"""

import argparse
import collections
import ctypes
import json
import logging
import os
import queue
import re
import struct
import sys
import threading
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, List, Optional

import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("voice_agent")


# phonemizer-fork (G2P de kokoro) log ses avertissements sur le logger RACINE
# → on les jette au niveau du handler, quel que soit l'émetteur.
class _DropPhonemizerNoise(logging.Filter):
    _PAT = ("language switch", "utterances containing", "extra phones",
            "words count mismatch", "phoneset", "remove-flags")

    def filter(self, record):
        return not any(p in record.getMessage() for p in self._PAT)


for _h in logging.getLogger().handlers:
    _h.addFilter(_DropPhonemizerNoise())

# Console Windows : éviter les crashs d'encodage sur emojis/accents (cp1252).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).parent

# Centraliser tous les modèles sous models/ (cohérent avec transcribe_audio_file.py).
# À définir AVANT l'import de TTS / pyannote.
#   - TTS_HOME : où Coqui range XTTS-v2 (~1.8 Go) -> models/tts/
#   - HF_HOME  : cache Hugging Face (réutilise pyannote déjà téléchargé) -> models/huggingface/
_TTS_HOME = ROOT / "models" / "tts"
_HF_HOME = ROOT / "models" / "huggingface"
_TTS_HOME.mkdir(parents=True, exist_ok=True)
_HF_HOME.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("TTS_HOME", str(_TTS_HOME))
os.environ.setdefault("HF_HOME", str(_HF_HOME))
# Accepter la licence non-commerciale (CPML) de XTTS sans invite interactive.
# (XTTS bloque sinon sur un prompt [y/n] au 1er téléchargement.)
os.environ.setdefault("COQUI_TOS_AGREED", "1")
# Couper l'avertissement Hugging Face sur les symlinks Windows (sans gravité).
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

# ----------------------------------------------------------------------------
# CONFIDENTIALITÉ — aucune statistique d'usage ne doit sortir du poste.
# pyannote, transformers et huggingface_hub remontent par défaut des données
# d'usage (modèle chargé, version, plateforme). En contexte sensible (santé,
# poste utilisateur), on les coupe AVANT tout import de ces bibliothèques.
# VOICEAGENT_OFFLINE=1 va plus loin : plus AUCUNE requête vers Hugging Face
# (les modèles doivent alors être déjà en cache dans models/huggingface).
# ----------------------------------------------------------------------------
for _var in ("HF_HUB_DISABLE_TELEMETRY",   # télémétrie huggingface_hub
             "DISABLE_TELEMETRY",          # ancien nom, encore lu
             "DO_NOT_TRACK",               # convention inter-outils
             "HF_HUB_DISABLE_IMPLICIT_TOKEN",  # n'envoie pas le token au hub
             "BITSANDBYTES_NOWELCOME"):
    os.environ.setdefault(_var, "1")
if os.environ.get("VOICEAGENT_OFFLINE", "").lower() in ("1", "true", "yes"):
    for _var in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        os.environ[_var] = "1"

# Filtres globaux (valables dans tous les threads) pour les warnings torch de kokoro.
warnings.filterwarnings("ignore", message=r".*dropout option adds dropout.*")
warnings.filterwarnings("ignore", message=r".*weight_norm.*is deprecated.*")
SR = 16000          # fréquence de travail pour micro / VAD / Whisper / embeddings
FRAME = 512         # taille de frame Silero @ 16 kHz (~32 ms)
TTS_SR = 24000      # XTTS produit du 24 kHz


# ----------------------------------------------------------------------------
# Modèles Claude disponibles (Agent SDK). On sélectionne par INDEX dans cette
# table (Config.claude_model_index / flag --model). (id, libellé pour l'aide.)
# ----------------------------------------------------------------------------
CLAUDE_MODELS = [
    ("claude-opus-5",           "Opus 5 — le plus capable (raisonnement max, latence +)"),
    ("claude-sonnet-5",           "Sonnet 5 — équilibre qualité / latence"),
    ("claude-haiku-4-5-20251001", "Haiku 4.5 — le plus rapide (idéal vocal temps réel)"),
    ("claude-fable-5",            "Fable 5 — famille Claude 5"),
]
DEFAULT_MODEL_INDEX = 1   # 1 = Sonnet 5


def fetch_available_models(api_key: Optional[str] = None,
                           timeout: float = 10.0) -> List[tuple]:
    """Liste des modèles servie par Anthropic — [(id, libellé)].

    Passe par l'API REST `/v1/models`, qui exige une CLÉ API : en forfait Max
    (`claude login`), aucun jeton n'est disponible côté client, on reste alors
    sur la table intégrée. Rend une liste vide en cas d'échec (jamais d'erreur
    bloquante : le choix du modèle doit rester possible hors ligne).
    """
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        logger.info("ℹ️  Liste des modèles : pas de clé API (forfait Max) → "
                    "table intégrée.")
        return []
    try:
        import httpx
        r = httpx.get("https://api.anthropic.com/v1/models",
                      headers={"x-api-key": key,
                               "anthropic-version": "2023-06-01"},
                      params={"limit": 100}, timeout=timeout)
        r.raise_for_status()
        modeles = [(m["id"], m.get("display_name") or m["id"])
                   for m in r.json().get("data", [])]
        logger.info(f"🌐 {len(modeles)} modèle(s) récupéré(s) chez Anthropic.")
        return modeles
    except Exception as e:
        logger.warning(f"Liste des modèles indisponible ({e}) → table intégrée.")
        return []


def refresh_model_table(api_key: Optional[str] = None) -> List[tuple]:
    """Complète CLAUDE_MODELS avec ce que sert l'API (les entrées connues
    gardent leur libellé et leur ordre : les index restent stables)."""
    distants = fetch_available_models(api_key)
    if not distants:
        return CLAUDE_MODELS
    connus = {mid for mid, _d in CLAUDE_MODELS}
    for mid, libelle in distants:
        if mid not in connus:
            CLAUDE_MODELS.append((mid, libelle))
    return CLAUDE_MODELS


def resolve_model(value: str) -> int:
    """Index dans CLAUDE_MODELS depuis un INDEX (« 3 ») ou un NOM, même partiel
    (« fable », « claude-fable-5 », « sonnet »). Insensible à la casse."""
    v = str(value).strip().lower()
    if v.isdigit():
        i = int(v)
        if 0 <= i < len(CLAUDE_MODELS):
            return i
        raise ValueError(f"index {i} hors table (0..{len(CLAUDE_MODELS) - 1})")
    matches = [i for i, (mid, _d) in enumerate(CLAUDE_MODELS) if v in mid.lower()]
    if len(matches) == 1:
        return matches[0]
    ids = ", ".join(mid for mid, _d in CLAUDE_MODELS)
    if not matches:
        raise ValueError(f"aucun modèle ne correspond à « {value} » ; disponibles : {ids}")
    ambigus = ", ".join(CLAUDE_MODELS[i][0] for i in matches)
    raise ValueError(f"« {value} » est ambigu ({ambigus}) — précise davantage.")


# ----------------------------------------------------------------------------
# Configuration (seuils à régler)
# ----------------------------------------------------------------------------
@dataclass
class Config:
    # --- VAD / segmentation ---
    vad_threshold: float = 0.5          # proba de parole au-dessus = voix
    # SENSIBILITÉ DU MICRO : niveau (dBFS) en dessous duquel un chunk est
    # ignoré, avant même la VAD. Coupe le souffle, la ventilation, une
    # conversation lointaine. −60 ≈ ne coupe presque rien ; −40 est sévère.
    # (l'onglet Périphériques affiche le niveau en direct pour le régler)
    mic_gate_db: float = -55.0
    silence_ms: int = 1500              # silence pour clore une phrase (monte si ça te coupe en pleine phrase)
    # Durée minimale de PAROLE EFFECTIVE (uniquement les frames où la VAD voit
    # de la voix — le silence de fin n'est PAS compté) pour valider une phrase
    # SANS vérification. En dessous, zone GRISE (cf. min_speech_hard_ms) :
    # Whisper transcrit et tranche — « oui » ressort en texte, une toux en vide.
    min_speech_ms: int = 400
    # Plancher DUR : en dessous, toujours du bruit (même pas transcrit).
    # Entre les deux seuils, un « oui » / « stop » sec (~200-300 ms) passe.
    min_speech_hard_ms: int = 150

    # --- Fin de tour SÉMANTIQUE (LiveKit turn-detector, models/run-detector) ---
    # Complète le timer de silence : à silence_ms, la transcription est évaluée
    # par le modèle ; si la phrase semble INCOMPLÈTE (« et ensuite il faudrait… »),
    # on attend eou_patience_ms au lieu de clore. Jamais plus rapide que
    # silence_ms, jamais plus lent que eou_patience_ms.
    use_turn_detector: bool = True      # auto-désactivé si modèle/deps absents
    turn_detector_path: str = str(ROOT / "models" / "run-detector")
    eou_threshold: float = 0.01         # p(fin de tour) sous laquelle on prolonge
    eou_patience_ms: int = 2500         # attente max quand la phrase semble incomplète

    # --- STT incrémental (--streaming-stt) ---
    # Whisper ne stream pas nativement : on émule en découpant la parole aux
    # micro-pauses et en transcrivant chaque segment EN FOND pendant que
    # l'utilisateur continue. Latence finale = transcription du DERNIER segment
    # seulement (au lieu de toute la demande d'un coup).
    streaming_stt: bool = False
    stt_chunk_silence_ms: int = 350     # micro-pause qui clôt un segment (< silence_ms !)
    stt_chunk_min_speech_ms: int = 900  # parole mini d'un segment (évite les miettes sans contexte)
    # Largeur de recherche Whisper. None = auto : 1 en mode streaming (2-3×
    # plus rapide sur CPU, précision quasi identique en FR courant), 5 sinon.
    stt_beam_size: Optional[int] = None

    # --- Barge-in ---
    bargein_window_ms: int = 600        # audio accumulé avant de juger qui parle
    bargein_speech_frames: int = 6      # frames de voix consécutives pour réagir
    # Pause RÉFLEXE : dès cette durée de parole utilisateur, le TTS se TAIT
    # (pause réversible — la génération LLM et la synthèse continuent en fond).
    # 0 = pause réflexe DÉSACTIVÉE (seule la coupure ferme reste).
    bargein_pause_ms: int = 700
    # Parole EFFECTIVE minimale (frames de voix, silence non compté) avant de
    # couper POUR DE BON. En dessous, si l'utilisateur se tait, la lecture
    # REPREND en rejouant la phrase interrompue depuis son début : un « oui »,
    # un « mhm » ou un bruit bref ne coûtent plus la réponse.
    bargein_min_speech_ms: int = 3000
    # Seuil de coupure quand l'agent est SILENCIEUX de lui-même (pause outils/
    # réflexion du LLM, entre deux phrases) : plus court que bargein_min_speech_ms
    # (la main revient plus vite à l'utilisateur) mais assez long pour qu'un
    # bruit de 0,4 s ne tue pas la réponse en cours de génération.
    bargein_silent_min_ms: int = 1200
    # Anti-oscillation de la pause réflexe : une pause annulée (bruit bref,
    # écho) = fausse alerte. Après chaque fausse alerte, plus aucune pause
    # pendant le cooldown ; au-delà du plafond, la pause réflexe est coupée
    # pour le RESTE du tour (la coupure ferme bargein_min_speech_ms reste
    # active). Évite le « pause/reprise/pause/reprise » en boucle quand le mic
    # réentend la phrase rejouée ou un bruit récurrent.
    bargein_pause_cooldown_ms: int = 1500
    bargein_max_false_pauses: int = 2
    # Après avoir coupé le TTS, on marque souvent une pause (le temps de
    # formuler) AVANT de poursuivre. Tant que la parole n'a pas (re)pris, on
    # tolère ce silence d'amorçage plus long ; ensuite on repasse à silence_ms.
    bargein_tail_patience_ms: int = 2500
    # similarité cosinus à la voix du TTS en-dessous de laquelle on considère
    # que c'est l'utilisateur (donc interruption). À calibrer.
    bargein_similarity_max: float = 0.40
    # Mode DUEL (voix utilisateur(s) présentes dans voices_dir) : un chunk est
    # attribué à la voix dont il est le plus proche. Δ = sim(meilleur user) −
    # sim(TTS) ; |Δ| sous cette marge = DOUTE → on attend plus d'audio.
    bargein_contrast_margin: float = 0.10

    # AEC matérielle (ex. ReSpeaker XVF3800/XVF-3000) : l'écho TTS est déjà
    # annulé par la puce -> on déclenche le barge-in sur la VAD, et l'embedding
    # ne sert plus qu'à rejeter un éventuel écho résiduel très net.
    aec_hardware: bool = False
    echo_veto_similarity: float = 0.65  # au-dessus = on suppose un écho résiduel
    # L'Assistant n'est suspecté d'écho que PENDANT sa lecture et juste après
    # (traîne de réverbération). Passé ce délai de silence, plus d'écho possible.
    echo_guard_s: float = 1.5

    # SpeakerGate (embedding pyannote). Désactivable : avec une AEC matérielle
    # il est souvent inutile, et le couper évite de charger pyannote.
    use_speaker_gate: bool = True

    # RÉPERTOIRE DES VOIX DE RÉFÉRENCE (--voices-dir). Contenu :
    #   Assistant.wav → empreinte de la voix de synthèse (auto-générée si
    #                   absente ; remplacée par l'écho réel après `calibrate`)
    #   <Prénom>.wav  → une empreinte PAR INTERLOCUTEUR (Gauthier.wav,
    #                   Lucas.wav…), enregistrées au micro au 1er lancement.
    # ≥1 voix utilisateur → mode DUEL (attribution au plus proche) ; s'il y a
    # PLUSIEURS interlocuteurs, le nom du locuteur identifié est transmis à
    # Claude en préfixe de chaque message ([Locuteur : Gauthier]).
    # --- Diarisation EN LIGNE (plusieurs interlocuteurs dans un même énoncé) ---
    # Le locuteur est suivi au fil de la capture : l'audio est DÉCOUPÉ quand il
    # change, chaque tronçon part séparément à Whisper, et le message envoyé au
    # LLM intercale « [Locuteur : X] » pour qu'il sache qui dit quoi.
    diarize: bool = True
    # Fenêtre d'analyse : plus elle est longue, plus l'empreinte est stable
    # (une fenêtre courte donne des embeddings bruités → faux « inconnus »).
    speaker_window_ms: int = 1200
    # Prime au locuteur COURANT (il est le plus probable), décroissante avec le
    # silence qui précède : continuité de phrase ≈ prime pleine ; nouvelle
    # phrase après une pause ≈ prime réduite ; long silence ≈ plus de prime.
    speaker_inertia: float = 0.20
    speaker_inertia_tau_s: float = 3.0  # constante de décroissance (secondes)
    # Prime de CONTINUITÉ D'ÉCHANGE : celui qui parlait au tour précédent reste
    # le plus probable au tour suivant (une conversation change rarement de
    # locuteur d'un énoncé à l'autre).
    speaker_carryover: float = 0.10
    # En cas de doute on n'acte RIEN : il faut N fenêtres concordantes pour
    # changer de locuteur — sauf écart franc (speaker_switch_margin).
    speaker_switch_votes: int = 2
    speaker_switch_margin: float = 0.10
    # Supposer QUELQU'UN D'AUTRE demande autant de preuves : N fenêtres
    # consécutives où rien de connu ne ressemble, inertie comprise.
    new_voice_votes: int = 3
    speaker_min_segment_ms: int = 700   # tronçon plus court = fusionné au voisin

    voices_dir: str = str(ROOT / "voices")
    # Interlocuteurs à ENREGISTRER au démarrage (--add-user Prénom, répétable).
    add_users: List[str] = field(default_factory=list)
    # DÉTECTION DE NOUVELLES VOIX (« stage ») : une voix qui n'est ni
    # l'Assistant ni un interlocuteur connu est suivie — sa signature,
    # calculée au premier énoncé douteux, est recalculée à chaque énoncé qui
    # lui est attribué. À new_voice_stage_s de parole stable :
    #   auto_detect_speakers=True  → enrôlée automatiquement (« InvitéN ») ;
    #   auto_detect_speakers=False → confirmation demandée (GUI) / simple log.
    auto_detect_speakers: bool = False
    # Une voix hors carnet n'est pas ignorée : elle est SUIVIE. Sa signature
    # s'affine à chaque tronçon qu'on lui réattribue, et les tronçons déjà
    # retenus sont revérifiés contre la signature affinée (un tronçon qui ne
    # colle plus est rendu). Elle est « prête » entre stage_min_s (signature
    # très cohérente) et stage_max_s (cohérence moyenne) de parole cumulée.
    new_voice_stage_s: float = 6.0          # = stage_min_s (compat)
    voice_stage_max_s: float = 8.0
    voice_chunk_keep_min: float = 0.35      # cohérence mini d'un tronçon retenu
    voice_transient_match: float = 0.35     # similarité pour reconnaître un « inconnu »
    # Seuil de CRÉATION d'une voix : bien plus bas que la reconnaissance. Entre
    # les deux, on RACCROCHE à la voix connue la plus proche plutôt que de
    # supposer un inconnu — une même personne varie beaucoup (intonation,
    # distance au micro, fatigue) et ne doit pas se dédoubler.
    new_voice_max_similarity: float = 0.15
    voice_forget_s: float = 900.0           # oubli d'une voix hors carnet inactive
    user_similarity_min: float = 0.45   # même locuteur ≈ 0.5-0.7 ; autre voix < 0.3

    # --- Confidentialité ---
    # Mode HORS LIGNE strict pour les modèles locaux : aucune requête vers
    # Hugging Face (ni vérification, ni téléchargement, ni statistique). Les
    # modèles doivent déjà être dans models/huggingface. La télémétrie est de
    # toute façon coupée en permanence (cf. en-tête du fichier).
    offline_models: bool = True

    # --- Interface ---
    # Mode avancé : affiche les seuils de barge-in, le choix du modèle Whisper
    # et les réglages fins de diarisation. Par défaut, l'interface reste sobre.
    expert_mode: bool = False

    # --- CERVEAU VOCAL servi localement (llm_backend « llamacpp » / « openai ») ---
    # Aucune donnée ne sort du poste. Sert de repli quand le forfait est épuisé,
    # de mode hors ligne, ou de cerveau à part entière.
    # Ces réglages sont ceux du CERVEAU VOCAL uniquement : le LLM spécialisé a
    # les siens (local_*, plus bas) et se configure indépendamment. Quand les
    # deux désignent le même GGUF, il n'est chargé qu'une fois (cf. LlamaPool).
    llm_model_path: str = str(ROOT / "models" / "llm")   # .gguf ou dossier
    llm_n_ctx: int = 4096
    llm_max_tokens: int = 400
    llm_temperature: float = 0.7
    llm_threads: int = 0                # 0 = auto (cœurs physiques)
    # Point d'accès compatible OpenAI (llama-server, vLLM, Ollama, LM Studio…)
    # utilisé par llm_backend == "openai".
    llm_api_base: Optional[str] = None
    llm_api_model: str = "local"
    llm_api_key: Optional[str] = None   # souvent facultative en local

    # --- Placement GPU / CPU (VRAM) ---
    # « auto » : le planificateur décide selon la VRAM RÉELLEMENT libre, dans
    # l'ordre d'utilité (STT et LLM d'abord). Sur une machine sans GPU ou avec
    # peu de VRAM, tout bascule en RAM système sans intervention.
    device_stt: str = "auto"        # auto | cuda | cpu
    device_diar: str = "auto"       # embeddings + segmentation de locuteurs
    device_tts: str = "auto"
    device_llm: str = "auto"        # cerveau vocal servi par llama.cpp
    device_helper: str = "auto"     # LLM spécialisé (sans objet s'il est mutualisé)
    # Marge de VRAM laissée libre : le pilote, l'affichage et les pics
    # d'inférence en ont besoin. En dessous, on ne charge plus sur GPU.
    vram_reserve_mb: int = 900
    # Coût VRAM estimé par composant (Mo) — sert à décider AVANT de charger.
    vram_cost_mb: dict = field(default_factory=lambda: {
        "stt": 1600, "diar": 250, "tts": 500, "llm": 4500, "helper": 2000})

    # --- Modèles ---
    whisper_path: str = str(ROOT / "models" / "whisper-fast-turbo")
    embedding_model: str = "pyannote/wespeaker-voxceleb-resnet34-LM"
    language: str = "fr"
    device: Optional[str] = None        # None = auto

    # --- CERVEAU VOCAL : qui répond à l'interlocuteur ---
    # C'est le PREMIER des deux LLM. Le second (LLM spécialisé, local_llm_mode
    # plus bas) ne parle jamais : il pré/post-traite autour de celui-ci.
    # "none"    : AUCUN cerveau — transcription + identification des locuteurs
    #             seules (dictée, compte rendu de réunion). Rien ne sort du poste.
    # "claude"  : Agent SDK — forfait Max (`claude login`) ou clé API (api_key).
    # "copilot" : M365 Copilot piloté par Playwright (cf. copilot_playwright.py).
    # "llamacpp": GGUF embarqué dans le processus (llama-cpp-python).
    # "openai"  : API compatible OpenAI — llama-server, Ollama, vLLM, LM Studio.
    # "fake"    : réponses bateau, pour tester la chaîne audio.
    llm_backend: str = "fake"
    claude_model_index: int = DEFAULT_MODEL_INDEX  # index dans CLAUDE_MODELS ; voir --model
    # Identifiant retenu (prime sur l'index) : la liste des modèles peut
    # s'allonger — un index ne désigne alors plus le même modèle.
    claude_model_id: Optional[str] = None

    @property
    def claude_model(self) -> str:
        """Id du modèle Claude retenu (par identifiant, sinon par index)."""
        if self.claude_model_id:
            return self.claude_model_id
        i = min(max(self.claude_model_index, 0), len(CLAUDE_MODELS) - 1)
        return CLAUDE_MODELS[i][0]
    agent_mode: bool = False            # True = Claude avec outils (recherche web + code Python local)
    agent_workdir: str = str(ROOT / "agent_workspace")  # dossier de travail pour le code généré
    # Navigateur pilotable par Claude en mode agent (serveur MCP Playwright via
    # npx, Edge système). Désactivable avec --no-browser.
    mcp_playwright: bool = True
    # GUI : demander CONFIRMATION avant chaque action sensible (Bash, écriture,
    # navigateur, sous-agents…) ; les lectures (Read/Grep/Web) passent seules.
    # Sans effet en CLI (pas de dialogue possible en pleine session vocale).
    confirm_actions: bool = True
    # Clé API : si fournie, le SDK facture l'API au token au lieu du forfait Max
    # (None = forfait Max via `claude login`). Le mode agentic est identique.
    api_key: Optional[str] = None
    # Entrée clavier au lieu du micro (STT) : on tape la requête au terminal.
    # Pratique pour tester sans micro ; la réponse reste vocalisée (TTS).
    text_input: bool = False
    # Journalise chaque tour (user + Claude) dans agent_workspace/conversations/.
    # SYSTÉMATIQUE par défaut : permet de remettre une conversation dans le
    # contexte, et en mode agent Claude relit ses échanges passés (Read/Grep).
    # Désactivable avec --no-log-conversations.
    log_conversations: bool = True
    # --resume : injecte la DERNIÈRE conversation journalisée dans le contexte
    # de Claude au démarrage (reprise de session).
    resume: bool = False
    resume_max_chars: int = 8000        # tronque le début si la conv est plus longue

    # --- Copilot (llm_backend == "copilot") ---
    copilot_url: str = "https://m365.cloud.microsoft/chat"
    copilot_profile: str = str(ROOT / "edge_profile_copilot")  # profil Edge persistant (login/MFA 1×)
    copilot_headed: bool = False        # fenêtre Edge visible d'emblée (login manuel)
    copilot_account: Optional[str] = None  # email à pré-sélectionner au login (headless silencieux)
    copilot_response_selector: Optional[str] = None  # sélecteur bulle réponse (défaut : diff auto)

    # --- LLM SPÉCIALISÉ (le SECOND cerveau), optionnel ---
    # Petit modèle de service, TOUJOURS local : il ne répond jamais à voix
    # haute, il travaille autour du cerveau vocal (router l'échange, préciser
    # la demande, interpréter la réponse, filtrer images et documents avant
    # tout envoi). Se configure INDÉPENDAMMENT du cerveau vocal — mais si les
    # deux pointent le même GGUF, il n'est chargé qu'une fois (cf. LlamaPool).
    # Deux transports seulement, le second visant un serveur LOCAL :
    # "none"   : pas de LLM spécialisé (le cerveau vocal travaille seul)
    # "python" : GGUF chargé in-process (llama-cpp-python), GBNF natif
    # "api"    : endpoint OpenAI-compatible local (llama.cpp server, LM Studio…)
    # --- La LISTE des micro-LLM, puis QUI FAIT QUOI ---
    # Deux niveaux, parce qu'ils répondent à deux questions différentes :
    #   micro_modeles      : « de quels petits modèles je dispose ? »
    #                        id -> {transport: python|api, model, mmproj, n_ctx,
    #                               api_base, api_model, api_key}
    #   micro_affectations : « lequel s'occupe de quoi ? »   tâche -> id
    # Un même id affecté à deux tâches n'est chargé QU'UNE FOIS. Une tâche qui
    # désigne un id retiré de la liste est signalée, jamais silencieusement
    # remplacée (cf. Bibliotheque).
    micro_modeles: dict = field(default_factory=dict)
    micro_affectations: dict = field(default_factory=dict)

    local_llm_mode: str = "none"
    # Descripteur de COMPORTEMENT du LLM spécialisé (cf. micro_llm.py et
    # docs/micro_llm.md) : quand il intervient, quoi lui demander, ce qu'il a le
    # droit d'appeler. Fichier à part — c'est un programme, pas un réglage : on
    # peut en garder plusieurs et basculer selon le contexte d'usage.
    micro_llm_path: str = str(ROOT / "micro_llm.json")
    local_model: Optional[str] = None        # mode python : chemin du GGUF de langage
    local_mmproj: Optional[str] = None       # mode python : mmproj vision (None = texte seul)
    local_n_ctx: int = 4096                  # mode python : fenêtre de contexte
    local_api_base: Optional[str] = None     # mode api : URL (…/v1)
    local_api_model: Optional[str] = None    # mode api : nom du modèle
    local_api_key: Optional[str] = None      # mode api : clé (souvent facultative)
    local_api_multimodal: bool = False       # mode api : vision déclarée à la main
    # Interrupteur AGNOSTIQUE (côté backend cloud) : router l'agentique / le
    # filtrage d'images par le LLM local. Vaut pour Claude ET Copilot.
    use_local_llm: bool = False
    # FONCTIONS que le LLM local occupe entre l'utilisateur et le gros LLM
    # (cochables dans la GUI). Agnostique : vaut pour Claude comme Copilot.
    local_fn_route: bool = True       # ingress : décider forward / local / répondre
    local_fn_augment: bool = False    # ingress : préciser au gros LLM le format attendu
    local_fn_interpret: bool = True   # egress : interpréter la réponse & décider l'action
    local_fn_ground: bool = False     # grounding : localiser des éléments (auto, vision)
    local_fn_app_help: bool = False   # assistant de l'appli : guide interactif (pilote la GUI)
    local_fn_notes: bool = False      # prise de notes de réunion (le LLM local synthétise)
    # Escalade du micro-LLM vers le gros LLM en mode assistance sur outil :
    #   "never" (100 % local) | "on_demand" (si bloqué) | "always" (chaque tour)
    local_assist_escalation: str = "on_demand"
    # Confidentialité des images AVANT envoi cloud (choix EXCLUSIF) :
    #   "off" | "describe" (remplacer par un texte descriptif) | "redact" (caviarder)
    local_image_privacy: str = "off"
    # --- Capture d'écran : UN seul réglage, quatre états ---
    # Ils diffèrent par qui décide de ce qui part, du plus fluide au plus sûr :
    # "off"          : désactivée. L'agent ne peut pas voir l'écran.
    # "plein"        : tous les écrans, immédiatement, sans validation.
    # "plein_valide" : tous les écrans, puis un aperçu à valider avant l'envoi.
    # "partiel"      : l'outil de capture de Windows (Win+Maj+S) — l'utilisateur
    #                  cadre sa zone et peut annuler par Échap ; le résultat
    #                  arrive par le PRESSE-PAPIER, le même canal que le reste.
    # Les deux derniers demandent l'avis de l'utilisateur : en CLI, faute de
    # pouvoir le lui demander, on REFUSE plutôt que d'envoyer sans accord.
    capture_mode: str = "partiel"
    capture_attente_s: float = 30.0     # patience pendant la sélection manuelle
    # ADDITIF (non exclusif du masquage) : mettre en évidence / annoter les
    # champs d'intérêt sur l'image (grounding UI-TARS → boîtes + libellés).
    local_image_annotate: bool = False
    # Confidentialité des DOCUMENTS (Word/PDF/Excel/PPT) avant envoi cloud :
    #   "off" | "introspect" (n'envoyer qu'un résumé) | "anonymize" (texte anonymisé)
    local_doc_privacy: str = "off"
    # Confidentialité du CONTENU WEB (copilote navigateur) avant envoi à Copilot :
    #   "off"       : la page part telle quelle (Copilot est RGPD-compliant).
    #   "anonymize" : caviarder les identités RGPD de la page (HTML/texte/capture)
    #                 AVANT envoi — c'est un appel de SERVICE local (§ H.3),
    #                 déclenché par la directive du micro-LLM, jamais du routage.
    # ⚠️ NON IMPLÉMENTÉ pour l'instant (provisionné) : si demandé, on REFUSE
    #    l'envoi plutôt que d'envoyer du contenu non anonymisé (fail-closed).
    #    Le micro-LLM, lui, n'analyse JAMAIS le contenu des pages : il ne voit que
    #    l'inventaire des éléments (poignées) et la réponse de Copilot.
    local_web_privacy: str = "off"
    # Point de VALIDATION avant envoi : l'utilisateur revoit/édite ce qui part.
    # Actif PAR DÉFAUT, et INDÉPENDANT de la couche IA (marche même sans elle).
    # Au moment de valider, il peut : envoyer, éditer (caviarder/annoter), faire
    # re-traiter par le LLM local, ou bloquer.
    require_send_validation: bool = True
    # CRAN de confidentialité = niveau de caviardage attendu :
    #   "off"   : aucun
    #   "rgpd"  : données personnelles (noms, coordonnées, identifiants…)
    #   "sante" : + données de santé / niveau secret (IPP, diagnostics…) — plus agressif
    confidentiality_level: str = "off"
    # System prompt du LLM local. None = auto-généré depuis les fonctions cochées ;
    # sinon la valeur (éditée dans la GUI) prime.
    local_system_prompt: Optional[str] = None

    def privacy_needs_vision(self) -> bool:
        """Une protection demandée exige-t-elle la vision (VLM) ?"""
        return (self.local_image_privacy in ("describe", "redact")
                or self.local_image_annotate or self.local_fn_ground)

    def require_validation_effective(self, vision_available: bool) -> bool:
        """Validation avant envoi RÉELLEMENT appliquée au runtime.

        = le choix utilisateur, OU le FALLBACK : si une protection de
        confidentialité a été demandée mais que la vision est indisponible, on
        FORCE l'audit humain (uniquement dans ce cas) — jamais de fuite silencieuse.
        """
        return self.require_send_validation or (
            self.privacy_needs_vision() and not vision_available)

    # --- TTS ---
    tts_engine: str = "kokoro"          # "kokoro" / "piper" (CPU) ou "xtts" (clonage, GPU)
    speaker_ref: Optional[str] = None   # wav de la voix à CLONER (XTTS uniquement)
    piper_voice: str = str(ROOT / "models" / "piper" / "fr_FR-siwis-medium.onnx")
    kokoro_voice: str = "ff_siwis"      # voix française de Kokoro
    kokoro_lang: str = "f"              # code langue Kokoro (f = français)

    # --- Audio I/O ---
    input_device: Optional[int] = None
    output_device: Optional[int] = None
    audio_cues: bool = False            # petits bips aux transitions (requête envoyée / réponse finie)
    # Sortie audio COUPÉE : la réponse n'est pas vocalisée, elle s'affiche à
    # l'écran (chat) uniquement. Idéal en réunion / prise de notes silencieuse.
    tts_silent: bool = False
    # Accès COURRIEL en LECTURE (Microsoft Graph) — proposer de connecter la
    # boîte de réception (lister / lire ; pas d'envoi pour l'instant).
    enable_email: bool = False
    # Transparence IA : annoncer (à l'oral, 1×) que la voix est synthétique.
    # L'avertissement TEXTE au démarrage reste TOUJOURS affiché.
    announce_synthetic_voice: bool = True


# ----------------------------------------------------------------------------
# Entrée micro : un seul flux qui pousse des frames de 512 échantillons (16k)
# ----------------------------------------------------------------------------
class DevicePlanner:
    """Répartit les modèles entre GPU et RAM système, sans jamais saturer.

    Le poste de destination n'est pas connu d'avance (4 Go de VRAM, 16 Go, ou
    pas de GPU du tout) : chaque composant demande une place, le planificateur
    la lui accorde si la VRAM libre le permet — marge de sécurité déduite —
    et le refuse sinon. Rien ne plante : on tombe en CPU, plus lentement.

    Ordre d'utilité (le GPU va d'abord là où il rapporte le plus) :
    STT ≫ cerveau vocal > LLM spécialisé > diarisation > TTS.
    """

    ORDER = ("stt", "llm", "helper", "diar", "tts")

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.reserved_mb = 0.0        # ce que nos propres modèles ont pris
        self.placed: dict = {}
        self.cuda = False
        try:
            import torch
            self.cuda = torch.cuda.is_available()
            self._torch = torch
        except Exception:
            self._torch = None
        if self.cuda:
            libre, total = self.vram_mb()
            logger.info(f"🎛️  VRAM : {libre:.0f} Mo libres sur {total:.0f} Mo "
                        f"(marge gardée : {cfg.vram_reserve_mb} Mo)")
        else:
            logger.info("🎛️  Pas de GPU CUDA : tous les modèles en RAM système.")

    def vram_mb(self) -> tuple:
        """(libre, total) en Mo — 0 si pas de GPU."""
        if not self.cuda:
            return 0.0, 0.0
        libre, total = self._torch.cuda.mem_get_info()
        return libre / 2**20, total / 2**20

    def choose(self, role: str, cost_mb: Optional[float] = None) -> str:
        """« cuda » ou « cpu » pour ce composant — décidé AVANT le chargement."""
        demande = getattr(self.cfg, f"device_{role}", "auto")
        if demande in ("cpu", "cuda"):
            if demande == "cuda" and not self.cuda:
                logger.warning(f"{role} : GPU demandé mais indisponible → CPU.")
                return self._note(role, "cpu")
            return self._note(role, demande)
        if self.cfg.device in ("cpu", "cuda"):        # réglage global explicite
            return self._note(role, self.cfg.device if self.cuda else "cpu")
        if not self.cuda:
            return self._note(role, "cpu")
        cout = cost_mb if cost_mb is not None else self.cfg.vram_cost_mb.get(role, 500)
        libre, _total = self.vram_mb()
        # Certains moteurs (Whisper/CTranslate2) n'allouent qu'à la première
        # inférence : la VRAM libre les ignore encore. On retranche donc ce
        # qu'on a déjà PROMIS, quitte à être prudent — mieux vaut un modèle en
        # RAM qu'un plantage en pleine conversation.
        dispo = libre - self.cfg.vram_reserve_mb - self.reserved_mb
        if cout <= dispo:
            self.reserved_mb += cout
            logger.info(f"🎛️  {role} → GPU (~{cout:.0f} Mo, {dispo:.0f} Mo "
                        f"disponibles)")
            return self._note(role, "cuda")
        logger.warning(f"🎛️  {role} → CPU : il faudrait ~{cout:.0f} Mo, "
                       f"il ne reste que {max(dispo, 0):.0f} Mo utilisables.")
        return self._note(role, "cpu")

    def _note(self, role: str, device: str) -> str:
        self.placed[role] = device
        return device

    def load(self, role: str, builder: Callable[[str], object],
             cost_mb: Optional[float] = None):
        """Charge un modèle sur la place choisie, avec REPLI CPU si le GPU
        refuse (mémoire insuffisante, pilote, estimation trop optimiste)."""
        device = self.choose(role, cost_mb)
        if device == "cpu":
            return builder("cpu"), "cpu"
        try:
            return builder("cuda"), "cuda"
        except Exception as e:
            if not self._is_oom(e):
                raise
            logger.warning(f"⚠️  {role} : VRAM insuffisante au chargement "
                           f"({type(e).__name__}) → bascule en RAM système.")
            self._free()
            self.reserved_mb = max(0.0, self.reserved_mb - (cost_mb or 0))
            return builder("cpu"), "cpu"

    @staticmethod
    def _is_oom(e: Exception) -> bool:
        msg = f"{type(e).__name__} {e}".lower()
        return any(k in msg for k in ("out of memory", "outofmemory", "cuda error",
                                      "alloc", "cublas", "cudnn"))

    def _free(self):
        if self.cuda:
            try:
                self._torch.cuda.empty_cache()
            except Exception:
                pass

    def gpu_layers_for_llm(self, model_size_mb: float,
                           n_layer: Optional[int] = None,
                           role: str = "llm") -> int:
        """Couches à décharger sur GPU pour un GGUF : tout, une partie, ou rien.

        llama.cpp accepte un partage GPU/CPU couche par couche : quand le
        modèle ne tient pas entier, on en met autant que possible plutôt que
        de tout basculer en RAM. `n_layer` vient de l'entête GGUF quand il a pu
        être lu (32, valeur d'un 7-8B, sinon). `role` distingue le cerveau vocal
        (« llm ») du LLM spécialisé (« helper ») quand les deux sont distincts.
        """
        if self.placed.get(role) == "cpu" or not self.cuda:
            return 0
        libre, _t = self.vram_mb()
        dispo = libre - self.cfg.vram_reserve_mb - self.reserved_mb
        # La place promise à `choose(role)` était une estimation ; le modèle va
        # l'allouer pour de vrai à l'instant, donc on la libère pour ne pas la
        # compter deux fois face aux composants suivants (diar, tts).
        self.reserved_mb = max(0.0, self.reserved_mb
                               - self.cfg.vram_cost_mb.get(role, 0))
        if model_size_mb <= dispo:
            return -1                              # -1 = toutes les couches
        total = n_layer if n_layer and n_layer > 0 else 32
        part = max(0.0, dispo) / max(model_size_mb, 1.0)
        # Plafond à total-1 : llama.cpp interprète « ≥ total » comme « tout »,
        # ce qui ferait justement tenter le chargement qu'on cherche à éviter.
        couches = min(int(part * total), total - 1)
        logger.warning(f"🎛️  {role} : {dispo:.0f} Mo pour {model_size_mb:.0f} Mo "
                       f"→ {couches}/{total} couches sur GPU, le reste en RAM.")
        return max(0, couches)


def level_db(frame: np.ndarray) -> float:
    """Niveau d'un chunk en dBFS (0 = saturation, −60 ≈ quasi silence)."""
    rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64)))) if len(frame) else 0.0
    return 20.0 * np.log10(max(rms, 1e-9))


class MicStream:
    """Capture micro continue. Pousse des frames float32 [FRAME] dans une queue."""

    def __init__(self, cfg: Config):
        import sounddevice as sd
        self.sd = sd
        self.cfg = cfg
        self.q: "queue.Queue[np.ndarray]" = queue.Queue()
        self._stream = None
        self._muted = threading.Event()   # set = micro coupé (frames jetées à la source)
        self.level_db = -99.0             # niveau d'entrée courant (pour l'interface)

    def mute(self):
        """Coupe le micro : les frames sont jetées dès le callback (rien n'entre
        dans la chaîne). La lecture/TTS n'est pas affectée."""
        self._muted.set()
        self.flush()

    def unmute(self):
        self._muted.clear()
        self.flush()

    def is_muted(self) -> bool:
        return self._muted.is_set()

    def set_device(self, device):
        """Change le micro À CHAUD : stoppe et relance le flux sur le nouveau
        périphérique (index sounddevice, ou None = défaut système)."""
        self.cfg.input_device = device
        if self._stream is not None:
            try:
                self._stream.stop(); self._stream.close()
            except Exception:
                pass
            self._stream = None
            self.flush()
            self.start()
            logger.info(f"🎙️  Micro basculé sur le périphérique {device}.")

    def _callback(self, indata, frames, time_info, status):
        if status:
            logger.debug(f"mic status: {status}")
        if self._muted.is_set():
            self.level_db = -99.0
            return                        # micro coupé → on ne pousse rien
        # indata : (frames, 1) float32 -> on aplatit
        frame = indata[:, 0].copy()
        self.level_db = level_db(frame)   # niveau affiché par l'interface
        self.q.put(frame)

    def start(self):
        self._stream = self.sd.InputStream(
            samplerate=SR,
            blocksize=FRAME,
            channels=1,
            dtype="float32",
            device=self.cfg.input_device,
            callback=self._callback,
        )
        self._stream.start()
        logger.info("🎙️  Micro démarré")

    def stop(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()

    def flush(self):
        """Vide les frames en attente (audio périmé entre deux états)."""
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def read(self, timeout: float = 1.0) -> Optional[np.ndarray]:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None


# ----------------------------------------------------------------------------
# VAD (Silero) — léger, CPU, faible latence
# ----------------------------------------------------------------------------
class SileroVAD:
    def __init__(self, gate_db: float = -99.0):
        from silero_vad import load_silero_vad
        import torch
        self.torch = torch
        self.model = load_silero_vad()
        # Sensibilité du micro : sous ce niveau, le chunk n'est même pas
        # soumis à la VAD (souffle, ventilation, voix lointaine).
        self.gate_db = gate_db
        logger.info(f"✅ Silero VAD chargé (seuil micro {gate_db:.0f} dB)")

    def speech_prob(self, frame: np.ndarray) -> float:
        """Proba de parole [0..1] pour une frame de FRAME échantillons @16k.

        Un chunk trop faible vaut 0 : il compte comme du silence (le flux
        n'est pas interrompu, les temporisations continuent de tourner).
        """
        if level_db(frame) < self.gate_db:
            return 0.0
        t = self.torch.from_numpy(frame).float()
        with self.torch.no_grad():
            return self.model(t, SR).item()

    def reset(self):
        self.model.reset_states()


# ----------------------------------------------------------------------------
# SpeakerGate — distingue la voix du TTS de celle de l'utilisateur
# ----------------------------------------------------------------------------
class SpeakerGate:
    """
    Calcule un embedding de speaker sur une fenêtre audio et le compare à
    l'embedding de référence de la voix du TTS. Forte similarité => écho TTS.
    """

    def __init__(self, cfg: Config, device: str):
        import torch
        from pyannote.audio import Model, Inference
        self.device = device
        try:
            model = Model.from_pretrained(cfg.embedding_model)
            # pyannote exige un torch.device (il lit device.type en interne) —
            # une str "cuda"/"cpu" crashe dans fix_reproducibility.
            self.inference = Inference(model, window="whole",
                                       device=torch.device(device))
            self.available = True
            logger.info("✅ SpeakerGate (embedding) chargé")
        except Exception as e:
            logger.warning(
                f"⚠️  Embedding indisponible ({e}). Barge-in en mode VAD-seul "
                f"(l'écho TTS pourra déclencher de fausses interruptions)."
            )
            self.available = False
        self.tts_embedding: Optional[np.ndarray] = None
        self.user_embeddings: dict = {}   # nom (fichier .wav) -> embedding normalisé

    def _embed(self, audio: np.ndarray) -> Optional[np.ndarray]:
        if not self.available or len(audio) < SR // 2:
            return None
        import torch
        wav = {"waveform": torch.from_numpy(audio).float().unsqueeze(0),
               "sample_rate": SR}
        emb = self.inference(wav)
        return np.asarray(emb).reshape(-1)

    def set_tts_reference(self, audio: np.ndarray):
        """Définit la voix de référence du TTS (à partir du wav de clonage)."""
        emb = self._embed(audio)
        if emb is not None:
            self.tts_embedding = emb / (np.linalg.norm(emb) + 1e-8)
            logger.info("✅ Empreinte vocale du TTS enregistrée")

    def similarity_to_tts(self, audio: np.ndarray) -> float:
        """Cosinus [−1..1] entre la fenêtre et la voix du TTS. 1 = identique."""
        if self.tts_embedding is None:
            return 0.0  # pas de référence -> on ne peut pas dire que c'est l'écho
        emb = self._embed(audio)
        if emb is None:
            return 0.0
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        return float(np.dot(emb, self.tts_embedding))

    def add_user_reference(self, name: str, audio: np.ndarray) -> Optional[np.ndarray]:
        """Calcule et retient l'empreinte d'UN interlocuteur. Rend le vecteur."""
        emb = self._embed(audio)
        if emb is None:
            return None
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        self.user_embeddings[name] = emb
        logger.info(f"✅ Empreinte vocale enregistrée : {name}")
        return emb

    def add_user_embedding(self, name: str, emb: np.ndarray):
        """Retient une empreinte DÉJÀ calculée (carnet de signatures)."""
        self.user_embeddings[name] = np.asarray(emb, dtype=np.float32)

    def set_tts_embedding(self, emb: np.ndarray):
        """Empreinte de l'Assistant, déjà calculée (carnet de signatures)."""
        self.tts_embedding = np.asarray(emb, dtype=np.float32)

    def best_user(self, audio: np.ndarray):
        """(nom, similarité) de l'interlocuteur le plus proche — (None, 0.0) sinon."""
        if not self.user_embeddings:
            return None, 0.0
        emb = self._embed(audio)
        if emb is None:
            return None, 0.0
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        name = max(self.user_embeddings,
                   key=lambda n: float(np.dot(emb, self.user_embeddings[n])))
        return name, float(np.dot(emb, self.user_embeddings[name]))

    def set_user_reference(self, audio: np.ndarray):
        """Compat : empreinte utilisateur unique (utilisée par la calibration)."""
        self.add_user_reference("Utilisateur", audio)

    def similarity_to_user(self, audio: np.ndarray) -> float:
        """Cosinus du MEILLEUR interlocuteur connu (0.0 si aucun)."""
        return self.best_user(audio)[1]


class VoiceBook:
    """Carnet des signatures vocales : {nom → vecteur} dans UN seul fichier.

    On stocke l'EMPREINTE plutôt que l'enregistrement : c'est elle qui sert à
    l'exécution, le démarrage n'a plus à ré-analyser des .wav, et le carnet se
    copie/sauvegarde d'un bloc. Les .wav présents dans le dossier restent
    acceptés : ils sont importés une fois, puis c'est le carnet qui fait foi.

    Le nom du modèle d'embedding est mémorisé : s'il change, le carnet est
    ignoré (des vecteurs d'un autre modèle ne sont pas comparables) et les
    voix sont ré-importées depuis les .wav quand ils existent encore.
    """

    FILE = "signatures.npz"           # carnet historique (sans micro)
    PREFIX = "signatures-"            # carnets par micro : signatures-<micro>.npz
    ASSISTANT = "__assistant__"
    MODEL_KEY = "__model__"
    IGNORED_KEY = "__ignored__"       # hérité : liste des voix ignorées
    ROLES_KEY = "__roles__"           # « nom=rôle » pour les voix non pleines

    @staticmethod
    def device_tag(name: Optional[str]) -> str:
        """Identifiant de fichier pour un micro (son NOM, pas son index qui
        change d'un branchement à l'autre)."""
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name or "defaut").strip("-")
        return (slug[:40] or "defaut").lower()

    @classmethod
    def available(cls, voices_dir: str) -> List[tuple]:
        """[(micro, chemin)] des carnets déjà constitués dans ce dossier."""
        d = Path(voices_dir)
        out = []
        for p in sorted(d.glob(f"{cls.PREFIX}*.npz")):
            out.append((p.stem[len(cls.PREFIX):], p))
        if (d / cls.FILE).exists():
            out.append(("(historique)", d / cls.FILE))
        return out

    def __init__(self, voices_dir: str, model_name: str,
                 device: Optional[str] = None):
        d = Path(voices_dir)
        # Un carnet PAR MICRO : les empreintes dépendent de la chaîne de
        # capture, un micro différent les rendrait incomparables.
        self.device = self.device_tag(device) if device is not None else None
        self.path = (d / f"{self.PREFIX}{self.device}.npz" if self.device
                     else d / self.FILE)
        if not self.path.exists() and (d / self.FILE).exists() and self.device:
            # Carnet d'avant la séparation par micro : on l'adopte une fois.
            legacy = d / self.FILE
            logger.info(f"📖 Reprise du carnet historique {legacy.name} "
                        f"pour le micro « {self.device} »")
            self.path = legacy
            self._migrate_to = d / f"{self.PREFIX}{self.device}.npz"
        else:
            self._migrate_to = None
        self.model_name = model_name
        self.speakers: dict = {}
        self.assistant: Optional[np.ndarray] = None
        self.roles: dict = {}          # voix du carnet : rôle si ≠ « active »

    def load(self) -> bool:
        """Charge le carnet. False s'il est absent ou d'un autre modèle."""
        if not self.path.exists():
            return False
        try:
            data = np.load(self.path, allow_pickle=False)
            if str(data.get(self.MODEL_KEY, "")) != self.model_name:
                logger.warning(f"⚠️  {self.FILE} vient d'un autre modèle "
                               f"d'embedding → ignoré (les voix seront relues).")
                return False
            self.assistant = (data[self.ASSISTANT]
                              if self.ASSISTANT in data.files else None)
            self.speakers = {k: data[k] for k in data.files
                             if not k.startswith("__")}
            self.roles = {}
            if self.IGNORED_KEY in data.files:      # carnets antérieurs
                self.roles = {str(x): "ignored" for x in data[self.IGNORED_KEY]}
            if self.ROLES_KEY in data.files:
                for item in data[self.ROLES_KEY]:
                    name, _, role = str(item).rpartition("=")
                    if name and role:
                        self.roles[name] = role
        except Exception as e:
            logger.warning(f"⚠️  {self.FILE} illisible ({e}) → carnet ignoré.")
            return False
        return True

    def import_from(self, other: Path) -> bool:
        """Recopie un carnet d'un autre micro (voix, rôles, Assistant exclu :
        la voix de synthèse dépend du couple haut-parleurs/micro)."""
        src = VoiceBook(str(other.parent), self.model_name)
        src.path = other
        if not src.load():
            return False
        self.speakers = dict(src.speakers)
        self.roles = dict(src.roles)
        self.save()
        logger.info(f"📥 Carnet importé depuis {other.name} : "
                    f"{', '.join(self.names()) or 'aucune voix'}")
        return True

    def save(self):
        if self._migrate_to is not None:      # bascule vers le carnet du micro
            self.path, self._migrate_to = self._migrate_to, None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {self.MODEL_KEY: np.array(self.model_name),
                   self.ROLES_KEY: np.array(
                       [f"{n}={r}" for n, r in sorted(self.roles.items())],
                       dtype="U96")}
        if self.assistant is not None:
            payload[self.ASSISTANT] = self.assistant
        payload.update(self.speakers)
        np.savez(self.path, **payload)
        logger.info(f"💾 Carnet de voix : {len(self.speakers)} signature(s) "
                    f"→ {self.path.name}")

    def names(self) -> List[str]:
        return sorted(self.speakers)


class TransientVoice:
    """Une voix pas (encore) au carnet, suivie au fil de la conversation.

    Sa signature n'est pas figée : chaque SEGMENT qu'on lui attribue l'affine
    (moyenne pondérée par la durée). Après quoi les segments déjà retenus sont
    REVÉRIFIÉS contre cette signature affinée — un segment qui ne colle plus
    est rendu (il venait probablement de quelqu'un d'autre). La cohérence
    interne des segments donne une confiance, qui décide du temps de parole
    nécessaire avant de proposer l'entrée au carnet.
    """

    def __init__(self, name: str, emb: np.ndarray, audio: np.ndarray, now: float):
        self.name = name
        self.segments: List[tuple] = []       # [(audio, embedding)]
        self.emb = emb
        self.first_seen = self.last_seen = now
        self.confidence = 1.0
        self.proposed = False                 # déjà soumis à l'utilisateur
        self.add(audio, emb, now)

    @property
    def speech_s(self) -> float:
        return sum(len(a) for a, _e in self.segments) / SR

    def add(self, audio: np.ndarray, emb: np.ndarray, now: float) -> List[tuple]:
        """Ajoute un segment, affine la signature, revérifie l'ensemble.
        Retourne les segments RENDUS (rejetés après affinage)."""
        self.segments.append((audio, emb))
        self.last_seen = now
        self._refresh()
        return self._revise()

    def _refresh(self):
        """Signature = moyenne des segments, pondérée par leur durée."""
        if not self.segments:
            return
        w = np.array([len(a) for a, _e in self.segments], dtype=np.float32)
        mat = np.stack([e for _a, e in self.segments])
        emb = (mat * w[:, None]).sum(0) / max(w.sum(), 1e-6)
        self.emb = emb / (np.linalg.norm(emb) + 1e-8)
        sims = [float(np.dot(e, self.emb)) for _a, e in self.segments]
        self.confidence = float(np.mean(sims)) if sims else 1.0

    def _revise(self, keep_min: float = 0.35) -> List[tuple]:
        """Écarte les segments qui ne collent plus à la signature affinée."""
        if len(self.segments) < 2:
            return []
        kept, dropped = [], []
        for audio, emb in self.segments:
            (kept if float(np.dot(emb, self.emb)) >= keep_min
             else dropped).append((audio, emb))
        if dropped and kept:
            self.segments = kept
            self._refresh()
            logger.info(f"↩️  {self.name} : {len(dropped)} segment(s) rendus "
                        f"après affinage de la signature")
        return dropped

    def ready_at(self, min_s: float, max_s: float) -> float:
        """Parole nécessaire avant de proposer l'entrée au carnet : min_s si la
        signature est très cohérente, jusqu'à max_s si elle l'est peu."""
        c = max(0.0, min(1.0, (self.confidence - 0.5) / 0.4))   # 0.5→0 ; 0.9→1
        return max_s - (max_s - min_s) * c

    def audio(self) -> np.ndarray:
        return (np.concatenate([a for a, _e in self.segments])
                if self.segments else np.zeros(0, np.float32))


class VoiceRegistry:
    """Les voix qui ne sont pas au carnet : suivies, affinées, puis oubliées.

    Cycle de vie d'une voix : « stage » (en cours d'identification) → « suivie »
    (assez de parole : proposable au carnet, reconnue d'un énoncé à l'autre) →
    oubliée si elle ne reparle plus pendant voice_forget_s.
    """

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.voices: dict = {}      # nom provisoire -> TransientVoice
        self._counter = 0

    def match(self, emb: np.ndarray) -> tuple:
        """(nom, score) de la voix transitoire la plus proche — lecture seule."""
        if not self.voices:
            return None, 0.0
        name = max(self.voices, key=lambda n: float(np.dot(emb, self.voices[n].emb)))
        return name, float(np.dot(emb, self.voices[name].emb))

    def embeddings(self) -> dict:
        return {n: v.emb for n, v in self.voices.items()}

    def observe(self, name: Optional[str], audio: np.ndarray,
                emb: np.ndarray) -> str:
        """Verse un SEGMENT à une voix transitoire (ou en crée une)."""
        now = time.monotonic()
        if name is None:                      # à qui ressemble-t-il déjà ?
            m, s = self.match(emb)
            if s >= self.cfg.voice_transient_match:
                name = m
        if name is None or name not in self.voices:
            self._counter += 1
            name = f"Inconnu {self._counter}"
            self.voices[name] = TransientVoice(name, emb, audio, now)
            logger.info(f"🆕🎙️ Nouvelle voix suivie : « {name} »")
            return name
        dropped = self.voices[name].add(audio, emb, now)
        for d_audio, d_emb in dropped:      # les rendus repartent en nouvelle voix
            self.observe(None, d_audio, d_emb)
        return name

    def proposable(self) -> List[TransientVoice]:
        """Voix ayant assez parlé pour mériter une place au carnet."""
        return [v for v in self.voices.values()
                if not v.proposed and v.speech_s >= v.ready_at(
                    self.cfg.new_voice_stage_s, self.cfg.voice_stage_max_s)]

    def forget_stale(self):
        now = time.monotonic()
        for name in [n for n, v in self.voices.items()
                     if now - v.last_seen > self.cfg.voice_forget_s]:
            logger.info(f"🌙 Voix oubliée (inactive) : {name}")
            self.voices.pop(name, None)

    def pop(self, name: str) -> Optional[TransientVoice]:
        return self.voices.pop(name, None)

    def snapshot(self) -> List[dict]:
        """État pour l'interface : où en est chaque voix hors carnet."""
        now = time.monotonic()
        out = []
        for v in self.voices.values():
            need = v.ready_at(self.cfg.new_voice_stage_s, self.cfg.voice_stage_max_s)
            out.append({"name": v.name, "speech_s": v.speech_s, "need_s": need,
                        "confidence": v.confidence, "since_s": now - v.last_seen,
                        "state": "stage" if v.speech_s < need else "suivie"})
        return sorted(out, key=lambda d: d["since_s"])


class SpeakerSegmenter:
    """Segmentation FINE d'une fenêtre (pyannote/segmentation-3.0).

    Répond à « ce chunk contient-il plusieurs voix, et où se succèdent-elles ? »
    avec une résolution de ~17 ms, y compris les CHEVAUCHEMENTS (2 voix
    simultanées). Les locuteurs qu'elle renvoie sont LOCAUX et anonymes
    (voix n°1, n°2 de cette fenêtre) : c'est l'embedding qui leur donne ensuite
    une identité. Optionnelle — sans le modèle, la fenêtre glissante suffit.
    """

    MIN_RUN_S = 0.25      # sous-segment plus court = frontière bruitée, fusionné

    def __init__(self, device: str):
        import torch
        from pyannote.audio import Model
        from pyannote.audio.core.inference import Inference
        from pyannote.audio.utils.powerset import Powerset
        model = Model.from_pretrained("pyannote/segmentation-3.0")
        spec = model.specifications
        self.inference = Inference(model, window="whole",
                                   device=torch.device(device))
        self.powerset = Powerset(len(spec.classes), spec.powerset_max_classes)
        self.samples_per_frame = max(1, int(round(model.receptive_field.step * SR)))
        logger.info("✅ Segmentation fine chargée (pyannote/segmentation-3.0)")

    def split(self, audio: np.ndarray) -> List[tuple]:
        """Découpe la fenêtre : [(début, fin, n_voix_simultanées)] en échantillons.

        Une seule entrée = fenêtre homogène (un seul locuteur) ; plusieurs =
        la voix a changé À L'INTÉRIEUR du chunk. n_voix ≥ 2 = chevauchement.
        """
        import torch
        if len(audio) < SR // 2:                    # < 0,5 s : rien à segmenter
            return [(0, len(audio), 1)]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            probs = np.asarray(self.inference(
                {"waveform": torch.from_numpy(audio).float().unsqueeze(0),
                 "sample_rate": SR}))
        active = (self.powerset.to_multilabel(
            torch.from_numpy(probs).unsqueeze(0).float())[0].numpy() > 0.5)
        # Signature de chaque frame : quel(s) locuteur(s) local(aux) parlent.
        keys = [tuple(np.flatnonzero(row)) for row in active]
        runs, start = [], 0
        for i in range(1, len(keys) + 1):
            if i == len(keys) or keys[i] != keys[start]:
                runs.append((start, i, keys[start]))
                start = i
        # Fusionne les micro-runs (frontières instables) dans le précédent.
        min_frames = max(1, int(self.MIN_RUN_S / (self.samples_per_frame / SR)))
        merged = []
        for a, b, key in runs:
            if merged and (b - a < min_frames or not key):
                merged[-1] = (merged[-1][0], b, merged[-1][2])
            else:
                merged.append((a, b, key))
        out = []
        for a, b, key in merged:
            s = a * self.samples_per_frame
            e = min(len(audio), b * self.samples_per_frame)
            if e > s:
                out.append((s, e, max(1, len(key))))
        return out or [(0, len(audio), 1)]


class SpeakerTracker:
    """Diarisation EN LIGNE : qui parle, maintenant, dans le flux capté ?

    Trois principes, dans l'esprit d'une conversation réelle :

    1. INERTIE — celui qui vient de parler reste le plus probable. On lui
       accorde une prime, mais qui DÉCROÎT avec le silence qui précède :
       pleine au fil d'une même phrase, faible après une pause (le
       turn-detector a probablement clos une phrase), négligeable après un
       long blanc où n'importe qui peut prendre la parole.
    2. DOUTE → PATIENCE — un challenger ne prend la main qu'avec un écart
       franc, ou après plusieurs fenêtres concordantes. Sinon on accumule.
    3. DÉCOUPAGE — quand le changement est acté, l'audio est coupé À
       L'ENDROIT où le challenger est apparu : chaque tronçon part
       séparément à Whisper, et le message final dit qui a dit quoi.
    """

    UNKNOWN = "Nouveau"        # voix inédite, nommée définitivement en fin d'énoncé
    ECHO = "__echo__"          # tronçon reconnu comme l'écho de l'Assistant

    def __init__(self, agent: "VoiceAgent"):
        self.cfg, self.gate = agent.cfg, agent.gate
        self.player = getattr(agent, "player", None)
        self.registry = getattr(agent, "voices", None)   # voix hors carnet suivies
        self.segmenter = getattr(agent, "segmenter", None)
        # Qui parlait au tour précédent : il reste le plus probable ici.
        self.previous_speaker = getattr(agent, "_last_speaker", None)
        self.current: Optional[str] = None
        self.segments: List[dict] = []          # tronçons clos
        self._frames: List[np.ndarray] = []     # tronçon en cours
        self._win: List[np.ndarray] = []        # fenêtre d'analyse (parole seule)
        self._gap_s = 0.0                       # silence avant la parole en cours
        self._cand: Optional[str] = None        # challenger observé
        self._votes = 0
        self._unknown_votes = 0                 # fenêtres « rien de connu »
        self._cand_at = 0                       # index de frame où il est apparu
        self._win_frames = max(1, int(self.cfg.speaker_window_ms / 1000 * SR / FRAME))
        # Voix INCONNUES rencontrées pendant cet énoncé : elles reçoivent une
        # identité provisoire (« Inconnu 1 »…) pour rester distinctes l'une de
        # l'autre et du reste — leur audio alimente ensuite l'enrôlement.
        self.unknowns: dict = {}

    # ---- alimentation ----
    def feed(self, frame: np.ndarray, is_speech: bool, gap_s: float = 0.0):
        """Une frame de plus. `gap_s` = silence qui a précédé cette reprise."""
        self._frames.append(frame)
        if not is_speech:
            return
        if not self._win:                 # début d'une fenêtre → mémorise le gap
            self._gap_s = gap_s
        self._win.append(frame)
        if len(self._win) >= self._win_frames:
            self._analyse(np.concatenate(self._win))
            self._win = []

    # ---- décision ----
    def _inertia(self, name: Optional[str] = None) -> float:
        """Prime de probabilité pour une voix, selon le contexte :

        - locuteur COURANT : prime pleine dans la continuité d'une phrase,
          décroissante avec le silence qui précède (nouvelle phrase = un autre
          peut prendre la parole) ;
        - locuteur du TOUR PRÉCÉDENT : prime de continuité d'échange, plus
          faible mais constante — une conversation change rarement de bouche
          d'un énoncé à l'autre.
        """
        import math
        name = name if name is not None else self.current
        prime = 0.0
        if name is not None and name == self.current:
            tau = max(0.05, self.cfg.speaker_inertia_tau_s)
            prime += self.cfg.speaker_inertia * math.exp(-self._gap_s / tau)
        if name is not None and name == self.previous_speaker:
            prime += self.cfg.speaker_carryover
        return prime

    def _identify(self, audio: np.ndarray) -> Optional[str]:
        """Meilleur locuteur pour cet audio, inertie comprise.

        Si personne de connu ne correspond, la voix n'est pas ignorée : elle
        reçoit une identité PROVISOIRE (« Inconnu 1 ») qui la suit dans
        l'échange — un nouvel arrivant peut donc participer avant même d'être
        enrôlé, et son audio servira ensuite à l'enrôlement.
        """
        users = dict(getattr(self.gate, "user_embeddings", {}))
        emb = self.gate._embed(audio)
        if emb is None:
            return self.current
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        # Les voix hors carnet comptent aussi : celles déjà SUIVIES (registre,
        # reconnues d'un énoncé à l'autre) et celles apparues dans cet énoncé.
        if self.registry is not None:
            users.update(self.registry.embeddings())
        users.update(self.unknowns)
        if not users:
            return None
        scores = {n: float(np.dot(emb, e)) for n, e in users.items()}
        primes = {n: self._inertia(n) for n in scores}
        bonus = primes.get(self.current, 0.0)
        # Écho de l'Assistant : suspecté UNIQUEMENT pendant sa lecture et juste
        # après (sinon sa voix n'a aucune raison de sortir des haut-parleurs).
        tts = getattr(self.gate, "tts_embedding", None)
        if tts is not None and self.player is not None and (
                self.player.audible
                or time.monotonic() - self.player.last_audible < self.cfg.echo_guard_s):
            if float(np.dot(emb, tts)) >= max(scores.values()):
                return self.ECHO
        # Personne ne ressemble assez (même avec l'inertie) → NOUVELLE voix.
        best_raw = max(scores, key=lambda n: scores[n] + primes.get(n, 0.0))
        # Déclarer une voix INÉDITE est la décision la plus lourde : elle exige
        # que RIEN ne lui ressemble — inertie comprise (celui qui parle depuis
        # un moment reste probable) — et cela sur PLUSIEURS fenêtres d'affilée.
        # Une seule fenêtre bruitée ne doit jamais inventer quelqu'un.
        meilleur = scores[best_raw] + primes.get(best_raw, 0.0)
        if meilleur < self.cfg.new_voice_max_similarity:
            self._unknown_votes += 1
            if self._unknown_votes < self.cfg.new_voice_votes:
                logger.debug(f"(rien de connu à {meilleur:.2f} — "
                             f"{self._unknown_votes}/{self.cfg.new_voice_votes} "
                             f"avant de supposer quelqu'un d'autre)")
                return self.current          # on reste sur place en attendant
            name = f"{self.UNKNOWN} {len(self.unknowns) + 1}"
            self.unknowns[name] = emb
            logger.info(f"🆕🎙️ Voix inédite confirmée → « {name} » "
                        f"({self._unknown_votes} fenêtres sans rien de proche ; "
                        f"meilleur match {best_raw} à {scores[best_raw]:.2f})")
            self._unknown_votes = 0
            self._votes = 0
            self._cand_at = len(self._frames) - len(self._win)
            self._cand = name
            return name
        self._unknown_votes = 0              # quelque chose de connu ressemble
        best = best_raw
        if best == self.current or self.current is None:
            self._cand, self._votes = None, 0
            return best
        # Challenger : écart net → bascule ; sinon il faut confirmer.
        margin = (scores[best] + primes.get(best, 0.0)) - (
            scores.get(self.current, 0.0) + bonus)
        if self._cand != best:
            self._cand, self._votes = best, 0
            self._cand_at = len(self._frames) - len(self._win)
        self._votes += 1
        if margin >= self.cfg.speaker_switch_margin or \
                self._votes >= self.cfg.speaker_switch_votes:
            return best
        logger.debug(f"(locuteur douteux : {best} vs {self.current}, "
                     f"écart {margin:+.2f}, vote {self._votes} → j'attends)")
        return self.current

    def _analyse(self, window: np.ndarray):
        """Analyse une fenêtre de parole — finement découpée si possible."""
        parts = [(0, len(window), 1)]
        if self.segmenter is not None:
            try:
                parts = self.segmenter.split(window)
            except Exception as e:
                logger.debug(f"segmentation fine indisponible : {e}")
        if len(parts) > 1:
            logger.info(f"✂️  {len(parts)} voix se succèdent dans le même chunk")
        if any(n > 1 for _s, _e, n in parts):
            logger.info("🗣️🗣️ Chevauchement de voix détecté (attribué au dominant)")
        for start, end, _n in parts:
            who = self._identify(window[start:end])
            if who == self.ECHO:          # écho : ne change pas de locuteur
                logger.debug("(écho de l'Assistant dans la fenêtre — ignoré)")
                continue
            if who is not None and who != self.current:
                self._switch(who)

    def _switch(self, who: str):
        """Acte le changement : coupe le tronçon là où le challenger a surgi."""
        cut = self._cand_at if self._cand == who else len(self._frames)
        cut = max(0, min(cut, len(self._frames)))
        if self.current is not None and cut > 0:
            self.segments.append({"speaker": self.current,
                                  "frames": self._frames[:cut]})
            self._frames = self._frames[cut:]
        logger.info(f"🎙️→ Locuteur : {self.current or '?'} → {who}")
        self.current = who
        self._cand, self._votes = None, 0

    # ---- clôture ----
    def finish(self) -> List[tuple]:
        """[(locuteur, audio)] — tronçons trop courts fusionnés au voisin."""
        if self._win:                       # reste de fenêtre non analysé
            self._analyse(np.concatenate(self._win))
            self._win = []
        if self._frames:
            self.segments.append({"speaker": self.current, "frames": self._frames})
            self._frames = []
        min_len = int(self.cfg.speaker_min_segment_ms / 1000 * SR)
        out: List[tuple] = []
        for seg in self.segments:
            audio = np.concatenate(seg["frames"]) if seg["frames"] else None
            if audio is None or not len(audio):
                continue
            if out and (len(audio) < min_len or out[-1][0] == seg["speaker"]):
                # trop court (frontière incertaine) ou même locuteur → on recolle
                out[-1] = (out[-1][0], np.concatenate([out[-1][1], audio]))
            else:
                out.append((seg["speaker"], audio))
        return out


class NullSpeakerGate:
    """Gate désactivé : ne charge rien, ne distingue pas les voix.

    Utilisé quand --no-speaker-gate est passé (typiquement avec une AEC
    matérielle qui rend la distinction inutile). similarity_to_tts() renvoie
    toujours 0.0, donc le barge-in se décide sur la seule VAD.
    """

    available = False
    tts_embedding = None
    user_embeddings: dict = {}

    def set_tts_reference(self, audio):
        pass

    def similarity_to_tts(self, audio) -> float:
        return 0.0

    def add_user_reference(self, name, audio):
        return None

    def add_user_embedding(self, name, emb):
        pass

    def set_tts_embedding(self, emb):
        pass

    def best_user(self, audio):
        return None, 0.0

    def set_user_reference(self, audio):
        pass

    def similarity_to_user(self, audio) -> float:
        return 0.0


# ----------------------------------------------------------------------------
# STT (Whisper turbo via faster-whisper)
# ----------------------------------------------------------------------------
# Ordre de préférence des tailles Whisper (plus grand = plus capable = prioritaire).
# turbo = large-v3 distillé (~809M) : au-dessus de medium, sous les large complets.
_WHISPER_RANK = {
    "tiny": 1, "base": 2, "small": 3, "medium": 4,
    "turbo": 5, "large-v3-turbo": 5,
    "large": 6, "large-v1": 6, "large-v2": 7, "large-v3": 8,
}


def _resolve_whisper_path(configured: str) -> str:
    """Retourne un chemin/id Whisper utilisable.

    Principe « modèle manquant → repli, pas de crash » :
      1. le modèle configuré s'il existe (contient model.bin) ;
      2. sinon, le PLUS GROS modèle local dans models/whisper-fast-* ;
      3. sinon, un id à télécharger (large-v3-turbo) en dernier recours.
    """
    # Id de modèle faster-whisper (« small », « large-v3-turbo »…) : utilisé
    # tel quel — téléchargé au 1er lancement si absent du cache.
    if configured in _WHISPER_RANK:
        return configured

    p = Path(configured)
    if (p / "model.bin").exists() or (p.exists() and p.is_file()):
        return str(p)

    models_dir = ROOT / "models"
    candidates = []
    for d in sorted(models_dir.glob("whisper-fast-*")):
        if d.is_dir() and (d / "model.bin").exists():
            suffix = d.name[len("whisper-fast-"):]
            candidates.append((_WHISPER_RANK.get(suffix, 0), d))
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        best = candidates[0][1]
        others = ", ".join(d.name for _, d in candidates)
        logger.warning(f"⚠️  Whisper « {p.name} » absent → repli sur le plus gros local : "
                       f"{best.name} (dispo : {others})")
        return str(best)

    logger.warning(f"⚠️  Whisper « {p.name} » absent et aucun modèle local dans "
                   f"models/whisper-fast-* → téléchargement de large-v3-turbo.")
    return "large-v3-turbo"


class WhisperSTT:
    def __init__(self, cfg: Config, device: str):
        from faster_whisper import WhisperModel
        path = _resolve_whisper_path(cfg.whisper_path)
        compute = "float16" if device == "cuda" else "int8"
        self.model = WhisperModel(path, device=device, compute_type=compute)
        self.language = cfg.language
        # beam 1 en streaming (latence prioritaire), 5 sinon (précision max).
        self.beam_size = cfg.stt_beam_size or (1 if cfg.streaming_stt else 5)
        logger.info(f"✅ Whisper chargé ({Path(path).name}, {compute}, beam={self.beam_size})")

    def transcribe(self, audio: np.ndarray, initial_prompt: str = None) -> str:
        segments, _ = self.model.transcribe(
            audio.astype(np.float32),
            language=self.language,
            beam_size=self.beam_size,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
            initial_prompt=initial_prompt,  # contexte des segments précédents (mode streaming)
        )
        return " ".join(s.text.strip() for s in segments).strip()


class TurnDetector:
    """Fin de tour SÉMANTIQUE — LiveKit turn-detector (Qwen2.5-0.5B, ONNX INT8).

    Prédit, à partir du TEXTE transcrit (et du dernier tour assistant, crucial
    pour la précision), la probabilité que l'utilisateur ait fini sa phrase.
    CPU-only, ~15 ms par inférence. Utilisé comme LiveKit : sous eou_threshold,
    la phrase est jugée incomplète et le timer de silence est prolongé.
    """

    def __init__(self, cfg: Config):
        import onnxruntime as ort
        from transformers import AutoTokenizer
        d = Path(cfg.turn_detector_path)
        if not d.is_dir():
            raise FileNotFoundError(f"dossier turn-detector absent : {d}")
        onnx = next(d.glob("*.onnx"), None)
        if onnx is None:
            raise FileNotFoundError(f"aucun .onnx dans {d}")
        # local_files_only=True → si le dossier est incomplet on tombe tout de
        # suite au lieu de partir en download HF silencieux (gèle le démarrage).
        self.tokenizer = AutoTokenizer.from_pretrained(str(d), local_files_only=True)
        self.tokenizer.truncation_side = "left"   # garder la FIN de la conversation
        self.session = ort.InferenceSession(str(onnx),
                                            providers=["CPUExecutionProvider"])
        self.eot_id = self.tokenizer.convert_tokens_to_ids("<|im_end|>")
        self.cfg = cfg                 # seuil relu à chaque appel (réglable à chaud)
        logger.info(f"✅ Turn-detector chargé ({onnx.name}, seuil {cfg.eou_threshold})")

    @property
    def threshold(self) -> float:
        return self.cfg.eou_threshold

    @staticmethod
    def _normalize(text: str) -> str:
        """Normalisation du modèle multilingue : NFKC, minuscules, ponctuation
        retirée (apostrophes/tirets gardés), espaces réduits."""
        import unicodedata
        t = unicodedata.normalize("NFKC", text.lower())
        t = re.sub(r"[^\w\s'\-]", "", t)
        return re.sub(r"\s+", " ", t).strip()

    def probability(self, user_text: str, assistant_text: str = None) -> float:
        """p(fin de tour) après user_text. assistant_text = tour précédent."""
        msgs = []
        if assistant_text:
            msgs.append({"role": "assistant", "content": self._normalize(assistant_text)})
        msgs.append({"role": "user", "content": self._normalize(user_text)})
        chat = self.tokenizer.apply_chat_template(msgs, add_generation_prompt=False,
                                                  tokenize=False)
        ix = chat.rfind("<|im_end|>")   # le modèle prédit ce token : on le retire
        if ix >= 0:
            chat = chat[:ix]
        enc = self.tokenizer(chat, add_special_tokens=False, return_tensors="np",
                             truncation=True, max_length=128)
        logits = self.session.run(
            None, {"input_ids": enc["input_ids"].astype(np.int64)})[0][0, -1]
        e = np.exp(logits - logits.max())
        return float(e[self.eot_id] / e.sum())

    def is_finished(self, user_text: str, assistant_text: str = None) -> bool:
        p = self.probability(user_text, assistant_text)
        fini = p >= self.threshold
        logger.info(f"🔚 EOU p={p:.3f} → {'phrase finie' if fini else 'suite probable → patience'}")
        return fini


class StreamingTranscriber:
    """Transcription incrémentale : les segments audio partent à Whisper en
    tâche de fond PENDANT que l'utilisateur parle encore.

    Un objet par prise de parole. `feed()` empile un segment (non bloquant),
    le thread ouvrier les transcrit en FIFO — le texte déjà obtenu sert
    d'initial_prompt au segment suivant (cohérence aux frontières). `finish()`
    attend la fin de la file et rend le texte complet : à ce moment-là il ne
    reste généralement QUE le dernier segment à transcrire.
    """

    def __init__(self, stt: WhisperSTT):
        self.stt = stt
        self.q: "queue.Queue" = queue.Queue()
        self.texts: List[str] = []
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def _work(self):
        while True:
            audio = self.q.get()
            if audio is None:
                return
            prompt = " ".join(self.texts)[-200:] or None
            try:
                txt = self.stt.transcribe(audio, initial_prompt=prompt)
            except Exception as e:
                logger.error(f"❌ Transcription de segment : {e}")
                continue
            if txt:
                self.texts.append(txt)
                logger.info(f"📝 (partiel) {txt}")

    def feed(self, audio: np.ndarray):
        self.q.put(audio)

    def finish(self) -> str:
        self.q.put(None)
        self._thread.join()
        return " ".join(self.texts).strip()


# ----------------------------------------------------------------------------
# LLM simulé — streame des réponses bateau, phrase par phrase
# ----------------------------------------------------------------------------
class FakeLLM:
    """
    Remplace le vrai LLM pour tester le pipeline audio.
    Streame une réponse phrase par phrase (comme le ferait un vrai stream
    qu'on découperait aux frontières de phrases avant de l'envoyer au TTS).
    """

    CANNED = [
        "D'accord, je vois ce que tu veux dire.",
        "Laisse-moi te répondre point par point.",
        "Premièrement, c'est une excellente question.",
        "Et il y a plusieurs façons d'aborder le sujet.",
        "N'hésite pas à m'interrompre si tu veux préciser quelque chose.",
    ]

    def __init__(self):
        self._i = 0

    def stream(self, user_text: str) -> Iterator[str]:
        """Yield des phrases. Petit délai pour imiter la latence d'un LLM."""
        logger.info(f"🤖 (LLM simulé) reçu : « {user_text} »")
        # Réponse bateau qui tourne pour varier un peu
        n = 3
        for k in range(n):
            sentence = self.CANNED[(self._i + k) % len(self.CANNED)]
            time.sleep(0.15)  # imite le temps de génération
            yield sentence
        self._i = (self._i + n) % len(self.CANNED)


# ----------------------------------------------------------------------------
# LLM : Claude via le Claude Agent SDK (forfait Max, PAS l'API facturée)
# ----------------------------------------------------------------------------
class ClaudeLLM:
    """Cerveau = Claude piloté par le Claude Agent SDK.

    Deux modes d'auth, MÊME harnais agentic (outils, boucle, permissions) :
      • Forfait Max  : `claude login` + ANTHROPIC_API_KEY NON défini (défaut).
      • API au token : passer `api_key=` (ou --api-key/--use-api en CLI). Note :
        WebSearch est facturé en plus des tokens côté API.
    Prérequis commun : pip install claude-agent-sdk (Python 3.10+).

    Le SDK est asynchrone : on le fait tourner dans un event loop sur un thread
    de fond et on expose un générateur SYNCHRONE de phrases, compatible avec la
    boucle de l'agent et le TTS phrase par phrase. Session persistante
    (ClaudeSDKClient) → le contexte est conservé d'un tour à l'autre.
    """

    SENTENCE_END = ".!?…:\n"

    SPEECH_RULES = (
        " Tes réponses sont LUES À VOIX HAUTE : ne donne JAMAIS d'URL, de lien, de "
        "section « Sources », d'adresse web, de markdown (pas de #, *, [texte](lien), "
        "ni backticks), de listes à puces ni de tableaux. Formule uniquement la "
        "réponse en phrases naturelles, courtes et faciles à prononcer."
    )

    DEFAULT_SYSTEM = (
        "Tu es un assistant vocal francophone. L'utilisateur te parle et tu réponds "
        "de façon naturelle et concise." + SPEECH_RULES
    )

    AGENT_SYSTEM = (
        "Tu es un assistant vocal francophone qui PEUT agir : chercher sur le web "
        "(WebSearch/WebFetch) et écrire puis exécuter des scripts Python en local "
        "(Write + Bash) pour répondre aux demandes. Avant une action longue "
        "(recherche, exécution de code), annonce-la en une phrase courte (« Je "
        "cherche… », « Je code ça… »). À la fin, donne le résultat en quelques phrases, "
        "sans lire le code ni les commandes à voix haute. "
        "IMPORTANT — c'est une conversation VOCALE en temps réel : ne monopolise "
        "jamais la parole. Toute tâche de plus de ~20 secondes (gros script, "
        "longue analyse, sous-agent Task) doit être lancée en ARRIÈRE-PLAN "
        "(run_in_background) : annonce-la, TERMINE ton tour aussitôt pour rendre "
        "la main, et donne le résultat au tour suivant quand il est prêt."
        + SPEECH_RULES
    )

    # Outils en LECTURE seule : autorisés sans confirmation (mode GUI).
    AUTO_ALLOW_TOOLS = {"Read", "Glob", "Grep", "WebSearch", "WebFetch"}

    def __init__(self, system_prompt: str = None, agent_mode: bool = False,
                 workdir: str = None, api_key: str = None, recall_dir: str = None,
                 model: str = None, resume_text: str = None, playwright: bool = False,
                 speakers: List[str] = None,
                 permission_cb: Callable[[str, str], bool] = None):
        import asyncio
        import threading
        self.model = model
        self.playwright = playwright and agent_mode   # navigateur : mode agent only
        self.speakers = speakers or []
        # GUI : callback (outil, détail) -> bool pour CONFIRMER chaque action
        # sensible. None (CLI) = bypassPermissions comme avant (pas de console
        # utilisable pour valider en pleine session vocale).
        self.permission_cb = permission_cb
        # Moniteur d'activité (GUI) : outils/sous-agents du tour, avec statut.
        # ⏳ en cours · ✔ terminé · 🌀 continue en arrière-plan après le tour.
        from collections import deque
        self.activity = deque(maxlen=80)

        if api_key:
            # Mode API ASSUMÉ : on pose la clé pour le CLI bundlé. Même harnais
            # agentic que le forfait Max, mais facturé au token.
            os.environ["ANTHROPIC_API_KEY"] = api_key
            logger.info("🔑 Mode API : requêtes facturées au token (pas le forfait Max).")
        elif os.environ.get("ANTHROPIC_API_KEY"):
            # Clé présente sans avoir été demandée → probablement involontaire.
            logger.warning(
                "⚠️  ANTHROPIC_API_KEY est défini → le SDK facturera l'API au lieu "
                "d'utiliser ton forfait Max. Retire-la (`Remove-Item env:ANTHROPIC_API_KEY`) "
                "pour le Max, ou passe --api-key/--use-api pour assumer le mode API."
            )

        self.agent_mode = agent_mode
        self._auth_label = "API (token)" if api_key else "forfait Max"
        self._interrupted = False   # True si la dernière réponse a été coupée (barge-in)
        self.workdir = str(Path(workdir).resolve()) if workdir else str(ROOT / "agent_workspace")
        self.system_prompt = system_prompt or (self.AGENT_SYSTEM if agent_mode else self.DEFAULT_SYSTEM)
        if agent_mode and recall_dir:
            # On indique à l'agent où retrouver l'historique des échanges, qu'il
            # peut consulter avec Read/Grep/Glob (cwd = workdir) si l'utilisateur
            # fait référence à une discussion passée.
            rel = os.path.relpath(recall_dir, self.workdir)
            self.system_prompt += (
                f" L'historique de tes conversations passées est enregistré dans le "
                f"dossier « {rel} » (fichiers .md). Si l'utilisateur évoque un échange "
                f"antérieur, consulte-les avec Grep ou Read avant de répondre."
            )
        if self.playwright:
            self.system_prompt += (
                " Tu disposes aussi d'un NAVIGATEUR pilotable (outils mcp__playwright) : "
                "ouvrir des pages, cliquer, remplir des formulaires, lire le contenu — "
                "utile quand WebFetch ne suffit pas (pages dynamiques, connexions)."
            )
        if len(self.speakers) > 1:
            self.system_prompt += (
                f" Plusieurs interlocuteurs partagent ce micro : "
                f"{', '.join(self.speakers)}. Chaque message vocal est préfixé par "
                f"[Locuteur : Prénom] — tiens compte de QUI te parle et adresse-toi "
                f"à la bonne personne."
            )
        if resume_text:
            # Reprise de session (--resume) : la conversation précédente entre
            # directement dans le contexte, comme si elle venait d'avoir lieu.
            self.system_prompt += (
                "\n\nReprise de session — voici la conversation PRÉCÉDENTE avec cet "
                "utilisateur ; continue naturellement là où elle s'était arrêtée :\n\n"
                + resume_text
            )
        if agent_mode:
            Path(self.workdir).mkdir(parents=True, exist_ok=True)
            logger.info(f"🛠️  Mode agent : outils web + code Python activés (dossier : {self.workdir})")
        # Event loop dédié sur un thread de fond (le SDK est async).
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

        try:
            asyncio.run_coroutine_threadsafe(self._setup(), self._loop).result()
        except Exception as e:
            logger.error(f"❌ Échec d'init du Claude Agent SDK : {e}")
            logger.error("Vérifie : `pip install claude-agent-sdk` puis `claude login` (compte Max).")
            raise
        logger.info(f"✅ Claude (Agent SDK, {self._auth_label}, modèle : {self.model or 'défaut'}) prêt")

    def _run_loop(self):
        import asyncio
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def close(self):
        """Ferme proprement le client SDK et son event loop (best effort)."""
        import asyncio
        try:
            fut = asyncio.run_coroutine_threadsafe(
                self._client.__aexit__(None, None, None), self._loop)
            fut.result(timeout=5)
        except Exception as e:
            logger.debug(f"close client : {e}")
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass

    async def _setup(self):
        import asyncio
        import claude_agent_sdk as sdk
        from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions
        if self.agent_mode:
            # Claude Code vocal : outils web + code local. bypassPermissions car on
            # ne peut pas valider à l'oral ; cwd = dossier dédié pour limiter la casse.
            allowed = ["WebSearch", "WebFetch", "Bash", "Write", "Edit", "Read",
                       "Glob", "Grep", "Task"]   # Task = sous-agents (arrière-plan)
            mcp_servers = {}
            if self.playwright:
                # Navigateur pilotable (MCP Playwright officiel). --browser msedge :
                # utilise l'Edge déjà installé sur Windows → aucun téléchargement
                # de navigateur ; seul le paquet npm est récupéré au 1er lancement.
                mcp_servers["playwright"] = {
                    "command": "npx",
                    "args": ["-y", "@playwright/mcp@latest", "--browser", "msedge"],
                }
                allowed.append("mcp__playwright")   # autorise tous ses outils
                logger.info("🌐 MCP Playwright activé (navigateur Edge pilotable)")

            if self.permission_cb is not None:
                # Mode GUI : CONFIRMATION humaine pour chaque action sensible ;
                # les outils en lecture seule passent sans dialogue.
                import asyncio as _aio
                Allow = getattr(sdk, "PermissionResultAllow")
                Deny = getattr(sdk, "PermissionResultDeny")

                async def can_use_tool(tool_name, tool_input, _context):
                    if tool_name in self.AUTO_ALLOW_TOOLS:
                        return Allow()
                    detail = ""
                    if isinstance(tool_input, dict):
                        detail = str(tool_input.get("command")
                                     or tool_input.get("file_path")
                                     or tool_input.get("url")
                                     or tool_input.get("description")
                                     or tool_input)[:300]
                    loop = _aio.get_running_loop()
                    ok = await loop.run_in_executor(
                        None, self.permission_cb, tool_name, detail)
                    logger.info(f"🔐 {tool_name} : "
                                f"{'autorisé' if ok else 'REFUSÉ'} par l'utilisateur")
                    return Allow() if ok else Deny(
                        message="Action refusée par l'utilisateur (GUI).")

                options = ClaudeAgentOptions(
                    system_prompt=self.system_prompt,
                    model=self.model,
                    allowed_tools=allowed,
                    mcp_servers=mcp_servers,
                    permission_mode="default",
                    can_use_tool=can_use_tool,
                    cwd=self.workdir,
                    include_partial_messages=True,
                )
            else:
                options = ClaudeAgentOptions(
                    system_prompt=self.system_prompt,
                    model=self.model,
                    allowed_tools=allowed,
                    mcp_servers=mcp_servers,
                    permission_mode="bypassPermissions",
                    cwd=self.workdir,
                    include_partial_messages=True,
                )
        else:
            # Pur dialogue : aucun outil.
            options = ClaudeAgentOptions(
                system_prompt=self.system_prompt,
                model=self.model,
                allowed_tools=[],
                disallowed_tools=["*"],
                permission_mode="dontAsk",
                include_partial_messages=True,
            )
        self._client = ClaudeSDKClient(options=options)
        await self._client.__aenter__()
        self._lock = asyncio.Lock()         # sérialise les tours (pas de query() concurrents)

    def interrupt(self):
        """Barge-in : stoppe la génération EN COURS côté serveur.

        Sans ça, Claude continue de générer une réponse que plus personne ne
        lit : quota consommé pour rien, verrou tenu (latence au tour suivant)
        et contexte pollué par un texte jamais entendu. Fire-and-forget : on
        ne bloque pas la capture de la suite de la parole utilisateur.
        """
        import asyncio
        self._interrupted = True
        try:
            asyncio.run_coroutine_threadsafe(self._client.interrupt(), self._loop)
        except Exception as e:
            logger.debug(f"interrupt SDK ignoré : {e}")

    def stream(self, user_text: str) -> Iterator[str]:
        """Générateur SYNCHRONE de phrases (compatible boucle + TTS)."""
        import asyncio
        import queue as _queue

        if self._interrupted:
            # Claude « croit » avoir tout dit : on lui signale que la fin de sa
            # réponse précédente n'a pas été entendue.
            user_text = (
                "[Note : l'utilisateur t'a interrompu à l'oral pendant ta réponse "
                "précédente ; il n'en a entendu que le début.] " + user_text
            )
            self._interrupted = False

        logger.info(f"🤖 Claude reçoit : « {user_text} »")
        q: "_queue.Queue" = _queue.Queue()
        SENTINEL = object()
        asyncio.run_coroutine_threadsafe(self._produce(user_text, q, SENTINEL), self._loop)

        buf = ""
        # Réponse BRUTE conservée à part : ce qu'on émet est nettoyé pour la
        # voix (backticks et URL retirés), or c'est exactement ce dont le
        # post-traitement a besoin — un bloc de code ou un lien à recopier.
        self.last_raw = ""
        while True:
            item = q.get()
            if item is SENTINEL:
                break
            buf += item
            self.last_raw += item
            # Émettre dès qu'une phrase est complète → faible latence vers le TTS.
            idx = self._sentence_boundary(buf)
            while idx is not None:
                sentence = self._clean_for_speech(buf[:idx + 1])
                buf = buf[idx + 1:]
                if sentence:
                    yield sentence
                idx = self._sentence_boundary(buf)
        tail = self._clean_for_speech(buf)
        if tail:
            yield tail

    @classmethod
    def _sentence_boundary(cls, s: str):
        for i, ch in enumerate(s):
            if ch in cls.SENTENCE_END:
                return i
        return None

    @staticmethod
    def _clean_for_speech(s: str) -> str:
        """Retire ce qui ne se dit pas à voix haute (URL, markdown) — filet de sécurité."""
        import re
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)   # [texte](url) -> texte
        s = re.sub(r"https?://\S+", "", s)               # URL nues
        s = re.sub(r"`+", "", s)                          # backticks
        s = re.sub(r"[*#_]{1,3}", "", s)                 # marqueurs markdown
        s = re.sub(r"\s{2,}", " ", s)                    # espaces multiples
        return s.strip()

    async def _produce(self, user_text, q, sentinel):
        import claude_agent_sdk as sdk
        StreamEvent = getattr(sdk, "StreamEvent", None)
        got_delta = False
        try:
            async with self._lock:          # un seul tour à la fois sur le client
                await self._client.query(user_text)
                async for message in self._client.receive_response():
                    if StreamEvent is not None and isinstance(message, StreamEvent):
                        ev = getattr(message, "event", None) or {}
                        if ev.get("type") == "content_block_delta":
                            delta = ev.get("delta") or {}
                            if delta.get("type") == "text_delta":
                                txt = delta.get("text", "")
                                if txt:
                                    got_delta = True
                                    q.put(txt)
                    elif isinstance(message, sdk.AssistantMessage):
                        ToolUseBlock = getattr(sdk, "ToolUseBlock", None)
                        for block in message.content:
                            if ToolUseBlock is not None and isinstance(block, ToolUseBlock):
                                inp = getattr(block, "input", None)
                                detail = ""
                                if isinstance(inp, dict):
                                    d = (inp.get("query") or inp.get("command")
                                         or inp.get("url") or inp.get("file_path")
                                         or inp.get("description") or inp.get("prompt") or "")
                                    detail = (" : " + str(d)[:80]) if d else ""
                                logger.info(f"🔧 {block.name}{detail}")
                                # Moniteur d'activité (GUI)
                                self.activity.append({
                                    "t": time.strftime("%H:%M:%S"),
                                    "name": block.name,
                                    "detail": detail.lstrip(" :").strip(),
                                    "status": "⏳",
                                    "id": getattr(block, "id", None),
                                })
                            elif isinstance(block, sdk.TextBlock) and block.text and not got_delta:
                                # Repli si le streaming delta n'est pas disponible.
                                q.put(block.text)
                    else:
                        # Résultats d'outils (UserMessage → ToolResultBlock) :
                        # on marque l'entrée correspondante comme terminée.
                        TRB = getattr(sdk, "ToolResultBlock", None)
                        content = getattr(message, "content", None)
                        if TRB is not None and isinstance(content, list):
                            for blk in content:
                                if isinstance(blk, TRB):
                                    tid = getattr(blk, "tool_use_id", None)
                                    for e in self.activity:
                                        if e["id"] == tid and e["status"] == "⏳":
                                            e["status"] = "✔"
        except Exception as e:
            msg = str(e)
            if any(k in msg.lower() for k in ("limit", "quota", "rate", "overload")):
                logger.error(f"❌ Limite du forfait/API atteinte : {msg}")
                logger.error("💡 Utilise 🔁 Reconnexion (GUI) : réessayer plus tard "
                             "ou basculer sur une clé API — la session vocale et le "
                             "contexte sont conservés.")
                q.put("Ma limite d'utilisation est atteinte. Reconnecte-moi plus "
                      "tard, ou bascule sur l'API — je garde le contexte.")
            else:
                logger.error(f"❌ Erreur Claude SDK : {e}")
                q.put("Désolé, je n'ai pas pu répondre.")
        finally:
            # Fin de tour : ce qui n'a pas rendu de résultat continue en
            # ARRIÈRE-PLAN (Task/Bash run_in_background) → statut 🌀.
            for e in self.activity:
                if e["status"] == "⏳":
                    e["status"] = "🌀"
            q.put(sentinel)


class LocalChatLLM:
    """Cerveau VOCAL servi localement : GGUF via llama.cpp, ou API OpenAI.

    C'est l'un des deux cerveaux de l'application — celui qui RÉPOND à
    l'interlocuteur (l'autre, le LLM spécialisé de local_llm.py, ne parle
    jamais). Même contrat que ClaudeLLM (flux de phrases, interrupt, close),
    donc interchangeable avec Claude ou Copilot dans la boucle vocale.

    Deux backends, choisis explicitement par `llm_backend` :

    - « llamacpp » : le modèle est chargé dans le processus. Le nombre de
      couches envoyées sur le GPU est calculé d'après la VRAM réellement libre
      — le reste tourne en RAM système, sans risque de saturation. Les poids
      passent par LlamaPool : si le LLM spécialisé pointe le même fichier, il
      n'est chargé qu'une fois ;
    - « openai » : on interroge un serveur compatible OpenAI (llama-server,
      Ollama, vLLM, LM Studio). Utile pour un gros modèle, un partage entre
      applications, ou les options de placement fines de llama.cpp
      (--cpu-moe, --override-tensor) que le binding Python n'expose pas.
    """

    SENTENCE_END = ClaudeLLM.SENTENCE_END
    SPEECH_RULES = ClaudeLLM.SPEECH_RULES
    DEFAULT_SYSTEM = ("Tu es un assistant vocal francophone. Tu réponds de façon "
                      "naturelle, brève et directe." + ClaudeLLM.SPEECH_RULES)

    def __init__(self, cfg: Config, planner: Optional["DevicePlanner"] = None,
                 system_prompt: str = None, resume_text: str = None):
        self.cfg = cfg
        self.system_prompt = system_prompt or self.DEFAULT_SYSTEM
        if resume_text:
            self.system_prompt += ("\n\nReprise de session — conversation "
                                   "précédente :\n" + resume_text)
        self.history: List[dict] = []
        self._stop = threading.Event()
        self.activity = __import__("collections").deque(maxlen=80)
        self.model = None
        self._pret = None            # prêt LlamaPool (poids éventuellement partagés)
        self.api_base = (cfg.llm_api_base or "").rstrip("/") or None
        if cfg.llm_backend == "openai":
            if not self.api_base:
                raise ValueError(
                    "Cerveau « openai » : renseigne l'URL du serveur "
                    "(llm_api_base), par exemple http://127.0.0.1:8080/v1")
            logger.info(f"🧠 Cerveau vocal : API {self.api_base} "
                        f"(modèle « {cfg.llm_api_model} »)")
        else:
            self.api_base = None     # « llamacpp » : embarqué, quoi qu'il arrive
            self._load_model(planner)

    # ---------------------------------------------------------- chargement --
    @staticmethod
    def resolve_gguf(chemin: str) -> Path:
        """Fichier GGUF désigné par `chemin` (fichier direct, ou dossier).

        Statique et publique : le LLM spécialisé s'en sert aussi pour savoir
        s'il vise le MÊME fichier que le cerveau vocal — donc s'il peut en
        mutualiser les poids. Les mmproj (projecteurs vision) sont écartés :
        ce ne sont pas des modèles de langage.
        """
        p = Path(chemin)
        if p.is_file():
            return p
        if p.is_dir():
            ggufs = sorted(g for g in p.glob("*.gguf")
                           if "mmproj" not in g.name.lower())
            if ggufs:
                return ggufs[0]
        raise FileNotFoundError(
            f"Aucun modèle .gguf dans « {p} ». Dépose un fichier GGUF "
            f"(ex. Qwen2.5-7B-Instruct-Q4_K_M.gguf) ou renseigne "
            f"llm_model_path.")

    def _resolve_gguf(self) -> Path:
        return self.resolve_gguf(self.cfg.llm_model_path)

    @staticmethod
    def _gguf_block_count(path: Path) -> Optional[int]:
        """Nombre de blocs transformeur lu dans l'entête GGUF, sans charger.

        Sert à répartir correctement les couches GPU/CPU : « 24 sur 28 » n'a de
        sens que si l'on connaît le total. La clé « <archi>.block_count » précède
        les gros tableaux du tokenizer, la lecture s'arrête donc tout de suite.
        Renvoie None si l'entête n'est pas exploitable (l'appelant a un défaut).
        """
        TAILLE = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1,
                  10: 8, 11: 8, 12: 8}          # types GGUF de taille fixe
        try:
            with open(path, "rb") as f:
                if f.read(4) != b"GGUF":
                    return None
                f.seek(4 + 8, 1)                # version + nombre de tenseurs
                nb_kv = struct.unpack("<Q", f.read(8))[0]

                def lire_chaine() -> bytes:
                    n = struct.unpack("<Q", f.read(8))[0]
                    return f.read(n)

                def sauter(t: int):
                    if t in TAILLE:
                        f.seek(TAILLE[t], 1)
                    elif t == 8:                # chaîne
                        lire_chaine()
                    elif t == 9:                # tableau
                        st = struct.unpack("<I", f.read(4))[0]
                        n = struct.unpack("<Q", f.read(8))[0]
                        if st in TAILLE:
                            f.seek(TAILLE[st] * n, 1)
                        elif st == 8:
                            for _ in range(n):
                                lire_chaine()
                        else:
                            raise ValueError(f"type de tableau {st}")
                    else:
                        raise ValueError(f"type {t}")

                for _ in range(nb_kv):
                    cle = lire_chaine()
                    t = struct.unpack("<I", f.read(4))[0]
                    if cle.endswith(b".block_count") and t in (4, 5, 10, 11):
                        return int.from_bytes(f.read(TAILLE[t]), "little",
                                              signed=t in (5, 11))
                    sauter(t)
        except Exception:
            return None
        return None

    def _load_model(self, planner: Optional["DevicePlanner"]):
        try:
            from local_llm import LlamaPool
        except ImportError as e:
            raise RuntimeError(
                "Le module local_llm est introuvable (il porte la mutualisation "
                "des poids llama.cpp).") from e
        gguf = self._resolve_gguf()
        taille_mb = gguf.stat().st_size / 2**20
        blocs = self._gguf_block_count(gguf)
        # Le poids du fichier donne la VRAM nécessaire (+ ~20 % de contexte).
        couches = (planner.gpu_layers_for_llm(taille_mb * 1.2, blocs) if planner
                   else 0)
        logger.info(f"🧠 Chargement du cerveau vocal : {gguf.name} "
                    f"({taille_mb:.0f} Mo"
                    + (f", {blocs} blocs" if blocs else "")
                    + f", n_gpu_layers={couches})…")
        t0 = time.time()
        # Le pool gère le repli CPU (llama.cpp masque la cause d'un échec de
        # chargement) et rend les mêmes poids si le LLM spécialisé les a déjà.
        self._pret = LlamaPool.acquire(
            str(gguf), n_ctx=self.cfg.llm_n_ctx, n_gpu_layers=couches,
            n_threads=self.cfg.llm_threads or None, etiquette="Cerveau vocal")
        self.model = self._pret.model
        logger.info(f"✅ Cerveau vocal prêt ({time.time() - t0:.1f}s)")

    # -------------------------------------------------------------- usage --
    def interrupt(self):
        """Barge-in : coupe la génération en cours (le flux s'arrête net)."""
        self._stop.set()

    def close(self):
        # Les poids peuvent être empruntés par le LLM spécialisé : on rend le
        # prêt, le pool ne libère qu'au dernier.
        if self._pret is not None:
            from local_llm import LlamaPool
            LlamaPool.release(self._pret)
            self._pret = None
        self.model = None

    def _messages(self, user_text: str) -> List[dict]:
        msgs = [{"role": "system", "content": self.system_prompt}]
        msgs += self.history[-8:]                 # contexte court = latence courte
        msgs.append({"role": "user", "content": user_text})
        return msgs

    @staticmethod
    def chat_url(api_base: str) -> str:
        """URL de complétion, que l'utilisateur ait saisi « …/v1 » ou non.

        Les serveurs locaux s'annoncent des deux façons (llama-server donne
        http://127.0.0.1:8080, LM Studio http://127.0.0.1:1234/v1) : coller
        « /v1 » systématiquement produirait un /v1/v1 introuvable.
        """
        base = api_base.rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        return base + "/chat/completions"

    def _tokens(self, user_text: str) -> Iterator[str]:
        """Flux de fragments de texte, quelle que soit la source."""
        if self.api_base:
            import httpx
            entetes = ({"Authorization": f"Bearer {self.cfg.llm_api_key}"}
                       if self.cfg.llm_api_key else None)
            with httpx.stream(
                    "POST", self.chat_url(self.api_base),
                    json={"model": self.cfg.llm_api_model,
                          "messages": self._messages(user_text), "stream": True,
                          "temperature": self.cfg.llm_temperature,
                          "max_tokens": self.cfg.llm_max_tokens},
                    headers=entetes, timeout=120.0) as r:
                r.raise_for_status()
                for ligne in r.iter_lines():
                    if self._stop.is_set() or not ligne:
                        break
                    if ligne.startswith("data: "):
                        data = ligne[6:]
                        if data.strip() == "[DONE]":
                            break
                        try:
                            delta = json.loads(data)["choices"][0]["delta"]
                        except Exception:
                            continue
                        if delta.get("content"):
                            yield delta["content"]
            return
        # Modèle embarqué, poids possiblement partagés : on tient le verrou
        # pendant TOUTE la génération (un Llama n'est pas réentrant). Le `with`
        # vaut try/finally : même abandonné en plein barge-in, le générateur
        # rend le verrou — sans quoi le LLM spécialisé resterait bloqué.
        with self._pret:
            for part in self.model.create_chat_completion(
                    messages=self._messages(user_text), stream=True,
                    temperature=self.cfg.llm_temperature,
                    max_tokens=self.cfg.llm_max_tokens):
                if self._stop.is_set():
                    break
                delta = part["choices"][0].get("delta", {})
                if delta.get("content"):
                    yield delta["content"]

    def stream(self, user_text: str) -> Iterator[str]:
        """Générateur de PHRASES (même contrat que ClaudeLLM)."""
        self._stop.clear()
        logger.info(f"🤖 Cerveau vocal reçoit : « {user_text} »")
        buf, complet = "", ""
        try:
            for morceau in self._tokens(user_text):
                buf += morceau
                complet += morceau
                idx = ClaudeLLM._sentence_boundary(buf)
                while idx is not None:
                    phrase = ClaudeLLM._clean_for_speech(buf[:idx + 1])
                    buf = buf[idx + 1:]
                    if phrase:
                        yield phrase
                    idx = ClaudeLLM._sentence_boundary(buf)
        except Exception as e:
            logger.error(f"❌ LLM local : {e}")
            yield "Désolé, mon modèle local n'a pas pu répondre."
            return
        reste = ClaudeLLM._clean_for_speech(buf)
        if reste:
            yield reste
        # Réponse brute : le post-traitement en a besoin (blocs de code, URL),
        # que le nettoyage pour la voix aurait justement supprimés.
        self.last_raw = complet
        if complet.strip():
            self.history += [{"role": "user", "content": user_text},
                             {"role": "assistant", "content": complet.strip()}]


# ----------------------------------------------------------------------------
# TTS (XTTS-v2) — synthèse en streaming
# ----------------------------------------------------------------------------
class XttsTTS:
    def __init__(self, cfg: Config, device: str):
        if not cfg.speaker_ref:
            raise ValueError("--speaker-ref est requis (wav de voix à cloner).")
        if not Path(cfg.speaker_ref).exists():
            raise FileNotFoundError(cfg.speaker_ref)

        # torchaudio>=2.x délègue le chargement à torchcodec, qui exige les DLL
        # FFmpeg (souvent absentes sous Windows). On remplace torchaudio.load par
        # un chargement soundfile (déjà installé) pour éviter cette dépendance.
        self._patch_torchaudio_load()

        from TTS.tts.configs.xtts_config import XttsConfig
        from TTS.tts.models.xtts import Xtts
        from TTS.utils.manage import ModelManager

        logger.info("Chargement de XTTS-v2 (téléchargement au 1er lancement)…")
        model_name = "tts_models/multilingual/multi-dataset/xtts_v2"
        model_path, _, _ = ModelManager().download_model(model_name)

        config = XttsConfig()
        config.load_json(str(Path(model_path) / "config.json"))
        self.model = Xtts.init_from_config(config)
        self.model.load_checkpoint(config, checkpoint_dir=str(model_path), eval=True)
        if device == "cuda":
            self.model.cuda()
        self.language = cfg.language
        self.sample_rate = TTS_SR

        logger.info("Calcul des latents de la voix de référence…")
        self.gpt_cond_latent, self.speaker_embedding = \
            self.model.get_conditioning_latents(audio_path=[cfg.speaker_ref])
        logger.info("✅ XTTS-v2 prêt")

    @staticmethod
    def _patch_torchaudio_load():
        """Remplace torchaudio.load par un chargement soundfile (évite FFmpeg/torchcodec)."""
        import torch
        import torchaudio
        import soundfile as sf

        def _sf_load(path, *args, **kwargs):
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            # soundfile -> (frames, channels) ; torchaudio attend (channels, frames)
            return torch.from_numpy(data.T).contiguous(), sr

        torchaudio.load = _sf_load

    def stream(self, text: str) -> Iterator[np.ndarray]:
        """Yield des chunks audio float32 mono @ TTS_SR au fil de la synthèse."""
        if not text.strip():
            return
        chunks = self.model.inference_stream(
            text, self.language, self.gpt_cond_latent, self.speaker_embedding,
        )
        for chunk in chunks:
            yield chunk.detach().cpu().numpy().astype(np.float32)


# ----------------------------------------------------------------------------
# TTS (Piper) — léger, temps réel sur CPU, voix générique (pas de clonage)
# ----------------------------------------------------------------------------
class PiperTTS:
    def __init__(self, cfg: Config):
        from piper import PiperVoice
        path = cfg.piper_voice
        if not Path(path).exists():
            raise FileNotFoundError(
                f"Voix Piper introuvable : {path}\n"
                f"Télécharge-la : python -m piper.download_voices fr_FR-siwis-medium --data-dir models/piper"
            )
        self.voice = PiperVoice.load(path)
        # Le sample rate est dans le .json de la voix (lecture robuste en UTF-8).
        import json
        with open(path + ".json", encoding="utf-8") as f:
            self.sample_rate = json.load(f)["audio"]["sample_rate"]
        self.language = cfg.language
        logger.info(f"✅ Piper chargé ({Path(path).name}, {self.sample_rate} Hz)")

    def stream(self, text: str) -> Iterator[np.ndarray]:
        """Yield des chunks audio float32 mono au fil de la synthèse."""
        if not text.strip():
            return
        for chunk in self.voice.synthesize(text):
            yield np.asarray(chunk.audio_float_array, dtype=np.float32)


# ----------------------------------------------------------------------------
# TTS (Kokoro-82M) — meilleure qualité que Piper, temps réel sur CPU, voix FR
# ----------------------------------------------------------------------------
# Catalogue des voix Kokoro-82M (préfixe = langue : a=EN-US, b=EN-GB, e=ES,
# f=FR, h=HI, i=IT, j=JA, p=PT-BR, z=ZH ; 2e lettre : f/m = femme/homme).
# Les .pt se téléchargent à la demande au premier usage (cache HF).
KOKORO_VOICES = [
    "ff_siwis",                                                        # FR
    "af_alloy", "af_aoede", "af_bella", "af_heart", "af_jessica",
    "af_kore", "af_nicole", "af_nova", "af_river", "af_sarah", "af_sky",
    "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam",
    "am_michael", "am_onyx", "am_puck", "am_santa",
    "bf_alice", "bf_emma", "bf_isabella", "bf_lily",
    "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
    "ef_dora", "em_alex", "em_santa",
    "hf_alpha", "hf_beta", "hm_omega", "hm_psi",
    "if_sara", "im_nicola",
    "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jm_kumo",
    "pf_dora", "pm_alex", "pm_santa",
    "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi",
    "zm_yunjian", "zm_yunxi", "zm_yunxia", "zm_yunyang",
]


def kokoro_cached_voices() -> set:
    """Voix Kokoro déjà téléchargées (cache HF local)."""
    return {p.stem for p in _HF_HOME.rglob("*.pt") if p.parent.name == "voices"}


class KokoroTTS:
    def __init__(self, cfg: Config):
        # Couper le logger kokoro (loguru + logging) → "Defaulting repo_id", etc.
        try:
            from loguru import logger as _loguru
            _loguru.disable("kokoro")
        except Exception:
            pass
        logging.getLogger("kokoro").setLevel(logging.ERROR)
        # espeak/phonemizer : warnings G2P (switches de langue, count mismatch) → off
        for _name in ("phonemizer", "espeakng_loader", "espeak"):
            logging.getLogger(_name).setLevel(logging.ERROR)

        with warnings.catch_warnings():           # ceinture + bretelles au chargement
            warnings.simplefilter("ignore")
            from kokoro import KPipeline
            self._pipeline = KPipeline(lang_code=cfg.kokoro_lang,
                                       repo_id="hexgrad/Kokoro-82M")  # "f" = français
        self.voice = cfg.kokoro_voice
        self.sample_rate = 24000   # Kokoro sort en 24 kHz
        self.language = cfg.language
        logger.info(f"✅ Kokoro chargé (voix {self.voice}, {self.sample_rate} Hz)")

    def stream(self, text: str) -> Iterator[np.ndarray]:
        """Yield des chunks audio float32 mono au fil de la synthèse."""
        if not text.strip():
            return
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _gs, _ps, audio in self._pipeline(text, voice=self.voice):
                arr = audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio)
                yield arr.astype(np.float32).reshape(-1)


def build_tts(cfg: Config, device: str):
    """Instancie le moteur TTS choisi (piper, kokoro ou xtts)."""
    if cfg.tts_engine == "piper":
        return PiperTTS(cfg)
    if cfg.tts_engine == "kokoro":
        return KokoroTTS(cfg)
    return XttsTTS(cfg, device)


# ----------------------------------------------------------------------------
# Presse-papier : la voie rapide pour remonter de l'information
# ----------------------------------------------------------------------------
class Presse:
    """Accès au presse-papier Windows, sans dépendance ni fenêtre.

    Deux API seulement, et la distinction entre elles est le cœur du dispositif :

    - `numero()` lit le compteur de modifications. Il n'OUVRE PAS le
      presse-papier et n'en révèle pas le contenu — c'est ce qui permet de
      guetter un changement sans jamais regarder ce que l'utilisateur copie ;
    - `lire()` ouvre pour de bon. On ne l'appelle QUE lorsqu'une règle attend
      effectivement un collage (cf. PresseWatcher).

    Le presse-papier est une ressource exclusive à l'échelle du système : une
    autre application peut le tenir au moment où l'on demande. D'où les
    tentatives espacées plutôt qu'un échec sec.
    """

    CF_TEXTE, CF_IMAGE, CF_FICHIERS = 13, 8, 15      # UNICODETEXT, DIB, HDROP
    GMEM_MOVEABLE = 0x0002

    def __init__(self):
        self.u32 = ctypes.windll.user32
        self.k32 = ctypes.windll.kernel32
        self.k32.GlobalLock.restype = ctypes.c_void_p
        self.k32.GlobalAlloc.restype = ctypes.c_void_p
        self.u32.GetClipboardData.restype = ctypes.c_void_p

    def numero(self) -> int:
        """Compteur de modifications du presse-papier (0 si indisponible)."""
        try:
            return int(self.u32.GetClipboardSequenceNumber())
        except Exception:
            return 0

    def types_presents(self) -> set:
        """TOUS les formats disponibles, sans ouvrir le presse-papier.

        Un « copier » depuis un navigateur ou un tableur dépose couramment
        plusieurs formats à la fois. Ne rendre que le premier ferait passer
        « du texte ET une image » pour « du texte » — et la catégorielle
        `presse_papier_type_present` (§ E.3) ne pourrait jamais valoir
        « les_deux ».
        """
        presents = set()
        for fmt, nom in ((self.CF_TEXTE, "texte"), (self.CF_FICHIERS, "fichier"),
                         (self.CF_IMAGE, "image")):
            try:
                if self.u32.IsClipboardFormatAvailable(fmt):
                    presents.add(nom)
            except Exception:
                pass
        return presents

    def type_present(self) -> Optional[str]:
        """« texte » / « image » / « fichier », sans ouvrir le presse-papier.

        Le format le plus exploitable d'abord : c'est celui qu'on ira lire.
        """
        presents = self.types_presents()
        for nom in ("texte", "fichier", "image"):
            if nom in presents:
                return nom
        return None

    def _ouvrir(self, essais: int = 5) -> bool:
        for _ in range(essais):
            if self.u32.OpenClipboard(0):
                return True
            time.sleep(0.03)
        return False

    def lire(self) -> Optional[str]:
        """Contenu TEXTE du presse-papier, ou None."""
        if not self.u32.IsClipboardFormatAvailable(self.CF_TEXTE):
            return None
        if not self._ouvrir():
            logger.debug("presse-papier occupé par une autre application")
            return None
        try:
            h = self.u32.GetClipboardData(self.CF_TEXTE)
            if not h:
                return None
            p = self.k32.GlobalLock(ctypes.c_void_p(h))
            if not p:
                return None
            try:
                return ctypes.c_wchar_p(p).value
            finally:
                self.k32.GlobalUnlock(ctypes.c_void_p(h))
        finally:
            self.u32.CloseClipboard()

    def lire_image(self, dossier: Path) -> Optional[Path]:
        """Enregistre l'IMAGE du presse-papier en PNG et renvoie son chemin.

        L'outil de capture de Windows (Win+Maj+S) ne produit pas de fichier :
        il dépose un bitmap dans le presse-papier. C'est donc par ici que
        passent les captures, sans mécanisme parallèle.
        """
        try:
            from PIL import ImageGrab
        except ImportError:
            logger.warning("Image du presse-papier : Pillow n'est pas installé.")
            return None
        try:
            img = ImageGrab.grabclipboard()
        except Exception as e:
            logger.debug(f"image du presse-papier : {e}")
            return None
        # grabclipboard() rend aussi une LISTE de fichiers copiés dans
        # l'explorateur : ce n'est pas une image, on ne prétend pas le contraire.
        if img is None or isinstance(img, list):
            return None
        try:
            dossier.mkdir(parents=True, exist_ok=True)
            chemin = dossier / f"presse-{time.strftime('%Y%m%d-%H%M%S')}.png"
            img.convert("RGB").save(chemin)
        except (OSError, ValueError) as e:
            logger.warning(f"image du presse-papier non enregistrée : {e}")
            return None
        logger.info(f"📋 Image du presse-papier {img.width}×{img.height} "
                    f"→ {chemin.name}")
        return chemin

    def ecrire(self, texte: str) -> bool:
        """Remplace le contenu par `texte`. Renvoie False si l'accès a échoué."""
        if not self._ouvrir():
            return False
        try:
            self.u32.EmptyClipboard()
            octets = (len(texte) + 1) * ctypes.sizeof(ctypes.c_wchar)
            h = self.k32.GlobalAlloc(self.GMEM_MOVEABLE, octets)
            if not h:
                return False
            p = self.k32.GlobalLock(ctypes.c_void_p(h))
            ctypes.memmove(p, ctypes.create_unicode_buffer(texte), octets)
            self.k32.GlobalUnlock(ctypes.c_void_p(h))
            # SetClipboardData transfère la propriété du bloc : on ne le libère
            # pas nous-mêmes, ce serait un double free.
            return bool(self.u32.SetClipboardData(self.CF_TEXTE,
                                                  ctypes.c_void_p(h)))
        finally:
            self.u32.CloseClipboard()


class PresseWatcher:
    """Guette les collages — mais seulement quand quelqu'un les attend.

    Le fil ne consulte en continu que le COMPTEUR de modifications, qui ne
    divulgue rien. Le contenu n'est lu que si une règle du micro-LLM écoute
    réellement l'événement à cet instant (typiquement : elle vient d'être armée
    par un « attendre »). Un presse-papier qui ne concerne pas l'agent n'est
    donc jamais ouvert, et rien n'en sort du poste.

    Les écritures de l'agent lui-même sont ignorées : sans cela, un
    « presse_papier.ecrire » relancerait aussitôt la règle qui l'a produit.
    """

    PERIODE_S = 0.4

    def __init__(self, presse: "Presse", ecoute: Callable[[str], bool],
                 rappel: Callable[[str, str], None], dossier_images: Path = None):
        self.presse, self.ecoute, self.rappel = presse, ecoute, rappel
        self.dossier_images = Path(dossier_images or ".") / "presse"
        self._stop = threading.Event()
        self._fil: Optional[threading.Thread] = None
        self._vu = presse.numero()          # l'état au démarrage n'est pas un événement

    def ignorer_prochain(self):
        """Après une écriture de l'agent : ce changement n'est pas de l'utilisateur."""
        self._vu = self.presse.numero()

    def start(self):
        if self._fil is not None:
            return
        self._fil = threading.Thread(target=self._boucle, daemon=True,
                                     name="presse-papier")
        self._fil.start()
        logger.info("📋 Presse-papier surveillé (contenu lu seulement sur attente).")

    def stop(self):
        self._stop.set()

    def _boucle(self):
        while not self._stop.is_set():
            time.sleep(self.PERIODE_S)
            try:
                n = self.presse.numero()
                if n == self._vu:
                    continue
                self._vu = n
                # Le TYPE se lit sans ouvrir le presse-papier : on sait donc à
                # qui s'adresser avant d'avoir vu quoi que ce soit. Texte et
                # image ont leur propre événement, et leur propre autorisation
                # — une capture d'écran n'expose pas la même chose qu'un mot.
                type_ = self.presse.type_present()
                if type_ is None or not self.ecoute(type_):
                    continue
                if type_ == "texte":
                    contenu = self.presse.lire()
                elif type_ == "image":
                    chemin = self.presse.lire_image(self.dossier_images)
                    contenu = str(chemin) if chemin else None
                else:
                    continue            # fichiers copiés : pas encore traité
                if contenu:
                    self.rappel(contenu, type_)
            except Exception as e:
                logger.debug(f"surveillance presse-papier : {e}")


# ----------------------------------------------------------------------------
# Capture d'écran : ce que l'utilisateur a sous les yeux
# ----------------------------------------------------------------------------
class Ecran:
    """Capture l'écran et la prépare pour un modèle de vision.

    Deux précautions structurent cette classe :

    - **la réduction**. Un écran 4K envoyé tel quel coûte des milliers de
      jetons d'image pour rien. On borne la largeur, et on MÉMORISE le facteur
      d'échelle : sans lui, les coordonnées rendues par le grounding
      désigneraient un point de l'image réduite, pas de l'écran réel — une
      erreur silencieuse qui ferait cliquer à côté ;
    - **la trace**. Chaque capture est écrite dans le dossier de travail avec
      son horodatage. Rien n'est analysé qui ne soit relisible ensuite.
    """

    LARGEUR_MAX = 1280

    def __init__(self, dossier: str, presse: Optional["Presse"] = None):
        self.dossier = Path(dossier) / "captures"
        self.presse = presse
        self.echelle = 1.0          # taille réduite ÷ taille réelle
        self.taille_reelle = (0, 0)
        # Fournis par l'interface quand elle existe. Sans eux, les modes qui
        # demandent l'avis de l'utilisateur ne peuvent pas s'exécuter.
        self.selection_cb: Optional[Callable[[], Optional[tuple]]] = None
        self.validation_cb: Optional[Callable[[str], bool]] = None

    def disponible(self) -> bool:
        try:
            from PIL import ImageGrab            # noqa: F401
            return True
        except ImportError:
            return False

    def recadrer(self, chemin: Path, region: tuple) -> Optional[Path]:
        """Recadre une capture déjà prise sur `region` (x1,y1,x2,y2) EN PIXELS
        de l'image. Le fichier entier est remplacé par la zone retenue."""
        try:
            from PIL import Image
            with Image.open(chemin) as im:
                zone = im.crop(tuple(int(v) for v in region))
                if zone.width < 8 or zone.height < 8:
                    return None
                zone.save(chemin)
                self.taille_reelle = zone.size
        except (OSError, ValueError) as e:
            logger.warning(f"Recadrage impossible : {e}")
            return None
        logger.info(f"✂️  Zone retenue {self.taille_reelle[0]}×"
                    f"{self.taille_reelle[1]} → {chemin.name}")
        return chemin

    def capturer(self, region: Optional[tuple] = None) -> Optional[Path]:
        """Capture immédiate : tous les écrans, ou la `region` (x1,y1,x2,y2)."""
        try:
            from PIL import ImageGrab
        except ImportError:
            logger.warning("Capture d'écran : Pillow n'est pas installé.")
            return None
        try:
            img = ImageGrab.grab(all_screens=True)
        except Exception as e:
            logger.warning(f"Capture d'écran impossible : {e}")
            return None
        if region:
            try:
                img = img.crop(tuple(int(v) for v in region))
            except (ValueError, OSError) as e:
                logger.warning(f"Découpe de la région impossible : {e}")
        self.taille_reelle = img.size
        if img.width > self.LARGEUR_MAX:
            self.echelle = self.LARGEUR_MAX / img.width
            img = img.resize((self.LARGEUR_MAX,
                              max(1, round(img.height * self.echelle))))
        else:
            self.echelle = 1.0
        self.dossier.mkdir(parents=True, exist_ok=True)
        chemin = self.dossier / f"ecran-{time.strftime('%Y%m%d-%H%M%S')}.png"
        try:
            img.save(chemin)
        except OSError as e:
            logger.warning(f"Capture non enregistrée : {e}")
            return None
        logger.info(f"🖥️  Capture {self.taille_reelle[0]}×{self.taille_reelle[1]}"
                    + (f" réduite ×{self.echelle:.2f}" if self.echelle < 1 else "")
                    + f" → {chemin.name}")
        return chemin

    def vers_ecran(self, x: float, y: float) -> tuple:
        """Coordonnées de l'image analysée → coordonnées de l'écran réel."""
        if self.echelle <= 0:
            return int(x), int(y)
        return int(round(x / self.echelle)), int(round(y / self.echelle))


# ----------------------------------------------------------------------------
# Lecture audio interruptible
# ----------------------------------------------------------------------------
class Player:
    """Écrit des chunks 24 kHz sur la sortie, par petits blocs interruptibles."""

    SUBBLOCK = 1024  # ~43 ms @24k -> granularité de l'interruption

    EARCONS = {
        "send": [(660, 0.08), (990, 0.08)],   # montant  → requête envoyée
        "done": [(880, 0.08), (587, 0.11)],   # descendant → réponse terminée
    }

    def __init__(self, cfg: Config):
        import sounddevice as sd
        self.sd = sd
        self.cfg = cfg
        self.interrupt = threading.Event()
        # True uniquement quand du VRAI son sort (mis à jour par le callback de
        # play_queue). Pendant les silences (pause outils/réflexion du LLM entre
        # deux phrases, fin de lecture), la main est à l'utilisateur : le
        # monitor de barge-in s'en sert pour choisir son seuil de coupure.
        self.audible = False
        # Dernier instant où du son est SORTI : au-delà (traîne de
        # réverbération comprise), un écho n'est plus possible — inutile alors
        # de suspecter la voix de l'Assistant.
        self.last_audible = 0.0
        # Pause RÉFLEXE (réversible) : le callback sort du silence sans rien
        # perdre — la synthèse continue de remplir la file en fond.
        self.pause = threading.Event()
        self._replay_request = False   # à la reprise : rejouer la phrase en cours
        # SKIP : draine la lecture EN COURS sans la jouer (« comme si entendu »)
        # — le tour, la génération et le journal continuent normalement.
        self.skip = threading.Event()

    def pause_playback(self):
        """Suspend la lecture (silence immédiat) SANS rien perdre."""
        self.pause.set()

    def resume_playback(self, replay: bool = True):
        """Reprend la lecture. `replay=True` REJOUE la phrase en cours depuis son
        début (barge-in annulé : reprendre au milieu d'un mot serait inintelligible).
        `replay=False` reprend en place (ex. pause micro ESPACE : on ne touche
        pas à la chaîne TTS, on la laisse continuer)."""
        self._replay_request = replay
        self.pause.clear()

    def play_earcon(self, name: str):
        """Joue un petit bip de transition (ne fait rien si audio_cues=False)."""
        if not getattr(self.cfg, "audio_cues", True):
            return
        seq = self.EARCONS.get(name)
        if not seq:
            return
        sr = 24000
        fade = max(1, int(sr * 0.006))
        parts = []
        for freq, dur in seq:
            t = np.linspace(0, dur, int(sr * dur), endpoint=False)
            wave = (0.22 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
            env = np.ones_like(wave)
            env[:fade] = np.linspace(0, 1, fade)   # fondu → pas de clic
            env[-fade:] = np.linspace(1, 0, fade)
            parts.append(wave * env)
        audio = np.concatenate(parts)
        try:
            self.sd.play(np.column_stack([audio, audio]), sr, device=self.cfg.output_device)
            self.sd.wait()
        except Exception as e:
            logger.debug(f"earcon '{name}' échoué : {e}")

    def play(self, chunk_iter: Iterator[np.ndarray], sample_rate: int) -> bool:
        """
        Joue le flux au sample_rate du moteur TTS. Retourne True si terminé
        normalement, False si interrompu (self.interrupt mis par le barge-in).

        Sortie en stéréo (mono dupliqué) : beaucoup de périphériques Windows
        refusent le mono (« Invalid number of channels »).
        """
        self.interrupt.clear()
        stream = self.sd.OutputStream(
            samplerate=sample_rate, channels=2, dtype="float32",
            device=self.cfg.output_device,
        )
        stream.start()
        try:
            for chunk in chunk_iter:
                chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)
                for i in range(0, len(chunk), self.SUBBLOCK):
                    if self.interrupt.is_set():
                        logger.info("✋ Lecture interrompue (barge-in)")
                        return False
                    block = chunk[i:i + self.SUBBLOCK]
                    stream.write(np.column_stack([block, block]))  # mono -> stéréo
            return True
        finally:
            stream.stop()
            stream.close()

    def play_queue(self, audio_q, sample_rate: int) -> bool:
        """Lit en continu des chunks float32 mono d'une file (None = fin).

        Mode CALLBACK PortAudio (et non write bloquant) : l'audio est tiré par le
        thread C de PortAudio, qui LIBÈRE le GIL → le thread Python de synthèse
        tourne vraiment EN PARALLÈLE et prend de l'avance → enchaînement sans blanc.
        True si terminé, False si interrompu (barge-in).

        ⚠️ Ne remet PAS self.interrupt à zéro : c'est à l'APPELANT de faire
        interrupt.clear() AVANT de démarrer son monitor de barge-in. Sinon un
        barge-in ultra-précoce (entre le start du monitor et le début de la
        lecture) serait effacé ici et perdu, avec un monitor déjà terminé.
        """
        import time as _time
        state = {"residual": np.zeros(0, np.float32), "done": False,
                 "sent": []}   # chunks de la phrase EN COURS (pour la rejouer)
        self._replay_request = False
        self.skip.clear()      # un skip périmé ne doit pas taire la RÉPONSE suivante

        def callback(outdata, frames, time_info, status):
            if self.interrupt.is_set():
                raise self.sd.CallbackAbort()
            if self.skip.is_set():
                # SKIP : on draine la file sans jouer — la synthèse continue de
                # produire, tout est « entendu » silencieusement, le tour finit
                # normalement (sentinelle → CallbackStop).
                self.audible = False
                self.pause.clear()
                try:
                    while True:
                        c = audio_q.get_nowait()
                        if c is None:
                            state["done"] = True
                            break
                except queue.Empty:
                    pass
                state["residual"] = np.zeros(0, np.float32)
                state["sent"] = []
                outdata[:] = 0.0
                if state["done"]:
                    raise self.sd.CallbackStop()
                return
            if self.pause.is_set():
                # Pause réflexe : silence, stream vivant, file intacte.
                self.audible = False
                outdata[:] = 0.0
                return
            if self._replay_request:
                # Reprise : on rejoue la phrase en cours DEPUIS SON DÉBUT.
                self._replay_request = False
                whole = (np.concatenate(state["sent"]) if state["sent"]
                         else np.zeros(0, np.float32))
                state["sent"] = [whole] if whole.size else []
                state["residual"] = whole
            out = np.zeros(frames, dtype=np.float32)
            filled = 0
            buf = state["residual"]
            while filled < frames:
                if buf.size == 0:
                    try:
                        chunk = audio_q.get_nowait()
                    except queue.Empty:
                        break  # producteur en retard / fin → silence sur le reste
                    if chunk is None:
                        state["done"] = True
                        break
                    if isinstance(chunk, str):    # marqueur « début de phrase »
                        state["sent"] = []        # la mémoire de replay repart
                        continue
                    buf = np.asarray(chunk, dtype=np.float32).reshape(-1)
                    state["sent"].append(buf)     # mémorise pour un replay
                take = min(frames - filled, buf.size)
                out[filled:filled + take] = buf[:take]
                buf = buf[take:]
                filled += take
            state["residual"] = buf
            self.audible = filled > 0   # silence (file vide / fin) → main à l'utilisateur
            if self.audible:
                self.last_audible = _time.monotonic()
            outdata[:, 0] = out
            outdata[:, 1] = out
            if state["done"] and buf.size == 0:
                raise self.sd.CallbackStop()

        stream = self.sd.OutputStream(
            samplerate=sample_rate, channels=2, dtype="float32",
            device=self.cfg.output_device, blocksize=1024, callback=callback,
        )
        with stream:
            while stream.active and not self.interrupt.is_set():
                _time.sleep(0.03)
        self.audible = False
        self.pause.clear()
        self.skip.clear()
        self._replay_request = False
        if self.interrupt.is_set():
            logger.info("✋ Lecture interrompue (barge-in)")
            return False
        return True


# ----------------------------------------------------------------------------
# Journal de conversation (mémoire relisable par l'agent)
# ----------------------------------------------------------------------------
class ConversationLog:
    """Écrit chaque tour (utilisateur + Claude) dans un .md horodaté.

    Le dossier est sous agent_workspace/ → en mode agent, Claude peut relire ses
    échanges passés avec Read/Grep/Glob (son cwd) et donc « se souvenir » d'une
    session à l'autre. Un fichier par session, append au fil des tours.
    """

    def __init__(self, base_dir: str):
        self.dir = Path(base_dir) / "conversations"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.turns = collections.deque(maxlen=20)   # derniers tours en mémoire
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.path = self.dir / f"conv-{stamp}.md"
        if not self.path.exists():
            self.path.write_text(
                f"# Conversation du {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n",
                encoding="utf-8",
            )
        logger.info(f"📓 Journal de conversation : {self.path}")

    def add_turn(self, user: str, assistant: str):
        assistant = (assistant or "").strip()
        if not user and not assistant:
            return
        t = time.strftime("%H:%M:%S")
        # Tampon en mémoire : le micro-LLM a besoin des derniers tours pour
        # juger une demande d'autorisation, et relire le fichier à chaque fois
        # serait absurde.
        self.turns.append({"user": user, "assistant": assistant, "t": t})
        with self.path.open("a", encoding="utf-8") as f:
            f.write(f"## 👤 Utilisateur — {t}\n{user}\n\n")
            f.write(f"## 🤖 Claude\n{assistant}\n\n")


# ----------------------------------------------------------------------------
# Orchestrateur : machine à états full-duplex
# ----------------------------------------------------------------------------
class VoiceAgent:
    @staticmethod
    def apply_privacy(cfg: Config):
        """Verrouille les sorties réseau des bibliothèques de modèles.

        À appeler AVANT de charger quoi que ce soit. La télémétrie est déjà
        coupée à l'import du module ; ici on ajoute, si demandé, le mode hors
        ligne strict (aucune requête vers Hugging Face).
        """
        if cfg.offline_models:
            for var in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
                        "HF_DATASETS_OFFLINE"):
                os.environ[var] = "1"
        etat = "HORS LIGNE strict" if cfg.offline_models else "en ligne (modèles)"
        logger.info(f"🔒 Confidentialité : télémétrie coupée, modèles {etat}.")
        if cfg.llm_backend == "claude":
            logger.info("ℹ️  Rappel : le contenu des échanges est envoyé à "
                        "Anthropic (c'est le cerveau de l'agent). Seuls le micro, "
                        "la transcription et la synthèse restent sur ce poste.")

    def __init__(self, cfg: Config, permission_cb: Callable[[str, str], bool] = None,
                 voicebook_cb: Callable[[str, List[str]], Optional[str]] = None):
        import torch
        self.apply_privacy(cfg)
        self.cfg = cfg
        # GUI : confirmation humaine des actions (None en CLI → bypass).
        self._permission_cb = permission_cb if cfg.confirm_actions else None
        # GUI : quel carnet reprendre quand ce micro n'en a pas encore.
        self._voicebook_cb = voicebook_cb
        self.device = cfg.device or ("cuda" if torch.cuda.is_available() else "cpu")
        logger.info(f"Device : {self.device}")
        # Répartit GPU/RAM selon la VRAM réellement libre (machine inconnue).
        self.planner = DevicePlanner(cfg)

        # Entrée micro + STT + barge-in : inutiles en mode clavier (--keyboard).
        if cfg.text_input:
            logger.info("⌨️  Mode clavier : requête tapée au terminal (micro/STT désactivés).")
            self.mic = self.vad = self.gate = self.stt = None
        else:
            self.mic = MicStream(cfg)
            self.vad = SileroVAD(cfg.mic_gate_db)
            if cfg.use_speaker_gate:
                self.gate, _d = self.planner.load(
                    "diar", lambda dev: SpeakerGate(cfg, dev))
            else:
                logger.info("SpeakerGate désactivé (barge-in piloté par la VAD seule)")
                self.gate = NullSpeakerGate()
            self.stt, _d = self.planner.load(
                "stt", lambda dev: WhisperSTT(cfg, dev))

        # Fin de tour sémantique (optionnelle) : prolonge l'attente quand la
        # phrase transcrite semble incomplète. Fallback silencieux si absent.
        self.eou = None
        if cfg.use_turn_detector and not cfg.text_input:
            try:
                self.eou = TurnDetector(cfg)
            except Exception as e:
                logger.warning(f"Turn-detector indisponible ({e}) → fin de tour par silence seul.")
        # Dernier tour assistant (contexte du turn-detector — crucial pour sa
        # précision). Amorce générique pour le tout premier tour.
        self._last_assistant = "bonjour, comment puis-je t'aider"
        self._prefetched_text: Optional[str] = None  # transcription déjà faite par l'EOU

        # Journal (avant le LLM : l'agent doit connaître le dossier à relire).
        self.conv_log = ConversationLog(cfg.agent_workdir) if cfg.log_conversations else None
        recall_dir = str(self.conv_log.dir) if self.conv_log else None

        # --resume : la dernière conversation journalisée repart dans le contexte.
        resume_text = self._load_last_conversation() if cfg.resume else None

        # Transcription seule : rien ne sera prononcé → pas de TTS à charger
        # (et donc rien à filtrer côté écho).
        if cfg.llm_backend == "none":
            self.tts = None
        else:
            self.tts, _d = self.planner.load(
                "tts", lambda dev: build_tts(cfg, dev))
        self.player = Player(cfg)

        # Voix de référence — TOUT vient du répertoire voices_dir :
        #   Assistant.wav = voix de synthèse (filtrage écho, auto-générée)
        #   <Prénom>.wav  = un interlocuteur (mode DUEL, identité transmise à
        #                   Claude quand il y a plusieurs interlocuteurs).
        # 1er lancement (dossier absent/vide) : enregistrement guidé au micro.
        self._last_speaker: Optional[str] = None
        self._text_has_speakers = False   # le texte porte déjà ses [Locuteur : …]
        self.segmenter = None             # segmentation fine (chargée au besoin)
        self.voicebook: Optional[VoiceBook] = None   # carnet des signatures
        self.speaker_names: List[str] = []
        # Locuteurs à IGNORER (mute) : détectés mais ni transmis ni autorisés à
        # interrompre. Modifiable à chaud (GUI).
        # Droit de parole par voix : active / partielle / ignorée (cf. role_of).
        self.voice_roles: dict = {}
        # Voix hors carnet : suivies, affinées, proposables, puis oubliées.
        self.voices = VoiceRegistry(cfg)
        self._pending_voice_name: Optional[str] = None
        self._enroll_next: Optional[str] = None   # capture d'empreinte à la volée
        self._stop = threading.Event()            # arrêt propre de la session
        self.last_heard: dict = {}        # nom du carnet -> dernière écoute
        # Mode manuel : audio d'une voix stable (≥ stage_s) en attente de
        # confirmation (la GUI propose un prénom via confirm_new_voice()).
        self.pending_new_voice: Optional[np.ndarray] = None
        # Messages TEXTE injectés (ligne de prompt de la GUI) : consommés par
        # _listen_utterance entre deux prises de parole.
        self._injected: "queue.Queue[str]" = queue.Queue()
        if cfg.use_speaker_gate and not cfg.text_input:
            self._setup_voices_dir()

        # --- Cerveau 1/2 : le VOCAL, celui qui répond à l'interlocuteur ---
        if cfg.llm_backend == "claude":
            self.llm = ClaudeLLM(agent_mode=cfg.agent_mode, workdir=cfg.agent_workdir,
                                 api_key=cfg.api_key, recall_dir=recall_dir,
                                 model=cfg.claude_model, resume_text=resume_text,
                                 playwright=cfg.mcp_playwright,
                                 speakers=self.speaker_names,
                                 permission_cb=self._filtre_permission)
        elif cfg.llm_backend == "none":
            self.llm = None            # transcription seule : personne à qui parler
            logger.info("📝 Mode TRANSCRIPTION : aucun cerveau — on écoute, on "
                        "identifie et on journalise, rien ne sort du poste.")
        elif cfg.llm_backend in ("llamacpp", "openai"):
            self.llm = LocalChatLLM(cfg, planner=self.planner,
                                    resume_text=resume_text)
        elif cfg.llm_backend == "copilot":
            # Import paresseux : Playwright n'est requis que pour ce backend.
            from copilot_playwright import CopilotEdgeLLM
            self.llm = CopilotEdgeLLM(
                url=cfg.copilot_url, profile_dir=cfg.copilot_profile,
                headless=not cfg.copilot_headed, account=cfg.copilot_account,
                response_selector=cfg.copilot_response_selector,
                resume_text=resume_text)
        else:
            self.llm = FakeLLM()

        # --- Cerveau 2/2 : le SPÉCIALISÉ, qui ne parle jamais ---
        self.presse = Presse()
        self.presse_watcher: Optional[PresseWatcher] = None
        # Deux interrupteurs SÉPARÉS (boutons GUI) : voir ce qui est copié, et
        # écrire dedans. Ce ne sont pas les mêmes risques — le premier expose
        # ce que fait l'utilisateur, le second écrase ce qu'il gardait.
        self.presse_active = True         # lecture des TEXTES copiés
        self.presse_image = True          # lecture des IMAGES copiées
        self.presse_ecriture = True       # autorisation d'écrire
        # L'autorisation de capturer EST le mode : « off » vaut désactivé, il
        # n'y a donc pas de second interrupteur qui pourrait le contredire.
        self.ecran = Ecran(cfg.agent_workdir, self.presse)
        # Matière mise de côté qui rejoindra la PROCHAINE demande. Deux files,
        # parce que les deux voyagent différemment : le TEXTE s'ajoute au
        # prompt, les FICHIERS empruntent le canal de pièces jointes du cerveau
        # (Copilot sait téléverser ; Claude agentique lit un chemin).
        self._enrichissements: List[str] = []
        self._pieces_jointes: List[str] = []
        # Ces files sont remplies depuis PLUSIEURS fils : la boucle vocale, le
        # surveillant du presse-papier, les boutons de l'interface. Sans
        # verrou, un collage arrivant pile pendant qu'on vide les files serait
        # perdu — et l'utilisateur ne saurait jamais que son contenu n'est pas
        # parti.
        self._jonctions_lock = threading.Lock()
        self.biblio = self._build_biblio()
        # `helper` reste le micro-LLM de service par défaut (tâche « reactif ») :
        # c'est lui que voit tout le code qui n'a pas besoin de choisir.
        self.helper = self.biblio.pour("reactif") if self.biblio else None
        self.micro = self._build_micro()
        self._demarrer_presse()

    def _build_biblio(self):
        """La bibliothèque de micro-LLM : la liste, et qui fait quoi.

        Si aucune liste n'est déclarée, on en fabrique une à partir des
        anciens réglages (`local_llm_mode`, `local_model`, `local_mmproj`…) :
        une configuration existante continue donc de fonctionner sans que
        l'utilisateur ait à la ressaisir.
        """
        try:
            import local_llm
        except ImportError as e:
            logger.warning(f"Micro-LLM indisponible ({e}).")
            return None
        cfg = self.cfg
        modeles = dict(cfg.micro_modeles or {})
        affectations = dict(cfg.micro_affectations or {})
        if not modeles and cfg.local_llm_mode in ("python", "api"):
            modeles["principal"] = {
                "transport": cfg.local_llm_mode,
                "model": cfg.local_model, "mmproj": cfg.local_mmproj,
                "n_ctx": cfg.local_n_ctx, "api_base": cfg.local_api_base,
                "api_model": cfg.local_api_model, "api_key": cfg.local_api_key,
                "multimodal": cfg.local_api_multimodal,
            }
            # L'ancien réglage n'avait qu'un modèle pour tout : on le laisse
            # couvrir la vision UNIQUEMENT s'il en est capable.
            affectations.setdefault("reactif", "principal")
            if cfg.local_mmproj or cfg.local_api_multimodal:
                affectations.setdefault("vision", "principal")
            logger.info("🔧 Ancienne configuration reprise sous l'identifiant "
                        "« principal ».")
        if not modeles:
            return None

        def couches(chemin):
            taille = Path(chemin).stat().st_size / 2**20
            self.planner.choose("helper")
            return self.planner.gpu_layers_for_llm(
                taille * 1.2, LocalChatLLM._gguf_block_count(Path(chemin)),
                role="helper")

        biblio = local_llm.Bibliotheque(modeles, affectations,
                                        planner=self.planner,
                                        couches_gpu=couches)
        for pb in biblio.anomalies():
            logger.warning(f"🔧 Configuration des micro-LLM : {pb}")
        return biblio

    def _micro(self, tache: str):
        """Le micro-LLM affecté à cette tâche (None s'il n'y en a pas)."""
        return self.biblio.pour(tache) if self.biblio else None

    def _voyant(self):
        """Le modèle de VISION, ou None s'il n'en existe pas qui voie vraiment.

        On vérifie `vision`, pas seulement la présence d'un modèle : un modèle
        texte affecté par erreur à la vision doit être refusé ici, sans quoi il
        décrirait une image qu'il n'a jamais vue.
        """
        m = self._micro("vision")
        return m if m is not None and getattr(m, "vision", False) else None

    def _build_helper(self):
        """Le LLM spécialisé — petit modèle de service, toujours local.

        Configuré indépendamment du cerveau vocal, mais quand les deux
        désignent le MÊME fichier GGUF, il n'y a aucune raison de payer deux
        fois les poids : on demande alors au pool la place déjà occupée
        (`LlamaPool` reconnaît le fichier et prête son instance). Le budget
        VRAM n'est sollicité que dans le cas contraire.

        Renvoie None si le LLM spécialisé est désactivé ou indisponible :
        l'appelant doit toujours vérifier avant de s'en servir.
        """
        cfg = self.cfg
        if cfg.local_llm_mode not in ("python", "api"):
            return None
        try:
            import local_llm
        except ImportError as e:
            logger.warning(f"LLM spécialisé indisponible ({e}).")
            return None

        couches = 0
        if cfg.local_llm_mode == "python":
            # Même fichier que le cerveau vocal ? Alors rien de neuf à placer.
            mutualise = False
            vocal = getattr(self.llm, "_pret", None)
            vise = local_llm.resolve_local_model(cfg.local_model)
            if vocal is not None and vise:
                mutualise = (Path(vocal.chemin).resolve()
                             == Path(vise).resolve())
            if not mutualise and vise:
                taille = Path(vise).stat().st_size / 2**20
                self.planner.choose("helper")
                couches = self.planner.gpu_layers_for_llm(
                    taille * 1.2, LocalChatLLM._gguf_block_count(Path(vise)),
                    role="helper")

        aide = local_llm.LocalLLM.from_config(cfg, n_gpu_layers=couches)
        if not aide.available:
            logger.warning("LLM spécialisé : configuré mais indisponible "
                           "→ le cerveau vocal travaillera seul.")
            return None
        logger.info(f"🔧 LLM spécialisé prêt (mode {cfg.local_llm_mode}).")
        return aide

    def _build_micro(self):
        """Moteur de règles du micro-LLM, s'il y a un modèle pour les tenir."""
        if self.biblio is None or self.helper is None:
            return None
        try:
            import micro_llm
        except ImportError as e:
            logger.warning(f"Descripteur du micro-LLM indisponible ({e}).")
            return None
        desc = micro_llm.charger(self.cfg.micro_llm_path)
        # On confie la BIBLIOTHÈQUE, pas un modèle : chaque règle choisit sa
        # tâche, et c'est la configuration qui dit lequel s'en charge.
        rt = micro_llm.Runtime(desc, self.biblio, executeur=self._outils_micro())
        actives = len(micro_llm.regles_valides(desc))
        logger.info(f"🔧 Micro-LLM : {actives} règle(s) active(s) "
                    f"({Path(self.cfg.micro_llm_path).name}).")
        return rt

    def _demarrer_presse(self):
        """Surveille le presse-papier — seulement si une règle s'en sert.

        Aucune règle branchée dessus = aucun fil lancé. Et même lancé, le fil
        ne lit le contenu que lorsqu'une règle l'attend (cf. PresseWatcher).
        """
        if self.micro is None:
            return
        import micro_llm
        ecoutes = {r["declencheur"]["evenement"]
                   for r in micro_llm.regles_valides(self.micro.desc)}
        if not ecoutes & {"presse_papier_change", "presse_papier_image"}:
            return
        self.presse_watcher = PresseWatcher(
            self.presse, ecoute=self._presse_ecoute, rappel=self._sur_collage,
            dossier_images=Path(self.cfg.agent_workdir))
        self.presse_watcher.start()

    PRESSE_EVENEMENTS = {"texte": "presse_papier_change",
                         "image": "presse_papier_image"}

    def _presse_ecoute(self, type_: str) -> bool:
        """Faut-il ouvrir le presse-papier pour ce type de contenu ?

        Deux conditions cumulées : l'utilisateur l'a autorisé (bouton), ET une
        règle attend réellement cet événement. Le type est connu sans ouvrir le
        presse-papier, donc un contenu non concerné n'est jamais lu.
        """
        autorise = self.presse_active if type_ == "texte" else self.presse_image
        evenement = self.PRESSE_EVENEMENTS.get(type_)
        return bool(autorise and evenement and self.micro.ecoute(evenement))

    def set_presse_image(self, actif: bool):
        """Interrupteur des IMAGES copiées (bouton GUI), distinct du texte."""
        self.presse_image = bool(actif)
        logger.info("🖼️  Images copiées : " +
                    ("lues" if self.presse_image else "IGNORÉES"))
        return self.presse_image

    def set_presse_active(self, actif: bool):
        """Interrupteur du presse-papier (bouton GUI), comme le mute du micro.

        Coupé, plus rien n'est lu : le fil ne consulte que le compteur de
        modifications, qui ne divulgue aucun contenu. C'est l'équivalent d'un
        micro muet — l'utilisateur voit d'un coup d'œil si l'agent peut ou non
        voir ce qu'il copie.
        """
        self.presse_active = bool(actif)
        logger.info("📋 Presse-papier : " +
                    ("écouté" if self.presse_active else "IGNORÉ (coupé)"))
        return self.presse_active

    def set_presse_ecriture(self, actif: bool):
        """Interrupteur d'ÉCRITURE dans le presse-papier (bouton GUI).

        Distinct de la lecture : on peut vouloir que l'agent voie ce qu'on
        copie sans qu'il ait le droit d'écraser le presse-papier, ou l'inverse.
        """
        self.presse_ecriture = bool(actif)
        logger.info("📋 Écriture dans le presse-papier : " +
                    ("autorisée" if self.presse_ecriture else "REFUSÉE"))
        return self.presse_ecriture

    def presse_disponible(self) -> bool:
        """Y a-t-il une règle presse-papier à piloter dans cette session ?"""
        return self.presse_watcher is not None

    def _outils_micro(self) -> dict:
        """Ce que le micro-LLM peut réellement faire dans CETTE session.

        Un outil déclaré au descripteur mais absent d'ici est simplement
        inopérant : le moteur le journalise et s'arrête là, plutôt que de
        laisser croire à une action qui n'a pas eu lieu. Les rappels
        « __confirmer__ » et « __dire__ » portent la validation et l'annonce.
        """
        outils = {
            "voix.dire": lambda a: self.say(str(a.get("texte", ""))),
            "presse_papier.lire": lambda a: self.presse.lire() or "(vide)",
            "presse_papier.ecrire": self._outil_presse_ecrire,
            "presse_papier.joindre": self._outil_presse_joindre,
            "presse_papier.joindre_image": self._outil_presse_joindre_image,
            "presse_papier.copier_bloc": self._outil_copier_bloc,
            "ecran.capturer": self._outil_ecran_capturer,
            "ecran.localiser": self._outil_ecran_localiser,
            "fichiers.joindre": self._outil_fichier_joindre,
            "attendre": self._outil_attendre,
            "gros_llm.demander": self._outil_demander,
            "fichiers.lire": self._outil_fichier_lire,
            "fichiers.lister": self._outil_fichier_lister,
            "__dire__": self.say,
        }
        if self._permission_cb is not None:
            outils["__confirmer__"] = (
                lambda nom, args, mode: self._permission_cb(
                    nom, json.dumps(args, ensure_ascii=False)[:300]))
        return outils

    def _outil_presse_ecrire(self, args: dict) -> str:
        # Écrire ÉCRASE ce que l'utilisateur gardait : l'interrupteur dédié
        # doit être franchi, indépendamment de celui de la lecture.
        if not self.presse_ecriture:
            return "écriture dans le presse-papier coupée par l'utilisateur"
        texte = str(args.get("texte", ""))
        ok = self.presse.ecrire(texte)
        # Sans cela, notre propre écriture relancerait la règle qui l'a produite.
        if self.presse_watcher is not None:
            self.presse_watcher.ignorer_prochain()
        return (f"{len(texte)} caractères placés dans le presse-papier" if ok
                else "presse-papier inaccessible")

    # --- Presse-papier : les deux sens ---
    BLOC_CODE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

    def _outil_presse_joindre(self, args: dict) -> str:
        """MONTÉE : le presse-papier rejoint la demande envoyée au grand modèle.

        Le contenu est attaché par l'application. Le micro-LLM décide seulement
        s'il FAUT le joindre — décision courte et fiable — au lieu de recopier
        des centaines de jetons à travers un sampler contraint.
        """
        contenu = (self.presse.lire() or "").strip()
        if not contenu:
            # L'application connaît le TYPE du presse-papier : le taire et
            # répondre « vide » enverrait le modèle dans le mur alors qu'il
            # lui suffit d'appeler l'autre outil.
            if self.presse.type_present() == "image":
                return ("le presse-papier contient une IMAGE, pas du texte — "
                        "utilise « presse_papier.joindre_image »")
            return "presse-papier vide, rien à joindre"
        # IDEMPOTENT : un modèle qui boucle rappellerait cet outil à chaque
        # tour, et le grand modèle recevrait le même contenu en double ou en
        # triple. C'est arrivé en test — la garde est ici, pas dans le prompt.
        extrait = contenu[:4000]
        with self._jonctions_lock:
            deja_la = any(extrait in deja for deja in self._enrichissements)
        if deja_la:
            return "ce contenu est déjà joint à la demande en cours"
        motif = str(args.get("pourquoi_joindre", "")).strip()
        entete = "Presse-papier de l'utilisateur" + (f" — {motif}" if motif else "")
        self._mettre_en_file(f"{entete} :\n{extrait}")
        return f"{len(contenu)} caractères joints à la demande"

    def _outil_copier_bloc(self, args: dict) -> str:
        """DESCENTE : un bloc de code de la réponse part dans le presse-papier.

        Prélevé tel quel dans la réponse : ce que l'utilisateur collera est
        exactement ce que le grand modèle a écrit, sans réécriture possible.
        """
        reponse = str(getattr(self.micro, "contexte", {}).get("reponse_llm", ""))
        blocs = self.BLOC_CODE.findall(reponse)
        if not blocs:
            return "aucun bloc de code dans la réponse"
        try:
            i = max(1, int(float(args.get("index") or 1)))
        except (TypeError, ValueError):
            i = 1
        if i > len(blocs):
            return f"la réponse n'a que {len(blocs)} bloc(s)"
        return self._outil_presse_ecrire({"texte": blocs[i - 1].strip()})

    # --- Écran ---
    CAPTURE_MODES = ("off", "plein", "plein_valide", "partiel")
    CAPTURE_LIBELLES = {
        "off": "désactivée",
        "plein": "plein écran, automatique",
        "plein_valide": "plein écran, avec validation",
        "partiel": "sélection (outil Windows, Échap pour annuler)",
    }

    def _prendre_capture(self) -> tuple:
        """(chemin, motif_de_refus) — un seul des deux est renseigné.

        C'est ici que les quatre modes divergent ; tout le reste de la chaîne
        (confidentialité, jonction à la demande) leur est commun.
        """
        mode = self.cfg.capture_mode
        if mode == "off":
            return None, "capture d'écran désactivée"

        # On capture TOUJOURS d'abord, puis on demande. L'utilisateur choisit
        # donc sa zone sur une image FIGÉE : la fenêtre de sélection ne peut
        # pas se photographier elle-même, et rien ne bouge entre-temps.
        chemin = self.ecran.capturer()
        if chemin is None:
            return None, "capture impossible sur ce poste"

        if mode == "partiel":
            choisir = self.ecran.selection_cb
            if choisir is None:
                return None, ("mode « sélection » sans interface pour "
                              "sélectionner : rien n'est transmis")
            region = choisir(str(chemin))
            if region is None:
                return None, "sélection annulée"
            if self.ecran.recadrer(chemin, region) is None:
                return None, "zone trop petite, rien n'est transmis"
            return chemin, ""

        if mode == "plein_valide":
            valider = self.ecran.validation_cb
            if valider is None:
                # Refuser, pas envoyer : le mode DIT qu'on demande l'accord.
                return None, ("mode « avec validation » sans interface pour "
                              "valider : rien n'est transmis")
            if not valider(str(chemin)):
                return None, "capture refusée par l'utilisateur"
        return chemin, ""

    def _outil_ecran_capturer(self, args: dict) -> str:
        """Capture l'écran, la fait passer par la confidentialité, puis la joint.

        La capture ne « part » pas toute seule : elle rejoint la demande vocale
        en cours (comme le presse-papier), de sorte que le grand modèle reçoive
        d'un bloc ce que l'utilisateur a dit ET ce qu'il a sous les yeux.

        Trois régimes, selon `local_image_privacy` :
          - « describe » : le modèle LOCAL décrit l'image ; seul le texte monte,
            aucun pixel ne quitte le poste ;
          - « redact »   : les zones sensibles sont noircies localement, et
            c'est l'image caviardée qui est référencée ;
          - « off »      : l'image est référencée telle quelle.
        En « off » et « redact », c'est un CHEMIN de fichier qui est transmis :
        seul un cerveau en mode agentique saura le lire. On le dit plutôt que
        de laisser croire que l'image est partie.
        """
        chemin, refus = self._prendre_capture()
        if chemin is None:
            return refus
        return self._joindre_image(chemin, "écran")

    def _joindre_image(self, chemin: Path, origine: str) -> str:
        """Fait passer une image par la confidentialité, puis la joint.

        Commun à la capture d'écran et à l'image du presse-papier : la source
        change, le devoir de discrétion non.
        """
        regime = self.cfg.local_image_privacy
        voyant = self._voyant()

        if regime == "describe":
            if voyant is None:
                return ("confidentialité « décrire » demandée, mais aucun "
                        "modèle de VISION n'est affecté : rien n'est transmis")
            try:
                texte = voyant.describe(str(chemin))
            except Exception as e:
                logger.error(f"description de l'image : {e}")
                return "description impossible, rien n'est transmis"
            self._mettre_en_file(
                f"Description de l'image ({origine}) — l'image elle-même reste "
                f"sur le poste :\n{texte}")
            return f"{origine} décrit localement ({len(texte)} car.) et joint"

        if regime == "redact":
            if voyant is None:
                return ("caviardage demandé mais aucun modèle de VISION "
                        "n'est affecté : rien n'est transmis")
            try:
                chemin = Path(voyant.redact(str(chemin)))
            except Exception as e:
                logger.error(f"caviardage de l'image : {e}")
                return "caviardage impossible, rien n'est transmis"

        # L'image part comme PIÈCE JOINTE, pas comme chemin en clair : le canal
        # dépend du cerveau, et c'est _avant_prompt qui tranche au moment de
        # l'envoi. Le texte se contente de l'annoncer.
        etat = "caviardée" if regime == "redact" else "brute"
        self._mettre_en_file(
            f"Image jointe par l'utilisateur ({origine}, {etat}) : {chemin.name}",
            str(chemin))
        return f"image {etat} jointe à la demande : {chemin.name}"

    def _outil_presse_joindre_image(self, args: dict) -> str:
        """MONTÉE de l'IMAGE du presse-papier — « regarde ma capture ».

        Distinct de la version texte : c'est l'utilisateur qui dit lequel des
        deux il vise, et le micro-LLM le déduit de ses mots.
        """
        if not self.presse_image:
            return "lecture des images copiées coupée par l'utilisateur"
        chemin = self.presse.lire_image(Path(self.cfg.agent_workdir) / "presse")
        if chemin is None:
            if self.presse.type_present() == "texte":
                # L'intention est claire — joindre le presse-papier — et
                # l'application SAIT ce qu'il contient. Renvoyer le modèle vers
                # l'autre outil le fait tourner en rond sur une formulation
                # ambiguë (« ce que je viens de copier ») : on sert le bon
                # contenu et on le lui dit.
                logger.info("📋 Image demandée mais le presse-papier tient du "
                            "texte → c'est le texte qui est joint.")
                return ("le presse-papier contenait du TEXTE : c'est lui qui a "
                        "été joint. " + self._outil_presse_joindre({}))
            return "aucune image dans le presse-papier"
        return self._joindre_image(chemin, "copiée dans le presse-papier")

    def _outil_ecran_localiser(self, args: dict) -> str:
        """Grounding : où se trouve tel élément à l'écran (coordonnées RÉELLES)."""
        voyant = self._voyant()
        if voyant is None:
            return "aucun modèle de VISION affecté (il faut un VLM)"
        chemin, refus = self._prendre_capture()
        if chemin is None:
            return refus
        try:
            p = voyant.locate(str(chemin), str(args.get("cible", "")))
        except Exception as e:
            return f"localisation impossible : {e}"
        if not p.get("found"):
            return "élément introuvable à l'écran"
        # Les coordonnées viennent de l'image RÉDUITE : sans cette conversion,
        # elles désigneraient un point décalé sur un écran haute résolution.
        x, y = self.ecran.vers_ecran(p.get("x", 0), p.get("y", 0))
        return f"trouvé à x={x}, y={y} (écran réel)"

    def _outil_attendre(self, args: dict) -> str:
        """Arme une règle dormante — et le dit à l'utilisateur, sinon il attend
        un geste dont il ignore qu'on l'attend."""
        if self.micro is None:
            return "impossible"
        evenement = str(args.get("evenement") or "presse_papier_change")
        quoi = str(args.get("quoi", ""))
        try:
            delai = float(args.get("delai_s") or 120.0)
        except (TypeError, ValueError):
            delai = 120.0
        self.micro.armer(evenement, quoi, delai)
        return f"en attente de « {quoi} » pendant {delai:.0f}s"

    # Ce qu'on joint automatiquement au relais, selon l'événement d'origine.
    MATIERE_CONTEXTE = (("presse_papier", "Contenu collé par l'utilisateur"),
                        ("fichier_texte", "Contenu du document déposé"))

    def _outil_demander(self, args: dict) -> str:
        """Passe la main au cerveau vocal : il répondra À VOIX HAUTE.

        La question rejoint la file des tours plutôt que d'appeler le modèle
        ici : le tour normal apporte déjà la synthèse, le barge-in, le journal
        et la file d'attente. Le micro-LLM ne récupère donc PAS la réponse —
        il passe le relais, il ne dialogue pas.

        La MATIÈRE (texte collé, document) est jointe par l'application, pas
        recopiée par le modèle. Demander à un petit LLM de restituer fidèlement
        des centaines de jetons à travers un sampler contraint, c'est cher et
        c'est fragile : en pratique il résume, tronque, ou n'y met rien — et le
        grand modèle reçoit une question sans substance.
        """
        question = str(args.get("question", "")).strip()
        if not question:
            return "question vide"
        if self.llm is None:
            return "aucun cerveau vocal configuré"
        contexte = getattr(self.micro, "contexte", {}) or {}
        morceaux = [question]
        for cle, libelle in self.MATIERE_CONTEXTE:
            matiere = str(contexte.get(cle) or "").strip()
            if matiere:
                morceaux.append(f"\n\n{libelle} :\n{matiere[:4000]}")
        self.inject_text("".join(morceaux))
        joint = len(morceaux) - 1
        return ("question transmise au cerveau vocal"
                + (f", avec l'élément fourni ({joint})" if joint else "")
                + " — il répondra à voix haute")

    def _racine_fichiers(self) -> Path:
        return Path(self.cfg.agent_workdir).resolve()

    def _sous_racine(self, chemin: str) -> Optional[Path]:
        """Chemin résolu SOUS la racine autorisée, None s'il en sort.

        Le contrôle est fait ici, pas dans le prompt : un modèle contraint
        reste un modèle, et « ../.. » est vite écrit.
        """
        racine = self._racine_fichiers()
        try:
            p = (racine / str(chemin or "")).resolve()
        except (OSError, ValueError):
            return None
        return p if p == racine or racine in p.parents else None

    def _outil_fichier_lire(self, args: dict) -> str:
        p = self._sous_racine(args.get("chemin", ""))
        if p is None:
            return "chemin hors du dossier de travail — refusé"
        if not p.is_file():
            return "fichier introuvable"
        try:
            return p.read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError as e:
            return f"illisible : {e}"

    def _outil_fichier_lister(self, args: dict) -> str:
        p = self._sous_racine(args.get("dossier", ""))
        if p is None or not p.is_dir():
            return "dossier hors du dossier de travail, ou inexistant"
        noms = sorted(f.name + ("/" if f.is_dir() else "")
                      for f in p.iterdir())[:80]
        return ", ".join(noms) if noms else "(vide)"

    def _variables_communes(self) -> dict:
        return {
            "conversation": self._resume_conversation(),
            "locuteur": self._last_speaker or "Inconnu",
            "horodatage": time.strftime("%H:%M:%S"),
            "workspace": self.cfg.agent_workdir,
            "config": f"mode agentique={self.cfg.agent_mode}",
        }

    def _avant_prompt(self, texte: str) -> Optional[str]:
        """Pré-traitement. Renvoie la demande à envoyer, ou None si c'est réglé.

        Trois issues : le micro-LLM enrichit (le presse-papier rejoint la
        demande), il réécrit, ou il répond seul — et le grand modèle n'est
        alors pas sollicité du tout.

        Point de rendez-vous UNIQUE des deux voies d'injection, et c'est ce qui
        les rend équivalentes :
          - le micro-LLM déclenche ici même, sur cette phrase : ce qu'il joint
            part donc avec ELLE, dans le tour en cours ;
          - un geste manuel (bouton, glisser-déposer) a rempli les files plus
            tôt : son contenu attendait, et part avec cette phrase-ci.
        Dans les deux cas, la remise au cerveau se fait au même endroit, avec
        les mêmes filtres. Il n'y a pas deux chemins à maintenir d'accord.
        """
        if self.micro is not None:
            appel = self.micro.declencher(
                "prompt_utilisateur",
                {"user_prompt": texte, **self._variables_communes()})
            if appel:
                nom, args = appel["outil"], appel.get("arguments", {}) or {}
                if nom == "flux.repondre":
                    reponse = str(args.get("texte", "")).strip()
                    logger.info(f"🔧 Réponse locale (sans le grand modèle) : "
                                f"{reponse[:80]}")
                    self.say(reponse)
                    if self.conv_log:
                        self.conv_log.add_turn(texte, reponse)
                    return None
                if nom == "flux.enrichir":
                    ajout = str(args.get("ajout", "")).strip()
                    if ajout:
                        self._mettre_en_file(ajout)
                elif nom == "flux.transmettre":
                    reecrit = str(args.get("texte") or "").strip()
                    if reecrit:
                        texte = reecrit
        # Ce qui a été mis de côté (collages, documents) rejoint la demande.
        # Prélèvement ATOMIQUE : entre le moment où l'on lit et celui où l'on
        # vide, un autre fil pourrait glisser un élément qui serait alors
        # effacé sans être jamais parti.
        with self._jonctions_lock:
            enrichissements, self._enrichissements = self._enrichissements, []
            fichiers, self._pieces_jointes = self._pieces_jointes, []
        if enrichissements:
            texte += "\n\n" + self.PREAMBULE_JOINT + "\n\n".join(enrichissements)
            logger.info(f"🔧 {len(enrichissements)} élément(s) joint(s) "
                        f"à la demande.")
        texte += self._remettre_pieces_jointes(fichiers)
        return texte

    # Deux agents en série, c'est deux fois le risque de faire la même chose.
    # Ce préambule est la frontière : il dit au grand modèle ce qui A DÉJÀ été
    # fait localement, pour qu'il ne rouvre pas le fichier qu'on vient de lui
    # donner, ne recherche pas ce qu'on vient de coller, et ne redemande pas
    # une capture qu'il a sous les yeux. Sans lui, en mode agentique, Claude
    # refait le travail du micro-LLM — plus lent, plus cher, et parfois
    # contradictoire quand les deux lectures divergent.
    PREAMBULE_JOINT = (
        "--- Éléments déjà récupérés sur le poste de l'utilisateur ---\n"
        "Ils ont été collectés et filtrés localement AVANT cet envoi. "
        "Utilise-les tels quels : n'ouvre pas les fichiers correspondants, ne "
        "relance pas de recherche pour les retrouver, ne redemande pas leur "
        "contenu.\n\n")

    def _mettre_en_file(self, annonce: str, fichier: Optional[str] = None):
        """SEUL point d'entrée pour ce qui partira avec la demande.

        Un point unique, et donc un seul verrou à tenir : sans cela, chaque
        nouvel outil qui joint quelque chose serait une occasion d'oublier la
        protection, sur des files remplies depuis trois fils différents.
        """
        with self._jonctions_lock:
            if annonce:
                self._enrichissements.append(annonce)
            if fichier:
                self._pieces_jointes.append(fichier)

    def _remettre_pieces_jointes(self, fichiers: List[str]) -> str:
        """Confie les fichiers au cerveau, par SON canal.

        Trois cas, et il faut les distinguer pour ne pas promettre une pièce
        jointe qui n'arrivera jamais :
          - Copilot sait téléverser (`queue_files`) : le fichier part vraiment ;
          - Claude en mode agentique lit le disque : un chemin suffit ;
          - Claude sans mode agentique ne peut rien ouvrir. On le dit, et on
            oriente vers le régime « décrire », qui transmet du texte.
        """
        if not fichiers:
            return ""
        noms = ", ".join(Path(f).name for f in fichiers)
        if hasattr(self.llm, "queue_files"):
            self.llm.queue_files(fichiers)
            logger.info(f"📎 {len(fichiers)} pièce(s) jointe(s) téléversée(s) : {noms}")
            return ""
        if self.cfg.agent_mode:
            logger.info(f"📎 {len(fichiers)} fichier(s) signalé(s) par leur "
                        f"chemin : {noms}")
            return ("\n\nFichiers joints, à ouvrir avec l'outil de lecture :\n"
                    + "\n".join(f"- {f}" for f in fichiers))
        logger.warning(f"📎 {noms} : le cerveau ne peut pas ouvrir de fichier "
                       f"(mode agentique désactivé). Active-le, ou choisis le "
                       f"régime « décrire » pour transmettre du texte.")
        return (f"\n\n[{len(fichiers)} fichier(s) n'ont pas pu être transmis : "
                f"{noms}]")

    def _apres_reponse(self, demande: str, reponse: str):
        """Post-traitement : redescendre une valeur, annoter, ne rien faire.

        On travaille sur la réponse BRUTE quand le backend l'a conservée : ce
        qui a été vocalisé est passé par _clean_for_speech, qui retire
        justement les backticks et les URL — soit exactement ce qu'il y a à
        récupérer. Sans cela, « copier_bloc » ne trouverait jamais rien.
        """
        if self.micro is None:
            return
        reponse = (getattr(self.llm, "last_raw", "") or reponse or "")
        if not reponse.strip():
            return
        appel = self.micro.declencher(
            "reponse_llm",
            {"user_prompt": demande, "reponse_llm": reponse,
             **self._variables_communes()})
        if appel and appel["outil"] == "flux.annoter":
            note = str(appel.get("arguments", {}).get("note", "")).strip()
            if note:
                logger.info(f"🗒️  {note}")

    def _outil_fichier_joindre(self, args: dict) -> str:
        """Retrouve un fichier CITÉ à l'oral et le joint à la demande.

        La recherche est volontairement tolérante : ce qui arrive ici est une
        transcription (« le rapport de mars » pour « rapport_2026-03.docx »),
        pas un chemin. On classe par ressemblance et on dit lequel a été retenu
        — l'utilisateur doit pouvoir corriger si l'on s'est trompé de fichier.
        """
        vise = str(args.get("nom", "")).strip()
        if not vise:
            return "aucun nom de fichier fourni"
        trouve, autres = self._chercher_fichier(vise)
        if trouve is None:
            return (f"aucun fichier ressemblant à « {vise} » dans le dossier "
                    f"de travail")
        message = self._injecter_fichier(trouve)
        if autres:
            message += f" (autres candidats : {', '.join(autres)})"
        return message

    FICHIERS_MAX = 400          # au-delà, on ne balaie pas : ce n'est pas un moteur

    def _chercher_fichier(self, vise: str) -> tuple:
        """(meilleur fichier, autres candidats) sous le dossier de travail."""
        import difflib
        racine = self._racine_fichiers()
        if not racine.is_dir():
            return None, []
        fichiers = []
        for p in racine.rglob("*"):
            if p.is_file():
                fichiers.append(p)
                if len(fichiers) >= self.FICHIERS_MAX:
                    break
        if not fichiers:
            return None, []
        cible = vise.lower()

        def score(p: Path) -> float:
            nom = p.name.lower()
            # Une inclusion franche prime sur toute ressemblance approximative.
            if cible in nom or cible in p.stem.lower():
                return 1.0
            return difflib.SequenceMatcher(None, cible, p.stem.lower()).ratio()

        classes = sorted(fichiers, key=score, reverse=True)
        if score(classes[0]) < 0.5:
            return None, []
        return classes[0], [p.name for p in classes[1:3] if score(p) >= 0.5]

    def _injecter_fichier(self, p: Path) -> str:
        """Filtre documentaire puis mise en file — commun au dépôt et à la voix."""
        texte, regime = self._texte_document(p)
        if regime == "bloqué":
            logger.warning(f"🔒 « {p.name} » n'est PAS transmis : le filtre "
                           f"documentaire n'a pas pu s'appliquer.")
            return (f"{p.name} non transmis : le filtre de confidentialité n'a "
                    f"pas pu s'appliquer")
        if texte:
            # En régime « brut », le fichier lui-même part AUSSI : le texte
            # extrait perd la mise en forme, les tableaux, les images.
            self._mettre_en_file(
                f"Document « {p.name} » ({regime}) :\n{texte[:4000]}",
                str(p) if regime == "brut" else None)
            return f"{p.name} joint ({len(texte)} car., {regime})"
        self._mettre_en_file(f"Fichier joint par l'utilisateur : {p.name}", str(p))
        return f"{p.name} joint tel quel"

    # --- Forçage manuel : joindre sans passer par le micro-LLM ---
    def joindre_presse_papier(self) -> str:
        """Joint le presse-papier à la prochaine demande, sur ordre direct.

        Court-circuite l'interprétation du micro-LLM : pas de latence, pas de
        risque qu'il comprenne autre chose. Le TYPE est déduit du contenu, pas
        des mots — c'est l'utilisateur qui a décidé, il n'y a rien à deviner.
        Les filtres de confidentialité, eux, s'appliquent comme toujours.
        """
        type_ = self.presse.type_present()
        if type_ == "image":
            return self._outil_presse_joindre_image({})
        if type_ == "texte":
            return self._outil_presse_joindre({})
        return "presse-papier vide"

    def capturer_et_joindre(self) -> str:
        """Capture l'écran et le joint, sur ordre direct (mode de capture inchangé)."""
        return self._outil_ecran_capturer({})

    def en_attente_de_jonction(self) -> int:
        """Nombre d'éléments qui partiront avec la prochaine demande.

        Une image compte pour UN : elle occupe les deux files (son annonce en
        texte, le fichier en pièce jointe), et l'afficher deux fois donnerait
        un compte incompréhensible.
        """
        with self._jonctions_lock:
            return len(self._enrichissements)

    def oublier_jonctions(self) -> int:
        """Abandonne ce qui était en attente (bouton : on s'est trompé).

        Les DEUX files sont vidées : en oublier une laisserait un fichier
        partir seul, sans le texte qui l'annonce.
        """
        with self._jonctions_lock:
            n = len(self._enrichissements)
            self._enrichissements.clear()
            self._pieces_jointes.clear()
        return n

    # --- Documents déposés ---
    def sur_fichier_depose(self, chemin: str) -> str:
        """Un fichier vient d'être déposé : filtre documentaire, puis micro-LLM.

        Le filtre est appliqué ICI, avant que le modèle ne voie quoi que ce
        soit, parce que `local_doc_privacy` est une garantie et non une
        suggestion : la laisser à l'appréciation du micro-LLM reviendrait à
        espérer qu'il obéisse. Il ne reçoit donc que la matière déjà filtrée.

        Renvoie ce qu'il faut afficher à l'utilisateur.
        """
        p = Path(chemin)
        texte, regime = self._texte_document(p)
        if regime == "bloqué":
            # Ne SURTOUT pas retomber sur « voici le chemin » : en mode
            # agentique, le grand modèle n'aurait qu'à ouvrir le fichier, et le
            # filtre qu'on vient d'appliquer serait contourné par la seule voie
            # qui restait ouverte.
            logger.warning(f"🔒 « {p.name} » n'est PAS transmis : le filtre "
                           f"documentaire n'a pas pu s'appliquer.")
            return (f"🔒 {p.name} : non transmis (le filtre de confidentialité "
                    f"n'a pas pu s'appliquer)")
        propres = {"fichier": str(p), "fichier_ext": p.suffix.lower(),
                   "fichier_texte": texte or ""}
        appel = None
        if self.micro is not None:
            appel = self.micro.declencher("fichier_depose",
                                          {**propres, **self._variables_communes()})
        if appel and appel["outil"] == "flux.enrichir":
            ajout = str(appel.get("arguments", {}).get("ajout", "")).strip()
            # `texte` a DÉJÀ traversé le filtre documentaire : c'est lui la
            # matière à transmettre, y compris en régime « résumé » où il EST
            # le résumé. Le commentaire du micro-LLM ne fait que l'introduire.
            self._mettre_en_file(
                f"Document déposé « {p.name} » ({regime}) — {ajout}"
                + (f" :\n{texte[:4000]}" if texte else ""),
                str(p) if regime == "brut" else None)
            return f"📎 {p.name} : joint à ta prochaine demande ({regime})"
        # Aucune règle n'a statué : on joint quand même ce qu'on a, sinon le
        # dépôt n'aurait servi à rien et l'utilisateur ne saurait pas pourquoi.
        # Même injection que pour un fichier CITÉ à l'oral : un seul chemin,
        # donc un seul endroit où le filtre peut être oublié.
        return "📎 " + self._injecter_fichier(p)

    def _exiger_discretion(self, modele):
        """Relève le cran de confidentialité à RGPD s'il était à « off ».

        Demander « n'envoyer qu'un résumé » ou « anonymiser », c'est demander
        une protection. Laisser le cran à « off » produirait un résumé
        parfaitement fidèle — nom et date de naissance compris — c'est-à-dire
        une garantie de façade, plus dangereuse qu'une absence de garantie.
        """
        if getattr(modele, "confidentiality_level", "off") == "off":
            modele.confidentiality_level = "rgpd"
            logger.info("🔒 Cran de confidentialité relevé à RGPD : le régime "
                        "documentaire choisi suppose une protection.")

    def _texte_document(self, p: Path) -> tuple:
        """(texte à transmettre, régime appliqué) selon `local_doc_privacy`.

        Le filtrage documentaire s'appuie sur la tâche « planification » :
        résumer sans laisser fuir une identité est un travail de qualité, pas
        de réflexe. Sans modèle affecté, la bibliothèque retombe d'elle-même
        sur le réactif.
        """
        regime = self.cfg.local_doc_privacy
        try:
            import documents
        except ImportError:
            return None, "brut"
        if not documents.is_document(str(p)):
            return None, "brut"          # image, archive… : rien à extraire
        modele = self._micro("planification")
        if regime == "introspect":
            if not getattr(modele, "available", False):
                logger.warning("Régime « résumé » demandé sans micro-LLM "
                               "→ le document n'est PAS transmis.")
                return None, "bloqué"
            try:
                self._exiger_discretion(modele)
                return modele.introspect_document(str(p)), "introspect"
            except Exception as e:
                logger.error(f"résumé du document : {e}")
                return None, "bloqué"
        if regime == "anonymize":
            if not getattr(modele, "available", False):
                logger.warning("Régime « anonymisé » demandé sans micro-LLM "
                               "→ le document n'est PAS transmis.")
                return None, "bloqué"
            try:
                self._exiger_discretion(modele)
                return modele.anonymize_document(str(p))["anonymized"], \
                    "anonymisé"
            except Exception as e:
                logger.error(f"anonymisation du document : {e}")
                return None, "bloqué"
        try:
            return documents.extract_text(str(p)), "brut"
        except Exception as e:
            logger.debug(f"extraction impossible : {e}")
            return None, "brut"

    def _sur_collage(self, contenu: str, type_: str):
        """Un collage est arrivé et une règle l'attend : on la déclenche.

        Soumission DIRECTE au micro-LLM, avec le prompt système de sa règle :
        il agit sur-le-champ ou pas du tout. Rien n'est mis en réserve — il
        faudrait sinon décider quand la réserve part, et ce moment n'existe pas
        (on peut copier dix fois sans jamais reparler).
        """
        if self.micro is None:
            return
        evenement = self.PRESSE_EVENEMENTS.get(type_)
        if evenement is None:
            return
        if type_ == "image":
            logger.info(f"🖼️  Image copiée → {Path(contenu).name}")
            propres = {"image": contenu}
        else:
            logger.info(f"📋 Texte copié ({len(contenu)} car.) : "
                        f"{contenu[:60]}…".replace("\n", " "))
            propres = {"presse_papier": contenu, "presse_papier_type": type_}
        self.micro.declencher(evenement, {
            **propres,
            "attente": self.micro.attente(evenement),
            **self._variables_communes(),
        })

    def say(self, texte: str):
        """Fait prononcer un texte par le micro-LLM (annonces, questions).

        Passe par le même lecteur que le cerveau vocal : une annonce se met donc
        en file derrière une réponse en cours au lieu de la couper.
        """
        if not texte or self.tts is None:
            return "muet"
        try:
            self.player.play(self.tts.stream(texte), self.tts.sample_rate)
        except Exception as e:
            logger.debug(f"annonce non vocalisée : {e}")
        return "dit"

    # --- Autorisations : le micro-LLM filtre, l'humain tranche le reste ---
    PERMISSION_DECISIONS = {"accorder": True, "refuser": False}

    def _filtre_permission(self, outil: str, detail: str) -> bool:
        """Interposé devant la confirmation humaine.

        Le micro-LLM juge d'abord : ce qui est anodin passe sans déranger
        personne, ce qui est sensible remonte à l'utilisateur. Toute
        indisponibilité (pas de micro-LLM, garde-fou, sortie inexploitable)
        retombe sur l'humain — jamais sur une autorisation implicite.
        """
        humain = self._permission_cb
        micro = getattr(self, "micro", None)
        if micro is not None:
            appel = micro.declencher("permission_demandee", {
                "outil": outil,
                "arguments": detail,
                "conversation": self._resume_conversation(),
                "locuteur": self._last_speaker or "Inconnu",
                "horodatage": time.strftime("%H:%M:%S"),
                "workspace": self.cfg.agent_workdir,
                "config": f"mode agentique={self.cfg.agent_mode}",
            })
            if appel is not None and appel.get("outil") == "flux.permission":
                decision = appel.get("arguments", {}).get("decision")
                motif = appel.get("pourquoi", "")
                if decision in self.PERMISSION_DECISIONS:
                    logger.info(f"🔐 {outil} : {decision} par le micro-LLM "
                                f"— {motif}")
                    return self.PERMISSION_DECISIONS[decision]
                logger.info(f"🔐 {outil} : le micro-LLM passe la main "
                            f"— {motif}")
        if humain is None:
            return True          # CLI : pas de dialogue possible, on laisse faire
        return humain(outil, detail)

    def _resume_conversation(self, tours: int = 3) -> str:
        """Les derniers échanges, pour situer une demande d'autorisation."""
        if not self.conv_log or not getattr(self.conv_log, "turns", None):
            return "(début de session)"
        derniers = list(self.conv_log.turns)[-tours:]
        return "\n".join(f"{t.get('user', '')} → {t.get('assistant', '')[:200]}"
                         for t in derniers)

    ASSISTANT_WAV = "Assistant.wav"

    def _setup_voices_dir(self):
        """Prépare les voix de référence à partir du CARNET de signatures.

        - `signatures.npz` : la source de vérité ({nom → vecteur}), chargée
          instantanément (aucune ré-analyse audio au démarrage) ;
        - les `.wav` présents dans le dossier sont importés une fois puis
          n'ont plus besoin d'exister ;
        - Assistant absent → la voix de synthèse est générée et signée ;
        - aucune voix utilisateur → enrôlement guidé (plusieurs possibles) ;
        - `--add-user Prénom` → enregistre ce nouvel interlocuteur.
        """
        import librosa
        vdir = Path(self.cfg.voices_dir)
        vdir.mkdir(parents=True, exist_ok=True)
        # Carnet PROPRE À CE MICRO : une empreinte captée par un autre micro
        # n'est pas comparable (réponse en fréquence, gain, distance).
        self.voicebook = VoiceBook(vdir, self.cfg.embedding_model,
                                   device=self._mic_name())
        existait = self.voicebook.load()
        if not existait and self.voicebook.device:
            self._offer_voicebook_import(vdir)
        changed = False

        # --- Assistant (voix de synthèse, pour le filtrage d'écho) ---
        # L'empreinte dépend du MICRO (c'est l'écho tel qu'il l'entend) : elle
        # n'est jamais importée d'un autre carnet, toujours (re)constituée ici.
        if self.voicebook.assistant is not None:
            self.gate.set_tts_embedding(self.voicebook.assistant)
        else:
            emb = self._build_assistant_signature()
            if emb is not None:
                self.gate.set_tts_embedding(emb)
                self.voicebook.assistant = emb
                changed = True

        # --- Voix déjà signées : rien à recalculer ---
        for name, emb in self.voicebook.speakers.items():
            self.gate.add_user_embedding(name, emb)
        if self.voicebook.speakers:
            logger.info(f"📖 Carnet : {', '.join(self.voicebook.names())}")

        # --- Import unique des .wav pas encore signés ---
        for p in sorted(vdir.glob("*.wav")):
            if (p.name.lower() == self.ASSISTANT_WAV.lower()
                    or p.stem in self.voicebook.speakers):
                continue
            audio, _ = librosa.load(str(p), sr=SR, mono=True)
            emb = self.gate.add_user_reference(p.stem, audio)
            if emb is not None:
                self.voicebook.speakers[p.stem] = emb
                changed = True
                logger.info(f"📥 Voix importée depuis {p.name} → carnet")

        # --- Nouveaux interlocuteurs demandés (--add-user, répétable) ---
        for name in (self.cfg.add_users or []):
            if name in self.gate.user_embeddings:
                logger.info(f"(voix « {name} » déjà connue — conservée)")
                continue
            if self._enroll_from_mic(name):
                changed = True

        # --- Premier lancement : enrôlement guidé, multi-interlocuteurs ---
        if not self.gate.user_embeddings and not self.cfg.text_input:
            print(f"\n🎙️  Aucune voix d'interlocuteur connue ({vdir}) — "
                  f"enregistrons-les (plusieurs possibles).")
            while True:
                try:
                    name = input("   Prénom (ENTRÉE pour terminer) : ").strip()
                except EOFError:               # lancé sans console (GUI)
                    break
                if not name:
                    break
                if self._enroll_from_mic(name):
                    changed = True

        if changed:
            self.voicebook.save()
        self.speaker_names = sorted(getattr(self.gate, "user_embeddings", {}).keys())
        # Droits de parole choisis lors d'une session précédente.
        for name, role in self.voicebook.roles.items():
            if name in self.speaker_names and role in self.ROLE_LABELS:
                self.voice_roles[name] = role
        if self.voice_roles:
            resume = ", ".join(f"{n} ({self.ROLE_LABELS[r]})"
                               for n, r in sorted(self.voice_roles.items()))
            pleines = [n for n in self.speaker_names
                       if self.role_of(n) == self.ROLE_FULL]
            logger.info(f"🎚️  Droits de parole : {resume}  →  peuvent interpeller "
                        f"l'agent : {', '.join(pleines) or 'aucune !'}")
        if self.speaker_names:
            logger.info(f"🎭 Mode DUEL : Assistant vs {', '.join(self.speaker_names)}")
        else:
            logger.info("🔇 Aucune voix utilisateur : filtrage écho simple (Assistant seul)")
        self._ensure_segmenter()

    ASSISTANT_SAMPLE = (
        "Bonjour. Ceci est un échantillon de ma voix de synthèse. "
        "Je parle quelques secondes afin que mon empreinte sonore soit "
        "capturée pour le filtrage de l'écho.")

    def _build_assistant_signature(self) -> Optional[np.ndarray]:
        """Empreinte de la voix de l'Assistant, par la meilleure voie possible.

        1. ÉCHO RÉEL — on fait parler le TTS en enregistrant le micro : c'est
           cet écho-là qu'il faudra reconnaître, donc la meilleure référence.
        2. SYNTHÈSE PURE — si rien n'est capté (casque, micro coupé, micro
           indisponible), on signe directement le WAV généré côté machine :
           moins fidèle, mais le filtre existe quand même.
        """
        import librosa
        if self.tts is None:
            logger.info("📼 Pas de synthèse vocale : aucun écho possible, "
                        "donc pas d'empreinte Assistant à constituer.")
            return None
        logger.info("📼 Constitution de l'empreinte de l'Assistant…")
        try:
            chunks = list(self.tts.stream(self.ASSISTANT_SAMPLE))
            propre = np.concatenate(chunks).astype(np.float32)
        except Exception as e:
            logger.warning(f"Synthèse de référence impossible ({e}) : "
                           f"pas de filtrage d'écho.")
            return None
        propre16 = librosa.resample(propre, orig_sr=self.tts.sample_rate,
                                    target_sr=SR)
        echo = None
        if self.mic is not None and not self.cfg.text_input:
            try:
                echo = self._record_assistant_echo(propre)
            except Exception as e:
                logger.debug(f"capture de l'écho impossible : {e}")
        if echo is not None:
            logger.info("✅ Empreinte de l'Assistant : ÉCHO RÉEL capté au micro")
            source = echo
        else:
            logger.info("✅ Empreinte de l'Assistant : synthèse pure "
                        "(aucun écho audible — casque ou micro fermé)")
            source = propre16
        emb = self.gate._embed(source) if getattr(self.gate, "available", False) else None
        return emb / (np.linalg.norm(emb) + 1e-8) if emb is not None else None

    def _record_assistant_echo(self, audio: np.ndarray) -> Optional[np.ndarray]:
        """Joue l'échantillon en enregistrant le micro. Rend l'écho capté, ou
        None s'il est trop faible pour servir de référence."""
        self.mic.start()
        try:
            self.mic.flush()
            frames: List[np.ndarray] = []
            stop = threading.Event()

            def collect():
                while not stop.is_set():
                    f = self.mic.read(timeout=0.2)
                    if f is not None and len(f) == FRAME:
                        frames.append(f)

            th = threading.Thread(target=collect, daemon=True)
            th.start()
            self.player.play(iter([audio]), self.tts.sample_rate)
            time.sleep(0.3)                  # traîne de réverbération
            stop.set()
            th.join(timeout=1.0)
        finally:
            self.mic.stop()
        if not frames:
            return None
        capte = np.concatenate(frames)
        niveau = level_db(capte)
        # Assez fort pour être une référence utile ? (sinon : casque, ou micro
        # qui n'entend pas les haut-parleurs → le filtrage se fera sur la
        # synthèse pure, ce qui est sans risque.)
        if niveau < self.cfg.mic_gate_db + 6 or len(capte) < SR:
            logger.info(f"   (écho capté trop faible : {niveau:.0f} dB)")
            return None
        logger.info(f"   (écho capté à {niveau:.0f} dB)")
        return capte

    def _mic_name(self) -> str:
        """Nom du micro utilisé — sert d'identité au carnet de signatures."""
        try:
            import sounddevice as sd
            idx = self.cfg.input_device
            return sd.query_devices(idx if idx is not None else None,
                                    "input")["name"]
        except Exception:
            return "defaut"

    def _offer_voicebook_import(self, vdir: Path):
        """Micro sans carnet : proposer d'en reprendre un d'un autre micro.

        Les empreintes d'un autre micro sont approximatives (chaîne de capture
        différente) mais donnent un point de départ : elles s'affineront, ou se
        remplaceront en ré-enrôlant.
        """
        autres = [(tag, p) for tag, p in VoiceBook.available(str(vdir))
                  if p != self.voicebook.path]
        if not autres:
            return
        libelles = [t for t, _p in autres]
        logger.info(f"📖 Aucun carnet pour le micro « {self.voicebook.device} ». "
                    f"Carnets existants : {', '.join(libelles)}")
        choix = None
        if self._voicebook_cb is not None:          # interface graphique
            choix = self._voicebook_cb(self.voicebook.device, libelles)
        elif len(autres) == 1 and not self.cfg.text_input:
            try:                                     # console
                rep = input(f"   Reprendre les voix de « {libelles[0]} » ? [o/N] ")
                choix = libelles[0] if rep.strip().lower().startswith("o") else None
            except EOFError:
                choix = None
        if choix:
            src = dict(zip(libelles, [p for _t, p in autres])).get(choix)
            if src is not None:
                self.voicebook.import_from(src)

    def _ensure_segmenter(self):
        """Charge la segmentation fine dès qu'il y a PLUSIEURS interlocuteurs
        (inutile avec un seul : personne à distinguer)."""
        if (self.segmenter is not None or not self.cfg.diarize
                or len(self.speaker_names) < 2
                or not getattr(self.gate, "available", False)):
            return
        try:
            self.segmenter, _d = self.planner.load(
                "diar", lambda dev: SpeakerSegmenter(dev), cost_mb=120)
        except Exception as e:
            logger.warning(f"Segmentation fine indisponible ({e}) → diarisation "
                           f"par fenêtre glissante seule.")

    def _new_tracker(self) -> Optional["SpeakerTracker"]:
        """Traqueur de locuteur pour UNE prise de parole (None si inutile)."""
        if not self.cfg.diarize or len(self.speaker_names) < 2:
            return None
        if not getattr(self.gate, "available", False):
            return None
        return SpeakerTracker(self)

    def _transcribe_capture(self, audio: np.ndarray) -> Optional[str]:
        """Transcrit un audio DÉJÀ capté, en séparant les locuteurs s'il y en
        a plusieurs (mise en file, capture de barge-in…).

        Repli sur une transcription simple quand la diarisation n'est pas
        active (une seule voix connue, ou gate indisponible).
        """
        tracker = self._new_tracker()
        if tracker is None:
            # Pas de diarisation (un seul interlocuteur connu) : le filtrage
            # revient au gate — lui aussi refuse l'écho et les voix hors carnet.
            if not self._gate_accepts(audio):
                return None
            return self.stt.transcribe(audio)
        for i in range(0, len(audio) - FRAME + 1, FRAME):
            tracker.feed(audio[i:i + FRAME], True, 0.0)
        segments = tracker.finish()
        if not segments:
            return None
        # Même chemin unique que l'écoute normale : lui seul décide qui a le
        # droit d'être transmis (une voix hors carnet ne l'est jamais).
        return self._transcribe_by_speaker(segments)

    def _observe_transient(self, spk: Optional[str], audio: np.ndarray) -> str:
        """Verse un segment au registre des voix hors carnet et rend son nom.

        Un nom « Nouveau k » (local à l'énoncé) devient ici son nom définitif
        de suivi ; une voix déjà suivie voit sa signature affinée.
        """
        if self.voices is None or not getattr(self.gate, "available", False):
            return spk
        emb = self.gate._embed(audio)
        if emb is None:
            return spk
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        if spk is not None and spk.startswith(SpeakerTracker.UNKNOWN):
            spk = None                       # inédite : le registre la nomme
        name = self.voices.observe(spk, audio, emb)
        v = self.voices.voices.get(name)
        if v is not None:
            need = v.ready_at(self.cfg.new_voice_stage_s, self.cfg.voice_stage_max_s)
            logger.info(f"🎤 {name} : {v.speech_s:.1f}/{need:.1f} s "
                        f"(confiance {v.confidence:.2f})")
        self._check_proposable()
        return name

    def _check_proposable(self):
        """Voix ayant assez parlé : enrôlement auto, ou proposition à l'écran."""
        if self.voices is None:
            return
        for v in self.voices.proposable():
            if self.cfg.auto_detect_speakers:
                v.proposed = True
                audio = v.audio()
                self.voices.pop(v.name)
                self._enroll_unknown(audio)
            elif self.pending_new_voice is None:
                v.proposed = True
                self.pending_new_voice = v.audio()
                self._pending_voice_name = v.name
                logger.info(f"🆕❓ « {v.name} » a assez parlé "
                            f"({v.speech_s:.1f} s) — nomme-la pour l'ajouter au "
                            f"carnet (ou ignore : elle reste suivie).")

    def _transcribe_by_speaker(self, segments: List[tuple],
                               cached_text: Optional[str] = None) -> Optional[str]:
        """Transcrit CHAQUE tronçon séparément et compose le message final.

        Le texte porte alors ses propres « [Locuteur : X] » — c'est ce qui
        permet au LLM de suivre un échange à plusieurs dans un seul envoi.
        Les locuteurs ignorés (🔇) sont écartés tronçon par tronçon : couper
        la parole d'un tiers ne fait plus perdre celle des autres.
        """
        hard = int(self.cfg.min_speech_hard_ms / 1000 * SR)
        known = getattr(self.gate, "user_embeddings", {})
        parts: List[tuple] = []
        for spk, audio in segments:
            if len(audio) < hard:
                continue
            # Voix hors carnet : le SEGMENT (unité homogène) est versé au
            # registre, qui affine sa signature et revérifie ses segments.
            # Elle est SUIVIE mais PAS ÉCOUTÉE : seules les voix du carnet
            # parlent à l'agent — tant qu'elle n'y est pas admise, ses mots
            # ne partent pas au LLM.
            if spk == SpeakerTracker.ECHO:
                continue                      # écho de l'Assistant : rien à dire
            if spk is None or spk not in known:
                spk = self._observe_transient(spk, audio)
                logger.info(f"🙉 Hors carnet ({spk}) : parole suivie, non transmise")
                continue
            if not self.can_speak(spk):
                logger.info(f"🔇 {spk} (ignorée) : parole non transmise")
                continue
            # Un seul tronçon : la transcription faite pour la fin de tour
            # sémantique est réutilisable (pas de second passage Whisper).
            txt = (cached_text if cached_text and len(segments) == 1
                   else self.stt.transcribe(audio))
            if not txt:
                continue
            self.last_heard[spk] = time.monotonic()
            if parts and parts[-1][0] == spk:      # même voix → on recolle
                parts[-1] = (spk, parts[-1][1] + " " + txt)
            else:
                parts.append((spk, txt))
        if not parts:
            return None
        # INVITATION : une voix partielle ne compte que si une voix ACTIVE
        # parle dans le même envoi. Sans elle, personne ne l'a conviée à
        # s'adresser à l'agent — sa parole est reconnue mais pas transmise.
        if not any(self.can_initiate(s) for s, _t in parts):
            recalees = ", ".join(sorted({s for s, _t in parts}))
            logger.info(f"🤐 {recalees} : voix partielle(s) sans voix active dans "
                        f"l'échange — rien n'est transmis")
            return None
        self._last_speaker = parts[-1][0]
        if len(parts) == 1:
            self._text_has_speakers = False        # un seul : préfixe global
            return parts[0][1]
        self._text_has_speakers = True
        noms = " → ".join(p[0] or "?" for p in parts)
        logger.info(f"👥 Échange à plusieurs voix : {noms}")
        return " ".join(f"[Locuteur : {spk or 'inconnu'}] {txt}" for spk, txt in parts)

    def reconnect_llm(self, api_key: Optional[str] = None,
                      model_index: Optional[int] = None) -> bool:
        """RECONNEXION à chaud du cerveau Claude (forfait épuisé, réseau…).

        La session vocale (micro, TTS, voix) reste intacte : seul le client
        SDK est reconstruit — en réinjectant la conversation EN COURS (journal)
        pour ne pas perdre le fil. Permet aussi de basculer forfait ↔ API ou
        de changer de modèle au passage.
        """
        if self.cfg.llm_backend != "claude":
            logger.warning("reconnect_llm : backend non-Claude, rien à faire.")
            return False
        if model_index is not None:
            self.cfg.claude_model_index = model_index
        self.cfg.api_key = (api_key or None)
        if self.cfg.api_key:
            os.environ["ANTHROPIC_API_KEY"] = self.cfg.api_key
        else:
            os.environ.pop("ANTHROPIC_API_KEY", None)   # retour forfait Max

        # Contexte : la conversation courante, depuis le journal de session.
        resume_text = None
        if self.conv_log and self.conv_log.path.exists():
            txt = self.conv_log.path.read_text(encoding="utf-8").strip()
            if txt:
                resume_text = txt[-self.cfg.resume_max_chars:]
        recall_dir = str(self.conv_log.dir) if self.conv_log else None

        old = self.llm
        try:
            self.llm = ClaudeLLM(agent_mode=self.cfg.agent_mode,
                                 workdir=self.cfg.agent_workdir,
                                 api_key=self.cfg.api_key, recall_dir=recall_dir,
                                 model=self.cfg.claude_model,
                                 resume_text=resume_text,
                                 playwright=self.cfg.mcp_playwright,
                                 speakers=self.speaker_names,
                                 permission_cb=self._filtre_permission)
        except Exception as e:
            logger.error(f"❌ Reconnexion échouée : {e} — l'ancien client reste en place.")
            return False
        try:
            old.close()
        except Exception:
            pass
        mode = "API (token)" if self.cfg.api_key else "forfait Max"
        logger.info(f"🔁 Reconnecté : {self.cfg.claude_model} via {mode}, "
                    f"contexte de session réinjecté.")
        return True

    def skip_speech(self):
        """Saute la lecture EN COURS « comme si tu avais tout écouté » :
        la voix se tait, mais le tour, la génération, les outils et le journal
        continuent normalement (aucune interruption, aucune note à Claude)."""
        logger.info("⏭️  Synthèse sautée — la réponse est considérée comme entendue")
        self.player.skip.set()

    def stop(self):
        """Arrête proprement la session : boucles, micro, lecture, client LLM.

        Réveille les attentes en cours (capture, lecture) pour que `run()`
        rende la main rapidement — la fermeture des ressources est faite par
        run() lui-même, dans son `finally`.
        """
        if self._stop.is_set():
            return
        logger.info("⏹️  Arrêt de la session demandé…")
        self._stop.set()
        try:
            self.player.interrupt.set()          # coupe la lecture en cours
            if self.llm is not None and hasattr(self.llm, "interrupt"):
                self.llm.interrupt()             # et la génération serveur
            if self.micro is not None:
                self.micro.interrompre()         # et la boucle du micro-LLM
            if self.presse_watcher is not None:
                self.presse_watcher.stop()       # on cesse de guetter
        except Exception as e:
            logger.debug(f"stop : {e}")

    def stopping(self) -> bool:
        return self._stop.is_set()

    def force_interrupt(self):
        """Coupure FORCÉE (bouton GUI) : stoppe lecture + génération + outils.

        Équivaut à l'insistance vocale de 3 s : le tour serveur entier est
        avorté (sous-agents compris). À utiliser quand l'agent ne rend pas la
        main et qu'on veut reprendre tout de suite.
        """
        logger.info("✋ Coupure FORCÉE (bouton) — le tour en cours est abandonné")
        try:
            if self.llm is not None and hasattr(self.llm, "interrupt"):
                self.llm.interrupt()
            # La boucle du micro-LLM s'arrête aussi : elle tient le verrou du
            # modèle partagé, la laisser tourner retarderait la reprise.
            if self.micro is not None:
                self.micro.interrompre()
        except Exception as e:
            logger.debug(f"force_interrupt : {e}")
        self.player.interrupt.set()

    def inject_text(self, text: str):
        """Injecte un message TEXTE (ligne de prompt GUI) : il sera consommé
        par la boucle d'écoute comme un tour utilisateur normal."""
        text = (text or "").strip()
        if text:
            self._injected.put(text)

    def queued_count(self) -> int:
        """Nombre de messages en file (prompt GUI + paroles mises en attente)."""
        return self._injected.qsize()

    def clear_queue(self) -> int:
        """Vide la file des messages en attente. Retourne le nombre jeté."""
        n = 0
        try:
            while True:
                self._injected.get_nowait()
                n += 1
        except queue.Empty:
            pass
        if n:
            logger.info(f"🗑️  File vidée : {n} message(s) abandonné(s)")
        return n

    def _track_unknown(self, audio: np.ndarray) -> Optional[str]:
        """Chemin NON diarisé : l'énoncé entier est versé au registre des voix
        hors carnet (mêmes règles d'affinage, de révision et de proposition)."""
        return self._observe_transient(None, audio)

    def confirm_new_voice(self, name: str):
        """Valide la voix en attente (mode manuel) sous le prénom donné."""
        if self.pending_new_voice is None:
            return
        audio, self.pending_new_voice = self.pending_new_voice, None
        transient = getattr(self, "_pending_voice_name", None)
        self._pending_voice_name = None
        if transient and self.voices is not None:
            v = self.voices.pop(transient)     # elle quitte le suivi…
            if v is not None:
                audio = v.audio()              # …avec tout son audio affiné
        self._add_voice(name, audio)

    def enroll_next_utterance(self, name: str):
        """Le PROCHAIN énoncé capté devient la voix de référence de `name`.

        Permet d'ajouter quelqu'un sans arrêter la session : on clique, on
        donne le prénom, la personne parle — son énoncé sert d'empreinte et
        n'est pas transmis au LLM.
        """
        self._enroll_next = name.strip() or None
        if self._enroll_next:
            logger.info(f"🎯 Prochain énoncé → empreinte de « {self._enroll_next} ». "
                        f"Fais parler la personne quelques secondes.")

    def cancel_enrollment(self):
        self._enroll_next = None

    def promote_voice(self, transient_name: str, new_name: str) -> bool:
        """Fait entrer au carnet une voix suivie (bouton de l'interface)."""
        if self.voices is None:
            return False
        v = self.voices.pop(transient_name)
        if v is None:
            return False
        return self._add_voice(new_name, v.audio()) is not None

    def reject_new_voice(self):
        """Écarte la voix en attente (mode manuel)."""
        self.pending_new_voice = None
        logger.info("(nouvelle voix écartée)")

    ASSISTANT_NAME = "Assistant"      # nom réservé : la voix de synthèse

    # Droits de parole d'une voix du carnet.
    ROLE_FULL = "full"        # interpelle l'agent, alimente, PEUT l'interrompre
    ROLE_PARTIAL = "partial"  # ne parle que SI INVITÉE : une voix active doit
                              # figurer dans le même envoi (jamais seule, jamais
                              # en file d'attente, jamais d'interruption)
    ROLE_IGNORED = "ignored"  # totalement ignorée
    ROLE_LABELS = {ROLE_FULL: "active", ROLE_PARTIAL: "partielle",
                   ROLE_IGNORED: "ignorée"}

    def role_of(self, name: Optional[str]) -> str:
        return self.voice_roles.get(name, self.ROLE_FULL)

    def can_speak(self, name: Optional[str]) -> bool:
        """Cette voix a-t-elle un droit de parole (hors condition d'invitation) ?

        Une voix PARTIELLE passe ici, mais sa parole n'est retenue que si une
        voix ACTIVE figure dans le même envoi (cf. _transcribe_by_speaker) :
        elle est invitée dans l'échange, elle ne le déclenche jamais.
        """
        return self.role_of(name) != self.ROLE_IGNORED

    def can_initiate(self, name: Optional[str]) -> bool:
        """Cette voix peut-elle déclencher un envoi au LLM à elle seule ?"""
        return self.role_of(name) == self.ROLE_FULL

    def can_interrupt(self, name: Optional[str]) -> bool:
        """Couper la parole à l'agent — ou même le solliciter pendant qu'il
        travaille (mise en file) : réservé aux voix pleines."""
        return self.role_of(name) == self.ROLE_FULL

    def set_voice_role(self, name: str, role: str):
        """Fixe le droit de parole d'une voix DU CARNET — choix persisté.

        - active    : interpelle l'agent, l'alimente, peut l'interrompre ;
        - partielle : n'ouvre PAS de conversation et n'interrompt jamais, mais
          sa parole compte dans un échange déjà lancé (utile pour une personne
          qui commente à côté sans devoir piloter l'agent) ;
        - ignorée   : reconnue, mais jamais transmise.
        """
        if name not in self.speaker_names or role not in self.ROLE_LABELS:
            return
        self.voice_roles[name] = role
        if self.voicebook is not None:
            self.voicebook.roles = {n: r for n, r in self.voice_roles.items()
                                    if n in self.voicebook.speakers
                                    and r != self.ROLE_FULL}
            self.voicebook.save()
        icone = {self.ROLE_FULL: "🔈", self.ROLE_PARTIAL: "🗣️",
                 self.ROLE_IGNORED: "🔇"}[role]
        logger.info(f"{icone} {name} : voix {self.ROLE_LABELS[role]}")

    def cycle_voice_role(self, name: str) -> str:
        """active → partielle → ignorée → active (clic dans l'interface)."""
        suite = {self.ROLE_FULL: self.ROLE_PARTIAL,
                 self.ROLE_PARTIAL: self.ROLE_IGNORED,
                 self.ROLE_IGNORED: self.ROLE_FULL}
        role = suite[self.role_of(name)]
        self.set_voice_role(name, role)
        return role

    def set_only_active(self, names: List[str]):
        """N'écoute QUE ces voix du carnet (les autres passent en ignorées)."""
        wanted = set(names)
        for n in self.speaker_names:
            self.set_voice_role(n, self.ROLE_FULL if n in wanted
                                else self.ROLE_IGNORED)

    # Compat : l'ensemble des voix sans aucun droit de parole.
    @property
    def ignored_speakers(self) -> set:
        return {n for n, r in self.voice_roles.items() if r == self.ROLE_IGNORED}

    def voices_overview(self) -> List[dict]:
        """Vue unifiée pour l'interface : l'Assistant, le carnet, les suivies.

        - « assistant » : la voix de synthèse, TOUJOURS ignorée (c'est l'écho) ;
        - « carnet »    : les interlocuteurs admis — activables/désactivables ;
        - « suivie »/« stage » : voix hors carnet, écoutées de personne tant
          qu'elles n'y sont pas admises.
        """
        now = time.monotonic()
        rows = [{"name": self.ASSISTANT_NAME, "kind": "assistant",
                 "state": "ignorée (écho)", "speech_s": None, "need_s": None,
                 "confidence": None, "since_s": None,
                 "active": False,
                 "present": getattr(self.gate, "tts_embedding", None) is not None}]
        for name in self.speaker_names:
            seen = self.last_heard.get(name)
            role = self.role_of(name)
            etat = self.ROLE_LABELS[role]
            if role == self.ROLE_PARTIAL:
                etat += " (sur invitation)"
            rows.append({"name": name, "kind": "carnet", "role": role,
                         "state": etat,
                         "speech_s": None, "need_s": None, "confidence": None,
                         "since_s": (now - seen) if seen else None,
                         "active": role == self.ROLE_FULL,
                         "present": True})
        if self.voices is not None:
            for s in self.voices.snapshot():
                rows.append({**s, "kind": "transient", "active": False,
                             "present": True,
                             "state": ("en identification" if s["state"] == "stage"
                                       else "suivie (non écoutée)")})
        return rows

    def _add_voice(self, name: str, audio: np.ndarray) -> Optional[str]:
        """Inscrit une voix au carnet (signature seule) et l'active aussitôt."""
        if name.strip().lower() == self.ASSISTANT_NAME.lower():
            logger.warning("« Assistant » est réservé à la voix de synthèse.")
            return None
        emb = self.gate.add_user_reference(name, audio)
        if emb is None:
            logger.warning(f"Empreinte de « {name} » incalculable (audio trop court ?)")
            return None
        if self.voicebook is not None:
            self.voicebook.speakers[name] = emb
            self.voicebook.save()
        self.speaker_names = sorted(getattr(self.gate, "user_embeddings", {}).keys())
        self._ensure_segmenter()      # 2e voix → la diarisation devient utile
        logger.info(f"✅ Voix ajoutée au carnet : {name}")
        return name

    def _enroll_unknown(self, audio: np.ndarray) -> Optional[str]:
        """Auto-détection : enrôle une voix inconnue comme « InvitéN ».

        Seule la SIGNATURE est conservée : la voix est reconnue dès l'énoncé
        suivant, et se renomme depuis l'onglet Interlocuteurs.
        """
        n = 1
        while f"Invité{n}" in self.speaker_names:
            n += 1
        logger.info(f"🆕 Nouvelle voix stable → enrôlée comme « Invité{n} »")
        return self._add_voice(f"Invité{n}", audio)

    def remove_speaker(self, name: str, delete_file: bool = True):
        """Supprime un interlocuteur : signature du carnet (+ .wav hérité)."""
        getattr(self.gate, "user_embeddings", {}).pop(name, None)
        self.speaker_names = sorted(getattr(self.gate, "user_embeddings", {}).keys())
        self.voice_roles.pop(name, None)
        if self.voicebook is not None:
            self.voicebook.roles.pop(name, None)
            if self.voicebook.speakers.pop(name, None) is not None:
                self.voicebook.save()
        if delete_file:                     # .wav d'un ancien enrôlement
            p = Path(self.cfg.voices_dir) / f"{name}.wav"
            try:
                p.unlink(missing_ok=True)
            except OSError as e:
                logger.warning(f"Suppression de {p.name} impossible : {e}")
        logger.info(f"🗑️  Interlocuteur supprimé : {name}")

    def rename_speaker(self, old: str, new: str) -> bool:
        """Renomme un interlocuteur (« Invité1 » → « Lucas ») dans le carnet."""
        users = getattr(self.gate, "user_embeddings", {})
        if old not in users or not new or new in users:
            return False
        users[new] = users.pop(old)
        if self.voicebook is not None and old in self.voicebook.speakers:
            self.voicebook.speakers[new] = self.voicebook.speakers.pop(old)
            self.voicebook.save()
        if old in self.voice_roles:            # le rôle suit le renommage
            self.voice_roles[new] = self.voice_roles.pop(old)
            if self.voicebook is not None and old in self.voicebook.roles:
                self.voicebook.roles[new] = self.voicebook.roles.pop(old)
        self.speaker_names = sorted(users)
        logger.info(f"✏️  Interlocuteur renommé : {old} → {new}")
        return True

    def _load_last_conversation(self) -> Optional[str]:
        """Contenu de la DERNIÈRE conversation journalisée (--resume).

        Exclut le fichier de la session courante (créé juste avant par
        ConversationLog). Le nommage horodaté rend le tri lexicographique
        chronologique. Tronque le début si la conversation dépasse
        resume_max_chars (la fin est la partie utile pour reprendre).
        """
        conv_dir = Path(self.cfg.agent_workdir) / "conversations"
        current = self.conv_log.path if self.conv_log else None
        files = sorted(p for p in conv_dir.glob("conv-*.md") if p != current)
        if not files:
            logger.warning("⏪ --resume : aucune conversation précédente trouvée.")
            return None
        last = files[-1]
        text = last.read_text(encoding="utf-8").strip()
        if not text:
            return None
        if len(text) > self.cfg.resume_max_chars:
            text = "[…début tronqué…]\n" + text[-self.cfg.resume_max_chars:]
        logger.info(f"⏪ Reprise de la conversation : {last.name} ({len(text)} caractères)")
        return text

    def _enroll_from_mic(self, name: str) -> bool:
        """Enregistre une voix au micro et l'inscrit au CARNET (pas de .wav)."""
        try:
            audio = self._record_voice_sample(
                None, f"{name}, parle naturellement quelques phrases au micro")
        except KeyboardInterrupt:
            return False
        except Exception as e:
            logger.error(f"❌ Enregistrement de « {name} » : {e}")
            return False
        emb = self.gate.add_user_reference(name, audio)
        if emb is None:
            return False
        if self.voicebook is not None:
            self.voicebook.speakers[name] = emb
        self.speaker_names = sorted(getattr(self.gate, "user_embeddings", {}))
        self._ensure_segmenter()
        return True

    def _record_voice_sample(self, path: Optional[str], instruction: str,
                             speech_s: float = 8.0,
                             wait_enter: bool = True) -> np.ndarray:
        """Capte une voix de référence au micro (16 kHz mono). Rend l'audio ;
        ne l'écrit en .wav que si `path` est fourni.

        On compte la PAROLE EFFECTIVE (VAD) et non le temps écoulé : les
        silences (hésitations, pauses, souffle) sont écartés du fichier →
        l'embedding sera calculé sur de la voix pure, pas diluée.

        AUCUN garde-fou de temps : on ATTEND la voix aussi longtemps qu'il
        faut (enfant timide, mise en place…). L'enregistrement ne se termine
        que lorsque `speech_s` de parole est captée — ou Ctrl+C pour annuler.
        """
        import soundfile as sf
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.mic.start()
        try:
            logger.info(f"📼 Référence '{path}' absente → enregistrement.")
            if wait_enter:
                input(f"   → {instruction},\n"
                      f"     puis ENTRÉE pour démarrer ({speech_s:.0f}s de parole effective ; "
                      f"les silences ne comptent pas, prends ton temps)… ")
            else:   # mode GUI : pas de console, on démarre aussitôt
                logger.info(f"🎙️  {instruction} — parle quand tu veux.")
            self.mic.flush()
            self.vad.reset()
            speech_target = int(speech_s * SR / FRAME)
            frames: List[np.ndarray] = []
            speech_count = 0
            last_log = 0
            waiting_notice = time.monotonic() + 10.0   # petit rappel si silence
            logger.info(f"🔴 J'écoute… ({speech_s:.0f}s de parole nécessaires, "
                        f"pas de limite de temps — Ctrl+C pour annuler)")
            while speech_count < speech_target:
                f = self.mic.read(timeout=2.0)
                if f is None or len(f) < FRAME:
                    continue
                if self.vad.speech_prob(f) >= self.cfg.vad_threshold:
                    frames.append(f)          # on ne garde QUE la parole
                    speech_count += 1
                    sec = speech_count * FRAME / SR
                    if int(sec) > last_log:
                        last_log = int(sec)
                        logger.info(f"   … {sec:.0f}/{speech_s:.0f} s de parole captée")
                elif not frames and time.monotonic() > waiting_notice:
                    # Toujours rien : on rassure, on n'abandonne PAS.
                    waiting_notice = time.monotonic() + 15.0
                    logger.info("   (j'attends la voix — parle quand tu veux)")
            got = speech_count * FRAME / SR
            audio = np.concatenate(frames).astype(np.float32)
            if path:                       # None = on ne garde que la signature
                sf.write(path, audio, SR)
                logger.info(f"✅ Référence enregistrée → {path} ({got:.1f}s de parole)")
            else:
                logger.info(f"✅ Voix captée ({got:.1f}s de parole pure)")
            return audio
        except KeyboardInterrupt:
            logger.info("⏹️  Enregistrement annulé (aucun fichier écrit).")
            raise
        finally:
            # Le mic sera redémarré par run() ; ici on ferme proprement le stream
            # de capture pour ne pas fuiter le handle sounddevice.
            self.mic.stop()

    def _gate_accepts(self, audio: np.ndarray, stage_unknown: bool = True) -> bool:
        """Anti-écho résiduel À L'ÉCOUTE (pas seulement au barge-in) : décide si
        l'audio capté est bien légitime avant de l'envoyer à Whisper.

        - duel (voix utilisateur(s) + Assistant.wav) : attribution au plus
          proche, identité du locuteur mémorisée pour le préfixe Claude ;
        - interlocuteurs seuls : accepte seulement une voix connue ;
        - Assistant.wav seul : rejette si ça ressemble au TTS (écho) ;
        - pas de gate (ou --no-speaker-gate) : accepte tout.
        """
        gate = getattr(self, "gate", None)
        if gate is None or not getattr(gate, "available", False):
            return True
        users = getattr(gate, "user_embeddings", {})
        # L'écho n'est possible que si l'Assistant vient de parler : passé la
        # fenêtre de garde, sa voix n'a plus de raison d'être suspectée.
        player = getattr(self, "player", None)
        echo_possible = bool(player) and (
            player.audible
            or time.monotonic() - player.last_audible < self.cfg.echo_guard_s)
        if users and getattr(gate, "tts_embedding", None) is not None:
            # Mode DUEL, arbitrage FINAL sur l'énoncé complet (assez d'audio
            # pour un embedding fiable) : attribution STRICTE — si le gagnant
            # est l'Assistant, même de peu, c'est son écho → JETÉ. La zone de
            # doute n'existe qu'en cours de capture (monitor), pas ici.
            speaker, sim_u = gate.best_user(audio)
            score = sim_u - gate.similarity_to_tts(audio)
            if score <= 0 and echo_possible:
                logger.info(f"🚫 Écoute ignorée : écho de l'Assistant (duel Δ={score:+.2f})")
                return False
            if sim_u < self.cfg.new_voice_max_similarity:
                # Rien de connu ne ressemble, même de loin → voix hors carnet,
                # suivie par le registre (elle sera proposée à l'admission).
                # (En diarisation, c'est le tracker qui alimente le registre,
                # tronçon par tronçon : on ne compte pas deux fois.)
                speaker = self._track_unknown(audio) if stage_unknown else None
                logger.info(f"🙉 Hors carnet ({speaker}) : suivie, non transmise")
                return False
            if sim_u < self.cfg.user_similarity_min:
                # Zone de doute : on RACCROCHE au plus proche plutôt que de
                # dédoubler quelqu'un du carnet sur une variation de voix.
                logger.info(f"🤏 Voix un peu atypique (sim {sim_u:.2f}) → "
                            f"rattachée à {speaker}")
            # Énoncé mono-locuteur : seule une voix ACTIVE peut s'adresser à
            # l'agent (une partielle n'a personne pour l'avoir invitée ici).
            if not self.can_initiate(speaker):
                logger.info(f"🔇 {speaker} ({self.ROLE_LABELS[self.role_of(speaker)]}) : "
                            f"parole non transmise")
                return False
            self._last_speaker = speaker
            self.last_heard[speaker] = time.monotonic()
            return True
        if users:
            speaker, sim = gate.best_user(audio)
            if sim < self.cfg.new_voice_max_similarity:
                logger.info(f"🚫 Écoute ignorée : voix non reconnue (sim user={sim:.2f})")
                return False
            if sim < self.cfg.user_similarity_min:
                logger.info(f"🤏 Voix un peu atypique (sim {sim:.2f}) → "
                            f"rattachée à {speaker}")
            # Énoncé mono-locuteur : seule une voix ACTIVE peut s'adresser à
            # l'agent (une partielle n'a personne pour l'avoir invitée ici).
            if not self.can_initiate(speaker):
                logger.info(f"🔇 {speaker} ({self.ROLE_LABELS[self.role_of(speaker)]}) : "
                            f"parole non transmise")
                return False
            self._last_speaker = speaker
            self.last_heard[speaker] = time.monotonic()
            return True
        if getattr(gate, "tts_embedding", None) is not None:
            sim = gate.similarity_to_tts(audio)
            thr = self.cfg.echo_veto_similarity if self.cfg.aec_hardware else self.cfg.bargein_similarity_max
            if sim >= thr:
                logger.info(f"🚫 Écoute ignorée : écho TTS (sim TTS={sim:.2f})")
                return False
            return True
        return True

    # ---- LISTENING : capture une phrase de l'utilisateur ----
    def _listen_utterance(self) -> Optional[np.ndarray]:
        """Bloque jusqu'à capter une phrase complète (parole puis silence)."""
        # Purge l'audio PÉRIMÉ accumulé pendant la transcription/le tour précédent :
        # sinon on lit du passé (parole + silence anciens), le silence périmé clôt
        # la phrase « dans le passé » et la parole en cours part tronquée — avec un
        # décalage qui se cumule d'échange en échange.
        self.mic.flush()
        self.vad.reset()
        self._prefetched_text = None
        self._text_has_speakers = False
        self.voices.forget_stale()      # les voix de passage finissent oubliées
        tracker = self._new_tracker()   # suit QUI parle au fil de la capture
        buf: List[np.ndarray] = []
        speaking = False
        silence_frames = 0
        speech_frames = 0   # frames de VRAIE parole (le silence de fin ne compte pas)
        silence_limit = int(self.cfg.silence_ms / 1000 * SR / FRAME)
        patience_limit = int(self.cfg.eou_patience_ms / 1000 * SR / FRAME)
        min_frames = int(self.cfg.min_speech_ms / 1000 * SR / FRAME)
        limit = silence_limit
        eou_checked = False
        cached = None        # (texte, speech_frames au moment de la transcription)

        while not self._stop.is_set():
            # Message TEXTE injecté (ligne de prompt GUI) : consommé dès que
            # personne ne parle — il emprunte ensuite le circuit d'un tour normal.
            if not speaking and not self._injected.empty():
                try:
                    self._prefetched_text = self._injected.get_nowait()
                    return np.zeros(FRAME, dtype=np.float32)  # audio factice
                except queue.Empty:
                    pass
            frame = self.mic.read()
            if frame is None or len(frame) < FRAME:
                continue                 # rien (dont micro coupé) → on attend
            prob = self.vad.speech_prob(frame)

            if prob >= self.cfg.vad_threshold:
                if not speaking:
                    logger.info("👂 Parole détectée…")
                # Silence qui vient de s'écouler : plus il est long, moins le
                # locuteur précédent est probable (cf. inertie du tracker).
                gap_s = silence_frames * FRAME / SR
                speaking = True
                silence_frames = 0
                speech_frames += 1
                buf.append(frame)
                if tracker is not None:
                    tracker.feed(frame, True, gap_s)
                if eou_checked:          # l'utilisateur a repris → timer normal
                    eou_checked = False
                    limit = silence_limit
            elif speaking:
                buf.append(frame)
                if tracker is not None:
                    tracker.feed(frame, False)
                silence_frames += 1
                if silence_frames >= limit:
                    # Fin de tour SÉMANTIQUE : au timer normal, on transcrit et
                    # on demande au modèle si la phrase est finie. Incomplète →
                    # on prolonge jusqu'à eou_patience_ms.
                    if (self.eou is not None and not eou_checked
                            and speech_frames >= min_frames):
                        eou_checked = True
                        txt = self.stt.transcribe(np.concatenate(buf))
                        cached = (txt, speech_frames)
                        if txt and not self.eou.is_finished(txt, self._last_assistant):
                            limit = patience_limit
                            continue
                    break

        if speech_frames < min_frames:
            dur_ms = speech_frames * FRAME * 1000 // SR
            hard_frames = int(self.cfg.min_speech_hard_ms / 1000 * SR / FRAME)
            if speech_frames >= hard_frames:
                # Zone GRISE (« oui », « stop » : ~150-400 ms, trop court pour
                # être sûr) : Whisper tranche — un vrai mot ressort en texte,
                # une toux / un clic ressort vide.
                audio = np.concatenate(buf)
                txt = self.stt.transcribe(audio)
                if txt and self._gate_accepts(audio):
                    logger.info(f"🗣️  Réponse courte acceptée ({dur_ms} ms) : « {txt} »")
                    self._prefetched_text = txt
                    return audio
            logger.info(f"(bruit ignoré : {dur_ms} ms de parole < {self.cfg.min_speech_ms} ms)")
            return None
        audio = np.concatenate(buf)
        # Enrôlement demandé : cet énoncé DEVIENT l'empreinte (il ne part pas
        # au LLM — la personne parlait pour être enregistrée).
        if self._enroll_next:
            nom, self._enroll_next = self._enroll_next, None
            self._add_voice(nom, audio)
            self._prefetched_text = None
            return None
        # Écho TTS → jeté. Le stage des voix inconnues revient au tracker
        # quand il est actif (il le fait tronçon par tronçon, pas en bloc).
        if not self._gate_accepts(audio, stage_unknown=tracker is None):
            self._prefetched_text = None
            return None
        cached_txt = (cached[0] if cached is not None
                      and cached[1] == speech_frames else None)
        if tracker is not None:
            segments = tracker.finish()
            if segments:
                # TOUJOURS par ce chemin, même pour une seule voix : c'est lui
                # qui écarte l'écho, les voix hors carnet, les voix ignorées et
                # les partielles sans invitation.
                txt = self._transcribe_by_speaker(segments, cached_text=cached_txt)
                self._prefetched_text = txt
                return audio if txt else None
        if cached_txt:
            # Rien dit depuis la transcription de l'EOU → on la réutilise
            self._prefetched_text = cached_txt
        return audio

    def _listen_streaming(self) -> Optional[str]:
        """Comme _listen_utterance, mais transcrit PENDANT la prise de parole.

        Aux micro-pauses (stt_chunk_silence_ms), le segment accumulé part à
        Whisper en tâche de fond et la capture continue. À la clôture
        (silence_ms), il ne reste à transcrire que le dernier segment →
        latence quasi nulle sur les demandes longues. Retourne le TEXTE.
        """
        self.mic.flush()   # purge l'audio périmé (cf. _listen_utterance)
        self.vad.reset()
        tr = StreamingTranscriber(self.stt)
        seg: List[np.ndarray] = []      # segment courant (repart à zéro à chaque envoi)
        all_frames: List[np.ndarray] = []  # tout l'audio (pour le gate anti-écho final)
        speaking = False
        silence_frames = 0
        speech_frames = 0               # parole totale (validation min_speech_ms)
        seg_speech = 0                  # parole du segment courant
        silence_limit = int(self.cfg.silence_ms / 1000 * SR / FRAME)
        chunk_silence = int(self.cfg.stt_chunk_silence_ms / 1000 * SR / FRAME)
        chunk_min = int(self.cfg.stt_chunk_min_speech_ms / 1000 * SR / FRAME)
        min_frames = int(self.cfg.min_speech_ms / 1000 * SR / FRAME)

        while True:
            frame = self.mic.read()
            if frame is None or len(frame) < FRAME:
                continue                 # rien (dont micro coupé) → on attend
            prob = self.vad.speech_prob(frame)

            if prob >= self.cfg.vad_threshold:
                if not speaking:
                    logger.info("👂 Parole détectée…")
                speaking = True
                silence_frames = 0
                speech_frames += 1
                seg_speech += 1
                seg.append(frame)
                all_frames.append(frame)
            elif speaking:
                seg.append(frame)
                all_frames.append(frame)
                silence_frames += 1
                if silence_frames >= silence_limit:
                    break
                # Micro-pause : le segment part à Whisper, la capture continue.
                if silence_frames == chunk_silence and seg_speech >= chunk_min:
                    tr.feed(np.concatenate(seg))
                    seg = []
                    seg_speech = 0

        if speech_frames < min_frames:
            dur_ms = speech_frames * FRAME * 1000 // SR
            hard_frames = int(self.cfg.min_speech_hard_ms / 1000 * SR / FRAME)
            if speech_frames >= hard_frames:
                # Zone GRISE : Whisper tranche (cf. _listen_utterance).
                if seg and seg_speech > 0:
                    tr.feed(np.concatenate(seg))
                txt = tr.finish()
                if txt:
                    logger.info(f"🗣️  Réponse courte acceptée ({dur_ms} ms) : « {txt} »")
                    return txt
            else:
                tr.finish()             # draine le thread, résultat jeté
            logger.info(f"(bruit ignoré : {dur_ms} ms de parole < {self.cfg.min_speech_ms} ms)")
            return None
        if seg and seg_speech > 0:
            tr.feed(np.concatenate(seg))  # dernier segment (le seul restant à transcrire)
        text = tr.finish()
        # Anti-écho résiduel : si tout l'audio ressemble au TTS (ou pas à toi en
        # mode --user-ref), on jette la transcription plutôt que la réinjecter.
        if all_frames and not self._gate_accepts(np.concatenate(all_frames)):
            return None
        return text or None

    # ---- SPEAKING : joue la réponse en surveillant le barge-in ----
    def _speak_with_bargein(self, sentences: Iterator[str]) -> Optional[np.ndarray]:
        """
        Synthétise + joue les phrases. Surveille le micro en parallèle.
        Retourne l'audio utilisateur à transcrire (barge-in, ou parole en cours
        à la fin de la lecture) ou None si personne n'a parlé.
        """
        self.mic.flush()
        self._prefetched_text = None   # rempli par _capture_tail (EOU) le cas échéant
        # Reset AVANT le démarrage du monitor : un barge-in détecté entre le
        # start du monitor et le début de la lecture reste ainsi pris en compte
        # (play_queue ne touche plus au flag).
        self.player.interrupt.clear()
        bargein_audio: List[np.ndarray] = []
        # Parole utilisateur EN COURS au moment où la lecture se termine (trop
        # courte pour couper — cf. bargein_min_speech_ms — mais bien réelle) :
        # le monitor la dépose ici au lieu de la jeter.
        leftover = {"frames": None, "speech": 0}
        stop_monitor = threading.Event()

        def monitor():
            self.vad.reset()
            win_frames = int(self.cfg.bargein_window_ms / 1000 * SR / FRAME)  # fenêtre pour l'embedding
            # Parole EFFECTIVE mini avant de couper le TTS (silence non compté).
            min_bargein_frames = int(self.cfg.bargein_min_speech_ms / 1000 * SR / FRAME)
            silent_min_frames = int(self.cfg.bargein_silent_min_ms / 1000 * SR / FRAME)
            pause_frames = int(self.cfg.bargein_pause_ms / 1000 * SR / FRAME)
            paused = False   # pause réflexe posée par CE monitor (réversible)
            false_pauses = 0          # pauses annulées (bruit court / écho) ce tour
            cooldown_until = 0.0      # pas de nouvelle pause avant cet instant
            # File d'attente : parole pendant que l'agent TRAVAILLE en silence
            # (outils/sous-agents). Couper tuerait tout le travail parallèle →
            # le message est mis en file et part À LA FIN de la tâche.
            queue_mode = False
            queue_speaker = None

            def cancel_pause(reason: str):
                """Annule une pause réflexe posée à tort + arme l'anti-oscillation."""
                nonlocal paused, false_pauses, cooldown_until
                paused = False
                false_pauses += 1
                cooldown_until = time.monotonic() + self.cfg.bargein_pause_cooldown_ms / 1000
                self.player.resume_playback()
                logger.info(f"▶️  Reprise TTS ({reason} — phrase rejouée depuis le début)")
                if false_pauses >= self.cfg.bargein_max_false_pauses:
                    logger.info("🔇 Pause réflexe désactivée pour ce tour "
                                "(fausses alertes répétées) ; la coupure ferme reste active.")
            preroll_frames = max(1, int(0.30 * SR / FRAME))  # 300 ms de contexte avant la parole
            preroll: List[np.ndarray] = []   # glissante : derniers frames avant la parole
            capture = None                   # None = pas de parole ; sinon on accumule TOUT depuis l'onset
            speech_run = 0
            speech_total = 0                 # frames de voix cumulées depuis l'onset (validation des 3 s)
            while not stop_monitor.is_set():
                frame = self.mic.read(timeout=0.2)
                if frame is None or len(frame) < FRAME:
                    continue             # rien (dont micro coupé par ESPACE) → pas de barge-in
                is_speech = self.vad.speech_prob(frame) >= self.cfg.vad_threshold

                if is_speech:
                    if capture is None:
                        capture = list(preroll)   # démarre avec le pré-roll de contexte
                    capture.append(frame)
                    speech_run += 1
                    speech_total += 1
                else:
                    if capture is not None:
                        capture.append(frame)     # garde les micro-pauses dans la capture
                    speech_run = max(0, speech_run - 1)
                    if speech_run == 0:
                        if queue_mode and capture is not None:
                            # Fin de la phrase prononcée pendant le TRAVAIL
                            # silencieux de l'agent : transcription + MISE EN
                            # FILE — elle partira dès la fin de la tâche, sans
                            # tuer les outils/sous-agents en cours.
                            queue_mode = False
                            try:
                                # Diarisé : si une voix partielle s'est jointe à
                                # la file ouverte par une voix active, le message
                                # part avec les deux, chacun identifié.
                                txt = self._transcribe_capture(np.concatenate(capture))
                            except Exception as e:
                                logger.error(f"❌ Transcription du message en file : {e}")
                                txt = ""
                            if txt:
                                if queue_speaker and "[Locuteur" not in txt:
                                    self._last_speaker = queue_speaker
                                self._injected.put(txt)
                                logger.info(f"🕓 Message en attente (partira à la fin "
                                            f"de la tâche) : « {txt} »")
                        capture = None            # fausse alerte → on repart de zéro
                        speech_total = 0          # ... et on remet le cumul de parole à zéro
                        if paused:
                            # L'utilisateur s'est tu sans atteindre le seuil de
                            # coupure : on REJOUE la phrase interrompue du début.
                            cancel_pause("parole trop courte")

                preroll.append(frame)
                if len(preroll) > preroll_frames:
                    preroll.pop(0)

                if speech_run >= self.cfg.bargein_speech_frames and capture is not None:
                    # embedding sur la fin de la capture (assez d'audio pour le gate)
                    win = np.concatenate(capture[-win_frames:] if len(capture) >= win_frames else capture)
                    users = getattr(self.gate, "user_embeddings", {})
                    duel = bool(users) and getattr(self.gate, "tts_embedding", None) is not None
                    speaker = None
                    if duel:
                        # Mode DUEL : à qui ce chunk ressemble-t-il le plus ?
                        # (meilleur interlocuteur connu VS voix de l'Assistant).
                        # Fenêtre élargie (jusqu'à ~3 s) : plus d'audio = embedding
                        # plus stable, et le doute se résout en attendant la suite.
                        big = np.concatenate(capture[-win_frames * 5:])
                        speaker, sim_u = self.gate.best_user(big)
                        score = sim_u - self.gate.similarity_to_tts(big)
                        if abs(score) < self.cfg.bargein_contrast_margin:
                            logger.debug(f"(duel indécis Δ={score:+.2f} → j'attends plus d'audio)")
                            continue          # DOUTE : ni coupure ni reset
                        sim = score
                        is_user = score > 0
                    elif users:
                        # Mode VÉRIFICATION : seule une voix ressemblant à un
                        # interlocuteur connu compte (écho + tiers ignorés).
                        speaker, sim = self.gate.best_user(win)
                        is_user = sim >= self.cfg.user_similarity_min
                    elif self.cfg.aec_hardware:
                        # Écho annulé par la puce -> on se fie à la VAD ; l'embedding
                        # ne veto que si c'est très clairement le TTS.
                        sim = self.gate.similarity_to_tts(win)  # 0.0 si pas de référence
                        is_user = sim < self.cfg.echo_veto_similarity
                    else:
                        # Sans AEC, l'embedding EST le mécanisme anti-écho.
                        sim = self.gate.similarity_to_tts(win)
                        is_user = sim < self.cfg.bargein_similarity_max

                    if is_user and not self.can_interrupt(speaker) and not queue_mode:
                        # Voix partielle SANS invitation : elle ne sollicite
                        # jamais l'agent de sa propre initiative. (Si une voix
                        # active a déjà ouvert la file, elle peut en revanche
                        # s'y joindre — cf. `not queue_mode` ci-dessus.)
                        logger.debug(f"(voix sans droit d'interpeller : {speaker})")
                        capture = None
                        speech_run = 0
                        speech_total = 0
                        queue_mode = False
                        if paused:
                            cancel_pause(f"voix ignorée ({speaker})")
                        continue
                    if is_user:
                        # La pause RÉFLEXE (nerveuse, 0,7 s) ne doit s'engager que
                        # sur une VOIX POSITIVEMENT identifiée (interlocuteur
                        # connu) — pas sur un bruit, pas sur l'écho de synthèse.
                        # Sans voix de référence utilisateur, on s'abstient de la
                        # pause et on garde la coupure ferme sur parole soutenue.
                        # Une partielle admise ici (file déjà ouverte par une
                        # voix active) alimente, mais ne coupe jamais.
                        may_interrupt = self.can_interrupt(speaker)
                        voice_confirmed = bool(users) and may_interrupt
                        # RÉFLEXE : dès bargein_pause_ms de parole, le TTS se tait
                        # (pause réversible). pause_frames == 0 → pause désactivée.
                        # Anti-oscillation : pas de pause pendant le cooldown ni
                        # au-delà du plafond de fausses alertes du tour.
                        if (voice_confirmed and pause_frames > 0 and not paused
                                and self.player.audible
                                and speech_total >= pause_frames
                                and false_pauses < self.cfg.bargein_max_false_pauses
                                and time.monotonic() >= cooldown_until):
                            self.player.pause_playback()
                            paused = True
                            logger.info("⏸️  TTS en pause (parole utilisateur)…")
                        # DÉCISION. Couper = tuer TOUT le tour côté serveur
                        # (génération + outils + sous-agents parallèles) : ça ne
                        # se fait que sur INSISTANCE (bargein_min_speech_ms).
                        # Agent SILENCIEUX (il travaille : outils/réflexion) →
                        # dès bargein_silent_min_ms, la parole est marquée pour
                        # MISE EN FILE : elle partira à la fin de la tâche sans
                        # rien casser ; continuer à parler 3 s = coupure réelle.
                        if speech_total < min_bargein_frames or not may_interrupt:
                            if (not paused and not self.player.audible
                                    and speech_total >= silent_min_frames
                                    and not queue_mode):
                                queue_mode = True
                                queue_speaker = speaker
                                logger.info("🕓 L'agent travaille encore : je note ton "
                                            "message pour la fin de sa tâche (parle 3 s "
                                            "sans t'arrêter pour vraiment l'interrompre).")
                            # Encore trop court pour couper : on accumule.
                            continue
                        secs = speech_total * FRAME / SR
                        etat = "en pause" if paused else ("audible" if self.player.audible else "silencieux")
                        sim_label = ("Δ duel" if duel
                                     else "sim user" if users else "sim TTS")
                        qui = f"{speaker} " if speaker else ""
                        logger.info(f"🙋 Prise de parole {qui}({secs:.1f}s, agent {etat}, {sim_label}={sim:+.2f})")
                        self._last_speaker = speaker
                        bargein_audio.append(np.concatenate(capture))  # parole COMPLÈTE depuis l'onset
                        self.player.interrupt.set()
                        stop_monitor.set()
                        return
                    else:
                        raison = ("écho TTS (duel)" if duel
                                  else "voix non reconnue" if users else "écho TTS")
                        logger.debug(f"({raison} ignorée, sim={sim:+.2f})")
                        capture = None
                        speech_run = 0
                        speech_total = 0
                        queue_mode = False
                        if paused:               # pause posée à tort → reprise
                            cancel_pause(raison)

            # Lecture finie alors que l'utilisateur parlait déjà (interruption
            # < bargein_min_speech_ms, donc TTS non coupé) : on TRANSMET cette
            # parole au lieu de la jeter — sinon le début de sa phrase est perdu
            # et la suite part tronquée à Whisper.
            if capture is not None:
                leftover["frames"] = capture
                leftover["speech"] = speech_total

        mon = threading.Thread(target=monitor, daemon=True)
        mon.start()

        # Pipeline synthèse ↔ lecture : un thread synthétise EN AVANCE pendant que
        # la lecture joue → plus de blanc entre les phrases. File bornée = on ne
        # synthétise pas trop loin devant (barge-in réactif + mémoire bornée).
        audio_q: "queue.Queue" = queue.Queue(maxsize=16)

        def safe_put(item) -> bool:
            while not self.player.interrupt.is_set():
                try:
                    audio_q.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False  # interrompu

        def synth_producer():
            try:
                for sentence in sentences:
                    if self.player.interrupt.is_set():
                        break
                    logger.info(f"🔊 {sentence}")
                    if not safe_put("SENT"):   # marqueur : début de phrase (replay)
                        return
                    for chunk in self.tts.stream(sentence):
                        if not safe_put(chunk):
                            return
            finally:
                try:
                    audio_q.put(None, timeout=0.5)  # sentinelle de fin
                except queue.Full:
                    pass

        producer = threading.Thread(target=synth_producer, daemon=True)
        producer.start()

        finished = self.player.play_queue(audio_q, self.tts.sample_rate)
        interrupted = not finished
        if interrupted and self.llm is not None and hasattr(self.llm, "interrupt"):
            # Coupe la génération serveur au plus tôt (quota + verrou + contexte).
            self.llm.interrupt()
        producer.join(timeout=1.0)

        stop_monitor.set()
        mon.join(timeout=1.0)

        if interrupted and bargein_audio:
            # On continue de capter la suite de la phrase de l'utilisateur
            prefix = np.concatenate(bargein_audio)
            tail = self._capture_tail(prefix=prefix)
            return np.concatenate([prefix] + tail)

        # Fin de lecture naturelle MAIS l'utilisateur avait déjà repris la parole
        # (sans atteindre le seuil de coupure) : on raccorde sa parole déjà captée
        # à la suite, et le tout part en transcription comme un seul énoncé.
        min_frames = int(self.cfg.min_speech_ms / 1000 * SR / FRAME)
        if leftover["frames"] and leftover["speech"] >= min_frames:
            logger.info("🙋 Parole en cours à la fin de la réponse : capture raccordée")
            prefix = np.concatenate(leftover["frames"])
            tail = self._capture_tail(prefix=prefix)
            return np.concatenate([prefix] + tail)
        return None

    def _capture_tail(self, prefix: Optional[np.ndarray] = None) -> List[np.ndarray]:
        """Après un barge-in, capte la suite de la phrase utilisateur.

        Subtilité : après avoir coupé le TTS, l'utilisateur fait souvent une
        pause (le temps de formuler) AVANT de reprendre. On tolère donc une
        pause d'amorçage plus longue (`bargein_tail_patience_ms`) tant que la
        parole n'a pas repris ; une fois qu'il parle, on bascule sur le seuil
        de silence normal pour détecter la vraie fin. Évite de n'envoyer que
        les premiers mots à Whisper pendant que l'utilisateur poursuit.

        `prefix` : audio déjà capté du barge-in (début de la phrase). Il est
        passé au turn-detector pour juger la phrase COMPLÈTE : comme dans
        _listen_utterance, si elle semble inachevée au timer de silence, on
        prolonge l'attente jusqu'à eou_patience_ms.
        """
        self.vad.reset()
        buf: List[np.ndarray] = []
        silence_frames = 0
        speech_frames = 0
        silence_limit = int(self.cfg.silence_ms / 1000 * SR / FRAME)
        patience_limit = int(self.cfg.bargein_tail_patience_ms / 1000 * SR / FRAME)
        eou_limit = int(self.cfg.eou_patience_ms / 1000 * SR / FRAME)
        resumed = False               # True dès que l'utilisateur (re)parle
        eou_checked = False
        eou_extended = False          # EOU a jugé la phrase incomplète
        cached = None                 # (texte, speech_frames à la transcription)
        # Garde-fou ANTI-BLOCAGE uniquement (VAD coincée sur un bruit continu).
        # Doit être largement au-dessus d'un long monologue : à 20 s, il coupait
        # l'utilisateur en pleine phrase toutes les 20 s (tranches envoyées à
        # Claude en boucle + ré-interruptions).
        safety_deadline = time.time() + 120.0
        while time.time() < safety_deadline and not self._stop.is_set():
            frame = self.mic.read(timeout=0.2)
            if frame is None or len(frame) < FRAME:
                continue
            buf.append(frame)
            if self.vad.speech_prob(frame) >= self.cfg.vad_threshold:
                resumed = True
                silence_frames = 0
                speech_frames += 1
                if eou_checked:       # reprise de parole → timers réarmés
                    eou_checked = False
                    eou_extended = False
            else:
                silence_frames += 1
                limit = silence_limit if resumed else patience_limit
                if eou_extended:
                    limit = max(limit, eou_limit)
                if silence_frames >= limit:
                    # Fin de tour sémantique sur la phrase COMPLÈTE (préfixe
                    # du barge-in + suite) — même logique que _listen_utterance.
                    if self.eou is not None and not eou_checked:
                        eou_checked = True
                        parts = ([prefix] if prefix is not None else []) + buf
                        txt = self.stt.transcribe(np.concatenate(parts))
                        cached = (txt, speech_frames)
                        if txt and not self.eou.is_finished(txt, self._last_assistant):
                            eou_extended = True
                            continue
                    break
        else:
            logger.warning("⚠️ Capture close par le garde-fou 120 s (bruit continu ?) — "
                           "la parole en cours part telle quelle.")
        if cached is not None and cached[1] == speech_frames:
            # Rien dit depuis la transcription EOU → réutilisable par l'appelant
            self._prefetched_text = cached[0]
        return buf

    def _tee(self, sentences: Iterator[str], sink: List[str]) -> Iterator[str]:
        """Laisse passer les phrases vers le TTS tout en les collectant (journal)."""
        for s in sentences:
            sink.append(s)
            yield s

    def _speak_plain(self, sentences: Iterator[str]):
        """Synthèse + lecture pipelinée SANS barge-in (mode clavier)."""
        self.player.interrupt.clear()   # play_queue ne le fait plus (cf. docstring)
        audio_q: "queue.Queue" = queue.Queue(maxsize=16)

        def producer():
            try:
                for s in sentences:
                    logger.info(f"🔊 {s}")
                    audio_q.put("SENT")   # marqueur : borne la mémoire de replay
                    for chunk in self.tts.stream(s):
                        audio_q.put(chunk)
            finally:
                audio_q.put(None)

        th = threading.Thread(target=producer, daemon=True)
        th.start()
        self.player.play_queue(audio_q, self.tts.sample_rate)
        th.join(timeout=1.0)

    # ---- Boucle principale ----
    def _start_pause_hotkey(self):
        """Thread de fond : ESPACE coupe / réactive le MICRO (mute).

        Utilise msvcrt (Windows). Ctrl+C est relayé au thread principal pour ne
        pas casser la sortie normale (getch capterait sinon le ^C en silence).
        Le mute ne touche QUE l'entrée micro : la lecture/TTS continue.
        """
        try:
            import msvcrt
        except ImportError:
            logger.info("(toggle clavier micro indisponible hors Windows)")
            return

        def loop():
            import _thread
            while True:
                try:
                    ch = msvcrt.getch()
                except Exception:
                    return
                if ch == b"\x03":                 # Ctrl+C → quitte proprement
                    _thread.interrupt_main()
                    return
                if ch in (b" ", b"p", b"P"):       # ESPACE (ou P) → mute / unmute
                    if self.mic.is_muted():
                        self.mic.unmute()
                        logger.info("🎙️  Micro réactivé.")
                    else:
                        self.mic.mute()
                        logger.info("🔇 Micro coupé (ESPACE pour réactiver).")
                elif ch in (b"f", b"F"):           # F → joindre des fichiers
                    self._pick_and_queue_files()
                elif ch in (b"s", b"S"):           # S → capture plein écran
                    self._capture_screen(region=False)
                elif ch in (b"r", b"R"):           # R → capture d'une région
                    self._capture_screen(region=True)

        threading.Thread(target=loop, daemon=True).start()

    def _pick_files_dialog(self) -> List[str]:
        """Sélecteur de fichiers NATIF Windows (multi-sélection) via PowerShell.

        Subprocess séparé → aucune dépendance tkinter, aucun souci de thread.
        Retourne la liste des chemins choisis (vide si annulé)."""
        import subprocess
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            "$d.Multiselect = $true; "
            "if ($d.ShowDialog() -eq 'OK') { $d.FileNames -join [Environment]::NewLine }"
        )
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                                 capture_output=True, text=True, timeout=300)
            return [p.strip() for p in out.stdout.splitlines() if p.strip()]
        except Exception as e:
            logger.error(f"Sélecteur de fichiers indisponible : {e}")
            return []

    def _pick_and_queue_files(self):
        """Touche F : ouvre le picker (écoute en pause) et met les fichiers en
        attente pour le prochain message. Attachement dispo en mode Copilot."""
        if not hasattr(self.llm, "queue_files"):
            logger.info("📎 Attachement de fichiers : disponible uniquement en mode Copilot.")
            return
        was_muted = self.mic.is_muted()
        self.mic.mute()                            # micro coupé pendant le picker
        logger.info("📎 Sélecteur de fichiers ouvert…")
        paths = self._pick_files_dialog()
        if paths:
            self.llm.queue_files(paths)
            names = ", ".join(Path(p).name for p in paths)
            logger.info(f"📎 {len(paths)} fichier(s) prêt(s) — joints à ton prochain message : {names}")
        else:
            logger.info("📎 Aucun fichier sélectionné.")
        if not was_muted:                          # ne réactive que si ce n'était pas déjà mute
            self.mic.unmute()

    def _announce_downloads(self):
        """Annonce (log + voix) les fichiers que Copilot a produits ce tour."""
        if not hasattr(self.llm, "pop_received_files"):
            return
        files = self.llm.pop_received_files()
        if not files:
            return
        names = ", ".join(Path(f).name for f in files)
        logger.info(f"📥 {len(files)} fichier(s) reçu(s) → copilot_files/out/ : {names}")
        n = len(files)
        msg = (f"J'ai reçu {n} fichier{'s' if n > 1 else ''} de Copilot. "
               f"{'Ils sont' if n > 1 else 'Il est'} dans le dossier des téléchargements.")
        try:
            self.player.play(self.tts.stream(msg), self.tts.sample_rate)
        except Exception as e:
            logger.debug(f"annonce téléchargement ignorée : {e}")

    # ---- Capture d'écran (touches S = plein écran, R = région) ----
    def _run_powershell(self, script: str, sta: bool = False, timeout: int = 90) -> str:
        import subprocess
        cmd = ["powershell", "-NoProfile"]
        if sta:
            cmd.append("-STA")            # requis pour l'accès presse-papier
        cmd += ["-Command", script]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return (r.stdout or "").strip()
        except Exception as e:
            logger.error(f"Capture (PowerShell) : {e}")
            return ""

    def _minimize_console(self):
        try:
            import ctypes
            h = ctypes.windll.kernel32.GetConsoleWindow()
            if h:
                ctypes.windll.user32.ShowWindow(h, 6)   # SW_MINIMIZE
        except Exception:
            pass

    def _restore_console(self):
        try:
            import ctypes
            h = ctypes.windll.kernel32.GetConsoleWindow()
            if h:
                ctypes.windll.user32.ShowWindow(h, 9)   # SW_RESTORE
        except Exception:
            pass

    def _screenshot_fullscreen(self, out: str) -> bool:
        s = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
             "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
             "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
             "$g=[System.Drawing.Graphics]::FromImage($bmp); "
             "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
             f"$bmp.Save('{out}',[System.Drawing.Imaging.ImageFormat]::Png); 'OK'")
        return self._run_powershell(s) == "OK"

    def _screenshot_region(self, out: str) -> bool:
        # Snip natif Windows (ms-screenclip) → l'image arrive dans le presse-papier
        # → on la sauve. On restaure le presse-papier initial après coup.
        s = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
             "[System.Windows.Forms.Clipboard]::Clear(); "
             "Start-Process 'ms-screenclip:'; "
             "$dl=(Get-Date).AddSeconds(60); $img=$null; "
             "while((Get-Date) -lt $dl){ Start-Sleep -Milliseconds 400; "
             "$img=[System.Windows.Forms.Clipboard]::GetImage(); if($img){break} } "
             f"if($img){{ $img.Save('{out}',[System.Drawing.Imaging.ImageFormat]::Png); 'OK' }} "
             "else { 'NONE' }")
        return self._run_powershell(s, sta=True, timeout=75) == "OK"

    def _capture_screen(self, region: bool):
        """Touches S / R : capture l'écran (plein ou région) et JOINT l'image au
        prochain message. Le terminal est minimisé le temps du snip pour ne pas
        apparaître dans la capture. Micro coupé pendant l'opération."""
        if not hasattr(self.llm, "queue_files"):
            logger.info("📷 Capture d'écran : jointe au message → mode Copilot uniquement.")
            return
        screens = ROOT / "copilot_files" / "screens"
        screens.mkdir(parents=True, exist_ok=True)
        out = screens / f"screen_{time.strftime('%Y%m%d-%H%M%S')}.png"
        out_fwd = str(out).replace("\\", "/")     # .NET Save : slashes OK, pas d'échappement
        was_muted = self.mic.is_muted()
        self.mic.mute()
        self._minimize_console()
        time.sleep(0.4)                            # laisse la fenêtre se minimiser
        try:
            if region:
                logger.info("📷 Sélectionne une région à l'écran (outil Capture Windows)…")
                ok = self._screenshot_region(out_fwd)
            else:
                ok = self._screenshot_fullscreen(out_fwd)
        finally:
            self._restore_console()
            if not was_muted:
                self.mic.unmute()
        if ok and out.exists():
            self.llm.queue_files([str(out)])
            logger.info(f"📷 Capture enregistrée ({out.name}) — jointe à ton prochain message.")
        else:
            logger.info("📷 Capture annulée ou échouée (rien joint).")

    # Annonce « voix synthétique » — exigence de transparence IA, mais on la
    # rend chaleureuse et variée (une tirée au hasard à chaque démarrage) pour
    # ne pas être rébarbatif. Chaque variante DIT clairement que la voix est
    # générée par une IA / de synthèse (aspect réglementaire préservé).
    VOICE_DISCLAIMER_VARIANTS = [
        "Petite info avant de commencer : la voix que vous entendez est générée par une intelligence artificielle.",
        "Coucou ! En toute transparence, ma voix est une voix de synthèse, produite par une IA.",
        "Pour info, et parce que la transparence c'est important : cette voix est générée par une intelligence artificielle.",
        "Un petit mot avant de démarrer : je suis un assistant, et la voix que vous entendez est synthétique.",
        "Bonjour ! Je vous préviens gentiment : ma voix n'est pas humaine, elle est créée par une IA.",
        "Juste pour être clair : la voix qui vous répond est une voix artificielle, générée par une IA.",
        "En toute honnêteté, ce que vous entendez, c'est une voix de synthèse produite par une intelligence artificielle.",
        "Avant tout : cette voix est générée par une IA. Voilà, c'est dit, on peut y aller !",
        "Petit rappel amical : je parle avec une voix synthétique, façonnée par une intelligence artificielle.",
        "Transparence oblige : la voix que vous entendez sort d'une intelligence artificielle, pas d'un humain.",
        "Salut ! Ma voix ? Cent pour cent synthétique, générée par une IA. Ravi de vous aider quand même.",
        "Pour que ce soit limpide dès le départ : vous discutez avec un assistant à la voix générée par IA.",
        "Un mot de transparence : cette voix est artificielle, produite par une intelligence artificielle.",
        "Bonjour ! Sachez-le : la voix que vous écoutez est une voix de synthèse, née d'une IA.",
        "Info importante et amicale : je m'exprime avec une voix générée par une intelligence artificielle.",
        "Avant qu'on commence : oui, cette voix est artificielle. Elle est générée par une IA.",
        "Petite précision sympathique : ma voix est synthétique, entièrement produite par une intelligence artificielle.",
        "En guise d'introduction : la voix que vous entendez est générée par une IA. Bienvenue !",
        "Histoire d'être franc dès le début : cette voix n'est pas réelle, elle est créée par une intelligence artificielle.",
        "Coucou et bienvenue ! Ma voix est une voix de synthèse, générée par une IA.",
        "Pour jouer cartes sur table : ce que vous entendez est une voix artificielle, produite par une IA.",
        "Petit avertissement tout doux : je parle grâce à une voix synthétique générée par une intelligence artificielle.",
        "Bonjour à vous ! Précision d'usage : ma voix est générée par une intelligence artificielle.",
        "Soyons transparents : la voix qui vous accompagne est synthétique, façonnée par une IA.",
        "Avant de plonger dans le vif du sujet : cette voix est générée par une IA, pas par un humain.",
        "Juste un petit mot : la voix que vous entendez est artificielle, produite par une intelligence artificielle.",
        "En toute simplicité et transparence : je m'exprime avec une voix de synthèse générée par IA.",
        "Salut ! Autant vous le dire tout de suite : ma voix est générée par une intelligence artificielle.",
        "Pour info avant de démarrer : vous entendez une voix synthétique, créée par une IA.",
        "Un dernier point avant de commencer : cette voix est générée par une intelligence artificielle. Et maintenant, à vous !",
    ]

    def _voice_disclaimer(self):
        """Transparence IA : la voix de sortie est synthétique.

        Avertissement TEXTE toujours affiché ; annonce VOCALE (1×) si
        announce_synthetic_voice (défaut True, coupable via --no-voice-announce).
        L'annonce vocale est tirée au hasard parmi VOICE_DISCLAIMER_VARIANTS.
        """
        import random
        if self.tts is None:      # transcription seule : aucune voix produite
            return
        print("\n" + "─" * 56)
        print("🔊  VOIX SYNTHÉTIQUE")
        print("   La voix de sortie de cet outil est générée par une IA.")
        print("   Les interlocuteurs doivent en être informés.")
        print("─" * 56 + "\n")
        if self.cfg.announce_synthetic_voice:
            try:
                phrase = random.choice(self.VOICE_DISCLAIMER_VARIANTS)
                self.player.play(self.tts.stream(phrase), self.tts.sample_rate)
            except Exception as e:
                logger.debug(f"annonce vocale synthétique ignorée : {e}")

    def _print_controls(self):
        """Affiche les contrôles clavier au démarrage."""
        lines = [
            "",
            "─" * 56,
            "⌨️   CONTRÔLES CLAVIER",
            "   ESPACE : couper / reprendre l'écoute du micro",
        ]
        if self.cfg.llm_backend == "copilot":
            lines.append("   F      : joindre des fichiers au prochain message")
            lines.append("   S      : capture PLEIN ÉCRAN → jointe au prochain message")
            lines.append("   R      : capture d'une RÉGION → jointe au prochain message")
        lines += ["   Ctrl+C : quitter", "─" * 56, ""]
        print("\n".join(lines))

    def run(self):
        if self.cfg.text_input:
            return self._run_text()

        self.mic.start()
        self._start_pause_hotkey()
        self._voice_disclaimer()
        self._print_controls()
        logger.info("🟢 Agent prêt. Parle (Ctrl+C pour quitter).")
        pending_audio: Optional[np.ndarray] = None
        pending_prefix = ""   # message envoyé mais resté SANS réponse audible
        try:
            while not self._stop.is_set():
                # Pas de gate ici : ESPACE coupe le MICRO (mute), donc l'écoute
                # attend simplement des frames qui n'arrivent pas. Le reste de la
                # chaîne (envoi, TTS) n'est jamais bloqué.
                # 1) LISTENING + 2) THINKING (transcription)
                if pending_audio is not None:
                    # Audio de barge-in déjà capturé → transcription DIARISÉE
                    # (réutilisée si l'EOU de _capture_tail l'a déjà faite).
                    if self._prefetched_text is not None:
                        text = self._prefetched_text
                    else:
                        text = self._transcribe_capture(pending_audio)
                    pending_audio = None
                elif self.cfg.streaming_stt:
                    # Transcription incrémentale PENDANT la prise de parole.
                    text = self._listen_streaming()
                else:
                    audio = self._listen_utterance()
                    if audio is None:
                        text = None
                    elif self._prefetched_text is not None:
                        text = self._prefetched_text   # déjà transcrit par l'EOU
                    else:
                        text = self.stt.transcribe(audio)
                if pending_prefix:
                    # Claude avait été interrompu SANS avoir rien dit : ce qu'on
                    # vient d'entendre est la SUITE du même message → on rassemble
                    # au lieu d'empiler des fragments qui l'interrompent en boucle.
                    text = (pending_prefix + " " + (text or "")).strip()
                    pending_prefix = ""
                    logger.info("🧩 Message rassemblé avec le fragment précédent")
                if self._stop.is_set():
                    break                      # arrêt demandé pendant la capture
                if not text:
                    continue
                # Garde-fou : une voix hors carnet ne doit JAMAIS atteindre le
                # LLM, quel que soit le chemin emprunté par la capture.
                if self._last_speaker and self._last_speaker not in self.speaker_names:
                    logger.warning(f"🙉 Message écarté : « {self._last_speaker} » "
                                   f"n'est pas au carnet.")
                    self._last_speaker = None
                    continue
                if (len(self.speaker_names) > 1 and self._last_speaker
                        and not self._text_has_speakers
                        and "[Locuteur" not in text):
                    # Plusieurs interlocuteurs : Claude doit savoir QUI parle.
                    # (Si la diarisation a déjà intercalé les locuteurs dans le
                    # texte, on ne rajoute évidemment pas un préfixe global.)
                    text = f"[Locuteur : {self._last_speaker}] {text}"
                    self._last_speaker = None
                # Mode TRANSCRIPTION SEULE : on note, on journalise, on repart
                # écouter — aucun cerveau à solliciter.
                if self.llm is None:
                    logger.info(f"📝 {text}")
                    if self.conv_log:
                        self.conv_log.add_turn(text, "")
                    continue
                # Pré-traitement par le micro-LLM : il peut joindre le
                # presse-papier, réécrire la demande, ou y répondre seul.
                prepare = self._avant_prompt(text)
                if prepare is None:
                    continue                 # traité localement, tour terminé
                text = prepare
                # (pas de log ici : ClaudeLLM.stream loggue déjà ce qui part à Claude)
                self.player.play_earcon("send")        # 🔼 requête envoyée

                # 3) SPEAKING (+ barge-in) — ou affichage seul si sortie audio coupée
                said: List[str] = []
                gen = self._tee(self.llm.stream(text), said)
                if self.cfg.tts_silent:
                    for s in gen:                 # réunion / notes : texte à l'écran, pas de voix
                        logger.info(f"🗒️  {s}")
                    pending_audio = None
                else:
                    pending_audio = self._speak_with_bargein(gen)
                if said:
                    # Contexte du turn-detector : le dernier tour assistant.
                    self._last_assistant = " ".join(said)[-300:]
                if self.conv_log:
                    self.conv_log.add_turn(text, " ".join(said))
                # Post-traitement : redescendre une commande ou un extrait de
                # code vers le presse-papier, annoter, ou ne rien faire.
                self._apres_reponse(text, " ".join(said))
                if pending_audio is not None and not said:
                    # Interrompu avant la MOINDRE phrase audible : l'utilisateur
                    # poursuivait son message — le tour reste ouvert, son texte
                    # sera fusionné avec la suite au prochain passage.
                    pending_prefix = text
                if pending_audio is None:              # réponse lue jusqu'au bout
                    self._announce_downloads()         # 📥 fichiers produits par Copilot
                    self.player.play_earcon("done")    # 🔽 à toi de parler
                    self.mic.flush()                   # éviter de capter l'écho du bip
                # si barge-in, pending_audio repart directement en transcription

        except KeyboardInterrupt:
            logger.info("\n👋 Arrêt.")
        finally:
            self._stop.set()
            try:
                self.mic.stop()
            except Exception as e:
                logger.debug(f"arrêt du micro : {e}")
            self._close_llm()
            logger.info("⏹️  Session arrêtée — modèles déchargés à la fermeture.")

    def _close_llm(self):
        """Ferme les DEUX cerveaux — l'un peut tenir une ressource (Edge), et
        des poids llama.cpp restent chargés tant qu'un emprunteur ne les a pas
        rendus (cf. LlamaPool)."""
        # La bibliothèque ferme TOUS les micro-modèles ; `helper` n'en est
        # qu'un, et le fermer seul laisserait les autres chargés.
        for cerveau in (self.llm, getattr(self, "biblio", None)):
            if cerveau is not None and hasattr(cerveau, "close"):
                try:
                    cerveau.close()
                except Exception as e:
                    logger.debug(f"fermeture LLM ignorée : {e}")

    # ---- Boucle clavier (--keyboard) ----
    def _run_text(self):
        self._voice_disclaimer()   # la sortie reste vocalisée (TTS) même au clavier
        logger.info("🟢 Agent prêt (clavier). Tape ta requête puis Entrée (Ctrl+C pour quitter).")
        try:
            while True:
                try:
                    text = input("\n🗣️  > ").strip()
                except EOFError:
                    break
                if not text:
                    continue
                self.player.play_earcon("send")
                said: List[str] = []
                self._speak_plain(self._tee(self.llm.stream(text), said))
                if self.conv_log:
                    self.conv_log.add_turn(text, " ".join(said))
                self.player.play_earcon("done")
        except KeyboardInterrupt:
            logger.info("\n👋 Arrêt.")
        finally:
            self._close_llm()


# ----------------------------------------------------------------------------
# Modes de test / utilitaires
# ----------------------------------------------------------------------------
def list_devices():
    import sounddevice as sd
    print(sd.query_devices())


def test_tts(cfg: Config, text: str):
    import soundfile as sf
    import torch
    device = cfg.device or ("cuda" if torch.cuda.is_available() else "cpu")
    tts = build_tts(cfg, device)
    sr = tts.sample_rate
    logger.info(f"Synthèse : « {text} »")

    t0 = time.time()
    chunks = list(tts.stream(text))
    audio = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    dur = len(audio) / sr
    rtf = (time.time() - t0) / dur if dur else float("inf")

    out_wav = str(ROOT / "test_tts_output.wav")
    sf.write(out_wav, audio, sr)
    logger.info(f"✅ Audio : {out_wav}  ({dur:.1f}s, RTF={rtf:.2f} -> {'fluide' if rtf < 1 else 'plus lent que le temps réel'})")

    # Tentative de lecture directe (peut échouer selon le périphérique Windows)
    try:
        import sounddevice as sd
        sd.play(audio, sr, device=cfg.output_device)
        sd.wait()
    except Exception as e:
        logger.warning(f"Lecture directe impossible ({e}). Ouvre le fichier WAV à la main.")


def test_mic(cfg: Config):
    """VAD + transcription seuls : parle, on transcrit chaque phrase."""
    import torch
    device = cfg.device or ("cuda" if torch.cuda.is_available() else "cpu")
    mic = MicStream(cfg)
    vad = SileroVAD(cfg.mic_gate_db)
    stt = WhisperSTT(cfg, device)
    mic.start()
    logger.info("🟢 Parle (Ctrl+C pour quitter)…")

    agent = object.__new__(VoiceAgent)  # accès à _listen_utterance sans tout charger
    agent.cfg, agent.mic, agent.vad, agent.stt = cfg, mic, vad, stt
    agent.eou = None            # pas de turn-detector en mode test
    agent.gate = None           # pas de SpeakerGate en mode test
    agent._last_assistant = ""
    agent._last_speaker = None
    try:
        while True:
            audio = VoiceAgent._listen_utterance(agent)
            if audio is None:
                continue
            print("📝", stt.transcribe(audio))
    except KeyboardInterrupt:
        pass
    finally:
        mic.stop()


def calibrate_echo(cfg: Config):
    """Auto-calibration du filtrage écho (mode `calibrate`).

    Les seuils par défaut sont des estimations : l'écho RÉEL capté par ton
    micro est coloré par les haut-parleurs, la pièce et le micro lui-même, donc
    sa similarité à l'empreinte du TTS varie selon TA chaîne audio. On mesure :

      1. ÉCHO : le TTS parle sur les haut-parleurs pendant qu'on enregistre le
         micro → l'écho RÉEL, tel qu'il faudra le reconnaître à l'exécution.
      2. VOIX : tu lis le même texte → TA voix dans les mêmes conditions.

    L'analyse essaie d'abord le DUEL (ta voix vs écho réel — empreintes écrites
    dans voices_dir : Assistant.wav + <Prénom>.wav), puis les référentiels
    simples. Seuils avec marges asymétriques (anti auto-interruption) écrits
    dans voice_agent.config.json — chargé automatiquement aux prochains runs.
    """
    import statistics
    import torch
    device = cfg.device or ("cuda" if torch.cuda.is_available() else "cpu")

    gate = SpeakerGate(cfg, device)
    if not gate.available:
        raise SystemExit("Embedding pyannote indisponible : calibration impossible.")
    vad = SileroVAD(cfg.mic_gate_db)
    tts = build_tts(cfg, device)
    player = Player(cfg)

    # Voix PROPRE du TTS — candidat référentiel n°1 (cf. analyse : le n°2 sera
    # l'écho RÉEL capté au micro, souvent meilleur car c'est LUI qu'il faudra
    # reconnaître à l'exécution).
    logger.info("📼 Synthèse de l'échantillon de voix TTS…")
    ref_text = ("Bonjour. Ceci est un échantillon de référence vocale. "
                "Je parle quelques secondes pour capturer mon empreinte sonore.")
    ref_chunks = list(tts.stream(ref_text))
    ref_audio = np.concatenate(ref_chunks).astype(np.float32)
    import librosa
    ref_clean16 = librosa.resample(ref_audio, orig_sr=tts.sample_rate, target_sr=SR)

    def voiced_windows(frames: List[np.ndarray]) -> List[np.ndarray]:
        """Fenêtres VOISÉES glissantes — les MÊMES pour toutes les mesures."""
        win = max(1, int(cfg.bargein_window_ms / 1000 * SR / FRAME))
        out, seg = [], []
        vad.reset()
        for f in frames:
            if vad.speech_prob(f) >= cfg.vad_threshold:
                seg.append(f)
                if len(seg) >= win:
                    out.append(np.concatenate(seg[-win:]))
            else:
                seg = []
        return out

    def voiced_sims(frames: List[np.ndarray],
                    sim_fn: Callable[[np.ndarray], float]) -> List[float]:
        """Similarités des fenêtres voisées selon sim_fn (0.0 = fenêtre invalide)."""
        return [s for s in (sim_fn(w) for w in voiced_windows(frames)) if s != 0.0]

    def voiced_audio(frames: List[np.ndarray]) -> np.ndarray:
        """Concatène uniquement les frames voisées (pour une empreinte propre)."""
        vad.reset()
        kept = [f for f in frames if vad.speech_prob(f) >= cfg.vad_threshold]
        return np.concatenate(kept) if kept else np.zeros(0, np.float32)

    mic = MicStream(cfg)
    mic.start()

    def record_during(action: Callable[[], None], tail_s: float = 0.4) -> List[np.ndarray]:
        """Enregistre le micro pendant l'exécution de `action` (+ une traîne)."""
        frames: List[np.ndarray] = []
        stop = threading.Event()

        def collect():
            while not stop.is_set():
                f = mic.read(timeout=0.2)
                if f is not None and len(f) == FRAME:
                    frames.append(f)

        th = threading.Thread(target=collect, daemon=True)
        mic.flush()
        th.start()
        action()
        time.sleep(tail_s)
        stop.set()
        th.join(timeout=1.0)
        return frames

    # Textes PHONÉTIQUEMENT RICHES : voyelles orales/nasales, fricatives,
    # plosives, chuintantes… L'embedding doit voir la voix sous tous ses
    # angles, sinon le seuil est calé sur un sous-ensemble de sons trompeur.
    PHONETIC_TEXT = (
        "Portez ce vieux whisky au juge blond qui fume sa pipe. "
        "Voix ambiguë d'un cœur qui, au zéphyr, préfère les jattes de kiwis. "
        "Un bon vin blanc rend champêtre un déjeuner chantant. "
        "Les chaussettes de l'archiduchesse sont-elles sèches, archi-sèches ? "
        "Cinq gros rats grillent dans la grosse graisse grasse."
    )
    # Marges ASYMÉTRIQUES : l'auto-interruption (écho — y compris sa traîne de
    # réverbération, moins similaire au TTS — pris pour l'utilisateur) est
    # inacceptable ; un barge-in raté se rattrape en insistant. On colle donc
    # le seuil à la voix utilisateur et on réserve une GRANDE marge à l'écho.
    MARGIN_USER = 0.05   # au-dessus du p95 de ta voix (rater = bénin)
    MARGIN_ECHO = 0.15   # sous le p5 de l'écho (traîne de réverb = critique)
    MIN_WINDOWS = 8      # fenêtres minimales pour une mesure représentative

    try:
        # --- Phase 1 : écho réel -------------------------------------------
        print("\n🔊 PHASE 1/2 — Mesure de l'ÉCHO : le TTS va parler sur tes")
        print("   haut-parleurs (texte phonétiquement riche). NE PARLE PAS.")
        input("   → ENTRÉE pour lancer… ")
        echo_frames = record_during(
            lambda: player.play(iter(tts.stream(PHONETIC_TEXT)), tts.sample_rate))

        # --- Phase 2 : ta voix ----------------------------------------------
        print("\n🎙️  PHASE 2/2 — Mesure de TA VOIX : lis À VOIX HAUTE le texte")
        print("   ci-dessous (mêmes sons que la phase 1, la comparaison est équitable) :")
        print(f"\n   « {PHONETIC_TEXT} »\n")
        input("   → ENTRÉE puis lis le texte… ")
        n_frames = int(16.0 * SR / FRAME)
        user_frames = record_during(lambda: time.sleep(n_frames * FRAME / SR))
    finally:
        mic.stop()

    # --- Analyse : quel RÉFÉRENTIEL sépare le mieux ? ----------------------
    # L'empreinte à laquelle on compare peut être (1) la voix PROPRE de la
    # synthèse ou (2) l'ÉCHO RÉEL capté au micro (coloré par haut-parleurs +
    # pièce + micro) — or c'est LUI qu'il faut reconnaître à l'exécution. On
    # évalue les deux et on garde celui qui écarte le plus ta voix de l'écho.
    def quantile(vals: List[float], q: float) -> float:
        """Borne robuste : ignore les fenêtres aberrantes (bruit ponctuel)."""
        s = sorted(vals)
        return s[min(len(s) - 1, max(0, int(q * (len(s) - 1))))]

    def norm_emb(audio: np.ndarray):
        e = gate._embed(audio)
        return None if e is None else e / (np.linalg.norm(e) + 1e-8)

    def sim_to(ref_emb):
        def fn(win: np.ndarray) -> float:
            e = norm_emb(win)
            return 0.0 if e is None else float(np.dot(e, ref_emb))
        return fn

    def write_config(values: dict):
        cfg_path = ROOT / "voice_agent.config.json"
        import json
        data = {}
        if cfg_path.exists():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                logger.warning(f"{cfg_path.name} illisible : il sera réécrit.")
        data.update(values)
        cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        print(f"💾 Écrit dans {cfg_path.name} (chargé automatiquement au prochain run).")

    ea = voiced_audio(echo_frames)          # écho réel capté (déjà à 16 kHz)
    if len(ea) < SR:                         # < 1 s de voisé : rien à filtrer
        print("\n📊 Écho : quasi rien de voisé capté → l'écho est inaudible au micro.")
        print("✅ Recommandation : casque ou écho négligeable — le SpeakerGate est")
        print("   superflu, lance avec --no-speaker-gate (barge-in VAD seule).")
        return

    ua = voiced_audio(user_frames)
    if len(ua) < SR:
        raise SystemExit("❌ Pas assez de voix nette en phase 2 pour une empreinte — relance.")

    # --- Essai n°1 : DUEL d'empreintes (le plus robuste) --------------------
    # Ta voix VS l'écho réel : chaque fenêtre reçoit Δ = sim(toi) − sim(écho)
    # et est attribuée à la voix la plus PROCHE (pas de seuil absolu — la
    # dégradation du canal affecte les deux similarités, Δ reste discriminant).
    # Zone de doute |Δ| < marge → au run, on attend plus d'audio.
    print()
    uemb, eemb = norm_emb(ua), norm_emb(ea)
    if uemb is not None and eemb is not None:
        def duel_scores(frames: List[np.ndarray]) -> List[float]:
            out = []
            for w in voiced_windows(frames):
                e = norm_emb(w)
                if e is not None:
                    out.append(float(np.dot(e, uemb) - np.dot(e, eemb)))
            return out

        d_user, d_echo = duel_scores(user_frames), duel_scores(echo_frames)
        if d_user and d_echo:
            u_lo, e_hi = quantile(d_user, 0.05), quantile(d_echo, 0.95)
            print(f"📊 Duel (Δ = toi − écho) : ta voix p5 {u_lo:+.2f} | "
                  f"écho p95 {e_hi:+.2f} | écart {(u_lo - e_hi):+.2f}")
            # Marge de doute m : ta voix doit rester au-dessus (Δ ≥ m, slack
            # MARGIN_USER) et l'écho ENTIÈREMENT sous −m (slack MARGIN_ECHO,
            # anti auto-interruption). Plafonnée : trop de doute = léthargie.
            m = round(min(u_lo - MARGIN_USER, -e_hi - MARGIN_ECHO, 0.30), 3)
            if m >= 0.03:
                import soundfile as sf
                vdir = Path(cfg.voices_dir)
                vdir.mkdir(parents=True, exist_ok=True)
                # L'ÉCHO RÉEL remplace la synthèse propre comme empreinte de
                # l'Assistant : c'est lui qu'il faudra reconnaître au run.
                echo_p = vdir / "Assistant.wav"
                sf.write(str(echo_p), ea, SR)
                who = input("   Prénom pour TON empreinte (défaut : Utilisateur) : ").strip() \
                    or "Utilisateur"
                user_p = vdir / f"{who}.wav"
                sf.write(str(user_p), ua, SR)
                print(f"\n✅ Mode DUEL calibré : bargein_contrast_margin = {m}")
                print(f"   écho ≤ {e_hi:+.2f}   [zone de doute ±{m}]   {u_lo:+.2f} ≤ ta voix")
                print(f"📼 Empreintes dans {vdir} : {user_p.name} + {echo_p.name}")
                write_config({"bargein_contrast_margin": m})
                return
            print("   → duel trop juste, essai des référentiels simples…")

    best = None
    for name, ref_wav in [("synthèse propre", ref_clean16), ("écho réel capté", ea)]:
        remb = norm_emb(ref_wav)
        if remb is None:
            continue
        se = voiced_sims(echo_frames, sim_to(remb))
        su = voiced_sims(user_frames, sim_to(remb))
        if not su:
            raise SystemExit("❌ Aucune parole détectée en phase 2 : vérifie le micro et relance.")
        # Bornes robustes (5e/95e centile) : une fenêtre polluée ne fausse pas tout.
        e_lo, u_hi = quantile(se, 0.05), quantile(su, 0.95)
        cand = dict(name=name, ref=ref_wav, gap=e_lo - u_hi, e_lo=e_lo, u_hi=u_hi,
                    e_med=statistics.median(se), n_e=len(se), n_u=len(su))
        print(f"📊 Référentiel « {name} » : ta voix p95 {u_hi:.2f} | écho p5 {e_lo:.2f} "
              f"(méd {cand['e_med']:.2f}) | écart {cand['gap']:+.2f}")
        if best is None or cand["gap"] > best["gap"]:
            best = cand

    if best["n_u"] < MIN_WINDOWS:
        print(f"⚠️  Seulement {best['n_u']} fenêtres de TA voix (< {MIN_WINDOWS}) : "
              f"lis le texte en entier et relance si besoin.")
    if best["n_e"] < MIN_WINDOWS:
        print(f"⚠️  Seulement {best['n_e']} fenêtres d'écho (< {MIN_WINDOWS}) : monte un "
              f"peu le volume des haut-parleurs et relance pour une mesure plus solide.")

    # Séparation exigée : la somme des deux marges. Un écart plus faible =
    # mesures qui se touchent au premier bruit près → pas fiable.
    if best["gap"] >= MARGIN_USER + MARGIN_ECHO:
        # Seuil collé à ta voix : p95 + petite marge, JAMAIS plus haut que
        # écho_p5 − MARGIN_ECHO. Interrompre devient légèrement plus difficile
        # (une fenêtre atypique de ta voix peut rater → tu insistes une
        # seconde), mais l'écho — traîne de réverbération comprise — reste
        # loin AU-DESSUS du seuil : l'agent ne s'auto-interrompt plus.
        proposed = round(min(max(best["u_hi"] + MARGIN_USER, 0.20),
                             best["e_lo"] - MARGIN_ECHO, 0.90), 3)
        veto = round(max(best["e_med"] - 0.05, proposed), 3)  # veto écho (--hw-aec)
        # Le wav du référentiel GAGNANT devient l'empreinte Assistant.wav du
        # répertoire de voix : on compare à l'exécution exactement à ce qui a
        # servi au calibrage — plus de décalage synthèse propre / écho dégradé.
        import soundfile as sf
        vdir = Path(cfg.voices_dir)
        vdir.mkdir(parents=True, exist_ok=True)
        echo_ref_path = vdir / "Assistant.wav"
        sf.write(str(echo_ref_path), best["ref"], SR)
        print(f"\n✅ Référentiel retenu : « {best['name']} » — bargein_similarity_max = {proposed}")
        print(f"   ta voix ≤ {best['u_hi']:.2f}  ←{(proposed - best['u_hi']):.2f}→  {proposed}"
              f"  ←{(best['e_lo'] - proposed):.2f}→  {best['e_lo']:.2f} ≤ écho")
        print(f"📼 Empreinte Assistant du run : {echo_ref_path}")
        write_config({"bargein_similarity_max": proposed,
                      "echo_veto_similarity": veto})
        return

    # Aucun référentiel ne sépare : la signature vocale ne peut pas trancher
    # dans cette chaîne audio. Solutions restantes hors-embedding.
    print(f"\n❌ Aucun référentiel ne sépare assez (meilleur écart : {best['gap']:+.2f}, "
          f"requis : {MARGIN_USER + MARGIN_ECHO:.2f}).")
    print("   Reste : casque (--no-speaker-gate), micro à AEC matérielle (--hw-aec),")
    print("   ou (à terme) la soustraction d'écho logicielle.")


def migrate_config(data: dict) -> dict:
    """Met à jour une config écrite avant la séparation des deux cerveaux.

    Les réglages du cerveau vocal servi localement s'appelaient « local_* »,
    nom désormais réservé au LLM SPÉCIALISÉ — les deux se configurent
    séparément et ne peuvent plus partager leurs clés. Le backend « local »,
    qui laissait l'URL décider du transport, est également explicité.
    Sans conversion, une config existante partirait avec les valeurs par
    défaut sans rien dire : on renomme donc en place, et on le signale.
    """
    # « local_n_ctx » existe toujours, mais désigne désormais le LLM
    # spécialisé : dans une config ANCIENNE il valait pour le cerveau vocal,
    # d'où son renommage ici (et pas ailleurs).
    RENOMMES = {"local_model_path": "llm_model_path",
                "local_n_ctx": "llm_n_ctx",
                "local_max_tokens": "llm_max_tokens",
                "local_temperature": "llm_temperature",
                "local_threads": "llm_threads"}
    data = dict(data)
    faits = []
    for ancien, neuf in RENOMMES.items():
        if ancien not in data:
            continue
        # Retiré dans tous les cas : sinon la clé obsolète survit à chaque
        # sauvegarde et fait bruire l'avertissement « clés inconnues ».
        valeur = data.pop(ancien)
        if neuf not in data:
            data[neuf] = valeur
            faits.append(f"{ancien} → {neuf}")
    # « local_api_base » était partagé par les deux rôles : il appartient
    # maintenant au LLM spécialisé, donc on ne le déplace QUE si le cerveau
    # vocal était bien celui qui s'en servait.
    if data.get("llm_backend") == "local":
        url = data.pop("local_api_base", None)
        data["llm_backend"] = "openai" if url else "llamacpp"
        if url:
            data.setdefault("llm_api_base", url)
            data.setdefault("llm_api_model", data.pop("local_api_model", "local"))
        faits.append(f"llm_backend « local » → « {data['llm_backend']} »")
    if faits:
        logger.info("⚙️  Config migrée : " + " ; ".join(faits))
    return data


def _load_config_file(path: Optional[str]) -> dict:
    """Charge un fichier JSON de config → dict de champs Config valides.

    - `path` explicite (--config) : erreur si absent/illisible.
    - sinon : on tente `voice_agent.config.json` à la racine (silencieux s'il
      n'existe pas). Les clés inconnues sont ignorées avec un avertissement.
    """
    from dataclasses import fields
    if path:
        cfg_path = Path(path)
        if not cfg_path.exists():
            raise SystemExit(f"--config : fichier introuvable : {cfg_path}")
    else:
        cfg_path = ROOT / "voice_agent.config.json"
        if not cfg_path.exists():
            return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise SystemExit(f"--config : JSON illisible ({cfg_path}) : {e}")
    if not isinstance(data, dict):
        raise SystemExit(f"--config : le JSON doit être un objet {{clé: valeur}} ({cfg_path}).")
    data = migrate_config(data)
    valid = {f.name for f in fields(Config)}
    clean, unknown = {}, []
    for k, v in data.items():
        if k in valid:
            clean[k] = v
        else:
            unknown.append(k)
    if unknown:
        logger.warning(f"⚙️  Clés de config inconnues ignorées : {', '.join(unknown)}")
    if clean:
        logger.info(f"⚙️  Config chargée : {cfg_path} ({len(clean)} paramètre(s))")
    return clean


def main():
    p = argparse.ArgumentParser(description="Agent vocal full-duplex (prototype)")
    p.add_argument("mode", nargs="?", default="run",
                   choices=["run", "test-tts", "test-mic", "calibrate"],
                   help="run (défaut) ; test-tts ; test-mic ; calibrate = mesure "
                        "l'écho RÉEL et ta voix, puis écrit les seuils du filtrage "
                        "écho dans voice_agent.config.json")
    p.add_argument("--config",
                   help="Fichier JSON de configuration (défaut : voice_agent.config.json "
                        "s'il existe). Les arguments CLI surchargent ses valeurs.")
    p.add_argument("--list-devices", action="store_true",
                   help="Liste les périphériques audio et quitte")
    p.add_argument("--speaker-ref",
                   help="WAV de la voix à CLONER (XTTS uniquement).")
    p.add_argument("--voices-dir",
                   help="Répertoire des voix de référence (défaut : voices/). Contient "
                        "Assistant.wav (voix de synthèse, auto-générée) et un "
                        "<Prénom>.wav PAR interlocuteur (Gauthier.wav, Lucas.wav…). "
                        "Dossier absent/vide → création + enregistrement guidé au micro.")
    p.add_argument("--add-user", action="append", metavar="PRÉNOM",
                   help="Enregistre au démarrage la voix d'un NOUVEL interlocuteur "
                        "dans voices_dir (répétable : --add-user Gauthier --add-user Lucas).")
    p.add_argument("--auto-detect-users", action="store_true",
                   help="Une voix inconnue (ni Assistant, ni interlocuteur connu) est "
                        "enrôlée automatiquement comme « InvitéN » et identifiée ensuite.")
    p.add_argument("--user-similarity-min", type=float,
                   help="Seuil de similarité [0..1] du mode vérification (défaut 0.45 ; "
                        "baisse si tes barge-ins sont ignorés, monte si d'autres voix passent)")
    p.add_argument("--text", default="Bonjour, ceci est un test de synthèse vocale.")
    p.add_argument("--device", choices=["cuda", "cpu"])
    p.add_argument("--input-device", type=int)
    p.add_argument("--output-device", type=int)
    p.add_argument("--no-cues", action="store_true",
                   help="Désactiver les bips de transition (requête envoyée / réponse finie)")
    p.add_argument("--no-voice-announce", action="store_true",
                   help="Ne PAS prononcer l'annonce « voix synthétique » au démarrage "
                        "(l'avertissement TEXTE reste toujours affiché).")
    p.add_argument("--silence-ms", type=int,
                   help="Silence (ms) avant de considérer ta phrase finie (défaut 900 ; monte si ça te coupe)")
    p.add_argument("--vad-threshold", type=float,
                   help="Seuil VAD 0..1 (défaut 0.5 ; monte un peu si bruit de fond)")
    p.add_argument("--no-turn-detector", action="store_true",
                   help="Désactive la fin de tour sémantique (models/run-detector) : "
                        "clôture au silence seul (silence_ms).")
    p.add_argument("--eou-threshold", type=float,
                   help="Seuil p(fin de tour) du turn-detector (défaut 0.01 ; en dessous, "
                        "la phrase est jugée incomplète et l'attente est prolongée)")
    p.add_argument("--eou-patience-ms", type=int,
                   help="Attente max (ms) quand la phrase semble incomplète (défaut 2500)")
    p.add_argument("--bargein-pause-ms", type=int,
                   help="Parole (ms) déclenchant la PAUSE réflexe du TTS (défaut 700 ; "
                        "réversible : la phrase est rejouée si tu n'insistes pas ; "
                        "0 = pause réflexe désactivée)")
    p.add_argument("--bargein-silent-min-ms", type=int,
                   help="Parole (ms) pour couper quand l'agent est SILENCIEUX (pause "
                        "outils/réflexion) — défaut 1200 ; évite qu'un bruit bref tue "
                        "la réponse en cours de génération")
    p.add_argument("--bargein-min-ms", type=int,
                   help="Parole EFFECTIVE (ms) requise pour couper le TTS pour de bon "
                        "(défaut 3000 ; en dessous, la lecture reprend du début de la phrase)")
    p.add_argument("--bargein-tail-ms", type=int,
                   help="Pause tolérée APRÈS un barge-in avant de reprendre (défaut 2500 ; monte si ça t'envoie à Whisper alors que tu poursuis)")
    p.add_argument("--min-speech-ms", type=int,
                   help="Parole EFFECTIVE minimale en ms pour valider une phrase (défaut 400 ; "
                        "silence non compté ; monte si des bruits déclenchent, baisse si tes "
                        "réponses courtes sont ignorées)")
    p.add_argument("--hw-aec", action="store_true",
                   help="AEC matérielle (ReSpeaker XVF3800/XVF-3000) : barge-in piloté par la VAD")
    p.add_argument("--no-speaker-gate", action="store_true",
                   help="Ne pas charger l'embedding pyannote (barge-in VAD seule)")
    p.add_argument("--local-model",
                   help="Chemin d'un .gguf (ou dossier en contenant) pour le "
                        "cerveau vocal — implique --llm llamacpp.")
    p.add_argument("--local-api",
                   help="Point d'accès compatible OpenAI pour le cerveau vocal "
                        "(ex. http://127.0.0.1:8080) — implique --llm openai.")
    p.add_argument("--helper-model",
                   help="Chemin d'un .gguf pour le LLM SPÉCIALISÉ (pré/post "
                        "traitements). Même fichier que --local-model = poids "
                        "chargés une seule fois.")
    p.add_argument("--helper-api",
                   help="Serveur compatible OpenAI (LOCAL) pour le LLM "
                        "spécialisé, au lieu du modèle embarqué.")
    p.add_argument("--llm", choices=["none", "fake", "claude", "anthropic",
                                     "llamacpp", "openai", "local", "copilot"],
                   default=None,
                   help="Cerveau vocal : 'none' (transcription seule), 'fake' "
                        "(bateau), 'claude' (Agent SDK, forfait Max par défaut), "
                        "'anthropic' (Agent SDK, forfait Max FORCÉ : toute clé "
                        "API env/config est ignorée), 'llamacpp' (GGUF embarqué), "
                        "'openai' (serveur compatible OpenAI) ou 'copilot' "
                        "(M365 Copilot via Playwright/Edge). 'local' = ancien "
                        "nom, résolu en llamacpp ou openai.")
    p.add_argument("--copilot-url", default=None,
                   help="URL du chat Copilot (défaut https://m365.cloud.microsoft/chat)")
    p.add_argument("--copilot-profile", default=None,
                   help="Dossier du profil Edge persistant (login/MFA fait 1×)")
    p.add_argument("--copilot-headed", action="store_true",
                   help="Fenêtre Edge visible d'emblée (login/MFA manuel). Sinon (défaut) : "
                        "headless silencieux, et la fenêtre n'apparaît QUE si une connexion "
                        "interactive est nécessaire, puis on repasse en headless.")
    p.add_argument("--copilot-account", default=None,
                   help="Email à pré-sélectionner au login Copilot (ex: PNex0000@chr-orleans.fr) "
                        "→ login headless silencieux via Windows SSO, sans fenêtre.")
    p.add_argument("--copilot-response-selector", default=None,
                   help="Sélecteur CSS de la bulle de réponse Copilot (défaut : diff auto ; "
                        "à calibrer avec : python copilot_playwright.py --probe)")
    p.add_argument("--agent", action="store_true",
                   help="Claude avec outils : recherche web + écriture/exécution de scripts Python "
                        "(bypassPermissions, dans agent_workspace/). Implique --llm claude.")
    p.add_argument("--offline", action="store_true",
                   help="Mode HORS LIGNE strict pour les modèles : aucune requête vers "
                        "Hugging Face (ni vérification, ni statistique). Les modèles "
                        "doivent déjà être dans models/. La télémétrie est de toute "
                        "façon toujours coupée.")
    p.add_argument("--no-browser", action="store_true",
                   help="Désactive le navigateur MCP Playwright (actif par défaut en mode "
                        "--agent : Claude peut ouvrir des pages via Edge, cliquer, lire).")
    p.add_argument("--api-key",
                   help="Clé API Anthropic (sk-ant-…) : facture l'API au token au lieu du forfait Max. "
                        "Même mode agentic. (Défaut : forfait Max via `claude login`.)")
    p.add_argument("--model", default=None,
                   help="Modèle Claude par INDEX ou par NOM (même partiel : "
                        "'fable', 'sonnet', 'claude-opus-4-8'…) — "
                        + " ; ".join(f"{i}={mid}" for i, (mid, _d) in enumerate(CLAUDE_MODELS))
                        + f" (défaut {DEFAULT_MODEL_INDEX}).")
    p.add_argument("--use-api", action="store_true",
                   help="Utilise l'API avec la clé déjà présente dans $env:ANTHROPIC_API_KEY "
                        "(au lieu de la passer via --api-key).")
    p.add_argument("--streaming-stt", action="store_true",
                   help="Transcrit par segments PENDANT que tu parles (aux micro-pauses) : "
                        "sur une demande longue, il ne reste que le dernier segment à "
                        "transcrire à la fin → réponse quasi immédiate.")
    p.add_argument("--beam-size", type=int,
                   help="Largeur de recherche Whisper (défaut : 1 en --streaming-stt, 5 sinon ; "
                        "1 = 2-3× plus rapide sur CPU, précision quasi identique)")
    p.add_argument("--keyboard", action="store_true",
                   help="Entrée clavier au lieu du micro : tu tapes la requête, la réponse reste "
                        "vocalisée. Désactive STT/micro/barge-in (pratique sans micro).")
    p.add_argument("--no-log-conversations", action="store_true",
                   help="Désactive le journal des tours (agent_workspace/conversations/, "
                        "actif par défaut ; en mode agent, Claude relit ces .md via Read/Grep).")
    p.add_argument("--resume", action="store_true",
                   help="Reprend la DERNIÈRE conversation journalisée : elle est injectée "
                        "dans le contexte de Claude au démarrage.")
    p.add_argument("--tts", choices=["xtts", "piper", "kokoro"], default=None,
                   help="Moteur TTS : 'piper'/'kokoro' (CPU) ou 'xtts' (clonage, GPU)")
    p.add_argument("--piper-voice",
                   help="Chemin du modèle .onnx Piper (défaut : models/piper/fr_FR-siwis-medium.onnx)")
    p.add_argument("--kokoro-voice", choices=KOKORO_VOICES, metavar="VOIX",
                   help="Voix Kokoro (défaut ff_siwis ; ex. af_heart, bm_fable… "
                        "préfixe = langue, téléchargée au 1er usage). La langue "
                        "G2P est déduite automatiquement du préfixe.")
    args = p.parse_args()

    if args.list_devices:
        list_devices()
        return

    # --- Précédence : défauts Config  <  fichier de config  <  arguments CLI ---
    cfg = Config(**_load_config_file(args.config))

    # Auth Claude : --llm anthropic (forfait Max FORCÉ) > --api-key > --use-api.
    if args.llm == "anthropic":
        if args.api_key or args.use_api:
            p.error("--llm anthropic (forfait Max) est incompatible avec --api-key/--use-api.")
        if os.environ.pop("ANTHROPIC_API_KEY", None):
            logger.info("🔒 --llm anthropic : ANTHROPIC_API_KEY ignorée → forfait Max (claude login).")
        cfg.api_key = None   # même si le fichier de config en fournissait une
    api_key = args.api_key
    if args.use_api and not api_key:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            p.error("--use-api : aucune clé dans $env:ANTHROPIC_API_KEY (ou passe --api-key).")
    if api_key:
        cfg.api_key = api_key

    # Backend : un signal CLI (Copilot > Claude > fake) surcharge la config ;
    # sans signal CLI, on garde ce que dit la config (ou le défaut « fake »).
    if args.llm == "copilot":
        cfg.llm_backend = "copilot"
    elif args.llm in ("llamacpp", "openai", "none"):
        cfg.llm_backend = args.llm
    elif args.llm == "local" or args.local_model or args.local_api:
        # « local » ne dit pas COMMENT servir le modèle : l'URL tranche.
        cfg.llm_backend = "openai" if args.local_api else "llamacpp"
    elif args.agent or args.llm in ("claude", "anthropic") or api_key:
        cfg.llm_backend = "claude"
    elif args.llm == "fake":
        cfg.llm_backend = "fake"
    if args.local_model:                      cfg.llm_model_path = args.local_model
    if args.local_api:                        cfg.llm_api_base = args.local_api
    # LLM spécialisé : indépendant du cerveau vocal (cf. _build_helper).
    if args.helper_model:
        cfg.local_llm_mode, cfg.local_model = "python", args.helper_model
    if args.helper_api:
        cfg.local_llm_mode, cfg.local_api_base = "api", args.helper_api

    # Surcharges CLI (appliquées uniquement quand l'argument est fourni).
    if args.agent:                            cfg.agent_mode = True
    if args.no_browser:                       cfg.mcp_playwright = False
    if args.offline:                          cfg.offline_models = True
    if args.model is not None:
        try:
            cfg.claude_model_index = resolve_model(args.model)
        except ValueError as e:
            p.error(f"--model : {e}")
    if args.tts:                              cfg.tts_engine = args.tts
    if args.piper_voice:                      cfg.piper_voice = args.piper_voice
    if args.kokoro_voice:
        cfg.kokoro_voice = args.kokoro_voice
        cfg.kokoro_lang = args.kokoro_voice[0]   # préfixe = code langue Kokoro
    if args.speaker_ref:                      cfg.speaker_ref = args.speaker_ref
    if args.voices_dir:                       cfg.voices_dir = args.voices_dir
    if args.add_user:                         cfg.add_users = args.add_user
    if args.auto_detect_users:                cfg.auto_detect_speakers = True
    if args.user_similarity_min is not None:  cfg.user_similarity_min = args.user_similarity_min
    if args.device:                           cfg.device = args.device
    if args.input_device is not None:         cfg.input_device = args.input_device
    if args.output_device is not None:        cfg.output_device = args.output_device
    if args.hw_aec:                           cfg.aec_hardware = True
    if args.no_cues:                          cfg.audio_cues = False
    if args.no_voice_announce:                cfg.announce_synthetic_voice = False
    if args.keyboard:                         cfg.text_input = True
    if args.no_log_conversations:             cfg.log_conversations = False
    if args.resume:                           cfg.resume = True
    if args.streaming_stt:                    cfg.streaming_stt = True
    if args.beam_size is not None:            cfg.stt_beam_size = args.beam_size
    if args.copilot_headed:                   cfg.copilot_headed = True
    if args.copilot_account:                  cfg.copilot_account = args.copilot_account
    if args.copilot_response_selector:        cfg.copilot_response_selector = args.copilot_response_selector
    if args.copilot_url:                      cfg.copilot_url = args.copilot_url
    if args.copilot_profile:                  cfg.copilot_profile = args.copilot_profile
    if args.silence_ms:                       cfg.silence_ms = args.silence_ms
    if args.vad_threshold:                    cfg.vad_threshold = args.vad_threshold
    if args.no_turn_detector:                 cfg.use_turn_detector = False
    if args.eou_threshold is not None:        cfg.eou_threshold = args.eou_threshold
    if args.eou_patience_ms is not None:      cfg.eou_patience_ms = args.eou_patience_ms
    if args.bargein_pause_ms is not None:     cfg.bargein_pause_ms = args.bargein_pause_ms
    if args.bargein_min_ms is not None:       cfg.bargein_min_speech_ms = args.bargein_min_ms
    if args.bargein_silent_min_ms is not None: cfg.bargein_silent_min_ms = args.bargein_silent_min_ms
    if args.bargein_tail_ms:                  cfg.bargein_tail_patience_ms = args.bargein_tail_ms
    if args.min_speech_ms:                    cfg.min_speech_ms = args.min_speech_ms

    # SpeakerGate : --no-speaker-gate le coupe (casque / AEC matérielle) ;
    # --add-user implique le gate (on enregistre des voix pour s'en servir).
    if args.no_speaker_gate:
        cfg.use_speaker_gate = False
    if cfg.add_users and not cfg.use_speaker_gate:
        logger.warning("--add-user fourni mais SpeakerGate désactivé : le gate est ACTIVÉ.")
        cfg.use_speaker_gate = True

    if args.mode == "test-tts":
        test_tts(cfg, args.text)
    elif args.mode == "test-mic":
        test_mic(cfg)
    elif args.mode == "calibrate":
        calibrate_echo(cfg)
    else:
        VoiceAgent(cfg).run()


if __name__ == "__main__":
    main()
