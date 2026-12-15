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
"""L'orchestrateur — la boucle de salve. § 4.3, § 7.1, § 8.2.

    le modèle demande → on autorise → on exécute → on rend → on relit

**Le TRANSPORT n'est pas ici.** Il appartient au connecteur (§ 7.2).
L'orchestrateur ne voit que des `AppelOutil` NORMALISÉS et ne contient aucune
branche « Copilot » ni « Claude » — c'est le seul moyen d'ajouter un cerveau
sans toucher à la boucle, et d'ajouter un outil sans toucher au cerveau.

Cinq choses s'y jouent, et chacune protège d'un défaut observé.

  • **Un appel d'outil répond TOUJOURS** (invariant 4). Refusé, coupé, inconnu,
    tombé : il y a une trame de résultat. Sans elle, le modèle enchaîne en
    supposant que ça a marché — et il décrit alors de mémoire ce qu'il n'a
    jamais reçu.

  • **Le ⏹ se consulte entre les appels ET pendant les attentes.** Le reste de
    la salve ne s'exécute pas en silence : Copilot doit savoir que sa demande
    n'a PAS eu lieu, sinon il enchaîne comme si.

  • **ON PARLE AU FIL DE L'EAU, et la sourdine de chaîne n'existe plus.** Les
    paroles étaient mises en tampon jusqu'à la fin du flux, puis prononcées
    d'un bloc — et les paroles INTERMÉDIAIRES d'un enchaînement d'outils
    étaient tues. Deux conséquences, l'une mesurée en séance et l'autre
    décidée :

      – rien ne se disait tant que le modèle n'avait pas fini d'écrire, ce qui
        ajoutait au premier mot toute la durée de sa rédaction ;
      – « si dans une même réponse Copilot dit quelque chose et fait un appel
        d'outil, ce qu'il dit doit être prononcé ». Se taire sur « je regarde
        ton agenda » laissait un silence qu'aucun voyant n'expliquait.

    Chaque phrase part donc à la synthèse dès qu'elle arrive. La contrepartie
    est assumée : on prononce sans savoir encore si un appel d'outil suit.

  • **CE QUI EST PARTI À LA SYNTHÈSE NE REPART PAS.** C'est ce qui remplace la
    sourdine, et c'est la seule garde qui compte ici : le tour se poursuit
    après un appel d'outil, le modèle reprend souvent son fil, et sans mémoire
    de ce qui a déjà été dit l'application le redirait à chaque relance.

  • **Le piétinement.** Un modèle qui redemande trois fois le même appel avec
    les mêmes arguments ne progresse pas : on le lui DIT plutôt que de le
    laisser tourner. Le compter par signature, et non par nombre de tours,
    permet à une vraie boucle de travail de se dérouler.

  • **Le corps AMENDE le texte** quand une pièce a été rejetée par le sas. Le
    mod a rendu son compte rendu AVANT que le corps ne décide du sort de la
    pièce : sans amendement, il aurait écrit « capture jointe » et le modèle
    raisonnerait sur une image qu'il n'a pas reçue.
"""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Optional, Sequence

from core import contrats as ct
from core import entete as ent
from core import reactivite as rea
from core.registre import SEPARATEUR

logger = logging.getLogger("core.orchestrateur")


class Bouche:
    """Le canal de parole d'UN tour. Ouvert une fois, nourri au fil de l'eau.

    UN SEUL `dire()` POUR TOUT LE TOUR, et c'est la raison d'être de cette
    classe. Prononcer chaque phrase par un appel séparé serait plus simple à
    écrire et referait, à chaque phrase, le pipeline de synthèse : plus rien ne
    courrait devant la lecture, et le silence qu'on vient de retirer entre deux
    morceaux reviendrait entre chaque phrase. On ouvre donc la bouche une fois,
    on y verse les phrases quand elles arrivent, et on la referme à la fin.

    `dire` est appelé sur un fil À PART parce qu'il BLOQUE jusqu'à la fin de la
    lecture — c'est son contrat — pendant que l'appelant, lui, continue de
    consommer le flux du modèle.
    """

    def __init__(self, dire: Optional[Callable[[Iterable[str]], None]], *,
                 retenue: bool = False,
                 journal: Optional[logging.Logger] = None):
        self._dire = dire
        # RETENUE — § 4.2 du briefing de l'envoi spéculatif.
        #
        # Retenue, la bouche ACCUMULE et NE LANCE PAS SON FIL. C'est le point
        # qui compte, et il n'est pas évident : on aurait pu laisser le fil
        # partir et bloquer le générateur avant son premier `yield`. Mais
        # `Chaine.dire` prend le verrou de parole et construit son pipeline à
        # l'APPEL, pas au premier morceau — une bouche retenue tiendrait donc
        # le verrou de parole et se déclarerait « en lecture » sans qu'un son
        # existe. La fenêtre, qui retient une parole tant qu'une lecture dure,
        # garderait alors cette parole pour toujours.
        #
        # Ne rien lancer du tout est à la fois plus simple et plus vrai : tant
        # que personne n'est engagé, la synthèse n'a pas à savoir qu'un tour
        # existe.
        self._retenue = bool(retenue)
        self.journal = journal or logger
        self._file: queue.Queue = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        # CE QU'ON FAIT QUAND LA LECTURE S'ACHÈVE, et de quoi le faire UNE SEULE
        # FOIS. Le tour découplé pose ce rappel APRÈS avoir clos la bouche : la
        # lecture peut très bien s'être terminée entre les deux, et un rappel
        # posé trop tard ne partirait jamais. Voir `sur_fin_de_lecture`.
        self._verrou_fin = threading.Lock()
        self._apres: Optional[Callable[[], None]] = None
        self._lecture_terminee = False
        # CE QUI EST DÉJÀ PARTI À LA SYNTHÈSE. Le tour se poursuit après un
        # appel d'outil et le modèle reprend souvent son fil : sans cette
        # mémoire, la même phrase repartirait à chaque relance.
        self._dit: list[str] = []
        # FERMÉE = plus rien n'y entre. Le drapeau se lève AVANT le jeton de
        # fin : ce qui serait versé après aurait l'air d'être parti et ne
        # serait jamais lu — voir `verser`.
        self._fermee = False

    @property
    def dit(self) -> list[str]:
        return list(self._dit)

    @property
    def ouverte(self) -> bool:
        return not self._fermee

    @property
    def retenue(self) -> bool:
        """La réponse est-elle encore muette ? **Lu depuis le fil du tour.**"""
        return self._retenue

    def engager(self) -> None:
        """Le silence a tenu : ce qui était retenu peut se dire — § 9.3.

        Idempotent, et appelé sans savoir si la bouche était retenue : la
        fenêtre engage à chaque fois que le seuil tombe, et vérifier d'abord
        ferait deux appels là où un seul suffit.
        """
        if not self._retenue:
            return
        self._retenue = False
        self.journal.info("🔊 réponse engagée — ce qui était retenu se dit")
        self._demarrer()

    def jeter(self, motif: str = "") -> None:
        """Jeter ce qu'on tenait. **Rien n'a été prononcé : rien à rattraper.**

        Elle se FERME en même temps, et c'est voulu : ce qui serait versé
        ensuite par un flux qu'on vient d'interrompre aurait l'air d'être
        parti, et ne serait jamais lu. Fermer ici est la seule façon de ne pas
        mentir à `verser`.

        Elle ne touche NI à `Interruption` NI au connecteur : jeter une voix
        n'interrompt pas un modèle, et c'est tout le § 8.3.
        """
        self._fermee = True
        perdu = 0
        while True:
            try:
                if self._file.get_nowait() is not None:
                    perdu += 1
            except queue.Empty:
                break
        self._dit.clear()
        if perdu:
            self.journal.info("🔊 %d phrase(s) jetée(s) sans être prononcée(s)"
                              " — %s", perdu, motif or "réponse interrompue")
        # ET ON RELÂCHE QUI ATTENDAIT LA FIN DE LECTURE. Le tour découplé pose
        # un rappel « quand la lecture s'achève » ; une lecture qui n'a jamais
        # commencé ne s'achèvera jamais, et ce rappel ne partirait pas.
        self._fin_de_lecture()

    def _demarrer(self) -> None:
        """Lance le fil de parole s'il ne tourne pas déjà. Jamais retenue.

        **C'EST ICI QUE SE DATE LA PREMIÈRE PHRASE ENTIÈRE** — § 9.4 point 2.
        Pas dans `verser`, et la différence est tout l'intérêt de l'instant :
        une bouche retenue a reçu sa phrase depuis longtemps sans que la
        synthèse en sache rien. Daté à `verser`, l'instant mesurerait « le
        modèle a écrit une phrase » ; daté ici, il mesure « la synthèse a reçu
        une phrase », et c'est bien la frontière qu'on cherchait : ce qui vient
        après lui appartient à Kokoro, ce qui vient avant appartient au modèle
        et à la retenue.
        """
        if self._retenue or self._dire is None or self._fil is not None:
            return
        rea.chrono().premiere_phrase()
        self._fil = threading.Thread(target=self._parler, daemon=True)
        self._fil.start()

    def verser(self, texte: str, *, redire: bool = False) -> bool:
        """Une phrase de plus. Rend `False` si elle avait déjà été dite.

        `redire` : la dire MÊME si elle l'a déjà été, et sans la retenir. C'est
        la question vocale de l'arbitre (`core/voix/arbitrage.py`) : « Demande
        de capture d'écran : oui, confidentialiser ou non ? » se pose autant de
        fois qu'il y a de captures dans le tour, et la dédoublonner ferait
        taire toutes les demandes après la première. Elle passe par CETTE
        bouche parce que la synthèse est tenue par elle pour tout le tour :
        un `dire()` direct attendrait la fin du tour — c'est-à-dire la réponse
        à la question qu'il devait poser.
        """
        texte = (texte or "").strip()
        if not texte or self._fermee:
            return False
        if not redire:
            if texte in self._dit:
                self.journal.info("🔊 déjà prononcé, on ne le redit pas : %s",
                                  texte[:60])
                return False
            self._dit.append(texte)
        if self._dire is None:
            return True                # rien à quoi parler : on note, on passe
        self._demarrer()
        # LA FILE N'EST PAS BORNÉE, et c'est voulu : ce qui borne l'avance,
        # c'est la profondeur du pipeline de synthèse, pas ce tuyau-ci. Le
        # borner ici bloquerait la lecture du flux du modèle — donc la
        # détection des appels d'outils — derrière la lenteur de la voix.
        self._file.put(texte)
        return True

    def relacher(self) -> None:
        """Le flux marque une pause : ce qui est retenu en amont de la voix
        peut partir.

        LA PHRASE QUI PRÉCÈDE UN APPEL D'OUTIL NE SE DISAIT QU'APRÈS L'OUTIL.
        Constaté en séance, sur Copilot comme sur le SDK Claude : « je
        commence par demander la vue de l'écran » s'affichait, puis se
        taisait le temps de l'autorisation, de la capture, et de la réponse
        suivante du modèle — dix à soixante secondes — pour se dire enfin,
        collée à la suite. L'équilibrage de la chaîne (`fp.equilibrer`) ne
        laisse partir un morceau qu'une fois le SUIVANT connu, et le suivant
        n'arrivait qu'après l'aller-retour. Il tenait la phrase.

        Une frontière — un texte vide — lui dit qu'il n'y a pas de suivant à
        attendre. L'orchestrateur l'envoie à la fin de chaque flux ; la bouche
        l'envoie aussi d'elle-même après `RELACHE_S` de silence, pour un
        modèle qui marque une pause au milieu de sa réponse.
        """
        if self._fil is None:
            return
        self._file.put("")

    # Ce qu'on accorde à la lecture pour finir, une fois le tour clos. Long,
    # parce qu'une réponse peut faire plusieurs minutes à dire — mais BORNÉ,
    # parce qu'une attente sans borne ici gèle l'application entière.
    PATIENCE_S = 300.0
    # Le silence du flux au bout duquel la bouche relâche d'elle-même ce que
    # l'équilibrage retient — voir `relacher`. Une seconde et demie : plus
    # court qu'un aller-retour d'outil, plus long qu'un souffle entre deux
    # phrases d'un modèle qui écrit.
    RELACHE_S = 1.5

    def fermer(self) -> None:
        """Plus rien ne viendra. On attend que ce qui est versé soit dit.

        **L'ATTENTE EST BORNÉE, ET CE N'EST PAS UNE PRÉCAUTION DE STYLE.**

        Ce `join` est le dernier geste de `tour()`. S'il ne revient pas, le
        tour ne se termine jamais : `_tour_en_vol` reste posé, toute parole
        suivante s'empile en attente, la sonnette ne décroche plus, et
        l'application paraît morte alors qu'un seul fil est bloqué. Il suffit
        pour cela que la lecture attende quelque chose qui ne viendra pas — une
        pause réflexe jamais levée, un verrou de parole tenu par un tour
        précédent.
        """
        self._fermee = True
        if self._fil is None:
            return
        self._file.put(None)
        self._fil.join(self.PATIENCE_S)
        if self._fil.is_alive():
            # ON LE DIT, ET L'ON REND LA MAIN. Le fil est en dérive ; le
            # retenir ne le débloquera pas et emporterait tout le reste avec
            # lui. La parole en cours est perdue, la conversation continue.
            self.journal.warning(
                "🔊 la lecture n'a pas rendu la main en %.0f s — le tour se "
                "termine sans elle", self.PATIENCE_S)
        self._fil = None

    # ------------------------------------------------------------------
    # LE TOUR DÉCOUPLÉ — § 3.1 du briefing du tour découplé
    # ------------------------------------------------------------------
    # `fermer()` JOINT, `clore()` NON, et c'est toute la différence entre les
    # deux modes. Tant que la fin du tour était la fin de la voix, joindre
    # était le geste juste : l'appelant ne devait pas rouvrir le micro sur une
    # phrase en cours. Découplé, le tour finit avec le MODÈLE — la lecture lui
    # survit — et joindre reviendrait à ne rien découpler du tout.
    #
    # On ne remplace donc pas l'un par l'autre : les deux coexistent, parce que
    # la case peut être décochée, et décochée le comportement doit être
    # STRICTEMENT celui d'aujourd'hui.
    @property
    def en_lecture(self) -> bool:
        """La voix est-elle encore en train de lire ce qui a été versé ?"""
        fil = self._fil
        return fil is not None and fil.is_alive()

    def clore(self) -> bool:
        """Plus rien n'y entre, et l'on rend la main TOUT DE SUITE.

        Rend `True` si une lecture continue derrière — il y a donc quelqu'un à
        attendre, ou à couper — et `False` s'il n'y avait rien à lire.

        **Le `False` compte autant que le `True`.** Un tour qui n'a rien
        prononcé doit quand même voir sa fin de lecture signalée : sans cela,
        le chronomètre attendrait une fin qui n'arrivera jamais et la ligne de
        mesure du tour ne s'écrirait pas du tout.
        """
        self._fermee = True
        if self._fil is None:
            self._fin_de_lecture()
            return False
        self._file.put(None)
        return True

    def sur_fin_de_lecture(self, rappel: Callable[[], None]) -> None:
        """Ce qu'on fera quand la lecture s'achèvera — ou TOUT DE SUITE si elle
        est déjà finie.

        LE RAPPEL SE POSE APRÈS LA CLÔTURE, et c'est pour cela que ce
        « tout de suite » existe. Entre `clore()` et cette pose, il y a
        quelques instructions — assez pour qu'une lecture courte se termine
        entre les deux. Un rappel posé trop tard ne partirait jamais, et l'on
        chercherait la mesure manquante du côté du chronomètre.
        """
        partir = False
        with self._verrou_fin:
            if self._lecture_terminee:
                partir = True
            else:
                self._apres = rappel
        if partir:
            self._sonner(rappel)

    def _fin_de_lecture(self) -> None:
        """La lecture est finie. Appelé par le fil de lecture, ou par
        `clore()` quand il n'y en avait pas."""
        with self._verrou_fin:
            self._lecture_terminee = True
            rappel, self._apres = self._apres, None
        if rappel is not None:
            self._sonner(rappel)

    def _sonner(self, rappel: Callable[[], None]) -> None:
        """Ne lève JAMAIS : ce rappel part depuis le fil de lecture, où une
        exception non retenue emporterait la fin de la lecture avec elle."""
        try:
            rappel()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔊 fin de lecture : %s", e)

    # -- l'intérieur --------------------------------------------------------
    def _parler(self) -> None:
        try:
            self._dire(self._couler())
        except Exception as e:                                # noqa: BLE001
            # Ne pas savoir DIRE une réponse ne doit pas la faire perdre : elle
            # est déjà dans le résumé, et le fil l'affichera.
            self.journal.warning("🔊 la réponse n'a pas pu être prononcée : %s",
                                 e)
        finally:
            # QUOI QU'IL ARRIVE — fin normale, panne de la synthèse, lecture
            # coupée. Qui attend la fin de la lecture attend une fin, pas une
            # réussite.
            self._fin_de_lecture()

    def _couler(self) -> Iterator[str]:
        relache = False
        while True:
            try:
                texte = self._file.get(timeout=self.RELACHE_S)
            except queue.Empty:
                # LE FLUX SE TAIT : une frontière, UNE fois, puis on attend
                # de nouveau — voir `relacher`.
                if not relache:
                    relache = True
                    yield ""
                continue
            if texte is None:
                return
            relache = False
            yield texte

# Le nombre de fois qu'un modèle peut redemander LE MÊME appel avant qu'on le
# lui dise. Trois : deux essais peuvent tenir à un argument mal formé qu'il
# corrige ; le troisième est un piétinement.
PIETINEMENT = 3

# COMBIEN DE TEMPS UN APPEL GARÉ PATIENTE. `engagement_ms` vaut deux secondes,
# mais rien ne promet qu'un engagement arrive : la fenêtre peut se fermer, le
# fil de capture s'arrêter. Sans borne, l'appel tiendrait le flux du modèle
# pour toujours — et le cerveau ne répondrait plus du tout, ce qui est le seul
# défaut de ce chantier dont l'utilisateur ne pourrait pas sortir seul.
ATTENTE_ENGAGEMENT_S = 30.0

# Le nombre de relances de la boucle. Ce n'est pas une limite de travail mais
# un garde-fou : au-delà, quelque chose ne converge pas, et laisser tourner
# coûte des jetons sans rien produire.
TOURS_MAX = 12

# Combien de fois on rejoue un flux VIDE avant d'abandonner.
#
# UN, et pas davantage. Un flux vide est presque toujours un accident de
# transport — la page n'avait pas fini de se poser, le modèle a rendu la main
# sans rien écrire — et il ne se reproduit pas au coup suivant. S'il se
# reproduit, c'est autre chose : insister ferait payer deux minutes de plus
# pour la même réponse absente, et masquerait la vraie panne derrière une
# lenteur.
VIDES_MAX = 1


# ============================================================================
# CE QUE FAIT L'AGENT, PENDANT QU'IL LE FAIT
# ============================================================================
# Rapporté trois fois : « on ne sait pas trop ce que fait le modèle entre deux
# interactions vocales ». Le fil n'écrit que ce qui est TERMINÉ — une réponse,
# un compte d'outils. Entre les deux, l'application se tait pendant dix à
# soixante secondes, et rien ne distingue « il réfléchit » de « il est planté ».
#
# **Aucune instrumentation nouvelle.** Tout ce qu'on veut montrer était déjà
# connu ici, à la ligne près : `tour()` sait qu'il attend le flux, `_un_appel`
# sait quel outil part et ce qu'il a rendu, la boucle sait à quelle relance
# elle en est. Cela ne partait qu'au journal de séance, qui n'est pas un écran.
# On ajoute un SECOND observateur aux mêmes endroits.
#
# Les verbes sont ceux de l'utilisateur — « il agit », « il réfléchit », « il
# regarde quelque chose » — et non ceux du code (« flux », « salve »,
# « relance »). Un état qu'il faut traduire pour le lire ne se lit pas.
REPOS, REFLECHIT, PARLE = "repos", "reflechit", "parle"
REGARDE, AGIT, FINI = "regarde", "agit", "fini"
ETATS = (REPOS, REFLECHIT, PARLE, REGARDE, AGIT, FINI)

# LE VERBE SE DÉDUIT DE LA CLASSE DE RISQUE, et de rien d'autre. Lire est
# « regarder » ; écrire, exécuter, envoyer sur le réseau ou détruire sont
# « agir ». C'est la même échelle que la porte emploie pour décider — donc un
# seul vocabulaire pour deux usages, et l'écran ne peut pas raconter autre
# chose que ce que la porte a jugé.
VERBE_PAR_RISQUE = {ct.LECTURE: REGARDE}


def _apercu_appel(appel) -> str:
    """Ce qu'on montre d'un appel, en une ligne. Ne lève jamais.

    On cherche d'abord les arguments qui DISENT quelque chose à un humain —
    une commande, un chemin, un motif — parce qu'un `{"bash_id": "a3f"}` ne
    renseigne personne. Rien de tel : on prend le premier argument venu, ce
    qui vaut toujours mieux que le vide.
    """
    args = getattr(appel, "arguments", None) or {}
    for cle in ("command", "commande", "file_path", "chemin", "path",
                "pattern", "url", "prompt", "query"):
        v = args.get(cle)
        if isinstance(v, str) and v.strip():
            return v.strip()[:160]
    for v in args.values():
        if isinstance(v, str) and v.strip():
            return v.strip()[:160]
    return ""


@dataclass(frozen=True)
class Etape:
    """Un instant de la boucle. **Rendu à l'écran, jamais au modèle.**

    `quoi` est l'un des `ETATS`. `libelle` est déjà une phrase française prête
    à afficher — c'est ici qu'on la compose, parce qu'ici seulement on a les
    trois éléments : le verbe, le nom de l'outil et son aperçu. La composer à
    l'écran obligerait celui-ci à connaître les classes de risque.

    `detail` porte ce qu'on met en petit dessous : le chemin, la commande, le
    motif d'un refus. Il peut être long ; l'écran le borne.
    """
    quoi: str = REPOS
    libelle: str = ""
    detail: str = ""
    relance: int = 0
    relances_max: int = 0


@dataclass
class Resume:
    """Ce qu'un tour a produit. De quoi journaliser sans relire la boucle."""
    texte: str = ""
    relances: int = 0
    appels: int = 0
    refuses: int = 0
    # POURQUOI ils ont été refusés, et pas seulement COMBIEN. Le fil affichait
    # « 1 outil(s), 1 refusé(s) » — un compte sans cause. Relevé en séance :
    # l'utilisateur ACCEPTE la demande d'autorisation, voit « 1 refusé », et
    # n'a aucun moyen de savoir si c'est sa réponse qui s'est perdue, un
    # deuxième arbitrage qu'il n'a pas vu, ou l'outil qui a échoué. Trois
    # causes, trois remèdes, et un seul chiffre pour les trois.
    motifs_refus: list = field(default_factory=list)
    pieces_retenues: int = 0
    pieces_rejetees: int = 0
    productions: list = field(default_factory=list)
    motif_arret: str = ""
    # LE CODE À CÔTÉ DU MOTIF. Le motif se lit, le code se décide dessus —
    # « vide », « tronqué », « coupé ». Router sur le motif reviendrait à
    # chercher des mots dans une phrase française, et la phrase s'améliore.
    code_arret: str = ""
    # Combien de fois le modèle n'a RIEN produit, et combien de fois on a
    # rejoué. Sans ce compte, un tour finalement abouti après deux flux vides
    # ressemble à un tour ordinaire — et l'on ne voit jamais que le cerveau
    # rend du vide une fois sur trois.
    vides: int = 0
    # LES FICHIERS QUE LE CERVEAU DIT AVOIR PRODUITS — des `Piece` de texte
    # portant une adresse, ou ce que la page en dit quand elle n'en porte
    # aucune (une carte OneDrive). Relevés par le connecteur, écrits par
    # l'interface : la voix ne relit pas une adresse.
    livrables: list = field(default_factory=list)

    @property
    def interrompu(self) -> bool:
        return bool(self.motif_arret)


class Orchestrateur:
    """La boucle. Elle ne sait rien du LLM ni des outils : elle arbitre.

    Tout lui est INJECTÉ — le connecteur, le registre, la porte, le sas, le
    drapeau d'interruption, la façon de parler. C'est ce qui permet de
    l'éprouver sur un connecteur factice, comme le § 17 l'exige à l'étape 4.
    """

    VIDES_MAX = VIDES_MAX

    def _rejouable_a_vide(self) -> bool:
        """Le connecteur accepte-t-il qu'on REJOUE un tour resté vide ?

        **La question n'a pas la même réponse selon le transport, et c'est le
        connecteur qui sait.** Chez un cerveau local, rejouer ne coûte qu'une
        génération et rien n'est parti nulle part. Chez Copilot, le message est
        DÉJÀ dans la conversation : rejouer le retaperait, et l'utilisateur
        verrait sa question posée deux fois — au mieux une réponse en double,
        au pire deux salves d'outils pour une seule demande.

        Le défaut est NON : un connecteur qui ne se prononce pas ne se voit pas
        rejouer dans son dos.
        """
        try:
            return bool(self.connecteur.rejouable_a_vide())
        except Exception:                                     # noqa: BLE001
            return False

    def __init__(self, connecteur, registre, porte, sas, *,
                 interruption=None,
                 # `dire` reçoit un FLUX de phrases, pas une chaîne : il est
                 # appelé une fois par tour et consomme au fur et à mesure.
                 # Voir `Bouche`.
                 dire: Optional[Callable[[Iterable[str]], None]] = None,
                 deposer: Optional[Callable[[ct.Production, str], Any]] = None,
                 consigne_systeme: str = "",
                 # L'EN-TÊTE EST UN APPELABLE, PAS UNE CHAÎNE, et c'est tout
                 # le sujet : il doit se calculer au MOMENT de l'envoi. Passé
                 # comme texte, il serait figé à la construction de
                 # l'orchestrateur — c'est-à-dire au démarrage de la session —
                 # et affirmerait la même heure trois heures plus tard. Un
                 # horodatage faux est pire qu'aucun horodatage : le modèle a
                 # désormais une raison de se tromper.
                 entete: Optional[Callable[[], str]] = None,
                 # CE QUI REGARDE LA BOUCLE TOURNER — § l'écran dynamique.
                 # Appelé DEPUIS LE FIL DE TRAVAIL : l'écran doit repasser par
                 # `after()`. Il ne rend rien, il ne peut rien empêcher, et une
                 # exception chez lui n'arrête pas le tour : un afficheur qui
                 # casse ne doit pas coûter une conversation.
                 sur_etape: Optional[Callable[[Etape], None]] = None,
                 # LA CASE `tour_decouple` — § 3.1 du briefing du tour
                 # découplé. UN APPELABLE, pas un booléen : la case se lit au
                 # MOMENT où le tour se termine, et non à la construction de
                 # l'orchestrateur — c'est-à-dire au démarrage de la session.
                 # Figée là, elle ne prendrait effet qu'au prochain lancement.
                 # Le défaut est NON : sans la case, rien ne change.
                 decouple: Optional[Callable[[], bool]] = None,
                 # LE JOURNAL DE SESSION — `None` = aucune trace, et c'est
                 # une réponse, pas une panne. Le corps journalise CE QU'IL
                 # ENVOIE ; ce que le connecteur ajoute par-dessus lui
                 # échappe, et `journal_session.couverture()` le dit.
                 trace=None,
                 tours_max: int = TOURS_MAX,
                 pietinement: int = PIETINEMENT,
                 journal: Optional[logging.Logger] = None):
        self.connecteur = connecteur
        self.registre = registre
        self.porte = porte
        self.sas = sas
        self.interruption = interruption
        self._dire = dire
        self._deposer = deposer
        self.consigne_systeme = consigne_systeme
        self._entete = entete
        self._sur_etape = sur_etape
        self._decouple = decouple
        self.trace = trace
        self.tours_max = max(1, int(tours_max))
        self.pietinement = max(1, int(pietinement))
        self.journal = journal or logger
        self.canal_ouvert = False
        # La bouche du tour EN COURS, `None` entre deux tours — voir `tour()`.
        self.bouche: Optional[Bouche] = None
        # ET LA BOUCHE QUI LIT ENCORE ALORS QUE SON TOUR EST FINI — invariant 2
        # du § 3.1. Découplé, la lecture survit au tour : si plus personne ne
        # la désigne, le ⏹ ne sait plus quoi couper et l'écran ne sait plus
        # qu'une voix parle. `None` dès que la lecture s'achève.
        self.lecture_en_cours: Optional[Bouche] = None
        # LE MODÈLE ÉCRIT-IL ENCORE ? — § 6.2 point 8 du tour découplé.
        #
        # « Couper la lecture ne coupe pas l'agent. S'il a fini de générer, il
        # n'y a rien à interrompre. » Encore faut-il le SAVOIR : sans ce
        # drapeau, l'échelle d'interruption appellerait `interrompre_tour()` à
        # chaque saut de lecture, y compris sur un tour terminé depuis une
        # minute — et chez Copilot cela veut dire envoyer une touche d'arrêt
        # dans une page qui n'attend plus rien.
        self.generation_en_cours = False
        # ET L'OUTIL À EFFET DÉJÀ PARTI. Celui-là FINIT : abandonner une frappe
        # de texte ou un envoi de courriel à moitié fait est pire que de le
        # laisser aller jusqu'au bout. Le NOM, et non un booléen : l'enveloppe
        # le dit au modèle, qui sinon relancerait l'outil en croyant qu'il n'a
        # pas eu lieu.
        self.outil_a_effet = ""
        # ------------------------------------------------------------------
        # LA RÉPONSE RETENUE — § 4.2 et § 9.3 de l'envoi spéculatif
        # ------------------------------------------------------------------
        # Deux transitions, et elles ne reviennent jamais en arrière : retenue
        # → engagée, ou retenue → jetée. Un drapeau et un événement suffisent.
        #
        # `_porte_engagement` est l'attente des OUTILS. Un `Event` et non un
        # verrou : plusieurs appels d'une même salve attendent ensemble, et
        # l'engagement les relâche tous d'un coup. Il naît POSÉ — un
        # orchestrateur qui n'a jamais rien retenu ne fait attendre personne.
        self.retenue = False
        self._porte_engagement = threading.Event()
        self._porte_engagement.set()
        self._reponse_jetee = ""

    # ------------------------------------------------------------------
    # § 7.3 — le verrou de la session sans trace
    # ------------------------------------------------------------------
    def ouvrir_canal(self) -> tuple[bool, str]:
        """Déclare les outils au connecteur — ou DÉSARME tout.

        > Si le connecteur ne garantit pas l'absence de trace,
        > `declarer_outils()` n'est PAS appelé, la passerelle est DÉTRUITE,
        > l'exécuteur avec — et le fil le dit.

        Ne pas envoyer le catalogue ne suffirait pas : une trame trouvée dans
        une réponse resterait exécutable alors que le canal n'a jamais été
        ouvert. C'est le DÉSARMEMENT qui compte, pas le silence.
        """
        self.canal_ouvert = False
        try:
            garanties = self.connecteur.garanties() or {}
        except Exception as e:                                # noqa: BLE001
            return self._desarmer(f"garanties illisibles : {e}")
        sans_trace = garanties.get("sans_trace")
        if sans_trace is not True:
            # LE MOTIF DU CONNECTEUR, pas seulement son verdict. On écrivait
            # « le connecteur ne garantit pas une session sans trace
            # (« False ») » — c'est-à-dire qu'on répétait la question au lieu
            # de rendre la réponse. Le connecteur, lui, SAIT pourquoi : page de
            # connexion, bouton introuvable, bascule qui n'a pas pris. Trois
            # pannes qui ne se corrigent pas au même endroit, et une seule
            # phrase pour les trois.
            dit = str(garanties.get("motif", "") or "").strip()
            return self._desarmer(
                "le connecteur ne garantit pas une session sans trace"
                + (f" — {dit}" if dit else f" (« {sans_trace} »)"))

        outils = self.registre.outils()
        try:
            ok, motif = self.connecteur.declarer_outils(outils)
        except Exception as e:                                # noqa: BLE001
            return self._desarmer(f"la déclaration des outils a levé : {e}")
        if not ok:
            # Déclarer coûte plusieurs tours chez un connecteur textuel et peut
            # ÉCHOUER (§ 7.1). L'utilisateur croirait le modèle outillé alors
            # qu'il n'a rien reçu.
            return self._desarmer(f"les outils n'ont pas été déclarés : {motif}")
        self.canal_ouvert = True
        self.journal.info("🔌 canal d'outils ouvert — %d outil(s) déclarés : %s",
                          len(outils), motif)
        return True, motif

    def desarmer(self, motif: str) -> tuple[bool, str]:
        """Ferme le canal d'outils, et le dit. PUBLIC, parce que la garantie
        peut tomber APRÈS l'ouverture : une discussion neuve dont le
        connecteur n'a pas pu rétablir la session sans trace doit désarmer
        ce canal-ci, sinon une trame trouvée dans une réponse s'exécuterait
        sur une conversation traçable (§ 7.3)."""
        self.canal_ouvert = False
        self.journal.warning("🔌 canal d'outils DÉSARMÉ — %s", motif)
        return False, motif

    _desarmer = desarmer

    # ------------------------------------------------------------------
    # La boucle
    # ------------------------------------------------------------------
    def _etape(self, quoi: str, libelle: str = "", detail: str = "",
               relance: int = 0) -> None:
        """Dit où en est la boucle. **Ne lève jamais, ne bloque jamais.**

        Le `try` n'est pas une précaution de style : l'observateur est fourni
        par l'écran, il touche à Tk, et Tk lève volontiers quand la fenêtre se
        ferme au mauvais moment. Laisser passer cette exception ferait perdre
        le tour — donc la conversation — pour un afficheur.
        """
        if self._sur_etape is None:
            return
        try:
            self._sur_etape(Etape(quoi=quoi, libelle=libelle, detail=detail,
                                  relance=relance,
                                  relances_max=self.tours_max))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("👁 observateur d'étape : %s", e)

    def _verbe(self, nom: str) -> tuple[str, str]:
        """`(état, verbe)` pour cet outil — « regarde » ou « agit ».

        Un outil inconnu du catalogue vaut « agit » : c'est le côté prudent
        pour un AFFICHAGE aussi, car annoncer « il regarde » sur ce qu'on ne
        sait pas nommer donnerait à croire qu'il ne touche à rien.
        """
        outil = self._outil(nom) or {}
        risque = str(outil.get("risque") or ct.RISQUE_CATALOGUE_DEFAUT)
        return (REGARDE, "regarde") if VERBE_PAR_RISQUE.get(risque) == REGARDE \
            else (AGIT, "agit")

    def _avec_entete(self, texte: str) -> str:
        """Le texte tel qu'il PART, en-tête comprise. Ne lève jamais.

        Ici et nulle part ailleurs : c'est le seul point par lequel passent la
        voix, le clavier et la relance. Le faire dans un connecteur reviendrait
        à l'écrire autant de fois qu'il y a de cerveaux, et le premier oublié
        serait celui qu'on n'emploie qu'une fois par mois — donc celui dont on
        ne verrait jamais qu'il manque.

        Un en-tête qui lève ne coûte pas le tour : il aide, il n'autorise rien.
        """
        if self._entete is None:
            return texte
        try:
            ligne = self._entete() or ""
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("🕰 l'en-tête d'envoi a levé (%s) — le tour "
                                 "part sans elle", e)
            return texte
        if ligne:
            # LE JOURNAL LE DIT. Ce qui part au modèle sans que l'utilisateur
            # l'ait écrit doit se lire quelque part, sinon c'est une phrase
            # qu'on met dans sa bouche.
            self.journal.debug("🕰 en-tête d'envoi : %s", ligne)
        return ent.coller(texte, ligne)

    # ------------------------------------------------------------------
    # § 3.1 — deux fins distinctes
    # ------------------------------------------------------------------
    def _decouple_ici(self) -> bool:
        """La case est-elle cochée ? Ne lève jamais : une configuration
        illisible rend le comportement d'aujourd'hui, pas une panne de tour."""
        if self._decouple is None:
            return False
        try:
            return bool(self._decouple())
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔊 case du tour découplé illisible : %s", e)
            return False

    def _lecture_achevee(self, bouche: "Bouche", mien) -> None:
        """LA SECONDE FIN : la voix a fini de lire. Elle ne retient plus
        personne — le tour, lui, est rendu depuis longtemps.

        Appelé DEPUIS LE FIL DE LECTURE. Rien de bloquant, rien d'exclusif :
        on repose un drapeau et l'on écrit une ligne de mesure.
        """
        if self.lecture_en_cours is bouche:
            self.lecture_en_cours = None
        # LA LIGNE DE MESURE S'ÉCRIT ICI, et pas à la fin du tour. Le premier
        # son se date au LECTEUR, derrière la synthèse : découplé, le tour peut
        # très bien finir avant lui, et clore la ligne là-bas écrirait
        # `t_premier_son: null` sur un tour qui a parlé. `fini_de` vérifie
        # l'identité du tour — le tour suivant a pu s'ouvrir entre-temps, et sa
        # ligne à lui ne doit pas se refermer sur la fin de la lecture d'avant.
        rea.chrono().fini_de(mien)

    def interrompre_la_generation(self, motif: str) -> tuple[bool, str]:
        """JETER LA LECTURE N'INTERROMPT PAS L'AGENT — § 6.2 point 8.

        Trois choses restent séparées, chacune avec sa décision : ce que fait
        la voix, ce que devient le modèle, et ce qu'on lui dit de ce qui a été
        entendu. Celle-ci est la deuxième, et elle a deux gardes :

          • **le modèle a fini d'écrire** — il n'y a rien à interrompre.
            Appeler le connecteur ici enverrait un ordre d'arrêt dans une page
            qui n'attend plus rien, et chez Copilot cela se voit à l'écran ;
          • **un outil à effet est déjà parti** — celui-là finit. Une frappe de
            texte à moitié faite, un courriel à moitié envoyé, c'est pire que
            de laisser l'outil aller jusqu'au bout. L'enveloppe le DIT au
            modèle, pour qu'il ne le relance pas en croyant qu'il n'a pas eu
            lieu.

        Rend `(interrompu, ce qu'on en dit)`. Le second part au fil de la
        conversation : un geste sans effet doit s'annoncer comme tel, sinon on
        le refait.
        """
        if not self.generation_en_cours:
            return False, ("le modèle avait fini d'écrire — il n'y avait rien "
                           "à interrompre")
        if self.outil_a_effet:
            return False, (f"l'outil « {self.outil_a_effet} » est déjà parti "
                           f"— il va jusqu'au bout")
        try:
            self.connecteur.interrompre_tour()
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("⏹ le cerveau n'a pas pris l'interruption : "
                               "%s", e)
            return False, f"le cerveau n'a pas pris l'interruption ({e})"
        self.journal.info("⏹ génération interrompue — %s", motif)
        return True, "génération interrompue"

    # ------------------------------------------------------------------
    # § 9.3 — retenir, engager, jeter
    # ------------------------------------------------------------------
    def retenir(self) -> None:
        """Le PROCHAIN tour s'écrira muet, outils garés — § 4.2.

        Appelé avant `tour()`, depuis la fenêtre, quand un morceau part à la
        première pause. Le tour qui vole déjà n'est pas touché : on ne retient
        pas après coup une réponse qu'on est en train d'entendre.
        """
        self.retenue = True
        self._reponse_jetee = ""
        self._porte_engagement.clear()
        self.journal.info("🔭 réponse retenue — muette, outils garés")

    def engager(self) -> None:
        """Le silence a tenu `engagement_ms` : la réponse part vraiment.

        Deux gestes, et l'ordre compte : **les outils d'abord, la voix
        ensuite.** Un outil garé peut porter la phrase qui l'annonce (« je
        regarde le planning ») ; relâcher la voix la première ferait dire
        « je regarde » avant que quoi que ce soit regarde.

        Idempotent : la fenêtre engage à chaque battement où le seuil est
        franchi, et compter les appels serait un état de plus pour rien.
        """
        if not self.retenue:
            return
        self.retenue = False
        self._porte_engagement.set()
        bouche = self.bouche
        if bouche is not None:
            bouche.engager()

    def jeter_la_reponse(self, motif: str) -> tuple[bool, str]:
        """La parole a repris : cette réponse n'a plus d'objet — § 4.3.

        QUATRE GESTES, ET AUCUN N'EST FACULTATIF :

        ① on interrompt la génération — chaque jeton écrit après la reprise
           est payé pour rien, et c'est la décision 3 du briefing ;
        ② la bouche jette ce qu'elle tenait : rien n'a été prononcé ;
        ③ les appels garés sont libérés EN REFUS. C'est celui qu'on oublie, et
           il coûte cher : un gestionnaire d'outil abandonné bloque la session
           du SDK, et le cerveau ne répond plus du tout ;
        ④ la porte de l'engagement se rouvre, sans quoi le tour SUIVANT — qui
           n'a rien à retenir — attendrait un engagement qui ne viendra pas.

        Rend `(interrompu, motif)` : l'interruption, elle, peut légitimement
        échouer — un outil à effet déjà parti va jusqu'au bout (§ 9.3), et
        l'appelant doit pouvoir le dire au modèle dans la suite.
        """
        self._reponse_jetee = str(motif or "reprise de parole")
        ok, dit = self.interrompre_la_generation(self._reponse_jetee)
        bouche = self.bouche
        if bouche is not None:
            try:
                bouche.jeter(self._reponse_jetee)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🔊 la bouche n'a pas pu être vidée : "
                                     "%s", e)
        # LE DRAPEAU TOMBE AVANT DE RELÂCHER, et dans cet ordre : un appel qui
        # se réveille doit trouver « jetée », sinon il s'exécute.
        self.retenue = False
        self._porte_engagement.set()
        return ok, dit

    def _attendre_l_engagement(self, nom: str) -> str:
        """Garer un appel jusqu'à l'engagement. Rend un MOTIF DE REFUS, ou `""`.

        **Aucun outil ne s'exécute avant l'engagement, lecture comprise.** Le
        briefing le dit en capitales et donne la raison : pour ne rien avoir à
        défaire. Une lecture de fichier qu'on annule se raconte ; un courriel
        parti, non.

        Pourquoi attendre ici plutôt que garer dans la porte : la porte gare
        une question posée à l'HUMAIN, et son garage se vide quand l'humain
        répond. Ici personne n'a rien à répondre — c'est une durée de silence
        qu'on attend, et elle n'a pas d'interlocuteur. Un second garage dans la
        porte aurait deux maîtres et une seule file.

        L'attente est BORNÉE : si la fenêtre tombe entre-temps, l'appel doit
        refuser plutôt que tenir le flux du modèle pour toujours.
        """
        # LE JET SE LIT EN PREMIER, et c'est une correction qu'un critère a
        # imposée. Un appel déjà posté par le connecteur arrive APRÈS la
        # reprise de parole : `retenue` est alors retombé, le garage le
        # laissait passer, et l'outil s'exécutait pour une réponse que
        # personne n'entendra jamais. Ce n'est pas un cas rare — c'est le cas
        # NORMAL, puisque `interrupt()` n'est pas instantané (§ 8.1).
        if self._reponse_jetee:
            return (f"réponse interrompue : {self._reponse_jetee}. L'appel "
                    f"n'a pas été exécuté.")
        if not self.retenue:
            return ""
        self.journal.info("🔭 « %s » est garé — la réponse n'est pas encore "
                          "engagée", nom)
        if not self._porte_engagement.wait(timeout=ATTENTE_ENGAGEMENT_S):
            return ("la réponse n'a jamais été engagée — l'appel n'a pas été "
                    "exécuté")
        if self._reponse_jetee:
            return (f"réponse interrompue : {self._reponse_jetee}. L'appel "
                    f"n'a pas été exécuté.")
        return ""

    def tour(self, texte: str, pieces: Sequence[ct.Piece] = ()) -> Resume:
        """Un tour complet, relances comprises. Ne lève jamais.

        `pieces` a DÉJÀ traversé le sas : le connecteur ne reçoit jamais une
        pièce non filtrée (§ 7.1).
        """
        r = Resume()
        if self.interruption is not None:
            # **Le seul endroit où le drapeau se baisse** (§ 4.2). Un arrêt de
            # session ne se relève pas, et le tour ne s'ouvre pas.
            if self.interruption.ouvrir_tour() < 0:
                r.motif_arret = self.interruption.leve()
                # RIEN N'EST PARTI : la mesure de parole est jetée plutôt que
                # léguée au tour suivant, qui afficherait sinon la latence de
                # deux phrases.
                rea.chrono().abandon()
                return r

        # LE JET NE SURVIT PAS AU TOUR QU'IL VISAIT. Sans cette ligne, le
        # tour SUIVANT — qui n'a rien à voir — verrait tous ses outils refusés
        # au motif d'une reprise de parole vieille d'une minute.
        self._reponse_jetee = ""
        tour = ct.Tour(texte=self._avec_entete(texte), pieces=list(pieces),
                       consigne_systeme=self.consigne_systeme)
        if self.trace is not None:
            self.trace.tour(tour, cerveau=getattr(self.connecteur, "ID", ""))
        vus: dict[str, int] = {}
        # LA BOUCHE VIT LE TOUR ENTIER, relances comprises. Elle n'est pas
        # rouverte à chaque flux : ce qui a déjà été prononcé avant un appel
        # d'outil ne doit pas repartir quand le modèle reprend son fil.
        bouche = Bouche(self._dire, retenue=self.retenue,
                        journal=self.journal)
        # ET ELLE SE VOIT DU DEHORS le temps du tour : c'est par elle que la
        # fenêtre fait prononcer une question vocale pendant qu'un outil
        # attend son autorisation — voir `Bouche.verser(redire=True)`.
        self.bouche = bouche
        self._etape(REFLECHIT, "il réfléchit",
                    (texte or "").strip()[:120])
        # L'INSTANT DE L'ENVOI — § 6 du briefing de l'envoi spéculatif. Posé
        # avant l'appel et non après : ce qui nous intéresse est le temps que
        # MET le connecteur, et l'englober dans l'envoi le rendrait invisible.
        # Observation pure ; elle ne conditionne rien.
        # `anticipe` SE DÉDUIT DE LA RETENUE, et il n'y a pas de paramètre de
        # plus : un tour retenu est, par construction, un morceau d'un tour
        # parlé qui dure encore. C'est exactement la condition sous laquelle la
        # ligne de mesure ne doit PAS être versée — sans quoi une phrase dite
        # en cinq morceaux produirait cinq mesures, toutes fausses.
        rea.chrono().envoi(anticipe=self.retenue)
        try:
            flux = self.connecteur.envoyer(tour)
        except Exception as e:                                # noqa: BLE001
            r.motif_arret = f"le connecteur a levé : {e}"
            self.journal.warning("🔌 %s", r.motif_arret)
            # CETTE SORTIE-LÀ EST EN DEHORS DU `finally` plus bas, et c'est
            # elle qu'on oublie : un tour qui tombe à l'envoi laisserait sa
            # mesure en vol, et le tour suivant la verserait à sa place.
            rea.chrono().fini()
            return r

        # LA GÉNÉRATION COMMENCE ICI — le marqueur du § 6.2 point 8, et il est
        # posé à l'ENTRÉE DU `try` qui le repose, jamais avant.
        #
        # Je l'avais posé dès l'entrée de `tour()`. Deux sorties précèdent ce
        # bloc-ci — l'arrêt de session et le connecteur qui lève à l'envoi — et
        # aucune des deux ne passe par un `finally` : le drapeau serait resté
        # levé pour le reste de la séance, et l'échelle aurait interrompu une
        # génération qui n'a jamais commencé. Ni l'une ni l'autre de ces deux
        # sorties n'a rien envoyé : rien ne génère, et le drapeau dit vrai.
        self.generation_en_cours = True
        try:
            vides = 0
            for relance in range(self.tours_max):
                r.relances = relance
                # Les paroles sont déjà parties à la synthèse, une à une, au
                # fil de leur arrivée — voir `_lire`.
                codes: list[str] = []
                dites, appels, motif = self._lire(flux, bouche, codes)
                # LE FLUX EST FINI : ce qu'il a dit en dernier peut se dire
                # maintenant, pas après l'outil qui suit — voir
                # `Bouche.relacher`.
                bouche.relacher()
                if motif:
                    r.motif_arret = motif
                r.code_arret = codes[0] if codes else ""

                # ---- UN FLUX VIDE EST UNE ERREUR, PAS UN SUCCÈS SILENCIEUX
                #
                # Rien de prononcé, aucun appel : le modèle n'a rien produit.
                # C'était rendu comme un tour ordinaire — l'application
                # paraissait avoir répondu, l'utilisateur attendait une voix
                # qui ne venait pas, et l'on cherchait la panne dans la
                # synthèse. Des jours.
                #
                # On REJOUE, une fois, et seulement si le connecteur dit que
                # c'est sans danger : rejouer chez Copilot retaperait le
                # message et poserait deux fois la même question. Le
                # connecteur, lui, sait si le sien est parti.
                if (r.code_arret == ct.CODE_VIDE and not appels and not dites
                        and vides < self.VIDES_MAX
                        and self._rejouable_a_vide()):
                    # ON EFFACE CE QUE LE FLUX VIDE AVAIT LAISSÉ. Sans cela, un
                    # tour finalement abouti garde le motif du vide, et
                    # `Resume.interrompu` le déclare interrompu alors qu'il
                    # vient de répondre — l'interface annoncerait un arrêt sur
                    # un tour réussi.
                    r.motif_arret, r.code_arret = "", ""
                    vides = r.vides = vides + 1
                    self.journal.warning(
                        "🧠 flux VIDE — on rejoue (%d/%d) : le modèle n'a rien "
                        "produit, ce n'est pas une réponse",
                        vides, self.VIDES_MAX)
                    try:
                        flux = self.connecteur.envoyer(tour)
                    except Exception as e:                    # noqa: BLE001
                        r.motif_arret = f"le connecteur a levé : {e}"
                        return r
                    continue

                if not appels:
                    self._etape(FINI, "il a répondu",
                                (r.texte or "").strip()[:120], relance=relance)
                    return r

                resultats = []
                for appel in appels:
                    r.appels += 1
                    # L'APPEL EST JOURNALISÉ AVANT D'ÊTRE EXÉCUTÉ, et son
                    # résultat après : ce sont deux faits, et l'ordre entre eux
                    # est ce qui permet de dire, après coup, qu'un outil a été
                    # lancé même quand rien n'en est revenu.
                    if self.trace is not None:
                        self.trace.appel(appel)
                    etat, verbe = self._verbe(appel.nom)
                    self._etape(etat, f"il {verbe} — {appel.nom}",
                                _apercu_appel(appel), relance=relance)
                    res = self._un_appel(appel, vus, r)
                    if self.trace is not None:
                        self.trace.resultat(appel.id, res)
                    if not res.ok:
                        r.refuses += 1
                        # ON GARDE LE MOTIF TEL QUEL. C'est déjà celui qu'on
                        # rend au modèle (Règle 3) : le montrer aussi à
                        # l'utilisateur ne coûte rien et lui dit ce que le
                        # modèle, lui, sait déjà.
                        #
                        # ET ON LE LIT DANS LE BON CHAMP. On lisait `texte`,
                        # que `Resultat.refus()` laisse VIDE par construction —
                        # la raison va dans `motif`. Tout refus s'affichait donc
                        # « sans motif », sans exception, depuis toujours ;
                        # l'utilisateur voyait un mur, pendant que le modèle,
                        # lui, recevait l'explication et la reformulait à
                        # l'écran. Relevé en séance sur le presse-papier :
                        # l'autorisation était accordée, l'interrupteur ✍ du
                        # poste refusait derrière, et rien ne le disait — sinon
                        # Copilot, de seconde main.
                        r.motifs_refus.append(
                            f"{appel.nom} : {(res.motif or '').strip()
                                             or (res.texte or '').strip()
                                             or 'sans motif'}")
                    resultats.append((appel.id, res))

                self.journal.info("🔧 salve de %d appel(s), %d refusé(s)",
                                  len(appels), r.refuses)
                # ON REPASSE PAR « il réfléchit » AVANT LA RELANCE. Sans cette
                # ligne, l'écran reste figé sur le dernier outil pendant que le
                # modèle rédige la suite — c'est-à-dire pendant le plus long
                # des deux temps, et celui qu'on cherchait justement à voir.
                self._etape(REFLECHIT, "il réfléchit à la suite",
                            f"{len(appels)} outil(s) rendus", relance=relance)
                try:
                    flux = self.connecteur.repondre_outils(resultats)
                except Exception as e:                        # noqa: BLE001
                    r.motif_arret = f"le connecteur a levé en répondant : {e}"
                    self.journal.warning("🔌 %s", r.motif_arret)
                    return r

            r.motif_arret = (f"la boucle n'a pas convergé en {self.tours_max} "
                             "relances")
            self.journal.warning("🔧 %s", r.motif_arret)
            return r
        finally:
            # LA GÉNÉRATION EST FINIE, et c'est ici qu'elle l'est — avant
            # même la question de la lecture. Un outil encore annoncé à cet
            # instant serait un outil dont le `finally` de `_un_appel` n'est
            # jamais passé : on le repose aussi, par sûreté.
            self.generation_en_cours = False
            self.outil_a_effet = ""
            # ---- LA PREMIÈRE FIN : le modèle a fini d'écrire -------------
            #
            # DEUX FINS DISTINCTES, et la case dit laquelle libère le tour.
            #
            # DÉCOCHÉE — on ne rend pas la main avant d'avoir fini de parler,
            # quel que soit le chemin de sortie (réponse, arrêt, panne du
            # connecteur). Le tour n'est pas terminé tant qu'il se dit encore,
            # et l'appelant rouvrirait le micro sur une phrase en cours. C'est
            # le comportement d'aujourd'hui, à la ligne près.
            #
            # COCHÉE — le tour se termine ICI, avec la génération, et la
            # lecture lui survit : elle appartient à la lecture, plus au tour.
            # Ce qui attendait derrière part pendant que la voix lit encore,
            # et la lecture, elle, va jusqu'au bout sans être abrégée.
            decouple = self._decouple_ici()
            if decouple:
                # LE TOUR DE MESURE EN VOL, saisi AVANT de rendre la main :
                # c'est celui-là que la fin de lecture devra clore, et non
                # « celui qui sera en vol à ce moment-là » — ce sera peut-être
                # déjà le suivant.
                mien = rea.chrono().en_vol()
                # DÉSIGNABLE D'ABORD, CLOSE ENSUITE. L'ordre compte : la
                # lecture peut s'achever pendant `clore()`, et le rappel qui
                # repose le drapeau doit trouver le drapeau posé.
                self.lecture_en_cours = bouche
                bouche.sur_fin_de_lecture(
                    lambda b=bouche, t=mien: self._lecture_achevee(b, t))
                bouche.clore()
            else:
                bouche.fermer()
            self.bouche = None
            # LE RÉSUMÉ PORTE TOUT CE QUI A ÉTÉ DIT, y compris ce qui a précédé
            # un appel d'outil. Il ne portait que la dernière salve, parce que
            # seule celle-là se prononçait.
            r.texte = "\n".join(bouche.dit)
            # ET CE QUE LA RÉPONSE DIT AVOIR PRODUIT. `livrables()` était
            # déclaré au contrat et lu par personne : un document généré par
            # Copilot restait dans son OneDrive sans qu'une ligne du fil le
            # dise. Ne lève jamais — un relevé qui tombe en panne à la fin d'un
            # tour réussi ferait passer le tour pour raté.
            try:
                r.livrables = list(self.connecteur.livrables(r) or [])
            except Exception as e:                            # noqa: BLE001
                self.journal.debug("🔗 relevé des livrables impossible : %s", e)
                r.livrables = []
            # LE TOUR EST FINI : sa ligne de mesure part au journal, ici et par
            # TOUTES les sorties — réponse, arrêt, panne. C'est après
            # `bouche.fermer()`, donc après le dernier mot prononcé : le tour
            # n'est pas terminé tant qu'il se dit encore.
            #
            # DÉCOUPLÉ, elle part de l'autre fin — voir `_lecture_achevee`.
            if not decouple:
                rea.chrono().fini()

    def _lire(self, flux: Iterator, bouche: Optional["Bouche"] = None,
              codes: Optional[list] = None
              ) -> tuple[list[str], list[ct.AppelOutil], str]:
        """Consomme un flux d'événements. Rend (paroles, appels, motif d'arrêt).

        `codes` reçoit le CODE de la fin, quand l'appelant en veut un. Il est
        séparé du motif parce que ce sont deux choses : le motif se lit, le
        code se décide dessus. Router sur le motif reviendrait à chercher des
        mots dans une phrase — et la phrase s'améliore un jour.

        Un connecteur qui lève au milieu de son flux n'emporte pas le tour :
        ce qu'il avait déjà rendu est gardé, et le motif remonte.

        **CHAQUE PAROLE PART À LA SYNTHÈSE ICI**, au moment où elle arrive, et
        non au retour de cette fonction. C'est toute la différence entre une
        réponse qui commence à se dire pendant que le modèle l'écrit et une
        réponse qui attend d'être complète — et complète, chez Copilot, peut
        vouloir dire une minute.
        """
        paroles: list[str] = []
        appels: list[ct.AppelOutil] = []
        try:
            for ev in flux:
                # LE PREMIER JETON DU TOUR — § 6 du briefing de l'envoi
                # spéculatif. N'importe quel événement compte, pas seulement
                # une parole : ce qu'on date est « le modèle a commencé à
                # répondre », et un appel d'outil en premier le prouve autant
                # qu'une phrase. Le chronomètre ne retient que le premier.
                rea.chrono().premier_token()
                if isinstance(ev, ct.Parole):
                    paroles.append(ev.texte)
                    if bouche is not None:
                        bouche.verser(ev.texte)
                elif isinstance(ev, ct.AppelOutil):
                    appels.append(ev)
                elif isinstance(ev, ct.Fin):
                    if codes is not None and ev.code:
                        codes.append(ev.code)
                    if ev.motif:
                        return paroles, appels, ev.motif
                    break
                else:
                    self.journal.warning("🔌 événement inconnu : %r", ev)
                motif = self._coupe()
                if motif:
                    return paroles, appels, motif
        except Exception as e:                                # noqa: BLE001
            return paroles, appels, f"le flux du connecteur a levé : {e}"
        return paroles, appels, ""

    # ------------------------------------------------------------------
    # Un appel
    # ------------------------------------------------------------------
    def _un_appel(self, appel: ct.AppelOutil, vus: dict, r: Resume
                  ) -> ct.Resultat:
        """Autoriser, exécuter, filtrer, rendre. **Rend TOUJOURS un Resultat.**"""
        coupe = self._coupe()
        if coupe:
            # On ne s'arrête pas en silence : le modèle doit savoir que le
            # reste de sa salve n'a PAS eu lieu, sinon il enchaînera en
            # supposant que si.
            return ct.Resultat.refus(f"coupé : {coupe}")

        # LE GARAGE DE L'ENGAGEMENT — avant le piétinement, avant le
        # catalogue, avant la porte, avant tout. C'est la seule place qui
        # tienne la promesse « aucun outil ne s'exécute avant l'engagement » :
        # plus bas, on aurait déjà posé une question à l'humain pour un appel
        # qu'une reprise de parole va refuser dans la seconde.
        garage = self._attendre_l_engagement(appel.nom)
        if garage:
            return ct.Resultat.refus(garage)

        signature = f"{appel.nom}|{sorted((appel.arguments or {}).items())!r}"
        vus[signature] = vus.get(signature, 0) + 1
        if vus[signature] > self.pietinement:
            return ct.Resultat.refus(
                f"tu as déjà demandé « {appel.nom} » avec les mêmes arguments "
                f"{vus[signature] - 1} fois — le résultat ne changera pas. "
                "Essaie autre chose, ou dis-moi ce qui te bloque.")

        outil = self._outil(appel.nom)
        if outil is None:
            return ct.Resultat.refus(
                f"« {appel.nom} » n'est pas un outil dont tu disposes")
        ident = outil.get("source") or ""
        module = self.registre.module(ident) if ident else None

        exigence = self._evaluer(module, appel, ident)
        if exigence is not None and exigence.refus:
            # Le module refuse LUI-MÊME, et son motif part au LLM (Règle 3).
            return ct.Resultat.refus(exigence.refus)

        decision = self.porte.autoriser(
            outil, appel.arguments, exigence=exigence,
            espace="mcp", ident=ident,
            droits_declares=tuple(outil.get("droits") or ()))
        if not decision.accordee:
            return decision.resultat_refus()
        # LE SUIVI PORTE L'AUTORISATION DE L'ACTION. Dit tel quel : « dans le
        # suivi d'exécution des actions en cours, tu dois avoir un suivi
        # d'autorisation déjà placé sur cette action ; si c'est oui, pas de
        # demande d'arbitrage, l'action a déjà son autorisation ». La décision
        # est attachée à l'appel pour toute sa durée — voir `porter_accord` et
        # `_filtrer(accord=…)` — et la ligne de l'action le montre, pour que
        # « pourquoi ne m'a-t-on rien demandé ? » ait sa réponse à l'écran.
        etat, verbe = self._verbe(appel.nom)
        self._etape(etat, f"il {verbe} — {appel.nom}",
                    _dit_autorisation(decision))

        if module is None:
            return ct.Resultat.refus(
                f"le module « {ident} » n'est plus actif")
        # LA DÉCISION VOYAGE AUSSI VERS L'HÔTE, LE TEMPS DE L'APPEL. Ce que
        # le module fait remonter PENDANT l'appel — une capture d'écran chez
        # `Hote.capturer_ecran` — traverse le sas avant même que le résultat
        # revienne ici, et cette traversée reposait la question que la porte
        # venait de régler. Voir `Vue.porter_accord`.
        porter = getattr(getattr(module, "hote", None), "porter_accord", None)
        contexte = (porter(decision.caviarder) if callable(porter)
                    else contextlib.nullcontext())
        # L'OUTIL À EFFET S'ANNONCE AVANT DE PARTIR, et se repose par un
        # `finally` — § 6.2 point 8. Le poser sans le reposer par le chemin
        # d'exception laisserait l'échelle croire qu'une frappe de texte est
        # encore en vol pour le reste de la séance : elle n'interromprait plus
        # jamais la génération, et l'enveloppe annoncerait au modèle un outil
        # qui a échoué il y a dix minutes.
        if ct.a_effet(outil.get("risque")):
            self.outil_a_effet = appel.nom
        try:
            with contexte:
                res = module.appeler(appel.nom.split(SEPARATEUR, 1)[-1],
                                     dict(appel.arguments or {}))
        except Exception as e:                                # noqa: BLE001
            # Un mod qui lève tombe SEUL, et l'appel répond quand même.
            self.journal.warning("🧩 %s a levé sur « %s » : %s", ident,
                                 appel.nom, e)
            return ct.Resultat.refus(f"« {appel.nom} » a échoué : {e}")
        finally:
            self.outil_a_effet = ""
        if not isinstance(res, ct.Resultat):
            return ct.Resultat.refus(
                f"« {appel.nom} » n'a pas rendu un Resultat")

        # LA DÉCISION VOYAGE AVEC LE RÉSULTAT — § une seule question.
        #
        # `decision.caviarder` est ce que l'utilisateur a répondu À LA PORTE,
        # dans la même fenêtre que l'autorisation : `False` = « le retour part
        # tel quel », `True` = « masqué », `None` = personne n'a tranché, le
        # sas demandera comme avant. Sans ce passage, la réponse serait perdue
        # entre les deux moitiés d'une décision unique, et la seconde fenêtre
        # reviendrait — celle-là même qu'on vient de supprimer.
        return self._filtrer(res, ident, r,
                             droits=tuple(outil.get("droits") or ()),
                             accord=decision.caviarder)

    def _evaluer(self, module, appel: ct.AppelOutil,
                 ident: str) -> Optional[ct.Exigence]:
        if module is None or not hasattr(module, "evaluer"):
            return None
        try:
            return module.evaluer(appel.nom.split(SEPARATEUR, 1)[-1],
                                  dict(appel.arguments or {}))
        except Exception as e:                                # noqa: BLE001
            # Un `evaluer()` qui lève ne DESSERRE rien : on continue sans son
            # avis, et la porte applique le réglage seul.
            self.journal.warning("🧩 %s : evaluer() a levé (%s)", ident, e)
            return None

    def _filtrer(self, res: ct.Resultat, ident: str, r: Resume,
                 droits: tuple = (),
                 accord: Optional[bool] = None) -> ct.Resultat:
        """Le sas, puis l'AMENDEMENT du texte. § 8.2, règles 2 et 3.

        `accord` est la réponse déjà donnée à la porte sur le RETOUR de cet
        appel. Elle vaut pour toutes les pièces du résultat : c'est un seul
        appel, une seule décision — l'utilisateur a répondu sur ce que l'outil
        allait faire remonter, pas sur chacun des morceaux qu'il en tirerait.
        """
        retenues, rejetees = [], []
        pieces = list(res.pieces or [])
        # TOUTES LES PIÈCES D'UN RÉSULTAT, UNE QUESTION — voir
        # `Sas.traverser_ensemble` : trois écrans ne font pas trois fenêtres.
        verdicts = self.sas.traverser_ensemble(pieces, espace="mcp",
                                               ident=ident, accord=accord,
                                               droits=droits)
        for piece, verdict in zip(pieces, verdicts):
            if verdict.retenue:
                retenues.append(verdict.piece)
                r.pieces_retenues += 1
            else:
                rejetees.append((piece, verdict))
                r.pieces_rejetees += 1

        texte = self._filtrer_le_texte(res.texte or "", ident, droits)
        if rejetees:
            # Le mod a rendu son compte rendu AVANT que le corps ne décide.
            # Sans cet amendement, il aurait écrit « capture jointe » et le
            # modèle raisonnerait sur une image qu'il n'a pas reçue.
            details = "; ".join(
                f"« {p.nom or p.genre} » : {v.motif or 'non transmis'}"
                for p, v in rejetees)
            texte = (texte + "\n" if texte else "") + (
                f"[{len(rejetees)} pièce(s) NON transmise(s) — ne raisonne pas "
                f"sur leur contenu : {details}]")

        for prod in res.productions or []:
            self._atterrir(prod, ident, r)

        return ct.Resultat(ok=res.ok, texte=texte, pieces=retenues,
                           productions=[], motif=res.motif)

    def _filtrer_le_texte(self, texte: str, ident: str, droits: tuple) -> str:
        """Le COMPTE RENDU d'un outil coché passe aussi par le sas — § 5.3.

        **Le trou que ceci ferme.** Seules les `pieces` traversaient : le
        `texte` d'un résultat partait au modèle tel quel. La règle tacite est
        « donnée en pièce, compte rendu en texte », et les mods du poste la
        respectent — mais RIEN ne l'imposait. Un mod qui rendrait la sortie
        d'une commande dans son texte l'aurait envoyée brute, et aucun réglage
        de confidentialité n'y pouvait quoi que ce soit.

        **Seulement pour les outils explicitement cochés**, et c'est délibéré :
        filtrer tous les comptes rendus ouvrirait le feutre sur « écran joint »
        à chaque appel, et l'on décocherait tout au bout d'une journée. Une
        protection qu'on désactive ne protège pas.
        """
        if not texte or not droits:
            return texte
        if not any(self._outil_coche(ident, d) for d in droits):
            return texte
        piece = ct.Piece(genre=ct.TEXTE, nom="compte rendu", texte=texte,
                         origine="outil")
        verdict = self.sas.traverser(piece, espace="mcp", ident=ident,
                                     droits=droits)
        if verdict.retenue:
            return verdict.piece.texte or ""
        # REJETÉ : on ne rend pas le texte d'origine — ce serait annuler la
        # décision — et l'on ne rend pas le vide non plus, qui laisserait le
        # modèle croire que l'outil n'a rien dit (invariant 4).
        return f"[compte rendu non transmis — {verdict.pour_le_modele()}]"

    def _outil_coche(self, ident: str, droit: str) -> bool:
        try:
            return bool(self.sas.cfg.confidentialiser_outil("mcp", ident,
                                                            droit))
        except Exception:                                     # noqa: BLE001
            return False

    def _atterrir(self, prod: ct.Production, ident: str, r: Resume) -> None:
        """Ce qu'un mod veut faire ATTERRIR passe par la politique du § 10.

        Un mod n'écrit pas lui-même : sinon `core.fichiers_entrants` ne se
        déclencherait jamais pour lui, et le réglage serait imaginaire.
        """
        if self._deposer is None:
            r.productions.append((prod, ""))
            return
        try:
            r.productions.append((prod, self._deposer(prod, ident)))
        except Exception as e:                                # noqa: BLE001
            self.journal.warning("📥 %s : dépôt impossible (%s)", ident, e)
            r.productions.append((prod, ""))

    # ------------------------------------------------------------------
    def _outil(self, nom: str) -> Optional[dict]:
        for o in self.registre.outils():
            if o.get("nom") == nom:
                return o
        return None

    def _coupe(self) -> str:
        if self.interruption is None:
            return ""
        try:
            return self.interruption.leve()
        except Exception:                                     # noqa: BLE001
            return ""

def _dit_autorisation(decision) -> str:
    """Ce que le suivi écrit sur la ligne d'une action autorisée.

    Deux faits, et les deux se lisent : PAR QUI l'appel passe (toi, ton
    réglage, un régime, un « toujours ») et CE QU'IL ADVIENDRA de son retour —
    tel quel, masqué, ou à arbitrer au sas quand personne n'a tranché.
    """
    par = (decision.motif or "").strip() or (
        "accordé par toi" if decision.demandee else "accordé par ton réglage")
    if decision.caviarder is True:
        retour = "retour masqué"
    elif decision.caviarder is False:
        retour = "retour tel quel, sans autre question"
    else:
        retour = "retour à arbitrer au sas"
    return f"autorisé — {par} · {retour}"


__all__ = ["Bouche", "Orchestrateur", "Resume", "PIETINEMENT", "TOURS_MAX"]
