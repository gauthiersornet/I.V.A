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
"""Deux phrases séparées par moins d'un souffle sont UNE phrase.

LE PROBLÈME. La capture ferme un tour de parole sur un silence. Un silence,
c'est aussi ce qu'on fait au milieu d'une phrase quand on cherche un mot, qu'on
reprend son air, ou qu'on hésite. La capture ne sait pas faire la différence —
et elle ne le saura jamais, parce que la différence n'est pas dans le signal :
elle est dans ce qui vient APRÈS. Mesuré en séance : « ça marche super pour le
moment » et « mais si on peut améliorer go » sont partis en deux tours, et le
modèle a répondu deux fois.

CE QU'ON FAIT. On ne cherche pas à mieux fermer — c'est perdu d'avance, et
rallonger la borne de silence ne fait que retarder la coupure pour tout le
monde. On rassemble APRÈS. Un tour de parole n'est pas livré au modèle tant que
son auteur n'a pas laissé passer le délai de rassemblement. S'il reprend avant,
les deux morceaux ne font qu'un message.

CE QUI SUSPEND L'ATTENTE. Le délai ne court pas pendant que quelqu'un parle :
« si j'ai pas fini il faut attendre la fin de mon message avant d'envoyer ». Un
tour qui vient de se fermer alors que la parole continue déjà (une respiration
prise pour une fin) attend donc la vraie fin, pas trois secondes de plus.

ET AUCUNE DURÉE NE PASSE AVANT CETTE RÈGLE. Un plafond était consulté d'abord,
et il coupait donc la parole : deux messages sont partis en pleine explication
sous le motif « durée maximale atteinte ». Une borne en dur ne peut pas savoir
ce qu'elle interrompt — une explication de deux minutes n'est pas un
emballement, et aucune valeur ne sépare les deux. Le seul fait qui dise « il a
fini » est la PAUSE. Tant que des trames passent la détection de parole, on
attend, sans limite ; et si plus rien ne rend la main, on le DIT au lieu de
livrer une phrase coupée en deux.

DEUX QUESTIONS, ET LES CONFONDRE COUPE LA PAROLE (briefing § 1.8). « Cette
phrase est-elle complète ? » se répond au SEGMENT — marque de Whisper, tokens
faibles, détecteur de fin de tour — et décide s'il faut espérer d'autres chunks.
« Le prompt est-il fini ? » se répond au TOUR, et c'est une CONJONCTION : plus
aucun segment depuis un temps, ET dernière phrase complète. Le détecteur ne dit
rien de la seconde ; ce qu'accumule ce module, ce sont des phrases complètes.

CE QUI NE SE RASSEMBLE PAS. Deux locuteurs différents. Si quelqu'un d'autre
prend la parole, le message en attente part immédiatement : ce n'est pas sa
suite, c'est sa réponse, et les coller ferait dire à l'un ce qu'a dit l'autre.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import numpy as np


#: Ce que Whisper pose quand il n'a pas entendu la fin de la phrase.
_INACHEVE = ("…", "...")


def texte_inacheve(texte: str) -> bool:
    """La phrase s'arrête-t-elle au milieu ? **Sur la forme, pas sur le sens.**

    C'est la moitié de Q1 qui ne demande aucun modèle : Whisper marque
    lui-même une phrase qu'il n'a pas vue finir, par des points de suspension.
    Le signal est le sien, pas une heuristique posée par-dessus.

    **On ne teste QUE la marque explicite, et c'est délibéré.** « Pas de
    ponctuation finale » attraperait davantage de cas — et se tromperait sur
    toutes les phrases courtes que Whisper rend sans point, qui sont
    parfaitement complètes. Retenir à tort un message fini est le défaut cher
    ici : l'utilisateur attend une réponse qui ne vient pas, sans rien pour
    comprendre. On préfère laisser passer des inachèvements que d'en inventer.

    L'autre moitié — l'inachèvement de SENS, « fin sur un connecteur, une
    préposition en suspens » — est le travail du détecteur de fin de tour, et
    il ne peut pas se déduire de la ponctuation. Voir le briefing § 1.8, Q1.
    """
    return str(texte or "").rstrip().endswith(_INACHEVE)


class Rassembleur:
    """Retient un tour de parole le temps de savoir s'il en appelle un autre.

    `livrer` est appelé depuis le fil qui bat — jamais depuis un fil à lui.
    C'est voulu : la chaîne livre déjà les phrases depuis son fil de travail,
    et un rassembleur qui livrerait de son côté ferait entrer une phrase dans
    la conversation pendant qu'une autre s'y trouve déjà.
    """

    def __init__(self, livrer: Callable[[object], None], *,
                 delai_s: float = 3.0, plafond_s: float = 30.0,
                 delai_inacheve_s: Optional[float] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 journal: Optional[logging.Logger] = None):
        self._livrer = livrer
        self.delai_s = max(0.0, float(delai_s))
        # LE SILENCE EXIGÉ QUAND LA DERNIÈRE PHRASE S'ARRÊTE AU MILIEU.
        #
        # Q2 — « le prompt est-il fini ? » — est une CONJONCTION : plus de
        # nouveau segment depuis un temps, ET dernière phrase complète. Une
        # phrase inachevée ne scelle donc pas.
        #
        # **Mais elle ne peut pas retenir le message pour toujours.** Si
        # quelqu'un s'arrête vraiment sur « et après il fait… », plus aucun
        # chunk ne viendra, et une porte pure garderait sa demande sans fin.
        # L'inachèvement achète donc une patience SUPPLÉMENTAIRE — le temps
        # qu'une reprise arrive — puis la porte cède en le disant.
        #
        # Ce n'est pas le plafond qu'on vient de retirer : celui-là coupait
        # quelqu'un qui PARLAIT. Ici personne ne parle, et la question n'est
        # pas « faut-il l'interrompre » mais « combien de temps espérer une
        # suite qui ne vient peut-être pas ».
        self.delai_inacheve_s = max(
            self.delai_s,
            float(delai_inacheve_s if delai_inacheve_s is not None
                  else self.delai_s * 2.5))
        # LE PLAFOND N'EST PAS UN RÉGLAGE DE PLUS : c'est la durée maximale
        # d'un tour de parole, qu'on connaît déjà. Sans lui, une détection de
        # parole restée coincée — un ventilateur, une télévision — retiendrait
        # le message indéfiniment, et l'écran n'en dirait rien.
        self.plafond_s = max(self.delai_s, float(plafond_s))
        self._horloge = horloge
        self.journal = journal or logging.getLogger("voix")
        self._verrou = threading.RLock()
        self._attente = None          # la phrase retenue
        # `_depuis` A DISPARU — § 5.4 de `docs/scellement_en_vol.md`.
        #
        # Il tenait l'instant d'arrivée de la dernière phrase TRANSCRITE, et il
        # servait à mesurer le silence. Deux erreurs en une : ce n'est pas le
        # bon événement (dix secondes de parole entre deux phrases comptaient
        # pour dix secondes de silence à l'instant où `parle` retombait), et ce
        # n'est pas la bonne horloge (celle du mur, pendant que le fil de
        # capture est bloqué par Whisper).
        #
        # Le silence est désormais MESURÉ PAR L'ÉCOUTEUR, en temps audio,
        # depuis la dernière trame de parole, et il arrive en argument. Une
        # phrase qui arrive n'achète plus trois secondes : c'est le silence de
        # l'utilisateur qui les achète.
        self._ouvert = 0.0            # arrivée du PREMIER morceau — l'ALARME
        self._morceaux = 0
        # Dit UNE FOIS que ça dure, sans jamais forcer l'envoi.
        self._dit_ca_dure = False
        # POURQUOI LE DERNIER SCELLEMENT A PRIS CE TEMPS-LÀ — § 9.4 point 1.
        #
        # Lui seul le sait : la chaîne lui passe le drapeau d'inachèvement,
        # mais c'est `battre()` qui choisit entre les deux délais, et personne
        # d'autre. Deux attributs morts tant qu'on ne les lit pas — le
        # rassembleur ne connaît ni le chronomètre ni le journal de session, et
        # ce n'est pas à lui de les connaître : il RÉPOND, il ne déclare pas.
        #
        # Les mots sont ceux de `core.reactivite` (`PATIENCES`, `CRITERES`), et
        # on ne les importe pas : le corps de la voix ne dépend pas de son
        # instrument. Si l'un des deux vocabulaires changeait, c'est le critère
        # E-7 d'`etape32` qui le dirait, pas un import.
        self.derniere_patience = ""
        self.dernier_critere = ""

    # -- ce que la chaîne appelle ------------------------------------------
    def accueillir(self, phrase) -> None:
        """Un tour de parole vient d'être attribué. On le retient."""
        with self._verrou:
            maintenant = self._horloge()
            if self.delai_s <= 0.0:
                # LE RÉGLAGE À ZÉRO REND EXACTEMENT LE COMPORTEMENT D'AVANT :
                # chaque tour part seul, tout de suite. Attendre un battement
                # pour livrer ce qu'on ne retient pas ajouterait un délai là
                # où l'on a demandé qu'il n'y en ait aucun.
                self._livrer(phrase)
                return
            if self._attente is not None and self._va_avec(phrase):
                self._attente = self._coller(self._attente, phrase)
                self._morceaux += 1
                self.journal.info(
                    "🧩 rassemblé avec le morceau précédent (%d) : « %s »",
                    self._morceaux, self._attente.texte[:60])
                return
            # Pas la suite : ce qui attendait part MAINTENANT, avant l'autre.
            # L'ordre de la conversation ne se négocie pas.
            if self._attente is not None:
                self._sortir("un autre locuteur prend la parole")
            self._attente = phrase
            self._ouvert = maintenant
            self._morceaux = 1
            self._dit_ca_dure = False

    def battre(self, occupe: bool, silence_s: float = 0.0, *,
               forcer: bool = False) -> None:
        """Le battement du fil de travail. Livre quand le SILENCE RÉEL a tenu.

        Deux faits, et aucune horloge à soi — § 5.4 de
        `docs/scellement_en_vol.md` :

          `occupe`      la chaîne audio n'est pas vidée : quelqu'un parle, ou
                        un segment fermé n'a pas encore été livré. Tant que
                        c'est vrai, RIEN ne part, quelle que soit la durée
                        annoncée.
          `silence_s`   le silence réel, compté par l'écouteur en temps audio
                        depuis la dernière trame de PAROLE. C'est la seule
                        horloge qui décide ici.

        **Pourquoi `occupe` et non `parle`.** `parle` ment. `Ecouteur._fermer()`
        remet l'écouteur à zéro AVANT de transcrire : pendant les deux à onze
        secondes que met Whisper, `parle` dit « silence » alors que la personne
        parle encore. Le premier battement scellait alors le tour, et la suite
        de la demande revenait comme un second tour sans rapport. C'est le
        défaut mesuré au § 3 : « je suis coupé en plein milieu ».

        `forcer` = la fin de la séance : on n'attend plus une reprise qui
        n'aura pas lieu.
        """
        with self._verrou:
            if self._attente is None:
                return
            if forcer:
                # Ni l'une ni l'autre des deux patiences : rien n'a été
                # attendu, on vide ce qui restait.
                self.derniere_patience = ""
                self.dernier_critere = ""
                self._sortir("la séance se termine")
                return
            maintenant = self._horloge()
            # L'ALARME SE LIT DANS LES DEUX ÉTATS, et elle ne livre rien.
            #
            # Le plafond scellait, quand personne ne parlait. Il ne scelle plus
            # : c'était la dernière durée qui décidait, et le § 9.3 exige
            # qu'aucune horloge murale n'entre dans cette décision. Un message
            # retenu trop longtemps est un DÉFAUT à montrer, pas une phrase à
            # couper — livrer la moitié d'un propos pour se protéger d'un
            # ventilateur, c'est payer le cas rare avec le cas courant.
            self._dire_si_ca_dure(maintenant)
            if occupe:
                # TANT QUE LA CHAÎNE AUDIO N'EST PAS VIDÉE, ON N'ENVOIE PAS —
                # ET AUCUNE DURÉE NE PASSE AVANT CETTE RÈGLE.
                #
                # Le plafond était consulté EN PREMIER, donc il coupait la
                # parole. Mesuré en séance : « il me coupe alors que je n'ai
                # pas terminé de prompter », et deux messages partis en pleine
                # explication sous le motif « durée maximale atteinte ».
                #
                # Une borne en dur ne peut pas savoir ce qu'elle interrompt.
                # Une explication qui demande deux minutes n'est pas un
                # emballement, et il n'existe aucune valeur qui distingue les
                # deux — c'est pourquoi on ne la cherche plus. Le seul fait qui
                # dise « il a fini » est la PAUSE, et elle est déjà mesurée
                # plus bas — par l'écouteur, en temps audio.
                return
            # LA PORTE DE Q1 : UNE PHRASE INACHEVÉE NE SCELLE PAS.
            #
            # Ce qui décide n'est pas une durée — c'est la même leçon qu'au
            # plafond. Formulé « le détecteur rallonge le délai », on cherche
            # un coefficient qu'on ne trouve jamais ; formulé en porte, il n'y
            # a rien à régler : tant que la dernière phrase s'arrête au milieu,
            # on espère la suite.
            #
            # Le délai n'est là que pour BORNER cet espoir, pas pour arbitrer.
            if self._inacheve():
                if silence_s + 1e-9 < self.delai_inacheve_s:
                    return
                self.derniere_patience = "inachevée"
                self._sortir(
                    "la phrase s'arrêtait au milieu, mais rien n'est venu "
                    "en %.1f s — on envoie ce qu'on a" % self.delai_inacheve_s)
                return
            if silence_s + 1e-9 >= self.delai_s:
                # LA PATIENCE NORMALE SE NOMME AUSSI, et le cas est celui qu'on
                # oublie. Un champ laissé vide se lit « je ne sais pas » — soit
                # exactement ce que ces deux mots viennent retirer de la ligne.
                self.derniere_patience = "normale"
                self.dernier_critere = ""
                self._sortir("le silence a tenu %.1f s (mesuré à l'écoute, "
                             "pas à l'horloge)" % silence_s)

    def oublier(self) -> str:
        """Jeter ce qui attend — à l'arrêt. Rend ce qui est perdu, pour le dire."""
        with self._verrou:
            if self._attente is None:
                return ""
            texte = self._attente.texte
            self._attente = None
            self._morceaux = 0
            self._dit_ca_dure = False
            return texte

    @property
    def en_attente(self) -> bool:
        with self._verrou:
            return self._attente is not None

    def texte_en_attente(self) -> str:
        """Ce que le tour retenu porte DÉJÀ. `""` quand rien n'attend.

        C'est le contexte du morceau suivant : la transcription le reçoit en
        amorce, pour qu'un morceau coupé sur une pause ne soit pas décodé comme
        s'il commençait une phrase. Sous le verrou — la transcription tourne
        sur le fil qui moud, l'accueil sur celui qui travaille.
        """
        with self._verrou:
            if self._attente is None:
                return ""
            return str(getattr(self._attente, "texte", "") or "")

    # -- l'intérieur --------------------------------------------------------
    def _va_avec(self, phrase) -> bool:
        """La suite du même message, ou le tour de quelqu'un d'autre ?

        Le locuteur, et lui seul. Le rôle en découle, et le comparer en plus
        n'ajouterait qu'une occasion de refuser un rassemblement légitime.
        Deux anonymes SANS NOM ne se rassemblent pas : rien ne dit que c'est la
        même personne, et les coller inventerait un interlocuteur.
        """
        a, b = self._attente, phrase
        if a.locuteur is None or b.locuteur is None:
            return False
        return a.locuteur == b.locuteur

    @staticmethod
    def _coller(a, b):
        """Un seul message, fait de deux morceaux."""
        texte = (a.texte.rstrip() + " " + b.texte.lstrip()).strip()
        audio = a.audio
        if a.audio is not None and b.audio is not None:
            try:
                audio = np.concatenate([np.asarray(a.audio), np.asarray(b.audio)])
            except Exception:                                     # noqa: BLE001
                audio = a.audio          # tant pis : le texte, lui, est entier
        # `provisoire` se PROPAGE. Si l'un des morceaux n'a été attribué qu'à
        # l'hésitation, le message entier l'est : la moitié pourrait être d'un
        # autre, et se souvenir du doute vaut mieux que de l'oublier en route.
        # `inachevee` NE SE PROPAGE PAS COMME `provisoire`, et l'opposer est
        # exactement le point. Le doute d'attribution est une TACHE : si l'un
        # des morceaux est douteux, le tout l'est. L'inachèvement est un ÉTAT
        # DE FIN : c'est la fin du DERNIER morceau qui dit si l'on attend une
        # suite. Un « et après il fait… » complété par « plus cher » n'est plus
        # inachevé — le prendre pour tel retiendrait le message alors que la
        # phrase vient précisément d'être terminée.
        return type(a)(texte=texte, locuteur=a.locuteur, role=a.role,
                       provisoire=a.provisoire or b.provisoire,
                       inachevee=getattr(b, "inachevee", False),
                       ms_parole=int(a.ms_parole) + int(b.ms_parole),
                       audio=audio)

    def _inacheve(self) -> bool:
        """Le DERNIER morceau s'arrête-t-il au milieu ? Lui seul décide.

        Pas le message entier : ce qui dit « il va continuer » est la fin de ce
        qu'on vient d'entendre, pas ce qui la précède. Un tour fait de trois
        phrases dont la première était tronquée puis complétée est fini si la
        troisième l'est.

        Deux sources, et la chaîne les a déjà réunies dans `inachevee` : la
        marque de Whisper (`texte_inacheve`) et le détecteur de fin de tour.
        On relit tout de même la forme du texte, pour que le rassembleur reste
        juste quand on l'emploie seul — au banc, ou depuis un appelant qui ne
        connaît pas le drapeau.
        """
        p = self._attente
        if p is None:
            self.dernier_critere = ""
            return False
        # LE CRITÈRE SE NOMME ICI, pas plus tard. Deux sources, et elles ne se
        # valent pas : la chaîne a posé le motif en consultant les trois
        # indices dans l'ordre, et c'est donc le sien qui prime. La relecture
        # de la forme n'est qu'un filet pour l'emploi seul — au banc, ou depuis
        # un appelant qui ne connaît pas le drapeau — et elle ne peut nommer
        # que ce qu'elle vient de lire.
        motif = str(getattr(p, "motif_inacheve", "") or "")
        if bool(getattr(p, "inachevee", False)):
            self.dernier_critere = motif
            return True
        if texte_inacheve(getattr(p, "texte", "")):
            self.dernier_critere = motif or "forme"
            return True
        self.dernier_critere = ""
        return False

    def _dire_si_ca_dure(self, maintenant: float) -> None:
        """Une VAD coincée retient le message SANS FIN — il faut le voir.

        C'est le prix de la règle du dessus, et il se paie en clair. Plus
        aucune durée ne force l'envoi : si la détection de parole reste allumée
        sur un ventilateur, une télévision ou un écho, le message attend
        indéfiniment et l'écran ne dirait rien.

        On ne le livre pas pour autant — livrer une phrase coupée en deux est
        précisément ce qu'on vient de retirer. On le DIT, une fois, en nommant
        les deux causes possibles : quelqu'un parle vraiment depuis longtemps,
        ou plus rien ne rend la main. L'utilisateur, lui, sait laquelle des
        deux il est en train de vivre.
        """
        if self._dit_ca_dure or maintenant - self._ouvert < self.plafond_s:
            return
        self._dit_ca_dure = True
        self.journal.warning(
            "🧩 %.0f s sans pause — le message attend toujours. Quelqu'un "
            "parle encore, ou la détection de parole ne rend pas la main "
            "(ventilateur, télévision, écho). Rien n'est perdu : le tour "
            "partira à la première vraie pause.", maintenant - self._ouvert)

    def _sortir(self, motif: str) -> None:
        phrase, self._attente = self._attente, None
        morceaux, self._morceaux = self._morceaux, 0
        self._dit_ca_dure = False
        if morceaux > 1:
            self.journal.info("🧩 %d morceaux en un message — %s",
                              morceaux, motif)
        self._livrer(phrase)
