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
"""Acceptation du COFFRE À SCELLÉ DE SESSION — étape 27.

Demandé en séance : « on ne pourrait pas calculer un mot de passe unique
master du coffre qui suive la session de l'utilisateur ? ça éviterait de
garder un master qu'il va vite oublier » — « une config qu'on place direct
dans le config.json avec mode par session ou demander ».

On ne CALCULE pas : un maître dérivé de la session se recalcule par qui
connaît la recette. On le fait GARDER par Windows (DPAPI) : le maître, tiré au
hasard, est scellé avec le secret d'ouverture de session dans un fichier à côté
du coffre, et seul du code qui tourne dans cette session, sur ce poste, le
descelle. Le banc éprouve, sans Tk :

  A. le vocabulaire et le fichier scellé ;
  B. l'aller-retour DPAPI, et tout ce qui doit ÉCHOUER — fichier abîmé, autre
     entropie, absent, vide, hors Windows ;
  C. de bout en bout avec un vrai .kdbx : créé avec un maître engendré, scellé,
     rouvert par le scellé seul ;
  D. le réglage, et son défaut « demander » ;
  E. le câblage dans la fenêtre, lu dans le code — et surtout que le maître ne
     passe JAMAIS par le fil.

    python tests/etape27_coffre_session.py
"""

import ast
import logging
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import coffre as cfr
from core import config as cf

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


MUET = logging.getLogger("banc.coffre.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent
FENETRE = RACINE / "core" / "ui" / "fenetre.py"
CONFIG = RACINE / "core" / "config.py"
SPEC = RACINE / "IVA.spec"
WINDOWS = sys.platform == "win32"


def _corps(chemin, nom, classe=None) -> str:
    """Le CODE d'une fonction, docstring exclue."""
    src = Path(chemin).read_text(encoding="utf-8")
    arbre = ast.parse(src)
    portee = arbre
    if classe:
        portee = next((n for n in ast.walk(arbre)
                       if isinstance(n, ast.ClassDef) and n.name == classe),
                      None)
        if portee is None:
            return ""
    for n in ast.walk(portee):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.name == nom:
            corps = n.body
            if corps and isinstance(corps[0], ast.Expr) \
                    and isinstance(getattr(corps[0], "value", None),
                                   ast.Constant) \
                    and isinstance(corps[0].value.value, str):
                corps = corps[1:]
            return "\n".join(ast.get_source_segment(src, s) or ""
                             for s in corps)
    return ""


# ============================================================================
print("— A. Le vocabulaire, et le fichier scellé à côté du coffre —")
# ============================================================================
egal("deux modes, et « demander » en premier", cfr.OUVERTURES,
     ("demander", "session"))
egal("le scellé porte le nom du coffre, à côté de lui",
     cfr.chemin_du_scelle(Path("x") / "coffre.kdbx").name,
     "coffre.kdbx.session")
egal("… dans le même dossier",
     cfr.chemin_du_scelle(Path("x") / "coffre.kdbx").parent, Path("x"))
cas("un maître que personne ne tape est LONG — 32 signes au moins",
    cfr.LONGUEUR_MAITRE >= 32)
_m = cfr.engendrer(cfr.LONGUEUR_MAITRE)
cas("… et il s'engendre avec les trois classes",
    len(_m) == cfr.LONGUEUR_MAITRE and any(c.isdigit() for c in _m)
    and any(c.isalpha() for c in _m) and any(c in cfr.SYMBOLES for c in _m))

# ============================================================================
print()
print("— B. Le scellé DPAPI : ce qui passe, et tout ce qui doit échouer —")
# ============================================================================
_tmp = Path(tempfile.mkdtemp(prefix="iva-coffre-"))
_fichier = _tmp / "coffre.kdbx"
_maitre = "Ma phrase maître — 42 ! été"

if not WINDOWS:
    ok, dit = cfr.sceller_maitre(_maitre, _fichier)
    cas("hors Windows, sceller REFUSE et le dit", not ok and "Windows" in dit,
        detail=dit)
    m, dit = cfr.desceller_maitre(_fichier)
    cas("… et desceller rend None avec le même motif", m is None)
    print("  — le reste de la section demande Windows (DPAPI) —")
else:
    ok, dit = cfr.sceller_maitre(_maitre, _fichier)
    cas("sceller réussit", ok, detail=dit)
    cas("… et ne rend jamais le maître", _maitre not in dit)
    _scelle = cfr.chemin_du_scelle(_fichier)
    cas("… le fichier scellé existe à côté du coffre", _scelle.is_file())
    _octets = _scelle.read_bytes()
    cas("… et le maître n'y est PAS en clair — ni en UTF-8, ni en UTF-16",
        _maitre.encode("utf-8") not in _octets
        and _maitre.encode("utf-16-le") not in _octets)
    m, motif = cfr.desceller_maitre(_fichier)
    egal("desceller rend le maître, à l'identique (accents compris)", m,
         _maitre)
    egal("… sans motif", motif, "")

    ok2, _ = cfr.sceller_maitre("un autre maître", _fichier)
    m2, _ = cfr.desceller_maitre(_fichier)
    egal("resceller ÉCRASE — un seul maître par coffre, le dernier qui a "
         "ouvert", m2, "un autre maître")

    _scelle.write_bytes(b"\x00abime" * 8)
    m3, motif3 = cfr.desceller_maitre(_fichier)
    cas("un scellé abîmé rend None, sans lever", m3 is None)
    cas("… avec un motif qui ne distingue pas « abîmé » d'« autre session »",
        "session" in motif3 and "abîmé" in motif3, detail=motif3)

    _entropie = cfr._ENTROPIE
    cfr._ENTROPIE = b"une-autre-application"
    try:
        cfr.sceller_maitre(_maitre, _fichier)
    finally:
        cfr._ENTROPIE = _entropie
    m4, _ = cfr.desceller_maitre(_fichier)
    cas("un blob DPAPI scellé SANS notre entropie ne se descelle pas — la "
        "cloison contre l'outil générique", m4 is None)

    _scelle.unlink()
    m5, motif5 = cfr.desceller_maitre(_fichier)
    cas("sans fichier : None, et « aucun scellé »",
        m5 is None and "aucun scellé" in motif5, detail=motif5)
    ok6, dit6 = cfr.sceller_maitre("", _fichier)
    cas("un maître vide ne se scelle pas", not ok6 and not _scelle.exists(),
        detail=dit6)

    # HORS WINDOWS, SIMULÉ : la plateforme se lit à l'appel, pas à l'import.
    _plateforme = sys.platform
    sys.platform = "linux"
    try:
        ok7, dit7 = cfr.sceller_maitre(_maitre, _fichier)
        cas("hors Windows, sceller REFUSE et nomme DPAPI",
            not ok7 and "Windows" in dit7, detail=dit7)
    finally:
        sys.platform = _plateforme

# ============================================================================
print()
print("— C. De bout en bout : un vrai .kdbx, créé, scellé, rouvert —")
# ============================================================================
try:
    import pykeepass  # noqa: F401
    _pykeepass = True
except Exception:
    _pykeepass = False

if not (WINDOWS and _pykeepass):
    print("  — demande Windows et pykeepass, section sans objet —")
else:
    _kdbx = _tmp / "vrai.kdbx"
    _engendre = cfr.engendrer(cfr.LONGUEUR_MAITRE)
    c1 = cfr.Coffre(_kdbx, journal=MUET)
    ok, dit = c1.creer(_engendre)
    cas("le coffre se crée avec un maître engendré", ok, detail=dit)
    ok, dit = cfr.sceller_maitre(_engendre, _kdbx)
    cas("… et le maître se scelle", ok, detail=dit)
    c1.oublier()

    c2 = cfr.Coffre(_kdbx, journal=MUET)
    m, _ = cfr.desceller_maitre(_kdbx)
    ok, dit = c2.ouvrir(m or "")
    cas("une NOUVELLE session rouvre le coffre par le scellé seul — rien à "
        "taper", ok and c2.ouvert, detail=dit)
    ok, dit = cfr.Coffre(_kdbx, journal=MUET).ouvrir("pas le bon")
    cas("… et un autre maître ne l'ouvre toujours pas", not ok)
    c2.oublier()

# ============================================================================
print()
print("— D. Le réglage : « demander » par défaut, et il se lit —")
# ============================================================================
egal("`core.coffre_ouverture` vaut « demander » par défaut",
     cf.Config().lire("core.coffre_ouverture"), "demander")
_src_config = CONFIG.read_text(encoding="utf-8")
cas("… et n'offre que les deux modes",
    re.search(r'_c\("coffre_ouverture".*?options=\["demander", "session"\]',
              _src_config, re.S) is not None)
cas("… dans le groupe Coffre de l'onglet Poste",
    re.search(r'_c\("coffre_ouverture".*?groupe="Coffre"', _src_config, re.S)
    is not None)
# `\W+` entre les mots : le texte d'aide est coupé en littéraux adjacents, et
# une coupure tombe où elle tombe — on juge le texte, pas sa mise en page.
cas("… avec une aide qui dit le prix : la session Windows et le poste "
    "partagé",
    re.search(r'_c\("coffre_ouverture".*?session\W+Windows.*?poste\W+partag',
              _src_config, re.S) is not None)
cas("le maître n'a AUCUNE clé de configuration — il ne s'y écrit pas",
    "coffre_maitre" not in cf.Config().json())

# ============================================================================
print()
print("— E. Le câblage dans la fenêtre, lu dans le code —")
# ============================================================================
c = _corps(FENETRE, "_ouverture_du_coffre")
cas("`_ouverture_du_coffre` lit le réglage…",
    "core.coffre_ouverture" in c)
cas("… replie sur « demander » quand le scellé n'est pas disponible",
    "scelle_disponible()" in c and "cfr.DEMANDER" in c)
c = _corps(FENETRE, "_coffre_ouvert")
cas("`_coffre_ouvert` essaie le scellé AVANT de demander",
    "desceller_maitre(" in c and c.index("desceller_maitre(")
    < c.index("_demander_secret("))
cas("… et rescelle après une ouverture au clavier en mode session",
    "_sceller_le_maitre(" in c)
c = _corps(FENETRE, "_creer_le_coffre")
cas("`_creer_le_coffre` POSE le choix du mode à la création — constaté en "
    "séance : maître demandé, rien donné, pas de coffre",
    "Comment ouvrir ce coffre" in c and 'ecrire("core.coffre_ouverture"' in c)
cas("… et l'écrit sur le disque tout de suite, comme le fichier clé",
    c.count("_persister_le_reglage(") >= 2)
c2 = _corps(FENETRE, "_persister_le_reglage")
cas("… `_persister_le_reglage` écrit vraiment le fichier de configuration",
    "cf.enregistrer(" in c2 and "chemin_config" in c2)
cas("`_creer_le_coffre` engendre le maître en mode session, au lieu de le "
    "faire saisir deux fois", "engendrer(cfr.LONGUEUR_MAITRE)" in c)
cas("… le scelle, PUIS le montre", "_sceller_le_maitre(" in c
    and "_montrer_le_maitre(" in c
    and c.index("_sceller_le_maitre(") < c.index("_montrer_le_maitre("))
cas("… et prévient AVANT de créer que la session Windows ouvrira le coffre",
    "session Windows" in c and "poste partagé" in c)
c = _corps(FENETRE, "_montrer_le_maitre")
cas("le maître se montre dans une BULLE, en aperçu…", "apercu=maitre" in c
    and "zone.presenter(" in c)
cas("… jamais par `_annoncer`, qui le recopierait dans le fil",
    "_annoncer(" not in c)
cas("… et aucune ligne du fil ne le porte",
    not re.search(r"_dire\([^)]*maitre", c))
c = _corps(FENETRE, "_sceller_le_maitre")
cas("le compte rendu du scellé ne porte pas le maître",
    not re.search(r"_dire\([^)]*\bmaitre\b", c))
_spec = SPEC.read_text(encoding="utf-8")
cas("la recette du paquet exclut le scellé du miroir — /MIR l'effacerait",
    "coffre.kdbx.session" in _spec)
# MESURÉ LE 2026-09-25, chez un collègue : `/XD models` PAR NOM exclut tout
# dossier nommé `models` à toute profondeur — `_internal\transformers\models`
# n'était jamais livré, et transformers 4.57 le lit sur le disque à l'import.
# Un chemin RELATIF, lui, ne correspond à rien et /MIR PURGE `models/`.
cas("… et exclut les dossiers du poste par CHEMIN ABSOLU, pas par nom",
    '/XD "$d\\models"' in _spec and "Resolve-Path dist\\IVA" in _spec
    and re.search(r"^#\s+/XD models\b", _spec, re.M) is None)

# ============================================================================
print()
print("— F. Le secret d'un connecteur : refusé, redemandé, VALIDÉ avant "
      "d'être rangé —")
# ============================================================================
# Demandé en séance : « le mot de passe d'authentification du connecteur via
# le coffre est vérifié et challengé ; si pas bon on redemande ; et si
# l'utilisateur le saisit, il faut le tester valide AVANT de le ranger ».
# Mesuré avant : l'entrée périmée du coffre était resservie au second essai,
# et la saisie était proposée au rangement avant d'avoir été essayée.
import inspect as _inspect                                   # noqa: E402
from core import contrats as ct                              # noqa: E402
from core import hote as ht                                  # noqa: E402

cas("`Hote` sait recevoir le sort d'un secret — `secret_refuse` et "
    "`secret_valide`, CONCRÈTES : un module qui ne les appelle pas garde le "
    "comportement d'avant",
    hasattr(ct.Hote, "secret_refuse") and hasattr(ct.Hote, "secret_valide")
    and "secret_refuse" not in ct.Hote.__abstractmethods__
    and "secret_valide" not in ct.Hote.__abstractmethods__)
_params = _inspect.signature(ht.HoteCorps.__init__).parameters
cas("… et le corps prête les deux rappels", "secret_refuse" in _params
    and "secret_valide" in _params)
cas("… que la vue d'un module transmet avec SON identité",
    "self._corps._secret_refuse(self.ident, cle)"
    in _inspect.getsource(ht.Vue.secret_refuse)
    and "self._corps._secret_valide(self.ident, cle)"
    in _inspect.getsource(ht.Vue.secret_valide))

c = _corps(FENETRE, "_demander_secret")
cas("un secret REFUSÉ ne se reprend pas du coffre", "_secrets_refuses" in c
    and '"" if refuse else self._du_coffre' in c)
cas("… et une saisie d'un secret que le module VÉRIFIE attend son sort au "
    "lieu d'être proposée au coffre tout de suite",
    "_secret_verifie_par(module, cle)" in c
    and '("saisi", valeur' in c)
c = _corps(FENETRE, "_secret_valide")
cas("`_secret_valide` propose la saisie au coffre — c'est LÀ qu'on range",
    "_proposer_au_coffre(" in c and "remplacer=remplacer" in c)
c = _corps(FENETRE, "_secret_refuse")
cas("`_secret_refuse` oublie la saisie et marque le secret refusé",
    "_secrets_en_attente.pop(" in c and "_secrets_refuses.add(" in c)
c = _corps(FENETRE, "_proposer_au_coffre")
cas("… et la proposition sait METTRE À JOUR une entrée périmée",
    "remplacer=remplacer" in c and "Mettre le coffre à jour" in c)
c = _corps(FENETRE, "_secret_verifie_par")
cas("la promesse de vérification se lit au MANIFESTE du module "
    "(« verifie »), pas dans une liste en dur", '"verifie"' in c
    and "registre.schema(module)" in c)

_mod_cop = (RACINE / "AIConnector" / "copilot" / "mod.py").read_text(
    encoding="utf-8")
_franchir = _mod_cop.split("def _franchir_la_connexion(")[1].split(
    "\n    def ")[0]
cas("le connecteur Copilot dit « refusé » quand la page REVIENT sur l'écran "
    "du mot de passe après une saisie",
    'self.hote.secret_refuse("mot_de_passe")' in _franchir
    and "mdp_tape" in _franchir)
_apres_ecran = _franchir.split("etat in (cs.PRET, cs.MFA, cs.KMSI, cs.COMPTE)")
cas("… et « accepté » dès que la page passe à autre chose — double "
    "authentification, « rester connecté », console",
    len(_apres_ecran) == 2
    and 'self.hote.secret_valide("mot_de_passe")' in _apres_ecran[1][:300])
import json as _json                                         # noqa: E402
_manif = _json.loads((RACINE / "AIConnector" / "copilot" / "manifeste.json")
                     .read_text(encoding="utf-8"))
_champ = next(ch for ch in _manif["config"] if ch["cle"] == "mot_de_passe")
cas("… et son manifeste PROMET cette vérification (« verifie »)",
    _champ.get("verifie") is True)

if WINDOWS and _pykeepass:
    _k2 = _tmp / "maj.kdbx"
    c3 = cfr.Coffre(_k2, journal=MUET)
    c3.creer("maître")
    ok, _ = c3.ajouter("ai.copilot · mot_de_passe", "", "ancien-faux")
    cas("le coffre range une entrée…", ok)
    ok, dit = c3.ajouter("ai.copilot · mot_de_passe", "", "nouveau")
    cas("… refuse de l'ÉCRASER en silence", not ok and "existe déjà" in dit,
        detail=dit)
    ok, dit = c3.ajouter("ai.copilot · mot_de_passe", "", "nouveau",
                         remplacer=True)
    cas("… et la met à jour quand on le DIT", ok and "mis à jour" in dit,
        detail=dit)
    mot, _ = c3.secret("ai.copilot · mot_de_passe")
    egal("… le secret relu est le nouveau", mot, "nouveau")
    c3.oublier()
else:
    print("  — mise à jour d'une entrée : demande Windows et pykeepass —")

# ============================================================================
print()
if _echecs:
    print(f"ÉCHEC — {len(_echecs)} critère(s) :")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("Étape 27 : tout est vert.")
