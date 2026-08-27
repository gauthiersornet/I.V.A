#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# Usage libre pour un établissement de santé, pour son propre fonctionnement.
# Toute prestation, intégration ou revente par un tiers requiert une licence
# commerciale : gauthier.sornet@gmail.com
# Bascule automatique sous AGPL-3.0 le 2030-08-24.
# ============================================================================
"""L'ARBRE RÉELLEMENT COMPOSÉ, imprimé. § 11.2.

**Un réglage qui ne s'applique pas ne se voit pas.** C'est arrivé plusieurs
fois sur ce poste, et jamais de la même façon : `presse_ecrire` rangé au mauvais
endroit, une sortie audio qui ne prenait pas, un ramassage qui restait au
défaut. Chaque fois, le fichier disait une chose et l'application en faisait une
autre — et il n'existait aucun moyen de demander à l'application ce qu'elle
avait, elle, compris.

Ce module répond à cette question-là, et à elle seule :

    python -m core.ui.fenetre --montrer-config

**LE PIÈGE QU'IL EXISTE POUR LEVER : une clé que rien ne lit.** Écrire
`presse_ecrire` sous `core.presse` plutôt que sous `core`, ou l'orthographier
avec un accent, produit un fichier parfaitement valide dont cette ligne ne sera
jamais lue. Rien ne proteste : la configuration se charge, l'application démarre,
et le réglage n'existe simplement pas. C'est indiscernable d'un réglage qui
serait lu et ignoré — sauf ici.

**TROIS SOURCES DE LÉGITIMITÉ, AUCUNE CODÉE EN DUR** (et c'est ce qui fait la
différence entre un outil qu'on lit et un outil qui crie au loup) :

  ① les champs et lignes du PANNEAU — tout ce que l'écran sait montrer, y
    compris les feuilles d'une table dont seule la racine est déclarée ;
  ② les interrupteurs que le REGISTRE connaît — `mcp.poste.actif` n'est pas un
    champ, c'est l'état d'un mod, et le registre en tient la liste ;
  ③ le squelette d'une `Config` NEUVE — `ai.actif` n'est montré par aucun champ
    (le cerveau se choisit par un bouton à part) mais le corps le lit.

Y ajouter une liste de clés tolérées à la main serait rouvrir la porte : la
liste vieillirait sans que rien ne le dise, et l'outil finirait par taire
exactement ce qu'il doit dire.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator, Optional

from core import config as cf


def feuilles(noeud: Any, prefixe: str = "") -> Iterator[tuple[str, Any]]:
    """Les feuilles d'un arbre de configuration, en chemins pointés.

    Une LISTE est une feuille : `core.validations` est une table, et descendre
    dedans produirait des chemins indexés qu'aucun champ ne déclare jamais.
    """
    if not isinstance(noeud, dict):
        return
    for cle, valeur in noeud.items():
        chemin = f"{prefixe}.{cle}" if prefixe else str(cle)
        if isinstance(valeur, dict):
            yield from feuilles(valeur, chemin)
        else:
            yield chemin, valeur


def connues(panneau, registre) -> set:
    """Tout ce que quelqu'un, quelque part, sait lire. Les trois sources."""
    su = set()
    # ① CE QUE L'ÉCRAN MONTRE.
    for champ in panneau.champs():
        if champ.chemin:
            su.add(champ.chemin)
    for ligne in panneau.lignes():
        if ligne.chemin:
            su.add(ligne.chemin)
    # ② CE QUE LE REGISTRE ALLUME. On le lui demande — une liste écrite ici
    #    oublierait le mod ajouté demain.
    for entree in getattr(registre, "entrees", {}).values():
        su.add(f"{entree.espace}.{entree.nom}.actif")
        # ET LES RÉGLAGES QUE SON MANIFESTE DÉCLARE, pas seulement son
        # interrupteur. Sans cette ligne, la configuration d'un mod n'était
        # « connue » que par le PANNEAU — qui ne montre que le connecteur
        # SÉLECTIONNÉ. Les sept réglages de Copilot, tous déclarés à son
        # manifeste et tous relus le jour où on le rebranche, étaient donc
        # rapportés comme des clés mortes dès qu'on travaillait avec Claude.
        #
        # C'EST L'ERREUR QUI COÛTE LE PLUS CHER DES DEUX. Une clé morte
        # oubliée ne fait rien ; une clé VIVANTE annoncée morte invite à
        # supprimer un réglage qui marche — et l'on ne s'en aperçoit qu'en
        # rebranchant le mod, des semaines plus tard, sans plus savoir ce
        # qu'on avait effacé.
        #
        # On le demande au manifeste, jamais à l'instance : un mod dont la
        # dépendance manque n'a pas d'instance, et c'est précisément celui
        # dont les réglages risquent le plus de se faire jeter.
        for champ in getattr(entree.manifeste, "config", None) or []:
            cle = champ.get("cle") if isinstance(champ, dict) else None
            if cle:
                su.add(f"{entree.espace}.{entree.nom}.config.{cle}")
    # ③ CE QUE LE CORPS POSE DE LUI-MÊME. Une `Config` neuve porte déjà les
    #    défauts du corps et le squelette — `ai.actif` en fait partie, et aucun
    #    champ ne le montre. **Elle porte aussi la FORME de chaque table** :
    #    `core.presse.texte.mode` y figure nommément, ce qui permet de juger
    #    l'intérieur d'une table au lieu de la couvrir en bloc.
    su.update(chemin for chemin, _ in feuilles(cf.Config().arbre))
    return su


def opaques(panneau) -> set:
    """Les racines dont on ne connaît PAS la forme — donc qu'on ne juge pas.

    **Une table dont le défaut est vide n'a pas de forme connue.** Le souvenir
    du feutre (`core.caviardage_texte`) n'est pas un réglage : c'est le dernier
    choix pris ailleurs, et sa forme dépend de ce qui a été fait, pas d'un
    schéma. Juger son intérieur produirait des alertes sur des clés parfaitement
    légitimes.

    On ne les couvre donc pas en silence : `rapport()` les NOMME. « Je n'ai pas
    regardé là-dedans » et « il n'y a rien à signaler » sont deux réponses
    différentes, et les confondre laisserait croire à un examen complet.
    """
    forme = {c for c, _ in feuilles(cf.Config().arbre)}
    muettes = set()
    for champ in panneau.champs():
        if not (champ.chemin and champ.structure):
            continue
        if not any(f.startswith(champ.chemin + ".") for f in forme):
            muettes.add(champ.chemin)
    return muettes


def orphelines(brut: dict, panneau, registre) -> list:
    """Les feuilles du fichier que RIEN ne lit. La raison d'être du module.

    **ON JUGE L'INTÉRIEUR DES TABLES, et c'est tout l'intérêt.** La première
    version couvrait par PRÉFIXE : `core.presse` étant déclaré, tout ce qui se
    trouvait dessous passait. Or le piège que ce module existe pour lever est
    exactement celui-là — `presse_ecrire` rangé un cran trop bas, sous
    `core.presse` au lieu de `core`. La règle de préfixe le rendait invisible :
    l'outil aurait rassuré sur la seule faute qu'on lui demandait de trouver.

    La forme des tables est connue autrement, et mieux : une `Config` NEUVE
    porte `core.presse.texte.mode` nommément. On énumère au lieu de couvrir.

    Restent les tables sans forme déclarée — `opaques()` — qu'on couvre par
    préfixe faute de mieux, et que le rapport nomme pour que ce silence-là se
    voie.
    """
    su = connues(panneau, registre)
    muettes = opaques(panneau)
    perdues = []
    for chemin, valeur in feuilles(brut):
        if chemin in su:
            continue
        if any(chemin.startswith(m + ".") for m in muettes):
            continue
        perdues.append((chemin, valeur))
    return perdues


def _valeur(texte: Any, large: int = 60, secret: bool = False) -> str:
    """La valeur, rendue lisible — **et JAMAIS celle d'un secret.**

    Un outil de diagnostic imprime sur la sortie standard, c'est-à-dire dans un
    terminal, dans un fichier de trace, dans un rapport qu'on colle à quelqu'un
    pour qu'il aide. Y faire passer le mot de passe de la session Copilot ou le
    maître du coffre, ce serait publier exactement ce que le coffre existe pour
    ne pas publier — et le publier au moment où l'utilisateur cherche de l'aide,
    donc au pire moment.

    Ce qu'on a besoin de savoir pour diagnostiquer, c'est s'il est POSÉ. Pas sa
    valeur. `Champ.secret` le déclare : on ne devine pas au nom de la clé.
    """
    if secret:
        return "(secret posé)" if texte else "(secret vide)"
    rendu = repr(texte)
    return rendu if len(rendu) <= large else rendu[:large - 1] + "…"


def rapport(chemin_config: Path, config, registre, panneau) -> str:
    """Le rapport complet, en texte. Ne lève jamais — il sert à diagnostiquer.

    **Il reçoit le socle DÉJÀ MONTÉ**, il ne le monte pas lui-même. Refaire ici
    la recette — charger, découvrir, composer — donnerait deux recettes pour un
    seul montage, et le jour où elles divergeraient, ce rapport décrirait un
    arbre que l'application n'emploie pas. C'est exactement le défaut qu'il
    existe pour lever, retourné contre lui.
    """
    lignes = []

    def dire(texte: str = "") -> None:
        lignes.append(texte)

    dire("=" * 72)
    dire("L'ARBRE RÉELLEMENT COMPOSÉ")
    dire("=" * 72)
    dire()

    existe = chemin_config.is_file()
    dire(f"fichier : {chemin_config}")
    if existe:
        dire(f"          {chemin_config.stat().st_size} octets")
    else:
        dire("          ABSENT — tout ce qui suit vient des défauts")
    dire()

    try:
        brut = json.loads(chemin_config.read_text(encoding="utf-8")) \
            if existe else {}
    except Exception as e:                                    # noqa: BLE001
        brut = {}
        dire(f"  ⚠ illisible ({e}) — la provenance ne sera pas indiquée")
        dire()
    dans_le_fichier = {c for c, _ in feuilles(brut)}

    # ---- LE CERVEAU ET LES MODS ------------------------------------------
    dire("— LE CERVEAU RETENU —")
    dire(f"  ai.actif = {_valeur(config.lire('ai.actif', ''))}")
    dire()
    dire("— LES MODS, ET CE QU'ILS DISENT D'EUX-MÊMES —")
    try:
        etats = registre.etats()
    except Exception:                                         # noqa: BLE001
        etats = {}
    for nom in sorted(getattr(registre, "entrees", {})):
        etat, motif = etats.get(nom, ("?", ""))
        dire(f"  {nom:<14} {etat:<10} {motif}")
    if not getattr(registre, "entrees", {}):
        dire("  (aucun mod découvert)")
    dire()

    # ---- LES RÉGLAGES, PAR BLOC ------------------------------------------
    dire("— LES RÉGLAGES DÉCLARÉS —")
    dire("  (f) = valeur du fichier · (d) = défaut, le fichier n'en parle pas")
    for bloc in panneau.blocs:
        rendus = [c for c in (bloc.champs + bloc.avances
                              + bloc.outils_confidentiels) if c.chemin]
        droits = [l for l in (bloc.droits + bloc.politiques) if l.chemin]
        if not rendus and not droits:
            continue
        dire()
        dire(f"  [{bloc.onglet}] {bloc.titre}"
             + ("" if bloc.actif else "   (bloc INACTIF)"))
        for champ in rendus:
            ou = "f" if champ.chemin in dans_le_fichier else "d"
            attente = "  ⟳ liste non relevée" if champ.en_attente else ""
            dire(f"    ({ou}) {champ.chemin:<44} = "
                 f"{_valeur(champ.valeur, secret=champ.secret)}{attente}")
        for ligne in droits:
            ou = "f" if ligne.chemin in dans_le_fichier else "d"
            dire(f"    ({ou}) {ligne.chemin:<44} = {_valeur(ligne.valeur)}")
    dire()

    # ---- CE QUE RIEN NE LIT ----------------------------------------------
    perdues = orphelines(brut, panneau, registre)
    muettes = sorted(opaques(panneau))
    dire("— LES CLÉS DU FICHIER QUE RIEN NE LIT —")
    if not perdues:
        dire("  aucune : tout ce qui est écrit est lu par quelqu'un.")
    else:
        dire("  Ces lignes existent dans le fichier et n'atteignent AUCUN")
        dire("  lecteur. Elles se chargent sans erreur et ne font rien —")
        dire("  c'est ce qui les rend introuvables autrement.")
        dire()
        for chemin, valeur in perdues:
            # LE TYPE, PAS LA VALEUR. Une clé orpheline n'est déclarée nulle
            # part : rien ne dit si c'est un secret, et l'on ne devine pas au
            # nom. Or ce qu'on a besoin de savoir tient dans le chemin — la
            # valeur d'une clé que personne ne lit n'apprend rien de plus.
            dire(f"    ✗ {chemin}   ({type(valeur).__name__})")
    # ET CE QU'ON N'A PAS REGARDÉ SE DIT. « Je n'ai pas examiné là-dedans » et
    # « il n'y a rien à signaler » sont deux réponses différentes ; les
    # confondre laisserait croire à un examen complet qui n'a pas eu lieu.
    if muettes:
        dire()
        dire("  NON EXAMINÉ — ces tables n'ont pas de forme déclarée, donc")
        dire("  rien ne permet d'y distinguer une clé légitime d'une faute :")
        for m in muettes:
            dire(f"    ? {m}.*")
    dire()

    # ---- CE QUE LA COMPOSITION A DÉJÀ SIGNALÉ ----------------------------
    avertissements = list(getattr(panneau, "avertissements", ()) or ())
    dire("— LES AVERTISSEMENTS DE LA COMPOSITION —")
    if not avertissements:
        dire("  aucun.")
    for a in avertissements:
        dire(f"    ⚠ {a}")
    dire()

    # ---- ET CE QUE LA VÉRIFICATION DIT -----------------------------------
    try:
        soucis = cf.verifier(config)
    except Exception as e:                                    # noqa: BLE001
        soucis = [f"la vérification a échoué : {e}"]
    dire("— LA VÉRIFICATION DE COHÉRENCE —")
    if not soucis:
        dire("  rien à signaler.")
    for s in soucis:
        dire(f"    ⚠ {s}")

    dire("=" * 72)
    return "\n".join(lignes)


__all__ = ["feuilles", "connues", "orphelines", "rapport"]
