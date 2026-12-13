#!/usr/bin/env python3
"""REGARDER la console Copilot, au lieu de deviner ses sélecteurs. § 7.2.

Deux erreurs se ressemblent et ne se corrigent pas au même endroit :

  • « aucun bouton de conversation temporaire trouvé » et « aucune zone de
    saisie trouvée » quand on n'est **pas connecté** — la page est celle de
    l'ouverture de session, et il n'y a rien à y trouver ;
  • les mêmes deux erreurs quand la page a **changé** — on est bien dans la
    conversation, et ce sont nos sélecteurs qui sont périmés.

Rien dans le message ne les distingue, et l'on peut passer une journée à
recalibrer des sélecteurs pour une page qui demandait un mot de passe. Cet
outil ouvre la console **en fenêtre**, avec le profil réglé, et DIT où l'on
est : l'adresse, le titre, et ce qu'il trouve de chacun de nos sélecteurs.

Il ne modifie rien, n'envoie rien, et ne touche pas à la configuration. Si la
page demande une connexion, on la fait à la main dans la fenêtre — le profil
Edge la retient, et l'application la retrouvera.

    python outils/inspecter_copilot.py            (attend 120 s)
    python outils/inspecter_copilot.py 300        (attend 5 min)
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                             # noqa: BLE001
    pass

from AIConnector.copilot import console as cs
from core import config as cf

logging.basicConfig(level=logging.INFO, format="%(message)s",
                    stream=sys.stdout)

# Ce qu'on cherche, et pourquoi. Les trois familles qui font échouer un tour.
CIBLES = {
    "zone de saisie": cs.SAISIE,
    "réponse de l'assistant": cs.REPONSE,
}


def main(attente: float = 120.0) -> int:
    config = cf.charger(RACINE / "config.json", RACINE)
    profil = config.lire("ai.copilot.config.profil",
                         "profils_navigateur/copilot")
    compte = str(config.lire("ai.copilot.config.compte", "") or "")
    chemin = RACINE / str(profil)
    print(f"profil : {chemin}")
    print(f"compte : {compte or '(aucun réglé)'}")
    print("La fenêtre s'ouvre. Si Microsoft demande une connexion, FAIS-LA "
          "dans la fenêtre :\nle profil la retiendra, et l'application la "
          "retrouvera au prochain démarrage.\n")

    # **En fenêtre, toujours.** C'est tout l'objet de cet outil : sans la voir,
    # on ne peut pas distinguer une page de connexion d'une page changée.
    console = cs.Console(profil=chemin, compte=compte, visible=True)
    ok, motif = console.ouvrir()
    print(f"ouverture : {motif}")
    if not ok:
        return 1

    fin = time.time() + attente
    dernier = None
    try:
        while time.time() < fin:
            etat = console.sur(_relever, delai=20.0)
            if etat != dernier:
                _montrer(etat)
                dernier = etat
            if etat["saisie"] and etat["temporaire"]:
                print("\n✓ La console est prête : zone de saisie ET bouton de "
                      "conversation temporaire trouvés.")
                print("  Tu peux fermer cette fenêtre et relancer "
                      "l'application.")
                return 0
            time.sleep(2.0)
        print("\n⏳ Délai écoulé. Ce qui manque est listé ci-dessus.")
        return 2
    finally:
        console.fermer()


def _relever(page) -> dict:
    """Ce qu'on voit de la page, SANS y toucher. Un relevé, pas un geste."""
    etat = {"adresse": page.url, "titre": (page.title() or "")[:70],
            "saisie": "", "temporaire": "", "reponses": 0, "trouves": {}}
    for nom, selecteurs in CIBLES.items():
        for sel in selecteurs:
            try:
                n = page.locator(sel).count()
            except Exception:                                 # noqa: BLE001
                n = 0
            if n:
                etat["trouves"].setdefault(nom, []).append(f"{sel} ×{n}")
    for sel in cs.SAISIE:
        try:
            if page.locator(sel).count():
                etat["saisie"] = sel
                break
        except Exception:                                     # noqa: BLE001
            pass
    for libelle in cs.TEMPORAIRE:
        try:
            if page.locator(f'[aria-label="{libelle}"]').count():
                etat["temporaire"] = libelle
                break
        except Exception:                                     # noqa: BLE001
            pass
    # Les CANDIDATS, quand rien de connu ne marche : de quoi recalibrer sans
    # ouvrir les outils de développement. Un sélecteur se corrige dans
    # `AIConnector/copilot/console.py`, en tête, et nulle part ailleurs.
    if not etat["saisie"]:
        try:
            etat["candidats"] = page.evaluate(_JS_CANDIDATS)
        except Exception as e:                                # noqa: BLE001
            etat["candidats"] = [f"(relevé impossible : {e})"]
    return etat


_JS_CANDIDATS = """
() => {
  const out = [];
  for (const el of document.querySelectorAll(
        'textarea, div[contenteditable="true"], input[type="text"]')) {
    const a = [el.tagName.toLowerCase()];
    for (const n of ['data-testid', 'id', 'name', 'aria-label',
                     'placeholder', 'role']) {
      const v = el.getAttribute(n);
      if (v) a.push(`${n}="${v}"`);
    }
    out.push(a.join(' '));
  }
  return out.slice(0, 12);
}
"""


def _montrer(etat: dict) -> None:
    print("-" * 72)
    print(f"adresse : {etat['adresse']}")
    print(f"titre   : {etat['titre']}")
    connexion = any(m in etat["adresse"].lower()
                    for m in ("login", "signin", "sign-in", "oauth"))
    if connexion:
        # LE CAS QU'ON CONFOND AVEC UNE PAGE CHANGÉE. On le nomme, sinon on
        # recalibre des sélecteurs pour une page qui demande un mot de passe.
        print("→ C'est la page de CONNEXION. Ce n'est pas un sélecteur "
              "périmé : connecte-toi dans la fenêtre.")
        return
    print(f"zone de saisie          : {etat['saisie'] or '❌ AUCUNE'}")
    print(f"conversation temporaire : {etat['temporaire'] or '❌ AUCUNE'}")
    for nom, trouves in etat.get("trouves", {}).items():
        print(f"  {nom} : {', '.join(trouves)}")
    for ligne in etat.get("candidats", []) or []:
        print(f"  candidat : {ligne}")
    if etat.get("candidats"):
        print("→ La page a CHANGÉ. Reporte le bon sélecteur en tête de "
              "`AIConnector/copilot/console.py` (SAISIE).")


if __name__ == "__main__":
    raise SystemExit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 120.0))
