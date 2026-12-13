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
"""La GRAMMAIRE de la trame — rendre l'appel malformé impossible. § 7.2.

Un modèle local n'a pas d'appel de fonction natif : on lui demande d'écrire une
trame entre deux marques, et il l'écrit *presque*. Presque, c'est un guillemet
qui manque, un nom d'outil approché — « poste.saisie » pour `poste.saisir` —,
une accolade en trop, une marque de fin oubliée. Chacun de ces presque coûte un
aller-retour de correction, et sur un modèle de sept milliards de paramètres il
n'est pas rare qu'il coûte le tour entier.

**On ne corrige pas une trame malformée : on la rend inexprimable.** llama.cpp
sait contraindre l'échantillonnage par une grammaire — à chaque jeton, seuls
ceux qui peuvent prolonger une trame valide sont autorisés. Ce que la grammaire
garantit, ce n'est pas « le modèle a bien écrit », c'est « il ne POUVAIT pas
écrire autre chose ».

Ce qu'elle verrouille, mesuré sur `llama-cpp-python` 0.3.34 :

  • le JSON est bien formé — accolades, guillemets, échappements ;
  • `jsonrpc` vaut « 2.0 » et rien d'autre ;
  • `method` est un nom du CATALOGUE : un outil inventé devient impossible,
    et c'est la faute la plus fréquente d'un petit modèle ;
  • les ARGUMENTS suivent la méthode choisie — le `oneOf` verrouille le
    couple, si bien qu'on ne peut pas donner à `page_ouvrir` les paramètres
    de `saisir` ;
  • la marque de fin est écrite. Une zone jamais refermée n'est pas un appel
    (§ 7.2), et c'est un tour perdu en silence.

**ELLE NE CONTRAINT QUE LA TRAME, jamais la prose.** La parole se génère
librement, sans grammaire — une grammaire posée sur le texte courant vérifie
chaque jeton, coûte en vitesse, et raidit le style. Le connecteur s'arrête sur
la marque d'ouverture, bascule ici pour la trame, et repart libre. C'est le même
partage que partout ailleurs dans cette application : contraindre ce qui doit
être exact, laisser libre ce qui doit être naturel.
"""

from __future__ import annotations

import json
import logging
from typing import Optional, Sequence

from . import protocole as pt

logger = logging.getLogger("mod.ai.local.grammaire")


def schema_de_trame(outils: Sequence[dict]) -> dict:
    """Le JSON Schema d'UNE trame d'appel, toutes branches réunies.

    Une branche par outil, et chacune fige son propre `method`. C'est ce qui
    rend le couple méthode↔arguments indissociable : avec un `enum` de noms
    d'un côté et un objet libre de l'autre, le modèle pourrait nommer un outil
    et lui passer les arguments d'un voisin — une erreur qu'aucune relecture
    ne rattrape, parce que la trame est alors parfaitement bien formée.
    """
    branches = []
    for o in outils or ():
        nom = str(o.get("nom", "")).strip()
        if not nom:
            continue
        # LA FORME EST CELLE QUE `pt.lire` EXIGE, et pas une approximation :
        # `method` vaut toujours la méthode MCP, et c'est `params.name` qui
        # porte le nom de l'outil. Poser le nom dans `method` produirait une
        # trame parfaitement bien formée que le protocole refuserait — « méthode
        # inconnue » — et la grammaire aurait alors garanti l'invalidité.
        branches.append({
            "type": "object",
            "properties": {
                "jsonrpc": {"const": pt.VERSION_RPC},
                # L'`id` reste dans la trame parce que le protocole l'y attend,
                # mais le connecteur ne le reprend jamais du texte : il en
                # attribue un de son compteur (§ 7.2). Le modèle peut donc
                # écrire ce qu'il veut ici, cela ne sert qu'à la forme.
                "id": {"type": "integer"},
                "method": {"const": pt.METHODE},
                "params": {
                    "type": "object",
                    "properties": {
                        "name": {"const": nom},
                        "arguments": pt.schema_json(o.get("schema")),
                    },
                    "required": ["name", "arguments"],
                },
            },
            "required": ["jsonrpc", "id", "method", "params"],
        })
    return {"oneOf": branches} if branches else {}


def gbnf(outils: Sequence[dict], fermeture: bool = True) -> str:
    """La grammaire GBNF complète, marque de fin comprise. `""` si rien.

    `fermeture` existe pour le banc : on veut pouvoir éprouver la trame seule,
    sans que la marque de fin oblige à la produire pour valider.
    """
    schema = schema_de_trame(outils)
    if not schema.get("oneOf"):
        return ""
    try:
        from llama_cpp import llama_grammar as lg
        corps = lg.json_schema_to_gbnf(json.dumps(schema))
    except Exception as e:                                    # noqa: BLE001
        # Pas de grammaire ⇒ pas de contrainte, et le connecteur repart sur le
        # chemin libre. Une contrainte indisponible ne doit pas empêcher
        # d'appeler un outil : elle rend l'appel sûr, elle ne le permet pas.
        logger.info("🧠 grammaire indisponible (%s) — appels non contraints", e)
        return ""
    if not fermeture:
        return corps
    # ON GREFFE LA MARQUE DE FIN. Sans elle, la grammaire produirait un JSON
    # valide et s'arrêterait là : la zone resterait ouverte, `extraire` n'y
    # verrait aucun appel, et le tour serait perdu sans que rien ne le dise.
    #
    # Le `root` du convertisseur est renommé, jamais supprimé : c'est lui qui
    # porte tout l'arbre des branches.
    corps = corps.replace("root ::=", "trame ::=", 1)
    return (f'root ::= space trame space "{pt.MARQUE_FIN}"\n' + corps)


def compiler(outils: Sequence[dict]):
    """La grammaire prête pour `llama_cpp`, ou `None`. **Ne lève jamais.**

    `None` n'est pas une panne : c'est « on générera sans contrainte ». Le
    connecteur sait faire — c'est ce qu'il a toujours fait — et une contrainte
    qui ne se compile pas ne doit pas coûter la capacité d'appeler un outil.
    """
    texte = gbnf(outils)
    if not texte:
        return None
    try:
        from llama_cpp import LlamaGrammar
        return LlamaGrammar.from_string(texte, verbose=False)
    except Exception as e:                                    # noqa: BLE001
        logger.warning("🧠 grammaire refusée par llama.cpp (%s) — les appels "
                       "ne seront pas contraints", e)
        return None


__all__ = ["schema_de_trame", "gbnf", "compiler"]
