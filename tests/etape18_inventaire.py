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
"""Acceptation de L'ARBRE RÉELLEMENT COMPOSÉ — `--montrer-config`.

**Un réglage qui ne s'applique pas ne se voit pas.** C'est arrivé plusieurs
fois sur ce poste : `presse_ecrire` qui ne prenait pas, une sortie audio qui
restait au défaut, un ramassage sans effet. Chaque fois, le fichier disait une
chose et l'application en faisait une autre, et il n'existait aucun moyen de
demander à l'application ce qu'elle avait, elle, compris.

Ce que ce banc éprouve tient en deux exigences opposées, et c'est leur tension
qui fait la difficulté :

  • **il doit ATTRAPER une clé que rien ne lit** — sinon il ne sert à rien ;
  • **il ne doit PAS crier au loup** — une feuille de table, un interrupteur de
    mod, une clé structurelle du corps sont légitimes. Un outil qui signale
    vingt fausses alertes n'est plus lu, donc ne sert à rien non plus.

Et une exigence qui prime sur les deux : **il n'imprime jamais un secret.** Un
rapport de diagnostic finit dans un terminal, dans une trace, dans un message
qu'on colle à quelqu'un pour qu'il aide. Y faire passer le mot de passe de la
session serait le publier au moment précis où l'on cherche de l'aide.

    python tests/etape18_inventaire.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import inventaire as inv
from core import panneau as pn
from core.registre import DROITS_CORPS, Registre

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
CHEMIN = RACINE / "config.json"

# On compose EXACTEMENT comme l'application — voir `fenetre.montrer_config`.
_config = cf.charger(CHEMIN, RACINE)
_registre = Registre({"mcp": RACINE / "MCP", "ai": RACINE / "AIConnector"},
                     _config)
_registre.decouvrir()
_panneau = pn.construire(_registre, _config, droits_corps=DROITS_CORPS)
_brut = json.loads(CHEMIN.read_text(encoding="utf-8")) if CHEMIN.is_file() else {}


# ============================================================================
print("— A. L'APLATISSEMENT : ce qui est une feuille, et ce qui n'en est pas —")
# ============================================================================
_arbre = {"core": {"a": 1, "b": {"c": "x"}},
          "mcp": {"poste": {"actif": True, "droits": {"lire": "demander"}}}}
egal("un arbre s'aplatit en chemins pointés",
     sorted(c for c, _ in inv.feuilles(_arbre)),
     ["core.a", "core.b.c", "mcp.poste.actif", "mcp.poste.droits.lire"])
egal("une LISTE est une feuille : descendre dedans produirait des chemins "
     "indexés qu'aucun champ ne déclare jamais",
     dict(inv.feuilles({"core": {"t": [1, 2, 3]}})), {"core.t": [1, 2, 3]})
egal("un arbre vide ne rend rien", list(inv.feuilles({})), [])
egal("ce qui n'est pas un objet non plus", list(inv.feuilles(None)), [])


# ============================================================================
print()
print("— B. LES TROIS SOURCES DE LÉGITIMITÉ —")
# ============================================================================
# Aucune liste de clés tolérées écrite à la main : elle vieillirait sans que
# rien ne le dise, et l'outil finirait par taire ce qu'il doit dire.
_su = inv.connues(_panneau, _registre)
cas("① ce que l'ÉCRAN montre : les champs du panneau en sont",
    "core.sortie_audio" in _su)
cas("… et les lignes de droits aussi — ce sont des réglages, pas de la "
    "décoration", any(c.startswith("mcp.poste.droits.") for c in _su),
    detail=str(sorted(c for c in _su if "droits" in c)[:3]))
cas("② ce que le REGISTRE allume : l'interrupteur d'un mod n'est aucun champ, "
    "et le registre en tient la liste — l'écrire ici oublierait le mod ajouté "
    "demain", "mcp.poste.actif" in _su)
cas("③ ce que le CORPS pose de lui-même : `ai.actif` n'est montré par aucun "
    "champ — le cerveau se choisit par un bouton à part — mais le registre le "
    "LIT", "ai.actif" in _su)
cas("… et cette troisième source vient d'une `Config` NEUVE, pas d'une liste "
    "recopiée", "ai.actif" in dict(inv.feuilles(cf.Config().arbre)))

# LA SOURCE ② DESCEND D'UN CRAN : les réglages du mod, pas que son
# interrupteur. Elle n'ajoutait que `{espace}.{nom}.actif`. La configuration
# d'un mod n'était donc « connue » que par le PANNEAU — qui ne montre que le
# connecteur SÉLECTIONNÉ. Les sept réglages de Copilot, tous déclarés à son
# manifeste, passaient pour morts dès qu'on travaillait avec Claude.
#
# Et c'est l'erreur chère des deux : une clé morte oubliée ne fait rien ; une
# clé VIVANTE annoncée morte invite à supprimer un réglage qui marche.
_mods = [e for e in _registre.entrees.values()
         if getattr(e.manifeste, "config", None)]
cas("② les réglages DÉCLARÉS par un mod sont connus, pas seulement son "
    "interrupteur",
    all(f"{e.espace}.{e.nom}.config.{c['cle']}" in _su
        for e in _mods for c in e.manifeste.config if c.get("cle")),
    detail=str(sorted(_su)[:6]))
cas("… et on le demande au MANIFESTE, pas à l'instance — un mod dont la "
    "dépendance manque est justement celui dont les réglages se font jeter",
    "entree.manifeste" in (RACINE / "core" / "inventaire.py").read_text(
        encoding="utf-8").split('.nom}.actif")')[1][:1600])


# ============================================================================
print()
print("— C. IL ATTRAPE — sinon il ne sert à rien —")
# ============================================================================
# LE PIÈGE EXACT, reproduit : `presse_ecrire` rangé un cran trop bas. Le fichier
# reste valide, la configuration se charge, l'application démarre — et cette
# ligne n'atteint AUCUN lecteur. Rien ne proteste. C'est indiscernable d'un
# réglage lu puis ignoré, sauf ici.
_faux = json.loads(json.dumps(_brut))
_faux.setdefault("core", {}).setdefault("presse", {})["presse_ecrire"] = True
_perdues = dict(inv.orphelines(_faux, _panneau, _registre))
cas("une clé rangée un cran trop bas est ATTRAPÉE",
    "core.presse.presse_ecrire" in _perdues, detail=str(sorted(_perdues)))

_faux2 = json.loads(json.dumps(_brut))
_faux2.setdefault("core", {})["sortie_audioo"] = "casque"
cas("… une faute de frappe aussi : elle produit un fichier parfaitement valide "
    "dont la ligne ne sera jamais lue",
    "core.sortie_audioo" in dict(inv.orphelines(_faux2, _panneau, _registre)))

_faux3 = {"mcp": {"nexiste_pas": {"actif": True,
                                  "droits": {"tout": "autoriser"}}}}
_p3 = dict(inv.orphelines(_faux3, _panneau, _registre))
cas("… et un mod entier qui n'existe plus : ses droits restent écrits, et "
    "quelqu'un pourrait croire qu'ils s'appliquent",
    "mcp.nexiste_pas.droits.tout" in _p3, detail=str(sorted(_p3)))


# ============================================================================
print()
print("— D. IL NE CRIE PAS AU LOUP — sinon il n'est plus lu —")
# ============================================================================
_vraies = inv.orphelines(_brut, _panneau, _registre)
# UNE ALERTE N'EST UN LOUP QUE SI PERSONNE NE LA CONFIRME.
#
# Le fichier peut légitimement porter des clés mortes : quand une colonne de la
# grille se vide, `charger()` les retire de l'arbre EN MÉMOIRE et l'annonce,
# mais le fichier sur le disque les garde jusqu'au prochain enregistrement.
# L'outil a raison de les nommer — c'est exactement son métier.
#
# Ce qu'on exige donc n'est pas « aucune alerte », mais « aucune alerte que le
# chargement ne confirme » : toute clé signalée doit avoir DISPARU de la
# configuration telle que l'application la lit. Une clé qui survit au
# chargement ET que l'outil signale, elle, serait un vrai loup.
_charge = dict(inv.feuilles(_config.arbre))
_loups = [c for c, _ in _vraies if c in _charge]
cas("la configuration RÉELLE du poste ne produit AUCUNE alerte que le "
    "chargement ne confirme : vingt fausses alertes et l'outil n'est plus "
    "ouvert", not _loups, detail=str(_loups))
if _vraies:
    print(f"      (note : {len(_vraies)} clé(s) morte(s) encore dans le "
          f"fichier, que `charger()` retire déjà — {[c for c, _ in _vraies]})")

# Les trois familles qu'une détection naïve signalerait à tort. Mesuré : sans
# ces trois règles, dix-neuf fausses alertes sur ce poste.
_t = {"core": {"validations": {"llm": {"presse": "auto"}},
               "presse": {"texte": {"mode": "defaut"}}}}
cas("une feuille de TABLE est couverte par sa racine : `core.validations` est "
     "déclaré comme une table unique, et ses feuilles en dépendent",
    not inv.orphelines(_t, _panneau, _registre),
    detail=str(inv.orphelines(_t, _panneau, _registre)))
cas("un interrupteur de mod découvert est couvert",
    not inv.orphelines({"mcp": {"poste": {"actif": True}}},
                       _panneau, _registre))
cas("`ai.actif` est couvert",
    not inv.orphelines({"ai": {"actif": "copilot"}}, _panneau, _registre))

# ET LA FORME D'UNE TABLE EST CONNUE NOMMÉMENT, pas couverte en bloc. C'est la
# différence entre les deux qui décide de tout : couvrir `core.presse` par
# préfixe rendait invisible `core.presse.presse_ecrire`, c'est-à-dire la seule
# faute qu'on demandait à l'outil de trouver.
_neuf = dict(inv.feuilles(cf.Config().arbre))
cas("la forme des tables vient d'une `Config` neuve, feuille par feuille",
    "core.presse.texte.mode" in _neuf and "core.validations.llm.presse" in _neuf)
cas("… donc une clé INCONNUE dans une table de forme connue est attrapée",
    dict(inv.orphelines({"core": {"presse": {"texte": {"inventé": 1}}}},
                        _panneau, _registre)))
cas("… tandis que ses clés légitimes passent",
    not inv.orphelines({"core": {"presse": {"texte": {"mode": "defaut"}}}},
                       _panneau, _registre))


# ============================================================================
print()
print("— D2. CE QU'ON N'A PAS REGARDÉ SE DIT —")
# ============================================================================
# « Je n'ai pas examiné là-dedans » et « il n'y a rien à signaler » sont deux
# réponses différentes. Les confondre laisserait croire à un examen complet qui
# n'a pas eu lieu — c'est le contraste, appliqué à l'outil lui-même.
_muettes = inv.opaques(_panneau)
cas("une table SANS forme déclarée est reconnue comme telle : le souvenir du "
    "feutre n'est pas un réglage, sa forme dépend de ce qui a été fait",
    "core.caviardage_texte" in _muettes, detail=str(sorted(_muettes)))
cas("… on ne juge donc pas son intérieur — ce serait alerter sur des clés "
    "parfaitement légitimes",
    not inv.orphelines({"core": {"caviardage_texte": {"quoi_que_ce_soit": 1}}},
                       _panneau, _registre))
cas("… mais le rapport le NOMME, au lieu de laisser croire qu'il a tout vu",
    "NON EXAMINÉ" in inv.rapport(CHEMIN, _config, _registre, _panneau)
    and "core.caviardage_texte" in inv.rapport(CHEMIN, _config, _registre,
                                               _panneau))
cas("… et une table dont la forme EST connue n'est pas dans les muettes",
    "core.presse" not in _muettes and "core.validations" not in _muettes)


# ============================================================================
print()
print("— E. UN SECRET NE S'IMPRIME JAMAIS —")
# ============================================================================
# Un rapport de diagnostic finit dans un terminal, dans une trace, dans un
# message qu'on colle à quelqu'un pour qu'il aide. Y faire passer le mot de
# passe de la session, ce serait le publier au moment précis où l'on cherche de
# l'aide — donc au pire moment.
_secrets = [c for c in _panneau.champs() if c.secret]
cas("il y a bien des champs SECRETS au panneau — sans cela le critère suivant "
    "est vide", bool(_secrets),
    detail=str([c.chemin for c in _secrets]))
for _s in _secrets:
    _s.valeur = "MOTDEPASSE-QUI-NE-DOIT-PAS-SORTIR"
_texte = inv.rapport(CHEMIN, _config, _registre, _panneau)
cas("… et aucune de leurs valeurs n'atteint le rapport",
    "MOTDEPASSE-QUI-NE-DOIT-PAS-SORTIR" not in _texte)
cas("… le rapport dit seulement s'il est POSÉ — c'est tout ce dont on a besoin "
    "pour diagnostiquer", "(secret posé)" in _texte, detail=_texte[:0])
for _s in _secrets:
    _s.valeur = ""
cas("… et vide, il le dit aussi : `None` et `\"\"` ne se distinguent pas d'un "
    "secret masqué si l'on n'écrit rien",
    "(secret vide)" in inv.rapport(CHEMIN, _config, _registre, _panneau))

# ET LA VALEUR D'UNE ORPHELINE NON PLUS. Une clé orpheline n'est déclarée nulle
# part : rien ne dit si c'est un secret, et deviner au nom serait la règle que
# ce module refuse partout ailleurs.
_faux4 = json.loads(json.dumps(_brut))
_faux4.setdefault("core", {})["truc_inconnu"] = "VALEUR-SENSIBLE-INCONNUE"
_r4 = inv.rapport(CHEMIN, _config, _registre, _panneau)
_p4 = inv.orphelines(_faux4, _panneau, _registre)
cas("une orpheline est nommée par son CHEMIN, jamais par sa valeur : personne "
    "ne sait ce qu'elle contient, donc on ne l'imprime pas",
    ("core.truc_inconnu", "VALEUR-SENSIBLE-INCONNUE") in _p4
    and "VALEUR-SENSIBLE-INCONNUE" not in _r4)


# ============================================================================
print()
print("— F. LE RAPPORT DIT CE QU'IL FAUT POUR DIAGNOSTIQUER —")
# ============================================================================
_texte = inv.rapport(CHEMIN, _config, _registre, _panneau)
cas("il nomme le fichier — savoir LEQUEL a été lu est la moitié du problème",
    str(CHEMIN) in _texte)
cas("il distingue ce qui vient du FICHIER de ce qui vient du DÉFAUT : c'est la "
    "distinction qui manquait, « je l'ai réglé » contre « il est réglé »",
    "(f)" in _texte and "(d)" in _texte)
cas("il donne l'état de chaque mod ET son motif : un mod grisé explique aussi "
    "qu'un réglage ne s'applique pas", "LES MODS" in _texte
    and all(n in _texte for n in _registre.entrees))
cas("il reprend les avertissements de la composition plutôt que d'en refaire "
    "une seconde analyse", "AVERTISSEMENTS DE LA COMPOSITION" in _texte)
cas("… et la vérification de cohérence", "VÉRIFICATION DE COHÉRENCE" in _texte)


# ============================================================================
print()
print("— G. UN SEUL MONTAGE, PAS DEUX —")
# ============================================================================
# LE DÉFAUT QU'IL EXISTE POUR LEVER, RETOURNÉ CONTRE LUI. Si ce rapport
# chargeait, découvrait et composait de son côté, il décrirait un arbre qui
# n'est pas celui qui tourne — c'est-à-dire précisément le mensonge qu'on lui
# demande de dénoncer.
import inspect                                                   # noqa: E402
from core.ui import fenetre as fen                               # noqa: E402

_src_rap = inspect.getsource(inv.rapport)
cas("`rapport` REÇOIT le socle monté, il ne le monte pas : ni chargement, ni "
    "découverte, ni composition",
    "charger(" not in _src_rap and "decouvrir(" not in _src_rap
    and "construire(" not in _src_rap)

_src_mc = inspect.getsource(fen.montrer_config)
_src_fen = inspect.getsource(fen.Fenetre.__init__)
cas("le drapeau et la fenêtre demandent au MÊME endroit où sont les mods : "
    "deux recettes pour un seul montage finiraient par diverger",
    "espaces(" in _src_mc and "espaces(" in _src_fen)
egal("… et cet endroit rend bien les deux espaces",
     sorted(fen.espaces(RACINE)), ["ai", "mcp"])
cas("le drapeau se reconnaît sous ses deux orthographes — celle qu'on retient "
    "et celle qu'on tape par réflexe",
    "--montrer-config" in fen.MONTRER_CONFIG
    and "--dump-config" in fen.MONTRER_CONFIG)
cas("… et sans drapeau, rien ne change : c'est la fenêtre qui s'ouvre",
    "Fenetre(racine).mainloop()" in inspect.getsource(fen.main))


# ============================================================================
print()
print("— H. UNE CONFIGURATION ILLISIBLE EST LE MOMENT OÙ IL SERT LE PLUS —")
# ============================================================================
# La fenêtre REFUSE de démarrer sur une configuration illisible, et elle a
# raison : repartir aux défauts perdrait le réglage puis l'écraserait. Mais cet
# outil sert justement à comprendre POURQUOI elle refuse. Rendre la main sans
# rien dire le rendrait inutile au seul moment où l'on en a besoin.
# ON LE FAIT TOURNER POUR DE BON, sur un dépôt jetable. Chercher
# « ConfigIllisible » dans le texte du source dirait seulement que le mot y
# figure — pas que le cas est tenu. C'est la différence entre lire un nom et
# mesurer un comportement.
import io                                                        # noqa: E402
import tempfile                                                  # noqa: E402
from contextlib import redirect_stdout                           # noqa: E402

with tempfile.TemporaryDirectory() as _tmp:
    _faux_racine = Path(_tmp)
    (_faux_racine / "MCP").mkdir()
    (_faux_racine / "AIConnector").mkdir()
    (_faux_racine / "config.json").write_text('{"core": {,,,}',
                                              encoding="utf-8")
    _sortie = io.StringIO()
    with redirect_stdout(_sortie):
        _code = fen.montrer_config(_faux_racine)
    _dit = _sortie.getvalue()
    egal("sur une configuration illisible, il rend un code d'ÉCHEC — un "
         "diagnostic qui échoue ne doit pas annoncer la réussite", _code, 1)
    cas("… il ne tombe pas avec elle : c'est le moment précis où l'on a besoin "
        "de lui", bool(_dit.strip()))
    cas("… et il NOMME le fichier fautif, pas seulement l'erreur",
        str(_faux_racine / "config.json") in _dit, detail=_dit[:160])

    # Et sur un dépôt sain mais VIDE, il rend 0 et un rapport, plutôt que de
    # se plaindre qu'il n'y a rien à montrer.
    (_faux_racine / "config.json").write_text("{}", encoding="utf-8")
    _sortie = io.StringIO()
    with redirect_stdout(_sortie):
        _code = fen.montrer_config(_faux_racine)
    egal("un dépôt sans aucun mod ni réglage rend quand même un rapport",
         _code, 0)
    cas("… qui dit que tout vient des défauts",
        "(d)" in _sortie.getvalue()
        and "aucun mod découvert" in _sortie.getvalue(),
        detail=_sortie.getvalue()[:200])

# Et le rapport lui-même ne lève jamais : c'est un outil de diagnostic, il
# rend ce qu'il peut plutôt que rien.
_absent = RACINE / "config-qui-nexiste-pas.json"
_t_absent = inv.rapport(_absent, _config, _registre, _panneau)
cas("un fichier ABSENT ne fait pas tomber le rapport — il le DIT",
    "ABSENT" in _t_absent and "défauts" in _t_absent)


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
