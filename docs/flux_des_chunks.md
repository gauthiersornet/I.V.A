# Le flux des chunks : détecter, grouper, accumuler, attribuer

Comment une onde qui entre par le micro devient un **tour de parole**
attribué à quelqu'un et transmis au modèle — ou ne le devient pas.

Ce document est la **règle**, pas le commentaire du code. Quand les deux
divergent, c'est le code qui a tort.

Il porte deux responsabilités distinctes :

- le **flux** (§ 2, § 3, § 4) : comment les segments deviennent des tours,
  quand on décode, quand on envoie ;
- l'**attribution** (§ 5 à § 8) : qui a dit quoi dans un segment fermé.

L'attribution est une dépendance du flux : le flux l'appelle à chaque
fermeture de segment ; elle ne décide jamais d'envoyer.

---

## 0. Le principe qui gouverne tout le reste

**Rien n'est absolu, tout est par contraste.**

On ne demande jamais « cette voix ressemble-t-elle à Gauthier ? ». On demande
« de tout ce que je connais, à quoi ressemble-t-elle LE PLUS, et de combien ? ».
Un seuil fixe ne sait pas répondre à la seconde question, et c'est la seule qui
compte.

Trois conséquences, appliquées partout :

1. **Les coefficients dépendent de la situation.** Le même écart ne vaut pas la
   même chose selon que la synthèse parle ou se tait, ni selon que les deux
   voix comparées se ressemblent ou non.
2. **Le doute est une réponse.** `oui`, `non`, `je ne sais pas` — jamais deux
   valeurs là où il en faut trois. Un doute ne se convertit pas en refus.
3. **Ce qu'on ne peut pas attribuer, on le jette.** Attribuer au hasard donne
   à quelqu'un les droits d'un autre.

Et un quatrième, propre au flux :

4. **La segmentation est pilotée par l'audio, jamais par le texte.** Le texte
   ne peut qu'ajouter de la patience, jamais couper.

---

## 1. Les cinq sources d'information

Tout ce dont on dispose, et ce que chacune sait dire.

| # | Source | Ce qu'elle sait | Ce qu'elle ne sait pas |
|---|---|---|---|
| 1 | **Empreinte** (pyannote wespeaker) | à quoi un morceau ressemble | qui parle quand ça se mélange |
| 2 | **Superposition** (pyannote segmentation-3.0) | **combien** de voix portent un morceau, et **où** | lesquelles |
| 3 | **État de la synthèse** (`lecteur.parle`) | si notre propre voix est **forcément** dans le signal | rien d'autre |
| 4 | **Texte prononcé** (`_dernier_assistant`) | ce qu'on vient de dire, mot pour mot | quand on ne parle pas |
| 5 | **Continuité** (locuteur courant, silence écoulé) | qui menait la conversation | qui vient d'entrer |

La source 2 est la seule qu'un mélange de voix **ne brouille pas** : c'est pour
cela qu'elle tranche les cas où toutes les autres échouent ensemble.

Le **rôle** n'est PAS une source. Il ne doit jamais entrer dans l'attribution :
attribuer à qui a les droits, c'est fabriquer les droits qu'on voulait
vérifier.

Le **texte transcrit** n'est pas non plus une source de segmentation (§ 4.3) :
il sait dire « ce n'est pas fini », jamais « c'est fini ».

---

## 2. Le flux, de bout en bout

```
micro ──► trames de 512 ──► VAD ──► SEGMENT (fermé par silence)
                             │
                             ├──► [temps réel] surveillance barge-in        (§ 3)
                             │
                             └──► [fil de travail]
                                    attribution sur le segment (§ 5)
                                    ──► ACCUMULATEUR DE TOUR (§ 4)
                                          ──► décodage (streaming ou burst)
                                          ──► TOUR SCELLÉ ──► modèle
```

Deux chemins, deux budgets, deux décisions différentes :

- **Temps réel** (fil audio) : *faut-il interrompre la synthèse ?* Doit
  répondre en moins de 700 ms. Ne nomme personne.
- **Fil de travail** (segment fermé) : *qui a dit quoi, et le tour est-il
  complet ?* Peut prendre le temps qu'il faut.

Le segment n'est **plus l'unité qui part au modèle**. C'est l'unité de mesure ;
le **tour** est l'unité d'envoi.

### 2.1 Le tampon circulaire n'a pas d'état plein/vide

Le tampon de 10 s est un **plafond de mémoire, pas un seuil de démarrage**.
Toute passe travaille sur son contenu courant, fût-ce 400 ms de parole.
Aucun composant ne conditionne son démarrage à la durée d'audio disponible,
sauf l'attribution d'identité, qui peut s'abstenir explicitement avec motif
(bornes de niveau inconnues, aucune zone exclusive accumulée). Dans ce cas le
texte part quand même, étiqueté « locuteur en doute » : c'est l'identité qui
attend, pas la transcription.

Les 10 s servent à deux choses : le raccommodage entre fenêtres (trames
partagées) et le pré-roll rétrospectif. Rien d'autre.

`segment_max_ms` (15 s) ne fait pas traiter un bloc de 15 s d'un coup : il
force une fermeture de segment, et le segment rejoint l'accumulateur comme les
autres.

### 2.2 L'instantané : la situation se relève à la capture

*Posé le 2026-11-19.*

Une parole se juge dans la situation où elle a été **dite**, pas dans celle où
on la **traite**. Entre les deux il s'écoule d'une à plusieurs secondes — le
décodage bloque le fil qui moud, les trames s'empilent — et la synthèse a très
bien pu démarrer ou se taire entre-temps.

Chaque trame reçoit donc, **dans le rappel de capture**, une marque : *la
synthèse parle-t-elle, et depuis quand s'est-elle tue*. À la fermeture, le
segment emporte son **instantané** :

| Champ | Ce qu'il dit |
|---|---|
| `trames_synthese` / `trames` | sur quelle part du segment la synthèse jouait |
| `depuis_debut_s` | depuis quand elle s'était tue quand il a commencé |
| `on_s_entend` | haut-parleur, casque, ou pas encore établi |
| `sortie_reglee` | la sortie est-elle dite par le réglage, ou constatée |

De là sort la seule question qui compte pour l'attribution : **notre voix
peut-elle être dans ce son ?**

| Situation | Écho possible | Conséquence |
|---|---|---|
| haut-parleur, synthèse pendant le segment ou dans sa traîne (`echo_guard_s`) | **oui** | rien ne change : l'assistant concourt, l'exigence se durcit, le filet par le texte est tendu |
| haut-parleur, synthèse muette pendant tout le segment | **non** | c'est la parole dite pendant que le modèle réfléchit |
| casque, quoi que fasse la synthèse | **non** | elle ne revient jamais au micro |
| sortie pas encore établie, synthèse en jeu | **oui** | au doute, on ne renvoie pas l'écho au modèle |

Quand l'écho est impossible : **l'assistant ne concourt pas** dans le contraste
(§ 5.2), **rien ne se durcit**, et le filet par le texte (§ 6) se retire. Une
seule exception, et elle est voulue : au casque seulement *constaté*, le filet
par le texte reste tendu — si le constat est faux, c'est lui qui rattrape
l'écho que l'acoustique ne regarde plus.

Sans instantané (un banc, un écouteur conduit seul), on juge comme avant, sur
l'état du lecteur au moment du traitement.

**Chaque segment fermé laisse une ligne** — `📒 segment de N ms · situation →
sort` — quelle que soit la porte par laquelle il sort : bruit (en discret),
rien de transcrit, écho au texte, écho à la voix, voix sans la parole, rien à
livrer, remis au rassembleur. Un segment sans cette ligne n'a pas été traité.

### 2.3 Deux fils : la surveillance n'attend pas le décodage

*Posé le 2026-11-19. Réglage `veille_separee`, coché par défaut.*

Le schéma du § 2 montre deux chemins ; ils partageaient pourtant **un seul
fil**. Chaque trame passait par la surveillance, puis par l'écouteur — et
l'écouteur, à la fermeture d'une phrase, décode. Deux à onze secondes pendant
lesquelles la surveillance ne voyait plus rien, puis recevait le retard d'un
bloc. Le budget « moins de 700 ms » du temps réel ne tenait qu'entre deux
décodages.

```
capture ──► [fil RAPIDE]  détection de parole ──► surveillance barge-in (§ 3)
                 │
                 └──► [fil LENT]  marque ──► écouteur (découpage, décodage)
```

- La **détection de parole** vit sur le fil rapide, et lui seul la nourrit :
  elle garde un état d'une trame à l'autre. L'écouteur reçoit la probabilité
  déjà calculée.
- La surveillance lit la **veille** — probabilité, seuil, « quelqu'un parle
  encore » — et non l'écouteur, qui a du retard par construction.
- La **marque de capture** (§ 2.2) se range sur le fil lent, juste avant
  l'écouteur : c'est ce qui la tient alignée sur le son qu'il empile.
- La file entre les deux fils est bornée à trente secondes et jette le plus
  ancien, comme celle de la capture.

Décochée, un seul fil fait tout, comme avant.

**Non éprouvé sur du son réel** : les bancs prouvent la plomberie — la
surveillance voit toutes les trames pendant qu'un décodage bloque — pas le
comportement du barge-in en séance.

---

## 3. Temps réel : couper, ou ne pas couper

Fenêtre glissante, rognée pour tenir sous la pause réflexe
(`min(speaker_window_ms, bargein_pause_ms × 0,7)`, jamais sous 0,5 s).

### 3.1 L'ordre des questions

```
1. La synthèse parle-t-elle ?           non → aucune coupure à décider
2. Deux voix dans la fenêtre ?          oui → §3.2   COUPURE
3. Est-ce notre écho ?                  oui → RIEN
4. Qui est-ce, et a-t-il le droit ?     → §3.3
```

### 3.2 Superposition pendant la synthèse ⇒ coupure

**L'une des deux voix est forcément la nôtre**, puisque nous lisons. Donc
l'autre est quelqu'un, et ce quelqu'un nous coupe.

C'est le seul raisonnement de toute la chaîne qui ne dépende d'aucune
ressemblance — et c'est pour cela qu'il vaut là où l'empreinte ne vaut plus
rien.

Le morceau mêlé sert **à cette décision et à rien d'autre** : il ne nomme
personne.

> Réglage : `overlap_min` (0,3) — part des trames à deux voix qui vaut
> superposition.

### 3.3 Le droit de couper, et pourquoi le seuil change

| Situation | Verdict | Pourquoi |
|---|---|---|
| l'assistant gagne le contraste | **non** | c'est nous |
| une voix connue, rôle ≥ interruptrice | **oui** | l'échelle des rôles |
| une voix connue, rôle < interruptrice | **non** | elle ne coupe pas |
| **inconnue, synthèse muette** | **non** | mesure propre, inconnu = aucun droit |
| **inconnue, synthèse en cours** | **doute** | voir ci-dessous |

**Le piège, et il est symétrique.** Pendant la lecture, deux situations
opposées produisent la même mesure « inconnue » :

- notre propre voix, mal captée à travers la pièce ;
- l'utilisateur qui parle **par-dessus** — la fenêtre porte les deux voix.

Aucun réglage de seuil ne les sépare, parce que le signal ne les sépare pas.
Refuser sur « inconnue » tuerait le barge-in légitime ; accepter ferait couper
l'assistant par lui-même.

**On rend donc le doute.** Le doute laisse partir la **pause réflexe**, qui est
réversible — et la pause retire notre voix du mélange. La fenêtre suivante est
propre, et c'est elle qui tranche. Si personne ne parlait, le silence rend
« fausse alerte » et la phrase se rejoue depuis son début.

> Réglage : `echo_durcissement` (1,3) — l'exigence pendant la lecture, en
> multiple de celle du silence.

### 3.4 Deux temps, jamais un

- **PAUSE** (≈ 700 ms de parole) — réversible, on se tait, la génération
  continue.
- **COUPURE** (≈ 3 s, ou 1,2 s si l'assistant se taisait déjà) — ferme.

Une voix sans droit d'interrompre **ne déclenche ni l'une ni l'autre**, et le
compteur de parole est remis à zéro — sans quoi le veto ne ferait que retarder
la coupure d'une image.

Au casque, la pause garde une seconde vertu : si le meneur est une voix
autorisée mais encore en doute, la pause réflexe **achète du temps
d'accumulation réversible** — l'utilisateur continue dans un micro propre,
l'union des zones exclusives grossit, le doute se lève.

---

## 4. Fil de travail : l'accumulateur de tour

Le segment est fermé et attribué (§ 5). Il ne part pas au modèle : il rejoint
le tour en cours.

### 4.1 Machine à états

```
OUVERT    : audio en cours, segments fermés arrivent et s'empilent
CANDIDAT  : silence ≥ T → délai de grâce (~500–800 ms, par locuteur)
            toute reprise audio ramène à OUVERT
SCELLÉ    : envoi au modèle. Irréversible.
```

**On ne scelle un bloc qu'après avoir vu la suite — ou son absence.** Le
silence est une suite d'un genre particulier, la suite vide ; le délai de
grâce est le temps qu'on accepte d'attendre pour la voir.

**Déclencheurs de scellement**, les seuls :

- silence long — `T` modulé par le détecteur de patience (§ 4.3), plafond dur
  `T_max` qui s'impose à tout ;
- changement de locuteur (bornes du § 5.1) — ferme un sous-bloc par voix ; en
  multilocuteur, il scelle le tour seulement si le VAD s'arrête aussi.

Aucun composant textuel ne scelle ni ne coupe. Une reprise dans le délai de
grâce n'est pas une exception à rattraper : c'est un segment de plus dans un
tour encore ouvert.

Ce qu'un tour contient, il le contient en entier : si plusieurs demandes
s'enchaînent sans coupe audio, elles vont dans le même prompt et le modèle
fait le tri. Pas de détecteur sémantique de frontière entre demandes.

### 4.2 Blocs typés, deux modes de décodage

L'accumulateur porte une liste ordonnée de blocs, chacun `texte_final` ou
`audio_en_attente`, avec locuteur et motif. Ce qui distingue les modes est
**l'opération exécutée à la fermeture d'un segment** :

| Mode | À la fermeture d'un segment | Au scellement |
|---|---|---|
| **streaming** | décoder maintenant → `texte_final` | concaténer, envoyer |
| **burst** | garder l'audio → `audio_en_attente` | décoder tout d'un coup (par locuteur, blocs ≤ ~25 s), envoyer |

**Streaming** : latence minimale — au scellement, seul le dernier segment reste
à décoder. Whisper travaille sur 1–3 s.

**Burst** : justesse maximale — Whisper reçoit 5–30 s, sa fenêtre native ; les
tokens finaux sont éclairés par les phrases précédentes. Latence
proportionnelle à la longueur du tour. Mode de repli quand le matériel ne suit
pas.

**Accumulation locale en streaming.** Un segment décodé dont les derniers
tokens sont faibles (`avg_logprob` / `no_speech_prob` du dernier segment
Whisper, seuil `weak_tail_logprob` à mesurer) **et** dont le segment suivant est
du même locuteur n'est pas finalisé : son audio reste en `audio_en_attente` et
il est re-décodé fusionné avec le suivant dès que celui-ci est fermé. On itère
tant que la condition tient. C'est un burst de portée réduite à l'intérieur du
streaming, pas un mode à part.

Pourquoi ce n'est pas gratuit, et pourquoi ça compte quand même : la coupe sur
silence tombe **à l'intérieur du tour d'une même personne**, là où la
continuité linguistique est la plus forte — le cas le moins favorable au
découpage. Une coupe sur frontière de locuteur, elle, coupe là où le contexte
s'affaiblit de lui-même (§ 5.1). D'où l'`initial_prompt` et l'accumulation
locale : ils rendent au segment ce que la coupe lui a pris.

**Bascule de mode en cours de tour** : streaming → burst, on arrête de décoder
les segments qui se ferment ; burst → streaming, on vide les
`audio_en_attente` vers Whisper. Aucun bloc n'est perdu. Bascule automatique
envisageable, pilotée par le détecteur de patience : un tour qui ressemble à
une dictée passe en burst pour la suite.

### 4.3 Le détecteur de patience (RunDetector)

Optionnel, activable dans la config. Identique dans les deux modes.

Rôle unique : **patience**. Il lit le texte décodé disponible et ne peut que
dire « attends, l'utilisateur n'a pas terminé » — fin sur connecteur,
énumération ouverte, préposition en suspens, hésitation terminale, « … ». Il
rallonge `T` ; il ne peut jamais provoquer une coupe ni raccourcir `T` sous la
valeur par défaut. `T_max` s'impose à lui.

Motif : Whisper « répare » les phrases tronquées en phrases complètes
(mesuré : 1 cas sur 3 conserve les « … »). Un texte qui semble complet
n'apporte donc aucune information ; un texte qui semble inachevé est fiable.
Un détecteur de fin à 33 % ne vaut rien ; un détecteur d'inachèvement à très
peu de faux positifs vaut une seconde de patience bien placée.

En burst, il ne voit du texte que si un décodage intermédiaire est demandé ;
sinon il est inactif et seul le silence pilote.

### 4.4 Contraintes de décodage

- Découpe avec chevauchement de 200–300 ms plutôt qu'à la frontière exacte du
  silence (perte de consonnes finales, réflexe de réparation).
- `initial_prompt` : en streaming, texte des blocs finalisés du tour courant ;
  en burst, texte final du tour précédent, borné à ~200 tokens.
- Un segment se découpe en **sous-blocs par zone exclusive** (§ 5.1) avant
  décodage ; les zones mêlées ne sont pas décodées, elles sont marquées
  (§ 5.7). Ce n'est plus une retranscription : c'est la règle normale.
- Chaque décision — finalisation, mise en attente, scellement, bascule — est
  journalisée avec son motif lisible.

---

## 5. Fil de travail : qui a dit quoi

Le segment est fermé. On a tout le temps, et toute la matière.

### 5.1 On demande les BORNES au modèle, on ne les reconstruit pas

J'avais d'abord découpé le segment en morceaux d'une seconde, mesuré chacun,
puis regroupé ceux qui se ressemblaient — une diarisation à la main, avec ses
seuils et ses cas tordus. **La mesure a tranché contre cette approche.**

`segmentation-3.0` rend directement, pour tout le segment, qui parle où et où
ça se superpose :

```
--- A 2 s | A+B 1 s | B 2 s  (5,0 s → 16 ms) ---
     0.00 ->  2.00  loc1                 ← borne exacte
     2.00 ->  3.16  COLLISION loc1+loc2  ← chevauchement exact
--- une voix seule 4 s  (15 ms) ---
     0.00 ->  4.00  loc1                 ← aucune borne inventée
--- relais net A puis B  (16 ms) ---
     0.00 ->  0.96  loc1
     0.96 ->  1.18  COLLISION loc1+loc2  ← il voit même la jointure
     1.18 ->  2.00  loc2
```

**Résolution 17 ms, 15–31 ms de calcul.** Un découpage régulier tombait
forcément à côté de la frontière ; le modèle la place au bon endroit.

Ces bornes sont ce que le flux consomme : la « coupe au changement de
locuteur » du § 4.1 n'est pas inférée, elle est lue ici.

Les `locN` sont des étiquettes **locales au segment** — jamais des identités.
Nommer est le métier du carnet, pas d'un modèle qui ne l'a jamais lu.

Les tranches plus courtes que `overlap_smoothing_s` sont absorbées : le modèle
hésite d'une trame ou deux aux frontières, et prendre ces hésitations pour des
tours de parole hacherait la phrase.

**Et pourquoi pas le pipeline complet ?** Parce qu'il coûte, mesuré sur le même
poste :

| | chargement | inférence (5 s) |
|---|---|---|
| `speaker-diarization-3.1` | 22,3 s | 890–1141 ms |
| `segmentation-3.0` | 1,3 s | 15–31 ms |

~20× au chargement, ~25× par phrase — et il rendrait des locuteurs **anonymes**
qu'il faudrait de toute façon rattacher au carnet, c'est-à-dire le travail
qu'on doit faire quoi qu'il arrive.

### 5.2 Chaque voix se nomme sur TOUT ce qu'elle a dit SEULE

Pour chaque locuteur local, on concatène ses zones **exclusives** — celles où
lui seul parle — et l'on tire **une** empreinte de l'ensemble (moyenne des
empreintes par zone pondérée par durée, équivalent en cosinus, sans collage).

C'est ce qui produisait le symptôme le plus visible : *« le plus proche est
Lucas à 0,10 »* sur un segment parfaitement reconnaissable. L'empreinte n'était
pas mauvaise, elle était **courte**, et une empreinte courte n'est pas fausse :
elle est instable, ce qui est pire.

Sous une demi-seconde de parole seule, on ne nomme pas : cette voix reste
anonyme et ne pèse que par sa durée.

L'assistant concourt dans le même contraste, sans seuil particulier. S'il
gagne, c'est nous : rien ne remonte. **Il ne concourt que si sa voix peut être
dans le son** (§ 2.2) : au casque, ou synthèse muette pendant tout le segment,
il sort du lot — sinon il peut gagner une phrase où il n'était pas.

### 5.3 Combien de voix dans la phrase ?

| Constat | Conclusion |
|---|---|
| un seul locuteur local | **une voix** — la phrase entière lui revient |
| plusieurs, dont un domine | la phrase va au **plus présent** |
| plusieurs à parts trop égales | **on n'attribue pas** |
| aucune zone exclusive | tout est mêlé — **inattribuable** |

Le dernier cas mérite d'être dit : retomber sur une fenêtre unique reviendrait
à attribuer au hasard exactement le cas qu'on voulait écarter. On rend donc
« quelqu'un qu'on ne sait pas nommer », et la politique des inconnus
s'applique.

### 5.4 Quand plusieurs voix se disputent la phrase

Si aucune ne domine (`segment_min_confidence`, 0,6 du temps de parole), on
n'attribue pas. Coller un nom au tout donnerait à l'une les droits de l'autre.

**Un rejet en bloc serait pire.** Je jetais d'abord tout segment où une
superposition apparaissait : une phrase de dix secondes partait à la poubelle
parce qu'un « oui » l'avait chevauchée sur trois dixièmes. Les zones **nettes**
sont parfaitement attribuables ; seules les mêlées ne le sont pas.

### 5.5 Quand l'acoustique n'écarte plus, la CONTINUITÉ départage

Si l'écart entre les deux meilleurs candidats tombe sous la marge exigée pour
cette paire (§ 5.6), on ne tire pas à pile ou face : de deux candidats qu'on ne
sait pas séparer, **celui qui menait déjà la conversation** est le plus
probable. C'est la seule information qui reste quand la mesure n'en donne plus,
et elle ne coûte rien.

C'est ce qui règle `A ? A` : le milieu revient à A parce que A tenait la
parole, sans qu'aucun seuil de reconnaissance ait eu à trancher.

Le **niveau** est une autre preuve de géométrie, jamais d'identité : un niveau
hors des bornes de session du locuteur revendiqué amplifie le doute et peut
justifier l'exclusion ; il ne confirme jamais un nom et n'entre jamais dans un
duel de paire.

### 5.6 La marge dépend de la PAIRE

Quand il faut départager deux voix, l'écart exigé n'est pas une constante :

```
marge_exigée(A, B) = speaker_switch_margin × (1 + speaker_pair_contrast × sim(A, B))
```

Entre deux voix que tout sépare, cinq centièmes sont un écart franc. Entre deux
voix du même registre, les mêmes cinq centièmes sont du bruit. Leur appliquer
la même marge, c'est donner au bruit la valeur d'une mesure — précisément là où
la confusion coûte le plus cher.

> Réglage : `speaker_pair_contrast` (2,0). À 0, la marge redevient constante.

### 5.7 Marquer les collisions dans le texte

Les zones mêlées ne s'attribuent pas, mais elles ne disparaissent pas
silencieusement : le texte les porte.

```
Bonsoir, je voulais te demander … [collision entre l'assistant et Gauthier] … si tu peux ouvrir le fichier
```

Quand on sait nommer les deux voix, on les nomme. Pendant la synthèse, l'une
des deux est connue d'office : c'est nous.

---

## 6. Le filet par le TEXTE

Indépendant de toute empreinte, et il rattrape ce que l'acoustique laisse
passer : **on sait ce qu'on vient de dire.**

Si la transcription rend, aux mots près, ce que la synthèse lisait — et qu'elle
lisait il y a moins de `echo_guard_s` — c'est notre écho. Aucune mesure
acoustique n'a besoin d'entrer en jeu.

Comparaison sur des mots **nus** (sans accents, sans ponctuation, de plus de
trois lettres), parce que Whisper et la synthèse n'écrivent pas pareil :
« Ravi d'être » revient en « Ravid être », « Gauthier » en « Gautier ».

La fraîcheur se lit sur l'**instantané** du segment (§ 2.2), pas sur l'état du
lecteur au moment où l'on traite : une redite dite pendant la lecture reste un
écho même traitée après, et une phrase dite dans le silence n'en est pas un
même si la lecture a commencé depuis. Au casque réglé, le filet se retire.

> Réglage : `echo_text_overlap` (0,7) — part des mots entendus qui suffit.

**Défaut mesuré en séance**, et c'est lui qui a motivé ce filet : l'application
a transcrit sa propre réponse, l'a attribuée à l'utilisateur, et l'a **renvoyée
au modèle** — qui a répondu à sa propre phrase. Deux tours perdus, et une
confusion que le modèle a lui-même signalée.

---

## 7. Une seule mémoire par chose

L'empreinte de l'assistant a existé en **deux exemplaires** : celle du barge-in
(`Echo.reference`) et celle du suivi (`Suivi.assistant`). Une seule était
réapprise en séance.

Conséquence : sur un timbre que le carnet ne connaissait pas encore, le suivi
gardait son `None` de démarrage pour toute la session. L'assistant ne
concourait donc plus dans le contraste, et sa propre voix se raccrochait à
l'humain le plus proche.

**Le suivi LIT désormais la mémoire du barge-in ; il n'en garde pas de copie.**
Passer la même valeur de départ à deux objets ne fait pas la même mémoire.

Le carnet, lui, garde légitimement **plusieurs** empreintes d'assistant — une
par *signature*, c'est-à-dire par couple moteur + voix. Ce que le micro entend
de Kokoro ne ressemble pas à ce qu'il entend de Piper. Ce n'est pas une
duplication : c'est le même objet indexé par ce dont il dépend.

---

## 8. Récapitulatif des réglages

| Clé | Défaut | Ce qu'elle gouverne |
|---|---|---|
| `speaker_window_ms` | 900 | fenêtre du temps réel |
| `overlap_model` | segmentation-3.0 | le détecteur de superposition |
| `overlap_min` | 0,3 | part de trames à deux voix (temps réel) |
| `overlap_smoothing_s` | 0,15 | tranche minimale d'un tour de parole |
| `segment_min_confidence` | 0,6 | dominance requise sur phrase disputée |
| `speaker_pair_contrast` | 2,0 | la marge se durcit entre voix proches |
| `echo_durcissement` | 1,3 | exigence × pendant la synthèse |
| `echo_text_overlap` | 0,7 | part des mots qui trahit l'écho |
| `new_voice_max_similarity` | 0,15 | **le** seuil qui refuse — voir § 9 |
| `user_similarity_min` | 0,45 | signale une voix atypique, ne refuse rien |
| `decode_mode` | streaming | `streaming` ou `burst` (§ 4.2) |
| `turn_silence_ms` | par locuteur | `T` — silence qui ouvre CANDIDAT |
| `turn_grace_ms` | 500–800 | délai de grâce avant SCELLÉ |
| `turn_silence_max_ms` | ~2500 | `T_max` — plafond qui s'impose à tout |
| `weak_tail_logprob` | à mesurer | seuil des tokens faibles (§ 4.2) — **posé le 2026-09-29 sous le nom `chute_fin_de_phrase`, défaut 0,50**. Mesuré : c'est une CHUTE (médiane du corps moins le plus faible des quatre derniers jetons) et non un niveau — le seuil absolu retenait 15 phrases finies sur 40. Il fait ATTENDRE, il ne redécode pas l'audio fusionné comme ce paragraphe le prévoyait. Voir `REPRISE.md` § 19. |
| `run_detector` | off | active le détecteur de patience (§ 4.3) |

`new_voice_max_similarity` et `user_similarity_min` ne font **pas** le même
métier, et les confondre coûte cher : le second n'a jamais refusé personne.

---

## 9. Ce qui reste ouvert

- **Le seuil qui refuse.** `new_voice_max_similarity` à 0,15 est un seuil
  absolu, ce que le § 0 proscrit. La direction retenue par ailleurs est
  l'**inconnu épinglé** : `s_unk(A) = max_{B≠A} sim(A, B)`, mesuré au
  démarrage sur le carnet, qui entre dans le tournoi comme un candidat
  ordinaire avec la même règle de duel. Ce document ne l'a pas encore absorbé.
  Point connu : sur un carnet à voix proches (paire à 0,82) la barre dérivée
  (0,91) est jugée inatteignable ; à trancher avant de câbler.
- **Une seule passe pour transcrire ET attribuer ?** `word_timestamps` de
  faster-whisper rendrait des mots horodatés à répartir sur les bornes du
  § 5.1 sans re-transcrire par zone. Deux chiffres manquent : le surcoût de
  `word_timestamps` sur le turbo, et la dérive de ses frontières de mots par
  rapport aux bornes pyannote sur pauses longues et hésitations. Si le surcoût
  est faible, c'est le chemin naturel du burst.
- **Le coût de qualité du découpage** — c'est ce qui décide entre streaming
  et burst par défaut. Trois conditions : tour entier / segments avec
  `initial_prompt` / segments sans. Mesurer le WER global et surtout le WER
  des trois derniers mots de chaque segment, sur de l'audio à vraies pauses
  intra-tour (pas seulement `VoixRef.wav`). En sortir `weak_tail_logprob`, et
  la fréquence de déclenchement de l'accumulation locale : si elle tire sur un
  segment sur deux, le streaming coûte presque le burst en calcul.
- La superposition est éprouvée sur des signaux **synthétiques** — bornes,
  coût et plomberie validés, justesse sur voix réelles **non mesurée**.
- Le marquage `[collision entre X et Y]` dans le texte n'est **pas encore
  posé** ; avec le découpage par zone exclusive du § 4.4, il ne demande plus
  de retranscription.
- Le chargement du 6ᵉ moteur a été mesuré entre 1,3 s et 32 s selon l'état du
  cache disque. Il s'ajoute au lancement de la session.
