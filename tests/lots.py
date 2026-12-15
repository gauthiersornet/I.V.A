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
"""LES LOTS — ne relancer que ce qu'on est susceptible d'avoir cassé.

Quarante-huit bancs, plusieurs minutes pour le tour complet : à ce prix-là on ne
les relance pas à chaque retouche, et l'on finit par ne plus les relancer du
tout. Les lots servent à ça — un domaine, les bancs qui le couvrent, et rien
d'autre.

    python tests/lots.py                    la liste des lots
    python tests/lots.py reco               un lot
    python tests/lots.py reco parole        plusieurs, sans doublon
    python tests/lots.py --tout             TOUT, y compris ce qui n'est
                                            dans aucun lot

**UN BANC PEUT APPARTENIR À DEUX LOTS, et c'est le point.** Les fautes se
logent aux frontières : la fenêtre qui pilote la chaîne vocale, l'orchestrateur
qui nourrit la synthèse, le protocole que trois connecteurs se partagent.
Ranger chaque banc dans une seule case reviendrait à choisir lequel des deux
domaines n'est pas éprouvé quand on touche à leur jointure. On les met donc dans
les deux, et le lanceur ne les exécute qu'une fois par tour.

**ET `--tout` NE SE FIE PAS AUX LOTS.** Il relève les fichiers SUR LE DISQUE.
Un banc neuf qu'on aurait oublié de ranger reste couvert, et le lanceur le
signale plutôt que de le taire : un découpage qui perd silencieusement de la
couverture est pire que pas de découpage du tout.
"""

import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
BANCS = RACINE / "tests"

# ============================================================================
# LES LOTS
# ============================================================================
# Chaque entrée : (à quoi l'on touche, les bancs qui le couvrent).
LOTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "socle": (
        "config, contrats, manifeste, registre — tout en dépend",
        ("etape1_config", "etape1_contrats", "etape1_manifeste",
         "etape1_registre", "etape1_entrees_laides"),
    ),
    "reco": (
        "reconnaissance vocale : qui parle, barge-in, écho, enrôlement",
        ("etape3_voix", "etape13_voix", "etape14_bargein", "etape15_qui_parle",
         # LES MESURES DE RÉACTIVITÉ SONT ICI, et pas dans un lot à elles :
         # leur seul critère qui compte est « la capture se comporte à
         # l'identique ». Il doit donc partir avec ce qu'il surveille.
         "etape32_mesures_reactivite",
         # LE ⏹ DOIT COUPER UNE LECTURE QUI A SURVÉCU À SON TOUR. C'est le cas
         # que le tour découplé CRÉE, et il se joue exactement là où le
         # barge-in se joue : sur le drapeau d'interruption.
         "etape33_tour_decouple",
         # L'ÉCHELLE D'INTERRUPTION REMPLACE LE BARGE-IN quand sa case est
         # cochée : les deux machines se nourrissent des mêmes trames, au même
         # endroit, et casser l'une s'entend aussitôt dans l'autre.
         "etape35_interruption_graduee",
         # L'ENVOI ANTICIPÉ DÉCOUPE LA PAROLE EN MORCEAUX À LA PAUSE, et c'est
         # l'écouteur qui les annonce, sur le fil audio, sans fermer le
         # segment : une erreur de borne coûte une parole dite deux fois ou
         # perdue, et ne se voit nulle part ailleurs.
         "etape36_envoi_anticipe",
         # FRONTIÈRES. La fenêtre ouvre et ferme la chaîne, l'orchestrateur
         # décide de ce qui remonte au modèle : casser l'un s'entend dans
         # l'autre.
         "etape5_interface", "etape4_orchestrateur"),
    ),
    "parole": (
        "synthèse : découpage en phrases, équilibrage, lecture, pause",
        ("etape13_voix", "etape3_voix",
         # LE PREMIER SON SE DATE AU LECTEUR : la mesure vit des deux côtés de
         # la frontière, elle part donc avec les deux lots.
         "etape32_mesures_reactivite",
         # LES TROIS ÉTATS D'UNE PHRASE VERSÉE viennent du pipeline de lecture :
         # qui touche au pipeline touche à ce banc-là.
         "etape33_tour_decouple",
         # LA BAISSE DE VOLUME, LA PAUSE ET LA REPRISE VIVENT DANS LE LECTEUR
         # ET LE PIPELINE : qui touche à la lecture touche à ce banc-là.
         "etape35_interruption_graduee",
         # LA BOUCHE RETENUE EST UN QUATRIÈME ÉTAT DU PIPELINE : la réponse
         # existe, s'accumule, et ne sonne pas encore. Qui touche à la lecture
         # touche à ce qui la retient.
         "etape36_envoi_anticipe",
         # FRONTIÈRES. `filtre_parole` décide de ce qui se prononce et où l'on
         # coupe ; la `Bouche` et l'affichage au fil vivent chez les deux
         # autres.
         "etape6_protocole", "etape4_orchestrateur", "etape5_interface"),
    ),
    "copilot": (
        "le connecteur Copilot : console, lecture des réponses, pièces jointes",
        ("etape6_copilot", "etape6_protocole", "etape12_image_fichier",
         # FRONTIÈRE. La boucle d'appels d'outils et la Bouche sont chez
         # l'orchestrateur, pas chez le connecteur.
         "etape4_orchestrateur"),
    ),
    "cerveaux": (
        "les autres connecteurs — Claude, local — et ce qu'ils partagent",
        ("etape6_claude", "etape6_local", "etape6_protocole",
         "etape4_orchestrateur"),
    ),
    "securite": (
        "porte, sas, feutre, accords, validation — ce qui refuse",
        ("etape2_porte", "etape2_sas", "etape2_questions", "etape2_validation",
         "etape10_feutre", "etape11_accords",
         # UNE ACTION, UNE QUESTION. Le compte des questions réellement posées
         # se joue sur la jointure porte/sas : qui touche à l'une des deux la
         # casse chez l'autre.
         "etape24_question_unique", "etape34_mesure_des_doubles",
         # FRONTIÈRE. Les outils d'image et de fichier passent par le sas.
         "etape12_image_fichier"),
    ),
    "interface": (
        "la fenêtre, l'écran, les tables, les champs de réglage",
        ("etape5_interface", "etape5_ecran", "etape9_tables",
         # FRONTIÈRES. L'interface ne montre que ce que le manifeste déclare
         # et ce que la config porte.
         "etape1_manifeste", "etape1_config"),
    ),
    "outils": (
        "MCP/poste, sources de l'utilisateur, image et fichier",
        ("etape7_poste", "etape8_sources", "etape12_image_fichier",
         # LA MESURE DES DOUBLES VIT DANS LE VEILLEUR : elle part avec les
         # sources de l'utilisateur, pas toute seule.
         "etape34_mesure_des_doubles",
         # FRONTIÈRE. Les trois mods partagent le contrat `ServiceMCP` et la
         # normalisation du catalogue : casser l'un des deux nouveaux se voit
         # chez le premier, et réciproquement.
         "etape16_navigateur", "etape17_courriel"),
    ),
    "mods": (
        "les mods du monde extérieur : navigateur et courriel",
        ("etape16_navigateur", "etape17_courriel",
         # FRONTIÈRES. Un mod n'existe que si son manifeste se lit, si le
         # registre le découvre, et si la porte sait juger ses droits ; ses
         # pièces ne remontent que si le sas les laisse passer.
         "etape1_manifeste", "etape1_registre", "etape2_porte",
         "etape2_sas"),
    ),
}

# Ce que ce venv-ci ne peut pas charger. Un banc qui tombe là-dessus n'est ni
# vert ni rouge : il n'a pas tourné, et le dire autrement serait mentir dans
# les deux sens.
MANQUANT = ("ModuleNotFoundError", "ImportError: cannot import name")


def bancs_du_disque() -> list[str]:
    return sorted(p.stem for p in BANCS.glob("etape*.py"))


def orphelins() -> list[str]:
    ranges = {n for _, noms in LOTS.values() for n in noms}
    return [n for n in bancs_du_disque() if n not in ranges]


def lancer(nom: str) -> tuple[str, str]:
    """Rend (verdict, détail). Verdict : « vert », « rouge », « absent »."""
    fichier = BANCS / f"{nom}.py"
    if not fichier.exists():
        return "absent", "le fichier n'existe pas"
    r = subprocess.run([sys.executable, str(fichier)], cwd=str(RACINE),
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    sortie = (r.stdout or "") + (r.stderr or "")
    if r.returncode == 0:
        return "vert", ""
    for marque in MANQUANT:
        if marque in sortie:
            ligne = next((l.strip() for l in sortie.splitlines()
                          if marque in l), marque)
            return "absent", ligne[:120]
    # LE PREMIER CRITÈRE TOMBÉ, débarrassé de sa croix et de son détail : la
    # croix est déjà en tête de ligne ici, et la répéter fait lire deux échecs
    # là où il n'y en a qu'un.
    echecs = [l.strip().lstrip("✗").strip()
              for l in sortie.splitlines() if l.strip().startswith("✗")]
    echecs = [e for e in echecs if e and not e.startswith("critère")]
    if not echecs:
        return "rouge", f"code de sortie {r.returncode}"
    premier = " ".join(echecs[0].split())
    return "rouge", (premier[:150] + ("…" if len(premier) > 150 else ""))


def liste() -> None:
    print("Les lots — `python tests/lots.py <lot> [<lot>…]` ou `--tout`\n")
    for nom, (quoi, bancs) in LOTS.items():
        print(f"  {nom:<11} {quoi}")
        print(f"  {'':<11} {len(bancs)} banc(s) : {', '.join(bancs)}\n")
    perdus = orphelins()
    if perdus:
        print("⚠ DANS AUCUN LOT — ils ne partent qu'avec `--tout` :")
        for n in perdus:
            print(f"    {n}")
        print()
    print(f"  --tout      les {len(bancs_du_disque())} bancs du disque")


def main(args: list[str]) -> int:
    if not args:
        liste()
        return 0
    if "--tout" in args:
        # LE DISQUE FAIT FOI, pas la table : un banc neuf mal rangé reste
        # couvert, et il est nommé pour qu'on le range.
        noms, titre = bancs_du_disque(), "TOUT"
        perdus = orphelins()
        if perdus:
            print(f"⚠ {len(perdus)} banc(s) dans aucun lot : "
                  f"{', '.join(perdus)}\n")
    else:
        inconnus = [a for a in args if a not in LOTS]
        if inconnus:
            print(f"✗ lot inconnu : {', '.join(inconnus)}\n")
            liste()
            return 2
        # DÉDOUBLONNÉ, dans l'ordre où les lots ont été demandés : un banc
        # frontière appartient à deux lots, il ne tourne pas deux fois.
        noms, vus = [], set()
        for a in args:
            for n in LOTS[a][1]:
                if n not in vus:
                    vus.add(n)
                    noms.append(n)
        titre = " + ".join(args)

    print(f"— {titre} : {len(noms)} banc(s) —\n")
    verts, rouges, absents = [], [], []
    for n in noms:
        verdict, detail = lancer(n)
        if verdict == "vert":
            print(f"  ✓ {n}")
            verts.append(n)
        elif verdict == "absent":
            print(f"  ⊘ {n} — {detail}")
            absents.append(n)
        else:
            print(f"  ✗ {n} — {detail}")
            rouges.append(n)

    print(f"\n{len(verts)} vert(s)", end="")
    if absents:
        # ON NE LES COMPTE PAS COMME VERTS. Une dépendance absente n'est pas
        # une promesse tenue : c'est une promesse qu'on n'a pas éprouvée, et
        # elle doit se relire dans le venv qui, lui, la porte.
        print(f", {len(absents)} non éprouvé(s) — dépendance absente de ce venv",
              end="")
    if rouges:
        print(f", {len(rouges)} ROUGE(S) : {', '.join(rouges)}")
        return 1
    print(".")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
