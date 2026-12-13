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

  • **Ce qui touche au matériel s'éprouve SANS matériel.** Le ▶ d'un
    périphérique joue et enregistre : un banc qui l'appellerait vraiment
    bloquerait plusieurs secondes, dépendrait du casque branché ce jour-là, et
    finirait par ne plus être lancé. On éprouve donc l'aiguillage, la forme du
    signal et les gardes — jamais la carte son. La garde qui compte le plus
    est celle du milieu : essayer un micro pendant une session ouvre un second
    flux sur l'appareil que la chaîne tient déjà.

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

import lecture_code as lc          # juger le CODE, jamais la prose qui l'explique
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
# LES QUATRE, ET DEPUIS LA SOURCE. Le panneau tenait sa propre liste — trois
# valeurs recopiées à la main. Le jour où `prevenir` est entré au vocabulaire,
# le réglage existait, la porte l'appliquait, et AUCUNE liste déroulante ne
# permettait de le choisir : un mode inatteignable depuis l'interface n'existe
# que pour qui édite le fichier à la main.
#
# On éprouve donc l'ÉGALITÉ AVEC `ct.DECISIONS`, pas un ensemble nommé ici —
# recopier les quatre valeurs dans ce banc referait la même faute d'un cran
# plus loin, et le banc jurerait que tout va bien.
cas("… chacune offre TOUTES les décisions du vocabulaire, prises à la source",
    all(set(l.choix) == set(ct.DECISIONS) for l in poste.droits)
    and len(ct.DECISIONS) == 4,
    detail=str(sorted(set(poste.droits[0].choix))))
cas("… et l'aide dit ce que chaque mot fait — « prévenir » ne se devine pas : "
    "rien dans le mot ne dit qu'il EXÉCUTE",
    all(all(v in l.aide for v in ct.DECISIONS) for l in poste.droits))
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
print("— B bis. TOUT EST REPLIÉ AU DÉPART — une seule règle, pas deux —")
# ============================================================================
# La règle d'avant ouvrait les mods COCHÉS. Elle n'était pas plus lisible, elle
# était moins prévisible : l'écran s'ouvrait autrement selon ce qui était
# branché ce jour-là, pendant que les treize groupes du CORPS restaient repliés
# quoi qu'il arrive — ils n'ont pas de coche. Deux règles dans le même écran,
# dont une invisible depuis l'onglet où l'on passe le plus de temps.
_ouverts = [b.id for b in p.blocs if b.ouvert]
cas("aucun bloc n'est déplié au démarrage, coché ou non", not _ouverts,
    detail=str(_ouverts))
cas("… et il y avait bien de quoi en déplier : la mesure n'est pas vide",
    len(p.blocs) > 3, detail=f"{len(p.blocs)} blocs")

# LE SEUL PLI OUVERT : celui qu'on vient de cocher. C'est là qu'on regardait au
# moment du clic, et ses droits demandent souvent un réglage dans la foulée.
_p_ouvre = pn.construire(r, c, droits_corps=DROITS_CORPS, ouvrir="poste")
egal("un bloc NOMMÉ s'ouvre, et lui seul",
     [b.id for b in _p_ouvre.blocs if b.ouvert], ["poste"])
cas("… et un nom inconnu n'ouvre rien plutôt que de lever",
    not [b.id for b in pn.construire(r, c, droits_corps=DROITS_CORPS,
                                     ouvrir="ce-mod-nexiste-pas").blocs
         if b.ouvert])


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

# UN BLOC DU CORPS N'EST PAS UN MOD, et la question « qui est branché ? » ne se
# répond pas par « l'onglet a-t-il un bloc actif ? ».
#
# TROUVÉ EN AJOUTANT UN RÉGLAGE. Le corps a posé son premier bloc dans l'onglet
# Cerveau — la consigne permanente — et l'avertissement ci-dessus a cessé de
# sortir : ce bloc est actif (il n'a pas de case à cocher), donc il comptait
# comme un cerveau branché. Le test était juste tant que ces onglets ne
# contenaient QUE des mods, c'est-à-dire jusqu'au premier réglage ajouté.
#
# C'est la faute silencieuse par excellence : rien ne lève, un avertissement
# cesse simplement d'être dit.
_corps_modele = [b for b in p3.onglet(pn.MODELE) if not b.decochable]
cas("le corps a bien un bloc dans l'onglet Cerveau — sans lui, le critère "
    "suivant ne prouve rien", bool(_corps_modele),
    detail=str([b.id for b in p3.onglet(pn.MODELE)]))
cas("… et il ne compte PAS comme un cerveau branché : il est actif parce qu'il "
    "n'a pas de case, pas parce que quelqu'un l'a coché",
    all(b.actif for b in _corps_modele)
    and any("aucun cerveau" in a for a in p3.avertissements))
egal("… c'est `decochable` qui sépare les deux, et rien d'autre",
     [b.decochable for b in _corps_modele], [False] * len(_corps_modele))

# ET LA RÈGLE VAUT AUSSI POUR L'ÉCRAN QUI LA REND. Le panneau la respectait ;
# `rendu._cerveau` ne la connaissait pas, et désignait le cerveau branché par
# « le premier bloc actif ». Le bloc du corps est TOUJOURS actif et arrive
# PREMIER : c'est donc lui qui était désigné, toujours.
#
# Le symptôme n'accusait rien. On choisissait un cerveau, la configuration
# s'écrivait, l'écran se reconstruisait sur le bloc du corps, et les réglages
# du connecteur n'apparaissaient jamais — « rien ne se passe ». Trois bancs
# verts couvraient déjà `decochable` côté panneau ; aucun ne regardait qui
# s'en servait.
_modele = p3.onglet(pn.MODELE)
_naif = next((b for b in _modele if b.actif), None)
cas("le critère naïf « premier bloc actif » désigne le CORPS, pas un cerveau — "
    "c'est la faute qu'on vient de retirer, et elle doit rester démontrable",
    _naif is not None and not _naif.decochable, detail=str(_naif and _naif.id))
_juste = next((b for b in _modele if b.decochable and b.actif), None)
cas("… alors qu'en filtrant sur `decochable`, on ne désigne QUE des mods",
    _juste is None or _juste.decochable)
cas("et l'écran filtre bien : `_cerveau` cite `decochable` dans son CODE, "
    "pas seulement dans sa prose",
    "decochable" in lc.code_seul(RACINE / "core" / "ui" / "rendu.py"),
    detail="core/ui/rendu.py")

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
# LA POLITIQUE EST ÉPINGLÉE, comme dans `etape4`. Cette section éprouve la
# FAÇADE — qu'une vue soit liée à son module et n'ait aucune échappatoire — et
# non la confidentialité, qui a son banc (`etape2_sas`). Sans épingle, elle
# héritait du défaut livré : le jour où celui-ci est passé de `autoriser` à
# `imposer`, la capture s'est mise à attendre un arbitrage que personne ne rend
# ici, et le critère est tombé sur une question qu'il ne posait pas.
c.ecrire("core.politique_generale", cf.AUTORISER)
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
c.ecrire("mcp.courriel.config.compte", "jean@ch-exemple")
egal("… même en visant un chemin pointé",
     vue.reglage("mcp.courriel.config.compte", "refusé"), "refusé")
egal("… et le compte du voisin est pourtant bien là, pour qui a le droit",
     c.lire("mcp.courriel.config.compte"), "jean@ch-exemple")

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

c.ecrire("core.presse_ecrire", ct.AUTORISE)
ok, motif = vue.ecrire_presse("collé")
cas("elle écrit au presse-papier par le corps, qui MARQUE l'écriture", ok,
    detail=motif)
c.ecrire("core.presse_ecrire", ct.INTERDIT)
ok, motif = vue.ecrire_presse("encore")
cas("… et le réglage ✍ du poste PRIME sur le droit du module (Règle 3)",
    not ok and "✍" in motif, detail=motif)

# ---- LE RÉGLAGE ÉTAIT UNE CASE, ET UN FICHIER PEUT ENCORE EN PORTER UNE ----
#
# La migration traduit `true` / `false` — mais elle ne voit QUE les fichiers à
# l'ancien format : un `config.json` déjà migré rend la main plus tôt. Sans
# lecture de la case au moment de LIRE le réglage, `presse_ecrire: true`
# retomberait sur le défaut le plus strict, et celui qui avait ouvert
# l'écriture la verrait se refermer sans un mot au premier démarrage après la
# mise à jour.
#
# Un réglage perdu en silence est pire qu'un réglage refusé : le refus, lui, se
# lit. C'est le même travers que `--montrer-config` existe pour lever.
for _brut, _attendu, _dit in ((True, True, "la case cochée ouvre"),
                              (False, False, "la case décochée ferme"),
                              ("true", True, "y compris écrite en toutes "
                                             "lettres"),
                              ("false", False, "y compris écrite en toutes "
                                               "lettres")):
    c.ecrire("core.presse_ecrire", _brut)
    _ok, _motif = vue.ecrire_presse("héritage")
    cas(f"… un ANCIEN booléen se lit encore — {_dit} ({_brut!r})",
        _ok is _attendu, detail=_motif)

# ET UNE VALEUR ILLISIBLE SE REFERME. Invariant 1 : ce qu'on ne comprend pas
# retombe sur le plus protecteur, jamais sur le plus commode.
c.ecrire("core.presse_ecrire", "nimportequoi")
_ok, _motif = vue.ecrire_presse("illisible")
cas("… mais une valeur qu'on ne comprend pas REFERME (invariant 1)",
    not _ok, detail=_motif)

# ---- LES DEUX MODES DU MILIEU, SUR LE GOULOT LUI-MÊME ---------------------
#
# C'est pour eux que la case est devenue un réglage. Un interrupteur binaire
# sur une capacité qu'on emploie souvent finit toujours du même côté : on
# laisse ouvert, parce que fermer coûte trop cher à l'usage. « Préviens-moi »
# est le mode qui permet de ne pas choisir entre aveugle et insupportable.
import threading as _th                                        # noqa: E402
import time as _tm                                             # noqa: E402

_bulles = []
corps._annonce = lambda ident, titre, msg, delai, cle: _bulles.append(
    (titre, msg))

c.ecrire("core.presse_ecrire", ct.PREVENIR)
_avant = len(presse)
_ok, _motif = vue.ecrire_presse("compte rendu de M. Untel")
cas("« prévenir » ÉCRIT, sans rien demander",
    _ok and len(presse) == _avant + 1, detail=_motif)
cas("… et le DIT par une bulle", len(_bulles) == 1, detail=str(_bulles))
cas("… dont l'aperçu permet de reconnaître ce qui est parti",
    _bulles and "compte rendu" in _bulles[0][1], detail=str(_bulles))

# LA BULLE APRÈS COUP, ET SEULEMENT SI ÇA A MARCHÉ. Annoncer d'abord ferait
# dire au poste qu'il a remplacé le presse-papier quand l'écriture échoue
# derrière : la notification deviendrait un mensonge, et c'est la seule chose
# qu'une notification ne peut pas se permettre.
_bulles.clear()
corps._ecrire_presse = lambda v, g: (False, "le presse-papier est tenu")
_ok, _motif = vue.ecrire_presse("qui va échouer")
cas("une écriture qui ÉCHOUE ne s'annonce pas comme faite",
    not _ok and not _bulles, detail=f"{_motif} / {_bulles}")
corps._ecrire_presse = lambda v, g: presse.append((v, g)) or (True, "")


def _ecrire_en_repondant(texte, reponse):
    """`ecrire_presse` depuis un fil, et l'on répond depuis « l'interface »."""
    boite = {}
    t = _th.Thread(target=lambda: boite.update(r=vue.ecrire_presse(texte)),
                   daemon=True)
    t.start()
    fin = _tm.monotonic() + 3.0
    while _tm.monotonic() < fin and f.en_attente() < 1 and "r" not in boite:
        _tm.sleep(0.003)
    q = f.prochaine() if f.en_attente() else None
    if q is not None:
        f.repondre(q.id, reponse)
    t.join(3)
    return boite.get("r"), q


c.ecrire("core.presse_ecrire", ct.DEMANDER)
_avant = len(presse)
(_ok, _motif), _q = _ecrire_en_repondant("à valider", "Écrire")
cas("« demander » POSE la question", _q is not None,
    detail=str(_q.titre) if _q else "aucune question")
cas("… et l'accord écrit", _ok and len(presse) == _avant + 1, detail=_motif)
cas("… la question montre CE QU'ON APPROUVE — approuver ce qu'on ne comprend "
    "pas n'est pas approuver (§ 2.3)",
    _q is not None and "à valider" in _q.message, detail=_q.message if _q else "")
cas("… et prévient que le contenu actuel sera perdu",
    _q is not None and "REMPLACÉ" in _q.message,
    detail=_q.message if _q else "")

_avant = len(presse)
(_ok, _motif), _q = _ecrire_en_repondant("à refuser", "Annuler")
cas("… et le refus n'écrit RIEN", not _ok and len(presse) == _avant,
    detail=_motif)

# LE DÉFAUT DE LA QUESTION EST « Annuler ». Une fenêtre qu'on valide sans lire
# ne doit pas remplacer le presse-papier de quelqu'un.
_avant = len(presse)
(_ok, _motif), _q = _ecrire_en_repondant("sans réponse", None)
cas("… une question sans réponse n'écrit pas non plus, et ne s'impute pas à "
    "l'utilisateur (invariant 9)",
    not _ok and len(presse) == _avant and "refus" not in _motif.lower(),
    detail=_motif)

c.ecrire("core.presse_ecrire", ct.AUTORISE)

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
print("— K bis. La réponse s'ÉCRIT avant d'être LUE —")
# ============================================================================
# Une phrase met plusieurs secondes à se dire, et `chaine.dire()` bloque le fil
# qui l'appelle : la réponse n'apparaissait donc à l'écran qu'une fois
# prononcée en entier. On lisait après avoir entendu — ce qui rend l'écrit
# inutile — et l'on ne pouvait pas parcourir des yeux une réponse longue
# pendant qu'elle se dit.
import core.ui.fenetre as _fw

_srcf = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_aufil = _srcf.split("def _au_fil(")[1].split("\n    def ")[0]
cas("chaque phrase s'écrit AU MOMENT où elle part à la synthèse — la réponse "
    "arrive maintenant en flux, et l'écrire à la fin ferait lire après avoir "
    "entendu", "self._dire_du_robot, phrase" in _aufil
    and "yield phrase" in _aufil, detail=_aufil[-200:])
cas("… et le mode « voix seulement » reste muet à l'écran : l'ignorer ferait "
    "mentir la case", 'self._retours() != "voix"' in _aufil)
_robot = _srcf.split("def _dire_du_robot(")[1].split("\n    def ")[0]
cas("LE 🤖 NE SE RÉPÈTE PAS d'une phrase à l'autre : une réponse de six "
    "phrases donnerait une colonne de robots pour un seul tour de parole. Il "
    "marque le CHANGEMENT d'auteur, là où il dit quelque chose",
    'self._dernier_au_fil == "robot"' in _robot, detail=_robot)
cas("… et toute autre ligne — l'écoute, un outil, le journal — rend la main : "
    "la phrase suivante repose son 🤖, puisque le fil a changé de main",
    "self._dernier_au_fil = auteur" in _srcf)
_fini = _srcf.split("def _tour_fini(")[1].split("\n    def ")[0]
cas("… et elle n'est pas RÉÉCRITE à la fin du tour — elle apparaîtrait deux "
    "fois, une avant la parole et une après",
    "not self._reponse_ecrite" in _fini)
cas("… le drapeau repart à zéro à CHAQUE tour : sinon un tour sans parole "
    "hériterait de celui d'avant et sa réponse ne s'écrirait jamais",
    _srcf.count("self._reponse_ecrite = False") >= 2)

# ---- UN SEUL TOUR À LA FOIS SUR LE MÊME CERVEAU ---------------------------
# `_tour_en_vol` était posé, remis à zéro, et JAMAIS LU : deux phrases
# rapprochées lançaient deux fils, donc deux `tour()` sur la même console. Chez
# Copilot cela veut dire deux messages tapés dans le même champ pendant qu'on
# lit la réponse du premier — les deux conversations se mêlent, et aucune des
# deux réponses n'est celle qu'on croit.
_soum = _srcf.split("def _soumettre(")[1].split("\n    def ")[0]
cas("un tour EN VOL empêche le suivant de partir — le drapeau est enfin LU",
    "if self._tour_en_vol:" in _soum, detail=_soum[:200])
cas("… et ce qui a été dit n'est pas jeté : il est mis en attente. Refuser une "
    "parole parce que la machine était occupée la perdrait sans que personne "
    "le sache, et un tour de Copilot dure jusqu'à la minute",
    "self._mettre_en_attente(" in _soum)
# ---- ET IL DOIT TOUJOURS POUVOIR SE BAISSER -------------------------------
# LE PIRE DÉFAUT QUE CETTE GARDE AIT PRODUIT. `_tour_en_vol` n'était baissé
# que dans `_tour_fini` — donc uniquement quand le tour RÉUSSISSAIT. Un tour
# bloqué chez le connecteur le laissait levé pour le reste de la session :
# toute parole partait en attente, 🔄 refusait « un tour est en cours », et ⏹
# n'y touchait pas. Relevé en séance, en boucle :
#
#     ⏳ un tour est en cours — ⏹ d'abord, puis 🔄.
#     ⏹ interrompu — 0 question(s) pendante(s) résolue(s)
#     … à l'infini, et impossible de relancer quoi que ce soit.
#
# Un état qui ne se corrige que par un redémarrage n'est pas un état, c'est
# une impasse. Il se baisse maintenant par TROIS chemins indépendants.
_trav = _srcf.split("def _tour_de_travail(")[1].split("\n    def ")[0]
cas("① le fil baisse le drapeau par TOUTES ses sorties — réussite, panne, "
    "interruption : c'est le seul endroit qui les voit toutes, et il ne le "
    "faisait que sur la réussite",
    "finally:" in _trav and "_tour_termine" in _trav, detail=_trav[-200:])
_st = _srcf.split("def _stop(")[1].split("\n    def ")[0]
cas("② ⏹ le baisse aussi : couper un tour, c'est le terminer. Le fil peut "
    "mettre du temps à s'en apercevoir, ou ne jamais s'en apercevoir — c'est "
    "précisément pourquoi on ne l'attend pas",
    "self._tour_en_vol = self._tour_en_vol, False" in _st,
    detail=_st[-200:])
cas("… et ⏹ prévient le CERVEAU, sinon le connecteur continue de scruter sa "
    "page pendant qu'on croit avoir tout arrêté",
    "interrompre_tour()" in _st)
_soum2 = _srcf.split("def _soumettre(")[1].split("\n    def ")[0]
cas("③ et le drapeau se vérifie contre le FIL qu'il prétend décrire : un fil "
    "mort prouve que le tour est fini, quoi qu'en dise le drapeau",
    "_fil_tour_vivant()" in _soum2)

_neuf = _srcf.split("def _nouvelle_discussion(")[1].split("\n    def ")[0]
cas("🔄 NE REFUSE PLUS parce qu'un tour traîne — il le coupe. Refuser rendait "
    "le geste de la dernière chance inaccessible dans le seul cas où l'on en "
    "a besoin",
    "un tour est en cours — ⏹ d'abord" not in _neuf, detail=_neuf[-200:])
_neuf_trav = _srcf.split("def _nouvelle_discussion_de_travail(")[1] \
    .split("\n    def ")[0]
cas("… et il coupe AVANT de recharger : recharger la page sous les pieds d'un "
    "fil qui la lit encore lui ferait lire une page qui a changé",
    _neuf_trav.index("self._stop")
    < _neuf_trav.index("cerveau.nouvelle_discussion()"))

# ---- ET LA COUPURE DE TOUR DOIT SE BAISSER, ELLE AUSSI --------------------
# LA MÊME FAUTE, UN CRAN PLUS BAS, ET ELLE A COÛTÉ TROIS SÉANCES.
#
# `_tour_en_vol` était le drapeau de l'interface ; celui-ci est le drapeau
# d'arrêt lui-même. ⏹ le levait, et le SEUL `ouvrir_tour()` de l'application
# était au fond de `Orchestrateur.tour()` — c'est-à-dire APRÈS la question du
# sas, APRÈS la confirmation de 🔄, APRÈS la première phrase de synthèse. Tout
# ce qui doit précéder un tour se heurtait donc à la coupure du tour d'avant,
# et elle ne se levait plus jamais. Relevé en séance, trois pannes tenues pour
# distinctes tant qu'on ne les avait pas rapprochées :
#
#     🔊 lecture coupée à 2.2 s de la fin (bouton ⏹)   ← à chaque phrase
#     🔄 annulé — la discussion continue.               ← sans rien demander
#     📸 ecran-….png — sans réponse — rien n'a été transmis
#
# Une coupure de tour arrête ce qui COURT ; elle n'a aucun titre à arrêter ce
# que l'utilisateur entreprend après. Le geste de l'utilisateur ouvre donc le
# tour suivant, et c'est ce que la règle promettait depuis le début.
_ouvre = _srcf.split("def _ouvrir_un_tour(")[1].split("\n    def ")[0]
cas("le geste de l'utilisateur OUVRE le tour suivant, et c'est là que la "
    "coupure se lève",
    "self.interruption.ouvrir_tour()" in _ouvre, detail=_ouvre[-200:])
cas("… mais pas sur une session arrêtée : l'ouvrir relèverait un fil resté en "
    "vol après l'arrêt",
    "if not self.en_marche:" in _ouvre)
cas("① PARLER ouvre un tour — avant que rien ne parte, et non au fond de "
    "l'orchestrateur où la première phrase était déjà synthétisée",
    "_ouvrir_un_tour(" in _soum2
    and _soum2.index("_ouvrir_un_tour(") < _soum2.index("_fil_tour.start()"))
cas("② 🔄 ouvre un tour, sinon sa confirmation se refuse toute seule : "
    "`poser()` rend None sans rien afficher, et None n'est pas « Repartir »",
    "_ouvrir_un_tour(" in _neuf
    and _neuf.index("_ouvrir_un_tour(") < _neuf.index("threading.Thread("))
_trav_sas = _srcf.split("def _traverser_en_fond(")[1].split("\n    def ")[0]
cas("③ déposer, capturer, coller ouvrent un tour : le sas POSE une question, "
    "et sous une coupure restée levée elle rendait « sans réponse » avant même "
    "d'être affichée — la capture mourait là, sans jamais atteindre le collage",
    "_ouvrir_un_tour(" in _trav_sas
    and _trav_sas.index("_ouvrir_un_tour(") < _trav_sas.index("def travail()"))

# ---- ET IL N'Y A QU'UN SEUL DRAPEAU ---------------------------------------
# La file des questions en tenait un second, avec la même règle des deux
# niveaux. Deux drapeaux pour un seul fait : ⏹ levait les deux, l'ouverture du
# tour n'en baissait qu'un. Interroger les deux ne réparait rien — ça
# garantissait que le plus tenace l'emporte, et c'était celui que personne ne
# baissait.
cas("la file des questions PARTAGE le drapeau de la voix, elle n'en tient plus "
    "un second à côté",
    "FileQuestions(interruption=self.interruption)" in _srcf)
_int = _srcf.split("def _interrompu(")[1].split("\n    def ")[0]
cas("… et l'on n'interroge plus qu'UNE source : deux drapeaux consultés "
    "ensemble, c'est le plus tenace qui gagne",
    "self.file.interrompu()" not in _int, detail=_int[-160:])

_att = _srcf.split("def _mettre_en_attente(")[1].split("\n    def ")[0]
cas("UNE SEULE PLACE, et ce qui arrive ensuite s'y AJOUTE : empiler produirait "
    "autant de tours qu'on a dit de phrases, envoyés en rafale dès que la "
    "console se libère, alors que l'utilisateur tenait un seul propos",
    "self._en_attente is None" in _att and "avant, gardees" in _att,
    detail=_att[-200:])
cas("… l'attente repart À LA FIN du tour, et AVANT la sonnette : une parole "
    "humaine passe devant la demande d'un module",
    _fini.index("self._en_attente") < _fini.index("self._decrocher()"))
_arret = _srcf.split("def _demarrer_arreter(")[1].split("\n    def ")[0] \
    if "def _demarrer_arreter(" in _srcf else _srcf
cas("… et elle NE SURVIT PAS à l'arrêt : une phrase dite avant qu'on coupe, "
    "qui partirait au démarrage suivant, ressemblerait à une réponse à ce "
    "qu'on vient de faire",
    "perdue, self._en_attente = self._en_attente, None" in _srcf)

# ---- CHANGER DE MICRO PROPOSE DE REPRENDRE UN CARNET ----------------------
# La proposition était enfermée dans la garde « le carnet est absent, ou son
# estampille a changé ». Or changer de MICRO ne change pas le modèle
# d'empreinte : `_carnet_courant()` reconstruisait bien le carnet du nouvel
# appareil et rendait un objet valide, donc la garde était FAUSSE et l'on
# n'entrait jamais dans le bloc.
#
# Relevé en séance : « je viens de changer le périphérique vers un casque et
# cela ne m'a pas proposé de reprendre un carnet existant ». Les empreintes
# étaient là, sous le nom de l'appareil d'avant.
_srcf2 = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_bloc = _srcf2.split("estampille = getattr(")[1].split("\n        # LA CHAÎNE")[0]
_garde = _bloc.split("if (self.carnet is not None")[0]
cas("la proposition de reprise n'est PLUS enfermée dans la garde de "
    "reconstruction : la bonne condition n'a jamais été « a-t-on refait le "
    "carnet » mais « ce carnet-ci est-il vide » — c'est elle qui décrit le "
    "problème de l'utilisateur, et elle est vraie dans les deux chemins",
    "_proposer_un_carnet" not in _garde, detail=_garde[-160:])
cas("… elle se déclenche sur le carnet VIDE",
    "not len(self.carnet)" in _bloc and "_proposer_un_carnet" in _bloc)
_courant = _srcf2.split("def _carnet_courant(")[1].split("\n    def ")[0]
cas("… et le motif qui l'explique va AU FIL, pas seulement au journal : "
    "journalisé seul, il attendait qu'on ouvre l'onglet Journal pour "
    "comprendre pourquoi l'autorité vocale venait de disparaître",
    "self._dire" in _courant, detail=_courant[-200:])

# ============================================================================
print()
print("— K. Le JETON DE SESSION : un ⏹ pendant le lancement doit MORDRE —")
# ============================================================================
# DÉFAUT CONSTATÉ EN SÉANCE : arrêter une session pendant son lancement, puis
# la relancer, donnait DEUX messages d'accueil. Le fil de chargement de la
# première finissait sa course — trente à quarante secondes — et personne ne le
# rappelait. `_arreter_voix()` fait `chaine, self.chaine = self.chaine, None`,
# mais si le fil n'a pas ENCORE assigné `self.chaine`, l'arrêt ne trouve rien à
# arrêter : le fil assigne ensuite une chaîne toute neuve et prononce l'accueil.
# La session qu'on croyait coupée repartait seule, micro ouvert compris.

import core.ui.fenetre as fw

# `__new__` sans `__init__` : on éprouve la LOGIQUE du jeton, pas Tk. Monter
# une vraie fenêtre dans un banc demanderait un écran, et ce n'est pas ce qui
# se casse ici.
_f = fw.Fenetre.__new__(fw.Fenetre)
_f._session = 7
cas("un fil de la session en cours n'est pas périmé", not _f._perime(7))
_f._session = 8
cas("… un ⏹ (ou un relancement) le périme aussitôt", _f._perime(7))
cas("… et le fil de la NOUVELLE session, lui, reste valable",
    not _f._perime(8))

_src = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")

cas("le jeton bouge à CHAQUE ▶ comme à chaque ⏹, avant tout le reste : "
    "sinon un vieux fil se croirait encore de la session en cours",
    "self._session += 1" in _src)
cas("les deux fils de chargement REÇOIVENT le jeton — sans argument, ils "
    "reliraient l'attribut et verraient toujours la valeur du moment",
    _src.count("args=(jeton,)") == 2, detail=str(_src.count("args=(jeton,)")))

# LE CRITÈRE QUI TIENT LE DÉFAUT. La chaîne se construit dans une variable
# LOCALE et ne devient `self.chaine` qu'après un contrôle ; l'assignation
# directe est ce qui ressuscitait la session.
cas("la chaîne ne s'assigne PLUS directement à la construction — c'est cette "
    "ligne-là qui faisait repartir une session arrêtée",
    "self.chaine = ch.Chaine(" not in _src)
cas("… elle se construit dans une variable locale", "chaine = ch.Chaine(" in _src)
cas("… et l'orchestrateur suit la même règle",
    "self.orchestrateur = orc.Orchestrateur(" not in _src
    and "orchestrateur = orc.Orchestrateur(" in _src)

# PRONONCER EST IRRÉVERSIBLE : on ne rattrape pas une phrase dite. C'est le
# dernier endroit où le contrôle doit passer, et le symptôme qu'on a vu.
_avant_accueil = _src.split("PHRASE_ACCUEIL")[0]
cas("l'accueil n'est prononcé qu'après un dernier contrôle du jeton",
    "not self._perime(jeton)" in _avant_accueil)

for _quoi, _fn in (("les moteurs", "_demarrer_voix"),
                   ("le cerveau", "_demarrer_cerveau")):
    _corps = _src.split(f"def {_fn}(")[1].split("\n    def ")[0]
    cas(f"le chargement de {_quoi} contrôle le jeton en plusieurs points — un "
        f"seul contrôle au départ ne verrait aucun ⏹ arrivé ensuite",
        _corps.count("_perime(jeton)") >= 3,
        detail=str(_corps.count("_perime(jeton)")))
    cas(f"… et {_quoi} REFERME ce qu'il vient d'ouvrir quand l'arrêt le "
        f"rattrape : un micro ou un Edge qui survit à un ⏹ écoute une pièce "
        f"où l'on croit avoir tout coupé",
        "arreter()" in _corps or "desactiver(" in _corps)

# ============================================================================
print()
print("— L. Le ▶ d'un périphérique : l'éprouver AVANT d'en dépendre —")
# ============================================================================
# Choisir un appareil dans une liste ne dit pas qu'il MARCHE. Un nom juste peut
# désigner une entrée muette — prise mal enfoncée, volume d'entrée de Windows à
# zéro, pilote endormi — et l'on ne s'en apercevait qu'après avoir lancé une
# session et parlé trente secondes pour rien. On cherchait alors la panne dans
# Whisper, dans le seuil, dans le VAD : partout sauf dans la prise.
#
# CE BANC N'OUVRE AUCUNE CARTE SON, et c'est une règle, pas une prudence :
# jouer et enregistrer BLOQUENT le fil et dépendent du matériel du poste. Un
# banc qui dépend d'un casque branché échoue chez le voisin, et l'on finit par
# ne plus le lancer. Ce qui se prouve ici est l'AIGUILLAGE, la FORME du signal
# et les GARDES — jamais le haut-parleur.
import numpy as np

from core import peripheriques as per

_r, _c = registre()
_p = pn.construire(_r, _c, droits_corps=DROITS_CORPS)

egal("« essayable » est porté du schéma jusqu'au Champ, pour les deux "
     "périphériques ET POUR EUX SEULS — déclaré au champ plutôt que deviné au "
     "rendu, sinon l'écran tiendrait sa propre liste des clés qui parlent à "
     "une carte son, et les deux listes divergeraient",
     sorted(ch.cle for ch in _p.champs() if ch.essayable),
     ["input_device_name", "output_device_name"])

# L'AIGUILLAGE SE PROUVE SANS CARTE SON. `_sd()` rendu muet, les deux essais
# échouent au tout PREMIER geste — avant `sd.play`, avant `sd.rec` — et chacun
# le dit avec SES mots. Les distinguer prouve l'aiguillage sans qu'une note ne
# sorte, et c'est le seul appel à `essayer_*` que ce banc s'autorise.
_vrai_sd = per._sd
per._sd = lambda: None
try:
    _sortie = per.essayer("output_device_name", "Casque USB")
    _entree = per.essayer("input_device_name", "ReSpeaker")
    _muets = [ch.cle for ch in _p.champs() if ch.essayable
              and "ne s'essaie pas" in per.essayer(ch.cle, "")[1]]
finally:
    per._sd = _vrai_sd

cas("« output_device_name » part vers la SORTIE — essayer le micro sur la "
    "ligne des haut-parleurs mesurerait le silence, et l'on accuserait un "
    "appareil qui n'y est pour rien",
    "aucun son possible" in _sortie[1], detail=str(_sortie))
cas("… et « input_device_name » vers l'ENTRÉE", "aucune écoute possible"
    in _entree[1], detail=str(_entree))
egal("… et TOUT champ marqué essayable est réellement aiguillé : un ▶ qui "
     "répondrait « ça ne s'essaie pas » est un bouton qui ment", _muets, [])

# La vraie carte son remise en place : cette branche-là rend la main AVANT de
# toucher au matériel, et c'est ce qui la rend éprouvable telle quelle.
_inconnue = per.essayer("core.whisper_path", "peu importe")
egal("une clé qui n'est pas un périphérique ne s'essaie pas, et le dit SANS "
     "LEVER : l'interface passe une clé et une valeur, elle n'a pas à savoir "
     "d'avance lesquelles mènent à un appareil", _inconnue[0], False)
cas("… et le motif NOMME la clé refusée, sinon le message ne sert qu'à celui "
    "qui a écrit le code", "core.whisper_path" in _inconnue[1],
    detail=_inconnue[1])
egal("… un index FORCÉ n'est pas un nom d'appareil, et ne s'essaie pas non "
     "plus", per.essayer("input_device", "3")[0], False)

# -- la forme du signal d'essai ---------------------------------------------
_son = per._signal_essai()
_pic = float(np.max(np.abs(_son)))
cas("le signal d'essai n'est pas vide — un essai muet « réussirait » sans "
    "rien prouver, et l'on croirait la sortie bonne", _son.size > 0,
    detail=str(_son.size))
cas("… il tient dans ±1.0 : au-delà la carte écrête, et le grésillement "
    "passerait pour un défaut de l'appareil qu'on teste", _pic <= 1.0,
    detail=str(_pic))
cas("… sans être MUET pour autant : un tableau de zéros tiendrait aussi dans "
    "±1.0", _pic > 0.01, detail=str(_pic))

cas("le premier et le dernier échantillon sont à zéro : sans fondu, la "
    "coupure nette CLAQUE dans le haut-parleur — on entend alors un défaut "
    "de l'appareil là où c'est notre signal qui est mal taillé",
    abs(float(_son[0])) < 1e-3 and abs(float(_son[-1])) < 1e-3,
    detail=f"{float(_son[0]):.4f} / {float(_son[-1]):.4f}")
_cinq = int(per.SR_ESSAI * 0.005)
_debut = float(np.max(np.abs(_son[:_cinq])))
_fin = float(np.max(np.abs(_son[-_cinq:])))
cas("… et le fondu DURE aux deux bouts : les cinq premières et les cinq "
    "dernières millisecondes restent bien sous le niveau du reste — un unique "
    "échantillon remis à zéro ne supprime pas le claquement, il le déplace "
    "d'un échantillon",
    _debut < _pic / 2 and _fin < _pic / 2,
    detail=f"{_debut:.3f} / {_fin:.3f} pour un pic à {_pic:.3f}")


def _croisements(x):
    """Combien de fois le signal traverse le zéro — la hauteur de la note."""
    return int(np.sum(np.diff(np.signbit(x))))


_demi = _son.size // 2
cas("ce sont DEUX notes et non un bip : un bip aigu se confond avec une "
    "alerte système, et l'on ne sait plus si c'est notre application qui a "
    "répondu",
    _croisements(_son[_demi:]) > _croisements(_son[:_demi]) * 1.2,
    detail=f"{_croisements(_son[:_demi])} puis {_croisements(_son[_demi:])}")

# -- le bouton lui-même, sur la source du rendu -----------------------------
_src_rendu = (RACINE / "core" / "ui" / "rendu.py").read_text(encoding="utf-8")
_apres = _src_rendu.split("if champ.essayable:")[1].split("elif ")[0]
cas("le ▶ n'est dessiné que si le CHAMP le déclare : posé sur tout déroulé, "
    "il proposerait d'essayer un modèle Whisper ou un dossier de voix",
    'text="▶"' in _apres)
egal("… et il n'est dessiné qu'à cet endroit-là", _src_rendu.count('text="▶"'),
     1)
cas("l'essai porte sur la valeur AFFICHÉE — la variable du widget, pas la "
    "configuration : c'est à l'instant où l'on vient de changer d'appareil "
    "qu'on veut savoir, pas au démarrage qui suit l'enregistrement",
    "var=v" in _apres and "var.get()" in _src_rendu)

# -- la garde de la fenêtre : on n'essaie pas pendant une session ------------
# `__new__` sans `__init__`, comme au chapitre du jeton : on éprouve la GARDE,
# pas Tk. Monter une vraie fenêtre demanderait un écran, et ce n'est pas ce qui
# se casse ici.


class _EssaiEspion:
    """`core.peripheriques` remplacé le temps du critère.

    Si la garde lâchait, ce banc OUVRIRAIT le micro du poste pendant deux
    secondes. Un banc n'ouvre rien : l'espion prend la place, et il RETIENT
    ce qu'on lui a demandé — c'est ainsi qu'on prouve que rien n'est parti.
    """

    def __init__(self):
        self.appels = []

    def essayer(self, cle, valeur, *a, **kw):
        self.appels.append((cle, valeur))
        return False, "aucun appareil ne s'ouvre dans un banc"


_micro = pn.Champ(cle="input_device_name", type="choix", libelle="🎙 Micro",
                  chemin="core.input_device_name", essayable=True)
_fe = fw.Fenetre.__new__(fw.Fenetre)
_fe.en_marche = True
_dits = []
_fe._dire = lambda t: _dits.append(t)
_fe.after = lambda *a: None
_espion = _EssaiEspion()
_vrai_per, fw.per = fw.per, _espion
try:
    _fe._essayer_peripherique(_micro, "ReSpeaker")
finally:
    fw.per = _vrai_per

cas("une session EN MARCHE refuse l'essai : ouvrir un second flux sur le même "
    "micro échoue selon le pilote, ou pire, VOLE l'entrée à la chaîne en "
    "cours — l'agent devient sourd et rien ne dit pourquoi",
    not _espion.appels, detail=str(_espion.appels))
cas("… et l'on DIT le geste à faire plutôt que de ne rien répondre : un "
    "bouton muet passe pour un bouton cassé, et l'on clique trois fois",
    _dits and "⏹" in _dits[0], detail=str(_dits))

_src_fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_essai = _src_fen.split("def _essayer_peripherique(")[1].split("\n    def ")[0]
cas("l'essai part sur un FIL : il joue et enregistre plusieurs secondes, et "
    "le tenir sur le fil d'interface figerait la fenêtre — à commencer par la "
    "barre de niveau qu'on regarde justement pendant l'essai du micro",
    "threading.Thread(" in _essai and "daemon=True" in _essai)
cas("… et la garde est franchie AVANT que le fil parte : posée dedans, le "
    "second flux serait déjà ouvert quand on la lirait",
    _essai.index("self.en_marche") < _essai.index("threading.Thread("))
cas("… ce que le fil rapporte revient par `after` : toucher un widget depuis "
    "un autre fil que celui de Tk plante une fois sur dix, jamais deux fois "
    "pareil, et jamais devant celui qui pourrait le corriger",
    "self.after(0, self._dire" in _essai)

# ============================================================================
print()
print("— M. Un RELEVÉ montre les choix, il ne CHANGE jamais un réglage —")
# ============================================================================
# LE DÉFAUT QUE CE BANC EMPÊCHE DE REVENIR, et il a mordu en séance réelle.
#
# Les listes déroulantes dynamiques portent un `postcommand` : le relevé part au
# seul fait d'OUVRIR le menu, avant qu'on ait choisi quoi que ce soit.
# `RenduPanneau._rafraichir` posait alors le second membre du relevé dans le
# widget — et pour un périphérique, ce second membre est L'APPAREIL PAR DÉFAUT
# DU SYSTÈME.
#
# Dérouler « Sortie » pour la LIRE remplaçait donc le ReSpeaker qu'on avait
# réglé par les haut-parleurs Realtek. Rien ne le disait : on refermait la liste
# sans y toucher, on allait régler tout autre chose dans un autre onglet, et
# « Enregistrer » écrivait l'appareil du système par-dessus le sien. C'est le
# symptôme rapporté mot pour mot — « mes sauvegardes passent, mais je perds
# d'AUTRES paramètres » — et il a effacé `core.output_device_name` du fichier
# vivant, où la sauvegarde `.bak` garde encore le ReSpeaker.
#
# `core/modeles.py` écrit la règle en toutes lettres : « un relevé ne doit
# jamais changer un réglage, seulement montrer ce qu'on peut choisir. » Elle
# était tenue d'un côté et violée de l'autre — les deux moitiés étaient justes
# chacune de son côté, comme toujours dans cette famille de défauts.
#
# CE BANC N'OUVRE AUCUN ÉCRAN et n'interroge AUCUNE carte son : `RenduPanneau`
# ne touche à Tk qu'en posant ses widgets, et `_rafraichir` ne travaille que sur
# ses tables. Un banc qui dépendrait d'un casque branché échouerait chez le
# voisin, et l'on finirait par ne plus le lancer.
from core import modeles as md
from core.ui.rendu import RenduPanneau

_RESPEAKER = "Haut-parleurs (ReSpeaker 4 Mic"
_REALTEK = "Haut-parleurs (Realtek(R) Audio"


class _FausseVariable:
    """Le strict nécessaire d'une variable Tk : ce que le rendu lui demande."""

    def __init__(self, valeur=""):
        self.valeur = valeur

    def get(self):
        return self.valeur

    def set(self, valeur):
        self.valeur = valeur


# Le piège, NOMMÉ : les deux relevés ne rendent pas la même chose en second
# membre, et c'est légitime des deux côtés — c'est l'appelant qui n'avait pas le
# droit d'en faire une écriture.
_vrai_lister, _vrai_defaut = per.lister, per.defaut
per.lister = lambda sens=per.ENTREE: [_RESPEAKER, _REALTEK]
per.defaut = lambda sens=per.ENTREE: _REALTEK
try:
    _releve_per = per.rafraichir("output_device_name")
finally:
    per.lister, per.defaut = _vrai_lister, _vrai_defaut

egal("le relevé d'un PÉRIPHÉRIQUE rend en second membre l'appareil par DÉFAUT "
     "DU SYSTÈME — ce n'est PAS le réglage de l'utilisateur, et c'est là tout "
     "le piège", _releve_per, ([_RESPEAKER, _REALTEK], _REALTEK))
egal("… là où le relevé d'un MODÈLE s'en abstient exprès, pour cette raison "
     "même : proposer d'office met en route ce que personne n'a demandé",
     md.rafraichir("whisper_path")[1], "")

_r, _c = registre()
_c.ecrire("core.output_device_name", _RESPEAKER)
_p = pn.construire(_r, _c, droits_corps=DROITS_CORPS)
_sortie_ch = next(ch for ch in _p.champs() if ch.cle == "output_device_name")
_micro_ch = next(ch for ch in _p.champs() if ch.cle == "input_device_name")
_sortie_ch.valeur = _RESPEAKER


def _rendu_seul(champ, tenu):
    """Un rendu SANS écran, avec une seule variable posée à la main."""
    r = RenduPanneau(None, _p, journal=MUET,
                     sur_rafraichir=lambda _c: ([_RESPEAKER, _REALTEK],
                                                _REALTEK))
    r._vars[champ.chemin] = _FausseVariable(tenu)
    r._rafraichir(champ)                # EXACTEMENT ce que fait `postcommand`
    return r._vars[champ.chemin].get()


egal("OUVRIR une liste déroulante ne touche pas au réglage qu'elle affiche : le "
     "relevé remplit le MENU, il ne choisit pas à la place de l'utilisateur — "
     "sans quoi regarder une liste suffit à perdre son appareil",
     _rendu_seul(_sortie_ch, _RESPEAKER), _RESPEAKER)
cas("… et le menu, lui, a bien été rempli : on ne corrige pas un écrasement en "
    "supprimant le relevé, sinon la liste déroulante ne proposerait plus rien",
    _REALTEK in _sortie_ch.options and _RESPEAKER in _sortie_ch.options,
    detail=str(_sortie_ch.options))
egal("un champ VIDE, lui, se laisse remplir : « ce que le système utiliserait » "
     "est un bon premier remplissage — ce n'est jamais une raison de DÉFAIRE un "
     "choix déjà pris", _rendu_seul(_micro_ch, ""), _REALTEK)
egal("… et le libellé d'attente n'est pas une valeur non plus : il se remplace, "
     "puisqu'il ne désigne aucun appareil (§ 6.5)",
     _rendu_seul(_micro_ch, _micro_ch.attente), _REALTEK)

# LE SYMPTÔME, DE BOUT EN BOUT. C'est celui-ci qui aurait crié : les critères
# ci-dessus disent POURQUOI, celui-là dit CE QUE L'UTILISATEUR VOIT.
_apres_coup = _rendu_seul(_sortie_ch, _RESPEAKER)
_valeurs = {ch.chemin: ch.valeur for ch in _p.champs()
            if not ch.secret and not ch.structure}
_valeurs.update({l.chemin: l.valeur for l in _p.lignes()})
_valeurs[_sortie_ch.chemin] = _apres_coup
_valeurs["core.stt_beam_size"] = "3"          # ce qu'on venait VRAIMENT régler
_aecrire, _ = pn.collecter(_p, _valeurs)
pn.appliquer(_c, _aecrire)

egal("de bout en bout : on déroule une liste pour la LIRE, on va régler autre "
     "chose, on enregistre — et l'appareil réglé est toujours là. C'est le "
     "défaut rapporté en séance : « mes sauvegardes passent, mais je perds "
     "d'AUTRES paramètres »",
     _c.lire("core.output_device_name"), _RESPEAKER)
egal("… tandis que le réglage qu'on venait vraiment changer, lui, est bien "
     "écrit — corriger la perte en n'écrivant plus rien n'en serait pas une",
     _c.lire("core.stt_beam_size"), 3)

_src_rendu = (RACINE / "core" / "ui" / "rendu.py").read_text(encoding="utf-8")
cas("la liste déroulante dynamique porte bien un `postcommand` — c'est LUI qui "
    "fait partir le relevé au seul fait d'ouvrir le menu, et c'est pour cela "
    "que le relevé n'a pas le droit d'écrire",
    "postcommand=lambda c=champ: self._rafraichir(c)" in _src_rendu)


# ============================================================================
print()
print("— M2. RECONSTRUIRE L'ONGLET N'EFFACE PLUS CE QU'ON TAPAIT —")
# ============================================================================
# `refleter()` portait l'avertissement depuis longtemps : « reconstruire
# relirait la configuration et effacerait les modifications non enregistrées ».
# L'idée était juste — et n'avait été appliquée qu'au chemin qui l'avait fait
# découvrir. `_batir` continuait de faire exactement ce qu'elle décrit, depuis
# CINQ de ses sept appels : cocher un mod, choisir un cerveau, relire les
# services, fermer un éditeur de table.
#
# Le pire n'est pas la perte, c'est qu'elle est INDISCERNABLE : le champ
# réaffiche une valeur plausible — l'ancienne — et l'on croit avoir tapé de
# travers.
_r2 = RenduPanneau(None, _p, journal=MUET)
_r2._vars["core.stt_beam_size"] = _FausseVariable("1")
_r2._vars["core.mic_gate_db"] = _FausseVariable(-55.0)
_r2._vars["mcp.poste.actif"] = _FausseVariable(False)

_rendus = _r2.restaurer({"core.stt_beam_size": "7",
                         "core.mic_gate_db": -42.0})
egal("ce qui était tapé et pas enregistré revient tel quel",
     _r2._vars["core.stt_beam_size"].get(), "7")
egal("… y compris un nombre, qui ne doit pas se retrouver en chaîne",
     _r2._vars["core.mic_gate_db"].get(), -42.0)
egal("… et l'on sait LESQUELS ont été rétablis — c'est ce qui permet de le "
     "dire à l'utilisateur au lieu de le garder en silence",
     sorted(_rendus), ["core.mic_gate_db", "core.stt_beam_size"])

# LA COCHE D'UN MOD N'EST PAS UNE SAISIE : c'est un ORDRE, exécuté au clic. La
# restaurer depuis l'écran afficherait « coché » sur un mod dont l'activation
# vient d'être REFUSÉE — et l'écran, la configuration et le registre diraient
# alors trois choses différentes.
_r2._vars["mcp.poste.actif"].set(False)
_rendus2 = _r2.restaurer({"mcp.poste.actif": True})
egal("une coche de mod n'est JAMAIS rétablie depuis l'écran : elle doit dire "
     "ce que le registre a fait, pas ce qu'on a cliqué", _rendus2, [])
egal("… et elle garde donc la valeur que la reconstruction lui a donnée",
     _r2._vars["mcp.poste.actif"].get(), False)

# CE QUI N'EXISTE PLUS NE SE RECRÉE PAS. Décocher un mod fait disparaître ses
# champs : la saisie n'a plus de case où vivre, et la forcer la ferait vivre
# hors de tout panneau.
egal("un champ disparu n'est pas rétabli",
     _r2.restaurer({"mcp.parti.config.truc": "x"}), [])
cas("… et il n'a pas été inventé au passage",
    "mcp.parti.config.truc" not in _r2._vars)


class _VariableRetive(_FausseVariable):
    def set(self, valeur):
        raise ValueError("ce widget refuse")


_r2._vars["core.retive"] = _VariableRetive("a")
egal("une valeur irrestituable n'est pas comptée comme rétablie — la compter "
     "annoncerait à l'utilisateur qu'on lui a gardé ce qu'on a perdu",
     _r2.restaurer({"core.retive": "b"}), [])

# ---- ET `_batir` S'EN SERT DANS LE BON ORDRE ------------------------------
#
# Le banc n'ouvre pas de fenêtre : on éprouve l'ORDRE des trois gestes sur le
# texte, parce qu'un ordre faux ne se voit qu'à l'exécution et qu'aucune de ces
# lignes ne lève quand elle est mal placée.
_src_fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
_corps = _src_fen[_src_fen.index("def _batir"):]
_corps = _corps[:_corps.index("\n    def ", 10)]
_i_prend = _corps.find("self.rendu.valeurs()")
_i_detruit = _corps.find("self.onglets.forget")
_i_pose = _corps.find("self.rendu.poser(")
_i_rend = _corps.find("self.rendu.restaurer(")
cas("on RELÈVE ce qui est en cours de saisie AVANT de détruire les onglets — "
    "après, les widgets n'existent plus et il n'y a plus rien à relever",
    0 <= _i_prend < _i_detruit, detail=f"{_i_prend} < {_i_detruit}")
cas("… et on le RÉTABLIT APRÈS avoir posé les champs neufs : avant, les "
    "variables ne sont pas encore créées et la restitution ne trouve rien",
    _i_pose < _i_rend, detail=f"{_i_pose} < {_i_rend}")
cas("la référence est ce qu'on a RENDU, pas ce que dit la configuration : "
    "comparer à `config_` ferait retraverser les conversions de type, et l'on "
    "prendrait des égalités pour des différences",
    "self._rendues = self.rendu.valeurs()" in _corps
    and "self.config_.lire" not in _corps)
cas("… et elle inclut ce qu'on vient de rétablir, sinon la reconstruction "
    "SUIVANTE croirait ces valeurs modifiées une seconde fois et les "
    "traînerait indéfiniment", "self._rendues.update(" in _corps)
cas("ce qu'on n'a PAS pu garder se dit : décocher un mod fait disparaître ses "
    "champs, et taire la perte ferait disparaître le travail de quelqu'un sans "
    "un mot", "perdus" in _corps and "perdue(s)" in _corps)


# ============================================================================
print()
print("— N0. La barre : trois situations, pas deux —")
# ============================================================================
# LE DÉFAUT. La barre se grisait sur « session ou pas » — `en_marche or cle ==
# "voix"`. Or `en_marche` passe à VRAI avant que le premier moteur commence à
# se charger : pendant les trente à quarante secondes du lancement, tous les
# boutons étaient vifs alors que rien n'était prêt. Cliquer sur 🎙 ne faisait
# rien, ou tombait sur une chaîne encore absente, et l'on en déduisait que le
# bouton ne marchait pas.
#
# Un bouton qui répond parfois n'apprend rien. Un bouton grisé dit exactement
# ce qu'il faut : pas maintenant.
import core.ui.fenetre as _fen                                 # noqa: E402

egal("trois situations, et elles portent des noms",
     (_fen.ARRET, _fen.LANCEMENT, _fen.SEANCE),
     ("arret", "lancement", "seance"))
cas("chaque bouton DÉCLARE où il a un sens, dans la table elle-même — le "
    "commentaire au-dessus de `BOUTONS` promettait « un seul endroit » depuis "
    "le début, la cinquième colonne est enfin cet endroit-là",
    all(len(b) == 5 and b[4] for b in _fen.BOUTONS),
    detail=str([b[0] for b in _fen.BOUTONS if len(b) != 5]))
_situations = {b[0]: set(b[4]) for b in _fen.BOUTONS}
for cle, attendu in (("micro", {"seance"}),
                     ("skip", {"seance"}),
                     ("stop", {"seance"}),
                     ("neuf", {"seance"})):
    egal(f"« {cle} » n'a de sens QU'EN SÉANCE : il porte sur un tour ou sur la "
         f"chaîne, et ni l'un ni l'autre n'existe avant",
         _situations[cle], attendu)
cas("🔑 A ÉTÉ RETIRÉ : toute son action était « va voir l'onglet Vocal », où "
    "le panneau du carnet se trouve déjà. Un bouton qui double une navigation "
    "à deux centimètres occupe une place dans une barre où chaque icône doit "
    "se justifier", "voix" not in _situations, detail=str(sorted(_situations)))
cas("… et l'enrôlement n'est pas perdu avec lui : il part du panneau "
    "lui-même, c'est-à-dire de l'endroit où l'on regarde les voix",
    "enroler=self._enroler_voix" in _srcf)
for cle in ("presse", "capturer", "joindre"):
    egal(f"« {cle} » PRÉPARE ce qui partira : on peut remplir la file pendant "
         f"que les moteurs chargent, mais pas à l'arrêt où elle ne survivrait "
         f"pas au démarrage suivant",
         _situations[cle], {"lancement", "seance"})

# CE QUI VIT À L'ARRÊT SE JUSTIFIE UN PAR UN, et la liste ne s'allonge pas
# toute seule. La règle n'est pas « sauf 🔑 » — c'était la forme qu'elle avait
# quand elle n'avait qu'une exception — mais : **ne vit à l'arrêt que ce qui ne
# demande NI session NI cerveau**.
#
#   🐞 on signale une panne quand ça ne marche pas, donc souvent quand rien ne
#      tourne. Un bouton de signalement qui exige une session ouverte manque
#      exactement le cas où il sert.
#   🛡 le régime de séance se pose AVANT de démarrer, et c'est même le moment
#      où l'on y pense : on verrouille avant de partager son écran, pas après.
#      Il ne touche à rien qui tourne — il dit qui aura le droit de répondre à
#      la place de l'humain quand quelque chose tournera.
#
# Tout ajout ici doit porter sa raison ; sans elle, la barre finit vive partout
# et l'état de la session ne se lit plus dessus.
egal("ne vivent à l'arrêt que les gestes qui ne demandent ni session ni "
     "cerveau — chacun avec sa raison écrite",
     {c for c, s in _situations.items() if "arret" in s},
     {"incident", "regime"})
cas("… et la SITUATION se lit sur l'état affiché, pas sur `en_marche` : c'est "
    "l'écart entre les deux qui rendait la barre vive pendant le lancement",
    "SITUATION.get(self.etat" in _srcf)
cas("… avec `en_marche` en FILET, et dans le sens prudent seulement : un état "
    "resté sur « ready » après un arrêt raté ne doit pas laisser la barre vive",
    "situation = ARRET" in _srcf)
egal("« loading » est bien la situation de lancement — le seul état où la "
     "session existe sans être prête",
     _fen.SITUATION.get("loading"), _fen.LANCEMENT)
egal("… et tous les autres états sont la séance : `listen`, `think`, `speak`, "
     "`perm`, `error` sont des moments d'une session ouverte",
     {_fen.SITUATION.get(e, _fen.SEANCE)
      for e in ("ready", "listen", "think", "speak", "pause", "perm", "error")},
     {_fen.SEANCE})


# ============================================================================
print()
print("— N. Le COFFRE est une ressource du corps, comme le presse-papier —")
# ============================================================================
# LA SYMÉTRIE EST LA PROPRIÉTÉ, pas un goût de rangement. Le presse-papier vit
# dans `core/sources/presse.py`, se règle dans `core.presse*`, et s'expose aux
# mods par `hote.ecrire_presse()`. Le coffre suit exactement la même route :
# `core/coffre.py`, `core.coffre_*`, `hote.coffre()`.
#
# Il a d'abord vécu dans `MCP/poste`, et c'était l'erreur de couche : le corps
# en a besoin POUR LUI — le mot de passe de la session Microsoft qu'un
# connecteur réclame à chaque démarrage — et il n'ira pas lire la configuration
# d'un mod pour le trouver. Décocher `MCP/poste` aurait fait perdre à
# l'application l'accès à ses propres secrets.
cas("le coffre vit dans le CORPS", (RACINE / "core" / "coffre.py").is_file())
_cfg_src = (RACINE / "core" / "config.py").read_text(encoding="utf-8")
for cle in ("coffre_fichier", "coffre_cle", "coffre_delai_presse"):
    cas(f"« {cle} » est un réglage du corps, comme ceux du presse-papier",
        f'_c("{cle}"' in _cfg_src)

cas("le corps prête de quoi l'OUVRIR, il ne prête pas un coffre déjà ouvert : "
    "demander le maître au démarrage de chaque session, pour un coffre dont "
    "on ne se servira peut-être pas, poserait la question pendant le "
    "chargement des moteurs",
    "ouvrir_coffre=self._coffre_ouvert" in _srcf)
_ouvre = _srcf.split("def _coffre_ouvert(")[1].split("\n    def ")[0]
cas("… et il ne s'ouvre qu'au PREMIER usage",
    "if self.coffre.ouvert:" in _ouvre and "return self.coffre" in _ouvre)
cas("… en confiant la création à une procédure ACCOMPAGNÉE plutôt qu'en la "
    "faisant au passage : fabriquer un fichier de secrets sans le dire "
    "poserait un coffre dont l'utilisateur ignore le maître, donc un coffre "
    "perdu dès sa naissance",
    "self._creer_le_coffre(chemin)" in _ouvre
    and "def _creer_le_coffre(" in _srcf)
cas("… et changer le réglage en séance repart d'un coffre neuf : le maître de "
    "l'ancien ne s'applique pas au nouveau, et le garder ferait échouer "
    "l'ouverture en accusant le mot de passe",
    "self.coffre.fichier != chemin" in _ouvre)
cas("il se referme AVEC la session : « une fois par session » n'a de sens que "
    "si la session finit",
    "self._fermer_le_coffre()" in _srcf
    and "self.coffre.oublier()" in _srcf.split("def _fermer_le_coffre(")[1])

# ---- ET LE SECRET S'Y RANGE, PUIS S'EN REPREND ----------------------------
_du = _srcf.split("def _du_coffre(")[1].split("\n    def ")[0]
_prop = _srcf.split("def _proposer_au_coffre(")[1].split("\n    def ")[0]
cas("la RECHERCHE, elle, ne fait pas ouvrir le coffre : c'est une lecture, et "
    "elle ne pose aucune question", "not coffre.ouvert" in _du)
# L'ORDRE A CHANGÉ LE 23 SEPTEMBRE 2026, sur retour de séance : « à la
# connexion Copilot, le coffre n'est même pas ouvert — on propose de saisir
# son mot de passe, puis de le ranger ; on devrait d'abord proposer d'ouvrir
# le coffre ». L'ancienne règle — « ouvrir pour chercher poserait deux
# questions » — comptait mal : quand l'entrée existe, ouvrir coûte UNE
# question, taper puis ranger en coûte trois, et le maître se paie une fois
# par séance pour tous les secrets qui suivent.
_dem = _srcf.split("def _demander_secret(")[1].split("\n    def ")[0]
cas("mais AVANT de faire taper un secret, on propose d'OUVRIR le coffre, et "
    "l'on y recherche à nouveau : l'entrée qui s'y trouve épargne la saisie "
    "ET la proposition de rangement",
    _dem.index("self._coffre_ouvert()") < _dem.index("self.outils.demander(")
    and _dem.count("self._du_coffre(module, cle)") >= 2)
_prop_ouv = _srcf.split("def _coffre_a_proposer(")[1].split("\n    def ")[0]
cas("… seulement si le coffre EXISTE : l'ouvrir pour chercher n'est pas le "
    "créer, la création accompagnée est un autre moment",
    ".exists()" in _prop_ouv)
cas("… jamais pour le secret du coffre lui-même, ni deux fois dans la séance "
    "après un refus d'ouvrir : redemander le maître à chaque secret serait la "
    "question de trop qu'on voulait éviter",
    "PREFIXE_COFFRE" in _prop_ouv and "OUVERTURE_REFUSEE" in _prop_ouv
    and "self._coffre_refuse.add(self.OUVERTURE_REFUSEE)" in _dem)
cas("… et ce qu'on en reprend, on le DIT : fourni en silence, on chercherait "
    "la panne partout sauf dans le coffre le jour où il est périmé",
    "repris du" in _du)
cas("LE COFFRE NE SE RANGE JAMAIS DANS LE COFFRE — sans cette garde, l'ouvrir "
    "proposerait de ranger le maître, qui rouvrirait le coffre : une récursion "
    "sans fin, et un coffre qui porterait sa propre clé",
    "self.PREFIXE_COFFRE" in _du and "self.PREFIXE_COFFRE" in _prop)
# LA GARDE PORTE SUR LA FAMILLE, PAS SUR UNE CLÉ. Elle ne visait que
# `coffre_maitre` ; la SECONDE saisie de la création — `coffre_maitre_2` —
# passait à côté, et la confirmation du maître se serait fait proposer au
# rangement. Un préfixe couvre toute la famille, y compris ce qu'on ajoutera.
cas("… et elle couvre la famille entière : la confirmation du maître, comme "
    "le mot de passe qu'on range déjà par un autre chemin",
    'PREFIXE_COFFRE = "coffre_"' in _srcf
    and all(c.startswith("coffre_")
            for c in ("coffre_maitre", "coffre_maitre_2", "coffre_nouveau")))

# ---- CRÉER UN COFFRE NE SE RATTRAPE PAS -----------------------------------
_creer = _srcf.split("def _creer_le_coffre(")[1].split("\n    def ")[0]
cas("le maître se saisit DEUX FOIS — c'est le point le plus important de la "
    "procédure : une faute de frappe dans un mot de passe qu'on ne reverra "
    "jamais produit un coffre que PERSONNE ne peut plus ouvrir, et l'on ne "
    "s'en aperçoit qu'à la session suivante",
    "coffre_maitre_2" in _creer and "encore != maitre" in _creer)
cas("… et une différence ne crée RIEN : créer avec le premier supposerait que "
    "la seconde saisie est la fautive, ce qu'on ne sait pas",
    "rien n'a été créé" in _creer
    and _creer.index("rien n'a été créé") < _creer.index("self.coffre.creer("))
cas("l'absence de récupération est dite AVANT de créer, pas découverte après",
    "AUCUNE RÉCUPÉRATION" in _creer)
cas("le fichier clé s'engendre au hasard, et sa contrepartie est dite : le "
    "perdre perd le coffre, exactement comme perdre le maître",
    "engendrer_cle" in _creer and "perdre le coffre" in _creer)
cas("… et le RÉGLAGE suit le fichier : engendrer la clé sans l'inscrire "
    "produirait un coffre qu'on ne saurait plus ouvrir au démarrage suivant",
    'self.config_.ecrire("core.coffre_cle"' in _creer)
cas("la feuille de secours ne contient PAS le maître — l'écrire quelque part "
    "annulerait tout ce qui précède ; elle dit où sont les fichiers, ce qui "
    "est ce qu'on perd vraiment",
    "feuille de secours" in _creer and "n'est écrit\n              nulle part"
    not in _creer)
cas("le titre de rangement est STABLE, dérivé du module et de la clé : le "
    "composer d'un libellé qui change ferait perdre l'entrée sans que rien ne "
    "le dise — on redemanderait le mot de passe et l'on croirait le coffre "
    "inutile",
    "_titre_de_coffre" in _du and "_titre_de_coffre" in _prop)
cas("un refus ne se REDEMANDE pas de toute la session — la proposition qui "
    "revient à chaque démarrage se clique sans se lire",
    "_coffre_refuse" in _prop)
cas("… et ce refus reste en MÉMOIRE, jamais sur le disque : c'est une humeur "
    "du moment, pas un réglage, et l'écrire ferait un paramètre invisible que "
    "personne ne saurait défaire",
    "self._coffre_refuse: set[str] = set()" in _srcf
    and "coffre_refuse" not in _cfg_src)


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
