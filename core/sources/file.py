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
"""La file d'embarquement — ce qui partira avec la prochaine phrase. § 4.5.

Elle existe parce que le rythme de l'application est **la parole**. Rien ne part
spontanément : on copie, on capture, on dépose — puis on parle, et ce qui a été
ramassé part avec la phrase. Entre les deux, la file est ce qu'on peut relire,
et ce qu'on peut retirer avant qu'il ne soit trop tard.

**La péremption est la parade, et elle est mécanique.** Le risque de ce mode
est le sur-attachement : on copie un dossier patient, on l'oublie, et il suit la
conversation pendant une heure. Un article n'est donc joignable que pendant un
nombre de tours et une durée bornés. Au-delà il est **oublié, et on le dit** —
ce n'est pas un modèle qui juge de la pertinence, c'est une horloge qui décide
de l'oubli.

Deux bornes et non une, parce qu'elles attrapent deux oublis différents : on
peut parler dix fois en deux minutes (les tours mordent) ou laisser
l'application ouverte tout l'après-midi sans rien dire (la durée mord).

Le verrou est ici et nulle part ailleurs : les dépôts viennent du fil du
veilleur, la relecture du fil d'interface, l'envoi du fil de travail. **Aucun
appel de l'extérieur n'est fait verrou tenu** (§ 3.5) : la file ne rend que des
copies de sa liste, et n'appelle jamais personne.
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core import contrats as ct

logger = logging.getLogger("core.sources.file")

# Combien de tours de parole un article attend avant d'être oublié, et combien
# de temps. Ni l'un ni l'autre n'est un réglage fin : ce sont les deux façons
# d'oublier, et les régler à l'infini rendrait la file dangereuse.
TOURS_MAX = 4
DUREE_MAX_S = 600.0


@dataclass
class Article:
    """Une pièce en attente, et de quoi la relire.

    `apercu` est calculé au dépôt, pas à l'affichage : la pièce peut porter
    des octets qu'on ne veut pas re-décoder à chaque battement de l'interface.
    """
    piece: ct.Piece
    identifiant: str
    depose_a: float
    tour_depot: int
    apercu: str = ""
    origine: str = ""

    def age_s(self, maintenant: Optional[float] = None) -> float:
        return (maintenant if maintenant is not None else time.monotonic()) \
            - self.depose_a


def apercu_de(piece: ct.Piece, largeur: int = 60) -> str:
    """Ce qu'on lit dans la file. Court, et il DIT le genre.

    Un aperçu qui ne distingue pas une image d'un texte oblige à ouvrir pour
    savoir ce qu'on s'apprête à envoyer — donc à ne pas regarder.
    """
    if piece.genre == ct.TEXTE:
        brut = " ".join((piece.texte or "").split())
        corps = brut[:largeur] + ("…" if len(brut) > largeur else "")
        return f"📝 {corps}" if corps else "📝 (vide)"
    if piece.genre == ct.IMAGE:
        poids = len(piece.octets or b"") // 1024
        return f"🖼 {piece.nom or 'image'}" + (f" — {poids} Ko" if poids else "")
    return f"📄 {piece.nom or piece.chemin or 'fichier'}"


class FileEmbarquement:
    """Ce qui attend la prochaine phrase."""

    def __init__(self, tours_max: int = TOURS_MAX,
                 duree_max_s: float = DUREE_MAX_S,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self._articles: list[Article] = []
        self._verrou = threading.RLock()
        self._compteur = itertools.count(1)
        self._tour = 0
        self.tours_max = int(tours_max)
        self.duree_max_s = float(duree_max_s)
        self._horloge = horloge
        self.journal = journal or logger

    # -- déposer -------------------------------------------------------------
    def deposer(self, piece: ct.Piece, origine: str = "") -> str:
        """Ajoute une pièce DÉJÀ passée au sas. Rend son identifiant.

        La file ne filtre pas et ne juge pas : ce qui arrive ici a traversé le
        sas, sinon la protection dépendrait de qui a appelé.
        """
        with self._verrou:
            # UN INSTANTANÉ PÉRIME LE PRÉCÉDENT, il ne s'y ajoute pas.
            #
            # Une capture de l'écran 1 dit à quoi ressemble l'écran 1
            # MAINTENANT. En reprendre une n'ajoute rien : elle rend l'autre
            # fausse. Les empiler envoyait au modèle deux images du même écran
            # en le laissant deviner laquelle vaut — et il devine mal, parce
            # que rien dans les deux ne dit laquelle est la plus récente.
            #
            # La file ne DEVINE pas ce qui se remplace : elle lit la clé que le
            # producteur a posée (`Piece.remplace`). Un fichier déposé n'en a
            # pas, un presse-papier en mode `cumul` non plus — accumuler est
            # exactement ce que ce mode promet.
            perimes = []
            if piece.remplace:
                gardes = []
                for vieux in self._articles:
                    if vieux.piece.remplace == piece.remplace:
                        perimes.append(vieux)
                    else:
                        gardes.append(vieux)
                self._articles = gardes
            a = Article(piece=piece,
                        identifiant=f"e{next(self._compteur)}",
                        depose_a=self._horloge(), tour_depot=self._tour,
                        apercu=apercu_de(piece),
                        origine=origine or piece.origine)
            self._articles.append(a)
            n = len(self._articles)
        for vieux in perimes:
            # ON LE DIT. Retirer en silence ferait chercher une pièce qu'on
            # croyait en file, et l'utilisateur ne saurait pas qu'elle a été
            # remplacée plutôt que perdue.
            self.journal.info("📥 %s périmé par une reprise — un instantané "
                              "remplace, il ne s'ajoute pas", vieux.apercu)
        self.journal.info("📥 %s en file (%d en attente)", a.apercu, n)
        return a.identifiant

    # -- relire --------------------------------------------------------------
    def articles(self) -> list[Article]:
        """Une COPIE. Rendre la liste elle-même laisserait l'interface la
        modifier pendant qu'un autre fil dépose."""
        with self._verrou:
            return list(self._articles)

    def __len__(self) -> int:
        with self._verrou:
            return len(self._articles)

    def badge(self) -> str:
        """Ce qui s'affiche sous la saisie. Vide quand la file l'est : un badge
        qui dit « 0 » occupe la place sans rien apprendre."""
        n = len(self)
        if not n:
            return ""
        return f"📥 {n} pièce{'s' if n > 1 else ''} partiront avec ta " \
               f"prochaine phrase"

    # -- retirer -------------------------------------------------------------
    def oublier(self, identifiant: str) -> Optional[Article]:
        """Retire un article. C'est le geste qui rend l'automatisme
        acceptable : on copie sans y penser, et l'on retire avant d'envoyer."""
        with self._verrou:
            for i, a in enumerate(self._articles):
                if a.identifiant == identifiant:
                    self._articles.pop(i)
                    self.journal.info("📥 %s retiré de la file", a.apercu)
                    return a
        return None

    def vider(self, motif: str = "") -> int:
        with self._verrou:
            n, self._articles = len(self._articles), []
        if n:
            self.journal.info("📥 file vidée — %d pièce(s)%s", n,
                              f" ({motif})" if motif else "")
        return n

    # -- l'horloge -----------------------------------------------------------
    def ouvrir_tour(self) -> list[Article]:
        """Un tour de parole commence. Rend ce que la péremption a emporté.

        L'appelant le DIT à l'utilisateur. Oublier en silence donnerait le
        pire des deux : ni la pièce, ni la nouvelle qu'elle n'est plus là.
        """
        with self._verrou:
            self._tour += 1
        return self.perimer()

    def perimer(self) -> list[Article]:
        maintenant = self._horloge()
        with self._verrou:
            gardes, perdus = [], []
            for a in self._articles:
                trop_vieux = a.age_s(maintenant) > self.duree_max_s
                trop_loin = (self._tour - a.tour_depot) > self.tours_max
                (perdus if (trop_vieux or trop_loin) else gardes).append(a)
            self._articles = gardes
        for a in perdus:
            self.journal.info("📥 %s oublié — %s", a.apercu,
                              "trop ancien" if a.age_s(maintenant) >
                              self.duree_max_s else "trop de tours écoulés")
        return perdus

    def relever(self) -> list[ct.Piece]:
        """La file part avec la phrase, et la file se vide.

        **Vider est indissociable de relever.** Laisser les pièces en place
        ferait repartir le même dossier à chaque phrase — le sur-attachement,
        précisément ce que la péremption combat.
        """
        with self._verrou:
            articles, self._articles = self._articles, []
        if articles:
            self.journal.info("📤 %d pièce(s) partent avec la phrase",
                              len(articles))
        return [a.piece for a in articles]


__all__ = ["Article", "FileEmbarquement", "apercu_de", "TOURS_MAX",
           "DUREE_MAX_S"]
