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
"""La CONFIRMATION de fichier — § 5.1, § 5.2.

On ne peut pas caviarder ce qu'on n'a pas su lire. Pour le genre `fichier`, la
confirmation n'est donc pas un outil parmi d'autres : **c'est la seule
protection**, et c'est précisément pourquoi elle est exigée et ne se désactive
pas.

Ne reste `fichier` que ce dont le corps n'a pas su extraire le texte (§ 5.1) —
un exécutable, une archive, un format propriétaire. Autrement dit : ce qui va
partir est exactement ce dont personne, ici, ne sait ce qu'il contient.

La fenêtre dit donc ce peu qu'on sait — le nom, le poids, l'extension, l'endroit
d'où il vient — et rien d'autre. Elle ne prétend pas montrer un aperçu : un
aperçu partiel d'un binaire ferait croire qu'on a regardé.

**Deux sorties, et le renoncement est le défaut.** Échap et la croix
renoncent ; le bouton d'envoi nomme le fichier plutôt que de dire « OK », pour
qu'aucun clic ne soit distrait.
"""

from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable, Optional

from core.ui import theme as th

logger = logging.getLogger("core.ui.fichier")

# Des extensions qui ne se lisent pas : elles S'EXÉCUTENT, ou elles emportent
# ce qu'on ne voit pas. Les nommer ne bloque rien — la décision reste à
# l'utilisateur — mais un envoi distrait ne doit pas être aussi facile qu'un
# envoi choisi.
EXECUTABLES = frozenset({
    ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs",
    ".js", ".jse", ".wsf", ".hta", ".reg", ".lnk", ".dll", ".sys", ".jar",
})
CONTENANTS = frozenset({".zip", ".7z", ".rar", ".tar", ".gz", ".cab", ".iso"})


def poids_lisible(octets: int) -> str:
    if octets <= 0:
        return "taille inconnue"
    for unite, seuil in (("Go", 1 << 30), ("Mo", 1 << 20), ("Ko", 1 << 10)):
        if octets >= seuil:
            return f"{octets / seuil:.1f} {unite}"
    return f"{octets} octets"


def avertissement(nom: str) -> str:
    """Ce qu'il faut savoir avant d'envoyer CE fichier-là. Vide s'il n'y a
    rien à dire — un avertissement systématique ne s'avertit plus."""
    suffixe = Path(str(nom or "")).suffix.lower()
    if suffixe in EXECUTABLES:
        return ("⚠ « " + suffixe + " » est un format qui S'EXÉCUTE. Ce n'est "
                "pas un document : ce que tu envoies peut agir sur la machine "
                "qui le reçoit.")
    if suffixe in CONTENANTS:
        return ("⚠ « " + suffixe + " » est une archive : elle emporte des "
                "fichiers que personne n'a regardés ici, y compris toi.")
    return ""


class FenetreFichier(tk.Toplevel):
    """« Ce fichier part-il ? » — et rien d'autre à décider."""

    def __init__(self, master, contenu, nom: str = "", consigne: str = "",
                 repondre: Optional[Callable] = None):
        super().__init__(master)
        self.title("Confidentialité — confirmer l'envoi d'un fichier")
        self.configure(bg=th.BG)
        self.transient(master)
        self.geometry("560x280")
        self._contenu = contenu
        self._repondre = repondre or (lambda _v: None)
        self._repondu = False

        octets = len(contenu) if isinstance(contenu, (bytes, bytearray)) else 0
        chemin = "" if isinstance(contenu, (bytes, bytearray)) else str(contenu)
        if not octets and chemin:
            try:
                octets = Path(chemin).stat().st_size
            except OSError:
                octets = 0
        nom = nom or (Path(chemin).name if chemin else "fichier")

        ttk.Label(self,
                  text="Personne n'a pu lire ce fichier, donc personne n'a pu "
                       "le caviarder. C'est toi qui décides s'il sort du "
                       "poste.",
                  style="Faible.TLabel", wraplength=520,
                  justify="left").pack(anchor="w", padx=14, pady=(14, 10))

        cadre = ttk.Frame(self, padding=(14, 0))
        cadre.pack(fill="x")
        for etiquette, valeur in (("Nom", nom),
                                  ("Poids", poids_lisible(octets)),
                                  ("Provenance", chemin or "en mémoire")):
            if not valeur:
                continue
            ligne = ttk.Frame(cadre)
            ligne.pack(fill="x", pady=1)
            ttk.Label(ligne, text=etiquette, width=12, anchor="w",
                      style="Faible.TLabel").pack(side="left")
            ttk.Label(ligne, text=valeur, wraplength=400,
                      justify="left").pack(side="left")

        avis = avertissement(nom)
        if avis:
            ttk.Label(self, text=avis, wraplength=520, justify="left",
                      padding=(14, 10, 14, 0)).pack(anchor="w")

        if consigne:
            ttk.Label(self, text=consigne, style="Faible.TLabel",
                      wraplength=520, justify="left",
                      padding=(14, 8, 14, 0)).pack(anchor="w")

        barre = ttk.Frame(self, padding=14)
        barre.pack(fill="x", side="bottom")
        ttk.Button(barre, text="✗ Ne rien envoyer",
                   command=self._renoncer).pack(side="left")
        # Le bouton NOMME le fichier : « OK » se clique sans lire.
        court = nom if len(nom) <= 32 else nom[:29] + "…"
        ttk.Button(barre, text=f"✓ Envoyer « {court} »",
                   command=self._valider).pack(side="right")

        self.bind("<Escape>", lambda _e: self._renoncer())
        self.protocol("WM_DELETE_WINDOW", self._renoncer)

    def _valider(self) -> None:
        # On rend le contenu TEL QUEL : confirmer n'est pas modifier. Le sas
        # verra que rien n'a changé et ne dira pas « caviardé » d'un fichier
        # qu'on a seulement regardé passer.
        self._terminer(self._contenu)

    def _renoncer(self) -> None:
        self._terminer(None)

    def _terminer(self, valeur) -> None:
        if self._repondu:
            return
        self._repondu = True
        try:
            self._repondre(valeur)
        finally:
            self.destroy()


def presenter(master, requete, config=None):
    """Ouvre la confirmation pour une requête de `FileOutils`."""
    return FenetreFichier(master, requete.contenu, nom=requete.apercu,
                          consigne=requete.motif, repondre=requete.repondre)


__all__ = ["FenetreFichier", "presenter", "poids_lisible", "avertissement",
           "EXECUTABLES", "CONTENANTS"]
