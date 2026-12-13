#!/usr/bin/env python3
"""
La grammaire PAR APPEL — intersection des cinq facteurs et poignées (§ J.1, H).

Étage 2 de `docs/plan_dev_etages.md`. La sortie du micro-LLM ne peut pas sortir
du cadre parce que le cadre est une GRAMMAIRE, construite juste avant l'appel à
partir de ce que l'algorithme sait déjà. Deux garanties qu'aucune consigne en
langue naturelle ne donne :

  • le nom de l'outil est une alternance FERMÉE sur les seuls outils permis ;
  • chaque argument est une poignée ÉNUMÉRÉE — un chemin halluciné, un champ
    inexistant, une valeur hors options sont *inexprimables au sampler*.

La grammaire d'un appel est l'intersection de cinq facteurs (§ J.1), tous connus
avant l'appel :

    catalogue (socle)
      ∩ outils de la règle / de l'état (attendu)
      ∩ outils du mode courant
      ∩ capacités du backend (§ F.5)
      ∩ autorisations UI (interrupteurs)
      ∩ condition de cerveau de la règle (§ O.1)

Puis on filtre par DISPONIBILITÉ des poignées : un outil dont un argument
obligatoire n'a aucune valeur énumérable à cet instant est retiré — il serait
inexprimable, autant ne pas le proposer. Si plus rien n'est exprimable, la
règle est INERTE (exception), jamais une grammaire vide qui planterait le
sampler.

Ce module fournit aussi `accepte(grammaire, texte)` : un reconnaisseur GBNF en
pur Python, sans modèle ni bibliothèque d'inférence. C'est l'oracle des tests
négatifs (§ étage 2, acceptation) : on PROUVE qu'une sortie interdite ne parse
pas contre la grammaire générée, au lieu de l'espérer.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Set

from micro_outils import OUTILS

# Bornes des seuls champs libres. `pourquoi` va au journal (audit, § H.1),
# `libre` à la voix (exception ask/explain). Bornés tous les deux : un champ non
# borné dans une grammaire est un piège dès que le modèle est petit.
# `pourquoi` court (48) : sur CPU, CHAQUE jeton de justification coûte ~150 ms —
# l'audit ne vaut pas de doubler la latence d'une décision. Il peut même être
# retiré (grammaire_pour(pourquoi=False)) sur les chemins sensibles à la latence.
POURQUOI_MAX = 48

# Espacement autorisé entre les éléments JSON.
#
# MESURÉ, et le verdict a surpris : le compact fait gagner ~20 % de latence
# (sept jetons d'indentation sur dix-neuf, à ~16 ms pièce) mais coûte UN CAS au
# banc (8/13 → 7/13). Sur un arbitrage à 8/13, échanger un cas contre 8 % de
# vitesse est un mauvais change — on reste donc au permissif.
# Le compact redeviendra intéressant si la justesse monte : à 15/17, la même
# perte se discuterait. C'est une constante, pas une conviction.
WS_COMPACT = 'ws ::= ""'
WS_LIBRE = 'ws ::= [ \\t\\n]{0,4}'
WS = WS_LIBRE
LIBRE_MAX = 240

# La classe des caractères d'une chaîne JSON (héritée de la discipline v1).
_CAR = (r'[^"\\\x7F\x00-\x1F] | "\\" (["\\bfnrt/] | "u" '
        r'[0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])')

# Source de poignée → attribut du contexte qui l'énumère.
_SOURCE_ATTR = {"piece": "pieces", "fichier": "fichiers",
                "sujet": "sujets", "evenement": "evenements",
                "element": "elements", "bloc": "blocs"}


class GrammaireInexprimable(Exception):
    """Aucun outil n'est exprimable : la règle est inerte, pas plantée."""


@dataclass
class Contexte:
    """Tout ce que `grammaire_pour` doit connaître — les cinq facteurs et les
    poignées disponibles à l'instant de l'appel. Rien n'est deviné : ce qui
    n'est pas fourni vaut « tout permis » (mode, capacités, UI) ou « rien à
    énumérer » (poignées).
    """
    # --- facteur 2 : ce que la règle / l'état attend (obligatoire) ---
    attendu: Sequence[str]
    # --- facteur 3 : sous-catalogue du mode ; None = nominal (tout) ---
    mode_outils: Optional[Sequence[str]] = None
    # --- facteur 4 : capacités du backend principal ; None = toutes ---
    capacites_backend: Optional[Sequence[str]] = None
    # --- facteur 5 : interrupteurs UI ; nom absent = actif ---
    outils_ui: Mapping[str, dict] = field(default_factory=dict)
    # --- facteur 6 : cerveau actif vs cerveaux exigés par la règle ---
    cerveau_actif: str = ""
    cerveaux_regle: Sequence[str] = ()
    # --- poignées énumérables (§ H.2) ---
    pieces: Sequence[str] = ()
    fichiers: Sequence[str] = ()
    champs: Sequence[dict] = ()          # [{"id": str, "options": [str, ...]}]
    sujets: Sequence[str] = ()
    evenements: Sequence[str] = ()
    elements: Sequence[str] = ()         # éléments interactifs de la page (§ P)
    blocs: Sequence[str] = ()            # blocs de code extraits de la réponse

    def source(self, nom: str) -> Sequence[str]:
        return getattr(self, _SOURCE_ATTR[nom], ())


# ----------------------------------------------------------------------------
# Facteur 1..6 : quels outils sont permis
# ----------------------------------------------------------------------------
def _champs_utilisables(ctx: Contexte) -> List[dict]:
    """Champs qui portent au moins une option — les seuls que « set » peut viser."""
    return [c for c in ctx.champs if c.get("options")]


def _poignees_suffisantes(nom: str, ctx: Contexte) -> bool:
    """L'outil a-t-il de quoi remplir ses arguments OBLIGATOIRES ?

    Un argument poignée obligatoire sans aucune valeur énumérable rend l'outil
    inexprimable. « set » exige au moins un champ porteur d'options. Les
    facultatifs vides, eux, se contentent d'être omis — l'outil reste.
    """
    spec = OUTILS[nom]
    if spec.get("couple") == "champ_valeur":
        return bool(_champs_utilisables(ctx))
    for arg, sig in spec.get("args", {}).items():
        if sig.get("type") == "poignee" and sig.get("requis"):
            if not ctx.source(sig["source"]):
                return False
    return True


def outils_permis(ctx: Contexte) -> List[str]:
    """L'intersection des cinq facteurs, puis le filtre de disponibilité.

    Renvoie les noms dans l'ordre du catalogue (déterminisme des tests). La
    condition de cerveau (facteur 6) coupe TOUT si le cerveau actif n'est pas
    dans la liste exigée par la règle — la règle ne s'applique pas à ce backend.
    """
    # Facteur 6, en tête : une règle hors-cerveau ne propose rien.
    if ctx.cerveaux_regle and ctx.cerveau_actif and \
            ctx.cerveau_actif not in ctx.cerveaux_regle:
        return []

    socle = set(OUTILS)                                   # facteur 1
    attendu = socle & set(ctx.attendu)                    # facteur 2
    permis = attendu if ctx.mode_outils is None else \
        attendu & set(ctx.mode_outils)                    # facteur 3

    caps = None if ctx.capacites_backend is None else set(ctx.capacites_backend)
    retenus = []
    for nom in OUTILS:                                    # ordre catalogue
        if nom not in permis:
            continue
        exige = set(OUTILS[nom].get("exige", ()))         # facteur 4
        if caps is not None and not exige <= caps:
            continue
        actif = ctx.outils_ui.get(nom, {}).get("actif", True)   # facteur 5
        if not actif:
            continue
        if not _poignees_suffisantes(nom, ctx):           # disponibilité poignées
            continue
        retenus.append(nom)
    return retenus


# ----------------------------------------------------------------------------
# Émission GBNF
# ----------------------------------------------------------------------------
def _lit(raw: str) -> str:
    """Littéral GBNF qui matche EXACTEMENT `raw` (échappe " et \\)."""
    esc = raw.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{esc}"'


def _kq(cle: str) -> str:
    """Le littéral d'une clé JSON, guillemets compris : matche `"cle"`."""
    return _lit(json.dumps(cle, ensure_ascii=False))


def _vlit(val: str) -> str:
    """Le littéral d'une valeur chaîne JSON : matche `"val"`."""
    return _lit(json.dumps(val, ensure_ascii=False))


def _alt(valeurs: Sequence[str]) -> str:
    return "(" + " | ".join(_vlit(v) for v in valeurs) + ")"


def _regle_gbnf(nom: str) -> str:
    """Nom d'outil → identifiant de règle GBNF (lettres, chiffres, tirets)."""
    return "appel-" + re.sub(r"[^a-zA-Z0-9-]+", "-", nom)


def _valeur_arg(sig: dict, ctx: Contexte) -> Optional[str]:
    """GBNF de la valeur d'un argument, ou None si rien n'est énumérable."""
    t = sig["type"]
    if t == "enum":
        return _alt(sig["valeurs"])
    if t == "libre":
        # La borne est PAR ARGUMENT : une question dictée à voix haute n'a pas
        # la même longueur utile qu'une explication. Émettre une règle unique
        # rendait le champ `borne` du catalogue décoratif — et un petit modèle
        # en décodage glouton remplit tout ce qu'on lui laisse.
        return f"libre-{int(sig.get('borne', LIBRE_MAX))}"
    if t == "poignee":
        valeurs = ctx.source(sig["source"])
        return _alt(valeurs) if valeurs else None
    raise ValueError(f"type d'argument inconnu : {t}")


def _champ(cle: str, valeur_gbnf: str) -> str:
    return f'{_kq(cle)} ws ":" ws {valeur_gbnf}'


def _corps_arguments(nom: str, ctx: Contexte) -> str:
    """Le contenu de l'objet `arguments` (entre accolades, ws compris).

    Trois formes : couplé (set), champs classiques, ou vide. Les facultatifs
    s'emboîtent — « (a (, b)?)? » — pour ne jamais produire une virgule en tête
    d'objet.
    """
    spec = OUTILS[nom]
    if spec.get("couple") == "champ_valeur":
        pairs = []
        for c in _champs_utilisables(ctx):
            pair = (f'{_champ("champ", _vlit(c["id"]))} ws "," ws '
                    f'{_champ("valeur", _alt(c["options"]))}')
            pairs.append(f"( {pair} )")
        return " ( " + " | ".join(pairs) + " ) "

    obligatoires, optionnels = [], []
    for arg, sig in spec.get("args", {}).items():
        val = _valeur_arg(sig, ctx)
        if val is None:
            # poignée facultative sans valeur : on omet le champ. Un obligatoire
            # sans valeur n'arrive pas ici (l'outil a déjà été retiré).
            continue
        (obligatoires if sig.get("requis") else optionnels).append(
            _champ(arg, val))

    queue = ""
    for champ in reversed(optionnels):
        queue = f' ( ws "," ws {champ}{queue} )?'
    if optionnels and not obligatoires:
        queue = ""
        for champ in reversed(optionnels[1:]):
            queue = f' ( ws "," ws {champ}{queue} )?'
        queue = f' ( {optionnels[0]}{queue} )?'

    corps = ' ws "," ws '.join(obligatoires)
    if corps:
        return f" {corps}{queue} "
    return f"{queue} " if queue else " "


def grammaire_pour(ctx: Contexte, pourquoi: bool = False) -> str:
    """La grammaire GBNF de cet appel. Lève GrammaireInexprimable si rien ne l'est.

    Racine : { appel (, "pourquoi": <borné>)? }. Le champ « pourquoi » est de
    l'audit (§ H.1) — texte du modèle, journalisé, jamais vocalisé. Il coûte des
    jetons à CHAQUE appel (~150 ms/jeton sur CPU), et sa justification est de
    toute façon reconstructible par REJEU du journal (mêmes entrants → même
    décision à T=0). Il est donc **éteint par défaut, activable** au besoin
    (`pourquoi=True`) — pas généré sur le chemin critique.
    """
    noms = outils_permis(ctx)
    if not noms:
        raise GrammaireInexprimable(
            "aucun outil exprimable pour ce contexte "
            f"(attendu={list(ctx.attendu)}).")

    alternatives, sous_regles = [], []
    bornes_libres = set()
    for nom in noms:
        rgl = _regle_gbnf(nom)
        alternatives.append(rgl)
        corps = _corps_arguments(nom, ctx)
        for sig in OUTILS[nom].get("args", {}).values():
            if sig.get("type") == "libre":
                bornes_libres.add(int(sig.get("borne", LIBRE_MAX)))
        sous_regles.append(
            f'{rgl} ::= {_kq("outil")} ws ":" ws {_vlit(nom)} ws "," ws '
            f'{_kq("arguments")} ws ":" ws "{{"{corps}"}}"')

    if pourquoi:
        racine = (f'root ::= "{{" ws appel ws "," ws {_kq("pourquoi")} ws ":" '
                  f'ws pourquoi ws "}}"')
    else:
        racine = 'root ::= "{" ws appel ws "}"'
    lignes = [racine, "appel ::= " + " | ".join(alternatives), *sous_regles]
    if pourquoi:
        lignes.append(f'pourquoi ::= "\\"" ( {_CAR} ){{0,{POURQUOI_MAX}}} "\\""')
    for borne in sorted(bornes_libres):
        lignes.append(f'libre-{borne} ::= "\\"" ( {_CAR} ){{0,{borne}}} "\\""')
    lignes.append(WS)

    texte = "\n".join(lignes) + "\n"
    verifier_gbnf(texte)
    return texte


def grammaire_objet(champs: Mapping[str, Sequence[str]],
                    ordre: Optional[Sequence[str]] = None) -> str:
    """Grammaire d'un objet JSON à SCHÉMA FIXE : clés imposées, valeurs contraintes.

    Le masking dans sa forme la plus directe : on donne { clé → valeurs permises }
    et la grammaire force exactement cette structure. Exemple —

        grammaire_objet({"fonc": ["a", "b", "c"], "param": ["x", "y"]})

    force  {"fonc": ("a"|"b"|"c"), "param": ("x"|"y")}. Au sampler, quand le
    modèle valorise « fonc » il n'a QUE a/b/c ; quand il passe à « param », QUE
    x/y — la contrainte suit la variable en cours de valorisation. Rien d'autre
    n'est exprimable : ni une clé en trop, ni une valeur hors de sa liste.
    """
    cles = list(ordre) if ordre else list(champs)
    corps = ' ws "," ws '.join(f'{_kq(k)} ws ":" ws {_alt(champs[k])}'
                               for k in cles)
    texte = 'root ::= "{" ws ' + corps + ' ws "}"\n' + WS + "\n"
    verifier_gbnf(texte)
    return texte


# ----------------------------------------------------------------------------
# Vérification statique de la grammaire (avant de la confier au sampler)
# ----------------------------------------------------------------------------
_NOM_REGLE = re.compile(r"^[a-zA-Z0-9-]+$")


def verifier_gbnf(texte: str) -> None:
    """Contrôle la grammaire AVANT llama.cpp : un nom invalide ou une règle non
    définie plante côté C au moment du sampling (violation d'accès, irrattrapable).
    Mieux vaut une exception ici.
    """
    definies, referencees = set(), set()
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if not ligne or "::=" not in ligne:
            continue
        gauche, droite = ligne.split("::=", 1)
        nom = gauche.strip()
        if not _NOM_REGLE.match(nom):
            raise ValueError(f"nom de règle GBNF invalide : « {nom} ».")
        definies.add(nom)
        sans = re.sub(r'"(?:\\.|[^"\\])*"', " ", droite)
        sans = re.sub(r"\[(?:\\.|[^\]\\])*\]", " ", sans)
        referencees |= set(re.findall(r"[a-zA-Z][a-zA-Z0-9-]*", sans))
    if "root" not in definies:
        raise ValueError("grammaire GBNF sans règle « root ».")
    manquantes = referencees - definies
    if manquantes:
        raise ValueError("règles GBNF référencées mais non définies : "
                         + ", ".join(sorted(manquantes)))


# ----------------------------------------------------------------------------
# Reconnaisseur GBNF pur Python — l'oracle des tests négatifs
# ----------------------------------------------------------------------------
# On ne charge AUCUN modèle : on parse la grammaire émise en un petit AST, et on
# vérifie qu'une chaîne est (ou n'est pas) dérivable depuis « root ». Le sous-
# ensemble couvert est exactement celui que `grammaire_pour` produit : littéraux,
# classes de caractères, alternance, concaténation, groupes, répétitions bornées,
# et références de règles. La correspondance avec la sémantique de llama.cpp tient
# parce que la grammaire émise n'utilise que ce sous-ensemble.


class _Parseur:
    """Recursive descent sur le membre droit d'une règle GBNF."""

    def __init__(self, texte: str):
        self.s = texte
        self.i = 0

    def _saut(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\n":
            self.i += 1

    def alternance(self):
        seqs = [self.sequence()]
        self._saut()
        while self.i < len(self.s) and self.s[self.i] == "|":
            self.i += 1
            seqs.append(self.sequence())
            self._saut()
        return seqs[0] if len(seqs) == 1 else ("alt", seqs)

    def sequence(self):
        termes = []
        while True:
            self._saut()
            if self.i >= len(self.s) or self.s[self.i] in "|)":
                break
            termes.append(self.terme())
        return termes[0] if len(termes) == 1 else ("seq", termes)

    def terme(self):
        atome = self.atome()
        self._saut_ligne()
        if self.i < len(self.s) and self.s[self.i] in "?*+":
            q = self.s[self.i]
            self.i += 1
            bornes = {"?": (0, 1), "*": (0, None), "+": (1, None)}[q]
            return ("rep", atome, bornes[0], bornes[1])
        if self.i < len(self.s) and self.s[self.i] == "{":
            return ("rep", atome, *self._repetition())
        return atome

    def _saut_ligne(self):
        # Un quantificateur colle à son atome : pas de saut de ligne avalé.
        while self.i < len(self.s) and self.s[self.i] in " \t":
            self.i += 1

    def _repetition(self):
        assert self.s[self.i] == "{"
        j = self.s.index("}", self.i)
        corps = self.s[self.i + 1:j]
        self.i = j + 1
        if "," in corps:
            a, b = corps.split(",", 1)
            return int(a), (int(b) if b.strip() else None)
        n = int(corps)
        return n, n

    def atome(self):
        self._saut()
        c = self.s[self.i]
        if c == "(":
            self.i += 1
            noeud = self.alternance()
            self._saut()
            assert self.s[self.i] == ")", f"parenthèse à {self.i}"
            self.i += 1
            return noeud
        if c == '"':
            return ("lit", self._litteral())
        if c == "[":
            return self._classe()
        m = re.match(r"[a-zA-Z][a-zA-Z0-9-]*", self.s[self.i:])
        assert m, f"atome inattendu à {self.i}: {self.s[self.i:self.i+12]!r}"
        self.i += m.end()
        return ("ref", m.group(0))

    def _litteral(self) -> str:
        assert self.s[self.i] == '"'
        self.i += 1
        out = []
        while self.s[self.i] != '"':
            ch = self.s[self.i]
            if ch == "\\":
                self.i += 1
                out.append(_desechappe(self.s[self.i]))
            else:
                out.append(ch)
            self.i += 1
        self.i += 1
        return "".join(out)

    def _classe(self):
        assert self.s[self.i] == "["
        self.i += 1
        negation = False
        if self.s[self.i] == "^":
            negation = True
            self.i += 1
        items = []
        while self.s[self.i] != "]":
            bas = self._car_classe()
            if self.s[self.i] == "-" and self.s[self.i + 1] != "]":
                self.i += 1
                haut = self._car_classe()
                items.append(("rng", bas, haut))
            else:
                items.append(("ch", bas))
        self.i += 1
        return ("cls", negation, items)

    def _car_classe(self) -> str:
        ch = self.s[self.i]
        if ch == "\\":
            self.i += 1
            nxt = self.s[self.i]
            if nxt == "x":
                hexa = self.s[self.i + 1:self.i + 3]
                self.i += 3
                return chr(int(hexa, 16))
            self.i += 1
            return _desechappe(nxt)
        self.i += 1
        return ch


def _desechappe(c: str) -> str:
    return {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}.get(c, c)


def _parser_grammaire(texte: str) -> Dict[str, tuple]:
    regles: Dict[str, tuple] = {}
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if not ligne or "::=" not in ligne:
            continue
        gauche, droite = ligne.split("::=", 1)
        regles[gauche.strip()] = _Parseur(droite).alternance()
    return regles


def _matche(noeud, s: str, pos: int, regles: dict, memo: dict) -> Set[int]:
    """Ensemble des positions de fin atteignables en dérivant `noeud` depuis `pos`."""
    cle = (id(noeud), pos)
    if cle in memo:
        return memo[cle]
    memo[cle] = set()                    # coupe la récursion gauche éventuelle
    tag = noeud[0]
    fins: Set[int] = set()
    if tag == "lit":
        if s.startswith(noeud[1], pos):
            fins = {pos + len(noeud[1])}
    elif tag == "cls":
        if pos < len(s) and _classe_ok(noeud, s[pos]):
            fins = {pos + 1}
    elif tag == "ref":
        fins = _matche(regles[noeud[1]], s, pos, regles, memo)
    elif tag == "alt":
        for enfant in noeud[1]:
            fins |= _matche(enfant, s, pos, regles, memo)
    elif tag == "seq":
        courant = {pos}
        for enfant in noeud[1]:
            suivant = set()
            for p in courant:
                suivant |= _matche(enfant, s, p, regles, memo)
            courant = suivant
            if not courant:
                break
        fins = courant
    elif tag == "rep":
        _, enfant, mn, mx = noeud
        fins = {pos} if mn == 0 else set()
        frontiere = {pos}
        compte = 0
        limite = mx if mx is not None else len(s) - pos + 1
        while frontiere and compte < limite:
            compte += 1
            suivant = set()
            for p in frontiere:
                suivant |= _matche(enfant, s, p, regles, memo)
            suivant -= {pos} if compte > 1 else set()   # anti-boucle sur ε
            if compte >= mn:
                fins |= suivant
            frontiere = suivant
    else:
        raise ValueError(f"nœud inconnu : {tag}")
    memo[cle] = fins
    return fins


def _classe_ok(noeud, ch: str) -> bool:
    _, negation, items = noeud
    dedans = False
    for it in items:
        if it[0] == "ch" and ch == it[1]:
            dedans = True
        elif it[0] == "rng" and it[1] <= ch <= it[2]:
            dedans = True
    return dedans != negation


def accepte(grammaire: str, texte: str) -> bool:
    """Vrai si `texte` est INTÉGRALEMENT dérivable depuis « root ».

    L'oracle des tests négatifs : une sortie interdite (chemin non listé, valeur
    hors options, outil coupé) doit renvoyer False — la preuve, par parsing, que
    la grammaire la rend inexprimable, et pas seulement improbable.
    """
    regles = _parser_grammaire(grammaire)
    fins = _matche(regles["root"], texte, 0, regles, {})
    return len(texte) in fins


if __name__ == "__main__":
    ctx = Contexte(attendu=["flux.transmettre", "fin"],
                   pieces=["pp_texte_courant"])
    g = grammaire_pour(ctx)
    print(g)
    bon = '{"outil":"fin","arguments":{},"pourquoi":"rien à faire"}'
    print("accepte(bon)    :", accepte(g, bon))
    mauvais = '{"outil":"supprimer","arguments":{},"pourquoi":"x"}'
    print("accepte(mauvais):", accepte(g, mauvais))
