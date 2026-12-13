#!/usr/bin/env python3
"""Le protocole TEXTUEL — parler d'outils à un LLM qui n'en a pas. § 7.2.

Certains cerveaux ont un mécanisme d'appel de fonction ; d'autres n'ont qu'une
zone de saisie. Pour ceux-là, il faut ÉCRIRE la consigne, puis RELIRE les
réponses pour y trouver ce qui ressemble à un appel. Ce fichier porte ce
savoir-faire, et le prête à tout connecteur qui en a besoin — Copilot
aujourd'hui, un connecteur web demain.

**Il n'exécute rien.** Il cadre, il extrait, il valide, il formate. La
responsabilité reste chez le connecteur, l'outillage est mutualisé (§ 7.2) — et
l'absence d'exécuteur ici est une garantie, pas un oubli : une fonction capable
d'exécuter dans une bibliothèque que tout le monde importe serait la seconde
porte que le § 3.5 déclare fatale.

Quatre choses que l'expérience a imposées :

  • **des marques qui n'apparaissent pas dans du texte ordinaire.**
    `<<<TOOLCALL … TOOLCALL>>>` : un modèle qui parle DE l'outil sans vouloir
    l'appeler écrit son nom, pas ces marques-là ;
  • **une zone ouverte et non refermée n'est PAS un appel.** Le texte arrive au
    fil de l'eau ; conclure trop tôt exécute la moitié d'une intention ;
  • **l'`id` est attribué par le CONNECTEUR**, jamais repris du texte. Un
    modèle sans appel de fonction écrit volontiers « 1 » pour tous les appels
    d'une salve, et l'on rendrait trois résultats à la même question ;
  • **ce qu'on n'a pas su lire se DIT.** Une trame mal formée renvoyée en
    silence laisse le modèle croire que son appel a eu lieu (invariant 4).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional, Sequence

from core import contrats as ct

logger = logging.getLogger("core.outils.protocole")

MARQUE_DEBUT = "<<<TOOLCALL"
MARQUE_FIN = "TOOLCALL>>>"
MARQUES = ((MARQUE_DEBUT, MARQUE_FIN),)
VERSION_RPC = "2.0"

# Ce qu'on accepte de lire dans une trame. Tout le reste est ignoré : un modèle
# ajoute volontiers des champs de son cru, et les refuser tout net ferait
# échouer des appels par ailleurs corrects.
_CHAMPS = ("jsonrpc", "id", "method", "params")

CONSIGNE = """\
Tu disposes d'outils. Pour en appeler un, écris EXACTEMENT ceci, seul sur ses
lignes, sans rien autour :

{debut}
{{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
  "params": {{"name": "<nom de l'outil>", "arguments": {{…}}}}}}
{fin}

Règles, et elles comptent :
  • n'invente aucun nom d'outil : seuls ceux du catalogue existent ;
  • un appel par bloc. Tu peux en écrire plusieurs à la suite ;
  • n'écris ces marques QUE pour appeler. Si tu parles d'un outil sans vouloir
    l'utiliser, écris son nom sans les marques ;
  • attends le résultat avant de conclure. Un appel qui échoue te le dira.

Le catalogue :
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


def _arguments(schema: dict) -> str:
    props = (schema or {}).get("properties") or {}
    requis = set((schema or {}).get("required") or ())
    out = []
    for cle, spec in props.items():
        t = (spec or {}).get("type", "")
        out.append(f"{cle}: {t}" + ("" if cle in requis else " ?"))
    return ", ".join(out)


def consigne(outils: Sequence[dict]) -> str:
    """La consigne complète, marques comprises."""
    return CONSIGNE.format(debut=MARQUE_DEBUT, fin=MARQUE_FIN,
                           catalogue=catalogue_texte(outils))


def catalogue_json(outils: Sequence[dict]) -> dict:
    """La même chose au format MCP, pour un serveur qui le réclame."""
    return {"jsonrpc": VERSION_RPC, "id": 0,
            "result": {"tools": [{"name": o.get("nom", ""),
                                  "description": o.get("description", ""),
                                  "inputSchema": o.get("schema") or {},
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
        trames.append(lire(brut))
        i = texte.find(MARQUE_DEBUT, j + len(MARQUE_FIN))
    return trames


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
    if obj.get("method") not in (None, "tools/call"):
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
    """Un résultat, en texte que le modèle relira.

    Il DIT toujours quelque chose, y compris sur un refus (invariant 4) : sans
    résultat, le modèle enchaîne en supposant que ça a marché.
    """
    if res.ok:
        corps = res.texte or "fait"
        if res.pieces:
            corps += f"\n({len(res.pieces)} pièce(s) jointe(s) à ce message)"
        return f"[résultat #{id_appel}] {corps}"
    return f"[refusé #{id_appel}] {res.motif or 'refusé'}"


def erreur_texte(t: Trame) -> str:
    """Ce qu'on répond à une trame qu'on n'a pas su lire."""
    return (f"[trame illisible] {t.erreur}. Réécris l'appel entre "
            f"{MARQUE_DEBUT} et {MARQUE_FIN}, avec « name » et « arguments ».")


def lot(resultats: Sequence[tuple[str, ct.Resultat]],
        max_par_message: int = 3) -> Iterator[str]:
    """Regroupe les résultats en messages.

    Un aller-retour coûte 11 à 16 secondes chez un connecteur textuel :
    grouper n'est pas une optimisation, c'est le contrat (§ 7.1). La borne
    existe parce que certaines consoles limitent les pièces par message.
    """
    tampon = []
    for id_appel, res in resultats:
        tampon.append(resultat_texte(id_appel, res))
        if len(tampon) >= max_par_message:
            yield "\n".join(tampon)
            tampon = []
    if tampon:
        yield "\n".join(tampon)


def _borner(t: str, n: int) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


__all__ = ["MARQUE_DEBUT", "MARQUE_FIN", "MARQUES", "VERSION_RPC", "CONSIGNE",
           "Trame", "catalogue_texte", "catalogue_json", "consigne", "extraire",
           "complet", "lire", "appels", "resultat_texte", "erreur_texte", "lot"]
