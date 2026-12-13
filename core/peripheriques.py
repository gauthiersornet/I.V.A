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


# ============================================================================
# LES ESSAYER — § 4.2
# ============================================================================
# Choisir un appareil dans une liste ne dit pas qu'il MARCHE. Un nom juste peut
# désigner une entrée muette — pilote endormi, prise mal enfoncée, volume
# d'entrée à zéro — et l'on ne s'en aperçoit qu'après avoir lancé une session,
# parlé trente secondes et vu qu'aucune phrase ne remonte. On cherche alors la
# panne dans Whisper, dans le seuil, dans le VAD : partout sauf dans la prise.
#
# L'essai se fait AVANT d'enregistrer, sur la valeur affichée à l'écran et non
# sur celle du fichier : c'est le moment où l'on vient de changer d'appareil
# qu'on veut savoir, pas au démarrage suivant.

SR_ESSAI = 16000
DUREE_ESSAI_S = 2.0


def _signal_essai(secondes: float = 0.6):
    """Deux notes, pas un bip. Un bip aigu se confond avec une alerte système
    et l'on ne sait plus si c'est notre application qui a répondu."""
    import numpy as np
    n = int(SR_ESSAI * secondes)
    t = np.arange(n, dtype="float32") / SR_ESSAI
    demi = n // 2
    son = np.concatenate([
        np.sin(2 * np.pi * 440.0 * t[:demi]),          # la
        np.sin(2 * np.pi * 659.25 * t[demi:]),         # mi
    ]).astype("float32")
    # Fondu aux deux bouts : sans lui, la coupure nette claque dans le
    # haut-parleur et s'entend comme un défaut de l'appareil qu'on teste.
    #
    # BORNÉ À LA MOITIÉ DU SIGNAL. À 20 ms fixes, un appel avec une durée plus
    # courte que le fondu levait un `ValueError` de diffusion — les deux bouts
    # se chevauchaient. Personne n'appelle ainsi aujourd'hui ; c'était un piège
    # posé pour le prochain.
    fondu = max(1, min(int(SR_ESSAI * 0.02), n // 2))
    son[:fondu] *= np.linspace(0.0, 1.0, fondu, dtype="float32")
    son[-fondu:] *= np.linspace(1.0, 0.0, fondu, dtype="float32")
    return son * 0.25


def essayer_sortie(nom: str = "", force: Optional[int] = None
                   ) -> tuple[bool, str]:
    """Joue deux notes sur la sortie désignée. Rend `(ok, ce qu'on en dit)`.

    **Bloque le fil appelant** — donc jamais celui de l'interface.
    """
    sd = _sd()
    if sd is None:
        return False, "sounddevice n'est pas installé — aucun son possible"
    cible = index(nom, SORTIE, force)
    try:
        sd.play(_signal_essai(), samplerate=SR_ESSAI, device=cible,
                blocking=True)
    except Exception as e:                                    # noqa: BLE001
        return False, f"« {nom or 'sortie par défaut'} » n'a rien joué : {e}"
    return True, (f"deux notes envoyées sur « {nom or 'la sortie du système'} »"
                  " — si tu n'as rien entendu, c'est l'appareil ou son volume")


def essayer_entree(nom: str = "", force: Optional[int] = None,
                   secondes: float = DUREE_ESSAI_S,
                   rejouer_sur: Optional[int] = None) -> tuple[bool, str]:
    """Écoute quelques secondes, MESURE, et rejoue ce qui a été capté.

    Le niveau seul ne suffit pas : un souffle de fond donne un chiffre
    honorable et l'on croirait le micro bon. S'entendre soi-même est le seul
    essai qui ne trompe pas — d'où la relecture immédiate.

    **Bloque le fil appelant.**
    """
    sd = _sd()
    if sd is None:
        return False, "sounddevice n'est pas installé — aucune écoute possible"
    import numpy as np
    cible = index(nom, ENTREE, force)
    try:
        pris = sd.rec(int(SR_ESSAI * secondes), samplerate=SR_ESSAI,
                      channels=1, dtype="float32", device=cible)
        sd.wait()
    except Exception as e:                                    # noqa: BLE001
        return False, f"« {nom or 'micro par défaut'} » n'a rien capté : {e}"

    signal = np.asarray(pris, dtype="float32").reshape(-1)
    if signal.size == 0:
        return False, "le micro a rendu zéro échantillon"
    crete = float(np.max(np.abs(signal)))
    efficace = float(np.sqrt(np.mean(signal ** 2)))
    # En décibels pleine échelle : c'est l'unité du seuil réglé juste au-dessus
    # dans le même onglet, et donner autre chose obligerait à convertir de tête.
    db = (20.0 * np.log10(crete) if crete > 1e-9 else -120.0)

    if crete < 1e-4:
        return False, (f"« {nom or 'le micro'} » est MUET (crête {db:.0f} dB) — "
                       "vérifie la prise, le volume d'entrée de Windows, et "
                       "que rien d'autre ne l'accapare")
    # LA RELECTURE EST L'ESSAI, pas un supplément : le chiffre dit qu'il entre
    # quelque chose, s'entendre dit que c'est bien SOI. Un ventilateur donne un
    # niveau honorable.
    try:
        sd.play(signal, samplerate=SR_ESSAI, device=rejouer_sur, blocking=True)
    except Exception as e:                                    # noqa: BLE001
        return True, (f"capté (crête {db:.0f} dB, moyenne "
                      f"{20 * np.log10(max(efficace, 1e-9)):.0f} dB) — "
                      f"mais la relecture a échoué : {e}")
    return True, (f"capté sur « {nom or 'le micro du système'} » : crête "
                  f"{db:.0f} dB, moyenne "
                  f"{20 * np.log10(max(efficace, 1e-9)):.0f} dB — tu viens de "
                  "te réentendre")


def essayer(cle: str, valeur: str, force_entree=None,
            force_sortie=None) -> tuple[bool, str]:
    """L'aiguillage du bouton d'essai, par clé de réglage.

    Symétrique de `rafraichir()` : l'interface ne sait pas ce qu'est un
    périphérique, elle passe une clé et une valeur.
    """
    if cle == "output_device_name":
        return essayer_sortie(valeur, force_sortie)
    if cle == "input_device_name":
        return essayer_entree(valeur, force_entree,
                              rejouer_sur=index("", SORTIE, force_sortie))
    return False, f"« {cle} » ne s'essaie pas"


# ============================================================================
# LES PERDRE, ET LES RETROUVER — § 4.2
# ============================================================================
# **PortAudio fige la liste des appareils quand il s'initialise.** C'est le
# fait dont tout le reste découle, et il ne se devine pas : tant que la
# bibliothèque n'est pas réinitialisée, `query_devices()` continue de décrire
# le monde tel qu'il était au lancement.
#
# Ce qu'on observe alors quand un casque sans fil s'éteint en séance : l'index
# retenu désigne toujours un appareil, l'ouverture échoue avec « Invalid device
# [-9996] », on retombe sur la sortie du système — et cela RECOMMENCE à chaque
# phrase, indéfiniment. Le casque rallumé n'y change rien : il n'est pas dans
# la liste que PortAudio a en tête. La séance est perdue sans qu'aucune erreur
# ne dise pourquoi ; il faut tout relancer.
#
# On réinitialise donc PortAudio, ce qui est le seul geste qui rafraîchisse
# vraiment l'énumération, puis on résout le nom à nouveau. Deux précautions :
#
#   • ça ne peut se faire QU'AUCUN FLUX OUVERT — un flux vivant pointe sur des
#     structures que `_terminate()` libère, et l'on planterait dans le pilote ;
#   • on ne le tente pas à chaque échec. Un appareil peut refuser une fréquence
#     sans avoir disparu, et réinitialiser pour ça coupe le son de tout le
#     monde. D'où le délai de garde.

DELAI_REPRISE_S = 5.0        # on ne bouscule pas le pilote plus souvent
_derniere_reprise = 0.0


def reinitialiser() -> bool:
    """Refait l'énumération de PortAudio. Rend True si elle a bougé.

    À n'appeler que sans flux ouvert. Le délai de garde évite qu'une rafale
    d'échecs — une phrase, c'est des dizaines de morceaux — ne relance la
    bibliothèque des dizaines de fois.
    """
    global _derniere_reprise
    import time
    sd = _sd()
    if sd is None:
        return False
    maintenant = time.monotonic()
    if maintenant - _derniere_reprise < DELAI_REPRISE_S:
        return False
    _derniere_reprise = maintenant
    avant = set(lister(ENTREE)) | set(lister(SORTIE))
    try:
        sd._terminate()
        sd._initialize()
    except Exception as e:                                    # noqa: BLE001
        logger.warning("🎧 réinitialisation audio impossible : %s", e)
        return False
    apres = set(lister(ENTREE)) | set(lister(SORTIE))
    partis, revenus = sorted(avant - apres), sorted(apres - avant)
    if partis:
        logger.warning("🎧 disparu(s) : %s", ", ".join(partis))
    if revenus:
        logger.info("🎧 revenu(s) : %s", ", ".join(revenus))
    return bool(partis or revenus)


def present(nom: str, sens: str = ENTREE) -> bool:
    """Cet appareil est-il là, MAINTENANT ? (sans réinitialiser)"""
    if not nom:
        return True                       # « celui du système » est toujours là
    return index(nom, sens) is not None


class Reprise:
    """Retrouver un appareil qui s'en est allé, sans noyer le journal.

    Un même incident se répète à chaque morceau de son : le dire à chaque fois
    rend le journal illisible et cache tout le reste — c'est ce qui s'est passé
    en séance, où l'avertissement a défilé cinquante fois pendant qu'on
    travaillait. On l'annonce donc UNE FOIS par situation, et l'on redit
    seulement quand la situation change.
    """

    def __init__(self, nom: str, sens: str = SORTIE, journal=None):
        self.nom, self.sens = nom, sens
        self.journal = journal or logger
        self.echecs = 0
        self._dits: set[str] = set()

    def _dire(self, niveau: str, message: str, *args) -> None:
        """Une phrase donnée n'est dite qu'UNE fois par situation.

        Retenir seulement la DERNIÈRE ne suffit pas : le cycle en émet deux —
        « je le cherche », puis « reste introuvable » — et elles se chassaient
        l'une l'autre, si bien que le journal les répétait en alternance. On
        retient donc l'ensemble, vidé dès que la situation change.
        """
        rendu = message % args if args else message
        if rendu in self._dits:
            return
        self._dits.add(rendu)
        getattr(self.journal, niveau)(rendu)

    def _repartir(self) -> None:
        self.echecs = 0
        self._dits.clear()

    def degradee(self) -> bool:
        """Parle-t-on en ce moment dans un appareil qu'on n'a pas choisi ?"""
        return self.echecs > 0

    def retrouver(self) -> bool:
        """Retente de mettre la main sur l'appareil, sans qu'il y ait eu d'échec.

        C'est le geste qui manquait. Une fois retombé sur la sortie du système,
        plus rien n'échoue — `None` s'ouvre toujours — donc plus rien ne
        déclenchait de recherche, et le casque rallumé restait ignoré jusqu'à
        la fin de la séance. Il faut donc regarder de soi-même, régulièrement,
        tant qu'on est en repli.
        """
        if not reinitialiser():
            return False
        if not present(self.nom, self.sens):
            return False
        self.journal.info("🎧 « %s » est revenu — on y retourne", self.nom)
        self._repartir()
        return True

    def echec(self, erreur: Exception) -> bool:
        """Un flux a refusé de s'ouvrir. Rend True si l'appareil est retrouvé.

        L'appelant réessaie alors ; sinon il retombe sur la sortie du système,
        et cette fois en le disant une seule fois.
        """
        self.echecs += 1
        self._dire("warning",
                   "🎧 « %s » ne s'ouvre plus (%s) — je le cherche", self.nom,
                   erreur)
        if not reinitialiser():
            return False
        if present(self.nom, self.sens):
            self._repartir()
            self.journal.info("🎧 « %s » retrouvé — on y retourne", self.nom)
            return True
        self._dire("warning",
                   "🎧 « %s » reste introuvable — la sortie du système prend "
                   "le relais, et je te préviendrai dès qu'il revient",
                   self.nom)
        return False

    def reussite(self) -> None:
        """Le flux s'est ouvert : on repart à zéro, silencieusement."""
        if self.echecs:
            self.journal.info("🎧 « %s » a repris", self.nom)
        self._repartir()


__all__ = ["lister", "defaut", "index", "nom_effectif", "rafraichir",
           "reinitialiser", "present", "Reprise",
           "essayer", "essayer_entree", "essayer_sortie",
           "ENTREE", "SORTIE", "SR_ESSAI", "DUREE_ESSAI_S"]
