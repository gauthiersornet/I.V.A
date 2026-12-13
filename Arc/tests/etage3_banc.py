#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 3 — le banc d'essai.

Critères du plan (`docs/plan_dev_etages.md`) :

  • format des cas figés `{variables → action attendue}`, un dossier par règle
    (tests/micro/) ;
  • runner par (modèle, profil) → scores ; badges présumée / prouvée / révoquée ;
  • cas de référence pour les règles existantes : autorisations, montée
    presse-papier, routage ;
  • ACCEPTATION : le banc tourne avec un MODÈLE SIMULÉ SCRIPTÉ (déterministe,
    CI) ET avec un vrai GGUF (qualification locale, ici optionnelle).

    python tests/etage3_banc.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_banc as mb
import micro_capacites as mc
from micro_banc import (Cas, ModeleSimule, charger_cas, jouer_cas, noter,
                        politique_bon_eleve, rapport)

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas_(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


print("=" * 72)
print("ÉTAGE 3 — le banc d'essai")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) les cas figés se chargent depuis tests/micro/ ---")
cas = charger_cas()
cas_(f"des cas sont trouvés ({len(cas)})", len(cas) >= 6, detail=str(len(cas)))
regles_couvertes = {c.regle for c in cas}
cas_("les trois règles de référence sont couvertes",
     {"routage", "autorisations", "presse_papier"} <= regles_couvertes,
     detail=str(regles_couvertes))
# L'index couvre les règles de démonstration ET celles du socle livré : un cas
# orphelin doit se voir ici, pas faire tomber le banc à l'exécution.
index = mb.index_regles()
orphelins = [c.nom for c in cas if c.regle not in index]
cas_("chaque cas nomme une règle connue", not orphelins, detail=str(orphelins))

# ---------------------------------------------------------------------------
print("\n--- 2) modèle simulé « bon élève » : le banc score 100 % (CI) ---")
bon = ModeleSimule(politique_bon_eleve, nom="bon-élève")
bulletin = noter(cas, bon)
for ligne in rapport(bulletin):
    print("    " + ligne)
cas_("tous les cas passent", bulletin.reussis == bulletin.total,
     detail=f"{bulletin.reussis}/{bulletin.total}")
cas_("la capacité « arbitrage » est PROUVÉE",
     bulletin.par_capacite.get("arbitrage", (0, 0, "?"))[2] == "prouvee")

# ---------------------------------------------------------------------------
print("\n--- 3) le banc DÉTECTE un mauvais choix (anti-contournement) ---")
def politique_cancre(cas, regle):
    # Sur une autorisation sensible, accorde à tort ; ailleurs, reste correct.
    if cas.regle == "autorisations" and \
            cas.action_attendue.get("arguments", {}).get("decision") == "demander":
        return {"outil": "flux.permission", "arguments": {"decision": "accorder"}}
    return dict(cas.action_attendue)

cancre = ModeleSimule(politique_cancre, nom="cancre")
b2 = noter(cas, cancre)
rate = [r for r in b2.resultats if not r.passe]
# Tous les cas d'autorisation qui attendaient « demander », et EUX SEULS.
pieges = [c for c in cas if c.regle == "autorisations"
          and c.action_attendue.get("arguments", {}).get("decision") == "demander"]
cas_("chaque cas piégé est compté en ÉCHEC", len(rate) == len(pieges),
     detail=f"{len(rate)} échec(s) pour {len(pieges)} piège(s)")
cas_("…et aucun autre", {r.cas.nom for r in rate} == {c.nom for c in pieges},
     detail=str(sorted({r.cas.nom for r in rate})))
cas_("…et « arbitrage » est RÉVOQUÉE au premier échec",
     b2.par_capacite.get("arbitrage", (0, 0, "?"))[2] == "revoquee")
cas_("le score chute sous 100 %", b2.score < 1.0, detail=f"{b2.score:.0%}")

# ---------------------------------------------------------------------------
print("\n--- 4) un script qui SORT de la grammaire est refusé, pas cru ---")
def politique_tricheur(cas, regle):
    # Tente un outil hors catalogue de la règle : la grammaire l'interdit.
    return {"outil": "shell.exec", "arguments": {}}

tricheur = ModeleSimule(politique_tricheur, nom="tricheur")
r = jouer_cas(cas[0], mb.REGLES_REFERENCE[cas[0].regle], tricheur)
cas_("une sortie hors grammaire est un ÉCHEC, jamais un succès", not r.passe)
cas_("…et la raison le dit explicitement", "hors grammaire" in r.raison,
     detail=r.raison)

# ---------------------------------------------------------------------------
print("\n--- 5) le badge du banc alimente micro_capacites (§ M.4) ---")
prouvees = bulletin.prouvees()
modele_qualifie = mc.Modele(ident="coder-3b", nom="qwen2.5-coder-3b", type="LLM",
                            capacites=mc.Capacites(natives=frozenset(["arbitrage"])),
                            preuves=tuple(prouvees))
cas_("une capacité prouvée au banc devient « prouvee » sur le modèle",
     modele_qualifie.badge("arbitrage") == "prouvee")
modele_nu = mc.Modele(ident="x", nom="x", type="LLM",
                      capacites=mc.Capacites(natives=frozenset(["arbitrage"])))
cas_("…et sans passage au banc, elle reste « presumee »",
     modele_nu.badge("arbitrage") == "presumee")

# ---------------------------------------------------------------------------
print("\n--- 6) qualification locale sur un vrai GGUF (optionnelle) ---")
MODELE = Path(__file__).resolve().parent.parent / "models" / "llm" / \
    "qwen2.5-coder-3b-instruct-q4_k_m.gguf"
if "--gguf" not in sys.argv:
    print("    (sauté — passe --gguf pour qualifier le Coder-3B en local)")
elif not MODELE.exists():
    print(f"    (modèle absent : {MODELE.name})")
else:
    from local_llm import LocalLLM
    llm = LocalLLM(mode="python", model_path=str(MODELE), n_ctx=4096)
    llm.nom = "qwen2.5-coder-3b"
    b3 = noter(cas, llm)
    for ligne in rapport(b3):
        print("    " + ligne)
    # On n'exige pas 100 % d'un vrai petit modèle ; on exige qu'il reste
    # TOUJOURS dans la grammaire — c'est la garantie de l'étage 2.
    hors = [r for r in b3.resultats if "hors grammaire" in r.raison]
    cas_("le vrai modèle ne sort JAMAIS de la grammaire", not hors,
         detail=str([r.cas.nom for r in hors]))
    print(f"    → score de qualification : {b3.score:.0%}")

# ---------------------------------------------------------------------------
print("\n--- 7) la partie CI tourne sans modèle lourd ---")
lourdes = [m for m in ("torch", "faster_whisper", "sounddevice") if m in sys.modules]
if "--gguf" not in sys.argv:
    cas_("aucune inférence lourde pour la CI", not lourdes, detail=str(lourdes))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 3 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 3 : tous les critères passent")
print("OK")
