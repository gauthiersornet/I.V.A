#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 1 — le BRANCHEMENT de la palette sur l'interface.

Les variables communes de § E.2 et `ui_instantane` de § E.7 ne sont connues
que de l'interface : les interrupteurs, le badge de la file, l'onglet ouvert.
Le moteur sait ce qui s'est passé ; l'interface sait dans quel cadre. Ce
fichier vérifie que la composition des deux produit un micro-contexte complet,
juste, et qui suit l'état RÉEL — pas l'état supposé.

    python tests/etage1_branchement.py
"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_socle as ms
import micro_palette as mpal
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


class Micro:
    def __init__(self): self.mute_ = False
    def is_muted(self): return self.mute_
    def mute(self): self.mute_ = True
    def unmute(self): self.mute_ = False


class PressePapier:
    """Presse-papier simulé : on choisit ce qu'il contient RÉELLEMENT."""
    def __init__(self, types=()): self.types = set(types)
    def types_presents(self): return set(self.types)


def faux_agent(**kw):
    a = types.SimpleNamespace()
    a.cfg = va.Config()
    a.cfg.agent_workdir = str(Path(__file__).resolve().parent)
    a.cfg.capture_mode = "plein"
    a.cfg.offline_models = False
    a.cfg.confidentiality_level = "rgpd"
    a.cfg.local_image_privacy = "describe"
    a.cfg.local_doc_privacy = "anonymize"
    a.mic = Micro()
    a.presse = PressePapier(kw.pop("presse", ()))
    a.presse_active = a.presse_image = a.presse_ecriture = True
    a.presse_disponible = lambda: True
    a.set_presse_active = lambda v: setattr(a, "presse_active", v) or v
    a.set_presse_image = lambda v: setattr(a, "presse_image", v) or v
    a.set_presse_ecriture = lambda v: setattr(a, "presse_ecriture", v) or v
    a.queued_count = lambda: 0
    a._last_speaker = "Gauthier"
    a.ROLE_FULL, a.ROLE_PARTIAL, a.ROLE_IGNORED = "full", "partial", "ignored"
    a.voice_roles = {"Gauthier": "full"}
    a.role_of = lambda n: a.voice_roles.get(n, "full")
    a.en_attente_de_jonction = lambda: kw.pop("attente", 0)
    for k, v in kw.items():
        setattr(a, k, v)
    return a


print("=" * 72)
print("ÉTAGE 1 — branchement sur l'interface")
print("=" * 72)

app = g.VoiceAgentGUI(g.ROOT_CLS())
app.root.update()

print("\n--- 1) moteur arrêté : le cadre existe déjà, et il est HONNÊTE ---")
val, manq = app._contexte_micro("prompt_utilisateur",
                                {"user_prompt": "bonjour"})
egal("le locuteur est inconnu, pas inventé", val["locuteur"], "Inconnu")
egal("son rôle aussi", val["locuteur_role"], "inconnu")
cas("les interrupteurs sont dits « ? », pas supposés ouverts",
    "micro:?" in val["etat_autorisations"], detail=val["etat_autorisations"])
egal("aucun presse-papier lisible sans moteur",
     val["presse_papier_type_present"], "vide")
cas("l'onglet courant est publié", "onglet=" in app._ui_instantane())
cas("…mais ui_instantane n'existe QUE dans un processus (§ E.7)",
    "ui_instantane" not in val)

print("\n--- 2) moteur démarré : les communes sont toutes remplies ---")
app.agent, app.state = faux_agent(presse={"texte"}), "listen"
app.root.update()
val, manq = app._contexte_micro("prompt_utilisateur",
                                {"user_prompt": "regarde mon presse-papier"})
communes = set(ms.VARIABLES_COMMUNES)
cas("aucune commune manquante", not (communes & set(manq)),
    detail=str(sorted(communes & set(manq))))
for nom in sorted(communes):
    print(f"      {nom:24s} = {val.get(nom, '—')[:60]}")

print("\n--- 3) chaque valeur respecte son type et sa borne ---")
hors = []
for nom, rendu in val.items():
    var = ms.variables_de("prompt_utilisateur").get(nom)
    if var is None:
        continue
    if len(rendu) > var.pire_cas():
        hors.append(f"{nom}: {len(rendu)}>{var.pire_cas()}")
    if var.type == "cat" and rendu not in var.options:
        hors.append(f"{nom}: « {rendu} » hors {var.options}")
cas("aucune valeur hors type ni hors borne", not hors, detail=str(hors))

print("\n--- 4) le contexte suit l'état RÉEL des interrupteurs ---")
avant = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
app._toggle_mute()                       # coupe le micro
app.root.update()
apres = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
cas("micro ouvert annoncé « on »", "micro:on" in avant["etat_autorisations"])
cas("micro coupé annoncé « off »", "micro:off" in apres["etat_autorisations"],
    detail=apres["etat_autorisations"])
app._toggle_mute()

app.agent.cfg.capture_mode = "off"
etat = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
cas("le mode de capture remonte tel quel", "ecran:off" in etat["etat_autorisations"])
app.agent.cfg.capture_mode = "plein"

print("\n--- 5) presse-papier : ce qui est LÀ, et ce qui est PERMIS ---")
for contenu, presse_on, img_on, attendu, pourquoi in [
        ({"texte"}, True, True, "texte", "du texte, lecture autorisée"),
        ({"image"}, True, True, "image", "une image, lecture autorisée"),
        ({"texte", "image"}, True, True, "les_deux",
         "les deux formats à la fois — un copier de navigateur en dépose deux"),
        ({"texte"}, False, True, "vide",
         "du texte, mais la lecture est coupée : rien n'est annoncé"),
        ({"texte", "image"}, True, False, "texte",
         "les images sont coupées : seul le texte est annoncé"),
        (set(), True, True, "vide", "presse-papier vide"),
        ({"fichier"}, True, True, "vide",
         "un fichier n'est ni du texte ni une image pour cette variable")]:
    app.agent.presse.types = contenu
    app.agent.presse_active, app.agent.presse_image = presse_on, img_on
    v = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
    egal(pourquoi, v["presse_papier_type_present"], attendu)

app.agent.presse_active = app.agent.presse_image = True
app.agent.presse.types = {"texte"}

print("\n--- 6) le rôle du locuteur vient du carnet ---")
for role, attendu in (("full", "active"), ("partial", "partielle"),
                      ("ignored", "ignoree"), ("inventé", "inconnu")):
    app.agent.voice_roles["Gauthier"] = role
    v = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
    egal(f"rôle « {role} »", v["locuteur_role"], attendu)
app.agent.voice_roles["Gauthier"] = "full"

print("\n--- 7) ui_instantane : l'onglet COURANT, pas l'application entière ---")
app.nb.select(app.tab_pages["models"])
app.root.update()
ui_modeles = app._ui_instantane()
app.nb.select(app.tab_pages["agentic"])
app.root.update()
ui_agentic = app._ui_instantane()
cas("l'onglet Modèles publie ses champs", "llm_backend=" in ui_modeles)
cas("…et pas ceux de l'onglet Agentic", "agent_workdir=" not in ui_modeles)
cas("l'onglet Agentic publie les siens", "agent_workdir=" in ui_agentic)
cas("…et pas ceux des Modèles", "llm_backend=" not in ui_agentic)
cas("le mode expert est publié partout (§ « * »)",
    "expert_mode=" in ui_modeles and "expert_mode=" in ui_agentic)
cas("l'instantané tient dans sa borne",
    len(mpal.formater(ms.VARIABLES_PROCESSUS["ui_instantane"], ui_agentic))
    <= ms.VARIABLES_PROCESSUS["ui_instantane"].borne)
print(f"      {ui_modeles[:110]}…")

print("\n--- 8) tout champ du registre est vraiment lisible ---")
casses = []
for ident, (onglet, lire) in g.CHAMPS_INTERFACE.items():
    if onglet not in app.tab_pages and onglet != "*":
        casses.append(f"{ident}: onglet « {onglet} » inconnu")
        continue
    try:
        lire(app)
    except Exception as e:
        casses.append(f"{ident}: {type(e).__name__}")
cas("aucun accesseur cassé", not casses, detail=str(casses))

print("\n--- 9) la config VIVANTE prime sur celle de l'interface ---")
app.agent.cfg.confidentiality_level = "sante"
v = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
cas("le cran du moteur en marche est publié",
    "cran=sante" in v["config_confidentialite"],
    detail=v["config_confidentialite"])
app.agent = None
v = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
cas("moteur arrêté : on retombe sur la config de l'interface",
    "cran=sante" not in v["config_confidentialite"])

print("\n--- 10) le cerveau est traduit dans le vocabulaire fermé ---")
app.agent = faux_agent(presse={"texte"})
for cle, attendu in g.CERVEAU_PALETTE.items():
    app.brain_box.current([k for k, _ in g.BRAINS].index(cle))
    app._apply_brain()
    app.root.update()
    v = app._contexte_micro("prompt_utilisateur", {"user_prompt": "x"})[0]
    egal(f"cerveau « {cle} »", v["cerveau"], attendu)
cas("toutes les clés de BRAINS sont traduites",
    set(g.CERVEAU_PALETTE) == {k for k, _ in g.BRAINS},
    detail=str({k for k, _ in g.BRAINS} ^ set(g.CERVEAU_PALETTE)))
cas("…vers le vocabulaire fermé de la palette, sans invention",
    set(g.CERVEAU_PALETTE.values()) <= set(ms.CERVEAUX))

print("\n--- 11) un événement de processus reçoit ui_instantane ---")
v, _ = app._contexte_micro("prompt_utilisateur",
                           {"user_prompt": "x", "etat_courant": "choisir",
                            "essai": 1}, processus=True)
cas("ui_instantane publié en processus", bool(v.get("ui_instantane")))
cas("…et absent hors processus",
    "ui_instantane" not in app._contexte_micro(
        "prompt_utilisateur", {"user_prompt": "x"})[0])

print("\n--- 12) les capteurs ne reçoivent aucun contexte conversationnel ---")
v, _ = app._contexte_micro("presse_papier_change",
                           {"presse_papier": "SELECT 1;"})
cas("pas de user_prompt sur un capteur", "user_prompt" not in v)
egal("la nature est déduite", v["presse_papier_nature"], "code")

app.root.destroy()
print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 1 (branchement) : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 1 (branchement) : tous les critères passent")
print("OK")
