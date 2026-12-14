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
"""Acceptation du TOUR DÉCOUPLÉ — étape 33.

`docs/briefing_tour_decouple.md`, étapes 1 et 2 de son § 5 — c'est-à-dire ses
§ 3.2 et § 3.1. Ni l'enveloppe du § 3.3, ni l'outil du § 3.4, ni la coupure du
cerveau du § 3.5 : ce banc ne les connaît pas et ne doit pas les attendre.

**Le tour finit quand le modèle a fini, pas quand la voix a fini** — mais
seulement si on le demande. La case est DÉCOCHÉE par défaut, et décochée, tout
se passe exactement comme avant. C'est le critère qui compte le plus ici : un
découplage qu'on ne peut pas éteindre n'est pas une case, c'est un pari.

  A. le réglage — il existe, il est décoché, il mord en séance ;
  B. `etat_de_lecture()` aux trois moments — avant, pendant, après ;
  C. la case décochée — `tour()` attend la fin de la lecture, comme hier ;
  D. la case cochée — `tour()` rend la main à la fin de GÉNÉRATION, la lecture
     s'achève derrière sans être coupée, et le chronomètre reste juste ;
  E. les trois invariants du § 3.1 ;
  F. ⏹ pendant une lecture qui a survécu à son tour.

Tout s'éprouve sur le COMPORTEMENT — un vrai `Pipeline`, un vrai
`Orchestrateur`, une vraie `Bouche` — ou sur l'arbre. Rien ne cherche de texte
dans la source : une phrase coupée sur deux lignes rougirait sans faute, et
c'est exactement ce qui est arrivé ailleurs dans ce dépôt.

    python tests/etape33_tour_decouple.py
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
from core import reactivite as rea
from core.orchestrateur import Bouche, Orchestrateur
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.sas import Sas
from core.voix import chaine as ch
from core.voix import lecteur as lc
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


MUET = logging.getLogger("banc.tour_decouple.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


def attendre(condition, limite=5.0, pas=0.005) -> bool:
    """Attend qu'une condition devienne vraie. Rend False au bout du délai.

    Les bancs de fils se jouent avec des attentes bornées, pas avec des
    `sleep` : un `sleep` calibré sur une machine rapide rougit sur une machine
    chargée, et l'on finit par allonger le `sleep` jusqu'à ce que le banc ne
    mesure plus rien.
    """
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(pas)
    return False


# ============================================================================
# Les doubles
# ============================================================================
class LecteurPasAPas(lc.LecteurMuet):
    """Un lecteur qu'on fait avancer phrase par phrase.

    C'est le seul moyen d'observer les trois états : sans point d'arrêt DANS la
    lecture, tout est fini avant qu'on ait pu regarder, et le banc ne
    prouverait que l'état final.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.joues: list = []
        self.dedans = threading.Event()      # une phrase joue MAINTENANT
        self.feu = threading.Event()         # on l'autorise à finir
        self.libre = False                   # plus de point d'arrêt du tout

    def jouer(self, morceau) -> None:
        self.joues.append(getattr(morceau, "texte", ""))
        if self.libre:
            return
        self.dedans.set()
        self.feu.wait(5.0)
        self.feu.clear()
        self.dedans.clear()

    def avancer(self) -> None:
        """Laisse finir la phrase en cours."""
        self.feu.set()

    def lacher(self) -> None:
        """Plus de point d'arrêt : ce qui reste se lit d'une traite."""
        self.libre = True
        self.feu.set()


class SyntheseFactice:
    """Rend un audio non vide — `Pipeline` jette les `None`."""

    nom = "factice"

    def __init__(self):
        self.prononces: list = []

    def prononcer(self, texte):
        self.prononces.append(texte)
        return b"\x00\x00"


class Connecteur:
    """Un cerveau factice dont on pilote le DÉBIT, pas seulement le contenu.

    `tenir` permet de garder le flux ouvert : c'est ainsi qu'on distingue « le
    tour a rendu la main parce que le modèle a fini » de « le tour a rendu la
    main parce que la voix a fini ».
    """

    ID = "factice"

    def __init__(self, salves, tenir=None):
        self.salves = list(salves)
        self.tenir = tenir
        self.tours: list = []

    def garanties(self):
        return {"sans_trace": True}

    def declarer_outils(self, outils):
        return True, "ok"

    def _couler(self, salve):
        for ev in salve:
            yield ev
        if self.tenir is not None:
            # LE MODÈLE N'A PAS FINI tant que personne n'a levé ce verrou.
            self.tenir.wait(5.0)

    def envoyer(self, tour):
        self.tours.append(tour)
        salve = self.salves.pop(0) if self.salves else [ct.Fin("")]
        return self._couler(salve)

    def repondre_outils(self, resultats):
        salve = self.salves.pop(0) if self.salves else [ct.Fin("")]
        return self._couler(salve)

    def livrables(self, resume):
        return []

    def interrompre_tour(self):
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


def chaine_parlante(lecteur=None, **reglages):
    """Une vraie `Chaine`, capable de parler, sans carte son ni modèle."""
    synth = SyntheseFactice()
    lect = lecteur if lecteur is not None else LecteurPasAPas(journal=MUET)
    k = ch.Chaine(config(**reglages), synthese=synth, lecteur=lect,
                  journal=MUET)
    return k, synth, lect


def orchestrateur(salves, *, decouple=None, dire=None, tenir=None,
                  interruption=None):
    c = config()
    o = Orchestrateur(Connecteur(salves, tenir=tenir), Registre(),
                      Porte(c, FileQuestions(pas=0.005), journal=MUET),
                      Sas(c, journal=MUET),
                      interruption=interruption, dire=dire,
                      decouple=decouple, journal=MUET)
    return o


# ============================================================================
print("— A. Le réglage : il existe, il est DÉCOCHÉ, et il mord en séance —")
# ============================================================================
_champ = cf.SCHEMA_PAR_CLE.get("tour_decouple")
cas("`tour_decouple` est au schéma — sans quoi il n'y a pas de case à décocher",
    _champ is not None)
if _champ is not None:
    egal("… c'est une case, pas un nombre", _champ["type"], "booleen")
    egal("… DÉCOCHÉE par défaut : un découplage livré coché serait un pari "
         "pris à la place de l'utilisateur", _champ["defaut"], False)
    egal("… de régime VIF : on la coche pour essayer, pas pour redémarrer",
         _champ["regime"], cf.VIF)
    cas("… et elle porte une aide qui dit ce qu'elle change à l'oreille",
        len((_champ.get("aide") or "").strip()) > 80)
    egal("… `Config()` neuf la rend décochée", cf.Config().lire(
        "core.tour_decouple"), False)


# ============================================================================
print("\n— B. `etat_de_lecture()` aux trois moments (§ 3.2) —")
# ============================================================================
_k, _s, _l = chaine_parlante()
cas("au repos, `Chaine` répond quand même — trois états vides, jamais une "
    "panne : l'appelant du § 3.3 interroge sans savoir si l'on parle",
    _k.etat_de_lecture() == ([], "", []))

_fil = threading.Thread(target=_k.dire, args=(["Une.", "Deux.", "Trois."],),
                        daemon=True)
_fil.start()
cas("la lecture démarre", attendre(_l.dedans.is_set))
_lues, _encours, _reste = _k.etat_de_lecture()
egal("PENDANT la première phrase, elle est « en cours de lecture »",
     _encours, "Une.")
egal("… et AUCUNE n'est encore lue : « pas encore entendue » est le cas qui "
     "compte le plus du § 3.3, et il doit se distinguer de « entendue »",
     _lues, [])
cas("… la vérité vient du PIPELINE, pas de la bouche : la synthèse a déjà "
    "couru devant, et ce qu'elle a préparé n'est pas ce qu'on a entendu",
    len(_s.prononces) > len(_lues) + 1, detail=f"{_s.prononces} / {_lues}")

_l.avancer()
cas("la deuxième phrase démarre", attendre(
    lambda: _k.etat_de_lecture()[1] == "Deux."))
_lues, _encours, _reste = _k.etat_de_lecture()
egal("… la première est passée dans les LUES, dans l'ordre", _lues, ["Une."])
egal("… et c'est la suivante qui se lit", _encours, "Deux.")
cas("les trois états PARTITIONNENT : une phrase dans deux états à la fois "
    "ferait compter deux fois ce que l'utilisateur a entendu",
    not (set(_lues) & {_encours}) and not (set(_lues) & set(_reste))
    and _encours not in _reste,
    detail=f"{_lues} / {_encours!r} / {_reste}")

_l.lacher()
cas("la lecture s'achève", attendre(lambda: not _fil.is_alive()))
_lues, _encours, _reste = _k.etat_de_lecture()
egal("APRÈS, tout est lu — et c'est le troisième cas du § 3.3, « entendue en "
     "entier »", _lues, ["Une.", "Deux.", "Trois."])
egal("… plus rien ne se lit", _encours, "")
egal("… et plus rien n'attend", _reste, [])

# LE VERROU NE SE TIENT PAS LONGTEMPS — c'est écrit noir sur blanc au § 3.2, et
# c'est une exigence de FIL, pas de style : `etat_de_lecture()` sera appelé
# depuis Tk pour composer l'enveloppe du § 3.3. S'il attendait derrière la
# phrase en cours, il gèlerait la fenêtre le temps d'une phrase prononcée.
_k2, _s2, _l2 = chaine_parlante()
_fil2 = threading.Thread(target=_k2.dire, args=(["A.", "B."],), daemon=True)
_fil2.start()
attendre(_l2.dedans.is_set)
_t0 = time.monotonic()
for _ in range(50):
    _k2.etat_de_lecture()
_cout = time.monotonic() - _t0
cas("cinquante relevés PENDANT une phrase bloquée coûtent moins d'un dixième "
    "de seconde : rien n'attend derrière la lecture",
    _cout < 0.1, detail=f"{_cout * 1000:.0f} ms")
_l2.lacher()
attendre(lambda: not _fil2.is_alive())


# ============================================================================
print("\n— C. La case DÉCOCHÉE : rien ne change (§ 3.1) —")
# ============================================================================
# `tenir` garde le flux du modèle ouvert ; la lecture, elle, est bloquée par le
# lecteur pas-à-pas. Si `tour()` rend la main alors que la lecture n'est pas
# finie, c'est qu'il a découplé — et décoché, il n'en a pas le droit.
_tenir = threading.Event()
_tenir.set()                      # le modèle finit tout de suite
_k3, _s3, _l3 = chaine_parlante()
_o3 = orchestrateur([[ct.Parole("Bonjour."), ct.Parole("Au revoir."),
                      ct.Fin("")]],
                    decouple=lambda: False, dire=_k3.dire)
_fini3 = threading.Event()
_res3: list = []


def _tourner3():
    _res3.append(_o3.tour("salut"))
    _fini3.set()


threading.Thread(target=_tourner3, daemon=True).start()
cas("la lecture a commencé", attendre(_l3.dedans.is_set))
cas("DÉCOCHÉE, `tour()` ne rend PAS la main pendant que la voix lit — c'est le "
    "comportement d'aujourd'hui, et il doit survivre intact à la case",
    not _fini3.wait(0.3))
_l3.lacher()
cas("… et il rend la main une fois la voix finie", _fini3.wait(5.0))
egal("… la bouche du tour est refermée derrière lui", _o3.bouche, None)
cas("… et aucune lecture n'est déclarée survivante : décochée, il n'y en a "
    "jamais", getattr(_o3, "lecture_en_cours", None) is None)
egal("… le résumé porte ce qui a été dit", (_res3[0].texte or "").strip(),
     "Bonjour.\nAu revoir.")


# ============================================================================
print("\n— D. La case COCHÉE : le tour finit avec le MODÈLE (§ 3.1) —")
# ============================================================================
_k4, _s4, _l4 = chaine_parlante()
_o4 = orchestrateur([[ct.Parole("Une."), ct.Parole("Deux."), ct.Parole("Trois."),
                      ct.Fin("")]],
                    decouple=lambda: True, dire=_k4.dire)
_fini4 = threading.Event()
_res4: list = []


def _tourner4():
    _res4.append(_o4.tour("salut"))
    _fini4.set()


threading.Thread(target=_tourner4, daemon=True).start()
cas("la lecture a commencé", attendre(_l4.dedans.is_set))
cas("COCHÉE, `tour()` rend la main à la fin de GÉNÉRATION, pendant que la voix "
    "lit encore — c'est tout l'objet de la case", _fini4.wait(5.0))
cas("… et la voix lit TOUJOURS : on n'a pas gagné le tour en perdant la "
    "phrase", _l4.dedans.is_set() or len(_l4.joues) < 3,
    detail=str(_l4.joues))
egal("… le résumé est COMPLET à cet instant — invariant 1 du § 3.1 : il ne "
     "dépend plus de la fin de lecture",
     (_res4[0].texte or "").strip(), "Une.\nDeux.\nTrois.")
cas("… la bouche qui lit reste DÉSIGNABLE — invariant 2 : c'est elle que "
    "l'outil videra et que le barge-in coupe",
    isinstance(getattr(_o4, "lecture_en_cours", None), Bouche))
cas("… et elle est FERMÉE à l'écriture : le tour est fini, rien n'y entre plus",
    _o4.lecture_en_cours is not None and not _o4.lecture_en_cours.ouverte)

_l4.lacher()
cas("la lecture va jusqu'au bout SANS ÊTRE COUPÉE — c'est « laisser finir » "
    "de la décision 5, et la fin du tour ne doit pas l'abréger",
    attendre(lambda: _k4.etat_de_lecture()[0] == ["Une.", "Deux.", "Trois."]),
    detail=str(_k4.etat_de_lecture()))
cas("… et la lecture survivante se déclare terminée : un drapeau qui reste "
    "levé ferait croire à une voix qui parle encore",
    attendre(lambda: _o4.lecture_en_cours is None))


# ============================================================================
print("\n— D bis. Le chronomètre reste juste dans les DEUX modes —")
# ============================================================================
# Le premier son se date au lecteur, DERRIÈRE la synthèse. Découplé, le tour
# peut finir avant lui : écrire la ligne à la fin du tour la rendrait muette
# sur la seule mesure qu'on cherche — `t_premier_son`.
class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Trace:
    def __init__(self):
        self.lignes: list = []

    def tracer(self, quoi, **champs):
        self.lignes.append((quoi, champs))


def _mesurer(decouple: bool):
    trace = Trace()
    rea.brancher(trace, horloge=time.monotonic, journal=MUET)
    # LE VRAI LECTEUR MUET, et pas le pas-à-pas : `t_premier_son` se date dans
    # `Lecteur._jouer_seul`, que le pas-à-pas court-circuite. Mesurer le
    # chronomètre sur un double qui n'appelle pas le chronomètre reviendrait à
    # éprouver le banc.
    k, _s, lec = chaine_parlante(lecteur=lc.LecteurMuet(journal=MUET))
    o = orchestrateur([[ct.Parole("Bonjour."), ct.Fin("")]],
                      decouple=lambda: decouple, dire=k.dire)
    rea.chrono().parole_finie(0.5)
    o.tour("salut")
    attendre(lambda: any(q == rea.QUOI for q, _ in trace.lignes))
    return trace, o


for _mode, _dec in (("décochée", False), ("cochée", True)):
    _tr, _o5 = _mesurer(_dec)
    _lignes = [ch_ for q, ch_ in _tr.lignes if q == rea.QUOI]
    cas(f"{_mode} : le tour écrit sa ligne de mesure, UNE fois",
        len(_lignes) == 1, detail=str(_lignes))
    if _lignes:
        _ligne = _lignes[0]
        cas(f"{_mode} : `t_premier_son` est RENSEIGNÉ — un son est sorti, la "
            "ligne doit le dire",
            _ligne.get("t_premier_son") is not None, detail=str(_ligne))
        cas(f"{_mode} : et il arrive après le premier jeton, jamais avant — "
            "la synthèse ne précède pas le modèle",
            (_ligne.get("t_premier_token") is None
             or _ligne["t_premier_son"] >= _ligne["t_premier_token"]),
            detail=str(_ligne))
        egal(f"{_mode} : la ligne se clôt proprement", _ligne.get("clos"),
             rea.CLOS_FINI)

rea.debrancher()


# ============================================================================
print("\n— E. Invariant 3 : ouvrir le tour 2 ne RESSUSCITE pas la lecture 1 —")
# ============================================================================
# C'est le défaut que le découplage CRÉE, et il n'existait pas avant : tant que
# `tour()` attendait la voix, le tour 2 ne pouvait pas s'ouvrir pendant une
# lecture. Maintenant il le peut — et `Interruption.ouvrir_tour()` baisse le
# drapeau que le ⏹ venait de lever. Sans verrou local, la lecture coupée
# repartirait, phrase suivante comprise.
_inter = Interruption(journal=MUET)
_inter.ouvrir_tour()
_k6, _s6, _l6 = chaine_parlante()
_k6.interruption = _inter
_motif6: list = []
_fil6 = threading.Thread(
    target=lambda: _motif6.append(_k6.dire(["Un.", "Deux.", "Trois.", "Quatre."])),
    daemon=True)
_fil6.start()
cas("la lecture 1 démarre", attendre(_l6.dedans.is_set))
_inter.lever("bouton ⏹")
_l6.lacher()
cas("… le ⏹ l'arrête", attendre(lambda: not _fil6.is_alive()))
_joues_apres_stop = len(_l6.joues)
cas("… et le motif remonte à l'appelant", bool(_motif6 and _motif6[0]),
    detail=str(_motif6))
_inter.ouvrir_tour()                       # le tour 2 s'ouvre
time.sleep(0.15)
egal("OUVRIR LE TOUR 2 NE FAIT PAS REPARTIR LA LECTURE 1 : le drapeau se "
     "baisse pour le tour suivant, pas pour la lecture qu'on vient de couper",
     len(_l6.joues), _joues_apres_stop)
cas("… et toutes les phrases n'ont pas été dites : la coupure a bien coupé",
    _joues_apres_stop < 4, detail=str(_l6.joues))

# ET LE VERROU EST LOCAL À UNE LECTURE, pas à la session : une lecture NEUVE
# après l'ouverture du tour 2 doit parler normalement. Un verrou qui survivrait
# à son tour rendrait l'assistant définitivement muet après le premier ⏹.
_motif7: list = []
_l6.libre = True
_fil7 = threading.Thread(target=lambda: _motif7.append(_k6.dire(["Cinq."])),
                         daemon=True)
_fil7.start()
cas("une lecture NEUVE, elle, parle", attendre(
    lambda: not _fil7.is_alive() and "Cinq." in _l6.joues),
    detail=str(_l6.joues))
egal("… et sans motif d'arrêt", _motif7, [""])


# ============================================================================
print("\n— F. ⏹ pendant une lecture qui a survécu à son tour —")
# ============================================================================
_inter8 = Interruption(journal=MUET)
_k8, _s8, _l8 = chaine_parlante()
_k8.interruption = _inter8
_o8 = orchestrateur([[ct.Parole("Alpha."), ct.Parole("Beta."),
                      ct.Parole("Gamma."), ct.Parole("Delta."), ct.Fin("")]],
                    decouple=lambda: True, dire=_k8.dire,
                    interruption=_inter8)
_fini8 = threading.Event()
threading.Thread(target=lambda: (_o8.tour("salut"), _fini8.set()),
                 daemon=True).start()
cas("le tour rend la main, la voix lit encore",
    _fini8.wait(5.0) and attendre(_l8.dedans.is_set))
_avant8 = len(_l8.joues)
_inter8.lever("bouton ⏹")
_l8.lacher()
cas("⏹ arrête une lecture qui n'appartient plus à aucun tour — sans quoi le "
    "bouton mentirait précisément dans le cas que la case vient de créer",
    attendre(lambda: _o8.lecture_en_cours is None))
cas("… et il reste des phrases non dites : on a vraiment coupé",
    len(_l8.joues) < 4, detail=str(_l8.joues))
cas("… la lecture coupée n'est pas comptée comme entendue en entier",
    len(_k8.etat_de_lecture()[0]) < 4, detail=str(_k8.etat_de_lecture()))


# ============================================================================
print("\n— G. La bouche sait CLORE sans attendre, et le dit —")
# ============================================================================
# `fermer()` joint, `clore()` non. Les deux existent parce que les deux modes
# existent ; confondre les deux rendrait la case inopérante dans un sens et
# bloquante dans l'autre.
_vu: list = []
_feu9 = threading.Event()


def _dire9(phrases):
    for p in phrases:
        if p:
            _vu.append(p)
    _feu9.wait(5.0)


_b9 = Bouche(_dire9, journal=MUET)
_b9.verser("Une phrase.")
cas("`clore()` rend la main alors que la lecture continue",
    _b9.clore() is True)
cas("… la bouche est fermée à l'écriture", not _b9.ouverte)
egal("… et ce qui était versé reste au résumé", _b9.dit, ["Une phrase."])
cas("… la lecture, elle, tourne encore", _b9.en_lecture)
_feu9.set()
cas("… et elle se termine toute seule", attendre(lambda: not _b9.en_lecture))

# UNE BOUCHE SANS LECTURE DOIT QUAND MÊME DIRE QU'ELLE A FINI. Sinon le
# chronomètre attend une fin de lecture qui n'aura jamais lieu, et la ligne de
# mesure du tour ne s'écrit pas du tout.
_appelé: list = []
_b10 = Bouche(None, journal=MUET)
_b10.sur_fin_de_lecture(lambda: _appelé.append(True))
cas("sans synthèse branchée, `clore()` annonce tout de suite qu'il n'y a "
    "rien à attendre", _b10.clore() is False)
egal("… et la fin de lecture est signalée quand même", _appelé, [True])

# ET LE RAPPEL NE SE POSE JAMAIS DEUX FOIS. La lecture peut s'achever entre le
# moment où le tour la clôt et celui où il pose son rappel : posé après coup, il
# doit partir immédiatement, et une seule fois.
_appelé2: list = []
_b11 = Bouche(lambda phrases: list(phrases), journal=MUET)
_b11.verser("Déjà dit.")
_b11.clore()
attendre(lambda: not _b11.en_lecture)
_b11.sur_fin_de_lecture(lambda: _appelé2.append(True))
egal("un rappel posé APRÈS la fin de lecture part tout de suite — sinon la "
     "mesure d'un tour court se perd en silence", _appelé2, [True])
_b11.sur_fin_de_lecture(lambda: _appelé2.append(True))
egal("… et il ne part qu'une fois par pose", len(_appelé2), 2)


# ============================================================================
print()
if _echecs:
    print(f"ÉCHEC — {len(_echecs)} critère(s) :")
    for e_ in _echecs:
        print(f"   ✗ {e_}")
    sys.exit(1)
print(f"Étape 33 : tout est vert.")
