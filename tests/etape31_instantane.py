#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""Acceptation de L'INSTANTANÉ — étape 31. `docs/flux_des_chunks.md` § 2.2.

**Dans quelle situation cette parole a-t-elle été dite ?** Jusqu'au 2026-11-19
l'attribution posait la question au lecteur au moment où elle TRAITAIT le
segment, et elle ignorait la sortie (casque / haut-parleur) que le barge-in,
lui, connaissait. Trois conséquences, toutes au détriment de celui qui parle :

  • une phrase dite pendant que le modèle réfléchissait, traitée alors que la
    lecture venait de commencer, était jugée « pendant la synthèse » ;
  • au casque — où notre voix ne revient JAMAIS au micro — l'assistant
    concourait quand même, et pouvait gagner une phrase où il n'était pas ;
  • répéter à l'assistant ce qu'il venait de dire était pris pour son écho.

Ce banc tient quatre promesses :

  ① l'état de la synthèse est relevé à la CAPTURE et voyage avec le segment ;
  ② quand notre voix ne peut pas être dans le son, l'assistant ne concourt
     pas, rien ne se durcit, et le filet par le texte se retire ;
  ③ quand elle peut y être, RIEN ne change ;
  ④ chaque segment fermé laisse une ligne : sa situation, et son sort.

    python tests/etape31_instantane.py
"""

import logging
import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                               # noqa: E402

from core import config as cf                                    # noqa: E402
from core.voix import chaine as ch                               # noqa: E402
from core.voix import diarisation as di                          # noqa: E402
from core.voix import micro as mi                                # noqa: E402
from core.voix import moteurs as mt                              # noqa: E402
from core.voix import roles as rl                                # noqa: E402
from core.voix.moteurs import factice as fx                      # noqa: E402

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
TRAME = np.full(mt.TRAME, 0.1, dtype="float32")
GARDE = 1.5


class Memoire(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        self.lignes.append((record.levelno, record.getMessage()))


def journal(nom):
    j = logging.getLogger(nom)
    j.handlers[:] = []
    j.propagate = False
    j.setLevel(logging.DEBUG)
    j.memoire = Memoire()
    j.addHandler(j.memoire)
    return j


def config(**reglages):
    c = cf.Config(racine=RACINE)
    reglages = dict(dict(silence_ms=700, eou_patience_ms=1500,
                         eou_max_prolongations=2, min_speech_ms=400,
                         min_speech_hard_ms=150, use_turn_detector=False,
                         sortie_audio="auto", echo_guard_s=GARDE), **reglages)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


def trames(ms):
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


class Lecteur:
    """Ce que la chaîne lit du lecteur, et rien d'autre."""

    def __init__(self, parle=False, depuis=1e9):
        self.parle, self.depuis_la_fin_s = parle, depuis

    def arreter(self):
        pass


def inst(synthese=0, sur=100, depuis=1e9, on_s_entend=None, reglee=False):
    return ch.Instantane(trames=sur, trames_synthese=synthese,
                         depuis_debut_s=depuis, on_s_entend=on_s_entend,
                         sortie_reglee=reglee)


# ============================================================================
print("— A. L'instantané : notre voix PEUT-elle être dans ce son ? —")
# ============================================================================
cas("haut-parleur, synthèse pendant le segment : oui",
    inst(40, on_s_entend=True).echo_possible(GARDE))
cas("haut-parleur, synthèse tue juste avant (la traîne) : oui",
    inst(0, depuis=0.8, on_s_entend=True).echo_possible(GARDE))
cas("haut-parleur, synthèse MUETTE tout du long : non — c'est la parole dite "
    "pendant que le modèle réfléchit",
    inst(0, depuis=30.0, on_s_entend=True).echo_possible(GARDE), False)
cas("… et jamais parlé du tout : non",
    inst(0, on_s_entend=True).echo_possible(GARDE), False)
cas("CASQUE, synthèse en cours : non — elle ne revient jamais au micro",
    inst(100, on_s_entend=False).echo_possible(GARDE), False)
cas("sortie pas encore établie, synthèse en cours : oui — au doute, on ne "
    "renvoie pas l'écho au modèle",
    inst(40, on_s_entend=None).echo_possible(GARDE))
cas("le filet par le texte : tendu au haut-parleur pendant la synthèse",
    inst(40, on_s_entend=True).filet_texte(GARDE))
cas("… retiré quand la synthèse était muette",
    inst(0, depuis=30.0, on_s_entend=True).filet_texte(GARDE), False)
cas("… retiré au casque RÉGLÉ : on doit pouvoir répéter à l'assistant ce "
    "qu'il vient de dire",
    inst(40, on_s_entend=False, reglee=True).filet_texte(GARDE), False)
cas("… mais TENDU au casque seulement CONSTATÉ : si le constat est faux, "
    "c'est lui qui rattrape l'écho",
    inst(40, on_s_entend=False, reglee=False).filet_texte(GARDE))
egal("en clair, pour le journal", inst(25, on_s_entend=False,
                                       reglee=True).dit(GARDE),
     "synthèse sur 25 % du segment · casque (réglé) · écho impossible")
egal("… et la parole pendant la réflexion",
     inst(0, depuis=30.0, on_s_entend=True).dit(GARDE),
     "synthèse muette · haut-parleur (constaté) · écho impossible")

# ============================================================================
print("\n— B. ① La marque est celle de la CAPTURE, pas du traitement —")
# ============================================================================
vus = []
e = mi.Ecouteur(config(), fx.EcouteFactice(defaut=0.0),
                journal=journal("banc.inst.ecouteur"))
m = mi.Micro(e, lambda s: None, sur_trame=lambda t: vus.append(m.marque),
             horodater=lambda: (True, 0.0), journal=journal("banc.inst.micro"))
egal("avant toute trame : aucune marque", m.marque, None)
# Deux trames captées dans deux états différents, moulues PLUS TARD — c'est
# tout le sujet : le fil qui moud a du retard.
m._attente.put((TRAME, (False, 12.0)))
m._attente.put((TRAME, (True, 0.0)))
m._attente.put(None)
m._moudre()
egal("chaque trame arrive au second consommateur avec SA marque",
     vus, [(False, 12.0), (True, 0.0)])
m2 = mi.Micro(e, lambda s: None, journal=journal("banc.inst.micro2"))
m2._attente.put(TRAME)
m2._attente.put(None)
m2._moudre()
egal("sans horodateur, rien ne change : pas de marque, pas d'erreur",
     m2.marque, None)
m3 = mi.Micro(e, lambda s: None,
              horodater=lambda: 1 / 0, journal=journal("banc.inst.micro3"))
egal("un horodateur qui lève ne coûte pas une trame : la marque est vide",
     m3._marquer(), None)
_srcm = (RACINE / "core" / "voix" / "micro.py").read_text(encoding="utf-8")
cas("la marque se prend DANS le rappel de capture",
    "else (trame, self._marquer()))" in _srcm
    and _srcm.count("self._attente.put_nowait(colis)") == 2)


# ============================================================================
print("\n— C. ① La chaîne relève l'instantané, et le segment l'emporte —")
# ============================================================================
def chaine(lecteur=None, verdict=("gauthier", False, False), role=rl.DEFAUT,
           probas=None, **reglages):
    stt = fx.TranscriptionFactice(["ouvre le dossier"] * 6)
    rejets, phrases = [], []
    j = journal("banc.inst.chaine")
    k = ch.Chaine(config(**reglages),
                  ecoute=fx.EcouteFactice(list(probas or []), defaut=0.0),
                  transcription=stt, sur_rejet=rejets.append,
                  sur_phrase=phrases.append, lecteur=lecteur, journal=j)
    k.vus = []

    def qui(audio):
        k.vus.append(k._instantane_courant())
        return verdict

    k._qui = qui
    k._role = lambda nom: role
    k._pourquoi_inconnu = lambda audio: (" (0,12 pour 0,45 exigé)", False)
    return k, stt, rejets, phrases, j


def dire(k, etats):
    """Mouline des trames comme le fait `Micro._moudre` : la marque, PUIS
    l'écouteur. `etats` donne, trame par trame, ce que faisait la synthèse."""
    rendus = []
    for parle, depuis in etats:
        k.lecteur.parle, k.lecteur.depuis_la_fin_s = parle, depuis
        k._marquer_la_trame()
        s = k.ecouteur.trame(TRAME)
        if s is not None:
            k._deposer(s)
            rendus.append(k._segments.get_nowait())
    return rendus


PHRASE = [0.9] * trames(2000)
SILENCE = [0.0] * trames(1500)

# La personne parle pendant que le modèle RÉFLÉCHIT : la synthèse est muette
# du premier au dernier mot.
k, stt, rejets, phrases, j = chaine(Lecteur(), probas=PHRASE + SILENCE)
segs = dire(k, [(False, 40.0)] * len(PHRASE + SILENCE))
egal("un segment se ferme", len(segs), 1)
s = segs[0]
cas("il porte un instantané", isinstance(s.instantane, ch.Instantane))
egal("… qui dit : la synthèse n'a joué sur AUCUNE trame",
     s.instantane.trames_synthese, 0)
cas("… et elle était tue depuis longtemps au départ",
    s.instantane.depuis_debut_s > GARDE)
cas("… sur à peu près toute la durée du son",
    abs(s.instantane.trames - len(s.audio) // mt.TRAME) <= 1,
    detail=f"{s.instantane.trames} marques, {len(s.audio) // mt.TRAME} trames")
cas("l'attribution — appelée AVANT le texte — l'a eu sous la main",
    k.vus and isinstance(k.vus[-1], ch.Instantane)
    and k.vus[-1].trames_synthese == 0, detail=str(k.vus))
# ET LA LECTURE COMMENCE pendant que le segment attend son tour.
k.lecteur.parle, k.lecteur.depuis_la_fin_s = True, 0.0
k._traiter(s)
egal("la synthèse a démarré ENTRE la capture et le traitement : "
     "l'instantané n'a pas bougé", s.instantane.trames_synthese, 0)
cas("… et la ligne du segment dit la situation de la CAPTURE",
    any("📒" in t and "synthèse muette" in t and "écho impossible" in t
        and "remis au rassembleur — gauthier" in t
        for _n, t in j.memoire.lignes), detail=str(j.memoire.lignes[-3:]))
egal("… la phrase attend de partir", k.rassembleur.texte_en_attente(),
     "ouvre le dossier")

# La synthèse jouait pendant la seconde moitié de la phrase.
k, stt, rejets, phrases, j = chaine(Lecteur(), probas=PHRASE + SILENCE)
n = len(PHRASE + SILENCE)
segs = dire(k, [(False, 40.0)] * (n // 2) + [(True, 0.0)] * (n - n // 2))
s = segs[0]
cas("synthèse sur une partie du segment : la part est mesurée",
    0.2 < s.instantane.part_synthese < 0.8,
    detail=f"{s.instantane.part_synthese:.2f}")
cas("… et l'écho redevient possible (sortie non établie)",
    s.instantane.echo_possible(GARDE))

# La sortie voyage avec.
k, stt, rejets, phrases, j = chaine(Lecteur(), probas=PHRASE + SILENCE,
                                    sortie_audio="casque")
s = dire(k, [(True, 0.0)] * n)[0]
egal("réglage « casque » : l'instantané le porte, et le dit RÉGLÉ",
     (s.instantane.on_s_entend, s.instantane.sortie_reglee), (False, True))
cas("… synthèse sur tout le segment, et pourtant écho impossible",
    s.instantane.trames_synthese > 0
    and not s.instantane.echo_possible(GARDE))
k, stt, rejets, phrases, j = chaine(Lecteur(), probas=PHRASE + SILENCE)
k._couplage_constate = False
s = dire(k, [(True, 0.0)] * n)[0]
egal("casque seulement CONSTATÉ : porté aussi, et dit comme tel",
     (s.instantane.on_s_entend, s.instantane.sortie_reglee), (False, False))

# Sans lecteur, sans marque : on juge comme avant.
k, stt, rejets, phrases, j = chaine(None, probas=PHRASE + SILENCE)
segs = []
for _ in range(n):
    x = k.ecouteur.trame(TRAME)
    if x is not None:
        k._deposer(x)
        segs.append(k._segments.get_nowait())
egal("un écouteur conduit seul : pas d'instantané — et pas d'erreur",
     [x.instantane for x in segs], [None])
k._traiter(segs[0])
cas("… la ligne du segment le dit plutôt que d'inventer",
    any("📒" in t and "non relevé" in t for _n, t in j.memoire.lignes))
k2, *_ = chaine(Lecteur(), probas=[])
avant = len(k2._marques)
k2._surveiller(TRAME)
egal("la surveillance ne marque PAS : elle peut tourner sur un autre fil, en "
     "avance sur le découpage", len(k2._marques) - avant, 0)
m4 = mi.Micro(k2.ecouteur, k2._deposer, sur_trame=k2._surveiller,
              horodater=k2._horodater, avant_decoupe=k2._marquer_la_trame,
              journal=journal("banc.inst.micro4"))
k2.micro = m4
m4._attente.put((TRAME, (True, 0.0)))
m4._attente.put(None)
m4._moudre()
egal("… c'est le fil du découpage qui range la marque, juste avant "
     "l'écouteur — et c'est celle de la CAPTURE",
     list(k2._marques)[avant:], [(True, 0.0)])

# ============================================================================
print("\n— D. ② ③ L'assistant ne concourt que s'il PEUT être dans le son —")
# ============================================================================
G, NOUS = [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]
# Une voix qui ressemble PLUS à la synthèse (0,8) qu'à Gauthier (0,6) : c'est
# le cas défavorable, celui où l'écho gagne le contraste.
ENTENDU = [0.6, 0.0, 0.8]
SON = np.full(mt.SR * 2, 0.1, dtype="float32")


def vraie(**reglages):
    j = journal("banc.inst.vraie")
    k = ch.Chaine(config(**reglages), empreinte=fx.EmpreinteurFactice(ENTENDU),
                  roles=rl.Roles({"Gauthier": rl.INTERRUPTRICE}),
                  voix={"Gauthier": G}, assistant=NOUS,
                  lecteur=Lecteur(parle=True, depuis=0.0), journal=j)
    return k


k = vraie()
egal("sans instantané — comme avant : l'assistant gagne, c'est « notre écho »",
     k._qui(SON), (None, False, True))
with k._sous(inst(60, on_s_entend=True)):
    egal("③ haut-parleur, synthèse pendant le segment : RIEN ne change",
         k._qui(SON), (None, False, True))
with k._sous(inst(0, depuis=0.5, on_s_entend=True)):
    egal("③ … ni dans la traîne de la lecture", k._qui(SON),
         (None, False, True))
with k._sous(inst(100, on_s_entend=False, reglee=True)):
    egal("② CASQUE : l'assistant ne concourt pas — la phrase revient à qui "
         "l'a dite", k._qui(SON), ("Gauthier", False, False))
with k._sous(inst(0, depuis=30.0, on_s_entend=True)):
    egal("② haut-parleur mais synthèse MUETTE pendant la capture — alors même "
         "que le lecteur parle MAINTENANT : pareil", k._qui(SON),
         ("Gauthier", False, False))
    dit, echo = k._pourquoi_inconnu(SON)
    cas("… et le diagnostic ne prétend plus que c'était notre voix",
        not echo and "notre propre voix" not in dit, detail=dit)
with k._sous(inst(60, on_s_entend=True)):
    cas("③ … alors qu'il le dit toujours quand l'écho est possible",
        k._pourquoi_inconnu(SON)[1])
egal("l'instantané ne survit pas à l'attribution", k._instantane_courant(),
     None)

# Le suivi obéit, sans autre effet.
s_ = di.Suivi(config(), empreinteur=fx.EmpreinteurFactice(ENTENDU),
              voix={"Gauthier": G}, assistant=NOUS,
              journal=journal("banc.inst.suivi"))
cas("`Suivi.fenetre` : l'assistant concourt par défaut", s_.fenetre(SON).echo)
egal("… et pas quand on lui dit que l'écho est impossible",
     (s_.fenetre(SON, sans_assistant=True).nom,
      s_.fenetre(SON, sans_assistant=True).echo), ("Gauthier", False))
cas("`Suivi.nommer` : pareil — l'assistant est au lot par défaut",
    di.ASSISTANT in s_.nommer(ENTENDU).scores)
cas("… et n'y est plus sur demande",
    di.ASSISTANT not in s_.nommer(ENTENDU, sans_assistant=True).scores)

# ============================================================================
print("\n— E. ② ③ Le filet par le texte suit la capture —")
# ============================================================================
k = vraie()
k._dernier_assistant = "je regarde le dossier des patients de ce matin"
REDITE = "le dossier des patients de ce matin"
cas("sans instantané, lecture en cours : c'est notre texte — comme avant",
    k._est_notre_texte(REDITE))
cas("③ haut-parleur, synthèse pendant le segment : toujours",
    k._est_notre_texte(REDITE, inst(60, on_s_entend=True)))
cas("② synthèse MUETTE pendant la capture, lecture en cours MAINTENANT : ce "
    "n'est pas un écho, c'est quelqu'un qui reprend nos mots",
    k._est_notre_texte(REDITE, inst(0, depuis=30.0, on_s_entend=True)), False)
cas("② casque RÉGLÉ : on peut répéter à l'assistant ce qu'il dit",
    k._est_notre_texte(REDITE, inst(100, on_s_entend=False, reglee=True)),
    False)
cas("③ casque seulement CONSTATÉ : le filet reste tendu",
    k._est_notre_texte(REDITE, inst(100, on_s_entend=False, reglee=False)))
k.lecteur.parle, k.lecteur.depuis_la_fin_s = False, 60.0
cas("② l'inverse aussi : dite PENDANT la lecture, traitée après qu'elle "
    "s'est tue — l'écho est encore attrapé",
    k._est_notre_texte(REDITE, inst(60, on_s_entend=True)))
cas("… alors que l'état de maintenant, seul, l'aurait laissé passer",
    k._est_notre_texte(REDITE), False)

# ============================================================================
print("\n— F. ④ Chaque segment laisse UNE ligne : sa situation, son sort —")
# ============================================================================
def sorts(j):
    return [(n, t) for n, t in j.memoire.lignes if t.startswith("📒")]


CASQUE = inst(100, on_s_entend=False, reglee=True)
for titre, verdict, role, seg, attendu in (
        ("livré", ("gauthier", False, False), rl.DEFAUT,
         dict(verdict=mi.PAROLE, texte="ouvre le dossier"),
         "remis au rassembleur — gauthier"),
        ("écho à la voix", (None, False, True), rl.DEFAUT,
         dict(verdict=mi.PAROLE, texte="", tu=True,
              qui=ch.Qui(echo=True)), "écho reconnu à la VOIX"),
        ("voix sans la parole", (None, True, False), rl.IGNOREE,
         dict(verdict=mi.PAROLE, texte="", tu=True,
              qui=ch.Qui(nom=None, provisoire=True)),
         "refusé — un inconnu n'a pas la parole"),
        ("rien de transcrit", ("gauthier", False, False), rl.DEFAUT,
         dict(verdict=mi.PAROLE, texte=""), "rien de transcrit"),
        ("droits rendus entre-temps", ("gauthier", False, False), rl.DEFAUT,
         dict(verdict=mi.PAROLE, texte="", tu=True,
              qui=ch.Qui(nom="gauthier")), "rien à livrer")):
    k, stt, rejets, phrases, j = chaine(Lecteur(), verdict=verdict,
                                        role=role)
    k._traiter(mi.Segment(audio=SON, ms_parole=2000, instantane=CASQUE,
                          **seg))
    lignes = sorts(j)
    egal(f"{titre} : une ligne, et une seule", len(lignes), 1)
    cas("… qui dit le sort ET la situation",
        lignes and attendu in lignes[0][1]
        and "casque (réglé)" in lignes[0][1], detail=str(lignes))
    cas("… au niveau qu'on lit", lignes and lignes[0][0] == logging.INFO)

k, stt, rejets, phrases, j = chaine(Lecteur())
k._traiter(mi.Segment(audio=SON, verdict=mi.BRUIT, ms_parole=90))
lignes = sorts(j)
cas("du bruit : la ligne existe, mais EN DISCRET — un claquement de porte "
    "ne remplit pas le fil",
    len(lignes) == 1 and lignes[0][0] == logging.DEBUG, detail=str(lignes))

k, stt, rejets, phrases, j = chaine(Lecteur(parle=True, depuis=0.0))
k._dernier_assistant = "je regarde le dossier des patients de ce matin"
k._traiter(mi.Segment(audio=SON, verdict=mi.PAROLE, ms_parole=2000,
                      texte=REDITE, instantane=inst(60, on_s_entend=True),
                      qui=ch.Qui(nom="gauthier")))
cas("écho au texte : dit comme tel",
    any("écho reconnu au TEXTE" in t for _n, t in sorts(j)),
    detail=str(sorts(j)))
k, stt, rejets, phrases, j = chaine(Lecteur(parle=True, depuis=0.0))
k._dernier_assistant = "je regarde le dossier des patients de ce matin"
k._traiter(mi.Segment(audio=SON, verdict=mi.PAROLE, ms_parole=2000,
                      texte=REDITE, instantane=CASQUE,
                      qui=ch.Qui(nom="gauthier")))
egal("② la même phrase au casque réglé : elle PART",
     k.rassembleur.texte_en_attente(), REDITE)

# ============================================================================
print("\n— G. Ce qui tient tout cela —")
# ============================================================================
_src = (RACINE / "core" / "voix" / "chaine.py").read_text(encoding="utf-8")
cas("la chaîne donne son horodateur au micro",
    "horodater=self._horodater" in _src)
cas("la marque se range sur le fil du DÉCOUPAGE, juste avant l'écouteur",
    "avant_decoupe=self._marquer_la_trame" in _src
    and "self._marquer_la_trame()" not in _src)
cas("l'instantané part avec le segment, depuis le fil qui moud",
    "segment.instantane = self._instantane_de(segment.audio)" in _src)
cas("le fil de travail ne RECALCULE pas l'instantané : la queue des marques "
    "a bougé quand il arrive",
    "_instantane_de(" not in _src.split("def _traiter(")[1]
    .split("def _phrase_inachevee(")[0])
cas("l'état du lecteur n'est plus lu à l'attribution que faute d'instantané",
    _src.split("def _qui_par_zones(")[1].split("def dire(")[0]
    .count("self.lecteur.parle") == 1)
_doc = (RACINE / "docs" / "flux_des_chunks.md").read_text(encoding="utf-8")
cas("la règle est écrite", "### 2.2" in _doc and "instantané" in _doc)

# ============================================================================
print("\n— H. La veille séparée : la surveillance n'attend plus le décodage —")
# ============================================================================
import threading                                                 # noqa: E402
import time                                                      # noqa: E402

v = mi.Veille(config(silence_ms=320))
N_SIL = trames(320)
cas("avant tout son : personne ne parle", not v.parle)
tombe = [v.noter(0.0) for _ in range(5)]
cas("… et du silence sur du silence ne « tombe » jamais", not any(tombe))
egal("une trame parlée : quelqu'un parle", (v.noter(0.9), v.parle),
     (False, True))
tombe = [v.noter(0.0) for _ in range(N_SIL - 1)]
cas("un creux plus court que `silence_ms` est ENJAMBÉ — comme un segment "
    "ouvert", v.parle and not any(tombe))
egal("au bout de `silence_ms` : on tombe dans le silence, UNE fois",
     (v.noter(0.0), v.parle, v.noter(0.0)), (True, False, False))
egal("… la probabilité de la dernière trame se lit", v.derniere_proba, 0.0)


def attendre(condition, s=5.0):
    fin = time.monotonic() + s
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.01)
    return False


# UN DÉCODAGE QUI DURE. C'est le cas qu'on répare : l'écouteur ferme la phrase
# et reste bloqué dans la transcription ; pendant ce temps la personne reparle.
porte, entree = threading.Event(), threading.Event()


def lent(audio):
    entree.set()
    porte.wait(10.0)
    return "ouvre le dossier"


PH, SIL = trames(1000), trames(900)
c = config(silence_ms=700)
vad = fx.EcouteFactice([0.9] * PH + [0.0] * SIL, defaut=0.9)
e = mi.Ecouteur(c, vad, transcrire=lent, journal=journal("banc.veille.e"))
veille = mi.Veille(c)
vues, decoupees, segments = [], [], []
m = mi.Micro(e, segments.append,
             sur_trame=lambda t: vues.append((veille.parle,
                                              veille.derniere_proba)),
             horodater=lambda: (False, 9.0), veille=veille,
             avant_decoupe=lambda t: decoupees.append(m.marque),
             journal=journal("banc.veille.m"))
m._lancer_les_fils()
cas("en veille séparée, l'écouteur lit la détection par un relais",
    isinstance(e.ecoute, mi._Relais) and e.ecoute.vraie is vad)
for _ in range(PH + SIL):
    m._attente.put((TRAME, (False, 9.0)))
cas("la phrase se ferme, et le décodage commence", attendre(entree.is_set))
avant_reprise = len(vues)
# LA PERSONNE REPARLE PENDANT LE DÉCODAGE — une seconde de plus.
SUITE = trames(1000)
for _ in range(SUITE):
    m._attente.put((TRAME, (True, 0.0)))
cas("① pendant que le décodage BLOQUE le fil lent, la surveillance voit "
    "passer TOUTES les trames de la reprise",
    attendre(lambda: len(vues) >= PH + SIL + SUITE),
    detail=f"{len(vues)} vues sur {PH + SIL + SUITE}")
cas("… et elle les voit comme de la PAROLE, à jour",
    vues and vues[-1] == (True, 0.9), detail=str(vues[-1:]))
cas("… alors que le découpage, lui, n'a pas avancé d'une trame",
    len(decoupees) <= PH + SIL and not segments,
    detail=f"{len(decoupees)} découpées")
cas("la détection est repartie de zéro en tombant dans le silence — une "
    "fois, comme à chaque fermeture de phrase", vad.reinitialisations == 1,
    detail=str(vad.reinitialisations))
porte.set()
cas("le décodage rendu, le segment sort avec son texte",
    attendre(lambda: len(segments) == 1)
    and segments[0].texte == "ouvre le dossier")
cas("… puis le découpage rattrape la reprise, trame pour trame",
    attendre(lambda: len(decoupees) == PH + SIL + SUITE),
    detail=f"{len(decoupees)}")
egal("… avec, pour chacune, la marque de SA capture",
     (decoupees[0], decoupees[-1]), ((False, 9.0), (True, 0.0)))
m.couper()
m.couper(False)
m._attente.put((TRAME, (False, 9.0)))
cas("couper le micro remet la VRAIE détection à zéro — l'écouteur ne le peut "
    "plus, c'est le fil rapide qui s'en charge",
    attendre(lambda: vad.reinitialisations >= 2),
    detail=str(vad.reinitialisations))
m.arreter()
cas("à l'arrêt, l'écouteur retrouve sa détection : un second micro ne "
    "trouvera pas un relais à envelopper", e.ecoute is vad)
cas("… et les deux fils ont rendu la main",
    m._veilleur is None and m._ouvrier is None)

# SANS VEILLE : un seul fil, l'ordre d'avant.
ordre = []
e5 = mi.Ecouteur(config(), fx.EcouteFactice(defaut=0.0),
                 journal=journal("banc.veille.e5"))
m5 = mi.Micro(e5, lambda s: None, sur_trame=lambda t: ordre.append("veille"),
              avant_decoupe=lambda t: ordre.append("marque"),
              journal=journal("banc.veille.m5"))
m5._attente.put(TRAME)
m5._attente.put(None)
m5._moudre()
egal("case décochée : la surveillance PUIS le découpage, sur le même fil",
     ordre, ["veille", "marque"])
cas("… et l'écouteur garde sa détection à lui",
    not isinstance(e5.ecoute, mi._Relais))

# LA CHAÎNE LIT LA VEILLE, pas l'écouteur en retard.
k, *_ = chaine(Lecteur(parle=True, depuis=0.0))
k._veille = mi.Veille(k.cfg)
k._veille.noter(0.9)
k.ecouteur.derniere_proba = 0.0
k._surveiller(TRAME)
egal("la surveillance juge la trame sur ce que dit la VEILLE",
     k._fenetre_parle[-1:], [True])
k._veille = None
k._fenetre_parle = []
k._surveiller(TRAME)
egal("… et sur l'écouteur quand il n'y a pas de veille — un banc, la case "
     "décochée", k._fenetre_parle[-1:], [False])
cas("la chaîne ne lit plus l'écouteur dans `_surveiller`",
    "self.ecouteur.parle" not in _src.split("def _surveiller(")[1]
    .split("def _droit_de_couper_de(")[0])
_cfg = (RACINE / "core" / "config.py").read_text(encoding="utf-8")
cas("le réglage est déclaré, booléen, COCHÉ par défaut",
    '_c("veille_separee", "booleen"' in _cfg
    and "True, REDEMARRAGE" in _cfg.split('_c("veille_separee"', 1)[-1][:200])
cas("… et lu à l'ouverture de la session",
    '_coche(self.cfg, "veille_separee", True)' in _src)

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 31 : tout est vert.")
