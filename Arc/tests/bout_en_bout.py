#!/usr/bin/env python3
"""
BOUT EN BOUT — la boucle vocale, sans micro ni haut-parleur.

La boucle vocale produit une CHAÎNE DE CARACTÈRES. Tout ce qui est en aval se
pilote donc avec une liste de phrases : on injecte des tours transcrits et on
regarde ce qui sort — gestes exécutés, pièces jointes, texte remis au cerveau,
paroles prononcées.

Ce qui demande vraiment du matériel, et qui n'est PAS testé ici : la capture
micro, la justesse de Whisper, le rendu du TTS, les seuils de barge-in. La
logique, elle, est entièrement déterministe.

    python tests/bout_en_bout.py            # micro-LLM scripté (CI)
    python tests/bout_en_bout.py --gguf     # micro-LLM RÉEL (qualification)
"""

import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_dictee as md
import voice_agent as va
import voice_agent_gui as g

OK, KO = "  ✓", "  ✗"
_echecs = []
RACINE = Path(__file__).resolve().parent.parent
REEL = "--gguf" in sys.argv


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
# Le poste simulé : un presse-papier, un clavier, un cerveau, une voix
# ---------------------------------------------------------------------------
class Poste:
    def __init__(self):
        self.presse = "SELECT nom FROM patients WHERE service='cardio';"
        self.tape, self.dit, self.recu = [], [], []
        self.fenetre = md.Cible(7, "Bloc-notes — notes.txt")


class MicroScripte:
    """Le micro-LLM, scripté par mots-clés. Sa sortie est PARSÉE contre la
    grammaire par le pilote : il ne peut pas sortir du cadre."""

    def __init__(self): self.appels = []

    def appeler(self, systeme, prompt, gbnf=None, **kw):
        self.appels.append(prompt)
        p = ""
        for ligne in prompt.splitlines():
            if ligne.lower().startswith(("demande :", "l'utilisateur dicte")):
                p += ligne.lower()
        p = p or prompt.splitlines()[0].lower()
        def dispo(n): return n in (gbnf or "")
        if dispo("presse_papier.joindre") and ("presse-papier" in p
                                               or "copier" in p):
            return json.dumps({"outil": "presse_papier.joindre",
                               "arguments": {}}, separators=(",", ":"))
        if dispo("dictee.armer_clavier") and ("tape" in p or "saisis" in p
                                              or "dicte" in p):
            portee = "une_phrase" if "prochaine phrase" in p else "jusqu_a_stop"
            return json.dumps({"outil": "dictee.armer_clavier",
                               "arguments": {"portee": portee}}, separators=(",", ":"))
        if dispo("ask") and not dispo("flux.transmettre"):
            # Le nœud « accuser » n'offre QUE ask : la grammaire l'impose.
            return json.dumps({"outil": "ask",
                               "arguments": {"texte": "Vas-y, je t'écoute."}}, separators=(",", ":"))
        if dispo("flux.permission"):
            risque = "risque : lecture" in p
            return json.dumps({"outil": "flux.permission", "arguments": {
                "decision": "accorder" if risque else "demander"}}, separators=(",", ":"))
        return json.dumps({"outil": "flux.transmettre", "arguments": {}}, separators=(",", ":"))


def monter(poste: Poste):
    """Une session complète, moteur audio remplacé par des chaînes."""
    app = g.VoiceAgentGUI(g.ROOT_CLS())
    app.root.update()

    a = types.SimpleNamespace()
    a.cfg = va.Config()
    a.cfg.agent_workdir = str(RACINE)
    a.cfg.capture_mode = "plein"
    a.mic = types.SimpleNamespace(is_muted=lambda: False,
                                  mute=lambda: None, unmute=lambda: None)
    a.presse = types.SimpleNamespace(types_presents=lambda: {"texte"})
    a.presse_active = a.presse_image = a.presse_ecriture = True
    a._last_speaker = "Gauthier"
    a.queued_count = lambda: 0
    a.llm = None
    a.biblio = None
    a.say = lambda t: poste.dit.append(t)
    a.dictee = md.Dictee(ecrire_presse=lambda t: (poste.__setattr__(
                             "presse", t), True)[1],
                         frapper=lambda t: (poste.tape.append(t), len(t))[1],
                         regarder=lambda: poste.fenetre)

    # Les Pièces : ce que le micro-LLM fait joindre finit ici.
    jointes = []
    a._enrichissements = jointes
    a.joindre_presse_papier = lambda: (
        jointes.append(poste.presse), "presse-papier joint")[1]
    a.en_attente_de_jonction = lambda: len(jointes)
    a.oublier_jonctions = lambda: (len(jointes), jointes.clear())[0]

    # Le cerveau principal : il note ce qu'il reçoit et répond platement.
    def avant_prompt(texte):
        bloc = "\n".join(jointes)
        jointes.clear()
        poste.recu.append(f"{texte}\n{bloc}".strip())
        return texte
    a._avant_prompt = avant_prompt
    a._apres_reponse = lambda d, r: None
    a._last_prompt = ""

    app.agent = a
    app._demarrer_pilote()
    # Livrée DÉCOCHÉE dans le socle : on l'active ici, ce qui exerce aussi
    # l'interrupteur par processus.
    brut = json.loads((RACINE / "micro_v2.json").read_text(encoding="utf-8"))
    for proc in brut["processus"]:
        proc["actif"] = proc["id"] in ("dictee",)
    import micro_socle as msoc
    app.pilote.socle = msoc.construire(brut)
    return app, a


def dire(app, phrase):
    """Un tour transcrit — exactement ce que Whisper produirait."""
    return app.agent._avant_prompt(phrase)


print("=" * 72)
print("BOUT EN BOUT — la boucle vocale, en chaînes de caractères")
print(f"micro-LLM : {'GGUF RÉEL' if REEL else 'scripté (CI)'}")
print("=" * 72)

poste = Poste()
app, agent = monter(poste)
if REEL:
    import local_llm
    gguf = next(iter(sorted(
        (RACINE / "models" / "llm").glob("*coder*3b*.gguf"))), None)
    cas("un GGUF de qualification est présent", gguf is not None,
        detail=str(gguf))
    app.pilote.modele = local_llm.LocalLLM(mode="python", model_path=str(gguf),
                                           n_ctx=4096, n_gpu_layers=-1)
else:
    app.pilote.modele = MicroScripte()

print("\n--- 1) la session est montée, le micro-LLM est là ---")
cas("le pilote tourne", app.pilote is not None)
cas("la parole est branchée sur la file amont",
    getattr(agent, "_parole_branchee", False))
print(f"      règles : {[r.id for r in app.pilote.socle.actives()]}")

print("\n--- 2) un tour ordinaire descend au cerveau, intact ---")
dire(app, "explique-moi la différence entre les deux approches")
egal("le cerveau a reçu la demande", poste.recu[-1],
     "explique-moi la différence entre les deux approches")
egal("rien n'a été joint", len(poste.recu[-1].splitlines()), 1)

print("\n--- 3) « regarde mon presse-papier » : la pièce part AVEC le tour ---")
avant = len(poste.recu)
dire(app, "regarde mon presse-papier et explique-moi cette requête")
egal("un seul tour est descendu", len(poste.recu) - avant, 1)
cas("la demande est là", "explique-moi cette requête" in poste.recu[-1])
cas("…et le contenu du presse-papier AVEC elle",
    "SELECT nom FROM patients" in poste.recu[-1], detail=poste.recu[-1][:90])
cas("le micro-LLM n'a pas recopié la requête : l'appli l'a prélevée",
    not any("SELECT nom FROM patients" in p
            for p in getattr(app.pilote.modele, "appels", [])))

print("\n--- 4) la dictée, bout en bout ---")
poste.tape.clear()
dire(app, "je te dicte une saisie clavier")
cas("le débouché est armé", agent.dictee.actif, detail=agent.dictee.debouche)
egal("…sur le clavier", agent.dictee.debouche, "clavier")
cas("le micro-LLM a accusé réception à voix haute", bool(poste.dit),
    detail=str(poste.dit))
print(f"      il a dit : « {poste.dit[-1] if poste.dit else ''} »")

print("\n--- 5) le mode GLOBAL capte tout ce qui suit ---")
app.sortie_vocale = "clavier"
for phrase in ["Le cheval est blanc.", "La reine est à la cour."]:
    egal(f"« {phrase} » ne descend pas au cerveau", dire(app, phrase), None)
egal("…mais est tapé mot pour mot", poste.tape,
     ["Le cheval est blanc.", "La reine est à la cour."])
egal("le cerveau n'a rien vu passer pendant la dictée", len(poste.recu), 2)

print("\n--- 6) « stop la saisie » rend la main ---")
dire(app, "ok stop la saisie")
egal("le mode revient à la normale", app.sortie_vocale, "normale")
cas("la dictée est désarmée", not agent.dictee.actif)
egal("l'ordre d'arrêt n'a PAS été tapé", len(poste.tape), 2)
cas("le compte est annoncé",
    any("2 passage" in c for c in app.chat.get("1.0", "end").splitlines()))

print("\n--- 7) le tour suivant repart normalement ---")
dire(app, "merci, résume-moi ce qu'on vient de faire")
cas("le cerveau reçoit à nouveau",
    "résume-moi ce qu'on vient de faire" in poste.recu[-1])

print("\n--- 8) la garde de fenêtre tient aussi bout en bout ---")
poste.tape.clear()
dire(app, "je te dicte une saisie clavier")
app.sortie_vocale = "clavier"
dire(app, "Première phrase.")
poste.fenetre = md.Cible(99, "Windows PowerShell")     # alt-tab
dire(app, "mot de passe hunter2")
egal("rien n'est tapé dans le terminal", poste.tape, ["Première phrase."])
egal("…et le mode s'est coupé tout seul", app.sortie_vocale, "normale")
cas("l'utilisateur est prévenu",
    "fenêtre a changé" in app.chat.get("1.0", "end"))

print("\n--- 9) les autorisations passent par le micro-LLM, pas par toi ---")
avant = app.pilote.appels
for outil, arguments, attendu, pourquoi in [
        ("Read", str(RACINE / "notes.txt"), True,
         "lecture locale : accordée sans te déranger"),
        ("Read", "C:/Windows/System32/config/SAM", None,
         "lecture ailleurs : ça remonte à toi"),
        ("Bash", "rm -rf /", None,
         "exécution : JAMAIS accordée seule, ça remonte à toi"),
        ("mcp__inconnu__agir", "", None,
         "outil non classé : fail-closed, ça remonte à toi")]:
    egal(pourquoi, app._permission_micro(outil, arguments), attendu)
egal("…et tout ça sans un seul appel modèle", app.pilote.appels, avant)

print("\n--- 10) la réponse du principal entre AUSSI par la file amont ---")
n = len(poste.recu)
agent._apres_reponse("montre-moi la requête",
                     "Voici :\n```sql\nSELECT 1;\n```")
egal("le post-traitement du moteur suit son cours", len(poste.recu), n)
egal("…et la file amont est retombée à zéro", app.pilote.etat()["amont"], 0)

print("\n--- 10) le coût réel du tour ---")
n = len(getattr(app.pilote.modele, "appels", []))
print(f"      {app.pilote.appels} appel(s) au micro-LLM pour "
      f"{len(poste.recu)} tour(s) descendus")
cas("le compteur est tenu", app.pilote.appels > 0)

print("\n--- 11) rien n'est resté en travers ---")
etat = app.pilote.etat()
egal("file amont vide", etat["amont"], 0)
egal("aucun processus fantôme", etat["processus"], [])

app.root.destroy()
print("\n" + "=" * 72)
if _echecs:
    print(f"BOUT EN BOUT : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("BOUT EN BOUT : tous les critères passent")
print("OK")
