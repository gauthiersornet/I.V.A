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
"""La fenêtre de retouche d'image — recadrer, caviarder, annoter. § 5.2.

Un seul outil, et c'est tout son propos. La version archivée en avait deux qui
ne se parlaient pas — une surcouche de sélection qui savait rogner, et un
éditeur qui savait masquer et n'avait aucun appelant. On pouvait donc rogner OU
masquer, jamais les deux, et le geste le plus courant — « je n'envoie que cette
zone, et j'y masque le nom du patient » — n'existait nulle part.

**Elle travaille sur une image DÉJÀ PRISE, en RAM.** Rien n'est relu ni
réécrit sur le disque, et la fenêtre ne peut pas se photographier elle-même :
rien ne bouge pendant qu'on choisit.

**Elle n'attend jamais le fil d'interface.** C'est le fil de travail qui
attend, dans `core/ui/requetes.py`. Le libellé d'annotation se saisit dans la
barre plutôt que dans une boîte de dialogue : une `simpledialog` imbriquerait
une boucle d'événements dans celle qui devait afficher la fenêtre suivante — et
il est de toute façon plus rapide d'écrire le libellé puis de tracer.

**Deux sorties.** ✓ Envoyer, ✗ Ne rien envoyer. Échap et la croix RENONCENT :
sur une fenêtre de confidentialité, la touche de sortie ne peut pas être celle
qui envoie.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core.sas.outils import image as im
from core.ui import theme as th

logger = logging.getLogger("core.ui.image")

MAX_L, MAX_H = 1100, 680           # affichage ; la pleine résolution est gardée


class FenetreImage(tk.Toplevel):
    """Retoucher avant d'envoyer."""

    def __init__(self, master, octets: bytes, consigne: str = "",
                 repondre: Optional[Callable] = None):
        super().__init__(master)
        self.title("Confidentialité — recadrer, caviarder, annoter")
        self.configure(bg=th.BG)
        self.transient(master)
        self._repondre = repondre or (lambda _v: None)
        self._repondu = False
        self._historique: list = []
        self._touche = False
        self._depart = None
        self._rect_id = None
        self._img_id = None

        self.img = im.ouvrir(octets)

        barre = ttk.Frame(self, padding=6)
        barre.pack(fill="x")
        self.mode = tk.StringVar(value=im.CAVIARDER)
        for outil in im.OUTILS:
            ttk.Radiobutton(barre, text=im.LIBELLES[outil], value=outil,
                            variable=self.mode, command=self._dire_consigne
                            ).pack(side="left", padx=(0, 8))
        self.libelle_var = tk.StringVar(value="")
        self.champ_libelle = ttk.Entry(barre, textvariable=self.libelle_var,
                                       width=18)
        self.champ_libelle.pack(side="left", padx=(8, 0))
        self.btn_undo = ttk.Button(barre, text="↶ Annuler (Ctrl+Z)",
                                   command=self._annuler, state="disabled")
        self.btn_undo.pack(side="left", padx=12)

        self.consigne_fixe = consigne
        self.aide = ttk.Label(self, text="", style="Faible.TLabel",
                              wraplength=MAX_L, justify="left",
                              padding=(8, 0, 8, 4))
        self.aide.pack(fill="x")

        # ------------------------------------------------------------------
        # LES SORTIES SE RÉSERVENT AVANT LA TOILE — § 2.3
        # ------------------------------------------------------------------
        # `pack` empile dans l'ordre des appels, et quand la fenêtre demande
        # plus de hauteur que l'écran n'en offre, ce sont les DERNIERS empilés
        # qui sont rognés. La toile venait avant : une image un peu haute, ou
        # une mise à l'échelle Windows à 125 %, et les deux boutons passaient
        # sous le bord de l'écran.
        #
        # C'est la pire forme de ce défaut. La fenêtre affiche une donnée qu'on
        # s'apprête à envoyer, et le seul geste qui reste possible est la croix
        # — c'est-à-dire renoncer. On ne peut plus ni valider ni refuser
        # explicitement : l'écran demande une décision qu'il rend
        # inatteignable.
        #
        # `side="bottom"` posé AVANT réserve la place : la toile prend ce qui
        # reste, et les sorties existent quoi qu'il arrive.
        bas = ttk.Frame(self, padding=(6, 0, 6, 8))
        bas.pack(side="bottom", fill="x")
        ttk.Button(bas, text="✗ Ne rien envoyer",
                   command=self._renoncer).pack(side="left")
        self.btn_ok = ttk.Button(bas, text="✓ Envoyer", command=self._valider)
        self.btn_ok.pack(side="right")

        self.toile = tk.Canvas(self, cursor="crosshair", highlightthickness=0,
                               bg=th.BG)
        self.toile.pack(padx=6, pady=(0, 6))

        self._redessiner()
        self.toile.bind("<ButtonPress-1>", self._presser)
        self.toile.bind("<B1-Motion>", self._glisser)
        self.toile.bind("<ButtonRelease-1>", self._relacher)
        self.bind("<Control-z>", lambda _e: self._annuler())
        # ÉCHAP NE VALIDE PAS. Sur une fenêtre de confidentialité, la touche de
        # sortie doit renoncer — l'inverse ferait partir l'image à celui qui
        # voulait justement l'arrêter.
        self.bind("<Escape>", lambda _e: self._renoncer())
        self.protocol("WM_DELETE_WINDOW", self._renoncer)
        self._dire_consigne()

    # -- l'affichage ---------------------------------------------------------
    def _dire_consigne(self) -> None:
        bouts = [self.consigne_fixe, im.AIDES.get(self.mode.get(), "")]
        self.aide.configure(text="  ".join(b for b in bouts if b))
        etat = "normal" if self.mode.get() == im.ANNOTER else "disabled"
        try:
            self.champ_libelle.configure(state=etat)
        except tk.TclError:
            pass
        self._dire_bouton()

    def _dire_bouton(self) -> None:
        """Le bouton NOMME ce qu'on s'apprête à faire.

        On ne bloque pas l'envoi d'une image intacte : exiger un geste
        entraînerait à tracer un rectangle vide pour passer, ce qui est pire
        qu'un envoi assumé. Mais le bouton le dit, pour qu'aucun clic ne soit
        distrait.
        """
        try:
            self.btn_ok.configure(text="✓ Envoyer" if self._touche
                                  else "✓ Envoyer sans rien masquer")
        except tk.TclError:
            pass

    def _bornes_affichage(self) -> tuple[int, int]:
        """Ce que l'écran offre VRAIMENT, pas ce qu'on a supposé qu'il offrait.

        `MAX_H = 680` a été posé pour un écran 1080p sans mise à l'échelle. Sur
        un portable réglé à 125 % ou 150 %, ces 680 pixels logiques en valent
        850 ou 1020 de réels, et la fenêtre — barre, aide, toile, sorties —
        dépasse le bord bas. On lit alors la hauteur DÉCLARÉE par Tk, qui est
        déjà en pixels logiques, plutôt que d'en supposer une.

        La réserve couvre la barre du haut, la ligne d'aide, les deux boutons
        et la barre des tâches. Un plancher garde la fenêtre utilisable sur un
        très petit écran : mieux vaut une image réduite qu'une fenêtre dont on
        ne voit rien.
        """
        try:
            dispo = int(self.winfo_screenheight()) - 300
        except Exception:                                     # noqa: BLE001
            dispo = MAX_H
        return MAX_L, max(360, min(MAX_H, dispo))

    def _redessiner(self) -> None:
        from PIL import ImageTk
        max_l, max_h = self._bornes_affichage()
        self._echelle = im.echelle_de(self.img.width, self.img.height,
                                      max_l, max_h)
        l = max(1, int(self.img.width * self._echelle))
        h = max(1, int(self.img.height * self._echelle))
        # La référence est gardée sur l'instance : Tk ne retient pas les
        # images, et une `PhotoImage` locale serait ramassée aussitôt — la
        # toile afficherait alors du vide, sans erreur.
        self._tk = ImageTk.PhotoImage(self.img.resize((l, h)))
        self.toile.config(width=l, height=h)
        if self._img_id is None:
            self._img_id = self.toile.create_image(0, 0, anchor="nw",
                                                   image=self._tk)
        else:
            self.toile.itemconfig(self._img_id, image=self._tk)

    # -- l'annulation --------------------------------------------------------
    def _empiler(self) -> None:
        self._historique.append(self.img.copy())
        if len(self._historique) > im.UNDO_MAX:
            self._historique.pop(0)
        self.btn_undo.config(state="normal")

    def _annuler(self) -> None:
        if not self._historique:
            return
        self.img = self._historique.pop()
        if not self._historique:
            self.btn_undo.config(state="disabled")
            # Revenu à l'origine : le bouton doit redire « sans rien masquer ».
            # Le contraire laisserait croire qu'une protection tient alors
            # qu'on vient d'annuler la seule qui était posée.
            self._touche = False
        self._redessiner()
        self._dire_consigne()

    # -- le tracé ------------------------------------------------------------
    def _presser(self, e) -> None:
        self._depart = (e.x, e.y)
        couleur = "#00c8ff" if self.mode.get() == im.RECADRER else "red"
        self._rect_id = self.toile.create_rectangle(e.x, e.y, e.x, e.y,
                                                    outline=couleur, width=2)

    def _glisser(self, e) -> None:
        if self._rect_id and self._depart:
            self.toile.coords(self._rect_id, self._depart[0], self._depart[1],
                              e.x, e.y)

    def _relacher(self, e) -> None:
        if not self._depart:
            return
        (x0, y0), self._depart = self._depart, None
        if self._rect_id:
            self.toile.delete(self._rect_id)
            self._rect_id = None
        boite = im.boite_pleine(x0, y0, e.x, e.y, echelle=self._echelle,
                                largeur=self.img.width,
                                hauteur=self.img.height)
        if boite is None:
            return                       # un clic, pas un tracé
        self._empiler()
        self.img = im.appliquer(self.img, self.mode.get(), boite,
                                self.libelle_var.get())
        self._touche = True
        self._redessiner()
        self._dire_consigne()

    # -- les sorties ---------------------------------------------------------
    def _valider(self) -> None:
        try:
            octets = im.encoder(self.img)
        except Exception as e:                                # noqa: BLE001
            # On ne peut pas rendre l'ORIGINAL faute d'avoir su encoder la
            # version retouchée : ce serait envoyer ce qu'on venait de masquer.
            logger.warning("🖼 encodage impossible : %s — rien ne part", e)
            self._terminer(None)
            return
        self._terminer(octets)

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
    """Ouvre la retouche pour une requête de `FileOutils`. **Fil d'interface.**"""
    return FenetreImage(master, requete.contenu, consigne=requete.motif,
                        repondre=requete.repondre)


__all__ = ["FenetreImage", "presenter", "MAX_L", "MAX_H"]
