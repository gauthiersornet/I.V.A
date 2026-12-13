#!/usr/bin/env python3
"""Qui valide, et comment — la grille du § 9.

Elle existait dans le code et n'était écrite nulle part. Un mécanisme de sûreté
qui ne vit que dans un fichier qu'on déplace se perd au premier déménagement :
c'est ce qui a rendu la validation vocale inatteignable pendant des semaines.

**Deux axes** — le demandeur (le modèle réclame, ou l'application propose) et
l'origine de ce qui est en jeu. **Quatre modes**, et deux d'entre eux ne sont
pas sur le même plan :

    auto         la politique décide, sans question
    auto_vocal   la politique décide, ET on peut valider à la voix
    ecran        question à l'écran, toujours
    vocal        question à la voix, repli sur l'écran

> « La politique décide » et « à la voix » sont **orthogonaux**. Les confondre
> a produit un réglage qu'on croyait comprendre et qui faisait autre chose,
> d'où `auto_vocal`.

Et une règle qui n'a pas de symétrique : **le fail-safe est ASYMÉTRIQUE.** Une
valeur illisible retombe sur `ecran`, jamais sur `auto`. On demande, quitte à
agacer — l'inverse laisse passer en silence.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

logger = logging.getLogger("core.porte.validation")

AUTO, AUTO_VOCAL, ECRAN, VOCAL = "auto", "auto_vocal", "ecran", "vocal"
MODES = (AUTO, AUTO_VOCAL, ECRAN, VOCAL)

LLM, APPLICATION = "llm", "auto"
DEMANDEURS = (LLM, APPLICATION)

CAPTURE, PRESSE, NAVIGATION, FRAPPE, FICHIERS, COMMANDE, AGENT = (
    "capture", "presse", "navigation", "frappe", "fichiers", "commande",
    "agent")
ORIGINES = (CAPTURE, PRESSE, NAVIGATION, FRAPPE, FICHIERS, COMMANDE, AGENT)

# Invariant 7 : ce qui n'est pas offert ne se règle pas. L'application ne
# propose d'elle-même que ces deux origines-là ; afficher les cinq autres pour
# elle serait offrir cinq réglages qui ne peuvent pas se déclencher.
ORIGINES_PAR_DEMANDEUR: dict[str, tuple[str, ...]] = {
    LLM: ORIGINES,
    APPLICATION: (CAPTURE, PRESSE),
}

# Défauts. `capture` vaut `ecran` pour les DEUX demandeurs : une capture sort
# une image du poste, on la regarde avant.
DEFAUTS: dict[str, dict[str, str]] = {
    LLM: {o: (ECRAN if o == CAPTURE else AUTO) for o in ORIGINES},
    APPLICATION: {CAPTURE: ECRAN, PRESSE: AUTO},
}

# Du GENRE de la donnée vers l'ORIGINE de la question — § 9.5. Le pont doit
# être explicite : laissé implicite, il s'est fait tout seul et mal, en
# projetant les trois genres du presse-papier sur une SEULE origine.
ORIGINE_PAR_SOURCE: dict[str, str] = {
    "presse": PRESSE,
    "veilleur": PRESSE,
    "capture": CAPTURE,
    "ecran": CAPTURE,
    "depot": FICHIERS,
    "fichier": FICHIERS,
    "livrable": FICHIERS,
    "navigation": NAVIGATION,
    "navigateur": NAVIGATION,
    "frappe": FRAPPE,
    "clavier": FRAPPE,
    "commande": COMMANDE,
}

# N tours et délai D, fixés ICI et cités partout ailleurs. Trois tours, donc
# DEUX relances : la docstring de l'archive disait « une fois » et le code en
# faisait deux, ce qui est exactement le genre de chiffre qu'on ne peut pas
# laisser vivre à deux endroits.
TOURS = 3
RELANCES = TOURS - 1
DELAI_REPONSE_S = 12.0


def origine_de(source: str) -> str:
    """L'origine d'une source. Inconnue ⇒ `agent`, la plus surveillée."""
    return ORIGINE_PAR_SOURCE.get(str(source).lower(), AGENT)


def offerte(demandeur: str, origine: str) -> bool:
    """Ce couple se règle-t-il seulement ? (invariant 7)"""
    return origine in ORIGINES_PAR_DEMANDEUR.get(demandeur, ())


def mode_pour(validations: Any, demandeur: str, origine: str) -> str:
    """Le mode réglé pour ce couple. **Illisible ⇒ `ecran`, jamais `auto`.**

    `validations` est la table `core.validations`. La forme ancienne, plate
    (`{origine: mode}` sans le niveau du demandeur), reste LUE — la migration
    la traduit une fois, mais un fichier retouché à la main peut encore la
    porter, et la refuser ferait retomber sur les défauts sans le dire.
    """
    if demandeur not in DEMANDEURS:
        logger.info("🔒 demandeur inconnu « %s » → écran", demandeur)
        return ECRAN
    if not offerte(demandeur, origine):
        # Le couple n'existe pas : il n'y a rien à lire, et le défaut du
        # demandeur s'applique. Ce n'est pas un défaut de configuration.
        return DEFAUTS.get(demandeur, {}).get(origine, ECRAN)

    defaut = DEFAUTS[demandeur].get(origine, ECRAN)
    if not isinstance(validations, Mapping):
        if validations not in (None, {}, ""):
            logger.warning("🔒 table de validation illisible → écran")
            return ECRAN
        return defaut

    table = validations.get(demandeur)
    if table is None and origine in validations:
        # Forme ANCIENNE, plate : `{origine: mode}`. On la lit, on ne l'écrit
        # jamais.
        table = validations
    if not isinstance(table, Mapping):
        if table is not None:
            logger.warning("🔒 %s : table illisible → écran", demandeur)
            return ECRAN
        return defaut

    valeur = table.get(origine)
    if valeur is None:
        return defaut
    if valeur in MODES:
        return valeur
    logger.warning("🔒 %s/%s : mode illisible « %s » → écran",
                   demandeur, origine, valeur)
    return ECRAN


def canal(mode: str, *, autorite: bool = False, peut_parler: bool = False,
          micro_vivant: bool = False) -> tuple[str, str]:
    """Le canal effectif, et le motif d'un repli. § 9.4.

    Le canal vocal ne s'ouvre pas parce qu'une case est cochée : **trois**
    conditions, toutes nécessaires. Sur un poste où la synthèse est muette, une
    porte qui ne vérifierait que le réglage poserait une question que personne
    n'entend, puis attendrait son délai — panne invisible et lente.
    """
    from core.porte.questions import ECRAN as CANAL_ECRAN, VOCAL as CANAL_VOCAL

    if mode not in (VOCAL, AUTO_VOCAL):
        return CANAL_ECRAN, ""
    if not autorite:
        return CANAL_ECRAN, ("aucune voix n'a été désignée autorité — "
                             "la question part à l'écran")
    if not peut_parler:
        return CANAL_ECRAN, ("la synthèse ne peut pas prononcer la question — "
                             "elle part à l'écran")
    if not micro_vivant:
        return CANAL_ECRAN, ("le micro n'écoute pas — la question part à "
                             "l'écran")
    return CANAL_VOCAL, ""


def sans_question(mode: str) -> bool:
    """La politique décide-t-elle seule ? `auto` et `auto_vocal` seulement.

    Attention : `auto_vocal` décide seul pour la POLITIQUE, mais garde le canal
    vocal ouvert pour les questions que d'autres règles imposent quand même
    (un `accord_humain=True` d'un module, par exemple).
    """
    return mode in (AUTO, AUTO_VOCAL)


def table_par_defaut() -> dict[str, dict[str, str]]:
    return {d: dict(v) for d, v in DEFAUTS.items()}


def nettoyer(validations: Any) -> dict[str, dict[str, str]]:
    """Rend une table propre : seulement les couples OFFERTS, modes valides.

    Sert à l'enregistrement. Écrire un couple non offert produirait un réglage
    présent que personne ne lit — l'invariant 2 du § 11.2 à l'envers.
    """
    out: dict[str, dict[str, str]] = {}
    src = validations if isinstance(validations, Mapping) else {}
    for d in DEMANDEURS:
        table = src.get(d)
        table = table if isinstance(table, Mapping) else {}
        propre = {}
        for o in ORIGINES_PAR_DEMANDEUR[d]:
            v = table.get(o)
            propre[o] = v if v in MODES else DEFAUTS[d].get(o, ECRAN)
        out[d] = propre
    return out


__all__ = ["AUTO", "AUTO_VOCAL", "ECRAN", "VOCAL", "MODES",
           "LLM", "APPLICATION", "DEMANDEURS", "ORIGINES",
           "ORIGINES_PAR_DEMANDEUR", "DEFAUTS", "ORIGINE_PAR_SOURCE",
           "TOURS", "RELANCES", "DELAI_REPONSE_S",
           "origine_de", "offerte", "mode_pour", "canal", "sans_question",
           "table_par_defaut", "nettoyer"]
