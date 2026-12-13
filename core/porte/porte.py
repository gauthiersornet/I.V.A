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
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from core import contrats as ct
from core import politique as pol
from core.porte import validation as vd
from core.porte.questions import (AUTORISATION, ECRAN, FileQuestions, Question,
                                  VOCAL)

logger = logging.getLogger("core.porte")

OUI, NON, TOUJOURS = "Oui", "Non", "Toujours"

# LA QUATRIÈME RÉPONSE — « oui, mais masqué ».
#
# Elle existe parce qu'une action de l'agent coûtait DEUX fenêtres :
# « autorises-tu cet appel ? », puis, le résultat revenu, « autorises-tu à le
# transmettre, ou faut-il le caviarder ? ». Deux questions pour une décision —
# et le contrat de `ct.Reponse` disait depuis le début qu'il n'y en avait
# qu'une : « L'utilisateur répond dans la MÊME question : refuser / autoriser
# tel quel / autoriser caviardé / toujours. Le choix de caviarder se prend au
# moment où l'on lit l'aperçu, PAS dans une seconde fenêtre. » Le champ
# `caviarder` était déclaré, documenté, et posé nulle part.
#
# Un garde-fou sollicité vingt fois par séance finit par être cliqué sans être
# lu. Diviser le nombre de questions par deux ne desserre rien : cela rend
# celles qui restent lisibles.
MASQUE = "Oui, masqué"

# LA CINQUIÈME RÉPONSE — « et ne me le redemande plus, masque tout ».
#
# Demandée explicitement : « pouvoir spécifier avant exécution si on validait
# ou non, ou s'il fallait ENREGISTRER une confidentialisation pour toute
# remontée d'infos, quelle qu'en soit la nature ». Ma première livraison ne
# donnait que le masquage de CET appel-là ; pour le rendre durable il fallait
# aller chercher un réglage dans un onglet — c'est-à-dire précisément la
# friction qu'on cherche à supprimer.
#
# **Elle s'offre même quand « Toujours » ne s'offre pas**, et c'est le point.
# `SANS_BLANC_SEING` interdit de mémoriser une AUTORISATION pour ce qui
# exécute, envoie ou détruit — il n'a jamais interdit de RESSERRER. Masquer
# davantage ne peut pas nuire ; on peut donc enregistrer « masque tout ce qui
# remonte » sur un outil dont on ne pourra jamais mémoriser l'accord. La
# permission reste demandée à chaque appel ; c'est le traitement du retour qui
# est acquis.
TOUJOURS_MASQUE = "Toujours masqué"

# CE QU'ON DIT D'UN GENRE À QUELQU'UN QUI DÉCIDE. « texte » est un mot du
# catalogue ; « du texte, dont on ne sait pas d'avance ce qu'il contient » est
# ce qu'il faut savoir pour répondre.
DIT_GENRE = {
    ct.TEXTE: "du texte, dont le contenu n'est pas connu d'avance",
    ct.IMAGE: "une image — tout ce qui s'y trouve partira avec elle",
    ct.FICHIER: "un fichier",
}

# CE QUE « TOUJOURS » FAIT VRAIMENT, et c'est écrit ICI parce que LES DEUX
# VOIES le montrent. Recopié dans chacune, ce texte aurait fini par dire
# deux choses différentes du même geste — et c'est le genre de divergence
# qu'un utilisateur ne peut pas soupçonner : rien à l'écran ne lui dirait
# que la promesse dépend du chemin par lequel un module a demandé.
#
# L'ancien texte promettait « cette session seulement » : c'était vrai d'un
# blanc-seing rangé à part, ça ne l'est plus d'un réglage qu'un
# « Enregistrer » peut écrire sur le disque. Promettre moins que ce qu'on
# fait est la seule faute qu'un utilisateur ne peut pas rattraper.
RAPPEL_TOUJOURS = (
    "\n\n« Toujours » fait passer le réglage de ce droit à « autoriser ». "
    "Tu peux le remettre à « demander » dans l'onglet, ou retirer "
    "l'accord par la pastille 🔓. Il ne part sur le disque que si "
    "tu cliques « Enregistrer ».")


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
                # UNE CLÉ QUI N'EXISTAIT PAS NE REVIENT PAS À `None` — elle
                # REDEVIENT ABSENTE, et la nuance a coûté un critère.
                #
                # « Toujours masqué » pose `mcp.<mod>.politiques.<genre>`, une
                # clé qui n'existait pas : `avant` vaut donc `None`. Réécrit
                # tel quel, ce `None` n'est pas un mode valide — et une table
                # de politiques illisible PROTÈGE, donc `politique()` rend
                # `confidentialiser`. Le retrait laissait le genre masqué pour
                # toujours : on reprenait l'accord, et rien ne changeait.
                #
                # Protecteur, mais faux. Un accord qu'on ne peut pas reprendre
                # est exactement ce que la pastille 🔓 existe pour empêcher.
                if avant is None:
                    self.cfg.oublier(chemin)
                    self.journal.info("🔓 « %s » redevient absent", chemin)
                    continue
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
                 # LE SAS POSERAIT-IL UNE QUESTION SUR CE RETOUR ?
                 # `(genre, espace, ident) -> bool`, injecté comme le reste.
                 #
                 # **Un booléen, et non le mode.** La porte n'a pas à connaître
                 # le vocabulaire de la confidentialité — `imposer`,
                 # `proposer`, `absolue`, le cran, leur composition : tout cela
                 # vit dans le sas, et `niveau_effectif` en est le seul juge.
                 # Recopier ici la liste des modes qui interrogent ferait une
                 # seconde copie d'une règle, à côté de celle qui décide — et
                 # deux copies d'une règle finissent toujours par diverger.
                 # (Ce fichier ne peut d'ailleurs pas importer `core.config`,
                 # qui l'importe déjà.)
                 #
                 # Sans lecteur branché, la porte pose la question
                 # d'aujourd'hui : elle ne devine pas une politique qu'elle ne
                 # connaît pas.
                 question_de_retour: Optional[Callable[..., bool]] = None,
                 # LES RÉGLAGES QUI RESSERRENT, dictés par le sas — `(espace,
                 # ident) -> {chemin: valeur}`. Injectés pour la même raison
                 # que le précédent : « confidentialiser » appartient au
                 # vocabulaire de la confidentialité, pas à celui de la porte.
                 reglages_confidentiels: Optional[Callable[..., dict]] = None,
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
        self._question_de_retour = question_de_retour
        self._reglages_confidentiels = reglages_confidentiels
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

        # LE RÉGIME DE SÉANCE — § 3.4 bis.
        #
        # Il se pose PAR-DESSUS la table, jamais à sa place : `composer` a déjà
        # tranché, et un régime ne rouvre pas ce qu'un réglage a fermé. Les
        # deux sens ne sont d'ailleurs pas symétriques, et c'est voulu.
        #
        # « Verrouillé » RESSERRE : ce qui laissait passer repasse par la
        # question. Le geste existe pour un moment précis — une démo, une
        # séance à plusieurs, un poste prêté — où l'on ne veut pas qu'une
        # commande parte pendant qu'on parle à quelqu'un d'autre. Et il
        # retire « Toujours » du même coup : verrouiller puis offrir de tout
        # rouvrir d'un clic serait un verrou décoratif.
        # CE QUE L'APPEL VA FAIRE REMONTER — calculé ICI, avant toutes les
        # branches, parce que PLUSIEURS d'entre elles accordent et doivent
        # régler le retour du même coup. Le calculer plus bas, à l'endroit où
        # la question se pose, laissait les branches qui NE posent pas de
        # question rendre `caviarder=None` — c'est-à-dire faire revenir la
        # seconde fenêtre par le chemin le plus fréquent de tous.
        genre_retour, masquable = self._retour_de(outil, espace, ident)

        reg = pol.regime(self.cfg)
        # « NEVERMIND » — L'AUTRE BOUT DE L'ÉCHELLE.
        #
        # Il ne touche QUE la branche qui allait demander. `interdit` reste
        # interdit : « ne me demande rien » n'a jamais voulu dire « ignore ce
        # que j'ai décidé », et ce serait le seul mode dont on ne pourrait pas
        # revenir sans relire tous ses réglages un par un.
        #
        # Il ne défait pas non plus le caviardage : `caviarder=False` ne vaut
        # que là où l'on AURAIT posé la question, c'est-à-dire sur `imposer` et
        # `proposer`. Un genre réglé `confidentialiser`, une politique
        # `absolue`, un cran : le sas les applique après, comme toujours. Se
        # taire n'est pas laisser passer en clair.
        if reg in pol.SANS_AUTORISATION and d == ct.DEMANDER:
            self.journal.info(
                "⚡ « %s » passe sans question — régime « %s »", nom, reg)
            # LES DEUX NEVERMIND NE DIFFÈRENT QUE PAR LE RETOUR. Le global le
            # laisse partir tel quel (`caviarder=False`) ; l'autre ne tranche
            # pas (`None`) : le sas posera SA question, une fois par action
            # pour toutes les pièces ensemble — c'est ce que ce régime promet.
            tel_quel = reg == pol.NEVERMIND
            return Decision(True, f"régime « {reg} » : aucune question"
                                  + ("" if tel_quel else
                                     " d'autorisation — le retour se confirme"),
                            caviarder=(False if tel_quel and masquable
                                       else None),
                            risque=outil.get("risque", ""))
        if reg == pol.VERROUILLE and d in ct.DECISIONS_OUVERTES:
            self.journal.info("🔒 régime verrouillé : « %s » repasse par la "
                              "question malgré son réglage", nom)
            d, memorisable = ct.DEMANDER, False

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
            # ET LE RETOUR SUIT LE « TOUJOURS », mais lui seul.
            #
            # C'est la branche que prend le SECOND appel après un « toujours » :
            # le blanc-seing a basculé le droit à « autoriser », si bien qu'on
            # n'arrive même plus jusqu'à la mémoire. Sans cette ligne, le
            # premier appel ne posait qu'une question et tous les suivants en
            # reposaient une — la seconde — ce qui est exactement le contraire
            # de ce qu'un « toujours » promet.
            #
            # **Et SEULEMENT le « toujours ».** Un droit réglé « autoriser » à
            # la main dans l'onglet dit que l'APPEL peut se faire sans
            # demander ; il ne dit rien du RETOUR, et personne n'a répondu sur
            # ce point. On rend `None`, le sas demandera : c'est le
            # comportement d'avant, et le desserrer ici ferait passer un
            # contenu sensible au motif qu'un droit d'exécution était ouvert.
            return Decision(True,
                            "accordé par un « toujours » de cette session"
                            if par_toujours else "",
                            memorisee=par_toujours,
                            caviarder=(False if par_toujours and masquable
                                       else None),
                            risque=outil.get("risque", ""))

        # « Autonome » ÉLARGIT, et il faut donc trois verrous, pas un.
        #
        #   ① l'utilisateur a choisi ce régime, pour cette séance, à la main ;
        #   ② la grille « Qui valide, et comment » laisse la politique
        #      décider pour CETTE origine — et ses défauts mettent déjà
        #      `capture`, `coffre` et `courriel` à « écran », donc hors
        #      d'atteinte ;
        #   ③ le code du corps a POSITIVEMENT reconnu l'appel comme une
        #      lecture locale, arguments compris.
        #
        # Aucun des trois ne suffit seul, et le troisième est le seul qui ne se
        # règle pas : il se lit, dans `core/politique.py`.
        #
        # CE QUE ÇA N'EST PAS. Ce n'est pas un « Toujours » : rien n'est
        # mémorisé, rien ne s'ouvre en bloc, et l'appel suivant est jugé à
        # neuf. C'est même l'inverse d'un blanc-seing — un blanc-seing
        # accorde sur le NOM d'un outil sans regarder ses arguments, là où
        # ceci ne regarde QUE les arguments. `SANS_BLANC_SEING` n'a pas
        # bougé d'une ligne, et n'avait pas à bouger.
        #
        # Et ça passe devant `accord_humain`, ce qui mérite d'être dit. Ce méta
        # existe pour qu'un RÉGLAGE — « executer : autorisé » — ne laisse pas
        # filer une commande sans qu'un humain la voie. Le régime autonome
        # n'est pas un réglage d'outil : c'est un choix de l'utilisateur,
        # pris pour la séance, révocable d'un clic dans le menu de l'icône,
        # et qui ne délègue qu'à du code qu'il peut relire. L'utilisateur
        # passe devant le manifeste d'un module — c'est la hiérarchie de
        # tout le reste du corps, pas une exception qu'on s'accorde ici.
        if reg == pol.AUTONOME and vd.sans_question(
                vd.mode_pour(self.cfg.lire("core.validations"), vd.LLM,
                             vd.origine_de(outil.get("origine", nom)))):
            verdict, pourquoi = pol.juger(
                outil, arguments,
                racines=self._espaces_de_travail(espace, ident))
            if verdict == pol.ACCORDER:
                # ON LE DIT, TOUJOURS. Un régime qui accorde en silence est
                # un régime qu'on ne peut pas auditer, et le seul recours
                # serait de le couper. `demandee=False` : personne n'a été
                # dérangé, et le compter comme une demande ferait croire au
                # relevé qu'un humain a tranché.
                self.journal.info("⚡ « %s » accordé sans question — %s "
                                  "(régime autonome)", nom, pourquoi)
                return Decision(True, f"régime autonome : {pourquoi}",
                                risque=outil.get("risque", ""))
            self.journal.debug("⚡ « %s » : le corps ne tranche pas — %s",
                               nom, pourquoi)

        cle = f"{espace}.{ident}.{nom}"
        if memorisable and self.memoire.connait(cle):
            # LE BLANC-SEING COUVRE LE RETOUR AUSSI. Ne pas le dire ferait
            # revenir la seconde question à chaque appel — c'est-à-dire
            # exactement ce qu'un « toujours » venait d'éteindre.
            return Decision(True, "accordé par un « toujours » de cette "
                                  "session", memorisee=True,
                            caviarder=False if masquable else None,
                            risque=outil.get("risque", ""))

        # L'ORDRE N'EST PAS COSMÉTIQUE : « Oui » et « Non » NE BOUGENT PAS.
        #
        # J'avais rangé les affirmatives ensemble et poussé « Non » à la fin,
        # ce qui se lit mieux. Mais quelqu'un habitué à `Oui / Non / Toujours`
        # vise le DEUXIÈME bouton pour refuser — et il y aurait trouvé « Oui,
        # masqué », c'est-à-dire un accord. Une réorganisation qui transforme
        # un refus réflexe en autorisation n'est pas une amélioration de mise
        # en page. Les réponses neuves s'ajoutent APRÈS ; aucune ne prend une
        # place qui voulait déjà dire autre chose.
        offertes = ([OUI, NON] + ([MASQUE] if masquable else [])
                    + ([TOUJOURS] if memorisable else [])
                    + ([TOUJOURS_MASQUE]
                       if masquable and self._reglages_confidentiels else []))
        # On l'annonce AU MOMENT du choix. Écrit ailleurs — dans une aide, dans
        # un onglet —, personne ne le lit ; et l'on hésite alors à cliquer
        # « Toujours » en croyant s'engager pour de bon, ou l'on clique sans
        # savoir qu'on pourra revenir.
        rappel = RAPPEL_TOUJOURS if memorisable else ""
        # ON DIT CE QUI VA REMONTER, AU MOMENT DU CHOIX. Sans cette phrase, la
        # quatrième réponse demanderait de masquer on ne sait quoi — et la
        # première ferait accepter à l'aveugle ce qu'on ne verra plus passer.
        if masquable:
            rappel = (f"\n\nIl fera remonter "
                      f"{DIT_GENRE.get(genre_retour, genre_retour)}, et ta "
                      f"réponse vaut AUSSI pour ce retour : aucune seconde "
                      f"question ne sera posée à son sujet. « {MASQUE} » le "
                      f"fait passer par le feutre avant l'envoi"
                      + (f", et « {TOUJOURS_MASQUE} » l'enregistre pour TOUT "
                         f"ce que « {ident} » remontera désormais — texte, "
                         f"image ou fichier."
                         if self._reglages_confidentiels else ".")) + rappel
        rep = self._poser(
            titre=f"Autoriser « {nom} » ?",
            message=((exigence.motif if exigence else "") or
                     outil.get("description", "")) + rappel,
            apercu=apercu, origine=vd.origine_de(outil.get("origine", nom)),
            module=ident, memorisable=memorisable, options=offertes,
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
            # « TOUJOURS » VAUT « OUI » POUR LE RETOUR, et il faut le dire :
            # sinon la question du sas reviendrait à chaque appel sur un outil
            # dont on vient précisément de demander qu'il ne dérange plus. Qui
            # veut « toujours, mais masqué » a un réglage pour cela — le genre
            # sur « confidentialiser » —, et il ne pose aucune question.
            return Decision(True, demandee=True, memorisee=True,
                            caviarder=False if masquable else None,
                            risque=outil.get("risque", ""))
        if rep == TOUJOURS_MASQUE:
            # ON ENREGISTRE LE RESSERREMENT, PAS L'ACCORD. L'appel passe cette
            # fois-ci ; le prochain reposera sa question d'autorisation. Ce qui
            # est acquis, c'est que tout ce que ce module fera remonter —
            # texte, image ou fichier — passera par le feutre sans qu'on le
            # redemande.
            #
            # La clé porte « .confidentialite » et non le nom de l'outil : ce
            # n'est pas un blanc-seing sur un outil, et le ranger comme tel
            # ferait lire dans la pastille 🔓 un accord qu'on n'a pas donné.
            self.memoire.retenir(
                f"{espace}.{ident}.confidentialite", par=ident,
                outil=f"tout ce que « {ident} » remonte est masqué",
                reglages=self._reglages_confidentiels(espace, ident))
            return Decision(True, demandee=True, caviarder=True,
                            risque=outil.get("risque", ""))
        if rep == MASQUE:
            return Decision(True, demandee=True, caviarder=True,
                            risque=outil.get("risque", ""))
        if rep == OUI:
            return Decision(True, demandee=True,
                            caviarder=False if masquable else None,
                            risque=outil.get("risque", ""))
        return Decision(False, f"« {nom} » refusé par l'utilisateur",
                        demandee=True, risque=outil.get("risque", ""))

    # -- ② la voie impérative, pendant l'exécution ---------------------------
    def demander(self, droit: str, apercu: str, motif: str = "", *,
                 espace: str = "mcp", ident: str = "core",
                 droits_declares: Sequence[str] = (),
                 risque_declare: str = "",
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

        # LE VERROUILLAGE VAUT POUR LES DEUX VOIES, comme « interdit » et comme
        # « prévenir » quelques lignes plus bas. Un régime qui ne mordrait
        # que sur le passage systématique se contournerait en demandant
        # soi-même — et un verrou qui dépend du chemin emprunté n'en est pas
        # un.
        #
        # « Autonome », lui, ne s'applique PAS ici, et l'asymétrie est
        # volontaire : la voie impérative est celle qu'un module emprunte
        # quand il juge CE geste-ci digne d'être montré. Y répondre à sa
        # place annulerait le seul jugement qu'un module ait le droit de
        # porter. Et il n'y aurait rien à juger : une demande impérative
        # porte un aperçu et un motif, pas des arguments.
        _reg = pol.regime(self.cfg)
        if d in ct.DECISIONS_OUVERTES and _reg == pol.VERROUILLE:
            self.journal.info("🔒 régime verrouillé : « %s » de %s repasse par "
                              "la question", droit, ident)
            d = ct.DEMANDER
        # « NEVERMIND » VAUT ICI AUSSI, pour la même raison que le
        # verrouillage : un régime qui ne mordrait que sur une des deux voies
        # se contredirait selon le chemin qu'un module emprunte. Et « autonome »
        # continue de ne PAS s'appliquer ici — il juge des arguments, et une
        # demande impérative n'en porte pas.
        if d == ct.DEMANDER and _reg in pol.SANS_AUTORISATION:
            self.journal.info(
                "⚡ « %s » de %s passe sans question — régime « %s »",
                droit, ident, _reg)
            return ct.Reponse(accorde=True)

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

        # LE « TOUJOURS » DE LA VOIE IMPÉRATIVE — § 3.2, § 3.3.
        #
        # Il n'existait pas. C'était le seul dialogue de l'application à
        # n'offrir que « Oui » ou « Non », et rien à l'écran ne disait
        # pourquoi. Un module qui réclame vingt fois de suite le même droit de
        # lecture posait vingt fois la question, et le seul moyen de la taire
        # était d'aller changer le réglage à la main, dans un onglet, pendant
        # que la fenêtre attendait. Le passage systématique, lui, gradue son
        # « Toujours » par la classe de risque depuis le début. Deux voies,
        # deux promesses — exactement ce que le reste de cette méthode
        # s'applique à éviter pour « interdit » et pour « prévenir ».
        #
        # LA GRADUATION NE BOUGE PAS. Elle vient de la classe de risque
        # DÉCLARÉE au manifeste, et `SANS_BLANC_SEING` continue de fermer
        # réseau, exécution et destruction. Le silence du champ ne s'interprète
        # pas en faveur du module : `risque_declare` vide vaut le défaut
        # d'omission du catalogue (§ 3.3), c'est-à-dire `destruction`, donc pas
        # de blanc-seing. Un mod ne gagne rien à omettre.
        risque = risque_declare or ct.RISQUE_CATALOGUE_DEFAUT
        memorisable = risque not in ct.SANS_BLANC_SEING

        # LA CLÉ EST CELLE DU DROIT, et c'est la même chaîne que le réglage
        # qu'on bascule. Deux raisons, et la seconde est la vraie : la pastille
        # 🔓 nomme donc exactement ce qu'un retrait refermera, et la voie
        # systématique — qui bascule `{espace}.{ident}.droits.{cle}` par
        # `_a_basculer` — retrouve LE MÊME accord. Un « toujours » donné à la
        # demande d'un module vaut donc aussi pour l'outil qui consomme ce
        # droit, et se retire d'un seul geste au lieu de deux.
        cle = f"{espace}.{ident}.droits.{droit}"
        if memorisable and self.memoire.connait(cle):
            # D'ORDINAIRE ON N'ARRIVE PAS ICI : la bascule du réglage a déjà
            # répondu `autorise` plus haut. Pas toujours — une mémoire montée
            # SANS configuration vive ne bascule rien (c'est son cas au banc,
            # et ce fut son cas en service avant que `cfg` ne lui soit passée).
            # Sans ce test, le « toujours » n'aurait alors servi qu'une fois,
            # et l'utilisateur aurait vu la question revenir après avoir cru la
            # clore. On compte aussi l'usage, qui rend le blanc-seing lisible.
            return ct.Reponse(accorde=True, memoriser=True)

        offertes = [OUI, NON] + ([TOUJOURS] if memorisable else [])
        rep = self._poser(titre=f"« {ident} » demande : {droit}",
                          message=motif + (RAPPEL_TOUJOURS if memorisable
                                           else ""),
                          apercu=apercu,
                          origine=vd.origine_de(droit), module=ident,
                          memorisable=memorisable, genre=AUTORISATION,
                          options=offertes, delai=delai)
        if rep is None:
            return None
        if rep not in offertes:
            # Même raison qu'au passage systématique : une réponse qu'on ne
            # comprend pas — ou qu'on n'a PAS OFFERTE — ne devient pas un refus
            # de l'utilisateur. Le test portait sur les trois mots du
            # vocabulaire et non sur ce qui avait été proposé : un « Toujours »
            # renvoyé par une interface en défaut aurait accordé un droit de
            # classe `destruction` que la fenêtre n'avait jamais offert.
            self.journal.warning(
                "🔒 réponse inattendue « %s » à la demande « %s » de %s — "
                "offertes : %s. C'est un défaut de l'interface, pas un choix "
                "de l'utilisateur", rep, droit, ident, ", ".join(offertes))
            return None
        if rep == TOUJOURS:
            # `outil=droit` : la liste des accords montre le DROIT, parce que
            # c'est le droit qu'on a ouvert. Nommer le module y ferait croire
            # qu'on lui a tout ouvert.
            self.memoire.retenir(cle, par=ident, outil=droit,
                                 reglages={cle: ct.AUTORISE})
            return ct.Reponse(accorde=True, memoriser=True)
        return ct.Reponse(accorde=(rep == OUI))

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

    def _retour_de(self, outil: dict, espace: str,
                   ident: str) -> tuple[str, bool]:
        """`(genre du retour, le sas poserait-il une question ?)`.

        **Ne lève jamais, et le doute dit NON.** Sans lecteur branché — au
        banc, dans un montage sans sas —, ou si le lecteur tombe, on n'offre
        pas le masquage et la porte pose la question d'aujourd'hui. C'est le
        côté prudent : proposer « masqué » sans savoir si un feutre existe
        serait promettre ce qu'on ne peut pas tenir, et une promesse à moitié
        tenue sur une donnée sensible ne se rattrape pas.
        """
        genre = str(outil.get("genre_retour") or ct.AUCUN)
        if genre == ct.AUCUN or self._question_de_retour is None:
            return genre, False
        try:
            return genre, bool(self._question_de_retour(genre, espace, ident))
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🔒 mode de retour indisponible : %s", e)
            return genre, False

    def _espaces_de_travail(self, espace: str, ident: str) -> list[Path]:
        """Où ce module a le droit de travailler. **Le sien d'abord.**

        Deux racines, et la seconde est celle qui compte : le connecteur Claude
        travaille dans `agent_workspace`, réglé chez LUI
        (`ai.claude.dossier`), et pas dans le `core.workspace` du corps. Ne
        rendre que celui du corps faisait tomber tout `agent_workspace/…`
        en « hors de l'espace de travail » — c'est-à-dire une question pour
        chaque lecture, soit exactement le régime prudent sous un autre nom.

        Elle vient EN PREMIER parce que `politique.dans_le_travail` résout
        les chemins relatifs sur la première : un `ls Convention` lancé par
        le connecteur désigne son dossier à lui.

        LA CLÉ EST `…config.dossier`, ET C'EST TOUT LE PIÈGE. Le paramétrage
        d'un module vit sous `config` — `ai.claude.config.dossier` — parce que
        `Hote.reglage()` pose ce préfixe d'office pour qu'un mod ne puisse pas
        lire chez son voisin. Écrit `ai.claude.dossier`, on ne trouvait rien,
        on retombait sur le seul `core.workspace`, et TOUT `agent_workspace/…`
        devenait « hors de l'espace de travail ». Le régime autonome tournait
        alors sans jamais rien accorder : le comportement du régime prudent,
        sous un autre nom, et sans une ligne pour le dire.

        Ne lève jamais : une racine qu'on ne sait pas résoudre est une
        racine qu'on n'ajoute pas, donc un appel de moins jugé « dedans ».
        """
        racines: list[Path] = []
        for cle in (f"{espace}.{ident}.config.dossier", "core.workspace"):
            try:
                brut = self.cfg.lire(cle)
                if not brut:
                    continue
                chemin = Path(str(brut))
                if not chemin.is_absolute():
                    chemin = Path(getattr(self.cfg, "racine", ".")) / chemin
                racines.append(chemin)
            except Exception:                                 # noqa: BLE001
                continue
        if len(racines) < 2:
            # ON LE DIT. Un module dont on ignore l'espace de travail verra
            # chacune de ses lectures jugée « ailleurs », donc toutes ses
            # questions revenir — et rien, à l'écran, ne distinguerait cela
            # d'un régime autonome qui ne marche pas.
            self.journal.debug(
                "⚡ %s.%s ne déclare pas son dossier de travail — seul "
                "« core.workspace » sert de repère", espace, ident)
        return racines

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
               options: Optional[Sequence[str]] = None,
               delai: Optional[float] = None) -> Optional[str]:
        """Pose la question et attend. `None` = interrompu ou expiré.

        **`options` VIENT DE L'APPELANT, et c'est un défaut corrigé.** Cette
        méthode reconstruisait la liste — `[OUI, NON] + TOUJOURS` — pendant que
        l'appelant en composait une autre pour vérifier la réponse. Deux
        listes pour une seule question : celle de l'appelant a gagné une
        quatrième réponse (« masqué »), la fenêtre a continué d'en afficher
        trois, et le bouton promis n'existait nulle part. Un écart qui ne se
        voit pas au banc — les deux listes étaient égales — et qui se voit tout
        de suite à l'écran, sous la forme d'une option manquante.

        Omise, la liste est celle d'avant : les appelants qui n'ont rien à
        offrir de plus n'ont rien à écrire.
        """
        mode = vd.mode_pour(self.cfg.lire("core.validations"),
                            vd.LLM, origine)
        canal, repli = vd.canal(mode, **_vocal_ou_rien(self._vocal))
        if repli:
            self.journal.info("🔒 %s", repli)

        if options is None:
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
