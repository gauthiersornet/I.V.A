#!/usr/bin/env python3
"""
Micro-processus « catch » — le micro-LLM fait le pont navigateur ↔ Copilot (§ K, P).

Deux sens, comme la doctrine les décrit (§ J.2 : réflexion en amont, action en
aval d'une réponse) :

  AMONT — rassembler ce dont Copilot a besoin pour cibler les éléments Playwright :
    l'inventaire DOM (handles + rôles + noms + sélecteurs stables), une CAPTURE
    ÉCRAN (pixels) et/ou une CAPTURE DE PAGE (HTML), puis envoyer le tout à
    Copilot avec la demande de l'utilisateur.

  AVAL — DÉTECTER les actions que Copilot propose. Copilot répond en langage
    naturel (voire en code) ; le micro-LLM en extrait une SÉQUENCE d'actions
    Playwright CONTRAINTE : chaque action ne peut référencer qu'un handle
    réellement présent (poignée, § H.2) et un verbe d'un ensemble fermé. Un
    sélecteur halluciné par Copilot est donc *inexprimable* dans la sortie du
    micro-LLM — l'ancrage est garanti par la grammaire, pas par la confiance.

Le backend Copilot (`copilot_playwright.CopilotEdgeLLM`) est INJECTÉ : le
micro-processus se teste hors ligne avec un Copilot factice scripté, et tourne
en vrai quand la session Edge est là.
"""

import json
import logging
import threading
from dataclasses import dataclass
from typing import Callable, List, Optional

from micro_grammaire import _CAR, accepte, verifier_gbnf
from browser_agent import Element

logger = logging.getLogger("browser_copilote")

# Verbes d'action Playwright que le micro-LLM peut détecter. Ensemble FERMÉ :
# tout le reste est inexprimable dans sa sortie.
VERBES = ("cliquer", "remplir", "naviguer", "verifier")
VALEUR_MAX = 120        # borne d'une valeur de saisie (spec, pas un roman)
ACTIONS_MAX = 20        # borne du nombre d'actions détectées d'un coup


@dataclass
class Action:
    """Une action Playwright ancrée sur un élément réel de la page."""
    faire: str                       # ∈ VERBES
    handle: str                      # ∈ handles énumérés
    valeur: str = ""
    element: Optional[Element] = None    # résolu depuis le handle

    def selector(self) -> str:
        return self.element.selector if self.element else ""

    def resume(self) -> str:
        cible = f"{self.element.role} « {self.element.name} »" if self.element \
            else self.handle
        v = f" ← « {self.valeur} »" if self.valeur else ""
        return f"{self.faire} {cible}{v}  ({self.selector()})"


# ----------------------------------------------------------------------------
# Grammaire d'une SÉQUENCE d'actions ancrées
# ----------------------------------------------------------------------------
def _lit(raw: str) -> str:
    return '"' + raw.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _alt(valeurs) -> str:
    return "(" + " | ".join(_lit(json.dumps(v, ensure_ascii=False))
                            for v in valeurs) + ")"


def grammaire_actions(handles: List[str]) -> str:
    """GBNF d'une liste `[{faire, element, valeur?}, …]`, handles ÉNUMÉRÉS.

    Le verbe est une alternance fermée ; l'élément est une alternance fermée sur
    les handles fournis ; « valeur » est bornée et facultative. Un handle absent
    de la liste ne peut pas apparaître — l'ancrage est structurel.
    """
    if not handles:
        raise ValueError("aucun handle à énumérer")
    lignes = [
        f'root ::= "[" ws ( action ( ws "," ws action ){{0,{ACTIONS_MAX - 1}}} )? ws "]"',
        'action ::= "{" ws "\\"faire\\"" ws ":" ws ' + _alt(VERBES) +
        ' ws "," ws "\\"element\\"" ws ":" ws ' + _alt(handles) +
        ' ( ws "," ws "\\"valeur\\"" ws ":" ws valeur )? ws "}"',
        f'valeur ::= "\\"" ( {_CAR} ){{0,{VALEUR_MAX}}} "\\""',
        r'ws ::= [ \t\n]{0,4}',
    ]
    texte = "\n".join(lignes) + "\n"
    verifier_gbnf(texte)
    return texte


_SYSTEME_DETECT = (
    "On te donne : la demande de l'utilisateur, la réponse de Copilot (un plan "
    "en langage naturel), et la liste des éléments RÉELS de la page (handle → "
    "rôle « nom »). Extrais la SÉQUENCE d'actions Playwright qui réalise la "
    "demande, dans l'ordre. Chaque action ne référence QUE l'un des handles "
    "listés ; « remplir » porte une « valeur ». N'invente aucun élément, ne "
    "déborde pas de la demande. Renvoie la liste JSON, vide si rien à faire.")


def _inventaire(elements: List[Element]) -> str:
    return "\n".join(f"{e.handle} : {e.role} « {e.name} »" for e in elements)


@dataclass
class Detection:
    """Le résultat d'une détection : des actions, OU une erreur qui redescend.

    Le routage ne dégrade jamais en silence (§ F.5) : si le micro-LLM se plante
    (indisponible, sortie hors grammaire, illisible), `erreur` est renseignée et
    remonte au cerveau principal. Une liste vide SANS erreur est légitime :
    Copilot n'a rien proposé à faire.
    """
    actions: List[Action]
    erreur: str = ""


def detecter_actions(demande: str, reponse_copilote: str,
                     elements: List[Element], modele,
                     essais_max: int = 2) -> Detection:
    """Le micro-LLM extrait la séquence d'actions, ANCRÉE sur les handles réels.

    Canal d'erreur (§ B.6) : si le micro-LLM se plante (sortie tronquée donc
    illisible), l'erreur REDESCEND AU MICRO-LLM — on le re-sollicite avec
    `erreur_precedente` renseignée, en nombre borné. À T=0, re-poser à
    l'identique redonnerait la même erreur : c'est cette variable, et elle
    seule, qui rend le réessai porteur d'information. L'erreur ne remonte PAS
    au cerveau principal ; épuisés les essais, on rend une Detection en échec.
    """
    if modele is None:
        return Detection([], "")                  # détection non demandée
    if not getattr(modele, "available", False):
        return Detection([], "micro-LLM indisponible")
    if not elements:
        return Detection([], "")                  # rien à cibler sur la page

    par_handle = {e.handle: e for e in elements}
    gbnf = grammaire_actions(list(par_handle))
    base = (f"Demande : {demande}\n\nRéponse de Copilot :\n{reponse_copilote}"
            f"\n\nÉléments de la page :\n{_inventaire(elements)}")

    erreur_precedente = ""
    for essai in range(1, essais_max + 1):
        prompt = base if not erreur_precedente else (
            f"{base}\n\n[Ton essai précédent a échoué : {erreur_precedente}. "
            f"Recommence et corrige (essai {essai}/{essais_max}).]")
        brut = modele.appeler(_SYSTEME_DETECT, prompt, gbnf=gbnf,
                              max_tokens=400, temperature=0.0)
        if not accepte(gbnf, brut):
            erreur_precedente = "sortie hors grammaire"
            continue
        try:
            liste = json.loads(brut)
        except ValueError:
            # Grammaire valide mais JSON incomplet = génération tronquée (§ B.6).
            erreur_precedente = "sortie tronquée, JSON incomplet"
            continue
        actions = [Action(faire=a["faire"], handle=a["element"],
                          valeur=a.get("valeur", ""),
                          element=par_handle[a["element"]])
                   for a in liste if a.get("element") in par_handle]
        return Detection(actions, "")

    logger.warning(f"détection : micro-LLM en échec après {essais_max} essais "
                   f"({erreur_precedente}).")
    return Detection([], f"micro-LLM en échec après {essais_max} essais : "
                     f"{erreur_precedente}")


# ----------------------------------------------------------------------------
# Le micro-processus complet : rassembler → envoyer → détecter
# ----------------------------------------------------------------------------
@dataclass
class ResultatCatch:
    demande: str
    inventaire: str
    pieces_jointes: List[str]
    reponse_copilote: str
    actions: List[Action]
    erreur: str = ""            # renseignée si le routage a échoué (fail-loud)


def _message_pour_copilote(demande: str, inventaire: str) -> str:
    return (
        "Tu aides à construire une automatisation Playwright. Voici les éléments "
        "interactifs réels d'une page web (identifiant interne → rôle « nom »), "
        "plus une capture d'écran et le HTML de la page en pièces jointes.\n\n"
        f"Éléments :\n{inventaire}\n\n"
        f"Demande : {demande}\n\n"
        "Décris la séquence d'actions Playwright (cliquer / remplir / naviguer) "
        "en te référant aux éléments listés, dans l'ordre.")


def catch(agent, demande: str, copilote=None, micro_llm=None,
          captures=True, dossier=None, web_privacy: str = "off") -> ResultatCatch:
    """Rassemble le contexte, l'envoie à Copilot, détecte les actions ancrées.

    `copilote` : un CopilotEdgeLLM (ou tout objet `queue_files`/`stream`). Absent,
    on n'appelle pas le cloud — utile pour préparer/inspecter le payload seul.
    `web_privacy` : cf. Config.local_web_privacy. « off » = envoi tel quel (Copilot
    RGPD-compliant). Toute autre valeur exige une anonymisation NON IMPLÉMENTÉE →
    fail-closed : on ne transmet rien. Le micro-LLM ne voit jamais ce contenu.
    """
    from pathlib import Path
    elements = agent.elements()
    inventaire = _inventaire(elements)

    if web_privacy != "off":
        return ResultatCatch(
            demande, inventaire, [], "", [],
            f"anonymisation web « {web_privacy} » non implémentée — "
            f"envoi à Copilot refusé (fail-closed)")

    dossier = Path(dossier) if dossier else agent_dossier_defaut()
    dossier.mkdir(parents=True, exist_ok=True)
    pieces = []
    if captures:
        pieces.append(agent.capture_ecran(str(dossier / "page.png")))
        pieces.append(agent.capture_page(str(dossier / "page.html")))

    reponse = ""
    if copilote is not None:
        if pieces:
            copilote.queue_files(pieces)
        reponse = "".join(copilote.stream(
            _message_pour_copilote(demande, inventaire)))

    det = detecter_actions(demande, reponse, elements, micro_llm)
    return ResultatCatch(demande, inventaire, pieces, reponse,
                         det.actions, det.erreur)


def agent_dossier_defaut():
    from pathlib import Path
    d = Path(__file__).parent / "browser_files" / "catch"
    return d


def rejouer(agent, actions: List[Action]) -> List[str]:
    """Exécute les actions détectées sur le navigateur (pour vérifier la spec)."""
    journal = []
    for a in actions:
        try:
            if a.faire == "cliquer":
                agent.cliquer(a.selector())
            elif a.faire == "remplir":
                agent.remplir(a.selector(), a.valeur)
            elif a.faire == "naviguer" and a.element and a.element.href:
                agent.ouvrir(a.element.href)
            journal.append(f"✓ {a.resume()}")
        except Exception as e:                    # noqa: BLE001
            journal.append(f"✗ {a.resume()} — {e}")
    return journal


# ----------------------------------------------------------------------------
# Copilot FACTICE — pour tester le micro-processus hors ligne
# ----------------------------------------------------------------------------
class CopiloteFactice:
    """Rejoue une réponse scriptée ; enregistre les fichiers « joints »."""

    def __init__(self, reponse: str):
        self.reponse = reponse
        self.joints: List[str] = []

    def queue_files(self, paths):
        self.joints.extend(paths)

    def stream(self, user_text: str):
        self._dernier_message = user_text
        for phrase in self.reponse.split(". "):
            yield phrase + (". " if not phrase.endswith(".") else "")


# ----------------------------------------------------------------------------
# Cycle de vie : le micro-processus est ACCROCHÉ à son navigateur
# ----------------------------------------------------------------------------
class SessionNavigateur:
    """Un micro-processus navigateur — sa vie est celle de son Playwright.

    Fournit les verbes utiles (catch…) tant que la session est active ; les
    refuse dès qu'elle est close. `agent` peut être un vrai `BrowserAgent` ou
    tout objet exposant `on_close`, `est_actif`, `fermer`.
    """

    def __init__(self, agent, nom: str = "navigateur"):
        self.agent = agent
        self.nom = nom

    @property
    def actif(self) -> bool:
        return self.agent.est_actif()

    def catch(self, demande: str, copilote=None, micro_llm=None, **kw):
        if not self.actif:
            raise RuntimeError(f"micro-processus « {self.nom} » clos.")
        return catch(self.agent, demande, copilote, micro_llm, **kw)

    def fermer(self):
        self.agent.fermer()


class GestionnaireFocus:
    """Pile de focus des micro-processus (§ L : ordre de focus, IRQ à venir).

    Pour l'instant, la règle est : UN SEUL actif à la fois (le sommet), sauf
    interruptions. Mais la structure est déjà une PILE, ce qui porte gratuitement
    la sémantique demandée — « le courant se termine → on bascule sur le
    précédent ». Chaque fermeture REMONTE au cerveau principal via `remonter`.

    L'arbitrage multi-processus par le micro-LLM (choisir lequel considérer selon
    les critères d'activation ou la demande) se posera par-dessus, sans refonte.
    """

    def __init__(self, remonter: Optional[Callable[[str], None]] = None):
        self.pile: List[SessionNavigateur] = []
        self.remonter = remonter or (lambda m: logger.info(m))
        self._verrou = threading.Lock()

    @property
    def actif(self) -> Optional[SessionNavigateur]:
        with self._verrou:
            return self.pile[-1] if self.pile else None

    def pousser(self, session: SessionNavigateur) -> SessionNavigateur:
        """Ouvre un micro-processus et lui donne le focus."""
        with self._verrou:
            self.pile.append(session)
        # Accroche la fin de vie : navigateur fermé → on dépile et on remonte.
        session.agent.on_close(
            lambda raison, s=session: self._sur_fermeture(s, raison))
        self.remonter(f"[focus → « {session.nom} »] micro-processus navigateur "
                      f"ouvert ({len(self.pile)} en pile).")
        return session

    def _sur_fermeture(self, session: SessionNavigateur, raison: str):
        with self._verrou:
            if session in self.pile:
                self.pile.remove(session)
            suivant = self.pile[-1] if self.pile else None
        if suivant is not None:
            self.remonter(f"[micro-processus « {session.nom} » clos : {raison}] "
                          f"→ retour au focus « {suivant.nom} ».")
        else:
            self.remonter(f"[micro-processus « {session.nom} » clos : {raison}] "
                          "→ plus aucun micro-processus actif.")

    def liste(self) -> List[dict]:
        """Les micro-processus ouverts, sommet en tête — matière à énumérer en
        poignées quand le micro-LLM devra ARBITRER lequel considérer."""
        with self._verrou:
            haut = self.pile[-1] if self.pile else None
            return [{"nom": s.nom, "actif": s is haut, "vivant": s.actif}
                    for s in reversed(self.pile)]

    def basculer(self, nom: str) -> Optional[SessionNavigateur]:
        """Donne le focus à un autre contexte déjà ouvert (par son nom).

        Le futur arbitrage du micro-LLM s'appuiera là-dessus : il privilégie
        l'actif, mais peut basculer si la demande de l'utilisateur vise un autre
        contexte. Pour l'instant, simple remontée de pile explicite.
        """
        with self._verrou:
            cible = next((s for s in self.pile if s.nom == nom and s.actif), None)
            if cible is None:
                return None
            self.pile.remove(cible)
            self.pile.append(cible)
        self.remonter(f"[focus → « {nom} »] bascule de contexte.")
        return cible

    def fermer_tout(self):
        for s in list(reversed(self.pile)):
            s.fermer()


def ouvrir_navigateur(gestion: GestionnaireFocus, url: Optional[str] = None,
                      nom: str = "navigateur", channel: str = "msedge",
                      headless: bool = False) -> SessionNavigateur:
    """L'utilisateur demande un navigateur → on lance un micro-processus Playwright
    et on l'accroche à la pile de focus. C'est le point d'entrée que le micro-LLM
    déclenchera (directive « ouvrir navigateur »)."""
    from browser_agent import BrowserAgent
    agent = BrowserAgent(channel=channel, headless=headless)
    if url:
        agent.ouvrir(url)
    return gestion.pousser(SessionNavigateur(agent, nom))
