#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""Étape 29 — décoder au rythme de la parole.

Deux choses, mesurées le 2026-09-29 et posées ici en critères :

  A. LA FENÊTRE AJUSTÉE. Whisper encode toujours 30 s, même pour une phrase de
     cinq ; le moteur sait désormais lui donner une fenêtre à la mesure du
     son. Seule, elle boucle (la phrase réécrite en rond) et, sous un certain
     plancher, elle INVENTE : « Oui. » rendait « with with with ». D'où ses
     garde-fous — plancher, anti-répétition, repli sur le passage ordinaire.

  B. L'AMORCE. Le contrat du moteur la déclarait, Whisper la recevait, et la
     chaîne ne la passait jamais : chaque morceau d'un tour était décodé
     comme s'il commençait une phrase.

Le moteur est DOUBLÉ : ce banc éprouve les décisions — quelle fenêtre, quand
se replier, quoi passer en contexte — pas la justesse de Whisper, qui se
mesure sur du son et dont les chiffres sont en tête de
`core/voix/moteurs/transcription.py`.

    python tests/etape29_flux.py
"""

import logging
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                               # noqa: E402

from core import config as cf                                    # noqa: E402
from core.voix import chaine as ch                               # noqa: E402
from core.voix import moteurs as mt                              # noqa: E402
from core.voix import rassemblement as ra                        # noqa: E402
from core.voix.moteurs import factice as fx                      # noqa: E402
from core.voix.moteurs import transcription as tr                # noqa: E402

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


MUET = logging.getLogger("banc.flux.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent


class Memoire(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        self.lignes.append((record.levelno, record.getMessage()))


def config(**reglages):
    c = cf.Config(racine=RACINE)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


# ----------------------------------------------------------------------------
# Le moteur doublé : ce que `Whisper` appelle de faster-whisper, et rien d'autre
# ----------------------------------------------------------------------------
FIN = 1000


class FauxJetons:
    eot = FIN
    sot_prev = 7

    def __init__(self):
        self.textes = {}

    def encode(self, texte):
        ids = [100 + len(self.textes)]
        self.textes[ids[0]] = texte
        return ids

    def decode(self, ids):
        return " ".join(self.textes.get(i, "") for i in ids).strip()


class FauxExtracteur:
    nb_max_frames = 3000

    def __call__(self, son):
        return np.zeros((80, len(son) // 160), dtype="float32")


class FauxModele:
    """`WhisperModel`, réduit à ce que le moteur en touche."""
    max_length = 448

    def __init__(self, jetons, texte="bonjour", score=-0.2, sans_parole=0.0,
                 leve=None):
        self.feature_extractor = FauxExtracteur()
        self.hf_tokenizer = None
        self.fenetres, self.invites, self.generes, self.ordinaires = [], [], [], []
        self._jetons, self.texte = jetons, texte
        self.score, self.sans_parole, self.leve = score, sans_parole, leve
        self.model = types.SimpleNamespace(is_multilingual=True,
                                           generate=self._generer)

    def encode(self, fenetre):
        self.fenetres.append(int(fenetre.shape[-1]))
        return "encodé"

    def get_prompt(self, jetons, precedents, without_timestamps=False):
        self.invites.append(list(precedents))
        return [1, 2, 3]

    def _generer(self, encode, invites, **reglages):
        if self.leve:
            raise self.leve
        self.generes.append(reglages)
        ids = self._jetons.encode(self.texte) if self.texte else []
        return [types.SimpleNamespace(sequences_ids=[ids + [FIN]],
                                      scores=[self.score],
                                      no_speech_prob=self.sans_parole)]

    def transcribe(self, son, **reglages):
        self.ordinaires.append(reglages)
        return iter([types.SimpleNamespace(text=" ordinaire ")]), None


def moteur(cfg, **modele):
    """Un `Whisper` SANS poids : on pose ce que son constructeur poserait."""
    jetons = FauxJetons()
    m = object.__new__(tr.Whisper)
    m.journal = logging.getLogger("banc.flux.moteur")
    m.journal.handlers[:] = []
    m.journal.propagate = False
    m.journal.setLevel(logging.DEBUG)
    m.memoire = Memoire()
    m.journal.addHandler(m.memoire)
    m.cfg, m.langue = cfg, "fr"
    m.model = FauxModele(jetons, **modele)
    m._tokenizer, m._supprimes = jetons, [5]
    m.passages = {"ajuste": 0, "repli": 0, "ordinaire": 0}
    return m


# Le filtre de parole de faster-whisper, doublé lui aussi : un signal de banc
# n'est pas de la voix, et c'est la DÉCISION d'après qu'on éprouve.
import faster_whisper.vad as _vad                                # noqa: E402

_vrai_filtre = _vad.get_speech_timestamps
_PAROLE = {"oui": True}


def _filtre(son, options=None, **_):
    return [{"start": 0, "end": len(son)}] if _PAROLE["oui"] else []


_vad.get_speech_timestamps = _filtre


def son(secondes):
    return np.full(int(secondes * mt.SR), 0.1, dtype="float32")


# ============================================================================
print("— A. Le réglage : déclaré, décoché par défaut, relu à chaque phrase —")
# ============================================================================
_champ = next((c for c in cf.SCHEMA if c.cle == "stt_fenetre_ajustee"), None) \
    if hasattr(cf, "SCHEMA") else None
if _champ is None:
    _src_cfg = (RACINE / "core" / "config.py").read_text(encoding="utf-8")
    cas("le réglage est déclaré au schéma",
        '_c("stt_fenetre_ajustee", "booleen"' in _src_cfg)
    _bloc = _src_cfg.split('_c("stt_fenetre_ajustee"', 1)[-1][:400]
    cas("… DÉCOCHÉ par défaut : ses chiffres viennent d'une voix de synthèse, "
        "et `config.py` a déjà payé cette leçon sur le faisceau",
        "False, VIF" in _bloc, detail=_bloc[:120])
else:
    cas("le réglage est déclaré au schéma", True)
    egal("… DÉCOCHÉ par défaut", _champ.defaut, False)

_c = config()
m = moteur(_c)
egal("décoché : le passage ordinaire, et lui seul", m.transcrire(son(3)),
     "ordinaire")
egal("… compté comme tel", m.passages,
     {"ajuste": 0, "repli": 0, "ordinaire": 1})
cas("… sans que l'encodeur ait été conduit à la main", not m.model.fenetres)
_c.ecrire("core.stt_fenetre_ajustee", True)
egal("coché EN SÉANCE, la phrase suivante passe par la fenêtre ajustée — "
     "sans recharger le moteur", m.transcrire(son(3)), "bonjour")
egal("… compté comme tel", m.passages,
     {"ajuste": 1, "repli": 0, "ordinaire": 1})

# ============================================================================
print("\n— B. La fenêtre : un plancher, puis le son et une seconde —")
# ============================================================================
cas("le plancher vaut au moins DIX secondes — mesuré : sans plancher, "
    "« Oui. » rendait « with with with » avec un score qui passait tous les "
    "seuils ; à huit, small et base tenaient mais le turbo ratait 15 "
    "réponses courtes sur 24, contre 6 à dix",
    tr.FENETRE_MIN_TRAMES >= 1000, detail=str(tr.FENETRE_MIN_TRAMES))
egal("la marge est d'une seconde : deux faisaient moins bien sur le son "
     "difficile", tr.MARGE_TRAMES, 100)
m = moteur(config(stt_fenetre_ajustee=True))
m.transcrire(son(0.5))
egal("un mot d'une demi-seconde reçoit le PLANCHER, pas une fenêtre à sa "
     "taille", m.model.fenetres[-1], tr.FENETRE_MIN_TRAMES)
m.transcrire(son(9.5))
egal("… et un son qui frôle le plancher le dépasse : le son ET sa seconde",
     m.model.fenetres[-1], 1050)
m.transcrire(son(12))
egal("douze secondes de son : treize de fenêtre", m.model.fenetres[-1], 1300)
m.transcrire(son(12.005))
cas("… et toujours un nombre PAIR de trames : la seconde convolution avance "
    "de deux en deux", m.model.fenetres[-1] % 2 == 0,
    detail=str(m.model.fenetres[-1]))
m.transcrire(son(24.9))
cas("… jamais au-delà de ce que le modèle connaît",
    m.model.fenetres[-1] <= 3000, detail=str(m.model.fenetres[-1]))
_avant = len(m.model.fenetres)
egal("au-delà de la durée mesurée, on ne s'y risque pas : le passage "
     "ordinaire sait glisser de fenêtre en fenêtre",
     m.transcrire(son(tr.AJUSTE_MAX_S + 1)), "ordinaire")
cas("… et l'encodeur n'a pas été dérangé", len(m.model.fenetres) == _avant)

# ============================================================================
print("\n— C. Les garde-fous du décodage —")
# ============================================================================
m = moteur(config(stt_fenetre_ajustee=True, stt_beam_size=3))
m.transcrire(son(3))
_r = m.model.generes[-1]
egal("l'anti-répétition part au décodeur — sans elle, 3 phrases sur 12 "
     "bouclaient", _r.get("no_repeat_ngram_size"), tr.ANTI_REPETITION)
egal("… le faisceau est celui du RÉGLAGE", _r.get("beam_size"), 3)
cas("… les jetons hors parole sont écartés, comme au passage ordinaire",
    _r.get("suppress_tokens") == [5] and _r.get("suppress_blank") is True)
cas("… et l'on demande le score ET la probabilité de silence : ce sont eux "
    "qui disent « douteux »",
    _r.get("return_scores") is True and _r.get("return_no_speech_prob") is True)
egal("les seuils du doute sont ceux de faster-whisper, pas un second jeu",
     (tr.SEUIL_COMPRESSION, tr.SEUIL_LOGPROB, tr.SEUIL_SANS_PAROLE),
     (2.4, -1.0, 0.6))

# ============================================================================
print("\n— D. Le doute renvoie au passage ordinaire, et le DIT —")
# ============================================================================
for _titre, _reglages in (
        # −2,0 rendu pour un jeton et la fin de texte : la moyenne vaut
        # −2,0 × 2 / 3 = −1,33, sous le seuil. (−1,4 donnait −0,93 : au-dessus.)
        ("un score trop bas", dict(score=-2.0)),
        ("un texte qui se répète",
         dict(texte="non attends en fait " * 30)),
        ("rien d'écrit alors que la détection voit de la parole",
         dict(texte=""))):
    m = moteur(config(stt_fenetre_ajustee=True), **_reglages)
    egal(f"{_titre} : on ne rend pas ce texte-là", m.transcrire(son(3)),
         "ordinaire")
    egal("… compté en REPLI", m.passages["repli"], 1)
    cas("… et le journal dit pourquoi",
        any("passage ordinaire" in t for _, t in m.memoire.lignes),
        detail=str(m.memoire.lignes))

m = moteur(config(stt_fenetre_ajustee=True),
           leve=RuntimeError("faster-whisper a changé"))
egal("le moteur qui change de forme ne fait pas perdre une parole",
     m.transcrire(son(3)), "ordinaire")
cas("… c'est un AVERTISSEMENT : ce chemin conduit le moteur par ses "
    "entrailles, et il faut le savoir le jour où elles bougent",
    any(n >= logging.WARNING and "indisponible" in t
        for n, t in m.memoire.lignes), detail=str(m.memoire.lignes))

# ============================================================================
print("\n— E. Ce qui n'est pas de la parole ne rend RIEN —")
# ============================================================================
# La zone grise de l'écouteur compte là-dessus : « un vrai mot ressort en
# texte, une toux ressort vide ».
_PAROLE["oui"] = False
m = moteur(config(stt_fenetre_ajustee=True))
egal("aucune zone de parole : texte vide", m.transcrire(son(2)), "")
cas("… sans décodage", not m.model.generes and not m.model.fenetres)
cas("… et SANS repli : le passage ordinaire rendrait vide lui aussi, le "
    "payer ne servirait à rien", not m.model.ordinaires)
egal("un son vide non plus", m.transcrire(np.zeros(0, dtype="float32")), "")
_PAROLE["oui"] = True

# ============================================================================
print("\n— F. L'amorce : le moteur la reçoit, des deux côtés —")
# ============================================================================
m = moteur(config(stt_fenetre_ajustee=True))
m.transcrire(son(3), amorce="  le début du tour  ")
cas("fenêtre ajustée : l'amorce devient les jetons PRÉCÉDENTS de l'invite",
    len(m.model.invites[-1]) == 1
    and m._tokenizer.textes[m.model.invites[-1][0]] == " le début du tour",
    detail=str(m._tokenizer.textes))
m.transcrire(son(3))
egal("… et sans amorce, aucun jeton précédent", m.model.invites[-1], [])
m = moteur(config())
m.transcrire(son(3), amorce="le début du tour")
egal("passage ordinaire : elle part en `initial_prompt`",
     m.model.ordinaires[-1].get("initial_prompt"), "le début du tour")
cas("… avec le filtre de parole, comme toujours",
    m.model.ordinaires[-1].get("vad_filter") is True)

# ============================================================================
print("\n— G. La chaîne PASSE ce que le tour a déjà décodé —")
# ============================================================================
_vus = []
r = ra.Rassembleur(_vus.append, delai_s=3.0, journal=MUET)
egal("rien n'attend : pas de contexte", r.texte_en_attente(), "")
r.accueillir(ch.Phrase(texte="Je voudrais un résumé du document",
                       locuteur="gauthier"))
egal("un morceau retenu EST le contexte du suivant", r.texte_en_attente(),
     "Je voudrais un résumé du document")
r.accueillir(ch.Phrase(texte="que je t'ai envoyé", locuteur="gauthier"))
egal("… et deux morceaux rassemblés aussi", r.texte_en_attente(),
     "Je voudrais un résumé du document que je t'ai envoyé")
r.battre(occupe=False, silence_s=10.0)
cas("le tour est parti", len(_vus) == 1)
egal("… et l'amorce avec lui : ce qui a été dit au modèle ne teinte pas ce "
     "qu'on lui dira", r.texte_en_attente(), "")

stt = fx.TranscriptionFactice(["la suite", "autre chose", "et puis",
                               "encore"])
k = ch.Chaine(config(), transcription=stt, journal=MUET)
k._transcrire(son(1))
egal("la chaîne, rien en attente : amorce vide", stt.appels[-1][1], "")
k.rassembleur.accueillir(ch.Phrase(texte="Ouvre le fichier des gardes",
                                   locuteur="gauthier"))
k._transcrire(son(1))
egal("… un morceau en attente : il part en amorce du suivant",
     stt.appels[-1][1], "Ouvre le fichier des gardes")
_long = " ".join(f"mot{i}" for i in range(200))
k.rassembleur.oublier()
k.rassembleur.accueillir(ch.Phrase(texte=_long, locuteur="gauthier"))
k._transcrire(son(1))
_a = stt.appels[-1][1]
cas("un long tour ne donne que sa FIN : le décodeur paie chaque jeton "
    "d'amorce", 0 < len(_a) <= ch.AMORCE_SIGNES, detail=str(len(_a)))
cas("… la vraie fin", _long.endswith(_a), detail=_a[-30:])
cas("… qui repart d'un MOT ENTIER", _a.split()[0] in _long.split(),
    detail=_a[:20])


class _RassembleurQuiTombe:
    def texte_en_attente(self):
        raise RuntimeError("verrou perdu")


k.rassembleur = _RassembleurQuiTombe()
egal("un contexte illisible ne fait pas perdre une parole : on transcrit "
     "sans lui", k._transcrire(son(1)), "encore")
egal("… amorce vide", stt.appels[-1][1], "")



class _MoteurDAvant:
    """Un moteur écrit AVANT l'amorce : il ne connaît qu'`audio`."""
    nom = "d-avant"

    def __init__(self):
        self.appels = 0

    def transcrire(self, audio):
        self.appels += 1
        return "transcrit quand même"


_vieux = _MoteurDAvant()
_journal = logging.getLogger("banc.flux.chaine")
_journal.handlers[:] = []
_journal.propagate = False
_journal.setLevel(logging.DEBUG)
_memoire = Memoire()
_journal.addHandler(_memoire)
k = ch.Chaine(config(), transcription=_vieux, journal=_journal)
k.rassembleur.accueillir(ch.Phrase(texte="un début", locuteur="gauthier"))
egal("un moteur qui ne prend PAS d'amorce transcrit quand même : lui passer "
     "un argument qu'il ignore lèverait à chaque phrase",
     k._transcrire(son(1)), "transcrit quand même")
k._transcrire(son(1))
egal("… à chaque fois", _vieux.appels, 2)
egal("… et le journal le dit UNE fois, pas à chaque phrase",
     sum("ne prend pas d'amorce" in t for _, t in _memoire.lignes), 1)

_src_ch = (RACINE / "core" / "voix" / "chaine.py").read_text(encoding="utf-8")
cas("le moteur qui la prend la reçoit — c'était le branchement manquant",
    "m.transcrire(audio, amorce=self._amorce())" in _src_ch)

# ============================================================================
print("\n— H. On ne redécode pas ce qui n'a pas changé —")
# ============================================================================
# MESURÉ le 2026-09-29 : une phrase jugée inachevée, puis plus rien — la
# personne avait fini. Whisper repassait TROIS fois sur le même son, une fois
# à chaque échéance et une fois à la fermeture. La clé du cache était la
# longueur du tampon, que le silence allonge.
from core.voix import micro as mi                                # noqa: E402

_TRAME = np.full(mt.TRAME, 0.1, dtype="float32")


def _trames(ms):
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


def _ecoute(probas, textes, fins, **reglages):
    reglages = dict(dict(silence_ms=700, eou_patience_ms=1500,
                         eou_max_prolongations=2, min_speech_ms=400),
                    **reglages)
    vad = fx.EcouteFactice(list(probas))
    stt = fx.TranscriptionFactice(list(textes))
    eou = fx.FinDeTourFactice(list(fins))
    e = mi.Ecouteur(config(**reglages), vad,
                    transcrire=lambda a: stt.transcrire(a),
                    fin_de_tour=lambda t: eou.probabilite(t), journal=MUET)
    segments = []
    for _ in range(len(probas)):
        s = e.trame(_TRAME)
        if s is not None:
            segments.append(s)
    return segments, stt, eou


_phrase = [0.9] * _trames(2000)
_long_silence = [0.0] * _trames(9000)

_s, _stt, _eou = _ecoute(_phrase + _long_silence, ["et ensuite"] * 5,
                         [0.0, 0.0, 0.0])
egal("jugée inachevée, puis plus rien : Whisper n'a décodé qu'UNE fois — la "
     "personne attend déjà, on ne lui fait pas payer en plus de réapprendre "
     "son propre texte", len(_stt.appels), 1)
egal("… le détecteur, lui, a été reconsulté à chaque échéance : c'est la "
     "patience qui se renouvelle", len(_eou.vus), 2)
egal("… et le segment porte le texte retenu", [x.texte for x in _s],
     ["et ensuite"])
cas("… marqué PROLONGÉ", bool(_s) and _s[0].prolonge)

_s, _stt, _eou = _ecoute(
    _phrase + [0.0] * _trames(1000) + [0.9] * _trames(1500) + _long_silence,
    ["et ensuite", "et ensuite il faudrait l'envoyer"], [0.0, 0.9])
egal("jugée inachevée, puis la personne REPREND : là il faut redécoder, et "
     "on le fait", len(_stt.appels), 2)
egal("… le segment porte le texte ENTIER, pas celui d'avant la reprise",
     [x.texte for x in _s], ["et ensuite il faudrait l'envoyer"])

_s, _stt, _eou = _ecoute(_phrase + _long_silence, ["c'est fini"] * 3, [0.9])
egal("jugée finie du premier coup : un seul décodage, comme avant",
     len(_stt.appels), 1)

_s, _stt, _eou = _ecoute(
    _phrase + _long_silence + _phrase + _long_silence,
    ["la première", "la seconde"], [0.0, 0.0, 0.0, 0.9, 0.9],)
egal("deux phrases de MÊME durée : la seconde ne reçoit pas le texte de la "
     "première — la clé est un nombre de trames de parole, et deux phrases "
     "peuvent en compter autant", [x.texte for x in _s],
     ["la première", "la seconde"])
egal("… deux décodages, un par phrase", len(_stt.appels), 2)

_s, _stt, _eou = _ecoute(_phrase + _long_silence, ["sans détecteur"] * 3, [],
                         use_turn_detector=False)
egal("sans détecteur : un décodage, à la fermeture", len(_stt.appels), 1)
egal("… et personne n'a été consulté", _eou.vus, [])

# ============================================================================
print("\n— I. L'indice des TOKENS FAIBLES : ce que le moteur mesure —")
# ============================================================================
# Prévu de longue date (`docs/flux_des_chunks.md`, « seuil à mesurer ») et
# jamais posé. Quelqu'un qui s'arrête au milieu d'un groupe de mots laisse
# une fin que le décodeur écrit sans y croire.


def moteur_aligne(probas, texte="une phrase qui se termine ici.", **cfg):
    m = moteur(config(stt_fenetre_ajustee=True, **cfg), texte=texte)
    m.alignements = []

    def aligner(encode, sot, jetons_, trames_):
        m.alignements.append((list(jetons_[0]), list(trames_)))
        if isinstance(probas, Exception):
            raise probas
        return [types.SimpleNamespace(text_token_probs=list(probas))]

    m.model.model.align = aligner
    m._tokenizer.sot_sequence = (1, 2, 3)
    return m


_CORPS = [0.98, 0.97, 0.99, 0.96, 0.98]
m = moteur_aligne(_CORPS + [0.95, 0.47, 0.49, 0.96] + [0.85])
m.transcrire(son(3))
cas("la chute est la médiane du corps moins le plus faible des quatre "
    "derniers jetons — 0,98 − 0,47",
    m.derniere_chute is not None and abs(m.derniere_chute - 0.51) < 1e-6,
    detail=str(m.derniere_chute))
cas("… le point final que Whisper pose n'en fait pas partie : il ne dit "
    "rien de la PAROLE", m.derniere_chute is not None
    and abs(m.derniere_chute - (0.98 - 0.47)) < 1e-6)
m = moteur_aligne(_CORPS + [0.97, 0.96, 0.98, 0.97] + [0.9])
m.transcrire(son(3))
cas("une phrase dite d'une traite ne chute pas",
    m.derniere_chute is not None and m.derniere_chute < 0.05,
    detail=str(m.derniere_chute))
m = moteur_aligne([0.6, 0.7, 0.8] + [0.62, 0.58, 0.61, 0.6] + [0.7])
m.transcrire(son(3))
cas("UNE CHUTE, PAS UN NIVEAU : dans le bruit aucun jeton n'est sûr, et la "
    "phrase n'en est pas moins finie — un seuil absolu retenait 15 phrases "
    "finies sur 40", m.derniere_chute is not None
    and m.derniere_chute < 0.2, detail=str(m.derniere_chute))
m = moteur_aligne([0.9, 0.3] + [0.5], texte="oui vas-y.")
m.transcrire(son(1))
egal("une réponse courte ne rend RIEN : sous sept jetons il n'y a pas de "
     "« reste » à quoi comparer la fin", m.derniere_chute, None)
m = moteur_aligne(_CORPS + [0.95, 0.2, 0.3, 0.9, 0.8], chute_fin_de_phrase=0)
m.transcrire(son(3))
egal("le réglage à ZÉRO éteint l'indice", m.derniere_chute, None)
egal("… et l'on ne paie pas l'alignement", m.alignements, [])
m = moteur_aligne(RuntimeError("alignement impossible"))
egal("un alignement qui tombe ne fait pas perdre une parole",
     m.transcrire(son(3)), "une phrase qui se termine ici.")
egal("… l'indice se tait", m.derniere_chute, None)
m = moteur_aligne(_CORPS + [0.95, 0.2, 0.3, 0.9, 0.8])
m.transcrire(son(3))
_premiere = m.derniere_chute
m.model.texte = ""
m.transcrire(son(3))                      # douteux → passage ordinaire
cas("la chute décrit CE passage : celle du précédent ne déteint pas sur un "
    "texte qu'on n'a pas mesuré", _premiere is not None
    and m.derniere_chute is None, detail=f"{_premiere} puis {m.derniere_chute}")
egal("le défaut du schéma est celui du code — deux copies d'un même chiffre "
     "finissent par diverger",
     float(next(c for c in __import__("re").findall(
         r'_c\("chute_fin_de_phrase".*?, ([0-9.]+), VIF',
         (RACINE / "core" / "config.py").read_text(encoding="utf-8"),
         flags=__import__("re").S))), mt.CHUTE_DEFAUT)

# ============================================================================
print("\n— J. Trois indices, DANS CET ORDRE, et le détecteur en dernier —")
# ============================================================================
# ① les « … » de Whisper, ② la chute des derniers jetons, ③ le détecteur.
# Les deux premiers sont gratuits : ils suffisent à retenir une hésitation
# sur un poste qui n'a pas la mémoire de charger le détecteur.


def ecoute_indices(textes, fins=(), **reglages):
    reglages = dict(dict(silence_ms=700, eou_patience_ms=1500,
                         eou_max_prolongations=2, min_speech_ms=400),
                    **reglages)
    rendus = list(textes)
    appels = []

    def transcrire(audio):
        appels.append(len(audio))
        return rendus.pop(0) if rendus else mi.Texte("")

    eou = fx.FinDeTourFactice(list(fins))
    probas = _phrase + _long_silence
    j = logging.getLogger("banc.flux.indices")
    j.handlers[:] = []
    j.propagate = False
    j.setLevel(logging.DEBUG)
    memoire = Memoire()
    j.addHandler(memoire)
    e = mi.Ecouteur(config(**reglages), fx.EcouteFactice(list(probas)),
                    transcrire=transcrire,
                    fin_de_tour=lambda t: eou.probabilite(t), journal=j)
    segments = [s for s in (e.trame(_TRAME) for _ in range(len(probas)))
                if s is not None]
    return segments, appels, eou, [t for _, t in memoire.lignes]


_s, _a, _eou, _j = ecoute_indices([mi.Texte("et ensuite il faudrait…")],
                                  use_turn_detector=False)
egal("① les « … », SANS détecteur : le segment est prolongé",
     [x.prolonge for x in _s], [True])
egal("… en un seul décodage", len(_a), 1)
cas("… et le journal dit pourquoi",
    any("points de suspension" in t for t in _j), detail=str(_j))

_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("je voudrais un résumé du document quai.", chute=0.62)],
    use_turn_detector=False)
egal("② la chute au-dessus du seuil, SANS détecteur : prolongé",
     [x.prolonge for x in _s], [True])
egal("… le segment PORTE son doute, pour le scellement",
     [x.chute for x in _s], [0.62])
cas("… et le journal donne les deux chiffres",
    any("0.62" in t and "0.50" in t for t in _j), detail=str(_j))

_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("c'est tout pour aujourd'hui.", chute=0.12)],
    use_turn_detector=False)
egal("une chute SOUS le seuil ne retient rien", [x.prolonge for x in _s],
     [False])
_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("je voudrais un résumé du document quai.", chute=0.62)],
    use_turn_detector=False, chute_fin_de_phrase=0)
egal("le réglage à zéro éteint l'indice à l'écoute aussi",
     [x.prolonge for x in _s], [False])
_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("je voudrais un résumé du document quai.", chute=0.62)],
    use_turn_detector=False, chute_fin_de_phrase=0.7)
egal("… et il se RÈGLE : à 0,70, une chute de 0,62 ne retient plus",
     [x.prolonge for x in _s], [False])

_s, _a, _eou, _j = ecoute_indices([mi.Texte("et ensuite il faudrait…")],
                                  fins=[0.9, 0.9, 0.9])
egal("les « … » répondent AVANT le détecteur, qui n'est pas dérangé",
     _eou.vus, [])
_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("un résumé du document quai.", chute=0.62)],
    fins=[0.9, 0.9, 0.9])
egal("… la chute aussi", _eou.vus, [])
_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("et ensuite il faudrait", chute=0.05)], fins=[0.0, 0.0, 0.0])
egal("③ ni points ni chute : le détecteur est le DERNIER filet, et il "
     "retient", [x.prolonge for x in _s], [True])
cas("… il a bien été consulté", len(_eou.vus) >= 1)
_s, _a, _eou, _j = ecoute_indices(
    [mi.Texte("c'est tout pour aujourd'hui.", chute=0.05)], fins=[0.9])
egal("aucun des trois ne retient : la phrase part à la première échéance",
     [x.prolonge for x in _s], [False])
egal("… en un décodage, celui de l'échéance", len(_a), 1)
_s, _a, _eou, _j = ecoute_indices(["un texte nu, sans doute mesuré"],
                                  use_turn_detector=False)
egal("un moteur qui ne mesure rien rend du texte nu : l'indice se tait, "
     "rien ne casse", [(x.texte, x.chute, x.prolonge) for x in _s],
     [("un texte nu, sans doute mesuré", None, False)])

# Le scellement lit les mêmes indices, dans le même ordre.
k = ch.Chaine(config(), journal=MUET)
egal("au scellement : les « … » retiennent",
     k._phrase_inachevee("et ensuite…"), True)
egal("… la chute au-dessus du seuil aussi",
     k._phrase_inachevee("un résumé du document quai.", 0.62), True)
egal("… portée par le TEXTE quand personne ne la passe",
     k._phrase_inachevee(mi.Texte("du document quai.", chute=0.62)), True)
egal("… sous le seuil, non", k._phrase_inachevee("c'est tout.", 0.1), False)
k.cfg.ecrire("core.chute_fin_de_phrase", 0)
egal("… et éteinte, non plus",
     k._phrase_inachevee("un résumé du document quai.", 0.62), False)


class _MoteurQuiDoute:
    nom = "qui-doute"

    def __init__(self):
        self.derniere_chute = None

    def transcrire(self, audio, amorce=""):
        self.derniere_chute = 0.58
        return "du document quai."


k = ch.Chaine(config(), transcription=_MoteurQuiDoute(), journal=MUET)
_t = k._transcrire(son(1))
egal("la chaîne rend le texte ET le doute que le moteur vient de poser",
     (str(_t), getattr(_t, "chute", None)), ("du document quai.", 0.58))

# Le filtre de parole de faster-whisper, rendu à lui-même.
_vad.get_speech_timestamps = _vrai_filtre

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 29 : tout est vert.")
