#!/usr/bin/env python3
"""
Capacités des modèles : typage automatique et résolution des exigences.

Étage 0 / § M de la doctrine. Un plan qui nommerait un modèle (« cet état
tourne sur Qwen2.5-3B ») serait mort au premier changement de GGUF. Le lien se
fait donc par CAPACITÉS :

    un état/une règle EXIGE  ──►  l'application RÉSOUT  ◄──  un modèle OFFRE

Deux idées, et le reste en découle :

1. **Natif vs repli.** Un VLM sait arbitrer — moins bien qu'un instruct, mieux
   que rien. Un LLM ne saura jamais voir : sans mmproj, pas de pixels, c'est
   une contrainte physique. D'où : capacités natives, capacités de repli, et
   jamais de repli vision.

2. **L'ordre ne départage qu'à niveau égal.** Si UI-TARS est déclaré premier et
   Qwen-3B second, l'ordre seul donnerait l'arbitrage à UI-TARS — le pire
   choix. Natif > repli donne l'arbitrage à Qwen et la vision à UI-TARS, quel
   que soit l'ordre. L'ordre ne tranche plus que les vrais ex æquo.

Résultat : on dépose des GGUF, l'application déduit le reste. Zéro ligne de
configuration dans le cas courant, et l'affectation est calculée et AFFICHÉE,
jamais demandée.
"""

import logging
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

import model_discovery
from micro_socle import CAPACITES, Capacites

logger = logging.getLogger("micro_capacites")

# Familles réputées savoir LOCALISER un élément à l'écran, pas seulement le
# décrire. La présomption est ici ; la preuve vient du banc (§ G.5, étage 3) —
# erreur en pixels sur des captures annotées.
FAMILLES_GROUNDING = ("ui-tars", "uitars", "showui", "os-atlas", "cogagent")

# Ce qu'un modèle de langage offre pleinement dès qu'il est instruct.
NATIVES_LLM = ("arbitrage", "redaction")
# Ce qu'un VLM offre pleinement, et ce qu'il peut faire faute de mieux.
NATIVES_VLM = ("vlm_general",)
REPLIS_VLM = ("arbitrage", "redaction")

# État d'une capacité vis-à-vis du banc (§ M.4).
BADGES_PREUVE = ("presumee", "prouvee", "revoquee")


@dataclass(frozen=True)
class Modele:
    """Un micro-LLM déclaré, tel que la Bibliothèque le connaît."""
    ident: str                  # clé de configuration choisie par l'utilisateur
    nom: str                    # nom du GGUF, ou du modèle d'API
    type: str                   # LLM | VLM
    capacites: Capacites
    mmproj: str = ""
    preuves: tuple = ()         # capacités PROUVÉES au banc

    def badge(self, capacite: str) -> str:
        if capacite in self.preuves:
            return "prouvee"
        return "presumee" if capacite in self.capacites.toutes() else "revoquee"


@dataclass(frozen=True)
class Affectation:
    """Qui porte une exigence, et POURQUOI lui — la raison est affichable."""
    ident: Optional[str]
    niveau: str                 # natif | repli | aucun
    raison: str

    @property
    def inerte(self) -> bool:
        return self.ident is None


def typer(nom_modele: str, mmproj: Optional[str] = None,
          mmprojs_disponibles: Optional[Sequence[dict]] = None,
          surcharge: Optional[Iterable[str]] = None) -> Tuple[str, Capacites]:
    """(type, capacités) d'un modèle — aucune saisie utilisateur requise.

    `surcharge` remplace les capacités déduites : l'expert peut tout dire,
    personne n'y est obligé. La vision reste conditionnée à un mmproj même en
    surcharge — promettre des pixels sans projecteur serait un mensonge que
    l'exécution démentirait.
    """
    nom = (nom_modele or "").lower()
    a_projecteur = bool(mmproj)
    if not a_projecteur and mmprojs_disponibles is not None:
        a_projecteur = bool(model_discovery.compatible_mmproj(
            nom_modele or "", mmprojs_disponibles))

    if surcharge is not None:
        voulues = {c for c in surcharge if c in CAPACITES}
        if not a_projecteur:
            refusees = voulues & {"vlm_general", "vlm_grounding"}
            if refusees:
                logger.info("« %s » : %s refusée(s) — aucun mmproj compatible",
                            nom_modele, ", ".join(sorted(refusees)))
            voulues -= refusees
        return ("VLM" if a_projecteur else "LLM",
                Capacites(natives=frozenset(voulues), replis=frozenset()))

    if not a_projecteur:
        return "LLM", Capacites(natives=frozenset(NATIVES_LLM),
                                replis=frozenset())

    natives = set(NATIVES_VLM)
    if any(f in nom for f in FAMILLES_GROUNDING):
        natives.add("vlm_grounding")
    return "VLM", Capacites(natives=frozenset(natives),
                            replis=frozenset(REPLIS_VLM))


def resoudre(exigences: Iterable[str],
             modeles: Sequence[Modele]) -> Affectation:
    """Qui porte ces exigences. Personne → inerte, journalisé, affiché.

    L'ordre de `modeles` est l'ordre de DÉCLARATION : il départage à niveau
    égal, et seulement là.
    """
    besoins = [c for c in exigences]
    inconnues = [c for c in besoins if c not in CAPACITES]
    if inconnues:
        return Affectation(None, "aucun",
                           f"capacité inconnue : {', '.join(inconnues)}")
    if not besoins:
        return Affectation(modeles[0].ident if modeles else None,
                           "natif", "aucune exigence")

    for niveau in ("natif", "repli"):
        for rang, m in enumerate(modeles):
            if m.capacites.niveau(besoins) == niveau:
                detail = "premier déclaré" if rang == 0 else f"rang {rang + 1}"
                return Affectation(m.ident, niveau,
                                   f"{niveau} chez « {m.ident} » ({detail})")
    manquantes = sorted(set(besoins) - set().union(
        *[m.capacites.toutes() for m in modeles]) if modeles else set(besoins))
    return Affectation(None, "aucun",
                       "aucun modèle ne couvre "
                       f"{', '.join(manquantes or besoins)}")


def plan_affectations(exigences_par_cible: dict,
                      modeles: Sequence[Modele]) -> dict:
    """{cible → Affectation} pour tout ce qui exige quelque chose.

    Recalculé au chargement et à chaque changement de modèle : l'utilisateur
    n'affecte rien à la main, il VOIT qui fait quoi et ce qui vient de devenir
    inerte.
    """
    return {cible: resoudre(exiges, modeles)
            for cible, exiges in exigences_par_cible.items()}


def decrire(modeles: Sequence[Modele]) -> List[str]:
    """Lignes lisibles pour l'onglet 🧠 — l'ordre de déclaration est visible."""
    out = []
    for rang, m in enumerate(modeles, 1):
        natives = ", ".join(sorted(m.capacites.natives)) or "—"
        replis = ", ".join(sorted(m.capacites.replis))
        suite = f"  (repli : {replis})" if replis else ""
        out.append(f"{rang}. {m.ident} [{m.type}] {natives}{suite}")
    return out
