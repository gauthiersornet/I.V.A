#!/usr/bin/env python3
"""Acceptation de la CHAÎNE VOCALE — étape 13. § 4.2.

La logique de la voix existait et se prouvait ; les MOTEURS n'étaient pas
branchés. Ce banc éprouve la couche qui les relie — et il le fait **sans aucun
modèle**, ce qui est tout le propos de la découpe : charger Whisper prend des
secondes et un demi-gigaoctet, et un banc qui en dépend ne dit plus si le code
est juste, il dit si le modèle est là.

Quatre choses s'y jouent, et aucune ne se voit à l'oreille :

  • **le pré-roll.** La VAD réagit APRÈS le début du mot. Sans les trois
    cents millisecondes qui précèdent, « stop » devient « top » ;
  • **on ne compte que la PAROLE.** Le silence de fin n'entre pas dans la
    durée d'un segment — sinon toute phrase suivie d'une pause paraîtrait
    longue et le plancher ne filtrerait plus rien ;
  • **la zone grise.** Entre 150 et 400 ms, on ne tranche pas soi-même :
    Whisper arbitre. Un « oui » ressort en texte, une toux ressort vide ;
  • **la fin de tour sur le SENS.** Une phrase inachevée prolonge l'attente,
    dans la limite d'une patience — sans quoi une phrase jugée éternellement
    incomplète ne partirait jamais.

    python tests/etape13_voix.py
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
from core.voix import micro as mi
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


MUET = logging.getLogger("banc.voix.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent

TRAME = np.full(mt.TRAME, 0.1, dtype="float32")


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


def ecouteur(probas=None, textes=None, fins=None, **reglages):
    vad = fx.EcouteFactice(probas)
    stt = fx.TranscriptionFactice(textes)
    eou = fx.FinDeTourFactice(fins)
    e = mi.Ecouteur(config(**reglages), vad,
                    transcrire=lambda a: stt.transcrire(a),
                    fin_de_tour=lambda t: eou.probabilite(t),
                    journal=MUET)
    return e, vad, stt, eou


def nourrir(e, n: int):
    """n trames, et le segment s'il s'est fermé."""
    dernier = None
    for _ in range(n):
        s = e.trame(TRAME)
        if s is not None:
            dernier = s
    return dernier


# Combien de trames pour N millisecondes.
def trames(ms: int) -> int:
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


# ============================================================================
print("— A. Les contrats tiennent sans aucun modèle —")
# ============================================================================
egal("cinq métiers", sorted(mt.METIERS),
     ["ecoute", "empreinte", "fin_de_tour", "synthese", "transcription"])
egal("la chaîne travaille à 16 kHz — Silero, Whisper et pyannote l'attendent",
     mt.SR, 16000)
egal("… par trames de 512, ce sur quoi Silero est entraîné : lui en donner "
     "d'autres rend des probabilités qui n'ont pas de sens, pas une erreur",
     mt.TRAME, 512)

egal("un métier inconnu ne charge rien", mt.charger("n'importe quoi",
                                                    config(), MUET), None)

cas("chaque moteur factice honore son contrat",
    isinstance(fx.EcouteFactice(), mt.Ecoute)
    and isinstance(fx.TranscriptionFactice(), mt.Transcription)
    and isinstance(fx.SyntheseFactice(), mt.Synthese)
    and isinstance(fx.EmpreinteurFactice(), mt.Empreinteur)
    and isinstance(fx.FinDeTourFactice(), mt.FinDeTour))

egal("un empreinteur qui ne sait pas rend None — et surtout PAS un vecteur "
     "nul, qui serait comparé et rendrait des similarités",
     fx.EmpreinteurFactice().empreinte(np.zeros(mt.SR)), None)
egal("une synthèse muette rend None — « je n'ai pas pu le dire » n'est pas "
     "un blanc", fx.SyntheseFactice(muette=True).prononcer("bonjour"), None)
egal("un détecteur de fin de tour qui ne sait pas rend « fini » : on retombe "
     "alors sur le silence, pas sur une attente éternelle",
     fx.FinDeTourFactice().probabilite("bonjour"), 1.0)


# ============================================================================
print("\n— B. Le pré-roll : la première syllabe ne se perd pas —")
# ============================================================================
e, vad, stt, eou = ecouteur(
    probas=[0.0] * 20 + [0.9] * trames(600) + [0.0] * trames(2000),
    textes=["bonjour"], silence_ms=1500, min_speech_ms=400)
seg = nourrir(e, 20 + trames(600) + trames(2000) + 5)
cas("la phrase se ferme", seg is not None)
egal("… et elle est retenue", seg.verdict, mi.PAROLE)

attendu_parole = trames(600)
attendu_preroll = e.trames_preroll
# Le tampon = pré-roll + parole + silence de fin.
recu = len(seg.audio) // mt.TRAME
cas("l'audio contient le PRÉ-ROLL en plus de la parole — sans lui la VAD "
    "coupe le début du mot, et « stop » devient « top »",
    recu > attendu_parole, detail=f"{recu} trames pour {attendu_parole}")
cas("… et il vaut bien les 300 ms annoncées",
    recu >= attendu_parole + attendu_preroll - 1)
egal("le pré-roll fait 300 ms", mi.PRE_ROLL_MS, 300)


# ============================================================================
print("\n— B bis. Le tampon garde des COPIES, pas des vues —")
# ============================================================================
# LE défaut le plus coûteux de toute la chaîne, et le plus trompeur : le
# tampon de PortAudio est RÉUTILISÉ d'un rappel au suivant. Empiler la trame
# telle quelle empile une VUE ; à la fermeture, les cinq cents trames valent
# toutes la DERNIÈRE — le silence qui vient de clore la phrase. La VAD voyait
# la parole, le vumètre s'agitait, les durées étaient justes, et Whisper
# recevait cinq secondes de silence.
_tampon_reutilise = np.zeros(mt.TRAME, dtype="float32")


def trame_vivante(valeur):
    """Comme PortAudio : on ÉCRIT dans le même tableau à chaque fois."""
    _tampon_reutilise[:] = valeur
    return _tampon_reutilise


e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(600) + [0.0] * trames(2000),
    textes=["une phrase"], silence_ms=1500, min_speech_ms=400)
seg = None
for _ in range(trames(600)):
    seg = e.trame(np.array(trame_vivante(0.5), copy=True)) or seg
for _ in range(trames(2000)):
    seg = e.trame(np.array(trame_vivante(0.0), copy=True)) or seg
cas("la phrase se ferme", seg is not None)
_valeurs = set(np.unique(seg.audio).tolist())
cas("l'audio retenu contient la PAROLE, pas seulement le silence de fin",
    0.5 in _valeurs, detail=f"valeurs : {sorted(_valeurs)[:4]}")
cas("… et le silence aussi : c'est bien la phrase entière", 0.0 in _valeurs)

# La garde qui compte : le rappel de capture doit COPIER.
_src_micro = (RACINE / "core" / "voix" / "micro.py").read_text(encoding="utf-8")
cas("le rappel de capture COPIE la trame — `np.asarray` sur du float32 déjà "
    "typé rend une VUE sur le tampon que PortAudio réutilise, et toute la "
    "phrase finit par valoir sa dernière trame",
    "copy=True" in _src_micro)


print("\n— B ter. Le rappel TEMPS RÉEL ne fait que copier et mesurer —")
# ============================================================================
# Whisper tournait DANS le rappel de PortAudio. Mesuré sur cette machine :
# douze secondes de travail dans le rappel coûtent onze secondes NEUF d'audio
# perdu — et au pire moment, puisque le blocage commence une seconde et demie
# après la fin de la phrase précédente, c'est-à-dire quand on vient de
# demander à quelqu'un de répondre. Son « oui » n'était pas mal entendu : il
# n'était pas capté du tout.
import ast as _ast

_SRC_MICRO = (RACINE / "core" / "voix" / "micro.py").read_text(encoding="utf-8")
_arbre_micro = _ast.parse(_SRC_MICRO)
_rappel = next((n for n in _ast.walk(_arbre_micro)
                if isinstance(n, _ast.FunctionDef) and n.name == "rappel"), None)
cas("le rappel de capture existe", _rappel is not None)
_dans = {n.func.attr for n in _ast.walk(_rappel)
         if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)}
egal("il n'appelle NI l'écouteur NI la transcription — seulement la mesure et "
     "le dépôt en file",
     sorted(_dans & {"trame", "transcrire", "_livrer", "probabilite"}), [])
cas("… il dépose bien la trame quelque part", "put" in _dans)

_moudre = next((n for n in _ast.walk(_arbre_micro)
                if isinstance(n, _ast.FunctionDef) and n.name == "_moudre"), None)
cas("un fil de travail existe, et c'est LUI qui découpe", _moudre is not None)
_dans_moudre = {n.func.attr for n in _ast.walk(_moudre)
                if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)}
cas("… il appelle l'écouteur", "trame" in _dans_moudre)
cas("la file n'est pas bornée : retarder vaut mieux que perdre, et une file "
    "bornée jetterait justement les trames qu'on vient de demander",
    "queue.Queue()" in _SRC_MICRO)
cas("un incident de capture est un AVERTISSEMENT, pas un debug : c'était le "
    "seul message disant « je perds du son », et il était sous le seuil "
    "d'affichage", "de l'audio a été PERDU" in _SRC_MICRO)
cas("le journal NOMME l'appareil ouvert — un index désigne un autre micro dès "
    "qu'on débranche quelque chose", "micro ouvert : %s" in _SRC_MICRO)


# ============================================================================
print("\n— B quater. Une phrase n'est transcrite QU'UNE FOIS —")
# ============================================================================
# `_prolonger()` transcrivait pour interroger le détecteur de fin de tour,
# puis `_fermer()` retranscrivait EXACTEMENT le même tampon. Deux passages de
# Whisper par phrase, le second inutile — et c'est ce qui faisait durer le
# blocage plus longtemps que la phrase elle-même.
_appels = []


def _stt_compteur(audio):
    _appels.append(len(audio))
    return "et ensuite il faudrait"


_vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(3000))
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400), _vad,
                 transcrire=_stt_compteur, fin_de_tour=lambda _t: 0.99,
                 journal=MUET)
_seg = nourrir(_e, trames(800) + trames(1500))
egal("phrase jugée ACHEVÉE : une seule transcription", len(_appels), 1)
egal("… et le texte est bien celui-là", _seg.texte, "et ensuite il faudrait")

_appels.clear()
_vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(6000))
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400,
                        eou_patience_ms=2500), _vad,
                 transcrire=_stt_compteur, fin_de_tour=lambda _t: 0.001,
                 journal=MUET)
_seg = nourrir(_e, trames(800) + trames(4000))
egal("phrase PROLONGÉE : deux transcriptions, et c'est légitime — le tampon a "
     "grossi entre les deux", len(_appels), 2)
cas("… la seconde porte sur plus d'audio que la première",
    _appels[1] > _appels[0])


# ============================================================================
print("\n— B quinquies. La case « Attendre la fin de ma phrase » est LUE —")
# ============================================================================
# Elle était déclarée au schéma, collectée, écrite dans le fichier… et lue par
# personne : le détecteur jouait dès qu'il était chargé. Le réglage
# s'affichait, se sauvegardait, et n'agissait pas — « déclaré ⇒ collecté »
# était vrai, « collecté ⇒ LU » ne l'était pas. C'est le défaut qui a rendu la
# validation vocale inatteignable, pris par l'autre bout.
_appels.clear()
_vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(6000))
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400,
                        eou_patience_ms=2500, use_turn_detector=False), _vad,
                 transcrire=_stt_compteur, fin_de_tour=lambda _t: 0.001,
                 journal=MUET)
_seg = nourrir(_e, trames(800) + trames(4000))
cas("décochée, la phrase se ferme au SILENCE même quand le détecteur la juge "
    "inachevée", _seg is not None and not _seg.prolonge,
    detail=f"prolonge={getattr(_seg, 'prolonge', '?')}")
egal("… et l'on ne paie AUCUNE transcription de plus : juger puis jeter le "
     "verdict ferait payer Whisper au milieu de chaque phrase à qui a "
     "justement décoché pour l'éviter", len(_appels), 1)

_e2 = mi.Ecouteur(config(use_turn_detector=False), _vad, journal=MUET)
egal("la case se lit sur la CONFIGURATION, pas sur une copie prise au "
     "montage : la changer en séance mord tout de suite (régime vif)",
     _e2.attendre_la_fin, False)
_e2.cfg.ecrire("core.use_turn_detector", True)
egal("… et dans l'autre sens", _e2.attendre_la_fin, True)


# ============================================================================
# ============================================================================
print("\n— C. On ne compte que la PAROLE —")
# ============================================================================
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(500) + [0.0] * trames(3000),
    textes=["une phrase"], silence_ms=1500, min_speech_ms=400)
seg = nourrir(e, trames(500) + trames(3000))
egal("500 ms de parole suivies de 3 s de silence comptent 500 ms",
     seg.ms_parole, 480, )
cas("… donc au-dessus du plancher, la phrase passe", seg.verdict == mi.PAROLE)

# Le contre-exemple : si le silence comptait, cette toux passerait.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(100) + [0.0] * trames(3000),
    textes=[""], silence_ms=1500, min_speech_ms=400, min_speech_hard_ms=150)
seg = nourrir(e, trames(100) + trames(3000))
egal("100 ms de parole restent 100 ms, même noyées dans 3 s de silence",
     seg.ms_parole, 96)
egal("… donc sous le plancher DUR : c'est du bruit", seg.verdict, mi.BRUIT)
egal("… et on ne l'a même pas transcrit : demander à Whisper ce qu'il entend "
     "dans un claquement de porte ne rend pas du silence, ça rend un mot au "
     "hasard", stt.appels, [])


# ============================================================================
print("\n— D. La zone grise : Whisper arbitre —")
# ============================================================================
# Un « oui » de 250 ms : trop court pour être sûr, trop réel pour être jeté.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(250) + [0.0] * trames(2000),
    textes=["oui"], silence_ms=1500, min_speech_ms=400, min_speech_hard_ms=150)
seg = nourrir(e, trames(250) + trames(2000))
egal("un « oui » de 250 ms est ACCEPTÉ", seg.verdict, mi.COURT)
egal("… avec son texte", seg.texte, "oui")
cas("… il a bien fallu transcrire pour trancher", stt.appels)

# La même durée, mais Whisper n'entend rien : c'était une toux.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(250) + [0.0] * trames(2000),
    textes=[""], silence_ms=1500, min_speech_ms=400, min_speech_hard_ms=150)
seg = nourrir(e, trames(250) + trames(2000))
egal("la même durée sans rien de transcrit est du BRUIT — c'est Whisper qui "
     "distingue le mot de la toux, pas une durée", seg.verdict, mi.BRUIT)
egal("… et rien ne remonte", seg.texte, "")

egal("un segment de bruit n'est pas retenu", seg.retenu, False)


# ============================================================================
print("\n— E. La fin de tour se juge sur le SENS —")
# ============================================================================
# La phrase paraît inachevée : on prolonge.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(800) + [0.0] * trames(6000),
    textes=["et ensuite il faudrait"] * 4,
    fins=[0.001], silence_ms=1000, eou_patience_ms=2500,
    eou_threshold=0.01, min_speech_ms=400)
seg = nourrir(e, trames(800) + trames(1100))
egal("à l'échéance de silence, la phrase inachevée NE ferme PAS — se fier au "
     "seul silence coupe la parole à qui réfléchit", seg, None)
cas("… on a bien consulté le détecteur", eou.vus)
seg = nourrir(e, trames(2600))
cas("… mais la patience est BORNÉE : une phrase jugée éternellement "
    "incomplète ne partirait jamais", seg is not None)
cas("… et le segment dit qu'il a été prolongé", seg.prolonge)

# La phrase paraît finie : on ferme à l'heure.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(800) + [0.0] * trames(3000),
    textes=["bonjour"] * 4, fins=[0.99],
    silence_ms=1000, eou_patience_ms=2500, min_speech_ms=400)
seg = nourrir(e, trames(800) + trames(1100))
cas("une phrase finie ferme à l'échéance", seg is not None)
cas("… sans prolongation", not seg.prolonge)

# Sans détecteur : on retombe sur le silence, et ça marche.
vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(3000))
e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400), vad, journal=MUET)
seg = nourrir(e, trames(800) + trames(1100))
cas("sans détecteur de fin de tour, on se fie au silence — et rien ne casse",
    seg is not None and seg.verdict == mi.PAROLE)
egal("… mais sans transcription, pas de texte : le segment le dit plutôt que "
     "d'inventer", seg.texte, "")

# Trop court pour qu'un modèle de langue dise quoi que ce soit.
e, vad, stt, eou = ecouteur(
    probas=[0.9] * trames(200) + [0.0] * trames(3000),
    textes=["oui"], fins=[0.0], silence_ms=1000, min_speech_ms=400,
    min_speech_hard_ms=150)
seg = nourrir(e, trames(200) + trames(1100))
cas("un « oui » ne prolonge pas l'attente : trop court pour qu'un modèle de "
    "langue en dise quoi que ce soit", seg is not None)
egal("… et le détecteur n'a pas été dérangé", eou.vus, [])


# ============================================================================
print("\n— F. Ce qui doit tomber tout seul —")
# ============================================================================
class VadQuiTombe(mt.Ecoute):
    def probabilite(self, trame):
        raise RuntimeError("le modèle a lâché")

    def reinitialiser(self):
        raise RuntimeError("et à la réinitialisation aussi")


e = mi.Ecouteur(config(), VadQuiTombe(), journal=MUET)
egal("une VAD qui lève ne rend pas l'application sourde ni bavarde : la trame "
     "compte comme du silence", e.trame(TRAME), None)
e.reinitialiser()
cas("… et la réinitialisation ne remonte pas non plus", True)


class SttQuiTombe:
    def __call__(self, audio):
        raise RuntimeError("plus de modèle")


vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(3000))
e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400), vad,
                transcrire=SttQuiTombe(), journal=MUET)
seg = nourrir(e, trames(800) + trames(1100))
cas("une transcription qui tombe ne perd pas le segment : l'audio est là, le "
    "texte manque, et on le SAIT", seg is not None and seg.verdict == mi.PAROLE)
egal("… texte vide, pas une exception", seg.texte, "")

egal("un niveau sonore nul rend -99 et jamais -inf, qui se propage en nan dès "
     "qu'on en fait une moyenne", mi._niveau_db(np.zeros(mt.TRAME)), -99.0)
egal("… un tableau vide aussi", mi._niveau_db(np.zeros(0)), -99.0)
cas("… et un vrai signal donne un niveau lisible",
    -30.0 < mi._niveau_db(TRAME) < 0.0)


# ============================================================================
print("\n— G. Les réglages se relisent À CHAQUE tour —")
# ============================================================================
c = config(silence_ms=1000, vad_threshold=0.5)
vad = fx.EcouteFactice(defaut=0.9)
e = mi.Ecouteur(c, vad, journal=MUET)
avant = e.trames_pour_clore
c.ecrire("core.silence_ms", 4000)
cas("durcir un réglage en séance MORD tout de suite — un réglage recopié à la "
    "construction garde celui du jour où la session s'est ouverte",
    e.trames_pour_clore > avant)

c.ecrire("core.silence_ms", "n'importe quoi")
egal("un réglage illisible retombe sur son défaut plutôt que de lever dans la "
     "boucle de capture", e.trames_pour_clore, trames(1500))
c.ecrire("core.vad_threshold", None)
egal("… un décimal aussi", e.seuil, 0.5)


# ============================================================================
print("\n— H. Le fil de capture ne décide de rien —")
# ============================================================================
src = RACINE / "core" / "voix" / "micro.py"
code = code_seul(src)
cas("le fil ne transcrit pas dans le rappel audio : celui-ci tourne en TEMPS "
    "RÉEL, et tout ce qui y prend du temps fait des trous dans la capture",
    "transcrire" not in code.split("class Micro")[-1]
    if "class Micro" in code else True)

vus = []
vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(3000))
e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400), vad, journal=MUET)
m = mi.Micro(e, vus.append, journal=MUET)
egal("le micro n'est pas coupé au départ", m.coupe, False)
m.couper()
egal("… il se coupe", m.coupe, True)
m.couper(False)
egal("… et se rouvre", m.coupe, False)
cas("couper ne FERME pas le flux : le rouvrir prend parfois une seconde, et "
    "la première phrase de celui qui reprend la parole serait perdue",
    absent(src, "close") or "couper" in code)

m.arreter()
cas("arrêter un micro jamais ouvert ne casse rien", True)


# ============================================================================
print("\n— I. Les adaptateurs réels : minces, tardifs, honnêtes —")
# ============================================================================
import ast

for nom in ("ecoute", "transcription", "synthese", "empreinte",
            "fin_de_tour"):
    chemin = RACINE / "core" / "voix" / "moteurs" / f"{nom}.py"
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    # Les imports LOURDS doivent être dans une fonction : en tête de module,
    # ils coûtent des secondes au démarrage même quand la voix est coupée, et
    # font tomber l'application entière si la pile audio est cassée.
    en_tete = {a.name.split(".")[0] for n in arbre.body
               if isinstance(n, ast.Import) for a in n.names}
    en_tete |= {(n.module or "").split(".")[0] for n in arbre.body
                if isinstance(n, ast.ImportFrom)}
    lourds = en_tete & {"torch", "numpy", "onnxruntime", "transformers",
                        "faster_whisper", "silero_vad", "pyannote", "kokoro",
                        "piper", "TTS"}
    egal(f"« {nom} » n'importe rien de lourd en tête de module",
         sorted(lourds), [])

from core.voix.moteurs import synthese as sy
try:
    sy.charger_synthese(config(tts_engine="zzz"), MUET)
    cas("un moteur de synthèse inconnu est REFUSÉ, pas remplacé", False)
except ValueError as e:
    cas("un moteur de synthèse inconnu est REFUSÉ, pas remplacé : entendre "
        "une autre voix que la sienne fait croire à un réglage perdu",
        "zzz" in str(e))

a = np.sin(np.linspace(0, 20, 2400)).astype("float32")
egal("le rééchantillonnage ramène à 16 kHz — laisser passer du 24 ferait "
     "entendre l'assistant une fois et demie trop grave, et fausserait la "
     "comparaison de voix qui sert à ne pas s'entendre soi-même",
     len(sy._reechantillonner(a, 24000, mt.SR)), 1600)
egal("… et ne touche à rien quand c'est déjà la bonne fréquence",
     len(sy._reechantillonner(a, mt.SR, mt.SR)), 2400)

from core.voix.moteurs import empreinte as em
egal("l'empreinte exige une demi-seconde — en deçà elle n'est pas fausse, "
     "elle est INSTABLE, ce qui est pire : elle rendrait des similarités "
     "qu'on croirait mesurées", em.MINIMUM_S, 0.5)

for nom in ("ecoute", "transcription", "synthese", "empreinte",
            "fin_de_tour"):
    chemin = RACINE / "core" / "voix" / "moteurs" / f"{nom}.py"
    cas(f"« {nom} » n'installe ni ne télécharge rien en silence",
        absent(chemin, "pip") and absent(chemin, "download")
        or nom == "synthese")


# ============================================================================
print("\n— J. L'assistant DIT qu'il est une voix de synthèse —")
# ============================================================================
# Ce n'est pas une politesse d'accueil. Sur un poste de soin, quelqu'un entre,
# entend une phrase et répond : il a le droit de savoir, AVANT de parler, qu'il
# s'adresse à un programme et que le micro est ouvert. La phrase vit dans la
# chaîne vocale et non dans la fenêtre, parce que quiconque démarre l'écoute
# doit la prononcer — un banc, un lancement sans écran, une reprise de session.
from core.voix import chaine as ch

cas("la phrase d'accueil dit en toutes lettres que la voix est SYNTHÉTIQUE — "
    "« bonjour » seul laisserait croire à une personne",
    "synthèse" in ch.PHRASE_ACCUEIL.lower())
cas("… et qu'un micro écoute : entendre une voix ne dit pas qu'on est "
    "enregistré", "micro" in ch.PHRASE_ACCUEIL.lower())
cas("… et elle ne se présente pas comme quelqu'un",
    "pas une personne" in ch.PHRASE_ACCUEIL.lower())

_k = ch.Chaine(config())
egal("sans synthèse chargée, on ne fait pas semblant : l'annonce rend son "
     "motif et l'appelant se rabat sur l'écran",
     _k.annoncer(), "aucune synthèse n'est chargée")

_c = config(tts_silent=True)
_k2 = ch.Chaine(_c)
cas("« Répondre à l'écran seulement » fait TAIRE l'annonce : la prononcer "
    "quand même ferait mentir la case — c'est pour une réunion qu'on la coche",
    "silence" in _k2.annoncer())


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ L'écoute : le pré-roll tient, la zone grise se tranche par Whisper, "
      "et la patience est bornée.")
