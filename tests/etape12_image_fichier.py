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
"""Acceptation des DEUX AUTRES OUTILS du sas — étape 12. § 5.1, § 5.2.

Le feutre couvrait le texte ; l'image et le fichier rendaient « pas d'outil »,
donc rien ne partait. C'était le repli sûr, mais ce n'était pas la fonction :
en mode `confidentialiser`, une capture d'écran ne remontait jamais.

Ce qui s'éprouve ici, et qui est la seule chose capable de mal tourner
vraiment : **le retour à la pleine résolution.** L'aperçu est réduit pour
tenir sur l'écran ; le geste doit s'appliquer à l'image d'origine. Appliquer le
rectangle aux coordonnées de l'aperçu masquerait à côté, d'autant plus loin que
l'image est grande — et **un caviardage à côté est pire que pas de caviardage,
parce qu'on le croit fait.**

Et pour le fichier : on ne peut pas caviarder ce qu'on n'a pas su lire, donc la
confirmation est la SEULE protection. Elle ne prétend pas montrer un aperçu —
un aperçu partiel d'un binaire ferait croire qu'on a regardé.

    python tests/etape12_image_fichier.py
"""

import io
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core.sas import Sas
from core.sas.outils import image as im
from tests.lecture_code import absent, code_seul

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


MUET = logging.getLogger("banc.image.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

# Le banc PROVOQUE un geste inconnu pour vérifier qu'il ne touche à rien. Le
# module a raison de crier ; c'est ici qu'on l'étouffe, pas là-bas.
_outil = logging.getLogger("core.sas.outils.image")
_outil.addHandler(logging.NullHandler())
_outil.propagate = False

RACINE = Path(__file__).resolve().parent.parent

try:
    from PIL import Image
except ImportError:
    print("  — Pillow absent : banc sans objet —")
    sys.exit(0)


def image_essai(largeur=2000, hauteur=1000):
    """Un damier : chaque zone a sa couleur, donc on SAIT où l'on a masqué."""
    img = Image.new("RGB", (largeur, hauteur), "white")
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, largeur // 2, hauteur // 2), fill=(255, 0, 0))
    d.rectangle((largeur // 2, 0, largeur, hauteur // 2), fill=(0, 255, 0))
    d.rectangle((0, hauteur // 2, largeur // 2, hauteur), fill=(0, 0, 255))
    return img


OCTETS = im.encoder(image_essai())


# ============================================================================
print("— A. Le retour à la PLEINE RÉSOLUTION —")
# ============================================================================
img = image_essai(2000, 1000)
e = im.echelle_de(img.width, img.height, 1100, 680)
cas("une grande image est réduite pour l'affichage", e < 1.0)
egal("… au facteur qui la fait tenir en largeur", round(e, 4),
     round(1100 / 2000, 4))
egal("une petite image n'est PAS grossie — on ne fabrique pas des pixels",
     im.echelle_de(400, 300, 1100, 680), 1.0)
egal("une image dégénérée ne divise pas par zéro",
     im.echelle_de(0, 0, 1100, 680), 1.0)

# Le cœur du banc : un rectangle tracé sur l'aperçu vise la BONNE zone.
boite = im.boite_pleine(0, 0, 200, 100, echelle=e, largeur=2000, hauteur=1000)
egal("un rectangle de l'aperçu revient aux coordonnées d'origine — l'appliquer "
     "tel quel masquerait à côté, d'autant plus loin que l'image est grande",
     boite, (0, 0, 364, 182))

boite = im.boite_pleine(200, 100, 20, 10, echelle=e, largeur=2000,
                        hauteur=1000)
egal("on peut tracer dans N'IMPORTE QUEL sens — de bas en haut, de droite à "
     "gauche", boite, (36, 18, 364, 182))

boite = im.boite_pleine(-50, -50, 3000, 3000, echelle=e, largeur=2000,
                        hauteur=1000)
egal("un tracé qui déborde est BORNÉ à l'image : une coordonnée négative se "
     "lit depuis l'autre bord, et le masque se poserait à l'opposé",
     boite, (0, 0, 2000, 1000))

egal("un clic n'est pas un tracé",
     im.boite_pleine(10, 10, 12, 12, echelle=1.0, largeur=100, hauteur=100),
     None)
egal("… ni un trait d'un pixel de haut",
     im.boite_pleine(10, 10, 90, 11, echelle=1.0, largeur=100, hauteur=100),
     None)


# ============================================================================
print("\n— B. Les trois gestes font trois choses différentes —")
# ============================================================================
noirci = im.caviarder(img, (0, 0, 1000, 500))
egal("caviarder NOIRCIT la zone visée", noirci.getpixel((10, 10)), (0, 0, 0))
egal("… et seulement elle", noirci.getpixel((1500, 10)), (0, 255, 0))
egal("… les pixels sont REMPLACÉS, pas recouverts d'un calque",
     noirci.getpixel((999, 499)), (0, 0, 0))
egal("… l'original n'est pas touché : deux gestes successifs partent du même "
     "état si l'on annule", img.getpixel((10, 10)), (255, 0, 0))

rogne = im.recadrer(img, (1000, 0, 2000, 500))
egal("recadrer ne garde que la zone", rogne.size, (1000, 500))
egal("… et c'est bien celle-là", rogne.getpixel((10, 10)), (0, 255, 0))

# Dans le quart BLANC : le cadre est rouge, donc on peut le distinguer du
# fond. Annoter en plein quart rouge ne prouverait rien — le trait et le fond
# auraient la même couleur, et le critère passerait quoi qu'il arrive.
note = im.annoter(img, (1200, 600, 1600, 800), "IPP")
egal("annoter ne masque RIEN — le confondre avec le caviardage ferait envoyer "
     "en clair ce qu'on croyait couvert", note.getpixel((1400, 700)),
     (255, 255, 255))
egal("… mais le cadre est bien tracé, en rouge", note.getpixel((1200, 700)),
     (255, 0, 0))

egal("un geste inconnu ne touche à rien — retomber sur « caviarder » "
     "paraîtrait prudent et serait faux : on verrait un masque là où l'on "
     "voulait recadrer",
     im.appliquer(img, "n'importe quoi", (0, 0, 10, 10)).size, img.size)

egal("appliquer aiguille sur le bon geste",
     im.appliquer(img, im.RECADRER, (0, 0, 100, 100)).size, (100, 100))


# ============================================================================
print("\n— C. Tout se passe en RAM —")
# ============================================================================
relue = im.ouvrir(OCTETS)
egal("l'image entre en octets", relue.size, (2000, 1000))
octets = im.encoder(im.caviarder(relue, (0, 0, 100, 100)))
cas("… et ressort en octets", isinstance(octets, bytes) and octets)
cas("… du PNG", octets.startswith(b"\x89PNG"))
egal("… relisible", im.ouvrir(octets).getpixel((10, 10)), (0, 0, 0))

import ast
src = (RACINE / "core" / "sas" / "outils" / "image.py").read_text(
    encoding="utf-8")
arbre = ast.parse(src)
appels = {n.func.attr for n in ast.walk(arbre)
          if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
egal("rien n'écrit sur le disque : un dossier de captures est un dossier "
     "qu'on oublie de vider",
     sorted(appels & {"mkdir", "write_bytes", "unlink"}), [])
importes = {a.name.split(".")[0] for n in ast.walk(arbre)
            if isinstance(n, ast.Import) for a in n.names}
importes |= {(n.module or "").split(".")[0] for n in ast.walk(arbre)
             if isinstance(n, ast.ImportFrom)}
cas("… et le module ne connaît même pas les chemins",
    "pathlib" not in importes and "os" not in importes)


# ============================================================================
print("\n— D. Branché sur le sas : une image PASSE, enfin —")
# ============================================================================
c = cf.Config(racine=RACINE)
c.ecrire("core.presse.image.mode", cf.CONFIDENTIALISER)

v = Sas(c, journal=MUET).traverser(
    ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=OCTETS,
             origine="capture"))
cas("sans outil branché, une image en « confidentialiser » ne partait pas — "
    "le mode existait sur l'écran et pas dans les faits", not v.retenue)

vus = []


def outil_image(genre, contenu):
    vus.append(genre)
    return im.encoder(im.caviarder(im.ouvrir(contenu), (0, 0, 1000, 500)))


v = Sas(c, confidentialiser=outil_image, journal=MUET).traverser(
    ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=OCTETS,
             origine="capture"))
egal("l'outil est appelé avec le genre", vus, [ct.IMAGE])
cas("… la pièce passe", v.retenue)
cas("… elle est annoncée caviardée", v.caviardee)
egal("… et c'est bien l'image RETOUCHÉE qui part",
     im.ouvrir(v.piece.octets).getpixel((10, 10)), (0, 0, 0))
egal("… la pièce garde son nom et son origine",
     (v.piece.nom, v.piece.origine), ("ecran.png", "capture"))

v = Sas(c, confidentialiser=lambda g, x: None, journal=MUET).traverser(
    ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=OCTETS,
             origine="capture"))
cas("renoncer dans la fenêtre : rien ne part", not v.retenue)
cas("… et c'est une DÉCISION, pas une panne", v.decide)


# ============================================================================
print("\n— E. Confirmer n'est pas caviarder —")
# ============================================================================
c2 = cf.Config(racine=RACINE)
c2.ecrire("core.presse.fichier.mode", cf.CONFIDENTIALISER)
BRUT = b"MZ\x90\x00binaire illisible"

v = Sas(c2, confidentialiser=lambda g, x: x, journal=MUET).traverser(
    ct.Piece(genre=ct.FICHIER, nom="outil.exe", octets=BRUT))
cas("un fichier confirmé passe", v.retenue)
egal("… tel quel", v.piece.octets, BRUT)
cas("… et le sas ne dit PAS « caviardé » : rien n'a été masqué, et ce petit "
    "mensonge décrédibiliserait le reste du journal", not v.caviardee)

v = Sas(c2, confidentialiser=lambda g, x: None, journal=MUET).traverser(
    ct.Piece(genre=ct.FICHIER, nom="outil.exe", octets=BRUT))
cas("refuser à la confirmation : rien ne part", not v.retenue)

# Et le texte, lui, dit vrai dans les deux sens.
c3 = cf.Config(racine=RACINE)
c3.ecrire("core.presse.texte.mode", cf.CONFIDENTIALISER)
v = Sas(c3, confidentialiser=lambda g, x: x, journal=MUET).traverser(
    ct.Piece(genre=ct.TEXTE, nom="p", texte="rien à masquer"))
cas("un texte que l'utilisateur n'a pas masqué n'est pas dit caviardé",
    v.retenue and not v.caviardee)
v = Sas(c3, confidentialiser=lambda g, x: "XXX", journal=MUET).traverser(
    ct.Piece(genre=ct.TEXTE, nom="p", texte="Toto"))
cas("… alors qu'un texte modifié l'est", v.retenue and v.caviardee)


# ============================================================================
print("\n— F. Ce que la confirmation dit d'un fichier —")
# ============================================================================
from core.ui import fichier as fi

egal("un poids se lit", fi.poids_lisible(2048), "2.0 Ko")
egal("… même gros", fi.poids_lisible(5 * (1 << 20)), "5.0 Mo")
egal("… et l'inconnu se dit", fi.poids_lisible(0), "taille inconnue")

cas("un exécutable est signalé : ce n'est pas un document, il AGIT",
    "EXÉCUTE" in fi.avertissement("outil.exe"))
cas("… quelle que soit la casse de l'extension",
    fi.avertissement("OUTIL.EXE"))
cas("une archive aussi : elle emporte ce que personne n'a regardé",
    "archive" in fi.avertissement("dossier.zip"))
egal("un document ordinaire ne déclenche aucun avertissement — un "
     "avertissement systématique ne s'avertit plus",
     fi.avertissement("compte-rendu.pdf"), "")

src = (RACINE / "core" / "ui" / "fichier.py").read_text(encoding="utf-8")
cas("la fenêtre ne prétend PAS montrer un aperçu : un aperçu partiel d'un "
    "binaire ferait croire qu'on a regardé",
    "apercu" not in src.lower().replace("requete.apercu", ""))
cas("le bouton NOMME le fichier — « OK » se clique sans lire",
    "Envoyer « {court} »" in src)
cas("Échap renonce", '"<Escape>"' in src and "_renoncer" in src)


# ============================================================================
print("\n— G. La fenêtre d'image tient le contrat de fil —")
# ============================================================================
src = (RACINE / "core" / "ui" / "image.py").read_text(encoding="utf-8")
cas("elle n'attend jamais le fil d'interface", "wait_window" not in src)
# Sur le CODE : la prose du fichier explique justement pourquoi il n'y en a
# pas, et un critère écrit à la grep rougirait sur son explication.
cas("… et pas de boîte de dialogue imbriquée pour le libellé : elle "
    "emboîterait une boucle d'événements dans celle qui devait afficher la "
    "fenêtre suivante",
    absent(RACINE / "core" / "ui" / "image.py", "simpledialog"))
cas("… et ce critère MORD : la prose, elle, en parle", "simpledialog" in src)
cas("Échap et la croix RENONCENT — la touche de sortie ne peut pas être celle "
    "qui envoie",
    'protocol("WM_DELETE_WINDOW", self._renoncer)' in src)
cas("la référence de l'image est gardée sur l'instance : une PhotoImage "
    "locale serait ramassée et la toile afficherait du vide, sans erreur",
    "self._tk = ImageTk.PhotoImage" in src)
cas("le bouton NOMME l'envoi d'une image intacte plutôt que d'exiger un "
    "geste : exiger entraînerait à tracer un rectangle vide pour passer",
    "Envoyer sans rien masquer" in src)
cas("un échec d'encodage ne renvoie SURTOUT pas l'original — ce serait "
    "envoyer ce qu'on venait de masquer",
    "rien ne part" in src)

fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
import core.ui.fenetre as fw
# CHAQUE GENRE A SON PRÉSENTATEUR — c'est ce qui compte, et c'est un
# sous-ensemble depuis que la saisie d'un SECRET emprunte le même passage de
# fil (§ 11.3). Le secret n'est PAS un genre de pièce : il descend de
# l'utilisateur vers la page, il ne remonte pas vers le modèle, et il n'entre
# jamais par `_confidentialiser`. Exiger l'égalité stricte revenait à interdire
# que ce passage serve à autre chose qu'au sas.
cas("un présentateur pour chaque genre de pièce",
    set(ct.GENRES) <= set(fw.PRESENTATEURS),
    detail=str(sorted(fw.PRESENTATEURS)))
egal("… et le seul présentateur hors genre est celui du secret",
     sorted(set(fw.PRESENTATEURS) - set(ct.GENRES)), [ct.SECRET])
# `MOTIFS_OUTIL`, LUI, RESTE EXACTEMENT LES GENRES : l'absence d'une clé y
# signifie « aucun outil pour ce genre » et fait rendre SANS_OUTIL. Y ajouter
# le secret ouvrirait `_confidentialiser("secret", …)` au sas, c'est-à-dire au
# chemin qui part vers le modèle.
egal("… et un motif pour chaque genre, sans le secret : l'absence d'une clé y "
     "veut dire « aucun outil », et l'y mettre ouvrirait le secret au sas",
     sorted(fw.MOTIFS_OUTIL), sorted(ct.GENRES))
cas("le battement aiguille sur le genre de la requête",
    "PRESENTATEURS[r.genre]" in fen)
cas("un genre sans outil rend « pas d'outil » plutôt que le contenu",
    "return ct.SANS_OUTIL" in fen)


# ============================================================================
print()
print("— LES SORTIES DE L'ÉDITEUR RESTENT ATTEIGNABLES —")
# ============================================================================
# `pack` empile dans l'ordre des appels, et quand la fenêtre demande plus de
# hauteur que l'écran n'en offre, ce sont les DERNIERS empilés qui sont rognés.
# La toile venait avant les boutons : une image un peu haute, ou une mise à
# l'échelle Windows à 125 %, et « ✓ Envoyer » passait sous le bord de l'écran.
#
# C'EST LA PIRE FORME DE CE DÉFAUT. La fenêtre affiche une donnée qu'on
# s'apprête à envoyer au modèle, et le seul geste qui reste est la croix —
# c'est-à-dire renoncer. L'écran demande une décision qu'il rend inatteignable,
# et l'utilisateur conclut que le caviardage ne marche pas.
try:
    import tkinter as tk
    _racine = tk.Tk()
    _racine.withdraw()
except Exception as _e:                                       # noqa: BLE001
    print(f"  — aucun affichage disponible ({_e}) : section sans objet —")
else:
    from PIL import Image as _Image

    from core.ui import image as _ui
    from core.ui import theme as _th

    _th.poser(_racine)
    _ecran = int(_racine.winfo_screenheight())

    def _fenetre(l, h):
        _buf = io.BytesIO()
        _Image.new("RGB", (l, h), "white").save(_buf, "PNG")
        f = _ui.FenetreImage(_racine, _buf.getvalue())
        f.update_idletasks()
        return f

    _f = _fenetre(1362, 1002)
    # `btn_ok.master` EST la barre des sorties : on interroge l'agencement
    # réel, pas une constante recopiée dans le banc.
    egal("la barre des sorties est réservée en BAS — sinon elle est la "
         "première rognée, et elle porte les deux seules décisions possibles",
         _f.btn_ok.master.pack_info().get("side"), "bottom")
    cas("… et elle est empilée AVANT la toile : réserver après ne réserve "
        "rien",
        list(_f.pack_slaves()).index(_f.btn_ok.master)
        < list(_f.pack_slaves()).index(_f.toile),
        detail=str([w.winfo_class() for w in _f.pack_slaves()]))
    cas("la fenêtre tient dans l'écran DÉCLARÉ, pas dans un écran supposé",
        _f.winfo_reqheight() <= _ecran,
        detail=f"{_f.winfo_reqheight()} px pour {_ecran} px")
    _f.destroy()

    # UNE IMAGE ABSURDEMENT HAUTE — le cas qui débordait à coup sûr.
    _g = _fenetre(900, 4000)
    cas("une image quatre fois plus haute que l'écran ne fait pas déborder la "
        "fenêtre : la toile suit l'écran, elle ne l'impose pas",
        _g.winfo_reqheight() <= _ecran,
        detail=f"{_g.winfo_reqheight()} px pour {_ecran} px")
    cas("… et la toile reste visible plutôt que réduite à rien",
        _g.toile.winfo_reqheight() >= 100,
        detail=f"{_g.toile.winfo_reqheight()} px")
    _g.destroy()

    # ON NE GROSSIT JAMAIS une petite image : l'agrandir donnerait à croire
    # qu'on masque des pixels qui n'existent pas.
    _p = _fenetre(120, 90)
    egal("une image plus petite que le cadre garde sa taille",
         (_p.toile.winfo_reqwidth(), _p.toile.winfo_reqheight()), (120, 90))
    _p.destroy()
    _racine.destroy()


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ L'image se recadre à la bonne échelle, le fichier se confirme, et le "
      "sas ne dit « caviardé » que quand ça l'est.")
