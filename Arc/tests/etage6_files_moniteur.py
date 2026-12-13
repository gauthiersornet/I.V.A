#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 6 — les deux files (§ L.3) et le moniteur (§ L.1).

  • file amont UNIQUE, priorisée par nature, coalescente pour le fond,
    bornée avec un débordement qui ne sacrifie jamais la parole ;
  • file aval de TRAVAUX finis d'assemblage, consommée séquentiellement ;
  • l'invariant : rien n'entre en aval sans passer par le routage amont ;
  • moniteur : processus en cours, état, tour, ⏹ par processus.

    python tests/etage6_files_moniteur.py
"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_files as mf
import micro_moteur as mm
import micro_socle as ms
import voice_agent as va
import voice_agent_gui as g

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


def ev(nature, type_, **charge):
    return mf.Evenement(nature=nature, type=type_, charge=charge)


print("=" * 72)
print("ÉTAGE 6 — files et moniteur")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) la priorité passe avant l'ordre d'arrivée ---")
f = mf.FileEvenements()
for e in (ev("capteur_fond", "courriel_recu"),
          ev("capteur_arme", "presse_papier_change"),
          ev("retour_principal", "reponse_llm"),
          ev("parole", "prompt_utilisateur")):
    f.deposer(e)
ordre = []
while True:
    e = f.prelever()
    if e is None:
        break
    ordre.append(e.nature)
egal("la parole sort en premier, le fond en dernier", ordre,
     ["parole", "retour_principal", "capteur_arme", "capteur_fond"])

print("\n--- 2) à priorité égale, le plus ancien d'abord ---")
f = mf.FileEvenements()
for i in range(3):
    f.deposer(ev("parole", "prompt_utilisateur", user_prompt=f"phrase {i}"))
egal("FIFO dans une même nature",
     [f.prelever().charge["user_prompt"] for _ in range(3)],
     ["phrase 0", "phrase 1", "phrase 2"])

print("\n--- 3) coalescence : le fond fusionne, la parole JAMAIS ---")
f = mf.FileEvenements()
for i in range(3):
    f.deposer(ev("capteur_fond", "presse_papier_change", presse_papier=f"v{i}"))
egal("trois collages → un seul événement", len(f), 1)
e = f.prelever()
egal("…porteur du DERNIER contenu", e.charge["presse_papier"], "v2")
egal("…et du compte", e.compte, 3)

f = mf.FileEvenements()
for i in range(5):
    f.deposer(ev("capteur_fond", "courriel_recu", courriel_objet=f"m{i}"))
egal("cinq courriels → un événement porteur de cinq", f.prelever().compte, 5)

f = mf.FileEvenements()
for i in range(3):
    f.deposer(ev("parole", "prompt_utilisateur", user_prompt=f"p{i}"))
egal("trois énoncés restent TROIS énoncés", len(f), 3)
f = mf.FileEvenements()
for i in range(3):
    f.deposer(ev("retour_principal", "reponse_llm", reponse_llm=f"r{i}"))
egal("un retour attendu ne se coalesce pas non plus", len(f), 3)

print("\n--- 4) débordement : on jette du FOND, jamais la parole ---")
f = mf.FileEvenements(borne=3)
for i in range(3):
    f.deposer(ev("capteur_fond", f"fond_{i}"))
egal("la file est pleine", len(f), 3)
ok, motif = f.deposer(ev("parole", "prompt_utilisateur", user_prompt="urgent"))
cas("la parole entre quand même", ok, detail=motif)
egal("…au prix d'un événement de fond", f.jetes, 1)
egal("…et elle sort la première", f.prelever().nature, "parole")

f = mf.FileEvenements(borne=2)
f.deposer(ev("parole", "prompt_utilisateur", user_prompt="a"))
f.deposer(ev("parole", "prompt_utilisateur", user_prompt="b"))
ok, motif = f.deposer(ev("parole", "prompt_utilisateur", user_prompt="c"))
cas("saturée de paroles : la nouvelle est REFUSÉE, pas avalée", not ok)
cas("…avec un motif que l'appelant peut annoncer", "pleine" in motif,
    detail=motif)
egal("…et le compteur de refus le retient", f.refuses, 1)
cas("aucune parole n'a été jetée en silence", f.jetes == 0)

print("\n--- 5) le hors-bande n'entre PAS en file (§ B.3) ---")
ok, motif = mf.FileEvenements().deposer(ev("hors_bande", "stop"))
cas("une nature « hors_bande » est refusée à l'entrée", not ok, detail=motif)
cas("…parce qu'une interruption qui fait la queue n'en est plus une",
    "inconnue" in motif)

print("\n--- 6) l'aval ne reçoit que des travaux FINIS d'assemblage ---")
aval = mf.FileTravaux()
t = aval.deposer(mf.Travail(prompt="Explique ceci.", origine="regle:presse",
                            pieces_integrees=1))
egal("profondeur 1", aval.profondeur(), 1)
cas("le travail porte son origine", t.origine == "regle:presse")
cas("…et le compte de pièces DÉJÀ intégrées", t.pieces_integrees == 1)
cas("l'horodatage est posé au dépôt", t.horodatage > 0)
egal("consommation séquentielle", aval.prendre().prompt, "Explique ceci.")
egal("…puis plus rien", aval.prendre(), None)

print("\n--- 7) l'invariant : rien n'entre en aval sans le routage ---")
amont, aval = mf.FileEvenements(), mf.FileTravaux()
vus = []


def router(e):
    vus.append(e.type)
    if e.nature == "capteur_fond":
        return None                       # traité localement, ne remonte pas
    return mf.Travail(prompt=f"[{e.type}]", origine="routage")


r = mf.Routage(amont, aval, router)
amont.deposer(ev("parole", "prompt_utilisateur"))
amont.deposer(ev("capteur_fond", "courriel_recu"))
egal("deux événements drainés", r.tourner(maxi=5), 2)
egal("un seul travail en aval", aval.profondeur(), 1)
egal("l'autre a été traité localement", r.traites_localement, 1)
egal("…et la parole est passée d'abord", vus[0], "prompt_utilisateur")

def router_qui_plante(e):
    raise RuntimeError("routage cassé")


r2 = mf.Routage(mf.FileEvenements(), mf.FileTravaux(), router_qui_plante)
r2.amont.deposer(ev("parole", "prompt_utilisateur"))
egal("un routage qui plante ne bloque pas la file", r2.tourner(), 1)
egal("…et rien de douteux ne part en aval", r2.aval.profondeur(), 0)

print("\n--- 8) l'aperçu sert le moniteur, dans l'ORDRE de traitement ---")
f = mf.FileEvenements()
f.deposer(ev("capteur_fond", "courriel_recu"))
f.deposer(ev("parole", "prompt_utilisateur"))
egal("l'aperçu montre la parole en tête",
     [e.nature for e in f.apercu()], ["parole", "capteur_fond"])
cas("il ne consomme rien", len(f) == 2)

# ---------------------------------------------------------------------------
print("\n--- 9) le moniteur : voir ce qui tourne ---")
app = g.VoiceAgentGUI(g.ROOT_CLS())
app.root.update()

cas("le moniteur existe", hasattr(app, "moniteur_tree"))
app._refresh_moniteur()
app.root.update()
egal("sans moteur : aucune ligne", len(app.moniteur_tree.get_children()), 0)
egal("…et le ⏹ est grisé", str(app.moniteur_stop["state"]), "disabled")
cas("l'état des files est affiché",
    "file d'événements" in app.moniteur_files.cget("text"),
    detail=app.moniteur_files.cget("text"))

PLAN = {
    "id": "joindre_et_demander", "titre": "T", "etat_initial": "choisir",
    "declencheur": {"evenement": "prompt_utilisateur", "moment": "avant"},
    "garde_fous": {"tours_max": 8, "timeout_s": 60, "sur_place_max": 2},
    "sortie_defaut": "SORTIE.abandon",
    "etats": {
        "choisir": {"type": "decision",
                    "prompt": "{{user_prompt}} {{erreur_precedente}}",
                    "attendu": ["flux.transmettre", "fin"],
                    "transitions": {"flux.transmettre": "relayer",
                                    "fin": "SORTIE.abandon"},
                    "fallback": "SORTIE.erreur"},
        "relayer": {"type": "action", "transitions": {"*": "fini"},
                    "fallback": "SORTIE.erreur"},
        "fini": {"type": "SORTIE.succes", "fallback": "SORTIE.succes"}},
}
import micro_outils as mo
socle = ms.construire({"version": ms.VERSION,
                       "outils": {n: {"actif": True, "confirmation": "aucune"}
                                  for n in mo.OUTILS},
                       "regles": [], "processus": [PLAN]})
proc = socle.processus["joindre_et_demander"]
cas("le plan-jouet est valide", not proc.inerte, detail=proc.motif_inertie)

ex = mm.Executeur(proc, mm.Monde(), None)
ex._etat_en_cours = "choisir"
ex.journal.append(mm.Trace(3, "choisir", "decision", "flux.transmettre"))

# Le moniteur lit le PILOTE, pas le moteur : c'est lui qui tient le registre
# des processus et les deux files.
import micro_pilote as mpil
pilote = mpil.Pilote(socle)
pilote.processus_en_cours["joindre_et_demander"] = ex
pilote.file_evenements.deposer(ev("parole", "prompt_utilisateur"))
pilote.file_travaux.deposer(mf.Travail(prompt="x"))
agent = types.SimpleNamespace(queued_count=lambda: 0,
                              en_attente_de_jonction=lambda: 0)
app.agent, app.pilote = agent, pilote
app._refresh_moniteur()
app.root.update()

lignes = app.moniteur_tree.get_children()
egal("le processus en cours est listé", list(lignes), ["joindre_et_demander"])
valeurs = app.moniteur_tree.item("joindre_et_demander", "values")
egal("son état", valeurs[0], "choisir")
egal("son tour", str(valeurs[1]), "3")
egal("sa dernière action", valeurs[2], "flux.transmettre")
egal("le ⏹ devient actif", str(app.moniteur_stop["state"]), "normal")
texte = app.moniteur_files.cget("text")
cas("les deux files sont affichées",
    "file d'événements : 1" in texte and "file du principal : 1" in texte,
    detail=texte)
print(f"      {texte}")

print("\n--- 10) le ⏹ demande l'abandon, au prochain point SÛR ---")
app.moniteur_tree.selection_set("joindre_et_demander")
app._couper_processus()
cas("la suspension est demandée", ex._suspendre)
cas("…et elle passe par le pilote", pilote.couper("joindre_et_demander"))
cas("…et annoncée à l'utilisateur",
    "point sûr" in app.chat.get("1.0", "end"))
cas("le processus n'est PAS tué sur place",
    "joindre_et_demander" in app.moniteur_tree.get_children())

app.agent, app.pilote = None, None
app._refresh_moniteur()
app.root.update()
egal("session arrêtée : le moniteur se vide",
     len(app.moniteur_tree.get_children()), 0)

print("\n--- 11) le moniteur ne se redessine qu'au CHANGEMENT ---")
app._moniteur_snapshot = None
app._refresh_moniteur()
avant = app._moniteur_snapshot
app._refresh_moniteur()
cas("empreinte stable, aucun travail inutile",
    app._moniteur_snapshot == avant)

app.root.destroy()
print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 6 (files/moniteur) : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 6 (files/moniteur) : tous les critères passent")
print("OK")
