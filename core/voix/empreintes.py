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
"""L'empreinte vocale, et les TROIS issues de la vérification. § 4.2, § 9.4.

Ce fichier porte la garde la plus subtile du produit, et celle qui a coûté le
plus cher : reconnaître qui vient de répondre à une demande d'autorisation.

**Trois issues, et il en faut trois.**

    True   c'est elle          → la réponse compte
    False  ce n'est pas elle   → l'énoncé est écarté, la question RESTE ouverte
    None   je ne sais pas      → on REDEMANDE, avec une phrase plus longue

« Ce n'est pas toi » et « je ne sais pas si c'est toi » appellent deux
conduites différentes. Les confondre, c'est soit refuser à l'ayant droit, soit
accorder à un voisin — et c'est exactement ce qui est arrivé.

**Le défaut historique, en une phrase.** L'empreinte vocale exige une DEMI
SECONDE d'audio ; « oui » en fait un quart. La réponse la plus naturelle à une
demande d'autorisation était donc systématiquement jugée « identité non
établie », donc refusée, donc jetée SANS consommer la question — qui expirait
ensuite en silence. Vu de l'utilisateur : *« je réponds oui, il ne se passe
rien »*, pendant des semaines. Un refus écarte l'énoncé et laisse la question
mourir ; un doute la REPOSE. C'est la seule issue qui n'accorde rien et ne perd
rien.

**Deux mesures, et les deux comptent.**

  • le SEUIL — au-dessus de `similarite_min` c'est elle, en dessous de
    `similarite_doute` c'est quelqu'un d'autre, entre les deux on doute ;
  • le CONTRASTE avec le meilleur AUTRE interlocuteur connu. Deux personnes
    peuvent dépasser le seuil sur le même énoncé, et la plus ressemblante n'est
    pas forcément l'autorité. Sans ce second regard, il suffirait d'avoir une
    voix voisine pour accorder à sa place.

Et des seuils PLUS STRICTS que ceux de l'écoute : être entendu et engager le
poste ne demandent pas la même certitude. Le seuil d'écoute laisse passer une
voix fatiguée ou captée de loin ; celui-ci ne le doit pas.

**La preuve est l'EMBEDDING, pas l'étiquette.** On compare l'audio de la
réponse au vecteur de référence, ce qui ne dépend d'aucune diarisation
préalable — or elle ne tourne pas sous deux interlocuteurs, et l'étiquette est
alors vide dans le cas le plus courant.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence

from core.voix import SR
from core.voix.roles import AUTORITE, Roles

logger = logging.getLogger("core.voix.empreintes")

# La durée minimale d'audio pour qu'une empreinte ait un sens. Ce n'est pas un
# réglage : c'est ce que le modèle exige. Écrit ICI, et cité partout ailleurs.
DUREE_MINIMALE_S = 0.5
ECHANTILLONS_MINIMUM = int(SR * DUREE_MINIMALE_S)


@dataclass(frozen=True)
class Seuils:
    """Plus stricts que ceux de l'écoute, et c'est tout le point."""
    similarite_min: float = 0.55      # au-dessus : c'est elle
    similarite_doute: float = 0.35    # en dessous : c'est quelqu'un d'autre
    marge: float = 0.10               # contraste avec le meilleur rival


class Empreintes:
    """Le carnet des vecteurs de référence, et la vérification d'autorité.

    `embarquer(audio) -> vecteur | None` est INJECTÉ : c'est ce qui permet
    d'éprouver toute cette logique sans charger pyannote. Un embarqueur absent
    n'est pas une panne — c'est un poste sans reconnaissance de voix, et la
    vérification retombe alors sur ce qu'elle peut établir autrement.
    """

    def __init__(self, carnet: Roles, *,
                 embarquer: Optional[Callable] = None,
                 references: Optional[Mapping[str, Sequence[float]]] = None,
                 seuils: Optional[Seuils] = None,
                 journal: Optional[logging.Logger] = None):
        self.carnet = carnet
        self._embarquer = embarquer
        self.references: dict[str, Sequence[float]] = dict(references or {})
        self.seuils = seuils or Seuils()
        self.journal = journal or logger

    @property
    def disponible(self) -> bool:
        return self._embarquer is not None

    def empreinte(self, audio) -> Optional[Sequence[float]]:
        """Le vecteur d'un énoncé. **None si l'audio est trop court.**

        C'est ici que se joue tout le reste : en dessous d'une demi-seconde, il
        n'y a pas d'empreinte, et l'absence d'empreinte n'est PAS une identité
        réfutée.
        """
        if self._embarquer is None:
            return None
        if audio is None or len(audio) < ECHANTILLONS_MINIMUM:
            return None
        try:
            return self._embarquer(audio)
        except Exception as e:                                # noqa: BLE001
            # Une panne du modèle n'est pas une identité réfutée : on rend
            # None, ce qui mènera au DOUTE et non au refus.
            self.journal.debug("🔑 empreinte impossible : %s", e)
            return None

    # ------------------------------------------------------------------
    def verifier_autorite(self, audio=None, nom: Optional[str] = None
                          ) -> tuple[Optional[bool], str]:
        """C'est bien l'autorité ? `(True | False | None, motif)`.

        `None` = DOUTE : on redemande. Jamais un accord, jamais un refus.
        """
        chef = self.carnet.autorite()
        if chef is None:
            # Pas d'autorité désignée ⇒ le canal vocal ne s'ouvre pas du tout
            # (§ 9.4). Ce n'est pas un doute : il n'y a personne à reconnaître.
            return False, "aucune voix n'a autorité"

        verdict = self._par_empreinte(audio, chef)
        if verdict is not None:
            return verdict

        # UNE ÉTIQUETTE QUI NOMME QUELQU'UN D'AUTRE SUFFIT À RÉFUTER.
        #
        # L'asymétrie est le point : prouver qu'on EST l'autorité demande une
        # preuve forte — c'est une permission qu'on accorde. Montrer qu'on ne
        # l'est PAS en demande beaucoup moins : on ne retire rien à personne,
        # on laisse simplement cet énoncé suivre son cours ordinaire.
        #
        # Sans cette clause, une phrase brève d'un voisin tombait dans le doute
        # ci-dessous : on l'écartait de la conversation — donc on la PERDAIT —
        # et l'on relançait une question qui ne lui était pas destinée.
        if nom and nom != chef:
            return False, f"locuteur attribué : {nom}, qui n'a pas autorité"

        # TROP COURT POUR ÊTRE VÉRIFIÉ ⇒ DOUTE, PAS REFUS. Et c'est le cas le
        # plus FRÉQUENT, pas un cas limite : « oui » fait un quart de seconde.
        #
        # Cette clause vient AVANT le repli sur l'étiquette, et c'est un
        # durcissement délibéré par rapport à la version archivée. Une
        # étiquette de diarisation posée sur 250 ms est une preuve faible — la
        # diarisation a besoin de contexte, elle aussi. Accorder une permission
        # dessus, c'est exactement le « il suffit d'avoir une voix voisine »
        # contre lequel le contraste existe.
        #
        # La nuance qui rend la règle juste : ne pas AVOIR d'audio (décodage au
        # fil de la parole) et en avoir un TROP COURT ne sont pas la même
        # situation. Le premier n'apporte rien à examiner, le second apporte
        # une preuve qu'on n'a pas su lire. On se replie sur l'étiquette dans
        # le premier cas ; dans le second, on redemande.
        if audio is not None and len(audio) and \
                len(audio) < ECHANTILLONS_MINIMUM:
            duree = int(len(audio) * 1000 / SR)
            return None, (f"réponse trop brève pour vérifier la voix "
                          f"({duree} ms, il en faut "
                          f"{int(DUREE_MINIMALE_S * 1000)}) — je redemande une "
                          "phrase plus longue")

        # Pas d'audio du tout, ou pas de référence : on se rabat sur ce qu'on
        # a, SANS JAMAIS SUPPOSER une identité.
        if nom:
            return (nom == chef, f"locuteur attribué : {nom}")
        if self.disponible and tuple(self.carnet.voix()) == (chef,):
            # Un carnet à une seule voix, qui est l'autorité, avec la
            # reconnaissance active : l'identité est établie sans être écrite,
            # puisque le filtre a déjà exigé sa similarité pour retenir l'audio.
            return True, f"carnet à une seule voix ({chef}), déjà filtrée"
        return False, "identité non établie"

    def _par_empreinte(self, audio, chef: str
                       ) -> Optional[tuple[Optional[bool], str]]:
        """La voie principale. Rend None quand elle n'a pas pu conclure."""
        if chef not in self.references or audio is None or not len(audio):
            return None
        emb = self.empreinte(audio)
        if emb is None:
            return None

        sim = _similarite(emb, self.references[chef])
        autres = {n: _similarite(emb, v) for n, v in self.references.items()
                  if n != chef}
        rival, sim_rival = ("", 0.0)
        if autres:
            rival = max(autres, key=autres.get)
            sim_rival = autres[rival]
        ecart = sim - sim_rival
        detail = (f"{chef} {sim:.2f}"
                  + (f" vs {rival} {sim_rival:.2f} (Δ{ecart:+.2f})"
                     if rival else ""))
        s = self.seuils

        if sim < s.similarite_doute:
            return False, f"voix étrangère — {detail}"
        if autres and ecart < -s.marge:
            # Il ressemble PLUS à quelqu'un d'autre : ce n'est pas un doute,
            # c'est une réfutation.
            return False, f"ressemble à un autre interlocuteur — {detail}"
        if sim < s.similarite_min:
            return None, f"identité incertaine — {detail}"
        if autres and ecart < s.marge:
            # Au-dessus du seuil, mais pas assez DÉTACHÉ du rival. On ne
            # rejette pas — on redemande.
            return None, f"contraste insuffisant — {detail}"
        return True, detail

    # ------------------------------------------------------------------
    def enroler(self, nom: str, vecteur: Sequence[float],
                role: Optional[str] = None) -> None:
        self.references[nom] = vecteur
        if not self.carnet.connait(nom):
            self.carnet.enroler(nom, role) if role else self.carnet.enroler(nom)

    def oublier(self, nom: str) -> None:
        self.references.pop(nom, None)
        self.carnet.oublier(nom)


def _similarite(a: Sequence[float], b: Sequence[float]) -> float:
    """Produit scalaire de deux vecteurs NORMALISÉS.

    On normalise ici plutôt que de l'exiger de l'appelant : un vecteur non
    normalisé produirait des similarités hors de [-1, 1], et tous les seuils de
    ce fichier deviendraient faux sans qu'aucune exception ne le signale.
    """
    na = _norme(a)
    nb = _norme(b)
    if na == 0.0 or nb == 0.0:
        return 0.0
    return sum(float(x) * float(y) for x, y in zip(a, b)) / (na * nb)


def _norme(v: Sequence[float]) -> float:
    return sum(float(x) * float(x) for x in v) ** 0.5


__all__ = ["Empreintes", "Seuils", "DUREE_MINIMALE_S", "ECHANTILLONS_MINIMUM"]
