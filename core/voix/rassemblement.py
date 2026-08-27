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
"""Deux phrases séparées par moins d'un souffle sont UNE phrase.

LE PROBLÈME. La capture ferme un tour de parole sur un silence. Un silence,
c'est aussi ce qu'on fait au milieu d'une phrase quand on cherche un mot, qu'on
reprend son air, ou qu'on hésite. La capture ne sait pas faire la différence —
et elle ne le saura jamais, parce que la différence n'est pas dans le signal :
elle est dans ce qui vient APRÈS. Mesuré en séance : « ça marche super pour le
moment » et « mais si on peut améliorer go » sont partis en deux tours, et le
modèle a répondu deux fois.

CE QU'ON FAIT. On ne cherche pas à mieux fermer — c'est perdu d'avance, et
rallonger la borne de silence ne fait que retarder la coupure pour tout le
monde. On rassemble APRÈS. Un tour de parole n'est pas livré au modèle tant que
son auteur n'a pas laissé passer le délai de rassemblement. S'il reprend avant,
les deux morceaux ne font qu'un message.

CE QUI SUSPEND L'ATTENTE. Le délai ne court pas pendant que quelqu'un parle :
« si j'ai pas fini il faut attendre la fin de mon message avant d'envoyer ». Un
tour qui vient de se fermer alors que la parole continue déjà (une respiration
prise pour une fin) attend donc la vraie fin, pas trois secondes de plus.

CE QUI NE SE RASSEMBLE PAS. Deux locuteurs différents. Si quelqu'un d'autre
prend la parole, le message en attente part immédiatement : ce n'est pas sa
suite, c'est sa réponse, et les coller ferait dire à l'un ce qu'a dit l'autre.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import numpy as np


class Rassembleur:
    """Retient un tour de parole le temps de savoir s'il en appelle un autre.

    `livrer` est appelé depuis le fil qui bat — jamais depuis un fil à lui.
    C'est voulu : la chaîne livre déjà les phrases depuis son fil de travail,
    et un rassembleur qui livrerait de son côté ferait entrer une phrase dans
    la conversation pendant qu'une autre s'y trouve déjà.
    """

    def __init__(self, livrer: Callable[[object], None], *,
                 delai_s: float = 3.0, plafond_s: float = 30.0,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self._livrer = livrer
        self.delai_s = max(0.0, float(delai_s))
        # LE PLAFOND N'EST PAS UN RÉGLAGE DE PLUS : c'est la durée maximale
        # d'un tour de parole, qu'on connaît déjà. Sans lui, une détection de
        # parole restée coincée — un ventilateur, une télévision — retiendrait
        # le message indéfiniment, et l'écran n'en dirait rien.
        self.plafond_s = max(self.delai_s, float(plafond_s))
        self._horloge = horloge
        self.journal = journal or logging.getLogger("voix")
        self._verrou = threading.RLock()
        self._attente = None          # la phrase retenue
        self._depuis = 0.0            # fin du dernier morceau reçu
        self._ouvert = 0.0            # arrivée du PREMIER morceau
        self._morceaux = 0

    # -- ce que la chaîne appelle ------------------------------------------
    def accueillir(self, phrase) -> None:
        """Un tour de parole vient d'être attribué. On le retient."""
        with self._verrou:
            maintenant = self._horloge()
            if self.delai_s <= 0.0:
                # LE RÉGLAGE À ZÉRO REND EXACTEMENT LE COMPORTEMENT D'AVANT :
                # chaque tour part seul, tout de suite. Attendre un battement
                # pour livrer ce qu'on ne retient pas ajouterait un délai là
                # où l'on a demandé qu'il n'y en ait aucun.
                self._livrer(phrase)
                return
            if self._attente is not None and self._va_avec(phrase):
                self._attente = self._coller(self._attente, phrase)
                self._morceaux += 1
                self._depuis = maintenant
                self.journal.info(
                    "🧩 rassemblé avec le morceau précédent (%d) : « %s »",
                    self._morceaux, self._attente.texte[:60])
                return
            # Pas la suite : ce qui attendait part MAINTENANT, avant l'autre.
            # L'ordre de la conversation ne se négocie pas.
            if self._attente is not None:
                self._sortir("un autre locuteur prend la parole")
            self._attente = phrase
            self._depuis = maintenant
            self._ouvert = maintenant
            self._morceaux = 1

    def battre(self, parle: bool, *, forcer: bool = False) -> None:
        """Le battement du fil de travail. Livre quand le délai est tenu.

        `forcer` = la fin de la séance : on n'attend plus une reprise qui
        n'aura pas lieu.
        """
        with self._verrou:
            if self._attente is None:
                return
            if forcer:
                self._sortir("la séance se termine")
                return
            maintenant = self._horloge()
            if maintenant - self._ouvert >= self.plafond_s:
                # LE PLAFOND DIT LAQUELLE DES DEUX CAUSES l'a fait sauter, et
                # ce n'est pas un détail de journal. Atteint pendant un
                # SILENCE, c'est un tour très long qu'on livre — normal.
                # Atteint pendant que ça PARLE, c'est qu'on vient de couper
                # quelqu'un au milieu d'une phrase : soit un emballement (une
                # télévision, un écho, une VAD coincée), soit un plafond réglé
                # trop court pour de vraies explications.
                #
                # Sans cette distinction, les deux se lisent « durée maximale
                # atteinte » — et l'on cherche l'emballement pendant des heures
                # là où il n'y avait qu'un réglage à desserrer.
                self._sortir(
                    ("ça n'arrête pas de parler depuis %.0f s — emballement, "
                     "ou plafond trop court (`tour_max_ms`)" % self.plafond_s)
                    if parle else
                    "le tour a atteint sa durée maximale (%.0f s)"
                    % self.plafond_s)
                return
            if parle:
                return               # il n'a pas fini : on ne compte pas
            if maintenant - self._depuis + 1e-9 >= self.delai_s:
                self._sortir("le silence a tenu %.1f s" % self.delai_s)

    def oublier(self) -> str:
        """Jeter ce qui attend — à l'arrêt. Rend ce qui est perdu, pour le dire."""
        with self._verrou:
            if self._attente is None:
                return ""
            texte = self._attente.texte
            self._attente = None
            self._morceaux = 0
            return texte

    @property
    def en_attente(self) -> bool:
        with self._verrou:
            return self._attente is not None

    # -- l'intérieur --------------------------------------------------------
    def _va_avec(self, phrase) -> bool:
        """La suite du même message, ou le tour de quelqu'un d'autre ?

        Le locuteur, et lui seul. Le rôle en découle, et le comparer en plus
        n'ajouterait qu'une occasion de refuser un rassemblement légitime.
        Deux anonymes SANS NOM ne se rassemblent pas : rien ne dit que c'est la
        même personne, et les coller inventerait un interlocuteur.
        """
        a, b = self._attente, phrase
        if a.locuteur is None or b.locuteur is None:
            return False
        return a.locuteur == b.locuteur

    @staticmethod
    def _coller(a, b):
        """Un seul message, fait de deux morceaux."""
        texte = (a.texte.rstrip() + " " + b.texte.lstrip()).strip()
        audio = a.audio
        if a.audio is not None and b.audio is not None:
            try:
                audio = np.concatenate([np.asarray(a.audio), np.asarray(b.audio)])
            except Exception:                                     # noqa: BLE001
                audio = a.audio          # tant pis : le texte, lui, est entier
        # `provisoire` se PROPAGE. Si l'un des morceaux n'a été attribué qu'à
        # l'hésitation, le message entier l'est : la moitié pourrait être d'un
        # autre, et se souvenir du doute vaut mieux que de l'oublier en route.
        return type(a)(texte=texte, locuteur=a.locuteur, role=a.role,
                       provisoire=a.provisoire or b.provisoire,
                       ms_parole=int(a.ms_parole) + int(b.ms_parole),
                       audio=audio)

    def _sortir(self, motif: str) -> None:
        phrase, self._attente = self._attente, None
        morceaux, self._morceaux = self._morceaux, 0
        if morceaux > 1:
            self.journal.info("🧩 %d morceaux en un message — %s",
                              morceaux, motif)
        self._livrer(phrase)
