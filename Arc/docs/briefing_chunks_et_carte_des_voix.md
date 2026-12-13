# Briefing — Mode streaming : segmentation, décodage des chunks et carte des voix

## 0. Objectif

Segmenter au plus juste les phrases de chaque locuteur pendant l'enregistrement, et décoder les phrases complètes pendant que la suivante est encore en cours de capture. Le pipeline est asynchrone : Pyannote segmente en continu, Whisper décode par segment dans un worker séparé.

**Principe directeur** : la segmentation est pilotée par l'audio (Pyannote), jamais par le texte. Le texte ne peut qu'ajouter de la patience, jamais couper.

---

## 1. Algorithme d'analyse des chunks

1. Pyannote produit des segments audio fermés par un silence, avec attribution de locuteur (§ 3–5).
2. Quand Pyannote considère un segment complet, on tente de le décoder avec Whisper.
3. On évalue la confiance des derniers tokens du segment décodé (`avg_logprob` / `no_speech_prob` du dernier segment Whisper, chute de confiance sur la fin).
4. Si les derniers tokens sont faibles **et** que le segment suivant est du même locuteur → on n'émet pas : on accumule les chunks audio. Une fois les deux segments complets à la suite, on décode l'ensemble fusionné. On itère tant que la condition tient.
   Justification : Whisper décode mieux avec du contexte ; fusionner les chunks lui donne des tokens plus certains qu'un décodage segment par segment.
5. Si la confiance est bonne → le segment est émis comme final.

**Ce qui coupe l'accumulation (émission forcée)** :
- un silence long (seuil configurable, plafond dur) ;
- un changement de locuteur (bascule sur la carte, § 3).

Rien d'autre.

### RunDetector

- Optionnel, activable dans la config.
- Rôle unique : **patience**. Il analyse le texte décodé et ne peut que dire « attends, l'utilisateur n'a pas terminé » (fin sur connecteur, énumération ouverte, préposition en suspens, hésitation terminale, « … »). Il rallonge le délai avant émission ; il ne peut jamais provoquer une coupe ni raccourcir le délai en dessous de la valeur par défaut. Le plafond de silence s'impose à lui.
- Motif : Whisper « répare » les phrases tronquées en phrases complètes (mesuré : 1 cas sur 3 conserve les « … »). Un texte qui semble complet n'apporte donc aucune information ; un texte qui semble inachevé est fiable.

### Contraintes techniques

- Découpe avec chevauchement de 200–300 ms plutôt qu'à la frontière exacte du silence (éviter la perte de consonnes finales et le réflexe de réparation).
- Passer le texte des segments déjà finalisés en `initial_prompt` du segment suivant.
- Chaque décision (émission, accumulation, coupe) doit être journalisée avec son motif lisible.
- Le seuil de « tokens faibles » (étape 3) est exposé en config et doit être mesuré sur les extraits tronqués de test avant d'être figé.

### Hors périmètre

Pas de détection sémantique de frontière entre demandes : si plusieurs demandes s'enchaînent sans coupe audio, elles vont dans le même prompt, le LLM principal fait le tri.

---

## 2. Tampon circulaire : plafond de mémoire, pas seuil de démarrage

Le tampon de 10 s n'a pas d'état plein/vide. Toute passe travaille sur son contenu courant. **Aucun composant ne conditionne son démarrage à la durée d'audio disponible**, sauf l'attribution d'identité, qui peut s'abstenir explicitement avec motif.

- Le métronome se réveille sur la première trame VAD avec passe immédiate ; la carte est calculée sur ce que contient le tampon, fût-ce 400 ms de parole.
- L'horizon de validation est compté en passes (deux passes consécutives avec la même étiquette), pas en secondes.
- Le décodage suit les segments, pas la fenêtre : dès qu'un segment est fermé et que ses trames sont validées, il part à Whisper.
- Les 10 s ne servent qu'au raccommodage entre fenêtres (trames partagées) et au pré-roll rétrospectif.
- En début de session, l'attribution de locuteur peut s'abstenir quelques secondes (bornes de niveau inconnues, aucune zone exclusive) ; le texte part quand même, étiqueté « locuteur en doute ». C'est l'identité qui attend, pas la transcription.

---

## 3. Architecture « métronome + carte »

- Pyannote tourne en continu sur une **carte glissante de 10 s** en tampon circulaire (pas fixe court), pas à la demande. La segmentation est rétrospective : la première passe voit le début et le pré-roll.
- **Métronome cadencé par le signal, pas par l'horloge** : il ne tourne que s'il y a de quoi cartographier (parole vue par le VAD, ou synthèse jouant en haut-parleur). Coût au silence : zéro.
- Plusieurs consommateurs lisent la même carte à des patiences différentes : l'attribution attend la fermeture du segment et lit la carte entière ; le veto d'écho lit la tranche où la synthèse jouait. Les coûts d'erreur vivent dans les seuils de lecture, pas dans le rythme de mesure.
- **Raccommodage entre fenêtres** : appariement des indices locaux par accord de co-activation sur les trames partagées (hongrois), sans empreinte — pas de circularité. Un loc avec moins de 0,5 s dans la zone partagée ne s'apparie pas : nouvel indice.
- **Horizon de validation** : une trame est validée quand deux passes successives lui donnent la même étiquette. Le flux vers Whisper part en retrait de cet horizon, **découpé aux changements de locuteur** (chaque bascule = flush), zones mêlées bornées et rendues `[collision entre X et Y]`.
- **Irrévocabilité** : une décision prise ne se rétracte pas ; un flip d'étiquette au-delà de l'horizon se journalise et ne s'exécute pas.

---

## 4. Carnet de signatures

- Unité d'enrôlement = une **prise** : vecteur 256-d + bornes de niveau des conditions de fabrication (relatives à une référence de chaîne) + `s_gen`. Plusieurs prises par locuteur possibles (positions déclarées).
- Le carnet est **figé d'un jour à l'autre**. Les bornes qu'il stocke sont de la provenance de mesure, jamais des bornes de fait pour les sessions futures (un réglage Windows qui amplifie le micro les invaliderait). Le carnet propose une recalibration explicite.
- **Bornes d'usage par session** : estimées en continu, inconnues au départ (abstention au démarrage), uniquement à partir d'attributions certaines par empreinte seule (règle anti-circularité stricte).
- Référence de gain de chaîne lue via événements WASAPI, détecteur de mode commun en repli.
- Empreinte par zone = moyenne pondérée par durée des empreintes (équivalent cosinus, sans collage). L'accumulation se fait dans l'espace du signal (union des zones exclusives, ré-mesure), pas dans l'espace des scores. Seul report en espace-score : le prieur de dialogue (`inertia` / `carryover`).

---

## 5. Doute, inconnu, tournoi

- Le doute est **explicite avec motif lisible** (jamais encodé dans le signe d'un écart) ; `_qui_par_zones` refuse d'attribuer sous doute.
- **Inconnu épinglé** : `s_unk(A) = max_{B≠A} sim(A,B)` mesuré au démarrage sur le carnet ; l'inconnu entre dans le tournoi comme un candidat ordinaire, même formule de duel.
- Point ouvert : sur un carnet à voix proches (paire à 0,82), la barre dérivée (0,91) est jugée inatteignable → à trancher avant l'étape suivante.
- **Ambiance dynamique** : pas de campagne de mesure ponctuelle (non représentative dans un site à ~2000 personnes, ambiance variable). Collecteur en arrière-plan, priorité zéro, qui échantillonne les scores d'imposteur des voix lointaines en utilisant le niveau comme étiquette orthogonale ; ne persiste que des quantiles scalaires.

---

## 6. Le niveau (volume) : preuve de géométrie, jamais d'identité

- Les empreintes sont normalisées en gain → un sosie lointain peut scorer haut. Le niveau dit *d'où*, pas *qui*.
- **Sens unique** : un niveau hors des bornes du locuteur revendiqué amplifie le doute et peut justifier l'exclusion même si le doute d'empreinte seul ne suffit pas ; il ne confirme jamais un nom et n'entre jamais dans un duel de paire (sinon parler fort devient un vecteur d'attaque).
- Micro fixe : s'éloigner et sosie-lointain donnent le même niveau bas ; ce qui les sépare est la **continuité du loc** sur la carte (même indice, niveau qui décroît pendant l'énoncé = même personne ; loc nouveau déjà bas = quelqu'un d'autre).

---

## 7. Comportement par mode de capture

### Casque (cas principal en open space)

Le problème de capture est réglé par le matériel, pas compensé par l'algorithme.

- Géométrie fixe (bouche à ~5 cm) → niveau du porteur stable, **calibrable à l'enrôlement** ; une voix nettement sous la bande n'est pas à la bouche : détecteur « fond de l'open space » gratuit.
- La pause n'a plus d'objet pour le dé-mélange, mais elle garde sa vertu d'**achat de temps d'accumulation réversible** : à `bargein_pause_ms` (700 ms), si le meneur est une voix autorisée mais encore en doute → pause réflexe (coût d'erreur 1,5 s, plafonné, refroidi ; « une pause n'est pas un silence ») ; l'utilisateur continue dans un micro propre, l'union des zones grossit, le doute se lève.
- Le métronome tourne quand même pendant la parole : identifier en direct sur des trames non vérifiées par la carte, c'est mesurer sur un mélange possible sans le savoir (voisin qui bave dans le micro).

### Haut-parleur

L'écho de la synthèse est dans le micro.

- **Ancre TTS par accord bilatéral** : accord binaire par trame entre activité(loc) et état(lecteur), après correction d'un décalage de capture mesuré une fois au démarrage (corrélation croisée). Discriminant : actif pendant la lecture **et silencieux dans les creux du planning** (inter-phrases, virgules). Ancre affirmée quand l'accord du meneur franchit `echo_part_lecture` et bat le second.
- Deux locs actifs pendant la lecture = superposition pendant lecture → verdict sans seuil, la pause nettoie, l'ancre se relit sur la fenêtre propre.
- Les zones exclusives du loc ancré amorcent l'empreinte assistant ; `echo_veto_similarity` prend le relais ensuite. Repli : veto texte (`echo_text_overlap`), puis empreinte écho.
- Le raccommodage transporte l'ancre de fenêtre en fenêtre : à l'instant d'une collision on sait déjà lequel est l'assistant.

### Micro fixe distant / voiture

La règle « niveau + continuité de la carte » (§ 6) est le mécanisme principal ; les bornes par locuteur restent estimées en session. Contraintes spécifiques voiture (bruit moteur, micro de cabine, cible Orin Nano) : à compléter.

---

## 8. Zone mêlée : trois usages, pas plus

Preuve de deux voix (barge-in), bornes à 17 ms qui purifient les zones exclusives, plafond de confiance quand le ratio mêlé/total du segment est haut. Ne pas l'embedder.

---

## 9. Mesures à faire avant de câbler les droits sur la carte

- Distribution réelle des imposteurs sur ce poste.
- `s_gen` en condition réelle.
- Taux de fausses collisions (déclencheur des pauses).
- Au casque : fréquence et niveau des voisins qui franchissent le VAD.
- Durée d'une sonde ; décalage de capture.
- Seuil de « tokens faibles » (§ 1, étape 3) sur les extraits tronqués.

Justesse sur voix réelles non encore mesurée — bornes et coût validés sur synthétique seulement.
