#!/usr/bin/env python3
"""
La palette : remplir les variables du micro-contexte, en pur code.

Étage 1 du plan, § E de la doctrine. `micro_socle.py` DÉCLARE quelles variables
existent, avec leur type et leur borne ; ce module les REMPLIT. Aucune
inférence ici non plus : une variable remplie par un modèle serait une
hallucination déguisée en fait.

Les trois lois de § E.1, et ce qu'elles impliquent dans le code :

1. **Tout est rempli par du code.** Une variable qu'on ne sait pas remplir pour
   un événement n'existe pas pour cet événement — `remplir()` la met dans
   `manquantes` plutôt que de produire une chaîne vide. Un prompt amputé en
   silence ressemble à un succès : c'est le pire mode de défaillance.

2. **Le catégoriel bat le brut.** Chaque fois qu'une heuristique peut
   transformer du texte en catégorie, on publie la catégorie : le petit modèle
   DÉCIDE, il ne parse pas. C'est la clause A.3-1 industrialisée.

3. **Tout a un type et une borne.** La troncature laisse une marque, et elle
   tronque à `borne - len(marque)` : le pire cas calculé à la validation
   (§ D.4) reste donc un vrai majorant, jamais dépassé à l'exécution.

L'asymétrie des heuristiques, assumée une fois pour toutes : **rater une
automatisation, oui ; fuiter une donnée, non.** Quand une heuristique doute,
elle penche du côté qui coûte une gêne à l'utilisateur, jamais du côté qui
coûte une fuite ou une action non signée.
"""

import logging
import re
import time
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import micro_outils as mo
from micro_socle import (EVENEMENTS, VARIABLES_COMMUNES, VARIABLES_PROCESSUS,
                         Var, variables_de)

logger = logging.getLogger("micro_palette")

MARQUE_TRONCATURE = "…[tronqué]"
# Longueur maximale d'un élément de liste, pour que `Var.pire_cas()` (qui
# compte 40 caractères par entrée) reste un majorant honnête.
ELEMENT_LISTE_MAX = 40


# ----------------------------------------------------------------------------
# Bornes et formatage
# ----------------------------------------------------------------------------
def tronquer(texte, n: int) -> str:
    """Tronque À n caractères MARQUE COMPRISE.

    Ce détail fait toute la différence pour le budget : si la marque
    s'ajoutait par-dessus la borne, chaque variable tronquée dépasserait
    silencieusement son plafond, et le contrôle de § D.4 mentirait.
    """
    texte = "" if texte is None else str(texte)
    if n is None or len(texte) <= n:
        return texte
    if n <= len(MARQUE_TRONCATURE):
        return texte[:n]
    return texte[:n - len(MARQUE_TRONCATURE)] + MARQUE_TRONCATURE


def formater(var: Var, valeur) -> Optional[str]:
    """Valeur brute → texte typé et borné. None = invalide, donc manquante.

    Une catégorielle hors de son ensemble n'est pas « à peu près bonne » :
    elle est refusée. Publier une catégorie inventée reviendrait à ouvrir
    l'ensemble fermé que la clause A.3-2 ferme.
    """
    if valeur is None:
        return None
    if var.type == "bool":
        return "oui" if valeur else "non"
    if var.type == "num":
        try:
            n = float(valeur)
        except (TypeError, ValueError):
            return None
        return str(int(n)) if n == int(n) else f"{n:.2f}"
    if var.type == "cat":
        v = str(valeur)
        if v not in var.options:
            logger.warning("catégorie « %s » hors de l'ensemble %s",
                           v, var.options)
            return None
        return v
    if var.type == "chemin":
        return tronquer(valeur, 260)
    if var.type == "liste":
        elements = [tronquer(str(e), ELEMENT_LISTE_MAX)
                    for e in (valeur or [])]
        garde, reste = elements[:var.borne], len(elements) - (var.borne or 0)
        rendu = ", ".join(garde)
        if reste > 0:
            rendu += f" (+{reste})"
        return tronquer(rendu, var.pire_cas())
    return tronquer(valeur, var.borne)


# ----------------------------------------------------------------------------
# Heuristiques catégorielles (§ E.3, E.4, E.6)
# ----------------------------------------------------------------------------
_URL = re.compile(r"^(https?://|www\.)\S+$", re.I)
_CHEMIN = re.compile(r"^([a-zA-Z]:[\\/]|\\\\|/|\./|\.\./|~/)[^\n]*$")
_ERREUR = re.compile(
    r"traceback|exception|stacktrace|\berror\b|\berreur\b|\bfatal\b"
    r"|^\s*at [\w.$]+\(|errno|segmentation fault|core dumped"
    r"|\bE\d{4}\b|npm ERR!|\bpanic:", re.I | re.M)
_CODE = re.compile(
    r"^\s*(def |class |import |from \w+ import|function |const |let |var |"
    r"public |private |#include|package |using |SELECT |INSERT |UPDATE )"
    r"|[{};]\s*$|=>|::|</\w+>", re.I | re.M)


def nature_presse_papier(texte: str) -> str:
    """cat{url, code, erreur, chemin, tableau, texte} — heuristique pure code.

    L'ordre de test n'est pas indifférent : une trace d'erreur contient
    souvent des chemins et du code, mais c'est bien « erreur » qui décrit ce
    que l'utilisateur veut qu'on en fasse. Le repli est « texte » — la
    catégorie la plus neutre, celle qui n'induit aucune action particulière.
    """
    t = (texte or "").strip()
    if not t:
        return "texte"
    lignes = [l for l in t.splitlines() if l.strip()]
    if len(lignes) == 1:
        if _URL.match(t):
            return "url"
        if _CHEMIN.match(t) and " " not in t.strip():
            return "chemin"
    if _ERREUR.search(t):
        return "erreur"
    # Tableau : plusieurs lignes qui partagent le MÊME nombre de séparateurs.
    if len(lignes) >= 2:
        for sep in ("\t", ";", "|"):
            comptes = {l.count(sep) for l in lignes[:12]}
            if len(comptes) == 1 and comptes.pop() >= 1:
                return "tableau"
    if _CODE.search(t):
        return "code"
    return "texte"


def type_present(a_texte: bool, a_image: bool) -> str:
    """cat{texte, image, les_deux, vide} — lu SANS ouvrir le presse-papier.

    C'est la clause A.3-1 en action : le modèle ne devine pas ce que contient
    le presse-papier d'après les mots de l'utilisateur, on le lui dit.
    """
    if a_texte and a_image:
        return "les_deux"
    if a_image:
        return "image"
    if a_texte:
        return "texte"
    return "vide"


def risque_outil(nom: str) -> str:
    """cat de § Q.1. Un outil hors catalogue est traité comme destructeur.

    Fail-closed : un outil dont personne n'a écrit la classe de risque n'est
    pas « probablement inoffensif ». Il sort du domaine de l'arbitre, et il
    n'est jamais éligible au « pour tous ». C'est aussi un signal de bug —
    la table est censée couvrir tout le catalogue.
    """
    # Les deux tables : celle du micro-LLM ET celle du cerveau principal.
    # N'en regarder qu'une faisait crier au loup sur « Read » ou « Bash ».
    if nom not in mo.RISQUES and nom not in mo.RISQUES_PRINCIPAL:
        logger.warning("outil « %s » sans classe de risque : traité comme "
                       "« destruction » jusqu'à ce qu'on l'ait classé", nom)
    return mo.risque(nom)


_TOKEN_CHEMIN = re.compile(
    r"(?:[a-zA-Z]:[\\/][^\s\"',;|]*|\\\\[^\s\"',;|]+|(?:\./|\.\./|/)[^\s\"',;|]*"
    r"|~[\\/][^\s\"',;|]*)")


def cible_dans_workspace(arguments, workspace) -> bool:
    """La cible reste-t-elle dans le dossier de travail ?

    **Faux dès qu'on n'en est pas sûr.** Cette variable dit à l'arbitre
    « c'est local, tu peux accorder » ; répondre vrai par défaut ferait
    accorder l'inconnu. Aucun chemin trouvé ⇒ rien de prouvé ⇒ faux.
    Un seul chemin sortant suffit à faire basculer l'ensemble.
    """
    if not workspace:
        return False
    try:
        racine = Path(workspace).resolve()
    except Exception:
        return False

    texte = arguments if isinstance(arguments, str) else str(arguments or "")
    chemins = _TOKEN_CHEMIN.findall(texte)
    if not chemins:
        return False
    for brut in chemins:
        try:
            cible = Path(brut.strip("\"'")).expanduser()
            cible = (racine / cible).resolve() if not cible.is_absolute() \
                else cible.resolve()
            cible.relative_to(racine)
        except Exception:
            return False              # hors racine, illisible, ou traversant
    return True


_FENCE = re.compile(r"```([\w+-]*)\n(.*?)```", re.S)
# Verbes d'invite, ancrés en DÉBUT de ligne : « git » au milieu d'une phrase
# n'est pas une commande, « git push » en tête de ligne l'est. La liste penche
# volontairement vers le large — un faux positif coûte une validation de trop,
# un faux négatif laisse passer une commande que personne n'a vue.
_SHELL = re.compile(
    r"^\s*(sudo |rm |del |rmdir |mv |cp |chmod |chown |kill |taskkill |"
    r"curl |wget |ssh |scp |git |npm |pnpm |yarn |pip |python |node |docker |"
    r"kubectl |powershell|cmd |reg |net |sc |systemctl |apt|yum|brew|"
    r"ls |dir |cd |mkdir |touch |cat |head |tail |grep |find |sed |awk |"
    r"tar |zip |unzip |echo |export |ping |netstat |ipconfig |ifconfig |"
    r"(Get|Set|New|Remove|Start|Stop|Invoke)-\w+)",
    re.I | re.M)
_LANGAGES_SHELL = {"bash", "sh", "zsh", "shell", "console", "powershell",
                   "ps1", "cmd", "bat", "batch", "dosbatch"}


def extraire_blocs_code(texte: str) -> List[str]:
    """Blocs ```…``` extraits par le code, tels quels (§ E.3)."""
    return [corps.strip() for _lang, corps in _FENCE.findall(texte or "")]


def contient_commande(texte: str) -> bool:
    """Un bloc ressemble-t-il à une commande shell ?

    **Vrai au moindre doute.** Un faux positif coûte une validation inutile ;
    un faux négatif laisse passer une commande sans que personne l'ait vue.
    Le langage annoncé sur la clôture suffit, même si le corps paraît anodin.
    """
    for lang, corps in _FENCE.findall(texte or ""):
        if lang.lower() in _LANGAGES_SHELL:
            return True
        if _SHELL.search(corps):
            return True
    # Hors bloc : une ligne préfixée « $ » ou « > » est une invite de commande.
    for ligne in (texte or "").splitlines():
        if re.match(r"^\s*[$>]\s+\S", ligne) or _SHELL.match(ligne):
            return True
    return False


def sujet_probable(prompt: str, sujets: Optional[Mapping] = None) -> str:
    """Sujet d'aide deviné par mots-clés, « inconnu » à défaut (§ E.6)."""
    if sujets is None:
        try:
            import config_help
            sujets = config_help.CONFIG_HELP
        except Exception:
            return "inconnu"
    mots = re.findall(r"\w+", (prompt or "").lower())
    if not mots:
        return "inconnu"
    scores = {}
    for cle, bloc in sujets.items():
        # Les mots-clés sont curés à la main dans `config_help` : on les prend
        # tels quels. Le titre, lui, apporte du bruit — d'où le filtre.
        vocabulaire = {cle.lower()}
        vocabulaire |= {m.lower() for m in bloc.get("keywords", ())}
        vocabulaire |= {m for m in re.findall(
            r"\w+", str(bloc.get("titre", "")).lower()) if len(m) > 4}
        score = sum(1 for m in mots if m in vocabulaire)
        if score:
            scores[cle] = score
    if not scores:
        return "inconnu"
    return max(scores.items(), key=lambda kv: kv[1])[0]


def echange_courant(user_prompt: str, reponse_llm: str) -> str:
    """La paire du tour EN COURS, bornée champ par champ (§ D.2).

    Remplace `{{conversation}}` : l'historique long appartient au gros LLM.
    Ce qui entre ici a un volume connu d'avance, quelle que soit la durée de
    la session — c'est toute la différence.
    """
    bouts = []
    if user_prompt:
        bouts.append("Utilisateur : " + tronquer(user_prompt, 400))
    if reponse_llm:
        bouts.append("Agent : " + tronquer(reponse_llm, 760))
    return "\n".join(bouts)


# ----------------------------------------------------------------------------
# Remplisseurs dérivés — ce que le code CALCULE plutôt que de le recevoir
# ----------------------------------------------------------------------------
def _dim(brut):
    d = brut.get("image_dimensions")
    if d:
        return d
    t = brut.get("image_taille")
    return f"{t[0]}x{t[1]}" if t else None


def _fichier(champ):
    def f(brut):
        chemin = brut.get("fichier")
        if not chemin:
            return None
        p = Path(chemin)
        return {"nom": p.name, "ext": p.suffix.lstrip("."),
                "taille": (p.stat().st_size if p.exists() else None)}[champ]
    return f


REMPLISSEURS = {
    "horodatage": lambda b: b.get("horodatage") or time.strftime("%d/%m %H:%M:%S"),
    "echange_courant": lambda b: echange_courant(b.get("user_prompt", ""),
                                                 b.get("reponse_llm", "")),
    "presse_papier_nature": lambda b: nature_presse_papier(
        b.get("presse_papier", "")),
    "presse_papier_longueur": lambda b: b.get(
        "presse_papier_longueur", len(b.get("presse_papier") or "")),
    "presse_papier_type_present": lambda b: type_present(
        bool(b.get("presse_a_texte")), bool(b.get("presse_a_image"))),
    "outil_risque": lambda b: risque_outil(b.get("outil", "")),
    "cible_dans_workspace": lambda b: cible_dans_workspace(
        b.get("arguments"), b.get("workspace")),
    "blocs_code": lambda b: extraire_blocs_code(b.get("reponse_llm", "")),
    "contient_commande": lambda b: contient_commande(b.get("reponse_llm", "")),
    "sujet_probable": lambda b: sujet_probable(b.get("user_prompt", "")),
    "image_dimensions": _dim,
    "fichier_nom": _fichier("nom"),
    "fichier_ext": _fichier("ext"),
    "fichier_taille": _fichier("taille"),
    "fichiers_workspace": lambda b: b.get("fichiers_workspace") or lister_workspace(
        b.get("workspace")),
}


def lister_workspace(workspace, maxi: int = 20) -> List[str]:
    """Noms des fichiers du dossier de travail — pour « le rapport de mars »."""
    if not workspace:
        return []
    try:
        d = Path(workspace)
        return sorted(f.name for f in d.iterdir() if f.is_file())[:maxi]
    except Exception:
        return []


# ----------------------------------------------------------------------------
# Remplissage et assemblage
# ----------------------------------------------------------------------------
def remplir(evenement: str, brut: Mapping,
            processus: bool = False) -> Tuple[Dict[str, str], List[str]]:
    """(valeurs formatées, variables manquantes) pour cet événement.

    Une variable absente n'est pas rendue vide : elle est SIGNALÉE. Le hook
    qui la publie doit la fournir, ou le prompt qui l'interpole a un défaut —
    dans les deux cas quelqu'un doit le savoir.
    """
    palette = variables_de(evenement, processus=processus)
    valeurs, manquantes = {}, []
    for nom, var in palette.items():
        remplisseur = REMPLISSEURS.get(nom)
        try:
            brute = remplisseur(brut) if remplisseur else brut.get(nom)
        except Exception as e:
            logger.warning("remplissage de « %s » : %s", nom, e)
            brute = None
        rendu = formater(var, brute)
        if rendu is None or rendu == "":
            manquantes.append(nom)
        else:
            valeurs[nom] = rendu
    return valeurs, manquantes


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def assembler(gabarit: str, valeurs: Mapping[str, str]) -> Tuple[str, List[str]]:
    """Interpole, et DIT ce qui n'a pas pu l'être.

    Le contrat est le même qu'à la validation : ce qui manque se voit. Un
    placeholder sans valeur est remplacé par une mention explicite plutôt que
    par du vide — le modèle doit pouvoir arbitrer en sachant qu'il ne sait pas.
    """
    absents = []

    def sub(m):
        nom = m.group(1)
        if nom in valeurs:
            return valeurs[nom]
        absents.append(nom)
        return "(non disponible)"

    return _PLACEHOLDER.sub(sub, gabarit or ""), absents


def verifier_budget(texte: str, plafond: int) -> Optional[str]:
    """Le prompt réellement assemblé tient-il dans le plafond ? (§ D.4)"""
    if len(texte) > plafond:
        return (f"prompt assemblé de {len(texte)} caractères, plafond "
                f"{plafond} — la validation aurait dû le voir venir")
    return None
