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
"""Acceptation de LA QUESTION UNIQUE — étape 24.

Rapporté en séance, et c'est le grief entier : « je ne veux pas avoir une
demande pour autoriser une fonction du LLM, puis que l'on me repose la question
pour savoir si je valide ou pas le retour, ou si je le confidentialise. »

Deux fenêtres par appel d'outil. La première demandait l'autorisation, la
seconde — le résultat revenu — demandait s'il pouvait partir, et sous quelle
forme. Un garde-fou sollicité vingt fois par séance finit par être cliqué sans
être lu : le nombre de questions ne protège pas, il use.

Or le contrat le disait déjà. `ct.Reponse` porte un champ `caviarder` et une
docstring sans ambiguïté — *« L'utilisateur répond dans la MÊME question :
refuser / autoriser tel quel / autoriser caviardé / toujours. Le choix de
caviarder se prend au moment où l'on lit l'aperçu, PAS dans une seconde
fenêtre. »* Le champ était déclaré, documenté, et posé nulle part. C'est le
troisième contrat déclaré-non-branché de ce dossier, après `sans_question()` et
la mémorisation de la voie impérative.

Ce banc éprouve les deux moitiés — la question qui offre, et le sas qui
honore — et surtout **ce qu'un « oui » donné à la porte ne doit PAS pouvoir
rouvrir**. C'est là que se joue la sûreté : une seule question ne vaut mieux
que deux que si elle ne peut pas défaire ce que les réglages ont fermé.

    python tests/etape24_question_unique.py
"""

import ast
import logging
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core.porte.porte import (MASQUE, Memoire, NON, OUI, Porte, TOUJOURS,
                              TOUJOURS_MASQUE)
from core.porte.questions import FileQuestions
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


MUET = logging.getLogger("banc.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent


def config(politique="imposer", mode_du_mod=None):
    c = cf.Config(racine=RACINE)
    c.ecrire("core.politique_generale", politique)
    if mode_du_mod:
        c.ecrire("mcp.poste.politiques", {ct.TEXTE: mode_du_mod,
                                          ct.IMAGE: mode_du_mod})
    return c


def banc(politique="imposer", mode_du_mod=None):
    c = config(politique, mode_du_mod)
    sas = Sas(c, confidentialiser=lambda g, contenu: "[MASQUE]", journal=MUET)
    f = FileQuestions(pas=0.005)
    porte = Porte(c, f, memoire=Memoire(cfg=c, journal=MUET), journal=MUET,
                  question_de_retour=sas.interrogerait,
                  reglages_confidentiels=sas.reglages_pour_confidentialiser)
    return porte, sas, f, c


def outil(genre=ct.IMAGE, nom="ecran_voir"):
    return {"nom": nom, "risque": ct.LECTURE, "droits": ["capturer"],
            "genre_retour": genre, "origine": "capture",
            "description": "Capturer l'écran."}


def demander(porte, f, reponse, o=None, ident="poste"):
    """Pose la question sur un fil, répond, rend (Decision, Question)."""
    boite = {}
    t = threading.Thread(
        target=lambda: boite.update(d=porte.autoriser(o or outil(), {},
                                                      ident=ident)),
        daemon=True)
    t.start()
    fin = time.monotonic() + 3.0
    while time.monotonic() < fin and f.en_attente() == 0:
        time.sleep(0.005)
    if f.en_attente() == 0:
        t.join(1)
        return boite.get("d"), None
    q = f.prochaine()
    f.repondre(q.id, reponse)
    t.join(3)
    return boite.get("d"), q


def piece(genre=ct.TEXTE):
    """NEUVE à chaque fois : le sas marque `filtree` au passage, et une pièce
    déjà marquée ne rejoue pas la décision — ce qui masquerait le critère."""
    if genre == ct.TEXTE:
        return ct.Piece(genre=ct.TEXTE, nom="n", texte="secret du patient",
                        origine="presse")
    return ct.Piece(genre=ct.IMAGE, nom="n", octets=b"\x89PNG...",
                    origine="capture")


# ============================================================================
print("— A. Une question, et elle porte les deux décisions —")
# ============================================================================
p, s, f, c = banc()
egal("le sas dirait bien qu'il interrogerait sur ce genre",
     s.interrogerait(ct.IMAGE, "mcp", "poste"), True)
d, q = demander(p, f, OUI)
egal("la fenêtre offre CINQ réponses, pas trois — et « Oui » comme « Non » ne bougent PAS de leur place : un habitué qui vise le second bouton pour refuser ne doit pas y trouver un accord", q.options,
     [OUI, NON, MASQUE, TOUJOURS, TOUJOURS_MASQUE])
cas("… et elle DIT ce qui va remonter — sans quoi « masqué » demanderait de "
    "masquer on ne sait quoi, et « oui » ferait accepter à l'aveugle",
    "une image" in (q.message or ""), detail=(q.message or "")[:120])
cas("… et que la réponse vaut AUSSI pour ce retour",
    "aucune seconde question" in (q.message or ""))

egal("« Oui » accorde, et règle le retour sur « tel quel »",
     (d.accordee, d.caviarder), (True, False))
d, _ = demander(p, f, MASQUE)
egal("« Oui, masqué » accorde, et règle le retour sur le feutre",
     (d.accordee, d.caviarder), (True, True))
d, _ = demander(p, f, NON)
egal("« Non » refuse, et ne règle rien", (d.accordee, d.caviarder),
     (False, None))

# ============================================================================
print()
print("— B. On n'offre le masquage QUE là où le sas interrogerait —")
# ============================================================================
p, s, f, c = banc()
d, q = demander(p, f, OUI, o=outil(genre=ct.AUCUN))
egal("un outil qui ne fait RIEN remonter garde les trois réponses d'avant",
     q.options, [OUI, NON, TOUJOURS])
egal("… et sa décision ne règle aucun retour : il n'y en a pas",
     d.caviarder, None)

for politique, pourquoi in (
        ("autoriser", "le genre passe sans question : offrir « masqué » "
                      "suggérerait un choix qui n'existe pas"),
        ("absolue", "le caviardage est imposé à TOUT : le proposer serait "
                    "mensonger, le sas l'appliquera quoi qu'on réponde")):
    p2, s2, f2, _ = banc(politique)
    d2, q2 = demander(p2, f2, OUI)
    egal(f"politique « {politique} » — {pourquoi}", q2.options,
         [OUI, NON, TOUJOURS])

for mode in ("desactive", "confidentialiser"):
    p2, s2, f2, _ = banc("imposer", mode_du_mod=mode)
    d2, q2 = demander(p2, f2, OUI)
    egal(f"genre réglé « {mode} » chez le mod : rien de plus n'est offert",
         q2.options, [OUI, NON, TOUJOURS])

pv, sv, fv, _ = banc()
pv._question_de_retour = None
d3, q3 = demander(pv, fv, OUI)
egal("SANS lecteur branché — au banc, dans un montage sans sas — la porte "
     "pose la question d'aujourd'hui : elle ne devine pas une politique "
     "qu'elle ne connaît pas", q3.options, [OUI, NON, TOUJOURS])


class Casse:
    def __call__(self, *a):
        raise RuntimeError("boum")


pv._question_de_retour = Casse()
d3, q3 = demander(pv, fv, OUI)
egal("… et un lecteur qui LÈVE n'offre rien non plus : le doute dit NON, "
     "parce qu'une promesse à moitié tenue sur une donnée sensible ne se "
     "rattrape pas", q3.options, [OUI, NON, TOUJOURS])

# ============================================================================
print()
print("— C. Le sas HONORE la décision, et ne repose pas la question —")
# ============================================================================
p, s, f, c = banc()
v = s.traverser(piece(), espace="mcp", ident="poste", accord=False)
egal("« Oui » à la porte → la pièce passe telle quelle, sans une seconde "
     "fenêtre", (bool(v.retenue), v.piece.texte),
     (True, "secret du patient"))
v = s.traverser(piece(), espace="mcp", ident="poste", accord=True)
egal("« Oui, masqué » → elle passe par le feutre, sans une seconde fenêtre",
     (bool(v.retenue), v.piece.texte), (True, "[MASQUE]"))

# Et SANS décision, le comportement d'avant est intact.
_pose = []
s2 = Sas(config(), confidentialiser=lambda g, x: "[MASQUE]", journal=MUET)
s2._question = lambda **kw: (_pose.append(kw), "embarquer")[1]
v = s2.traverser(piece(), espace="mcp", ident="poste")
egal("sans décision prise à la porte, le sas pose SA question — le chemin "
     "d'avant n'est pas retiré, il n'est plus emprunté", len(_pose), 1)

_pose.clear()
s2.traverser(piece(), espace="mcp", ident="poste", accord=False)
egal("… et avec une décision, il ne la pose PAS", len(_pose), 0)

# ============================================================================
print()
print("— D. Ce qu'un « Oui » à la porte ne peut PAS rouvrir —")
# ============================================================================
# C'est ici que se joue la sûreté. Une seule question ne vaut mieux que deux
# que si elle ne peut pas défaire ce que les réglages ont fermé. La garde
# tient à UN fait de structure : `accord` est consulté À LA FIN de
# `traverser`, après `desactive`, après `autoriser`, après
# `confidentialiser` — donc après que `niveau_effectif` a composé la politique
# générale, le cran et le mode du genre.
s = Sas(config("absolue"), confidentialiser=lambda g, x: "[MASQUE]",
        journal=MUET)
v = s.traverser(piece(), espace="mcp", ident="poste", accord=False)
egal("politique ABSOLUE + « Oui, tel quel » → caviardé quand même : « absolue » "
     "passe devant les réglages particuliers, et devant celui-ci aussi",
     v.piece.texte, "[MASQUE]")

s = Sas(config("imposer", "desactive"), confidentialiser=lambda g, x: "[M]",
        journal=MUET)
v = s.traverser(piece(), espace="mcp", ident="poste", accord=False)
cas("genre DÉSACTIVÉ + « Oui » → rien ne remonte : « ce genre ne remonte pas » "
    "est une décision, et un accord donné en amont ne la rouvre pas",
    not v.retenue, detail=v.motif)
cas("… et le motif le dit, pour que le modèle ne réessaie pas",
    "réglé ainsi" in (v.motif or ""), detail=v.motif)

s = Sas(config("imposer", "confidentialiser"),
        confidentialiser=lambda g, x: "[MASQUE]", journal=MUET)
v = s.traverser(piece(), espace="mcp", ident="poste", accord=False)
egal("genre CONFIDENTIALISER + « Oui, tel quel » → caviardé quand même : un "
     "feutre imposé ne se négocie pas à la porte", v.piece.texte, "[MASQUE]")

# ÉPROUVÉ SUR L'ARBRE — la position de la garde, pas le texte qui l'explique.
_src = (RACINE / "core" / "sas" / "__init__.py").read_text(encoding="utf-8")
_trav = next(n for n in ast.walk(ast.parse(_src))
             if isinstance(n, ast.FunctionDef) and n.name == "traverser")
# LA DOCSTRING EST UN NŒUD DE L'ARBRE, et elle NOMME `accord` — la sonde
# naïve le trouvait donc en position 0 et concluait à l'envers. On ne regarde
# que les `if`, c'est-à-dire ce qui décide vraiment.
_rangs = {}
for i, n in enumerate(_trav.body):
    if not isinstance(n, ast.If):
        continue
    d = ast.dump(n.test)
    for cle, mot in (("desactive", "DESACTIVE"), ("autoriser", "AUTORISER"),
                     ("confidentialiser", "CONFIDENTIALISER"),
                     ("accord", "accord")):
        if mot in d and cle not in _rangs:
            _rangs[cle] = i
cas("la garde d'`accord` est éprouvée APRÈS les trois modes qui ne se "
    "négocient pas — c'est la position, et elle seule, qui garantit qu'un "
    "« oui » ne rouvre rien",
    _rangs.get("accord", -1) > max(_rangs.get("desactive", 99),
                                   _rangs.get("autoriser", 99),
                                   _rangs.get("confidentialiser", 99)),
    detail=str(_rangs))

# ============================================================================
print()
print("— E. « Toujours » couvre le retour, sinon il n'éteint rien —")
# ============================================================================
p, s, f, c = banc()
d, q = demander(p, f, TOUJOURS)
egal("« Toujours » accorde et règle le retour sur « tel quel » — sans quoi la "
     "seconde question reviendrait à chaque appel d'un outil dont on vient "
     "précisément de demander qu'il ne dérange plus",
     (d.accordee, d.memorisee, d.caviarder), (True, True, False))
d2, q2 = demander(p, f, OUI)
egal("… et l'appel SUIVANT ne pose plus aucune question", q2, None)
egal("… tout en réglant encore le retour", d2.caviarder, False)
cas("… en le disant", "toujours" in (d2.motif or "").lower(), detail=d2.motif)

# ============================================================================
print()
print("— E bis. « Toujours masqué » : enregistrer le RESSERREMENT —")
# ============================================================================
# Demandé explicitement : « pouvoir spécifier avant exécution si on validait ou
# non, ou s'il fallait ENREGISTRER une confidentialisation pour toute remontée
# d'infos, quelle qu'en soit la nature ». La première livraison ne masquait que
# l'appel courant ; pour le rendre durable il fallait aller chercher un réglage
# dans un onglet — c'est-à-dire la friction qu'on cherche à supprimer.
p, s, f, c = banc()
d, q = demander(p, f, TOUJOURS_MASQUE)
egal("« Toujours masqué » accorde CET appel et masque son retour",
     (d.accordee, d.caviarder), (True, True))
for g in ct.GENRES:
    egal(f"… et tout ce que ce module remontera est masqué — « {g} » compris, "
         f"« quelle qu'en soit la nature »",
         c.politique("mcp", "poste", g), "confidentialiser")
egal("l'accord est rangé sous la CONFIDENTIALITÉ, pas sous un outil : le "
     "ranger comme un blanc-seing ferait lire dans la pastille 🔓 un accord "
     "qu'on n'a pas donné",
     [a.cle for a in p.memoire.accords()], ["mcp.poste.confidentialite"])
cas("… et il se retire, comme tous les autres",
    p.memoire.oublier("mcp.poste.confidentialite") is not None)
egal("… ce qui REND au genre son réglage d'avant",
     c.politique("mcp", "poste", ct.TEXTE), "defaut")

p, s, f, c = banc()
demander(p, f, TOUJOURS_MASQUE)
egal("après coup, le sas n'interroge plus sur ce genre",
     s.interrogerait(ct.TEXTE, "mcp", "poste"), False)
v = s.traverser(piece(), espace="mcp", ident="poste")
egal("… et une pièce remonte MASQUÉE, sans qu'on redemande rien",
     v.piece.texte, "[MASQUE]")
d2, q2 = demander(p, f, OUI)
cas("mais l'AUTORISATION, elle, se redemande : on a enregistré un "
    "resserrement, pas un accord", q2 is not None)

# LE POINT QUI COMPTE : on peut toujours RESSERRER.
p, s, f, c = banc()
d, q = demander(p, f, OUI, o=dict(outil(), risque=ct.EXECUTION))
cas("un outil de classe « execution » n'offre PAS « Toujours » — "
    "`SANS_BLANC_SEING` interdit de mémoriser son autorisation",
    TOUJOURS not in (q.options or []), detail=str(q.options))
cas("… mais il offre « Toujours masqué » : cette règle n'a jamais interdit de "
    "RESSERRER, et masquer davantage ne peut pas nuire",
    TOUJOURS_MASQUE in (q.options or []), detail=str(q.options))

pv, sv, fv, _ = banc()
pv._reglages_confidentiels = None
d3, q3 = demander(pv, fv, OUI)
cas("sans lecteur de réglages branché, la cinquième réponse ne s'offre pas — "
    "promettre un enregistrement qu'on ne saurait pas poser serait pire que "
    "de ne rien promettre", TOUJOURS_MASQUE not in (q3.options or []),
    detail=str(q3.options))

# ============================================================================
print()
print("— F. Le contrat déclaré est enfin branché —")
# ============================================================================
_pp = (RACINE / "core" / "porte" / "porte.py").read_text(encoding="utf-8")
_orc = (RACINE / "core" / "orchestrateur.py").read_text(encoding="utf-8")
cas("`Reponse.caviarder` / `Decision.caviarder` ne sont plus des champs morts",
    "caviarder=True" in _pp and "caviarder=False" in _pp)
cas("la décision voyage de la porte au sas par l'orchestrateur — sans ce "
    "passage, la réponse se perdrait entre les deux moitiés d'une décision "
    "unique", "accord=decision.caviarder" in _orc)
_arbre = ast.parse(_pp)
_poser = next(n for n in ast.walk(_arbre)
              if isinstance(n, ast.FunctionDef) and n.name == "_poser")
cas("`_poser` REÇOIT les options au lieu de les reconstruire : deux listes "
    "pour une seule question, c'est un bouton promis par l'une et absent de "
    "l'autre", any(a.arg == "options" for a in _poser.args.kwonlyargs))

# ============================================================================
print()
print("— G. La capture faite PENDANT l'appel ne repose pas la question —")
# ============================================================================
# LA SECONDE FENÊTRE VENAIT DE LÀ, et ce banc ne la voyait pas. La porte règle
# l'appel et son retour en une question ; l'orchestrateur porte la réponse au
# sas quand le résultat revient. Mais une capture d'écran traverse le sas UNE
# PREMIÈRE FOIS chez `Hote.capturer_ecran`, pendant l'appel, pour que le module
# ne voie jamais l'image brute — et cette traversée-là ne savait rien de la
# réponse : sous « imposer », elle reposait la question à trois branches.
# Rapporté le 23 septembre 2026 : « je voulais que l'autorisation inclue
# l'option de confidentialisation, et là plus besoin de demander à embarquer
# les écrans ».
from core.hote import Vue                                        # noqa: E402
try:
    from core.sas import EMBARQUER as _EMB
except ImportError:                                              # pragma: no cover
    _EMB = "Embarquer"


class _Entree:
    espace, nom, manifeste = "mcp", "poste", None


class _Corps:
    def __init__(self, sas):
        self.sas = sas
        self._capturer = lambda ecrans: [ct.Piece(
            genre=ct.IMAGE, nom="ecran1.png", octets=b"\x89PNG-brut",
            origine="capture")]


_questions = []
_cg = config("imposer")
_sg = Sas(_cg,
          confidentialiser=lambda g, contenu: b"MASQUE",
          questionner=lambda **kw: (_questions.append(kw), _EMB)[1],
          journal=MUET)
_vue = Vue(_Corps(_sg), _Entree())
_vue.capturer_ecran()
egal("sans réponse portée, la capture repose la question à trois branches — "
     "c'est la seconde fenêtre du grief, et elle vient d'ICI, pas du retour",
     len(_questions), 1)
_questions.clear()
with _vue.porter_accord(False):
    _pieces = _vue.capturer_ecran()
egal("« Oui » à la porte : la capture passe SANS seconde question",
     len(_questions), 0)
cas("… et telle quelle", bool(_pieces) and _pieces[0].octets == b"\x89PNG-brut")
with _vue.porter_accord(True):
    _pieces = _vue.capturer_ecran()
egal("« Oui, masqué » à la porte : aucune question non plus", len(_questions), 0)
cas("… et la capture passe par le feutre — la réponse vaut pour le retour, "
    "quel que soit l'endroit où il traverse",
    bool(_pieces) and _pieces[0].octets == b"MASQUE")
_vue.capturer_ecran()
egal("hors de l'appel, la réponse ne survit pas : une capture faite pour autre "
     "chose redemande", len(_questions), 1)
cas("l'orchestrateur PORTE la réponse à l'hôte le temps de l'appel du module — "
    "sans ce passage, la première traversée ne peut rien savoir de la porte",
    "porter_accord" in _orc and "with contexte:" in _orc)

# ============================================================================
print()
print("— H. Trois écrans, UNE question —")
# ============================================================================
# Demandé en ces mots, le 23 septembre 2026 : « l'embarquement doit concerner
# les 3 écrans à la fois … il faut intelligemment demander à l'utilisateur
# d'arbitrer une fois pour plusieurs choses, sinon il n'en finit pas et va
# arbitrer à la serpe et laisser passer des énormités ». Trois écrans faisaient
# trois questions à trois branches, l'une derrière l'autre.
try:
    from core.sas import CONFIDENTIALISER_BRANCHE as _CONF, REJETER as _REJ
except ImportError:                                              # pragma: no cover
    _CONF, _REJ = "Confidentialiser", "Rejeter"


def _trois():
    return [ct.Piece(genre=ct.IMAGE, nom=f"ecran{i}.png", octets=b"PNG%d" % i,
                     origine="capture") for i in (1, 2, 3)]


def _sas_qui_repond(reponse, journal_questions):
    return Sas(config("imposer"),
               confidentialiser=lambda g, contenu: b"MASQUE",
               questionner=lambda **kw: (journal_questions.append(kw),
                                         reponse)[1],
               journal=MUET)


_qs = []
_verdicts = _sas_qui_repond(_EMB, _qs).traverser_ensemble(
    _trois(), espace="mcp", ident="poste")
egal("trois écrans d'une même action : UNE question, pas trois", len(_qs), 1)
cas("… dont l'aperçu NOMME les trois — on arbitre sur ce qu'on voit",
    all(f"ecran{i}.png" in _qs[0]["apercu"] for i in (1, 2, 3))
    and "3 image" in _qs[0]["apercu"], detail=_qs[0]["apercu"])
egal("« Embarquer » les laisse partir toutes les trois, telles quelles",
     [v.piece.octets for v in _verdicts], [b"PNG1", b"PNG2", b"PNG3"])

_qs = []
_verdicts = _sas_qui_repond(_CONF, _qs).traverser_ensemble(
    _trois(), espace="mcp", ident="poste")
egal("« Confidentialiser » : toujours UNE question", len(_qs), 1)
egal("… et le feutre passe ensuite écran PAR écran — c'est lui qui arbitre "
     "chaque image, pas une question de plus",
     [v.piece.octets for v in _verdicts], [b"MASQUE"] * 3)

_qs = []
_verdicts = _sas_qui_repond(_REJ, _qs).traverser_ensemble(
    _trois(), espace="mcp", ident="poste")
egal("« Rejeter » n'en transmet aucune", [v.retenue for v in _verdicts],
     [False] * 3)
cas("… et le dit comme un rejet, pas comme une panne",
    all(v.decide and "rejet" in (v.motif or "") for v in _verdicts))

_qs = []
_verdicts = _sas_qui_repond(_EMB, _qs).traverser_ensemble(
    _trois(), espace="mcp", ident="poste", accord=False)
egal("une réponse déjà donnée à la porte se respecte : aucune question, "
     "même pour trois", len(_qs), 0)
egal("… et tout part", sum(1 for v in _verdicts if v.retenue), 3)

_qs = []
_verdicts = _sas_qui_repond(_EMB, _qs).traverser_ensemble(
    _trois()[:1], espace="mcp", ident="poste")
egal("une pièce seule prend le chemin d'avant : une question", len(_qs), 1)

# ET C'EST LE CHEMIN QUE PREND LA CAPTURE. Sous « nevermind_embarque », la porte
# accorde sans question et ne tranche pas le retour : la capture de trois écrans
# doit alors poser UNE question, et une seule.
_qs = []
_sg3 = _sas_qui_repond(_EMB, _qs)


class _Corps3:
    def __init__(self, sas):
        self.sas = sas
        self._capturer = lambda ecrans: _trois()


_vue3 = Vue(_Corps3(_sg3), _Entree())
with _vue3.porter_accord(None):
    _pieces3 = _vue3.capturer_ecran()
egal("`capturer_ecran` sur trois écrans, retour non tranché : UNE question",
     len(_qs), 1)
egal("… et les trois reviennent", len(_pieces3 or []), 3)
cas("les résultats d'outil passent par le même chemin : trois pièces, une "
    "question", "traverser_ensemble" in _orc)

# ET LE GESTE DE L'UTILISATEUR AUSSI. Constaté le 2026-09-29 : « si je fais
# une copie d'écran, j'ai deux notifs qui me demandent la même chose ».
# `traverser_ensemble` avait été branché sur les captures du MODÈLE ; le 📸,
# le 📋 et le dépôt de l'utilisateur traversaient encore pièce PAR pièce.
import ast as _ast                                                # noqa: E402

_fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_geste = next((n for n in _ast.walk(_ast.parse(_fen))
               if isinstance(n, _ast.FunctionDef)
               and n.name == "_traverser_en_fond"), None)
_travail = next((n for n in _ast.walk(_geste)
                 if isinstance(n, _ast.FunctionDef) and n.name == "travail"),
                None) if _geste else None
_corps_travail = _ast.unparse(_travail) if _travail else ""
cas("le geste de l'utilisateur — 📸, 📋, dépôt — pose lui aussi UNE question "
    "pour toutes ses pièces", "traverser_ensemble(pieces)" in _corps_travail,
    detail=_corps_travail[:200])
cas("… et ne traverse plus pièce par pièce dans son chemin ordinaire",
    "self.sas.traverser(piece)" not in _corps_travail)
cas("… le chemin d'avant reste en REPLI : une question groupée qui lève ne "
    "doit pas emporter les trois captures",
    "un_par_un()" in _corps_travail and "except Exception" in _corps_travail)
_qs = []
_verdicts = _sas_qui_repond(_EMB, _qs).traverser_ensemble(_trois())
egal("appelé comme le geste l'appelle — sans module : UNE question",
     len(_qs), 1)
egal("… et les trois écrans sont retenus",
     sum(1 for v in _verdicts if v.retenue), 3)

# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Une action de l'agent coûte UNE question, qui règle l'appel et son "
      "retour — et rien de ce que les réglages ont fermé ne se rouvre par "
      "cette porte-là.")
