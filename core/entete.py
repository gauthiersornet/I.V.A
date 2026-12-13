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
"""Ce qu'on ajoute à chaque envoi — la conscience du temps.

Un modèle de langage n'a pas d'horloge. Il n'en a jamais eu : rien, dans ce
qu'on lui envoie, ne dit quand on le lui envoie. Il le déduit donc de ce qu'il
a lu pendant son entraînement, c'est-à-dire de rien du tout — et il souhaite
la bonne soirée à neuf heures du matin. Ce n'est pas un défaut du modèle, c'est
une information qu'on ne lui a pas donnée.

Le remède tient en une ligne collée devant chaque tour. Trois choses à savoir
sur cette ligne, et chacune vient d'une façon de se tromper :

  • **elle se calcule À L'ENVOI, pas au démarrage.** Une consigne système
    datée une fois pour toutes vieillit avec la séance : au bout de trois
    heures elle affirme une heure fausse, ce qui est PIRE que se taire — le
    modèle a maintenant une raison de croire qu'il est encore neuf heures ;
  • **elle est courte et entre crochets.** Un paragraphe d'état détourne le
    modèle de la demande et se retrouve commenté dans la réponse. Le crochet
    est la convention que tous les modèles lisent comme « ceci est du
    contexte, pas ce qu'on me demande » ;
  • **elle ne s'affiche pas dans le fil.** L'utilisateur a écrit sa phrase, il
    la relit telle qu'il l'a écrite. Ce qui est ajouté pour le modèle
    appartient au journal de session, où il est visible et daté, pas à la
    conversation.

Le modèle de ligne est un GABARIT que l'utilisateur peut récrire, parce que ce
qu'on veut y mettre dépend du poste : ici la date et l'heure, ailleurs le
fuseau parce qu'on travaille avec des gens à six heures d'écart. Un gabarit
qui réclame un nom qu'on ne connaît pas ne casse rien — il le laisse tel quel,
en évidence, plutôt que de faire échouer le tour.
"""

from __future__ import annotations

import logging
import string
from datetime import datetime
from typing import Callable, Optional

logger = logging.getLogger("core.entete")

# Le gabarit par défaut. Il répond au cas qui l'a fait naître — « bonsoir » à
# neuf heures — et à lui seul : le jour, la date, l'heure, et le moment de la
# journée en toutes lettres. Ce dernier n'est pas un ornement : c'est
# exactement la variable que le modèle devinait, et la deviner est tout ce
# qu'on lui reproche.
MODELE_DEFAUT = "[{jour} {date}, il est {heure} — {moment}]"

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi",
         "dimanche")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre")

# LES BORNES DU JOUR, en français d'usage. Elles ne cherchent pas à être
# justes au sens astronomique — elles cherchent à être celles qu'emploie
# quelqu'un qui dit bonjour. « Bonsoir » commence à dix-huit heures pour tout
# le monde, et personne ne dit « bonne après-midi » à onze heures.
MOMENTS = ((5, "la nuit"), (12, "le matin"), (18, "l'après-midi"),
           (22, "le soir"), (24, "la nuit"))


def moment_de(quand: datetime) -> str:
    """« le matin », « l'après-midi »… — le mot que le modèle devinait."""
    for borne, mot in MOMENTS:
        if quand.hour < borne:
            return mot
    return "la nuit"


def champs(quand: Optional[datetime] = None, **extras) -> dict:
    """Ce qu'un gabarit peut nommer. Tout est déjà en français lisible.

    Pas de `strftime` brut : `%A` et `%B` rendent le jour et le mois dans la
    langue du SYSTÈME, qui sur un poste Windows français installé en anglais
    écrit « Monday ». On aurait alors une ligne moitié française, moitié
    anglaise, et le modèle répondrait dans celle des deux qu'il aura crue.
    """
    q = quand or datetime.now()
    valeurs = {
        "jour": JOURS[q.weekday()],
        "date": f"{q.day} {MOIS[q.month - 1]} {q.year}",
        "heure": f"{q.hour:02d}h{q.minute:02d}",
        "moment": moment_de(q),
        "iso": q.strftime("%Y-%m-%dT%H:%M"),
        "annee": str(q.year),
        "fuseau": q.astimezone().strftime("%Z") or "",
    }
    valeurs.update({k: str(v) for k, v in extras.items() if v is not None})
    return valeurs


class _Indulgent(dict):
    """Un nom inconnu se rend TEL QUEL, il ne fait pas tomber le tour.

    Un gabarit est du texte tapé à la main dans une case de réglages. Une
    faute de frappe y est certaine, et faire échouer l'envoi sur un accolade
    mal placée ferait perdre la phrase que l'utilisateur venait de dire — pour
    une virgule dans un réglage cosmétique. Le nom inconnu reste donc visible
    dans la ligne, ce qui le désigne mieux que n'importe quel message.
    """

    def __missing__(self, cle):
        return "{" + cle + "}"


def rendre(modele: str, quand: Optional[datetime] = None, **extras) -> str:
    """Le gabarit, rempli. Ne lève jamais."""
    try:
        return string.Formatter().vformat(
            modele, (), _Indulgent(champs(quand, **extras)))
    except Exception as e:                                    # noqa: BLE001
        # Une accolade qui ne se ferme pas, par exemple. On rend le gabarit
        # brut : l'utilisateur verra sa faute dans le journal de session, et
        # le tour part quand même.
        logger.warning("🕰 le modèle d'en-tête n'a pas pu être rempli (%s) — "
                       "il part tel quel", e)
        return modele


def entete(cfg, quand: Optional[datetime] = None, **extras) -> str:
    """La ligne à coller devant l'envoi. `""` quand le réglage est décoché.

    **Ne lève jamais, et se tait au moindre doute.** Une configuration
    illisible ne doit pas empêcher de parler au modèle : ce réglage aide, il
    n'autorise rien et ne protège rien.
    """
    try:
        if not cfg.lire("core.dater_envois", False):
            return ""
        modele = str(cfg.lire("core.entete_envoi", MODELE_DEFAUT) or "").strip()
    except Exception:                                         # noqa: BLE001
        return ""
    if not modele:
        # Coché mais vide : on retombe sur le gabarit par défaut plutôt que de
        # ne rien envoyer. Une case cochée qui ne fait rien est un réglage
        # qu'on croit actif, et c'est le pire des deux états.
        modele = MODELE_DEFAUT
    return rendre(modele, quand, **extras)


def coller(texte: str, ligne: str) -> str:
    """L'en-tête DEVANT le texte, sur sa propre ligne.

    Devant, parce que c'est du contexte : ce qui suit est la demande, et un
    modèle lit dans l'ordre. Derrière, la ligne se lirait comme une précision
    que l'utilisateur ajoute à sa phrase — et l'on a vu un modèle répondre à
    l'horodatage plutôt qu'à la question.

    Sur sa PROPRE ligne, et séparée par une ligne vide : collée au texte, elle
    se fond dans la phrase et le modèle la reprend dans sa réponse.
    """
    if not ligne:
        return texte
    if not (texte or "").strip():
        # Un tour sans texte — des pièces seules. L'en-tête suffit à lui seul,
        # et le laisser produire « ligne \n\n » ajouterait deux sauts de ligne
        # que rien ne justifie.
        return ligne
    return f"{ligne}\n\n{texte}"


__all__ = ["MODELE_DEFAUT", "JOURS", "MOIS", "MOMENTS", "moment_de", "champs",
           "rendre", "entete", "coller"]
