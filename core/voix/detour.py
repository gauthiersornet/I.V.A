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
"""Le DÉTOUR, et la purge du tampon. § 4.2.

> **Poser une question à la voix arme un DÉTOUR sur la boucle d'écoute : le
> prochain énoncé appartient à la question. Il ne monte pas au LLM, il n'entre
> pas au journal de conversation.**

Sans cette pièce, « oui j'autorise » remonte au modèle comme un tour de parole
ordinaire : le LLM reçoit la réponse destinée à la porte, le journal de
conversation se pollue, et la question reste sans réponse. C'est la moitié du
mécanisme de validation vocale, et elle ne vivait que dans le code.

**Son PLACEMENT est lui-même une contrainte de sûreté** :

    micro → VAD → STT → garde des locuteurs → ★ LE DÉTOUR ★ → préfixe → LLM

  • **après** la garde des locuteurs — sinon une voix hors carnet accorde une
    permission ;
  • **avant** tout préfixe de locuteur — sinon « oui » n'est plus « oui » mais
    « [Locuteur : Jean] oui », et plus rien ne le reconnaît.

**Et la purge du tampon**, qui est une garde distincte et qu'on confond avec le
filtrage d'écho :

> **Une réponse ne compte que si elle a été prononcée APRÈS la question.**

Le filtrage d'écho traite la voix de la SYNTHÈSE ; celle-ci traite une phrase
HUMAINE antérieure, captée pendant qu'on réfléchissait, et qui aurait l'air
d'une réponse. Brancher simplement une file sur la sortie du STT reproduit le
défaut, et il ne se voit qu'en séance — sous forme d'autorisations accordées
par une phrase qui ne portait pas dessus.

Trois issues, comme pour l'empreinte (§ 4.2), et pour la même raison :

    CONSOMME  l'énoncé est la réponse — il part à la porte, pas au LLM
    ECARTE    c'est peut-être elle, mais on n'en est pas sûr : on REDEMANDE,
              et l'énoncé ne monte nulle part
    LAISSE    il ne concerne pas la question — il suit son cours normal
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.voix import roles as rl

logger = logging.getLogger("core.voix.detour")

CONSOMME, ECARTE, LAISSE = "consomme", "ecarte", "laisse"


@dataclass
class Enonce:
    """Ce que la boucle d'écoute présente au détour.

    `debut` est l'instant où la CAPTURE a commencé, pas celui où la
    transcription s'est terminée : c'est le premier qui dit si la phrase a été
    prononcée après la question, et le second peut arriver longtemps après.
    """
    texte: str
    nom: Optional[str] = None
    debut: float = 0.0
    audio: Any = None


@dataclass
class Reponse:
    """Ce que le détour rend à celui qui attend."""
    texte: str = ""
    nom: Optional[str] = None
    audio: Any = None
    verdict: Optional[bool] = None      # True | False | None (doute)
    motif: str = ""


@dataclass
class Jeton:
    """Une question vocale pendante. Le détour n'en tient qu'une."""
    id: int
    arme_a: float
    exige_autorite: bool = True
    reponses: list[Reponse] = field(default_factory=list)
    _pret: threading.Event = field(default_factory=threading.Event)


class Detour:
    """Le routeur de la boucle d'écoute pendant qu'une question est posée.

    `purger()` est INJECTÉ : c'est la boucle d'écoute qui sait comment vider
    son tampon, et le détour n'a pas à connaître le micro.
    """

    def __init__(self, *, horloge: Callable[[], float] = time.monotonic,
                 purger: Optional[Callable[[], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self._verrou = threading.Lock()
        self._jeton: Optional[Jeton] = None
        self._ids = itertools.count(1)
        self._horloge = horloge
        self._purger = purger
        self.journal = journal or logger

    # -- armer, relâcher -----------------------------------------------------
    def armer(self, *, exige_autorite: bool = True) -> Optional[Jeton]:
        """Arme le détour. **C'est le CORPS qui arme, jamais un module.**

        Rend `None` si un détour est déjà armé : on n'écrase pas une question
        pendante — celle-là ne serait ni annulée ni répondue, elle expirerait
        (c'est le défaut que la file unique du § 3.5 corrige, et il n'a pas
        moins de valeur ici).
        """
        with self._verrou:
            if self._jeton is not None:
                self.journal.warning(
                    "🎤 un détour est déjà armé — on ne l'écrase pas")
                return None
            j = Jeton(id=next(self._ids), arme_a=self._horloge(),
                      exige_autorite=exige_autorite)
            self._jeton = j
        # HORS VERROU : purger peut toucher au micro, et le micro a ses
        # propres verrous. En tenir un ici rejouerait l'interblocage que le
        # § 3.5 décrit.
        self._purge()
        return j

    def _purge(self) -> None:
        """Vide ce que le micro avait capté AVANT la question.

        Ce n'est pas le filtrage d'écho : celui-là traite la voix de la
        synthèse. Ici on jette une phrase HUMAINE antérieure, qui a toutes les
        apparences d'une réponse et n'en est pas une.
        """
        if self._purger is None:
            return
        try:
            self._purger()
        except Exception as e:                                # noqa: BLE001
            # Un tampon qu'on n'a pas su vider ne fait pas tomber la question :
            # la garde temporelle d'`offrir()` la rattrape.
            self.journal.warning("🎤 purge du tampon impossible : %s", e)

    def relacher(self, jeton: Optional[Jeton] = None) -> None:
        """Referme le détour. Passer le jeton évite de fermer celui d'un autre."""
        with self._verrou:
            if jeton is None or self._jeton is jeton:
                self._jeton = None

    def actif(self) -> bool:
        with self._verrou:
            return self._jeton is not None

    def jeton(self) -> Optional[Jeton]:
        with self._verrou:
            return self._jeton

    # -- router ---------------------------------------------------------------
    def offrir(self, enonce: Enonce, *, roles: Optional[rl.Roles] = None,
               verifier: Optional[Callable] = None) -> str:
        """La boucle d'écoute présente un énoncé. Rend CONSOMME | ECARTE | LAISSE.

        À appeler **après la garde des locuteurs** et **avant tout préfixe**.

        `verifier(audio, nom) -> (True|False|None, motif)` est l'empreinte
        (§ 4.2). Elle est injectée : le détour route, il ne reconnaît pas.
        """
        with self._verrou:
            j = self._jeton
        if j is None:
            return LAISSE

        # 1. Une réponse ne compte que si elle a été prononcée APRÈS la
        #    question. Cette garde double la purge plutôt que de la remplacer :
        #    la purge vide ce qui est déjà là, celle-ci rattrape ce qui était
        #    en vol.
        if enonce.debut and enonce.debut < j.arme_a:
            self.journal.info("🎤 énoncé capté AVANT la question — il ne peut "
                              "pas y répondre")
            return LAISSE

        # 2. Une voix sans autorité NE CONSOMME PAS la question. Elle ne la
        #    refuse pas non plus : elle n'a pas le droit d'y répondre, donc
        #    elle n'y a pas répondu, et la question reste ouverte.
        if j.exige_autorite:
            verdict, motif = self._identifier(enonce, roles, verifier)
            if verdict is False:
                self.journal.info("🎤 %s ne peut pas répondre à la question : "
                                  "%s", enonce.nom or "voix inconnue", motif)
                return LAISSE
            if verdict is None:
                # DOUTE : c'est peut-être elle. On écarte l'énoncé — il ne
                # monte NI au LLM ni au journal — et l'on redemande.
                j.reponses.append(Reponse(texte=enonce.texte, nom=enonce.nom,
                                          audio=enonce.audio, verdict=None,
                                          motif=motif))
                j._pret.set()
                return ECARTE
        else:
            verdict, motif = True, ""

        j.reponses.append(Reponse(texte=enonce.texte, nom=enonce.nom,
                                  audio=enonce.audio, verdict=True,
                                  motif=motif))
        j._pret.set()
        return CONSOMME

    @staticmethod
    def _identifier(enonce: Enonce, roles: Optional[rl.Roles],
                    verifier: Optional[Callable]
                    ) -> tuple[Optional[bool], str]:
        if verifier is not None:
            try:
                return verifier(enonce.audio, enonce.nom)
            except Exception as e:                            # noqa: BLE001
                # Une panne de la reconnaissance n'accorde rien et ne refuse
                # rien : elle DOUTE. C'est la seule issue qui ne perd pas la
                # question et ne l'accorde pas à un inconnu.
                return None, f"vérification impossible : {e}"
        if roles is not None:
            role = roles.role(enonce.nom)
            if rl.peut_accorder(role):
                return True, f"{enonce.nom} a autorité"
            return False, (f"« {rl.LIBELLES.get(role, role)} » ne peut pas "
                           "accorder de permission")
        return False, "aucun moyen d'établir l'identité"

    # -- attendre -------------------------------------------------------------
    def prendre(self, jeton: Jeton, delai: float,
                pas: float = 0.02) -> Optional[Reponse]:
        """Attend la prochaine réponse offerte à CE jeton, ou rend None.

        Attente **bornée et pollée** (invariant 10, § 3.5) : celui qui a posé la
        question n'est jamais pendu, et le fil d'écoute continue de tourner.

        **L'échéance se compte en temps RÉEL, pas sur l'horloge injectée.** La
        distinction n'est pas théorique : `_horloge` sert à ORDONNER — cet
        énoncé a-t-il été prononcé avant ou après la question — et une horloge
        qu'on maîtrise peut légitimement rester immobile. Une attente bornée
        par une horloge qu'on peut arrêter n'est pas bornée, et l'invariant 10
        tomberait par son propre outil de mesure. Deux questions, deux
        pendules : « quand » se règle, « depuis combien de temps j'attends »
        ne se règle pas.
        """
        fin = time.monotonic() + max(0.0, float(delai))
        while True:
            if jeton.reponses:
                jeton._pret.clear()
                return jeton.reponses.pop(0)
            reste = fin - time.monotonic()
            if reste <= 0:
                return None
            jeton._pret.wait(min(pas, max(reste, 0.001)))


__all__ = ["Detour", "Enonce", "Reponse", "Jeton", "CONSOMME", "ECARTE",
           "LAISSE"]
