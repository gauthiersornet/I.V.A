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
"""OÙ L'AGENT TAPE — § 12, « Où l'agent tape-t-il ? — utilisateur seul ».

**C'est le FOCUS qui désigne.** L'agent tape là où l'utilisateur travaillait ;
il n'y a rien à désigner, rien à armer, rien à retirer. Obliger quelqu'un à
choisir une fenêtre dans une liste avant chaque séquence coûtait plus de gestes
que la frappe n'en faisait gagner — et un outil qu'on n'emploie pas ne protège
personne.

Ce fichier reste du CORPS et pas du mod, et la raison n'a pas changé : si
`MCP/poste` décidait où taper, le modèle déciderait où taper. Le mod LIT, il ne
choisit pas.

**Le piège, et il est réel : ce n'est pas « la fenêtre au premier plan ».**
Au moment où l'agent frappe, la fenêtre devant est souvent la NÔTRE — la porte
vient d'afficher sa question, ou l'utilisateur a cliqué « oui » dans la bulle.
Prendre le premier plan à cet instant ferait taper dans l'application qui
commande la frappe, à tous les coups. C'est le défaut que l'archive avait fini
par corriger, et il survit au changement de méthode.

On retient donc **la dernière fenêtre au premier plan qui n'était pas la
nôtre**, relevée en continu par la pompe. Elle survit à la bulle d'autorisation,
et elle est exactement ce que l'utilisateur appelle « là où je travaille ».

Et parce que plus rien ne s'arme, **la seule protection restante est la
PORTE** : la question d'autorisation doit NOMMER la fenêtre où le texte va
partir. Accorder sans savoir où, ce serait accorder à l'aveugle.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger("core.cible")


@dataclass(frozen=True)
class Fenetre:
    handle: int
    titre: str = ""

    def __str__(self) -> str:
        return self.titre or f"fenêtre {self.handle}"


def fenetre_au_premier_plan() -> Optional[Fenetre]:
    """La fenêtre devant, à cet instant. `None` si on ne sait pas.

    `None` et non une fenêtre supposée : ne pas savoir où l'on taperait doit
    empêcher de taper, pas faire deviner.
    """
    try:
        import ctypes
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🎯 premier plan indisponible : %s", e)
        return None
    try:
        u32 = ctypes.windll.user32
        h = u32.GetForegroundWindow()
        if not h:
            return None
        n = u32.GetWindowTextLengthW(h)
        tampon = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(h, tampon, n + 1)
        return Fenetre(handle=int(h), titre=tampon.value)
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🎯 premier plan illisible : %s", e)
        return None


def de_notre_processus(handle: int) -> bool:
    """Cette fenêtre appartient-elle à NOTRE processus ?

    **La barrière structurelle du § 12, et elle manquait.** Reconnaître les
    nôtres reposait sur un rappel injecté par l'interface, qui comparait le
    handle du premier plan à `winfo_id()` — lequel, sur Windows, rend la
    fenêtre INTERNE de Tk et jamais l'enveloppe de premier niveau que rend
    `GetForegroundWindow()`. La comparaison était donc toujours fausse, et il
    ne restait que le titre : « VocalAgent », qu'une seule de nos fenêtres
    porte. Toutes les autres — le feutre, l'éditeur d'image, et la boîte de
    saisie de MOT DE PASSE — pouvaient être retenues comme « là où
    l'utilisateur travaille », c'est-à-dire comme l'endroit où un modèle
    autorisé à taper au clavier aurait tapé. Constaté en séance.

    Le propriétaire d'une fenêtre ne dépend d'aucune liste à tenir à jour, ne
    change pas quand Tk recrée une enveloppe, et couvre toute fenêtre à venir
    sans qu'on y pense. C'est pour cela qu'on interroge le système plutôt que
    de s'en remettre à ce que l'interface croit savoir d'elle-même.

    Rend `True` en cas de doute : ne pas savoir à qui est une fenêtre doit
    empêcher de la retenir, jamais l'autoriser.
    """
    if not handle:
        return True
    try:
        import ctypes
        import os
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(
            int(handle), ctypes.byref(pid))
        if not pid.value:
            return True
        return int(pid.value) == os.getpid()
    except Exception as e:                                    # noqa: BLE001
        logger.debug("🎯 propriétaire de la fenêtre inconnu : %s", e)
        return True


class Cible:
    """Là où l'utilisateur travaille, prêtée en ressource sous le nom « cible ».

    Volontairement pauvre : observer, relire. Toute intelligence ajoutée ici —
    préférer une application, se souvenir de la « bonne » fenêtre — reviendrait
    à choisir à la place de l'utilisateur, ce que ce fichier existe pour
    empêcher.
    """

    def __init__(self, journal: Optional[logging.Logger] = None,
                 prevenir: Optional[Callable[[str], None]] = None,
                 est_a_nous: Optional[Callable[[Fenetre], bool]] = None):
        self._fenetre: Optional[Fenetre] = None
        self.journal = journal or logger
        self._prevenir = prevenir
        # COMMENT ON RECONNAÎT LES NÔTRES. Injecté plutôt que deviné : la
        # fenêtre principale, les bulles, les fenêtres d'outil ont chacune leur
        # poignée, et seule l'interface les connaît. Sans ce rappel, on ne
        # filtre rien et l'agent finit par taper dans sa propre commande.
        self._est_a_nous = est_a_nous or (lambda _f: False)

    def observer(self) -> Optional[Fenetre]:
        """Relève le premier plan et RETIENT s'il n'est pas à nous.

        Appelée par la pompe, donc souvent : elle ne fait qu'un appel système
        et ne journalise que les changements. Journaliser chaque relevé
        remplirait le fil de la position d'une souris.
        """
        devant = fenetre_au_premier_plan()
        if devant is None or not devant.titre:
            return self._fenetre
        # LE PROPRIÉTAIRE D'ABORD, le rappel de l'interface ensuite. Le premier
        # ne peut pas se tromper et ne demande aucune liste à tenir ; le second
        # reste utile pour ce que le système ne dit pas (une fenêtre d'un autre
        # processus que nous pilotons, comme la console Edge).
        if de_notre_processus(devant.handle) or self._est_a_nous(devant):
            # NOTRE FENÊTRE NE COMPTE PAS. C'est tout le fichier : au moment où
            # l'agent frappe, c'est elle qui est devant neuf fois sur dix. Et
            # celle qui compte le plus est la moins évidente : la boîte où l'on
            # tape son mot de passe est une fenêtre à nous.
            return self._fenetre
        if self._fenetre is None or self._fenetre.handle != devant.handle:
            self.journal.debug("🎯 l'utilisateur travaille dans « %s »", devant)
        self._fenetre = devant
        return self._fenetre

    @property
    def posee(self) -> bool:
        return self._fenetre is not None

    def oublier(self) -> str:
        """Efface ce qu'on avait retenu. Appelée à l'arrêt de la session.

        Une cible qui survit à la session ferait taper, au démarrage suivant,
        dans une fenêtre relevée la veille — et qui n'existe peut-être plus.
        """
        ancienne, self._fenetre = self._fenetre, None
        return str(ancienne) if ancienne else ""

    def __call__(self) -> Optional[Fenetre]:
        """La fabrique que `HoteCorps` appelle pour la ressource « cible ».

        Rendre l'objet vivant plutôt que ce conteneur : un mod qui tiendrait le
        conteneur pourrait appeler `oublier()`.
        """
        return self._fenetre


__all__ = ["Fenetre", "Cible", "fenetre_au_premier_plan",
           "de_notre_processus"]
