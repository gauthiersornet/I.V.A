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
"""Acceptation de L'EN-TÊTE D'ENVOI et de la RELECTURE — étape 23.

Deux manques rapportés en séance, et ils n'ont rien à voir l'un avec l'autre
sinon qu'ils portent tous deux sur ce qui entoure un tour.

**« Il me dit bonsoir à neuf heures du matin. »** Un modèle de langage n'a pas
d'horloge, et rien dans ce qu'on lui envoie ne dit quand on le lui envoie. Il
le déduit donc de rien. Ce banc éprouve la ligne qu'on colle devant chaque
tour — et surtout les deux façons de la rater : la calculer une fois pour
toutes (elle vieillit, et un horodatage faux est pire que pas d'horodatage), ou
la faire tomber sur une faute de frappe dans un gabarit.

**« Je voudrais pouvoir relire la dernière réponse. »** Une réponse se manque
pour trois fois rien. Sans ce geste, la seule façon de la réentendre est de
reposer la question — donc de consommer un tour et d'obtenir une AUTRE
réponse. Ce banc éprouve surtout ce qui rendrait le bouton nuisible : lire sur
le fil de l'interface, ce qui gèlerait jusqu'au ⏹ censé l'arrêter.

    python tests/etape23_entete_relecture.py
"""

import ast
import inspect
import logging
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import entete as ent
from core import orchestrateur as orc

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

# ============================================================================
print("— A. Le moment de la journée : la variable qu'il devinait —")
# ============================================================================
for h, attendu in [(3, "la nuit"), (5, "le matin"), (9, "le matin"),
                   (11, "le matin"), (12, "l'après-midi"),
                   (17, "l'après-midi"), (18, "le soir"), (21, "le soir"),
                   (22, "la nuit"), (23, "la nuit"), (0, "la nuit")]:
    egal(f"{h:02d}h", ent.moment_de(datetime(2026, 8, 31, h, 0)), attendu)

cas("… et neuf heures ne sont PAS « le soir » — c'est le cas qui a fait "
    "naître ce fichier",
    ent.moment_de(datetime(2026, 8, 31, 9, 0)) != "le soir")

# ============================================================================
print()
print("— B. La ligne est en français, quelle que soit la langue du poste —")
# ============================================================================
ligne = ent.rendre(ent.MODELE_DEFAUT, datetime(2026, 8, 31, 9, 4))
egal("le gabarit par défaut, un lundi matin", ligne,
     "[lundi 31 août 2026, il est 09h04 — le matin]")
cas("le jour et le mois ne passent pas par `strftime` : `%A` rend « Monday » "
    "sur un poste Windows français installé en anglais, et l'on aurait une "
    "ligne moitié française — dans laquelle le modèle choisirait sa langue",
    "strftime(\"%A\")" not in
    (RACINE / "core" / "entete.py").read_text(encoding="utf-8"))
egal("le soir se dit aussi",
     ent.rendre("{moment}", datetime(2026, 8, 31, 21, 40)), "le soir")

_ch = ent.champs(datetime(2026, 8, 31, 9, 4))
for nom in ("jour", "date", "heure", "moment", "iso", "annee", "fuseau"):
    cas(f"« {{{nom}}} » est disponible — l'aide du réglage le promet",
        nom in _ch)

# ============================================================================
print()
print("— C. Un gabarit est du texte tapé à la main : il ne casse rien —")
# ============================================================================
egal("un nom INCONNU reste tel quel, en évidence — le faire échouer ferait "
     "perdre la phrase qu'on venait de dire, pour une faute dans un réglage "
     "cosmétique",
     ent.rendre("[{jour} · {jenexistepas}]", datetime(2026, 8, 31, 9, 4)),
     "[lundi · {jenexistepas}]")
_ok = True
try:
    _r = ent.rendre("[{jour", datetime(2026, 8, 31, 9, 4))
except Exception as e:                                        # noqa: BLE001
    _ok, _r = False, repr(e)
cas("une accolade qui ne se ferme pas ne lève pas non plus", _ok, detail=_r)
cas("… et le gabarit part TEL QUEL, ce qui montre la faute mieux qu'un "
    "message", _ok and _r == "[{jour")

# ============================================================================
print()
print("— D. Le réglage : éteint par défaut, et jamais à demi —")
# ============================================================================
c = cf.Config()
egal("rien n'est ajouté tant que la case n'est pas cochée", ent.entete(c), "")
egal("le défaut du réglage est « décoché »",
     cf.defaut_de("dater_envois"), False)
egal("… et le gabarit déclaré est celui du module — pas une seconde copie",
     cf.defaut_de("entete_envoi"), ent.MODELE_DEFAUT)

c.ecrire("core.dater_envois", True)
cas("cochée, la ligne paraît",
    ent.entete(c, datetime(2026, 8, 31, 9, 4)).startswith("[lundi"))
c.ecrire("core.entete_envoi", "")
cas("cochée mais VIDE, on retombe sur le gabarit par défaut : une case cochée "
    "qui ne fait rien est le pire des deux états",
    ent.entete(c, datetime(2026, 8, 31, 9, 4)).startswith("[lundi"))
c.ecrire("core.entete_envoi", "il est {heure}")
egal("un gabarit récrit est respecté",
     ent.entete(c, datetime(2026, 8, 31, 9, 4)), "il est 09h04")


class CfgCasse:
    def lire(self, *a, **k):
        raise RuntimeError("configuration illisible")


egal("une configuration illisible ne fait PAS tomber l'envoi — ce réglage "
     "aide, il n'autorise rien et ne protège rien",
     ent.entete(CfgCasse()), "")

# ============================================================================
print()
print("— E. Où la ligne se colle, et ce qu'elle ne touche pas —")
# ============================================================================
egal("devant, séparée par une ligne vide — collée au texte elle se fondrait "
     "dans la phrase, et le modèle la reprendrait dans sa réponse",
     ent.coller("bonjour", "[X]"), "[X]\n\nbonjour")
egal("DEVANT et non derrière : ce qui suit est la demande, et un modèle lit "
     "dans l'ordre",
     ent.coller("bonjour", "[X]").index("[X]"), 0)
egal("un tour SANS texte — des pièces seules — n'ajoute pas deux sauts de "
     "ligne pour rien", ent.coller("", "[X]"), "[X]")
egal("sans en-tête, le texte est rendu intact", ent.coller("bonjour", ""),
     "bonjour")

# ============================================================================
print()
print("— F. Elle se calcule À L'ENVOI, pas au démarrage —")
# ============================================================================
class Flux:
    def __init__(self, texte="ok"):
        self.texte = texte

    def __iter__(self):
        return iter(())


class Cerveau:
    ID = "banc"

    def __init__(self):
        self.tours = []

    def envoyer(self, tour):
        self.tours.append(tour)
        return iter(())

    def repondre_outils(self, r):
        return iter(())

    def rejouable_a_vide(self):
        return False


class Registre:
    def outils(self, *a, **k):
        return []


def orchestre(entete=None):
    cerveau = Cerveau()
    return orc.Orchestrateur(cerveau, Registre(), None, None, entete=entete,
                             journal=MUET), cerveau


_appels = []
o, cerveau = orchestre(entete=lambda: f"[t{len(_appels)}]" if
                       _appels.append(1) is None else "")
o.tour("un")
o.tour("deux")
o.tour("trois")
egal("l'en-tête est rappelée UNE FOIS PAR TOUR : figée à la construction, "
     "elle affirmerait la même heure trois heures plus tard — et un "
     "horodatage faux est pire qu'aucun horodatage",
     len(_appels), 3)
egal("… et chaque tour porte la sienne",
     [t.texte.splitlines()[0] for t in cerveau.tours],
     ["[t1]", "[t2]", "[t3]"])
egal("… devant le texte de l'utilisateur, intact",
     cerveau.tours[0].texte, "[t1]\n\nun")

o, cerveau = orchestre(entete=None)
o.tour("sans rien")
egal("sans en-tête branchée, le texte part exactement tel quel",
     cerveau.tours[0].texte, "sans rien")


def qui_leve():
    raise RuntimeError("boum")


o, cerveau = orchestre(entete=qui_leve)
r = o.tour("malgré tout")
egal("une en-tête qui LÈVE ne coûte pas le tour", cerveau.tours[0].texte,
     "malgré tout")
cas("… et le tour aboutit", r is not None)

# ============================================================================
print()
print("— G. Un seul point d'injection, et il est dans l'orchestrateur —")
# ============================================================================
_orc = (RACINE / "core" / "orchestrateur.py").read_text(encoding="utf-8")
_fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("l'en-tête est posée là où passent la voix, le clavier ET la relance — "
    "dans un connecteur, elle serait à récrire autant de fois qu'il y a de "
    "cerveaux, et le premier oublié serait celui qu'on emploie une fois par "
    "mois", "self._avec_entete(texte)" in _orc)
# … ET NULLE PART AILLEURS. Le critère cherchait `ent.coller(` dans la source
# et il a rougi le jour où la fenêtre a eu une SECONDE ligne à coller — celle
# de l'enveloppe d'interruption du § 6.2, que le briefing confie explicitement
# à l'application. La règle n'était pas « la fenêtre ne colle jamais rien »,
# c'était « la fenêtre ne compose pas l'EN-TÊTE DE DATE elle-même ». Un critère
# écrit sur du texte disait la première ; on l'écrit sur l'arbre, et il dit la
# seconde.
_arbre_fen = ast.parse(_fen)


def _chemin_appele(n):
    if isinstance(n, ast.Attribute):
        return f"{_chemin_appele(n.value)}.{n.attr}"
    if isinstance(n, ast.Name):
        return n.id
    return "?"


_entete_hors_lambda = []
for _n in ast.walk(_arbre_fen):
    if isinstance(_n, ast.Lambda):
        continue
    for _a in ast.iter_child_nodes(_n):
        if isinstance(_a, ast.Call) and \
                _chemin_appele(_a.func) == "ent.entete":
            _entete_hors_lambda.append(_a.lineno)
cas("… et nulle part ailleurs : la fenêtre PASSE un appelable, elle ne "
    "compose jamais l'en-tête de date elle-même", not _entete_hors_lambda,
    detail=f"lignes {_entete_hors_lambda}")
_colles = [_chemin_appele(_n.func) for _n in ast.walk(_arbre_fen)
           if isinstance(_n, ast.Call)
           and _chemin_appele(_n.func) == "ent.coller"]
cas("… et ce qu'elle colle, elle, ne vient jamais de `ent.entete` : les deux "
    "lignes ont deux auteurs, et un seul point d'injection chacune",
    all(not any(isinstance(_x, ast.Call)
                and _chemin_appele(_x.func) == "ent.entete"
                for _x in ast.walk(_n))
        for _n in ast.walk(_arbre_fen)
        if isinstance(_n, ast.Call)
        and _chemin_appele(_n.func) == "ent.coller"),
    detail=f"{len(_colles)} collage(s)")
cas("l'appelable relit la configuration VIVE : cocher la case en cours de "
    "séance mord au tour suivant, sans rien relancer",
    "entete=lambda: ent.entete(self.config_)" in _fen)
for f in (RACINE / "AIConnector").rglob("mod.py"):
    # Le MODULE, pas le mot : « entete » désigne aussi, chez ces connecteurs,
    # le préambule d'une pièce — qui n'a rien à voir et existait avant.
    _s = f.read_text(encoding="utf-8")
    cas(f"aucun connecteur n'importe `core.entete` — {f.parent.name}",
        "core import entete" not in _s and "core.entete" not in _s)

# ============================================================================
print()
print("— H. 🔊 Relire : le bouton qui ne doit pas geler la fenêtre —")
# ============================================================================
import core.ui.fenetre as fen

egal("le bouton existe, et il exige la SÉANCE — il exige la chaîne vocale",
     [s for c, _i, _a, _m, s in fen.BOUTONS if c == "relire"], [("seance",)])
cas("… avec son infobulle",
    any(c == "relire" and "elire" in a for c, _i, a, _m, _s in fen.BOUTONS))

_src_relire = inspect.getsource(fen.Fenetre._relire)
cas("il ne prononce RIEN sur le fil de l'interface : `Chaine.dire()` bloque "
    "le fil qui l'appelle, et la fenêtre gelée n'aurait plus de ⏹ pour "
    "s'arrêter", "threading.Thread(" in _src_relire)
cas("… et le travail est bien sur l'autre fil",
    "chaine.dire(" in inspect.getsource(fen.Fenetre._relire_de_travail))
cas("… en daemon : une relecture en cours ne retient pas la fermeture",
    "daemon=True" in _src_relire)
cas("le découpage est LE MÊME que celui de la lecture d'origine — un second "
    "découpage prononcerait les nombres et les sigles autrement, et l'on "
    "n'entendrait pas la même réponse",
    "fp.phrases(" in inspect.getsource(fen.Fenetre._relire_de_travail))


class Faux:
    """Le strict nécessaire pour appeler `_relire` hors de Tk."""

    def __init__(self, texte="", chaine=None, fil=None):
        self._derniere_reponse = texte
        self.chaine = chaine
        self._fil_relecture = fil
        self.dits = []

    def _dire(self, t, *a, **k):
        self.dits.append(t)

    def after(self, _ms, f, *a):
        f(*a)

    # Les deux méthodes RÉELLES, liées à ce faux objet : le banc éprouve le
    # code de la fenêtre, pas une imitation.
    _relire_de_travail = fen.Fenetre._relire_de_travail


f = Faux(texte="")
fen.Fenetre._relire(f)
cas("rien à relire : ça le DIT, au lieu de ne rien faire",
    any("rien à relire" in d for d in f.dits), detail=str(f.dits))

f = Faux(texte="une réponse", chaine=None)
fen.Fenetre._relire(f)
cas("pas de synthèse : autre motif, parce que ça se corrige autrement",
    any("pas de synthèse" in d for d in f.dits), detail=str(f.dits))


class Chaine:
    def __init__(self, motif=""):
        self.dit = []
        self.motif = motif

    def dire(self, phrases):
        self.dit.extend(phrases)
        return self.motif


ch = Chaine()
f = Faux(texte="Bonjour. Il est neuf heures.", chaine=ch)
fen.Fenetre._relire(f)
f._fil_relecture.join(3)
egal("la réponse repart à la synthèse, découpée en phrases", ch.dit,
     ["Bonjour.", "Il est neuf heures."])

en_vol = threading.Thread(target=lambda: time.sleep(0.5), daemon=True)
en_vol.start()
f = Faux(texte="x", chaine=Chaine(), fil=en_vol)
fen.Fenetre._relire(f)
cas("une lecture déjà en cours ne s'empile pas — et on dit comment "
    "l'arrêter", any("déjà en cours" in d for d in f.dits), detail=str(f.dits))

ch = Chaine(motif="aucune synthèse n'est chargée")
f = Faux(texte="x", chaine=ch)
fen.Fenetre._relire(f)
f._fil_relecture.join(3)
cas("un refus de la chaîne se rapporte au fil, il ne se perd pas",
    any("aucune synthèse" in d for d in f.dits), detail=str(f.dits))

_tf = inspect.getsource(fen.Fenetre._tour_fini)
cas("un tour SANS texte — panne du cerveau, flux vide — n'efface pas la "
    "dernière vraie réponse : 🔊 relirait le silence juste au moment où l'on "
    "en a le plus besoin",
    'if (resume.texte or "").strip():' in _tf)

# ============================================================================
print()
print("— I. Un détecteur de fin de tour NEUTRALISÉ doit SE VOIR —")
# ============================================================================
# Rapporté en séance : « il manque plus que le… », et le modèle qui répond
# « je n'ai pas la fin ». La phrase avait été coupée sur une pause de
# réflexion. La case « Attendre la fin de ma phrase » était pourtant cochée,
# le modèle sur le disque, chargé sans erreur — et inerte.
_fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre regarde si le détecteur est muet AVANT de monter la chaîne",
    'getattr(_fdt, "muet", False)' in _fen)
cas("… et seulement quand la case est COCHÉE : décochée, l'inertie est le "
    "comportement demandé, et le dire serait du bruit",
    'core.use_turn_detector' in _fen)
cas("l'avertissement part dans le FIL, pas seulement au journal — au journal "
    "il se noie dans quarante lignes de démarrage, et à l'écran la case "
    "continue de promettre une attente qui n'a pas lieu",
    "0, self._dire," in _fen and "⚠ « Attendre la fin de ma phrase »" in _fen)
cas("… et il porte sa CONSÉQUENCE CHIFFRÉE : « neutralisé » ne veut rien dire "
    "pour qui ne l'a pas écrit, « se fermera au bout de 2,5 s de silence » se "
    "comprend et se corrige", "s de silence" in _fen)

egal("le lecteur d'entier de l'avertissement ne lève pas sur une valeur "
     "illisible — on perdrait le message pour la faute qu'il signale",
     [fen._entier_ou(v, 1500) for v in ("2500", None, "x", 3000.0)],
     [2500, 1500, 1500, 3000])

_mot = (RACINE / "core" / "voix" / "moteurs"
        / "fin_de_tour.py").read_text(encoding="utf-8")
cas("neutralisé, le détecteur rend « fini » et non « jamais fini » : "
    "l'inverse retiendrait chaque tour indéfiniment", "return 1.0" in _mot)

# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Le modèle sait quelle heure il est — à l'envoi, pas au démarrage — "
      "et la dernière réponse se réécoute sans reposer la question ni geler "
      "la fenêtre.")
