#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 5 — le moteur de processus.

Critère du plan (`docs/plan_dev_etages.md`) :

  processus-jouets joués au banc avec le modèle simulé — dont un qui teste
  CHAQUE VOIE DE SORTIE (done, erreur épuisée, sur-place, timeout, hors-bande,
  abandon manuel) et un qui vérifie la REPRISE après suspension.

Tout est déterministe : horloge injectée, modèle scripté, monde simulé. Aucune
inférence, aucun audio, aucun Tk.

    python tests/etage5_moteur.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_moteur as mm
import micro_socle as ms

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


# ---------------------------------------------------------------------------
# Le processus-jouet : décision → action → attente → oralisation → SORTIE
# ---------------------------------------------------------------------------
PLAN = {
    "id": "jouet", "titre": "Processus-jouet", "etat_initial": "choisir",
    "declencheur": {"evenement": "prompt_utilisateur", "moment": "avant"},
    "garde_fous": {"tours_max": 10, "timeout_s": 30, "sur_place_max": 3},
    "sortie_defaut": "SORTIE.abandon",
    "etats": {
        "choisir": {
            "type": "decision",
            "prompt": "Demande : {{user_prompt}} (essai {{essai}}) "
                      "{{erreur_precedente}}",
            "attendu": ["flux.transmettre", "fin"],
            "transitions": {"flux.transmettre": "relayer", "fin": "SORTIE.abandon"},
            "fallback": "SORTIE.erreur",
            "gabarit": "Je prépare ta demande.", "essentiel": True,
            "essais_max": 2,
        },
        "relayer": {"type": "action", "transitions": {"*": "attendre_retour"},
                    "fallback": "SORTIE.erreur",
                    "gabarit": "J'envoie au principal."},
        "attendre_retour": {"type": "attente",
                            "transitions": {"*": "oraliser",
                                            "recommencer": "choisir"},
                            "fallback": "SORTIE.abandon"},
        "oraliser": {"type": "action", "transitions": {"*": "fini"},
                     "fallback": "SORTIE.erreur",
                     "gabarit": "Voici la réponse.", "essentiel": True},
        "fini": {"type": "SORTIE.succes", "fallback": "SORTIE.succes"},
    },
}


import micro_outils as mo

# Catalogue actif : sans lui, tout plan est inerte — et c'est bien ce que
# l'étage 0 doit dire (cf. cas 22).
OUTILS_ACTIFS = {nom: {"actif": True, "confirmation": "aucune"}
                 for nom in mo.OUTILS}


def plan(**surcharges) -> ms.Processus:
    import copy
    d = copy.deepcopy(PLAN)
    for chemin, valeur in surcharges.items():
        cible = d
        *parents, dernier = chemin.split(".")
        for p in parents:
            cible = cible[p]
        cible[dernier] = valeur
    desc = {"version": ms.VERSION, "outils": OUTILS_ACTIFS, "regles": [],
            "processus": [d]}
    socle = ms.construire(desc)
    p = socle.processus["jouet"]
    assert not p.inerte, p.motif_inertie
    return p


class ModeleScripte:
    """Rend les directives d'une liste, dans l'ordre. Sortie JSON compacte."""

    def __init__(self, *directives):
        self.file = list(directives)
        self.appels = []

    def appeler(self, systeme, prompt, gbnf=None, **kw):
        self.appels.append({"systeme": systeme, "prompt": prompt, "gbnf": gbnf})
        d = self.file.pop(0) if self.file else {"outil": "fin", "arguments": {}}
        if isinstance(d, str):
            return d                       # brut, pour tester le hors-grammaire
        return json.dumps({"outil": d["outil"],
                           "arguments": d.get("arguments", {})},
                          ensure_ascii=False, separators=(",", ":"))


class MondeJouet(mm.Monde):
    """Horloge injectée, exécution scriptée, hors-bande pilotable."""

    def __init__(self, retours=None, echecs=(), stop=None, horloge=0.0):
        self.t = horloge
        self.retours = list(retours or [{"action": "*", "resultat": "ok"}])
        self.echecs = set(echecs)          # noms d'actions qui échouent
        self.stop = stop                   # motif hors-bande, ou None
        self.dits, self.demandes, self.faits = [], [], []
        self.consultations = 0

    def maintenant(self):
        self.t += 0.01                     # le temps avance à chaque regard
        return self.t

    def hors_bande(self):
        return self.stop

    def variables(self):
        return {"user_prompt": "regarde mon presse-papier",
                "locuteur": "Gauthier", "locuteur_role": "active",
                "workspace": str(Path(__file__).parent), "cerveau": "claude",
                "etat_autorisations": "micro:on", "pieces_en_attente": 0,
                "config_confidentialite": "cran=rgpd", "mode_hors_ligne": False,
                "presse_a_texte": True, "presse_a_image": False,
                "ui_instantane": "onglet=Principal"}

    def executer(self, etat, action, arguments):
        self.faits.append((etat.id, action, dict(arguments)))
        if action in self.echecs:
            return False, f"« {action} » a échoué"
        return True, "ok"

    def consulter(self, etat):
        self.consultations += 1
        return "fichiers", [f"doc{i}.txt" for i in range(12)]

    def attendre(self, etat, timeout):
        return self.retours.pop(0) if self.retours else None

    def dire(self, texte):
        self.dits.append(texte)

    def demander(self, texte):
        self.demandes.append(texte)


TRANSMETTRE = {"outil": "flux.transmettre", "arguments": {}}
FIN = {"outil": "fin", "arguments": {}}


print("=" * 72)
print("ÉTAGE 5 — le moteur de processus")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) le chemin nominal : un seul appel modèle pour cinq nœuds ---")
monde, modele = MondeJouet(), ModeleScripte(TRANSMETTRE)
issue = mm.Executeur(plan(), monde, modele).jouer()
egal("sortie en succès", issue.sortie, "SORTIE.succes")
egal("cinq nœuds parcourus", [t.etat for t in issue.journal],
     ["choisir", "relayer", "attendre_retour", "oraliser"])
egal("UN SEUL appel au modèle", len(modele.appels), 1)
cas("les nœuds d'action n'appellent personne",
    [t.type for t in issue.journal].count("action") == 2)
print("      " + " | ".join(str(t) for t in issue.journal))

print("\n--- 2) la grammaire de l'ÉTAT borne l'appel (§ B.3) ---")
gbnf = modele.appels[0]["gbnf"]
cas("seuls les outils « attendu » sont dans la grammaire",
    "flux.transmettre" in gbnf and "fin" in gbnf)
cas("…et rien d'autre", "presse_papier.joindre" not in gbnf)
cas("les variables de processus sont interpolées",
    "essai 1" in modele.appels[0]["prompt"], detail=modele.appels[0]["prompt"])

# ---------------------------------------------------------------------------
print("\n--- 3) VOIE DE SORTIE : done ---")
egal("succès atteint APRÈS l'oralisation (§ K.1bis)",
     issue.journal[-1].etat, "oraliser")

print("\n--- 4) VOIE DE SORTIE : erreur épuisée (canal § B.6) ---")
monde = MondeJouet(echecs={"flux.transmettre"})
modele = ModeleScripte(TRANSMETTRE, TRANSMETTRE, TRANSMETTRE)
issue = mm.Executeur(plan(), monde, modele).jouer()
egal("le fallback de l'état est pris", issue.sortie, "SORTIE.erreur")
egal("deux essais, pas plus (essais_max=2)", len(modele.appels), 2)
cas("le second prompt porte l'erreur du premier",
    "a échoué" in modele.appels[1]["prompt"],
    detail=modele.appels[1]["prompt"][-90:])
cas("…et le numéro d'essai a changé", "essai 2" in modele.appels[1]["prompt"])
cas("le journal dit « essais épuisés »",
    any("épuisés" in t.erreur for t in issue.journal))

print("\n--- 5) un réessai SANS erreur injectée serait un même coup rejoué ---")
cas("la validation refuse ce plan (§ B.6, étage 0)",
    any("même coup" in a for a in ms.valider({
        "version": ms.VERSION, "outils": OUTILS_ACTIFS, "regles": [],
        "processus": [dict(PLAN, etats=dict(
            PLAN["etats"],
            choisir=dict(PLAN["etats"]["choisir"],
                         prompt="{{user_prompt}}")))]})))

print("\n--- 6) VOIE DE SORTIE : sur-place ---")
# Une attente qui revient sur ELLE-MÊME : le cycle est LÉGAL (il traverse une
# attente) mais il ne produit rien. C'est sur_place_max qui conclut — et il
# conclut bien avant le plafond de tours, ce qui est tout son intérêt.
# La boucle doit garder une issue, sinon le plan est INERTE (piège
# topologique) — l'étage 0 le refuserait avant même de le jouer.
monde = MondeJouet(retours=[{"action": "rien"}] * 30)
modele = ModeleScripte(*([TRANSMETTRE] * 30))
issue = mm.Executeur(
    plan(**{"etats.attendre_retour.transitions": {"*": "attendre_retour",
                                                  "fini": "oraliser"}}),
    monde, modele).jouer()
cas("le processus se termine", issue.sortie in ms.SORTIES)
cas("…par le SUR-PLACE, avant le plafond de tours",
    "sur place" in issue.motif, detail=issue.motif)
cas("…et bien plus tôt que tours_max", issue.tours < 10,
    detail=str(issue.tours))
print(f"      {issue.sortie} — {issue.motif} (tour {issue.tours})")

print("\n--- 7) VOIE DE SORTIE : plafond de tours ---")
monde = MondeJouet(retours=[{"action": "recommencer"}] * 40)
modele = ModeleScripte(*([TRANSMETTRE] * 40))
issue = mm.Executeur(plan(**{"garde_fous.sur_place_max": 99}), monde,
                     modele).jouer()
egal("sortie par défaut du processus", issue.sortie, "SORTIE.abandon")
cas("le motif nomme le plafond", "tours" in issue.motif, detail=issue.motif)
cas("jamais au-delà du plafond", issue.tours <= 10, detail=str(issue.tours))

print("\n--- 8) VOIE DE SORTIE : timeout ---")
class MondeLent(MondeJouet):
    def maintenant(self):
        self.t += 20                       # chaque regard coûte 20 s
        return self.t


monde = MondeLent(retours=[{"action": "recommencer"}] * 20)
issue = mm.Executeur(plan(), monde, ModeleScripte(*([TRANSMETTRE] * 20))).jouer()
cas("le délai conclut", "délai" in issue.motif, detail=issue.motif)
egal("par la sortie par défaut", issue.sortie, "SORTIE.abandon")

print("\n--- 9) VOIE DE SORTIE : hors-bande (§ B.3, L.2) ---")
monde = MondeJouet(stop="mot-stop entendu")
modele = ModeleScripte(TRANSMETTRE)
issue = mm.Executeur(plan(), monde, modele).jouer()
egal("abandon immédiat", issue.sortie, "SORTIE.abandon")
egal("le modèle n'a JAMAIS été appelé", len(modele.appels), 0)
cas("le motif est repris tel quel", "mot-stop" in issue.motif)
cas("le hors-bande est testé AVANT le premier nœud", issue.tours == 0)

print("\n--- 10) VOIE DE SORTIE : abandon manuel (⏹) ---")
monde = MondeJouet(retours=[{"action": "recommencer"}] * 20)
modele = ModeleScripte(*([TRANSMETTRE] * 20))
ex = mm.Executeur(plan(), monde, modele)
_vrai_executer = monde.executer


def couper_apres_relais(etat, action, arguments):
    r = _vrai_executer(etat, action, arguments)
    if etat.id == "relayer":
        ex.suspendre()                     # ⏹ pendant le processus
    return r


monde.executer = couper_apres_relais
issue = ex.jouer()
cas("l'exécution s'arrête", issue.suspendu)
cas("…à un POINT SÛR, entre deux nœuds",
    issue.gel.etat in ex.p.etats, detail=issue.gel.etat)
cas("le nœud en cours a bien été terminé, pas coupé au milieu",
    ("relayer", "relayer", {}) in monde.faits)

print("\n--- 11) REPRISE après suspension (§ L.2) ---")
gel = issue.gel
monde2 = MondeJouet()
issue2 = mm.reprendre(plan(), monde2, gel, ModeleScripte(TRANSMETTRE))
egal("la reprise va au bout", issue2.sortie, "SORTIE.succes")
cas("le journal d'avant est conservé",
    len(issue2.journal) > len(gel.journal), detail=str(len(issue2.journal)))
cas("…et reprend là où on s'était arrêté",
    issue2.journal[len(gel.journal)].etat == gel.etat,
    detail=issue2.journal[len(gel.journal)].etat)

print("\n--- 12) abandon PROPRE : panier jeté, cadre dépilé, journal marqué ---")
monde = MondeJouet(stop="⏹")
ex = mm.Executeur(plan(), monde, ModeleScripte(TRANSMETTRE))
ex.panier.ajouter(__import__("micro_cerveau").piece_texte("brouillon", "ui"))
egal("le panier contenait quelque chose", ex.panier.en_attente(), 1)
issue = ex.jouer()
egal("le panier est jeté", ex.panier.en_attente(), 0)
egal("le cadre est dépilé", len(ex.pile), 0)
cas("le journal porte la trace de l'abandon",
    any(t.type == "abandon" for t in issue.journal))

print("\n--- 13) un succès CONSERVE le panier (il a servi au relais) ---")
monde = MondeJouet()
ex = mm.Executeur(plan(), monde, ModeleScripte(TRANSMETTRE))
ex.panier.ajouter(__import__("micro_cerveau").piece_texte("doc", "ui"))
ex.jouer()
egal("le panier survit au succès", ex.panier.en_attente(), 1)

# ---------------------------------------------------------------------------
print("\n--- 14) consultation : des POIGNÉES, bornées à 8 (§ J.3) ---")
PLAN_C = dict(PLAN, id="jouet", etat_initial="lister", etats=dict(
    PLAN["etats"],
    lister={"type": "consultation", "transitions": {"*": "choisir"},
            "fallback": "SORTIE.abandon"},
    choisir=dict(PLAN["etats"]["choisir"],
                 attendu=["fichiers.joindre", "fin"],
                 prompt="Candidats : {{poignees_consultees}} {{erreur_precedente}}",
                 transitions={"fichiers.joindre": "relayer",
                              "fin": "SORTIE.abandon"})))
socle = ms.construire({"version": ms.VERSION, "outils": OUTILS_ACTIFS,
                       "regles": [], "processus": [PLAN_C]})
proc = socle.processus["jouet"]
cas("le plan est valide", not proc.inerte, detail=proc.motif_inertie)
monde = MondeJouet()
modele = ModeleScripte({"outil": "fichiers.joindre",
                        "arguments": {"fichier": "doc0.txt"}})
issue = mm.Executeur(proc, monde, modele).jouer()
egal("la consultation n'appelle PAS le modèle", monde.consultations, 1)
egal("un seul appel modèle en tout", len(modele.appels), 1)
gbnf = modele.appels[0]["gbnf"]
# La GBNF échappe ses guillemets : le littéral s'y écrit \"doc0.txt\".
LIT = lambda n: '\\"doc%d.txt\\"' % n
cas("les poignées sont énumérées dans la grammaire", LIT(0) in gbnf,
    detail=gbnf[:200])
egal("bornées à 8", sum(LIT(i) in gbnf for i in range(12)), 8)
cas("…et un fichier hors liste est INEXPRIMABLE", LIT(9) not in gbnf)
cas("le résultat est aussi dans le prompt",
    "doc0.txt" in modele.appels[0]["prompt"])
egal("le processus aboutit", issue.sortie, "SORTIE.succes")

print("\n--- 15) nœud « question » en mode gabarit : zéro latence, zéro dérive ---")
PLAN_Q = dict(PLAN, etat_initial="demander", etats={
    "demander": {"type": "question", "mode_question": "gabarit",
                 "gabarit": "J'ai trouvé {{tours_restants}} pistes, "
                            "je continue ?",
                 "transitions": {"*": "attendre_reponse"},
                 "fallback": "SORTIE.abandon"},
    "attendre_reponse": {"type": "attente", "transitions": {"*": "fini"},
                         "fallback": "SORTIE.abandon"},
    "fini": {"type": "SORTIE.succes", "fallback": "SORTIE.succes"}})
proc = ms.construire({"version": ms.VERSION, "outils": OUTILS_ACTIFS,
                      "regles": [], "processus": [PLAN_Q]}).processus["jouet"]
cas("le plan-jouet est valide", not proc.inerte, detail=proc.motif_inertie)
monde, modele = MondeJouet(), ModeleScripte()
issue = mm.Executeur(proc, monde, modele).jouer()
egal("la question est posée", len(monde.demandes), 1)
cas("…par gabarit interpolé, pas par le modèle",
    "pistes" in monde.demandes[0] and not modele.appels,
    detail=str(monde.demandes))
egal("puis le processus aboutit", issue.sortie, "SORTIE.succes")

print("\n--- 16) verbosité : réglage utilisateur, pas décision de modèle ---")
for niveau, attendu in (("aucune", 0), ("essentiel", 2), ("toutes", 3)):
    monde = MondeJouet()
    mm.Executeur(plan(), monde, ModeleScripte(TRANSMETTRE),
                 voix_etapes=niveau).jouer()
    egal(f"voix_etapes = {niveau}", len(monde.dits), attendu)

print("\n--- 17) sortie hors grammaire : refusée, jamais crue ---")
monde = MondeJouet()
modele = ModeleScripte('{"outil":"rm_rf","arguments":{}}', TRANSMETTRE)
issue = mm.Executeur(plan(), monde, modele).jouer()
cas("la sortie hors cadre est une ERREUR",
    any("hors grammaire" in t.erreur for t in issue.journal))
cas("…rattrapée par le canal d'erreur", issue.sortie == "SORTIE.succes")
cas("l'action inventée n'a jamais été exécutée",
    not any(a == "rm_rf" for _e, a, _x in monde.faits))

print("\n--- 18) aucun modèle affecté : le plan ne plante pas, il conclut ---")
issue = mm.Executeur(plan(), MondeJouet(), None).jouer()
egal("sortie par le fallback de l'état", issue.sortie, "SORTIE.erreur")
cas("la raison est dite", any("aucun modèle" in t.erreur for t in issue.journal))

print("\n--- 19) cadres empilés : bornés à 3, intersection des catalogues ---")
pile = mm.Pile()
pile.pousser(mm.Cadre("nominal"))
pile.pousser(mm.Cadre("assistance", "Tu assistes.", ("set", "ask", "fin")))
pile.pousser(mm.Cadre("etat", "Confirme.", ("ask", "fin")))
egal("intersection des sous-catalogues", pile.outils(), ("ask", "fin"))
cas("les fragments s'accumulent dans l'ordre",
    pile.fragments() == "Tu assistes.\nConfirme.")
try:
    pile.pousser(mm.Cadre("quatrième"))
    cas("la pile refuse un quatrième cadre (§ B.5)", False)
except RuntimeError:
    cas("la pile refuse un quatrième cadre (§ B.5)", True)
pile.depiler()
egal("dépiler rend le catalogue précédent", pile.outils(), ("ask", "fin", "set"))

print("\n--- 20) « SORTIE » nu vaut ABANDON, jamais succès par défaut ---")
egal("normalisation", mm._normaliser_sortie("SORTIE"), "SORTIE.abandon")
monde = MondeJouet(echecs={"relayer"})
issue = mm.Executeur(plan(**{"etats.relayer.fallback": "SORTIE"}), monde,
                     ModeleScripte(TRANSMETTRE)).jouer()
egal("un fallback « SORTIE » ne fabrique pas un succès", issue.sortie,
     "SORTIE.abandon")

print("\n--- 21) zéro modèle chargé, zéro interface ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper", "tkinter")
           if m in sys.modules]
cas("le moteur tourne seul", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 5 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 5 : tous les critères passent")
print("OK")
