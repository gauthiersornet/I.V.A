# Directive — Niveau de voix et ambiance dynamique

**Pour l'implémenteur.** Ce document étend l'architecture « métronome + carte »
(§ 12 du briefing) avec deux évidences nouvelles : le **niveau de capture** et
un **collecteur d'ambiance dynamique** qui calibre `s_unk` en vif. Il suppose
acquis : le doute explicite à motif lisible dans `Voisin`, le refus
d'attribuer sous doute dans `_qui_par_zones`, et la structure
`exigé_inconnu = (s_gen − s_unk) / α` arbitrée à l'étape 2.

Rien ici ne s'implémente avant le préalable du § 6 (AGC), et rien ne porte de
droits avant la porte de convergence du § 5.4.

---

## 1. Invariants — s'ajoutent au § 11 du briefing

1. **Le niveau ne confirme jamais un nom.** Il n'entre jamais dans un duel de
   paire (A ↔ B). Il ne peut que **nuire** à une revendication : pousser vers
   *inconnu*, ou retenir des droits. Un niveau conforme n'ajoute aucun crédit.
2. **Aucune compensation de score.** On ne remonte jamais une similarité parce
   que la capture est lointaine : la dégradation frappe pareillement le vrai
   locuteur éloigné et le sosie du fond de l'open space. La dégradation se
   paie en **patience** (doute → accumulation), la comparaison honnête passe
   par les **prises à conditions égales** (§ 2).
3. **Une preuve non convergée s'abstient.** « Je ne sais pas ≠ zéro » appliqué
   aux estimateurs eux-mêmes : bornes d'usage inconnues, quantile du
   collecteur non convergé, chaîne suspecte ⇒ l'évidence de niveau **se
   tait**, l'empreinte seule décide, comme aujourd'hui.
4. **Le carnet ne change que par actes explicites** (enrôlement,
   recalibration). Rien d'appris au fil de l'eau n'y entre. Les estimations
   vivantes habitent l'estimateur de session, jamais le carnet.
5. **Consentement inchangé** : aucun vecteur ni audio d'ambiance n'est stocké
   ni transcrit — le collecteur ne persiste que des scalaires agrégés.

---

## 2. La prise — structure d'enrôlement

Une entrée du carnet devient une **liste de prises** :

```
prise = {
  vecteur            : 256-d (inchangé)
  bornes_fabrication : [p5, p95] de l'énergie des trames de parole,
                       exprimées RELATIVES à la référence de chaîne (§ 3)
                       lue au moment de la séance
  s_gen              : décile bas des auto-similarités entre sous-fenêtres
                       de l'audio d'enrôlement
  plancher_bruit     : plancher de bruit ambiant de la séance (scalaire)
}
```

Tout est calculé **en RAM pendant la séance**, l'audio est jeté — la promesse
« vecteurs et scalaires seuls » tient.

- La plupart des voix ont **une** prise. En enrôler une seconde (bureau +
  debout au tableau) = refaire les dix secondes depuis l'autre position.
  Aucun mécanisme nouveau : une prise de plus dans la liste.
- **Enrôler une prise = déclarer « je parle d'ici ».** C'est l'acte qui
  légitime la position.
- **Fabrication ≠ usage.** Les bornes du carnet sont la **provenance de la
  mesure** — propriété de la mesure, éternelles comme le vecteur qu'elles
  documentent. Elles ne servent JAMAIS de bornes de fait pour une session
  future. Leurs deux seuls usages :
  1. **sélectionner la prise** à comparer (celle dont les bornes contiennent
     le niveau de la capture, exprimé relatif) — comparaison à conditions
     égales ;
  2. **pondérer la confiance** : plus la capture s'éloigne des conditions de
     fabrication de la prise retenue, plus de patience est exigée
     (accumulation plus longue avant de conclure).
- Chaque prise porte **sa** barre : `(s_unk_prise + s_gen_prise) / 2`. Les
  paires du carnet calibrent les prises proches ; le collecteur (§ 5)
  calibre les prises lointaines. Une prise lointaine est intrinsèquement
  moins discriminante (la réverbération rapproche toutes les voix) : limite
  qui **se dit** dans le carnet, pas un défaut à compenser.
- Carnets existants sans audio : pas de prise complète — constante de repli
  (0,15) et empreinte seule jusqu'au ré-enrôlement, qui coûte dix secondes et
  se justifie de lui-même.

---

## 3. La référence de chaîne — lue, pas inférée

Le niveau observé se décompose : gain de chaîne (commun à tous) + position et
émission du locuteur (propres à lui). Le terme commun est fragile — un
curseur Windows déplacé fausse tout du jour au lendemain — donc :

1. **Lecture par API.** S'abonner au volume du micro via WASAPI
   (`IAudioEndpointVolume` + notifications). Un déplacement du curseur est un
   **événement reçu, daté et chiffré** : la référence se décale d'autant,
   aucune borne relative ne bouge, aucune fausse suspicion.
2. **Filet : détecteur de mode commun**, pour ce que l'API ne voit pas (boost
   pilote, DSP du casque). La signature d'un changement de chaîne est la
   **simultanéité** : toutes les statistiques de niveau surveillées (plancher
   de bruit, parole du porteur, voix lointaines du collecteur) se translatent
   du même delta en même temps ⇒ la référence suit. Un delta isolé = le monde
   a changé, pas le micro ⇒ la référence ne bouge pas.
   Tolérance du « même delta » : la largeur de bornes `(p95 − p5)` — dérivée,
   pas réglée.
3. **Suspension lisible.** Si la chaîne est jugée non fiable (AGC détecté,
   dérive inexpliquée du plancher de bruit au-delà de la largeur de bornes) :
   motif lisible « chaîne modifiée / dynamique non préservée », **tous** les
   indices de niveau se suspendent, repli empreinte seule.

---

## 4. Les bornes d'usage — estimateur de session

Elles répondent à « est-ce vraisemblable que A parle d'ici *ces temps-ci* ? »
— propriété du monde, périssable. Elles vivent dans l'estimateur, hors carnet.

- **Départ de session : abstention.** Aucune borne d'usage n'est un fait au
  démarrage. Le germe éventuel (bornes de fabrication translatées à la
  référence du jour) n'est qu'un prior : il ne témoigne pas.
- **Entretien — règle anti-circularité stricte** : les bornes de A ne se
  mettent à jour que sur des segments attribués **certains par l'empreinte
  seule**, le niveau s'étant abstenu de témoigner sur ces segments-là. Oubli
  lent. (Un imposteur qui voudrait traîner les bornes devrait d'abord battre
  le tournoi à répétition sans aide du niveau ; la lenteur borne la traînée.)
- **Armement** : l'évidence de niveau ne témoigne pour A qu'après convergence
  de ses bornes (critère : N attributions certaines et stabilité — quelques
  minutes de parole en pratique).
- **« Hors bornes » dérivé, pas réglé** :
  `niveau < p5_usage − (p95_usage − p5_usage) / 2` — l'écart se mesure dans
  la variabilité propre du locuteur, aucun dB absolu.
- **Recalibration proposée, jamais silencieuse** : quand « empreinte certaine
  + hors bornes » se répète pour la même voix — un changement *local*, que ni
  l'API ni le mode commun n'expliquent (la personne a déménagé son bureau) —
  le carnet **propose** « recalibrer la prise de A » (= refaire une prise,
  § 2). L'adaptation silencieuse d'un garde-fou est un garde-fou qui se
  désarme tout seul.

### 4.1 Table de décision (niveau × empreinte)

| Empreinte | Niveau vs bornes d'usage de A | Verdict |
|---|---|---|
| en doute | dans les bornes | doute ordinaire → accumulation |
| en doute | hors bornes | **le niveau fait pencher : inconnu** — motif `niveau hors bornes de A` |
| certaine | dans les bornes | A — le niveau conforme n'ajoute **aucun** crédit |
| certaine | hors bornes | **A nommé, droits retenus** — motif lisible ; répétition ⇒ proposer recalibration |

La dernière ligne est le **filet physique**, frère du filet par le texte :
l'attribution reste honnête (§ 11 : c'est bien la voix de A), mais une voix
venue d'où A ne parle jamais ne commande pas. Sorties du blocage, sans
mécanisme nouveau : se rapprocher, ou la confirmation vocale d'autorité
existante. Une capture qui tombe dans une prise **déclarée** (fabrication)
n'active pas le filet : la position a été légitimée par l'acte d'enrôlement.

- Jamais de niveau dans les duels de paire (A et B au même bureau : inutile
  au mieux, vecteur d'attaque au pire — parler fort ne doit pas aider à se
  faire passer pour quelqu'un).
- **Au casque** (cas principal) : la bande du porteur est le détecteur « pas
  à la bouche » — renfort direct du candidat *inconnu* sur le chemin critique
  du barge-in, là où il manquait de garde-fous.

---

## 5. Le collecteur d'ambiance — `s_unk` estimé en vif

Remplace la campagne de mesure ponctuelle (non représentative : l'ambiance
d'un jour n'est pas celle du lendemain). La campagne devient permanente.

### 5.1 Le principe qui casse la circularité

Nourrir `s_unk` avec les voix *rejetées par le seuil actuel* serait calibrer
le seuil sur lui-même. L'étiquette doit être **orthogonale au score calibré**
— et c'est le niveau : une zone « lointaine » est étiquetée par la physique,
pas par l'empreinte. Le niveau étiquette, l'empreinte mesure (même schéma que
l'ancre TTS).

Étiquette « lointaine » :
- au casque : énergie nettement sous la bande du porteur ;
- au micro fixe : `loc` **nouveau** de la carte apparaissant déjà bas
  (un loc *continu* dont le niveau décroît pendant l'énoncé est la même
  personne qui s'éloigne — la continuité de la carte discrimine, le niveau
  corrobore).

### 5.2 Mécanique

- **Tâche de fond à priorité zéro** : ne tourne que quand le fil de travail
  est libre (aucun segment en attente). Pas de cadence à régler — le
  délestage est structurel.
- Par zone étiquetée lointaine : une empreinte, sa similarité max contre
  chaque voix du carnet, mise à jour d'un **quantile glissant à oubli lent**
  (p. ex. estimateur P²) par voix. On ne persiste que l'état du quantile —
  ni vecteur, ni audio, ni transcription d'ambiance. (Ligne de conformité :
  l'ambiance est réduite à un histogramme, jamais lue — c'est ce qui tient
  face au RSSI.)
- **Combinaison des estimateurs** :
  `s_unk = max( quantile_lointain , estimateur_par_paires_sous_s_gen )`
  — le collecteur calibre le plancher de l'ambiance (et les prises
  lointaines) ; les paires couvrent le proche-étranger (et les prises
  proches). Échelle des origines, dans l'ordre de préférence du § 0 :
  **mesuré en vif** > mesuré au démarrage (paires) > constante assumée (0,15).

### 5.3 Garde-fous

- **Empoisonnement → mutisme** : quelqu'un qui parle de loin en continu
  gonfle le quantile. Bornes : l'oubli lent, et la barre plafonnée par
  `s_gen` — si le quantile y touche, le système ne se tait pas en silence,
  il **dit pourquoi** : motif `ambiance trop proche du carnet sur ce micro`.
- **Imposteur institutionnel (hôpital)** : les annonces de plafond — lointaines
  mais parfois fortes. Quand elles sont basses, elles entrent au collecteur :
  souhaitable, ce sont des voix que le poste entendra tous les jours. Quand
  elles sont fortes, elles restent des inconnues ordinaires.

### 5.4 La porte de convergence — remplace le calendrier

Les droits ne se câblent sur ces évidences que lorsque, **par voix du
carnet** : le quantile a vu assez d'échantillons ET bouge de moins de ε sur
une journée glissante (ε = la tolérance déjà utilisée pour les comparaisons
de scores). Avant : tout fonctionne comme aujourd'hui, empreinte seule.

---

## 6. Préalables de mesure — s'ajoutent au § 13 du briefing

1. **La chaîne préserve-t-elle la dynamique ?** AGC Windows, DSP du casque,
   compression USB. Test : parler à deux distances, vérifier que l'écart de
   niveau survit à la chaîne. Si non : désactiver l'AGC, ou suspendre tous
   les indices de niveau (motif lisible). **Sans ce test, tout ce document
   est une fiction.**
2. **L'API de gain répond-elle ?** Lecture + notification du volume micro
   sur le poste cible.
3. **La séparation near/far réelle au casque** : à quels niveaux les voisins
   franchissent le VAD (le § 13 point 1 — fausses collisions — reste dû).

---

## 7. Bilan en réglages

**Un seul réglage libre nouveau**, et il se dit en une phrase :

| Clé | Défaut | Origine |
|---|---|---|
| `ambiance_quantile` | 0,95 | **arbitraire assumé** — le monter rend le carnet plus prudent et plus muet ; le baisser, plus bavard et plus perméable. C'est le curseur du risque accepté |

Tout le reste est lu, mesuré ou dérivé :

| Quantité | Origine |
|---|---|
| référence de chaîne | **lue** (API) + événements |
| tolérance mode commun | dérivée — largeur de bornes `(p95 − p5)` |
| bornes de fabrication, `s_gen`, plancher de bruit | mesurés à la séance d'enrôlement |
| bornes d'usage | estimées en session, abstentionnistes avant convergence |
| marge « hors bornes » | dérivée — demi-largeur propre du locuteur |
| cadence du collecteur | supprimée — priorité zéro structurelle |
| oubli (bornes + quantile) | calé sur la durée de convergence observée |
| porte de câblage des droits | critère de convergence (§ 5.4), plus de calendrier |

Aucun réglage existant n'est modifié ; `new_voice_max_similarity` (0,15)
devient la constante de repli de l'échelle des origines.

---

## 8. Bancs à ajouter

1. **Sens unique** : à empreinte égale, un niveau conforme ne change aucun
   score ni verdict ; un duel de paire est insensible au niveau.
2. **Table 4.1** : les quatre lignes, avec vérification du motif lisible dans
   `Voisin` pour les deux lignes « hors bornes ».
3. **Filet physique** : « certaine + hors bornes » ⇒ nommé, transcrit,
   attribué — et rien ne part au modèle, rien n'interrompt.
4. **Prise déclarée** : la même capture, tombant dans les bornes de
   fabrication d'une seconde prise enrôlée, n'active pas le filet.
5. **Gain API** : événement de curseur simulé ⇒ référence décalée, bornes
   relatives intactes, zéro fausse suspicion sur les tours suivants.
6. **Mode commun** : translation simultanée de toutes les statistiques ⇒ la
   référence suit ; delta sur une seule statistique ⇒ elle ne bouge pas.
7. **Démarrage à froid** : aucune évidence de niveau ne témoigne avant
   convergence ; le système se comporte exactement comme avant ce patch.
8. **Anti-circularité** : (a) les bornes d'usage ne s'entretiennent que sur
   des attributions certaines *par l'empreinte seule* ; (b) le collecteur
   n'ingère que des zones étiquetées par le niveau, jamais par rejet
   d'empreinte.
9. **Empoisonnement** : flux continu de voix lointaines proches du carnet ⇒
   la barre plafonne à `s_gen` et le motif « ambiance trop proche » apparaît
   — jamais de mutisme silencieux.
10. **Suspension AGC** : dynamique non préservée simulée ⇒ tous les indices
    de niveau suspendus, motif lisible, repli empreinte seule.

---

## 9. Ordre de portage

1. **Préalables § 6** (AGC, API) — une matinée, conditionne tout.
2. **Prises au carnet** (§ 2) — structure de données + séance d'enrôlement
   enrichie ; n'active encore aucune évidence.
3. **Référence de chaîne** (§ 3) — abonnement API + mode commun.
4. **Bornes d'usage + table 4.1** (§ 4) — casque d'abord, c'est le cas
   principal et le chemin critique du barge-in.
5. **Collecteur** (§ 5) — en dernier : il consomme l'étiquette de niveau,
   donc tout ce qui précède.
6. Bancs relancés à la fin, comme convenu — droits derrière la porte § 5.4.

### Chiffrage global (§ 13 bis)

| | Apporte | Coûte | Remplace | Réglages | Repli |
|---|---|---|---|---|---|
| Prises | comparaison à conditions égales, positions légitimées (les 2 régimes) | 3 scalaires/prise | toute compensation de score | 0 | prise unique = comportement actuel |
| Référence de chaîne | immunité aux changements de gain | 1 abonnement API + comparaisons de scalaires | l'inférence de dérive | 0 | suspension lisible |
| Bornes d'usage + filet | preuve physique conditionnelle à la revendication ; renfort *inconnu* au casque (cas principal) | ~0 — l'énergie par trame existe | rien — s'ajoute au canal doute existant | 0 | abstention = comportement actuel |
| Collecteur | `s_unk` mesuré en vif, par prise, qui suit l'ambiance réelle | empreintes opportunistes, priorité zéro | la campagne ponctuelle | 1 (`ambiance_quantile`) | échelle des origines : paires, puis constante |
