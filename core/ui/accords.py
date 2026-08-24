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
"""Reprendre un « toujours autoriser ». § 3.5.

Dans une même session, on accorde un blanc-seing pour enchaîner vingt
manipulations sans être interrompu — puis la séquence est finie, et l'on veut
revenir à la question systématique. Sans cet écran, il fallait redémarrer
l'application, ce qui coûte la session entière : la conversation, le contexte,
les mods chargés. Personne ne le fait, donc le blanc-seing reste ouvert.

**Le compte affiché EST la notification.** Même doctrine que la file
d'embarquement : permanente, non modale, et à portée de clic. Un accord qui ne
se voit pas est un accord qu'on oublie ouvert, et c'est le chiffre à côté du 🔓
qui fait qu'on y revient. Il disparaît quand il n'y a plus rien : un indicateur
qui affiche « 0 » occupe la place sans rien apprendre.

Trois gestes, du plus fin au plus large :

    Retirer         cet accord-là. Les autres restent — on n'a pas envie de
                    tout reprendre parce qu'on a changé d'avis sur un outil.
    Tout retirer    la question redevient systématique pour tout.
    ⏹ / arrêt       la mémoire ne survit pas à la session, de toute façon.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core.ui import theme as th

logger = logging.getLogger("core.ui.accords")


def compte(memoire) -> str:
    """Ce qu'affiche l'indicateur. Vide quand il n'y a rien."""
    n = len(memoire)
    if not n:
        return ""
    return f"🔓 {n} « toujours »"


class FenetreAccords(tk.Toplevel):
    """La liste des blancs-seings en cours, et de quoi les reprendre."""

    def __init__(self, master, memoire, apres: Optional[Callable] = None):
        super().__init__(master)
        self.title("Ce que tu as accordé pour cette session")
        self.configure(bg=th.BG)
        self.transient(master)
        self.geometry("560x300")
        self.memoire = memoire
        self._apres = apres

        ttk.Label(self,
                  text="Ces outils s'exécutent sans te demander. Retire ce qui "
                       "n'a plus lieu d'être : la question redeviendra "
                       "systématique tout de suite, sans redémarrer.",
                  style="Faible.TLabel", wraplength=520,
                  justify="left").pack(anchor="w", padx=12, pady=(12, 8))

        self.liste = tk.Listbox(self, bg=th.BG_ALT, fg=th.FG,
                                selectbackground=th.ACCENT, activestyle="none",
                                highlightthickness=0, borderwidth=0,
                                selectmode="extended")
        self.liste.pack(fill="both", expand=True, padx=12)
        self.liste.bind("<Double-1>", lambda _e: self._retirer())

        barre = ttk.Frame(self, padding=12)
        barre.pack(fill="x")
        ttk.Button(barre, text="Fermer", command=self.destroy).pack(side="right")
        ttk.Button(barre, text="Retirer",
                   command=self._retirer).pack(side="right", padx=(0, 6))
        self.btn_tout = ttk.Button(barre, text="Tout retirer",
                                   command=self._tout_retirer)
        self.btn_tout.pack(side="left")

        self._peupler()

    # ------------------------------------------------------------------
    def _peupler(self) -> None:
        self._accords = self.memoire.accords()
        self.liste.delete(0, "end")
        for a in self._accords:
            # Le nombre d'emplois est le vrai argument. « Accordé une fois,
            # employé trente-sept fois » se lit d'un coup d'œil, et c'est cette
            # ligne-là qui fait cliquer sur « Retirer ».
            emploi = (f"employé {a.usages} fois" if a.usages > 1
                      else "employé une fois" if a.usages == 1
                      else "pas encore employé")
            self.liste.insert("end", f"{a.libelle}   —   {emploi}")
        if not self._accords:
            self.liste.insert("end", "  (plus aucun blanc-seing en cours)")
            self.btn_tout.state(["disabled"])

    def _retirer(self) -> None:
        choisis = [self._accords[i] for i in self.liste.curselection()
                   if i < len(self._accords)]
        for a in choisis:
            self.memoire.oublier(a.cle)
        self._fini(len(choisis))

    def _tout_retirer(self) -> None:
        self._fini(self.memoire.oublier_tout("retiré par l'utilisateur"))

    def _fini(self, n: int) -> None:
        if not n:
            return
        self._peupler()
        if self._apres:
            self._apres(n)
        if not len(self.memoire):
            # Plus rien à montrer : la fenêtre n'a plus d'objet. La laisser
            # ouverte sur une liste vide ferait chercher ce qu'on vient de
            # retirer.
            self.destroy()


__all__ = ["FenetreAccords", "compte"]
