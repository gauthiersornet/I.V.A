#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 0 — le socle de vérité (pur code, zéro appel modèle).

Critères du plan (`docs/plan_dev_etages.md`) :

  • une suite de descripteurs-fixtures valides et invalides, UN CAS PAR CLAUSE
    de `valider()` ;
  • la résolution de capacités vérifiée sur les trois situations types de M.4
    (LLM seul / VLM seul / les deux), DANS LES DEUX ORDRES ;
  • zéro modèle chargé pendant toute la suite.

La dernière clause n'est pas une intention : elle est vérifiée à la fin, en
regardant si `llama_cpp` a seulement été importé.

    python tests/etage0_socle.py
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_socle as ms
import micro_profils as mp
import micro_capacites as mc

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu_vrai=True, detail=""):
    bon = bool(obtenu) is bool(attendu_vrai)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if detail and not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def contient(pbs, fragment):
    return any(fragment in p for p in pbs)


# ---------------------------------------------------------------------------
# Le descripteur de référence : valide, et représentatif
# ---------------------------------------------------------------------------
def socle_valide() -> dict:
    """Une règle simple + un plan complet, tous deux exécutables.

    Le plan reproduit la forme canonique de la doctrine : décision → action →
    attente → oralisation → SORTIE. Le cycle qui revient sur la décision passe
    par une attente, donc il est légal (§ B.8).
    """
    return {
        "version": ms.VERSION,
        "actif": True,
        "garde_fous": {"tours_max": 12, "timeout_s": 60,
                       "appels_max_par_minute": 20},
        "voix_etapes": "essentiel",
        "voix_retours_techniques": "off",
        "outils": {nom: {"actif": True, "confirmation": "aucune"}
                   for nom in __import__("micro_outils").OUTILS},
        "regles": [{
            "id": "monter_presse_papier",
            "titre": "Monter le presse-papier quand l'utilisateur y renvoie",
            "actif": True,
            "evenement": "prompt_utilisateur",
            "moment": "avant",
            "systeme": "Tu prépares une demande avant envoi.",
            "prompt": "Demande : {{user_prompt}}\n"
                      "Presse-papier : {{presse_papier_type_present}}",
            "outils": ["presse_papier.joindre", "flux.transmettre"],
            "fallback": "flux.transmettre",
            "exige": ["arbitrage"],
            "sortie": {"max_tokens": 200, "temperature": 0.0},
        }],
        "processus": [{
            "id": "joindre_et_demander",
            "titre": "Joindre puis demander au principal",
            "etat_initial": "choisir",
            "declencheur": {"evenement": "prompt_utilisateur",
                            "moment": "avant"},
            "garde_fous": {"tours_max": 8, "timeout_s": 90,
                           "sur_place_max": 3},
            "sortie_defaut": "SORTIE.abandon",
            "etats": {
                "choisir": {
                    "type": "decision",
                    "prompt": "État {{etat_courant}} — demande "
                              "{{user_prompt}}. {{erreur_precedente}}",
                    "attendu": ["presse_papier.joindre", "flux.transmettre"],
                    "transitions": {"presse_papier.joindre": "relayer",
                                    "flux.transmettre": "relayer"},
                    "fallback": "SORTIE.abandon",
                    "exige": ["arbitrage"],
                    "gabarit": "Je prépare ta demande.", "essentiel": True,
                },
                "relayer": {
                    "type": "action",
                    "transitions": {"*": "attendre_retour"},
                    "fallback": "SORTIE.erreur",
                },
                "attendre_retour": {
                    "type": "attente",
                    "transitions": {"*": "oraliser", "rien": "choisir"},
                    "fallback": "SORTIE.abandon",
                },
                "oraliser": {
                    "type": "action",
                    "transitions": {"*": "fin"},
                    "fallback": "SORTIE.erreur",
                },
                "fin": {"type": "SORTIE.succes", "fallback": "SORTIE.succes"},
            },
        }],
    }


print("=" * 72)
print("ÉTAGE 0 — socle de vérité")
print("=" * 72)

print("\n--- 0) le descripteur de référence passe la douane ---")
base = socle_valide()
pbs = ms.valider(base)
cas("aucune anomalie sur un descripteur valide", not pbs, detail=str(pbs[:3]))

s = ms.construire(base)
cas("1 règle active", len(s.actives()) == 1)
cas("1 processus armable", len(s.processus_actifs()) == 1)
# § B.7 — « frozen » ne suffit pas : un dict d'attribut resterait modifiable,
# et un plan chargé pourrait se réécrire lui-même (ce que B.5 interdit).
proc = s.processus["joindre_et_demander"]
etat = proc.etats["choisir"]



def _ajouter_etat():
    proc.etats["intrus"] = etat


def _detourner_transition():
    etat.transitions["presse_papier.joindre"] = "fin"


def _reecrire_prompt():
    etat.prompt = "un autre prompt"


def _changer_depart():
    proc.etat_initial = "relayer"


for essai, faire in (("le dico d'états", _ajouter_etat),
                     ("la table de transitions", _detourner_transition),
                     ("un attribut d'état", _reecrire_prompt),
                     ("un attribut de processus", _changer_depart)):
    try:
        faire()
        cas(f"{essai} refuse la mutation", False, detail="mutation acceptée !")
    except (TypeError, AttributeError) as e:
        cas(f"{essai} refuse la mutation", True)


# ---------------------------------------------------------------------------
# Un cas par clause de valider()
# ---------------------------------------------------------------------------
def muter(f):
    d = copy.deepcopy(base)
    f(d)
    return ms.valider(d)


print("\n--- 1) clauses générales ---")
cas("version inattendue rejetée",
    contient(muter(lambda d: d.__setitem__("version", 1)), "Version 1"))
cas("verbosité inconnue rejetée",
    contient(muter(lambda d: d.__setitem__("voix_etapes", "beaucoup")),
             "voix_etapes"))
cas("outil inconnu au catalogue rejeté",
    contient(muter(lambda d: d["outils"].__setitem__("magie.faire", {})),
             "Outil inconnu"))
cas("confirmation inconnue rejetée",
    contient(muter(lambda d: d["outils"]["presse_papier.joindre"]
                   .__setitem__("confirmation", "peut-être")), "confirmation"))
cas("identifiants de règle en double rejetés",
    contient(muter(lambda d: d["regles"].append(copy.deepcopy(d["regles"][0]))),
             "Deux règles"))

print("\n--- 2) clauses des règles simples ---")
cas("événement inconnu rejeté",
    contient(muter(lambda d: d["regles"][0].__setitem__("evenement", "orage")),
             "événement inconnu"))
cas("moment impossible rejeté",
    contient(muter(lambda d: d["regles"][0].__setitem__("moment", "apres")),
             "moment « apres » impossible"))
cas("placeholder inconnu rejeté",
    contient(muter(lambda d: d["regles"][0].__setitem__(
        "prompt", "{{meteo_demain}}")), "n'existe pas"))
cas("{{conversation}} nommément retirée (§ D.2)",
    contient(muter(lambda d: d["regles"][0].__setitem__(
        "prompt", "{{conversation}}")), "echange_courant"))
cas("variable de processus interdite dans une règle simple",
    contient(muter(lambda d: d["regles"][0].__setitem__(
        "prompt", "{{etat_courant}}")), "n'existe pas"))
cas("outil inconnu dans une règle rejeté",
    contient(muter(lambda d: d["regles"][0]["outils"].append("magie.faire")),
             "outil inconnu"))
cas("outil désactivé au catalogue rejeté",
    contient(muter(lambda d: d["outils"]["presse_papier.joindre"]
                   .__setitem__("actif", False)), "désactivé"))
cas("outil hors de son moment rejeté",
    contient(muter(lambda d: d["regles"][0]["outils"]
                   .append("presse_papier.ecrire")), "ne s'applique qu'en"))
cas("règle sans outil rejetée",
    contient(muter(lambda d: d["regles"][0].__setitem__("outils", [])),
             "aucune action possible"))
cas("fallback obligatoire (§ A.3-3)",
    contient(muter(lambda d: d["regles"][0].pop("fallback")), "obligatoire"))
cas("fallback qui ne désigne rien rejeté",
    contient(muter(lambda d: d["regles"][0].__setitem__("fallback", "magie")),
             "fallback « magie »"))
cas("réessai sans {{erreur_precedente}} rejeté (§ B.6)",
    contient(muter(lambda d: d["regles"][0].__setitem__("essais_max", 3)),
             "même coup"))
cas("réessai AVEC {{erreur_precedente}} accepté",
    not contient(muter(lambda d: (d["regles"][0].__setitem__("essais_max", 3),
                                  d["regles"][0].__setitem__(
                                      "prompt", d["regles"][0]["prompt"]
                                      + " {{erreur_precedente}}"))),
                 "même coup"))
cas("champ « boucle » v1 refusé nommément (§ A.4)",
    contient(muter(lambda d: d["regles"][0].__setitem__(
        "boucle", {"actif": True, "tours_max": 6})), "a disparu"))
cas("capacité inconnue rejetée",
    contient(muter(lambda d: d["regles"][0].__setitem__("exige", ["magie"])),
             "capacité inconnue"))
cas("cerveau inconnu rejeté",
    contient(muter(lambda d: d["regles"][0].__setitem__("cerveaux", ["gpt"])),
             "cerveau inconnu"))
cas("plafond de prompt contrôlé (§ D.4)",
    contient(muter(lambda d: d["regles"][0].__setitem__(
        "prompt", "x" * 7000)), "plafond"))

print("\n--- 3) clauses des processus ---")
E = lambda d: d["processus"][0]["etats"]
cas("état initial inexistant rejeté",
    contient(muter(lambda d: d["processus"][0].__setitem__(
        "etat_initial", "nulle_part")), "inexistant"))
cas("garde-fous absents rejetés",
    contient(muter(lambda d: d["processus"][0].pop("garde_fous")),
             "garde_fous"))
cas("sortie_defaut absente rejetée",
    contient(muter(lambda d: d["processus"][0].pop("sortie_defaut")),
             "sortie_defaut"))
cas("type de nœud inconnu rejeté",
    contient(muter(lambda d: E(d)["relayer"].__setitem__("type", "magique")),
             "type « magique » inconnu"))
cas("terminal SORTIE.* inconnu rejeté",
    contient(muter(lambda d: E(d)["fin"].__setitem__("type", "SORTIE.gloire")),
             "terminal"))
cas("décision sans « attendu » rejetée",
    contient(muter(lambda d: E(d)["choisir"].__setitem__("attendu", [])),
             "rien à arbitrer"))
cas("plus de 8 choix rejetés (§ A.3-2)",
    contient(muter(lambda d: E(d)["choisir"].__setitem__(
        "attendu", ["flux.transmettre"] * 9)), "borne le nombre à 8"))
cas("transition sur une action hors « attendu » rejetée",
    contient(muter(lambda d: E(d)["choisir"]["transitions"]
                   .__setitem__("ecran.capturer", "relayer")),
             "inatteignable"))
cas("transition vers un état inexistant rejetée",
    contient(muter(lambda d: E(d)["choisir"]["transitions"]
                   .__setitem__("flux.transmettre", "ailleurs")),
             "état inexistant"))
cas("fallback d'état absent rejeté",
    contient(muter(lambda d: E(d)["relayer"].pop("fallback")), "obligatoire"))
cas("fallback vers un état inexistant rejeté",
    contient(muter(lambda d: E(d)["relayer"].__setitem__("fallback", "ailleurs")),
             "fallback vers l'état inexistant"))
cas("état inatteignable rejeté (code mort)",
    contient(muter(lambda d: E(d).__setitem__("orphelin", {
        "type": "action", "transitions": {"*": "fin"},
        "fallback": "SORTIE.erreur"})), "inatteignable depuis"))
cas("piège topologique rejeté (aucune SORTIE atteignable)",
    contient(muter(lambda d: (
        E(d).__setitem__("piege", {"type": "attente",
                                   "transitions": {"*": "piege"},
                                   "fallback": "piege"}),
        E(d)["choisir"]["transitions"].__setitem__("flux.transmettre", "piege"))),
        "piège topologique"))
cas("cycle machine rejeté (§ B.8)",
    contient(muter(lambda d: E(d)["relayer"]["transitions"]
                   .__setitem__("*", "choisir")), "cycle machine"))
cas("…mais le même cycle passant par une « attente » est LÉGAL",
    not contient(muter(lambda d: E(d)["attendre_retour"]["transitions"]
                       .__setitem__("recommencer", "choisir")),
                 "cycle machine"))
cas("placeholder d'état inconnu rejeté",
    contient(muter(lambda d: E(d)["choisir"].__setitem__(
        "prompt", "{{meteo}}")), "n'existe pas"))
cas("réessai d'état sans {{erreur_precedente}} rejeté",
    contient(muter(lambda d: E(d)["choisir"].__setitem__(
        "prompt", "{{user_prompt}}")), "même coup"))
cas("un nœud d'ACTION n'est pas soumis au canal d'erreur",
    not contient(muter(lambda d: E(d)["relayer"].__setitem__("essais_max", 3)),
                 "même coup"))
cas("mode de question inconnu rejeté (§ N.1)",
    contient(muter(lambda d: E(d)["relayer"].update(
        {"type": "question", "mode_question": "telepathie"})), "mode de question"))
cas("capacité d'état inconnue rejetée",
    contient(muter(lambda d: E(d)["choisir"].__setitem__("exige", ["magie"])),
             "capacité inconnue"))
cas("processus en double rejeté",
    contient(muter(lambda d: d["processus"].append(
        copy.deepcopy(d["processus"][0]))), "Deux processus"))

print("\n--- 4) invalide ⇒ INERTE, pas absent (§ B.4) ---")
d = copy.deepcopy(base)
d["processus"][0]["etats"]["relayer"]["transitions"]["*"] = "choisir"   # cycle
s2 = ms.construire(d)
cas("le processus fautif est chargé", "joindre_et_demander" in s2.processus)
cas("…mais marqué inerte", s2.processus["joindre_et_demander"].inerte)
cas("…avec le motif lisible",
    "cycle machine" in s2.processus["joindre_et_demander"].motif_inertie)
cas("…et hors des armables", not s2.processus_actifs())
cas("la règle saine, elle, reste active", len(s2.actives()) == 1)

# ---------------------------------------------------------------------------
# Profils (§ G)
# ---------------------------------------------------------------------------
print("\n--- 5) profils : liste blanche et fusion en couches ---")
prof_defaut = {"id": "defaut", "defaut": True,
               "regles": {"monter_presse_papier": {
                   "systeme": "SYSTEME DÉFAUT",
                   "sortie": {"temperature": 0.1}}}}
prof_famille = {"id": "qwen", "familles": ["qwen2.5"],
                "regles": {"monter_presse_papier": {"prompt": "PROMPT QWEN "
                                                              "{{user_prompt}}"}}}
prof_exact = {"id": "coder3b",
              "modeles": ["qwen2.5-coder-3b-instruct-q4_k_m"],
              "regles": {"monter_presse_papier": {"actif": False}},
              "processus": {"joindre_et_demander": {"etats": {
                  "choisir": {"prompt": "EXACT {{erreur_precedente}}"}}}}}
profils = [prof_exact, prof_famille, prof_defaut]   # ordre d'arrivée quelconque

couches = mp.couches_pour("qwen2.5-coder-3b-instruct-q4_k_m.gguf", profils)
cas("les trois couches s'appliquent dans l'ordre défaut→famille→exact",
    [b for b, _ in couches] == ["defaut", "famille", "exact"],
    detail=str([b for b, _ in couches]))

effectif, anomalies = mp.resoudre(base, "qwen2.5-coder-3b-instruct-q4_k_m.gguf",
                                  profils)
r = effectif["regles"][0]
cas("le systeme vient du défaut", r["systeme"] == "SYSTEME DÉFAUT")
cas("le prompt vient de la famille", r["prompt"].startswith("PROMPT QWEN"))
cas("l'activation vient de l'exact", r["actif"] is False)
cas("ce que personne ne redéfinit reste du socle",
    r["outils"] == base["regles"][0]["outils"])
cas("la sortie fusionne champ par champ",
    r["sortie"]["temperature"] == 0.1 and r["sortie"]["max_tokens"] == 200)
cas("le badge dit d'où vient ce qui s'exécute", r["_profil"] == "exact")
cas("l'état de processus est bien touché",
    effectif["processus"][0]["etats"]["choisir"]["prompt"].startswith("EXACT"))
cas("aucune anomalie sur des profils légitimes", not anomalies)

cas("un GGUF sans profil retombe sur le défaut",
    [b for b, _ in mp.couches_pour("mistral-7b.gguf", profils)] == ["defaut"])

pirate = {"id": "pirate", "defaut": True,
          "regles": {"monter_presse_papier": {"outils": ["fichiers.ecrire"]}}}
cas("un profil qui élargit les outils est rejeté (§ G.2)",
    contient(mp.valider_profil(pirate), "hors liste blanche"))
pirate2 = {"id": "p2", "defaut": True,
           "regles": {"monter_presse_papier": {"fallback": "rien"}}}
cas("un profil qui touche un fallback est rejeté",
    contient(mp.valider_profil(pirate2), "hors liste blanche"))
pirate3 = {"id": "p3", "defaut": True,
           "processus": {"joindre_et_demander": {
               "etats": {"choisir": {"transitions": {"*": "fin"}}}}}}
cas("un profil qui touche une transition est rejeté",
    contient(mp.valider_profil(pirate3), "hors liste blanche"))
pirate4 = {"id": "p4", "defaut": True,
           "processus": {"joindre_et_demander": {"etat_initial": "relayer"}}}
cas("un profil qui touche la topologie est rejeté",
    contient(mp.valider_profil(pirate4), "hors liste blanche"))
pirate5 = {"id": "p5", "defaut": True,
           "regles": {"monter_presse_papier": {"sortie": {"n_ctx": 8192}}}}
cas("un profil qui borne au-delà de sortie.* est rejeté",
    contient(mp.valider_profil(pirate5), "hors liste blanche"))

eff2, ano2 = mp.resoudre(base, "n-importe.gguf", [pirate])
cas("un profil invalide est écarté EN ENTIER, pas appliqué à moitié",
    eff2["regles"][0]["outils"] == base["regles"][0]["outils"] and bool(ano2))

# ---------------------------------------------------------------------------
# Capacités (§ M.4) — les trois situations types, dans les DEUX ordres
# ---------------------------------------------------------------------------
print("\n--- 6) typage automatique (§ M.4) ---")
t, c = mc.typer("qwen2.5-coder-3b-instruct-q4_k_m.gguf")
cas("GGUF sans mmproj → LLM, arbitrage+redaction natifs",
    t == "LLM" and c.natives == frozenset(("arbitrage", "redaction")))
cas("…et JAMAIS de repli vision (contrainte physique)",
    not (c.toutes() & {"vlm_general", "vlm_grounding"}))

t, c = mc.typer("llava-1.6-7b.gguf", mmproj="llava.mmproj-f16.gguf")
cas("GGUF avec mmproj → VLM, vision native",
    t == "VLM" and "vlm_general" in c.natives)
cas("…arbitrage et redaction en REPLI, pas en natif",
    c.replis == frozenset(("arbitrage", "redaction"))
    and "arbitrage" not in c.natives)
cas("…sans grounding pour une famille inconnue",
    "vlm_grounding" not in c.toutes())

t, c = mc.typer("UI-TARS-1.5-7B.Q4_K_M.gguf", mmproj="UI-TARS.mmproj-Q8_0.gguf")
cas("famille de grounding reconnue", "vlm_grounding" in c.natives)

_, c = mc.typer("qwen2.5-3b.gguf", surcharge=["arbitrage", "vlm_general"])
cas("la surcharge experte ne peut pas inventer des pixels",
    c.toutes() == frozenset(("arbitrage",)))

print("\n--- 7) résolution : natif > repli, l'ordre ne départage qu'à égalité ---")
LLM = mc.Modele("coder3b", "qwen2.5-coder-3b.gguf", "LLM",
                mc.typer("qwen2.5-coder-3b.gguf")[1])
VLM = mc.Modele("uitars", "UI-TARS-1.5-7B.gguf", "VLM",
                mc.typer("UI-TARS-1.5-7B.gguf",
                         mmproj="UI-TARS.mmproj.gguf")[1])

for ordre, libelle in (([LLM, VLM], "LLM déclaré d'abord"),
                       ([VLM, LLM], "VLM déclaré d'abord")):
    a = mc.resoudre(["arbitrage"], ordre)
    v = mc.resoudre(["vlm_grounding"], ordre)
    cas(f"LLM+VLM, {libelle} : l'arbitrage va à l'instruct",
        a.ident == "coder3b" and a.niveau == "natif",
        detail=f"{a.ident}/{a.niveau}")
    cas(f"LLM+VLM, {libelle} : la vision va au VLM",
        v.ident == "uitars" and v.niveau == "natif",
        detail=f"{v.ident}/{v.niveau}")

a = mc.resoudre(["arbitrage"], [LLM])
v = mc.resoudre(["vlm_general"], [LLM])
cas("LLM seul : arbitrage natif", a.ident == "coder3b" and a.niveau == "natif")
cas("LLM seul : la vision est INERTE, avec sa raison",
    v.inerte and "vlm_general" in v.raison, detail=v.raison)

a = mc.resoudre(["arbitrage"], [VLM])
v = mc.resoudre(["vlm_general"], [VLM])
cas("VLM seul : il fait tout — arbitrage en repli",
    a.ident == "uitars" and a.niveau == "repli", detail=f"{a.ident}/{a.niveau}")
cas("VLM seul : vision en natif", v.ident == "uitars" and v.niveau == "natif")

autre = mc.Modele("mistral", "mistral-7b.gguf", "LLM",
                  mc.typer("mistral-7b.gguf")[1])
ex = mc.resoudre(["arbitrage"], [LLM, autre])
cas("deux instruct : l'ordre départage les vrais ex æquo",
    ex.ident == "coder3b" and "premier déclaré" in ex.raison, detail=ex.raison)
ex = mc.resoudre(["arbitrage"], [autre, LLM])
cas("…et il départage dans l'autre sens aussi", ex.ident == "mistral")

multi = mc.resoudre(["vlm_general", "arbitrage"], [LLM, VLM])
cas("exigence composée : seul un modèle qui couvre TOUT est retenu",
    multi.ident == "uitars" and multi.niveau == "repli",
    detail=f"{multi.ident}/{multi.niveau}")
cas("exigence impossible → inerte",
    mc.resoudre(["vlm_grounding"], [LLM]).inerte)
cas("capacité inconnue → inerte, nommément",
    "capacité inconnue" in mc.resoudre(["magie"], [LLM, VLM]).raison)

plan = mc.plan_affectations(
    {"choisir": ["arbitrage"], "regarder": ["vlm_general"],
     "pointer": ["vlm_grounding"]}, [LLM])
cas("le plan d'affectation montre ce qui vient de devenir inerte",
    plan["choisir"].ident == "coder3b" and plan["regarder"].inerte
    and plan["pointer"].inerte)

print("\n--- 8) le socle sait dire ce qu'un plan exige ---")
cas("exigences agrégées du processus",
    s.processus["joindre_et_demander"].exigences() == frozenset(("arbitrage",)))
mo = __import__("micro_outils")
cas("la table risque→outil couvre tout le catalogue",
    set(mo.RISQUES) == set(mo.OUTILS),
    detail=str(set(mo.OUTILS) ^ set(mo.RISQUES)))
cas("toutes les classes déclarées sont connues du socle",
    set(mo.RISQUES.values()) | set(mo.RISQUES_PRINCIPAL.values())
    <= set(ms.RISQUES))
cas("aucun outil de destruction n'est arbitrable seul (§ Q.1)",
    "destruction" not in ms.RISQUES_ARBITRABLES)
# L'invariant qui compte (§ Q.1) — et il vaut d'être vérifié à chaque ajout au
# catalogue : ce que l'arbitre peut déclencher SEUL reste réversible et local.
# Un outil au-delà n'est pas interdit, il exige une signature humaine à chaque
# fois. Le clavier de la dictée est le premier de cette catégorie ; le test
# rend la liste VISIBLE, pour qu'aucun ajout n'y entre par inadvertance.
hors_arbitre = sorted(n for n, r in mo.RISQUES.items()
                      if r not in ms.RISQUES_ARBITRABLES)
cas("l'arbitre ne déclenche seul que du réversible et local",
    hors_arbitre == ["dictee.armer_clavier"], detail=str(hors_arbitre))
cas("aucun outil du micro-LLM ne sort sur le réseau ni ne détruit",
    not ({"reseau", "destruction"} & set(mo.RISQUES.values())),
    detail=str(sorted(set(mo.RISQUES.values()))))
cas("…alors que les outils du PRINCIPAL, eux, sont classés jusque-là",
    {"execution", "reseau"} <= set(mo.RISQUES_PRINCIPAL.values()))

print("\n--- 9) une Pièce n'existe qu'après les filtres (§ F.2) ---")
p = ms.Piece(genre="texte", origine="presse_papier", horodatage="12:00",
             contenu="déjà filtré", preambule="ne rouvre pas")
cas("une pièce se crée", p.contenu == "déjà filtré")
try:
    p.contenu = "retouche"
    cas("une pièce filtrée ne se retouche pas", False)
except Exception:
    cas("une pièce filtrée ne se retouche pas", True)
for mauvais, titre in (
        (dict(genre="son", origine="x", horodatage="t", contenu="a"),
         "genre inconnu refusé"),
        (dict(genre="texte", origine="x", horodatage="t"),
         "pièce qui ne matérialise rien refusée")):
    try:
        ms.Piece(**mauvais)
        cas(titre, False)
    except ValueError:
        cas(titre, True)

# ---------------------------------------------------------------------------
print("\n--- 10) zéro modèle chargé pendant toute la suite ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper") if m in sys.modules]
cas("aucune bibliothèque d'inférence importée", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 0 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 0 : tous les critères passent")
print("OK")
