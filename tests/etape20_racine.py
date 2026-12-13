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
"""Acceptation de LA RACINE — celle qui survit au packaging. § 4.4.

Tout ce qui n'est pas le corps se désigne relativement à une racine :
`config.json`, `AIConnector/`, `MCP/`, `models/`, `mes_voix/`, `workspace/`.
Quatre endroits la déduisaient de la place de leur propre fichier, à trois
profondeurs différentes — et packagés, les quatre tombaient dans le dossier
temporaire où l'exécutable se déplie.

**Ce que ce banc protège n'est pas une ligne, c'est un silence.** Une racine
fausse ne lève pas : `HF_HOME` part dans le temporaire, le relevé de `models/`
rend une liste vide, `espaces()` ne trouve aucun mod. L'application démarre,
tout est grisé, et aucun message ne dit pourquoi. C'est la panne la plus chère
à diagnostiquer parce qu'elle ressemble à une installation incomplète.

Trois exigences, et la troisième est celle qui vaut :

  • **la racine se déduit de l'EXÉCUTABLE quand on est packagé**, du fichier
    sinon — et les deux lieux, l'installation et le paquet déplié, ne se
    confondent jamais ;
  • **`libs/` est branché AVANT la découverte des mods** — sinon
    `--montrer-config`, l'outil qui dit pourquoi un mod est grisé, juge des
    dépendances dont le dossier n'est pas encore là ;
  • **plus aucun fichier du corps ne déduit de racine de `__file__`** — et cela
    s'éprouve sur l'ARBRE. Cherché dans le texte, le critère rougirait sur les
    commentaires qui expliquent le défaut corrigé (§ 4, piège 2).

    python tests/etape20_racine.py
"""

import ast
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import racine as rc
from core import modeles as md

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


# ============================================================================
print("— A. DEPUIS LES SOURCES : le dossier qui contient « core » —")
# ============================================================================
cas("la racine n'est pas gelée quand on lance le banc", rc.gelee(), False)
egal("la racine est le parent de core/", rc.racine_installation(), RACINE)
cas("et elle contient bien core/", (rc.racine_installation() / "core").is_dir())
cas("hors paquet, les ressources SONT l'installation — distinguer deux lieux "
    "qui n'en font qu'un compliquerait tous les appelants",
    rc.ressources() == rc.racine_installation())

# UNE SEULE DÉFINITION, exportée sous les deux noms. Le relevé des modèles
# gardait la sienne ; deux copies d'un même fait, c'est deux occasions de
# diverger, et celle qu'on ne regarde pas est toujours la fautive.
cas("le relevé des modèles ne redéfinit plus la racine : il rend la MÊME",
    md.racine_installation is rc.racine_installation)


# ============================================================================
print("— B. PACKAGÉ : c'est l'EXÉCUTABLE qui désigne, plus le fichier —")
# ============================================================================
with tempfile.TemporaryDirectory() as _tmp:
    _pose = Path(_tmp) / "IVA"
    _pose.mkdir()
    _deplie = Path(_tmp) / "_MEI123456"
    _deplie.mkdir()
    _exe_avant, _meipass_avant = sys.executable, getattr(sys, "_MEIPASS", None)
    try:
        sys.frozen = True                                     # type: ignore[attr-defined]
        sys.executable = str(_pose / "IVA.exe")
        sys._MEIPASS = str(_deplie)                           # type: ignore[attr-defined]

        cas("on se sait packagé", rc.gelee())
        egal("la racine est le dossier de l'exécutable",
             rc.racine_installation(), _pose)
        egal("les ressources sont le paquet DÉPLIÉ", rc.ressources(), _deplie)
        # LE CRITÈRE QUI COMPTE : les deux lieux DIFFÈRENT. Le dossier déplié
        # est effacé à la fermeture ; y écrire un carnet de voix ou y chercher
        # un modèle, c'est perdre en silence, jamais échouer.
        cas("l'installation et le paquet déplié ne sont pas le même lieu",
            rc.racine_installation() != rc.ressources())
        # ET LE CONTRASTE : l'ancienne formule rendait le dépôt, quoi qu'il
        # arrive. C'est elle qui, packagée, désignait le temporaire.
        cas("la racine ne se déduit plus de la place du fichier",
            rc.racine_installation() != RACINE)

        # `libs/` : absent, il ne touche à rien.
        _avant = list(sys.path)
        cas("pas de libs/ → rien n'est branché", rc.brancher_libs(_pose) is None)
        egal("… et sys.path est intact", sys.path, _avant)

        (_pose / "libs").mkdir()
        (_pose / "libs" / "un_paquet_depose").mkdir()
        egal("libs/ présent → il est rendu",
             rc.brancher_libs(_pose), _pose / "libs")
        egal("… et branché EN TÊTE : dépanner un mod sans reconstruire "
             "l'exécutable suppose de masquer ce que le paquet embarque",
             sys.path[0], str(_pose / "libs"))
        _apres = list(sys.path)
        rc.brancher_libs(_pose)
        egal("deux appels ne l'empilent pas deux fois", sys.path, _apres)
    finally:
        sys.executable = _exe_avant
        if _meipass_avant is None:
            for _attr in ("frozen", "_MEIPASS"):
                if hasattr(sys, _attr):
                    delattr(sys, _attr)
        while str(_pose / "libs") in sys.path:
            sys.path.remove(str(_pose / "libs"))

cas("après le banc, on n'est plus packagé — l'état est rendu", rc.gelee(), False)


# ============================================================================
print("— C. L'INVARIANT : plus une racine déduite de __file__ dans le corps —")
# ============================================================================
# NOMMER LES QUATRE ENDROITS NE SERVIRAIT À RIEN : le prochain sera le
# cinquième, et c'est celui-là qu'on n'aura pas relu.
_CORPS = RACINE / "core"
_EXEMPTE = _CORPS / "racine.py"

_fautifs = []
_illisibles = []
for _p in sorted(_CORPS.rglob("*.py")):
    if _p == _EXEMPTE:
        continue
    try:
        _arbre = ast.parse(_p.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as e:
        _illisibles.append(f"{_p.name} : {e}")
        continue
    for _n in ast.walk(_arbre):
        if isinstance(_n, ast.Name) and _n.id == "__file__":
            _fautifs.append(f"{_p.relative_to(RACINE).as_posix()}:{_n.lineno}")

cas("tous les fichiers du corps se lisent", not _illisibles,
    detail=" · ".join(_illisibles))
cas("aucun fichier du corps ne lit __file__ — ce qu'il faut savoir de "
    "l'installation se demande à core/racine.py, et ce que le paquet "
    "transporte à ressources()",
    not _fautifs, detail=" · ".join(_fautifs))

# LE CONTRASTE, ET C'EST LUI QUI JUSTIFIE L'AST. Le même critère écrit sur le
# TEXTE rougirait sur les commentaires qui expliquent le défaut corrigé — donc
# obligerait à effacer l'explication pour faire passer le banc.
_au_texte = [_p.relative_to(RACINE).as_posix()
             for _p in sorted(_CORPS.rglob("*.py"))
             if _p != _EXEMPTE and "__file__" in _p.read_text(encoding="utf-8")]
cas("cherché dans le TEXTE, le même critère accuserait des commentaires — "
    "c'est pourquoi il se lit sur l'arbre",
    len(_au_texte) > len(_fautifs),
    detail=f"texte={_au_texte} arbre={_fautifs}")


# ============================================================================
print("— D. L'ORDRE : libs/ branché AVANT que les mods se découvrent —")
# ============================================================================
# Éprouvé sur l'ARBRE de `main`, pas en le lançant : le lancer ouvrirait une
# fenêtre. Ce qui compte est l'ORDRE de deux appels, et il se lit.
_main = None
for _n in ast.walk(ast.parse((RACINE / "core" / "ui" / "fenetre.py")
                             .read_text(encoding="utf-8"))):
    if isinstance(_n, ast.FunctionDef) and _n.name == "main":
        _main = _n
        break

cas("core/ui/fenetre.py déclare bien un main()", _main is not None)

_appels = []
if _main is not None:
    for _n in ast.walk(_main):
        if isinstance(_n, ast.Call):
            _f = _n.func
            _nom = getattr(_f, "attr", None) or getattr(_f, "id", None)
            if _nom:
                _appels.append((_n.lineno, _nom))
_ordre = [nom for _, nom in sorted(_appels)]

cas("main() branche libs/", "brancher_libs" in _ordre)
cas("main() sait imprimer le rapport", "montrer_config" in _ordre)
if "brancher_libs" in _ordre and "montrer_config" in _ordre:
    cas("libs/ est branché AVANT --montrer-config : ce rapport dit quel mod "
        "est grisé et pourquoi, il le dirait de travers en jugeant des "
        "dépendances dont le dossier n'est pas encore là",
        _ordre.index("brancher_libs") < _ordre.index("montrer_config"))
    cas("… et avant l'ouverture de la fenêtre, qui découvre les mods",
        "Fenetre" not in _ordre
        or _ordre.index("brancher_libs") < _ordre.index("Fenetre"))


# ============================================================================
print("— E. LE MODÈLE CHARGÉ EST CELUI QUE L'ÉCRAN AFFICHE —")
# ============================================================================
# Le pire défaut de cette famille n'est pas « ça ne démarre pas » : c'est
# « ça démarre, et ce n'est pas le bon modèle ». Un chemin relatif résolu
# contre le répertoire COURANT désigne autre chose selon d'où l'on a lancé le
# programme ; et une chaîne qui ne désigne aucun dossier n'est pas une erreur
# pour `WhisperModel`, c'est un identifiant de dépôt — il serait allé chercher
# au loin quelque chose portant à peu près ce nom.
from core import config as cf                                  # noqa: E402
from core.voix.moteurs import transcription as tr              # noqa: E402

with tempfile.TemporaryDirectory() as _tmp:
    _inst = Path(_tmp) / "installation"
    (_inst / "models" / "whisper-fast-turbo").mkdir(parents=True)
    _ailleurs = Path(_tmp) / "ailleurs"
    _ailleurs.mkdir()

    _cfg = cf.Config({"core": {"whisper_path": "models/whisper-fast-turbo"}},
                     racine=_inst)
    egal("le dossier se résout contre la RACINE de l'installation",
         tr.dossier_du_modele(_cfg), _inst / "models" / "whisper-fast-turbo")

    # LE CRITÈRE QUI COMPTE. Un raccourci Windows porte son propre « Démarrer
    # dans » ; un exécutable double-cliqué depuis un autre disque hérite de
    # n'importe quoi. Si la réponse change avec le répertoire courant, alors le
    # modèle chargé change avec lui — sans qu'une ligne le dise.
    _avant = os.getcwd()
    try:
        os.chdir(_ailleurs)
        egal("… et la réponse NE DÉPEND PAS du répertoire courant : sinon le "
             "modèle ouvert changerait selon l'endroit d'où l'on a lancé le "
             "programme, pour un réglage qui se lit pareil",
             tr.dossier_du_modele(_cfg),
             _inst / "models" / "whisper-fast-turbo")
    finally:
        os.chdir(_avant)

    _absent = cf.Config({"core": {"whisper_path": "models/whisper-fast-tiny"}},
                        racine=_inst)
    try:
        tr.dossier_du_modele(_absent)
        cas("un dossier ABSENT lève au lieu de laisser charger autre chose",
            False, detail="rien n'a été levé")
    except FileNotFoundError as e:
        cas("un dossier ABSENT lève au lieu de laisser charger autre chose",
            True)
        cas("… et le motif nomme LES DEUX — ce qui est réglé et où on l'a "
            "cherché : sans le second, on relit le réglage en boucle en le "
            "trouvant juste", "models/whisper-fast-tiny" in str(e)
            and str(_inst) in str(e), detail=str(e))

    # « Travailler hors ligne » dit « ne télécharge rien ». Elle ne dit pas
    # « accepte de charger autre chose » — la garde ne dépend donc plus d'elle.
    _hors_ligne_non = cf.Config(
        {"core": {"whisper_path": "models/whisper-fast-tiny",
                  "offline_models": False}}, racine=_inst)
    try:
        tr.dossier_du_modele(_hors_ligne_non)
        cas("… y compris quand « Travailler hors ligne » est DÉCOCHÉE : c'est "
            "là que la chaîne partait telle quelle au chargeur, qui n'y voit "
            "pas un chemin manquant mais un identifiant de dépôt", False,
            detail="rien n'a été levé")
    except FileNotFoundError:
        cas("… y compris quand « Travailler hors ligne » est DÉCOCHÉE : c'est "
            "là que la chaîne partait telle quelle au chargeur, qui n'y voit "
            "pas un chemin manquant mais un identifiant de dépôt", True)


# ============================================================================
print("— F. PAS DE CONFIGURATION : on en pose une, et l'on n'écrase jamais —")
# ============================================================================
with tempfile.TemporaryDirectory() as _tmp:
    _neuf = Path(_tmp) / "installation-neuve"
    _neuf.mkdir()
    _fichier = _neuf / "config.json"

    _cree, _motif = cf.creer_si_absent(_fichier, _neuf)
    cas("un poste sans configuration en reçoit une au démarrage", _cree,
        detail=_motif)
    cas("… et le fichier est vraiment là", _fichier.is_file())
    _relu = cf.charger(_fichier, _neuf)
    egal("… il porte les DÉFAUTS, pas un objet vide : le relire rend ce que "
         "le corps déclare", _relu.lire("core.whisper_path"),
         cf.Config().lire("core.whisper_path"))

    # LE CRITÈRE QUI COMPTE. Ce fichier porte les réglages de quelqu'un ; un
    # défaut posé par-dessus est la perte silencieuse que tout ce module
    # s'emploie à empêcher — et elle ne se verrait qu'à l'usage, des jours plus
    # tard, quand le micro réglé à la main serait revenu au défaut.
    _fichier.write_text('{"core": {"language": "en"}}', encoding="utf-8")
    _cree2, _ = cf.creer_si_absent(_fichier, _neuf)
    cas("UNE CONFIGURATION EXISTANTE N'EST JAMAIS ÉCRASÉE", not _cree2)
    egal("… et son contenu est intact",
         cf.charger(_fichier, _neuf).lire("core.language"), "en")

    # Un empêchement ne fait pas tomber le démarrage : il se DIT.
    _nulle_part = Path(_tmp) / "dossier" / "qui" / "nexiste" / "pas"
    _cree3, _motif3 = cf.creer_si_absent(_nulle_part / "config.json",
                                         _nulle_part)
    cas("un dossier où l'on ne peut pas écrire ne lève pas : il rend son motif "
        "— l'application tourne sur ses défauts, comme avant",
        not _cree3 and bool(_motif3), detail=f"{_cree3} {_motif3!r}")
    cas("… et le motif NOMME l'endroit : « échec » sans le chemin n'apprend "
        "rien à qui doit déplacer l'installation",
        str(_nulle_part) in _motif3, detail=_motif3)

    egal("écrire est possible dans un dossier ordinaire",
         rc.peut_ecrire(_neuf), (True, ""))
    cas("… et l'essai ne laisse RIEN derrière lui : un fichier de sonde oublié "
        "dans l'installation se lirait comme un dégât",
        not list(_neuf.glob(".iva-*")),
        detail=str([p.name for p in _neuf.iterdir()]))

# LE RAPPORT N'ÉCRIT PAS. On lance `--montrer-config` quand une installation ne
# se comporte pas comme prévu : y créer un fichier changerait l'état qu'on est
# venu observer. La garantie est structurelle — le rapport est RENDU avant que
# la création soit atteinte.
_lignes = {"montrer_config": None, "creer_si_absent": None}
for _n in ast.walk(_main) if _main is not None else ():
    if isinstance(_n, ast.Call):
        _nom = getattr(_n.func, "attr", None) or getattr(_n.func, "id", None)
        if _nom in _lignes and _lignes[_nom] is None:
            _lignes[_nom] = _n.lineno
cas("main() pose bien la configuration par défaut",
    _lignes["creer_si_absent"] is not None)
cas("… mais APRÈS avoir rendu le rapport : `--montrer-config` observe, il ne "
    "crée rien",
    (_lignes["montrer_config"] or 0) < (_lignes["creer_si_absent"] or 0),
    detail=str(_lignes))


# ============================================================================
print("— G. « VIF » VEUT DIRE VIF : rien ne se fige au montage —")
# ============================================================================
# Un réglage lu dans `__init__` et rangé dans `self.x` garde la valeur du jour
# où la session s'est ouverte. Le durcir en séance ne mord plus, et RIEN ne le
# dit : l'écran affiche « s'applique tout de suite » parce que le champ est
# déclaré « vif », le fichier reçoit bien la nouvelle valeur, et l'objet qui
# décide continue avec l'ancienne. C'est le § 6.3, et il s'est déjà présenté
# trois fois dans ce dépôt.
#
# On ne nomme donc pas les coupables : on cherche la FORME, à l'arbre, dans
# tout le corps. Le prochain sera écrit par quelqu'un qui n'aura pas lu ceci.
_LECTURES = {"lire"}
_figes, _non_juges = [], []
for _p in sorted((RACINE / "core").rglob("*.py")):
    try:
        _a = ast.parse(_p.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        continue
    for _cls in [n for n in ast.walk(_a) if isinstance(n, ast.ClassDef)]:
        for _f in [n for n in _cls.body if isinstance(n, ast.FunctionDef)
                   and n.name == "__init__"]:
            for _s in ast.walk(_f):
                if not isinstance(_s, ast.Assign):
                    continue
                if not any(ast.unparse(c).startswith("self.")
                           for c in _s.targets):
                    continue
                for _n in ast.walk(_s.value):
                    if not (isinstance(_n, ast.Call)
                            and isinstance(_n.func, ast.Attribute)
                            and _n.func.attr in _LECTURES and _n.args):
                        continue
                    _arg = _n.args[0]
                    _ou = f"{_p.relative_to(RACINE).as_posix()}:{_s.lineno}"
                    if not (isinstance(_arg, ast.Constant)
                            and isinstance(_arg.value, str)):
                        _non_juges.append(f"{_ou} (clé calculée)")
                        continue
                    _cle = _arg.value.split(".", 1)[-1]
                    _sch = cf.SCHEMA_PAR_CLE.get(_cle)
                    if _sch is None:
                        _non_juges.append(f"{_ou} ({_arg.value})")
                    elif _sch.get("regime") == cf.VIF:
                        _figes.append(f"{_ou} {_arg.value}")

cas("aucun réglage « vif » n'est recopié dans un __init__ — sinon l'écran "
    "promet un effet immédiat que l'objet qui décide n'applique jamais",
    not _figes, detail=" · ".join(_figes))
# « Je n'ai pas regardé » n'est pas « il n'y a rien » (§ 4, piège 5).
print(f"      (non jugés, faute de clé déclarée : {len(_non_juges)})")

# ET LE CONTRÔLE MORD : la même recherche trouve bien les recopies légitimes —
# celles des moteurs, qui chargent leur modèle AVEC le réglage et se déclarent
# « redémarrage ». Sans elles, le critère ci-dessus serait vert parce qu'il ne
# cherche rien.
_recopies = 0
for _p in sorted((RACINE / "core" / "voix" / "moteurs").rglob("*.py")):
    _a = ast.parse(_p.read_text(encoding="utf-8"))
    for _n in ast.walk(_a):
        if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute) \
                and _n.func.attr == "lire":
            _recopies += 1
cas("… et la recherche n'est pas vide : les moteurs lisent bien des réglages",
    _recopies > 0, detail=f"{_recopies} lecture(s)")

# LES DEUX POLITIQUES QUE L'ON VEUT POUVOIR TWEAKER EN SÉANCE. Elles ne se
# figent pas parce que la porte et le sas ne gardent QUE l'objet de
# configuration — ce qui se prouve en changeant la valeur sous leur nez.
from core.porte.porte import Porte                             # noqa: E402
from core.porte.questions import FileQuestions                 # noqa: E402
from core.sas import Sas                                       # noqa: E402

_vivant = cf.Config({"core": {"politique_generale": "imposer"}}, racine=RACINE)
_sas = Sas(_vivant)
_porte = Porte(_vivant, FileQuestions())
    # `niveau()` est le mode COMPOSÉ — celui qui s'applique vraiment, et le
    # seul qui lise la politique générale (`mode_du_genre` ne lit que la table
    # du genre, ce qui rendait ce critère vide).
_avant = _sas.niveau("texte")
_vivant.ecrire("core.politique_generale", "proposer")
_apres = _sas.niveau("texte")
cas("la politique de confidentialité suit la configuration EN SÉANCE : "
    "changer le réglage d'un poste qui tourne doit mordre au geste suivant, "
    "pas au prochain démarrage", _apres != _avant,
    detail=f"{_avant} → {_apres}")
cas("… et la porte relit la sienne au lieu d'en garder une copie",
    _porte.cfg is _vivant)


# ============================================================================
print("— H. UN BOUTON QUI NE FAIT RIEN EST PIRE QU'UN BOUTON ABSENT —")
# ============================================================================
# Relevé en séance : « le bouton passer la phrase en cours ne fonctionne pas ».
# Il n'était pas cassé, il était VIDE —
#
#     def _passer(self):
#         self._dire("⏭ passer la phrase en cours (arrive avec la synthèse)")
#
# — avec son icône dans la barre, son infobulle, et Échap relié au même vide.
# La synthèse était arrivée depuis longtemps. Un geste qu'on peut poser sans
# effet est pire qu'un geste absent : on croit qu'il a été pris, et l'on cherche
# la panne ailleurs.
#
# On n'éprouve pas « ⏭ marche » — cela demanderait une session, un lecteur et du
# son. On éprouve la FORME : tout bouton déclaré appelle autre chose que la
# barre d'état.
_src_fenetre = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_arbre_f = ast.parse(_src_fenetre)

_methodes = []
for _n in ast.walk(_arbre_f):
    if isinstance(_n, ast.Assign) and any(
            getattr(c, "id", "") == "BOUTONS" for c in _n.targets):
        for _elt in getattr(_n.value, "elts", []):
            _parts = getattr(_elt, "elts", [])
            if len(_parts) >= 4 and isinstance(_parts[3], ast.Constant):
                _methodes.append(_parts[3].value)

cas("les boutons de la barre sont bien déclarés", len(_methodes) >= 5,
    detail=str(_methodes))

_corps_par_nom = {n.name: n for n in ast.walk(_arbre_f)
                  if isinstance(n, ast.FunctionDef)}
_muets, _manquants = [], []
for _m in _methodes:
    _f = _corps_par_nom.get(_m)
    if _f is None:
        _manquants.append(_m)
        continue
    _agit = False
    for _n in ast.walk(_f):
        if not isinstance(_n, ast.Call):
            continue
        _cible = ast.unparse(_n.func)
        # `self._dire` parle ; `getattr` et les gardes ne font rien non plus.
        if _cible in ("self._dire", "getattr", "isinstance", "str", "bool"):
            continue
        _agit = True
        break
    if not _agit:
        _muets.append(_m)

cas("… et chacun existe", not _manquants, detail=" · ".join(_manquants))


def _sait_agir(source: str, nom: str) -> bool:
    """La même détection, sur une source quelconque — pour la retourner."""
    f = next(n for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.FunctionDef) and n.name == nom)
    return any(isinstance(n, ast.Call)
               and ast.unparse(n.func) not in ("self._dire", "getattr",
                                               "isinstance", "str", "bool")
               for n in ast.walk(f))


# LE CONTRÔLE MORD : le critère au-dessus serait vert sur n'importe quoi s'il
# ne savait pas reconnaître le cas qu'on vient de corriger. On lui redonne le
# corps EXACT d'avant.
cas("… et la détection reconnaît bien le vide qu'on vient de combler",
    not _sait_agir(
        'def _passer(self):\n'
        '    self._dire("⏭ passer la phrase en cours (arrive avec la '
        'synthèse)")\n', "_passer"))
cas("… et chacun FAIT quelque chose : un bouton dont la méthode ne sait que "
    "parler à la barre d'état se presse sans effet, et l'on croit le geste pris",
    not _muets, detail=" · ".join(_muets))


# ============================================================================
print("— I. LA RELANCE D'UN TOUR VIDE : sur une PREUVE, jamais par défaut —")
# ============================================================================
# `Orchestrateur` rejoue un flux vide une fois — mais seulement si le connecteur
# y consent (`rejouable_a_vide`), et le défaut est NON. Copilot ne répondait pas
# du tout : il était donc exclu de la relance par abstention, pas par décision.
#
# Or la raison du NON — « le message est DÉJÀ dans la conversation, rejouer le
# retaperait » — ne vaut que si le message est ARRIVÉ. Relevé en séance, trois
# tours de suite : `avant=4 · vu=4`, rien n'était arrivé. Il n'y avait rien à
# doubler, et l'utilisateur redisait sa phrase à la main — produisant très
# exactement le doublon qu'on prétendait éviter.
import importlib.util as _ilu                                  # noqa: E402

_chemin_mod = RACINE / "AIConnector" / "copilot" / "mod.py"
# MÊME CHARGEMENT QUE LE REGISTRE : un mod est un PAQUET, ses imports sont
# relatifs. Sans `submodule_search_locations`, `from . import console` ne
# résout pas — et l'on conclurait que le mod est cassé alors qu'on l'a mal
# ouvert.
_spec = _ilu.spec_from_file_location(
    "copilot_mod_banc", _chemin_mod,
    submodule_search_locations=[str(_chemin_mod.parent)])
_cop = _ilu.module_from_spec(_spec)
sys.modules["copilot_mod_banc"] = _cop
try:
    _spec.loader.exec_module(_cop)
    _charge = True
except Exception as _e:                                        # noqa: BLE001
    _charge = False
    print(f"      (mod copilot non chargeable : {_e})")

cas("le mod copilot se lit", _charge)
if _charge:
    _Mod = next(o for n, o in vars(_cop).items()
                if isinstance(o, type) and n == "Mod")
    _m = _Mod.__new__(_Mod)
    cas("un connecteur neuf ne se laisse PAS rejouer : sans preuve, le défaut "
        "reste non — on ne repose pas une question dans le dos de quelqu'un",
        not _m.rejouable_a_vide())
    _m._rien_nest_parti = True
    cas("… et il l'accepte quand il A la preuve que rien n'est arrivé : c'est "
        "la seule relance sans risque, et elle était refusée",
        _m.rejouable_a_vide())
    _m._rien_nest_parti = False
    cas("… un tour abouti la retire aussitôt : la preuve ne vaut que pour le "
        "tour qui l'a produite", not _m.rejouable_a_vide())


# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
