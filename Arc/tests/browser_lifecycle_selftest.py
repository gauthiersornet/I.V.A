#!/usr/bin/env python3
"""
Self-test du CYCLE DE VIE des micro-processus navigateur.

Partie A — PURE : la pile de focus. Un seul actif à la fois (le sommet) ; quand
le courant se ferme, on bascule sur le précédent ; chaque fermeture REMONTE au
cerveau principal.

Partie B — INTÉGRATION (Edge) : fermer le navigateur « à la main » clôt le
micro-processus (le moniteur le détecte) et l'info remonte.

    python tests/browser_lifecycle_selftest.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from browser_copilote import GestionnaireFocus, SessionNavigateur

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)


class FauxAgent:
    """Imite le contrat de cycle de vie de BrowserAgent, sans navigateur."""
    def __init__(self):
        self._closed = False
        self._cbs = []
        self.raison_fin = ""

    def on_close(self, cb):
        self._cbs.append(cb)
        if self._closed:
            cb(self.raison_fin)

    def est_actif(self):
        return not self._closed

    def _fire(self, raison):
        if self._closed:
            return
        self._closed = True
        self.raison_fin = raison
        for cb in list(self._cbs):
            cb(raison)

    def fermer(self, raison="fermeture demandée"):
        self._fire(raison)

    def simuler_fermeture_externe(self):
        self._fire("navigateur fermé par l'utilisateur")


print("=" * 72)
print("CYCLE DE VIE DES MICRO-PROCESSUS — self-test")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- A) la pile de focus (pur) ---")
messages = []
gestion = GestionnaireFocus(remonter=messages.append)

a = gestion.pousser(SessionNavigateur(FauxAgent(), "site-A"))
b = gestion.pousser(SessionNavigateur(FauxAgent(), "site-B"))
cas("le dernier ouvert a le focus", gestion.actif is b)
cas("l'ouverture remonte au principal", any("site-B" in m for m in messages))

# Le courant (B) se ferme → on bascule sur le précédent (A).
b.agent.simuler_fermeture_externe()
cas("fermer le courant fait basculer sur le précédent", gestion.actif is a)
cas("…et la bascule est annoncée au principal",
    any("site-A" in m and "site-B" in m for m in messages),
    detail=messages[-1])

# On ferme le dernier (A) volontairement → plus rien.
a.fermer()
cas("fermer le dernier ⇒ plus aucun focus", gestion.actif is None)
cas("…et le principal l'apprend",
    any("plus aucun" in m for m in messages), detail=messages[-1])

# ---------------------------------------------------------------------------
print("\n--- B) détection réelle de fermeture navigateur (Edge) ---")
fixture = (Path(__file__).resolve().parent / "fixtures" / "login.html").as_uri()
try:
    from browser_agent import BrowserAgent
    agent = BrowserAgent(channel="msedge", headless=True)
except Exception as e:                                   # noqa: BLE001
    print(f"    navigateur indisponible ({e}) — intégration sautée.")
    agent = None

if agent is not None:
    agent.ouvrir(fixture)
    recu = []
    g2 = GestionnaireFocus(remonter=recu.append)
    g2.pousser(SessionNavigateur(agent, "cible"))

    # Ferme le navigateur SANS passer par fermer() : simule l'utilisateur qui
    # ferme la fenêtre. Le moniteur doit le détecter et clôturer le processus.
    agent._call(lambda page: page.context.browser.close())
    detecte = agent.closed.wait(timeout=10)
    cas("la fermeture externe est DÉTECTÉE par le moniteur", detecte)
    cas("…avec la bonne raison (utilisateur)",
        "utilisateur" in agent.raison_fin, detail=agent.raison_fin)
    cas("le micro-processus n'est plus actif", not agent.est_actif())
    cas("l'info est REMONTÉE au principal",
        any("clos" in m for m in recu), detail=str(recu[-1:]))
    cas("la pile est vide après fermeture", g2.actif is None)

print("\n" + "=" * 72)
if _echecs:
    print(f"{len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("CYCLE DE VIE : tous les critères passent")
print("OK")
