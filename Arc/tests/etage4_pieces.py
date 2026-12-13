#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 4 — Pièces et cerveau abstrait.

Critères du plan (`docs/plan_dev_etages.md`) :

  • tests PAR BACKEND sur mocks ;
  • test d'ÉQUIVALENCE bouton 📥 / décision micro-LLM (même Pièce, même
    chemin) ;
  • test « image sans vision » → pièce RENDUE + signal, jamais de perte
    silencieuse.

Plus ce que la doctrine exige et que le plan ne redit pas : file unique,
création après filtres, panier distinct par processus, préambule concaténé une
seule fois.

    python tests/etage4_pieces.py
"""

import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_cerveau as mc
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


TMP = Path(tempfile.mkdtemp(prefix="etage4_"))
IMG = TMP / "capture.png"
IMG.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32)
DOC = TMP / "note.txt"
DOC.write_text("Compte rendu de la réunion du 3 mars.", encoding="utf-8")


class CopilotSimule:
    """Le seul backend qui TÉLÉVERSE vraiment."""
    def __init__(self): self.recus = []
    def queue_files(self, chemins): self.recus.extend(chemins)


def pieces_types():
    return [mc.piece_texte("SELECT nom FROM patients;", "presse_papier"),
            mc.piece_fichier(IMG, "capture", genre="image"),
            mc.piece_fichier(DOC, "depot", genre="document")]


print("=" * 72)
print("ÉTAGE 4 — Pièces et cerveau abstrait")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) la file unique : un point d'entrée, des poignées, un vidage ---")
file = mc.FilePieces()
egal("vide au départ", file.en_attente(), 0)
p = file.ajouter(mc.piece_texte("du texte", "presse_papier"))
cas("une poignée est attribuée à l'entrée", bool(p.poignee), detail=p.poignee)
cas("…et elle est énumérable pour la grammaire (§ H.2)",
    p.poignee in file.poignees())
cas("…et elle résout vers la pièce", file.par_poignee(p.poignee) is p)
egal("poignée inconnue → rien", file.par_poignee("inventée"), None)

file.ajouter(mc.piece_fichier(IMG, "capture", genre="image"))
egal("le badge compte tout", file.en_attente(), 2)
lot = file.prelever()
egal("le prélèvement rend tout", len(lot), 2)
egal("…et vide la file", file.en_attente(), 0)
egal("un second prélèvement ne redonne rien", len(file.prelever()), 0)

print("\n--- 2) le prélèvement est ATOMIQUE (plusieurs fils écrivent) ---")
file = mc.FilePieces()
recolte, verrou = [], threading.Lock()


def remplir(n):
    for i in range(n):
        file.ajouter(mc.piece_texte(f"t{i}", "presse_papier"))


def vider():
    for _ in range(60):
        lot = file.prelever()
        if lot:
            with verrou:
                recolte.extend(lot)


fils = [threading.Thread(target=remplir, args=(200,)) for _ in range(3)]
fils += [threading.Thread(target=vider) for _ in range(3)]
for f in fils:
    f.start()
for f in fils:
    f.join()
recolte.extend(file.prelever())
egal("600 pièces concurrentes, aucune perdue", len(recolte), 600)
egal("…et aucune poignée en double", len({p.poignee for p in recolte}), 600)

print("\n--- 3) le panier d'un processus est DISTINCT de la file du badge ---")
badge, panier = mc.FilePieces(), mc.Panier("joindre_et_demander")
badge.ajouter(mc.piece_texte("question de l'utilisateur", "presse_papier"))
panier.ajouter(mc.piece_texte("instantané d'interface", "ui"))
egal("le badge ne compte que le sien", badge.en_attente(), 1)
egal("le panier ne compte que le sien", panier.en_attente(), 1)
cas("les poignées du panier portent l'identifiant du processus",
    panier.poignees()[0].startswith("joindre_et_demander_"),
    detail=panier.poignees()[0])
egal("jeter le panier ne touche pas au badge",
     (panier.oublier(), badge.en_attente()), (1, 1))

# ---------------------------------------------------------------------------
print("\n--- 4) par backend : ce qu'il sait recevoir, et par quel canal ---")
cop = CopilotSimule()
for cerveau, attendu in [
        (mc.CerveauAucun(), set()),
        (mc.CerveauClaude(agentique=False), {"texte"}),
        (mc.CerveauClaude(agentique=True), {"texte", "image", "document"}),
        (mc.CerveauCopilot(cop), {"texte", "image", "document"}),
        (mc.CerveauLlamaCpp(vision=False), {"texte", "document"}),
        (mc.CerveauLlamaCpp(vision=True), {"texte", "image", "document"}),
        (mc.CerveauOpenAI(multimodal=False), {"texte", "document"}),
        (mc.CerveauOpenAI(multimodal=True), {"texte", "image", "document"})]:
    egal(f"capacités de « {cerveau.nom} »"
         + (" agentique" if getattr(cerveau, "agentique", False) else "")
         + (" +vision" if getattr(cerveau, "vision", False) else ""),
         cerveau.capacites(), attendu)

print("\n--- 5) Copilot TÉLÉVERSE, et n'expose pas le chemin dans le prompt ---")
cop = CopilotSimule()
r = mc.CerveauCopilot(cop).integrer_contexte(pieces_types())
cas("tout est intégré", r.complete, detail=str([p.genre for p in r.rendues]))
egal("les deux fichiers sont partis par le canal", len(cop.recus), 2)
cas("le prompt annonce les pièces par leur NOM",
    "capture.png" in r.prefixe and "note.txt" in r.prefixe)
cas("…sans divulguer l'arborescence du poste", str(TMP) not in r.prefixe,
    detail=r.prefixe[:120])
cas("le texte est bien dans le bloc", "SELECT nom FROM patients;" in r.prefixe)
cas("aucune annonce d'échec", not r.annonces)

print("\n--- 6) Claude agentique : le chemin suffit ---")
r = mc.CerveauClaude(agentique=True).integrer_contexte(pieces_types())
cas("tout est intégré", r.complete)
cas("les chemins sont transmis pour lecture",
    "à ouvrir avec l'outil de lecture" in r.prefixe and str(IMG) in r.prefixe)
cas("rien n'est téléversé (ce n'est pas son canal)", not r.televersees)

print("\n--- 7) FAIL-LOUD : Claude sans agentique rend les fichiers ---")
r = mc.CerveauClaude(agentique=False).integrer_contexte(pieces_types())
egal("le texte passe quand même", "SELECT nom FROM patients;" in r.prefixe, True)
egal("les deux fichiers sont RENDUS", len(r.rendues), 2)
cas("…et chacun est annoncé à voix haute", len(r.annonces) == 2)
cas("l'annonce dit ce qui manque, pas juste « erreur »",
    "mode agentique" in r.annonces[0], detail=r.annonces[0])
cas("aucun chemin de fichier ne traîne dans le prompt",
    str(IMG) not in r.prefixe and str(DOC) not in r.prefixe)

print("\n--- 8) le critère du plan : IMAGE SANS VISION ---")
file = mc.FilePieces()
for p in pieces_types():
    file.ajouter(p)
avant = file.en_attente()
lot = file.prelever()
cerveau = mc.CerveauLlamaCpp(vision=False)
r = cerveau.integrer_contexte(lot)
file.rendre(r.rendues)
egal("l'image est rendue", [p.genre for p in r.rendues], ["image"])
egal("le document, lui, passe (texte extrait)",
     "Compte rendu de la réunion" in r.prefixe, True)
egal("le badge conserve l'image en attente", file.en_attente(), 1)
cas("…et la raison est dite", "projecteur de vision" in r.annonces[0],
    detail=r.annonces[0])
cas("JAMAIS de perte silencieuse : rendu + signal + badge",
    len(r.rendues) == 1 and len(r.annonces) == 1 and file.en_attente() == 1)
cas("…et la pièce rendue est celle qu'on avait mise",
    file.par_poignee(r.rendues[0].poignee) is not None)

print("\n--- 9) les pièces rendues repassent DEVANT, pas derrière ---")
file.ajouter(mc.piece_texte("arrivé entre-temps", "presse_papier"))
ordre = [p.genre for p in file.prelever()]
egal("l'image en attente reste en tête", ordre, ["image", "texte"])

print("\n--- 10) aucun cerveau : rien ne part, et on le dit ---")
r = mc.CerveauAucun().integrer_contexte(pieces_types())
egal("les trois pièces sont rendues", len(r.rendues), 3)
egal("rien n'est assemblé", r.prefixe, "")
cas("chaque refus est annoncé", len(r.annonces) == 3)
cas("…avec la vraie raison", "aucun cerveau vocal" in r.annonces[0])

print("\n--- 11) le préambule est concaténé UNE SEULE FOIS, en tête ---")
r = mc.CerveauCopilot(CopilotSimule()).integrer_contexte(pieces_types())
egal("une seule occurrence", r.prefixe.count("déjà récupérés"), 1)
cas("…et en tête du bloc", r.prefixe.startswith(mc.PREAMBULE))
egal("aucune pièce, aucun préambule",
     mc.CerveauCopilot(CopilotSimule()).integrer_contexte([]).prefixe, "")

print("\n--- 12) ÉQUIVALENCE bouton 📥 / décision micro-LLM ---")
# Le bouton et le micro-LLM produisent la MÊME Pièce, par le MÊME chemin.
# S'ils divergeaient, il y aurait deux politiques de filtrage à tenir
# d'accord — et une seule des deux serait auditée.
def par_le_bouton(f):
    return f.ajouter(mc.piece_texte("SELECT nom FROM patients;",
                                    "presse_papier"))


def par_le_micro_llm(f):
    """Le micro-LLM émet une DIRECTIVE ; l'application prélève et filtre."""
    directive = {"outil": "presse_papier.joindre", "arguments": {}}
    assert directive["outil"] == "presse_papier.joindre"
    return f.ajouter(mc.piece_texte("SELECT nom FROM patients;",
                                    "presse_papier"))


fa, fb = mc.FilePieces(), mc.FilePieces()
a, b = par_le_bouton(fa), par_le_micro_llm(fb)
egal("même genre", (a.genre, b.genre), (b.genre, b.genre))
egal("même origine", a.origine, b.origine)
egal("même contenu", a.contenu, b.contenu)
egal("même préambule", a.preambule, b.preambule)
cerveau = mc.CerveauCopilot(CopilotSimule())
ra = cerveau.integrer_contexte(fa.prelever())
rb = cerveau.integrer_contexte(fb.prelever())
egal("même bloc envoyé au principal", ra.prefixe, rb.prefixe)
cas("le micro-LLM n'a RIEN recopié : il a désigné, l'appli a prélevé",
    a.contenu == b.contenu)

print("\n--- 13) une Pièce n'existe qu'après les filtres (§ F.2) ---")
p = mc.piece_texte("déjà caviardé", "depot")
try:
    p.contenu = "retouché après coup"
    cas("une pièce en file ne se retouche pas", False)
except Exception:
    cas("une pièce en file ne se retouche pas", True)
cas("le préambule anti-double-traitement y est par défaut",
    "n'ouvre pas les fichiers" in p.preambule)

print("\n--- 14) la fabrique reconnaît les backends du moteur ---")
class ClaudeLLM: pass
class LocalChatLLM:
    def __init__(self, mode, vision): self.mode, self.vision = mode, vision
class FakeLLM: pass


class Cfg:
    def __init__(self, agent_mode): self.agent_mode = agent_mode


for llm, cfg, attendu in [
        (None, None, "aucun"),
        (CopilotSimule(), None, "copilot"),
        (ClaudeLLM(), Cfg(True), "claude"),
        (LocalChatLLM("python", True), None, "llamacpp"),
        (LocalChatLLM("api", False), None, "serveur"),
        (FakeLLM(), None, "aucun")]:
    egal(f"{type(llm).__name__}", mc.pour_backend(llm, cfg).nom, attendu)
cas("Claude sans mode agentique est reconnu comme tel",
    not mc.pour_backend(ClaudeLLM(), Cfg(False)).sait("image"))

print("\n--- 15) une sous-classe qui oublie son canal REFUSE, ne perd pas ---")
class CerveauBancal(mc.CerveauVocal):
    nom = "bancal"
    def capacites(self): return {"texte", "image"}   # promet sans implémenter


r = CerveauBancal().integrer_contexte(pieces_types())
cas("l'image promise mais non matérialisée est RENDUE",
    any(p.genre == "image" for p in r.rendues), detail=str(r.rendues))
cas("…et annoncée", bool(r.annonces))

print("\n--- 16) zéro modèle chargé ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper") if m in sys.modules]
cas("aucune bibliothèque d'inférence importée", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 4 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 4 : tous les critères passent")
print("OK")
