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
