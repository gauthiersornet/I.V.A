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
"""LE POINT D'ENTRÉE DU PAQUET — et rien de plus.

PyInstaller gèle un SCRIPT ; `python -m core.ui.fenetre` n'a pas d'équivalent
packagé. Ce fichier existe pour cette seule raison.

**Il ne fait rien que la ligne de commande ne fasse déjà.** Toute logique de
démarrage posée ici — brancher `libs/`, lire un drapeau, choisir la racine —
n'existerait que dans l'exécutable : on déboguerait alors deux programmes, et
le défaut ne se reproduirait jamais depuis les sources. Tout cela vit dans
`fenetre.main()`, qui est commune aux deux chemins.
"""

from core.ui.fenetre import main

if __name__ == "__main__":
    raise SystemExit(main())
