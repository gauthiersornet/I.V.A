#!/usr/bin/env python3
"""
Self-test du micro-processus « catch » (navigateur ↔ Copilot).

Partie 1 — PURE (ni navigateur ni réseau ni modèle) : la grammaire d'actions
ancre les handles ; une action hallucinée est INEXPRIMABLE ; la détection ne
croit rien qui déborde de la grammaire.

Partie 2 — INTÉGRATION (Edge requis, hors ligne) : sur la fixture, `catch`
rassemble l'inventaire + les captures et détecte des actions ANCRÉES sur les
vrais éléments, avec un Copilot factice scripté.

    python tests/browser_copilote_selftest.py [--gguf]
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from browser_agent import Element
from browser_copilote import (Action, CopiloteFactice, catch, detecter_actions,
                              grammaire_actions)
from micro_grammaire import accepte

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)


def liste(actions):
    return json.dumps(actions, ensure_ascii=False, separators=(",", ":"))


class FauxMicro:
    """Modèle qui renvoie une sortie fixée — pour éprouver la détection."""
    def __init__(self, sortie, available=True):
        self.sortie = sortie
        self.available = available

    def appeler(self, systeme, prompt, gbnf=None, **kw):
        return self.sortie


class MicroDepuisInventaire:
    """Faux modèle réaliste : lit l'inventaire du prompt et ancre une réponse.

    Il simule ce que ferait un vrai micro-LLM sur une page de connexion, mais de
    façon déterministe — en retrouvant les handles par leur nom dans le prompt.
    """
    available = True

    def appeler(self, systeme, prompt, gbnf=None, **kw):
        inv = {}
        for ligne in prompt.splitlines():
            if " : " in ligne and ligne.startswith("el_"):
                h, _, reste = ligne.partition(" : ")
                inv[h.strip()] = reste.lower()

        def trouver(*cles):
            for h, desc in inv.items():
                if any(c in desc for c in cles):
                    return h
            return None
        actions = []
        ident = trouver("identifiant")
        mdp = trouver("mot de passe")
        bouton = trouver("connecter")
        if ident:
            actions.append({"faire": "remplir", "element": ident, "valeur": "jdupont"})
        if mdp:
            actions.append({"faire": "remplir", "element": mdp, "valeur": "secret"})
        if bouton:
            actions.append({"faire": "cliquer", "element": bouton})
        return liste(actions)


print("=" * 72)
print("MICRO-PROCESSUS « CATCH » — self-test")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) la grammaire d'actions ANCRE les handles (pur) ---")
handles = ["el_1", "el_2", "el_3"]
g = grammaire_actions(handles)
bon = liste([{"faire": "remplir", "element": "el_1", "valeur": "jdupont"},
             {"faire": "cliquer", "element": "el_3"}])
cas("une séquence d'actions ancrées est acceptée", accepte(g, bon))
cas("une liste VIDE est acceptée (rien à faire)", accepte(g, "[]"))
halluc = liste([{"faire": "cliquer", "element": "el_99"}])
cas("un handle NON listé est inexprimable", not accepte(g, halluc))
verbe = liste([{"faire": "supprimer", "element": "el_1"}])
cas("un verbe hors ensemble fermé est inexprimable", not accepte(g, verbe))

print("\n--- 2) la détection n'ancre que le réel, ne croit rien de débordant ---")
els = [Element("el_1", "textbox", "Identifiant", "#user"),
       Element("el_2", "textbox", "Mot de passe", "#pwd"),
       Element("el_3", "button", "Se connecter", "[data-testid=submit]")]
det = detecter_actions("connecte-toi", "Remplis l'identifiant puis le mot de "
                       "passe et clique sur Se connecter.",
                       els, FauxMicro(bon))
cas("les actions détectées sont bien 2", len(det.actions) == 2,
    detail=str(len(det.actions)))
cas("chaque action est résolue sur un vrai élément",
    all(a.element is not None for a in det.actions))
cas("le sélecteur remonte de l'élément, pas du modèle",
    det.actions[0].selector() == "#user")
horsg = detecter_actions("x", "y", els, FauxMicro(halluc), essais_max=2)
cas("hors grammaire ⇒ AUCUNE action, et l'erreur redescend au micro-LLM",
    not horsg.actions and bool(horsg.erreur), detail=horsg.erreur)

# ---------------------------------------------------------------------------
print("\n--- 3) intégration : catch() bout en bout sur la fixture (Edge) ---")
fixture = (Path(__file__).resolve().parent / "fixtures" / "login.html").as_uri()
try:
    from browser_agent import BrowserAgent
    agent = BrowserAgent(channel="msedge", headless=True)
except Exception as e:                                   # noqa: BLE001
    print(f"    navigateur indisponible ({e}) — intégration sautée.")
    agent = None

if agent is not None:
    try:
        agent.ouvrir(fixture)
        if "--gguf" in sys.argv:
            from browser_agent import _charger_micro_llm
            micro = _charger_micro_llm()
        else:
            micro = MicroDepuisInventaire()
        copilote = CopiloteFactice(
            "Pour se connecter, remplis le champ Identifiant, puis le champ Mot "
            "de passe, et enfin clique sur le bouton Se connecter.")
        dossier = Path(__file__).resolve().parent.parent / "browser_files" / "catch"
        r = catch(agent, "connecte-moi à mon compte", copilote=copilote,
                  micro_llm=micro, captures=True, dossier=dossier)

        cas("l'inventaire des éléments est bien constitué", bool(r.inventaire))
        cas("une capture écran et une capture de page sont produites",
            len(r.pieces_jointes) == 2 and all(Path(p).exists() for p in r.pieces_jointes),
            detail=str(r.pieces_jointes))
        cas("Copilot a bien reçu les pièces jointes", len(copilote.joints) == 2)
        cas("des actions sont détectées", len(r.actions) >= 1, detail=str(len(r.actions)))
        cas("TOUTES les actions sont ancrées sur des éléments réels",
            all(a.element is not None for a in r.actions))
        for a in r.actions:
            print("      → " + a.resume())
        noms = [a.element.name for a in r.actions if a.element]
        cas("la séquence vise bien identifiant / mot de passe / connexion",
            any("Identifiant" in n for n in noms)
            and any("connecter" in n.lower() for n in noms), detail=str(noms))
    finally:
        agent.fermer()

print("\n" + "=" * 72)
if _echecs:
    print(f"{len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("CATCH : tous les critères passent")
print("OK")
