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
"""La saisie d'un SECRET — § 11.3.

Demandé à l'usage, gardé le temps de l'appel, **jamais écrit**. Ni dans la
configuration, ni dans un cache, ni dans le journal. C'est la seule façon
d'offrir une authentification par clé ou par mot de passe sans que le fichier
de réglages devienne l'endroit d'où l'on vole les identifiants d'un poste.

La fenêtre est délibérément pauvre : un libellé, un champ masqué, deux issues.
Pas de case « se souvenir » — elle ne pourrait tenir sa promesse qu'en écrivant
quelque part, et c'est exactement ce que le § 11.3 refuse. Pas d'aperçu non
plus : montrer ce qu'on tape annulerait le masque.

**Le renoncement est le défaut.** Échap, la croix et le bouton de gauche
rendent `None`, qui veut dire « l'utilisateur n'a pas donné », jamais « la
chaîne vide ». Un appelant qui recevrait `""` croirait tenir un secret.

Le `motif` est ce qui justifie la demande, et il est AFFICHÉ. Un champ qui
réclame un mot de passe sans dire à quoi il sert est indistinguable d'un piège
— y compris quand c'est notre propre code qui le pose.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core.ui import theme as th

logger = logging.getLogger("core.ui.secret")

LARGEUR = 520


class FenetreSecret(tk.Toplevel):
    """Un champ, et rien d'autre à décider. Masqué ou non.

    **Deux usages, une fenêtre.** Un mot de passe se masque et ne se retient
    pas ; une adresse de connexion s'affiche et se retient. Tout le reste est
    identique — le passage de fil, les deux issues, le renoncement par défaut —
    et en faire deux fenêtres aurait produit deux endroits où corriger le même
    défaut.
    """

    def __init__(self, master, libelle: str = "Secret", motif: str = "",
                 module: str = "", repondre: Optional[Callable] = None,
                 masque: bool = True, defaut: str = ""):
        super().__init__(master)
        self.title("Authentification — saisie d'un secret" if masque
                   else "Authentification — saisie")
        self.configure(bg=th.BG)
        self.transient(master)
        self.geometry(f"{LARGEUR + 40}x260")
        self._repondre = repondre or (lambda _v: None)
        self._repondu = False
        self._masque = masque

        qui = module or "le corps"
        ttk.Label(self, text=f"{'🔑' if masque else '✎'} {qui} demande : "
                             f"{libelle}",
                  style="Titre.TLabel", wraplength=LARGEUR,
                  justify="left").pack(anchor="w", padx=14, pady=(14, 6))

        if motif:
            ttk.Label(self, text=motif, style="Faible.TLabel",
                      wraplength=LARGEUR, justify="left").pack(
                          anchor="w", padx=14, pady=(0, 8))

        # `show` masque à l'écran. Il ne protège de rien d'autre — et c'est
        # tout ce qu'une fenêtre peut faire. Une valeur PRÉ-REMPLIE n'a de sens
        # que pour ce qui n'est pas un secret : proposer un mot de passe déjà
        # écrit serait le montrer.
        self._valeur = tk.StringVar(value="" if masque else str(defaut or ""))
        self._champ = ttk.Entry(self, textvariable=self._valeur, width=52,
                                **({"show": "•"} if masque else {}))
        self._champ.pack(anchor="w", padx=14, pady=(0, 4))

        ttk.Label(self,
                  text=("Il n'est pas enregistré : ni dans la configuration, "
                        "ni dans un cache, ni dans le journal. Il sera "
                        "redemandé la prochaine fois (§ 11.3)." if masque else
                        "Cette valeur sera retenue dans le paramétrage de la "
                        "session. Elle ne part sur le disque que si tu cliques "
                        "« Enregistrer »."),
                  style="Faible.TLabel", wraplength=LARGEUR,
                  justify="left").pack(anchor="w", padx=14, pady=(4, 0))

        barre = ttk.Frame(self, padding=14)
        barre.pack(fill="x", side="bottom")
        ttk.Button(barre, text="✗ Ne rien donner",
                   command=self._renoncer).pack(side="left")
        ttk.Button(barre, text="✓ Valider",
                   command=self._valider).pack(side="right")

        self.bind("<Return>", lambda _e: self._valider())
        self.bind("<Escape>", lambda _e: self._renoncer())
        self.protocol("WM_DELETE_WINDOW", self._renoncer)
        # Sans le focus, l'utilisateur tape son mot de passe dans la fenêtre
        # d'en dessous — c'est-à-dire dans la zone de saisie qui l'enverrait au
        # modèle. Le forcer ici n'est pas du confort.
        self.after(50, self._prendre_le_focus)

    def _prendre_le_focus(self) -> None:
        try:
            self._champ.focus_force()
            # Pré-remplie, la valeur se remplace d'une frappe plutôt que de
            # s'effacer caractère par caractère : proposer le login connu ne
            # doit pas coûter plus cher que de le retaper.
            if not self._masque and self._valeur.get():
                self._champ.selection_range(0, "end")
        except Exception:                                     # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    def _valider(self) -> None:
        # Une saisie VIDE est un renoncement, pas un secret vide : personne ne
        # veut authentifier avec "".
        self._terminer(self._valeur.get() or None)

    def _renoncer(self) -> None:
        self._terminer(None)

    def _terminer(self, valeur) -> None:
        if self._repondu:
            return
        self._repondu = True
        try:
            self._repondre(valeur)
        finally:
            # On efface la variable Tk AVANT de détruire la fenêtre : sans ça
            # la chaîne reste vivante dans l'interpréteur Tcl, hors de portée
            # du ramasse-miettes de Python, aussi longtemps que la racine.
            try:
                self._valeur.set("")
            except Exception:                                 # noqa: BLE001
                pass
            self.destroy()


def presenter(master, requete, config=None):
    """Ouvre la saisie pour une requête de `FileOutils` de genre « secret »."""
    detail = requete.contenu if isinstance(requete.contenu, dict) else {}
    # `masque` par DÉFAUT : une requête mal formée demande alors un secret,
    # c'est-à-dire ne montre rien. L'inverse afficherait un mot de passe à
    # cause d'une clé absente.
    return FenetreSecret(master, libelle=requete.apercu or "Secret",
                         motif=requete.motif,
                         module=str(detail.get("module", "")),
                         repondre=requete.repondre,
                         masque=bool(detail.get("masque", True)),
                         defaut=str(detail.get("defaut", "") or ""))


__all__ = ["FenetreSecret", "presenter", "LARGEUR"]
