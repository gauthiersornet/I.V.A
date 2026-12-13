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
"""Acceptation de la FILE UNIQUE et du CONTRAT DE FIL — étape 2.

C'est la partie que personne ne teste et qui tombe en production, sous charge.
Ce banc existe pour empêcher cinq défauts, tous constatés dans la version
archivée.

  • **Deux files.** Une pour l'écran, un créneau unique pour la voix. Deux
    questions pouvaient être affichées ensemble, et l'on répondait à la seconde
    ce qui était destiné à la première. Le canal doit être un ATTRIBUT de la
    question, pas une file séparée — c'est la seule forme qui rende la
    sérialisation vraie.

  • **L'écrasement.** Armer une question vocale écrasait la précédente sans la
    résoudre : elle n'était ni annulée ni répondue, elle EXPIRAIT. Écraser
    n'est pas sérialiser, et la différence ne se voit qu'au moment où l'on
    cherche pourquoi une autorisation n'a jamais abouti.

  • **L'attente sans réveil.** La porte à l'écran attendait cinq minutes sur un
    verrou que rien n'interrompait, pendant que l'arbitrage, juste à côté,
    savait déjà se faire couper. Deux attentes du corps, deux comportements —
    et c'est la pièce de SÉCURITÉ qui avait le mauvais.

  • **Le fil bloqué.** Une méthode bloquante appelée depuis le fil d'interface
    arrête la boucle qui devait justement afficher la question. Ne pas tenir de
    VERROU n'y suffit pas : c'est le FIL qui est la ressource rare, et c'est
    lui qu'on éprouve ici, chronomètre en main.

  • **Un seul drapeau d'arrêt.** Le corps distingue l'arrêt de SESSION, qui ne
    se relève jamais, de la coupure de TOUR, que l'ouverture du tour suivant
    lève. Les fondre fait qu'une phrase efface un ordre d'arrêt, et la file se
    vide entièrement avant de rendre la main.

Enfin, une règle qui traverse tout le fichier : **une question interrompue ne
vaut NI accord NI refus** (invariant 9). Les trois issues restent distinctes, ou
bien on impute à l'utilisateur un refus qu'il n'a pas prononcé.

    python tests/etape2_questions.py
"""

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.porte import validation as vd
from core.porte.questions import (ARBITRAGE, AUTORISATION, ECHEANCE_MAX_S,
                                  ECRAN, EMBARQUEMENT, FileQuestions, Question,
                                  VOCAL)

RACINE = Path(__file__).resolve().parent.parent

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


def q(titre="q", canal=ECRAN, genre=AUTORISATION, delai=8.0, **kw):
    return Question(genre=genre, titre=titre, options=["Oui", "Non"],
                    canal=canal, delai=delai, **kw)


class Horloge:
    """Le temps se maîtrise. Un banc qui dort pour éprouver un délai est un
    banc qui échouera un jour sur une machine chargée."""

    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def avancer(self, d):
        self.t += d


def poseur(f, question, sortie, cle=None):
    """Un fil de travail : il pose, il attend, il note ce qu'il a reçu."""
    def _courir():
        sortie[cle if cle is not None else question.titre] = f.poser(question)
    t = threading.Thread(target=_courir, daemon=True)
    t.start()
    return t


def attendre_que(predicat, limite=3.0):
    """Attend qu'une condition devienne vraie. Rend faux si le délai passe."""
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        if predicat():
            return True
        time.sleep(0.005)
    return False


# ============================================================================
print("— A. UNE seule file : le canal est un attribut, pas une file —")
# ============================================================================
f = FileQuestions()
sortie = {}
t1 = poseur(f, q("écran", canal=ECRAN), sortie)
attendre_que(lambda: f.en_attente() >= 1)
t2 = poseur(f, q("voix", canal=VOCAL), sortie)
attendre_que(lambda: f.en_attente() >= 2)

premiere = f.prochaine()
seconde = f.prochaine()
egal("la première question sortie est bien la première posée",
     premiere.titre if premiere else None, "écran")
cas("… et une question de l'AUTRE canal ne double pas la file : elle attend "
    "son tour comme les autres", seconde is None, detail=str(seconde))
egal("les deux sont bien comptées ensemble", f.en_attente(), 2)

f.repondre(premiere.id, "Oui")
attendre_que(lambda: sortie.get("écran") is not None)
troisieme = f.prochaine()
egal("… et la vocale sort ensuite, dans l'ordre",
     troisieme.titre if troisieme else None, "voix")
egal("son canal a bien voyagé avec elle", troisieme.canal, VOCAL)
f.repondre(troisieme.id, "Non")
for t in (t1, t2):
    t.join(2)
egal("chacune a reçu SA réponse", sortie, {"écran": "Oui", "voix": "Non"})

# ============================================================================
print()
print("— B. Jamais d'écrasement : trois fils, aucune question perdue —")
# ============================================================================
f = FileQuestions()
sortie = {}
fils = []
for i in range(3):
    fils.append(poseur(f, q(f"q{i}"), sortie))
    attendre_que(lambda n=i: f.en_attente() >= n + 1)

egal("les trois sont en file", f.en_attente(), 3)
une = f.prochaine()
egal("… une seule est présentée", une.titre, "q0")
cas("… et prochaine() n'en rend pas d'autre tant qu'elle n'est pas résolue : "
    "une question en cours en BLOQUE une autre",
    f.prochaine() is None and f.prochaine() is None)
egal("… les deux autres sont TOUJOURS là, ni perdues ni résolues",
     f.en_attente(), 3)
cas("… et aucun de leurs appelants n'a été réveillé",
    sortie == {}, detail=str(sortie))

recus = []
while True:
    x = f.prochaine()
    if x is None:
        if f.en_attente() == 0:
            break
        # Une question est en cours : on la résout pour faire avancer la file.
        encours = f.en_cours()
        if encours is None:
            break
        recus.append(encours.titre)
        f.repondre(encours.id, "Oui")
        continue
    recus.append(x.titre)
    f.repondre(x.id, "Oui")
for t in fils:
    t.join(2)
egal("elles sortent dans l'ordre où elles ont été posées — sinon ce n'est pas "
     "une file", recus, ["q0", "q1", "q2"])
egal("… et chacune a été résolue, une fois", sorted(sortie),
     ["q0", "q1", "q2"])

# ============================================================================
print()
print("— C. Le CONTRAT DE FIL : qui bloque, qui ne bloque pas —")
# ============================================================================
f = FileQuestions()
sortie = {}
depart = time.monotonic()
t = poseur(f, q("bloquante", delai=1.0), sortie)
attendre_que(lambda: f.en_attente() >= 1)
cas("poser() BLOQUE son appelant : au bout d'un instant, il n'a rien rendu",
    "bloquante" not in sortie)

# Le fil « interface » doit pouvoir tout faire pendant ce temps-là.
fils = []
for i in range(12):
    fils.append(poseur(f, q(f"charge{i}", delai=6.0), sortie))
attendre_que(lambda: f.en_attente() >= 13)

t0 = time.monotonic()
vue = f.prochaine()
n = f.en_attente()
e = f.entete()
c = f.en_cours()
f.repondre(vue.id, "Oui")
duree = time.monotonic() - t0
cas("AUCUN VERROU N'EST TENU PENDANT UNE ATTENTE : avec 13 fils bloqués, le "
    "fil d'interface enchaîne prochaine + en_attente + entete + en_cours + "
    "repondre sans jamais attendre",
    duree < 0.25, detail=f"{duree * 1000:.1f} ms")
cas("… et il a bien vu la file pleine", n == 13 and c is not None,
    detail=f"n={n}")
egal("l'entête dit combien il en reste : sans lui on répond aux dernières "
     "sans les lire", e, "1 sur 13")

# Appariement : chacun sa réponse, sous charge.
while f.en_attente():
    x = f.prochaine() or f.en_cours()
    if x is None:
        break
    f.repondre(x.id, f"réponse-{x.titre}")
for th in fils + [t]:
    th.join(3)
mauvais = [k for k, v in sortie.items()
           if k.startswith("charge") and v != f"réponse-{k}"]
cas("chaque appelant reçoit BIEN son propre choix, jamais celui d'un voisin",
    not mauvais, detail=str(mauvais[:3]))

f = FileQuestions()
t0 = time.monotonic()
cas("prochaine() sur une file vide rend immédiatement, sans attendre",
    f.prochaine() is None and (time.monotonic() - t0) < 0.05)

# ============================================================================
print()
print("— D. Le ⏹ et le barge-in (§ 3.5, règle 5) —")
# ============================================================================
f = FileQuestions()
sortie = {}
fils = [poseur(f, q(f"i{i}", delai=30.0), sortie) for i in range(4)]
attendre_que(lambda: f.en_attente() >= 4)
presentee = f.prochaine()
cas("une question est en cours de présentation", presentee is not None)

n = f.interrompre("bouton ⏹")
egal("interrompre() résout TOUTES les pendantes, celle en cours comprise", n, 4)
cas("… et rend leur nombre", n == 4)
for th in fils:
    th.join(3)
egal("chacune rend None à son appelant", sorted(set(sortie.values()),
                                                 key=str), [None])
cas("… NI accord NI refus (invariant 9) : les trois issues restent distinctes",
    all(v is None for v in sortie.values()))
egal("le motif est lisible", f.interrompu(), "bouton ⏹")
egal("la file est vide", f.en_attente(), 0)

t0 = time.monotonic()
r = f.poser(q("après la coupure"))
duree = time.monotonic() - t0
cas("poser() PENDANT une coupure rend None IMMÉDIATEMENT — une question "
    "ouverte après le ⏹ paraîtrait en être la conséquence",
    r is None and duree < 0.1, detail=f"{r!r} en {duree * 1000:.0f} ms")
egal("… et rien n'est entré en file", f.en_attente(), 0)

egal("interrompre() sur une file vide rend 0", FileQuestions().interrompre("x"),
     0)

# ============================================================================
print()
print("— E. Les DEUX niveaux d'arrêt (§ 4.2) —")
# ============================================================================
f = FileQuestions()
f.interrompre("barge-in")
egal("une coupure de TOUR se lit", f.interrompu(), "barge-in")
cas("… et reprendre() la lève : c'est l'ouverture du tour suivant", f.reprendre())
egal("… le motif disparaît", f.interrompu(), "")
_s = {}
_t = poseur(f, q("après la reprise"), _s)
attendre_que(lambda: f.en_attente() >= 1)
_v = f.prochaine()
cas("… et l'on peut de nouveau poser : la coupure de tour n'a rien fermé "
    "définitivement", _v is not None, detail=str(_v))
if _v:
    f.repondre(_v.id, "Oui")
_t.join(2)
egal("… avec une vraie réponse au bout", _s.get("après la reprise"), "Oui")

f = FileQuestions()
f.interrompre("arrêt de session", definitif=True)
egal("un arrêt de SESSION se lit aussi", f.interrompu(), "arrêt de session")
cas("… mais reprendre() ÉCHOUE : il ne se relève jamais", not f.reprendre())
egal("… et le motif reste", f.interrompu(), "arrêt de session")
egal("… et toute question posée ensuite rend None", f.poser(q("après")), None)

f = FileQuestions()
f.interrompre("arrêt", definitif=True)
f.interrompre("barge-in")
f.reprendre()
egal("l'arrêt de session PRIME sur la coupure de tour, et une phrase ne "
     "l'efface pas", f.interrompu(), "arrêt")

# ============================================================================
print()
print("— E2. UN SEUL DRAPEAU : la file ne tient pas le sien à côté —")
# ============================================================================
# La file portait un second drapeau, avec la même règle des deux niveaux que
# l'`Interruption` de la voix. Un ⏹ levait les deux ; le seul `ouvrir_tour()`
# de l'application n'en baissait qu'un. L'autre restait levé POUR LE RESTE DE
# LA SÉANCE, et l'on n'entendait plus la synthèse, 🔄 s'annulait tout seul, et
# une capture d'écran mourait au sas sans jamais atteindre le collage.
from core.voix.parole import Interruption                          # noqa: E402

_i = Interruption()
_f = FileQuestions(interruption=_i)

_f.interrompre("bouton ⏹")
egal("ce que la file lève, la VOIX le lit", _i.leve(), "bouton ⏹")
_i2 = Interruption()
_f2 = FileQuestions(interruption=_i2)
_i2.lever("barge-in")
egal("… et réciproquement : ce que la voix lève, la file le lit",
     _f2.interrompu(), "barge-in")

egal("l'ouverture du tour par la VOIX baisse le drapeau de la file — c'est le "
     "geste qui manquait, et il n'en existe qu'un",
     (_i.ouvrir_tour() > 0, _f.interrompu()), (True, ""))
_f.interrompre("bouton ⏹")
egal("… et l'ouverture par la FILE le baisse pour la voix",
     (_f.reprendre(), _i.leve()), (True, ""))

_i3 = Interruption()
_f3 = FileQuestions(interruption=_i3)
_f3.interrompre("fermeture", definitif=True)
cas("l'arrêt de SESSION traverse le partage : la voix ne le relève pas",
    _i3.ouvrir_tour() < 0 and _i3.leve() == "fermeture")
cas("… et la file non plus", not _f3.reprendre())

_f4 = FileQuestions()
_f4.interrompre("seule")
egal("sans drapeau fourni, la file en tient un local et se comporte pareil — "
     "un banc n'a pas à traîner la moitié de l'application",
     (_f4.interrompu(), _f4.reprendre(), _f4.interrompu()),
     ("seule", True, ""))

# ============================================================================
print()
print("— F. L'échéance : expirer n'est pas refuser —")
# ============================================================================
h = Horloge()
f = FileQuestions(horloge=h, pas=0.01)
sortie = {}
t = poseur(f, q("courte", delai=5.0), sortie)
attendre_que(lambda: f.en_attente() >= 1)
h.avancer(6.0)
t.join(3)
egal("une question qui expire rend None, pas un refus", sortie.get("courte"),
     None)
egal("… et elle est retirée de la file", f.en_attente(), 0)

h = Horloge()
f = FileQuestions(horloge=h, pas=0.01)
sortie = {}
t1 = poseur(f, q("expirée", delai=5.0), sortie)
attendre_que(lambda: f.en_attente() >= 1)
t2 = poseur(f, q("valide", delai=100.0), sortie)
attendre_que(lambda: f.en_attente() >= 2)
h.avancer(6.0)
vue = None
attendre_que(lambda: f.en_attente() <= 1)
vue = f.prochaine()
egal("prochaine() ne présente JAMAIS une question déjà expirée : elle passe à "
     "la suivante", vue.titre if vue else None, "valide")
cas("… donc une question morte n'affame pas celles qui suivent", vue is not None)
f.repondre(vue.id, "Oui")
for th in (t1, t2):
    th.join(3)

f = FileQuestions()
cas("une attente sans délai déclaré est BORNÉE plutôt qu'infinie "
    f"(invariant 10) — {ECHEANCE_MAX_S:.0f} s",
    ECHEANCE_MAX_S > 0 and ECHEANCE_MAX_S < 3600)

# ============================================================================
print()
print("— G. L'entête, et la robustesse ordinaire —")
# ============================================================================
f = FileQuestions()
sortie = {}
t = poseur(f, q("seule"), sortie)
attendre_que(lambda: f.en_attente() >= 1)
egal("une seule question n'affiche pas d'entête : « 1 sur 1 » n'apprend rien",
     f.entete(), "")
vue = f.prochaine()

egal("repondre() avec un id inconnu rend False sans rien casser",
     f.repondre(999999, "Oui"), False)
egal("… et la question en cours est intacte",
     f.en_cours().titre if f.en_cours() else None, "seule")
cas("repondre() avec le bon id résout", f.repondre(vue.id, "Oui"))
egal("… et une seconde fois rend False, sans réveiller deux fois",
     f.repondre(vue.id, "Non"), False)
t.join(2)
egal("… l'appelant garde la PREMIÈRE réponse", sortie.get("seule"), "Oui")

f = FileQuestions()
egal("en_cours() sur une file vide rend None", f.en_cours(), None)
egal("en_attente() sur une file vide rend 0", f.en_attente(), 0)
egal("entete() sur une file vide rend une chaîne vide", f.entete(), "")

# ============================================================================
print()
print("— H. La réentrance : le corps appelle le module, qui rappelle le corps —")
# ============================================================================
f = FileQuestions()
sortie = {}
resultat_imbrique = {}


def module_qui_rappelle():
    """Un module appelé par le corps, et qui repose une question au corps.

    C'est le § 3.5 en action. Ce qui doit être vrai : le second appel n'est pas
    bloqué par le premier au point de ne jamais se résoudre, et le fil
    d'interface continue de tourner pendant les deux.
    """
    sortie["externe"] = f.poser(q("externe", delai=6.0))


t = threading.Thread(target=module_qui_rappelle, daemon=True)
t.start()
attendre_que(lambda: f.en_attente() >= 1)
vue = f.prochaine()


def presenter_puis_reposer():
    # Le « présentateur » découvre qu'il lui faut une seconde réponse.
    resultat_imbrique["interne"] = f.poser(q("interne", delai=6.0))


t2 = threading.Thread(target=presenter_puis_reposer, daemon=True)
t2.start()
attendre_que(lambda: f.en_attente() >= 2)
cas("une question posée PENDANT qu'une autre est présentée entre en file, "
    "elle n'écrase rien", f.en_attente() == 2, detail=str(f.en_attente()))
f.repondre(vue.id, "Oui")
t.join(3)
suivante = f.prochaine()
cas("… et elle est présentée dès que la première est résolue",
    suivante is not None and suivante.titre == "interne",
    detail=str(suivante.titre if suivante else None))
f.repondre(suivante.id, "Non")
t2.join(3)
egal("les deux appelants ont chacun leur réponse",
     (sortie.get("externe"), resultat_imbrique.get("interne")), ("Oui", "Non"))

# ============================================================================
print()
print("— I. Sous charge : rien ne se perd, rien ne se dédouble —")
# ============================================================================
for essai in range(3):
    f = FileQuestions()
    sortie = {}
    fils = [poseur(f, q(f"c{i}", delai=20.0), sortie, cle=f"c{i}")
            for i in range(40)]
    attendre_que(lambda: f.en_attente() >= 40, limite=5)
    vus = []
    fin = time.monotonic() + 10
    while f.en_attente() and time.monotonic() < fin:
        x = f.prochaine() or f.en_cours()
        if x is None:
            continue
        vus.append(x.id)
        f.repondre(x.id, f"r-{x.titre}")
    for th in fils:
        th.join(3)
    if len(sortie) != 40 or len(set(vus)) != len(vus):
        cas(f"essai {essai + 1} : 40 fils, chaque question résolue UNE fois",
            False, detail=f"{len(sortie)} réponses, {len(vus)} présentations, "
                          f"{len(set(vus))} distinctes")
        break
    mauvais = [k for k, v in sortie.items() if v != f"r-{k}"]
    if mauvais:
        cas(f"essai {essai + 1} : appariement", False, detail=str(mauvais[:3]))
        break
else:
    cas("40 fils concurrents, 3 essais : toutes les questions résolues, "
        "chacune UNE fois, chacune appariée à son appelant — aucun fil ne "
        "reste pendu", True)

# ============================================================================
print()
print("— Z. LE DÉCOMPTE NE DOIT PAS MENTIR SUR CE QU'IL FERA —")
# ============================================================================
# DÉFAUT MESURÉ EN SÉANCE, et il a coûté un tour entier. La bulle annonçait
# « sans réponse, rien ne se passe ». C'est faux : sans réponse, la demande est
# REFUSÉE et le modèle en est informé. L'utilisateur a accordé une
# autorisation, laissé expirer la validation qui suivait — croyant que ne rien
# faire ne faisait rien — et Copilot lui a répondu que sa capture était
# refusée.
#
# Le vocabulaire interne dit « ni accord, ni refus imputé à l'utilisateur »
# (invariant 9), et c'est juste du point de vue de ce qu'on lui reproche. Mais
# l'écran décrit ce qui va ARRIVER, pas la façon dont on le comptabilise.
from tests.lecture_code import code_seul

# LE CODE SEUL, hors commentaires et docstrings : l'explication du défaut cite
# forcément la phrase fautive, et un banc qui lirait le fichier entier
# retomberait sur son propre récit.
_bulles = code_seul(RACINE / "core" / "ui" / "bulles.py")
cas("le décompte ne promet PLUS que rien ne se passera",
    "rien ne se passe" not in _bulles, detail=_bulles[:0])
cas("… il annonce le refus", "ce sera refusé" in _bulles)
cas("… sauf quand la question porte un DÉFAUT — un embarquement en a un, et "
    "le silence vaut alors ce défaut, pas un refus",
    "on retient" in _bulles and "EMBARQUEMENT" in _bulles)

# LE DÉLAI N'EST PAS CELUI D'UN RÉFLEXE : c'est le temps de LIRE ce qu'on
# s'apprête à envoyer. Il valait douze secondes, et une même action en pose
# souvent DEUX à la suite — l'autorisation du droit, puis la validation de ce
# qui remonte. On répond à la première, on lève les yeux, la seconde a expiré.
cas("une validation laisse au moins une demi-minute — douze secondes "
    "suffisaient à peine à comprendre de quoi la question parlait, et ne "
    "laissaient aucune chance quand deux questions se suivent",
    vd.DELAI_REPONSE_S >= 30.0, detail=f"{vd.DELAI_REPONSE_S} s")
cas("… et l'échéance d'une question SANS délai déclaré reste bien plus "
    "longue : ce n'est pas un délai de réponse, c'est la borne au-delà de "
    "laquelle plus aucun fil ne doit rester pendu",
    ECHEANCE_MAX_S > vd.DELAI_REPONSE_S,
    detail=f"{ECHEANCE_MAX_S} s contre {vd.DELAI_REPONSE_S} s")


# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
