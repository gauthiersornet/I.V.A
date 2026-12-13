#!/usr/bin/env python3
# ============================================================================
# I.V.A. — Intelligence Vocale Agentique
# Copyright (c) 2026 Gauthier Sornet
#
# Distribué sous Business Source License 1.1 — voir le fichier LICENSE.
# ============================================================================
"""Étape 31 — les mods tournent AUSSI dans le paquet.

Constaté le 2026-09-29, paquet déposé sur un autre poste : « impossible
d'ouvrir Copilot, pas de playwright et non trouvé dans AIConnector ».
Playwright était là. Deux défauts, de la même famille :

  ① le connecteur Copilot importait sa console par `from AIConnector.copilot…`.
     Le paquet ne porte PAS `AIConnector` — les mods se déposent à côté de
     l'exécutable, et le registre les charge par leur dossier. Depuis le
     dépôt, la racine est dans `sys.path` et l'import passait ;
  ② `MCP/courriel` importe `imaplib` et `poplib`, que rien dans `core/` ne
     touche. PyInstaller n'embarque de la bibliothèque standard que ce que
     l'analyse a vu — et les mods ne sont pas analysés.

Aucun des deux ne pouvait se voir depuis le dépôt. Ce banc se met donc DANS
LES CONDITIONS DU PAQUET : `AIConnector` et `MCP` y sont rendus
inimportables par leur nom, comme ils le sont là-bas.

    python tests/etape31_mods_dans_le_paquet.py
"""

import ast
import importlib
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf                                    # noqa: E402
from core.registre import ENTREES, Registre                      # noqa: E402

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


RACINE = Path(__file__).resolve().parent.parent
ESPACES = ("AIConnector", "MCP")
logging.disable(logging.CRITICAL)


def fichiers_des_mods():
    for espace in ESPACES:
        for f in sorted((RACINE / espace).rglob("*.py")):
            if "__pycache__" not in f.parts:
                yield f


def imports_absolus(fichier):
    """(ligne, module) de chaque import absolu — par l'arbre, sans exécuter."""
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    for n in ast.walk(arbre):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield n.lineno, a.name
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            yield n.lineno, n.module


# ============================================================================
print("— A. Un mod ne connaît pas le nom du dossier où on l'a déposé —")
# ============================================================================
_fichiers = list(fichiers_des_mods())
cas("il y a des mods à examiner — sans quoi tout ce qui suit est vide",
    len(_fichiers) >= 8, detail=str(len(_fichiers)))
_par_nom = [(str(f.relative_to(RACINE)), ligne, module)
            for f in _fichiers for ligne, module in imports_absolus(f)
            if module.split(".")[0] in ESPACES]
egal("AUCUN mod n'importe `AIConnector.…` ni `MCP.…` par son nom — le "
     "paquet ne les porte pas, et l'import ne rate QUE là-bas", _par_nom, [])

# ============================================================================
print("\n— B. Dans les conditions du paquet, chaque mod charge TOUT son "
      "code —")
# ============================================================================


class _CommeLePaquet:
    """`AIConnector` et `MCP` ne s'importent pas par leur nom. Le registre,
    lui, charge par le dossier et ne passe pas par ici."""

    def find_spec(self, nom, chemin=None, cible=None):
        if nom.split(".")[0] in ESPACES:
            raise ModuleNotFoundError(f"No module named {nom!r}", name=nom)
        return None


for _nom in [n for n in sys.modules if n.split(".")[0] in ESPACES]:
    del sys.modules[_nom]
_garde = _CommeLePaquet()
sys.meta_path.insert(0, _garde)
try:
    try:
        importlib.import_module("AIConnector.copilot.console")
        _bloque = False
    except ModuleNotFoundError:
        _bloque = True
    cas("le banc est bien dans les conditions du paquet : `AIConnector` ne "
        "s'importe pas par son nom", _bloque)

    _cfg = cf.Config(racine=RACINE)
    _reg = Registre({"mcp": RACINE / "MCP", "ai": RACINE / "AIConnector"},
                    _cfg)
    _reg.decouvrir()
    _charges = 0
    for _cle, _e in sorted(_reg.entrees.items()):
        _m = getattr(_e, "manifeste", None)
        if _m is None:
            continue
        _absentes = _reg._dependances_absentes(_m)
        if _absentes:
            print(f"      ({_cle} : grisé, dépendance absente "
                  f"{', '.join(_absentes)} — ce n'est pas le paquet)")
            continue
        _dit = ""
        try:
            _classe = _reg._classe(_m)
            _dossier = Path(_m.racine)
            _autres = ([f.stem for f in sorted(_dossier.glob("*.py"))
                        if f.name not in ENTREES]
                       if _dossier.is_dir() else [])
            for _a in _autres:
                importlib.import_module(f"_mod_{_m.espace}_{_m.id}.{_a}")
            _bon = _classe is not None
            _charges += _bon
        except Exception as e:                                # noqa: BLE001
            _bon, _dit = False, f"{type(e).__name__} : {e}"
        cas(f"{_cle} charge sa classe et ses autres fichiers"
            + (f" ({', '.join(_autres)})" if _bon and _autres else ""),
            _bon, detail=_dit)
    cas("… et il y en avait à charger", _charges >= 5, detail=str(_charges))

    _copilot = sys.modules.get("_mod_ai_copilot")
    cas("le connecteur Copilot est chargé", _copilot is not None)
    try:
        _console = _copilot._ouvrir_console(
            profil=Path(tempfile.mkdtemp()) / "profil", compte="",
            visible=False)
        _dit = type(_console).__name__
    except Exception as e:                                    # noqa: BLE001
        _console, _dit = None, f"{type(e).__name__} : {e}"
    cas("① il FABRIQUE sa console — c'est le geste qui tombait, sur « No "
        "module named 'AIConnector' »", _console is not None, detail=_dit)
    cas("… sans avoir rien ouvert : fabriquer n'est pas lancer Edge",
        _console is not None and getattr(_console, "page", 1) is None)
finally:
    sys.meta_path.remove(_garde)

# ============================================================================
print("\n— C. Le message NOMME ce qui manque —")
# ============================================================================
# « playwright n'est pas installé » s'affichait pour TOUT import raté, y
# compris celui de la console du connecteur. On a cherché Playwright sur un
# poste où il était là.
_src = (RACINE / "AIConnector" / "copilot" / "mod.py").read_text(
    encoding="utf-8")
_demarrer = next(n for n in ast.walk(ast.parse(_src))
                 if isinstance(n, ast.FunctionDef) and n.name == "demarrer")
_corps = ast.unparse(_demarrer)
cas("le connecteur lit le NOM du module manquant avant d'accuser",
    "getattr(e, 'name'" in _corps, detail=_corps[:160])
cas("… il n'accuse playwright que si c'est lui",
    "== 'playwright'" in _corps)
# SUR L'ARBRE, PAS SUR LA SOURCE. Ce critère cherchait la phrase dans le
# fichier : elle y est écrite sur deux lignes, recollée par l'interpréteur mais
# introuvable telle quelle. Il rougissait donc pour un retour à la ligne, alors
# que le message, lui, était juste — précisément le défaut que le projet
# reproche à qui éprouve du texte au lieu d'éprouver du code.
cas("… et dit autre chose sinon : un défaut du connecteur n'est pas une "
    "dépendance à installer", "pas une dépendance à installer" in _corps,
    detail=_corps[:160])

# ============================================================================
print("\n— D. La recette embarque la bibliothèque standard des mods —")
# ============================================================================
_spec = (RACINE / "IVA.spec").read_text(encoding="utf-8")
_fonction = next((n for n in ast.walk(ast.parse(_spec))
                  if isinstance(n, ast.FunctionDef)
                  and n.name == "_standard_des_mods"), None)
cas("la recette relève ce que les mods importent", _fonction is not None)
_espace = {}
exec(compile(ast.Module([_fonction], []), "IVA.spec", "exec"), _espace)
_releve = _espace["_standard_des_mods"](str(RACINE))
cas("② `imaplib` et `poplib` y sont — `MCP/courriel` ne se chargeait dans "
    "aucun paquet", "imaplib" in _releve and "poplib" in _releve,
    detail=str(_releve))
cas("… rien que de la bibliothèque standard : un paquet tiers se déclare, "
    "ses données ne se devinent pas d'un nom",
    all(n.split(".")[0] in sys.stdlib_module_names for n in _releve),
    detail=str([n for n in _releve
                if n.split(".")[0] not in sys.stdlib_module_names]))
cas("… et ce relevé part bien dans le paquet",
    "hiddenimports=caches + STANDARD_DES_MODS" in _spec)
_attendus = sorted({m for f in _fichiers for _, m in imports_absolus(f)
                    if m.split(".")[0] in sys.stdlib_module_names})
egal("le relevé de la recette est celui du dépôt, module pour module",
     _releve, _attendus)

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 31 : tout est vert.")
