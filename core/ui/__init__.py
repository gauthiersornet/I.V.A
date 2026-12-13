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
"""L'interface — le RENDU, et rien d'autre. § 13.3.

> L'interface Tk ne garde que le rendu, derrière un `poser_question(…)` que le
> banc peut doubler.

C'est la condition pour que le sas et la porte s'éprouvent sans écran (§ 17,
étape 2), et c'est pourquoi ce paquet ne DÉCIDE de rien : il parcourt les
`Bloc`, `Champ` et `Ligne` que `core/panneau.py` a dérivés, il présente les
`Question` que `core/porte/questions.py` a mises en file, et il rend les
réponses. Toute règle qui se trouverait ici serait une règle que le banc ne
peut pas voir.

Deux contraintes gouvernent tout le paquet :

  • **aucune fenêtre modale.** Le fil d'interface doit continuer de tourner
    pendant qu'un module attend (§ 3.5, contrat de fil). On présente, on rend
    la main, et la réponse arrive plus tard par `repondre()` ;
  • **le fil d'interface ne bloque jamais.** La pompe prend au plus une
    question par battement et ne fait rien de long.
"""

BATTEMENT_MS = 80
