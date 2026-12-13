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
"""La fin de tour SÉMANTIQUE — a-t-on fini de parler ?

Se fier au seul silence coupe la parole à qui réfléchit : « et ensuite il
faudrait… » suivi de deux secondes de pause n'est pas une phrase finie. Ce
modèle-ci lit le TEXTE et rend la probabilité que le tour soit terminé.

Il tourne sur le processeur, en quelques millisecondes, et il complète le
minuteur de silence — il ne le remplace pas : la patience reste bornée, sans
quoi une phrase jugée éternellement inachevée ne partirait jamais.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.voix.moteurs.fin_de_tour")

from core.voix import moteurs as mt


class Semantique(mt.FinDeTour):
    nom = "turn-detector"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        import onnxruntime as ort
        from transformers import AutoTokenizer
        self.journal = journal or logger
        dossier = Path(str(cfg.lire("core.turn_detector_path",
                                    "models/turn-detector")))
        if not dossier.is_dir():
            raise FileNotFoundError(
                f"le détecteur de fin de tour est absent de « {dossier} »")
        # LE MULTILINGUE RANGE SON MODÈLE SOUS `onnx/`. L'anglais le posait à
        # la racine (`model_quantized.onnx`) ; l'étiquette multilingue livre
        # `onnx/model_q8.onnx`. Ne regarder que le premier niveau rendait
        # « aucun .onnx » sur un dossier où tout était là — et l'on repartait
        # sur le silence sans savoir pourquoi. La racine d'abord, par respect
        # de l'ancien rangement ; le sous-dossier ensuite.
        onnx = next(iter(sorted(dossier.glob("*.onnx"))
                         + sorted((dossier / "onnx").glob("*.onnx"))), None)
        if onnx is None:
            raise FileNotFoundError(
                f"aucun .onnx dans « {dossier} » ni dans « {dossier / 'onnx'} »")
        # `local_files_only` : sans lui, un dossier incomplet part en
        # téléchargement silencieux et gèle le démarrage sans un mot.
        self._tok = AutoTokenizer.from_pretrained(str(dossier),
                                                  local_files_only=True)
        # On garde la FIN de la conversation : c'est elle qui dit si la phrase
        # est finie, pas son début.
        self._tok.truncation_side = "left"
        self._session = ort.InferenceSession(
            str(onnx), providers=["CPUExecutionProvider"])
        self._fin = self._tok.convert_tokens_to_ids("<|im_end|>")

        # ------------------------------------------------------------------
        # ANGLAIS OU MULTILINGUE ? Le savoir n'est pas un détail — MESURÉ.
        # ------------------------------------------------------------------
        # Deux variantes portent le même nom. La multilingue embarque
        # `languages.json`, ses seuils par langue ; l'anglaise non. Sur du
        # français, l'anglaise ne rend PAS des valeurs approximatives : elle
        # les écrase toutes à zéro. Relevé sur les mêmes phrases traduites —
        # « i would like two tickets please » → 0,991 ; « je voudrais deux
        # billets s'il vous plaît » → 0,000. Fins et milieux confondus.
        #
        # Or zéro veut dire « inachevé », donc le détecteur PROLONGE tout, et
        # ce faisant il ressemble à un détecteur prudent. Rien ne distingue
        # « il attend parce qu'il a compris » de « il attend parce qu'il ne
        # comprend rien » — c'est la panne la plus coûteuse à trouver, parce
        # qu'elle imite le bon fonctionnement.
        self._langues = (dossier / "languages.json")
        self._multilingue = self._langues.is_file()
        langue = str(cfg.lire("core.language", "fr") or "fr").lower()[:2]
        self.langue = langue
        self.muet = (not self._multilingue) and langue != "en"
        self.motif = ""
        # LE SEUIL EST CELUI DU MODÈLE, PAR LANGUE. `languages.json` porte,
        # pour chacune, la probabilité en dessous de laquelle la phrase est
        # tenue pour inachevée — et ces valeurs sont PETITES (0,006 à 0,011),
        # parce que le modèle répond « quel est le prochain jeton ? » et non
        # « la phrase est-elle finie ? ». Un seuil choisi de tête n'a aucune
        # raison de tomber juste : c'est celui-ci que l'écouteur prend quand
        # le réglage `eou_threshold` le lui laisse (0 = celui du modèle).
        self.seuils: dict = {}
        self.seuil: Optional[float] = None
        if self._multilingue:
            self.seuils = self._lire_les_seuils(self._langues)
            entree = self.seuils.get(langue) or {}
            try:
                self.seuil = float(entree.get("threshold"))
            except (TypeError, ValueError):
                self.seuil = None
        if self.muet:
            self.motif = (
                f"ce détecteur est le variant ANGLAIS (aucun languages.json "
                f"dans « {dossier} ») et la langue réglée est « {langue} » : "
                f"sur une autre langue il rend zéro partout, ce qui se lit "
                f"comme « jamais fini » et prolonge chaque tour. "
                f"Récupérer le variant multilingue, ou passer la langue à "
                f"« en ».")
            self.journal.warning("🎧 fin de tour NEUTRALISÉE — %s", self.motif)
        elif self._multilingue and self.seuil is None:
            # Multilingue, mais pas pour CETTE langue : on tranche quand même,
            # sur le seuil de repli, et on le dit — un seuil qui n'est pas le
            # sien se règle, il ne se devine pas.
            self.journal.warning(
                "🎧 détecteur de fin de tour chargé (%s, multilingue) — mais "
                "« %s » n'a pas de seuil dans languages.json (%s) : on prend "
                "le repli de l'écouteur", onnx.name, langue,
                ", ".join(sorted(self.seuils)) or "vide")
        else:
            self.journal.info(
                "🎧 détecteur de fin de tour chargé (%s, %s%s)", onnx.name,
                "multilingue" if self._multilingue else "anglais",
                f", seuil « {langue} » {self.seuil:.4f}"
                if self.seuil is not None else "")

    @staticmethod
    def _lire_les_seuils(chemin: Path) -> dict:
        """`languages.json`, ou un dictionnaire vide. Ne lève jamais : un
        fichier de seuils illisible ne prive pas du modèle qui est à côté."""
        import json
        try:
            brut = json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.warning("🎧 languages.json illisible (%s) — seuils ignorés",
                           e)
            return {}
        return brut if isinstance(brut, dict) else {}

    @staticmethod
    def normaliser(texte: str) -> str:
        """La normalisation du modèle : NFKC, minuscules, ponctuation retirée
        — apostrophes et tirets gardés, parce qu'ils font partie des mots."""
        t = unicodedata.normalize("NFKC", str(texte or "").lower())
        t = re.sub(r"[^\w\s'\-]", "", t)
        return re.sub(r"\s+", " ", t).strip()

    def probabilite(self, texte: str, precedent: str = "") -> float:
        """La probabilité que le tour soit FINI. 1.0 = fini, 0.0 = ça continue.

        **LA BALISE DE FIN SE RETIRE AVANT D'INTERROGER**, et c'est tout le
        mécanisme. Le modèle répond à « le prochain jeton est-il `<|im_end|>` ?
        » — donc il faut l'interroger À LA PLACE de cette balise, pas après
        elle. Le README du modèle est explicite : *« The final user message is
        left without the closing `<|im_end|>` token. »*

        Le gabarit, lui, la pose : il rend `<|im_start|><|user|>…<|im_end|>`.
        Interroger la dernière position revenait donc à demander « qu'est-ce
        qui suit la fin du message ? », question à laquelle le modèle répond
        très logiquement `<|im_start|>` — le message SUIVANT. On lisait la
        probabilité d'une balise là où elle ne pouvait pas tomber, et l'on
        obtenait un chiffre proche de zéro quoi qu'on dise.

        Et ce zéro se lit « inachevé » : le détecteur prolongeait chaque tour
        en donnant l'apparence de la prudence. Mesuré sur des phrases
        clairement finies — « la je fais une phrase complete on la termine »
        rendait 0,005, la valeur la PLUS basse de tout le jeu d'essai.

        Si le tour est neutralisé (§ `muet`), on rend 1.0 : « fini ». C'est le
        comportement d'avant le détecteur — se fier au silence — et non une
        attente qui ne finirait jamais.
        """
        import numpy as np
        if self.muet:
            return 1.0
        messages = []
        if precedent:
            messages.append({"role": "assistant",
                             "content": self.normaliser(precedent)})
        messages.append({"role": "user", "content": self.normaliser(texte)})
        try:
            # En TEXTE d'abord : c'est la balise qu'on veut couper, et elle se
            # coupe à coup sûr sur la chaîne. La retirer côté jetons supposerait
            # qu'elle en occupe exactement un, ce qui n'est vrai que par chance.
            rendu = self._tok.apply_chat_template(
                messages, add_generation_prompt=False,
                add_special_tokens=False, tokenize=False)
            coupe = rendu.rfind("<|im_end|>")
            if coupe >= 0:
                rendu = rendu[:coupe]
            entree = self._tok(rendu, return_tensors="np",
                               add_special_tokens=False)["input_ids"]
            sortie = self._session.run(
                None, {"input_ids": entree.astype("int64")})[0]
            # DEUX FORMES DE SORTIE, ET ELLES NE SE DEVINENT PAS. L'anglais
            # rend les LOGITS sur tout le vocabulaire (`[lot, position,
            # jeton]`) : on prend la dernière position, on normalise, on lit
            # la case de `<|im_end|>`. Le multilingue rend DIRECTEMENT la
            # probabilité de cette balise à chaque position (`prob`,
            # `[lot, position]`) : il n'y a plus de vocabulaire à parcourir.
            # Indexer la seconde comme la première levait « too many
            # indices », et la garde rendait 1,0 partout — le détecteur
            # paraissait chargé et ne jugeait rien.
            if sortie.ndim == 2:
                return float(sortie[0, -1])
            logits = sortie[0, -1, :]
            exp = np.exp(logits - logits.max())
            return float((exp / exp.sum())[self._fin])
        except Exception as e:                                # noqa: BLE001
            # On ne SAIT pas : on rend « fini », donc on retombe sur le
            # comportement d'avant — se fier au silence — plutôt que sur une
            # attente qui ne finit jamais.
            self.journal.debug("🎧 fin de tour : %s", e)
            return 1.0


__all__ = ["Semantique"]
