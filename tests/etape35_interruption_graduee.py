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
"""Acceptation de L'ÉCHELLE D'INTERRUPTION — étape 35.

`docs/briefing_tour_decouple.md` § 6.2, 6.2 bis, 6.2 ter et 6.4. Rien d'autre :
ni l'outil `voix.vider` (§ 3.4), ni l'étiquette « potentiel complément »
(§ 3.3), ni l'envoi anticipé. Ce banc ne les connaît pas et ne doit pas les
attendre.

**Dès qu'on parle par-dessus la lecture, c'est le CODE qui tranche, sur la
durée** — et il tranche en quatre gestes, pas en un seul. La voix baisse, puis
se met en pause pour entendre, puis reprend la phrase qu'elle venait de dire ;
et elle ne saute que si l'utilisateur insiste. C'est exactement l'inverse
d'aujourd'hui, où 1,2 s de parole jettent le tour entier, outils compris.

Donc : **la case est DÉCOCHÉE par défaut**, et décochée, le barge-in se comporte
à la ligne près comme hier. C'est le critère qui compte le plus ici.

  A. le réglage — la case et ses sept seuils ;
  B. l'échelle elle-même, nourrie en trames : les onze scénarios de durée ;
  C. la voix obéit vraiment — un vrai `Pipeline`, un vrai lecteur, la baisse,
     la pause, la reprise de LA MÊME phrase, et le saut qui ne touche PAS au
     drapeau d'interruption ;
  D. l'enveloppe du § 6.2 — la dernière phrase entendue, la phrase coupée avec
     ses points de suspension, et jamais les suivantes ;
  E. les classes de parole du § 6.4 point 1 — arrêt, attente, mot d'écoute ;
  F. la case décochée — le comportement d'aujourd'hui, à l'identique ;
  G. ce qu'on interrompt du côté du modèle, et ce qu'on laisse finir.

**Ce que ce banc ne peut pas prouver sans carte son.** La jonction entre B et C
— « la trame arrive, l'échelle tranche, la voix obéit » — passe par
`Chaine._surveiller`, qui vit sur le rappel de capture. Il faudrait un micro et
un haut-parleur pour la jouer en entier. Elle est donc éprouvée SUR L'ARBRE
(section C, dernier bloc) : le fil est là, et les deux moitiés qu'il relie sont
éprouvées sur le comportement. Rien ne cherche de texte dans la source — une
phrase coupée sur deux lignes rougirait sans faute.

    python tests/etape35_interruption_graduee.py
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
from core import entete as et
from core.orchestrateur import Orchestrateur
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.sas import Sas
from core.voix import chaine as ch
from core.voix import echelle as ec
from core.voix import lecteur as lc
from core.voix import moteurs as mt
from core.voix.parole import Interruption, Pipeline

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


MUET = logging.getLogger("banc.echelle.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


def attendre(condition, limite=5.0, pas=0.005) -> bool:
    """Attend qu'une condition devienne vraie. Rend False au bout du délai."""
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(pas)
    return False


# ============================================================================
# Les doubles
# ============================================================================
class Horloge:
    """Le temps qu'on avance à la main. L'oubli du cumul se mesure dessus."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += float(s)


class LecteurPasAPas(lc.LecteurMuet):
    """Le lecteur pas-à-pas de l'étape 33, qui HONORE en plus la coupure.

    Il est redéfini ici plutôt qu'importé : un banc qui importe un autre banc
    exécuterait ses critères au passage, et un changement dans l'un rougirait
    dans l'autre sans faute.

    Deux ajouts pour ce chantier-ci : il note le GAIN au moment où chaque
    phrase part — c'est la seule façon de voir que la voix a baissé puis
    remonté — et il sort de son point d'arrêt quand on l'arrête, sans quoi la
    pause ne se verrait jamais.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.joues: list = []
        self.gains: list = []
        self.dedans = threading.Event()
        self.feu = threading.Event()
        self.libre = False

    def jouer(self, morceau) -> None:
        self._arret.clear()
        self.joues.append(getattr(morceau, "texte", ""))
        self.gains.append(self.gain)
        if self.libre:
            return
        self.dedans.set()
        fin = time.monotonic() + 5.0
        while time.monotonic() < fin:
            if (self.feu.is_set() or self._arret.is_set()
                    or self._interrompu()):
                break
            time.sleep(0.005)
        self.feu.clear()
        self.dedans.clear()

    def avancer(self) -> None:
        self.feu.set()

    def lacher(self) -> None:
        self.libre = True
        self.feu.set()


class SyntheseFactice:
    nom = "factice"

    def __init__(self):
        self.prononces: list = []

    def prononcer(self, texte):
        self.prononces.append(texte)
        return b"\x00\x00"


class Connecteur:
    """Un cerveau factice dont on observe les interruptions."""

    ID = "factice"

    def __init__(self, salves=()):
        self.salves = list(salves)
        self.interruptions = 0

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
        self.interruptions += 1
        return True


class Registre:
    def outils(self):
        return []

    def module(self, ident):
        return None


def config(**reglages):
    c = cf.Config()
    c.ecrire("core.politique_generale", cf.AUTORISER)
    for cle, v in reglages.items():
        c.ecrire(cle, v)
    return c


def echelle(horloge=None, **reglages):
    return ec.Echelle(config(**reglages),
                      horloge=horloge or Horloge(), journal=MUET)


def chaine_parlante(lecteur=None, sur_interruption=None, **reglages):
    """Une vraie `Chaine`, capable de parler, sans carte son ni modèle."""
    synth = SyntheseFactice()
    lect = lecteur if lecteur is not None else LecteurPasAPas(journal=MUET)
    k = ch.Chaine(config(**reglages), synthese=synth, lecteur=lect,
                  sur_interruption=sur_interruption, journal=MUET)
    return k, synth, lect


# -- nourrir l'échelle ------------------------------------------------------
TRAME_MS = mt.TRAME * 1000 // mt.SR          # 32 ms, et c'est un fait d'audio


def trames(ms: int) -> int:
    """Combien de trames pour `ms` de son. **On ARRONDIT VERS LE BAS.**

    On ne nourrit pas une demi-trame : 450 ms font 14 trames, c'est-à-dire
    448 ms de son. Arrondir vers le haut ferait dire au banc qu'il a joué
    480 ms là où il demandait 450 — et sur un seuil de cumul à 900 ms, les
    trente millisecondes de trop changent lequel des deux critères tranche.
    """
    return max(1, int(ms) // TRAME_MS)


def parler(e, ms, *, assistant=True, arret=None) -> list:
    """`ms` de parole, trame par trame. Rend les gestes rendus.

    `arret` interrompt le nourrissage dès ce geste-là : c'est ainsi qu'on joue
    « un bruit qui cesse DÈS la pause » — on ne peut pas savoir d'avance à
    quelle trame la pause tombera.
    """
    gestes = []
    for _ in range(trames(ms)):
        g = e.trame(True, assistant_parle=assistant, vad=True, nous=False)
        gestes.append(g)
        if arret is not None and g.quoi == arret:
            break
    return gestes


def se_taire(e, *, assistant=True, ferme=True) -> list:
    """Le silence. `ferme` ferme le segment — c'est lui qui dit « il a fini »."""
    g = [e.trame(not ferme, assistant_parle=assistant, vad=False, nous=False)]
    return g


def lire_sans_etre_coupe(e, secondes, horloge, *, assistant=True) -> list:
    """La voix lit tranquillement pendant `secondes`. C'est là que ça s'oublie."""
    horloge.avancer(secondes)
    return se_taire(e, assistant=assistant)


def quoi(gestes) -> list:
    return [g.quoi for g in gestes]


def dernier(gestes, quoi_):
    for g in reversed(gestes):
        if g.quoi == quoi_:
            return g
    return None


# ============================================================================
print("— A. Le réglage : la case DÉCOCHÉE, et les sept seuils —")
# ============================================================================
_case = cf.SCHEMA_PAR_CLE.get("interruption_graduee")
cas("`interruption_graduee` est au schéma — sans quoi il n'y a pas de case",
    _case is not None)
if _case is not None:
    egal("… c'est une case, pas un nombre", _case["type"], "booleen")
    egal("… DÉCOCHÉE par défaut : livrée cochée, elle changerait la façon "
         "d'interrompre sans que personne l'ait demandé",
         _case["defaut"], False)
    egal("… de régime VIF : on la coche pour essayer", _case["regime"], cf.VIF)
    cas("… et elle porte une aide qui dit ce qu'elle change à l'oreille",
        len((_case.get("aide") or "").strip()) > 80)
    egal("… `Config()` neuf la rend décochée",
         cf.Config().lire("core.interruption_graduee"), False)

_SEUILS = {
    "interruption_ecoute_ms": ("entier", 400),
    "interruption_cumul_ms": ("entier", 900),
    "interruption_coupures_max": ("entier", 3),
    "interruption_oubli_s": ("decimal", 10.0),
    "interruption_baisse": ("decimal", 0.3),
}
for _cle, (_type, _defaut) in _SEUILS.items():
    _ch = cf.SCHEMA_PAR_CLE.get(_cle)
    if cas(f"`{_cle}` est au schéma", _ch is not None):
        egal(f"… {_cle} : type", _ch["type"], _type)
        egal(f"… {_cle} : défaut", _ch["defaut"], _defaut)
        egal(f"… {_cle} : régime", _ch["regime"], cf.VIF)

for _cle in ("interruption_mots_arret", "interruption_mots_attente",
             "interruption_mots_ecoute"):
    _ch = cf.SCHEMA_PAR_CLE.get(_cle)
    if cas(f"`{_cle}` est au schéma — les listes sont RÉGLABLES (§ 6.4 point 1)",
           _ch is not None):
        egal(f"… {_cle} : se tape à la main", _ch["type"], "texte")
        cas(f"… {_cle} : et il part garni", bool(str(_ch["defaut"] or "").strip()))

_e = echelle()
egal("l'échelle lit le seuil d'écoute dans la configuration",
     _e.seuil_ecoute_ms, 400)
egal("… le seuil de cumul", _e.seuil_cumul_ms, 900)
egal("… le plafond de coupures", _e.coupures_max, 3)
egal("… le délai d'oubli", _e.oubli_s, 10.0)
egal("… et le niveau de la baisse", _e.baisse, 0.3)
_e2 = echelle(**{"core.interruption_ecoute_ms": 250})
egal("un seuil changé est RELU, pas figé à la construction",
     _e2.seuil_ecoute_ms, 250)
_e3 = ec.Echelle(config(**{"core.interruption_cumul_ms": "pas un nombre"}),
                 journal=MUET)
egal("un réglage illisible ne fait pas tomber l'échelle : elle retombe sur "
     "son défaut", _e3.seuil_cumul_ms, 900)


# ============================================================================
print("\n— B. L'échelle, nourrie en trames : les onze scénarios (§ 6.2) —")
# ============================================================================
print("  · un « mm » de 300 ms — la voix baisse et remonte, rien de plus")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = parler(_e, 300)
egal("la toute première trame de collision fait BAISSER la voix",
     _g[0].quoi, ec.BAISSER)
cas("… et rien d'autre ne se décide pendant les 300 ms : pas de pause",
    ec.PAUSE not in quoi(_g), detail=str(quoi(_g)))
_fin = se_taire(_e)
egal("à la fin du « mm », la voix REMONTE — sans rien répéter (§ 6.2 bis)",
     _fin[0].quoi, ec.REMONTER)
egal("… rien n'entre dans le cumul", _e.cumul, 0)
egal("… rien n'entre dans le compte", _e.coupures, 0)
cas("… et plus aucune interruption n'est en cours", not _e.active)

print("  · un bruit de 500 ms qui cesse dès la pause — fausse alerte")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = parler(_e, 500, arret=ec.PAUSE)
egal("le bruit dure assez pour que la voix se mette en PAUSE",
     _g[-1].quoi, ec.PAUSE)
cas("… la pause arrive APRÈS le seuil d'écoute, jamais avant",
    _g[-1].ms_salve >= 400, detail=f"{_g[-1].ms_salve} ms")
_fin = se_taire(_e)
egal("plus rien après la pause : la LECTURE REPREND (§ 6.2 ter)",
     _fin[0].quoi, ec.REPRENDRE)
egal("… et le motif dit que c'était une fausse alerte",
     "fausse alerte" in _fin[0].motif, True)
egal("… rien n'entre dans le cumul : c'était un bruit, ou notre propre voix",
     _e.cumul, 0)
egal("… ni dans le compte", _e.coupures, 0)

print("  · un « ah d'accord » de 700 ms — pause, puis la MÊME phrase relue")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = parler(_e, 700)
cas("la voix se met en pause", ec.PAUSE in quoi(_g), detail=str(quoi(_g)))
cas("… la parole se poursuit après la pause : c'est bien l'utilisateur",
    _e.coupures == 1, detail=f"{_e.coupures} coupure(s)")
cas("… la lecture ne saute PAS : 700 ms, c'est un mot d'écoute",
    ec.SAUTER not in quoi(_g), detail=str(quoi(_g)))
_fin = se_taire(_e)
egal("à la fin de la parole, la lecture REPREND à la phrase qu'elle venait de "
     "dire (§ 6.2 point 2)", _fin[0].quoi, ec.REPRENDRE)
cas("… et cette fois le cumul a retenu la parole entière",
    _e.cumul >= 700 - TRAME_MS, detail=f"{_e.cumul} ms")

print("  · deux « ah d'accord » de 600 ms à deux secondes d'écart — le CUMUL")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g1 = parler(_e, 600)
se_taire(_e)
cas("le premier ne fait pas sauter la lecture",
    ec.SAUTER not in quoi(_g1), detail=str(quoi(_g1)))
_cumul1 = _e.cumul
lire_sans_etre_coupe(_e, 2.0, _h)
egal("deux secondes de lecture n'effacent rien — l'oubli est à dix secondes",
     _e.cumul, _cumul1)
_g2 = parler(_e, 600)
_s = dernier(_g2, ec.SAUTER)
cas("le second fait SAUTER la lecture", _s is not None,
    detail=str(quoi(_g2)))
if _s is not None:
    egal("… et le journal dit lequel des deux critères a tranché",
         _s.critere, ec.CUMUL)
    cas("… le cumul a bien dépassé le seuil",
        _s.cumul_ms > 900, detail=f"{_s.cumul_ms} ms")
    cas("… alors que le compte, lui, n'était qu'à deux",
        _s.coupures == 2, detail=f"{_s.coupures}")

print("  · les deux mêmes à VINGT secondes d'écart — la lecture ne saute pas")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
parler(_e, 600)
se_taire(_e)
lire_sans_etre_coupe(_e, 20.0, _h)
egal("vingt secondes de lecture sans coupure effacent le cumul", _e.cumul, 0)
egal("… et le compte avec", _e.coupures, 0)
_g2 = parler(_e, 600)
cas("le second « ah d'accord » ne fait donc rien sauter",
    ec.SAUTER not in quoi(_g2), detail=str(quoi(_g2)))
egal("… et la lecture reprend comme la première fois",
     se_taire(_e)[0].quoi, ec.REPRENDRE)

print("  · trois coupures de 450 ms rapprochées — le COMPTE")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_vus = []
for _i in range(3):
    _vus.append(parler(_e, 450))
    if dernier(_vus[-1], ec.SAUTER) is None:
        se_taire(_e)
        _h.avancer(0.5)                 # rapprochées : bien sous l'oubli
cas("les deux premières coupures ne font pas sauter la lecture",
    all(ec.SAUTER not in quoi(v) for v in _vus[:2]),
    detail=str([quoi(v) for v in _vus[:2]]))
_s = dernier(_vus[2], ec.SAUTER)
cas("la troisième, si", _s is not None, detail=str(quoi(_vus[2])))
if _s is not None:
    egal("… et c'est le COMPTE qui a tranché, pas le cumul",
         _s.critere, ec.COMPTE)
    egal("… le compte est au plafond", _s.coupures, 3)

print("  · une parole de 1,2 s — la lecture saute d'emblée")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = parler(_e, 1200)
_s = dernier(_g, ec.SAUTER)
cas("la lecture saute pendant la parole, sans attendre qu'elle finisse",
    _s is not None, detail=str(quoi(_g)))
if _s is not None:
    egal("… par le cumul : une seule coupure, mais trop longue",
         _s.critere, ec.CUMUL)
    cas("… et elle a sauté AVANT la fin des 1,2 s — « sans attendre »",
        _g.index(_s) < trames(1200) - 1,
        detail=f"trame {_g.index(_s)} sur {trames(1200)}")

print("  · ce qui ne vient pas de l'utilisateur ne compte jamais")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = [_e.trame(True, assistant_parle=True, vad=True, nous=True)
      for _ in range(trames(2000))]
cas("notre propre écho, deux secondes durant, ne fait rien du tout",
    set(quoi(_g)) == {ec.RIEN}, detail=str(set(quoi(_g))))
egal("… et rien n'est compté", _e.cumul, 0)
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = [_e.trame(True, assistant_parle=True, vad=True, nous=False, droit=False)
      for _ in range(trames(2000))]
cas("une voix sans le droit d'interrompre ne fait pas baisser la voix non "
    "plus — ce serait lui donner par le bruit ce qu'on lui refuse au carnet",
    set(quoi(_g)) == {ec.RIEN}, detail=str(set(quoi(_g))))

print("  · hors lecture, l'échelle ne fait rien (§ 6.1)")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = [_e.trame(True, assistant_parle=False, vad=True, nous=False)
      for _ in range(trames(2000))]
cas("deux secondes de parole alors que l'assistant SE TAIT : aucun geste",
    set(quoi(_g)) == {ec.RIEN}, detail=str(set(quoi(_g))))
egal("… rien n'est compté : c'est un ajout, pas une interruption",
     _e.cumul, 0)

print("  · une lecture neuve repart de zéro")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
parler(_e, 700)
se_taire(_e)
cas("le cumul porte la première lecture", _e.cumul > 0)
_e.ouvrir_lecture()
egal("… et il repart de zéro à la lecture suivante", _e.cumul, 0)
egal("… le compte aussi", _e.coupures, 0)

print("  · le silence pendant une parole ouverte ne compte pas")
_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
parler(_e, 500)                      # confirmée
_avant = _e.cumul
for _ in range(trames(2000)):
    _e.trame(True, assistant_parle=False, vad=False, nous=False)
egal("deux secondes de traîne — segment ouvert, rien qui sonne — n'ajoutent "
     "rien au cumul : c'est `ms_parole`, pas « le segment est ouvert »",
     _e.cumul, _avant)


# ============================================================================
print("\n— C. La voix obéit : baisser, pause, reprendre, sauter —")
# ============================================================================
print("  · le lecteur sait baisser le son — la baisse n'existait pas")
_l = lc.LecteurMuet(journal=MUET)
egal("un lecteur neuf parle à plein", _l.gain, 1.0)
_l.attenuer(0.3)
egal("… on le fait baisser", _l.gain, 0.3)
_l.attenuer(1.0)
egal("… et remonter", _l.gain, 1.0)
_l.attenuer(-2.0)
cas("un niveau absurde est ramené dans [0, 1] plutôt que d'inverser la phase",
    0.0 <= _l.gain <= 1.0, detail=str(_l.gain))
try:
    import numpy as _np
    _l.attenuer(0.5)
    _bout = _np.ones(8, dtype="float32")
    _sorti = _l._appliquer(_bout)
    cas("et la baisse s'applique VRAIMENT aux échantillons — sinon elle ne "
        "serait qu'un chiffre dans un attribut",
        abs(float(_sorti[0]) - 0.5) < 1e-6, detail=str(_sorti[:2]))
    _l.attenuer(1.0)
    cas("… à plein, le signal passe tel quel, sans multiplication inutile sur "
        "le fil audio du pilote",
        _l._appliquer(_bout) is _bout)
except ImportError:
    print("  (numpy absent — la baisse sur les échantillons n'est pas mesurée)")

print("  · la lecture se jette SANS toucher au drapeau d'interruption")
_inter = Interruption(MUET)
_lu: list = []
_tenu = threading.Event()
_rendu: list = []


def _jouer_lentement(m):
    """Une phrase qui DURE. Un `jouer` instantané finirait les trois avant
    qu'on ait pu jeter quoi que ce soit, et le banc ne mesurerait que la
    vitesse de la machine."""
    _lu.append(getattr(m, "texte", ""))
    _tenu.wait(5.0)


_p = Pipeline(synthetiser=lambda t: b"\x00", jouer=_jouer_lentement,
              interruption=_inter, journal=MUET)
_fil = threading.Thread(target=lambda: _rendu.append(_p.dire(["A.", "B.", "C."])),
                        daemon=True)
_fil.start()
cas("la lecture démarre", attendre(lambda: len(_lu) >= 1))
_p.jeter("échelle d'interruption")
_tenu.set()
cas("… et elle s'arrête", attendre(lambda: not _fil.is_alive()))
egal("le drapeau d'interruption N'A PAS été levé : jeter la lecture n'est pas "
     "interrompre le tour (§ 6.2 point 8)", _inter.leve(), "")
egal("… mais la lecture, elle, est bien close sur le motif qu'on a donné",
     _rendu[-1], "échelle d'interruption")
egal("… et la suite n'a jamais été dite", _lu, ["A."])
_dits: list = []
_p2 = Pipeline(synthetiser=lambda t: b"\x00", jouer=lambda m: _dits.append(m),
               interruption=Interruption(MUET), journal=MUET)
_p2.jeter("une lecture d'avant")
egal("un jet NE SURVIT PAS à la lecture qu'il visait — sans quoi le premier "
     "saut rendrait l'assistant muet pour le reste de la séance",
     _p2.dire(["A."]), "")
egal("… la lecture suivante se fait entendre", len(_dits), 1)

print("  · la chaîne traduit les gestes en actes, sur une vraie lecture")
_vues: list = []
_k, _s, _l = chaine_parlante(sur_interruption=_vues.append)
_fil = threading.Thread(target=_k.dire,
                        args=(["Une.", "Deux.", "Trois."],), daemon=True)
_fil.start()
cas("la lecture est en cours", attendre(_l.dedans.is_set))
cas("… et la chaîne le dit", _k.en_lecture)
_k._agir_echelle(ec.Geste(ec.BAISSER))
egal("BAISSER fait baisser le son au niveau réglé", _l.gain, 0.3)
_k._agir_echelle(ec.Geste(ec.PAUSE))
cas("PAUSE arrête la phrase en cours", attendre(lambda: not _l.dedans.is_set()))
cas("… et SUSPEND la lecture : la phrase suivante ne part pas",
    attendre(lambda: _k._pipeline is not None and _k._pipeline.suspendu))
egal("… une seule phrase a été jouée", len(_l.joues), 1)
_k._agir_echelle(ec.Geste(ec.REPRENDRE, motif="fin de la parole"))
cas("REPRENDRE relit LA MÊME phrase, depuis son début",
    attendre(lambda: len(_l.joues) == 2), detail=str(_l.joues))
egal("… c'est bien la même", _l.joues[:2], ["Une.", "Une."])
egal("… et la voix est remontée avant de la redire", _l.gains[1], 1.0)
_k._agir_echelle(ec.Geste(ec.SAUTER, critere=ec.CUMUL))
cas("SAUTER arrête tout", attendre(lambda: not _fil.is_alive()))
cas("… sans jamais avoir dit la suite", "Deux." not in _l.joues,
    detail=str(_l.joues))
egal("… et sans lever le drapeau d'interruption", _k.interruption.leve(), "")
cas("… la chaîne a PRÉVENU l'application, une fois", len(_vues) == 1,
    detail=str(len(_vues)))
if _vues:
    egal("… en disant quel critère a tranché", _vues[0].critere, ec.CUMUL)
    egal("… aucune phrase n'avait été MENÉE À SON TERME : celle qu'on relisait "
         "a été coupée, et c'est elle que l'enveloppe citera",
         _vues[0].lues, [])
    egal("… la phrase coupée en plein milieu est nommée",
         _vues[0].en_cours, "Une.")
    egal("… et les deux suivantes sont comptées sans être recopiées",
         len(_vues[0].restantes) + len(_vues[0].lues), 2)

print("  · une lecture neuve remet la voix à plein")
_k2, _s2, _l2 = chaine_parlante()
_l2.attenuer(0.3)
_fil2 = threading.Thread(target=_k2.dire, args=(["A.", "B."],), daemon=True)
_fil2.start()
cas("la lecture démarre", attendre(_l2.dedans.is_set))
egal("une baisse oubliée par l'interruption d'avant ne rend pas la lecture "
     "suivante inaudible", _l2.gain, 1.0)
_l2.lacher()
attendre(lambda: not _fil2.is_alive())

print("  · la jonction trame → décision → geste (sur l'arbre)")


def _chemin(n):
    if isinstance(n, ast.Attribute):
        return f"{_chemin(n.value)}.{n.attr}"
    if isinstance(n, ast.Name):
        return n.id
    return "?"


def _appels_de(fichier: Path, nom: str) -> set:
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    vus: set = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.FunctionDef) and n.name == nom:
            for a in ast.walk(n):
                if isinstance(a, ast.Call):
                    vus.add(_chemin(a.func))
    return vus


_surv = _appels_de(RACINE / "core" / "voix" / "chaine.py", "_surveiller")
cas("`_surveiller` nourrit l'échelle", "self.echelle.trame" in _surv,
    detail=str(sorted(x for x in _surv if "echelle" in x)))
cas("… et applique ce qu'elle rend", "self._agir_echelle" in _surv)
cas("… tout en gardant le barge-in d'aujourd'hui pour la case décochée",
    "self.bargein.trame" in _surv)
_dire = _appels_de(RACINE / "core" / "voix" / "chaine.py", "_dire_seul")
cas("une lecture neuve ouvre une échelle neuve",
    "self.echelle.ouvrir_lecture" in _dire,
    detail=str(sorted(x for x in _dire if "echelle" in x)))


# ============================================================================
print("\n— D. L'enveloppe du § 6.2 —")
# ============================================================================
_env = et.enveloppe_interruption(["Première.", "Deuxième."], "Troisième.",
                                 ["Quatrième.", "Cinquième."])
cas("l'enveloppe est un bloc entre crochets, comme celle du § 3.3",
    _env.startswith("[") and _env.endswith("]"), detail=_env[:40])
cas("… elle dit que c'est l'utilisateur qui a interrompu",
    "interrompu" in _env.lower())
cas("… elle cite la dernière phrase ENTENDUE", "Deuxième." in _env)
cas("… et la phrase COUPÉE, avec ses points de suspension",
    "Troisième…" in _env or "Troisième." in _env and "…" in _env,
    detail=_env)
cas("… elle compte ce qui n'a pas été lu", "2 phrase" in _env, detail=_env)
cas("… et ne recopie JAMAIS les phrases suivantes : le modèle les a dans son "
    "historique (décision 1 du § 2)",
    "Quatrième." not in _env and "Cinquième." not in _env, detail=_env)
cas("… elle ne cite pas non plus les phrases entendues autres que la dernière",
    "Première." not in _env, detail=_env)

_rien = et.enveloppe_interruption([], "", [])
cas("rien d'entendu du tout : l'enveloppe le DIT, elle ne se tait pas",
    len(_rien) > 20 and "pas encore" in _rien.lower(), detail=_rien)
cas("… et elle ne promet aucune phrase entendue", "«" not in _rien,
    detail=_rien)

_fini = et.enveloppe_interruption(["Tout.", "Entendu."], "", [])
cas("coupée entre deux phrases, l'enveloppe ne parle pas d'une phrase coupée",
    "…" not in _fini, detail=_fini)
cas("… et dit qu'il ne restait rien à lire",
    "0 phrase" not in _fini and "Entendu." in _fini, detail=_fini)

_outil = et.enveloppe_interruption(["A."], "B.", ["C."],
                                   outil="poste.capturer")
cas("un outil à effet déjà parti est ANNONCÉ : il finit, et le modèle doit "
    "savoir que son résultat reviendra (§ 6.2 point 8)",
    "poste.capturer" in _outil, detail=_outil)
cas("… sans outil en vol, l'enveloppe n'en parle pas",
    "outil" not in _env.lower(), detail=_env)

_long = et.enveloppe_interruption(["x" * 400], "y" * 400, ["z"])
cas("une phrase démesurée est tronquée : l'enveloppe est un repère, pas une "
    "recopie de la réponse",
    "x" * 400 not in _long and "y" * 400 not in _long,
    detail=f"{len(_long)} car.")
cas("… et l'ensemble reste court devant la demande qu'il précède",
    len(_long) < 650, detail=f"{len(_long)} car.")

cas("l'enveloppe ne lève jamais, même sur des entrées biscornues",
    isinstance(et.enveloppe_interruption(None, None, None), str))
egal("… et se colle DEVANT le texte, comme l'en-tête d'envoi",
     et.coller("ma phrase", "[enveloppe]").startswith("[enveloppe]"), True)


# ============================================================================
print("\n— E. Les classes de parole (§ 6.4 point 1) —")
# ============================================================================
_e = echelle()
for _mot in ("stop", "Stop !", "tais-toi", "TAIS TOI", "chut", "non"):
    egal(f"« {_mot} » est un mot d'ARRÊT", _e.classer(_mot), ec.ARRET)
for _mot in ("attends", "Attends…", "une seconde", "deux secondes"):
    egal(f"« {_mot} » est une ATTENTE", _e.classer(_mot), ec.ATTENTE)
for _mot in ("oui", "ok", "mm", "ah d'accord", "d'accord", "hmm"):
    egal(f"« {_mot} » est un mot d'ÉCOUTE", _e.classer(_mot), ec.ECOUTE)

egal("une vraie phrase n'est AUCUNE des trois — elle part au modèle",
     _e.classer("non, ce n'est pas du tout ce que je voulais dire"), ec.AUTRE)
egal("… et c'est le piège de cette règle : « non » seul arrête, « non, mais… » "
     "est une demande. La classe ne se reconnaît que sur un segment qui ne "
     "contient RIEN d'autre",
     _e.classer("attends je vais te donner le numéro"), ec.AUTRE)
egal("un silence n'est rien", _e.classer(""), ec.AUTRE)
egal("… et l'arrêt l'emporte sur l'écoute quand les deux se disent",
     _e.classer("ok stop"), ec.ARRET)

_e4 = echelle(**{"core.interruption_mots_arret": "ça suffit, terminé"})
egal("les listes sont RÉGLABLES : un mot ajouté est reconnu",
     _e4.classer("ça suffit"), ec.ARRET)
egal("… et ce qui n'y est plus ne l'est plus", _e4.classer("stop"), ec.AUTRE)
_e5 = echelle(**{"core.interruption_mots_arret": "   "})
egal("une liste vidée ne fait pas tomber le classement",
     _e5.classer("stop"), ec.AUTRE)


# ============================================================================
print("\n— F. La case DÉCOCHÉE : le comportement d'aujourd'hui —")
# ============================================================================
_k, _s, _l = chaine_parlante()
cas("décochée, la chaîne ne consulte pas l'échelle", not _k.graduee)
_k2, _s2, _l2 = chaine_parlante(**{"core.interruption_graduee": True})
cas("cochée, elle la consulte", _k2.graduee)
cas("… et le réglage se relit en séance, il n'est pas figé à la construction",
    not ch.Chaine(config(), synthese=SyntheseFactice(),
                  lecteur=lc.LecteurMuet(journal=MUET),
                  journal=MUET).graduee)

# LE CŒUR DE LA SECTION : décochée, la coupure ferme du barge-in lève toujours
# le drapeau d'interruption du TOUR ENTIER — c'est ce qui change quand on coche.
from core.voix import bargein as bg                              # noqa: E402

_h = Horloge()
_b = bg.BargeIn(config(), horloge=_h, journal=MUET)
_v = None
for _ in range(trames(4000)):
    _v = _b.trame(True, assistant_parle=True, vad=True, nous=False)
    if _v.quoi == bg.COUPURE:
        break
egal("le barge-in d'aujourd'hui rend toujours sa COUPURE ferme à 3 s",
     _v.quoi, bg.COUPURE)
cas("… et l'échelle, elle, aurait sauté bien avant",
    trames(900) < trames(3000))

_h = Horloge()
_e = echelle(_h)
_e.ouvrir_lecture()
_g = parler(_e, 4000)
cas("cochée, c'est l'échelle qui tranche, et elle ne rend JAMAIS de « coupure "
    "ferme » : elle rend un saut de LECTURE",
    dernier(_g, ec.SAUTER) is not None
    and all(g.quoi != "coupure" for g in _g), detail=str(set(quoi(_g))))

_appels_c = _appels_de(RACINE / "core" / "voix" / "chaine.py", "_surveiller")
cas("et le chemin d'aujourd'hui lève toujours l'interruption — on ne l'a pas "
    "débranché, on l'a mis derrière la case",
    "self.interruption.lever" in _appels_c, detail=str(
        sorted(x for x in _appels_c if "interruption" in x)))


# ============================================================================
print("\n— G. Ce qu'on interrompt du côté du modèle (§ 6.2 point 8) —")
# ============================================================================
def orchestrateur():
    c = config()
    conn = Connecteur()
    o = Orchestrateur(conn, Registre(),
                      Porte(c, FileQuestions(pas=0.005), journal=MUET),
                      Sas(c, journal=MUET), journal=MUET)
    return o, conn


_o, _conn = orchestrateur()
egal("au repos, le modèle ne génère pas", _o.generation_en_cours, False)
_ok, _dit = _o.interrompre_la_generation("échelle")
egal("… donc jeter la lecture n'interrompt RIEN : « jeter la lecture "
     "n'interrompt pas un agent qui a fini »", _ok, False)
egal("… et personne n'a été dérangé", _conn.interruptions, 0)
cas("… on dit pourquoi, plutôt que de rendre un faux silencieux",
    len(_dit) > 10, detail=_dit)

_o, _conn = orchestrateur()
_o.generation_en_cours = True
_ok, _dit = _o.interrompre_la_generation("échelle")
egal("le modèle génère encore : on l'interrompt", _ok, True)
egal("… et le connecteur l'a reçu", _conn.interruptions, 1)

_o, _conn = orchestrateur()
_o.generation_en_cours = True
_o.outil_a_effet = "poste.taper_texte"
_ok, _dit = _o.interrompre_la_generation("échelle")
egal("UN OUTIL À EFFET DÉJÀ PARTI VA JUSQU'AU BOUT — on n'abandonne pas une "
     "frappe à moitié faite", _ok, False)
egal("… le connecteur n'est pas touché", _conn.interruptions, 0)
cas("… et l'on NOMME l'outil, pour que l'enveloppe puisse le dire",
    "poste.taper_texte" in _dit, detail=_dit)

cas("un outil de LECTURE, lui, ne retient personne",
    not ec.a_effet(ct.LECTURE))
for _r in (ct.ECRITURE, ct.RESEAU, ct.EXECUTION, ct.DESTRUCTION):
    cas(f"… « {_r} » est un effet, et on l'attend", ec.a_effet(_r))

_o, _conn = orchestrateur()
cas("l'orchestrateur part sans aucun outil à effet en vol",
    not _o.outil_a_effet)
_appel = _appels_de(RACINE / "core" / "orchestrateur.py", "_un_appel")
cas("et c'est `_un_appel` qui le pose, là où l'outil part vraiment",
    "self._noter_effet" in _appel or "module.appeler" in _appel,
    detail=str(sorted(x for x in _appel if "effet" in x or "appeler" in x)))


# ============================================================================
print("\n— H. Ce que la fenêtre en fait : gardé, puis envoyé —")
# ============================================================================
# LA FENÊTRE SANS TK. On appelle ses méthodes sur un objet qui porte exactement
# ce qu'elles touchent — pas pour les isoler par principe, mais parce qu'ouvrir
# une vraie fenêtre demande un écran, et qu'un banc qui en demande un ne tourne
# nulle part. Les méthodes sont les VRAIES : c'est leur comportement qui est
# éprouvé, pas une copie de leur logique.
import core.ui.fenetre as fen                                    # noqa: E402


class FausseFenetre:
    """La fenêtre réduite à ce que ces méthodes-là touchent."""

    def __init__(self, chaine=None, orchestrateur=None, graduee=True,
                 tour_en_vol=False):
        self.config_ = config(**{"core.interruption_graduee": graduee})
        self.chaine = chaine
        self.orchestrateur = orchestrateur
        self._en_attente = None
        self._enveloppe_interruption = ""
        self._tour_en_vol = tour_en_vol
        self.dits: list = []
        self.soumis: list = []

    # ce que la fenêtre fournit à ces méthodes-là
    def _dire(self, t):
        self.dits.append(t)

    def _fil_tour_vivant(self):
        return self._tour_en_vol

    def _soumettre(self, texte, pieces):
        self.soumis.append((texte, list(pieces or [])))

    def _rafraichir_etat(self):
        return None

    # les vraies, liées à cet objet-ci
    _graduee = fen.Fenetre._graduee
    _lecture_en_cours = fen.Fenetre._lecture_en_cours
    _mettre_en_attente = fen.Fenetre._mettre_en_attente
    _lecture_interrompue = fen.Fenetre._lecture_interrompue
    _lecture_finie = fen.Fenetre._lecture_finie
    _parole_par_dessus_la_lecture = fen.Fenetre._parole_par_dessus_la_lecture


class Phrase:
    def __init__(self, texte):
        self.texte = texte


print("  · parole brève, puis lecture menée au bout — la parole part ensuite")
_f = FausseFenetre()
_f._mettre_en_attente("et aussi la date", [])
cas("la parole dite par-dessus la lecture est GARDÉE", _f._en_attente
    is not None)
egal("… et rien n'est parti tant que la voix lisait", _f.soumis, [])
_f._lecture_finie()
egal("à la fin de la lecture, elle part — comme un message ordinaire en "
     "attente (§ 6.2 point 6)", [t for t, _p in _f.soumis],
     ["et aussi la date"])
egal("… et la place est libérée", _f._en_attente, None)

print("  · … mais pas pendant qu'un tour vole : il s'en chargera")
_f = FausseFenetre(tour_en_vol=True)
_f._mettre_en_attente("plus tard", [])
_f._lecture_finie()
egal("deux départs pour une seule parole feraient deux tours sur la même "
     "console", _f.soumis, [])
cas("… et la parole est toujours gardée", _f._en_attente is not None)

print("  · case décochée : la fenêtre ne fait RIEN de plus qu'hier")
_f = FausseFenetre(graduee=False)
_f._mettre_en_attente("comme hier", [])
_f._lecture_finie()
egal("décochée, la fin de lecture n'est pas un point de départ : la place "
     "d'attente se vide à la fin du TOUR, et pas ailleurs", _f.soumis, [])

print("  · l'enveloppe s'arme à la coupure, et le modèle est traité à part")
_o, _conn = orchestrateur()
_o.generation_en_cours = True
_f = FausseFenetre(orchestrateur=_o)
_f._lecture_interrompue(ec.Interrompue(
    critere=ec.CUMUL, lues=["Entendue."], en_cours="Coupée.",
    restantes=["Jamais lue."], cumul_ms=1056, coupures=2))
cas("l'enveloppe est armée", bool(_f._enveloppe_interruption))
cas("… elle cite la phrase coupée, rendue à son suspens",
    "« Coupée… »" in _f._enveloppe_interruption,
    detail=_f._enveloppe_interruption)
egal("… le modèle générait encore : il est interrompu", _conn.interruptions, 1)
cas("… et le fil le dit, critère compris",
    any("cumul" in d for d in _f.dits), detail=str(_f.dits))

_o, _conn = orchestrateur()
_o.generation_en_cours = True
_o.outil_a_effet = "courriel.envoyer_courriel"
_f = FausseFenetre(orchestrateur=_o)
_f._lecture_interrompue(ec.Interrompue(critere=ec.COMPTE, lues=["A."]))
egal("un outil à effet déjà parti : le modèle n'est PAS interrompu",
     _conn.interruptions, 0)
cas("… et l'enveloppe le NOMME, pour qu'il ne le relance pas",
    "courriel.envoyer_courriel" in _f._enveloppe_interruption,
    detail=_f._enveloppe_interruption)

print("  · « stop » : jeté, et rien ne part")
_k, _s, _l = chaine_parlante(**{"core.interruption_graduee": True})
_fil = threading.Thread(target=_k.dire, args=(["Une.", "Deux."],), daemon=True)
_fil.start()
cas("une lecture est en cours", attendre(_l.dedans.is_set))
_f = FausseFenetre(chaine=_k)
_f._mettre_en_attente("ce qui attendait", [])
cas("« stop » est consommé par la fenêtre : il ne part pas au modèle",
    _f._parole_par_dessus_la_lecture(Phrase("stop")))
cas("… la lecture est jetée", attendre(lambda: not _fil.is_alive()))
cas("… sans jamais avoir dit la suite", "Deux." not in _l.joues,
    detail=str(_l.joues))
egal("… rien n'est parti", _f.soumis, [])
egal("… et ce qui attendait est abandonné : il a demandé le silence, pas une "
     "réponse", _f._en_attente, None)
egal("… le drapeau d'interruption reste baissé", _k.interruption.leve(), "")

print("  · « attends » : la voix reste tue, et la parole est gardée")
_k, _s, _l = chaine_parlante(**{"core.interruption_graduee": True})
_fil = threading.Thread(target=_k.dire, args=(["Une.", "Deux."],), daemon=True)
_fil.start()
cas("une lecture est en cours", attendre(_l.dedans.is_set))
_f = FausseFenetre(chaine=_k)
cas("« attends » est consommé lui aussi",
    _f._parole_par_dessus_la_lecture(Phrase("attends")))
cas("… la lecture est SUSPENDUE, pas jetée",
    attendre(lambda: _k._pipeline is not None and _k._pipeline.suspendu))
cas("… elle n'est pas finie pour autant", _fil.is_alive())
cas("… et ce qu'il a dit est gardé", _f._en_attente is not None)
# ET UNE PHRASE LIVRÉE NE LA RÉVEILLE PAS. `_livrer` rouvre le tour du
# barge-in à chaque phrase entendue, et ce geste-là relançait la lecture : la
# voix serait repartie pour être retue aussitôt, c'est-à-dire un mot prononcé
# par-dessus quelqu'un qui vient de demander le silence.
_k._rouvrir_le_tour()
cas("… et une phrase livrée entre-temps ne réveille pas la voix",
    _k._pipeline is not None and _k._pipeline.suspendu)
_k._pipeline.reprendre()
_l.lacher()
attendre(lambda: not _fil.is_alive())

print("  · un mot d'écoute, lui, ne change rien : la durée a déjà tout fait")
_k, _s, _l = chaine_parlante(**{"core.interruption_graduee": True})
_fil = threading.Thread(target=_k.dire, args=(["Une.", "Deux."],), daemon=True)
_fil.start()
attendre(_l.dedans.is_set)
_f = FausseFenetre(chaine=_k)
cas("« ah d'accord » n'est pas consommé ici",
    not _f._parole_par_dessus_la_lecture(Phrase("ah d'accord")))
cas("… et la lecture n'a pas bougé", _fil.is_alive())
_l.lacher()
attendre(lambda: not _fil.is_alive())

print("  · hors lecture, la transcription ne consomme rien")
_f = FausseFenetre(chaine=_k)
cas("« stop » dit alors que rien ne lit est une phrase comme une autre : "
    "hors lecture, rien ne change dans ce chantier (§ 6.1)",
    not _f._parole_par_dessus_la_lecture(Phrase("stop")))

print("  · ce que `_soumettre` fait de la parole (sur l'arbre)")
_soum = _appels_de(RACINE / "core" / "ui" / "fenetre.py", "_soumettre")
cas("`_soumettre` regarde si une lecture est en cours",
    "self._lecture_en_cours" in _soum, detail=str(sorted(
        x for x in _soum if "lecture" in x)))
cas("… et garde la parole plutôt que de l'envoyer",
    "self._mettre_en_attente" in _soum)
cas("… puis colle l'enveloppe devant ce qui part",
    "ent.coller" in _soum, detail=str(sorted(
        x for x in _soum if "coller" in x or "enveloppe" in x)))
_stop = _appels_de(RACINE / "core" / "ui" / "fenetre.py", "_stop")
_arbre_fen = ast.parse((RACINE / "core" / "ui" / "fenetre.py").read_text(
    encoding="utf-8"))
_desarme = [n.name for n in ast.walk(_arbre_fen)
            if isinstance(n, ast.FunctionDef)
            for a in ast.walk(n)
            if isinstance(a, ast.Assign)
            # ON DESCEND DANS LES CIBLES. `_soumettre` la consomme par une
            # affectation DOUBLE — `ligne, self._… = self._…, ""` — dont la
            # cible est un tuple : regarder les cibles au premier niveau
            # seulement l'avait manquée, et le critère disait « elle ne se
            # consomme nulle part » d'un code qui la consomme bien.
            and any(_chemin(c) == "self._enveloppe_interruption"
                    for t in a.targets for c in ast.walk(t))]
cas("et le ⏹ désarme l'enveloppe — après lui, la phrase suivante n'a rien "
    "interrompu", "_stop" in _desarme, detail=str(sorted(set(_desarme))))
cas("… comme le fait aussi le mot d'arrêt, et comme le fait l'envoi qui la "
    "consomme : une enveloppe ne se pose qu'une fois",
    {"_lecture_interrompue", "_parole_par_dessus_la_lecture", "_soumettre"}
    <= set(_desarme), detail=str(sorted(set(_desarme))))
_f = FausseFenetre()
_f._enveloppe_interruption = "[quelque chose]"
_f._lecture_interrompue(ec.Interrompue(critere=ec.CUMUL, lues=["A."]))
cas("une seconde coupure REMPLACE l'enveloppe, elle ne s'y ajoute pas : deux "
    "enveloppes devant une phrase se contrediraient",
    _f._enveloppe_interruption.count("[") == 1,
    detail=_f._enveloppe_interruption)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) non tenu(s) :")
    for t in _echecs:
        print(f"   — {t}")
    sys.exit(1)
print("✓ l'échelle d'interruption tient tous ses critères")
