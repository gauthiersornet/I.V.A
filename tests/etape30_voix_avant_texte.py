#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""Étape 30 — la voix AVANT le texte.

Reconnaître une voix ne demande que le son. Jusqu'au 2026-09-29, l'ordre
était pourtant : transcrire, puis identifier, puis vérifier le droit de
parole. Une voix sans droit de parole était donc décodée en entier avant
d'être écartée — et ses quarante premiers signes écrits au journal.

Ce banc tient trois promesses :

  ① ce qui n'a pas la parole n'est PAS transcrit ;
  ② l'attribution n'a lieu qu'UNE fois — c'est la même, appelée plus tôt, pas
     un second contrôle posé par-dessus ;
  ③ ce qui part au modèle ne change pas : mêmes voix acceptées, mêmes
     refusées.

    python tests/etape30_voix_avant_texte.py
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
from core.voix import chaine as ch                               # noqa: E402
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


class Memoire(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        self.lignes.append(record.getMessage())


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
                         min_speech_hard_ms=150), **reglages)
    for cle, v in reglages.items():
        c.ecrire(f"core.{cle}", v)
    return c


def trames(ms):
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


class Identifieur:
    """Ce que la chaîne rendrait — et le compte de ce qu'on lui a demandé."""

    def __init__(self, transcrire=True, qui="gauthier", leve=None):
        self.transcrire, self.qui, self.leve = transcrire, qui, leve
        self.appels = []

    def __call__(self, audio):
        self.appels.append(len(audio))
        if self.leve:
            raise self.leve
        return self.transcrire, self.qui


def ecouter(probas, identifieur=None, textes=None, fins=None, **reglages):
    vad = fx.EcouteFactice(list(probas))
    stt = fx.TranscriptionFactice(list(textes or ["bonjour"] * 6))
    eou = fx.FinDeTourFactice(list(fins or []))
    j = journal("banc.voix.ecouteur")
    e = mi.Ecouteur(config(**reglages), vad,
                    transcrire=lambda a: stt.transcrire(a),
                    fin_de_tour=(lambda t: eou.probabilite(t)),
                    identifier=identifieur, journal=j)
    segments = []
    for _ in range(len(probas)):
        s = e.trame(TRAME)
        if s is not None:
            segments.append(s)
    return segments, stt, eou, j


PHRASE = [0.9] * trames(2000)
SILENCE = [0.0] * trames(9000)

# ============================================================================
print("— A. L'écouteur : on identifie, PUIS on transcrit —")
# ============================================================================
i = Identifieur(True, qui="gauthier")
s, stt, eou, j = ecouter(PHRASE + SILENCE, i, use_turn_detector=False)
egal("une voix qui a la parole : identifiée une fois", len(i.appels), 1)
egal("… transcrite une fois", len(stt.appels), 1)
egal("… et le segment porte son texte", [x.texte for x in s], ["bonjour"])
egal("… ET ce qu'on a su de la voix — la chaîne ne le recalculera pas",
     [x.qui for x in s], ["gauthier"])
egal("… sans être marqué « tu »", [x.tu for x in s], [False])

i = Identifieur(False, qui="un passant")
s, stt, eou, j = ecouter(PHRASE + SILENCE, i, use_turn_detector=False)
egal("① une voix SANS la parole n'est PAS transcrite", len(stt.appels), 0)
egal("… le segment remonte quand même, sans texte : le refus doit se dire",
     [(x.verdict, x.texte, x.tu) for x in s], [(mi.PAROLE, "", True)])
cas("… il reste « retenu » — ce n'est pas du bruit", s and s[0].retenu)
egal("… avec ce qu'on a su de la voix", [x.qui for x in s], ["un passant"])
cas("… et le journal dit qu'on n'a PAS transcrit",
    any("NON transcrits" in t for t in j.memoire.lignes),
    detail=str(j.memoire.lignes))

i = Identifieur(leve=RuntimeError("modèle d'empreinte tombé"))
s, stt, eou, j = ecouter(PHRASE + SILENCE, i, use_turn_detector=False)
egal("une identification qui TOMBE ne fait pas perdre une parole : on "
     "transcrit", [x.texte for x in s], ["bonjour"])
egal("… sans rien prétendre savoir de la voix — l'attribution se fera "
     "après", [x.qui for x in s], [None])
cas("… et c'est un avertissement",
    any("identification impossible" in t for t in j.memoire.lignes))

s, stt, eou, j = ecouter(PHRASE + SILENCE, None, use_turn_detector=False)
egal("sans identifieur — un écouteur conduit seul : tout se transcrit, "
     "comme avant", [(x.texte, x.qui, x.tu) for x in s],
     [("bonjour", None, False)])

# ============================================================================
print("\n— B. La zone grise : là, le texte passe avant la voix —")
# ============================================================================
# Sous la durée minimale, la question n'est pas « qui parle » mais « est-ce
# de la parole » — et c'est Whisper qui le sait. Identifier d'abord ferait
# dire « une voix inconnue n'a pas la parole » à chaque toux.
COURT = [0.9] * trames(250)
i = Identifieur(False)
s, stt, eou, j = ecouter(COURT + SILENCE, i, textes=["oui"],
                         use_turn_detector=False)
egal("un « oui » de 250 ms : Whisper arbitre", len(stt.appels), 1)
egal("… l'identifieur n'a pas été dérangé", i.appels, [])
egal("… réponse courte, à attribuer après", [(x.verdict, x.texte, x.qui)
                                            for x in s],
     [(mi.COURT, "oui", None)])
i = Identifieur(False)
s, stt, eou, j = ecouter(COURT + SILENCE, i, textes=[""],
                         use_turn_detector=False)
egal("une toux : rien de transcrit, c'est du bruit — et AUCUN refus à "
     "afficher", [(x.verdict, x.tu) for x in s], [(mi.BRUIT, False)])
BREF = [0.9] * trames(80)
i = Identifieur(False)
s, stt, eou, j = ecouter(BREF + SILENCE, i, use_turn_detector=False)
egal("un claquement : ni identifié ni transcrit",
     (i.appels, len(stt.appels)), ([], 0))

# ============================================================================
print("\n— C. Avec le détecteur de fin de tour : la voix une fois par "
      "PAROLE —")
# ============================================================================
i = Identifieur(True)
s, stt, eou, j = ecouter(PHRASE + SILENCE, i, fins=[0.0, 0.0, 0.0])
egal("phrase jugée inachevée, puis plus rien : UNE identification — du "
     "silence en plus ne change pas qui a parlé", len(i.appels), 1)
egal("… et une transcription", len(stt.appels), 1)
egal("… le segment porte la voix relevée à l'échéance", [x.qui for x in s],
     ["gauthier"])

i = Identifieur(True)
s, stt, eou, j = ecouter(
    PHRASE + [0.0] * trames(1000) + [0.9] * trames(1500) + SILENCE, i,
    textes=["et ensuite", "et ensuite il faudrait"], fins=[0.0, 0.9])
egal("… puis la personne reprend : on ré-identifie, la parole a changé",
     len(i.appels), 2)
cas("… sur plus de son que la première fois", i.appels[1] > i.appels[0],
    detail=str(i.appels))

i = Identifieur(False, qui="un passant")
s, stt, eou, j = ecouter(PHRASE + SILENCE, i, fins=[0.0, 0.0, 0.0])
egal("une voix sans la parole : ni transcrite…", len(stt.appels), 0)
egal("… ni soumise au détecteur", eou.vus, [])
egal("… ni PROLONGÉE : on n'attend pas la suite de ce qu'on n'écoutera pas",
     [x.prolonge for x in s], [False])
egal("… identifiée une seule fois, à l'échéance, et pas de nouveau à la "
     "fermeture", len(i.appels), 1)


# ============================================================================
print("\n— D. La chaîne : c'est la MÊME attribution, appelée plus tôt —")
# ============================================================================
def chaine(verdict, role=rl.DEFAUT, **reglages):
    stt = fx.TranscriptionFactice(["ouvre le dossier"] * 6)
    rejets, phrases = [], []
    j = journal("banc.voix.chaine")
    k = ch.Chaine(config(**reglages), ecoute=fx.EcouteFactice(defaut=0.0),
                  transcription=stt, sur_rejet=rejets.append,
                  sur_phrase=phrases.append, journal=j)
    k.appels_qui = []

    def qui(audio):
        k.appels_qui.append(len(audio))
        return verdict

    k._qui = qui
    k._role = lambda nom: role
    k._pourquoi_inconnu = lambda audio: (" (0,12 pour 0,45 exigé)", False)
    return k, stt, rejets, phrases, j


SON = np.full(mt.SR * 2, 0.1, dtype="float32")

k, stt, rejets, phrases, j = chaine(("gauthier", False, False))
transcrire, qui = k._identifier(SON)
egal("une voix qui a la parole : « transcris »", transcrire, True)
egal("… avec ce que `_qui` a rendu", (qui.nom, qui.provisoire, qui.echo),
     ("gauthier", False, False))

k, stt, rejets, phrases, j = chaine((None, True, False), role=rl.IGNOREE)
egal("une voix inconnue, sans la parole : « ne transcris pas »",
     k._identifier(SON)[0], False)
k, stt, rejets, phrases, j = chaine(("lucas", False, False),
                                    role=rl.IGNOREE)
egal("une voix CONNUE mais désactivée : pareil", k._identifier(SON)[0],
     False)
k, stt, rejets, phrases, j = chaine((None, False, True))
egal("notre propre voix : on ne se transcrit pas", k._identifier(SON)[0],
     False)
egal("… et c'est marqué comme un écho", k._identifier(SON)[1].echo, True)

k, stt, rejets, phrases, j = chaine((None, True, False), role=rl.IGNOREE,
                                    voix_avant_texte=False)
egal("la case DÉCOCHÉE : « transcris », sans rien savoir — l'ordre d'avant",
     k._identifier(SON), (True, None))
egal("… et l'attribution n'a pas été appelée", k.appels_qui, [])
k.cfg.ecrire("core.voix_avant_texte", True)
egal("… recochée EN SÉANCE, elle mord à la phrase suivante",
     k._identifier(SON)[0], False)

# ============================================================================
print("\n— E. ② L'attribution n'a lieu qu'UNE fois —")
# ============================================================================
k, stt, rejets, phrases, j = chaine(("gauthier", False, False))
seg = mi.Segment(audio=SON, verdict=mi.PAROLE, texte="ouvre le dossier",
                 ms_parole=2000, qui=ch.Qui(nom="gauthier"))
k._traiter(seg)
egal("le segment porte la voix : `_qui` n'est PAS rappelé — le suivi "
     "voterait deux fois pour une seule prise de parole", k.appels_qui, [])
egal("… et la phrase attend chez le rassembleur, à son nom",
     k.rassembleur.texte_en_attente(), "ouvre le dossier")

k, stt, rejets, phrases, j = chaine(("gauthier", False, False))
seg = mi.Segment(audio=SON, verdict=mi.COURT, texte="oui", ms_parole=250)
k._traiter(seg)
egal("un segment SANS voix relevée — la zone grise : `_qui` est appelé, une "
     "fois, comme avant", len(k.appels_qui), 1)
egal("… et la réponse courte passe", k.rassembleur.texte_en_attente(), "oui")

# ============================================================================
print("\n— F. ① Le refus se DIT, et ne porte aucune parole —")
# ============================================================================
k, stt, rejets, phrases, j = chaine((None, True, False), role=rl.IGNOREE)
seg = mi.Segment(audio=SON, verdict=mi.PAROLE, texte="", ms_parole=2000,
                 qui=ch.Qui(nom=None, provisoire=True), tu=True)
k._traiter(seg)
egal("un segment tu : le refus s'affiche", len(rejets), 1)
cas("… avec de quoi comprendre — de combien on a manqué le seuil",
    rejets and "0,12" in rejets[0], detail=str(rejets))
cas("… rien n'attend chez le rassembleur", not k.rassembleur.en_attente)
_ligne = next((t for t in j.memoire.lignes if "n'a pas la parole" in t), "")
cas("… le journal dit « non transcrits », et c'est tout ce qu'il sait",
    "non transcrits" in _ligne and "«" not in _ligne, detail=_ligne)

k, stt, rejets, phrases, j = chaine((None, False, True))
seg = mi.Segment(audio=SON, verdict=mi.PAROLE, texte="", ms_parole=2000,
                 qui=ch.Qui(echo=True), tu=True)
k._traiter(seg)
egal("notre propre voix, tue : RIEN à l'écran — à chaque phrase lue son "
     "écho revient, et le fil se remplirait", rejets, [])
cas("… au journal seulement",
    any("ma propre voix" in t for t in j.memoire.lignes))

k, stt, rejets, phrases, j = chaine(("gauthier", False, False))
seg = mi.Segment(audio=SON, verdict=mi.PAROLE, texte="", ms_parole=2000)
k._traiter(seg)
egal("un segment sans texte ET sans « tu » : c'est du silence que Whisper "
     "a rendu — aucun refus, aucune attribution",
     (rejets, k.appels_qui), ([], []))

k, stt, rejets, phrases, j = chaine(("gauthier", False, False))
seg = mi.Segment(audio=SON, verdict=mi.PAROLE, texte="", ms_parole=2000,
                 qui=ch.Qui(nom="gauthier"), tu=True)
k._traiter(seg)
cas("des droits rendus ENTRE l'identification et ici : rien à livrer, et "
    "pas de phrase vide envoyée", not k.rassembleur.en_attente
    and not phrases and not rejets)

# ============================================================================
print("\n— G. ③ De bout en bout : ce qui part ne change pas —")
# ============================================================================
for coche in (True, False):
    for verdict, role, attendu in (
            (("gauthier", False, False), rl.DEFAUT, "ouvre le dossier"),
            ((None, True, False), rl.IGNOREE, ""),
            (("lucas", False, False), rl.IGNOREE, ""),
            ((None, False, True), rl.DEFAUT, "")):
        k, stt, rejets, phrases, j = chaine(verdict, role=role,
                                            voix_avant_texte=coche,
                                            use_turn_detector=False)
        k.ecouteur.ecoute = fx.EcouteFactice(PHRASE + SILENCE)
        segs = [x for x in (k.ecouteur.trame(TRAME)
                            for _ in range(len(PHRASE + SILENCE)))
                if x is not None]
        for x in segs:
            k._traiter(x)
        nom = verdict[0] or ("notre écho" if verdict[2] else "un inconnu")
        egal(f"{'voix d_abord' if coche else 'texte d_abord'}, {nom} : ce "
             f"qui attend de partir", k.rassembleur.texte_en_attente(),
             attendu)
        if coche:
            egal("… transcrit" if attendu else "… NON transcrit",
                 len(stt.appels), 1 if attendu else 0)
            egal("… attribué une seule fois", len(k.appels_qui), 1)

# ============================================================================
print("\n— H. Ce qui tient tout cela —")
# ============================================================================
_src = (RACINE / "core" / "voix" / "chaine.py").read_text(encoding="utf-8")
cas("le suivi des voix a un verrou : deux fils s'y croisent désormais",
    "_verrou_suivi" in _src
    and _src.count("with self._verrou_suivi:") >= 3)
cas("la chaîne donne son identifieur à l'écouteur",
    "identifier=self._identifier" in _src)
_cfg = (RACINE / "core" / "config.py").read_text(encoding="utf-8")
_bloc = _cfg.split('_c("voix_avant_texte"', 1)[-1][:300]
cas("le réglage est déclaré, booléen, vif, COCHÉ par défaut — c'est la même "
    "attribution, appelée plus tôt",
    '_c("voix_avant_texte", "booleen"' in _cfg and "True, VIF" in _bloc,
    detail=_bloc[:120])

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 30 : tout est vert.")
