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

ET AUCUNE DURÉE NE PASSE AVANT CETTE RÈGLE. Un plafond était consulté d'abord,
et il coupait donc la parole : deux messages sont partis en pleine explication
sous le motif « durée maximale atteinte ». Une borne en dur ne peut pas savoir
ce qu'elle interrompt — une explication de deux minutes n'est pas un
emballement, et aucune valeur ne sépare les deux. Le seul fait qui dise « il a
fini » est la PAUSE. Tant que des trames passent la détection de parole, on
attend, sans limite ; et si plus rien ne rend la main, on le DIT au lieu de
livrer une phrase coupée en deux.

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
        # Dit UNE FOIS que ça dure, sans jamais forcer l'envoi.
        self._dit_ca_dure = False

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
            self._dit_ca_dure = False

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
            if parle:
                # TANT QUE LA VAD LAISSE PASSER DES TRAMES, ON N'ENVOIE PAS —
                # ET AUCUNE DURÉE NE PASSE AVANT CETTE RÈGLE.
                #
                # Le plafond était consulté EN PREMIER, donc il coupait la
                # parole. Mesuré en séance : « il me coupe alors que je n'ai
                # pas terminé de prompter », et deux messages partis en pleine
                # explication sous le motif « durée maximale atteinte ».
                #
                # Une borne en dur ne peut pas savoir ce qu'elle interrompt.
                # Une explication qui demande deux minutes n'est pas un
                # emballement, et il n'existe aucune valeur qui distingue les
                # deux — c'est pourquoi on ne la cherche plus. Le seul fait qui
                # dise « il a fini » est la PAUSE, et elle est déjà mesurée
                # plus bas.
                self._dire_si_ca_dure(maintenant)
                return
            # LE PLAFOND NE SERT PLUS QU'AU SILENCE, et il y est un garde-fou :
            # un message retenu alors que plus personne ne parle et que le
            # délai ne se déclenche pas serait un défaut, pas une patience.
            if maintenant - self._ouvert >= self.plafond_s:
                self._sortir("le tour a atteint sa durée maximale (%.0f s)"
                             % self.plafond_s)
                return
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
            self._dit_ca_dure = False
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

    def _dire_si_ca_dure(self, maintenant: float) -> None:
        """Une VAD coincée retient le message SANS FIN — il faut le voir.

        C'est le prix de la règle du dessus, et il se paie en clair. Plus
        aucune durée ne force l'envoi : si la détection de parole reste allumée
        sur un ventilateur, une télévision ou un écho, le message attend
        indéfiniment et l'écran ne dirait rien.

        On ne le livre pas pour autant — livrer une phrase coupée en deux est
        précisément ce qu'on vient de retirer. On le DIT, une fois, en nommant
        les deux causes possibles : quelqu'un parle vraiment depuis longtemps,
        ou plus rien ne rend la main. L'utilisateur, lui, sait laquelle des
        deux il est en train de vivre.
        """
        if self._dit_ca_dure or maintenant - self._ouvert < self.plafond_s:
            return
        self._dit_ca_dure = True
        self.journal.warning(
            "🧩 %.0f s sans pause — le message attend toujours. Quelqu'un "
            "parle encore, ou la détection de parole ne rend pas la main "
            "(ventilateur, télévision, écho). Rien n'est perdu : le tour "
            "partira à la première vraie pause.", maintenant - self._ouvert)

    def _sortir(self, motif: str) -> None:
        phrase, self._attente = self._attente, None
        morceaux, self._morceaux = self._morceaux, 0
        self._dit_ca_dure = False
        if morceaux > 1:
            self.journal.info("🧩 %d morceaux en un message — %s",
                              morceaux, motif)
        self._livrer(phrase)
