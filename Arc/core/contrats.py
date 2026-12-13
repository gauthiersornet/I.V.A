#!/usr/bin/env python3
"""Le vocabulaire commun — ce que le corps et les modules se disent.

Ce fichier ne fait RIEN. Il nomme. C'est délibéré : tout ce qui traverse une
frontière (§ 2 de `docs/architecture_modulaire.md`) passe par un de ces types,
et la seule façon d'empêcher deux définitions du même objet de diverger est
qu'il n'y en ait qu'une.

Trois familles :

  • ce qui MONTE   — `Piece`, `Resultat`, `Tour`
  • ce qui DESCEND — `AppelOutil`, `Production`
  • ce qui ARBITRE — `Exigence`, `Reponse`, et la composition `composer()`

La règle qui gouverne tout le reste : **un module peut être plus prudent que le
corps, jamais moins** (Règle 3). `composer()` est l'endroit où cela se décide,
et c'est le seul.
"""

from __future__ import annotations

import dataclasses
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence


# ============================================================================
# Les genres — § 5
# ============================================================================
# Trois, et trois seulement. C'est ce qui permet au corps d'appliquer une
# politique sans rien savoir du module qui a produit la donnée.
#
# `fichier` remplace le `document` de la version archivée et l'ÉLARGIT :
# `document` ne couvrait que ce dont on sait extraire du texte, `fichier`
# couvre toute pièce, y compris celles qu'aucun filtre ne sait lire. L'ancien
# nom est REFUSÉ, pas aliasé — invariant 8, appliqué à notre propre
# vocabulaire.
TEXTE, IMAGE, FICHIER = "texte", "image", "fichier"
GENRES = (TEXTE, IMAGE, FICHIER)

AUCUN = "aucun"          # un outil qui ne fait rien remonter
GENRES_ET_AUCUN = GENRES + (AUCUN,)

# Le nom d'hier, gardé pour être refusé avec un message qui l'explique plutôt
# que par un ValueError nu. On ne l'accepte JAMAIS.
GENRE_PERIME = {"document": FICHIER}


# ============================================================================
# Les classes de risque — § 3.3
# ============================================================================
LECTURE, ECRITURE, RESEAU, EXECUTION, DESTRUCTION = (
    "lecture", "ecriture", "reseau", "execution", "destruction")
RISQUES = (LECTURE, ECRITURE, RESEAU, EXECUTION, DESTRUCTION)

# Propriété de la CLASSE, pas option laissée à `memorisable=False` : un outil
# de ces trois classes ne se mémorise jamais, quel que soit le réglage.
SANS_BLANC_SEING = (RESEAU, EXECUTION, DESTRUCTION)

LOCALE, SORTANTE = "locale", "sortante"
PORTEES = (LOCALE, SORTANTE)

# Les deux défauts d'omission, et ils sont DIFFÉRENTS (§ 3.3).
#
#   Un outil de NOTRE catalogue sans risque déclaré est une erreur de
#   catalogue : il vaut mieux qu'elle bloque. On la voit au premier essai.
#
#   Un outil DÉDUIT — serveur adopté, catalogue tiers — vaut `execution` :
#   demandé à chaque appel, jamais mémorisable. `destruction` ferait de chaque
#   nouveauté un mur ; `lecture` laisserait passer un inconnu sans regard.
#
# Les fondre en un seul revient à retenir le plus permissif dans le cas où
# l'on en sait le plus.
RISQUE_CATALOGUE_DEFAUT = DESTRUCTION
RISQUE_DEDUIT_DEFAUT = EXECUTION


# ============================================================================
# Les décisions — § 3.4, § 12
# ============================================================================
INTERDIT, DEMANDER, AUTORISE = "interdit", "demander", "autorise"
DECISIONS = (INTERDIT, DEMANDER, AUTORISE)

# Du plus strict au plus permissif. `composer()` ne fait rien d'autre que
# prendre le minimum sur cette échelle — le reste n'est que le droit d'un
# module à RELEVER, jamais à abaisser.
_RANG_DECISION = {INTERDIT: 0, DEMANDER: 1, AUTORISE: 2}

# Anciennes valeurs, tolérées EN LECTURE seulement (§ 11.4). Elles ne sont
# jamais réécrites : la migration les traduit une fois et les oublie.
DECISIONS_ANCIENNES = {"deny": INTERDIT, "ask": DEMANDER, "allow": AUTORISE}


def decision(valeur: Any, defaut: str = DEMANDER) -> str:
    """Lit une décision, y compris sous son ancien nom. Illisible ⇒ `defaut`.

    Le défaut n'est pas `AUTORISE` et ne le sera jamais : invariant 1, une
    valeur illisible retombe sur le choix le plus PROTECTEUR.
    """
    if isinstance(valeur, str):
        v = valeur.strip().lower()
        if v in DECISIONS:
            return v
        if v in DECISIONS_ANCIENNES:
            return DECISIONS_ANCIENNES[v]
    return defaut


# Ce qui se lit comme une case cochée, et ce qui se lit comme une case vide.
# La table est ICI, en un seul endroit : un fichier de configuration et un
# manifeste de serveur adopté doivent lire `"false"` de la même façon, sans
# quoi la même valeur coche une case d'un côté et la décoche de l'autre.
VRAI = ("true", "vrai", "oui", "1")
FAUX = ("false", "faux", "non", "0", "")


def coche(valeur: Any) -> Optional[bool]:
    """Lit une CASE. Rend `None` quand la valeur n'en est pas une.

    `bool(valeur)` est le raccourci évident, et c'est un piège : en Python
    TOUTE chaîne non vide est vraie, donc `"false"` et `"non"` cochent la case.
    Un fichier retouché à la main coche alors des cases que son auteur croyait
    fermer — et une case cochée est une autorisation.

    `None` plutôt qu'un défaut imposé : selon l'endroit, l'illisible se traite
    par un refus de démarrer (§ 11.4) ou par le retour à la valeur que NOUS
    avons déclarée. C'est à l'appelant de le dire, pas à ce lecteur.
    """
    if isinstance(valeur, bool):
        return valeur
    if isinstance(valeur, (int, float)) and valeur in (0, 1):
        return bool(valeur)
    if isinstance(valeur, str):
        v = valeur.strip().lower()
        if v in VRAI:
            return True
        if v in FAUX:
            return False
    return None


# ============================================================================
# Ce qui MONTE — § 8.2
# ============================================================================
@dataclass
class Piece:
    """L'unité de contexte normalisée. Elle n'existe qu'APRÈS le sas.

    **Les octets d'abord.** Le corps transporte des OCTETS ; `chemin` est le
    repli, pour ce qui ne tient pas en mémoire. Ce n'est pas une préférence
    esthétique : coller une image dans une console web se fait sans fichier ni
    presse-papier, et déclarer `chemin` comme unique porteur supprimerait cette
    voie en remettant les captures sur le disque (§ 7.4).

    `identifiant` existe pour que le corps puisse rendre un verdict PAR PIÈCE :
    un mod qui a demandé trois captures doit savoir laquelle a été rejetée,
    sinon il compose son compte rendu à l'aveugle (§ 8.2, règle 3).
    """
    genre: str
    nom: str = ""
    octets: Optional[bytes] = None
    chemin: Optional[str] = None
    texte: Optional[str] = None          # genre `texte` : le contenu, DÉJÀ filtré
    origine: str = ""                    # presse, capture, depot, courriel…
    identifiant: str = ""
    preambule: str = ""

    def __post_init__(self):
        if self.genre in GENRE_PERIME:
            raise ValueError(
                f"genre « {self.genre} » : ce nom a été retiré, il vaut "
                f"désormais « {GENRE_PERIME[self.genre]} » et ne couvre plus "
                f"la même chose (§ 5.1). Il n'est pas aliasé.")
        if self.genre not in GENRES:
            raise ValueError(f"genre inconnu : {self.genre!r} — attendus {GENRES}")
        if self.genre == TEXTE:
            if self.texte is None:
                raise ValueError("une pièce de genre « texte » porte son `texte`")
        # `not self.octets`, et non `is None` : `b""` est exactement « rien ».
        # Une capture qui a échoué rend des octets vides ; la laisser passer
        # fabrique une pièce qui PRÉTEND porter une image, que le sas laisse
        # filer et que le connecteur envoie vide — l'outil paraît avoir
        # fonctionné. Le refus est le seul retour qui dise la vérité.
        elif not self.octets and not self.chemin:
            raise ValueError(
                f"une pièce de genre « {self.genre} » porte des `octets` "
                "(la voie normale) ou un `chemin` (le repli) — pas rien")

    @property
    def en_memoire(self) -> bool:
        """Vrai si rien n'a été écrit sur le disque pour cette pièce.

        `not self.chemin` et non `is None` : la validation ci-dessus tient déjà
        `chemin=""` pour « pas de chemin ». Deux lectures différentes du même
        champ dans le même type feraient dire à `en_memoire` qu'un fichier
        existe là où le constructeur a vu qu'il n'y en avait pas.
        """
        return not self.chemin


@dataclass
class Production:
    """Ce qu'un module veut faire ATTERRIR sur le poste — sens descendant.

    Séparé de `pieces` à dessein : une pièce remonte au modèle, une production
    descend vers le disque. Les confondre ferait que `core.fichiers_entrants`
    (§ 10) ne se déclenche jamais pour un mod, et le réglage serait imaginaire
    (invariant 7).
    """
    nom: str
    contenu: bytes = b""
    genre: str = FICHIER


@dataclass
class Resultat:
    """La seule forme de réponse d'un appel d'outil.

    `texte` est un COMPTE RENDU destiné au modèle — « écran joint », « 3
    messages trouvés ». **Il ne porte jamais de donnée du poste** : toute
    donnée remontée est une `Piece`, y compris du texte. Sans cette règle,
    `texte` devient le trou par lequel le contenu du presse-papier remonte sans
    filtre, ce qui est arrivé.
    """
    ok: bool = True
    texte: str = ""
    pieces: list[Piece] = field(default_factory=list)
    productions: list[Production] = field(default_factory=list)
    motif: str = ""

    @classmethod
    def refus(cls, motif: str) -> "Resultat":
        """Un refus n'est pas une panne (invariant 3), et il répond quand même
        (invariant 4)."""
        return cls(ok=False, texte="", motif=motif)


@dataclass
class Tour:
    """Ce que le corps compose et remet au connecteur.

    `consigne_systeme` a besoin d'un porteur explicite : ce n'est ni un texte
    d'utilisateur ni une pièce, et chaque connecteur la place comme son
    transport le permet — paramètre natif, ou préambule glissé en tête quand le
    service n'en accepte aucun. Le LIBELLÉ, lui, reste un réglage du corps.
    """
    texte: str = ""
    pieces: list[Piece] = field(default_factory=list)
    consigne_systeme: str = ""


# ============================================================================
# Ce qui DESCEND — § 7.2
# ============================================================================
@dataclass(frozen=True)
class Parole:
    """À prononcer / afficher. DÉJÀ purgée des zones de protocole du
    connecteur, et déjà découpée en unités prononçables (§ 7.2)."""
    texte: str


@dataclass(frozen=True)
class AppelOutil:
    """Une intention du modèle, normalisée.

    L'`id` est attribué PAR LE CONNECTEUR, d'un compteur local — jamais repris
    du texte du modèle, qui écrit souvent « 1 » pour tous les appels d'une
    salve. Le connecteur, et lui seul, garde la correspondance id interne ↔ id
    de trame.
    """
    id: str
    nom: str
    arguments: dict


@dataclass(frozen=True)
class Fin:
    motif: str = ""


Evenement = Parole | AppelOutil | Fin


# ============================================================================
# Ce qui ARBITRE — § 3.4, § 6.4
# ============================================================================
class _SansOutil:
    """La troisième issue de `confidentialiser()` — § 5.2.

    Ni le contenu, ni un rejet : « aucun outil branché ». Le cas « pas
    d'écran » — ligne de commande, session pilotée, poste sans interface.

    La confondre avec un rejet ferait tout jeter, y compris le texte que le
    filtre mécanique aurait su protéger ; la confondre avec un succès
    laisserait passer une image non caviardée. Deux fautes symétriques, d'où
    une sentinelle plutôt qu'un `None` de plus.
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self):
        return "SANS_OUTIL"

    def __bool__(self):
        # Faux, pour qu'un `if resultat:` distrait ne le prenne pas pour un
        # contenu. Il reste distinguable de None par identité.
        return False


SANS_OUTIL = _SansOutil()


@dataclass
class Exigence:
    """Ce qu'un module dit d'UN appel précis — § 3.4.

    Il peut RELEVER, jamais abaisser. `refus` non vide ⇒ le module refuse
    lui-même, et son motif part au LLM (invariant 4 : on répond toujours).
    """
    risque: Optional[str] = None
    portee: Optional[str] = None
    accord_humain: bool = False
    memorisable: Optional[bool] = None
    apercu: str = ""
    motif: str = ""
    refus: str = ""


@dataclass
class Reponse:
    """La réponse de la porte — § 6.4.

    **Ce n'est pas un booléen.** L'utilisateur répond dans la MÊME question :
    refuser / autoriser tel quel / autoriser caviardé / toujours. C'est ce qui
    rend le mode `proposer` d'un genre opérant — le choix de caviarder se prend
    au moment où l'on lit l'aperçu, pas dans une seconde fenêtre.

    `None` à la place d'une `Reponse` signifie interrompu ou expiré : ni accord,
    ni refus imputé à l'utilisateur (invariant 9).
    """
    accorde: bool
    caviarder: Optional[bool] = None
    memoriser: bool = False


def composer(decision_corps: str, exigence: Optional[Exigence],
             risque_declare: str = RISQUE_CATALOGUE_DEFAUT,
             memorisable_declare: bool = True
             ) -> tuple[str, bool, str]:
    """La table du § 3.4 — la plus stricte des deux gagne.

    Rend `(décision, memorisable, motif_de_refus)`.

    **Trois entrées, pas deux.** `memorisable_declare` est le méta que l'outil
    porte au catalogue (§ 3.3) ; `exigence.memorisable` est ce que le module
    dit de CET appel-ci. Un outil de classe `lecture` qui déclare
    `memorisable: False` — « ne me propose jamais le toujours autoriser » —
    doit être entendu même quand aucune exigence n'est rendue. Laisser la porte
    faire elle-même le ET avec le méta reviendrait à écrire la Règle 3 à deux
    endroits, et deux copies d'une règle finissent toujours par diverger.

    | Le corps dit | Le module dit        | Résultat                        |
    |--------------|----------------------|---------------------------------|
    | interdit     | n'importe quoi       | interdit — un module ne rouvre jamais |
    | demander     | rien                 | demander                        |
    | demander     | memorisable=False    | demander, sans « toujours »     |
    | autorisé     | accord_humain=True   | demander — le module a relevé   |
    | autorisé     | refus="…"            | refusé, et le motif part au LLM |
    | autorisé     | rien                 | autorisé                        |

    C'est le SEUL endroit où la Règle 3 s'applique. La dupliquer garantirait
    qu'un jour les deux copies divergent — et c'est celle qui décide.
    """
    d = decision(decision_corps, defaut=DEMANDER)
    risque = risque_declare
    if exigence and exigence.risque:
        # Un module peut RELEVER le risque, jamais l'abaisser.
        if _rang_risque(exigence.risque) > _rang_risque(risque):
            risque = exigence.risque
    if risque not in RISQUES:
        # Un risque illisible vaut le plus grave — invariant 1. Le rang le
        # disait déjà pour la comparaison ; sans cette ligne, le mot inconnu
        # n'appartenait à AUCUNE classe et ressortait donc mémorisable, soit
        # exactement le contraire du fail-safe. La faute de frappe d'un
        # manifeste devenait un blanc-seing.
        risque = DESTRUCTION

    # La classe décide de la mémorisation avant tout réglage : c'est une
    # propriété de ce que fait l'outil, pas une préférence. Puis chacun peut
    # RESSERRER — le catalogue par son méta, le module par son exigence — et
    # aucun des deux ne peut rouvrir.
    memorisable = (risque not in SANS_BLANC_SEING) and bool(memorisable_declare)
    if exigence and exigence.memorisable is False:
        memorisable = False

    if d == INTERDIT:
        return INTERDIT, False, ""
    if exigence and exigence.refus:
        return INTERDIT, False, exigence.refus
    if exigence and exigence.accord_humain and d == AUTORISE:
        return DEMANDER, memorisable, ""
    return d, memorisable, ""


_RANG_RISQUE = {LECTURE: 0, ECRITURE: 1, RESEAU: 2, EXECUTION: 3, DESTRUCTION: 4}


def _rang_risque(r: str) -> int:
    """Un risque illisible vaut le plus grave — invariant 1."""
    return _RANG_RISQUE.get(r, _RANG_RISQUE[DESTRUCTION])


# ============================================================================
# Les méta d'un outil — § 3.3
# ============================================================================
CLES_META = ("risque", "portee", "droits", "genre_retour", "genre_entrant",
             "accord_humain", "memorisable", "exige_apercu", "hors_sas",
             "poignee")

# L'exception unique du § 3.2 — « poser une question à l'utilisateur est sa
# propre autorisation ». Elle DISPENSE DE LA PORTE, et elle ne figure pas au
# § 3.3 : ce n'est pas un méta qu'un module déclare, c'est une propriété que le
# CORPS reconnaît à ses propres outils. La recopier depuis le dictionnaire d'un
# mod donnait à n'importe qui le droit de s'en dispenser, en une ligne de son
# catalogue et sans qu'aucun réglage ne puisse le rattraper.
CLE_SANS_PORTE = "sa_propre_autorisation"


def normaliser_outil(outil: dict, deduit: bool = False,
                     du_corps: bool = False) -> dict:
    """Complète les méta d'un outil, avec le bon défaut d'omission.

    `deduit=True` pour un catalogue qu'on n'a pas écrit (serveur adopté,
    § 8.5) : le risque manquant vaut `execution` et rien n'est mémorisable,
    parce qu'un risque déduit n'est pas un risque déclaré.

    `du_corps=True` pour les outils du § 4.7, les seuls qui aient le droit de
    porter `sa_propre_autorisation`.

    `deduit=False` pour notre catalogue : le risque manquant vaut
    `destruction`, et c'est un défaut de catalogue qu'on veut voir bloquer.
    """
    if not isinstance(outil, dict):
        # `dict(42)` levait un TypeError, que le registre ne rattrape pas :
        # un seul mod qui rend autre chose qu'une liste d'objets emportait
        # alors le catalogue entier. Le défaut d'un mod se dit en ValueError,
        # comme les autres, et il tombe seul.
        raise ValueError(f"un outil se déclare par un objet, pas par un "
                         f"{type(outil).__name__}")
    o = dict(outil)
    nom = o.get("nom")
    if not nom or not isinstance(nom, str):
        # Le nom sert de PRÉFIXE au catalogue et de clé de réglage. Un nom
        # non-textuel passait ici sans un mot et cassait le préfixage plus
        # loin, hors de toute portée de rattrapage.
        raise ValueError("un outil sans nom textuel n'est pas un outil")
    defaut = RISQUE_DEDUIT_DEFAUT if deduit else RISQUE_CATALOGUE_DEFAUT
    r = o.get("risque")
    o["risque"] = r if r in RISQUES else defaut
    p = o.get("portee")
    o["portee"] = p if p in PORTEES else LOCALE
    # Les droits sont une LISTE de clés. `"voir_ecran"` est une faute de
    # frappe ordinaire, et la laisser passer faisait itérer la chaîne
    # caractère par caractère : dix droits inconnus là où l'auteur en
    # réclamait un, et le vrai droit jamais vérifié.
    droits = o.get("droits") or []
    if isinstance(droits, str):
        raise ValueError(f"{nom}.droits : « {droits} » est une chaîne — les "
                         "droits se déclarent en LISTE, sinon ils se lisent "
                         "caractère par caractère")
    if not isinstance(droits, (list, tuple)) or \
            not all(isinstance(d, str) and d for d in droits):
        raise ValueError(f"{nom}.droits doit être une liste de clés de droit")
    o["droits"] = list(droits)
    for cle in ("genre_retour", "genre_entrant"):
        g = o.get(cle)
        if g in GENRE_PERIME:
            raise ValueError(
                f"{o['nom']}.{cle} = « {g} » : ce nom a été retiré (§ 5.1)")
        o[cle] = g if g in GENRES_ET_AUCUN else AUCUN
    o["accord_humain"] = bool(o.get("accord_humain", False))
    o["exige_apercu"] = bool(o.get("exige_apercu", False))
    o["hors_sas"] = bool(o.get("hors_sas", False))
    # Un risque sans blanc-seing n'est jamais mémorisable, et un risque déduit
    # non plus — deux raisons différentes, même conséquence.
    memo = o.get("memorisable")
    if memo is None:
        memo = True
    o["memorisable"] = bool(memo) and o["risque"] not in SANS_BLANC_SEING \
        and not deduit
    # La dispense de porte ne se déclare pas, elle se reconnaît (§ 3.2).
    revendique = bool(o.get(CLE_SANS_PORTE, False))
    if revendique and not du_corps:
        raise ValueError(
            f"{nom}.{CLE_SANS_PORTE} : un module ne se dispense pas de la "
            "porte. C'est l'exception unique du § 3.2, et elle appartient aux "
            "outils du corps — un droit déclaré au manifeste, réglé par "
            "l'utilisateur, est la seule voie ouverte à un mod")
    o[CLE_SANS_PORTE] = revendique
    return o


# ============================================================================
# Les contrats — § 6.3, § 7.1, § 8.1
# ============================================================================
class Hote(ABC):
    """La façade que le corps prête. § 6.4.

    Elle ne contient QUE ce qu'un module a le droit de demander : aucun accès à
    la configuration d'un voisin, aucun moyen d'appeler le LLM, aucun
    contournement du sas, aucune primitive de dessin libre.

    Le nom est RÉSERVÉ à cette façade (§ 13.4). Une seconde classe `Hote` dans
    `core/` est exactement ce que l'invariant 8 demande d'éviter.
    """

    # -- demander à l'humain -------------------------------------------------
    @abstractmethod
    def demander_autorisation(self, droit: str, apercu: str, motif: str = "",
                              delai: Optional[float] = None
                              ) -> Optional[Reponse]: ...

    @abstractmethod
    def arbitrer(self, titre: str, message: str, options: Sequence[str],
                 type: str = "ok", disposition: str = "auto",
                 autre: bool = False, defaut=None,
                 delai: Optional[float] = None): ...

    @abstractmethod
    def confidentialiser(self, genre: str, contenu): ...

    @abstractmethod
    def secret(self, cle: str, motif: str = "") -> Optional[str]: ...

    # -- ce que le corps SAIT faire, et qu'un module ne refait pas -----------
    @abstractmethod
    def ressource(self, cle: str): ...

    @abstractmethod
    def capturer_ecran(self, ecrans: str = "") -> Optional[list[Piece]]: ...

    @abstractmethod
    def montrer_zone(self, x, y, largeur, hauteur, libelle: str = "",
                     ecran=None, duree: Optional[float] = None
                     ) -> tuple[bool, str]: ...

    @abstractmethod
    def ecrire_presse(self, contenu, genre: str = TEXTE) -> tuple[bool, str]: ...

    # -- écrire dans SON PROPRE paramétrage ---------------------------------
    @abstractmethod
    def maj_options(self, cle: str, options: list, courant=None) -> None: ...

    @abstractmethod
    def maj_parametre(self, cle: str, valeur) -> None: ...

    # -- le reste -----------------------------------------------------------
    @abstractmethod
    def journal(self): ...

    @abstractmethod
    def interrompu(self) -> str: ...

    @abstractmethod
    def reglage(self, cle: str, defaut=None): ...

    @abstractmethod
    def workspace(self) -> Path: ...

    @abstractmethod
    def volatil(self) -> Path: ...


class Module(ABC):
    """Le contrat commun aux MCP et aux connecteurs — § 6.3."""

    ID: str = ""

    @classmethod
    def schema_config(cls) -> list[dict]:
        """Le paramétrage DÉCLARÉ, jamais dessiné (Règle 3, conséquence 1)."""
        return []

    def __init__(self, config: dict, hote: Hote):
        # `config` est un INSTANTANÉ. `hote.reglage()` fait foi pour tout ce
        # qui doit mordre en séance : un module qui recopie sa politique ici
        # garde celle du jour où le canal s'est ouvert, et durcir un réglage en
        # cours de session ne mordrait plus (§ 6.3).
        self.config = dict(config)
        self.hote = hote

    def rafraichir(self, cle: str) -> Optional[tuple[list, str]]:
        """Champ « choix » dynamique : rend (options, courant)."""
        return None

    def appliquer(self, cle: str, valeur) -> tuple[bool, str]:
        """Le corps appelle à CHAQUE changement en séance.

        Un module qui ne sait pas appliquer à chaud rend (False, motif) — que
        le corps AFFICHE. Sans cette méthode, un champ s'affiche, s'enregistre
        et n'agit pas : l'invariant 2 du § 11.2 en personne.
        """
        return True, ""

    def demarrer(self) -> tuple[bool, str]:
        return True, ""

    def fermer(self) -> None:
        pass

    def etat(self) -> dict:
        return {}


class ServiceMCP(Module):
    """Un service d'outils — § 8.1."""

    @abstractmethod
    def outils(self) -> list[dict]: ...

    def evaluer(self, nom: str, arguments: dict) -> Optional[Exigence]:
        """Facultatif. Un MCP simple garde le risque déclaré ; un MCP qui
        touche au système l'implémente et gagne le droit d'être plus prudent
        que ce que l'utilisateur avait réglé."""
        return None

    @abstractmethod
    def appeler(self, nom: str, arguments: dict) -> Resultat: ...

    def poignees(self) -> dict[str, list[str]]:
        """Les identifiants distribués au modèle, relus après chaque appel."""
        return {}


class ConnecteurIA(Module):
    """Un cerveau — § 7.1.

    Il est un module SYMÉTRIQUE du MCP : il peut agir sur la machine, et ses
    demandes d'autorisation remontent au corps comme celles d'un MCP.
    """

    OUTILS_INTERNES: list[dict] = []      # au format § 3.3, jamais des noms nus

    @abstractmethod
    def capacites_media(self) -> dict: ...

    def limites(self) -> dict:
        return {}

    def garanties(self) -> dict:
        """{"sans_trace": True | False | "impossible"} — § 7.3.

        Un FAIT déclaré, pas une question posée. Si l'absence de trace n'est
        pas garantie, le corps n'appelle pas `declarer_outils()`, DÉTRUIT la
        passerelle et l'exécuteur, et le dit. Ne pas envoyer le catalogue ne
        suffirait pas : une trame trouvée dans une réponse resterait
        exécutable alors que le canal n'a jamais été ouvert.
        """
        return {"sans_trace": "impossible"}

    @abstractmethod
    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]: ...

    @abstractmethod
    def envoyer(self, tour: Tour) -> Iterator[Evenement]: ...

    @abstractmethod
    def repondre_outils(self, resultats: list[tuple[str, Resultat]]
                        ) -> Iterator[Evenement]: ...

    def coller_media(self, genre: str, octets: bytes,
                     nom: str) -> tuple[bool, str]:
        return False, "ce connecteur ne sait pas porter de média"

    def recuperer(self, reference: str, destination: Path) -> Optional[str]:
        return None

    def livrables(self, reponse) -> list[Piece]:
        return []

    def derniere_reponse_riche(self) -> str:
        return ""

    def interrompre_tour(self) -> None:
        """Barge-in — RÉVERSIBLE. `fermer()` ne l'est jamais, et un tour resté
        en file ne doit pas pouvoir l'effacer (§ 7.1)."""

    def reconnecter(self) -> tuple[bool, str]:
        return True, ""

    def risque_interne(self, nom: str, arguments: dict) -> Optional[Exigence]:
        """`evaluer()` des outils du SDK : c'est le connecteur qui sait lire la
        ligne de commande que son SDK s'apprête à passer."""
        return None


__all__ = [
    "TEXTE", "IMAGE", "FICHIER", "GENRES", "AUCUN", "GENRES_ET_AUCUN",
    "GENRE_PERIME",
    "LECTURE", "ECRITURE", "RESEAU", "EXECUTION", "DESTRUCTION", "RISQUES",
    "SANS_BLANC_SEING", "LOCALE", "SORTANTE", "PORTEES",
    "RISQUE_CATALOGUE_DEFAUT", "RISQUE_DEDUIT_DEFAUT",
    "INTERDIT", "DEMANDER", "AUTORISE", "DECISIONS", "DECISIONS_ANCIENNES",
    "decision", "coche", "VRAI", "FAUX",
    "composer", "normaliser_outil", "CLES_META", "CLE_SANS_PORTE",
    "Piece", "Production", "Resultat", "Tour",
    "Parole", "AppelOutil", "Fin", "Evenement",
    "Exigence", "Reponse", "SANS_OUTIL",
    "Hote", "Module", "ServiceMCP", "ConnecteurIA",
]
