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
"""Acceptation des TROIS VÉRIFICATIONS et de LA MESURE DES DOUBLES — étape 34.

`docs/briefing_notifications_et_embarquement.md`, § 5 et étape 1 du § 7. **Aucun
comportement ne change** : on vérifie, et l'on pose de quoi mesurer.

Le § 5 demande trois choses, et chacune se gagne ici sur le COMPORTEMENT :

  • **Un seul arbitrage par action** (décision 4). Le grief est entier : « je ne
    veux pas avoir une demande pour autoriser une fonction du LLM, puis que
    l'on me repose la question pour savoir si je valide le retour ». L'étape 24
    éprouve les deux moitiés séparément — la porte qui offre, le sas qui
    honore — et ne relie les deux qu'en CHERCHANT DEUX PHRASES DANS LA SOURCE
    de l'orchestrateur. Une jointure éprouvée sur du texte n'est pas éprouvée :
    ce banc-ci fait partir un vrai appel, du catalogue jusqu'au sas, et COMPTE
    les questions réellement posées.

  • **L'hypothèse des doubles.** Certaines applications font avancer le numéro
    de séquence plusieurs fois pour une seule copie : deux séquences, un même
    contenu, deux questions. La mesure d'abord, la correction ensuite — on ne
    corrige pas une hypothèse.

  • **Qui lit `Piece.remplace`.** Sous `dernier`, la copie suivante périme la
    précédente dans la file. L'antichambre devra garder cette règle, donc il
    faut savoir qui la porte — et personne d'autre.

**LA MESURE NE DIT JAMAIS LE CONTENU.** Séquence, genre, empreinte. Une mesure
posée pour protéger la confidentialité et qui journaliserait ce qu'elle mesure
serait la pire des deux : la fuite, plus la bonne conscience.

    python tests/etape34_mesure_des_doubles.py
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
from core import journal_session as js
from core import orchestrateur as orc
from core import sources as src
from core.hote import HoteCorps, Vue
from core.porte.porte import MASQUE, Memoire, NON, OUI, Porte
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


MUET = logging.getLogger("banc.doubles.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent

# Un contenu RECONNAISSABLE : s'il réapparaît quelque part dans la mesure, on
# le verra. C'est la seule façon d'éprouver « jamais le contenu » — compter les
# champs ne prouverait rien, il suffirait d'en ajouter un.
SECRET = "Monsieur DUPONT, IPP 0123456, hospitalisé le 3 mars"


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, valeur in reglages.items():
        c.ecrire(cle, valeur)
    return c


# ============================================================================
# Les doublures
# ============================================================================
class FaussePresse:
    """Le presse-papier de Windows, doublé — personne ne peut faire changer un
    vrai presse-papier au bon moment, et un banc qui écrirait dedans détruirait
    ce que celui qui le lance y gardait."""

    def __init__(self, contenu=SECRET, genre=ct.TEXTE):
        self._seq = 100
        self.contenu, self.genre = contenu, genre
        self.lectures = 0
        self.motif_scelle = ""

    def copier(self, contenu=None, genre=None):
        if contenu is not None:
            self.contenu = contenu
        if genre is not None:
            self.genre = genre
        self._seq += 1

    def rebondir(self):
        """UNE SEULE COPIE, DEUX SÉQUENCES. C'est l'hypothèse du § 1, telle
        qu'Office et l'historique du presse-papier la produisent : le contenu
        ne bouge pas, le numéro avance deux fois."""
        self._seq += 1

    def sequence(self):
        return self._seq

    def genre_disponible(self):
        return self.genre if self.contenu else ""

    def scelle(self):
        return self.motif_scelle

    def lire(self, genre):
        self.lectures += 1
        if genre == ct.TEXTE:
            return ct.Piece(genre=ct.TEXTE, nom="presse-papier",
                            texte=self.contenu, origine="presse")
        return ct.Piece(genre=genre, nom="presse-papier", octets=b"IMG",
                        origine="presse")

    def ecrire(self, texte):
        self._seq += 1


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += s


def veilleur(ramassage="dernier", mode="autoriser", presse=None, horloge=None,
             **kw):
    c = config(**{"core.presse.texte.ramassage": ramassage,
                  "core.presse.texte.mode": mode,
                  "core.presse.image.ramassage": ramassage,
                  "core.presse.image.mode": mode})
    depots = []
    p = presse or FaussePresse()
    v = src.Veilleur(c, Sas(c, journal=MUET), deposer=depots.append,
                     presse=p, journal=MUET,
                     **({"horloge": horloge} if horloge else {}), **kw)
    return v, p, depots, c


# ============================================================================
print("— A. Vérification 1 : UNE action de l'agent, UNE question —")
# ============================================================================
# Le chemin entier, et non ses deux moitiés : catalogue → porte → module →
# hôte (première traversée du sas, pendant l'appel) → orchestrateur (seconde
# traversée, au retour). On compte ce qu'un humain aurait vu s'afficher.
class Entree:
    espace, nom = "mcp", "poste"

    class manifeste:
        droits = ()


class ModuleEcran:
    """Un mod qui capture, comme `MCP/poste` : il ne voit jamais l'image brute,
    c'est l'hôte qui la fait passer au sas pendant l'appel."""

    def __init__(self, hote):
        self.hote = hote
        self.appels = 0

    def appeler(self, nom, arguments):
        self.appels += 1
        pieces = self.hote.capturer_ecran() or []
        return ct.Resultat(ok=True, texte="capture faite", pieces=list(pieces))


class RegistreUnOutil:
    OUTIL = {"nom": "poste.ecran", "source": "poste", "risque": ct.LECTURE,
             "droits": ["capturer"], "genre_retour": ct.IMAGE,
             "origine": "capture", "description": "Capturer l'écran."}

    def __init__(self, module):
        self._module = module

    def outils(self):
        return [dict(self.OUTIL)]

    def module(self, ident):
        return self._module if ident == "poste" else None


class ConnecteurUnAppel:
    ID = "factice"

    def __init__(self):
        self.salves = [[ct.AppelOutil(id="a1", nom="poste.ecran",
                                      arguments={}), ct.Fin("")],
                       [ct.Parole("C'est fait."), ct.Fin("")]]

    def garanties(self):
        return {"sans_trace": True}

    def declarer_outils(self, outils):
        return True, "ok"

    def envoyer(self, tour):
        return iter(self.salves.pop(0) if self.salves else [ct.Fin("")])

    def repondre_outils(self, resultats):
        return iter(self.salves.pop(0) if self.salves else [ct.Fin("")])

    def livrables(self, resume):
        return []

    def interrompre_tour(self):
        return True


def banc_action(politique="imposer", reponse=OUI, droit=None):
    """Un tour complet sur `poste.ecran`. Rend (résumé, questions posées)."""
    c = config(**{"core.politique_generale": politique})
    if droit:
        c.ecrire("mcp.poste.droits.capturer", droit)
    questions: list = []
    sas = Sas(c, confidentialiser=lambda g, contenu: b"MASQUE",
              questionner=lambda **kw: (questions.append(("sas", kw)),
                                        "Embarquer")[1],
              journal=MUET)
    f = FileQuestions(pas=0.005)
    porte = Porte(c, f, memoire=Memoire(cfg=c, journal=MUET), journal=MUET,
                  question_de_retour=sas.interrogerait,
                  reglages_confidentiels=sas.reglages_pour_confidentialiser)
    corps = HoteCorps(config=c, registre=None, porte=porte, file=f,
                      sas=sas, journal=MUET,
                      capturer=lambda ecrans: [ct.Piece(
                          genre=ct.IMAGE, nom="ecran1.png",
                          octets=b"\x89PNG-brut", origine="capture")])
    module = ModuleEcran(Vue(corps, Entree()))
    o = orc.Orchestrateur(ConnecteurUnAppel(), RegistreUnOutil(module), porte,
                          sas, journal=MUET)

    # LA QUESTION SE RÉPOND SUR UN AUTRE FIL, parce qu'elle BLOQUE le fil de
    # travail : c'est tout le contrat de `FileQuestions`, et le banc ne peut
    # pas l'éprouver en se gelant lui-même.
    arret = threading.Event()

    def repondeur():
        while not arret.wait(0.005):
            if f.en_attente():
                q = f.prochaine()
                questions.append(("porte", q))
                f.repondre(q.id, reponse)

    threading.Thread(target=repondeur, daemon=True).start()
    try:
        r = o.tour("montre-moi l'écran")
    finally:
        arret.set()
    return r, questions, module


_r, _q, _mod = banc_action()
egal("l'appel a bien eu lieu — sans quoi le compte de questions ne prouve "
     "rien", _mod.appels, 1)
egal("sous « imposer », l'action coûte UNE question, pas deux — c'est la "
     "décision 4, et c'est le grief entier", len(_q), 1)
egal("… et c'est la PORTE qui la pose : celle qui autorise, pas celle qui "
     "constate", [k for k, _ in _q], ["porte"])
cas("… la question offre d'emblée TOUTES les issues : refuser, envoyer tel "
    "quel, masquer — répondre « oui » sans pouvoir dire « masqué » obligerait "
    "à une seconde question",
    len(_q) == 1 and MASQUE in (_q[0][1].options or []),
    detail=str(_q[0][1].options if _q else None))
cas("… et la pièce remonte au modèle", _r.pieces_retenues == 1,
    detail=f"retenues={_r.pieces_retenues} rejetées={_r.pieces_rejetees}")

_r, _q, _mod = banc_action(reponse=MASQUE)
egal("« Oui, masqué » : une seule question là aussi", len(_q), 1)
cas("… et le retour est passé par le feutre, sans qu'on redemande — la réponse "
    "vaut pour l'appel ET pour ce qu'il fait remonter",
    _r.pieces_retenues == 1)

_r, _q, _mod = banc_action(reponse=NON)
egal("« Non » : une seule question, et l'appel n'a pas lieu", len(_q), 1)
egal("… le module n'a pas été appelé", _mod.appels, 0)

# LA POLITIQUE GÉNÉRALE CHANGE QUI DEMANDE, PAS COMBIEN DE FOIS. Sous
# « autoriser », le sas ne s'interpose plus — mais le droit `capturer` naît
# fermé, et c'est la porte qui tranche. Une seule question, de l'autre côté.
_r, _q, _mod = banc_action(politique="autoriser")
egal("sous « autoriser », il reste UNE question — le sas se tait, la porte "
     "demande : la politique change qui demande, pas combien de fois",
     len(_q), 1)
egal("… et c'est toujours la porte", [k for k, _ in _q], ["porte"])
egal("… l'appel a eu lieu", _mod.appels, 1)

# ET L'AUTRE CÔTÉ : un droit réglé « autoriser » À LA MAIN dit que l'APPEL peut
# se faire sans demander ; il ne dit rien du RETOUR, et personne n'a répondu sur
# ce point. Le sas demande donc, une fois. C'est le seul cas où la question
# unique vient de lui — et il ne doit pas en faire deux pour autant.
_r, _q, _mod = banc_action(politique="imposer", droit=ct.AUTORISE)
egal("un droit ouvert à la main : la porte ne demande plus, le sas demande "
     "pour le retour — une question, pas zéro, pas deux", len(_q), 1)
egal("… et c'est le SAS, cette fois", [k for k, _ in _q], ["sas"])
egal("… l'appel a eu lieu", _mod.appels, 1)


# ============================================================================
print()
print("— B. Vérification 3 : qui lit `Piece.remplace` —")
# ============================================================================
h = Horloge()
f10 = src.FileEmbarquement(tours_max=10, duree_max_s=1000.0, horloge=h,
                           journal=MUET)
f10.deposer(ct.Piece(genre=ct.TEXTE, nom="a", texte="première",
                     origine="presse", remplace="presse:texte"))
f10.deposer(ct.Piece(genre=ct.TEXTE, nom="b", texte="seconde",
                     origine="presse", remplace="presse:texte"))
egal("deux copies de même clé : UNE seule pièce en file — un instantané "
     "remplace, il ne s'ajoute pas", len(f10), 1)
egal("… et c'est la DERNIÈRE qui reste : la précédente est devenue fausse",
     f10.articles()[0].piece.texte, "seconde")

f10.deposer(ct.Piece(genre=ct.IMAGE, nom="e.png", octets=b"PNG",
                     origine="capture", remplace="ecran:1"))
egal("une clé DIFFÉRENTE ne périme rien : un écran capturé ne remplace pas "
     "une copie de texte", len(f10), 2)
f10.deposer(ct.Piece(genre=ct.IMAGE, nom="e2.png", octets=b"PNG2",
                     origine="capture", remplace="ecran:1"))
egal("… mais une reprise du MÊME écran, si", len(f10), 2)

f10.vider()
f10.deposer(ct.Piece(genre=ct.TEXTE, nom="a", texte="une", origine="presse"))
f10.deposer(ct.Piece(genre=ct.TEXTE, nom="b", texte="deux", origine="presse"))
egal("SANS clé, rien ne se périme — accumuler est exactement ce que `cumul` "
     "promet", len(f10), 2)

# ---- la clé SURVIT au sas : posée avant, elle doit valoir après -----------
_s = Sas(config(**{"core.presse.texte.mode": "autoriser"}), journal=MUET)
_v = _s.traverser(ct.Piece(genre=ct.TEXTE, nom="n", texte="bonjour",
                           origine="presse", remplace="presse:texte"))
egal("la clé traverse le sas — posée par le producteur, perdue en route, elle "
     "ne périmerait plus rien", getattr(_v.piece, "remplace", ""),
     "presse:texte")

# ---- et le veilleur la POSE sous `dernier`, pas sous `cumul` --------------
_v1, _p1, _d1, _ = veilleur(ramassage="dernier")
_p1.copier("du texte")
_v1.battre()
egal("sous `dernier`, le veilleur marque sa pièce comme un INSTANTANÉ",
     [getattr(p, "remplace", "") for p in _d1], ["presse:texte"])
_v2, _p2, _d2, _ = veilleur(ramassage="cumul")
_p2.copier("du texte")
_v2.battre()
egal("sous `cumul`, il ne marque rien",
     [getattr(p, "remplace", "") for p in _d2], [""])

# ---- SUR L'ARBRE : personne d'autre n'en DÉCIDE --------------------------
# On cherche les endroits où `remplace` est COMPARÉ — c'est-à-dire où quelqu'un
# s'en sert pour trancher. Le recopier (le sas, le journal de séance) ne
# compte pas : transporter n'est pas décider. L'antichambre du § 3.1 devra
# s'ajouter à cette liste, et la liste doit donc être connue.
def _qui_compare_remplace(dossier: Path) -> set:
    trouves = set()
    for fichier in sorted(dossier.rglob("*.py")):
        try:
            arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for noeud in ast.walk(arbre):
            if not isinstance(noeud, ast.Compare):
                continue
            cotes = [noeud.left] + list(noeud.comparators)
            if any(isinstance(c, ast.Attribute) and c.attr == "remplace"
                   for c in cotes):
                trouves.add(fichier.relative_to(dossier).as_posix())
    return trouves


_comparateurs = _qui_compare_remplace(RACINE / "core")
egal("un SEUL fichier du corps décide sur `remplace` — la file d'embarquement, "
     "et c'est elle que l'antichambre devra suivre",
     sorted(_comparateurs), ["sources/file.py"])


# ============================================================================
print()
print("— C. La mesure des doubles : séquence, genre, empreinte —")
# ============================================================================
_h = Horloge()
_p = FaussePresse(contenu=SECRET)
_v, _p, _d, _ = veilleur(ramassage="dernier", presse=_p, horloge=_h)
egal("rien n'a encore battu", _v.battements(), [])

_p.copier(SECRET)
_v.battre()
_b = _v.battements()
egal("une copie, un relevé", len(_b), 1)
egal("… il porte la SÉQUENCE : c'est elle qui double", _b[0].sequence,
     _p.sequence())
egal("… et le GENRE", _b[0].genre, ct.TEXTE)
egal("… et l'empreinte du contenu", _b[0].empreinte, js.empreinte(SECRET))
cas("… et il DIT ce qu'il est advenu de la pièce — sans quoi deux lignes de "
    "même empreinte ne distinguent pas un double d'un rejet",
    bool(_b[0].issue), detail=repr(_b[0].issue))

# ---- JAMAIS LE CONTENU ----------------------------------------------------
_mots = [m for m in ("DUPONT", "0123456", "hospitalisé", "mars") ]
_tout = " ".join(f"{c}={getattr(_b[0], c)!r}" for c in
                 ("sequence", "genre", "ramassage", "empreinte", "issue", "t"))
cas("le relevé ne porte AUCUN morceau du contenu — ni le texte, ni un extrait, "
    "ni le nom de la pièce : une mesure posée pour la confidentialité qui "
    "journalise ce qu'elle mesure est pire que pas de mesure",
    not any(m.lower() in _tout.lower() for m in _mots), detail=_tout)
cas("… et l'empreinte n'est pas le contenu déguisé : elle est courte et ne se "
    "remonte pas", len(_b[0].empreinte) <= 32 and SECRET not in _b[0].empreinte)

# ---- LE DOUBLE, tel que le § 1 le définit --------------------------------
egal("une seule copie ne fait pas un double", _v.doubles(), [])
_h.avancer(0.2)
_p.rebondir()                       # même contenu, séquence qui avance encore
_v.battre()
egal("la seconde séquence est relevée aussi", len(_v.battements()), 2)
_dbl = _v.doubles()
egal("DEUX SÉQUENCES, UNE SEULE COPIE : le double est confirmé — c'est "
     "l'hypothèse du § 1, et elle se mesure, elle ne se suppose pas",
     len(_dbl), 1)
cas("… et le double NOMME ses deux battements, pour qu'on puisse dire laquelle "
    "des deux séquences a été ramassée",
    len(_dbl) == 1 and _dbl[0][0].sequence != _dbl[0][1].sequence,
    detail=str(_dbl))

# ---- ce qui N'EST PAS un double ------------------------------------------
_h2 = Horloge()
_p2 = FaussePresse(contenu="un")
_v2, _p2, _d2, _ = veilleur(ramassage="dernier", presse=_p2, horloge=_h2)
_p2.copier("un")
_v2.battre()
_h2.avancer(0.2)
_p2.copier("deux")
_v2.battre()
egal("deux copies DIFFÉRENTES à 0,2 s : aucun double — c'est un usage normal, "
     "et le signaler ferait corriger ce qui marche", _v2.doubles(), [])

_h2.avancer(5.0)
_p2.copier("deux")
_v2.battre()
egal("le même contenu recopié CINQ SECONDES plus tard n'est pas un double : "
     "l'utilisateur a recopié exprès", len(_v2.doubles()), 0)

# ---- la fenêtre est celle du briefing ------------------------------------
_h3 = Horloge()
_p3 = FaussePresse(contenu="x")
_v3, _p3, _d3, _ = veilleur(ramassage="dernier", presse=_p3, horloge=_h3)
_p3.copier("x")
_v3.battre()
_h3.avancer(0.9)
_p3.rebondir()
_v3.battre()
egal("« à moins d'une seconde » : 0,9 s compte", len(_v3.doubles()), 1)
egal("… et la fenêtre se règle, pour mesurer autrement sans toucher au code",
     len(_v3.doubles(fenetre_s=0.5)), 0)

# ---- AUCUN COMPORTEMENT NE CHANGE ----------------------------------------
_h4 = Horloge()
_p4 = FaussePresse(contenu="bonjour")
_v4, _p4, _d4, _ = veilleur(ramassage="dernier", presse=_p4, horloge=_h4)
_p4.copier("bonjour")
_v4.battre()
egal("la pièce est déposée comme avant — la mesure observe, elle n'arbitre "
     "rien", len(_d4), 1)
egal("… et le presse-papier n'a été lu qu'UNE fois : mesurer ne doit pas "
     "ajouter une lecture, ce serait ruiner la promesse de `dernier`",
     _p4.lectures, 1)
_avant = _p4.lectures
_v4.battements()
_v4.doubles()
egal("… relire la mesure ne lit pas le presse-papier", _p4.lectures, _avant)

# ---- un rejet se relève aussi, et il se distingue -------------------------
_h5 = Horloge()
_p5 = FaussePresse(contenu="rien")
_v5, _p5, _d5, _ = veilleur(ramassage="dernier", mode="desactive", presse=_p5,
                            horloge=_h5)
_p5.copier("rien")
_v5.battre()
egal("une pièce refusée par le sas laisse quand même un relevé — compter les "
     "doubles sur les seules pièces passées en perdrait la moitié",
     len(_v5.battements()), 1)
egal("… rien n'a été déposé", len(_d5), 0)
cas("… et le relevé le dit", _v5.battements()[0].issue != "déposé",
    detail=repr(_v5.battements()[0].issue))

# ---- la mémoire est BORNÉE ------------------------------------------------
_h6 = Horloge()
_p6 = FaussePresse(contenu="y")
_v6, _p6, _d6, _ = veilleur(ramassage="dernier", presse=_p6, horloge=_h6)
for _i in range(src.MEMOIRE_BATTEMENTS + 50):
    _h6.avancer(2.0)
    _p6.copier(f"y{_i}")
    _v6.battre()
cas("le relevé ne grandit pas sans fin : une séance de huit heures ne doit pas "
    "garder tout ce qu'elle a vu passer",
    len(_v6.battements()) <= src.MEMOIRE_BATTEMENTS,
    detail=str(len(_v6.battements())))
egal("… et c'est le plus RÉCENT qu'on garde : un double se lit maintenant, "
     "pas la semaine dernière", _v6.battements()[-1].sequence, _p6.sequence())


# ============================================================================
print()
if _echecs:
    print(f"ÉCHEC — {len(_echecs)} critère(s) :")
    for e_ in _echecs:
        print(f"   ✗ {e_}")
    sys.exit(1)
print("✓ Les trois vérifications du § 5 tiennent, et la mesure des doubles "
      "dit la séquence, le genre et l'empreinte — jamais le contenu.")
