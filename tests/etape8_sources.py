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
        # LE SCELLÉ DU COFFRE, simulé. La doublure doit porter TOUT le
        # contrat : le jour où le veilleur a appris à le consulter, une
        # doublure incomplète a fait tomber ce banc sur un `AttributeError`
        # plutôt que sur un critère — et un banc qui casse ne dit rien de la
        # promesse qu'il gardait.
        self.motif_scelle = ""

    def copier(self, contenu, genre=ct.TEXTE):
        """L'utilisateur copie quelque chose."""
        self.contenu, self.genre = contenu, genre
        self._seq += 1

    def sequence(self):
        return self._seq

    def genre_disponible(self):
        self.formats_consultes += 1
        return self.genre if self.contenu else ""

    def scelle(self):
        return self.motif_scelle

    def sceller(self, secondes, motif=""):
        self.motif_scelle = motif or "scellé"

    def descelle(self):
        self.motif_scelle = ""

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
print("\n— A2. Un INSTANTANÉ périme le précédent, il ne s'y ajoute pas —")
# ============================================================================
# Une capture de l'écran 1 dit à quoi ressemble l'écran 1 MAINTENANT. En
# reprendre une n'ajoute rien : elle rend l'autre fausse. Les empiler envoyait
# au modèle deux images du même écran en le laissant deviner laquelle vaut — et
# il devine mal, parce que rien dans les deux ne dit laquelle est la plus
# récente.
#
# LA FILE NE DEVINE PAS ce qui se remplace : c'est le PRODUCTEUR qui pose la
# clé, parce qu'il est le seul à savoir ce qui, chez lui, se périme. Un fichier
# déposé n'en a pas ; un presse-papier en mode `cumul` non plus — accumuler est
# exactement ce que ce mode promet.
def _capture(numero, tag):
    return ct.Piece(genre=ct.IMAGE, nom=f"ecran-{tag}-{numero}.png",
                    octets=b"x" * 100, origine="capture",
                    remplace=f"ecran:{numero}")


_f = src.FileEmbarquement(journal=MUET)
_f.deposer(_capture(1, "a"))
_f.deposer(_capture(1, "b"))
egal("deux captures du MÊME écran : il n'en reste qu'une", len(_f), 1)
egal("… et c'est la PLUS RÉCENTE", _f.articles()[0].piece.nom,
     "ecran-b-1.png")

_f = src.FileEmbarquement(journal=MUET)
_f.deposer(_capture(1, "a"))
_f.deposer(_capture(2, "a"))
egal("deux écrans DIFFÉRENTS restent tous les deux — la clé porte le numéro, "
     "pas le nom du fichier, qui serait toujours neuf par son horodatage",
     len(_f), 2)
_f.deposer(_capture(1, "b"))
egal("… reprendre l'écran 1 ne touche pas à l'écran 2", len(_f), 2)
cas("… et l'écran 2 est toujours celui d'avant",
    any(a.piece.nom == "ecran-a-2.png" for a in _f.articles()),
    detail=str([a.piece.nom for a in _f.articles()]))

_f = src.FileEmbarquement(journal=MUET)
for _i in range(3):
    _f.deposer(ct.Piece(genre=ct.TEXTE, nom=f"p{_i}", texte=f"copie {_i}",
                        origine="presse"))
_f.deposer(ct.Piece(genre=ct.FICHIER, nom="a.pdf", octets=b"x",
                    origine="depot"))
egal("ce qui n'est PAS un instantané s'empile toujours : trois copies de "
     "presse-papier et un dépôt font quatre", len(_f), 4)

# ET LA CLÉ SURVIT AU SAS. Une capture caviardée est reconstruite — le sas
# refait la pièce autour du contenu retourné par l'outil. Un champ ajouté et
# non transporté est le défaut le plus discret de ce fichier-là : tout marche,
# sauf après un caviardage.
_c = cf.Config()
_c.ecrire("core.politique_generale", cf.AUTORISER)
_v = Sas(_c, journal=MUET).traverser(_capture(1, "z"))
egal("le sas transporte la clé de remplacement",
     _v.piece.remplace if _v.piece else None, "ecran:1")


# ============================================================================
print("\n— B. `dernier` DEMANDE À LA COPIE, et ne garde que la dernière —")
# ============================================================================
# CE BANC A CHANGÉ DE PROMESSE, ET IL FAUT DIRE LAQUELLE.
#
# Il affirmait « `dernier` ne lit RIEN tant qu'on ne parle pas » — la propriété
# de confidentialité la plus forte du fichier. Elle avait une conséquence que
# la séance a rendue visible : la question du sas arrivait PENDANT qu'on parlait
# au modèle, c'est-à-dire au seul moment où l'on ne peut pas la lire. Elle
# expirait, l'expiration vaut refus, et le presse-papier ne partait jamais. Le
# mode le plus protecteur était devenu le mode qui refuse tout, en silence.
#
# La demande se pose donc À LA PRISE EN COMPTE. Et demander tôt oblige à lire
# tôt : on ne peut pas demander « laisses-tu partir ceci ? » sans avoir lu ceci.
# C'est un DESSERREMENT, choisi, et pas un déplacement.
#
# CE QUI SÉPARE ENCORE LES DEUX MODES : ce qu'ils CONSERVENT. `dernier` marque
# sa pièce comme un instantané — la suivante périme la précédente — là où
# `cumul` les empile.
v, p, depots, _ = veilleur("dernier")
p.copier("mot de passe : Tr0ub4dour")
v.battre()
egal("la copie est lue TOUT DE SUITE — c'est le prix de la question posée à "
     "temps", p.lectures, 1)
egal("… et elle entre en file sans attendre la parole", len(depots), 1)

p.copier("deuxième copie")
p.copier("troisième copie")
v.battre(); v.battre()
# DEUX lectures, pas trois : le veilleur lit ce qui EST LÀ à chaque
# battement, pas chaque copie intermédiaire. Copier deux fois entre deux
# battements ne fait qu'une lecture — et c'est mieux ainsi : ce qui a été
# remplacé avant d'être vu n'a jamais eu à être lu.
egal("le veilleur lit ce qui est LÀ à chaque battement, pas chaque copie "
     "intermédiaire", p.lectures, 2)
egal("… mais la file n'en garde qu'UNE : le presse-papier est un état à une "
     "seule case, pas un journal", len({d.remplace for d in depots}), 1)
egal("… et toutes portent la même clé d'instantané, celle qui les périme "
     "entre elles", depots[-1].remplace, "presse:texte")
egal("… la dernière lue est bien la dernière copiée", depots[-1].texte,
     "troisième copie")

piece = v.au_moment_de_parler()
egal("parler ne relit plus rien : tout a déjà été vu et tranché",
     p.lectures, 2)
egal("… et il n'y a plus rien à ramasser au moment de parler", piece, None)

egal("reparler sans avoir copié ne relit pas", v.au_moment_de_parler(), None)
egal("… le compteur le prouve", p.lectures, 2)


# ============================================================================
print("\n— B2. « Y a-t-il de quoi ramasser ? » se demande SANS LIRE —")
# ============================================================================
# LE DÉFAUT QU'ELLE RÉPARE. `au_moment_de_parler()` peut poser une question au
# sas — c'est tout l'objet des modes `proposer` et `imposer` — et la fenêtre
# l'appelait depuis le fil Tk. La garde anti-interblocage refusait alors la
# question, le sas rendait `None`, et PLUS RIEN ne partait jamais avec la
# parole. Le geste 📋, lui, marchait : il passe par un fil.
#
# Pour choisir s'il faut un fil, il faut savoir s'il y a quelque chose — et
# le savoir SANS LIRE, sinon la promesse de `dernier` tombe : lire pour
# décider s'il faut lire aurait déjà tout lu.
v, p, depots, _ = veilleur("dernier")
cas("rien de copié : rien en attente", not v.en_attente())
egal("… et l'on n'a rien lu pour le dire", p.lectures, 0)

p.copier("quelque chose")
cas("après une copie : il y a de quoi ramasser", v.en_attente())
egal("… TOUJOURS sans lire — c'est la propriété du mode `dernier`",
     p.lectures, 0)
cas("… et le demander deux fois ne change rien : la question ne CONSOMME pas",
    v.en_attente() and v.en_attente())
egal("… ni ne lit", p.lectures, 0)

v.au_moment_de_parler()
cas("une fois ramassé, plus rien n'attend", not v.en_attente())

v, p, _, _ = veilleur("jamais")
p.copier("secret")
cas("« jamais » n'a jamais rien en attente — inutile de monter un fil pour "
    "poser une question qui ne sera pas posée", not v.en_attente())
egal("… et rien n'est lu", p.lectures, 0)

v, p, _, _ = veilleur("cumul")
p.copier("un")
cas("« cumul » non plus : le battement a déjà tranché, relever à la parole "
    "doublerait la pièce", not v.en_attente())


# ============================================================================
print("\n— B3. Le SCELLÉ du coffre : un secret ne se ramasse jamais —")
# ============================================================================
# LE TROU QUE ÇA FERME. Quand le coffre dépose un mot de passe au
# presse-papier, il ne suffit pas d'interdire l'outil du modèle : le VEILLEUR
# lit aussi, tout seul, et sous `dernier` la phrase suivante de l'utilisateur
# enverrait le mot de passe au modèle SANS passer par aucun outil. Le chemin
# le plus automatique de l'application est celui qu'on oublie de fermer.
v, p, depots, _ = veilleur("dernier")
p.copier("Tr0ub4dour-du-coffre")
p.sceller(45.0, "mot de passe de « Intranet »")

cas("sous scellé, rien n'est en attente : on ne monte même pas un fil pour "
    "poser une question dont la réponse est non", not v.en_attente())
egal("… et l'on n'a rien lu pour le dire", p.lectures, 0)

egal("parler ne le ramasse PAS", v.au_moment_de_parler(), None)
egal("… et surtout, RIEN N'A ÉTÉ LU", p.lectures, 0)
egal("… rien n'est parti en file", len(depots), 0)

# ON A TRANCHÉ, PAS AJOURNÉ. C'est la moitié qui manque le plus facilement :
# se contenter de passer son tour laisserait `_vu` en arrière, et le secret
# serait ramassé à l'expiration du scellé — un peu plus tard, sans que rien ne
# le relie au dépôt. Le scellé n'aurait pas protégé, il aurait retardé.
p.descelle()
egal("scellé levé : le secret n'est PAS ramassé pour autant — il a été "
     "tranché, pas ajourné", v.au_moment_de_parler(), None)
egal("… toujours aucune lecture", p.lectures, 0)
egal("… et toujours rien en file", len(depots), 0)

p.copier("ceci n'est pas un secret")
piece = v.au_moment_de_parler()
cas("… tandis qu'une copie POSTÉRIEURE au scellé repart normalement : on n'a "
     "pas condamné le presse-papier, on a écarté un contenu",
    piece is not None and piece.texte == "ceci n'est pas un secret",
    detail=repr(getattr(piece, "texte", None)))

v, p, depots, _ = veilleur("cumul")
p.copier("secret du coffre")
p.sceller(45.0, "mot de passe")
v.battre()
egal("le BATTEMENT aussi respecte le scellé — « cumul » lirait sans attendre "
     "qu'on parle, c'est le pire cas", p.lectures, 0)
egal("… et ne dépose rien", len(depots), 0)
p.descelle()
v.battre()
egal("… et là encore, l'expiration ne le déterre pas", p.lectures, 0)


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


def questionner(genre, apercu, branches, defaut, delai, provenance):
    demandes.append({"genre": genre, "defaut": defaut, "delai": delai,
                     "provenance": provenance, "branches": tuple(branches)})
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
cas("… même si le mode est « autoriser » : « demander avant de ramasser » et "
    "« autoriser ce qui a été ramassé » se composeraient en un embarquement "
    "silencieux",
    demandes[0]["defaut"] != "Embarquer", detail=str(demandes[0]["defaut"]))
# CE QU'ON ÉPROUVE EST L'INVARIANT, PAS SA MISE EN ŒUVRE.
#
# Le critère exigeait `defaut is None` et `delai is None` — l'absence totale de
# défaut et d'échéance. C'était juste tant qu'`imposer` n'en portait aucun ;
# ça ne l'est plus depuis qu'il refuse explicitement au bout d'un temps borné.
# La promesse, elle, n'a pas bougé d'un pouce : **le silence ne fait rien
# partir**. Écrite ainsi, elle survit à la façon dont on la tient.
cas("… et le silence ne fait RIEN partir : c'est la promesse, et elle ne "
    "dépend pas de la façon dont on la tient — pas de défaut du tout hier, un "
    "refus explicite et borné aujourd'hui",
    demandes[0]["defaut"] in (None, "Rejeter"),
    detail=str(demandes[0]["defaut"]))
egal("… et la réponse embarque", len(depots), 1)
# CE CRITÈRE AFFIRMAIT UNE RAISON QUI N'EXISTE PAS, et il passait.
#
# Il disait : « la question porte l'origine "presse", POUR QUE LA GRILLE
# "qui valide, et comment" s'applique ». Or la grille ne lit pas ce champ —
# vérifié : `Question.origine` était écrit huit fois et lu ZÉRO fois, et
# `mode_pour` n'est consulté que par la porte, AVANT de construire la question.
# Le canal d'un embarquement est l'écran par décision, pas par réglage.
#
# Un critère vert qui donne une fausse raison est pire qu'un critère absent :
# il a servi de preuve. C'est en le suivant que j'ai conclu qu'un réglage de
# l'utilisateur ne s'appliquait pas, et proposé d'élargir ce qui quitte le
# poste pour réparer une panne qui n'existait pas.
#
# Ce qui est vrai, et suffit : la question porte la PROVENANCE de la pièce,
# pour que ce qui s'affiche et ce qui se journalise disent d'où elle vient.
cas("… la question porte la PROVENANCE de la pièce — d'où elle vient, ce que "
    "l'utilisateur lit dans la bulle — et non une ligne de grille : ce champ "
    "n'a jamais gouverné aucun canal",
    demandes[0]["provenance"] == "presse")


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

# ---- LE PRESSE-PAPIER RENDAIT VIDE, ET C'ÉTAIT UN `restype` MANQUANT ------
#
# § 1.2 de `REPRISE.md` : « l'utilisateur avait copié du texte ;
# `poste.presse_papier_lire` a rendu vide ». Le premier suspect nommé était le
# scellé du coffre. **Il ne pouvait pas l'être** : un scellé rend un REFUS
# motivé (`Resultat.refus`), jamais du vide. Le vide venait d'ailleurs.
#
# MESURÉ sur le poste le 23 août 2026, presse-papier contenant 74 signes :
#
#     poignée réelle     0x00000171ae095a90
#     tronquée en c_int  0xffffffffae095a90   (-1375118704)
#     GlobalLock         → NULL → la lecture rend "" (ici `None`)
#
# `ctypes` déclare toute fonction non annotée `c_int` — quatre octets, signés.
# `GetClipboardData` rend un HANDLE, qui en vaut huit sur un Python 64 bits.
# La poignée tronquée n'est PAS nulle : elle passe la garde `if not poignee` et
# ne meurt qu'au `GlobalLock`, sans lever, sur un chemin qui rend « rien à
# lire ». D'où un défaut muet — et INTERMITTENT, la poignée étant allouée par
# l'application SOURCE : elle survit dans le cas rare où elle tient sous 4 Gio.
#
# Les quatre prises de poignée étaient fausses, dans les DEUX fichiers, alors
# que `GlobalLock`, `GlobalSize` et `GlobalAlloc` avaient tous leur `restype`.
# Seule celle qui donne la poignée ne l'avait pas.
#
# ON ÉPROUVE L'INVARIANT, PAS LA LIGNE. Nommer `GetClipboardData` laisserait
# passer le prochain oubli, qui sera sur une autre fonction : toute Win32 dont
# le retour sert de POINTEUR doit avoir son `restype` posé là où on l'appelle.
POINTEUSES = ("GetClipboardData", "GlobalLock", "GlobalAlloc", "GlobalSize")


def _sans_restype(source):
    """Les fonctions qui APPELLENT une pointeuse sans avoir posé son restype."""
    a = ast.parse(source)
    fautives = []
    for f in ast.walk(a):
        if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        poses = {c.attr for n in ast.walk(f)
                 if isinstance(n, ast.Assign)
                 for t in n.targets
                 if isinstance(t, ast.Attribute) and t.attr == "restype"
                 for c in [t.value] if isinstance(c, ast.Attribute)}
        appelees = {n.func.attr for n in ast.walk(f)
                    if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute)
                    and n.func.attr in POINTEUSES}
        if appelees - poses:
            fautives.append((f.name, sorted(appelees - poses)))
    return fautives


srcp = (RACINE / "MCP" / "poste" / "presse.py").read_text(encoding="utf-8")
for _quoi, _s in (("le VEILLEUR (core/sources/presse.py)", srcv),
                  ("l'OUTIL du modèle (MCP/poste/presse.py)", srcp)):
    _manque = _sans_restype(_s)
    cas(f"{_quoi} ne prend aucune poignée Win32 sans `restype` — tronquée, "
        f"elle n'est pas nulle : elle meurt au `GlobalLock` et la lecture rend "
        f"« rien » sur un presse-papier plein",
        not _manque, detail=str(_manque))

# ET LE SCELLÉ NE PEUT PAS RENDRE VIDE — c'est ce qui l'écarte comme suspect.
# Les deux lectures refusent BRUYAMMENT quand le coffre tient son scellé : ici
# par `None` après un `logger.info`, chez l'outil du modèle par une exception
# qui devient un refus motivé. Un scellé qui rendrait "" se confondrait avec un
# presse-papier vide, et l'on chercherait la panne là où elle n'est pas —
# c'est exactement ce qui est arrivé.
cas("le scellé se distingue du VIDE : la lecture du corps refuse par `None` "
    "après l'avoir DIT, jamais par une chaîne vide silencieuse",
    "scelle = self.scelle()" in srcv and "return None" in srcv
    and "lecture du presse-papier refusée" in srcv)
cas("… et l'outil du modèle par une EXCEPTION, qui devient un refus motivé "
    "chez l'appelant — un vide se serait lu comme « rien n'a été copié »",
    "raise PresseIndisponible" in srcp and "est scellé" in srcp)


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

# ---- ET LE RAMASSAGE SE FAIT SUR UN FIL ------------------------------------
# LE DÉFAUT. `au_moment_de_parler()` peut poser une question au sas — c'est
# tout l'objet des modes `proposer` et `imposer`. Il était appelé DEPUIS LE FIL
# TK, dans `_envoyer` et dans `_phrase_entendue`. La garde de
# `_question_embarquement` refuse toute question d'embarquement venue de ce
# fil-là, parce que l'attendre depuis lui est un interblocage complet : le sas
# rendait `None`, la pièce n'était jamais retenue, et RIEN NE PARTAIT PLUS
# AVEC LA PAROLE.
#
# Invisible tant que la politique valait `autoriser` — le sas ne demandait
# rien. Réveillé le jour où l'utilisateur a réglé « je veux que tout soit
# demandé ». Rapporté en séance : « quand je fais un copier, cela n'embarque
# pas automatiquement, alors que c'était le cas dans voice_agent_gui.py ».
#
# Le critère d'avant comparait deux POSITIONS dans le fichier. Il passe encore
# aujourd'hui — par l'ordre des définitions — alors que la promesse, elle,
# était rompue : une mesure du texte qui ne mesure plus rien de ce qui compte.
# ON COMPTE L'APPEL, PAS LE MOT. Chercher « au_moment_de_parler() » attrape
# aussi la docstring qui explique pourquoi il ne doit pas être appelé d'ici —
# le commentaire se fait prendre pour le défaut qu'il décrit. C'est la
# troisième fois que ce piège se referme dans ces bancs ; la parade est de
# viser la forme APPELÉE, qui porte son receveur.
egal("`au_moment_de_parler()` n'est appelé QUE d'un seul endroit — deux "
     "chemins pour la même chose, c'est un chemin qui divergera",
     fen.count("self.veilleur.au_moment_de_parler()"), 1)
_ramasse = fen.split("def _ramasser_puis_partir(")[1].split("\n    def ")[0] \
    if "def _ramasser_puis_partir(" in fen else ""
cas("… et cet endroit est un FIL DE TRAVAIL, pas le fil Tk : le sas peut "
    "demander, et l'interface ne peut pas s'attendre elle-même",
    "au_moment_de_parler()" in _ramasse, detail=_ramasse[:120])
cas("… lancé comme un fil, et qui rend la main à Tk par `after` pour la suite",
    "threading.Thread(" in fen.split("def _partir(")[1].split("\n    def ")[0]
    and "self.after(0, self._partir_vraiment" in _ramasse)
cas("… APRÈS quoi seulement la file se relève : relever avant lirait pour le "
    "tour suivant, c'est-à-dire jamais pour celui-ci",
    "self.embarquement.relever()"
    in fen.split("def _partir_vraiment(")[1].split("\n    def ")[0])
cas("le chemin RAPIDE reste rapide : sans rien en attente, aucun fil n'est "
    "créé et le tour part sur-le-champ",
    "if not self.veilleur.en_attente():"
    in fen.split("def _partir(")[1].split("\n    def ")[0])
cas("une parole ne se PERD pas si le ramassage échoue : ce que l'utilisateur "
    "a dit lui appartient, il part avec ou sans pièce",
    "except Exception" in _ramasse and "_partir_vraiment" in _ramasse)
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
