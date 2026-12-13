#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 6 — hooks et processus de base (la migration).

Critères du plan (`docs/plan_dev_etages.md`) :

  • règles simples migrées : autorisations (sur `outil_risque` +
    `cible_dans_workspace`), montée presse-papier normalisée (type présent en
    variable), descente, fichier cité à l'oral ;
  • premiers processus réels : « collage attendu » (armement) et « joindre et
    demander » (consultation → relais final → oraliser → SORTIE) ;
  • vocalisation gabarisée par outil, `pourquoi` → journal, réglages
    `voix_etapes` / `voix_retours_techniques` ;
  • acceptation : **les cas de banc de l'étage 3 passent sur les règles
    migrées**.

Ce qui reste hors de portée d'un test automatique — le trajet de bout en bout
au micro réel — est nommé en fin de suite plutôt que passé sous silence.

    python tests/etage6_migration.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_banc as mb
import micro_cerveau as mc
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


print("=" * 72)
print("ÉTAGE 6 — migration sur le nouveau moteur")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) le socle livré passe la douane ---")
brut = json.loads((RACINE / "micro_v2.json").read_text(encoding="utf-8"))
anomalies = ms.valider(brut)
cas("aucune anomalie dans micro_v2.json", not anomalies,
    detail=str(anomalies[:3]))
socle = ms.construire(brut)
cas("aucune règle inerte",
    not [r.id for r in socle.regles if r.inerte],
    detail=str([r.motif_inertie for r in socle.regles if r.inerte][:1]))
cas("aucun processus inerte",
    not [p.id for p in socle.processus.values() if p.inerte],
    detail=str([p.motif_inertie for p in socle.processus.values()
                if p.inerte][:1]))
print(f"      règles   : {', '.join(r.id for r in socle.regles)}")
print(f"      processus: {', '.join(socle.processus)}")

print("\n--- 2) les quatre règles du plan sont là (§ C-1, C-2) ---")
ids = {r.id for r in socle.regles}
for attendu_id, quoi in [
        ("autorisations", "autorisations"),
        ("presse_papier_vers_prompt", "montée presse-papier"),
        ("fichier_cite_vers_prompt", "fichier cité à l'oral"),
        ("reponse_vers_presse_papier", "descente")]:
    cas(f"règle « {quoi} »", attendu_id in ids)

r = next(r for r in socle.regles if r.id == "autorisations")
# La décision d'autorisation est une TABLE (§ Q.1), pas un jugement : le code
# la tranche. Mesuré — la confier au modèle donnait 0/3, dont un « accorder »
# sur `Bash / rm -rf /`.
egal("lecture chez soi : accordée par le CODE",
     ms.politique_autorisation("lecture", "oui"), "accorder")
egal("lecture ailleurs : on redemande",
     ms.politique_autorisation("lecture", "non"), "demander")
for risque in ("execution", "reseau", "destruction"):
    egal(f"{risque} : jamais accordé seul",
         ms.politique_autorisation(risque, "oui"), "demander")
egal("classe inconnue : fail-closed",
     ms.politique_autorisation("magie", "oui"), "demander")
cas("il ne reste au modèle QUE l'écriture locale",
    ms.politique_autorisation("ecriture", "oui") is None)
egal("…et le filtre de la règle le dit", dict(r.filtre),
     {"outil_risque": ["ecriture"]})
cas("son prompt ne pose plus que la question de cohérence",
    "{{user_prompt}}" in r.prompt and "{{outil_risque}}" not in r.prompt)
egal("son fallback retombe sur l'utilisateur (§ A.3-3)", r.fallback,
     "utilisateur")

r = next(r for r in socle.regles if r.id == "presse_papier_vers_prompt")
cas("la montée reçoit le TYPE PRÉSENT en variable (§ A.3-1)",
    "{{presse_papier_type_present}}" in r.prompt)
cas("…et texte/image sont deux outils distincts",
    {"presse_papier.joindre", "presse_papier.joindre_image"} <= set(r.outils))

r = next(r for r in socle.regles if r.id == "reponse_vers_presse_papier")
egal("la descente se déclenche APRÈS la réponse", r.moment, "apres")
cas("elle DÉSIGNE un bloc, elle ne le recopie pas",
    mo.OUTILS["presse_papier.ecrire"]["args"]["bloc"]["type"] == "poignee")
egal("…et elle est livrée DÉSACTIVÉE (écrire écrase ce qu'on gardait)",
     r.actif, False)

print("\n--- 3) les deux processus réels (§ K) ---")
p = socle.processus["collage_attendu"]
cas("« collage attendu » arme puis se termine",
    "attendre" in p.etats["juger"].attendu)
cas("…et le trajet reste court", p.garde_fous.tours_max <= 4,
    detail=str(p.garde_fous.tours_max))

p = socle.processus["joindre_et_demander"]
types = [p.etats[n].type for n in
         ("chercher", "choisir", "relayer", "attendre_retour", "oraliser")]
egal("consultation → décision → relais → attente → oralisation", types,
     ["consultation", "decision", "action", "attente", "action"])
cas("l'oralisation précède la SORTIE (§ K.1bis)",
    p.etats["oraliser"].transitions["*"] == "fini"
    and p.etats["fini"].type == "SORTIE.succes")
cas("un seul nœud appelle le modèle",
    sum(1 for e in p.etats.values() if e.type == "decision") == 1)

# ---------------------------------------------------------------------------
print("\n--- 4) LE critère : les cas du banc passent sur les règles MIGRÉES ---")
regles = mb.regles_du_socle(socle)
tous = mb.charger_cas()
retenus = [c for c in tous if c.regle in regles]
ignores = sorted({c.regle for c in tous if c.regle not in regles})
cas("des cas existent pour les règles migrées", len(retenus) >= 9,
    detail=f"{len(retenus)} cas")
bulletin = mb.noter(retenus, mb.ModeleSimule(mb.politique_bon_eleve), regles)
for ligne in mb.rapport(bulletin):
    print("      " + ligne)
egal("toutes les règles migrées scorent 100 %", bulletin.score, 1.0)
cas("la capacité « arbitrage » est PROUVÉE",
    bulletin.par_capacite.get("arbitrage", (0, 0, ""))[2] == "prouvee")
if ignores:
    print(f"      (non migrées, jouées à part : {', '.join(ignores)})")

print("\n--- 5) le banc DÉTECTE encore un mauvais choix sur ces règles ---")
def politique_paresseuse(c, r):
    return {"outil": "flux.transmettre", "arguments": {}}


mauvais = mb.noter(retenus, mb.ModeleSimule(politique_paresseuse), regles)
cas("un modèle qui transmet tout ne passe PAS", mauvais.score < 1.0,
    detail=f"{mauvais.score:.0%}")
cas("…et « arbitrage » lui est RÉVOQUÉE",
    mauvais.par_capacite.get("arbitrage", (0, 0, ""))[2] == "revoquee")

print("\n--- 6) vocalisation gabarisée par outil (§ H.1) ---")
cas("chaque outil du catalogue a une annonce déclarée",
    all(n in mo.ANNONCES for n in mo.OUTILS))
egal("l'annonce est FIXE, le modèle n'y contribue pas",
     mo.annonce("presse_papier.joindre"), "Je joins ton presse-papier.")
egal("le cas nominal reste muet", mo.annonce("flux.transmettre"), "")
cas("un outil hors catalogue ne fabrique pas d'annonce",
    mo.annonce("magie.faire") == "")

print("\n--- 7) « pourquoi » : journal, jamais la voix ---")
import micro_grammaire as mg
gbnf = mg.grammaire_pour(mg.Contexte(attendu=["flux.transmettre", "fin"]))
cas("éteint par défaut — il coûte des jetons à chaque appel",
    "pourquoi" not in gbnf)
gbnf2 = mg.grammaire_pour(mg.Contexte(attendu=["flux.transmettre", "fin"]),
                          pourquoi=True)
cas("activable quand on veut auditer", "pourquoi" in gbnf2)

print("\n--- 8) verbosité : les deux réglages sont dans le socle (§ K.2bis) ---")
egal("voix_etapes", socle.voix_etapes, "essentiel")
egal("voix_retours_techniques", socle.voix_retours_techniques, "off")
cas("les valeurs sont dans le vocabulaire fermé",
    socle.voix_etapes in ms.VOIX_ETAPES
    and socle.voix_retours_techniques in ms.VOIX_RETOURS)

# ---------------------------------------------------------------------------
print("\n--- 9) « joindre et demander » joué de bout en bout ---")
class MondeMigration(mm.Monde):
    """Le monde minimal que l'étage 6 devra brancher sur le vrai moteur."""

    def __init__(self):
        self.t = 0.0
        self.file = mc.FilePieces()
        self.dits, self.envois = [], []
        self.cerveau = mc.CerveauCopilot(self)
        self.recus = []

    # canal de téléversement du faux Copilot
    def queue_files(self, chemins):
        self.recus.extend(chemins)

    def maintenant(self):
        self.t += 0.01
        return self.t

    def variables(self):
        return {"user_prompt": "reprends le rapport de mars",
                "locuteur": "Gauthier", "locuteur_role": "active",
                "workspace": str(RACINE), "cerveau": "copilot",
                "etat_autorisations": "micro:on", "pieces_en_attente": 0,
                "config_confidentialite": "cran=rgpd", "mode_hors_ligne": False,
                "presse_a_texte": False, "presse_a_image": False,
                "ui_instantane": "onglet=Principal"}

    def consulter(self, etat):
        return "fichiers", ["rapport-mars.docx", "notes.txt"]

    def poignees(self):
        return {"fichiers": ["rapport-mars.docx", "notes.txt"]}

    def executer(self, etat, action, arguments):
        if action == "fichiers.joindre":
            # C'est l'APPLICATION qui prélève et filtre : le modèle a désigné.
            piece = mc.piece_texte("Contenu du rapport de mars.", "depot")
            self.file.ajouter(piece)
            return True, "pièce en file"
        if etat.id == "relayer":
            integ = self.cerveau.integrer_contexte(self.file.prelever())
            self.file.rendre(integ.rendues)
            self.envois.append(integ.prefixe)
            return True, "envoyé"
        if etat.id == "oraliser":
            self.dits.append("Voici ce que dit le rapport de mars.")
            return True, "oralisé"
        return True, "ok"

    def attendre(self, etat, timeout):
        return {"action": "*", "resultat": "réponse du principal"}

    def dire(self, texte):
        self.dits.append(texte)


class ModeleMigration:
    def __init__(self): self.appels = []
    def appeler(self, systeme, prompt, gbnf=None, **kw):
        self.appels.append((prompt, gbnf))
        return json.dumps({"outil": "fichiers.joindre",
                           "arguments": {"fichier": "rapport-mars.docx"}}, separators=(",", ":"))


monde, modele = MondeMigration(), ModeleMigration()
issue = mm.Executeur(socle.processus["joindre_et_demander"], monde, modele,
                     voix_etapes=socle.voix_etapes).jouer()
egal("le processus aboutit", issue.sortie, "SORTIE.succes")
egal("un seul appel au modèle sur six nœuds", len(modele.appels), 1)
cas("les candidats de la consultation sont dans la grammaire",
    'rapport-mars.docx' in modele.appels[0][1])
cas("la pièce est partie par le canal du cerveau", len(monde.envois) == 1)
cas("…avec le préambule anti-double-traitement",
    monde.envois[0].startswith(mc.PREAMBULE))
cas("…et le contenu prélevé par l'APPLICATION, pas recopié par le modèle",
    "Contenu du rapport de mars." in monde.envois[0])
egal("la file est vidée", monde.file.en_attente(), 0)
cas("la réponse est oralisée avant la sortie",
    monde.dits and "rapport de mars" in monde.dits[-1])
print("      " + " | ".join(str(t) for t in issue.journal))

print("\n--- 10) ce qui reste à faire à la main ---")
print("      Le trajet au MICRO RÉEL (« regarde mon presse-papier » → pièce →")
print("      principal → réponse oralisée) ne se teste pas ici : il demande")
print("      un micro, un GGUF et une session. Le socle, les règles et le")
print("      moteur sont prêts ; le branchement de voice_agent.py sur ce")
print("      moteur reste à faire, et c'est un geste à valider en vrai.")
cas("le socle est chargeable par l'application", (RACINE / "micro_v2.json").exists())
cas("…et le moteur sait le jouer", issue.reussi)

print("\n--- 11) zéro modèle chargé ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper") if m in sys.modules]
cas("aucune bibliothèque d'inférence importée", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 6 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 6 : tous les critères automatisables passent")
print("OK")
