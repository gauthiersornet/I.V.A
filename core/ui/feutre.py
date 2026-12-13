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
"""LE FEUTRE — la fenêtre qui masque du texte avant qu'il ne sorte. § 5.2.

On passe le feutre sur ce qui ne doit pas sortir du poste. Ce qu'on VOIT
noirci est exactement ce qui sera remplacé : le texte affiché EST l'aperçu, ce
qui dispense d'un second écran de vérification que personne ne lit.

**Les réglages sont ICI, et pas dans l'onglet.** C'est la décision qui gouverne
tout le fichier. Masquer un nom propre qui revient dix fois dans un compte
rendu et masquer un identifiant isolé dans un tableau n'appellent pas les mêmes
choix ; garder la même chaîne de remplacement partout conserve le texte
lisible, en tirer une différente à chaque fois empêche de recouper. Le bon
réglage dépend de ce qu'on a sous les yeux. Le figer dans un onglet obligerait
à sortir de la fenêtre, à le changer, à revenir — c'est-à-dire à ne jamais le
changer. La configuration n'en garde que la MÉMOIRE, reprise au prochain coup.

**Deux sorties, et pas trois.** ✓ Envoyer caviardé, ✗ Rejeter. La version
archivée offrait « Envoyer tel quel » ; ce choix appartient désormais à la
QUESTION d'embarquement, en amont (§ 5.2). L'offrir de nouveau ici permettrait
de sortir d'un mode `confidentialiser` par la porte qu'il vient de fermer.

**Fermer la fenêtre REJETTE.** Sur un outil de confidentialité, la sortie par
défaut ne peut pas être l'envoi.

Elle n'est PAS modale au sens Tk : elle ne fait pas attendre le fil
d'interface. C'est le fil de travail qui attend, dans `core/ui/requetes.py`.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core.sas.outils import caviardage_texte as cav
from core.ui import theme as th

logger = logging.getLogger("core.ui.feutre")

LARGEUR, HAUTEUR = 92, 22          # en caractères — un compte rendu s'y lit

FEUTRE = "#000000"
FEUTRE_TEXTE = "#000000"           # le mot disparaît DANS le trait
JUMEAU = "#3a3f45"

# Les quatre décisions, dans l'ordre où on se les pose : que remplace-t-on, et
# par quoi. Chacune porte sa raison — un menu d'options dont on ne sait pas
# laquelle protège se règle une fois au hasard.
OPTIONS = (
    ("toutes_occurrences", "Masquer AUSSI les autres occurrences du mot",
     "Un nom revient dix fois dans un compte rendu : le masquer une seule "
     "fois ne protège rien."),
    ("ignorer_casse", "… sans tenir compte de la casse ni des accents",
     "« Toto », « TOTO » et « toto » sont la même personne. Décoché, seule la "
     "forme exacte est masquée."),
    ("meme_chaine", "La MÊME chaîne pour toutes les occurrences",
     "Coché : on garde l'information « c'est le même », donc le texte reste "
     "compréhensible. Décoché : chaque occurrence reçoit une chaîne "
     "différente, ce qui empêche de les recouper — mais rend le texte moins "
     "lisible."),
    ("garder_longueur", "Garder la longueur du mot d'origine",
     "Coché : la mise en page est préservée, mais la longueur du mot masqué "
     "reste devinable. Décoché : la longueur ne dit plus rien."),
)


class FenetreFeutre(tk.Toplevel):
    """Le feutre, et l'édition à la main."""

    def __init__(self, master, texte: str,
                 reglages: Optional[cav.Reglages] = None,
                 consigne: str = "",
                 repondre: Optional[Callable] = None,
                 retenir: Optional[Callable] = None):
        super().__init__(master)
        self.title("Confidentialité — caviarder avant l'envoi")
        self.configure(bg=th.BG)
        self.original = texte or ""
        self._repondre = repondre or (lambda _v: None)
        self._retenir_reglages = retenir
        self._choisis: set = set()
        self._survoles: set = set()
        self._glisse = False
        self._survole_courant = None
        self._vises = 0
        self._repondu = False

        reglages = reglages or cav.Reglages()
        self.vars = {champ: tk.BooleanVar(value=getattr(reglages, champ))
                     for champ, _l, _a in OPTIONS}
        self.mode = tk.StringVar(value=reglages.mode)

        haut = ttk.Frame(self, padding=(10, 8, 10, 2))
        haut.pack(fill="x")
        for m in cav.MODES:
            ttk.Radiobutton(haut, text=cav.LIBELLES_MODES[m], value=m,
                            variable=self.mode, command=self._changer_mode
                            ).pack(side="left", padx=(0, 14))

        ttk.Label(self, text=(consigne or "Passe le feutre sur ce qui ne doit "
                                          "pas sortir du poste."),
                  style="Faible.TLabel", wraplength=760,
                  justify="left").pack(anchor="w", padx=12)

        # ------------------------------------------------------------------
        # LES SORTIES SE RÉSERVENT AVANT LA ZONE — même défaut que l'éditeur
        # d'image, même remède.
        # ------------------------------------------------------------------
        # `pack` empile dans l'ordre des appels, et quand la fenêtre demande
        # plus de hauteur que l'écran n'en offre, ce sont les DERNIERS empilés
        # qui sont rognés. La zone de texte venait avant, avec `expand=True` :
        # elle réclamait toute la place disponible, et les deux boutons —
        # empilés en dernier — passaient sous le bord de l'écran.
        #
        # Mesuré : 684 px de fenêtre avec une consigne courte, 764 px avec une
        # consigne de trois lignes. Trente-six pixels de marge séparaient le
        # cas qui marche du cas qui ne marche pas, et rien ne le disait.
        #
        # C'EST LE PIRE ÉCRAN OÙ PERDRE SES BOUTONS. On y montre un texte
        # qu'on s'apprête à envoyer au modèle, et le seul geste qui reste est
        # la croix — donc renoncer. On ne peut plus ni valider le caviardage ni
        # le refuser explicitement : l'écran demande une décision qu'il rend
        # inatteignable, et l'on conclut que le feutre ne marche pas.
        #
        # Empilées en `side="bottom"` AVANT la zone, les sorties ont leur place
        # réservée ; la zone prend ce qui reste. L'ordre visuel est inchangé :
        # en `bottom`, chaque nouvelle venue se pose AU-DESSUS de la
        # précédente, donc barre puis compte puis options rendent bien
        # options / compte / barre de haut en bas.
        barre = ttk.Frame(self, padding=12)
        barre.pack(side="bottom", fill="x")
        ttk.Button(barre, text="✗ Rejeter — ne rien transmettre",
                   command=self._rejeter).pack(side="left")
        ttk.Button(barre, text="✓ Envoyer caviardé",
                   command=self._envoyer).pack(side="right")

        self.compte = ttk.Label(self, text="", style="Faible.TLabel")
        self.compte.pack(side="bottom", fill="x", padx=12, pady=(6, 0))

        # L'AIDE SE DEMANDE, ELLE NE S'ÉTALE PAS. Chaque option portait son
        # paragraphe sous la case : la fenêtre grandissait à proportion du
        # nombre d'options, et c'est cette hauteur qui poussait les boutons
        # sous le bord de l'écran. Le titre reste lisible, l'explication vient
        # au survol — rien n'est perdu, et la fenêtre cesse de dépendre de la
        # longueur des textes.
        opts = ttk.Frame(self, padding=(12, 0))
        opts.pack(side="bottom", fill="x")
        for champ, libelle, aide in OPTIONS:
            case = ttk.Checkbutton(opts, text=libelle,
                                   variable=self.vars[champ],
                                   command=self._retenir)
            case.pack(anchor="w")
            th.infobulle(case, aide, largeur=520)

        self.zone = th.zone_texte(self, width=LARGEUR, height=HAUTEUR,
                                  wrap="word")
        self.zone.pack(fill="both", expand=True, padx=12, pady=6)
        self.zone.tag_configure("feutre", background=FEUTRE,
                                foreground=FEUTRE_TEXTE)
        # LE SURVOL MONTRE LES JUMEAUX. Passer sur un mot allume TOUTES ses
        # occurrences, même quand l'extension automatique est décochée — et
        # c'est justement là que ça compte : on voit qu'il y en a cinq, on
        # clique, une seule noircit, et l'on comprend le réglage sans l'avoir
        # lu. Sans ce signal, on masque un nom en croyant l'avoir masqué
        # partout, ce qui est la pire des erreurs de caviardage.
        self.zone.tag_configure("jumeau", background=JUMEAU)
        # Le feutre passe DEVANT le survol : un mot déjà masqué reste noir
        # quand on repasse dessus, sinon on croirait l'avoir démasqué.
        self.zone.tag_raise("feutre")

        self._peupler()
        self.zone.bind("<ButtonPress-1>", self._presser)
        self.zone.bind("<B1-Motion>", self._glisser)
        self.zone.bind("<ButtonRelease-1>", self._relacher)
        self.zone.bind("<Motion>", self._survoler)
        self.zone.bind("<Leave>", lambda _e: self._eteindre_survol())
        self.bind("<Escape>", lambda _e: self._rejeter())
        self.protocol("WM_DELETE_WINDOW", self._rejeter)
        self._changer_mode()
        self.transient(master)

    # -- l'affichage ---------------------------------------------------------
    def _peupler(self):
        self.zone.configure(state="normal")
        self.zone.delete("1.0", "end")
        self.zone.insert("1.0", self.original)
        self._mots = cav.mots(self.original)
        self._marquer()

    def _index(self, decalage: int) -> str:
        return f"1.0+{decalage}c"

    def _marquer(self):
        """Repeint le feutre. Ce qui est noirci EST ce qui sera remplacé."""
        self.zone.tag_remove("feutre", "1.0", "end")
        vises = cav.cibles(self.original, self._choisis, self.reglages())
        for i in vises:
            debut, fin, _m = self._mots[i]
            self.zone.tag_add("feutre", self._index(debut), self._index(fin))
        self._vises = len(vises)
        self._compter()

    def _compter(self):
        self.compte.configure(
            text=(f"{self._vises} mot(s) sous le feutre" if self._vises
                  else "rien n'est masqué pour l'instant"))

    def _survoler(self, e):
        """Allume tous les jumeaux du mot survolé.

        TOUJOURS insensible à la casse, quel que soit le réglage — et c'est
        volontairement plus large que ce que le clic fera. Le survol RÉVÈLE :
        il montre que « Toto » et « toto » sont le même nom, y compris quand
        on a demandé de respecter la casse. On voit qu'il y en a cinq, on
        clique, une seule noircit, et le réglage se comprend sans avoir été lu
        — au lieu de découvrir la moitié d'un nom resté en clair.
        """
        if self.mode.get() != cav.MOTS:
            return
        mot = self._mot_a(e.x, e.y)
        if mot == self._survole_courant:
            return
        self._survole_courant = mot
        self._eteindre_survol()
        if mot is None:
            return
        forme = cav._pliant(mot)
        jumeaux = [(d, f) for d, f, m in self._mots if cav._pliant(m) == forme]
        for debut, fin in jumeaux:
            self.zone.tag_add("jumeau", self._index(debut), self._index(fin))
        if len(jumeaux) > 1:
            self.compte.configure(
                text=f"« {mot} » apparaît {len(jumeaux)} fois (casse et "
                     f"accents confondus)"
                     + ("" if self.vars["toutes_occurrences"].get()
                        else " — décoché, seul celui que tu cliques sera "
                             "masqué"))
        else:
            self._compter()

    def _eteindre_survol(self):
        try:
            self.zone.tag_remove("jumeau", "1.0", "end")
        except tk.TclError:
            pass

    def _mot_a(self, x, y) -> Optional[str]:
        try:
            pos = self.zone.index(f"@{x},{y}")
            decalage = len(self.zone.get("1.0", pos))
        except tk.TclError:
            return None
        for debut, fin, mot in self._mots:
            if debut <= decalage < fin:
                return mot
        return None

    # -- le feutre -----------------------------------------------------------
    def _presser(self, e):
        if self.mode.get() != cav.MOTS:
            return
        self._glisse = True
        self._survoles = set()
        mot = self._mot_a(e.x, e.y)
        if mot is None:
            return "break"
        # UN CLIC BASCULE, un glissé AJOUTE. Deux gestes qui se ressemblent et
        # qui ne peuvent pas faire la même chose : basculer en glissant
        # noircirait puis effacerait les mots repassés, ce qui rendrait le
        # balayage inutilisable dès qu'on hésite.
        if mot in self._choisis:
            self._choisis.discard(mot)
        else:
            self._choisis.add(mot)
        self._survoles.add(mot)
        self._marquer()
        return "break"

    def _glisser(self, e):
        if not self._glisse or self.mode.get() != cav.MOTS:
            return
        mot = self._mot_a(e.x, e.y)
        if mot is None or mot in self._survoles:
            return "break"
        self._survoles.add(mot)
        self._choisis.add(mot)
        self._marquer()
        return "break"

    def _relacher(self, _e):
        self._glisse = False
        return "break" if self.mode.get() == cav.MOTS else None

    def _changer_mode(self):
        """Le feutre verrouille la frappe ; l'édition la rend."""
        edition = self.mode.get() == cav.EDITION
        self.zone.configure(state="normal" if edition else "disabled",
                            cursor="xterm" if edition else "dotbox")
        if edition:
            # ON PART DU TEXTE DÉJÀ CAVIARDÉ. Basculer en édition sur
            # l'original ferait perdre le travail au feutre sans un mot — et
            # c'est le geste naturel quand on veut « juste corriger un
            # détail » après avoir masqué.
            texte, _table = cav.appliquer(self.original, self._choisis,
                                          self.reglages())
            self.zone.delete("1.0", "end")
            self.zone.insert("1.0", texte)
            self.zone.tag_remove("feutre", "1.0", "end")
            self.compte.configure(
                text="édition libre — le feutre reprendra sur ce texte")
        else:
            # Retour au feutre : ce qui est dans la zone devient le nouvel
            # original, sinon les corrections faites à la main disparaîtraient.
            courant = self.zone.get("1.0", "end-1c")
            if courant != self.original:
                self.original = courant
                self._choisis = set()
            self._peupler()
        self._retenir()

    # -- les réglages, pris ICI ---------------------------------------------
    def reglages(self) -> cav.Reglages:
        r = cav.Reglages(mode=self.mode.get())
        for champ, _l, _a in OPTIONS:
            setattr(r, champ, bool(self.vars[champ].get()))
        return r

    def _retenir(self):
        """Le choix suit l'utilisateur d'une fois sur l'autre.

        On retient à CHAQUE changement plutôt qu'à la sortie : rejeter est une
        sortie légitime, et perdre à cette occasion le réglage qu'on venait de
        trouver ferait recommencer au coup suivant.
        """
        if self._retenir_reglages:
            try:
                self._retenir_reglages(self.reglages())
            except Exception as e:                            # noqa: BLE001
                logger.debug("🖍 mémoire du feutre : %s", e)
        if self.mode.get() == cav.MOTS:
            self._marquer()

    # -- les sorties ---------------------------------------------------------
    def _envoyer(self):
        if self.mode.get() == cav.EDITION:
            texte, table = self.zone.get("1.0", "end-1c"), {}
        else:
            texte, table = cav.appliquer(self.original, self._choisis,
                                         self.reglages())
        if table:
            # Le résumé porte les mots d'ORIGINE — donc exactement ce qu'on
            # vient de retirer. Il va au journal de l'utilisateur, jamais au
            # modèle : le lui donner annulerait le caviardage.
            logger.info("🖍 %s", cav.resume(table))
        self._terminer(texte)

    def _rejeter(self):
        self._terminer(None)

    def _terminer(self, valeur):
        if self._repondu:
            return
        self._repondu = True
        try:
            self._repondre(valeur)
        finally:
            self.destroy()


def presenter(master, requete, config=None):
    """Ouvre le feutre pour une requête de `FileOutils`. **Fil d'interface.**

    Rend la fenêtre — elle répondra plus tard, par ses boutons. On ne l'attend
    PAS : attendre ici arrêterait la boucle qui devait afficher la suivante.
    """
    reglages = cav.normaliser(config.lire("core.caviardage_texte")
                              if config is not None else None)

    def retenir(r):
        if config is not None:
            config.ecrire("core.caviardage_texte", r.as_dict())

    return FenetreFeutre(master, requete.contenu, reglages,
                         consigne=requete.motif,
                         repondre=requete.repondre, retenir=retenir)


__all__ = ["FenetreFeutre", "OPTIONS", "presenter"]
