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
"""Acceptation de la REPRISE APRÈS DÉCONNEXION — étape 21. § 4.2.

Constaté en séance réelle : un casque sans fil s'éteint au milieu d'un travail
d'une heure. À partir de cet instant, CHAQUE phrase de l'assistant écrit la
même ligne dans le journal — « refuse 16000 Hz mono … Invalid device
[-9996] » — et sort dans le mauvais haut-parleur. Cinquante fois. Rallumer le
casque n'y change rien. Il faut relancer toute la séance, et l'on perd le fil
de ce qu'on faisait.

La cause n'est pas dans la synthèse : **PortAudio fige son énumération quand
il s'initialise.** L'index retenu continue de désigner un appareil qui n'existe
plus, et l'appareil rebranché n'entre dans aucune liste. Rien de cela ne se
lit dans le message d'erreur, qui parle de fréquence d'échantillonnage.

Ce banc éprouve les trois gestes que la panne impose, et il le fait **sans
aucun matériel** : le pilote audio est simulé, on lui fait perdre puis
retrouver un appareil à la commande.

  • **détecter** qu'un refus d'ouverture est une DISPARITION et non un refus
    de format — les deux rendent la même exception ;
  • **retrouver** l'appareil, ce qui exige de réinitialiser PortAudio, et ne
    peut donc se faire qu'à un instant où aucun flux n'est ouvert ;
  • **recharger** en RÉSOLVANT LE NOM À NOUVEAU : après réinitialisation les
    index ont bougé, et réutiliser l'ancien est exactement ce qui échouait.

Et un quatrième, qui n'est pas de la mécanique mais de l'usage : **ne le dire
qu'une fois**. Un incident répété à chaque morceau de son noie le journal et
cache tout le reste.

    python tests/etape21_reprise_audio.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import peripheriques as per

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


CASQUE = "Haut-parleurs (PRO X Wireless Gaming Headset)"
INTERNE = "Haut-parleurs (Realtek Audio)"


class PiloteFactice:
    """Un pilote audio dont on débranche les appareils à la main.

    Il reproduit le comportement qui fait mal : l'énumération ne change QUE
    lorsqu'on réinitialise, exactement comme PortAudio.
    """

    def __init__(self, branches):
        self.branches = list(branches)
        self._vus = list(branches)          # ce que la bibliothèque « croit »
        self.reinits = 0

    def query_devices(self, index=None):
        fiches = [{"name": n, "max_input_channels": 0,
                   "max_output_channels": 2, "hostapi": 0}
                  for n in self._vus]
        return fiches[index] if index is not None else fiches

    def query_hostapis(self, _i):
        return {"name": "MME"}

    def _terminate(self):
        pass

    def _initialize(self):
        self.reinits += 1
        self._vus = list(self.branches)     # LÀ seulement la liste se rafraîchit

    def debrancher(self, nom):
        self.branches = [n for n in self.branches if n != nom]

    def rebrancher(self, nom, position=0):
        if nom not in self.branches:
            self.branches.insert(position, nom)


def poser(pilote):
    per._sd = lambda: pilote
    per._derniere_reprise = 0.0


class Journal:
    """Retient ce qui a été dit, pour compter les répétitions."""

    def __init__(self):
        self.lignes = []

    def _note(self, m, *a):
        self.lignes.append(m % a if a else m)

    warning = info = debug = error = _note


# ============================================================================
print("— 1. l'index n'est pas stable, le nom l'est —")
pilote = PiloteFactice([INTERNE, CASQUE])
poser(pilote)
egal("le casque est en seconde position", per.index(CASQUE, per.SORTIE), 1)
pilote.debrancher(INTERNE)
pilote._initialize()
egal("l'interne débranché, le casque passe premier",
     per.index(CASQUE, per.SORTIE), 0)
cas("… donc un index retenu au démarrage désignerait le mauvais appareil",
    per.index(CASQUE, per.SORTIE) != 1)

print()
print("— 2. sans réinitialisation, le débranchement est INVISIBLE —")
pilote = PiloteFactice([INTERNE, CASQUE])
poser(pilote)
pilote.debrancher(CASQUE)
cas("le casque est parti, la bibliothèque l'ignore encore",
    per.present(CASQUE, per.SORTIE))
egal("… et personne n'a réinitialisé", pilote.reinits, 0)

print()
print("— 3. la reprise le détecte, et le dit UNE fois —")
pilote = PiloteFactice([INTERNE, CASQUE])
poser(pilote)
pilote.debrancher(CASQUE)
journal = Journal()
reprise = per.Reprise(CASQUE, per.SORTIE, journal=journal)
egal("premier échec : introuvable",
     reprise.echec(RuntimeError("Invalid device")), False)
egal("… la bibliothèque a bien été réinitialisée", pilote.reinits, 1)
dit = len(journal.lignes)
cas("… et la disparition est annoncée",
    any("introuvable" in l for l in journal.lignes), detail=str(journal.lignes))
for _ in range(20):
    reprise.echec(RuntimeError("Invalid device"))
egal("vingt phrases de plus : pas une ligne de journal en plus",
     len(journal.lignes), dit)
egal("… ni une réinitialisation de plus (délai de garde)", pilote.reinits, 1)

print()
print("— 4. le casque revient : on le retrouve, et on le dit —")
pilote.rebrancher(CASQUE, position=0)
per._derniere_reprise = 0.0                 # on simule le délai écoulé
egal("l'échec suivant RETROUVE l'appareil",
     reprise.echec(RuntimeError("Invalid device")), True)
cas("… et l'annonce le dit clairement",
    any("retrouvé" in l for l in journal.lignes),
    detail=str(journal.lignes[-2:]))
egal("… à un index qui a changé", per.index(CASQUE, per.SORTIE), 0)
egal("les échecs sont remis à zéro", reprise.echecs, 0)

print()
print("— 5. un refus de FORMAT n'est pas une disparition —")
pilote = PiloteFactice([INTERNE, CASQUE])
poser(pilote)
journal = Journal()
reprise = per.Reprise(CASQUE, per.SORTIE, journal=journal)
egal("l'appareil est là : rien à retrouver",
     reprise.echec(RuntimeError("Invalid sample rate")), False)
cas("… on ne prétend pas l'avoir retrouvé",
    not any("retrouvé" in l for l in journal.lignes))

print()
print("— 6. « celui du système » est toujours présent —")
cas("le réglage vide ne déclenche aucune recherche", per.present(""))
cas("… un nom inconnu, si",
    not per.present("Casque qui nexiste pas", per.SORTIE))

print()
print("— 7. le lecteur reprend le flux sur le NOUVEL index —")
from core.voix.lecteur import Lecteur


class Flux:
    def __init__(self, device):
        self.device = device


class PiloteFlux(PiloteFactice):
    """Le pilote refuse d'ouvrir tout appareil qui n'est plus branché."""

    def __init__(self, branches):
        super().__init__(branches)
        self.ouvertures = []

    def OutputStream(self, *, device=None, **kw):
        self.ouvertures.append(device)
        if device is None:
            return Flux(None)
        nom = self._vus[device] if 0 <= device < len(self._vus) else ""
        if nom not in self.branches:
            raise RuntimeError("Error opening OutputStream: Invalid device "
                               "[PaErrorCode -9996]")
        return Flux(device)


pilote = PiloteFlux([INTERNE, CASQUE])
poser(pilote)
journal = Journal()
lecteur = Lecteur(peripherique=lambda: per.index(CASQUE, per.SORTIE),
                  journal=journal)
flux = lecteur._ouvrir(pilote, None, None)
egal("tout va bien : le flux s'ouvre sur le casque", flux.device, 1)

pilote.debrancher(CASQUE)
flux = lecteur._ouvrir(pilote, None, None)
egal("casque éteint : on retombe sur la sortie du système", flux.device, None)
cas("… et on l'a dit", any("introuvable" in l for l in journal.lignes),
    detail=str(journal.lignes))

pilote.rebrancher(CASQUE, position=0)
per._derniere_reprise = 0.0
flux = lecteur._ouvrir(pilote, None, None)
egal("casque rallumé : le flux revient DESSUS, à son nouvel index",
     flux.device, 0)

# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Un casque qui s'éteint ne coûte plus la séance : on le détecte, on "
      "réinitialise, on le retrouve à son nouvel index — et on ne le dit "
      "qu'une fois.")
