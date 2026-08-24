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
"""Les deux écrans de la VOIX — enrôler, et régler le carnet. § 4.2.

**Enrôler.** On parle quelques secondes, on valide, et il ne reste qu'un
vecteur. La fenêtre le DIT, en toutes lettres et avant de commencer : quelqu'un
à qui l'on demande d'enregistrer sa voix a le droit de savoir ce qui en sera
gardé. Fermer la fenêtre annule et purge — sur ce sujet-là, la sortie par
accident doit être la sortie sans trace.

**Le carnet.** Une ligne par voix, son rôle dans une liste, et l'autorité qui
se désigne. L'échelle est ordonnée — ignorée, participante, interruptrice,
autorité — et chaque rang dit ce qu'il PERMET plutôt que comment il s'appelle :
« participante » ne veut rien dire tant qu'on n'a pas lu qu'elle ne parle que
si on l'invite.

Une seule autorité à la fois, et c'est le carnet qui le garantit : la fenêtre
ne fait que rendre le geste possible.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Callable, Optional

from core.voix import carnet as cn
from core.voix import enrolement as en
from core.voix import roles as rl
from core.ui import theme as th

logger = logging.getLogger("core.ui.voix")

# Ce que chaque rang permet, en trois mots — la colonne du tableau. La forme
# longue (`DIT_ROLE`) reste sous le tableau, une fois, plutôt que répétée sur
# chaque ligne.
COURT_ROLE = {
    rl.IGNOREE: "muette",
    rl.PARTICIPANTE: "parle si on l'invite",
    rl.INTERRUPTRICE: "parle, alimente, interrompt",
    rl.AUTORITE: "et donne son consentement de vive voix",
}

# LE CONSENTEMENT VOCAL, en toutes lettres. « tout cela, ET accorde » tenait
# dans la colonne et ne disait rien à qui n'a pas lu le § 9.4 : ce qu'on
# accorde, c'est une PERMISSION — l'application demande à haute voix, cette
# voix-là répond, et l'action part. Le détail vit sous le tableau, où il y a
# la place de l'écrire.
CONSENTEMENT = (
    "🔑 L'autorité est la seule voix dont un « oui » VAUT permission. Quand "
    "l'application a besoin d'un accord — capturer l'écran, envoyer un "
    "fichier, taper au clavier — elle pose la question à haute voix et "
    "n'accepte la réponse que de cette voix-là. Toute autre réponse est "
    "entendue et ignorée, et la question repasse à l'écran.\n"
    "Une seule voix à la fois, et elle se DÉSIGNE : sans autorité désignée, "
    "le canal vocal ne s'ouvre pas du tout et tout se valide à l'écran."
)

MARQUE_ROLE = {rl.IGNOREE: "🔇", rl.PARTICIPANTE: "🗣",
               rl.INTERRUPTRICE: "🔈", rl.AUTORITE: "🔑"}

# Ce que chaque rang PERMET. Le nom seul ne le dit pas, et un rôle qu'on ne
# comprend pas se règle une fois au hasard.
DIT_ROLE = {
    rl.IGNOREE: "reconnue, mais jamais transmise. Elle est là, on ne l'écoute "
                "pas.",
    rl.PARTICIPANTE: "ne parle que si on l'invite — une voix d'à côté, un "
                     "collègue dans le bureau.",
    rl.INTERRUPTRICE: "interpelle l'agent, l'alimente, et peut lui couper la "
                      "parole.",
    rl.AUTORITE: "tout cela, ET peut ACCORDER une permission. Une seule voix "
                 "à la fois.",
}


class FenetreEnrolement(tk.Toplevel):
    """Apprendre une voix. **L'audio ne touche pas le disque.**"""

    def __init__(self, master, chaine, carnet, nom: str = "",
                 apres: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        super().__init__(master)
        # LE TITRE DIT CE QU'ON FAIT. « Enrôler une voix » sur un formulaire
        # pré-rempli au nom de quelqu'un laisse croire qu'on en ajoute une
        # seconde, alors qu'on remplace la sienne.
        self.title(f"Ré-enrôler « {nom} »" if nom else "Enrôler une voix")
        self.configure(bg=th.BG)
        self.transient(master)
        self.geometry("520x300")
        self.chaine = chaine
        self.carnet = carnet
        self._apres = apres
        self.journal = journal or logger
        self._enrolement: Optional[en.Enrolement] = None
        self._retirer = None

        ttk.Label(self,
                  text="Parle quelques secondes, normalement, comme tu "
                       "parleras à l'agent. Seul un VECTEUR sera gardé : "
                       "l'enregistrement est effacé, et personne — pas même "
                       "toi — ne pourra réécouter cette voix.",
                  style="Faible.TLabel", wraplength=470,
                  justify="left").pack(anchor="w", padx=14, pady=(14, 10))

        ligne = ttk.Frame(self, padding=(14, 0))
        ligne.pack(fill="x")
        ttk.Label(ligne, text="Prénom", width=10, anchor="w").pack(side="left")
        self.nom = tk.StringVar(value=str(nom or ""))
        self.champ = ttk.Entry(ligne, textvariable=self.nom, width=24)
        self.champ.pack(side="left")
        self.champ.focus_set()

        ligne2 = ttk.Frame(self, padding=(14, 8))
        ligne2.pack(fill="x")
        ttk.Label(ligne2, text="Rôle", width=10, anchor="w").pack(side="left")
        self.role = tk.StringVar(value=rl.DEFAUT)
        ttk.Combobox(ligne2, textvariable=self.role, width=16,
                     state="readonly",
                     values=list(rl.ECHELLE)).pack(side="left")
        # RÉ-ENRÔLER NE RÉTROGRADE PERSONNE.
        #
        # Le rôle partait toujours du DÉFAUT, quel que soit le nom saisi. Une
        # voix déjà au carnet et porteuse de l'AUTORITÉ perdait donc son rang
        # en silence dès qu'on la ré-enrôlait — et l'on ne s'en apercevait
        # qu'au moment où une validation vocale basculait à l'écran, sans que
        # rien ne dise pourquoi.
        #
        # Or on ré-enrôle justement les voix qui comptent : celle qu'on veut
        # mesurer, celle qui reconnaît mal. Le rang suit donc le nom.
        self._suivre_le_role()
        self.nom.trace_add("write", lambda *_a: self._suivre_le_role())

        self.etat = ttk.Label(self, text="prêt", style="Faible.TLabel",
                              wraplength=470, justify="left")
        self.etat.pack(anchor="w", padx=14, pady=(8, 0))

        barre = ttk.Frame(self, padding=14)
        barre.pack(fill="x", side="bottom")
        ttk.Button(barre, text="Annuler",
                   command=self._annuler).pack(side="left")
        self.btn = ttk.Button(barre, text="🎙 Enregistrer",
                              command=self._basculer)
        self.btn.pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._annuler)
        self.bind("<Escape>", lambda _e: self._annuler())

    # ------------------------------------------------------------------
    def _suivre_le_role(self) -> None:
        """Le rang affiché suit le nom saisi. Un nom neuf prend le défaut."""
        nom = self.nom.get().strip()
        if not nom:
            self.role.set(rl.DEFAUT)
            return
        try:
            connu = self.carnet.roles_du_micro().role(nom)
        except Exception:                                     # noqa: BLE001
            return
        if nom in getattr(self.carnet, "voix", {}):
            self.role.set(connu)

    def _basculer(self) -> None:
        if self._enrolement is None:
            self._commencer()
        else:
            self._conclure()

    def _commencer(self) -> None:
        nom = self.nom.get().strip()
        if not nom:
            self.etat.configure(text="il faut un prénom.")
            return
        self._enrolement = en.Enrolement(
            nom, self.chaine.moteurs.get("empreinte"), journal=self.journal)
        self._retirer = self.chaine.observer(self._enrolement.ajouter)
        self.btn.configure(text="✓ Terminer")
        self._battre()

    def _battre(self) -> None:
        if self._enrolement is None:
            return
        self.etat.configure(text=self._enrolement.etat())
        self.after(200, self._battre)

    def _conclure(self) -> None:
        e, self._enrolement = self._enrolement, None
        self._debrancher()
        if e is None:
            return
        vecteur, motif = e.conclure()
        if vecteur is None:
            self.etat.configure(text=motif)
            self.btn.configure(text="🎙 Enregistrer")
            return
        ok, dit = en.enroler(self.carnet, e.nom, vecteur, self.role.get(),
                             generosite=e.generosite_mesuree)
        if not ok:
            self.etat.configure(text=f"le carnet n'a pas pu être écrit : {dit}")
            return
        self.destroy()
        if self._apres:
            self._apres(e.nom)

    def _annuler(self) -> None:
        e, self._enrolement = self._enrolement, None
        self._debrancher()
        if e is not None:
            e.annuler()
        self.destroy()

    def _debrancher(self) -> None:
        """Retire l'observateur AVANT tout le reste.

        Le laisser branché continuerait de nourrir un enrôlement que plus
        personne ne regarde — c'est-à-dire d'accumuler de la voix en mémoire
        après la fermeture de la fenêtre qui l'avait demandée.
        """
        retirer, self._retirer = self._retirer, None
        if retirer is not None:
            try:
                retirer()
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🔑 débranchement : %s", e)


class FenetreCarnet(tk.Toplevel):
    """Les voix connues de CE micro, et leurs rôles."""

    def __init__(self, master, carnet, apres: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        super().__init__(master)
        self.title("Les voix de ce microphone")
        self.configure(bg=th.BG)
        self.transient(master)
        self.geometry("620x360")
        self.carnet = carnet
        self._apres = apres
        self.journal = journal or logger

        ttk.Label(self,
                  text="Le carnet est propre à CE microphone : une empreinte "
                       "prise sur un casque ne vaut pas sur le micro de la "
                       "salle. Une seule voix peut porter l'autorité.",
                  style="Faible.TLabel", wraplength=580,
                  justify="left").pack(anchor="w", padx=14, pady=(14, 8))

        self.corps = ttk.Frame(self, padding=(14, 0))
        self.corps.pack(fill="both", expand=True)

        barre = ttk.Frame(self, padding=14)
        barre.pack(fill="x", side="bottom")
        ttk.Button(barre, text="Fermer", command=self._fermer).pack(side="right")
        self._peupler()

    def _peupler(self) -> None:
        for w in self.corps.winfo_children():
            w.destroy()
        roles = self.carnet.roles_du_micro()
        noms = list(roles.voix())
        if not noms:
            ttk.Label(self.corps,
                      text="Aucune voix n'est enrôlée sur ce micro. Tant "
                           "qu'aucune ne porte l'autorité, les validations "
                           "vocales basculent à l'écran.",
                      style="Faible.TLabel", wraplength=580,
                      justify="left").pack(anchor="w", pady=8)
            return
        # QUI SE CONFOND AVEC QUI. Une voisine par voix, pas une matrice : ce
        # qu'il faut savoir tient en une ligne, et un tableau croisé ne se lit
        # pas — or c'est un avertissement.
        try:
            voisines = self.carnet.voisine()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔑 proximités : %s", e)
            voisines = {}

        self._vars = {}
        for nom in noms:
            f = ttk.Frame(self.corps)
            f.pack(fill="x", pady=3)
            ttk.Label(f, text=nom, width=18, anchor="w").pack(side="left")
            v = tk.StringVar(value=roles.role(nom))
            self._vars[nom] = v
            combo = ttk.Combobox(f, textvariable=v, width=14, state="readonly",
                                 values=list(rl.ECHELLE))
            combo.pack(side="left")
            aide = ttk.Label(self.corps, text="   " + DIT_ROLE.get(v.get(), ""),
                             style="Faible.TLabel", wraplength=560,
                             justify="left")
            aide.pack(anchor="w")
            combo.bind("<<ComboboxSelected>>",
                       lambda _e, n=nom, l=aide: self._regler(n, l))
            ttk.Button(f, text="Oublier", style="Barre.TButton",
                       command=lambda n=nom: self._oublier(n)
                       ).pack(side="right")
            self._dire_la_proximite(nom, voisines.get(nom), roles)

    def _dire_la_proximite(self, nom: str, voisine, roles) -> None:
        """« Cette voix se confondra surtout avec celle-là. »

        **On ne corrige pas, on informe — et c'est délibéré.** Deux voix
        proches seront confondues de temps en temps : aucun réglage n'y
        changera rien, c'est le signal lui-même qui ne les sépare pas. Baisser
        un seuil en silence donnerait l'illusion d'avoir réglé le problème.

        Ce qui se décide, en revanche, c'est ce qu'on accepte QUAND la
        confusion arrive. Si l'une porte l'autorité et l'autre non, se tromper
        revient à prêter des droits — et cet arbitrage-là n'appartient qu'à
        celui qui tient le carnet. On lui donne donc le fait, et la
        conséquence, à l'endroit exact où il règle les rôles.
        """
        if not voisine:
            return
        autre, score = voisine
        if autre == cn.CLE_ASSISTANT:
            dit = (f"   ⚠ proche de la VOIX DE SYNTHÈSE ({score:.2f}) : "
                   "l'assistant risque d'être pris pour cette personne, et "
                   "l'inverse. Si le barge-in part tout seul ou ne part "
                   "jamais, c'est ici — force « casque » ou « haut-parleur » "
                   "dans Périphériques plutôt que « auto ».")
        else:
            mien, sien = roles.role(nom), roles.role(autre)
            dit = (f"   ⚠ proche de « {autre} » ({score:.2f}) : ces deux voix "
                   "seront confondues de temps en temps.")
            if mien != sien:
                # LE CAS QUI COÛTE. Une confusion entre deux rôles ÉGAUX ne
                # change rien à ce qui est permis ; entre deux rôles
                # différents, elle prête à l'une ce qu'on a refusé à l'autre.
                haut, bas = ((nom, autre) if rl.ECHELLE.index(mien)
                             > rl.ECHELLE.index(sien) else (autre, nom))
                dit += (f" Leurs rôles DIFFÈRENT — se tromper donnerait à "
                        f"« {bas} » ce que seul « {haut} » doit pouvoir "
                        f"faire. À toi de décider si tu l'acceptes, ou de "
                        f"les aligner.")
        ttk.Label(self.corps, text=dit, style="Faible.TLabel",
                  wraplength=560, justify="left").pack(anchor="w")

    def _regler(self, nom: str, etiquette) -> None:
        role = self._vars[nom].get()
        roles = self.carnet.roles_du_micro()
        if role == rl.AUTORITE:
            # Une SEULE autorité : c'est le carnet qui le garantit, la fenêtre
            # ne fait que rendre le geste possible.
            ok, dit = roles.designer_autorite(nom)
        else:
            ok, dit = roles.regler(nom, role)
        etiquette.configure(text="   " + DIT_ROLE.get(role, ""))
        if not ok:
            self.journal.info("🔑 %s", dit)
        self.carnet.enregistrer()
        if role == rl.AUTORITE:
            # Un autre a pu perdre l'autorité : on redessine plutôt que de
            # laisser deux lignes prétendre l'avoir.
            self._peupler()

    def _oublier(self, nom: str) -> None:
        self.carnet.oublier(nom)
        self.carnet.enregistrer()
        self._peupler()

    def _fermer(self) -> None:
        self.destroy()
        if self._apres:
            self._apres()


class PanneauCarnet(ttk.Frame):
    """Le carnet de voix **dans l'onglet**, sans passer par une fenêtre.

    L'archive le montrait ainsi, et elle avait raison : les rôles se règlent au
    même endroit que le micro, parce que c'est la même question — « qui parle
    dans cette pièce, et qu'a-t-il le droit de faire ? ». Ma première version
    ne l'ouvrait qu'une fois la session démarrée, derrière un bouton de la
    barre d'état : il fallait donc charger un demi-gigaoctet de modèles pour
    voir à qui l'on avait donné l'autorité.

    Il n'en charge AUCUN. Le carnet se lit avec le seul NOM du modèle
    d'empreinte — celui qui est écrit dans la configuration — et c'est
    l'appelant qui le lui fournit, par un `carnet()` appelable au moment où
    l'on regarde. La session, quand elle tourne, n'ajoute qu'une chose : le
    petit 🎙 sur la dernière voix entendue.
    """

    def __init__(self, parent, carnet: Callable, *,
                 micro: str = "", chaine: Optional[Callable] = None,
                 enroler: Optional[Callable] = None,
                 apres: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        super().__init__(parent)
        self._carnet = carnet
        self._chaine = chaine or (lambda: None)
        self._enroler = enroler
        self._apres = apres
        self.journal = journal or logger
        self.derniere: Optional[str] = None      # qui vient de parler

        ttk.Label(self, text=f"Micro : {micro or 'celui du système'}",
                  style="Faible.TLabel").pack(anchor="w")
        ttk.Label(self,
                  text="Le carnet est propre à CE micro : une empreinte prise "
                       "sur un casque ne vaut pas sur le micro de la salle. "
                       "Seules les voix qui ont le droit de parole alimentent "
                       "l'agent ; une voix inconnue est entendue mais reste "
                       "muette tant qu'elle n'est pas enrôlée.",
                  style="Faible.TLabel", wraplength=620,
                  justify="left").pack(anchor="w", pady=(2, 6))

        self.liste = ttk.Treeview(self, columns=("role", "permet"),
                                  show="tree headings", height=5,
                                  selectmode="browse")
        self.liste.heading("#0", text="Voix")
        self.liste.column("#0", width=170, anchor="w", stretch=False)
        self.liste.heading("role", text="Rôle")
        self.liste.column("role", width=110, anchor="w", stretch=False)
        self.liste.heading("permet", text="Ce qu'elle peut")
        self.liste.column("permet", width=260, anchor="w")
        self.liste.tag_configure("autorite", foreground=th.VERT)
        self.liste.tag_configure("muette", foreground=th.FG_DIM)
        self.liste.pack(fill="x", pady=(0, 4))
        # Double-clic : le barreau suivant. C'est le geste qu'on répète.
        self.liste.bind("<Double-1>", lambda _e: self.monter())
        # CLIC DROIT SUR UNE VOIX : la RÉ-enrôler, elle. Il ouvrait un
        # formulaire vide — on croyait remplacer une empreinte et l'on créait
        # une seconde entrée sous une orthographe voisine.
        self.liste.bind("<Button-3>", self._clic_droit)
        # LE DÉTAIL SOUS LE TABLEAU. Une colonne de trente caractères ne peut
        # pas expliquer ce qu'un rôle permet ; elle peut le nommer, et laisser
        # la ligne du dessous le dire en entier.
        self.detail = ttk.Label(self, text="", style="Faible.TLabel",
                                wraplength=620, justify="left")
        self.detail.pack(anchor="w", pady=(0, 6))
        self.liste.bind("<<TreeviewSelect>>", lambda _e: self._detailler())

        b = ttk.Frame(self)
        b.pack(anchor="w", fill="x")
        ttk.Button(b, text="🔈 Droit de parole", style="Barre.TButton",
                   command=self.monter).pack(side="left")
        # L'AUTORITÉ, ATTEIGNABLE DIRECTEMENT. Par la seule échelle, il faudrait
        # savoir combien de barreaux restent, et un clic de trop ferait
        # retomber à « désactivée ». Un droit qu'on accorde par tâtonnement
        # n'est pas accordé : il est trouvé.
        ttk.Button(b, text="🔑 Autorité", style="Barre.TButton",
                   command=self.autorite).pack(side="left", padx=4)
        ttk.Button(b, text="🎧 Elle seule", style="Barre.TButton",
                   command=self.elle_seule).pack(side="left")
        ttk.Button(b, text="Toutes", style="Barre.TButton",
                   command=self.toutes).pack(side="left", padx=4)

        b2 = ttk.Frame(self)
        b2.pack(anchor="w", fill="x", pady=(4, 0))
        ttk.Button(b2, text="✏️ Renommer", style="Barre.TButton",
                   command=self.renommer).pack(side="left")
        ttk.Button(b2, text="✖ Retirer", style="Barre.TButton",
                   command=self.retirer).pack(side="left", padx=4)
        self.bouton_enroler = ttk.Button(
            b2, text="➕ Enregistrer une voix…", style="Barre.TButton",
            command=self._demander_enrolement)
        self.bouton_enroler.pack(side="left", padx=(12, 0))

        ttk.Label(self, text=CONSENTEMENT, style="Faible.TLabel",
                  justify="left", wraplength=620).pack(anchor="w", pady=(10, 0))
        self.etat = ttk.Label(self, text="", style="Faible.TLabel",
                              wraplength=620, justify="left")
        self.etat.pack(anchor="w", pady=(4, 0))
        self.peupler()

    # ------------------------------------------------------------------
    def peupler(self) -> None:
        carnet = self._carnet()
        for ligne in self.liste.get_children():
            self.liste.delete(ligne)
        if carnet is None:
            self.etat.configure(text="Le carnet de ce micro n'a pas pu être "
                                     "ouvert.")
            return
        roles = carnet.roles_du_micro()
        for nom in roles.voix():
            role = roles.role(nom)
            marque = MARQUE_ROLE.get(role, "·")
            vivant = " 🎙" if nom == self.derniere else ""
            etiquette = ("autorite" if role == rl.AUTORITE
                         else "muette" if role == rl.IGNOREE else "")
            self.liste.insert("", "end", iid=nom,
                              text=f"{marque}  {nom}{vivant}",
                              values=(rl.LIBELLES.get(role, role),
                                      COURT_ROLE.get(role, "")),
                              tags=(etiquette,) if etiquette else ())
        if not roles.voix():
            self.etat.configure(
                text="Aucune voix enrôlée sur ce micro. Tant qu'il n'y en a "
                     "aucune, l'application présume un seul utilisateur et "
                     "l'écoute ; dès la première enrôlée, les inconnues se "
                     "taisent.")
        elif roles.autorite() is None:
            # LA CASE QUI MANQUE quand « validation à la voix » semble ne rien
            # faire : sans autorité, aucune question ne part à la voix, et
            # tout repasse à l'écran — sans que rien ne le dise (§ 9.4).
            self.etat.configure(
                text="⚠ Aucune voix ne porte l'autorité : les demandes de "
                     "permission repasseront à l'écran.")
        else:
            self.etat.configure(
                text=f"🔑 « {roles.autorite()} » peut accorder une permission "
                     f"de vive voix.")

    def _detailler(self) -> None:
        """Ce que la voix choisie peut, en entier — sous le tableau."""
        sel = self.liste.selection()
        if not sel:
            self.detail.configure(text="")
            return
        roles = self._roles()
        if roles is None:
            return
        role = roles.role(sel[0])
        self.detail.configure(
            text=f"{MARQUE_ROLE.get(role, '·')}  {sel[0]} — "
                 f"{rl.LIBELLES.get(role, role)} : {DIT_ROLE.get(role, '')}")

    def entendue(self, nom: Optional[str]) -> None:
        """La session signale qui vient de parler. Le 🎙 suit."""
        if not nom or nom == self.derniere:
            return
        self.derniere = nom
        try:
            self.peupler()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔑 rafraîchissement du carnet : %s", e)

    # ------------------------------------------------------------------
    def _choisie(self) -> Optional[str]:
        sel = self.liste.selection()
        if not sel:
            self.etat.configure(text="Choisis d'abord une voix dans la liste.")
            return None
        return sel[0]

    def monter(self) -> None:
        """Le barreau SUIVANT — sans passer par l'autorité, qui a son bouton."""
        nom = self._choisie()
        if nom is None:
            return
        roles = self._roles()
        if roles is None:
            return
        echelle = [rl.IGNOREE, rl.PARTICIPANTE, rl.INTERRUPTRICE]
        courant = roles.role(nom)
        suivant = (echelle[(echelle.index(courant) + 1) % len(echelle)]
                   if courant in echelle else rl.INTERRUPTRICE)
        self._appliquer(roles, *roles.regler(nom, suivant))

    def autorite(self) -> None:
        nom = self._choisie()
        if nom is None:
            return
        roles = self._roles()
        if roles is None:
            return
        if roles.role(nom) == rl.AUTORITE:
            # Le même bouton la REPREND. La chercher ailleurs, c'est ne jamais
            # la reprendre.
            self._appliquer(roles, *roles.designer_autorite(None))
            return
        # Une SEULE autorité : c'est `Roles` qui le garantit, l'écran ne fait
        # que rendre le geste possible.
        self._appliquer(roles, *roles.designer_autorite(nom))

    def elle_seule(self) -> None:
        """Toutes les autres se taisent. Le geste de la réunion à deux.

        L'autorité n'est PAS rabattue si c'est elle qu'on isole ; si c'est une
        autre, elle perd la parole mais garde son rang — sinon « elle seule »
        deviendrait une façon détournée de retirer l'autorité à quelqu'un.
        """
        nom = self._choisie()
        if nom is None:
            return
        roles = self._roles()
        if roles is None:
            return
        for autre in roles.voix():
            if autre != nom and roles.role(autre) != rl.AUTORITE:
                roles.regler(autre, rl.IGNOREE)
        if roles.role(nom) == rl.IGNOREE:
            roles.regler(nom, rl.INTERRUPTRICE)
        self._appliquer(roles, True, f"« {nom} » parle seule")

    def toutes(self) -> None:
        roles = self._roles()
        if roles is None:
            return
        for nom in roles.voix():
            if roles.role(nom) == rl.IGNOREE:
                roles.regler(nom, rl.INTERRUPTRICE)
        self._appliquer(roles, True, "toutes les voix du carnet reparlent")

    def renommer(self) -> None:
        nom = self._choisie()
        if nom is None:
            return
        carnet = self._carnet()
        neuf = simpledialog.askstring("Renommer une voix",
                                      f"Nouveau nom pour « {nom} » :",
                                      initialvalue=nom, parent=self)
        neuf = (neuf or "").strip()
        if not neuf or neuf == nom:
            return
        if neuf in carnet.voix:
            self.etat.configure(text=f"« {neuf} » existe déjà dans ce carnet.")
            return
        # Le VECTEUR et le RÔLE suivent le nom. Renommer sans le rôle ferait
        # retomber la voix au défaut, donc perdre l'autorité en silence.
        carnet.voix[neuf] = carnet.voix.pop(nom)
        if nom in carnet.roles:
            carnet.roles[neuf] = carnet.roles.pop(nom)
        self._ecrire(f"« {nom} » s'appelle désormais « {neuf} »")

    def retirer(self) -> None:
        nom = self._choisie()
        if nom is None:
            return
        if not messagebox.askyesno(
                "Retirer une voix",
                f"Retirer « {nom} » du carnet de ce micro ?\n\nSon vecteur "
                f"sera effacé : il faudra réenrôler cette voix pour la "
                f"reconnaître de nouveau.", parent=self):
            return
        self._carnet().oublier(nom)
        self._ecrire(f"« {nom} » retiré du carnet")

    def dire(self, texte: str, occupe: bool = False) -> None:
        """Ce que le panneau annonce, ET s'il attend quelque chose.

        **Le retour doit paraître LÀ OÙ L'ON A CLIQUÉ.** L'enrôlement écrivait
        « j'ouvre le micro… » dans le fil de l'onglet Principal — c'est-à-dire
        sur un autre onglet que celui où se trouve le bouton. Pendant les
        quelques secondes de chargement des moteurs, l'écran ne disait donc
        rien du tout, et le bouton avait l'air cassé.
        """
        try:
            self.etat.configure(text=texte)
            self.bouton_enroler.configure(
                state="disabled" if occupe else "normal",
                text="⏳ chargement…" if occupe else "➕ Enregistrer une voix…")
        except Exception:                                     # noqa: BLE001
            pass

    def _demander_enrolement(self, nom: str = "") -> None:
        if self._enroler is None:
            return
        # DIT AVANT D'APPELER. L'appelant peut charger deux modèles, ce qui
        # prend quelques secondes : annoncer après coup n'annonce rien.
        self.dire(("🔑 je rouvre le micro pour ré-enrôler « %s » — quelques "
                   "secondes." % nom) if nom else
                  "🔑 j'ouvre le micro avec la détection de parole et "
                  "l'empreinte — quelques secondes.", occupe=True)
        self.update_idletasks()
        try:
            self._enroler(nom)
        except TypeError:
            # Un appelant d'avant, qui n'attend pas de nom.
            self._enroler()

    def _clic_droit(self, evenement) -> None:
        """Le clic droit SÉLECTIONNE d'abord, puis ré-enrôle.

        Sans la sélection, on vise une ligne et l'on agit sur une autre — celle
        qui était surlignée avant. Sur un carnet qui distribue des droits, ce
        genre d'écart ne se rattrape pas.
        """
        ligne = self.liste.identify_row(evenement.y)
        if not ligne:
            return
        self.liste.selection_set(ligne)
        self.liste.focus(ligne)
        self._detailler()
        self._reenroler_la_choisie()

    def _reenroler_la_choisie(self) -> None:
        """Clic droit sur une voix : la RÉ-enrôler, pas en créer une autre.

        Le clic droit ouvrait un formulaire VIDE. On croyait remplacer
        l'empreinte de quelqu'un et l'on créait une seconde entrée sous une
        orthographe voisine — deux « Gauthier » dans le carnet, dont un seul
        porte l'autorité.
        """
        nom = self._choisie()
        if nom is None:
            self.dire("Choisis d'abord une voix dans la liste.")
            return
        self._demander_enrolement(nom)

    # ------------------------------------------------------------------
    def _roles(self):
        carnet = self._carnet()
        return None if carnet is None else carnet.roles_du_micro()

    def _appliquer(self, roles, ok: bool, dit: str) -> None:
        if not ok:
            self.etat.configure(text=dit)
            return
        # `Roles` travaille sur SA copie : sans ce report, le réglage vivait le
        # temps du clic et le carnet écrivait l'ancienne table.
        self._carnet().roles = roles.table()
        self._ecrire(dit)

    def _ecrire(self, dit: str) -> None:
        ecrit, motif = self._carnet().enregistrer()
        if not ecrit:
            self.etat.configure(text=f"le carnet n'a pas pu être écrit : "
                                     f"{motif}")
            return
        self.peupler()
        if self._apres:
            self._apres(dit)


__all__ = ["FenetreEnrolement", "FenetreCarnet", "PanneauCarnet", "DIT_ROLE",
           "COURT_ROLE", "MARQUE_ROLE"]
