#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 2 — la grammaire par appel.

Critères du plan (`docs/plan_dev_etages.md`) :

  • `grammaire_pour(contexte)` : intersection des CINQ facteurs (socle × attendu
    × mode × capacités backend × interrupteurs UI × cerveau) ;
  • énumération des poignées (pièces, fichiers, champs/valeurs, sujets,
    événements) ;
  • arguments LIBRES réservés aux seuls débouchés voix (ask/explain) ;
  • golden tests `contexte → grammaire attendue` ;
  • tests NÉGATIFS par construction — un chemin non listé, une valeur hors
    options, un outil coupé doivent être INEXPRIMABLES, vérifié en parsant des
    sorties interdites contre la grammaire générée.

    python tests/etage2_grammaire.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_outils as mo
import micro_grammaire as mg
from micro_grammaire import Contexte, grammaire_pour, outils_permis, accepte

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def appel(outil, arguments=None, pourquoi=None):
    """Une directive JSON telle que le modèle l'émettrait — ordre des clés fixe.
    `pourquoi` est omis par défaut (le champ est désormais éteint côté grammaire)."""
    d = {"outil": outil, "arguments": arguments or {}}
    if pourquoi is not None:
        d["pourquoi"] = pourquoi
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def _appel_legacy(outil, arguments=None, pourquoi="x"):
    return json.dumps({"outil": outil, "arguments": arguments or {},
                       "pourquoi": pourquoi}, ensure_ascii=False,
                      separators=(",", ":"))


print("=" * 72)
print("ÉTAGE 2 — la grammaire par appel")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) l'invariant du catalogue : arg LIBRE ⇒ débouché VOIX (§ H.1) ---")
cas("le catalogue livré est sain", not mo.valider_catalogue())
cas("ask/explain portent bien un argument libre",
    mo.OUTILS["ask"]["args"]["texte"]["type"] == "libre"
    and mo.OUTILS["ask"].get("voix"))
faux = {"flux.bidon": {"args": {"texte": {"type": "libre", "requis": True}}}}
pbs = mo.valider_catalogue(faux)
cas("un arg libre sur un outil SANS voix est REFUSÉ", any("H.1" in p for p in pbs),
    detail=str(pbs))
faux2 = {"x": {"args": {"a": {"type": "poignee", "source": "licorne"}}}}
cas("une source de poignée inconnue est refusée",
    any("source" in p for p in mo.valider_catalogue(faux2)))

# ---------------------------------------------------------------------------
print("\n--- 2) facteur 2 : « attendu » borne le socle ---")
ctx = Contexte(attendu=["flux.permission", "fin"])
egal("seuls les outils attendus survivent",
     outils_permis(ctx), ["flux.permission", "fin"])
cas("un outil hors attendu n'apparaît pas",
    "fichiers.joindre" not in outils_permis(ctx))

print("\n--- 3) facteur 3 : le mode restreint encore ---")
ctx = Contexte(attendu=["flux.permission", "fin", "appli.aide"],
               mode_outils=["flux.permission", "fin"], sujets=["confidentialite"])
egal("le mode retire ce qu'il n'expose pas",
     outils_permis(ctx), ["flux.permission", "fin"])

print("\n--- 4) facteur 4 : capacités du backend (§ F.5) ---")
base = dict(attendu=["presse_papier.joindre_image", "fin"])
cas("sans vision côté backend, joindre_image DISPARAÎT",
    "presse_papier.joindre_image" not in
    outils_permis(Contexte(**base, capacites_backend=["arbitrage"])))
cas("…et réapparaît si le backend voit",
    "presse_papier.joindre_image" in
    outils_permis(Contexte(**base, capacites_backend=["arbitrage", "vlm_general"])))
cas("capacités non précisées = tout permis",
    "presse_papier.joindre_image" in outils_permis(Contexte(**base)))

print("\n--- 5) facteur 5 : un interrupteur UI coupe l'outil ---")
ctx = Contexte(attendu=["flux.permission", "fin"],
               outils_ui={"flux.permission": {"actif": False}})
egal("outil désactivé au catalogue → retiré", outils_permis(ctx), ["fin"])

print("\n--- 6) facteur 6 : la règle ne s'applique pas à ce cerveau (§ O.1) ---")
ctx = Contexte(attendu=["flux.permission", "fin"],
               cerveaux_regle=["claude"], cerveau_actif="copilot")
egal("cerveau hors liste ⇒ RIEN n'est proposé", outils_permis(ctx), [])
ctx = Contexte(attendu=["flux.permission", "fin"],
               cerveaux_regle=["claude"], cerveau_actif="claude")
cas("cerveau dans la liste ⇒ la règle vaut", outils_permis(ctx))

# ---------------------------------------------------------------------------
print("\n--- 7) disponibilité des poignées : pas de valeur ⇒ pas d'outil ---")
cas("fichiers.joindre disparaît si AUCUN fichier candidat",
    "fichiers.joindre" not in
    outils_permis(Contexte(attendu=["fichiers.joindre", "fin"], fichiers=[])))
cas("…et revient dès qu'il y a un candidat",
    "fichiers.joindre" in
    outils_permis(Contexte(attendu=["fichiers.joindre", "fin"],
                           fichiers=["rapport-mars.pdf"])))
cas("set disparaît si aucun champ ne porte d'options",
    "set" not in outils_permis(Contexte(attendu=["set", "fin"], champs=[])))
cas("une poignée FACULTATIVE vide n'élimine pas l'outil",
    "flux.transmettre" in
    outils_permis(Contexte(attendu=["flux.transmettre", "fin"], pieces=[])))

# ---------------------------------------------------------------------------
print("\n--- 8) golden : contexte → grammaire ATTENDUE (au caractère près) ---")
ATTENDU = (
    'root ::= "{" ws appel ws "}"\n'
    'appel ::= appel-flux-permission | appel-fin\n'
    'appel-flux-permission ::= "\\"outil\\"" ws ":" ws "\\"flux.permission\\"" '
    'ws "," ws "\\"arguments\\"" ws ":" ws "{" "\\"decision\\"" ws ":" ws '
    '("\\"accorder\\"" | "\\"refuser\\"" | "\\"demander\\"") "}"\n'
    'appel-fin ::= "\\"outil\\"" ws ":" ws "\\"fin\\"" ws "," ws '
    '"\\"arguments\\"" ws ":" ws "{" "}"\n'
    + mg.WS + "\n")
produite = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]))
cas("la grammaire par défaut (sans pourquoi) est exactement celle attendue",
    produite == ATTENDU, detail="voir diff ci-dessous")
if produite != ATTENDU:
    print("    --- produite ---")
    print(produite)

# pourquoi est ÉTEINT par défaut (latence CPU) mais ACTIVABLE.
cas("le défaut n'émet aucun pourquoi",
    "pourquoi" not in grammaire_pour(Contexte(attendu=["fin"])))
g_pq = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]), pourquoi=True)
cas("pourquoi=True ré-ajoute le champ ET sa règle bornée à 48",
    "pourquoi ::=" in g_pq and "){0,48}" in g_pq
    and accepte(g_pq, appel("fin", pourquoi="ok")))

# ---------------------------------------------------------------------------
print("\n--- 9) l'oracle : sortie valide acceptée, malformée non ; pourquoi activable ---")
g = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]))
cas("directive permission valide acceptée",
    accepte(g, appel("flux.permission", {"decision": "accorder"})))
cas("directive fin valide acceptée", accepte(g, appel("fin")))
cas("JSON malformé (accolade en trop) rejeté",
    not accepte(g, appel("fin") + "}"))
cas("par défaut, un pourquoi EN TROP est rejeté (champ hors grammaire)",
    not accepte(g, appel("fin", pourquoi="x")))
# activation : pourquoi=True inverse la contrainte.
gpq = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]), pourquoi=True)
cas("pourquoi=True : le champ est accepté", accepte(gpq, appel("fin", pourquoi="parce")))
cas("pourquoi=True : l'omettre est alors rejeté", not accepte(gpq, appel("fin")))

# ---------------------------------------------------------------------------
print("\n--- 10) NÉGATIF : un outil coupé est INEXPRIMABLE ---")
g = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]))
cas("appeler un outil hors attendu ne parse pas",
    not accepte(g, appel("fichiers.joindre", {"fichier": "x.pdf"})))
cas("…et son nom n'apparaît nulle part dans la grammaire",
    '"fichiers.joindre"' not in g and "fichiers-joindre" not in g)
cas("un outil inventé ne parse pas",
    not accepte(g, appel("rm_rf", {})))

print("\n--- 11) NÉGATIF : un fichier non énuméré est INEXPRIMABLE ---")
g = grammaire_pour(Contexte(attendu=["fichiers.joindre", "fin"],
                            fichiers=["rapport-mars.pdf", "budget.xlsx"]))
cas("un fichier de la liste courte est accepté",
    accepte(g, appel("fichiers.joindre", {"fichier": "rapport-mars.pdf"})))
cas("un fichier HORS liste est rejeté (pas d'hallucination de chemin)",
    not accepte(g, appel("fichiers.joindre", {"fichier": "/etc/shadow"})))
cas("…y compris un nom plausible mais absent",
    not accepte(g, appel("fichiers.joindre", {"fichier": "rapport-avril.pdf"})))

print("\n--- 12) NÉGATIF : une valeur hors options est INEXPRIMABLE (set) ---")
g = grammaire_pour(Contexte(
    attendu=["set", "fin"],
    champs=[{"id": "confidentialite", "options": ["rgpd", "sante"]},
            {"id": "voix_etapes", "options": ["off", "essentiel", "tout"]}]))
cas("un couple champ/valeur licite est accepté",
    accepte(g, appel("set", {"champ": "confidentialite", "valeur": "sante"})))
cas("une valeur hors des options DU champ est rejetée",
    not accepte(g, appel("set", {"champ": "confidentialite", "valeur": "public"})))
cas("croiser la valeur d'un AUTRE champ est rejeté",
    not accepte(g, appel("set", {"champ": "confidentialite", "valeur": "essentiel"})))
cas("un champ inexistant est rejeté",
    not accepte(g, appel("set", {"champ": "mot_de_passe", "valeur": "1234"})))

print("\n--- 13) NÉGATIF : le texte LIBRE n'existe que pour la voix (§ H.1) ---")
g = grammaire_pour(Contexte(attendu=["ask", "fin"]))
cas("ask accepte un texte libre (exception voix)",
    accepte(g, appel("ask", {"texte": "Tu veux que je lise le plus récent ?"})))
g2 = grammaire_pour(Contexte(attendu=["flux.permission", "fin"]))
cas("hors voix, aucune règle « libre » n'est même émise", "libre ::=" not in g2)

print("\n--- 14) poignée facultative : présente OU absente, jamais autre chose ---")
g = grammaire_pour(Contexte(attendu=["flux.transmettre", "fin"],
                            pieces=["pp_texte_courant"]))
cas("transmettre en joignant une pièce listée : accepté",
    accepte(g, appel("flux.transmettre", {"piece": "pp_texte_courant"})))
cas("transmettre sans rien joindre : accepté",
    accepte(g, appel("flux.transmettre")))
cas("transmettre une pièce non listée : rejeté",
    not accepte(g, appel("flux.transmettre", {"piece": "capture_fantome"})))

# ---------------------------------------------------------------------------
print("\n--- 15) rien d'exprimable ⇒ règle INERTE, pas grammaire vide ---")
inexprimable = False
try:
    grammaire_pour(Contexte(attendu=["fichiers.joindre"], fichiers=[]))
except mg.GrammaireInexprimable:
    inexprimable = True
cas("une exigence sans poignée lève GrammaireInexprimable", inexprimable)

# ---------------------------------------------------------------------------
print("\n--- 16) bonus : la grammaire compile aussi sous llama.cpp (si présent) ---")
try:
    from llama_cpp import LlamaGrammar
    essais = [
        grammaire_pour(Contexte(attendu=["flux.permission", "fin"])),
        grammaire_pour(Contexte(attendu=["set", "fin"],
                                champs=[{"id": "c", "options": ["a", "b"]}])),
        grammaire_pour(Contexte(attendu=["fichiers.joindre", "ask", "fin"],
                                fichiers=["r.pdf"])),
    ]
    compilent = True
    for gg in essais:
        try:
            LlamaGrammar.from_string(gg, verbose=False)
        except Exception as e:                       # noqa: BLE001
            compilent = False
            print(f"    llama.cpp refuse : {e}")
    cas("les grammaires émises sont acceptées par le parseur GBNF de llama.cpp",
        compilent)
except ImportError:
    print("    (llama-cpp-python absent — contrôle sauté, sans incidence)")

# ---------------------------------------------------------------------------
print("\n--- 17) aucune inférence lourde chargée ---")
lourdes = [m for m in ("torch", "faster_whisper", "sounddevice") if m in sys.modules]
cas("le banc de l'étage 2 tourne sans modèle ni audio",
    not lourdes, detail=str(lourdes))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 2 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 2 : tous les critères passent")
print("OK")
