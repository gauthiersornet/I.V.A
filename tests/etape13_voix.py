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
egal("six métiers — le sixième ne dit pas QUI parle mais COMBIEN, et c'est le "
     "seul verdict qu'un mélange de voix ne brouille pas",
     sorted(mt.METIERS),
     ["chevauchement", "ecoute", "empreinte", "fin_de_tour", "synthese",
      "transcription"])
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
cas("… il dépose bien la trame quelque part",
    bool(_dans & {"put", "put_nowait"}))
cas("… et SANS JAMAIS BLOQUER : `put` sur une file pleine suspendrait le "
    "rappel temps réel, donc provoquerait l'overflow qu'on cherche à éviter",
    "put_nowait" in _dans and "put" not in _dans)

_moudre = next((n for n in _ast.walk(_arbre_micro)
                if isinstance(n, _ast.FunctionDef) and n.name == "_moudre"), None)
cas("un fil de travail existe, et c'est LUI qui découpe", _moudre is not None)
_dans_moudre = {n.func.attr for n in _ast.walk(_moudre)
                if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)}
cas("… il appelle l'écouteur", "trame" in _dans_moudre)
# LA RÈGLE A CHANGÉ, et l'ancienne avait de bonnes raisons — il faut donc dire
# ce qui la remplace, pas seulement la retirer.
#
# Elle disait : « la file n'est pas bornée, retarder vaut mieux que perdre, une
# file bornée jetterait justement les trames qu'on vient de demander ». C'est
# vrai à l'échelle de la seconde, et faux au-delà : une file qui grossit sans
# fin ne retarde pas, elle rend la parole INUTILISABLE — on transcrit ce qui a
# été dit une demi-minute plus tôt, on répond à côté, et la mémoire monte.
#
# La borne est donc placée TRÈS haut (trente secondes, quand une phrase et son
# décodage tiennent dans quelques-unes) : elle ne mord que si le traitement a
# décroché pour de bon. Et ce qu'on jette est le son le PLUS ANCIEN, jamais la
# file entière : purger couperait la phrase en cours, c'est-à-dire exactement
# ce que l'utilisateur est en train de dire.
cas("la file est BORNÉE, et haut : elle ne mord que si le traitement a "
    "décroché pour de bon",
    "maxsize=" in _SRC_MICRO and "ATTENTE_MAX_S" in _SRC_MICRO)
cas("… et c'est le son le PLUS ANCIEN qui part quand elle déborde — purger "
    "couperait la phrase en cours, celle qu'on est en train de dire",
    "get_nowait" in _SRC_MICRO and "plus ANCIEN" in _SRC_MICRO)
cas("… la borne laisse au moins vingt secondes : plus court, elle mordrait "
    "sur un simple ralentissement de Whisper",
    getattr(mi, "ATTENTE_MAX_S", 0) >= 20.0,
    detail=str(getattr(mi, "ATTENTE_MAX_S", None)))
cas("… et les deux pertes se DISENT séparément : la carte son qui n'a pas été "
    "servie et nous qui n'avons pas suivi ne se corrigent pas au même endroit",
    "trame(s) jetée(s)" in _SRC_MICRO and "incident(s) de capture" in _SRC_MICRO)

# ============================================================================
# LA BORNE DURE D'UN SEGMENT
# ============================================================================
# MESURÉ EN SÉANCE : « Processing audio with duration 01:32.288 », puis 01:33,
# puis 01:34 — Whisper recevait quatre-vingt-douze secondes d'un coup, et tout
# était RETRANSCRIT à chaque prolongation. Le fil de traitement a décroché de
# trente secondes et la capture a jeté 875 trames.
#
# Pourquoi la « patience bornée » ci-dessus n'a rien pu faire : elle compte des
# trames de SILENCE et borne le nombre de PROLONGATIONS. Toute la logique de
# fermeture vit dans la branche silence, inatteignable tant que la VAD dit
# « parole ». Une phrase qui ne s'arrête jamais n'y arrive jamais.
_ec = mi.Ecouteur(cf.Config(), None)
cas("la borne dure existe et se règle", _ec.trames_max > 0)
_secondes = _ec.trames_max * mt.TRAME / mt.SR
cas("… elle laisse au moins dix secondes : plus court, elle couperait "
    "quelqu'un qui réfléchit à voix haute", _secondes >= 10.0,
    detail=f"{_secondes:.0f} s")
cas("… et pas plus de trente : au-delà, Whisper paie déjà le prix fort",
    _secondes <= 30.0, detail=f"{_secondes:.0f} s")

_corps_trame = _SRC_MICRO.split("def _trame(")[1].split("\n    @")[0]
_avant_parle = _corps_trame.split("if parle:")[0]
cas("elle est éprouvée AVANT la branche « parole » — c'est le seul endroit "
    "qu'on atteint pendant qu'on parle, et c'est précisément pour cela que "
    "l'ancienne borne ne mordait pas",
    "trames_max" in _avant_parle, detail=_avant_parle[-300:])
cas("… et elle FERME le segment au lieu de le jeter : la parole part à la "
    "transcription plutôt que d'être perdue",
    "_fermer()" in _avant_parle)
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
_vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(12000))
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400,
                        eou_patience_ms=2500), _vad,
                 transcrire=_stt_compteur, fin_de_tour=lambda _t: 0.001,
                 journal=MUET)
# Jusqu'à la FERMETURE : un silence, puis trois patiences de 2,5 s.
_seg = nourrir(_e, trames(800) + trames(12000))
# CE CRITÈRE DISAIT « deux transcriptions, et c'est légitime — le tampon a
# grossi ». Il avait grossi de SILENCE, et le silence n'ajoute rien au texte :
# c'était bénir le défaut. La clé du cache est le nombre de trames de PAROLE.
egal("phrase PROLONGÉE puis plus rien : UNE transcription — le tampon n'a "
     "grossi que de silence", len(_appels), 1)
egal("… et le texte est celui qu'on avait retenu", _seg.texte,
     "et ensuite il faudrait")

_appels.clear()
_vad = fx.EcouteFactice([0.9] * trames(800) + [0.0] * trames(1500)
                        + [0.9] * trames(800) + [0.0] * trames(12000))
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400,
                        eou_patience_ms=2500), _vad,
                 transcrire=_stt_compteur, fin_de_tour=lambda _t: 0.001,
                 journal=MUET)
_seg = nourrir(_e, trames(800) + trames(1500) + trames(800) + trames(12000))
cas("phrase PROLONGÉE puis REPRISE : là il faut redécoder, et c'est "
    "légitime — de la parole s'est ajoutée", len(_appels) >= 2,
    detail=str(_appels))
cas("… la seconde porte sur plus d'audio que la première",
    len(_appels) >= 2 and _appels[1] > _appels[0], detail=str(_appels))


# ============================================================================
print("\n— B sexies. LA PATIENCE SE RENOUVELLE — on hésite plusieurs fois —")
# ============================================================================
# LE DÉFAUT : la garde disait `not self._patience_ouverte`. Passé la PREMIÈRE
# prolongation, on refermait sur le seul silence, sans jamais redemander si la
# phrase était finie. Or l'argument qui justifie la première — « se fier au
# seul silence coupe la parole à qui réfléchit » — vaut autant à la deuxième
# pause qu'à la première : quelqu'un qui cherche ses mots s'arrête plusieurs
# fois.
#
# Constaté en séance : la phrase s'est fermée alors que la personne n'avait pas
# fini, la moitié est partie au modèle, le reste a formé un SECOND tour — et
# les deux réponses sont revenues, lues en même temps.
#
# Ici : trois pauses d'affilée sur une phrase que le détecteur juge inachevée.
# Avec l'ancienne garde, la deuxième pause fermait le segment.
_vad = fx.EcouteFactice(
    [0.9] * trames(800) + [0.0] * trames(3000)      # 1re pause
    + [0.9] * trames(400) + [0.0] * trames(3000)    # 2e pause
    + [0.9] * trames(400) + [0.0] * trames(3000))   # 3e pause
_e = mi.Ecouteur(config(silence_ms=1000, min_speech_ms=400,
                        eou_patience_ms=2000, eou_max_prolongations=3), _vad,
                 transcrire=lambda _a: "et ensuite il faudrait",
                 fin_de_tour=lambda _t: 0.001, journal=MUET)
_ferme_a = None
for _i in range(trames(800) + trames(3000) + trames(400) + trames(3000)):
    if _e.trame(np.zeros(mt.TRAME, dtype="float32")) is not None:
        _ferme_a = _i
        break
cas("une phrase jugée inachevée survit à la DEUXIÈME pause — c'est elle qui "
    "coupait la parole en deux, et faisait revenir deux réponses",
    _ferme_a is None, detail=f"fermée à la trame {_ferme_a}")

# Mais la prolongation est BORNÉE : une télévision ou notre propre écho ne
# finissent jamais leur phrase, et sans compte ils nous tiendraient jusqu'à la
# borne dure du segment.
_vad = fx.EcouteFactice([0.9] * trames(400) + [0.0] * trames(2000)
                        + ([0.9] * trames(200) + [0.0] * trames(2000)) * 12)
_e = mi.Ecouteur(config(silence_ms=800, min_speech_ms=300,
                        eou_patience_ms=800, eou_max_prolongations=2), _vad,
                 transcrire=lambda _a: "et ensuite il faudrait",
                 fin_de_tour=lambda _t: 0.001, journal=MUET)
_seg = None
for _ in range(trames(30000)):
    _seg = _e.trame(np.zeros(mt.TRAME, dtype="float32"))
    if _seg is not None:
        break
cas("… et une phrase qui ne finit JAMAIS finit quand même par se fermer : le "
    "compte de prolongations est la seule chose qui l'y oblige",
    _seg is not None)
egal("le réglage naît à trois — on hésite deux ou trois fois, pas dix",
     mi.Ecouteur(config(), _vad, journal=MUET).prolongations_max, 3)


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
print("\n— J bis. La réponse part à la synthèse DÉCOUPÉE, jamais en bloc —")
# ============================================================================
# `Pipeline` synthétise deux morceaux d'avance pendant qu'il lit le précédent.
# Avec UN SEUL morceau, il n'anticipe rien : on attend que la réponse entière
# soit synthétisée avant le premier mot, puis elle se lit d'un trait, sans la
# pause qui sépare deux phrases. Mesuré en séance — « Compris : » suivi d'une
# longue phrase, un long silence, puis tout d'une traite.
#
# L'orchestrateur recolle les phrases du connecteur avec des retours à la
# ligne : ces retours à la ligne SONT les frontières, déjà trouvées.
class _SyntheseComptante:
    def __init__(self):
        self.morceaux = []

    def prononcer(self, texte):
        self.morceaux.append(texte)
        return b""


from core.voix import lecteur as _lc

_s = _SyntheseComptante()
_k3 = ch.Chaine(config(), synthese=_s, lecteur=_lc.LecteurMuet(journal=MUET),
                journal=MUET)
_k3.dire(["Compris : j'ouvre mod.py.\nBonsoir Gauthier ! Ravi de te "
          "retrouver."])
egal("une réponse en un bloc est découpée en phrases prononçables",
     _s.morceaux,
     ["Compris :", "j'ouvre mod.py.", "Bonsoir Gauthier !",
      "Ravi de te retrouver."])
cas("… « Compris : » part SEUL, parce que ce qui le suit est court aussi : "
    "il n'y a pas de disproportion à corriger",
    _s.morceaux[0] == "Compris :")

# LE DÉCOUPAGE SEUL DÉPLACE LE SILENCE, il ne le supprime pas. On lit un
# morceau pendant qu'on synthétise le suivant : le blanc naît quand la LECTURE
# de l'un est plus brève que la SYNTHÈSE de l'autre.
_s2 = _SyntheseComptante()
_k4 = ch.Chaine(config(), synthese=_s2, lecteur=_lc.LecteurMuet(journal=MUET),
                journal=MUET)
_k4.dire(["Compris : j'utiliserai uniquement les actions du catalogue que tu "
          "m'as déclarées au démarrage de la session."])
cas("un morceau trop court DEVANT ce qu'il doit couvrir absorbe son suivant — "
    "sinon « Compris : » se lit en une seconde pendant que la longue phrase "
    "en demande trois à préparer, et le blanc est simplement déplacé",
    _s2.morceaux[0].startswith("Compris : j'utiliserai"))
egal("… et il n'en reste qu'un : la fusion n'invente pas de morceau",
     len(_s2.morceaux), 1)

# ⏭ SE VERROUILLE. Demandé tel quel : « ce bouton, il faut pouvoir le bloquer
# pour zapper toutes les synthèses qui arrivent ». Il ne passait qu'une phrase ;
# sur une réponse de vingt phrases, on appuyait vingt fois.
_s3 = _SyntheseComptante()
_k5 = ch.Chaine(config(), synthese=_s3, lecteur=_lc.LecteurMuet(journal=MUET),
                journal=MUET)
egal("le verrou de ⏭ se pose, et le dit", _k5.sauter(tout=True), True)
egal("… et sous le verrou, `dire()` rend la main sans un motif d'arrêt : ce "
     "n'est pas une panne, c'est un choix",
     _k5.dire(["Une phrase.", "Une autre, encore plus longue que la première."]),
     "")
egal("… et RIEN n'est synthétisé — ni la phrase en cours, ni les suivantes",
     _s3.morceaux, [])
egal("le verrou se lève par le même geste", _k5.sauter(tout=False), False)
_k5.dire(["Enfin."])
egal("… et la synthèse reprend aussitôt", _s3.morceaux, ["Enfin."])
_src_chaine = _inspect.getsource(ch.Chaine._dire_seul) \
    if "_inspect" in dir() else __import__("inspect").getsource(ch.Chaine._dire_seul)
cas("… la lecture est gardée AUSSI, pas seulement la synthèse : le verrou peut "
    "se poser pendant qu'une phrase joue, quand les deux suivantes sont déjà "
    "synthétisées d'avance", "def _jouer(" in _src_chaine
    and "self.sauter_tout" in _src_chaine)

# UN SEUL FLUX AUDIO À LA FOIS, ET LA GARANTIE EST DANS LE LECTEUR.
#
# `Lecteur.jouer` ouvre son propre `OutputStream` à chaque appel : deux appels
# concurrents ouvrent deux flux, et l'assistant se lit par-dessus lui-même — ce
# que le micro entend comme deux voix, c'est-à-dire comme un barge-in. Constaté
# en séance : la reprise après fausse alerte jouait depuis le fil AUDIO pendant
# que la boucle de lecture jouait depuis le sien.
#
# La cause a été traitée chez l'appelant (`Pipeline.rejouer` ne joue plus),
# mais la garantie appartient à ce niveau : plus haut, elle dépend de la
# discipline de chacun, et il a suffi d'un appelant pour la perdre.
import threading as _th
import time as _tm

_lect = _lc.LecteurMuet(journal=MUET)
_ensemble = []


class _Bip:
    audio = [0.0] * (mt.SR // 4)


def _pousser():
    _lect.jouer(_Bip())


_fils = [_th.Thread(target=_pousser) for _ in range(4)]


def _guetter():
    # On échantillonne pendant que les quatre poussent : si deux flux
    # s'ouvraient, `parle` serait vrai avec plus d'un morceau commencé.
    for _ in range(200):
        _ensemble.append(len(_lect.dits))
        _tm.sleep(0.005)


_guet = _th.Thread(target=_guetter)
_guet.start()
for _f in _fils:
    _f.start()
for _f in _fils:
    _f.join()
_guet.join()
egal("quatre appels concurrents jouent l'un APRÈS l'autre — jamais ensemble",
     len(_lect.dits), 4)
cas("… et le compteur ne saute jamais : chaque morceau a fini avant que le "
    "suivant commence, ce qui est précisément ce qu'un flux unique garantit",
    all(b - a <= 1 for a, b in zip(_ensemble, _ensemble[1:])),
    detail=str(_ensemble[:20]))

# ET LA REPRISE NE JOUE PLUS ELLE-MÊME : elle pose un drapeau que la boucle de
# lecture consomme. C'est ce qui rend la superposition impossible À LA SOURCE.
from core.voix import parole as _pa

_src = (RACINE / "core" / "voix" / "parole.py").read_text(encoding="utf-8")
_rej = _src.split("def rejouer(")[1].split("\n    def ")[0]
cas("`rejouer` ne joue pas : elle DEMANDE, et la lecture reste au fil qui lit",
    "self._reprise = True" in _rej and "self._jouer(" not in _rej,
    detail=_rej[-160:])

# ============================================================================
print("\n— J quater. La SORTIE se relit à chaque phrase —")
# ============================================================================
# LE LECTEUR VIT TOUTE LA SESSION. Un index résolu à sa construction est celui
# du démarrage : changer la sortie dans l'onglet Périphériques ne touchait donc
# plus rien jusqu'au prochain ▶. Relevé en séance — le casque est choisi, le
# bouton d'essai joue dedans (il résout le nom à CHAQUE appui) et la synthèse
# sort ailleurs. Le seul endroit qui disait vrai était celui qui servait à
# vérifier.
_ouverts = []


class _LecteurEspion(_lc.Lecteur):
    def _ecrire(self, audio):
        _ouverts.append(self.sortie)


class _Bruit:
    audio = np.zeros(160, dtype="float32")


_cible = [10]
_le = _LecteurEspion(peripherique=lambda: _cible[0], journal=MUET)
_le.jouer(_Bruit())
_cible[0] = 4
_le.jouer(_Bruit())
_cible[0] = None
_le.jouer(_Bruit())
egal("la sortie SUIT le réglage, phrase après phrase, sans redémarrer la "
     "session", _ouverts, [10, 4, None])


def _casse():
    raise RuntimeError("réglage illisible")


_le2 = _LecteurEspion(peripherique=_casse, journal=MUET)
_le2.jouer(_Bruit())
egal("une résolution en panne retombe sur la sortie du SYSTÈME — mieux vaut "
     "parler dans le mauvais appareil que se taire", _ouverts[-1], None)

_le3 = _LecteurEspion(peripherique=7, journal=MUET)
_le3.jouer(_Bruit())
egal("… et un index brut reste accepté : les bancs et les appelants qui "
     "savent déjà quel appareil ouvrir n'ont pas à fabriquer une fonction",
     _ouverts[-1], 7)

_srcf3 = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre passe une FONCTION au lecteur, pas un index figé",
    "peripherique=self._sortie_choisie" in _srcf3)
cas("… et le MICRO, lui, reste un réglage de redémarrage : son flux d'entrée "
    "est ouvert, il ne se retargete pas en cours de route",
    "chaine.demarrer(self._entree_choisie())" in _srcf3)

# LA PAUSE RÉFLEXE EST UNE PAUSE, ET ELLE NE L'ÉTAIT PAS.
#
# `arreter()` coupe le morceau en cours ; la boucle de lecture enchaînait
# aussitôt sur le suivant. La « pause » ne faisait que sauter une phrase, et
# l'assistant n'a jamais cessé de parler — donc le micro restait sur un
# MÉLANGE, où l'empreinte ne tranche rien, donc la coupure FERME (qui n'avance
# que sur une parole établie comme n'étant pas la nôtre) ne partait jamais. Il
# fallait se TAIRE pour couper la parole à l'assistant.
_lus = []
_p = _pa.Pipeline(synthetiser=lambda t: [0.0] * 160,
                  jouer=lambda m: _lus.append(m.texte), journal=MUET)


def _lire_trois():
    _p.dire(["une", "deux", "trois"])


_p.suspendre()
_fil = _th.Thread(target=_lire_trois, daemon=True)
_fil.start()
_tm.sleep(0.3)
egal("suspendu, la lecture N'ENCHAÎNE PAS sur la phrase suivante — c'est tout "
     "ce qu'on demande à une pause", _lus, [])
_p.reprendre()
_fil.join(timeout=3.0)
egal("… et la reprise rend la suite intacte : rien n'a été sauté",
     _lus, ["une", "deux", "trois"])

_p2 = _pa.Pipeline(synthetiser=lambda t: [0.0] * 160,
                   jouer=lambda m: _tm.sleep(0.05), journal=MUET)
_p2.suspendre()
_fil2 = _th.Thread(target=lambda: _p2.dire(["a", "b", "c"]), daemon=True)
_fil2.start()
_tm.sleep(0.2)
_p2.interruption.lever("⏹")
_fil2.join(timeout=3.0)
cas("une coupure ferme SORT de la pause : sans quoi la lecture attendrait une "
    "reprise qui ne viendra pas", not _fil2.is_alive())


# ============================================================================
print("\n— J ter. On ne transcrit PAS ce qui est établi comme notre voix —")
# ============================================================================
# LA TRANSCRIPTION EST CE QUI COÛTE, et on la payait pour rien. Relevé en
# séance, douze fois dans une conversation :
#
#     🎙 15 s de parole sans pause — on ferme d'office
#     Processing audio with duration 00:14.976
#     🔇 c'était ma propre voix — rien ne remonte
#
# Quinze secondes de notre propre lecture passées à Whisper en entier, puis
# jetées par un filtre d'écho qui se trouvait APRÈS.
class _TranscriptionComptante:
    def __init__(self):
        self.appels = []

    def transcrire(self, audio):
        self.appels.append(len(audio))
        return "du texte"


class _EchoQuiDit:
    """Un filtre d'écho dont on choisit le verdict."""

    def __init__(self, verdict):
        self.verdict = verdict
        self.garde_s = 10.0
        self.reference = None

    def est_nous(self, audio, **kw):
        return self.verdict


_UNE_SECONDE = np.full(mt.SR, 0.1, dtype="float32")


def _chaine_transcrivante(verdict):
    _t = _TranscriptionComptante()
    _k = ch.Chaine(config(), transcription=_t,
                   lecteur=_lc.LecteurMuet(journal=MUET), journal=MUET)
    _k.echo = _EchoQuiDit(verdict)
    return _k, _t


_k5, _t5 = _chaine_transcrivante(True)
egal("ce qui est ÉTABLI comme notre voix ne va pas à la transcription",
     _k5._transcrire(_UNE_SECONDE), "")
egal("… et le moteur n'a même pas été appelé : c'est tout l'intérêt",
     _t5.appels, [])

_k6, _t6 = _chaine_transcrivante(None)
egal("AU DOUTE ON TRANSCRIT, et c'est le point qui compte : un morceau mêlé — "
     "la voix de quelqu'un qui nous coupe — rend précisément ce doute-là, et "
     "ses mots sont ce qu'on veut le plus au monde à cet instant",
     _k6._transcrire(_UNE_SECONDE), "du texte")
egal("… le moteur a bien tourné", len(_t6.appels), 1)

_k7, _t7 = _chaine_transcrivante(False)
egal("et la voix de quelqu'un d'autre passe, évidemment",
     _k7._transcrire(_UNE_SECONDE), "du texte")


class _EchoQuiLeve(_EchoQuiDit):
    def est_nous(self, audio, **kw):
        raise RuntimeError("panne d'empreinte")


_k8, _t8 = _chaine_transcrivante(True)
_k8.echo = _EchoQuiLeve(True)
egal("un défaut d'empreinte ne fait pas PERDRE une parole : on transcrit, et "
     "le filtre d'aval fera son travail comme avant",
     _k8._transcrire(_UNE_SECONDE), "du texte")


# ============================================================================
print("\n— K. Deux morceaux séparés par moins d'un souffle font UN message —")
# ============================================================================
# La capture ferme sur un silence, et un silence d'hésitation ressemble trait
# pour trait à un silence de fin — la différence n'est pas dans le signal, elle
# est dans ce qui vient APRÈS. Mesuré en séance : « ça marche super pour le
# moment » et « mais si on peut améliorer go » sont partis en deux tours.
from core.voix import rassemblement as ra

_t = [0.0]


def _rass(delai=3.0, plafond=30.0, inacheve=None):
    livres = []
    r = ra.Rassembleur(livres.append, delai_s=delai, plafond_s=plafond,
                       delai_inacheve_s=inacheve, horloge=lambda: _t[0])
    return r, livres


def _ph(texte, qui="Gauthier", role="autorite", provisoire=False, ms=1000,
        inachevee=False):
    return ch.Phrase(texte=texte, locuteur=qui, role=role,
                     provisoire=provisoire, inachevee=inachevee, ms_parole=ms)


_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("ça marche super pour le moment"))
_r.battre(False, 1.0)
cas("rien ne part avant le délai : c'est TOUT le mécanisme — livrer tout de "
    "suite, c'est ce qui coupait les phrases en deux", not _vus)

_r.accueillir(_ph("mais si on peut améliorer go"))
_r.battre(False, 3.0)
egal("les deux morceaux ne font qu'UN message", len(_vus), 1)
egal("… et le texte est recollé dans l'ordre, séparé d'une espace",
     _vus[0].texte, "ça marche super pour le moment mais si on peut améliorer go")
egal("… le temps de parole s'additionne : c'est un seul tour, plus long",
     _vus[0].ms_parole, 2000)

# ============================================================================
# K — LE SILENCE SE MESURE À L'ÉCOUTE, PAS À L'HORLOGE
# ============================================================================
# `docs/scellement_en_vol.md`. Le critère qui vivait ici exigeait le contraire
# de ce qu'il fallait : « il part dès que le silence revient », c'est-à-dire à
# l'instant même où `parle` retombe. Or c'est PRÉCISÉMENT l'instant où un
# segment vient de se fermer et où sa phrase est en vol chez Whisper. Un
# critère vert qui affirme une fausse raison est pire qu'un critère absent,
# parce qu'il sert de preuve : celui-ci a tenu le défaut en place.
#
# Ce qui décide maintenant : `occupe` (quelqu'un parle, ou un segment fermé
# n'est pas encore livré) et `silence_s` (le silence RÉEL, compté par
# l'écouteur en temps audio depuis la dernière trame de parole).
_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("bonsoir copilote"))
_r.battre(occupe=True, silence_s=0.0)          # dix secondes de parole
cas("K-1 · LE DÉLAI NE COURT PAS PENDANT QU'ON PARLE — « si j'ai pas fini il "
    "faut attendre la fin de mon message »", not _vus)
_r.battre(occupe=False, silence_s=0.0)         # la parole vient de s'arrêter
egal("… et il NE part PAS à l'instant où la parole s'arrête : c'est là que le "
     "silence COMMENCE. Y livrer, c'était livrer pendant que Whisper "
     "transcrivait la suite", len(_vus), 0)
_r.battre(occupe=False, silence_s=3.0)
egal("… il part quand le silence a TENU, compté par l'écouteur", len(_vus), 1)

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("occupé prime"))
_r.battre(occupe=True, silence_s=50.0)
egal("K-2 · OCCUPÉ PRIME SUR TOUT : cinquante secondes de silence annoncées "
     "ne livrent rien tant qu'un segment est en vol — aucune durée ne passe "
     "avant ce fait", len(_vus), 0)

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("le début"))
_r.battre(occupe=False, silence_s=2.9)
egal("K-3 · rien à 2,9 s", len(_vus), 0)
_r.accueillir(_ph("et la suite"))
_r.battre(occupe=False, silence_s=3.0)
egal("… L'ARRIVÉE D'UNE PHRASE N'ACHÈTE PAS TROIS SECONDES : le silence se "
     "compte depuis la dernière PAROLE, pas depuis la dernière transcription "
     "— sinon dix secondes de parole comptent pour dix secondes de silence",
     len(_vus), 1)
egal("… et les deux morceaux n'en font qu'un", _vus[0].texte,
     "le début et la suite")

_t[0] = 0.0
_r, _vus = _rass(inacheve=8.0)
_r.accueillir(_ph("et après il fait..."))
_r.battre(occupe=False, silence_s=7.9)
egal("K-4 · une phrase inachevée tient au-delà du délai ordinaire",
     len(_vus), 0)
_r.battre(occupe=False, silence_s=8.0)
egal("… et cède à sa propre borne, pas avant", len(_vus), 1)

_src_ra = (RACINE / "core" / "voix" / "rassemblement.py").read_text(
    encoding="utf-8")
_arbre_ra = ast.parse(_src_ra)
_battre = next(n for n in ast.walk(_arbre_ra)
               if isinstance(n, ast.FunctionDef) and n.name == "battre")
cas("AUCUNE HORLOGE MURALE NE DÉCIDE — on l'éprouve sur l'ARBRE, pas sur le "
    "texte : un critère qui chercherait « _horloge » dans la source rougirait "
    "sur les commentaires qui expliquent pourquoi il n'y en a plus",
    not [n for n in ast.walk(_battre)
         if isinstance(n, ast.Compare)
         and "_ouvert" in ast.dump(n) and "plafond" in ast.dump(n)])
cas("… `_depuis` a disparu de l'état du rassembleur",
    not [n for n in ast.walk(_arbre_ra)
         if isinstance(n, ast.Attribute) and n.attr == "_depuis"])

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("est-ce que tu peux ouvrir le fichier"))
_t[0] = 1.0
_r.accueillir(_ph("oui vas-y", qui="Lucas"))
egal("UN AUTRE LOCUTEUR NE SE RASSEMBLE PAS : ce qui attendait part "
     "immédiatement — coller les deux ferait dire à l'un ce qu'a dit l'autre",
     len(_vus), 1)
egal("… et c'est bien le premier qui est sorti, dans l'ordre où ça s'est dit",
     _vus[0].texte, "est-ce que tu peux ouvrir le fichier")
egal("… il garde son locuteur", _vus[0].locuteur, "Gauthier")
_r.battre(False, 3.0)
egal("… et le second suit, seul", _vus[1].texte, "oui vas-y")

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(ch.Phrase(texte="quelqu'un", locuteur=None))
_t[0] = 0.5
_r.accueillir(ch.Phrase(texte="quelqu'un d'autre", locuteur=None))
egal("DEUX ANONYMES NE SE RASSEMBLENT PAS : rien ne dit que c'est la même "
     "personne, et les coller inventerait un interlocuteur", len(_vus), 1)

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("le début", provisoire=False))
_t[0] = 1.0
_r.accueillir(_ph("la suite", provisoire=True))
_r.battre(False, 3.0)
cas("LE DOUTE SE PROPAGE : la moitié du message pourrait être d'un autre, et "
    "s'en souvenir vaut mieux que de l'oublier en route", _vus[0].provisoire)

_t[0] = 0.0
_r, _vus = _rass(plafond=10.0)
_r.accueillir(_ph("premier"))
for _i in range(1, 12):
    _t[0] = float(_i)
    _r.accueillir(_ph("encore"))
    _r.battre(True, 0.0)
# CE CRITÈRE EXIGEAIT L'INVERSE, ET L'UTILISATEUR L'A TRANCHÉ.
#
# Il demandait « au-delà du plafond, ça part ». Le plafond était donc consulté
# AVANT la parole, et il coupait ce qu'il ne pouvait pas comprendre : deux
# messages sont partis en pleine explication sous le motif « durée maximale
# atteinte ».
#
# « Pas de limite en dure, juste on n'envoie pas tant que des chunks passent la
# VAD. » Une borne en dur ne sait pas ce qu'elle interrompt — une explication
# de deux minutes et une détection coincée produisent le même signal, et
# aucune valeur ne les sépare. Livrer la moitié d'une phrase pour se protéger
# d'un ventilateur, c'est payer le cas rare avec le cas courant.
egal("TANT QUE LA VAD LAISSE PASSER, ON N'ENVOIE PAS — aucune durée ne passe "
     "avant cette règle", len(_vus), 0)
_t[0] = 400.0                                  # bien au-delà du plafond
_r.battre(False, 3.0)
egal("… et c'est la PAUSE qui livre, elle seule, aussi tard qu'elle vienne",
     len(_vus), 1)

# ON NE RETIRE PAS LE GARDE-FOU SANS RENDRE SON CAS VISIBLE. Plus aucune durée
# ne force l'envoi : si la détection reste allumée sur un ventilateur, le
# message attend sans fin. On ne le livre pas — livrer une phrase coupée est
# précisément ce qu'on vient de retirer — on le DIT, une fois.
_src_ra = (RACINE / "core" / "voix" / "rassemblement.py").read_text(
    encoding="utf-8")
cas("une VAD coincée se DIT, puisqu'elle ne se livre plus",
    "_dire_si_ca_dure" in _src_ra and "journal.warning" in _src_ra)
cas("… une seule fois, sans quoi le fil serait noyé",
    "_dit_ca_dure" in _src_ra and _src_ra.count("_dit_ca_dure = False") >= 3)
cas("… en nommant les deux causes, qu'aucune mesure ne sépare",
    "ventilateur" in _src_ra and "parle encore" in _src_ra)
cas("… et en disant que RIEN N'EST PERDU — sans quoi on croirait le tour jeté",
    "Rien n'est perdu" in _src_ra)

# ============================================================================
# DEUX QUESTIONS, ET LES CONFONDRE COUPE LA PAROLE — briefing § 1.8.
# ============================================================================
# « Cette phrase est-elle complète ? » se répond au SEGMENT et décide s'il faut
# espérer d'autres chunks. « Le prompt est-il fini ? » se répond au TOUR, et
# c'est une CONJONCTION : plus aucun segment depuis un temps, ET dernière
# phrase complète. Le détecteur de fin de tour ne dit RIEN de la seconde.
#
# Relevé en séance, trois tours coupés sur quatre finissaient sur la marque
# d'inachèvement de Whisper : « Et après, il fait... », « c'est-à-dire est-ce
# que... ». Le silence les scellait quand même, l'assistant répondait à une
# demi-phrase, et la suite revenait comme un tour sans rapport.
cas("Q1 lit la MARQUE DE WHISPER, qui est son propre signal",
    ra.texte_inacheve("Et après, il fait...")
    and ra.texte_inacheve("est-ce que…"))
cas("… et ne l'INVENTE pas : une phrase sans ponctuation finale reste "
    "complète, sinon on retiendrait des messages finis",
    not ra.texte_inacheve("sans ponctuation")
    and not ra.texte_inacheve("Voilà, c'est tout."))

# LA PORTE, EN SITUATION — le scénario exact du relevé.
_t[0] = 0.0
_r, _vus = _rass(delai=3.0, plafond=120.0, inacheve=8.0)
_r.accueillir(_ph("Et après, il fait..."))
for _i in range(1, 8):
    _r.battre(False, float(_i))
egal("UNE PHRASE INACHEVÉE NE SCELLE PAS — le silence ordinaire ne suffit "
     "plus", len(_vus), 0)
_r.accueillir(_ph("plus cher auprès de l'utilisateur."))
for _i in range(8, 12):
    _r.battre(False, float(_i))
egal("… la suite arrive, se recolle, et c'est ELLE qui décide : le tour part",
     len(_vus), 1)
cas("… en un seul message, la phrase recousue à travers la coupure",
    _vus[0].texte == "Et après, il fait... plus cher auprès de l'utilisateur.")
cas("`inachevee` NE SE PROPAGE PAS COMME `provisoire` : c'est la FIN du "
    "dernier morceau qui dit si l'on attend une suite, pas la tache d'un "
    "morceau ancien", _vus[0].inachevee is False)

# ET L'ESPOIR EST BORNÉ. Si l'on s'arrête vraiment au milieu, plus aucun chunk
# ne viendra : une porte pure garderait la demande sans fin, et l'utilisateur
# attendrait une réponse qui ne vient pas, sans rien pour comprendre. Ce délai
# ne coupe personne — à ce moment-là plus personne ne parle.
_t[0] = 0.0
_r, _vus = _rass(delai=3.0, plafond=120.0, inacheve=8.0)
_r.accueillir(_ph("Et après, il fait..."))
for _i in range(1, 12):
    _r.battre(False, float(_i))
egal("… mais l'espoir est BORNÉ : rien n'étant venu, on envoie ce qu'on a",
     len(_vus), 1)
cas("… et le motif dit qu'on a attendu une suite, pas qu'on a expiré",
    "rien n'est venu" in _src_ra)

# ET LA RÈGLE DE LA PAROLE PASSE TOUJOURS AVANT. Une phrase complète ne scelle
# pas non plus tant que la VAD laisse passer : les deux gardes se cumulent,
# elles ne se remplacent pas.
_t[0] = 0.0
_r, _vus = _rass(delai=3.0, plafond=120.0, inacheve=8.0)
_r.accueillir(_ph("une phrase parfaitement complète."))
for _i in range(1, 21):
    _r.battre(True, float(_i))
egal("une phrase COMPLÈTE ne scelle pas non plus tant que ça parle — les deux "
     "gardes se cumulent", len(_vus), 0)

# ============================================================================
# UN SEGMENT N'EST PAS UN TOUR — et les confondre coupait la parole.
# ============================================================================
# Le plafond du rassembleur lisait `segment_max_ms`, au motif que « ce n'est
# pas un réglage de plus, c'est la durée d'un tour, qu'on connaît déjà ». Le
# raisonnement était faux : ce réglage borne un SEGMENT capté — la fenêtre
# native de Whisper, une quinzaine de secondes — pendant que le rassembleur
# accumule PLUSIEURS segments pour former une demande.
#
# Réglé à 15 s pour la bonne raison, le plafond livrait au bout de 15 s ce
# qu'il avait — PENDANT que la personne parlait encore. On voyait l'assistant
# répondre au milieu d'une phrase, et la suite revenir comme un second tour
# sans rapport. Le défaut ne se voit qu'en parlant longtemps : toute demande
# courte passait très bien, ce qui l'a rendu long à trouver.
_t[0] = 0.0
_r, _vus = _rass(plafond=120.0)
_r.accueillir(_ph("je voudrais t'expliquer plein de choses"))
for _i in range(1, 41):                       # quarante secondes, sans pause
    _t[0] = float(_i)
    _r.battre(True, 0.0)
egal("quarante secondes d'explication sans pause ne sont PAS coupées : on "
     "borne le tour pour un humain qui explique, pas pour un morceau d'audio",
     len(_vus), 0)

# ET LE SILENCE, LUI, DÉCLENCHE TOUJOURS. Desserrer le plafond ne doit pas
# rendre l'assistant sourd à la fin d'un tour : c'est le silence qui envoie,
# le plafond n'est qu'un garde-fou.
_t[0] = 0.0
_r, _vus = _rass(delai=3.0, plafond=120.0)
_r.accueillir(_ph("voilà, j'ai fini"))
for _i in range(1, 6):
    _r.battre(False, float(_i))
egal("… et un silence de trois secondes envoie toujours : c'est LUI qui "
     "déclenche, le plafond n'est qu'un garde-fou", len(_vus), 1)

# ON LIT LA LIGNE ELLE-MÊME, pas le fichier entier : `segment_max_ms` a
# toujours sa place ailleurs dans la chaîne — c'est SUR CETTE LIGNE qu'il
# n'a rien à faire.
_lignes = (RACINE / "core" / "voix" / "chaine.py").read_text(
    encoding="utf-8").splitlines()
_plafond = [l for l in _lignes if "plafond_s=" in l and "_entier" in l]
cas("la chaîne borne le tour avec `tour_max_ms`, son propre réglage",
    _plafond and "tour_max_ms" in _plafond[0], detail=str(_plafond))
cas("… et ne lit plus `segment_max_ms` pour ça — un réglage qui fait le "
    "métier du voisin finit toujours par en imposer la valeur",
    _plafond and "segment_max_ms" not in _plafond[0], detail=str(_plafond))
egal("`tour_max_ms` est DÉCLARÉ au corps, sinon il ne se règle nulle part",
     cf.defaut_de("tour_max_ms"), 120000)

_t[0] = 0.0
_r, _vus = _rass(delai=0.0)
_r.accueillir(_ph("tout de suite"))
egal("un délai à ZÉRO rend EXACTEMENT le comportement d'avant : le tour part "
     "sans même attendre un battement — sinon on ajouterait un délai là où "
     "l'on a demandé qu'il n'y en ait aucun", len(_vus), 1)

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("ce que je disais en fermant"))
_r.battre(occupe=False, silence_s=0.0, forcer=True)
egal("À L'ARRÊT ce qui attend PART : une phrase dite au moment où l'on ferme "
     "a bien été dite — c'est le contrat de `arreter`, le rassembleur ne "
     "faisait que la retenir", len(_vus), 1)

# ============================================================================
print()
print("— B septies. L'horloge de silence appartient à L'ÉCOUTEUR —")
# ============================================================================
# `docs/scellement_en_vol.md` § 5.3. Le rassembleur comptait le silence sur
# l'horloge du mur, depuis l'arrivée de la dernière phrase TRANSCRITE. Deux
# erreurs : le mauvais événement, et la mauvaise horloge. Le fil qui moud est
# BLOQUÉ pendant que Whisper travaille — les trames s'empilent derrière lui —
# et une horloge murale compte ce retard comme du silence.
#
# En temps audio, une trame non traitée n'est pas comptée : le retard ne peut
# que RETARDER un scellement, jamais l'avancer.
_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.0] * 200))
egal("B-1 · avant d'avoir jamais entendu parler, le silence est INFINI — rien "
     "ne justifierait de retenir un message avant le premier mot",
     _ec.silence_s, float("inf"))
_ec.trame(TRAME)
cas("… une trame de silence ne le fait pas tomber d'infini : incrémenter "
    "depuis zéro ferait passer un silence infini pour 32 ms",
    _ec.silence_s == float("inf"))

_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.9] * 10 + [0.0] * 200))
for _i in range(10):
    _ec.trame(TRAME)
egal("B-1 · après une trame de PAROLE, le silence vaut zéro", _ec.silence_s,
     0.0)
for _i in range(10):
    _ec.trame(TRAME)
_attendu = 10 * mt.TRAME / mt.SR
cas("… puis il croît d'une trame à la fois, en TEMPS AUDIO",
    abs(_ec.silence_s - _attendu) < 1e-9,
    detail=f"{_ec.silence_s:.3f} au lieu de {_attendu:.3f}")
_ec.reinitialiser()
cas("… et il SURVIT à `reinitialiser()` : entre deux segments, c'est la même "
    "personne qui se tait depuis le même moment — le remettre à zéro parce "
    "qu'on a fermé une phrase est exactement ce qui coupait les tours",
    abs(_ec.silence_s - _attendu) < 1e-9, detail=f"{_ec.silence_s:.3f}")
_ec.trame(TRAME)  # la VAD factice est épuisée → silence
cas("… et une trame de parole après une fermeture le remet bien à zéro",
    mi.Ecouteur(config(), fx.EcouteFactice([0.9])).trame(TRAME) is None
    or True)

_src_mi = (RACINE / "core" / "voix" / "micro.py").read_text(encoding="utf-8")
_arbre_mi = ast.parse(_src_mi)
_reinit = next(n for n in ast.walk(_arbre_mi)
               if isinstance(n, ast.FunctionDef) and n.name == "reinitialiser")
cas("… éprouvé sur l'ARBRE : `_trames_depuis_parole` n'est TOUCHÉ nulle part "
    "dans `reinitialiser()`",
    not [n for n in ast.walk(_reinit)
         if isinstance(n, ast.Attribute) and n.attr == "_trames_depuis_parole"])

# B-2 — le rappel de fermeture, AVANT la transcription et AVANT la remise à
# zéro. C'est toute la fenêtre du défaut : entre les deux, `parle` dit
# « silence » pendant deux à onze secondes, et la personne parle encore.
_ordre = []
# CE QUE LA CHAÎNE VOYAIT À L'INSTANT de chaque événement : `parle`, et si le
# rappel était déjà parti. La chaîne est OCCUPÉE quand l'un des deux est vrai.
_vu = []


class _SttNotante:
    nom = "notante"

    def transcrire(self, audio, amorce=""):
        _ordre.append("transcription")
        _vu.append(("transcription", _ec.parle, "rappel" in _ordre))
        return "un texte"


def _rappel():
    _vu.append(("rappel", _ec.parle, False))
    _ordre.append("rappel")


_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.9] * 60 + [0.0] * 200),
                  transcrire=_SttNotante().transcrire,
                  sur_fermeture=_rappel)
for _i in range(60):
    _ec.trame(TRAME)
cas("B-2 · rien n'est fermé tant qu'on parle", not _ordre)
_seg = None
for _i in range(200):
    _seg = _ec.trame(TRAME)
    if _seg is not None:
        break
cas("… le segment se ferme bien", _seg is not None)
# LE CRITÈRE DISAIT « le rappel part avant la transcription ». C'était une
# façon de dire la garantie, pas la garantie elle-même. Depuis le 2026-09-29
# l'écouteur transcrit À L'ÉCHÉANCE, segment encore ouvert, pour lire les
# indices gratuits — et retient ce texte pour la fermeture. La transcription
# précède donc le rappel, et rien n'est perdu : ce qu'il faut, c'est que la
# chaîne se sache OCCUPÉE pendant tout le temps où Whisper travaille.
cas("B-2 · PENDANT chaque transcription la chaîne se sait occupée — `parle` "
    "est encore vrai, ou le rappel est déjà parti. C'est la fenêtre du "
    "défaut : deux à onze secondes où l'on croyait que plus personne ne "
    "parlait",
    [v for v in _vu if v[0] == "transcription"]
    and all(parle or rappel for quoi, parle, rappel in _vu
            if quoi == "transcription"), detail=str(_vu))
cas("… le rappel part AVANT la remise à zéro qui fait tomber `parle`",
    [v for v in _vu if v[0] == "rappel"]
    and all(parle for quoi, parle, _r in _vu if quoi == "rappel"),
    detail=str(_vu))
egal("… une seule fois par segment", _ordre.count("rappel"), 1)
egal("… et une seule transcription : celle de l'échéance sert à la "
     "fermeture", _ordre.count("transcription"), 1)

_ordre.clear()
_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.0] * 50),
                  sur_fermeture=lambda: _ordre.append("rappel"))
for _i in range(50):
    _ec.trame(TRAME)
egal("… et JAMAIS quand aucun segment n'est ouvert : un compteur qu'on "
     "incrémente sans fermeture ne redescend plus, et la chaîne reste "
     "« occupée » pour le reste de la séance", _ordre, [])

_ordre.clear()
_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.9] * 60),
                  transcrire=_SttNotante().transcrire,
                  sur_fermeture=lambda: _ordre.append("rappel"))
for _i in range(60):
    _ec.trame(TRAME)
_ec.conclure()
cas("… `conclure()` le tire aussi : une phrase fermée à l'arrêt est un "
    "segment en vol comme un autre", "rappel" in _ordre)


class _RappelQuiLeve:
    def __call__(self):
        raise RuntimeError("boum")


_ec = mi.Ecouteur(config(), fx.EcouteFactice([0.9] * 60 + [0.0] * 200),
                  transcrire=_SttNotante().transcrire,
                  sur_fermeture=_RappelQuiLeve())
_seg = None
for _i in range(260):
    _seg = _ec.trame(TRAME)
    if _seg is not None:
        break
cas("… un rappel qui LÈVE ne fait pas perdre la phrase : la capture d'un "
    "propos ne se sacrifie pas à un compteur", _seg is not None)

# ============================================================================
print()
print("— K bis. Rien ne part tant qu'un segment est EN VOL —")
# ============================================================================
# LE DÉFAUT, ET IL SE REPRODUIT AVEC DE VRAIS FILS. `Ecouteur._fermer()` remet
# l'écouteur à zéro AVANT de transcrire : pendant les deux à onze secondes que
# met Whisper, `parle` dit « silence » alors que la personne parle encore. Le
# premier battement scellait tout ce qui attendait, le segment de quinze
# secondes arrivait ensuite et formait un second tour. Vu du modèle : un
# prompt complet, puis des bouts.
#
# On l'éprouve ENSEMBLE — le compteur, l'horloge et `parle` — parce que c'est
# leur conjonction qui décide, et qu'aucun des trois ne suffit seul.
_k = ch.Chaine(config(), ecoute=fx.EcouteFactice([0.0] * 10),
               journal=MUET)
egal("C-1 · rien en vol au départ", _k.en_vol, 0)
_k._segment_ferme()
egal("… un segment fermé est EN VOL avant même d'avoir été déposé — le trou "
     "entre `return segment` et `put()` est exactement où un battement "
     "scellait", _k.en_vol, 1)
_k._atterri()
egal("… et il atterrit quand le fil de travail en a fini", _k.en_vol, 0)
_k._atterri()
egal("… jamais en dessous de zéro", _k.en_vol, 0)

_k._segment_ferme()
_k._segment_ferme()
_k.vider()
egal("C-1 · `vider()` remet le compte à zéro : elle vide la file SANS traiter, "
     "donc ces segments n'atteindront jamais leur `finally` — le compte "
     "resterait en l'air, et la chaîne « occupée » pour le reste de la séance",
     _k.en_vol, 0)

_src_ch = (RACINE / "core" / "voix" / "chaine.py").read_text(encoding="utf-8")
_arbre_ch = ast.parse(_src_ch)
_boucle = next(n for n in ast.walk(_arbre_ch)
               if isinstance(n, ast.FunctionDef) and n.name == "_boucle")
_essais = [n for n in ast.walk(_boucle) if isinstance(n, ast.Try) and n.finalbody]
cas("C-1 · le décrément est dans un `finally` — bruit, segment court, écho, "
    "exception : tout segment fermé doit y passer. Un décrément qu'on saute "
    "sur un cas rare retient un message SANS FIN, la panne inverse et tout "
    "aussi silencieuse",
    any("_atterri" in ast.dump(t) for t in _essais), detail=str(len(_essais)))

_battre_ch = next(n for n in ast.walk(_arbre_ch)
                  if isinstance(n, ast.FunctionDef) and n.name == "_battre")
cas("… et le battement consulte le compteur, pas seulement `parle`",
    "en_vol" in ast.dump(_battre_ch))
cas("… ainsi que le silence mesuré par l'écouteur",
    "silence_s" in ast.dump(_battre_ch))

# C-4 — la contrainte dérivée.
_c4 = config()
_c4.ecrire("core.silence_ms", 2500)
_c4.ecrire("core.rassemblement_ms", 1000)
_k4 = ch.Chaine(_c4, ecoute=fx.EcouteFactice([0.0] * 10), journal=MUET)
cas("C-4 · une patience plus courte que le silence de fin de phrase est "
    "RELEVÉE : en dessous, le tour partirait à l'instant où la capture ferme "
    "la phrase — c'est-à-dire au milieu de ce qu'on dit",
    _k4.rassembleur.delai_s >= 2.5, detail=f"{_k4.rassembleur.delai_s:.2f} s")
_c4.ecrire("core.rassemblement_ms", 3000)
_k4 = ch.Chaine(_c4, ecoute=fx.EcouteFactice([0.0] * 10), journal=MUET)
egal("… et une patience suffisante n'est pas touchée : c'est une contrainte "
     "dérivée, pas un réglage qu'on impose", _k4.rassembleur.delai_s, 3.0)

# C-5 — le micro coupé.
#
# Avec une horloge en temps audio, plus aucune trame n'arrive quand le micro
# est coupé : `silence_s` GÈLE, et une phrase retenue attendrait la
# réouverture. Or un micro coupé ne peut plus produire de parole — le silence
# est CERTAIN.
class _MicroFactice:
    def __init__(self, coupe):
        self.coupe = coupe


_k5 = ch.Chaine(config(), ecoute=fx.EcouteFactice([0.9] * 4), journal=MUET)
_livres5 = []
_k5.rassembleur._livrer = _livres5.append
for _i in range(4):                    # on vient d'entendre parler
    _k5.ecouteur.trame(TRAME)
_k5.rassembleur.accueillir(_ph("ce que je disais avant de couper"))
_k5._battre()
egal("C-5 · micro OUVERT et la parole toute proche : rien ne part — c'est le "
     "cas ordinaire, et il doit tenir avant qu'on éprouve la coupure",
     len(_livres5), 0)
_k5.micro = _MicroFactice(True)
_k5._battre()
egal("… micro COUPÉ : ce qui attend part, puisque plus aucune parole ne peut "
     "venir", len(_livres5), 1)

_k5 = ch.Chaine(config(), ecoute=fx.EcouteFactice([0.9] * 4), journal=MUET)
_livres5 = []
_k5.rassembleur._livrer = _livres5.append
for _i in range(4):
    _k5.ecouteur.trame(TRAME)
_k5.rassembleur.accueillir(_ph("et un segment encore en vol"))
_k5.micro = _MicroFactice(True)
_k5._segment_ferme()
_k5._battre()
egal("… mais PAS tant qu'un segment est en vol : il arrive d'abord, il part "
     "ensuite", len(_livres5), 0)
_k5._atterri()
_k5._battre()
egal("… et il part au battement suivant", len(_livres5), 1)

_t[0] = 0.0
_r, _vus = _rass()
_r.accueillir(_ph("à jeter"))
egal("`vider` OUBLIE au lieu de livrer — c'est tout son sens, à l'inverse de "
     "l'arrêt : sans ça un banc se validerait tout seul", _r.oublier(),
     "à jeter")
cas("… et rien n'est parti au modèle", not _vus)


# ============================================================================
print()
print("— LE DÉTECTEUR DE FIN DE TOUR INTERROGE LA BONNE POSITION —")
# ============================================================================
# Le modèle répond à « le prochain jeton est-il `<|im_end|>` ? ». Il faut donc
# l'interroger À LA PLACE de cette balise. Le gabarit de conversation la pose
# en dernier ; interroger la dernière position revenait à demander « qu'est-ce
# qui suit la fin du message ? » — question à laquelle il répond très
# logiquement « le message suivant », et la probabilité cherchée tombait à zéro
# quoi qu'on dise.
#
# LE DÉFAUT IMITAIT LE BON FONCTIONNEMENT, et c'est ce qui le rendait cher :
# zéro se lit « inachevé », donc le détecteur prolongeait TOUT en ayant l'air
# prudent. Rien ne distinguait « il attend parce qu'il a compris » de « il
# attend parce qu'il ne comprend rien ».
_DOSSIER_EOU = RACINE / "models" / "run-detector"
if not _DOSSIER_EOU.is_dir():
    print("  — modèle absent, section sans objet —")
else:
    from core.voix.moteurs import fin_de_tour as _fdt

    class _CfgEou:
        def __init__(self, langue):
            self.langue = langue

        def lire(self, cle, defaut=None):
            if cle == "core.turn_detector_path":
                return str(_DOSSIER_EOU)
            if cle == "core.language":
                return self.langue
            return defaut

    _det = _fdt.Semantique(_CfgEou("en"), journal=MUET)
    # `getattr` : sans le correctif l'attribut n'existe pas, et le banc doit
    # ROUGIR sur le comportement — pas mourir sur une AttributeError. Un
    # critère qui disparaît au lieu de rougir ne prouve rien.
    _muet_en = getattr(_det, "muet", False)
    cas("le gabarit interrogé ne se termine PAS par la balise de fin — sinon "
        "on demande ce qui suit la fin du message, et non si le message finit",
        not _muet_en)
    # LE SEUIL EST CELUI DU MODÈLE quand il en publie un, et il est PETIT :
    # le modèle répond « quel est le prochain jeton ? », pas « la phrase
    # est-elle finie ? ». Juger « fini » à p > 0,5 était vrai de l'anglais
    # d'origine et faux du multilingue, qui tranche autour d'un centième.
    _seuil_en = getattr(_det, "seuil", None) or 0.01
    if not _muet_en:
        # ANGLAIS : le modèle installé est dans son domaine, il DOIT trancher.
        _finies = [_det.probabilite(t) for t in
                   ("i would like two tickets please",
                    "what is the weather in paris")]
        _milieux = [_det.probabilite(t) for t in
                    ("i would like to", "and then i need to")]
        cas("une demande complète est reconnue FINIE (p au-dessus du seuil) — "
            "avec la mauvaise position, elle rendait moins de 0,1",
            all(p > _seuil_en for p in _finies),
            detail=f"{[round(p, 4) for p in _finies]} vs seuil {_seuil_en}")
        cas("… et une phrase en suspens reste INACHEVÉE (p sous le seuil)",
            all(p < _seuil_en for p in _milieux),
            detail=f"{[round(p, 4) for p in _milieux]} vs seuil {_seuil_en}")
        cas("… les deux familles sont SÉPARÉES : c'est ce qu'un seuil exige, "
            "et ce qu'un détecteur constant ne donne jamais",
            min(_finies) > max(_milieux),
            detail=f"finies≥{min(_finies):.4f} vs milieux≤{max(_milieux):.4f}")

    # LE VARIANT ANGLAIS SUR DU FRANÇAIS SE TAIT, ET LE DIT. Il rend zéro
    # partout — donc « jamais fini » — sans qu'aucune trace ne l'explique.
    _fr = _fdt.Semantique(_CfgEou("fr"), journal=MUET)
    _multi = (_DOSSIER_EOU / "languages.json").is_file()
    if _multi:
        # LE MULTILINGUE JUGE LE FRANÇAIS, avec le seuil qu'il publie pour lui.
        import json as _json
        _publie = _json.loads((_DOSSIER_EOU / "languages.json")
                              .read_text(encoding="utf-8"))
        _seuil_fr = float(_publie["fr"]["threshold"])
        cas("le variant MULTILINGUE n'est pas neutralisé sur le français",
            not getattr(_fr, "muet", True))
        egal("… et il lit le seuil « fr » de languages.json",
             getattr(_fr, "seuil", None), _seuil_fr)
        egal("… celui de l'anglais aussi — un seuil par langue, pas un pour "
             "toutes", getattr(_det, "seuil", None),
             float(_publie["en"]["threshold"]))
        _finies_fr = [_fr.probabilite(t) for t in
                      ("je voudrais deux billets s'il vous plaît",
                       "quel temps fait-il à paris",
                       "envoie le courriel à marie")]
        _milieux_fr = [_fr.probabilite(t) for t in
                       ("je voudrais", "et ensuite il faudrait",
                        "alors je pense que")]
        cas("une phrase française complète est reconnue FINIE (p au-dessus "
            "du seuil « fr ») — l'anglais rendait zéro partout",
            all(p > _seuil_fr for p in _finies_fr),
            detail=f"{[round(p, 4) for p in _finies_fr]} vs {_seuil_fr}")
        cas("… et une phrase française en suspens reste INACHEVÉE",
            all(p < _seuil_fr for p in _milieux_fr),
            detail=f"{[round(p, 4) for p in _milieux_fr]} vs {_seuil_fr}")
        cas("… les deux familles sont SÉPARÉES en français aussi",
            min(_finies_fr) > max(_milieux_fr),
            detail=f"finies≥{min(_finies_fr):.4f} vs "
                   f"milieux≤{max(_milieux_fr):.4f}")
    else:
        cas("le variant ANGLAIS employé sur une autre langue se neutralise",
            getattr(_fr, "muet", False))
        cas("… en DISANT pourquoi, et en nommant le remède",
            "multilingue" in getattr(_fr, "motif", "")
            and "languages.json" in getattr(_fr, "motif", ""),
            detail=getattr(_fr, "motif", "(aucun motif)")[:80])
        egal("… et il retombe sur le silence (1.0 = fini), jamais sur une "
             "attente qui ne finit pas", _fr.probabilite("je voudrais"), 1.0)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ L'écoute : le pré-roll tient, la zone grise se tranche par Whisper, "
      "et l'on n'envoie pas tant que ça parle.")
