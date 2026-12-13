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
"""Le stockage volatil — où va ce que le sas doit matérialiser. § 4.4.

> **Ce que le sas matérialise ne va JAMAIS dans `workspace/`.**

Ces images vivaient dans le dossier de projet : sauvegardé, synchronisé, indexé
par la recherche du poste, conservé indéfiniment. Une capture d'écran d'un
dossier patient y restait des années sans que personne ne l'ait décidé.

Elles vivent désormais dans un dossier temporaire système **nommé par le PID**,
et le nommage par PID n'est pas cosmétique : c'est ce qui permet de purger au
démarrage **les seules sessions mortes**. Purger « tout ce qui traîne »
effacerait le dossier d'une seconde instance en train de téléverser.

Trois règles, et la troisième est celle qu'on oublie :

  1. la priorité reste la RAM — on ne matérialise que ce qui l'exige (§ 7.4) ;
  2. la purge de démarrage ne touche que les PID qui ne tournent plus ;
  3. **la purge d'arrêt vient APRÈS la fermeture des connecteurs.** Un
     téléversement en cours lit un fichier ; l'effacer sous ses pieds produit
     une erreur que personne ne sait relier à un arrêt.
"""

from __future__ import annotations

import logging
import os
import sys
import re
import shutil
import tempfile
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.volatil")

PREFIXE = "vocalagent-"
_NOM = re.compile(rf"^{re.escape(PREFIXE)}(\d+)$")


def dossier_volatil(actif: bool = True, racine: Optional[Path] = None) -> Path:
    """Le dossier de session. Créé au besoin.

    `actif=False` (réglage `core.images_ephemeres`) rend un dossier volatil
    quand même : le réglage gouverne la PURGE, pas l'emplacement. Mettre les
    captures dans le projet parce qu'on a décoché « éphémère » rouvrirait
    précisément ce que ce module ferme.
    """
    base = Path(racine) if racine else Path(tempfile.gettempdir())
    d = base / f"{PREFIXE}{os.getpid()}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _vivant(pid: int) -> bool:
    """Ce PID tourne-t-il encore ? Dans le doute, OUI.

    Se tromper en disant « mort » efface le dossier d'une session vivante ; se
    tromper en disant « vivant » laisse un dossier de plus dans %TEMP%. Les deux
    erreurs ne coûtent pas la même chose.

    **Mais un doute PERMANENT n'est plus de la prudence, c'est une panne.**
    Sous Windows, `os.kill(pid, 0)` ne lève pas `ProcessLookupError` pour un
    PID inexistant : il lève un `OSError` générique, que la clause « dans le
    doute, vivant » attrapait. Résultat : aucun PID n'était jamais déclaré
    mort, la purge n'effaçait RIEN, et `%TEMP%` accumulait indéfiniment les
    captures que ce module existe précisément pour ne pas garder. Le mécanisme
    ne disait rien et ne faisait rien — la pire des deux façons d'échouer.
    """
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        return _vivant_windows(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Le processus existe mais appartient à quelqu'un d'autre.
        return True
    except OSError:
        return True


# Le droit le plus FAIBLE qui permette d'interroger un processus : on veut
# savoir s'il existe, pas le toucher. Demander davantage ferait échouer la
# question sur les processus d'un autre utilisateur, donc les dirait morts.
_QUERY_LIMITED_INFORMATION = 0x1000
_ERREUR_PARAMETRE_INVALIDE = 87        # il n'y a pas de processus sous ce PID
_ERREUR_ACCES_REFUSE = 5               # il existe, mais il n'est pas à nous


def _vivant_windows(pid: int) -> bool:
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL,
                                    wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            k32.CloseHandle(h)
            return True
        err = ctypes.get_last_error()
        if err == _ERREUR_PARAMETRE_INVALIDE:
            return False
        if err == _ERREUR_ACCES_REFUSE:
            return True
        # Une erreur qu'on ne sait pas lire : on ne touche à rien.
        logger.debug("🗑️  PID %s : OpenProcess a rendu l'erreur %s", pid, err)
        return True
    except Exception as e:                                # noqa: BLE001
        logger.debug("🗑️  interrogation du PID %s impossible : %s", pid, e)
        return True


def purger_volatils(racine: Optional[Path] = None,
                    garder_pid: bool = True) -> int:
    """Efface les dossiers des sessions MORTES. Rend le nombre effacé.

    `garder_pid=False` à l'arrêt, pour effacer aussi le sien — et **seulement
    après avoir fermé les connecteurs** (voir l'entête).
    """
    base = Path(racine) if racine else Path(tempfile.gettempdir())
    if not base.is_dir():
        return 0
    efface = 0
    moi = os.getpid()
    try:
        entrees = list(base.iterdir())
    except OSError as e:
        logger.warning("🗑️  %s illisible : %s", base, e)
        return 0
    for d in entrees:
        m = _NOM.match(d.name)
        if not m or not d.is_dir():
            continue
        pid = int(m.group(1))
        if pid == moi and garder_pid:
            continue
        if pid != moi and _vivant(pid):
            continue
        try:
            shutil.rmtree(d, ignore_errors=False)
            efface += 1
        except OSError as e:
            # Un dossier qu'on ne peut pas effacer n'arrête rien : on le dit,
            # on passe. Le prochain démarrage réessaiera.
            logger.info("🗑️  %s n'a pas pu être effacé : %s", d.name, e)
    if efface:
        logger.info("🗑️  %d dossier(s) de session morte effacé(s)", efface)
    return efface


def deposer(octets: bytes, nom: str, dossier: Optional[Path] = None) -> Path:
    """Matérialise des octets — le DERNIER geste, quand le transport l'exige.

    Le nom est assaini : ce qui arrive ici vient parfois d'un modèle, et un nom
    de fichier est une chaîne comme une autre pour lui.
    """
    d = Path(dossier) if dossier else dossier_volatil()
    propre = _assainir(nom)
    cible = d / propre
    n = 2
    while cible.exists():
        tige = Path(propre).stem
        suffixe = Path(propre).suffix
        cible = d / f"{tige} ({n}){suffixe}"
        n += 1
    cible.write_bytes(octets)
    return cible


def _assainir(nom: str) -> str:
    """Un nom de fichier, et rien d'autre — pas un chemin.

    « ../../config.json » et « C:\\Windows\\system32\\x » sont des noms que le
    modèle peut proposer sans malice, par simple recopie de ce qu'il a lu. On
    ne garde que le dernier segment, et on retire ce que Windows refuse.
    """
    nom = str(nom).replace("\\", "/").rsplit("/", 1)[-1]
    nom = re.sub(r'[<>:"|?*\x00-\x1f]', "_", nom).strip(" .")
    return nom or "piece"


__all__ = ["dossier_volatil", "purger_volatils", "deposer", "PREFIXE"]
