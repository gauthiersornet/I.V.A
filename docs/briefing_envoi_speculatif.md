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
