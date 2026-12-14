#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# Usage libre pour un établissement de santé, pour son propre fonctionnement.
# Toute prestation, intégration ou revente par un tiers requiert une licence
# commerciale : gauthier.sornet@gmail.com
# Bascule automatique sous AGPL-3.0 le 2030-08-24.
# ============================================================================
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

# SECRET N'EST PAS UN GENRE DE PIÈCE, et c'est pour cela qu'il est écrit ici,
# hors de `GENRES`. Une pièce est ce qu'un module fait REMONTER, et tout ce qui
# remonte traverse le sas ; un secret descend en sens inverse — de
# l'utilisateur vers la page — et ne traverse rien. L'ajouter à `GENRES`
# donnerait le droit de fabriquer `Piece(genre="secret", …)`, c'est-à-dire de
# faire entrer un mot de passe dans le circuit même qui l'enverrait au modèle.
#
# Il ne sert que de clé : celle du présentateur (`PRESENTATEURS`) et celle de la
# requête déposée dans `FileOutils`, qui portent l'une et l'autre une chaîne
# libre. La demande de secret emprunte le passage de fil des outils (§ 3.5) —
# le contrat est le même, le fil de travail attend une fenêtre — sans emprunter
# leur vocabulaire.
SECRET = "secret"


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
INTERDIT, DEMANDER, PREVENIR, AUTORISE = ("interdit", "demander", "prevenir",
                                          "autorise")
DECISIONS = (INTERDIT, DEMANDER, PREVENIR, AUTORISE)

# Du plus strict au plus permissif. `composer()` ne fait rien d'autre que
# prendre le minimum sur cette échelle — le reste n'est que le droit d'un
# module à RELEVER, jamais à abaisser.
#
# **`PREVENIR` EST NEUF, et il se place ICI, pas ailleurs.** « Ça se fait, mais
# on me le dit » ne bloque pas — donc c'est plus permissif que `demander` — et
# ne se tait pas — donc c'est plus strict qu'`autorise`. Le placer à un autre
# rang ferait mentir `composer()`, dont c'est le seul travail.
#
# Le rang comptait DÉJÀ trois fois dans le dépôt : ici, dans `porte._RANG`, et
# dans l'ordre de `panneau.DECISIONS`. Trois copies d'une échelle qu'on
# allonge, c'est deux occasions d'oublier — les deux autres lisent maintenant
# celle-ci.
_RANG_DECISION = {INTERDIT: 0, DEMANDER: 1, PREVENIR: 2, AUTORISE: 3}

# CELLES QUI LAISSENT PASSER. La notion existait, écrite en clair `== AUTORISE`
# à chaque endroit qui en avait besoin — et chacun de ces endroits est devenu
# faux le jour où une seconde valeur a laissé passer. On la nomme une fois.
DECISIONS_OUVERTES = (PREVENIR, AUTORISE)

# CE QUE CHAQUE MOT VEUT DIRE, en clair et en un seul endroit.
#
# `capture_mode` porte la leçon dans `config.py` : « les quatre valeurs sont des
# mots de code, et le libellé ne les expliquait pas … un réglage dont on ne
# comprend pas les options se règle une fois au hasard, et l'on n'y revient
# plus ». Les décisions étaient dans ce cas depuis toujours — trois mots nus
# dans une liste déroulante — et en ajouter un quatrième sans les expliquer
# aurait refait la faute en l'aggravant.
DIT_DECISION = {
    INTERDIT: "jamais, et le modèle reçoit un refus",
    DEMANDER: "on te pose la question à chaque fois",
    PREVENIR: "ça se fait, et une bulle te le dit — sans rien attendre de toi",
    AUTORISE: "ça se fait, sans rien afficher",
}

# Anciennes valeurs, tolérées EN LECTURE seulement (§ 11.4). Elles ne sont
# jamais réécrites : la migration les traduit une fois et les oublie.
DECISIONS_ANCIENNES = {"deny": INTERDIT, "ask": DEMANDER, "allow": AUTORISE}


def decision(valeur: Any, defaut: str = DEMANDER, *,
             coche_ancienne: bool = False) -> str:
    """Lit une décision, y compris sous son ancien nom. Illisible ⇒ `defaut`.

    Le défaut n'est pas `AUTORISE` et ne le sera jamais : invariant 1, une
    valeur illisible retombe sur le choix le plus PROTECTEUR.

    **`coche_ancienne` — POUR UN RÉGLAGE QUI ÉTAIT UNE CASE.** Il est éteint
    par défaut, et il doit le rester : lire `true` comme « autorise » PARTOUT
    serait une règle qui ÉLARGIT, et l'invariant 1 ne l'autorise que là où l'on
    sait ce que la case voulait dire.

    Là où on le sait, il faut bien le lire, et la migration ne suffit pas : un
    `config.json` DÉJÀ au format neuf ne repasse pas par elle — le chargeur
    rend la main plus tôt. Sans cette lecture, `presse_ecrire: true` retomberait
    sur le défaut le plus strict, et quelqu'un qui avait ouvert l'écriture au
    presse-papier la verrait se refermer sans un mot, au premier démarrage
    après la mise à jour. Un réglage qu'on perd en silence est pire qu'un
    réglage qu'on refuse : le refus, au moins, se lit.
    """
    if isinstance(valeur, str):
        v = valeur.strip().lower()
        if v in DECISIONS:
            return v
        if v in DECISIONS_ANCIENNES:
            return DECISIONS_ANCIENNES[v]
    if coche_ancienne:
        # `coche` lit AUSSI `"true"` / `"faux"` — c'est-à-dire la forme qu'un
        # fichier retouché à la main porte le plus souvent.
        c = coche(valeur)
        if c is not None:
            return AUTORISE if c else INTERDIT
    return defaut


def rang_decision(d: str) -> int:
    """La place de `d` sur l'échelle. Illisible ⇒ **le plus strict**.

    L'échelle a une seule source, et c'est celle-ci. Elle était recopiée dans
    la porte, où l'ajout de `prevenir` l'aurait laissée à trois valeurs : la
    copie aurait rendu `0` pour la valeur neuve — donc « interdit » — et un
    droit réglé sur « prévenir » se serait mis à refuser en silence, du côté
    protecteur, c'est-à-dire du côté qu'on ne remarque pas tout de suite.
    """
    return _RANG_DECISION.get(d, _RANG_DECISION[INTERDIT])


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
    # D'OÙ ELLE VIENT — la PROVENANCE, et rien d'autre.
    #
    # Vocabulaire LIBRE : « presse », « capture », « depot », « courriel »,
    # « navigateur ». Elle sert au préambule que le modèle lit — « [capture] » —
    # et à ce qu'on relit dans le journal. Le producteur la nomme comme il veut ;
    # personne n'en décide rien.
    #
    # **CE N'EST PAS UNE LIGNE DE LA GRILLE DE CONFIDENTIALITÉ.** Celle-ci a son
    # propre vocabulaire, FERMÉ (`porte/validation.ORIGINES`), et elle se lit
    # chez la porte à partir du méta que l'OUTIL déclare — jamais à partir d'une
    # pièce. Les deux se ressemblent assez pour qu'on les confonde : « capture »
    # et « presse » sont des mots des deux vocabulaires, si bien que les cas
    # ordinaires marchent par coïncidence et que la confusion ne se voit pas.
    #
    # Elle a coûté un diagnostic entier. Le sas transportait cette provenance
    # jusqu'à une question, dans un champ nommé `origine` et commenté « pour la
    # grille » — que la grille n'a jamais lu. En suivant ce câblage j'ai conclu
    # qu'un réglage de l'utilisateur ne s'appliquait pas, et proposé d'élargir
    # ce qui quitte le poste pour réparer une panne qui n'existait pas.
    origine: str = ""
    identifiant: str = ""
    preambule: str = ""
    # CE QU'ELLE REMPLACE — un INSTANTANÉ, pas un ajout.
    #
    # Certaines pièces décrivent un ÉTAT plutôt qu'un événement : une capture
    # de l'écran 1 dit à quoi ressemble l'écran 1 maintenant. En reprendre une
    # ne s'ajoute pas à la précédente, elle la périme — et les empiler envoie
    # au modèle deux images du même écran dont l'une est fausse, en lui
    # laissant deviner laquelle.
    #
    # C'est le PRODUCTEUR qui déclare la clé, parce qu'il est le seul à savoir
    # ce qui, chez lui, se remplace : « écran 1 » se remplace, un fichier
    # déposé non, et un presse-papier en mode `cumul` non plus — accumuler EST
    # ce que ce mode promet. La file, elle, ne devine rien.
    #
    # Vide = la pièce s'ajoute, comme avant.
    remplace: str = ""
    # ELLE A DÉJÀ TRAVERSÉ LE SAS. Une capture le traverse DEUX FOIS sur le
    # chemin normal : une première chez `Hote.capturer_ecran`, pour que le
    # module ne voie jamais l'image brute ; une seconde chez l'orchestrateur,
    # qui filtre toute pièce d'un résultat d'outil. Les deux passages ont leur
    # raison — et sous une politique qui DEMANDE, ils font deux questions pour
    # une seule image. Relevé en séance : « la demande d'une capture avec un
    # écran requiert deux notifications d'embarquement ».
    #
    # Ce drapeau n'affaiblit rien : il dit qu'une décision a DÉJÀ été prise sur
    # cette pièce-là, par le même sas et la même politique. Redemander ne
    # protégerait personne — cela userait seulement la patience de celui qui
    # répond, jusqu'à ce qu'il réponde sans lire.
    filtree: bool = False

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

    **IL A LONGTEMPS ÉTÉ VIDE, ET PERSONNE NE POUVAIT LE VOIR.** Les trois
    connecteurs le lisaient et savaient le placer, l'orchestrateur l'acceptait
    en paramètre — et le seul site qui construise un `Tour` ne le passait
    jamais. Aucun réglage ne le remplissait non plus. Un point d'extension
    COMPLET et inutilisé, c'est-à-dire le genre de câblage qu'on croit vivant
    en le lisant : rien ne levait, rien ne manquait, et le modèle recevait
    simplement une consigne de moins.

    Il faut DEUX gestes pour qu'il serve, et n'en faire qu'un ne produit rien
    en silence : le réglage (`core.consigne_systeme`) et son passage à
    l'orchestrateur. Les deux sont posés, et le banc éprouve les deux bouts.

    Elle S'AJOUTE à la consigne du connecteur, elle ne la remplace pas : chaque
    cerveau garde ce qu'il sait de lui-même — « ta réponse sera prononcée » —
    et le corps ajoute ce qui ne dépend d'aucun modèle. Vide, rien n'est ajouté.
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


# ============================================================================
# POURQUOI UN FLUX S'ARRÊTE — le CODE, pas la phrase
# ============================================================================
# `Fin` ne portait qu'un `motif` en français. Il se lit à l'écran, et c'est sa
# raison d'être — mais le corps, lui, doit DÉCIDER : réessayer, se
# réauthentifier, renoncer, prévenir. Décider en cherchant des mots dans une
# phrase, c'est router sur du texte : la phrase s'améliore un jour, et la
# décision change sans que personne l'ait voulu.
#
# Le code est un FAIT ; ce qu'on en fait est une POLITIQUE. Les deux ne vivent
# pas au même endroit, et c'est pourquoi il n'y a pas de drapeau
# « réessayable » ici : le connecteur constate, le corps décide.
CODE_VIDE = "vide"                 # le modèle n'a RIEN produit
CODE_TRONQUE = "tronque"           # arrêté sur la limite de jetons
CODE_CONTEXTE = "contexte_plein"   # la fenêtre de contexte est dépassée
CODE_COUPE = "coupe"               # ⏹ ou barge-in
CODE_RESEAU = "reseau"             # transport, service injoignable
CODE_AUTH = "auth"                 # identité refusée ou expirée
CODE_PROTOCOLE = "protocole"       # la réponse n'était pas lisible
CODES_FIN = (CODE_VIDE, CODE_TRONQUE, CODE_CONTEXTE, CODE_COUPE, CODE_RESEAU,
             CODE_AUTH, CODE_PROTOCOLE)


@dataclass(frozen=True)
class Fin:
    """La fin d'un flux. `motif` est pour l'humain, `code` pour la décision.

    **UN FLUX VIDE N'EST PAS UN SUCCÈS SILENCIEUX.** C'est la leçon la plus
    coûteuse de ce fichier : un tour où le modèle n'a rien produit rendait la
    main comme un tour ordinaire, et l'on cherchait pendant des jours pourquoi
    « il ne répond pas » — alors que le connecteur, lui, savait très bien qu'il
    n'avait rien reçu. Nommer le cas est la moitié du remède.

    `code` vide signifie « fin ordinaire » : le modèle a fini de parler.
    """
    motif: str = ""
    code: str = ""

    @property
    def vide(self) -> bool:
        return self.code == CODE_VIDE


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
    | prévenir     | rien                 | prévenir — ça passe, et ça se dit |
    | prévenir     | accord_humain=True   | demander — le module a relevé   |
    | prévenir     | refus="…"            | refusé, et le motif part au LLM |
    | autorisé     | accord_humain=True   | demander — le module a relevé   |
    | autorisé     | refus="…"            | refusé, et le motif part au LLM |
    | autorisé     | rien                 | autorisé                        |

    **`accord_humain` relève depuis `prévenir` AUSSI**, et c'est le piège de
    cette ligne : elle éprouvait `d == AUTORISE`. Une valeur neuve plus haute
    que `demander` serait passée à côté — un module qui exige l'accord d'un
    humain se serait vu répondre « prévenir », c'est-à-dire exécuté avec une
    bulle, sur un droit dont il venait de dire qu'il ne s'exécute pas sans
    accord. La condition porte donc sur ce qui LAISSE PASSER, pas sur une
    valeur nommée.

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
    if exigence and exigence.accord_humain and d in DECISIONS_OUVERTES:
        return DEMANDER, memorisable, ""
    return d, memorisable, ""


_RANG_RISQUE = {LECTURE: 0, ECRITURE: 1, RESEAU: 2, EXECUTION: 3, DESTRUCTION: 4}


def _rang_risque(r: str) -> int:
    """Un risque illisible vaut le plus grave — invariant 1."""
    return _RANG_RISQUE.get(r, _RANG_RISQUE[DESTRUCTION])


def a_effet(risque: Optional[str]) -> bool:
    """Cet outil-là FAIT-il quelque chose au monde ? § 6.2 point 8.

    Une lecture se rejoue ; une écriture, un envoi, une frappe au clavier, non.
    La distinction décide s'il est encore temps d'interrompre la génération
    quand on jette la lecture : abandonner une frappe à moitié faite serait
    pire que la laisser aller jusqu'au bout.

    Un risque illisible vaut un effet, comme partout (invariant 1) : on attend
    plutôt que de couper au milieu de quelque chose qu'on ne sait pas nommer.
    """
    return str(risque or "") != LECTURE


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

# ============================================================================
# LE FORMAT STANDARD DU CATALOGUE — ce que le corps publie, § 3.3
# ============================================================================
# **Le corps publie les outils dans UN format ; chaque cerveau le retranscrit
# pour son modèle.** C'est la frontière, et elle passe ici.
#
# Ce qui appartient au corps : le nom, la description, les méta de risque, et
# le schéma des arguments en JSON Schema. Ce qui appartient à un connecteur :
# la façon dont il présente tout cela à SON modèle — une consigne textuelle et
# des marques pour une console web, une grammaire pour llama.cpp, l'appel natif
# pour un SDK qui en a un. Ces trois-là n'ont pas le même niveau de contrôle et
# ne convergeront pas : les faire partager une implémentation les contraindrait
# tous au plus faible des trois.
#
# `schema_json` est donc la SEULE pièce de traduction qui reste au corps —
# parce qu'elle ne parle d'aucun modèle : elle met la forme courte des mods
# dans la forme que tout le monde lit.

# Les types de la forme courte, en français, vers ceux de JSON Schema.
_TYPES_JSON = {"chaine": "string", "texte": "string", "entier": "integer",
               "decimal": "number", "booleen": "boolean", "liste": "array",
               "objet": "object"}


def schema_json(schema: Optional[dict]) -> dict:
    """Un schéma d'arguments, TOUJOURS en JSON Schema — quelle qu'en soit la forme.

    **Deux formes coexistaient, et personne ne les faisait se rencontrer.** Les
    mods déclarent `{"texte": {"type": "chaine", "description": "…"}}` — la
    forme courte, lisible, celle qu'on écrit à la main. Le catalogue, lui,
    lisait `schema["properties"]` et `schema["required"]` : sur la forme courte
    il ne trouvait rien, et tous les outils partaient au modèle avec des
    PARENTHÈSES VIDES — `saisir()`, `ecran_voir()`, `touches()`.

    Le modèle ne pouvait donc pas savoir qu'il faut écrire « texte », et il
    écrivait « text », « contenu », « content ». Le mod répondait « aucun texte
    à écrire » — un refus qui ne dit PAS que le nom de l'argument était faux.
    Le modèle rejouait, le piétinement finissait par couper, et l'utilisateur
    voyait un assistant qui ne fait jamais rien.

    On convertit ici, une fois, plutôt que d'imposer la forme longue à chaque
    mod : ce qu'un mod déclare doit rester ce qu'un humain écrit sans effort.
    """
    s = dict(schema or {})
    if not s:
        return {}
    if "properties" in s or "required" in s:
        return s                      # déjà en JSON Schema
    props, requis = {}, []
    for cle, spec in s.items():
        spec = spec if isinstance(spec, dict) else {}
        props[cle] = {"type": _TYPES_JSON.get(str(spec.get("type", "")),
                                              "string"),
                      "description": str(spec.get("description", ""))}
        # SANS `facultatif`, un argument est REQUIS. C'est le sens de la forme
        # courte : on n'écrit un argument que si l'outil en a besoin.
        if not spec.get("facultatif"):
            requis.append(cle)
    return {"type": "object", "properties": props, "required": requis}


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

    # -- la passerelle du § 3.6 ---------------------------------------------
    # Concrète, et non abstraite : une façade écrite avant elle — un banc, un
    # double — resterait valide et refuserait, ce qui est le bon défaut. La
    # rendre abstraite ferait tomber ces façades au chargement, c'est-à-dire
    # punir le corps de l'arrivée d'un connecteur.
    def autoriser_interne(self, outil: dict, arguments: Optional[dict] = None,
                          exigence: Optional["Exigence"] = None
                          ) -> tuple[bool, str]:
        """Ce qu'un CONNECTEUR branche sur le rappel de permission de son SDK.

        Le cas structurant du § 3.6 : le SDK Claude a ses propres outils —
        `Read`, `Bash`, `WebFetch` — que le corps n'a pas déclarés et
        qu'aucun MCP ne fournit. **Le connecteur ne tranche pas : il fait
        suivre.** `outil` porte les méta du § 3.3, prises dans ses
        `OUTILS_INTERNES` ; `exigence` est ce que son `risque_interne()` a dit
        de CET appel-ci. Le corps applique ensuite la MÊME porte que pour un
        MCP : mêmes droits réglés, même dialogue, même journal, même canal
        vocal, même « Toujours ».

        Rend `(accordé, motif)`. Le motif part au SDK — un outil refusé
        répond quand même (invariant 4), sinon le modèle enchaîne en supposant
        que l'appel a eu lieu.

        **Le défaut REFUSE** (invariant 1). Un corps qui ne sait pas relayer
        n'est pas un corps qui accorde : la seule autre issue serait de
        laisser un SDK s'exécuter hors de toute politique.
        """
        return False, ("le corps ne sait pas relayer les demandes d'un SDK — "
                       "l'outil interne est refusé")

    # -- réclamer la parole --------------------------------------------------
    # Concrète elle aussi, et pour la même raison : une façade écrite avant
    # elle refuse, ce qui est le bon défaut.
    def sonner(self, motif: str, texte: str, *, cle: str = "",
               apercu: str = "", delai: Optional[float] = None) -> bool:
        """**Demander un TOUR**, quand personne n'a rien demandé.

        À ne pas confondre avec `demander_autorisation()`, qui pose une
        question PENDANT un tour qu'on a déjà. Ici le module n'a pas la parole
        et la réclame : un travail de fond s'est terminé, un courriel important
        est arrivé, un sous-agent a rendu sa copie.

        `motif` est pour l'HUMAIN — ce que l'écran affiche et ce que la porte
        montre. `texte` est pour le MODÈLE : ce qu'on lui remettra pour ouvrir
        le tour, et il doit dire clairement que ce n'est pas l'utilisateur qui
        parle. `cle` dédoublonne : un même événement signalé deux fois ne doit
        sonner qu'une.

        Rend `True` seulement si la sonnerie est ACCEPTÉE ET MISE EN FILE. Un
        `True` ne promet pas que le tour aura lieu tout de suite : le corps
        décroche quand il est libre, et l'utilisateur garde la priorité.

        Le droit `prendre_la_parole` doit figurer au manifeste du module
        (§ 3.2), sinon refus et journal — comme pour n'importe quel droit.
        """
        return False

    @abstractmethod
    def arbitrer(self, titre: str, message: str, options: Sequence[str],
                 type: str = "ok", disposition: str = "auto",
                 autre: bool = False, defaut=None,
                 delai: Optional[float] = None): ...

    @abstractmethod
    def confidentialiser(self, genre: str, contenu): ...

    @abstractmethod
    def secret(self, cle: str, motif: str = "") -> Optional[str]: ...

    # LE SORT D'UN SECRET SE DIT, et c'est le module qui le sait. Le corps
    # fournit une valeur — du coffre, ou tapée — et n'a aucun moyen de savoir
    # si elle a marché : c'est la page de connexion qui répond, et elle répond
    # au module. Sans ces deux retours, une entrée périmée du coffre était
    # resservie après chaque refus, et une saisie était proposée au rangement
    # avant d'avoir été essayée — un mot de passe faux pouvait entrer au
    # coffre. Concrètes et vides : un module qui ne les appelle pas garde le
    # comportement d'avant (proposition au rangement dès la saisie).
    def secret_refuse(self, cle: str) -> None:
        """La valeur fournie pour ce secret vient d'être REFUSÉE. Le corps ne
        la resservira pas du coffre, et redemandera."""

    def secret_valide(self, cle: str) -> None:
        """La valeur fournie pour ce secret a MARCHÉ. Si elle a été tapée, le
        corps peut maintenant proposer de la ranger — pas avant."""

    # Distincte de `secret` À DESSEIN : celle-ci s'affiche, se pré-remplit avec
    # ce qu'on sait déjà, et l'appelant la retient par `maj_parametre`. Les
    # fondre en une seule ferait soit un mot de passe visible, soit une adresse
    # de connexion redemandée à chaque démarrage.
    @abstractmethod
    def demander_texte(self, cle: str, motif: str = "",
                       defaut: str = "") -> Optional[str]: ...

    # ANNONCER N'EST PAS DEMANDER. `arbitrer` bloque le fil qui appelle
    # jusqu'à la réponse ; il y a des choses qu'il faut MONTRER sans rien
    # attendre, et sans cesser ce qu'on faisait. Le nombre de la double
    # authentification en est l'exemple : il vaut une minute, il n'appelle
    # aucune décision, et le fil qui l'affiche doit continuer à surveiller la
    # page pendant que l'utilisateur regarde son téléphone.
    @abstractmethod
    def annoncer(self, titre: str, message: str = "",
                 delai: Optional[float] = None, cle: str = "") -> None: ...

    # RETIRER CE QUI A CESSÉ D'ÊTRE VRAI. Concrète — même raison que `sonner`
    # et `coffre` : une façade écrite avant elle reste valide et ne retire
    # rien, ce qui est le bon défaut.
    #
    # Une annonce n'attend pas de réponse : rien ne la ferme quand son objet
    # disparaît. Le nombre de la double authentification vaut une minute, et la
    # bulle restait après l'approbation, réclamant un geste déjà fait.
    def retirer_annonce(self, cle: str) -> None:
        """Ferme l'annonce portant cette clé, si elle est encore à l'écran."""

    # « LA SESSION VIT-ELLE ENCORE ? » — distinct d'`interrompu()`, et il a
    # fallu une séance perdue pour le voir. `interrompu()` rend le drapeau
    # d'INTERRUPTION, qui est unique dans l'application et que le barge-in lève
    # aussi bien que le ⏹ : un module qui y renonce abandonne sur une coupure
    # de TOUR un travail qui n'appartient à aucun tour. Le connecteur Copilot
    # abandonnait ainsi sa connexion Microsoft en pleine double
    # authentification, et toute la séance tombait avec elle.
    #
    # Un travail de fond — ouvrir une console, franchir une authentification —
    # ne s'arrête que si la SESSION meurt. C'est une question différente, elle
    # a donc sa méthode.
    @abstractmethod
    def session_vivante(self) -> bool: ...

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

    # -- le coffre, comme l'écran et le presse-papier : une RESSOURCE du corps
    #
    # Concrète, et non abstraite, pour la même raison que `sonner` et
    # `autoriser_interne` : une façade écrite avant elle — un banc, une
    # doublure — reste valide et rend `None`, ce qui est le bon défaut. La
    # rendre abstraite ferait tomber ces façades au chargement, c'est-à-dire
    # punir tout le monde de l'arrivée d'une capacité.
    #
    # **LE MOD NE CONNAÎT NI LE CHEMIN NI LE MAÎTRE.** Il reçoit un coffre déjà
    # ouvert, ou rien. C'est ce qui empêche un mod de désigner un autre fichier
    # que celui que l'utilisateur a réglé, et c'est aussi ce qui fait que le
    # mot de passe maître n'est demandé qu'une fois pour toute l'application
    # plutôt qu'une fois par mod.
    def coffre(self):
        """Le coffre du corps, OUVERT. `None` si aucun, ou si l'utilisateur
        n'a pas voulu l'ouvrir — et `None` n'est pas une panne : c'est une
        réponse (invariant 9)."""
        return None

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

        **Un motif qui contient « 🔄 » dit qu'une DISCUSSION NEUVE suffit** —
        pas un rebranchement : le corps propose alors 🔄 tout de suite, avec
        ce motif sous les yeux. C'est le cas d'un assistant Copilot changé en
        séance.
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

    ========================================================================
    LE CONTRAT D'ORDRE — ce sur quoi le corps a le droit de compter
    ========================================================================

    **Déclarer des méthodes ne suffit pas.** Une signature dit ce qu'on peut
    appeler ; elle ne dit pas dans quel ordre les choses arrivent, ni ce qui
    est promis quand rien n'arrive. Un connecteur neuf écrit contre les
    signatures seules est juste par accident.

    Ce qui suit a été RELEVÉ sur les trois connecteurs, puis attaqué : chaque
    règle « évidente » a été mise en défaut par au moins l'un des trois. Ce
    qu'on lit ici est ce qui a SURVÉCU — plus faible que l'évidence, et vrai.

    ---- ① LA FORME DU FLUX ------------------------------------------------

    `envoyer()` et `repondre_outils()` rendent la même forme :

        Parole*  AppelOutil*  Fin?

    Aucune `Parole` après un `AppelOutil`. Les appels sortent en UNE salve.
    **Rien n'est jamais émis après un `Fin`**, et il y en a au plus un : le
    corps peut donc s'arrêter au premier sans rien perdre, et il le fait.

    ---- ② MAIS LA `Fin` N'EST PAS PROMISE ---------------------------------

    **C'est le piège principal, et il est mesuré sur deux connecteurs.** Un
    flux peut se clore SANS `Fin`, de deux façons : en LEVANT, ou — pire — en
    NE SE TERMINANT PAS. Un consommateur qui attend la `Fin` pour conclure
    attend parfois pour toujours.

    Le corps ne compte donc pas dessus : il traite l'épuisement du flux comme
    une fin, et l'absence de `Fin` comme un motif inconnu plutôt que comme un
    succès.

    ---- ③ LE `code` EST OFFERT, JAMAIS DÛ ---------------------------------

    Quand un `Fin` porte un `code`, il appartient à `CODES_FIN` — jamais une
    chaîne libre. **L'implication inverse est fausse** : un `code` vide ne
    prouve PAS une fin ordinaire. Aujourd'hui, seule une partie des échecs est
    codée ; les autres sortent avec `code=""` et sont indiscernables d'une
    réponse terminée. Un connecteur neuf ne doit rien déduire d'un code absent.

    ---- ④ LES ARGUMENTS SONT UN DICT NEUF ---------------------------------

    `AppelOutil.arguments` est TOUJOURS un `dict` : jamais `None`, jamais une
    chaîne JSON, jamais partagé avec l'état interne du connecteur. La lecture
    du format, sa validation et la COPIE appartiennent au connecteur — le corps
    ne parse rien, et peut garder ce dict sans craindre qu'il bouge.

    ---- ⑤ L'IDENTIFIANT APPARTIENT AU CONNECTEUR --------------------------

    `AppelOutil.id` sort d'un compteur du connecteur, jamais du texte du
    modèle — qui écrit volontiers le même pour toute une salve, et l'on rendrait
    trois résultats à la même question. Le champ `id` d'une trame s'ignore
    comme tout champ inconnu.

    Ce que le corps exige en retour : deux appels ENCORE EN VOL ne portent
    jamais le même id. Il ne demande pas qu'ils soient consécutifs, ni qu'ils
    ne se répètent jamais d'un tour à l'autre.

    ---- ⑥ UN APPEL NE SORT QUE COMPLET -----------------------------------

    Un `AppelOutil` n'est rendu que si la charge qui le porte se lit EN ENTIER.
    Une zone ouverte et non refermée n'est pas un appel : la moitié d'une
    intention n'est pas une intention, et l'on ne rattrape ni une frappe partie
    ni un courriel envoyé.

    ---- ⑦ CE QUE LE CORPS DOIT FAIRE, LUI --------------------------------

    • `declarer_outils()` AVANT `envoyer()`. Techniquement rien ne lève ; mais
      un connecteur qui n'a pas reçu le catalogue n'appellera aucun outil, et
      le tour ressemblera à une conversation. Si la déclaration échoue, le
      corps DÉSARME la passerelle — voir `garanties()`.
    • CONSOMMER ce qu'on appelle. Selon le connecteur, la requête peut être
      DÉJÀ partie au moment où l'appel rend la main : chez celui qui délègue à
      un SDK vivant, la session s'ouvre et le message part avant que
      l'itérateur n'existe. Appeler sans itérer n'est donc pas neutre.
    • Un appel = UNE tentative du message de l'utilisateur. Un connecteur peut
      faire plusieurs aller-retours internes (corriger une trame illisible,
      alterner prose libre et trame contrainte) : ce n'est pas un rejeu, et le
      corps n'a pas à les compter.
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

    def rejouable_a_vide(self) -> bool:
        """Peut-on REJOUER le même tour quand le flux est resté vide ?

        Concrète, et le défaut est NON : un connecteur qui ne se prononce pas
        ne doit pas se voir rejouer dans son dos.

        La réponse dépend du transport, et lui seul la connaît. Chez un cerveau
        local, rejouer ne coûte qu'une génération et rien n'est parti nulle
        part. Chez une console web, le message est DÉJÀ dans la conversation :
        le rejouer le retaperait, et l'utilisateur verrait sa question posée
        deux fois — au mieux une réponse en double, au pire deux salves
        d'outils pour une seule demande.
        """
        return False

    def interrompre_tour(self) -> None:
        """Barge-in — RÉVERSIBLE. `fermer()` ne l'est jamais, et un tour resté
        en file ne doit pas pouvoir l'effacer (§ 7.1)."""

    def reconnecter(self) -> tuple[bool, str]:
        return True, ""

    def nouvelle_discussion(self) -> tuple[bool, str]:
        """Repart d'une conversation VIDE, sans tout redémarrer — § 7.1.

        Le geste de la dernière chance : quand un échange s'est embrouillé au
        point qu'on n'en tire plus rien, on remet le fil à zéro SANS recharger
        les moteurs de voix, sans refermer le navigateur, et sans repayer une
        authentification. Ce qui doit repartir, c'est la conversation — pas la
        session.

        **CE N'EST PAS UNE EXCUSE POUR NE PAS ÊTRE RÉSILIENT.** Un connecteur
        qui compte dessus pour se sortir d'un incident ordinaire fait payer à
        l'utilisateur, en contexte perdu, ce qu'il aurait dû réparer tout seul.
        Le bouton existe pour ce qui n'est pas rattrapable ; tout ce qui l'est
        se rattrape sans lui.

        Le défaut retombe sur `reconnecter()` : plus brutal — il referme et
        rouvre — mais il rend bien une conversation vide, ce qui est la
        promesse. Un connecteur qui sait faire mieux le fait.
        """
        return self.reconnecter()

    def risque_interne(self, nom: str, arguments: dict) -> Optional[Exigence]:
        """`evaluer()` des outils du SDK : c'est le connecteur qui sait lire la
        ligne de commande que son SDK s'apprête à passer."""
        return None


__all__ = [
    "TEXTE", "IMAGE", "FICHIER", "GENRES", "AUCUN", "GENRES_ET_AUCUN",
    "GENRE_PERIME", "SECRET",
    "LECTURE", "ECRITURE", "RESEAU", "EXECUTION", "DESTRUCTION", "RISQUES",
    "SANS_BLANC_SEING", "LOCALE", "SORTANTE", "PORTEES",
    "RISQUE_CATALOGUE_DEFAUT", "RISQUE_DEDUIT_DEFAUT",
    "INTERDIT", "DEMANDER", "PREVENIR", "AUTORISE", "DECISIONS",
    "DECISIONS_OUVERTES", "DIT_DECISION", "rang_decision",
    "DECISIONS_ANCIENNES",
    "decision", "coche", "VRAI", "FAUX",
    "composer", "normaliser_outil", "CLES_META", "CLE_SANS_PORTE",
    "Piece", "Production", "Resultat", "Tour",
    "Parole", "AppelOutil", "Fin", "Evenement",
    "Exigence", "Reponse", "SANS_OUTIL",
    "Hote", "Module", "ServiceMCP", "ConnecteurIA",
]
