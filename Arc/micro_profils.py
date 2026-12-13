#!/usr/bin/env python3
"""
Profils de modèle — le comportement est amovible, la sécurité ne l'est pas.

Étage 0 / § G de la doctrine. Un prompt réglé pour UI-TARS est mauvais pour un
Qwen-coder, et réciproquement. On scinde donc le descripteur en deux couches :

  • le SOCLE (`micro_llm.json`) — événements, catalogue, garde-fous, fallbacks,
    filtres, topologie des processus. Il ne change PAS avec le modèle ;
  • le PROFIL (`profils_micro/<nom>.json`) — prompts, paramètres de sortie,
    activation par règle et par état. Amovible.

La ligne de partage n'est pas esthétique : un profil ne peut pas élargir les
outils d'une règle, toucher un fallback, un garde-fou, un filtre ou une
transition. Changer de GGUF ne doit jamais pouvoir changer ce qui protège
l'utilisateur — seulement la façon de parler au modèle.

Résolution : socle ◄ profil défaut ◄ profil de famille ◄ profil exact.
Un GGUF sans profil tourne sur le défaut — jamais d'échec faute de profil.
"""

import copy
import json
import logging
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

logger = logging.getLogger("micro_profils")

ROOT = Path(__file__).parent
DOSSIER = ROOT / "profils_micro"

# § G.2 — la liste blanche, et rien d'autre. Un profil qui tente un champ hors
# liste est REJETÉ, pas ignoré : ignorer en silence laisserait croire que le
# réglage a pris.
LISTE_BLANCHE = ("systeme", "prompt", "sortie", "actif")
SORTIE_BLANCHE = ("max_tokens", "temperature")

# Badges affichés dans l'onglet 🔧 (§ G.6) — d'où vient ce qui est exécuté.
BADGES = ("socle", "defaut", "famille", "exact")


def valider_profil(prof: dict) -> List[str]:
    """Anomalies d'un profil. Vide = fusionnable."""
    pbs: List[str] = []
    if not isinstance(prof, dict):
        return ["Un profil doit être un objet JSON."]
    if not prof.get("id"):
        pbs.append("Profil sans « id ».")
    for champ in ("familles", "modeles"):
        val = prof.get(champ, [])
        if not isinstance(val, (list, tuple)):
            pbs.append(f"« {champ} » doit être une liste.")

    def _controler(bloc, ref):
        if not isinstance(bloc, dict):
            pbs.append(f"{ref} : doit être un objet.")
            return
        for champ, valeur in bloc.items():
            if champ not in LISTE_BLANCHE:
                pbs.append(
                    f"{ref} : « {champ} » est hors liste blanche — un profil "
                    f"ne touche que {', '.join(LISTE_BLANCHE)}. La sécurité et "
                    f"la topologie appartiennent au socle (§ G.2).")
            elif champ == "sortie":
                if not isinstance(valeur, dict):
                    pbs.append(f"{ref}/sortie : doit être un objet.")
                    continue
                for k in valeur:
                    if k not in SORTIE_BLANCHE:
                        pbs.append(f"{ref}/sortie : « {k} » hors liste blanche "
                                   f"({', '.join(SORTIE_BLANCHE)}).")

    for rid, bloc in (prof.get("regles") or {}).items():
        _controler(bloc, f"{prof.get('id')}/règle {rid}")
    for pid, bloc in (prof.get("processus") or {}).items():
        if not isinstance(bloc, dict):
            pbs.append(f"{prof.get('id')}/processus {pid} : doit être un objet.")
            continue
        for champ in bloc:
            if champ != "etats":
                pbs.append(f"{prof.get('id')}/processus {pid} : « {champ} » "
                           f"hors liste blanche — un profil ne redéfinit que "
                           f"les états (prompts), jamais la topologie.")
        for eid, etat in (bloc.get("etats") or {}).items():
            _controler(etat, f"{prof.get('id')}/processus {pid}/{eid}")
    return pbs


def _correspond(prof: dict, nom_modele: str) -> Optional[str]:
    """Badge de rattachement de ce profil à ce modèle, ou None.

    Le matching famille se fait par sous-chaîne sur le nom du GGUF — même
    mécanique que les mmproj, pour la même raison : les quantizations d'un
    même modèle partagent tout sauf leur suffixe.
    """
    nom = (nom_modele or "").lower()
    for exact in prof.get("modeles", []):
        if str(exact).lower() == nom or nom.startswith(str(exact).lower()):
            return "exact"
    for fam in prof.get("familles", []):
        if str(fam).lower() in nom:
            return "famille"
    if prof.get("defaut"):
        return "defaut"
    return None


def couches_pour(nom_modele: str, profils: Iterable[dict]) -> List[Tuple[str, dict]]:
    """Profils applicables, du plus général au plus spécifique.

    L'ordre EST la sémantique de la fusion : la couche la plus spécifique est
    appliquée en dernier, donc elle gagne.
    """
    rang = {"defaut": 0, "famille": 1, "exact": 2}
    trouves = []
    for prof in profils:
        badge = _correspond(prof, nom_modele)
        if badge:
            trouves.append((badge, prof))
    trouves.sort(key=lambda t: rang[t[0]])
    return trouves


def _fusionner_bloc(base: dict, sur: dict) -> dict:
    """Fusion CHAMP PAR CHAMP : ce qu'un profil ne redéfinit pas reste."""
    for champ in LISTE_BLANCHE:
        if champ not in sur:
            continue
        if champ == "sortie":
            base.setdefault("sortie", {})
            for k in SORTIE_BLANCHE:
                if k in sur["sortie"]:
                    base["sortie"][k] = sur["sortie"][k]
        else:
            base[champ] = sur[champ]
    return base


def fusionner(socle: dict, couches: Iterable[Tuple[str, dict]]) -> dict:
    """Socle + couches → descripteur effectif, avec traçabilité du badge.

    Chaque règle et chaque état porte `_profil` : d'où vient ce qui va être
    exécuté. C'est ce que l'interface affiche (§ G.6), et c'est ce qui évite
    d'éditer le socle en croyant toucher un profil.
    """
    effectif = copy.deepcopy(socle)
    for r in effectif.get("regles", []):
        r["_profil"] = "socle"
    for p in effectif.get("processus", []):
        for e in (p.get("etats") or {}).values():
            e["_profil"] = "socle"

    par_id = {r.get("id"): r for r in effectif.get("regles", [])}
    proc_par_id = {p.get("id"): p for p in effectif.get("processus", [])}

    for badge, prof in couches:
        for rid, bloc in (prof.get("regles") or {}).items():
            cible = par_id.get(rid)
            if cible is None:
                logger.info("profil %s : règle « %s » inconnue du socle, "
                            "ignorée", prof.get("id"), rid)
                continue
            _fusionner_bloc(cible, bloc)
            cible["_profil"] = badge
        for pid, bloc in (prof.get("processus") or {}).items():
            cible = proc_par_id.get(pid)
            if cible is None:
                logger.info("profil %s : processus « %s » inconnu du socle, "
                            "ignoré", prof.get("id"), pid)
                continue
            for eid, etat in (bloc.get("etats") or {}).items():
                if eid not in (cible.get("etats") or {}):
                    logger.info("profil %s : état « %s/%s » inconnu, ignoré",
                                prof.get("id"), pid, eid)
                    continue
                _fusionner_bloc(cible["etats"][eid], etat)
                cible["etats"][eid]["_profil"] = badge
    return effectif


def resoudre(socle: dict, nom_modele: str,
             profils: Iterable[dict]) -> Tuple[dict, List[str]]:
    """Descripteur effectif pour ce modèle + anomalies des profils retenus.

    Un profil invalide n'est pas appliqué à moitié : il est écarté en entier
    et signalé. Une fusion partielle donnerait un comportement que personne
    n'a écrit.
    """
    anomalies, retenus = [], []
    for badge, prof in couches_pour(nom_modele, profils):
        pbs = valider_profil(prof)
        if pbs:
            anomalies += pbs
            logger.warning("profil « %s » écarté : %s", prof.get("id"),
                           " | ".join(pbs))
            continue
        retenus.append((badge, prof))
    return fusionner(socle, retenus), anomalies


def charger_profils(dossier=DOSSIER) -> List[dict]:
    """Tous les profils du dossier. Un fichier illisible est signalé, pas fatal."""
    dossier = Path(dossier)
    out = []
    if not dossier.is_dir():
        return out
    for f in sorted(dossier.glob("*.json")):
        try:
            prof = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("profil %s illisible : %s", f.name, e)
            continue
        prof.setdefault("id", f.stem)
        out.append(prof)
    return out
