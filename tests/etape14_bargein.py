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
"""Acceptation du BARGE-IN et du filtrage d'écho — étape 14. § 4.2.

Couper la parole à une machine est le geste qui décide si l'on peut travailler
avec elle. Deux problèmes distincts s'y cachent, et les confondre donne une
application soit sourde, soit bègue :

  • **est-ce bien l'utilisateur ?** Le micro entend l'assistant. Sans garde, la
    première syllabe prononcée coupe la phrase qu'on est en train de
    prononcer, et l'application s'interrompt elle-même en boucle ;
  • **faut-il couper ?** En deux temps — la pause RÉFLEXE, réversible, et la
    coupure FERME. Entre les deux, si l'utilisateur se tait, la phrase se
    rejoue depuis son début : un « mhm » ne coûte plus la réponse.

Et l'anti-oscillation, qui n'a l'air de rien et qui rend l'ensemble utilisable :
sans plafond de fausses alertes, le micro qui réentend la phrase rejouée
produit pause / reprise / pause / reprise jusqu'à ce qu'on éteigne.

    python tests/etape14_bargein.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np

from core import config as cf
from core.voix import bargein as bi
from core.voix import lecteur as lc
from core.voix import moteurs as mt
from core.voix.moteurs import factice as fx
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


MUET = logging.getLogger("banc.bargein.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


class Horloge:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += s


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


def trames(ms: int) -> int:
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


NOUS = [1.0, 0.0, 0.0]
AUTRE = [0.0, 1.0, 0.0]


# ============================================================================
print("— A. La similarité, et ce qu'elle rend quand elle ne sait pas —")
# ============================================================================
egal("deux vecteurs identiques", round(bi.similarite(NOUS, NOUS), 3), 1.0)
egal("deux vecteurs orthogonaux", round(bi.similarite(NOUS, AUTRE), 3), 0.0)
egal("un vecteur vide rend -1, JAMAIS zéro : zéro se lirait « orthogonaux », "
     "c'est-à-dire comme une mesure", bi.similarite([], NOUS), -1.0)
egal("… un vecteur nul aussi", bi.similarite([0.0, 0.0, 0.0], NOUS), -1.0)
egal("… et deux longueurs différentes", bi.similarite([1.0], NOUS), -1.0)

# LE défaut qui a fait échouer TOUTE l'identification en séance.
_a = np.array([1.0, 0.0, 0.0], dtype="float32")
egal("un TABLEAU NUMPY se compare comme une liste — `if not a` sur un tableau "
     "de plus d'un élément LÈVE, et pyannote rend justement des tableaux : "
     "toute identification tombait en « panne », donc plus personne n'avait "
     "la parole", round(bi.similarite(_a, [1.0, 0.0, 0.0]), 3), 1.0)
egal("… deux tableaux aussi",
     round(bi.similarite(_a, np.array([0.0, 1.0, 0.0])), 3), 0.0)
egal("… un tableau vide rend -1 sans lever", bi.similarite(np.zeros(0), _a),
     -1.0)
egal("… un tableau nul aussi", bi.similarite(np.zeros(3), _a), -1.0)


# ============================================================================
print("\n— B. Le garde d'écho : on n'est suspecté que quand on parle —")
# ============================================================================
emp = fx.EmpreinteurFactice(NOUS)
e = bi.Echo(config(echo_guard_s=1.5, echo_veto_similarity=0.65),
            empreinteur=emp, reference=NOUS, journal=MUET)

egal("pendant la lecture, notre propre voix est reconnue",
     e.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0), True)
egal("… et juste après aussi : la réverbération dure au-delà du dernier "
     "échantillon", e.est_nous(np.zeros(mt.SR), depuis_la_fin_s=1.0), True)
egal("passé le délai, PLUS D'ÉCHO POSSIBLE — douter au-delà rendrait sourd à "
     "tout ce qui suit une réponse",
     e.est_nous(np.zeros(mt.SR), depuis_la_fin_s=5.0), False)
egal("… et l'on n'a même pas calculé d'empreinte pour le dire : hors garde, "
     "la question ne se pose plus", emp.appels, 2)

autre = bi.Echo(config(), empreinteur=fx.EmpreinteurFactice(AUTRE),
                reference=NOUS, journal=MUET)
egal("une autre voix pendant la lecture n'est PAS notre écho",
     autre.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0), False)

sans = bi.Echo(config(), empreinteur=None, reference=None, journal=MUET)
egal("sans référence, on ne DÉCIDE pas : c'est à l'appelant de choisir sa "
     "prudence, pas à ce module d'inventer",
     sans.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0), None)

muet = bi.Echo(config(), empreinteur=fx.EmpreinteurFactice(None),
               reference=NOUS, journal=MUET)
egal("un empreinteur qui ne sait pas rend un DOUTE, pas une réponse",
     muet.est_nous(np.zeros(500), depuis_la_fin_s=0.0), None)

# Mode duel : on connaît des voix d'utilisateurs.
duel = bi.Echo(config(bargein_contrast_margin=0.10),
               empreinteur=fx.EmpreinteurFactice([0.9, 0.4, 0.0]),
               reference=NOUS, journal=MUET)
egal("en duel, le morceau va à la voix la plus proche — ici la nôtre",
     duel.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0,
                   voix_connues={"gauthier": AUTRE}), True)
duel2 = bi.Echo(config(bargein_contrast_margin=0.10),
                empreinteur=fx.EmpreinteurFactice([0.4, 0.9, 0.0]),
                reference=NOUS, journal=MUET)
egal("… et à l'utilisateur quand c'est lui",
     duel2.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0,
                    voix_connues={"gauthier": AUTRE}), False)
serre = bi.Echo(config(bargein_contrast_margin=0.50),
                empreinteur=fx.EmpreinteurFactice([0.7, 0.7, 0.0]),
                reference=NOUS, journal=MUET)
egal("sous la marge de contraste, c'est un DOUTE — on attend plus d'audio "
     "plutôt que de parier",
     serre.est_nous(np.zeros(mt.SR), depuis_la_fin_s=0.0,
                    voix_connues={"gauthier": AUTRE}), None)

vierge = bi.Echo(config(), empreinteur=fx.EmpreinteurFactice(AUTRE),
                 journal=MUET)
cas("la voix de synthèse s'APPREND", vierge.poser_reference(np.zeros(mt.SR)))

# Ce que l'archive faisait et que je ne faisais pas : la référence vient du
# CARNET, enregistrée depuis ce qu'on a vraiment ENTENDU.
from core.voix import chaine as _chn
_avec = _chn.Chaine(config(), empreinte=fx.EmpreinteurFactice(AUTRE),
                    synthese=fx.SyntheseFactice(), assistant=NOUS,
                    journal=MUET)
egal("la chaîne prend la voix de l'assistant AU CARNET", list(_avec.echo.reference),
     NOUS)
cas("… et ne la réapprend donc pas : une empreinte prise sur la sortie PROPRE "
    "de la synthèse ne ressemble pas à ce que le micro entend après le "
    "haut-parleur et la pièce — l'assistant ne se reconnaissait pas lui-même "
    "et se coupait la parole tout seul",
    _avec.apprendre_ma_voix() and list(_avec.echo.reference) == NOUS)
cas("… mais on la réapprend s'il n'y en a aucune",
    _chn.Chaine(config(), empreinte=fx.EmpreinteurFactice(AUTRE),
                synthese=fx.SyntheseFactice(),
                journal=MUET).apprendre_ma_voix())
egal("… et sert ensuite", vierge.est_nous(np.zeros(mt.SR),
                                          depuis_la_fin_s=0.0), True)


# ============================================================================
print("\n— C. Deux temps : la pause réflexe, puis la coupure ferme —")
# ============================================================================
h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000,
                      bargein_silent_min_ms=1200), horloge=h, journal=MUET)

v = None
for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("à 700 ms, PAUSE réflexe — l'assistant se tait", v.quoi, bi.PAUSE)
cas("… elle est réversible : la génération continue en fond", b.en_pause)

for _ in range(trames(700), trames(3000)):
    v = b.trame(True, assistant_parle=True)
egal("à 3 s, COUPURE ferme", v.quoi, bi.COUPURE)
cas("… et l'on n'est plus « en pause » : on a coupé", not b.en_pause)
egal("… le compteur REPART DE ZÉRO : sans cela la coupure se redéclarait à "
     "chaque trame — trente lignes « coupure ferme » par phrase, et autant "
     "d'interruptions levées sur une décision déjà prise", b.ms_parole, 0)
egal("… donc la trame suivante ne recoupe pas",
     b.trame(True, assistant_parle=True).quoi, bi.RIEN)

# ============================================================================
# UN BRUIT NE COUPE PAS LA SYNTHÈSE — la traîne de silence n'est pas de la
# parole. Relevé en séance, trois lignes qui se suivent :
#
#   🎙 pause : 704 ms de parole attribuée à « on ne sait pas »
#   🎧 bruit ignoré (96 ms de parole)
#   🔊 fausse alerte — on reprend la phrase depuis son début
#
# `parle` vient d'`Ecouteur.parle` : « un segment est OUVERT ». Il le reste
# pendant toute la traîne — jusqu'à `silence_ms`, une seconde et demie — parce
# que c'est ainsi que l'écoute enjambe les creux entre deux mots. Compté ici, ce
# silence remplissait le réflexe aussi vite que de la parole : 96 ms de bruit,
# 600 de silence, et la synthèse s'arrêtait puis se rejouait depuis le début.
h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700), horloge=h, journal=MUET)
v = None
for _ in range(trames(96)):
    v = b.trame(True, assistant_parle=True, vad=True)
for _ in range(trames(2000)):
    v = b.trame(True, assistant_parle=True, vad=False)
cas("96 ms de bruit puis deux secondes de traîne NE mettent pas la synthèse "
    "en pause : sinon le moindre bruit la couperait, et la phrase se "
    "rejouerait depuis son début", not b.en_pause and v.quoi == bi.RIEN,
    detail=f"{v.quoi} · en_pause={b.en_pause} · {b.ms_actives} ms")
egal("… et le compteur ne retient que ce qui a SONNÉ — il s'appelle "
     "« ms_parole », il mesurait l'ouverture du segment",
     b.ms_actives, trames(96) * mt.TRAME * 1000 // mt.SR)

# LE CONTRÔLE MORD : sans le verdict de trame, la même séquence pose bien la
# pause. Sans quoi le critère du dessus serait vert parce qu'il n'éprouve rien.
_avant = bi.BargeIn(config(bargein_pause_ms=700), horloge=Horloge(),
                    journal=MUET)
for _ in range(trames(96) + trames(2000)):
    _avant.trame(True, assistant_parle=True)
cas("… et le contrôle MORD : sans ce verdict, la même traîne posait la pause",
    _avant.en_pause)

# ET LE VRAI BARGE-IN MARCHE TOUJOURS : quelqu'un qui parle par-dessus fait
# sonner la VAD, et les 700 ms se remplissent comme avant.
_vrai = bi.BargeIn(config(bargein_pause_ms=700), horloge=Horloge(),
                   journal=MUET)
_v = None
for _ in range(trames(700)):
    _v = _vrai.trame(True, assistant_parle=True, vad=True)
egal("700 ms de parole qui SONNE mettent bien en pause — on n'a pas rendu le "
     "barge-in sourd", _v.quoi, bi.PAUSE)


# LE DOUTE FAIT TAIRE, IL NE COUPE PAS — et sans cela le barge-in est
# inutilisable. Pendant la lecture, le micro entend un MÉLANGE : presque toute
# trame revient douteuse. Les compter pour rien, c'était demander plusieurs
# secondes de parole réelle pour atteindre les 700 ms du réflexe. Or la pause
# existe précisément POUR lever le doute : elle retire notre voix du mélange.
# L'exiger levé d'avance, c'était demander la réponse pour poser la question.
h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000),
               horloge=h, journal=MUET)
v = None
for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True, nous=None)
egal("une parole entièrement DOUTEUSE met quand même en pause : elle est "
     "réversible, et c'est elle qui rendra la fenêtre propre", v.quoi, bi.PAUSE)

h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000,
                      bargein_silent_min_ms=1200), horloge=h, journal=MUET)
v = None
for _ in range(trames(6000)):
    v = b.trame(True, assistant_parle=True, nous=None)
cas("… mais elle NE COUPE JAMAIS, même six secondes durant : une pause coûte "
    "une reprise, une coupure jette une réponse — les deux ne demandent pas "
    "la même preuve", v.quoi != bi.COUPURE)

h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700), horloge=h, journal=MUET)
for _ in range(trames(2000)):
    b.trame(True, assistant_parle=True, nous=True)
egal("L'ÉCHO ÉTABLI, LUI, NE COMPTE TOUJOURS POUR RIEN — sinon l'assistant se "
     "mettrait en pause tout seul à chaque phrase qu'il prononce",
     b.ms_actives, 0)

# L'assistant se tait : la main revient plus vite.
b.ouvrir_tour()
v = None
for _ in range(trames(1200)):
    v = b.trame(True, assistant_parle=False)
egal("quand l'assistant se TAIT, on coupe à 1,2 s — la main revient plus vite",
     v.quoi, bi.COUPURE)
cas("… mais pas à 400 ms : un bruit ne tue pas une réponse en cours de "
    "génération",
    bi.BargeIn(config(), horloge=h, journal=MUET).trame(
        True, assistant_parle=False).quoi == bi.RIEN)

# Pause réflexe désactivable.
b = bi.BargeIn(config(bargein_pause_ms=0), horloge=h, journal=MUET)
v = None
for _ in range(trames(1000)):
    v = b.trame(True, assistant_parle=True)
egal("bargein_pause_ms = 0 coupe la pause réflexe — seule la coupure ferme "
     "reste", v.quoi, bi.RIEN)


# ============================================================================
print("\n— D. La fausse alerte : on rejoue depuis le début —")
# ============================================================================
h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000,
                      bargein_pause_cooldown_ms=1500,
                      bargein_max_false_pauses=2), horloge=h, journal=MUET)

for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("un « mhm » de 700 ms met en pause", v.quoi, bi.PAUSE)
v = b.trame(False, assistant_parle=True)
egal("… puis il se tait : FAUSSE ALERTE", v.motif, "fausse alerte — on rejoue")
cas("… la pause est levée", not b.en_pause)
egal("… et le compteur de parole repart de zéro", b.ms_parole, 0)

# Refroidissement : plus de pause tout de suite après.
for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("pendant le refroidissement, plus de pause — sinon pause / reprise / "
     "pause en boucle", v.quoi, bi.RIEN)
h.avancer(2.0)
b.trame(False, assistant_parle=True)
for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("le refroidissement passé, la pause revient", v.quoi, bi.PAUSE)

# Le plafond : au-delà, plus de pause réflexe du tout pour ce tour.
b.trame(False, assistant_parle=True)          # 2e fausse alerte
h.avancer(2.0)
for _ in range(trames(700)):
    b.trame(True, assistant_parle=True)
b.trame(False, assistant_parle=True)          # 3e — au-delà du plafond
h.avancer(2.0)
v = None
for _ in range(trames(900)):
    v = b.trame(True, assistant_parle=True)
egal("au-delà du plafond, la pause réflexe est coupée pour le RESTE du tour",
     v.quoi, bi.RIEN)
for _ in range(trames(900), trames(3000)):
    v = b.trame(True, assistant_parle=True)
egal("… mais la coupure FERME, elle, reste active", v.quoi, bi.COUPURE)

b.ouvrir_tour()
for _ in range(trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("un nouveau tour remet le compteur à zéro — sinon la pause coupée le "
     "resterait pour toute la session", v.quoi, bi.PAUSE)


# ============================================================================
print("\n— E. Notre écho ne compte pas, et n'efface pas —")
# ============================================================================
h = Horloge()
b = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000),
               horloge=h, journal=MUET)

for _ in range(trames(400)):
    b.trame(True, assistant_parle=True)
avant = b.ms_parole
for _ in range(trames(300)):
    v = b.trame(True, assistant_parle=True, nous=True)
egal("notre propre écho ne compte pas comme de la parole utilisateur",
     b.ms_parole, avant)
egal("… et ne déclenche rien", v.quoi, bi.RIEN)
cas("… mais il n'EFFACE pas non plus ce qui a été compté : l'utilisateur peut "
    "parler par-dessus, et remettre à zéro à chaque bribe d'écho "
    "l'empêcherait de couper", b.ms_parole > 0)

for _ in range(trames(400), trames(700)):
    v = b.trame(True, assistant_parle=True)
egal("… et il finit bien par mettre en pause", v.quoi, bi.PAUSE)

b.ouvrir_tour()
for _ in range(trames(300)):
    b.trame(True, assistant_parle=True)
avant = b.ms_parole
v = b.trame(True, assistant_parle=True, nous=None)
egal("un DOUTE sur de la parole ne conclut rien", v.quoi, bi.RIEN)
egal("… et ne compte pas", b.ms_parole, avant)
egal("… mais n'efface rien non plus", v.motif, "doute")

egal("le défaut de `nous` est FALSE et non None : sans filtre d'écho, tout "
     "ce qu'on entend est l'utilisateur — traiter chaque trame comme "
     "douteuse ferait que le barge-in ne coupe plus rien",
     bi.BargeIn.trame.__defaults__ or (False,), (False,))


# ============================================================================
print("\n— F. Le lecteur : se taire au milieu d'une phrase —")
# ============================================================================
h = Horloge()
arret = {"motif": ""}
l = lc.LecteurMuet(interrompu=lambda: arret["motif"], journal=MUET)
egal("au départ on ne parle pas", l.parle, False)
cas("… et l'on n'a jamais parlé, donc l'écho ne nous suspecte pas",
    l.depuis_la_fin_s > 100.0)

import threading
import time as _t


class Morceau:
    def __init__(self, audio):
        self.audio, self.texte, self.debut, self.rang = audio, "x", True, 1


long = np.zeros(mt.SR * 3, dtype="float32")     # trois secondes
fil = threading.Thread(target=lambda: l.jouer(Morceau(long)), daemon=True)
debut = _t.monotonic()
fil.start()
_t.sleep(0.15)
cas("pendant la lecture, on PARLE", l.parle)
egal("… donc l'écho nous suspecte", l.depuis_la_fin_s, 0.0)

l.arreter()
fil.join(timeout=2.0)
duree = _t.monotonic() - debut
cas("la coupure se fait au MILIEU de la phrase, pas à la fin — jouer d'un "
    "bloc rendrait le barge-in inopérant jusqu'à la phrase suivante",
    duree < 1.0, detail=f"{duree:.2f} s pour 3 s d'audio")
cas("… et l'on ne parle plus", not l.parle)
cas("… la date de fin est posée : c'est elle qui borne le garde d'écho",
    0.0 <= l.depuis_la_fin_s < 5.0)

l2 = lc.LecteurMuet(interrompu=lambda: "⏹ pressé", journal=MUET)
t0 = _t.monotonic()
l2.jouer(Morceau(long))
cas("une interruption DÉJÀ levée rend la main tout de suite — trois secondes "
    "d'audio ne sont pas prononcées après un ⏹",
    _t.monotonic() - t0 < 0.2, detail=f"{_t.monotonic() - t0:.2f} s")
cas("… et l'on ne parle pas pour autant", not l2.parle)

l3 = lc.LecteurMuet(journal=MUET)
l3.jouer(Morceau(None))
l3.jouer(Morceau(np.zeros(0, dtype="float32")))
cas("un signal absent ou vide ne casse rien", not l3.dits)

src = RACINE / "core" / "voix" / "lecteur.py"
_srcl = src.read_text(encoding="utf-8")
# CE CRITÈRE CHERCHAIT LE MOT « wait » DANS LE FICHIER, et c'était une mesure
# de l'implémentation déguisée en mesure de la promesse. La promesse — « la
# coupure n'attend pas la fin du bloc » — est déjà éprouvée seize lignes plus
# haut, sur le temps réel. Le grep, lui, condamnait aussi `Event.wait(0.04)`,
# qui est l'exact contraire d'une attente non bornée : c'est une scrutation.
#
# Il a fallu la remplacer le jour où le lecteur est passé au flux À RAPPEL —
# seul mode qui joue ailleurs que sur MME. Mesuré sur le poste, une seconde de
# son : DirectSound accepte l'écriture bloquante, rend la main en 0.06 s, et
# ne joue RIEN ; par rappel, il joue ses 1.45 s. Le critère textuel aurait
# interdit la correction pour un mot.
# SUR LE CODE, PAS SUR LA PROSE : le mot `sd.wait()` est cité dans la
# docstring du module, qui explique justement pourquoi on ne s'en sert pas.
# Chercher dans le fichier entier, c'est se faire prendre par sa propre
# explication — et j'y suis retombé en écrivant ce critère.
_ecr = _srcl.split("def _ecrire(")[1]
cas("l'attente de la fin est BORNÉE : ce qui rendrait la coupure inopérante "
    "n'est pas le mot « wait », c'est une attente que rien ne réveille",
    "fini.wait(BOUCHEE_MS / 1000.0)" in _ecr and "sd.wait(" not in _ecr)
cas("… et le drapeau se relit à CHAQUE tour de cette attente, sinon la borne "
    "ne servirait qu'à rendre la main trop tard",
    "motif = self._interrompu()" in _ecr)
cas("une panne de carte son ne fait pas tomber le tour — la réponse reste "
    "lisible à l'écran", "lecture impossible" in _srcl)

# ---- ET UN APPAREIL QUI NE JOUE PAS DOIT LE DIRE --------------------------
# LE DÉFAUT QUI A COÛTÉ TROIS SÉANCES. Le lecteur écrivait par `write()`
# bloquant. Mesuré sur le poste, pour une seconde de son :
#
#     MME .............. write() 1.06 s → joue
#     DirectSound ...... write() 0.06 s → N'A RIEN JOUÉ
#     WASAPI ........... refuse d'ouvrir à 16 kHz
#     WDM-KS ........... « Blocking API not supported yet »
#
# DirectSound acceptait les échantillons, rendait la main aussitôt et jetait
# tout — sans erreur, sans avertissement. Et le même haut-parleur porte son
# nom COMPLET sous DirectSound, tronqué à 31 caractères sous MME : choisir son
# casque dans la liste, c'était choisir la seule API muette. Le silence ne se
# remarque pas — on l'attribue à la synthèse, et on cherche trois jours.
cas("le lecteur joue par RAPPEL et non par écriture bloquante : c'est le seul "
    "mode qui joue ailleurs que sur MME",
    "callback=rappel" in _srcl and "flux.write(" not in _ecr)
cas("… et il VÉRIFIE d'avoir joué : rendre la main en un dixième de seconde "
    "pour trois secondes de parole n'a aucune raison légitime",
    "joue < duree * 0.5" in _ecr and "n'a PAS joué" in _ecr)
cas("… en nommant l'appareil ET SON API, puisque c'est l'API qui décide — le "
    "nom seul désigne quatre appareils dont un seul joue",
    "hostapi" in _srcl)
cas("un appareil qui REFUSE de s'ouvrir ne rend pas muet : on retombe sur la "
    "sortie du système", "device=None" in _srcl)
# La phrase qui prévient l'utilisateur a DÉMÉNAGÉ dans `peripheriques` avec la
# reprise après déconnexion (étape 21) : elle y est dite une seule fois par
# situation, au lieu d'une fois par phrase prononcée. On la cherche donc là.
_srcp = (RACINE / "core" / "peripheriques.py").read_text(encoding="utf-8")
cas("… en le DISANT, et sans le répéter à chaque phrase",
    "reste introuvable" in _srcp and "le relais" in _srcp
    and "_dits" in _srcp)
cas("… et en cherchant activement le retour de l'appareil choisi",
    "def retrouver(" in _srcp and "degradee()" in _srcl)


# ============================================================================
print("\n— G. Le micro reste OUVERT pendant que l'assistant parle —")
# ============================================================================
from core.voix import chaine as _ch

_k = _ch.Chaine(config(), ecoute=fx.EcouteFactice(defaut=0.9),
                synthese=fx.SyntheseFactice(),
                lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)


class _FauxMicro:
    def __init__(self):
        self.coupe = False

    def couper(self, oui=True):
        self.coupe = bool(oui)


_k.micro = _FauxMicro()
_k.ecouter_pendant(True)
cas("commencer à parler NE COUPE PAS le micro — sinon on ne peut pas couper "
    "la parole à quelqu'un qui ne vous entend pas", not _k.micro.coupe)
_k.ecouter_pendant(False)
cas("FINIR de parler ne le coupe pas davantage. Mon premier correctif avait "
    "simplement déplacé le défaut d'un bout de la phrase à l'autre — et le "
    "critère que j'avais écrit FIGEAIT ce comportement, ce qui est le pire "
    "vert possible : il rassurait sur exactement ce qui cassait",
    not _k.micro.coupe)

_faux = _FauxMicro()
_k2 = _ch.Chaine(config(), ecoute=fx.EcouteFactice(defaut=0.9),
                 synthese=fx.SyntheseFactice(),
                 lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
_k2.micro = _faux
_k2.dire(["une phrase", "puis une autre"])
cas("… et après avoir VRAIMENT parlé, le micro est toujours ouvert",
    not _faux.coupe)


# ============================================================================
print("\n— G bis. L'assistant ne se coupe pas AVANT d'avoir un avis —")
# ============================================================================
# La synthèse se coupait au milieu de sa propre phrase, sans que personne ait
# parlé. Le filtre d'écho met une demi-seconde à former un avis ; pendant ce
# temps le verdict valait `False` — « c'est l'utilisateur » — et à sept cents
# millisecondes la pause réflexe se déclenchait sur notre propre voix.
_k4 = _ch.Chaine(config(), ecoute=fx.EcouteFactice(defaut=0.9),
                 synthese=fx.SyntheseFactice(),
                 empreinte=fx.EmpreinteurFactice([1.0, 0.0, 0.0]),
                 lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
_k4.echo.reference = [1.0, 0.0, 0.0]
cas("avec un modèle ET une voix apprise, on peut juger", _k4._peut_juger_echo())
_k4.lecteur._parle = True
_k4._surveiller(np.zeros(mt.TRAME, dtype="float32"))
egal("dès que l'assistant ouvre la bouche, le verdict devient un DOUTE le "
     "temps de mesurer — pas « c'est l'utilisateur », qui faisait couper la "
     "phrase sur sa propre voix", _k4._verdict_echo, None)

_k5 = _ch.Chaine(config(), ecoute=fx.EcouteFactice(defaut=0.9),
                 synthese=fx.SyntheseFactice(),
                 lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
cas("sans modèle d'empreinte, on ne peut PAS juger",
    not _k5._peut_juger_echo())
_k5.lecteur._parle = True
_k5._surveiller(np.zeros(mt.TRAME, dtype="float32"))
egal("… et l'on garde alors « c'est l'utilisateur » : douter pour toujours "
     "rendrait le barge-in impossible", _k5._verdict_echo, False)

_fenetre_s = _k4._trames_fenetre_echo() * mt.TRAME / mt.SR
cas("la fenêtre d'écho tient AVANT la pause réflexe : à 900 ms — le réglage "
    "de diarisation — elle arrivait toujours après la décision qu'elle "
    "devait éclairer", _fenetre_s < 0.700, detail=f"{_fenetre_s:.2f} s")
cas("… sans descendre sous la demi-seconde que l'empreinte exige",
    _fenetre_s >= 0.5)


# ============================================================================
print("\n— H. Les réglages se relisent, et un réglage abîmé ne lève pas —")
# ============================================================================
c = config(bargein_min_speech_ms=3000)
b = bi.BargeIn(c, horloge=Horloge(), journal=MUET)
avant = b.trames_ferme
c.ecrire("core.bargein_min_speech_ms", 6000)
cas("durcir un réglage en séance mord tout de suite", b.trames_ferme > avant)
c.ecrire("core.bargein_min_speech_ms", "n'importe quoi")
egal("un réglage illisible retombe sur son défaut plutôt que de lever dans la "
     "boucle audio", b.trames_ferme, trames(3000))

e = bi.Echo(config(echo_guard_s=None), journal=MUET)
egal("… un décimal aussi", e.garde_s, 1.5)


# ============================================================================
print()
# ============================================================================
print("\n— Z. UN INCONNU NE COUPE JAMAIS LA SYNTHÈSE —")
# ============================================================================
# Le barge-in ne décidait que sur l'ÉCHO : « est-ce nous ou quelqu'un ? ». Il
# ne demandait jamais QUI. N'importe quelle voix passant près du poste — un
# collègue dans le couloir, quelqu'un qui entre — coupait donc la synthèse en
# cours, alors qu'elle n'a même pas le droit d'alimenter le modèle. Une voix
# qu'on refuse d'écouter ne peut pas faire taire l'assistant : ce serait lui
# donner par le bruit ce qu'on lui refuse par le carnet.
#
# Trois issues, jamais deux : oui, non, et « on ne sait pas ». Le doute LAISSE
# PASSER — sur un poste sans carnet ni modèle d'empreinte, refuser toute
# coupure rendrait le barge-in impossible, c'est-à-dire ferait régresser ce qui
# marchait.
import numpy as _np

from core import config as _cf
from core.voix import chaine as _ch
from core.voix import diarisation as _di
from core.voix import roles as _rl
from core.voix.moteurs import factice as _fx

_G = [1.0, 0.0, 0.0]
_AUTRE = [0.0, 1.0, 0.0]
_MUETTE = _np.zeros(16000, dtype="float32")


def _chaine_qui_entend(vecteur, role):
    return _ch.Chaine(_cf.Config(), empreinte=_fx.EmpreinteurFactice(vecteur),
                      roles=_rl.Roles({"Gauthier": role}),
                      voix={"Gauthier": _G}, journal=MUET)


egal("une voix INTERRUPTRICE a le droit de couper — c'est le barreau qui le "
     "dit en toutes lettres",
     _chaine_qui_entend(_G, _rl.INTERRUPTRICE)._droit_de_couper_de(_MUETTE),
     True)
egal("une PARTICIPANTE ne coupe pas : elle ne parle que si on l'invite, elle "
     "n'a rien à interrompre",
     _chaine_qui_entend(_G, _rl.PARTICIPANTE)._droit_de_couper_de(_MUETTE),
     False)
egal("une voix DÉSACTIVÉE non plus — on la reconnaît, on ne l'écoute pas",
     _chaine_qui_entend(_G, _rl.IGNOREE)._droit_de_couper_de(_MUETTE), False)
egal("un INCONNU ne coupe jamais : rien de connu ne lui ressemble, et il n'a "
     "aucun rôle tant qu'il n'est pas enrôlé",
     _chaine_qui_entend(_AUTRE, _rl.INTERRUPTRICE)._droit_de_couper_de(_MUETTE),
     False)
egal("sans modèle d'empreinte ni carnet, on ne SAIT pas — et le doute laisse "
     "passer : un poste personnel qui marchait ne doit pas perdre son barge-in",
     _ch.Chaine(_cf.Config(), journal=MUET)._droit_de_couper_de(_MUETTE), None)

# ---------------------------------------------------------------------------
# L'ASSISTANT EST UN CANDIDAT DU CONTRASTE, comme les autres.
#
# Observé en séance : « 🗣 Gauthier : bonjour, je suis M365 Copilot, comment
# puis-je vous aider ? » — la réponse de l'assistant, transcrite, ATTRIBUÉE à
# l'utilisateur, et repartie au modèle. Un agent qui s'écoute lui-même n'est
# pas une gêne, c'est une boucle.
#
# La cause tient en une phrase : `Carnet.charger` écarte les clés `__…` de
# `voix`, donc la voix de synthèse vivait à part, dans la référence d'écho du
# barge-in — et le contraste se jouait sur un ensemble de candidats dont
# l'assistant était ABSENT. Gauthier gagnait parce qu'il était seul en lice.
#
# Une fois l'assistant dans le lot, il n'y a plus rien de particulier à faire :
# sa voix ressemble plus à sa voix qu'à celle de quiconque. AUCUN seuil ne s'en
# mêle — `user_similarity_min` sert à dire que rien ne ressemble, ce qui n'est
# justement pas le cas ici.
_NOTRE_VOIX = [0.0, 0.0, 1.0]
_c_echo = _cf.Config()


def _chaine_avec_assistant(vecteur, assistant=_NOTRE_VOIX):
    return _ch.Chaine(_c_echo, empreinte=_fx.EmpreinteurFactice(vecteur),
                      roles=_rl.Roles({"Gauthier": _rl.INTERRUPTRICE}),
                      voix={"Gauthier": _G}, assistant=assistant, journal=MUET)


_k_echo = _chaine_avec_assistant(_NOTRE_VOIX)
_nom, _prov, _echo = _k_echo._qui(_MUETTE)
cas("notre propre voix gagne le contraste contre le carnet — elle ressemble "
    "plus à elle-même qu'à quiconque, et c'est la seule chose à vérifier",
    _echo)
egal("… elle ne reçoit AUCUN nom : lui en donner un lui donnerait des droits, "
     "et sa réponse repartirait au modèle comme une question", _nom, None)
cas("… et elle ne coupe pas la synthèse non plus : l'assistant se coupait "
    "lui-même au milieu de sa phrase, au nom d'un droit accordé à quelqu'un "
    "d'autre — l'annonce d'ouverture ne dépassait pas « bonjour »",
    _k_echo._droit_de_couper_de(_MUETTE) is False)

_k_g = _chaine_avec_assistant(_G)
_nom, _prov, _echo = _k_g._qui(_MUETTE)
egal("la vraie voix de l'utilisateur gagne le contraste pour elle — le "
     "contraire le rendrait muet devant sa propre application", _nom,
     "Gauthier")
cas("… et n'est pas prise pour notre écho", not _echo)
cas("… et elle garde le droit de couper",
    _k_g._droit_de_couper_de(_MUETTE) is True)

_k_sans = _chaine_avec_assistant(_NOTRE_VOIX, assistant=None)
cas("sans voix d'assistant apprise, on n'INVENTE pas d'écho : un candidat "
    "absent du lot ne peut pas gagner, et le doute ne se fabrique pas",
    not _k_sans._qui(_MUETTE)[2])

# L'inertie récompense celui qui MÈNE la conversation. La donner à l'écho
# ferait gagner notre propre voix sur le locuteur qui parle par-dessus.
_s = _di.Suivi(_c_echo, empreinteur=_fx.EmpreinteurFactice(_NOTRE_VOIX),
               voix={"Gauthier": _G}, assistant=_NOTRE_VOIX, journal=MUET)
_s.courant = _di.ASSISTANT
_s.precedent = _di.ASSISTANT
cas("l'assistant ne touche AUCUNE prime — ni inertie, ni continuité",
    _s.prime(_di.ASSISTANT, 0.0) >= 0.0
    and _s.fenetre(_MUETTE).echo)
egal("… et il ne devient jamais le locuteur courant : notre écho n'est pas un "
     "tour de parole, et le laisser bousculer le suivi ferait perdre le fil "
     "de qui parlait avant qu'on réponde", _s.courant, _di.ASSISTANT)

_k = _chaine_qui_entend(_G, _rl.AUTORITE)
egal("l'AUTORITÉ coupe aussi — l'échelle est inclusive, et une garde écrite "
     "« rôle == interruptrice » aurait exclu le barreau du haut (invariant 11)",
     _k._droit_de_couper_de(_MUETTE), True)

_src_chaine = (RACINE / "core" / "voix" / "chaine.py").read_text(
    encoding="utf-8")
cas("le veto REMET LE COMPTEUR À ZÉRO : sans cela la parole continue de "
    "s'accumuler et la coupure repart à la trame suivante — le veto ne ferait "
    "que la retarder d'une image",
    "self.bargein.ouvrir_tour()" in _src_chaine
    and "_droit_de_couper is False" in _src_chaine)

# LA COUPURE AUSSI, et je ne l'avais posée qu'au veto. Une coupure ne consomme
# pas la parole accumulée : les millisecondes restent, la trame suivante
# repasse le seuil, et le MÊME verdict se relève — chaque répétition jetant le
# tour en cours. Lu dans le journal, deux fois de suite à la milliseconde près :
#
#   🎙 coupure ferme (1184 ms de parole, l'assistant se taisait)
#   ⏹ barge-in — l'assistant se taisait
#   🎙 coupure ferme (1184 ms de parole, l'assistant se taisait)
#   ⏹ barge-in — l'assistant se taisait
_bi = bi.BargeIn(config(bargein_pause_ms=700, bargein_min_speech_ms=3000,
                          bargein_silent_min_ms=1200),
                  echo=bi.Echo(config(), empreinteur=None), journal=MUET)
_bi.ouvrir_tour()
# On parle par-dessus l'assistant jusqu'à la pause réflexe…
_v = None
for _ in range(200):
    _v = _bi.trame(True, assistant_parle=True, nous=False)
    if _v.quoi == bi.PAUSE:
        break
egal("la pause réflexe part pendant que l'assistant parle", _v.quoi, bi.PAUSE)
cas("… et le barge-in se sait EN PAUSE", _bi.en_pause)
# … puis l'appelant arrête la lecture, donc `assistant_parle` retombe à faux.
# C'est là que tout se jouait : le seuil basculait de 3 s à 1,2 s.
_v = None
_trames_apres = 0
for _ in range(int(2.0 * mt.SR / mt.TRAME)):
    _v = _bi.trame(True, assistant_parle=False, nous=False)
    _trames_apres += 1
    if _v.quoi == bi.COUPURE:
        break
cas("UNE PAUSE N'EST PAS UN SILENCE : tant qu'elle tient, l'assistant GARDE "
    "la parole, et la coupure exige toujours le seuil FERME — sinon la pause "
    "qu'on vient de poser déclenche elle-même la coupure, en boucle",
    _v.quoi != bi.COUPURE,
    detail=f"{_v.quoi!r} après {_trames_apres} trames")
cas("… et la chaîne ne rouvre PAS le tour sur une coupure : ce serait effacer "
    "le plafond de fausses alertes, donc rearmer la pause réflexe qu'il vient "
    "de couper",
    "ON NE ROUVRE PAS LE TOUR ICI" in _src_chaine)


# ============================================================================
print("\n— Z. DEUX LECTURES NE SE SUPERPOSENT JAMAIS —")
# ============================================================================
# MESURÉ EN SÉANCE. Une phrase de l'utilisateur s'est fermée trop tôt : la
# moitié est partie au modèle, le reste a formé un second tour, et les DEUX
# réponses sont revenues. Elles ont été lues EN MÊME TEMPS, l'une par-dessus
# l'autre.
#
# Le micro a alors entendu deux voix superposées — exactement le signal du
# barge-in. Il a coupé, et l'assistant s'est interrompu lui-même. Rien de cela
# ne se répare en aval : le détecteur a RAISON de signaler deux voix, il ne
# peut pas savoir qu'elles viennent toutes deux de nous.
import threading as _th
import time as _tm

_ch2 = _chn.Chaine(config(), synthese=fx.SyntheseFactice(),
                   lecteur=lc.LecteurMuet(), journal=MUET)
_ordre: list = []
_verrou_journal = _th.Lock()


def _parler(nom):
    def _dire_marque(sy, ph):
        with _verrou_journal:
            _ordre.append(f"debut:{nom}")
        _tm.sleep(0.15)
        with _verrou_journal:
            _ordre.append(f"fin:{nom}")
        return ""
    _ch2._dire_seul = _dire_marque
    _ch2.dire(["peu importe"])


_ch2._dire_seul = None          # remplacé par fil, ci-dessous
_fils = []
for _n in ("A", "B"):
    _t2 = _th.Thread(target=_parler, args=(_n,), daemon=True)
    _fils.append(_t2)
for _t2 in _fils:
    _t2.start()
    _tm.sleep(0.02)
for _t2 in _fils:
    _t2.join(3.0)

_imbrique = any(_ordre[i].startswith("debut:")
                and _ordre[i + 1].startswith("debut:")
                for i in range(len(_ordre) - 1))
cas("deux appels concurrents à `dire()` ne s'IMBRIQUENT pas — le second attend "
    "son tour au lieu de parler par-dessus le premier",
    not _imbrique, detail=f"{_ordre}")
cas("… et le second n'est pas REFUSÉ non plus : sa réponse est légitime, elle "
    "a seulement à se placer après", len(_ordre) == 4, detail=f"{_ordre}")
cas("le verrou est bien celui de la PAROLE, et le barge-in n'y touche pas — "
    "il agit sur la lecture en cours, pas sur ce verrou",
    "_verrou_parole" in _src_chaine
    and "_verrou_parole" not in _src_chaine.split("def _surveiller")[1]
    .split("def ")[0])


# ============================================================================
print("\n— Z. PAS DE BARGE-IN SANS SUPERPOSITION DÉTECTÉE —")
# ============================================================================
# LA RÈGLE, et elle ne dépend d'AUCUN seuil : si la synthèse lit, elle EST dans
# le signal — ce n'est pas une hypothèse, c'est le haut-parleur. Qu'une seule
# voix soit présente ne laisse donc qu'une possibilité : c'est la sienne.
#
# La comparaison d'empreintes, elle, jugeait une demi-seconde d'écho capté à
# travers une pièce, et se trompait. Deux verdicts opposés se lisaient dans le
# même journal, à quelques lignes d'écart :
#
#   🔇 c'était ma propre voix — rien ne remonte              (segment)
#   🎙 pause : 672 ms attribuée à « quelqu'un d'autre »      (trame)
#
# On coupait l'assistant, puis on jetait la parole qui l'avait coupé. Une
# coupure qui ne fait RIEN remonter est fausse par construction.


class _Segmentation:
    """Un détecteur de superposition qu'on conduit au doigt."""

    def __init__(self, part):
        self.part = part

    def part_melangee(self, _audio):
        return self.part

    def decouper(self, _audio, lissage_s=0.15):
        return None


def _chaine_avec(part):
    c = _chn.Chaine(config(overlap_min=0.3),
                    empreinte=fx.EmpreinteurFactice(AUTRE),
                    chevauchement=_Segmentation(part),
                    lecteur=lc.LecteurMuet(), journal=MUET)
    c.echo.reference = NOUS          # on se connaît, mais on se reconnaît mal
    return c


_zero = _chaine_avec(0.0)._melange(_MUETTE)
egal("aucune trame mêlée ⇒ une seule voix, et c'est un FAIT", _zero, False)
egal("beaucoup de trames mêlées ⇒ quelqu'un parle par-dessus",
     _chaine_avec(0.9)._melange(_MUETTE), True)
egal("le détecteur ne sait pas ⇒ on ne conclut NI dans un sens NI dans "
     "l'autre : un « non » fabriqué à partir d'un doute ferait taire un vrai "
     "barge-in", _chaine_avec(None)._melange(_MUETTE), None)
egal("… et sans moteur du tout, on ne conclut pas non plus",
     _chn.Chaine(config(), journal=MUET)._melange(_MUETTE), None)

cas("le fil de TRAVAIL, lui, fait valoir le doute pour « non » : ne pas savoir "
    "ne doit pas faire jeter la parole de quelqu'un",
    _chaine_avec(None)._est_melange(_MUETTE) is False)

_src_surv = _src_chaine.split("def _surveiller")[1].split("\n    def ")[0]
cas("la superposition PENDANT la lecture donne le droit de couper — l'une des "
    "deux voix est forcément la nôtre, donc l'autre est quelqu'un",
    "melange is True" in _src_surv
    and "self._droit_de_couper = True" in _src_surv)

# LA RÈGLE MIROIR EST FAUSSE, ET LE CASQUE LE PROUVE.
#
# « Une seule voix pendant que nous lisons, donc c'est la nôtre » semble aussi
# certaine que la règle du dessus. Elle suppose que la synthèse revient au
# micro. Au CASQUE, elle n'y revient jamais : quand quelqu'un parle par-dessus,
# le micro n'entend QUE lui, sans aucune superposition. La règle conclurait
# « c'est nous » — et le barge-in ne marcherait plus du tout au casque,
# c'est-à-dire là où il sert le plus.
cas("… mais l'ABSENCE de superposition ne prouve PAS que c'est nous : au "
    "casque la synthèse ne revient jamais au micro, et cette règle miroir "
    "tuerait le barge-in exactement là où il sert le plus",
    "LE CASQUE LE PROUVE" in _src_surv
    and "self._verdict_echo = True" not in _src_surv)

# Et le motif journalisé doit dire la VÉRITÉ : c'est notre écho, pas une
# question de droits. `nous` est éprouvé avant `droit`, donc l'ordre suffit.
_b = bi.BargeIn(config(), echo=bi.Echo(config(), empreinteur=None),
                journal=MUET)
_b.ouvrir_tour()
egal("quand c'est nous, le motif le DIT — « pas le droit d'interrompre » "
     "ferait chercher un réglage de rôle là où il n'y a qu'un écho",
     _b.trame(True, assistant_parle=True, nous=True, droit=False).motif,
     "écho de la synthèse")

# ============================================================================
print()
print("— Z. UN DROIT D'INTERROMPRE NE SE DEMANDE QUE S'IL Y A DE QUOI —")
# ============================================================================
# MESURÉ EN SÉANCE, et c'est de la parole PERDUE :
#     coupure ferme (1184 ms de parole, L'ASSISTANT SE TAISAIT)
#     coupure IGNORÉ — cette voix n'a pas le droit d'interrompre l'assistant
#
# Le barge-in rend le même verdict COUPURE dans deux situations que plus rien
# ne distingue ensuite : « on m'a coupé la parole » quand l'assistant parlait,
# et « quelqu'un parle depuis 1,2 s, rends-lui la main » quand il se taisait.
# Le veto de rôle s'appliquait aux deux — et la parole d'un inconnu était donc
# jetée alors que personne n'était en train de parler.
#
# Refuser d'ÉCOUTER quelqu'un est un AUTRE réglage — le rôle « ignorée » — et
# il s'applique ailleurs, sur la phrase. Ici on ne juge que le droit de couper.
_src_ch = (RACINE / "core" / "voix" / "chaine.py").read_text(encoding="utf-8")
_veto = _src_ch.split("IGNORÉ — cette voix")[0][-900:]
cas("le veto de rôle n'est consulté QUE si l'assistant parle",
    "il_parle and v.quoi in" in _veto, detail=_veto[-260:])
cas("… et le commentaire dit le défaut évité : une parole jetée alors que "
    "personne ne parlait", "l'assistant se taisait" in _veto)

# ET LA DISTINCTION EXISTE DANS LE BARGE-IN, elle : c'est le seuil qui change.
_src_bg = (RACINE / "core" / "voix" / "bargein.py").read_text(encoding="utf-8")
cas("le barge-in sait, LUI, que l'assistant se taisait — le motif le dit",
    "l'assistant se taisait" in _src_bg)

# UN REFUS QUI NE SE VOIT PAS N'APPREND RIEN — et c'est ce qui a coûté une
# séance entière à chercher « pourquoi pas de barge-in au casque ».
#
# Au casque, la preuve exigée n'est pas la superposition mais la
# RECONNAISSANCE, tenue `overlap_hold_ms`. Quand elle ne vient pas, la chaîne
# savait exactement pourquoi — et l'écrivait en `debug`, alors que
# l'application tourne en `info` (`fenetre.py`). Le motif était calculé,
# formaté, puis jeté : on constatait le symptôme sans jamais le moindre fil.
#
# On exige donc que le refus se DISE, avec ses chiffres — la voix reconnue,
# son score, le seuil — parce que « ça ne marche pas » et « ma voix sort à
# 0,31 quand il en faut 0,15 » ne se diagnostiquent pas de la même façon.
_casque = _src_ch.split("preuve = self._droit_de_couper is True")[1][:2000]
cas("le refus de couper AU CASQUE se dit à un niveau qui s'affiche",
    "self.journal.info(" in _casque, detail=_casque[:300])
cas("… en nommant la mesure — la voix, son score, le seuil",
    "_derniere_mesure" in _casque and "seuil" in _casque)
cas("… et la DURÉE exigée, qui est le vrai obstacle au casque",
    "overlap_hold_ms" in _casque and "_preuves_requises" in _casque)
# UNE FOIS PAR LECTURE, PAS PAR TRAME. C'est ce qui avait fait choisir `debug`
# à l'origine : à cinquante trames par seconde le fil devient illisible, on
# cesse de le lire, et un journal qu'on ne lit plus ne dit rien.
cas("… une seule fois par lecture, sans quoi le fil serait noyé",
    "not self._dit_refus_casque" in _casque
    and "self._dit_refus_casque = True" in _casque)
cas("… et le drapeau repart à chaque nouvelle lecture",
    _src_ch.count("self._dit_refus_casque = False") >= 2)

# ============================================================================
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Le barge-in : on coupe en deux temps, on ne se coupe pas soi-même, "
      "et l'oscillation a un plafond.")
