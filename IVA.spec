# -*- mode: python ; coding: utf-8 -*-
# ============================================================================
# I.V.A. — la recette du paquet.
#
#   .\venv\Scripts\python.exe -m pip install pyinstaller
#   .\venv\Scripts\python.exe -m PyInstaller IVA.spec --noconfirm `
#       --distpath build\paquet --workpath build\travail
#
# Le programme sort dans `build/paquet/IVA/`. On l'assemble ENSUITE dans le
# dossier livré, à côté des données :
#
#   robocopy build\paquet\IVA dist\IVA /MIR /XD models libs workspace mes_voix `
#            /XF config.json coffre.kdbx
#
# ----------------------------------------------------------------------------
# ⚠ NE JAMAIS FAIRE SORTIR PYINSTALLER DANS LE DOSSIER LIVRÉ.
#
# `--noconfirm` EFFACE son dossier de sortie avant de le remplir. Mesuré : un
# `--distpath dist` a supprimé d'un coup le `models/` (1,7 Go) copié à côté de
# l'exécutable, le `config.json` du poste, `MCP/` et `AIConnector/`. Rien de
# tout cela n'est reconstruit par la recette — ce sont précisément les choses
# qu'on a mises DEHORS parce qu'elles n'appartiennent pas au paquet.
#
# La règle qui en découle : le paquet sort dans `build/`, et le dossier livré
# se compose par une copie qui n'efface que ce que le paquet apporte.
#
# ----------------------------------------------------------------------------
# CE QUI EST DEDANS : le contenu de `core/` et les dépendances de l'application.
# CE QUI RESTE DEHORS, à côté de l'exécutable :
#
#     config.json      les réglages — « tout chemin de la configuration est
#                      relatif à la racine » (core/config.py), et la racine
#                      est le dossier de l'exécutable (core/racine.py).
#     AIConnector/     les cerveaux, déposés. On doit pouvoir en ajouter un
#     MCP/             les services, déposés.        sans reconstruire l'exe.
#     models/          les poids. Jamais dans le paquet : plusieurs Go, et le
#                      dépôt lui-même ne les porte pas (models/README.md).
#     mes_voix/        les carnets de voix et leurs extraits — des empreintes
#                      de personnes. Ce qui identifie quelqu'un n'entre pas
#                      dans un binaire qu'on diffuse.
#     workspace/       l'espace de travail de l'agent, et son journal.
#     libs/            (facultatif) les dépendances qu'un mod déposé apporte
#                      avec lui — voir `core.racine.brancher_libs`.
#
# ----------------------------------------------------------------------------
# ⚠ LICENCE — LIRE AVANT D'AJOUTER QUOI QUE CE SOIT ICI.
#
# `core/requirements.txt` l'écrit déjà : « Le jour où un installeur clé en main
# les EMBARQUE, l'ensemble devient une œuvre dérivée sous GPL-3.0 — et la
# réservation commerciale tombe. » Ce fichier-ci est cet installeur.
#
# `espeakng-loader` et `piper-tts` sont donc EXCLUS, explicitement, plus bas.
# Ils restent installables par l'utilisateur sur son poste (la GPL oblige à la
# distribution, pas à l'usage) — au besoin dans `libs/`. Sans espeak-ng, le
# G2P français de Kokoro ne fonctionne pas : le moteur se grise avec son motif,
# ce qui est le comportement voulu, et non une panne à corriger en l'ajoutant
# ici.
#
# Les poids XTTS sont sous licence NON COMMERCIALE : ils sont dans `models/`,
# donc dehors, et ils doivent y rester.
# ============================================================================

import os

from PyInstaller.utils.hooks import collect_all

# Le paquet LÉGER — corps, interface et registre seulement, moteurs laissés
# dehors :
#
#     $env:IVA_AVEC_MOTEURS='0'; .\venv\Scripts\python.exe -m PyInstaller IVA.spec --noconfirm
#
# Quelques dizaines de Mo au lieu de plusieurs Go, et c'est le bon PREMIER
# essai : si `IVA-diagnostic.exe --montrer-config` répond juste, alors la
# racine, les mods et la configuration sont bons, et il ne reste qu'à ajouter
# du poids. Les moteurs, eux, se grisent chacun avec son motif — c'est le
# comportement prévu du corps, pas une panne.
AVEC_MOTEURS = os.environ.get("IVA_AVEC_MOTEURS", "1") != "0"

# Ce qui ne se laisse pas deviner par l'analyse statique : des poids, des
# tables, un binaire Node. `collect_all` prend le paquet entier — modules,
# données et bibliothèques natives.
# Les dépendances des MODS livrés avec le dépôt. Elles sont dans le paquet même
# en version légère : ce sont les mods eux-mêmes qui restent dehors, pas de quoi
# les faire tourner. `claude_agent_sdk` porte un binaire natif (la roue fait
# 103 Mo) et `mcp` ses propres données — d'où `collect_all` sur les deux plutôt
# qu'un simple import deviné par l'analyse.
PAQUETS = ["playwright", "claude_agent_sdk", "mcp"]
if AVEC_MOTEURS:
    PAQUETS += [
        "torch", "torchaudio", "transformers", "tokenizers",
        "faster_whisper", "ctranslate2", "onnxruntime",
        "silero_vad",            # le modèle est un fichier DANS le paquet
        "pyannote", "pyannote.audio", "speechbrain", "lightning_fabric",
        "kokoro", "misaki",      # G2P de Kokoro (l'espeak-ng reste dehors)
        "TTS",                   # coqui-tts — XTTS ; ses POIDS restent dehors
        "sounddevice", "soundfile", "librosa", "numpy", "PIL",
    ]

datas, binaires, caches = [], [], []
for nom in PAQUETS:
    try:
        d, b, c = collect_all(nom)
    except Exception as e:                                    # noqa: BLE001
        # UN PAQUET ABSENT NE FAIT PAS TOMBER LA CONSTRUCTION, et il le DIT.
        # Le corps sait vivre sans un moteur — il le grise avec son motif — et
        # une recette qui refuse de bâtir parce que XTTS n'est pas installé
        # empêcherait de produire le paquet que l'on voulait justement sans lui.
        print(f"[IVA.spec] « {nom} » n'est pas dans cet environnement, il ne "
              f"sera PAS dans le paquet ({e})")
        continue
    datas += d
    binaires += b
    caches += c

a = Analysis(
    ["lanceur.py"],
    pathex=["."],
    binaries=binaires,
    datas=datas,
    hiddenimports=caches + [
        # Le corps les charge TARD, par leur nom, et l'analyse statique ne les
        # voit donc pas : `core/voix/moteurs/__init__.py:charger()`.
        "core.voix.moteurs.ecoute",
        "core.voix.moteurs.transcription",
        "core.voix.moteurs.synthese",
        "core.voix.moteurs.empreinte",
        "core.voix.moteurs.fin_de_tour",
        "core.voix.moteurs.chevauchement",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=([] if AVEC_MOTEURS else [
        # PAQUET LÉGER. Les modules de moteurs restent dedans — c'est leur
        # dépendance qui manque, et `charger()` la rattrape en grisant le
        # moteur avec son motif. Les retirer eux ferait disparaître le motif
        # avec la panne, et l'on ne saurait plus ce qui manque.
        "torch", "torchaudio", "transformers", "tokenizers", "faster_whisper",
        "ctranslate2", "onnxruntime", "silero_vad", "pyannote",
        "pyannote.audio", "speechbrain", "lightning_fabric", "kokoro",
        "misaki", "TTS", "librosa", "soundfile",
    ]) + [
        # ⚠ GPL-3.0 — voir l'en-tête. Ne pas ajouter ici sans décider de la
        # licence du binaire.
        "espeakng_loader", "piper", "piper_tts", "piper_phonemize",
        # Les mods ne sont PAS dans le paquet : ils se déposent. Les geler
        # ferait qu'un dossier retiré du disque continuerait de fonctionner —
        # et l'utilisateur ne saurait plus quelle version tourne.
        "AIConnector", "MCP",
        # Les bancs lisent la SOURCE (`inspect.getsource`, AST) : un paquet ne
        # l'a plus. Ils tournent depuis le dépôt, jamais depuis l'exécutable.
        "tests",
        "matplotlib", "pytest", "IPython", "notebook",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

# DEUX EXÉCUTABLES POUR UNE SEULE ANALYSE, et ce n'est pas un luxe.
#
# Sous Windows, une application fenêtrée n'a pas de sortie standard : lancer
# `IVA.exe --montrer-config` n'imprimerait RIEN. Or c'est l'outil qu'on demande
# à quelqu'un de lancer quand son poste ne démarre pas comme prévu — celui qui
# dit quel mod est grisé et pourquoi. Il lui faut une console.
#
# L'inverse — une console derrière la fenêtre à chaque usage normal — se paie
# tous les jours pour un besoin qui se présente deux fois par an.
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="IVA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX sur des DLL de calcul : gain nul, antivirus nerveux
    console=False,
    disable_windowed_traceback=False,
    icon=None,
)

diagnostic = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="IVA-diagnostic",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon=None,
)

# UN DOSSIER, PAS UN FICHIER UNIQUE. `--onefile` déplie tout le paquet dans un
# répertoire temporaire À CHAQUE LANCEMENT : avec torch et ses voisins, cela
# fait plusieurs gigaoctets recopiés avant d'afficher la fenêtre. Et le
# temporaire disparaît à la fermeture, ce qui rendrait faux tout chemin qu'on
# en déduirait — c'est très exactement le défaut que `core/racine.py` répare.
coll = COLLECT(
    exe, diagnostic,
    a.binaries, a.datas,
    strip=False, upx=False, upx_exclude=[],
    name="IVA",
)
