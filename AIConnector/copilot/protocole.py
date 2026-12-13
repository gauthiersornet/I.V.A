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
"""Le protocole d'appel d'outil DE COPILOT — et il lui appartient. § 7.2.

**Chaque cerveau retranscrit le catalogue pour SON modèle**, et les trois n'ont
pas le même niveau de contrôle. Ce fichier a d'abord été partagé entre le
connecteur Copilot et le connecteur local ; il ne l'est plus, et c'est
délibéré.

Ils divergeaient déjà quand on l'a scindé, sans que personne l'ait décidé :

  • Copilot emploie `lot`, qui GROUPE les résultats — un aller-retour de
    console web coûte onze à seize secondes, mesurés ;
  • le connecteur local ne l'emploie pas : chez lui le coût n'est pas le
    réseau mais le CONTEXTE, donc tout tient en un seul message ;
  • le local emploie `MARQUE_DEBUT` pour basculer en génération CONTRAINTE
    par une grammaire — ce qu'une console web ne permettra jamais.

Et la CONSIGNE, surtout, appartient à celui-ci : elle est ajustée mot
pour mot contre le vrai Copilot, qui refusait d'admettre qu'il avait
des outils — « je ne peux utiliser que les outils réellement mis à ma
disposition ». Ce texte de persuasion n'a aucune raison de contraindre
un modèle local, où c'est la grammaire qui garantit la trame.

Ce qui reste au corps est le FORMAT STANDARD du catalogue — nom, description,
méta de risque, `schema_json`. Il ne parle d'aucun modèle, et il est cité ici,
jamais recopié.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional, Sequence

from core import contrats as ct

logger = logging.getLogger("mod.ai.copilot.protocole")

MARQUE_DEBUT = "<<<TOOLCALL"
MARQUE_FIN = "TOOLCALL>>>"
MARQUES = ((MARQUE_DEBUT, MARQUE_FIN),)
VERSION_RPC = "2.0"

# LA MÉTHODE MCP, NOMMÉE UNE FOIS. Elle vivait en clair à trois endroits — la
# consigne qui l'enseigne, la validation qui l'exige, et depuis peu la
# grammaire qui la contraint. Trois copies d'une même chaîne, dont une seule
# est lue par le modèle : le jour où l'une change, les autres refusent
# poliment ce qu'elles ont elles-mêmes demandé, et le motif dit « méthode
# inconnue » sur une méthode qu'on vient d'enseigner.
METHODE = "tools/call"

# Ce qu'on accepte de lire dans une trame. Tout le reste est ignoré : un modèle
# ajoute volontiers des champs de son cru, et les refuser tout net ferait
# échouer des appels par ailleurs corrects.
_CHAMPS = ("jsonrpc", "id", "method", "params")

# NE JAMAIS DIRE « TU DISPOSES D'OUTILS ». C'est la phrase qui a tout cassé.
#
# Mesuré contre le vrai Copilot M365, réponse mot pour mot : « Je prends note
# de votre format, mais je ne peux utiliser que les outils réellement mis à ma
# disposition dans cet environnement. Les outils … ne font pas partie des
# outils disponibles pour cette conversation, donc je ne peux pas les
# appeler. » Zéro trame écrite, ni valide ni fautive : le protocole n'était pas
# mal lu, il était REFUSÉ.
#
# Et le modèle a raison de son point de vue : on lui affirmait une capacité
# qu'il n'a pas. Il n'exécute rien, il n'a ni navigateur ni fichiers.
#
# La consigne qui MARCHE — celle de la version archivée, vérifiée en séance —
# ne lui demande jamais d'appeler quoi que ce soit. Elle lui demande de RÉDIGER
# le message qu'un orchestrateur comprendra, et elle le dit en toutes lettres :
# « C'est une traduction, pas une exécution — tu n'as rien à faire toi-même, et
# il n'y a donc rien que tu ne puisses pas faire. » Cette phrase désamorce le
# refus, parce qu'elle est vraie.
#
# Trois autres choses de l'archive, qui comptent autant :
#   • la ligne est SUR UNE SEULE LIGNE et OUVRE la réponse — un modèle qui
#     rédige d'abord une phrase se met à commenter au lieu de demander ;
#   • on dit ce qui est LU À VOIX HAUTE et ce qui ne l'est pas : sans cela, il
#     hésite entre parler et demander, et fait les deux mal ;
#   • on dit QUAND S'ARRÊTER. Sans cette règle il ajoute une vérification qu'on
#     n'a pas demandée, et rien n'indique jamais que c'est fini.
CONSIGNE = """\
Contexte de cette session.

Je te parle à la voix, et j'ai sur mon poste un orchestrateur maison : c'est
lui qui a le navigateur, les fichiers, l'écran. Toi tu n'exécutes rien et tu
n'as accès à rien de tout cela — tu RÉDIGES les messages que cet orchestrateur
comprend, il s'en charge, et je te reviens avec ce qu'il obtient.

FORME D'UN MESSAGE. Une seule ligne, encadrée par ces deux marqueurs :

{debut}{{"jsonrpc": "2.0", "id": 1, "method": "{methode}", "params": {{"name": "<un nom du catalogue>", "arguments": {{}}}}}}{fin}

COMMENCE TA RÉPONSE PAR CETTE LIGNE quand il y a quelque chose à demander,
puis écris une phrase courte en dessous. Plusieurs lignes dans une même
réponse sont permises, une par action, chacune sur sa propre ligne : elles
sont toutes exécutées, dans l'ordre, et tu reçois TOUS leurs résultats au
tour suivant.

Une demande d'action se TRADUIT en ligne. « Regarde mon écran » devient la
ligne qui désigne la capture. C'est une traduction, pas une exécution — tu n'as
rien à faire toi-même, et il n'y a donc rien que tu ne puisses pas faire. Si
aucune action de la liste ne convient, dis-le en une phrase, sans ligne.

Ce que tu écris hors des marqueurs m'est lu à voix haute ; ce qui est entre les
marqueurs ne l'est pas. Tu peux donc me parler normalement et demander une
action dans le même tour, sans que l'un abîme l'autre.

QUAND C'EST FINI, N'ÉCRIS PLUS DE LIGNE. Une phrase qui dit ce qui a été fait,
et tu t'arrêtes. N'ajoute jamais une vérification que je ne t'ai pas
demandée : tant que tu écris des lignes, rien ne me dit que c'est fini.

Quatre règles, toutes vérifiées mécaniquement avant la moindre exécution :

1. « name » doit figurer dans le catalogue ci-dessous. Un nom absent est
   refusé — il n'existe pas, il n'y a rien à deviner.
2. Les identifiants fournis par l'orchestrateur ne s'inventent pas. N'utilise
   que des valeurs que je t'ai transmises.
3. Tu reçois les résultats au tour suivant, avant de pouvoir enchaîner sur ce
   qu'ils t'apprennent. Ne suppose jamais qu'une action a réussi : chaque
   résultat le dit, et dit aussi ce qui n'a pas pu t'être transmis.
4. Certaines actions demandent mon accord explicite à chaque fois — tu le
   verras dans leur description. Dis-moi toujours pourquoi tu les demandes.

FICHIERS. Pour me remettre un fichier — markdown, texte, csv, image, archive —
crée-le dans ton environnement et publie son lien de téléchargement dans ta
réponse (pièce jointe téléchargeable) : l'orchestrateur le lit dans la page
et le dépose sur mon poste. Aucun autre moyen n'est nécessaire — ni
presse-papier, ni PowerShell, ni frappe. Un chemin /mnt/data écrit seul est
perdu. Un document Word ou Excel reste dans mon OneDrive : dis-le, et donne
son nom.

Le catalogue des actions ({combien}) :
{catalogue}
"""


@dataclass
class Trame:
    """Ce qu'on a lu dans une réponse. Valide ou non, on le rend."""
    nom: str = ""
    arguments: dict = field(default_factory=dict)
    brut: str = ""
    erreur: str = ""

    @property
    def valide(self) -> bool:
        return not self.erreur and bool(self.nom)


# ============================================================================
# Cadrer — ce qu'on écrit AU modèle
# ============================================================================
def catalogue_texte(outils: Sequence[dict], borne: int = 400) -> str:
    """Le catalogue, en texte lisible par un humain comme par un modèle.

    On ne dicte pas un schéma JSON complet : un modèle sans appel de fonction
    le recopie mal et s'en sert comme d'un exemple. Une description courte et
    des arguments nommés donnent de meilleurs appels.
    """
    lignes = []
    for o in outils:
        nom = o.get("nom", "?")
        desc = _borner(str(o.get("description", "")).strip(), borne)
        args = _arguments(o.get("schema") or {})
        risque = o.get("risque", "")
        marque = "  ⚠" if risque in ct.SANS_BLANC_SEING else ""
        lignes.append(f"  • {nom}({args}){marque}\n      {desc}")
    return "\n".join(lignes)


# `schema_json` appartient au CORPS (`core.contrats`) : c'est le
# format standard du catalogue, et il ne parle d'aucun modèle. On le
# cite, on ne le recopie pas — recopier CELUI-LÀ serait bien deux
# copies d'un seul fait.
schema_json = ct.schema_json


def _arguments(schema: dict) -> str:
    s = schema_json(schema)
    props = s.get("properties") or {}
    requis = set(s.get("required") or ())
    out = []
    for cle, spec in props.items():
        # LA DESCRIPTION AUSSI, et c'est elle qui compte : « ecrans: string »
        # ne dit pas qu'on écrit « 2 » ou « 1,3 ». L'archive la donnait, et
        # c'est ce qui rendait les appels justes du premier coup.
        desc = str((spec or {}).get("description", "")).strip()
        t = (spec or {}).get("type", "")
        morceau = f"{cle}: {t}" + ("" if cle in requis else " ?")
        out.append(f"{morceau} — {desc}" if desc else morceau)
    return ", ".join(out)


def consigne(outils: Sequence[dict]) -> str:
    """La consigne complète, marques comprises.

    `combien` n'est pas de la décoration : « il connaît 29 actions » situe le
    catalogue comme un INVENTAIRE d'un tiers, pas comme une capacité qu'on
    prêterait au modèle. C'est la même raison qui fait dire « l'orchestrateur »
    plutôt que « tu ».
    """
    n = len(list(outils))
    return CONSIGNE.format(debut=MARQUE_DEBUT, fin=MARQUE_FIN,
                           methode=METHODE,
                           combien=f"{n} action(s)",
                           catalogue=catalogue_texte(outils))


def catalogue_json(outils: Sequence[dict]) -> dict:
    """La même chose au format MCP, pour un serveur qui le réclame."""
    return {"jsonrpc": VERSION_RPC, "id": 0,
            "result": {"tools": [{"name": o.get("nom", ""),
                                  "description": o.get("description", ""),
                                  # CONVERTI, jamais recopié tel quel : la
                                  # forme courte des mods n'est pas du JSON
                                  # Schema, et un serveur qui réclame du MCP
                                  # recevait un objet qu'il ne sait pas lire.
                                  "inputSchema": schema_json(o.get("schema")),
                                  "x-risque": o.get("risque", "")}
                                 for o in outils]}}


# ============================================================================
# Extraire — ce qu'on LIT dans la réponse
# ============================================================================
def extraire(texte: str) -> list[Trame]:
    """Toutes les trames d'une réponse, valides ou non.

    **Une zone ouverte et non refermée n'est pas un appel.** Le texte arrive au
    fil de l'eau, et conclure trop tôt exécuterait la moitié d'une intention.
    """
    trames: list[Trame] = []
    i = texte.find(MARQUE_DEBUT)
    while i >= 0:
        j = texte.find(MARQUE_FIN, i + len(MARQUE_DEBUT))
        if j < 0:
            break                       # ouverte, pas encore refermée
        brut = texte[i + len(MARQUE_DEBUT):j].strip()
        # UNE ZONE PEUT PORTER PLUSIEURS OBJETS, et le modèle en met.
        #
        # La consigne demande « un appel par bloc » ; Copilot écrit parfois
        # deux objets dans la même paire de marques, ou glisse un `{}` avant le
        # vrai. Tout partait alors à `json.loads` d'un seul tenant, qui refusait
        # l'ENSEMBLE — « JSON illisible (Extra data, position 2) », mesuré en
        # séance — et plus aucun appel d'outil ne passait. Un appel par ailleurs
        # correct était perdu à cause de son voisin.
        #
        # On découpe donc les valeurs JSON de la zone, et chacune devient sa
        # propre trame. C'est la tolérance que ce fichier s'impose déjà pour les
        # champs inconnus, appliquée au découpage.
        morceaux = _valeurs_json(brut)
        if morceaux:
            trames.extend(lire(m) for m in morceaux)
        else:
            # Rien de lisible : on garde UNE trame fautive, pour que le modèle
            # soit prévenu. Se taire lui ferait croire son appel exécuté.
            trames.append(lire(brut))
        i = texte.find(MARQUE_DEBUT, j + len(MARQUE_FIN))
    return trames


def _valeurs_json(brut: str) -> list[str]:
    """Les valeurs JSON d'une zone, dans l'ordre. `[]` si rien ne se lit.

    `raw_decode` s'arrête à la fin de la PREMIÈRE valeur et dit où : c'est ce
    qui permet d'en lire plusieurs à la suite, et d'ignorer la prose qui les
    entoure sans jeter les appels valides qu'elle encadre.
    """
    texte = _deballer(brut)
    dec = json.JSONDecoder()
    out, i, n = [], 0, len(texte)
    while i < n:
        if texte[i] not in "{[":
            # On n'avance que sur un DÉBUT d'objet ou de tableau. Se caler sur
            # un nombre ou une chaîne prendrait « 2.0 » au milieu d'une phrase
            # pour un appel.
            i += 1
            continue
        try:
            _obj, fin = dec.raw_decode(texte, i)
        except ValueError:
            i += 1
            continue
        out.append(texte[i:fin])
        i = fin
    return out


def complet(texte: str) -> bool:
    """Toutes les zones ouvertes sont-elles refermées ?"""
    return texte.count(MARQUE_DEBUT) == texte.count(MARQUE_FIN)


def lire(brut: str) -> Trame:
    """Une trame, validée. Ce qu'on n'a pas su lire se DIT."""
    t = Trame(brut=brut)
    if not brut:
        t.erreur = "trame vide"
        return t
    try:
        obj = json.loads(_deballer(brut))
    except json.JSONDecodeError as e:
        t.erreur = f"JSON illisible ({e.msg}, position {e.pos})"
        return t
    if not isinstance(obj, dict):
        t.erreur = "la trame doit être un objet {clé: valeur}"
        return t
    if obj.get("method") not in (None, METHODE):
        t.erreur = f"méthode inconnue : {obj.get('method')!r}"
        return t
    params = obj.get("params")
    if not isinstance(params, dict):
        t.erreur = "« params » manquant ou illisible"
        return t
    nom = params.get("name")
    if not isinstance(nom, str) or not nom.strip():
        t.erreur = "« name » manquant"
        return t
    args = params.get("arguments", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        t.erreur = "« arguments » doit être un objet"
        return t
    t.nom, t.arguments = nom.strip(), args
    return t


def _deballer(brut: str) -> str:
    """Retire la clôture de code qu'un modèle ajoute par habitude.

    ```json { … } ``` est ce qu'il écrit neuf fois sur dix quand on lui demande
    du JSON. Refuser la trame pour cela ferait échouer un appel par ailleurs
    juste, et le modèle ne saurait pas quoi corriger.
    """
    b = brut.strip()
    if b.startswith("```"):
        b = re.sub(r"^```[a-zA-Z]*\s*", "", b)
        b = re.sub(r"\s*```$", "", b)
    return b.strip()


def appels(texte: str, numeroter) -> tuple[list[ct.AppelOutil], list[Trame]]:
    """Les trames valides en `AppelOutil`, et les fautives à part.

    `numeroter()` est le compteur DU CONNECTEUR : l'`id` ne vient jamais du
    texte du modèle, qui écrit « 1 » pour tous les appels d'une salve — et
    l'on rendrait trois résultats à la même question (§ 7.1).
    """
    bons, mauvais = [], []
    for t in extraire(texte):
        if t.valide:
            bons.append(ct.AppelOutil(id=str(numeroter()), nom=t.nom,
                                      arguments=dict(t.arguments)))
        else:
            mauvais.append(t)
    return bons, mauvais


# ============================================================================
# Répondre — ce qu'on réécrit AU modèle
# ============================================================================
def resultat_texte(id_appel: str, res: ct.Resultat) -> str:
    """Un résultat, dans L'ENVELOPPE QUE LE MODÈLE ATTEND — MCP, JSON-RPC 2.0.

    Repris de la version archivée (`archive/copilot_mcp.py`, `trame_resultat`),
    qui a tourné en séance. On lui parle MCP pour demander ; lui répondre en
    prose — « [résultat #1] fait » — le fait sortir du protocole au moment
    précis où il faut qu'il y reste, et il enchaîne alors en commentant au lieu
    d'appeler la suite.

    **Une erreur voyage comme un RÉSULTAT `isError`, jamais comme une erreur
    JSON-RPC.** L'argument est celui de l'archive, et il est juste : une erreur
    de protocole dit « je n'ai pas compris ta trame », un résultat en erreur
    dit « j'ai compris, et voilà pourquoi ça n'a pas marché ». C'est la seconde
    qu'on veut — elle laisse au modèle de quoi corriger son appel, alors que la
    première ne lui laisse que le doute.

    Il DIT toujours quelque chose, y compris sur un refus (invariant 4) : sans
    résultat, le modèle enchaîne en supposant que ça a marché.
    """
    if res.ok:
        corps = res.texte or "fait"
        if res.pieces:
            corps += f" ({len(res.pieces)} pièce(s) jointe(s) à ce message)"
        erreur = ""
    else:
        corps, erreur = "", (res.motif or "refusé")
    trame = {"jsonrpc": VERSION_RPC, "id": id_appel,
             "result": {"content": [{"type": "text",
                                     "text": erreur or corps}],
                        "isError": bool(erreur)}}
    return json.dumps(trame, ensure_ascii=False)


def erreur_texte(t: Trame) -> str:
    """Ce qu'on répond à une trame qu'on n'a pas su lire.

    **SANS ÉCRIRE LES MARQUES.** Elles y figuraient en clair — « Réécris
    l'appel entre <<<TOOLCALL et TOOLCALL>>> ». Si le modèle reprenait la
    formule dans sa réponse, l'extraction y voyait une zone, dont le contenu
    était « et » : une nouvelle trame fautive, donc une nouvelle correction.
    Le message s'auto-alimentait.

    Et il était son propre contre-exemple : il enseigne « n'écris ces marques
    QUE pour appeler » en les écrivant pour autre chose.
    """
    return (f"[trame illisible] {t.erreur}. Réécris l'appel dans un bloc "
            "d'appel d'outil, en JSON valide, avec « name » et « arguments ». "
            "Les marques du bloc sont celles de la consigne du début.")


def lot(resultats: Sequence[tuple[str, ct.Resultat]],
        max_par_message: int = 3, porter=None) -> Iterator[tuple[str, list]]:
    """Regroupe les résultats en messages. Rend `(texte, pièces du message)`.

    `porter(res) -> Resultat` prépare chaque résultat AU MOMENT où son message
    se compose — le connecteur y joint ses images, y glisse ses pièces de
    texte, y nomme ce qui n'a pas pu partir. Après, jamais avant : les pièces
    se posent sur le composeur, donc pour le message qui part, pas pour les
    suivants. Un générateur, pour la même raison.

    Un aller-retour coûte 11 à 16 secondes chez un connecteur textuel :
    grouper n'est pas une optimisation, c'est le contrat (§ 7.1). La borne
    existe parce que certaines consoles limitent les pièces par message.

    **LES PIÈCES SORTENT AVEC LE TEXTE QUI LES ANNONCE**, et c'est le sens de
    ce changement. On ne rendait que le texte ; l'appelant l'envoyait, et les
    pièces des résultats restaient où elles étaient — nulle part. Le cadre
    disait « écran joint » et l'image ne partait jamais.

    Constaté en séance, dans la bouche du modèle lui-même :

        « Je n'ai reçu que l'indication qu'un écran est joint, pas son
          contenu visuel ; je redemande la capture. »

    Il redemandait, on lui renvoyait la même promesse vide, et le tour
    tournait en rond jusqu'au plafond de relances.

    Les rendre séparément ne suffirait pas : le regroupement décide QUELLES
    pièces vont avec QUEL message, et cette correspondance ne se reconstitue
    pas de l'extérieur sans refaire le découpage — donc sans risquer de le
    refaire autrement.
    """
    tampon: list[str] = []
    pieces: list = []
    for id_appel, res in resultats:
        if porter is not None:
            res = porter(res)
        tampon.append(resultat_texte(id_appel, res))
        pieces.extend(getattr(res, "pieces", None) or ())
        if len(tampon) >= max_par_message:
            yield "\n".join(tampon), pieces
            tampon, pieces = [], []
    if tampon:
        yield "\n".join(tampon), pieces


def _borner(t: str, n: int) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


__all__ = ["MARQUE_DEBUT", "MARQUE_FIN", "MARQUES", "VERSION_RPC", "CONSIGNE",
           "Trame", "catalogue_texte", "catalogue_json", "consigne", "extraire",
           "complet", "lire", "appels", "resultat_texte", "erreur_texte", "lot"]
