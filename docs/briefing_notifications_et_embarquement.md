# Briefing — moins de questions : l'embarquement sans bulle, et l'application à portée du modèle

*Rédigé le 2026-12-13, à partir de l'arbitrage oral de Gauthier et d'une lecture
de `core/sources/presse.py`, `core/sources/file.py`, `core/ui/bulles.py`,
`core/ui/accords.py`, `core/voix/arbitrage.py` et `core/porte/questions.py`.
Rien de ceci n'est éprouvé : c'est un **cahier des charges**, pas la règle.*

---

## 0. L'idée en une phrase

Les premiers utilisateurs du CHU n'en font pas un usage quotidien, et la
seconde raison après la lenteur est le **harcèlement** : chaque copier-coller
fait surgir une bulle. On propose que **copier ne pose plus jamais de
question** : la copie se range dans une antichambre visible, une notification
éphémère le dit, et l'on valide **quand on veut**, dans un écran fait pour ça,
à la voix, ou en demandant au modèle d'ouvrir cet écran.

---

## 1. Ce qui se passe aujourd'hui (lu dans le code)

| Fait | Où |
|---|---|
| Chaque changement du presse-papier est lu puis soumis au sas **au battement** : `battre` → `_ramasser` → `sas.traverser`. Sous `imposer` (le défaut de `politique_generale`), c'est une bulle à chaque copie. | `sources/presse.py` `Veilleur` ; `config.py` |
| Ce choix date d'août : la question posée **à la parole** arrivait pendant qu'on parlait, expirait, et l'expiration valait refus. Il était juste ; c'est son coût qu'on traite ici. | commentaire de `battre` ; REPRISE § 2.10 |
| Le dédoublonnage se fait sur le **numéro de séquence** Windows (`_vu`, `_examine`), jamais sur le contenu. | `Veilleur.battre` |
| La **file d'embarquement** existe déjà, avec badge et péremption à deux bornes (tours et durée). | `sources/file.py` |
| Les bulles sont non modales, en bas à droite, avec décompte. | `ui/bulles.py` |
| L'**arbitrage à la voix** existe déjà : question courte, classes de réponse (oui, non, masqué, toujours), et seule l'**autorité** désignée accorde. | `voix/arbitrage.py`, `voix/roles.py` |
| Un écran permanent, non modal, à compteur, existe pour les « toujours » : c'est le modèle à suivre. | `ui/accords.py` |

**Les notifications en double — hypothèse, à mesurer avant de corriger.**
Certaines applications (Office, l'historique du presse-papier) font avancer
le numéro de séquence **plusieurs fois pour une seule copie**. Deux séquences,
un même contenu, deux questions. Mesure à poser : journaliser à chaque
battement la séquence, le genre et l'**empreinte** du contenu (jamais le
contenu). Deux lignes de même empreinte à moins d'une seconde confirment.

---

## 2. Ce qui est décidé

Décisions de Gauthier, à l'oral, le 2026-12-13.

1. **Une copie ne fait plus surgir de question.** Au plus une notification
   **éphémère**, qui disparaît seule.
2. **La validation se fait dans l'application**, sur un écran soigné qui liste
   les embarquements en attente et leurs besoins de confidentialisation.
3. **Ce qui n'est pas validé depuis un moment est oublié tout seul.**
4. **Un seul arbitrage par action, au départ.** Quand le modèle demande un
   outil (capture d'écran…), la question offre d'emblée toutes les issues
   (envoyer, confidentialiser, refuser) et la réponse vaut pour toute
   l'action. *Gauthier le tient pour déjà fait : à vérifier, § 5.*
5. **La réponse à la voix est une option activable** par l'utilisateur.
6. **Le modèle peut agir sur l'application sans jamais valider à la place de
   l'utilisateur** : ouvrir la fenêtre, montrer un onglet, dire ce qui attend.
7. **Le modèle peut couper et rétablir sa propre synthèse** (drapeau), pour
   les moments où la voix doit se mettre en retrait.
8. **Une pièce en attente ne part pas avec la phrase.** Si l'on parle avant
   d'avoir validé, le tour part **sans elle** : l'en-tête dit le compte, et
   le modèle peut proposer d'ouvrir l'écran. Fail-closed, et aucune question
   ne retarde l'envoi.

---

## 3. Ce qu'il faut construire

### 3.1 L'antichambre (copier ne demande plus rien)

- Le veilleur **ramasse sans traverser le sas**. La pièce entre dans la file
  avec un état de plus : **en attente** (ni validée, ni refusée). Elle ne
  part pas tant qu'elle y est.
- Le sas ne se traverse qu'**à la validation**, avec les trois issues
  actuelles (Embarquer / Confidentialiser / Rejeter). Le feutre reste la
  décision finale.
- **Dédoublonnage par empreinte** : une pièce de même genre et de même
  empreinte que la précédente, à moins de N secondes, n'est pas redéposée.
  Et une **attente de stabilisation** (quelques centaines de ms sans
  changement de séquence) avant de lire.
- **La péremption existante s'applique à l'antichambre**, et elle se dit
  (« 2 copies oubliées, jamais validées »).
- Sous `autoriser`, rien ne change de nature : la pièce est validée
  d'office, et seule la notification éphémère le dit.

### 3.2 La notification éphémère

Une ligne, deux à trois secondes, **sans bouton, sans décompte, sans prendre
le focus** : « 📋 texte copié — en attente (3) ». Elle n'attend rien, donc
elle ne peut pas expirer en refus. Désactivable. Le **badge** de la file
reste la notification permanente (doctrine de `ui/accords.py` : le compte
affiché est la notification).

### 3.3 L'écran « Embarquements »

Un module neuf, `core/ui/embarquements.py`, sur le modèle de `accords.py` —
**pas** un bloc de plus dans `fenetre.py` (278 Ko).

- Une ligne par pièce en attente : genre, âge, aperçu, origine.
- Par ligne : Embarquer · Confidentialiser · Rejeter. En tête : Tout
  rejeter. **Pas de « Tout embarquer »** sans relecture — à trancher, § 4.
- Les pièces validées qui attendent la prochaine phrase y figurent aussi,
  retirables.

### 3.4 La validation à la voix

Elle passe par l'`Arbitre` existant, sans modèle. Ce qui manque :

- une phrase d'**initiative** de l'utilisateur (« embarque ma copie »,
  « oublie ma copie »), reconnue par classes comme le reste — aujourd'hui
  l'arbitre ne répond qu'à une question déjà posée ;
- **garde pour le multi-source** : l'autorité ne se reconnaît que sur la
  source **micro** et son carnet. Une voix entendue sur le son du PC
  n'accorde jamais rien, quelle que soit sa ressemblance.

### 3.5 Les outils du corps offerts au modèle

À déclarer dans `OUTILS_CORPS` (`registre.py`), comme `utilisateur.demander`
et le futur `voix.vider`. Tous en risque `lecture`, sans porte.

| Outil | Effet | Ce qu'il ne fait pas |
|---|---|---|
| `appli.etat` | rend des **comptes** : pièces en attente par genre, accords ouverts, voix muette ou non | ne rend **aucun contenu, aucun aperçu, aucun nom de fichier** (le nom est du contenu, REPRISE § 2.9) |
| `appli.montrer(ecran)` | met la fenêtre au premier plan sur un écran nommé (`embarquements`, `accords`, `reglages`…) | ne clique rien, ne valide rien |
| `voix.muette(oui/non)` | coupe ou rétablit la lecture des réponses ; le texte continue de s'afficher | ne touche pas à l'écoute |

L'en-tête de chaque message peut porter le compte (« 2 pièces en attente,
non jointes ») : le modèle sait alors qu'il lui manque quelque chose, sans
le voir. Un indicateur visible dit que la voix est muette, et **qui** l'a
coupée.

---

## 4. Ce qui reste à trancher, par Gauthier

1. ~~Une pièce en attente au moment où l'on parle : elle part ou non ?~~
   **Tranché le 2026-12-13 : non — décision 8.**
2. **« Tout embarquer » d'un geste ?** *Proposition : non par défaut, oui sous
   `proposer`.*
3. **Le modèle peut-il rétablir la voix de lui-même**, ou seulement la
   couper ? *Proposition : il la coupe quand on le lui demande et ne la
   rétablit que sur demande explicite, sinon elle revient au pire moment.*
4. **Durée de la notification**, et son canal : fenêtre maison (cohérente
   avec les bulles) ou notification Windows (elle s'empile dans le centre de
   notifications, ce qu'on cherche à éviter). *Proposition : maison.*

---

## 5. À vérifier dans le code avant de coder

- La décision 4 (arbitrage unique au départ) : suivre un appel
  `poste.ecran` de la demande d'autorisation jusqu'au sas, et compter les
  questions réellement posées. S'il y en a deux, c'est un défaut à traiter
  en premier.
- L'hypothèse des doubles (§ 1) : la mesure d'abord, la correction ensuite.
- Qui lit `Piece.remplace` dans la file : sous `dernier`, la copie suivante
  périme la précédente — l'antichambre doit garder cette règle.

---

## 6. Ce qui n'est PAS dans ce briefing

- **Le mode réunion** (écouter la réunion, remonter les courriels
  pertinents, voix en retrait). Il suppose le multi-source, le courriel et
  les serveurs MCP. Et il fait partir au modèle **la parole de tiers** : à
  faire valider par le RSSI, avec l'information des participants, avant
  toute séance réelle.
- **La console d'interaction** (couleurs, taille des caractères, fichiers et
  textes mis à disposition, à la manière de ComDecodeAgent). Un briefing à
  part, après la réactivité.

---

## 7. Ordre de travail proposé

1. § 5 : les trois vérifications, et la mesure des doubles. Aucun
   comportement ne change.
2. § 3.1 et 3.2 derrière une case, **décochée pendant le développement**.
3. § 3.3, l'écran.
4. § 3.5, les outils, `appli.etat` d'abord.
5. § 3.4, la voix ; sa garde de source attend le multi-source.

Ne pas mener en parallèle des étapes 1 et 2 de `briefing_envoi_speculatif.md`
si elles touchent `fenetre.py` au même moment.

### Bancs

- trois copies sans parler : aucune question posée, trois pièces en attente
  (une seule sous `dernier`), une notification par copie ;
- la même copie vue sous deux séquences : une seule pièce ;
- parler avec une pièce en attente : elle ne part pas, l'en-tête porte le
  compte, le contenu n'apparaît nulle part dans ce qui part ;
- péremption : la pièce jamais validée disparaît, et c'est dit ;
- `appli.etat` : son retour ne contient ni aperçu ni nom, éprouvé sur une
  pièce au nom reconnaissable ;
- `appli.montrer` : aucune pièce ne change d'état ;
- `voix.muette` : le texte s'affiche, rien ne se lit, l'indicateur le dit.

Existants à tenir verts : étapes 2 (sas, questions), 8 (sources), 11
(accords), 26 (arbitrage vocal), 28 (fichiers).
