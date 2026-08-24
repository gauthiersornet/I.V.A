# Le flux des chunks : détecter, grouper, attribuer

Comment une onde qui entre par le micro devient une phrase attribuée à
quelqu'un — ou ne le devient pas.

Ce document est la **règle**, pas le commentaire du code. Quand les deux
divergent, c'est le code qui a tort.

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

---

## 1. Les cinq sources d'information

Tout ce dont on dispose, et ce que chacune sait dire.

| # | Source | Ce qu'elle sait | Ce qu'elle ne sait pas |
|---|---|---|---|
| 1 | **Empreinte** (pyannote wespeaker) | à quoi un morceau ressemble | qui parle quand ça se mélange |
| 2 | **Superposition** (pyannote segmentation-3.0) | **combien** de voix portent un morceau | lesquelles |
| 3 | **État de la synthèse** (`lecteur.parle`) | si notre propre voix est **forcément** dans le signal | rien d'autre |
| 4 | **Texte prononcé** (`_dernier_assistant`) | ce qu'on vient de dire, mot pour mot | quand on ne parle pas |
| 5 | **Continuité** (locuteur courant, silence écoulé) | qui menait la conversation | qui vient d'entrer |

La source 2 est la seule qu'un mélange de voix **ne brouille pas** : c'est pour
cela qu'elle tranche les cas où toutes les autres échouent ensemble.

Le **rôle** n'est PAS une source. Il ne doit jamais entrer dans l'attribution :
attribuer à qui a les droits, c'est fabriquer les droits qu'on voulait
vérifier.

---

## 2. Le flux, de bout en bout

```
micro ──► trames de 512 ──► VAD ──► SEGMENT (fermé par silence ou 15 s)
                             │
                             ├──► [temps réel] surveillance barge-in
                             │
                             └──► [fil de travail] transcription + attribution
```

Deux chemins, deux budgets, deux décisions différentes :

- **Temps réel** (fil audio) : *faut-il interrompre la synthèse ?* Doit
  répondre en moins de 700 ms. Ne nomme personne.
- **Fil de travail** (segment fermé) : *qui a dit quoi, et est-ce que ça part
  au modèle ?* Peut prendre le temps qu'il faut.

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

---

## 4. Fil de travail : qui a dit quoi

Le segment est fermé. On a tout le temps, et toute la matière.

### 4.1 On demande les BORNES au modèle, on ne les reconstruit pas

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

### 4.2 Chaque voix se nomme sur TOUT ce qu'elle a dit SEULE

Pour chaque locuteur local, on concatène ses zones **exclusives** — celles où
lui seul parle — et l'on tire **une** empreinte de l'ensemble.

C'est ce qui produisait le symptôme le plus visible : *« le plus proche est
Lucas à 0,10 »* sur un segment parfaitement reconnaissable. L'empreinte n'était
pas mauvaise, elle était **courte**, et une empreinte courte n'est pas fausse :
elle est instable, ce qui est pire.

Sous une demi-seconde de parole seule, on ne nomme pas : cette voix reste
anonyme et ne pèse que par sa durée.

L'assistant concourt dans le même contraste, sans seuil particulier. S'il
gagne, c'est nous : rien ne remonte.

### 4.3 Combien de voix dans la phrase ?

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

### 4.4 Quand plusieurs voix se disputent la phrase

Si aucune ne domine (`segment_min_confidence`, 0,6 du temps de parole), on
n'attribue pas. Coller un nom au tout donnerait à l'une les droits de l'autre.

**Un rejet en bloc serait pire.** Je jetais d'abord tout segment où une
superposition apparaissait : une phrase de dix secondes partait à la poubelle
parce qu'un « oui » l'avait chevauchée sur trois dixièmes. Les zones **nettes**
sont parfaitement attribuables ; seules les mêlées ne le sont pas.

### 4.5 Quand l'acoustique n'écarte plus, la CONTINUITÉ départage

Si l'écart entre les deux meilleurs candidats tombe sous la marge exigée pour
cette paire (§ 4.6), on ne tire pas à pile ou face : de deux candidats qu'on ne
sait pas séparer, **celui qui menait déjà la conversation** est le plus
probable. C'est la seule information qui reste quand la mesure n'en donne plus,
et elle ne coûte rien.

C'est ce qui règle `A ? A` : le milieu revient à A parce que A tenait la
parole, sans qu'aucun seuil de reconnaissance ait eu à trancher.

### 4.6 La marge dépend de la PAIRE

Quand il faut départager deux voix, l'écart exigé n'est pas une constante :

```
marge_exigée(A, B) = speaker_switch_margin × (1 + speaker_pair_contrast × sim(A, B))
```

Entre deux voix que tout sépare, cinq centièmes sont un écart franc. Entre deux
voix du même registre, les mêmes cinq centièmes sont du bruit. Leur appliquer
la même marge, c'est donner au bruit la valeur d'une mesure — précisément là où
la confusion coûte le plus cher.

> Réglage : `speaker_pair_contrast` (2,0). À 0, la marge redevient constante.

### 4.7 Marquer les collisions dans le texte

Les zones mêlées ne s'attribuent pas, mais elles ne disparaissent pas
silencieusement : le texte les porte.

```
Bonsoir, je voulais te demander … [collision entre l'assistant et Gauthier] … si tu peux ouvrir le fichier
```

Quand on sait nommer les deux voix, on les nomme. Pendant la synthèse, l'une
des deux est connue d'office : c'est nous.

---

## 5. Le filet par le TEXTE

Indépendant de toute empreinte, et il rattrape ce que l'acoustique laisse
passer : **on sait ce qu'on vient de dire.**

Si la transcription rend, aux mots près, ce que la synthèse lisait — et qu'elle
lisait il y a moins de `echo_guard_s` — c'est notre écho. Aucune mesure
acoustique n'a besoin d'entrer en jeu.

Comparaison sur des mots **nus** (sans accents, sans ponctuation, de plus de
trois lettres), parce que Whisper et la synthèse n'écrivent pas pareil :
« Ravi d'être » revient en « Ravid être », « Gauthier » en « Gautier ».

> Réglage : `echo_text_overlap` (0,7) — part des mots entendus qui suffit.

**Défaut mesuré en séance**, et c'est lui qui a motivé ce filet : l'application
a transcrit sa propre réponse, l'a attribuée à l'utilisateur, et l'a **renvoyée
au modèle** — qui a répondu à sa propre phrase. Deux tours perdus, et une
confusion que le modèle a lui-même signalée.

---

## 6. Une seule mémoire par chose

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

## 7. Récapitulatif des réglages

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
| `new_voice_max_similarity` | 0,15 | **le** seuil qui refuse |
| `user_similarity_min` | 0,45 | signale une voix atypique, ne refuse rien |

Les deux derniers ne font **pas** le même métier, et les confondre coûte cher :
le second n'a jamais refusé personne.

---

## 8. Ce qui reste ouvert

- La superposition est éprouvée sur des signaux **synthétiques** — bornes,
  coût et plomberie validés, justesse sur voix réelles **non mesurée**.
- Le marquage `[collision entre X et Y]` dans le texte n'est **pas encore
  posé** : les zones sont détectées et écartées de l'attribution, mais la
  transcription reste celle du segment entier. Le poser demande de
  retranscrire les tronçons nets séparément — plus lent quand une collision
  survient, inchangé sinon.
- Le modèle travaille nativement sur 10 s ; `segment_max_ms` vaut 15 s. Un
  segment plus long est traité d'un bloc, ce que le modèle accepte mais sur
  quoi rien n'a été mesuré.
- Le chargement du 6ᵉ moteur a été mesuré entre 1,3 s et 32 s selon l'état du
  cache disque. Il s'ajoute au lancement de la session.
