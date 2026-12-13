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
"""Le MANIFESTE — ce qu'on sait d'un module sans jamais l'exécuter.

Ce banc éprouve `core/manifeste.py`, c'est-à-dire le seul endroit du socle où
l'on décide de quelqu'un qu'on n'a pas encore laissé parler. Six familles de
critères, et chacune existe parce qu'un défaut précis est déjà arrivé quelque
part — ici ou ailleurs — et qu'on ne veut pas le revoir.

**Il n'importe rien.** C'est le pivot de la Règle 2 (§ 2) et le critère le plus
important du fichier. On ne se méfie pas des mods : on décide de les installer,
et cette décision ne vaut que si elle se prend AVANT d'exécuter la moindre
ligne du mod. Un chargeur qui doit importer pour savoir s'il peut importer n'a
aucun moyen de refuser proprement — au moment où il sait, le code d'entrée s'est
déjà exécuté. Ce banc ne se contente pas de le croire : il relève `sys.modules`
avant et après avoir lu TOUS les manifestes de `tests/mods/`, y compris ceux qui
lèvent à la construction, et vérifie qu'aucun module de mod n'y est entré.

**Une erreur par clause, pas la première rencontrée.** `MCP/tordu/` porte douze
défauts simultanés. Un validateur qui s'arrête au premier impose six
allers-retours pour corriger un manifeste — et c'est très exactement ce qui
fait qu'on ne le corrige pas, qu'on le contourne, et qu'on finit par charger
sans valider. Le banc nomme les douze, un par un, et vérifie qu'ils sont douze
messages DISTINCTS : un validateur qui rendrait douze fois la même phrase ne
dirait rien de plus qu'un qui s'arrête au premier.

**Fail-safe orienté** (invariant 16.1). Un manifeste absent, illisible,
mal encodé, ou qui n'est pas un objet : chacun de ces cas rend un `Manifeste`
PORTEUR D'ERREURS qui sait dire pourquoi. Jamais une exception nue — elle
remonterait au registre puis à la session, et un dossier mal formé suffirait à
empêcher l'application de démarrer. Jamais non plus un manifeste vide qu'on
prendrait pour valide — ce serait un mod sans droits déclarés, donc un mod qui
passe la porte parce qu'il n'a rien demandé. Et un risque qu'on ne sait pas
lire retombe sur le plus PROTECTEUR, jamais sur `lecture`.

**`compatible()`** décide qui est grisé et avec quel motif — grisé n'est pas en
panne (invariant 16.3), et le motif est ce qui fait la différence à l'écran. La
comparaison de versions y porte le piège classique du tri lexical : « 2.10 » est
plus petit que « 2.9 » quand on compare des chaînes, et un corps en 2.10
refuserait alors de charger un mod qui exige 2.9.

**`genres_produits()`** (§ 8.4) pilote les lignes de politique de
confidentialité de l'onglet Agentique. Elles se lisent au MANIFESTE et pas aux
`genre_retour` des outils : deux sources pour la même chose finissent par
diverger, et celle qui pilote l'écran doit être celle qu'on peut lire sans
exécuter. Proposer une politique d'image à un MCP qui n'en produit jamais serait
un réglage qui ne peut pas se déclencher — une protection imaginaire
(invariant 7).

**`ligne_de_commande()`** (§ 8.5) est ce qui rend un serveur ADOPTÉ paramétrable
comme un mod : nos champs déclarés se mappent sur les arguments du serveur tiers
par `vers`. Un champ sans `vers` s'afficherait, s'enregistrerait, et n'agirait
pas — l'invariant 2 du § 11.2 en personne. D'où un critère qui le refuse à la
validation plutôt que de le laisser mentir en silence.

**Le type gouverne l'espace, et l'id est un préfixe.** `ai` écrit sous `ai.*`,
`mcp` et `mcp-externe` sous `mcp.*` : se tromper d'espace ferait écrire chez le
voisin. Et l'id sert de préfixe de configuration et de préfixe d'outil, d'où sa
restriction à `[a-z][a-z0-9_]{0,31}` — un id portant un point ouvrirait un
chemin de configuration chez le voisin sans qu'aucune garde ne le voie passer.

    python tests/etape1_manifeste.py
"""

import atexit
import inspect
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Le terminal de Windows écrit en cp1252 et ne sait pas encoder « ✓ » : sans
# cette ligne le banc meurt dès qu'on le lance dans un tube. Un banc qui ne
# tourne pas ne vaut rien.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


from core import contrats as ct
from core import manifeste as mf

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


# ----------------------------------------------------------------------------
# De quoi fabriquer des manifestes jetables. On passe TOUJOURS par `lire()` :
# un critère éprouve le contrat public, pas les fonctions privées derrière.
# ----------------------------------------------------------------------------
MODS = Path(__file__).resolve().parent / "mods"
_JETABLE = Path(tempfile.mkdtemp(prefix="banc_manifeste_"))
atexit.register(shutil.rmtree, _JETABLE, True)
_compteur = [0]


def _dossier_neuf() -> Path:
    _compteur[0] += 1
    d = _JETABLE / f"m{_compteur[0]:03d}"
    d.mkdir()
    return d


def depuis(contenu: dict) -> mf.Manifeste:
    """Écrit un manifeste jetable et le relit par la voie publique."""
    d = _dossier_neuf()
    (d / "manifeste.json").write_text(
        json.dumps(contenu, ensure_ascii=False), encoding="utf-8")
    return mf.lire(d / "manifeste.json")


def depuis_octets(octets: bytes) -> mf.Manifeste:
    """Idem, mais on choisit les octets — pour les cas illisibles."""
    d = _dossier_neuf()
    (d / "manifeste.json").write_bytes(octets)
    return mf.lire(d / "manifeste.json")


def _repere(m: mf.Manifeste, *fragments) -> int:
    """L'indice de la PREMIÈRE erreur qui porte tous ces fragments, ou -1."""
    for i, e in enumerate(m.erreurs):
        if all(f in e for f in fragments):
            return i
    return -1


def dit(titre, m, *fragments, releve=None):
    """Le manifeste énonce CETTE clause-là — et on retient laquelle."""
    i = _repere(m, *fragments)
    bon = cas(titre, i >= 0, detail=f"aucune erreur ne porte {fragments!r} "
                                    f"parmi {m.erreurs!r}")
    if bon and releve is not None:
        releve.append(i)
    return bon


BASE_MCP = {"id": "cobaye", "nom": "Cobaye", "type": "mcp"}


# ============================================================================
print("— A. il n'importe rien : la Règle 2 tenue par la preuve, pas par la "
      "promesse —")
# ============================================================================
# On lit TOUT ce que `tests/mods/` contient, y compris `casse/` qui lève à la
# construction et `muet/` qui refuse de démarrer. Si la lecture d'un manifeste
# exécutait quoi que ce soit du mod, ces deux-là le diraient bruyamment.
_avant = set(sys.modules)
_manifestes = {}
for _chemin in sorted(MODS.rglob("manifeste.json")):
    _manifestes[_chemin.parent.name] = mf.lire(_chemin)
_apres = set(sys.modules)
_nouveaux = _apres - _avant

cas("les neuf mods factices ont bien été LUS (sinon le critère suivant est vide)",
    len(_manifestes) >= 9, detail=f"{len(_manifestes)} manifeste(s)")

# Le registre nomme les modules qu'il charge « _mod_<espace>_<id> » : c'est la
# signature qu'on traque. On traque aussi les noms nus des mods, au cas où un
# jour quelqu'un chargerait sans préfixer.
_noms_nus = {"mod", "horodateur", "poste", "playwright", "tordu", "muet",
             "casse", "exigeant", "ailleurs", "factice", "intrus"}
_intrus = sorted(n for n in _nouveaux
                 if n.startswith("_mod_") or n in _noms_nus)
cas("lire tous les manifestes n'introduit AUCUN module de mod dans sys.modules",
    not _intrus,
    detail=f"entrés : {_intrus} — au moment où le chargeur sait, le mod a déjà "
           "tourné")

cas("… y compris celui qui lève à la construction : son manifeste se lit quand "
    "même",
    _manifestes["casse"].valide and _manifestes["casse"].id == "casse")
cas("… et celui qui refuse de démarrer : refuser de démarrer se découvre APRÈS",
    _manifestes["muet"].valide and _manifestes["muet"].id == "muet")

# Garde structurelle : le seul cas où relire la source se justifie, parce que
# c'est une PROPRIÉTÉ D'ABSENCE et qu'aucun appel ne peut la prouver.
_src = inspect.getsource(mf)
cas("le lecteur de manifeste ne connaît aucun moyen d'importer",
    "importlib" not in _src and "__import__" not in _src
    and "exec(" not in _src and "eval(" not in _src,
    detail="une seule ligne d'import suffirait à rouvrir la Règle 2")

# Le fichier isolé (§ 6.1) est toléré, mais il n'a pas de manifeste sur le
# disque : il n'obtient donc AUCUN droit. C'est le prix de la simplicité.
_horo = mf.lire(MODS / "MCP" / "horodateur.py" / "manifeste.json")
cas("un fichier isolé n'a pas de manifeste, donc aucun droit — et ça se dit",
    not _horo.valide and _horo.droits == [] and bool(_horo.erreurs))


# ============================================================================
print()
print("— B. une erreur PAR CLAUSE : les douze défauts de MCP/tordu, nommés —")
# ============================================================================
tordu = _manifestes["tordu"]
_vus = []

cas("un manifeste fautif n'est jamais valide", tordu.valide, False)
dit("un id qui n'est pas un préfixe sûr est nommé", tordu,
    "« id » invalide", releve=_vus)
dit("un type hors des trois connus est nommé", tordu,
    "« type » doit valoir", releve=_vus)
dit("« dependances » qui n'est pas une liste est nommé", tordu,
    "« dependances »", "liste", releve=_vus)
dit("un genre PÉRIMÉ est refusé, pas aliasé, et le message dit par quoi", tordu,
    "droits[0]", "document", "fichier", releve=_vus)
dit("un droit déclaré deux fois est nommé — deux cases pour un seul réglage",
    tordu, "droits[1]", "deux fois", releve=_vus)
dit("un risque inconnu est nommé", tordu,
    "droits[2]", "risque inconnu", releve=_vus)
dit("un droit sans libellé est nommé — c'est ce que l'utilisateur lira", tordu,
    "droits[2]", "libelle", releve=_vus)
dit("un droit sans clé est nommé — sans clé, rien ne se règle", tordu,
    "droits[3]", "cle", releve=_vus)
dit("un type de champ que le corps ne sait pas rendre est nommé", tordu,
    "config[0]", "type inconnu", releve=_vus)
dit("un « choix » sans options est nommé — un réglage qui ne se règle pas",
    tordu, "config[1]", "options", releve=_vus)
dit("une clé de configuration déclarée deux fois est nommée", tordu,
    "config[2]", "deux fois", releve=_vus)
dit("un régime hors de la table exhaustive est nommé", tordu,
    "config[3]", "régime inconnu", releve=_vus)

cas("les douze clauses sont douze messages DISTINCTS, pas douze fois le même",
    len(set(_vus)) == 12,
    detail=f"{len(set(_vus))} message(s) distinct(s) sur {len(_vus)} repérés")
cas("… et le validateur ne s'est pas arrêté au premier défaut",
    len(tordu.erreurs) >= 12, detail=f"{len(tordu.erreurs)} erreur(s)")


# ============================================================================
print()
print("— C. fail-safe : un manifeste qu'on ne comprend pas n'est pas un "
      "manifeste vide —")
# ============================================================================
absent = mf.lire(MODS / "MCP" / "ce_dossier_nexiste_pas" / "manifeste.json")
cas("un manifeste absent rend un objet porteur d'erreurs, pas une exception",
    isinstance(absent, mf.Manifeste) and not absent.valide)
dit("… et il sait dire qu'il est absent", absent, "aucun manifeste")
cas("… et il ne se laisse pas prendre pour un mod sans droits",
    absent.id == "" and absent.droits == [])

illisible = depuis_octets(b"{ceci n'est pas du JSON, et alors ?")
cas("un JSON illisible ne remonte pas en exception jusqu'à la session",
    isinstance(illisible, mf.Manifeste) and not illisible.valide)
dit("… et il dit que c'est le JSON qui pèche", illisible, "JSON illisible")

pas_un_objet = depuis_octets(b'["poste", "playwright"]')
cas("un JSON qui n'est pas un objet est refusé", pas_un_objet.valide, False)
dit("… en disant ce qu'on attendait", pas_un_objet, "objet")

# Le manifeste est lu en UTF-8. Un fichier écrit dans l'encodage local du poste
# (cp1252 sur Windows) est un cas ORDINAIRE, pas une malveillance : il doit
# griser le mod avec un motif, jamais casser le démarrage.
mal_encode = depuis_octets('{"id": "cafe", "nom": "Café", "type": "mcp"}'
                           .encode("cp1252"))
cas("un manifeste mal encodé grise le mod, il ne fait pas tomber le registre",
    isinstance(mal_encode, mf.Manifeste) and not mal_encode.valide)
dit("… et il dit que c'est l'encodage", mal_encode, "encodage")

flou = depuis({**BASE_MCP, "droits": [
    {"cle": "agir", "libelle": "Agir", "risque": "pulvérisation"}]})
egal("un risque ILLISIBLE retombe sur le plus protecteur, jamais sur lecture",
     flou.droits[0].risque, ct.DESTRUCTION)
dit("… et il ne le fait pas en silence", flou, "risque inconnu")

omis = depuis({**BASE_MCP, "droits": [{"cle": "agir", "libelle": "Agir"}]})
egal("un risque OMIS vaut le défaut de NOTRE catalogue (§ 3.3), pas lecture",
     omis.droits[0].risque, ct.RISQUE_CATALOGUE_DEFAUT)
egal("… et le défaut de catalogue, c'est bien le plus protecteur",
     ct.RISQUE_CATALOGUE_DEFAUT, ct.DESTRUCTION)

genre_flou = depuis({**BASE_MCP, "droits": [
    {"cle": "a", "libelle": "A", "genre": "hologramme", "risque": "lecture"}]})
egal("un genre inconnu retombe sur « aucun » — on ne devine pas ce qui remonte",
     genre_flou.droits[0].genre, ct.AUCUN)
dit("… et il est nommé", genre_flou, "genre inconnu")

cas("erreurs non vides ⇒ jamais valide",
    all(not m.valide for m in (absent, illisible, pas_un_objet, mal_encode,
                               tordu, flou, genre_flou)))
cas("un manifeste sain, lui, est valide — la garde ne refuse pas tout le monde",
    _manifestes["poste"].valide and _manifestes["playwright"].valide
    and _manifestes["factice"].valide)

# `strict=True` est une OPTION d'appelant, pas le comportement par défaut : le
# registre, lui, veut un objet grisable et non une exception à rattraper.
_leve = False
try:
    mf.lire(MODS / "MCP" / "tordu" / "manifeste.json", strict=True)
except ValueError:
    _leve = True
cas("le mode strict lève — mais il faut le demander", _leve)


# ============================================================================
print()
print("— D. compatible() : qui est grisé, et avec quel motif —")
# ============================================================================
ailleurs = _manifestes["ailleurs"]
_ok, _motif = ailleurs.compatible("2.0", "win32")
cas("une plateforme étrangère grise le mod", _ok, False)
cas("… avec un motif qui nomme la plateforme attendue ET celle du poste",
    "haiku-os" in _motif and "win32" in _motif, detail=_motif)
cas("… et le même mod passe sur SA plateforme",
    ailleurs.compatible("2.0", "haiku-os")[0])
cas("un mod sans liste de plateformes passe partout",
    _manifestes["poste"].compatible("2.0", "haiku-os")[0],
    detail="une liste vide n'est pas une liste blanche à un élément")

_ok, _motif = tordu.compatible("2.0", "win32")
cas("un corps trop ancien pour le mod le grise", _ok, False)
cas("… avec un motif qui donne les deux versions",
    "9.0" in _motif and "2.0" in _motif, detail=_motif)


def _exige(minimum):
    return mf.Manifeste(id="cobaye", nom="Cobaye", type="mcp",
                        corps_minimum=minimum)


cas("2.10 est PLUS RÉCENT que 2.9 — le tri lexical dirait l'inverse",
    _exige("2.10").compatible("2.9")[0], False)
cas("… et le corps en 2.10 accepte un mod qui exige 2.9",
    _exige("2.9").compatible("2.10")[0])
cas("un corps exactement à la version exigée passe",
    _exige("2.0").compatible("2.0")[0])
cas("« 2 » et « 2.0.0 » désignent la même version",
    _exige("2").compatible("2.0.0")[0] and _exige("2.0.0").compatible("2")[0])
cas("une exigence non déclarée n'exige rien", _exige("0").compatible("0")[0])


# ============================================================================
print()
print("— E. genres_produits() : une ligne de politique par genre RÉELLEMENT "
      "produit —")
# ============================================================================
poste = _manifestes["poste"]
egal("MCP/poste produit du texte et de l'image, et rien d'autre",
     poste.genres_produits(), (ct.TEXTE, ct.IMAGE))
cas("« aucun » n'est pas un genre produit — il n'ouvre aucune ligne",
    ct.AUCUN not in poste.genres_produits(),
    detail="quatre des six droits de poste portent « aucun »")
cas("aucune ligne « fichier » pour un MCP qui n'en produit pas — ce serait une "
    "protection imaginaire",
    ct.FICHIER not in poste.genres_produits())
egal("un serveur adopté déduit ses genres du même endroit",
     _manifestes["playwright"].genres_produits(), (ct.IMAGE,))

mixte = depuis({**BASE_MCP, "droits": [
    {"cle": "a", "libelle": "A", "genre": "image", "risque": "lecture"},
    {"cle": "b", "libelle": "B", "genre": "texte", "risque": "lecture"},
    {"cle": "c", "libelle": "C", "genre": "image", "risque": "lecture"},
    {"cle": "d", "libelle": "D", "genre": "aucun", "risque": "lecture"},
    {"cle": "e", "libelle": "E", "genre": "fichier", "risque": "lecture"}]})
egal("les genres sont dédoublonnés et gardent l'ordre de déclaration",
     mixte.genres_produits(), (ct.IMAGE, ct.TEXTE, ct.FICHIER))
egal("un genre périmé n'ouvre pas de ligne par la bande",
     tordu.genres_produits(), ())
cas("les genres se lisent au MANIFESTE, sans que rien du mod n'ait tourné",
    not [n for n in set(sys.modules) - _avant if n.startswith("_mod_")])


# ============================================================================
print()
print("— F. ligne_de_commande() : ce qui rend un serveur ADOPTÉ paramétrable —")
# ============================================================================
pw = _manifestes["playwright"]
BASE = ["npx", "@playwright/mcp@latest", "--isolated"]
egal("la commande de base est celle du manifeste", pw.commande, BASE)

egal("un booléen VRAI ajoute son drapeau, seul et sans valeur",
     pw.ligne_de_commande({"headless": True}), BASE + ["--headless"])
egal("un booléen FAUX n'ajoute rien — surtout pas « --headless False »",
     pw.ligne_de_commande({"headless": False}), BASE)
egal("une valeur vide n'ajoute rien — un champ laissé vide n'est pas un choix",
     pw.ligne_de_commande({"headless": False, "viewport": ""}), BASE)
egal("une valeur texte ajoute « --drapeau valeur », dans cet ordre",
     pw.ligne_de_commande({"headless": False, "viewport": "1280,720"}),
     BASE + ["--viewport-size", "1280,720"])
egal("le défaut déclaré s'applique quand rien n'est réglé",
     pw.ligne_de_commande({}), BASE + ["--headless"])
egal("l'ordre de la commande de base est préservé, le paramétrage vient après",
     pw.ligne_de_commande({"profil": "C:/profils/pw", "headless": True,
                           "viewport": "1280,720"}),
     BASE + ["--user-data-dir", "C:/profils/pw", "--headless",
             "--viewport-size", "1280,720"])
cas("la commande d'origine n'est pas mutée par un appel",
    pw.commande == BASE, detail=f"devenue {pw.commande!r}")

sans_vers = depuis({
    "id": "adopte", "nom": "Adopté", "type": "mcp-externe",
    "commande": ["npx", "quelque-chose"],
    "config": [{"cle": "profil", "type": "dossier", "libelle": "Profil"}]})
dit("un champ de serveur adopté SANS « vers » est refusé : il s'afficherait et "
    "n'agirait pas", sans_vers, "config[0]", "vers")

sans_commande = depuis({"id": "adopte", "nom": "Adopté", "type": "mcp-externe"})
dit("un serveur adopté sans « commande » est refusé — il n'y a rien à monter",
    sans_commande, "commande")

mcp_avec_commande = depuis({**BASE_MCP, "commande": ["npx", "rien"]})
dit("un mcp maison qui déclare une « commande » est refusé — ce n'en est pas un",
    mcp_avec_commande, "commande", "mcp-externe")

maison_sans_vers = depuis({**BASE_MCP, "config": [
    {"cle": "profil", "type": "dossier", "libelle": "Profil",
     "regime": "redemarrage"}]})
cas("… mais un mod MAISON n'a pas besoin de « vers » : son code lit sa config",
    maison_sans_vers.valide, detail=str(maison_sans_vers.erreurs))
egal("… et un mod maison ne fabrique aucune ligne de commande",
     maison_sans_vers.ligne_de_commande({"profil": "C:/x"}), [])


# ============================================================================
print()
print("— G. le type gouverne l'espace : se tromper, c'est écrire chez le "
      "voisin —")
# ============================================================================
egal("« mcp » écrit sous mcp.*", poste.espace, "mcp")
egal("« mcp-externe » écrit sous mcp.* — adopté ne veut pas dire à part",
     pw.espace, "mcp")
egal("« ai » écrit sous ai.*", _manifestes["factice"].espace, "ai")
cas("seul « mcp-externe » est externe", pw.externe)
cas("… un mcp maison ne l'est pas", poste.externe, False)
cas("… un connecteur non plus", _manifestes["factice"].externe, False)
egal("c'est le TYPE qui décide, pas le dossier : un « mcp » posé chez les "
     "connecteurs écrit quand même sous mcp.*",
     _manifestes["intrus"].espace, "mcp")
egal("le chemin de configuration d'un mod tient en trois segments",
     f"{poste.espace}.{poste.id}.config", "mcp.poste.config")
cas("les trois types sont exactement ceux du § 6.2",
    set(mf.TYPES) == {"mcp", "mcp-externe", "ai"}, detail=str(mf.TYPES))


# ============================================================================
print()
print("— H. l'id est un préfixe de configuration, pas un texte libre —")
# ============================================================================
def _avec_id(valeur):
    return depuis({"id": valeur, "nom": "Cobaye", "type": "mcp"})


cas("un id en minuscules avec chiffres et soulignés passe",
    _avec_id("poste_2").valide)
cas("32 caractères passent — la borne haute est atteignable",
    _avec_id("a" * 32).valide)

cas("une MAJUSCULE est refusée : deux ids qui ne diffèrent que par la casse "
    "donneraient deux blocs de config pour un seul mod",
    _avec_id("Poste").valide, False)
cas("un TIRET est refusé : il n'est pas un caractère d'identifiant Python et "
    "sépare mal des clés de configuration",
    _avec_id("mon-mod").valide, False)
cas("un POINT est refusé : « mon.mod » ouvrirait le chemin mcp.mon.mod.config, "
    "donc un réglage chez le voisin « mon »",
    _avec_id("mon.mod").valide, False)
cas("un id VIDE est refusé : sans préfixe, la config d'un mod se mêle à celle "
    "du corps",
    _avec_id("").valide, False)
cas("33 caractères sont refusés", _avec_id("a" * 33).valide, False)
cas("un id qui commence par un chiffre est refusé",
    _avec_id("2poste").valide, False)
cas("une ESPACE est refusée", _avec_id("mon mod").valide, False)

dit("un id vide se plaint d'être manquant, pas d'être invalide",
    _avec_id(""), "« id » manquant")
dit("un id malformé dit POURQUOI la forme est contrainte",
    _avec_id("mon.mod"), "« id » invalide", "préfixe")


# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
