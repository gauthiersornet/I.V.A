#!/usr/bin/env python3
"""
Self-test du copilote navigateur — hors ligne, sans modèle.

Ouvre une fixture HTML locale dans Edge (headless), énumère les éléments, et
vérifie que la désignation HEURISTIQUE (le pré-tri, sans micro-LLM) trouve les
bonnes cibles. C'est un test d'INTÉGRATION : il faut Edge (msedge), donc il ne
tourne pas en CI pure — mais il ne dépend ni du réseau ni d'un GGUF.

    python tests/browser_selftest.py [--channel chromium]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from browser_agent import BrowserAgent, designer

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)


def main():
    channel = "msedge"
    if "--channel" in sys.argv:
        channel = sys.argv[sys.argv.index("--channel") + 1]
    fixture = Path(__file__).resolve().parent / "fixtures" / "login.html"
    url = fixture.as_uri()

    print("=" * 72)
    print("COPILOTE NAVIGATEUR — self-test (hors ligne)")
    print("=" * 72)
    try:
        agent = BrowserAgent(channel=channel, headless=True)
    except Exception as e:                               # noqa: BLE001
        print(f"  navigateur indisponible ({e}) — test sauté.")
        return
    try:
        titre = agent.ouvrir(url)
        cas(f"la page s'ouvre ({titre!r})", titre == "Connexion — Démo")
        els = agent.elements()
        cas(f"les éléments interactifs sont relevés ({len(els)})", len(els) >= 9)

        par_sel = {e.selector: e for e in els}
        cas("le bouton porte un sélecteur data-testid stable",
            '[data-testid="submit-login"]' in par_sel)
        cas("les champs portent des sélecteurs d'id",
            "#user" in par_sel and "#pwd" in par_sel)

        # Désignation heuristique (llm=None) → doit viser juste.
        attendus = {
            "le bouton de connexion": "button",
            "champ mot de passe": "#pwd",
            "champ identifiant": "#user",
            "case se souvenir": "checkbox",
        }
        for desc, cible in attendus.items():
            el, _ = designer(agent, desc, llm=None)
            ok = el is not None and (el.selector == cible or el.role == cible)
            cas(f"« {desc} » → {el.role} « {el.name} »" if el else f"« {desc} » → aucun",
                ok, detail=(el.selector if el else "None"))
        # Le bouton de connexion, précisément :
        el, _ = designer(agent, "le bouton de connexion", llm=None)
        cas("« bouton de connexion » vise BIEN « Se connecter »",
            el is not None and el.name == "Se connecter", detail=el.name if el else "—")
    finally:
        agent.fermer()

    print("\n" + "=" * 72)
    if _echecs:
        print(f"{len(_echecs)} critère(s) en échec")
        sys.exit(1)
    print("SELF-TEST : tous les critères passent")
    print("OK")


if __name__ == "__main__":
    main()
