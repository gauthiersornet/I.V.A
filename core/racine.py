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
"""OÙ L'INSTALLATION SE TROUVE — une seule réponse pour tout le programme.

Tout ce qui n'est pas le corps vit À CÔTÉ, et se désigne relativement à cette
racine : `config.json`, `AIConnector/`, `MCP/`, `models/`, `mes_voix/` (les
carnets de voix), `workspace/`. C'est déjà la règle de `core/config.py` — « tout
chemin de la configuration est relatif à la racine » — et ce fichier ne fait que
répondre à la question que cette règle suppose résolue.

**Elle était calculée quatre fois, à trois profondeurs différentes** :
`parent.parent.parent` dans la fenêtre, `parents[3]` chez les moteurs et la
synthèse, `parents[1]` dans le relevé des modèles. Quatre copies d'un même fait,
donc quatre occasions de diverger — et une seule à corriger le jour où la place
du fichier change.

**Et packagé, les quatre étaient FAUSSES.** Dans un exécutable, `__file__` ne
désigne plus un fichier du disque mais une entrée du paquet, dépliée dans un
dossier temporaire que le système efface à la fermeture. Ce que ça donnait :
`HF_HOME` sous le temporaire — donc, hors ligne, des modèles jamais trouvés ;
le relevé de `models/` vide, donc la liste « Modèle de transcription » vide ;
et `espaces()` cherchant les mods dans le temporaire, donc AUCUN mod. Le tout
sans une faute visible : l'application démarre, et tout est grisé.

**Deux lieux, jamais confondus.**

    racine_installation()   ce qu'on LIT ET ÉCRIT, à côté de l'exécutable.
                            Elle survit à la fermeture, l'utilisateur y dépose
                            ses mods et ses modèles.
    ressources()            ce que le PAQUET transporte, en lecture seule,
                            effacé à l'arrêt. Le corps n'y range rien
                            aujourd'hui ; le jour où il y rangera quelque
                            chose, ce sera là et pas dans l'autre.

Les confondre, c'est écrire dans un dossier qui n'existera plus au prochain
démarrage — une perte silencieuse, jamais une erreur.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.racine")

# Le dossier où un mod DÉPOSÉ peut apporter ses propres dépendances. Voir
# `brancher_libs`.
LIBS = "libs"


def gelee() -> bool:
    """Tourne-t-on depuis un exécutable packagé ?

    `sys.frozen` est posé par les empaqueteurs (PyInstaller, cx_Freeze). Il
    n'existe pas en mode source, d'où le `getattr` : lire l'attribut
    directement lèverait partout ailleurs.
    """
    return bool(getattr(sys, "frozen", False))


def racine_installation() -> Path:
    """La racine de l'installation. **Jamais celle du paquet.**

    Packagé, c'est le dossier de l'exécutable : ce que l'utilisateur voit, où
    il dépose ses mods, et ce qui reste après la fermeture. En mode source,
    c'est le dossier qui contient `core/` — soit le parent de ce fichier-ci.

    Le relevé sert aussi AVANT qu'une configuration existe (premier démarrage,
    banc lancé à sec) ; exiger un `Config` pour lister un dossier ferait
    dépendre l'écran de réglages de ce qu'il est justement en train de régler.
    Quand un `Config` est là, c'est SA racine qui prime : elle sait où
    l'installation se trouve, y compris lancée depuis un autre répertoire.
    """
    if gelee():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def ressources() -> Path:
    """Ce que le paquet transporte — **en lecture seule, et éphémère.**

    Hors paquet, c'est la racine : en mode source, le corps et ses ressources
    sont au même endroit, et distinguer les deux compliquerait tous les
    appelants pour un cas qui n'existe pas encore.
    """
    depliage = getattr(sys, "_MEIPASS", None)
    if gelee() and depliage:
        return Path(depliage).resolve()
    return racine_installation()


def brancher_libs(racine: Optional[Path] = None,
                  journal: Optional[logging.Logger] = None) -> Optional[Path]:
    """Ouvre `libs/` aux mods déposés. Rend le dossier retenu, ou `None`.

    **Le paquet fige un jeu de dépendances, et un mod déposé plus tard n'y
    figure pas.** Le registre vérifie ce qu'un manifeste déclare avec
    `find_spec` : dans un exécutable, `find_spec` ne voit que ce qui a été gelé.
    Sans ce dossier, « déposer un `.py` » se limiterait donc à la bibliothèque
    standard, et la promesse du dépôt — un mod ne s'installe pas, il se dépose —
    ne vaudrait plus que pour les mods écrits avant le paquet.

    **En TÊTE de `sys.path`**, et c'est un choix qui se paie : une version
    posée là masque celle du paquet. C'est ce qu'on veut — dépanner un mod sans
    reconstruire l'exécutable — mais cela veut dire qu'un dossier `libs/` oublié
    peut expliquer un comportement qu'aucune version du dépôt ne reproduit. D'où
    la ligne de journal : ce qui modifie ce que le programme importe doit se
    lire au démarrage, pas se déduire.

    **Avant toute découverte de mods**, `--montrer-config` compris : ce rapport
    dit quel mod est grisé et pourquoi, et il le dirait de travers s'il jugeait
    les dépendances avant que leur dossier soit branché.
    """
    j = journal or logger
    base = Path(racine) if racine else racine_installation()
    dossier = base / LIBS
    if not dossier.is_dir():
        return None
    chemin = str(dossier)
    if chemin in sys.path:
        return dossier
    sys.path.insert(0, chemin)
    # ON COMPTE CE QU'IL Y A DEDANS. « libs/ branché » sur un dossier vide se
    # lit comme une explication alors que ce n'en est pas une.
    try:
        n = sum(1 for _ in dossier.iterdir())
    except OSError:                                           # noqa: BLE001
        n = -1
    j.info("📦 %s branché en tête des imports (%s) — ce qui s'y trouve MASQUE "
           "ce que le paquet embarque", chemin,
           f"{n} entrée(s)" if n >= 0 else "contenu illisible")
    return dossier


def peut_ecrire(racine: Optional[Path] = None) -> tuple[bool, str]:
    """Pourra-t-on ENREGISTRER les réglages ? `(True, "")`, ou le motif.

    **On ne crée pas un `config.json` par défaut, et on ne se tait pas non
    plus.** Les deux moitiés comptent :

    Rien n'est écrit tant que personne n'a cliqué 💾 — `cf.enregistrer` n'a
    qu'un appelant, le bouton. C'est voulu : écrire dans un dossier
    d'installation un fichier que personne n'a demandé, au premier démarrage,
    est exactement le genre de geste que ce programme refuse de faire ailleurs.

    Mais un exécutable ne vit plus forcément là où on peut écrire — `Program
    Files`, un partage en lecture seule, un dossier verrouillé par stratégie.
    L'application démarrerait parfaitement, laisserait régler le micro, le
    cerveau, les droits, et **c'est au premier 💾 que l'écriture échouerait**,
    après le travail. On le dit donc au démarrage, à l'heure où ça ne coûte
    qu'un déplacement de dossier.

    Deux verrous distincts, et le second se rate facilement : le DOSSIER doit
    accepter une création — `enregistrer` y dépose aussi un `.bak` — et le
    `config.json` DÉJÀ LÀ doit être inscriptible. Un fichier marqué en lecture
    seule dans un dossier parfaitement ouvert passe la première épreuve et
    casse à la seconde.

    Ne lève jamais : un diagnostic qui tombe ne diagnostique plus rien.
    """
    base = Path(racine) if racine else racine_installation()
    if not base.is_dir():
        return False, (f"le dossier de l'installation « {base} » n'existe "
                       "pas : les réglages ne pourront pas être enregistrés")
    fichier = base / "config.json"
    if fichier.exists():
        if not os.access(fichier, os.W_OK):
            return False, (f"« {fichier} » est en LECTURE SEULE : 💾 "
                           "Enregistrer échouera, et les réglages faits en "
                           "séance seront perdus à la fermeture")
        # Le dossier reste à éprouver : le `.bak` de `cf.enregistrer` s'y crée.
    essai = base / ".iva-essai-ecriture"
    try:
        try:
            with open(essai, "x"):
                pass
        except FileExistsError:
            # Un reliquat d'un essai précédent : la preuve est déjà faite.
            pass
        essai.unlink(missing_ok=True)
    except OSError as e:
        return False, (f"on ne peut pas écrire dans « {base} » ({e.strerror or e}) "
                       ": 💾 Enregistrer échouera. Poser l'installation dans "
                       "un dossier inscriptible.")
    return True, ""


__all__ = ["gelee", "racine_installation", "ressources", "brancher_libs",
           "peut_ecrire", "LIBS"]
