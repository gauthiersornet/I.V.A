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
"""L'ENVOI ANTICIPÉ — ce qui se décide sans micro ni cerveau.

`docs/briefing_envoi_speculatif.md` § 4.3 (l'étiquette), § 8.1 (la file et son
délai de garde), § 9.3 (l'engagement).

Trois choses vivent ici, et rien d'autre : **l'étiquette** d'une suite, **la
file** qui garantit qu'il n'y a jamais plus d'une réponse en vol, et le
**motif** qu'affiche une case grisée. Toutes trois sont du texte ou de
l'arithmétique : elles s'éprouvent sans carte son, et c'est pour cela qu'elles
sont séparées du reste.

Ce qui N'EST PAS ici, et pourquoi :

  • **le déclenchement** (à 1 s de silence) est dans `Ecouteur`, où le temps
    audio se compte — § 4.1 ;
  • **la retenue de la voix** est dans `Bouche`, qui tient déjà les phrases du
    tour — § 4.2 ;
  • **l'orchestration** (qui envoie quoi, quand) est dans la fenêtre, seul
    endroit qui voie à la fois le tour en vol et la parole qui arrive.

----------------------------------------------------------------------------
TROIS DÉCISIONS QUE LE BRIEFING LAISSAIT OUVERTES, PRISES ICI
----------------------------------------------------------------------------

① **La file se REFERME après avoir été vidée.** Le § 8.1 dit « la `Fin` du tour
   interrompu fait partir ce qui s'est accumulé », sans dire ce qu'il advient
   ensuite. Or le message qui part ouvre à son tour un tour en vol : laisser la
   file ouverte ferait partir le morceau suivant sur-le-champ, et deux tours se
   chevaucheraient — exactement ce que la garde existe pour empêcher.

② **Une file VIDE n'expire jamais.** Le délai de garde protège une parole
   retenue ; sans parole, il n'y a rien à sauver, et le laisser courir
   écrirait la même ligne d'avertissement toutes les cinq secondes sur une
   séance où personne ne parle.

③ **Le délai de garde est compté depuis le PREMIER morceau posé**, pas depuis
   la demande d'interruption. C'est la parole de l'utilisateur qu'on fait
   attendre, et c'est donc son attente à elle qu'on borne. Compté depuis
   l'interruption, un cerveau qui coupe lentement ferait patienter deux fois :
   une fois le temps qu'il rende la main, une fois le délai entier.
"""

import logging
import threading
import time
from typing import Optional

from core import config as cf

logger = logging.getLogger("core.voix.anticipation")

# ----------------------------------------------------------------------------
# L'ÉTAT D'UNE RÉPONSE — § 9.3
# ----------------------------------------------------------------------------
#: Aucun tour en vol.
LIBRE = "libre"
#: Une réponse s'écrit, MUETTE, outils garés. Personne ne l'entend.
RETENUE = "retenue"
#: Le silence a tenu `engagement_ms` : les outils partent, la voix peut parler.
ENGAGEE = "engagée"
ETATS = (LIBRE, RETENUE, ENGAGEE)

#: Combien de temps on attend la clôture d'un tour interrompu avant d'envoyer
#: quand même. La `Fin` n'est PAS promise (contrat d'adaptateur, REPRISE
#: § 2.2) : sans cette borne, un cerveau qui ne la rend jamais garderait une
#: parole pour toujours, et l'écran ne dirait rien.
DELAI_GARDE_S = 5.0


def etiquette_suite(texte, *, outil: str = "") -> str:
    """Le morceau suivant, étiqueté pour le modèle. **Ne lève jamais.**

    L'ÉTIQUETTE EST DEVANT, et c'est le même raisonnement que l'en-tête de date
    (`core/entete.py`) : ce qui suit est la demande, et un modèle lit dans
    l'ordre. Derrière, elle se lirait comme une précision que l'utilisateur
    ajoute à sa phrase — et l'on a déjà vu un modèle répondre à l'enveloppe
    plutôt qu'à la question.

    **Le début n'est PAS recopié.** Décision 1 du tour découplé : le modèle l'a
    dans son historique, et le lui renvoyer doublerait l'entrée à chaque pause
    d'une phrase qui en compte cinq.

    `outil` nomme un outil À EFFET déjà parti (§ 9.3). Celui-là va jusqu'au
    bout : si on le tait, le modèle le relancera — et un courriel relancé est
    un courriel envoyé deux fois.
    """
    try:
        corps = str(texte or "").strip()
    except Exception:                                         # noqa: BLE001
        corps = ""
    morceaux = ["Suite de mon message précédent, que j'ai continué pendant "
                "que tu réfléchissais.",
                "Réponds à l'ensemble."]
    if outil:
        morceaux.insert(1, f"L'outil « {outil} » que tu avais lancé va "
                           f"jusqu'au bout : son résultat te reviendra.")
    ligne = "[" + " ".join(morceaux) + "]"
    return f"{ligne}\n\n{corps}" if corps else ligne


def sans_etiquette(texte) -> str:
    """Le texte TEL QU'IL A ÉTÉ DIT, sans l'étiquette qu'on a mise devant.

    Ce que le modèle reçoit n'est pas ce que l'utilisateur relit. Dans
    `conversation.md` — le fichier fait pour être RELU, § `_journal_conversation`
    — une suite s'écrivait « [Suite de mon message précédent, que j'ai continué
    pendant que tu réfléchissais. Réponds à l'ensemble.] et puis mardi », et
    c'est l'instrument qui s'invite dans la trace de la parole.

    **Ne retire que le bloc de TÊTE entre crochets, et seulement s'il reste
    quelque chose derrière.** Une phrase qui commencerait vraiment par un
    crochet ne se vide donc pas, et l'étiquette seule (un morceau vide) se
    garde telle quelle plutôt que de rendre une ligne muette.

    Vaut pour l'enveloppe de l'échelle d'interruption comme pour l'étiquette de
    la suite : les deux sont du même genre, posées devant, entre crochets.
    """
    try:
        brut = str(texte or "")
    except Exception:                                         # noqa: BLE001
        return ""
    corps = brut.strip()
    if not corps.startswith("["):
        return corps
    fin = corps.find("]")
    if fin < 0:
        return corps
    reste = corps[fin + 1:].strip()
    return reste or corps


def motif_sans_capacite(cerveau: str, *, capable: bool = False) -> str:
    """Pourquoi la case est grisée — `""` quand elle ne l'est pas.

    **Le texte vit dans `cf.CAPACITE_REQUISE`, à côté du réglage**, et pas ici :
    c'est l'écran des réglages qui grise la case, et deux rédactions du même
    motif finiraient par diverger. Cette fonction reste le point d'entrée de la
    chaîne et de la fenêtre, qui n'ont pas à savoir quelle clé porte quelle
    capacité.
    """
    return cf.motif_sans_capacite("envoi_speculatif", cerveau, capable=capable)


class Garde:
    """LA FILE DU § 8.1 : jamais plus d'une réponse en vol.

    Elle répond à un défaut précis, relevé dans ComDecodeAgent avant d'être
    écrit ici : `interrupt()` n'est pas instantané. Entre la demande et la
    clôture du tour coupé, il s'écoule un aller-retour ; si la pause suivante
    tombe dans cet intervalle, le morceau suivant part dans une session qui
    tient encore le précédent — et les deux réponses se mêlent.

    D'où la règle : **ce qui arrive se POSE, et c'est la clôture qui libère.**
    Tout ce qui s'est accumulé part alors en un seul message, parce que
    l'utilisateur, lui, tenait un seul propos.

    Toutes les méthodes sont appelées depuis des fils différents — la capture,
    le fil du tour, celui de l'interface — d'où le verrou. Aucune ne lève.
    """

    def __init__(self, *, delai_s: float = DELAI_GARDE_S,
                 horloge=None, journal: Optional[logging.Logger] = None):
        self.delai_s = max(0.0, float(delai_s))
        self._horloge = horloge or time.monotonic
        self.journal = journal or logger
        self._verrou = threading.RLock()
        self._morceaux: list[str] = []
        self._pieces: list = []
        self._ouverte = True
        self._depuis = 0.0
        self._dit_expiree = False

    # -- ce qu'on en sait ------------------------------------------------
    @property
    def vide(self) -> bool:
        with self._verrou:
            return not self._morceaux

    @property
    def ouverte(self) -> bool:
        """Peut-on envoyer ? Faux tant qu'un tour vole encore."""
        with self._verrou:
            return self._ouverte

    @property
    def combien(self) -> int:
        with self._verrou:
            return len(self._morceaux)

    # -- ce qu'on lui fait -----------------------------------------------
    def poser(self, texte: str, pieces=None) -> None:
        """Un morceau de plus, qui attendra son tour."""
        try:
            t = str(texte or "").strip()
            with self._verrou:
                if t:
                    if not self._morceaux:
                        # DÉCISION ③ : l'attente se compte depuis le PREMIER
                        # morceau. C'est la parole de l'utilisateur qu'on
                        # borne, pas la lenteur du cerveau.
                        self._depuis = float(self._horloge())
                        self._dit_expiree = False
                    self._morceaux.append(t)
                if pieces:
                    self._pieces.extend(list(pieces))
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔭 un morceau n'a pas pu être mis en file "
                                 "(%s) — il est perdu", e)

    def fermer(self) -> None:
        """Un tour part : plus rien ne doit partir avant sa clôture."""
        with self._verrou:
            self._ouverte = False

    def ouvrir(self) -> None:
        """La clôture est arrivée — ce qui attend peut partir."""
        with self._verrou:
            self._ouverte = True

    def expiree(self) -> bool:
        """Le délai de garde est-il dépassé ? **Et si oui, la file s'ouvre.**

        DÉCISION ② : une file vide n'expire jamais. Constater l'expiration sans
        ouvrir ne servirait à rien — l'appelant devrait alors ouvrir lui-même,
        et l'oublier une fois suffirait à perdre la parole qu'on protège.
        """
        try:
            with self._verrou:
                if self._ouverte or not self._morceaux:
                    return False
                if self.delai_s <= 0.0:
                    return False
                if float(self._horloge()) - self._depuis < self.delai_s:
                    return False
                self._ouverte = True
                if not self._dit_expiree:
                    self._dit_expiree = True
                    self.journal.warning(
                        "🔭 le cerveau n'a pas rendu la clôture du tour "
                        "interrompu en %.0f s — on envoie la suite quand "
                        "même. Si cela se répète, c'est son adaptateur qui "
                        "ne tient pas le contrat de fin (REPRISE § 2.2).",
                        self.delai_s)
                return True
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔭 délai de garde : %s", e)
            return False

    def prendre(self) -> tuple[str, list]:
        """Tout ce qui attend, EN UN SEUL texte. Vide la file et la referme.

        DÉCISION ① : la file se referme en partant. Le message qu'on vient de
        prendre ouvre à son tour un tour en vol ; la laisser ouverte ferait
        partir le morceau suivant sur-le-champ, dans une session déjà occupée.
        """
        try:
            with self._verrou:
                morceaux, self._morceaux = self._morceaux, []
                pieces, self._pieces = self._pieces, []
                self._ouverte = False
                self._dit_expiree = False
                return " ".join(morceaux).strip(), pieces
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🔭 la file n'a pas pu être vidée : %s", e)
            return "", []

    def vider(self) -> str:
        """Jeter ce qui attend — à l'arrêt, ou sur un mot d'arrêt. Rend ce
        qu'on perd, pour pouvoir le dire."""
        with self._verrou:
            morceaux, self._morceaux = self._morceaux, []
            self._pieces = []
            self._ouverte = True
            return " ".join(morceaux).strip()


__all__ = ["LIBRE", "RETENUE", "ENGAGEE", "ETATS", "DELAI_GARDE_S",
           "etiquette_suite", "motif_sans_capacite", "Garde"]
