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
"""Le prompt part-il au milieu ? — reproduction sur la CHAÎNE COMPLÈTE.

Annexe B de `docs/scellement_en_vol.md`, posée telle quelle dans le dépôt : le
protocole de ré-audit (§ 9.1) exige que ces trois scénarios rendent 0 sur le
code corrigé, sans retouche du script au-delà des noms d'attributs internes.

Vrai `Ecouteur`, vrai fil de travail, vrai `Rassembleur`. Seule la transcription
est factice — et LENTE, dans la fourchette mesurée sur le poste (2 à 11 s).

Le montage reproduit `Micro` sans carte son : un fil « capture » pousse une
trame toutes les 32 ms dans une file ; un fil « moud » la consomme et appelle
`Ecouteur.trame()`, donc il est BLOQUÉ pendant la transcription, exactement
comme `Micro._moudre`.

Un seul locuteur, UNE seule demande, dite en trois (ou deux) morceaux séparés
par des pauses plus courtes que le rassemblement. Attendu : UN message.

    python tests/repro_scellement_en_vol.py borne-dure 2.5
    python tests/repro_scellement_en_vol.py detecteur-decoche 2.5
    python tests/repro_scellement_en_vol.py borne-dure 0
"""
import sys, time, threading, queue, logging
from pathlib import Path

RACINE = Path(__file__).resolve().parent
while not (RACINE / "core").is_dir() and RACINE.parent != RACINE:
    RACINE = RACINE.parent
sys.path.insert(0, str(RACINE))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import numpy as np
from core import config as cf
from core.voix import chaine as ch, moteurs as mt, roles as rl, lecteur as lc
from core.voix.moteurs import factice as fx

MUET = logging.getLogger("repro.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
TRAME = np.full(mt.TRAME, 0.1, dtype="float32")


def trames(ms):
    return max(1, ms * mt.SR // 1000 // mt.TRAME)


def config(**r):
    c = cf.Config(racine=RACINE)
    for k, v in r.items():
        c.ecrire(f"core.{k}", v)
    return c


SCENARIOS = {
    # La configuration du poste : détecteur ACTIVÉ (neutralisé → il rend
    # « fini »). 20 s de parole continue : la borne dure ferme EN PLEINE
    # PAROLE, et `_fermer()` transcrit lui-même — écouteur déjà remis à zéro.
    "borne-dure": dict(
        use_turn_detector=True, parole2_ms=20000,
        textes=["alors ce que je voudrais faire c'est",
                "de reprendre tout le dossier depuis le début en vérifiant chaque pièce",
                "parce que la dernière fois on a raté deux pièces jointes."]),
    # Détecteur DÉCOCHÉ : `_prolonger` ne transcrit pas, donc chaque fermeture
    # transcrit dans `_fermer()`, écouteur déjà remis à zéro.
    "detecteur-decoche": dict(
        use_turn_detector=False, parole2_ms=4000,
        textes=["alors ce que je voudrais faire c'est",
                "de reprendre tout le dossier depuis le début."]),
}

nom = sys.argv[1] if len(sys.argv) > 1 else "borne-dure"
DELAI_STT = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5
sc = SCENARIOS[nom]


class SttLente:
    nom = "lente"

    def __init__(self, delai_s, textes):
        self.delai_s, self.textes, self.appels = delai_s, list(textes), []

    def transcrire(self, audio, amorce=""):
        self.appels.append(round(time.monotonic() - T0, 2))
        time.sleep(self.delai_s)
        return self.textes.pop(0) if self.textes else ""


cfg = config(silence_ms=1000, min_speech_ms=400, rassemblement_ms=3000,
             segment_max_ms=15000, tour_max_ms=120000,
             use_turn_detector=sc["use_turn_detector"])
suite = ([0.9] * trames(2000) + [0.0] * trames(1200)
         + [0.9] * trames(sc["parole2_ms"]) + [0.0] * trames(1200)
         + [0.0] * trames(6000))
vad = fx.EcouteFactice(suite)
stt = SttLente(DELAI_STT, sc["textes"])
roles = rl.Roles()
roles.enroler("Gauthier", rl.AUTORITE)
livres = []
T0 = time.monotonic()
k = ch.Chaine(cfg, ecoute=vad, transcription=stt, roles=roles,
              fin_de_tour=fx.FinDeTourFactice(defaut=1.0),
              sur_phrase=lambda p: livres.append(
                  (round(time.monotonic() - T0, 2), p.texte)),
              lecteur=lc.LecteurMuet(journal=MUET), journal=MUET)
k._arret.clear()
travail = threading.Thread(target=k._boucle, name="chaine-voix", daemon=True)
travail.start()

file = queue.Queue()
fermetures = []


def capter():
    for _ in range(len(suite)):
        file.put(TRAME)
        time.sleep(0.032)
    file.put(None)


def moudre():
    while True:
        tr = file.get()
        if tr is None:
            return
        seg = k.ecouteur.trame(tr)
        if seg is not None:
            fermetures.append((round(time.monotonic() - T0, 2), seg.texte))
            k._deposer(seg)


threading.Thread(target=capter, daemon=True).start()
m = threading.Thread(target=moudre, daemon=True)
m.start()
m.join()
time.sleep(4.0)
k._arret.set()
k._segments.put(None)
travail.join(2.0)

print(f"scénario « {nom} » — transcription factice : {DELAI_STT} s par segment")
print(f"début des transcriptions (s)      : {stt.appels}")
print(f"segments rendus par l'écouteur    : {fermetures}")
print(f"livraisons au modèle (s, texte)   : {livres}")
print()
if len(livres) == 1 and livres[0][1] == " ".join(sc["textes"]):
    print("VERDICT : UN message, dans l'ordre — la demande est partie entière")
    sys.exit(0)
print(f"VERDICT : {len(livres)} message(s) — la demande a été COUPÉE")
sys.exit(1)
