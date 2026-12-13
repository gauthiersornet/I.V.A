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
"""Le socle mis à l'épreuve des entrées LAIDES — celles d'un vrai poste.

Les quatre bancs de l'étape 1 éprouvent le socle sur ce qu'il attend : un
manifeste bien formé, une configuration plate telle qu'on l'a écrite, un mod
qui rend une liste d'objets. Celui-ci l'éprouve sur ce qu'il REÇOIT. La
différence n'est pas de style : aucun des défauts consignés ici n'était
visible depuis une entrée propre, et tous se produisent sur un poste ordinaire
sans que personne ait rien fait de mal.

**Ce qu'un poste Windows produit tout seul.** Un `config.json` rouvert au
Bloc-notes, ou réécrit par une redirection PowerShell, revient avec une marque
d'ordre d'octets en tête. C'est de l'UTF-8 valide. Le lire en `utf-8` strict
faisait échouer le démarrage sur « Unexpected UTF-8 BOM », et le même geste
grisait un mod dont le manifeste était irréprochable. Refuser de démarrer est
la bonne réaction devant un fichier corrompu ; encore faut-il que le fichier le
soit. Cette famille éprouve la frontière entre les deux : le BOM passe, le JSON
tronqué ne passe pas, et chacun se voit dire lequel il est.

**Reconnaître un arbre d'un fichier plat.** La détection « déjà migrée »
reposait sur la seule présence d'une clé nommée `core`, `ai` ou `mcp`. Une
configuration plate qui en porte une — un `"core"` oublié, une clé maison — se
voyait donc déclarer en forme, rendue telle quelle, et les quatre-vingts
réglages voisins disparaissaient sans une ligne de journal. C'est mot pour mot
le sinistre que le § 11.4 décrit : l'application repart aux défauts, et le
premier enregistrement écrase l'original. La famille suivante éprouve donc les
DEUX sens — un vrai arbre n'est pas retouché, un faux ne se fait pas passer
pour tel — et elle le fait sur les trois configurations réelles de `archive/`,
parce qu'une migration qui marche sur un exemple ne prouve rien.

**Un chemin qui n'est pas chez nous ne le devient pas.** `_relativiser()`
cherchait un segment nommé `VocalAgent` dans le chemin. Une copie sur un
partage réseau, une sauvegarde sur un autre disque, portent ce segment sans
être notre installation — et le réglage se retrouvait pointé sur la machine
locale, silencieusement. Le commentaire du code disait pourtant avoir corrigé
exactement ce défaut pour `D:\\modeles\\whisper-large` ; il était revenu par la
porte du nom.

**Un arbre abîmé ne fait pas lever le socle.** Trois fonctions traversaient
l'arbre en supposant que chaque étage est un objet : écrire une valeur,
construire l'instantané d'un module, vérifier au démarrage. Un `mcp.poste`
valant `true` — ce qu'un fichier écrit à la main produit sans peine — les
faisait toutes trois lever. La conséquence n'était pas locale : l'exception
remontait de `Registre.activer()`, qui promet pourtant qu'un mod tombe SEUL, et
elle supprimait `verifier()` au moment précis où il avait quelque chose à dire.

**Un mod mal écrit tombe seul, y compris outil par outil.** `outils()`
n'attrapait qu'un `ValueError`. Un outil dont le `nom` n'était pas une chaîne
levait un `AttributeError` au préfixage, hors de toute portée de rattrapage : le
catalogue entier tombait, y compris `utilisateur.demander`, et le modèle se
retrouvait sans le moindre outil à cause d'un voisin. Dans la même famille, des
`droits` déclarés `"voir_ecran"` au lieu de `["voir_ecran"]` se lisaient
caractère par caractère — dix droits inconnus, et le vrai jamais vérifié.

**Le nom d'un fichier isolé EST son identifiant.** Il ne passait par aucune
validation, alors qu'un identifiant de manifeste en subit une stricte pour une
raison précise : il sert de préfixe de configuration. `MCP/mon.outil.py`
obtenait donc l'identifiant `mon.outil`, et son activation écrivait dans
`mcp.mon.outil.actif` — c'est-à-dire dans la section d'un module `mon`. La même
porte de service donnait au fichier isolé pour racine son DOSSIER : le jour où
quelqu'un dépose un `MCP/__init__.py`, tous les fichiers isolés du dossier
chargeaient ce fichier-là au lieu du leur.

    python tests/etape1_entrees_laides.py
"""
import json
import logging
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


from core import config as cf
from core import contrats as ct
from core import manifeste as mf
from core import registre as rg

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


def leve(fn):
    """Rend le type d'exception levée, ou "" si l'appel a abouti."""
    try:
        fn()
        return ""
    except Exception as ex:                                   # noqa: BLE001
        return f"{type(ex).__name__} — {ex}"


class Muet(logging.Handler):
    """Retient ce que le socle DIT, sans le déverser dans le fil du banc."""

    def __init__(self):
        super().__init__()
        self.lignes = []

    def emit(self, record):
        try:
            self.lignes.append(record.getMessage())
        except Exception:                                     # noqa: BLE001
            self.lignes.append(str(record.msg))

    def contient(self, *mots):
        return any(all(m in ligne for m in mots) for ligne in self.lignes)


_journal = Muet()
for _nom in ("core.config", "core.registre"):
    _log = logging.getLogger(_nom)
    _log.handlers = [_journal]
    _log.propagate = False
    _log.setLevel(logging.INFO)

RACINE = Path(__file__).resolve().parent.parent
# SOUS `Arc/` depuis que le prototype y a été rassemblé — voir etape1_config.
ARCHIVE = RACINE / "Arc" / "archive"
TMP = Path(tempfile.mkdtemp(prefix="etape1_laides_"))


def ecrire(chemin: Path, contenu, encodage="utf-8") -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(contenu, bytes):
        chemin.write_bytes(contenu)
    else:
        chemin.write_text(contenu, encoding=encodage)
    return chemin


CORPS_MOD = """
from core import contrats as ct


class Mod(ct.ServiceMCP):
    def outils(self):
        return {outils}

    def appeler(self, nom, arguments):
        return ct.Resultat(texte="fait")
"""


def deposer_mod(dossier: Path, ident: str, outils: str = "[]",
                manifeste: dict = None) -> Path:
    d = dossier / ident
    d.mkdir(parents=True, exist_ok=True)
    ecrire(d / "manifeste.json", json.dumps(
        manifeste or {"id": ident, "nom": ident, "type": "mcp",
                      "corps_minimum": "2.0"}, ensure_ascii=False))
    ecrire(d / "mod.py", CORPS_MOD.format(outils=outils))
    return d


# ===========================================================================
print("— Ce qu'un poste Windows produit tout seul : la marque d'ordre d'octets —")

_bom = ecrire(TMP / "bom" / "config.json",
              b"\xef\xbb\xbf" + json.dumps({"silence_ms": 1234}).encode("utf-8"))
_erreur = leve(lambda: cf.charger(_bom))
cas("un config.json enregistré par le Bloc-notes DÉMARRE : la marque d'ordre "
    "d'octets est de l'UTF-8, et refuser de la lire arrêtait le poste sur un "
    "motif que personne ne peut relier à un geste",
    not _erreur, detail=_erreur)
egal("…et le réglage qu'il porte est bien celui qu'on relit",
     cf.charger(_bom).lire("core.silence_ms"), 1234)

_mbom = ecrire(TMP / "modbom" / "manifeste.json",
               b"\xef\xbb\xbf" + json.dumps(
                   {"id": "bom", "nom": "Bom", "type": "mcp"}).encode("utf-8"))
_m = mf.lire(_mbom)
cas("un manifeste porteur de la même marque n'est pas grisé pour autant — "
    "sinon l'auteur du mod cherche une faute de JSON qui n'existe pas",
    _m.valide, detail=f"{_m.erreurs}")

_cp1252 = ecrire(TMP / "modlatin" / "manifeste.json",
                 '{"id":"latin","nom":"Fenêtre","type":"mcp"}'.encode("cp1252"))
_m = mf.lire(_cp1252)
cas("un manifeste écrit dans l'encodage local du poste, LUI, est grisé — et "
    "le motif nomme l'encodage plutôt que d'accuser le JSON",
    not _m.valide and "UTF-8" in " ".join(_m.erreurs), detail=f"{_m.erreurs}")

# ---------------------------------------------------------------------------
print()
print("— …et ce qui reste illisible le reste, en disant quoi —")

for _nom, _octets, _doit_dire in (
        ("vide", b"", "line 1"),
        ("tronque", b'{"silence_ms": 1,', "line 1"),
        ("liste", b"[]", "objet"),
        ("texte", b'"bonjour"', "objet"),
        ("nul", b"null", "objet")):
    _f = ecrire(TMP / "casse" / f"{_nom}.json", _octets)
    _e = leve(lambda f=_f: cf.charger(f))
    cas(f"un config.json {_nom} arrête le démarrage plutôt que de repartir "
        f"aux défauts — repartir aux défauts perd le réglage ET l'écrase au "
        f"premier enregistrement",
        "ConfigIllisible" in _e, detail=_e or "aucune exception")
    cas(f"…et le motif du {_nom} DIT ce qui cloche", _doit_dire in _e,
        detail=_e)

_profond = ecrire(TMP / "casse" / "profond.json",
                  b'{"a":' * 20000 + b"1" + b"}" * 20000)
_e = leve(lambda: cf.charger(_profond))
cas("un JSON imbriqué au-delà de la pile rend une ConfigIllisible, pas une "
    "RecursionError nue : celle-ci remontait jusqu'au lancement en parlant de "
    "profondeur de récursion, sans jamais nommer le fichier à ouvrir",
    "ConfigIllisible" in _e and "profond.json" in _e, detail=_e)

_doublon = ecrire(TMP / "casse" / "doublon.json",
                  b'{"silence_ms": 100, "silence_ms": 999}')
egal("une clé écrite deux fois se lit une fois — la dernière, comme JSON le "
     "prescrit ; ce n'est pas une panne et le poste démarre",
     cf.charger(_doublon).lire("core.silence_ms"), 999)

_absent = TMP / "casse" / "jamais_ecrit.json"
cas("un fichier ABSENT n'est pas une panne : c'est un premier démarrage",
    not leve(lambda: cf.charger(_absent)))

# ===========================================================================
print()
print("— Les trois configurations RÉELLES de l'archive —")

_reelles = ("voice_agent.config.json", "voice_agent.config.example.json",
            "voice_agent.config.json.bak-cIA")
for _nom in _reelles:
    _src = ARCHIVE / _nom
    if not _src.is_file():
        cas(f"{_nom} est présent dans archive/", False, detail="absent")
        continue
    _plat = json.loads(_src.read_text(encoding="utf-8-sig"))
    _e = leve(lambda p=_plat: cf.migrer(p, RACINE))
    cas(f"{_nom} se migre sans lever", not _e, detail=_e)
    _arbre, _faits, _erreurs = cf.migrer(_plat, RACINE)
    cas(f"…et sans erreur : une erreur ici arrêterait le poste", _erreurs == [],
        detail=f"{_erreurs}")
    _cfg = cf.Config(_arbre, racine=RACINE)
    _plaintes = cf.verifier(_cfg)
    cas(f"…l'arbre obtenu est EXPLOITABLE : verifier() n'a rien à redire",
        _plaintes == [], detail=f"{_plaintes[:3]}")
    egal(f"…et les trois espaces de noms y sont", set(_arbre),
         {"core", "ai", "mcp"})
    _a2 = cf.migrer(_arbre, RACINE)[0]
    _a3 = cf.migrer(_a2, RACINE)[0]
    cas(f"{_nom} : migrer est IDEMPOTENT au deuxième ET au troisième passage — "
        "sinon chaque démarrage déplace un peu le fichier",
        _a2 == _arbre and _a3 == _arbre)

_plat = json.loads((ARCHIVE / "voice_agent.config.json").read_text(
    encoding="utf-8-sig"))
_arbre, _faits, _ = cf.migrer(_plat, RACINE)
_dit = " | ".join(_faits)
_perdues = [c for c in _plat
            if c not in cf.CLES_PLATES and c not in _dit]
cas("aucune clé du fichier vivant ne disparaît sans qu'une ligne la nomme — "
    "un silence se lit comme un oubli, pas comme un rejet",
    _perdues == [], detail=f"{_perdues}")

for _cle in ("local_api_base", "local_api_model"):
    cas(f"« {_cle} » est VRAIMENT traduit, pas seulement rangé parmi les clés "
        f"connues : le classer sans le traduire le faisait disparaître du "
        f"fichier sans qu'aucune ligne le dise",
        _cle in {a for t in cf.CLES_AI.values() for a in t})
_vieux = cf.migrer({"local_api_base": "http://vieux:8080/v1",
                    "local_api_model": "qwen3"})[0]
egal("…et sa valeur atterrit bien chez le connecteur local",
     _vieux["ai"]["local"]["config"],
     {"url": "http://vieux:8080/v1", "modele": "qwen3"})
_deux = cf.migrer({"local_api_base": "http://vieux", "llm_api_base": "http://neuf"})[0]
egal("…quand les DEUX noms coexistent, c'est le récent qui l'emporte",
     _deux["ai"]["local"]["config"]["url"], "http://neuf")

# ---------------------------------------------------------------------------
print()
print("— Un aller-retour disque sur le fichier VIVANT —")

_copie = TMP / "vivant" / "voice_agent.config.json"
ecrire(_copie, (ARCHIVE / "voice_agent.config.json").read_bytes())
_c = cf.charger(_copie, racine=RACINE)
cf.enregistrer(_c, _copie)
_bak = _copie.with_suffix(_copie.suffix + ".bak")
cas("l'original est mis de côté AVANT la première réécriture", _bak.exists())
cas("…et la sauvegarde est bien l'ORIGINAL, à l'octet près",
    _bak.read_bytes() == (ARCHIVE / "voice_agent.config.json").read_bytes())
_c2 = cf.charger(_copie, racine=RACINE)
cas("…et le fichier réécrit se relit à l'identique : un démarrage de plus ne "
    "doit rien déplacer", _c2.arbre == _c.arbre)
egal("le droit que l'utilisateur avait REFUSÉ le reste après l'aller-retour",
     _c2.droit("mcp", "poste", "taper_touches"), ct.INTERDIT)
egal("…et celui qu'il avait accordé aussi",
     _c2.droit("mcp", "poste", "taper_texte"), ct.AUTORISE)

# ===========================================================================
print()
print("— Reconnaître un ARBRE d'un fichier plat qui lui ressemble —")

# LE CHEMIN SE DÉRIVE DE LA RACINE, il ne s'écrit pas. Ce banc vérifie qu'un
# chemin ABSOLU sous la racine se range en relatif ; un disque écrit en dur ne
# le vérifiait que sur le poste où il avait été tapé, et rougissait partout
# ailleurs — sur un défaut du banc, pas du code.
_piege = {"core": 3, "silence_ms": 1200,
          "agent_workdir": str(RACINE / "ws")}
_arbre_p, _faits_p, _err_p = cf.migrer(_piege, RACINE)
egal("une configuration PLATE qui porte par hasard une clé « core » est tout "
     "de même migrée : la tenir pour déjà en forme jetait les quatre-vingts "
     "réglages voisins sans une ligne de journal",
     _arbre_p.get("core", {}).get("silence_ms"), 1200)
egal("…le renommage y a bien eu lieu",
     _arbre_p["core"]["workspace"], "ws")
cas("…et la clé intruse est NOMMÉE parmi ce qu'on n'a pas su traduire",
    any("core" in f and "non traduites" in f for f in _faits_p),
    detail=f"{_faits_p}")

_piege2 = {"mcp": "oui", "capture_mode": "fenetre"}
egal("le piège vaut pour les trois noms d'espace, pas seulement « core »",
     cf.migrer(_piege2, RACINE)[0]["core"]["capture_mode"], "fenetre")

_vrai_arbre = {"core": {"capture_mode": "plein"}, "ai": {"actif": "claude"},
               "mcp": {"poste": {"actif": True}}}
_r, _rf, _re = cf.migrer(_vrai_arbre, RACINE)
cas("un VRAI arbre, lui, n'est pas retouché — le remigrer perdrait ce que la "
    "forme d'arbre exprime et que la forme plate ne sait pas dire",
    _r == _vrai_arbre and _rf == [] and _re == [])

_mixte = {"core": {"capture_mode": "plein"}, "silence_ms": 999}
_rm = cf.migrer(_mixte, RACINE)[0]
cas("un fichier à demi migré — un arbre ET des clés plates — est migré, et "
    "rien n'y est perdu des deux côtés",
    _rm["core"].get("silence_ms") == 999
    and any("core" in f for f in cf.migrer(_mixte, RACINE)[1]),
    detail=f"{_rm.get('core', {}).get('silence_ms')}")

# ===========================================================================
print()
print("— Un chemin qui n'est pas chez nous ne le devient pas —")

egal("un chemin sous l'installation devient relatif : un exe déplacé démarre",
     cf._relativiser("V:\\VocalAgent\\models\\x", Path("V:/VocalAgent")),
     "models/x")
egal("…la casse de la lettre de lecteur n'y change rien",
     cf._relativiser("v:\\VocalAgent\\mes_voix", Path("V:/VocalAgent")),
     "mes_voix")
egal("…les séparateurs mélangés non plus",
     cf._relativiser("V:/VocalAgent\\models/x", Path("V:/VocalAgent")),
     "models/x")
egal("un chemin HORS de l'installation est CONSERVÉ tel quel",
     cf._relativiser("D:\\modeles\\whisper-large", Path("V:/VocalAgent")),
     "D:\\modeles\\whisper-large")
egal("une copie sur un PARTAGE RÉSEAU qui porte le nom « VocalAgent » n'est "
     "pas notre installation : la relativiser pointait le réglage sur la "
     "machine locale, et le modèle devenait introuvable en silence",
     cf._relativiser("\\\\serveur\\partage\\VocalAgent\\modeles\\w",
                     Path("V:/VocalAgent")),
     "\\\\serveur\\partage\\VocalAgent\\modeles\\w")
egal("…et une SAUVEGARDE sur un autre disque non plus, pour la même raison",
     cf._relativiser("D:\\archive\\VocalAgent\\models\\w", Path("V:/VocalAgent")),
     "D:\\archive\\VocalAgent\\models\\w")
egal("un chemin déjà relatif est seulement normalisé",
     cf._relativiser("models\\whisper", Path("V:/VocalAgent")), "models/whisper")
egal("une chaîne vide reste une chaîne vide, elle ne devient pas la racine",
     cf._relativiser("", Path("V:/VocalAgent")), "")
egal("« VocalAgent » deux fois dans le chemin : c'est la racine qui tranche, "
     "pas la première occurrence du nom",
     cf._relativiser("V:\\VocalAgent\\data\\VocalAgent\\models",
                     Path("V:/VocalAgent")),
     "data/VocalAgent/models")

_avec = cf.charger(ecrire(TMP / "chemins" / "config.json", json.dumps(
    {"whisper_path": str(RACINE / "models" / "w"),
     "piper_voice": "\\\\nas\\voix\\VocalAgent\\fr.onnx"})), racine=RACINE)
egal("charger() PASSE la racine à la migration — c'est le seul endroit du "
     "programme qui sache où l'installation se trouve",
     _avec.lire("core.whisper_path"), "models/w")
egal("…et le chemin réseau y survit intact",
     _avec.lire("core.piper_voice"), "\\\\nas\\voix\\VocalAgent\\fr.onnx")

# ===========================================================================
print()
print("— _version() : « 2.10 » vient après « 2.9 » —")

cas("2.10 est plus récent que 2.9 — une comparaison de chaînes dirait "
    "l'inverse et griserait un mod parfaitement compatible",
    mf._version("2.10") > mf._version("2.9"))
cas("un corps en 2.0 accepte un mod qui exige 2.0",
    mf.Manifeste(id="a", nom="a", type="mcp",
                 corps_minimum="2.0").compatible("2.0", "win32")[0])
cas("…et refuse celui qui exige 2.10, en le DISANT",
    "2.10" in mf.Manifeste(id="a", nom="a", type="mcp",
                           corps_minimum="2.10").compatible("2.0", "win32")[1])
egal("« 2.0 » et « 2.0.0 » désignent la même version",
     mf._version("2.0"), mf._version("2.0.0"))
egal("une version illisible vaut zéro, donc n'exclut personne : refuser un "
     "mod pour un numéro mal écrit serait plus grave que l'accepter",
     mf._version("abc"), (0, 0, 0))
egal("une version vide aussi", mf._version(""), (0, 0, 0))
cas("un quatrième composant est comparé, pas ignoré",
    mf._version("1.2.3.4") > mf._version("1.2.3"))

# ===========================================================================
print()
print("— Un arbre ABÎMÉ ne fait pas lever le socle —")

_c = cf.Config()
egal("lire() qui traverse une valeur au lieu d'un objet rend le défaut",
     _c.lire("core.presse.texte.ramassage.trop.loin", "DEF"), "DEF")
egal("…et lire() d'un chemin qui n'existe pas non plus",
     _c.lire("mcp.nexiste.pas.du.tout", "DEF"), "DEF")

_abime = cf.Config({"mcp": {"poste": True}})
_e = leve(lambda: _abime.ecrire("mcp.poste.actif", True))
cas("écrire à travers un nœud qui n'est pas un objet ne lève pas : "
    "l'exception remontait de Registre.activer(), qui promet pourtant qu'un "
    "mod tombe SEUL, et arrêtait la session entière", not _e, detail=_e)
egal("…la valeur voulue est bien posée", _abime.lire("mcp.poste.actif"), True)
cas("…et la branche refaite est DITE : s'en défaire en silence serait un "
    "effacement", _journal.contient("mcp.poste", "n'est pas une section"))

egal("config_module() sur un paramétrage illisible rend un instantané VIDE — "
     "lever ici faisait ranger le mod EN PANNE, c'est-à-dire « corrige ton "
     "code », alors que le fautif est le fichier de configuration",
     cf.Config({"mcp": {"p": {"config": 7}}}).config_module("mcp", "p"), {})
egal("…et un paramétrage absent rend un instantané vide, sans se plaindre",
     cf.Config().config_module("mcp", "jamais_vu"), {})

_plaintes = cf.verifier(cf.Config({"core": 3}))
cas("verifier() rend des PLAINTES quand core n'est pas un objet, il ne lève "
    "pas : lever supprimait le seul contrôle capable de dire que la "
    "configuration est perdue, au moment précis où elle l'est",
    _plaintes and "core" in _plaintes[0], detail=f"{_plaintes}")

egal("une TABLE de politiques illisible protège, pas seulement une valeur "
     "illisible : la traversée d'une chaîne échouait proprement et rendait "
     "« defaut », c'est-à-dire un CHOIX, indiscernable d'une table qu'on n'a "
     "pas su lire",
     cf.Config({"mcp": {"p": {"politiques": "confidentiel"}}}).politique(
         "mcp", "p", "texte"), cf.CONFIDENTIALISER)
egal("…une table ABSENTE, elle, vaut « defaut » : ne jamais l'avoir réglée "
     "n'est pas l'avoir mal réglée, et tout caviarder d'office serait un "
     "réglage que personne n'a demandé",
     cf.Config().politique("mcp", "jamais_vu", "texte"), cf.DEFAUT)
egal("…et une table lisible portant une valeur inconnue protège aussi",
     cf.Config({"mcp": {"p": {"politiques": {"texte": "hop"}}}}).politique(
         "mcp", "p", "texte"), cf.CONFIDENTIALISER)
egal("une table de droits illisible retombe sur « demander »",
     cf.Config({"mcp": {"p": {"droits": "autorise"}}}).droit(
         "mcp", "p", "voir_ecran"), ct.DEMANDER)

# ===========================================================================
print()
print("— La pièce ne prétend pas porter ce qu'elle n'a pas —")

cas("une image faite d'octets VIDES est refusée, pas tolérée : une capture "
    "ratée rend b\"\", et la laisser passer fabrique une pièce qui paraît "
    "avoir fonctionné et qui part vide au modèle",
    leve(lambda: ct.Piece(genre=ct.IMAGE, octets=b"")))
cas("un fichier fait d'octets vides est refusé de même",
    leve(lambda: ct.Piece(genre=ct.FICHIER, octets=b"", nom="rapport.pdf")))
cas("un texte VIDE, en revanche, est légitime : un presse-papier vide est un "
    "fait, pas une panne",
    not leve(lambda: ct.Piece(genre=ct.TEXTE, texte="")))
cas("un genre à None est refusé comme n'importe quel genre inconnu",
    leve(lambda: ct.Piece(genre=None, texte="a")))
cas("un genre en MAJUSCULES est refusé, pas normalisé : aliaser en douce "
    "rouvrirait la porte que GENRE_PERIME ferme",
    leve(lambda: ct.Piece(genre="TEXTE", texte="a")))

# ===========================================================================
print()
print("— Un outil mal déclaré tombe SEUL : le catalogue tient —")

_dos = TMP / "catalogue" / "MCP"
deposer_mod(_dos, "sain", '[{"nom": "ping", "risque": "lecture"}]')
deposer_mod(_dos, "anonyme", '[{"nom": 123, "risque": "lecture"}]')
deposer_mod(_dos, "informe", "[42]")
deposer_mod(_dos, "chaine", '[{"nom": "voir", "risque": "lecture", '
                            '"droits": "voir_ecran"}]',
            manifeste={"id": "chaine", "nom": "C", "type": "mcp",
                       "corps_minimum": "2.0",
                       "droits": [{"cle": "voir_ecran", "libelle": "Voir",
                                   "risque": "lecture", "genre": "image"}]})
_cfg = cf.Config({"mcp": {i: {"actif": True} for i in
                          ("sain", "anonyme", "informe", "chaine")}})
_reg = rg.Registre({"mcp": _dos}, _cfg, plateforme=sys.platform)
_reg.decouvrir()
_reg.activer_les_coches()
_e = leve(_reg.outils)
cas("un outil dont le « nom » n'est pas une chaîne ne fait pas tomber le "
    "catalogue : ne rattraper que ValueError laissait l'AttributeError du "
    "préfixage emporter jusqu'à utilisateur.demander", not _e, detail=_e)
_cat = _reg.outils()
_noms = [o["nom"] for o in _cat]
cas("…le corps est toujours au catalogue",
    "utilisateur.demander" in _noms, detail=f"{_noms}")
cas("…le mod SAIN y est toujours, entier", "sain.ping" in _noms,
    detail=f"{_noms}")
cas("…et l'outil anonyme, lui, n'y est pas",
    not [n for n in _noms if n.startswith("anonyme")], detail=f"{_noms}")
cas("un outil qui n'est même pas un objet est ignoré de la même façon",
    not [n for n in _noms if n.startswith("informe")], detail=f"{_noms}")

_e = leve(lambda: ct.normaliser_outil({"nom": "voir", "droits": "voir_ecran"}))
cas("des droits déclarés en CHAÎNE sont refusés : les laisser passer les "
    "faisait lire caractère par caractère, soit dix droits inconnus là où "
    "l'auteur en réclamait un — et le vrai droit jamais vérifié",
    "ValueError" in _e, detail=_e or "accepté")
cas("…et le motif dit qu'une liste est attendue", "LISTE" in _e, detail=_e)
cas("le mod qui a commis la faute n'entre pas au catalogue avec dix faux "
    "droits", not [n for n in _noms if n.startswith("chaine")],
    detail=f"{_noms}")
_e = leve(lambda: ct.normaliser_outil({"nom": "a", "droits": [None, 3]}))
cas("une liste de droits qui ne sont pas des clés est refusée aussi",
    "ValueError" in _e, detail=_e or "accepté")
cas("un outil déclaré par autre chose qu'un objet rend un ValueError, que le "
    "registre sait rattraper, et non un TypeError qui le traverse",
    "ValueError" in leve(lambda: ct.normaliser_outil(42)))

_reste = [i for i, (etat, _) in _reg.etats().items() if etat == rg.ACTIF]
cas("les mods fautifs restent ACTIFS : leur défaut est dans un outil, pas "
    "dans leur démarrage, et les griser entiers dirait la mauvaise chose",
    "sain" in _reste, detail=f"{_reste}")

# ===========================================================================
print()
print("— Le fichier isolé : son nom EST son identifiant —")

_iso = TMP / "isoles" / "MCP"
_iso.mkdir(parents=True)
ecrire(_iso / "horodateur.py",
       CORPS_MOD.format(outils='[{"nom": "maintenant", "risque": "lecture"}]'))
ecrire(_iso / "compteur.py",
       CORPS_MOD.format(outils='[{"nom": "compter", "risque": "lecture"}]'))
ecrire(_iso / "__init__.py", "")
for _nom in ("mon.outil.py", "Poste.py", "mon-outil.py", "2horloge.py"):
    ecrire(_iso / _nom, CORPS_MOD.format(outils="[]"))

_cfg = cf.Config({"mcp": {"horodateur": {"actif": True},
                          "compteur": {"actif": True}}})
_reg = rg.Registre({"mcp": _iso}, _cfg, plateforme=sys.platform)
_reg.decouvrir()
_reg.activer_les_coches()
_noms = [o["nom"] for o in _reg.outils()]
cas("un dossier qui porte un __init__.py n'empêche pas un fichier isolé de "
    "charger SON code : en cherchant l'entrée dans le DOSSIER, le chargeur "
    "donnait le même fichier à tous les mods isolés du dossier",
    "horodateur.maintenant" in _noms, detail=f"{_noms}")
cas("…et deux fichiers isolés voisins gardent chacun le sien : leur donner la "
    "même classe ferait répondre l'un sous le nom de l'autre",
    "compteur.compter" in _noms, detail=f"{_noms}")
egal("la racine d'un fichier isolé est LE FICHIER, pas son dossier",
     _reg.entrees["horodateur"].manifeste.racine, _iso / "horodateur.py")
egal("un fichier isolé n'obtient AUCUN droit — un mod qui en veut écrit un "
     "manifeste (Règle 2)", _reg.entrees["horodateur"].manifeste.droits, [])

_etats = _reg.etats()
for _nom, _cle in (("mon.outil.py", "mon.outil"), ("Poste.py", "Poste"),
                   ("mon-outil.py", "mon-outil"), ("2horloge.py", "2horloge")):
    cas(f"« {_nom} » n'entre pas au registre sous l'identifiant « {_cle} » : "
        f"le nom du fichier sert de préfixe de configuration, et un point y "
        f"ouvrirait un chemin chez le voisin",
        _cle not in _etats, detail=f"{sorted(_etats)}")
_grises = [(i, m) for i, (e, m) in _etats.items() if e == rg.GRISE]
cas("…ils sont GRISÉS sous le nom du fichier, là où l'utilisateur les a "
    "déposés : les faire disparaître ferait chercher dans l'onglet un mod "
    "qui n'y figure pas",
    {"mon.outil.py", "Poste.py", "mon-outil.py", "2horloge.py"}
    <= set(dict(_grises)), detail=f"{sorted(dict(_grises))}")
cas("…et le motif dit ce qu'un identifiant doit valoir",
    all("a-z" in m for _, m in _grises if _.endswith(".py")),
    detail=f"{_grises[:1]}")
cas("aucune section n'a été ouverte pour l'identifiant fautif",
    "mon" not in _cfg.arbre["mcp"], detail=f"{sorted(_cfg.arbre['mcp'])}")

# ===========================================================================
print()
print("— Le registre sur un dossier laid —")

_reg = rg.Registre({"mcp": TMP / "nexiste_pas"}, cf.Config(),
                   plateforme=sys.platform)
egal("un dossier de mods absent rend un registre vide, pas une panne",
     _reg.decouvrir(), [])
(TMP / "rien").mkdir()
egal("un dossier de mods vide aussi",
     rg.Registre({"mcp": TMP / "rien"}, cf.Config(),
                 plateforme=sys.platform).decouvrir(), [])

_laid = TMP / "laid" / "MCP"
(_laid / "manifeste_dossier" / "manifeste.json").mkdir(parents=True)
(_laid / "nu").mkdir(parents=True)
ecrire(_laid / "sans_classe.py", "VALEUR = 1\n")
ecrire(_laid / "explose.py", "raise RuntimeError('bonjour')\n")
ecrire(_laid / "notes.txt", "rien à voir")
ecrire(_laid / "_prive.py", "x = 1\n")
(_laid / "__pycache__").mkdir(parents=True)

_cfg = cf.Config({"mcp": {"sans_classe": {"actif": True},
                          "explose": {"actif": True}}})
_reg = rg.Registre({"mcp": _laid}, _cfg, plateforme=sys.platform)
_e = leve(_reg.decouvrir)
cas("la découverte ne lève sur aucun de ces cas : elle emporterait tous les "
    "mods du dossier pour un seul mal formé", not _e, detail=_e)
_etats = _reg.etats()
egal("un manifeste.json qui est un DOSSIER grise le mod",
     _etats.get("manifeste_dossier", ("absent", ""))[0], rg.GRISE)
egal("un dossier sans manifeste ET sans mod.py grise aussi",
     _etats.get("nu", ("absent", ""))[0], rg.GRISE)
cas("…et il DIT qu'il n'a pas trouvé de manifeste",
    "manifeste" in _etats.get("nu", ("", ""))[1],
    detail=f"{_etats.get('nu')}")
cas("un fichier .txt n'est pas un mod et ne produit aucune ligne grise à "
    "corriger", "notes.txt" not in _etats and "notes" not in _etats,
    detail=f"{sorted(_etats)}")
cas("un fichier privé et __pycache__ non plus — qui apprend à ignorer le "
    "gris apprend à ignorer les vrais motifs",
    "_prive" not in _etats and "__pycache__" not in _etats,
    detail=f"{sorted(_etats)}")

_echecs_activation = _reg.activer_les_coches()
egal("un .py qui ne définit aucune classe de module est GRISÉ, pas en panne : "
     "il n'a rien levé, il n'y a simplement rien à charger",
     _reg.etats()["sans_classe"][0], rg.GRISE)
egal("un .py qui lève à l'import tombe EN PANNE — l'autre remède, l'autre "
     "côté", _reg.etats()["explose"][0], rg.EN_PANNE)
cas("…et son motif nomme ce qu'il a levé",
    "bonjour" in _reg.etats()["explose"][1],
    detail=f"{_reg.etats()['explose']}")
cas("le module qui lève à l'import ne laisse pas de résidu importable : celui "
    "qui l'importerait ensuite croirait tenir un mod chargé",
    "_mod_mcp_explose" not in sys.modules)

# ---------------------------------------------------------------------------
print()
print("— Deux mods, un seul identifiant —")

_x = TMP / "jumeaux"
deposer_mod(_x / "MCP", "jumeau")
_ai = _x / "AIConnector" / "jumeau"
_ai.mkdir(parents=True)
ecrire(_ai / "manifeste.json", json.dumps(
    {"id": "jumeau", "nom": "J", "type": "ai", "corps_minimum": "2.0"}))
_reg = rg.Registre({"mcp": _x / "MCP", "ai": _x / "AIConnector"},
                   cf.Config(), plateforme=sys.platform)
_reg.decouvrir()
_etats = _reg.etats()
# CE CRITÈRE A ÉTÉ INVERSÉ le 8 août 2026, et il faut dire pourquoi.
#
# Il affirmait « le premier est gardé, le second refusé ». Or le § 11.1 donne
# DEUX espaces de noms — `ai.<id>` et `mcp.<id>` — précisément pour qu'un
# connecteur et un service puissent porter le même nom sans se gêner : leurs
# configurations ne se touchent pas, et un connecteur ne publie aucun outil au
# catalogue du corps (§ 3.6), donc aucun préfixe ne se dispute.
#
# Refuser l'un des deux avait de surcroît un défaut qui ne se voyait pas :
# LEQUEL était refusé dépendait de l'ordre du dictionnaire `dossiers` passé par
# l'appelant. Inverser cet ordre inversait le gagnant, sans qu'aucun manifeste
# n'ait changé.
cas("deux mods de même id dans DEUX ESPACES coexistent — le § 11.1 leur donne "
    "deux préfixes, et rien ne se dispute",
    _etats.get("mcp.jumeau", ("", ""))[0] != rg.GRISE
    and _etats.get("ai.jumeau", ("", ""))[0] != rg.GRISE,
    detail=f"{_etats}")
cas("…c'est leur NOM COURT qui disparaît, parce que lui seul est ambigu",
    "jumeau" not in _etats, detail=f"{sorted(_etats)}")
_ok, _motif = _reg.activer("jumeau")
cas("…et le nom court refuse en NOMMANT les deux, au lieu d'en choisir un",
    not _ok and "mcp.jumeau" in _motif and "ai.jumeau" in _motif,
    detail=f"{_ok} / {_motif}")
cas("…chacun garde sa propre section de configuration",
    _reg.entrees["mcp.jumeau"].nom == "jumeau"
    and _reg.entrees["ai.jumeau"].espace == "ai",
    detail=f"{_reg.entrees['mcp.jumeau'].nom} / "
           f"{_reg.entrees['ai.jumeau'].espace}")
# L'ordre de l'appelant ne décide plus de rien : c'est ce qui distinguait un
# comportement défini d'un comportement observé.
_inv = rg.Registre({"ai": _x / "AIConnector", "mcp": _x / "MCP"},
                   cf.Config(), plateforme=sys.platform)
_inv.decouvrir()
egal("…et inverser l'ordre des dossiers ne change plus rien",
     sorted(_inv.etats()), sorted(_etats))

# ===========================================================================
shutil.rmtree(TMP, ignore_errors=True)

print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
