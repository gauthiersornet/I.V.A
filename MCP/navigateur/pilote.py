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
"""Le PILOTE — un fil qui possède Playwright, et une file pour lui parler.

Playwright synchrone n'est pas partageable entre fils : la boucle greenlet
appartient à celui qui a appelé `sync_playwright().start()`, et l'employer
depuis un autre lève « Sync API inside asyncio loop » ou, pire, bloque sans
rien dire. Le connecteur Copilot avait déjà tranché ainsi ; on tranche pareil,
et l'on n'importe pas le sien — un mod qui va chercher les entrailles d'un
connecteur crée une dépendance qui casse au premier remaniement, et le registre
charge d'ailleurs chaque mod comme un paquet isolé.

**CE PILOTE N'EST PAS CELUI DE COPILOT, ET C'EST LE POINT LE PLUS IMPORTANT
DU FICHIER.**

Le connecteur Copilot tient un Edge ouvert sur une conversation. Si ce mod
s'emparait du même navigateur — même contexte, même profil —, le premier
`page_ouvrir("https://…")` du modèle emporterait la conversation en cours :
le cerveau se déroute lui-même, et le tour meurt sur une page qui n'est plus
la sienne. Ce n'est pas une hypothèse prudente, c'est la conséquence mécanique
du partage.

D'où : **profil séparé, navigateur séparé, aucune référence croisée.** Les deux
Edge coexistent, chacun avec son `user_data_dir` ; Chromium refuse deux
processus sur le même dossier de profil, et cette limite du navigateur devient
ici une garantie plutôt qu'un obstacle.

Le fil s'ouvre PARESSEUSEMENT, au premier geste. Ouvrir un navigateur au
démarrage de la session pour un mod dont on ne se servira peut-être pas coûte
plusieurs secondes et une fenêtre qui apparaît sans qu'on ait rien demandé.
"""

from __future__ import annotations

import logging
import queue
import threading
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger("mod.mcp.navigateur.pilote")

# Le délai par défaut d'un geste. Il BORNE l'attente de l'appelant : un fil de
# travail qui pend sur une page qui ne répond plus fige le tour, et le tour
# fige le drapeau qui le décrit (invariant 10).
DELAI_S = 30.0

# Ce qu'on accorde à l'ouverture du navigateur. Edge froid, profil neuf,
# antivirus qui inspecte : dix secondes n'ont jamais suffi, mesuré.
DELAI_OUVERTURE_S = 60.0

_SENTINELLE = object()


class NavigateurFerme(RuntimeError):
    """Le navigateur n'est plus là — fermé par l'utilisateur, ou tombé.

    Une classe à part, parce que l'appelant doit en faire un REFUS que le
    modèle sait lire (« rouvre la page »), pas une panne.
    """


def _est_une_fermeture(erreur: BaseException) -> bool:
    """Playwright dit-il « la cible est fermée » ? Par le NOM de la classe et
    par le texte : l'une a changé d'une version à l'autre, l'autre non."""
    return (type(erreur).__name__ == "TargetClosedError"
            or "has been closed" in str(erreur))


class Pilote:
    """Un navigateur, un fil, une file. Rien d'autre ne touche la page."""

    def __init__(self, *, profil: Path, visible: bool = True,
                 journal: Optional[logging.Logger] = None):
        self.profil = Path(profil)
        self.visible = visible
        self.journal = journal or logger
        self._travaux: "queue.Queue" = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._prete = threading.Event()
        self._motif = ""
        self._verrou = threading.Lock()
        # LE NAVIGATEUR A ÉTÉ FERMÉ DE L'EXTÉRIEUR — la croix de la fenêtre.
        #
        # Constaté le 2026-09-29 : « une fois que Playwright a été utilisé puis
        # fermé par l'utilisateur, il reste bloqué, impossible de le rouvrir ».
        # Reproduit : le FIL vit toujours, donc `ouvert` disait vrai, et chaque
        # geste — y compris « ouvre cette page » — tombait sur « Target page,
        # context or browser has been closed », jusqu'à la fin de la séance.
        # Le fil qui vit ne prouve pas que le navigateur vit : c'est la même
        # leçon que le drapeau qui décrit un fil mort, prise par l'autre bout.
        self._ferme = False
        self.page = None

    # ------------------------------------------------------------------
    @property
    def ouvert(self) -> bool:
        return (self._fil is not None and self._fil.is_alive()
                and not self._motif and not self._ferme)

    def ouvrir(self) -> tuple[bool, str]:
        """Démarre le navigateur s'il ne l'est pas. **Idempotent.**

        Le verrou tient la course : deux appels d'outils dans une même salve
        arrivent sur le même fil de travail, mais rien ne le garantit pour
        toujours — et deux `launch_persistent_context` sur le même profil se
        soldent par un échec dont le motif parle de verrou de fichier, ce qui
        n'aide personne.
        """
        with self._verrou:
            if self.ouvert:
                return True, "navigateur déjà ouvert"
            if (self._fil is not None and self._fil.is_alive()
                    and not self._motif):
                # LE FIL VIT, LE NAVIGATEUR NON. On ne lance pas un second
                # fil : Playwright appartient à celui-ci, et c'est LUI qui
                # rouvrira, au prochain geste (voir `_boucle`).
                return True, "le navigateur se rouvrira au prochain geste"
            if self._fil is not None and not self._fil.is_alive():
                # Il est tombé. On repart d'un fil neuf plutôt que de rendre
                # « déjà ouvert » sur un cadavre — c'est la même leçon que le
                # drapeau qui décrit un fil mort.
                self._fil, self._motif = None, ""
                self._prete.clear()
            self._fil = threading.Thread(target=self._boucle,
                                         name="navigateur-playwright",
                                         daemon=True)
            self._fil.start()
        if not self._prete.wait(DELAI_OUVERTURE_S):
            return False, ("le navigateur n'a pas répondu en "
                           f"{DELAI_OUVERTURE_S:.0f} s")
        return (not self._motif), (self._motif or "navigateur ouvert")

    def _boucle(self) -> None:
        pw = None
        tenu = {"navigateur": None}

        def lancer() -> None:
            """Ouvre le navigateur. DANS CE FIL, et nulle part ailleurs."""
            self.profil.mkdir(parents=True, exist_ok=True)
            tenu["navigateur"] = pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profil), channel="msedge",
                headless=not self.visible)
            n = tenu["navigateur"]
            self.page = n.pages[0] if n.pages else n.new_page()
            self._ferme = False

        def vivant() -> bool:
            """Le navigateur RÉPOND-IL ? Une question qui fait l'aller-retour.

            `page.is_closed()` ne lit qu'un drapeau local, que seul un passage
            par Playwright met à jour — et ce fil dort sur sa file entre deux
            gestes. Le drapeau dit donc « ouverte » longtemps après la croix.
            On pose une vraie question à la page : elle répond, ou elle lève.
            """
            n = tenu["navigateur"]
            if n is None or self.page is None:
                return False
            try:
                if self.page.is_closed():
                    # L'ONGLET SEUL a pu être fermé, la fenêtre restant
                    # ouverte sur un autre : on prend celui-là.
                    autres = [p for p in n.pages if not p.is_closed()]
                    if not autres:
                        return False
                    self.page = autres[0]
                self.page.title()
                return True
            except Exception:                                 # noqa: BLE001
                return False

        def abandonner() -> None:
            """Ce qui reste d'un navigateur fermé se jette, sans s'y fier."""
            n, tenu["navigateur"] = tenu["navigateur"], None
            self.page = None
            self._ferme = True
            if n is not None:
                try:
                    n.close()
                except Exception:                             # noqa: BLE001
                    pass

        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
            lancer()
        except Exception as e:                                # noqa: BLE001
            self._motif = f"le navigateur n'a pas pu s'ouvrir : {e}"
            self.journal.warning("🌐 %s", self._motif)
            self._prete.set()
            return
        self._prete.set()

        while True:
            travail = self._travaux.get()
            if travail is _SENTINELLE:
                break
            geste, boite, fini, page_neuve, relancer = travail
            try:
                if not vivant():
                    abandonner()
                    if not relancer:
                        raise NavigateurFerme("le navigateur est fermé")
                    self.journal.info("🌐 le navigateur avait été fermé — on "
                                      "le rouvre")
                    try:
                        lancer()
                    except Exception as e:                    # noqa: BLE001
                        abandonner()
                        raise NavigateurFerme(
                            f"le navigateur avait été fermé et n'a pas pu se "
                            f"rouvrir : {e}") from e
                    if not page_neuve:
                        # ROUVERT, MAIS SUR UNE PAGE VIDE. Lire, cliquer ou
                        # remplir ici rendrait « rien sur cette page » — vrai,
                        # et trompeur : le modèle croirait le site vide. On lui
                        # dit ce qui s'est passé, et quoi faire.
                        raise NavigateurFerme(
                            "le navigateur avait été fermé : il est rouvert, "
                            "mais la page est perdue — « page_ouvrir » "
                            "d'abord")
                boite["valeur"] = geste(self.page)
            except Exception as e:                            # noqa: BLE001
                # UN GESTE QUI LÈVE NE TUE PAS LE PILOTE. Sans cela, un
                # sélecteur introuvable emporterait le navigateur entier et le
                # geste suivant rendrait « fil mort » — on chercherait la panne
                # dans le pilote alors qu'elle est dans un clic.
                if _est_une_fermeture(e) and not isinstance(e, NavigateurFerme):
                    # Fermé PENDANT le geste. Le suivant rouvrira.
                    abandonner()
                    e = NavigateurFerme(
                        "le navigateur a été fermé pendant le geste — "
                        "redemande, il se rouvrira")
                boite["erreur"] = e
            finally:
                fini.set()

        try:
            if tenu["navigateur"] is not None:
                tenu["navigateur"].close()
            pw.stop()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🌐 fermeture : %s", e)
        self.page = None

    # ------------------------------------------------------------------
    def sur(self, geste: Callable[[Any], Any],
            delai: float = DELAI_S, *, page_neuve: bool = False,
            relancer: bool = True) -> Any:
        """Fait exécuter `geste(page)` PAR LE FIL DU PILOTE, et attend.

        **L'attente est bornée** (invariant 10) : une page qui ne rend jamais
        la main ne doit pas pendre le tour. Le dépassement lève, et l'appelant
        le traduit en refus — le modèle a droit à une réponse même quand la
        réponse est « ça n'a pas abouti ».

        **Un navigateur fermé se ROUVRE**, et le geste dit s'il s'en
        accommode :

          `page_neuve`   ce geste n'a besoin d'aucune page d'avant — c'est
                         « ouvre cette adresse ». Il s'exécute sur le
                         navigateur rouvert. Les autres lèvent
                         `NavigateurFerme` : la page est perdue, il faut le
                         dire plutôt que d'agir sur une page vide.
          `relancer`     faux pour qui veut SAVOIR sans rouvrir — demander
                         l'état ne doit pas faire surgir une fenêtre.
        """
        if not self.ouvert:
            if not relancer and self._ferme:
                raise NavigateurFerme("le navigateur est fermé")
            ok, motif = self.ouvrir()
            if not ok:
                raise RuntimeError(motif)
        boite: dict = {}
        fini = threading.Event()
        self._travaux.put((geste, boite, fini, page_neuve, relancer))
        if not fini.wait(delai):
            raise TimeoutError(f"la page n'a pas répondu en {delai:.0f} s")
        if "erreur" in boite:
            raise boite["erreur"]
        return boite.get("valeur")

    def fermer(self) -> None:
        """Referme le navigateur. **Sans attendre indéfiniment.**"""
        fil = self._fil
        if fil is None:
            return
        self._travaux.put(_SENTINELLE)
        fil.join(timeout=10.0)
        self._fil = None
        self._prete.clear()
        self._motif = ""
        self._ferme = False


__all__ = ["Pilote", "NavigateurFerme", "DELAI_S", "DELAI_OUVERTURE_S"]
