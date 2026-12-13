# `models/` — où récupérer ce qui va ici

Ce dossier est **volontairement vide dans le dépôt** : plusieurs gigaoctets de
poids qui ne nous appartiennent pas, chacun sous sa propre licence. Il est
exclu par `.gitignore`, à l'exception de ce fichier.

> ⚠️ **Un modèle n'a pas la licence de la bibliothèque qui le charge.** Le code
> de `coqui-tts` est MPL-2.0, mais les poids **XTTS-v2 sont non commerciaux**.
> Avant tout usage commercial, lire [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).

**Rien n'est indispensable au démarrage.** Un moteur dont le modèle manque est
grisé avec son motif ; le corps tourne sans lui — on parle, on copie, on
embarque, on relit.

---

## Ce qui se télécharge tout seul

Ces modèles sont récupérés à la première utilisation et mis en cache dans
`models/huggingface/`. Il n'y a rien à faire, sinon être connecté ce jour-là.

| Modèle | Dépôt | Sert à |
|---|---|---|
| Silero VAD | livré avec le paquet `silero-vad` | détecter la présence de parole |
| `pyannote/segmentation-3.0` | [HF](https://huggingface.co/pyannote/segmentation-3.0) | segmentation des locuteurs |
| `pyannote/wespeaker-voxceleb-resnet34-LM` | [HF](https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM) | empreintes vocales, barge-in |
| `pyannote/speaker-diarization-3.1` | [HF](https://huggingface.co/pyannote/speaker-diarization-3.1) | « qui parle » |
| `hexgrad/Kokoro-82M` | [HF](https://huggingface.co/hexgrad/Kokoro-82M) | synthèse vocale par défaut |

> 🔑 **Les modèles pyannote sont sous condition d'accès.** Il faut accepter
> leurs conditions **nominativement** sur la page HuggingFace de chacun, puis
> s'authentifier :
> ```powershell
> huggingface-cli login
> ```
> Sans ça, le téléchargement échoue avec un `401`, et le connecteur se grise en
> le disant.

---

## Ce qu'il faut poser soi-même

### `whisper-fast-*/` — transcription (CTranslate2)

Le corps attend un dossier par taille : `whisper-fast-tiny`, `-base`,
`-small`, `-medium`, `-turbo`. Ce sont les conversions **CTranslate2** publiées
par Systran, celles que `faster-whisper` sait lire directement.

| Dossier attendu | Dépôt |
|---|---|
| `whisper-fast-tiny` | [`Systran/faster-whisper-tiny`](https://huggingface.co/Systran/faster-whisper-tiny) |
| `whisper-fast-base` | [`Systran/faster-whisper-base`](https://huggingface.co/Systran/faster-whisper-base) |
| `whisper-fast-small` | [`Systran/faster-whisper-small`](https://huggingface.co/Systran/faster-whisper-small) |
| `whisper-fast-medium` | [`Systran/faster-whisper-medium`](https://huggingface.co/Systran/faster-whisper-medium) |
| `whisper-fast-turbo` | [`deepdml/faster-whisper-large-v3-turbo-ct2`](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) |

```powershell
huggingface-cli download Systran/faster-whisper-base --local-dir models/whisper-fast-base
huggingface-cli download deepdml/faster-whisper-large-v3-turbo-ct2 --local-dir models/whisper-fast-turbo
```

Un dossier valide contient `model.bin`, `config.json`, `tokenizer.json` et
`vocabulary.json`. **Ne pas y déposer les poids OpenAI d'origine** : ce ne sont
pas des modèles CTranslate2, et `faster-whisper` les refuse.

### `run-detector/` — fin de tour sémantique

Le **LiveKit Turn Detector** : il décide si une phrase est *finie*, là où le VAD
ne sait dire que « ça s'est tu ». C'est un Qwen2.5-0.5B affiné, servi en ONNX.

**Prendre le variant MULTILINGUE, pas `main`.** La branche `main` du dépôt sert
le variant anglais (`model_quantized.onnx`, sans `languages.json`) : sur du
français il rend zéro partout, et le corps le neutralise en le disant. Le
multilingue vit sur l'étiquette `v0.4.1-intl` — celle qu'épingle le greffon
LiveKit — et range son modèle sous `onnx/`.

| Fichier attendu | Dépôt |
|---|---|
| `onnx/model_q8.onnx`, `languages.json`, `tokenizer.json`, `config.json` | [`livekit/turn-detector`](https://huggingface.co/livekit/turn-detector), étiquette `v0.4.1-intl` |

```powershell
# Le dossier doit être VIDE : le chargeur prend le premier .onnx trouvé.
huggingface-cli download livekit/turn-detector --revision v0.4.1-intl `
  --local-dir models/run-detector `
  --include "onnx/model_q8.onnx" "languages.json" "config.json" "generation_config.json" `
            "tokenizer.json" "tokenizer_config.json" "special_tokens_map.json" `
            "added_tokens.json" "merges.txt" "vocab.json" "README.md" "LICENSE"
```

L'étiquette embarque aussi `model.safetensors` (517 Mo) et `optimizer.pt`
(1 Go) : inutiles à l'inférence, d'où la liste `--include`. `languages.json`
porte le seuil par langue ; le corps le lit quand `core.eou_threshold` vaut 0.

⚠️ Licence **`livekit-model-license`** — ni MIT ni Apache. Lire le `LICENSE` du
dépôt avant tout usage commercial.

### `piper/` — voix légère CPU (optionnel)

```powershell
python -m piper.download_voices fr_FR-siwis-medium --data-dir models/piper
```

Attendu : `fr_FR-siwis-medium.onnx` et son `.json`. Voix issues de
[`rhasspy/piper-voices`](https://huggingface.co/rhasspy/piper-voices).

⚠️ `piper-tts` est sous **GPL-3.0-or-later**, et n'est volontairement pas dans
`core/requirements.txt`. Voir [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).

### `tts/` — XTTS-v2, clonage de voix (optionnel)

Téléchargé par `coqui-tts` à la première utilisation, sous
`models/tts/tts/tts_models--multilingual--multi-dataset--xtts_v2/`.

🔴 **Poids sous Coqui Public Model License — usage NON COMMERCIAL.** Le code est
libre, le modèle ne l'est pas.

### `llm/` — cerveau local (optionnel)

Des fichiers **GGUF** servis par `llama-cpp-python`. N'importe quel GGUF
d'instruction convient ; le chemin se règle dans l'onglet Cerveau.

Bons points de départ : [`bartowski`](https://huggingface.co/bartowski) ou
[`Qwen`](https://huggingface.co/Qwen) sur HuggingFace — prendre une
quantification `Q4_K_M` pour un poste sans grosse carte.

> **Il n'y a plus de `refs/`.** Ce paragraphe décrivait un dossier « engendré
> par l'application au premier calibrage » — plus une ligne du corps ne
> l'écrivait ni ne le lisait. Les extraits de voix vivent sous le dossier des
> empreintes (`core.voices_dir`, `mes_voix/` par défaut), et l'assistant
> réapprend son propre timbre à chaque annonce d'ouverture, tel que le micro
> l'entend — ce qui vaut mieux qu'un enregistrement pris sur la sortie propre.

---

## Vérifier ce qui est en place

```powershell
.\venv\Scripts\python.exe -m core.ui.fenetre --montrer-config
```

Le rapport nomme chaque moteur, son état, et **le motif** quand il est grisé —
un modèle manquant s'y lit en clair plutôt que de se deviner à l'usage.
