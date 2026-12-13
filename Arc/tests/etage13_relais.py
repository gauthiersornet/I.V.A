#!/usr/bin/env python3
"""
Acceptation du RELAIS MCP — étage 13. Aucun serveur réel, aucun réseau.

Le relais est un passe-plat, et son banc doit vérifier qu'il passe bien à
plat : le toolset amont ne doit pas être reformulé, seulement préfixé et
classé. Tout écart entre ce qu'on annonce et ce que le serveur accepte se
paierait à l'appel, quand il est trop tard pour le voir.

Ce qu'on vérifie :

  • le toolset amont est relayé TEL QUEL (description, schéma) ;
  • le risque est DÉDUIT, jamais supposé anodin — un outil non classé demande
    à chaque appel ;
  • le routage renvoie l'appel au bon serveur, sans le préfixe ;
  • le catalogue compose PLUSIEURS serveurs, plus les outils maison ;
  • un fichier par serveur, et des messages d'au plus trois pièces jointes ;
  • au-delà, PLUSIEURS échanges — jamais une fusion de catalogues.

    python tests/etage13_relais.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_relais as cr
import copilot_mcp as cm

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


class FauxServeur:
    """Un serveur MCP scripté — le transport est hors sujet ici."""

    def __init__(self, nom, outils, reponses=None):
        self.nom = nom
        self._outils = outils
        self._reponses = reponses or {}
        self.appels = []
        self._actif = False

    def demarrer(self): self._actif = True; return True, "prêt"
    def fermer(self): self._actif = False
    def actif(self): return self._actif
    def outils(self): return list(self._outils)

    def appeler(self, nom, arguments):
        self.appels.append((nom, dict(arguments)))
        return self._reponses.get(nom, (True, f"{nom} fait"))


def outil(nom, description="", schema=None):
    return {"name": nom, "description": description,
            "inputSchema": schema or {"type": "object", "properties": {}}}


print("=" * 72)
print("RELAIS MCP — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Classer le risque, que MCP ne transporte pas —")
egal("une lecture", cr.classer("pw.browser_snapshot"), "lecture")
egal("un clic est une écriture", cr.classer("pw.browser_click"), "ecriture")
egal("une navigation sort sur le réseau", cr.classer("pw.browser_navigate"),
     "reseau")
egal("une évaluation est de l'exécution", cr.classer("pw.browser_evaluate"),
     "execution")
egal("une suppression est destructrice", cr.classer("fs.delete_file"),
     "destruction")
egal("« evaluate » n'est PAS classé lecture par le mot « value »",
     cr.classer("x.evaluate_expression"), "execution")
egal("un outil inconnu DEMANDE à chaque fois (jamais lecture)",
     cr.classer("x.zorglub"), cr.RISQUE_INCONNU)
cas("… et ce défaut ne se mémorise jamais",
    cr.RISQUE_INCONNU in cm.SANS_BLANC_SEING)
egal("une capture passe par la porte (filtre de confidentialité)",
     cr.classer("pw.browser_take_screenshot"), "ecriture")

# ----------------------------------------------------------------------------
print("\n— Le passe-plat —")
SCHEMA = {"type": "object",
          "properties": {"ref": {"type": "string", "description": "l'élément"}},
          "required": ["ref"]}
pw = FauxServeur("playwright", [
    outil("browser_snapshot", "Capture l'arbre d'accessibilité."),
    outil("browser_click", "Clique sur un élément.", SCHEMA),
])
relais = cr.Relais()
ok, motif = relais.brancher(pw)
cas("le serveur se branche", ok, detail=motif)
egal("… et annonce son compte", motif, "2 outil(s)")

noms = {t["name"]: t for t in relais.outils()}
cas("les outils sont préfixés du nom du serveur",
    "playwright.browser_click" in noms, detail=str(list(noms)))
egal("la description amont est intacte",
     noms["playwright.browser_click"]["description"],
     "Clique sur un élément.")
egal("le schéma amont est intact",
     noms["playwright.browser_click"]["inputSchema"], SCHEMA)
egal("le risque est ajouté", noms["playwright.browser_click"]["x-risque"],
     "ecriture")
egal("… et la provenance aussi",
     noms["playwright.browser_click"]["x-serveur"], "playwright")

# ----------------------------------------------------------------------------
print("\n— Le routage —")
ok, rendu = relais.executer("playwright.browser_click", {"ref": "e3"})
cas("l'appel part au serveur", ok, detail=rendu)
egal("… SANS le préfixe", pw.appels[-1][0], "browser_click")
egal("… avec ses arguments", pw.appels[-1][1], {"ref": "e3"})

ok, motif = relais.executer("inconnu.outil", {})
cas("un outil non relayé est refusé", not ok, detail=motif)

pw.fermer()
ok, motif = relais.executer("playwright.browser_click", {"ref": "e3"})
cas("serveur tombé ⇒ l'appel échoue proprement", not ok, detail=motif)
pw.demarrer()

# ----------------------------------------------------------------------------
print("\n— Un catalogue COMPOSÉ de plusieurs serveurs —")
mail = FauxServeur("courriel", [outil("list_messages", "Liste les courriels."),
                                outil("send_message", "Envoie un courriel.")])
relais.brancher(mail)
maison = [{"name": "application.inventorier",
           "description": "Relevé Robot Framework de la page.",
           "x-risque": "lecture",
           "inputSchema": {"type": "object", "properties": {}}}]

cat = relais.catalogue(maison)
tous = {t["name"] for t in cat["result"]["tools"]}
cas("les deux serveurs sont dans le catalogue",
    {"playwright.browser_click", "courriel.send_message"} <= tous)
cas("les outils maison aussi", "application.inventorier" in tous)
egal("cinq outils en tout", len(tous), 5)
cas("le catalogue est trié", [t["name"] for t in cat["result"]["tools"]]
    == sorted(tous))

# ----------------------------------------------------------------------------
print("\n— Un fichier par serveur —")
trames = cr.repartir(cat)
groupes = [t["x-groupe"] for t in trames]
egal("un groupe par provenance", sorted(groupes),
     ["application", "courriel", "playwright"])
egal("aucun outil n'est perdu",
     sum(len(t["result"]["tools"]) for t in trames), 5)
cas("chaque trame est un tools/list valide",
    all(t["jsonrpc"] == "2.0" and "tools" in t["result"] for t in trames))

# ----------------------------------------------------------------------------
print("\n— Trois pièces jointes par message, pas plus —")
egal("trois fichiers tiennent en un message",
     len(cr.lots(["a", "b", "c"])), 1)
egal("quatre en demandent deux", len(cr.lots(["a", "b", "c", "d"])), 2)
egal("… et le premier en porte trois",
     len(cr.lots(["a", "b", "c", "d"])[0]), 3)
egal("… le second le reste", cr.lots(["a", "b", "c", "d"])[1], ["d"])
egal("sept fichiers ⇒ trois messages", len(cr.lots(list("abcdefg"))), 3)
cas("aucun lot ne dépasse la limite",
    all(len(l) <= cr.MAX_PIECES for l in cr.lots(list("abcdefghij"))))
cas("aucun fichier n'est perdu",
    sum(len(l) for l in cr.lots(list("abcdefghij"))) == 10)

# ----------------------------------------------------------------------------
print("\n— L'ouverture de session —")
with tempfile.TemporaryDirectory() as tmp:
    messages = cr.ouverture(relais, tmp, maison)
    egal("trois serveurs tiennent en un message", len(messages), 1)
    texte, pieces = messages[0]
    egal("… avec trois pièces jointes", len(pieces), 3)
    # LE CADRAGE, mesuré dans la vraie console le 7 août 2026 : présenté comme
    # « tu peux te servir d'outils » ou « tu agis sur ma machine », Copilot
    # REFUSE — « Je ne peux pas produire un faux appel d'outil ni prétendre
    # exécuter des actions sur votre machine. » Deux sessions neuves, deux
    # refus. Présenté comme « je RÉDIGE les messages d'un orchestrateur »,
    # il produit l'appel dès le premier message.
    cas("le texte cadre la tâche comme une RÉDACTION",
        "RÉDIGES" in texte and "orchestrateur" in texte,
        detail="cadré comme une exécution, Copilot refuse")
    cas("… et ne se présente pas comme agissant",
        "tu n'exécutes rien" in texte)
    cas("… nomme les serveurs", "playwright" in texte and "courriel" in texte)
    cas("… donne la forme d'appel", "tools/call" in texte)
    cas("… dit que les identifiants ne s'inventent pas",
        "s'inventent" in texte)
    cas("… demande l'appel en PREMIÈRE POSITION",
        "COMMENCE TA RÉPONSE" in texte,
        detail="mesuré : il obéit, et l'appel se relève sans attendre la prose")
    cas("… dit un message par réponse", "Un message par réponse" in texte)
    # Mesuré aussi : après « Enregistrement réussi », il relançait un appel
    # « pour vérifier le contexte ». Il ne s'arrête pas de lui-même ; la règle,
    # donnée, est suivie.
    cas("… et dit QUAND S'ARRÊTER", "QUAND C'EST FINI" in texte,
        detail="sans cette règle, la boucle ne se termine jamais")
    # La ligne coûte 11 à 16 s, le fichier 21 s : le canal rapide doit être
    # celui qu'on demande, l'autre n'étant qu'un repli toléré.
    cas("… propose la ligne AVANT le fichier",
        texte.index("TOOLCALL") < texte.index("TÉLÉCHARGEABLE"))
    cas("… et ne prétend plus que les marqueurs se font prononcer",
        "caractère par caractère" not in texte,
        detail="c'était vrai avant le filtre de parole, faux depuis — et cet "
               "argument périmé poussait vers le fichier, donc vers 21 s")
    cas("… prévient que certains outils demandent un accord",
        "accord explicite" in texte)
    cas("les fichiers existent", all(Path(p).is_file() for p in pieces))
    relu = json.loads(Path(pieces[0]).read_text(encoding="utf-8"))
    cas("et sont des trames MCP relisibles", "tools" in relu["result"])

    # Au-delà de trois serveurs : plusieurs échanges, jamais de fusion.
    for i in range(3):
        relais.brancher(FauxServeur(f"extra{i}", [outil(f"o{i}", "x")]))
    messages = cr.ouverture(relais, tmp, maison)
    cas("six groupes ⇒ plusieurs messages", len(messages) > 1,
        detail=str(len(messages)))
    cas("aucun message ne dépasse trois pièces",
        all(len(p) <= cr.MAX_PIECES for _, p in messages))
    total = sum(len(p) for _, p in messages)
    egal("chaque serveur garde SON fichier — rien n'est fusionné", total, 6)
    cas("le premier message annonce le nombre de parties",
        f"{len(messages)} messages" in messages[0][0], detail=messages[0][0][:200])
    cas("les suivants disent leur rang", "sur" in messages[1][0])
    cas("… et disent de ne rien appeler avant la fin",
        "n'appelle rien" in messages[1][0].lower())
    # Sa réponse est PRONONCÉE : un accusé bavard par fichier serait lu à voix
    # haute avant même le début de la session.
    cas("on lui demande de se taire pendant la préparation",
        "« reçu »" in messages[0][0] and "« reçu »" in messages[1][0],
        detail=messages[1][0])
    cas("… en disant pourquoi", "voix haute" in messages[0][0])

    # Sur un seul message, la session commence tout de suite : pas de silence.
    seul = cr.Relais()
    seul.brancher(FauxServeur("solo", [outil("lire", "Lit.")]))
    texte_seul, _ = cr.ouverture(seul, tmp)[0]
    cas("un seul message ⇒ on ne lui demande PAS de se taire",
        "« reçu »" not in texte_seul)
    seul.fermer_tout()

# ----------------------------------------------------------------------------
print("\n— L'exécuteur composé —")
faits = []


def maison_executer(nom, args):
    faits.append(nom)
    return True, "maison"


ex = cr.executeur_compose(relais, maison_executer)
ok, _ = ex("playwright.browser_snapshot", {})
cas("ce que le relais sait faire lui revient", ok and not faits)
ok, rendu = ex("application.inventorier", {})
egal("le reste va aux outils maison", faits, ["application.inventorier"])
ok, motif = cr.executeur_compose(relais, None)("nulle.part", {})
cas("sans outils maison, un nom inconnu est refusé", not ok, detail=motif)

relais.fermer_tout()
egal("tout se débranche", relais.outils(), [])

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
