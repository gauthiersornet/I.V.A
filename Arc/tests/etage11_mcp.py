#!/usr/bin/env python3
"""
Acceptation du canal MCP simulé — étage 11. Aucun réseau, aucun Copilot.

Le module se teste entièrement hors ligne : des trames entrent, des trames
sortent, et la seule chose qui compte est vérifiable ligne à ligne — QUE
REFUSE-T-ON. Un canal dont on n'a pas mesuré les refus est un canal dont on ne
connaît pas la surface d'attaque.

Ce qu'on vérifie, dans l'ordre d'importance :

  • le catalogue n'expose QUE des outils arbitrables — un catalogue est une
    invitation, et on n'invite pas à ce qui exige une signature humaine ;
  • un nom d'outil inventé est refusé ;
  • une POIGNÉE inventée est refusée — c'est le cœur : la grammaire du
    micro-LLM rendait l'écart inexprimable, ici on ne peut que refuser de
    l'exécuter, et il faut donc le faire sans exception ;
  • une trame illisible est ignorée, jamais devinée ;
  • une erreur revient comme RÉSULTAT en erreur, pas comme erreur de
    protocole — le modèle doit pouvoir corriger son appel.

    python tests/etage11_mcp.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_mcp as cm
import micro_outils as mo

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def bloc(trame: dict) -> str:
    # Le canal d'appel est le DÉLIMITEUR, plus le bloc ```json : celui-ci ne
    # distinguait pas un ordre d'un exemple cité, et « montre-moi une trame
    # tools/call » partait à l'exécution.
    return "%s\n%s\n%s" % (cm.MARQUE_DEBUT,
                           json.dumps(trame, ensure_ascii=False),
                           cm.MARQUE_FIN)


def appel(nom, arguments=None, id=1) -> dict:
    return {"jsonrpc": "2.0", "id": id, "method": "tools/call",
            "params": {"name": nom, "arguments": arguments or {}}}


print("=" * 72)
print("CANAL MCP SIMULÉ — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le catalogue : ce qu'on accepte de montrer —")
cat = cm.catalogue()
noms = {t["name"] for t in cat["result"]["tools"]}
egal("c'est bien une réponse JSON-RPC", cat["jsonrpc"], "2.0")
cas("il y a des outils", len(noms) > 0)
cas("aucun outil d'exécution n'est exposé",
    all(mo.risque(n) in cm.RISQUES_EXPOSABLES for n in noms),
    detail=str([n for n in noms if mo.risque(n) not in cm.RISQUES_EXPOSABLES]))
cas("« dictee.armer_clavier » (execution) est écarté",
    "dictee.armer_clavier" not in noms)
cas("« flux.transmettre » (lecture) est exposé", "flux.transmettre" in noms)

outil = next(t for t in cat["result"]["tools"] if t["name"] == "appli.aide")
egal("un schéma d'objet est produit", outil["inputSchema"]["type"], "object")
cas("les arguments supplémentaires sont interdits",
    outil["inputSchema"]["additionalProperties"] is False)
cas("une poignée dit qu'elle ne s'invente pas",
    "n'invente jamais" in outil["inputSchema"]["properties"]["sujet"]["description"])
cas("le risque est annoncé dans la description",
    "risque" in outil["description"], detail=outil["description"])

enum_outil = next(t for t in cat["result"]["tools"]
                  if t["name"] == "flux.permission")
cas("un enum devient un enum JSON Schema",
    "enum" in enum_outil["inputSchema"]["properties"]["decision"])

# ----------------------------------------------------------------------------
print("\n— La consigne : ce qu'aucun schéma ne peut dire —")
texte = cm.consigne()
cas("elle donne la forme attendue", "tools/call" in texte)
cas("elle dit que les identifiants ne s'inventent pas",
    "s'inventent pas" in texte)
cas("elle dit que ce qu'il écrit sera EXÉCUTÉ",
    "tes mains" in texte and "exécute" in texte)
cas("elle dit qu'un appel par bloc", "Un appel par bloc" in texte)

# ----------------------------------------------------------------------------
print("\n— Relever les appels dans une réponse —")
reponse = ("Je vais consulter l'aide.\n\n"
           + bloc(appel("appli.aide", {"sujet": "micro"}))
           + "\n\nDis-moi ce que ça donne.")
appels = cm.extraire_appels(reponse)
egal("un appel est relevé", len(appels), 1)
egal("son nom", appels[0].nom, "appli.aide")
egal("ses arguments", dict(appels[0].arguments), {"sujet": "micro"})
egal("son id est conservé pour la corrélation", appels[0].id, 1)

egal("une réponse sans bloc ne rend rien",
     len(cm.extraire_appels("Voici mon analyse, sans appel.")), 0)
egal("un bloc de JSON illisible est IGNORÉ, pas deviné",
     len(cm.extraire_appels("```json\n{ceci n'est pas du json\n```")), 0)
egal("un bloc qui n'est pas un tools/call est ignoré",
     len(cm.extraire_appels(bloc({"jsonrpc": "2.0", "method": "tools/list"}))),
     0)
egal("deux appels dans une réponse sont tous deux relevés",
     len(cm.extraire_appels(bloc(appel("appli.aide", {"sujet": "a"}, 1))
                            + "\n" + bloc(appel("attendre", {"evenement": "x"}, 2)))),
     2)

# ----------------------------------------------------------------------------
print("\n— La validation : c'est ICI que le serveur existe —")
POIGNEES = {"sujet": ["micro", "audio"], "evenement": ["collage"],
            "fichier": ["rapport.md"]}

ok, motif = cm.valider(cm.Appel(1, "appli.aide", {"sujet": "micro"}), cat,
                       POIGNEES)
cas("un appel conforme passe", ok, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "outil.invente", {}), cat, POIGNEES)
cas("un outil inventé est refusé", not ok)
cas("… et le motif le dit", "catalogue" in motif, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "dictee.armer_clavier", {}), cat, POIGNEES)
cas("un outil réel mais NON exposé est refusé aussi", not ok, detail=motif)

# Le cœur du sujet.
ok, motif = cm.valider(cm.Appel(1, "appli.aide", {"sujet": "inventé"}), cat,
                       POIGNEES)
cas("une POIGNÉE inventée est refusée", not ok)
cas("… et le motif nomme ce qui était permis",
    "micro" in motif, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "appli.aide", {}), cat, POIGNEES)
cas("un argument requis manquant est refusé", not ok, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "appli.aide",
                                {"sujet": "micro", "extra": "x"}), cat,
                       POIGNEES)
cas("un argument inconnu est refusé", not ok, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "flux.permission", {"decision": "accorder"}),
                       cat, POIGNEES)
cas("une valeur d'enum permise passe", ok, detail=motif)
ok, motif = cm.valider(cm.Appel(1, "flux.permission", {"decision": "peut-etre"}),
                       cat, POIGNEES)
cas("une valeur hors enum est refusée", not ok, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "appli.aide", {"sujet": 42}), cat, POIGNEES)
cas("un argument non-chaîne est refusé", not ok, detail=motif)

ok, motif = cm.valider(cm.Appel(1, "appli.aide", {"sujet": "micro"}), cat, {})
cas("sans poignée transmise, RIEN ne passe (fail-closed)", not ok,
    detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le tour complet —")
faits = []


def executer(nom, arguments):
    faits.append((nom, arguments))
    return True, f"{nom} exécuté"


trames = cm.traiter(bloc(appel("appli.aide", {"sujet": "micro"})), executer,
                    POIGNEES, cat)
egal("une trame de résultat est produite", len(trames), 1)
egal("elle porte l'id de l'appel", trames[0]["id"], 1)
cas("elle n'est pas en erreur", not trames[0]["result"]["isError"])
egal("l'exécution a bien eu lieu", faits, [("appli.aide", {"sujet": "micro"})])

faits.clear()
trames = cm.traiter(bloc(appel("appli.aide", {"sujet": "inventé"})), executer,
                    POIGNEES, cat)
cas("un appel refusé ne s'exécute PAS", not faits)
cas("… et revient en résultat d'erreur", trames[0]["result"]["isError"])
cas("… avec un motif exploitable par le modèle",
    "transmis" in trames[0]["result"]["content"][0]["text"],
    detail=trames[0]["result"]["content"][0]["text"])


def casser(nom, arguments):
    raise RuntimeError("le geste a échoué")


trames = cm.traiter(bloc(appel("appli.aide", {"sujet": "micro"})), casser,
                    POIGNEES, cat)
cas("un geste qui lève revient en erreur, sans propager",
    trames[0]["result"]["isError"])

# ----------------------------------------------------------------------------
print("\n— Les fichiers échangés —")
with tempfile.TemporaryDirectory() as tmp:
    chemin = cm.ecrire_catalogue(tmp)
    cas("le catalogue s'écrit", Path(chemin).is_file())
    relu = json.loads(Path(chemin).read_text(encoding="utf-8"))
    egal("et se relit tel quel", relu["result"]["tools"][0]["name"],
         cat["result"]["tools"][0]["name"])

    r = cm.ecrire_resultat(tmp, cm.trame_resultat(cm.Appel(7, "x"), "fait"))
    # Trois artefacts, trois extensions, et la distinction n'est pas cosmétique :
    # « .mcp » décrit un serveur, « .call » en demande un outil, un résultat
    # n'est ni l'un ni l'autre. Les confondre rendrait un journal d'audit
    # illisible — on ne saurait plus si une ligne décrit, demande ou rapporte.
    egal("le résultat s'écrit sous son id", Path(r).name, "resultat-7.json")
    cas("… et ne se fait passer ni pour un contrat ni pour un appel",
        not Path(r).name.endswith(".mcp")
        and not Path(r).name.endswith(cm.EXT_APPEL))

# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
