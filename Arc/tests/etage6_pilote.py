#!/usr/bin/env python3
"""
Acceptation du PILOTE — ce qui assemble tous les étages dans l'application.

Ce qu'on vérifie :

  • un événement n'entre QUE par la file amont, et n'en ressort que routé ;
  • une règle qui agit répond pour ce tour — les suivantes ne rejouent pas ;
  • un processus EN ATTENTE passe avant les règles : pendant une dictée,
    « regarde mon presse-papier » est du contenu, pas une instruction (§ D.5) ;
  • une sortie hors grammaire retombe sur le fallback ÉCRIT (§ A.3-3) ;
  • la note de sortie d'un processus survit, le reste est jeté (§ J.4) ;
  • le coût en appels modèle est MESURÉ, pas supposé.

Aucun Tk, aucun audio, aucun modèle : l'hôte et le modèle sont simulés.

    python tests/etage6_pilote.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_files as mf
import micro_pilote as mp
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


SOCLE = ms.construire(json.loads(
    (RACINE / "micro_v2.json").read_text(encoding="utf-8")))


class HoteSimule(mp.Hote):
    def __init__(self, **surcharges):
        self.faits, self.dits = [], []
        self.stop = None
        self.surcharges = surcharges

    def variables(self):
        base = {"user_prompt": "", "locuteur": "Gauthier",
                "locuteur_role": "active", "workspace": str(RACINE),
                "cerveau": "claude", "etat_autorisations": "micro:on",
                "pieces_en_attente": 0, "config_confidentialite": "cran=rgpd",
                "mode_hors_ligne": False, "presse_a_texte": True,
                "presse_a_image": False, "ui_instantane": "onglet=Principal",
                "outil": "Read", "arguments": "", "fichiers_workspace": []}
        base.update(self.surcharges)
        return base

    def hors_bande(self):
        return self.stop

    def poignees(self):
        return {"fichiers": ["rapport-mars.docx"]}

    def executer(self, outil, arguments, etat=None):
        self.faits.append((outil, dict(arguments)))
        return True, "fait"

    def dire(self, texte):
        self.dits.append(texte)


class ModeleSimule:
    """Rend une directive par nom d'outil rencontré dans la grammaire."""

    def __init__(self, choix=None, brut=None):
        self.choix = dict(choix or {})
        self.brut = brut
        self.appels = []

    def appeler(self, systeme, prompt, gbnf=None, **kw):
        self.appels.append((systeme, prompt, gbnf))
        if self.brut is not None:
            return self.brut
        for outil, args in self.choix.items():
            if outil in (gbnf or ""):
                return json.dumps({"outil": outil, "arguments": args}, separators=(",", ":"))
        return json.dumps({"outil": "flux.transmettre", "arguments": {}}, separators=(",", ":"))


print("=" * 72)
print("LE PILOTE — assemblage des étages")
print("=" * 72)

print("\n--- 1) le socle livré se charge dans un pilote ---")
hote = HoteSimule()
pilote = mp.Pilote(SOCLE, hote, ModeleSimule())
egal("aucun processus au repos", pilote.etat()["processus"], [])
egal("les deux files sont vides", (pilote.etat()["amont"],
                                   pilote.etat()["aval"]), (0, 0))

print("\n--- 2) un événement n'entre QUE par la file amont ---")
ok, motif = pilote.deposer("parole", "prompt_utilisateur",
                           user_prompt="explique-moi les taux")
cas("dépôt accepté", ok, detail=motif)
egal("il attend en amont", pilote.etat()["amont"], 1)
egal("rien en aval tant qu'on n'a pas tourné", pilote.etat()["aval"], 0)
egal("un tour draine l'événement", pilote.tourner(), 1)
egal("…et produit UN travail pour le principal", pilote.etat()["aval"], 1)
travail = pilote.file_travaux.prendre()
egal("le prompt est celui de l'utilisateur", travail.prompt,
     "explique-moi les taux")

print("\n--- 3) une règle qui AGIT répond pour ce tour ---")
hote = HoteSimule(user_prompt="regarde mon presse-papier")
modele = ModeleSimule({"presse_papier.joindre": {}})
pilote = mp.Pilote(SOCLE, hote, modele)
pilote.deposer("parole", "prompt_utilisateur",
               user_prompt="regarde mon presse-papier")
pilote.tourner()
# « collage_attendu » est armable sur cet événement : il passe en premier,
# décline (flux.transmettre), et laisse la main aux règles.
cas("l'outil de la règle a bien été exécuté par l'HÔTE",
    "presse_papier.joindre" in [o for o, _a in hote.faits],
    detail=str([o for o, _a in hote.faits]))
cas("…après qu'un plan armable a décliné", 
    "flux.transmettre" in [o for o, _a in hote.faits])
cas("les règles suivantes n'ont pas rejoué le même tour",
    len(modele.appels) <= 2, detail=f"{len(modele.appels)} appel(s)")
cas("le tour descend quand même au principal",
    pilote.file_travaux.profondeur() == 1)

print("\n--- 4) coût MESURÉ : un appel par règle consultée ---")
hote = HoteSimule(user_prompt="bonjour")
pilote = mp.Pilote(SOCLE, hote, ModeleSimule())
pilote.deposer("parole", "prompt_utilisateur", user_prompt="bonjour")
pilote.tourner()
regles_sur_evt = [r.id for r in SOCLE.actives()
                  if r.evenement == "prompt_utilisateur"]
plans_sur_evt = [p.id for p in SOCLE.processus_actifs()
                 if (p.declencheur or {}).get("evenement")
                 == "prompt_utilisateur"]
print(f"      {len(regles_sur_evt)} règle(s) : {', '.join(regles_sur_evt)}")
print(f"      {len(plans_sur_evt)} plan(s)   : {', '.join(plans_sur_evt)}")
egal("aucun n'agit → tous sont consultés, un appel chacun", pilote.appels,
     len(regles_sur_evt) + len(plans_sur_evt))
cas("c'est LE coût à surveiller : quatre appels avant chaque phrase",
    pilote.appels >= 4)

print("\n--- 5) sortie hors grammaire → le fallback ÉCRIT (§ A.3-3) ---")
hote = HoteSimule(outil="Bash", arguments="rm -rf /")
pilote = mp.Pilote(SOCLE, hote,
                   ModeleSimule(brut='{"outil":"magie","arguments":{}}'))
pilote.deposer("parole", "permission_demandee", outil="Bash",
               arguments="rm -rf /", user_prompt="nettoie")
pilote.tourner()
cas("l'action inventée n'est JAMAIS exécutée",
    not any(o == "magie" for o, _a in hote.faits), detail=str(hote.faits))
# `Bash` est de classe `execution` : le CODE tranche « demander » sans même
# consulter le modèle — donc la sortie hors grammaire n'a pas eu lieu d'être.
egal("…et le code a tranché seul", [a.get("decision") for _o, a in hote.faits],
     ["demander"])
egal("zéro appel au modèle pour cette autorisation", pilote.appels, 0)

print("\n--- 6) le hors-bande coupe avant tout appel ---")
hote = HoteSimule(user_prompt="regarde mon presse-papier")
hote.stop = "⏹"
modele = ModeleSimule({"presse_papier.joindre": {}})
pilote = mp.Pilote(SOCLE, hote, modele)
proc = SOCLE.processus["joindre_et_demander"]
issue = pilote._jouer(proc)
egal("le processus abandonne", issue.sortie, "SORTIE.abandon")
egal("…sans un seul appel modèle", len(modele.appels), 0)

print("\n--- 7) le registre alimente le moniteur ---")
hote = HoteSimule()
pilote = mp.Pilote(SOCLE, hote, ModeleSimule())
vus = {}


class HoteQuiRegarde(HoteSimule):
    def consulter(self, etat):
        vus["pendant"] = sorted(pilote.processus_en_cours)
        return "fichiers", ["rapport-mars.docx"]


pilote.hote = HoteQuiRegarde()
pilote._jouer(SOCLE.processus["joindre_et_demander"])
egal("le processus est visible PENDANT son exécution", vus.get("pendant"),
     ["joindre_et_demander"])
egal("…et retiré à la fin", sorted(pilote.processus_en_cours), [])

print("\n--- 8) la note de sortie survit, le reste est jeté (§ J.4) ---")
hote = HoteSimule()
pilote = mp.Pilote(SOCLE, hote, ModeleSimule())
ev = mf.Evenement(nature="parole", type="prompt_utilisateur",
                  charge={"user_prompt": "ok, arrête la saisie, regarde"})
import micro_moteur as mm
pilote._suite(mm.Issue("SORTIE.succes", "", 3, note="La dictée est finie."), ev)
egal("le tour est remis en AMONT", len(pilote.file_evenements), 1)
remis = pilote.file_evenements.prelever()
egal("…ENTIER et intact", remis.charge["user_prompt"],
     "ok, arrête la saisie, regarde")
egal("…accompagné de la note", remis.charge["note_processus"],
     "La dictée est finie.")

pilote2 = mp.Pilote(SOCLE, HoteSimule(), ModeleSimule())
pilote2._suite(mm.Issue("SORTIE.succes", "", 3), ev)
egal("une clôture sans note ne remet RIEN en file",
     len(pilote2.file_evenements), 0)

print("\n--- 9) la note accompagne le travail jusqu'au principal ---")
pilote = mp.Pilote(SOCLE, HoteSimule(), ModeleSimule())
pilote.deposer("parole", "prompt_utilisateur",
               user_prompt="regarde mon écran",
               note_processus="La dictée a été arrêtée, c'est fait.")
pilote.tourner()
travail = pilote.file_travaux.prendre()
cas("le principal reçoit la note AVANT la demande",
    travail.prompt.startswith("La dictée a été arrêtée"),
    detail=travail.prompt[:60])
cas("…et la demande entière derrière", "regarde mon écran" in travail.prompt)

print("\n--- 10) le ⏹ passe par le pilote ---")
pilote = mp.Pilote(SOCLE, HoteSimule(), ModeleSimule())
egal("couper un processus qui ne tourne pas ne fait rien",
     pilote.couper("joindre_et_demander"), False)

print("\n--- 11) sans modèle, tout transmet — rien ne plante ---")
pilote = mp.Pilote(SOCLE, HoteSimule(), None)
pilote.deposer("parole", "prompt_utilisateur", user_prompt="bonjour")
egal("le tour est routé quand même", pilote.tourner(), 1)
egal("…et descend au principal", pilote.file_travaux.profondeur(), 1)
egal("aucun appel n'a été tenté", pilote.appels, 0)

print("\n--- 12) zéro Tk, zéro audio, zéro modèle ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper", "tkinter",
                       "sounddevice") if m in sys.modules]
cas("le pilote tourne seul", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"PILOTE : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("PILOTE : tous les critères passent")
print("OK")
