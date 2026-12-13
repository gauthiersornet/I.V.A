# Briefing — le courriel opérationnel : plusieurs boîtes, adossées au coffre, cherchables à la voix

*Rédigé le 2026-12-14, à partir de la demande orale de Gauthier et d'une
lecture de `MCP/courriel/` (`manifeste.json`, `mod.py`, `boites.py`) et de
`core/coffre.py`. Rien de ceci n'est éprouvé : c'est un **cahier des
charges**, pas la règle.*

---

## 0. L'idée en une phrase

Le mod courriel existe, mais il ne sert pas au quotidien : une seule boîte,
trois outils, un jeton Graph collé à la main qui meurt en une heure. On veut
**plusieurs boîtes nommées**, dont les identifiants vivent **dans le coffre**,
une authentification Microsoft qui **se renouvelle seule**, et un jeu d'outils
qui permette de **chercher** — pour qu'en réunion, micro Teams coupé, on dise
« retrouve-moi le mail de la pharmacie sur les ruptures » et qu'il arrive.

---

## 1. Ce qui existe (lu dans le code)

| Fait | Où |
|---|---|
| Une seule boîte, décrite par des réglages à plat (`transport`, `adresse`, `serveur_lecture`…). | `MCP/courriel/manifeste.json` |
| Trois outils : `courriels_recents`, `courriel_lire`, `courriel_envoyer`. **Aucune recherche, aucun dossier, aucune pièce jointe.** | `mod.py` `outils()` |
| Trois transports derrière une interface : `Imap`, `Pop3`, `Graph`, plus `envoyer_smtp`. | `boites.py` |
| **Graph prend un jeton fourni**, pas obtenu : collé par l'utilisateur, redemandé au 401. La docstring dit pourquoi — négocier OAuth suppose une inscription d'application, « une décision d'administration que ce mod n'a pas à prendre ». | `boites.py` `Graph` |
| Les secrets se demandent par `hote.secret(cle, motif)` : `mot_de_passe`, `jeton_graph`. Le mod ne les garde jamais. | `mod.py` `_secret` |
| Rien n'est supprimé, déplacé ni marqué, par construction. L'envoi n'est ni mémorisable ni dispensé d'aperçu. | `boites.py` en-tête ; `mod.py` |
| Le coffre est un `.kdbx` (lisible dans KeePassXC), au corps ; `comptes`, `secret`, `ajouter`, `identifiant`. **Le mot de passe ne remonte jamais au modèle.** | `core/coffre.py` |

---

## 2. Ce qui est décidé

Décisions de Gauthier, à l'oral, les 13 et 14 décembre 2026.

1. **Le coffre porte les accès au courriel** : comptes et mots de passe des
   boîtes, à côté du compte Copilot du CHU qui y est déjà.
2. **Plusieurs boîtes**, chacune nommée et identifiable dans le coffre.
3. **Trois transports gardés** : Graph, IMAP, POP3.
4. **Le jeu d'outils reprend celui des serveurs MCP de courriel usuels**
   (chercher, lister, lire…), réimplémenté dans le mod, pour le SDK Claude et
   surtout pour **Copilot**, par le protocole textuel.
5. **Cible d'usage : les agents sans licence Copilot payante**, qui n'ont pas
   l'accès natif aux courriels.

---

## 3. Ce qu'il faut construire

### 3.1 Les boîtes, dans le coffre

- Un **groupe « Boîtes »** dans le `.kdbx`. Une entrée par boîte : le titre
  est son **nom d'usage** (« CHU », « Perso »), l'identifiant est l'adresse,
  le mot de passe est le secret. Les champs non secrets (transport, serveurs,
  ports, dossier) vont en **champs personnalisés** de l'entrée : la boîte se
  lit et se répare dans KeePassXC, entière.
- Le manifeste perd ses réglages à plat au profit d'une **table** des boîtes
  (nom, transport, actif), adossée au coffre. **Migration à la lecture**, pas
  à l'écriture : la boîte unique d'aujourd'hui devient la première ligne,
  sans rien perdre (REPRISE § 6).
- Le mod ne lit jamais le coffre lui-même : il passe par l'hôte et par un
  **droit déclaré** au manifeste (« lire les accès du groupe Boîtes »), que
  la porte tranche. Le corps ne connaît toujours pas le mod par son nom.
- Coffre fermé ou boîte absente : l'outil rend un **motif nommé** (« le
  coffre est fermé », « aucune boîte ne s'appelle … »), jamais du vide.

### 3.2 L'authentification Microsoft, qui se renouvelle

Trois voies, par ordre de préférence. Toutes passent par **MSAL** et rangent
le **jeton de rafraîchissement** dans le coffre (jamais en clair, jamais en
config) ; le jeton d'accès, lui, ne vit qu'en mémoire.

| Voie | Ce qu'elle demande à l'utilisateur | Limite |
|---|---|---|
| **Session Windows** (courtier WAM) | rien, sur un poste joint au domaine | à éprouver sur un poste du CHU |
| **Code d'appareil** ou fenêtre interactive | une fois, MFA comprise | une saisie au premier usage |
| **Identifiant + mot de passe** (ROPC) | rien après enrôlement | **refusé dès que la MFA ou l'accès conditionnel s'applique**, et déconseillé par Microsoft : à garder en dernier repli, jamais par défaut |

**Le point qui commande tout le reste : il faut un identifiant d'application
(`client_id`) inscrit dans le locataire**, avec `Mail.Read` et `Mail.Send`
délégués. C'est une décision d'administration du CHU. Sans elle, aucune des
trois voies n'aboutit proprement, et le mod doit le **dire** plutôt que
d'échouer en 401. Le jeton collé à la main reste comme voie de dépannage.

Le 401 en cours de séance : rafraîchir une fois, en silence ; si le
rafraîchissement échoue, motif nommé et redemande.

### 3.3 Les outils

Lecture d'abord. Tous prennent un paramètre `boite` (le nom d'usage),
facultatif quand il n'y en a qu'une.

| Outil | Rôle | Remarque |
|---|---|---|
| `courriel_boites` | les boîtes disponibles : nom, adresse, transport | jamais de secret |
| `courriel_chercher` | par mots, expéditeur, période, dossier | Graph `$search`/`$filter` ; IMAP `SEARCH` ; **POP3 : indisponible, et dit** |
| `courriels_recents` | existant | + `boite`, + `dossier` |
| `courriel_lire` | existant | + `boite` |
| `courriel_dossiers` | la liste des dossiers | Graph, IMAP |
| `courriel_pieces` | les pièces jointes d'un message : nom, taille, genre | le **nom est du contenu** ; le dépôt d'une pièce passe par le sas, comme un fichier |
| `courriel_brouillon` | prépare une réponse **sans l'envoyer** | Graph ; à trancher, § 4 |
| `courriel_envoyer` | existant, inchangé | toujours avec aperçu entier, jamais mémorisable |

Invariants gardés : **rien ne se supprime, ne se déplace ni ne se marque** ;
tout ce qui est lu passe par le **sas** ; `borne_recents` vaut aussi pour les
résultats de recherche (une recherche qui rend cent messages est un
aspirateur).

**Une question par action** (voir `briefing_notifications_et_embarquement.md`,
décision 4) : une recherche suivie de trois lectures ne doit pas poser quatre
questions. À concevoir avec ce briefing-là — un accord « pour cette
recherche » qui couvre la lecture de ses résultats, borné en nombre et en
durée, et qui ne couvre **jamais** l'envoi.

### 3.4 Pour Copilot

Copilot enchaîne mal plusieurs actions (constat de Gauthier). La recherche
doit donc rendre **assez pour répondre d'un coup** : expéditeur, objet, date
et un extrait autour des mots trouvés, pas seulement des identifiants à relire
un par un. La consigne du protocole textuel donne un exemple complet
« chercher puis lire ».

---

## 4. Ce qui reste à trancher, par Gauthier

1. **Qui inscrit l'application dans le locataire du CHU**, et avec quelles
   permissions ? C'est le préalable de tout le § 3.2. *Sans réponse, on
   développe sur IMAP et sur le jeton collé, et Graph attend.*
2. **`courriel_brouillon` ?** Il demande `Mail.ReadWrite`, plus large que
   `Mail.Read`. *Proposition : oui, c'est plus sûr que l'envoi direct — le
   message attend dans Outlook, relu par un humain.*
3. **ROPC : le garder ?** *Proposition : non par défaut ; une case avancée,
   avec son avertissement, pour les boîtes sans MFA.*
4. **Les pièces jointes dès la première version ?** *Proposition : la liste
   oui, le dépôt ensuite.*

---

## 5. Ordre de travail proposé

1. § 3.1 : les boîtes dans le coffre et la table, migration comprise. IMAP
   suffit à l'éprouver.
2. `courriel_boites`, `courriel_chercher`, `courriel_dossiers` sur IMAP, puis
   sur Graph avec le jeton collé.
3. § 3.2 : MSAL, dès que le `client_id` existe.
4. Les pièces, le brouillon, puis l'accord par action.

Indépendant de la chaîne voix : ce chantier peut avancer sans gêner la
réactivité, **mais pas dans la même séance de Claude Code** que le tour
découplé.

### Bancs

- deux boîtes au coffre : chaque outil atteint la bonne, et se trompe
  bruyamment sur un nom inconnu ;
- coffre fermé : motif nommé, aucun essai de connexion ;
- **aucun secret** dans un résultat d'outil, un aperçu, un journal ou une
  trace de pile — éprouvé avec un mot de passe reconnaissable ;
- recherche en POP3 : refus motivé, pas une liste vide ;
- 401 : un rafraîchissement, puis un motif ; jamais de boucle ;
- recherche bornée par `borne_recents` ;
- migration : l'ancienne configuration à boîte unique se relit sans perte ;
- l'envoi reste non mémorisable et exige son aperçu, quelle que soit la boîte.

Existants à tenir verts : étapes 17 (courriel), 27 (coffre de session), 2
(sas, porte), 6 (protocole).
