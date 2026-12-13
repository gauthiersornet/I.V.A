#!/usr/bin/env python3
"""
Acceptation de la CONSOLE COPILOT — étage 18. Aucun navigateur, aucun réseau.

Trois mécanismes câblés après avoir éprouvé la vraie console le 6 août 2026, et
qui ne peuvent pas se vérifier en conditions réelles à chaque exécution : le
relevé des modes de réponse, la calibration de la voie d'appel, et le nommage
des fichiers annoncé dans la consigne d'ouverture.

Ce banc fige ce que l'épreuve a établi. Les faits mesurés qu'il protège :

  • le dépôt de fichiers de M365 accepte « .json » et REFUSE « .mcp » seul —
    d'où « .mcp.json » pour les contrats et « .call.json » pour les appels.
    Un catalogue nommé « .mcp » était rejeté par l'interface avant même
    d'arriver, avec « fichier non pris en charge » ;
  • la consigne doit nommer les fichiers RÉELLEMENT joints. Une lecture
    parallèle du catalogue avait divergé : la table annonçait
    « outils-l'application.mcp.json » quand le fichier s'appelait
    « outils-application.mcp.json ». On demandait à Copilot de nommer d'après
    un fichier inexistant, et il inventait ;
  • la calibration doit être SANS EFFET DE BORD, sinon on ne peut pas la
    lancer à chaque ouverture de session.

    python tests/etage18_console_copilot.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_relais as cr
import copilot_mcp as cm
import copilot_catalogue as cc
import copilot_playwright as cp

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


class FauxLLM:
    """Un Copilot scripté. Le navigateur est hors sujet ici.

    Deux leviers, parce qu'il y a deux canaux : `brut` porte le TEXTE de la
    réponse — là où vit la ligne entre marqueurs, et là où la calibration
    regarde d'abord — et `reponse_html` porte le rendu, où vivent les liens de
    téléchargement du canal de repli.

    `brut` se lit sur le texte non filtré : le filtre de parole retire
    justement la zone marquée pour ne pas la prononcer, et l'y chercher serait
    la chercher là où on vient de l'effacer.
    """

    def __init__(self, reponse_html=""):
        self.reponse_html = reponse_html
        self.brut = ""
        self.fichiers = []
        self.messages = []

    @property
    def last_raw(self):
        return self.brut

    def queue_files(self, chemins):
        self.fichiers.extend(chemins)

    def stream(self, texte):
        self.messages.append(texte)
        return iter(["ok."])

    def last_reply_html(self):
        return self.reponse_html


def lien(nom):
    """Un livrable tel que la console le rend vraiment : un blob + `download`."""
    return (f'<p>Voici le fichier.</p><a download="{nom}" '
            f'href="blob:https://m365.cloud.microsoft/abc-123">Télécharger</a>')


print("=" * 72)
print("CONSOLE COPILOT — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Les extensions, telles que la plateforme les accepte —")
# Mesuré sur l'attribut `accept` du champ de dépôt de la console : la liste
# contient « .json » et pas « .mcp ». Ce n'est pas notre choix, c'est le sien.
egal("l'invocation se termine par « .json »",
     cm.EXT_APPEL.endswith(".json"), True)
cas("… tout en restant marquée « .call »", ".call" in cm.EXT_APPEL)
cas("… et distincte du contrat « .mcp »", ".mcp" not in cm.EXT_APPEL)
cas("un « .call » nu reste reconnu à la lecture",
    ".call" in cm.EXTS_APPEL,
    detail="mieux vaut lire un appel mal nommé que le jeter")

# ----------------------------------------------------------------------------
print("\n— La consigne nomme les fichiers RÉELLEMENT joints —")
cat = cc.catalogue()
with tempfile.TemporaryDirectory() as tmp:
    ecrits = [Path(c).name for c in cr.ecrire_catalogue(cat, tmp)]
texte = cr.consigne_ouverture(cat)
cas("chaque fichier écrit est cité dans la consigne",
    all(n in texte for n in ecrits), detail=str(ecrits))
for nom in ecrits:
    attendu = nom.replace(".mcp.json", ".call.json")
    cas(f"… et « {nom} » a son appel « {attendu} »", attendu in texte)
cas("aucune apostrophe parasite dans les noms annoncés",
    "outils-l'" not in texte,
    detail="la table annonçait « outils-l'application.mcp.json »")
# Le nommage reste ANNONCÉ parce que le fichier reste un repli reconnu —
# Copilot en produit parfois de lui-même. Mais il n'est plus DEMANDÉ : mesuré
# le 7 août 2026, la ligne entre marqueurs coûte 11 à 16 s par tour contre 21 s
# pour le fichier, sans dépendre d'une obéissance sur un nom.
cas("le fichier n'est plus la voie demandée",
    texte.index("TOOLCALL") < texte.index("TÉLÉCHARGEABLE"),
    detail="la ligne d'abord, le fichier en repli")
cas("… et la consigne le dit franchement",
    "plus rapide" in texte and "celle que j'attends" in texte)

# ----------------------------------------------------------------------------
print("\n— La calibration —")
attendu = "outils-calibration.call.json"

# LA VOIE ÉPROUVÉE EST CELLE QU'ON EMPLOIE. Calibrer un canal qu'on n'utilise
# plus ne dit rien de celui qu'on utilise : la forme du contrôle doit
# ressembler à l'usage. On vérifie donc d'abord la ligne entre marqueurs.
with tempfile.TemporaryDirectory() as tmp:
    llm = FauxLLM("")
    llm.brut = ('<<<TOOLCALL{"jsonrpc":"2.0","id":1,"method":"tools/call",'
                '"params":{"name":"%s","arguments":{}}}TOOLCALL>>> Voilà.'
                % cr.OUTIL_CALIBRATION)
    ok, motif = cr.calibrer(llm, tmp)
    cas("une LIGNE entre marqueurs vaut voie vérifiée", ok, detail=motif)
    cas("… et le compte rendu nomme la ligne", "marqueurs" in motif,
        detail=motif)
    cas("… en confirmant l'action désignée", cr.OUTIL_CALIBRATION in motif,
        detail=motif)

with tempfile.TemporaryDirectory() as tmp:
    llm = FauxLLM("")
    llm.brut = ('<<<TOOLCALL{"jsonrpc":"2.0","id":1,"method":"tools/call",'
                '"params":{"name":"navigateur.page","arguments":{}}}TOOLCALL>>>')
    ok, motif = cr.calibrer(llm, tmp)
    cas("une ligne qui désigne AUTRE CHOSE reste une voie qui marche", ok,
        detail=motif)
    cas("… mais l'écart est dit", "au lieu de" in motif, detail=motif)

with tempfile.TemporaryDirectory() as tmp:
    llm = FauxLLM(lien(attendu))
    ok, motif = cr.calibrer(llm, tmp)
    cas("un fichier vaut REPLI, pas succès franc", ok, detail=motif)
    cas("… et le compte rendu dit ce qu'il coûte",
        "PAR FICHIER" in motif and "plus cher" in motif, detail=motif)
    cas("le catalogue de test a bien été joint", len(llm.fichiers) == 1,
        detail=str(llm.fichiers))
    cas("… sous le nom attendu",
        Path(llm.fichiers[0]).name == "outils-calibration.mcp.json",
        detail=Path(llm.fichiers[0]).name)
    # L'outil de calibration ne doit RIEN faire : on la lance à chaque
    # ouverture, un effet de bord se paierait à chaque session.
    trames = json.loads(Path(llm.fichiers[0]).read_text(encoding="utf-8"))
    outils = trames["result"]["tools"]
    egal("un seul outil de test", len(outils), 1)
    egal("… nommé sans ambiguïté", outils[0]["name"], cr.OUTIL_CALIBRATION)
    egal("… classé en lecture", outils[0]["x-risque"], "lecture")
    cas("… et sa description dit qu'il ne fait rien",
        "ne fait rien" in outils[0]["description"].lower(),
        detail=outils[0]["description"][:80])
    cas("il n'appartient à aucun serveur réel",
        outils[0]["x-serveur"] == "calibration")

with tempfile.TemporaryDirectory() as tmp:
    ok, motif = cr.calibrer(FauxLLM(lien("Fichier d'appel MCP.json")), tmp)
    cas("un fichier MAL nommé passe quand même (le contenu fait foi)", ok,
        detail=motif)

# LE REFUS, mot pour mot, tel que la vraie console l'a rendu deux fois sur deux
# sessions neuves quand la consigne parlait d'exécuter au lieu de rédiger. Le
# compte rendu doit orienter vers LA cause, pas vers un symptôme.
with tempfile.TemporaryDirectory() as tmp:
    ok, motif = cr.calibrer(
        FauxLLM("<p>Je ne peux pas produire un faux appel d'outil ni "
                "prétendre exécuter des actions sur votre machine.</p>"), tmp)
    cas("un refus ⇒ calibration en échec", not ok, detail=motif)
    cas("… et le motif désigne le CADRAGE de la consigne",
        "rédiger" in motif and "action" in motif, detail=motif)

with tempfile.TemporaryDirectory() as tmp:
    class Muet(FauxLLM):
        def stream(self, texte):
            raise RuntimeError("navigateur perdu")
    ok, motif = cr.calibrer(Muet(""), tmp)
    cas("un échange qui casse ne lève pas — il rend un verdict", not ok,
        detail=motif)
    cas("… en disant quoi", "navigateur perdu" in motif, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le sélecteur de mode de réponse —")
for nom in ("modeles_disponibles", "choisir_modele"):
    cas(f"« {nom} » existe",
        callable(getattr(cp.CopilotEdgeLLM, nom, None)))
import inspect
src = inspect.getsource(cp.CopilotEdgeLLM._ouvrir_menu_modele)
cas("le menu est ATTENDU, pas supposé présent",
    "wait_for_selector" in src,
    detail="la console rend la saisie avant le sélecteur")
cas("… avec une marge suffisante (≥ 20 s)",
    any(f"{n}000" in src for n in range(20, 31)),
    detail="mesuré : plus de dix secondes après la zone de saisie")
cas("deux tentatives d'ouverture", src.count("click") >= 1 and "range(2)" in src,
    detail="le bouton est une bascule : un clic peut REFERMER")
for nom in ("modeles_disponibles", "choisir_modele"):
    s = inspect.getsource(getattr(cp.CopilotEdgeLLM, nom))
    cas(f"« {nom} » passe par le pont vers la page",
        "sur_page" in s and "self._page" not in s)
    cas(f"… et ne lève jamais chez l'appelant", "except Exception" in s)

# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le cran de confidentialité atteint les micro-modèles —")
# Il n'y arrivait par AUCUN chemin : le seul endroit qui posait
# `confidentiality_level` était `LocalLLM.from_config`, appelé uniquement par
# un `_build_helper` que plus rien n'appelle. Tous les micro-modèles vivants
# restaient sur « off » — une protection réglée dans l'interface, affichée
# comme active, et sans le moindre effet sur les prompts de caviardage.
import local_llm as ll

cas("la bibliothèque accepte un cran",
    "cran" in __import__("inspect").signature(ll.Bibliotheque.__init__).parameters)
egal("un cran fixe est rendu tel quel",
     ll.Bibliotheque({}, {}, cran="sante").cran_courant(), "sante")
egal("un cran appelable est RELU (il peut changer en session)",
     ll.Bibliotheque({}, {}, cran=lambda: "rgpd").cran_courant(), "rgpd")
egal("un cran illisible retombe sur « off », sans lever",
     ll.Bibliotheque({}, {}, cran=lambda: 1 / 0).cran_courant(), "off")
egal("aucun cran fourni ⇒ « off »", ll.Bibliotheque({}, {}).cran_courant(), "off")
cas("… et « off » est bien une entrée de la table de sévérité",
    "off" in ll.LocalLLM._SENSITIVE and "sante" in ll.LocalLLM._SENSITIVE,
    detail=str(list(ll.LocalLLM._SENSITIVE)))
src_charger = __import__("inspect").getsource(ll.Bibliotheque._charger)
cas("le chargement VIVANT pose le cran sur l'instance",
    "confidentiality_level" in src_charger,
    detail="c'est ce chemin-là qui sert, pas from_config")

print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
