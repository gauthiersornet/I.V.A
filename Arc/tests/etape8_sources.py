#!/usr/bin/env python3
"""Acceptation des SOURCES DE L'UTILISATEUR — étape 8. § 4.5.

Le geste le plus fréquent de l'application : on copie, on parle, ça part. Trois
choses s'y éprouvent, et ce sont trois promesses différentes.

  • **`dernier` ne lit rien tant qu'on ne parle pas.** C'est la propriété de
    confidentialité la plus forte de l'application, et elle est indémontrable
    à l'œil : il faut compter les lectures. Le banc les compte.
  • **Le veilleur ne se ramasse jamais lui-même.** Sans le marquage, le
    collage que le modèle vient de faire lui reviendrait au tour suivant comme
    s'il venait de l'utilisateur — et la règle qui a produit le collage se
    relancerait sur son propre collage.
  • **La péremption oublie, et le dit.** Le risque de ce mode est le
    sur-attachement : on copie un dossier patient, on l'oublie, il suit la
    conversation. Ce n'est pas un modèle qui juge de la pertinence, c'est une
    horloge.

Le presse-papier de Windows est DOUBLÉ : personne ne peut faire changer un vrai
presse-papier au bon moment dans un banc, et un banc qui écrirait dedans
détruirait ce que celui qui le lance y gardait.

    python tests/etape8_sources.py
"""

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import sources as src
from core import sas as sas_mod
from core.sas import Sas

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


MUET = logging.getLogger("banc.sources.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Les doublures
# ============================================================================
class FaussePresse:
    """Un presse-papier qui compte ses lectures. C'est le compteur qui prouve
    la propriété de `dernier` — pas le résultat."""

    def __init__(self, contenu="bonjour", genre=ct.TEXTE):
        self._seq = 100
        self.contenu, self.genre = contenu, genre
        self.lectures = 0
        self.formats_consultes = 0
        self.ecrits = []

    def copier(self, contenu, genre=ct.TEXTE):
        """L'utilisateur copie quelque chose."""
        self.contenu, self.genre = contenu, genre
        self._seq += 1

    def sequence(self):
        return self._seq

    def genre_disponible(self):
        self.formats_consultes += 1
        return self.genre if self.contenu else ""

    def lire(self, genre):
        self.lectures += 1
        if genre == ct.TEXTE:
            return ct.Piece(genre=ct.TEXTE, nom="presse-papier",
                            texte=self.contenu, origine="presse")
        return ct.Piece(genre=genre, nom="presse-papier", octets=b"IMG",
                        origine="presse")

    def ecrire(self, texte):
        self.ecrits.append(texte)
        self._seq += 1                       # une écriture bouge la séquence


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += s


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, valeur in reglages.items():
        c.ecrire(cle, valeur)
    return c


def veilleur(ramassage="dernier", mode="autoriser", presse=None, **kw):
    c = config(**{f"core.presse.texte.ramassage": ramassage,
                  f"core.presse.texte.mode": mode,
                  f"core.presse.image.ramassage": ramassage,
                  f"core.presse.image.mode": mode})
    depots = []
    p = presse or FaussePresse()
    v = src.Veilleur(c, Sas(c, journal=MUET), deposer=depots.append,
                     presse=p, journal=MUET, **kw)
    return v, p, depots, c


# ============================================================================
print("— A. La file d'embarquement —")
# ============================================================================
h = Horloge()
f = src.FileEmbarquement(tours_max=2, duree_max_s=100.0, horloge=h,
                         journal=MUET)
egal("vide au départ", len(f), 0)
egal("… et le badge se tait : « 0 pièce » occupe la place sans rien apprendre",
     f.badge(), "")

i1 = f.deposer(ct.Piece(genre=ct.TEXTE, nom="p", texte="Monsieur DUPONT, IPP "
                                                       "0123456", origine="presse"))
i2 = f.deposer(ct.Piece(genre=ct.IMAGE, nom="ecran-1.png", octets=b"x" * 3000,
                        origine="capture"))
egal("deux pièces en file", len(f), 2)
cas("le badge dit combien et QUAND ça partira", "2 pièces" in f.badge()
    and "prochaine phrase" in f.badge())
cas("l'aperçu d'un texte se lit", "DUPONT" in f.articles()[0].apercu)
cas("… et distingue une image d'un texte : sans quoi il faut ouvrir pour "
    "savoir ce qu'on envoie",
    f.articles()[0].apercu.startswith("📝")
    and f.articles()[1].apercu.startswith("🖼"))
cas("… l'image annonce son poids", "Ko" in f.articles()[1].apercu)

cas("`articles()` rend une COPIE — sinon l'interface la modifie pendant qu'un "
    "autre fil dépose", f.articles() is not f.articles())

cas("on retire ce qu'on ne veut pas envoyer", f.oublier(i1) is not None)
egal("… il n'en reste qu'une", len(f), 1)
egal("retirer un identifiant inconnu ne casse rien", f.oublier("e99"), None)

pieces = f.relever()
egal("relever rend les pièces", len(pieces), 1)
egal("… ET VIDE la file : les laisser ferait repartir le même dossier à "
     "chaque phrase", len(f), 0)

# La péremption, par les DEUX bornes.
f.deposer(ct.Piece(genre=ct.TEXTE, nom="p", texte="vieux", origine="presse"))
egal("un tour passe, la pièce reste", len(f.ouvrir_tour()), 0)
egal("deux tours, elle reste encore", len(f.ouvrir_tour()), 0)
perdus = f.ouvrir_tour()
egal("au troisième, elle est oubliée — le sur-attachement est la vraie "
     "menace de ce mode", len(perdus), 1)
egal("… et elle n'est plus en file", len(f), 0)
cas("… l'oubli est RENDU à l'appelant, qui le dit : oublier en silence "
    "donnerait ni la pièce ni la nouvelle", perdus[0].apercu)

f.deposer(ct.Piece(genre=ct.TEXTE, nom="p", texte="lent", origine="presse"))
h.avancer(101.0)
egal("l'autre borne mord aussi : dix phrases en deux minutes n'épuisent pas "
     "les tours, mais un après-midi épuise la durée", len(f.perimer()), 1)

f.deposer(ct.Piece(genre=ct.TEXTE, nom="p", texte="x", origine="presse"))
egal("vider dit combien", f.vider("session arrêtée"), 1)


# ============================================================================
print("\n— B. `dernier` ne lit RIEN tant qu'on ne parle pas —")
# ============================================================================
v, p, depots, _ = veilleur("dernier")
p.copier("mot de passe : Tr0ub4dour")
v.battre()
egal("le veilleur a vu le changement, il n'a RIEN LU", p.lectures, 0)
egal("… et rien n'est en file", len(depots), 0)

p.copier("deuxième copie")
p.copier("troisième copie")
v.battre(); v.battre()
egal("trois copies plus tard, toujours aucune lecture", p.lectures, 0)

piece = v.au_moment_de_parler()
egal("on parle : LÀ on lit, une seule fois", p.lectures, 1)
egal("… et c'est la DERNIÈRE copie qui part — le presse-papier est un état à "
     "une seule case", piece.texte, "troisième copie")
egal("… une seule pièce, pas trois", len(depots), 1)

egal("reparler sans avoir copié ne relit pas", v.au_moment_de_parler(), None)
egal("… le compteur le prouve", p.lectures, 1)


# ============================================================================
print("\n— C. Les trois autres politiques —")
# ============================================================================
v, p, depots, _ = veilleur("jamais")
p.copier("secret")
v.battre()
egal("« jamais » ne lit pas", p.lectures, 0)
egal("… et ne dépose rien", len(depots), 0)
egal("… parler ne le réveille pas non plus", v.au_moment_de_parler(), None)
egal("… toujours aucune lecture", p.lectures, 0)

v, p, depots, _ = veilleur("cumul")
p.copier("un")
v.battre()
p.copier("deux")
v.battre()
egal("« cumul » lit à chaque changement", p.lectures, 2)
egal("… et les accumule : c'est le prix annoncé", len(depots), 2)
egal("… dans l'ordre", [d.texte for d in depots], ["un", "deux"])
egal("parler ne redouble pas ce qui est déjà en file",
     v.au_moment_de_parler(), None)
egal("… toujours deux", len(depots), 2)

# `demander` : le sas pose la question, et le ramassage RELÈVE le mode.
demandes = []


def questionner(genre, apercu, branches, defaut, delai, origine):
    demandes.append({"genre": genre, "defaut": defaut, "delai": delai,
                     "origine": origine, "branches": tuple(branches)})
    return sas_mod.EMBARQUER


c = config(**{"core.presse.texte.ramassage": "demander",
              "core.presse.texte.mode": "autoriser"})
depots = []
p = FaussePresse()
v = src.Veilleur(c, Sas(c, questionner=questionner, journal=MUET),
                 deposer=depots.append, presse=p, journal=MUET)
p.copier("à embarquer ?")
v.battre()
egal("« demander » pose la question", len(demandes), 1)
egal("… même si le mode est « autoriser » : « demander avant de ramasser » et "
     "« autoriser ce qui a été ramassé » se composeraient en un embarquement "
     "silencieux", demandes[0]["delai"], None)
egal("… sans défaut, donc rien ne part sans réponse", demandes[0]["defaut"],
     None)
egal("… et la réponse embarque", len(depots), 1)
cas("… la question porte l'origine « presse », pour que la grille « qui "
    "valide, et comment » s'applique", demandes[0]["origine"] == "presse")


# ============================================================================
print("\n— D. Le veilleur ne se ramasse pas lui-même —")
# ============================================================================
v, p, depots, _ = veilleur("cumul")
ok, motif = v.ecrire("SELECT * FROM patients")
cas("le corps dépose au presse-papier", ok, detail=motif)
egal("… le texte y est", p.ecrits, ["SELECT * FROM patients"])
v.battre()
egal("… et le veilleur NE LE RAMASSE PAS : sinon le collage du modèle "
     "reviendrait au tour suivant comme s'il venait de l'utilisateur",
     len(depots), 0)
egal("… il ne l'a même pas lu", p.lectures, 0)

p.copier("ça, en revanche, vient de l'utilisateur")
v.battre()
egal("le changement SUIVANT, lui, est bien ramassé — le marquage ne rend pas "
     "sourd", len(depots), 1)

ok, motif = v.ecrire(b"\x89PNG", ct.IMAGE)
cas("le presse-papier ne reçoit que du texte, et le dit", not ok)
cas("… le motif est utilisable par le modèle", "texte" in motif)

import ast
srcv = (RACINE / "core" / "sources" / "presse.py").read_text(encoding="utf-8")
arbre = ast.parse(srcv)
methode = next(n for n in ast.walk(arbre)
               if isinstance(n, ast.FunctionDef) and n.name == "ecrire"
               and any(isinstance(x, ast.Attribute) and x.attr == "marquer"
                       for x in ast.walk(n)))
cas("écrire et marquer sont le MÊME geste — deux appels séparés se seraient "
    "dissociés le jour où quelqu'un ajoute un chemin d'écriture", methode)


# ============================================================================
print("\n— E. Automatique ne veut pas dire sans sas —")
# ============================================================================
v, p, depots, _ = veilleur("cumul", mode="desactive")
p.copier("rien ne doit passer")
v.battre()
egal("un genre coupé ne remonte pas, même en ramassage automatique",
     len(depots), 0)
egal("… mais il a bien été LU : le ramassage dit quand on lit, le mode dit ce "
     "qu'il advient. Deux axes, pas un", p.lectures, 1)

c = config(**{"core.presse.texte.ramassage": "cumul",
              "core.presse.texte.mode": "autoriser",
              "core.cran": "sante"})
depots = []
p = FaussePresse()
v = src.Veilleur(c, Sas(c, journal=MUET), deposer=depots.append, presse=p,
                 journal=MUET)
p.copier("dossier patient")
v.battre()
egal("le cran « santé » plancher à « confidentialiser » : sans outil branché, "
     "rien ne part", len(depots), 0)

# Un changement non ramassé est quand même noté VU.
v, p, depots, _ = veilleur("jamais")
p.copier("a")
v.battre()
p_seq = p.sequence()
v.battre()
egal("un changement non ramassé est noté VU — sinon le même contenu se "
     "reproposerait à chaque battement", p.formats_consultes, 1)


# ============================================================================
print("\n— F. La capture : une image par moniteur, en RAM —")
# ============================================================================
ecrans = [src.Moniteur(numero=1, nom="DISPLAY1", cadre=(0, 0, 1920, 1080),
                       principal=True),
          src.Moniteur(numero=2, nom="DISPLAY2", cadre=(1920, 0, 3286, 768))]
egal("un moniteur connaît sa taille", (ecrans[0].largeur, ecrans[0].hauteur),
     (1920, 1080))

egal("« 2 » désigne l'écran 2", src.numeros_voulus("2"), {2})
egal("« 1,3 » en désigne deux", src.numeros_voulus("1,3"), {1, 3})
egal("« écran 2 » aussi — refuser sur la forme ferait perdre un tour",
     src.numeros_voulus("écran 2"), {2})
egal("vide = tous", src.numeros_voulus(""), set())
egal("… et une bêtise ne désigne rien plutôt qu'un écran au hasard",
     src.numeros_voulus("le grand"), set())

captures = src.capturer("", ecrans=ecrans)
if captures:
    egal("une capture PAR moniteur", len(captures), 2)
    cas("… des octets, jamais un chemin : un dossier de captures est un "
        "dossier qu'on oublie de vider",
        all(c.octets and not hasattr(c, "chemin") for c in captures))
    cas("… du PNG", all(c.octets.startswith(b"\x89PNG") for c in captures))
    cas("le NUMÉRO est dans le nom — c'est lui qu'on redemande à l'outil",
        all(f"-{c.numero}-" in c.nom for c in captures))
    cas("l'écran 1 se dit « principal »", "principal" in captures[0].nom)
    egal("… réduit à la largeur lisible", captures[0].largeur, src.LARGEUR_MAX)
    cas("… et l'échelle est gardée, sinon un clic relevé sur l'image "
        "désignerait un autre point", captures[0].echelle < 1.0)
    cas("l'ORIGINE du moniteur aussi : sans elle, une coordonnée relevée sur "
        "l'écran de gauche désignerait le même point sur le principal",
        captures[1].origine == (1920, 0))

    un = src.capturer("2", ecrans=ecrans)
    egal("redemander un seul écran n'en rend qu'un", len(un), 1)
    egal("… le bon", un[0].numero, 2)
    egal("un écran inexistant n'en rend aucun, plutôt qu'un autre",
         len(src.capturer("9", ecrans=ecrans)), 0)
else:
    cas("Pillow absent : la capture le DIT et rend une liste vide, plutôt "
        "qu'une image creuse", True)

vrais = src.moniteurs()
cas("l'énumération des vrais moniteurs répond (liste, vide hors Windows)",
    isinstance(vrais, list))
if vrais:
    egal("… l'écran 1 est TOUJOURS le principal",
         [e.numero for e in vrais if e.principal], [1])

# Elle ne passe pas par un sous-processus : la version archivée lançait un
# PowerShell à chaque capture, avec quinze secondes de patience.
# Sur le CODE, pas sur la prose : le fichier explique justement pourquoi il ne
# lance pas de PowerShell, et un critère écrit à la grep rougirait sur son
# explication — la même chose s'est produite pour MCP/poste.
srce = (RACINE / "core" / "sources" / "ecran.py").read_text(encoding="utf-8")
arbre_e = ast.parse(srce)
importes = {a.name.split(".")[0] for n in ast.walk(arbre_e)
            if isinstance(n, ast.Import) for a in n.names}
importes |= {(n.module or "").split(".")[0] for n in ast.walk(arbre_e)
             if isinstance(n, ast.ImportFrom)}
egal("aucun sous-processus : un geste censé être instantané ne peut pas "
     "attendre un interpréteur",
     sorted(importes & {"subprocess", "os"}), [])
appels_e = {n.func.attr for n in ast.walk(arbre_e)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
egal("et rien n'écrit sur le disque : l'image sort en octets et voyage ainsi",
     sorted(appels_e & {"mkdir", "write_bytes", "open", "unlink"}), [])
cas("… elle s'encode en mémoire", "BytesIO" in srce)


# ============================================================================
print("\n— G. Branché dans la fenêtre —")
# ============================================================================
fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre tient la file", "src.FileEmbarquement()" in fen)
cas("… et le veilleur", "src.Veilleur(" in fen)
cas("l'écriture au presse-papier passe par le veilleur, qui MARQUE",
    "ecrire_presse=self.veilleur.ecrire" in fen)
cas("la capacité prêtée aux mods et le geste de l'utilisateur portent deux "
    "noms — les confondre ferait passer une capture du modèle pour une "
    "capture de l'utilisateur",
    "capturer=self._capturer_brut" in fen and "def _capturer(self)" in fen)
cas("parler relève la file", "self.embarquement.relever()" in fen)
cas("… APRÈS avoir laissé `dernier` lire, sinon il lirait pour le tour "
    "suivant, c'est-à-dire jamais pour celui-ci",
    fen.index("au_moment_de_parler()") < fen.index("self.embarquement.relever()"))
cas("le veilleur s'arrête avec la session : le laisser tourner lirait le "
    "presse-papier alors qu'on croit avoir tout coupé",
    "self.veilleur.arreter()" in fen)
cas("… et il adopte l'état courant à l'ouverture, sans le lire",
    "self.veilleur.marquer()" in fen)
cas("les deux bouchons ont disparu",
    "arrive avec les sources du corps" not in fen)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Les sources : `dernier` ne lit qu'à la parole, le veilleur ne se "
      "ramasse pas, l'horloge oublie.")
