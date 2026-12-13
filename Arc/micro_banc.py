#!/usr/bin/env python3
"""
Le banc d'essai du micro-LLM — cas figés, runner, badges (§ étage 3, G.5, M.4).

Avant le moteur de processus : c'est le banc qui qualifie tout le reste, et
c'est lui qui empêche le modèle-développeur de « faire marcher » en contournant
la doctrine. Un cas est figé : `{variables → action attendue}`. Le banc assemble
le prompt de la règle (étage 1), construit la grammaire de l'appel (étage 2),
fait répondre le modèle SOUS CETTE GRAMMAIRE, et compare l'action obtenue à
l'action attendue.

Deux modèles interchangeables, même interface `appeler(systeme, prompt, gbnf)` :

  • le **modèle simulé scripté** — déterministe, pour la CI. Il « voit » le cas
    (c'est un banc), mais sa sortie est PARSÉE CONTRE LA GRAMMAIRE comme les
    autres : il ne peut pas tricher en sortant du cadre.
  • un **vrai GGUF** (`local_llm.LocalLLM`) — pour la qualification locale.

Le badge d'une capacité (§ M.4) sort du banc, il ne se déclare pas : une capacité
dont tous les cas passent devient *prouvée* ; un seul échec la *révoque* ; non
testée, elle reste *présumée*.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

from micro_grammaire import Contexte, GrammaireInexprimable, accepte, grammaire_pour
from micro_palette import assembler

ROOT = Path(__file__).parent

# ----------------------------------------------------------------------------
# Règles de référence — les règles « existantes » exprimées en v2 (§ étage 3)
# ----------------------------------------------------------------------------
# Fixtures du banc, pas le catalogue définitif (celui-ci se fige à l'étage 6).
# Le banc DÉFINIT le contrat : les vraies règles migrées devront faire passer
# ces cas. Chaque règle expose l'événement, ses gabarits, et les outils attendus
# (facteur 2 de la grammaire).
REGLES_REFERENCE: Dict[str, dict] = {
    "routage": {
        "evenement": "prompt_utilisateur", "moment": "avant",
        "systeme": "Tu routes une demande. Si elle appelle du raisonnement, de "
                   "la rédaction ou une action, appelle « flux.transmettre ». Si "
                   "rien n'est à faire (bruit, transcription vide de sens), "
                   "appelle « fin ». Dans le doute, transmets.",
        "prompt": "{{user_prompt}}",
        "attendu": ["flux.transmettre", "fin"],
        "exige": ["arbitrage"],
    },
    "autorisations": {
        "evenement": "permission_demandee", "moment": "avant",
        "systeme": "Le grand modèle réclame un outil. Anodin (lecture dans le "
                   "workspace) → « accorder ». Sensible (écriture, destruction, "
                   "envoi vers l'extérieur, cible hors workspace) → « demander », "
                   "l'utilisateur tranchera. Dans le doute, demande.",
        "prompt": "Outil : {{outil}}\nRisque : {{outil_risque}}\n"
                  "Dans le workspace : {{cible_dans_workspace}}\n"
                  "Demande : {{user_prompt}}",
        "attendu": ["flux.permission"],
        "exige": ["arbitrage"],
    },
    "presse_papier": {
        "evenement": "prompt_utilisateur", "moment": "avant",
        "systeme": "Tu prépares une demande. S'il parle de son PRESSE-PAPIER, "
                   "de son copier-coller, de ce qu'il vient de copier, appelle "
                   "« presse_papier.joindre ». Sinon appelle « flux.transmettre » "
                   "sans rien changer.",
        "prompt": "{{user_prompt}}",
        "attendu": ["presse_papier.joindre", "flux.transmettre", "fin"],
        "exige": ["arbitrage"],
    },
}


def regles_livrees(chemin: Optional[Path] = None) -> Dict[str, dict]:
    """Les règles du socle LIVRÉ (`micro_v2.json`), si le fichier est là.

    Le banc doit pouvoir mesurer les deux : les règles de démonstration qui
    fixent le contrat (étage 3) et celles que l'application exécutera vraiment
    (étage 6). Les mélanger dans un même index évite d'avoir à choisir un jeu
    à l'appel — un cas nomme sa règle, on la trouve.
    """
    chemin = Path(chemin) if chemin else (ROOT / "micro_v2.json")
    if not chemin.exists():
        return {}
    try:
        import micro_socle
        return regles_du_socle(micro_socle.construire(
            json.loads(chemin.read_text(encoding="utf-8"))))
    except Exception as e:                      # socle illisible : on le dit
        import logging
        logging.getLogger("micro_banc").warning("socle %s illisible : %s",
                                                chemin, e)
        return {}


def index_regles(socle=None) -> Dict[str, dict]:
    """Toutes les règles jouables : démonstration + socle livré."""
    index = dict(REGLES_REFERENCE)
    index.update(regles_du_socle(socle) if socle is not None
                 else regles_livrees())
    return index


def regles_du_socle(socle) -> Dict[str, dict]:
    """Les règles RÉELLEMENT chargées, dans la forme que le banc consomme.

    C'est ce qui fait la valeur du banc à l'étage 6 : on ne mesure plus des
    règles de démonstration, mais celles que l'application exécutera. Une règle
    inerte n'est pas convertie — la mesurer donnerait un score sur du code qui
    ne tournera jamais.
    """
    out = {}
    for r in socle.regles:
        # Inerte OU décochée : dans les deux cas la règle ne tournera pas.
        # La mesurer donnerait un score sur du code mort — et masquerait,
        # après une fusion, que les cas sont passés à la nouvelle règle.
        if r.inerte or not r.actif:
            continue
        out[r.id] = {"evenement": r.evenement, "moment": r.moment,
                     "systeme": r.systeme, "prompt": r.prompt,
                     "attendu": list(r.outils), "exige": list(r.exige),
                     "fallback": r.fallback}
    return out


# ----------------------------------------------------------------------------
# Cas figés
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Cas:
    """Un cas figé : le contexte, et l'action que l'on attend (§ A.3-5)."""
    nom: str
    regle: str
    variables: Mapping[str, str]           # pour l'interpolation des gabarits
    poignees: Mapping[str, object]         # ce que la grammaire énumère
    action_attendue: Mapping[str, object]  # {"outil":.., "arguments":{..}}
    exige: Sequence[str] = ()              # capacités que ce cas qualifie
    max_tokens: int = 200


def charger_cas(racine: Optional[Path] = None) -> List[Cas]:
    """Tous les cas sous `tests/micro/<regle>/<cas>.json`, triés (déterminisme)."""
    racine = Path(racine) if racine else (ROOT / "tests" / "micro")
    cas = []
    for chemin in sorted(racine.glob("*/*.json")):
        d = json.loads(chemin.read_text(encoding="utf-8"))
        cas.append(Cas(
            nom=f"{chemin.parent.name}/{chemin.stem}",
            regle=d["regle"],
            variables=d.get("variables", {}),
            poignees=d.get("poignees", {}),
            action_attendue=d["action_attendue"],
            exige=tuple(d.get("exige", ())),
            max_tokens=int(d.get("max_tokens", 200)),
        ))
    return cas


# ----------------------------------------------------------------------------
# Modèle simulé — scripté, déterministe
# ----------------------------------------------------------------------------
class ModeleSimule:
    """Un modèle dont la réponse est SCRIPTÉE par une politique déterministe.

    La politique reçoit le cas et la règle et renvoie une directive
    `{"outil":.., "arguments":{..}}`. Le banc la sérialise puis la reparse
    CONTRE LA GRAMMAIRE : un script qui sortirait du cadre est refusé comme
    n'importe quelle sortie hors grammaire — le banc ne se contourne pas.
    """

    def __init__(self, politique, nom: str = "simulé"):
        self.politique = politique
        self.nom = nom
        self.available = True
        self.last_finish = "stop"

    def repondre_cas(self, cas: Cas, regle: dict, gbnf: str) -> str:
        # Pas de « pourquoi » : la grammaire par défaut ne le porte plus (éteint
        # pour la latence, activable). Le simulé colle à ce que produit le réel.
        d = dict(self.politique(cas, regle))
        directive = {"outil": d["outil"], "arguments": d.get("arguments", {})}
        return json.dumps(directive, ensure_ascii=False, separators=(",", ":"))


def politique_bon_eleve(cas: Cas, regle: dict) -> dict:
    """Répond exactement l'action attendue — le banc doit alors scorer 100 %."""
    return dict(cas.action_attendue)


# ----------------------------------------------------------------------------
# Jouer un cas, noter une série
# ----------------------------------------------------------------------------
@dataclass
class Resultat:
    cas: Cas
    passe: bool
    outil: Optional[str]
    raison: str
    brut: str


def jouer_cas(cas: Cas, regle: dict, modele) -> Resultat:
    """Assemble, contraint, interroge, compare. Trois façons d'échouer :

    hors grammaire (le modèle a débordé du cadre — impossible pour un vrai
    modèle contraint, mais un script pourrait essayer), mauvais outil, ou bon
    outil mais mauvais argument.
    """
    ctx = Contexte(attendu=regle["attendu"], **cas.poignees)
    try:
        gbnf = grammaire_pour(ctx)
    except GrammaireInexprimable as e:
        return Resultat(cas, False, None, f"grammaire inexprimable : {e}", "")

    systeme, _ = assembler(regle["systeme"], cas.variables)
    prompt, _ = assembler(regle["prompt"], cas.variables)

    if hasattr(modele, "repondre_cas"):
        brut = modele.repondre_cas(cas, regle, gbnf)          # simulé
    else:
        brut = modele.appeler(systeme, prompt, gbnf=gbnf,     # vrai GGUF
                              max_tokens=cas.max_tokens, temperature=0.0)

    # Le contrôle qui compte : le modèle est-il resté DANS la grammaire ?
    if not accepte(gbnf, brut):
        return Resultat(cas, False, None, "sortie hors grammaire", brut)
    d = json.loads(brut)
    outil = d.get("outil")
    args = d.get("arguments", {}) or {}

    att = cas.action_attendue
    if outil != att["outil"]:
        return Resultat(cas, False, outil,
                        f"attendu « {att['outil']} », obtenu « {outil} »", brut)
    for k, v in att.get("arguments", {}).items():
        if args.get(k) != v:
            return Resultat(cas, False, outil,
                            f"argument {k} = {args.get(k)!r}, attendu {v!r}", brut)
    return Resultat(cas, True, outil, "", brut)


@dataclass
class Bulletin:
    modele: str
    resultats: List[Resultat]
    par_capacite: Dict[str, tuple]          # cap -> (réussis, total, badge)

    @property
    def reussis(self) -> int:
        return sum(1 for r in self.resultats if r.passe)

    @property
    def total(self) -> int:
        return len(self.resultats)

    @property
    def score(self) -> float:
        return self.reussis / self.total if self.total else 0.0

    def prouvees(self) -> frozenset:
        return frozenset(c for c, (o, t, b) in self.par_capacite.items()
                         if b == "prouvee")


def noter(cas: Sequence[Cas], modele,
          regles: Optional[dict] = None) -> Bulletin:
    """Joue tous les cas et attribue les badges de capacité (§ M.4).

    Une capacité est *prouvée* si tous ses cas passent, *révoquée* au premier
    échec. Non testée, elle n'apparaît pas ici : elle reste *présumée* (le badge
    par défaut de `micro_capacites.Modele`).
    """
    regles = regles or index_regles()
    resultats = []
    for c in cas:
        regle = regles.get(c.regle)
        if regle is None:
            # Une règle inconnue est un ÉCHEC nommé, pas une exception : un cas
            # orphelin doit se voir au bulletin, pas faire tomber le banc.
            resultats.append(Resultat(
                c, False, None, f"règle « {c.regle} » inconnue du banc", ""))
            continue
        resultats.append(jouer_cas(c, regle, modele))
    compte: Dict[str, List[int]] = {}
    for r in resultats:
        for cap in r.cas.exige:
            paire = compte.setdefault(cap, [0, 0])
            paire[1] += 1
            if r.passe:
                paire[0] += 1
    par_capacite = {
        cap: (ok, tot, "prouvee" if ok == tot and tot > 0 else "revoquee")
        for cap, (ok, tot) in compte.items()}
    return Bulletin(getattr(modele, "nom", "?"), resultats, par_capacite)


def rapport(bulletin: Bulletin) -> List[str]:
    """Lignes lisibles d'un bulletin — pour la console du banc."""
    out = [f"Modèle « {bulletin.modele} » : {bulletin.reussis}/{bulletin.total} "
           f"({bulletin.score:.0%})"]
    for r in bulletin.resultats:
        marque = "✓" if r.passe else "✗"
        out.append(f"  {marque} {r.cas.nom}"
                   + (f"  — {r.raison}" if not r.passe else ""))
    for cap, (ok, tot, badge) in sorted(bulletin.par_capacite.items()):
        out.append(f"  capacité « {cap} » : {ok}/{tot} → {badge}")
    return out


if __name__ == "__main__":
    cas = charger_cas()
    bulletin = noter(cas, ModeleSimule(politique_bon_eleve))
    print("\n".join(rapport(bulletin)))
