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
"""SIGNALER UN INCIDENT — et savoir exactement ce qu'on envoie.

**L'envoi n'est pas branché**, et c'est délibéré : il demande un SMTP réglé, ce
qui est une autre décision. Ce fichier écrit un rapport sur le poste et rend son
chemin ; le jour où l'envoi arrive, il n'aura qu'à prendre ce fichier.

Ce qui n'attend pas, en revanche, c'est **ce que l'utilisateur doit savoir avant
de cliquer**. Un rapport d'incident est le seul endroit de l'application où l'on
propose de tout emporter d'un coup — et sur ce poste, « tout » veut dire :

  • le **journal de session** porte ce que le corps a envoyé au modèle. Sur un
    poste de soin, cela peut contenir un nom, un compte rendu, une adresse. Le
    fichier lui-même le dit en tête de séance (`journal_session.couverture`) ;
  • les **traces d'exécution** portent ce que l'application a écrit à l'écran —
    donc les phrases transcrites, donc la conversation.

D'où les trois règles de ce fichier :

  ① **rien de sensible n'est joint par défaut.** Les deux cases sont décochées à
     l'ouverture. Un rapport qui part avec la conversation parce qu'on n'a pas
     regardé les cases est exactement la fuite qu'on passe le reste du
     programme à empêcher ;
  ② **on montre CE QUI PART, pas une promesse.** La liste est nommée, chaque
     pièce avec sa taille, et elle se recalcule à chaque case cochée ;
  ③ **aucun secret, jamais.** L'état de l'application est joint sans une seule
     valeur de champ « secret » — même règle que `inventaire.rapport`.
"""

from __future__ import annotations

import logging
import platform
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from typing import Optional

from core import racine as rc
from core.ui import theme as th

logger = logging.getLogger("core.ui.incident")

DOSSIER = "incidents"

# Ce que l'on dit des deux pièces facultatives. Écrit ici, en toutes lettres, et
# affiché À CÔTÉ de la case — pas dans une aide qu'on ouvre.
AVERTISSEMENT_JOURNAL = (
    "⚠ contient ce qui a été envoyé au modèle — donc, sur ce poste, "
    "possiblement un nom, un compte rendu, une adresse.")
AVERTISSEMENT_TRACES = (
    "⚠ contient les phrases transcrites de la séance — donc la conversation.")


def dossier_des_incidents(racine: Optional[Path] = None) -> Path:
    base = Path(racine) if racine else rc.racine_installation()
    return base / "workspace" / DOSSIER


def _taille(chemin: Path) -> str:
    try:
        n = chemin.stat().st_size
    except OSError:
        return "illisible"
    if n < 1024:
        return f"{n} o"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} ko"
    return f"{n / 1048576:.1f} Mo"


def etat_de_l_application(fenetre) -> str:
    """Ce qui aide à comprendre une panne, et RIEN qui identifie quelqu'un.

    Pas de valeurs de réglage : un champ « secret » n'a rien à faire ici, et
    trier au cas par cas finirait par en laisser passer un. On ne joint donc que
    ce qui décrit l'installation — les mods et leur état, les versions, la
    plateforme —, jamais ce que l'utilisateur y a saisi.
    """
    lignes = [f"date        : {datetime.now():%Y-%m-%d %H:%M:%S}",
              f"plateforme  : {platform.platform()}",
              f"python      : {sys.version.split()[0]}",
              f"packagé     : {'oui' if rc.gelee() else 'non (sources)'}",
              f"racine      : {rc.racine_installation()}"]
    registre = getattr(fenetre, "registre", None)
    entrees = getattr(registre, "entrees", {}) if registre else {}
    lignes.append("")
    lignes.append("mods :")
    for ident, e in sorted(entrees.items()):
        motif = (getattr(e, "motif", "") or "").strip()
        lignes.append(f"  {ident:<14}{getattr(e, 'etat', '?'):<12}{motif}")
    if not entrees:
        lignes.append("  (aucun)")
    return "\n".join(lignes)


def _journal_de_session(fenetre) -> Optional[Path]:
    """Le fichier du journal de la séance en cours, s'il y en a un."""
    trace = getattr(fenetre, "trace_session", None)
    chemin = getattr(trace, "chemin", None)
    p = Path(chemin) if chemin else None
    return p if p is not None and p.is_file() else None


def rediger(fenetre, description: str, *, joindre_journal: bool = False,
            joindre_traces: bool = False) -> tuple[Optional[Path], str]:
    """Écrit le rapport et rend (chemin, motif). **N'ENVOIE RIEN.**

    L'envoi par courriel demande un SMTP réglé — une décision qui n'est pas
    prise. Écrire d'abord, envoyer ensuite : le fichier existe, il se relit, et
    le jour où le transport arrive il n'aura qu'à le prendre. Un signalement
    qu'on ne peut pas encore expédier vaut mieux qu'un signalement perdu.
    """
    dossier = dossier_des_incidents(getattr(fenetre, "racine", None))
    try:
        dossier.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return None, f"le dossier « {dossier} » n'a pas pu être créé : {e}"

    horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
    chemin = dossier / f"incident-{horodatage}.md"
    morceaux = [f"# Incident {horodatage}", "",
                "## Ce que dit l'utilisateur", "",
                description.strip() or "(rien n'a été écrit)", "",
                "## L'installation", "", "```",
                etat_de_l_application(fenetre), "```", ""]

    joints = []
    if joindre_journal:
        jrn = _journal_de_session(fenetre)
        if jrn is None:
            morceaux += ["## Journal de session", "",
                         "_demandé, mais aucun journal n'était ouvert._", ""]
        else:
            joints.append(jrn)
            morceaux += ["## Journal de session", "",
                         f"joint : `{jrn.name}` ({_taille(jrn)})", ""]
    if joindre_traces:
        morceaux += ["## Traces de la séance", "", "```",
                     _traces(fenetre), "```", ""]

    if not joindre_journal and not joindre_traces:
        # ON ÉCRIT CE QU'ON N'A PAS JOINT. Un rapport muet sur ses absences
        # laisse croire à celui qui le lit qu'il a tout — et il cherchera dans
        # un journal qui n'y est pas.
        morceaux += ["## Pièces", "",
                     "_ni le journal de session ni les traces n'ont été "
                     "joints : l'utilisateur ne les a pas cochés._", ""]

    try:
        chemin.write_text("\n".join(morceaux), encoding="utf-8")
    except OSError as e:
        return None, f"le rapport n'a pas pu être écrit : {e}"
    for j in joints:
        try:
            (dossier / f"incident-{horodatage}-{j.name}").write_bytes(
                j.read_bytes())
        except OSError as e:                                  # noqa: PERF203
            logger.warning("🐞 pièce « %s » non copiée : %s", j.name, e)
    return chemin, ""


def _traces(fenetre) -> str:
    """Ce que l'onglet Journal affiche. Vide plutôt que faux."""
    boite = getattr(fenetre, "journal_txt", None)
    if boite is None:
        return "(aucune trace disponible)"
    try:
        return boite.get("1.0", "end").strip() or "(vide)"
    except Exception as e:                                    # noqa: BLE001
        return f"(traces illisibles : {e})"


# ============================================================================
# La fenêtre
# ============================================================================
class Signalement(tk.Toplevel):
    """Décrire un souci, et voir NOIR SUR BLANC ce qui partira avec."""

    def __init__(self, parent, *, sur_ecrit=None):
        super().__init__(parent)
        self.parent = parent
        self._sur_ecrit = sur_ecrit
        self.title("Signaler un incident")
        self.geometry("620x520")
        th.poser(self)
        self.transient(parent)

        cadre = ttk.Frame(self, padding=12)
        cadre.pack(fill="both", expand=True)

        ttk.Label(cadre, text="Que s'est-il passé ?",
                  style="Titre.TLabel").pack(anchor="w")
        ttk.Label(cadre, style="Faible.TLabel", wraplength=580,
                  text="Ce qu'on faisait, ce qu'on attendait, ce qui est "
                       "arrivé. C'est la seule partie que personne d'autre ne "
                       "peut écrire.").pack(anchor="w", pady=(0, 6))
        self.texte = tk.Text(cadre, height=8, wrap="word")
        self.texte.pack(fill="both", expand=True)

        ttk.Separator(cadre).pack(fill="x", pady=10)
        ttk.Label(cadre, text="Ce qui partira avec",
                  style="Titre.TLabel").pack(anchor="w")

        # DÉCOCHÉES À L'OUVERTURE. Voir l'en-tête : un rapport qui emporte la
        # conversation parce qu'on n'a pas regardé les cases est la fuite que
        # tout le reste du programme empêche.
        self.v_journal = tk.BooleanVar(value=False)
        self.v_traces = tk.BooleanVar(value=False)
        for var, libelle, avertissement in (
                (self.v_journal, "Joindre le journal de session",
                 AVERTISSEMENT_JOURNAL),
                (self.v_traces, "Joindre les traces de la séance",
                 AVERTISSEMENT_TRACES)):
            ttk.Checkbutton(cadre, text=libelle, variable=var,
                            command=self._recalculer).pack(anchor="w",
                                                           pady=(6, 0))
            ttk.Label(cadre, text="    " + avertissement,
                      style="Alerte.TLabel",
                      wraplength=560).pack(anchor="w")

        self.resume = ttk.Label(cadre, style="Faible.TLabel", wraplength=580,
                                justify="left")
        self.resume.pack(anchor="w", pady=(10, 0))

        barre = ttk.Frame(cadre)
        barre.pack(fill="x", pady=(12, 0))
        ttk.Button(barre, text="Annuler",
                   command=self.destroy).pack(side="right")
        ttk.Button(barre, text="Écrire le rapport", style="Marche.TButton",
                   command=self._ecrire).pack(side="right", padx=6)
        # L'ENVOI N'EST PAS LÀ, ET ON LE DIT ICI plutôt que de laisser un bouton
        # grisé dont personne ne sait s'il marchera un jour.
        ttk.Label(cadre, style="Faible.TLabel", wraplength=580,
                  text="L'envoi par courriel n'est pas encore branché : il "
                       "demande un serveur SMTP réglé. Le rapport est écrit "
                       "sur le poste, sous workspace/incidents/ — à relire, "
                       "puis à envoyer à la main.").pack(anchor="w",
                                                         pady=(10, 0))
        self._recalculer()
        self.texte.focus_set()

    def _recalculer(self) -> None:
        """La liste de CE QUI PART, recalculée à chaque case."""
        lignes = ["• ta description",
                  "• l'installation : mods, états, versions — aucun réglage, "
                  "aucun secret"]
        if self.v_journal.get():
            jrn = _journal_de_session(self.parent)
            lignes.append(f"• le journal de session : "
                          + (f"{jrn.name} ({_taille(jrn)})" if jrn
                             else "aucun n'est ouvert — rien ne sera joint"))
        if self.v_traces.get():
            lignes.append("• les traces affichées dans l'onglet Journal")
        self.resume.configure(text="\n".join(lignes))

    def _ecrire(self) -> None:
        chemin, motif = rediger(
            self.parent, self.texte.get("1.0", "end"),
            joindre_journal=self.v_journal.get(),
            joindre_traces=self.v_traces.get())
        if self._sur_ecrit is not None:
            self._sur_ecrit(chemin, motif)
        self.destroy()


__all__ = ["Signalement", "rediger", "etat_de_l_application",
           "dossier_des_incidents", "DOSSIER",
           "AVERTISSEMENT_JOURNAL", "AVERTISSEMENT_TRACES"]
