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
hachait « 3.14 », « ch-exemple.fr » et « 12:30 ». La règle est celle de la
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
from typing import Iterable, Iterator, Optional, Sequence

# Le deux-points en fait partie : « En résumé : » est une frontière, et la
# synthèse doit y respirer. Le point-virgule aussi, pour la même raison.
#
# LE RETOUR À LA LIGNE EST UNE FRONTIÈRE INCONDITIONNELLE, et c'est le seul.
# Les autres se discutent (voir `frontiere`) ; celui-là, jamais : personne
# n'écrit un retour à la ligne au milieu d'un mot, et l'orchestrateur s'en sert
# précisément pour recoller les phrases que le connecteur a séparées.
#
# LA VIRGULE N'EN EST PAS. Elle sépare des propositions, pas des phrases : y
# découper hacherait la prosodie et rendrait la lecture haletante.
FINS_DE_PHRASE = ".!?…:;\n"

_LIEN_MARKDOWN = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")
# Les liens que certaines consoles affichent SANS leur schéma : ils survivaient
# à la règle du dessus et se faisaient épeler segment par segment.
#
# UN NOM DE FICHIER N'EST PAS UN DOMAINE, ET UN DÉCIMAL NON PLUS. La règle
# tenait sur « mot point mot », ce qui décrit aussi bien `example.com` que
# `config.py` ou `3.5` — et ce qui ne les faisait pas épeler, mais SUPPRIMER.
# Mesuré : « ouvre le fichier config.py puis relance » se prononçait « ouvre le
# fichier puis relance », et « il reste 3.5 secondes » devenait « il reste
# secondes ». Une consigne changeait de sens sans qu'une ligne le dise.
#
# On exige donc un SIGNE de lien, jamais la seule présence d'un point : le
# préfixe `www.`, un chemin, ou une extension de domaine connue. Le reste se
# prononce. L'arbitrage est volontairement asymétrique — épeler un domaine rare
# est disgracieux, effacer un mot d'une phrase la falsifie.
_TLD = ("com|org|net|edu|gov|int|mil|io|ai|app|dev|cloud|info|biz|me|tv|xyz|"
        "fr|be|ch|ca|lu|uk|de|es|it|nl|pt|pl|se|no|dk|fi|eu|us|co")
_LIEN_NU = re.compile(
    r"\b(?:"
    r"www\.[\w-]+(?:\.[\w-]+)*(?:/\S*)?"
    r"|[\w-]+(?:\.[\w-]+)*\.(?:" + _TLD + r")(?:/\S*)?"
    r")(?![\w-])", re.I)
_ACCENTS = re.compile(r"[*#_]{1,3}")
_BACKTICKS = re.compile(r"`+")
_ESPACES = re.compile(r"\s{2,}")
_BLOC_CODE = re.compile(r"```.*?```", re.S)

# ============================================================================
# LE BRUIT D'INTERFACE — repris de l'archive, et complété par ce qu'on a vu
# ============================================================================
# Une console de discussion ne rend pas que des phrases : elle rend aussi ses
# propres étiquettes. Relevé à l'écran, ce qui partait en synthèse :
#
#     Copilot said:                ← une étiquette de LECTEUR D'ÉCRAN
#     En cours de traitement...    ← une bulle d'attente, qui s'efface ensuite
#     Bonsoir Gauthier !           ← la seule vraie phrase de tout ce bloc
#
# L'archive avait déjà ce filtre (`_UI_NOISE`), et sa distinction est ce qui
# compte le plus ici :
#
# • UNE FAMILLE SE CHERCHE EN SOUS-CHAÎNE — les avertissements, qui sont des
#   phrases entières qu'aucun humain ne prononce par hasard ;
# • L'AUTRE SE CHERCHE EN PHRASE COMPLÈTE — les étiquettes courtes. « message
#   Copilot » cherché en sous-chaîne faisait taire « Je t'ai envoyé le message
#   Copilot hier », une phrase légitime supprimée sans laisser de trace.
#
# On ne tait donc une étiquette que si elle est TOUTE la phrase — ce qu'une
# étiquette captée seule est toujours, et ce qu'une phrase de l'assistant
# n'est jamais.
_BRUIT_CONTENU = (
    "il est possible que le contenu généré",
    "ai-generated content may be incorrect",
    "le contenu généré par l'ia",
    "le contenu généré par l’ia",
)

_BRUIT_ENTIER = (
    # Les étiquettes de lecteur d'écran. Elles annoncent QUI parle — ce que la
    # fenêtre affiche déjà, et ce que la synthèse n'a aucune raison de dire.
    "copilot said", "copilot a dit", "you said", "vous avez dit",
    # Les bulles d'ATTENTE. Elles s'effacent quand la réponse arrive : les
    # prononcer, c'est dire à voix haute un sablier.
    "en cours de traitement", "j'examine cela", "j’examine cela",
    "jeter un coup d'œil", "jeter un coup d’œil",
    "working on it", "thinking", "searching",
    # Le champ de saisie, capté quand aucune réponse n'est encore là.
    "message copilot", "message à copilot", "envoyer un message à copilot",
    "ask copilot anything",
)


def frontiere(texte: str) -> Optional[int]:
    """L'indice de la fin de phrase, ou None.

    LA RÈGLE EST CELLE DE L'ESPACE, et elle vaut pour TOUTE ponctuation, pas
    seulement pour le point : une ponctuation qui a un blanc d'un côté ou de
    l'autre termine la phrase ; coincée ENTRE deux caractères de mot, c'est un
    séparateur interne et l'on passe.

        « config.py »   « 3.5 »   « 10:30 »   « rendez-vous »
                ↑ aucun blanc : on ne coupe pas

        « Compris : j'ouvre »     « Fini. Ensuite »     « Bien ; puis »
                  ↑ un blanc suit : on coupe

    Elle ne se limitait qu'au point et au deux-points, ce qui était arbitraire
    — un « ! » ou un « ? » entre deux caractères de mot est tout autant un
    séparateur interne, et rien ne justifiait de traiter les uns autrement que
    les autres.

    Le retour à la ligne échappe seul à l'examen : il coupe toujours. On n'en
    écrit pas au milieu d'un mot, et c'est par lui que l'orchestrateur recolle
    les phrases déjà séparées par le connecteur.
    """
    for i, ch in enumerate(texte):
        if ch not in FINS_DE_PHRASE:
            continue
        if ch != "\n":
            avant = texte[i - 1] if i else " "
            apres = texte[i + 1] if i + 1 < len(texte) else " "
            if avant.isalnum() and apres.isalnum():
                continue
        return i
    return None


def bruit_interface(phrase: str) -> bool:
    """Cette phrase est-elle une étiquette de la console, et non de la parole ?

    Voir `_BRUIT_ENTIER` : une étiquette ne se tait que si elle est TOUTE la
    phrase. Chercher « message Copilot » en sous-chaîne faisait disparaître
    « Je t'ai envoyé le message Copilot hier » — une phrase légitime, supprimée
    sans que rien ne le dise. Le remède serait alors pire que le mal.
    """
    bas = phrase.lower()
    if any(m in bas for m in _BRUIT_CONTENU):
        return True
    return bas.strip(" \t\n.:!?…«»\"'-–—") in _BRUIT_ENTIER


def reste_a_dire(dit: str, texte: str,
                 marques: Sequence[tuple[str, str]] = ()) -> tuple[str, str]:
    """(ce qui est réputé dit, ce qu'il reste à dire) sur un texte qui BOUGE.

    **Repris de l'archive, et il a fallu une séance perdue pour y revenir.**

    Un connecteur qui lit une réponse au fil de l'eau la RELIT entière à chaque
    sondage, et n'en prononce que la part neuve. Compter cette part avec un
    index absolu — `texte[len(dit):]` — suppose que le texte ne fait que
    s'allonger. Or les modèles RÉVISENT leur réponse pendant qu'ils
    l'écrivent : une reformulation plus haut, une phrase raccourcie, et le
    même index ne désigne plus le même endroit.

    Ce que ça donne à l'oreille, mesuré : on entend « Bonjour tout le monde. »
    puis « t vas-tu ? » — un mot tranché en deux, dont on ne comprend rien.

    Le cas NORMAL — le texte s'allonge — passe par la première branche et ne
    coûte qu'une comparaison de préfixe. En cas de révision, on recule jusqu'à
    la dernière FRONTIÈRE DE PHRASE encore commune : les phrases d'avant
    restent acquises, celle qui a changé sera redite dans sa version révisée.
    Redire une phrase s'entend et se comprend ; un mot coupé au milieu, non.

    **ET LE RECUL NE TOMBE JAMAIS DANS UNE ZONE DE PROTOCOLE.** C'est la
    correction que ce paragraphe a coûtée, et c'est le même défaut qu'ailleurs
    dans ce fichier, à un autre endroit.

    `FINS_DE_PHRASE` contient « . : ; \\n » — et une trame JSON en est pleine :
    `"jsonrpc": "2.0"`. Le point de recul tombait donc au milieu d'un
    `<<<TOOLCALL … TOOLCALL>>>`, et le morceau rendu commençait APRÈS, **sans
    sa marque d'ouverture**. Plus rien ne le masquait — `sans_zones` cherche un
    début qui n'est plus là — et l'on entendait la queue de la trame :

        ""}}}TOOLCALL>>>

    On cherche donc la frontière sur le MASQUE, où les zones sont des espaces :
    aucune fin de phrase ne peut s'y trouver. Sans frontière hors zone, `coupe`
    vaut zéro et l'on renvoie le texte entier — la zone y est alors complète,
    donc correctement masquée. Redire est toujours réparable ; prononcer du
    protocole, non.
    """
    if texte.startswith(dit):
        return dit, texte[len(dit):]
    commun = 0
    for a, b in zip(dit, texte):
        if a != b:
            break
        commun += 1
    ou_chercher = _masquer(texte, marques) if marques else texte
    coupe = 0
    for i in range(commun - 1, -1, -1):
        if ou_chercher[i] in FINS_DE_PHRASE:
            coupe = i + 1
            break
    return texte[:coupe], texte[coupe:]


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
        # LA QUEUE D'UNE TRAME DONT ON A PERDU LE DÉBUT — voir `_masquer`, qui
        # applique la même règle : une fermeture qui ne suit aucune ouverture
        # ne peut être que du protocole amputé. En texte ordinaire, personne
        # n'écrit « TOOLCALL>>> ».
        if fin:
            premiere_fin = texte.find(fin)
            tete = texte.find(debut)
            if premiere_fin >= 0 and (tete < 0 or tete > premiere_fin):
                texte = " " + texte[premiere_fin + len(fin):]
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
        # UNE ZONE SANS TÊTE EST UNE ZONE QUAND MÊME.
        #
        # Un morceau peut arriver amputé de sa marque d'ouverture : c'est ce
        # que produisait `reste_a_dire` quand son recul tombait dans une trame,
        # et rien ne garantit qu'un autre chemin ne le refera pas. On voit
        # alors une FERMETURE qui ne suit aucune ouverture — un cas qui n'a
        # aucun sens en texte ordinaire, et qui ne peut être que la queue d'une
        # trame dont on a perdu le début.
        #
        # On blanchit donc du début jusqu'à cette fermeture. C'est le dernier
        # endroit avant la parole : une fois prononcé, on ne rattrape pas.
        if fin:
            premiere_fin = texte.find(fin)
            if premiere_fin >= 0:
                tete = texte.find(debut)
                if tete < 0 or tete > premiere_fin:
                    blanchir(0, premiere_fin + len(fin))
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


def equilibrer(morceaux: Iterable[str], part: float = 0.34) -> Iterator[str]:
    """Fusionne un morceau trop court DEVANT ce qui le suit.

    LE DÉCOUPAGE PAR PHRASE NE SUFFIT PAS, il déplace le silence. `Pipeline`
    lit un morceau pendant qu'il synthétise le suivant : le silence apparaît
    quand la LECTURE de l'un est plus courte que la SYNTHÈSE de l'autre.

        « Compris : »                                    ← lu en une seconde
        « J'utiliserai uniquement les actions du … »     ← trois à synthétiser

    On lit le premier, puis on attend. Le morceau court n'est pas court « dans
    l'absolu » — il l'est PAR RAPPORT à ce qu'il doit couvrir, et c'est le seul
    énoncé qui ait un sens : quatre-vingts caractères suffisent devant cent, et
    manquent devant mille.

    D'où le rapport, et lui seul : un morceau part quand il pèse au moins
    `part` de son suivant ; sinon il l'absorbe, et le tout est réexaminé contre
    le morceau d'après. Le rapport se garde tout seul des monstres — plus la
    fusion grossit, moins la condition peut être fausse — ce qui évite un
    second réglage pour la borner.

    L'arbitrage se paie : fusionner retarde le premier mot du temps qu'il faut
    pour synthétiser le morceau ajouté. On ne le fait donc que devant une
    DISPROPORTION, pas dès qu'un morceau est un peu plus court que l'autre.

    `part <= 0` rend le découpage brut, une phrase par morceau.

    **PARESSEUX, ET IL LE FAUT** : la synthèse consomme ce flux pendant que le
    connecteur écrit encore. Un morceau ne sort donc qu'une fois le SUIVANT
    connu — c'est le prix de la règle, qui ne compare rien dans l'absolu. Seul
    le tout premier s'en ressent ; passé là, on a toujours une phrase d'avance.

    **UN MORCEAU VIDE EST UNE FRONTIÈRE**, et c'est ce qui manquait. « Une
    fois le suivant connu » suppose qu'un suivant vient ; or quand le modèle
    demande une action, sa phrase — « je regarde l'écran » — est la DERNIÈRE
    de son flux, et la suivante n'arrive qu'après l'aller-retour de l'outil,
    autorisation comprise : dix à soixante secondes. Constaté en séance, sur
    Copilot comme sur le SDK Claude : la phrase s'affiche (elle a été tirée du
    flux), et ne se dit qu'une fois l'action faite. Elle était retenue ici, à
    attendre un suivant pour se comparer. La bouche émet donc une frontière
    quand le flux marque une pause, et ce qui est retenu part tel quel — sans
    fusion, puisqu'il n'y a rien avec quoi fusionner. Une frontière ne se
    prononce pas ; elle n'a pas de texte.
    """
    courant: Optional[str] = None
    for m in morceaux:
        if not m or not m.strip():
            if courant is not None:
                yield courant
                courant = None
            continue
        if courant is None:
            courant = m
        elif part <= 0 or len(courant) >= part * len(m):
            yield courant
            courant = m
        else:
            courant = f"{courant} {m}"
    if courant is not None:
        yield courant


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
            # ET LE BRUIT DE LA CONSOLE NE PASSE PAS. C'est ici qu'il faut le
            # retenir : une fois prononcé, on ne rattrape pas une phrase dite.
            if phrase and not bruit_interface(phrase):
                yield phrase
        if rendu:
            self._tampon = self._tampon[rendu:]

    def reste(self) -> str:
        """Ce qui n'a pas atteint de frontière. Vide le tampon."""
        r = dicible(self._tampon, self.marques).strip()
        self._tampon = ""
        return "" if bruit_interface(r) else r


__all__ = ["FINS_DE_PHRASE", "frontiere", "bruit_interface", "equilibrer",
           "reste_a_dire",
           "sans_blocs_code", "sans_zones", "pour_la_voix", "dicible",
           "phrases", "Debit"]
