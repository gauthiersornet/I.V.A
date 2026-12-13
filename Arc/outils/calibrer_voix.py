#!/usr/bin/env python3
"""CALIBRER LA VOIX — la séance, en console, avec des chiffres.

Une chaîne vocale ne se règle pas en lisant du code : elle se règle en voyant
défiler des nombres pendant qu'on parle. Cet outil montre ce qu'aucun banc ne
peut dire — **si les seuils tiennent sur TA voix, dans TA pièce, avec TON
micro** — et il le montre sans rien enregistrer.

    python outils/calibrer_voix.py                    la séance complète
    python outils/calibrer_voix.py --micro            niveaux seuls, sans modèle
    python outils/calibrer_voix.py --dire "bonjour"   essayer la sortie audio
    python outils/calibrer_voix.py --voix             l'état des carnets
    python outils/calibrer_voix.py --entree 1 --sortie 4     imposer un appareil

**Il te CONDUIT, étape par étape.** À chaque fois il dit quoi faire, puis il
attend. Un vumètre qui défile pendant qu'on se demande à quel moment parler ne
mesure rien : il mesure l'hésitation. Six étapes :

  ① le bruit de fond — tu ne dis rien, on regarde s'il reste sous la porte ;
  ② la sortie audio — une phrase prononcée, que tu dois ENTENDRE ;
  ③ une réponse très courte — « oui » doit passer malgré sa brièveté ;
  ④ une phrase entière — elle doit ressortir d'un bloc ;
  ⑤ une phrase inachevée puis reprise — elle doit rester UNE phrase ;
  ⑥ te faire couper la parole — l'assistant parle, tu l'interromps.

À chaque étape, la ligne du bas montre le niveau, l'état, la durée de parole
accumulée, et surtout **dans combien de temps la phrase se ferme**. C'est ce
compteur qui dit pourquoi rien ne sort : s'il ne descend jamais, la VAD voit
de la parole en permanence.

**Rien n'est écrit sur le disque.** Ni l'audio, ni les transcriptions.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import warnings
warnings.filterwarnings("ignore")

from core import config as cf
from core import peripheriques as per
from core.voix import carnet as cr
from core.voix import chaine as ch
from core.voix import lecteur as lct
from core.voix import micro as mi
from core.voix import moteurs as mt

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("calibrage")

# `faster_whisper` annonce chaque tampon qu'il traite. C'est une information
# utile une fois, et un brouillard ensuite : elle pousse la ligne d'état à
# chaque phrase, et c'est justement ce qui la figeait sur un creux.
logging.getLogger("faster_whisper").setLevel(logging.WARNING)

LONGUE = ("Je vais parler un moment, assez longtemps pour que tu aies le temps "
          "de me couper la parole. Dis n'importe quoi pendant que je parle, et "
          "regarde si je m'arrête. Si je continue, le seuil de coupure est "
          "trop haut. Si je m'arrête alors que tu n'as rien dit, c'est que je "
          "m'entends moi-même, et c'est la marge d'écho qu'il faut revoir.")


def config():
    chemin = RACINE / "config.json"
    return cf.charger(chemin, RACINE) if chemin.exists() \
        else cf.Config(racine=RACINE)


def _case(db: float) -> int:
    return max(0, min(40, int((db + 60) * 40 / 60)))


def barre(db: float, seuil: float, crete: float = -99.0,
          creux: float = 99.0) -> str:
    """UN seul trait, quatre repères : le niveau, ses deux extrêmes, la porte.

        ███  le niveau courant
        |    le plus BAS atteint, et le plus HAUT — les deux curseurs
        ┃    la porte micro

    La ligne est réécrite sur place et n'est figée que lorsqu'un journal la
    pousse — donc au moment où le segment se ferme, donc pendant le silence.
    Sans ces curseurs on ne lisait que des creux, et l'on croyait que rien
    n'arrivait alors que la parole était passée entre deux rafraîchissements.
    """
    n, porte = _case(db), _case(seuil)
    cases = ["·"] * 41
    for i in range(n):
        cases[i] = "█"
    for extreme in (creux, crete):
        if extreme not in (99.0, -99.0):
            cases[_case(extreme)] = "|"
    cases[porte] = "┃"
    return "".join(cases)


def touche_pressee() -> bool:
    """Vrai si l'on vient d'appuyer sur une touche. Ne bloque jamais."""
    try:
        import msvcrt
        if msvcrt.kbhit():
            msvcrt.getwch()
            return True
    except Exception:                                         # noqa: BLE001
        pass
    return False


# ============================================================================
def voir_reglages(c, entree, sortie) -> None:
    print("\n— Les réglages en vigueur —")
    for cle in ("mic_gate_db", "vad_threshold", "silence_ms", "min_speech_ms",
                "min_speech_hard_ms", "eou_threshold", "eou_patience_ms",
                "whisper_path", "tts_engine", "kokoro_voice", "voices_dir",
                "bargein_pause_ms", "bargein_min_speech_ms", "echo_guard_s",
                "echo_veto_similarity", "user_similarity_min"):
        print(f"   {cle:24} = {c.lire('core.' + cle)!r}")

    print("\n— Les périphériques —")
    try:
        import sounddevice as sd
        defauts = sd.default.device
        for sens, impose, idx in (("ENTRÉE", entree, defauts[0]),
                                  ("SORTIE", sortie, defauts[1])):
            choisi = impose if impose is not None else idx
            nom = "(aucun)"
            if choisi is not None and choisi >= 0:
                nom = sd.query_devices(choisi)["name"]
            venue = "imposé" if impose is not None else "défaut système"
            print(f"   {sens} qui s'ouvrira : [{choisi}] {nom}  ({venue})")
        print("   --entree N / --sortie N pour en imposer un autre\n")
        for i, d in enumerate(sd.query_devices()):
            marque = ("in " if d["max_input_channels"] else "   ") + \
                     ("out" if d["max_output_channels"] else "   ")
            print(f"   {i:3}  {marque}  {d['name']}")
    except Exception as ex:                                   # noqa: BLE001
        print(f"   énumération impossible : {ex}")


def nom_du(indice) -> str:
    """Le nom d'un appareil d'entrée, pour retrouver SON carnet."""
    try:
        import sounddevice as sd
        if indice is None:
            indice = sd.default.device[0]
        return str(sd.query_devices(indice)["name"]).strip()
    except Exception:                                         # noqa: BLE001
        return ""


def voir_carnets(c, micro: str) -> None:
    dossier = RACINE / str(c.lire("core.voices_dir", "voices"))
    print(f"\n— Les carnets de « {dossier} » —")
    print(f"   Micro effectif : « {micro} »")
    print(f"   → carnet attendu : signatures-{cr.etiquette(micro)}.npz")
    if not dossier.is_dir():
        print("   (le dossier n'existe pas)")
        return
    attendu = str(c.lire("core.embedding_model", ""))
    print(f"   Modèle réglé : {attendu}")
    print("   Un carnet écrit avec un AUTRE modèle n'est pas lisible : les")
    print("   vecteurs ne seraient pas comparables, et les verdicts")
    print("   d'identité seraient tirés au sort.\n")

    trouves = cr.Carnet.disponibles(dossier)
    if not trouves:
        print("   aucun carnet — il s'en créera un au premier enrôlement.")
    # On lit le fichier SANS passer par `Carnet.charger()` : celui-ci refuse à
    # juste titre un carnet d'un autre modèle, et l'on veut justement pouvoir
    # DIRE avec quel modèle il a été écrit plutôt qu'afficher « 0 voix ».
    for nom, chemin in trouves:
        try:
            import numpy as np
            data = np.load(chemin, allow_pickle=False)
            cles = [k for k in data.files if not k.startswith("__")]
            estampille = (str(data[cr.CLE_MODELE])
                          if cr.CLE_MODELE in data.files else "(non estampillé)")
            roles = ([str(x) for x in data[cr.CLE_ROLES]]
                     if cr.CLE_ROLES in data.files else [])
        except Exception as e:                                # noqa: BLE001
            print(f"   {nom:34} illisible : {e}")
            continue
        ici = " ← CELUI DE CE MICRO" if nom == cr.etiquette(micro) else ""
        print(f"   {nom:34} {len(cles)} voix — "
              f"{', '.join(cles) or 'aucune'}{ici}")
        print(f"   {'':34} rôles : {', '.join(roles) or 'aucun'}")
        if estampille != attendu:
            print(f"   {'':34} ⚠ modèle « {estampille} » — à réenrôler")

    residus = [f.name for f in sorted(dossier.glob("*.wav"))]
    if residus:
        print("\n   ⚠ De l'AUDIO d'enrôlement traîne ici : "
              + ", ".join(residus))
        print("     La version d'aujourd'hui ne garde que les vecteurs ; ces")
        print("     fichiers viennent d'avant. Le carnet sait les purger.")


# ============================================================================
def seance_micro(c, secondes: float, entree) -> None:
    """Les NIVEAUX seuls — sans aucun modèle, donc instantané.

    Le premier écran à regarder : si le niveau au repos dépasse déjà la porte,
    rien de ce qui suit n'aura de sens.
    """
    seuil = float(c.lire("core.mic_gate_db", -55.0))
    print(f"\n— Niveaux, {secondes:.0f} s — « ┃ » est la porte micro "
          f"({seuil:.0f} dB) —")
    print("  Reste SILENCIEUX quelques secondes, puis parle normalement.\n")

    import numpy as np
    import sounddevice as sd

    repos, parole = [], []
    fin = time.monotonic() + secondes

    def rappel(donnees, _n, _t, _e):
        trame = np.asarray(donnees, dtype="float32").reshape(-1)
        db = mi._niveau_db(trame)
        (parole if db >= seuil else repos).append(db)
        print(f"\r  {db:6.1f} dB  {barre(db, seuil)}", end="", flush=True)

    with sd.InputStream(samplerate=mt.SR, channels=1, dtype="float32",
                        blocksize=mt.TRAME, device=entree, callback=rappel):
        while time.monotonic() < fin:
            time.sleep(0.05)
    print("\n")
    if repos:
        haut = sorted(repos)[int(len(repos) * 0.95)]
        print(f"  Repos : 95 % des trames sous {haut:.1f} dB")
        if haut > seuil - 3:
            # Le réglage se fait maintenant DANS l'application — onglet Vocal,
            # groupe « Périphériques », le curseur sous la barre de niveau. Y
            # renvoyer plutôt que de nommer une clé de fichier : c'est là qu'on
            # voit le repère bouger sous le niveau pendant qu'on le tire.
            print(f"  ⚠ Trop près de la porte ({seuil:.0f} dB). Descends la "
                  f"sensibilité vers {haut - 6:.0f} dB (onglet Vocal).")
        else:
            print("  ✓ La porte est bien placée.")
    if parole:
        print(f"  Parole : jusqu'à {max(parole):.1f} dB")
    else:
        print("  ⚠ Rien n'a dépassé la porte — parle plus fort, rapproche le "
              "micro, ou descends la sensibilité (onglet Vocal).")


# ============================================================================
def attendre_phrase(chaine, vus, invite: str, secondes: float,
                    seuil: float) -> bool:
    """Affiche la consigne, ATTEND une phrase, et dit si elle est venue.

    C'est la brique qui manquait : un outil de calibrage doit CONDUIRE. Un
    vumètre qui défile pendant qu'on se demande à quel moment parler ne mesure
    rien — il mesure l'hésitation.
    """
    # ON REPART PROPRE. Une phrase entamée pendant l'étape précédente — ou la
    # voix de l'assistant, que le micro entend très au-dessus de la porte — se
    # fermait au début de celle-ci et la validait sans qu'on ait rien dit.
    jetes = chaine.vider()
    print(f"\n  {invite}")
    print("     (parle, puis TAIS-TOI : c'est le silence qui ferme la phrase)"
          + (f"   [{jetes} reliquat(s) jeté(s)]" if jetes else ""))
    depart = len(vus)
    crete_db, creux_db, crete_vad = -99.0, 99.0, 0.0
    fin = time.monotonic() + secondes
    while time.monotonic() < fin and len(vus) == depart:
        e = chaine.ecouteur
        crete_db = max(crete_db, chaine.niveau_db)
        creux_db = min(creux_db, chaine.niveau_db)
        crete_vad = max(crete_vad, e.derniere_proba)
        reste = (max(0, e.trames_pour_clore - e._trames_silence)
                 * mt.TRAME * 1000 // mt.SR) if e.parle else 0
        # LA COLONNE VAD est le chiffre décisif, et je la promettais sans
        # jamais l'afficher : c'est elle seule qui distingue « le micro
        # n'entend rien » de « la VAD ne reconnaît pas cette voix ».
        print(f"\r     {chaine.niveau_db:6.1f} dB "
              f"{barre(chaine.niveau_db, seuil)} "
              f"crête {crete_db:6.1f} VAD {e.derniere_proba:4.2f}"
              f" (max {crete_vad:4.2f}) "
              f"{'PAROLE' if e.parle else '      '} {e.ms_parole:5d} ms"
              f"  ferme dans {reste:5d} ms", end="", flush=True)
        time.sleep(0.08)
    print("\r" + " " * 100 + "\r", end="")
    if len(vus) == depart:
        e = chaine.ecouteur
        print(f"     ⌛ rien n'a été retenu en {secondes:.0f} s"
              + (f" — tu parlais encore ({e.ms_parole} ms accumulées)"
                 if e.parle else " — la VAD n'a rien vu passer"))
        return False
    return True


def seance_guidee(c, entree, sortie, patience: float) -> None:
    """Le protocole, étape par étape. On dit quoi faire, PUIS on écoute."""
    print("\n— Chargement des moteurs (une minute environ) —")
    charges = {}
    for metier in mt.METIERS:
        t = time.monotonic()
        charges[metier] = mt.charger(metier, c, logger)
        print(f"   {metier:14} {'OK' if charges[metier] else 'absent':7}"
              f" ({time.monotonic() - t:.1f} s)")

    micro = nom_du(entree)
    dossier = RACINE / str(c.lire("core.voices_dir", "voices"))
    carnet, dit = cr.pour_le_micro(
        dossier, getattr(charges.get(mt.EMPREINTE), "modele", "aucun"), micro)
    carnet.charger()
    roles = carnet.roles_du_micro()
    print(f"\n   micro    : {micro}")
    print(f"   carnet   : {carnet.chemin.name} — {len(carnet)} voix "
          f"({', '.join(roles.voix()) or 'aucune'})")
    print(f"   autorité : {roles.autorite() or 'AUCUNE'}"
          + (f"   [{carnet.motif}]" if carnet.motif else ""))
    if dit:
        print(f"   {dit}")

    vus, segments = [], []

    def sur_phrase(p):
        vus.append(("retenue", p))
        print(f"     ✓ « {p.texte} »   [{p.ms_parole} ms de parole, "
              f"{p.locuteur or 'présumé unique'}]")

    def sur_rejet(m):
        vus.append(("rejetée", m))
        print(f"     ✗ {m}")

    def sur_segment(seg):
        # TOUT ce qui se ferme, même ce qu'on écarte ensuite. C'est la seule
        # façon de distinguer « le micro n'a rien entendu » de « Whisper n'a
        # rien compris » de « ce locuteur n'a pas la parole ».
        segments.append(seg)
        if seg.verdict == mi.BRUIT:
            print(f"     · segment écarté : {seg.ms_parole} ms, "
                  f"rien de transcrit")
        elif not seg.texte:
            print(f"     · segment de {seg.ms_parole} ms — Whisper n'a rien "
                  f"compris")

    chaine = ch.Chaine(c, ecoute=charges[mt.ECOUTE],
                       transcription=charges[mt.TRANSCRIPTION],
                       synthese=charges[mt.SYNTHESE],
                       empreinte=charges[mt.EMPREINTE],
                       fin_de_tour=charges[mt.FIN_DE_TOUR],
                       roles=roles, voix=dict(carnet.voix),
                       assistant=carnet.assistant,
                       sur_phrase=sur_phrase, sur_rejet=sur_rejet,
                       sur_segment=sur_segment,
                       lecteur=lct.Lecteur(peripherique=sortie),
                       journal=logger)
    ok, motif = chaine.demarrer(entree)
    if not ok:
        print(f"\n  ✗ {motif}")
        return

    seuil = float(c.lire("core.mic_gate_db", -55.0))
    resultats = []
    try:
        # ① Le bruit de fond, mesuré sur le micro DE LA SÉANCE.
        print("\n\n═══ ① Le bruit de fond ═══")
        print("  NE DIS RIEN pendant six secondes.")
        fin = time.monotonic() + 6.0
        mesures = []
        while time.monotonic() < fin:
            mesures.append(chaine.niveau_db)
            print(f"\r     {chaine.niveau_db:6.1f} dB "
                  f"{barre(chaine.niveau_db, seuil)}", end="", flush=True)
            time.sleep(0.08)
        haut = sorted(mesures)[int(len(mesures) * 0.95)] if mesures else -99.0
        print(f"\r     bruit de fond : 95 % sous {haut:.1f} dB "
              f"(porte à {seuil:.0f})" + " " * 24)
        if haut > seuil - 3:
            print(f"     ⚠ trop près de la porte — descends `mic_gate_db` "
                  f"vers {haut - 6:.0f}")
            resultats.append(("bruit de fond", f"⚠ {haut:.1f} dB"))
        else:
            print("     ✓ la porte est bien placée")
            resultats.append(("bruit de fond", f"✓ {haut:.1f} dB"))
        chaine.ecouteur.reinitialiser()

        if charges[mt.SYNTHESE] is not None:
            print("\n═══ ② La sortie audio ═══")
            # ON APPREND SA VOIX D'ABORD : prononcer avant d'avoir la
            # référence d'écho, c'est se faire transcrire soi-même — la phrase
            # d'essai est ressortie comme si l'utilisateur l'avait dite.
            chaine.apprendre_ma_voix()
            chaine.dire(["Bonjour. Si tu m'entends, la sortie est la bonne."])
            chaine.interruption.ouvrir_tour()
            chaine.vider()
            print("     ✓ phrase prononcée — si tu n'as rien entendu, "
                  "relance avec --sortie N")
            resultats.append(("sortie audio", "prononcée"))

        print("\n═══ ③ Une réponse TRÈS COURTE ═══")
        bon = attendre_phrase(chaine, vus, "Dis simplement « oui ».",
                              patience, seuil)
        resultats.append(("« oui » court", "✓" if bon else "⌛ rien"))

        print("\n═══ ④ Une phrase complète ═══")
        bon = attendre_phrase(
            chaine, vus,
            "Dis une phrase entière — par exemple « je voudrais documenter la "
            "procédure de création de compte ».", patience, seuil)
        resultats.append(("phrase entière", "✓" if bon else "⌛ rien"))

        print("\n═══ ⑤ Une phrase INACHEVÉE, puis une reprise ═══")
        print("  Dis « et ensuite il faudrait… », TAIS-TOI deux secondes,")
        print("  puis reprends « … créer le compte ». Ce doit rester UNE")
        print("  seule phrase : le détecteur de fin de tour doit prolonger.")
        bon = attendre_phrase(chaine, vus, "À toi.", patience + 5.0, seuil)
        resultats.append(("fin de tour", "✓" if bon else "⌛ rien"))

        # DEUX questions, et il faut les poser séparément : « est-ce qu'il se
        # coupe tout seul ? » et « est-ce qu'on peut le couper ? ». Un seul
        # essai ne répond qu'à la moitié, et un essai raté ne laisse aucune
        # seconde chance — d'où les tours.
        essais = (
            ("NE DIS RIEN. Je dois aller au bout tout seul.", False),
            ("PARLE par-dessus moi pour me couper.", True),
            ("Encore une fois : coupe-moi.", True),
        )
        for consigne, doit_couper in (essais if charges[mt.SYNTHESE] else ()):
            print("\n═══ ⑥ Me couper la parole ═══")
            print(f"  {consigne}")
            time.sleep(1.2)
            chaine.interruption.ouvrir_tour()
            chaine.bargein.ouvrir_tour()
            chaine.dire([LONGUE])
            coupe = chaine.interruption.leve()
            if doit_couper:
                print(f"     ✓ COUPÉ : {coupe}" if coupe else
                      "     ⌛ pas coupé — le seuil de coupure est trop haut, "
                      "ou l'assistant a pris ta voix pour la sienne")
                resultats.append(("couper l'assistant",
                                  "✓" if coupe else "⌛ pas coupé"))
            else:
                print(f"     ⚠ IL S'EST COUPÉ TOUT SEUL : {coupe}" if coupe
                      else "     ✓ il va au bout sans se couper lui-même")
                resultats.append(("ne pas se couper seul",
                                  "⚠ s'est coupé" if coupe else "✓"))
            chaine.interruption.ouvrir_tour()
    except KeyboardInterrupt:
        print("\n  (interrompu)")
    finally:
        chaine.arreter()
        time.sleep(0.3)

    print("\n\n═══ RÉSUMÉ ═══")
    for quoi, etat in resultats:
        print(f"   {quoi:18} {etat}")
    print("\n   Phrases retenues :")
    retenues = [x for q, x in vus if q == "retenue"]
    if not retenues:
        print("      aucune.")
    for x in retenues:
        print(f"      {x.ms_parole:5d} ms  « {x.texte} »")
    for q, x in vus:
        if q == "rejetée":
            print(f"      ✗ {x}")
    ecartes = [g for g in segments if not (g.retenu and g.texte)]
    if ecartes:
        print(f"\n   Segments fermés mais ÉCARTÉS : {len(ecartes)}")
        for g in ecartes:
            print(f"      {g.ms_parole:5d} ms  verdict « {g.verdict} »  "
                  f"texte « {g.texte} »")
    elif not retenues:
        print("\n   AUCUN segment ne s'est même fermé : la VAD n'a jamais vu")
        print("   de parole. Regarde la colonne VAD — si elle reste sous le")
        print("   seuil quand tu parles, c'est `vad_threshold` ou le canal du")
        print("   micro qui est en cause.")


def essayer_synthese(c, texte: str, sortie) -> None:
    print("\n— Chargement de la synthèse —")
    synthese = mt.charger(mt.SYNTHESE, c, logger)
    if synthese is None:
        print("   ✗ aucune synthèse disponible.")
        return
    audio = synthese.prononcer(texte)
    if audio is None:
        print("   ✗ rien n'a été produit.")
        return
    print(f"   {synthese.nom} : {len(audio) / mt.SR:.1f} s de son — j'écoute "
          f"sur la sortie [{sortie if sortie is not None else 'défaut'}]")

    class M:
        pass
    m = M()
    m.audio = audio
    lct.Lecteur(peripherique=sortie).jouer(m)
    print("   ✓ joué. Si tu n'as rien entendu, essaie --sortie N.")


# ============================================================================
def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--micro", action="store_true",
                   help="niveaux seuls, sans charger aucun modèle")
    p.add_argument("--voix", action="store_true", help="l'état des carnets")
    p.add_argument("--dire", metavar="TEXTE", help="prononcer une phrase")
    p.add_argument("--entree", type=int, default=None,
                   help="numéro du micro à ouvrir")
    p.add_argument("--sortie", type=int, default=None,
                   help="numéro de la sortie audio")
    p.add_argument("--duree", type=float, default=20.0,
                   help="patience à CHAQUE étape, en secondes (défaut : 20)")
    a = p.parse_args()

    c = config()
    voir_reglages(c, a.entree, a.sortie)
    if a.dire:
        essayer_synthese(c, a.dire, a.sortie)
        return 0
    voir_carnets(c, nom_du(a.entree))
    if a.voix:
        return 0
    if a.micro:
        seance_micro(c, a.duree, a.entree)
        return 0
    # Plus de vumètre d'avant-séance : il défilait pendant qu'on se demandait
    # à quel moment parler, et ne mesurait que l'hésitation. Le bruit de fond
    # se mesure MAINTENANT, dans le protocole, sur le micro de la séance.
    seance_guidee(c, a.entree, a.sortie, a.duree)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
