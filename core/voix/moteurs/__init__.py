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
"""Les MOTEURS de la chaîne vocale — les contrats, et rien d'autre. § 4.2.

Cinq métiers, cinq contrats, et ils sont ici pour une raison qui gouverne tout
le dossier : **la logique de la chaîne vocale doit s'éprouver sans modèle.**
Charger Whisper prend des secondes et un demi-gigaoctet ; une machine
d'assemblage n'en a pas ; et surtout, un banc qui dépend d'un modèle ne dit
plus si le code est juste — il dit si le modèle est là.

    Ecoute         y a-t-il de la parole dans cette trame ?      (Silero VAD)
    Transcription  qu'est-ce qui a été dit ?                     (Whisper)
    Synthese       prononcer ce texte                            (Kokoro/Piper)
    Empreinteur    le VECTEUR d'une voix                         (pyannote)
    FinDeTour      la phrase est-elle finie ? — sur le SENS      (ONNX)

**Trois règles communes.**

1. **La dépendance est VÉRIFIÉE, jamais installée en silence.** Un moteur
   absent le dit et rend `None` ; il ne télécharge rien, il ne se remplace pas
   par un autre. Un poste de soin n'installe pas de logiciel parce qu'une
   application en avait besoin.
2. **L'import est TARDIF.** `import torch` en tête de module coûte des
   secondes au démarrage même quand la voix est coupée — et fait échouer
   l'application entière si la pile audio est cassée, alors que tout le reste
   marcherait.
3. **Un moteur qui tombe tombe SEUL.** Il rend `None` ou une valeur neutre, il
   ne lève pas dans le fil audio : une exception dans la boucle de capture
   arrête l'écoute sans que personne ne le voie.
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Iterator, Optional, Sequence

# Une seule définition de la racine, et surtout une seule qui tienne quand le
# corps est packagé : là, `__file__` désigne une entrée dépliée dans un dossier
# temporaire, et les caches seraient partis avec lui à la fermeture.
from core.racine import racine_installation

logger = logging.getLogger("core.voix.moteurs")


def _poser_environnement() -> None:
    """AVANT tout import de torch, pyannote ou TTS. § 4.4.

    **Aucune statistique d'usage ne doit sortir du poste.** pyannote,
    transformers et huggingface_hub remontent par défaut ce qu'ils ont chargé,
    avec la version et la plateforme. Sur un poste de soin, c'est une fuite —
    petite, régulière, et que personne ne voit passer.

    Ces variables ne se lisent qu'au premier import de la bibliothèque : les
    poser plus tard ne coupe rien. C'est pour cela qu'elles sont ici, dans le
    paquet que tout adaptateur importe, et non dans chaque adaptateur.

    Et les caches vont SOUS l'installation : un modèle rangé dans le profil de
    l'utilisateur suit la personne, pas le poste — on le retrouve sur une
    machine où l'on croyait n'avoir rien mis.
    """
    racine = racine_installation()
    for var, valeur in (("HF_HOME", racine / "models" / "huggingface"),
                        ("TTS_HOME", racine / "models" / "tts")):
        os.environ.setdefault(var, str(valeur))
    for var in ("HF_HUB_DISABLE_TELEMETRY", "DISABLE_TELEMETRY",
                "DO_NOT_TRACK", "TRANSFORMERS_NO_ADVISORY_WARNINGS",
                "HF_HUB_DISABLE_SYMLINKS_WARNING"):
        os.environ.setdefault(var, "1")


_poser_environnement()

# La fréquence de travail de TOUTE la chaîne. Silero, Whisper et pyannote
# l'attendent ; rééchantillonner à chaque étage coûterait du temps et de la
# qualité, alors on capture directement là.
SR = 16000

# La taille d'une trame soumise à la VAD. Silero est entraîné sur 512
# échantillons à 16 kHz — soit 32 ms — et lui en donner d'autres rend des
# probabilités qui n'ont pas de sens plutôt qu'une erreur.
TRAME = 512

ECOUTE, TRANSCRIPTION, SYNTHESE, EMPREINTE, FIN_DE_TOUR, CHEVAUCHEMENT = (
    "ecoute", "transcription", "synthese", "empreinte", "fin_de_tour",
    "chevauchement")
METIERS = (ECOUTE, TRANSCRIPTION, SYNTHESE, EMPREINTE, FIN_DE_TOUR,
           CHEVAUCHEMENT)

# LA CHUTE DE PROBABILITÉ EN FIN DE PHRASE QUI FAIT ATTENDRE, par défaut. Ici
# parce que deux étages la lisent — le moteur qui la mesure, l'écouteur qui
# en décide — et que deux copies d'un même chiffre finissent par diverger.
# Le réglage `chute_fin_de_phrase` la remplace ; zéro éteint l'indice.
#
# MESURÉ le 2026-09-29 — 40 phrases finies (dont 16 réponses courtes) et 72
# coupées, moitié en son propre, moitié en son difficile. Phrases coupées VUES
# / phrases finies retenues À TORT :
#
#                              small              turbo
#     plus faible < 0,50     25/72  15/40       14/72   7/40   ← seuil ABSOLU
#     chute > 0,40           28/72   8/40       15/72   1/40
#     chute > 0,50           20/72   5/40       13/72   1/40
#     chute > 0,60           15/72   4/40       10/72   1/40
#     le détecteur, seul     30/72   1/40       25/72   2/40
#     les trois indices      45/72   6/40       34/72   3/40   (chute à 0,50)
#
# Le seuil ABSOLU est à écarter : il retient 15 phrases finies sur 40, parce
# que dans le bruit aucun jeton n'est sûr. La CHUTE tient. À 0,50 elle voit
# une coupe sur quatre et retient à tort une phrase finie sur huit — presque
# toutes en son difficile, et toutes finissant sur un mot que Whisper a mal
# écrit (« brancardage », « quatorze ») : l'indice dit « la fin est
# douteuse », et une fin douteuse n'est pas toujours une fin absente.
# Les réponses courtes ne sont jamais retenues : sous sept jetons, il n'y a
# pas de « reste » à quoi comparer la fin.
#
# ⚠ Voix de synthèse, coupes mécaniques : elle termine chaque coupe d'une
# intonation descendante, ce qu'une personne qui hésite ne fait pas.
CHUTE_DEFAUT = 0.5


class Moteur(ABC):
    """Ce que tout moteur sait dire de lui-même."""

    nom: str = "?"

    def disponible(self) -> bool:
        return True

    def fermer(self) -> None:
        pass


class Ecoute(Moteur):
    """La détection de parole. § 4.2."""

    @abstractmethod
    def probabilite(self, trame) -> float:
        """[0..1] pour UNE trame de `TRAME` échantillons à `SR`.

        Une trame trop faible vaut **zéro**, pas « je ne sais pas » : elle
        compte comme du silence, le flux n'est pas interrompu et les
        temporisations continuent de tourner.
        """

    def reinitialiser(self) -> None:
        """Entre deux tours. Silero garde un état récurrent, et le traîner
        d'un tour à l'autre fait entendre la fin du précédent."""


class Transcription(Moteur):
    """La reconnaissance de la parole."""

    @abstractmethod
    def transcrire(self, audio, amorce: str = "") -> str:
        """Le texte, ou une chaîne vide. **Jamais `None`.**

        `amorce` porte le contexte des segments précédents : au fil de l'eau,
        c'est ce qui évite que chaque morceau soit transcrit comme s'il
        commençait une phrase.
        """


class Synthese(Moteur):
    """La voix de l'assistant."""

    @abstractmethod
    def prononcer(self, texte: str):
        """Le signal, à `SR`. `None` si l'on n'a pas su prononcer.

        `None` n'est pas du silence : l'appelant DOIT pouvoir dire « je n'ai
        pas pu le dire » plutôt que de laisser croire à un blanc.
        """

    def voix(self) -> list[str]:
        """Les voix offertes — pour la liste déroulante (§ 6.5)."""
        return []

    def signature(self) -> str:
        """CE QUI IDENTIFIE LA VOIX PRONONCÉE — moteur ET voix choisie.

        L'empreinte que le carnet garde de l'assistant est celle que le MICRO
        entend : elle dépend donc du micro (c'est le carnet), mais aussi du
        moteur et de la voix. Passer de Kokoro à Piper, ou changer de voix
        Kokoro, produit un timbre entièrement différent — et l'assistant, comparé
        à une empreinte périmée, ne se reconnaît plus : il se coupe lui-même à la
        première syllabe, ou pire, se prend pour l'utilisateur.
        """
        return str(getattr(self, "nom", "") or "synthese")


class Empreinteur(Moteur):
    """Le vecteur d'une voix. **On ne garde que les vecteurs** (§ 4.2)."""

    @abstractmethod
    def empreinte(self, audio) -> Optional[Sequence[float]]:
        """Le vecteur, ou `None` — jamais un vecteur au hasard.

        `None` doit rester distinct d'un vecteur nul : l'un veut dire « je ne
        sais pas », l'autre serait comparé et rendrait des similarités.
        """


class Chevauchement(Moteur):
    """COMBIEN de voix parlent en même temps — jamais lesquelles.

    Ce métier ne sert qu'à UNE décision : couper la synthèse. Deux voix
    pendant que l'assistant parle, c'est que quelqu'un le coupe — l'une des
    deux est forcément la sienne. Aucune attribution ne se fait là-dessus : un
    morceau qui porte deux voix n'appartient à personne et se jette.
    """

    @abstractmethod
    def part_melangee(self, audio) -> Optional[float]:
        """[0..1] la part des trames à DEUX voix, ou `None` si l'on ne sait.

        `None` et `0.0` ne veulent pas dire la même chose : le premier laisse
        douter, le second AFFIRME qu'une seule voix parle. Les confondre ferait
        conclure « personne ne me coupe » là où l'on n'a rien mesuré.

        C'est la réponse du TEMPS RÉEL, qui n'a que sept cents millisecondes
        et n'a pas besoin de savoir où.
        """

    @abstractmethod
    def decouper(self, audio, lissage_s: float = 0.15):
        """Les bornes : la liste des tranches, et qui parle dans chacune.

        La réponse du fil de travail, qui a le temps. Les locuteurs y sont des
        indices LOCAUX au segment — jamais des identités : nommer est le
        métier du carnet, pas celui d'un modèle qui ne l'a jamais lu.
        """


class FinDeTour(Moteur):
    """A-t-on fini de parler ? Sur le SENS, pas sur le silence."""

    @abstractmethod
    def probabilite(self, texte: str, precedent: str = "") -> float:
        """[0..1] que la phrase soit terminée.

        Rendre `1.0` quand on ne sait pas : la conséquence est alors le
        comportement d'avant — on se fie au silence — au lieu d'une attente
        qui ne finit jamais.
        """


# ============================================================================
# Le chargement
# ============================================================================
def charger(metier: str, cfg, journal: Optional[logging.Logger] = None
            ) -> Optional[Moteur]:
    """Le moteur réel de ce métier, ou `None` s'il n'est pas disponible.

    **`None` et non une exception**, et ce n'est pas de la complaisance : la
    chaîne vocale doit pouvoir démarrer à moitié. Sans synthèse on lit à
    l'écran ; sans détecteur de fin de tour on se fie au silence ; sans
    empreinte on présume un seul utilisateur. Faire tomber le tout parce qu'un
    modèle manque priverait de ce qui marchait.
    """
    j = journal or logger
    if bool(cfg.lire("core.offline_models", True)):
        # HORS LIGNE : plus aucune requête vers Hugging Face. Les modèles
        # doivent être déjà en cache. Un téléchargement qui démarre tout seul
        # au premier mot est le pire moment possible — et sur un poste de soin,
        # ce n'est pas à l'application d'en décider.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        if metier == ECOUTE:
            from core.voix.moteurs.ecoute import SileroVAD
            return SileroVAD(seuil_db=float(cfg.lire("core.mic_gate_db",
                                                     -55.0)), journal=j)
        if metier == TRANSCRIPTION:
            from core.voix.moteurs.transcription import Whisper
            return Whisper(cfg, journal=j)
        if metier == SYNTHESE:
            from core.voix.moteurs.synthese import charger_synthese
            return charger_synthese(cfg, journal=j)
        if metier == EMPREINTE:
            from core.voix.moteurs.empreinte import Pyannote
            return Pyannote(cfg, journal=j)
        if metier == FIN_DE_TOUR:
            from core.voix.moteurs.fin_de_tour import Semantique
            return Semantique(cfg, journal=j)
        if metier == CHEVAUCHEMENT:
            from core.voix.moteurs.chevauchement import Segmentation
            return Segmentation(cfg, journal=j)
    except ImportError as e:
        # La dépendance est VÉRIFIÉE, jamais installée. On dit ce qui manque et
        # comment l'obtenir — pas « erreur ».
        j.warning("🎧 « %s » indisponible : %s. La dépendance se pose à la "
                  "main, jamais en silence.", metier, e)
        return None
    except Exception as e:                                    # noqa: BLE001
        # LA TRACE COMPLÈTE QUAND ON LA DEMANDE (journal en DEBUG — c'est ce
        # que fait `--essayer-moteurs`) : « n'a pas pu se charger : [Errno 2]
        # … » dit le fichier, pas la ligne qui l'a cherché ni pourquoi là.
        j.warning("🎧 « %s » n'a pas pu se charger : %s", metier, e,
                  exc_info=j.isEnabledFor(logging.DEBUG))
        return None
    j.warning("🎧 métier inconnu : %s", metier)
    return None


__all__ = ["SR", "TRAME", "METIERS", "ECOUTE", "TRANSCRIPTION", "SYNTHESE",
           "EMPREINTE", "FIN_DE_TOUR", "CHEVAUCHEMENT", "Moteur", "Ecoute",
           "Transcription", "Synthese", "Empreinteur", "FinDeTour",
           "Chevauchement", "charger"]
