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

CAPTURE, PRESSE, NAVIGATION, FRAPPE, FICHIERS, COMMANDE, COFFRE, AGENT = (
    "capture", "presse", "navigation", "frappe", "fichiers", "commande",
    "coffre", "agent")
# LE COURRIER A SA LIGNE, parce qu'il tombait sur celle de l'agent.
#
# `origine_de()` envoie sur `agent` tout ce qu'elle ne connaît pas — c'est un
# repli, pas une classification. Or le MCP courriel déclare « courriel » sur ses
# trois outils, et « courriel » n'était dans aucun vocabulaire : un module
# entier se réglait donc sous « une action de l'agent », ligne que ce poste a
# mise à `auto`. Autrement dit, lire une boîte aux lettres s'autorisait tout
# seul, au nom d'un réglage qui ne le nommait pas.
#
# « je ne sais pas » et « c'est l'agent » sont deux réponses différentes, et les
# confondre est exactement ce que le contraste interdit.
COURRIEL = "courriel"
ORIGINES = (CAPTURE, PRESSE, NAVIGATION, FRAPPE, FICHIERS, COMMANDE, COFFRE,
            COURRIEL, AGENT)

# Invariant 7 : ce qui n'est pas offert ne se règle pas.
#
# ---- ET LA COLONNE DE L'APPLICATION EST VIDE, PARCE QUE MESURÉE VIDE -------
#
# Elle offrait `capture`, `presse` et `coffre`. Relevé : `mode_pour()` n'a
# qu'un seul appelant dans tout le corps — `porte._poser` — et il passe `LLM`
# en dur. Aucune de ces trois lignes ne pouvait donc se déclencher : trois
# réglages qu'on tourne à l'écran et que personne ne lit, c'est-à-dire
# l'invariant 7 pris exactement à l'envers.
#
# L'intention était réelle — « quand l'APPLICATION propose », c'est le veilleur
# qui ramasse le presse-papier sans que personne l'ait demandé. Ce qui l'a
# rendue morte, c'est une décision PLUS TARDIVE et bonne : la question
# d'embarquement part à l'écran, toujours, parce que « lire ce qu'on s'apprête
# à envoyer est un geste des yeux ». Elle ne consulte donc aucune grille.
#
# **ON VIDE LE TUPLE, ON N'EFFACE PAS LA CLÉ.** Le jour où une question de
# l'application consultera vraiment la grille, il se remplit en une ligne ;
# effacer la clé obligerait à réinventer la structure, et l'on ne la
# réinventerait pas pareil. Un tuple vide se lit comme un fait — « rien ici » —
# là où une clé absente se lit comme un oubli.
#
# Le `demandeur`, lui, RESTE : une question continue de dire qui l'a réclamée,
# et c'est le journal qui en a besoin, pas la grille.
ORIGINES_PAR_DEMANDEUR: dict[str, tuple[str, ...]] = {
    LLM: ORIGINES,
    APPLICATION: (),
}

# Défauts. `capture` vaut `ecran` pour les DEUX demandeurs : une capture sort
# une image du poste, on la regarde avant.
#
# `coffre` vaut `ecran` aussi, et pour une raison plus forte encore : ce qui se
# joue là est la livraison d'un secret ou son rangement, et l'on ne valide pas
# cela d'un « oui » lancé à la cantonade. La grille décide du CANAL de la
# question, pas de son existence — le droit `coffre_livrer`, en classe
# exécution, garantit déjà qu'elle sera posée.
#
# `courriel` vaut `ecran` pour la même raison que `capture` : ce qui sort du
# poste est le CONTENU d'une boîte aux lettres, et sur ce poste-là il porte des
# noms de patients. On le regarde avant. Le défaut ne se déduit pas de ce que
# le repli faisait hier — `agent` valait `auto` chez cet utilisateur, et hériter
# de cette valeur reviendrait à entériner l'accident qu'on corrige.
DEFAUTS: dict[str, dict[str, str]] = {
    LLM: {o: (ECRAN if o in (CAPTURE, COFFRE, COURRIEL) else AUTO)
          for o in ORIGINES},
    APPLICATION: {CAPTURE: ECRAN, PRESSE: AUTO, COFFRE: ECRAN},
}

# Du GENRE de la donnée vers l'ORIGINE de la question — § 9.5. Le pont doit
# être explicite : laissé implicite, il s'est fait tout seul et mal, en
# projetant les trois genres du presse-papier sur une SEULE origine.
#
# **UNE ORIGINE CANONIQUE SE TRADUIT EN ELLE-MÊME**, et c'est dérivé d'`ORIGINES`
# plutôt qu'écrit à la main. Mesuré : `origine_de("fichiers")` rendait `agent`,
# parce que la table nommait `depot`, `fichier` et `livrable` mais pas le nom
# canonique lui-même. Une fonction de normalisation qui n'est pas idempotente
# est un piège : appliquée deux fois — et rien n'interdit qu'elle le soit — elle
# change la réponse. Ici, elle faisait glisser `fichiers` vers `agent`,
# c'est-à-dire vers une autre ligne de la grille que celle que l'utilisateur
# règle à l'écran.
#
# La dériver interdit que ça se reproduise : ajouter une origine à `ORIGINES`
# sans penser à la table ne peut plus la laisser sans traduction.
ORIGINE_PAR_SOURCE: dict[str, str] = {
    **{o: o for o in ORIGINES},
    "veilleur": PRESSE,
    "ecran": CAPTURE,
    "depot": FICHIERS,
    "fichier": FICHIERS,
    "livrable": FICHIERS,
    "navigateur": NAVIGATION,
    "clavier": FRAPPE,
}

# N tours et délai D, fixés ICI et cités partout ailleurs. Trois tours, donc
# DEUX relances : la docstring de l'archive disait « une fois » et le code en
# faisait deux, ce qui est exactement le genre de chiffre qu'on ne peut pas
# laisser vivre à deux endroits.
TOURS = 3
RELANCES = TOURS - 1
# UNE MINUTE, ET DOUZE SECONDES ÉTAIENT UNE ERREUR DE MESURE.
#
# Ce délai n'est pas celui d'un réflexe : c'est le temps qu'il faut à quelqu'un
# pour LIRE ce qu'on s'apprête à envoyer — une capture d'écran, un extrait de
# presse-papier — et décider s'il le laisse partir. Douze secondes suffisent à
# peine à comprendre de quoi la question parle.
#
# Et il ne se compte pas seul : une même action en pose souvent DEUX à la
# suite — l'autorisation du droit, puis la validation de ce qui remonte.
# L'utilisateur répond à la première, lève les yeux, et la seconde a déjà
# expiré. Relevé en séance : autorisation accordée, « 1 refusé », et Copilot
# informé d'un refus que personne n'avait prononcé.
#
# L'expiration reste un refus — c'est le sens protecteur, et il ne change pas.
# Ce qui change, c'est qu'on laisse le temps de l'éviter.
#
# CE N'EST PLUS QU'UN REPLI : le délai se règle désormais dans l'onglet Poste
# (`core.delai_question_s`). Cette valeur sert quand la configuration n'est pas
# joignable — un banc, un appel direct — et quand le réglage est illisible. Un
# chiffre en dur qu'on ne peut pas changer est un chiffre qu'on subit ; celui
# qui tient le poste sait mieux que nous combien de temps il lui faut.
DELAI_REPONSE_S = 120.0


def delai_de(cfg) -> float:
    """Le délai réglé, ou le repli. **Le seul endroit où on le lit.**

    Vide, nul ou illisible ⇒ le repli. Un zéro n'est pas « pas de délai » : ce
    serait une question qui expire avant d'être lue, c'est-à-dire un refus
    déguisé en réglage.
    """
    try:
        valeur = float(cfg.lire("core.delai_question_s", DELAI_REPONSE_S))
    except (TypeError, ValueError, AttributeError):
        return DELAI_REPONSE_S
    return valeur if valeur > 0 else DELAI_REPONSE_S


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
    """Les défauts, RESTREINTS à ce qui est offert.

    `DEFAUTS` porte encore les valeurs de l'application ; les publier ferait
    réapparaître dans le fichier les trois lignes qu'on vient de constater
    inatteignables. Un défaut n'est un défaut que pour un réglage qui existe.
    """
    return {d: {o: v for o, v in table.items()
                if o in ORIGINES_PAR_DEMANDEUR.get(d, ())}
            for d, table in DEFAUTS.items()
            if ORIGINES_PAR_DEMANDEUR.get(d)}


def nettoyer(validations: Any) -> dict[str, dict[str, str]]:
    """Rend une table propre : seulement les couples OFFERTS, modes valides.

    Sert à l'enregistrement. Écrire un couple non offert produirait un réglage
    présent que personne ne lit — l'invariant 2 du § 11.2 à l'envers.
    """
    out: dict[str, dict[str, str]] = {}
    src = validations if isinstance(validations, Mapping) else {}
    for d in DEMANDEURS:
        offertes = ORIGINES_PAR_DEMANDEUR.get(d, ())
        # UN DEMANDEUR SANS AUCUNE ORIGINE OFFERTE NE S'ÉCRIT PAS DU TOUT.
        #
        # Écrire `{"auto": {}}` mettrait dans le fichier une section vide, que
        # le prochain lecteur prendrait pour un réglage à compléter plutôt que
        # pour une absence assumée. Rien n'est plus clair qu'une section vide.
        if not offertes:
            continue
        table = src.get(d)
        table = table if isinstance(table, Mapping) else {}
        propre = {}
        for o in offertes:
            v = table.get(o)
            propre[o] = v if v in MODES else DEFAUTS.get(d, {}).get(o, ECRAN)
        out[d] = propre
    return out


__all__ = ["AUTO", "AUTO_VOCAL", "ECRAN", "VOCAL", "MODES",
           "LLM", "APPLICATION", "DEMANDEURS", "ORIGINES",
           "COURRIEL",
           "ORIGINES_PAR_DEMANDEUR", "DEFAUTS", "ORIGINE_PAR_SOURCE",
           "TOURS", "RELANCES", "DELAI_REPONSE_S", "delai_de",
           "origine_de", "offerte", "mode_pour", "canal", "sans_question",
           "table_par_defaut", "nettoyer"]
