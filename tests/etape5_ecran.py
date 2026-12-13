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
"""Acceptation de la COUCHE TK — étape 5, la part qui touche l'écran.

Un banc d'interface ne remplace pas un œil : il ne dit pas si c'est lisible. Il
dit une chose que l'œil ne voit PAS, et qui est justement ce qui casse en
séance — **le contrat de fil**.

    Le fil d'interface ne bloque jamais sur une réponse humaine.

Une boîte de dialogue modale fait exactement l'inverse : `wait_window()` arrête
la boucle qui devait afficher la bulle suivante, pomper la file et laisser le ⏹
agir. Le défaut ne se voit pas au premier essai — il se voit le jour où deux
questions arrivent ensemble, c'est-à-dire le jour où l'on en a besoin.

Ce banc ouvre donc une VRAIE fenêtre, pose de VRAIES questions depuis des fils
de travail, et vérifie que la boucle continue de tourner. Il se ferme tout
seul ; il ne demande rien à personne.

    python tests/etape5_ecran.py
"""

import logging
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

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


def fin():
    print()
    print("=" * 72)
    if _echecs:
        print(f"SELF-TEST : {len(_echecs)} échec(s)")
        for e in _echecs:
            print("   ✗", e)
        sys.exit(1)
    print("SELF-TEST : tous les critères passent")
    print("=" * 72)
    sys.exit(0)


try:
    import tkinter as tk
except Exception as e:                                        # noqa: BLE001
    print(f"  — Tk indisponible ici ({e}) : banc sans objet —")
    sys.exit(0)

try:
    _essai = tk.Tk()
    _essai.withdraw()
    _essai.destroy()
except Exception as e:                                        # noqa: BLE001
    # Pas d'écran : ce n'est pas un échec du code, c'est une machine sans
    # affichage. Le dire vaut mieux que de rougir pour une raison qui n'a rien
    # à voir avec le produit.
    print(f"  — aucun affichage disponible ({e}) : banc sans objet —")
    sys.exit(0)

from core import config as cf
from core import panneau as pn
from core.porte.questions import (AUTORISATION, EMBARQUEMENT, FileQuestions,
                                  Question)
from core.registre import DROITS_CORPS, Registre
from core.ui.bulles import Zone
from core.ui.pompe import Pompe
from core.ui.rendu import RenduPanneau

MUET = logging.getLogger("banc.ecran.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent
MODS = RACINE / "tests" / "mods"


def question(titre="Autoriser ?", genre=AUTORISATION, options=("Oui", "Non"),
             delai=30.0, **kw):
    return Question(genre=genre, titre=titre, options=list(options),
                    delai=delai, apercu="rm -rf /home/dupont",
                    message="ce cas-ci mérite un regard", **kw)


racine_tk = tk.Tk()
racine_tk.withdraw()

# ============================================================================
print("— A. Le rendu pose ce que le panneau a dérivé, et rien d'autre —")
# ============================================================================
c = cf.Config(racine=RACINE)
c.ecrire("mcp.poste.actif", True)
reg = Registre({"mcp": MODS / "MCP", "ai": MODS / "AIConnector"}, c)
reg.decouvrir()
reg.activer("poste")
panneau = pn.construire(reg, c, droits_corps=DROITS_CORPS)

cadre = tk.Frame(racine_tk)
rendu = RenduPanneau(cadre, panneau, journal=MUET)
for nom in panneau.onglets():
    rendu.poser(cadre, nom)
racine_tk.update_idletasks()

valeurs = rendu.valeurs()
saisissables = [ch for ch in panneau.champs()
                if not ch.secret and not ch.structure]
cas("chaque champ SAISISSABLE a son widget, et rend une valeur",
    all(ch.chemin in valeurs for ch in saisissables),
    detail=str([ch.chemin for ch in saisissables
                if ch.chemin not in valeurs][:3]))
cas("… et les TABLES n'en ont pas : elles ont leur propre éditeur, et une "
    "ligne de saisie les détruirait",
    all(ch.chemin not in valeurs for ch in panneau.champs() if ch.structure),
    detail=str([ch.cle for ch in panneau.champs() if ch.structure]))
cas("chaque ligne d'autorisation aussi",
    all(l.chemin in valeurs for l in panneau.lignes()))
cas("l'interface parcourt les onglets DU PANNEAU : un onglet ajouté au schéma "
    "et oublié dans la fenêtre laisserait ses champs sans widget, donc jamais "
    "collectés — le défaut de l'invariant 1, déplacé d'un cran",
    set(panneau.onglets()) == {b.onglet for b in panneau.blocs},
    detail=str(panneau.onglets()))

sortie, plaintes = pn.collecter(panneau, valeurs)
egal("l'écran et la collecte sortent de la MÊME liste : rien ne manque — c'est "
     "le défaut qui a rendu la validation vocale inatteignable, et il n'est "
     "plus exprimable", plaintes, [])

secrets = [ch for ch in panneau.champs() if ch.secret]
cas("un champ secret a bien un widget…", all(ch.chemin in rendu._vars
                                             for ch in secrets))
cas("… mais il n'est JAMAIS collecté à l'écriture (§ 11.3)",
    all(ch.chemin not in sortie for ch in secrets))

# LE critère que l'absence a coûté cher : « Enregistrer » écrasait les tables.
tables = [ch for ch in panneau.champs() if ch.structure]
cas("les tables de confidentialité sont bien des STRUCTURES, pas des lignes de "
    "saisie", tables, detail=str([ch.cle for ch in tables]))
avant = {ch.chemin: c.lire(ch.chemin) for ch in tables}
sortie2, _ = pn.collecter(panneau, rendu.valeurs())
pn.appliquer(c, sortie2)
apres = {ch.chemin: c.lire(ch.chemin) for ch in tables}
cas("… et « Enregistrer » ne les TOUCHE PAS : passées par la ligne générique, "
    "elles étaient écrasées par leur `str()`, et au rechargement tout "
    "repartait aux défauts sans un mot — la façon la plus discrète de perdre "
    "les réglages de confidentialité de quelqu'un",
    avant == apres, detail=str({k: type(v).__name__ for k, v in apres.items()}))
# LA PROMESSE EST « JAMAIS ÉCRASÉE PAR SON `str()` », pas « c'est un dict ».
# Les deux se confondaient tant que toute structure portait une table. Elles se
# séparent avec `core.coffre` : ce champ n'est pas un réglage, c'est un BOUTON
# — les comptes vivent dans le fichier .kdbx, pas dans la configuration — et il
# ne stocke donc rien. Exiger un dict le condamnerait pour n'avoir rien à
# stocker, alors que la faute qu'on traque est de le voir devenir la chaîne
# « None » ou « {'texte': …} ».
cas("… et aucune ne devient une CHAÎNE — c'est cela, le défaut : la ligne "
    "générique écrivait leur représentation, et au rechargement tout "
    "repartait aux défauts sans un mot",
    not any(isinstance(v, str) for v in apres.values()),
    detail=str({k: type(v).__name__ for k, v in apres.items()}))

# ---------------------------------------------------------------------------
# LE COUPLAGE QUE LES DEUX CRITÈRES CI-DESSUS NE NOMMENT PAS.
# L'onglet Cerveau ne rend QUE le connecteur choisi — un seul cerveau parle à
# la fois. Le critère « chaque champ saisissable a son widget » ne tient donc
# que parce que la dérivation refuse d'exposer les champs d'un connecteur non
# choisi. Les deux moitiés sont indissociables, et rien jusqu'ici ne le disait :
# rétablir l'une sans l'autre ferait rougir un critère qui accuserait le RENDU
# d'un défaut de la DÉRIVATION, et l'on chercherait la panne à l'autre bout.
inactifs = [b for b in panneau.onglet(pn.MODELE) if not b.actif]
cas("un connecteur non choisi n'a PAS de widget — et c'est légitime : la "
    "dérivation ne lui en déclare pas non plus (§ 11.2, invariant 1)",
    all(ch.chemin not in valeurs
        for b in inactifs for ch in (b.champs + b.avances)))
cas("… c'est bien la DÉRIVATION qui s'en abstient, pas le rendu qui oublie : "
    "un bloc `ai` décoché n'expose rien du tout",
    all(not (b.champs or b.avances or b.droits or b.politiques)
        for b in inactifs), detail=str([b.id for b in inactifs]))

# ---------------------------------------------------------------------------
# La coche est dans la BARRE DE TITRE du bloc. Elle y côtoie le geste qui plie
# et déplie, et les deux se déclenchent au même clic gauche : si la case le
# laissait remonter au cadre, cocher un module le replierait sous le doigt.
_pli = next(iter(rendu.blocs.values()))
cas("un bloc décochable porte sa coche dans son EN-TÊTE — repliée, la ligne "
    "dit encore si le module tourne", any(b.coche is not None
                                          for b in rendu.blocs.values()))
_avec = next(b for b in rendu.blocs.values() if b.coche is not None)
_plie_avant = _avec.corps.winfo_ismapped()
_avec.coche.event_generate("<Button-1>", x=4, y=8)
racine_tk.update_idletasks()
cas("… et cliquer la case ne PLIE pas le bloc : les deux gestes vivent sur la "
    "même ligne, et le second avalerait le premier",
    _avec.corps.winfo_ismapped() == _plie_avant)
cas("… et leur absence de la collecte ne fait pas bruit : elles ont leur "
    "propre éditeur, elles ne sont pas oubliées",
    not any(ch.chemin in " ".join(plaintes) for ch in tables))

cas("les blocs sont repliables — sans quoi six mods de six droits font une "
    "page qu'on ne lit plus", rendu.blocs and all(
        hasattr(b, "basculer") for b in rendu.blocs.values()))
bloc_grise = rendu.blocs.get("exigeant")
cas("… un mod grisé reste replié, et son en-tête porte son motif",
    bloc_grise is not None and not bloc_grise._ouvert.get())

# LE PLI NE SUIT PLUS LA COCHE, il suit ce qu'on vient de demander. Trois mods
# cochés rouvraient trois plis à chaque retour à l'écran, et l'on retrouvait
# dépliée la page qu'on venait justement de replier : `construire(…, ouvrir=…)`
# nomme désormais LE SEUL bloc déplié. Le critère qui attendait encore
# l'ancienne règle rougissait pour cette raison-là, pas pour une faute.
cas("… sans qu'on le demande, AUCUN pli ne s'ouvre — même cochés, les mods "
    "rendent la page repliée qu'on avait laissée",
    not any(b._ouvert.get() for b in rendu.blocs.values()),
    detail=str([i for i, b in rendu.blocs.items() if b._ouvert.get()]))

cadre_pli = tk.Frame(racine_tk)
rendu_pli = RenduPanneau(cadre_pli, pn.construire(reg, c,
                                                  droits_corps=DROITS_CORPS,
                                                  ouvrir="poste"), journal=MUET)
for nom in rendu_pli.panneau.onglets():
    rendu_pli.poser(cadre_pli, nom)
racine_tk.update_idletasks()
bloc_poste = rendu_pli.blocs.get("poste")
cas("… le bloc qu'on NOMME s'ouvre : on revient d'un réglage, on doit le "
    "retrouver sous les yeux", bloc_poste is not None
    and bloc_poste._ouvert.get())
cas("… et lui SEUL : déplier les voisins par la même occasion redonne la page "
    "illisible qu'on cherchait à éviter",
    [i for i, b in rendu_pli.blocs.items() if b._ouvert.get()] == ["poste"],
    detail=str([i for i, b in rendu_pli.blocs.items() if b._ouvert.get()]))
bloc_poste.basculer()
cas("… et le pli se referme", not bloc_poste._ouvert.get())

# ============================================================================
print()
print("— B. La pompe ne bloque pas, et présente UNE question à la fois —")
# ============================================================================
f = FileQuestions(pas=0.005)
zone = Zone(racine_tk, f, journal=MUET)
pompe = Pompe(f, ecran=zone.presenter, journal=MUET)

recu = {}


def poser(nom, **kw):
    t = threading.Thread(
        target=lambda: recu.update({nom: f.poser(question(titre=nom, **kw))}),
        daemon=True)
    t.start()
    return t


t1 = poser("première")
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() == 0:
    time.sleep(0.005)
t2 = poser("seconde")
while time.monotonic() < fin_attente and f.en_attente() < 2:
    time.sleep(0.005)

t0 = time.monotonic()
q1 = pompe.battre()
duree = time.monotonic() - t0
racine_tk.update()
cas("un battement présente une question", q1 is not None)
cas("… et rend la main tout de suite : aucune fenêtre modale, sinon la boucle "
    "qui devait afficher la suivante s'arrête",
    duree < 0.5, detail=f"{duree * 1000:.0f} ms")
egal("… une bulle est à l'écran", len(zone.bulles), 1)
cas("… et le fil Tk continue de tourner", racine_tk.winfo_exists())

q2 = pompe.battre()
cas("un second battement ne présente RIEN tant que la première est ouverte : "
    "deux questions affichées ensemble feraient répondre à la seconde ce qui "
    "était destiné à la première", q2 is None)
egal("… et la seconde attend toujours", f.en_attente(), 2)

bulle = zone.bulles[0]
egal("la bulle porte l'APERÇU — approuver ce qu'on ne comprend pas n'est pas "
     "approuver (§ 2.3)", bulle.question.apercu, "rm -rf /home/dupont")
bulle.choisir("Oui")
racine_tk.update()
t1.join(2)
egal("cliquer répond à l'appelant", recu.get("première"), "Oui")
egal("… et la bulle disparaît", len(zone.bulles), 0)

# ---- UNE ANNONCE SE RETIRE QUAND ELLE CESSE D'ÊTRE VRAIE ------------------
# Une annonce n'attend aucune réponse : rien ne la ferme quand son objet
# disparaît. Le nombre de la double authentification vaut une minute, et la
# bulle restait à l'écran jusqu'à son échéance, réclamant un geste déjà fait —
# le genre de message qui apprend à ne plus lire les messages.
from core.porte.questions import ANNONCE                        # noqa: E402
for _c in ("ai.copilot:defi", "mcp.poste:autre"):
    zone.presenter(Question(genre=ANNONCE, titre=_c, options=["J'ai vu"],
                            cle=_c), lambda _r=None: None)
racine_tk.update()
egal("deux annonces à l'écran", len(zone.bulles), 2)
egal("on en retire UNE par sa clé", zone.retirer("ai.copilot:defi"), 1)
racine_tk.update()
egal("… et l'autre reste : deux modules ne se ferment pas mutuellement leurs "
     "bulles", [b.question.cle for b in zone.bulles], ["mcp.poste:autre"])
egal("une clé inconnue ne retire rien", zone.retirer("ai.copilot:defi"), 0)
egal("… et une clé VIDE non plus : sans elle on ne désigne rien, et tout "
     "fermer serait le contraire du geste demandé", zone.retirer(""), 0)
egal("… la bulle sans rapport est toujours là", len(zone.bulles), 1)
zone.interrompre()
racine_tk.update()

q3 = pompe.battre()
racine_tk.update()
cas("… la suivante est alors présentée", q3 is not None and q3.titre == "seconde")
zone.bulles[0].choisir("Non")
racine_tk.update()
t2.join(2)
egal("chacune a reçu SA réponse", recu.get("seconde"), "Non")

# ============================================================================
print()
print("— C. Sous charge : le fil d'interface reste vivant —")
# ============================================================================
f = FileQuestions(pas=0.005)
zone = Zone(racine_tk, f, journal=MUET)
pompe = Pompe(f, ecran=zone.presenter, journal=MUET)
recu.clear()
fils = [poser(f"charge{k}") for k in range(10)]
fin_attente = time.monotonic() + 3
while time.monotonic() < fin_attente and f.en_attente() < 10:
    time.sleep(0.005)

battements = 0
t0 = time.monotonic()
while f.en_attente() and time.monotonic() - t0 < 8:
    q = pompe.battre()
    racine_tk.update()
    battements += 1
    if zone.bulles:
        zone.bulles[0].choisir("Oui")
        racine_tk.update()
for t in fils:
    t.join(2)
egal("dix questions posées depuis dix fils sont toutes résolues", len(recu), 10)
cas("… chacune une fois, et chacune appariée",
    all(v == "Oui" for v in recu.values()), detail=str(recu))
cas("… et la fenêtre n'a jamais été bloquée", racine_tk.winfo_exists())

# ============================================================================
print()
print("— D. Le silence : le défaut, ou rien — jamais un accord —")
# ============================================================================
f = FileQuestions(pas=0.005)
zone = Zone(racine_tk, f, journal=MUET)
pompe = Pompe(f, ecran=zone.presenter, journal=MUET)

recu.clear()
t = poser("autorisation sans réponse", delai=30.0)
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() == 0:
    time.sleep(0.005)
pompe.battre()
racine_tk.update()
zone.bulles[0].expirer()
racine_tk.update()
t.join(2)
egal("une AUTORISATION sans réponse rend None — ni accord, ni refus imputé à "
     "l'utilisateur (invariant 9)", recu.get("autorisation sans réponse"), None)

recu.clear()
t = threading.Thread(target=lambda: recu.update(
    {"emb": f.poser(Question(genre=EMBARQUEMENT, titre="emb",
                             options=["Embarquer", "Confidentialiser",
                                      "Rejeter"],
                             defaut="Confidentialiser", delai=30.0))}),
    daemon=True)
t.start()
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() == 0:
    time.sleep(0.005)
pompe.battre()
racine_tk.update()
zone.bulles[0].expirer()
racine_tk.update()
t.join(2)
egal("un EMBARQUEMENT sans réponse retient son défaut PROTECTEUR (§ 4.5) — et "
     "ce n'est pas une entorse : cette règle-là vaut pour une autorisation",
     recu.get("emb"), "Confidentialiser")

recu.clear()
t = poser("fermée à la croix")
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() == 0:
    time.sleep(0.005)
pompe.battre()
racine_tk.update()
zone.bulles[0].fermer()
racine_tk.update()
t.join(2)
egal("fermer une bulle sans répondre est un RENONCEMENT, pas un refus",
     recu.get("fermée à la croix"), None)

# ============================================================================
print()
print("— E. Le ⏹ vide l'écran comme il vide la file —")
# ============================================================================
f = FileQuestions(pas=0.005)
zone = Zone(racine_tk, f, journal=MUET)
pompe = Pompe(f, ecran=zone.presenter, journal=MUET)
recu.clear()
fils = [poser(f"i{k}") for k in range(3)]
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() < 3:
    time.sleep(0.005)
pompe.battre()
racine_tk.update()
n_file = f.interrompre("bouton ⏹")
n_ecran = zone.interrompre()
racine_tk.update()
for t in fils:
    t.join(2)
egal("la file résout les trois", n_file, 3)
cas("… l'écran retire ce qui restait affiché : une bulle morte survivrait à sa "
    "question", n_ecran >= 1 and not zone.bulles, detail=str(n_ecran))
cas("… et chaque appelant reçoit None", all(v is None for v in recu.values()),
    detail=str(recu))

# ============================================================================
print()
print("— F. Un présentateur qui lève ne laisse personne pendu —")
# ============================================================================
f = FileQuestions(pas=0.005)


def presentateur_casse(q, repondre):
    raise RuntimeError("le thème Tk a lâché")


pompe = Pompe(f, ecran=presentateur_casse, journal=MUET)
recu.clear()
t = poser("malchanceuse")
fin_attente = time.monotonic() + 2
while time.monotonic() < fin_attente and f.en_attente() == 0:
    time.sleep(0.005)
pompe.battre()
t.join(2)
egal("la question est résolue en « sans réponse » plutôt que de rester "
     "pendante jusqu'à son échéance, son appelant avec",
     recu.get("malchanceuse"), None)
egal("… et la file est vide", f.en_attente(), 0)

f = FileQuestions(pas=0.005)
pompe = Pompe(f, ecran=lambda q, r: None, journal=MUET)
cas("un battement sur une file vide ne fait rien et ne lève pas",
    pompe.battre() is None)

racine_tk.destroy()
fin()
