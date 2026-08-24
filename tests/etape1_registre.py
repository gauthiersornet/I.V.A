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
"""Le REGISTRE — découvrir, charger, activer, isoler, et servir le catalogue.

Ce banc éprouve `core/registre.py`, l'endroit du socle où l'on décide qui a le
droit de s'exécuter. Neuf familles de critères, et chacune existe parce qu'un
défaut précis se paierait à l'écran, dans le fil, ou dans une autorisation
accordée à quelqu'un qu'on n'avait pas regardé.

**Découvrir n'exécute rien.** C'est le même serment qu'au manifeste, mais un
étage plus haut : la compatibilité, les dépendances et les droits se jugent
AVANT d'importer une ligne du mod. Un chargeur qui doit importer pour savoir
s'il peut importer n'a aucun moyen de refuser proprement — quand il sait, le
code d'entrée s'est déjà exécuté, et la Règle 2 ne veut plus rien dire. Le banc
relève donc `sys.modules` avant et après `decouvrir()` sur tout `tests/mods/`,
y compris les mods qui lèvent, et vérifie qu'aucun `_mod_*` n'y est entré.

**Cinq états, et surtout deux qui ne se confondent pas.** `grise` se corrige en
installant quelque chose — un paquet, une autre plateforme, un manifeste
correct. `en_panne` se corrige en corrigeant du code. Les fondre ferait
chercher le remède du mauvais côté : on installerait pywin32 pour réparer une
faute de frappe. D'où des critères qui exigent l'état exact, pas seulement
« pas actif » : `MCP/muet`, dont `demarrer()` refuse, doit être GRISÉ ;
`MCP/casse`, qui lève à la construction, doit être EN PANNE. Et il tombe SEUL :
`activer()` rend `(False, motif)` sans jamais laisser filer d'exception, car une
exception qui remonte devient la panne de la SESSION alors que c'est la panne
d'un MODULE (§ 18.2).

**Le catalogue est le seul endroit où le modèle apprend ce qui existe** (§ 4.7).
Il agrège trois sources, et chacune porte son piège. Le CORPS y est toujours :
sans `utilisateur.demander`, le modèle perd la capacité de poser une question,
donc toute la mécanique d'arbitrage. Les MCP actifs y entrent PRÉFIXÉS de leur
id — le préfixe est ce qui empêche deux mods d'offrir le même nom. Les
`OUTILS_INTERNES` d'un connecteur n'y entrent PAS : ils sont déjà chez lui
(§ 3.6), et les déclarer une seconde fois ferait passer par le sas ce qui n'y
passe jamais. Un mod qui n'a pas démarré n'y entre pas non plus (§ 6.3) : sept
outils morts déclarés au modèle lui font conclure à une panne réseau, et il
abandonne une tâche que rien n'empêchait. Un serveur adopté non monté n'apporte
aucun outil (§ 8.5) : prétendre le contraire ferait déclarer ce qui n'existe
pas.

**Notre catalogue, pas un catalogue déduit** (§ 3.3). L'outil `oublie` de
`MCP/poste` n'a pas de risque déclaré : il doit ressortir en `destruction`, le
défaut d'omission de ce que NOUS écrivons, et non en `execution`, celui de ce
qu'on déduit d'un serveur tiers. Les fondre reviendrait à retenir le plus
permissif dans le cas où l'on en sait le plus. Et l'outil `clandestin`, qui
réclame un droit absent du manifeste, doit être signalé au CHARGEMENT et non à
l'appel (§ 3.2) : un droit non déclaré n'est pas réglable, donc l'appel
échouerait au pire moment, devant l'utilisateur, sans qu'aucune case ne puisse
le réparer.

**Le fichier isolé n'obtient aucun droit** (§ 6.1). `MCP/horodateur.py` se
charge, ses outils entrent au catalogue préfixés, et sa liste de droits est
vide. Un mod qui veut des droits écrit un manifeste : c'est le prix de la
Règle 2, et il est modique. L'inverse — synthétiser des droits pour un mod qu'on
n'a pas lu — donnerait des autorisations à quelqu'un que l'utilisateur n'a
jamais vu déclarer quoi que ce soit.

**Ce que l'onglet affiche vient de `droits()`**, et l'écriture d'un paramètre
passe par les trois gardes de la configuration : préfixe posé d'office, clé hors
schéma refusée, secret jamais écrit (§ 6.4). Un module qui pourrait écrire
ailleurs que dans sa propre configuration se rouvrirait la porte que
l'utilisateur vient de fermer.

**Désactiver ferme, décocher ferme aussi.** `fermer()` qui lève ne doit pas
empêcher la désactivation — même raison que pour la construction. Et un mod
décoché en séance est REFERMÉ, pas simplement marqué inactif : le laisser
tourner pendant que l'onglet le dit éteint, c'est un réglage qui s'affiche et
n'agit pas, l'invariant 2 du § 11.2 en personne.

**Deux mods de même id** ne peuvent pas coexister : l'id est un préfixe de
configuration ET un préfixe d'outil. Le second est refusé, rangé sous le nom de
son DOSSIER — là où l'utilisateur l'a déposé et où il ira le chercher — et il
dit pourquoi. Le faire disparaître sans trace ferait chercher dans l'onglet un
mod qui n'y figure pas.

    python tests/etape1_registre.py
"""

import atexit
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


# ----------------------------------------------------------------------------
# De quoi fabriquer un registre sur les mods factices, sans rien y toucher
# ----------------------------------------------------------------------------
RACINE = Path(__file__).resolve().parent.parent
MODS = RACINE / "tests" / "mods"


def bancs(coches=(), plateforme="win32", version_corps="2.0", dossiers=None):
    """Un registre neuf et sa configuration. La plateforme est FIXÉE : le banc
    doit dire la même chose sur le poste de développement et sur la machine de
    l'établissement."""
    cfg = cf.Config(racine=RACINE)
    for espace, ident in coches:
        cfg.ecrire(f"{espace}.{ident}.actif", True)
    lieux = dossiers or {"mcp": MODS / "MCP", "ai": MODS / "AIConnector"}
    return rg.Registre(lieux, cfg, version_corps=version_corps,
                       plateforme=plateforme), cfg


def par_nom(catalogue, nom):
    return next((o for o in catalogue if o["nom"] == nom), {})


def modules_de_mod():
    return {n for n in sys.modules if n.startswith("_mod_")}


# ----------------------------------------------------------------------------
# Des mods jetables, fabriqués ici : on n'ajoute rien à tests/mods/
# ----------------------------------------------------------------------------
_TEMP = Path(tempfile.mkdtemp(prefix="vocalagent-registre-"))
atexit.register(shutil.rmtree, _TEMP, True)


def poser(ident, corps="", dossier=None, **manifeste):
    d = _TEMP / "MCP" / (dossier or ident)
    d.mkdir(parents=True, exist_ok=True)
    man = {"id": ident, "nom": ident, "type": "mcp", "version": "1.0.0",
           "droits": []}
    man.update(manifeste)
    (d / "manifeste.json").write_text(json.dumps(man, ensure_ascii=False),
                                      encoding="utf-8")
    (d / "mod.py").write_text(
        "from core import contrats as ct\n\n\n"
        "class Mod(ct.ServiceMCP):\n"
        f"    ID = {ident!r}\n\n"
        "    def outils(self):\n"
        "        return []\n\n"
        "    def appeler(self, nom, arguments):\n"
        "        return ct.Resultat.refus('mod de banc')\n"
        + corps, encoding="utf-8")


poser("poli", "\n    def fermer(self):\n        self.ferme = True\n")
poser("rebelle", "\n    def fermer(self):\n"
                 "        raise RuntimeError('je ne me ferme pas')\n")
poser("hurleur", "\n    def outils(self):\n"
                 "        raise RuntimeError('mon catalogue est cassé')\n")
poser("jumeau", dossier="jumeau_a")
poser("jumeau", dossier="jumeau_b")
# Celui-ci lève à l'IMPORT, pas à la construction : le fichier ne va pas
# jusqu'au bout de son exécution.
(_TEMP / "MCP" / "explose").mkdir(parents=True, exist_ok=True)
(_TEMP / "MCP" / "explose" / "manifeste.json").write_text(
    json.dumps({"id": "explose", "nom": "explose", "type": "mcp",
                "version": "1.0.0", "droits": []}), encoding="utf-8")
(_TEMP / "MCP" / "explose" / "mod.py").write_text(
    "raise RuntimeError('je lève avant même de définir ma classe')\n",
    encoding="utf-8")


def bancs_jetables(coches=()):
    return bancs(coches, dossiers={"mcp": _TEMP / "MCP"})


# ============================================================================
print("— A. découvrir, sans jamais exécuter le mod —")
# ============================================================================
avant = modules_de_mod()
reg, cfg = bancs()
entrees = reg.decouvrir()

cas("découvrir n'importe AUCUN mod : rien n'entre dans sys.modules",
    not (modules_de_mod() - avant),
    detail=str(sorted(modules_de_mod() - avant)))
cas("les mods factices sont tous vus, quel que soit leur sort",
    {"poste", "tordu", "exigeant", "ailleurs", "casse", "muet", "playwright",
     "horodateur", "factice", "intrus"} <= set(reg.entrees),
    detail=str(sorted(reg.entrees)))
cas("un dossier technique n'est pas un mod grisé de plus",
    "__pycache__" not in reg.entrees)
cas("les dépendances sont jugées AVANT tout import : exigeant est déjà grisé",
    reg.etats()["exigeant"][0] == rg.GRISE and not (modules_de_mod() - avant))
cas("découvrir deux fois ne double pas le registre",
    len(reg.decouvrir()) == len(entrees))

# ============================================================================
print()
print("— B. les cinq états, et la frontière grise / en panne —")
# ============================================================================
reg, cfg = bancs()
reg.decouvrir()
etats = reg.etats()

egal("un mod sain et décoché est chargeable, pas chargé", etats["poste"][0],
     rg.INACTIF)
ok, motif = reg.activer("poste")
cas("un mod sain s'active", ok, detail=motif)
egal("... et l'état le dit", reg.etats()["poste"][0], rg.ACTIF)
cas("... et la coche est retenue en configuration",
    cfg.actif("mcp", "poste"))
cas("... et son instance est joignable", reg.module("poste") is not None)

egal("un manifeste invalide grise, il ne met pas en panne", etats["tordu"][0],
     rg.GRISE)
cas("... avec un motif qui n'est pas vide", bool(etats["tordu"][1]))
cas("le motif porte TOUTES les clauses en défaut, pas la première",
    etats["tordu"][1].count(" ; ") >= 5, detail=etats["tordu"][1])

egal("une dépendance absente grise", etats["exigeant"][0], rg.GRISE)
cas("... et le motif NOMME le paquet qui manque",
    "un_paquet_qui_nexiste_pas" in etats["exigeant"][1],
    detail=etats["exigeant"][1])
cas("... sans accuser celui qui est là : vérifiées, dites, jamais installées",
    "json" not in etats["exigeant"][1], detail=etats["exigeant"][1])

egal("une autre plateforme grise", etats["ailleurs"][0], rg.GRISE)
cas("... et le motif dit pour quelle plateforme il était prévu",
    "haiku-os" in etats["ailleurs"][1], detail=etats["ailleurs"][1])

egal("un mcp déposé chez les connecteurs est grisé", etats["intrus"][0],
     rg.GRISE)
cas("... et le motif dit le dossier : se tromper changerait son préfixe de "
    "configuration",
    "AIConnector" in etats["intrus"][1], detail=etats["intrus"][1])

leve = ""
try:
    ok, motif = reg.activer("casse")
except Exception as ex:                                   # noqa: BLE001
    ok, motif, leve = True, "", f"{type(ex).__name__} — {ex}"
cas("un mod qui lève à la construction tombe SEUL : rien ne remonte à la "
    "session", not leve, detail=leve)
cas("... activer() rend un refus, pas une exception", not ok)
egal("... et l'état est EN PANNE, pas grisé", reg.etats()["casse"][0],
     rg.EN_PANNE)
cas("... et le motif porte l'exception d'origine",
    "pilote introuvable" in reg.etats()["casse"][1],
    detail=reg.etats()["casse"][1])

ok, motif = reg.activer("muet")
cas("un démarrage refusé n'est pas une activation", not ok)
egal("... il GRISE : cela se corrige en installant, pas en corrigeant du code",
     reg.etats()["muet"][0], rg.GRISE)
cas("... et le motif du module est repris tel quel",
    "le service distant n'a pas répondu" in reg.etats()["muet"][1],
    detail=reg.etats()["muet"][1])
cas("grisé et en panne restent DISTINCTS : le remède n'est pas du même côté",
    reg.etats()["muet"][0] != reg.etats()["casse"][0])

ok, motif = reg.activer("tordu")
cas("activer un mod grisé échoue et redit le motif, sans rien importer",
    not ok and bool(motif))
ok, motif = reg.activer("fantome")
cas("activer un mod qui n'existe pas se refuse au lieu de lever",
    not ok and "fantome" in motif, detail=motif)

ok, motif = reg.activer("playwright")
cas("un serveur adopté s'active sans être importé", ok, detail=motif)
egal("... son état est actif", reg.etats()["playwright"][0], rg.ACTIF)
cas("... et il n'a pas d'instance : il se monte, il ne s'importe pas",
    reg.module("playwright") is None)

# ============================================================================
print()
print("— C. le catalogue : trois sources, et ce qui n'en est pas —")
# ============================================================================
vierge, _ = bancs()
vierge.decouvrir()
noms_vierges = [o["nom"] for o in vierge.outils()]
cas("utilisateur.demander est au catalogue même sans AUCUN mod actif : sans "
    "lui le modèle ne peut plus poser de question",
    "utilisateur.demander" in noms_vierges, detail=str(noms_vierges))
egal("... et il est de la source « core »",
     par_nom(vierge.outils(), "utilisateur.demander").get("source"), "core")

reg, cfg = bancs()
reg.decouvrir()
for ident in ("poste", "horodateur", "playwright", "factice", "muet"):
    reg.activer(ident)
cat = reg.outils()
noms = [o["nom"] for o in cat]

cas("les outils d'un MCP actif entrent PRÉFIXÉS de son id",
    "poste.presse_papier_lire" in noms, detail=str(noms))
egal("... et le catalogue dit de qui ils viennent",
     par_nom(cat, "poste.presse_papier_lire").get("source"), "poste")

interne = reg.module("factice")
cas("le connecteur factice est bien actif et porte des outils internes",
    bool(interne and interne.OUTILS_INTERNES))
noms_internes = {o["nom"] for o in (interne.OUTILS_INTERNES if interne else [])}
fuites = [n for n in noms if n.split(rg.SEPARATEUR)[-1] in noms_internes]
cas("les OUTILS_INTERNES d'un connecteur ne passent PAS par le catalogue du "
    "corps : ils sont déjà chez lui (§ 3.6)", not fuites, detail=str(fuites))

morts = [n for n in noms if n.startswith("muet" + rg.SEPARATEUR)]
cas("un mod qui n'a pas démarré n'apporte aucun outil : sept outils morts "
    "feraient conclure le modèle à une panne réseau", not morts,
    detail=str(morts))

adoptes = [n for n in noms if n.startswith("playwright" + rg.SEPARATEUR)]
cas("un serveur adopté NON MONTÉ n'apporte aucun outil : en déclarer ferait "
    "annoncer au modèle ce qui n'existe pas", not adoptes, detail=str(adoptes))

oublie = par_nom(cat, "poste.oublie")
cas("l'outil sans risque déclaré est bien là", bool(oublie))
egal("un outil de NOTRE catalogue sans risque déclaré vaut « destruction », "
     "jamais « execution »", oublie.get("risque"), ct.DESTRUCTION)
egal("... et ne se mémorise donc pas", oublie.get("memorisable"), False)

clandestin = par_nom(cat, "poste.clandestin")
egal("un droit non déclaré au manifeste est signalé au CHARGEMENT, pas à "
     "l'appel", clandestin.get("droits_inconnus"), ["droit_qui_nexiste_pas"])
cas("... et un outil dont les droits sont déclarés n'est pas signalé",
    "droits_inconnus" not in par_nom(cat, "poste.presse_papier_lire"))

cas("le catalogue ne porte aucun doublon de nom",
    len(noms) == len(set(noms)), detail=str(noms))
cas("chaque outil du catalogue est NORMALISÉ (§ 3.3)",
    all({"risque", "portee", "droits", "genre_retour", "genre_entrant",
         "memorisable"} <= set(o) for o in cat))

# ============================================================================
print()
print("— D. le fichier isolé : chargeable, et sans le moindre droit —")
# ============================================================================
cas("un fichier isolé est découvert comme un mod", "horodateur" in reg.entrees)
egal("... il s'active", reg.etats()["horodateur"][0], rg.ACTIF)
cas("... ses outils entrent au catalogue, préfixés comme les autres",
    "horodateur.maintenant" in noms, detail=str(noms))
egal("un mod sans manifeste n'obtient AUCUN droit — c'est le prix de la "
     "Règle 2", reg.entrees["horodateur"].manifeste.droits, [])
egal("... et l'onglet n'a donc aucune case à lui offrir",
     reg.droits().get("horodateur"), [])

# ============================================================================
print()
print("— E. droits() : ce que l'onglet affiche —")
# ============================================================================
droits = reg.droits()
cas("le corps figure sous la clé « core »", "core" in droits)
cas("... avec interrompre_utilisateur, le droit de me poser une question",
    any(d.cle == "interrompre_utilisateur" for d in droits.get("core", [])))
egal("un MCP actif apporte les droits de SON manifeste",
     [d.cle for d in droits.get("poste", [])],
     ["lire_presse", "ecrire_presse", "taper_texte", "taper_touches",
      "voir_ecran", "voir_fenetre"])
cas("chaque droit porte son libellé : c'est ce que l'utilisateur lira",
    all(d.libelle for d in droits.get("poste", [])))
cas("un mod grisé n'offre pas de cases à régler : un réglage qui ne peut pas "
    "mordre est une protection imaginaire",
    "tordu" not in droits and "ailleurs" not in droits,
    detail=str(sorted(droits)))
egal("les genres affichés se lisent au MANIFESTE, pas aux outils (§ 8.4)",
     reg.entrees["poste"].manifeste.genres_produits(), (ct.TEXTE, ct.IMAGE))

# ============================================================================
print()
print("— F. écrire un paramètre : les trois gardes, de bout en bout —")
# ============================================================================
ok, motif = reg.ecrire_parametre("poste", "borne_saisie", 500)
cas("un champ déclaré au schéma s'écrit", ok, detail=motif)
egal("... et il atterrit dans SA configuration, préfixe posé d'office",
     cfg.lire("mcp.poste.config.borne_saisie"), 500)

ok, motif = reg.ecrire_parametre("poste", "actif", False)
cas("un module n'écrit pas hors de son schéma — surtout pas sa propre coche",
    not ok, detail=motif)
cas("... et la coche est intacte", cfg.actif("mcp", "poste"))

ok, motif = reg.ecrire_parametre("poste", "jeton", "abc")
cas("un secret déclaré ne s'écrit jamais (§ 11.3)", not ok, detail=motif)
cas("... et rien n'a été posé au passage",
    cfg.lire("mcp.poste.config.jeton") is None)

ok, motif = reg.ecrire_parametre("playwright", "viewport", "1280x720")
cas("le paramétrage d'un serveur adopté passe par le même chemin (§ 8.5)",
    ok, detail=motif)
commande = reg.entrees["playwright"].manifeste.ligne_de_commande(
    cfg.config_module("mcp", "playwright"))
cas("... et la ligne de commande le porte, par « vers » — sinon le champ "
    "s'afficherait et n'agirait pas",
    "--viewport-size" in commande and "1280x720" in commande,
    detail=str(commande))

ok, motif = reg.ecrire_parametre("fantome", "cle", 1)
cas("écrire chez un module inconnu se refuse au lieu de lever",
    not ok and "fantome" in motif, detail=motif)

# ============================================================================
print()
print("— G. désactiver : on ferme, même quand le mod s'y oppose —")
# ============================================================================
reg2, cfg2 = bancs_jetables()
reg2.decouvrir()
reg2.activer("poli")
poli = reg2.module("poli")
cas("le mod de banc est actif", poli is not None)
reg2.desactiver("poli")
cas("désactiver appelle fermer()", getattr(poli, "ferme", False))
egal("... et remet l'état à inactif", reg2.etats()["poli"][0], rg.INACTIF)
cas("... l'instance n'est plus joignable", reg2.module("poli") is None)
cas("... et la coche tombe en configuration", not cfg2.actif("mcp", "poli"))

reg2.activer("rebelle")
leve = ""
try:
    reg2.desactiver("rebelle")
except Exception as ex:                                   # noqa: BLE001
    leve = f"{type(ex).__name__} — {ex}"
cas("un fermer() qui LÈVE n'empêche pas la désactivation : sinon un mod "
    "rétif garderait la main sur la session", not leve, detail=leve)
egal("... l'état retombe quand même à inactif", reg2.etats()["rebelle"][0],
     rg.INACTIF)
cas("... et l'instance est lâchée", reg2.module("rebelle") is None)

leve = ""
try:
    reg2.desactiver("fantome")
except Exception as ex:                                   # noqa: BLE001
    leve = f"{type(ex).__name__} — {ex}"
cas("désactiver un inconnu ne lève pas", not leve, detail=leve)

# -- l'isolation vaut aussi pour le catalogue --------------------------------
reg2.activer("hurleur")
leve = ""
try:
    cat2 = reg2.outils()
except Exception as ex:                                   # noqa: BLE001
    cat2, leve = [], f"{type(ex).__name__} — {ex}"
cas("un mod dont outils() lève ne casse pas le catalogue des autres",
    not leve, detail=leve)
cas("... le corps y est toujours",
    "utilisateur.demander" in [o["nom"] for o in cat2])
egal("... et le fautif passe EN PANNE", reg2.etats()["hurleur"][0],
     rg.EN_PANNE)

# -- un mod qui lève à l'import ne laisse pas de résidu exécutable -----------
ok, motif = reg2.activer("explose")
cas("un mod qui lève à l'import tombe seul aussi", not ok, detail=motif)
egal("... il est en panne", reg2.etats()["explose"][0], rg.EN_PANNE)
cas("... et il ne laisse pas un module à moitié construit dans sys.modules : "
    "le suivant qui l'importerait croirait tenir un mod chargé",
    "_mod_mcp_explose" not in sys.modules)

# ============================================================================
print()
print("— H. activer_les_coches : les échecs se rendent, ils ne se lèvent pas —")
# ============================================================================
reg3, cfg3 = bancs([("mcp", "poste"), ("mcp", "casse"), ("mcp", "tordu"),
                    ("mcp", "muet")])
reg3.decouvrir()
leve = ""
try:
    echecs = reg3.activer_les_coches()
except Exception as ex:                                   # noqa: BLE001
    echecs, leve = {}, f"{type(ex).__name__} — {ex}"
cas("activer_les_coches ne lève jamais, quoi qu'il arrive aux mods",
    not leve, detail=leve)
cas("... elle RECENSE les échecs, un par mod",
    {"casse", "tordu", "muet"} <= set(echecs), detail=str(sorted(echecs)))
cas("... chaque échec porte son motif", all(echecs.values()))
egal("... et ce qui va bien est actif", reg3.etats()["poste"][0], rg.ACTIF)
egal("un mod NON coché n'est pas activé", reg3.etats()["horodateur"][0],
     rg.INACTIF)
cas("... et n'apporte donc rien au catalogue",
    not [o for o in reg3.outils()
         if o["nom"].startswith("horodateur" + rg.SEPARATEUR)])

reg4, cfg4 = bancs_jetables([("mcp", "poli")])
reg4.decouvrir()
reg4.activer_les_coches()
poli4 = reg4.module("poli")
cas("un mod coché est activé au démarrage", poli4 is not None)
cfg4.ecrire("mcp.poli.actif", False)
reg4.activer_les_coches()
egal("un mod DÉCOCHÉ en séance redevient inactif", reg4.etats()["poli"][0],
     rg.INACTIF)
cas("... et il est REFERMÉ, pas seulement oublié : sinon il garderait ses "
    "poignées pendant que l'onglet le dit éteint",
    getattr(poli4, "ferme", False))

# ============================================================================
print()
print("— I. deux mods de même id : le second est refusé, et il le dit —")
# ============================================================================
reg5, _ = bancs_jetables()
reg5.decouvrir()
egal("un seul des deux jumeaux est chargeable", len(
    [e for e in reg5.entrees.values()
     if e.manifeste.id == "jumeau" and e.etat != rg.GRISE]), 1)
cas("le premier arrivé garde l'id", "jumeau" in reg5.entrees)
egal("... et reste chargeable", reg5.etats()["jumeau"][0], rg.INACTIF)
cas("... sans être accusé du doublon qu'il n'a pas commis",
    not reg5.entrees["jumeau"].manifeste.erreurs,
    detail=str(reg5.entrees["jumeau"].manifeste.erreurs))
cas("le second figure au registre, sous le nom de son DOSSIER — là où "
    "l'utilisateur l'a déposé", "jumeau_b" in reg5.entrees,
    detail=str(sorted(reg5.entrees)))
egal("... grisé", reg5.etats().get("jumeau_b", ("", ""))[0], rg.GRISE)
cas("... et il DIT que l'id est déjà pris",
    "jumeau" in reg5.etats().get("jumeau_b", ("", ""))[1],
    detail=str(reg5.etats().get("jumeau_b")))
cas("... et il n'apporte rien au catalogue",
    not [o for o in reg5.outils()
         if o["nom"].startswith("jumeau_b" + rg.SEPARATEUR)])

# ----------------------------------------------------------------------------
print()
print("— LE JOURNAL D'UN MOD SE RANGE SOUS SA BRANCHE —")
# ----------------------------------------------------------------------------
# Le corps donne à chaque mod un journal nommé `mod.{espace}.{nom}` — voir
# `core/hote.py`. Un module du mod qui construit SON PROPRE journal doit se
# ranger sous la même branche, sinon il sort de la hiérarchie sans que rien ne
# le dise.
#
# CE N'EST PAS DE LA COSMÉTIQUE : un gestionnaire posé sur `mod.ai` rate
# silencieusement le module égaré, et un niveau posé sur la branche où il a
# atterri l'avale tout aussi silencieusement. On ne s'en aperçoit qu'en
# cherchant une ligne qui n'a jamais été écrite.
#
# TROUVÉ AINSI : les deux `protocole.py` d'AIConnector portaient encore
# `core.outils.protocole`, fossile de la scission — le nom d'un module qui
# n'existe plus, sous une branche appartenant au corps.
import re as _re                                                 # noqa: E402

_RACINE = Path(__file__).resolve().parent.parent
_ESPACES = {"AIConnector": "ai", "MCP": "mcp"}
_APPEL = _re.compile(r'getLogger\(\s*[\'"]([^\'"]+)[\'"]')
_egares = []
_relevés = 0
for _dossier, _espace in _ESPACES.items():
    for _py in sorted((_RACINE / _dossier).rglob("*.py")):
        _nom = _py.parent.name
        for _m in _APPEL.finditer(_py.read_text(encoding="utf-8")):
            _relevés += 1
            _attendu = f"mod.{_espace}.{_nom}"
            if _m.group(1) != _attendu \
                    and not _m.group(1).startswith(_attendu + "."):
                _egares.append(f"{_dossier}/{_nom}/{_py.name} → "
                               f"{_m.group(1)} (attendu {_attendu}.*)")

cas("des journaux ont bien été relevés — sans cela le critère suivant est vide",
    _relevés >= 8, detail=f"{_relevés} appel(s) à getLogger")
cas("chaque module d'un mod nomme son journal sous `mod.{espace}.{nom}` : un "
    "module qui se range ailleurs échappe à tout gestionnaire posé sur sa "
    "branche, et l'on cherche alors une ligne qui n'a jamais été écrite",
    not _egares, detail=" | ".join(_egares))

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
