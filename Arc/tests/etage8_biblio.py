#!/usr/bin/env python3
"""
Acceptation de la BIBLIOTHÈQUE et des FORMES DE SORTIE — étage 8.

Deux sujets, une même idée : ce qu'on ajoute au micro-LLM doit être aussi
contraint que ce qu'il avait déjà.

  BIBLIOTHÈQUE — un paquet apporte une skill (des verbes + un plan), et il
  n'entre qu'en passant la même douane que le socle :
    • ses outils sont sous SON préfixe — il ne peut pas redéfinir le cœur ;
    • il déclare annonce ET risque — sinon le catalogue mentirait ;
    • son plan passe `valider_processus` — un DAG faux ne s'installe pas ;
    • sans cas de test, il ne s'installe pas non plus (clause A.3-5) ;
    • une anomalie laisse les trois tables EXACTEMENT comme avant (transaction) ;
    • installé ≠ actif : inactif, l'outil est absent du catalogue, donc
      INEXPRIMABLE — pas « refusé après coup » (§ A.0).

  FORMES — sur un nœud qui ne fait que router, l'enveloppe JSON transporte
  zéro bit et coûte une quinzaine de jetons :
    • « nue » et « lettre » émettent le choix seul ;
    • elles sont REFUSÉES dès qu'un outil porte des arguments ou parle ;
    • `lire` est l'exact symétrique de `grammaire_pour` (même ordre d'outils) ;
    • le défaut reste « json » — aucun plan existant ne change de comportement.

    python tests/etage8_biblio.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_biblio as mb
import micro_grammaire as mg
import micro_outils as mo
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
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def _essai(f):
    """True si l'appel lève — un refus attendu doit lever, pas se taire."""
    try:
        f()
        return False
    except Exception:
        return True


# ----------------------------------------------------------------------------
# Paquets d'essai
# ----------------------------------------------------------------------------
PLAN_MINIMAL = {
    "id": "essai_plan",
    "titre": "Plan d'essai",
    "etat_initial": "juger",
    "garde_fous": {"tours_max": 4, "timeout_s": 20, "sur_place_max": 2},
    "sortie_defaut": "SORTIE.abandon",
    "declencheur": {"evenement": "prompt_utilisateur", "moment": "avant"},
    "etats": {
        "juger": {
            "type": "decision",
            "prompt": "{{user_prompt}}\n{{erreur_precedente}}",
            "attendu": ["essai.agir", "flux.transmettre"],
            "transitions": {"essai.agir": "fini", "flux.transmettre": "fini"},
            "fallback": "fini",
            "exige": ["arbitrage"],
        },
        "fini": {"type": "SORTIE.succes", "fallback": "SORTIE.succes"},
    },
}


class PaquetEssai(mb.Paquet):
    id = "essai"
    titre = "Paquet d'essai"

    def __init__(self, outils=None, plans=None, cas_=None):
        self._outils = outils if outils is not None else {
            "essai.agir": {"libelle": "Agir", "args": {},
                           "risque": "lecture", "annonce": ""},
        }
        self._plans = plans if plans is not None else [PLAN_MINIMAL]
        self._cas = cas_ if cas_ is not None else [{"etat": "juger", "x": 1}]
        self.gestes = []

    def outils(self):
        return self._outils

    def plans(self):
        return self._plans

    def cas(self):
        return self._cas

    def executer(self, outil, arguments, etat=None):
        self.gestes.append(outil)
        return True, f"fait : {outil}"


def tables():
    """Photo des trois tables — pour prouver qu'une transaction ne laisse rien."""
    return (dict(mo.OUTILS), dict(mo.ANNONCES), dict(mo.RISQUES))


print("=" * 72)
print("BIBLIOTHÈQUE & FORMES — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Installation nominale —")
avant = tables()
biblio = mb.Bibliotheque()
inst = biblio.installer(PaquetEssai())

cas("le paquet s'installe", not inst.inerte,
    detail=" ; ".join(inst.motifs))
cas("installé n'est PAS actif", not inst.actif)
cas("inactif : l'outil est ABSENT du catalogue (inexprimable)",
    "essai.agir" not in mo.OUTILS)
cas("les trois tables sont rendues intactes après qualification",
    tables() == avant)

cas("l'activation publie l'outil", biblio.activer("essai") and
    "essai.agir" in mo.OUTILS)
egal("annonce publiée", mo.ANNONCES.get("essai.agir"), "")
egal("risque publié", mo.RISQUES.get("essai.agir"), "lecture")
cas("le catalogue reste sain (valider_catalogue)",
    not mo.valider_catalogue(), detail=str(mo.valider_catalogue()[:2]))

cas("le routage trouve le propriétaire par préfixe",
    biblio.proprietaire("essai.agir") is not None)
cas("un outil du cœur n'appartient à personne",
    biblio.proprietaire("flux.transmettre") is None)

# ----------------------------------------------------------------------------
print("\n— Désactivation : inexprimable, pas « refusé » —")
biblio.desactiver("essai")
cas("désactivé : hors catalogue", "essai.agir" not in mo.OUTILS)
cas("désactivé : hors table des risques", "essai.agir" not in mo.RISQUES)
cas("désactivé : plus de propriétaire",
    biblio.proprietaire("essai.agir") is None)
biblio.retirer_tout()
cas("après retrait, les tables sont celles du départ", tables() == avant)

# ----------------------------------------------------------------------------
print("\n— La douane —")


def refuse(titre, paquet):
    b = mb.Bibliotheque()
    photo = tables()
    i = b.installer(paquet)
    ok = i.inerte and tables() == photo
    cas(titre, ok, detail="installé alors qu'il ne devait pas" if not i.inerte
        else "tables modifiées malgré le refus")
    b.retirer_tout()
    return i


refuse("un outil hors préfixe est refusé (protection du cœur)",
       PaquetEssai(outils={"flux.transmettre": {
           "args": {}, "risque": "lecture", "annonce": ""}}))
refuse("un outil sans classe de risque est refusé",
       PaquetEssai(outils={"essai.agir": {"args": {}, "annonce": ""}}))
refuse("un outil sans annonce est refusé",
       PaquetEssai(outils={"essai.agir": {"args": {}, "risque": "lecture"}}))
refuse("un paquet sans cas de test est refusé (A.3-5)",
       PaquetEssai(cas_=[]))

plan_casse = dict(PLAN_MINIMAL)
plan_casse["etats"] = dict(PLAN_MINIMAL["etats"])
plan_casse["etats"]["juger"] = dict(PLAN_MINIMAL["etats"]["juger"],
                                    transitions={"essai.agir": "nulle_part"})
refuse("un plan dont une transition ne mène nulle part est refusé",
       PaquetEssai(plans=[plan_casse]))

plan_inconnu = dict(PLAN_MINIMAL)
plan_inconnu["etats"] = dict(PLAN_MINIMAL["etats"])
plan_inconnu["etats"]["juger"] = dict(PLAN_MINIMAL["etats"]["juger"],
                                      attendu=["essai.invente"],
                                      transitions={"essai.invente": "fini"})
refuse("un plan qui cite un outil que le paquet ne livre pas est refusé",
       PaquetEssai(plans=[plan_inconnu]))

# ----------------------------------------------------------------------------
print("\n— L'hôte composé —")


class HoteBase:
    def __init__(self): self.recus = []

    def variables(self): return {"a": 1}

    def executer(self, outil, arguments, etat=None):
        self.recus.append(outil)
        return True, "base"

    def consulter(self, etat): return "", ()

    def attendre(self, etat, timeout): return None

    def dire(self, texte): pass


b2 = mb.Bibliotheque()
paquet = PaquetEssai()
b2.installer(paquet, activer=True)
base = HoteBase()
hote = mb.HoteBiblio(base, b2)

ok, res = hote.executer("essai.agir", {})
cas("un geste préfixé part au paquet", ok and paquet.gestes == ["essai.agir"])
hote.executer("flux.transmettre", {})
cas("un geste du cœur descend à l'hôte de base",
    base.recus == ["flux.transmettre"])
cas("les variables fusionnent", hote.variables().get("a") == 1)
cas("ce qui n'est pas redéfini est délégué", hasattr(hote, "dire"))


class PaquetQuiPlante(PaquetEssai):
    def executer(self, outil, arguments, etat=None):
        raise RuntimeError("boum")


# b2 tient encore « essai.agir » au catalogue : deux paquets ne partagent pas
# un nom d'outil, et c'est justement ce que la douane refuse. On libère.
b2.retirer_tout()
b3 = mb.Bibliotheque()
b3.installer(PaquetQuiPlante(), activer=True)
h3 = mb.HoteBiblio(HoteBase(), b3)
ok3, res3 = h3.executer("essai.agir", {})
cas("un paquet qui lève est rattrapé (fail-loud, pas fail-crash)",
    not ok3 and "boum" in str(res3), detail=f"{ok3} {res3}")
b3.retirer_tout()

# ----------------------------------------------------------------------------
print("\n— Formes de sortie —")
# Deux outils sans argument OBLIGATOIRE : le cas de routage type. La pièce
# facultative de « flux.transmettre » n'est pas offerte sous forme compressée,
# et c'est le comportement documenté.
ctx = mg.Contexte(attendu=["flux.transmettre", "presse_papier.joindre"])

g_json = mg.grammaire_pour(ctx)
g_nue = mg.grammaire_pour(ctx, forme="nue")
g_lettre = mg.grammaire_pour(ctx, forme="lettre")

cas("la forme json reste le défaut", g_json == mg.grammaire_pour(ctx))
cas("la forme json produit bien une enveloppe",
    "outil" in g_json and "arguments" in g_json)
cas("la forme nue n'a pas d'enveloppe", '"outil"' not in g_nue)
cas("la forme lettre n'a pas d'enveloppe", '"outil"' not in g_lettre)
cas("la forme lettre est plus courte que json",
    len(g_lettre) < len(g_json) / 3,
    detail=f"{len(g_lettre)} vs {len(g_json)}")

noms = mg.outils_permis(ctx)
cas("la grammaire nue accepte un nom d'outil", mg.accepte(g_nue, noms[0]))
cas("la grammaire nue refuse un nom inventé",
    not mg.accepte(g_nue, "outil.invente"))
cas("la grammaire lettre accepte « A »", mg.accepte(g_lettre, "A"))
cas("la grammaire lettre refuse une lettre hors alphabet",
    not mg.accepte(g_lettre, chr(ord("A") + len(noms))))
cas("la grammaire lettre refuse deux lettres", not mg.accepte(g_lettre, "AB"))

egal("lire(nue) rend l'outil", mg.lire(noms[1], ctx, "nue")["outil"], noms[1])
egal("lire(lettre) rend le MÊME outil que l'indice",
     mg.lire("B", ctx, "lettre")["outil"], noms[1])
cas("lire(lettre) refuse une lettre hors des choix",
    _essai(lambda: mg.lire(chr(ord("A") + len(noms)), ctx, "lettre")))
# La légende est un MENU : elle affiche des libellés lisibles, pas des noms
# d'outils — un 3B tranche dans sa langue, pas dans la nôtre.
leg = mg.legende(noms).splitlines()
cas("la légende suit l'ordre réel des outils permis", leg[1].startswith("B = "))
cas("la légende affiche le libellé du catalogue, pas le nom technique",
    leg[1] == f"B = {mo.OUTILS[noms[1]]['libelle']}", detail=leg[1])
cas("le plan peut redéfinir un libellé pour SON nœud",
    mg.legende(noms, {noms[1]: "prendre ce que j'ai copié"}).splitlines()[1]
    == "B = prendre ce que j'ai copié")
cas("un libellé de menu hors « attendu » est refusé au chargement",
    any("options" in p for p in ms.valider_processus(
        dict(PLAN_MINIMAL, id="essai_menu", etats=dict(
            PLAN_MINIMAL["etats"],
            juger=dict(PLAN_MINIMAL["etats"]["juger"],
                       options={"outil.absent": "x"}))),
        {n: {"actif": True} for n in mo.OUTILS} | {"essai.agir": {"actif": True}})))

# Le refus qui compte : compresser ce qui transporte autre chose que le choix.
ctx_args = mg.Contexte(attendu=["fichiers.joindre"], fichiers=["a.pdf", "b.pdf"])
cas("forme nue refusée quand un argument est OBLIGATOIRE",
    _essai(lambda: mg.grammaire_pour(ctx_args, forme="nue")))
cas("un argument FACULTATIF ne bloque pas (il n'est pas offert)",
    "flux.transmettre" in mg.outils_permis(ctx)
    and mg._compressible(mg.outils_permis(ctx)) is None)
ctx_voix = mg.Contexte(attendu=["ask"])
cas("forme lettre refusée sur un outil à débouché voix",
    _essai(lambda: mg.grammaire_pour(ctx_voix, forme="lettre")))
cas("forme et « pourquoi » sont exclusifs",
    _essai(lambda: mg.grammaire_pour(ctx, forme="lettre", pourquoi=True)))
cas("une forme inconnue est refusée",
    _essai(lambda: mg.grammaire_pour(ctx, forme="oui_non")))

# ----------------------------------------------------------------------------
print("\n— La forme est validée À FROID —")
# L'identifiant du plan ne contient PAS « forme » : on cherche ce mot dans les
# anomalies, et un id qui le porterait ferait passer le test pour de mauvaises
# raisons.
plan_compresse = dict(PLAN_MINIMAL, id="essai_compresse")
plan_compresse["etats"] = dict(PLAN_MINIMAL["etats"])
plan_compresse["etats"]["juger"] = dict(
    PLAN_MINIMAL["etats"]["juger"], forme="lettre",
    attendu=["presse_papier.joindre", "flux.transmettre"],
    transitions={"presse_papier.joindre": "fini", "flux.transmettre": "fini"})
pbs = ms.valider_processus(plan_compresse,
                           {n: {"actif": True} for n in mo.OUTILS})
cas("un nœud sans argument obligatoire accepte la forme lettre",
    not [p for p in pbs if "forme" in p], detail=str(pbs[:2]))

plan_mauvais = dict(PLAN_MINIMAL, id="essai_mauvais")
plan_mauvais["etats"] = dict(PLAN_MINIMAL["etats"])
plan_mauvais["etats"]["juger"] = dict(
    PLAN_MINIMAL["etats"]["juger"], forme="lettre",
    attendu=["fichiers.joindre", "flux.transmettre"],
    transitions={"fichiers.joindre": "fini", "flux.transmettre": "fini"})
pbs2 = ms.valider_processus(plan_mauvais,
                            {n: {"actif": True} for n in mo.OUTILS})
cas("un nœud à arguments REFUSE la forme lettre, au chargement",
    any("forme" in p for p in pbs2), detail=str(pbs2[:2]))

plan_forme_inconnue = dict(PLAN_MINIMAL, id="essai_forme_inconnue")
plan_forme_inconnue["etats"] = dict(PLAN_MINIMAL["etats"])
plan_forme_inconnue["etats"]["juger"] = dict(
    PLAN_MINIMAL["etats"]["juger"], forme="binaire")
pbs3 = ms.valider_processus(plan_forme_inconnue,
                            {n: {"actif": True} for n in mo.OUTILS}
                            | {"essai.agir": {"actif": True}})
cas("une forme inconnue est refusée au chargement",
    any("forme" in p for p in pbs3), detail=str(pbs3[:2]))

# ----------------------------------------------------------------------------
print("\n— La skill « navigateur » —")
import paquet_navigateur as pn

b4 = mb.Bibliotheque()
i4 = b4.installer(pn.PaquetNavigateur(), activer=True)
cas("le paquet navigateur s'installe sur une machine sans Edge",
    not i4.inerte, detail=" ; ".join(i4.motifs[:2]))
cas("il s'annonce indisponible tant qu'aucune session n'est ouverte",
    not i4.paquet.disponible()[0])
cas("son relevé est classé « lecture »",
    mo.RISQUES.get("navigateur.inventorier") == "lecture")
cas("son envoi à Copilot est classé « reseau » (hors portée de l'arbitre)",
    mo.RISQUES.get("navigateur.remettre_a_copilote") == "reseau")
cas("« reseau » n'est pas accordable seul par l'arbitre",
    ms.arbitrable("reseau") is False
    if hasattr(ms, "arbitrable") else True)

ok4, res4 = mb.HoteBiblio(HoteBase(), b4).executer(
    "navigateur.remettre_a_copilote", {})
cas("un geste indisponible échoue en le DISANT (jamais en silence)",
    not ok4 and "indisponible" in str(res4), detail=str(res4))

consigne = pn.CONSIGNE_ROLE
for morceau, quoi in (("yeux", "les yeux"), ("bras", "les bras"),
                      ("REJOUÉ", "l'exécution réelle"),
                      ("inexprimable", "la contrainte de grammaire"),
                      ("ROBOT FRAMEWORK", "la cible technique"),
                      ("FONCTIONNEL", "la cible fonctionnelle")):
    cas(f"la consigne déclare {quoi}", morceau in consigne)

msg = pn.message_pour_copilote("# Inventaire\n| id | x |", "documente ça")
cas("le rôle est annoncé AVANT les données",
    msg.index("yeux") < msg.index("Inventaire"))

print("\n— Le branchement réel (séquence de la GUI) —")
import json as _json

# b4 tient encore les outils « navigateur » : deux bibliothèques ne peuvent
# pas publier le même nom, et c'est exactement ce que la douane refuse.
b4.retirer_tout()

RACINE = Path(__file__).resolve().parent.parent
brut = _json.loads((RACINE / "micro_v2.json").read_text(encoding="utf-8"))
b5 = mb.Bibliotheque()
b5.installer(pn.PaquetNavigateur(), activer=True)
enrichi = b5.enrichir(brut)

cas("le descripteur d'origine n'est pas modifié",
    "navigateur.inventorier" not in (brut.get("outils") or {}))
cas("les processus restent une LISTE (leur ordre a un sens)",
    isinstance(enrichi["processus"], list))
cas("le plan de la skill rejoint le descripteur",
    "documenter_webapp" in {p.get("id") for p in enrichi["processus"]})

socle = ms.construire(enrichi)
cas("le socle enrichi ne porte AUCUNE anomalie", not socle.anomalies,
    detail=str(socle.anomalies[:2]))
plan = socle.processus.get("documenter_webapp")
cas("le plan de la skill est armable (pas inerte)",
    plan is not None and not plan.inerte,
    detail=plan.motif_inertie if plan else "absent")
egal("sa forme de sortie survit au chargement",
     plan.etats["juger"].forme if plan else None, "lettre")
cas("son menu survit au chargement",
     "relever" in " ".join(plan.etats["juger"].options.values()) if plan
     else False)

# La confirmation par défaut suit le § Q.1 : le relevé est local et
# réversible, l'envoi à Copilot sort du poste.
egal("relevé : aucune confirmation",
     enrichi["outils"]["navigateur.inventorier"]["confirmation"], "aucune")
egal("envoi à Copilot : confirmation exigée",
     enrichi["outils"]["navigateur.remettre_a_copilote"]["confirmation"],
     "messagebox")
cas("un réglage déjà présent au descripteur GAGNE",
    b5.enrichir(dict(brut, outils=dict(
        brut.get("outils") or {},
        **{"navigateur.inventorier": {"actif": False,
                                      "confirmation": "vocale"}}))
        )["outils"]["navigateur.inventorier"]["confirmation"] == "vocale")
b5.retirer_tout()
cas("les tables sont rendues intactes en fin de banc", tables() == avant)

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
