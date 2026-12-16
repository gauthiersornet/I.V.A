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
# 500 ms, ET C'EST MESURÉ, pas la seconde devinée au § 3 du briefing. Relevé
# sur `enregistrement_16k.wav` avec le vrai Silero : les respirations et les
# liaisons entre mots tiennent sous 288 ms, les vraies hésitations commencent à
# 544. Entre 300 et 500 le rendement est identique — dix pauses attrapées sur
# dix — donc on prend le haut du plateau, pour la marge.
egal("… 500 ms par défaut : au-dessus des respirations mesurées, au-dessous "
     "de la plus courte vraie hésitation", (_champ or {}).get("defaut"), 500)
_spec = (_champ or {}).get("defaut") or 0
_fin = (cf.SCHEMA_PAR_CLE.get("silence_ms") or {}).get("defaut") or 0
cas("… et elle reste PLUS COURTE que le silence de fin de phrase, sinon "
    "l'annonce arriverait après la fermeture et ne servirait à rien",
    0 < _spec < _fin, detail=f"{_spec} ms contre {_fin} ms")
_eng = (cf.SCHEMA_PAR_CLE.get("engagement_ms") or {}).get("defaut") or 0
cas("… et plus courte que le seuil d'engagement : le morceau doit PARTIR "
    "avant que la réponse ne s'engage, sinon la retenue ne sert à rien",
    0 < _spec < _eng, detail=f"{_spec} ms contre {_eng} ms")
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
    # LES MOTS DU SCELLEMENT EN FONT PARTIE depuis le § 9.4 : la liste est
    # celle de l'instrument, et c'est elle qui garantit qu'aucun champ libre
    # n'est apparu entre deux versions.
    _attendus = (set(rea.INSTANTS) | set(rea.COMPTEURS) | set(rea.MOTS)
                 | {"depuis", "clos"})
    egal("… elle ne porte QUE les champs déclarés", set(_l), _attendus)
    egal("… et les deux mots du scellement y sont, vides quand personne n'a "
         "scellé", (_l.get("patience"), _l.get("critere_inacheve")), ("", ""))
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

# -- C-7. LE RESTE, annoncé à la fermeture du segment ------------------------
# Quand l'envoi anticipé est coché, le rassembleur ne soumet plus rien (point 6
# de la directive) : le modèle ne reçoit QUE des morceaux annoncés. Il faut
# donc qu'aucune parole ne puisse échapper aux annonces — y compris celle qui
# n'a jamais connu de pause au milieu.
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 120)), speculation_ms=3000)
cas("réglée plus longue que le silence de fin, la pause ne tire JAMAIS en "
    "cours de phrase", _reprises == [] and len(_tires) <= 1,
    detail=f"{len(_tires)} annonce(s), {len(_reprises)} reprise(s)")
egal("… et pourtant la parole est annoncée : une fois, à la fermeture — sans "
     "elle, une phrase dite d'un trait ne partirait jamais au modèle",
     len(_tires), 1)
egal("… la phrase s'est bien fermée", len(_segs), 1)
if _tires:
    _long, _depuis, _jusqu = _tires[0]
    egal("… le reste part du début du segment", _depuis, 0)
    cas("… et s'arrête au DERNIER MOT : la fermeture n'emporte pas les deux "
        "secondes et demie de silence qui l'ont déclenchée",
        _jusqu == 49, detail=f"jusqu_a={_jusqu}")
    egal("… l'audio annoncé est exactement celui de ces bornes",
         _long, (_jusqu - _depuis) * mt.TRAME)

# La borne haute se prend sur `_trames_depuis_parole`, pas sur le compteur de
# silence que CHAQUE PROLONGATION remet à zéro. Avec des prolongations, la
# seconde soustraction désignerait un point au milieu de la pause et le morceau
# emporterait des secondes de vide.
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 400)), speculation_ms=3000,
    transcrire=lambda _a: "je réfléchis…")
if _tires:
    cas("prolongée trois fois, la borne du reste tient toujours au dernier "
        "mot — le compteur lu n'est pas celui que la prolongation efface",
        _tires[-1][2] == 49, detail=f"bornes={[(d, j) for _n, d, j in _tires]}")

# Après une pause déjà annoncée, la fermeture ne redit pas ce qui est parti.
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 47), ("p", 40), ("s", 120)))
_bornes = [(d, j) for _n, d, j in _tires]
cas("la parole reprise puis fermée : les morceaux se suivent sans trou NI "
    "RECOUVREMENT jusqu'au dernier mot — rien n'est dit deux fois au modèle",
    all(_bornes[i][1] == _bornes[i + 1][0] for i in range(len(_bornes) - 1))
    and all(d < j for d, j in _bornes), detail=repr(_bornes))

# Éteint, c'est éteint : la fermeture n'annonce pas plus que la pause.
_, _t_sans, _r_sans, _segs_sans = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 120)), speculation_ms=0, hameçons=False)
cas("sans rappel, la fermeture n'annonce rien non plus",
    not _t_sans and len(_segs_sans) == 1, detail=repr(_t_sans))

# Et un observateur qui tombe à la fermeture ne coûte pas la phrase : c'est la
# dernière chose qui se passe avant que le segment parte au fil de travail.
_ec, _tires, _reprises, _segs = ecouteur(
    suite(("s", 10), ("p", 40), ("s", 120)), speculation_ms=3000, leve=True)
egal("un rappel qui lève À LA FERMETURE ne coûte pas la phrase", len(_segs), 1)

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

        # -- D-1 bis. En mode anticipé, la fin de parole ne se date PLUS ---
        # § 10.6, option (a). Le défaut mesuré : la phrase entière ne part
        # plus au modèle (il l'a reçue en morceaux), mais le rassembleur
        # scelle quand même — et ses dates atterrissaient sur le tour SUIVANT,
        # qui n'avait pas prononcé cette phrase-là.
        _tr.lignes.clear()
        _h = Horloge(50.0)
        rea.brancher(_tr, horloge=_h)
        _phrases = []
        k = ch.Chaine(config(silence_ms=2500, rassemblement_ms=3000,
                             min_speech_ms=400, use_turn_detector=False,
                             envoi_speculatif=True),
                      ecoute=fx.EcouteFactice([], defaut=0.0),
                      sur_phrase=_phrases.append,
                      lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
        cas("la chaîne se sait en mode anticipé quand la case est cochée",
            k.anticipe is True)
        k.rassembleur.accueillir(ch.Phrase(texte="bonsoir copilote",
                                           locuteur="Gauthier",
                                           role="interruptrice"))
        k.ecouteur._trames_depuis_parole = int(3.2 * mt.SR / mt.TRAME)
        k._battre()
        egal("… le scellement livre la phrase comme avant : le journal de "
             "conversation ne perd rien", len(_phrases), 1)
        rea.chrono().envoi()
        rea.chrono().fini()
        _l = _tr.dernière
        cas("… mais elle ne date PLUS la fin de parole : cette phrase est "
            "partie en morceaux, et sa fin ne décrit pas le tour qui vole",
            _l.get("t_fin_parole") is None,
            detail=repr(_l.get("t_fin_parole")))
        cas("… ni la confirmation, pour la même raison",
            _l.get("t_confirmation") is None,
            detail=repr(_l.get("t_confirmation")))
        egal("… l'envoi devient donc l'origine de la ligne, et le champ "
             "`depuis` le dit", _l.get("depuis"), "t_envoi")
        egal("… l'envoi est bien à zéro, c'est-à-dire qu'il EST l'origine",
             _l.get("t_envoi"), 0)
        # CE QUI SURVIT. L'option (a) ne touche qu'aux deux instants : la
        # patience et son critère décrivent une DÉCISION, pas un moment, et
        # c'est par eux qu'on sait si le scellement a coûté 8 s de
        # rassemblement ou 10 s de prolongations (§ 9.4 point 1).
        egal("… et la patience du scellement, elle, reste mesurée : c'est une "
             "décision, pas un instant", _l.get("patience"),
             rea.PATIENCE_NORMALE)
        # ET LA CASE DÉCOCHÉE NE CHANGE RIEN À D-1 : les deux comportements
        # cohabitent dans la même séance, puisque la case est vive.
        _tr.lignes.clear()
        rea.brancher(_tr, horloge=Horloge(50.0))
        k2 = ch.Chaine(config(silence_ms=2500, rassemblement_ms=3000,
                              min_speech_ms=400, use_turn_detector=False),
                       ecoute=fx.EcouteFactice([], defaut=0.0),
                       lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
        cas("case décochée : la chaîne n'est pas en mode anticipé",
            k2.anticipe is False)
        k2.rassembleur.accueillir(ch.Phrase(texte="bonsoir copilote",
                                            locuteur="Gauthier",
                                            role="interruptrice"))
        k2.ecouteur._trames_depuis_parole = int(3.2 * mt.SR / mt.TRAME)
        k2._battre()
        rea.chrono().envoi()
        rea.chrono().fini()
        egal("… et elle date la fin de parole, exactement comme avant la case",
             _tr.dernière.get("t_fin_parole"), 0)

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
# TEMPS 1 DU § 9.4 — OÙ PART LE TEMPS
# ============================================================================
# Deux ajouts, et pas un de plus : la ligne doit dire QUELLE PATIENCE s'est
# appliquée et QUEL CRITÈRE l'a décidée, et le chronomètre doit séparer
# l'attente d'une phrase entière du temps du moteur de synthèse.
#
# La première séance mesurée (§ 9.1) a buté exactement là : on lit huit
# secondes et demie entre le dernier mot et la confirmation, et RIEN dans la
# ligne ne dit si ce sont les huit secondes du rassembleur ou les dix de la
# capture. Deux causes, le même chiffre, et deux réglages opposés.
# ============================================================================
if rea is not None:
    print()
    print("— TEMPS 1 : la ligne dit où le temps est parti —")

    # -- E-1. Le vocabulaire est FERMÉ --------------------------------------
    # C'est la même garantie que `CLOS` : aucune phrase de l'utilisateur ne
    # peut se glisser dans la ligne. Un mot libre, ici, suffirait à y écrire
    # ce qui vient d'être dit — et le journal de réactivité est précisément
    # celui qui ne porte JAMAIS de contenu.
    cas("la patience a un vocabulaire fermé",
        hasattr(rea, "PATIENCES") and len(rea.PATIENCES) == 2)
    cas("le critère d'inachèvement a un vocabulaire fermé de TROIS mots — "
        "les trois indices de `_phrase_inachevee`",
        hasattr(rea, "CRITERES") and len(rea.CRITERES) == 3)
    if hasattr(rea, "CRITERES"):
        for _mot in ("forme", "chute", "détecteur"):
            cas(f"… dont « {_mot} »", _mot in rea.CRITERES)

    # -- E-2. Ce que la ligne porte -----------------------------------------
    _h = Horloge(10.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.scellement(rea.PATIENCE_INACHEVEE, rea.CRITERE_DETECTEUR)
    _k.parole_finie(8.5)
    _k.envoi()
    _k.fini()
    _l = _tr.dernière
    egal("la ligne dit quelle patience s'est appliquée",
         _l.get("patience"), rea.PATIENCE_INACHEVEE)
    egal("… et quel critère a tranché", _l.get("critere_inacheve"),
         rea.CRITERE_DETECTEUR)
    egal("… le silence reste mesuré comme avant", _l.get("t_fin_parole"), 0)
    egal("… et la confirmation tombe bien 8,5 s après le dernier mot",
         _l.get("t_confirmation"), 8500)

    # -- E-3. Une patience NORMALE se dit aussi ------------------------------
    # Le cas qu'on oublie. Dire « inachevée » et taire « normale » rendrait la
    # ligne illisible : un champ vide se lit « je ne sais pas », et c'est
    # justement ce qu'on vient de retirer.
    _tr = TraceFactice()
    _k = chrono(_tr, Horloge(0.0))
    _k.scellement(rea.PATIENCE_NORMALE)
    _k.parole_finie(3.0)
    _k.envoi()
    _k.fini()
    egal("une patience normale est NOMMÉE, pas laissée vide",
         _tr.dernière.get("patience"), rea.PATIENCE_NORMALE)
    egal("… et sans critère, puisque aucun n'a eu à trancher",
         _tr.dernière.get("critere_inacheve"), "")

    # -- E-4. Un mot hors vocabulaire n'entre pas ---------------------------
    _tr = TraceFactice()
    _k = chrono(_tr, Horloge(0.0))
    _k.scellement("je voudrais que tu regardes mes analyses", "forme")
    _k.parole_finie(1.0)
    _k.envoi()
    _k.fini()
    egal("une patience inconnue est REFUSÉE — c'est ce qui interdit à une "
         "phrase de l'utilisateur d'entrer dans la mesure",
         _tr.dernière.get("patience"), "")
    egal("… et le critère, lui, passe : il était du vocabulaire",
         _tr.dernière.get("critere_inacheve"), "forme")

    # -- E-5. L'instant de la première phrase entière -----------------------
    # § 9.4 point 2 : « où partent les 2 s de la synthèse ». Entre le premier
    # jeton et le premier son, deux attentes se superposent — celle d'une
    # phrase ENTIÈRE (le modèle écrit mot à mot) et celle de Kokoro. Sans cet
    # instant, on ne sait pas laquelle on paie.
    cas("le chronomètre sait dater la première phrase entière",
        hasattr(rea.Chronometre, "premiere_phrase"))
    cas("… et l'instant est dans la liste, donc dans la ligne",
        "t_premiere_phrase" in rea.INSTANTS)
    if "t_premiere_phrase" in rea.INSTANTS:
        egal("… entre le premier jeton et le premier son, parce qu'une phrase "
             "entière suppose des jetons et précède tout son",
             (rea.INSTANTS.index("t_premier_token")
              < rea.INSTANTS.index("t_premiere_phrase")
              < rea.INSTANTS.index("t_premier_son")), True)
    _h = Horloge(0.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.parole_finie(0.0)
    _k.envoi()
    _h.avancer(1.0)
    _k.premier_token()
    _h.avancer(1.2)
    _k.premiere_phrase()
    _h.avancer(0.8)
    _k.premier_son()
    _k.fini()
    _l = _tr.dernière
    egal("la première phrase entière est datée", _l.get("t_premiere_phrase"),
         2200)
    egal("… et le moteur de synthèse ne porte plus que ce qui lui revient",
         _l.get("t_premier_son") - _l.get("t_premiere_phrase"), 800)

    # -- E-6. Le premier gagne, et hors tour rien n'est daté ----------------
    _h = Horloge(0.0)
    _tr = TraceFactice()
    _k = chrono(_tr, _h)
    _k.premiere_phrase()          # hors tour : la phrase d'accueil
    _k.parole_finie(0.0)
    _k.envoi()
    _h.avancer(0.5)
    _k.premiere_phrase()
    _h.avancer(0.5)
    _k.premiere_phrase()          # la deuxième phrase du tour
    _k.fini()
    egal("une phrase prononcée HORS tour ne date rien — sinon la toute "
         "première mesure de chaque séance serait fausse",
         _tr.dernière.get("t_premiere_phrase"), 500)

    # -- E-7. Le rassembleur dit laquelle de ses deux patiences a servi -----
    # Il est le seul à le savoir : la chaîne lui passe le drapeau, mais c'est
    # `battre()` qui choisit entre les deux délais, et personne d'autre.
    from core.voix import rassemblement as ra               # noqa: E402

    class _Ph:
        def __init__(self, texte, inachevee=False, motif=""):
            self.texte, self.inachevee = texte, inachevee
            self.motif_inacheve = motif
            self.locuteur, self.role, self.provisoire = "moi", "u", False
            self.ms_parole, self.audio = 1000, None

    _livrees = []
    _r = ra.Rassembleur(_livrees.append, delai_s=3.0,
                        delai_inacheve_s=8.0, journal=MUET,
                        horloge=Horloge(0.0))
    _r.accueillir(_Ph("il est quelle heure"))
    _r.battre(occupe=False, silence_s=3.1)
    egal("une phrase finie part à la patience normale", len(_livrees), 1)
    egal("… et le rassembleur le dit", _r.derniere_patience,
         rea.PATIENCE_NORMALE)
    egal("… sans nommer de critère", _r.dernier_critere, "")

    _livrees.clear()
    _r2 = ra.Rassembleur(_livrees.append, delai_s=3.0,
                         delai_inacheve_s=8.0, journal=MUET,
                         horloge=Horloge(0.0))
    _r2.accueillir(_Ph("et ensuite il faut", inachevee=True,
                       motif=rea.CRITERE_DETECTEUR))
    _r2.battre(occupe=False, silence_s=3.1)
    egal("une phrase inachevée NE PART PAS à trois secondes", len(_livrees), 0)
    _r2.battre(occupe=False, silence_s=8.1)
    egal("… elle part à huit", len(_livrees), 1)
    egal("… et la patience est nommée", _r2.derniere_patience,
         rea.PATIENCE_INACHEVEE)
    egal("… avec le critère que la chaîne avait posé sur la phrase",
         _r2.dernier_critere, rea.CRITERE_DETECTEUR)

    # -- E-8. La forme se reconnaît même sans drapeau ------------------------
    # `_inacheve()` relit la forme du texte pour rester juste quand on
    # l'emploie seul. Elle doit alors NOMMER ce qu'elle vient de lire.
    _livrees.clear()
    _r3 = ra.Rassembleur(_livrees.append, delai_s=3.0,
                         delai_inacheve_s=8.0, journal=MUET,
                         horloge=Horloge(0.0))
    _r3.accueillir(_Ph("et après il fait…"))      # aucun drapeau
    _r3.battre(occupe=False, silence_s=8.1)
    egal("une phrase marquée par Whisper part à la patience longue",
         len(_livrees), 1)
    egal("… et le critère dit « forme », même si la chaîne n'avait rien posé",
         _r3.dernier_critere, rea.CRITERE_FORME)

# ============================================================================
# LE RÉGLAGE QUI NE PEUT PAS AGIR — relevé le 2026-12-15
# ============================================================================
# `chute_fin_de_phrase` vaut 0,5 sur ce poste, et l'écran le présente comme un
# critère actif. Or la chute n'est calculée QUE dans `_passage_ajuste`, derrière
# `stt_fenetre_ajustee` — décochée. `derniere_chute` reste donc `None` à chaque
# phrase, et le deuxième des trois indices n'a jamais tranché une seule fois.
#
# C'est exactement le défaut que le code a déjà nommé deux fois : « déclaré ⇒
# collecté » était vrai, « collecté ⇒ LU » ne l'était pas. On ne le corrige pas
# en calculant la chute sur le passage ordinaire — ce serait un alignement de
# plus par phrase, payé par tout le monde pour un indice qu'on n'a pas mesuré.
# On le corrige en le DISANT : une fois, au journal, quand les deux réglages se
# contredisent.
from core.voix.moteurs import transcription as _tr_mod          # noqa: E402

cas("le moteur sait dire qu'un réglage de chute ne peut pas agir",
    hasattr(_tr_mod.Whisper, "chute_inerte"))
if hasattr(_tr_mod.Whisper, "chute_inerte"):
    class _FauxCfg:
        def __init__(self, **v):
            self.v = v

        def lire(self, cle, defaut=None):
            return self.v.get(cle.split(".")[-1], defaut)

    _w = _tr_mod.Whisper.__new__(_tr_mod.Whisper)
    _w.cfg = _FauxCfg(chute_fin_de_phrase=0.5, stt_fenetre_ajustee=False)
    cas("réglée à 0,5 avec la fenêtre ajustée décochée : le réglage est INERTE",
        _w.chute_inerte)
    _w.cfg = _FauxCfg(chute_fin_de_phrase=0.5, stt_fenetre_ajustee=True)
    cas("… la fenêtre cochée, il agit", not _w.chute_inerte)
    _w.cfg = _FauxCfg(chute_fin_de_phrase=0.0, stt_fenetre_ajustee=False)
    cas("… à zéro, il n'y a rien à signaler : l'indice est éteint",
        not _w.chute_inerte)
    # LE DRAPEAU DE L'AVERTISSEMENT VIT SUR LA CLASSE, et ce critère est là
    # parce que le contraire a cassé `etape29_flux` : un moteur monté sans son
    # constructeur — ce que font les bancs, et ce que `transcrire` ne peut pas
    # savoir — levait un `AttributeError` sur le chemin le plus chaud du
    # produit. Un avertissement de confort ne doit jamais coûter une
    # transcription.
    cas("… et le drapeau « déjà dit » existe SANS passer par le constructeur : "
        "un moteur monté à la main transcrit quand même",
        getattr(_tr_mod.Whisper, "_dit_chute_inerte", None) is False)

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 32 : tout est vert.")
