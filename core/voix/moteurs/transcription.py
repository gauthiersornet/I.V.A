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
"""Whisper — qu'est-ce qui a été dit ?

`faster-whisper`, en local. Le modèle est un DOSSIER réglé dans l'onglet
Périphériques ; s'il manque, on le dit et l'on ne télécharge rien : un poste
de soin n'installe pas un demi-gigaoctet parce qu'une application en avait
besoin.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.transcription")


DEFAUT = "models/whisper-fast-base"


def dossier_du_modele(cfg) -> Path:
    """Le DOSSIER à ouvrir, résolu et vérifié. Lève s'il n'est pas là.

    Deux fautes tenaient dans la ligne qu'elle remplace, et elles se
    rejoignaient sur le même dégât : **charger un autre modèle que celui que
    l'écran affiche.**

    ① **Le chemin se résolvait contre le RÉPERTOIRE COURANT.** `models/
    whisper-fast-turbo` est relatif ; `Path(...).is_dir()` et `WhisperModel(...)`
    le cherchent donc là d'où l'on a lancé le programme, pas là où
    l'installation se trouve. Lancé depuis le dépôt, cela tombait juste par
    coïncidence. Depuis un raccourci — « Démarrer dans » vaut ce qu'il veut — ou
    depuis un exécutable posé ailleurs, cela ne désigne plus rien. Toute la
    configuration se résout contre la racine (`Config.chemin_absolu`, § 11.2) ;
    ce chargeur était le seul à ne pas le faire.

    ② **Un dossier introuvable ne devenait une erreur que HORS LIGNE.** La case
    décochée, la chaîne partait telle quelle à `WhisperModel`, qui n'y voit pas
    un chemin manquant mais un IDENTIFIANT DE DÉPÔT : il serait allé chercher au
    loin quelque chose portant à peu près ce nom. L'écran aurait affiché
    `models/whisper-fast-turbo`, le journal aussi, et un tout autre modèle
    aurait transcrit. « Travailler hors ligne » veut dire « ne télécharge rien »
    — jamais « accepte de charger autre chose ». La garde ne dépend donc plus
    d'elle.

    Ce que cela retire : désigner un modèle par son identifiant HuggingFace
    plutôt que par un dossier. Personne ne le faisait — la liste déroulante ne
    propose que des dossiers posés, et le défaut en est un.
    """
    brut = str(cfg.lire("core.whisper_path", DEFAUT) or DEFAUT)
    dossier = cfg.chemin_absolu("core.whisper_path") if hasattr(
        cfg, "chemin_absolu") else None
    dossier = Path(dossier) if dossier else Path(brut)
    if not dossier.is_dir():
        raise FileNotFoundError(
            f"le modèle Whisper est absent de « {dossier} » (réglé : "
            f"« {brut} »). Il se pose à la main : rien n'est téléchargé en "
            "silence, et rien d'autre n'est chargé à sa place.")
    return dossier


class Whisper(mt.Transcription):
    nom = "faster-whisper"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from faster_whisper import WhisperModel
        self.journal = journal or logger
        dossier = dossier_du_modele(cfg)
        chemin = str(dossier)
        materiel, calcul = _materiel()
        self.model = WhisperModel(chemin, device=materiel, compute_type=calcul)
        self.langue = str(cfg.lire("core.language", "fr") or "fr")
        # LE FAISCEAU EST LE SIEN, et rien ne l'écrase. J'avais écrit l'inverse
        # exact de l'archive : « faisceau 1 au fil de l'eau, la latence prime ».
        #
        # Les deux réglages ne diffèrent pas par gourmandise mais par OÙ PASSE
        # LA LATENCE. Sans carte, le décodage est le goulot : on découpe la
        # parole en phrases et on décode pendant que l'utilisateur parle encore
        # — le temps de calcul se cache derrière la parole, et **comme il est
        # caché, on peut se payer un beam LARGE**, donc une transcription plus
        # juste. Le profil de l'archive dit `streaming: True, beam: 5` sur CPU
        # et `False, 1` avec une carte : le contraire de ce que je forçais.
        #
        # Cocher « décoder au fil de la parole » — ce qu'il FAUT faire sur ce
        # poste — rabattait donc le faisceau à 1 et perdait la précision que
        # l'archive déclare gratuite. Et cela écrasait en silence le réglage
        # voisin : on posait 5, on ne l'obtenait jamais (invariant 8).
        #
        # ET IL SE RELIT À CHAQUE PHRASE, parce qu'il est déclaré « vif ».
        # Recopié ici, il gardait celui du jour où la session s'est ouverte :
        # l'écran promettait « s'applique tout de suite », le réglage se posait,
        # se sauvegardait — et le décodage continuait au faisceau du démarrage.
        # C'est gratuit : `beam_size` est un paramètre de `transcribe()`, pas du
        # chargement du modèle. (La LANGUE, elle, est bien recopiée : Kokoro
        # charge son gabarit avec, d'où son régime « redémarrage ».)
        self.cfg = cfg
        # LE CHEMIN ENTIER, PAS LE NOM DU DOSSIER. « whisper-fast-turbo » ne
        # prouve rien : il y en a un dans l'installation, un autre à côté de
        # l'exécutable, un troisième dans un cache. Quand on cherche pourquoi la
        # transcription n'est pas celle qu'on attend, la seule ligne utile est
        # celle qui dit QUEL dossier a été ouvert.
        self.journal.info("🎧 Whisper chargé (%s, %s, faisceau %d)",
                          dossier, calcul, self.faisceau)

    @property
    def faisceau(self) -> int:
        """Relu à CHAQUE phrase — le réglage est déclaré « vif » (§ 6.3)."""
        try:
            return max(1, int(self.cfg.lire("core.stt_beam_size", 5) or 5))
        except (TypeError, ValueError):
            return 5

    def transcrire(self, audio, amorce: str = "") -> str:
        """Exactement l'appel de la version archivée, et rien de plus.

        J'avais coupé `vad_filter` et ajouté une normalisation de niveau, en
        expliquant que la seconde VAD jetait ce que la première avait retenu.
        Le raisonnement se tenait ; la PRÉMISSE était fausse. Whisper recevait
        du silence pour une tout autre raison — une trame empilée sans copie,
        sur un tampon que PortAudio réutilise — et l'archive, elle, marchait
        avec ce même `vad_filter=True` depuis toujours.

        **Règle retenue : là où l'archive marchait, on prend l'archive.** On ne
        s'en écarte qu'avec une mesure, jamais avec une explication.
        """
        segments, _info = self.model.transcribe(
            audio.astype("float32"), language=self.langue,
            beam_size=self.faisceau, vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
            # Le contexte des segments précédents : sans lui, chaque morceau
            # est transcrit comme s'il commençait une phrase.
            initial_prompt=amorce or None)
        return " ".join(s.text.strip() for s in segments).strip()


def _materiel() -> tuple[str, str]:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda", "float16"
    except Exception:                                         # noqa: BLE001
        pass
    return "cpu", "int8"


__all__ = ["Whisper"]
