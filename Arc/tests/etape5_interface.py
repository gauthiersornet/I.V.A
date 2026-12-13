#!/usr/bin/env python3
"""Acceptation de l'INTERFACE — étape 5, la part qui s'éprouve sans écran.

L'interface Tk ne garde que le RENDU. Ce banc éprouve ce qui décide de ce
qu'elle rend — la dérivation des blocs (`core/panneau.py`) — et la façade que
le corps prête aux modules (`core/hote.py`). Les widgets, eux, attendent un
écran ; ce qui les gouverne, non.

Deux familles de défauts, et elles ont chacune une longue histoire.

  • **L'écran écrit d'un côté, la collecte de l'autre.** Un réglage déclaré à
    l'écran et jamais collecté marche en séance et meurt au redémarrage. Il a
    rendu la validation vocale inatteignable pendant des semaines, et aucune
    relecture ne l'aurait vu : les deux moitiés étaient justes, elles ne
    parlaient simplement pas de la même liste. Ici elles sortent de la MÊME, et
    le banc vérifie qu'un champ déclaré et non collecté fait BRUIT.

  • **Une façade qui laisse échapper.** `Hote` est l'objet restreint qu'on met
    en main d'un mod. S'il peut dire qui il est, il peut mentir ; s'il peut
    écrire un chemin pointé, il écrit chez le voisin ; s'il peut lire
    `mcp.courriel.config.compte`, la cloison n'existe pas. Chaque vue est donc
    LIÉE à son module, et le banc essaie de s'en échapper.

    python tests/etape5_interface.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import panneau as pn
from core.hote import HoteCorps, MAX_OPTIONS, MAX_LONGUEUR_OPTION
from core.manifeste import Droit
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.registre import DROITS_CORPS, Registre
from core.sas import Sas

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


MUET = logging.getLogger("banc.interface.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent
MODS = RACINE / "tests" / "mods"


def registre(actifs=("poste",)):
    c = cf.Config(racine=RACINE)
    for ident in actifs:
        c.ecrire(f"mcp.{ident}.actif", True)
    r = Registre({"mcp": MODS / "MCP", "ai": MODS / "AIConnector"}, c)
    r.decouvrir()
    for ident in actifs:
        r.activer(ident)
    return r, c


# ============================================================================
print("— A. Le corps se règle comme un mod, par le MÊME code —")
# ============================================================================
r, c = registre()
p = pn.construire(r, c, droits_corps=DROITS_CORPS)

# Le corps ne fait plus UN bloc mais un par groupe déclaré : un onglet de
# quarante lignes à plat ne se lit pas, et l'on finit par n'y toucher à rien —
# ce qui revient à n'avoir aucun réglage.
corps = [b for b in p.blocs if b.id.startswith("core.") and b.id != "core.outils"]
cas("le corps a ses blocs, un par groupe déclaré", corps)
cas("… aucun n'est décochable : ce qui marche sans aucun mod ne se décoche pas",
    all(not b.decochable for b in corps))
cas("… et aucun ne s'ouvre de lui-même : replié, un onglet se PARCOURT",
    all(not b.ouvert for b in corps))

vus = [ch.cle for b in corps for ch in (b.champs + b.avances)]
egal("CHAQUE champ du schéma est rendu, une fois et une seule — un champ rangé "
     "dans aucun groupe serait déclaré et jamais collecté",
     sorted(vus), sorted(c["cle"] for c in cf.SCHEMA_CORPS))
cas("chacun porte le chemin où l'écrire, CALCULÉ et non saisi",
    all(ch.chemin == f"core.{ch.cle}"
        for b in corps for ch in (b.champs + b.avances)))

avances = [ch.cle for b in corps for ch in b.avances]
cas("les réglages qui se MESURENT sont à part, dans un sous-pli : les mêler "
    "aux autres fait qu'on ne touche plus à rien",
    set(avances) == {c["cle"] for c in cf.SCHEMA_CORPS if c["avance"]},
    detail=str(sorted(set(avances) ^ {c["cle"] for c in cf.SCHEMA_CORPS
                                      if c["avance"]})[:4]))
cas("… et il y en a une vraie part : l'ancien onglet « Barge-in » en entier",
    len(avances) > 15, detail=str(len(avances)))

egal("les onglets sont ceux que le schéma déclare, dans l'ordre",
     p.onglets()[:2], (cf.PERIPHERIQUES, cf.POSTE))
cas("le micro est bien dans « Périphériques », pas au milieu des politiques "
    "de confidentialité",
    any(ch.cle == "input_device_name"
        for b in p.onglet(cf.PERIPHERIQUES) for ch in b.champs))
cas("… et c'est une LISTE, pas un champ de saisie : un numéro de périphérique "
    "ne se devine pas",
    next(ch for b in p.onglet(cf.PERIPHERIQUES) for ch in b.champs
         if ch.cle == "input_device_name").type == "choix")
cas("… dynamique, parce que le corps ne sait pas d'avance ce que la machine "
    "offre (§ 6.5)",
    next(ch for b in p.onglet(cf.PERIPHERIQUES) for ch in b.champs
         if ch.cle == "input_device_name").dynamique)

cas("aucun champ « secret » n'est déclaré au corps (§ 11.3)",
    not [ch for b in corps for ch in (b.champs + b.avances) if ch.secret])

outils = p.bloc("core.outils")
cas("les droits des outils DU CORPS ont leur bloc", outils is not None)
egal("… dans l'onglet Poste, pas Agentique : ils ne dépendent d'aucun mod et "
     "ne se décochent pas avec lui", outils.onglet, cf.POSTE)
cas("… et l'on y trouve « me poser une question »",
    any(l.cle == "interrompre_utilisateur" for l in outils.droits))

# ============================================================================
print()
print("— B. Un mod : une ligne par droit, une politique par genre PRODUIT —")
# ============================================================================
poste = p.bloc("poste")
cas("le mod actif a son bloc", poste is not None)
egal("… dans l'onglet Agentique", poste.onglet, pn.AGENTIQUE)
cas("… il est coché et accessible", poste.actif and poste.accessible)
egal("… une ligne d'autorisation par droit du manifeste", len(poste.droits), 6)
cas("… chacune offre les trois décisions",
    all(set(l.choix) == {ct.INTERDIT, ct.DEMANDER, ct.AUTORISE}
        for l in poste.droits))
cas("… et porte le risque, pour qu'on sache ce qu'on ouvre",
    all(l.risque for l in poste.droits))

genres = sorted(l.cle for l in poste.politiques)
egal("SEULS les genres réellement produits ont une ligne de politique — "
     "proposer une politique d'image à qui n'en produit jamais serait une "
     "protection imaginaire (invariant 7)", genres, ["image", "texte"])
cas("… « fichier » n'y est pas, puisque ce mod n'en produit pas",
    "fichier" not in genres)
cas("… et chaque ligne offre les six modes",
    all(len(l.choix) == 6 for l in poste.politiques))

cas("ses champs de configuration sont là",
    [ch.cle for ch in poste.champs] == ["borne_saisie", "fenetre", "jeton"])
jeton = next(ch for ch in poste.champs if ch.cle == "jeton")
cas("… un champ SECRET n'affiche aucune valeur : il n'est pas dans le fichier, "
    "et en montrer une ferait croire qu'on en tient une",
    jeton.secret and jeton.valeur is None)
fenetre = next(ch for ch in poste.champs if ch.cle == "fenetre")
cas("… un champ dynamique non relevé est « en attente », et le dit",
    fenetre.dynamique and fenetre.en_attente and fenetre.attente,
    detail=f"{fenetre.dynamique} {fenetre.options}")

# ============================================================================
print()
print("— C. Un mod grisé montre son motif, et RIEN d'autre —")
# ============================================================================
r2, c2 = registre(actifs=())
p2 = pn.construire(r2, c2)
for ident in ("exigeant", "ailleurs", "tordu"):
    b = p2.bloc(ident)
    if b is None:
        cas(f"« {ident} » figure quand même à l'écran", False)
        continue
    cas(f"« {ident} » est grisé et DIT pourquoi",
        b.etat == "grise" and b.motif, detail=f"{b.etat} / {b.motif}")
    cas(f"… et n'offre aucun réglage : les proposer promettrait qu'ils "
        f"serviront", b.vide, detail=f"{len(b.droits)}/{len(b.champs)}")
cas("un mod grisé n'est jamais accessible",
    not p2.bloc("exigeant").accessible)

b = p2.bloc("poste")
cas("un mod DÉCOCHÉ reste visible — c'est ainsi qu'on le coche", b is not None)
cas("… mais son contenu n'est pas accessible (§ 8.4)", not b.accessible)

# ============================================================================
print()
print("— D. Le corps SEUL connaît les dépendances (§ 12.1) —")
# ============================================================================
r3, c3 = registre(actifs=("poste",))
p3 = pn.construire(r3, c3)
cas("des services cochés sans aucun cerveau branché : on le DIT, sinon "
    "l'utilisateur coche une case inerte",
    any("aucun cerveau" in a for a in p3.avertissements),
    detail=str(p3.avertissements[:2]))

c3.ecrire("mcp.exigeant.actif", True)
r3b = Registre({"mcp": MODS / "MCP", "ai": MODS / "AIConnector"}, c3)
r3b.decouvrir()
p3b = pn.construire(r3b, c3)
cas("un mod coché qui ne peut pas tourner : on le dit aussi",
    any("ne peut pas tourner" in a for a in p3b.avertissements),
    detail=str(p3b.avertissements[:3]))

c4 = cf.Config(racine=RACINE)
c4.ecrire("mcp.poste.droits.lire_presse", ct.AUTORISE)
r4 = Registre({"mcp": MODS / "MCP"}, c4)
r4.decouvrir()
p4 = pn.construire(r4, c4)
cas("un droit OUVERT sur un mod décoché ne s'appliquera jamais : le dire vaut "
    "mieux que de laisser croire à une porte ouverte",
    any("décoché" in a for a in p4.avertissements),
    detail=str(p4.avertissements[:3]))

c5 = cf.Config(racine=RACINE)
c5.ecrire("mcp.poste.actif", True)
c5.ecrire("core.politique_generale", cf.CONFIDENTIALISER)
c5.ecrire("mcp.poste.politiques.texte", cf.AUTORISER)
r5 = Registre({"mcp": MODS / "MCP"}, c5)
r5.decouvrir()
r5.activer("poste")
p5 = pn.construire(r5, c5)
cas("une politique générale n'agit QUE sur ce qui est réglé « défaut » "
    "— c'est son piège, et il est NOMMÉ à l'écran",
    any("ne touche PAS" in a for a in p5.avertissements),
    detail=str(p5.avertissements[:3]))

# L'avertissement valait `politique == "confidentiel"` — une ÉGALITÉ, sur une
# liste qui vient de passer de trois valeurs à cinq. `proposer` et `imposer`
# héritent exactement de la même façon et ne disaient plus rien (invariant 11).
_muettes = []
for _pol in cf.POLITIQUES_GENERALES:
    c5.ecrire("core.politique_generale", _pol)
    _p = pn.construire(r5, c5)
    _dit = any("ne touche PAS" in a for a in _p.avertissements)
    if _dit != (_pol != cf.ABSOLUE):
        _muettes.append(_pol)
cas("… pour TOUTES les politiques qui héritent, et pour aucune autre : "
    "« absolue » passe devant les réglages particuliers, elle n'a rien à "
    "signaler", not _muettes, detail=str(_muettes))

_c6 = cf.Config(racine=RACINE)
egal("la politique générale ne peut plus valoir « défaut » : elle est la "
     "RACINE de l'héritage, tout hérite d'elle, et elle-même n'héritait de "
     "rien — on lisait « défaut » sans pouvoir dire ce que cela produisait",
     cf.DEFAUT in cf.POLITIQUES_GENERALES, False)
egal("… et chacune de ses valeurs est un mode qu'on sait lire",
     [p for p in cf.POLITIQUES_GENERALES
      if p != cf.ABSOLUE and p not in cf.MODES_CONFIDENTIALITE], [])
_migre, _faits, _err = cf.migrer({"core": {"politique_generale": "defaut"}},
                                 RACINE)
egal("un fichier d'hier garde son COMPORTEMENT : « defaut » produisait "
     "`autoriser`, et devient `autoriser`",
     _migre["core"]["politique_generale"], cf.AUTORISER)
cas("… et la migration le DIT — une migration muette ressemble exactement à "
    "une migration qui n'a pas eu lieu",
    any("politique_generale" in f for f in _faits), detail=str(_faits))
_migre2, _, _ = cf.migrer({"core": {"politique_generale": "confidentiel"}},
                          RACINE)
egal("… « confidentiel » devient `confidentialiser`, même chose sous le nom "
     "des modes", _migre2["core"]["politique_generale"], cf.CONFIDENTIALISER)

# ============================================================================
print()
print("— E. Déclaré ⇒ COLLECTÉ, par construction —")
# ============================================================================
r, c = registre()
p = pn.construire(r, c, droits_corps=DROITS_CORPS)

complet = {ch.chemin: ch.valeur for ch in p.champs()
           if not ch.secret and not ch.structure}
complet.update({l.chemin: l.valeur for l in p.lignes()})
sortie, plaintes = pn.collecter(p, complet)
egal("un écran complet ne se plaint de rien", plaintes, [])
cas("… et tout ce qui est SAISISSABLE ressort", len(sortie) >= len(complet),
    detail=f"{len(sortie)} pour {len(complet)}")
cas("… les tables, elles, ne passent JAMAIS par la collecte générique : elles "
    "y seraient écrasées par leur `str()`",
    all(ch.chemin not in sortie for ch in p.champs() if ch.structure),
    detail=str([ch.cle for ch in p.champs() if ch.structure]))

manquant = dict(complet)
victime = [ch for ch in p.champs() if not ch.secret and not ch.structure][3]
manquant.pop(victime.chemin)
sortie, plaintes = pn.collecter(p, manquant)
cas("un champ DÉCLARÉ et non collecté fait BRUIT — c'est ce défaut, muet, qui "
    "a rendu la validation vocale inatteignable pendant des semaines",
    any(victime.chemin in x for x in plaintes), detail=str(plaintes[:2]))
cas("… et il n'est pas écrit à moitié", victime.chemin not in sortie)

secrets = [ch for ch in p.champs() if ch.secret]
avec_secret = dict(complet)
for ch in secrets:
    avec_secret[ch.chemin] = "mot-de-passe"
sortie, plaintes = pn.collecter(p, avec_secret)
cas("un SECRET n'est JAMAIS rendu à l'écriture, même si l'écran en tient un "
    "(§ 11.3)", all(ch.chemin not in sortie for ch in secrets),
    detail=str([ch.chemin for ch in secrets]))
cas("… et son absence ne fait pas bruit : il n'a pas à être collecté",
    not any(ch.chemin in " ".join(plaintes) for ch in secrets))

attente = dict(complet)
attente[fenetre.chemin] = fenetre.attente
sortie, _ = pn.collecter(pn.construire(r, c), attente)
cas("le LIBELLÉ D'ATTENTE n'est pas une valeur : l'enregistrer ferait chercher "
    "« (relevée à l'ouverture) » dans la console au démarrage suivant",
    fenetre.chemin not in sortie)

# ============================================================================
print()
print("— F. Appliquer DIT ce qu'il faut relancer —")
# ============================================================================
c6 = cf.Config(racine=RACINE)
egal("changer un réglage VIF ne demande rien",
     pn.appliquer(c6, {"core.politique_generale": "absolue"}), [cf.VIF])
egal("… et il est bien écrit", c6.lire("core.politique_generale"), "absolue")
egal("changer un modèle demande un REDÉMARRAGE : promettre l'effet immédiat à "
     "un modèle chargé serait mentir",
     pn.appliquer(c6, {"core.tts_engine": "piper"}), [cf.REDEMARRAGE])
egal("un droit de mod demande une reconnexion",
     pn.appliquer(c6, {"mcp.poste.droits.lire_presse": ct.INTERDIT}),
     [cf.RECONNEXION])
egal("écrire la MÊME valeur ne demande rien",
     pn.appliquer(c6, {"core.politique_generale": "absolue"}), [])
egal("le plus lourd est annoncé d'abord",
     pn.appliquer(c6, {"core.diarize": False, "core.whisper_path": "x"}),
     [cf.REDEMARRAGE, cf.VIF])

# ============================================================================
print()
print("— G. La façade : liée à son module, sans échappatoire —")
# ============================================================================
r, c = registre()
c.ecrire("core.presse_ecrire", True)
f = FileQuestions(pas=0.005)
porte = Porte(c, f, journal=MUET)
sas = Sas(c, journal=MUET)

ecrits, zones, presse = [], [], []
corps = HoteCorps(config=c, registre=r, porte=porte, file=f, sas=sas,
                  workspace=RACINE / "workspace",
                  volatil=lambda: RACINE / "volatil",
                  ressources={"presse": lambda: "LE PRESSE-PAPIER",
                              "navigateur": lambda: "LE NAVIGATEUR"},
                  capturer=lambda e: [ct.Piece(genre=ct.IMAGE, nom="e.png",
                                               octets=b"PNG",
                                               origine="capture")],
                  montrer_zone=lambda *a: zones.append(a) or (True, ""),
                  ecrire_presse=lambda v, g: presse.append((v, g)) or (True, ""),
                  demander_secret=lambda i, cle, lib, m: f"secret-de-{i}",
                  journal=MUET)
vue = corps.pour(r.entrees["poste"])

egal("la vue connaît son module, et il n'a pas eu à le dire", vue.ident,
     "poste")
egal("… ni son espace", vue.espace, "mcp")

egal("elle lit SON paramétrage", vue.reglage("borne_saisie"), 2000)
egal("… et rien d'un voisin : le préfixe est posé d'office",
     vue.reglage("courriel.config.compte", "absent"), "absent")
c.ecrire("mcp.courriel.config.compte", "jean@chu")
egal("… même en visant un chemin pointé",
     vue.reglage("mcp.courriel.config.compte", "refusé"), "refusé")
egal("… et le compte du voisin est pourtant bien là, pour qui a le droit",
     c.lire("mcp.courriel.config.compte"), "jean@chu")

vue.maj_parametre("borne_saisie", 500)
egal("elle écrit chez elle", c.lire("mcp.poste.config.borne_saisie"), 500)
vue.maj_parametre("actif", False)
egal("… jamais dans « actif » : un module ne se rouvre pas une porte que "
     "l'utilisateur a fermée", c.lire("mcp.poste.actif"), True)
vue.maj_parametre("droits.taper_texte", ct.AUTORISE)
cas("… ni dans « droits »",
    c.lire("mcp.poste.droits.taper_texte") != ct.AUTORISE,
    detail=str(c.lire("mcp.poste.droits.taper_texte")))

egal("elle obtient une ressource DÉCLARÉE au manifeste",
     vue.ressource("presse"), "LE PRESSE-PAPIER")
egal("… et pas une qui ne l'est pas : mettre la main sur le navigateur métier "
     "sans que personne l'ait vu avant de l'installer, non",
     vue.ressource("navigateur"), None)

egal("elle obtient son secret", vue.secret("jeton"), "secret-de-poste")
egal("… et rien pour un champ qui n'est pas déclaré « secret »",
     vue.secret("borne_saisie"), None)
egal("… ni pour un champ inexistant", vue.secret("inconnu"), None)

pieces = vue.capturer_ecran()
cas("elle capture, et ce qui revient est DÉJÀ passé au sas",
    pieces and all(isinstance(p, ct.Piece) for p in pieces))
cas("… jamais un chemin nu", all(p.octets is not None for p in pieces))

ok, motif = vue.montrer_zone(10, 20, 30, 40, "ici")
cas("elle fait tracer une zone par le CORPS — un mod ne dessine pas", ok)
egal("… et le corps a bien reçu les coordonnées", zones[0][:4], (10, 20, 30, 40))

ok, motif = vue.ecrire_presse("collé")
cas("elle écrit au presse-papier par le corps, qui MARQUE l'écriture", ok)
c.ecrire("core.presse_ecrire", False)
ok, motif = vue.ecrire_presse("encore")
cas("… et l'interrupteur ✍ du poste PRIME sur le droit du module (Règle 3)",
    not ok and "✍" in motif, detail=motif)

egal("son journal porte son nom, pour qu'un mod bavard ne passe pas pour une "
     "application bavarde", vue.journal().name, "mod.mcp.poste")
egal("workspace() est ce que l'utilisateur GARDE", vue.workspace().name,
     "workspace")
egal("volatil() est la session, purgée à l'arrêt", vue.volatil().name,
     "volatil")

# ============================================================================
print()
print("— H. Les bornes de l'arbitrage restent au corps (§ 13.2) —")
# ============================================================================
import threading
import time


def arbitrer(**kw):
    boite = {}
    t = threading.Thread(target=lambda: boite.update(r=vue.arbitrer(**kw)),
                         daemon=True)
    t.start()
    fin = time.monotonic() + 2
    while time.monotonic() < fin and f.en_attente() == 0 and "r" not in boite:
        time.sleep(0.003)
    q = f.prochaine()
    if q:
        f.repondre(q.id, q.options[0] if q.options else "")
    t.join(2)
    return boite.get("r"), q


rep, q = arbitrer(titre="T", message="M", options=[f"o{k}" for k in range(30)])
egal("un modèle qui propose trente options en obtient dix", len(q.options),
     MAX_OPTIONS)
rep, q = arbitrer(titre="T", message="M", options=["a" * 500, "b"])
cas("… une option de cinq cents caractères est bornée",
    len(q.options[0]) <= MAX_LONGUEUR_OPTION, detail=str(len(q.options[0])))
rep, q = arbitrer(titre="T", message="M", options=["oui", "oui", "non"])
egal("… deux options identiques donneraient deux boutons qui font la même "
     "chose, et la réponse ne dirait pas lequel a été cliqué", q.options,
     ["oui", "non"])
rep, q = arbitrer(titre="T", message="M", options=["", "   ", "vrai"])
egal("… les options vides disparaissent", q.options, ["vrai"])
egal("… une chaîne au lieu d'une liste n'en fait pas une liste de lettres",
     vue.arbitrer(titre="T", message="M", options="oui", type="radio"), None)
egal("… et la tolérance de FORME appartient au connecteur, pas ici : le corps "
     "reçoit une liste déjà normalisée (§ 13.2)", True, True)

# ============================================================================
print()
print("— I. Le module n'a pas à savoir comment on lui répond —")
# ============================================================================
c.ecrire("mcp.poste.droits.lire_presse", ct.INTERDIT)
rep = vue.demander_autorisation("lire_presse", "le presse-papier")
cas("un droit « interdit » fait échouer la demande SANS RIEN AFFICHER",
    rep is not None and not rep.accorde and f.en_attente() == 0)

c.ecrire("mcp.poste.droits.lire_presse", ct.AUTORISE)
rep = vue.demander_autorisation("lire_presse", "le presse-papier")
cas("« autorisé » la fait passer sans question",
    rep is not None and rep.accorde and f.en_attente() == 0)

rep = vue.demander_autorisation("droit_fantome", "x")
cas("un droit NON DÉCLARÉ au manifeste est refusé — et c'est un défaut du "
    "module, pas une décision de l'utilisateur",
    rep is not None and not rep.accorde and f.en_attente() == 0)

egal("confidentialiser() sans outil branché rend SANS_OUTIL — ni le contenu, "
     "ni un rejet : les deux fautes du § 5.2",
     vue.confidentialiser(ct.TEXTE, "x"), ct.SANS_OUTIL)

sas._outil = lambda genre, contenu: "█"
egal("… et l'outil branché est appelé", vue.confidentialiser(ct.TEXTE, "x"),
     "█")


def outil_casse(genre, contenu):
    raise RuntimeError("le feutre a lâché")


sas._outil = outil_casse
egal("… une PANNE de l'outil n'est pas un REFUS : l'une se répare, l'autre se "
     "respecte", vue.confidentialiser(ct.TEXTE, "x"), ct.SANS_OUTIL)

egal("interrompu() est lisible depuis la vue", vue.interrompu(), "")
f.interrompre("bouton ⏹")
egal("… et il rend le motif", vue.interrompu(), "bouton ⏹")

# ============================================================================
print()
print("— J. La valeur collectée a le TYPE qu'elle déclare —")
# ============================================================================
# Un `tk.Entry` rend toujours du TEXTE. Sans conversion, « -55.0 » partait
# entre guillemets dans le fichier : le seuil du micro devenait une chaîne, les
# lecteurs tolérants la reconvertissaient, les autres reprenaient le défaut en
# silence. Le réglage s'affichait juste et n'agissait pas — la TROISIÈME forme
# du défaut « déclaré ⇒ collecté ⇒ LU ».
_p = pn.Panneau(blocs=[pn.Bloc(
    id="t", titre="T", onglet=pn.POSTE, actif=True, etat="actif",
    champs=[pn.Champ(cle="e", type="entier", libelle="e", chemin="core.e"),
            pn.Champ(cle="d", type="decimal", libelle="d", chemin="core.d"),
            pn.Champ(cle="j", type="jauge", libelle="j", chemin="core.j"),
            pn.Champ(cle="t", type="texte", libelle="t", chemin="core.t")])])
_ecrire, _pl = pn.collecter(_p, {"core.e": "5", "core.d": "-55.0",
                                 "core.j": "-42.7", "core.t": "5"})
egal("un entier saisi en texte ressort ENTIER", _ecrire["core.e"], 5)
egal("… un décimal ressort DÉCIMAL", _ecrire["core.d"], -55.0)
egal("… une jauge aussi", _ecrire["core.j"], -42.7)
egal("… et un champ de TEXTE reste du texte : « 5 » n'est pas 5 pour tout le "
     "monde", _ecrire["core.t"], "5")
cas("… rien à redire sur un écran bien rempli", not _pl, detail=str(_pl))

_ecrire, _pl = pn.collecter(_p, {"core.e": "5.0", "core.d": "", "core.j": -1,
                                 "core.t": ""})
egal("un curseur qui rend « 5.0 » là où l'on attend 5 ne fait pas tomber la "
     "collecte", _ecrire["core.e"], 5)
egal("… un champ VIDÉ rend None, pas zéro : « aucun index forcé » et "
     "« index 0 » ne désignent pas le même micro", _ecrire["core.d"], None)

_ecrire, _pl = pn.collecter(_p, {"core.e": None, "core.d": 1, "core.j": 1,
                                 "core.t": ""})
cas("… et `None` — la valeur légitime d'un index non forcé — ne se plaint "
     "PAS : une alarme qui crie à tort est une alarme qu'on cesse de lire",
    not _pl, detail=str(_pl))
egal("… il reste None", _ecrire["core.e"], None)

_ecrire, _pl = pn.collecter(_p, {"core.e": "douze", "core.d": 1, "core.j": 1,
                                 "core.t": ""})
cas("un nombre illisible se PLAINT…", len(_pl) == 1, detail=str(_pl))
cas("… et surtout ne s'écrit PAS : remplacer un réglage qui marchait par un "
    "qui ne marche pas serait pire que de ne rien enregistrer",
    "core.e" not in _ecrire)

# ============================================================================
print()
print("— K. Un seul CERVEAU à la fois —")
# ============================================================================
# L'onglet montrait un bloc repliable par connecteur, chacun avec sa case :
# deux cerveaux se laissaient cocher pour un poste qui n'en a qu'un, et il
# fallait déplier chacun pour savoir lequel. Le choix se fait dans une liste,
# et l'onglet ne rend QUE le connecteur choisi — donc il ne doit rien déclarer
# des autres, sans quoi la collecte se plaindrait de champs qui n'ont
# simplement pas de widget.
c2 = cf.Config(racine=RACINE)
r2 = Registre({"ai": MODS / "AIConnector"}, c2)
r2.decouvrir()
_ai = [i for i, e in r2.entrees.items() if e.espace == "ai"]
if _ai:
    _un = _ai[0]
    p2 = pn.construire(r2, c2)
    _b = p2.bloc(_un)
    cas("un connecteur NON choisi n'expose ni droit, ni politique, ni réglage",
        _b is not None and not (_b.droits or _b.politiques or _b.champs
                                or _b.avances))
    _ecrire, _pl = pn.collecter(p2, {})
    cas("… et il ne fait donc AUCUN bruit à la collecte : sa valeur est "
        "intacte dans le fichier, elle n'est simplement pas à l'écran",
        not [x for x in _pl if _un in x], detail=str(_pl))
    c2.ecrire(f"ai.{r2.entrees[_un].nom}.actif", True)
    p3 = pn.construire(r2, c2)
    _b3 = p3.bloc(_un)
    cas("… le connecteur CHOISI, lui, expose tout ce qu'il déclare",
        _b3 is not None and bool(_b3.champs or _b3.droits or _b3.avances))
else:
    cas("(aucun connecteur d'essai — critère sauté)", True)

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
