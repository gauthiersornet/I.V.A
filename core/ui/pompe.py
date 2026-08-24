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
"""La pompe à questions — le battement du fil d'interface. § 3.5.

La file (`core/porte/questions.py`) est remplie par des fils de travail qui
attendent. Quelqu'un doit en sortir les questions et les montrer. C'est ici, et
c'est le seul endroit.

**Ce que la pompe ne fait jamais** :

  • elle ne bloque pas. Un battement prend au plus UNE question et rend la
    main. Si présenter demandait d'attendre, le fil d'interface s'arrêterait —
    et c'est justement lui qui devait afficher la question ;
  • elle ne décide de rien. Le canal a été choisi par la grille du § 9 et
    voyage AVEC la question ; la pompe se contente d'aiguiller.

Elle est écrite **sans Tk** : le battement lui est fourni. C'est ce qui permet
de l'éprouver au banc avec une boucle ordinaire, et de la brancher sur
`after()` dans la vraie fenêtre.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from core.porte.questions import ECRAN, FileQuestions, Question, VOCAL

logger = logging.getLogger("core.ui.pompe")


class Pompe:
    """Sort les questions de la file et les confie à un présentateur.

    `presenter(question, repondre)` reçoit la question ET la façon d'y
    répondre. Il affiche, il parle, il rend la main — et il appellera
    `repondre(choix)` quand il aura une réponse, plus tard, depuis n'importe
    quel fil.
    """

    def __init__(self, file: FileQuestions, *,
                 ecran: Callable,
                 vocal: Optional[Callable] = None,
                 journal: Optional[logging.Logger] = None):
        self.file = file
        self._ecran = ecran
        self._vocal = vocal
        self.journal = journal or logger
        self.presentees = 0

    def battre(self) -> Optional[Question]:
        """Un battement. Rend la question présentée, ou None. **Ne bloque pas.**"""
        q = self.file.prochaine()
        if q is None:
            return None
        self.presentees += 1

        def repondre(choix, _id=q.id):
            return self.file.repondre(_id, choix)

        presentateur = self._ecran
        if q.canal == VOCAL:
            if self._vocal is None:
                # Le canal vocal a été choisi par la grille, mais personne ne
                # sait parler ici. On replie sur l'écran et on le DIT : une
                # question posée à une voix absente attendrait son délai en
                # silence (§ 9.4).
                self.journal.info("🔊 pas de canal vocal disponible — la "
                                  "question part à l'écran")
            else:
                presentateur = self._vocal
        try:
            presentateur(q, repondre)
        except Exception as e:                                # noqa: BLE001
            # Un présentateur qui lève laisserait la question pendante jusqu'à
            # son échéance, et son appelant avec. On la résout en « sans
            # réponse » — ni accord, ni refus (invariant 9).
            self.journal.warning("❓ la présentation a échoué : %s", e)
            repondre(None)
        return q

    def brancher(self, widget, battement_ms: int = 80) -> None:
        """Branche la pompe sur la boucle Tk. Se replante toute seule.

        Le battement se reprogramme AVANT de présenter : si présenter lève, la
        pompe continue de battre. Une pompe qui s'arrête sur une erreur laisse
        toutes les questions suivantes en file, sans que rien ne le dise.
        """
        def _tic():
            try:
                widget.after(battement_ms, _tic)
            except Exception:                                 # noqa: BLE001
                return                                        # fenêtre fermée
            try:
                self.battre()
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("❓ battement : %s", e)

        widget.after(battement_ms, _tic)


__all__ = ["Pompe", "ECRAN", "VOCAL"]
