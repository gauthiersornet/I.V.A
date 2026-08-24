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
"""Le coffre du mod — un renvoi vers celui du CORPS, et rien d'autre.

Il a d'abord été écrit ici, et c'était une erreur de couche. Le corps a besoin
du coffre pour lui-même : le mot de passe de la session Microsoft que le
connecteur Copilot réclame à chaque démarrage se range là, et le corps
n'importe jamais un mod — la dépendance irait à l'envers, et le jour où
l'utilisateur décoche `MCP/poste`, l'application perdrait l'accès à ses propres
secrets.

La ressource est donc au corps, comme le presse-papier et l'écran ; le mod y
accède par ses droits. Ce fichier ne garde qu'un renvoi, pour que
`from . import coffre` continue de dire quelque chose de vrai — **et surtout
pour qu'il n'existe jamais deux implémentations du même coffre.** Deux classes
qui ouvrent le même `.kdbx` finiraient par diverger, et l'écriture de l'une
écraserait l'autre.
"""

from __future__ import annotations

from core.coffre import (Coffre, CoffreIndisponible,  # noqa: F401
                         DELAI_PRESSE_S)

__all__ = ["Coffre", "CoffreIndisponible", "DELAI_PRESSE_S"]
