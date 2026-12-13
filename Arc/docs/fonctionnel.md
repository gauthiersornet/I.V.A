# VocalAgent — ce que fait la bête

Vue **fonctionnelle** : ce que l'outil sait faire, ce qu'il décide tout seul, ce
qu'il te demande, et ce qui ne sort jamais du poste. Pour l'intérieur du
micro-LLM, voir [micro_llm_recap.md](micro_llm_recap.md) ; pour le format de son
descripteur, [micro_llm.md](micro_llm.md).

---

## 1. En une phrase

Un **agent vocal full-duplex francophone** : il t'écoute en continu, sait **qui**
parle, te répond à voix haute, et se laisse couper au milieu d'une phrase. Tout
ce qui touche à ta voix — écoute, transcription, identification, synthèse —
reste sur ta machine. Seul le contenu de l'échange part vers le cerveau que tu
as choisi, et seulement si tu en as choisi un.

---

## 2. Le tour de parole

```
   tu parles  →  VAD  →  transcription  →  qui parle ?  →  cerveau  →  voix
                  ↑                                          ↓
                  └──────────  tu le coupes  ←───────────────┘
```

**Il attend que tu aies fini.** Le silence seul ne suffit pas : un
*turn-detector* sémantique juge si ta phrase est terminée. « Je voudrais… »
suivi d'un blanc ne déclenche rien, il te laisse reprendre.

**Tu peux le couper.** Dès que tu parles pendant qu'il parle, la synthèse se met
en pause — puis il décide : soit tu poursuivais vraiment, et il s'arrête ; soit
c'était une approbation (« oui », « d'accord »), et il reprend là où il en
était, sans t'avoir fait perdre la fin de sa phrase.

**Il ne se coupe pas lui-même.** Sa propre voix captée par le micro est
reconnue et écartée — mais uniquement pendant qu'il parle réellement.

**Quand il travaille en silence**, ta parole n'interrompt rien : elle est mise
en **file** et traitée ensuite. Un bouton force la coupure si tu ne veux pas
attendre, un autre vide la file.

---

## 3. Qui parle

**Un carnet de voix par microphone.** Chaque interlocuteur y est une *signature*
vectorielle, pas un enregistrement — rien d'audio n'est conservé. Changer de
micro propose de reprendre un carnet existant.

**Trois droits de parole**, réglables voix par voix :

| Rôle | Ce que ça veut dire |
|---|---|
| **active** | parle librement, peut initier et interrompre |
| **partielle** | n'est prise en compte que si une voix active l'a invitée dans l'échange |
| **ignorée** | détectée, jamais transmise |

**Plusieurs personnes dans un même énoncé** : la diarisation découpe l'audio par
locuteur et transcrit chaque segment séparément, en identifiant qui dit quoi.

**Une voix inconnue** n'est ni ignorée ni transmise : elle est **suivie**. Sa
signature s'affine à chaque tronçon, les tronçons déjà retenus sont revérifiés,
et après quelques secondes de parole stable elle est proposée à l'enrôlement —
automatiquement ou sur confirmation, selon ton réglage. Sans activité, elle est
oubliée.

**La voix de l'assistant** figure au carnet pour être écartée. Si elle n'a
jamais été entendue au micro, sa signature est calculée sur un échantillon
synthétisé.

---

## 4. Les deux cerveaux

L'application en fait tourner **deux**, configurés indépendamment.

### Le cerveau vocal — celui qui te répond

| Choix | Ce que ça implique |
|---|---|
| **Aucun** | transcription et identification seules. Rien ne sort du poste, aucune synthèse. |
| **Claude** | Agent SDK, forfait Max ou clé API. Mode agentique optionnel (outils, code, navigateur). |
| **M365 Copilot** | piloté dans Edge, avec ta session. Sait recevoir des pièces jointes. |
| **llama.cpp** | un GGUF chargé dans l'application. Tout reste local. |
| **Serveur OpenAI** | llama-server, LM Studio, Ollama… L'interface vérifie si l'URL est bien locale avant de promettre quoi que ce soit. |
| **Simulé** | réponses bateau, pour éprouver la chaîne audio sans modèle. |

### Le micro-LLM — celui qui ne parle jamais

Toujours **local**. Il automatise ce que tu pourrais faire à la main, et relie
le cerveau vocal à tes sources de données.

| Source | À la main | Par la voix |
|---|---|---|
| Presse-papier texte | bouton 📥 | « regarde mon presse-papier » |
| Presse-papier image | bouton 📥 | « regarde ma capture » |
| Écran | bouton 📸 | « regarde mon écran » |
| Fichier | glisser-déposer | « regarde le rapport de mars » |

Il **filtre aussi les autorisations** que réclame le cerveau vocal : une lecture
anodine passe sans te déranger, une écriture ou une commande destructrice
remonte jusqu'à toi.

Si les deux cerveaux pointent le **même fichier GGUF**, il n'est chargé qu'une
fois. Le placement GPU/RAM est calculé d'après la VRAM réellement libre : sur
une machine plus modeste, les composants basculent en RAM système au lieu de
planter.

---

## 5. Ce que tu pilotes pendant la session

Barre du haut, à droite. Chaque bouton dit son état par son icône.

**Autorisations** — ce que l'agent a le droit de percevoir :

| | Raccourci | |
|---|---|---|
| 🎙️ / 🔇 | `Ctrl+Espace` | micro coupé à la source |
| 📋 / 🚫 | `Ctrl+Maj+V` | lecture du presse-papier **texte** |
| 🖼 / 🚫 | `Ctrl+Maj+I` | lecture des **images** copiées |
| ✍ / 🚫 | `Ctrl+Maj+C` | **écriture** dans le presse-papier |
| 🖥 | `Ctrl+Maj+E` | mode de capture d'écran (4 états) |

Lecture texte, lecture image et écriture sont **trois autorisations séparées** :
l'une expose ce que tu fais, l'autre écrase ce que tu gardais.

**Actions immédiates** :

| | Raccourci | |
|---|---|---|
| 📥 | `Ctrl+Maj+J` | joindre le presse-papier maintenant (clic droit : oublier) |
| 📸 | `Ctrl+Maj+S` | capturer l'écran maintenant |
| ⏭ | `Échap` | passer la fin de la réponse, comme si tu l'avais écoutée |
| ⏹ | `Ctrl+Entrée` | couper le tour en cours et vider ce qui bloque |
| 🔁 | | reconnecter le cerveau sans perdre la session |
| 🗑 | | vider la file d'attente |
| ▾ | `Ctrl+Maj+M` | réduire dans la zone de notification |

Le badge de 📥 porte le compte de ce qui partira avec ta prochaine phrase.

### Réduit dans la zone de notification

`▾` retire la fenêtre de la barre des tâches : il ne reste qu'une pastille en
bas à droite. **La session, elle, continue** — la première fois, une bulle te le
dit, pour que personne ne croie avoir fermé un outil qui écoute encore.

Le bouton `_` de Windows fait la même chose : réduire, c'est vouloir de la
place, pas laisser une vignette de plus en bas.

La pastille prend la couleur de l'état (vert = à l'écoute, orange = l'agent
parle, rouge = erreur) et se **barre de rouge dès que le micro est coupé** :
c'est la seule chose qu'on veut vérifier d'un regard.

Le clic droit ouvre un menu qui reprend **les mêmes commandes que la barre**, et
sous les mêmes conditions : une action grisée dans la fenêtre l'est aussi dans
le menu. Les bascules y sont libellées à l'impératif — « Désactiver le micro »
quand il est ouvert, « Activer le micro » quand il est coupé — pour qu'on ne
puisse pas confondre l'état affiché et l'effet du clic.

Une seule chose te ramène de force : une **demande d'autorisation**. Sans
réponse elle expirerait en refus, donc la fenêtre se rouvre et l'agent te
prévient. Quitter pour de bon se fait par « Quitter » dans ce menu ; la croix de
la fenêtre, elle, ferme toujours l'application.

Sans la bibliothèque `pystray`, tout reste utilisable : `▾` se contente alors de
minimiser la fenêtre normalement.

### Les quatre modes de capture d'écran

| | Comportement |
|---|---|
| 🚫 | désactivée |
| 🖥 | plein écran, immédiat, sans validation |
| 🖥✓ | plein écran, puis **aperçu à valider** avant l'envoi |
| ✂ | **sélection à la souris**, `Échap` pour annuler |

La capture est prise *avant* la sélection : tu choisis ta zone sur une image
figée, et la fenêtre de sélection ne peut pas se photographier elle-même. Si tu
préfères le raccourci de ton système, la capture arrive **par le presse-papier**
— même canal, rien à configurer.

---

## 6. Les onglets

| Onglet | Ce qu'on y règle |
|---|---|
| 💬 **Principal** | la conversation, la ligne de prompt écrite, le glisser-déposer de fichiers |
| 🎧 **Périphériques** | micro et sortie audio, sensibilité (avec jauge de niveau en direct), bips de transition, mode casque |
| 🧠 **Modèles** | le cerveau vocal et sa connexion, le micro-LLM, Whisper, la synthèse et sa voix, le mode hors ligne |
| 🔧 **Micro-LLM** | quand il intervient, ce qu'il a le droit d'appeler, confirmation et vocalisation par outil, garde-fous |
| ✋ **Barge-in** | les seuils d'interruption et de fin de tour |
| 🤖 **Agentic** | mode outillé, dossier de travail, interlocuteurs, moniteur des agents en cours |
| 📜 **Journal** | la trace technique |

Un **mode simple** masque les onglets et réglages fins ; le mode expert les
révèle. Les seuils de barge-in et de diarisation s'appliquent **à chaud**, sans
redémarrer la session — le modèle, la synthèse et les périphériques, non.

---

## 7. Confidentialité

Conçu pour un poste où passent des données sensibles.

- **Télémétrie coupée** en permanence, avant même le chargement des
  bibliothèques. Un **mode hors ligne strict** interdit toute requête vers
  Hugging Face : les modèles doivent déjà être là.
- **Le presse-papier n'est ouvert que si une règle l'attend.** Le surveillant ne
  consulte qu'un compteur de modifications, qui ne divulgue rien. Le type
  (texte / image) se lit sans ouvrir.
- **Images** — `describe` : décrite localement, aucun pixel ne sort ; `redact` :
  caviardée localement ; `off` : transmise telle quelle.
- **Documents** — `introspect` : seul un résumé remonte ; `anonymize` ; `off`.
  Choisir un régime protecteur **relève automatiquement** le cran de
  confidentialité.
- **Si un filtre ne peut pas s'appliquer, le document n'est pas transmis** —
  pas même par son chemin, sans quoi un cerveau agentique n'aurait qu'à
  l'ouvrir.
- **Un modèle n'est pas un dispositif de sécurité.** Mesuré : à qui on demande
  un résumé « sans donnée personnelle », un 7B recopie le nom du patient et sa
  date de naissance. Un **caviardage mécanique** repasse donc derrière lui, en
  pur code : dates, numéros longs, courriels, téléphones, patronymes en
  capitales. Il n'attrape pas un prénom isolé — pour un document réellement
  sensible, la seule protection sûre reste de ne pas l'envoyer.
- **Autorisations** : en interface, chaque action sensible du cerveau vocal est
  confirmée. Le micro-LLM peut filtrer en amont ce qui est anodin, mais toute
  défaillance retombe sur toi — jamais sur une autorisation implicite.

---

## 8. Ce qu'il produit

| Où | Quoi |
|---|---|
| `agent_workspace/conversations/` | un fichier par session, tour par tour |
| `agent_workspace/captures/` | les captures d'écran |
| `agent_workspace/presse/` | les images venues du presse-papier |
| `agent_workspace/depots/` | les fichiers que tu déposes |
| `<voices_dir>/signatures-<micro>.npz` | le carnet de voix |
| `voice_agent.config.json` | **tous** les réglages, partagés entre l'interface et la ligne de commande |
| `micro_llm.json` | le comportement du micro-LLM, éditable à la main |

Le journal de conversation permet de **reprendre une session** : la précédente
est réinjectée dans le contexte au démarrage.

---

## 9. Assistance sur outil

Le micro-LLM peut te **guider dans une application** en suivant une
documentation semi-formelle : il ouvre l'onglet concerné, met le champ en
évidence, explique, puis *propose* une valeur — jamais il ne l'impose.

VocalAgent n'est qu'un outil parmi d'autres : toute application décrite dans
`docs/tools/*.md` devient assistable. Pour l'application elle-même, le contrôle
est direct ; pour une application tierce, il passera par Playwright ou
pyautogui avec un modèle de vision pour repérer les éléments à l'écran — **cette
partie n'est pas encore implémentée**.

Une **politique d'escalade** décide quand le gros LLM est sollicité : jamais
(100 % local), à la demande du micro-LLM quand il bloque, ou à chaque tour.

---

## 10. Limites connues

- **Non branchés** : accès aux courriels, contrôle d'applications tierces,
  recherche web. Décrits et validés, mais le moteur les journalise comme
  indisponibles plutôt que de faire croire à une action.
- `gros_llm.demander` **passe le relais** sans récupérer la réponse : le
  micro-LLM ne peut pas enchaîner sur ce que le grand modèle a dit.
- **Vision et arbitrage demandent des qualités opposées.** UI-TARS voit
  remarquablement bien (repérage à 2 px près) mais raisonne mal ; un modèle
  *coder* produit des appels de fonction irréprochables mais ne voit rien. Un
  seul emplacement de micro-LLM existe aujourd'hui : il faut choisir, ou passer
  par un VLM généraliste.
- **Latence du micro-LLM** : ~2 s pour une décision d'autorisation, 3–7 s pour
  une montée presse-papier, ~9 s pour décrire un écran. Des pré-filtres en pur
  code évitent de le consulter sur les tours qui ne le concernent pas — une
  demande sans rapport coûte 0 s.
- **Windows** pour le presse-papier et la capture (ctypes / Pillow). La
  sélection de zone, elle, est en Tk et donc portable.
