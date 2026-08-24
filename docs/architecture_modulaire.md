# I.V.A. — architecture modulaire

**Cible** : `vocal_agentic_ui.py` — un CORPS packageable en exécutable, entouré
de deux dossiers de modules déposables, `AIConnector/` et `MCP/`.

**Pourquoi** : la même application doit servir un poste personnel sous Claude et
un établissement de santé sous Copilot, avec des MCP maison qui ne ressemblent à rien de ce qui
existe ailleurs. Aujourd'hui les deux sont tissés ensemble dans deux fichiers de
neuf mille lignes : ajouter un MCP oblige à toucher au connecteur, changer de
LLM oblige à toucher aux outils.

**Ce document ne code rien.** Il fixe qui est responsable de quoi, ce que chaque
module expose, et qui autorise quoi.

> **Il a été confronté au code de `archive/`**, fichier par fichier, le 8 août
> 2026. Ce qui suit tient compte de cent huit écarts relevés, dont dix
> empêchaient la construction. Quand le document affirme un fait sur l'existant,
> ce fait a été vérifié à la ligne.

---

# 1. Les trois règles

Elles gouvernent tout le reste. La première dit **où va le code**, la deuxième
**contre quoi on se protège**, la troisième **qui peut serrer**.

## Règle 1 — la répartition

> **Ce qui est propre à un LLM va dans son AIConnector.**
> **Ce qui est propre à un service va dans son MCP.**
> **Le corps AGRÈGE, et FOURNIT des fonctionnalités sollicitables par les
> deux** — demander à l'utilisateur, obtenir une autorisation, caviarder,
> embarquer, capturer, désigner une zone, écrire au presse-papier.

C'est le critère de rangement, et il tranche tous les cas douteux :

| Cas | Propre à quoi ? | Va où |
|---|---|---|
| Cadrer un catalogue d'outils en texte, relire les trames d'une réponse | à **Copilot** — il n'a pas d'appel de fonction | `AIConnector/copilot/` |
| Mapper des schémas vers `tools=[…]`, lire des `tool_use` | au **SDK Claude** | `AIConnector/claude/` |
| Tolérer un tableau reçu en chaîne, des options collées faute de séparateur | au **LLM** qui produit cette forme-là | `AIConnector/<id>/` |
| Lire une ligne de commande pour juger si elle détruit | au **service** qui l'exécute | `MCP/systeme/` |
| Savoir qu'une recherche sans critère porte sur trois ans de boîte | au **service** courriel | `MCP/courriel/` |
| Poser une question à l'utilisateur, à l'écran ou à la voix | à **personne en particulier**, et les deux en ont besoin | **corps**, prêté aux deux |
| Décider si une donnée que le corps transporte peut sortir du poste | à **personne en particulier** | **corps**, jamais délégué |
| Découper une réponse en phrases prononçables, taire une trame de protocole | à **la chaîne vocale**, commune aux trois cerveaux | **corps**, prêté aux connecteurs |

Le corps n'est donc pas seulement un gardien : c'est un **fournisseur de
services**. Il porte ce qu'aucun module ne doit réimplémenter, et il le prête
par une façade (§ 6.4).

## Règle 2 — le modèle de menace

> **On ne se méfie pas des modules. On se méfie des MODÈLES.**

Un mod est du code qu'on a choisi d'installer : déterministe, relisible,
versionné, il fait la même chose à chaque appel. Un LLM **décide de ce qu'il
demande**, à partir d'un contexte nourri de pages web, de courriels et de
documents — donc de texte écrit par d'autres.

Toute la mécanique d'autorisation est dressée **entre le modèle et le poste**,
jamais contre le mod. Le mod n'est pas le suspect : il est le **traducteur** qui
rend l'intention du modèle lisible par un humain. C'est pour cela qu'on lui
demande un **aperçu**, et pas seulement un verdict.

**Corollaire pratique** : juger la prudence d'un mod non pas à ce qu'il
s'autorise, mais à **ce qu'il rend lisible**. Un MCP qui expose bien ses
intentions vaut mieux qu'un MCP qui les restreint mal.

## Règle 3 — la prudence ne se relâche jamais

> **Un module peut toujours être PLUS prudent que le corps, jamais moins.**

Le corps fournit les mécanismes ; le module décide s'il veut en demander
davantage. Aucun des deux ne peut relâcher ce que l'autre a serré.

Quatre conséquences, non négociables :

1. **Aucun module ne DESSINE d'interface — il en DEMANDE une, et il peut la
   NOURRIR.** Il *déclare* son paramétrage, *réclame* une question, *sollicite*
   un tracé, et peut ensuite *mettre à jour* ce paramétrage à chaud. Ce qu'il ne
   fait jamais, c'est poser un widget : un module qui dessinerait pourrait
   afficher « saisis ton mot de passe » dans une fenêtre qui a l'air
   d'appartenir au poste. C'est aussi ce qui le rend portable — il n'importe pas
   Tk, et sa question part à la voix si l'utilisateur l'a réglé ainsi, sans
   qu'il ait à le savoir.
2. **Un module ne COURT-CIRCUITE jamais le sas** pour ce que le corps
   transporte. Il peut demander un caviardage supplémentaire ; il ne peut pas
   décider que son contenu n'a pas besoin d'être filtré.
3. **Le corps accorde ou refuse ; un module ne peut que refuser DAVANTAGE.**
4. **Aucun module ne connaît les autres.** Un MCP ignore quel LLM est branché ;
   un connecteur ignore quels MCP sont actifs. *Les dépendances entre capacités
   (§ 12.1) sont donc connues du corps seul — c'est lui, et lui seul, qui peut
   dire « cette case ne sert à rien sans celle-là ».*

---

# 2. Deux frontières, deux maîtres

Il n'y a pas *une* frontière à garder, il y en a deux, et le partage n'est pas
le même.

```
                    ┌──────────────────────────────────┐
                    │              LLM                 │
                    └────────────────┬─────────────────┘
                                     │
        ═══════ FRONTIÈRE SORTANTE ══╪══════════════════   ← LE CORPS décide
         ce qui QUITTE le poste      │                        de ce qu'IL porte
                                     │
                    ┌────────────────┴─────────────────┐
                    │            LE CORPS              │
                    │   sas · porte · file · politique │
                    └────────────────┬─────────────────┘
                                     │  autorisé / refusé
        ═══════ FRONTIÈRE AGISSANTE ═╪══════════════════   ← LE CORPS ouvre,
                                     │                        LE MODULE agit
                    ┌────────────────┴─────────────────┐
                    │             MODULE               │
                    │   MCP  ·  ou  ·  AIConnector     │
                    └──────────────────────────────────┘
```

## 2.1 La frontière sortante — ce qui quitte le poste

**Le corps décide de tout ce qu'il transporte.** Deux sources l'alimentent, et
elles sont de rang égal :

- ce que l'**utilisateur** embarque — presse-papier, capture, dépôt, navigateur
  métier, jonction manuelle (§ 4.5) ;
- ce qu'un **MCP** fait remonter d'un appel d'outil (§ 8.2).

Aucune des deux ne monte sans avoir traversé le sas : politique du genre, cran,
outil de confidentialité, file d'embarquement. Un module peut demander à
protéger *davantage* ; jamais faire sortir de son propre chef.

C'est la frontière de la **confidentialité**, et c'est elle qui protège un
dossier patient.

### L'exception, et pourquoi elle est écrite plutôt que tue

Il existe **un** canal montant que le corps ne peut pas filtrer, et il vaut
mieux l'écrire que le nier : **les outils internes d'un SDK de connecteur**
(§ 3.6). Quand le SDK Claude exécute `Read` ou `WebFetch`, le résultat entre
dans le contexte du modèle **à l'intérieur du SDK** — le corps n'en voit pas un
octet, et aucune réécriture ne le lui fera voir sans réimplémenter le SDK.

La règle retenue :

> **Ces outils restent ouverts, mais rien n'est ouvert sans autorisation.**
> Chaque appel passe par la porte du corps, à l'écran ou à la voix selon le
> réglage. Chaque outil interne a sa ligne dans l'onglet Cerveau, réglable et
> refusable. **Et cette ligne dit en clair que le produit de cet outil n'est pas
> filtré.**

Un réglage qui protège vaut mieux qu'une promesse qui ne tient pas. C'est
l'invariant 2 (§ 16) appliqué à lui-même : une garantie qu'on ne peut pas tenir
n'est pas une garantie, c'est un piège — et le piège est pire que l'absence,
parce qu'on cesse de regarder.

## 2.2 La frontière agissante — ce que le module fait sur la machine

**Le corps ouvre ou ferme la porte ; le module décide de l'action.** Une fois
l'appel autorisé, ce qu'il fait à l'intérieur lui appartient : comment il tape,
dans quel ordre, ce qu'il vérifie, ce qu'il refuse malgré l'accord. Le corps ne
relit pas sa méthode.

**Cela vaut pour un MCP comme pour un AIConnector.** Un connecteur qui pilote un
navigateur, écrit un fichier ou colle une image agit exactement comme un MCP
agit — même frontière, même porte, mêmes réglages. Ce n'est pas parce qu'il
parle au modèle qu'il aurait plus de droits.

C'est la frontière de l'**autorisation**, et elle est binaire.

> **Un contrat d'ordre, hérité et non négociable.** Quand la porte a pris le
> focus pour poser sa question, elle l'annonce au module, et le module a le
> droit de le RENDRE avant d'agir. Sans cela, la garde de fenêtre du poste
> refuse systématiquement l'action qui vient d'être approuvée — parce que la
> fenêtre au premier plan est celle de la question, pas celle qu'on avait
> désignée. *(Défaut réel, corrigé dans l'archive.)*

> **Pourquoi ce n'est pas une faille.** Un module a de toute façon les droits du
> processus. Prétendre le contenir serait une illusion. Ce que le corps garantit
> réellement : **rien de ce qu'il porte ne SORT sans passer par lui**, et un
> module ne peut pas s'ouvrir une porte que l'utilisateur a fermée. La confiance
> accordée à un mod est du même ordre que celle accordée à un programme qu'on
> installe — elle se décide à l'installation, pas à l'exécution. D'où le poids
> du manifeste, et de la signature un jour.

## 2.3 Pourquoi l'asymétrie : ce que le corps SAIT lire

Le partage n'est pas un choix d'autorité. Le corps est **compétent dans un sens
et aveugle dans l'autre**.

| | Ce qu'il VOIT | Ce qu'il peut en faire |
|---|---|---|
| **Montant** | une **donnée**, dont il connaît le genre | tout : classer, filtrer, caviarder, montrer, refuser. **Il comprend ce qu'il regarde** |
| **Descendant** | une **intention** : un nom d'outil et un objet JSON | presque rien. `systeme.commande{"cmd": "…"}` ne dit pas si c'est `git status` ou `rm -rf /` |

D'où, et ce n'est pas une préférence mais une conséquence :

- **en montant, le corps VÉRIFIE** — il sait lire une donnée, il n'a besoin de
  personne. C'est pourquoi la frontière sortante ne se partage pas ;
- **en descendant, il ne peut que DEMANDER À L'HUMAIN** — et utilement seulement
  si quelqu'un traduit l'intention pour lui. Ce quelqu'un, c'est le module
  (Règle 2).

**Conséquence directe : l'aperçu n'est pas un confort, c'est la condition de
validité de l'autorisation.** Une trame JSON brute montrée à l'utilisateur ne
lui apprend rien ; approuver ce qu'on ne comprend pas n'est pas approuver.

---

# 3. Le modèle d'autorisation

Chapitre central. Un module obtient une autorisation de deux façons, et **les
deux passent par la même porte**.

## 3.1 Deux voies, une seule porte

```
 ─── VOIE DÉCLARATIVE ────────────────────────────────────────────  la NORME
  Le module déclare ; le corps demande AVANT d'appeler.
      manifeste → droits          ce qu'il pourra réclamer, une fois pour toutes
      méta d'outil → droits[]     quel droit CET outil consomme
      evaluer(nom, args)          l'exigence de CET appel-ci, et son aperçu
                        ↓
                LE CORPS DEMANDE, puis appelle — ou n'appelle pas

 ─── VOIE IMPÉRATIVE ─────────────────────────────────────────────  l'EXCEPTION
  Le module tourne déjà ; il découvre qu'il lui faut un droit pour CE geste.
      hote.demander_autorisation(droit=…, apercu=…)
                        ↓
                LE CORPS DEMANDE, et rend la réponse au module
```

**La déclarative est la norme.** Trois raisons décisives :

1. **Elle rend le paramétrage possible.** On ne peut pas offrir une case pour un
   droit qu'on découvrira à l'exécution. Sans déclaration, l'onglet Agentique
   serait vide et l'utilisateur ne pourrait rien pré-régler.
2. **Un refus avant exécution est propre.** Rien n'a commencé ; il n'y a pas
   d'action à demi faite à défaire.
3. **Elle est auditable sans exécuter.** On lit le manifeste, on sait ce que le
   mod pourra réclamer — donc on décide de l'installer (Règle 2).

**L'impérative doit exister quand même**, parce que certaines choses ne se
savent pas d'avance : « ce fichier existe déjà, j'écrase ? », « cette recherche
n'a aucun critère, tu confirmes ? », « ce compte n'est pas celui d'hier ».

## 3.2 La règle qui ferme la boucle

> **Même une demande impérative doit correspondre à un droit DÉCLARÉ.**

`hote.demander_autorisation(droit="ecraser_fichier", …)` n'aboutit que si
`ecraser_fichier` figure dans les droits du manifeste. Sinon le corps **refuse**
et le journalise comme un défaut du mod.

Sans cette règle, un mod pourrait poser des questions que l'utilisateur ne peut
ni prévoir ni éteindre, et la seule défense serait de le désinstaller. Avec
elle, **tout ce qu'un mod peut demander est déclaré, donc configurable, donc
auditable** — qu'il le demande avant ou pendant.

Corollaire : le réglage de l'utilisateur s'applique **aux deux voies**. Un droit
réglé sur `interdit` fait échouer la demande impérative sans rien afficher ; sur
`autorisé`, elle passe sans question. **Le module n'a pas à le savoir** : il
demande, il reçoit une réponse.

**Une exception, et une seule** : *poser une question à l'utilisateur est sa
propre autorisation*. Un outil qui n'a d'autre effet que d'interroger l'humain
ne se fait jamais précéder d'une porte — la première fenêtre demanderait
l'autorisation d'ouvrir la seconde, et n'apprendrait rien à personne. Le réglage
utile n'est pas « autorises-tu cet appel-ci » mais « ce modèle a-t-il le droit
de m'interrompre », qui se règle une fois. *(Le défaut se produit au premier
essai si la règle n'est pas écrite.)*

## 3.3 Les méta d'un outil — ce qui pilote le corps

Chaque outil déclare, en plus de son schéma :

```python
{
  "nom": "saisir",
  "description": "Écrit un texte dans le champ où travaille l'utilisateur…",
  "schema": {...},

  # --- LES MÉTA QUI PILOTENT LE CORPS -------------------------------
  "risque": "ecriture",           # classe par défaut
  "portee": "locale",             # locale | sortante — reste-t-on sur le poste ?
  "droits": ["taper_clavier"],    # quel(s) droit déclaré cet outil consomme
  "genre_retour": "aucun",        # ce qu'il fait REMONTER → politique du sas
  "genre_entrant": "texte",       # ce qu'il REÇOIT du LLM → borne, filtre
  "accord_humain": True,          # exiger la porte quoi qu'en dise le réglage
  "memorisable": False,           # interdire le « toujours autoriser »
  "exige_apercu": True,           # sans aperçu, le corps refuse l'appel
  "hors_sas": False,              # True ⇒ le corps ne verra pas le produit (§ 2.1)
}
```

Ce sont **ces méta** qui dispensent le corps de deviner. Il n'interprète jamais
un nom d'outil par motifs pour un catalogue qu'il possède.

**Les cinq classes de risque** : `lecture · ecriture · reseau · execution ·
destruction`. Les trois dernières ne sont **jamais mémorisables**, quel que soit
le réglage — c'est une propriété de la classe, pas une option laissée à
`memorisable=False`.

`portee` sépare ce qui reste sur le poste de ce qui en sort. Deux outils de même
risque n'ont pas le même poids selon qu'ils écrivent dans l'espace de travail ou
au-dehors ; c'est un argument de la décision de la porte, et il faut qu'il ait
un porteur maintenant que les six familles d'outils sont réparties entre cinq
mods.

### Deux défauts d'omission, et ils sont différents

> **Un outil de NOTRE catalogue sans `risque` vaut `destruction`.** Ce n'est pas
> un oubli permissif : c'est une erreur de catalogue, et il vaut mieux qu'elle
> bloque. On la voit au premier essai, on la corrige, elle ne revient pas.
>
> **Un outil DÉDUIT — serveur adopté, catalogue tiers — vaut `execution`.**
> Demandé à chaque appel, jamais mémorisable. `destruction` ferait de chaque
> nouveauté un mur, `lecture` laisserait passer un inconnu sans regard.

Confondre les deux, c'est retenir le plus permissif dans le cas où l'on en sait
le plus. *(Le document l'avait fait ; l'archive tenait les deux séparément et
disait pourquoi.)*

## 3.4 `evaluer()` — le risque de CET appel-ci

Un outil `systeme.commande` porte le risque `execution`. Mais `git status` et
`rm -rf /` passent par le même outil. **Le corps ne sait pas lire une ligne de
commande ; le module, si — c'est son métier** (§ 2.3).

```python
def evaluer(self, nom: str, arguments: dict) -> "Exigence" | None: ...

Exigence(
    risque="destruction",             # peut RELEVER le risque déclaré
    portee="sortante",                # peut RELEVER la portée
    accord_humain=True,               # exiger la porte, même si le réglage dit non
    memorisable=False,                # interdire le « toujours autoriser »
    apercu="rm -rf /home/dupont",     # CE QUE L'UTILISATEUR VA LIRE
    motif="suppression récursive",    # pourquoi on insiste
    refus="",                         # non vide ⇒ le module refuse LUI-MÊME
)
```

**Composition — la plus stricte des deux gagne :**

| Le corps dit | Le module dit | Résultat |
|---|---|---|
| interdit | n'importe quoi | **interdit** — un module ne rouvre jamais |
| demander | rien | demander |
| demander | `memorisable=False` | demander, **sans** « toujours » |
| autorisé | `accord_humain=True` | **demander** — le module a relevé |
| autorisé | `refus="…"` | **refusé**, et le motif part au LLM |
| autorisé | rien | autorisé |

`evaluer()` est **facultatif**. Un MCP simple ne l'implémente pas et garde le
risque déclaré. Un MCP qui touche au système l'implémente et gagne le droit
d'être plus prudent que ce que l'utilisateur avait réglé.

> **La composition a TROIS entrées, pas deux** : la décision du corps, le méta
> `memorisable` que l'outil porte au catalogue (§ 3.3), et l'exigence de
> l'appel. Un outil de classe `lecture` qui déclare `memorisable: False` — « ne
> me propose jamais le *toujours autoriser* » — doit être entendu même quand
> aucune exigence n'est rendue. Faire ce ET dans la porte plutôt qu'ici
> écrirait la Règle 3 à deux endroits, et deux copies d'une règle finissent
> toujours par diverger.

## 3.5 Les deux moments, la réentrance, les fils

```
  LLM ──AppelOutil──► CORPS ──① porte──► autorisé ? ──► MODULE.appeler()
                                                          │
                                                          │ le module tourne. Il
                                                          │ découvre qu'il lui
                                                          │ faut un droit ICI.
                                                          ▼
                        CORPS ◄──② hote.demander_autorisation()──┘
                          │
                          └─► question (écran ou voix) ─► oui/non ─► retour au module
```

| | ① avant l'appel | ② pendant l'exécution |
|---|---|---|
| Déclenché par | le **corps**, systématiquement | le **module**, quand il juge ce geste digne |
| Porte sur | l'appel entier tel que le LLM l'a formulé | une action précise qu'il s'apprête à faire |
| Si refusé | le module n'est pas appelé du tout | il renonce à CE geste et **décide de la suite** |

**② n'est pas le sas.** Le sas garde les données qui remontent ; ici rien ne
remonte encore, un geste va avoir lieu. Deux gardes, deux objets.

### Le motif : moniteur de référence, pas Visiteur

Visiteur sert à ajouter des opérations à une structure d'objets ; ce n'est pas
ce qui se passe. Ce qu'on a est un empilement de trois choses connues :

- **Moniteur de référence** — un point unique, incontournable, non falsifiable,
  par lequel passe toute demande. Si une seconde porte existe, l'utilisateur en
  réglera une en croyant régler les deux ;
- **Façade de capacités** — `Hote` est l'objet restreint qu'on prête. Il ne
  contient QUE ce que le module a le droit de demander ; il ne peut pas obtenir
  plus que ce qu'on lui a mis en main ;
- **Rappel réentrant** — le corps appelle le module, qui rappelle le corps.

> **La bibliothèque de protocole n'exécute rien.** Elle cadre, elle extrait,
> elle valide, elle formate — elle n'appelle jamais d'exécuteur, et elle
> n'expose aucune fonction qui le pourrait. L'archive en portait une, libre et
> homonyme de la méthode de la porte : un connecteur l'aurait appelée par
> confusion de nom et aurait exécuté des outils sans passer par la porte. C'est
> la seconde porte, et deux portes valent zéro porte (§ 14).

### Le contrat de fil

La réentrance n'est pas un problème de verrous, c'est un problème de **fils** :
ne pas tenir de verrou n'empêche pas de bloquer le fil, et le fil est la
ressource rare. Cinq règles :

1. **Le corps ne tient AUCUN verrou pendant qu'un module s'exécute**, et **toute
   attente sur un module** — sous-processus, dialogue, réseau — **porte une
   échéance et est interruptible.** *(L'archive tenait un verrou pendant tout
   l'aller-retour avec un serveur amont, sur une lecture sans échéance, alors
   que le paramètre existait et n'était jamais relu.)*
2. **`appeler()`, `evaluer()` et tout rappel `Hote` s'exécutent sur un fil de
   travail** — jamais sur le fil d'interface, jamais sur un fil de la chaîne
   vocale. Aucune méthode d'`Hote` ne touche un widget.
3. **Les méthodes bloquantes d'`Hote` s'écrivent « dépôt en file + attente
   bornée et pollée » côté appelant, et pompage périodique côté interface.**
   Jamais un dialogue modal, jamais une attente sans réveil. Il reste toujours
   un fil pour faire tourner l'interface ET l'écoute pendant qu'un module
   attend. *(Le modèle à copier existe : c'est celui de l'arbitrage à l'écran.)*
4. **Une question à la fois, sérialisée — UNE file unique**, tous demandeurs et
   tous canaux confondus, écran et voix. Une question en cours en bloque une
   autre ; elle n'est **jamais écrasée**. Le canal est un **attribut** de la
   question, pas une file séparée. *(L'archive avait deux files et un créneau
   vocal unique où « armer » écrasait le précédent sans le résoudre : la
   question écrasée n'était ni annulée ni répondue, elle expirait.)*
5. **Le ⏹ et le barge-in interrompent une question pendante, et cela se
   vérifie.** Toute attente d'une réponse humaine consulte `interrompu()` à
   intervalle court et rend le motif dès qu'il est non vide. La porte tient un
   **registre des questions pendantes** ; une interruption les résout TOUTES,
   avec le motif « interrompu par l'utilisateur ». Une question interrompue ne
   vaut **ni accord ni refus**.

> **Un rappel n'ouvre jamais ce que ① a fermé.** Si ① a refusé, le module n'a
> pas été appelé : il n'a rien à demander.

> **Journalisé comme tel.** Le fil distingue « 🔒 le corps a demandé » de
> « 🔒 *poste* a demandé » : sans quoi un mod bavard passe pour une application
> bavarde, et l'on cherche le réglage au mauvais endroit.

### Ce qu'un module doit au ⏹

`interrompu()` n'est utile que s'il est consulté. La règle est donc **due**, pas
offerte :

> **Tout module dont un appel peut durer plus de quelques centaines de
> millisecondes consulte `hote.interrompu()` à intervalle régulier et rend
> `Resultat(ok=False, motif=…)` dès qu'il est non vide.**

Le corps ne peut pas l'y contraindre — il ne teste la coupure qu'entre les
appels. Un module qui l'ignore bloque le ⏹ pendant tout son appel ; c'est un
défaut de mod, il se journalise et il se décoche.

**Et l'appel interrompu répond quand même** (invariant 4) : la trame « coupé »
part au modèle, y compris quand la coupure survient *pendant* la question et non
avant l'appel.

## 3.6 Trois sources de demandes, une seule porte

Un **MCP**, un **connecteur**, ou le **corps**. Le cas structurant est le SDK
Claude : il a ses propres outils intégrés — `Read`, `Write`, `Bash`, `Grep`,
`WebFetch` — que le corps n'a pas déclarés et qu'aucun MCP ne fournit. Le SDK
appelle un `permission_callback` **chez le connecteur**.

**Le connecteur ne tranche pas : il fait suivre.** Il branche le rappel sur la
passerelle du corps et ne fait rien d'autre. L'utilisateur ne voit **aucune
différence** entre une demande venue d'un MCP, d'un connecteur ou du corps :
même dialogue, même journal, mêmes réglages, même canal vocal.

**`OUTILS_INTERNES` est une liste de MÉTA, pas de noms.** Un nom nu ne dirait ni
le risque, ni le genre remonté, ni ce qu'il faut afficher — c'est-à-dire
exactement ce que le § 3.3 interdit au corps de deviner :

```python
OUTILS_INTERNES = [
  {"nom": "Read",     "risque": "lecture",   "portee": "locale",
   "droits": ["lire_fichier"], "genre_retour": "texte", "hors_sas": True},
  {"nom": "WebFetch", "risque": "reseau",    "portee": "sortante",
   "droits": ["aller_sur_le_web"], "genre_retour": "texte", "hors_sas": True},
  {"nom": "Bash",     "risque": "execution", "portee": "locale",
   "droits": ["executer"], "genre_retour": "texte", "hors_sas": True,
   "accord_humain": True, "memorisable": False},
]
```

`risque_interne(nom, arguments)` joue pour eux le rôle d'`evaluer()` : c'est le
connecteur qui sait lire la ligne de commande que son SDK s'apprête à passer.

Trois règles, et elles ne sont pas décoratives :

1. **`OUTILS_INTERNES` doit couvrir TOUS les outils du SDK.** Un outil non
   déclaré échappe à tout réglage, donc il est refusé.
2. **Aucune liste d'auto-accord.** L'archive en portait une —
   `{Read, Glob, Grep, WebSearch, WebFetch}` accordés sans passer par la porte —
   et un repli en `bypassPermissions` dès que le rappel manquait. Reconstruits
   tels quels, ils rendraient l'onglet Cerveau décoratif pour cinq outils
   (invariant 7).
3. **`hors_sas: True` s'affiche.** La ligne de réglage porte la mention « le
   résultat de cet outil entre dans le modèle sans passer par le sas » (§ 2.1).

## 3.7 Base systématique et demande explicite

| | Qui | Quand | Sur quoi |
|---|---|---|---|
| **Base** | le corps, systématiquement | à chaque appel, sans que personne le demande | la politique paramétrée : droits, genres, cran, mode de validation |
| **Sur demande** | un MCP ou un connecteur | quand le module juge ce cas-ci digne | ce que lui seul sait |

La base est une **commodité** : réglage uniforme, sans y penser, et elle tient
face à un module négligent. La demande est une **nécessité** : seul endroit où
l'intention devient lisible. Sans la base, tout se règlerait mod par mod ; sans
la demande, on approuverait à l'aveugle.

---

# 4. Le corps

## 4.1 Inventaire

Le corps est **l'application entière moins les connecteurs et les services
d'outils**. Sans un seul mod installé, il reste utilisable : on parle, on copie,
on embarque, on relit, on protège.

| Famille | Ce qu'elle porte |
|---|---|
| **Embarquement manuel** | 📋 veilleur de presse-papier et son différentiel · ✍ interrupteur d'écriture au presse-papier · 📸 capture d'écran et ses modes · 📥 joindre maintenant · 🌐 navigateur métier et son profil persistant · dépôt de fichier · 🧾 file d'attente, badge, oubli, relecture |
| **Confidentialité** | six modes par genre · trois politiques générales · cran · **feutre** · **recadrage/caviardage d'image** · **confirmation de fichier** · filtre documentaire · filtre mécanique · **stockage volatil** (§ 4.4) |
| **Autorisations** | la porte, à l'écran **et à la voix** · **la file unique de questions** · autorité vocale et relances d'identité · « toujours autoriser » et son invalidation · registre des questions pendantes · journal des décisions |
| **Notifications** | bulles bas-droite · arbitrage à choix riche · zone de notification |
| **Interface** | onglets · barre et ses groupes · sessions · fil · journal · raccourcis · **rendu des paramétrages déclarés** · **tracé d'une zone d'écran** |
| **Voix** | STT · TTS · VAD · barge-in · machine à états · empreintes · filtrage d'écho · **purge du tampon micro** · diarisation · fin de tour · **pipeline de synthèse anticipée** · **filtre de parole** (prêté aux connecteurs) |
| **Orchestration** | boucle d'appels · exécution · piétinement · deux niveaux d'arrêt · sourdine de chaîne |
| **Fichiers entrants** | politique de réception · arbitrage sérialisé · anti-écrasement |
| **Registre** | découverte · chargement · activation à chaud · isolation des pannes · configuration commune · **montage des serveurs adoptés** |
| **Outils du corps** | § 4.7 — ce que le corps déclare lui-même au modèle |

## 4.2 La chaîne vocale

C'est l'identité du produit et le siège de ses subtilités les plus chèrement
acquises. Rien de cela ne se remplace par un mod sans perdre le produit — mais
rien non plus ne se reconstruit sans être écrit. Ce qui suit l'est.

### L'échelle des voix

`ignorée → participante → interruptrice → **autorité**`. L'échelle est
**inclusive**, et toute garde s'écrit `rôle ∈ ensemble`, jamais `rôle ==
valeur`. *(C'est une égalité qui avait produit l'inversion : la voix désignée
autorité ne déclenchait pas l'embarquement, tandis qu'une simple voix
interruptrice le faisait.)*

**L'autorité est unique, et elle se DÉSIGNE — elle ne se déduit jamais.**
Sans autorité désignée, le canal vocal des autorisations **ne s'ouvre pas du
tout**. Le refus de la désigner au démarrage ne retire QUE la voix : la
politique de validation, elle, reste ce qu'elle était.

### Le carnet — un par MICROPHONE

> **Une empreinte vocale dépend de la chaîne de capture.**

Ce n'est pas un détail d'implémentation, c'est la nature de la chose. Le même
locuteur, capté par un réseau de micros en champ lointain puis par un casque
collé aux lèvres, produit deux vecteurs qui ne se ressemblent pas — la bande
passante, le gain, la réverbération et le traitement du pilote entrent tous
dans l'empreinte. Les comparer donne des similarités qui **ont l'air normales
et ne veulent rien dire**, la pire façon d'échouer.

D'où un carnet par micro, nommé d'après le **nom** de l'appareil et non son
index — l'index change d'un branchement à l'autre. Trois conséquences :

1. **Les RÔLES vivent dans le carnet**, donc par micro. Un poste réel le
   montre : une voix est autorité sur un micro et aucune ne l'est sur l'autre.
   C'est cohérent — si l'on ne sait pas reconnaître quelqu'un sur cet
   appareil-là, on ne doit pas lui accorder par héritage le droit d'autoriser.
   Un rôle qui suivrait la personne donnerait le pouvoir sans le moyen de
   vérifier.
2. **Changer de micro sans carnet pour lui ⇒ aucune autorité**, donc le canal
   vocal ne s'ouvre pas (§ 9.4). Ce n'est pas un doute qui se relance à chaque
   question : c'est un état qui se dit une fois, et qui se corrige en
   enrôlant sa voix sur ce micro-là.
3. **Le modèle d'empreinte est estampillé.** S'il change, le carnet est ignoré
   et on le DIT — sinon les verdicts d'identité sont tirés au sort.

> **On ne garde que les VECTEURS.** Un enregistrement de voix est une donnée
> biométrique : il identifie, il ne se change pas comme un mot de passe, et il
> s'écoute. Un vecteur identifie aussi — c'est son métier — mais il ne se
> réécoute pas. L'audio d'un enrôlement ne touche donc jamais le disque : on
> capte, on calcule, on jette. C'est ce qui rend acceptable de laisser le
> carnet sur un poste hospitalier. Les enregistrements qu'une version
> antérieure a laissés sont **nommés à l'écran** et s'effacent d'un geste
> explicite — jamais d'office, comme partout ailleurs dans ce document.

### L'empreinte, le doute, la relance

- L'empreinte vocale exige **0,5 s d'audio** (`SR // 2`). Un « oui » de 250 ms
  n'atteint pas ce seuil.
- **En dessous du seuil, l'identité n'est pas REFUSÉE : elle est DOUTEUSE.** La
  question est reposée par une **relance d'identité** qui demande explicitement
  une phrase entière. *(Traiter le doute comme un refus est ce qui a rendu la
  validation vocale inatteignable pendant des semaines : la réponse était jetée
  sans consommer le détour.)*
- La vérification porte sur **deux mesures** — le seuil, et le **contraste avec
  le meilleur rival** — sur des seuils **plus stricts** que ceux de l'écoute
  ordinaire.
- **Une voix sans autorité ne CONSOMME pas la question.** Elle ne la refuse pas
  non plus : elle n'a pas le droit d'y répondre, donc elle n'y a pas répondu.
- Le nombre de tours et le délai sont fixés **une seule fois** (§ 9.4) et cités
  partout ailleurs.
- Toute question d'autorisation se termine par une **consigne de réponse fixe**,
  qui oriente vers la forme longue sans l'exiger — parce qu'une interrogation ne
  s'entend pas à la synthèse et passe pour une affirmation.

### Le détour

> **Poser une question à la voix arme un DÉTOUR sur la boucle d'écoute : le
> prochain énoncé appartient à la question. Il ne monte pas au LLM, il n'entre
> pas au journal de conversation.**

Son **placement** est lui-même une contrainte de sûreté : **après** la garde des
locuteurs — sinon une voix hors carnet accorde une permission — et **avant**
tout préfixe de locuteur — sinon « oui » n'est plus « oui ». C'est le corps, et
jamais un module, qui arme et relâche ce détour.

### La purge du tampon

> **Une réponse ne compte que si elle a été prononcée APRÈS la question.**

Le corps purge ce que le micro avait capté avant de poser la question. **Cette
purge n'est pas le filtrage d'écho** : l'écho traite la voix de la synthèse,
celle-ci traite une phrase humaine antérieure qui aurait l'air d'une réponse.
Brancher simplement une file sur la sortie du STT reproduit le défaut, et il ne
se voit qu'en séance — sous forme d'autorisations accordées par une phrase qui
ne portait pas dessus.

### Le pipeline de synthèse anticipée

On synthétise la phrase suivante pendant qu'on lit la précédente. Quatre points
le rendent reconstructible :

1. **La file d'audio est BORNÉE** — une avance trop grande tue la réactivité du
   barge-in ;
2. **un marqueur de début de phrase** permet de rejouer depuis le début après
   une pause réflexe ;
3. **la lecture se fait en rappel**, pas en écriture bloquante ;
4. **le drapeau d'interruption appartient à la porte, pas au lecteur** : le
   lever est permis à tous, **le baisser n'est permis qu'à l'ouverture d'un
   nouveau tour**. *(Sa violation efface le ⏹ : une question prononcée au milieu
   d'une salve remettait le drapeau à zéro, et les appels suivants
   s'exécutaient.)*

**Toute parole du corps** — question d'autorisation et relance comprises — est
prononcée **avec surveillance du micro**, faute de quoi la règle 5 du § 3.5 ne
peut pas tenir : on ne peut pas couper une question qu'on n'écoute pas pendant
qu'on la pose.

### Deux niveaux d'arrêt

Le corps distingue l'**arrêt de session** (dur, jamais remis à zéro) de la
**coupure de tour** (⏹ ou barge-in, remise à zéro **seulement** à l'ouverture du
tour suivant, jamais par la lecture d'une phrase). `interrompu()` rend un motif
qui dit **lequel des deux**, puisque c'est là-dessus que le module décide de
renoncer ou de se fermer.

> **Les MODÈLES, eux, sont dehors** : `models/`, `voices/`. Le corps les
> découvre au démarrage. C'est le poids qui sort, pas la logique.

### La règle de reprise : l'archive fait foi

**Là où la version archivée marchait, on prend son comportement tel quel.** On
ne s'en écarte qu'avec une MESURE, jamais avec une explication — si bien
raisonnée soit-elle.

Cette règle est née d'une journée perdue. Whisper ne transcrivait rien ; j'ai
conclu que sa VAD interne jetait ce que la nôtre avait retenu, je l'ai coupée,
j'ai ajouté une normalisation de niveau, et j'ai écrit trois paragraphes pour
justifier les deux. Le raisonnement se tenait. La prémisse était fausse : le
tampon arrivait vide pour une tout autre raison — une trame empilée sans copie
sur un tampon que PortAudio réutilise — et l'archive, elle, marchait depuis
toujours avec cette même VAD interne.

Une explication cohérente n'est pas une preuve. L'archive, elle, EST une
preuve : elle a tourné. S'en écarter demande donc de montrer que le
comportement d'origine échoue ici, pas d'expliquer pourquoi il devrait.

Corollaire opérationnel : **les défauts de configuration se comparent à ceux de
l'archive**, et tout écart se justifie par écrit ou se corrige. Un balayage
automatique les liste ; quatre seulement subsistent aujourd'hui, chacun avec sa
raison — le vocabulaire des modes de capture a changé (§ 4.5), l'interrupteur
✍ naît fermé, et les deux réglages de livraison suivent le nouveau nommage.

### Les moteurs — cinq contrats, et la logique se prouve SANS eux

`core/voix/moteurs/` ne contient que des contrats : `Ecoute` (VAD),
`Transcription`, `Synthese`, `Empreinteur`, `FinDeTour`. Les adaptateurs réels
sont minces ; **ce qui décide** — le pré-roll, les deux planchers, la patience —
vit dans `core/voix/micro.py`, avec une horloge injectée et aucun périphérique.

Un banc qui dépend d'un modèle ne dit plus si le code est juste : il dit si le
modèle est là. Et l'on ne conduit pas un vrai Whisper au cas exact qui casse.

Quatre règles communes aux moteurs :

1. **la dépendance est VÉRIFIÉE, jamais installée** — un moteur absent le dit
   et rend `None` ; il ne télécharge rien et ne se remplace pas par un autre.
   Entendre une voix qu'on n'a pas choisie fait croire à un réglage perdu ;
2. **l'import est TARDIF** — `import torch` en tête de module coûte des
   secondes au démarrage même quand la voix est coupée, et fait tomber
   l'application entière si la pile audio est cassée, alors que tout le reste
   marcherait ;
3. **un moteur qui tombe tombe SEUL** — il rend une valeur neutre, il ne lève
   pas dans la boucle de capture : une exception y rend l'application sourde
   sans que personne le voie ;
4. **la chaîne démarre à moitié** — sans synthèse on lit à l'écran, sans
   détecteur de fin de tour on se fie au silence, sans empreinte on présume un
   seul utilisateur. Tout faire tomber parce qu'un modèle manque priverait de
   ce qui marchait.

> **Aucune statistique d'usage ne sort du poste.** pyannote, `transformers` et
> `huggingface_hub` remontent par défaut ce qu'ils chargent, avec la version et
> la plateforme. Ces variables ne se lisent qu'au PREMIER import de la
> bibliothèque : les poser plus tard ne coupe rien. Elles sont donc posées dans
> le paquet que tout adaptateur importe, et les caches vont sous
> l'installation — un modèle rangé dans le profil de l'utilisateur suit la
> personne et non le poste.

## 4.3 L'orchestrateur

La boucle « le modèle demande → on autorise → on exécute → on rend → on relit ».
Piétinement, ⏹ entre chaque tour **et pendant toute attente d'une réponse
humaine** (§ 3.5), sourdine de chaîne, énoncé de la réponse finale, journal de
salve.

**Le TRANSPORT des appels n'est pas ici** — il appartient au connecteur (§ 7.2).
L'orchestrateur ne voit que des `AppelOutil` normalisés et ne contient aucune
branche « Copilot » ni « Claude ».

## 4.4 Le sas — ce qui REMONTE

Point d'étranglement unique du sens montant, pour tout ce que le corps
transporte. Il porte :

- les **six modes** par genre : `desactive · defaut · confidentialiser ·
  imposer · proposer · autoriser` ;
- les **trois politiques générales** : `defaut · confidentiel · absolue` ;
- le **cran** (`off · rgpd · sante`) comme **plancher** ;
- les **outils** de confidentialité (§ 5) ;
- la **file d'embarquement**, son badge, son oubli, sa relecture ;
- le **stockage volatil**.

### Une seule composition, et son ordre

La règle qui décide réellement n'est pas `mode_effectif` seul : c'est la
composition des **trois** étages. Elle porte un nom et vit **en un seul
endroit** :

```python
def niveau_effectif(mode_du_genre, politique_generale, cran) -> mode
```

Son ordre, qui est aussi sa subtilité :

1. **`desactive` gagne sur tout.** Ni la politique absolue, ni le cran ne le
   relèvent — forcer le caviardage d'un type qu'on ne lit pas le rouvrirait ;
2. puis la **politique absolue**, qui passe devant les réglages particuliers ;
3. puis le **cran**, qui est un plancher ;
4. puis le **mode particulier** du genre.

*(L'archive offrait quatre compositions concurrentes, dont trois perdaient
`desactive` ; un banc verrouille aujourd'hui la version fautive et devra changer
d'attente.)*

**Le module ne voit jamais le cran.** C'est une décision du corps.

### Le stockage volatil

> **Ce que le sas doit matérialiser ne va JAMAIS dans `workspace/`.**

Captures, images du presse-papier, versions caviardées vont dans un **dossier
temporaire système nommé par le PID** — `%TEMP%/vocalagent-<pid>/` — purgé au
démarrage pour les seules sessions **mortes**, et à l'arrêt **après** la
fermeture des connecteurs (sinon un téléversement en cours lit un fichier
effacé). Réglage : `core.images_ephemeres`, vrai par défaut.

Ces images vivaient autrefois dans le dossier de projet : sauvegardé,
synchronisé, indexé par la recherche du poste, conservé indéfiniment. Le
mécanisme qui les en a sorties est verrouillé au banc ; ne pas l'écrire ici
suffirait à le perdre.

> **La priorité reste la RAM.** Le zéro-disque est hors d'atteinte — un
> téléversement de fichier finit par exiger un chemin — mais la persistance, non
> (§ 8.2 et § 7.5).

## 4.5 Les sources de l'utilisateur

Veilleur de presse-papier, capture d'écran et ses modes, navigateur métier,
dépôt de fichier, file d'embarquement, interrupteur ✍.

**Elles restent dans le corps parce qu'elles n'ont besoin d'aucun MCP.**
L'utilisateur copie, il parle, ça part. C'est le geste le plus fréquent de
l'application, et il ne peut pas dépendre d'un module décoché.

### Deux axes, pas un — et ils ne portent pas sur la même chose

| Axe | Valeurs | Ce qu'il décide |
|---|---|---|
| **Politique de ramassage**, par type | `desactive · dernier · demander · cumul` | **QUAND** le veilleur lit. Défaut `dernier` pour texte et image, `desactive` pour fichier |
| **Mode de confidentialité**, par type | les six modes du § 4.4 | **CE QU'IL ADVIENT** de ce qui a été ramassé |

Perdre le premier axe, c'est perdre `dernier` — ne lire le presse-papier QUE
quand l'utilisateur parle, la propriété de confidentialité la plus forte de
l'application, et son défaut — ainsi que le fait que les fichiers copiés sont
**éteints** par défaut.

> **Le mot `desactive` figure dans les DEUX tables avec deux sens différents** —
> « la source ne remonte rien » et « ce type n'est pas lu du tout ». L'invariant
> 8 (§ 16) interdit précisément cela : **l'un des deux se renomme.** Retenu :
> `jamais` pour la politique de ramassage, `desactive` reste au mode de
> confidentialité.

### Trois règles du veilleur

1. **Qui peut faire partir la file.** Le locuteur du tour, s'il est identifié et
   **au moins interrupteur**, autorité comprise. Locuteur inconnu ⇒ rien ne
   part. Sans diarisation ⇒ un seul utilisateur présumé. *C'est la garde qui
   compte le plus de toute cette couche.*
2. **Le veilleur ne ramasse jamais un changement que l'application vient de
   provoquer.** Sinon la règle qui a produit le collage se relance sur son
   propre collage. Toute écriture au presse-papier passe donc par
   `hote.ecrire_presse()` (§ 6.4), qui la marque — un module n'a pas d'autre
   chemin.
3. **L'interrupteur ✍** (`core.presse_ecrire`, raccourci, zone de notification)
   agit comme un `interdit` qui **prime** sur le réglage du droit
   `ecrire_presse` de `MCP/poste` — Règle 3, appliquée par le corps.

### Reprendre un « toujours autoriser »

Le blanc-seing se donne pendant une séquence — vingt manipulations à enchaîner
sans être interrompu — et **la séquence se termine.** On veut alors revenir à
la question systématique, et c'est dans la MÊME session que ça se décide.

Quatre règles, donc, et non trois :

1. il ne survit pas à la session ;
2. il ne couvre jamais un risque `reseau`, `execution` ou `destruction` ;
3. changer un réglage l'invalide ;
4. **il se retire, UN PAR UN, sans redémarrer.**

Retirer par redémarrage n'est pas retirer : cela coûte la conversation, le
contexte et les mods chargés, donc personne ne le fait, donc le blanc-seing
reste ouvert jusqu'au soir. Et « tout retirer » seul ne suffit pas : qui a
changé d'avis sur UN outil renonce à reprendre les autres.

**Le compte affiché EST la notification** — même doctrine que la file
d'embarquement : permanente, non modale, à portée de clic, et absente quand il
n'y a rien. La liste montre le nombre d'EMPLOIS de chaque accord, parce que
« accordé une fois, employé trente-sept fois » est la ligne qui fait cliquer
sur « Retirer ». Et la question qui offre « Toujours » **annonce elle-même**
qu'on pourra revenir dessus : écrit dans une aide ou dans un onglet, personne
ne le lirait — on hésiterait alors à cliquer en croyant s'engager pour de bon.

### L'embarquement automatique et son silence

En mode **`proposer`**, le silence retient un **défaut protecteur** (la version
caviardée quand elle est offerte) et le contenu part ; en mode **`imposer`**,
rien ne part tant qu'on n'a pas répondu.

> **Ce n'est pas une entorse au « le silence ne vaut jamais accord ».** Cette
> règle-là vaut pour une **autorisation** — laisser faire quelque chose. Ici la
> question est un **embarquement**, et l'inaction retient une valeur choisie
> d'avance pour être protectrice. Deux questions, deux règles ; les confondre
> transformerait `proposer` en « imposer lent », c'est-à-dire supprimerait le
> mode. Le délai de `proposer` doit rester court pour la même raison.

> `MCP/poste` **n'est pas** le presse-papier de l'utilisateur : c'est le droit
> donné au MODÈLE d'aller le lire de sa propre initiative. Couper `MCP/poste` ne
> retire rien au bouton 📥.

## 4.6 Il n'y a pas de « modes »

On a longtemps dit *mode direct*, *mode systématique*, *mode micro-LLM*. **Ces
trois mots disparaissent.** Ils ne désignaient pas trois programmes mais trois
réglages de la même mécanique — et le paramétrage d'aujourd'hui est plus fin
qu'eux.

- Le **systématique** n'était que « le presse-papier part tout seul ». C'est
  désormais la politique de ramassage du § 4.5, par type. Plus fin que le
  mode : on choisit *quoi* part seul, pas *tout ou rien*.
- Le **micro-LLM** décidait s'il fallait embarquer. Il sort du périmètre
  (§ 18.1).
- **Chat ou agentique** ne se choisit pas davantage : on est en agentique dès
  qu'un mod est coché et qu'un droit est ouvert. Tout décocher rend un agent qui
  converse. Même application, moins de cases.

> **Pourquoi l'embarquement automatique reste utile en agentique.** Le modèle
> peut réclamer le presse-papier par un appel d'outil — et là où
> `systeme.commande` est ouvert, il peut même le lire par une ligne de commande.
> Le lui donner d'avance épargne un aller-retour, donc du temps et des jetons.
> L'utilisateur copie le plus souvent **avec l'intention** que ça parte ; quand
> ce n'est pas le cas, tant pis — il retire la pièce de la file avant l'envoi.
>
> **Automatique ne veut pas dire sans sas.** Une pièce embarquée d'office
> traverse la même politique de genre, le même cran, le même outil qu'une pièce
> jointe à la main (§ 5.1). L'automatisme porte sur le **déclenchement**, jamais
> sur le **filtrage**.

## 4.7 Les outils du corps

Le corps déclare **lui aussi** des outils au modèle, avec les méta du § 3.3 et
ses propres droits. Sans cela, `utilisateur.demander` — la mécanique
d'arbitrage — n'aurait aucun canal pour être publié ni aucune ligne de réglage,
et le modèle perdrait la capacité de poser une question.

Le corps agrège donc **trois** catalogues avant `declarer_outils()` :

```
   outils du CORPS  ─┐
   outils des MCP   ─┼─► catalogue unique ─► declarer_outils()
   (par mod coché)   │
                     │   les OUTILS_INTERNES du connecteur (§ 3.6) ne
                     │   passent pas par là : ils sont déjà chez lui.
```

Leurs droits s'affichent dans l'**onglet Poste**, pas dans l'onglet Agentique :
ils ne dépendent d'aucun mod et ne se décochent pas avec lui.

## 4.8 Interface, sessions, registre

Onglets, barre, démarrage/arrêt, journal, bulles, raccourcis, zone de
notification. Le rendu des paramétrages **déclarés** — par les modules **et par
le corps** (§ 11.2). La découverte des mods, leur chargement, leur activation à
chaud, l'isolation de leurs pannes, le montage des serveurs adoptés (§ 8.5).

---

# 5. Les genres de données

Trois genres, et trois seulement. C'est ce qui permet au corps d'appliquer une
politique sans rien savoir du module qui a produit la donnée.

| Genre | Exemples | Outil de confidentialité | Canal |
|---|---|---|---|
| `texte` | presse-papier, corps d'un courriel, DOM, sortie de commande, **texte extrait d'un document** | **feutre** — on clique/glisse sur les mots ; offre aussi de rejeter | fenêtre |
| `image` | capture d'écran, image copiée, capture de page | **recadrer + caviarder**, geste exigé | fenêtre |
| `fichier` | pièce jointe illisible, livrable binaire, archive | **confirmation** — on ne peut pas caviarder ce qu'on n'a pas su lire | **notification OU voix**, selon la grille du § 9 |

> **L'outil se choisit DANS la fenêtre, pas dans les réglages.** Le feutre
> n'a pas un mode mais plusieurs — passer sur les mots, corriger le texte à la
> main — et quatre décisions indépendantes : garder ou non la longueur du mot,
> masquer toutes les occurrences ou seulement celle qu'on a touchée, ignorer la
> casse, réutiliser la même chaîne de remplacement ou en tirer une différente à
> chaque fois. **Le bon réglage dépend de ce qu'on a sous les yeux** : un nom
> propre qui revient dix fois dans un compte rendu ne se traite pas comme un
> identifiant isolé dans un tableau, et la même chaîne partout garde le texte
> lisible là où des chaînes différentes empêchent de recouper.
>
> Les figer dans l'onglet de réglages obligerait à sortir de la fenêtre, à les
> changer, à revenir — c'est-à-dire à ne jamais les changer. Ils sont donc
> **dans la fenêtre de caviardage**, et la configuration n'en garde que la
> MÉMOIRE : le dernier choix devient le défaut du suivant. Un réglage qui se
> prend au moment où l'on juge est un réglage qu'on prend vraiment.

## 5.1 Ce qu'on sait lire devient du texte

> **Si le corps sait extraire le texte d'un fichier, la pièce DEVIENT du
> `texte`** — et ouvre le feutre comme n'importe quel texte. Ne reste `fichier`
> que ce qu'on n'a pas su lire.

C'est ce qui rend la justification du genre `fichier` enfin vraie. Elle était
fausse : le corps extrait déjà le texte des fichiers déposés et le filtre. Dire
« personne n'a vu son contenu » d'un PDF dont on a lu quarante pages, c'était
promettre une ignorance qu'on n'avait pas.

**Et pour ce qui reste `fichier`, la confirmation est la SEULE protection** —
c'est précisément pourquoi elle est exigée et ne se désactive pas.

> **Convertir ne desserre jamais.** Une pièce qui change de genre subit **le
> plus strict des deux modes** : celui réglé pour le genre d'origine et celui
> réglé pour le genre d'arrivée. Sans cette règle, quelqu'un qui a serré
> `fichier` sur `imposer` — précisément parce qu'il ne sait pas ce que
> contiennent les fichiers — verrait un PDF remonter sans question dès lors que
> son réglage `texte` est plus souple. La conversion améliore ce qu'on peut
> FAIRE (le feutre devient possible), elle ne change pas ce que l'utilisateur a
> demandé de SURVEILLER. C'est la Règle 3 appliquée au sas lui-même.

> **`fichier` remplace le `document` de la version archivée, et il
> l'ÉLARGIT.** `document` ne couvrait que les formats dont on sait extraire le
> texte ; `fichier` couvre toute pièce, y compris celles qu'aucun filtre ne sait
> lire. **L'ancien nom est refusé, pas aliasé** (invariant 8). Une politique
> réglée pour « fichier » s'applique donc à des pièces que l'archive bloquait
> d'emblée faute de pouvoir les filtrer : la confirmation prend le relais de ce
> blocage.

**Les trois mêmes clés partout** : les trois genres du sas, les trois types du
presse-papier de l'onglet Poste, et les genres déclarés par les MCP. C'est la
condition pour que « deux tables, une seule mécanique de résolution » soit vrai.

## 5.2 Le repli, quand l'outil manque

`confidentialiser()` rend **trois** choses, pas deux : le contenu retenu,
`None` = rejeté, et une sentinelle **`SANS_OUTIL`** — le cas « pas d'écran » :
ligne de commande, session pilotée, poste sans interface.

Confondre `SANS_OUTIL` avec un rejet ferait tout jeter, y compris le texte que
le filtre mécanique aurait su protéger. Rendre le contenu inchangé laisserait
passer une image non caviardée. Ce sont deux fautes symétriques, et le repli est
donc **par genre** :

| Genre | Sans outil disponible |
|---|---|
| `texte` | filtre mécanique, **et on le DIT** |
| `image` | **rien ne part** — le repli mécanique est sans effet faute de modèle de vision |
| `fichier` | **rien ne part** — la confirmation était le seul contrôle |

## 5.3 Deux producteurs, un seul sas

```
   ┌─ L'UTILISATEUR ─────────────┐        ┌─ UN MODULE ─────────────┐
   │ 📋 presse-papier (veilleur) │        │ résultat d'un appel     │
   │ 📸 capture d'écran          │        │ demandé par le LLM      │
   │ 📥 joindre maintenant       │        │                         │
   │ 🌐 navigateur métier        │        │                         │
   │ dépôt de fichier            │        │                         │
   └──────────────┬──────────────┘        └────────────┬────────────┘
                  └──────────────┬─────────────────────┘
                                 ▼
                          ┌─────────────┐
                          │   LE SAS    │  politique du genre · outil ·
                          └──────┬──────┘  cran · niveau_effectif
                                 ▼
              ┌──────────────────┴──────────────────┐
              ▼                                     ▼
     file d'embarquement                  trame de RÉSULTAT
     (part au prochain tour)              (part dans CE tour)
```

Les deux origines sont de rang égal et **traversent le même sas**. Un texte
copié et un texte remonté par un MCP ne doivent pas suivre deux règles
différentes — c'était un écart réel de la version archivée.

**Mais elles n'en sortent pas par la même porte** — voir § 8.3. Confondre les
deux sorties réintroduit le défaut « je n'ai reçu que le chemin », avec en prime
l'appariement de l'image au mauvais tour.

**Un quatrième genre serait une erreur.** Un PDF est un `fichier` ; son texte
extrait est un `texte` ; une page web est un `texte` et sa capture une `image`.
La conversion est le travail du corps, pas un genre.

La politique se règle **aux deux endroits** : les trois types du presse-papier
dans l'onglet Poste, les genres de chaque MCP dans son bloc repliable (§ 8.4).
Deux tables, une seule mécanique de résolution.

---

# 6. Le format d'un module

## 6.1 Répertoire, fichier isolé toléré

**Un répertoire par module.** Il porte son entrée, ses dépendances, ses
ressources, son manifeste, sa version. On installe en déposant un dossier, on
désinstalle en le supprimant.

```
MCP/
  poste/
    manifeste.json          ← identité, version, dépendances, DROITS
    mod.py                  ← LA classe d'entrée
    requirements.txt        ← optionnel, vérifié et DIT, jamais installé en silence
  playwright/
    manifeste.json          ← SEUL fichier : serveur adopté (§ 8.5)
AIConnector/
  copilot/
    manifeste.json
    mod.py
    profil_edge/            ← donnée d'exécution, jamais copiée d'un poste à l'autre
    transit/                ← où atterrit un fichier produit, AVANT arbitrage (§ 10)
```

Le **fichier isolé** reste accepté : `MCP/horodateur.py` avec la même classe. Un
MCP de quarante lignes ne mérite pas trois fichiers, et refuser le cas simple
ferait écrire des mods hors du système. Le chargeur cherche `mod.py`,
`__init__.py`, puis `<nom>.py`.

## 6.2 Le manifeste — lu SANS importer

```json
{
  "id": "poste",
  "nom": "Poste de travail",
  "version": "1.2.0",
  "type": "mcp",
  "description": "Presse-papier, clavier et écran de la machine locale.",
  "corps_minimum": "2.0",
  "dependances": ["pywin32"],
  "plateformes": ["win32"],
  "ressources": ["presse"],
  "droits": [
    {"cle": "lire_presse",   "libelle": "Lire le presse-papier",
     "genre": "texte", "risque": "lecture",
     "aide": "Ce que tu copies devient lisible par le modèle."},
    {"cle": "ecrire_presse", "libelle": "Écrire dans le presse-papier",
     "genre": "aucun", "risque": "ecriture",
     "aide": "L'interrupteur ✍ prime sur ce réglage."},
    {"cle": "taper_clavier", "libelle": "Taper au clavier",
     "genre": "aucun", "risque": "ecriture",
     "aide": "Uniquement dans la fenêtre que TU as désignée."},
    {"cle": "voir_ecran",    "libelle": "Voir l'écran",
     "genre": "image", "risque": "lecture",
     "aide": "Une capture part au modèle, filtrée selon ta politique image."}
  ]
}
```

**Les droits sont dans le manifeste**, pas seulement dans le code : c'est ce qui
permet de savoir ce qu'un mod réclamera **avant de l'exécuter**, donc de décider
de l'installer (Règle 2). Un chargeur qui doit importer pour savoir s'il peut
importer n'a aucun moyen de refuser proprement.

**Le grain d'un droit peut descendre à l'outil.** Rien n'oblige à un droit par
famille : le réglage vivant du poste en compte six, outil par outil, et cette
granularité est délibérée. L'exemple ci-dessus n'est pas une norme de finesse.

`ressources` déclare les **poignées** que le mod réclamera (§ 6.4), au même
titre que les droits et pour la même raison.

### Un droit peut naître FERMÉ

Chaque droit porte un champ `defaut` facultatif : la décision qui s'applique
**avant que l'utilisateur n'ait rien réglé**.

```json
{"cle": "lancer_commande", "libelle": "Lancer une commande système",
 "genre": "texte", "risque": "execution", "defaut": "interdit",
 "aide": "Décoché de naissance. Ouvre-le seulement si tu sais pourquoi."}
```

Trois règles, et la troisième est celle qui compte :

1. **omis, il vaut `demander`.** L'omission ne s'ouvre jamais toute seule ;
2. **il peut valoir `interdit`.** Une capacité qui exécute ne doit pas
   s'ouvrir à la première question posée à quelqu'un qui découvre
   l'application. Coché ≠ tout permis : on active un MCP et l'on coupe telle
   ou telle de ses fonctions, droit par droit ;
3. **il ne peut PAS valoir `autorise` quand le risque est `reseau`,
   `execution` ou `destruction`.** C'est la Règle 3 appliquée aux défauts : un
   module peut être plus prudent que le corps, jamais moins — pas même au
   premier démarrage, où personne n'a encore regardé. Un manifeste qui essaie
   se voit ramené à `demander`, **et on le dit**.

Ce défaut voyage avec l'outil jusqu'à la porte et **jusqu'à l'écran**. Afficher
`demander` là où la porte applique `interdit` ferait attendre une question qui
ne viendra jamais, et chercher la panne du mauvais côté (invariant 7).

### Deux sources de paramétrage, et les DEUX comptent

Le bloc `config` du manifeste et `schema_config()` en code sont **réunis**, le
code affinant ce que le manifeste déclare. Le manifeste se lit sans rien
importer — c'est lui qui permet d'afficher les réglages d'un mod décoché ; le
code sert à ce qui ne s'écrit pas en JSON, un champ `choix` dont les options se
relèvent à chaud. N'en lire qu'une ferait qu'un champ déclaré s'afficherait
sans jamais être collecté.

### Le dossier du mod est un PAQUET

Un mod se découpe en plusieurs fichiers — les gestes d'un côté, la décision de
l'autre — et le chargeur le charge comme un paquet, ses sous-modules cherchés
dans **son** dossier et nulle part ailleurs. Un mod écrit donc `from . import
clavier`, jamais un chemin absolu : il ne peut pas connaître le nom du dossier
où on l'a déposé, puisqu'on l'installe en le déposant.

## 6.3 Le contrat commun

```python
class Module:
    ID = "poste"

    # --- paramétrage : DÉCLARÉ, jamais dessiné -------------------------
    @classmethod
    def schema_config(cls) -> list[dict]: ...
    # types : texte | secret | entier | decimal | booleen | choix | liste |
    #         chemin | dossier      (« secret » n'est JAMAIS écrit — § 11.3)
    # chaque champ déclare son RÉGIME : vif | reconnexion | redemarrage

    def rafraichir(self, cle: str) -> tuple[list, str] | None: ...
    # Pour un champ « choix » marqué dynamique : rend (options, courant).

    def appliquer(self, cle: str, valeur) -> tuple[bool, str]: ...
    # Le corps l'appelle à CHAQUE changement en séance. Un module qui ne sait
    # pas appliquer à chaud rend (False, motif) — que le corps AFFICHE.

    # --- cycle de vie --------------------------------------------------
    def __init__(self, config: dict, hote: "Hote"): ...
    def demarrer(self) -> tuple[bool, str]: ...
    def fermer(self) -> None: ...
    def etat(self) -> dict: ...
```

**`appliquer()` n'est pas un confort.** Choisir « GPT-5 » chez Copilot n'a
d'effet qu'après un clic dans le menu de la console : sans cette méthode, le
champ s'affiche, s'enregistre, et n'agit pas — l'invariant 2 du § 11.2 en
personne. Le corps va jusqu'à **dire** qu'il n'a pas pu appliquer plutôt que de
se taire, et il faut que le contrat le permette.

**`config` est un INSTANTANÉ ; `hote.reglage()` fait foi** pour tout ce qui doit
mordre en séance. Un module qui recopie sa politique à la construction garde
celle du jour où le canal s'est ouvert — et durcir un réglage en cours de
session ne mordrait plus.

> **Un module qui ne démarre pas n'entre pas au catalogue.** Si `demarrer()`
> rend `(False, motif)`, le motif est journalisé et dit à l'utilisateur —
> jamais au modèle sous forme de sept outils qui échouent tous, dont il conclura
> à une panne réseau. **Griser dans l'onglet n'est pas ne pas déclarer.**

## 6.4 `Hote` — la façade prêtée aux DEUX types

Un connecteur a autant besoin de demander qu'un MCP : il relaie celles du SDK
(§ 3.6) mais il en a aussi des siennes — « ce compte n'est pas celui d'hier ? ».
L'en priver le pousserait à dessiner sa fenêtre, ce qu'on interdit.

```python
class Hote:
    # --- demander à l'humain -------------------------------------------
    def demander_autorisation(self, droit: str, apercu: str, motif: str = "",
                              delai: float = None) -> "Reponse | None": ...
    # `droit` DOIT figurer au manifeste (§ 3.2), sinon refus + journal.
    # Part à l'écran ou À LA VOIX selon la grille (§ 9) — le module l'ignore.
    # None = interrompu ou expiré : NI accord, NI refus imputé à l'utilisateur.

    def arbitrer(self, titre: str, message: str, options: list[str],
                 type: str = "ok", disposition: str = "auto",
                 autre: bool = False, defaut=None,
                 delai: float = None) -> "str | list[str] | dict | None": ...
    # type : ok | boutons | radio | cases.  « autre » (saisie libre) n'est
    # offert que sous « radio ».  None = pas de réponse, jamais un accord.

    def confidentialiser(self, genre: str, contenu) -> "object | None | SANS_OUTIL": ...
    # Le feutre, le recadrage ou la confirmation. Trois issues (§ 5.2).

    def secret(self, cle: str, motif: str = "") -> str | None: ...
    # `cle` DOIT être un champ de type « secret » du schema_config.
    # Jamais écrit, gardé le temps de l'appel, redemandé à l'expiration.
    # None = renoncement de l'utilisateur, pas une panne.

    # --- ce que le corps SAIT faire, et qu'un module ne refait pas ------
    def ressource(self, cle: str) -> object | None: ...
    # "navigateur", "presse"… L'objet vivant que le corps détient, RESTREINT :
    # il ne porte ni ouverture ni fermeture. None quand il n'est pas ouvert —
    # et le module le DIT plutôt que d'ouvrir quoi que ce soit.
    # Relu à CHAQUE appel, jamais mémorisé. Déclaré au manifeste.

    def capturer_ecran(self, ecrans: str = "") -> "list[Piece] | None": ...
    # Déjà passé au sas selon le genre image. None = refusé. Jamais un chemin nu.

    def montrer_zone(self, x, y, largeur, hauteur, libelle: str = "",
                     ecran=None, duree: float = None) -> tuple[bool, str]: ...
    # Coordonnées dans le repère de l'IMAGE remontée ; la conversion vers
    # l'écran (facteur de réduction, origine du moniteur) appartient au corps.

    def ecrire_presse(self, contenu, genre: str = "texte") -> tuple[bool, str]: ...
    # LE SEUL chemin d'écriture au presse-papier. Le corps marque l'écriture,
    # le veilleur l'ignore, et l'interrupteur ✍ prime (§ 4.5).

    # --- écrire dans SON PROPRE paramétrage ----------------------------
    def maj_options(self, cle: str, options: list, courant: str = None) -> None: ...
    def maj_parametre(self, cle: str, valeur) -> None: ...

    # --- le reste ------------------------------------------------------
    def journal(self) -> "Logger": ...
    def interrompu(self) -> str: ...      # motif, ou "" — et il dit LEQUEL (§ 4.2)
    def reglage(self, cle: str, defaut=None): ...   # la valeur COURANTE, jamais un instantané
    def workspace(self) -> Path: ...      # ce que l'utilisateur GARDE
    def volatil(self) -> Path: ...        # la session : purgé à l'arrêt (§ 4.4)
```

**La réponse de la porte n'est pas un booléen.** L'utilisateur répond dans la
**même** question : refuser / autoriser tel quel / autoriser caviardé /
toujours. C'est ce qui rend le mode `proposer` d'un genre opérant — le choix de
caviarder se prend au moment où l'on lit l'aperçu, pas dans une seconde fenêtre.

```python
Reponse(accorde: bool, caviarder: bool | None, memoriser: bool)
```

La mémorisation est décidée par le corps sur **deux** entrées : l'aveu du module
(`memorisable`) **et** la réponse de l'utilisateur. Un module peut interdire ;
il n'enregistre jamais lui-même.

**Ce qu'`Hote` ne contient pas** : aucun accès à la configuration d'un voisin,
aucun moyen d'appeler le LLM, aucun contournement du sas, aucune primitive de
dessin libre — `montrer_zone` trace une zone, pas une fenêtre.

**Trois gardes sur l'écriture**, apprises de la version archivée :

1. **Un module n'écrit que dans SA CONFIGURATION** — préfixe d'office
   `mcp.<id>.config.` ou `ai.<id>.config.` Jamais `actif`, jamais `droits`,
   jamais `politiques` : ceux-là n'appartiennent qu'au corps et à l'utilisateur.
   *Sans ce grain, `maj_parametre("droits.touches", "autorise")` serait « chez
   lui » — et un module se rouvrirait une porte que l'utilisateur a fermée.*
2. **Toute clé hors `schema_config` est refusée et journalisée** comme un défaut
   du mod, exactement comme au § 3.2. La valeur est validée contre le schéma,
   jamais retenue brute.
3. **Le libellé d'attente n'est pas une valeur.** Une liste vide affiche
   « (relevé à l'ouverture) » ; l'enregistrer ferait chercher ce libellé dans la
   console au démarrage suivant, et échouer en accusant l'utilisateur d'un choix
   qu'il n'a pas fait. *(Défaut réel, corrigé le 7 août 2026.)*

> **Le nom `Hote` est réservé à cette façade.** Il est déjà pris ailleurs dans
> l'archive par un contrat sans intersection avec celui-ci ; la migration
> renomme l'autre (§ 13.4). Deux classes homonymes dans `core/` sont exactement
> ce que l'invariant 8 demande d'éviter.

## 6.5 Champs dynamiques — les modèles Copilot

Le corps **ne peut pas** connaître d'avance ce qu'un tenant offre.

```python
{"cle": "modele", "type": "choix", "libelle": "Modèle",
 "dynamique": True,                    # ⇒ le corps ajoute un bouton ⟳
 "options": [],                        # vide au départ
 "attente": "(relevé à l'ouverture)",
 "regime": "vif",
 "aide": "Les modèles réellement offerts par ton tenant."}
```

Le corps affiche le libellé d'attente, appelle `rafraichir()` à l'ouverture de
session et derrière ⟳, garde le choix enregistré **s'il existe encore** — et
s'il a disparu, il le **dit** plutôt que d'en imposer un au hasard. Un relevé
qui échoue s'annonce : un relevé silencieux ressemble exactement à un relevé qui
n'a pas eu lieu.

**Chez Copilot, relever et POSER sont le même geste** — ouvrir le menu, lire,
cliquer. `rafraichir()` peut donc écrire dans la console, et il **réapplique**
au passage le réglage enregistré. C'est pourquoi les deux méthodes coexistent
sans se marcher dessus : `rafraichir()` **tire** et repose, `maj_options()`
**pousse** une liste apprise autrement. En cas de conflit, **un `rafraichir()`
postérieur l'emporte**.

> Deux axes indépendants pour Copilot — **modèle** et **vitesse** — relevés
> séparément : l'un peut être introuvable sans faire perdre l'autre.

---

# 7. AIConnector

## 7.1 Ce qu'il expose

```python
class ConnecteurIA(Module):
    def capacites_media(self) -> dict: ...
    # {"texte": "natif", "image": "natif"|"chemin"|"description"|"non",
    #  "fichier": "natif"|"chemin"|"non"}

    def limites(self) -> dict: ...        # images par tour, octets par fichier…

    def garanties(self) -> dict: ...      # {"sans_trace": True|False|"impossible"}

    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]: ...
    def envoyer(self, tour: "Tour") -> Iterator["Evenement"]: ...
    def repondre_outils(self, resultats: list[tuple[str, "Resultat"]]
                        ) -> Iterator["Evenement"]: ...

    def coller_media(self, genre: str, octets: bytes,
                     nom: str) -> tuple[bool, str]: ...
    def recuperer(self, reference: str, destination: Path) -> str | None: ...
    def livrables(self, reponse) -> list["Piece"]: ...
    def derniere_reponse_riche(self) -> str: ...

    def interrompre_tour(self) -> None: ...   # barge-in — RÉVERSIBLE
    def fermer(self) -> None: ...             # § 6.3 — arrêt définitif, jamais annulé
    def reconnecter(self) -> tuple[bool, str]: ...

    OUTILS_INTERNES: list[dict] = []      # au format § 3.3, jamais des noms nus
    def risque_interne(self, nom: str, arguments: dict) -> "Exigence": ...
```

`Tour` est ce que le corps compose :

```python
Tour(texte: str, pieces: list["Piece"], consigne_systeme: str)
```

Le connecteur ne reçoit **jamais** une pièce non filtrée. La `consigne_systeme`
a besoin d'un porteur explicite : chaque connecteur la place comme son transport
le permet — paramètre natif quand il en existe un, préambule glissé en tête à
chaque message quand le service n'en accepte aucun (cas de Copilot, avec son
compteur pour ne pas la répéter). **Le libellé, lui, reste un réglage du corps**,
dans la famille Voix — parler court, sans markdown, sans URL, c'est une
préférence de l'utilisateur, pas une propriété du LLM.

### Deux niveaux d'arrêt, comme au corps

`interrompre_tour()` est **réversible** : le tour en cours cesse d'être consommé.
`fermer()` ne l'est **jamais** — et un tour resté en file ne doit pas pouvoir
l'effacer. Les fondre en un seul geste force à choisir entre un ⏹ qui ne ferme
pas le navigateur (profil verrouillé pour la session suivante) et un barge-in
qui tue la session.

### `repondre_outils` rend un FLUX, et prend une LISTE

Renvoyer un résultat **produit la suite de la conversation** : chez Copilot
comme chez le SDK, la réponse d'outil relance le modèle. Un contrat `-> None`
rend la chaîne d'appels inexprimable — l'orchestrateur n'aurait aucun moyen
d'obtenir cette suite.

Et il prend une **liste** parce qu'un aller-retour Copilot coûte **11 à 16
secondes** : grouper une salve en un seul tour n'est pas une optimisation, c'est
le contrat. Le connecteur regroupe s'il le peut ; un SDK boucle.

> **L'`id` d'un `AppelOutil` est attribué PAR LE CONNECTEUR**, d'un compteur
> local — jamais repris du texte du modèle. Un modèle sans appel de fonction
> écrit souvent « 1 » pour tous les appels d'une salve. Le connecteur, et lui
> seul, garde la correspondance id interne ↔ id de trame.

### `declarer_outils` peut ÉCHOUER

Chez un connecteur textuel, déclarer les outils n'est pas un enregistrement,
c'est une **conversation** : des fichiers écrits, découpés en messages de trois
pièces, chacun un tour complet interruptible, précédé d'un échange de
calibration. Une signature `-> None` ne peut rendre aucun de ces états, et
l'utilisateur croirait le modèle outillé alors qu'il n'a rien reçu.

Le corps **annonce le compte rendu** et **n'ouvre la porte des outils qu'en cas
de succès**. La calibration fait partie du contrat : un outil d'essai sans effet
de bord, éprouvant la voie réellement employée.

## 7.2 Le transport appartient au connecteur

**Chaque connecteur sait, et lui seul, comment son LLM demande un outil** —
Règle 1. Le SDK Claude a un mécanisme d'appel de fonction ; Copilot n'en a aucun
et il faut lui écrire une consigne puis relire ses réponses ; un modèle local
chargé par `llama-cpp-python` a une troisième forme encore. Ces savoir-faire
n'ont rien en commun.

Le connecteur émet un flux d'**événements normalisés** :

```
Parole(texte)              → à prononcer / afficher
AppelOutil(id, nom, args)  → le corps exécute, porte comprise
Fin(motif)
```

> **Un `Parole()` est déjà purgé des zones de protocole** — c'est le connecteur
> qui sait où elles commencent — **et déjà découpé en unités prononçables.**
> Sans cette règle, rien n'interdit à un connecteur d'émettre son texte brut, et
> la synthèse lit la trame `{"jsonrpc"…}` clé par clé.

> **Un `AppelOutil` peut ne pas venir du texte.** Chez Copilot, le canal
> *préféré* est un **fichier téléchargé de façon asynchrone**, hors du flux de
> réponse. C'est au connecteur de le normaliser en événement ; le corps n'a pas
> à savoir qu'un appel est arrivé par un téléchargement.

| | `AIConnector/claude/` | `AIConnector/copilot/` | `AIConnector/local/` |
|---|---|---|---|
| Transport | appel de fonction du SDK | consigne + relecture des trames | `llama-cpp-python`, selon ce que le GGUF sait faire |
| Le connecteur fait | mappe les schémas, convertit ses `tool_use` | écrit le catalogue, extrait les trames | charge le modèle, cadre ou mappe selon le cas |
| Le corps fait | **la même chose des trois côtés** : autoriser, exécuter, filtrer, répondre | idem | idem |

**L'exigence est tenue** : ajouter un MCP ne modifie aucun connecteur — chacun
reçoit une entrée de plus dans une liste qu'il traite déjà en boucle. Et le
corps n'a **aucune branche par LLM** : il ne voit que des `AppelOutil`.

### Une bibliothèque prêtée, et un format publié

Le corps offre, et les connecteurs **importent** :

- **`core/voix/filtre_parole.py`** — frontière de phrase, retrait des blocs de
  code, nettoyage pour la synthèse. La moitié de ce code est **commune aux trois
  cerveaux** ; le laisser chez Copilot ferait que le prochain connecteur le
  réécrive ou dégrade la chaîne vocale, que le § 4.2 appelle l'identité du
  produit.

Le corps publie en outre **le format standard du catalogue**,
`core.contrats.schema_json` — une définition, pas une bibliothèque de
négociation.

**Le protocole d'appel, lui, N'EST PLUS PRÊTÉ.** Il l'était : un seul
`core/outils/protocole_textuel.py` servait Copilot et le modèle local. La
scission a eu lieu, et chaque connecteur possède le sien —
`AIConnector/copilot/protocole.py`, `AIConnector/local/protocole.py`. Le
fichier d'origine ne subsiste que comme pierre tombale qui lève `ImportError`.

Ce n'est pas de la duplication par négligence : **ce sont deux négociations
différentes, pas deux copies d'une seule.** Copilot parle à une console web
qu'il ne contrôle pas et n'a aucun moyen de contraindre ; llama.cpp contraint
son échantillonnage par grammaire, et présente ses outils par le gabarit
embarqué du modèle ; le SDK de Claude appelle nativement et n'a besoin d'aucun
protocole textuel. Les tenir sur une implémentation commune les alignerait tous
sur le plus faible des trois — et c'est exactement ce que la mutualisation
coûtait avant la scission.

La responsabilité reste chez le connecteur ; ce qui est mutualisé, c'est ce qui
ne dépend d'aucun modèle.

## 7.3 Le verrou de la session sans trace

Ce n'est pas une question, c'est un **verrou**, et il lui faut un porteur
déclaré :

```python
def garanties(self) -> dict: ...   # {"sans_trace": True | False | "impossible"}
```

Posé par `demarrer()`, remis à jour si l'état change.

> **Si le connecteur ne garantit pas l'absence de trace :
> `declarer_outils()` n'est PAS appelé, la passerelle est DÉTRUITE, l'exécuteur
> avec — et le fil le dit.**

Ne pas envoyer le catalogue ne suffit pas : une trame trouvée dans une réponse
resterait exécutable alors que le canal n'a jamais été ouvert. C'est le
désarmement qui compte, pas le silence.

Le connecteur ne peut rien désarmer lui-même — il ignore quels MCP sont actifs
(Règle 3.4) — et le corps n'a aucun autre moyen d'apprendre l'échec. D'où le
fait déclaré plutôt que la question posée.

## 7.4 L'embarquement, la conversion, la matérialisation

L'utilisateur déclenche l'embarquement (§ 4.5). Le corps constitue la file, puis :

1. **il interroge `capacites_media()` D'ABORD** ;
2. **un genre non porté est converti** si le corps sait le faire — image →
   description locale, PDF → texte — et **le produit de la conversion traverse
   le sas au titre de son NOUVEAU genre, sans jamais desserrer** : c'est le
   plus strict des deux modes qui s'applique (§ 5.1). Une description d'image
   subit la politique du texte, mais pas plus souplement que celle de l'image ;
3. **puis la politique s'applique** ;
4. sinon la pièce est **annoncée comme non transmise**, jamais tue.

> L'ordre compte. Convertir *après* le sas ferait monter une donnée neuve — la
> description d'une image, le texte d'un PDF — sans la politique de son nouveau
> genre.

### La matérialisation est le DERNIER geste, et elle appartient au connecteur

> **Le corps transporte des OCTETS. Si le transport d'un connecteur exige un
> fichier, c'est LUI qui le matérialise, au dernier moment, dans son
> `transit/`.**

Ce n'est pas une préférence esthétique : coller une image dans la console
Copilot se fait déjà **sans fichier ni presse-papier** — les octets, encodés,
deviennent un événement de collage dans la page. Aucun fichier écrit, presse-
papier du poste intact. Déclarer `Piece(chemin=…)` comme unique porteur
supprimerait cette voie et remettrait les captures sur le disque.

Pour un vrai fichier, le connecteur remplit le champ de téléversement de la
page — ce qui accepte aussi un contenu en mémoire, sans passer par le disque
quand la bibliothèque le permet. Le fichier temporaire est le **repli**, pas la
règle, et il vit dans le volatil (§ 4.4).

> **`chemin` dans `capacites_media` porte un avertissement.** Remettre un chemin
> à un modèle outillé de `Read` lui rend le fichier réouvrable **hors du sas** —
> mode que l'archive a précisément quitté au profit des blocs de contenu. Réservé
> aux genres qu'aucune autre voie ne porte, et le fil le dit.

## 7.5 Ce qu'un connecteur ne fait jamais

Décider si une image peut partir — il *déclare* qu'il sait en porter, le sas
décide. Appeler un MCP. Écrire dans `config.json`. **Conserver un identifiant ou
un mot de passe en clair.**

> **Une session déléguée est admise, et elle se déclare.** Un profil de
> navigateur persistant contient les jetons M365 — c'est ce qui permet la
> connexion silencieuse en tête basse, et c'est un magasin du système, pas un
> secret que nous écrivons. La règle utile n'est pas « aucun secret sur disque »,
> c'est « aucun mot de passe écrit par nous ». Le manifeste déclare la session
> déléguée ; `profil_edge/` est une **donnée d'exécution**, exclue de ce qu'on
> copie d'un poste à l'autre.

---

# 8. MCP

## 8.1 Ce qu'il expose

```python
class ServiceMCP(Module):
    def outils(self) -> list[dict]: ...        # avec les méta de § 3.3
    def evaluer(self, nom: str, arguments: dict) -> "Exigence" | None: ...
    def appeler(self, nom: str, arguments: dict) -> "Resultat": ...
    def poignees(self) -> dict[str, list[str]]: ...   # relu après chaque appel
```

Les **droits** sont au manifeste (§ 6.2), pas dans une méthode : le corps doit
pouvoir les lire sans importer le module.

`poignees()` rend les identifiants que le mod a distribués au modèle — un
élément de page, un fichier listé. Le corps les agrège et **refuse en amont**,
de façon lisible, un argument qui n'en est pas un : « ce n'est pas un
identifiant que je t'ai transmis (connus : …) ». Le méta d'argument
correspondant, `"poignee": "<source>"`, se déclare au § 3.3. La garde de fond —
la résolution dans le mod — survit de toute façon ; ce qui se perdrait sans cela
est le refus **pédagogique**, celui qui apprend au modèle ce qu'il a le droit de
nommer.

## 8.2 `Resultat` — la seule forme de réponse

```python
Resultat(
    ok=True,
    texte="écran joint",                    # un COMPTE RENDU, jamais une donnée
    pieces=[Piece(...), ...],               # ce qui REMONTE, via le sas
    productions=[Production(nom=…, contenu=…)],   # ce qui DESCEND, via le § 10
    motif="",                               # pourquoi, si ok=False
)

Piece(
    genre="image",          # texte | image | fichier
    octets=b"\x89PNG…",     # LA VOIE NORMALE
    nom="ecran.png",
    chemin=None,            # repli, quand les octets ne tiennent pas en mémoire
    origine="capture",
    identifiant="p1",       # pour que le corps rende un verdict par pièce
)
```

### Trois règles, et elles se tiennent ensemble

**1. `texte` est un compte rendu, jamais une donnée du poste.** « écran joint »,
« 3 messages trouvés ». Toute donnée remontée est une `Piece`, **y compris du
texte** — sinon `texte` devient le trou par lequel le contenu du presse-papier
remonte sans filtre, ce qui est arrivé. Si le sas ne peut pas s'appliquer, le
résultat est un **refus explicite** (« rien ne t'est transmis »), jamais un
contenu brut.

**2. Le MCP ne joint rien lui-même.** Il rend des pièces ; le corps les passe au
sas, applique la politique du genre, ouvre l'outil s'il le faut, puis les
achemine — ou les rejette et **le dit au MCP comme au LLM**.

> **Conséquence à assumer** : un MCP qui produit des images **perd son crochet
> de filtrage et son crochet de jonction**. En échange, le corps lui rend ce qui
> a été retenu et ce qui a été rejeté, **par identifiant de pièce**, pour qu'il
> puisse composer son `texte`. Sans ce retour, l'invariant 4 se jouerait sur un
> texte que le module ne peut plus écrire.

**3. Le corps AMENDE le texte rendu au LLM quand une pièce est rejetée** — « la
pièce 1 n'a pas été transmise : ne raisonne pas sur son contenu ». Un mod ne
doit jamais affirmer qu'une pièce est jointe : il a rendu son `Resultat` avant
que le corps ne décide. *(Sans quoi le modèle décrit de mémoire une image qu'il
n'a pas reçue — défaut observé, corrigé, et que le contrat doit empêcher de
revenir.)*

## 8.3 Les deux destins d'une pièce

Une pièce sortie du sas ne va pas au même endroit selon son origine :

| Origine | Destin | Pourquoi |
|---|---|---|
| **Résultat d'un appel d'outil** | part avec la **trame de résultat**, par la capacité du connecteur, **dans le même tour** | c'est une réponse à une question du modèle |
| **Source de l'utilisateur** (§ 4.5) | entre dans la **file d'embarquement**, part avec la prochaine phrase | la file sert le tour de l'utilisateur |

**La file de jonction n'est pas le canal des résultats d'outil.** Les confondre
donne « je n'ai reçu que le chemin » et l'appariement de l'image au mauvais tour.

Si le connecteur ne sait pas porter le genre **dans un résultat**, la pièce est
**annoncée comme non transmise** (§ 7.4) — jamais silencieusement reportée au
tour suivant.

## 8.4 Ce que le corps déduit des droits

Le manifeste est la clé du paramétrage automatique. Le corps en déduit, dans
l'onglet Agentique :

- une ligne d'**autorisation** par droit : `interdit · demander · autorisé` ;
- une ligne de **politique de confidentialité par GENRE** — et **seulement pour
  les genres que ce MCP produit réellement**. Un MCP qui ne rend que du texte
  n'affiche qu'une ligne : proposer une politique d'image à qui n'en produit
  jamais serait un réglage qui ne peut pas se déclencher, donc une protection
  imaginaire (invariant 7).

> **Les genres produits se lisent au MANIFESTE** — le `genre` de chaque droit.
> `genre_retour` (§ 3.3) sert le sas **appel par appel** et ne pilote pas
> l'affichage des lignes. Deux sources pour la même chose finiraient par
> diverger ; celle qui pilote l'écran est la déclarée, celle qui pilote le
> filtrage est celle de l'appel.

Le tout dans un **bloc repliable**, accessible seulement si le MCP est coché.

## 8.5 Les serveurs adoptés

Le registre monte aussi des serveurs MCP **externes** en sous-processus
(`npx @playwright/mcp`). Un tel serveur n'a ni manifeste, ni droits déclarés, ni
méta d'outil, ni `evaluer()`. Appliqué à la lettre, le § 3.2 le fermerait
intégralement.

**La règle : on l'adopte.** Un dossier ne contenant **que notre manifeste** :

```json
{
  "id": "playwright",
  "nom": "Navigateur Playwright (serveur officiel)",
  "type": "mcp-externe",
  "commande": ["npx", "@playwright/mcp@latest", "--isolated"],
  "droits": [
    {"cle": "piloter_navigateur", "libelle": "Piloter un navigateur",
     "genre": "image", "risque": "ecriture",
     "aide": "Le modèle clique et lit des pages dans un navigateur séparé."}
  ],
  "risque_defaut": "execution",
  "config": [
    {"cle": "profil", "type": "dossier", "libelle": "Profil persistant",
     "vers": "--user-data-dir", "regime": "redemarrage"},
    {"cle": "headless", "type": "booleen", "libelle": "Fenêtre masquée",
     "vers": "--headless"}
  ]
}
```

Trois propriétés en découlent :

1. **C'est NOUS qui répondons de ce que le serveur a le droit de faire.** Le code
   tiers n'est jamais cru sur parole ; il reçoit le même sas et la même porte.
2. **Il devient activable et paramétrable comme un mod.** Le bloc `config` mappe
   nos champs déclarés sur les arguments ou les variables du serveur externe
   (`vers`), et le corps les rend avec le même code générique que tout le reste.
   Un serveur adopté a donc son bloc repliable, ses cases, ses genres.
3. **Le classement par motifs survit — pour eux seuls.** Un catalogue tiers ne
   porte pas nos méta ; `classer()` déduit le risque du **nom** de l'outil (la
   description est de la prose et ment), journalise sa déduction, et ce qui est
   déduit n'est **jamais mémorisable**. C'est un défaut assumé et étalonné sur
   le vrai serveur Playwright, pas la méthode générale du § 3.3.

## 8.6 Ce qu'un MCP ne fait jamais

Afficher une fenêtre, jouer un son. Lire la configuration d'un voisin. Appeler
le LLM. Décider qu'un de ses résultats n'a pas besoin du sas. Ouvrir ou fermer
une ressource que le corps lui prête. Demander une autorisation pour un droit
qu'il n'a pas déclaré (§ 3.2). Tenir sa propre table d'autorisations — ce serait
la seconde porte.

---

# 9. Qui valide, et comment

La grille que le § 5 et le § 6.4 invoquent. Elle existe dans le code ; elle
n'était écrite nulle part, et un mécanisme de sûreté qui ne vit que dans un
fichier qu'on déplace se perd au premier déménagement.

## 9.1 Deux axes

| Axe | Valeurs |
|---|---|
| **Demandeur** | `llm` (le modèle réclame) · `auto` (l'application propose d'elle-même) |
| **Origine** | `capture · presse · navigation · frappe · fichiers · commande · agent` |

## 9.2 Quatre modes

| Mode | Ce qu'il fait |
|---|---|
| `auto` | la politique décide, sans question |
| `auto_vocal` | la politique décide, **et on peut valider à la voix** |
| `ecran` | question à l'écran, toujours |
| `vocal` | question à la voix, repli sur l'écran |

> **`auto` et « à la voix » sont sur deux axes distincts.** « La politique
> décide » ne veut pas dire « on ne me demande rien » : d'où `auto_vocal`. Les
> confondre a produit un réglage qu'on croyait comprendre et qui faisait autre
> chose.

## 9.3 Les origines réellement offertes

Toutes les origines n'ont pas de sens pour tous les demandeurs. La table
`origines_par_demandeur` est **close** et c'est l'invariant 7 en action : un
réglage qui ne peut pas se déclencher est une protection imaginaire.

| Demandeur | Origines offertes |
|---|---|
| `llm` | les sept |
| `auto` | `capture`, `presse` — l'application ne propose rien d'autre d'elle-même |

**Défauts** : `capture` vaut `ecran` pour les deux demandeurs. Une capture sort
une image du poste ; on la regarde avant.

**Le fail-safe est ASYMÉTRIQUE** : une valeur illisible retombe sur `ecran`,
**jamais** sur `auto`. On demande, quitte à agacer.

## 9.4 Le canal vocal et ses conditions

Le canal vocal ne s'ouvre pas parce qu'une case est cochée. **Trois** conditions,
toutes nécessaires :

1. une **autorité désignée** (§ 4.2) ;
2. une question qui a pu être **prononcée** — synthèse audible ;
3. un **micro vivant**.

À défaut, la question part à l'écran, et **on le dit à voix haute** quand c'est
possible. Sur un poste où la synthèse est muette, une porte qui ne vérifierait
que le réglage poserait une question que personne n'entend, puis attendrait son
délai — panne invisible et lente.

**N tours, délai D** — fixés **ici** et cités partout ailleurs. Le silence ne
vaut jamais accord pour une **autorisation** ; le doute d'identité (§ 4.2) est
distinct du doute de contenu ; l'épuisement des tours **replie sur l'écran**, il
ne refuse pas.

## 9.5 Du genre à l'origine

La confirmation d'un fichier (§ 5) est une **question fermée** : elle suit donc
cette grille. Le pont entre les deux vocabulaires doit être explicite, faute de
quoi il se fait tout seul et mal — l'archive projetait `presse_papier.texte`,
`.image` et `.fichier` sur une **seule** origine, `presse`.

| Ce qui demande | Origine |
|---|---|
| pièce du veilleur, quel qu'en soit le genre | `presse` |
| capture d'écran, du corps ou d'un mod | `capture` |
| fichier déposé ou produit | `fichiers` |
| page du navigateur métier | `navigation` |
| frappe clavier | `frappe` |
| ligne de commande | `commande` |
| geste de l'agent sans autre origine | `agent` |

`core.validations` est la clé de configuration (§ 11.1). La forme ancienne,
plate, reste lisible à la migration (§ 11.4).

---

# 10. Les fichiers entrants

Le sens descendant a sa politique propre : rien ne sort du poste, quelque chose
y **entre**. Le risque n'est pas la fuite, c'est l'écrasement et l'encombrement.

**`core.fichiers_entrants`**, trois valeurs :

| Mode | Comportement |
|---|---|
| `workspace` | déposé automatiquement, et le fil le dit. Le seul destin qui ne détruit rien |
| `proposer` | une question, avec un défaut protecteur si personne ne répond |
| `imposer` | une question **sans échéance** : rien n'est écrit tant qu'on n'a pas répondu |

Branches : **Déposer** · **Parcourir…** · **Rejeter**.

1. **Une proposition ou une imposition à la fois.** Six fichiers produits
   d'affilée poseraient six questions empilées, dont on répondrait aux dernières
   sans lire. Elles passent par la **file unique** du § 3.5, et l'entête dit
   « 2 sur 6 ».
2. **Jamais d'écrasement silencieux.** Un nom pris devient `nom (2).ext`.
3. **Rejeter n'est pas une panne.** Le LLM reçoit « l'utilisateur n'a pas retenu
   ce fichier », pas une erreur d'écriture qu'il réessaierait.

> **Le transit n'est pas le workspace.** Un fichier produit par le modèle
> atterrit d'abord dans le `transit/` du connecteur (§ 6.1), **jamais** dans
> `workspace/`. Sans cette séparation, un fichier serait déposé avant la
> question — ce que le mode `imposer` interdit en toutes lettres.

> Le défaut de `proposer` penche vers `workspace` : se tromper en déposant coûte
> un fichier à ranger, se tromper en rejetant perd le travail du modèle.

Un fichier qu'un **mod** produit passe par le champ `productions` de son
`Resultat` (§ 8.2) : c'est le corps qui décide de l'atterrissage. Un mod
n'écrit pas lui-même — sinon `core.fichiers_entrants` ne se déclencherait jamais
pour lui, et le réglage serait imaginaire.

---

# 11. La configuration

## 11.1 Un fichier, trois espaces de noms

```json
{
  "core": { "politique_generale": "confidentiel", "capture_mode": "retouche",
            "fichiers_entrants": "proposer", "images_ephemeres": true,
            "presse_ecrire": false, "workspace": "workspace",
            "validations": { "llm": { "capture": "ecran", "presse": "auto_vocal" },
                             "auto": { "presse": "auto" } },
            "presse": { "texte":  { "ramassage": "dernier", "mode": "defaut" },
                        "image":  { "ramassage": "dernier", "mode": "confidentialiser" },
                        "fichier":{ "ramassage": "jamais",  "mode": "defaut" } } },
  "ai":   { "actif": "copilot",
            "claude":  { "config": { "modele": "claude-opus-5", "effort": "high" },
                         "droits": { "executer": "demander", "lire_fichier": "demander",
                                     "aller_sur_le_web": "interdit" } },
            "copilot": { "config": { "compte": "…", "modele": "GPT-5", "vitesse": "rapide" } },
            "local":   { "config": { "gguf": "models/llm/qwen3-8b-q4.gguf",
                                     "mmproj": "", "contexte": 8192 } } },
  "mcp":  { "poste":      { "actif": true,
                            "droits":     { "taper_clavier": "demander", … },
                            "politiques": { "texte": "defaut", "image": "confidentialiser" },
                            "config":     { "borne_saisie": 2000 } },
            "playwright": { "actif": false, "config": { "headless": true } },
            "courriel":   { "actif": false, … } }
}
```

**`droits` et `politiques` sont hors de `config`** — c'est ce grain qui rend la
garde 1 du § 6.4 applicable : un module écrit dans `config`, et nulle part
ailleurs.

## 11.2 Cinq invariants

1. **Un réglage déclaré doit être COLLECTÉ.** Un champ présent à l'écran et
   jamais écrit marche en séance et meurt au redémarrage. *(C'est ce qui a rendu
   la validation vocale inatteignable pendant des semaines.)*
2. **Un réglage présent doit être LU.** Un champ que personne ne lit est pire
   qu'absent : on se croit protégé.
3. **Un réglage déclare son RÉGIME**, et la table est exhaustive : `vif` (relu à
   chaque usage) · `reconnexion` · `redemarrage`. Défaut prudent :
   `redemarrage`, et l'interface le **dit** — sinon on promet à tort qu'un
   réglage s'applique en direct. Les politiques de confidentialité sont `vif`,
   par contrat : durcir un réglage en séance doit mordre tout de suite.
4. **Un changement de forme des clés se MIGRE et se DIT** (§ 11.4). L'omission
   vaut refus (invariant 16.5) — mais seulement pour ce qu'on n'a pas su
   traduire, jamais pour ce qu'on a renommé soi-même.
5. **La configuration d'un module désinstallé est CONSERVÉE.** Purger demande un
   geste explicite.

> **Le CORPS déclare ses réglages par un schéma**, de même forme que
> `schema_config()`, rendu et collecté par le même code générique. Sans cela,
> `core.*` — l'espace de noms où le défaut historique a eu lieu — serait le seul
> à garder une interface écrite à la main, donc le seul sans garde possible.
> L'invariant 1 devient alors structurel des deux côtés, et le banc se réécrit
> en une ligne : *tout champ du schéma existe dans la configuration écrite*.

> **Tout chemin de la configuration est relatif à la racine d'installation**,
> jamais absolu. La migration réécrit les absolus existants. Un exécutable
> déplacé doit démarrer.

Le corps vérifie ces points **au démarrage** et les journalise.

## 11.3 Les secrets ne sont jamais écrits

Un champ `secret` n'entre pas dans `config.json`. Il est demandé au moment de
s'en servir (`hote.secret()`), gardé le temps de l'appel, oublié — et redemandé
quand le jeton expire. Sur un poste hospitalier, un secret rangé dans un JSON
est un secret qui finit ailleurs.

> **C'est un CHANGEMENT, et il se nomme.** Aujourd'hui seul le mot de passe
> courriel est exempté ; `api_key`, `llm_api_key`, `local_api_key` et les clés
> par modèle sont saisies, collectées et persistées. Elles ne le seront plus. La
> migration les **retire du fichier en le disant**, plutôt que de les laisser
> dormir dans un JSON migré.

## 11.4 La migration

Le fichier vivant compte 81 clés écrites pour 150 champs déclarés, à plat. Sans
migration, le chargeur ne reconnaîtrait aucune clé, l'application repartirait
aux défauts, et le premier enregistrement écraserait l'original. Le projet sait
pourtant migrer, et le journalise : c'est un acquis, pas une nouveauté.

- **Table ancien → nouveau**, appliquée au chargement, **journalisée, jamais
  silencieuse** ;
- **copie `.bak`** avant la première réécriture ;
- **refus de démarrer plutôt que retour aux défauts** si la migration échoue
  (invariant 16.1) ;
- traductions de valeurs : `allow → autorisé`, `deny → interdit`,
  `ask → demander` ;
- traduction de **clé** : le réglage était indexé par **nom d'outil**, il l'est
  désormais par **droit** — `presse_papier_lire → lire_presse`,
  `presse_papier_ecrire → ecrire_presse`, `saisir → taper_texte`,
  `touches → taper_touches`, `ecran_voir → voir_ecran`,
  `fenetre_active → voir_fenetre`. Sans cette table, l'utilisateur qui avait
  `saisir: allow` retrouve un poste muet et aucune règle ne le lui explique ;

  > **`saisir` et `touches` ne fusionnent PAS** en un droit `taper_clavier`,
  > bien que ce fût tentant. Le fichier vivant les règle **différemment** —
  > `saisir: allow`, `touches: deny`. Les confondre imposerait de retenir le
  > plus strict (invariant 1) et couperait donc en silence une capacité que
  > l'utilisateur avait ouverte. Le grain d'un droit peut descendre à l'outil
  > (§ 6.2) : c'est exactement le cas de figure pour lequel cette liberté
  > existe.
- `agent_workdir → core.workspace`.

**L'identifiant d'un réglage est un CONTRAT.** L'assistance aux applications
désigne les champs par leur identifiant pour ouvrir l'onglet et guider à la
voix. Renommer un réglage impose de le renommer là aussi, et le banc doit le
vérifier **sur la vraie table** — celui d'aujourd'hui lit un nom que le module
n'expose pas, donc il ne vérifie rien.

---

# 12. Qui autorise quoi

| Question | Décidé par | Sur quelle base |
|---|---|---|
| Ce module est-il branché ? | **corps** | case de l'onglet |
| Cet outil est-il ouvert ? | **corps** | droit du manifeste × réglage utilisateur |
| **CET appel-ci est-il risqué ?** | **module** | `evaluer()` / `risque_interne()` — le corps ne sait pas lire une ligne de commande |
| Cet appel est-il autorisé maintenant ? | **corps**, sur l'exigence **la plus stricte** | risque composé × **portée** × politique × porte |
| Faut-il demander DAVANTAGE, en cours d'exécution ? | **module** | `hote.demander_autorisation()`, sur un droit **déclaré** |
| Ce résultat peut-il remonter ? | **corps** | `niveau_effectif(genre, politique, cran)` × outil |
| Faut-il caviarder EN PLUS ? | **module** | `hote.confidentialiser()` |
| Ce connecteur peut-il porter cette image ? | **connecteur déclare**, **corps décide** | `capacites_media()` |
| **La session est-elle sans trace ?** | **connecteur déclare**, **corps décide** | `garanties()` — sinon canal fermé et passerelle détruite (§ 7.3) |
| Le SDK veut lancer `Bash` — on autorise ? | **connecteur fait suivre**, **corps décide** | `OUTILS_INTERNES` + passerelle |
| Où atterrit ce fichier produit ? | **corps** | `fichiers_entrants` × file unique |
| Où l'agent tape-t-il ? | **utilisateur seul** | fenêtre désignée à la main |
| **Qui peut faire partir la file d'embarquement ?** | **corps** | le locuteur du tour, identifié et **au moins interrupteur** — autorité comprise. Inconnu ⇒ rien ne part |
| **Qui peut répondre à une question posée À LA VOIX ?** | **corps** | la voix unique **désignée** autorité, vérifiée par empreinte à **chaque** réponse |
| Que contient ce résultat ? | **module** | c'est son métier |

Trois lectures, à tenir ensemble :

- **aucune ligne où un module décide seul de ce que le corps fait SORTIR** ;
- **plusieurs lignes où un module resserre** ce que le corps avait desserré ;
- **aucune ligne où le corps dicte COMMENT un module agit** sur la machine.

## 12.1 Les dépendances entre capacités

Certaines cases **ne servent à rien sans une autre**, et un module ne peut pas le
savoir — il ignore les autres (Règle 3.4). **Le corps seul détient ce graphe**,
et il doit l'afficher, sans quoi l'utilisateur coche une case inerte :

```
connecteur ─┬─ claude   ──→ droits des OUTILS_INTERNES
            ├─ copilot  ──→ [session sans trace] ──→ canal d'outils ouvert
            │                                          └──→ droits des MCP cochés
            └─ local    ──→ (selon ce que le GGUF sait faire)

MCP/poste.saisir ──→ une fenêtre DÉSIGNÉE par l'utilisateur
                     (sans elle, l'outil est inopérant et le DIT)
```

Le rangement par **paliers** — « il m'écoute et il écrit », « il me répond »,
« il voit ce que je lui montre », « il me rend des fichiers », « il agit sur le
web », « il agit sur mon poste » — n'impose pas d'ordre : il rend lisible ce qui
dépend de quoi, et met côte à côte les cases qui exposent la même chose. **Une
seule règle de lecture** : un marqueur signale une case qui fait **sortir des
données du poste** ; le reste travaille en local.

---

# 13. Où va chaque fichier de l'archive

## 13.1 Le préfixe `copilot_` est un accident

Trois fichiers portent le nom de Copilot. Deux ne lui doivent rien ; le
troisième, si — mais pas en entier.

| Archive | Ce que c'est | Devient |
|---|---|---|
| `copilot_mcp.py` | le **protocole** : cadrer, extraire, valider, formater | `core/outils/protocole_textuel.py` |
| ↳ sa classe `Passerelle` | la **porte** : risque, exigence, dialogue, journal | `core/outils/porte.py` |
| ↳ sa méthode `traiter()`/`_un_appel()` | la **boucle de salve** : coupure, exécution, journal | `core/orchestrateur.py` (§ 4.3) |
| ↳ sa fonction libre `traiter()` | une **seconde voie d'exécution sans porte** | **supprimée** — ou utilitaire de banc, hors du paquet livré |
| `copilot_relais.py` ↳ le registre | `ServeurStdio`, `Relais`, `monter`, `executeur_compose` | `core/outils/registre.py` |
| `copilot_relais.py` ↳ le catalogue | `repartir`, `ecrire_catalogue`, lots et limite de pièces, prompt d'ouverture, `calibrer` | `AIConnector/copilot/` — **c'est du Copilot** |
| `copilot_relais.py` ↳ `classer()` | déduction du risque pour serveurs adoptés | `core/outils/registre.py` (§ 8.5) |
| `copilot_catalogue.py` | § 13.2 | éclaté |
| `copilot_playwright.py` | § 13.3 | éclaté |
| `copilot_livrables.py` ↳ ancres SharePoint | propre à une réponse **Copilot** | `AIConnector/copilot/livrables.py` |
| `copilot_livrables.py` ↳ `telecharger_par_graph` | générique | `core/livrables.py` |

Séparer la porte du protocole n'est pas cosmétique : c'est la pièce de sécurité,
elle mérite un fichier qu'on relit seul. **Et la porte est plus grande que ce que
`Passerelle` contient** : la file sérialisée et son échéance, la mémoire de
session « toujours autoriser » et son invalidation, l'aiguillage écran/voix
vivent aujourd'hui dans l'interface. Ils vont **aussi** dans `core/outils/porte.py`.

> **Il n'y a qu'UNE mémoire « toujours ».** L'archive en porte deux, dont une
> morte en production. Deux mémoires valent deux portes.

> **L'échéance du serveur stdio est déclarée et jamais appliquée.** C'est une
> reprise à faire, pas un acquis à recopier (§ 3.5, règle 1).

## 13.2 `copilot_catalogue.py` — ni au connecteur, ni en bloc

Rien là-dedans n'est propre à Copilot (Règle 1) : un outil de navigateur sert
autant à Claude.

| Outils | Va dans | Ce qu'il appelle vraiment |
|---|---|---|
| `navigateur.elements`, `.chercher`, `.commande` | `MCP/navigateur/` | `browser_agent.py` — et la ressource prêtée donne accès à l'**évaluation sur le fil du navigateur**, pas à un simple identifiant |
| `navigateur.inventorier` | `MCP/navigateur/inventaire.py` | `browser_inspect.py`, seul détenteur du cran de confidentialité que le poste consulte |
| `fichiers.*` | `MCP/fichiers/` | l'espace de travail ; `ecrire` rend une **production** (§ 10) |
| `assistance.documentation` | `MCP/assistance/` | `assistance.py` — la doc maison par application |
| `assistance.montrer` | `MCP/assistance/`, **mais le tracé reste au corps** | `hote.montrer_zone()` (§ 6.4) : le mod ne dessine pas |
| `presse_papier.ecrire` | `MCP/poste/`, droit `ecrire_presse` | appelle `hote.ecrire_presse()` ; l'interrupteur ✍ du corps **prime** |
| `systeme.commande` | `MCP/systeme/` | décoché par défaut, et c'est lui qui lit sa propre ligne de commande (§ 3.4) |
| `utilisateur.demander` | **corps** (§ 4.7) | **la** mécanique d'arbitrage. Un mod qui la posséderait pourrait la remplacer. Et elle est sa propre autorisation (§ 3.2) |

> **La tolérance de forme n'est pas de l'outil, elle est du connecteur.** Un
> tableau reçu en chaîne, des options collées faute de séparateur : ce sont des
> défauts mesurés d'un LLM **sans appel de fonction**. Rapatriés « au corps »
> avec l'outil, ils rendraient le corps LLM-dépendant, ce que le § 4.3 interdit ;
> oubliés au déplacement, ils ramèneraient le bouton radio unique portant trois
> libellés collés. Ils vont dans `core/outils/protocole_textuel.py`, et le corps
> reçoit une liste déjà normalisée. **Les bornes de sens** — dix options, cent
> vingt caractères par option, deux mille de message, libellés non dupliqués,
> « Autre… » réservé au choix unique et posé par l'application jamais par le
> modèle — **restent au corps.**

> **Le navigateur a un maître, et ce n'est pas le mod.** Son cycle de vie
> (ouverture, profil persistant, fermeture) reste au corps : c'est l'utilisateur
> qui l'ouvre au bouton 🌐, et une fenêtre encore authentifiée sur l'applicatif
> métier ne doit pas survivre à un mod qu'on décoche. `MCP/navigateur/` reçoit
> une **ressource restreinte** par `Hote` et agit dessus ; l'objet prêté ne
> porte ni ouverture ni fermeture — sans quoi l'interdit ne serait qu'une
> convention.

## 13.3 Les deux fichiers de neuf mille lignes

C'est la découpe la plus lourde du chantier, et elle n'était spécifiée nulle
part.

| `archive/voice_agent.py` (9 137 l.) | Devient |
|---|---|
| VAD · SpeakerGate · VoiceRegistry · SpeakerSegmenter · WhisperSTT · TurnDetector · StreamingTranscriber · XttsTTS · PiperTTS · KokoroTTS · Player | `core/voix/` |
| `Presse` · `PresseWatcher` · `Ecran` · `joindre_presse_papier` · `capturer_et_joindre` | `core/sources/` |
| `VoiceAgent` — boucle, ⏹, piétinement | `core/orchestrateur/` |
| `Config` · `migrate_config` | `core/config.py` |
| `dossier_volatil` · `purger_volatils` | `core/volatil.py` |
| `ClaudeLLM` (l. 2089-2627) — SDK asynchrone, générateur synchrone de phrases, `can_use_tool` | **`AIConnector/claude/mod.py`** |
| `LocalChatLLM` (l. 2628-2890) | **`AIConnector/local/mod.py`** — base du connecteur `llama-cpp-python` |
| `FakeLLM` (l. 2056) | `AIConnector/factice/` — celui qu'exige l'étape 4 du § 17 |

| `archive/voice_agent_gui.py` (≈9 000 l.) | Devient |
|---|---|
| onglets, barre, fil, journal, bulles, raccourcis | `core/ui/` |
| l'implémentation de `Hote` (§ 6.4) | `core/ui/hote.py` |
| `_perm_queue`, `_pump_permissions`, échéance | `core/outils/porte.py` |
| `_always_allow`, `_memorisable`, clés non mémorisables | `core/outils/porte.py` |
| `_mode_validation`, `_valider_de_vive_voix` | `core/porte/vocal.py` (§ 9) |
| le désarmement sur échec de session sans trace | `core/outils/porte.py` (§ 7.3) |

> **L'interface Tk ne garde que le rendu**, derrière un `poser_question(…)` que
> le banc peut doubler. C'est la condition pour que l'étape 2 du § 17 s'éprouve
> sans écran.

> `micro_sources.py` reçoit son agent par injection et l'interroge par
> `hasattr(agent, "joindre_presse_papier")` : le corps doit continuer d'offrir
> cette méthode sous un **nom stable**.

## 13.4 Le reste

| Archive | Devient |
|---|---|
| `micro_sources.py` | `core/sas/` + `core/sources/` — les six modes, les trois politiques, `niveau_effectif` |
| `micro_socle.py` ↳ `Piece`, `GENRES_PIECE` | **`core/sas/piece.py`** — c'est le contrat du sas, pas du micro-LLM |
| `micro_socle.py` ↳ classes de risque, table risque × localité | **`core/outils/politique.py`**, importée par la porte |
| `micro_cerveau.py` ↳ `piece_texte`, `piece_fichier`, `FilePieces`, `Panier` | `core/sas/` |
| `micro_cerveau.py` ↳ `CerveauCopilot`/`Claude`/`LlamaCpp`/`OpenAI` | **`AIConnector/<id>/`** — Règle 1 : ce sont des connecteurs |
| `micro_dictee.py` | `MCP/poste/dictee.py` — frappe clavier et garde de fenêtre (invariant 6) |
| `micro_files.py` | `core/orchestrateur/files.py` |
| `micro_pilote.py` ↳ sa classe `Hote` | **renommée** `Monde` — le nom `Hote` est réservé (§ 6.4) |
| `validation_vocale.py` | `core/porte/vocal.py` — et son contenu s'écrit au § 9 |
| `caviardage_texte*.py`, `image_editor.py` | `core/sas/outils/` — jamais des mods |
| `local_llm.py` | éclaté : caviardage mécanique → `core/sas/`, VLM → `core/vision/` |
| `documents.py` | `core/sas/documents.py` — c'est lui qui décide si un fichier devient du `texte` (§ 5.1) |
| `serveur_poste.py` | `MCP/poste/mod.py` **moins** sa table `deny/ask/allow` (remplacée par `droits[] × réglage`, § 12) et **moins** sa boucle de filtrage et de jonction (→ `core/sas/`) |
| `serveur_courriel.py` + `courriel.py` | `MCP/courriel/` |
| `email_access.py` | `MCP/courriel/graph.py` — **seul** détenteur du flux d'authentification ; `core/livrables.py` ne s'authentifie jamais lui-même et reçoit son jeton par `Hote` |
| `browser_agent.py` | éclaté : `BrowserAgent`, cycle de vie et profil → `core/navigateur/` ; `classer` → `MCP/navigateur/` |
| `browser_inspect.py` | `MCP/navigateur/inventaire.py` |
| `assistance.py` | `MCP/assistance/` |
| `config_help.py` | `core/assistance/sujets.py` — la table de sujets, dont les identifiants sont un contrat (§ 11.4) |
| `model_discovery.py` | `core/modeles/decouverte.py` — le « le corps les découvre au démarrage » du § 4.2 n'avait aucun fichier source |
| `micro_biblio.py`, `paquet_navigateur.py` | § 14 — second format de greffon, à statuer |
| `banc_formes.py` | `tests/` |

## 13.5 Ce qui ne se reconstruit pas

Un silence se lit comme un oubli, pas comme un rejet. Donc on le dit :

| Fichier | Pourquoi |
|---|---|
| `micro_llm.py`, `micro_llm.json`, `micro_grammaire.py`, `micro_moteur.py`, `micro_outils.py`, `micro_palette.py`, `micro_profils.py`, `micro_capacites.py`, `micro_banc.py`, `micro_v2.json` | **le micro-LLM sort du périmètre** (§ 18.1) |
| `gui.py` | ancienne interface, remplacée |
| `browser_copilote.py` | remplacé ; le retirer aussi des journaux suivis |
| `GraphOA2.py`, `RPA_DRH_reinit_motdepasse.py` | **autre projet** — dépendent d'un dossier absent |
| `tool_assist.py`, `model_diff.py`, `bench_whisper.py`, `transcribe_audio_file.py`, `test_*.py` | essais et outillage |

> Le préfixe `micro_` est un **accident de nommage**, comme `copilot_` : il ne
> désigne pas une destination. C'est pourquoi le § 13.4 énumère au lieu de
> globaliser.

---

# 14. Autres types de modules

| Candidat | Verdict | Pourquoi |
|---|---|---|
| **`Source/`** — sources supplémentaires (GED, scanner, dossier réseau) | **oui, à terme** | contrat proche du MCP. **Les sources de base restent au corps** (§ 4.5) : le bouton 📥 ne peut pas dépendre d'un module décochable |
| **`Voix/`** — moteurs STT/TTS alternatifs | **non pour l'instant** | la chaîne vocale EST le produit ; ses subtilités ne survivraient pas à une frontière de module. On garde une interface interne propre pour ouvrir plus tard |
| **`Paquet/`** — capacités du micro-LLM | **à statuer** | second format de greffon **déjà implémenté** (`micro_biblio.py` + `paquet_navigateur.py`), concurrent de celui des § 6 à § 8. Suspendu avec le micro-LLM (§ 18.1) |
| **Outils de confidentialité** | **jamais** | un mod capable de remplacer le feutre est un mod capable de ne rien masquer |
| **Porte d'autorisation** | **jamais** | même raison, en pire — et deux portes valent zéro porte |
| **`Livrable/`** — destinations | **peut-être** | trois destins suffisent aujourd'hui. À rouvrir pour « déposer sur SharePoint » |

---

# 15. Packaging

```
I.V.A..exe
config.json
models/
  whisper-fast-*/        STT
  piper/                 TTS léger
  huggingface/           cache HF : kokoro, pyannote (embeddings, segmentation)
  run-detector/          fin de tour
  llm/                   GGUF + mmproj du connecteur local
voices/                  empreintes vocales, signatures
profils_navigateur/
  metier/                le 🌐 du corps — évite login + MFA à chaque session
AIConnector/             claude/ · copilot/ · local/ · <les vôtres>
MCP/                     poste/ · courriel/ · navigateur/ · fichiers/ ·
                         assistance/ · systeme/ · playwright/ (adopté)
workspace/
  assistance/            la doc maison par application
  conversations/         le journal des tours
  …                      ce que l'agent produit et que l'utilisateur GARDE

(hors arborescence)
%TEMP%/vocalagent-<pid>/ images volatiles : captures, presse-papier, versions
                         caviardées. Purgé à l'arrêt, et au démarrage pour les
                         sessions mortes. RIEN de tout cela ne vit dans workspace/.
```

**Un mod ne s'installe pas, il se dépose.** Pas de gestionnaire de paquets, pas
de registre. On copie un dossier, il apparaît dans l'onglet.

**Les dépendances sont VÉRIFIÉES, jamais installées en silence.** Un mod dont
`requirements.txt` n'est pas satisfait s'affiche grisé avec ce qui manque.
Installer des paquets à l'insu de l'utilisateur sur un poste hospitalier n'est
pas envisageable.

---

# 16. Les invariants hérités

Chèrement acquis dans la version archivée. Ils valent pour le corps **et** pour
chaque module.

1. **Fail-safe orienté** — une valeur illisible retombe sur le choix le plus
   PROTECTEUR, jamais le plus permissif.
2. **Filtre absent ⇒ rien ne part**, pas même le chemin. Absent n'est pas
   « désactivé », c'est « on ne sait pas ce qu'on laisserait passer ».
3. **Un refus n'est pas une panne.** L'un se respecte, l'autre se répare.
4. **Un appel d'outil répond TOUJOURS.** Sans résultat, le modèle enchaîne en
   supposant que ça a marché. Y compris coupé, y compris refusé.
5. **L'omission vaut refus.** Une clé absente d'une table de droits n'est pas un
   oubli permissif.
6. **L'utilisateur désigne, le modèle ne choisit jamais** où taper, quelle
   fenêtre, quel écran.
7. **Ce qui n'est pas offert ne se règle pas.** Un réglage qui ne peut pas se
   déclencher est une protection imaginaire.
8. **Un mot ne change pas de sens en silence.** `desactive` a voulu dire « pas
   de caviardage » puis « ne rien remonter » — inversion complète. Renommer
   plutôt que réutiliser.
9. **Interrompu n'est pas refusé, et sans réponse n'est pas refusé.** Le
   résultat rendu au LLM dit lequel des trois s'est produit — et un refus n'est
   jamais imputé à l'utilisateur qui n'a rien dit.
10. **Toute attente porte une échéance et se réveille.** Sur un module, sur un
    sous-processus, sur un humain. Une attente sans réveil est un blocage qu'on
    découvre en séance.
11. **Une garde s'écrit « ∈ ensemble », jamais « == valeur ».** C'est une
    égalité sur un rôle qui a exclu l'autorité de la garde censée la protéger.
12. **Une protection qu'on ne peut pas tenir se DÉCLARE, elle ne se promet
    pas.** Une garantie fausse est pire qu'une garantie absente : on cesse de
    regarder (§ 2.1).

---

# 17. Ordre de construction

| # | Étape | Éprouvable par |
|---|---|---|
| 1 | Contrats et registre — manifeste, chargement, config namespacée, **migration** | bancs sur des mods factices + un vrai `config.json` |
| 2 | **Le sas et la porte** — politique, genres, `niveau_effectif`, exigence composée, file unique de questions, réentrance et **contrat de fil** | bancs — c'est le cœur, il se prouve sans interface |
| 3 | Chaîne vocale — reprise de l'existant, découpée, **détour et purge du tampon compris** | bancs + session réelle |
| 4 | Orchestrateur — boucle sur `AppelOutil` normalisés | bancs sur `AIConnector/factice` |
| 5 | Interface — onglets, rendu des schémas déclarés, **du corps comme des mods** | à l'écran |
| 6 | `AIConnector/claude`, `copilot`, `local` | session réelle |
| 7 | `MCP/poste`, `courriel`, `navigateur`, `fichiers`, `assistance`, `systeme`, `playwright` adopté | bancs + session |

**L'étape 2 avant l'étape 6** : le sas doit exister avant qu'un connecteur
puisse recevoir quoi que ce soit. C'est l'ordre qui empêche de « brancher
d'abord, sécuriser ensuite ».

**Bancs à ajouter à l'étape 2**, parce que la règle 5 du § 3.5 n'est aujourd'hui
tenue nulle part :

- ⏹ pendant une question pendante, **côté voix** ;
- ⏹ pendant une question d'**autorisation à l'écran** (celui de l'arbitrage
  existe déjà et sert de modèle — c'est le bon patron, et c'est la porte qui a
  le mauvais).

---

# 18. Hors périmètre, et questions ouvertes

## 18.1 Le micro-LLM

**Il n'est pas réimplémenté.** Décision du 8 août 2026.

Ce qui en dépendait et qui reste :
- `Piece`, `GENRES_PIECE` et les fabriques passent au sas (§ 13.4) — c'est le
  contrat de données du corps, pas celui de l'arbitre ;
- les classes de risque et la table risque × localité passent à la porte ;
- les quatre `Cerveau*` deviennent des `AIConnector` ;
- `micro_dictee` passe à `MCP/poste`.

Ce qui disparaît : l'arbitrage local avant le sas, les plans, la grammaire, le
moteur, les profils, la palette, le format `Paquet`, et les deux générations
concurrentes de descripteurs.

> **Ce qui le remplace en partie** : un `AIConnector/local/` chargeant un GGUF
> par `llama-cpp-python`. Ce n'est pas le même objet — l'un arbitrait *avant* le
> sas, l'autre est un cerveau comme les autres, *derrière* lui.

## 18.2 Ce qui reste ouvert

1. **Rechargement à chaud** : recharger le CODE d'un mod en pleine session, ou
   exiger un redémarrage ? *Préférence : activation/désactivation à chaud,
   rechargement du code au redémarrage.*
2. **Isolation** : un mod qui plante tombe seul, et le corps le grise en le
   disant. *Un mod ne tue jamais la session.*
3. **Signature des mods** : pas au départ. À rouvrir si des mods circulent entre
   établissements — c'est là que la Règle 2 montre sa limite, puisqu'un mod
   installé est un mod en qui l'on a choisi de croire.
4. **Un module trop bavard** : rien ne l'empêche de demander sans cesse, et
   c'est assumé — un mod pénible se décoche. Mais le corps **journalise** chaque
   question par module, pour qu'on sache lequel fatigue l'utilisateur.
5. **Le format `Paquet`** (§ 14) : suspendu avec le micro-LLM, à trancher s'il
   revient.
