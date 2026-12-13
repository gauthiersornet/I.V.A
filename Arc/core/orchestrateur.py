#!/usr/bin/env python3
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

  • **La sourdine de chaîne.** Les paroles intermédiaires d'un enchaînement
    d'outils — « je regarde », « un instant » — se journalisent mais ne se
    prononcent pas. C'est la réponse qui CLÔT la chaîne qu'on lit, et elle
    arrive plus tard, produite après le dernier résultat. L'oublier donne un
    agent qui commente son travail et se tait sur sa conclusion.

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
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Optional, Sequence

from core import contrats as ct
from core.registre import SEPARATEUR

logger = logging.getLogger("core.orchestrateur")

# Le nombre de fois qu'un modèle peut redemander LE MÊME appel avant qu'on le
# lui dise. Trois : deux essais peuvent tenir à un argument mal formé qu'il
# corrige ; le troisième est un piétinement.
PIETINEMENT = 3

# Le nombre de relances de la boucle. Ce n'est pas une limite de travail mais
# un garde-fou : au-delà, quelque chose ne converge pas, et laisser tourner
# coûte des jetons sans rien produire.
TOURS_MAX = 12


@dataclass
class Resume:
    """Ce qu'un tour a produit. De quoi journaliser sans relire la boucle."""
    texte: str = ""
    relances: int = 0
    appels: int = 0
    refuses: int = 0
    pieces_retenues: int = 0
    pieces_rejetees: int = 0
    productions: list = field(default_factory=list)
    motif_arret: str = ""

    @property
    def interrompu(self) -> bool:
        return bool(self.motif_arret)


class Orchestrateur:
    """La boucle. Elle ne sait rien du LLM ni des outils : elle arbitre.

    Tout lui est INJECTÉ — le connecteur, le registre, la porte, le sas, le
    drapeau d'interruption, la façon de parler. C'est ce qui permet de
    l'éprouver sur un connecteur factice, comme le § 17 l'exige à l'étape 4.
    """

    def __init__(self, connecteur, registre, porte, sas, *,
                 interruption=None,
                 dire: Optional[Callable[[str], None]] = None,
                 deposer: Optional[Callable[[ct.Production, str], Any]] = None,
                 consigne_systeme: str = "",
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
        vus: dict[str, int] = {}
        try:
            flux = self.connecteur.envoyer(tour)
        except Exception as e:                                # noqa: BLE001
            r.motif_arret = f"le connecteur a levé : {e}"
            self.journal.warning("🔌 %s", r.motif_arret)
            return r

        for relance in range(self.tours_max):
            r.relances = relance
            paroles, appels, motif = self._lire(flux)
            if motif:
                r.motif_arret = motif

            if not appels:
                # La chaîne se clôt : CETTE parole-là se prononce. La sourdine
                # ne vaut que pour les paroles intermédiaires.
                r.texte = "\n".join(p for p in paroles if p.strip())
                if r.texte:
                    self._prononcer(r.texte)
                return r

            # Sourdine de chaîne : on journalise, on ne prononce pas.
            for p in paroles:
                if p.strip():
                    self.journal.info("💬 (en chaîne) %s", p[:200])

            resultats = []
            for appel in appels:
                r.appels += 1
                res = self._un_appel(appel, vus, r)
                if not res.ok:
                    r.refuses += 1
                resultats.append((appel.id, res))

            self.journal.info("🔧 salve de %d appel(s), %d refusé(s)",
                              len(appels), r.refuses)
            try:
                flux = self.connecteur.repondre_outils(resultats)
            except Exception as e:                            # noqa: BLE001
                r.motif_arret = f"le connecteur a levé en répondant : {e}"
                self.journal.warning("🔌 %s", r.motif_arret)
                return r

        r.motif_arret = (f"la boucle n'a pas convergé en {self.tours_max} "
                         "relances")
        self.journal.warning("🔧 %s", r.motif_arret)
        return r

    def _lire(self, flux: Iterator) -> tuple[list[str], list[ct.AppelOutil],
                                             str]:
        """Consomme un flux d'événements. Rend (paroles, appels, motif d'arrêt).

        Un connecteur qui lève au milieu de son flux n'emporte pas le tour :
        ce qu'il avait déjà rendu est gardé, et le motif remonte.
        """
        paroles: list[str] = []
        appels: list[ct.AppelOutil] = []
        try:
            for ev in flux:
                if isinstance(ev, ct.Parole):
                    paroles.append(ev.texte)
                elif isinstance(ev, ct.AppelOutil):
                    appels.append(ev)
                elif isinstance(ev, ct.Fin):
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

        return self._filtrer(res, ident, r)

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

    def _filtrer(self, res: ct.Resultat, ident: str, r: Resume) -> ct.Resultat:
        """Le sas, puis l'AMENDEMENT du texte. § 8.2, règles 2 et 3."""
        retenues, rejetees = [], []
        for piece in res.pieces or []:
            verdict = self.sas.traverser(piece, espace="mcp", ident=ident,
                                         origine=piece.origine)
            if verdict.retenue:
                retenues.append(verdict.piece)
                r.pieces_retenues += 1
            else:
                rejetees.append((piece, verdict))
                r.pieces_rejetees += 1

        texte = res.texte or ""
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

    def _prononcer(self, texte: str) -> None:
        if self._dire is None:
            return
        try:
            self._dire(texte)
        except Exception as e:                                # noqa: BLE001
            # Ne pas savoir DIRE une réponse ne doit pas la faire perdre : elle
            # est déjà dans le résumé, et le fil l'affichera.
            self.journal.warning("🔊 la réponse n'a pas pu être prononcée : %s",
                                 e)


__all__ = ["Orchestrateur", "Resume", "PIETINEMENT", "TOURS_MAX"]
