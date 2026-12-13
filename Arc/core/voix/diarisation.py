#!/usr/bin/env python3
"""QUI PARLE — le suivi de locuteur, fenêtre par fenêtre. § 4.2.

Un embedding brut change d'avis à chaque fenêtre : le même locuteur ressort
« inconnu » une fois sur cinq, et deux personnes qui se répondent se
transforment en quatre. La reconnaissance seule ne suffit donc pas — il faut un
SUIVI, et il repose sur trois idées qui se compensent.

**① L'inertie.** Celui qui parle est le plus probable de continuer, et cette
prime DÉCROÎT avec le silence qui précède : au milieu d'une phrase elle est
pleine, après une pause elle s'estompe, après un long silence elle a disparu —
parce qu'un long silence est précisément le moment où quelqu'un d'autre prend
la parole. Une prime constante collerait le premier locuteur à tout l'échange.

**② La continuité d'échange.** Celui qui parlait au tour PRÉCÉDENT garde une
prime plus faible mais constante : une conversation change rarement de bouche
d'un énoncé à l'autre.

**③ Le vote.** En cas de doute on n'acte RIEN : il faut plusieurs fenêtres
concordantes pour changer de locuteur — sauf écart franc, où l'évidence
dispense du vote. Supposer QUELQU'UN D'AUTRE demande autant de preuves : une
voix inconnue le reste jusqu'à ce que plusieurs fenêtres le confirment.

Et une voix qui ne ressemble à personne n'est pas ignorée : elle reçoit une
identité PROVISOIRE qui la suit dans l'échange. Un nouvel arrivant participe
donc avant d'être enrôlé — et **il n'a aucun rôle**, donc aucune autorité : ce
que l'échelle des voix garantit déjà, mais qu'il vaut mieux dire ici aussi.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Sequence

from core.voix import moteurs as mt
from core.voix.bargein import similarite

logger = logging.getLogger("core.voix.diarisation")

# Le préfixe d'une identité provisoire. Il se voit : personne ne doit croire
# qu'« Inconnu 2 » est un nom enrôlé.
INCONNU = "Inconnu"

# L'ASSISTANT EST UN CANDIDAT COMME LES AUTRES. C'est le nom réservé sous
# lequel sa voix entre dans le contraste — le même que celui du carnet, pour
# qu'il n'y ait qu'un mot pour une chose.
#
# Il n'y était pas, et c'est toute l'histoire de ce défaut. `Carnet.charger`
# écarte les clés `__…` de `voix` : la voix de synthèse vivait donc à part,
# dans la référence d'écho du barge-in, et le contraste se jouait sur un
# ensemble de candidats dont l'assistant était ABSENT. Sa propre réponse
# revenait au micro, on la comparait à l'utilisateur — seul en lice — et on la
# lui attribuait avec tous ses droits. La réponse repartait au modèle comme une
# question, et l'agent s'écoutait lui-même.
#
# Une fois dans le lot, il n'y a plus rien de particulier à faire : s'il gagne
# le contraste, c'est nous, et l'on écarte. Le seuil d'inconnu (0,45) garde son
# métier — décider que RIEN ne ressemble — et ne s'en mêle pas.
ASSISTANT = "__assistant__"


def _entier(cfg, cle: str, defaut: int) -> int:
    try:
        return int(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _decimal(cfg, cle: str, defaut: float) -> float:
    try:
        return float(cfg.lire(f"core.{cle}", defaut))
    except (TypeError, ValueError):
        return defaut


def _coche(cfg, cle: str, defaut: bool) -> bool:
    """Une case du corps. Illisible ⇒ le défaut, jamais une exception ici."""
    v = cfg.lire(f"core.{cle}", defaut)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
    return bool(v)


@dataclass
class Attribution:
    """À qui l'on attribue cette fenêtre, et à quel point on y croit."""
    nom: Optional[str] = None
    similarite: float = -1.0
    provisoire: bool = False
    change: bool = False
    motif: str = ""
    # NOTRE PROPRE VOIX. Un drapeau et non un nom parmi les autres : l'appelant
    # doit pouvoir ÉCARTER sans risquer de confondre l'assistant avec un
    # locuteur muet, qui, lui, existe et a des droits.
    echo: bool = False


class Suivi:
    """Le locuteur courant, et ce qu'il faut pour en changer."""

    def __init__(self, cfg, *, empreinteur=None,
                 voix: Optional[Mapping[str, Sequence[float]]] = None,
                 assistant: Optional[Sequence[float]] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self._empreinteur = empreinteur
        # Les vecteurs du carnet DU MICRO courant. Relus par l'appelant quand
        # le carnet change : les recopier ici les figerait au démarrage.
        self.voix = dict(voix or {})
        # Et la NÔTRE, apprise depuis ce que le micro entend. Rangée à part de
        # `voix` parce qu'elle n'a pas de rôle et ne s'enrôle pas — mais elle
        # entre dans le CONTRASTE, à égalité avec les autres.
        self.assistant = (list(assistant) if assistant is not None
                          and len(assistant) else None)
        self._horloge = horloge
        self.journal = journal or logger
        self.courant: Optional[str] = None
        self.precedent: Optional[str] = None
        self._candidat: Optional[str] = None
        self._votes = 0
        self._inconnus = 0
        self._votes_inconnu = 0
        self._derniere_parole = 0.0

    # -- les réglages --------------------------------------------------------
    @property
    def seuil(self) -> float:
        return _decimal(self.cfg, "user_similarity_min", 0.45)

    @property
    def inertie(self) -> float:
        return _decimal(self.cfg, "speaker_inertia", 0.12)

    @property
    def tau_s(self) -> float:
        return max(0.05, _decimal(self.cfg, "speaker_inertia_tau_s", 1.5))

    @property
    def continuite(self) -> float:
        return _decimal(self.cfg, "speaker_carryover", 0.10)

    @property
    def votes_requis(self) -> int:
        return max(1, _entier(self.cfg, "speaker_switch_votes", 2))

    @property
    def marge(self) -> float:
        return _decimal(self.cfg, "speaker_switch_margin", 0.10)

    @property
    def votes_inconnu_requis(self) -> int:
        return max(1, _entier(self.cfg, "new_voice_votes", 3))

    @property
    def seuil_inconnu(self) -> float:
        return _decimal(self.cfg, "new_voice_max_similarity", 0.15)

    # -- LES TROIS CASES DE « QUI PARLE », qui n'étaient lues par personne ----
    #
    # Déclarées au schéma, collectées, écrites dans le fichier — et sans le
    # moindre lecteur. On les cochait, on les décochait, et rien ne changeait :
    # « Accueillir une voix nouvelle » décoché fabriquait quand même des
    # « Inconnu 1 », et « Reconnaître les voix » décoché reconnaissait toujours.
    # C'est la troisième forme du défaut qui a coûté des semaines à ce projet —
    # « déclaré ⇒ collecté » était vrai, « collecté ⇒ LU » ne l'était pas.
    @property
    def reconnait(self) -> bool:
        """« Reconnaître les voix ». Décochée, on présume un seul utilisateur."""
        return _coche(self.cfg, "use_speaker_gate", True)

    @property
    def distingue(self) -> bool:
        """« Distinguer qui parle ». Décochée, le locuteur ne change plus en
        cours de séance : on a dit qu'il n'y en avait qu'un."""
        return _coche(self.cfg, "diarize", True)

    @property
    def accueille(self) -> bool:
        """« Accueillir une voix nouvelle ». Décochée, on n'INVENTE pas de
        locuteur : une fenêtre qu'on ne sait pas attribuer reste au locuteur
        courant, au lieu de devenir « Inconnu 1 »."""
        return _coche(self.cfg, "auto_detect_speakers", False)

    # -- les primes ----------------------------------------------------------
    def prime(self, nom: Optional[str], silence_s: float) -> float:
        """L'avantage donné à un nom, au vu de ce qui vient de se passer."""
        if nom is None:
            return 0.0
        p = 0.0
        if nom == self.courant:
            # DÉCROISSANTE avec le silence : au milieu d'une phrase elle est
            # pleine, après un long silence elle a disparu — parce qu'un long
            # silence est précisément le moment où quelqu'un d'autre prend la
            # parole.
            p += self.inertie * math.exp(-max(0.0, silence_s) / self.tau_s)
        if nom == self.precedent:
            p += self.continuite
        return p

    # -- le cœur -------------------------------------------------------------
    def fenetre(self, audio, *, silence_s: float = 0.0) -> Attribution:
        """Attribue une fenêtre de parole. Ne lève jamais."""
        try:
            return self._fenetre(audio, silence_s)
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🗣 attribution impossible : %s", e)
            return Attribution(nom=self.courant, motif="panne")

    def _fenetre(self, audio, silence_s: float) -> Attribution:
        if self._empreinteur is None:
            return Attribution(nom=self.courant, motif="aucun modèle")
        v = self._empreinteur.empreinte(audio)
        if v is None:
            # Trop court, ou le modèle n'a pas su. On GARDE le locuteur
            # courant : changer sur une non-mesure serait pire que ne rien
            # faire.
            return Attribution(nom=self.courant, motif="empreinte indisponible")

        scores = {nom: similarite(v, ref) for nom, ref in self.voix.items()}
        # L'ASSISTANT CONCOURT. Aucune prime pour lui : l'inertie et la
        # continuité récompensent celui qui MÈNE la conversation, et lui ne la
        # mène pas — la lui donner ferait gagner l'écho sur le locuteur qui
        # vient de parler par-dessus.
        if self.assistant is not None:
            scores[ASSISTANT] = similarite(v, self.assistant)
        primes = {nom: self.prime(nom, silence_s) for nom in scores}
        primes[ASSISTANT] = 0.0
        classes = sorted(scores, key=lambda n: scores[n] + primes[n],
                         reverse=True)
        meilleur = classes[0] if classes else None
        note = (scores[meilleur] + primes[meilleur]) if meilleur else -1.0

        if meilleur == ASSISTANT:
            # C'EST NOUS, et il n'y a rien de plus à décider : notre voix
            # ressemble plus à notre voix qu'à celle de quiconque. Aucun seuil
            # n'entre ici — `user_similarity_min` sert à dire que RIEN ne
            # ressemble, ce qui n'est justement pas le cas.
            #
            # On ne touche NI au locuteur courant NI aux votes : notre écho
            # n'est pas un tour de parole, et le laisser bousculer le suivi
            # ferait perdre le fil de qui parlait avant qu'on réponde.
            return Attribution(nom=None, echo=True, similarite=scores[meilleur],
                               motif="notre propre voix")

        # ON RACCROCHE À LA PLUS PROCHE — la reconnaissance se fait PAR
        # CONTRASTE, et le seul seuil qui refuse est celui de CRÉATION d'une
        # voix. L'archive l'écrivait dans son propre libellé : « en dessous =
        # NOUVELLE voix (sinon on raccroche au plus proche) », et
        # `new_voice_max_similarity` vaut 0,15 quand `user_similarity_min`
        # vaut 0,45.
        #
        # J'avais porté `note < self.seuil` — 0,45 — comme porte d'entrée. Tout
        # ce qui tombait entre 0,15 et 0,45 devenait donc « Inconnu 1 », c'est-
        # à-dire une voix sans aucun droit : la personne enrôlée au carnet, un
        # peu fatiguée ou un peu loin du micro, se voyait refuser la parole par
        # sa propre application. Une même personne varie beaucoup — intonation,
        # distance, fatigue — et elle ne doit pas se dédoubler.
        if meilleur is None or note < self.seuil_inconnu:
            return self._personne(scores)

        # Sous `user_similarity_min`, on attribue QUAND MÊME, et on le DIT :
        # c'est un signe qu'il faudrait réenrôler, pas un motif de refus.
        atypique = ("" if scores[meilleur] >= self.seuil
                    else f"voix atypique ({scores[meilleur]:.2f} < "
                         f"{self.seuil:.2f}) — rattachée à {meilleur}")
        if atypique:
            self.journal.info("🗣 %s", atypique)

        self._votes_inconnu = 0
        if not self.distingue and self.courant is not None:
            # « Distinguer qui parle » décoché : on a dit qu'il n'y avait qu'un
            # locuteur. Basculer quand même ferait mentir la case, et la
            # personne qui l'a décochée verrait son nom changer en séance.
            return Attribution(nom=self.courant,
                               similarite=scores.get(self.courant, -1.0),
                               motif="un seul locuteur (case décochée)")
        if meilleur == self.courant or self.courant is None:
            self._candidat, self._votes = None, 0
            change = self.courant is None
            self.courant = meilleur
            return Attribution(nom=meilleur, similarite=scores[meilleur],
                               change=change, motif=atypique)

        # Un CHALLENGER. Écart franc ⇒ on bascule ; sinon il faut confirmer.
        ecart = note - (scores.get(self.courant, -1.0)
                        + primes.get(self.courant, 0.0))
        if self._candidat != meilleur:
            self._candidat, self._votes = meilleur, 0
        self._votes += 1
        if ecart >= self.marge or self._votes >= self.votes_requis:
            self.precedent, self.courant = self.courant, meilleur
            self._candidat, self._votes = None, 0
            self.journal.info("🗣 changement de locuteur : %s (écart %+.2f)",
                              meilleur, ecart)
            return Attribution(nom=meilleur, similarite=scores[meilleur],
                               change=True)
        return Attribution(nom=self.courant, similarite=scores.get(
            self.courant, -1.0), motif=f"doute ({meilleur}, écart {ecart:+.2f})")

    def _personne(self, scores: dict) -> Attribution:
        """RIEN de connu ne ressemble, même de loin.

        On n'arrive ici qu'en dessous de `new_voice_max_similarity` : au-dessus,
        on raccroche à la voix la plus proche. Déclarer une voix inédite est la
        décision la plus lourde de ce fichier — elle prive quelqu'un de la
        parole tant qu'il n'est pas enrôlé — et elle demande donc autant de
        preuves que de changer de locuteur connu, sur PLUSIEURS fenêtres
        d'affilée. Une seule fenêtre bruitée ne doit jamais inventer quelqu'un.
        """
        meilleur = max(scores.values(), default=-1.0)
        if not self.accueille:
            # ON N'INVENTE PAS DE LOCUTEUR. La case dit « accueillir une voix
            # nouvelle » : décochée, une fenêtre qu'on ne sait pas attribuer
            # reste au locuteur courant plutôt que de devenir « Inconnu 1 » —
            # ce que l'application faisait quand même, case décochée.
            self._votes_inconnu = 0
            return Attribution(nom=self.courant, similarite=meilleur,
                               motif="voix non reconnue — l'accueil des voix "
                                     "nouvelles est décoché")
        if meilleur > self.seuil_inconnu:
            # LE FILET, et il ne devrait presque jamais servir : `_fenetre`
            # juge sur le score PRIMÉ du meilleur, ici on regarde le score BRUT
            # le plus haut, toutes voix confondues. Une voix sans prime peut
            # dépasser 0,15 quand le favori primé n'y arrive pas. Trop proche
            # de quelqu'un pour être un nouveau : on n'acte rien.
            self._votes_inconnu = 0
            return Attribution(nom=self.courant, similarite=meilleur,
                               motif="trop incertain")
        self._votes_inconnu += 1
        if self._votes_inconnu < self.votes_inconnu_requis:
            return Attribution(nom=self.courant,
                               motif=f"peut-être quelqu'un d'autre "
                                     f"({self._votes_inconnu}/"
                                     f"{self.votes_inconnu_requis})")
        self._votes_inconnu = 0
        self._inconnus += 1
        nom = f"{INCONNU} {self._inconnus}"
        self.precedent, self.courant = self.courant, nom
        self.journal.info("🗣 une voix inconnue prend la parole : %s — elle "
                          "n'a AUCUN rôle tant qu'elle n'est pas enrôlée", nom)
        return Attribution(nom=nom, provisoire=True, change=True)

    # -- l'échange -----------------------------------------------------------
    def ouvrir_tour(self) -> None:
        """Un tour se termine : le courant devient le précédent.

        C'est ce qui donne son sens à la prime de continuité — sans ce
        passage, « précédent » désignerait toujours le même et la prime ne
        suivrait pas la conversation.
        """
        if self.courant is not None:
            self.precedent = self.courant
        self._candidat, self._votes, self._votes_inconnu = None, 0, 0

    def oublier(self) -> None:
        """Remise à zéro complète — changement de micro, ou de carnet."""
        self.courant = self.precedent = self._candidat = None
        self._votes = self._votes_inconnu = self._inconnus = 0


__all__ = ["Suivi", "Attribution", "INCONNU", "ASSISTANT"]
