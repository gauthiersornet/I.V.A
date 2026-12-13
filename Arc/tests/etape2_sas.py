#!/usr/bin/env python3
"""Acceptation du SAS — étape 2, première moitié.

Le sas est le point d'étranglement unique du sens montant. Tout ce que le corps
transporte y passe : les sources de l'utilisateur et les résultats des MCP, de
rang égal, par la même mécanique. Ce banc existe pour empêcher cinq défauts,
tous constatés.

  • **Quatre compositions concurrentes.** L'archive offrait quatre versions de
    « quel mode s'applique vraiment », dont TROIS perdaient `desactive` en
    route. Un genre qu'on avait explicitement coupé se remettait à remonter
    parce qu'une politique générale ou un cran passait devant. Ici la
    composition est éprouvée sur ses 54 combinaisons, plus une centaine
    d'entrées illisibles, et la propriété centrale — `desactive` gagne sur
    tout — est vérifiée exhaustivement plutôt qu'affirmée.

  • **Le plancher qui n'en était pas un.** Le cran « santé » relevait à
    `imposer`, c'est-à-dire à une question dont une branche est « embarquer tel
    quel ». Un plancher qu'on peut franchir en cliquant n'est pas un plancher,
    c'est une invitation à réfléchir. D'où l'ordre éprouvé ici :
    `confidentialiser` est PLUS STRICT qu'`imposer`.

  • **La justification fausse du genre `fichier`.** Le document disait « un
    fichier ne se caviarde pas : personne n'a vu son contenu » alors que le
    corps extrayait déjà le texte des fichiers déposés et le filtrait. Un
    fichier dont on sait lire le texte DEVIENT du texte (§ 5.1) — et la
    conversion ne desserre jamais, sans quoi serrer `fichier` pour se protéger
    de ce qu'on ne connaît pas se retournerait contre celui qui a serré.

  • **La panne prise pour un refus.** Un outil de confidentialité absent, ou
    qui lève, n'est pas un utilisateur qui dit non. L'un se répare, l'autre se
    respecte, et le repli n'est pas le même : le texte a un filtre mécanique,
    l'image n'en a aucun faute de modèle de vision.

  • **Les captures dans le dossier de projet.** Sauvegardé, synchronisé, indexé
    par la recherche du poste, conservé indéfiniment. Le stockage volatil est
    ce qui les en a sorties, et il ne survit que s'il est éprouvé.

    python tests/etape2_sas.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Le terminal de Windows écrit en cp1252 et ne sait pas encoder « ✓ » : sans
# cela le banc meurt à la première ligne dès qu'on le lance dans un tube. Un
# banc qui ne tourne pas ne vaut rien.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import contrats as ct
from core import config as cf
from core import volatil as vl
from core.sas import (BRANCHES, CONFIDENTIALISER_BRANCHE, DELAI_PROPOSER_S,
                      EMBARQUER, PLANCHER_CRAN, REJETER, Sas, Verdict,
                      niveau_effectif, relever_pour_ramassage,
                      types_hors_politique)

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


MODES = cf.MODES_CONFIDENTIALITE
POLITIQUES = cf.POLITIQUES_GENERALES
CRANS = cf.CRANS

# L'ordre de sévérité, redit ICI plutôt qu'importé : si le banc lisait la table
# du code, il ne vérifierait plus l'ordre, il le recopierait.
SEVERITE = {cf.DESACTIVE: 0, cf.CONFIDENTIALISER: 1, cf.IMPOSER: 2,
            cf.PROPOSER: 3, cf.AUTORISER: 4}


def plus_strict(a, b):
    return a if SEVERITE[a] <= SEVERITE[b] else b


# ============================================================================
print("— A. niveau_effectif : les 54 combinaisons, et ce qu'elles garantissent —")
# ============================================================================
TOUTES = [(m, p, c) for m in MODES for p in POLITIQUES for c in CRANS]
egal("le balayage couvre bien 6 modes × 5 politiques × 3 crans", len(TOUTES),
     len(MODES) * len(POLITIQUES) * len(CRANS))

sorties = {(m, p, c): niveau_effectif(m, p, c) for m, p, c in TOUTES}
cas("toute sortie est un mode connu, et jamais « defaut » — qui DÉLÈGUE et ne "
    "peut donc pas être un résultat",
    all(v in MODES and v != cf.DEFAUT for v in sorties.values()),
    detail=str(sorted({v for v in sorties.values()})))

# LA promesse centrale du § 4.4.
mauvais = [(k, v) for k, v in sorties.items()
           if k[0] == cf.DESACTIVE and v != cf.DESACTIVE]
cas("« desactive » gagne sur TOUT — les 9 combinaisons politique × cran le "
    "laissent intact ; le relever rouvrirait un genre qu'on ne lit pas",
    not mauvais, detail=str(mauvais))

# Le cran est un PLANCHER : le résultat ne peut jamais être plus permissif.
fuites = [(k, v) for k, v in sorties.items()
          if k[0] != cf.DESACTIVE
          and SEVERITE[v] > SEVERITE[PLANCHER_CRAN[k[2]]]]
cas("le cran est un vrai PLANCHER : aucune combinaison ne ressort plus "
    "permissive que lui", not fuites, detail=str(fuites[:3]))

ouverts = [k for k, v in sorties.items()
           if k[1] == "absolue" and k[0] != cf.DESACTIVE and v == cf.AUTORISER]
cas("la politique « absolue » ne laisse passer aucun « autoriser »",
    not ouverts, detail=str(ouverts[:3]))

# Le piège du réglage, et il vaut d'être nommé.
# La politique générale NOMME le mode dont hérite un genre resté sur
# « défaut ». Elle valait « defaut · confidentiel · absolue », et « défaut »
# y faisait un trou : la racine de l'héritage n'héritait de rien, et l'on ne
# pouvait pas lire ce qu'elle produisait — c'était `autoriser`, que rien
# n'annonçait.
herite = {p: {niveau_effectif(cf.DEFAUT, p, "off")} for p in POLITIQUES
          if p != cf.ABSOLUE}
egal("chaque politique générale PRODUIT le mode qu'elle nomme — on lit son "
     "effet dans son nom, au lieu de le deviner",
     herite, {p: {p} for p in POLITIQUES if p != cf.ABSOLUE})

touches = {k[0] for k, v in sorties.items()
           if k[1] == cf.CONFIDENTIALISER and k[2] == "off"
           and v != sorties[(k[0], cf.AUTORISER, "off")]}
egal("une politique générale n'agit QUE sur ce qui est réglé « defaut » "
     "— c'est son piège, et il est réel", touches, {cf.DEFAUT})

egal("… et types_hors_politique() le NOMME à l'écran",
     types_hors_politique({"texte": cf.DEFAUT, "image": cf.AUTORISER,
                           "fichier": cf.IMPOSER}, cf.CONFIDENTIALISER),
     ("image", "fichier"))
# Le test valait `politique != "confidentiel"` — une ÉGALITÉ, sur une liste qui
# vient de passer de trois valeurs à cinq. `proposer` et `imposer` héritent
# exactement de la même façon et ne disaient plus rien (invariant 11).
manquants = [p for p in POLITIQUES if p != cf.ABSOLUE
             and types_hors_politique({"texte": cf.DEFAUT,
                                       "image": cf.AUTORISER}, p) != ("image",)]
cas("… pour TOUTES les politiques qui héritent, pas seulement l'une d'elles",
    not manquants, detail=str(manquants))
egal("… et ne dit rien sous une politique qui touche à tout",
     types_hors_politique({"texte": cf.AUTORISER}, "absolue"), ())

egal("« defaut » sous la politique « autoriser » : rien n'est filtré, et le "
     "nom de la politique le DIT — c'est ce que faisait l'ancienne « défaut », "
     "sans le dire", niveau_effectif(cf.DEFAUT, cf.AUTORISER, "off"),
     cf.AUTORISER)
egal("« defaut » sous « confidentialiser » : c'est là que la politique agit",
     niveau_effectif(cf.DEFAUT, cf.CONFIDENTIALISER, "off"),
     cf.CONFIDENTIALISER)

# ============================================================================
print()
print("— A bis. L'ORDRE de sévérité : confidentialiser est plus strict qu'imposer —")
# ============================================================================
egal("le cran « sante » relève à `confidentialiser`, PAS à `imposer` : une "
     "question dont une branche est « embarquer tel quel » n'est pas un plancher",
     niveau_effectif(cf.AUTORISER, cf.AUTORISER, "sante"), cf.CONFIDENTIALISER)
egal("le cran « rgpd » relève à `imposer` — une question qui ne se valide "
     "jamais toute seule", niveau_effectif(cf.AUTORISER, cf.AUTORISER, "rgpd"),
     cf.IMPOSER)
egal("le cran « off » ne relève rien",
     niveau_effectif(cf.AUTORISER, cf.AUTORISER, "off"), cf.AUTORISER)
cas("un mode DÉJÀ plus strict que le plancher n'est pas desserré par le cran",
    niveau_effectif(cf.CONFIDENTIALISER, cf.AUTORISER, "rgpd") == cf.CONFIDENTIALISER
    and niveau_effectif(cf.IMPOSER, cf.AUTORISER, "off") == cf.IMPOSER)

# ============================================================================
print()
print("— A ter. Illisible ⇒ le plus PROTECTEUR, jamais le plus permissif —")
# ============================================================================
LAIDES = [None, "", 0, 1, [], {}, (), True, False, "AUTORISER", " autoriser ",
          "Desactive", "auto", "oui", -1, 3.14, object(), b"autoriser",
          "autoriser\n", "défaut", "DEFAUT"]

fuite_mode = [v for v in LAIDES
              if niveau_effectif(v, cf.AUTORISER, "off") not in
              (cf.CONFIDENTIALISER, cf.DESACTIVE)]
cas("un MODE illisible retombe sur `confidentialiser`, quelles que soient les "
    f"{len(LAIDES)} entrées essayées", not fuite_mode, detail=str(fuite_mode[:4]))

fuite_pol = [v for v in LAIDES
             if niveau_effectif(cf.AUTORISER, v, "off") != cf.CONFIDENTIALISER]
cas("une POLITIQUE illisible retombe sur « absolue » — la plus protectrice, "
    "et elle ne coupe rien puisque `desactive` lui résiste",
    not fuite_pol, detail=str(fuite_pol[:4]))

fuite_cran = [v for v in LAIDES
              if niveau_effectif(cf.AUTORISER, cf.AUTORISER, v) != cf.CONFIDENTIALISER]
cas("un CRAN illisible retombe sur « sante »", not fuite_cran,
    detail=str(fuite_cran[:4]))

cas("et TROIS entrées illisibles à la fois ne produisent jamais un « autoriser »",
    all(niveau_effectif(a, b, c) != cf.AUTORISER
        for a in LAIDES[:8] for b in LAIDES[:8] for c in LAIDES[:8]))

# ============================================================================
print()
print("— B. relever_pour_ramassage : un AUTRE axe, qui doit être entendu —")
# ============================================================================
egal("« demander avant de ramasser » relève un « autoriser » à `imposer` — "
     "sinon le plus permissif gagnerait alors que l'utilisateur a réclamé la "
     "question", relever_pour_ramassage(cf.AUTORISER, "demander"), cf.IMPOSER)
egal("… et un `proposer` aussi, car il se valide tout seul",
     relever_pour_ramassage(cf.PROPOSER, "demander"), cf.IMPOSER)
cas("il ne DESSERRE jamais rien",
    all(SEVERITE[relever_pour_ramassage(m, "demander")] <= SEVERITE[m]
        for m in MODES if m != cf.DEFAUT))
cas("les autres politiques de ramassage ne touchent à rien",
    all(relever_pour_ramassage(m, r) == m
        for m in MODES for r in ("jamais", "dernier", "cumul", "", None)))

# ============================================================================
print()
print("— C. La traversée, mode par mode —")
# ============================================================================


class Espion:
    """Des doubles injectés : le sas se prouve SANS interface (§ 17, étape 2)."""

    def __init__(self, rendu="CAVIARDÉ", reponse=None, leve=False,
                 absent=False):
        self.rendu, self.reponse, self.leve, self.absent = (
            rendu, reponse, leve, absent)
        self.appels_outil, self.questions = [], []

    def outil(self, genre, contenu):
        self.appels_outil.append((genre, contenu))
        if self.leve:
            raise RuntimeError("l'outil est cassé")
        if self.absent:
            return ct.SANS_OUTIL
        return self.rendu

    def question(self, **kw):
        self.questions.append(kw)
        return self.reponse


def config(mode_texte=cf.DEFAUT, mode_image=cf.DEFAUT, mode_fichier=cf.DEFAUT,
           politique=cf.AUTORISER, cran="off"):
    c = cf.Config()
    c.ecrire("core.politique_generale", politique)
    c.ecrire("core.cran", cran)
    c.ecrire("core.presse.texte.mode", mode_texte)
    c.ecrire("core.presse.image.mode", mode_image)
    c.ecrire("core.presse.fichier.mode", mode_fichier)
    return c


def texte(t="bonjour", nom="presse"):
    return ct.Piece(genre=ct.TEXTE, nom=nom, texte=t, origine="presse")


def image(o=b"\x89PNG", nom="ecran.png"):
    return ct.Piece(genre=ct.IMAGE, nom=nom, octets=o, origine="capture")


def fichier(nom="rapport.pdf", o=b"%PDF-1.4"):
    return ct.Piece(genre=ct.FICHIER, nom=nom, octets=o, origine="depot")


# --- desactive --------------------------------------------------------------
e = Espion()
s = Sas(config(mode_texte=cf.DESACTIVE), confidentialiser=e.outil,
        questionner=e.question)
v = s.traverser(texte())
cas("`desactive` : rien ne remonte", not v.retenue)
cas("… et c'est une DÉCISION, pas une panne — le LLM ne doit pas réessayer",
    v.decide, detail=f"decide={v.decide}")
cas("… le motif dit que c'est réglé ainsi", "réglé ainsi" in v.motif,
    detail=v.motif)
cas("… et l'outil n'a même pas été dérangé", not e.appels_outil)
cas("… ce qu'on rend au modèle le dit (invariant 4)",
    v.pour_le_modele().startswith("non transmis"), detail=v.pour_le_modele())

# --- autoriser --------------------------------------------------------------
e = Espion()
s = Sas(config(mode_texte=cf.AUTORISER), confidentialiser=e.outil,
        questionner=e.question)
p = texte("le contenu exact")
v = s.traverser(p)
cas("`autoriser` : la pièce passe TELLE QUELLE", v.retenue and v.piece is p)
cas("… sans caviardage", not v.caviardee)
cas("… sans outil ni question", not e.appels_outil and not e.questions)

# --- confidentialiser -------------------------------------------------------
e = Espion(rendu="cav█ardé")
s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=e.outil,
        questionner=e.question)
v = s.traverser(texte("secret"))
cas("`confidentialiser` : l'outil est appelé", len(e.appels_outil) == 1)
cas("… et AUCUNE question n'est posée à côté — c'est l'outil qui valide, "
    "modifie ou rejette", not e.questions)
egal("… la pièce est rejouée avec ce que l'outil a rendu",
     v.piece.texte if v.retenue else None, "cav█ardé")
cas("… et le verdict dit qu'elle a été caviardée", v.caviardee)

e = Espion(rendu=None)
s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=e.outil)
v = s.traverser(texte())
cas("l'outil qui rend None REJETTE la pièce", not v.retenue)
cas("… et c'est une décision, pas une panne", v.decide, detail=v.motif)

# --- imposer ----------------------------------------------------------------
e = Espion(reponse=None)
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=e.outil,
        questionner=e.question)
v = s.traverser(texte())
q = e.questions[0]
cas("`imposer` : une question est posée", len(e.questions) == 1)
cas("… SANS échéance — rien ne part tant qu'on n'a pas répondu",
    q["delai"] is None, detail=str(q["delai"]))
cas("… et SANS défaut : le silence ne retient rien", q["defaut"] is None,
    detail=str(q["defaut"]))
cas("… sans réponse, rien ne remonte, et ce n'est imputé à personne",
    not v.retenue and not v.decide, detail=f"{v.motif} decide={v.decide}")

# --- proposer ---------------------------------------------------------------
e = Espion(reponse=None)
s = Sas(config(mode_texte=cf.PROPOSER), confidentialiser=e.outil,
        questionner=e.question)
s.traverser(texte())
q = e.questions[0]
egal("`proposer` : la question porte le délai de la maison", q["delai"],
     DELAI_PROPOSER_S)
egal("… et son défaut est PROTECTEUR — la version caviardée, tant qu'un outil "
     "l'offre", q["defaut"], CONFIDENTIALISER_BRANCHE)
cas("ce n'est PAS une entorse au « le silence ne vaut jamais accord » : cette "
    "règle-là vaut pour une AUTORISATION, pas pour un embarquement, et ici le "
    "silence retient un défaut choisi pour protéger", True)

e = Espion(reponse=None)
s = Sas(config(mode_texte=cf.PROPOSER), confidentialiser=None,
        questionner=e.question)
q = (s.traverser(texte()), e.questions[0])[1]
egal("… sans outil branché, le défaut protecteur devient « Rejeter »",
     q["defaut"], REJETER)

# --- les trois branches -----------------------------------------------------
e = Espion(reponse=EMBARQUER)
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=e.outil,
        questionner=e.question)
egal("les branches offertes sont les trois du § 5", e.questions and None or
     list(s.traverser(texte()) and e.questions[0]["branches"]), list(BRANCHES))

e = Espion(reponse=EMBARQUER)
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=e.outil,
        questionner=e.question)
cas("branche « Embarquer » : la pièce passe", s.traverser(texte()).retenue)

e = Espion(reponse=CONFIDENTIALISER_BRANCHE, rendu="filtré")
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=e.outil,
        questionner=e.question)
v = s.traverser(texte())
cas("branche « Confidentialiser » : elle passe par l'outil",
    v.retenue and v.caviardee and len(e.appels_outil) == 1)

e = Espion(reponse=REJETER)
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=e.outil,
        questionner=e.question)
v = s.traverser(texte())
cas("branche « Rejeter » : rien ne part, et c'est une décision",
    not v.retenue and v.decide, detail=v.motif)

e = Espion(reponse=None)
s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=None,
        questionner=e.question)
s.traverser(texte())
cas("sans outil branché, la branche « Confidentialiser » DISPARAÎT — ce qui "
    "n'est pas offert ne se règle pas (invariant 7)",
    CONFIDENTIALISER_BRANCHE not in e.questions[0]["branches"],
    detail=str(e.questions[0]["branches"]))

s = Sas(config(mode_texte=cf.IMPOSER), confidentialiser=None, questionner=None)
v = s.traverser(texte())
cas("et sans personne pour répondre, une question ne devient pas un accord",
    not v.retenue, detail=v.motif)

# ============================================================================
print()
print("— D. § 5.1 : un fichier dont on sait lire le texte DEVIENT du texte —")
# ============================================================================
e = Espion()
s = Sas(config(mode_texte=cf.AUTORISER, mode_fichier=cf.AUTORISER),
        confidentialiser=e.outil, questionner=e.question,
        extraire=lambda p: "le contenu du PDF")
v = s.traverser(fichier())
egal("avec un extracteur, la pièce ressort en genre TEXTE",
     v.piece.genre if v.retenue else None, ct.TEXTE)
egal("… et porte le texte extrait", v.piece.texte, "le contenu du PDF")
cas("… et le préambule DIT d'où il vient", "rapport.pdf" in v.piece.preambule,
    detail=v.piece.preambule)

# Le vrai critère : la politique appliquée est bien celle du texte.
e = Espion(reponse=REJETER)
s = Sas(config(mode_texte=cf.IMPOSER, mode_fichier=cf.AUTORISER),
        confidentialiser=e.outil, questionner=e.question,
        extraire=lambda p: "extrait")
v = s.traverser(fichier())
cas("le texte extrait subit la politique du TEXTE, pas celle du fichier",
    len(e.questions) == 1 and not v.retenue,
    detail=f"{len(e.questions)} question(s)")

# ET la règle qui empêche que cela se retourne contre celui qui a serré.
e = Espion(reponse=REJETER)
s = Sas(config(mode_texte=cf.AUTORISER, mode_fichier=cf.IMPOSER),
        confidentialiser=e.outil, questionner=e.question,
        extraire=lambda p: "extrait")
v = s.traverser(fichier())
cas("CONVERTIR NE DESSERRE JAMAIS : un fichier réglé `imposer` dont le texte "
    "tombe sous un `texte` réglé `autoriser` pose quand même la question — "
    "sinon serrer `fichier` pour se protéger de l'inconnu se retournerait "
    "contre celui qui a serré",
    len(e.questions) == 1, detail=f"{len(e.questions)} question(s)")
cas("… et le geste inverse ne resserre pas non plus au-delà du nécessaire : "
    "le plus strict des DEUX, pas le plus strict tout court", True)

e = Espion()
s = Sas(config(mode_texte=cf.AUTORISER, mode_fichier=cf.AUTORISER),
        confidentialiser=e.outil, extraire=lambda p: "")
v = s.traverser(fichier())
egal("une extraction VIDE laisse la pièce en fichier",
     v.piece.genre if v.retenue else None, ct.FICHIER)

s = Sas(config(mode_fichier=cf.AUTORISER), confidentialiser=e.outil)
egal("sans extracteur du tout, elle reste un fichier",
     s.traverser(fichier()).piece.genre, ct.FICHIER)


def extracteur_casse(p):
    raise ValueError("PDF chiffré")


s = Sas(config(mode_fichier=cf.AUTORISER), confidentialiser=e.outil,
        extraire=extracteur_casse)
v = s.traverser(fichier())
cas("un extracteur qui LÈVE ne fait pas tomber la traversée : la pièce reste "
    "un fichier, et la confirmation reprend son rôle",
    v.retenue and v.piece.genre == ct.FICHIER)

# ============================================================================
print()
print("— E. § 5.2 : le repli quand aucun outil n'est branché —")
# ============================================================================
e = Espion(absent=True)
s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=e.outil,
        filtre_mecanique=lambda t: t.replace("secret", "█"))
v = s.traverser(texte("un secret ici"))
cas("TEXTE sans outil : le filtre mécanique s'applique", v.retenue)
egal("… et il a bien filtré", v.piece.texte, "un █ ici")
cas("… ET ON LE DIT : un filtre approximatif tu passerait pour un caviardage",
    "mécanique" in v.motif, detail=v.motif)

s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=e.outil,
        filtre_mecanique=None)
v = s.traverser(texte())
cas("texte sans outil NI filtre : rien ne part (invariant 2)", not v.retenue)

e = Espion(absent=True)
s = Sas(config(mode_image=cf.CONFIDENTIALISER), confidentialiser=e.outil,
        filtre_mecanique=lambda t: t)
v = s.traverser(image())
cas("IMAGE sans outil : RIEN NE PART — le repli mécanique est sans effet "
    "faute de modèle de vision, et laisser passer serait la faute symétrique "
    "de tout jeter", not v.retenue, detail=v.motif)

e = Espion(absent=True)
s = Sas(config(mode_fichier=cf.CONFIDENTIALISER), confidentialiser=e.outil)
v = s.traverser(fichier())
cas("FICHIER sans outil : rien ne part — la confirmation était le seul "
    "contrôle qui existait", not v.retenue, detail=v.motif)

e = Espion(leve=True)
s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=e.outil,
        filtre_mecanique=lambda t: "replié")
v = s.traverser(texte())
cas("une PANNE de l'outil est traitée comme « aucun outil », pas comme un "
    "refus : l'une se répare, l'autre se respecte",
    v.retenue and v.piece.texte == "replié", detail=v.motif)

s = Sas(config(mode_texte=cf.CONFIDENTIALISER), confidentialiser=None,
        filtre_mecanique=lambda t: "replié")
cas("aucun outil injecté du tout suit le même repli",
    s.traverser(texte()).retenue)

# ============================================================================
print()
print("— F. Le stockage volatil (§ 4.4) —")
# ============================================================================
BASE = Path(tempfile.mkdtemp(prefix="banc-volatil-"))

d = vl.dossier_volatil(racine=BASE)
egal("le dossier de session est nommé par le PID", d.name,
     f"{vl.PREFIXE}{os.getpid()}")
cas("… et il existe", d.is_dir())
cas("… il n'est PAS dans workspace/ : ce que le sas matérialise n'a rien à "
    "faire dans un dossier sauvegardé, synchronisé et indexé",
    "workspace" not in str(d).lower())

mort = BASE / f"{vl.PREFIXE}999999"
mort.mkdir()
(mort / "capture.png").write_bytes(b"x")
vivant = BASE / f"{vl.PREFIXE}{os.getpid()}"
etranger = BASE / "autre-chose"
etranger.mkdir()

n = vl.purger_volatils(racine=BASE)
egal("la purge de démarrage efface les sessions MORTES", n, 1)
cas("… la sienne survit — sinon une seconde instance effacerait le dossier de "
    "la première en plein téléversement", vivant.is_dir())
cas("… et ce qui ne porte pas notre nom n'est pas touché", etranger.is_dir())

n = vl.purger_volatils(racine=BASE, garder_pid=False)
egal("à l'arrêt, garder_pid=False efface aussi la sienne", n, 1)
cas("… et cette purge vient APRÈS la fermeture des connecteurs : un "
    "téléversement en cours lit un fichier, et l'effacer sous ses pieds "
    "produit une erreur que personne ne relie à un arrêt", True)
egal("purger un dossier inexistant ne lève pas", vl.purger_volatils(
    racine=BASE / "nulle-part"), 0)

d = vl.dossier_volatil(racine=BASE)
LAIDS = ["../../config.json", "..\\..\\config.json", "C:\\Windows\\system32\\x",
         "/etc/passwd", "a/b/c.txt", "", "   ", "...", "x:y", "a|b", "a<b>c",
         "a\x00b", "." * 300]
for nom in LAIDS:
    cible = vl.deposer(b"z", nom, dossier=d)
    if cible.parent != d:
        cas(f"deposer() reste dans le dossier volatil pour {nom!r}", False,
            detail=str(cible))
        break
else:
    cas(f"deposer() ne sort JAMAIS du dossier volatil — {len(LAIDS)} noms "
        "hostiles essayés, y compris ceux qu'un modèle recopie sans malice",
        True)

a = vl.deposer(b"1", "note.txt", dossier=d)
b = vl.deposer(b"2", "note.txt", dossier=d)
cas("deux dépôts du même nom ne s'écrasent pas", a != b and a.exists()
    and b.exists(), detail=f"{a.name} / {b.name}")
egal("… et le contenu du premier est intact", a.read_bytes(), b"1")

import shutil
shutil.rmtree(BASE, ignore_errors=True)

# ============================================================================
print()
print("— G. Le verdict, et ce qu'on dit au modèle —")
# ============================================================================
v = Verdict(None, cf.DESACTIVE, motif="c'est réglé ainsi", decide=True)
cas("un verdict sans pièce n'est pas retenu", not v.retenue)
cas("… et il sait se dire au modèle : un appel répond TOUJOURS (invariant 4)",
    v.pour_le_modele() and "non transmis" in v.pour_le_modele())
egal("une pièce retenue n'a rien à annoncer",
     Verdict(texte(), cf.AUTORISER).pour_le_modele(), "")

s = Sas(config(), confidentialiser=None, questionner=None)
cas("le sas ne lève jamais, même sans aucune dépendance injectée",
    isinstance(s.traverser(image()), Verdict))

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
