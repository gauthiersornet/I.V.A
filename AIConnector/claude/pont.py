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
"""Le pont entre un SDK ASYNCHRONE et un corps SYNCHRONE. § 7.1, § 7.2.

Le Claude Agent SDK est asynchrone et tient une session vivante — un
sous-processus, un contexte de conversation. L'orchestrateur, lui, consomme un
**itérateur synchrone** et peut y rester bloqué plusieurs minutes : une
question posée à la porte attend un humain. Ces deux régimes ne se rejoignent
pas tout seuls, et la façon de les joindre décide de trois pannes.

**Une boucle sur un fil de fond, pas un `asyncio.run` par tour.** La session
porte le contexte d'un tour à l'autre et un sous-processus déjà démarré. La
recréer à chaque tour perdrait la conversation et paierait le lancement du CLI
à chaque phrase.

**Une file, pas un générateur asynchrone ponté.** Le corps bloque DANS
l'itérateur qu'on lui rend. Bloquer ainsi à l'intérieur d'un `asend()`
suspendrait la boucle du SDK elle-même : le tuyau du sous-processus se
remplirait pendant qu'un humain regarde une fenêtre. La file découple les deux
— le SDK continue de lire son tuyau, le corps prend son temps.

**Les appels d'outils du corps se GARENT.** Quand le modèle appelle un de nos
MCP, le SDK invoque un gestionnaire qui doit attendre une réponse que seul
l'orchestrateur peut donner — après la porte, après le sas. Le gestionnaire
gare l'appel sur un futur, la file le fait remonter, et `repondre_outils()` le
dégare. C'est ce qui permet à un outil du corps de garder SA politique alors
qu'il est appelé depuis l'intérieur d'un SDK.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
from typing import Any, Iterator, Optional

from core import contrats as ct

logger = logging.getLogger("mod.ai.claude.pont")

# Les genres qui circulent dans la file. Des constantes plutôt que des chaînes
# nues : une faute de frappe sur « parole » ferait tomber la phrase dans la
# branche « inconnu » et se lirait comme un modèle muet.
PAROLE, ATTENDUS, APPEL, FIN = "parole", "attendus", "appel", "fin"

# Ce qu'on attend, une fois une salve entamée, avant de la rendre sans avoir vu
# tous ses frères. Le compte annoncé par le message de l'assistant fait foi ;
# ce délai n'est que le filet, pour le jour où ce compte manque ou se trompe.
GRACE_SALVE_S = 0.5


class Boucle:
    """Un `asyncio` qui tourne sur un fil, et de quoi lui parler d'ailleurs."""

    def __init__(self, nom: str = "claude-sdk"):
        self._loop = asyncio.new_event_loop()
        self._fil = threading.Thread(target=self._tourner, name=nom,
                                     daemon=True)
        self._fil.start()

    def _tourner(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self._loop

    def lancer(self, coro):
        """Programme SANS attendre. Rend un futur `concurrent.futures`."""
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def executer(self, coro, delai: Optional[float] = None):
        """Programme et ATTEND. C'est ici, et seulement ici, que le corps bloque."""
        return self.lancer(coro).result(timeout=delai)

    def resoudre(self, futur: asyncio.Future, valeur: Any) -> None:
        """Poser une valeur sur un futur de la boucle, DEPUIS un autre fil.

        `asyncio.Future` n'est pas sûr entre fils : y écrire directement depuis
        le fil du corps produit un réveil qui n'arrive jamais — le gestionnaire
        du SDK attend alors pour toujours un résultat qui est pourtant posé.
        """
        def _poser():
            if not futur.done():
                futur.set_result(valeur)
        try:
            self._loop.call_soon_threadsafe(_poser)
        except RuntimeError:
            # Boucle déjà arrêtée : le futur ne sera jamais lu, et c'est sans
            # conséquence — `fermer()` a déjà dégaré tout le monde.
            pass

    def fermer(self, delai: float = 5.0) -> None:
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except RuntimeError:
            pass
        self._fil.join(timeout=delai)


class Canal:
    """Ce qui monte du SDK vers le corps, et les appels garés en chemin.

    Un seul objet pour les deux sens, parce qu'ils sont liés : un appel ne se
    dégare que si l'orchestrateur a répondu, et il ne répondra que s'il a
    d'abord VU l'appel monter.
    """

    def __init__(self, boucle: Boucle,
                 journal: Optional[logging.Logger] = None):
        self._boucle = boucle
        self._file: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._gares: dict[str, asyncio.Future] = {}
        self._verrou = threading.Lock()
        # Une fin arrivée alors qu'on tenait encore des appels : elle se rend
        # au TOUR SUIVANT. Sans elle, `repondre_outils()` rendrait un
        # itérateur qui attendrait sur une file que plus personne n'alimente.
        self._fin_differee: Optional[str] = None
        self.journal = journal or logger

    # -- côté SDK (dans la boucle) ------------------------------------------
    def dire(self, texte: str) -> None:
        if texte:
            self._file.put((PAROLE, texte))

    def annoncer(self, combien: int) -> None:
        """Le nombre d'appels au corps que ce message d'assistant contient.

        C'est ce compte qui rend la salve DÉTERMINISTE : sans lui on rendrait
        le premier appel seul, l'orchestrateur répondrait, et les frères
        arriveraient un par un — soit autant d'allers-retours que d'outils là
        où le modèle en demandait une seule fois (§ 7.1).
        """
        if combien > 0:
            self._file.put((ATTENDUS, int(combien)))

    def finir(self, motif: str = "") -> None:
        self._file.put((FIN, motif or ""))

    async def garer(self, appel: ct.AppelOutil) -> ct.Resultat:
        """Fait monter l'appel et ATTEND que l'orchestrateur l'ait traité."""
        futur = asyncio.get_running_loop().create_future()
        with self._verrou:
            self._gares[appel.id] = futur
        self._file.put((APPEL, appel))
        return await futur

    # -- côté corps (synchrone) ---------------------------------------------
    def repondre(self, ident: str, resultat: ct.Resultat) -> bool:
        """Dégare un appel. Rend faux si personne ne l'attendait."""
        with self._verrou:
            futur = self._gares.pop(ident, None)
        if futur is None:
            self.journal.warning("🌉 résultat pour « %s » : personne ne "
                                 "l'attendait", ident)
            return False
        self._boucle.resoudre(futur, resultat)
        return True

    def evenements(self, grace: float = GRACE_SALVE_S
                   ) -> Iterator[ct.Evenement]:
        """Le flux que le corps consomme. Se termine sur `Fin`, toujours.

        Deux façons de se terminer, et elles ne veulent pas dire la même chose :

          • le SDK a fini son tour        → `Fin(motif)` ;
          • le SDK attend nos outils      → les appels, puis `Fin("")`, pour
            que l'orchestrateur exécute et appelle `repondre_outils()`.
        """
        if self._fin_differee is not None:
            motif, self._fin_differee = self._fin_differee, None
            yield ct.Fin(motif)
            return

        salve: list[ct.AppelOutil] = []
        attendus = 0
        while True:
            try:
                genre, charge = self._file.get(
                    timeout=grace if salve else None)
            except queue.Empty:
                # La file s'est tue alors qu'on tient une salve : le compte
                # annoncé ne viendra pas, ou il était faux. On rend ce qu'on a
                # — le SDK, lui, attend déjà notre réponse, et attendre un
                # frère qui n'existe pas bloquerait les deux côtés.
                yield from self._rendre(salve)
                return

            if genre == PAROLE:
                yield ct.Parole(charge)
            elif genre == ATTENDUS:
                attendus = max(attendus, int(charge))
            elif genre == APPEL:
                salve.append(charge)
                if attendus and len(salve) >= attendus:
                    yield from self._rendre(salve)
                    return
            elif genre == FIN:
                if salve:
                    # Une fin par-dessus des appels garés ne devrait pas
                    # arriver. Si elle arrive, on rend quand même les appels :
                    # les abandonner laisserait des gestionnaires du SDK à
                    # attendre un futur que plus personne ne résoudrait.
                    self._fin_differee = charge or ""
                    yield from self._rendre(salve)
                    return
                yield ct.Fin(charge or "")
                return
            else:
                self.journal.warning("🌉 genre inconnu dans la file : %r",
                                     genre)

    @staticmethod
    def _rendre(salve: list[ct.AppelOutil]) -> Iterator[ct.Evenement]:
        for appel in salve:
            yield appel
        yield ct.Fin("")

    # -- fin de partie -------------------------------------------------------
    def liberer(self, motif: str) -> int:
        """Dégare TOUT sur un refus. Un gestionnaire abandonné tient la session.

        Appelé au barge-in et à la fermeture. Sans lui, un `await` sans issue
        garde le tour du SDK ouvert, donc le sous-processus vivant, donc le ⏹
        sans effet visible.
        """
        with self._verrou:
            gares, self._gares = self._gares, {}
        for ident, futur in gares.items():
            self._boucle.resoudre(futur, ct.Resultat.refus(motif))
        if gares:
            self.journal.info("🌉 %d appel(s) libéré(s) : %s", len(gares),
                              motif)
        return len(gares)

    def vider(self) -> None:
        """Jette ce qui restait en file. Un tour neuf ne rejoue pas l'ancien."""
        while True:
            try:
                self._file.get_nowait()
            except queue.Empty:
                break
        self._fin_differee = None


__all__ = ["Boucle", "Canal", "PAROLE", "ATTENDUS", "APPEL", "FIN",
           "GRACE_SALVE_S"]
