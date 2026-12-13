#!/usr/bin/env python3
"""Le filtre de parole — la bibliothèque prêtée aux connecteurs. § 7.2, § 4.2.

> Un `Parole()` est déjà purgé des zones de protocole du connecteur — c'est lui
> qui sait où elles commencent — et déjà découpé en unités prononçables.

Ce fichier porte le SAVOIR-FAIRE ; le connecteur porte les MARQUEURS. La moitié
de ce code est commune aux trois cerveaux : la laisser chez Copilot ferait que
le prochain connecteur la réécrive ou dégrade la chaîne vocale, que le § 4.2
appelle l'identité du produit.

Deux règles chèrement acquises, et elles ne se devinent pas.

**Un point collé des deux côtés n'est pas une fin de phrase.** « rapport.docx »
se coupait en « rapport. » puis « docx » : deux phrases, deux appels à la
synthèse, une pause au milieu, et le nom prononcé en morceaux. Le même défaut
hachait « 3.14 », « chr-orleans.fr » et « 12:30 ». La règle est celle de la
typographie, pas de la grammaire : un point de phrase est suivi d'une espace ou
termine le texte. Ce qu'elle ne résout pas, sciemment : « M. Dupont » coupe
encore, faute de lexique — une pause de trop après « M. » s'entend à peine, un
nom de fichier épelé en deux morceaux s'entend beaucoup.

**On ne recolle pas la ponctuation.** Une version resserrait les espaces devant
« ? » et « : » et cassait la typographie française, où ces signes PRENNENT une
espace : « Comment vas-tu ? » devenait « Comment vas-tu? », et « En résumé : »
perdait son deux-points, donc sa frontière de phrase.
"""

from __future__ import annotations

import re
from typing import Iterator, Optional, Sequence

# Le deux-points en fait partie : « En résumé : » est une frontière, et la
# synthèse doit y respirer.
FINS_DE_PHRASE = ".!?…:\n"

_LIEN_MARKDOWN = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")
# Les liens que certaines consoles affichent SANS leur schéma : ils survivaient
# à la règle du dessus et se faisaient épeler segment par segment.
_LIEN_NU = re.compile(r"\b(?:www\.)?[\w-]+(?:\.[\w-]+){1,}(?:/\S*)?\b(?=\s|$)")
_ACCENTS = re.compile(r"[*#_]{1,3}")
_BACKTICKS = re.compile(r"`+")
_ESPACES = re.compile(r"\s{2,}")
_BLOC_CODE = re.compile(r"```.*?```", re.S)


def frontiere(texte: str) -> Optional[int]:
    """L'indice de la fin de phrase, ou None.

    Un point ENTRE deux caractères de mot est un séparateur interne — on passe.
    """
    for i, ch in enumerate(texte):
        if ch not in FINS_DE_PHRASE:
            continue
        if ch in ".:":
            avant = texte[i - 1] if i else " "
            apres = texte[i + 1] if i + 1 < len(texte) else " "
            if avant.isalnum() and apres.isalnum():
                continue
        return i
    return None


def sans_blocs_code(texte: str) -> str:
    """Un bloc de code ne se prononce pas. Il s'affiche, il se copie."""
    return _BLOC_CODE.sub(" ", texte)


def sans_zones(texte: str, marques: Sequence[tuple[str, str]]) -> str:
    """Retire les zones de PROTOCOLE, délimitées par les marques du connecteur.

    C'est le connecteur qui sait où elles commencent (§ 7.2) — d'où les marques
    en paramètre plutôt qu'en dur. Sans cette purge, la synthèse lit la trame
    `{"jsonrpc"…}` clé par clé, et l'on entend un agent réciter du JSON.

    **Une zone OUVERTE et non refermée est retirée jusqu'à la fin.** Le texte
    arrive au fil de l'eau : une trame à moitié écrite n'est pas encore un
    appel, mais elle est déjà imprononçable.
    """
    for debut, fin in marques or ():
        if not debut:
            continue
        while True:
            i = texte.find(debut)
            if i < 0:
                break
            j = texte.find(fin, i + len(debut)) if fin else -1
            if j < 0:
                texte = texte[:i]
                break
            texte = texte[:i] + " " + texte[j + len(fin):]
    return texte


def pour_la_voix(texte: str) -> str:
    """Ce qui reste quand on a retiré ce qui ne se dit pas."""
    t = _LIEN_MARKDOWN.sub(r"\1", texte)
    t = _URL.sub("", t)
    t = _LIEN_NU.sub("", t)
    t = _BACKTICKS.sub("", t)
    t = _ACCENTS.sub("", t)
    # PAS de recollage de ponctuation ici — voir l'entête.
    t = _ESPACES.sub(" ", t)
    return t.strip()


def dicible(texte: str, marques: Sequence[tuple[str, str]] = ()) -> str:
    """Le chemin complet : protocole, blocs de code, puis nettoyage."""
    return pour_la_voix(sans_blocs_code(sans_zones(texte, marques)))


def _masquer(texte: str, marques: Sequence[tuple[str, str]] = ()) -> str:
    """Les zones imprononçables, remplacées par des espaces de MÊME LONGUEUR.

    C'est ce qui permet de chercher une frontière de phrase sans perdre les
    indices du texte brut. Une zone ouverte et non refermée est masquée jusqu'à
    la fin : elle n'est pas encore un appel, mais elle est déjà imprononçable,
    et aucune frontière ne doit s'y trouver.
    """
    masque = list(texte)

    def blanchir(i: int, j: int) -> None:
        # TOUT est blanchi, retours à la ligne compris. Les garder paraissait
        # respectueux de la mise en page ; or `\n` EST une fin de phrase, et
        # une frontière tombait alors au milieu d'une trame masquée — on
        # découpait au mauvais endroit et l'on prononçait la moitié du JSON.
        for k in range(i, min(j, len(masque))):
            masque[k] = " "

    for debut, fin in marques or ():
        if not debut:
            continue
        i = texte.find(debut)
        while i >= 0:
            j = texte.find(fin, i + len(debut)) if fin else -1
            j = len(texte) if j < 0 else j + len(fin)
            blanchir(i, j)
            i = texte.find(debut, j) if j < len(texte) else -1
    for m in _BLOC_CODE.finditer(texte):
        blanchir(m.start(), m.end())
    # Un bloc de code ouvert et non refermé : même raison.
    ouvert = texte.rfind("```")
    if ouvert >= 0 and texte.count("```") % 2 == 1:
        blanchir(ouvert, len(texte))
    return "".join(masque)


def phrases(texte: str, marques: Sequence[tuple[str, str]] = ()
            ) -> Iterator[str]:
    """Découpe en unités prononçables. Rien ne se perd, rien ne se coupe mal."""
    reste = dicible(texte, marques)
    while reste:
        i = frontiere(reste)
        if i is None:
            morceau, reste = reste, ""
        else:
            morceau, reste = reste[:i + 1], reste[i + 1:]
        morceau = morceau.strip()
        if morceau:
            yield morceau
        reste = reste.lstrip()


class Debit:
    """Un flux de texte qui rend des phrases COMPLÈTES, au fil de l'eau.

    Le connecteur pousse ce qu'il reçoit ; le débit ne rend une phrase que
    lorsqu'elle est finie. C'est ce qui permet de synthétiser pendant que le
    modèle écrit encore, sans prononcer une demi-phrase.

    `reste()` vide ce qui n'a pas atteint de frontière — la dernière phrase
    d'une réponse ne se termine pas toujours par un point, et la perdre serait
    perdre la conclusion.
    """

    def __init__(self, marques: Sequence[tuple[str, str]] = ()):
        self.marques = tuple(marques or ())
        self._tampon = ""

    def pousser(self, morceau: str) -> Iterator[str]:
        """Le tampon reste BRUT ; on cherche les frontières sur un MASQUE.

        La première version nettoyait le tampon, en retirait les phrases
        finies, et re-stockait le reste NETTOYÉ. Or nettoyer resserre les
        espaces et coupe les extrémités : « … Comment » perdait son espace
        finale, et le morceau suivant s'y collait — « Commentvas-tu ». Le
        défaut n'apparaît qu'au fil de l'eau, jamais sur un texte entier, ce
        qui est la pire façon d'apparaître.

        D'où le masque : les zones qu'on ne prononce pas sont remplacées par
        des espaces de MÊME LONGUEUR. Les indices restent ceux du brut, on
        découpe le brut, et aucun séparateur ne se perd.
        """
        self._tampon += morceau or ""
        masque = _masquer(self._tampon, self.marques)
        rendu = 0
        while True:
            i = frontiere(masque[rendu:])
            if i is None:
                break
            # Le masque sert à TROUVER la frontière, sans décaler les indices ;
            # la phrase, elle, se nettoie pour de bon — sinon on découpe au bon
            # endroit et l'on prononce quand même la trame.
            phrase = dicible(self._tampon[rendu:rendu + i + 1], self.marques)
            rendu += i + 1
            if phrase:
                yield phrase
        if rendu:
            self._tampon = self._tampon[rendu:]

    def reste(self) -> str:
        """Ce qui n'a pas atteint de frontière. Vide le tampon."""
        r = dicible(self._tampon, self.marques).strip()
        self._tampon = ""
        return r


__all__ = ["FINS_DE_PHRASE", "frontiere", "sans_blocs_code", "sans_zones",
           "pour_la_voix", "dicible", "phrases", "Debit"]
