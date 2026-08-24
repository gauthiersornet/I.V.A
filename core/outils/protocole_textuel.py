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
"""DÉPLACÉ. Ce protocole appartient aux connecteurs, pas au corps. § 7.2.

**Ce fichier est mort. Il ne reste ici que parce qu'on ne l'a pas encore
effacé, et il refuse de se charger pour que personne ne s'en resserve.**

Il contenait la convention `<<<TOOLCALL … TOOLCALL>>>` — la consigne qui
l'enseigne, la lecture des trames, la mise en forme des résultats. C'est un
CONTOURNEMENT pour les modèles qui ne savent pas appeler une fonction
nativement, et il n'a jamais été une affaire du corps : aucun module de `core/`
ne l'importait, et le connecteur Claude, qui a un appel natif, ne l'a jamais
regardé.

Le corps publie les outils dans UN format standard ; chaque cerveau le
retranscrit pour son modèle. Les trois n'ont pas le même niveau de contrôle et
ne convergeront pas :

    AIConnector/copilot/protocole.py   une console web qu'on ne contrôle pas,
                                       une consigne de persuasion ajustée
                                       contre elle, et des résultats GROUPÉS
                                       parce qu'un aller-retour coûte 11 à 16 s
    AIConnector/local/protocole.py     un échantillonnage qu'on CONTRAINT par
                                       grammaire, où la consigne peut rétrécir
                                       et où le coût est le contexte, pas le
                                       réseau
    AIConnector/claude/                rien : le SDK appelle nativement

Les deux copies divergeaient déjà au moment de la scission, sans que personne
l'ait décidé — `lot` d'un côté, `MARQUE_DEBUT` de l'autre. Les tenir ensemble
revenait à contraindre les trois au niveau du plus faible.

CE QUI RESTE AU CORPS est dans `core.contrats` : `schema_json`, qui met la
forme courte d'un mod dans la forme que tout le monde lit. Elle ne parle
d'aucun modèle — c'est ce qui en fait une affaire de corps.

**Pourquoi lever plutôt que réexporter.** Un renvoi silencieux garderait le
couplage sous un autre nom : les deux connecteurs continueraient de partager
une implémentation en croyant chacun avoir la sienne, et la divergence
reviendrait par la porte de derrière. Une erreur franche coûte une ligne à
corriger ; un renvoi coûte la raison du déménagement.
"""

raise ImportError(
    "core.outils.protocole_textuel a été scindé : le protocole d'appel "
    "d'outil appartient désormais à chaque connecteur — "
    "`AIConnector/copilot/protocole.py` et `AIConnector/local/protocole.py`. "
    "Le format standard du catalogue, lui, est dans `core.contrats` "
    "(`schema_json`). Ce fichier peut être supprimé.")
