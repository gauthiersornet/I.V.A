# Le scellement en vol — pourquoi le prompt part au milieu, et comment le fermer

*Analyse du 3 septembre 2026, écrite pour Opus 5 qui corrige. Mesurée sur le
code du 29 août (`core/voix/rassemblement.py`, `micro.py`, `chaine.py`) avec
les réglages du poste (`silence_ms` 2500, `rassemblement_ms` 3000,
`segment_max_ms` 15000, `use_turn_detector` vrai, détecteur neutralisé). Un
ré-audit suivra la correction : le § 9 dit ce qu'il vérifiera.*

---

## 0. En une page

**Le symptôme, dans les mots de Gauthier.** « Je parle, parle, parle, et je suis
coupé en plein milieu par un envoi au LLM. Les autres segments sont mis en
file, le modèle répond comme si le prompt était complet, puis se retrouve avec
des bouts. »

**La cause, en une phrase.** Le rassembleur mesure le silence depuis
l'**arrivée de la dernière phrase transcrite**, et il est **aveugle aux
segments que l'écouteur a fermés mais pas encore livrés**. Dès qu'un segment se
ferme, `ecouteur.parle` tombe à faux ; si la phrase précédente est arrivée il y
a plus de `rassemblement_ms`, tout ce qui attend part — pendant que Whisper
transcrit encore la suite.

**Pourquoi c'est systématique sur ce poste.** Avec `silence_ms` à 2,5 s, une
explication fluide ne contient aucune pause de 2,5 s : c'est la borne dure
`segment_max_ms` (15 s) qui ferme les segments, **en pleine parole**, et
`_fermer()` transcrit alors lui-même — 2 à 11 s mesurées — **après** avoir remis
l'écouteur à zéro. Pendant ces secondes-là le rassembleur voit « silence »,
compte depuis une phrase vieille de quinze secondes, et scelle.

**Ce qu'il faut construire.** Q2 précisée : *le prompt est fini quand (a) la
chaîne audio est VIDÉE — aucun segment ouvert, aucun segment fermé non livré —
ET (b) le silence RÉEL, compté par l'écouteur en temps audio depuis la dernière
trame de parole, tient `rassemblement_ms` — ET (c) la dernière phrase est
complète.* Trois changements (§ 5) : un compteur de segments en vol tenu par la
chaîne, une horloge de silence tenue par l'écouteur, un `battre()` qui lit ces
deux faits au lieu de `parle` et de sa propre horloge.

**Ce qui ne ferme PAS le défaut** (§ 4) : retirer la borne des 15 s, changer
`rassemblement_ms`, ajouter un état `CANDIDAT` par-dessus l'horloge actuelle,
ou attendre le variant multilingue du détecteur.

**La preuve** (§ 3) : deux reproductions mesurées — unitaire et chaîne complète
avec une transcription lente —, un contrôle à transcription instantanée qui ne
coupe pas, la cadence des tours dans le journal du 28 août, et un critère
**vert** du banc qui affirme le comportement fautif.

---

## 1. Le symptôme, et ce qui a déjà été fait

Le briefing (`briefing_chunks_et_carte_des_voix.md`, § 1.8) a déjà traité trois
choses, et elles restent justes :

- **aucune durée ne scelle** — le plafond a été retiré du chemin de la parole
  (`Rassembleur.battre`, branche `parle`) ;
- **la porte de Q1** — `Phrase.inachevee`, marque de Whisper et détecteur de fin
  de tour, empêche de sceller une phrase qui s'arrête au milieu ;
- **le variant multilingue** est nommé comme prérequis de la moitié « sens » de
  Q1, et l'état `CANDIDAT` comme ce qui reste à construire.

Et la coupure persiste, parce qu'**aucune des trois ne touche à l'horloge du
rassembleur ni à ce qu'il sait des segments en cours de traitement**. Le § 1.8
l'a d'ailleurs presque dit — « plus aucun nouveau segment depuis `T` » — mais le
code compte les *phrases arrivées*, pas les *segments fermés*, et ce n'est pas
la même chose dès que la transcription prend des secondes.

---

## 2. La mécanique, lue dans le code

Cinq faits, dans l'ordre où ils s'enchaînent. Les numéros de ligne sont ceux du
29 août.

**① L'horloge du rassembleur part du mauvais événement.**
`Rassembleur._depuis` ([rassemblement.py:133](../core/voix/rassemblement.py#L133)) n'est posé
que dans `accueillir()` (lignes 154 et 164) : c'est **l'instant d'arrivée de la
dernière phrase transcrite**. Dans `battre()` (ligne 169), la branche
`if parle:` (ligne 182) rend la main **sans toucher `_depuis`**, puis la ligne
222 scelle sur `maintenant − _depuis ≥ delai_s`. Conséquence : dix secondes de
parole entre deux phrases comptent pour dix secondes de silence à l'instant où
`parle` retombe. Le banc le dit lui-même en toutes lettres — voir § 3.3.

**② `parle` tombe à faux AVANT la transcription.**
`Ecouteur.parle` rend `_en_parole` ([micro.py:229-230](../core/voix/micro.py#L229-L230)), que
`reinitialiser()` remet à faux (ligne 254). Or `_fermer()` appelle
`reinitialiser()` **en tête** (ligne 465), puis transcrit lui-même (lignes 479
et 488). Pendant cette transcription — 2 à 11 s mesurées sur le poste — le fil
`micro-moud` est bloqué, les trames s'empilent dans `Micro._attente`, et
`parle` dit « silence » quoi que fasse l'utilisateur.

**③ Quand `_fermer()` transcrit-il lui-même ?** Quand `_prolonger()` ne l'a pas
fait avant lui (le cache de la fin de tour) :

| Chemin | Transcription faite par | `parle` pendant |
|---|---|---|
| silence de `silence_ms`, détecteur coché, ≥ 400 ms de parole | `_prolonger()` (ligne 410), **avant** `reinitialiser()` | **vrai** |
| **borne dure `segment_max_ms`** (lignes 326-331) | `_fermer()` | **faux** |
| détecteur décoché (`use_turn_detector`) | `_fermer()` | faux |
| texte de `_prolonger` vide (écho, Whisper muet) ou parole < 400 ms | `_fermer()` | faux |

Le premier chemin est protégé **par accident** — parce que la sonde de fin de
tour transcrit avant la remise à zéro — pas par conception. Les trois autres
ouvrent la fenêtre. Et sur ce poste, le deuxième est **le chemin ordinaire
d'une explication** : personne ne s'arrête 2,5 s au milieu d'un raisonnement,
donc c'est la borne des 15 s qui ferme, en pleine phrase.

**④ Le fil de travail ne sait rien des segments en vol.**
`_boucle()` ([chaine.py:1133](../core/voix/chaine.py#L1133)) bat toutes les 0,2 s
(`get(timeout=0.2)` → `_battre()`, lignes 1142 et 1150), et `_battre()` appelle
`rassembleur.battre(self.ecouteur.parle)` (ligne 1155). Rien ne lui dit qu'un
segment est fermé et en cours de transcription : la transcription se fait dans
`_fermer()`, **avant** `_deposer()` (ligne 1128), donc avant que le segment
n'existe pour la file `_segments` (ligne 214).

**⑤ Le résultat.** À chaque fermeture par borne dure, pendant Δ secondes,
`parle` est faux et `_depuis` a plus de quinze secondes : **le premier battement
scelle** tout ce qui attend. Le segment de quinze secondes arrive ensuite, seul,
forme un nouveau tour, et se met en file derrière le tour parti
(`_tour_en_vol` dans l'orchestrateur). Vu du modèle : un prompt complet, puis
des bouts. Vu de l'utilisateur : « je suis coupé en plein milieu ».

*Note de passage.* La branche plafond de `battre()` (`tour_max_ms`, 120 s)
scelle encore quand `parle` est faux. Elle est inoffensive aujourd'hui, elle le
restera après la correction (elle ne peut tirer que chaîne vidée), mais elle
contredit « aucune durée ne scelle ». À laisser telle quelle ou à réduire à
l'avertissement — pas le sujet.

---

## 3. La preuve

### 3.1 Reproductions mesurées

Quatre passes, scripts en annexe. La chaîne complète est **le vrai
`Ecouteur`, le vrai fil de travail, le vrai `Rassembleur`** ; seule la
transcription est factice, et lente. Le montage reproduit `Micro` sans carte
son : un fil pousse une trame toutes les 32 ms dans une file, un fil « moud »
la consomme et appelle `Ecouteur.trame()` — donc il est bloqué pendant la
transcription, exactement comme `Micro._moudre`.

| Passe | Transcription | Résultat |
|---|---|---|
| **Unitaire** — vrai `Rassembleur`, horloge simulée. P0 à t = 0 ; `parle` vrai de 0,2 à 10 s ; `parle` faux à 10,2 s (S1 fermé, en transcription) ; P1 à 14 s | — | **P0 livré seul à 10,2 s**, P1 seul à 17 s |
| **Chaîne, borne dure** — détecteur coché (neutralisé : rend « fini »), parole 2 s · pause 1,2 s · parole 20 s · pause 1,2 s | 2,5 s | **2 messages.** « alors ce que je voudrais faire c'est » part à 18,2 s, pendant que le segment de 15 s, fermé à 18,0 s, est transcrit jusqu'à 20,5 s |
| **Chaîne, borne dure** — identique | **0 s** | **1 message**, entier, dans l'ordre |
| **Chaîne, détecteur décoché** — parole 2 s · pause 1,2 s · parole 4 s · pause 1,2 s | 2,5 s | **2 messages** |

La troisième passe est le **contrôle** : même audio, même borne dure, même
rassembleur, et la demande part entière dès que la transcription est
instantanée. La cause n'est donc ni la VAD, ni les rôles, ni le recollage :
c'est **la fenêtre entre la fermeture d'un segment et l'arrivée de sa phrase**,
que la latence de Whisper ouvre à chaque fermeture.

### 3.2 Le journal du 28 août porte la même signature

`workspace/journal/session-20260828-222608.jsonl` — instants et tailles des
tours envoyés au cerveau, sans leur contenu :

| Heure | Signes |
|---|---|
| 22:30:17 · 22:30:32 · 22:30:47 · 22:31:02 | 174 · 126 · 176 · 249 |
| 22:35:38 · 22:35:53 · 22:36:08 | 194 · 194 · 190 |
| 23:58:42 · 23:58:57 · 23:59:12 | 194 · 288 · 194 |

**Quinze secondes d'intervalle** — la valeur de `segment_max_ms` — et **~190
signes** par tour, ce qu'on dicte en quinze secondes. Chaque segment fermé par
la borne dure est parti seul, exactement comme dans la deuxième passe. Ce n'est
pas une preuve au sens du banc (le journal ne dit pas *pourquoi* le tour est
parti), mais c'est la trace attendue si le § 2 est vrai, et on ne l'attendrait
pas sinon.

### 3.3 Un critère vert tient le défaut en place

[tests/etape13_voix.py:1010-1019](../tests/etape13_voix.py) :

```python
_r.accueillir(_ph("bonsoir copilote"))
_t[0] = 10.0
_r.battre(parle=True)
cas("LE DÉLAI NE COURT PAS PENDANT QU'ON PARLE — …", not _vus)
_r.battre(parle=False)
egal("… et il part dès que le silence revient", len(_vus), 1)
```

Le second critère exige que la phrase parte **à l'instant où `parle` retombe**
— c'est-à-dire précisément l'instant où un segment vient de se fermer et où sa
phrase est en vol. C'est le cas décrit au § 4.1 de `REPRISE.md` : un critère
vert qui affirme une fausse raison est pire qu'un critère absent, parce qu'il
sert de preuve. Il est à **renverser**, pas à retoucher (§ 6).

---

## 4. Ce que ce n'est pas

**Pas la borne des 15 s.** Gauthier a demandé de la retirer ; il faut lui
répondre précisément. Elle est le **déclencheur** qui expose le défaut, pas sa
cause : le scénario « détecteur décoché » coupe sans elle, et le contrôle à
transcription instantanée ne coupe pas avec elle. La retirer déplacerait le
problème sans le fermer — toute fermeture (une pause de 2,5 s, un barge-in)
ouvre la même fenêtre — et ferait passer des minutes d'audio d'un coup à
Whisper, ce qui a déjà été mesuré : 92 s reçues d'un coup, le fil de traitement
décroché de trente secondes, 875 trames jetées (`REPRISE.md`). **Le bon geste
est de rendre le TOUR indépendant de la façon dont les SEGMENTS se ferment.**
Une fois cela fait, la borne peut monter vers la fenêtre de Whisper (25–30 s) si
on le souhaite, avec le chevauchement de 200–300 ms du briefing § 1.6 pour ne
pas perdre le mot coupé — mais c'est un sujet de qualité de transcription, pas
de scellement.

**Pas `rassemblement_ms`.** Aucune valeur ne répare une horloge qui part du
mauvais événement : à 3 s comme à 30 s, un segment de quinze secondes est
toujours plus vieux que le réglage. C'est la leçon du § 1.8, une fois de plus :
ce qui décide n'est pas une durée.

**Pas l'état `CANDIDAT`.** Les 3 s de `rassemblement_ms` **sont** le délai de
grâce du § 1.1. Ce qui manque n'est pas un état, c'est la bonne horloge et le
compte des segments en vol. Une fois ces deux-là en place, la machine du § 1.1
est réalisée telle quelle : `OUVERT` = occupé (segment ouvert ou en vol),
`CANDIDAT` = silence réel < `T`, `SCELLÉ`. Ajouter un état par-dessus l'horloge
actuelle ne changerait rien.

**Pas Q1.** La coupure se produit sur des phrases **complètes** (les
reproductions n'emploient que des textes finis). Le variant multilingue est le
prérequis de la moitié « sens » de Q1 — il le reste (§ 8.1) — mais il ne
retiendrait pas un tour scellé sur une horloge fausse.

**Pas la file de l'orchestrateur.** Elle fait ce qu'elle doit : elle reçoit des
bouts parce que l'amont a scellé trop tôt.

---

## 5. La règle, et les trois changements

### 5.1 Q2, précisée

> Le prompt est fini ⟺ **(a)** la chaîne audio est vidée — aucun segment
> ouvert, aucun segment fermé non encore livré au rassembleur — **ET (b)** le
> silence réel, compté par l'écouteur en temps audio depuis la dernière trame de
> parole, tient `rassemblement_ms` — **ET (c)** la dernière phrase est complète.

Aujourd'hui seule (c) existe ; (a) est approchée par `parle`, qui ment pendant
la transcription ; (b) est mesurée depuis le mauvais événement. Ce que dit le
briefing — *« tant que je parle, l'accumulateur ne part pas »* — devient
littéralement vrai, et il l'est aussi pendant que Whisper travaille.

### 5.2 Changement 1 — les segments en vol (`chaine.py`, `micro.py`)

- `Chaine._en_vol` : un entier sous verrou (`+= 1` n'est pas atomique entre
  deux fils).
- **+1 à l'instant où l'écouteur DÉCIDE de fermer, avant toute transcription.**
  Mécanisme : `Ecouteur(..., sur_fermeture=None)`, appelé en tête de
  `_fermer()` — avant `reinitialiser()` — et donc aussi depuis `conclure()`.
  Le rappel est optionnel : le banc conduit l'écouteur seul.
- **−1 dans `_boucle()` après `_traiter(segment)`**, dans un `finally`, quel
  que soit le verdict — bruit, court, écho, rôle sans parole, exception. Tout
  segment produit par `_fermer()` passe par `_deposer()` puis `_traiter()`, donc
  le compte revient à zéro. `vider()` le remet à zéro (elle vide la file sans
  traiter).
- **Pourquoi un compteur tenu par le consommateur, et non un drapeau sur
  l'écouteur.** Un drapeau que l'écouteur baisserait en sortant de `_fermer()`
  laisse un trou entre `return segment` et `_segments.put()` — le fil `moud`
  passe par `Micro._livrer` → `_sur_segment` → `_deposer`. Un battement dans ce
  trou scelle. C'est court, et c'est exactement la classe de défaut dont
  `REPRISE.md` § 4.3 dit de se méfier. Décrémenté par celui qui consomme, le
  compteur n'a pas de trou.
- **Occupé** := `ecouteur.parle or _en_vol > 0`.
- Observabilité : `_dire_si_ca_dure` existe déjà et avertit une fois quand ça
  dure ; y ajouter le nombre en vol. Si un jour un segment ne parvenait pas à la
  file (aujourd'hui impossible, la file n'est pas bornée), c'est là qu'on le
  lirait — pas dans un silence.

### 5.3 Changement 2 — l'horloge de silence appartient à l'écouteur (`micro.py`)

- `Ecouteur._trames_depuis_parole` : +1 pour **chaque** trame traitée sans
  parole — dans les deux branches de `_trame()`, avant qu'un segment s'ouvre
  comme à l'intérieur — et **remise à 0 sur chaque trame de parole**
  (`p ≥ seuil`). **`reinitialiser()` n'y touche pas.** Valeur initiale : « on
  n'a jamais entendu parler », c'est-à-dire un silence infini.
- Propriété `silence_s` = `_trames_depuis_parole × TRAME / SR`.
- **Pourquoi le temps audio, et non l'horloge murale.** Le fil `moud` est
  bloqué par Whisper ; les trames s'empilent. Une horloge murale lue depuis le
  fil de travail compterait ce retard comme du silence — c'est le défaut
  d'aujourd'hui sous une autre forme. En temps audio, **une trame non traitée
  n'est pas comptée** : le retard ne peut que *retarder* un scellement, jamais
  l'avancer. À la borne dure, la dernière trame lue était de la parole →
  `silence_s ≈ 0` → rien ne scelle tant que le retard n'est pas rattrapé **et**
  que l'utilisateur ne s'est pas vraiment tu.
- **Ce que cela change, à dire et à mesurer.** Le silence de fin du segment
  (`silence_ms`) compte. Quand la phrase arrive après Δ de transcription et que
  l'utilisateur est resté silencieux, `silence_s = silence_ms + Δ` : si c'est
  ≥ `rassemblement_ms`, le scellement est **immédiat à l'arrivée**. Latence
  après le dernier mot : `silence_ms + Δ` au lieu de `silence_ms + Δ +
  rassemblement_ms` aujourd'hui — environ trois secondes de moins dans le cas
  courant. À mesurer, pas à supposer.
- **Contrainte dérivée, pas réglage neuf.** `rassemblement_ms` doit être ≥
  `silence_ms` + un battement ; sinon le scellement tirerait à la fermeture
  même, avant que le retard soit lu. L'imposer à la construction (`max`) et le
  dire au journal une fois. En une phrase : *on ne décide pas d'un tour plus
  vite que la capture ne ferme une phrase.*

### 5.4 Changement 3 — `battre()` lit deux faits (`rassemblement.py`)

```
battre(occupe: bool, silence_s: float, *, forcer: bool = False)

    occupé            → rien (avertir si ça dure), aucune horloge touchée
    dernier morceau
      inachevé        → scelle ssi silence_s ≥ delai_inacheve_s
      complet         → scelle ssi silence_s ≥ delai_s
```

- `_depuis` **disparaît de la décision** (garder `_ouvert` pour
  l'avertissement). `accueillir()` ne remet plus aucune horloge à zéro : une
  phrase qui arrive n'achète pas trois secondes, c'est le silence de
  l'utilisateur qui les achète.
- `arreter()` appelle `battre(occupe=False, silence_s=inf, forcer=True)` — la
  sémantique de `forcer` ne change pas.
- Au scellement, le journal dit le silence mesuré et le nombre de morceaux (il
  dit déjà les morceaux).

### 5.5 Le micro coupé

Avec l'horloge audio, un micro coupé (plus aucune trame) **gèle** `silence_s` :
une phrase retenue attendrait la réouverture. Or un micro coupé ne peut plus
produire de parole : le silence est certain. Règle : `couper_micro(True)` marque
l'état, et `_battre()` passe alors `occupe = _en_vol > 0` et `silence_s = inf`.
Ce qui attend part ; ce qui est en vol arrive, puis part au battement suivant.
Critère à écrire (§ 6, C-5).

### 5.6 Ce que la règle garantit, et ce qu'elle ne garantit pas

- Tant que l'utilisateur parle — trames de parole, segment ouvert, segment en
  transcription, phrase en attribution — **rien ne part**. C'est la demande.
- Reprendre **après** `rassemblement_ms` de silence réel ouvre un nouveau tour,
  par construction : `SCELLÉ` est irréversible, et l'orchestrateur met le tour
  suivant en file. `rassemblement_ms` est la patience réelle ; c'est le seul
  réglage, et il dit exactement ce qu'il fait.
- Le découpage d'un tour en sous-prompts envoyés en flux — l'idée notée au
  § 1.8 — se déciderait **au scellement**, jamais pendant. Hors périmètre.

---

## 6. Critères d'acceptation — à écrire AVANT le code

Règle du projet : les critères d'abord, puis le code, et l'on n'ouvre pas la
suite avec un critère en échec. Bancs concernés : `etape13_voix.py` (sections B
pour l'écouteur, K pour le rassembleur, une section neuve pour la chaîne).

**K — le rassembleur**

- **K-1, le renversement.** Remplacer le critère de la ligne 1019 :
  ```python
  _r.accueillir(_ph("bonsoir copilote"))
  _r.battre(occupe=True, silence_s=0.0)          # dix secondes de parole
  cas("LE DÉLAI NE COURT PAS PENDANT QU'ON PARLE …", not _vus)
  _r.battre(occupe=False, silence_s=0.0)         # la parole vient de s'arrêter
  egal("… et il NE part PAS à l'instant où la parole s'arrête — c'est là que "
       "le silence COMMENCE", len(_vus), 0)
  _r.battre(occupe=False, silence_s=3.0)
  egal("… il part quand le silence a TENU, compté par l'écouteur", len(_vus), 1)
  ```
- **K-2, occupé prime.** `accueillir(P0)` ; `battre(occupe=True,
  silence_s=50.0)` → rien ne part, quel que soit le silence annoncé.
- **K-3, l'arrivée n'achète rien.** `accueillir(P0)` ; `battre(False, 2.9)` →
  rien ; `accueillir(P1)` ; `battre(False, 3.0)` → **un** message, les deux
  textes recollés. Le silence se compte depuis la dernière parole, pas depuis
  P1.
- **K-4, l'inachevé.** `accueillir(P0 « … »)` ; `battre(False, 7.9)` → rien ;
  `battre(False, 8.0)` → un message.
- Les critères existants de la section K se réécrivent avec `silence_s` posé
  explicitement ; aucun ne doit garder une horloge simulée qui contourne la
  décision.

**B — l'écouteur**

- **B-1.** `silence_s` vaut 0 après une trame de parole ; croît de 32 ms par
  trame silencieuse ; **survit à `_fermer()` et à `reinitialiser()`** ; une
  trame de parole après une fermeture le remet à 0.
- **B-2.** `sur_fermeture` est appelé en tête de `_fermer()`, **avant la
  transcription et avant `reinitialiser()`** — prouvé avec un transcripteur
  factice qui note si le rappel a déjà tiré quand on l'appelle. Appelé aussi
  depuis `conclure()` ; jamais quand aucun segment n'est ouvert.

**C — la chaîne**

- **C-1.** `_en_vol` vaut 1 entre la fermeture et la fin de `_traiter()`, 0
  ensuite ; 0 après un segment BRUIT ; 0 après `vider()` ; décrémenté même si
  `_traiter()` lève.
- **C-2, la reproduction.** Le script de l'annexe B, trois scénarios, doit
  livrer **UN** message, textes dans l'ordre : `borne-dure 2.5`,
  `detecteur-decoche 2.5`, `borne-dure 0`. À porter dans le banc sous une
  section « K bis — rien ne part tant qu'un segment est en vol », avec de vrais
  fils comme dans l'annexe : le point est que `parle`, le compteur et l'horloge
  s'éprouvent **ensemble**.
- **C-3, la latence.** Transcription instantanée : le message part quand le
  silence audio atteint `rassemblement_ms` depuis la dernière trame de parole
  — dans la chronologie de l'annexe, ~3 s après le dernier mot, pas 3 s après
  l'arrivée de la phrase.
- **C-4.** `rassemblement_ms` < `silence_ms` → relevé à `silence_ms` + un
  battement, dit au journal.
- **C-5.** Micro coupé → ce qui attend part.

**Et rien ne rougit ailleurs** : `etape3_voix`, `etape13_voix`,
`etape14_bargein`, `etape15_qui_parle`, puis `tests/lots.py` en entier.

---

## 7. Pièges

1. **Ne pas « corriger » en remettant `_depuis` à jour dans la branche
   `parle`.** Cela déplace la coupure à Δ > `rassemblement_ms` — Whisper à
   5–11 s coupe encore. Le compte des segments en vol est nécessaire, pas
   optionnel.
2. **Ne pas baisser le drapeau côté écouteur** (§ 5.2) : le trou entre
   `return` et `put`.
3. **Aucune horloge murale dans la décision de `battre()`.** La seule horloge
   est le compte audio de l'écouteur. `time.monotonic()` n'y a pas sa place ;
   `_ouvert` ne sert qu'à l'avertissement.
4. **`accueillir()` ne remet rien à zéro.**
5. **Le décrément vient après `_traiter()`**, jamais avant `accueillir()` — sinon
   la fenêtre se rouvre entre les deux.
6. **Garder `_va_avec`** : un autre locuteur fait toujours partir ce qui attend,
   immédiatement.
7. **Ne pas toucher aux valeurs** de `segment_max_ms`, `silence_ms`,
   `rassemblement_ms` au titre de la correction — la contrainte du § 5.3 est
   une dérivation, pas un réglage.
8. **Éprouver sur l'ARBRE, pas sur le texte** (`REPRISE.md` § 4.2) : un critère
   qui cherche `time.monotonic` dans la source rougira sur ce commentaire-ci.
9. **Le compteur sous verrou.** Deux fils y touchent.

---

## 8. Après cette correction — ce qui reste, dans l'ordre

### 8.1 Le variant multilingue du détecteur — prérequis de Q1 « sens »

**Fait le 2026-09-23** : `models/run-detector/` porte désormais `v0.4.1-intl`
(l'anglais est mis de côté dans `models/run-detector-en/`), le chargeur regarde
aussi sous `onnx/`, et l'écouteur prend le seuil de `languages.json` quand
`core.eou_threshold` vaut 0 — son nouveau défaut. Les trois points ci-dessous
sont ceux qui ont été traités.

Vérifié le 3 septembre sur HuggingFace. Le dépôt `livekit/turn-detector` sert
l'anglais sur `main` (`model_quantized.onnx`, ce qui est posé dans
`models/run-detector/`) et le multilingue sur des **étiquettes** ; celle
qu'épingle le greffon LiveKit lui-même est **`v0.4.1-intl`**, qui contient
`onnx/model_q8.onnx` (396 Mo), `languages.json` (les seuils par langue) et le
tokenizer. Attention : l'étiquette embarque aussi `model.safetensors` (517 Mo)
et `optimizer.pt` (1 Go), inutiles.

```powershell
# 1. VIDER le dossier d'abord — le chargeur prend le premier .onnx trouvé.
# 2. Télécharger la seule étiquette multilingue, sans les poids d'entraînement.
huggingface-cli download livekit/turn-detector --revision v0.4.1-intl `
  --local-dir models/run-detector `
  --include "onnx/model_q8.onnx" "languages.json" "config.json" "tokenizer.json" `
            "tokenizer_config.json" "special_tokens_map.json" "added_tokens.json" `
            "merges.txt" "vocab.json" "README.md" "LICENSE"
```

Trois choses à savoir avant de brancher :

- `Semantique.__init__` fait `next(dossier.glob("*.onnx"))` — **le premier
  niveau seulement**. Le fichier est sous `onnx/` : le remonter, ou apprendre
  au chargeur à regarder `onnx/` ; sinon « aucun .onnx » alors que tout est là.
- `languages.json` porte un **seuil par langue** ; le code compare `p` à
  `eou_threshold` (0,01) sans le lire. Lire le seuil « fr », ou au moins le
  journaliser à côté du réglage, et **mesurer** comme l'a fait le § 1.8 sur
  l'anglais (phrases finies contre phrases en suspens, en français) avant de
  faire confiance au verdict.
- `models/README.md` pointe encore `model_quantized.onnx` : à mettre à jour.

### 8.2 La borne des 15 s, après coup

Une fois le tour indépendant des segments, la borne ne coupe plus rien. Si on
la monte (≤ 25–30 s, la fenêtre de Whisper), ajouter le chevauchement de
200–300 ms à la coupe (briefing § 1.6) pour ne pas perdre le mot tranché au
milieu — c'est un sujet de transcription.

### 8.3 Deux anonymes ne se rassemblent jamais

`_va_avec` refuse deux phrases sans locuteur. Sans carnet ni modèle
d'empreinte, `_qui()` rend `None` (`roles.autorite()` vide) : sur un poste
personnel sans voix enrôlée, **chaque phrase part quand la suivante arrive**
(« un autre locuteur prend la parole »). Ce n'est pas le cas de ce poste, qui a
un carnet, mais c'est le même symptôme par un autre chemin. La présomption
d'utilisateur unique devrait porter un nom — une sentinelle, jamais `None`.

### 8.4 Le briefing

Au § 1.8, remplacer le paragraphe « `CANDIDAT` » de « ce qui reste à
construire » par un renvoi à ce document : l'état existe dès que l'horloge et
le compteur existent.

---

## 9. Protocole de ré-audit

Ce qui sera vérifié après la correction, dans cet ordre :

1. **L'annexe B, trois scénarios**, code de sortie 0 chacun, textes dans
   l'ordre — sur le code corrigé, sans retouche du script au-delà des noms
   d'attributs internes s'ils ont changé.
2. **Le critère renversé** est présent ; l'ancien (« il part dès que le
   silence revient ») a disparu.
3. **Sur l'arbre** : aucune horloge murale dans la décision de
   `Rassembleur.battre` ; décrément de `_en_vol` dans un `finally` ;
   `sur_fermeture` appelé avant `reinitialiser()` dans `_fermer()` ;
   `_trames_depuis_parole` absent de `reinitialiser()` ; compteur sous verrou.
4. **La contrainte** `rassemblement_ms ≥ silence_ms` + un battement, imposée et
   dite.
5. **La suite entière verte** (`tests/lots.py`).
6. **Une séance réelle** : une dictée de soixante secondes avec des pauses plus
   courtes que `rassemblement_ms` → le journal montre **un** « 🧩 N morceaux en
   un message » et **un** tour ; et la latence entre le dernier mot et le
   départ, mesurée, comparée à `silence_ms + Δ`.

---

## Annexe A — reproduction unitaire (API actuelle)

Vrai `core.voix.rassemblement.Rassembleur`, horloge simulée, réglages du poste.
Rend 1 (coupé) sur le code du 29 août. Après correction, le même scénario
s'écrit avec `battre(occupe, silence_s)` — c'est le critère K-1.

```python
import sys, logging
sys.path.insert(0, r"c:\IA\VocalAgent")
from dataclasses import dataclass
from typing import Optional
from core.voix import rassemblement as ra

@dataclass
class Phrase:
    texte: str
    locuteur: Optional[str]
    role: str = "interruptrice"
    provisoire: bool = False
    inachevee: bool = False
    ms_parole: int = 1000
    audio: object = None

t = [0.0]
livres = []
r = ra.Rassembleur(lambda p: livres.append((t[0], p.texte)),
                   delai_s=3.0, plafond_s=120.0, delai_inacheve_s=8.0,
                   horloge=lambda: t[0])

def a(instant, parle):
    t[0] = instant
    r.battre(parle)

r.accueillir(Phrase("Alors ce que je voudrais faire c'est", "Gauthier"))
x = 0.2
while x < 10.0:                      # l'utilisateur a repris : S1 est ouvert
    a(x, True); x += 0.2
x = 10.2                             # S1 vient de se fermer, Whisper transcrit
while x < 14.0 and r.en_attente:
    a(x, False); x += 0.2
t[0] = 14.0                          # P1 arrive enfin
r.accueillir(Phrase("de reprendre tout le dossier depuis le début.", "Gauthier"))
x = 14.2
while x < 18.0:
    a(x, False); x += 0.2
print(livres)
sys.exit(0 if len(livres) == 1 else 1)
```

Résultat mesuré le 3 septembre :

```
[(10.2, "Alors ce que je voudrais faire c'est"),
 (17.0, "de reprendre tout le dossier depuis le début.")]
```

## Annexe B — reproduction sur la chaîne complète

À poser n'importe où dans le dépôt (il remonte jusqu'à `core/`). Trois
scénarios ; code de sortie 0 si un seul message est livré, 1 sinon.

```
python repro_scellement_en_vol.py borne-dure 2.5
python repro_scellement_en_vol.py detecteur-decoche 2.5
python repro_scellement_en_vol.py borne-dure 0
```

```python
"""Le prompt part-il au milieu ? — reproduction sur la CHAÎNE COMPLÈTE.

Vrai `Ecouteur`, vrai fil de travail, vrai `Rassembleur`. Seule la transcription
est factice — et LENTE, dans la fourchette mesurée sur le poste (2 à 11 s).

Le montage reproduit `Micro` sans carte son : un fil « capture » pousse une
trame toutes les 32 ms dans une file ; un fil « moud » la consomme et appelle
`Ecouteur.trame()`, donc il est BLOQUÉ pendant la transcription, exactement
comme `Micro._moudre`.

Un seul locuteur, UNE seule demande, dite en trois (ou deux) morceaux séparés
par des pauses plus courtes que le rassemblement. Attendu : UN message.
"""
import sys, time, threading, queue, logging
from pathlib import Path

RACINE = Path(__file__).resolve().parent
while not (RACINE / "core").is_dir() and RACINE.parent != RACINE:
    RACINE = RACINE.parent
if not (RACINE / "core").is_dir():
    RACINE = Path(r"c:\IA\VocalAgent")
sys.path.insert(0, str(RACINE))
import numpy as np
from core import config as cf
from core.voix import chaine as ch, moteurs as mt, roles as rl, lecteur as lc
from core.voix.moteurs import factice as fx

MUET = logging.getLogger("repro.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
TRAME = np.full(mt.TRAME, 0.1, dtype="float32")


def trames(ms):
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


def config(**r):
    c = cf.Config(racine=RACINE)
    for k, v in r.items():
        c.ecrire(f"core.{k}", v)
    return c


SCENARIOS = {
    # Votre configuration : détecteur ACTIVÉ (neutralisé → il rend « fini »).
    # 20 s de parole continue : la borne dure ferme EN PLEINE PAROLE, et
    # `_fermer()` transcrit lui-même — écouteur déjà remis à zéro.
    "borne-dure": dict(
        use_turn_detector=True, parole2_ms=20000,
        textes=["alors ce que je voudrais faire c'est",
                "de reprendre tout le dossier depuis le début en vérifiant chaque pièce",
                "parce que la dernière fois on a raté deux pièces jointes."]),
    # Détecteur DÉCOCHÉ : `_prolonger` ne transcrit pas, donc chaque fermeture
    # transcrit dans `_fermer()`, écouteur déjà remis à zéro.
    "detecteur-decoche": dict(
        use_turn_detector=False, parole2_ms=4000,
        textes=["alors ce que je voudrais faire c'est",
                "de reprendre tout le dossier depuis le début."]),
}

nom = sys.argv[1] if len(sys.argv) > 1 else "borne-dure"
DELAI_STT = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5
sc = SCENARIOS[nom]


class SttLente:
    nom = "lente"

    def __init__(self, delai_s, textes):
        self.delai_s, self.textes, self.appels = delai_s, list(textes), []

    def transcrire(self, audio, amorce=""):
        self.appels.append(round(time.monotonic() - T0, 2))
        time.sleep(self.delai_s)
        return self.textes.pop(0) if self.textes else ""


cfg = config(silence_ms=1000, min_speech_ms=400, rassemblement_ms=3000,
             segment_max_ms=15000, tour_max_ms=120000,
             use_turn_detector=sc["use_turn_detector"])
suite = ([0.9] * trames(2000) + [0.0] * trames(1200)
         + [0.9] * trames(sc["parole2_ms"]) + [0.0] * trames(1200)
         + [0.0] * trames(6000))
vad = fx.EcouteFactice(suite)
stt = SttLente(DELAI_STT, sc["textes"])
roles = rl.Roles()
roles.enroler("Gauthier", rl.AUTORITE)
livres = []
T0 = time.monotonic()
k = ch.Chaine(cfg, ecoute=vad, transcription=stt, roles=roles,
              fin_de_tour=fx.FinDeTourFactice(defaut=1.0),
              sur_phrase=lambda p: livres.append(
                  (round(time.monotonic() - T0, 2), p.texte)),
              lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
k._arret.clear()
travail = threading.Thread(target=k._boucle, name="chaine-voix", daemon=True)
travail.start()

file = queue.Queue()
fermetures = []


def capter():
    for _ in range(len(suite)):
        file.put(TRAME)
        time.sleep(0.032)
    file.put(None)


def moudre():
    while True:
        tr = file.get()
        if tr is None:
            return
        seg = k.ecouteur.trame(tr)
        if seg is not None:
            fermetures.append((round(time.monotonic() - T0, 2), seg.texte))
            k._deposer(seg)


threading.Thread(target=capter, daemon=True).start()
m = threading.Thread(target=moudre, daemon=True)
m.start()
m.join()
time.sleep(4.0)
k._arret.set()
k._segments.put(None)
travail.join(2.0)

print(f"scénario « {nom} » — transcription factice : {DELAI_STT} s par segment")
print(f"début des transcriptions (s)      : {stt.appels}")
print(f"segments rendus par l'écouteur    : {fermetures}")
print(f"livraisons au modèle (s, texte)   : {livres}")
print()
if len(livres) == 1 and livres[0][1] == " ".join(sc["textes"]):
    print("VERDICT : UN message, dans l'ordre — la demande est partie entière")
    sys.exit(0)
print(f"VERDICT : {len(livres)} message(s) — la demande a été COUPÉE")
sys.exit(1)
```

Résultats mesurés le 3 septembre sur le code du 29 août :

```
borne-dure 2.5
  début des transcriptions (s)   : [2.97, 18.02, 24.3]
  segments rendus par l'écouteur : [(5.47, …), (20.52, …), (26.8, …)]
  livraisons au modèle           : [(18.17, "alors ce que je voudrais faire c'est"),
                                    (29.86, "de reprendre … pièces jointes.")]
  VERDICT : 2 message(s) — la demande a été COUPÉE

detecteur-decoche 2.5
  livraisons au modèle           : [(8.55, "alors ce que je voudrais faire c'est"),
                                    (13.73, "de reprendre tout le dossier depuis le début.")]
  VERDICT : 2 message(s) — la demande a été COUPÉE

borne-dure 0
  livraisons au modèle           : [(27.39, "alors ce que je voudrais faire c'est de
                                    reprendre … pièces jointes.")]
  VERDICT : UN message, dans l'ordre — la demande est partie entière
```
