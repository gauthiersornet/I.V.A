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
"""M1 et M2 — le relevé du § 4 de `docs/echo_dans_le_decodage.md`.

**Un instrument de mesure, pas un correctif.** Il ne touche à rien : il LIT le
journal d'une séance réelle et en tire les deux chiffres que la directive exige
avant toute ligne de code.

    # 1. lancer depuis un terminal, en gardant une trace
    $env:PYTHONUTF8 = "1"          # PowerShell — voir « le tube » plus bas
    python lanceur.py 2>&1 | tee seance.log

    # 2. faire lire TROIS réponses longues à l'assistant          -> M1
    #    puis DIX barge-ins : parler par-dessus la synthese       -> M2

    # 3. relever
    python tests/releve_m1_m2.py seance.log

**M1 se lit sur la ligne PAR LECTURE, pas sur la conclusion.** Les deux lignes
« le micro entend / n'entend PAS l'assistant » ne parlent que lorsque la
conclusion CHANGE — c'est juste pour elles, et inutilisable comme mesure :
trois lectures qui franchissent toutes le seuil produisent UNE ligne, à la
première ; trois lectures en dessous n'en produisent aucune qui porte un
chiffre. Le chiffre vient de « M1 lecture achevee : … », posée pour cela.

**Le tube, et pourquoi `PYTHONUTF8`.** Redirigé vers un fichier ou un tube,
`stdout` est en cp1252 sous Windows. Mesuré : une ligne portant un émoji ne
part **pas du tout** — `logging` lève `UnicodeEncodeError` et rejette un
traceback sur stderr. Le journal capturé serait donc quasi muet, et un relevé
qui cherche « 👥 » compterait zéro sans le dire. Deux parades, et l'on met les
deux : la variable d'environnement, et des motifs qui ne dépendent d'aucun
caractère non-ASCII — c'est pourquoi on cherche « voix dans la phrase » et non
« 👥 2 voix dans la phrase ».
"""

import re
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def plat(texte: str) -> str:
    """Le texte SANS accents ni émojis, en minuscules.

    On compare des journaux qui ont pu traverser un tube cp1252 : « c'était »
    y devient « c'�tait », et l'émoji disparaît en emportant sa ligne. Aplatir
    des deux côtés rend le relevé indifférent à ce qui s'est perdu en route.
    """
    t = unicodedata.normalize("NFKD", texte or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return "".join(c if c.isascii() else " " for c in t).lower()


# LA LIGNE DE M1 — un fait brut par lecture, posée pour cette mesure.
M1 = re.compile(r"m1 lecture achevee\s*:\s*(\d+) fenetres mesurees,\s*"
                r"(\d+) reconnues comme nous")
M1_VIDE = "m1 lecture achevee : aucune fenetre mesuree"
# Les conclusions — utiles pour le contexte, pas pour le chiffre.
CONCLUT_OUI = "le micro entend l'assistant"
CONCLUT_NON = "le micro n'entend pas l'assistant"
# faster-whisper, a chaque passe de decodage.
DUREE = re.compile(r"processing audio with duration (\d+):(\d+)[.,](\d+)")
# chaine.py — ce qu'on a fait du segment. Motifs SANS emoji ni accent.
VOIX = re.compile(r"(\d+) voix dans la phrase")
NOTRE_VOIX = "c'etait ma propre voix"
BARGE = re.compile(r"barge-in\s+[-—]\s*(.+)")
FERME_DOFFICE = "on ferme d'office"


def main(chemin: Path) -> int:
    brut = chemin.read_text(encoding="utf-8", errors="replace").splitlines()
    lignes = [plat(l) for l in brut]

    lectures = [(int(m.group(1)), int(m.group(2)))
                for l in lignes for m in [M1.search(l)] if m]
    vides = sum(1 for l in lignes if M1_VIDE in l)
    conclusions = [("entend", l) for l in lignes if CONCLUT_OUI in l] + \
                  [("n'entend pas", l) for l in lignes if CONCLUT_NON in l]
    durees = [int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 1000
              for l in lignes for m in [DUREE.search(l)] if m]
    voix = [int(m.group(1)) for l in lignes for m in [VOIX.search(l)] if m]
    echos = sum(1 for l in lignes if NOTRE_VOIX in l)
    barges = [m.group(1).strip()
              for l in lignes for m in [BARGE.search(l)] if m]
    dofice = sum(1 for l in lignes if FERME_DOFFICE in l)

    # Le journal a-t-il traversé un tube qui l'a mutilé ? On le DIT, parce
    # qu'un relevé fait sur un journal amputé rend des zéros crédibles.
    perdues = sum(1 for l in brut if l.startswith("Message: "))
    erreurs = sum(1 for l in brut if "UnicodeEncodeError" in l)

    print("=" * 72)
    print(f"Journal : {chemin}   ({len(brut)} lignes)")
    if perdues or erreurs:
        print()
        print(f"  /!\\ {perdues} ligne(s) REJETEE(S) par logging "
              f"({erreurs} UnicodeEncodeError).")
        print("      Le journal est amputé : relancer avec PYTHONUTF8=1.")
        print("      Sans cela les comptes ci-dessous sont des planchers,")
        print("      pas des mesures.")
    print("=" * 72)

    print()
    print("M1 — le micro entend-il l'assistant, ici ?")
    print("-" * 72)
    if not lectures and not vides:
        print("  /!\\ AUCUNE ligne « M1 lecture achevee ».")
        print("      Soit aucune lecture ne s'est achevée pendant la séance,")
        print("      soit le journal tourne au-dessus de INFO. Relancer depuis")
        print("      un terminal (le raccourci fenêtré n'a pas de stdout).")
    else:
        for i, (m, k) in enumerate(lectures, 1):
            print(f"  lecture {i:2d} : {m:4d} fenêtres, {k:4d} nous "
                  f"({k * 100.0 / m:5.1f} %)")
        if vides:
            print(f"  + {vides} lecture(s) sans aucune fenêtre mesurée "
                  "(trop courtes pour être jugées)")
        if lectures:
            fen = sum(m for m, _ in lectures)
            nous = sum(k for _, k in lectures)
            n = nous * 100.0 / fen
            print()
            print(f"  N global = {nous}/{fen} fenêtres = {n:.1f} %")
            print(f"  (seuil de decision : echo_part_lecture = 50 %)")
            print()
            if n >= 50:
                print("  -> l'echo est ACOUSTIQUE : le micro entend bien la")
                print("     synthese. Le § 5 — decodage par plage — est la")
                print("     bonne correction. Construire.")
            else:
                print("  -> la voix de synthese n'est PAS dans le signal au")
                print("     sens du couplage. Le § 5 ne changerait rien au")
                print("     symptome : chercher l'autre chemin (« ecouter ce")
                print("     peripherique », un mixage stereo, une sortie")
                print("     renvoyee en entree) AVANT d'ecrire une ligne.")
        for quoi, _l in conclusions:
            print(f"  · conclusion journalisée : « {quoi} »")

    print()
    print("M2 — ce que Whisper reçoit aujourd'hui")
    print("-" * 72)
    if not durees:
        print("  /!\\ aucune ligne « Processing audio with duration ».")
        print("      faster-whisper journalise sur son propre logger :")
        print("      vérifier qu'il n'est pas filtré.")
    else:
        t = sorted(durees)
        n = len(t)
        print(f"  {n} passe(s) de decodage")
        print(f"  min {t[0]:6.2f} s   mediane {t[n // 2]:6.2f} s   "
              f"max {t[-1]:6.2f} s   total {sum(t):7.1f} s")
        longues = [d for d in durees if d >= 8.0]
        if longues:
            print(f"  dont {len(longues)} passe(s) >= 8 s — le profil d'un")
            print("  segment qui porte DEUX voix, ou d'une fermeture d'office")
    print()
    print(f"  segments fermes d'office (borne dure) : {dofice}")
    print(f"  segments juges « ma propre voix »     : {echos}")
    if voix:
        print(f"  « N voix dans la phrase »             : "
              f"{', '.join(str(v) for v in voix)}")
    print(f"  barge-ins                             : {len(barges)}")
    for motif in barges[:12]:
        print(f"      · {motif}")

    print()
    print("Reporter ces chiffres au § 4 de docs/echo_dans_le_decodage.md.")
    print("Sans eux, la directive dit que rien n'est audite.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    p = Path(sys.argv[1])
    if not p.is_file():
        print(f"X « {p} » n'existe pas.")
        sys.exit(2)
    sys.exit(main(p))
