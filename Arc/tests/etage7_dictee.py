#!/usr/bin/env python3
"""
Acceptation de la DICTÉE — deux phases, et rien qui transite par le modèle.

Ce qu'on vérifie, dans l'ordre d'importance :

  • le texte dicté ne passe JAMAIS par les tokens du micro-LLM (§ F.1) : il
    arme un débouché, l'application écrit la transcription du tour suivant
    mot pour mot ;
  • la GARDE DE FENÊTRE : si le focus a changé, rien n'est tapé et la dictée
    s'interrompt — c'est ce qui sépare une fonction utile d'une fonction
    dangereuse ;
  • la frappe est classée `execution` (§ Q.1) : hors de portée de l'arbitre,
    jamais couverte par « pour tous » ;
  • le processus est livré DÉCOCHÉ.

Aucun vrai clavier n'est touché : les débouchés sont injectés.

    python tests/etage7_dictee.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_dictee as md
import micro_grammaire as mg
import micro_moteur as mm
import micro_outils as mo
import micro_socle as ms

OK, KO = "  ✓", "  ✗"
_echecs = []
RACINE = Path(__file__).resolve().parent.parent


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


class Clavier:
    """Clavier simulé : on n'écrit nulle part, on note ce qui aurait été tapé."""
    def __init__(self): self.frappe = []
    def __call__(self, texte):
        self.frappe.append(texte)
        return len(texte)


class Presse:
    def __init__(self): self.contenu = []
    def __call__(self, texte):
        self.contenu.append(texte)
        return True


class Focus:
    """Le focus, pilotable : c'est lui qu'on fait bouger pour tester la garde."""
    def __init__(self, cible=md.Cible(42, "Word — rapport.docx")):
        self.cible = cible
    def __call__(self):
        return self.cible


def dictee(**kw):
    clav, presse, focus = Clavier(), Presse(), Focus()
    d = md.Dictee(ecrire_presse=presse, frapper=clav, regarder=focus, **kw)
    return d, clav, presse, focus


print("=" * 72)
print("DICTÉE — armer, puis écrire le tour suivant")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) le catalogue : armer, jamais transporter ---")
for nom in ("dictee.armer_presse_papier", "dictee.armer_clavier",
            "dictee.armer_fichier", "dictee.saisir", "dictee.arreter",
            "dictee.arreter_et_relancer"):
    cas(f"« {nom} » existe", nom in mo.OUTILS)
    types = {a.get("type") for a in mo.OUTILS[nom]["args"].values()}
    cas(f"…aucun argument LIBRE : que des ensembles fermés",
        "libre" not in types, detail=str(types))
egal("le presse-papier est de l'écriture",
     mo.risque("dictee.armer_presse_papier"), "ecriture")
egal("la frappe clavier est de l'EXÉCUTION (§ Q.1)",
     mo.risque("dictee.armer_clavier"), "execution")
cas("…donc hors de portée de l'arbitre seul",
    "execution" not in ms.RISQUES_ARBITRABLES)

print("\n--- 2) la borne d'un argument libre est enfin EFFECTIVE ---")
gbnf = mg.grammaire_pour(mg.Contexte(attendu=["ask", "explain"]))
cas("ask est borné à 120 (ce qui est parlé reste court)", "libre-120" in gbnf)
cas("explain garde 240", "libre-240" in gbnf)
cas("…et ce sont deux règles distinctes", gbnf.count("libre-") >= 4)

print("\n--- 3) armer : la fenêtre visée est mémorisée ---")
d, clav, presse, focus = dictee()
ok, motif = d.armer("clavier")
cas("armement accepté", ok, detail=motif)
egal("le débouché est retenu", d.debouche, "clavier")
egal("…et la fenêtre aussi", d.cible.handle, 42)
cas("un débouché inconnu est refusé", not d.armer("télépathie")[0])

d2, _c, _p, focus2 = dictee()
focus2.cible = None                       # plateforme sans fenêtre identifiable
ok, motif = d2.armer("clavier")
cas("sans fenêtre identifiable, la FRAPPE est refusée", not ok, detail=motif)
cas("…et on oriente vers le presse-papier", "presse-papier" in motif)
cas("le presse-papier, lui, reste possible", d2.armer("presse_papier")[0])

print("\n--- 4) phase 2 : l'application écrit VERBATIM ---")
d, clav, presse, focus = dictee()
d.armer("clavier")
texte = "Le patient présente une fibrillation auriculaire, à 62 ans."
ok, motif = d.ecrire(texte)
cas("l'écriture réussit", ok, detail=motif)
egal("le texte est tapé mot pour mot", clav.frappe, [texte])
cas("aucune reformulation, aucun raccourci", clav.frappe[0] == texte)

d, clav, presse, focus = dictee()
d.armer("presse_papier")
d.ecrire("SELECT nom FROM patients;")
egal("le presse-papier reçoit tel quel", presse.contenu,
     ["SELECT nom FROM patients;"])
egal("…et rien n'a été tapé", clav.frappe, [])

print("\n--- 5) LA GARDE : le focus a changé, rien ne part ---")
d, clav, presse, focus = dictee()
d.armer("clavier")
d.ecrire("Première phrase.")
focus.cible = md.Cible(99, "Windows PowerShell")      # alt-tab malheureux
ok, motif = d.ecrire("mot de passe : hunter2")
cas("l'écriture est REFUSÉE", not ok)
egal("…et rien n'a été tapé dans le terminal", clav.frappe, ["Première phrase."])
cas("le motif nomme les deux fenêtres", "PowerShell" in motif and "Word" in motif,
    detail=motif)
cas("…et dit explicitement que rien n'a été tapé", "rien n'a été tapé" in motif)
cas("la dictée est DÉSARMÉE : on ne reprend pas à l'aveugle", not d.actif)

d, clav, presse, focus = dictee()
d.armer("clavier")
focus.cible = None                        # plus de fenêtre du tout
ok, motif = d.ecrire("suite de la dictée")
cas("fenêtre introuvable : refus aussi", not ok, detail=motif)
egal("rien tapé", clav.frappe, [])

print("\n--- 6) le presse-papier n'a PAS besoin de la garde ---")
d, clav, presse, focus = dictee()
d.armer("presse_papier")
focus.cible = md.Cible(99, "Autre chose")
ok, _m = d.ecrire("du texte")
cas("changer de fenêtre n'empêche rien", ok)
cas("…parce qu'écraser un presse-papier est réversible, taper ne l'est pas",
    presse.contenu == ["du texte"])

print("\n--- 7) fin de dictée : lexique FERMÉ, en pur code (§ Q.2) ---")
d, *_ = dictee()
for phrase, fini in [("fin de dictée", True), ("c'est bon", True),
                     ("terminé", True), ("Fin De Dictée.", True),
                     ("et voilà, fin de dictée", True),
                     ("il faut en finir avec ça", False),
                     ("c'est bon signe pour la suite", False),
                     ("", False)]:
    egal(f"« {phrase} »", d.est_fin(phrase), fini)

print("\n--- 8) désarmer rend un compte honnête ---")
d, clav, presse, focus = dictee()
d.armer("clavier")
d.ecrire("Une phrase.")
d.ecrire("Une deuxième.")
resume = d.desarmer()
cas("le résumé compte les passages", "2 passage" in resume, detail=resume)
cas("…et les caractères", "caractère" in resume)
cas("plus rien n'est armé", not d.actif)
cas("une dictée vide le dit", "rien n'a été écrit" in dictee()[0].desarmer())
ok, motif = d.ecrire("après coup")
cas("écrire après désarmement est refusé", not ok, detail=motif)

# ---------------------------------------------------------------------------
print("\n--- 9) le processus livré : deux phases, décoché ---")
socle = ms.construire(json.loads(
    (RACINE / "micro_v2.json").read_text(encoding="utf-8")))
p = socle.processus["dictee"]
cas("le plan est valide", not p.inerte, detail=p.motif_inertie)
egal("…et livré DÉCOCHÉ", p.actif, False)
egal("phase 1 : une décision qui ARME l'un des trois débouchés",
     sorted(p.etats["juger"].attendu),
     ["dictee.armer_clavier", "dictee.armer_fichier",
      "dictee.armer_presse_papier", "flux.transmettre"])
egal("puis un accusé de réception généré par le MODÈLE",
     (p.etats["accuser"].type, p.etats["accuser"].mode_question),
     ("question", "modele"))
egal("…borné par la grammaire de l'état", list(p.etats["accuser"].attendu),
     ["ask"])
egal("phase 2 : une attente, puis une action",
     (p.etats["ecouter"].type, p.etats["ecrire"].type), ("attente", "action"))
cas("le nœud qui écrit n'appelle AUCUN modèle",
    p.etats["ecrire"].type == "action")
cas("le cycle écrire → écouter passe par l'attente (§ B.8)",
    p.etats["ecrire"].transitions["*"] == "ecouter"
    and p.etats["ecouter"].type == "attente")
cas("un mot de fin sort du cycle",
    p.etats["ecouter"].transitions.get("fin") == "cloturer")

print("\n--- 10) une question en mode « modele » SANS attendu est refusée ---")
import copy
brut = json.loads((RACINE / "micro_v2.json").read_text(encoding="utf-8"))
casse = copy.deepcopy(brut)
for proc in casse["processus"]:
    if proc["id"] == "dictee":
        proc["etats"]["accuser"].pop("attendu")
pbs = ms.valider(casse)
cas("la validation la refuse", any("mode « modele »" in x for x in pbs),
    detail=str([x for x in pbs][:2]))
cas("…parce que rien ne bornerait ce qui est dit",
    any("rien ne borne" in x for x in pbs))

print("\n--- 11) le processus joué de bout en bout ---")
class MondeDictee(mm.Monde):
    def __init__(self):
        self.t = 0.0
        self.d, self.clav, self.presse, self.focus = dictee()
        self.tours = ["Bonjour, ceci est la première phrase.",
                      "Et voici la seconde.",
                      "fin de dictée"]
        self.dits, self.relance = [], ""

    def maintenant(self):
        self.t += 0.01
        return self.t

    def variables(self):
        return {"user_prompt": "je te dicte une saisie clavier",
                "locuteur": "Gauthier", "locuteur_role": "active",
                "workspace": str(RACINE), "cerveau": "claude",
                "etat_autorisations": "micro:on", "pieces_en_attente": 0,
                "config_confidentialite": "cran=rgpd", "mode_hors_ligne": False,
                "presse_a_texte": False, "presse_a_image": False,
                "ui_instantane": "onglet=Principal"}

    def executer(self, etat, action, arguments):
        if action == "dictee.armer_clavier":
            return self.d.armer("clavier", locuteur="Gauthier",
                                portee=arguments.get("portee", "jusqu_a_stop"))
        if action == "dictee.saisir":
            return True, "à écrire"
        if action in ("dictee.arreter", "dictee.arreter_et_relancer"):
            return True, action
        if etat.id == "cloturer_et_relancer":
            return True, self.d.desarmer()
        if etat.id == "relancer":
            self.relance = self.dernier          # ENTIER, jamais retouché
            return True, "remis en file amont"
        if action == "ask":
            self.dits.append(arguments.get("texte", ""))
            return True, "dit"
        if etat.id == "ecrire":
            ok, motif = self.d.ecrire(self.dernier)
            # Portée « une_phrase » : le CODE prend la branche, pas le modèle.
            return ok, motif, ("fini" if self.d.doit_clore() else "")
        if etat.id == "cloturer":
            return True, self.d.desarmer()
        return True, "ok"

    def attendre(self, etat, timeout):
        if not self.tours:
            return None
        self.dernier = self.tours.pop(0)
        # Le lexique de fin est du PUR CODE : le modèle n'arbitre pas la fin.
        return {"action": "fin" if self.d.est_fin(self.dernier) else "*",
                "resultat": self.dernier}

    def dire(self, texte):
        self.dits.append(texte)


class ModeleDictee:
    def __init__(self, portee="jusqu_a_stop", tri=()):
        self.appels, self.portee, self.tri = [], portee, list(tri)
    def appeler(self, systeme, prompt, gbnf=None, **kw):
        self.appels.append((prompt, gbnf))
        if "armer" in (gbnf or ""):
            return json.dumps({"outil": "dictee.armer_clavier",
                               "arguments": {"portee": self.portee}}, separators=(",", ":"))
        if "dictee.saisir" in (gbnf or ""):
            return json.dumps({"outil": self.tri.pop(0) if self.tri
                               else "dictee.saisir", "arguments": {}},
                              separators=(",", ":"))
        return json.dumps({"outil": "ask",
                           "arguments": {"texte": "Vas-y, je t'écoute."}}, separators=(",", ":"))


monde = MondeDictee()
modele = ModeleDictee(tri=["dictee.saisir", "dictee.saisir"])
issue = mm.Executeur(p, monde, modele, voix_etapes="essentiel").jouer()
egal("le processus aboutit", issue.sortie, "SORTIE.succes")
egal("armer, accuser, puis un tri par tour", len(modele.appels), 4)
cas("l'accusé est généré par le modèle, pas gabarisé",
    "Vas-y, je t'écoute." in monde.dits, detail=str(monde.dits))
egal("les deux phrases sont tapées MOT POUR MOT", monde.clav.frappe,
     ["Bonjour, ceci est la première phrase.", "Et voici la seconde."])
cas("le mot de fin n'a PAS été tapé",
    "fin de dictée" not in monde.clav.frappe)
cas("les confirmations tournent : « Ok. » puis « Ça marche. »",
    monde.dits[1:3] == ["Ok.", "Ça marche."], detail=str(monde.dits))
cas("…et la clôture rend la main",
    "Je te rends la main." in monde.dits)
# Le texte dicté ENTRE bien dans le contexte du tri — sans risque, puisque la
# grammaire de l'état ne laisse au modèle que trois sorties fermées.
tri = [g for _p, g in modele.appels if g and "dictee.saisir" in g]
egal("le tri est posé à chaque tour", len(tri), 2)
choix = sorted(n for n in mo.OUTILS if n in tri[0])
egal("…et il n'a que TROIS sorties possibles", choix,
     ["dictee.arreter", "dictee.arreter_et_relancer", "dictee.saisir"])
cas("aucune de ces sorties ne peut contenir de texte",
    "libre-" not in tri[0])
cas("le texte dicté est bien DANS le prompt du tri",
    any("première phrase" in pr for pr, g in modele.appels
        if g and "dictee.saisir" in g))
print("      " + " | ".join(str(t) for t in issue.journal))

print("\n--- 12) portée « une phrase » : ça se clôt tout seul ---")
monde = MondeDictee()
monde.tours = ["Le cheval est blanc.", "et ensuite autre chose"]
issue = mm.Executeur(p, monde, ModeleDictee(portee="une_phrase",
                                            tri=["dictee.saisir"])).jouer()
egal("une seule phrase écrite", monde.clav.frappe, ["Le cheval est blanc."])
egal("…puis clôture immédiate", issue.sortie, "SORTIE.succes")
cas("sans avoir eu à dire « stop »", not md._est_fin("Le cheval est blanc."))

print("\n--- 13) « arrête la saisie, ET fais ceci » ---")
cas("aucune fonction ne découpe l'énoncé — trop risqué (« la saisie de sang »)",
    not hasattr(md, "retirer_ordre_fin"))
monde = MondeDictee()
monde.tours = ["ok, arrête la saisie, je veux que tu regardes mon écran"]
issue = mm.Executeur(p, monde, ModeleDictee(
    tri=["dictee.arreter_et_relancer"])).jouer()
egal("le processus se clôt", issue.sortie, "SORTIE.succes")
egal("rien n'a été tapé", monde.clav.frappe, [])
egal("le tour repart en AMONT, ENTIER et intact (§ L.2)", monde.relance,
     "ok, arrête la saisie, je veux que tu regardes mon écran")
egal("clore vient AVANT remettre en file",
     [t.etat for t in issue.journal][-2:],
     ["cloturer_et_relancer", "relancer"])

print("\n--- 14) ce qui SURVIT à la clôture : une note, et rien d'autre ---")
cas("l'issue porte une note", bool(issue.note), detail=repr(issue.note))
cas("…qui dit que la clôture est DÉJÀ faite",
    "n'y reviens pas" in issue.note, detail=issue.note)
cas("…et qu'une autre demande attend dans le même énoncé",
    "autre demande" in issue.note)
cas("c'est un gabarit du PLAN, pas du texte du modèle", "{{" not in issue.note)
sans = mm.Executeur(p, MondeDictee(), ModeleDictee(
    tri=["dictee.arreter"])).jouer()
egal("une clôture ordinaire ne laisse RIEN derrière elle", sans.note, "")

print("\n--- 15) zéro modèle chargé, aucun clavier réel touché ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper") if m in sys.modules]
cas("aucune bibliothèque d'inférence importée", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"DICTÉE : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("DICTÉE : tous les critères passent")
print("OK")
