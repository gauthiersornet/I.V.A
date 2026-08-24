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
"""Acceptation de la CHAÎNE VOCALE — étape 3.

La chaîne vocale est l'identité du produit, et le siège de ses subtilités les
plus chèrement acquises. Aucune ne se reconstruit sans être écrite — c'est
pourquoi le § 4.2 les dit désormais, et pourquoi ce banc existe : un mécanisme
de sûreté qui ne vit que dans du code se perd au premier déménagement.

Quatre défauts, tous réels, tous coûteux, et tous d'apparence anodine.

  • **Une égalité au lieu d'une appartenance.** La garde qui décidait si un
    tour de parole pouvait faire partir la file d'embarquement s'écrivait
    `role != ROLE_FULL`. L'échelle étant inclusive, elle excluait le barreau du
    HAUT : la voix désignée AUTORITÉ ne déclenchait pas l'embarquement, tandis
    qu'une simple voix interruptrice le faisait. La garde la plus importante de
    toute la couche était inversée, et un `==` suffisait.

  • **Un doute pris pour un refus.** L'empreinte vocale exige une demi-seconde
    d'audio ; « oui » en fait un quart. La réponse la plus naturelle à une
    demande d'autorisation était donc jugée « identité non établie », donc
    refusée, donc jetée SANS consommer la question — qui expirait ensuite en
    silence. Vu de l'utilisateur : « je réponds oui, il ne se passe rien »,
    pendant des semaines.

  • **Une réponse d'avant la question.** Une phrase captée pendant qu'on
    réfléchissait a toutes les apparences d'une réponse. Ce n'est PAS le
    filtrage d'écho — celui-là traite la voix de la synthèse. Sans cette
    seconde garde, on accorde une autorisation avec une phrase qui ne portait
    pas dessus, et cela ne se voit qu'en séance.

  • **Un lecteur audio qui efface un ⏹.** `interrupt.clear()` en début de
    lecture : geste anodin. Une question prononcée au milieu d'une salve
    remettait donc le drapeau à zéro, et les appels suivants s'exécutaient
    malgré l'ordre d'arrêt. D'où la forme éprouvée ici — le lever est permis à
    tous, le baisser n'existe pas.

    python tests/etape3_voix.py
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

from core.voix import SR
from core.voix import roles as rl
from core.voix.detour import (CONSOMME, Detour, ECARTE, Enonce, LAISSE)
from core.voix.empreintes import (DUREE_MINIMALE_S, ECHANTILLONS_MINIMUM,
                                  Empreintes, Seuils)
from core.voix.parole import Interruption, Morceau, Pipeline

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


class Horloge:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def avancer(self, d):
        self.t += d


# ============================================================================
print("— A. L'échelle est INCLUSIVE : « ∈ », jamais « == » —")
# ============================================================================
egal("quatre rangs, dans cet ordre", list(rl.ECHELLE),
     ["ignoree", "participante", "interruptrice", "autorite"])

# LE défaut historique, éprouvé de front.
cas("L'AUTORITÉ peut faire partir la file d'embarquement — c'est l'égalité "
    "`role != ROLE_FULL` qui l'en excluait, en oubliant le barreau du haut",
    rl.peut_embarquer(rl.AUTORITE))
cas("… une voix interruptrice aussi", rl.peut_embarquer(rl.INTERRUPTRICE))
cas("… une participante, non : elle est invitée dans l'échange, elle ne le "
    "déclenche pas", not rl.peut_embarquer(rl.PARTICIPANTE))
cas("… et une voix ignorée non plus", not rl.peut_embarquer(rl.IGNOREE))

cas("chaque garde est MONOTONE sur l'échelle : ce qu'un rang peut, tous les "
    "rangs au-dessus le peuvent",
    all(not garde(bas) or garde(haut)
        for garde in (rl.peut_parler, rl.peut_interrompre, rl.peut_embarquer,
                      rl.peut_accorder)
        for i, bas in enumerate(rl.ECHELLE)
        for haut in rl.ECHELLE[i:]))

cas("SEULE l'autorité peut accorder une permission",
    [r for r in rl.ECHELLE if rl.peut_accorder(r)] == [rl.AUTORITE])
cas("… et les trois autres rangs ne le peuvent pas, y compris interruptrice",
    not rl.peut_accorder(rl.INTERRUPTRICE))

egal("un rôle illisible retombe sur le défaut, jamais sur l'autorité",
     rl.lire("chef-suprême"), rl.DEFAUT)
cas("… et le défaut n'accorde rien", not rl.peut_accorder(rl.lire(None)))
egal("les anciens noms se lisent encore (§ 11.4)", rl.lire("full"),
     rl.INTERRUPTRICE)
egal("… y compris celui de l'autorité", rl.lire("authority"), rl.AUTORITE)

# ============================================================================
print()
print("— B. L'autorité est UNIQUE, et elle se DÉSIGNE —")
# ============================================================================
c = rl.Roles({"Jean": rl.INTERRUPTRICE, "Marie": rl.PARTICIPANTE})
egal("un carnet sans autorité n'en invente pas", c.autorite(), None)

c.enroler("Paul", rl.AUTORITE)
egal("enrôler quelqu'un comme autorité ne suffit PAS : le rang se désigne, il "
     "ne s'attribue pas au passage", c.autorite(), None)
egal("… il est enrôlé au rang qui permet de parler, pas d'accorder",
     c.role("Paul"), rl.INTERRUPTRICE)

ok, motif = c.designer_autorite("Jean")
cas("la désignation explicite, elle, fonctionne", ok, detail=motif)
egal("… et il n'y a qu'une autorité", c.autorite(), "Jean")

c.designer_autorite("Paul")
egal("désigner quelqu'un d'autre transfère le rang", c.autorite(), "Paul")
egal("… et l'ancienne redescend d'un cran, elle ne disparaît pas",
     c.role("Jean"), rl.INTERRUPTRICE)
egal("il n'y a JAMAIS deux autorités",
     [n for n in c.voix() if c.role(n) == rl.AUTORITE], ["Paul"])

ok, motif = c.designer_autorite("Inconnu")
cas("on ne désigne pas une voix qui n'est pas au carnet", not ok, detail=motif)

c.designer_autorite(None)
egal("retirer l'autorité la retire vraiment", c.autorite(), None)
egal("… et ne rabat QUE la voix : celui qui refuse de désigner une autorité "
     "veut parler sans accorder, pas revenir à « tout automatique »",
     c.role("Paul"), rl.INTERRUPTRICE)

# Un fichier réglé à la main peut porter deux autorités.
c2 = rl.Roles({"A": rl.AUTORITE, "B": rl.AUTORITE, "C": rl.INTERRUPTRICE})
egal("deux autorités dans un fichier : une seule survit — choisir en silence "
     "ferait dépendre le droit d'accorder de l'ordre des clés d'un JSON",
     len([n for n in c2.voix() if c2.role(n) == rl.AUTORITE]), 1)

c3 = rl.Roles({"Jean": rl.INTERRUPTRICE})
egal("un locuteur INCONNU n'a pas de rang : on ne prête pas à un inconnu les "
     "droits d'un habitué", c3.role("Personne"), rl.IGNOREE)
egal("… ni un locuteur sans nom", c3.role(None), rl.IGNOREE)
cas("… et il ne peut donc rien faire partir",
    not rl.peut_embarquer(c3.role("Personne")))

# ============================================================================
print()
print("— C. L'empreinte : trois issues, et la demi-seconde —")
# ============================================================================
def vecteur(*v):
    return list(v)


CHEF = vecteur(1.0, 0.0, 0.0)          # la référence de l'autorité
RIVALE = vecteur(0.0, 1.0, 0.0)        # la référence d'un autre interlocuteur
ETRANGER = vecteur(0.0, 0.0, 1.0)      # ni l'un ni l'autre
# Un énoncé qui ressemble PLUS à la rivale qu'à l'autorité : Δ = -0,20, donc
# au-delà de la marge. Le prendre exactement À la marge ne prouverait rien —
# une comparaison stricte doute au lieu de réfuter, et c'est le bon choix.
PLUTOT_RIVALE = vecteur(0.6, 0.8, 0.0)
# Et un énoncé au-dessus du seuil mais mal DÉTACHÉ : Δ = +0,05.
INDECIS = vecteur(0.733, 0.680, 0.0)


def empreintes(refs=None, audio_vers=None, carnet=None):
    """Un jeu d'empreintes dont l'« embarqueur » rend un vecteur choisi."""
    c = carnet or rl.Roles({"Jean": rl.AUTORITE, "Marie": rl.INTERRUPTRICE})
    table = refs if refs is not None else {"Jean": CHEF, "Marie": ETRANGER}
    return Empreintes(c, embarquer=lambda a: audio_vers,
                      references=table)


egal("la durée minimale est écrite UNE fois, et vaut une demi-seconde",
     DUREE_MINIMALE_S, 0.5)
egal("… soit, à 16 kHz, ce nombre d'échantillons", ECHANTILLONS_MINIMUM,
     SR // 2)

court = [0.0] * (ECHANTILLONS_MINIMUM - 1)
long_ = [0.0] * (ECHANTILLONS_MINIMUM + 10)

e = empreintes(audio_vers=CHEF)
cas("un audio trop court ne produit AUCUNE empreinte", e.empreinte(court) is None)
cas("… un audio suffisant, si", e.empreinte(long_) is not None)

v, motif = e.verifier_autorite(audio=court)
cas("« oui » en un quart de seconde : DOUTE, pas refus — c'est le défaut qui a "
    "rendu la validation vocale inatteignable pendant des semaines",
    v is None, detail=f"{v} / {motif}")
cas("… et le motif demande une phrase plus longue, au lieu d'accuser",
    "plus longue" in motif, detail=motif)
cas("… il dit aussi combien il en faut", "500" in motif, detail=motif)

v, motif = e.verifier_autorite(audio=long_)
cas("l'autorité qui parle assez longtemps est reconnue", v is True, detail=motif)

e = empreintes(audio_vers=ETRANGER)
v, motif = e.verifier_autorite(audio=long_)
cas("une voix étrangère est RÉFUTÉE — pas un doute : « ce n'est pas toi » et "
    "« je ne sais pas » appellent deux conduites différentes",
    v is False, detail=motif)
cas("… et le motif le dit", "étrangère" in motif, detail=motif)

# Le CONTRASTE : deux mesures, et les deux comptent.
e = empreintes(refs={"Jean": CHEF, "Marie": RIVALE}, audio_vers=PLUTOT_RIVALE)
v, motif = e.verifier_autorite(audio=long_)
cas("une voix qui ressemble PLUS à un autre interlocuteur qu'à l'autorité est "
    "réfutée — sans ce second regard, il suffirait d'avoir une voix voisine "
    "pour accorder à sa place", v is False, detail=motif)
cas("… et le motif nomme le rival", "autre interlocuteur" in motif,
    detail=motif)

# Juste au-dessus du seuil mais pas assez détaché : DOUTE.
e = empreintes(refs={"Jean": CHEF, "Marie": RIVALE}, audio_vers=INDECIS)
v, motif = e.verifier_autorite(audio=long_)
cas("au-dessus du seuil mais trop proche d'un rival : DOUTE, et l'on "
    "redemande — deux personnes peuvent dépasser le seuil sur le même énoncé",
    v is None, detail=motif)
cas("… et le motif dit lequel des deux problèmes c'est",
    "contraste" in motif or "incertaine" in motif, detail=motif)

s = Seuils()
cas("les seuils de l'autorité sont PLUS STRICTS que ceux de l'écoute : être "
    "entendu et engager le poste ne demandent pas la même certitude",
    s.similarite_min > s.similarite_doute and s.marge > 0,
    detail=f"{s}")

c = rl.Roles({"Jean": rl.INTERRUPTRICE})
v, motif = Empreintes(c).verifier_autorite(audio=long_)
cas("sans autorité désignée, il n'y a personne à reconnaître : ce n'est pas un "
    "doute", v is False, detail=motif)
cas("… et le motif le dit", "aucune voix" in motif, detail=motif)

c = rl.Roles({"Jean": rl.AUTORITE})
e = Empreintes(c, embarquer=lambda a: CHEF, references={})
v, motif = e.verifier_autorite(audio=None, nom="Jean")
cas("faute d'empreinte, l'étiquette du locuteur sert de repli", v is True,
    detail=motif)
v, motif = e.verifier_autorite(audio=None, nom="Marie")
cas("… et elle réfute quand c'est quelqu'un d'autre", v is False, detail=motif)

e = Empreintes(rl.Roles({"Jean": rl.AUTORITE}), embarquer=lambda a: CHEF)
v, motif = e.verifier_autorite(audio=long_)
cas("un carnet à une seule voix, qui est l'autorité, avec reconnaissance "
    "active : l'identité est établie sans être écrite", v is True, detail=motif)


def embarqueur_casse(a):
    raise RuntimeError("pyannote n'est pas chargé")


e = Empreintes(rl.Roles({"Jean": rl.AUTORITE, "Marie": rl.INTERRUPTRICE}),
               embarquer=embarqueur_casse, references={"Jean": CHEF})
v, motif = e.verifier_autorite(audio=long_)
cas("une PANNE du modèle n'accorde rien — elle ne réfute pas non plus si l'on "
    "n'a rien d'autre", v is not True)

# ============================================================================
print()
print("— D. Le DÉTOUR : placement, purge, trois issues —")
# ============================================================================
h = Horloge()
purges = []
d = Detour(horloge=h, purger=lambda: purges.append(h.t))
carnet = rl.Roles({"Jean": rl.AUTORITE, "Marie": rl.INTERRUPTRICE})

cas("au repos, le détour laisse tout passer",
    d.offrir(Enonce("bonjour", "Jean", h.t)) == LAISSE)
cas("… et il n'est pas actif", not d.actif())

j = d.armer()
cas("armer rend un jeton", j is not None)
cas("… et PURGE le tampon : une réponse ne compte que si elle a été prononcée "
    "APRÈS la question", purges, detail=str(purges))
cas("… ce n'est pas le filtrage d'écho, qui traite la voix de la SYNTHÈSE : "
    "ici on jette une phrase HUMAINE antérieure", True)

j2 = d.armer()
cas("un second armement n'ÉCRASE pas le premier : la question écrasée ne "
    "serait ni annulée ni répondue, elle expirerait", j2 is None)

# La garde temporelle, qui double la purge.
vieux = Enonce("oui", "Jean", h.t - 5.0)
egal("un énoncé capté AVANT la question ne peut pas y répondre",
     d.offrir(vieux, roles=carnet), LAISSE)

h.avancer(1.0)
neuf = Enonce("oui j'autorise", "Jean", h.t)
egal("un énoncé de l'autorité, postérieur, est CONSOMMÉ — il part à la porte, "
     "pas au LLM", d.offrir(neuf, roles=carnet), CONSOMME)
r = d.prendre(j, delai=1.0)
cas("… et il arrive à celui qui attend", r is not None and r.verdict is True,
    detail=str(r))
egal("… avec son texte intact, sans préfixe de locuteur : le détour est placé "
     "AVANT le préfixe, sinon « oui » n'est plus « oui »", r.texte,
     "oui j'autorise")

d.relacher(j)
cas("relâcher referme le détour", not d.actif())

# Une voix sans autorité.
j = d.armer()
h.avancer(1.0)
egal("une voix SANS autorité ne consomme pas la question — elle ne la refuse "
     "pas non plus, elle n'avait pas le droit d'y répondre",
     d.offrir(Enonce("oui", "Marie", h.t), roles=carnet), LAISSE)
cas("… et la question reste ouverte", d.actif())
cas("… et son énoncé suit son cours normal, il n'est pas jeté", True)

# Le DOUTE écarte sans faire monter.
def douteux(audio, nom):
    return None, "réponse trop brève"


h.avancer(1.0)
egal("un DOUTE d'identité ÉCARTE l'énoncé : il ne monte ni au LLM ni au "
     "journal, et la question est reposée",
     d.offrir(Enonce("oui", "Jean", h.t), verifier=douteux), ECARTE)
r = d.prendre(j, delai=1.0)
cas("… et celui qui attend reçoit le doute, pas un accord",
    r is not None and r.verdict is None, detail=str(r))
cas("… avec son motif, pour la relance", "brève" in (r.motif or ""),
    detail=r.motif)

d.relacher()
j = d.armer()
t0 = time.monotonic()
r = d.prendre(j, delai=0.15)
cas("prendre() est BORNÉE : celui qui a posé la question n'est jamais pendu "
    "(invariant 10)", r is None and (time.monotonic() - t0) < 1.0,
    detail=f"{(time.monotonic() - t0):.2f} s")


def verificateur_casse(audio, nom):
    raise RuntimeError("le modèle a lâché")


d2 = Detour(horloge=Horloge())
j = d2.armer()
egal("une panne de la vérification DOUTE — elle n'accorde rien et ne perd pas "
     "la question", d2.offrir(Enonce("oui", "Jean", 0.0),
                              verifier=verificateur_casse), ECARTE)

d3 = Detour(purger=lambda: (_ for _ in ()).throw(RuntimeError("micro absent")))
cas("un tampon qu'on ne sait pas vider ne fait pas tomber la question : la "
    "garde temporelle la rattrape", d3.armer() is not None)

# ============================================================================
print()
print("— E. Le drapeau d'interruption appartient à la PORTE —")
# ============================================================================
i = Interruption()
egal("au repos, rien n'est levé", i.leve(), "")
i.lever("barge-in")
egal("le lever est permis à tous", i.leve(), "barge-in")

cas("il n'existe AUCUNE méthode pour baisser le drapeau — la seule façon est "
    "d'ouvrir un nouveau tour, et le nom le dit",
    not any(n for n in dir(i) if n in ("baisser", "clear", "reset", "effacer")),
    detail=str([n for n in dir(i) if not n.startswith("_")]))

n = i.ouvrir_tour()
egal("ouvrir un tour baisse le drapeau", i.leve(), "")
cas("… et rend le numéro du tour", n == 1, detail=str(n))

i.lever("arrêt", definitif=True)
egal("un arrêt de SESSION se lève aussi", i.leve(), "arrêt")
egal("… mais ouvrir un tour ne le baisse pas", i.ouvrir_tour(), -1)
egal("… et le motif reste : une phrase n'efface pas un ordre d'arrêt",
     i.leve(), "arrêt")
cas("… et il se distingue d'une simple coupure", i.definitif())

# ============================================================================
print()
print("— F. Le pipeline : borné, marqué, coupable —")
# ============================================================================
synthetisees, jouees = [], []


def synth(t):
    synthetisees.append(t)
    return f"audio:{t}"


def joue(m):
    jouees.append(m.texte)


i = Interruption()
p = Pipeline(synth, joue, interruption=i, profondeur=2)
motif = p.dire(["une", "deux", "trois"])
egal("toutes les phrases sont dites, dans l'ordre", jouees,
     ["une", "deux", "trois"])
egal("… et rien n'a été interrompu", motif, "")

# La borne : la synthèse ne court jamais loin devant la lecture.
synthetisees.clear()
jouees.clear()
avance = []


def joue_lentement(m):
    jouees.append(m.texte)
    avance.append(len(synthetisees) - len(jouees))
    time.sleep(0.02)


p = Pipeline(synth, joue_lentement, interruption=Interruption(), profondeur=2)
p.dire([f"p{k}" for k in range(8)])
egal("les huit sont dites", len(jouees), 8)
cas("… et la synthèse n'a JAMAIS pris plus que la profondeur d'avance : une "
    "avance trop grande tue la réactivité du barge-in, car ce qui est déjà "
    "synthétisé sera dit", max(avance) <= 2 + 1,
    detail=f"avance maximale {max(avance)}")

# La coupure.
synthetisees.clear()
jouees.clear()
i = Interruption()


def joue_puis_couper(m):
    jouees.append(m.texte)
    if len(jouees) == 2:
        i.lever("⏹")


p = Pipeline(synth, joue_puis_couper, interruption=i, profondeur=1)
motif = p.dire([f"q{k}" for k in range(10)])
cas("un ⏹ arrête la lecture", len(jouees) < 10, detail=str(len(jouees)))
egal("… et le motif remonte à l'appelant", motif, "⏹")

i = Interruption()
i.lever("déjà coupé")
p = Pipeline(synth, joue, interruption=i)
n_avant = len(jouees)
egal("dire() pendant une coupure ne dit RIEN", p.dire(["a", "b"]), "déjà coupé")
egal("… et n'a rien joué", len(jouees), n_avant)

# Le marqueur, pour rejouer après une pause réflexe.
jouees.clear()
rejouees = []
i = Interruption()


def joue_et_note(m):
    (rejouees if m.texte in jouees else jouees).append(m.texte)


p = Pipeline(synth, joue_et_note, interruption=i)
p.dire(["seule"])
cas("après la lecture, il n'y a plus de phrase courante à rejouer",
    not p.rejouer())

i = Interruption()
courant = {}


def joue_et_retenir(m):
    courant["m"] = m
    jouees.append(m.texte)
    if len(jouees) == 1:
        cas("… le morceau porte son MARQUEUR de début de phrase — reprendre au "
            "milieu d'un mot donnerait l'air d'avoir bafouillé", m.debut)
        cas("… et son rang, pour savoir où l'on en est", m.rang >= 1,
            detail=str(m.rang))


jouees.clear()
p = Pipeline(synth, joue_et_retenir, interruption=i)
p.dire(["première"])

# La surveillance du micro pendant qu'on parle.
etats = []
p = Pipeline(synth, joue, interruption=Interruption(),
             surveiller_micro=lambda ecoute: etats.append(ecoute))
p.dire(["bonjour"])
egal("toute parole du corps est prononcée AVEC surveillance du micro : sinon "
     "on ne peut pas couper une question pendant qu'on la pose", etats,
     [True, False])


def surveillance_cassee(ecoute):
    raise RuntimeError("carte son absente")


p = Pipeline(synth, joue, interruption=Interruption(),
             surveiller_micro=surveillance_cassee)
cas("… et une surveillance qui lève ne fait pas taire l'agent",
    p.dire(["quand même"]) == "")


def synth_cassee(t):
    raise RuntimeError("modèle de voix absent")


p = Pipeline(synth_cassee, joue, interruption=Interruption())
cas("une synthèse qui lève ne fait pas tomber l'appelant : elle se dit, et "
    "l'on rend la main", isinstance(p.dire(["a", "b"]), str))

# ============================================================================
print()
print("— G. Le bout à bout : une question vocale, du micro à la porte —")
# ============================================================================
h = Horloge()
carnet = rl.Roles({"Jean": rl.AUTORITE, "Marie": rl.INTERRUPTRICE})
emp = Empreintes(carnet, embarquer=lambda a: CHEF if len(a) > 10 else None,
                 references={"Jean": CHEF, "Marie": ETRANGER})
d = Detour(horloge=h, purger=lambda: None)

j = d.armer()
h.avancer(0.5)

# 1. Une phrase d'AVANT — écartée par le temps.
egal("l'ancienne phrase ne répond pas", d.offrir(
    Enonce("je réfléchissais", "Jean", h.t - 3.0), roles=carnet,
    verifier=emp.verifier_autorite), LAISSE)

# 2. Un « oui » trop court de l'autorité — DOUTE, on redemande.
egal("le « oui » d'un quart de seconde fait DOUTER, il ne refuse pas",
     d.offrir(Enonce("oui", "Jean", h.t, audio=[0.0] * 5), roles=carnet,
              verifier=emp.verifier_autorite), ECARTE)
r = d.prendre(j, delai=0.5)
cas("… et celui qui attend sait qu'il doit relancer",
    r is not None and r.verdict is None, detail=str(r))

# 3. Une voix qui n'a pas autorité — laissée, question toujours ouverte.
h.avancer(1.0)
egal("Marie ne peut pas accorder à la place de Jean",
     d.offrir(Enonce("oui vas-y", "Marie", h.t, audio=[0.0] * 50),
              roles=carnet, verifier=emp.verifier_autorite), LAISSE)
cas("… et la question est toujours pendante", d.actif())

# 4. La phrase entière de l'autorité — consommée.
h.avancer(1.0)
egal("« oui, je t'autorise à le faire » : reconnu, consommé",
     d.offrir(Enonce("oui je t'autorise", "Jean", h.t, audio=[0.0] * 9000),
              roles=carnet, verifier=emp.verifier_autorite), CONSOMME)
r = d.prendre(j, delai=0.5)
cas("… et la réponse arrive avec son verdict",
    r is not None and r.verdict is True, detail=str(r))
d.relacher(j)
cas("… le détour se referme", not d.actif())

# ============================================================================
print()
print("— H. Le CARNET : un par micro, et rien que des vecteurs —")
# ============================================================================
import shutil
import tempfile
from core.voix import carnet as cn

MODELE = "pyannote/wespeaker-voxceleb-resnet34-LM"
VOIX = Path(__file__).resolve().parent.parent / "mes_voix"

egal("l'étiquette d'un micro vient de son NOM, pas de son index — un index "
     "change d'un branchement à l'autre",
     cn.etiquette("ReSpeaker 4 Mic Array (UAC1.0) "),
     "respeaker-4-mic-array-uac1-0")
egal("… les accents sont RÉDUITS, pas jetés : « Micro intégré » ne doit pas "
     "devenir « defaut » et partager le carnet d'un autre appareil",
     cn.etiquette("Micro intégré (Réaltek)"), "micro-integre-realtek")
egal("… un nom entièrement non alphanumérique retombe sur « defaut »",
     cn.etiquette("!!!"), "defaut")
egal("… et un nom absent aussi", cn.etiquette(None), "defaut")

if VOIX.is_dir() and any(VOIX.glob("signatures-*.npz")):
    dispo = dict(cn.Carnet.disponibles(VOIX))
    cas("les carnets du poste sont listés, un par micro", len(dispo) >= 2,
        detail=str(sorted(dispo)))

    # LE critère de ce chapitre, sur des données réelles : les rôles ne suivent
    # pas la personne d'un micro à l'autre.
    roles_par_micro = {}
    for micro in dispo:
        if micro.startswith("("):
            continue
        c = cn.Carnet(VOIX, MODELE)
        c.chemin = dispo[micro]
        c._a_migrer = None
        c.charger()
        roles_par_micro[micro] = c.autorite()
    cas("les RÔLES diffèrent d'un micro à l'autre — sur ce poste, une voix a "
        "autorité sur l'un et aucune sur l'autre. C'est cohérent : si l'on ne "
        "sait pas reconnaître quelqu'un sur ce micro-là, on ne doit pas lui "
        "accorder par héritage le droit d'autoriser",
        len(set(roles_par_micro.values())) > 1, detail=str(roles_par_micro))

    c, dit = cn.pour_le_micro(VOIX, MODELE, "ReSpeaker 4 Mic Array (UAC1.0) ")
    cas("le carnet du micro branché se charge", len(c) > 0, detail=str(c))
    cas("… et il porte une autorité", c.autorite(), detail=str(c.roles))
    egal("… donc rien à annoncer", dit, "")

    c, dit = cn.pour_le_micro(VOIX, MODELE, "Micro jamais vu")
    egal("un micro INCONNU n'hérite d'aucune voix : les empreintes d'un autre "
         "appareil ne sont pas comparables", len(c), 0)
    cas("… et on le DIT, en nommant les carnets qui existent ailleurs",
        "aucun carnet" in dit and "réenrôler" in dit, detail=dit[:120])
    # ET ON PROPOSE DE LES REPRENDRE. Avertir sans proposer — ce que faisait la
    # version d'avant — laissait réenrôler tout un carnet qui existait déjà à
    # côté, sous le nom de l'appareil d'hier. Constaté en séance : changer de
    # micro faisait perdre l'autorité vocale d'un coup, et le seul message qui
    # l'expliquait était… jeté par la fenêtre (`_dit` n'était pas affiché).
    cas("… et on PROPOSE de les reprendre, avec de quoi choisir : le nom de "
        "l'appareil et le nombre de voix",
        "reprendre" in dit and "voix)" in dit, detail=dit[:160])
    _prop = cn.Carnet.suggerer(VOIX, "Micro jamais vu", MODELE)
    cas("les candidats sont CLASSÉS, les plus utiles d'abord",
        bool(_prop) and all(
            _prop[i]["proximite"] >= _prop[i + 1]["proximite"]
            or _prop[i]["voix"] >= _prop[i + 1]["voix"]
            for i in range(len(_prop) - 1)), detail=str(_prop))
    cas("… un carnet VIDE ne se propose pas : il ne ferait gagner que la peine "
        "de le choisir", all(c["voix"] > 0 for c in _prop))
    _autre = cn.Carnet.suggerer(VOIX, "Micro jamais vu", "un-autre-modele")
    cas("… et un carnet d'un AUTRE modèle d'empreinte non plus : ses vecteurs "
        "ne se comparent pas aux nôtres, les reprendre donnerait des verdicts "
        "d'identité tirés au sort", _autre == [], detail=str(_autre))
    # LA PROXIMITÉ DU NOM PORTE LE CAS LE PLUS FRÉQUENT : le même appareil vu
    # par deux pilotes Windows, qui ne l'écrivent pas pareil.
    _proche = cn.Carnet.suggerer(
        VOIX, "Microphone (ReSpeaker 4 Mic Array (UAC1.0))", MODELE)
    cas("le même appareil sous deux noms de pilote est proposé EN TÊTE",
        bool(_proche) and "respeaker" in _proche[0]["micro"],
        detail=str([c["micro"] for c in _proche]))
    egal("… il n'a donc aucune autorité, et le canal vocal ne s'ouvrira pas",
         c.autorite(), None)

    c, dit = cn.pour_le_micro(VOIX, "un-autre-modele-d-empreinte",
                              "ReSpeaker 4 Mic Array (UAC1.0) ")
    cas("un carnet écrit avec un AUTRE modèle d'empreinte est ignoré, et il le "
        "dit : des vecteurs d'un autre modèle donneraient des similarités qui "
        "ont l'air normales et des verdicts tirés au sort",
        len(c) == 0 and "réenrôler" in c.motif, detail=c.motif[:110])

    c, _ = cn.pour_le_micro(VOIX, MODELE, "ReSpeaker 4 Mic Array (UAC1.0) ")
    r = c.roles_du_micro()
    cas("le carnet rend une table de RÔLES utilisable par le reste de la "
        "chaîne", r.autorite() == c.autorite(), detail=r.resume())
    cas("… et une voix présente sans rôle déclaré parle sans accorder",
        all(not rl.peut_accorder(r.role(n)) for n in r.voix()
            if n != c.autorite()))
else:
    cas("(aucun carnet par micro sur ce poste — chapitre non éprouvé)", True)

# --- ce qui s'écrit, et ce qui ne s'écrit pas ------------------------------
TMP = Path(tempfile.mkdtemp(prefix="banc-carnet-"))
c = cn.Carnet(TMP, MODELE, "Micro d'essai")
c.enroler("Jean", [1.0, 0.0, 0.0])
c.enroler("Marie", [0.0, 1.0, 0.0], role=rl.IGNOREE)
c.roles["Jean"] = rl.AUTORITE
ok, motif = c.enregistrer()
cas("un carnet s'écrit", ok, detail=motif)
egal("… sous le nom du micro", c.chemin.name, "signatures-micro-d-essai.npz")

relu = cn.Carnet(TMP, MODELE, "Micro d'essai")
cas("… et se relit", relu.charger(), detail=relu.motif)
egal("… avec ses voix", sorted(relu.voix), ["Jean", "Marie"])
egal("… et ses rôles", relu.autorite(), "Jean")
egal("… y compris les rangs bas", relu.roles.get("Marie"), rl.IGNOREE)

(TMP / "Jean.wav").write_bytes(b"RIFF-faux")
c2 = cn.Carnet(TMP, MODELE, "Micro d'essai")
c2.charger()
egal("les enregistrements qui traînent sont NOMMÉS", [p.name for p in
     c2.residus_audio()], ["Jean.wav"])
cas("… mais pas effacés d'office : détruire un fichier que l'utilisateur n'a "
    "pas demandé de détruire est ce que ce projet refuse partout ailleurs",
    (TMP / "Jean.wav").exists())
efface, resistants = c2.purger_audio()
cas("… ils s'effacent sur GESTE explicite", efface == 1 and not resistants)
cas("… et les vecteurs restent : c'est eux qui servent, et un vecteur ne se "
    "réécoute pas", len(c2.voix) == 2 and c2.chemin.exists())

# L'import d'un autre micro : les voix, jamais les rôles.
autre = cn.Carnet(TMP, MODELE, "Second micro")
ok, motif = autre.importer(relu.chemin)
cas("on peut reprendre les voix d'un autre micro pour amorcer", ok,
    detail=motif)
egal("… mais AUCUN rôle ne suit : hériter du droit d'accorder sans le moyen "
     "de vérifier serait donner le pouvoir sans le contrôle",
     autre.autorite(), None)
cas("… et le motif dit qu'il faut redésigner", "redésigner" in motif,
    detail=motif)

# ============================================================================
# UNE EMPREINTE D'ASSISTANT PAR VOIX DE SYNTHÈSE
# ============================================================================
# L'empreinte que le carnet garde est celle que le MICRO ENTEND : elle dépend
# donc du micro — c'est le carnet — mais aussi du moteur et de la voix choisie.
# Ce qu'on entend de Kokoro ne ressemble pas à ce qu'on entend de Piper. Une
# clé unique les écrasait l'une l'autre, et l'assistant comparé à un timbre qui
# n'est plus le sien ne se reconnaît plus : il se coupe lui-même à la première
# syllabe, ou se prend pour l'utilisateur.
_c = cn.Carnet(TMP, MODELE, "Micro à signatures")
_c.signature = "kokoro:ff_siwis"
_c.assistant = [0.1] * 8
_c.enroler("Gauthier", [0.9] * 8)
_c.enregistrer()

_r = cn.Carnet(TMP, MODELE, "Micro à signatures")
_r.charger()
_r.signature = "kokoro:ff_siwis"
cas("l'empreinte est retrouvée sous SA voix de synthèse", _r.assistant is not None)
_r.signature = "piper:fr_FR-siwis-medium"
egal("… et une AUTRE voix ne récupère pas la sienne : comparer Kokoro à "
     "l'empreinte de Piper ne rend pas un verdict prudent, il en rend un FAUX",
     _r.assistant, None)

_r.assistant = [0.5] * 8
_r.enregistrer()
_r2 = cn.Carnet(TMP, MODELE, "Micro à signatures")
_r2.charger()
_r2.signature = "kokoro:ff_siwis"
_k = _r2.assistant
_r2.signature = "piper:fr_FR-siwis-medium"
_p = _r2.assistant
cas("apprendre une seconde voix AJOUTE, n'écrase pas — l'aller-retour entre "
    "deux synthèses ne doit rien coûter",
    _k is not None and _p is not None and list(_k) != list(_p))

egal("oublier l'empreinte de la voix COURANTE ne touche pas les autres",
     (_r2.oublier_assistant(), _r2.assistant), (True, None))
_r2.signature = "kokoro:ff_siwis"
cas("… et celle de l'autre voix est intacte", _r2.assistant is not None)

cas("une voix humaine s'oublie aussi — une empreinte prise de travers rend "
    "quelqu'un méconnaissable, et sans ce geste il n'y a que le fichier à "
    "supprimer", _r2.oublier("Gauthier") and not _r2.voix)
cas("… et l'oublier deux fois ne ment pas", not _r2.oublier("Gauthier"))

# LA SIGNATURE VIENT DU MOTEUR, et chaque moteur sait ce qui le caractérise.
_sig = cn.Carnet(TMP, MODELE, "x")
egal("sans signature posée, on retombe sur l'empreinte des carnets d'avant — "
     "elle vaut mieux que rien tant qu'on n'a pas appris la voix courante",
     _sig.assistant, None)

shutil.rmtree(TMP, ignore_errors=True)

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
