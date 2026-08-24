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

import logging
import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Optional, Sequence

from core import contrats as ct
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
                 journal: Optional[logging.Logger] = None):
        self._dire = dire
        self.journal = journal or logger
        self._file: queue.Queue = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        # CE QUI EST DÉJÀ PARTI À LA SYNTHÈSE. Le tour se poursuit après un
        # appel d'outil et le modèle reprend souvent son fil : sans cette
        # mémoire, la même phrase repartirait à chaque relance.
        self._dit: list[str] = []

    @property
    def dit(self) -> list[str]:
        return list(self._dit)

    def verser(self, texte: str) -> bool:
        """Une phrase de plus. Rend `False` si elle avait déjà été dite."""
        texte = (texte or "").strip()
        if not texte:
            return False
        if texte in self._dit:
            self.journal.info("🔊 déjà prononcé, on ne le redit pas : %s",
                              texte[:60])
            return False
        self._dit.append(texte)
        if self._dire is None:
            return True                # rien à quoi parler : on note, on passe
        if self._fil is None:
            self._fil = threading.Thread(target=self._parler, daemon=True)
            self._fil.start()
        # LA FILE N'EST PAS BORNÉE, et c'est voulu : ce qui borne l'avance,
        # c'est la profondeur du pipeline de synthèse, pas ce tuyau-ci. Le
        # borner ici bloquerait la lecture du flux du modèle — donc la
        # détection des appels d'outils — derrière la lenteur de la voix.
        self._file.put(texte)
        return True

    # Ce qu'on accorde à la lecture pour finir, une fois le tour clos. Long,
    # parce qu'une réponse peut faire plusieurs minutes à dire — mais BORNÉ,
    # parce qu'une attente sans borne ici gèle l'application entière.
    PATIENCE_S = 300.0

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

    # -- l'intérieur --------------------------------------------------------
    def _parler(self) -> None:
        try:
            self._dire(self._couler())
        except Exception as e:                                # noqa: BLE001
            # Ne pas savoir DIRE une réponse ne doit pas la faire perdre : elle
            # est déjà dans le résumé, et le fil l'affichera.
            self.journal.warning("🔊 la réponse n'a pas pu être prononcée : %s",
                                 e)

    def _couler(self) -> Iterator[str]:
        while True:
            texte = self._file.get()
            if texte is None:
                return
            yield texte

# Le nombre de fois qu'un modèle peut redemander LE MÊME appel avant qu'on le
# lui dise. Trois : deux essais peuvent tenir à un argument mal formé qu'il
# corrige ; le troisième est un piétinement.
PIETINEMENT = 3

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
        self.trace = trace
        self.tours_max = max(1, int(tours_max))
        self.pietinement = max(1, int(pietinement))
        self.journal = journal or logger
        self.canal_ouvert = False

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

    def _desarmer(self, motif: str) -> tuple[bool, str]:
        self.canal_ouvert = False
        self.journal.warning("🔌 canal d'outils DÉSARMÉ — %s", motif)
        return False, motif

    # ------------------------------------------------------------------
    # La boucle
    # ------------------------------------------------------------------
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
                return r

        tour = ct.Tour(texte=texte, pieces=list(pieces),
                       consigne_systeme=self.consigne_systeme)
        if self.trace is not None:
            self.trace.tour(tour, cerveau=getattr(self.connecteur, "ID", ""))
        vus: dict[str, int] = {}
        # LA BOUCHE VIT LE TOUR ENTIER, relances comprises. Elle n'est pas
        # rouverte à chaque flux : ce qui a déjà été prononcé avant un appel
        # d'outil ne doit pas repartir quand le modèle reprend son fil.
        bouche = Bouche(self._dire, journal=self.journal)
        try:
            flux = self.connecteur.envoyer(tour)
        except Exception as e:                                # noqa: BLE001
            r.motif_arret = f"le connecteur a levé : {e}"
            self.journal.warning("🔌 %s", r.motif_arret)
            return r

        try:
            vides = 0
            for relance in range(self.tours_max):
                r.relances = relance
                # Les paroles sont déjà parties à la synthèse, une à une, au
                # fil de leur arrivée — voir `_lire`.
                codes: list[str] = []
                dites, appels, motif = self._lire(flux, bouche, codes)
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
            # ON NE REND PAS LA MAIN AVANT D'AVOIR FINI DE PARLER, quel que
            # soit le chemin de sortie — réponse, arrêt, panne du connecteur.
            # Le tour n'est pas terminé tant qu'il se dit encore, et l'appelant
            # rouvrirait le micro sur une phrase en cours.
            bouche.fermer()
            # LE RÉSUMÉ PORTE TOUT CE QUI A ÉTÉ DIT, y compris ce qui a précédé
            # un appel d'outil. Il ne portait que la dernière salve, parce que
            # seule celle-là se prononçait.
            r.texte = "\n".join(bouche.dit)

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

        if module is None:
            return ct.Resultat.refus(
                f"le module « {ident} » n'est plus actif")
        try:
            res = module.appeler(appel.nom.split(SEPARATEUR, 1)[-1],
                                 dict(appel.arguments or {}))
        except Exception as e:                                # noqa: BLE001
            # Un mod qui lève tombe SEUL, et l'appel répond quand même.
            self.journal.warning("🧩 %s a levé sur « %s » : %s", ident,
                                 appel.nom, e)
            return ct.Resultat.refus(f"« {appel.nom} » a échoué : {e}")
        if not isinstance(res, ct.Resultat):
            return ct.Resultat.refus(
                f"« {appel.nom} » n'a pas rendu un Resultat")

        return self._filtrer(res, ident, r,
                             droits=tuple(outil.get("droits") or ()))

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
                 droits: tuple = ()) -> ct.Resultat:
        """Le sas, puis l'AMENDEMENT du texte. § 8.2, règles 2 et 3."""
        retenues, rejetees = [], []
        for piece in res.pieces or []:
            verdict = self.sas.traverser(piece, espace="mcp", ident=ident,
                                         droits=droits)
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

__all__ = ["Bouche", "Orchestrateur", "Resume", "PIETINEMENT", "TOURS_MAX"]
