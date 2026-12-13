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
"""Acceptation des DEUX BIBLIOTHÈQUES PRÊTÉES aux connecteurs — étape 6.

Avant d'écrire un connecteur, il faut ce que les trois partagent : parler
d'outils à un cerveau qui n'a pas d'appel de fonction, et découper une réponse
en unités prononçables. Le § 7.2 les range au corps et les fait IMPORTER par
les connecteurs — « la responsabilité reste chez lui, l'outillage est
mutualisé ».

Quatre défauts, tous constatés, et tous d'apparence anodine.

  • **Un point collé des deux côtés n'est pas une fin de phrase.**
    « rapport.docx » se coupait en « rapport. » puis « docx » : deux phrases,
    deux appels à la synthèse, une pause au milieu, et le nom prononcé en
    morceaux. Le même défaut hachait « 3.14 », « ch-exemple.fr » et « 12:30 ».

  • **La synthèse lisait le protocole.** Sans purge des zones de trame, on
    entend l'agent réciter `{"jsonrpc": "2.0", "id"…}` clé par clé. Et une
    zone OUVERTE, pas encore refermée, est déjà imprononçable alors qu'elle
    n'est pas encore un appel.

  • **L'`id` repris du texte du modèle.** Un cerveau sans appel de fonction
    écrit volontiers « 1 » pour tous les appels d'une salve — et l'on rend
    trois résultats à la même question.

  • **Une bibliothèque qui exécute.** L'archive en portait une, libre et
    homonyme de la méthode de la porte : un connecteur l'aurait appelée par
    confusion de nom et aurait exécuté des outils SANS passer par la porte.
    C'est la seconde porte du § 3.5, et deux portes valent zéro porte.

    python tests/etape6_protocole.py
"""

import ast
import itertools
import json as _json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import contrats as ct
# LE PROTOCOLE APPARTIENT AU CONNECTEUR, plus au corps : on charge celui de
# copilot. Les deux copies divergent déjà, et c'est voulu — voir l'en-tête de
# `AIConnector/copilot/protocole.py`.
import importlib.util as _upt                                  # noqa: E402
_spt = _upt.spec_from_file_location(
    "_banc_pt_copilot",
    Path(__file__).resolve().parent.parent
    / "AIConnector/copilot/protocole.py")
pt = _upt.module_from_spec(_spt)
sys.modules["_banc_pt_copilot"] = pt
_spt.loader.exec_module(pt)
from core.voix import filtre_parole as fp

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


def trame(corps):
    return f"{pt.MARQUE_DEBUT}\n{corps}\n{pt.MARQUE_FIN}"


APPEL = ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", '
         '"params": {"name": "poste.lire", "arguments": {"x": 1}}}')

# ============================================================================
print("— A. La frontière de phrase : la typographie, pas la grammaire —")
# ============================================================================
egal("un point suivi d'une espace termine la phrase",
     fp.frontiere("Bonjour. Suite"), 7)
egal("un point qui termine le texte aussi", fp.frontiere("Bonjour."), 7)
cas("un point COLLÉ des deux côtés n'en est pas une : « rapport.docx » se "
    "coupait en deux, et le nom se prononçait en morceaux",
    fp.frontiere("rapport.docx") is None)
for piege in ("3.14", "1.2.3", "ch-exemple.fr", "12:30", "fichier.tar.gz"):
    if fp.frontiere(piege) is not None:
        cas(f"« {piege} » ne se coupe pas", False,
            detail=str(fp.frontiere(piege)))
        break
else:
    cas("… et les cinq pièges de la même famille tiennent : nombres, "
        "domaines, heures, extensions doubles", True)

egal("le deux-points EST une frontière : « En résumé : » doit respirer",
     fp.frontiere("En résumé : voilà"), 10)
cas("le point d'interrogation aussi", fp.frontiere("Ça va ? Oui") == 6)
cas("… et le retour à la ligne", fp.frontiere("Une ligne\nune autre") == 9)
cas("un texte sans fin de phrase n'en invente pas",
    fp.frontiere("juste des mots") is None)
cas("« M. Dupont » coupe encore, et c'est ASSUMÉ : on ne distingue pas une "
    "abréviation d'une fin de phrase sans lexique, et une pause de trop "
    "s'entend moins qu'un nom épelé",
    fp.frontiere("M. Dupont") is not None)

# ============================================================================
print()
print("— B. Ce qui ne se prononce pas —")
# ============================================================================
egal("un lien markdown garde son texte, pas son adresse",
     fp.pour_la_voix("Va voir [le rapport](https://x.fr/a/b)"),
     "Va voir le rapport")
egal("une URL nue disparaît", fp.pour_la_voix("Ici https://ch-exemple.fr/x voilà"),
     "Ici voilà")
egal("… et celles que les consoles affichent SANS schéma, qui se faisaient "
     "épeler segment par segment",
     fp.pour_la_voix("Ouvre www.ch-exemple.fr maintenant"),
     "Ouvre maintenant")
egal("un fichier que le modèle NOMME dans sa réponse doit s'entendre — la "
     "règle du lien nu tenait sur « mot point mot », ce qui décrit aussi bien "
     "un domaine qu'un nom de fichier, et ne l'épelait pas : elle le "
     "SUPPRIMAIT. « ouvre config.py puis relance » se disait « ouvre puis "
     "relance », et la consigne changeait de sens sans une ligne pour le dire",
     fp.pour_la_voix("Ouvre le fichier config.py puis relance"),
     "Ouvre le fichier config.py puis relance")
egal("… un décimal aussi : « il reste 3.5 secondes » devenait « il reste "
     "secondes »", fp.pour_la_voix("Il reste 3.5 secondes"),
     "Il reste 3.5 secondes")
egal("… et un chemin pointé de module",
     fp.pour_la_voix("Le module core.voix.chaine gère ça"),
     "Le module core.voix.chaine gère ça")
egal("L'ARBITRAGE EST ASSUMÉ ET ASYMÉTRIQUE : on exige un SIGNE de lien — "
     "`www.`, un chemin, ou une extension de domaine connue. Épeler un "
     "domaine rare est disgracieux ; effacer un mot d'une phrase la falsifie",
     fp.pour_la_voix("Va sur exemple.fr puis sur bilan.xlsx"),
     "Va sur puis sur bilan.xlsx")
egal("les accents markdown s'effacent", fp.pour_la_voix("**gras** et `code`"),
     "gras et code")

# ---- OÙ L'ON COUPE ---------------------------------------------------------
# La règle est celle de L'ESPACE, et elle vaut pour TOUTE ponctuation : un
# blanc d'un côté ou de l'autre termine la phrase ; coincée entre deux
# caractères de mot, la ponctuation est un séparateur interne.
egal("une ponctuation suivie d'un blanc coupe",
     list(fp.phrases("Compris : j'ouvre. Ensuite on verra ; puis on ferme.")),
     ["Compris :", "j'ouvre.", "Ensuite on verra ;", "puis on ferme."])
egal("… coincée entre deux caractères de mot, elle ne coupe pas : un nom de "
     "fichier, un décimal, une heure",
     list(fp.phrases("Ouvre config.py à 10:30 pour 3.5 heures.")),
     ["Ouvre config.py à 10:30 pour 3.5 heures."])
egal("LA RÈGLE NE PRIVILÉGIE AUCUNE PONCTUATION — elle ne valait que pour le "
     "point et le deux-points, ce qui était arbitraire : un « ! » entre deux "
     "caractères de mot est tout autant un séparateur interne",
     list(fp.phrases("Le fichier a!b existe.")), ["Le fichier a!b existe."])
egal("UN RETOUR À LA LIGNE COUPE TOUJOURS, sans examen : on n'en écrit pas au "
     "milieu d'un mot, et c'est par lui que l'orchestrateur recolle les "
     "phrases déjà séparées par le connecteur",
     list(fp.phrases("Ligne une\nLigne deux\nLigne trois")),
     ["Ligne une", "Ligne deux", "Ligne trois"])
egal("… même sans la moindre ponctuation autour",
     list(fp.phrases("Sans ponctuation\nni ici non plus")),
     ["Sans ponctuation", "ni ici non plus"])

# ---- L'ÉQUILIBRE DES MORCEAUX ---------------------------------------------
# On lit un morceau pendant qu'on synthétise le suivant. Le silence n'apparaît
# donc pas parce qu'un morceau est court, mais quand la LECTURE de l'un est
# plus brève que la SYNTHÈSE de l'autre.
egal("un morceau bref DEVANT un long l'absorbe : « Oui. » se lit en une "
     "seconde pendant que la phrase suivante en demande trois à préparer",
     list(fp.equilibrer(["Oui.", "Alors voici ce que je te propose pour la "
                         "suite de la semaine sans te surcharger."])),
     ["Oui. Alors voici ce que je te propose pour la suite de la semaine "
      "sans te surcharger."])
egal("RIEN D'ABSOLU, un rapport : deux morceaux de longueur comparable ne "
     "fusionnent pas — quatre-vingts caractères suffisent devant cent et "
     "manquent devant mille",
     len(list(fp.equilibrer(["Une premiere phrase assez longue pour couvrir.",
                             "Une seconde phrase de longueur comparable."]))),
     2)
egal("… et deux morceaux brefs l'un derrière l'autre non plus : il n'y a pas "
     "de disproportion, donc rien à corriger",
     list(fp.equilibrer(["Un.", "Deux."])), ["Un.", "Deux."])
egal("LE RAPPORT SE GARDE TOUT SEUL DES MONSTRES : sur une suite qui triple à "
     "chaque palier, la fusion ne prend QUE le maillon disproportionné et "
     "s'arrête — plus le morceau grossit, moins la condition peut être "
     "fausse. C'est ce qui évite un second réglage pour la borner",
     list(fp.equilibrer(["A.", "Bb.", "Ccccccccc.", "Dddddddddddddddddddd.",
                         "Eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee."])),
     ["A.", "Bb. Ccccccccc.", "Dddddddddddddddddddd.",
      "Eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee."])
egal("un rapport NUL rend le découpage brut, une phrase par morceau",
     list(fp.equilibrer(["Oui.", "Une phrase nettement plus longue que la "
                         "precedente."], part=0.0)),
     ["Oui.", "Une phrase nettement plus longue que la precedente."])
egal("un seul morceau ne se fusionne avec rien", list(fp.equilibrer(["Seul."])),
     ["Seul."])
egal("… et rien du tout ne lève pas", list(fp.equilibrer([])), [])
# UN MORCEAU VIDE EST UNE FRONTIÈRE. Constaté en séance, sur Copilot comme sur
# le SDK Claude : la phrase qui précède un appel d'outil s'affichait et ne se
# disait qu'après l'outil — l'équilibrage la retenait en attendant un suivant
# qui n'arrivait qu'après l'aller-retour. La bouche émet une frontière quand le
# flux marque une pause ; ce qui est retenu part tel quel.
egal("une FRONTIÈRE libère ce qui est retenu, sans fusion : « Oui. » part seul "
     "quand rien ne le suit encore, même si une longue phrase vient après",
     list(fp.equilibrer(["Oui.", "", "Une phrase nettement plus longue que la "
                         "precedente, qui aurait absorbe le oui."])),
     ["Oui.", "Une phrase nettement plus longue que la precedente, qui aurait "
      "absorbe le oui."])
egal("… deux frontières de suite ne rendent rien de vide : une frontière n'a "
     "pas de texte", list(fp.equilibrer(["", "", "Seul.", ""])), ["Seul."])
_vus2 = []
_flux2 = fp.equilibrer(_trace2 := (x for x in ["Oui.", ""] if not _vus2.append(x)))
egal("… et elle libère SANS attendre le morceau suivant : deux consommés — la "
     "phrase et la frontière — et la phrase est déjà rendue",
     next(_flux2), "Oui.")

# LE FLUX EST PARESSEUX, ET IL LE FAUT : la synthèse le consomme pendant que
# le modèle écrit encore. Le matérialiser attendrait la fin de la rédaction
# avant le premier mot — c'est-à-dire tout le contraire de ce qu'on cherche.
_vus = []


def _trace(suite):
    for x in suite:
        _vus.append(x)
        yield x


_flux = fp.equilibrer(_trace(["Une premiere phrase deja bien assez longue.",
                              "Courte.", "Et une troisieme ici."]))
next(_flux)
cas("un morceau sort dès qu'il est décidé, sans attendre la fin du flux : "
    "trois phrases en entrée, DEUX consommées pour rendre la première — le "
    "temps de vérifier qu'elle n'a pas à absorber sa suivante",
    len(_vus) == 2, detail=f"{len(_vus)} consommée(s)")
egal("un bloc de code entier ne se prononce pas : il s'affiche, il se copie",
     fp.dicible("Voici :\n```python\nprint(1)\n```\nvoilà").replace("  ", " "),
     "Voici : voilà")
egal("les espaces multiples se resserrent", fp.pour_la_voix("a    b"), "a b")
cas("mais la ponctuation française n'est PAS recollée : « Comment vas-tu ? » "
    "garde son espace, sinon la frontière de phrase disparaît avec elle",
    fp.pour_la_voix("Comment vas-tu ?") == "Comment vas-tu ?")

# ============================================================================
print()
print("— C. La synthèse ne lit JAMAIS le protocole —")
# ============================================================================
texte = f"Je regarde.\n{trame(APPEL)}\nVoilà."
propre = fp.dicible(texte, pt.MARQUES)
cas("la zone de trame disparaît", "jsonrpc" not in propre and
    pt.MARQUE_DEBUT not in propre, detail=propre)
cas("… mais ce qui l'entoure reste", "Je regarde" in propre
    and "Voilà" in propre, detail=propre)

ouverte = f"Je regarde.\n{pt.MARQUE_DEBUT}\n{APPEL[:40]}"
propre = fp.dicible(ouverte, pt.MARQUES)
cas("une zone OUVERTE et non refermée est retirée jusqu'à la fin : le texte "
    "arrive au fil de l'eau, et une trame à moitié écrite n'est pas encore un "
    "appel mais est déjà imprononçable",
    "jsonrpc" not in propre and "Je regarde" in propre, detail=propre)

egal("deux trames à la suite disparaissent toutes les deux",
     "jsonrpc" in fp.dicible(f"{trame(APPEL)}\n{trame(APPEL)}", pt.MARQUES),
     False)

# ---- LA FUITE QUI A ÉTÉ ENTENDUE : « ""}}}TOOLCALL>>> » --------------------
#
# `reste_a_dire` recule jusqu'à la dernière FIN DE PHRASE commune quand le
# modèle révise son texte. Or `FINS_DE_PHRASE` contient « . : ; \n », et une
# trame JSON en est pleine : `"jsonrpc": "2.0"`. Quand Copilot corrigeait un
# argument — donc RÉVISAIT À L'INTÉRIEUR de la zone — le point de recul tombait
# au milieu de la trame, et le morceau rendu commençait après, SANS SA MARQUE
# D'OUVERTURE. Plus rien ne le masquait : `sans_zones` cherche un début qui
# n'est plus là.
#
# C'est le même défaut que celui déjà corrigé dans `_masquer` — « une frontière
# tombait au milieu d'une trame masquée » — à un autre endroit du même fichier.
_AV = ('Je regarde. ' + pt.MARQUE_DEBUT + ' {"jsonrpc": "2.0", "method": '
       '"poste.ecran_voir", "params": {"ecrans": "1"}}' + pt.MARQUE_FIN)
_AP = _AV.replace('"ecrans": "1"', '"ecrans": ""')
# LA RÉVISION SE FAIT DANS LA TRAME — Copilot corrige son argument. Le préfixe
# commun s'étend donc jusqu'à l'INTÉRIEUR de la zone, et c'est là que le recul
# allait chercher sa « fin de phrase » : le « : » de `"ecrans":`. Faire diverger
# les deux textes plus tôt ne reproduit rien, et c'est ce qui rend ce défaut
# difficile à voir.
_, _sans = fp.reste_a_dire(_AV, _AP)                # sans les marques
egal("SANS les marques, le recul tombe DANS la trame et rend sa queue nue — "
     "c'est mot pour mot ce qu'on a entendu",
     _sans.strip().startswith('""}}') and pt.MARQUE_FIN in _sans, True)
_, _avec = fp.reste_a_dire(_AV, _AP, pt.MARQUES)
cas("… AVEC les marques, il repart de l'OUVERTURE : la zone est alors "
    "complète, donc masquée",
    _avec.lstrip().startswith(pt.MARQUE_DEBUT), detail=repr(_avec[:50]))
cas("… et rien du protocole n'arrive à la voix",
    "TOOLCALL" not in fp.dicible(_avec, pt.MARQUES)
    and "jsonrpc" not in fp.dicible(_avec, pt.MARQUES))

# LE FILET, au dernier endroit avant la parole. Une FERMETURE qui ne suit
# aucune ouverture n'a aucun sens en texte ordinaire — personne n'écrit
# « TOOLCALL>>> » — et ne peut être que la queue d'une trame amputée. On
# blanchit du début jusqu'à elle, quel que soit le chemin qui l'a produite.
_ORPHELIN = '"" }}' + pt.MARQUE_FIN + " Voici le résultat."
_propre = fp.dicible(_ORPHELIN, pt.MARQUES)
egal("une queue SANS TÊTE est reconnue comme du protocole et disparaît",
     _propre, "Voici le résultat.")
_d = fp.Debit(pt.MARQUES)
_dits = []
for _m in ('"" }}' + pt.MARQUE_FIN, " Voici le résultat. "):
    _dits += list(_d.pousser(_m))
_dits.append(_d.reste())
cas("… y compris quand elle arrive par le DÉBIT, morceau par morceau : c'est "
    "le dernier endroit où l'on peut la retenir, une phrase dite ne se "
    "rattrape pas",
    not any("TOOLCALL" in p for p in _dits), detail=repr(_dits))
cas("… et la phrase utile qui la suit, elle, est bien prononcée",
    "Voici le résultat." in [p.strip() for p in _dits if p], detail=repr(_dits))

# ============================================================================
print()
print("— D. Le débit : des phrases COMPLÈTES, au fil de l'eau —")
# ============================================================================
d = fp.Debit(pt.MARQUES)
rendu = []
for morceau in ("Bonjour", " tout le ", "monde. Comment ", "vas-tu ? Fin"):
    rendu += list(d.pousser(morceau))
egal("il ne rend que ce qui est FINI", rendu,
     ["Bonjour tout le monde.", "Comment vas-tu ?"])
egal("… et le reste attend la fin", d.reste(), "Fin")
egal("… le tampon est alors vide", d.reste(), "")

d = fp.Debit(pt.MARQUES)
rendu = []
for morceau in ("Je regarde. ", pt.MARQUE_DEBUT, APPEL[:30], APPEL[30:],
                pt.MARQUE_FIN, " Voilà."):
    rendu += list(d.pousser(morceau))
cas("une trame qui arrive en cinq morceaux n'est jamais prononcée, pas même à "
    "moitié", not any("jsonrpc" in p or "name" in p for p in rendu),
    detail=str(rendu))
cas("… et les phrases autour le sont", "Je regarde." in rendu, detail=str(rendu))

d = fp.Debit()
egal("un débit sans rien à rendre ne rend rien", list(d.pousser("sans fin")),
     [])
egal("… et sa conclusion se récupère quand même", d.reste(), "sans fin")

# ============================================================================
print()
print("— E. Cadrer le catalogue —")
# ============================================================================
OUTILS = [
    {"nom": "poste.lire", "description": "Lit le presse-papier.",
     "risque": ct.LECTURE,
     "schema": {"properties": {"quoi": {"type": "string"}},
                "required": ["quoi"]}},
    {"nom": "systeme.commande", "description": "Exécute une ligne.",
     "risque": ct.EXECUTION,
     "schema": {"properties": {"cmd": {"type": "string"},
                               "delai": {"type": "number"}},
               "required": ["cmd"]}},
]
cat = pt.catalogue_texte(OUTILS)
cas("chaque outil est nommé", "poste.lire" in cat and "systeme.commande" in cat)
cas("… avec ses arguments et leur type", "quoi: string" in cat, detail=cat)
cas("… un argument facultatif porte son «  ? »", "delai: number ?" in cat,
    detail=cat)
cas("… et un risque sans blanc-seing est MARQUÉ : le modèle sait qu'il devra "
    "insister", "⚠" in cat.split("systeme.commande")[1].split("\n")[0],
    detail=cat)

# ============================================================================
# LE CATALOGUE NOMME LES ARGUMENTS — sur la forme que les mods DÉCLARENT
# ============================================================================
# DÉFAUT MESURÉ : les mods écrivent la forme courte `{"texte": {...}}` — celle
# qu'on rédige à la main — et `_arguments` lisait `schema["properties"]`. Sur
# la forme courte il ne trouvait rien : les six outils du poste partaient au
# modèle avec des PARENTHÈSES VIDES, `saisir()`, `ecran_voir()`, `touches()`.
#
# Copilot ne pouvait pas savoir qu'il faut écrire « texte » ; il écrivait
# « text », « contenu », « content ». Le mod répondait « aucun texte à
# écrire » — un refus qui ne dit PAS que le nom de l'argument était faux. Le
# modèle rejouait, le piétinement finissait par couper, et l'utilisateur voyait
# un assistant qui ne fait jamais rien.
#
# Le banc ne le voyait pas : il nourrissait un schéma DÉJÀ en JSON Schema, une
# forme qu'aucun mod n'écrit.
_COURT = [{"nom": "poste.saisir", "description": "écrit un texte",
           "schema": {"texte": {"type": "chaine",
                                "description": "le texte à écrire"},
                      "ou": {"type": "chaine", "description": "où",
                             "facultatif": True}}}]
_cat = pt.catalogue_texte(_COURT)
cas("le catalogue NOMME les arguments de la forme courte — celle que les mods "
    "écrivent réellement", "texte" in _cat, detail=_cat)
cas("… et donne leur DESCRIPTION : « texte: string » ne dit pas ce qu'on y "
    "met, et c'est elle qui rend l'appel juste du premier coup",
    "le texte à écrire" in _cat, detail=_cat)
cas("… et distingue le facultatif du requis", "ou: string ?" in _cat,
    detail=_cat)

_js = pt.schema_json(_COURT[0]["schema"])
egal("la forme courte se convertit en JSON Schema", sorted(_js["required"]),
     ["texte"])
egal("… et un schéma DÉJÀ en JSON Schema n'est pas retouché",
     pt.schema_json({"properties": {"a": {"type": "string"}},
                     "required": ["a"]})["required"], ["a"])
egal("… et le format MCP porte la forme convertie, pas la forme courte",
     sorted(pt.catalogue_json(_COURT)["result"]["tools"][0]["inputSchema"]
            ["properties"]), ["ou", "texte"])

c = pt.consigne(OUTILS)
cas("la consigne porte les marques", pt.MARQUE_DEBUT in c
    and pt.MARQUE_FIN in c)
cas("… et interdit d'inventer un nom d'outil",
    "il n'existe pas, il n'y a rien à deviner" in c, detail=c[:200])
cas("… et dit d'attendre le résultat avant de conclure",
    "jamais qu'une action a réussi" in c, detail=c[-400:])

# CE QUE LA CONSIGNE NE DOIT SURTOUT PAS DIRE, et c'est mesuré contre le vrai
# Copilot M365. Elle affirmait « Tu disposes d'outils » ; réponse, mot pour
# mot : « je ne peux utiliser que les outils réellement mis à ma disposition
# dans cet environnement … donc je ne peux pas les appeler ». Zéro trame
# écrite, ni valide ni fautive — le protocole n'était pas mal lu, il était
# REFUSÉ. Et le modèle avait raison : il n'exécute rien.
#
# La formulation qui marche — celle de la version archivée, vérifiée en
# séance — ne lui prête aucune capacité : elle lui demande de RÉDIGER, et le
# dit en toutes lettres.
cas("la consigne ne PRÊTE aucune capacité au modèle : elle lui demande de "
    "rédiger, pas d'exécuter — l'affirmation contraire fait refuser tout le "
    "protocole", "disposes d'outils" not in c and "tu RÉDIGES" in c)
cas("… et elle DÉSAMORCE le refus explicitement : « rien que tu ne puisses "
    "pas faire »", "rien que tu ne puisses pas faire" in c)
cas("… la ligne d'appel tient sur UNE SEULE ligne : un modèle qui rédige "
    "d'abord une phrase se met à commenter au lieu de demander",
    "\n" not in c.split(pt.MARQUE_DEBUT)[1].split(pt.MARQUE_FIN)[0])
cas("… elle dit ce qui est LU À VOIX HAUTE et ce qui ne l'est pas — sans "
    "cela le modèle hésite entre parler et demander, et fait les deux mal",
    "lu à voix haute" in c)
cas("… et QUAND S'ARRÊTER : sans cette règle il ajoute une vérification qu'on "
    "n'a pas demandée, et rien n'indique jamais que c'est fini",
    "N'ÉCRIS PLUS DE LIGNE" in c)

j = pt.catalogue_json(OUTILS)
egal("le format MCP est disponible pour qui le réclame",
     j["result"]["tools"][0]["name"], "poste.lire")
egal("… avec le risque, que MCP ne prévoit pas",
     j["result"]["tools"][1]["x-risque"], ct.EXECUTION)

# ============================================================================
print()
print("— F. Extraire, et refuser proprement —")
# ============================================================================
t = pt.extraire(f"blabla {trame(APPEL)} blabla")
egal("une trame est trouvée", len(t), 1)
cas("… et lue", t[0].valide and t[0].nom == "poste.lire", detail=str(t[0]))
egal("… avec ses arguments", t[0].arguments, {"x": 1})

egal("deux trames font deux appels",
     len(pt.extraire(f"{trame(APPEL)}\n{trame(APPEL)}")), 2)
egal("une zone ouverte et non refermée n'est PAS un appel : conclure trop tôt "
     "exécuterait la moitié d'une intention",
     pt.extraire(f"{pt.MARQUE_DEBUT}\n{APPEL}"), [])
cas("… et complet() le dit", not pt.complet(f"{pt.MARQUE_DEBUT}\n{APPEL}"))
cas("… alors qu'une trame fermée est complète", pt.complet(trame(APPEL)))

cas("un modèle qui parle d'un outil SANS les marques n'appelle rien",
    pt.extraire("je pourrais utiliser poste.lire si tu veux") == [])

enrobee = trame('```json\n' + APPEL + '\n```')
cas("la clôture de code qu'un modèle ajoute par habitude est retirée : refuser "
    "la trame pour cela ferait échouer un appel par ailleurs juste",
    pt.extraire(enrobee)[0].valide)

FAUTIFS = [
    ("{pas du json", "JSON illisible"),
    ('"une chaîne"', "objet"),
    ('{"params": {}}', "name"),
    ('{"params": {"name": ""}}', "name"),
    ('{"method": "autre", "params": {"name": "x"}}', "méthode"),
    ('{"params": {"name": "x", "arguments": "pas un objet"}}', "arguments"),
    ("", "vide"),
]
for corps, attendu in FAUTIFS:
    tr = pt.lire(corps)
    if tr.valide or attendu not in tr.erreur:
        cas(f"trame fautive « {corps[:24]} » : refusée en le disant", False,
            detail=f"{tr.valide} / {tr.erreur}")
        break
else:
    cas(f"les {len(FAUTIFS)} formes de trame fautive sont refusées, et chacune "
        "DIT laquelle : une trame mal formée renvoyée en silence laisse le "
        "modèle croire que son appel a eu lieu", True)

egal("« arguments » absent vaut un objet vide, pas une erreur",
     pt.lire('{"params": {"name": "x"}}').arguments, {})

# ============================================================================
print()
print("— G. L'identifiant vient du CONNECTEUR, jamais du modèle —")
# ============================================================================
compteur = itertools.count(1)
salve = f"{trame(APPEL)}\n{trame(APPEL)}\n{trame(APPEL)}"
bons, mauvais = pt.appels(salve, lambda: next(compteur))
egal("trois appels", len(bons), 3)
egal("… et TROIS identifiants distincts, alors que le modèle a écrit « 1 » "
     "pour les trois — sinon on rendrait trois résultats à la même question",
     sorted(a.id for a in bons), ["1", "2", "3"])
cas("… tous des AppelOutil normalisés",
    all(isinstance(a, ct.AppelOutil) for a in bons))

bons, mauvais = pt.appels(f"{trame(APPEL)}\n{trame('{cassé')}",
                          lambda: next(compteur))
egal("les trames fautives sortent à part, elles ne sont pas jetées",
     (len(bons), len(mauvais)), (1, 1))
_msg = pt.erreur_texte(mauvais[0])
cas("… et l'on sait quoi répondre au modèle : le motif exact, et ce qu'on "
    "attend de lui", mauvais[0].erreur in _msg and "arguments" in _msg,
    detail=_msg)
# CE CRITÈRE A CHANGÉ DE SENS, et il faut le dire. Il exigeait que le message
# CONTIENNE les marques — « Réécris l'appel entre <<<TOOLCALL et TOOLCALL>>> ».
# C'était le défaut : si le modèle reprenait la formule, l'extraction voyait
# une zone dans sa réponse, dont le contenu était « et » — donc une nouvelle
# trame fautive, donc une nouvelle correction. Le message s'auto-alimentait.
#
# Et il était son propre contre-exemple : il enseigne « n'écris ces marques
# QUE pour appeler » en les écrivant pour autre chose.
cas("… SANS écrire les marques : recopiées par le modèle, elles feraient de "
    "sa réponse une nouvelle zone, donc une nouvelle trame fautive, donc une "
    "correction de plus — le message se reproduirait lui-même",
    pt.MARQUE_DEBUT not in _msg and pt.MARQUE_FIN not in _msg, detail=_msg)
egal("… et le modèle qui le recite mot pour mot ne produit AUCUNE zone",
     len(pt.extraire(_msg)), 0)

# ============================================================================
print()
print("— H. Répondre : un appel répond TOUJOURS (invariant 4) —")
# ============================================================================
# LE RÉSULTAT REPART DANS L'ENVELOPPE MCP, pas en prose. C'est la forme de la
# version archivée (`archive/copilot_mcp.py`, `trame_resultat`), qui a tourné
# en séance. On parle MCP au modèle pour demander ; lui répondre « [résultat
# #1] fait » le fait sortir du protocole au moment précis où il faut qu'il y
# reste, et il enchaîne alors en commentant au lieu d'appeler la suite.
r = _json.loads(pt.resultat_texte("7", ct.Resultat(texte="écran joint")))
egal("un résultat porte son identifiant", r["id"], "7")
egal("… et il est bien du JSON-RPC 2.0", r["jsonrpc"], "2.0")
cas("… et son compte rendu", "écran joint" in r["result"]["content"][0]["text"])
egal("… un succès n'est PAS une erreur", r["result"]["isError"], False)

r = _json.loads(pt.resultat_texte("7", ct.Resultat(texte="joint", pieces=[
    ct.Piece(genre=ct.IMAGE, nom="e.png", octets=b"x")])))
cas("… et dit combien de pièces l'accompagnent",
    "1 pièce" in r["result"]["content"][0]["text"],
    detail=r["result"]["content"][0]["text"])

r = _json.loads(pt.resultat_texte("8", ct.Resultat.refus("interdit par ton "
                                                       "réglage")))
cas("un REFUS répond quand même — sans résultat, le modèle enchaîne en "
    "supposant que ça a marché",
    r["id"] == "8" and "interdit" in r["result"]["content"][0]["text"],
    detail=str(r))
# UNE ERREUR VOYAGE COMME UN RÉSULTAT `isError`, jamais comme une erreur
# JSON-RPC. L'argument est celui de l'archive : une erreur de protocole dit
# « je n'ai pas compris ta trame », un résultat en erreur dit « j'ai compris,
# et voilà pourquoi ça n'a pas marché ». C'est la seconde qui laisse au modèle
# de quoi corriger son appel.
egal("… et un refus est un RÉSULTAT en erreur, pas une erreur de protocole",
     (r["result"]["isError"], "error" in r), (True, False))

lots = list(pt.lot([(str(i), ct.Resultat(texte=f"r{i}")) for i in range(7)],
                   max_par_message=3))
egal("sept résultats font trois messages : un aller-retour coûte 11 à 16 "
     "secondes, grouper est le contrat et non une optimisation", len(lots), 3)
cas("… et aucun ne se perd",
    all(f"r{i}" in "\n".join(t for t, _p in lots) for i in range(7)))
egal("aucun résultat ne fait aucun message", list(pt.lot([])), [])

# LES PIÈCES SORTENT AVEC LE TEXTE QUI LES ANNONCE.
#
# `lot` ne rendait que le texte. L'appelant l'envoyait, et les pièces des
# résultats — une capture d'écran, un fichier lu — restaient nulle part. Le
# cadre disait « écran joint » et l'image ne partait jamais. Le modèle le
# disait lui-même, en séance : « Je n'ai reçu que l'indication qu'un écran est
# joint, pas son contenu visuel ; je redemande la capture. » Il redemandait, on
# lui renvoyait la même promesse vide, et le tour tournait en rond.
_img = ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=b"PNG",
                origine="capture")
_avec = list(pt.lot([("1", ct.Resultat(texte="écran joint", pieces=[_img])),
                     ("2", ct.Resultat(texte="rien à joindre"))],
                    max_par_message=3))
egal("un seul message pour les deux résultats", len(_avec), 1)
egal("… et la pièce sort AVEC lui", [p.nom for p in _avec[0][1]],
     ["ecran.png"])
cas("… le texte l'annonce toujours", "écran joint" in _avec[0][0])

# LA CORRESPONDANCE NE SE RECONSTITUE PAS DE L'EXTÉRIEUR : c'est le
# regroupement qui décide quelles pièces vont avec quel message, et le refaire
# ailleurs, c'est risquer de le refaire autrement.
_trois = list(pt.lot(
    [(str(i), ct.Resultat(texte=f"r{i}",
                          pieces=[ct.Piece(genre=ct.IMAGE, nom=f"e{i}.png",
                                           octets=b"P", origine="capture")]))
     for i in range(4)], max_par_message=2))
egal("quatre résultats à deux par message font deux messages", len(_trois), 2)
egal("… et chaque message porte SES pièces, pas celles du voisin",
     [[p.nom for p in pieces] for _t, pieces in _trois],
     [["e0.png", "e1.png"], ["e2.png", "e3.png"]])

# ============================================================================
print()
print("— I. La bibliothèque n'EXÉCUTE rien (§ 3.5) —")
# ============================================================================
# CE CRITÈRE LISAIT LE MAUVAIS FICHIER, ET IL PASSAIT POUR CETTE RAISON.
#
# Il analysait `core/outils/protocole_textuel.py`, c'est-à-dire l'ANCÊTRE des
# deux protocoles — réduit depuis la scission à une pierre tombale qui lève
# `ImportError`. Une fois les docstrings retirées, il ne restait de ce fichier
# qu'un `raise` : aucun motif interdit ne pouvait s'y trouver, et le critère
# rendait vert en n'éprouvant RIEN. Il assertait même, deux lignes plus bas,
# contre `pt.__all__` — le protocole de Copilot — c'est-à-dire contre un autre
# fichier que celui qu'il venait de lire.
#
# **C'est le pire cas de figure : pas un banc rouge, un banc vert qui ment.**
# Et il garde l'invariant le plus dur du projet — § 3.5, la bibliothèque
# n'exécute rien. On analyse donc LES DEUX bibliothèques réelles, chacune
# nommée : ce qui n'est pas lu n'est pas gardé.
_BIBLIOTHEQUES = {
    "copilot": Path(_spt.origin),
    "local": (Path(__file__).resolve().parent.parent
              / "AIConnector/local/protocole.py"),
}
for _nom, _chemin in _BIBLIOTHEQUES.items():
    arbre = ast.parse(_chemin.read_text(encoding="utf-8"))
    for n in ast.walk(arbre):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) \
                and ast.get_docstring(n):
            n.body = n.body[1:]
    code = ast.unparse(arbre)
    interdits = [m for m in ("subprocess", "exec(", "eval(", "os.system",
                             "importlib", "__import__") if m in code]
    cas(f"[{_nom}] aucun moyen d'exécuter quoi que ce soit dans la "
        "bibliothèque de protocole : l'archive en portait un, homonyme de la "
        "méthode de la porte, et un connecteur l'aurait appelé par confusion "
        "de nom", not interdits, detail=str(interdits))
    cas(f"[{_nom}] … et rien qui appelle un exécuteur injecté non plus",
        "executer" not in code and "appeler(" not in code)
    # ET L'ON VÉRIFIE QU'IL Y AVAIT QUELQUE CHOSE À ÉPROUVER.
    #
    # C'est exactement ce qui manquait : le fichier analysé s'était réduit à un
    # `raise`, et l'absence de motif interdit ne prouvait plus rien. Un critère
    # qui ne peut pas échouer doit le dire — sinon il compte comme une garantie
    # alors qu'il n'est qu'un silence.
    cas(f"[{_nom}] … et il y avait bien du code à analyser — sans cela, "
        "l'absence de motif interdit ne prouve rien du tout",
        len(code) > 2000 and code.count("def ") >= 4,
        detail=f"{len(code)} signes, {code.count('def ')} fonctions")
cas("les DEUX protocoles sont analysés, pas seulement celui qu'on a sous la "
    "main : la scission a fait deux fichiers, et n'en garder qu'un laisse "
    "l'autre libre de tout",
    len(_BIBLIOTHEQUES) == 2 and all(p.is_file()
                                     for p in _BIBLIOTHEQUES.values()))
cas("elle ne fait que cadrer, extraire, valider, formater",
    {"catalogue_texte", "extraire", "lire", "resultat_texte"}
    <= set(pt.__all__))

# ============================================================================
print()
print("=" * 72)
# ============================================================================
print()
print("— Z. UNE ZONE MAL EMBALLÉE NE FAIT PAS PERDRE L'APPEL —")
# ============================================================================
# MESURÉ EN SÉANCE : « trame illisible : JSON illisible (Extra data,
# position 2) », deux fois, et plus aucun tool call ne passait.
#
# « Extra data, position 2 » est ce que rend `json.loads` quand une valeur
# minuscule est suivie d'autre chose — deux objets collés, ou un « {} »
# parasite devant le vrai. Or `extraire` passait TOUT le contenu d'une zone à
# un seul `json.loads` : un appel par ailleurs correct était perdu à cause de
# son voisin.
#
# La consigne demande « un appel par bloc » ; le modèle n'obéit pas toujours,
# et c'est à nous d'être tolérants — ce fichier l'est déjà pour les champs
# inconnus, « les refuser tout net ferait échouer des appels par ailleurs
# corrects ».

_APPEL = _json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "poste.lire", "arguments": {}}})
_AUTRE = _json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "poste.voir", "arguments": {"a": 1}}})


def _zone(contenu):
    return f"avant\n{pt.MARQUE_DEBUT}\n{contenu}\n{pt.MARQUE_FIN}\naprès"


def _valides(contenu):
    return [t.nom for t in pt.extraire(_zone(contenu)) if t.valide]


egal("une zone conforme donne son appel", _valides(_APPEL), ["poste.lire"])
egal("DEUX objets dans la même zone donnent DEUX appels — c'est le cas qui "
     "cassait tout : le second faisait rejeter le premier",
     _valides(_APPEL + "\n" + _AUTRE), ["poste.lire", "poste.voir"])
egal("un « {} » parasite devant ne fait pas perdre l'appel qui suit",
     _valides("{}\n" + _APPEL), ["poste.lire"])
egal("… ni de la prose autour", _valides(f"Voici :\n{_APPEL}\nVoilà."),
     ["poste.lire"])
egal("… ni un bloc de code markdown",
     _valides(f"```json\n{_APPEL}\n```"), ["poste.lire"])

_rien = pt.extraire(_zone("je ne sais pas faire"))
cas("une zone dont RIEN ne se lit rend quand même une trame fautive — se "
    "taire ferait croire au modèle que son appel a eu lieu (invariant 4)",
    len(_rien) == 1 and not _rien[0].valide, detail=str(_rien))

# ET LES IDENTIFIANTS RESTENT DISTINCTS. Le modèle écrit « 1 » pour tous ses
# appels ; deux appels tirés d'une même zone ne doivent pas se retrouver sous
# le même numéro, sinon on rend deux résultats à la même question.
_c = iter(range(1, 99))
_bons, _mauvais = pt.appels(_zone(_APPEL + "\n" + _AUTRE),
                            lambda: str(next(_c)))
egal("deux appels d'une même zone reçoivent DEUX identifiants",
     [a.id for a in _bons], ["1", "2"])

# ============================================================================
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
