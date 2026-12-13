# Micro-LLM — récapitulatif

Point d'entrée court. La spécification du format est dans
[micro_llm.md](micro_llm.md) ; le code est dans `micro_llm.py` (descripteur +
moteur), `local_llm.py` (le modèle) et `voice_agent.py` (les outils).

---

## 0. À quoi il sert, en une phrase

Le micro-LLM **automatise ce que tu pourrais faire à la main dans l'interface**,
et **relie le grand modèle à tes sources de données** (presse-papier, écran,
fichiers, courriels, recherche web, RAG plus tard).

D'où un invariant qui structure tout le reste : **chaque chose que le micro-LLM
sait faire a son équivalent manuel**, et réciproquement. Tu peux toujours
cliquer plutôt que parler, et l'inverse. Les deux voies se rejoignent au même
endroit (`_avant_prompt`), avec les mêmes filtres — il n'y a pas deux chemins à
tenir d'accord.

| Source | À la main | Par la voix |
|---|---|---|
| Presse-papier texte | bouton 📥 | « regarde mon presse-papier » |
| Presse-papier image | bouton 📥 | « regarde ma capture » |
| Écran | bouton 📸 | « regarde mon écran » |
| Fichier | glisser-déposer | « regarde le rapport de mars » |
| Courriels, web, RAG | *(à venir)* | *(à venir)* |

---

## 1. Ce qu'il est

L'application a **deux cerveaux**, configurés séparément dans l'onglet 🧠 Modèles :

| | Cerveau **vocal** | **Micro-LLM** |
|---|---|---|
| Rôle | répond à l'interlocuteur | pré/post-traite autour de lui |
| Parle ? | oui | **jamais de lui-même** |
| Où | Claude, Copilot, ou local | **toujours local** (GGUF ou serveur local) |
| Réglage | `llm_backend` | `local_llm_mode` |

Même fichier GGUF des deux côtés ⇒ **chargé une seule fois** (`LlamaPool`).

Le micro-LLM **ne produit jamais de texte libre**. Chaque tour rend un appel de
fonction contraint par grammaire :

```json
{"outil": "presse_papier.joindre", "arguments": {}, "pourquoi": "…"}
```

Un outil absent de la règle n'est pas « refusé » : il est **inatteignable**,
le sampler en masque les tokens. C'est plus solide qu'une consigne en prose.

---

## 2. Comment ça se déclenche

Une **règle** = « à tel événement, demande ceci, avec ces outils autorisés ».
Le tout est décrit dans `micro_llm.json`, éditable à la main.

| Événement | Quand | Ce que la règle peut faire |
|---|---|---|
| `prompt_utilisateur` | tu viens de parler, **avant** l'envoi | joindre le presse-papier, capturer l'écran, réécrire, répondre seule |
| `reponse_llm` | le grand modèle a fini | déposer une commande dans le presse-papier, annoter |
| `permission_demandee` | le grand modèle réclame un outil | accorder / refuser / te demander |
| `presse_papier_change` | tu as copié du **texte** | analyser, relancer le grand modèle |
| `presse_papier_image` | tu as copié une **image** | idem, après filtre de confidentialité |
| `fichier_depose`, `capture_ecran`, `courriel_recu`, `voix_inconnue`, `silence`, `micro_coupe`, `demande_aide` | *(décrits, pas tous branchés)* | |

**Trois garde-fous avant chaque appel au modèle** — du pur code, jamais
dépendant du bon vouloir du modèle :

1. un **pré-filtre** (`filtre.contient`) : sans lui, une règle sur
   `prompt_utilisateur` ajouterait 3–4 s à *chaque* prise de parole. Avec, une
   demande sans rapport coûte **0,0 s** ;
2. un **anti-rebond** par règle ;
3. les **garde-fous globaux** : plafond de tours, délai, budget d'appels/minute.

Une règle en `armement: sur_invitation` **dort** jusqu'à ce que le micro-LLM
l'arme lui-même (« copie-moi l'erreur »). Le collage lui revient alors avec le
souvenir de sa demande, et l'invitation ne vaut qu'une fois.

---

## 3. Les trajets déjà opérationnels

**Autorisations** — le grand modèle demande `Bash`, `Write`… Le micro-LLM juge :
lecture anodine → accordée sans te déranger ; écriture, suppression,
exfiltration → **on te demande**. Toute défaillance (modèle absent, garde-fou,
sortie illisible) retombe sur toi, jamais sur une autorisation implicite.

**Presse-papier, montée** — « regarde mon presse-papier » (texte) ou « regarde
ma capture » (image) : le micro-LLM déduit lequel de tes mots, et
**l'application joint le contenu**. Il décide, elle fournit la matière.

**Presse-papier, descente** — la réponse contient une commande ou un bloc de
code : il atterrit dans ton presse-papier, prélevé **tel quel**.

**Collage attendu** — il réclame une copie, tu colles, la chaîne repart seule.

**Écran** — « regarde mon écran » déclenche la capture, qui passe par la
confidentialité puis rejoint ta demande.

**Document déposé** — glisse un fichier : il est filtré selon
`local_doc_privacy` **avant** que le micro-LLM ne le voie, puis rejoint ta
prochaine demande. Le filtre est appliqué en amont, jamais laissé à
l'appréciation du modèle.

**Fichier cité à l'oral** — « regarde le rapport de mars » : le fichier est
retrouvé dans le dossier de travail par ressemblance (la transcription est
approximative), filtré, puis joint. Même injection que le glisser-déposer —
c'est le même code.

---

## 3bis. Deux agents en série : éviter le double travail

Un micro-LLM devant un Claude agentique, ce sont deux agents qui peuvent
vouloir faire la même chose : le premier joint un fichier, le second l'ouvre à
nouveau ; le premier colle le presse-papier, le second part le chercher.

Trois dispositions l'évitent :

1. **Un préambule explicite** précède tout ce qui est joint : *« ces éléments
   ont déjà été récupérés et filtrés localement — ne rouvre pas les fichiers,
   ne relance pas de recherche, ne redemande pas leur contenu. »*
2. **Un ordre strict.** La demande ne part au grand modèle que lorsque la
   boucle du micro-LLM est **terminée** : `_avant_prompt` est synchrone.
3. **Des rôles disjoints.** Le micro-LLM est le capteur — local, rapide,
   sensoriel (presse-papier, écran, fichiers du poste). Le grand modèle
   raisonne. Leurs catalogues d'outils ne se recouvrent pas.

Les files d'attente sont remplies depuis trois fils (boucle vocale,
surveillant du presse-papier, boutons) et prélevées de façon **atomique** :
vérifié sur 600 éléments produits en concurrence, aucun perdu, aucun dupliqué.

---

## 4. Les boutons

Barre principale, à droite. Chacun dit son état par son icône.

**Autorisations** — ce que l'agent a le droit de faire :

| Bouton | Raccourci | Ce qu'il pilote |
|---|---|---|
| 🎙️ / 🔇 | `Ctrl+Espace` | micro coupé à la source |
| 📋 / 🚫 | `Ctrl+Maj+V` | **lecture** du presse-papier **texte** |
| 🖼 / 🚫 | `Ctrl+Maj+I` | **lecture** des **images** copiées |
| ✍ / 🚫 | `Ctrl+Maj+C` | **écriture** dans le presse-papier |
| 🖥 | `Ctrl+Maj+E` | **mode de capture** (fait défiler 4 états) |
| ⏹ | `Ctrl+Entrée` | coupe le tour **et** la boucle du micro-LLM |

**Forçage** — attacher sans passer par le micro-LLM, quand tu sais déjà ce que
tu veux joindre. Aucune latence, aucun risque d'interprétation :

| Bouton | Raccourci | Effet |
|---|---|---|
| 📥 | `Ctrl+Maj+J` | joint le presse-papier **maintenant** — le type (texte ou image) est déduit du **contenu**, pas de tes mots |
| 📸 | `Ctrl+Maj+S` | capture l'écran **maintenant** et le joint, selon le mode et le filtre en vigueur |
| 📥 *(clic droit)* | | oublie ce qui est en attente |

Le badge du bouton 📥 porte le compte de ce qui voyagera avec ta prochaine
phrase — sans ce retour, tu ne saurais pas qu'un écran t'accompagne encore.
Joindre deux fois le même contenu ne le duplique pas. Les autorisations et les
filtres s'appliquent au forçage comme au reste : `🖥 off` refuse la capture même
sur clic explicite.

Lecture texte, lecture image et écriture sont **trois autorisations
indépendantes** : ce ne sont pas les mêmes risques — l'une expose ce que tu
fais, l'autre écrase ce que tu gardais.

### Le bouton écran fait défiler quatre états

| Icône | Mode | Comportement |
|---|---|---|
| 🚫 | `off` | désactivée |
| 🖥 | `plein` | plein écran, immédiat, **sans validation** |
| 🖥✓ | `plein_valide` | plein écran, puis **aperçu à valider** |
| ✂ | `partiel` | **sélection à la souris**, `Échap` pour annuler |

La capture est prise **d'abord**, la sélection se fait sur l'image figée : la
fenêtre de sélection ne peut donc pas se photographier elle-même. Tout est en
Tk, donc portable hors Windows. Si tu utilises le raccourci de ton système, la
capture arrive **par le presse-papier** — même canal, rien à configurer.

Les modes qui demandent ton avis **refusent** en l'absence d'interface, plutôt
que d'envoyer sans accord.

---

## 5. Confidentialité

- Le surveillant ne consulte que le **compteur** de modifications du
  presse-papier, qui ne divulgue rien. Le contenu n'est **ouvert** que si une
  règle l'attend vraiment — avec la règle par défaut, uniquement après que le
  micro-LLM a demandé une copie.
- Le **type** (texte / image) se lit sans ouvrir : un contenu non concerné
  n'est jamais lu.
- Toute image passe par `local_image_privacy` :
  `describe` (décrite localement, **aucun pixel ne sort**), `redact`
  (caviardée localement), `off` (transmise telle quelle).
- Tout document déposé passe par `local_doc_privacy` : `introspect` (seul un
  résumé remonte), `anonymize`, `off`. Choisir un régime protecteur **relève
  automatiquement** le cran de confidentialité à RGPD s'il était à « off » :
  sans cela, le résumé serait fidèle jusqu'au nom du patient.
- Le micro-LLM est **toujours local** : activer le routage ou le filtrage ne
  fait sortir aucune donnée supplémentaire.

### Ce qui protège vraiment, et ce qui n'y suffit pas

**Un modèle n'est pas un dispositif de sécurité.** Mesuré : à qui on demande un
résumé « sans aucune donnée personnelle », avec consigne impérative, UI-TARS
recopie le nom du patient et sa date de naissance. Le mode « résumé » reposant
sur la seule obéissance du modèle offrirait donc une garantie de façade — plus
dangereuse qu'une absence de garantie, parce qu'on s'y fie.

Un **caviardage mécanique** (`scrub_identifiants`) repasse donc derrière lui, en
pur code : dates, numéros à 5 chiffres ou plus, courriels, téléphones, et
patronymes en capitales. Vérifié sur plusieurs tirages.

Ce qu'il **ne** garantit **pas** : un prénom isolé (« Jean ») lui échappe, tout
comme un nom écrit en minuscules. Pour un document réellement sensible, la seule
protection sûre reste de ne pas l'envoyer.

Enfin, si le filtre **ne peut pas** s'appliquer (pas de LLM spécialisé, erreur
d'extraction), le document n'est **pas transmis du tout** — pas même par son
chemin, sans quoi un cerveau agentique n'aurait qu'à l'ouvrir lui-même.

---

## 6. Configurer

**Onglet 🔧 Micro-LLM.** Les cases à cocher ne font qu'**activer ou désactiver**
les entrées de la liste — le descripteur, lui, contient toujours *tout*, pour
que tu puisses l'adapter à ton modèle. Décocher **ne supprime pas** : tes
prompts personnalisés survivent.

- `✎` ouvre l'éditeur d'une règle : prompt système, prompt, outils autorisés,
  et la **palette des variables réellement disponibles** pour ce déclencheur ;
- un placeholder qui n'existe pas pour l'événement est **refusé** à la
  validation — sinon le prompt partirait amputé, en silence ;
- le catalogue d'outils règle, pour chacun : actif, **confirmation** (avant) et
  **vocalisation** (pendant) ;
- `micro_llm.json` absent, vide ou illisible ⇒ un descripteur complet est
  régénéré. Une règle ajoutée par une mise à jour apparaît **décochée**.

---

## 7. Limites connues

- **Non branchés** : `courriel.*`, `appli.aide` / `appli.regler`. Décrits et
  validés, mais le moteur les journalise comme indisponibles plutôt que de
  faire croire à une action.
- `gros_llm.demander` **passe le relais** sans récupérer la réponse : le
  micro-LLM ne peut pas enchaîner sur ce que le grand modèle a répondu.
- **Qualité du petit modèle.** Sur une formulation ambiguë (« analyse ce que je
  viens de copier »), un 7B orienté interface hésite entre texte et image.
  L'application rattrape le cas courant en servant le contenu réellement
  présent. Un modèle *instruct* généraliste ferait mieux qu'UI-TARS, qui est
  taillé pour le repérage à l'écran — excellent en vision, moyen en arbitrage.
- **Latence** : ~2 s pour une décision d'autorisation, 3–7 s pour une montée
  presse-papier, ~9 s pour une description d'écran. Les pré-filtres évitent d'y
  soumettre les tours qui ne s'y prêtent pas.
- La vision affiche des traces `clip_image_batch_encode` sur la sortie
  d'erreur : c'est llama.cpp, `verbose=False` ne les couvre pas.
