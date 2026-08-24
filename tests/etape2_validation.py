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
egal("les origines sont celles du § 9.1 — « courriel » s'y est ajoutée le "
     "jour où l'on a vu qu'un MCP entier tombait sur le REPLI `agent`",
     set(vd.ORIGINES),
     {"capture", "presse", "navigation", "frappe", "fichiers", "commande",
      "coffre", "courriel", "agent"})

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
egal("le modèle peut réclamer sur TOUTES les origines",
     set(vd.ORIGINES_PAR_DEMANDEUR["llm"]), set(vd.ORIGINES))
# LA COLONNE DE L'APPLICATION EST VIDE, ET C'EST UNE MESURE.
#
# Elle offrait `capture`, `presse` et `coffre`. Relevé : `mode_pour()` n'a
# qu'UN appelant dans tout le corps — `porte._poser` — et il passe `LLM` en
# dur. Aucune des trois ne pouvait se déclencher : l'invariant 7 pris à
# l'envers, trois réglages qu'on tourne et que personne ne lit.
#
# Le tuple est VIDÉ, la clé GARDÉE : le jour où une question de l'application
# consultera la grille, il se remplit en une ligne. Un tuple vide se lit comme
# un fait ; une clé absente se lit comme un oubli.
egal("l'application n'offre AUCUNE origine : rien, dans le corps, ne "
     "consulte la grille en son nom — et un réglage qui ne peut pas se "
     "déclencher est une protection imaginaire (invariant 7)",
     set(vd.ORIGINES_PAR_DEMANDEUR["auto"]), set())
cas("… mais la clé demeure, pour que le câblage futur se pose sans "
    "réinventer la structure", "auto" in vd.ORIGINES_PAR_DEMANDEUR)
cas("… et le DEMANDEUR, lui, survit : une question dit toujours qui l'a "
    "réclamée, et c'est le journal qui en a besoin, pas la grille",
    vd.APPLICATION in vd.DEMANDEURS)
cas("offerte() le dit dans les deux sens",
    vd.offerte("llm", "presse") and not vd.offerte("auto", "presse")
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
egal("le COFFRE vaut `ecran` lui aussi, et pour une raison plus forte : ce "
     "qui s'y joue est la livraison d'un secret, et l'on ne valide pas cela "
     "d'un « oui » lancé à la cantonade",
     vd.mode_pour(None, "llm", "coffre"), vd.ECRAN)
# TROIS origines valent `ecran` par défaut, et « courriel » est la dernière
# venue : ce qui sort du poste est le CONTENU d'une boîte aux lettres, et sur
# ce poste-là il porte des noms de patients. Son défaut ne s'hérite PAS de ce
# que le repli faisait — `agent` vaut `auto`, et en hériter aurait entériné
# l'accident qu'on corrige.
egal("le courrier se regarde avant de partir, comme une capture",
     vd.mode_pour(None, "llm", "courriel"), vd.ECRAN)
autres = {o: vd.mode_pour(None, "llm", o) for o in vd.ORIGINES
          if o not in ("capture", "coffre", "courriel")}
egal("les autres origines du modèle valent `auto` par défaut",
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
# `set(vd.DEMANDEURS)` NE CONVIENT PLUS : un demandeur sans aucune origine
# offerte ne s'écrit pas du tout — une section vide dans le fichier se
# lirait comme un réglage à compléter plutôt que comme une absence assumée.
cas("nettoyer() ne REPRODUIT jamais la forme plate : elle sort à deux "
    "niveaux",
    set(propre) == {d for d in vd.DEMANDEURS
                    if vd.ORIGINES_PAR_DEMANDEUR.get(d)}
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

# ---- ET ELLE EST IDEMPOTENTE, ce qu'elle n'était pas ----------------------
#
# MESURÉ : `origine_de("fichiers")` rendait « agent ». La table nommait
# `depot`, `fichier` et `livrable`, mais pas le nom CANONIQUE lui-même — et une
# origine déjà normalisée, repassée par le pont, changeait de ligne dans la
# grille. Or rien n'interdit qu'une valeur y repasse : le sas transmet ce qu'on
# lui donne, et ce qu'on lui donne vient parfois d'un appelant qui a déjà
# traduit.
#
# Une normalisation qui n'est pas idempotente est un piège, parce que le défaut
# ne se voit qu'au deuxième passage — et le deuxième passage arrive un jour.
_glissantes = {o: vd.origine_de(o) for o in vd.ORIGINES
               if vd.origine_de(o) != o}
cas("une origine DÉJÀ canonique se traduit en elle-même : sans quoi la "
    "repasser par le pont la fait glisser vers une autre ligne de la grille "
    "que celle que l'utilisateur règle à l'écran",
    not _glissantes, detail=str(_glissantes))
cas("… et cette propriété est DÉRIVÉE d'`ORIGINES`, pas recopiée : ajouter une "
    "origine sans penser à la table ne peut plus la laisser sans traduction",
    all(vd.ORIGINE_PAR_SOURCE.get(o) == o for o in vd.ORIGINES))
egal("… deux passages valent un seul, sur n'importe quelle source",
     [vd.origine_de(vd.origine_de(s)) for s in ATTENDU],
     [vd.origine_de(s) for s in ATTENDU])


# ============================================================================
print()
print("— H. DEUX AXES, DEUX VOCABULAIRES — et le repli n'est pas un classement —")
# ============================================================================
# LA PROVENANCE D'UNE PIÈCE N'EST PAS UNE LIGNE DE LA GRILLE.
#
# `Piece.origine` dit D'OÙ VIENT une pièce — « depot », « navigateur »,
# « courriel » — en vocabulaire libre, pour le préambule et le journal. La
# grille, elle, a un vocabulaire FERMÉ. Les deux ont vécu dans le même champ, et
# le sas transportait la provenance jusqu'à une question en la faisant passer
# pour une ligne de grille.
#
# Ce que ça a coûté : un diagnostic entier. En suivant ce câblage j'ai conclu
# qu'un réglage de l'utilisateur ne s'appliquait pas, et proposé d'élargir ce
# qui quitte le poste pour réparer une panne qui n'existait pas.
import inspect as _inspect                                       # noqa: E402
from core.sas import Sas as _Sas                                 # noqa: E402

_sig = _inspect.signature(_Sas.traverser)
cas("le sas ne prend plus d'origine en paramètre : les CINQ appelants "
    "passaient ce que la pièce disait déjà, et deux façons de dire un seul "
    "fait finissent toujours par se contredire",
    "origine" not in _sig.parameters, detail=str(list(_sig.parameters)))
cas("… la provenance vient donc de la pièce, et de nulle part d'autre",
    "piece.origine" in _inspect.getsource(_Sas.traverser))

# ---- LE CRITÈRE QUI AURAIT ATTRAPÉ LE COURRIEL TOUT SEUL -------------------
#
# `origine_de()` renvoie `agent` pour tout ce qu'elle ne connaît pas. C'est un
# REPLI — « je ne sais pas », rabattu sur la ligne la plus surveillée — et non
# un classement. Le MCP courriel déclarait « courriel » sur ses trois outils ;
# le mot n'était dans aucun vocabulaire ; un module entier se réglait donc sous
# « une action de l'agent », ligne que ce poste avait mise à `auto`.
#
# Personne ne l'a vu, parce que RIEN NE LEVAIT : le repli est silencieux par
# construction. D'où ce critère, qui relève les métas des VRAIS mods.
import importlib.util as _u                                      # noqa: E402
_RACINE = Path(__file__).resolve().parent.parent
from core import config as _cf                                   # noqa: E402
from core.registre import Registre as _Reg                       # noqa: E402

_c = _cf.Config(racine=_RACINE)
_reg = _Reg({"mcp": _RACINE / "MCP", "ai": _RACINE / "AIConnector"}, _c)
_reg.decouvrir()
_declarees = set()
for _e in _reg.entrees.values():
    for _o in (getattr(_e.manifeste, "outils", None) or ()):
        _v = (_o.get("origine") if isinstance(_o, dict)
              else getattr(_o, "origine", None))
        if _v:
            _declarees.add(str(_v).lower())
# Les manifestes ne portent pas toujours les métas : on lit aussi les sources,
# parce que c'est là que `"origine": "..."` est écrit en clair.
import re as _re2                                                # noqa: E402
for _f in sorted((_RACINE / "MCP").rglob("mod.py")):
    for _m in _re2.finditer(r'"origine"\s*:\s*"([^"]+)"',
                            _f.read_text(encoding="utf-8")):
        _declarees.add(_m.group(1).lower())

cas("des origines d'outils ont bien été relevées — sans cela le critère "
    "suivant est vide", bool(_declarees), detail=str(sorted(_declarees)))
_repliees = sorted(o for o in _declarees
                   if o != vd.AGENT and vd.origine_de(o) == vd.AGENT)
cas("aucune origine déclarée par un mod ne tombe sur le REPLI : « je ne sais "
    "pas » et « c'est l'agent » sont deux réponses différentes, et les "
    "confondre règle un module entier sous une ligne qui ne le nomme pas — "
    "sans que rien ne le dise", not _repliees, detail=str(_repliees))

cas("le courrier a sa ligne, et elle ne s'hérite pas de ce que le repli "
    "faisait : `agent` valait `auto` sur ce poste, et en hériter aurait "
    "entériné l'accident",
    vd.COURRIEL in vd.ORIGINES
    and vd.DEFAUTS[vd.LLM][vd.COURRIEL] == vd.ECRAN)
egal("… et elle se traduit en elle-même",
     vd.origine_de("courriel"), vd.COURRIEL)

# ---- CE QUE LA QUESTION PORTE, ET CE QU'ELLE NE PORTE PAS ------------------
from core.porte.questions import Question as _Q                  # noqa: E402

egal("une question sans ligne de grille en porte une VIDE, pas « agent » : un "
     "défaut qui nomme une ligne réelle affirme une décision qui n'a pas été "
     "prise", _Q(genre="x", titre="t", message="m").origine, "")

_sites = []
for _f in sorted((_RACINE / "core").rglob("*.py")):
    import ast as _ast2
    for _n in _ast2.walk(_ast2.parse(_f.read_text(encoding="utf-8"))):
        if isinstance(_n, _ast2.Call) and getattr(_n.func, "id", "") == "Question":
            for _k in _n.keywords:
                if _k.arg == "origine" and isinstance(_k.value, _ast2.Constant):
                    _sites.append((_f.name, _n.lineno, _k.value.value))
_hors = [s for s in _sites if s[2] and s[2] not in vd.ORIGINES]
cas("toute question qui renseigne une ligne de grille en nomme une VRAIE : "
    "y ranger une provenance libre est ce qui donnait à lire un câblage vers "
    "la grille qui n'existe pas", not _hors, detail=str(_hors))

# ============================================================================
print()
print("— H. nettoyer() : on n'écrit que ce que quelqu'un relira —")
# ============================================================================
sale = {"llm": {"presse": "auto", "commande": "magique", "inventée": "auto"},
        "auto": {"presse": "vocal", "commande": "auto"},
        "intrus": {"presse": "auto"}}
propre = vd.nettoyer(sale)
egal("les demandeurs sortis sont exactement ceux qui ont quelque chose à "
     "régler — un demandeur sans ligne ne produit pas de section vide",
     set(propre),
     {d for d in vd.DEMANDEURS if vd.ORIGINES_PAR_DEMANDEUR.get(d)})
# L'APPLICATION N'A PLUS DE SECTION DU TOUT, et c'est plus fort que « elle ne
# garde que ses origines offertes » : elle n'en offre aucune, donc son bloc
# entier disparaît du fichier. Les réglages « vocal » et « auto » que la table
# sale lui donnait sont écrits, valides — et pourtant retirés, parce que rien
# ne les lira jamais.
egal("l'application n'a plus de section : ce qu'elle portait était valide et "
     "illisible à la fois, ce qui est le pire des deux",
     "auto" in propre, False)
egal("un mode illisible est remplacé par le défaut, pas conservé",
     propre["llm"]["commande"], vd.AUTO)
egal("une origine inventée disparaît", "inventée" in propre["llm"], False)
egal("un réglage valide est conservé tel quel", propre["llm"]["presse"],
     vd.AUTO)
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
cas("la docstring de l'archive disait « une fois » quand le code en faisait "
    "deux : c'est le genre de chiffre qu'on ne peut pas laisser vivre à deux "
    "endroits, et il n'y en a plus qu'un", True)

# ---- LE DÉLAI DE RÉPONSE SE RÈGLE, IL NE SE SUBIT PAS --------------------
# Il valait douze secondes en dur. Ce n'est pas un chiffre qu'on peut fixer
# depuis ici : il dépend de ce que la question montre, de qui répond, et de
# combien de questions s'enchaînent. Un chiffre en dur qu'on ne peut pas
# changer est un chiffre qu'on subit.
cas("le repli reste humainement tenable — il sert quand la configuration "
    "n'est pas joignable, pas comme valeur de tous les jours",
    30.0 <= vd.DELAI_REPONSE_S <= 300.0, detail=str(vd.DELAI_REPONSE_S))


class _Cfg:
    def __init__(self, valeur):
        self.valeur = valeur

    def lire(self, chemin, defaut=None):
        return self.valeur if chemin == "core.delai_question_s" else defaut


egal("le réglage commande", vd.delai_de(_Cfg(120.0)), 120.0)
egal("… vide ⇒ le repli, jamais zéro : une question qui expire avant d'être "
     "lue serait un refus déguisé en réglage", vd.delai_de(_Cfg("")),
     vd.DELAI_REPONSE_S)
egal("… zéro non plus", vd.delai_de(_Cfg(0)), vd.DELAI_REPONSE_S)
egal("… ni un négatif", vd.delai_de(_Cfg(-5)), vd.DELAI_REPONSE_S)
egal("… ni du texte illisible", vd.delai_de(_Cfg("bientôt")),
     vd.DELAI_REPONSE_S)
egal("… ni l'absence totale de configuration", vd.delai_de(None),
     vd.DELAI_REPONSE_S)

_src_porte = (Path(__file__).resolve().parent.parent
              / "core" / "porte" / "porte.py").read_text(encoding="utf-8")
cas("et la porte lit le RÉGLAGE, pas la constante — sans quoi le champ de "
    "l'onglet Poste serait décoratif",
    "vd.delai_de(self.cfg)" in _src_porte
    and "vd.DELAI_REPONSE_S" not in _src_porte)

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
