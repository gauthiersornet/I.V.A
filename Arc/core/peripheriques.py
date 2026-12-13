#!/usr/bin/env python3
"""Les périphériques audio — les découvrir, et les retrouver. § 4.2.

Deux gestes, et le second est celui qu'on oublie.

  • **Lister** ce que la machine offre, pour que l'utilisateur choisisse dans
    une liste plutôt que de deviner un numéro ;
  • **RETROUVER** l'appareil choisi au démarrage suivant. C'est là que tout se
    joue : un index de périphérique n'est pas stable. Débrancher un casque,
    ajouter une webcam, redémarrer avec le Bluetooth éteint — et l'index 1 ne
    désigne plus le même micro. On enregistre donc le NOM, et l'on cherche
    l'index à chaque ouverture.

D'où deux réglages plutôt qu'un : `input_device_name` (ce qu'on choisit) et
`input_device` (un index forcé, rangé dans les réglages fins, pour le jour où
deux appareils portent le même nom).

`sounddevice` est absent sur un poste sans audio, et ce n'est pas une panne :
la liste est vide, le champ le dit, et le reste de l'application tourne.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("core.peripheriques")

ENTREE, SORTIE = "entree", "sortie"


def _sd():
    try:
        import sounddevice as sd
        return sd
    except Exception as e:                                    # noqa: BLE001
        logger.info("🎤 pas de sounddevice (%s) — aucun périphérique listé", e)
        return None


def lister(sens: str = ENTREE) -> list[str]:
    """Les noms des appareils, sans doublon, dans l'ordre du système.

    Le NOM seul, pas « 1 · ReSpeaker » : ce qui est enregistré doit être ce qui
    sera recherché, sinon il faut découper une chaîne au chargement, et un jour
    quelqu'un mettra un « · » dans le nom d'un appareil.
    """
    sd = _sd()
    if sd is None:
        return []
    canal = "max_input_channels" if sens == ENTREE else "max_output_channels"
    noms, vus = [], set()
    try:
        for appareil in sd.query_devices():
            if appareil.get(canal, 0) <= 0:
                continue
            nom = str(appareil.get("name", "")).strip()
            if nom and nom not in vus:
                vus.add(nom)
                noms.append(nom)
    except Exception as e:                                    # noqa: BLE001
        logger.warning("🎤 énumération impossible : %s", e)
        return []
    return noms


def defaut(sens: str = ENTREE) -> str:
    """Le nom de l'appareil que le système utilise par défaut, ou ""."""
    sd = _sd()
    if sd is None:
        return ""
    try:
        index = sd.default.device[0 if sens == ENTREE else 1]
        if index is None or index < 0:
            return ""
        return str(sd.query_devices(index).get("name", "")).strip()
    except Exception:                                         # noqa: BLE001
        return ""


def index(nom: str, sens: str = ENTREE,
          force: Optional[int] = None) -> Optional[int]:
    """L'index de l'appareil qui porte ce nom. **Le nom fait foi.**

    `force` est l'échappatoire : quand deux appareils portent exactement le
    même nom, il n'y a rien à déduire, et l'utilisateur tranche.

    Rend `None` quand on ne trouve pas — ce qui vaut « le système décide »,
    pas « le premier venu ». Prendre l'index 0 par défaut ferait parler
    l'agent dans un appareil qu'on n'a pas choisi, sans que rien ne le dise.
    """
    if force is not None:
        return int(force)
    sd = _sd()
    if sd is None or not nom:
        return None
    canal = "max_input_channels" if sens == ENTREE else "max_output_channels"
    try:
        appareils = list(sd.query_devices())
    except Exception as e:                                    # noqa: BLE001
        logger.warning("🎤 énumération impossible : %s", e)
        return None
    # D'abord le nom EXACT, puis un préfixe : Windows tronque parfois les noms
    # longs d'un pilote à l'autre, et refuser tout net ferait chercher un
    # réglage qui a l'air juste.
    for exact in (True, False):
        for i, a in enumerate(appareils):
            if a.get(canal, 0) <= 0:
                continue
            n = str(a.get("name", "")).strip()
            if (n == nom) if exact else (n.startswith(nom[:24])):
                if not exact:
                    logger.info("🎤 « %s » retrouvé approximativement sous "
                                "« %s »", nom, n)
                return i
    logger.warning("🎤 « %s » est introuvable — le système décidera", nom)
    return None


def nom_effectif(cfg, sens: str = ENTREE) -> str:
    """Le nom du périphérique qui va VRAIMENT s'ouvrir.

    Réglage vide ne veut pas dire « aucun micro » : il veut dire « celui du
    système ». Prendre le champ tel quel donnait l'étiquette « defaut », donc
    un carnet nommé `signatures-defaut.npz` qui n'existe pas — alors que celui
    du micro branché était là, avec les voix dedans. On croyait avoir perdu
    ses empreintes, et le canal vocal ne s'ouvrait plus.
    """
    cle = "input_device_name" if sens == ENTREE else "output_device_name"
    nom = str(cfg.lire(f"core.{cle}", "") or "").strip()
    return nom or defaut(sens)


def rafraichir(cle: str) -> Optional[tuple[list, str]]:
    """Ce que le bouton ⟳ appelle pour les deux champs de périphérique."""
    if cle == "input_device_name":
        return lister(ENTREE), defaut(ENTREE)
    if cle == "output_device_name":
        return lister(SORTIE), defaut(SORTIE)
    return None


__all__ = ["lister", "defaut", "index", "rafraichir", "ENTREE", "SORTIE"]
