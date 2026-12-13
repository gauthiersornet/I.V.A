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
"""Lire le CODE d'un fichier, sans sa prose. Un outil de bancs.

Le piège s'est refermé quatre fois, toujours de la même façon : un critère
écrit à la grep — « ce fichier ne parle pas de X » — trouve le mot qu'il
interdit dans MA PROPRE PROSE, celle qui explique justement pourquoi X n'est
pas là. Le critère rougit alors sur son explication, et l'on croit à une
régression.

On juge donc ce que le programme FAIT — ses noms et ses littéraux — jamais ce
qu'il raconte. Et l'on garde une frontière de mot : « cran » se cache dans
« écran », et sans elle un critère refuserait `capturer_ecran`, c'est-à-dire
exactement ce qu'on veut.
"""

import ast
import re
from pathlib import Path


def _docstrings(arbre) -> set:
    """Les identités des littéraux qui sont des DOCSTRINGS, à écarter."""
    # Les docstrings se reconnaissent à leur PLACE — première instruction d'un
    # module, d'une classe ou d'une fonction — et non par comparaison de
    # contenu : `ast.get_docstring()` rend une version NETTOYÉE qui ne vaut
    # plus le littéral d'origine, et la docstring de module passait alors au
    # travers.
    docs = set()
    for n in ast.walk(arbre):
        corps = getattr(n, "body", None)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef,
                          ast.AsyncFunctionDef)) and corps \
                and isinstance(corps[0], ast.Expr) \
                and isinstance(corps[0].value, ast.Constant) \
                and isinstance(corps[0].value.value, str):
            docs.add(id(corps[0].value))
    return docs


def chaines_du_code(chemin) -> list[str]:
    """Les seules CHAÎNES littérales du fichier, docstrings exclues.

    Plus étroit que `code_seul()`, et c'est le but. Une clé de configuration
    est toujours nommée par une chaîne — `cfg.lire("core.cran")`, `_coche(cfg,
    "diarize", True)` — jamais par un identifiant. Chercher le mot parmi les
    NOMS du programme fait passer pour lu un réglage qui ne l'est pas : le
    réglage `resume` (reprendre la conversation) semblait branché parce que
    deux fonctions sans rapport s'appellent `resume`.
    """
    arbre = ast.parse(Path(chemin).read_text(encoding="utf-8"))
    docs = _docstrings(arbre)
    return [n.value for n in ast.walk(arbre)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docs]


def code_seul(chemin) -> str:
    """Les noms et littéraux du fichier, hors commentaires et docstrings."""
    arbre = ast.parse(Path(chemin).read_text(encoding="utf-8"))
    docs = _docstrings(arbre)
    bouts = []
    for n in ast.walk(arbre):
        if isinstance(n, ast.Name):
            bouts.append(n.id)
        elif isinstance(n, ast.Attribute):
            bouts.append(n.attr)
        elif isinstance(n, ast.keyword) and n.arg:
            bouts.append(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                            ast.ClassDef)):
            bouts.append(n.name)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) \
                and id(n) not in docs:
            bouts.append(n.value)
    return " ".join(bouts)


def absent(chemin, mot: str) -> bool:
    """Le mot est-il absent du CODE ? Frontière de mot comprise."""
    return not re.search(r"\b" + re.escape(mot), code_seul(chemin),
                         re.IGNORECASE)


__all__ = ["code_seul", "chaines_du_code", "absent"]
