# Assistant de configuration — boucle agentique guidée par le LLM local

> **Objectif.** Rendre la configuration de VocalAgent *simple et vocale* : le LLM
> local (ex. UI-TARS/Qwen) accompagne l'utilisateur, **ouvre les menus lui-même**,
> **explique**, **pose des questions**, et **applique les réglages** sous les yeux
> de l'utilisateur (affichage temps réel dans l'application). Un manuel vivant.

Ce document est **semi-formel** : il fixe le vocabulaire d'actions, l'état perçu
par l'agent, la boucle, les garde-fous et la grammaire — assez précis pour être
implémenté, assez souple pour évoluer.

---

## 1. Déclenchement (indexation depuis le system prompt de base)

Le system prompt de base **ne charge PAS** tout le vocabulaire d'assistance (pour
ne pas saturer le contexte / les tool-calls). Il contient seulement une **porte
d'entrée** : une phrase qui dit à l'agent *qu'une capacité d'assistance existe et
comment y entrer*.

> Extrait injecté quand `local_fn_app_help` est actif :
> « ASSISTANT DE L'APPLICATION : si l'utilisateur demande de l'aide pour
> configurer l'outil, réponds l'action `enter_config_help` (rien d'autre). Tu
> recevras alors le mode d'emploi détaillé et l'état de l'interface. »

À la réception de `enter_config_help`, l'orchestrateur **charge** le prompt
détaillé (ce document, condensé) + l'**état courant de l'interface**, et entre
dans la **boucle d'assistance**. On sort du mode nominal ; le vocabulaire complet
n'existe que *pendant* l'assistance. → contexte maîtrisé.

---

## 2. État perçu par l'agent (ce qu'on lui fournit à chaque tour)

Un **instantané compact** (pas le schéma complet), pour rester léger :

```json
{
  "onglet_courant": "LLM local",
  "onglets": ["Cerveau", "LLM local", "Audio", "Session"],
  "sections": {
    "LLM local": ["Transport & modèle", "Fonctions",
                  "Confidentialité & validation", "System prompt"]
  },
  "champs_visibles": [
    {"id": "local_llm_mode", "label": "Transport", "valeur": "none",
     "options": ["none", "python", "api"]},
    {"id": "confidentiality_level", "label": "Cran de confidentialité",
     "valeur": "off", "options": ["off", "rgpd", "sante"]}
  ],
  "objectif_utilisateur": "activer la confidentialité pour des données patient"
}
```

L'agent ne voit que **l'onglet/section courants** + les champs visibles → l'état
tient en quelques centaines de tokens, et il navigue pour découvrir le reste.

---

## 3. Vocabulaire d'actions (sortie CONTRAINTE par grammaire)

L'agent émet **une action par tour**, en JSON, contrainte GBNF. Ensemble fermé :

| Action | Effet GUI | Exemple |
|---|---|---|
| `open_tab` | ouvre un onglet | `{"action":"open_tab","arg":"Audio"}` |
| `expand` | déplie une section rétractable | `{"action":"expand","arg":"Fonctions"}` |
| `highlight` | met en évidence un champ (halo) | `{"action":"highlight","arg":"confidentiality_level"}` |
| `set` | **propose** une valeur (confirmée) | `{"action":"set","arg":"confidentiality_level=sante"}` |
| `ask` | pose une question à l'utilisateur (vocal) | `{"action":"ask","arg":"Ce sont des données de santé ?"}` |
| `explain` | explique (vocal + à l'écran) | `{"action":"explain","arg":"Le cran Santé masque aussi l'IPP…"}` |
| `show_config` | résume l'état courant à l'utilisateur | `{"action":"show_config","arg":""}` |
| `done` | termine l'assistance | `{"action":"done","arg":"Config terminée."}` |

**Règle d'or** : une action = un pas visible. L'utilisateur *voit* l'onglet
s'ouvrir, le champ se surligner, la valeur se poser. Jamais d'action muette.

---

## 4. La boucle (perception → décision → action → affichage)

```
enter_config_help
   │
   ▼
┌───────────────────────────── boucle ─────────────────────────────┐
│ 0. SORTIE ? (AVANT le LLM) : stop vocal / touche Échap / bouton /  │
│      plafond de tours / timeout → si oui, on SORT tout de suite    │
│ 1. L'agent REÇOIT : état compact de l'UI + dernière parole user    │
│ 2. L'agent DÉCIDE une action (GBNF) :                             │
│      - besoin d'info  → ask(...)      (question vocale)            │
│      - montrer/naviguer → open_tab / expand / highlight           │
│      - appliquer      → set(champ=valeur)  → CONFIRMATION          │
│      - pédagogie      → explain(...)                               │
│      - fini           → done(...)                                 │
│ 3. La GUI EXÉCUTE l'action → mise à jour VISIBLE en temps réel     │
│ 4. La réponse user (voix) + le nouvel état repartent au tour 0     │
└───────────────────────────────────────────────────────────────────┘
   │  (done | stop vocal | Échap/bouton | plafond | timeout)
   ▼
retour au mode nominal (config conservée)
```

- **`ask` / réponse** passent par la **voix** (STT/TTS déjà en place).
- Chaque `set` **écrit dans la variable de la GUI** → le widget change à l'écran
  *pendant* que l'agent parle. L'utilisateur suit visuellement.

---

## 5. Sortie du mode (3 voies, dont une hors-bande)

La sortie **ne doit JAMAIS dépendre du seul bon vouloir du LLM** (il peut boucler,
mal comprendre, ou ne jamais émettre `done`). Trois mécanismes, du plus doux au
plus radical :

| Voie | Déclenché par | Dépend du LLM ? | Effet |
|---|---|---|---|
| **`done`** | l'agent (tâche finie) | oui | sortie normale, message de clôture |
| **Stop vocal** | l'utilisateur : « stop », « quitte l'assistant », « c'est bon », « termine » | **non** — détecté par l'ORCHESTRATEUR sur la transcription, avant même d'appeler le LLM | sortie immédiate |
| **Sortie hors-bande** | touche dédiée (ex. `Échap`) ou bouton « Quitter l'assistant » dans la GUI | **non** — pur code | sortie forcée, même si le LLM est bloqué |

Garanties complémentaires :
- **Plafond de tours** : au-delà de `N` actions sans progrès (ex. 20), on sort
  automatiquement avec un message (« Je n'y arrive pas, on reprend en manuel »).
- **Timeout d'inactivité** : pas de parole utilisateur pendant `T` secondes → sortie.
- **À la sortie**, quelle que soit la voie : retour au **mode nominal**, la config
  éditée est **conservée** (rien n'est annulé), et un récap est proposé.

> Règle : la **Stop vocale** et la **sortie hors-bande** sont testées AVANT de
> passer la main au LLM à chaque tour → on ne peut jamais être « pris au piège »
> dans la boucle.

## 5bis. Garde-fous

1. **Entrée explicite uniquement.** L'assistance ne démarre que sur demande
   d'aide claire (`enter_config_help`). Jamais spontanément.
2. **`set` = proposition, pas imposition.** Un `set` affiche la valeur **et**
   déclenche une confirmation (vocale ou visuelle) avant d'être retenu. Sur un
   champ à impact fort (backend, confidentialité), confirmation obligatoire.
3. **Fail-safe confidentialité conservé.** L'assistant ne peut pas *baisser* un
   cran de confidentialité sans confirmation explicite ; il peut le *monter*
   librement.
4. **Traçabilité.** Chaque action est journalisée (onglet Session) → audit de
   « qui a réglé quoi, quand », utile en CHU.

---

## 6. Grammaire GBNF (contrainte de sortie de l'agent)

```gbnf
root   ::= "{" ws "\"action\"" ws ":" ws action ws "," ws "\"arg\"" ws ":" ws string ws "}"
action ::= "\"open_tab\"" | "\"expand\"" | "\"highlight\"" | "\"set\""
         | "\"ask\"" | "\"explain\"" | "\"show_config\"" | "\"done\""
string ::= "\"" ( [^"\\] | "\\" . )* "\""
ws     ::= [ \t\n]*
```

→ le modèle ne peut émettre qu'une action **valide** : pas de dérive, pas de
format cassé. Pour `set`, l'`arg` a la forme `champ=valeur` (validée côté GUI
contre les `options` du champ).

---

## 7. Exemple de dialogue

```
User (voix) : « Aide-moi à protéger les données patient. »
Agent → enter_config_help
[chargement du mode + état UI]

Agent → open_tab("LLM local")          ▸ l'onglet s'ouvre
Agent → expand("Confidentialité & validation")   ▸ la section se déplie
Agent → explain("Je vais régler le niveau de caviardage. Pour des données de
                 santé, il existe un cran dédié.")   🔊 + à l'écran
Agent → highlight("confidentiality_level")   ▸ le champ se surligne
Agent → ask("Ce sont bien des données de santé, pas juste RGPD ?")   🔊
User (voix) : « Oui, données patient. »
Agent → set("confidentiality_level=sante")   ▸ le radio « Santé » se coche
Agent → explain("Cran Santé activé : IPP, diagnostics et mentions confidentielles
                 seront masqués, et en cas de doute je masque.")   🔊
Agent → show_config()   ▸ récapitule l'état
Agent → done("La confidentialité patient est en place.")
[retour mode nominal]
```

---

## 8. Hooks GUI à implémenter (contrat côté application)

L'orchestrateur mappe chaque action à une méthode de la GUI :

| Action | Méthode GUI (à fournir) | Statut |
|---|---|---|
| `open_tab(nom)` | `open_tab(nom)` → `self._nb.select(self._tabs[nom])` | onglets déjà indexés (`self._tabs`) |
| `expand(section)` | déplier le `Collapsible` nommé | sections nommées → à indexer |
| `highlight(champ)` | halo temporaire sur le widget | registre `id → widget` à ajouter |
| `set(champ=valeur)` | `self.vars[champ].set(valeur)` + confirmation | `self.vars` existe déjà |
| `ask` / `explain` | via TTS/STT (mode vocal) | pipeline vocal en place |
| `show_config` | lit `self._collect()` et le résume | `_collect()` existe |
| `done` | quitte la boucle | — |

**À ajouter concrètement :**
1. un **registre `id → widget`** (pour `highlight`) et **`section → Collapsible`**
   (pour `expand`), remplis à la construction de la GUI ;
2. `open_tab`, `expand`, `highlight`, `apply_set` comme méthodes publiques ;
3. l'**orchestrateur** de boucle (côté agent vocal) : émet l'état, lit l'action
   GBNF du LocalLLM, appelle le hook, boucle jusqu'à sortie ;
4. la **sortie hors-bande** : détection des mots-stop sur la transcription
   (avant l'appel LLM), touche `Échap` et bouton « Quitter l'assistant » dans la
   GUI, + compteurs plafond-de-tours / timeout.

**Mots-stop par défaut** (détectés côté orchestrateur, insensibles à la casse) :
`stop`, `quitte l'assistant`, `termine`, `c'est bon`, `arrête`, `sors du mode`.

---

## 9. Pourquoi ça tient (contexte maîtrisé)

- Le **prompt de base** ne porte qu'**une phrase-porte** → pas de saturation.
- Le **vocabulaire complet** n'est chargé que **pendant** l'assistance.
- L'**état** est un instantané compact, l'agent **navigue** pour le reste.
- La **grammaire** garantit des actions valides → fiabilité, même sur un 3B/7B.

C'est le même principe que le reste de l'architecture : *petit modèle local +
sortie contrainte + boucle courte* → un assistant de config fiable, vocal, et qui
montre ce qu'il fait au lieu de le cacher.
