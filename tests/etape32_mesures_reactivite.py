#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""Acceptation des MESURES DE RÉACTIVITÉ — étape 32.

`docs/briefing_envoi_speculatif.md`, § 6 (les horodatages) et § 4.1
(l'événement dans l'écouteur). **Étapes 1 et 2 seulement.**

Ce banc tient une promesse unique, et c'est la plus importante de l'étape :

    TOUT CE QUI EST AJOUTÉ OBSERVE ET JOURNALISE. RIEN NE DÉCIDE.

D'où la forme des critères. On n'éprouve pas « le code appelle bien telle
fonction » — un banc qui cherche un nom dans une source rougit sur le
commentaire qui l'explique (`REPRISE.md` § 4.2). On éprouve deux choses
mesurables :

  ① les instants et les compteurs ARRIVENT au journal, avec le bon zéro, et
     sans jamais un signe de ce qui a été dit ;
  ② la capture se comporte EXACTEMENT comme avant — mêmes segments, aux mêmes
     trames, avec ou sans le réglage.

Le second est le seul qui compte vraiment. Un instrument qui change ce qu'il
mesure ne mesure rien, et ici il coûterait une parole.

    python tests/etape32_mesures_reactivite.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                               # noqa: E402

from core import config as cf                                    # noqa: E402
from core import contrats as ct                                  # noqa: E402
from core import orchestrateur as orc                            # noqa: E402
from core.voix import chaine as ch                               # noqa: E402
from core.voix import lecteur as lc                              # noqa: E402
from core.voix import micro as mi                                # noqa: E402
from core.voix import moteurs as mt                              # noqa: E402
from core.voix.moteurs import factice as fx                      # noqa: E402

# L'INSTRUMENT PEUT NE PAS EXISTER ENCORE, et c'est un critère, pas un
# plantage. Un banc qui tombe à l'import ne dit pas CE QUI manque : il dit
# seulement qu'il n'a pas pu commencer.
try:
    from core import reactivite as rea
except Exception as _e:                                          # noqa: BLE001
    rea = None
    _POURQUOI_PAS = f"{type(_e).__name__} : {_e}"
else:
    _POURQUOI_PAS = ""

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


RACINE = Path(__file__).resolve().parent.parent
MUET = logging.getLogger("etape32.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

TRAME_SON = np.full(mt.TRAME, 0.1, dtype="float32")


class TraceFactice:
    """Juste ce que le chronomètre demande d'un journal de session."""

    def __init__(self, leve=False):
        self.lignes = []
        self.leve = leve

    def tracer(self, quoi, **champs):
        if self.leve:
            raise RuntimeError("le disque est plein")
        self.lignes.append((quoi, dict(champs)))
        return True

    @property
    def dernière(self):
        return self.lignes[-1][1] if self.lignes else {}


class Horloge:
    """Une horloge qu'on avance à la main : les instants s'éprouvent, ils ne
    s'attendent pas."""

    def __init__(self, t=0.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += float(s)
        return self.t


def config(**reglages):
    c = cf.Config()
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


# ============================================================================
print("— A. Le réglage de la pause, déclaré et vif —")
# ============================================================================
# Un réglage non déclaré n'existe pas pour l'utilisateur : il ne s'affiche pas,
# il ne se sauvegarde pas, et le relire ne rend que son défaut en dur. C'est
# le défaut qui a rendu « Attendre la fin de ma phrase » inopérante pendant des
# semaines, pris par l'autre bout.
_champ = cf.SCHEMA_PAR_CLE.get("speculation_ms")
cas("la durée de pause qui déclenche l'observation est un réglage déclaré, "
    "pas un nombre caché dans le code", _champ is not None)
egal("… elle se compte en millisecondes entières",
     (_champ or {}).get("type"), "entier")
egal("… une seconde par défaut — la valeur tranchée au § 3 du briefing",
     (_champ or {}).get("defaut"), 1000)
egal("… et elle est VIVE : la régler en séance doit mordre tout de suite, "
     "sinon on ne peut pas la mesurer", (_champ or {}).get("regime"), cf.VIF)

# ============================================================================
print("\n— B. Le chronomètre du tour : des instants, et rien d'autre —")
# ============================================================================


def chrono(trace=None, h=None):
    if rea is None:
        return None
    return rea.Chronometre(trace=trace, horloge=h or Horloge(),
                           journal=MUET)


if rea is None:
    cas("l'instrument des mesures de réactivité existe", False,
        detail=_POURQUOI_PAS)
else:
    cas("l'instrument des mesures de réactivité existe", True)

    # -- B-1. Le zéro est le DERNIER MOT, pas l'envoi -----------------------
    # « Le gain attendu est t_premier_son(après) − t_premier_son(avant) »
    # (§ 6). Ce gain ne se lit que depuis un zéro commun aux deux séances, et
    # le seul zéro que l'utilisateur VIT est l'instant où il a fini de parler.
    # Compté depuis l'envoi, on mesurerait le modèle et l'on perdrait
    # précisément la part qu'on cherche à réduire : l'attente de la capture.
    _h = Horloge(100.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.parole_finie(2.5)          # le silence a tenu 2,5 s à l'écoute
    _h.avancer(0.4)
    _k.envoi()
    _h.avancer(1.2)
    _k.premier_token()
    _h.avancer(0.6)
    _k.premier_son()
    _k.fini()
    _l = _tr.dernière
    egal("une seule ligne pour un tour — pas une par instant", len(_tr.lignes), 1)
    egal("le dernier mot est le zéro", _l.get("t_fin_parole"), 0)
    egal("… la confirmation porte le silence réel, celui que l'écoute a "
         "compté", _l.get("t_confirmation"), 2500)
    egal("… l'envoi dit ce que l'application a mis à faire partir la phrase",
         _l.get("t_envoi"), 2900)
    egal("… le premier jeton dit ce que le modèle a mis à commencer",
         _l.get("t_premier_token"), 4100)
    egal("… et le premier son dit ce que l'utilisateur a VRAIMENT attendu "
         "depuis son dernier mot", _l.get("t_premier_son"), 4700)

    # -- B-2. Ce qui n'est pas arrivé ne vaut pas zéro ----------------------
    # « Je n'ai pas regardé » ≠ « il n'y a rien » (REPRISE.md § 4.5). Un tour
    # muet qui annoncerait 0 ms de latence serait la meilleure mesure du
    # relevé — et elle serait fausse.
    _h = Horloge(10.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.parole_finie(1.0)
    _h.avancer(0.2)
    _k.envoi()
    _k.fini()
    _l = _tr.dernière
    cas("un tour sans un son ne prétend pas avoir sonné à l'instant zéro",
        _l.get("t_premier_son") is None, detail=repr(_l.get("t_premier_son")))
    cas("… ni avoir reçu un jeton",
        _l.get("t_premier_token") is None)

    # -- B-3. Jamais de contenu ---------------------------------------------
    # `core.journal_contenu` est DÉCOCHÉ sur ce poste, et ces lignes-ci
    # s'écrivent quoi qu'il arrive : elles n'ont donc pas le droit de porter un
    # signe de ce qui a été dit. Le critère ne cherche pas une absence — il
    # vérifie que chaque champ ne peut être QU'un nombre ou un mot du
    # vocabulaire de l'instrument.
    _tr = TraceFactice()
    _k = chrono(_tr, Horloge())
    _k.parole_finie(1.0)
    _k.envoi()
    _k.premier_token()
    _k.premier_son()
    _k.compter("envois_anticipes")
    _k.fini()
    _quoi, _l = _tr.lignes[-1]
    egal("la ligne se nomme, pour se retrouver dans le journal", _quoi,
         "reactivite")
    _attendus = set(rea.INSTANTS) | set(rea.COMPTEURS) | {"depuis", "clos"}
    egal("… elle ne porte QUE les champs déclarés", set(_l), _attendus)
    _suspects = [(c, v) for c, v in _l.items()
                 if c in rea.INSTANTS or c in rea.COMPTEURS
                 if not (v is None or isinstance(v, (int, float)))]
    cas("… les instants et les compteurs sont des NOMBRES : aucun signe de ce "
        "qui a été dit ne peut s'y glisser", not _suspects, detail=repr(_suspects))
    cas("… et les deux champs de mots ne prennent que des valeurs de "
        "l'instrument, jamais une phrase de l'utilisateur",
        _l.get("depuis") in rea.INSTANTS and _l.get("clos") in rea.CLOS,
        detail=f"{_l.get('depuis')!r} / {_l.get('clos')!r}")

    # -- B-4. Le journal ne fait jamais tomber la séance --------------------
    _tr = TraceFactice(leve=True)
    _k = chrono(_tr, Horloge())
    _ennui = ""
    try:
        _k.parole_finie(1.0)
        _k.envoi()
        _k.premier_token()
        _k.premier_son()
        _k.compter("reprises")
        _k.fini()
    except Exception as e:                                   # noqa: BLE001
        _ennui = f"{type(e).__name__} : {e}"
    egal("un journal qui tombe ne coûte pas la séance qu'il observe", _ennui, "")
    _ennui = ""
    try:
        chrono(None, Horloge()).fini()
    except Exception as e:                                   # noqa: BLE001
        _ennui = f"{type(e).__name__} : {e}"
    egal("… et l'absence de journal est une réponse, pas une panne", _ennui, "")

    # -- B-5. Un tour ne mange pas la mesure du précédent -------------------
    # Deux phrases rapprochées mettent le second message en attente pendant que
    # le premier vole. Si le chronomètre repartait à zéro sans rien dire, la
    # séance de référence perdrait en silence ses tours les plus intéressants —
    # ceux où la personne a dû reparler.
    _h = Horloge(0.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.parole_finie(1.0)
    _k.envoi()
    _h.avancer(5.0)
    _k.parole_finie(1.0)
    _k.envoi()
    _k.fini()
    egal("un message parti avant la fin du précédent laisse DEUX lignes",
         len(_tr.lignes), 2)
    egal("… et la première dit pourquoi elle s'est close ainsi",
         _tr.lignes[0][1].get("clos"), rea.CLOS_DOUBLE)

    # -- B-6. Les compteurs de l'étape 2 voyagent avec le tour --------------
    _tr = TraceFactice()
    _k = chrono(_tr, Horloge())
    _k.compter("envois_anticipes")
    _k.compter("envois_anticipes")
    _k.compter("reprises")
    _k.parole_finie(1.0)
    _k.envoi()
    _k.fini()
    _l = _tr.dernière
    egal("ce qui a été compté PENDANT que la personne parlait part avec son "
         "tour", _l.get("envois_anticipes"), 2)
    egal("… y compris les reprises de parole", _l.get("reprises"), 1)
    _tr2 = TraceFactice()
    _k2 = chrono(_tr2, Horloge())
    _k2.parole_finie(1.0)
    _k2.envoi()
    _k2.fini()
    egal("… et le tour suivant repart de zéro : un compteur qui s'accumule "
         "d'un tour sur l'autre ne mesure plus rien",
         _tr2.dernière.get("envois_anticipes"), 0)

    # -- B-7. Un compteur inconnu ne casse rien -----------------------------
    _ennui = ""
    try:
        _k = chrono(TraceFactice(), Horloge())
        _k.compter("une_mesure_qui_n_existe_pas")
        _k.parole_finie(1.0)
        _k.envoi()
        _k.fini()
    except Exception as e:                                   # noqa: BLE001
        _ennui = f"{type(e).__name__} : {e}"
    egal("un compteur mal nommé ne fait pas tomber la mesure", _ennui, "")

# ============================================================================
print("\n— C. L'événement de pause : il observe, il ne ferme rien —")
# ============================================================================
# § 4.1. À `speculation_ms` de silence, UNE SEULE FOIS par pause, l'écouteur
# annonce ce qui a été parlé depuis le dernier événement — et le segment
# continue de vivre exactement comme avant.


def ecouteur(suite, *, speculation_ms=1000, silence_ms=2500, hameçons=True,
             transcrire=None, leve=False):
    """Un écouteur conduit à la trame, sans carte son ni chaîne."""
    tires, reprises = [], []

    def anticipe(audio, depuis, jusqu_a):
        if leve:
            raise RuntimeError("l'observateur a mal tourné")
        tires.append((len(audio), depuis, jusqu_a))

    def reprise():
        if leve:
            raise RuntimeError("l'observateur a mal tourné")
        reprises.append(len(tires))

    kw = {}
    if hameçons:
        kw = dict(sur_envoi_anticipe=anticipe, sur_reprise=reprise)
    ec = mi.Ecouteur(
        config(speculation_ms=speculation_ms, silence_ms=silence_ms,
               min_speech_ms=400, min_speech_hard_ms=150,
               use_turn_detector=False, vad_threshold=0.5),
        fx.EcouteFactice(list(suite), defaut=0.0),
        transcrire=transcrire, journal=MUET, **kw)
    segments = []
    for i, _p in enumerate(suite):
        seg = ec.trame(TRAME_SON)
        if seg is not None:
            segments.append((i, seg.verdict, seg.ms_parole, seg.texte))
    return ec, tires, reprises, segments


def suite(*morceaux):
    """`suite(('p', 40), ('s', 47))` → 40 trames de parole, 47 de silence."""
    s = []
    for genre, n in morceaux:
        s += [0.9 if genre == "p" else 0.0] * n
    return s


# Une seconde de pause = 31 trames de 32 ms ; 2,5 s de silence de fin = 78.
PAUSE = max(1, 1000 * mt.SR // 1000 // mt.TRAME)
FIN = max(1, 2500 * mt.SR // 1000 // mt.TRAME)
cas("la pause observée tient dans le silence de fin de phrase — sinon "
    "l'événement ne pourrait jamais tirer avant la fermeture", PAUSE < FIN,
    detail=f"{PAUSE} trames contre {FIN}")

# -- C-1. Une phrase d'un seul tenant ----------------------------------------
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 120)))
egal("une phrase dite d'un trait : UN seul événement, à la seconde de pause",
     len(_tires), 1)
egal("… et aucune reprise de parole", len(_reprises), 0)
if _tires:
    _long, _depuis, _jusqu = _tires[0]
    egal("… il part du début du segment", _depuis, 0)
    cas("… il s'arrête au DERNIER MOT, pas au bout de la pause : la seconde de "
        "silence n'est pas de la parole à transcrire",
        _jusqu == 49, detail=f"jusqu_a={_jusqu}")
    egal("… et l'audio annoncé est exactement celui de ces bornes",
         _long, (_jusqu - _depuis) * mt.TRAME)
egal("… la phrase se ferme quand même, et une seule fois", len(_segs), 1)

# -- C-2. L'événement ne ferme rien ------------------------------------------
# C'est LA garantie de l'étape : « sans fermer le segment ». Un événement qui
# refermerait vaudrait exactement le défaut qu'on a passé un mois à corriger.
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", PAUSE + 2)))
egal("l'événement a tiré", len(_tires), 1)
cas("… et pourtant le segment est TOUJOURS OUVERT : la personne parle encore, "
    "du point de vue de la capture", _ec.parle)
egal("… rien n'a été rendu au fil de travail", len(_segs), 0)

# -- C-3. Une reprise à une seconde et demie ---------------------------------
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 47), ("p", 40), ("s", 120)))
egal("la parole reprise après la pause : deux événements", len(_tires), 2)
egal("… et UNE reprise entre les deux", len(_reprises), 1)
if len(_tires) == 2:
    egal("… la reprise est annoncée APRÈS le premier événement, jamais avant",
         _reprises[0], 1)
    _a, _b = _tires[0], _tires[1]
    cas("… et le second morceau ne recouvre pas le premier : rien ne sera dit "
        "deux fois au modèle", _b[1] >= _a[2],
        detail=f"premier [{_a[1]}, {_a[2]}) · second [{_b[1]}, {_b[2]})")
    cas("… il reprend exactement là où l'autre s'était arrêté — aucune parole "
        "ne tombe dans l'intervalle", _b[1] == _a[2],
        detail=f"{_b[1]} contre {_a[2]}")
egal("… et la phrase n'a toujours formé qu'UN segment", len(_segs), 1)

# -- C-4. Trois reprises dans la même phrase ---------------------------------
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 47), ("p", 40), ("s", 47),
          ("p", 40), ("s", 47), ("p", 40), ("s", 120)))
egal("trois hésitations : trois reprises", len(_reprises), 3)
egal("… et quatre morceaux annoncés — un par pause", len(_tires), 4)
_bornes = [(d, j) for _n, d, j in _tires]
cas("… qui se suivent sans trou ni recouvrement, dans l'ordre de la parole",
    all(_bornes[i][1] == _bornes[i + 1][0] for i in range(len(_bornes) - 1))
    and all(d < j for d, j in _bornes), detail=repr(_bornes))
egal("… une seule fois par pause, jamais deux", len(_tires), len(_reprises) + 1)

# -- C-5. La capture se comporte À L'IDENTIQUE -------------------------------
# Le critère qui compte. On conduit deux écouteurs sur la MÊME suite de
# trames : l'un observé, l'autre sans réglage ni rappel. Mêmes segments, aux
# mêmes trames, mêmes verdicts, mêmes durées de parole, mêmes textes.
_SUITE = suite(("s", 10), ("p", 40), ("s", 47), ("p", 25), ("s", 120),
               ("p", 18), ("s", 90), ("p", 5), ("s", 40))


def _texte(_audio):
    return "bonsoir copilote"


_, _t_avec, _r_avec, _segs_avec = ecouteur(_SUITE, transcrire=_texte)
_, _t_sans, _r_sans, _segs_sans = ecouteur(_SUITE, speculation_ms=0,
                                           hameçons=False, transcrire=_texte)
cas("avec ou sans le réglage, la capture rend EXACTEMENT les mêmes segments, "
    "aux mêmes trames : l'instrument ne change pas ce qu'il mesure",
    _segs_avec == _segs_sans,
    detail=f"observé {_segs_avec}\n      nu {_segs_sans}")
cas("… et sans réglage, rien n'est annoncé du tout : zéro veut dire éteint",
    not _t_sans and not _r_sans, detail=f"{_t_sans} / {_r_sans}")
cas("… alors que la séance observée, elle, a bien compté quelque chose",
    len(_t_avec) >= 2, detail=repr(_t_avec))

# -- C-6. Un observateur qui tombe ne rend pas sourd -------------------------
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 47), ("p", 40), ("s", 120)), leve=True)
egal("un rappel d'observation qui lève ne coûte pas la phrase", len(_segs), 1)
cas("… et la capture continue d'entendre après lui", _segs[0][2] > 0 if _segs
    else False)

# ============================================================================
print("\n— D. Les sites : qui pose quoi, sur la vraie chaîne —")
# ============================================================================
# Éprouvé par le COMPORTEMENT, jamais en cherchant un nom dans la source : un
# critère qui lit du texte rougit sur le commentaire qui l'explique
# (REPRISE.md § 4.2), et il verdit sur un appel mort.

if rea is None:
    cas("la chaîne vocale pose la fin de parole et la confirmation", False,
        detail=_POURQUOI_PAS)
    cas("le lecteur pose le premier son", False, detail=_POURQUOI_PAS)
else:
    # -- D-1. La chaîne : fin de parole et confirmation ---------------------
    _h = Horloge(50.0)
    _tr = TraceFactice()
    rea.brancher(_tr, horloge=_h)
    try:
        _phrases = []
        k = ch.Chaine(config(silence_ms=2500, rassemblement_ms=3000,
                             min_speech_ms=400, use_turn_detector=False),
                      ecoute=fx.EcouteFactice([], defaut=0.0),
                      sur_phrase=_phrases.append,
                      lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
        # Une phrase retenue, puis le silence qui tient : c'est le scellement,
        # et c'est lui qui date la fin de parole.
        k.rassembleur.accueillir(ch.Phrase(texte="bonsoir copilote",
                                           locuteur="Gauthier",
                                           role="interruptrice"))
        k.ecouteur._trames_depuis_parole = int(3.2 * mt.SR / mt.TRAME)
        k._battre()
        egal("le scellement a bien livré la phrase", len(_phrases), 1)
        rea.chrono().envoi()
        rea.chrono().fini()
        _l = _tr.dernière
        egal("la chaîne vocale date le DERNIER MOT, et c'est le zéro du tour",
             _l.get("t_fin_parole"), 0)
        cas("… et la confirmation porte le silence que l'écoute a compté, pas "
            "une durée d'horloge murale",
            abs(int(_l.get("t_confirmation") or 0) - 3200) <= 40,
            detail=repr(_l.get("t_confirmation")))

        # -- D-2. Le lecteur : le premier son -------------------------------
        _tr.lignes.clear()
        _h = Horloge(0.0)
        rea.brancher(_tr, horloge=_h)
        rea.chrono().parole_finie(1.0)
        _h.avancer(2.0)
        rea.chrono().envoi()
        _h.avancer(0.5)

        class Morceau:
            audio = np.zeros(160, dtype="float32")

        lc.LecteurMuet(journal=MUET).jouer(Morceau())
        rea.chrono().fini()
        egal("le premier son d'un tour est daté là où il sort vraiment — au "
             "lecteur, pas à l'appel qui le demande",
             _tr.dernière.get("t_premier_son"), 3500)

        # -- D-3. Hors tour, un son ne se date pas --------------------------
        # La phrase d'accueil et les messages du panneau passent par le même
        # lecteur. Les compter fausserait la toute première mesure de chaque
        # séance — celle qu'on lit en premier.
        _tr.lignes.clear()
        rea.brancher(_tr, horloge=Horloge())
        lc.LecteurMuet(journal=MUET).jouer(Morceau())
        rea.chrono().parole_finie(1.0)
        rea.chrono().envoi()
        rea.chrono().fini()
        cas("un son prononcé hors tour ne se fait pas passer pour la réponse "
            "d'un tour", _tr.dernière.get("t_premier_son") is None,
            detail=repr(_tr.dernière.get("t_premier_son")))

        # -- D-4. L'écouteur de la chaîne est bien observé ------------------
        _tr.lignes.clear()
        rea.brancher(_tr, horloge=Horloge())
        k = ch.Chaine(config(speculation_ms=1000, silence_ms=2500,
                             min_speech_ms=400, use_turn_detector=False,
                             vad_threshold=0.5),
                      ecoute=fx.EcouteFactice(
                          suite(("s", 10), ("p", 40), ("s", 47), ("p", 40),
                                ("s", 120)), defaut=0.0),
                      lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
        for _ in range(len(suite(("s", 10), ("p", 40), ("s", 47), ("p", 40),
                                 ("s", 120)))):
            k.ecouteur.trame(TRAME_SON)
        rea.chrono().parole_finie(1.0)
        rea.chrono().envoi()
        rea.chrono().fini()
        _l = _tr.dernière
        egal("la chaîne compte les pauses observées de son propre écouteur",
             _l.get("envois_anticipes"), 2)
        egal("… et les reprises de parole", _l.get("reprises"), 1)

        # -- D-5. L'orchestrateur : l'envoi et le premier jeton -------------
        # Le tour complet, sur un connecteur factice : ce sont les deux
        # instants qui encadrent l'attente du modèle, et c'est entre eux que
        # l'envoi spéculatif ira chercher son gain.
        _tr.lignes.clear()
        _h = Horloge(0.0)
        rea.brancher(_tr, horloge=_h)

        class Connecteur:
            ID = "essai"

            def envoyer(self, _tour):
                _h.avancer(0.3)           # le temps de poster la demande
                return self._flux()

            def _flux(self):
                _h.avancer(1.7)           # le modèle réfléchit
                yield ct.Parole("bonsoir")
                yield ct.Fin()

            def livrables(self, _r):
                return []

            def rejouable_a_vide(self):
                return False

        rea.chrono().parole_finie(1.0)
        _o = orc.Orchestrateur(Connecteur(), None, None, None, journal=MUET)
        _resume = _o.tour("bonsoir copilote")
        egal("le tour factice a bien répondu", (_resume.texte or "").strip(),
             "bonsoir")
        _l = _tr.dernière
        egal("l'orchestrateur date l'ENVOI avant de poster la demande — sinon "
             "le temps du connecteur disparaît dedans",
             _l.get("t_envoi"), 1000)
        egal("… et le premier jeton dès le premier événement du flux, quel "
             "qu'il soit", _l.get("t_premier_token"), 3000)
        egal("… la ligne part au journal à la fin du tour, une seule fois",
             len(_tr.lignes), 1)
        egal("… et elle dit que le tour est allé à son terme",
             _l.get("clos"), rea.CLOS_FINI)
    finally:
        rea.debrancher()

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 32 : tout est vert.")
