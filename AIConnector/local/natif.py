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
"""L'appel d'outil NATIF — celui que le modèle a appris. § 7.2.

**Le meilleur prompt d'outils n'est pas le nôtre : c'est le sien.** Un GGUF
récent embarque un gabarit de conversation qui sait présenter un catalogue, et
le modèle a été entraîné sur cette forme-là. Notre consigne française, si bien
tournée soit-elle, lui demande de faire quelque chose qu'il n'a jamais vu à
l'entraînement.

Mesuré sur le poste, avec `qwen2.5-coder-3b-instruct` et `llama-cpp-python`
0.3.34 — et le résultat n'est pas celui qu'on attendait :

  • le gabarit embarqué RÉSOUT en `chat_template.default` et rend le catalogue
    dans la forme d'entraînement du modèle : « # Tools … <tools>{…}</tools> ».
    Donné ainsi, le modèle émet un appel juste du premier coup ;

  • **mais la bibliothèque ne le reparse PAS.** L'appel revient dans
    `content`, en texte, et `tool_calls` vaut `null`. C'est exactement ce que
    la docstring du connecteur affirmait sans preuve : « l'appel natif sort en
    JSON malformé, en texte libre, ou pas du tout — et il sort en SILENCE » ;

  • `chat_format="chatml-function-calling"`, qui prétend reparser, fait PIRE :
    il impose son enveloppe contre celle du modèle, et l'on obtient un
    `content` vide et aucun appel.

D'où le montage, qui n'est ni « natif » ni « textuel » mais les deux moitiés
qui marchent de chacun :

    le GABARIT présente le catalogue        (le modèle voit ce qu'il connaît)
    la GRAMMAIRE contraint la réponse       (la forme devient inexprimable
                                             autrement)
    NOUS parsons                            (la bibliothèque ne le fait pas)

**ET LES MARQUES SE LISENT DANS LE GABARIT, jamais en dur.** Celui de Qwen
demande `<tool_call>{…}</tool_call>` et rend les résultats en
`<tool_response>` ; un autre modèle nommera autre chose. Écrire « tool_call »
dans ce fichier ferait marcher un modèle et taire tous les autres, sans que
rien ne le dise. On lit ce que le modèle réclame.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional, Sequence

from core import contrats as ct

logger = logging.getLogger("mod.ai.local.natif")

# Ce qu'on cherche dans le gabarit pour conclure qu'il sait présenter un
# catalogue. Trois mots plutôt qu'un : un gabarit qui ne parle QUE de
# « function » peut décrire tout autre chose, et l'on ne veut pas activer le
# natif sur une coïncidence de vocabulaire.
_SIGNES = ("tools", "tool_call")

# La balise d'appel, telle que le gabarit la nomme. On prend la PREMIÈRE
# ouverture qu'il demande d'écrire — c'est celle qui entoure l'appel.
_BALISE = re.compile(r"<(tool_call|function_call|tool)>")

# ============================================================================
# CE PAR QUOI UN MODÈLE COMMENCE UN APPEL QUAND IL OUBLIE SA BALISE
# ============================================================================
# Mesuré, et c'est le contraire de ce qu'on attendait : le gabarit de Qwen
# demande explicitement `<tool_call>{…}</tool_call>`, et le modèle a répondu
# « ```json { … } ``` » puis, une autre fois, l'objet nu sans rien autour.
#
# Ces deux formes servent à DEUX choses, et il faut les tenir ensemble :
#   • elles font basculer en génération contrainte, comme la vraie marque ;
#   • **elles disent au connecteur de se taire.** Un objet JSON nu n'a pas de
#     paire de marques, donc le masque du débit ne peut rien pour lui : sans
#     retenue, la synthèse prononce « accolade name poste point écran ».
OUVERTURES_NEGLIGEES = ('{"', "```")


def gabarit(llm) -> str:
    """Le gabarit de conversation EMBARQUÉ dans le GGUF. `""` si absent.

    C'est une propriété DU FICHIER, pas de la bibliothèque : elle ne se déduit
    pas d'une version, elle se relève à l'ouverture.
    """
    try:
        return str((llm.metadata or {}).get("tokenizer.chat_template", "") or "")
    except Exception as e:                                    # noqa: BLE001
        logger.info("🧠 gabarit illisible (%s) — pas d'appel natif", e)
        return ""


def sait_appeler(gab: str) -> bool:
    """Le gabarit sait-il présenter un catalogue d'outils ?

    **On ne le devine pas d'un nom de modèle.** « Qwen sait, Llama sait » est
    faux dès la quantisation suivante : c'est le gabarit embarqué qui décide,
    et deux fichiers du même modèle peuvent ne pas porter le même.
    """
    return bool(gab) and all(s in gab for s in _SIGNES)


def marques(gab: str) -> tuple[tuple[str, str], ...]:
    """Les marques d'appel que CE gabarit demande. `()` s'il n'en nomme aucune.

    Celui de Qwen écrit : « return a json object with function name and
    arguments within <tool_call></tool_call> XML tags ». On lit donc
    `<tool_call>` … `</tool_call>` chez lui, et autre chose ailleurs.
    """
    m = _BALISE.search(gab or "")
    if not m:
        return ()
    nom = m.group(1)
    return ((f"<{nom}>", f"</{nom}>"),)


def outils_json(outils: Sequence[dict]) -> list[dict]:
    """Notre catalogue (§ 3.3) dans la forme que les gabarits attendent.

    C'est la RETRANSCRIPTION dont parle l'architecture : le corps publie un
    format standard, chaque cerveau le rend dans le sien. Ici, c'est la forme
    « fonction » que tous les gabarits d'outils lisent.

    Le nom est passé TEL QUEL — `poste.ecran_voir`. Le remplacer par un nom
    « propre » obligerait à tenir une correspondance dans les deux sens, et
    c'est exactement là que les appels reviennent sous un nom que le registre
    ne connaît pas.
    """
    return [{"type": "function",
             "function": {"name": str(o.get("nom", "")),
                          "description": str(o.get("description", "")),
                          "parameters": ct.schema_json(o.get("schema"))}}
            for o in outils or () if o.get("nom")]


def gbnf(outils: Sequence[dict], marque_fin: str) -> str:
    """La grammaire de l'appel NATIF : `{"name": …, "arguments": …}` + fermeture.

    Même principe que pour la trame textuelle — une branche par outil, si bien
    que le couple nom↔arguments est indissociable — mais dans la forme du
    MODÈLE, pas dans la nôtre.
    """
    branches = []
    for o in outils or ():
        nom = str(o.get("nom", "")).strip()
        if not nom:
            continue
        branches.append({
            "type": "object",
            "properties": {"name": {"const": nom},
                           "arguments": ct.schema_json(o.get("schema"))},
            "required": ["name", "arguments"]})
    if not branches:
        return ""
    try:
        from llama_cpp import llama_grammar as lg
        corps = lg.json_schema_to_gbnf(json.dumps({"oneOf": branches}))
    except Exception as e:                                    # noqa: BLE001
        logger.info("🧠 grammaire native indisponible (%s)", e)
        return ""
    corps = corps.replace("root ::=", "appel ::=", 1)
    return f'root ::= space appel space "{marque_fin}"\n' + corps


def compiler(outils: Sequence[dict], marque_fin: str):
    """La grammaire prête, ou `None`. **Ne lève jamais.**

    `None` veut dire « pas de natif » : le connecteur repart sur son protocole
    textuel. Le natif SANS grammaire ne vaudrait rien — c'est justement parce
    que la bibliothèque ne reparse pas qu'il faut contraindre la forme.
    """
    texte = gbnf(outils, marque_fin)
    if not texte:
        return None
    try:
        from llama_cpp import LlamaGrammar
        return LlamaGrammar.from_string(texte, verbose=False)
    except Exception as e:                                    # noqa: BLE001
        logger.warning("🧠 grammaire native refusée (%s)", e)
        return None


def lire(brut: str) -> tuple[str, dict, str]:
    """Un appel natif → `(nom, arguments, erreur)`.

    La forme est celle que tous les gabarits d'outils demandent :
    `{"name": "…", "arguments": {…}}`. Ce qu'on n'a pas su lire se DIT
    (invariant 4) : une trame ignorée en silence laisse le modèle croire que
    son appel a eu lieu.
    """
    brut = (brut or "").strip()
    if not brut:
        return "", {}, "appel vide"
    try:
        obj = json.loads(brut)
    except json.JSONDecodeError as e:
        return "", {}, f"JSON illisible ({e.msg}, position {e.pos})"
    if not isinstance(obj, dict):
        return "", {}, "l'appel doit être un objet {clé: valeur}"
    nom = obj.get("name")
    if not isinstance(nom, str) or not nom.strip():
        return "", {}, "« name » manquant"
    args = obj.get("arguments", {})
    if isinstance(args, str):
        # CERTAINS GABARITS RENDENT LES ARGUMENTS EN CHAÎNE. C'est la forme
        # d'OpenAI, et un modèle entraîné dessus la reproduit. Refuser ferait
        # échouer un appel par ailleurs juste.
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return "", {}, "« arguments » est une chaîne illisible"
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return "", {}, "« arguments » doit être un objet"
    return nom.strip(), args, ""


# Un objet JSON de premier niveau, et une clôture de code autour. Le modèle
# écrit l'un ou l'autre quand il n'écrit pas la balise de son gabarit.
_CLOTURE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
_OBJET = re.compile(r'\{\s*"(?:name|arguments)".*?\}\s*\}?', re.S)


def appels(texte: str, mrq: Sequence[tuple[str, str]], numeroter,
           noms: Optional[Sequence[str]] = None) -> tuple[list, list[str]]:
    """Les appels natifs d'une réponse, et les motifs de ce qu'on n'a pas lu.

    **TROIS FORMES, PARCE QUE LE MODÈLE EN ÉCRIT TROIS.** Mesuré sur le
    poste : à qui son propre gabarit demande `<tool_call>{…}</tool_call>`, un
    modèle de trois milliards de paramètres répond une clôture de code —
    « ```json { … } ``` » — sans la moindre balise. Refuser cette forme, ce
    serait perdre l'appel pour un habillage, et le modèle ne saurait pas
    pourquoi.

    **CE QUI REND LES DEUX FORMES LIBRES SÛRES, c'est `noms`.** Lire un objet
    JSON quelconque dans de la prose serait dangereux ; n'accepter que ceux
    dont le `name` est un outil DÉCLARÉ ne l'est pas. Un assistant vocal
    n'écrit pas par hasard un objet portant le nom exact d'un de ses outils —
    et si cela arrivait, la porte demanderait quand même.

    Sans `noms`, seule la forme BALISÉE est lue : sans catalogue pour valider,
    on n'a rien pour distinguer un appel d'une phrase qui lui ressemble.

    `numeroter()` est le compteur DU CONNECTEUR : l'identifiant ne vient jamais
    du texte du modèle, qui écrit volontiers le même pour toute une salve — et
    l'on rendrait plusieurs résultats à la même question (§ 7.1).
    """
    bons, mauvais, vus = [], [], set()
    connus = set(noms or ())

    def garder(brut: str, exiger_connu: bool) -> None:
        brut = brut.strip()
        if brut in vus:
            return
        nom, args, erreur = lire(brut)
        if erreur:
            # UNE PHRASE COMPLÈTE, parce qu'elle part au modèle telle quelle.
            # « JSON illisible » seul ne lui dit pas que son appel n'a pas eu
            # lieu — et il attendrait un résultat qui ne viendra jamais.
            if not exiger_connu:
                mauvais.append(f"[appel non exécuté] {erreur}. Il n'a PAS été "
                               f"exécuté : réécris-le entièrement.")
            return
        if exiger_connu and nom not in connus:
            return
        vus.add(brut)
        bons.append(ct.AppelOutil(id=str(numeroter()), nom=nom,
                                  arguments=dict(args)))

    # ① LA FORME BALISÉE — celle que le gabarit demande, et celle que la
    #    grammaire garantit quand elle est disponible.
    for debut, fin in mrq or ():
        i = texte.find(debut)
        while i >= 0:
            j = texte.find(fin, i + len(debut))
            if j < 0:
                break                     # ouvert, pas encore refermé
            garder(texte[i + len(debut):j], exiger_connu=False)
            i = texte.find(debut, j + len(fin))
    if bons or not connus:
        return bons, mauvais

    # ② LA CLÔTURE DE CODE, puis ③ L'OBJET NU. Toutes deux exigent un nom du
    #    catalogue : c'est la validation qui les rend sûres, pas la forme.
    for m in _CLOTURE.finditer(texte):
        garder(m.group(1), exiger_connu=True)
    if bons:
        return bons, mauvais
    for m in _OBJET.finditer(texte):
        garder(m.group(0), exiger_connu=True)
    return bons, mauvais


def message_resultat(resultats) -> list[dict]:
    """Les résultats d'outils, dans la forme que le gabarit sait rendre.

    Un message de rôle `tool` par résultat : le gabarit l'entoure lui-même de
    ce qu'il attend — `<tool_response>` chez Qwen. On ne fabrique pas cette
    enveloppe, on la laisse au gabarit : c'est LUI qui sait ce que le modèle a
    vu à l'entraînement.

    **Un refus est dit comme un succès** (invariant 4) : sans résultat, le
    modèle enchaîne en supposant que l'appel a marché.
    """
    messages = []
    for ident, res in resultats:
        if getattr(res, "ok", True):
            corps = getattr(res, "texte", "") or "fait"
            pieces = getattr(res, "pieces", None) or ()
            if pieces:
                corps += f" ({len(pieces)} pièce(s) jointe(s))"
        else:
            corps = f"REFUSÉ : {getattr(res, 'motif', '') or 'sans motif'}"
        messages.append({"role": "tool", "content": corps,
                         "tool_call_id": str(ident)})
    return messages


__all__ = ["gabarit", "sait_appeler", "marques", "outils_json", "gbnf",
           "compiler", "lire", "appels", "message_resultat"]
