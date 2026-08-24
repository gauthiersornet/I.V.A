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
"""La chaîne vocale — l'identité du produit. § 4.2.

Le siège des subtilités les plus chèrement acquises du projet. Rien ici ne se
remplace par un mod sans perdre le produit (§ 14), et rien ne se reconstruit
sans être écrit — c'est pourquoi le § 4.2 dit désormais le détour, la purge du
tampon, l'échelle des voix et le pipeline de synthèse anticipée, qui ne
vivaient que dans le code.

Ce paquet porte la LOGIQUE, éprouvable au banc. Les MODÈLES sont dehors
(`models/`, `voices/`) et leurs adaptateurs — Whisper, Piper, Kokoro, XTTS,
pyannote — s'y branchent par injection : c'est ce qui permet de prouver la
chaîne sans charger un gigaoctet de poids.
"""

SR = 16000
