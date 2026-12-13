# Plan de développement étagé — micro-LLM v2

> Compagnon de `doctrine_processus_micro_llm.md` (le **contrat**). Ce fichier
> est le **calendrier** : sept étages, chacun borné, testable, et utilisable
> comme périmètre d'une série de sessions de vibe coding. Règle de conduite
> avec le modèle qui développe : la doctrine en contexte à chaque session, les
> tests d'acceptation écrits **avant** le code, et toute déviation remontée
> comme question — jamais improvisée.

Principe d'ordonnancement : **d'abord ce qui ne dépend d'aucun modèle** (pur
code, testable à sec), ensuite ce qui s'y branche. Un étage n'est « fait »
que si ses critères passent — pas s'il « a l'air de marcher ».

---

## Étage 0 — Le socle de vérité (pur code, zéro appel modèle)

Ce que tout le reste consomme. Aucune inférence, tout testable à sec.

| Livrable | Référence doctrine |
|---|---|
| Dataclasses `frozen` : `Regle`, `Etat`, `Processus`, `GardeFous`, `Piece`, `Capacites` | B.7, F.2 |
| Chargement JSON socle + profils, fusion en couches **champ par champ**, liste blanche des profils | G.2, G.3 |
| `valider()` complet : placeholders par événement, fallbacks obligatoires, réessai ⇒ `{{erreur_precedente}}` présent, atteignabilité, `SORTIE` accessible de partout, **sous-graphe machine acyclique**, budgets présents, profils hors liste blanche rejetés | B.4, B.6, B.8, G.2 |
| Typage automatique des modèles (LLM/VLM via `compatible_mmproj`), capacités natives/replis, résolution `exige → modèle` (natif > repli, ordre en départage), inertie journalisée | M.2, M.4 |

**Acceptation** : une suite de descripteurs-fixtures valides et invalides
(un cas par clause de `valider()`) ; résolution de capacités vérifiée sur les
trois situations types de M.4 (LLM seul / VLM seul / les deux, dans les deux
ordres). Zéro modèle chargé pendant toute la suite.

---

## Étage 1 — La palette (variables et micro-contextes)

| Livrable | Référence |
|---|---|
| Fonctions de remplissage **en pur code** de toutes les variables §E (communes, par événement, processus), avec type et troncature | E.1–E.7 |
| Catégorielles : table `outil → risque`, heuristiques `presse_papier_nature`, `presse_papier_type_present`, `cible_dans_workspace`, `contient_commande` | E.3, E.4, E.6 |
| Suppression de `{{conversation}}` → `echange_courant` ; `permission_demandee` reçoit `user_prompt` | D.2, D.3 |
| Plafond de prompt assemblé par règle, contrôlé à la validation | D.4 |

**Acceptation** : tests unitaires par variable (remplissage, troncature,
marqueur `[tronqué]`) ; par heuristique, un jeu d'entrées piège avec le
comportement de repli attendu (l'asymétrie assumée : rater une automatisation
oui, fuiter une donnée non).

---

## Étage 2 — La grammaire par appel

Le chantier le plus structurant (backlog C-3).

| Livrable | Référence |
|---|---|
| `grammaire_pour(contexte)` : intersection des cinq facteurs (socle × attendu × mode × capacités backend × interrupteurs UI) | J.1 |
| Énumération des poignées dans la GBNF (pièces en file, fichiers candidats, champs/options, sujets, événements armables) | H.2 |
| Arguments libres réservés aux seuls débouchés voix (`ask`/`explain`/`question mode modele`) | H.1, N.1 |

**Acceptation** : golden tests `contexte → grammaire attendue` ; tests
négatifs par construction — un chemin non listé, une valeur hors options,
un outil coupé doivent être **inexprimables** (vérifié en tentant de parser
des sorties interdites contre la grammaire générée).

---

## Étage 3 — Le banc d'essai

Avant le moteur de processus : c'est lui qui qualifie tout le reste, et
c'est lui qui empêche le modèle-développeur de « faire marcher » en
contournant la doctrine.

| Livrable | Référence |
|---|---|
| Format des cas figés `{variables → action attendue}`, un dossier par règle et par état (`tests/micro/`) | A.3-5, C-9 |
| Runner par couple (modèle, profil) → scores ; badge présumée/prouvée/révoquée des capacités | G.5, M.4 |
| Cas de référence pour les règles existantes : autorisations, montée presse-papier, routage | — |
| Cas mesurés pour `vlm_grounding` (captures annotées, erreur en pixels) | M.2 |

**Acceptation** : le banc tourne à la fois avec un **modèle simulé scripté**
(déterministe, pour la CI) et avec un vrai GGUF (qualification locale).

---

## Étage 4 — Pièces et cerveau abstrait

| Livrable | Référence |
|---|---|
| File unique de Pièces (badge), création **après filtres**, panier par processus | F.2, K.1 |
| `CerveauVocal.capacites()` / `integrer_contexte()` ; implémentations : Claude SDK (natif), Copilot (`queue_files`), llama.cpp (pré-prompt / mmproj), serveur OpenAI | F.3, F.4 |
| Fail-loud : pièces rendues, badge conservé, annonce vocale | F.5 |

**Acceptation** : tests par backend sur mocks ; test d'équivalence
bouton 📥 / décision micro-LLM (même Pièce, même chemin) ; test
« image sans vision » → pièce rendue + signal, jamais de perte silencieuse.

---

## Étage 5 — Le moteur de processus

| Livrable | Référence |
|---|---|
| Exécuteur FSM : nœuds typés (`decision`, `consultation`, `action`, `question`, `attente`, `SORTIE.*`), grammaire d'état, transitions en code | B.2, B.3, B.8, N.1 |
| Canal d'erreur (`essais_max`, `erreur_precedente`, `essai`), `sur_place_max`, budgets, sorties hors-bande testées avant chaque appel | B.6 |
| Suspension/reprise aux **points sûrs**, `SORTIE.abandon` propre (panier jeté, cadre dépilé, journal) | L.1, L.2 |
| Cadres empilés (mode/état : fragments de prompt + sous-catalogue) | J.1 |
| Cycle interne de consultation (poignées, ≤ 8, réutilisation KV) | J.2–J.4 |

**Acceptation** : processus-jouets joués au banc avec le modèle simulé —
dont un qui teste chaque voie de sortie (done, erreur épuisée, sur-place,
timeout, hors-bande, abandon manuel) et un qui vérifie la reprise après
suspension.

---

## Étage 6 — Hooks et processus de base (la première cible visible)

Migration de l'existant sur le nouveau moteur — l'application redevient
utilisable au quotidien, en mieux.

| Livrable | Référence |
|---|---|
| Règles simples migrées : autorisations (sur `outil_risque` + `cible_dans_workspace`), montée presse-papier normalisée (type présent en variable), descente, fichier cité à l'oral | C-1, C-2, E |
| Premiers processus réels : « collage attendu » (armement) et « joindre et demander » (consultation → relais final → `oraliser` → SORTIE) | K |
| Vocalisation gabarisée par outil, `pourquoi` → journal, réglages `voix_etapes` / `voix_retours_techniques` | H.1, K.2bis |
| Moniteur GUI : processus en cours, état, tour, ⏹ par processus | L.1 |
| File amont priorisée + coalescence par type, file aval de travaux | L.3 |

**Acceptation** : les cas de banc de l'étage 3 passent sur les règles
migrées avec le GGUF retenu ; trajet de bout en bout au micro réel :
« regarde mon presse-papier » → pièce → principal → réponse oralisée.

---

## Étage 7 — Assistance et interruptions

| Livrable | Référence |
|---|---|
| Assistance version I : Pièce « état d'assistance », balise `[action:]` parsée, micro-greffier en dernier recours, hooks GUI (`open_tab`/`highlight`/`set` re-implémentés dans la GUI courante), fail-safes en code | I |
| Retrait de la politique d'escalade de `tool_assist.py` ; dégradé sans cerveau (option retenue en I.4) | I.1, I.4 |
| Routine d'interruption (processus réservé, fallback conservateur), branchée sur le barge-in existant | L.2 |
| Profils réels des modèles retenus (`profils_micro/`), qualifiés au banc | G |

**Acceptation** : le dialogue-exemple d'`assistant_config.md` §7 rejoué de
bout en bout (voix réelle ou scriptée) ; interruption pendant chaque phase
(micro-boucle, parole du principal, oralisation finale) → comportement
conforme à L.2, jamais d'état corrompu.

---

## Hors étages (plus tard, dans l'ordre probable)

Connecteurs en plans (courriel, §N.2) · processus d'automatisation externe
UI-TARS (`ExternalAppControl`) · plans additionnels rédigés par Opus à la
demande · RAG local.

## Le rythme

Un étage = une à quelques sessions = une PR. Ne jamais ouvrir l'étage N+1
avec des critères de l'étage N en échec « qu'on corrigera après » — c'est
par là que la doctrine fuit.
