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
"""Acceptation du FEUTRE — étape 10. § 5.2.

Sans lui, le mode `confidentialiser` retenait tout : le sas demandait un outil,
personne ne répondait, et le repli s'appliquait. Le mode existait sur l'écran
et pas dans les faits.

Trois choses s'y éprouvent :

  • **la logique du masquage**, qui se prouve sans écran — les quatre
    décisions, l'appariement des occurrences, et le remplacement de la FIN vers
    le DÉBUT (en partant du début, la deuxième substitution tombe à côté, et
    d'autant plus loin qu'il y en a) ;
  • **le passage de fil.** Un outil s'appelle depuis un fil de TRAVAIL et doit
    ouvrir une fenêtre. Le fil d'interface ne doit jamais attendre : c'est le
    fil de travail qui attend, borné et scruté, et un ⏹ le libère ;
  • **les trois issues**, jamais deux. Le contenu retenu, `None` (rejeté — une
    DÉCISION), `SANS_OUTIL` (personne n'a pu répondre — une PANNE). Les fondre
    produit les deux fautes symétriques du § 5.2.

    python tests/etape10_feutre.py
"""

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
from core.sas import Sas
from core.sas.outils import caviardage_texte as cav
from core.ui import requetes as rq
from tests.lecture_code import code_seul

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


MUET = logging.getLogger("banc.feutre.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent

import random
TIRAGE = random.Random(7)          # le banc doit rendre deux fois la même chose


def tirage():
    return random.Random(7)


TEXTE = ("Le patient Toto DUPONT (IPP 0123456) est attendu le 12/03. "
         "toto a déjà été vu par le Dr Élodie MARTIN ; ELODIE le suit "
         "depuis 2019. L'IEP est 987654.")


# ============================================================================
print("— A. Ce qui compte pour un mot —")
# ============================================================================
mots = [m for _d, _f, m in cav.mots(TEXTE)]
cas("un IPP est UN mot, pas sept chiffres séparés", "0123456" in mots)
cas("un nom composé reste entier",
    "Marie-Claire" in [m for _d, _f, m in cav.mots("Marie-Claire est là")])
cas("un identifiant pointé aussi — le couper laisserait la moitié du nom en "
    "clair, le pire résultat possible",
    "p.dupont" in [m for _d, _f, m in cav.mots("écrire à p.dupont demain")])

# L'élision : « l'IEP » n'est pas un mot composé.
detache = [m for _d, _f, m in cav.mots("l'IEP et l'identifiant")]
cas("« l'IEP » se détache en « l » puis « IEP » — collés, cliquer « IEP » "
    "ailleurs ne reconnaîtrait pas celui-ci et le nom resterait en clair",
    "IEP" in detache and "l" in detache)
cas("… mais « aujourd'hui » n'est pas une élision", "aujourd'hui" in
    [m for _d, _f, m in cav.mots("on le voit aujourd'hui")])

egal("« Élodie » et « ELODIE » sont la même forme — c'est ainsi qu'un nom "
     "ressort d'un export métier",
     cav._pliant("Élodie"), cav._pliant("ELODIE"))


# ============================================================================
print("\n— B. Les quatre décisions —")
# ============================================================================
r = cav.Reglages()
egal("par défaut on masque TOUTES les occurrences — se tromper vers le "
     "trop-masqué coûte de la lisibilité, l'inverse laisse un nom en clair",
     r.toutes_occurrences, True)
egal("… et l'on ignore la casse", r.ignorer_casse, True)
egal("… on garde la même chaîne : le texte reste compréhensible",
     r.meme_chaine, True)
egal("… et l'on NE garde PAS la longueur : elle laisse deviner le mot",
     r.garder_longueur, False)

out, table = cav.appliquer(TEXTE, ["Toto"], cav.Reglages(), tirage())
cas("« Toto » disparaît", "Toto" not in out)
cas("… et « toto » aussi, casse ignorée", "toto" not in out)
egal("… deux occurrences comptées", sum(table.values()), 2)

out, _ = cav.appliquer(TEXTE, ["Toto"],
                       cav.Reglages(ignorer_casse=False), tirage())
cas("casse respectée : « toto » reste", "toto" in out)
cas("… mais « Toto » part", "Toto" not in out)

out, _ = cav.appliquer(TEXTE, ["Toto"],
                       cav.Reglages(toutes_occurrences=False), tirage())
cas("sans extension, seules les formes EXACTES touchées partent",
    "Toto" not in out and "toto" in out)

out, _ = cav.appliquer(TEXTE, ["Toto"], cav.Reglages(garder_longueur=True),
                       tirage())
remplacants = [m for m in out.split() if m.isupper() and len(m) == 4]
cas("longueur gardée : le remplaçant fait la taille du mot", remplacants)

a, _ = cav.appliquer("Toto et Toto", ["Toto"],
                     cav.Reglages(meme_chaine=True), tirage())
egal("même chaîne : on garde l'information « c'est le même »",
     len(set(a.split(" et "))), 1)
b, _ = cav.appliquer("Toto et Toto", ["Toto"],
                     cav.Reglages(meme_chaine=False), tirage())
egal("chaînes différentes : on empêche de recouper", len(set(b.split(" et "))),
     2)

# LE défaut classique : remplacer du début vers la fin décale tout.
long = " ".join(["Toto"] * 12)
out, _ = cav.appliquer(long, ["Toto"], cav.Reglages(garder_longueur=False),
                       tirage())
cas("douze occurrences : AUCUNE ne subsiste — le remplacement va de la FIN "
    "vers le DÉBUT, sinon la deuxième substitution tombe à côté et d'autant "
    "plus loin qu'il y en a", "Toto" not in out)
egal("… et il en reste bien douze", len(out.split()), 12)

vide, table = cav.appliquer(TEXTE, [], cav.Reglages(), tirage())
egal("ne rien choisir ne change rien", vide, TEXTE)
egal("… et ne masque rien", table, {})

cas("le remplaçant se voit au premier coup d'œil comme un caviardage : "
    "MAJUSCULES, jamais un mot qu'on aurait pu écrire",
    all(c in cav.ALPHABET for c in cav._chaine(9, tirage())))

cas("le résumé porte les mots d'origine — donc il va à l'utilisateur, jamais "
    "au modèle : le lui donner annulerait le caviardage",
    "Toto" in cav.resume({"Toto": 2}))
egal("rien masqué se dit aussi", cav.resume({}), "rien n'a été masqué")


# ============================================================================
print("\n— C. Des réglages illisibles retombent du bon côté —")
# ============================================================================
r = cav.normaliser(None)
egal("aucun réglage : les défauts", (r.toutes_occurrences, r.ignorer_casse),
     (True, True))
r = cav.normaliser({"mode": "n'importe quoi", "toutes_occurrences": "vrai",
                    "ignorer_casse": "0"})
egal("un mode inconnu retombe sur le feutre", r.mode, cav.MOTS)
egal("« vrai » est vrai", r.toutes_occurrences, True)
egal("« 0 » est faux", r.ignorer_casse, False)
egal("un réglage se relit tel qu'il a été écrit",
     cav.normaliser(cav.Reglages(garder_longueur=True).as_dict()
                    ).garder_longueur, True)


# ============================================================================
print("\n— D. Le passage de fil : le travail attend, l'interface non —")
# ============================================================================
f = rq.FileOutils(journal=MUET)
egal("rien en attente au départ", len(f), 0)
egal("… et l'interface ne trouve rien à présenter", f.prochaine(), None)

resultat = {}


def travailleur(**kw):
    t = threading.Thread(
        target=lambda: resultat.update(
            v=f.demander(ct.TEXTE, "Toto DUPONT", **kw)), daemon=True)
    t.start()
    return t


t = travailleur()
time.sleep(0.08)
egal("le fil de travail a déposé et attend", len(f), 1)
r = f.prochaine()
cas("l'interface la prend sans bloquer", r is not None)
egal("… la file est vidée d'autant", len(f), 0)
egal("… et le contenu est là", r.contenu, "Toto DUPONT")

r.repondre("SHLQCBEHF DUPONT")
t.join(timeout=2.0)
egal("le fil de travail reçoit le texte caviardé", resultat.get("v"),
     "SHLQCBEHF DUPONT")

# Rejeter.
resultat.clear()
t = travailleur()
time.sleep(0.08)
f.prochaine().repondre(None)
t.join(timeout=2.0)
egal("rejeter rend None — une DÉCISION, pas une panne", resultat.get("v"),
     None)

# Deux clics : le premier gagne.
resultat.clear()
t = travailleur()
time.sleep(0.08)
r = f.prochaine()
r.repondre("caviardé")
r.repondre(None)
t.join(timeout=2.0)
egal("deux réponses : la PREMIÈRE gagne — la seconde arrive après que "
     "l'utilisateur a tranché", resultat.get("v"), "caviardé")

# Le ⏹ libère les fils en attente.
resultat.clear()
t = travailleur()
time.sleep(0.08)
egal("le ⏹ résout les demandes pendantes", f.interrompre("bouton ⏹"), 1)
t.join(timeout=2.0)
egal("… et le fil de travail est libéré, sans rien transmettre",
     resultat.get("v"), None)
cas("… il n'est pas resté bloqué", not t.is_alive())

# Une coupure déjà levée n'ouvre même pas de fenêtre.
resultat.clear()
t = travailleur(interrompu=lambda: "déjà arrêté")
t.join(timeout=2.0)
egal("pendant une coupure, rien ne s'ouvre — la fenêtre apparaîtrait après le "
     "⏹ et paraîtrait en être la conséquence", resultat.get("v"), None)
egal("… et rien n'a été déposé", len(f), 0)

# L'échéance : une fenêtre jamais montée ne retient pas le fil pour toujours.
horloge = {"t": 0.0}
f2 = rq.FileOutils(horloge=lambda: horloge["t"], pas=0.01, echeance_max=1.0,
                   journal=MUET)
res2 = {}
t = threading.Thread(target=lambda: res2.update(
    v=f2.demander(ct.TEXTE, "x")), daemon=True)
t.start()
time.sleep(0.05)
horloge["t"] = 99.0
t.join(timeout=2.0)
egal("une fenêtre jamais montée rend SANS_OUTIL, pas None : c'est une PANNE, "
     "et l'appelant applique le repli de son genre", res2.get("v"),
     ct.SANS_OUTIL)
egal("… et la demande ne traîne pas dans la file", len(f2), 0)


# ============================================================================
print("\n— E. Branché sur le sas : le mode `confidentialiser` MORD —")
# ============================================================================
c = cf.Config(racine=RACINE)
c.ecrire("core.presse.texte.mode", cf.CONFIDENTIALISER)

# Sans outil, le repli — et il DIT qu'il a filtré mécaniquement.
sas_nu = Sas(c, journal=MUET)
v = sas_nu.traverser(ct.Piece(genre=ct.TEXTE, nom="p", texte=TEXTE,
                              origine="presse"))
cas("sans outil branché, rien ne passe tel quel", not v.retenue or v.caviardee)

# Avec le feutre.
vus = []


def outil(genre, contenu):
    vus.append((genre, contenu))
    out, _ = cav.appliquer(contenu, ["Toto", "DUPONT"], cav.Reglages(),
                           tirage())
    return out


sas = Sas(c, confidentialiser=outil, journal=MUET)
v = sas.traverser(ct.Piece(genre=ct.TEXTE, nom="p", texte=TEXTE,
                           origine="presse"))
cas("le mode « confidentialiser » appelle l'outil", vus)
cas("… la pièce passe", v.retenue)
cas("… elle est marquée caviardée", v.caviardee)
cas("… et le nom n'y est plus", "Toto" not in v.piece.texte)
cas("… l'original n'a pas été touché : la pièce d'entrée reste telle quelle",
    "Toto" in TEXTE)

v = Sas(c, confidentialiser=lambda g, ct_: None,
        journal=MUET).traverser(
    ct.Piece(genre=ct.TEXTE, nom="p", texte=TEXTE))
cas("rejeter dans le feutre : rien ne part", not v.retenue)

v = Sas(c, confidentialiser=lambda g, ct_: ct.SANS_OUTIL,
        journal=MUET).traverser(
    ct.Piece(genre=ct.TEXTE, nom="p", texte=TEXTE))
cas("« pas d'outil » n'est PAS un rejet : le repli du genre s'applique, et "
    "les deux se distinguent", not v.retenue or v.caviardee)


# ============================================================================
print("\n— F. La fenêtre : les réglages sont DEDANS —")
# ============================================================================
src = (RACINE / "core" / "ui" / "feutre.py").read_text(encoding="utf-8")
egal("les quatre décisions sont offertes dans la fenêtre",
     sorted(champ for champ, _l, _a in
            __import__("core.ui.feutre", fromlist=["OPTIONS"]).OPTIONS),
     ["garder_longueur", "ignorer_casse", "meme_chaine",
      "toutes_occurrences"])
import core.ui.feutre as ft
cas("… chacune dit POURQUOI, pas seulement quoi",
    all(len(aide) > 60 for _c, _l, aide in ft.OPTIONS))
cas("les deux modes aussi — le feutre et l'édition à la main",
    "cav.MODES" in src)

cas("elle n'attend JAMAIS le fil d'interface : `wait_window` arrêterait la "
    "boucle qui devait afficher la fenêtre suivante",
    "wait_window" not in src)
cas("fermer la fenêtre REJETTE — sur un outil de confidentialité, la sortie "
    "par défaut ne peut pas être l'envoi",
    'protocol("WM_DELETE_WINDOW", self._rejeter)' in src)
cas("… Échap aussi", '"<Escape>"' in src)
code = code_seul(RACINE / "core" / "ui" / "feutre.py")
cas("il n'y a PAS de bouton « envoyer tel quel » : ce choix appartient à la "
    "question d'embarquement, en amont. L'offrir ici permettrait de sortir "
    "d'un mode « confidentialiser » par la porte qu'il vient de fermer",
    "tel quel" not in code.lower())
cas("… et le critère MORD : la prose du fichier, elle, en parle",
    "tel quel" in src.lower())
egal("deux sorties, pas trois",
    sorted(m for m in ("_envoyer", "_rejeter", "_brut") if m in code),
    ["_envoyer", "_rejeter"])
cas("le réglage est retenu à CHAQUE changement, pas à la sortie : rejeter est "
    "une sortie légitime, et perdre le réglage qu'on venait de trouver ferait "
    "recommencer au coup suivant", "def _retenir" in src)

fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("le sas de la fenêtre reçoit l'outil — sans quoi « confidentialiser » "
    "retient tout", "confidentialiser=self._confidentialiser" in fen)
cas("… les demandes sont pompées à chaque battement", "_battre_outils" in fen)
cas("… et le battement se reprogramme quoi qu'il arrive : une exception qui "
    "l'interromprait laisserait chaque fil attendre son échéance",
    "finally:" in fen.split("_battre_outils")[2].split("def ")[0])
cas("le ⏹ résout aussi les demandes d'outil",
    'self.outils.interrompre("bouton ⏹")' in fen)
cas("un genre sans outil rend SANS_OUTIL plutôt que le contenu : rendre "
    "l'original ferait passer « pas d'outil » pour « rien à masquer »",
    "return ct.SANS_OUTIL" in fen)


# ============================================================================
print()
print()
print("— LES SORTIES DU FEUTRE RESTENT ATTEIGNABLES —")
# ============================================================================
# La zone de texte était empilée AVANT les boutons, avec `expand=True` : elle
# réclamait toute la place, et « ✓ Envoyer caviardé » passait sous le bord de
# l'écran. Mesuré : 684 px avec une consigne courte, 764 px avec une consigne
# de trois lignes, pour un écran de 720. Trente-six pixels séparaient le cas
# qui marche du cas qui ne marche pas.
#
# C'EST LE PIRE ÉCRAN OÙ PERDRE SES BOUTONS : on y montre un texte qu'on
# s'apprête à envoyer, et le seul geste restant est la croix — donc renoncer.
# L'écran demande une décision qu'il rend inatteignable, et l'on en conclut que
# le feutre ne marche pas.
try:
    import tkinter as tk
    _racine = tk.Tk()
    _racine.withdraw()
except Exception as _e:                                       # noqa: BLE001
    print(f"  — aucun affichage disponible ({_e}) : section sans objet —")
else:
    from core.ui import feutre as _ft
    from core.ui import theme as _th

    _th.poser(_racine)
    _ecran = int(_racine.winfo_screenheight())
    # Une consigne de trois lignes : c'est elle qui faisait basculer.
    _LONGUE = ("Ce compte rendu part vers un modèle distant. Passe le feutre "
               "sur tout ce qui identifie une personne : nom, prénom, IPP, "
               "IEP, date de naissance, adresse, téléphone, et toute mention "
               "qui permettrait de remonter à quelqu'un. ") * 3

    def _fen(consigne):
        f = _ft.FenetreFeutre(_racine, "DUPONT Jean, IPP 0123456.\n" * 40,
                              consigne=consigne)
        f.update_idletasks()
        return f

    _f = _fen(_LONGUE)
    _piles = list(_f.pack_slaves())
    _barre = next((w for w in _piles
                   if w.winfo_class() == "TFrame"
                   and w.pack_info().get("side") == "bottom"), None)
    cas("la barre des sorties est réservée en BAS — sinon elle est la première "
        "rognée, et elle porte les deux seules décisions possibles",
        _barre is not None,
        detail=str([(w.winfo_class(), w.pack_info().get("side"))
                    for w in _piles]))
    if _barre is not None:
        cas("… et elle est empilée AVANT la zone de texte : réserver après ne "
            "réserve rien",
            _piles.index(_barre) < _piles.index(_f.zone))
    cas("une consigne de trois lignes ne fait plus déborder la fenêtre",
        _f.winfo_reqheight() <= _ecran,
        detail=f"{_f.winfo_reqheight()} px pour {_ecran} px")

    # L'AIDE SE DEMANDE. Un paragraphe sous chaque case allongeait la fenêtre
    # à proportion du nombre d'options — c'est cette hauteur qui poussait les
    # boutons dehors. Le titre reste, l'explication vient au survol.
    _opts = next((w for w in _piles if w.winfo_class() == "TFrame"
                  and any(e.winfo_class() == "TCheckbutton"
                          for e in w.winfo_children())), None)
    if _opts is not None:
        _classes = [e.winfo_class() for e in _opts.winfo_children()]
        egal("chaque option n'occupe plus qu'UNE ligne : la case, sans son "
             "paragraphe", sorted(set(_classes)), ["TCheckbutton"])
        cas("… et l'aide n'est pas perdue, elle est liée au survol",
            all("<Enter>" in e.bind() for e in _opts.winfo_children()),
            detail=str([e.bind() for e in _opts.winfo_children()][:1]))
    _f.destroy()
    _racine.destroy()


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Le feutre : le masquage tient, le fil de travail attend seul, et les "
      "trois issues restent distinctes.")
