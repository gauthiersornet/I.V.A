#!/usr/bin/env python3
"""Les deux TABLES qui ne tiennent pas sur une ligne — § 4.5, § 9.

`core.presse` (deux axes par type) et `core.validations` (deux axes, quatre
modes). Elles ont leur propre fenêtre pour une raison qui a coûté cher : rendues
par le champ générique, leur `str()` partait à la collecte et « Enregistrer »
écrasait la table par sa représentation. Au rechargement, tout était
silencieusement revenu aux défauts — la façon la plus discrète de perdre les
réglages de confidentialité de quelqu'un.

**Un réglage qu'on ne peut pas régler est une protection imaginaire**
(invariant 7). C'est la seule justification de ce fichier : ces deux tables
gouvernaient déjà le comportement, et n'avaient aucun écran.

Deux principes de rendu, et ils ne sont pas cosmétiques :

  • **on n'offre que ce qui s'applique.** La colonne `auto` n'a que deux
    origines, parce que l'application ne se propose d'elle-même que la capture
    et le presse-papier. Afficher les cinq autres ferait régler cinq lignes que
    personne ne lit ;
  • **chaque valeur dit ce qu'elle FAIT**, sous la ligne. Un menu de quatre
    mots dont on ne sait pas lequel protège se règle une fois au hasard et ne
    se rouvre jamais.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from core import config as cf
from core import contrats as ct
from core.porte import validation as vd
from core.ui import theme as th

logger = logging.getLogger("core.ui.tables")

# Ce que chaque valeur FAIT, en une ligne. C'est la moitié de l'éditeur : sans
# elles, on choisit un mot dans une liste sans savoir ce qu'on vient de régler.
DIT_RAMASSAGE = {
    cf.JAMAIS: "on ne lit pas ce type, jamais.",
    cf.DERNIER: "on ne lit QU'AU MOMENT où tu parles — rien n'est lu tant que "
                "tu n'as rien dit. Le plus protecteur.",
    cf.DEMANDER_RAMASSAGE: "à chaque copie, on te propose d'embarquer "
                           "celle-là.",
    cf.CUMUL: "chaque copie est lue dès qu'elle arrive et entre en file. Le "
              "presse-papier est alors lu en continu.",
}

DIT_MODE = {
    cf.DEFAUT: "suit la politique générale du poste.",
    cf.DESACTIVE: "ce type ne remonte pas, quoi qu'il arrive.",
    cf.CONFIDENTIALISER: "passage obligé par le feutre avant de partir.",
    cf.IMPOSER: "on te demande, et rien ne part tant que tu n'as pas répondu.",
    cf.PROPOSER: "on te demande, et ton silence retient la version caviardée.",
    cf.AUTORISER: "part sans question.",
}

DIT_VALIDATION = {
    vd.AUTO: "l'application décide seule, sans te déranger.",
    vd.AUTO_VOCAL: "elle décide seule, mais les questions qu'on ne peut pas "
                   "éviter partent à la voix.",
    vd.ECRAN: "la question s'affiche.",
    vd.VOCAL: "la question est prononcée, et tu réponds à la voix.",
}

DIT_ORIGINE = {
    "capture": "une capture d'écran",
    "presse": "le presse-papier",
    "navigation": "une page du navigateur",
    "frappe": "une frappe au clavier",
    "fichiers": "un fichier lu ou produit",
    "commande": "une commande système",
    "agent": "une action de l'agent",
}

DIT_DEMANDEUR = {
    "llm": ("Quand le MODÈLE demande", "Il a réclamé quelque chose de "
                                       "lui-même, par un appel d'outil."),
    "auto": ("Quand l'APPLICATION propose", "Personne n'a rien demandé : une "
                                            "source a changé toute seule."),
}


class _Fenetre(tk.Toplevel):
    """Le socle commun : titre, explication, boutons, et la fermeture qui
    N'ENREGISTRE PAS.

    Fermer par la croix laisse la table telle qu'elle était. Sur un écran de
    confidentialité, la sortie par accident doit être la sortie sans effet — on
    n'enregistre que ce qu'on a validé.
    """

    def __init__(self, parent, titre: str, explication: str,
                 apres: Optional[Callable] = None):
        super().__init__(parent)
        self.title(titre)
        self.configure(bg=th.BG)
        self.transient(parent)
        self._apres = apres
        ttk.Label(self, text=explication, style="Faible.TLabel",
                  wraplength=640, justify="left").pack(anchor="w", padx=12,
                                                       pady=(12, 8))
        self.corps = ttk.Frame(self, padding=(12, 0))
        self.corps.pack(fill="both", expand=True)
        self._barre = ttk.Frame(self, padding=12)
        self._barre.pack(fill="x")
        ttk.Button(self._barre, text="Enregistrer",
                   command=self._valider).pack(side="right")
        ttk.Button(self._barre, text="Annuler",
                   command=self.destroy).pack(side="right", padx=(0, 6))

    def note(self, texte: str) -> None:
        """Un avertissement au bas de la fenêtre, quand un réglage choisi ne
        pourra pas s'appliquer."""
        ttk.Label(self._barre, text=texte, style="Faible.TLabel",
                  wraplength=420, justify="left").pack(side="left")

    def _valider(self) -> None:
        try:
            self.enregistrer()
        except Exception as e:                                # noqa: BLE001
            logger.warning("⚙️  enregistrement de la table : %s", e)
            return
        self.destroy()
        if self._apres:
            self._apres()

    def enregistrer(self) -> None:                            # pragma: no cover
        raise NotImplementedError


def _ligne(parent, libelle: str, largeur: int = 22) -> ttk.Frame:
    f = ttk.Frame(parent)
    f.pack(fill="x", pady=(6, 0))
    ttk.Label(f, text=libelle, width=largeur, anchor="w").pack(side="left")
    return f


def _choix(parent, valeur: str, options, dit: dict, largeur: int = 14):
    """Un menu, et SOUS lui la phrase qui dit ce que la valeur fait.

    La phrase suit le menu : la laisser figée sur le choix d'origine ferait
    lire la description d'un réglage qu'on vient de changer.
    """
    var = tk.StringVar(value=valeur)
    combo = ttk.Combobox(parent, textvariable=var, values=list(options),
                         width=largeur, state="readonly")
    combo.pack(side="left")
    etiquette = ttk.Label(parent, text="  " + dit.get(valeur, ""),
                          style="Faible.TLabel", wraplength=380,
                          justify="left")
    etiquette.pack(side="left", fill="x", expand=True)
    combo.bind("<<ComboboxSelected>>",
               lambda _e: etiquette.configure(text="  " + dit.get(var.get(), "")))
    return var


# ============================================================================
# core.presse — deux axes par type
# ============================================================================
class EditeurPresse(_Fenetre):
    """QUAND on lit, et ce qu'il advient de ce qu'on a lu. § 4.5."""

    def __init__(self, parent, config, apres=None):
        super().__init__(
            parent, "Presse-papier : ramassage et confidentialité",
            "Deux axes, et ils ne portent pas sur la même chose. Le RAMASSAGE "
            "dit quand l'application lit le presse-papier ; la "
            "CONFIDENTIALITÉ dit ce qu'il advient de ce qui a été lu. Perdre "
            "le premier, c'est perdre « seulement quand je parle ».", apres)
        self.config_ = config
        self._vars: dict[tuple[str, str], tk.StringVar] = {}

        entete = ttk.Frame(self.corps)
        entete.pack(fill="x")
        ttk.Label(entete, text="", width=22).pack(side="left")
        ttk.Label(entete, text="Quand on lit", width=16,
                  style="Faible.TLabel").pack(side="left")
        ttk.Label(entete, text="Ce qui en advient",
                  style="Faible.TLabel").pack(side="left")

        for genre in ct.GENRES:
            bloc = ttk.Frame(self.corps)
            bloc.pack(fill="x", pady=(10, 0))
            f = _ligne(bloc, {"texte": "Du texte copié",
                              "image": "Une image copiée",
                              "fichier": "Un fichier copié"}.get(genre, genre))
            self._vars[(genre, "ramassage")] = _choix(
                f, self._lu(genre, "ramassage", cf.DERNIER),
                cf.RAMASSAGES, DIT_RAMASSAGE, largeur=12)
            g = _ligne(bloc, "", largeur=22)
            self._vars[(genre, "mode")] = _choix(
                g, self._lu(genre, "mode", cf.DEFAUT),
                cf.MODES_CONFIDENTIALITE, DIT_MODE, largeur=18)

    def _lu(self, genre: str, axe: str, defaut: str) -> str:
        v = self.config_.lire(f"core.presse.{genre}.{axe}", defaut)
        valides = cf.RAMASSAGES if axe == "ramassage" \
            else cf.MODES_CONFIDENTIALITE
        # Une valeur abîmée ne s'affiche pas telle quelle : la montrer ferait
        # croire qu'elle s'applique, alors que le sas retombe sur son défaut.
        return v if v in valides else defaut

    def enregistrer(self) -> None:
        table = {}
        for genre in ct.GENRES:
            table[genre] = {
                axe: self._vars[(genre, axe)].get()
                for axe in ("ramassage", "mode")}
        # La table entière d'un coup : écrire genre par genre laisserait une
        # table à moitié à jour si l'écriture échouait au milieu.
        self.config_.ecrire("core.presse", table)
        logger.info("⚙️  presse-papier : %s", table)


# ============================================================================
# core.validations — qui valide, et comment
# ============================================================================
class EditeurValidations(_Fenetre):
    """La grille du § 9. Deux demandeurs, sept origines, quatre modes."""

    def __init__(self, parent, config, apres=None, autorite_connue=None):
        super().__init__(
            parent, "Qui valide, et comment",
            "Une même action ne se valide pas de la même façon selon QUI la "
            "demande. Le modèle qui réclame une capture n'est pas "
            "l'application qui en propose une parce que tu viens d'appuyer "
            "sur le bouton.", apres)
        self.config_ = config
        # `None` = on ne sait pas encore ; on ne prévient alors de rien plutôt
        # que d'avertir à tort.
        self._autorite = autorite_connue
        self._vars: dict[tuple[str, str], tk.StringVar] = {}
        table = vd.nettoyer(config.lire("core.validations"))

        for demandeur in vd.DEMANDEURS:
            titre, sous_titre = DIT_DEMANDEUR[demandeur]
            bloc = ttk.LabelFrame(self.corps, text=titre, padding=8)
            bloc.pack(fill="x", pady=(0, 10))
            ttk.Label(bloc, text=sous_titre, style="Faible.TLabel",
                      wraplength=620, justify="left").pack(anchor="w")
            # SEULEMENT les origines offertes à ce demandeur. Les autres se
            # régleraient sans jamais être lues (invariant 7, à l'envers).
            for origine in vd.ORIGINES_PAR_DEMANDEUR[demandeur]:
                f = _ligne(bloc, DIT_ORIGINE.get(origine, origine))
                self._vars[(demandeur, origine)] = _choix(
                    f, table[demandeur][origine], vd.MODES, DIT_VALIDATION,
                    largeur=12)

        if self._autorite is False:
            # L'ONGLET SE NOMME, et il vient de changer de nom : « Vocal ».
            # « Périphériques » désigne désormais un GROUPE de cet onglet — le
            # micro et la sortie — qui ne contient pas le carnet. Envoyer
            # quelqu'un vers un onglet qui n'existe plus sous ce nom est la
            # façon la plus sûre de lui faire croire que la fonction a disparu.
            self.note("🔑 Aucune voix n'a l'autorité : un mode vocal choisi "
                      "ici basculera à l'écran. Enrôle une voix et donne-lui "
                      "l'autorité dans l'onglet Vocal, sous « Le carnet de "
                      "voix de ce micro ».")

    def enregistrer(self) -> None:
        brut = {d: {o: self._vars[(d, o)].get()
                    for o in vd.ORIGINES_PAR_DEMANDEUR[d]}
                for d in vd.DEMANDEURS}
        # `nettoyer` avant d'écrire : il retire les couples non offerts et
        # remplace un mode inconnu par le défaut. Écrire ce que la fenêtre
        # affiche sans repasser par lui ferait de l'écran la source de vérité,
        # alors que c'est la table qui l'est.
        self.config_.ecrire("core.validations", vd.nettoyer(brut))
        logger.info("⚙️  validations enregistrées")


# ============================================================================
# Le point d'entrée : quelle table, quel éditeur
# ============================================================================
EDITEURS = {
    "core.presse": EditeurPresse,
    "core.validations": EditeurValidations,
}


def ouvrir(parent, chemin: str, config, apres=None, **kw):
    """Ouvre l'éditeur d'une table. `None` s'il n'y en a pas.

    Rendre `None` plutôt que lever : une table sans éditeur reste telle
    quelle, et surtout elle n'est pas écrasée.
    """
    classe = EDITEURS.get(chemin)
    if classe is None:
        return None
    if classe is EditeurValidations:
        return classe(parent, config, apres, **kw)
    return classe(parent, config, apres)


__all__ = ["EditeurPresse", "EditeurValidations", "EDITEURS", "ouvrir",
           "DIT_RAMASSAGE", "DIT_MODE", "DIT_VALIDATION"]
