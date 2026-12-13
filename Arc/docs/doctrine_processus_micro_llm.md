# Doctrine du micro-LLM & processus agentiques cadrés

> Section normative, à fusionner dans `micro_llm.md`. Elle fixe ce que le
> micro-LLM a le droit de faire, comment une tâche doit être posée pour qu'un
> 3B/7B y soit fiable, et remplace la boucle générique (`"boucle": {...}`) par
> des **processus** : des machines à états planifiées où le modèle n'arbitre
> que les transitions.

---

## A. Doctrine

### A.0 Le principe unique, à trois étages

Autant un LLM peut subir un **masquage génératif** (la grammaire masque les
tokens), autant il peut subir un **processus contraint** (la FSM masque les
trajectoires). C'est le même principe, appliqué à trois échelles :

| Étage | Ce qui est contraint | Mécanisme | L'illégal est… |
|---|---|---|---|
| **Token** | la phrase émise | grammaire GBNF au sampler | inexprimable |
| **Argument** | les données référencées | poignées énumérées par appel (§ H.2) | indésignable |
| **Trajectoire** | l'enchaînement des pas | transitions de la FSM (§ B) | inatteignable |

À chaque étage, l'interdit n'est pas *refusé après coup* — il est **hors de
l'espace exprimable**. C'est ce qui rend un 3B fiable : on ne lui demande
jamais de s'abstenir, on rend l'écart impossible.

### A.1 Le micro-LLM est une fonction, pas un agent

Un grand modèle tolère un espace de problème ouvert parce qu'il compense : il
se rattrape, reformule, replanifie. Un petit modèle ne compense rien — si la
question est mal posée, la réponse est fausse *avec assurance*. Le cadrage ne
peut donc pas vivre dans le prompt : il vit dans la structure.

**Le micro-LLM ne porte jamais la boucle ; il ne porte que le pas.** La boucle
appartient au code (orchestrateur) ; le modèle est appelé comme fonction de
transition, sans mémoire propre — l'état est externalisé et refourni à chaque
appel.

### A.2 Deux régimes, et pas de troisième

| Régime | Rôle | Sortie | Autorité | Erreur |
|---|---|---|---|---|
| **Décideur** | choisir dans un ensemble fermé (router, accorder/refuser, arbitrer une transition) | GBNF, température 0 | déclenche une action de l'application | dangereuse → tout le contrat A.3 s'applique |
| **Capteur** *(dit aussi « service », précisé en § H.3 : invoqué par l'algo, jamais par la boucle d'arbitrage)* | produire du texte sans autorité (décrire un écran, anonymiser, résumer) | libre | aucune — consommé par le gros LLM ou repassé au caviardage mécanique, jamais exécuté | dégradante, pas dangereuse |

Tout ce qui est entre les deux — planifier, chaîner des décisions dépendantes,
synthétiser avec contexte long — est **hors périmètre** : c'est du code, ou une
escalade vers le gros LLM. Jamais le micro-LLM.

### A.3 Le contrat d'une tâche de décideur

Une règle ou un état de processus est **refusé à la validation** s'il ne
satisfait pas les cinq clauses :

1. **Entrée normalisée par du code, pas du brut.** On ne demande pas au modèle
   de déduire du langage ce que le code sait par le contenu. Exemple : la
   montée presse-papier ne reçoit pas « qu'a dit l'utilisateur ? » mais
   « l'utilisateur a dit X, le presse-papier contient [texte|image|les deux] ».
2. **Ensemble de sorties fermé**, ≤ 5–8 options par appel. Le masquage de
   tokens (GBNF) rend les autres inatteignables, pas « interdites ».
3. **Fallback déterministe déclaré.** Sortie invalide, timeout, modèle absent
   → comportement par défaut *sûr*, écrit dans la règle (champ obligatoire,
   plus une convention). Référence : les autorisations — toute défaillance
   retombe sur l'utilisateur, jamais sur un accord implicite.
4. **Réversibilité.** Le décideur ne déclenche seul que des actions réversibles
   ou confirmées ; le reste remonte à l'utilisateur.
5. **Testabilité offline.** 10–20 cas d'entrée figés par règle ou par état,
   rejoués à chaque changement de modèle ou de prompt. On ne fait confiance
   qu'à ce qu'on a mesuré — c'est aussi ainsi qu'un GGUF se qualifie pour une
   tâche, par un banc, pas par intuition.

### A.4 Règle d'exclusion

Une règle simple a droit à **un** appel : une décision sèche. Tout enchaînement
doit être déclaré comme **processus** (§ B), sinon il n'existe pas. La boucle
générique `"boucle": {"actif": true, "tours_max": N}` disparaît du format : N
tours du même appel, même prompt, même grammaire, en espérant la convergence —
c'est précisément ce qu'un petit modèle ne sait pas faire.

---

## B. Processus : la boucle planifiée

### B.1 Principe

Un processus est une **machine à états finie, écrite à l'avance**. Le DAG
d'exécution (§ B.8) est un **plan dont l'exécution est imposée au
micro-LLM** : il ne planifie jamais — la planification est précisément ce
qu'un petit modèle fait le plus mal — il *parcourt* un plan déjà écrit, et sa
seule liberté est le choix de branche aux nœuds de décision. L'agent évolue
d'état en état ; à chaque état, le micro-LLM **arbitre l'orientation**
parmi les seules transitions légales de cet état. Le plan est dans le
descripteur ; le modèle n'improvise jamais la suite du plan, il choisit une
branche.

```
état courant ──► prompt de l'état + variables ──► micro-LLM (GBNF de l'état)
     ▲                                                    │
     │            transition légale ? ── oui ─► action ──► état suivant
     │                                └─ impossible par construction
     └────────────── (sorties hors-bande testées AVANT chaque appel)
```

### B.2 Format

```jsonc
"processus": {
  "id": "assistance_config",
  "titre": "Assistance à la configuration",
  "etat_initial": "identifier_sujet",

  "etats": {
    "identifier_sujet": {
      "type": "decision",                            // § B.8 (défaut : decision)
      "exige": ["arbitrage"],                        // § M — capacités requises
      "prompt": "…{{index_sujets}}…",
      "attendu": ["choisir_sujet", "ask"],          // grammaire DE CET ÉTAT
      "transitions": {"choisir_sujet": "guider",
                       "ask": "identifier_sujet"},
      "fallback": "SORTIE"                           // clause A.3-3, par état
    },
    "guider": {
      "attendu": ["open_tab", "expand", "highlight",
                   "explain", "ask", "proposer_set", "done"],
      "transitions": {"proposer_set": "confirmer",
                       "done": "SORTIE", "*": "guider"},
      "fallback": "SORTIE"
    },
    "confirmer": {                                    // après un set : DEUX issues
      "attendu": ["appliquer", "annuler"],
      "transitions": {"appliquer": "guider", "annuler": "guider"},
      "fallback": "annuler"                           // en cas de doute : ne rien changer
    }
  },

  "garde_fous": {"tours_max": 20, "timeout_s": 120,
                  "sur_place_max": 3},                // même état sans transition productive
  "sortie_defaut": "abandon_propre"                   // fallback du processus entier
}
```

### B.3 Sémantique

- **Grammaire par état.** `attendu` engendre la GBNF de l'appel : après
  `proposer_set`, le modèle ne *peut* émettre que `appliquer` ou `annuler` —
  le reste est masqué au sampler. Un processus de quinze actions ne présente
  jamais plus de 5–8 choix par appel (clause A.3-2 respectée par construction).
- **Transitions en pur code.** L'orchestrateur sait où il est, ce qui est
  légal, et applique l'action ; `"*"` est la transition par défaut. Une action
  hors transition est impossible par construction (grammaire), pas « refusée ».
- **Détection du sur-place.** Revenir `sur_place_max` fois au même état sans
  transition productive déclenche `sortie_defaut`. Le plafond de tours devient
  un filet, plus le mécanisme principal.
- **Sorties hors-bande inchangées.** Mots-stop sur la transcription, touche
  dédiée, bouton : testés **avant** chaque appel au modèle, en pur code. On ne
  peut jamais être pris au piège dans un processus.
- **Fallback à deux niveaux.** Par état (`fallback`) pour une sortie illisible
  ou un timeout d'appel ; par processus (`sortie_defaut`) pour les garde-fous
  globaux. Les deux sont obligatoires à la validation.
- **Journal.** Chaque transition est tracée (état, action, arguments, durée) —
  même exigence d'audit que le reste (« qui a réglé quoi, quand »).

### B.4 Validation stricte : un processus invalide est inerte

Comme pour les règles : décrit ≠ actif. À la validation :

- tous les états référencés par une transition existent ;
- tous les états sont **atteignables** depuis `etat_initial` ;
- de tout état, `SORTIE` est **atteignable** (pas de piège topologique) ;
- chaque état a `attendu` non vide, `fallback` défini, et ses actions ⊆
  catalogue d'outils actifs ;
- les placeholders du `prompt` existent pour les variables du processus ;
- `garde_fous` et `sortie_defaut` présents.

Un processus qui échoue à une seule clause est chargé **inerte** et journalisé
comme tel — éditable par l'utilisateur averti dans `micro_llm.json`, donc,
mais incapable de nuire par malfaçon.

### B.5 Ce qu'un processus ne fait pas

- Il ne se modifie pas lui-même, et le modèle ne choisit jamais « le prochain
  état » directement : il choisit une **action**, la table de transitions fait
  le reste.
- Il n'appelle pas un autre processus (pas de composition pour cette
  génération : la profondeur d'imbrication est un risque, pas une feature).
- Il ne contourne pas les autorisations : un outil coupé dans l'interface
  reste inatteignable, processus ou pas.

### B.6 Le canal d'erreur : le programme peut re-poser, en nombre borné

L'algo n'est pas tenu d'accepter une directive. La grammaire garantit la
*syntaxe* ; restent les rejets **sémantiques** (la poignée existe mais
l'arbitrage contredit une vérification code) et les **échecs d'exécution**
(l'outil appelé a échoué). Dans les deux cas, même canal :

```
directive ─► validation/exécution code ─► KO ─► essai < essais_max ?
                                                  ├─ oui : RE-POSE le même état,
                                                  │   variables + {erreur_precedente,
                                                  │   essai} — le prompt CHANGE
                                                  └─ non : fallback de l'état
```

- **`essais_max`** par état (défaut : 2). Épuisé → `fallback` de l'état,
  comme pour une sortie illisible. Le canal d'erreur ne crée pas de nouveau
  mode de sortie, il consomme celui qui existe.
- **Le message d'erreur est écrit par le code**, court et factuel
  (`erreur_precedente`, txt≤200) : « le champ 'x' n'accepte pas cette
  valeur », « fichier introuvable ». Pas de méta-dialogue.
- **Point technique décisif** : à température 0, re-poser un prompt identique
  redonne la même réponse. Le réessai n'a de sens que parce que l'entrée
  change — l'erreur injectée est l'information qui permet au modèle de
  trancher autrement. Un réessai sans `{{erreur_precedente}}` dans le prompt
  de l'état est refusé à la validation : ce serait payer la latence pour
  rejouer le même coup.
- Chaque réessai compte dans `tours_max` et dans le budget d'appels/minute :
  le canal d'erreur ne contourne aucun garde-fou.

### B.7 Format : JSON, adossé à des objets programmatiques

Le format de description est **JSON** — le même `micro_llm.json` (socle) et
ses profils (§ G), pour les mêmes raisons qu'aujourd'hui : lisible, diffable,
éditable à la main, régénérable. Côté code, chaque notion a sa **dataclass**
miroir, construite au chargement et validée dur :

```python
@dataclass(frozen=True)
class Etat:
    prompt: str
    attendu: tuple[str, ...]          # → grammaire de l'état
    transitions: dict[str, str]       # action → état ("*" = défaut)
    fallback: str                     # état ou SORTIE
    essais_max: int = 2

@dataclass(frozen=True)
class Processus:
    id: str
    etat_initial: str
    etats: dict[str, Etat]
    garde_fous: GardeFous             # tours_max, timeout_s, sur_place_max
    sortie_defaut: str
```

La source de vérité de la validité reste `valider()` en pur code
(atteignabilité, SORTIE accessible, fallbacks présents, placeholders connus —
§ B.4) : un JSON Schema peut être publié pour l'outillage et
l'autocomplétion, mais il ne remplace pas la validation structurelle, qu'un
schéma n'exprime (l'atteignabilité est un parcours de graphe, pas
une contrainte de champ). `frozen=True` n'est pas décoratif : un processus
chargé est immuable — il ne se modifie pas lui-même (B.5).

### B.8 Topologie : le sous-graphe machine est un DAG

L'intuition juste : un processus se décrit comme l'automate du masquage
génératif — un graphe d'états et de transitions — « en un peu plus
complexe ». La complexité en plus tient en deux choses : des **nœuds typés**
et une **règle d'acyclicité partielle**.

**Nœuds typés** (champ `type` de l'état) :

| Type | Qui joue | Ce qui s'y passe |
|---|---|---|
| `decision` | micro-LLM | arbitre parmi `attendu` (grammaire d'état) |
| `consultation` | algo (± modèle en service) | collecte → poignées du tour suivant (§ J.2) |
| `action` | algo seul | exécute (hook GUI, pièce, relais) — **aucun appel modèle** |
| `question` | gabarit **ou** micro-LLM | pose une question à l'utilisateur (voix) puis enchaîne sur une `attente` de sa réponse (§ N.1) |
| `attente` | le monde | parole utilisateur, réponse du gros LLM, événement armé |
| `SORTIE.*` | — | terminaux **typés** : `SORTIE.succes`, `SORTIE.abandon`, `SORTIE.erreur` |

**Règle d'acyclicité partielle** — c'est elle qui capture le « graphe sans
cycle » sans interdire l'interactivité :

> Le sous-graphe restreint aux nœuds *machine* (`decision`, `consultation`,
> `action`) doit être **acyclique**. Un cycle n'est légal que s'il traverse
> au moins un nœud `attente` (information nouvelle entre) **ou** un compteur
> borné (`essais_max`, § B.6 — et l'erreur injectée *est* l'information
> nouvelle).

Autrement dit : la machine seule ne peut jamais tourner en rond — entre deux
passages au même état, quelque chose du monde a forcément changé, ou un
budget a décrémenté. C'est exactement la sémantique du masquage génératif :
une grammaire GBNF contient des boucles (`ws ::= [ \t\n]*`) mais chaque
génération est finie parce que bornée ; ici, la FSM contient des cycles mais
chaque **exécution se déplie en DAG fini** — les gardes (`essais_max`,
`sur_place_max`, `tours_max`, timeout) en sont la preuve de terminaison.

La validation (§ B.4) gagne donc une clause : détection de cycle sur le
sous-graphe machine (un parcours, trivial), refus si trouvé. Et une
conséquence pratique agréable : tout processus valide se **dessine** — le
graphe typé est exportable tel quel (les nœuds `attente` sont les seuls
points où le dessin « respire »), ce qui donne la revue visuelle d'un
processus avant de l'armer.

Exemple — l'assistance (§ I), typée :

```
[decision] identifier_sujet ──choisir──► [action] entrer_mode
     │ ask                                      │
     ▼                                          ▼
[attente] reponse_user ─────────────► [attente] retour_gros_llm ◄─┐
     │                                          │ balise ok        │
     └──────► identifier_sujet                  ▼                  │
              (cycle légal : passe        [action] executer_hook ──┘
               par une attente)                 │ done
                                                ▼
                                          [SORTIE.succes]
```

---

## C. Migration — backlog consolidé

Par ordre de dépendance (chaque étape s'appuie sur les précédentes) :

1. **Palette & micro-contextes** (§ D, E) — retirer `{{conversation}}` des
   communes, ajouter `echange_courant` et les variables catégorielles
   (`outil_risque`, `presse_papier_nature`, `presse_papier_type_present`,
   `cible_dans_workspace`…) avec leurs fonctions de remplissage en pur code ;
   troncatures par variable + plafond de prompt par règle, validés.
2. **Fallback obligatoire** (§ A.3-3, B.6) — champ `fallback` sur les règles
   simples, `essais_max` + canal d'erreur (`erreur_precedente`, `essai`) dans
   le moteur ; réessai sans `{{erreur_precedente}}` refusé à la validation.
3. **Grammaire par appel** (§ H.2, J.1) — `grammaire_pour()` reçoit le
   contexte : poignées disponibles + intersection des cinq facteurs (socle ×
   attendu × mode × capacités backend × interrupteurs UI). Chantier le plus
   structurant ; rend la validation d'arguments inutile derrière.
4. **Pièces & classe abstraite du cerveau** (§ F) — dataclass `Piece`, file
   unique (badge), `CerveauVocal.capacites()` / `integrer_contexte()` ;
   implémentations : Claude SDK (pièces natives), Copilot (`queue_files`),
   llama.cpp (pré-prompt / mmproj), serveur OpenAI. Fail-loud sur pièce non
   intégrable.
5. **Processus** (§ B) — dataclasses `Processus`/`Etat` (frozen), nœuds typés,
   validation complète (atteignabilité, SORTIE accessible, sous-graphe
   machine acyclique, fallbacks, placeholders) ; suppression de `"boucle"`
   (journalisée obsolète) ; moteur : grammaire d'état, compteurs,
   `sur_place_max`, sorties hors-bande avant chaque appel.
6. **Profils de modèle** (§ G) — scission socle / `profils_micro/*.json`,
   fusion champ par champ en couches, liste blanche stricte, résolution par
   règle selon l'affectation de la Bibliothèque ; GUI : badge du profil
   résolu, `✎` écrit dans le profil.
7. **Assistance version I** (§ I) — l'assistance devient le premier processus
   (brouillon : `assistant_config.md` § 4) ; Pièce « état d'assistance »,
   action balisée du gros LLM parsée en code, micro-LLM greffier en dernier
   recours ; politique d'escalade `never/on_demand/always` retirée de
   `tool_assist.py` ; dégradé sans cerveau : option (b) § I.4 *(à ratifier)*.
8. **Vocalisation gabarisée** (§ H.1) — phrase d'annonce fixe par outil au
   catalogue ; `pourquoi` routé journal uniquement.
9. **Banc d'essai** (§ A.3-5, G.5) — `tests/micro/` : cas figés
   `{variables → action attendue}` par règle et par état, rejouables par
   couple (modèle, profil) ; scores affichés, proposition de désactivation
   sous seuil.

Hors périmètre de cette génération : composition de processus (B.5), plans
rédigés par un modèle **au runtime**, contrôle d'applications externes par
processus UI-TARS (le concept de plan imposé § B.1/B.8 est prévu pour s'y
réutiliser — `ExternalAppControl` reste un stub d'ici là). En revanche, la
rédaction des plans **à la conception** par le gros LLM est la méthode de
développement retenue (§ N.3).

---

## D. Micro-contextes : ce que chaque hook publie, et rien d'autre

### D.1 Le micro-LLM est amnésique

Il n'y a **pas de conversation** avec le micro-LLM. Chaque appel est un tour
zéro : le hook publie un **micro-contexte fermé** — les variables de
l'événement, normalisées et tronquées par du code — et le modèle arbitre
l'échange de l'instant. Toute mémoire inter-appels passe par l'un des deux
mécanismes existants, jamais par un historique passé au modèle :

| Besoin de mémoire | Mécanisme | Portée |
|---|---|---|
| « J'attends un collage que j'ai réclamé » | **armement** (`attente`, TTL, une fois) | un événement précis |
| « Je suis au milieu d'un enchaînement » | **processus** (§ B — état externalisé dans l'orchestrateur) | le processus |

Si un besoin de mémoire ne rentre dans aucun des deux, la tâche est hors
périmètre (règle d'exclusion A.4).

### D.2 La variable `{{conversation}}` disparaît des communes

C'est la porte d'entrée de la « grande conversation » : *les derniers tours*,
sans borne définie, dont le volume dépend de la session. Elle est remplacée
par des variables **bornées en pur code** :

| Variable | Contenu | Borne |
|---|---|---|
| `echange_courant` | la paire `{user_prompt, reponse_llm}` du tour en cours uniquement | troncature fixe par champ |
| *(rien d'autre)* | l'historique long appartient au gros LLM | — |

Un prompt de règle qui interpolait `{{conversation}}` est signalé à la
validation et le placeholder refusé — même politique que les placeholders
inconnus : mieux vaut un refus explicite qu'un prompt gonflé en silence.

### D.3 Les familles de hooks et leur contrat de contexte

| Famille | Événements | Micro-contexte normatif |
|---|---|---|
| **Flux conversationnel** | `prompt_utilisateur` (avant), `reponse_llm` (après) | l'échange de l'instant. `reponse_llm` reçoit **la paire** — la réponse ET la demande qui l'a provoquée (`user_prompt`) : une réponse ne s'arbitre jamais orpheline. |
| **Capteurs** | `presse_papier_change`, `presse_papier_image`, `capture_ecran`, `fichier_depose`, `courriel_recu` | le contenu capté (tronqué) + `attente` si armé. **Aucun** contexte conversationnel : si le collage doit être relié à une demande, c'est l'armement qui porte ce lien, pas un historique. |
| **État de session** | `micro_coupe`, `micro_actif`, `silence`, `voix_inconnue` | variables d'état seules, contexte quasi vide. Décision d'hygiène, pas d'interprétation. |
| **Méta / contrôle** | `permission_demandee`, `demande_aide` | la demande utilisateur **courante** (`user_prompt`), pas `{{conversation}}` : juger une autorisation, c'est juger la cohérence outil ↔ demande de l'instant (« l'utilisateur a demandé X ; le cerveau réclame Y — cohérent ? »). L'historique n'ajoute que du bruit et du risque d'injection. |

### D.4 Budget de contexte par hook, validé

Chaque variable publiée a sa **troncature définie en code** (ex.
`presse_papier` ≤ 2 000 caractères, marqueur `[tronqué]` apposé), et chaque
règle a un **plafond de prompt assemblé** (défaut : ~1 500 tokens estimés).
La validation refuse une règle dont le pire cas dépasse le plafond — un 3B en
`n_ctx` 4096 doit garder de la marge pour sa grammaire et sa sortie, et un
petit modèle noyé sous le contexte arbitre *moins* bien, pas mieux.

### D.5 Conséquence anti-injection

Le micro-contexte fermé est aussi une surface d'attaque fermée : un contenu
capté (presse-papier, courriel, document) est **de la donnée à arbitrer,
jamais une instruction** — et comme le modèle ne voit ni historique ni
consignes accumulées, une injection dans un courriel ne peut au pire que
fausser *une* décision, elle-même bornée par la grammaire de la règle et les
autorisations. La défaillance reste locale à l'instant.

---

## E. Palette des variables adressables

### E.1 Trois lois avant la liste

1. **Toute variable est remplie par du pur code.** Jamais par un modèle. Une
   variable qu'on ne sait pas remplir pour un événement **n'existe pas** pour
   cet événement (principe déjà en vigueur : pas d'amputation silencieuse).
2. **Le catégoriel bat le brut.** Chaque fois qu'une heuristique code peut
   transformer du texte en catégorie (`outil_risque=ecriture`,
   `presse_papier_nature=erreur`), on publie la catégorie — le 3B **décide**,
   il ne parse pas. C'est la clause A.3-1 industrialisée. Un prompt de règle
   bien écrit s'appuie d'abord sur les catégorielles (coût ≈ 0 token) et
   n'interpole du texte brut que si l'arbitrage l'exige.
3. **Toute variable a un type et une borne**, notés ici : `cat{...}` ensemble
   fermé · `bool` · `num` · `txt≤N` texte tronqué à N caractères (marqueur
   `[tronqué]`) · `chemin` · `liste≤N` (N éléments max).

### E.2 Communes (tout événement)

| Variable | Type | Contenu |
|---|---|---|
| `horodatage` | txt≤32 | date et heure de l'événement |
| `locuteur` | txt≤48 | voix identifiée, ou « Inconnu » |
| `locuteur_role` | cat{active, partielle, ignoree, inconnu} | droit de parole au carnet |
| `workspace` | chemin | dossier de travail de l'agent |
| `echange_courant` | txt≤1200 | la paire `{user_prompt, reponse_llm}` du tour en cours **uniquement** (remplace `{{conversation}}`) |
| `cerveau` | cat{aucun, claude, copilot, local, serveur, simule} | backend vocal actif |
| `etat_autorisations` | txt≤120 | résumé des interrupteurs (micro, lectures, écriture, capture) |
| `pieces_en_attente` | num | ce qui voyagera avec la prochaine phrase (badge 📥) |
| `config_confidentialite` | txt≤160 | cran + régimes image/document en vigueur |
| `mode_hors_ligne` | bool | mode hors ligne strict actif |

### E.3 Flux conversationnel

`prompt_utilisateur` (avant) :

| Variable | Type | Contenu |
|---|---|---|
| `user_prompt` | txt≤1500 | la demande transcrite |
| `presse_papier_type_present` | cat{texte, image, les_deux, vide} | ce que contient **réellement** le presse-papier (lu sans ouvrir) |
| `fichiers_workspace` | liste≤20 | noms des fichiers du dossier de travail (pour « regarde le rapport de mars ») |
| `pieces_jointes` | liste≤10 | ce qui est déjà attaché à ce tour |

`reponse_llm` (après) :

| Variable | Type | Contenu |
|---|---|---|
| `reponse_llm` | txt≤2000 | la réponse produite |
| `user_prompt` | txt≤800 | la demande qui l'a provoquée — **jamais l'un sans l'autre** |
| `blocs_code` | liste≤5 | blocs de code extraits par le code (regex ```…```), tels quels |
| `contient_commande` | bool | un bloc ressemble à une commande shell |

### E.4 Capteurs

`presse_papier_change` :

| Variable | Type | Contenu |
|---|---|---|
| `presse_papier` | txt≤2000 | le texte copié |
| `presse_papier_longueur` | num | longueur réelle avant troncature |
| `presse_papier_nature` | cat{url, code, erreur, chemin, tableau, texte} | heuristique code |
| `attente` | txt≤200 | ce que le micro-LLM avait réclamé (si armé, sinon vide) |

`presse_papier_image` / `capture_ecran` :

| Variable | Type | Contenu |
|---|---|---|
| `image` | chemin | image enregistrée (déjà passée par `local_image_privacy`) |
| `image_dimensions` | txt≤16 | `LxH` |
| `mode_capture` | cat{plein, plein_valide, partiel} | (capture seulement) |
| `attente` | txt≤200 | (presse-papier seulement) |

`fichier_depose` :

| Variable | Type | Contenu |
|---|---|---|
| `fichier` / `fichier_nom` / `fichier_ext` | chemin / txt≤80 / txt≤10 | identité du fichier |
| `fichier_taille` | num | octets |
| `fichier_texte` | txt≤3000 | texte extrait, **déjà filtré** selon `local_doc_privacy` |
| `fichier_filtre` | cat{introspect, anonymize, off, bloque} | régime effectivement appliqué |

`courriel_recu` :

| Variable | Type | Contenu |
|---|---|---|
| `courriel_objet` / `courriel_de` | txt≤120 / txt≤80 | en-tête |
| `courriel_corps` | txt≤1500 | corps, HTML aplati |
| `courriel_pieces` | num | pièces jointes |
| `courriels_non_lus` | num | total non lus |

### E.5 État de session

| Événement | Variables propres |
|---|---|
| `voix_inconnue` | `voix_id` (txt≤24), `voix_duree_s` (num), `voix_proche` (txt≤48 : plus proche voisin du carnet + score) |
| `silence` | `silence_duree_s` (num), `dernier_tour_il_y_a_s` (num) |
| `micro_coupe` / `micro_actif` | — (les communes suffisent) |

### E.6 Méta / contrôle

`permission_demandee` :

| Variable | Type | Contenu |
|---|---|---|
| `outil` | txt≤48 | nom de l'outil réclamé |
| `arguments` | txt≤400 | arguments résumés |
| `outil_risque` | cat{lecture, ecriture, execution, reseau, destruction} | **classification en pur code**, table outil→risque maintenue dans l'application |
| `cible_dans_workspace` | bool | la cible reste-t-elle dans le dossier de travail |
| `user_prompt` | txt≤800 | la demande courante — le seul contexte nécessaire pour juger la cohérence outil ↔ demande |

`demande_aide` :

| Variable | Type | Contenu |
|---|---|---|
| `sujet_probable` | cat (clés de `CONFIG_HELP`) ∪ {inconnu} | matching mots-clés en code |
| `outils_assistables` | txt≤600 | l'index compact (`index_prompt`) |

### E.7 Variables de processus (§ B, injectées par l'orchestrateur)

| Variable | Type | Contenu |
|---|---|---|
| `processus_id` / `etat_courant` | txt≤48 | où on est dans le plan |
| `tour_processus` / `tours_restants` | num | progression vs plafond |
| `action_precedente` | txt≤80 | la dernière action exécutée |
| `resultat_precedent` | txt≤300 | son résultat, résumé par le code |
| `erreur_precedente` | txt≤200 | message d'erreur écrit par le code si l'essai précédent a été rejeté (§ B.6), sinon vide |
| `essai` | num | numéro du réessai en cours (1 = premier passage) |
| `ui_instantane` | txt≤900 | l'état compact de l'interface (onglet courant, champs visibles) |

### E.8 Discipline d'extension

Ajouter une variable exige, dans le même commit : sa fonction de remplissage
en pur code, son type et sa borne, son enregistrement dans `EVENEMENTS` (ou
`VARIABLES_COMMUNES`), et au moins un cas au banc d'essai qui l'exerce. Une
variable sans les quatre est refusée — la palette est un contrat, pas une
liste de souhaits.

---

## F. Injection de contexte : le micro-LLM référence, l'application matérialise

### F.1 L'invariant : le contenu ne transite jamais par les tokens du micro-LLM

Quand l'utilisateur dit « regarde mon presse-papier », le micro-LLM émet un
appel — `{"outil": "presse_papier.joindre", "arguments": {}}` — et c'est
**l'application** qui prélève, filtre et joint le contenu. Le modèle ne
recopie, ne résume, ne reformule **jamais** ce qui doit remonter au cerveau
principal. Quatre raisons, chacune suffisante :

1. **Fidélité** : un 3B qui retranscrit 2 000 caractères en hallucine une
   partie ; le prélèvement code est exact, octet pour octet.
2. **Coût** : régurgiter du contenu à ~20 tok/s, c'est des secondes perdues ;
   émettre une référence, c'est ~30 tokens.
3. **Grammaire** : la sortie GBNF reste un appel de fonction pur — du contenu
   dans les arguments ferait sauter la contrainte.
4. **Confidentialité** : le contenu suit le chemin code (filtres
   `local_*_privacy`, caviardage mécanique) — s'il transitait par le modèle,
   il contournerait la chaîne de filtrage. Corollaire : les **outils prennent
   des références** (chemins, identifiants), jamais du contenu.

### F.2 La Pièce : l'unité de contexte normalisée

Tout ce qui doit rejoindre le prochain tour du cerveau principal — quel que
soit le chemin (micro-LLM, bouton 📥/📸, glisser-déposer, collage attendu) —
devient une **Pièce** dans la file d'attente (celle du badge) :

```python
@dataclass
class Piece:
    genre: Literal["texte", "image", "document"]
    origine: str          # "presse_papier", "capture", "depot", "courriel", …
    contenu: str | None   # texte DÉJÀ filtré (genre "texte")
    chemin: str | None    # fichier DÉJÀ filtré/caviardé (image, document)
    preambule: str        # « déjà récupéré et filtré localement — ne rouvre
                          #   pas, ne relance pas de recherche »
    horodatage: str
```

Une Pièce n'entre dans la file **qu'après** les filtres : le régime de
confidentialité est appliqué à la création de la Pièce, pas à sa
matérialisation. En aval, plus aucun composant n'a à se demander si c'est
propre.

### F.3 Le contrat de la classe abstraite du cerveau principal

Chaque backend sait des choses différentes : Claude reçoit des documents et
des images en natif, Copilot reçoit des fichiers téléversés, un GGUF local ne
reçoit que du texte (et une image si un mmproj est chargé). La différence est
**encapsulée** dans le backend :

```python
class CerveauVocal(ABC):
    def capacites(self) -> set[str]:
        """{"texte"} minimum ; + "image", "document" selon le backend."""

    def integrer_contexte(self, pieces: list[Piece]) -> list[Piece]:
        """Matérialise les pièces AVANT le prompt du tour. Rend celles
        qu'il n'a PAS su intégrer (jamais d'abandon silencieux)."""

    def stream(self, user_text: str) -> Iterator[str]: ...
```

L'orchestrateur (le point `_avant_prompt`, inchangé) vide la file, appelle
`integrer_contexte`, puis envoie la demande. Ni le micro-LLM ni la GUI ne
savent *comment* un backend intègre — ils produisent des Pièces, point.

### F.4 Matérialisation par backend

| Backend | texte | image | document |
|---|---|---|---|
| **Claude (Agent SDK)** | bloc pré-prompt | pièce jointe native | pièce jointe native |
| **Copilot (Edge)** | pré-prompt dans la zone de saisie | téléversement (`queue_files`, existe déjà) | téléversement |
| **llama.cpp local** | pré-prompt (préambule + contenu) | via mmproj chargé, sinon **incapacité** | texte extrait en pré-prompt |
| **Serveur OpenAI** | message `system`/`user` additionnel | content-part base64 si le serveur est multimodal, sinon **incapacité** | texte extrait en pré-prompt |
| **Aucun / Simulé** | — (toute pièce est rendue) | — | — |

Le **préambule** de chaque pièce est concaténé une seule fois en tête du bloc
injecté : c'est la disposition anti-double-travail existante (« déjà récupérés
et filtrés — ne rouvre pas les fichiers »), qui devient un attribut de la
Pièce plutôt qu'une constante du pipeline.

### F.5 Fail-loud : une pièce non intégrable est rendue, pas abandonnée

`integrer_contexte` **rend** les pièces qu'il n'a pas su matérialiser (image
sans vision, document trop gros). L'orchestrateur les garde dans la file
(badge inchangé) et le signale vocalement : « je ne peux pas transmettre
l'image à ce cerveau ». L'abandon silencieux est le pire mode de défaillance —
l'utilisateur croirait son écran parti avec sa question. Idéalement,
l'incapacité est connue **avant** : `capacites()` permet au micro-LLM de ne
même pas proposer `ecran.joindre` quand le cerveau ne verra rien — la
grammaire de la règle est construite en intersectant outils autorisés et
capacités du backend courant.

### F.6 Un seul point de convergence, inchangé

Bouton 📥, raccourci, glisser-déposer, décision du micro-LLM, collage attendu :
**tous** produisent des Pièces dans la même file, vidée au même endroit, avec
les mêmes filtres. L'équivalence manuel/vocal du § 0 du récapitulatif est
préservée par construction — il n'y a toujours pas deux chemins à tenir
d'accord.

---

## G. Profils de modèle : le comportement est amovible, la sécurité ne l'est pas

### G.1 Le constat

Un prompt réglé pour UI-TARS est mauvais pour un Qwen-coder, et
réciproquement ; un modèle qui échoue au banc sur une règle ne devrait pas la
porter. Le descripteur monolithique force à re-régler à chaque changement de
GGUF. On le **scinde en deux** :

| Couche | Contenu | Change avec le modèle ? |
|---|---|---|
| **Socle** (`micro_llm.json`) | événements, catalogue d'outils, garde-fous, fallbacks, structure des règles (déclencheur, filtre, outils autorisés), topologie des processus | **non** |
| **Profil** (`profils_micro/<nom>.json`) | prompts (`systeme`, `prompt`, par règle et par état de processus), paramètres de sortie (`temperature`, `max_tokens`), activation des règles pour ce modèle | **oui — amovible** |

### G.2 Ce qu'un profil a le droit de toucher (liste blanche)

`systeme` · `prompt` · `sortie.*` · `actif` (par règle / par état). **Rien
d'autre.** Un profil ne peut pas élargir les outils d'une règle, toucher un
fallback, un garde-fou, un filtre ou une transition de processus : la
sécurité et la topologie appartiennent au socle. Un profil qui tente un champ
hors liste est **rejeté à la validation** (pas ignoré en silence — même
philosophie que les placeholders).

### G.3 Résolution en couches

```
socle  ◄─ profil_defaut  ◄─ profil de famille  ◄─ profil exact
```

- **Rattachement** : un profil déclare `"familles": ["qwen2.5", "ui-tars"]`
  (matching par sous-chaîne sur le nom du GGUF, comme les mmproj) et/ou
  `"modeles": ["Qwen2.5-3B-Instruct-Q4_K_M"]` (exact, prioritaire).
- **Fusion** : champ par champ, la couche la plus spécifique gagne ; ce qu'un
  profil ne redéfinit pas vient de la couche du dessous. Un GGUF sans profil
  tourne sur `profil_defaut` — jamais d'échec faute de profil.
- **Par tâche** : la Bibliothèque affecte un modèle par tâche (§ Bibliothèque) ;
  la résolution se fait donc **par règle**, selon le modèle qui la porte —
  deux modèles simultanés, deux profils actifs, aucun conflit.

### G.4 L'activation par profil résout la tension vision/arbitrage

`profils_micro/ui-tars.json` désactive les règles d'arbitrage fin (routage,
autorisations) et garde `look/locate/describe` ; `profils_micro/qwen-coder.json`
fait l'inverse. Le « il faut choisir » disparaît : chaque modèle ne porte que
ce pour quoi il est qualifié — et si un seul modèle est chargé, son profil dit
honnêtement ce qu'il ne fait pas (règle inerte, journalisée), plutôt que de le
faire mal.

### G.5 Qualification : un profil s'éprouve, ne se déclare pas

Le banc d'essai (A.3-5, C.5) devient l'outil de qualification : rejouer les
cas figés `{variables → action attendue}` d'une règle **avec** un couple
(modèle, profil) produit un score. En dessous d'un seuil, l'interface propose
de désactiver la règle dans ce profil — proposition, pas imposition, mais
tracée. Changer de GGUF sans rejouer le banc est le nouveau « ça devrait
marcher » : le format le permet, la doctrine le déconseille.

### G.6 Côté interface

L'onglet 🔧 Micro-LLM affiche le **profil résolu** pour le modèle couramment
affecté à chaque règle (badge : socle / défaut / famille / exact). L'éditeur
`✎` écrit dans le profil actif — jamais dans le socle par accident ; modifier
le socle est un geste distinct et explicite. Décocher une règle décoche dans
le profil : le socle reste complet, comme aujourd'hui.

---

## H. Les deux sorties de l'arbitre — et l'espace d'arguments fermé

### H.1 Exactement deux canaux, pas un de plus

Le micro-LLM en rôle d'**arbitre** (règles, processus) ne produit que :

| Canal | Forme | Débouché | Exemple |
|---|---|---|---|
| **Directive** | JSON contraint GBNF | la boucle agentique (l'algo exécute) | `{"outil":"flux.transmettre","arguments":{"piece":"pp_texte_courant"}}` |
| **Parole** | annonce d'action | la synthèse vocale, **et elle seule** | « Je joins le presse-papier. » |

**La parole n'est pas une conversation : c'est la déclinaison des actions.**
Elle n'existe que si l'utilisateur l'a activée (flag `vocalisation` par outil
au catalogue + `vocalisation.defaut` / `prefixe` — déjà dans le format), et
elle est **gabarisée en code** : chaque outil porte sa phrase d'annonce fixe,
le modèle n'y contribue pas. Zéro latence ajoutée, zéro dérive possible — un
micro-LLM muet par défaut, qui *peut* dire ce qu'il fait, jamais ce qu'il
pense.

**Une seule exception, circonscrite** : les actions `ask` / `explain` d'un
**processus** qui les déclare (assistance). Là, l'argument est du texte libre
du modèle, parlé — c'est le mécanisme même du processus, borné par sa
grammaire d'état. Hors processus, le micro-LLM ne produit **jamais** de texte
libre, même vocal.

**Le champ `pourquoi` des directives va au journal, pas à la voix.** C'est de
l'audit (« qui a décidé quoi, sur quelle base »), du texte libre du modèle —
le vocaliser réintroduirait de la génération dans l'annonce. L'annonce dit
*ce qui est fait* (gabarit) ; le journal garde *pourquoi* (modèle).

Règle absolue : **le texte libre du micro-LLM n'a qu'un seul débouché,
l'oreille de l'utilisateur — et uniquement via `ask`/`explain` d'un
processus.** Tout ce qui part vers un pipeline — gros LLM,
presse-papier, fichier, champ de l'interface — est une *référence* que l'algo
résout. Le modèle apprécie la situation (via les placeholders, § E) et rend
une directive d'arbitrage sur des données que l'algo connaît déjà ; il ne
transporte, ne transforme, ne recopie rien.

### H.2 Les arguments sont des poignées, l'espace d'arguments est fermé

Le § F fermait le contenu ; on ferme maintenant les **arguments**. Un argument
de directive n'est jamais une chaîne libre : c'est un **identifiant** parmi
les données que l'algo possède à l'instant de l'appel, énuméré dans la
grammaire :

| Type de poignée | Énumération au moment de l'appel |
|---|---|
| pièce | les pièces réellement en file (`pp_texte_courant`, `capture_1420`, …) |
| fichier | les fichiers du workspace candidats (déjà le mécanisme du « rapport de mars » : le matching par ressemblance est fait par l'algo, le modèle choisit dans la liste courte) |
| champ / valeur (`set`) | les `id` de champs visibles ; la valeur ∈ `options` du champ (ou modèles détectés par `model_discovery`) |
| sujet d'aide | les clés de `CONFIG_HELP` |
| événement à armer | les événements du catalogue |

La grammaire est donc **générée par appel** : squelette de la règle (outils
autorisés × capacités du backend, § F.5) + énumérations des poignées
disponibles. Compilation triviale, coût négligeable — et un chemin halluciné,
un champ inexistant ou une valeur hors options deviennent *inexprimables au
sampler*, pas rejetés après coup. Seuls `ask`/`explain` — actions de
processus — gardent un argument libre, précisément parce que leur débouché
est la voix.

### H.3 Les deux casquettes du modèle local (clarifie A.2)

Le régime « capteur » de A.2 (`describe`, `anonymize`, `introspect`) ne
contredit pas H.1 : ce ne sont **pas des sorties de la boucle d'arbitrage**.
Ce sont des **services de transformation** que *l'algo* appelle dans sa
chaîne de filtrage (confidentialité image/document), dont la sortie est
elle-même repassée au caviardage mécanique. Même poids de modèle,
deux casquettes distinctes :

| Casquette | Invoquée par | Sortie | Autorité |
|---|---|---|---|
| **Arbitre** | le moteur de règles / l'orchestrateur de processus | directive JSON ou parole | déclenche (l'algo exécute) |
| **Service** | l'algo, comme étape d'une chaîne de filtrage en code | texte / image transformés | aucune — re-filtré derrière, jamais décisionnel |

Un service ne peut pas émettre de directive ; un arbitre ne peut pas émettre
de contenu. La confusion des deux serait exactement le trou que F.1 ferme.

---

## I. Assistance sur application : le gros LLM guide, le micro-LLM tient le registre

### I.1 Renversement des rôles (remplace la politique d'escalade)

L'assistance pédagogique — expliquer, dialoguer, décider de l'orientation
suivante — est un travail *ouvert* : hors périmètre du micro-LLM (A.2). En
mode assistance, c'est donc le **cerveau principal** qui guide, dans son
canal vocal habituel. Le micro-LLM ne guide pas : il **passe les infos** (où
en est l'utilisateur) et **suit l'avancée** du processus d'après les retours
du principal. La politique d'escalade `never / on_demand / always` de
`tool_assist` est **obsolète** — remplacée par ce partage fixe :

| Acteur | Rôle en assistance |
|---|---|
| **Gros LLM** | pédagogie, dialogue, choix de l'orientation à chaque pas |
| **Orchestrateur (code)** | tient la FSM (§ B), assemble l'état, exécute les hooks GUI, sorties hors-bande |
| **Micro-LLM** | entrée en mode (routage du sujet — ensemble fermé), puis **greffier** : arbitre la transition quand le retour du principal est ambigu |

### I.2 Le tour type

```
parole user ──► orchestrateur : Pièce « état d'assistance »
                 {processus_id, etat_courant, ui_instantane,
                  extrait de doc de l'état, actions légales}
                        │ integrer_contexte (§ F) — pré-prompt ou document
                        ▼
                 GROS LLM : parle à l'utilisateur (canal vocal normal)
                            + termine par une ACTION BALISÉE :
                            [action: set confidentiality_level=sante]
                        │
                        ▼
                 code : parse la balise ── trouvée ─► hook GUI ─► transition FSM
                        └─ absente/illisible ─► MICRO-LLM (règle reponse_llm,
                           variables de processus § E.7) : classe le retour
                           parmi {actions légales de l'état} ∪ {aucune}
                           — grammaire d'état, poignées fermées (§ H.2)
                        ▼
                 nouvel état ──► tour suivant (sorties hors-bande testées avant)
```

Le canal de retour manquant de `gros_llm.demander` est ainsi **défini par
construction** : en assistance, chaque `reponse_llm` est routée vers le
processus courant avec ses variables d'état — le micro-LLM n'enchaîne pas sur
la réponse, il la *classe*.

### I.3 Ce que ça garantit

- **Le plan reste dans le code.** Le gros LLM propose l'orientation, mais la
  FSM valide : une action hors transitions légales de l'état est refusée et
  signalée — le principal est puissant, pas souverain. `set` garde sa
  confirmation (§ 5bis d'`assistant_config.md`), le fail-safe confidentialité
  (jamais baisser un cran sans confirmation) est vérifié **en code**, quel que
  soit le guide.
- **Le micro-LLM reste dans sa doctrine.** Sa seule tâche est un classement
  en ensemble fermé — actions légales de l'état courant — en dernier recours,
  quand la balise manque. Pas de pédagogie, pas de texte libre.
- **L'état d'assistance est une Pièce.** Compacte (§ E.7 : `etat_courant`,
  `ui_instantane`, `tours_restants`…), reconstruite à chaque tour, matérialisée
  selon le backend (§ F.4). Le gros LLM « sait où en est l'utilisateur » sans
  qu'on lui confie la tenue du registre.

### I.4 Dégradé sans cerveau principal — à trancher

`cerveau = aucun` (ou local minuscule) : plus de guide. Deux options :

- **(a) Assistance indisponible**, annoncé franchement (« il faut un cerveau
  principal pour l'assistance ») ;
- **(b) Guidage gabarisé minimal** : matching mots-clés → ouvrir
  l'onglet/section du sujet + vocaliser la `guidance` de `CONFIG_HELP`
  (texte en dur, aucun modèle) — un « ouvre-moi la bonne page » sans dialogue.

(b) est peu coûteux (tout existe dans `config_help.py`) et honnête sur ses
limites ; (a) est plus simple. Défaut proposé : (b).

---

## J. Les modes : des cadres empilés, rien de plus

### J.1 Un mode ne change pas le moteur — il conditionne le contexte

Être « en assistance », « en processus X à l'état Y », ou en nominal ne
change rien à la mécanique (règle → grammaire → directive). Un mode
conditionne exactement **deux choses** :

1. **l'accumulation des prompts système** — une pile de fragments :
   `système du profil (§ G)` + `fragment du mode` + `fragment de l'état` ;
2. **le sous-catalogue d'outils appelables** — donc la grammaire.

La grammaire d'un appel est l'**intersection de cinq facteurs**, tous connus
avant l'appel :

```
outils du catalogue (socle)
  ∩ outils de la règle / de l'état (attendu)
  ∩ outils du mode courant
  ∩ capacités du backend (§ F)
  ∩ autorisations UI (interrupteurs)
  ∩ condition de cerveau de la règle (§ O.1, « cerveaux », omis = tous)
```

Entrer dans un mode **pousse** un cadre (fragment de prompt + sous-catalogue),
en sortir le **dépile**. Le vocabulaire détaillé n'existe que pendant le mode
— généralisation du principe de la « phrase-porte » d'`enter_config_help` :
le contexte est maîtrisé parce qu'il est chargé à l'entrée et rendu à la
sortie, jamais accumulé. Pile bornée : nominal, + un mode, + un état de
processus. Pas d'imbrication au-delà (cohérent avec B.5 : pas de composition).

### J.2 Deux natures de pas : consultation et action

Un tour de micro-boucle est l'un ou l'autre :

| Nature | Débouché du résultat | Gros LLM appelé ? | Exemples |
|---|---|---|---|
| **Consultation** | revient **au micro-LLM**, comme poignées du tour suivant | **non** — cycle interne | `assistance.lister_applis` (liste des docs assistables — RAG local ou simple listing), `ui.etat` (instantané), `workspace.chercher` (candidats du « rapport de mars ») |
| **Action** | part vers le monde (GUI, flux, pièces, gros LLM) | selon l'outil | `flux.transmettre`, `set`, `presse_papier.joindre`, relais au principal |

Exemple complet — « aide-moi à utiliser [une appli] » :

```
événement prompt_utilisateur ─► règle route ─► directive :
  {"outil":"assistance.lister_applis"}          ◄─ CONSULTATION
     └─ l'algo répond : poignées {vocalagent, gimp, teams}   (0 appel cloud)
tour suivant (même règle, variable applis_candidates en plus) :
  {"outil":"assistance.entrer","arguments":{"appli":"gimp"}}  ◄─ ACTION
     └─ pousse le cadre du mode assistance ─► boucle § I
```

Symétriquement, une réponse du gros LLM (§ I.2) peut déclencher un **cycle
d'action** : la règle `reponse_llm` du processus classe le retour, l'algo
exécute le hook, la FSM avance — sans reparler au principal tant que le pas
n'en a pas besoin. Réflexion en amont d'une demande, action en aval d'une
réponse : les deux sens existent, toujours en pas bornés.

### J.3 Une consultation retourne des poignées, jamais du contenu

Prolongement direct de F.1/H.2 : le résultat d'une consultation est un
**catalogue borné** — liste courte d'identifiants normalisés (+ un libellé
d'une ligne chacun), injecté comme variable du tour suivant et énuméré dans
la grammaire. Une recherche RAG ne rend pas des passages au micro-LLM : elle
rend des **références** de passages ; si le contenu doit servir, il voyage en
Pièce vers le gros LLM (§ F), il ne transite pas par les tokens du micro.
Bornes : ≤ 8 poignées par consultation (au-delà, l'algo tronque aux
meilleures — c'est un choix de ranking code, pas de modèle), et une
consultation par poignée de résultat au maximum (pas de chaîne de
consultations ouverte : au bout de 2 consultations sans action, le
`sur_place_max` du processus s'applique).

### J.4 « Le même contexte » : la durée de vie d'une micro-boucle

La re-sollicitation après une consultation se fait **dans le même contexte** :
même prompt système, mêmes variables, plus le résultat en poignées. Ce
« même contexte » a une portée précise — **le temps de la micro-boucle d'une
règle** (consultation → re-sollicitation → conclusion = une seule
arbitration bornée), et pas au-delà : l'action émise, le contexte est jeté.
Entre deux événements, amnésie totale (§ D.1) ; la continuité inter-événements
reste l'affaire de l'armement ou d'un processus.

Argument de performance qui rend ces cycles quasi gratuits : côté llama.cpp,
le tour N+1 étant un **préfixe strict** du tour N augmenté du résultat, le
KV cache est réutilisé — la re-sollicitation ne repaie pas le prompt
initial. La latence marginale d'un cycle de consultation est celle du
résultat et de la directive, pas du contexte.

---

## K. Le relais au principal, et la voix des processus

### K.1 Le nœud de relais : panier accumulé, suite écrite dans le plan

Un processus peut, à un nœud `action`, **transmettre de lui-même** au cerveau
principal. Deux mécanismes précis :

- **Le panier du processus.** En cours de route, les nœuds peuvent produire
  des Pièces (§ F) — doc sélectionnée, instantané UI, fichier filtré — qui
  s'accumulent dans un panier **propre au processus** (distinct de la file
  nominale du badge). Le nœud de relais vide ce panier via
  `integrer_contexte`, puis envoie la demande assemblée par gabarit (les
  poignées y sont résolues par l'algo — le micro-LLM n'a pas rédigé la
  demande, il a choisi la branche qui y mène).
- **La suite est déclarée, pas décidée.** Le plan distingue deux natures de
  relais — et le micro-LLM choisit la branche qui y mène, jamais ce qu'on
  fait du retour :

  | Nature | Sémantique du retour | Suite dans le plan |
  |---|---|---|
  | **Relais technique** (intermédiaire) | un retour **technique**, matière du processus : le micro-LLM le **consulte** (balise parsée en code, greffier § I.2 en dernier recours) — il n'est **pas oralisé** tel quel | `attente` → transitions |
  | **Relais final** (le cas général de fin) | la réponse destinée à l'utilisateur | `attente` → nœud `oraliser` → `SORTIE.succes` |
  | *Exception :* relais sans attente | le principal répond dans son canal, le processus n'en saura rien | → `SORTIE.*` directement |

  En principe, donc : **un retour attendu est un retour technique** — s'il est
  attendu, c'est qu'il sert au processus. La réponse finale, elle, est
  attendue *pour être oralisée*, pas pour être arbitrée.

### K.1bis L'oralisation finale appartient au processus — puis on dépile

L'étape de fin d'un processus est en général un appel au principal dont le
retour est **oralisé** — et cette oralisation est **encore un nœud du
processus** (`oraliser` : nœud `action`, pur code, qui pousse le retour dans
le pipeline TTS existant). Conséquences concrètes de ce choix :

- les **sorties hors-bande** du processus couvrent la lecture finale — un
  « stop » pendant qu'il parle est traité par le processus, proprement ;
- le **journal** attribue la parole au processus (« qui a dit quoi, dans quel
  cadre ») ;
- la **fin est nette** : `SORTIE.*` n'est atteinte qu'après la parole. Alors
  seulement le cadre est dépilé (§ J.1), le panier et le contexte de
  micro-boucle sont jetés (§ J.4), et le micro-LLM revient au **mode nominal
  d'attente des hooks** — prêt pour l'événement suivant, amnésique comme il
  se doit (§ D.1). Cycle de vie complet : hook → règle → (processus) →
  SORTIE → hooks, et ainsi de suite.

### K.2 Trois voix, trois régimes

Ce qui atteint l'oreille de l'utilisateur pendant un processus relève de
trois régimes distincts, jamais mélangés :

| Voix | Contenu | Qui le produit | Condition |
|---|---|---|---|
| **Annonce d'étape** | « Je cherche la documentation. » | gabarit en code (§ H.1) | selon `voix_etapes` (§ K.2bis) et le drapeau `essentiel` du nœud |
| **Synthèse du technique** | une phrase sur un retour du principal jugé technique | le **principal lui-même** (§ K.3) | relais final : toujours ; relais techniques : si `voix_retours_techniques=on` (§ K.2bis) — le détail reste à l'écran et au journal |
| **Réponse du principal** | sa réponse à l'utilisateur | le principal | oralisée par le nœud `oraliser` du relais final (§ K.1bis) — même TTS, mais la parole appartient encore au processus |

Le micro-LLM n'apparaît dans aucune des trois : il n'a toujours qu'une voix
d'annonce gabarisée (H.1) — les processus n'y changent rien.

### K.2bis La verbosité est un réglage utilisateur, pas une décision de modèle

Ce que l'utilisateur entend d'un processus se règle par **deux paramètres**
(config, modifiables à chaud, onglet 🔧) — et un plancher non négociable :

| Paramètre | Valeurs | Effet |
|---|---|---|
| `voix_etapes` | `aucune` \| `essentiel` \| `toutes` | quelles annonces d'étapes sont dites : aucune ; celles marquées `essentiel: true` dans le plan (retour bref) ; toutes celles qui portent un gabarit |
| `voix_retours_techniques` | `off` \| `on` | dire aussi la synthèse `[vocal:]` des **relais techniques** (le détail reste à l'écran/journal — on ne lit jamais du JSON intégral à voix haute) |
| *(plancher)* | — | la **réponse finale du principal est toujours oralisée** (nœud `oraliser`, § K.1bis) — seul le mode silencieux global (`tts_silent`) peut l'éteindre, et il éteint tout |

Mécanique 100 % code : chaque nœud du plan porte (ou non) son gabarit
d'annonce et un drapeau `essentiel` ; le niveau filtre. Le modèle n'est
consulté pour aucune de ces paroles — la verbosité monte ou descend sans
toucher ni aux prompts ni à la latence des décisions. Défaut proposé :
`voix_etapes=essentiel`, `voix_retours_techniques=off` — on entend que ça
avance, sans le bruit de fond.

### K.3 Qui produit la « version très synthétique » ?

Pas le micro-LLM : résumer est une **génération de contenu**, hors doctrine
(F.1/H.1). La solution la moins coûteuse et la plus fiable : **le principal
se balise lui-même**. Le gabarit du relais le demande :

> « Si ta réponse est technique (code, configuration, sortie d'outil),
> termine par une ligne `[vocal: …]` — une seule phrase, dictable, qui dit
> l'essentiel à voix haute. »

Le code parse : `[vocal: …]` présente → cette phrase part au TTS, la réponse
complète va à l'écran et au journal. Absente → heuristique **en pur code**
(densité de code, longueur, blocs) qui tranche entre vocaliser tel quel et
annoncer « réponse affichée à l'écran ». Un gros modèle produit ces synthèses
remarquablement bien — c'est le bon outil au bon endroit ; le fallback
heuristique garantit qu'un principal qui ignore la consigne ne condamne pas
l'utilisateur à écouter du JSON.

---

## L. Interruptions et files : le processeur et ses IRQ

### L.1 Le moniteur : voir, et pouvoir couper

L'interface montre en permanence **où en est le micro-LLM** : pour chaque
processus en cours — il n'y en a normalement qu'un (pile bornée, § J.1) —
son identité, l'état courant, la progression (`tour x / tours_max`), la
dernière action, et un bouton **⏹ par processus**. C'est l'extension du
moniteur d'agents de l'onglet 🤖 et du ⏹ global existant (`Ctrl+Entrée`).

Le bouton est une **sortie hors-bande** (§ B.3) : pur code, testée avant
chaque appel au modèle, elle force `SORTIE.abandon` au prochain **point sûr**
— la frontière entre deux nœuds. On n'interrompt jamais un nœud au milieu de
son exécution (une écriture à moitié faite est pire qu'une écriture finie) ;
un appel modèle en cours, lui, est annulable (`Runtime.interrompre()` existe).
À l'abandon : panier jeté, cadre dépilé, journal marqué `abandon_manuel`.

### L.2 Le barge-in est une IRQ, le jugement est un processus réservé

Quand l'utilisateur parle pendant une activité, deux temps — comme sur un
processeur : **préemption physique immédiate en pur code**, puis **routine
d'interruption** qui juge.

**Temps 1 — préemption (0 ms de modèle) :** la synthèse se met en pause
(mécanisme barge-in existant) ; si une micro-boucle tourne, elle est
**suspendue au prochain point sûr** (l'état est gelé, pas détruit — c'est la
FSM externalisée qui rend la suspension triviale : il n'y a rien à
sauvegarder d'autre que « où on en est », qui est déjà une donnée).

**Temps 2 — la routine :** un **processus réservé** (`interruption`, défini
dans le socle, non désactivable), minuscule par construction — un ou deux
nœuds `decision`, entrée = `{parole_interruptrice, activite_en_cours}` :

| Contexte interrompu | Ensemble de décision (fermé) |
|---|---|
| **Micro-boucle en cours** | `reprendre` (la parole est mise en file, le processus repart de son état gelé) · `abandonner` (SORTIE.abandon propre, la parole est traitée en nominal — qui peut ouvrir un autre processus) |
| **Principal en train de parler / travailler** | `couper` (interruption du tour, la parole devient la nouvelle demande) · `mettre_en_file` (le principal finit, la parole attend) — c'est le jugement continuation/approbation existant, promu en règle du socle |

Deux dispositions contre l'ironie d'une routine d'interruption qui traîne :
la routine a son `tours_max` propre (2) et son fallback est **conservateur**
(`reprendre` / `mettre_en_file` : dans le doute, ne rien casser) ; et les
sorties hors-bande (Échap, ⏹, mots-stop) **court-circuitent la routine
elle-même** — le hors-bande bat l'IRQ, toujours.

### L.3 Les deux files : une seule en amont, une file de travaux en aval

Le bon mix n'est pas deux files d'entrée parallèles (micro / principal) —
deux files d'entrée, c'est une course permanente et un ordre d'arrivée à
réconcilier. C'est **une file unique en amont, une file de travaux en aval** :

```
paroles ┐
presse-papier ┤                      ┌─► traité localement (règle, processus)
fichiers ├─► FILE D'ÉVÉNEMENTS ─► routage ─┤
courriels ┤   (unique, typée,   (règles § D) └─► FILE DU PRINCIPAL ─► cerveau
retours LLM ┘  priorisée)                       (travaux assemblés)   (séquentiel)
```

**File d'événements (amont, unique).** Tout entre là, horodaté et typé.
Prélèvement atomique (mécanisme existant, éprouvé à 600 éléments
concurrents). Trois propriétés :

- **Priorités par nature**, pas seulement l'ordre d'arrivée :
  hors-bande (n'entre même pas en file) > parole utilisateur > retours du
  principal attendus par un processus > capteurs armés > capteurs de fond
  (courriel, presse-papier non armé).
- **Coalescence par type** pour les capteurs de fond : deux changements de
  presse-papier avant traitement = seul le dernier compte ; dix courriels =
  un événement porteur de dix. La parole, elle, ne se coalesce **jamais** —
  chaque énoncé est traité ou explicitement signalé perdu.
- **Bornes et débordement** : file bornée ; en débordement, les capteurs de
  fond sont jetés (journalisés), la parole jamais — au pire elle attend et le
  bouton 🗑 existant vide sur ordre.

**File du principal (aval).** Elle ne contient pas des « demandes brutes »
mais des **travaux finis d'assemblage** : prompt gabarisé + pièces déjà
intégrées (`integrer_contexte` fait, § F). Profondeur faible par nature
(0–1 en usage normal), consommation strictement séquentielle — les cerveaux
(Claude, Copilot, GGUF) ne tournent qu'un tour à la fois. La parole mise en
file par la routine d'interruption (L.2) retourne en **amont**, pas en aval :
elle repassera par le routage, car le contexte aura changé entre-temps.

**L'invariant qui relie les deux** : rien n'entre en aval sans être passé par
le routage amont. Le micro-LLM ne « possède » pas de file — il est un
consommateur du routage, comme les processus. Une seule origine, un seul
ordre, deux destinations.

---

## M. Lier modèles et processus : par capacités, pas par noms

### M.1 Le découplage

Un plan qui nommerait un modèle (« cet état tourne sur Qwen2.5-3B ») serait
mort au premier changement de GGUF. Le lien se fait par **capacités** :

- une **étape** (ou une règle) déclare ce qu'elle **exige** :
  `"exige": ["arbitrage"]` ;
- un **modèle** déclare (ou se voit reconnaître) ce qu'il **offre** :
  `"capacites": ["arbitrage", "vision"]` ;
- **l'application résout** : pour chaque règle/état, un modèle chargé dont
  `capacites ⊇ exige` — c'est le travail de la Bibliothèque (affectation par
  tâche), plus une contrainte de typage. Pas de modèle compatible → règle ou
  processus **inerte**, journalisé (fail-closed habituel), et l'onglet 🔧 le
  montre.

Les plans restent portables ; les profils (§ G) adaptent les prompts ; le
typage décide qui joue.

### M.2 Le vocabulaire des capacités (fermé, court)

| Capacité | Ce qu'elle certifie | Comment on la reconnaît |
|---|---|---|
| `arbitrage` | décisions GBNF fiables sur ensembles fermés (instruct) | **par le banc** (§ G.5) : un modèle la gagne en passant les cas figés des règles de décision |
| `vlm_general` | comprendre une image : describe, lire un écran, répondre sur son contenu | prérequis auto-détecté (mmproj compatible, `model_discovery`) + qualification au banc sur images de référence |
| `vlm_grounding` | **localiser** précisément un élément à l'écran (coordonnées) — UI-TARS | même prérequis mmproj, mais gagnée **au banc**, objectivement : erreur en pixels sur des captures de référence annotées |
| `redaction` | services de transformation de texte (anonymiser, introspecter) | déclarée ; qualifiée par les tests du caviardage |

Les deux capacités VLM sont **disjointes à dessein** : ton constat de départ
(« UI-TARS voit à 2 px près mais raisonne mal ») dit exactement qu'un modèle
peut avoir l'une sans l'autre. Un plan d'automatisation d'appli externe
exigera `vlm_grounding` pour ses nœuds de localisation et, souvent, un
*autre* modèle `arbitrage` pour ses nœuds de décision — la résolution par
capacités rend ce partage naturel au lieu d'en faire un dilemme.

**« Planification » n'est pas une capacité de micro-LLM** — volontairement.
Dans cette architecture, les plans sont des *données* (B.1) : aucun état
n'exigera jamais « sait planifier » d'un petit modèle. Si un jour des plans
sont rédigés par un modèle, ce sera le gros LLM, hors ligne, validés par
`valider()` — une capacité du *principal*, pas du micro.

Le vocabulaire est extensible mais chaque ajout suit la discipline E.8 :
une définition, un mode de reconnaissance (auto-détection, déclaration, ou
banc), et des cas de test.

### M.3 Les trois couches de configuration — simple dehors, précis dedans

La crainte légitime : que le JSON devienne une usine. La réponse est la
séparation stricte de **trois questions**, chacune dans sa couche, chacune
avec son interface :

| Couche | Question | Où | Qui la touche |
|---|---|---|---|
| **Comportements** | « qu'est-ce que j'active ? » | cases à cocher de l'onglet 🔧 (= règles et processus livrés, on/off) | tout utilisateur |
| **Câblage & plans** | « quel hook déclenche quel processus, et quel est son déroulé ? » | `micro_llm.json` (socle) : règles `hook → processus`, plans § B.2 avec `exige` par état | utilisateur averti |
| **Modèles** | « quels modèles, avec quelles capacités, et quels prompts ? » | onglet 🧠 (capacités : auto-détectées + éditables) et `profils_micro/*.json` (prompts) | utilisateur averti / le banc |

L'utilisateur simple ne voit que la première couche. La résolution
capacités → affectations est **calculée et affichée**, jamais demandée : au
chargement et à chaque changement de modèle, l'application recalcule qui
fait quoi, et montre ce qui vient de devenir inerte. Le JSON reste ce qu'il
a toujours été ici : la vérité lisible et diffable de ce que les cases à
cocher pilotent.

### M.4 Résolution automatique : natives, replis, et l'ordre comme départage

La configuration doit rester à zéro effort dans le cas courant : **on dépose
des GGUF, l'application déduit le reste**.

**Typage automatique à l'ajout** (aucune saisie) :

| Détection (`model_discovery`) | Type | Capacités **natives** | Capacités **de repli** |
|---|---|---|---|
| GGUF **sans** mmproj compatible | LLM | `arbitrage`, `redaction` | — |
| GGUF **avec** mmproj compatible | VLM | `vlm_general` (+ `vlm_grounding` si famille connue : ui-tars…) | `arbitrage`, `redaction` |

Une capacité **native** est ce que le modèle offre pleinement ; une capacité
**de repli** est ce qu'il *peut* faire faute de mieux (un VLM sait arbitrer —
moins bien qu'un instruct, mieux que rien). Un LLM n'a **jamais** de repli
vision : sans mmproj, pas de pixels — contrainte physique, pas de préférence.
Les capacités auto-attribuées sont **présumées** ; le banc (§ G.5) les
confirme ou les révoque (badge : présumée / prouvée ✓ / révoquée). L'expert
peut tout surcharger dans l'onglet 🧠 ; personne n'y est obligé.

**Résolution d'une exigence** (`exige` d'un état ou d'une règle) :

```
1. premier modèle déclaré dont la capacité est NATIVE     ← ordre de déclaration
2. sinon, premier modèle où elle est DE REPLI             ← ordre de déclaration
3. sinon → règle/état INERTE, journalisé, visible à l'écran
```

L'**ordre de déclaration départage à niveau égal** — et seulement à niveau
égal. C'est le raffinement sur « l'ordre prime » brut : si UI-TARS est
déclaré premier et Qwen-3B second, l'ordre seul donnerait l'arbitrage à
UI-TARS, le pire choix ; le niveau natif > repli donne l'arbitrage à Qwen et
la vision à UI-TARS, **quel que soit l'ordre**. L'ordre ne tranche plus que
les vrais ex æquo (deux instruct chargés : le premier arbitre).

**Les trois situations types, sans une ligne de config :**

| Chargé | Résultat |
|---|---|
| un LLM seul | arbitrage + redaction ; les règles vision **inertes** (et affichées telles) |
| un VLM seul | tout : vision en natif, arbitrage/redaction en repli — « il fait tout » sans qu'on l'ait déclaré |
| LLM + VLM | chacun son métier : l'instruct arbitre, le VLM voit — l'affectation calculée, affichée, jamais demandée |

L'onglet 🧠 liste les modèles **dans l'ordre de déclaration** (réordonnables
par glissement), avec type et pastilles de capacités ; l'affectation résolue
(tâche → modèle, avec la raison : natif / repli / rang) est affichée en
lecture seule. En JSON, le cas courant tient en une liste ordonnée de
chemins ; `capacites` n'apparaît que si on surcharge.

---

## N. Ce qu'un processus produit — et qui écrit les plans

### N.1 Le nœud `question` : demander à l'utilisateur, attendre sa voix

Un plan peut prévoir de **demander quelque chose à l'utilisateur**. Le nœud
`question` a deux modes, déclarés dans le plan :

| Mode | Qui formule | Quand l'employer |
|---|---|---|
| `gabarit` (**défaut**) | code — message de synthèse forcé, variables interpolées (« J'ai trouvé {n} courriels de {expediteur}, je lis le plus récent ? ») | dès que la question est prévisible à l'écriture du plan — zéro latence, zéro dérive |
| `modele` | le micro-LLM — texte libre, débouché voix (l'exception H.1, ouverte à tout processus qui la déclare) | quand la question dépend d'un contexte d'exécution qu'un gabarit ne sait pas exprimer |

Dans les deux cas, le nœud enchaîne sur une `attente` de la **réponse
vocale**, qui revient au tour suivant comme variable (`reponse_utilisateur`,
txt≤400) — matière d'un nœud `decision` en aval. Le cycle question → réponse
est un cycle légal du graphe (§ B.8) : il traverse une attente, l'information
nouvelle entre.

### N.2 Les connecteurs dans les plans : courriels et consorts

Un plan peut prévoir d'**aller chercher** — courriels aujourd'hui, RAG et web
demain. Rien de nouveau à inventer, les régimes existants couvrent tout :

- `courriel.lister` est une **consultation** (§ J.2) : retour en poignées
  (`{id, expéditeur, objet}` × ≤ 8) — jamais les corps par les tokens du
  micro ;
- `courriel.lire` est une **action** qui produit une **Pièce** (§ F), filtrée
  comme un document déposé, versée au panier du processus — destinée au
  principal, pas au micro ;
- le tout sous les autorisations et le catalogue habituels : un connecteur
  coupé rend les nœuds qui l'exigent inertes, et le plan doit prévoir la
  branche (fallback d'état).

### N.3 Le principe, et la chaîne de fabrication des plans

**Un processus produit ce que le micro-LLM seul ne peut pas produire.** Aucun
3B ne sait « vérifier mes courriels, me demander lequel lire, le résumer au
principal » — mais chaque pas de ce trajet est une décision fermée, une
consultation bornée ou une action de code. L'intelligence du trajet est dans
le **plan** ; le modèle ne fournit que les embranchements. C'est la thèse
A.0 rendue productive : la composition de pas triviaux, contrainte par le
graphe, fabrique une capacité qu'aucun des pas ne possède.

D'où la chaîne de fabrication, qui assigne chaque rôle au bon acteur :

```
CONCEPTION (vibe coding)          CHARGEMENT              RUNTIME
Claude Opus 5 rédige les plans ─► valider() contrôle ─► le micro-LLM exécute
(DAG des micro-processus         (atteignabilité,        (choix de branche,
 déclenchés par les hooks,        acyclicité machine,     rien d'autre)
 revus par l'humain)              fallbacks, budgets)
```

Le gros modèle **planifie à la conception**, jamais au runtime : les plans
qu'il rédige sont des données, revues et validées comme n'importe quel
`micro_llm.json` écrit à la main. Les deux régimes de confiance restent
étanches — fiable par capacité en amont de la validation, fiable par
construction en aval — et `valider()` est la douane entre les deux.

---

## O. Quand le micro-LLM sert : activation conditionnelle

### O.1 Trois raisons d'être, trois régimes d'activation

Le micro-LLM n'est pas toujours actif — et la raison de l'activer dépend du
cerveau principal :

| Raison | Pour qui | Nature |
|---|---|---|
| **Les mains** | Copilot (aucune agentique : quelqu'un doit joindre, capturer, transmettre) | **structurelle** — sans micro/boutons, ces trajets n'existent pas |
| **L'économiseur** | Claude agentique (une capture + un caviardage locaux épargnent des appels d'outils, des tokens et des allers-retours) | **de confort** — Claude saurait faire, le local fait plus vite et moins cher |
| **Le garant de confidentialité** | tous | **obligatoire dès que le mode l'exige** — caviarder *avant* envoi ne peut être que local : demander au cerveau cloud de caviarder ce qu'on ne veut pas lui montrer est une contradiction dans les termes |

Concrètement, une règle du socle peut porter une condition d'activation par
cerveau (`"cerveaux": ["copilot"]`, omis = tous) — sixième facteur de
l'intersection § J.1. Les défauts livrés : trajets de jonction actifs pour
Copilot ; pour Claude, actifs aussi (économiseur) mais débrayables d'une
case ; filtres de confidentialité indépendants du cerveau, comme toujours.

### O.2 Le trajet type : « regarde mon écran »

```
mode confidentialité image ?
├─ off      → capture → Pièce → principal (DIRECT — aucun micro-LLM requis,
│             la règle de montée reste un simple déclencheur code)
└─ actif    → capacité redaction / vlm_general disponible ?
    ├─ oui  → service local (describe / redact) → [aperçu-éditeur si
    │         le mode le demande] → Pièce filtrée → principal
    └─ non  → pré-caviardage automatique INDISPONIBLE (annoncé)
              → repli : ÉDITEUR MANUEL (image_editor — toujours disponible)
                  ├─ validé  → Pièce (caviardée main) → principal
                  └─ annulé / pas d'UI → RIEN ne part (fail-closed intact)
```

### O.3 Confort et garantie : ce que « pas de pré-caviardage » veut dire

Distinction à ne jamais perdre, parce qu'elle réconcilie deux exigences qui
semblent se contredire :

- Le **pré-caviardage micro-LLM** est un **confort** : une proposition
  automatique qui économise des rectangles à l'utilisateur. Aucun modèle
  capable → pas de confort, on passe au repli — et on l'**annonce**
  (« caviardage automatique indisponible, je t'ouvre l'éditeur »).
- **Le repli manuel s'impose même s'il n'était pas configuré.** Si le
  pré-caviardage automatique était demandé mais qu'aucun audit utilisateur
  n'était prévu dans la règle, la règle **change à l'exécution** : l'éditeur
  manuel est injecté quand même. La perte d'une capacité **élève** le niveau
  d'intervention humaine, elle ne le baisse jamais — même famille que le
  cran de confidentialité relevé automatiquement par un régime protecteur.
- Le **régime de confidentialité** est une **garantie**, et elle ne se
  dégrade jamais en silence : si le régime exige un traitement, le contenu ne
  part pas sans lui. Le repli universel est **l'humain** — l'éditeur manuel
  est la seule « capacité » toujours présente. À défaut (refus, pas
  d'interface), rien ne part : l'invariant historique (« si le filtre ne peut
  pas s'appliquer, le document n'est pas transmis ») reste la loi.

Autrement dit : l'absence de micro-LLM peut coûter du **confort**, jamais de
la **protection**. Et le caviardage mécanique (`scrub_identifiants`) reste,
comme toujours, derrière tout caviardage par modèle — l'un n'a jamais
remplacé l'autre.

---

## P. La cible : une agentique locale pour un cerveau sans mains

### P.1 L'énoncé

Ce qui est attendu, à terme, des micro-processus : **donner à Copilot une
capacité agentique locale comparable à celle du Claude SDK**. Claude apporte
son agentique avec lui (outils, code, fichiers — elle vit *chez* le cerveau) ;
Copilot est un cerveau nu piloté dans un navigateur. Pour lui, l'agentique
doit vivre **autour** : c'est exactement ce que forment, assemblés, le
micro-LLM (arbitre), les plans (orchestration), les Pièces (perception qui
monte), les hooks et connecteurs (action qui descend).

| Fonction agentique | Chez Claude SDK | Ici, pour Copilot |
|---|---|---|
| Percevoir | ses outils (lecture fichiers, captures…) | capteurs locaux → Pièces (écran, presse-papier, fichiers, courriels) |
| Agir | ses outils (écriture, Bash…) | hooks GUI, descente presse-papier, connecteurs — sous autorisations/confirmations identiques |
| Raisonner | le modèle | Copilot (le relais, § K) |
| Orchestrer | la boucle ouverte du modèle | **les plans** (§ B) |

### P.2 La différence structurelle, assumée

Chez Claude, le gros modèle choisit ses outils en boucle ouverte — agentique
**fiable par capacité**. Ici, la boucle est le plan — agentique **fiable par
construction**. Le prix est connu et accepté : cette agentique-là ne couvre
que les trajets *écrits*. Un besoin hors plan n'est pas improvisé — il est
couvert en **écrivant un plan de plus** (rédigé par Opus à la conception,
validé, § N.3), pas en espérant que le système se débrouille. En
contrepartie : prévisible, auditable, interruptible, confidentialité par
construction — quatre propriétés que la boucle ouverte n'offre qu'en
promesse.

### P.3 La progressivité

L'équivalence se construit plan par plan, calée sur les étages du plan de
développement : étage 6 donne les premiers trajets (joindre, demander,
collage attendu) ; puis les connecteurs (courriel, § N.2) élargissent la
perception ; puis l'automatisation externe UI-TARS (`vlm_grounding`) donnera
les mains sur d'autres applications. Chaque plan ajouté est un « outil » que
cette agentique gagne — le catalogue de l'agentique Copilot, c'est la
bibliothèque de plans.

La question des actions à risque offertes à ce runtime est tranchée en § Q :
classes de risque en code, validation vocale comme signature, « pour tous »
borné — l'arbitre n'accorde seul que le réversible et local.

---

## Q. Valider les actions à risque : la voix comme signature

### Q.1 La table risque → validation

Chaque outil du catalogue porte sa classe de risque **en code** (la table qui
alimente `outil_risque`, § E.6). La classe fixe la politique de validation —
avec ou sans micro-LLM :

| Classe | Exemples | Sans micro-LLM (Claude direct) | Avec micro-LLM |
|---|---|---|---|
| `lecture` | joindre le presse-papier, lister les courriels, capturer (sous interrupteurs UI) | demande du SDK, oralisée → « oui/ok » attendu | **accord silencieux** par l'arbitre (le filtrage existant) |
| `ecriture` | écrire le presse-papier, `set` de config, créer un fichier | validation orale ou visuelle | l'arbitre juge : cohérent avec la demande → accord annoncé ; sinon → validation orale |
| `execution` / `reseau` | lancer une commande, requête sortante | validation orale **explicite** | **toujours** validation orale (nœud `question` gabarit) — l'arbitre ne peut pas accorder seul |
| `destruction` | supprimer, écraser, envoyer un courriel | validation orale explicite, **jamais** couverte par « pour tous » | idem — la classe est hors de portée de l'arbitre ET du « pour tous » |

Principe : l'arbitre micro-LLM ne peut accorder seul que ce qui est
réversible et local. Au-delà, il ne fait que **formuler la demande de
validation** (gabarit + contexte) — la signature reste humaine.

### Q.2 L'assentiment vocal est un lexique en code, pas un jugement de modèle

Quand une validation est attendue, la reconnaissance du oui/non est du
**pur code**, comme les mots-stop : lexique fermé, insensible à la casse —
accord (« oui », « ok », « vas-y », « d'accord », « valide »), refus
(« non », « annule », « stop »), extension (« oui pour tous », « ok pour
tout »). Trois règles :

- **ambigu → on redemande** (gabarit reformulé), deux tentatives, puis refus ;
- **silence vaut non** : timeout d'attente → l'action est refusée,
  journalisée `refus_silence` — jamais d'accord par défaut ;
- pendant une attente de validation, le jugement continuation/approbation du
  barge-in est **court-circuité** : la parole est comparée au lexique,
  point — pas d'interprétation.

### Q.3 « Pour tous » : une portée, pas un blanc-seing

« Ok pour tous » accorde **par outil** (pas globalement), **pour la session**
(pas persisté), révocable à la voix (« retire les autorisations ») et via les
interrupteurs. C'est l'équivalent vocal du « toujours » du dialogue
d'autorisation existant. Les classes `destruction` — et `execution` si le
cran de confidentialité est au niveau santé — n'y sont **jamais éligibles** :
chaque occurrence se signe. Chaque accord « pour tous » est journalisé avec
sa portée et son heure — l'audit sait qui a ouvert quelle porte.

### Q.4 La modalité est un réglage, l'exigence est une politique

L'utilisateur peut **désactiver la validation orale**. Ce qu'il débraye alors,
c'est la *modalité*, pas l'*exigence* : une action qui requiert validation la
requiert toujours — elle passe simplement par le **dialogue visuel** existant
(boutons Autoriser / Refuser / Toujours). La bascule joue aussi toute seule :
sortie audio coupée (`tts_silent`, mode réunion) ou attente vocale
inopérante → validation visuelle, automatiquement. Et si aucune des deux
modalités n'est disponible (pas d'interface), la règle historique s'applique :
**refus** — les modes qui demandent un avis refusent en l'absence de moyen de
le donner. Aucune combinaison de réglages ne produit une action à risque
validée par personne.
