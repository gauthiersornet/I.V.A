#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""LA RÉACTIVITÉ, MESURÉE — ce n'est pas un banc, c'est un instrument.

Un banc (`etape*.py`) dit vert ou rouge sur des décisions, avec des moteurs
doublés. Celui-ci charge les VRAIS moteurs — détection de parole, Whisper,
détecteur de fin de tour — et joue un prompt AU RYTHME DE LA PAROLE dans le
vrai écouteur, avec le même montage que `Micro` : un fil qui dépose les
trames à leur heure, un fil qui moud.

Il rend, pour chaque jeu de réglages :

    texte prêt        combien de temps après le dernier mot le dernier
                      morceau est transcrit ;
    messages          combien de messages sont PARTIS. Un prompt en fait un ;
                      deux, c'est une parole COUPÉE — le début est parti au
                      modèle pendant que la personne cherchait ses mots ;
    le dernier part   combien de temps après le dernier mot.

Le scellement est celui du vrai `Rassembleur`, battu à chaque trame avec le
silence que l'écouteur compte : ce n'est pas un calcul d'après coup.

    python tests/mesure_reactivite.py                    voix de synthèse
    python tests/mesure_reactivite.py mon_prompt.wav     un VRAI enregistrement

⚠ LA VOIX DE SYNTHÈSE N'HÉSITE PAS COMME UNE PERSONNE. Elle ferme chaque
morceau d'une intonation descendante : Whisper y pose un point là où, sur une
vraie hésitation, il pose ses « … » (9 fois sur 9 dans les séances relevées
le 2026-09-29). Le cas « hésitation » est donc PESSIMISTE ici, et c'est un
enregistrement qui tranche. WAV, une ou deux voies, n'importe quelle
fréquence.

Rien n'est écrit : ni configuration, ni journal.
"""

import logging
import queue
import sys
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import numpy as np                                               # noqa: E402

from core import config as cf                                    # noqa: E402
from core.voix import micro as mi                                # noqa: E402
from core.voix import moteurs as mt                              # noqa: E402
from core.voix import rassemblement as ra                        # noqa: E402
from core.voix.moteurs import transcription as tr                # noqa: E402

logging.basicConfig(level=logging.ERROR)
j = logging.getLogger("mesure")
PAS = mt.TRAME / mt.SR
FICHIER = sys.argv[1] if len(sys.argv) > 1 else ""

# CE QUE LE POSTE RÉGLAIT AVANT LE 2026-09-29 — le point de comparaison.
AVANT = dict(silence_ms=2500, rassemblement_ms=3000,
             rassemblement_inacheve_ms=8000, eou_patience_ms=2500,
             eou_max_prolongations=3, segment_max_ms=15000,
             use_turn_detector=True, stt_fenetre_ajustee=False)


class Reglages:
    """La configuration du poste, quelques clés forcées le temps d'un essai."""

    def __init__(self, base, **forces):
        self._base, self._forces = base, forces

    def lire(self, cle, defaut=None):
        court = cle.split(".", 1)[-1]
        return self._forces[court] if court in self._forces \
            else self._base.lire(cle, defaut)

    def chemin_absolu(self, cle):
        # Le moteur résout son dossier par ICI : sans cette méthode, un
        # modèle forcé était lu et le dossier ouvert restait celui du poste.
        court = cle.split(".", 1)[-1]
        if court in self._forces:
            return RACINE / str(self._forces[court])
        return self._base.chemin_absolu(cle)

    def __getattr__(self, nom):
        return getattr(self._base, nom)


def blanc(secondes):
    return np.zeros(int(secondes * mt.SR), dtype="float32")


def du_fichier(chemin):
    import soundfile as sf
    son, sr = sf.read(chemin, dtype="float32", always_2d=True)
    son = son.mean(axis=1)
    if sr != mt.SR:
        n = int(len(son) * mt.SR / sr)
        son = np.interp(np.linspace(0, len(son) - 1, n), np.arange(len(son)),
                        son).astype("float32")
    return son


def jouer(cfg, stt, vad, det, morceaux):
    from core.voix import chaine as ch
    sons = []
    for s, pause in morceaux:
        sons += [s, blanc(pause)]
    # La parole finit avec le dernier MORCEAU : la pause qui le suit, s'il y
    # en a une, est déjà du silence.
    parole_fin = (sum(len(x) for x in sons) - len(sons[-1])) / mt.SR
    audio = np.concatenate(sons + [blanc(14.0)])
    file: queue.Queue = queue.Queue()
    depart = [0.0]
    segments, passes, envois, indices = [], [], [], []
    juge = det is not None and bool(cfg.lire("core.use_turn_detector", True))

    def transcrire(a):
        t0 = time.monotonic()
        texte = stt.transcrire(a, amorce=rassembleur.texte_en_attente()[-240:])
        passes.append(time.monotonic() - t0)
        # Comme la chaîne : le texte, ET le doute que le moteur vient de poser
        # sur sa fin. Sans cela l'indice des tokens faibles n'aurait rien à
        # lire, et l'on mesurerait une écoute qui n'est pas celle qui tourne.
        return mi.Texte(texte, getattr(stt, "derniere_chute", None))

    # LE VRAI RASSEMBLEUR, réglé comme la chaîne le règle (`_patience_reelle`
    # relève le délai s'il est plus court que le silence de fin de phrase).
    rassembleur = ra.Rassembleur(
        lambda p: envois.append((time.monotonic() - depart[0], p.texte)),
        delai_s=max(int(cfg.lire("core.rassemblement_ms", 3000)),
                    int(cfg.lire("core.silence_ms", 1500)) + 200) / 1000.0,
        delai_inacheve_s=int(cfg.lire("core.rassemblement_inacheve_ms",
                                      8000)) / 1000.0,
        plafond_s=int(cfg.lire("core.tour_max_ms", 120000)) / 1000.0,
        journal=j)

    try:
        vad.reinitialiser()
    except Exception:                                         # noqa: BLE001
        pass
    e = mi.Ecouteur(
        cfg, vad, transcrire=transcrire,
        fin_de_tour=(lambda t: det.probabilite(t)) if det is not None else None,
        seuil_modele=getattr(det, "seuil", None), journal=j)

    def deposer():
        for i in range(len(audio) // mt.TRAME):
            attente = depart[0] + i * PAS - time.monotonic()
            if attente > 0:
                time.sleep(attente)
            file.put(audio[i * mt.TRAME:(i + 1) * mt.TRAME])
        file.put(None)

    def moudre():
        while True:
            trame = file.get()
            if trame is None:
                return
            s = e.trame(trame)
            if s is not None and getattr(s, "texte", ""):
                segments.append((time.monotonic() - depart[0], s.texte))
                # Ce que la chaîne décide au scellement, avec les trois mêmes
                # indices et dans le même ordre : les « … », la chute des
                # derniers jetons, le détecteur.
                inachevee = bool(e.inachevee(
                    mi.Texte(s.texte, getattr(s, "chute", None)), juge=juge))
                indices.append(e.inachevee(
                    mi.Texte(s.texte, getattr(s, "chute", None)), juge=juge)
                    or "fini")
                rassembleur.accueillir(ch.Phrase(
                    texte=s.texte, locuteur="moi", inachevee=inachevee))
            rassembleur.battre(occupe=bool(e.parle), silence_s=e.silence_s)

    depart[0] = time.monotonic()
    a, b = threading.Thread(target=deposer), threading.Thread(target=moudre)
    a.start()
    b.start()
    a.join()
    b.join()
    if not segments:
        return None
    reste = rassembleur.oublier()
    return {"segments": len(segments), "passes": len(passes),
            "calcul": sum(passes), "pret": segments[-1][0] - parole_fin,
            "envois": len(envois),
            "part": (envois[-1][0] - parole_fin) if envois else None,
            "reste": reste, "indices": indices,
            "texte": " ‖ ".join(t for _, t in envois) or "(rien n'est parti)"}


def main() -> int:
    config = cf.charger(RACINE / "config.json", RACINE)
    vad = mt.charger(mt.ECOUTE, config, j)
    det = mt.charger(mt.FIN_DE_TOUR, config, j)
    if vad is None:
        print("la détection de parole n'a pas pu se charger : rien à mesurer")
        return 1
    if FICHIER:
        son = du_fichier(FICHIER)
        prompts = {f"enregistrement ({len(son) / mt.SR:.0f} s)": [(son, 0.0)]}
    else:
        voix = mt.charger(mt.SYNTHESE, config, j)
        if voix is None:
            print("la synthèse n'a pas pu se charger : donner un "
                  "enregistrement en argument")
            return 1

        def dire(texte):
            return voix.prononcer(texte).astype("float32")

        prompts = {
            "d'une traite": [
                (dire("Je voudrais que tu me prépares un résumé du document "
                      "que je t'ai envoyé ce matin."), 1.0),
                (dire("Ensuite il faudra en tirer une liste des actions à "
                      "mener, avec un responsable pour chacune."), 1.0),
                (dire("Et pour finir tu me proposes un message court pour "
                      "l'équipe."), 0.0)],
            "hésitation": [
                (dire("Je voudrais que tu me prépares un résumé du document "
                      "que"), 2.2),
                (dire("je t'ai envoyé ce matin, et tu l'envoies à "
                      "l'équipe."), 0.0)],
            # On s'arrête sur un mot-outil et l'on cherche la suite QUATRE
            # secondes : c'est le cas que le détecteur est là pour tenir.
            "phrase en suspens": [
                (dire("Je voudrais que tu me prépares un résumé du document "
                      "et ensuite"), 4.0),
                (dire("tu l'envoies à toute l'équipe."), 0.0)],
            "réponse courte": [(dire("Oui."), 0.0)],
        }

    jeux = [("AVANT — les réglages d'avant le 2026-09-29", AVANT),
            ("LES RÉGLAGES DU POSTE, tels que config.json les porte", {}),
            ("… les mêmes, SANS le détecteur de fin de tour",
             dict(use_turn_detector=False))]
    print(f"transcription : {config.lire('core.whisper_path')}")
    for titre, forces in jeux:
        cfg = Reglages(config, **forces)
        stt = tr.Whisper(cfg, journal=j)
        stt.transcrire(next(iter(prompts.values()))[0][0])   # mise en chauffe
        print()
        print(f"=== {titre} ===")
        print("  " + ", ".join(
            f"{c}={cfg.lire('core.' + c)}" for c in (
                "silence_ms", "rassemblement_ms", "rassemblement_inacheve_ms",
                "eou_patience_ms", "eou_max_prolongations",
                "stt_fenetre_ajustee")))
        print(f"  {'prompt':<20}{'morceaux':>9}{'passages':>10}"
              f"{'texte prêt':>12}{'messages':>10}{'le dernier part':>17}")
        for nom, morceaux in prompts.items():
            stt.passages = {"ajuste": 0, "repli": 0, "ordinaire": 0}
            r = jouer(cfg, stt, vad, det, morceaux)
            if r is None:
                print(f"  {nom:<20} rien de transcrit")
                continue
            part = "jamais" if r["part"] is None else f"{r['part']:.1f} s"
            verdict = "" if r["envois"] == 1 else (
                "   ← COUPÉ" if r["envois"] > 1 else "   ← rien n'est parti")
            print(f"  {nom:<20}{r['segments']:>9}{r['passes']:>10}"
                  f"{r['pret']:>10.1f} s{r['envois']:>10}{part:>17}{verdict}")
            print(f"      « {r['texte'][:170]} »")
            print(f"      indices, morceau par morceau : "
                  f"{' | '.join(r['indices'])}")
            if r["reste"]:
                print(f"      resté en attente : « {r['reste'][:80]} »")
    return 0


if __name__ == "__main__":
    sys.exit(main())
