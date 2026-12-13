#!/usr/bin/env python3
"""
Détection unifiée des modèles présents dans les dossiers locaux.

Principe (le même partout) : on NE propose que ce qui est réellement là. Chaque
catégorie scanne son dossier et renvoie une liste classée (le plus gros / le plus
capable en tête). Sert à la config ET aux menus déroulants de la GUI.

    from model_discovery import discover_all
    d = discover_all()   # {"whisper": [...], "piper": [...], "gguf": [...], "kokoro": [...]}
"""

import re
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).parent
MODELS = ROOT / "models"

# --- Whisper (dossiers models/whisper-fast-XXXX contenant model.bin) ---
_WHISPER_RANK = {
    "tiny": 1, "base": 2, "small": 3, "medium": 4,
    "turbo": 5, "large-v3-turbo": 5,
    "large": 6, "large-v1": 6, "large-v2": 7, "large-v3": 8,
}


def discover_whisper() -> List[dict]:
    """Modèles Whisper locaux, classés du plus capable au moins capable."""
    out = []
    for d in sorted(MODELS.glob("whisper-fast-*")):
        if d.is_dir() and (d / "model.bin").exists():
            suffix = d.name[len("whisper-fast-"):]
            out.append({"path": str(d), "name": d.name,
                        "label": suffix, "rank": _WHISPER_RANK.get(suffix, 0)})
    out.sort(key=lambda m: m["rank"], reverse=True)
    return out


def discover_piper() -> List[dict]:
    """Voix Piper locales (models/piper/*.onnx)."""
    out = []
    d = MODELS / "piper"
    if d.is_dir():
        for f in sorted(d.glob("*.onnx")):
            out.append({"path": str(f), "name": f.name, "label": f.stem})
    return out


def _param_billions(name: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)\s*b\b", name.lower())
    return float(m.group(1)) if m else 0.0


def _is_mmproj(name: str) -> bool:
    """Un mmproj (projecteur vision) se reconnaît à « mmproj » dans le nom."""
    return "mmproj" in name.lower()


def discover_gguf() -> List[dict]:
    """Modèles LLM de LANGAGE (models/llm/*.gguf), du plus gros au plus petit.
    Exclut les mmproj (ce sont des projecteurs vision, pas des LLM)."""
    out = []
    d = MODELS / "llm"
    if d.is_dir():
        for f in d.glob("*.gguf"):
            if f.is_file() and not _is_mmproj(f.name):
                out.append({"path": str(f), "name": f.name, "label": f.stem,
                            "params_b": _param_billions(f.name),
                            "size_bytes": f.stat().st_size})
    out.sort(key=lambda m: (m["params_b"], m["size_bytes"]), reverse=True)
    return out


def discover_mmproj() -> List[dict]:
    """Projecteurs vision mmproj disponibles (models/llm/*mmproj*.gguf).

    Il peut y en avoir PLUSIEURS (quantizations/versions différentes) pour un
    même modèle : on les liste tous, le choix est explicite (rien = texte seul,
    ou l'un d'eux = capacités d'analyse d'image)."""
    out = []
    d = MODELS / "llm"
    if d.is_dir():
        for f in d.glob("*.gguf"):
            if f.is_file() and _is_mmproj(f.name):
                out.append({"path": str(f), "name": f.name, "label": f.stem,
                            "size_bytes": f.stat().st_size})
    out.sort(key=lambda m: m["name"])
    return out


# --- Kokoro : voix PRÉSET (pas des fichiers gérés par l'utilisateur) ---
# Kokoro ne stocke pas de fichiers voix dans un dossier local à choisir : ce
# sont des identifiants de voix (téléchargés en cache HF). On liste donc les
# presets connus (français d'abord). C'est le seul cas « non détecté par dossier ».
_KOKORO_VOICES = ["ff_siwis", "af_heart", "af_bella", "am_michael", "bf_emma", "bm_george"]


def discover_kokoro() -> List[dict]:
    return [{"name": v, "label": v, "preset": True} for v in _KOKORO_VOICES]


def has_turn_detector() -> bool:
    d = MODELS / "run-detector"
    return d.is_dir() and any(d.glob("*.onnx"))


def _mmproj_base(name: str) -> str:
    """Modèle de base auquel un mmproj se rattache : tout ce qui précède 'mmproj'.
    Ex. 'UI-TARS-1.5-7B.mmproj-f16.gguf' -> 'ui-tars-1.5-7b'. Un même mmproj peut
    ainsi convenir à plusieurs quantizations du même modèle."""
    return name.lower().split("mmproj")[0].rstrip(" .-_")


def compatible_mmproj(model_name: str, mmprojs) -> list:
    """mmproj compatibles avec un modèle : ceux dont la base préfixe le nom du
    modèle (les quantizations partagent le même mmproj)."""
    stem = model_name.lower()
    return [m for m in mmprojs if _mmproj_base(m["name"]) and stem.startswith(_mmproj_base(m["name"]))]


def discover_all() -> dict:
    """Tout ce qui est détecté localement, par catégorie. Chaque modèle GGUF se
    voit rattacher la liste de ses mmproj compatibles (clé 'mmproj')."""
    gguf = discover_gguf()
    mmproj = discover_mmproj()
    for m in gguf:
        m["mmproj"] = [mp["name"] for mp in compatible_mmproj(m["name"], mmproj)]
    return {
        "whisper": discover_whisper(),
        "piper": discover_piper(),
        "gguf": gguf,
        "mmproj": mmproj,
        "kokoro": discover_kokoro(),
        "turn_detector": has_turn_detector(),
    }


if __name__ == "__main__":
    d = discover_all()
    print("=== Modèles détectés localement ===\n")
    print("Whisper (STT) :")
    for m in d["whisper"]:
        print(f"  • {m['name']}  (rang {m['rank']})")
    print("\nVoix Piper (TTS) :")
    for m in d["piper"]:
        print(f"  • {m['name']}")
    print("\nVoix Kokoro (TTS, presets) :")
    for m in d["kokoro"]:
        print(f"  • {m['name']}")
    print("\nLLM local (GGUF de langage) :")
    if d["gguf"]:
        for m in d["gguf"]:
            print(f"  • {m['name']}  (~{m['params_b']:.1f}B, {m['size_bytes']/1e9:.1f} Go)")
    else:
        print("  (aucun — déposer des .gguf dans models/llm/)")
    print("\nmmproj (vision, optionnel) :")
    if d["mmproj"]:
        for m in d["mmproj"]:
            print(f"  • {m['name']}  ({m['size_bytes']/1e9:.1f} Go)")
    else:
        print("  (aucun — sans mmproj le LLM local reste en texte seul)")
    print(f"\nTurn-detector : {'présent' if d['turn_detector'] else 'absent'}")
