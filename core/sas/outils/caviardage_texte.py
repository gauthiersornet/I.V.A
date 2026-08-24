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
"""CAVIARDER DU TEXTE — la logique, séparée de la fenêtre qui la pilote.

Repris tel quel de la version archivée : c'est du code éprouvé, et le réécrire
pour le plaisir ferait perdre ce qui y a été appris. Il vit désormais dans
`core/sas/outils/`, parce qu'un module capable de remplacer le feutre est un
module capable de ne rien masquer (§ 13.2).

Le geste visé est celui du feutre : on passe sur les mots à masquer, et ils
disparaissent. Pas de sélection au caractère près, pas d'expression régulière à
écrire — on désigne des MOTS, parce que c'est l'unité qu'on lit et donc l'unité
qu'on juge sensible.

Quatre décisions, indépendantes, et c'est leur combinaison qui fait l'outil :

  • GARDER LA LONGUEUR ou non. La garder préserve la mise en page et laisse
    deviner qu'il s'agissait d'un mot court ; ne pas la garder casse cette
    fuite-là, au prix du cadrage.
  • TOUTES LES OCCURRENCES ou seulement celle qu'on a touchée. Un nom propre
    revient dix fois dans un compte rendu ; le masquer une fois ne protège
    rien.
  • IGNORER LA CASSE ou non. « Toto » et « toto » sont la même personne.
  • LA MÊME CHAÎNE pour toutes les occurrences, ou une chaîne différente à
    chaque fois. Le choix n'est pas cosmétique et se pense dans les deux sens :
    la même chaîne CONSERVE l'information « c'est le même », ce qui garde le
    texte compréhensible pour qui doit le lire ; des chaînes différentes la
    DÉTRUISENT, ce qui empêche de recouper les occurrences. Selon ce qu'on
    craint, l'un ou l'autre est le bon.

Ce module ne dessine rien : il tokenise, décide et remplace. La fenêtre vit
dans `core/ui/feutre.py`, ce qui rend tout ceci éprouvable sans écran.
"""

import random
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Les deux modes de l'outil. « mots » est le défaut, et c'est le geste rapide :
# on clique, on glisse, ça disparaît. « edition » est la porte de sortie —
# retoucher le texte à la main quand aucun découpage automatique ne convient.
MOTS, EDITION = "mots", "edition"
MODES = (MOTS, EDITION)

LIBELLES_MODES = {
    MOTS:    "🖍 Feutre — clique ou glisse sur les mots à masquer",
    EDITION: "✎ Édition — corrige le texte à la main",
}

# L'alphabet des chaînes de remplacement. MAJUSCULES et sans voyelles
# accentuées : le résultat doit se voir au premier coup d'œil comme un
# caviardage, et jamais se lire comme un mot qu'on aurait pu écrire.
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Bornes de longueur quand on NE garde PAS celle du mot d'origine. Elles
# évitent les deux extrêmes également mauvais : trois lettres se confondent
# avec un sigle, quarante transforment un compte rendu en mur.
LONGUEUR_MIN = 6
LONGUEUR_MAX = 11

# Ce qui compte pour un mot. Lettres (accents compris), chiffres, et les
# liaisons internes — un IPP « 0123456 », un nom composé « Marie-Claire » ou un
# identifiant « p.dupont » sont UN mot, pas deux ou trois. Les couper laisserait
# la moitié du nom en clair, ce qui est le pire résultat possible.
MOT = re.compile(r"[^\W_]+(?:[-'’.][^\W_]+)*", re.UNICODE)

# L'ÉLISION FRANÇAISE FAIT EXCEPTION. « l'IEP » n'est pas un mot composé : le
# « l' » est un article, et le garder collé casse l'appariement — cliquer sur
# « IEP » ailleurs dans le texte ne reconnaîtrait pas celui-ci, et le nom
# resterait en clair à l'endroit précis où on l'avait masqué une fois. On
# détache donc les particules élidées, et elles seules : « Marie-Claire » et
# « p.dupont » restent entiers.
ELISIONS = frozenset({"l", "d", "j", "n", "m", "t", "s", "c", "qu",
                      "L", "D", "J", "N", "M", "T", "S", "C", "Qu", "QU"})
_ELISION = re.compile(r"^([^\W\d_]{1,2})['’](.+)$", re.UNICODE)


@dataclass
class Reglages:
    """Les habitudes de l'utilisateur — persistées d'une session à l'autre."""

    mode: str = MOTS
    garder_longueur: bool = False
    toutes_occurrences: bool = True
    ignorer_casse: bool = True
    meme_chaine: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


def normaliser(brut) -> Reglages:
    """Des réglages propres, quoi qu'on lise dans le fichier.

    Fail-safe ORIENTÉ, comme partout : une valeur illisible retombe sur le
    choix le plus PROTECTEUR, jamais sur le plus permissif. « toutes les
    occurrences » et « ignorer la casse » valent donc vrai par défaut — se
    tromper vers le trop-masqué coûte de la lisibilité, se tromper vers le
    trop-peu laisse un nom en clair.
    """
    r = Reglages()
    if not isinstance(brut, dict):
        return r
    mode = str(brut.get("mode", r.mode)).strip().lower()
    r.mode = mode if mode in MODES else MOTS
    for champ, defaut in (("garder_longueur", False),
                          ("toutes_occurrences", True),
                          ("ignorer_casse", True),
                          ("meme_chaine", True)):
        valeur = brut.get(champ, defaut)
        r.__dict__[champ] = bool(valeur) if isinstance(valeur, bool) \
            else str(valeur).strip().lower() in ("1", "true", "vrai", "oui")
    return r


def _pliant(mot: str) -> str:
    """La forme sous laquelle deux mots sont « le même », casse ignorée.

    Les accents sont retirés en plus de la casse : « Élodie » et « ELODIE »
    doivent se répondre, et le second s'écrit couramment sans accent dans les
    applications métier — c'est même la façon dont un nom ressort d'un export.
    """
    sans = unicodedata.normalize("NFKD", mot)
    return "".join(c for c in sans if not unicodedata.combining(c)).lower()


def mots(texte: str) -> List[Tuple[int, int, str]]:
    """[(début, fin, mot)] — les mots du texte, dans l'ordre.

    Les élisions sont détachées (« l'IEP » → « l » puis « IEP ») pour que le
    nom s'apparie partout où il apparaît. Le reste des liaisons est conservé.
    """
    out = []
    for m in MOT.finditer(texte or ""):
        brut, debut = m.group(), m.start()
        coupe = _ELISION.match(brut)
        if coupe and coupe.group(1) in ELISIONS:
            particule, reste = coupe.group(1), coupe.group(2)
            out.append((debut, debut + len(particule), particule))
            saut = len(brut) - len(reste)
            out.append((debut + saut, m.end(), reste))
            continue
        out.append((debut, m.end(), brut))
    return out


def _chaine(longueur: int, tirage: random.Random) -> str:
    return "".join(tirage.choice(ALPHABET) for _ in range(max(1, longueur)))


def remplacement(mot: str, reglages: Reglages,
                 tirage: random.Random) -> str:
    """La chaîne qui prendra la place de ce mot."""
    if reglages.garder_longueur:
        return _chaine(len(mot), tirage)
    return _chaine(tirage.randint(LONGUEUR_MIN, LONGUEUR_MAX), tirage)


def cibles(texte: str, choisis: Iterable[str], reglages: Reglages) -> List[int]:
    """Les INDEX (dans `mots(texte)`) qui seront caviardés.

    `choisis` : les mots que l'utilisateur a touchés. Selon les réglages, on
    étend à leurs homonymes — c'est la différence entre masquer un nom et
    masquer une occurrence d'un nom.
    """
    tous = mots(texte)
    voulus = [m for m in choisis if m]
    if not voulus:
        return []
    if not reglages.toutes_occurrences:
        # Sans extension, on ne peut désigner que ce qui a été touché — et on
        # le repère par sa forme exacte, casse comprise.
        exacts = set(voulus)
        return [i for i, (_d, _f, m) in enumerate(tous) if m in exacts]
    if reglages.ignorer_casse:
        formes = {_pliant(m) for m in voulus}
        return [i for i, (_d, _f, m) in enumerate(tous)
                if _pliant(m) in formes]
    formes = set(voulus)
    return [i for i, (_d, _f, m) in enumerate(tous) if m in formes]


def appliquer(texte: str, choisis: Sequence[str], reglages: Reglages,
              tirage: Optional[random.Random] = None) -> Tuple[str, Dict[str, str]]:
    """Rend (texte caviardé, table des remplacements appliqués).

    La table sert à DIRE ce qui a été masqué sans révéler quoi : elle compte
    les occurrences par mot d'origine, et c'est l'appelant qui décide s'il
    l'affiche à l'utilisateur — jamais au modèle, évidemment.

    Le remplacement se fait de la FIN vers le DÉBUT. Une substitution change la
    longueur du texte, donc décale tout ce qui suit : en partant du début, le
    deuxième remplacement tomberait à côté, et d'autant plus loin qu'il y en a.
    """
    tirage = tirage or random.Random()
    tous = mots(texte)
    index = cibles(texte, choisis, reglages)
    if not index:
        return texte, {}
    # LA MÊME CHAÎNE POUR LES MÊMES MOTS. La clé suit la règle de casse : en
    # « ignorer la casse », « Toto » et « toto » partagent leur remplacement,
    # sinon chacun a le sien. Sans cette cohérence, l'option « même chaîne »
    # ne tiendrait pas sa promesse sur un texte qui varie la casse — c'est-à
    # dire sur tous les textes.
    memoire: Dict[str, str] = {}
    table: Dict[str, int] = {}
    morceaux = texte
    for i in sorted(index, reverse=True):
        debut, fin, mot = tous[i]
        if reglages.meme_chaine:
            cle = _pliant(mot) if reglages.ignorer_casse else mot
            if cle not in memoire:
                memoire[cle] = remplacement(mot, reglages, tirage)
            valeur = memoire[cle]
        else:
            valeur = remplacement(mot, reglages, tirage)
        morceaux = morceaux[:debut] + valeur + morceaux[fin:]
        table[mot] = table.get(mot, 0) + 1
    return morceaux, table


def resume(table: Dict[str, int]) -> str:
    """Ce qui a été masqué, pour l'utilisateur SEUL.

    Volontairement destiné à l'écran et pas au modèle : il porte les mots
    d'origine, donc exactement ce qu'on vient de retirer du texte. Le donner au
    cerveau annulerait le caviardage.
    """
    if not table:
        return "rien n'a été masqué"
    total = sum(table.values())
    detail = ", ".join(f"{m} ×{n}" if n > 1 else m
                       for m, n in sorted(table.items()))
    return f"{total} occurrence(s) masquée(s) : {detail}"
