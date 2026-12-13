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
"""Les bulles — présenter une question SANS bloquer. § 3.5, § 4.1.

> Le fil d'interface ne bloque jamais sur une réponse humaine.

Une boîte de dialogue modale ferait exactement l'inverse : `wait_window()`
arrête la boucle qui devait afficher la bulle suivante, pomper la file et
laisser le ⏹ agir. D'où cette forme — une fenêtre sans bordure posée en bas à
droite, qui s'affiche et rend la main. La réponse arrive plus tard, quand
l'utilisateur clique.

Trois choses que la bulle doit montrer, et qui viennent toutes de la question :

  • **l'APERÇU.** C'est la condition de validité de l'autorisation (§ 2.3) :
    approuver ce qu'on ne comprend pas n'est pas approuver, et une trame JSON
    brute n'apprend rien ;
  • **QUI demande.** « le corps » ou « poste » — sans quoi un mod bavard passe
    pour une application bavarde, et l'on cherche le réglage au mauvais endroit
    (§ 3.5) ;
  • **l'entête « 1 sur 6 »** quand plusieurs attendent, sinon on répond aux
    dernières sans les lire (§ 10).

Et une règle qui gouverne le décompte : **le silence ne vaut accord que si la
question porte un défaut**, et seul un embarquement en a un (§ 4.5). Une
question d'autorisation sans réponse rend `None` — ni accord, ni refus.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core.porte.questions import (ANNONCE, AUTORISATION, EMBARQUEMENT,
                                  Question)
from core.ui import theme as th
from core.voix import arbitrage as av

logger = logging.getLogger("core.ui.bulles")

LARGEUR = 380
MARGE = 16
ECART = 8

# LE SIGNE D'UNE RÉPONSE, par sa CLASSE — celle que l'arbitre vocal connaît
# déjà (`core/voix/arbitrage.py`) : un seul vocabulaire pour l'œil et pour
# l'oreille. Quelques libellés ont leur propre signe, plus parlant que celui
# de leur classe.
ICONES_CLASSES = {av.OUI: "✓", av.NON: "✗", av.MASQUE: "🖍",
                  av.TOUJOURS: "🔓", av.TOUJOURS_MASQUE: "🔓🖍"}
ICONES_LIBELLES = {"Déposer": "📥", "J'ai vu": "👁", "J'ai noté": "✓",
                   "Repartir": "🔄", "Ranger au coffre": "🔐",
                   "Créer le coffre": "🔐"}
# Ce qu'un bouton occupe, à peu près, en pixels : la police ne se mesure pas
# avant l'affichage, et une estimation par lettre suffit à décider d'une
# rangée de plus.
_PX_PAR_SIGNE = 8
_PX_MARGE_BOUTON = 22


def etiqueter(option: str) -> str:
    """« ✓ Oui », « ✗ Non », « 🖍 Confidentialiser » — le signe, puis le mot.
    Le mot reste la RÉPONSE : c'est lui qui repart à la file, pas l'étiquette."""
    icone = (ICONES_LIBELLES.get(option)
             or ICONES_CLASSES.get(av.CLASSE_DU_LIBELLE.get(option, ""), ""))
    return f"{icone} {option}" if icone else option


def _largeur_bouton(libelle: str) -> int:
    return len(libelle) * _PX_PAR_SIGNE + _PX_MARGE_BOUTON


class Bulle(tk.Toplevel):
    """Une question à l'écran. Non modale, et elle se sait mortelle."""

    def __init__(self, maitre, question: Question, repondre: Callable,
                 entete: str = "", *, sur_fermeture: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        super().__init__(maitre)
        self.question = question
        self._repondre = repondre
        self._sur_fermeture = sur_fermeture
        self.journal = journal or logger
        self._reste = question.delai
        self._fini = False
        self._apres = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=th.BORDURE)
        cadre = ttk.Frame(self, padding=12)
        cadre.pack(fill="both", expand=True, padx=1, pady=1)

        haut = ttk.Frame(cadre)
        haut.pack(fill="x")
        qui = "le corps" if question.module in ("core", "") else question.module
        # 🔒 DIT « ON TE DEMANDE QUELQUE CHOSE ». Une annonce ne demande rien :
        # le cadenas y ferait chercher une décision à prendre, et l'on
        # regarderait les boutons au lieu de lire le nombre.
        marque = "📣" if question.genre == ANNONCE else "🔒"
        ttk.Label(haut, text=f"{marque} {qui}",
                  style="Faible.TLabel").pack(side="left")
        if entete:
            ttk.Label(haut, text=entete, style="Faible.TLabel").pack(side="right")

        ttk.Label(cadre, text=question.titre, style="Titre.TLabel",
                  wraplength=LARGEUR - 30).pack(anchor="w", pady=(4, 2))
        if question.message:
            ttk.Label(cadre, text=question.message, wraplength=LARGEUR - 30,
                      style="Faible.TLabel").pack(anchor="w")
        if question.apercu:
            # L'aperçu est ce que l'utilisateur VA LIRE. Il est encadré pour
            # qu'on ne le confonde pas avec la question elle-même.
            boite = th.zone_texte(
                cadre, height=min(6, question.apercu.count("\n") + 2),
                width=44, background=th.BG)
            boite.insert("1.0", question.apercu)
            boite.configure(state="disabled")
            boite.pack(fill="x", pady=6)

        self._minuteur = ttk.Label(cadre, text="", style="Faible.TLabel")
        self._minuteur.pack(anchor="w")

        boutons = ttk.Frame(cadre)
        boutons.pack(fill="x", pady=(6, 0))
        # UNE RANGÉE DE PLUS QUAND ÇA NE TIENT PAS, ET UN SIGNE DEVANT. Cinq
        # réponses — Oui, Non, Oui masqué, Toujours, Toujours masqué —
        # débordaient la bulle et les dernières n'étaient plus cliquables
        # (rapporté en séance). Les boutons COULENT donc sur plusieurs
        # rangées, et chaque réponse porte le signe de sa classe — ✓ accord,
        # ✗ refus, 🖍 feutre, 🔓 blanc-seing — lisible avant le mot, et du
        # même vocabulaire que l'arbitre vocal.
        rangee = None
        occupe = 0
        disponible = LARGEUR - 30
        for option in (question.options or ["OK"]):
            libelle = etiqueter(option)
            besoin = _largeur_bouton(libelle)
            if rangee is None or occupe + besoin > disponible:
                rangee = ttk.Frame(boutons)
                rangee.pack(fill="x", pady=(0, 2))
                occupe = 0
            ttk.Button(rangee, text=libelle,
                       width=max(4, len(libelle) + 1),
                       command=lambda o=option: self.choisir(o)
                       ).pack(side="left", padx=2)
            occupe += besoin

        self.update_idletasks()
        self._placer()
        if self._reste:
            self._egrener()

    # ------------------------------------------------------------------
    def choisir(self, option: Optional[str]) -> None:
        if self._fini:
            return
        self._fini = True
        try:
            self._repondre(option)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("❓ réponse non transmise : %s", e)
        self.fermer()

    def expirer(self) -> None:
        """Le délai est passé. **Le défaut, ou rien — jamais un accord.**

        Un embarquement en mode « proposer » porte un défaut PROTECTEUR et le
        silence le retient (§ 4.5). Une autorisation n'en a pas : elle rend
        `None`, qui n'est ni un accord ni un refus (invariant 9).
        """
        if self._fini:
            return
        self.choisir(self.question.defaut
                     if self.question.genre == EMBARQUEMENT else None)

    def fermer(self) -> None:
        if self._apres is not None:
            try:
                self.after_cancel(self._apres)
            except Exception:                                 # noqa: BLE001
                pass
            self._apres = None
        if not self._fini:
            # Fermée sans réponse : c'est un renoncement, pas un refus.
            self._fini = True
            try:
                self._repondre(None)
            except Exception:                                 # noqa: BLE001
                pass
        if self._sur_fermeture is not None:
            try:
                self._sur_fermeture(self)
            except Exception:                                 # noqa: BLE001
                pass
        try:
            self.destroy()
        except Exception:                                     # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _egrener(self) -> None:
        if self._fini:
            return
        if self._reste is not None and self._reste <= 0:
            self.expirer()
            return
        if self._reste is not None:
            # ON DIT L'EFFET, PAS LA COMPTABILITÉ INTERNE.
            #
            # Le décompte annonçait « sans réponse, rien ne se passe ». C'est
            # faux, et c'est le genre de faux qui coûte cher : sans réponse, la
            # demande est REFUSÉE et le modèle en est informé. Relevé en
            # séance — l'utilisateur accorde une autorisation, laisse expirer
            # la validation qui suit, et voit Copilot lui répondre que sa
            # capture a été refusée. Il a cru que ne rien faire ne faisait
            # rien.
            #
            # Le vocabulaire interne dit « ni accord, ni refus imputé à
            # l'utilisateur » (invariant 9) — et c'est juste, du point de vue
            # de ce qu'on lui reproche. Mais l'écran doit décrire ce qui va
            # ARRIVER, pas la façon dont on le comptabilise.
            quoi = ("sans réponse, on retient « %s »" % self.question.defaut
                    if self.question.genre == EMBARQUEMENT
                    and self.question.defaut
                    else "sans réponse, ce sera refusé")
            self._minuteur.configure(text=f"{int(self._reste)} s — {quoi}")
            self._reste -= 1
        self._apres = self.after(1000, self._egrener)

    def _placer(self, rang: int = 0) -> None:
        h = self.winfo_reqheight()
        ecran_l = self.winfo_screenwidth()
        ecran_h = self.winfo_screenheight()
        x = ecran_l - LARGEUR - MARGE
        y = ecran_h - h - MARGE - rang * (h + ECART)
        self.geometry(f"{LARGEUR}x{h}+{max(0, x)}+{max(0, y)}")


class Zone:
    """La zone de notification : les bulles s'y empilent, une par question.

    Elle sert de PRÉSENTATEUR à la pompe (`core/ui/pompe.py`) : elle affiche et
    rend la main immédiatement.
    """

    def __init__(self, maitre, file=None,
                 journal: Optional[logging.Logger] = None):
        self.maitre = maitre
        self.file = file
        self.journal = journal or logger
        self.bulles: list[Bulle] = []

    def presenter(self, question: Question, repondre: Callable) -> None:
        """Le contrat de la pompe. **Ne bloque pas.**"""
        entete = ""
        if self.file is not None:
            try:
                entete = self.file.entete()
            except Exception:                                 # noqa: BLE001
                entete = ""
        b = Bulle(self.maitre, question, repondre, entete,
                  sur_fermeture=self._retirer, journal=self.journal)
        self.bulles.append(b)
        self._ranger()

    def retirer(self, cle: str) -> int:
        """Ferme les bulles qui portent cette clé. Rend combien. **Fil Tk.**

        C'est ce qui manquait pour qu'une annonce cesse d'être vraie. Le nombre
        de la double authentification vaut une minute ; une fois la connexion
        approuvée, la bulle réclamait encore un geste déjà fait, jusqu'à son
        échéance. Un message qui reste après avoir cessé d'être vrai apprend à
        ne plus lire les messages.

        On ferme par CLÉ et non par identifiant : celui qui annonce choisit sa
        clé au moment d'annoncer, alors que l'identifiant lui est attribué
        ensuite — il ne pourrait pas le citer pour retirer.
        """
        if not cle:
            return 0
        vises = [b for b in self.bulles
                 if getattr(b.question, "cle", "") == cle]
        for b in vises:
            b.fermer()
        return len(vises)

    def interrompre(self) -> int:
        """Ferme tout — le ⏹ et le barge-in résolvent les pendantes (§ 3.5).

        La file résout déjà les attentes ; ici on retire ce qui reste à
        l'écran, sinon des bulles mortes survivraient à leur question.
        """
        n = len(self.bulles)
        for b in list(self.bulles):
            b.fermer()
        self.bulles.clear()
        return n

    def _retirer(self, bulle: Bulle) -> None:
        if bulle in self.bulles:
            self.bulles.remove(bulle)
        self._ranger()

    def _ranger(self) -> None:
        for rang, b in enumerate(self.bulles):
            try:
                b._placer(rang)
            except Exception:                                 # noqa: BLE001
                pass


__all__ = ["Zone", "Bulle", "LARGEUR"]
