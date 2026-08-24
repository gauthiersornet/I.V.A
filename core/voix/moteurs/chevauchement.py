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
"""DEUX VOIX EN MÊME TEMPS — pyannote/segmentation-3.0. § 4.2.

Ce moteur ne dit pas QUI parle. Il dit **combien de voix** portent chaque
trame, et c'est tout ce qu'on lui demande.

**Pourquoi ce moteur existe.** Une empreinte prise sur un mélange de deux voix
ne ressemble à aucune des deux : elle tombe sous le seuil et l'on conclut
« voix inconnue ». Or deux situations opposées produisent exactement cette
mesure — notre propre synthèse mal captée, et l'utilisateur qui parle
par-dessus elle. Aucun réglage de seuil ne les sépare, parce que le signal ne
les sépare pas.

La segmentation, elle, répond à une question que le mélange ne brouille pas :
« y a-t-il deux voix ici ? ». Quand la synthèse parle, l'une des deux est
forcément la sienne — donc l'autre est quelqu'un, et cette personne est en
train de la couper. On tranche sans avoir eu à identifier qui que ce soit dans
la bouillie.

**Et l'on n'attribue JAMAIS sur un chevauchement.** Un morceau qui porte deux
voix n'appartient à personne : on ne peut pas le détricoter, donc on le jette.
Le laisser passer, c'est envoyer au modèle la moitié de ce que l'assistant
venait de dire au nom de la personne qui l'écoutait.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.chevauchement")


@dataclass
class Zone:
    """Une tranche de segment où les mêmes voix parlent.

    `locuteurs` porte les indices LOCAUX du modèle (0, 1, 2) — des étiquettes
    valables pour ce segment seulement, jamais des identités. Les nommer est
    le travail de la chaîne, pas celui-ci.
    """
    debut_s: float = 0.0
    fin_s: float = 0.0
    locuteurs: frozenset = field(default_factory=frozenset)

    @property
    def duree_s(self) -> float:
        return max(0.0, self.fin_s - self.debut_s)

    @property
    def collision(self) -> bool:
        return len(self.locuteurs) > 1

    @property
    def silence(self) -> bool:
        return not self.locuteurs

# Le modèle sort des classes « powerset » : le silence, chaque locuteur seul,
# puis chaque PAIRE de locuteurs. On ne code pas l'indice en dur — il dépend
# du nombre de locuteurs du modèle, et une version qui en compterait quatre
# décalerait tout sans rien casser de visible.
DEFAUT = "pyannote/segmentation-3.0"

# Sous cette durée, la segmentation n'a pas de quoi conclure. C'est la même
# demi-seconde que l'empreinte, et pour la même raison : en deçà le verdict
# n'est pas faux, il est instable — ce qui est pire, puisqu'on le croirait
# mesuré.
MINIMUM_S = 0.5


class Segmentation(mt.Chevauchement):
    nom = "pyannote-segmentation"

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        import torch
        from pyannote.audio import Model
        self.journal = journal or logger
        nom_modele = str(cfg.lire("core.overlap_model", DEFAUT) or DEFAUT)
        self._modele = Model.from_pretrained(nom_modele)
        self._modele.eval()
        self._appareil = torch.device("cuda" if torch.cuda.is_available()
                                      else "cpu")
        self._modele.to(self._appareil)
        # L'INDICE À PARTIR DUQUEL UNE CLASSE PORTE DEUX VOIX, déduit du modèle
        # et non supposé. Les classes vont : silence, {1}, {2}, … {n}, puis les
        # paires. La première paire est donc en `1 + n`.
        classes = list(getattr(self._modele.specifications, "classes", ()) or ())
        self._locuteurs = len(classes) or 3
        self._premier_melange = 1 + self._locuteurs
        # LA TABLE DES CLASSES, construite une fois. `powerset` range le vide,
        # puis chaque locuteur seul, puis chaque PAIRE dans l'ordre lexical —
        # et la reconstruire à chaque appel ferait payer un tri par segment.
        self._ensembles = [frozenset()]
        self._ensembles += [frozenset({i}) for i in range(self._locuteurs)]
        self._ensembles += [frozenset({i, j})
                            for i in range(self._locuteurs)
                            for j in range(i + 1, self._locuteurs)]
        self.modele = nom_modele
        self.journal.info("👥 détection de voix superposées chargée (%s, %s)",
                          nom_modele, self._appareil.type)

    def _classes(self, audio):
        """La classe de chaque trame, ou `None`. Ne lève jamais."""
        import numpy as np
        if audio is None or len(audio) < int(MINIMUM_S * mt.SR):
            return None
        try:
            import torch
            signal = np.asarray(audio, dtype="float32").reshape(1, 1, -1)
            with torch.no_grad():
                sortie = self._modele(
                    torch.from_numpy(signal).to(self._appareil))
            classes = sortie.cpu().numpy()[0].argmax(axis=-1)
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👥 segmentation impossible : %s", e)
            return None
        return classes if classes.size else None

    def part_melangee(self, audio) -> Optional[float]:
        """La part des trames qui portent DEUX voix, ou `None`.

        `None` veut dire « je ne sais pas » et ne doit jamais se confondre avec
        `0.0`, qui affirme au contraire qu'une seule voix parle. Le premier
        laisse l'appelant douter ; le second le fait conclure.
        """
        classes = self._classes(audio)
        if classes is None:
            return None
        return float((classes >= self._premier_melange).mean())

    def decouper(self, audio, lissage_s: float = 0.15) -> Optional[List[Zone]]:
        """Les BORNES du segment : qui parle où, et où ça se superpose.

        **On demande au modèle ce qu'il sait faire, au lieu de le reconstruire.**
        J'avais d'abord découpé le segment en morceaux d'une seconde, mesuré
        chacun, puis regroupé ceux qui se ressemblaient — une diarisation à la
        main, avec ses seuils et ses cas tordus. Le modèle rend la même chose à
        **dix-sept millisecondes près**, pour trente millisecondes de calcul
        sur cinq secondes d'audio, et il place la frontière au bon endroit là
        où un découpage régulier tombait forcément à côté.

        Mesuré : sur « A pendant 2 s, A+B pendant 1 s », il rend la borne à
        2,00 s et le chevauchement de 2,00 à 3,04. Sur une voix seule pendant
        cinq secondes, il n'invente aucune frontière.

        Les tranches plus courtes que `lissage_s` sont absorbées : le modèle
        hésite d'une trame ou deux aux frontières, et prendre ces hésitations
        pour des tours de parole hacherait la phrase.
        """
        classes = self._classes(audio)
        if classes is None:
            return None
        pas = (len(audio) / mt.SR) / len(classes)
        brut: List[Zone] = []
        depuis, precedent = 0, int(classes[0])
        for i in range(1, len(classes) + 1):
            courant = int(classes[i]) if i < len(classes) else None
            if courant != precedent:
                brut.append(Zone(debut_s=depuis * pas, fin_s=i * pas,
                                 locuteurs=self._ensemble(precedent)))
                depuis, precedent = i, courant
        return self._lisser(brut, lissage_s)

    def _ensemble(self, classe: int) -> frozenset:
        if 0 <= classe < len(self._ensembles):
            return self._ensembles[classe]
        return frozenset()

    @staticmethod
    def _lisser(zones: List[Zone], minimum: float) -> List[Zone]:
        """Absorbe les tranches trop brèves pour être des tours de parole."""
        sortie: List[Zone] = []
        for z in zones:
            if sortie and z.duree_s < minimum:
                # Trop court pour être quoi que ce soit : on prolonge la zone
                # d'avant plutôt que de fabriquer une frontière.
                sortie[-1].fin_s = z.fin_s
                continue
            if sortie and sortie[-1].locuteurs == z.locuteurs:
                sortie[-1].fin_s = z.fin_s
                continue
            sortie.append(Zone(debut_s=z.debut_s, fin_s=z.fin_s,
                               locuteurs=z.locuteurs))
        return sortie


__all__ = ["Segmentation", "Zone", "DEFAUT", "MINIMUM_S"]
