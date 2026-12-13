# L'écho dans le décodage — Whisper suit la carte, pas le micro

*Directive du 3 septembre 2026, écrite pour Opus 5. Mesurée sur le code du
3 septembre (après la correction du scellement en vol). Elle répond à la
proposition « barrière sur `_verdict_echo` » et dit pourquoi on ne la construit
pas. Le ré-audit suivra selon le § 9.*

---

## 0. En une page

**Le symptôme.** Lors d'un barge-in, le modèle reçoit les mots de la synthèse
avant ceux de l'utilisateur. Ou, dans l'autre cas mesuré, il ne reçoit
**rien** : le barge-in est jeté avec l'écho.

**Le fait, et il est juste.** Rien ne filtre ce qui entre dans le tampon de
l'écouteur, et **tout ce qui en sort est décodé en bloc** : le pré-filtre
d'écho juge le segment entier, Whisper le reçoit entier, le filet textuel le
juge entier. Or le segment d'un barge-in porte deux voix, et la carte des
zones — `_qui_par_zones`, à 17 ms près — le sait déjà. Elle le sait **après**
la transcription, quand il est trop tard pour redécouper un texte.

**Ce qu'on ne construit pas.** Une barrière dans l'écouteur sur le verdict
d'écho par fenêtre : elle ne rend pas le gain annoncé, elle perd le début de
la phrase de l'utilisateur par construction, et elle couple deux machines à
états tenues séparées à dessein (§ 3).

**Ce qu'on construit.** La règle déjà retenue au § 12.5 et § 14.2 de
`separer_les_voix.md` : **Whisper suit la carte.** À la fermeture, le segment
est découpé aux zones, chaque voix locale est nommée sur ses plages
exclusives, et **seules les plages qui ne sont pas l'assistant sont
décodées** — une passe par plage, amorce chaînée, marges de 200 ms. Les plages
de l'assistant sont écartées, les plages mêlées sont marquées, le filet
textuel s'applique par plage. Le cas ordinaire — une seule voix — ne paie
rien de plus : la sonde de fin de tour a déjà le texte.

**Avant de coder : deux mesures sur le vrai poste** (§ 4), parce que ce
poste est réglé `sortie_audio: casque`, ce qui déclare que le micro n'entend
pas l'assistant. Si les mots de la synthèse arrivent quand même, il faut
savoir par où.

**La preuve** (§ 2) : deux scénarios sur la chaîne réelle, moteurs factices
honnêtes, en annexe. Le premier ne livre rien, le second livre les mots de la
synthèse et donne 8,5 s à Whisper pour 5 s de parole utile.

---

## 1. Le fait, lu dans le code

Les numéros de ligne sont ceux du 3 septembre.

**① Rien ne filtre l'entrée.** `Micro._moudre` passe chaque trame à
`Ecouteur.trame()` sans regarder l'état de la synthèse. C'est voulu — le § 3
dit pourquoi une barrière serait pire — mais il faut le savoir : quand la
synthèse revient au micro, la VAD ouvre un segment sur la voix de l'assistant,
et l'utilisateur qui coupe s'y ajoute.

**② Le pré-filtre juge le bloc.** `Chaine._transcrire`
([chaine.py:329-372](../core/voix/chaine.py#L329)) demande `echo.est_nous`
sur **tout** l'audio du segment. `True` → rien n'est transcrit, `None` ou
`False` → tout l'est. Avec 6 s d'assistant et 1,5 s d'utilisateur, l'empreinte
du bloc ressemble à l'assistant : `True`, et le barge-in disparaît.

**③ Whisper reçoit le bloc.** `Ecouteur._fermer()`
([micro.py:526-573](../core/voix/micro.py#L526)) transcrit le tampon entier,
ou reprend le texte de la sonde de `_prolonger()` (ligne 462), qui portait
elle aussi sur le tampon entier. `transcription.py:126-145` décode ce qu'on lui
donne, `vad_filter` compris ; il ne connaît pas les voix.

**④ Le filet textuel juge le bloc.** `_est_notre_texte`
([chaine.py:1668](../core/voix/chaine.py#L1668)) compare les mots du segment
à ce que la synthèse lisait, au seuil `echo_text_overlap` = 0,7. Sur un bloc
mêlé, soit le recouvrement dépasse le seuil et **les mots de l'utilisateur
partent avec l'écho**, soit il ne l'atteint pas et **les mots de la synthèse
partent au modèle**. Les deux sont faux, et aucun seuil ne les sépare.

**⑤ La carte existe, mais elle arrive après.** `_traiter`
([chaine.py:1301](../core/voix/chaine.py#L1301)) appelle `_qui` → `_zones` →
`_qui_par_zones` (lignes 1805-1901), qui découpe le segment aux bornes de
segmentation-3.0, empreinte chaque voix locale sur ses zones exclusives, et
la nomme — **y compris l'assistant** : `chef.nom == di.ASSISTANT` rend
`echo=True` (ligne 1901). Puis `_traiter` jette tout le segment (ligne 1337)
ou le garde tout entier. Le texte, lui, est déjà d'un seul tenant.

C'est le « trou » du § 7.0 de `separer_les_voix.md`, mot pour mot : *on
transcrit avant de savoir qui parle*. Le barge-in par-dessus la synthèse en
est simplement le cas le plus fréquent, parce que l'assistant y est toujours
l'une des deux voix.

---

## 2. La preuve

Script en annexe : vrai `Ecouteur`, vrai `_traiter`, vrai `_qui_par_zones`,
vrai `Suivi`. Trois moteurs factices **honnêtes** — ils lisent le contenu de
l'audio : la segmentation rend les plages exactes, l'empreinteur rend un
vecteur proportionnel aux voix présentes, la transcription note la durée
reçue et rend le texte des voix qu'elle contient. La synthèse est déclarée en
lecture ; `_dernier_assistant` porte son texte.

| Scénario | Signal | Whisper reçoit | Le modèle reçoit |
|---|---|---|---|
| **court** | assistant 6 s · mélange 0,5 s · utilisateur 1,5 s | **rien** (pré-filtre : c'est nous) | **rien** — le barge-in est perdu |
| **long** | assistant 2 s · mélange 0,5 s · utilisateur 5 s | **8,5 s**, dont 30 % d'assistant | « voici le dossier oui arrête tout de suite … » — les mots de la synthèse **devant** ceux de l'utilisateur, attribués à Gauthier |

Attendu dans les deux cas : une phrase de Gauthier, le texte de l'utilisateur
seul, et aucune passe de Whisper sur de l'audio portant la voix de
l'assistant. Le script rend 0 quand c'est le cas.

Ce qui est établi par cette preuve, et rien de plus : **le décodage en bloc
est ce qui casse**, dans les deux sens. Ce qu'elle n'établit pas : que l'écho
est bien acoustique sur ce poste — c'est le § 4.

---

## 3. Ce qu'on ne construit pas : la barrière sur `_verdict_echo`

La proposition : tant que `_verdict_echo is True`, les trames vont au
pré-roll au lieu d'ouvrir un segment ; au basculement, le tampon s'ouvre et
le pré-roll rend les premières syllabes. Trois raisons de ne pas la
construire, chacune lisible dans le code.

**Elle ne rend pas le gain annoncé.** `Echo.est_nous` ne rend `True` que si
la similarité à la voix de synthèse atteint `echo_veto_similarity` — **0,65**
sur ce poste — et, en duel avec le carnet, si l'écart dépasse
`bargein_contrast_margin`. Pendant un mélange, le verdict est `None`, et au
doute on garde. Le gain réel vaut la part de fenêtres reconnues comme nous,
que `_conclure_sur_le_couplage` mesure déjà. Le « 9,47 s → 2,3 s » est le
résultat d'un banc où la VAD factice dit « parole » et où le verdict est
`True` d'un bout à l'autre ; ce n'est pas une mesure du poste.

**Elle perd le début de la phrase, par construction.** Le verdict est rendu
par fenêtre — `_trames_fenetre_echo`, rognée pour tenir sous 700 ms — et il
est rendu **à la fin** de la fenêtre. Celle qui contient l'attaque de
l'utilisateur est jugée sur un mélange que la synthèse domine. Si elle rend
encore `True`, ces 700 ms sont jetées, moins 300 ms de pré-roll. Le pré-roll
ne rattrape qu'un verdict qui bascule en moins de 300 ms, ce qu'une fenêtre de
700 ms ne peut pas faire. Le mot perdu est le mot-frontière — le premier de
l'interrupteur, celui que le § 14.2 dit être précisément le plus précieux.

**Elle couple deux machines à états.** Le cycle de vie du segment appartient
à la VAD (fil audio) ; le verdict d'écho appartient au surveillant de barge-in
(`_surveiller`), avec son propre rythme et ses propres remises à zéro. La
docstring de `Micro` explique pourquoi on ne les mêle pas, et le § 14.6 du
briefing tranche la propriété : *le VAD possède le segment, la carte possède
les zones*. Une barrière ferait décider le segment par un verdict qui n'est
pas le sien.

Une variante — rogner la **tête** du tampon à la fermeture avec les verdicts
enregistrés pendant la capture — n'a pas ces deux derniers défauts, mais elle
garde la granularité de la fenêtre (700 ms) là où la carte donne 17 ms. Elle
n'apporte rien que le § 5 ne donne mieux.

---

## 4. Mesurer d'abord, sur le vrai poste

Aucun code avant ces deux chiffres. Ils ne demandent aucun développement :
le journal les écrit déjà.

*Prémisse corrigée le 3 septembre au soir : `config.json` porte désormais
`sortie_audio: haut-parleur`, entrée « ReSpeaker 4 Mic Array », sortie
« Mappeur de sons Microsoft ». Le poste a basculé du casque au haut-parleur en
séance, et la bascule a été enregistrée. Dans ce montage le micro entend
l'assistant par construction ; la branche « N ≈ 0 » devient improbable. M1
reste une mesure — le montage change d'une séance à l'autre, et le carnet est
par micro.*

**M1 — le micro entend-il l'assistant, ici, et à quelle part ?** À la fin
de chaque lecture, `_conclure_sur_le_couplage` compte la part des fenêtres où
l'on s'est reconnu. **Mais elle ne l'écrit que lorsque la conclusion
change** : une ligne « 🎧 le micro entend l'assistant (N %) » à la première
lecture qui franchit `echo_part_lecture`, puis plus rien ; trois lectures
sous le seuil ne produisent qu'un « n'entend PAS », sans chiffre. Le relevé
« N par lecture » n'existe donc pas dans le journal d'aujourd'hui.

**Instrument autorisé avant M1** — ce n'est pas une correction, c'est une
ligne de journal : dans `_conclure_sur_le_couplage`, écrire **à chaque
lecture**, inconditionnellement, « 🎧 lecture achevée : M fenêtres mesurées,
K reconnues comme nous (N %) », et « aucune fenêtre mesurée » quand M = 0
(pas de référence de voix de synthèse, lecture trop courte). Faire lire trois
réponses longues, relever les trois N.

**Le journal doit être capturé en UTF-8.** `logging.basicConfig` écrit sur
`stdout` ; redirigé vers un fichier ou un tube sous Windows, `stdout` est en
cp1252, et **toute ligne portant un émoji lève une erreur de journalisation**
(mesuré : `UnicodeEncodeError`, la ligne part sur `stderr` sous la forme
`Message: "\U0001f465 …"` avec les accents remplacés). Un relevé qui cherche
« 👥 » ou « c'était » n'y trouvera rien et comptera zéro sans le dire. Lancer
avec `$env:PYTHONUTF8 = "1"`, et écrire les motifs du relevé sans émoji ni
accent (« voix dans la phrase », « tait ma propre voix »).

- N élevé (≥ `echo_part_lecture`, 50 %) : l'écho est acoustique — le casque
  fuit dans le micro-perche, ou la sortie n'est pas celle qu'on croit. Passer
  `sortie_audio` à `auto` ou `haut-parleur`, sinon le régime de barge-in
  raisonne à l'envers (« au casque, pas de mélange à défaire »). Puis
  construire le § 5.
- N ≈ 0 : la voix de synthèse **n'est pas dans le signal**, et le § 5 ne
  changera rien au symptôme. Chercher l'autre chemin — un périphérique en
  « écouter ce périphérique », un mixage stéréo, une sortie renvoyée en
  entrée — avant d'écrire une ligne.

**M2 — ce que Whisper reçoit aujourd'hui.** faster-whisper journalise
`Processing audio with duration mm:ss` à chaque passe. Sur dix barge-ins,
relever ces durées, et les lignes « 👥 N voix dans la phrase » et « 🔇 c'était
ma propre voix » qui les suivent. C'est la distribution de départ, et c'est
contre elle que le gain du § 5 se mesurera — pas contre un banc.

---

## 5. La règle, et le changement

### 5.1 La règle

> À la fermeture d'un segment, la carte des zones décide **ce qui est
> décodé** : une passe par plage exclusive d'une voix qui n'est pas
> l'assistant, avec marges ; les plages de l'assistant ne sont pas décodées ;
> les plages mêlées ne sont pas décodées et sont marquées ; le filet textuel
> s'applique par plage. Une seule voix, aucune zone mêlée : le texte de la
> sonde sert tel quel, et rien de plus n'est payé.

C'est le § 12.5 (*Whisper suit la carte*) et le § 14.2 (*une passe par plage
exclusive, amorce chaînée ; zones mêlées rendues `[collision entre X et Y]`*)
de `separer_les_voix.md`, appliqués. Zéro réglage neuf.

### 5.2 Prérequis — l'état de la synthèse attaché à la trame, à la capture

*Ajouté après la seconde proposition d'Opus 5, qui a raison sur ce point.*

Une trame qui sort de la file `Micro._attente` ne dit plus **quand** elle a
été captée ni **si la synthèse sonnait** à cet instant. Or trois défenses
lisent `lecteur.parle` ou `depuis_la_fin_s` **au moment où elles traitent**,
pas au moment de la capture — et le fil qui moud est en retard de toute la
durée de la sonde (2 à 11 s) :

- `_est_notre_texte` : si la lecture s'est achevée depuis plus de
  `echo_guard_s` (1,5 s) quand le texte arrive, le filet se désarme —
  précisément sur le segment qui contenait l'écho ;
- `_qui_par_zones` : `pendant_tts` durcit l'exigence d'après l'état
  **actuel** du lecteur, pas celui du segment ;
- `_surveiller` : le verdict d'écho est calculé sur des trames captées
  pendant la lecture, avec `depuis` lu après.

**Le geste.** Dans le rappel de capture — et seulement là, parce que c'est le
seul endroit qui voit la trame à l'heure juste — pousser dans la file un
triplet `(instant, la_synthese_sonne, trame)` : `time.monotonic()` et
`lecteur.parle`, deux lectures d'attribut, rien de plus, le rappel reste
minuscule. L'écouteur reporte sur le `Segment` les **plages de temps où la
synthèse sonnait**, en secondes depuis le début du tampon (pré-roll compris).
Les trois défenses lisent ce fait-là au lieu de l'horloge du moment.

**Ce que ce marquage ne décide PAS : ce qui est décodé.** « La synthèse
sonnait » n'est pas « seule la voix de l'assistant est là » — pendant un
barge-in, elle sonne **et** l'utilisateur parle, dans les mêmes trames. Jeter
ou ne pas décoder les trames marquées perdrait l'attaque de l'utilisateur
exactement comme la barrière du § 3, avec une meilleure horloge. Ce qui
sépare les deux voix dans ces trames-là, c'est **la carte**, et elle seule
(§ 5.4). Le marquage dit *où chercher l'assistant* ; la carte dit *où il
est*.

Deux réserves à connaître. Le marquage est décalé du **retard de sortie**
(tampon du lecteur, haut-parleur, pièce) : quelques dizaines à centaines de
millisecondes, à mesurer une fois (§ 13.5 de `separer_les_voix.md`) — assez
juste pour un filet textuel et un durcissement, pas pour l'ancre du § 14.3
sans correction. Et **rien n'est jeté** : le pré-roll reste intact, le
marquage est une annotation.

**Critère (C-0, à ajouter en tête du § 6).** Un segment capté pendant une lecture qui s'achève avant
son traitement porte ses plages « synthèse sonnait » ; `_est_notre_texte`
s'applique à lui même si `depuis_la_fin_s` dépasse la garde au moment du
traitement ; le rappel de capture ne fait toujours qu'une copie, un niveau,
et ces deux lectures (le critère « B ter » reste vert).

### 5.3 Où le décodage se fait

**La transcription pleine quitte `Ecouteur._fermer()` et passe dans
`Chaine._traiter()`, après la carte.** Ce qui reste à l'écouteur :

- la **sonde** de `_prolonger()` — elle décide de fermer, elle a besoin du
  texte avant la fermeture, elle ne bouge pas (le § 14.2 la raccourcira un
  jour à la queue du locuteur courant, pas maintenant) ;
- la **zone grise** (`COURT`, < 400 ms) — Whisper y arbitre « un mot ou une
  toux », et un morceau de moins d'une demi-seconde ne se segmente pas de
  toute façon.

`Segment` gagne `texte_sonde` : le texte de la sonde quand elle a porté sur
exactement ce tampon (le cache existant, ligne 470), sinon vide. `texte`
reste, mais c'est la chaîne qui le remplit. `_sur_segment` est appelé
**après** le décodage, pour que l'écran voie un segment avec son texte.

Deux effets à nommer. Le fil `micro-moud` **n'est plus bloqué** par le
décodage final, seulement par la sonde : le retard de capture pendant lequel
`parle` ment se raccourcit d'autant. Et le décodage tourne désormais dans le
fil de travail, **sous le compteur `_en_vol`** : le rassembleur ne peut pas
sceller pendant qu'il a lieu — c'est exactement ce que la correction du
scellement garantit, et il n'y a rien à ajouter.

### 5.4 Qui décode quoi

`_qui_par_zones` fait déjà la moitié du travail — découpe, empreinte par voix
locale sur ses zones exclusives, nom par contraste, assistant compris. La
séparer en deux : `_nommer_les_zones(audio, zones) → {local: Voisin}`, puis
la décision d'attribution qu'elle porte aujourd'hui. Le plan de décodage se
lit dans ce dictionnaire :

| Plage | Décodée ? | Ce qu'on en fait |
|---|---|---|
| exclusive, nommée **assistant** | **non** | écartée, dite au journal (« 🔇 6,0 s de ma propre voix, non décodées ») |
| exclusive, nommée **une voix du carnet** | oui | texte, filet textuel, rôle |
| exclusive, **non nommée** (doute, inconnu, < 0,5 s de voix seule) | oui | texte ; la politique des inconnus s'applique comme aujourd'hui |
| **mêlée** | **non** | marquée `[collision entre X et l'assistant]` si elle dure au moins `overlap_smoothing_s`, sinon rien |
| silence | non | rien |

Une **plage** est une suite maximale de zones exclusives de la même voix
locale, séparées au plus par du silence — pas une zone : on décode la phrase
d'une personne, pas ses tranches. Chaque plage reçoit **200 ms de marge** de
chaque côté, rognées aux bornes du segment (briefing § 1.6 : Whisper répare
les consonnes coupées). L'**amorce** d'une plage est le texte de la plage
décodée juste avant.

**Le cas ordinaire ne paie rien.** Une seule voix locale, aucune zone mêlée,
et cette voix n'est pas l'assistant : si `texte_sonde` existe, c'est le texte —
aucune passe ; sinon une passe sur tout l'audio, comme aujourd'hui. Le surcoût
— N−1 passes — ne se paie que là où le résultat actuel est faux. C'est le
profil du § 13 bis.

**Sans carte** — pas de moteur de segmentation, audio trop court, découpe en
échec — on décode le bloc comme aujourd'hui. Repli explicite, journalisé.

### 5.5 Ce qui remonte

Chaque plage décodée passe le **filet textuel** seule : une plage dont les
mots sont ceux que la synthèse lisait est écartée — c'est le rattrapage
quand l'empreinte n'a pas su nommer l'assistant — et les autres survivent.
Aujourd'hui le filet est tout ou rien ; c'est le ④ du § 1.

Puis **une `Phrase` par suite de plages de même nom**, dans l'ordre du temps,
chacune avec son locuteur, son rôle et son `inachevee`, remise au rassembleur
une par une. Dans le cas ordinaire c'est une phrase, comme aujourd'hui. Avec
deux personnes dans le segment, c'en est deux, et `_va_avec` fait ce qu'il
sait faire : la première part quand la seconde arrive. Le marqueur de
collision entre dans le texte de la phrase qui le précède.

`echo` cesse d'être un verdict sur le segment : un segment est « notre écho »
quand **aucune** plage ne reste après l'écartement des plages de l'assistant
et le filet. Alors seulement on ne remonte rien, et on le dit comme
aujourd'hui.

### 5.6 Ce que ça ne fait pas, et pourquoi

- **Les plages mêlées ne sont pas décodées.** C'est la doctrine (§ 12.4 :
  *ne pas l'embedder*, et le § 14.2 pour le décodage). L'attaque d'un
  barge-in y tombe souvent ; le § 6.1 répond par la pause, qui rend la
  fenêtre suivante propre, et par la conservation de ce qui est capté pendant
  la pause. M2 dira combien dure cette zone en pratique ; si elle est longue
  et que Whisper y rend quelque chose d'exploitable, ce sera une décision à
  prendre sur des chiffres, pas ici.
- **La sonde reste sur le tampon entier.** La raccourcir à la queue du
  locuteur courant est le § 14.2 ; il demande la mesure de la durée d'une
  sonde (§ 13.4). Pas maintenant.
- **Pas d'ancre TTS par planning** (§ 14.3). L'assistant est nommé par
  empreinte, comme aujourd'hui ; l'ancre viendra avec la carte glissante.

---

## 6. Critères d'acceptation — à écrire AVANT le code

Bancs concernés : `etape13_voix.py` (l'écouteur, la chaîne),
`etape15_qui_parle.py` (les zones et les rôles). Les moteurs honnêtes de
l'annexe sont à reprendre tels quels : ils rendent la situation exacte que
casse le bloc, et aucun vrai modèle ne se laisse conduire à ce point.

- **C-1, le scénario « court ».** Le script de l'annexe rend 0 : une phrase de
  Gauthier, « oui arrête tout de suite », et aucune passe de transcription
  sur de l'audio portant la voix de l'assistant. La durée reçue par Whisper
  est celle de la plage de l'utilisateur plus les marges — 1,9 s, pas 8.
- **C-2, le scénario « long ».** Idem : le texte livré ne contient pas « voici
  le dossier ».
- **C-3, le cas ordinaire, détecteur coché.** Une seule voix : **une**
  transcription par segment, celle de la sonde, réutilisée. Les critères
  « B quater — une phrase n'est transcrite qu'une fois » restent verts.
- **C-4, le cas ordinaire, détecteur décoché.** Une seule transcription, faite
  par la chaîne : `Ecouteur._fermer()` rend le segment **sans** avoir appelé
  le moteur (compteur à 0 au retour de `_fermer`, à 1 après `_traiter`).
- **C-5, sans carte.** Sans moteur de segmentation, le texte est celui du
  bloc, identique à aujourd'hui.
- **C-6, le filet par plage.** Deux plages nommées, dont une reprend mot pour
  mot `_dernier_assistant` : elle est écartée, l'autre est livrée.
- **C-7, la zone mêlée.** Elle ne reçoit ni empreinte ni transcription ; le
  marqueur n'apparaît que si elle dure au moins `overlap_smoothing_s`.
- **C-8, deux personnes.** Gauthier puis Marie dans un segment : deux phrases,
  dans l'ordre, chacune avec son nom et son rôle ; le rassembleur livre la
  première à l'arrivée de la seconde.
- **C-9, les marges.** Une plage est étendue de 200 ms de chaque côté, jamais
  au-delà des bornes du segment.
- **C-10, l'écran.** `_sur_segment` reçoit le segment avec son texte final.
- **C-11, l'écho complet.** Un segment dont toutes les plages sont
  l'assistant ne remonte rien et le dit — comme aujourd'hui.

Et la suite entière verte (`tests/lots.py --tout`, les trois rouges connus
mis à part).

---

## 7. Pièges

1. **Ne pas décoder la plage de l'assistant « pour le filet »**. Le filet sert
   aux plages que l'empreinte n'a pas su nommer ; une plage nommée assistant
   est écartée avant Whisper, c'est tout le gain.
2. **Ne pas retranscrire le cas ordinaire.** Sans `texte_sonde` réutilisé, le
   détecteur coché coûte deux passes par phrase — le défaut que « B quater »
   a déjà fermé une fois.
3. **`vad_filter` de faster-whisper peut rendre vide** sur une plage courte.
   Le journal le dit ; on ne remplace pas par le bloc.
4. **Les marges ne sont pas un réglage.** 200 ms, origine : briefing § 1.6,
   arbitraire assumée. Pas de clé de configuration.
5. **Rien dans l'écouteur, rien dans `_surveiller`.** La barrière du § 3 ne
   revient pas par une porte dérobée.
6. **Une plage, pas une zone.** Décoder zone par zone hacherait la phrase aux
   hésitations du modèle ; le lissage existe pour ça, et la plage regroupe ce
   qu'il a laissé.
7. **L'ordre des phrases** est celui du temps, jamais celui des durées ou des
   noms.
8. **Éprouver sur l'arbre**, pas sur le texte des commentaires.

---

## 8. Après cette directive

- La **sonde sur la queue du locuteur courant** (§ 14.2), après mesure de la
  durée d'une sonde (§ 13.4).
- L'**ancre TTS par accord bilatéral** (§ 14.3), qui nomme l'assistant sans
  empreinte — utile quand la voix de synthèse change en séance.
- La **carte glissante** et le raccommodage (§ 12), dont ce document est la
  première pierre : décoder par plage est ce que « Whisper suit la carte »
  demande, et il le demande de la même façon quand la carte sera continue.
- `separer_les_voix.md` § 7.0 (« le trou ») : à marquer comme fermé, en
  renvoyant ici.

---

## 9. Protocole de ré-audit

1. **M1 et M2 relevés avant le code**, chiffres au journal ou dans ce
   document. Sans eux, rien n'est audité.
2. **L'annexe, deux scénarios**, code de sortie 0 chacun.
3. **Sur l'arbre** : `Ecouteur._fermer()` n'appelle plus le moteur de
   transcription pour un segment `PAROLE` ; le décodage vit dans `_traiter()`
   après `_zones()` ; le filet est appelé par plage ; aucune lecture de
   `_verdict_echo` hors de `_surveiller` et du barge-in.
4. **Le cas ordinaire** : compteur de transcriptions à 1 par segment,
   détecteur coché ou non.
5. **Suite verte**.
6. **Séance réelle** : dix barge-ins sur haut-parleur (ou sur ce casque si
   M1 dit qu'il fuit). Au journal, les durées reçues par Whisper avant/après
   (M2), et pour chaque barge-in : les mots de l'utilisateur au modèle, ceux
   de la synthèse absents.

---

## Annexe — reproduction sur la chaîne complète

À poser n'importe où dans le dépôt. Deux scénarios ; code de sortie 0 si la
parole de l'utilisateur seule est décodée et livrée.

```
python repro_echo_dans_le_decodage.py court
python repro_echo_dans_le_decodage.py long
```

```python
"""Un barge-in par-dessus la synthèse : que reçoit Whisper, et que reçoit le
modèle ? — reproduction sur la CHAÎNE COMPLÈTE, sans fil ni carte son.

Vrai `Ecouteur`, vrai `_traiter`, vraie découpe par zones (`_qui_par_zones`),
vrai `Suivi`. Trois moteurs sont factices et HONNÊTES : ils lisent le contenu
de l'audio qu'on leur donne, comme un vrai modèle le ferait.

Le signal encode la voix par sa valeur d'échantillon :
    0,3 = l'assistant (synthèse captée par le micro)
    0,4 = mélange assistant + utilisateur               0,5 s
    0,1 = l'utilisateur seul
    0,0 = silence                                       1,2 s (ferme le segment)

  • la segmentation factice rend les zones exactes de ces plages ;
  • l'empreinteur factice rend un vecteur proportionnel aux voix présentes
    (utilisateur → [1,0,0], assistant → [0,1,0], mélange → entre les deux) ;
  • la transcription factice note la DURÉE d'audio reçue et rend le texte des
    voix présentes dans cet audio.

Attendu (règle « Whisper suit la carte ») : UNE phrase de Gauthier, le texte
de l'utilisateur seul, et aucune transcription d'une plage qui contient la
voix de l'assistant. Code de sortie 0 dans ce cas, 1 sinon.
"""
import sys, logging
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
from core.voix.moteurs.chevauchement import Zone

MUET = logging.getLogger("repro.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

ASSISTANT, MELANGE, UTILISATEUR = 0.3, 0.4, 0.1

# DEUX SCÉNARIOS, DEUX PANNES. « court » : 6 s d'assistant, 1,5 s
# d'utilisateur — la voix dominante est la nôtre, tout est jeté comme écho, le
# barge-in est perdu. « long » : 2 s d'assistant, 5 s d'utilisateur — le bloc
# passe, et le modèle reçoit les mots de la synthèse devant ceux de
# l'utilisateur. Dans les deux cas, décoder le bloc est ce qui casse.
SCENARIOS = {
    "court": dict(assistant_ms=6000, utilisateur_ms=1500,
                  texte_assistant="voici ce que je voulais te dire à propos du dossier",
                  texte_utilisateur="oui arrête tout de suite"),
    "long": dict(assistant_ms=2000, utilisateur_ms=5000,
                 texte_assistant="voici le dossier",
                 texte_utilisateur="oui arrête tout de suite je voudrais "
                                   "reprendre le dossier depuis le début"),
}
SC = SCENARIOS[sys.argv[1] if len(sys.argv) > 1 else "court"]
TEXTE_ASSISTANT = SC["texte_assistant"]
TEXTE_UTILISATEUR = SC["texte_utilisateur"]


def config(**r):
    c = cf.Config(racine=RACINE)
    for k, v in r.items():
        c.ecrire(f"core.{k}", v)
    return c


def part(audio, valeur):
    a = np.asarray(audio)
    return float((np.abs(a - valeur) < 0.01).mean()) if len(a) else 0.0


class ZonesHonnetes:
    """Rend les plages EXACTES du signal, comme segmentation-3.0 à 17 ms."""
    nom = "zones-factices"

    def decouper(self, audio, lissage_s=0.15):
        a = np.asarray(audio)
        etiquettes = np.full(len(a), -1)
        etiquettes[np.abs(a - ASSISTANT) < 0.01] = 0          # loc 0
        etiquettes[np.abs(a - UTILISATEUR) < 0.01] = 1        # loc 1
        etiquettes[np.abs(a - MELANGE) < 0.01] = 2            # {0, 1}
        ensembles = {-1: frozenset(), 0: frozenset({0}), 1: frozenset({1}),
                     2: frozenset({0, 1})}
        zones, depuis = [], 0
        for i in range(1, len(a) + 1):
            if i == len(a) or etiquettes[i] != etiquettes[depuis]:
                zones.append(Zone(debut_s=depuis / mt.SR, fin_s=i / mt.SR,
                                  locuteurs=ensembles[int(etiquettes[depuis])]))
                depuis = i
        return zones

    def part_melangee(self, audio):
        return part(audio, MELANGE)


class EmpreinteurHonnete:
    """Le vecteur d'une plage dit QUI y parle, à proportion de sa présence."""
    nom = "empreinte-factice"

    def empreinte(self, audio):
        u = part(audio, UTILISATEUR)
        s = part(audio, ASSISTANT)
        m = part(audio, MELANGE)
        if u + s + m == 0.0:
            return None
        v = np.array([u + 0.5 * m, s + 0.5 * m, 0.0])
        return list(v / np.linalg.norm(v))


class SttHonnete:
    """Note ce qu'on lui donne, rend le texte des voix présentes."""
    nom = "stt-factice"

    def __init__(self):
        self.appels = []          # (durée s, part assistant, part utilisateur)

    def transcrire(self, audio, amorce=""):
        s, u = part(audio, ASSISTANT) + part(audio, MELANGE), part(audio, UTILISATEUR)
        self.appels.append((round(len(audio) / mt.SR, 2), round(s, 2), round(u, 2)))
        morceaux = []
        if s > 0.02:
            morceaux.append(TEXTE_ASSISTANT)
        if u > 0.02:
            morceaux.append(TEXTE_UTILISATEUR)
        return " ".join(morceaux)


cfg = config(silence_ms=1000, min_speech_ms=400, rassemblement_ms=0,
             use_speaker_gate=True, diarize=True)
stt = SttHonnete()
phrases, rejets = [], []
roles = rl.Roles({"Gauthier": rl.AUTORITE})
k = ch.Chaine(cfg, ecoute=fx.EcouteFactice(defaut=0.9), transcription=stt,
              empreinte=EmpreinteurHonnete(), chevauchement=ZonesHonnetes(),
              roles=roles, voix={"Gauthier": [1.0, 0.0, 0.0]},
              assistant=[0.0, 1.0, 0.0],
              sur_phrase=phrases.append, sur_rejet=rejets.append,
              lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
# LA SYNTHÈSE LIT : c'est la définition du barge-in.
k.lecteur._parle = True
k._dernier_assistant = TEXTE_ASSISTANT


def signal(valeur, ms):
    n = ms * mt.SR // 1000
    return np.full(n, valeur, dtype="float32")


audio = np.concatenate([signal(ASSISTANT, SC["assistant_ms"]), signal(MELANGE, 500),
                        signal(UTILISATEUR, SC["utilisateur_ms"]), signal(0.0, 1200)])
parole_ms = SC["assistant_ms"] + 500 + SC["utilisateur_ms"]
vad = k.moteurs[mt.ECOUTE]
vad.suite = [0.9] * (parole_ms * mt.SR // 1000 // mt.TRAME) + [0.0] * 200
segments = []
for i in range(0, len(audio) - mt.TRAME + 1, mt.TRAME):
    seg = k.ecouteur.trame(audio[i:i + mt.TRAME])
    if seg is not None:
        segments.append(seg)
        k._traiter(seg)

print(f"scénario « {sys.argv[1] if len(sys.argv) > 1 else 'court'} » — assistant {SC['assistant_ms']} ms, mélange 500 ms, utilisateur {SC['utilisateur_ms']} ms")
print(f"segments fermés                 : {len(segments)}")
print(f"transcriptions (s, part assist., part utilis.) : {stt.appels}")
print(f"phrases livrées au modèle       : {[(p.locuteur, p.texte) for p in phrases]}")
print(f"rejets affichés                 : {rejets}")
print()
seule = (len(phrases) == 1 and phrases[0].texte == TEXTE_UTILISATEUR
         and phrases[0].locuteur == "Gauthier")
propre = all(s < 0.02 for _, s, _ in stt.appels)
if seule and propre:
    print("VERDICT : la parole de l'utilisateur seule est décodée et livrée")
    sys.exit(0)
if not phrases:
    print("VERDICT : RIEN n'est livré — le barge-in de l'utilisateur est perdu "
          "avec l'écho")
elif not seule:
    print("VERDICT : le modèle reçoit autre chose que la parole de l'utilisateur")
if not propre:
    print("VERDICT : Whisper a reçu de l'audio portant la voix de l'assistant")
sys.exit(1)
```

Résultats mesurés le 3 septembre sur le code du jour :

```
court — assistant 6000 ms, mélange 500 ms, utilisateur 1500 ms
  transcriptions : []
  phrases livrées : []
  VERDICT : RIEN n'est livré — le barge-in de l'utilisateur est perdu avec l'écho

long — assistant 2000 ms, mélange 500 ms, utilisateur 5000 ms
  transcriptions : [(8.51, 0.3, 0.59)]
  phrases livrées : [('Gauthier', 'voici le dossier oui arrête tout de suite je
                      voudrais reprendre le dossier depuis le début')]
  VERDICT : le modèle reçoit autre chose que la parole de l'utilisateur
  VERDICT : Whisper a reçu de l'audio portant la voix de l'assistant
```
