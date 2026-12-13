# VocalAgent — Évolutions futures

Notes de conception pour les versions à venir. Le prototype actuel
(`voice_agent.py`) couvre : VAD + STT + TTS + barge-in + machine à états.

---

## 1. Mode veille « wake-on-demand » (retenu : wake-word)

**Objectif premier = comportemental, pas énergétique.** La veille empêche l'agent
de s'interposer dans des conversations qui ne lui sont pas destinées : il reste
muet tant qu'on ne l'appelle pas explicitement (wake-word), pour qu'on puisse
parler librement autour de lui sans qu'il rebondisse à chaque phrase. L'économie
de GPU (idle) n'est qu'un effet de bord agréable.

**Règle d'état :**
- STANDBY : SEUL le wake-word engage ; VAD + parole ambiante **ignorées** (pas de
  transcription, pas de LLM, pas de réponse). Le micro ne sert qu'à guetter le mot-clé.
- ACTIVE : VAD + barge-in actifs (on est en conversation).
- Fin de conversation / gros blanc → retour STANDBY (l'agent se désengage).

Le wake-word est la version explicite du « juge d'adressage » (même question :
« ça m'est destiné ? »), mais simple et sans ambiguïté.

**Détection d'adressage EN cours de conversation (mode ACTIVE) :**
Le wake-word gère l'entrée, mais pendant l'échange l'utilisateur peut se tourner
vers un autre humain (« je pose une question à quelqu'un » → l'IA ne doit PAS y
répondre). Il faut donc juger CHAQUE tour : « ça m'est adressé ? ».
- **LLM auto-gate (cœur)** : instruire le LLM pour émettre un sentinelle `[SILENCE]`
  quand la phrase ne lui est pas destinée → 1 seul appel, il décide *s'il doit*
  répondre, pas seulement *quoi* répondre.
- **DOA ReSpeaker (a priori physique, gratuit)** : locuteur tourné/hors-axe →
  pondère vers « pas pour moi ».
- **Diarisation (option)** : qui parle, en multi-personnes.
- **Principe : en cas de doute → silence** (priorité = ne pas s'interposer). Seuil réglable.
- **Portes de sortie** : ré-adresser explicitement (nom / « et toi l'IA ? ») ;
  l'agent reste dans le contexte même quand il se tait (il garde le fil).
- ⚠️ Problème difficile (recherche active), jamais parfait → prévoir le réglage
  et la ré-adresse manuelle.

**Évolution : portier local dédié (gatekeeper) au lieu de l'auto-gate cloud.**
L'auto-gate `[SILENCE]` du gros LLM paie un aller-retour cloud pour CHAQUE phrase,
même celles à ignorer. Mieux : un petit modèle local trie en amont et n'escalade
au cloud que si c'est pour l'agent (pattern routeur : petit filtre / gros bosse).
```
STT ──► petit modèle "pour moi ?" ──┬─ non → silence (garde contexte), 0 appel cloud
                                    └─ oui → gros LLM cloud → réponse
```
- Modèle : un **classifieur encodeur** (DistilBERT/MiniLM ~100 M) est plus adapté
  qu'un petit LLM génératif pour un oui/non — plus léger, CPU, instantané.
- Lui donner du **contexte** (1-2 derniers tours) + DOA en feature, pas la phrase nue.
- **Construction par distillation** : (1) démarrer avec l'auto-gate gros LLM (marche
  jour 1, zéro training), (2) logger ses décisions, (3) distiller dans le petit
  classifieur, (4) basculer en local → instantané, gratuit, offline.

**Déclencheur de mise en veille :** gros blanc (timeout de silence) ou fin de
conversation détectée. Optionnel : laisser le LLM actif émettre un drapeau
`[fin]`, confirmé par le timeout.

**Architecture en cascade :**

```
STANDBY : Silero VAD (gratuit) + wake-word (openWakeWord, CPU, ~0 W GPU)
   └─ mot-clé détecté ──► load des gros modèles ──► ACTIVE
ACTIVE  : Whisper turbo + LLM + XTTS
   └─ silence prolongé / fin ──► unload ──► STANDBY
```

**Wake-word :** openWakeWord (libre, local, CPU, mots-clés perso) ou
Porcupine/Picovoice (très léger, mots pré-entraînés, clé requise).

**Choix retenu :** wake-word simple (pas de transcription continue en veille).
Évolution possible v3 : « juge d'adressage » = tiny-Whisper + petit LLM qui
décident sémantiquement si on re-sollicite (réengagement naturel sans mot-clé).

**Choix par défaut : warm standby (ne PAS décharger).**
Insight clé : la conso GPU dépend de l'activité de calcul, pas de l'occupation
VRAM. Des modèles résidents mais inactifs → le GPU tombe à l'idle (~15-20 W) tout
seul. Le wake-word (CPU) garde la porte fermée → aucune inférence → GPU idle.
Donc inutile de décharger : on garde les modèles chargés et on profite d'un
**réveil instantané** + code simple (pas de unload/lazy-load).

| Sommeil | VRAM | Conso GPU | Réveil | Verdict |
|---------|------|-----------|--------|---------|
| **Tiède** (défaut) : modèles chargés, inférence stoppée | pleine | idle ~15-20 W | **instantané** | ✅ agent maison sur secteur |
| Froid : modèles déchargés | libérée | un peu plus basse | lent (recharge) | niche : récupérer la VRAM, ou dernier watt sur batterie |

Le chargement échelonné ci-dessous ne sert donc QUE dans le cas « froid » de niche.

**Côté code :** ajouter un état `STANDBY`, rendre le chargement des modèles
paresseux (lazy load) + une méthode `unload()` pour libérer la VRAM. Les classes
STT/TTS/LLM sont déjà isolées.

**Chargement échelonné « juste-à-temps » (masque la latence de réveil) :**
Charger chaque modèle juste avant son tour dans la chaîne STT → LLM → TTS, et
cacher le temps de chargement dans le travail déjà en cours :

```
réveil ──► load Whisper (bloquant) ──► décodage STT
       ──► appel LLM cloud  ← GPU local LIBRE pendant le round-trip réseau
                            └─► on charge XTTS ICI, en thread de fond
       ──► 1ʳᵉ phrase LLM ──► XTTS déjà prêt ──► synthèse immédiate
```

La fenêtre idéale pour charger XTTS = pendant l'attente du LLM distant (GPU
inoccupé, pas de contention). Implémentation : thread de fond qui charge XTTS
(le chargement libère le GIL sur I/O + CUDA), `await` avant la 1ʳᵉ synthèse.
Rend le « standby froid » viable : la recharge est pipelinée, pas un gros stall.

---

## 1bis. Mémoire épisodique (conversations archivées, rappelables)

Fin de conversation (seuil d'inactivité, ex. 5 min de silence — **choix d'UX,
indépendant du TTL de cache du LLM, qui n'a rien à voir**) → on clôt la session,
on la **résume + archive**. Les archives restent **consultables** : l'utilisateur
peut référencer une conv passée (« l'autre jour on parlait de X »).

Deux étages de mémoire :
- **Travail** : la conversation en cours (in-context), portée = la session.
- **Épisodique** : les conversations passées (résumé + métadonnées date/sujet),
  portée = entre sessions, rappelable.

Rappel = **RAG sur l'historique local** :
```
requête ──► "ça référence du passé ?"
   ├─ non → conv normale
   └─ oui → recherche sémantique (embeddings ~100 Mo, local) dans les archives
            └─ injecte le résumé pertinent dans le contexte → réponse
```
Le 3B local décide d'aller chercher (comme pour l'adressage) ; un modèle
d'embeddings fait la recherche. Tout reste **local/privé/offline** (voiture + maison).

**Indexation par le gros LLM, recherche par le 3B (clé de scalabilité).**
Le 3B est mauvais pour fouiller un historique brut → on confie l'organisation au
gros LLM, 1× à la fin de chaque conv (il a déjà tout en contexte → quasi gratuit) :
il produit un résumé **+ une table des matières structurée**. Le 3B ne fait plus
que matcher la requête contre cet index propre.
- Entrée d'index (embeddée) : `{sujet, resume_1l, faits_cles[], date, importance, pointeur→passage}`.
- **Rappel en 2 niveaux** : (1) matcher la requête contre la table des matières
  (résumés 1 ligne, compact) ; (2) charger le passage détaillé UNIQUEMENT pour les
  meilleures entrées → injecter. On ne fouille jamais des transcripts entiers.
- Se greffe sur le résumé de fin de conv : on change juste sa sortie (prose →
  résumé + entrées d'index). Pas d'appel cloud supplémentaire.

⚠️ Ne PAS confondre le seuil d'inactivité (fin de conv, cycle de vie) avec le TTL
du cache de prompt du LLM (optimisation coût/latence). Le cache qui expire ne perd
aucune donnée — la conv vit côté carte ; au pire un recalcul ponctuel cheap.

## 2. Brancher le vrai LLM (remplacer `FakeLLM`)

- **Local (Ollama)** : agent offline, possible sur la 5060 Ti 16 Go (LLM 7-14B Q4).
- **Distant (API 5G)** : retenu pour l'usage voiture (autoroute, 5G OK).
- Règle : accumuler le stream jusqu'à une fin de phrase avant d'envoyer au TTS.

**Découpler le LLM derrière un endpoint HTTP (décision de design clé).**
Faire parler l'agent à un LLM via HTTP (API compatible OpenAI : Ollama/llama.cpp
server/vLLM), PAS en in-process. Local et cloud parlent la même API → **un seul
client, deux `base_url`**, bascule par config :
```
requête ──► 5G dispo ? ── oui → http://cloud/v1
                       └─ non → http://<llm-local>/v1
```
La topologie physique devient un simple réglage, sans réécrire l'agent :
- `127.0.0.1:11434` → LLM sur la même carte (1× NX 16 Go)
- `nanoB:11434`     → carte dédiée « cerveau LLM » (2× Nano en réseau ; trafic = texte seul, latence négligeable)
- `192.168.x.x`     → PC maison (dev/test)
- cloud             → fallback principal 5G

**Option 2× Orin Nano en réseau** (alternative à la NX 16 Go) : Nano A = front
audio (Whisper/Piper/VAD/wake-word + agent), Nano B = serveur LLM dédié (7B Q4 +
embeddings, ses 8 Go libres car Whisper est sur A). Marche bien (le 7B tient car
isolé), mais 2 boîtiers/alims/câble → packaging moins pratique en voiture qu'une
seule NX. Défendable pour la modularité ou un banc d'essai.

**Petit LLM local de secours sur Orin Nano 8 Go (dégradation gracieuse) :**
Comme Piper est en CPU et le LLM principal en 5G, le GPU n'utilise que ~2,5 Go
(Whisper) sur ~6 Go → il reste ~3-4 Go pour un petit LLM local.
- Taille : **3B-4B en Q4** (~2-2,5 Go). Le 7B déborde sur 8 Go avec Whisper.
- Modèles FR : Qwen2.5-3B, Ministral 3B, Gemma 3 4B, Llama 3.2 3B. Via Ollama/llama.cpp.
- Perf Orin Nano : ~10-20 tok/s (OK pour réponses courtes de secours).
- **Double rôle (consolidation)** : le 3B local sert à la fois de
  (a) **juge d'adressage** à chaque tour (« c'est pour moi ? »), et
  (b) **fallback de génération** quand la 5G coupe. Un seul modèle résident, 2 jobs.
  ```
  STT ──► 3B local "c'est pour moi ?"
            ├─ non → silence (garde contexte)
            └─ oui → 5G ? ── oui → gros LLM cloud → réponse
                          └─ non → 3B local répond (fallback)
  ```
- Préféré au classifieur encodeur dédié SI le 3B est déjà chargé : moins de pièces,
  et meilleur sur le contexte/nuance d'adressage. (L'encodeur reste l'option la plus
  légère si on ne veut PAS de LLM local du tout.)

**Historique de conversation PARTAGÉ (continuité local ↔ cloud) :**
Mémoire unique, source de vérité, lue par TOUS les modèles → le « qui répond »
devient un détail, la continuité est garantie.
- Contient tous les tours adressés + réponses, **peu importe qui les a générés**
  (cloud ou 3B local) → au retour 5G, le gros LLM voit ce que le local a déjà dit
  (pas de répétition/incohérence).
- **Persona / system prompt commun** aux 2 modèles → bascule local↔cloud invisible
  (une seule IA, pas deux bots).
- **Apartés non adressés** : à trancher — les garder taggés `[aparté]` / en résumé
  court (contexte) ou les exclure (vie privée + tokens).
- **Budget tokens** : résumé glissant (vieux tours condensés, récents en clair) ;
  plus agressif pour le 3B (petite fenêtre) que pour le cloud.
- **Code** : séparer « état de conversation » (journal + résumé) de « moteur
  d'inférence » (3B/cloud). Les LLM reçoivent l'historique en entrée, ne le possèdent pas.

**Rôle réel du 3B = contrôleur léger (accumuler vs envoyer), PAS gestionnaire de mémoire.**
Le 3B décide juste, par tour : « j'accumule, ou j'envoie au gros LLM ? ». Le contexte
global vit avec le gros LLM ; le 3B ne fait que bufferiser du brut en attendant de flusher.
```
parole (STT) ──► 3B décide :
   ├─ pas pour moi           → ignore
   ├─ pour moi mais pas fini → ACCUMULE (buffer, attend la suite)
   └─ pour moi et prêt       → co OK  → envoie TOUT au gros LLM (qui tient le contexte) → réponse
                              → pas co → 3B répond lui-même, tout petit contexte (dégradé assumé)
```
- On ne surcharge PAS le petit modèle avec de la curation/résumé qu'il ferait mal.
  Ses décisions : « pour moi ? » et « tour complet ? » — simples, dans ses cordes.
- Mode offline = secours dégradé assumé (petit contexte, réponse basique).

---

## 3. Déploiements

- **Voiture** : ReSpeaker XVF3800 (déjà acheté), alim 12 V allume-cigare, LLM
  principal distant en 5G. Sortie audio : ReSpeaker line-out → AUX voiture
  (AEC matérielle conservée, `--hw-aec`).
  - GPU = Whisper turbo + LLM local (portier/fallback/rappel) + embeddings → ~4,5-5 Go.
  - **Cible retenue : Orin Nano Super 8 Go (~300 €).** CUDA (code tel quel), tient
    (~5 Go sur ~6 utiles). Compromis assumé : LLM local plafonné à un **3B** (pas de
    7B), pas de marge pour pyannote. Le 3B est correct pour les jobs de jugement.
  - **Porte de sortie : Orin NX 16 Go (~500-600 € occasion)** si la couche locale doit
    monter en gamme (LLM 7-8B, pyannote). Zéro réécriture grâce au découplage HTTP du LLM.
  - Écarté : Rock 5B/Orange Pi 5 (RK3588) — bon marché mais NPU Rockchip (RKNN/rkllm)
    bien moins mûr que CUDA ; au mieux un nœud audio (Whisper small + Piper), pas le cerveau LLM.
- **Maison** : machine RTX 5060 Ti 16 Go, XTTS cloné + LLM local + mode veille.
- Note d'install Orin à préparer (JetPack, wheels PyTorch Jetson, CTranslate2).

---

## 4. Petits plus

- Flag `--whisper small|base|turbo` pour ajuster vitesse/qualité selon la machine.
- Exploiter la DOA de la ReSpeaker (direction d'arrivée) pour ignorer les voix
  hors-axe.
