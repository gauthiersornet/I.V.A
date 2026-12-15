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
"""Le manifeste — ce qu'on sait d'un module SANS l'exécuter. § 6.2.

C'est le pivot de la Règle 2 : on ne se méfie pas des mods, mais on décide de
les INSTALLER, et cette décision ne vaut que si elle est prise en connaissance
de cause. Un chargeur qui doit importer pour savoir s'il peut importer n'a
aucun moyen de refuser proprement.

D'où : **ce fichier n'importe jamais le module qu'il décrit.** Il lit du JSON,
il valide, il rend un objet inerte. Le registre (`core/registre.py`) décide
ensuite s'il importe.

Trois types :

  • `mcp`         — un service d'outils écrit pour VocalAgent
  • `mcp-externe` — un serveur MCP tiers ADOPTÉ (§ 8.5) : le manifeste est de
                    nous, le serveur ne l'est pas
  • `ai`          — un connecteur

La validation rend **une erreur par clause**, jamais la première rencontrée :
corriger un manifeste en six allers-retours parce que le validateur s'arrête au
premier défaut est ce qui fait qu'on ne le corrige pas.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core import contrats as ct

TYPE_MCP, TYPE_EXTERNE, TYPE_AI = "mcp", "mcp-externe", "ai"
TYPES = (TYPE_MCP, TYPE_EXTERNE, TYPE_AI)

# Un identifiant sert de PRÉFIXE de configuration (`mcp.<id>.config.…`) et de
# préfixe d'outil. Le restreindre n'est pas de la coquetterie : un id portant
# un point ouvrirait un chemin de configuration chez le voisin.
_ID_VALIDE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

# Les types de champ que le corps sait RENDRE. Un schéma qui en déclare un
# autre serait un réglage qui ne s'affiche pas — donc qui ne se règle pas
# (invariant 7).
TYPES_CHAMP = ("texte", "secret", "entier", "decimal", "booleen", "choix",
               "radio", "liste", "chemin", "dossier")

VIF, RECONNEXION, REDEMARRAGE = "vif", "reconnexion", "redemarrage"
REGIMES = (VIF, RECONNEXION, REDEMARRAGE)


def id_valide(ident: Any) -> bool:
    """Le même juge pour tous les identifiants, d'où qu'ils viennent.

    Le registre SYNTHÉTISE un manifeste pour un fichier isolé, à partir du nom
    du fichier — et ce chemin-là ne passait par aucune validation. Un
    `MCP/mon.outil.py` obtenait donc l'identifiant « mon.outil », c'est-à-dire
    exactement ce que `_ID_VALIDE` interdit ailleurs : un préfixe de
    configuration qui descend d'un cran et va écrire chez le voisin.
    """
    return bool(isinstance(ident, str) and _ID_VALIDE.match(ident))


@dataclass(frozen=True)
class Droit:
    """Ce qu'un mod pourra réclamer. Déclaré ⇒ configurable ⇒ auditable."""
    cle: str
    libelle: str
    genre: str = ct.AUCUN          # ce que ce droit fait REMONTER
    # Non déclaré ⇒ le défaut d'omission de NOTRE catalogue (§ 3.3), donc
    # `destruction`. Un défaut à `lecture` ferait de l'oubli le réglage le plus
    # permissif, à l'exact inverse de l'invariant 1.
    risque: str = ct.RISQUE_CATALOGUE_DEFAUT
    # La décision de DÉPART, avant que l'utilisateur n'ait rien réglé.
    # Omise, elle vaut « demander » : l'omission ne s'ouvre jamais toute seule
    # (invariant 5). Un mod peut déclarer plus STRICT — « interdit » pour ce
    # qui exécute — et c'est la seule raison d'être de ce champ : un droit qui
    # lance une commande ne doit pas naître à « demander », il doit naître
    # fermé, quitte à ce que l'utilisateur l'ouvre en connaissance de cause.
    defaut: str = ct.DEMANDER
    aide: str = ""


@dataclass
class Manifeste:
    """Un manifeste LU et VALIDÉ. Inerte : rien ici n'a été importé."""
    id: str
    nom: str
    type: str
    version: str = "0.0.0"
    description: str = ""
    corps_minimum: str = "0"
    dependances: list[str] = field(default_factory=list)
    plateformes: list[str] = field(default_factory=list)
    ressources: list[str] = field(default_factory=list)
    droits: list[Droit] = field(default_factory=list)
    # CE QUE LE MOD SAIT QU'ON NE VERRA PAS DE LUI — § journal.
    # Un angle mort appartient au connecteur, pas au corps : lui seul sait
    # ce que son moteur fait hors de portée du journal. La table qui vivait
    # dans `journal_session` laissait un mod NEUF sans angle mort déclaré,
    # donc un journal muet là où il aurait dû prévenir.
    angles_morts: list[str] = field(default_factory=list)
    # CE QUE LE MOD SAIT FAIRE, ET QUE LE CORPS N'A PAS À DEVINER — § 4.5 de
    # `docs/briefing_envoi_speculatif.md`.
    #
    # « Le corps ne connaît aucun connecteur par son nom. » C'est une règle
    # d'architecture, pas une préférence de style : le jour où Copilot saura
    # interrompre une génération, il le déclarera, et pas une ligne de `core/`
    # ne changera. Un `if id == "copilot"` quelque part dans le corps aurait,
    # lui, survécu à la correction.
    #
    # Un dictionnaire ouvert et non une liste de noms connus : ce qui n'est pas
    # déclaré vaut faux, et un nom inconnu du corps ne fait rien — il attend
    # simplement le code qui le lira.
    capacites: dict = field(default_factory=dict)
    # `mcp-externe` seulement
    commande: list[str] = field(default_factory=list)
    risque_defaut: str = ct.RISQUE_DEDUIT_DEFAUT
    config: list[dict] = field(default_factory=list)
    # Renseigné par le lecteur
    racine: Optional[Path] = None
    erreurs: list[str] = field(default_factory=list)

    # -- ce que le corps en déduit ------------------------------------------
    @property
    def valide(self) -> bool:
        return not self.erreurs

    @property
    def externe(self) -> bool:
        return self.type == TYPE_EXTERNE

    @property
    def espace(self) -> str:
        """Le préfixe de configuration — § 11.1."""
        return "ai" if self.type == TYPE_AI else "mcp"

    def droit(self, cle: str) -> Optional[Droit]:
        return next((d for d in self.droits if d.cle == cle), None)

    def genres_produits(self) -> tuple[str, ...]:
        """Les genres pour lesquels l'onglet affiche une ligne de politique.

        Ils se lisent au MANIFESTE, pas aux `genre_retour` des outils (§ 8.4) :
        deux sources pour la même chose finiraient par diverger, et celle qui
        pilote l'écran doit être celle qu'on peut lire sans exécuter.
        """
        vus = [d.genre for d in self.droits if d.genre in ct.GENRES]
        return tuple(dict.fromkeys(vus))          # dédoublonné, ordre gardé

    def compatible(self, version_corps: str = "0",
                   plateforme: str = "") -> tuple[bool, str]:
        """Peut-on seulement envisager de le charger ?"""
        plateforme = plateforme or sys.platform
        if self.plateformes and plateforme not in self.plateformes:
            return False, (f"prévu pour {', '.join(self.plateformes)}, "
                           f"pas pour {plateforme}")
        if _version(self.corps_minimum) > _version(version_corps):
            return False, (f"exige un corps ≥ {self.corps_minimum} "
                           f"(celui-ci est en {version_corps})")
        return True, ""

    def ligne_de_commande(self, valeurs: dict) -> list[str]:
        """Pour un serveur adopté : la commande, augmentée du paramétrage.

        C'est ce qui rend un serveur tiers PARAMÉTRABLE comme un mod (§ 8.5).
        Chaque champ du schéma porte un `vers` qui le mappe sur un argument du
        serveur externe ; sans ce mappage, le champ s'afficherait et n'agirait
        pas — l'invariant 2 du § 11.2.
        """
        cmd = list(self.commande)
        for champ in self.config:
            vers = champ.get("vers")
            if not vers:
                continue
            v = valeurs.get(champ["cle"], champ.get("defaut"))
            if v is None or v == "":
                continue
            if champ.get("type") == "booleen":
                # `if v:` passait le drapeau pour `"false"`, `"non"` et `"0"` —
                # toute chaîne non vide est vraie en Python. Ce qui se joue
                # ici est un ARGUMENT DE LIGNE DE COMMANDE d'un serveur tiers :
                # `--headless` posé quand l'utilisateur avait écrit « false »
                # est un réglage inversé, et l'inverse — un drapeau protecteur
                # omis — l'est tout autant. Illisible ⇒ la valeur que NOUS
                # avons déclarée au manifeste fait foi, jamais le hasard de la
                # véracité Python.
                coche = ct.coche(v)
                if coche is None:
                    coche = ct.coche(champ.get("defaut")) or False
                if coche:
                    cmd.append(vers)
            else:
                cmd += [vers, str(v)]
        return cmd


# ============================================================================
# Lecture
# ============================================================================
def lire(chemin: Path, *, strict: bool = False) -> Manifeste:
    """Lit un `manifeste.json`. **N'importe rien.**

    Un manifeste illisible n'est pas une absence de manifeste : c'est un
    manifeste qu'on ne comprend pas, et l'invariant 1 impose de retomber sur le
    plus protecteur — donc un `Manifeste` porteur d'erreurs, que le registre
    refusera de charger, et qui SAIT DIRE pourquoi.
    """
    chemin = Path(chemin)
    try:
        # `utf-8-sig` : un manifeste enregistré par le Bloc-notes de Windows
        # porte une marque d'ordre d'octets. C'est de l'UTF-8, et le refuser
        # grisait un mod parfaitement valide en accusant son JSON d'être
        # illisible — un motif que son auteur ne peut pas relier à la cause.
        # `utf-8-sig` lit les deux formes et n'en accepte aucune autre.
        brut = json.loads(chemin.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return _invalide(chemin, "aucun manifeste.json")
    except json.JSONDecodeError as e:
        return _invalide(chemin, f"JSON illisible : {e}")
    except UnicodeDecodeError as e:
        # Un manifeste écrit dans l'encodage local du poste (cp1252 sur
        # Windows) est un cas ORDINAIRE, pas une malveillance. Laisser
        # l'exception filer ferait tomber la DÉCOUVERTE — donc tous les autres
        # mods avec lui — pour un seul dossier mal formé. Invariant 1 : on
        # grise, on dit pourquoi, on continue.
        return _invalide(chemin, f"encodage illisible : le manifeste doit être "
                                 f"écrit en UTF-8 ({e.reason}, octet "
                                 f"{e.object[e.start]:#04x} en position "
                                 f"{e.start})")
    except OSError as e:
        return _invalide(chemin, f"lecture impossible : {e}")
    if not isinstance(brut, dict):
        return _invalide(chemin, "le manifeste doit être un objet {clé: valeur}")
    m = _construire(brut, chemin.parent)
    if strict and m.erreurs:
        raise ValueError(f"{chemin} : " + " ; ".join(m.erreurs))
    return m


def _invalide(chemin: Path, motif: str) -> Manifeste:
    return Manifeste(id="", nom=chemin.parent.name, type="", racine=chemin.parent,
                     erreurs=[motif])


def _construire(brut: dict, racine: Path) -> Manifeste:
    err: list[str] = []

    ident = str(brut.get("id", "")).strip()
    if not ident:
        err.append("« id » manquant")
    elif not _ID_VALIDE.match(ident):
        err.append(f"« id » invalide : {ident!r} — attendu [a-z][a-z0-9_]{{0,31}} "
                   "(il sert de préfixe de configuration et d'outil)")

    type_ = str(brut.get("type", "")).strip()
    if type_ not in TYPES:
        err.append(f"« type » doit valoir {' | '.join(TYPES)}, pas {type_!r}")

    nom = str(brut.get("nom", "") or ident or racine.name)

    capacites = brut.get("capacites") or {}
    if not isinstance(capacites, dict):
        capacites = {}
    droits, e = _droits(brut.get("droits", []))
    err += e

    config, e = _schema(brut.get("config", []), externe=(type_ == TYPE_EXTERNE))
    err += e

    commande = brut.get("commande", [])
    if type_ == TYPE_EXTERNE:
        if not isinstance(commande, list) or not commande or \
                not all(isinstance(x, str) for x in commande):
            err.append("un serveur adopté déclare sa « commande » : "
                       "une liste non vide de chaînes")
            commande = []
    elif commande:
        err.append("« commande » n'a de sens que pour un « mcp-externe »")
        commande = []

    risque_defaut = brut.get("risque_defaut", ct.RISQUE_DEDUIT_DEFAUT)
    if risque_defaut not in ct.RISQUES:
        err.append(f"« risque_defaut » inconnu : {risque_defaut!r}")
        risque_defaut = ct.RISQUE_DEDUIT_DEFAUT

    for cle in ("dependances", "plateformes", "ressources",
            "angles_morts"):
        v = brut.get(cle, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            err.append(f"« {cle} » doit être une liste de chaînes")

    return Manifeste(
        id=ident, nom=nom, type=type_,
        version=str(brut.get("version", "0.0.0")),
        description=str(brut.get("description", "")),
        corps_minimum=str(brut.get("corps_minimum", "0")),
        dependances=_liste(brut.get("dependances")),
        plateformes=_liste(brut.get("plateformes")),
        ressources=_liste(brut.get("ressources")),
        angles_morts=_liste(brut.get("angles_morts")),
        capacites={str(k): bool(v) for k, v in capacites.items()},
        droits=droits, commande=commande, risque_defaut=risque_defaut,
        config=config, racine=racine, erreurs=err)


def _liste(v: Any) -> list[str]:
    return [str(x) for x in v] if isinstance(v, list) else []


def _droits(brut: Any) -> tuple[list[Droit], list[str]]:
    err: list[str] = []
    if not isinstance(brut, list):
        return [], ["« droits » doit être une liste"]
    droits, vues = [], set()
    for i, d in enumerate(brut):
        ou = f"droits[{i}]"
        if not isinstance(d, dict):
            err.append(f"{ou} : doit être un objet")
            continue
        cle = str(d.get("cle", "")).strip()
        if not cle:
            err.append(f"{ou} : « cle » manquante")
            continue
        if "." in cle:
            # Une clé de droit se range à plat sous `<espace>.<id>.droits`.
            # Un point y ouvrirait un sous-arbre : le réglage s'écrirait à un
            # endroit et se relirait à un autre, donc l'utilisateur cocherait
            # une case sans effet — et la même mécanique laisserait un mod
            # nommer une clé qui atterrit hors de sa propre section.
            err.append(f"{ou} : « {cle} » porte un point — une clé de droit "
                       "est plate, sinon elle sort de la section du module")
            continue
        if cle in vues:
            # Deux lignes pour la même clé donneraient deux cases pour un seul
            # réglage, et l'utilisateur en règlerait une en croyant régler
            # l'autre — le défaut que le § 3.5 appelle « deux portes ».
            err.append(f"{ou} : « {cle} » déclarée deux fois")
            continue
        vues.add(cle)
        genre = d.get("genre", ct.AUCUN)
        if genre in ct.GENRE_PERIME:
            err.append(f"{ou} : genre « {genre} » a été retiré, il vaut "
                       f"« {ct.GENRE_PERIME[genre]} » et ne couvre plus la "
                       "même chose (§ 5.1)")
            genre = ct.AUCUN
        elif genre not in ct.GENRES_ET_AUCUN:
            err.append(f"{ou} : genre inconnu {genre!r}")
            genre = ct.AUCUN
        # Un droit du manifeste est une déclaration de NOTRE catalogue : son
        # omission suit le défaut d'omission du § 3.3 — `destruction` — et pas
        # `lecture`. « L'omission vaut refus » (invariant 16.5) : un droit dont
        # personne n'a écrit le risque ne doit pas se retrouver mémorisable et
        # ouvrable d'un clic parce qu'il a été oublié.
        risque = d.get("risque", ct.RISQUE_CATALOGUE_DEFAUT)
        if risque not in ct.RISQUES:
            err.append(f"{ou} : risque inconnu {risque!r}")
            # Illisible ⇒ le plus protecteur, jamais le plus permissif.
            risque = ct.DESTRUCTION
        defaut = d.get("defaut", ct.DEMANDER)
        if defaut not in ct.DECISIONS:
            if "defaut" in d:
                err.append(f"{ou} : défaut inconnu {defaut!r} — attendu "
                           f"{' | '.join(ct.DECISIONS)}")
            defaut = ct.DEMANDER
        if defaut in ct.DECISIONS_OUVERTES and risque in ct.SANS_BLANC_SEING:
            # Un mod NE PEUT PAS s'ouvrir par défaut une porte que sa propre
            # classe de risque dit qu'il faut demander. C'est la Règle 3
            # appliquée aux défauts : un module peut être plus prudent que le
            # corps, jamais moins — pas même au premier démarrage, où personne
            # n'a encore regardé.
            #
            # **SUR CE QUI LAISSE PASSER, pas sur le mot « autorise ».** Le
            # test était une égalité. `prevenir` s'exécute exactement comme
            # `autorise` — il affiche une bulle en plus, il ne demande rien —
            # et un manifeste l'aurait donc posé par défaut sur un droit de
            # classe destructrice, c'est-à-dire la seule chose que cette garde
            # existe pour empêcher.
            err.append(f"{ou} : un droit de risque « {risque} » ne peut pas "
                       f"naître « {defaut} » — il se demande, ou il s'interdit")
            defaut = ct.DEMANDER
        if not d.get("libelle"):
            err.append(f"{ou} : « libelle » manquant — c'est ce que "
                       "l'utilisateur lira dans l'onglet")
        droits.append(Droit(cle=cle, libelle=str(d.get("libelle", cle)),
                            genre=genre, risque=risque, defaut=defaut,
                            aide=str(d.get("aide", ""))))
    return droits, err


def _schema(brut: Any, externe: bool = False) -> tuple[list[dict], list[str]]:
    """Valide un `schema_config()` ou le bloc `config` d'un serveur adopté."""
    err: list[str] = []
    if not isinstance(brut, list):
        return [], ["« config » doit être une liste de champs"]
    champs, vues = [], set()
    for i, c in enumerate(brut):
        ou = f"config[{i}]"
        if not isinstance(c, dict):
            err.append(f"{ou} : doit être un objet")
            continue
        cle = str(c.get("cle", "")).strip()
        if not cle:
            err.append(f"{ou} : « cle » manquante")
            continue
        if cle in vues:
            err.append(f"{ou} : « {cle} » déclarée deux fois")
            continue
        vues.add(cle)
        t = c.get("type", "texte")
        if t not in TYPES_CHAMP:
            err.append(f"{ou} : type inconnu {t!r} — le corps ne saurait pas "
                       f"le rendre (attendus : {', '.join(TYPES_CHAMP)})")
        regime = c.get("regime", REDEMARRAGE)
        if regime not in REGIMES:
            err.append(f"{ou} : régime inconnu {regime!r} — un réglage sans "
                       "régime déclaré promet un effet qu'on ne tient pas")
            regime = REDEMARRAGE
        if t in ("choix", "radio") and not c.get("dynamique") \
                and not c.get("options"):
            err.append(f"{ou} : un « {t} » non dynamique doit offrir des "
                       "options — sinon c'est un réglage qui ne se règle pas")
        if externe and not c.get("vers"):
            err.append(f"{ou} : un champ d'un serveur adopté doit porter "
                       "« vers » (l'argument du serveur qu'il pilote), sinon "
                       "il s'affiche et n'agit pas")
        champ = dict(c)
        champ["type"], champ["regime"] = t, regime
        champs.append(champ)
    return champs, err


def _version(v: str) -> tuple[int, ...]:
    """« 2.10 » > « 2.9 ». Un composant illisible vaut 0."""
    out = []
    for part in str(v).split("."):
        chiffres = "".join(c for c in part if c.isdigit())
        out.append(int(chiffres) if chiffres else 0)
    return tuple(out) + (0,) * (3 - len(out))


__all__ = ["Manifeste", "Droit", "lire", "id_valide",
           "TYPES", "TYPE_MCP", "TYPE_EXTERNE",
           "TYPE_AI", "TYPES_CHAMP", "REGIMES", "VIF", "RECONNEXION",
           "REDEMARRAGE"]
