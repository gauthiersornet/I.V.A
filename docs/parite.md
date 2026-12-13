# Parité avec l'archive — ce qu'il reste à retrouver

**L'objectif n'est pas l'architecture, c'est le PRODUIT.** Arriver au même
niveau de fonctionnement que `archive/`, mais avec la séparation
CORPS / AIConnector / MCP. Ce document existe parce que je me mesurais à la
spécification au lieu de me mesurer à ce qui marchait — et une spécification
tenue ne fait pas une application qui rend le même service.

Il se lit comme une liste à épuiser. `✅` marche et se prouve au banc, `🟡`
existe à moitié, `⬜` reste à faire.

> **Ce que « prouvé » veut dire ici.** Un banc vert dit que le contrat tient,
> pas que la fonction rend service. `MCP/poste` prouvé au banc ne veut pas dire
> que l'agent a tapé dans ton application — cela se voit en séance.

---

## 1. Les outils — ce que le modèle peut faire

Vingt-quatre outils maison dans l'archive, plus le serveur Playwright.
**Aucun n'est encore porté.** C'est le plus gros bloc restant, et c'est celui
qui rend l'application utile.

### MCP/poste — six outils ✅

| Outil | Ce qu'il fait | Droit |
|---|---|---|
| `presse_papier_lire` | le presse-papier remonte au modèle | `lire_presse` |
| `presse_papier_ecrire` | y déposer un texte (l'interrupteur ✍ prime) | `ecrire_presse` |
| `saisir` | écrire dans la fenêtre DÉSIGNÉE | `taper_texte` |
| `touches` | raccourcis clavier, même fenêtre | `taper_touches` |
| `ecran_voir` | une capture, filtrée par le sas | `voir_ecran` |
| `fenetre_active` | le titre de la fenêtre au premier plan | `voir_fenetre` |

Repris de `archive/serveur_poste.py`, **moins** sa table `deny/ask/allow`
(remplacée par `droits[] × réglage`, § 12) et **moins** sa boucle de filtrage
et de jonction (elles vont au sas, § 13.4). Ce qui reste au mod, et qui ne peut
rester nulle part ailleurs : **la garde de fenêtre** et **l'ensemble fermé de
touches**. Le geste de désignation — le bouton ⌨, absent du portage jusqu'ici —
est au corps (`core/cible.py`) : si le mod choisissait la fenêtre, le modèle
choisirait où taper.

Trois choses que l'archive ne faisait pas :

- le **titre de fenêtre remonte en pièce**, donc par le sas. En établissement de santé, un titre
  nomme volontiers ce qui est ouvert ; l'archive le rendait en clair ;
- **le mod n'écrit jamais au presse-papier lui-même** — sans le marquage du
  corps, le collage du modèle lui reviendrait au tour suivant comme s'il venait
  de l'utilisateur ;
- **l'attente du focus est interruptible** : un ⏹ pendant la seconde de retour
  arrête la frappe.

> **Prouvé au banc, pas encore en séance.** 127 critères disent que la garde
> tient et que l'ensemble est fermé. Que l'agent tape vraiment dans ton
> application se verra devant un vrai Windows.

### MCP/assistance — deux outils ⬜

`assistance.documentation` (la doc maison par application) et
`assistance.montrer` (le cadre rouge posé sur une zone d'écran). Le second
DESSINE : il passe par `hote.montrer_zone()`, que la façade offre déjà mais
que le corps n'implémente pas encore.

### MCP/navigateur — huit outils ⬜

`ouvrir · page · elements · cliquer · remplir · chercher · capturer ·
inventorier · commande`. Le cycle de vie du navigateur reste au CORPS
(§ 13.2) : le mod reçoit une **ressource** par `Hote` et ne l'ouvre ni ne la
ferme. `hote.ressource("navigateur")` existe ; ce qu'elle rend n'existe pas.

### MCP/fichiers — trois outils ⬜

`lire · lister · ecrire`. `ecrire` rend une **production** (§ 10) plutôt que
d'écrire : sinon `core.fichiers_entrants` ne se déclencherait jamais pour lui.

### MCP/systeme — un outil ⬜

`systeme.commande` — c'est ici qu'est la commande PowerShell, et **pas dans
`MCP/poste`**. Il lit sa propre ligne de commande pour juger si elle détruit
(`evaluer()`, § 3.4).

Il naîtra **fermé**, et le mécanisme existe désormais : son droit portera
`"defaut": "interdit"` au manifeste (§ 6.2). Décocher le mod entier n'est pas
la seule maille — même activé, chacune de ses fonctions se coupe droit par
droit. Le corps refuse d'ailleurs qu'un droit de risque `execution` se déclare
`autorise` par défaut, quoi qu'en dise son manifeste.

### MCP/courriel — sept outils ⬜

`boite_lister · dossiers_lister · courriel_chercher · courriel_lire ·
brouillon_lister · brouillon_creer · brouillon_modifier`. **Il rédige, il
n'envoie jamais**, et rien ne se détruit. Graph, IMAP, POP3, SMTP.

### MCP/playwright — serveur adopté 🟡

Le mécanisme d'adoption est écrit et éprouvé (§ 8.5, manifeste à nous, config
mappée par `vers`). Le **montage du sous-processus** reste à faire.

### Les outils du CORPS ✅

`utilisateur.demander` est déclaré, publié au modèle, et il est sa propre
autorisation (§ 3.2). Éprouvé.

---

## 2. La chaîne vocale

| Pièce | État |
|---|---|
| L'échelle des voix, l'autorité unique et désignée | ✅ |
| L'empreinte : trois issues, la demi-seconde, les deux mesures | ✅ |
| Le carnet PAR MICRO, les rôles dedans, on ne garde que les vecteurs | ✅ |
| Le détour et la purge du tampon | ✅ |
| Le pipeline de synthèse anticipée, le drapeau d'interruption | ✅ |
| Le filtre de parole (frontière de phrase, blocs de code, protocole) | ✅ |
| **VAD Silero** — le fil audio, la détection de parole | ✅ |
| **Whisper** — transcription, dont le mode au fil de l'eau | ✅ |
| **Détecteur de fin de tour** — sur le SENS, pas sur le silence | ✅ |
| **TTS** — Kokoro, Piper, XTTS, et le lecteur | ✅ |
| ↳ les cinq moteurs se chargent sur ce poste | ✅ vérifié à chaud |
| **Empreintes pyannote** — le vecteur d'une voix | ✅ |
| **Diarisation** — inertie décroissante, continuité, vote | ✅ |
| **Filtrage d'écho** — ne pas s'entendre soi-même | ✅ |
| **Barge-in** — pause réflexe, coupure ferme, anti-oscillation | ✅ |
| **Enrôlement d'une voix** — l'audio ne touche pas le disque | ✅ |
| **La chaîne assemblée** — micro → écoute → qui parle → rôle → phrase | ✅ |

**Tout est branché.** Ce qui reste ne s'écrit pas : il faut un micro, une
voix, et une oreille. Le premier essai dira si les seuils tiennent — le
plancher de parole, le délai de silence, la marge d'écho — et ce sont des
réglages, pas du code. C'est ce que
le § 17 appelle « bancs + session réelle » : je peux porter les adaptateurs, je
ne peux pas juger seul que ça sonne juste.

---

## 3. Les sources et le sas

| Pièce | État |
|---|---|
| `niveau_effectif` — six modes × trois politiques × cran, en un seul endroit | ✅ |
| Les trois genres, l'extraction ⇒ texte, le repli par genre | ✅ |
| Le stockage volatil (`%TEMP%/vocalagent-<pid>`, purge par PID mort) | ✅ |
| Les deux destins d'une pièce (résultat / file d'embarquement) | ✅ |
| **Le veilleur de presse-papier** — le différentiel, les deux axes, l'écriture marquée | ✅ |
| **La capture d'écran** — par moniteur, en RAM | ✅ |
| ↳ ses **quatre modes** (`plein · plein_valide · retouche · fenetre`) | ⬜ |
| **Le navigateur métier** — le bouton 🌐, le profil persistant | ⬜ |
| **Le dépôt de fichier** — glisser-déposer compris | 🟡 (le 📎 marche, pas le glisser) |
| **La file d'embarquement** — badge, oubli, relecture, péremption | ✅ |
| **Le feutre** — cliquer/glisser sur les mots, les quatre décisions | ✅ |
| **Le recadrage/caviardage d'image** — un seul outil, en RAM | ✅ |
| **La confirmation de fichier** | ✅ |
| **Le filtre mécanique** et le **filtre documentaire** | ⬜ |
| **Le VLM** — décrire une image que le cerveau ne voit pas | ⬜ |

---

## 4. Les cerveaux

| Connecteur | État |
|---|---|
| `local` — GGUF par llama.cpp | ✅ éprouvé sur moteur factice |
| `copilot` — la LOGIQUE (verrou sans trace, protocole, débit, groupage) | ✅ |
| `copilot` — les GESTES dans la console (sélecteurs) | 🟡 à calibrer en séance |
| `claude` — le SDK, `OUTILS_INTERNES`, la passerelle de permission | ✅ éprouvé sur SDK factice (`tests/etape6_claude.py`) — reste à passer une séance réelle |
| **La sonnette** — un module réclame un TOUR (fin de travail de fond) | ✅ `core/relance.py` + `Hote.sonner()`, éprouvé ; au-delà de l'archive |
| `factice` — pour les bancs | ✅ |

---

## 5. L'interface

| Pièce | État |
|---|---|
| Le thème sombre, la palette de l'archive | ✅ |
| Six onglets, blocs repliables, réglages fins | ✅ |
| La dérivation depuis les schémas (déclaré ⇒ collecté) | ✅ |
| La barre d'état : pastille, libellé, ▶ Démarrer | ✅ |
| Les bulles non modales, la pompe à 80 ms | ✅ |
| **Décoder au fil de la parole** — découper aux micro-pauses et transcrire pendant que l'utilisateur parle encore | 🟡 |
| ↳ *2026-09-29 : il n'y a pas de découpe à part, c'est le silence de fin de phrase qui la fait. À 2500 ms rien ne partait en avance ; à 700 ms chaque phrase se décode pendant la suivante (mesuré). Ce qui l'a rendu praticable : la **fenêtre ajustée** (`stt_fenetre_ajustee`, un passage de 1,7 s à 0,5 s sur small) et l'**amorce**, enfin passée par la chaîne. Reste ⬜ : décoder sur un fil à part dès le début d'une pause — aujourd'hui Whisper tourne sur le fil qui moud, et le découpage attend pendant qu'il travaille. Voir `REPRISE.md` § 16.* | |
| ↳ *sans carte, le décodage est le goulot : le temps de calcul se cache derrière la parole, et comme il est caché on peut se payer un beam large. Le profil de l'archive dit `streaming: True, beam: 5` sur CPU, `False, 1` avec une carte.* | |
| ↳ le réglage `streaming_stt` a été RETIRÉ en attendant : il ne touchait plus qu'au faisceau, qui a le sien | |
| L'onglet Périphériques, le relevé des micros | ✅ (devenu 🎙 Vocal ; « Périphériques » y nomme le groupe micro + sortie) |
| ↳ la **jauge de sensibilité** : curseur, repère de seuil, niveau en direct | ✅ |
| ↳ le **carnet de voix dans l'onglet**, ouvrable sans démarrer la session | ✅ |
| L'onglet Modèles : **un seul cerveau à la fois**, choisi dans une liste | ✅ (devenu 🧠 Cerveau) |
| **Les 15 raccourcis** — j'en ai 3 | 🟡 |
| ↳ dont **Ctrl+Y / Ctrl+N** : répondre à une permission sans souris | ⬜ |
| **`BTN_ACTIVE_STATES`** — quel bouton a un sens dans quel état | 🟡 (grisé/actif seulement) |
| **Les boutons GROUPÉS** — le menu 👁, le 📸 déroulant | ⬜ |
| **La zone de notification** — fenêtre réduite, l'état reste lisible | ⬜ |
| **L'éditeur des tables** — `presse`, `validations` | ✅ |
| **La fenêtre d'enrôlement d'une voix** | ✅ |
| **La fenêtre du carnet** — rôles et autorité | ✅ |
| **La fenêtre de choix de compte** (Copilot) | ⬜ |
| **Le moniteur** — ce qui se passe, en direct | ⬜ |
| **Le glisser-déposer** de fichiers | ⬜ |

> **Les deux tables ont désormais leur écran.** Chaque valeur y dit ce qu'elle
> FAIT, sous la ligne : un menu de quatre mots dont on ne sait pas lequel
> protège se règle une fois au hasard et ne se rouvre jamais. On n'y offre que
> les couples qui s'appliquent — `auto` n'a que deux origines —, fermer sans
> valider n'écrit rien, et l'éditeur des validations PRÉVIENT quand aucune voix
> n'a l'autorité.
>
> **`caviardage_texte` en sort.** Ses réglages — mode du feutre, longueur
> conservée, toutes les occurrences, casse, chaîne unique ou non — se prennent
> **dans la fenêtre de caviardage**, parce qu'ils dépendent de ce qu'on a sous
> les yeux : un nom propre qui revient dix fois ne se traite pas comme un
> identifiant isolé. La configuration n'en garde que la mémoire, reprise comme
> défaut à l'ouverture suivante. Deux tables à éditer, donc, pas trois.

---

## 6. Ce qui est acquis et qui n'existait pas

À ne pas perdre de vue en comptant les ⬜ : plusieurs choses sont désormais
**meilleures** que dans l'archive, et elles ne figurent pas dans la colonne des
manques parce qu'elles n'y étaient pas.

- **Déclaré ⇒ collecté ⇒ lu**, structurel : l'écran et la collecte sortent de
  la même liste, et le défaut qui a rendu la validation vocale inatteignable
  n'est plus exprimable ;
- **une seule file de questions**, tous canaux confondus, avec un ⏹ qui résout
  les pendantes — l'archive en avait deux, dont une qui écrasait ;
- **le contrat de fil** écrit et mesuré : rien ne bloque l'interface ;
- **la migration** de la configuration, qui n'existait que pour cinq clés ;
- **le carnet par micro** avec ses rôles, et l'audio qui ne touche plus le
  disque ;
- **un mod tombe seul**, y compris sur `SystemExit` ;
- **un droit peut naître FERMÉ**, et l'écran montre ce que la porte
  applique — pas autre chose ;
- **`dernier` prouvé au compteur** : le banc compte les lectures du
  presse-papier, et il y en a zéro tant qu'on n'a pas parlé ;
- **les deux tables de confidentialité se règlent enfin**, et chaque valeur
  y dit ce qu'elle fait ;
- **le mode `confidentialiser` MORD** : sans feutre branché, il retenait
  tout — il existait sur l'écran et pas dans les faits ;
- **un « toujours autoriser » se REPREND**, un par un, sans redémarrer —
  l'archive ne savait que l'accorder ;
- **les trois outils du sas existent** : le feutre, la retouche d'image et
  la confirmation. `confidentialiser` mord pour les trois genres ;
- **la chaîne vocale s'éprouve SANS modèle** : pré-roll, zone grise,
  patience bornée — 64 critères, aucun demi-gigaoctet ;
- **« lu ⇒ déclaré »**, la troisième forme du piège des réglages, désormais
  interdite par un critère qui parse l'AST ;
- **le barge-in en DEUX temps** : une pause réversible qui rejoue la phrase,
  et un plafond de fausses alertes — l'archive oscillait sans lui ;
- **le rôle du locuteur décide si la phrase part** — sans lui, n'importe
  qui passant près du poste commande l'agent ;
- **1 976 critères** qui rougissent quand on casse quelque chose.

---

## 7. Dans quel ordre

Ton but est de documenter un processus métier hospitalier. Dans cet ordre :

1. ~~**`MCP/poste`**~~ — fait. Écran, clavier, presse-papier, et le bouton ⌨
   qui désigne où taper.
2. ~~**Les sources du corps**~~ — fait. Veilleur, capture, file
   d'embarquement. Restent les quatre modes de capture et le glisser-déposer.
3. ~~**L'éditeur des tables**~~ — fait. `presse` et `validations`.
4. ~~**La chaîne vocale**~~ — faite. Il reste **une séance avec toi** : c'est
   le seul point que je ne peux pas juger seul.
5. **`MCP/assistance`** et **`MCP/navigateur`** — la doc maison et le pilotage.
6. Le reste : `fichiers`, `systeme`, `courriel`, Playwright adopté, les
   raccourcis, la zone de notification.
