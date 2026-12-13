# -*- mode: python ; coding: utf-8 -*-
# ============================================================================
# I.V.A. — la recette du paquet.
#
#   .\venv\Scripts\python.exe -m pip install pyinstaller
#   .\venv\Scripts\python.exe -m PyInstaller IVA.spec --noconfirm `
#       --distpath build\paquet --workpath build\travail
#
# Le programme sort dans `build/paquet/IVA/`. On l'assemble ENSUITE dans le
# dossier livré, à côté des données — les exclusions EN CHEMIN ABSOLU :
#
#   $d = (Resolve-Path dist\IVA).Path
#   robocopy build\paquet\IVA dist\IVA /MIR `
#       /XD "$d\models" "$d\libs" "$d\workspace" "$d\mes_voix" "$d\MCP" "$d\AIConnector" `
#       /XF config.json config.json.bak coffre.kdbx coffre.kdbx.session coffre.clé
#   dist\IVA\IVA-diagnostic.exe --essayer-moteurs      # 6/6, ou la trace
#
# ⚠ `/XD models` PAR NOM exclut tout dossier nommé `models`, À TOUTE
# PROFONDEUR. Onze dossiers du paquet s'appellent ainsi —
# `_internal\transformers\models` (1 958 fichiers), `pyannote\audio\models`,
# `torchaudio\models`, `tokenizers\models`, `ctranslate2\models`,
# `onnxruntime\transformers\models`, quatre chez `TTS` — et aucun n'était livré.
# Or `transformers` 4.57 ne se contente plus des modules gelés dans l'archive :
# son `__init__` liste `transformers/models` SUR LE DISQUE à l'import
# (`define_import_structure` → `os.listdir`). Sur le poste d'un collègue :
# « [WinError 3] … _internal\transformers\models », moteurs grisés. Mesuré le
# 2026-09-25. Et un dossier exclu par nom n'est ni purgé NI RAFRAÎCHI :
# `_internal\mcp` (le paquet Python `mcp` — `/XD` ignore la casse, `MCP` le
# couvrait) restait à sa version du 28 août.
#
# ⚠ Et pas en chemin RELATIF : `/XD dist\IVA\models` ne correspond à rien, donc
# `/MIR` PURGE `models/` (1,7 Go). Mesuré en bac à sable, avec et sans `.\`.
# Absolu, donc — `Resolve-Path` — et rien d'autre.
#
# ⚠ La liste `/XD` doit nommer TOUT ce qui vit à côté de l'exécutable. `/MIR`
# supprime dans la destination ce qui n'est pas dans la source — et la source,
# c'est le paquet, qui ne contient AUCUN mod. Oublier `MCP` et `AIConnector`
# les efface : mesuré, deux fois.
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
# DÉCISION DU TITULAIRE, 2026-09-25 : `espeakng-loader` EST EMBARQUÉ. Motif
# donné : « le package, c'est pas la licence ; ce qui est sous licence, c'est
# le code sur GitHub ». Le paquet est le livrable INTERNE d'un établissement
# pour son propre fonctionnement (l'usage que la BSL autorise) ; le dépôt
# publié, lui, ne contient pas espeak-ng. Sans lui, Kokoro — le seul moteur
# de synthèse utilisé — ne prononce pas le français : mesuré depuis
# `dist\IVA`, cinq moteurs sur six, la synthèse grisée.
#
# Ce que cela engage, à relire avant de faire SORTIR ce paquet de
# l'établissement : le binaire contient du GPL-3.0 (espeak-ng), et sa
# distribution à un tiers emporte les obligations de la GPL sur l'ensemble.
# `piper-tts` (GPL aussi) reste EXCLU : il n'est pas utilisé.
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
        # kokoro → misaki.espeak → phonemizer → segments → csvw → language_tags,
        # et les deux derniers maillons portent des DONNÉES que l'analyse ne
        # devine pas. Mesuré le 2026-09-25 avec `--essayer-moteurs` : « synthese »
        # tombait sur `language_tags/data/json/index.json`.
        "phonemizer", "language_tags",
        # espeak-ng : `espeak-ng.dll` et `espeak-ng-data/` (364 fichiers) — des
        # DONNÉES, que seul `collect_all` ramène. Voir la décision en tête.
        "espeakng_loader",
        "TTS",                   # coqui-tts — XTTS ; ses POIDS restent dehors
        "sounddevice", "soundfile", "librosa", "numpy", "PIL",
    ]



def _standard_des_mods(racine="."):
    """La bibliothèque STANDARD que les mods livrés importent.

    **Les mods ne sont pas analysés** — ils sont exclus plus bas, ils se
    déposent à côté de l'exécutable. Or PyInstaller n'embarque de la
    bibliothèque standard que ce que l'analyse a VU importer. Tout module
    standard qu'un mod est seul à employer est donc absent du paquet, et le
    mod tombe sur `ModuleNotFoundError` au chargement.

    Mesuré le 2026-09-29, après un paquet déposé sur un autre poste :
    `MCP/courriel` importe `imaplib` et `poplib`, que rien dans `core/` ne
    touche. Le mod courriel ne se chargeait dans AUCUN paquet.

    On relève donc les imports des mods du dépôt — par l'arbre syntaxique,
    sans rien exécuter — et l'on ne garde que ce qui est de la bibliothèque
    standard. Les paquets tiers, eux, se déclarent dans `PAQUETS` : leurs
    données et leurs binaires ne se devinent pas d'un nom.
    """
    import ast
    import sys
    from pathlib import Path
    standard = set(getattr(sys, "stdlib_module_names", ()))
    trouves = set()
    for espace in ("AIConnector", "MCP"):
        for fichier in sorted((Path(racine) / espace).rglob("*.py")):
            if "__pycache__" in fichier.parts:
                continue
            try:
                arbre = ast.parse(fichier.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeDecodeError) as e:
                print(f"[IVA.spec] « {fichier} » illisible, ses imports ne "
                      f"sont pas relevés ({e})")
                continue
            for noeud in ast.walk(arbre):
                noms = []
                if isinstance(noeud, ast.Import):
                    noms = [a.name for a in noeud.names]
                elif (isinstance(noeud, ast.ImportFrom) and noeud.level == 0
                      and noeud.module):
                    noms = [noeud.module]
                trouves.update(n for n in noms
                               if n.split(".")[0] in standard)
    return sorted(trouves)


STANDARD_DES_MODS = _standard_des_mods()
print(f"[IVA.spec] bibliothèque standard des mods livrés : "
      f"{len(STANDARD_DES_MODS)} modules")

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
    hiddenimports=caches + STANDARD_DES_MODS + [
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
        # ⚠ GPL-3.0 — voir l'en-tête. `espeakng_loader` en est SORTI le
        # 2026-09-25, sur décision ; piper reste dehors, inutilisé.
        "piper", "piper_tts", "piper_phonemize",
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
