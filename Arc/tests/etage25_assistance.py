#!/usr/bin/env python3
"""
Acceptation de l'ASSISTANCE AUX APPLICATIONS — étage 25.

Deux capacités qui n'ont de valeur qu'ensemble :

  • LA DOCUMENTATION MAISON, réclamée par le cerveau quand il assiste. Sans
    elle il assiste depuis des connaissances générales, ce qui donne des
    instructions plausibles et fausses — le pire résultat possible pour une
    aide ;
  • LA DÉSIGNATION D'UNE ZONE de l'écran, pour dire « c'est CE bouton-là ».
    Décrire un emplacement en mots échoue exactement là où l'aide sert le
    plus : sur une interface dense qu'on ne connaît pas.

Ce banc n'ouvre aucune fenêtre : il éprouve la résolution des noms, le choix
des passages, le filtre, et la CONVERSION DES COORDONNÉES — la seule partie
où une erreur serait invisible et fausse à la fois.

    python tests/etage25_assistance.py
"""

import inspect
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import assistance as asst
import copilot_catalogue as ccat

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


# ----------------------------------------------------------------------------
# Un espace de travail jouet
# ----------------------------------------------------------------------------
WS = Path(tempfile.mkdtemp())
BASE = WS / asst.SOUS_DOSSIER
(BASE / "AGIRH").mkdir(parents=True)
(BASE / "AGIRH" / "connexion.md").write_text(
    "# Se connecter\n"
    "Saisis ton identifiant CHU puis ton mot de passe.\n\n"
    "# Réinitialiser un mot de passe\n"
    "Va dans Administration, puis Comptes, puis Réinitialiser.\n",
    encoding="utf-8")
(BASE / "AGIRH" / "procedure.pdf").write_bytes(b"%PDF-1.4 faux")
(BASE / "Gestion Économique.md").write_text(
    "# Créer un bon de commande\n"
    "Ouvre le module Achats et clique sur Nouveau.\n",
    encoding="utf-8")

print("=" * 72)
print("ASSISTANCE AUX APPLICATIONS — self-test")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Ce qui est documenté —")
apps = asst.applications(WS)
egal("deux applications trouvées", len(apps), 2)
cas("un SOUS-DOSSIER en est une",
    any(a["nom"] == "AGIRH" for a in apps))
cas("… et un FICHIER isolé aussi",
    any(a["nom"] == "Gestion Économique" for a in apps),
    detail="on ne force pas à créer un dossier pour une procédure d'une page")
egal("un espace de travail sans dossier ne rend rien",
     asst.applications(Path(tempfile.mkdtemp())), [])
cas("… et le RÉSUMÉ dit quoi faire", "déposer" in
    asst.resume_applications(Path(tempfile.mkdtemp())))

# ----------------------------------------------------------------------------
print("\n— Retrouver une application malgré l'à-peu-près —")
app, proches = asst.trouver(WS, "AGIRH")
egal("le nom exact tombe juste", app["nom"] if app else None, "AGIRH")
app, _ = asst.trouver(WS, "agirh")
egal("la casse est indifférente", app["nom"] if app else None, "AGIRH")
app, _ = asst.trouver(WS, "gestion economique")
egal("les accents aussi", app["nom"] if app else None, "Gestion Économique")
app, proches = asst.trouver(WS, "AGHIR")
cas("une faute de frappe ne tranche pas toute seule", app is None)
cas("… mais elle PROPOSE", "AGIRH" in proches, detail=str(proches))
app, proches = asst.trouver(WS, "")
cas("sans nom, on rend la liste", app is None and proches, detail=str(proches))

# ----------------------------------------------------------------------------
print("\n— Les passages qui répondent —")
app, _ = asst.trouver(WS, "AGIRH")
passages = asst.extraits(app, "réinitialiser mot de passe")
cas("le bon paragraphe remonte en premier",
    passages and "Réinitialiser" in passages[0]["titre"],
    detail=str([p["titre"] for p in passages]))
cas("… et il porte son fichier d'origine",
    passages and passages[0]["fichier"] == "connexion.md")
sommaire = asst.extraits(app, "")
cas("sans sujet, on rend le sommaire", len(sommaire) >= 2,
    detail=f"{len(sommaire)} section(s)")
cas("un sujet sans réponse ne rend rien",
    asst.extraits(app, "xylophone bariolé") == [])
# Ce qui ne s'extrait pas est ANNONCÉ, jamais tu : le cerveau saura qu'une
# procédure PDF existe et pourra la faire joindre par l'utilisateur.
autres = asst.autres_pieces(app)
cas("le PDF est annoncé", any("procedure.pdf" in a for a in autres),
    detail=str(autres))
cas("… en disant que c'est un document",
    any("document" in a for a in autres), detail=str(autres))

# ----------------------------------------------------------------------------
print("\n— L'outil, dans le catalogue —")
noms = {o["name"] for o in ccat.catalogue()["result"]["tools"]}
cas("« assistance.documentation » est offert", "assistance.documentation" in noms)
cas("« assistance.montrer » aussi", "assistance.montrer" in noms)
par_nom = {o["name"]: o for o in ccat.catalogue()["result"]["tools"]}
egal("consulter la doc est une LECTURE",
     par_nom["assistance.documentation"]["x-risque"], "lecture")
egal("dessiner un cadre aussi — rien ne sort du poste",
     par_nom["assistance.montrer"]["x-risque"], "lecture")
cas("la doc MAISON est annoncée comme prioritaire",
    "priment" in par_nom["assistance.documentation"]["description"])
cas("le cadre annonce qu'il n'attend AUCUNE réponse",
    "aucune réponse" in par_nom["assistance.montrer"]["description"].lower())
cas("… et que les coordonnées sont celles de l'IMAGE",
    "IMAGE" in par_nom["assistance.montrer"]["description"])
cas("les deux sont locaux au poste",
    ccat.Executeur().dans_workspace("assistance.documentation", {})
    and ccat.Executeur().dans_workspace("assistance.montrer", {}))

# ----------------------------------------------------------------------------
print("\n— Le filtre s'applique à la documentation —")
# Une procédure interne porte des adresses, des captures, parfois un nom resté
# dans un exemple. L'appeler « documentation » n'en fait pas un contenu public.
ex = ccat.Executeur(workspace=WS, filtrer_texte=None)
ok, motif = ex._assistance_documentation({"application": "AGIRH",
                                          "sujet": "connexion"})
cas("sans filtre branché, RIEN ne part", not ok, detail=motif)
cas("… et le motif le dit", "filtre" in motif, detail=motif)
ex = ccat.Executeur(workspace=WS, filtrer_texte=lambda t: None)
ok, motif = ex._assistance_documentation({"application": "AGIRH",
                                          "sujet": "connexion"})
cas("un filtre INAPPLICABLE ne laisse rien passer", not ok, detail=motif)


def filtre_casse(_t):
    raise RuntimeError("cassé")


ex = ccat.Executeur(workspace=WS, filtrer_texte=filtre_casse)
ok, motif = ex._assistance_documentation({"application": "AGIRH",
                                          "sujet": "connexion"})
cas("un filtre qui LÈVE ne laisse rien passer", not ok, detail=motif)
vus = []
ex = ccat.Executeur(workspace=WS,
                    filtrer_texte=lambda t: vus.append(t) or "[filtré]")
ok, sortie = ex._assistance_documentation({"application": "AGIRH",
                                           "sujet": "connexion"})
cas("le texte passe par le filtre", ok and vus, detail=sortie)
egal("… et c'est le texte FILTRÉ qui sort", sortie, "[filtré]")
# La liste des applications, elle, ne contient que des noms de dossiers
# choisis par l'utilisateur : elle n'a pas à traverser le filtre pour être
# rendue, et l'y forcer rendrait l'outil inutilisable sans lui.
ex = ccat.Executeur(workspace=WS, filtrer_texte=None)
ok, sortie = ex._assistance_documentation({})
cas("la LISTE des applications se rend sans filtre", ok, detail=sortie)
cas("… et nomme ce qui est documenté", "AGIRH" in sortie, detail=sortie)
ok, sortie = ex._assistance_documentation({"application": "AGHIR"})
cas("un nom ambigu propose au lieu de choisir",
    ok and "AGIRH" in sortie and "Demande" in sortie, detail=sortie)
ex = ccat.Executeur(workspace=None)
ok, motif = ex._assistance_documentation({"application": "AGIRH"})
cas("sans espace de travail, on le dit", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le cadre : bornes et refus —")
poses = []


def montrer(x, y, w, h, libelle, ecran, duree):
    poses.append((x, y, w, h, libelle, ecran, duree))
    return True, f"zone encadrée à {x},{y}"


ex = ccat.Executeur(montrer=montrer)
ok, motif = ex._assistance_montrer({"x": 10, "y": 20, "largeur": 100,
                                    "hauteur": 40, "libelle": "Clique ici"})
cas("un cadre se pose", ok, detail=motif)
cas("… et le compte rendu dit qu'il s'efface", "effacera" in motif,
    detail=motif)
cas("… et qu'il n'attend AUCUNE réponse", "AUCUNE réponse" in motif,
    detail=motif)
egal("… en renvoyant vers l'outil qui, lui, demande",
     "utilisateur.demander" in motif, True)
egal("la durée par défaut est raisonnable", poses[-1][6], 8)
ex._assistance_montrer({"x": 0, "y": 0, "largeur": 50, "hauteur": 50,
                        "duree": 9999})
egal("une durée absurde est bornée", poses[-1][6], ex.MONTRER_DUREE_MAX)
ex._assistance_montrer({"x": 0, "y": 0, "largeur": 50, "hauteur": 50,
                        "duree": "longtemps"})
egal("une durée illisible retombe sur le défaut", poses[-1][6], 8)
ok, motif = ex._assistance_montrer({"x": 0, "y": 0, "largeur": 1,
                                    "hauteur": 1})
cas("une zone minuscule est refusée", not ok, detail=motif)
cas("… en expliquant pourquoi", "verra rien" in motif, detail=motif)
ok, motif = ex._assistance_montrer({"x": "gauche", "y": 0, "largeur": 50,
                                    "hauteur": 50})
cas("des coordonnées non numériques sont refusées", not ok, detail=motif)
ex_sans = ccat.Executeur(montrer=None)
ok, motif = ex_sans._assistance_montrer({"x": 0, "y": 0, "largeur": 50,
                                         "hauteur": 50})
cas("sans interface graphique, l'outil le DIT", not ok, detail=motif)
cas("… plutôt que de prétendre avoir dessiné",
    "aucune interface" in motif, detail=motif)


def montrer_casse(*_a):
    raise RuntimeError("écran perdu")


ex_casse = ccat.Executeur(montrer=montrer_casse)
ok, motif = ex_casse._assistance_montrer({"x": 0, "y": 0, "largeur": 50,
                                          "hauteur": 50})
cas("une panne d'affichage n'est pas un succès", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— La conversion des coordonnées : image → écran réel —")
# LA SEULE PARTIE OÙ UNE ERREUR SERAIT INVISIBLE ET FAUSSE. Le modèle n'a vu
# que l'image réduite ; lui faire appliquer le facteur d'échelle reviendrait à
# lui demander d'utiliser un nombre qu'il n'a jamais reçu — donc à désigner un
# point à côté, avec aplomb.
import voice_agent as va

vue = object.__new__(va.Ecran)
vue.echelle = 0.5
vue.par_ecran = [
    {"nom": "DISPLAY1", "numero": 1, "echelle": 0.5, "origine": (0, 0)},
    {"nom": "DISPLAY2", "numero": 2, "echelle": 0.25, "origine": (1920, 0)},
]
egal("sans écran nommé, on applique l'échelle globale",
     vue.vers_ecran(100, 50), (200, 100))
egal("l'écran 1 garde son origine à zéro",
     vue.vers_ecran(100, 50, "DISPLAY1"), (200, 100))
egal("l'écran 2 ajoute son ORIGINE — sinon le repère tombe sur le principal",
     vue.vers_ecran(100, 50, "DISPLAY2"), (2320, 200))
cas("le numéro d'écran est mémorisé à la capture",
    "\"numero\": ec.get(\"numero\")" in inspect.getsource(va.Ecran.capturer_ecrans)
    or "'numero'" in inspect.getsource(va.Ecran.capturer_ecrans),
    detail="c'est le seul repère que Copilot connaisse")

import voice_agent_gui as vag

src = inspect.getsource(vag.VoiceAgentGUI._montrer_zone)
cas("l'interface convertit par « vers_ecran »", "vers_ecran" in src)
cas("… et refuse un écran dont aucune capture n'est partie",
    "aucune capture de l'écran" in src,
    detail="se tromper d'écran au pixel près est la pire des erreurs")
src_dessin = inspect.getsource(vag.VoiceAgentGUI._dessiner_zone)
cas("le cadre est fait de BANDES, pas d'une fenêtre pleine",
    "bandes" in src_dessin,
    detail="une fenêtre pleine intercepterait le clic sur ce qu'on désigne")
cas("… et il s'efface tout seul", "after(int(duree" in src_dessin)
cas("un nouveau cadre efface le précédent",
    "_effacer_zone" in src_dessin)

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
