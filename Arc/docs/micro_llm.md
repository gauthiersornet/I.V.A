# Micro-LLM — descripteur de comportement

Le micro-LLM est le **second cerveau** : local, résident, rapide, il ne parle
jamais de lui-même à l'interlocuteur. Son comportement n'est pas codé en dur —
il est **décrit** par un document JSON que l'interface génère à partir de cases
à cocher, et que l'utilisateur averti peut éditer à la main.

Ce document spécifie ce format. Voir [assistant_config.md](assistant_config.md)
pour la boucle agentique dont il généralise le principe.

---

## 1. Le principe

Trois notions, et rien d'autre :

| Notion | Ce que c'est |
|---|---|
| **Événement** | quelque chose s'est produit (l'utilisateur a parlé, collé, coupé son micro, déposé un fichier…) |
| **Règle** | « quand tel événement survient, demande *ceci* au micro-LLM, et fais *cela* du résultat » |
| **Outil** | une capacité que le micro-LLM peut appeler (presse-papier, écran, courriel, gros LLM…), exécutée par l'application |

Le descripteur est une **liste de règles** plus un **catalogue d'outils**. Rien
n'est implicite : une case cochée dans l'interface écrit *tous* les paramètres
de la règle correspondante, prompt compris. Le JSON reste donc lisible,
diffable, et modifiable sans deviner ce qui tourne en coulisse.

---

## 2. Structure générale

```jsonc
{
  "version": 1,
  "actif": true,

  "garde_fous": {
    "tours_max": 12,              // boucle agentique : plafond dur
    "timeout_s": 60,              // sans progrès → sortie
    "appels_max_par_minute": 20,  // « hyper réactif » ≠ « hyper coûteux »
    "journal": true               // trace auditable de chaque déclenchement
  },

  "vocalisation": {
    "defaut": false,              // annoncer les actions à voix haute ?
    "prefixe": ""                 // ex. « Micro-assistant : »
  },

  "outils": { /* § 5 */ },
  "regles": [ /* § 3 */ ]
}
```

---

## 3. Une règle

```jsonc
{
  "id": "router_avant_gros_llm",
  "titre": "Router la demande avant le gros LLM",
  "actif": true,

  "declencheur": {
    "evenement": "prompt_utilisateur",
    "moment": "avant",            // avant | apres | immediat
    "filtre": {},                 // § 4.3
    "anti_rebond_ms": 0,
    "armement": "toujours"        // toujours | sur_invitation
  },

  "systeme": "Tu routes la demande d'un utilisateur…",
  "prompt": "{{user_prompt}}",

  "sortie": { "max_tokens": 200, "temperature": 0.0 },

  "outils": ["flux.transmettre", "flux.repondre"],   // § 5, § 6
  "boucle": { "actif": false, "tours_max": 6 }
}
```

Le micro-LLM **n'émet jamais de texte libre** : sa sortie est toujours un appel
de fonction. Une règle se définit donc entièrement par les outils qu'elle
autorise — y compris son effet sur le pipeline, qui est lui aussi un outil
(famille `flux.*`, § 6.1). Il n'y a pas de champ « effet » à tenir en accord
avec le prompt : ce que la règle peut faire, c'est exactement ce qu'elle peut
appeler.

### 3.1 `moment` — où la règle s'insère

- **`avant`** : pré-traitement. La règle s'exécute *avant* que le cerveau vocal
  ne reçoive quoi que ce soit. Elle peut réécrire, enrichir ou détourner la
  demande.
- **`apres`** : post-traitement. La règle voit la réponse du cerveau vocal et
  peut la reformuler, l'annoter, ou déclencher une action.
- **`immediat`** : l'événement n'a pas de « avant/après » (un collage, une
  capture d'écran). La règle s'exécute pour elle-même.

### 3.2 `armement` — les règles dormantes

`"armement": "sur_invitation"` rend la règle **inactive par défaut**. Elle ne se
déclenche que si une règle précédente l'a armée via l'action `attendre`.

C'est ce qui permet le scénario « j'ai collé ce que tu m'avais demandé » : le
micro-LLM dit *« copie-moi le message d'erreur »*, arme `presse_papier_change`
pour 120 secondes, et le prochain collage lui revient **avec le contexte de sa
propre demande** — au lieu d'analyser à l'aveugle tout ce qui passe par le
presse-papier.

---

## 4. Événements et variables

### 4.1 Catalogue

| Événement | Quand | Moments admis |
|---|---|---|
| `prompt_utilisateur` | une demande part vers le cerveau vocal | `avant` |
| `reponse_llm` | le cerveau vocal a fini de répondre | `apres` |
| `permission_demandee` | le cerveau vocal réclame une autorisation d'outil | `avant` |
| `presse_papier_change` | le presse-papier a changé | `immediat` |
| `capture_ecran` | une capture vient d'être prise | `immediat` |
| `fichier_depose` | un fichier est glissé dans l'application | `immediat` |
| `courriel_recu` | un courriel non lu est détecté | `immediat` |
| `micro_coupe` / `micro_actif` | l'utilisateur coupe / rétablit son micro | `immediat` |
| `voix_inconnue` | une voix hors carnet est stabilisée | `immediat` |
| `silence` | aucune parole depuis N secondes | `immediat` |
| `demande_aide` | l'utilisateur demande de l'aide sur l'application | `immediat` |
| `session_demarree` / `session_arretee` | cycle de vie | `immediat` |

### 4.2 Variables disponibles

Toujours : `{{horodatage}}`, `{{locuteur}}`, `{{workspace}}`,
`{{conversation}}` (N derniers tours), `{{config}}` (réglages courants).

Selon l'événement :

| Événement | Variables propres |
|---|---|
| `prompt_utilisateur` | `{{user_prompt}}` |
| `reponse_llm` | `{{reponse_llm}}`, `{{user_prompt}}` |
| `permission_demandee` | `{{outil}}`, `{{arguments}}`, `{{justification}}` |
| `presse_papier_change` | `{{presse_papier}}`, `{{presse_papier_type}}`, `{{attente}}` |
| `capture_ecran` | `{{image}}` (nécessite un mmproj), `{{ecran_texte}}` |
| `fichier_depose` | `{{fichier}}`, `{{fichier_ext}}`, `{{fichier_texte}}` |
| `courriel_recu` | `{{courriel_objet}}`, `{{courriel_de}}`, `{{courriel_corps}}` |
| `voix_inconnue` | `{{voix_id}}`, `{{voix_duree_s}}` |

> **Règle de validation** : un placeholder qui n'existe pas pour l'événement
> déclencheur est une **erreur de configuration**, signalée au chargement. Sans
> ce contrôle, une règle mal branchée enverrait silencieusement un prompt vide
> au modèle — le pire des échecs, parce qu'il ressemble à un succès.

### 4.3 Filtres

```jsonc
"filtre": {
  "extensions": [".docx", ".pdf"],   // fichier_depose
  "taille_min": 40,                  // presse_papier_change (caractères)
  "types": ["texte"],                // texte | image | fichier
  "contient": "erreur|exception",    // expression régulière
  "locuteurs": ["Gauthier"]          // restreindre à certaines voix
}
```

Un filtre n'est pas un détail de confort : c'est du **pur code, évalué avant
d'appeler le modèle**. Une règle sur `prompt_utilisateur` sans filtre ajoute
sa latence (3 à 4 s avec un 7B) à *chaque* prise de parole. Avec
`"contient": "presse[- ]?papi|copi|coll[ée]"`, le modèle n'est consulté que
lorsque les mots de l'utilisateur peuvent le concerner — et le coût tombe à
zéro le reste du temps.

`contient` porte sur les variables **propres** à l'événement, jamais sur les
communes : chercher dans `{{conversation}}` ferait déclencher la règle à tous
les tours à cause d'un mot prononcé dix minutes plus tôt.

---

## 5. Outils (« MCP »)

Le catalogue déclare **une fois** ce que le micro-LLM peut faire ; chaque règle
n'en autorise qu'un sous-ensemble. Un outil absent de la liste d'une règle est
invisible pour le modèle pendant cette règle — pas seulement refusé.

```jsonc
"outils": {
  "presse_papier.lire":   { "actif": true,  "confirmation": "aucune",     "vocaliser": false },
  "presse_papier.ecrire": { "actif": true,  "confirmation": "messagebox", "vocaliser": true,
                            "annonce": "Je copie {{quoi}} dans le presse-papier." },
  "ecran.capturer":       { "actif": true,  "confirmation": "messagebox", "vocaliser": true },
  "fichiers.lister":      { "actif": true,  "confirmation": "aucune",     "vocaliser": false, "racine": "workspace" },
  "fichiers.lire":        { "actif": true,  "confirmation": "aucune",     "vocaliser": false, "racine": "workspace" },
  "fichiers.ecrire":      { "actif": false, "confirmation": "messagebox", "vocaliser": true,  "racine": "workspace" },
  "courriel.lister":      { "actif": false, "confirmation": "messagebox", "vocaliser": true },
  "courriel.lire":        { "actif": false, "confirmation": "messagebox", "vocaliser": true },
  "gros_llm.demander":    { "actif": true,  "confirmation": "aucune",     "vocaliser": true,
                            "annonce": "Je demande au grand modèle." },
  "voix.dire":            { "actif": true,  "confirmation": "aucune",     "vocaliser": false },
  "appli.aide":           { "actif": true,  "confirmation": "aucune",     "vocaliser": false },
  "appli.regler":         { "actif": true,  "confirmation": "messagebox", "vocaliser": true },
  "attendre":             { "actif": true,  "confirmation": "aucune",     "vocaliser": true }
}
```

### 5.1 Modes de confirmation

| Mode | Comportement |
|---|---|
| `aucune` | exécution directe |
| `messagebox` | fenêtre modale : l'utilisateur valide ou refuse |
| `vocale` | l'application demande à voix haute et attend une réponse parlée |
| `premiere_fois` | `messagebox` au premier appel de la session, puis `aucune` |

`vocale` est le mode qui répond à ton idée inverse : **le micro-LLM sert à
valider vocalement les autorisations du gros LLM**. La règle
`permission_demandee` reçoit `{{outil}}` / `{{arguments}}`, décide si c'est
anodin, et n'interrompt l'utilisateur que dans le cas contraire.

### 5.1bis Vocalisation des actions

`vocaliser` dit si l'action est **annoncée à voix haute au moment de son
exécution**. C'est distinct de la confirmation : confirmer, c'est demander la
permission avant ; vocaliser, c'est tenir l'utilisateur au courant pendant.

- `annonce` fournit une formule fixe, avec les arguments de l'appel en
  placeholders (`{{quoi}}`, `{{chemin}}`…) ;
- sans `annonce`, c'est le champ `pourquoi` de l'appel — donc la formulation du
  modèle — qui est prononcé.

Un défaut global existe dans `vocalisation` (§ 2) ; la valeur par outil prime.
Les annonces passent par le même lecteur que le cerveau vocal : elles se
**mettent en file** derrière une réponse en cours plutôt que de la couper.

### 5.1ter Ce que l'application joint elle-même

Plusieurs outils existent en double : une version où le modèle fournit le
texte, une où l'application le prélève.

| Le modèle recopie | L'application prélève |
|---|---|
| `flux.enrichir(ajout)` | `presse_papier.joindre()` |
| `presse_papier.ecrire(texte)` | `presse_papier.copier_bloc(index)` |

**Préférer systématiquement la seconde colonne** dès que la matière dépasse
quelques mots. Faire restituer des centaines de jetons à un petit modèle, à
travers un sampler contraint, coûte cher et rate souvent : en test, il résume,
tronque, ou pose une question vide de substance. Le modèle décide *quoi faire* ;
l'application fournit *la matière*, telle quelle.

Même principe pour `gros_llm.demander` : le texte collé ou le document est
joint automatiquement à la question (cf. `MATIERE_CONTEXTE`).

### 5.2 Portée des fichiers

`racine` borne l'accès : `"workspace"` (le dossier de travail de l'agent),
`"voices"`, ou un chemin absolu. Toute demande hors racine est refusée par
l'application, pas par le modèle — un modèle contraint reste un modèle.

### 5.3 Note d'honnêteté sur le mot « MCP »

Ces outils sont exécutés **en interne** par l'application, pas par un serveur
MCP externe : llama.cpp n'est pas client MCP, et le tour de boucle passe par du
JSON contraint par grammaire (§ 6). Le vocabulaire reste celui du MCP — nom,
arguments, description — de sorte qu'un pont vers de vrais serveurs MCP puisse
s'ajouter plus tard sans changer le descripteur.

---

## 6. Format de sortie — toujours un appel de fonction

Le micro-LLM ne produit **jamais** de texte libre. Chaque tour émet un appel,
contraint par grammaire GBNF :

```json
{"outil": "presse_papier.lire", "arguments": {}, "pourquoi": "…"}
{"outil": "gros_llm.demander", "arguments": {"question": "…"}, "pourquoi": "…"}
{"outil": "fin", "arguments": {"resultat": "…"}, "pourquoi": "…"}
```

La grammaire est **générée pour chaque règle** à partir de ses outils
autorisés : `outil` est une alternance fermée sur ces seuls noms, et les
`arguments` sont contraints par la signature de l'outil choisi. Le modèle ne
peut donc pas nommer un outil interdit ni inventer un argument — ce n'est pas
une consigne dans le prompt, c'est le sampler qui masque les tokens.

`fin` est toujours disponible et clôt la règle (ou la boucle).

> Une grammaire garantit une génération **complète**, pas une génération
> **coupée** : si `max_tokens` tombe au milieu, la sortie n'est plus valide.
> Ce cas est détecté (`finish_reason == "length"`) et journalisé comme tel.

### 6.1 La famille `flux.*` — agir sur le pipeline

Les effets sur la conversation sont eux aussi des outils. Une règle n'a donc
pas de « type » à déclarer : elle est ce que ses outils lui permettent d'être.

| Outil | Moments | Effet |
|---|---|---|
| `flux.transmettre` | `avant` | envoyer au cerveau vocal, éventuellement réécrit (`texte`) |
| `flux.enrichir` | `avant` | ajouter au prompt sans le remplacer (contexte, format attendu) |
| `flux.repondre` | `avant` | court-circuiter le cerveau vocal et répondre soi-même |
| `flux.remplacer_reponse` | `apres` | substituer la réponse avant vocalisation |
| `flux.annoter` | `apres` | afficher à côté, sans toucher au vocal |
| `flux.permission` | `avant` | `accorder` / `refuser` / `demander` (règle `permission_demandee`) |

Un outil `flux.*` incompatible avec le `moment` de la règle est rejeté au
chargement — `flux.annoter` sur un déclencheur `avant` n'a pas de réponse à
annoter.

---

## 8. La boucle, et son interruption

Reprend les garanties de [assistant_config.md](assistant_config.md) § 5 :

```
événement
   │
   ▼
┌──────────────────────── boucle (si "boucle.actif") ─────────────────────┐
│ 0. SORTIE ? testée AVANT le modèle : bouton ⏹, stop vocal, plafond de   │
│    tours, timeout, budget d'appels épuisé → on sort immédiatement       │
│ 1. Le micro-LLM reçoit : prompt rendu + résultats des outils précédents │
│ 2. Il émet UNE action (grammaire limitée aux outils autorisés)          │
│ 3. L'application exécute — avec confirmation si l'outil l'exige         │
│ 4. Le résultat revient au tour 0                                       │
└─────────────────────────────────────────────────────────────────────────┘
```

**La sortie ne dépend jamais du bon vouloir du modèle.** Le bouton ⏹ et le
plafond de tours sont du pur code, testés avant chaque appel. C'est non
négociable : une boucle locale qui s'emballe monopolise le GPU que le cerveau
vocal partage avec elle (cf. le verrou de `LlamaPool`).

---

## 9. Génération depuis l'interface

Une case cochée écrit une règle **entièrement explicite**. Cocher « Router la
demande » produit exactement le bloc du § 3 — tous les champs valorisés, le
prompt réduit au seul placeholder pertinent (`{{user_prompt}}` en pré,
`{{reponse_llm}}` en post). L'utilisateur voit ce qui va tourner, et peut
l'amender sans rien deviner.

Décocher retire la règle. Éditer le JSON à la main puis rouvrir l'interface
conserve les modifications : les cases reflètent l'état du descripteur, elles
ne le réécrivent qu'au changement.
