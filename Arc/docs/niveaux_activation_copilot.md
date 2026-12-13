# Niveaux d'activation du connecteur Copilot

*Du chat vocal à l'agentique vocale — ce que chaque case donne, et ce qu'elle expose.*

Rédigé le 6 août 2026, après épreuve de la console Copilot réelle (compte
`PNex0000@chr-orleans.fr`, palier « Copilot Chat (de base) »). Tout ce qui est
donné ici comme mesuré l'a été sur cette console ; ce qui reste supposé est
marqué comme tel.

---

## § 1. Le principe : des cases, pas un curseur

Un curseur unique serait plus simple à afficher et faux à l'usage. Les
capacités de cet agent ne s'empilent pas dans un ordre unique : on peut
vouloir qu'il **voie** l'écran sans qu'il **agisse** sur le clavier, ou qu'il
pilote un navigateur sans jamais lire le presse-papier. Ce sont donc des cases
indépendantes.

Mais toutes ne sont pas de même portée, et surtout **certaines ne servent à
rien sans une autre**. D'où le rangement par paliers : l'ordre n'impose rien,
il rend lisible ce qui dépend de quoi, et il met côte à côte les cases qui
exposent la même chose.

**Une règle de lecture, une seule** : 🔴 marque une case qui fait **sortir des
données du poste**. Le reste travaille en local.

---

## § 2. Les paliers

### Palier 0 — « Il m'écoute et il écrit »

Rien ne quitte le poste. C'est le socle, et il est utilisable seul.

| Case | Réglage | Ce qu'elle donne |
|---|---|---|
| Transcrire ma parole | `llm_backend = "none"` | Dictée, journalisation des tours |
| Distinguer qui parle | `use_speaker_gate` + `diarize` | Préfixe `[Locuteur : X]`, barge-in par identité |
| Accueillir une voix nouvelle | `auto_detect_speakers` | Enrôle un invité automatiquement |
| Attendre la fin de ma phrase | `use_turn_detector` | Fin de tour sur le sens, pas sur le silence |
| Transcrire au fil de l'eau | `streaming_stt` + `stt_beam_size` | Latence masquée derrière la parole |
| Ne rien télécharger | `offline_models` | Aucune requête Hugging Face |
| Répondre sans parler | `tts_silent` | Réunion, prise de notes silencieuse |

### Palier 1 — « Il me répond » 🔴

Le premier palier qui fait sortir quelque chose : le texte de la conversation.

| Case | Réglage | Ce qui sort |
|---|---|---|
| Cerveau local | `llm_backend = llamacpp\|openai` | **rien** — le modèle tourne ici |
| Cerveau Claude 🔴 | `llm_backend = "claude"` + `claude_model_id` | les échanges partent chez Anthropic |
| Cerveau Copilot 🔴 | `llm_backend = "copilot"` + `copilot_account` | les échanges passent par la session M365 |
| Mode de réponse | `copilot_mode` | *Automatique* / *Réponse rapide* / *Réponse approfondie* — relevé dans la console au démarrage |
| Fenêtre Edge visible | `copilot_headed` | nécessaire au premier login, utile pour diagnostiquer |
| Garder la mémoire | `log_conversations`, `resume` | les tours sont écrits sur le disque et relus |

**Mesuré** : sur ce compte, la conversation temporaire bascule correctement
(`aria-pressed` passe à `true`), ce qui garantit qu'aucun échange ne reste dans
l'historique M365 de l'utilisateur. Si la bascule échoue, **le canal MCP ne
s'ouvre pas et la passerelle est désarmée** — voir § 4.

### Palier 2 — « Il voit ce que je lui montre » 🔴

L'agent travaille sur ce que l'utilisateur a sous les yeux.

| Case | Réglage | Ce qui sort |
|---|---|---|
| Lire les textes que je copie | `presse_lire_texte` | le contenu copié, au tour de parole |
| Voir les images que je copie 🔴 | `presse_lire_image` | l'image elle-même |
| Quand relever le presse-papier | `presse_politique_texte` / `_image` | `dernier` (au tour de parole) · `cumul` (à chaque copier) · `demander` · `desactive` |
| Prendre une capture d'écran 🔴 | `capture_mode` | `off` · `plein` (sans validation) · `plein_valide` · `partiel` |
| Suivre le navigateur métier 🔴 | bouton 🌐 | **chaque page traversée** part avec la parole |

**Attention à `cumul`** : il transforme une lecture ponctuelle en surveillance
continue du presse-papier pendant toute la session. C'est le réglage dont
l'écart entre le libellé et l'effet est le plus grand.

### Palier 3 — « Il me rend des fichiers » 🔴

| Case | Réglage | Effet |
|---|---|---|
| Écrire dans mon presse-papier | `presse_ecrire` | **écrase** ce que l'utilisateur y gardait |
| Où ranger ses productions | `retours_copilot` | `workspace` · `presse_papier` · `les_deux` · `demander` |
| Que faire d'un lien non rapatriable | `retours_liens` | raccourci `.url`, presse-papier, ou arbitrage |

**Mesuré** : Copilot produit ses fichiers comme des liens `blob:` porteurs d'un
attribut `download`. Notre extracteur les relève correctement (vérifié sur le
HTML réel de la console). Le dossier surveillé inclut `~/Downloads` — donc tout
fichier qui y tombe est capté, quel que soit le cerveau actif.

### Palier 4 — « Il agit sur le web » 🔴

| Case | Réglage | Prérequis |
|---|---|---|
| Claude pilote un navigateur | `mcp_playwright` | **exige `agent_mode`** — sans lui, sans effet |
| Claude écrit et exécute du Python | `agent_mode` + `agent_workdir` | exécution de code sur le poste |
| Copilot pilote un navigateur | `mcp_serveurs["playwright"]` | exige le cerveau Copilot **et** la conversation temporaire |
| Outils maison donnés à Copilot | `mcp_serveurs["application"]` | idem |
| Demander avant chaque action | `confirm_actions` | ne couvre **pas** les demandes du serveur « poste » |

**Piège de nommage à corriger** : `mcp_playwright` (pour Claude) et
`mcp_serveurs["playwright"]` (pour Copilot) sont deux choses différentes qui
portent le même mot dans l'interface. Aucun code ne lit l'un pour l'autre.

### Palier 5 — « Il agit sur mon poste » 🔴🔴

Le palier le plus engageant : un modèle **distant** obtient le clavier,
le presse-papier et l'écran d'un poste hospitalier.

| Outil | Défaut du code | Ce qu'il fait |
|---|---|---|
| `fenetre_active` | `allow` | dit quelle fenêtre est au premier plan |
| `presse_papier_ecrire` | `allow` | livre un contenu, écrase l'existant |
| `presse_papier_lire` 🔴 | `ask` | **fait sortir** le presse-papier |
| `ecran_voir` 🔴 | `deny` | **fait sortir** une capture d'écran |
| `saisir` | `ask` | tape au clavier dans la fenêtre armée |
| `touches` | `deny` | combinaisons d'un ensemble fermé |

Chaque outil a trois états : **interdit / demander / autorisé**. Les risques
`execution`, `reseau` et `destruction` ne se mémorisent **jamais** en « toujours
autoriser » : ils redemandent à chaque appel.

### Transverse — « Ce qui sort est filtré d'abord »

| Case | Réglage | État réel |
|---|---|---|
| Cran de confidentialité | `confidentiality_level` | agit en **plancher** sur le caviardage du presse-papier |
| Caviarder le presse-papier | `presse_caviardage` | `desactive` · `proposer` · `imposer` |
| Filtrer les images | `local_image_privacy` | `describe` / `redact` **exigent un micro-LLM vision** ; sans lui, refus dur |
| Filtrer les documents | `local_doc_privacy` | exige un micro-LLM `planification` |

**Fail-closed partout** : un filtre absent, inapplicable ou qui lève ⇒ rien ne
part, pas même le chemin du fichier.

---

## § 3. Les dépendances — ce qui ne sert à rien sans quoi

```
llm_backend ─┬─ "claude" ──→ agent_mode ──→ mcp_playwright
             │                    └───────→ confirm_actions
             └─ "copilot" ─→ mcp_serveurs{application|poste|playwright}
                                  └──→ [conversation temporaire] ──→ canal ouvert
                                            └──→ poste.{6 outils}

micro-LLM vision ──→ local_image_privacy(describe|redact)
micro-LLM planif ──→ local_doc_privacy
```

Trois dépendances valent d'être connues parce qu'elles surprennent :

1. **Le canal MCP n'existe pas en ligne de commande.** Aucun relais n'est monté
   hors interface graphique : tous les `mcp_serveurs` y sont sans effet.
2. **`saisir` et `touches` sont inopérants tant qu'aucune fenêtre n'a été
   armée** par un geste de l'utilisateur. C'est voulu — aucun outil ne peut
   désigner sa propre cible — mais rien ne l'arme aujourd'hui dans l'interface.
3. **`presse_politique_*`, `presse_caviardage` et `retours_*` ne sont lus que
   par l'interface graphique.** En ligne de commande, ils sont inertes.

---

## § 4. Ce que l'épreuve de la console a établi

Six essais, dont quatre par le code réel de l'application, dans deux modes de
réponse différents.

| Question | Réponse mesurée |
|---|---|
| Copilot sait-il produire un fichier téléchargeable ? | **Oui**, même au palier « de base » |
| Respecte-t-il le nom demandé ? | **6 fois sur 6** : `outils-application.call.json` |
| Le contenu est-il exact ? | **Oui**, trame nue, sans enrobage, arguments compris |
| Peut-il répondre ET appeler dans le même tour ? | **Oui** — c'est tout l'intérêt du canal fichier |
| Comprend-il un résultat qu'on lui renvoie ? | **Oui**, et il enchaîne sur l'appel suivant |
| L'identifiant de corrélation est-il fiable ? | **Non** : il vaut `1` à chaque fois |
| Quelles extensions le dépôt accepte-t-il ? | `.json` **oui**, `.mcp` **non** (attribut `accept` du champ) |

C'est cette dernière ligne qui explique le « fichier non pris en charge » :
un catalogue nommé `.mcp` tout court est rejeté par l'interface avant même
d'arriver. D'où `.mcp.json` pour les contrats et `.call.json` pour les
invocations.

**La calibration** en tire la conséquence : à chaque ouverture de session, un
catalogue de test contenant un outil qui ne fait rien est envoyé, et la voie
d'appel est vérifiée avant qu'on s'y fie. Le canal repose sur un comportement
qu'aucun contrat ne garantit ; le découvrir cassé au premier vrai appel, c'est
le découvrir quand l'utilisateur attend une action.

---

## § 5. Ce qui manque encore

Relevé par l'inventaire, à traiter :

- **`require_send_validation`, `local_web_privacy`, `local_image_annotate`,
  `use_local_llm` et les six `local_fn_*` n'ont aucun consommateur.** Ils
  figurent dans la configuration et ne font rien. Il faut soit les câbler, soit
  les retirer — les laisser laisse croire à une protection qui n'existe pas.
- **La couche micro-LLM est coupée** tant que son onglet est masqué
  (`MASQUES = ("micro",)`), ce qui est le choix actuel et assumé.

### Deux points corrigés le 6 août, dont un que l'inventaire avait pris à l'envers

**Le cran de confidentialité n'atteignait aucun micro-modèle.** Le seul endroit
qui posait `confidentiality_level` était `LocalLLM.from_config`, appelé
uniquement par un `_build_helper` que plus rien n'appelle. Le chemin vivant
(`Bibliotheque._charger`) construisait ses instances sans jamais le poser :
toutes restaient sur `off`. Le cran « santé » se réglait dans l'interface,
s'affichait comme actif, et ne parvenait jamais aux prompts de caviardage.
Il voyage désormais en **appelable** — relu à chaque chargement, parce qu'il
peut changer en cours de session — avec repli explicite sur `off` s'il est
illisible.

**`presse_caviardage` : l'inventaire concluait à l'envers.** Il annonçait
« `imposer` se comporte comme `proposer` », ce qui suggérait une garantie
affaiblie. Vérification faite, c'est l'inverse : l'interface répond `caviarde`
dans les deux niveaux, donc **`imposer` tient sa promesse** et c'est
`proposer` qui est trop strict — la liberté d'envoyer en clair qu'il annonce
n'existe pas. Ce n'est pas un trou de sécurité mais un écart entre le libellé
et l'effet, et il découle d'un choix délibéré : le dialogue n'interrompt pas
(« une question qu'on subit à chaque copier finit par se valider sans être
lue »). Corriger demanderait de rendre le choix accessible autrement — par le
badge 📥 — et relève d'une décision, pas d'un correctif.
