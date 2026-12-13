#!/usr/bin/env python3
"""
Le moteur de processus — la boucle appartient au code, le modèle ne fait qu'un pas.

Étage 5 du plan, § B, J, K, L de la doctrine. C'est ici que la thèse A.0
devient exécutable : la FSM masque les trajectoires comme la grammaire masque
les tokens. Le micro-LLM ne planifie jamais — il parcourt un plan déjà écrit, et
sa seule liberté est le choix de branche aux nœuds de décision.

Ce que le moteur garantit, et qu'aucune consigne en langue naturelle ne donne :

  • **On ne reste jamais piégé.** Les sorties hors-bande (mot-stop, ⏹, Échap)
    sont testées EN PUR CODE avant chaque appel au modèle. Le hors-bande bat
    tout, y compris la routine d'interruption.
  • **Ça termine, toujours.** Quatre gardes indépendantes — `essais_max`,
    `sur_place_max`, `tours_max`, `timeout_s` — et le sous-graphe machine est
    acyclique par validation (§ B.8). Chaque exécution se déplie en DAG fini.
  • **Rien ne se perd.** Un abandon jette le panier, dépile le cadre et
    journalise ; il ne laisse pas un demi-état derrière lui.
  • **On peut suspendre.** L'état est externalisé : le geler n'est rien d'autre
    que retenir « où on en est » — qui est déjà une donnée (§ L.2).

Le moteur ne connaît ni l'audio, ni Tk, ni llama.cpp. Il parle à un `Monde`
(ce qui exécute et perçoit) et à un `modele` (ce qui arbitre). C'est ce qui
rend l'étage entier jouable au banc, sans un seul modèle chargé.
"""

import json
import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import micro_palette as mpal
from micro_cerveau import Panier
from micro_grammaire import (Contexte, GrammaireInexprimable, accepte,
                             grammaire_pour)
from micro_outils import OUTILS
from micro_socle import SORTIES, SORTIE_NUE, Etat, Processus

logger = logging.getLogger("micro_moteur")

# § J.1 — pile bornée : nominal, + un mode, + un état de processus. Pas
# d'imbrication au-delà (cohérent avec B.5 : pas de composition de processus).
PILE_MAX = 3

# § J.3 — une consultation rend un catalogue borné, jamais du contenu.
POIGNEES_MAX = 8

# § K.2bis — verbosité : réglage utilisateur, jamais décision de modèle.
VOIX_ETAPES = ("aucune", "essentiel", "toutes")

# Ce qu'un `Monde` rend depuis une `attente` quand l'information viendra PLUS
# TARD — au prochain tour de parole, au prochain courriel. Le processus se gèle
# alors à cet état et rend la main ; il n'échoue pas, et il ne bloque pas la
# boucle vocale en attendant. À distinguer de None, qui veut dire « rien n'est
# venu à temps » et prend le fallback.
PLUS_TARD = object()


# ----------------------------------------------------------------------------
# Cadres empilés (§ J.1)
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Cadre:
    """Un mode ou un état : un fragment de prompt et un sous-catalogue.

    Entrer pousse, sortir dépile. Le vocabulaire détaillé n'existe QUE pendant
    le mode : le contexte est maîtrisé parce qu'il est chargé à l'entrée et
    rendu à la sortie, jamais accumulé.
    """
    nom: str
    fragment: str = ""
    outils: Optional[Tuple[str, ...]] = None      # None = ne restreint rien


class Pile:
    def __init__(self):
        self._cadres: List[Cadre] = []

    def pousser(self, cadre: Cadre):
        if len(self._cadres) >= PILE_MAX:
            raise RuntimeError(
                f"pile de cadres pleine ({PILE_MAX}) : la composition de "
                f"processus n'existe pas dans cette génération (§ B.5).")
        self._cadres.append(cadre)

    def depiler(self) -> Optional[Cadre]:
        return self._cadres.pop() if self._cadres else None

    def fragments(self) -> str:
        return "\n".join(c.fragment for c in self._cadres if c.fragment)

    def outils(self) -> Optional[Tuple[str, ...]]:
        """Intersection des sous-catalogues. None si aucun cadre ne restreint."""
        restrictifs = [set(c.outils) for c in self._cadres if c.outils is not None]
        if not restrictifs:
            return None
        commun = set.intersection(*restrictifs)
        return tuple(sorted(commun))

    def __len__(self):
        return len(self._cadres)


# ----------------------------------------------------------------------------
# Ce que le moteur attend de son hôte
# ----------------------------------------------------------------------------
class Monde:
    """L'interface entre le plan et le poste de travail.

    Toutes les méthodes ont un comportement par défaut inoffensif : un hôte
    partiel ne plante pas, il rend un processus qui n'avance pas — ce que les
    gardes finissent par conclure proprement.
    """

    # --- perception ---------------------------------------------------------
    def maintenant(self) -> float:
        return time.monotonic()

    def hors_bande(self) -> Optional[str]:
        """Motif d'arrêt immédiat, ou None. PUR CODE, jamais un modèle."""
        return None

    def poignees(self) -> Mapping[str, Sequence]:
        """{"pieces": [...], "fichiers": [...], ...} — § H.2."""
        return {}

    def variables(self) -> Mapping[str, Any]:
        """Le brut de la palette pour l'événement courant (étage 1)."""
        return {}

    def capacites_backend(self) -> Optional[Sequence[str]]:
        return None

    def outils_ui(self) -> Mapping[str, dict]:
        return {}

    # --- action -------------------------------------------------------------
    def executer(self, etat: Etat, action: str,
                 arguments: Mapping) -> Tuple:
        """(succès, résultat) — ou (succès, résultat, branche).

        Le message d'erreur est le carburant du canal de réessai (§ B.6) : il
        doit être factuel et bref (« le champ 'x' n'accepte pas cette valeur »),
        jamais un méta-dialogue.

        La troisième valeur, facultative, nomme la transition à prendre. C'est
        du PUR CODE qui choisit — un nœud `action` est « algo seul » (§ B.8) —
        et ça évite d'inventer des conditions dans le plan : la branche reste
        écrite dans la table de transitions, seul son déclenchement est calculé.
        """
        return True, ""

    def consulter(self, etat: Etat) -> Tuple[str, Sequence[str]]:
        """(nom de la source de poignées, liste bornée) — § J.2."""
        return "", ()

    def attendre(self, etat: Etat, timeout: float) -> Optional[Mapping]:
        """Ce que le monde a produit, ou None si rien n'est venu à temps."""
        return None

    def dire(self, texte: str):
        """Annonce vocale gabarisée. Le moteur décide QUAND, pas QUOI."""
        logger.info("🔊 %s", texte)

    def demander(self, texte: str):
        """Question posée à l'utilisateur (nœud « question », § N.1)."""
        self.dire(texte)

    def journaliser(self, trace: "Trace"):
        logger.debug("🔧 %s", trace)


# ----------------------------------------------------------------------------
# Journal et issue
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Trace:
    tour: int
    etat: str
    type: str
    action: str = ""
    arguments: Mapping = field(default_factory=dict)
    resultat: str = ""
    erreur: str = ""
    essai: int = 1
    duree_ms: int = 0
    suivant: str = ""

    def __str__(self):
        bout = f"{self.tour:>2} {self.etat}[{self.type}]"
        if self.action:
            bout += f" → {self.action}"
        if self.erreur:
            bout += f" ✗ {self.erreur}"
        if self.suivant:
            bout += f" ⇒ {self.suivant}"
        return bout


@dataclass(frozen=True)
class Gel:
    """L'état gelé d'un processus suspendu (§ L.2).

    Il n'y a rien à sauvegarder d'autre que « où on en est » : c'est la FSM
    externalisée qui rend la suspension triviale. Le panier voyage avec, sinon
    reprendre repartirait les mains vides.
    """
    etat: str
    tour: int
    essai: int
    debut: float
    sur_place: int
    panier: Panier
    journal: Tuple[Trace, ...]
    motif: str = ""


@dataclass(frozen=True)
class Issue:
    sortie: str
    motif: str
    tours: int
    journal: Tuple[Trace, ...] = ()
    gel: Optional[Gel] = None
    # Le seul fil qui survit à la clôture (§ J.4) : de quoi analyser le tour
    # suivant en sachant ce qui vient de se passer. Vide dans le cas courant.
    note: str = ""
    processus: str = ""

    @property
    def suspendu(self) -> bool:
        return self.gel is not None

    @property
    def reussi(self) -> bool:
        return self.sortie == "SORTIE.succes"


_ATTENDRE = object()        # sentinelle : ce nœud gèle le processus


def _issue_execution(retour) -> Tuple[bool, str, str]:
    """Normalise le retour d'un `executer` : 2 ou 3 valeurs, jamais autre chose."""
    if isinstance(retour, tuple) and len(retour) == 3:
        ok, resultat, branche = retour
        return bool(ok), str(resultat or ""), str(branche or "")
    ok, resultat = retour
    return bool(ok), str(resultat or ""), ""


def _normaliser_sortie(cible: str) -> str:
    """« SORTIE » nu vaut abandon propre — jamais succès par défaut."""
    if cible == SORTIE_NUE:
        return "SORTIE.abandon"
    return cible


# ----------------------------------------------------------------------------
# L'exécuteur
# ----------------------------------------------------------------------------
class Executeur:
    """Joue un processus. Une instance = une exécution.

    Le modèle est appelé UNIQUEMENT sur les nœuds `decision` et sur les nœuds
    `question` en mode `modele`. Partout ailleurs, c'est du code — et c'est
    ce qui fait qu'un plan de quinze actions ne coûte pas quinze inférences.
    """

    def __init__(self, processus: Processus, monde: Monde, modele=None,
                 voix_etapes: str = "essentiel",
                 pourquoi: bool = False):
        self.p = processus
        self.monde = monde
        self.modele = modele
        self.voix_etapes = voix_etapes if voix_etapes in VOIX_ETAPES \
            else "essentiel"
        self.pourquoi = pourquoi
        self.pile = Pile()
        self.panier = Panier(processus.id)
        self.journal: List[Trace] = []
        self._suspendre = False
        self._consultations: Dict[str, Sequence[str]] = {}
        self._derniere_consultation: Sequence[str] = ()
        self._passages: Dict[str, int] = {}
        self._note = ""
        self._derniere_action = ""
        self._dernier_resultat = ""

    # -- pilotage externe ----------------------------------------------------
    def suspendre(self):
        """Demande l'arrêt AU PROCHAIN POINT SÛR — jamais au milieu d'un nœud.

        On n'interrompt pas un nœud en cours d'exécution : une écriture à
        moitié faite est pire qu'une écriture finie (§ L.1).
        """
        self._suspendre = True

    # -- exécution -----------------------------------------------------------
    def jouer(self, gel: Optional[Gel] = None) -> Issue:
        # Décrit ≠ actif (§ B.4). Un plan qui a échoué à la validation est
        # chargé INERTE — le jouer quand même viderait la douane de son sens :
        # une transition vers un état inexistant ou un cycle machine
        # s'exécuteraient jusqu'à ce qu'une garde les arrête, au lieu de ne
        # jamais partir.
        if self.p.inerte:
            logger.warning("🔧 %s : plan inerte, non exécuté — %s",
                           self.p.id, self.p.motif_inertie)
            return Issue("SORTIE.erreur",
                         f"plan inerte : {self.p.motif_inertie}", 0,
                         processus=self.p.id)
        gf = self.p.garde_fous
        if gel is not None:
            etat_nom, tour, essai = gel.etat, gel.tour, gel.essai
            debut, sur_place = gel.debut, gel.sur_place
            self.panier, self.journal = gel.panier, list(gel.journal)
        else:
            etat_nom, tour, essai = self.p.etat_initial, 0, 1
            debut, sur_place = self.monde.maintenant(), 0
            self.pile.pousser(Cadre(nom=self.p.id))

        erreur_precedente = ""
        while True:
            # 1. Le hors-bande bat tout, et il est testé AVANT le reste.
            motif = self.monde.hors_bande()
            if motif:
                return self._abandon(f"hors-bande : {motif}", tour)
            if self._suspendre:
                return self._geler(etat_nom, tour, essai, debut, sur_place)

            # 2. Les budgets, ensuite. Ils ne dépendent d'aucun modèle.
            if tour >= gf.tours_max:
                return self._sortie_defaut(f"plafond de {gf.tours_max} tours",
                                           tour)
            if self.monde.maintenant() - debut > gf.timeout_s:
                return self._sortie_defaut(f"délai de {gf.timeout_s}s dépassé",
                                           tour)
            if sur_place >= gf.sur_place_max:
                return self._sortie_defaut(
                    f"sur place {sur_place} fois dans « {etat_nom} »", tour)

            # 3. Terminal ?
            if str(etat_nom).startswith("SORTIE"):
                return self._terminer(_normaliser_sortie(etat_nom), "", tour)
            etat = self.p.etats.get(etat_nom)
            if etat is None:
                return self._sortie_defaut(f"état « {etat_nom} » inexistant",
                                           tour)
            if str(etat.type).startswith("SORTIE"):
                self._annoncer(etat)
                return self._terminer(etat.type, "", tour)

            tour += 1
            t0 = self.monde.maintenant()
            self._etat_en_cours = etat_nom
            if etat.note:
                self._note, _ = self._interpoler(etat.note, tour, essai, "")
            self._annoncer(etat)

            suivant, trace = self._jouer_noeud(etat, tour, essai,
                                               erreur_precedente)
            if suivant is _ATTENDRE:
                self.journal.append(trace)
                self.monde.journaliser(trace)
                return self._geler(etat_nom, tour - 1, essai, debut, sur_place)
            trace = replace(trace, duree_ms=int(
                (self.monde.maintenant() - t0) * 1000))
            self.journal.append(trace)
            self.monde.journaliser(trace)

            # 4. Canal d'erreur : on re-pose le MÊME état, avec l'erreur.
            if trace.erreur and suivant is None:
                if essai < max(1, etat.essais_max):
                    essai += 1
                    erreur_precedente = trace.erreur
                    continue                       # même état, prompt CHANGÉ
                suivant = _normaliser_sortie(etat.fallback)
                self.journal.append(Trace(tour, etat_nom, etat.type,
                                          erreur="essais épuisés",
                                          suivant=suivant, essai=essai))
            essai, erreur_precedente = 1, ""

            sur_place = sur_place + 1 if suivant == etat_nom else 0
            etat_nom = suivant

    # -- un nœud, selon son type --------------------------------------------
    def _jouer_noeud(self, etat: Etat, tour: int, essai: int,
                     erreur: str) -> Tuple[Optional[str], Trace]:
        typ = etat.type
        if typ == "action":
            return self._noeud_action(etat, tour, essai)
        if typ == "consultation":
            return self._noeud_consultation(etat, tour, essai)
        if typ == "attente":
            return self._noeud_attente(etat, tour, essai)
        if typ == "question":
            return self._noeud_question(etat, tour, essai, erreur)
        return self._noeud_decision(etat, tour, essai, erreur)

    def _noeud_action(self, etat, tour, essai):
        """Pur code : aucun appel modèle. L'action est celle du plan."""
        ok, resultat, branche = _issue_execution(
            self.monde.executer(etat, etat.id, {}))
        if not ok:
            return None, Trace(tour, etat.id, etat.type, etat.id, {},
                               erreur=resultat, essai=essai)
        self._derniere_action, self._dernier_resultat = etat.id, resultat
        suivant = self._transition(etat, branche or "*")
        return suivant, Trace(tour, etat.id, etat.type, etat.id, {},
                              resultat=resultat, suivant=suivant, essai=essai)

    def _noeud_consultation(self, etat, tour, essai):
        """L'algo collecte ; le résultat devient les POIGNÉES du tour suivant.

        Jamais du contenu : une recherche rend des références, pas des
        passages. Si le contenu doit servir, il voyage en Pièce vers le gros
        modèle (§ J.3).
        """
        source, poignees = self.monde.consulter(etat)
        poignees = list(poignees)[:POIGNEES_MAX]
        if source:
            self._consultations[source] = poignees
        self._derniere_consultation = poignees
        self._derniere_action = etat.id
        self._dernier_resultat = f"{len(poignees)} poignée(s)"
        suivant = self._transition(etat, "*")
        return suivant, Trace(tour, etat.id, etat.type, etat.id,
                              {"source": source},
                              resultat=self._dernier_resultat,
                              suivant=suivant, essai=essai)

    def _noeud_attente(self, etat, tour, essai):
        """Le monde parle. C'est ici — et seulement ici — qu'un cycle est légal."""
        reste = self.p.garde_fous.timeout_s
        recu = self.monde.attendre(etat, reste)
        if recu is PLUS_TARD:
            # Point sûr par excellence : on est entre deux nœuds, l'état est
            # une donnée, il n'y a rien d'autre à sauvegarder (§ L.2).
            return _ATTENDRE, Trace(tour, etat.id, etat.type,
                                    resultat="en attente du monde", essai=essai)
        if recu is None:
            suivant = _normaliser_sortie(etat.fallback)
            return suivant, Trace(tour, etat.id, etat.type,
                                  erreur="rien n'est venu", suivant=suivant,
                                  essai=essai)
        cle = str(recu.get("action") or "*")
        suivant = self._transition(etat, cle)
        self._dernier_resultat = str(recu.get("resultat", ""))[:300]
        return suivant, Trace(tour, etat.id, etat.type, cle, dict(recu),
                              resultat=self._dernier_resultat,
                              suivant=suivant, essai=essai)

    def _noeud_question(self, etat, tour, essai, erreur):
        """Gabarit (défaut) ou modèle. Puis on enchaîne — la réponse viendra
        d'un nœud « attente », c'est le cycle légal du graphe (§ N.1)."""
        if etat.mode_question == "modele":
            return self._noeud_decision(etat, tour, essai, erreur)
        # Le gabarit est une SÉQUENCE depuis la rotation : on prend la variante
        # du tour, comme les annonces d'étape, pour qu'une question posée
        # plusieurs fois ne soit pas la même syllabe à l'identique.
        n = self._passages.get(f"q:{etat.id}", 0)
        self._passages[f"q:{etat.id}"] = n + 1
        modele = (etat.gabarit[n % len(etat.gabarit)] if etat.gabarit
                  else etat.prompt)
        texte, _ = self._interpoler(modele, tour, essai, erreur)
        self.monde.demander(texte)
        suivant = self._transition(etat, "*")
        return suivant, Trace(tour, etat.id, etat.type, "question",
                              {"texte": texte}, suivant=suivant, essai=essai)

    def _noeud_decision(self, etat, tour, essai, erreur):
        """Le seul endroit où le modèle arbitre — sous la grammaire de l'état."""
        if self.modele is None:
            return None, Trace(tour, etat.id, etat.type,
                               erreur="aucun modèle affecté", essai=essai)
        try:
            gbnf = grammaire_pour(self._contexte(etat), pourquoi=self.pourquoi)
        except GrammaireInexprimable as e:
            return None, Trace(tour, etat.id, etat.type,
                               erreur=f"rien d'exprimable : {e}", essai=essai)

        systeme = "\n".join(x for x in (self.pile.fragments(),) if x)
        prompt, _ = self._interpoler(etat.prompt, tour, essai, erreur)
        brut = self.modele.appeler(systeme, prompt, gbnf=gbnf,
                                   max_tokens=280, temperature=0.0)
        if not accepte(gbnf, brut or ""):
            return None, Trace(tour, etat.id, etat.type,
                               erreur="sortie hors grammaire", essai=essai)
        directive = json.loads(brut)
        action = directive.get("outil", "")
        arguments = directive.get("arguments", {}) or {}

        # Un outil à débouché VOIX ne s'exécute pas : il se DIT. C'est
        # l'exception H.1, et la confondre avec un geste enverrait le texte
        # libre du modèle vers la table des actions — exactement la porte que
        # le § H.1 ferme.
        if OUTILS.get(action, {}).get("voix"):
            texte = str(arguments.get("texte", "")).strip()
            self.monde.demander(texte)
            self._derniere_action, self._dernier_resultat = action, texte
            suivant = self._transition(etat, action)
            return suivant, Trace(tour, etat.id, etat.type, action, arguments,
                                  resultat=texte, suivant=suivant, essai=essai)

        # Rejet SÉMANTIQUE : la grammaire garantit la syntaxe, pas la
        # pertinence. Le code peut refuser — et c'est le canal d'erreur.
        ok, resultat, _branche = _issue_execution(
            self.monde.executer(etat, action, arguments))
        if not ok:
            return None, Trace(tour, etat.id, etat.type, action, arguments,
                               erreur=resultat, essai=essai)
        self._derniere_action, self._dernier_resultat = action, resultat
        suivant = self._transition(etat, action)
        return suivant, Trace(tour, etat.id, etat.type, action, arguments,
                              resultat=resultat, suivant=suivant, essai=essai)

    # -- outillage -----------------------------------------------------------
    def _transition(self, etat: Etat, action: str) -> str:
        """Le modèle choisit une ACTION ; la table décide de l'état (§ B.5)."""
        cible = etat.transitions.get(action) or etat.transitions.get("*")
        if cible is None:
            cible = etat.fallback
        return _normaliser_sortie(cible)

    def _contexte(self, etat: Etat) -> Contexte:
        poignees = dict(self.monde.poignees())
        poignees.update(self._consultations)     # § J.2 : le tour suivant voit
        pieces = list(poignees.get("pieces", ())) + list(self.panier.poignees())
        poignees["pieces"] = pieces
        return Contexte(attendu=etat.attendu,
                        mode_outils=self.pile.outils(),
                        capacites_backend=self.monde.capacites_backend(),
                        outils_ui=self.monde.outils_ui(),
                        **{k: list(v) for k, v in poignees.items()
                           if k in ("pieces", "fichiers", "champs", "sujets",
                                    "evenements", "elements")})

    def _interpoler(self, gabarit: str, tour: int, essai: int, erreur: str):
        """Remplit le gabarit avec la palette + les variables de processus."""
        gf = self.p.garde_fous
        brut = dict(self.monde.variables())
        brut.update({
            "processus_id": self.p.id,
            "etat_courant": self._etat_en_cours or "",
            "tour_processus": tour,
            "tours_restants": max(0, gf.tours_max - tour),
            "action_precedente": self._derniere_action,
            "resultat_precedent": self._dernier_resultat,
            "erreur_precedente": erreur,
            "essai": essai,
        })
        # Le résultat d'une consultation revient par une variable DÉCLARÉE
        # (§ J.3). Lui donner un nom libre par plan rouvrirait la palette, et
        # « tout placeholder existe » cesserait d'être vérifiable à la douane.
        if self._derniere_consultation:
            brut["poignees_consultees"] = list(self._derniere_consultation)
        evt = (self.p.declencheur or {}).get("evenement", "prompt_utilisateur")
        valeurs, _ = mpal.remplir(evt, brut, processus=True)
        return mpal.assembler(gabarit, valeurs)

    _etat_en_cours = ""

    def _annoncer(self, etat: Etat):
        """§ K.2bis — la verbosité est un réglage, jamais une décision de modèle.

        La rotation est indexée sur le nombre de passages, pas tirée au sort :
        un rejeu du journal doit redonner exactement la même bande-son.
        """
        if not etat.gabarit or self.voix_etapes == "aucune":
            return
        if self.voix_etapes == "essentiel" and not etat.essentiel:
            return
        n = self._passages.get(etat.id, 0)
        self._passages[etat.id] = n + 1
        self.monde.dire(etat.gabarit[n % len(etat.gabarit)])

    # -- fins ----------------------------------------------------------------
    def _terminer(self, sortie: str, motif: str, tour: int) -> Issue:
        sortie = sortie if sortie in SORTIES else "SORTIE.abandon"
        if sortie != "SORTIE.succes":
            self.panier.oublier()
        self.pile.depiler()
        logger.info("🔧 %s → %s%s", self.p.id, sortie,
                    f" ({motif})" if motif else "")
        return Issue(sortie, motif, tour, tuple(self.journal),
                     note=self._note, processus=self.p.id)

    def _abandon(self, motif: str, tour: int) -> Issue:
        """Abandon propre : panier jeté, cadre dépilé, journal marqué (§ L.1)."""
        self.journal.append(Trace(tour, "—", "abandon", erreur=motif,
                                  suivant="SORTIE.abandon"))
        return self._terminer("SORTIE.abandon", motif, tour)

    def _sortie_defaut(self, motif: str, tour: int) -> Issue:
        cible = _normaliser_sortie(self.p.sortie_defaut)
        self.journal.append(Trace(tour, "—", "garde", erreur=motif,
                                  suivant=cible))
        return self._terminer(cible, motif, tour)

    def _geler(self, etat, tour, essai, debut, sur_place) -> Issue:
        """Suspension à un point sûr : l'état est GELÉ, pas détruit."""
        self._suspendre = False
        gel = Gel(etat=etat, tour=tour, essai=essai, debut=debut,
                  sur_place=sur_place, panier=self.panier,
                  journal=tuple(self.journal), motif="suspendu")
        logger.info("🔧 %s suspendu à « %s » (tour %d)", self.p.id, etat, tour)
        return Issue("SORTIE.abandon", "suspendu", tour, tuple(self.journal),
                     gel=gel, processus=self.p.id)


def reprendre(processus: Processus, monde: Monde, gel: Gel, modele=None,
              **kw) -> Issue:
    """Repart d'un gel — même plan, même panier, même journal.

    Rien de particulier à restaurer : c'est tout l'intérêt d'une FSM
    externalisée. Le cadre est repoussé, puisque le dépilage n'a lieu qu'aux
    vraies fins.
    """
    ex = Executeur(processus, monde, modele, **kw)
    ex.pile.pousser(Cadre(nom=processus.id))
    return ex.jouer(gel)
