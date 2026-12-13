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
"""SÉANCE RÉELLE du connecteur Copilot — la vraie console, la vraie page.

Ce n'est PAS un banc (`etape*.py`) : rien ici ne se prouve en une seconde, et
tout dépend d'une page qu'un tiers contrôle. C'est l'autre moitié, celle que
`etape6_copilot.py` annonce en tête — « les gestes dans la page vivent à part
et ne se calibrent qu'en séance réelle ». Le connecteur est monté exactement
comme en production (registre, hôte, manifeste), sans double : seule la
fenêtre est masquée, et elle se rouvre d'elle-même si la session a expiré.

Ce qu'elle joue, dans l'ordre : le catalogue, deux tours, une image collée en
mémoire, un fichier joint par chemin, un appel d'outil et son résultat, un
barge-in au milieu d'une réponse longue puis la reprise, une discussion neuve.
Chaque tour imprime ce qui a été PRONONCÉ et en combien de temps : une annonce
de narrateur qui s'y glisse, un tour vide, une retape se lisent ici, et nulle
part ailleurs.

    venv\\Scripts\\python.exe tests\\seance_copilot.py

Le compte vient de `config.json` (`ai.copilot.config.compte`) ; le profil est
celui du connecteur (`profils_navigateur/copilot`). La saisie assistée est
DÉCOCHÉE ici, à dessein : cette séance n'a pas de coffre. En production, le
connecteur réclame le mot de passe par `hote.secret()`, que le corps sert
depuis le coffre quand il est ouvert — la fenêtre de connexion ne s'ouvre
alors que si le coffre n'a pas l'entrée. Ici, quand la session a expiré, la
console se rouvre en fenêtre, on se connecte à la main, et elle repart.
"""

import io
import json
import logging
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                             # noqa: BLE001
    pass
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s.%(msecs)03d %(name)s %(message)s",
                    datefmt="%H:%M:%S")
for bruyant in ("urllib3", "asyncio", "PIL"):
    logging.getLogger(bruyant).setLevel(logging.WARNING)

from core import config as cf                                   # noqa: E402
from core import contrats as ct                                 # noqa: E402
from core.hote import HoteCorps                                 # noqa: E402
from core.porte.porte import Porte                              # noqa: E402
from core.porte.questions import FileQuestions                  # noqa: E402
from core.registre import Registre                              # noqa: E402
from core.sas import Sas                                        # noqa: E402
from AIConnector.copilot import console as cs                   # noqa: E402

J = logging.getLogger("seance")
VOLATIL = Path(tempfile.mkdtemp(prefix="iva-seance-"))


def section(titre):
    print("\n" + "=" * 72 + f"\n### {titre}\n" + "=" * 72, flush=True)


def _compte() -> str:
    try:
        brut = json.loads((RACINE / "config.json").read_text(encoding="utf-8"))
        return str(brut["ai"]["copilot"]["config"].get("compte") or "")
    except Exception:                                         # noqa: BLE001
        return ""


c = cf.Config(racine=RACINE)
c.ecrire("ai.copilot.actif", True)
for cle, v in {"compte": _compte(), "fenetre": False, "sans_trace_exige": True,
               "connexion_assistee": False,
               "profil": "profils_navigateur/copilot"}.items():
    c.ecrire(f"ai.copilot.config.{cle}", v)
f = FileQuestions(pas=0.05)
reg = Registre({"ai": RACINE / "AIConnector"}, c)
reg.hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=J),
                     file=f, sas=Sas(c, journal=J),
                     workspace=RACINE / "workspace",
                     demander_secret=lambda *a, **k: None,
                     interruption=None, session_vivante=lambda: True,
                     volatil=lambda: VOLATIL, journal=J)
reg.decouvrir()

section("OUVERTURE")
t0 = time.time()
ok, motif = reg.activer("copilot")
print(f"activer → {ok} — {motif[:160]} ({time.time() - t0:.1f} s)", flush=True)
mod = reg.module("copilot")
if not ok or mod is None:
    # « Target page, context or browser has been closed » au lancement, code
    # de sortie 21 d'Edge : le profil est DÉJÀ tenu par un autre Edge — en
    # général l'application elle-même, ouverte sur le même profil. On ne
    # tue rien : on le dit.
    print("\nla console ne s'est pas ouverte. Si l'application tourne avec le "
          "connecteur Copilot, son Edge tient déjà le profil "
          "`profils_navigateur/copilot` : ferme la séance de l'application, "
          "ou lance celle-ci plus tard.", flush=True)
    sys.exit(1)
print("garanties →", {k: str(v)[:120] for k, v in mod.garanties().items()})
print("etat →", mod.etat(), flush=True)

# LE PROFIL N'A PEUT-ÊTRE PAS DE SESSION : le connecteur a alors rendu la main
# en fenêtre. On attend que l'humain ait fini, puis on repose ce que
# `_reprendre_si_deconnecte` reposerait — le compte, le verrou.
if mod.console.sur_page_de_connexion() or not mod.garanties()["sans_trace"]:
    print("\n>>> CONNECTE-TOI DANS LA FENÊTRE EDGE (j'attends jusqu'à 5 min) <<<\n",
          flush=True)
    fin = time.time() + 300
    etat, detail = "", ""
    while time.time() < fin:
        etat, detail = mod.console.etat_connexion()
        if etat == cs.PRET:
            break
        time.sleep(2)
    print("page →", etat, (detail or "")[:100])
    if etat != cs.PRET:
        sys.exit(2)
    print("compte →", mod._resoudre_compte() or "(rien à faire)")
    mod._verrouiller_la_trace()
    print("garanties →", mod.garanties(), flush=True)

OUTILS = [{"nom": "poste.lire",
           "description": "Lit le presse-papier du poste et rend son texte.",
           "risque": ct.LECTURE,
           "schema": {"properties": {"quoi": {"type": "string",
                                              "description": "« texte »"}}}}]


def tour(texte, pieces=(), interrompre_apres=None):
    t = time.time()
    paroles, appels, fin = [], [], None
    for ev in mod.envoyer(ct.Tour(texte=texte, pieces=list(pieces))):
        if isinstance(ev, ct.Parole):
            paroles.append(ev.texte)
            print(f"   🗣 +{time.time() - t:5.1f} s  {ev.texte}", flush=True)
            if (interrompre_apres is not None
                    and len(paroles) >= interrompre_apres):
                print("   ✋ barge-in", flush=True)
                mod.interrompre_tour()
        elif isinstance(ev, ct.AppelOutil):
            appels.append(ev)
            print(f"   🔧 +{time.time() - t:5.1f} s  {ev.nom} {ev.arguments} "
                  f"id={ev.id}", flush=True)
        elif isinstance(ev, ct.Fin):
            fin = ev
            print(f"   ⏹ +{time.time() - t:5.1f} s  Fin motif={ev.motif!r} "
                  f"code={ev.code!r}", flush=True)
    liv = mod.livrables(None)
    if liv:
        print(f"   🔗 {[(p.nom, p.texte) for p in liv]}", flush=True)
    return paroles, appels, fin


section("1. CATALOGUE")
t0 = time.time()
print("declarer_outils →", mod.declarer_outils(OUTILS),
      f"({time.time() - t0:.1f} s)", flush=True)

section("2. DEUX TOURS ORDINAIRES")
tour("Réponds simplement : bonjour. Rien d'autre.")
tour("De quelle couleur est une pomme mûre ? Une seule phrase.")

section("3. UNE IMAGE COLLÉE EN MÉMOIRE")
png = None
try:
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (480, 120), "white")
    d = ImageDraw.Draw(im)
    try:
        police = ImageFont.truetype("arial.ttf", 40)
    except Exception:                                         # noqa: BLE001
        police = ImageFont.load_default()
    d.text((30, 40), "ABRICOT 731", fill="black", font=police)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    png = buf.getvalue()
except Exception as e:                                        # noqa: BLE001
    print("   (pas d'image :", e, ")")
if png:
    tour("Quel texte vois-tu sur l'image jointe ? Réponds seulement par ce "
         "texte.",
         pieces=[ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=png,
                          origine="capture")])

section("4. UN FICHIER JOINT PAR CHEMIN")
fichier = VOLATIL / "essai_iva.txt"
fichier.write_text("Note de service — essai technique IVA\n\n"
                   "Le phare de Penmarc'h mesure soixante-cinq mètres.\n"
                   "Le mot de passe de cet essai est : citron-vert-42.\n",
                   encoding="utf-8")
tour("Quel est le mot de passe écrit dans le fichier joint ? Réponds seulement "
     "par ce mot de passe.",
     pieces=[ct.Piece(genre=ct.FICHIER, nom=fichier.name, chemin=str(fichier),
                      origine="depot")])

section("5. UN APPEL D'OUTIL, ET SON RÉSULTAT")
paroles, appels, fin = tour("Lis mon presse-papier (texte) avec l'action "
                            "prévue, puis dis-moi ce qu'il contient.")
if appels:
    # LE RÉSULTAT PORTE DES PIÈCES, comme ceux du poste : une image (une
    # capture) ET une pièce de TEXTE (l'état des fenêtres, le presse-papier).
    # C'est la seconde qui a cassé une séance : le connecteur ne savait joindre
    # qu'une image ou un fichier, refusait le texte, et le lot entier restait
    # sur place — le modèle ne recevait rien.
    t = time.time()
    pieces = [ct.Piece(genre=ct.TEXTE, nom="presse-papier",
                       texte="abricot", origine="presse")]
    if png:
        pieces.append(ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=png,
                               origine="capture"))
    for ev in mod.repondre_outils([(a.id, ct.Resultat(
            texte="presse-papier joint, et l'écran avec",
            pieces=pieces)) for a in appels]):
        if isinstance(ev, ct.Parole):
            print(f"   🗣 +{time.time() - t:5.1f} s  {ev.texte}", flush=True)
        elif isinstance(ev, ct.AppelOutil):
            print(f"   🔧 +{time.time() - t:5.1f} s  {ev.nom} {ev.arguments} "
                  "(non servi)", flush=True)
        elif isinstance(ev, ct.Fin):
            print(f"   ⏹ +{time.time() - t:5.1f} s  Fin motif={ev.motif!r} "
                  f"code={ev.code!r}", flush=True)
else:
    print("   (aucun appel d'outil rendu)")

section("6. BARGE-IN AU MILIEU D'UNE RÉPONSE LONGUE, PUIS REPRISE")
tour("Raconte une histoire de vingt phrases sur un phare breton.",
     interrompre_apres=2)
tour("Réponds simplement : deuxième. Rien d'autre.")

section("7. DISCUSSION NEUVE — le verrou et le catalogue repartent")
t0 = time.time()
print("nouvelle_discussion →", mod.nouvelle_discussion(),
      f"({time.time() - t0:.1f} s)", flush=True)
print("garanties →", mod.garanties())
tour("Réponds simplement : ok. Rien d'autre.")

section("8. FERMETURE")
mod.fermer()
print("etat →", mod.etat())
print("\nFIN DE SÉANCE", flush=True)
