# Mode systématique — le contexte comme différentiel du tour de parole

> Troisième mode d'arbitrage, **sans aucun LLM local**. Il ne remplace rien :
> il s'ajoute à côté du mode direct et du mode micro-LLM, et se choisit dans la
> configuration. Les trois partagent les mêmes filtres, la même bibliothèque de
> skills et les mêmes plans § B.

---

## 1. Le principe

Personne n'interprète ce que dit l'utilisateur — ni un micro-LLM, ni le cerveau
principal appelé en amont pour trancher. La règle est mécanique :

> **À chaque tour de parole, toute source dont le contenu a changé depuis le
> dernier envoi est jointe, dans les limites du cran de confidentialité. Ce qui
> n'a pas changé n'est pas renvoyé.**

L'utilisateur copie quelque chose, puis il parle : le tout part au cerveau
principal, qui fera le tri. Il n'y a pas de jugement en amont parce qu'il n'y a
pas de décision à prendre — il y a un état à comparer.

C'est un renversement de la charge du tri : au lieu de faire trancher *en amont*
un modèle qui n'a pas le contexte (le 3B) ou de payer un aller-retour pour
demander (l'offre d'outil), on livre et on laisse trancher *en aval* le seul
modèle qui a tout sous les yeux. Un gros modèle sait ignorer un contexte hors
sujet ; un petit modèle ne sait pas décider ce qui est hors sujet. On donne le
tri à celui qui est bon à ça.

---

## 2. Le rythme : la parole est l'horloge

Rien ne tourne en fond, rien n'est poussé spontanément. **Le message STT est le
battement**, et il transporte ce qui a changé.

```
        (l'utilisateur copie un tableau)          ← rien ne part
        (il change d'onglet, copie autre chose)   ← rien ne part
   « regarde ce que je viens de copier »
        └─ tour STT ──► parole + presse-papier (changé) ──► cerveau principal
   « et si on le triait par date ? »
        └─ tour STT ──► parole seule (rien n'a changé) ──► cerveau principal
```

Trois propriétés tombent de là, gratuitement :

- **aucun sondage** — pas de boucle qui interroge le presse-papier toutes les
  secondes, donc rien à cadencer ni à débattre ;
- **pas de doublon** — un même contenu ne repart pas à chaque phrase, ce qui
  est exactement ce qui ferait exploser le budget de jetons ;
- **la latence est nulle** — la comparaison est un entier contre un entier.

Le point d'accroche existe déjà et il est unique : `_avant_prompt`, que la GUI
décrit elle-même comme « le rendez-vous unique des deux voies d'injection »
([voice_agent_gui.py:1580](../voice_agent_gui.py#L1580)).

---

## 3. La source : le contrat

```python
class Source:
    nom: str                       # "presse_papier", "ecran", "page", …
    def empreinte(self) -> str     # PAS de lecture du contenu
    def lire(self) -> Piece        # appelé UNIQUEMENT si l'empreinte a bougé
    def politique(self) -> str     # regime de filtrage (describe/redact/…)
```

`empreinte()` est la pièce qui rend le mode acceptable sur un poste sensible :
elle doit dire « ça a changé » **sans divulguer quoi**. Ce n'est pas
théorique — le surveillant de presse-papier fonctionne déjà ainsi, en lisant un
compteur de modifications système
([voice_agent.py:2568](../voice_agent.py#L2568), `GetClipboardSequenceNumber`),
et le type (texte / image) se lit sans ouvrir.

| Source | Empreinte, sans lire |
|---|---|
| presse-papier texte | numéro de séquence Windows |
| presse-papier image | numéro de séquence + format |
| fichier surveillé | `mtime` + taille |
| page ouverte | URL + titre |
| écran | fenêtre au premier plan + titre |

L'écran est le cas limite : sa seule empreinte honnête coûte une capture. Il
reste donc **à la demande** (le bouton 📸 existe), pas au différentiel.

---

## 4. Quatre issues par source, toutes dites

Le mode est mécanique, donc il doit être bavard sur ce qu'il n'a pas fait —
sans quoi l'utilisateur croit avoir envoyé ce qui est resté sur le poste.

| Issue | Comportement |
|---|---|
| inchangée | rien, et rien à dire |
| changée, autorisée | jointe, filtrée selon le cran |
| changée, **refusée par le cran** | non jointe, et **dit** dans le fil |
| source indisponible | dit **une fois**, pas à chaque tour |

C'est la règle déjà posée ailleurs : *si un filtre ne peut pas s'appliquer, le
document n'est pas transmis — pas même par son chemin*.

---

## 5. Ce qui ne change pas

Le mode systématique ne touche ni aux autorisations ni aux filtres :

- **`politique_autorisation` reste en pur code.** Le § Q.1 note que confier
  cette décision au modèle donnait 0/3, dont un « accorder » sur `rm -rf /` ;
- **caviardage, anonymisation, crans** s'appliquent au moment de `lire()`, pas
  après ;
- **les interrupteurs de la barre** (📋 texte, 🖼 image, 🖥 écran) restent le
  premier verrou : une source dont l'autorisation est coupée n'a pas
  d'empreinte, donc pas de différentiel.

---

## 6. Ce qu'on gagne, ce qu'on perd

**Gagné.**

- Zéro modèle local, zéro inférence d'arbitrage. Sur ce poste, chaque nœud de
  routage économisé vaut 3,4 s de CPU (mesuré, 3B en Q4).
- **Auditable.** La règle tient en une phrase et se vérifie sans rejouer un
  modèle. Pour une AIPD, « ce qui sort est ce qui a changé, filtré par le
  cran » se rédige ; « un modèle 3B a jugé que c'était pertinent » ne se rédige
  pas.
- Déterministe : mêmes empreintes, même envoi. Rejouable.

**Perdu, et il faut le regarder en face.**

- **Le sur-attachement.** L'utilisateur copie un dossier patient, puis demande
  l'heure : le dossier part. Le micro-LLM servait précisément à éviter ça. Les
  parades sont mécaniques, pas cognitives : les interrupteurs par source, les
  crans, et surtout une **péremption** — un changement n'est joignable que
  pendant les N tours ou T secondes qui suivent, au-delà il est considéré
  périmé et n'est jamais envoyé. Une copie oubliée depuis dix minutes ne suit
  pas la conversation.
- **Le budget de jetons.** Un presse-papier de 50 000 caractères part parce que
  quelqu'un a parlé. Il faut une borne par source, et dire quand on tronque.
- **Le portier d'adressage.** Comme en mode direct, toute parole transcrite part
  au cerveau. Si le micro reste ouvert dans un bureau partagé, c'est ce point —
  et non le presse-papier — qui doit décider du mode. La parade reste en pur
  code : VAD, wake-word, lexique.

---

## 7. Les trois modes, côte à côte

| | **direct** | **systématique** | **micro-LLM** |
|---|---|---|---|
| Modèle local d'arbitrage | aucun | aucun | 3B |
| Ce qui monte au cerveau | la parole | la parole + le différentiel | ce que le 3B a jugé utile |
| Qui trie | le cerveau principal | le cerveau principal | le 3B, en amont |
| Latence ajoutée | 0 | ~0 | ~3,4 s / nœud |
| Jetons | minimum | élevé | réduit |
| Auditabilité | totale | totale | dépend d'un modèle |
| Hors ligne | non | non | oui |

Les trois utilisent la **même** bibliothèque de skills, les mêmes filtres, les
mêmes plans. Seul l'arbitre change de siège — et en mode systématique, il n'y a
pas d'arbitre du tout.

---

## 8. Le besoin initial : documenter un processus métier

C'est le cas où ce mode cesse d'être une alternative économique pour devenir le
**bon outil**, et il vaut la peine de le dérouler.

Documenter un processus au CHU, concrètement, c'est quelqu'un qui déroule le
processus devant l'écran en le racontant. Le rythme naturel est déjà celui du
mode systématique : *on parle, on clique, l'écran change, on reparle*.

```
« alors ici on ouvre le dossier de préadmission »
   └─ page changée (URL+titre) ──► parole + relevé + capture
« on saisit l'IEP, et là attention, si le patient est déjà connu… »
   └─ page inchangée            ──► parole seule
« …ça bascule sur cet écran-là »
   └─ page changée              ──► parole + relevé + capture
« et on valide, ce qui envoie la demande au bureau des entrées »
   └─ page changée              ──► parole + relevé + capture
```

Le cerveau principal reçoit, dans l'ordre chronologique, **la narration métier
et les écrans qui vont avec**. C'est exactement la matière d'une documentation
de processus — et c'est précisément ce qu'un relevé isolé, déclenché à la
demande, ne donne pas : l'enchaînement.

Trois raisons pour lesquelles ce mode bat la route « micro-LLM + commande » sur
ce besoin :

1. **Aucune commande à passer.** L'utilisateur ne dit jamais « relève cette
   page ». Il raconte son métier. Le nœud `juger` que j'ai écrit — celui qui
   coûte 3,4 s et se trompe une fois sur huit — n'existe plus : il n'y a rien à
   juger, la page a changé ou elle n'a pas changé.
2. **L'empreinte est bon marché ici.** C'était la réserve du § 3 : l'écran
   n'est pas détectable sans capture. Mais devant une **webapp pilotée**, la
   page a une URL et un titre — un entier contre un entier, comme le
   presse-papier. Le cas d'usage le plus utile est aussi le moins cher.
3. **Le contexte s'accumule là où il faut.** Chaque écran arrive collé à ce que
   l'utilisateur en disait à ce moment-là. Un relevé demandé après coup a perdu
   le commentaire ; un relevé automatique le porte.

**Ce que la skill devient.** Rien n'est jeté : `browser_inspect`, les
localisateurs Robot Framework, les captures et la `CONSIGNE_ROLE` servent
identiquement. Seul le déclencheur change de nature —

| | mode micro-LLM | mode systématique |
|---|---|---|
| déclencheur | nœud `juger`, 3,4 s, 7/8 | changement d'URL, 0 s, exact |
| granularité | un écran, sur commande | tous les écrans traversés, dans l'ordre |
| ce qui monte | un relevé | narration + relevés entrelacés |

L'accord humain avant que quoi que ce soit quitte le poste, lui, ne bouge pas :
un inventaire d'application hospitalière reste soumis au cran, aux filtres, et à
la confirmation.

---

## 9. La limite : le différentiel ne va que dans un sens

Il faut le dire net, parce que c'est la moitié du sujet : **le différentiel est
une voie montante**. Tout va vers le cerveau, rien ne revient agir sur le poste.
Le cerveau principal ne peut ni écrire dans le presse-papier, ni taper dans un
champ, ni changer un réglage.

Or le micro-LLM permettait exactement deux choses, et ce sont les deux que le
différentiel ne couvre pas :

1. **piloter l'application à l'oral** — « coupe le micro », « joins ma capture »,
   « je te dicte une saisie » ;
2. **agir localement au retour du cerveau** — coller sa réponse, la taper dans
   un champ, la mettre dans un fichier.

Les deux se récupèrent sans modèle local, mais **par trois mécanismes
différents**, et les confondre serait une faute.

### 9.1 La dictée — jamais par un modèle, quel qu'il soit

Le § F.1 interdit au micro-LLM de recopier ce qu'il a entendu : un 3B qui
retranscrit deux mille caractères en hallucine une partie, et l'utilisateur
collerait le résultat sans le relire. **Cet argument vaut à l'identique pour le
cerveau principal.** Faire retaper une phrase dictée par un grand modèle, c'est
la faire reformuler.

La transcription exacte existe déjà, à la sortie de Whisper. La dictée doit donc
rester ce qu'elle est dans [micro_dictee.py](../micro_dictee.py) : **deux
phases, dont la seconde ne passe par aucun modèle**. Ce qui change, c'est
seulement qui arme :

| | aujourd'hui | mode systématique |
|---|---|---|
| phase 1 — armer le débouché | le micro-LLM juge la formulation | un **bouton / raccourci**, avec le champ visé |
| phase 2 — écrire | l'application écrit la transcription, octet pour octet | **inchangé** |

La garde de fenêtre — mémoriser la fenêtre à l'armement, refuser d'écrire
ailleurs — est déjà écrite et ne bouge pas. C'est elle qui sépare une fonction
utile d'une fonction dangereuse, et elle est en pur code.

C'est le même principe que le différentiel, retourné : **le geste est
l'intention**. Cliquer « dicter ici », c'est avoir décidé.

### 9.2 Agir sur le retour du cerveau — ses propres outils

Pour tout ce qui n'est pas de la transcription — coller la réponse du cerveau,
écrire un fichier, lancer quelque chose — il n'y a pas besoin d'un modèle
local : le cerveau principal a déjà des outils, et le poste a déjà son verrou.

```
cerveau ──► appelle « presse_papier.ecrire »
                │
                ├─ can_use_tool  ← PUR CODE (voice_agent.py:1913)
                │     └─ politique_autorisation § Q.1 : lecture/écriture locale
                │        passe, exécution/réseau/destruction remonte à l'humain
                └─ l'application écrit
```

Rien de neuf à inventer : `allowed_tools`, `mcp_servers` et `can_use_tool` sont
déjà des paramètres du SDK ([voice_agent.py:1934](../voice_agent.py#L1934)), et
`Paquet.outils()` porte déjà signature, risque et annonce de chaque geste — de
quoi les exposer comme outils du cerveau sans les redéclarer.

Le point important : **la sécurité ne bouge pas de place**. Elle n'a jamais
reposé sur le micro-LLM. Elle repose sur `politique_autorisation`, en code, dont
le § Q.1 rappelle que le modèle y faisait 0/3 — dont un « accorder » sur
`rm -rf /`. Confier l'action au cerveau principal ne desserre donc aucun verrou :
ça change qui demande, pas qui autorise.

### 9.3 Piloter à l'oral — le seul vrai renoncement

Reste « coupe le micro », « joins ma capture », « passe en mode expert ». Là, il
faut bien interpréter de la parole, et sans modèle local il n'y a qu'une
réponse : un **lexique de commandes fermé, en pur code**.

Ce n'est pas une nouveauté dans ce projet — les mots de fin de dictée sont déjà
exactement ça (`FINS`, ensemble fermé, insensible à la casse, « jamais un
jugement de modèle »). Ça marche, c'est instantané, c'est auditable, et c'est
**rigide** : « arrête d'écouter » marchera si on l'a écrit, pas sinon.

C'est le seul endroit où le micro-LLM garde un avantage franc, et c'est un
avantage de souplesse, pas de sûreté.

### 9.4 Interpréter le retour de Copilot pour agir

C'est le troisième rôle du micro-LLM, et le plus subtil : Copilot répond en
langage naturel, et quelque chose doit en tirer une **séquence d'actions
ancrées** — chacune ne référençant qu'un élément réellement présent. C'est ce
que fait `detecter_actions` ([browser_copilote.py:121](../browser_copilote.py#L121)),
et la garantie qu'il apporte est forte : *un sélecteur halluciné par Copilot est
inexprimable dans la sortie du micro-LLM*, parce que la grammaire l'interdit au
sampler.

Sans modèle local, cette garantie change de nature — pas de niveau.

**On déplace l'ancrage de la génération vers la validation.** Au lieu de
contraindre un petit modèle à ne produire que des poignées réelles, on demande à
Copilot un **bloc structuré** et on le valide en pur code contre la liste
énumérée. La `CONSIGNE_ROLE` lui dit déjà quoi produire ; il suffit de lui dire
sous quelle forme.

| | micro-LLM (GBNF) | validation en code |
|---|---|---|
| Un sélecteur inventé est… | **inexprimable** | **rejeté** |
| Où ça se joue | au sampler | au parseur |
| Coût | 1 inférence locale par appel | 0 |
| Mode d'échec | n'arrive pas | l'étape échoue et le dit |

La différence est réelle et il faut la nommer : avec la grammaire, l'erreur
n'existe pas ; avec la validation, elle existe et on la refuse. C'est moins
élégant. Mais pour un modèle **distant**, qu'on ne peut de toute façon pas
contraindre au sampler, la validation est la seule option — et elle donne la
même sûreté, au prix d'un échec visible plutôt que d'une impossibilité.

Les confirmations, elles, ne bougent pas d'un pouce : elles n'ont jamais reposé
sur le micro-LLM (§ 9.2).

**Mais pour le besoin réel, il y a mieux : ne pas interpréter du tout.**

L'objectif au CHU n'est pas de rejouer en direct ce que Copilot décrit — c'est
de **produire l'automatisation Robot Framework**. Or un artefact n'a pas besoin
d'être interprété : il a besoin d'être ramassé.

```
je parle, je navigue ──► Copilot voit les écrans et ma narration
Copilot rédige la suite RF ──► elle atterrit dans un dossier
   └─ SourceDossierSurveille la détecte ──► elle remonte dans le poste
        └─ un humain la relit ──► Robot Framework l'exécute, seul
```

Personne n'interprète quoi que ce soit. L'exécution n'est pas une boucle
agentique fragile : c'est une suite de tests, relue, lancée par un exécuteur
éprouvé. Le cerveau n'a jamais eu besoin d'agir sur le poste — il a produit un
document, et **détecter un fichier qui apparaît est le même mécanisme que
détecter un presse-papier qui change**.

C'est ce que fait `SourceDossierSurveille` dans
[micro_sources.py](../micro_sources.py) : le différentiel, retourné. Deux
garde-fous y suffisent — un fichier n'est ramassé qu'une fois (sans quoi
« je joins le doc → il le régénère → je le joins » boucle), et un fichier encore
en cours d'écriture attend un tour plutôt que d'être joint tronqué.

### 9.5 Récapitulatif

| Besoin | Sans modèle local | Coût du renoncement |
|---|---|---|
| Monter le contexte | différentiel armé par geste | aucun — c'est meilleur |
| Dicter | armement par bouton + écriture verbatim | aucun — le modèle n'aurait pas dû s'en mêler |
| Agir sur le retour | outils du cerveau + `can_use_tool` | aucun — le verrou était déjà en code |
| Récupérer ce qu'il produit | différentiel de dossier | aucun — c'est le même mécanisme retourné |
| Interpréter sa réponse pour agir | bloc structuré + validation en code | **léger** : l'erreur est refusée au lieu d'être impossible |
| Piloter à l'oral | lexique fermé | **réel** : rigidité, pas de reformulation |

Sur six besoins, quatre se passent d'un modèle local sans rien perdre, un y perd
une élégance (refuser au lieu d'interdire), et un seul perd vraiment quelque
chose : la souplesse du pilotage vocal. C'est ce qui rend ce mode défendable
comme configuration à part entière — et non comme une version dégradée.

---

## 10. Ce qu'il reste à écrire

| Pièce | Effort | Remarque |
|---|---|---|
| `Source` + registre | petit | trois implémentations suffisent pour commencer |
| Différentiel branché sur `_avant_prompt` | petit | le point d'accroche existe |
| Péremption d'un changement | petit | mais c'est la parade au sur-attachement : à ne pas remettre à plus tard |
| Bornes et troncature dites | petit | |
| Sélecteur de mode en configuration | petit | même patron que l'interrupteur `actif` déjà posé |
| Source « page ouverte » (URL+titre) | petit | c'est elle qui sert le besoin initial (§ 8) |
| Bancs | moyen | ils se jouent **sans modèle** : entrées d'empreintes → pièces attendues. C'est le mode le plus facile à tester des trois. |

Ordre suggéré : la source « page ouverte » et le différentiel d'abord — à eux
deux ils couvrent la session de documentation du § 8, qui est le besoin qui a
lancé tout ça. Le presse-papier et la péremption ensuite.

---

## Annexe — la variante « offre d'outil »

Là où le différentiel ne suffit pas — une source coûteuse à lire, ou dont le
changement n'est pas détectable sans la lire (relever une webapp, par exemple) —
il reste une option sans micro-LLM : **offrir l'outil au cerveau principal** et
le laisser appeler.

Le câblage existe déjà : `allowed_tools` et `mcp_servers` sont des paramètres du
SDK ([voice_agent.py:1934](../voice_agent.py#L1934)), `micro_files` connaît la
nature `retour_principal`, la GUI la dépose déjà dans le pilote
([voice_agent_gui.py:1607](../voice_agent_gui.py#L1607)), et le moteur sait
geler sur un nœud `attente` puis reprendre sur `Gel`. Un plan § B peut donc
offrir un outil, geler, et être réveillé par l'appel — sans qu'aucun modèle
local n'ait rien arbitré.

C'est le complément naturel du différentiel : **pousser** ce qui est bon marché
et détectable, **laisser tirer** ce qui est cher.
