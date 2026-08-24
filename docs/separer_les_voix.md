# Attribuer les voix au fil de l'eau — briefing

**Pour qui lit ça sans connaître le projet.** On cherche une approche, pas une
relecture de code. Ce document décrit le système, le problème, ce dont on
dispose, et où l'on bute.

---

> **État du document.** Deux allers-retours de conception ont eu lieu, et leurs
> conclusions sont intégrées :
>
> - **§ 12 — l'architecture** « métronome + carte ». Retenue.
> - **§ 14 — les solutions** aux questions qu'elle laissait ouvertes. Retenues.
>
> Les § 0 à 11 décrivent le système **tel qu'il est aujourd'hui** ; les § 12 et
> 14 décrivent **ce vers quoi il va**, et rien n'en est encore implémenté.
>
> Ce qui reste : trois **mesures** (§ 13) sans lesquelles rien ne se câble, et
> l'ordre de portage du § 14.8.

---

## 0. Ce qu'on te demande

**Un algorithme qui, au fil du flux audio et en tenant compte du contexte,
répond à trois questions qui n'en font qu'une.**

À chaque instant, pour ce qu'on entend :

1. **Qui parle ?** — laquelle des voix enrôlées au carnet.
2. **Ou est-ce quelqu'un d'inconnu ?** — cas fréquent, pas cas limite : le
   poste est en open space (§ 1).
3. **Ou l'assistant vient-il d'être interrompu ?** — quelqu'un lui a coupé la
   parole pendant qu'il lisait, et il faut le savoir en moins d'une seconde.

Ces trois questions se répondent ensemble parce que se tromper sur l'une donne
la mauvaise réponse aux autres : prendre notre propre écho pour un utilisateur
fait croire à une interruption ; prendre un passant pour un habitué lui donne
des droits qu'il n'a pas.

### Le contexte dont l'algorithme dispose

Ce n'est pas un problème de diarisation pure — on a des faits qu'un diariseur
n'a pas, et c'est là qu'est la marge de progrès :

- la synthèse **jouait-elle** à cet instant, et depuis combien de temps ;
- **ce qu'elle disait**, mot pour mot ;
- le micro **entend-il** l'assistant (haut-parleur) ou non (casque) ;
- **qui menait** la conversation, et depuis quand ;
- la phrase est-elle **sémantiquement finie** (détecteur de fin de tour) ;
- **le carnet**, court et fermé, avec les ressemblances mutuelles de ses voix —
  donc on sait d'avance quels couples on va confondre.

### Le levier qu'on t'offre

**pyannote peut aussi nous dire si des voix se SUPERPOSENT dans un segment**, et
où exactement — résolution 17 ms, 15 à 31 ms de calcul pour 5 secondes d'audio
(§ 7 pour les mesures).

C'est une information qu'aucune comparaison d'empreintes ne donne, et elle reste
juste là où l'empreinte ne vaut plus rien : sur un mélange de voix. **À toi de
nous dire comment l'exploiter au mieux** — quand la demander, sur quelle durée
d'audio, ce qu'on peut en conclure et ce qu'on ne peut pas.

On a une intuition à ce sujet (§ 6) mais elle est incomplète, et une de ses
formes apparemment évidentes s'est révélée fausse.

### La forme de la réponse

Donne-nous les **paramètres à ajuster** — mais **moins il y en a, mieux c'est.**

Ce n'est pas une préférence de style. Le § 8 liste quarante réglages : c'est
déjà trop, et ça se paie de trois façons. Un réglage qu'on ne sait pas régler
reste à sa valeur d'origine et n'aide personne. Deux réglages qui se recouvrent
se contredisent tôt ou tard. Et l'on ne sait plus lequel a causé un
comportement qu'on observe.

Ce qu'on préfère, dans l'ordre :

1. **Rien à régler** — la valeur se déduit d'une autre (comme l'écart exigé se
   déduit de `sim(A,B)`) ou se mesure au démarrage.
2. **Un paramètre qui en remplace trois**, parce qu'ils disaient la même chose
   sous trois angles.
3. **Un paramètre qu'on sait expliquer en une phrase**, avec le sens de « le
   monter fait ceci, le baisser fait cela ».

Si une constante doit exister, dis **d'où elle vient** — mesurée, dérivée,
arbitraire assumée. Une constante sans origine est une constante que personne
n'osera plus toucher.

---

## 1. Ce qu'est l'application

Un **agent vocal** qui tourne sur un poste de travail. Micro ouvert en
permanence ; on lui parle, il répond à voix haute, et il peut exécuter des
outils sur la machine (lire l'écran, ouvrir un fichier, piloter un navigateur).

Deux choses en découlent, et elles commandent tout le reste :

**Il PARLE — et l'on ne sait pas d'avance si le micro l'entend.** Sur
haut-parleur, sa voix de synthèse rentre par le micro : le système s'entend
lui-même, et doit apprendre à s'écarter. Au casque, elle n'y rentre jamais.

Ce n'est pas un détail de déploiement, c'est **la variable qui commande tout le
reste** — un raisonnement juste dans un cas est faux dans l'autre (§ 6). D'où un
réglage à trois positions, `auto` / `haut-parleur` / `casque`, dont la seule
question est : *le micro entend-il l'assistant ?* En `auto`, on le constate — on
se reconnaît soi-même pendant qu'on lit, ou non.

**Il OBÉIT.** Ce qui est attribué à quelqu'un part au modèle et peut déclencher
une action réelle. Se tromper de locuteur, ce n'est pas afficher un mauvais nom
— c'est laisser quelqu'un commander l'agent à la place d'un autre.

### Le carnet de voix — et ce qu'il ne contient PAS

L'utilisateur **enrôle** les voix : il enregistre quelques secondes, on en tire
un vecteur, et on garde **le vecteur seul** — aucun audio ne touche le disque.
Un carnet par micro (une empreinte dépend de la chaîne de capture).

Le carnet est donc la liste **fermée et courte** des personnes qui travaillent
avec l'agent : deux, trois, cinq voix. C'est un immense avantage sur une
diarisation ouverte — on ne cherche pas *combien* de locuteurs il y a, on
cherche *lequel* parmi ceux qu'on connaît.

**Mais le poste est en OPEN SPACE, et cela change tout.** Le micro entend en
permanence des gens qui ne sont pas au carnet et qui ne le seront jamais : un
collègue au téléphone deux bureaux plus loin, quelqu'un qui passe, une
conversation de couloir. Ils ne s'adressent pas à l'agent et n'ont aucun droit.

Donc :

- le carnet couvre **quelques** voix, jamais toutes celles qu'on entendra ;
- **« aucune de celles que je connais » est une réponse fréquente**, pas un cas
  limite — et elle doit rester possible même quand une voix du carnet est un
  peu ressemblante ;
- une voix inconnue n'a **aucun** droit : elle ne parle pas au modèle, elle
  n'interrompt pas la synthèse. La confondre avec quelqu'un du carnet donne à
  un passant les droits d'un utilisateur.

C'est pourquoi *inconnu* doit concourir comme un candidat à part entière (§ 5.4)
et non se déduire par élimination : « le plus proche des trois que je connais »
n'a aucun sens quand celui qui parle n'est aucun des trois.

### Cadrage : en open space, ce sera un CASQUE

**Et cela hiérarchise les cas.** Un micro d'ambiance dans un open space bruyant
n'est pas un problème logiciel : c'est un problème de capture, et il se règle
avec du matériel. Si le lieu exige un micro-casque de qualité, on fera avec —
on ne cherchera pas à compenser par de l'algorithme ce qu'un mauvais signal ne
contient pas.

Conséquence directe sur la conception :

| | Casque — **cas principal en open space** | Haut-parleur — poste isolé, bureau fermé |
|---|---|---|
| La synthèse revient-elle au micro ? | **non, jamais** | oui |
| Superposition possible ? | **non** — aucune ne se produira | oui, et elle prouve qu'on nous coupe |
| Preuve pour interrompre | reconnaissance d'une voix du carnet **autorisée** | superposition tenue |
| Voisins captés | fortement atténués (micro proche) | pleinement présents |
| Difficulté dominante | distinguer deux voix **du carnet** | se distinguer **soi-même** de l'utilisateur |

Le casque simplifie beaucoup : pas d'écho à filtrer, un signal proche et
propre, des voix de passage atténuées. **Mais il prive du seul raisonnement qui
ne dépendait d'aucun seuil** (§ 6) — la superposition. Tout y repose alors sur
la reconnaissance, donc sur le carnet et la règle du doute.

C'est à garder en tête en lisant le § 12 : l'architecture proposée s'appuie
beaucoup sur la détection de chevauchement, et celle-ci **ne tirera jamais**
dans le cas qu'on privilégie.

**Cela ne ferme aucune porte.** Si le système peut aller plus loin, il faut y
aller — mais **en mesurant ce que l'opération coûte**, et en le disant. Ce qui
est écarté ici, c'est de compenser par de l'algorithme un signal que le
matériel ne donne pas. Ce qui reste ouvert, c'est tout ce qui améliore
réellement, à un coût qu'on a chiffré :

- une idée qui rend le casque meilleur, même si elle ne sert pas au
  haut-parleur — le casque est le cas principal ;
- une idée qui coûte cher mais qu'on peut **activer seulement quand il faut** —
  le coût ne se paie alors que dans le cas rare ;
- une idée qui **remplace** un mécanisme existant au lieu de s'y ajouter — le
  bilan peut être négatif en complexité comme en calcul (c'est ce que fait le
  § 12.6 avec deux réglages qui disparaissent).

Ce qu'on refuse : un gain qu'on ne sait pas chiffrer, ou un coût permanent pour
un bénéfice occasionnel. **Chiffre l'opération, et on tranchera là-dessus.**

Chaque voix porte un **rôle**, échelle inclusive à quatre barreaux :

| Rôle | Ce qu'il permet |
|---|---|
| `ignoree` | reconnue, jamais transmise |
| `participante` | ne parle que si on l'invite |
| `interruptrice` | interpelle l'agent, l'alimente, **peut lui couper la parole** |
| `autorite` | et donne son consentement de vive voix (une seule par carnet) |

L'attribution décide donc de droits. C'est ce qui rend l'exercice sérieux.

---

## 2. Le pipeline actuel, de bout en bout

```
   micro 16 kHz
        │  trames de 512 échantillons (32 ms)
        ▼
   ┌─────────────────────────────────────────────────────────┐
   │  FIL AUDIO — budget : quelques ms par trame             │
   │                                                          │
   │  VAD Silero ──► machine à états « Écouteur »            │
   │                   pré-roll 300 ms                        │
   │                   parole / silence                       │
   │                   ferme sur 1,5 s de silence …           │
   │                   … sauf si le détecteur de fin de tour  │
   │                      juge la phrase INACHEVÉE            │
   │                                                          │
   │  (en parallèle) surveillance barge-in ──► pause / coupe │
   └─────────────────────────────────────────────────────────┘
        │  SEGMENT fermé (audio + ms de parole)
        ▼
   ┌─────────────────────────────────────────────────────────┐
   │  FIL DE TRAVAIL — pas de contrainte temps réel          │
   │                                                          │
   │  segmentation-3.0 ──► zones : qui parle où, chevauchts  │
   │  empreinte ────────► un vecteur par voix locale          │
   │  contraste ────────► un NOM, ou un doute                 │
   │  Whisper ──────────► le texte                            │
   │  rôle ─────────────► ça part au modèle, ou non           │
   └─────────────────────────────────────────────────────────┘
        │
        ▼  modèle (Copilot / Claude / local) ──► réponse
        │
        ▼  synthèse vocale ──► haut-parleur ──► (revient au micro)
```

### Les modèles employés

| Rôle | Modèle | Ce qu'il rend | Coût mesuré |
|---|---|---|---|
| Parole / silence | **Silero VAD** | p ∈ [0,1] par trame de 32 ms | négligeable |
| Fin de tour | petit modèle ONNX | p(la phrase est finie), sur le SENS | quelques ms |
| Empreinte | **pyannote wespeaker-voxceleb-resnet34-LM** | vecteur 256-d | ~15 ms, **exige ≥ 0,5 s** |
| Segmentation | **pyannote segmentation-3.0** | classes *powerset* par trame de **17 ms** : ∅, {1}, {2}, {3}, {1,2}, {1,3}, {2,3} | 15–31 ms pour 5 s d'audio |
| Transcription | **faster-whisper** | texte | 2–11 s selon la qualité du signal |

### On sépare SEGMENTER de NOMMER, et ce n'est pas négociable

pyannote sait faire les deux : son pipeline complet découpe une bande audio
**et** y découvre les locuteurs tout seul, qu'il rend sous des étiquettes
anonymes — `SPEAKER_00`, `SPEAKER_01`. On ne veut **que la première moitié**.

| | Qui le fait | Pourquoi |
|---|---|---|
| **Segmenter** — où sont les bornes, où ça se chevauche | pyannote | il le fait bien, vite, et sans rien connaître de nous |
| **Nommer** — qui est-ce | le **carnet**, par contraste | les identités sont enrôlées, elles ne se découvrent pas |

Trois raisons de tenir à cette séparation :

1. **Les rôles.** Un `SPEAKER_01` ne porte pas de droits. Le carnet, si — et
   c'est de lui que dépend ce qui part au modèle.
2. **La permanence.** Les étiquettes de pyannote valent pour UN enregistrement.
   Le carnet vaut d'une session à l'autre : la même personne doit retrouver son
   nom demain matin.
3. **Le consentement.** L'enrôlement est un geste délibéré, avec une promesse —
   on ne garde qu'un vecteur. Découvrir des locuteurs à l'insu de tous
   fabriquerait des identités que personne n'a acceptées.

Le pipeline complet `speaker-diarization-3.1` a d'ailleurs été mesuré et
**écarté** aussi pour son coût : 22,3 s de chargement, 890–1141 ms par segment
de 5 s — ~25× la segmentation seule — et il faudrait de toute façon rattacher
ses locuteurs anonymes au carnet, c'est-à-dire faire le travail qu'on doit
faire quoi qu'il arrive.

---

## 3. L'objectif, et pourquoi il est difficile

**Attribuer, au fil de l'eau, des chunks audio en flux.**

Pas d'annoter un enregistrement après coup : décider *pendant* que ça parle,
parce que trois décisions n'attendent pas.

| Décision | Budget | Coût d'un faux positif | Coût d'un faux négatif |
|---|---|---|---|
| Mettre la synthèse en **pause** | < 700 ms | faible — réversible, la phrase se rejoue | on parle dans le vide |
| **Couper** la synthèse | < 3 s | **élevé** — irréversible, le tour est jeté | on n'arrive plus à reprendre la main |
| Écarter comme **notre écho** | continu | l'agent se répond à lui-même | on jette la parole de quelqu'un |
| **Attribuer** un segment | fin de phrase | la parole va au mauvais nom | phrase perdue |
| Laisser passer **au modèle** | fin de phrase | **élevé** — quelqu'un commande l'agent sans en avoir le droit | on n'écoute pas qui a le droit |

Le même chiffre ne peut pas servir les cinq : se tromper n'y coûte pas la même
chose, et le budget de temps varie d'un facteur cent.

---

## 4. Le nœud du problème : l'échelle du chunk

**C'est ce qui rend la tâche difficile, et c'est probablement là qu'il faut
chercher.**

Un diariseur classique travaille sur un enregistrement **entier**. Il voit tout
le fichier, peut revenir en arrière, regrouper globalement, et sa décision sur
la seconde 3 profite de ce qu'il a entendu à la seconde 40. C'est ce que
pyannote fait bien.

Nous, non. On décide en avançant, sur des morceaux.

Or **un morceau isolé est un mauvais objet de mesure** :

- sous 0,5 s, une empreinte n'est pas fausse, elle est **instable** — ce qui est
  pire, puisqu'on la croirait mesurée ;
- une même voix change de timbre d'un mot à l'autre ; une syllabe sourde
  ressemble à tout le monde ;
- couper au milieu d'un mot donne un vecteur qui ne désigne personne.

**D'où le principe, et c'est le point à instruire :** ne jamais soumettre à
pyannote un chunk **isolé** qui fait partie d'une phrase. On accumule d'abord,
on segmente comme lui — sur les silences — et l'on mesure sur ce qui a du sens.

La question devient donc : **quand faut-il envoyer, et sur quoi ?** Attendre
améliore la mesure et coûte de la latence. Les cinq décisions du § 3 n'ont pas
la même patience.

### Ce que nous avons EN PLUS de pyannote

C'est notre seule chance de faire mieux que lui à information égale, parce
qu'il n'a pas accès à ces faits :

1. **La synthèse joue-t-elle, et depuis quand ?** Quand elle lit, elle est
   forcément dans le signal — ce n'est pas une hypothèse, c'est le
   haut-parleur.
2. **Ce qu'elle dit, mot pour mot.** Une transcription qui rend ce qu'on
   lisait est notre écho, sans qu'aucune empreinte n'entre en jeu.
3. **Le micro nous entend-il ?** Haut-parleur ⇒ une voix qui s'ajoute produit
   une **superposition**. Casque ⇒ la synthèse n'atteint jamais le micro,
   aucune superposition ne se produira, et l'attendre tuerait le barge-in.
   Réglable (`auto` / `haut-parleur` / `casque`) ; en `auto`, constaté sur la
   part d'une lecture où l'on se reconnaît soi-même.
4. **Un carnet de voix connues**, avec leurs ressemblances mutuelles
   calculables — donc on sait à l'avance quels couples on va confondre.
5. **Un détecteur de fin de tour sémantique.** pyannote segmente sur les
   silences ; nous savons en plus si la phrase est *finie*. Quelqu'un qui
   cherche ses mots s'arrête sans avoir fini, et le silence seul lui coupe la
   parole.
6. **Le fil du dialogue** : qui menait, depuis quand, qui a parlé au tour
   précédent.

---

## 5. La règle du doute, telle qu'elle a été posée

### 5.1 L'écart est `1 − ressemblance`

Pour deux voix A et B du carnet :

```
sep(A, B) = 1 − sim(A, B)
```

`sim` est un cosinus. `sim(A,B) = 0,4` : ces deux voix se ressemblent à 40 %,
elles se distinguent à 60 %.

### 5.2 Le critère

Soit un échantillon V et deux voix concurrentes :

```
gain   = | sim(A,V) − sim(B,V) |      ← ce que l'échantillon donne
exigé  = sep(A, B) / α                 ← ce que la paire réclame
DOUTE  ⟺  gain < exigé
```

α configurable, **2 par défaut**.

```
sim(A,B) = 0,40  →  sep = 0,60  →  exigé = 0,30

sim(A,V)=0,40  sim(B,V)=0,60   gain 0,20  <  0,30   →  DOUTE
sim(A,V)=0,35  sim(B,V)=0,65   gain 0,30  ≥  0,30   →  B
sim(A,V)=0,40  sim(B,V)=0,70   gain 0,30  ≥  0,30   →  B
```

*« C'est comme au badminton : il faut un certain écart pour conclure. »*

### 5.3 Pourquoi la marge est PROPORTIONNELLE à la séparation

Contre-intuitif au premier abord : on exige **moins** quand les voix se
ressemblent. C'est délibéré, et l'argument porte sur **ce qui est atteignable**,
pas sur la prudence.

- Deux voix que tout sépare **peuvent** produire un écart franc. L'exiger ne
  coûte rien et écarte le bruit d'autant mieux.
- Deux voix proches n'en produiront **jamais**. En exiger un ne rendrait pas le
  système plus sûr — il l'empêcherait de conclure.

Le risque résiduel entre voix proches n'est donc pas un défaut à corriger :
c'est **la limite du système**, et elle se **dit**. Le carnet marque, pour
chaque voix, la plus proche — et si leurs **rôles diffèrent**, il nomme celui
qui recevrait les droits de l'autre. L'arbitrage appartient à qui tient le
carnet.

### 5.4 Le doute porte sur plus de deux candidats

Le critère se lit par paires, la conclusion porte sur l'ensemble : le meneur
doit battre **chacun** de ses poursuivants. Un seul poursuivant dans le doute
suffit à ce que rien ne soit acquis.

**La voix inconnue est un candidat comme les autres.** Il existe un plancher
sous lequel l'échantillon ne correspond à personne de connu — mais le doute se
calcule quand même : la question « A, B, ou quelqu'un d'inédit ? » reste
ouverte, et la réponse peut être un doute **entre A et inconnu**.

### 5.5 Sous le doute : contexte, puis accumulation

1. **Le résiduel du dialogue.** La certitude — ou le doute — de l'échantillon
   précédent se reporte. Qui menait reste le plus probable.
2. **L'accumulation.** Tant qu'aucune certitude n'est acquise, on cumule et
   l'on rejuge sur **l'ensemble**, pas sur le dernier fragment.
3. **La limite.** Passé un plafond, on attribue au plus probable — *voix
   inconnue comprise* — plutôt que d'attendre indéfiniment.

---

## 6. Deux raisonnements qui ne dépendent d'aucun seuil

Ils valent d'être connus : ce sont les seuls verdicts qu'un mélange de voix ne
brouille pas.

**Superposition pendant la lecture ⇒ on nous coupe.** Si la synthèse lit, elle
est l'une des deux voix entendues — donc l'autre est quelqu'un. On tranche sans
avoir identifié personne dans la bouillie, là où l'empreinte ne vaut plus rien.

**Mais l'inverse est FAUX, et le casque le prouve.** « Une seule voix pendant
que nous lisons, donc c'est la nôtre » semble aussi certain. Au casque, la
synthèse ne revient jamais au micro : quand quelqu'un parle par-dessus, on
n'entend QUE lui, sans superposition. La règle conclurait « c'est nous » et
tuerait le barge-in là où il sert le plus.

Ce que l'absence de superposition apporte vraiment est plus modeste et plus
utile : **la fenêtre est propre**, donc l'empreinte y vaut quelque chose. La
segmentation dit *quand faire confiance à la mesure*.

### 6.1 La pause : une décision qui PRODUIT de l'information

C'est le mécanisme le plus important à comprendre, et le seul du système qui ne
se contente pas de consommer des mesures — **il en fabrique.**

Le problème, quand la synthèse joue sur haut-parleur : le micro entend un
**mélange**. Notre voix, plus peut-être quelqu'un. Une empreinte prise
là-dessus ne ressemble à personne — elle tombe sous tous les seuils, et deux
situations opposées rendent exactement la même mesure :

- notre propre écho, mal capté à travers la pièce ;
- l'utilisateur qui parle **par-dessus**, dont la voix se mêle à la nôtre.

Aucun réglage ne les sépare, parce que le signal ne les sépare pas.

**La sortie est de changer le signal plutôt que d'affiner la mesure.** On se
tait. La synthèse s'arrête, notre voix quitte le mélange, et la fenêtre
suivante est **propre** — sur elle, l'empreinte redevient fiable et l'on sait
enfin qui parle.

```
   superposition tenue 1,2 s              fenêtre PROPRE
   pendant que la synthèse lit                  │
            │                                   ▼
            ▼                       ┌── personne ne parlait
        ┌────────┐                  │      → FAUSSE ALERTE
        │ PAUSE  │ ────────────────►│      → la phrase se REJOUE
        └────────┘                  │        depuis son début
      (réversible)                  │
                                    ├── voix du carnet, rôle ≥ interruptrice
                                    │      → COUPURE FERME
                                    │
                                    └── voix inconnue, ou rôle insuffisant
                                           → on REPREND la lecture
```

Ce qui rend le mécanisme acceptable, c'est qu'**il est réversible** : la
génération continue en fond, seule la lecture s'interrompt, et une phrase
coupée à tort se rejoue **depuis son début** — pas depuis là où on l'a coupée.
Se tromper coûte une seconde et demie, pas un tour.

### 6.2 Les garde-fous, et le défaut que chacun ferme

| Garde-fou | Ce qu'il empêche |
|---|---|
| **Durée à tenir** — 1,2 s de superposition | la segmentation se trompe parfois d'une fenêtre : un claquement, une syllabe explosive. Une mesure isolée ne met pas en pause |
| **Ce qui est capté pendant la pause est GARDÉ** | qui coupe a commencé à parler avant qu'on se taise. Jeter ce début perdrait ses premiers mots |
| **Silence d'amorçage après coupure** — 2,5 s | qui vient de couper marque une pause pour formuler. Sans cette tolérance, le segment se refermait sur ses deux premiers mots, et le reste formait un second tour — donc **deux réponses**, lues l'une par-dessus l'autre |
| **Refroidissement** — 1,5 s | le micro réentend la phrase rejouée et repause aussitôt : pause / reprise / pause en boucle |
| **Plafond de fausses alertes** — 2 par tour | au-delà, la pause réflexe est coupée pour le reste du tour ; la coupure ferme, elle, reste active |
| **Une pause n'est PAS un silence** | la pause arrête la lecture, donc l'assistant *paraît* silencieux — et le seuil de coupure tombait de 3 s à 1,2 s, que la parole en cours franchissait aussitôt. Tant que la pause tient, l'assistant **garde** la parole |

### 6.3 Et au casque, la pause n'a plus d'objet

Elle sert à **défaire un mélange**. Au casque, il n'y en a pas : la fenêtre est
déjà propre, la voix est déjà mesurable. Mettre en pause pour vérifier ce qui
est établi n'ajouterait qu'un délai avant de rendre la parole à quelqu'un qui
l'a demandée.

Au casque, la preuve n'est donc plus la superposition — qui ne se produira
jamais — mais **la reconnaissance d'une voix du carnet portant le droit
d'interrompre**, tenue la même durée. Et la coupure est alors **directe**.

Deux régimes, une seule durée :

| | Haut-parleur | Casque |
|---|---|---|
| Preuve | superposition de voix | voix du carnet **avec autorité** |
| Durée | 1,2 s | 1,2 s |
| Effet | **pause**, puis coupure si la fenêtre propre confirme | **coupure directe** |

---

## 7. Mesuré sur la vraie chaîne

Bornes rendues par `segmentation-3.0`, résolution 17 ms :

```
--- A 2 s | A+B 1 s | B 2 s   (5,0 s → 31 ms) ---
   0.00 → 2.00   loc1                  borne exacte
   2.00 → 3.16   COLLISION loc1+loc2   chevauchement exact
--- une voix seule 4 s   (15 ms) ---
   0.00 → 4.00   loc1                  aucune borne inventée
--- relais net A puis B   (16 ms) ---
   0.00 → 0.96   loc1
   0.96 → 1.18   COLLISION loc1+loc2   il voit même la jointure
   1.18 → 2.00   loc2
```

*Éprouvé sur signaux synthétiques : bornes, coût et plomberie validés ;
justesse sur voix réelles non mesurée.*

### 7.0 Le trou : on transcrit AVANT de savoir qui parle

**À dire franchement, parce que c'est probablement le défaut de conception le
plus lourd du pipeline actuel.**

L'ordre est le suivant :

```
   segment fermé
        │
        ▼
   Whisper ────────────► UN bloc de texte, pour tout le segment
        │
        ▼
   segmentation + empreintes ──► on découvre qu'il y avait DEUX voix
        │
        ▼
   attribution ────────► tout le bloc va à la voix DOMINANTE
```

Quand deux personnes ont parlé dans le même segment, **l'une reçoit les mots de
l'autre.** Le système sait pourtant, à ce moment-là, où chacune parlait — à
17 ms près — mais le texte est déjà d'un seul tenant et rien ne permet plus de
le redécouper : Whisper rend une chaîne, pas des mots horodatés.

Ce qu'il faudrait, vraisemblablement : **découper d'abord, transcrire ensuite**,
une passe par plage exclusive.

Les obstacles, et ce qu'ils valent vraiment après examen :

**1. L'ordre est contraint par le détecteur de fin de tour.** C'est le vrai
obstacle, et c'est un cercle : il juge si la phrase est finie *sur le sens*,
donc sur du texte. Il faut transcrire **pendant** la phrase pour décider de la
fermer — la transcription précède donc nécessairement la fermeture du segment,
et donc l'attribution.

**2. « Whisper est moins bon sur des fragments » — argument à relativiser.**
C'est vrai d'une coupe arbitraire, pas d'une coupe sur une **frontière de
locuteur**. Le contexte sert à Whisper de deux façons, et les deux
s'affaiblissent précisément là :

- *acoustiquement*, une voix nouvelle au milieu de l'audio est plutôt une gêne
  qu'une aide — le modèle doit s'adapter en cours de route, et c'est là qu'il
  escamote ou brouille des mots ;
- *linguistiquement*, un locuteur qui prend la parole commence en général une
  phrase neuve ; la continuité de sujet subsiste, mais elle est faible.

Découper sur les frontières pourrait donc transcrire **mieux**, pas moins bien.
Et si la continuité de sujet manque, le contrat de transcription porte déjà une
`amorce` — le texte du tronçon précédent peut servir d'amorçage linguistique
sans rien coûter d'acoustique.

**3. N passes coûtent N fois — mais N vaut presque toujours 1.** Mesuré : 2 à
11 s par passe selon la qualité du signal. Or le nombre de passes est le nombre
de tours de parole *dans un même segment*, c'est-à-dire **un** dans le cas
ordinaire — un segment n'est fermé que par un silence de fin de phrase, et deux
personnes ne s'y relaient pas souvent. Le surcoût ne se paie donc que dans le
cas rare : celui où, aujourd'hui, on produit un résultat **faux**.

Une piste subsiste pour éviter même ce surcoût : `word_timestamps` de
faster-whisper rendrait des mots horodatés, qu'on répartirait sur les plages
**sans re-transcrire**. Non éprouvée, coût non mesuré.

**Question ouverte.** Le cercle du point 1 est-il contournable — par exemple en
n'interrogeant le détecteur de fin de tour que sur la plage du locuteur
courant ? Ou faut-il accepter de transcrire deux fois : une passe grossière
pour décider de fermer, une passe par plage pour attribuer ?

### 7.1 Comment on NOMME les voix d'une collision — et quand on ne peut pas

La segmentation ne rend pas des identités : elle rend des **indices locaux**,
`loc1`, `loc2`, valables pour ce segment-là. Leur seule vertu — mais elle est
décisive — c'est d'être **cohérents d'un bout à l'autre du segment** : le
`loc1` de la seconde 1 est le même que celui de la seconde 4.

D'où le chaînage :

```
   0.00 → 2.00   loc1                  ← zone EXCLUSIVE : embeddable
   2.00 → 3.16   loc1 + loc2           ← zone MÊLÉE : rien n'y est embeddable
   3.16 → 5.00   loc2                  ← zone EXCLUSIVE : embeddable
```

1. Pour chaque locuteur local, on concatène **ses zones exclusives** — celles
   où lui seul parle — et l'on en tire **une** empreinte, sur plusieurs
   secondes plutôt que sur une fenêtre isolée.
2. On la nomme par contraste contre le carnet : `loc1 → Gauthier`,
   `loc2 → Marie`.
3. La zone mêlée porte l'étiquette `{loc1, loc2}` : on **reporte** les noms
   trouvés ailleurs, et l'on peut écrire `[collision entre Gauthier et Marie]`.

**On ne mesure jamais la zone mêlée. On la nomme par report.**

#### Les trois cas où l'on ne peut pas

| Situation | Ce qu'on peut dire |
|---|---|
| un `loc` n'apparaît **que** dans du chevauchement — jamais seul | `[collision entre Gauthier et quelqu'un]` |
| ses zones exclusives totalisent **moins de 0,5 s** | idem : l'empreinte serait instable, donc pas d'empreinte |
| aucun des deux n'a de zone exclusive | `[collision]`, sans plus |

Un cas se nomme toujours à moitié gratuitement : **pendant que la synthèse lit
sur haut-parleur, l'un des deux EST l'assistant** — par construction, pas par
mesure. Reste à nommer l'autre, s'il a parlé seul quelque part.

#### La limite qu'il faut connaître

La cohérence des indices locaux vaut **à l'intérieur d'une fenêtre du modèle**
(10 s nativement). Au-delà, rien ne garantit que le `loc1` de la première
fenêtre soit le `loc1` de la seconde — c'est le problème classique de
permutation entre fenêtres, que le pipeline complet résout par un regroupement
global qu'on n'utilise pas.

Nos segments sont bornés à 15 s. Au-delà de 10 s, le chaînage ci-dessus n'est
donc plus garanti, et il faudrait ré-apparier les indices — vraisemblablement
par leurs empreintes, ce qui referme la boucle. **Point non traité, et c'est
une des questions ouvertes.**

---

## 8. Les réglages existants

Tous relus à chaque tour, aucun recopié au démarrage.

### Reconnaissance

| Clé | Défaut | Rôle |
|---|---|---|
| `new_voice_max_similarity` | 0,15 | **le** seuil qui refuse — en deçà, voix inédite |
| `user_similarity_min` | 0,45 | signale une voix *atypique* ; **ne refuse rien** |
| `speaker_window_ms` | 900 | fenêtre d'analyse |
| `speaker_pair_contrast` | 2,0 | **α** — exigé = `(1 − sim(A,B)) / α` |
| `speaker_switch_margin` | 0,10 | écart franc ⇒ bascule (suivi en ligne) |
| `speaker_switch_votes` | 2 | fenêtres concordantes pour changer |
| `new_voice_votes` | 3 | fenêtres avant de déclarer un inconnu |
| `speaker_inertia` / `_tau_s` | 0,12 / 1,5 s | prime au locuteur courant, décroissante |
| `speaker_carryover` | 0,10 | prime au locuteur du tour précédent |

Les deux premiers ne font **pas** le même métier, et les confondre coûte cher.

### Écho, superposition, sortie audio

| Clé | Défaut | Rôle |
|---|---|---|
| `sortie_audio` | `auto` | `auto` / `haut-parleur` / `casque` |
| `echo_veto_similarity` | 0,40 | au-dessus, c'est notre écho |
| `echo_guard_s` | 1,5 s | traîne où l'écho reste possible |
| `echo_durcissement` | 1,3 | exigence × pendant que la synthèse parle |
| `echo_text_overlap` | 0,70 | part des mots qui trahit l'écho, sans empreinte |
| `echo_accumul_max_s` | 3,0 s | jusqu'où la fenêtre s'allonge quand on doute |
| `echo_part_lecture` | 0,50 | part d'une lecture reconnue ⇒ « haut-parleur » |
| `overlap_min` | 0,30 | part de trames à deux voix valant superposition |
| `overlap_hold_ms` | 1200 | durée à tenir avant d'interrompre |
| `overlap_smoothing_s` | 0,15 | tranche minimale d'un tour de parole |
| `bargein_contrast_margin` | 0,14 | marge du duel écho ↔ utilisateur |

### Découpe et barge-in

| Clé | Défaut | Rôle |
|---|---|---|
| `vad_threshold` | 0,50 | seuil de parole |
| `silence_ms` | 1500 | silence qui ferme une phrase |
| `min_speech_ms` / `_hard_ms` | 400 / 150 | plancher normal / plancher dur |
| `eou_threshold` | 0,01 | p(phrase finie) |
| `eou_patience_ms` | 2500 | prolongation quand la phrase hésite |
| `eou_max_prolongations` | 3 | combien de fois on la renouvelle |
| `segment_max_ms` | 15000 | borne dure d'un segment |
| `bargein_pause_ms` | 700 | pause réflexe |
| `bargein_min_speech_ms` | 3000 | coupure ferme, assistant parlant |
| `bargein_silent_min_ms` | 1200 | coupure, assistant silencieux |
| `bargein_pause_cooldown_ms` | 1500 | anti-oscillation |
| `bargein_max_false_pauses` | 2 | plafond de fausses alertes par tour |
| `bargein_tail_patience_ms` | 2500 | silence toléré juste après une coupure |

---

## 9. Ce qui est déjà en place

- **Segmentation avant nommage** : les zones exclusives de chaque voix locale
  sont concaténées, et l'on tire **une** empreinte sur plusieurs secondes
  plutôt que sur une fenêtre isolée.
- **L'exigence `sep(A,B)/α`** en une seule porte, `Suivi.doute_entre()`, avec
  une tolérance de 1e-9 — les scores viennent de soustractions de flottants, et
  `0,70 − 0,40` ne vaut pas `0,65 − 0,35` au dernier bit.
- **Le doute renvoie au contexte** puis à l'accumulation (fenêtre bornée à 3 s).
- **Le plancher** : `argmax` seul ne conclut pas ; être le plus proche ne fait
  pas être le bon.
- **La limite se dit** : le carnet marque les couples confondables et nomme la
  conséquence quand les rôles diffèrent.
- **Filet par le texte** : ce qu'on vient de dire ne repart pas au modèle,
  indépendamment de toute empreinte.

---

## 10. Les questions ouvertes

### Réglées par le § 12 — on ne les rouvre que si l'on voit un défaut

| Question | Réponse retenue |
|---|---|
| Quand envoyer à pyannote ? | **Jamais à la demande** — en continu, métronome |
| Deux régimes ou un seul ? | **Ni l'un ni l'autre** : un rythme de mesure, cinq patiences de lecture |
| Comment reporter le résiduel ? | **Ni score ni vraisemblance** : on ré-mesure sur l'union des zones. L'accumulation vit dans l'espace du SIGNAL |
| Que faire de la zone mêlée ? | Trois usages, pas un de plus (§ 12.4). Ne pas l'embedder |
| Ré-apparier au-delà de 10 s ? | **Co-activation sur les trames partagées**, assignation hongroise. Aucune empreinte, donc pas de circularité |
| Quelle limite d'accumulation ? | Le segment (15 s). Dedans, on conclut dès que le meneur bat chaque poursuivant |

### Réglées par le § 14 — seconde salve

| Question | Réponse retenue | Où |
|---|---|---|
| L'inconnu, sans empreinte, contre quoi ? | **Score épinglé** `s_unk(A) = max sim(A,B)` — les similarités mutuelles du carnet SONT des scores d'imposteur | § 14.1 |
| Le cercle du détecteur de fin de tour | **Sondes** : décodage court de la queue du locuteur courant. Le streaming devient une optimisation, pas un prérequis | § 14.2 |
| L'ancre TTS, et le cas à deux `loc` | Accord **bilatéral** — actif pendant ET silencieux dans les creux. Deux `loc` qui collent, c'est une superposition : le § 6 tire, la pause nettoie | § 14.3 |
| Le métronome au silence | **Cadencé par le signal**, pas par l'horloge. Coût nul au silence | § 14.4 |
| Le chemin critique casque | La pause retrouve un objet : **acheter du temps d'accumulation**, réversiblement | § 14.5 |

### Restées ouvertes

Aucune de fond. Restent trois **mesures** (§ 13) sans lesquelles rien ne se
câble, et trois **points de conception** soulevés au § 14.6 — propriété du VAD
contre la carte, artefacts de jointure, et règle d'irrévocabilité — qui sont
des décisions à prendre, pas des questions à poser.

---

## 11. Contraintes non négociables

- **Le rôle n'entre jamais dans l'attribution.** Attribuer à qui a les droits
  fabriquerait les droits qu'on voulait vérifier.
- **Une empreinte sous 0,5 s n'est pas fausse, elle est instable.** En deçà, la
  réponse est « je ne sais pas ».
- **« Je ne sais pas » et « zéro » ne se confondent pas.** L'un laisse douter,
  l'autre affirme une mesure.
- **Rien ne s'exécute dans le rappel audio** au-delà de quelques ms : le fil de
  capture ne doit pas décrocher, sinon le pilote jette de l'entrée.
- **Le carnet ne garde que des vecteurs.** Aucun audio d'enrôlement ne touche
  le disque — c'est la promesse faite à qui accepte d'être reconnu.
- **On segmente avec pyannote, on nomme avec le carnet.** Aucune découverte
  automatique de locuteurs : une identité s'enrôle, elle ne se devine pas.
- **Le monde est ouvert, le carnet est fermé.** En open space, la plupart des
  voix entendues ne sont dans aucun carnet et n'y seront jamais. « Personne de
  connu » est une réponse ordinaire, et elle doit rester atteignable.

---

## 12. L'approche retenue — le métronome et la carte

*Proposée en réponse à la première version de ce document, et adoptée. Non
encore implémentée.*

### 12.1 Le renversement

La question « quand envoyer à pyannote ? » était mal posée. **On ne l'envoie
jamais à la demande : on le fait tourner en continu.**

Une fenêtre glissante de **10 s** — la fenêtre native du modèle — relancée à
pas fixe. Chaque passe produit une **carte** de l'audio récent : zones
exclusives, zones mêlées, indices locaux. Toujours mesurée avec 10 s de
contexte derrière elle.

**Le problème du chunk isolé disparaît par construction.** On ne « décide plus
d'accumuler » : aucune mesure n'est jamais faite sur un fragment seul. Le
principe du § 4 est satisfait sans qu'il ait à être appliqué.

L'argument est économique : 31 ms pour 5 s ⇒ ~60 ms pour 10 s, toutes les
600 ms — de l'ordre de **10 % d'un cœur**, en permanence. *(À vérifier en
contention : voir § 13.)*

### 12.2 Un producteur, cinq lecteurs

C'est la réponse au dilemme « deux régimes ou un seul » : **ni l'un ni
l'autre.** On sépare deux choses qu'on confondait :

- **le rythme de MESURE** — unique, le métronome ;
- **la patience de LECTURE** — propre à chaque décision.

| Décision | Ce qu'elle lit de la carte |
|---|---|
| Barge-in | le **bord droit**, fraîcheur ≤ un pas |
| Veto d'écho | la **tranche** où la synthèse jouait |
| Attribution | la **carte entière**, à la fermeture du segment |

Mêmes mesures, latences différentes. **L'asymétrie des coûts d'erreur du § 3
vit dans les seuils de lecture, pas dans le calendrier de mesure.**

### 12.3 Le raccommodage entre fenêtres — sans circularité

C'était la question 6 de la première version, et elle butait : ré-apparier les
indices locaux par les empreintes referme la boucle sur ce qu'on cherche à
établir.

Avec un pas court, deux fenêtres consécutives partagent ~9,4 s d'audio. On
apparie les indices **par accord de co-activation sur les trames partagées** —
qui parlait quand — par assignation hongroise. **Aucune empreinte n'entre en
jeu.** C'est l'approche de la diarisation en ligne (diart, Coria et al.).

Un `loc` qui n'a pas 0,5 s de parole dans la zone partagée ne s'apparie pas :
il devient un indice neuf, et retombe dans les trois cas du § 7.1.

**Et l'ancre qui vaut plus que le reste :** pendant une lecture sur
haut-parleur, le `loc` dont l'activité colle au **planning de la synthèse** est
l'assistant — par construction, pas par mesure. On sait exactement quand le
lecteur jouait. Le raccommodage transporte cette ancre de fenêtre en fenêtre :
à l'instant d'une collision, on sait déjà lequel des deux est nous, et les
zones exclusives de l'autre s'accumulent pour le nommer.

Cela fonctionne **avant même** qu'une empreinte d'assistant ait été apprise.

### 12.3 bis — Ce que la carte vaut AU CASQUE

**À instruire, parce que c'est le cas qu'on privilégie** (§ 1) et que la
proposition s'appuie beaucoup sur un signal qui n'y apparaîtra jamais.

Au casque, la superposition ne se produit pas : la synthèse n'entre pas dans le
micro, et un voisin est trop atténué pour se mêler à la voix proche. La carte
perd donc son usage le plus spectaculaire — mais elle en garde deux, et il
faut dire lesquels valent encore quelque chose :

| Apport de la carte | Au casque |
|---|---|
| Preuve « on nous coupe » par superposition | **inutilisable** — jamais déclenchée |
| Bornes de locuteur à 17 ms | **conservé** — c'est ce qui permet de découper un segment à deux voix |
| Zones exclusives pour empreinter proprement | **conservé, et c'est l'essentiel** — l'empreinte se prend sur plusieurs secondes de voix seule au lieu d'une fenêtre fixe |
| Ancre de l'assistant par le planning TTS | **sans objet** — il n'est pas dans le signal |
| Mesure en continu avec 10 s de contexte | **conservé** — le chunk isolé disparaît quel que soit le régime |

Deux questions en découlent :

1. **Le métronome se justifie-t-il encore ?** Ses deux apports restants —
   bornes et zones exclusives — ne servent qu'à la fermeture du segment, qui
   n'est pas pressée. Faut-il alors mesurer en continu, ou une seule passe à la
   fermeture suffit-elle au casque ? Le coût du § 13.2 ne se paierait plus.
2. **Sur quoi repose alors le barge-in ?** Sur la seule reconnaissance d'une
   voix du carnet autorisée, tenue 1,2 s — donc entièrement sur la règle du
   doute (§ 5) et sur la qualité du carnet. **C'est le chemin critique du cas
   principal, et c'est celui qui a le moins de garde-fous.**

### 12.4 Ce que la zone mêlée sert — et rien de plus

1. **Preuve** qu'il y a deux voix — le déclencheur du barge-in.
2. **Bornes à 17 ms** qui purifient les zones exclusives voisines.
3. **Plafond de confiance** quand le ratio mêlé / total d'un segment est haut.

**On ne cherche pas à l'embedder.** Jamais.

### 12.5 Whisper suit la carte, pas le micro

Le flux vers Whisper part en retrait d'un **horizon de validation** : une trame
est validée quand **deux passes successives lui donnent la même étiquette** —
la philosophie `votes = 2` appliquée aux trames. On pousse les zones validées,
découpées aux changements de locuteur (chaque bascule = *flush*), zones mêlées
bornées et rendues `[collision entre X et Y]`.

La découpe des **phrases** ne bouge pas : VAD + fin de tour ferment le segment
comme aujourd'hui ; le flux Whisper vit à l'intérieur.

Symétrie notable avec `whisper_streaming` (LocalAgreement-2 : on valide le
texte quand deux décodages concordent) — **même principe aux deux étages**,
trames et tokens.

> **C'est aussi ce qui referme le cercle du § 7.0**, et ce n'était pas dit
> explicitement. Le cercle était : le détecteur de fin de tour a besoin de
> texte, donc la transcription précède l'attribution, donc on ne peut pas
> découper par voix. En flux, le texte arrive progressivement **et déjà découpé
> aux frontières de locuteur** — le détecteur peut être nourri du texte du
> locuteur courant, sans passe séparée.
>
> **Mais seulement si le streaming est payable.** Il re-décode de l'audio
> chevauchant : **3 à 5× le coût du batch**. Sur un modèle qui met déjà 11 s
> sur du signal difficile, ce n'est pas acquis. Repli explicite : garder le
> batch — **la carte ne dépend pas du mode Whisper.**

Gain concret si ça passe : `echo_text_overlap` peut tirer **en cours de
lecture** au lieu d'attendre 2 à 11 s.

### 12.6 Le bilan en paramètres

C'est ce qui emporte l'adhésion : **zéro réglage libre neuf, et deux de
moins.**

| | Origine |
|---|---|
| `fenetre_carte` = 10 s | **mesurée** — fenêtre native du modèle, pas un réglage |
| `pas_carte` = `overlap_hold_ms / 2` = 600 ms | **dérivé** — deux mesures concordantes dans la durée à tenir |
| horizon Whisper = 2 pas = `overlap_hold_ms` | **dérivé** du précédent |
| plancher d'appariement = 0,5 s | constante d'instabilité **déjà présente** |
| ~~`speaker_window_ms`~~ (900) | **disparaît** — l'empreinte se prend sur les zones exclusives concaténées |
| ~~`echo_accumul_max_s`~~ (3,0) | **absorbé** par l'horizon + le segment |

Le § 8 maigrit au lieu de grossir.

---

## 13. Ce qui doit être MESURÉ avant de câbler

Rien de ce qui précède ne doit porter de droits avant que ces trois chiffres
existent. Nos mesures actuelles sont sur **signaux synthétiques** : bornes,
coût et plomberie validés, **justesse sur voix réelles non mesurée**.

1. **Le taux de FAUSSES COLLISIONS sur le vrai poste.** C'est le chiffre qui
   décide de tout, parce que c'est lui qui déclenche les pauses. Open space
   réel : micro réel, distance réelle, clim, claviers, collègue à trois mètres.
   Si une fausse collision sur dix suffit à interrompre la synthèse, le
   mécanisme sera insupportable avant d'être utile.
2. **Le coût du métronome EN CONTENTION.** Les 60 ms toutes les 600 ms tournent
   sur le fil de travail — celui qui fait aussi tourner Whisper, mesuré de 2 à
   11 s. Ce n'est pas 10 % d'un cœur libre, c'est 10 % d'un cœur déjà chargé.
   À mesurer, pas à supposer.
3. **Le coût réel du streaming Whisper** sur ce poste — désormais moins urgent,
   puisque le § 14.2 le ramène au rang d'optimisation.
4. **La durée d'une SONDE** — un décodage court de la queue du locuteur
   courant. Elle conditionne le § 14.2 : l'instant de tir vaut
   `silence_ms − p95(durée_sonde)`, donc si la sonde est lente, la fermeture
   part trop tôt ou n'arrive pas à temps.
5. **Le décalage de capture** entre ce que le lecteur joue et ce que le micro
   entend — mesuré une fois au démarrage par corrélation croisée. Il
   conditionne l'ancre du § 14.3 : un accord trame à trame calculé sur des
   chronologies décalées ne veut rien dire.

Ordre de portage suggéré : **la carte d'abord** (elle ne dépend de rien et
remplace des mécanismes existants), **le raccommodage ensuite**, **le streaming
en dernier** — et seulement si le point 3 le permet.

### 13 bis. Comment chiffrer une proposition

Pour qu'on puisse trancher sans essayer, dis pour chaque idée :

| | |
|---|---|
| **Ce qu'elle apporte** | et dans quel régime — casque, haut-parleur, ou les deux |
| **Ce qu'elle coûte** | en ms par unité de travail, et **à quelle fréquence** |
| **Ce qu'elle remplace** | un mécanisme retiré vaut mieux qu'un mécanisme ajouté |
| **Ce qu'elle ajoute en réglages** | zéro est l'objectif ; négatif est un bon signe |
| **Ce qu'on perd si elle échoue** | et si le repli est propre |

Un coût **permanent** pour un bénéfice **occasionnel** est le mauvais profil —
sauf s'il remplace quelque chose. Un coût qu'on peut n'engager **que dans le
cas rare** est presque toujours acceptable, même s'il est élevé : c'est
exactement le raisonnement qui rend la transcription par voix payable (§ 7.0,
`N` vaut 1 dans le cas ordinaire).

Et un gain qu'on ne sait pas chiffrer n'est pas un gain : c'est un pari.

---

## 14. Les solutions retenues

*Réponses aux questions du § 10, dans l'ordre de leur poids une fois posé que le
**casque est le cas principal**. Non encore implémentées.*

### 14.1 L'inconnu : un candidat à score ÉPINGLÉ

L'inconnu n'a pas d'empreinte — mais il a un **score attendu**, et nous l'avons
déjà mesuré sans le savoir.

**Les similarités mutuelles du carnet SONT des scores d'imposteur.** `sim(A,B)`
pour `A ≠ B`, c'est exactement « une autre personne, à travers cette chaîne de
capture ». D'où :

```
s_unk(A) = max        sim(A, B)          ← par voix, calculé au démarrage
              B ≠ A

duel A ↔ inconnu :   gain  = sim(A,V) − s_unk(A)
                     exigé = (1 − s_unk(A)) / α
```

**Même formule qu'entre deux voix du carnet.** L'inconnu entre dans le tournoi
sans règle spéciale : il gagne quand, en meneur, il bat chaque voix du carnet à
cette règle ; entre les deux, c'est un doute ordinaire qui part en
accumulation.

`max` plutôt que moyenne, et c'est un choix de coût assumé : l'erreur chère est
le **faux accept** — un passant qui reçoit des droits. On fait donc scorer
l'inconnu haut.

**Trois limites à dire :**

- Un étranger peut ressembler à A plus que quiconque du carnet. Résiduel
  assumé, même statut que le § 5.3 — borné par l'accumulation et par les rôles.
- **Carnet à une seule voix** : aucune paire à mesurer. La constante 0,15
  devient l'origine de repli, arbitraire assumée.
- **Interdit de « raffiner » `s_unk` en stockant les vecteurs des voix
  rejetées.** Ce serait découvrir des identités sans consentement (§ 11).

`new_voice_max_similarity` devient le plancher dur de secours — ou disparaît.

### 14.2 Le cercle EOU : des SONDES, pas du streaming

**On découple les deux usages de Whisper.** Décider de fermer et transcrire
pour attribuer n'ont ni le même budget ni la même exigence de qualité — les
confondre était le cercle.

**Fermer : une sonde.** Au candidat-silence, un décodage court de la queue —
et grâce à la carte, **de la queue du locuteur courant seulement**, ses plages
exclusives.

> C'est la réponse à la sous-question du § 7.0 : *oui*, le détecteur de fin de
> tour peut n'être nourri que du texte du locuteur courant. **La carte est ce
> qui le permet.**

- Coût : ~1 sonde par phrase, +1 par prolongation EOU.
- Instant de tir **dérivé, pas réglé** : `silence_ms − p95(durée_sonde)`, la
  durée de sonde étant mesurée au démarrage. La réponse arrive avant l'échéance
  de 1,5 s **par construction**.

**Attribuer : après fermeture, selon la carte.**

| Carte | Traitement | Coût |
|---|---|---|
| un seul `loc` — cas ordinaire | une passe pleine | **identique à aujourd'hui** |
| plusieurs `loc` | une passe par plage exclusive, amorce chaînée ; zones mêlées rendues `[collision entre X et Y]` | `N−1` passes de plus |

Le surcoût ne se paie que là où le résultat actuel est **faux**. C'est le bon
profil du § 13 bis.

**`word_timestamps` : pour l'affichage, pas pour des droits.** L'alignement par
attention croisée donne ±100–200 ms contre des frontières à 17 ms, et il dérive
sur le bruit. Or le mot qu'il place mal est précisément le **mot-frontière** —
souvent le premier mot de l'interrupteur.

Le streaming LocalAgreement redevient une **optimisation de la sonde**, pas un
prérequis : le cercle est dissous sans lui.

### 14.3 L'ancre TTS : l'accord BILATÉRAL

**La métrique.** Accord binaire par trame entre `activité(loc)` et
`état(lecteur)`, sur la fenêtre, après correction d'un **décalage de capture**
mesuré une fois au démarrage (corrélation croisée).

**Le discriminant n'est pas « actif pendant la lecture ».** C'est *« actif
pendant, ET silencieux dans les CREUX du lecteur »*. Le planning connaît
exactement ses inter-phrases et ses virgules ; un humain qui parle par-dessus
n'épouse pas ces creux-là.

Ancre affirmée quand l'accord du meneur franchit `echo_part_lecture` — réglage
**réutilisé**, c'est la même sémantique : la part d'une lecture où l'on se
reconnaît — et qu'il bat le second.

**Et le cas « deux `loc` collent au planning » n'est pas un échec d'ancre.**
Deux `loc` actifs pendant la lecture, *c'est* une superposition pendant
lecture : le verdict sans seuil du § 6 tire, la pause nettoie, et l'ancre se
relit sur la fenêtre propre. **On n'a jamais besoin de départager l'ancre dans
la bouillie.**

Bonus : les zones exclusives du `loc` ancré **amorcent l'empreinte de
l'assistant**. L'ancre enseigne, `echo_veto_similarity` prend le relais.

### 14.4 Le métronome cadencé par le SIGNAL, pas par l'horloge

Il ne tourne que s'il y a de quoi cartographier : parole vue par le VAD dans la
fenêtre, ou synthèse jouant en haut-parleur. Réveil sur la première trame VAD
avec **passe immédiate**, sans attendre le tick, puis cadence normale.

**Rien n'est raté** : la segmentation est rétrospective sur le tampon
circulaire — les 10 s sont en RAM quoi qu'il arrive, et la première passe voit
le début *et* le pré-roll.

**Coût au silence : zéro.**

> Et cela répond au § 12.3 bis-1 : au casque, le métronome ne coûte que pendant
> qu'on parle au micro — précisément quand il sert.
>
> **Une passe unique à la fermeture ne suffit pas**, parce que le barge-in
> exige d'identifier en direct. Identifier sur des trames non vérifiées par la
> carte, c'est mesurer sur un mélange possible **sans le savoir** : un voisin
> qui bave dans le micro-casque corrompt l'empreinte en silence.
>
> **La carte reste l'instrument du « quand faire confiance à la mesure », même
> quand elle ne voit jamais de collision.**

### 14.5 Le chemin critique casque : la pause RETROUVE un objet

Le § 6.3 dit « au casque, la pause n'a plus d'objet ». C'est vrai pour le
**dé-mélange**, et faux pour son autre vertu : **acheter du temps
d'accumulation, réversiblement.**

Échelle à deux marches, entièrement héritée :

| Instant | Condition | Geste |
|---|---|---|
| avant 700 ms | certitude | **coupure directe**, comme spécifié |
| `bargein_pause_ms` = 700 ms | meneur = voix autorisée, mais **encore en doute** | **pause réflexe** |
| `overlap_hold_ms` = 1,2 s tenue | doute **levé** | coupure ferme |

Pendant la pause, l'utilisateur continue de parler dans un micro **propre** :
l'union des zones grossit, et le doute se lève. Le pas de 600 ms donne
exactement les **deux mesures concordantes** dans la durée à tenir.

Coût d'une erreur : 1,5 s — plafonné, refroidi. **Les garde-fous du § 6.2
viennent gratis**, y compris « une pause n'est pas un silence ».

Le chemin critique gagne la réversibilité qui lui manquait, **sans un réglage
de plus**.

### 14.6 Trois choses qu'on n'avait pas vues

**Deux détecteurs de parole coexistent désormais** — Silero et la segmentation
— et ils divergeront aux bords. **Trancher la propriété maintenant**, sinon
c'est un conflit silencieux :

| Qui possède quoi | |
|---|---|
| le **VAD** | le cycle de vie du segment (fil audio) |
| la **carte** | les zones (fil de travail) |
| et les zones sont **rognées aux bornes du segment** pour la transcription | |

**La concaténation physique des zones fabrique des artefacts aux jointures** —
des transitions que le modèle d'empreinte n'a jamais vues. Préférer la
**moyenne des empreintes par zone, pondérée par durée** : équivalente en
cosinus, sans collage.

**La carte réécrit le passé** — c'est sa nature — donc il faut une **règle
d'irrévocabilité** : une décision prise ne se rétracte pas ; un changement
d'étiquette au-delà de l'horizon de validation se **journalise et ne s'exécute
pas**. Sans cette règle, le système se dédira un jour à voix haute.

### 14.7 Le bilan, au format du § 13 bis

| Idée | Apporte (régime) | Coûte | Remplace | Réglages | Repli |
|---|---|---|---|---|---|
| **Inconnu épinglé** `s_unk` | doute gradué avec l'inconnu (les deux) | ~0 — des scalaires au démarrage | re-dérive `new_voice_max_similarity` | **0** | plancher dur actuel |
| **Sondes + passes par plage** | fermeture sans streaming, texte par voix (les deux) | 1 sonde/phrase (à mesurer) ; `N−1` passes, cas rare | le streaming comme prérequis | **0** — instant de tir dérivé | bloc unique, collision signalée |
| **Ancre par accord bilatéral** | écho sans empreinte, amorçage de l'empreinte assistant (haut-parleur) | ~0 — comparaison de bitmaps | le mécanisme de constat auto | **0** — réutilise `echo_part_lecture` + lag mesuré | veto texte, puis empreinte d'écho |
| **Métronome cadencé signal** | coût nul au silence (les deux) | inchangé en parole | le métronome horloge | **0** — le VAD existant | horloge pure |
| **Pause d'accumulation casque** | réversibilité sur le chemin critique (**casque**) | 1,5 s par fausse alerte, plafonné | rien — étend l'existant | **0** | coupure directe actuelle |

### 14.8 Ordre de portage

Celui du § 13, avec **une insertion** :

1. **L'inconnu épinglé** — il ne dépend de rien, il sécurise le chemin critique
   du cas principal, et il se mesure **en une matinée sur le carnet existant**.
2. La carte (métronome cadencé signal).
3. Le raccommodage entre fenêtres.
4. Les sondes et les passes par plage.
5. Le streaming — **seulement** si le § 13.3 le permet.
