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
"""La porte — le moniteur de référence. § 3.5, § 12.

Un point unique, incontournable, non falsifiable, par lequel passe TOUTE
demande — celles d'un MCP, celles d'un connecteur, celles du corps. Si une
seconde porte existe, l'utilisateur en réglera une en croyant régler les deux.

Deux moments, une seule porte (§ 3.5) :

    ① avant l'appel        le CORPS demande, systématiquement
    ② pendant l'exécution  le MODULE demande, quand il juge ce geste digne

Et la règle qui ferme la boucle (§ 3.2) : **même une demande impérative doit
correspondre à un droit DÉCLARÉ.** Sans elle, un mod poserait des questions que
l'utilisateur ne peut ni prévoir ni éteindre, et la seule défense serait de le
désinstaller.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from core import contrats as ct
from core.porte import validation as vd
from core.porte.questions import (AUTORISATION, ECRAN, FileQuestions, Question,
                                  VOCAL)

logger = logging.getLogger("core.porte")

OUI, NON, TOUJOURS = "Oui", "Non", "Toujours"


# ============================================================================
# « Toujours autoriser », et son invalidation
# ============================================================================
@dataclass
class Accord:
    """Un « toujours » en cours, et de quoi le REPRENDRE.

    `usages` n'est pas une statistique : c'est ce qui rend le blanc-seing
    visible. « Accordé une fois, employé trente-sept fois » se lit d'un coup
    d'œil, et c'est cette ligne-là qui fait cliquer sur « Retirer ».
    """
    cle: str
    outil: str = ""
    module: str = ""
    pose_a: float = 0.0
    usages: int = 0
    # LES RÉGLAGES BASCULÉS, et leur valeur d'AVANT. Un « toujours » ne se
    # contentait pas d'être invisible : l'onglet continuait d'annoncer
    # « demander » pendant que la porte accordait sans rien demander, et il
    # n'y avait aucun moyen de revenir depuis l'endroit où le réglage est
    # écrit. On bascule donc le réglage — en mémoire seulement — et l'on garde
    # de quoi le remettre exactement comme il était, y compris s'il valait
    # autre chose que « demander ».
    reglages: dict = field(default_factory=dict)

    @property
    def libelle(self) -> str:
        return self.outil or self.cle


class Memoire:
    """Ce que l'utilisateur a accordé pour la session — et rien de plus.

    Quatre règles, dont les deux dernières sont celles qu'on oublie :

      1. **elle ne survit pas à la session** — un blanc-seing donné un jour ne
         vaut pas pour le lendemain ;
      2. **elle ne couvre jamais un risque sans blanc-seing** — c'est
         `composer()` qui le garantit, en amont, et non un test ici : la règle
         appartient à un seul endroit ;
      3. **changer un réglage l'invalide.** Un utilisateur qui durcit sa
         politique s'attend à ce que cela morde tout de suite ; garder les
         accords d'avant lui laisserait croire qu'il a serré alors qu'il n'a
         rien serré ;
      4. **elle se REPREND, un par un.** Dans une même session on accorde un
         « toujours » pour enchaîner vingt manipulations, puis on veut revenir
         à la question systématique — sans redémarrer, et sans perdre les
         autres accords. Un blanc-seing qu'on ne peut pas retirer n'est pas un
         raccourci, c'est une porte qu'on a ouverte et qu'on ne retrouve plus.

    Elle prévient à chaque changement (`sur_changement`), parce qu'un accord
    qui ne se VOIT pas est un accord qu'on oublie ouvert : c'est le compte
    affiché qui fait qu'on y revient. L'avis porte un mot — `retenu`,
    `retire`, `usage` — et pas seulement « quelque chose a bougé » : l'écran
    veut annoncer un blanc-seing qu'on vient d'ouvrir, sans bavarder à chacun
    de ses emplois.
    """

    def __init__(self, journal: Optional[logging.Logger] = None,
                 sur_changement: Optional[Callable[..., None]] = None,
                 horloge: Callable[[], float] = time.monotonic,
                 cfg=None):
        self._accords: dict[str, Accord] = {}
        self.journal = journal or logger
        self._prevenir = sur_changement
        self._horloge = horloge
        # La configuration VIVE, pour basculer les réglages et les remettre.
        # Facultative : sans elle la mémoire garde son comportement d'avant —
        # un blanc-seing invisible — plutôt que de tomber.
        self.cfg = cfg

    def retenir(self, cle: str, par: str = "", outil: str = "",
                reglages: Optional[dict] = None) -> None:
        """Retient un « toujours », et BASCULE les réglages qu'il rend vrais.

        `reglages` est `{chemin: valeur_a_poser}`. On note la valeur d'AVANT
        pour pouvoir la remettre exactement — remettre « demander » en dur
        écraserait un réglage qui valait autre chose.

        **Écrit en mémoire, jamais sur le disque.** `cfg.ecrire()` ne touche
        pas le fichier ; seul « Enregistrer » le fait. C'est ce qui rend la
        bascule réversible dans la séance, et c'est aussi ce qui la rend
        enregistrable si l'utilisateur le décide — d'où la marque à l'écran.
        """
        avant = {}
        if self.cfg is not None:
            for chemin, valeur in (reglages or {}).items():
                avant[chemin] = self.cfg.lire(chemin)
                self.cfg.ecrire(chemin, valeur)
                self.journal.info("🔓 « %s » passe à « %s » — non enregistré",
                                  chemin, valeur)
        self._accords[cle] = Accord(cle=cle, outil=outil or cle, module=par,
                                    pose_a=self._horloge(), reglages=avant)
        self.journal.info("🔓 « toujours » retenu pour %s — retirable à tout "
                          "moment", cle)
        self._dire("retenu", self._accords[cle])

    def _defaire(self, a: Accord) -> None:
        """Remet les réglages que cet accord avait basculés. Ne lève jamais."""
        if self.cfg is None or not a.reglages:
            return
        for chemin, avant in a.reglages.items():
            try:
                self.cfg.ecrire(chemin, avant)
                self.journal.info("🔓 « %s » revient à « %s »", chemin, avant)
            except Exception as e:                            # noqa: BLE001
                self.journal.warning("🔓 « %s » n'a pas pu revenir : %s",
                                     chemin, e)

    def connait(self, cle: str) -> bool:
        """Et COMPTE l'usage : c'est ce compteur qui rend le blanc-seing
        lisible quand on ouvre la liste."""
        a = self._accords.get(cle)
        if a is None:
            return False
        a.usages += 1
        self._dire("usage", a)
        return True

    def accords(self) -> list[Accord]:
        """Une COPIE, du plus ancien au plus récent."""
        return sorted(self._accords.values(), key=lambda a: a.pose_a)

    def oublier(self, cle: str) -> Optional[Accord]:
        """Reprendre UN accord. Les autres restent.

        Et le réglage basculé REVIENT avec lui : deux surfaces pour la même
        chose — la pastille 🔓 et la liste déroulante de l'onglet — qui
        montreraient des états contraires seraient pires qu'une seule.
        """
        a = self._accords.pop(cle, None)
        if a is not None:
            self._defaire(a)
            self.journal.info("🔓 « toujours » retiré pour %s — la question "
                              "revient", cle)
            self._dire("retire", a)
        return a

    def oublier_tout(self, motif: str) -> int:
        accords = list(self._accords.values())
        n = len(accords)
        self._accords.clear()
        for a in accords:
            self._defaire(a)
        if n:
            self.journal.info("🔓 %d accord(s) « toujours » oublié(s) : %s",
                              n, motif)
            self._dire("retire", None)
        return n

    def pose_par_toujours(self, chemin: str) -> bool:
        """Ce réglage a-t-il été basculé par un « toujours » ? — pour l'écran.

        C'est ce qui distingue « autoriser parce que je l'ai voulu » de
        « autoriser parce que j'ai cliqué Toujours tout à l'heure ». Sans la
        marque, un Enregistrer distrait persisterait un blanc-seing sans que
        rien ne l'ait signalé.
        """
        return any(chemin in a.reglages for a in self._accords.values())

    def _dire(self, evenement: str = "", accord=None) -> None:
        if self._prevenir is None:
            return
        try:
            self._prevenir(evenement, accord)
        except Exception as e:                                # noqa: BLE001
            # Prévenir est un CONFORT. Si l'interface tombe, la porte continue
            # de garder : une panne d'affichage ne doit pas casser le contrôle.
            self.journal.debug("🔓 avis de changement : %s", e)

    def __len__(self) -> int:
        return len(self._accords)


# ============================================================================
# Ce que la porte rend
# ============================================================================
@dataclass
class Decision:
    accordee: bool = False
    motif: str = ""
    demandee: bool = False        # a-t-on dérangé l'humain ?
    memorisee: bool = False
    canal: str = ""
    caviarder: Optional[bool] = None
    risque: str = ""

    def resultat_refus(self) -> ct.Resultat:
        """Un appel d'outil répond TOUJOURS, même refusé (invariant 4)."""
        return ct.Resultat.refus(self.motif or "refusé")


# ============================================================================
# La porte
# ============================================================================
class Porte:
    """Le moniteur de référence. Rien ne s'exécute sans passer par `autoriser`."""

    def __init__(self, cfg, file: FileQuestions, *,
                 memoire: Optional[Memoire] = None,
                 contexte_vocal: Optional[Callable[[], dict]] = None,
                 annonce: Optional[Callable[[str, str], None]] = None,
                 journal: Optional[logging.Logger] = None):
        self.cfg = cfg
        self.file = file
        # `is not None`, et SURTOUT PAS `or` : `Memoire` définit `__len__`,
        # donc une mémoire VIDE est falsy — c'est-à-dire le cas normal au
        # démarrage. Le `or` la remplaçait silencieusement par une autre, et
        # l'appelant tenait alors une mémoire que la porte n'employait pas :
        # l'écran affichait « aucun blanc-seing » pendant que la porte en
        # accordait. Le défaut ne se voit qu'au premier accord, et il se lit
        # comme une panne de l'écran.
        self.memoire = memoire if memoire is not None else Memoire(journal)
        # Rend {"autorite": bool, "peut_parler": bool, "micro_vivant": bool}.
        # Injecté, parce que la porte doit se prouver SANS chaîne vocale.
        self._vocal = contexte_vocal or (lambda: {})
        # LA BULLE DE « PRÉVENIR ». Injectée pour la même raison que le
        # contexte vocal : la porte doit se prouver sans interface. Absente,
        # `_prevenir` retombe sur le journal en AVERTISSEMENT — un mode dont
        # l'utilisateur attend qu'il le prévienne ne doit pas devenir muet
        # parce qu'il n'y a personne pour afficher.
        self._annonce = annonce
        self.journal = journal or logger

    # -- ① le passage systématique, avant l'appel ----------------------------
    def autoriser(self, outil: dict, arguments: Optional[dict] = None, *,
                  exigence: Optional[ct.Exigence] = None,
                  espace: str = "mcp", ident: str = "core",
                  droits_declares: Sequence[str] = ()) -> Decision:
        """Le corps demande, systématiquement. § 3.5 ①.

        `outil` porte les méta du § 3.3 — c'est ce qui dispense le corps de
        deviner. `exigence` est ce que le module a dit de CET appel-ci.
        """
        nom = outil.get("nom", "?")

        # Une question posée à l'utilisateur est SA PROPRE autorisation
        # (§ 3.2) : la faire précéder d'une porte afficherait une fenêtre
        # demandant la permission d'ouvrir la seconde.
        if outil.get("sa_propre_autorisation"):
            return Decision(True, "", risque=outil.get("risque", ct.LECTURE))

        # Un droit non déclaré ne peut pas être consommé. Le registre l'a déjà
        # signalé au chargement ; ici on refuse, parce que c'est le moment où
        # ça compte.
        inconnus = outil.get("droits_inconnus") or []
        if inconnus:
            motif = (f"« {nom} » réclame un droit que son manifeste ne déclare "
                     f"pas : {', '.join(inconnus)}")
            self.journal.warning("🔒 %s", motif)
            return Decision(False, motif, risque=outil.get("risque", ""))

        # Sans aperçu, le corps refuse : approuver ce qu'on ne comprend pas
        # n'est pas approuver (§ 2.3).
        apercu = (exigence.apercu if exigence and exigence.apercu
                  else _apercu_par_defaut(nom, arguments))
        if outil.get("exige_apercu") and not (exigence and exigence.apercu):
            motif = (f"« {nom} » exige un aperçu et le module n'en a pas "
                     "fourni — l'appel est refusé")
            self.journal.warning("🔒 %s", motif)
            return Decision(False, motif, risque=outil.get("risque", ""))

        decision_corps = self._decision_utilisateur(
            espace, ident, outil.get("droits") or [],
            outil.get("droits_defaut") or {})
        d, memorisable, refus = ct.composer(
            decision_corps, exigence,
            outil.get("risque", ct.RISQUE_CATALOGUE_DEFAUT),
            bool(outil.get("memorisable", True)))

        if d == ct.INTERDIT:
            motif = refus or (exigence.motif if exigence and refus else "") or \
                f"« {nom} » est interdit par ton réglage"
            return Decision(False, motif, risque=outil.get("risque", ""))
        if d == ct.PREVENIR:
            # ÇA PASSE, ET ÇA SE DIT. Sans blocage, sans attente : la bulle
            # part et l'appel s'exécute. C'est le mode pour ce qu'on accepte
            # mais qu'on veut voir passer — une écriture au presse-papier, une
            # frappe au clavier — là où « demander » userait la patience au
            # point qu'on finirait par tout autoriser.
            #
            # `demandee=False` : on n'a DÉRANGÉ personne. Le compter comme une
            # demande ferait croire au relevé qu'un humain a tranché.
            self._prevenir(nom, apercu, espace, ident)
            return Decision(True, "", risque=outil.get("risque", ""))
        if d == ct.AUTORISE:
            # POURQUOI c'est ouvert reste distinct, même quand le chemin est le
            # même. Depuis qu'un « Toujours » BASCULE le réglage, cette branche
            # attrape aussi les blancs-seings — et rendre `memorisee=False`
            # ferait passer un accord de séance pour un réglage posé à la main.
            # Les trois raisons du § 3.1 doivent rester lisibles : c'est ce qui
            # permet de savoir ce qu'un retrait va refermer.
            par_toujours = any(
                self.memoire.pose_par_toujours(f"{espace}.{ident}.droits.{c}")
                for c in (outil.get("droits") or []))
            return Decision(True,
                            "accordé par un « toujours » de cette session"
                            if par_toujours else "",
                            memorisee=par_toujours,
                            risque=outil.get("risque", ""))

        cle = f"{espace}.{ident}.{nom}"
        if memorisable and self.memoire.connait(cle):
            return Decision(True, "accordé par un « toujours » de cette "
                                  "session", memorisee=True,
                            risque=outil.get("risque", ""))

        offertes = [OUI, NON] + ([TOUJOURS] if memorisable else [])
        # On l'annonce AU MOMENT du choix. Écrit ailleurs — dans une aide, dans
        # un onglet —, personne ne le lit ; et l'on hésite alors à cliquer
        # « Toujours » en croyant s'engager pour de bon, ou l'on clique sans
        # savoir qu'on pourra revenir.
        # CE QUE « TOUJOURS » FAIT VRAIMENT, depuis qu'il bascule le réglage.
        # L'ancien texte promettait « cette session seulement » : c'était vrai
        # d'un blanc-seing rangé à part, ça ne l'est plus d'un réglage qu'un
        # « Enregistrer » peut écrire sur le disque. Promettre moins que ce
        # qu'on fait est la seule faute qu'un utilisateur ne peut pas rattraper.
        rappel = ("\n\n« Toujours » fait passer le réglage de ce droit à "
                  "« autoriser ». Tu peux le remettre à « demander » dans "
                  "l'onglet, ou retirer l'accord par la pastille 🔓. Il ne "
                  "part sur le disque que si tu cliques « Enregistrer »."
                  if memorisable else "")
        rep = self._poser(
            titre=f"Autoriser « {nom} » ?",
            message=((exigence.motif if exigence else "") or
                     outil.get("description", "")) + rappel,
            apercu=apercu, origine=vd.origine_de(outil.get("origine", nom)),
            module=ident, memorisable=memorisable,
            genre=AUTORISATION)

        if rep is None:
            # Ni accord, ni refus imputé à l'utilisateur (invariant 9).
            motif = self.file.interrompu() or "sans réponse"
            return Decision(False, f"« {nom} » : {motif}", demandee=True,
                            risque=outil.get("risque", ""))
        if rep not in offertes:
            # Une réponse qui n'était pas OFFERTE n'est pas une réponse. La
            # faire tomber dans la branche « refusé » imputerait à l'utilisateur
            # un refus qu'il n'a pas prononcé (invariant 9) — et masquerait un
            # défaut d'interface derrière un comportement qui a l'air normal.
            # L'appel est refusé, parce qu'on ne conclut rien d'une réponse
            # qu'on ne comprend pas ; mais le motif dit d'où vient le problème.
            self.journal.warning(
                "🔒 réponse inattendue « %s » pour « %s » — offertes : %s. "
                "C'est un défaut de l'interface, pas un choix de l'utilisateur",
                rep, nom, ", ".join(offertes))
            return Decision(False, f"« {nom} » : réponse inattendue de "
                                   f"l'interface (« {rep} »)", demandee=True,
                            risque=outil.get("risque", ""))
        if rep == TOUJOURS:
            self.memoire.retenir(cle, par=ident, outil=nom,
                                 reglages=self._a_basculer(espace, ident,
                                                           outil))
            return Decision(True, demandee=True, memorisee=True,
                            risque=outil.get("risque", ""))
        if rep == OUI:
            return Decision(True, demandee=True, risque=outil.get("risque", ""))
        return Decision(False, f"« {nom} » refusé par l'utilisateur",
                        demandee=True, risque=outil.get("risque", ""))

    # -- ② la voie impérative, pendant l'exécution ---------------------------
    def demander(self, droit: str, apercu: str, motif: str = "", *,
                 espace: str = "mcp", ident: str = "core",
                 droits_declares: Sequence[str] = (),
                 defaut_declare: str = "",
                 delai: Optional[float] = None) -> Optional[ct.Reponse]:
        """Ce que `Hote.demander_autorisation` appelle. § 3.2.

        `None` = interrompu ou expiré : ni accord, ni refus (invariant 9).
        """
        if droit not in droits_declares:
            # Un défaut du MOD, journalisé comme tel. Sans cette règle, un mod
            # poserait des questions qu'on ne peut ni prévoir ni éteindre.
            self.journal.warning(
                "🔒 %s demande « %s », qui ne figure pas à son manifeste — "
                "refusé (défaut du module)", ident, droit)
            return ct.Reponse(accorde=False)

        d = self.cfg.droit(espace, ident, droit, defaut_declare or ct.DEMANDER)
        if d == ct.INTERDIT:
            # Le réglage s'applique aux DEUX voies : il échoue sans rien
            # afficher. Le module n'a pas à le savoir — il demande, il reçoit.
            return ct.Reponse(accorde=False)
        if d == ct.PREVENIR:
            # LES DEUX VOIES, ET LA MÊME RÈGLE. Traiter « prévenir » ici comme
            # un `autorise` muet rendrait le mode dépendant du chemin par
            # lequel un module passe — la voie impérative se tairait, la voie
            # systématique parlerait. Un réglage dont l'effet dépend de
            # l'implémentation de l'appelant n'est pas un réglage.
            self._prevenir(droit, apercu, espace, ident)
            return ct.Reponse(accorde=True)
        if d == ct.AUTORISE:
            return ct.Reponse(accorde=True)

        rep = self._poser(titre=f"« {ident} » demande : {droit}",
                          message=motif, apercu=apercu,
                          origine=vd.origine_de(droit), module=ident,
                          memorisable=False, genre=AUTORISATION, delai=delai)
        if rep is None:
            return None
        if rep not in (OUI, NON, TOUJOURS):
            # Même raison qu'au passage systématique : une réponse qu'on ne
            # comprend pas ne devient pas un refus de l'utilisateur.
            self.journal.warning(
                "🔒 réponse inattendue « %s » à la demande « %s » de %s",
                rep, droit, ident)
            return None
        return ct.Reponse(accorde=(rep in (OUI, TOUJOURS)))

    # -- l'interruption ------------------------------------------------------
    def interrompre(self, motif: str, definitif: bool = False) -> int:
        return self.file.interrompre(motif, definitif)

    def interrompu(self) -> str:
        return self.file.interrompu()

    def reglages_ont_change(self, quoi: str = "la politique") -> None:
        """À appeler quand un réglage de sécurité bouge — § invalidation.

        Durcir en séance doit mordre tout de suite ; garder les accords d'avant
        laisserait croire qu'on a serré alors qu'on n'a rien serré.
        """
        self.memoire.oublier_tout(f"{quoi} a changé")

    # -- interne -------------------------------------------------------------
    def _prevenir(self, quoi: str, apercu: str, espace: str,
                  ident: str) -> None:
        """La bulle du mode « prévenir ». **Ne bloque jamais, ne lève jamais.**

        Trois exigences, et chacune vient d'une faute possible :

          • **elle ne bloque pas.** Si elle attendait, « prévenir » deviendrait
            « demander » avec un autre nom, et le seul mode qui laisse
            travailler sans interrompre disparaîtrait ;
          • **elle ne lève pas.** Une interface absente, un rappel qui casse :
            l'appel a déjà été autorisé, et le faire échouer sur l'affichage
            transformerait une notification ratée en refus. On journalise ;
          • **muette, elle crie quand même.** Sans canal d'annonce on écrit en
            AVERTISSEMENT, pas en `info`. Un mode choisi POUR être prévenu ne
            doit pas se taire au prétexte qu'il n'y a pas d'écran — au banc, en
            service, ou dans une session sans interface.

        L'aperçu est BORNÉ ici. C'est le même contenu que celui d'une question,
        et il peut porter une pièce entière : une bulle qui déroule un compte
        rendu masque l'écran de celui qu'elle prétend informer.
        """
        titre = f"« {quoi} » s'est fait — {ident}"
        message = _borner_apercu(apercu)
        if self._annonce is None:
            self.journal.warning("📣 %s — %s", titre, message)
            return
        try:
            self._annonce(titre, message)
        except Exception as e:                                # noqa: BLE001
            # Le geste est déjà accordé : on ne le reprend pas parce que la
            # bulle a échoué. Mais on ne le passe pas sous silence non plus.
            self.journal.warning(
                "📣 %s — %s (la bulle n'a pas pu s'afficher : %s)",
                titre, message, e)

    def _a_basculer(self, espace: str, ident: str, outil: dict) -> dict:
        """Les réglages qu'un « toujours » rend vrais. `{chemin: autoriser}`.

        **Seuls les droits encore à « demander ».** Un droit `interdit` ne
        parvient jamais jusqu'à la question — `composer()` a tranché avant —
        mais l'écrire ici évite qu'un appelant futur élargisse sans le voir. Un
        droit déjà `autoriser` n'a rien à basculer, et le noter ferait croire
        au retrait qu'il doit le refermer.

        **CELA ÉLARGIT, et il faut le savoir.** Le blanc-seing porte sur un
        OUTIL (`mcp.poste.presse_papier_lire`), le réglage sur un DROIT
        (`mcp.poste.droits.lire_presse`). Deux outils qui partagent un droit
        s'ouvrent donc ensemble. Chez `poste` la correspondance est un pour un
        — six outils, six droits — mais rien ne le garantit ailleurs : le
        journal nomme le DROIT basculé, pas l'outil, pour que l'élargissement
        se lise.
        """
        defauts = outil.get("droits_defaut") or {}
        aposer = {}
        for cle in outil.get("droits") or []:
            courant = self.cfg.droit(espace, ident, cle,
                                     defauts.get(cle, ct.DEMANDER))
            if courant == ct.DEMANDER:
                aposer[f"{espace}.{ident}.droits.{cle}"] = ct.AUTORISE
        return aposer

    def _decision_utilisateur(self, espace: str, ident: str,
                              droits: Sequence[str],
                              defauts: Optional[dict] = None) -> str:
        """La plus STRICTE des décisions des droits que cet outil consomme.

        Un outil qui consomme deux droits n'est ouvert que si les deux le sont.
        Retenir le plus permissif ferait qu'un droit fermé n'aurait aucun
        effet dès qu'un autre est ouvert.
        """
        if not droits:
            # Aucun droit déclaré : rien à quoi se référer, donc on demande.
            # L'omission ne vaut pas accord (invariant 5).
            return ct.DEMANDER
        pire = ct.AUTORISE
        defauts = defauts or {}
        for cle in droits:
            # Le défaut DÉCLARÉ au manifeste, pas « demander » pour tout : un
            # droit qui exécute naît fermé tant que l'utilisateur n'a rien dit.
            d = self.cfg.droit(espace, ident, cle,
                               defauts.get(cle, ct.DEMANDER))
            if _rang(d) < _rang(pire):
                pire = d
        return pire

    def _poser(self, *, titre: str, message: str, apercu: str, origine: str,
               module: str, memorisable: bool, genre: str,
               delai: Optional[float] = None) -> Optional[str]:
        mode = vd.mode_pour(self.cfg.lire("core.validations"),
                            vd.LLM, origine)
        canal, repli = vd.canal(mode, **_vocal_ou_rien(self._vocal))
        if repli:
            self.journal.info("🔒 %s", repli)

        options = [OUI, NON] + ([TOUJOURS] if memorisable else [])
        q = Question(genre=genre, titre=titre, message=message, apercu=apercu,
                     options=options, defaut=None, origine=origine,
                     demandeur=vd.LLM, module=module, canal=canal,
                     # LE RÉGLAGE, pas la constante. Celui qui tient le poste
                     # sait mieux que nous combien de temps il lui faut pour
                     # lire ce qu'on s'apprête à envoyer. Un appelant qui
                     # impose son délai le garde — c'est le cas de l'écran de
                     # connexion, où la page dicte le rythme.
                     delai=delai if delai is not None else vd.delai_de(self.cfg),
                     memorisable=memorisable)
        # Le fil distingue « le corps a demandé » de « <mod> a demandé » : sans
        # quoi un mod bavard passe pour une application bavarde, et l'on
        # cherche le réglage au mauvais endroit (§ 3.5).
        self.journal.info("🔒 %s a demandé : %s",
                          "le corps" if module == "core" else module, titre)
        return self.file.poser(q)


# L'ÉCHELLE VIENT DU CORPS, elle n'est plus recopiée ici.
#
# Elle l'était — `{INTERDIT: 0, DEMANDER: 1, AUTORISE: 2}` — et c'était une
# copie muette : le jour où `prevenir` s'est ajouté au vocabulaire, cette table
# ne l'aurait pas connu. `_rang` aurait rendu `0`, donc « interdit », et
# `_decision_utilisateur` aurait retenu ce zéro comme « la plus stricte » : un
# droit réglé sur « prévenir » se serait mis à REFUSER, en silence et du côté
# protecteur — celui qu'on ne remarque pas avant des semaines.
_rang = ct.rang_decision


# Ce qu'une bulle montre d'un aperçu. Une question s'affiche dans une fenêtre
# qu'on lit ; une annonce passe par-dessus le travail en cours, et se juge à ce
# qu'elle laisse voir de l'écran.
APERCU_ANNONCE = 300


def _borner_apercu(apercu: str) -> str:
    a = " ".join((apercu or "").split())
    return a if len(a) <= APERCU_ANNONCE else a[:APERCU_ANNONCE - 1] + "…"


def _vocal_ou_rien(f: Callable[[], dict]) -> dict:
    """Un contexte vocal illisible vaut « pas de voix » — donc l'écran."""
    try:
        c = f() or {}
    except Exception:                                     # noqa: BLE001
        c = {}
    return {"autorite": bool(c.get("autorite")),
            "peut_parler": bool(c.get("peut_parler")),
            "micro_vivant": bool(c.get("micro_vivant"))}


def _apercu_par_defaut(nom: str, arguments: Optional[dict]) -> str:
    """Faute de mieux. Ce n'est PAS un bon aperçu, et c'est voulu qu'il le
    paraisse : une trame brute n'apprend rien, et un outil qui compte sur elle
    devrait déclarer `exige_apercu` et rendre le sien (§ 2.3)."""
    if not arguments:
        return nom
    args = ", ".join(f"{k}={v!r}" for k, v in arguments.items())
    return f"{nom}({args})"[:300]


__all__ = ["Porte", "Decision", "Memoire", "OUI", "NON", "TOUJOURS"]
