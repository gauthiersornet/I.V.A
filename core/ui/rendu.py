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
"""Le rendu générique des schémas déclarés. § 11.2, § 8.4.

Ce fichier ne connaît AUCUN réglage. Il parcourt les `Bloc`, `Champ` et `Ligne`
que `core/panneau.py` a dérivés du manifeste, du schéma et de la configuration,
et il pose des widgets. Ajouter un réglage se fait dans un schéma ; il apparaît
ici sans qu'on y touche, et il est collecté par le même chemin.

C'est la moitié visible de l'invariant 1 (§ 11.2) : **l'écran et la collecte
sortent de la même liste.** Tant qu'ils étaient écrits séparément, rien
n'empêchait un champ d'exister à l'écran et pas dans le fichier — le défaut qui
a rendu la validation vocale inatteignable pendant des semaines, et qu'aucune
relecture n'aurait vu, puisque les deux moitiés étaient justes chacune de son
côté.

Trois choses que le rendu doit dire, et qu'on oublie :

  • **le RÉGIME** — un réglage qui n'agira qu'au redémarrage doit le montrer,
    sinon on le croit appliqué (§ 11.2, invariant 3) ;
  • **l'attente d'un champ dynamique** — « (relevé à l'ouverture) » n'est pas
    une valeur, c'est un état, et il ne s'enregistre pas (§ 6.5) ;
  • **le motif d'un bloc grisé** — « je ne le trouve pas » et « il ne peut pas
    tourner ici » ne se corrigent pas au même endroit.
"""

from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable, Optional

from core import config as cf
from core import panneau as pn
from core.ui import theme as th

logger = logging.getLogger("core.ui.rendu")

# Ce qu'un régime coûte, dit à l'utilisateur plutôt qu'à un lecteur du code.
MARQUE_REGIME = {cf.VIF: "", cf.RECONNEXION: "🔁", cf.REDEMARRAGE: "⟳"}
AIDE_REGIME = {
    cf.VIF: "s'applique tout de suite",
    cf.RECONNEXION: "demande de rebrancher le cerveau (🔁)",
    cf.REDEMARRAGE: "ne s'appliquera qu'au prochain démarrage",
}

# Le choix explicite de n'avoir AUCUN cerveau. Il figure dans la liste plutôt
# que de se faire en décochant : « aucun » est un état qu'on choisit, pas un
# état qu'on obtient en défaisant.
AUCUN_CERVEAU = "— aucun —"

# La colonne des libellés, en caractères. C'est une largeur EXACTE pour Tk : ce
# qui dépasse est TRONQUÉ, sans un mot. Au-delà, le libellé passe donc à la
# ligne (voir `_champ`) plutôt que de perdre sa fin.
LARGEUR_ETIQUETTE = 34


class BlocRepliable(ttk.Frame):
    """Un cadre à en-tête cliquable — replié, il tient sur une ligne.

    L'utilisateur a demandé des blocs repliables pour que la page reste
    lisible : avec six mods, chacun portant six droits et trois politiques, un
    onglet déroulé d'un seul tenant ne se lit plus.
    """

    def __init__(self, parent, titre: str, *, ouvert: bool = False,
                 sous_titre: str = "", variable=None, commande=None):
        super().__init__(parent)
        self._ouvert = tk.BooleanVar(value=ouvert)
        self._entete = ttk.Frame(self)
        self._entete.pack(fill="x")
        # LA COCHE DANS LA BARRE DE TITRE. Elle occupait la première ligne du
        # contenu : il fallait donc DÉPLIER un module pour savoir s'il tourne,
        # et un onglet replié — c'est-à-dire l'état normal — ne disait plus
        # rien de ce qui est branché. Le titre est justement l'endroit où l'on
        # regarde avant d'ouvrir.
        self.coche = None
        if variable is not None:
            self.coche = ttk.Checkbutton(self._entete, variable=variable,
                                         command=commande, takefocus=False)
            self.coche.pack(side="left", padx=(0, 2))
        self._fleche = ttk.Label(self._entete, width=2,
                                 text="▾" if ouvert else "▸")
        self._fleche.pack(side="left")
        self._titre = ttk.Label(self._entete, text=titre,
                                style="Titre.TLabel")
        self._titre.pack(side="left")
        if sous_titre:
            ttk.Label(self._entete, text="   " + sous_titre,
                      style="Faible.TLabel").pack(side="left")
        self.corps = ttk.Frame(self, padding=(18, 4, 4, 8))
        if ouvert:
            self.corps.pack(fill="x")
        for w in (self._entete, self._fleche, self._titre):
            w.bind("<Button-1>", lambda _e: self.basculer())

    def basculer(self) -> None:
        self._ouvert.set(not self._ouvert.get())
        if self._ouvert.get():
            self.corps.pack(fill="x")
            self._fleche.configure(text="▾")
        else:
            self.corps.forget()
            self._fleche.configure(text="▸")


class Vumetre(tk.Canvas):
    """Le niveau du micro, et le REPÈRE du seuil sur la même barre.

    Deux barres côte à côte obligeaient à comparer deux échelles de tête ;
    l'utilisateur l'avait dit pendant la calibration — « ou sur le même
    vumètre tu mets des | curseurs ». Le repère et le niveau sur la même
    règle, on voit d'un coup si l'on passe au-dessus.

    Il ne dit RIEN quand il n'y a pas de session : une barre plate ressemble
    exactement à un micro muet, et c'est la confusion qui a coûté une demi-
    journée. Il écrit donc pourquoi il est vide.
    """

    MIN_DB, MAX_DB = -80.0, 0.0

    def __init__(self, parent, seuil: tk.Variable, hauteur: int = 16):
        super().__init__(parent, height=hauteur, highlightthickness=0,
                         bg=th.BG_ALT, borderwidth=0)
        self._seuil = seuil
        self._db: Optional[float] = None
        self._crete: Optional[float] = None
        self.bind("<Configure>", lambda _e: self.peindre())

    def niveau(self, db) -> None:
        if db is None:
            self._db = self._crete = None
        else:
            self._db = float(db)
            # La CRÊTE reste : à 80 ms de battement, une syllabe passe entre
            # deux images, et l'on croit que le micro n'a rien pris.
            self._crete = (self._db if self._crete is None
                           else max(self._db, self._crete - 0.6))
        self.peindre()

    def peindre(self) -> None:
        try:
            self.delete("all")
            large = max(1, self.winfo_width())
            haut = max(1, self.winfo_height())
            if self._db is None:
                self.create_text(6, haut / 2, anchor="w", font=th.EMOJI,
                                 fill=th.FG_DIM,
                                 text="▶ démarre la session pour voir le niveau")
            else:
                seuil = _flottant(self._seuil, self.MIN_DB)
                self.create_rectangle(
                    0, 3, self._x(self._db, large), haut - 3, outline="",
                    fill=th.VERT if self._db >= seuil else th.FG_DIM)
                if self._crete is not None:
                    x = self._x(self._crete, large)
                    self.create_line(x, 1, x, haut - 1, fill=th.FG, width=1)
            x = self._x(_flottant(self._seuil, self.MIN_DB), large)
            self.create_line(x, 0, x, haut, fill=th.ORANGE, width=2)
        except tk.TclError:
            pass

    def _x(self, db: float, large: int) -> float:
        borne = max(self.MIN_DB, min(self.MAX_DB, float(db)))
        return large * (borne - self.MIN_DB) / (self.MAX_DB - self.MIN_DB)


def _flottant(var: tk.Variable, defaut: float) -> float:
    try:
        return float(var.get())
    except Exception:                                         # noqa: BLE001
        return defaut


class RenduPanneau:
    """Pose les widgets d'un panneau, et sait rendre ce qui a été saisi.

    `valeurs()` rend `{chemin: valeur}` — exactement ce que
    `panneau.collecter()` attend. Les deux se tiennent par le CHEMIN, calculé
    une seule fois, à la dérivation.
    """

    def __init__(self, parent, panneau: pn.Panneau, *,
                 sur_bascule: Optional[Callable] = None,
                 sur_rafraichir: Optional[Callable] = None,
                 sur_editer: Optional[Callable] = None,
                 sur_cerveau: Optional[Callable] = None,
                 sur_essai: Optional[Callable] = None,
                 racine=None, memoire=None,
                 journal: Optional[logging.Logger] = None):
        self.panneau = panneau
        self._racine = racine or Path.cwd()
        # La mémoire des blancs-seings, pour marquer les réglages qu'un
        # « Toujours » a basculés. Facultative : sans elle, aucune marque, et
        # l'écran reste juste — il ne dit simplement pas d'où vient la valeur.
        self.memoire = memoire
        self._vars: dict[str, tk.Variable] = {}
        # Les étiquettes de marque, par chemin. Elles bougent en cours de
        # séance, à chaque accord donné ou retiré.
        self._marques: dict[str, object] = {}
        # Les listes déroulantes, par chemin. Sans elles, un relevé
        # remplissait le MODÈLE et jamais le widget : la valeur courante
        # s'affichait, et il n'y avait rien à dérouler.
        self._combos: dict[str, object] = {}
        # L'étiquette « absent du poste », par chemin. Elle vit avec les relevés
        # — voir `_marquer_absence`.
        self._alertes: dict[str, object] = {}
        # Les vumètres, par chemin — la fenêtre leur pousse le niveau.
        self._jauges: dict[str, object] = {}
        self._sur_bascule = sur_bascule
        self._sur_rafraichir = sur_rafraichir
        self._sur_editer = sur_editer
        self._sur_cerveau = sur_cerveau
        self._sur_essai = sur_essai
        self.journal = journal or logger
        self.blocs: dict[str, BlocRepliable] = {}
        self._parent = parent

    # ------------------------------------------------------------------
    def poser(self, cadre, onglet: str) -> None:
        """Pose tous les blocs d'un onglet dans `cadre`."""
        if onglet == pn.MODELE:
            # L'onglet du cerveau ne s'empile pas : il se CHOISIT (voir
            # `_cerveau`). Un seul modèle parle à la fois, et une pile de
            # cases à cocher laissait en cocher deux.
            self._cerveau(cadre)
            return
        for bloc in self.panneau.onglet(onglet):
            self._bloc(cadre, bloc)

    def valeurs(self) -> dict:
        out = {}
        for chemin, var in self._vars.items():
            try:
                out[chemin] = var.get()
            except Exception:                                 # noqa: BLE001
                # Un widget dont la valeur est illisible n'est pas collecté :
                # écrire n'importe quoi serait pire que de laisser le fichier
                # tel quel, et `collecter()` s'en plaindra nommément.
                self.journal.warning("🖥️  %s : valeur illisible", chemin)
        return out

    # Ce qu'on ne remet JAMAIS en place après une reconstruction.
    #
    # Une coche de mod n'est pas une saisie en cours : c'est un ORDRE, exécuté
    # au clic, et sa valeur doit refléter ce que le registre a réellement fait.
    # La restaurer depuis l'écran afficherait « coché » sur un mod dont
    # l'activation vient d'être REFUSÉE — un mensonge, et le pire des trois
    # (l'écran, la configuration et le registre diraient trois choses).
    NON_RESTAURABLES = (".actif",)

    def restaurer(self, valeurs: dict) -> list:
        """Remet des valeurs d'écran en place. Rend les chemins RÉTABLIS.

        Sert après une reconstruction : ce que l'utilisateur avait tapé et pas
        encore enregistré doit revenir tel quel. On ne rétablit que les chemins
        qui EXISTENT ENCORE — décocher un mod fait disparaître ses champs, et
        les recréer de force les ferait vivre hors de tout panneau.

        La liste rendue n'est pas décorative : c'est elle qui permet de dire à
        l'utilisateur ce qu'on lui a gardé, et au banc de vérifier qu'on n'a
        rien inventé.
        """
        rendus = []
        for chemin, valeur in (valeurs or {}).items():
            if any(chemin.endswith(s) for s in self.NON_RESTAURABLES):
                continue
            var = self._vars.get(chemin)
            if var is None:
                continue
            try:
                # `set(valeur)` et non `set(str(valeur))` : un `DoubleVar` qui
                # reçoit « 0.65 » le relit en flottant, mais un `BooleanVar` qui
                # reçoit « False » le relit VRAI — la chaîne est non vide.
                var.set(valeur)
            except Exception:                                 # noqa: BLE001
                self.journal.warning("🖥️  %s : valeur irrestituable", chemin)
                continue
            rendus.append(chemin)
        return rendus

    # ------------------------------------------------------------------
    def _bloc(self, cadre, bloc: pn.Bloc) -> None:
        # « décoché » n'est plus écrit à côté du titre : la coche est DANS le
        # titre, et le dire une seconde fois en toutes lettres prenait la
        # place du seul état qui ne se voit pas — le motif d'un mod grisé.
        etat = f"⛔ {bloc.motif}" if bloc.etat in ("grise", "en_panne") else ""
        var = None
        if bloc.decochable:
            var = tk.BooleanVar(value=bloc.actif)
            self._vars[f"{_espace(bloc)}.{bloc.id}.actif"] = var
        # **Replié par défaut.** Un onglet qui s'ouvre déroulé sur quarante
        # lignes ne se lit pas ; replié, il se PARCOURT, et l'on ouvre ce qu'on
        # vient chercher. Seul un mod qu'on vient de cocher s'ouvre de
        # lui-même, parce que c'est ce qu'on regardait.
        # LA ROUE AU PREMIER RANG pour un groupe entièrement fin : elle dit ce
        # que le sous-pli disait, et sans le second cran de dépliage.
        titre = f"⚙  {bloc.titre}" if bloc.tout_fin else bloc.titre
        if bloc.tout_fin and not etat:
            etat = f"{len(bloc.avances)} valeurs qui se mesurent"
        b = BlocRepliable(
            cadre, titre, ouvert=bloc.ouvert, sous_titre=etat,
            variable=var,
            # La coche d'un mod GRISÉ reste vivante : c'est par elle qu'on le
            # décoche, et la griser enfermerait un mod en panne dans l'état
            # coché sans moyen d'en sortir.
            commande=(lambda i=bloc.id: self._basculer(i))
            if var is not None else None)
        b.pack(fill="x", pady=(1, 3))
        self.blocs[bloc.id] = b
        self._contenu(b.corps, bloc)

    def _contenu(self, cadre, bloc: pn.Bloc) -> None:
        """Le dedans d'un bloc, sans son en-tête.

        Séparé du pli parce que l'onglet Modèle pose le même contenu SANS
        pli : le cerveau y est choisi dans une liste, et l'envelopper d'un
        repliable ferait replier le seul bloc de la page.
        """
        if bloc.etat in ("grise", "en_panne"):
            # Un bloc grisé montre son motif et RIEN d'autre : offrir des
            # réglages à un mod qui ne peut pas tourner, c'est promettre
            # qu'ils serviront.
            ttk.Label(cadre, text=bloc.motif, style="Erreur.TLabel",
                      wraplength=560).pack(anchor="w", pady=4)
            return
        if bloc.droits:
            self._titre(cadre, "Ce qu'il a le droit de faire")
            for ligne in bloc.droits:
                self._ligne(cadre, ligne)
        if bloc.politiques:
            self._titre(cadre, "Ce qu'il fait remonter, et comment")
            for ligne in bloc.politiques:
                self._ligne(cadre, ligne)
        if bloc.outils_confidentiels:
            # SOUS les politiques de genre, parce que c'est leur affinage :
            # la ligne du dessus règle tout le « texte » du mod, ces cases-ci
            # distinguent l'outil qui lit le presse-papier de celui qui lit un
            # titre de fenêtre. Les mettre ailleurs ferait deux endroits sans
            # rapport visible pour un seul sujet.
            self._titre(cadre, "Outil par outil")
            for champ in bloc.outils_confidentiels:
                self._champ(cadre, champ)
        if bloc.champs:
            if bloc.droits or bloc.politiques or bloc.outils_confidentiels:
                self._titre(cadre, "Réglages")
            for champ in bloc.champs:
                self._champ(cadre, champ)
        if bloc.avances and bloc.tout_fin:
            # UN GROUPE ENTIÈREMENT FIN N'A PAS DE SOUS-PLI. « Écoute fine »
            # n'a que des valeurs qui se mesurent : lui en fabriquer un
            # donnait un repliable DANS un repliable, deux clics pour arriver
            # à ce que le titre annonçait déjà, et une ligne « ⚙ Réglages
            # fins » sous un bloc qui ne contient que cela. La roue monte au
            # titre du groupe (voir `_bloc`), et le contenu tombe ici.
            for champ in bloc.avances:
                self._champ(cadre, champ)
        elif bloc.avances:
            # Ce qui se MESURE, dans un pli à part. L'archive en faisait un
            # onglet entier (« Barge-in ») ; le mettre à côté de ce qu'il
            # affine vaut mieux, et le replier évite qu'on l'ouvre par
            # inadvertance.
            fin = BlocRepliable(cadre, "⚙  Réglages fins", ouvert=False,
                                sous_titre=f"{len(bloc.avances)} valeurs qui "
                                           "se mesurent")
            fin.pack(fill="x", pady=(8, 2))
            self.blocs[bloc.id + ".avances"] = fin
            for champ in bloc.avances:
                self._champ(fin.corps, champ)

    # ------------------------------------------------------------------
    # L'onglet Modèle : UN cerveau, choisi dans une liste
    # ------------------------------------------------------------------
    def _cerveau(self, cadre) -> None:
        """Le connecteur se CHOISIT, et le choix vaut branchement.

        Il s'affichait comme les MCP : un bloc repliable par connecteur, avec
        sa case à cocher. Deux cases se laissaient donc cocher pour un poste
        qui n'a qu'un cerveau, et il fallait déplier chacune pour savoir
        laquelle. La liste dit l'état d'un coup d'œil et rend l'ambiguïté
        impossible : choisir l'un, c'est débrancher l'autre.

        Et l'on ne montre les réglages QUE du cerveau choisi — c'est aussi ce
        que la dérivation déclare (§ 11.2, invariant 1) : les champs d'un
        connecteur qu'on ne voit pas ne sont pas collectés, donc pas écrasés.
        """
        blocs = self.panneau.onglet(pn.MODELE)
        # UN BLOC DU CORPS N'EST PAS UN CERVEAU, et `decochable` les sépare —
        # c'est déjà la règle du panneau (`panneau.construire`). Cet écran
        # était le seul à ne pas l'appliquer, et il le payait deux fois :
        # « Ce que le corps dit au modèle » se proposait dans la liste comme
        # s'il était un connecteur, et surtout, comme il est TOUJOURS actif et
        # arrive EN PREMIER, le `next(... if b.actif)` l'attrapait lui plutôt
        # que le cerveau branché.
        #
        # Le défaut se voyait à l'usage sans se comprendre : on choisissait un
        # cerveau, la configuration s'écrivait bel et bien, puis `_batir()`
        # reconstruisait et la liste se recalait sur le bloc du corps. Les
        # réglages du connecteur n'apparaissaient jamais. À l'écran, « rien ne
        # se passe » — le pire des symptômes, puisqu'il ne désigne rien.
        connecteurs = [b for b in blocs if b.decochable]
        du_corps = [b for b in blocs if not b.decochable]

        if not connecteurs:
            ttk.Label(cadre, text="Aucun connecteur n'a été trouvé dans "
                                  "AIConnector/. Sans cerveau, les services "
                                  "cochés n'ont personne à servir.",
                      style="Alerte.TLabel", wraplength=640,
                      justify="left").pack(anchor="w", pady=6)
            for bloc in du_corps:
                self._bloc(cadre, bloc)
            return

        etiquettes = _etiquettes(connecteurs)
        choisi = next((b for b in connecteurs if b.actif), None)

        f = ttk.Frame(cadre)
        f.pack(fill="x", pady=(2, 4))
        ttk.Label(f, text="Cerveau", width=16, anchor="w").pack(side="left")
        courant = next((e for e, b in etiquettes.items() if b is choisi),
                       AUCUN_CERVEAU)
        v = tk.StringVar(value=courant)
        combo = ttk.Combobox(f, textvariable=v, state="readonly", width=42,
                             values=[AUCUN_CERVEAU] + list(etiquettes))
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>",
                   lambda _e: self._choisir_cerveau(etiquettes, v.get()))
        ttk.Label(cadre, text="Un seul cerveau parle à la fois. En choisir un "
                              "débranche l'autre ; « aucun » laisse "
                              "l'application marcher sans modèle — la voix, "
                              "les captures et le presse-papier continuent.",
                  style="Faible.TLabel", wraplength=640,
                  justify="left").pack(anchor="w", pady=(0, 8))

        if choisi is not None:
            self._titre(cadre, f"Réglages de « {choisi.titre} »")
            self._contenu(cadre, choisi)

        # LES RÉGLAGES DU CORPS SE POSENT QUOI QU'IL ARRIVE. Ils ne dépendent
        # d'aucun connecteur — ce que le corps dit au modèle vaut pour tous —
        # et les faire disparaître avec le cerveau les rendait inatteignables
        # dès qu'on choisissait « aucun ».
        for bloc in du_corps:
            self._bloc(cadre, bloc)

    def _choisir_cerveau(self, etiquettes: dict, etiquette: str) -> None:
        if self._sur_cerveau is None:
            return
        bloc = etiquettes.get(etiquette)
        try:
            self._sur_cerveau(bloc.id if bloc is not None else None)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🧠 choix du cerveau : %s", e)

    # ------------------------------------------------------------------
    @staticmethod
    def _titre(cadre, texte: str) -> None:
        ttk.Label(cadre, text=texte,
                  style="Section.TLabel").pack(anchor="w", pady=(10, 3))

    def _ligne(self, cadre, ligne: pn.Ligne) -> None:
        f = ttk.Frame(cadre)
        f.pack(fill="x", pady=1)
        v = tk.StringVar(value=str(ligne.valeur))
        self._vars[ligne.chemin] = v
        ttk.Label(f, text=ligne.libelle,
                  width=max(LARGEUR_ETIQUETTE, len(ligne.libelle) + 1),
                  anchor="w").pack(side="left")
        ttk.Combobox(f, textvariable=v, values=list(ligne.choix), width=18,
                     state="readonly").pack(side="left")
        if ligne.risque:
            ttk.Label(f, text=f"  ({ligne.risque})",
                      style="Faible.TLabel").pack(side="left")
        # LA MARQUE D'UN « TOUJOURS », posée ici et pas dans le panneau : elle
        # change en cours de séance, à chaque accord donné ou retiré, alors que
        # le panneau est dérivé une fois. La calculer à la dérivation aurait
        # obligé à tout reconstruire pour la voir bouger — et reconstruire
        # efface les modifications non enregistrées des autres champs.
        m = ttk.Label(f, text="", style="Faible.TLabel")
        m.pack(side="left")
        self._marques[ligne.chemin] = m
        self._peindre_marque(ligne.chemin)
        if ligne.aide:
            ttk.Label(cadre, text="   " + ligne.aide,
                      style="Faible.TLabel", wraplength=620).pack(anchor="w")

    def _peindre_marque(self, chemin: str) -> None:
        """Dit d'OÙ vient la valeur — posée à la main, ou par un « Toujours ».

        Les deux se ressemblent exactement dans la liste déroulante, et un
        « Enregistrer » cliqué pour tout autre chose persisterait le
        blanc-seing sur le disque sans que rien ne l'ait signalé.
        """
        etiquette = self._marques.get(chemin)
        if etiquette is None:
            return
        pose = False
        if self.memoire is not None:
            try:
                pose = bool(self.memoire.pose_par_toujours(chemin))
            except Exception:                                 # noqa: BLE001
                pose = False
        try:
            etiquette.configure(
                text="  🔓 posé par un « Toujours » — non enregistré"
                     if pose else "")
        except Exception:                                     # noqa: BLE001
            pass

    def refleter(self, chemin: str, valeur) -> None:
        """Met à jour UNE ligne, sans reconstruire l'onglet. **Fil d'interface.**

        Reconstruire relirait la configuration et **effacerait les
        modifications non enregistrées** que l'utilisateur a faites ailleurs :
        il répond « Toujours » à une question, et le seuil de micro qu'il
        venait de régler revient à sa valeur d'avant sans un mot.
        """
        v = self._vars.get(chemin)
        if v is not None:
            try:
                v.set(str(valeur))
            except Exception:                                 # noqa: BLE001
                pass
        self._peindre_marque(chemin)

    def _marquer_absence(self, champ: pn.Champ) -> None:
        """Colle « absent du poste » à côté de la valeur, ou l'enlève.

        Ne lève jamais : une étiquette est du confort, et la faire tomber
        emporterait le rendu de tout l'onglet avec elle.
        """
        etiquette = self._alertes.get(champ.chemin)
        if etiquette is None:
            return
        try:
            etiquette.configure(
                text="⚠ absent du poste" if getattr(champ, "absent", False)
                else "")
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🖥️  %s : marque d'absence (%s)", champ.cle, e)

    def _champ(self, cadre, champ: pn.Champ) -> None:
        marque = MARQUE_REGIME.get(champ.regime, "")
        etiquette = f"{champ.libelle} {marque}".strip()

        if champ.type == "jauge":
            self._jauge(cadre, champ, etiquette)
            return
        if champ.type == "booleen":
            # LE LIBELLÉ À DROITE DE LA CASE. Dans la colonne de gauche, une
            # case à cocher flottait à trente-quatre caractères de son texte,
            # et l'on ne savait plus laquelle allait avec lequel. C'est la
            # disposition de l'archive, et elle rend la ligne au libellé.
            v = tk.BooleanVar(value=bool(champ.valeur))
            case = ttk.Checkbutton(cadre, text=etiquette, variable=v)
            # GRISÉE, MAIS TOUJOURS LÀ, ET TOUJOURS À SA VALEUR ENREGISTRÉE.
            #
            # On ne la retire pas de l'écran : disparue, elle ferait croire que
            # le réglage n'existe pas, et l'utilisateur chercherait. On ne la
            # décoche pas non plus — ce serait écrire dans la configuration au
            # nom de quelqu'un qui n'a rien demandé, et le réglage reviendrait
            # faux au prochain « Enregistrer ». Le motif est dans l'aide, sous
            # la case (`griser_sans_capacite`).
            if getattr(champ, "grise", False):
                try:
                    case.state(["disabled"])
                except Exception as e:                        # noqa: BLE001
                    self.journal.debug("🖥️  %s : grisage (%s)", champ.cle, e)
            case.pack(anchor="w", pady=1)
            self._vars[champ.chemin] = v
            self._aide(cadre, champ)
            return

        # UN LIBELLÉ TROP LONG PASSE À LA LIGNE, de lui-même. `width=34` est une
        # largeur EXACTE en caractères : Tk tronque ce qui dépasse, et
        # « Presse-papier : ramassage et confidentialité » s'affichait
        # « …et confident ». Un réglage dont on ne lit pas le nom ne se règle
        # pas, et rien à l'écran ne disait qu'il manquait un mot.
        if champ.large or len(etiquette) > LARGEUR_ETIQUETTE:
            # Le libellé AU-DESSUS, le widget sur toute la largeur.
            ttk.Label(cadre, text=etiquette).pack(anchor="w", pady=(6, 1))
            f = ttk.Frame(cadre)
            f.pack(fill="x")
        else:
            f = ttk.Frame(cadre)
            f.pack(fill="x", pady=1)
            ttk.Label(f, text=etiquette, width=LARGEUR_ETIQUETTE,
                      anchor="w").pack(side="left")

        if champ.type == "radio":
            # DES BOUTONS RADIO, et non une liste déroulante, quand les choix
            # sont peu nombreux et qu'ils S'EXCLUENT. « Haut-parleur / Casque /
            # Auto » se lit d'un coup d'œil ; dans une liste fermée, on ne voit
            # que celui qui est retenu, et l'on ignore qu'il y en avait
            # d'autres — donc qu'on pouvait corriger une détection fausse.
            v = tk.StringVar(value=str(champ.valeur or ""))
            for option in (champ.options or ()):
                ttk.Radiobutton(f, text=str(option), value=str(option),
                                variable=v).pack(side="left", padx=(0, 12))
            self._vars[champ.chemin] = v
            self._aide(cadre, champ)
            return

        if champ.type == "choix":
            # Un champ dynamique non relevé montre son ATTENTE — qui n'est pas
            # une valeur, et que la collecte refuse d'enregistrer (§ 6.5).
            valeur = champ.valeur
            if champ.en_attente and not valeur:
                valeur = champ.attente
            v = tk.StringVar(value=str(valeur or ""))
            combo = ttk.Combobox(f, textvariable=v, values=list(champ.options),
                                 width=24,
                                 state="readonly" if champ.options else "normal")
            if champ.dynamique:
                # LA LISTE SE REFAIT À L'OUVERTURE. Un micro se branche et se
                # débranche pendant qu'on regarde l'onglet ; une liste figée au
                # montage propose alors des appareils partis et cache ceux qui
                # viennent d'arriver. `postcommand` s'exécute juste avant que
                # le déroulé s'affiche, donc au seul moment qui compte.
                combo.configure(postcommand=lambda c=champ: self._rafraichir(c))
            combo.pack(side="left", fill="x", expand=bool(champ.large))
            self._combos[champ.chemin] = combo
            if champ.dynamique:
                ttk.Button(f, text="⟳", width=3,
                           command=lambda c=champ: self._rafraichir(c)
                           ).pack(side="left", padx=2)
            # LE DÉROULÉ FERMÉ NE DIT PAS S'IL Y A QUELQUE CHOSE DERRIÈRE.
            #
            # Un réglage introuvable reste AFFICHÉ — le retirer serait le
            # perdre — mais la ligne se lit alors exactement comme celle d'un
            # modèle en place : `models/whisper-fast-turbo`, l'air parfaitement
            # normal, et il faut dérouler la liste pour découvrir qu'il n'y est
            # pas. L'aide, sous le champ, arrive trop tard : on ne la lit que
            # lorsqu'on cherche déjà.
            #
            # L'étiquette est donc COLLÉE à la valeur, et elle vit : le ⟳ la
            # pose ou la retire selon ce qui est sur le disque à cet instant.
            alerte = ttk.Label(f, text="", style="Alerte.TLabel")
            alerte.pack(side="left", padx=(6, 0))
            self._alertes[champ.chemin] = alerte
            self._marquer_absence(champ)
            if champ.essayable:
                # L'ESSAI PORTE SUR CE QUI EST AFFICHÉ, pas sur le fichier :
                # c'est au moment où l'on vient de changer d'appareil qu'on
                # veut savoir s'il marche, et non au démarrage suivant après
                # avoir enregistré. D'où la valeur lue dans la variable du
                # widget, et pas dans la configuration.
                ttk.Button(f, text="▶", width=3,
                           command=lambda c=champ, var=v: self._essayer(c, var)
                           ).pack(side="left", padx=(0, 2))
        elif champ.type == "secret":
            # Aucune valeur : il n'est pas dans le fichier, et en montrer une
            # ferait croire qu'on en tient une (§ 11.3).
            v = tk.StringVar(value="")
            ttk.Entry(f, textvariable=v, show="•", width=26).pack(side="left")
            ttk.Label(f, text=" (demandé à l'usage, jamais écrit)",
                      style="Faible.TLabel").pack(side="left")
        elif champ.type in ("entier", "decimal"):
            v = tk.StringVar(value="" if champ.valeur is None
                             else str(champ.valeur))
            ttk.Entry(f, textvariable=v, width=12).pack(side="left")
        elif champ.type in ("chemin", "dossier"):
            # Un chemin se PARCOURT. Le taper à la main est le meilleur moyen
            # d'obtenir un réglage qui a l'air juste et ne désigne rien.
            v = tk.StringVar(value="" if champ.valeur is None
                             else str(champ.valeur))
            ttk.Entry(f, textvariable=v, width=34).pack(side="left")
            ttk.Button(f, text="…", width=3, style="Barre.TButton",
                       command=lambda c=champ, var=v: self._parcourir(c, var)
                       ).pack(side="left", padx=2)
        elif champ.type == "memoire":
            # Ni saisie, ni bouton : proposer « Régler… » pour un souvenir
            # ferait chercher ici un écran qui est ailleurs. On MONTRE ce qui
            # est retenu, et l'aide dit où cela se règle.
            ttk.Label(f, text=_resume_table(champ.valeur) or "rien encore",
                      style="Faible.TLabel").pack(side="left")
            if champ.aide:
                ttk.Label(cadre, text="   " + champ.aide, style="Faible.TLabel",
                          wraplength=620).pack(anchor="w")
            return
        elif champ.type == "liste":
            # Une table imbriquée ne se règle pas dans un champ de saisie, et
            # surtout elle N'EST PAS COLLECTÉE ICI : la faire passer par la
            # ligne générique écrivait son `str()` par-dessus la table, et les
            # réglages de confidentialité repartaient aux défauts au
            # rechargement, sans un mot.
            # LE BOUTON DIT CE QU'IL FAIT. Une table adossée à un fichier
            # qui n'existe pas encore ne se « règle » pas : elle se crée.
            # « Régler… » se lisait comme « éditer les comptes », et le
            # geste de création — qui était pourtant derrière ce même
            # bouton — restait introuvable.
            ttk.Button(f, text=champ.action or "Régler…",
                       style="Barre.TButton",
                       command=lambda c=champ: self._editer(c)).pack(side="left")
            ttk.Label(f, text=("  (aucun fichier à cet emplacement — "
                               "le bouton le crée)" if champ.a_creer
                               else f"  ({_resume_table(champ.valeur)})"),
                      style="Faible.TLabel").pack(side="left")
            return
        else:
            v = tk.StringVar(value="" if champ.valeur is None
                             else str(champ.valeur))
            ttk.Entry(f, textvariable=v, width=40).pack(
                side="left", fill="x", expand=bool(champ.large))

        self._vars[champ.chemin] = v
        self._aide(cadre, champ)

    def _aide(self, cadre, champ: pn.Champ) -> None:
        """L'aide, et le RÉGIME. Un réglage qui n'agira qu'au redémarrage doit
        le dire, sinon on le croit appliqué (§ 11.2, invariant 3)."""
        bulle = champ.aide
        if champ.regime != cf.VIF:
            bulle = (bulle + "  " if bulle else "") + \
                f"[{AIDE_REGIME.get(champ.regime, '')}]"
        if bulle:
            ttk.Label(cadre, text="   " + bulle,
                      style="Faible.TLabel", wraplength=620).pack(anchor="w")

    # ------------------------------------------------------------------
    def _jauge(self, cadre, champ: pn.Champ, etiquette: str) -> None:
        """Un seuil qui se règle EN REGARDANT — le curseur, le chiffre, le
        niveau réel du micro et le repère, dans le même cadre.

        Saisi à l'aveugle dans une case, « -55 » était le même chiffre pour
        tout le monde, et il ne veut rien dire tant qu'on n'a pas vu le bruit
        de fond de sa propre pièce. C'est la disposition de l'archive, et c'est
        elle qui rendait le réglage faisable sans démarrer d'outil à part.
        """
        if champ.maxi <= champ.mini:
            # Une jauge sans bornes déclarées prendrait celles du dataclass —
            # 0 à 1 — et donnerait un curseur muet qui ne dit pas pourquoi.
            # On le RAMÈNE à une saisie plutôt que d'offrir un réglage inerte.
            self.journal.warning("🖥️  %s : jauge sans bornes (mini=%s, "
                                 "maxi=%s) — rendue en saisie", champ.cle,
                                 champ.mini, champ.maxi)
            f = ttk.Frame(cadre)
            f.pack(fill="x", pady=1)
            ttk.Label(f, text=etiquette, width=34, anchor="w").pack(side="left")
            v = tk.StringVar(value="" if champ.valeur is None
                             else str(champ.valeur))
            ttk.Entry(f, textvariable=v, width=12).pack(side="left")
            self._vars[champ.chemin] = v
            self._aide(cadre, champ)
            return

        f = ttk.LabelFrame(cadre, text=f" {etiquette} ", padding=(8, 4, 8, 6))
        f.pack(fill="x", pady=(8, 4))
        depart = champ.valeur if champ.valeur is not None else champ.mini
        try:
            depart = float(depart)
        except (TypeError, ValueError):
            depart = float(champ.mini)
        v = tk.DoubleVar(value=depart)
        self._vars[champ.chemin] = v

        ligne = ttk.Frame(f)
        ligne.pack(fill="x")
        lecture = ttk.Label(ligne, text=f"{depart:.0f} dB", width=8,
                            anchor="e", style="Faible.TLabel")
        vu = Vumetre(f, v)
        curseur = ttk.Scale(ligne, from_=champ.mini, to=champ.maxi,
                            variable=v, orient="horizontal")
        # Le repère du vumètre SUIT le curseur pendant qu'on le tire : le voir
        # bouger sous le niveau est tout l'intérêt du réglage.
        curseur.configure(command=lambda _x, l=lecture, m=vu, var=v:
                          (l.configure(text=f"{var.get():.0f} dB"), m.peindre()))
        curseur.pack(side="left", fill="x", expand=True)
        lecture.pack(side="left", padx=(8, 0))
        vu.pack(fill="x", pady=(4, 0))
        self._jauges[champ.chemin] = vu
        self._aide(f, champ)

    def niveau(self, db) -> None:
        """Le niveau du micro, poussé par la fenêtre. `None` = pas de session.

        Rien ici ne va CHERCHER le niveau : le rendu ne connaît ni la chaîne
        vocale ni le micro, et c'est ce qui lui permet de se monter sans qu'un
        seul modèle soit chargé.
        """
        for vu in self._jauges.values():
            try:
                vu.niveau(db)
            except Exception:                                 # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    def _editer(self, champ: pn.Champ) -> None:
        """Ouvre l'éditeur d'une table. Absent, il le DIT.

        Une table sans éditeur est un réglage qui ne peut pas se régler
        (invariant 7). Tant qu'il n'existe pas, mieux vaut l'annoncer que
        d'offrir un champ de saisie qui détruirait la table.
        """
        if self._sur_editer is None:
            self.journal.info("🖥️  « %s » n'a pas encore d'éditeur — la table "
                              "reste telle quelle, elle n'est pas écrasée",
                              champ.libelle)
            return
        try:
            self._sur_editer(champ)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🖥️  éditeur de « %s » : %s", champ.cle, e)

    def _parcourir(self, champ: pn.Champ, var: tk.Variable) -> None:
        """Le bouton « … » d'un chemin. Rend un chemin RELATIF à la racine.

        Un chemin absolu marche jusqu'au jour où l'on déplace l'installation
        (§ 11.2) ; la migration passe son temps à les réécrire, autant ne pas
        en fabriquer de neufs.
        """
        from tkinter import filedialog
        depart = str(var.get() or "")
        if champ.type == "dossier":
            choisi = filedialog.askdirectory(title=champ.libelle,
                                             initialdir=depart or ".")
        else:
            choisi = filedialog.askopenfilename(title=champ.libelle,
                                                initialdir=depart or ".")
        if not choisi:
            return
        try:
            racine = Path(self._racine).resolve()
            var.set(str(Path(choisi).resolve().relative_to(racine)
                        ).replace("\\", "/"))
        except (ValueError, OSError):
            # Hors de l'installation : on GARDE l'absolu. Fabriquer un relatif
            # qui pointe ailleurs serait pire que de ne rien simplifier.
            var.set(choisi)

    def _basculer(self, ident: str) -> None:
        if self._sur_bascule is None:
            return
        try:
            self._sur_bascule(ident)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🖥️  bascule de %s : %s", ident, e)

    def _essayer(self, champ: pn.Champ, var) -> None:
        """Le bouton ▶ — essayer l'appareil AFFICHÉ, avant d'enregistrer."""
        if self._sur_essai is None:
            return
        try:
            self._sur_essai(champ, str(var.get() or ""))
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🖥️  %s : l'essai a échoué (%s)",
                                 champ.cle, e)

    def poser_valeur(self, chemin: str, valeur) -> None:
        """Une valeur apprise à chaud par un module (`maj_parametre`). **Fil
        Tk.**

        Sans ce geste, le champ affichait encore l'ANCIENNE valeur — celle du
        montage — et « Enregistrer », qui collecte ce qui est affiché, la
        recopiait par-dessus celle que le module venait d'apprendre. Mesuré :
        la liste des assistants relevée en séance, perdue à la sauvegarde.
        """
        var = self._vars.get(chemin)
        if var is None:
            return
        try:
            var.set(valeur)
        except Exception:                                     # noqa: BLE001
            try:
                var.set("" if valeur is None else str(valeur))
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🖥️  %s : valeur non posée (%s)", chemin, e)

    def poser_options(self, chemin: str, options: list, courant=None) -> None:
        """Une liste apprise À CHAUD par un module — § 6.5. **Fil Tk.**

        Le pendant de `_rafraichir` sans relevé : le module a déjà relevé (les
        assistants de la console, à l'ouverture) et le corps la lui fait
        montrer. Même règle : la liste se repeint, la valeur ne s'écrase que
        si elle est vide ou n'affiche que son libellé d'attente.
        """
        champ = next((c for c in self.panneau.champs() if c.chemin == chemin),
                     None)
        if champ is None or not options:
            return
        champ.options = list(options)
        combo = self._combos.get(chemin)
        if combo is not None:
            try:
                combo.configure(values=list(options), state="readonly")
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🖥️  %s : liste non posée (%s)", chemin, e)
        self._marquer_absence(champ)
        var = self._vars.get(chemin)
        if var is None or not courant:
            return
        try:
            tenu = str(var.get() or "").strip()
        except Exception:                                     # noqa: BLE001
            return
        if tenu and tenu != champ.attente:
            return
        var.set(courant)

    def _rafraichir(self, champ: pn.Champ) -> None:
        """Le bouton ⟳ d'un champ dynamique — § 6.5.

        Un relevé qui ÉCHOUE s'annonce : un relevé silencieux ressemble
        exactement à un relevé qui n'a pas eu lieu.

        **UN RELEVÉ NE CHANGE JAMAIS UN RÉGLAGE**, il montre ce qu'on peut
        choisir. `core/modeles.py` écrit la règle en toutes lettres ; c'est ici
        qu'elle était violée, et cela a coûté des réglages à l'utilisateur.

        Cette méthode est aussi le `postcommand` de la liste déroulante : elle
        part au seul fait d'OUVRIR le menu, avant qu'on ait rien choisi.
        `peripheriques.rafraichir()` rend en second membre l'appareil PAR
        DÉFAUT DU SYSTÈME — dérouler « Sortie » pour la lire posait donc les
        haut-parleurs Realtek à la place du ReSpeaker qu'on avait réglé. Rien
        ne le disait : on refermait la liste sans y toucher, on enregistrait
        UN AUTRE réglage dans un autre onglet, et « Enregistrer » écrivait
        l'appareil du système par-dessus le sien. C'est le symptôme rapporté —
        « mes sauvegardes passent, mais je perds d'autres paramètres » — et il
        a effacé `core.output_device_name` dans le fichier vivant.

        On n'adopte donc le relevé que là où il n'écrase RIEN : un champ vide,
        ou qui n'affiche que son libellé d'attente. « Ce que le système
        utiliserait » est un bon premier remplissage ; ce n'est jamais une
        raison de défaire un choix.
        """
        if self._sur_rafraichir is None:
            return
        try:
            options, courant = self._sur_rafraichir(champ) or ([], None)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🖥️  %s : le relevé a échoué (%s)",
                                 champ.cle, e)
            return
        if not options:
            # LA MARQUE SE REPEINT QUAND MÊME. Un relevé vide est justement le
            # cas où le champ affiche une valeur que rien ne propose : sortir
            # d'ici sans repeindre laissait l'étiquette dans l'état du montage,
            # donc absente au moment où elle sert le plus.
            self._marquer_absence(champ)
            self.journal.info("🖥️  %s : le relevé n'a rien rendu", champ.cle)
            return
        champ.options = list(options)
        # ET LE WIDGET. Mettre à jour le champ sans toucher à la liste
        # déroulante donnait exactement le symptôme observé : la valeur
        # courante apparaissait, et le menu restait vide.
        combo = self._combos.get(champ.chemin)
        if combo is not None:
            try:
                combo.configure(values=list(options), state="readonly")
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🖥️  %s : liste non posée (%s)",
                                   champ.cle, e)
        # L'ÉTIQUETTE SUIT LE RELEVÉ. Poser le dossier manquant puis cliquer ⟳
        # doit la faire disparaître — une alerte qui reste après la correction
        # apprend à ne plus la lire.
        self._marquer_absence(champ)
        var = self._vars.get(champ.chemin)
        if var is None or not courant:
            return
        try:
            tenu = str(var.get() or "").strip()
        except Exception:                                     # noqa: BLE001
            # Illisible ⇒ on ne touche à rien. Poser le défaut du système
            # par-dessus une valeur qu'on n'a pas su lire serait exactement
            # l'écrasement qu'on vient d'interdire.
            return
        if tenu and tenu != champ.attente:
            return
        var.set(courant)


def _etiquettes(blocs) -> dict:
    """{libellé affiché: bloc}, dans l'ordre. Un grisé le DIT dans sa ligne.

    Deux connecteurs de même titre sont désambiguïsés par leur id : les voir
    deux fois sous le même nom ferait choisir au hasard lequel se branche.
    """
    comptes: dict[str, int] = {}
    for b in blocs:
        comptes[b.titre] = comptes.get(b.titre, 0) + 1
    out = {}
    for b in blocs:
        libelle = b.titre if comptes[b.titre] == 1 else f"{b.titre} ({b.id})"
        if b.etat in ("grise", "en_panne"):
            libelle += "  ⛔ ne peut pas tourner ici"
        out[libelle] = b
    return out


def _resume_table(valeur) -> str:
    """De quoi savoir, d'un coup d'œil, si la table est réglée."""
    if isinstance(valeur, dict) and valeur:
        return ", ".join(sorted(valeur)[:3]) + ("…" if len(valeur) > 3 else "")
    return "non réglée"


def _espace(bloc: pn.Bloc) -> str:
    return "ai" if bloc.onglet == pn.MODELE else "mcp"


__all__ = ["RenduPanneau", "BlocRepliable", "Vumetre", "MARQUE_REGIME",
           "AIDE_REGIME", "AUCUN_CERVEAU"]
