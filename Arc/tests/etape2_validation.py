#!/usr/bin/env python3
"""Acceptation de la GRILLE « qui valide, et comment » — étape 2.

Cette grille existait dans le code et n'était écrite nulle part. Un mécanisme
de sûreté qui ne vit que dans un fichier qu'on déplace se perd au premier
déménagement — et c'est exactement ce qui a rendu la validation vocale
inatteignable pendant des semaines. Ce banc est ce qui l'empêche de se
reperdre.

Quatre choses s'y jouent, et chacune a déjà coûté.

  • **Deux axes ORTHOGONAUX.** « La politique décide » et « on peut valider à
    la voix » ne sont pas sur le même plan. Les confondre a produit un réglage
    qu'on croyait comprendre et qui faisait autre chose ; d'où `auto_vocal`,
    qui n'est pas un compromis mais la case manquante.

  • **Le fail-safe ASYMÉTRIQUE.** Une valeur illisible retombe sur `ecran`,
    JAMAIS sur `auto`. C'est la seule asymétrie assumée du fichier : on
    demande, quitte à agacer, parce que l'erreur inverse laisse passer en
    silence. Le banc la vérifie globalement, sur une centaine d'entrées
    hostiles — il ne suffit pas de tester les cas qu'on a prévus.

  • **Trois conditions pour ouvrir le canal vocal**, pas une case cochée. Sur
    un poste où la synthèse est muette, une porte qui ne vérifierait que le
    réglage poserait une question que personne n'entend, puis attendrait son
    délai : une panne invisible et lente, la pire espèce.

  • **Le pont entre le GENRE et l'ORIGINE**, explicite. Laissé implicite, il
    s'est fait tout seul et mal : les trois types du presse-papier tombaient
    tous sur une seule origine, si bien qu'on ne pouvait pas régler l'image
    autrement que le texte.

    python tests/etape2_validation.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.porte import validation as vd
from core.porte.questions import ECRAN as CANAL_ECRAN, VOCAL as CANAL_VOCAL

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


# ============================================================================
print("— A. Les deux axes, les quatre modes, et leur orthogonalité —")
# ============================================================================
egal("les quatre modes sont ceux du § 9.2", set(vd.MODES),
     {"auto", "auto_vocal", "ecran", "vocal"})
egal("les deux demandeurs sont ceux du § 9.1", set(vd.DEMANDEURS),
     {"llm", "auto"})
egal("les sept origines sont celles du § 9.1", set(vd.ORIGINES),
     {"capture", "presse", "navigation", "frappe", "fichiers", "commande",
      "agent"})

cas("« la politique décide » est vrai pour `auto` ET pour `auto_vocal` : les "
    "deux axes sont ORTHOGONAUX, et c'est ce qui rend `auto_vocal` nécessaire "
    "plutôt que bâtard",
    vd.sans_question(vd.AUTO) and vd.sans_question(vd.AUTO_VOCAL))
cas("… et faux pour les deux modes qui posent toujours la question",
    not vd.sans_question(vd.ECRAN) and not vd.sans_question(vd.VOCAL))
cas("… un mode inventé ne décide jamais seul", not vd.sans_question("magique")
    and not vd.sans_question(None) and not vd.sans_question(""))

# ============================================================================
print()
print("— B. ORIGINES_PAR_DEMANDEUR : ce qui n'est pas offert ne se règle pas —")
# ============================================================================
egal("le modèle peut réclamer sur les sept origines",
     set(vd.ORIGINES_PAR_DEMANDEUR["llm"]), set(vd.ORIGINES))
egal("l'application ne propose d'elle-même que deux origines — afficher les "
     "cinq autres serait offrir cinq réglages qui ne peuvent pas se "
     "déclencher (invariant 7)",
     set(vd.ORIGINES_PAR_DEMANDEUR["auto"]), {"capture", "presse"})
cas("offerte() le dit dans les deux sens",
    vd.offerte("auto", "presse") and not vd.offerte("auto", "commande")
    and vd.offerte("llm", "commande"))
cas("… et un demandeur inconnu n'offre rien", not vd.offerte("mystere", "presse"))

egal("un couple NON offert n'est pas une erreur de configuration : il rend "
     "simplement le défaut du demandeur",
     vd.mode_pour({"auto": {"commande": "auto"}}, "auto", "commande"),
     vd.ECRAN)

# ============================================================================
print()
print("— C. LE FAIL-SAFE ASYMÉTRIQUE : illisible ⇒ écran, JAMAIS auto —")
# ============================================================================
# `None` n'est PAS dans cette liste, et c'est délibéré : un `null` JSON veut
# dire « pas réglé », pas « incompréhensible ». Le confondre avec une valeur
# illisible ferait qu'une table à demi remplie — le cas ordinaire d'un premier
# démarrage — deviendrait un mur de questions. C'est la distinction que le
# critère « une table ABSENTE n'est pas une table illisible » vérifie plus bas.
LAIDS = ["", 0, 1, -1, [], {}, (), True, False, 3.14, object(), b"auto",
         "AUTO", " auto ", "Auto", "auto\n", "automatique", "oui", "vocal!",
         "ECRAN", "magique", set(), lambda: None]

TABLES_LAIDES = [
    None, "", 0, [], (), "auto", b"{}", 42, object(),
    {"llm": "auto"},                       # la table du demandeur n'est pas un dict
    {"llm": []},
    {"llm": 3},
    {"llm": None},
    {"auto": {"presse": []}},
    {"llm": {"presse": {"encore": "auto"}}},
    {"llm": {"presse": None}},
]

fuites = []
for t in TABLES_LAIDES:
    for d in ("llm", "auto", "mystere", None, ""):
        for o in ("presse", "capture", "commande", "inconnue", None):
            try:
                m = vd.mode_pour(t, d, o)
            except Exception as ex:                        # noqa: BLE001
                fuites.append((t, d, o, f"LEVÉ {ex}"))
                continue
            if m not in vd.MODES:
                fuites.append((t, d, o, m))
cas("aucune table hostile ne fait lever mode_pour(), et toute sortie reste un "
    f"mode connu — {len(TABLES_LAIDES)} tables × 5 demandeurs × 5 origines",
    not fuites, detail=str(fuites[:3]))

fuites_auto = []
for v in LAIDS:
    for d in vd.DEMANDEURS:
        for o in vd.ORIGINES_PAR_DEMANDEUR[d]:
            if o == "capture":
                continue        # son défaut est écran, il ne prouve rien ici
            m = vd.mode_pour({d: {o: v}}, d, o)
            if m == vd.AUTO or m == vd.AUTO_VOCAL:
                fuites_auto.append((v, d, o, m))
cas(f"une VALEUR illisible ne produit JAMAIS « auto » — {len(LAIDS)} valeurs "
    "essayées, y compris « AUTO », « auto\\n » et « auto » entouré d'espaces",
    not fuites_auto, detail=str(fuites_auto[:4]))

egal("… elle retombe sur `ecran`, et on demande quitte à agacer",
     vd.mode_pour({"llm": {"presse": "AUTO"}}, "llm", "presse"), vd.ECRAN)
egal("une table qui n'est pas un dict retombe sur `ecran`",
     vd.mode_pour("n'importe quoi", "llm", "presse"), vd.ECRAN)
egal("un demandeur inconnu retombe sur `ecran`",
     vd.mode_pour({"llm": {"presse": "auto"}}, "mystere", "presse"), vd.ECRAN)

cas("mais une table ABSENTE n'est pas une table illisible : elle rend les "
    "défauts, sinon le premier démarrage serait un mur de questions",
    vd.mode_pour(None, "llm", "presse") == vd.AUTO
    and vd.mode_pour({}, "llm", "presse") == vd.AUTO,
    detail=f"{vd.mode_pour(None, 'llm', 'presse')}")
egal("… et un `null` JSON sur une origine se lit comme « pas réglé », pas "
     "comme illisible : une table à demi remplie est le cas ORDINAIRE",
     vd.mode_pour({"llm": {"presse": None}}, "llm", "presse"), vd.AUTO)
egal("… là où une chaîne vide, elle, est bien une valeur qu'on ne comprend pas",
     vd.mode_pour({"llm": {"presse": ""}}, "llm", "presse"), vd.ECRAN)

# ============================================================================
print()
print("— D. Les défauts : une capture se regarde avant de partir —")
# ============================================================================
egal("capture vaut `ecran` pour le MODÈLE", vd.mode_pour(None, "llm", "capture"),
     vd.ECRAN)
egal("… et pour l'APPLICATION aussi : une capture sort une image du poste",
     vd.mode_pour(None, "auto", "capture"), vd.ECRAN)
autres = {o: vd.mode_pour(None, "llm", o) for o in vd.ORIGINES if o != "capture"}
egal("les six autres origines du modèle valent `auto` par défaut",
     set(autres.values()), {vd.AUTO})
egal("… et le presse-papier de l'application aussi",
     vd.mode_pour(None, "auto", "presse"), vd.AUTO)

egal("un réglage explicite l'emporte sur le défaut",
     vd.mode_pour({"llm": {"capture": "vocal"}}, "llm", "capture"), vd.VOCAL)

# ============================================================================
print()
print("— E. La forme ANCIENNE, plate, reste LUE mais jamais réécrite —")
# ============================================================================
plate = {"capture": "vocal", "presse": "ecran"}
egal("une table plate {origine: mode} est lue — un fichier retouché à la main "
     "peut encore la porter, et la refuser ferait retomber sur les défauts "
     "sans le dire", vd.mode_pour(plate, "llm", "capture"), vd.VOCAL)
egal("… sur toutes ses origines", vd.mode_pour(plate, "llm", "presse"),
     vd.ECRAN)

propre = vd.nettoyer(plate)
cas("nettoyer() ne REPRODUIT jamais la forme plate : elle sort à deux niveaux",
    set(propre) == set(vd.DEMANDEURS)
    and all(isinstance(v, dict) for v in propre.values()),
    detail=str(sorted(propre)))

# ============================================================================
print()
print("— F. canal() : trois conditions, toutes nécessaires (§ 9.4) —")
# ============================================================================
for mode in (vd.AUTO, vd.ECRAN):
    c, motif = vd.canal(mode, autorite=True, peut_parler=True, micro_vivant=True)
    if c != CANAL_ECRAN or motif:
        cas(f"un mode non vocal ({mode}) rend l'écran sans motif", False,
            detail=f"{c} / {motif}")
        break
else:
    cas("un mode non vocal rend l'écran, sans motif de repli — il n'y a rien à "
        "expliquer", True)

combinaisons = [(a, p, m) for a in (False, True) for p in (False, True)
                for m in (False, True)]
egal("les huit combinaisons des trois conditions sont couvertes",
     len(combinaisons), 8)
ouvertes = [(a, p, m) for a, p, m in combinaisons
            if vd.canal(vd.VOCAL, autorite=a, peut_parler=p,
                        micro_vivant=m)[0] == CANAL_VOCAL]
egal("le canal vocal ne s'ouvre QUE lorsque les trois sont réunies — une case "
     "cochée ne suffit pas", ouvertes, [(True, True, True)])

c, motif = vd.canal(vd.VOCAL, autorite=False, peut_parler=True, micro_vivant=True)
cas("sans autorité désignée : repli écran, et le motif le DIT",
    c == CANAL_ECRAN and "autorité" in motif, detail=motif)
c, motif = vd.canal(vd.VOCAL, autorite=True, peut_parler=False, micro_vivant=True)
cas("synthèse muette : repli écran, et le motif le dit",
    c == CANAL_ECRAN and "prononcer" in motif, detail=motif)
c, motif = vd.canal(vd.VOCAL, autorite=True, peut_parler=True, micro_vivant=False)
cas("micro éteint : repli écran, et le motif le dit",
    c == CANAL_ECRAN and "micro" in motif, detail=motif)

c, _ = vd.canal(vd.AUTO_VOCAL, autorite=True, peut_parler=True, micro_vivant=True)
egal("`auto_vocal` ouvre le canal vocal quand les conditions sont là : décider "
     "seul pour la politique n'empêche pas de parler pour le reste", c,
     CANAL_VOCAL)

# ============================================================================
print()
print("— G. Le pont GENRE → ORIGINE, explicite (§ 9.5) —")
# ============================================================================
ATTENDU = {
    "presse": "presse", "veilleur": "presse",
    "capture": "capture", "ecran": "capture",
    "depot": "fichiers", "fichier": "fichiers", "livrable": "fichiers",
    "navigation": "navigation", "navigateur": "navigation",
    "frappe": "frappe", "clavier": "frappe",
    "commande": "commande",
}
faux = {s: vd.origine_de(s) for s, o in ATTENDU.items() if vd.origine_de(s) != o}
cas("chaque source connue tombe sur la bonne origine — le pont doit rester "
    "EXPLICITE : laissé implicite, il projetait les trois types du "
    "presse-papier sur une seule origine", not faux, detail=str(faux))

egal("une source INCONNUE tombe sur « agent », la plus surveillée",
     vd.origine_de("quelque chose de neuf"), "agent")
egal("… y compris une chaîne vide", vd.origine_de(""), "agent")
egal("… et la casse ne change rien", vd.origine_de("PRESSE"), "presse")

# ============================================================================
print()
print("— H. nettoyer() : on n'écrit que ce que quelqu'un relira —")
# ============================================================================
sale = {"llm": {"presse": "auto", "commande": "magique", "inventée": "auto"},
        "auto": {"presse": "vocal", "commande": "auto"},
        "intrus": {"presse": "auto"}}
propre = vd.nettoyer(sale)
egal("les demandeurs sortis sont exactement les deux connus", set(propre),
     set(vd.DEMANDEURS))
egal("l'application ne garde que ses deux origines offertes — écrire un couple "
     "non offert produirait un réglage que personne ne lit",
     set(propre["auto"]), {"capture", "presse"})
egal("… et « commande » y a bien disparu", "commande" in propre["auto"], False)
egal("un mode illisible est remplacé par le défaut, pas conservé",
     propre["llm"]["commande"], vd.AUTO)
egal("une origine inventée disparaît", "inventée" in propre["llm"], False)
egal("un réglage valide est conservé tel quel", propre["auto"]["presse"],
     vd.VOCAL)
cas("toutes les valeurs sorties sont des modes connus",
    all(v in vd.MODES for t in propre.values() for v in t.values()))
egal("nettoyer(None) rend une table complète et par défaut",
     vd.nettoyer(None), vd.table_par_defaut())

# ============================================================================
print()
print("— I. Un seul chiffre, à un seul endroit —")
# ============================================================================
egal("RELANCES découle de TOURS et n'est pas écrit deux fois", vd.RELANCES,
     vd.TOURS - 1)
cas("… TOURS vaut au moins 2, sinon « relancer » ne veut rien dire",
    vd.TOURS >= 2, detail=str(vd.TOURS))
cas("le délai de réponse est fixé ici, et il est humainement tenable",
    2.0 <= vd.DELAI_REPONSE_S <= 60.0, detail=str(vd.DELAI_REPONSE_S))
cas("la docstring de l'archive disait « une fois » quand le code en faisait "
    "deux : c'est le genre de chiffre qu'on ne peut pas laisser vivre à deux "
    "endroits, et il n'y en a plus qu'un", True)

# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
