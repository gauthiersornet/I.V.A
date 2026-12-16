# Briefing — l'envoi spéculatif : faire réfléchir le modèle pendant qu'on attend la fin du tour

*Rédigé le 2026-12-02, à partir de ce qui a été mesuré dans ComDecodeAgent
(`C:\IA\ComDecodeAgent`). Rien de ceci n'a été éprouvé dans IVA : c'est un
**cahier des charges**, pas la règle. La règle ira dans `flux_des_chunks.md` et
`scellement_en_vol.md` une fois le comportement posé et mesuré en séance.*

---

## 0. L'idée en une phrase

Aujourd'hui, IVA **attend d'être sûr** que l'utilisateur a fini avant de
solliciter le modèle, et les deux attentes **s'additionnent**. On propose
d'**envoyer ce qui a été dit dès 1 s de silence**. Si l'utilisateur
**reprend**, on interrompt seulement la **réponse** (encore muette), et la
**suite** part comme un message de plus : le modèle répond au fil entier. **La
voix ne parle qu'une fois le tour confirmé**, par les règles actuelles, qui ne
changent pas. Le temps de réflexion du modèle se cache derrière l'attente de
confirmation.

C'est le principe d'un ampli classe A : tout reste polarisé et prêt, on ne
paie pas la mise en route à chaque tour.

---

## 1. Ce qui se passe aujourd'hui

Réglages lus dans `config.json` du poste le 2026-12-02 :

| Réglage | Valeur | Effet |
|---|---|---|
| `core.silence_ms` | 2500 | l'écouteur ferme le segment après 2,5 s de silence, plus tard si le détecteur de fin de tour le **prolonge** (`Ecouteur._prolonger`) |
| `core.rassemblement_ms` | 3000 | le rassembleur retient la phrase 3 s de silence avant `Chaine._livrer` (relevé à `silence_ms + 0,2 s` s'il est plus court : `_patience_reelle`) |
| `core.rassemblement_inacheve_ms` | 8000 | **8 s** si la phrase semble inachevée (`_phrase_inachevee` : forme, chute des derniers jetons, détecteur de fin de tour) |
| `ai.claude.config.effort` | `high` | le modèle réfléchit longtemps avant son premier mot |
| `core.voix_avant_texte` | `True` | le texte n'apparaît qu'avec la voix : on ne voit jamais la vitesse brute du modèle |

La chaîne, dans l'ordre, **en série** :

```
fin de la parole
  → silence_ms (2,5 s), voire plus si prolongé            micro.py   Ecouteur
  → transcription Whisper                                  chaine.py  _transcrire
  → rassembleur jusqu'à 3 s de silence (8 s si inachevée)  rassemblement.py
  → Chaine._livrer → _sur_phrase → tour                   chaine.py → fenetre.py → orchestrateur.tour()
  → le modèle réfléchit (Fable, effort high)               AIConnector/claude
  → première phrase entière → synthèse → voix             orchestrateur.Bouche, parole.Pipeline
```

**Le premier mot entendu arrive donc au plus tôt environ 3 s + temps du
modèle + synthèse après la fin de la parole, et 8 s + … quand la phrase
semble inachevée.** Whisper (turbo, faisceau 5, carte graphique) n'est pas en
cause : il est identique dans ComDecode, et il y prend environ 0,2 s par phrase.

---

## 2. Ce qui a été mesuré dans ComDecode (la référence)

ComDecode est un copilote d'appel : deux flux (micro et loopback du casque),
faster-whisper turbo sur la carte graphique, Claude Agent SDK, interface
tkinter calquée sur IVA. Il ne parle jamais : il affiche des suggestions.

- Fin de prise de parole à **700 ms** de silence, transcription en 0,2 s,
  **envoi au modèle 0,1 s après**.
- Si une nouvelle prise de parole arrive **pendant que le modèle réfléchit et
  n'a encore rien écrit**, on interrompt sa **réponse**
  (`ClaudeSDKClient.interrupt()`) et on lui envoie **la nouvelle prise de
  parole** : les précédentes sont déjà dans son historique. **S'il a commencé à
  écrire, on le laisse finir**, puis la suite part aussitôt. Sans cette borne,
  dans une conversation animée, il ne finit jamais rien.
- Mesuré avec le vrai Claude (Fable 5.2) : suggestions **2 s** après la fin de
  la parole ; deux interruptions sur quatre phrases rapprochées, invisibles pour
  l'utilisateur. La réponse interrompue disparaît de l'écran sans laisser de
  trace.
- Code de référence : `ComDecodeAgent/app/agent.py` (`segment`, `vider`,
  `_interrompu`) et `app/fenetre.py` (`_tempo`, `_rep_fin`).

**Ce qui ne se transpose PAS tel quel** : ComDecode peut se tromper sur la fin
d'une phrase sans conséquence, puisqu'il ne parle pas. IVA parle et agit sur le
poste. D'où les garde-fous du § 3.

---

## 3. Ce qui est décidé

Décisions de Gauthier. Elles ne se rediscutent pas ici.

1. **Seuil : 1 s de silence** (et non 0,7 s comme dans ComDecode). Nouveau
   réglage `speculation_ms`, défaut **1000**.
2. **C'est la détection de fin de parole qui déclenche tout le reste.** La
   « confirmation du tour », dans ce document, c'est elle : la règle actuelle,
   **inchangée** (`silence_ms`, rassembleur, `_phrase_inachevee`). Deux
   régimes, et une seule bascule :
   - **avant** la fin de parole : la réponse est **retenue** (muette, outils
     garés) et **interruptible** à chaque reprise (décision 3) ;
   - **à partir de** la fin de parole : on **attend la réponse de Claude et on
     la laisse terminer**. Ce mécanisme ne l'interrompt plus. Puis vient la
     **synthèse vocale**, selon le régime de lecture actuel d'IVA.
   On ne gagne que le temps du modèle, sans prendre aucun risque de couper la
   parole.
3. **On n'annule jamais un message, on interrompt une réponse.** Ce qui a été
   envoyé reste envoyé. Si l'utilisateur reprend la parole, on interrompt la
   réponse en cours (muette, puisque le tour n'est pas confirmé), et **la
   suite part comme un message de plus**, à la pause de 1 s suivante. Le modèle
   répond **avec les messages suivants**, sur tout le fil.
   **On arrête bien la génération, toujours, dès la reprise**, même si la
   réponse a commencé à s'écrire, puisqu'elle est muette. C'est aussi une
   économie : le message déjà envoyé reste dans la session, son
   **préremplissage** (la lecture de l'entrée par le modèle) est acquis et sera
   relu depuis le cache au message suivant. Ce qu'on coupe, c'est la
   **génération**, et ce sont les **tokens de sortie qui coûtent le plus
   cher**. Une réponse qu'on sait déjà dépassée ne doit pas en consommer un de
   plus.
4. **C'est un mode activable, activé par défaut.** Une case `envoi_speculatif`
   cochée d'origine. Décochée, IVA se comporte exactement comme aujourd'hui.
5. **Copilot ne le supporte pas.** Pour un connecteur qui ne déclare pas la
   capacité (§ 4.6), la case n'a aucun effet, et l'onglet le dit plutôt que de
   laisser croire que le mode est actif.
   > **Révisé le 2026-12-13 — voir § 8.2.** Copilot est inclus : les envois
   > successifs restent dans la conversation, on arrête la génération et on
   > renvoie la suite.

Cohérent avec `briefing_tour_decouple.md`, décision 1 : « Pas de fusion. Le
second message ne recopie pas le premier : le modèle l'a déjà dans son
historique. Il part seul, étiqueté. »

---

## 4. Ce qu'il faut construire

### 4.1 Le déclencheur (capture)

`Ecouteur` compte déjà le silence en temps audio (`_compter_le_silence`,
`silence_s`). Il faut **un événement de plus, sans fermer le segment** :

- à `speculation_ms` de silence, une seule fois par pause :
  `sur_envoi_anticipe(audio, depuis, jusqu_a)`. L'audio parlé **depuis le
  dernier envoi** (ou depuis le début du segment pour le premier), avec ses
  bornes dans le segment ;
- à la reprise de la parole après cet événement : `sur_reprise()`.

Le segment continue de vivre exactement comme aujourd'hui : il se fermera à
`silence_ms`, ou se prolongera. **Aucune règle de capture ne change.**

**La coupure tombe toujours dans un silence d'au moins 1 s : aucun mot n'est
à cheval.** On transcrit donc chaque morceau **seul**, sans recouvrement, et
la suite ne répète jamais le début. Pas besoin de comparer des textes.

> À vérifier avant de coder : `Ecouteur._texte_du_tampon` et le flux des
> chunks (`docs/flux_des_chunks.md`). Si le segment est déjà transcrit au fil
> de la parole, le texte de chaque morceau est presque gratuit. Sinon, une
> transcription coûte environ 0,2 à 0,3 s avec le turbo sur la carte graphique.

### 4.2 Le tour retenu (orchestrateur et fenêtre)

Le premier morceau ouvre un tour dans un état **retenu** :

- **La bouche est muette** : la `Bouche` reçoit les phrases mais **ne les verse
  pas** au pipeline de lecture. Elle les tient jusqu'à la confirmation.
- **L'affichage est retenu** : rien dans le fil, ou une ligne grisée « 💭
  prépare une réponse… ». À trancher, § 5.
- **Les outils sont garés** : tout appel d'outil, du corps ou du SDK, attend
  la confirmation. La porte sait déjà garer un appel (`pont.Canal.garer`, hook
  `PreToolUse`). Il faut un motif d'attente de plus : « tour pas encore
  confirmé ». **Aucun outil ne s'exécute avant la confirmation**, lecture
  comprise, pour ne pas avoir à défaire quoi que ce soit.

### 4.3 La reprise : interrompre la réponse, envoyer la suite

À `sur_reprise()` :

1. `connecteur.interrompre_tour()` (existe déjà : `contrats.py`,
   `claude/mod.py`), **immédiatement**, que la réponse ait commencé à s'écrire
   ou non (décision 3 : chaque token généré après la reprise est payé pour
   rien). **Le message, lui, reste dans l'historique.**
   ⚠ Différence voulue avec ComDecode, qui laisse finir une réponse déjà en
   train de s'écrire : là-bas, elle s'affiche à l'utilisateur. Ici, elle est
   retenue, et personne ne la verra.
2. La bouche **jette** ce qu'elle tenait : rien n'a été prononcé.
3. Les appels garés sont **libérés en refus** (`Canal.liberer("réponse
   interrompue : l'utilisateur continue")`). Un gestionnaire abandonné
   bloquerait la session SDK.
4. L'affichage retenu disparaît **sans trace** (même règle que ComDecode
   `_rep_fin`).

À la pause de 1 s suivante, `sur_envoi_anticipe` livre **la suite** (l'audio
depuis le dernier envoi). Elle part comme un nouveau message du même tour
retenu, avec une étiquette posée par l'application (gabarit, comme
`entete_envoi`) :

    [Suite de mon message précédent, que j'ai continué pendant que tu
     réfléchissais. Réponds à l'ensemble.]

Le modèle a le début dans son historique, et peut-être le début de sa réponse
interrompue. Il répond **sur tout le fil**, ce qui rend l'hésitation utile : il
sait par où l'utilisateur est passé.

Si l'utilisateur reprend plusieurs fois, chaque reprise interrompt la réponse
en cours, et chaque pause de 1 s envoie une nouvelle suite. **Il n'y a jamais
plus d'une réponse en vol.**

### 4.4 La détection de fin de parole : adopter, laisser terminer, faire parler

Quand le rassembleur livre (`Chaine._livrer`), la fin de parole est détectée
et le tour est confirmé. **C'est la bascule de la décision 2** : à partir
d'ici, la réponse n'est plus interrompue par ce mécanisme. On attend qu'elle se
termine, et la voix la lit (régime de lecture actuel). Une parole entendue
ensuite relève du barge-in et du « potentiel complément »
(`briefing_tour_decouple.md`), pas de ce briefing. Trois cas :

| Situation | Geste |
|---|---|
| aucun envoi anticipé | comme aujourd'hui |
| **tout a déjà été envoyé** (personne n'a reparlé depuis le dernier envoi) | **adopter** : la bouche verse ce qu'elle tenait et lit la suite au fil de l'eau, les outils garés sont relâchés vers la porte, l'affichage se libère |
| il reste de l'audio pas encore envoyé (cas limite : le rassembleur a fusionné un autre morceau, ou la confirmation tombe avant la pause de 1 s) | interrompre la réponse, envoyer ce reste comme une **suite** (§ 4.3), **puis** confirmer : la réponse qui vient n'est plus retenue |

La décision se prend sur **l'audio**, pas sur le texte : y a-t-il de la
parole après la dernière borne envoyée ?

**Ce qui part au journal de conversation et à l'écran côté utilisateur,** c'est
la phrase entière telle que le rassembleur la livre, comme aujourd'hui. Le
découpage en morceaux ne concerne que le modèle.

### 4.5 Par connecteur

| Connecteur | Envoi anticipé | Pourquoi |
|---|---|---|
| `claude` | **oui** | `interrupt()` natif, et les messages restent dans la session : c'est le comportement voulu (décision 3) |
| `local` (llama.cpp) | **oui** | on tient soi-même le contexte : un message de plus, une génération qu'on arrête |
| `copilot` | ~~non~~ **oui, sous conditions (§ 8.2)** | révisé le 2026-12-13 : l'arrêt passe par le bouton de la console, moins vif que `interrupt()` |

Le corps ne connaît aucun connecteur par son nom : la capacité se **déclare**
dans le manifeste (par exemple `"envoi_anticipe": true`) et se lit, comme le
reste.

### 4.6 Les réglages

- `speculation_ms` : entier, défaut 1000, **vif**.
- Une case `envoi_speculatif`, **cochée par défaut** (décision 4). Décochée,
  le comportement est strictement celui d'aujourd'hui : c'est aussi le filet si
  une séance révèle un défaut.
- Avec un connecteur sans la capacité (Copilot), la case est **grisée avec son
  motif**, comme tout ce qui manque dans IVA : « le cerveau actif ne sait pas
  interrompre une réponse ».

---

## 5. Ce qui reste à trancher, par Gauthier

1. **Envoyer quand la phrase semble inachevée ?** (fin sur un connecteur,
   chute des derniers jetons, détecteur de fin de tour). *Proposition : oui. Un
   envoi ne coûte qu'un appel, et si la confirmation tombe à 8 s, la réponse est
   prête depuis longtemps. Mais c'est là que les reprises seront les plus
   nombreuses : à mesurer.*
2. **Afficher le tour retenu ?** Rien, ou une ligne grisée « 💭 prépare une
   réponse… ». *Proposition : la ligne grisée. Elle dit que quelque chose se
   passe, sans rien promettre.*
3. **Quel effort pour le modèle ?** Avec `high`, la réflexion dépasse souvent
   la fenêtre de confirmation (environ 2 s entre 1 s et 3 s de silence), et le
   gain s'en trouve réduit. *Proposition : mesurer d'abord avec `high`, puis
   avec `medium`.*

### Articulation avec `briefing_tour_decouple.md`

Sa décision 4, **« On n'interrompt pas le modèle »**, porte sur une réponse à
un tour **confirmé**, que l'utilisateur entend. Ici, on n'interrompt qu'une
réponse **retenue**, que personne n'a entendue. **À confirmer par Gauthier**,
parce que les deux mécanismes se croiseront : un envoi anticipé peut partir
pendant que la réponse précédente se lit encore. *Proposition : pas d'envoi
anticipé tant qu'une lecture est en cours. La parole entendue pendant une
lecture relève du barge-in et du « potentiel complément », pas de ce
briefing.*

---

## 6. Mesures à poser dans le journal de session

Par tour : `t_fin_parole`, `t_premier_envoi`, `t_confirmation`,
`t_premier_token`, `t_premier_son`, le nombre de suites envoyées (donc de
réponses interrompues) et le coût. Le gain attendu est
`t_premier_son(après) - t_premier_son(avant)`. Il se lit sur ces lignes, pas sur
une impression.

---

## 7. Ordre de travail proposé

1. **§ 6 seul** : les horodatages, sans changer aucun comportement. Une séance
   de référence « avant ».
2. **§ 4.1** : l'événement dans `Ecouteur`, journalisé, sans rien envoyer. Il
   permet de compter combien de fois il aurait tiré, et combien de fois la
   parole a repris.

> **Étapes 1 et 2 posées le 2026-12-13.** `core/reactivite.py` (l'instrument),
> `speculation_ms` au schéma, `Ecouteur._annoncer_la_pause` /
> `_reprise_de_parole`, et les quatre sites qui datent les instants : la chaîne
> (fin de parole, confirmation), l'orchestrateur (envoi, premier jeton), le
> lecteur (premier son). Banc : `tests/etape32_mesures_reactivite.py`.
> **Le comportement de l'application n'a pas changé** : le critère qui le tient
> conduit deux écouteurs sur la même suite de trames, l'un observé, l'autre nu,
> et exige les mêmes segments aux mêmes trames.
>
> Reste pour l'étape 3 : la séance de référence « avant » n'est pas encore
> relevée. Elle se lit dans `workspace/journal/session-*.jsonl`, lignes
> `"quoi": "reactivite"`.
>
> **Point du § 4.1 tranché par le code, et il change le coût de l'étape 3.**
> Voir le § 8.4.
3. **§ 4.2 à 4.4** derrière la case `envoi_speculatif`, connecteur `local`
   d'abord, puis `claude`. La case reste **décochée pendant le
   développement**. Elle ne passe cochée par défaut (décision 4) qu'une fois
   les bancs verts et la séance « après » mesurée.
4. **§ 4.5** : la capacité dans les manifestes, Copilot exclu.
5. Séance « après », comparaison des mesures, puis les points du § 5.

### Bancs

À créer :

- phrase d'un seul tenant : un envoi à 1 s, réponse adoptée à la confirmation,
  **aucun son avant**, son juste après ;
- reprise de la parole à 1,5 s : réponse interrompue **à l'instant de la
  reprise**, y compris si elle avait commencé à s'écrire (plus aucun token
  reçu après l'interruption), aucun son, **aucun outil exécuté**. À la pause suivante, **la suite seule** part en second message,
  avec son étiquette, **sans répéter le début** ; la réponse finale porte sur
  les deux ;
- trois reprises dans la même phrase : trois suites, jamais plus d'une réponse
  en vol ;
- outil demandé avant la confirmation : garé, exécuté seulement après,
  refusé si la réponse est interrompue ;
- ⏹ pendant un tour retenu : tout s'arrête, rien n'est garé à vie ;
- connecteur sans la capacité : comportement strictement identique à
  aujourd'hui.

Existants à tenir verts : étapes 4 (orchestrateur), 6 (connecteurs), 14
(barge-in), 15 (qui parle), 26 (arbitrage vocal), 31 (instantané et veille), et
tout ce qui touche `rassemblement.py`.

---

## 8. Ajouts du 2026-12-13

*Après lecture du code de ComDecodeAgent (`app/agent.py`, `app/audio.py`,
`app/transcription.py`, `app/fenetre.py` `_tempo`) et arbitrage oral de
Gauthier. Rien de ceci n'est éprouvé dans IVA.*

### 8.1 Deux gardes que ComDecode tient, et que le § 4.3 ne disait pas

1. **La suite ne part qu'après la clôture du tour interrompu.** `interrupt()`
   n'est pas instantané : ComDecode empile ce qui arrive (`Agent.attente`) et
   ne renvoie qu'à la réception du `ResultMessage` du tour coupé
   (`_traiter` → `vider()`). Le § 4.3 dit « à la pause de 1 s suivante, la
   suite part » : si cette pause tombe **avant** la clôture, deux tours se
   chevauchent dans la même session. Il faut donc une **file** côté corps :
   la suite s'y pose, et c'est la `Fin` du tour interrompu qui la fait partir
   — tout ce qui s'est accumulé entre-temps part **en un seul message**.
   Et puisque la `Fin` n'est pas promise (contrat d'adaptateur, REPRISE
   § 2.2), la file a un **délai de garde** : passé ce délai sans `Fin`, on le
   dit au journal et on envoie quand même.
2. **Rien ne part tant qu'une transcription est en cours.**
   (`Transcripteur.au_travail`.) Sans cette garde, la dernière phrase manque
   au lot et part seule juste derrière, pour une interruption de plus.

Banc à ajouter : reprise puis pause **avant** la `Fin` du tour interrompu →
un seul tour en vol à tout instant, et la suite part entière à la `Fin`.

### 8.2 Copilot est inclus (révise la décision 5 et le § 4.5)

Décision de Gauthier : les envois successifs **restent dans la conversation**
de la console, comme chez Claude — on n'efface rien, on arrête la génération
et on renvoie la suite avec son étiquette. Ce qui est propre à Copilot, et à
éprouver sur la vraie console avant de cocher la capacité dans son manifeste :

- **Le bouton d'arrêt n'apparaît pas tout de suite**, et il occupe le même
  emplacement que l'envoi (REPRISE § 1.1). Une reprise qui tombe avant son
  apparition doit **attendre le bouton, puis arrêter** — jamais presser
  Entrée dans une génération.
- **L'arrêt doit être confirmé** (`JS_BOUTON_ENVOI` ne rend plus `génère`)
  avant de poser la suite : c'est la garde 8.1.1, lue sur la page.
- **Chaque message coûte une frappe et une scrutation.** À mesurer : le
  temps entre la reprise et la console de nouveau prête. S'il dépasse la
  pause de 1 s, les suites s'empilent dans la file et partent en lot — ce qui
  est le comportement voulu, pas un défaut.
- Copilot n'a pas de boucle d'outils native : la question des outils garés
  (§ 4.2) se réduit au protocole textuel.

### 8.3 Ne pas confondre : interrompre l'AGENT, interrompre la SYNTHÈSE

Ce briefing n'interrompt que l'**agent**, et seulement sur une réponse
**retenue** que personne n'a entendue. Couper ou mettre en pause la
**synthèse** d'une réponse déjà générée est un autre geste : il ne doit ni
arrêter ni vider l'agent, qui a fini. C'est l'objet de
`briefing_tour_decouple.md` (bouche qui survit au tour, enveloppe
« potentiel complément », outil `voix.vider` par lequel le modèle fait jeter
ce qui reste à lire).

**État relevé dans le code le 2026-12-13 : ce second briefing n'est pas
codé.** Ni `voix.vider`, ni `etat_de_lecture`, ni l'enveloppe n'existent dans
`core/` ; `interrompre_tour()` n'a qu'un appelant, le ⏹
(`fenetre.py`) ; `Orchestrateur.tour()` attend toujours `bouche.fermer()` ;
`_en_attente` n'a qu'une place. Le palier pause (`bargein_pause_ms`) existe,
lui.

Conséquence pour l'ordre de travail du § 7 : les étapes 1 et 2 (mesures,
événement journalisé) ne dépendent de rien. **L'étape 3 suppose le découplage
du tour (`briefing_tour_decouple.md` § 3.1 et 3.2) posé avant**, sans quoi une
suite envoyée pendant une lecture attend la fin de cette lecture.


### 8.4 Le point laissé ouvert au § 4.1, tranché par le code (2026-12-13)

> « Si le segment est déjà transcrit au fil de la parole, le texte de chaque
> morceau est presque gratuit. Sinon, une transcription coûte environ 0,2 à
> 0,3 s avec le turbo sur la carte graphique. »

**Réponse : non, pas au fil de la parole — et le morceau ne sera pas gratuit.**
Lu dans `core/voix/micro.py` :

- `Ecouteur._texte_du_tampon()` appelle `self._lire(self._audio())`, et
  `_audio()` est `np.concatenate(self._tampon)` : **tout le tampon depuis le
  début du segment**, pré-roll compris. Il n'existe nulle part de décodage
  incrémental ni de décodage par plage.
- Ce décodage ne se produit que dans `_prolonger()`, c'est-à-dire **dans la
  pause**, et seulement quand `_trames_silence` a atteint `trames_pour_clore`
  — `silence_ms`, **2500 ms** sur ce poste. Jamais pendant la parole.
- Il est de plus conditionné à `_trames_parole ≥ trames_minimum` (400 ms) et à
  `_cache_voix[1][0]` (la voix a le droit de parole).
- Le cache (`_cache`, clé = nombre de trames de PAROLE) sert exactement une
  fois : `_fermer()` le réemploie si la parole n'a pas changé. Il **ne survit
  pas** à la fermeture, et sa clé n'identifie pas une plage.
- `decode_mode` de `docs/flux_des_chunks.md` § 4.2 et § 8 (`streaming` contre
  `burst`) **n'existe pas dans le code** : aucune occurrence dans `core/`,
  `MCP/`, `AIConnector/` ni dans `config.json`. C'est une règle écrite, pas une
  règle posée.

**Conséquences pour l'étape 3.**

1. La pause observée (1 s) tombe **1,5 s avant** le seul décodage existant
   (2,5 s). À l'instant de l'annonce, **aucun texte n'est disponible** : le
   morceau devra être transcrit pour lui-même. Compter 0,2–0,3 s par morceau,
   et non « presque gratuit ».
2. Ce décodage-là sera **en plus**, pas à la place : celui de `_prolonger` et
   celui de `_fermer` restent nécessaires (le second réemploie le cache du
   premier). Une phrase en trois morceaux coûtera trois décodages de morceau
   **plus** le décodage du segment entier.
3. Le morceau se décode **seul, sans recouvrement** : la coupure tombe dans un
   silence d'au moins 1 s, donc aucun mot n'est à cheval. C'est ce que les
   bornes de `sur_envoi_anticipe` garantissent déjà (étape 2) — elles se
   suivent sans trou, mesuré par `etape32`.
4. Si l'on veut vraiment rendre le morceau gratuit, il faut poser
   `decode_mode` pour de bon et faire décoder **par plage** — c'est le sujet de
   `docs/echo_dans_le_decodage.md`, qui attend M1/M2 en séance réelle. Ce n'est
   pas un prérequis de l'étape 3 : c'en est une optimisation.

---

## 9. Ce que la première séance mesurée a changé (2026-12-15)

*Six tours relevés dans `workspace/journal/session-20261215-*.jsonl`, cerveau
Claude, effort `high`. Arbitrage oral de Gauthier le même jour.*

### 9.1 Les chiffres

| Intervalle | Mesuré | Responsable |
|---|---|---|
| fin de parole → confirmation | **8,5 à 9,6 s** sur cinq tours, 13,1 s sur le sixième | la capture |
| confirmation → envoi | 0,02 à 0,06 s | l'application |
| envoi → premier jeton | 0,5 à 2,5 s | le modèle |
| premier jeton → premier son | 1,7 à 3,8 s | la synthèse |
| **fin de parole → premier son** | **11,6 à 17,3 s** | |

- **Whisper n'est pas en cause.** La confirmation tombe à 8 s plus une
  demi-seconde : c'est `rassemblement_inacheve_ms` (8000) qui s'applique à
  presque tous les tours. Cinq phrases sur six jugées « inachevées », ce
  n'est plus un jugement : **à diagnostiquer** (§ 9.4).
- 18 pauses d'au moins 1 s repérées, 5 reprises seulement.

### 9.2 La décision 2 est révisée : la voix n'attend plus la confirmation

Avec un envoi à 1 s, la réponse serait prête à parler vers 4 à 5 s. Retenue
jusqu'à une confirmation qui tombe à 9 s, elle ne ferait gagner que le temps
du modèle. Et l'échelle d'interruption (`briefing_tour_decouple.md` § 6) est
maintenant codée : une voix partie trop tôt baisse, se met en pause, saute.
**Parler tôt n'est plus un risque, c'est un geste rattrapable.**

Décision de Gauthier : **la voix part dès que la réponse est prête.** La
bascule entre « réponse retenue » et « réponse engagée » n'est plus la
confirmation du rassembleur.

### 9.3 La nouvelle bascule : l'engagement

Deux seuils, tous deux comptés en silence depuis le dernier mot :

- `speculation_ms` (1000) : le morceau part au modèle.
- `engagement_ms` (*proposition : 2000*) : la réponse est **engagée**. Les
  outils garés sont relâchés vers la porte, et la voix peut parler dès
  qu'une phrase est prête.

| L'utilisateur reprend la parole… | Geste |
|---|---|
| avant l'engagement | la réponse est interrompue sans trace, la suite part à la pause suivante (§ 4.3, inchangé) |
| après l'engagement, **avant le premier son** | même geste : personne n'a rien entendu. Mais un outil à effet déjà parti finit, et la suite le dit |
| **après le premier son** | l'échelle d'interruption de `briefing_tour_decouple.md` § 6 |

Le rassembleur garde son rôle pour l'affichage et le journal de
conversation : la phrase entière, telle qu'il la livre. Il ne retient plus ni
la voix ni les outils quand le mode est actif.

Prérequis : le tour découplé (§ 8.3) et les deux gardes du § 8.1.

### 9.4 À diagnostiquer et à mesurer

1. **Quel critère de `_phrase_inachevee` tranche**, tour par tour : la forme,
   la chute des derniers jetons, le détecteur de fin de tour. À écrire dans
   la ligne `reactivite`.
2. **Où partent les 2 s de la synthèse** : l'attente de la première phrase
   entière, ou Kokoro lui-même. Un instant de plus au chronomètre,
   `t_premiere_phrase`.
3. **L'effort du modèle** (point 3 du § 5) : `high` coûte jusqu'à 2,5 s avant
   le premier jeton. À comparer avec `medium` sur une séance.


---

## 10. État au 2026-12-15, après l'envoi anticipé (branche `envoi-anticipe`)

Les deux temps de la directive du 2026-12-15 sont posés : les deux mots dans la
ligne `reactivite` et `t_premiere_phrase` (temps 1), puis l'envoi anticipé
complet derrière `envoi_speculatif`, décochée (temps 2). Bancs :
`tests/etape36_envoi_anticipe.py`, plus la section C-7 d'`etape32`.

### 10.1 La cause des phrases « inachevées » : la prémisse du § 9.1 est fausse

Le § 9.1 lisait « cinq phrases sur six jugées inachevées » dans les six lignes
`reactivite` du 2026-12-15. **Mesuré critère par critère, ce n'est pas la
branche à 8 s du rassembleur qui explique ces 8,5 à 9,6 s.**

- **Forme (le `…` de Whisper) — écartée.** Les cinq tours de
  `workspace/seances/20261215-115401/conversation.md` finissent par `.` ou
  `?`. `_coller` prend `inachevee` du DERNIER morceau, dont la fin *est* la
  fin du message livré.
- **Chute des derniers jetons — ne peut pas tirer du tout sur ce poste.**
  `chute_fin_de_phrase = 0.5` dans `config.json`, mais `derniere_chute` n'est
  affectée que dans `_passage_ajuste`, qui ne tourne que si
  `stt_fenetre_ajustee` est vraie — et elle est décochée. Mesuré sur huit
  tranches de six secondes d'`enregistrement_16k.wav` passées dans le vrai
  moteur : `chute = None` à chaque fois, sans même une ligne de débogage.
  **C'est un réglage inerte, pas un critère qui tranche.** Un avertissement
  nommant les deux réglages est désormais émis une fois par séance.
- **Détecteur de fin de tour — n'accuse qu'UN tour sur cinq.** `fin_de_tour`
  chargé hors ligne, seuil fr = 0,0078 ; p(fini) sur les cinq tours entiers :
  0,163 · 0,0235 · 0,0601 · 0,278 · 0,000911. Seul le cinquième passe sous le
  seuil, et il y reste sur des queues de 3, 5, 8, 12 et 20 mots.

**Le temps part donc à la CAPTURE, pas au rassemblement** : `silence_ms`
(2500) plus jusqu'à trois `eou_patience_ms` (2500) font jusqu'à 10 s de
silence avant que le segment se ferme. Deux prolongations (7,5 s) plus 1 à 2 s
de transcription couvrent exactement les 8,5–9,6 s mesurés ; trois (10 s) sont
exclues pour les cinq tours sous 9,6 s. Et là, `Ecouteur.inachevee` juge une
transcription PARTIELLE qui s'arrête au milieu d'une phrase — où le `…` de
Whisper, lui, apparaît vraiment (3 des 8 tranches d'essai).

Le journal d'une séance passée ne permettait pas de distinguer les deux
mécanismes. C'est précisément ce que les deux mots du temps 1 ajoutent.

### 10.2 Copilot : rien n'est codé, voici ce qu'il faut éprouver

`AIConnector/copilot/manifeste.json` ne déclare **pas** `envoi_anticipe` : la
case est grisée avec son motif tant que Copilot est le cerveau actif. À
éprouver sur la vraie console avant de la cocher, en plus du § 8.2 :

1. **Le bouton d'arrêt avant son apparition.** Une reprise à 1,5 s tombe
   souvent avant que le bouton existe. Mesurer le délai d'apparition, et
   vérifier qu'on attend le bouton au lieu de presser Entrée.
2. **La confirmation de l'arrêt** (`JS_BOUTON_ENVOI` ne rend plus `génère`)
   avant de poser la suite — garde 8.1.1, lue sur la page.
3. **Le temps « reprise → console de nouveau prête »**, frappe et scrutation
   comprises. S'il dépasse la seconde de pause, les suites s'empilent dans la
   file et partent en lot : c'est le comportement voulu.
4. **Le délai de garde** (5 s) : si la clôture du tour interrompu n'est pas
   observable sur la console, la file se vide sur le délai et le dit au
   journal. Vérifier que ce n'est pas le cas NORMAL — sinon il faut un signal
   de clôture propre à Copilot, pas un délai.
5. **L'engagement sans jetons.** L'engagement se déclenche au silence, pas au
   texte. Vérifier qu'une réponse engagée dont la console n'a encore rien
   rendu ne fait pas parler la voix dans le vide.
6. **Les outils garés** se réduisent au protocole textuel : vérifier qu'un
   refus de garage (`_attendre_l_engagement`) se relit bien comme un refus
   d'outil côté protocole, et pas comme une réponse.
7. **Deux envois dans la même conversation** : la suite ne doit pas répéter le
   début, et l'étiquette du § 4.3 doit rester lisible dans l'historique de la
   console.

### 10.3 Ce qui n'a pas pu être vérifié sans carte son

Tout ce qui précède est éprouvé sur la trame, le comportement et l'arbre, sans
micro ni haut-parleur. Restent à voir en séance :

- l'enchaînement réel pause → transcription du morceau → premier jeton, avec
  le coût vrai de Whisper sur un morceau court ;
- le premier son à l'engagement : qu'il sorte bien à 2 s et pas à la
  livraison du rassembleur ;
- qu'une reprise avant le premier son ne laisse échapper AUCUN son (le banc
  le vérifie sur la bouche, pas sur la carte) ;
- l'écho : la voix engagée parle pendant que le micro écoute encore.

### 10.4 Les réglages à essayer en séance

| Réglage | Aujourd'hui | À essayer | Pourquoi |
|---|---|---|---|
| `eou_patience_ms` | 2500 | 1200 | c'est lui, pas le rassembleur, qui coûte les 8 s (§ 10.1) |
| `eou_max_prolongations` | 3 | 1 | borne la patience à une prolongation |
| `stt_fenetre_ajustee` | décochée | cochée, ou `chute_fin_de_phrase` à 0 | aujourd'hui le réglage de chute est inerte |
| `envoi_speculatif` | décochée | cochée | entraîne `tour_decouple` |
| `speculation_ms` | 1000 | 1000 puis 700 | plus tôt = plus de morceaux, plus de transcriptions |
| `engagement_ms` | 2000 | 2000 puis 1500 | la bascule retenue → engagée |

### 10.5 Le premier essai : la voix muette (séance du 2026-12-15 23:30)

**Relevé** : la réactivité est nettement meilleure, mais la synthèse ne se fait
plus entendre du tout — sauf la phrase d'intro. Au journal, `t_premiere_phrase`
et `t_premier_son` sont nuls sur **tous** les tours vocaux (donc aucune phrase
n'a même été versée à la synthèse), et un outil est refusé avec « la réponse
n'a jamais été engagée ».

**Cause** : `silence_s` vaut `inf` tant que personne n'a jamais parlé, et le
battement tourne cinq fois par seconde dès le ▶. Le tout premier battement
tirait l'engagement dans le vide — il n'y avait aucune réponse à engager — et
posait le drapeau « déjà dit », qui ne retombait qu'à une **reprise** de
parole. Or une reprise n'arrive jamais sur une phrase dite d'un trait : toutes
les réponses retenues le restaient, pour la séance entière.

**Deux corrections**, parce que le défaut a deux faces :

1. **Le droit de s'engager naît fermé et s'ouvre avec le MORCEAU envoyé**, pas
   avec le temps qui passe. Tant qu'aucun morceau n'est parti, il n'y a rien à
   engager, et un silence de dix minutes n'y change rien.
2. **La fenêtre LIT l'état au lieu d'attendre l'événement**
   (`Chaine.engagement_atteint`). Transcrire un morceau prend des dixièmes,
   parfois des secondes : si le seuil tombe dans cet intervalle, l'événement a
   déjà eu lieu sans rien trouver, et la retenue posée ensuite ne serait plus
   jamais levée. Le seuil déjà franchi fait partir la réponse **engagée**.

### 10.6 La ligne `reactivite` mêlait deux tours — corrigé le 2026-12-16

**Mesuré** sur la même séance, tour 2 : `t_fin_parole = 0`,
`t_confirmation = 7584`, `t_envoi = 23303`. Un envoi anticipé part à une
seconde de silence : ces deux instants ne parlent pas de la même phrase.

La raison est mécanique. En mode anticipé, le rassembleur continue de livrer la
phrase entière (point 6) et appelle donc `parole_finie()` — qui écrit sur le
tour *suivant*, puisqu'un tour vole déjà. L'envoi, lui, date le tour que le
morceau a ouvert. La ligne porte la fin de parole d'une phrase et l'envoi de la
suivante.

Trois issues, à trancher : **(a)** en mode anticipé, ne plus dater la fin de
parole ni la confirmation — la patience et le critère, eux, ne sont pas des
instants et survivent ; **(b)** les poser sur le tour en vol, quitte à ce que
ce soit celui du morceau précédent ; **(c)** une ligne par phrase en plus de la
ligne par tour. **(a)** est le moins faux et ne coûte rien de ce que le temps 1
cherchait.

**Tranché : (a).** `Chaine._livrer` ne date plus la fin de parole quand
`anticipe` est vrai ; il le dit au journal en `debug` plutôt que de se taire.
Ce qui en découle, et qui se lit dans la ligne :

| champ | mode ordinaire | mode anticipé |
|---|---|---|
| `t_fin_parole` | `0` — l'origine | `null` |
| `t_confirmation` | la part de la capture | `null` |
| `depuis` | `t_fin_parole` | `t_envoi` |
| `t_envoi` | la part de l'application | `0` — l'origine |
| `patience`, `critere_inacheve` | mesurés | mesurés |

Ce qui est perdu est exactement ce que le mode rend caduc : `t_confirmation`
est l'attente de la confirmation, et l'envoi anticipé ne l'attend plus. Ce qui
reste — le modèle, la synthèse, le premier son — est ce qu'on compare d'un mode
à l'autre, et `t_premier_son` reste comparable à condition de lire les deux
lignes depuis leur propre origine, que le champ `depuis` nomme.

**Pourquoi pas (b).** La phrase finit APRÈS que le tour est parti : porter
`t_fin_parole` sur le tour en vol le placerait après `t_envoi`. Or l'origine de
la ligne se cherche dans l'ordre du § 6 (`Chronometre._rendre`) : elle
deviendrait la fin de parole, et tous les intervalles de la ligne se liraient
en négatif. Une ligne dont les signes s'inversent est pire qu'illisible, elle
est crédible.

**Un coin assumé.** `Chaine.anticipe` ne lit que la case ; la fenêtre, elle,
exige en plus que le cerveau déclare `envoi_anticipe`. Case cochée sous un
cerveau qui ne sait pas interrompre — `local` aujourd'hui — la phrase entière
repart donc, et l'on perd deux dates qui étaient justes. Cette
configuration-là est déjà dégradée : ses morceaux sont transcrits puis jetés,
et la case y est grisée au panneau (§ 10.8). Entre perdre deux dates dans ce
coin et en écrire deux fausses dans le cas courant, le choix n'hésite pas.

**Éprouvé** par `tests/etape32_mesures_reactivite.py`, section D-1 bis : neuf
critères, dont la ligne entière sous les deux modes et la patience qui survit.

### 10.7 La seconde de pause est trop longue — mesuré, et ramené à 500 ms

**Relevé en séance** : « 1 s est trop long ». Mesuré, il a raison, et le
chiffre dit de combien.

Les 44 s d'`enregistrement_16k.wav` passées dans le **vrai** Silero, avec la
porte micro et le seuil VAD du poste : 858 trames de parole sur 1373 (62 %), et
**50 pauses internes** — les silences entre deux plages de parole à l'intérieur
d'une même phrase. Leur distribution se coupe en deux, nettement :

| | ms |
|---|---|
| 40 pauses sur 50 | 32 · 32 · … · 128 · 224 · 224 · **288** |
| les 10 autres | **544** · 576 · 576 · 768 · 832 · 928 · 1216 · 1280 · 1440 · 2080 |

Les quarante premières sont des respirations et des liaisons entre les mots :
les prendre pour une fin de phrase couperait au milieu d'un mot. Les dix
autres sont les vraies hésitations. **Entre 288 et 544 ms, il n'y a rien.**

| seuil | pauses qui tirent |
|---|---|
| 300 à 500 ms | **10** sur 10 — le plateau |
| 600 à 800 ms | 6 à 7 |
| 1000 ms (l'ancien défaut) | **4 seulement** |

D'où **`speculation_ms` = 500** : le haut du plateau. Même rendement qu'à
300 ms, avec 212 ms de marge au-dessus de la plus longue pause intra-mot, et la
réponse qui commence à s'écrire deux fois plus tôt qu'à une seconde.

**Et une conséquence pour `engagement_ms`, qui vaut 2000.** La plus longue
pause interne mesurée est de **2080 ms** : le seuil actuel passe donc 80 ms en
dessous d'une pause réelle de cette séance, et la voix s'y serait engagée avant
la fin de la phrase. Mais la pause suivante dans l'ordre décroissant est à
1440 ms : **1500 ms porte exactement le même risque qu'à 2000 — une pause sur
cinquante — en gagnant une demi-seconde.** En dessous de 1440, le risque
quadruple d'un coup (4 pauses sur 10 dépassent à 1200 ms). C'est un réglage
vif : il se change en séance, et 1500 est le prochain à essayer.

**Réserve honnête** : un seul enregistrement, une seule voix, un seul débit. Le
creux 288/544 peut être propre à cet extrait — c'est le premier réglage à
reprendre si des morceaux partent coupés au milieu d'un mot.

### 10.8 Copilot : la capacité est déclarée (révise le § 10.2)

Le § 10.2 disait « rien n'est codé pour lui ». Ce n'est plus vrai : Gauthier a
demandé à éprouver la réactivité sur Copilot avant de relivrer au CHU.

**Ce qui existait déjà** : `Mod.interrompre_tour()` posait le drapeau de coupe
et cliquait le bouton d'arrêt par la même table `ARRET` qu'`en_cours()`. Le
mécanisme était là.

**L'obstacle n'était pas celui qu'annonçait le § 8.2.** Ce n'était pas
« attendre le bouton » : c'était un **contrat de fil**.
`Fenetre._reprise_de_parole` tourne sur le fil Tk, et l'envoi anticipé l'appelle
à chaque reprise de parole — plusieurs fois par phrase. Chez Claude,
`interrompre_tour()` rend la main tout de suite (`interrupt()` lancé sur la
boucle). Chez Copilot il appelait `console.interrompre()`, donc `sur(geste,
delai=5.0)` : jusqu'à cinq secondes de blocage sur le fil d'interface. Avec le
⏹ cela passait — un geste délibéré, une fois. Avec l'envoi anticipé, c'est la
pompe des questions qui gèle, donc la porte : un interblocage, pas une lenteur.

**Trois corrections :**

1. `interrompre_tour()` **ne bloque plus**. Le drapeau de coupe est posé tout
   de suite — c'est lui qui fait sortir la boucle de lecture, l'arrêt de la
   page ne fait qu'épargner les jetons de sortie — et le clic part sur un fil à
   lui. Trois reprises dans la même phrase ne font pas trois salves de clics :
   tant qu'un arrêt est en route, la demande suivante ne relance rien.
2. `console.interrompre()` **attend, clique, puis CONFIRME**, et rend l'un de
   quatre verdicts : `arrêté`, `sans_bouton`, `persiste`, `illisible`.
   `JS_BOUTON_ENVOI` rend « génère » exactement tant que le bouton d'arrêt est
   visible : c'est le même signal qui sert à l'attendre (§ 8.2 point 1) et à
   confirmer sa disparition (garde 8.1.1). Budgets : 3 s pour paraître, 5 s
   pour cesser.
3. `AIConnector/copilot/manifeste.json` déclare `envoi_anticipe`. La case n'est
   donc plus grisée sous Copilot — elle l'est encore sous `local`.

**Quatorze critères** dans `etape6_copilot`, sur une page de papier dont on
pilote l'apparition du bouton. Le plus important est celui du fil :
`interrompre_tour` doit rendre la main en moins de 300 ms alors que le clic en
prend 1500.

**CE QUI RESTE À ÉPROUVER SUR LA VRAIE CONSOLE, et c'est tout le sujet.** Rien
de ce qui précède n'a vu la page de Microsoft. Le verdict de chaque arrêt part
au journal (`⏹ arrêt de la génération : …`) : **c'est la ligne à lire après la
séance d'essai.** Si elle dit `persiste` neuf fois sur dix, la capacité est à
retirer du manifeste — pas à expliquer. Si elle dit `sans_bouton` en
permanence, c'est que le bouton paraît plus tard que 3 s et qu'il faut relever
son délai réel. Les points 3 à 7 du § 10.2 valent toujours.
