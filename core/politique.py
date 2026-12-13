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
"""Ce que le CORPS sait juger seul — § 3.4, § Q.1.

Le problème, tel qu'il se pose vraiment. « Toujours autoriser » ne s'offre pas
sur `Bash`, et c'est juste : la clé d'un blanc-seing est le NOM de l'outil, et
`ls -la` comme `rm -rf /` s'appellent `Bash`. Un « toujours » y accorderait les
deux d'un même clic. Mais du coup l'utilisateur revalide `ls` à longueur de
séance, et une question qu'on clique sans la lire ne protège plus personne :
c'est le même défaut, pris par l'autre bout.

**L'unité de décision n'est pas l'outil, c'est l'APPEL.** Ce fichier juge un
appel — son outil ET ses arguments — et rend l'un de trois mots :

    "accorder"   le corps répond seul, sans déranger
    "demander"   la question part, comme aujourd'hui
    None         il reste à arbitrer — le corps ne tranche pas

Trois principes, et le troisième est celui qu'on oublie :

  • **on ne demande pas au modèle ce que le code sait** (clause A.3-1). Mesuré
    au banc du micro-LLM : confier cette décision au modèle donnait 0/3, et
    l'un des échecs était « accorder » sur `Bash / rm -rf /`. Ce n'était pas un
    défaut de prompt — la décision est entièrement déterminée par des variables
    que le code a déjà en main ;
  • **le doute REFUSE de trancher.** Chaque fois qu'on ne sait pas — une
    commande qu'on ne reconnaît pas, un chemin qu'on ne sait pas résoudre, un
    argument illisible — on rend `"demander"`. Jamais l'inverse ;
  • **on ne juge que ce qu'on peut LIRE ENTIÈREMENT.** Une chaîne qui enchaîne,
    redirige ou substitue n'est plus une commande : son premier mot ne dit plus
    ce qu'elle fait. `ls && rm -rf /` commence par `ls`. On ne cherche donc pas
    à démêler — on refuse de juger, et la question part.

Ce fichier ne décide de rien tout seul : il est consulté par la porte, et
seulement quand le régime de séance et la grille « Qui valide, et comment » le
permettent tous les deux. Trois verrous indépendants, dont deux se règlent à
l'écran.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from core import contrats as ct

logger = logging.getLogger("core.politique")

ACCORDER, DEMANDER = "accorder", "demander"


# ============================================================================
# Les régimes de séance — le commutateur de l'utilisateur
# ============================================================================
# Quatre positions, et une seule chose les distingue : QUI a le droit de
# répondre à la place de l'humain.
#
#   prudent      personne. Tout ce qui est réglé « demander » demande. C'est le
#                comportement d'avant ce fichier, et c'est le DÉFAUT : un poste
#                qui s'ouvre en mode autonome est un poste dont personne n'a
#                choisi le mode.
#   autonome     le CODE de ce fichier, et lui seul, pour les appels qu'il sait
#                juger sûrs. Rien n'est mémorisé, rien n'est ouvert en bloc :
#                chaque appel est jugé sur ce qu'il contient.
#   verrouille   personne, et même pas les réglages : ce qui est réglé
#                « autoriser » repasse par la question. Pour une démo, une
#                séance à plusieurs, un poste prêté — les moments où l'on ne
#                veut pas qu'une commande parte pendant qu'on parle.
#   nevermind    personne ne demande rien. Tout ce qui serait passé par une
#                question passe. C'est le mode de quelqu'un qui sait ce qu'il
#                fait et qui veut qu'on lui fiche la paix — il existe parce
#                qu'à défaut, on obtient la même chose en cliquant « oui »
#                vingt fois sans lire, ce qui est pire : ça ressemble encore à
#                une surveillance.
#   nevermind_embarque
#                le cinquième, placé AVANT le nevermind global, et demandé en
#                ces mots le 23 septembre 2026 : « un nevermind avec
#                confirmation à l'embarquement — mais attention, l'embarquement
#                doit concerner les 3 écrans à la fois ». Aucune question
#                d'AUTORISATION : les actions passent. Mais ce qu'une action
#                fait REMONTER se confirme — une seule fois par action, pour
#                toutes ses pièces ensemble (voir `Sas.traverser_ensemble`),
#                avec le feutre à portée. C'est le régime de qui veut laisser
#                agir sans regarder, et regarder ce qui part.
PRUDENT, AUTONOME, VERROUILLE = "prudent", "autonome", "verrouille"
NEVERMIND_EMBARQUE, NEVERMIND = "nevermind_embarque", "nevermind"
REGIMES = (PRUDENT, AUTONOME, VERROUILLE, NEVERMIND_EMBARQUE, NEVERMIND)
# Les deux « nevermind » : aucune question d'autorisation. Ce qui les sépare
# est le RETOUR — confirmé une fois par action, ou parti sans question.
SANS_AUTORISATION = (NEVERMIND_EMBARQUE, NEVERMIND)

DIT_REGIME = {
    PRUDENT: "chaque geste réglé « demander » pose sa question",
    AUTONOME: "le corps répond seul aux appels qu'il sait juger sûrs",
    VERROUILLE: "tout repasse par la question, même ce qui est autorisé",
    NEVERMIND_EMBARQUE: "aucune question d'autorisation — mais ce qui remonte "
                        "se confirme, une fois par action, toutes pièces "
                        "ensemble",
    NEVERMIND: "plus aucune question — mais tes interdits tiennent toujours",
}

# CE QUE « NEVERMIND » NE FAIT PAS, et il faut le dire aussi précisément que
# ce qu'il fait, parce que c'est ce qui le sépare d'un interrupteur général.
#
#   • il ne rouvre pas un `interdit`. Un réglage posé à « interdit » est une
#     DÉCISION ; « ne me demande rien » n'a jamais voulu dire « ignore ce que
#     j'ai décidé ». Ce serait d'ailleurs le seul mode dont on ne pourrait pas
#     revenir sans relire tous ses réglages ;
#   • il ne défait aucun caviardage. `confidentialiser`, `absolue` et le cran
#     continuent de masquer. Le régime porte sur les QUESTIONS, pas sur le
#     filtre : se taire n'est pas laisser passer en clair ;
#   • il ne survit pas au redémarrage (voir `au_demarrage`).
SANS_QUESTION_MAIS_PAS_SANS_REGLES = True


def au_demarrage(cfg, journal=None) -> str:
    """Le régime à l'ouverture. **`nevermind` ne survit PAS au redémarrage.**

    Rend ce qu'il faut dire à l'utilisateur, ou `""`.

    Un poste qui rouvre en « nevermind » est un poste dont personne n'a choisi
    le mode — c'est la même raison qui fait que « prudent » est le défaut. Sauf
    qu'ici la conséquence n'est pas une question de trop : c'est une séance
    entière qui s'exécute sans en poser une seule, parce qu'on a coché quelque
    chose la semaine dernière et qu'on l'a oublié.

    Les trois autres régimes se gardent : ils ne font que déplacer où l'on
    demande, jamais s'il faut demander.
    """
    j = journal or logger
    r = regime(cfg)
    if r not in SANS_AUTORISATION:
        return ""
    try:
        cfg.ecrire("core.regime_seance", PRUDENT)
    except Exception as e:                                    # noqa: BLE001
        j.warning("🔒 le régime n'a pas pu être remis à « prudent » : %s", e)
        return ""
    dit = (f"le régime « {r} » ne se garde pas d'une séance à l'autre — "
           "on repart en « prudent ». Une séance qui ne pose aucune question "
           "d'autorisation doit être un choix qu'on vient de faire, pas une "
           "case cochée la semaine dernière.")
    j.warning("🔒 %s", dit)
    return dit


def regime(cfg) -> str:
    """Le régime réglé. **Illisible ⇒ `prudent`, jamais `autonome`.**

    Le fail-safe est asymétrique, comme celui de `validation.mode_pour` : une
    valeur qu'on ne comprend pas fait demander, quitte à agacer. L'inverse
    laisse passer en silence, et personne ne s'en aperçoit avant longtemps.
    """
    try:
        v = str(cfg.lire("core.regime_seance", PRUDENT) or PRUDENT).strip()
    except AttributeError:
        return PRUDENT
    return v if v in REGIMES else PRUDENT


# ============================================================================
# La table du § Q.1 — la partie qui ne regarde que la classe de risque
# ============================================================================
def politique_autorisation(risque: str, dans_travail: Any) -> Optional[str]:
    """La table § Q.1, EN CODE. `None` = il reste quelque chose à arbitrer.

    Deux variables, pas une : la classe de risque ET la cible. Lire chez soi
    est anodin ; lire ailleurs ne l'est plus — c'est le dossier de quelqu'un
    d'autre, et sur ce poste-là il porte des noms de patients.

    Il reste UNE zone de jugement, et une seule : l'écriture dans l'espace de
    travail. Là, la question « est-ce cohérent avec ce que l'utilisateur vient
    de demander ? » n'est dans aucune des deux variables, et le code ne doit
    pas faire semblant de la trancher. Il rend `None`, ce qui veut dire
    « demande à un humain », pas « refuse ».
    """
    dedans = dans_travail in (True, "oui", "true", "1")
    if risque in (ct.RESEAU, ct.EXECUTION, ct.DESTRUCTION):
        # Ni réversible, ni local. Le corps n'accorde jamais cela seul.
        return DEMANDER
    if risque == ct.LECTURE:
        return ACCORDER if dedans else DEMANDER
    if risque == ct.ECRITURE:
        return None if dedans else DEMANDER
    # Classe inconnue : la faute de frappe d'un manifeste ne devient pas un
    # accord. Fail-closed, invariant 1.
    return DEMANDER


# ============================================================================
# Lire une commande — l'étage qui manquait
# ============================================================================
# CE QUI COUPE COURT. Dès qu'un de ces signes paraît, la chaîne n'est plus UNE
# commande : elle en enchaîne plusieurs, en redirige la sortie, ou fait
# exécuter le résultat d'une autre. Son premier mot ne dit alors plus rien de
# ce qu'elle fait — `ls && rm -rf /` commence par `ls`, et `cat f > g` écrit.
#
# On ne cherche PAS à démêler. Un analyseur qui suivrait les enchaînements
# serait un second interpréteur de commandes, écrit par nous, à côté du vrai —
# et c'est le genre de pièce dont un écart d'une virgule s'appelle une faille.
# On refuse de juger, la question part, et l'utilisateur lit la commande.
ENCHAINEMENTS = (";", "&", "|", ">", "<", "`", "$(", "${", "\n", "\r")

# CE QUE LE CORPS SAIT ÊTRE UNE LECTURE. La liste est courte À DESSEIN : elle
# ne cherche pas à couvrir un interpréteur, seulement à reconnaître les gestes
# qu'on refait cinquante fois par séance et dont aucun ne modifie quoi que ce
# soit par lui-même.
#
# Ce qui a été ÉCARTÉ, et pourquoi — c'est la partie utile de cette liste :
#   sort, uniq   `sort -o fichier`, `uniq entree sortie` : ils écrivent.
#   sed, awk     `sed -i` récrit sur place ; `awk` sait ouvrir en écriture et
#                appeler `system()`. Deux langages complets, pas des lectures.
#   env          `env FOO=1 <n'importe quoi>` lance ce qu'on veut.
#   printenv     ne modifie rien, mais SORT des secrets — ce n'est pas la même
#                question, et ce fichier ne tranche pas celle-là.
#   xargs        lance une autre commande. Même raison qu'`env`.
LECTURE_SEULE = frozenset({
    "ls", "dir", "cat", "head", "tail", "wc", "stat", "file", "du", "df",
    "tree", "basename", "dirname", "realpath", "readlink",
    "grep", "rg", "find", "diff", "cmp", "which",
    "pwd", "whoami", "hostname", "date",
})

# CELLES QUI NE DÉSIGNENT RIEN. Sans argument de chemin, les autres ne disent
# pas OÙ elles regardent, et « où » est la moitié de la décision. Celles-ci
# n'ont pas de « où » : elles ne révèlent aucun fichier.
SANS_CIBLE = frozenset({"pwd", "whoami", "hostname", "date"})

# DES OPTIONS QUI CHANGENT LE MÉTIER. `find` est une lecture jusqu'à ce qu'on
# lui donne `-delete` ou `-exec` ; `git` est une lecture jusqu'à ce qu'un `-c`
# lui fasse exécuter un pager choisi par l'appelant. Ces deux-là méritent leur
# ligne parce que ce sont justement les deux qu'on emploie le plus.
OPTIONS_INTERDITES = {
    "find": ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fls",
             "-fprint", "-fprintf", "-fprint0"),
    "git": ("-c", "--exec-path", "--upload-pack", "--receive-pack",
            "--config-env"),
}

# Les sous-commandes de `git` qui ne touchent pas au dépôt. `git` sans
# sous-commande reconnue n'est pas jugé — il en a des dizaines, et deviner
# celles qu'on ne connaît pas est exactement ce qu'on s'interdit ici.
GIT_LECTURE = frozenset({
    "status", "log", "diff", "show", "branch", "remote", "rev-parse",
    "describe", "blame", "ls-files", "ls-tree", "shortlog", "tag", "config",
})


def commande_lisible(commande: str) -> tuple[bool, str]:
    """Cette commande est-elle une LECTURE, sans le moindre doute ?

    Rend `(oui, pourquoi)`. Le second membre sert au journal : un refus de
    juger qui ne dit pas ce qui l'a arrêté est un refus qu'on ne peut pas
    corriger, et l'on finit par croire que le régime autonome ne marche pas.

    **Ne lève jamais.** Une chaîne qu'on ne sait pas découper est une chaîne
    qu'on ne juge pas — ce qui est déjà la bonne réponse.
    """
    texte = (commande or "").strip()
    if not texte:
        return False, "commande vide"

    for signe in ENCHAINEMENTS:
        if signe in texte:
            return False, (f"la commande contient « {signe} » : ce n'est plus "
                           "une commande, son premier mot ne dit plus ce "
                           "qu'elle fait")
    try:
        mots = shlex.split(texte, posix=True)
    except ValueError as e:                                   # noqa: BLE001
        return False, f"commande indécoupable ({e})"
    if not mots:
        return False, "commande vide"

    # LE NOM NU, sans son chemin. `/usr/bin/ls` et `ls` sont la même lecture ;
    # exiger la forme nue ferait demander pour un chemin absolu parfaitement
    # ordinaire. On retire aussi un `.exe` de Windows.
    binaire = Path(mots[0]).name.lower()
    if binaire.endswith(".exe"):
        binaire = binaire[:-4]

    if binaire == "git":
        sous = next((m for m in mots[1:] if not m.startswith("-")), "")
        if sous not in GIT_LECTURE:
            return False, (f"« git {sous or '?'} » n'est pas dans les "
                           "sous-commandes de lecture connues")
        if sous == "config" and any(not m.startswith("-") for m in
                                    mots[mots.index(sous) + 1:]):
            # `git config cle valeur` ÉCRIT. Lu seul, `git config cle` lit.
            if len([m for m in mots[mots.index(sous) + 1:]
                    if not m.startswith("-")]) > 1:
                return False, "« git config » avec une valeur écrit le dépôt"
    elif binaire not in LECTURE_SEULE:
        return False, f"« {binaire} » n'est pas dans les lectures connues"

    for interdite in OPTIONS_INTERDITES.get(binaire, ()):
        for mot in mots[1:]:
            if mot == interdite or mot.startswith(interdite + "="):
                return False, (f"« {binaire} {interdite} » ne lit pas, "
                               "il agit")
    return True, ""


def cible_de(commande: str) -> list[str]:
    """Les chemins qu'une commande désigne. Vide si elle n'en désigne aucun.

    On garde tout ce qui n'est pas une option et qui n'est pas le binaire :
    c'est volontairement large. Un mot pris pour un chemin alors qu'il n'en est
    pas un — le motif d'un `grep`, par exemple — ne peut que faire DEMANDER de
    plus, jamais accorder de trop.
    """
    try:
        mots = shlex.split((commande or "").strip(), posix=True)
    except ValueError:
        return []
    return [m for m in mots[1:] if not m.startswith("-")]


# ============================================================================
# Où l'appel va-t-il regarder ?
# ============================================================================
CLES_DE_CHEMIN = ("path", "file", "file_path", "chemin", "fichier", "dossier",
                  "dir", "directory", "repertoire", "cible", "destination",
                  "notebook_path", "out_dir")


def chemins_de(arguments: Optional[Mapping]) -> list[str]:
    """Ce que cet appel désigne sur le disque. Large, à dessein.

    Deux sources : la commande d'un `Bash`, et les arguments nommés des autres
    outils. Un chemin oublié ici serait un chemin non vérifié — donc on ratisse
    plutôt que de trier, et l'on accepte qu'un mot innocent fasse poser une
    question de plus.
    """
    trouves: list[str] = []
    for cle, valeur in (arguments or {}).items():
        nom = str(cle).lower()
        if nom in ("command", "commande", "cmd"):
            trouves.extend(cible_de(str(valeur)))
        elif isinstance(valeur, str) and (
                nom in CLES_DE_CHEMIN or "/" in valeur or "\\" in valeur):
            trouves.append(valeur)
        elif isinstance(valeur, (list, tuple)):
            trouves.extend(str(v) for v in valeur if isinstance(v, str))
    return [t for t in trouves if t.strip()]


# LE CHEMIN D'UN SHELL N'EST PAS CELUI DE WINDOWS, et c'est le premier cas
# réel qui a fait demander là où il ne fallait pas. Le connecteur lance ses
# commandes par Git Bash : il en revient
# `/c/IA/VocalAgent/agent_workspace/Convention`, que `Path` de Windows lit
# comme `C:\c\IA\…` — un dossier qui n'existe pas, donc « hors de l'espace de
# travail », donc une question pour un `ls` parfaitement local.
#
# Le silence de ce cas est ce qui le rend vicieux : la commande est juste, la
# racine est juste, le verdict est prudent — et rien ne dit que la comparaison
# a porté sur deux chemins qui ne parlaient pas la même langue.
_LETTRE = re.compile(r"^/(?:cygdrive/)?([A-Za-z])(/|$)")


def _normaliser(brut: str) -> str:
    """La forme d'un shell POSIX ramenée à celle du poste. Sous Windows seul.

    Traduire `/c/x` en `C:/x` sur un vrai POSIX serait une faute : `/c` y est
    un dossier ordinaire. La traduction est donc gardée par le système, pas
    devinée du contenu.
    """
    if os.name != "nt":
        return brut
    m = _LETTRE.match(brut or "")
    if not m:
        return brut
    return f"{m.group(1).upper()}:/{brut[m.end():]}"


def _tete(arguments: Optional[Mapping]) -> str:
    """Le nom nu du binaire d'une commande, ou `""`. Ne lève jamais."""
    for cle in ("command", "commande", "cmd"):
        brut = (arguments or {}).get(cle)
        if isinstance(brut, str) and brut.strip():
            try:
                mots = shlex.split(brut.strip(), posix=True)
            except ValueError:
                return ""
            return Path(mots[0]).name.lower() if mots else ""
    return ""


def dans_le_travail(chemins: Iterable[str],
                    racines: Sequence[Path]) -> Optional[bool]:
    """TOUS ces chemins sont-ils sous l'un des espaces de travail ?

    `None` quand on ne peut pas conclure — aucune racine connue, ou un chemin
    qu'on ne sait pas résoudre. L'appelant traite `None` comme « dehors » ;
    le distinguer de `False` sert au journal, où « je ne sais pas où » et
    « je sais que c'est ailleurs » ne se corrigent pas de la même façon.

    Le `..` est neutralisé par `resolve()`, et c'est le point : sans lui,
    `workspace/../../Documents` passait pour un chemin de l'espace de travail.
    """
    bases = []
    for r in racines or ():
        try:
            bases.append(Path(r).resolve())
        except (OSError, ValueError):                         # noqa: PERF203
            continue
    if not bases:
        return None
    liste = [c for c in chemins]
    if not liste:
        return None
    for brut in liste:
        try:
            p = Path(_normaliser(brut)).expanduser()
            p = (p if p.is_absolute() else bases[0] / p).resolve()
        except (OSError, ValueError, RuntimeError):
            return None
        if not any(p == b or b in p.parents for b in bases):
            return False
    return True


# ============================================================================
# Le jugement d'un appel
# ============================================================================
def juger(outil: Mapping, arguments: Optional[Mapping] = None, *,
          racines: Sequence[Path] = ()) -> tuple[Optional[str], str]:
    """`(verdict, pourquoi)` pour CET appel. Le seul point d'entrée.

    `verdict` vaut `"accorder"`, `"demander"` ou `None` (il reste à arbitrer,
    donc on demande aussi — mais pas pour la même raison, et le journal le
    dit).

    Le motif est TOUJOURS rempli, y compris sur un accord. Un régime qui
    accorde sans dire pourquoi est un régime qu'on ne peut pas auditer, et le
    seul recours serait de le couper.
    """
    risque = str(outil.get("risque") or ct.RISQUE_CATALOGUE_DEFAUT)
    nom = str(outil.get("nom") or "?")
    args = arguments or {}

    # ① L'ÉTAGE QUI MANQUAIT : pour ce qui EXÉCUTE, la classe de l'outil ne dit
    #    rien de l'appel. `Bash` est en classe `execution` en bloc — c'est
    #    juste, puisqu'il peut tout — mais `ls -la` n'exécute rien de plus
    #    qu'un `Read`. On relit donc la commande, et on ne la reclasse en
    #    lecture QUE si on la reconnaît entièrement.
    #
    #    Le sens de la marche compte : on ABAISSE ici, ce qu'un module n'a
    #    jamais le droit de faire (`composer` ne laisse relever qu'un risque).
    #    C'est pour cela que ce code est au CORPS, dans un fichier que
    #    l'utilisateur peut lire, et non dans le manifeste d'un mod.
    if risque == ct.EXECUTION:
        commande = ""
        for cle in ("command", "commande", "cmd"):
            if isinstance(args.get(cle), str):
                commande = args[cle]
                break
        if not commande:
            return DEMANDER, f"« {nom} » exécute et l'on ne voit pas quoi"
        lisible, pourquoi = commande_lisible(commande)
        if not lisible:
            return DEMANDER, pourquoi
        risque = ct.LECTURE

    # ② OÙ. La cible décide autant que la classe — « lire chez soi » et « lire
    #    ailleurs » ne sont pas le même geste. Reste le cas des commandes qui
    #    ne désignent RIEN : `pwd`, `date`. Sans cette exception elles
    #    tomberaient dans « on ne sait pas où », donc dehors, donc une question
    #    — pour un mot qui ne révèle aucun fichier.
    chemins = chemins_de(args)
    binaire_sans_cible = (not chemins
                          and _tete(args) in SANS_CIBLE)
    dedans = True if binaire_sans_cible else dans_le_travail(chemins, racines)

    # ③ LA TABLE. Elle n'a pas bougé — c'est elle qui tranche, et le travail
    #    d'au-dessus n'a fait que lui donner des entrées justes.
    verdict = politique_autorisation(risque, dedans is True)
    if verdict == ACCORDER:
        ou = ("sans cible sur le disque" if binaire_sans_cible
              else "dans l'espace de travail")
        return ACCORDER, f"lecture {ou}"
    if verdict is None:
        return None, "une écriture dans l'espace de travail se juge à l'usage"
    if dedans is None and chemins:
        return DEMANDER, "on ne sait pas résoudre la cible"
    if dedans is None:
        return DEMANDER, "l'appel ne dit pas sur quoi il porte"
    if dedans is False:
        return DEMANDER, "la cible est hors de l'espace de travail"
    return DEMANDER, f"classe « {risque} » : ni réversible, ni local"


__all__ = ["ACCORDER", "DEMANDER", "PRUDENT", "AUTONOME", "VERROUILLE",
           "REGIMES", "NEVERMIND_EMBARQUE", "SANS_AUTORISATION",
           "DIT_REGIME", "regime", "politique_autorisation",
           "commande_lisible", "cible_de", "chemins_de", "dans_le_travail",
           "juger", "LECTURE_SEULE", "SANS_CIBLE", "ENCHAINEMENTS",
           "GIT_LECTURE", "OPTIONS_INTERDITES"]
