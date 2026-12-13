# Dépendances tierces — licences et contraintes

Ce fichier existe pour une raison précise : **I.V.A. est distribué sous une
licence qui réserve l'usage commercial** (voir [LICENSE](LICENSE)), et deux de
ses dépendances optionnelles sont sous GPL-3.0. Ignorer ce point ne devient un
problème qu'au moment le plus coûteux — la première livraison commerciale.

Relevé le 2026-08-24 sur les paquets réellement installés.

---

## Ce que le dépôt distribue

**Uniquement le code de ce dépôt.** Aucune dépendance tierce, aucun poids de
modèle, aucun binaire n'est redistribué : `pip` les installe depuis PyPI chez
l'utilisateur, et `models/` est exclu de la publication.

C'est ce qui rend l'ensemble sain : il s'agit d'une **simple agrégation**, et
aucune licence de dépendance ne se propage au code de ce dépôt.

---

## Licences permissives — aucune contrainte

| Paquet | Licence |
|---|---|
| numpy | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| sounddevice | MIT |
| torch | BSD-3-Clause |
| transformers | Apache-2.0 |
| faster-whisper | MIT |
| silero-vad | MIT |
| onnxruntime | MIT |
| kokoro | Apache-2.0 |
| Pillow | MIT-CMU |
| playwright | Apache-2.0 |
| claude-agent-sdk | MIT |
| llama-cpp-python | MIT |
| pyannote.audio | MIT (les **modèles** sont sous conditions propres, voir plus bas) |
| coqui-tts | MPL-2.0 — copyleft de FICHIER : seuls les fichiers MPL modifiés doivent être publiés |

---

## ⚠ Les deux contraintes réelles

### `espeakng-loader` → embarque `espeak-ng.dll`, **GPL-3.0-or-later**

Le paquet ne se contente pas de charger eSpeak NG : il en **livre le binaire**
(`espeak-ng.dll` et `espeak-ng-data/`), chargé comme bibliothèque partagée dans
le processus.

**Pourquoi ça compte ici :** Kokoro — le moteur de synthèse par défaut, celui
qui donne la meilleure qualité sur CPU — s'appuie sur eSpeak NG pour la
**conversion graphème-phonème du français**. Le chemin vocal français par
défaut dépend donc d'un composant GPL-3.0.

### `piper-tts` → **GPL-3.0-or-later**

Moteur de synthèse léger, optionnel.

### Ce que cela autorise et interdit

| Situation | Statut |
|---|---|
| Un établissement installe I.V.A. et ses dépendances via `pip`, et l'utilise | ✅ Aucune obligation : la GPL se déclenche à la **distribution**, pas à l'usage |
| Ce dépôt publie son propre code sous BUSL | ✅ Simple agrégation, aucune contamination |
| Livrer un **installeur clé en main** contenant `espeak-ng.dll` ou `piper` | 🔴 L'ensemble devient une œuvre dérivée sous GPL-3.0 — incompatible avec une licence commerciale |
| Le paquet `IVA.spec` construit par un établissement et remis **en interne**, à ses propres postes, avec `espeak-ng.dll` | ⚠ Décision du titulaire (2026-09-25) : c'est l'usage propre de l'établissement, sans distribution à un tiers — la BUSL vise le dépôt publié, pas ce livrable. Le jour où ce paquet **sort** de l'établissement, c'est la ligne du dessus qui s'applique. `piper` reste exclu |

**Pour une livraison commerciale**, deux voies : remplacer le G2P français par
une implémentation non-GPL, ou faire installer les moteurs GPL par le client
lui-même, séparément du produit livré.

---

## ⚠ Poids de modèles — licences distinctes du code

Un modèle n'a **pas** la licence de la bibliothèque qui le charge.

| Modèle | Licence | Conséquence |
|---|---|---|
| **XTTS-v2** (coqui-tts) | **Coqui Public Model License — NON COMMERCIALE** | 🔴 Interdit en déploiement commercial, alors même que le code coqui-tts est MPL-2.0 |
| **pyannote / wespeaker** (empreintes vocales) | Conditions d'accès HuggingFace, à accepter nominativement | ⚠ Vérifier les conditions avant tout usage commercial |
| Whisper / faster-whisper | MIT | ✅ |
| Kokoro | Apache-2.0 | ✅ (mais voir eSpeak NG ci-dessus pour le français) |

---

## À faire avant la première licence commerciale

1. Choisir un chemin de synthèse française **sans composant GPL** — ou
   contractualiser une installation séparée des moteurs GPL par le client.
2. Écarter les poids **XTTS-v2** de toute offre commerciale, ou obtenir une
   licence commerciale auprès de Coqui.
3. Vérifier les conditions d'accès des modèles pyannote pour un usage
   commercial.
4. Refaire ce relevé à chaque montée de version : une dépendance peut changer
   de licence, et personne ne le signale.
