# Briefing — le tour découplé de la lecture, et le « potentiel complément »

*Rédigé le 2026-11-19. À dérouler sur le poste (Python 3.12, Tk, micro) : rien
de ceci n'a pu être éprouvé hors du poste — `orchestrateur.py` ne se lit pas en
Python 3.10 et `fenetre.py` demande Tk.*

Ce document est un **cahier des charges**, pas la règle : la règle ira dans
`flux_des_chunks.md` une fois le comportement posé et mesuré.

---

## 1. Ce qui se passe aujourd'hui

| Ce que fait l'utilisateur | Ce que fait l'application | Où |
|---|---|---|
| parle pendant que le modèle **réfléchit** | la phrase va dans `_en_attente` (une place, concaténée) et ne part qu'à `_tour_fini` — donc **après** `bouche.fermer()`, une fois **toute** la réponse 1 lue | `fenetre.py` `_mettre_en_attente`, `_tour_fini` ; `orchestrateur.py` `tour()` → `finally: bouche.fermer()` |
| … et la phrase part | comme un message **ordinaire** : rien ne dit qu'elle complète la précédente, ni ce qui a été entendu | `fenetre.py` `_soumettre` |
| parle dans les **1,5 s** qui suivent une lecture | 1,2 s de parole lèvent une **coupure ferme du tour entier**, outils compris ; passé 1,5 s, la même parole est seulement mise en file | `chaine.py` `_surveiller` (sortie anticipée sur `echo.garde_s`), `bargein.py` `trames_silencieux` |
| coupe la synthèse à la voix | la lecture s'arrête et `interruption` se lève, mais **`interrompre_tour()` n'est pas appelé** — seul ⏹ le fait. Le tour reste « en vol » tant que le flux ne rend pas un événement | `fenetre.py` `_stop` (seul appelant) ; `orchestrateur.py` `_lire` → `_coupe()` |
| coupe la synthèse au **casque** | 1,2 s de voix reconnue → coupure directe du tour, **sans palier pause** | `chaine.py` `_couper_net` |
| — | le modèle ne sait **jamais** ce qui a été réellement prononcé : `Bouche._dit` retient ce qui a été *versé* à la synthèse, pas ce qui a été *lu* | `orchestrateur.py` `Bouche` |

---

## 2. Ce qui est décidé

Décisions de Gauthier, dans l'ordre où elles ont été prises. Elles ne se
rediscutent pas ici.

1. **Pas de fusion.** Le second message ne recopie pas le premier : le modèle
   l'a déjà dans son historique (et chez Copilot on ne peut pas le
   « désenvoyer »). Il part seul, étiqueté.
2. **« Potentiel complément », pas « complément ».** Le code ne peut pas savoir
   si la seconde parole corrige la première ou n'a rien à voir. C'est une
   décision de sens : elle revient au modèle.
3. **Pas de citation de la demande précédente.** Elle se reconnaît à sa place :
   le tour utilisateur juste avant la dernière réponse.
4. **On n'interrompt pas le modèle.** Sa réponse au message précédent existe ;
   le message additionnel part ensuite.
5. **Le modèle juge, par deux sorties :**
   - *laisser finir* — la lecture de la réponse précédente s'achève, et il ne
     répond qu'au nouveau message ;
   - *vider* — il appelle un outil qui jette ce qui reste à lire, puis refait
     une réponse **globale**.
6. **L'outil est un appel d'outil ordinaire**, émis **avant tout texte**.
7. **Sans appel de l'outil, on laisse finir.** On ne perd jamais de contenu sur
   un oubli du modèle.

---

## 3. Ce qu'il faut construire

### 3.1 Le tour finit quand le modèle a fini, pas quand la voix a fini

`Orchestrateur.tour()` rend la main après `bouche.fermer()`, qui attend la fin
de la lecture (jusqu'à 300 s). Il faut deux fins distinctes :

- **fin de génération** — le flux est clos, plus aucun outil ne partira. C'est
  elle qui libère `_tour_en_vol` et fait partir ce qui attend ;
- **fin de lecture** — la bouche a tout dit. Elle ne retient plus personne.

La bouche doit donc **survivre à `tour()`** : elle appartient à la lecture, pas
au tour. `Chaine.dire` tient déjà `_verrou_parole` — une seule lecture à la
fois, la seconde attend son tour. C'est exactement le comportement « laisser
finir » de la décision 5 : **il est déjà là**, il suffit de ne plus bloquer le
tour derrière lui.

Invariants à tenir, et à mettre au banc :

- `r.texte` (le résumé, le journal de conversation) ne dépend plus de la fin
  de lecture ;
- une bouche en cours de lecture reste **désignable** : c'est elle que l'outil
  vide, et elle que le barge-in coupe ;
- `interruption.ouvrir_tour()` au tour 2 ne doit pas ressusciter une lecture du
  tour 1 qu'un ⏹ avait coupée.

### 3.2 Savoir ce qui a été PRONONCÉ

Trois états par phrase versée : *attend*, *en cours de lecture*, *lue*. La
source de vérité est le pipeline de lecture (`parole.Pipeline`, `Lecteur`), pas
la bouche. `Chaine._retenir_ce_qu_on_dit` tient déjà `_dernier_assistant` à
jour pendant la lecture : c'est le bon endroit pour tenir aussi le compte.

À exposer, sans verrou tenu longtemps :

    etat_de_lecture() -> (lues: list[str], en_cours: str, restantes: list[str])

### 3.3 L'enveloppe du message additionnel

Posée par l'application (gabarit, comme `entete_envoi`), jamais par un modèle.
Elle porte ce que l'historique **ne contient pas** — où en est la voix :

    [Potentiel complément à ma demande précédente.
     Ta réponse précédente : {pas encore entendue | entendue jusqu'à
     « … dernière phrase lue … » ; il reste N phrase(s) | entendue en entier}.
     Si elle reste valable, réponds seulement à ce qui suit.
     Sinon, appelle `voix.vider` AVANT tout texte, puis réponds à l'ensemble.]

Trois cas, et le premier compte le plus : si rien n'a encore été prononcé, le
dire — sans quoi le modèle écrit « comme je le disais ».

L'enveloppe ne se pose **que** sur un message qui a attendu derrière un tour.
Un message qui part sur une application au repos part comme aujourd'hui.

### 3.4 L'outil `voix.vider`

À déclarer dans `OUTILS_CORPS` (`registre.py`), à côté de
`utilisateur.demander` : il ne dépend d'aucun mod.

- **Effet** : arrête la lecture en cours, jette ce qui restait à lire de la
  réponse précédente, ne touche pas à la génération en cours.
- **Retour** : ce qui a été réellement entendu au moment de la coupure —
  dernière phrase lue, nombre de phrases jetées. Plus juste que l'enveloppe :
  entre l'envoi et l'appel, la lecture a continué d'avancer.
- **Risque** : `LECTURE`, portée locale, aucune question à l'utilisateur — il
  n'agit que sur notre propre voix. Pas de porte.
- **Sans lecture en cours** : il rend « rien à vider », ce n'est pas une erreur.
- **Copilot** : pas d'appel d'outil natif. Il passe par le protocole textuel
  comme les autres ; la consigne doit dire « en premier, avant tout texte ».

### 3.5 La coupure vocale interrompt aussi le cerveau

Quand le barge-in lève une coupure **ferme**, appeler `interrompre_tour()` du
connecteur, comme le fait ⏹. Aujourd'hui un tour bloqué dans une scrutation
Copilot reste en vol jusqu'à trois minutes après qu'on lui a coupé la parole.

---

## 4. Ce qui reste à trancher — par Gauthier

1. **Couper net, ou en fin de phrase ?** `voix.vider` arrête-t-il le morceau en
   cours immédiatement (comme le barge-in), ou laisse-t-il finir la phrase ?
   *Proposition : net — c'est ce que fait déjà tout le reste, et la réponse
   globale arrive derrière.*
2. **Barge-in pendant que la réponse 1 se lit et que le tour 2 génère.** Couper
   la lecture seule, ou annuler aussi le tour 2 ? *Proposition : la lecture
   seule ; le tour 2 répond justement à ce que l'utilisateur vient d'ajouter.*
3. **La fenêtre de 1,5 s** (§ 1, ligne 3). Même geste, deux issues selon
   l'instant. *Proposition : hors lecture, plus de coupure ferme sur 1,2 s —
   la parole est mise en file comme partout ailleurs.*
4. **Le palier pause au casque.** Aujourd'hui 1,2 s de voix reconnue coupent le
   tour. Le cas 1 voulu — parole courte = pause, reprise à la phrase
   précédente — n'existe donc pas au casque. *Proposition : même échelle qu'au
   haut-parleur, pause à `bargein_pause_ms`, coupure à
   `bargein_min_speech_ms`.*
5. **Les « ok », « mm-hmm », et la phrase adressée à quelqu'un d'autre.** Sans
   filtre, chacun coûte un appel au modèle. Le juge d'adressage de la feuille
   de route est la bonne réponse ; en attendant, faut-il un plancher de durée
   pour l'enveloppe ?

---

## 5. Ordre de travail proposé

1. § 3.2 seul, avec son banc — il ne change aucun comportement.
2. § 3.1 — le découplage. C'est le geste risqué : le poser derrière une case,
   comme `veille_separee`, et le mesurer en séance avant d'aller plus loin.
3. § 3.3 et § 3.4 ensemble — l'un ne sert pas sans l'autre.
4. § 3.5, puis les points du § 4 une fois tranchés.

Bancs existants à tenir verts : étapes 4 (orchestrateur), 6 (connecteurs), 14
(barge-in), 26 (arbitrage vocal), 31 (instantané et veille).
