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
"""Le VOCABULAIRE — étape 1, sur `core/contrats.py`.

`core/contrats.py` ne fait rien : il NOMME. C'est précisément pour cela qu'il
se prête si mal à la relecture — un fichier qui ne fait rien a l'air de ne rien
pouvoir casser. Or tout ce qui traverse une frontière passe par un de ces
types, et une définition qui glisse d'un demi-cran ici déplace la politique de
tout le reste sans qu'aucun appel ne change. Ce banc éprouve donc le CONTRAT,
pas l'implémentation : il appelle, et il regarde ce qui sort.

Les familles, et le défaut réel que chacune empêche de revenir :

  • **Les genres.** Trois, et trois seulement, sinon le corps ne peut plus
    appliquer une politique sans connaître le module qui a produit la donnée.
    `document` a été retiré au profit de `fichier`, qui couvre PLUS large — les
    pièces qu'aucun filtre ne sait lire. Aliaser silencieusement l'ancien nom
    ferait qu'une politique réglée du temps de `document` s'appliquerait
    demain à des pièces que l'archive bloquait d'emblée. C'est l'invariant 8
    appliqué à notre propre vocabulaire : un mot ne change pas de sens en
    silence — donc il est REFUSÉ, avec un message qui l'explique.

  • **La pièce.** Les octets d'abord, le chemin en repli. Ce n'est pas une
    préférence d'écriture : coller une image dans une console web se fait sans
    fichier ni presse-papier, et déclarer `chemin` unique porteur remettrait
    les captures sur le disque — ce que l'utilisateur ne veut pas. La forme du
    type doit rendre la voie « tout en RAM » exprimable, et `en_memoire` doit
    dire la vérité sur ce qui a été écrit.

  • **Les deux défauts d'omission.** Un outil de NOTRE catalogue sans risque
    vaut `destruction` : c'est une erreur de catalogue, on veut qu'elle bloque
    au premier essai. Un outil DÉDUIT d'un serveur adopté vaut `execution` :
    demandé à chaque appel, jamais mémorisable. Les fondre revient à retenir
    le plus permissif dans le cas où l'on en sait le plus — le document l'avait
    fait. Ce banc les tient séparés, et vérifie qu'un outil déduit ne devient
    jamais mémorisable, quoi qu'il déclare.

  • **Le blanc-seing.** `reseau`, `execution`, `destruction` ne se mémorisent
    jamais : propriété de la CLASSE, pas option laissée à `memorisable`. Un
    outil qui réclame `memorisable=True` ne doit pas l'obtenir.

  • **`composer()`.** L'unique endroit où la Règle 3 s'applique — un module
    peut être plus prudent que le corps, jamais moins. Les six lignes de la
    table du § 3.4 sont éprouvées une à une, plus les trois choses que la
    table ne dit pas mais qui la font tenir : le risque ne s'abaisse pas, un
    risque ILLISIBLE vaut le plus grave (invariant 1), et un refus du module
    l'emporte même sur un « autorisé » du corps, motif compris (invariant 4).

  • **`decision()`.** Les anciens `allow/deny/ask` se lisent encore, une fois,
    en lecture seule. Ce qui compte davantage : une valeur illisible retombe
    sur DEMANDER et jamais sur AUTORISE. On écrit donc le critère qui interdit
    le défaut permissif, pas seulement celui qui atteste la traduction.

  • **`SANS_OUTIL`.** `confidentialiser()` rend TROIS choses, pas deux. Le
    confondre avec un rejet fait tout jeter, y compris le texte que le filtre
    mécanique aurait su protéger ; le confondre avec un succès laisse partir
    une image non caviardée. Deux fautes symétriques, d'où une sentinelle : il
    doit être faux en booléen (pour qu'un `if resultat:` distrait ne le prenne
    pas pour un contenu) tout en restant distinguable de `None` PAR IDENTITÉ.

  • **`Resultat`.** Un refus n'est pas une panne, et il répond quand même. Son
    `texte` est un COMPTE RENDU : toute donnée du poste remonte en `Piece`, y
    compris du texte — sans quoi `texte` redevient le trou par lequel le
    presse-papier remonte sans filtre, ce qui est arrivé.

  • **Les contrats abstraits.** `Hote` porte exactement les quinze méthodes du
    § 6.4 : une de moins et un module ira la refaire lui-même, une de plus et
    la façade cesse d'être la liste close de ce qu'un module a le droit de
    demander. `evaluer()` est FACULTATIF là où `outils()` et `appeler()` sont
    obligatoires — un MCP simple ne doit pas avoir à l'écrire. Et
    `garanties()` vaut « impossible » par défaut : une protection qu'on ne
    peut pas tenir se DÉCLARE, elle ne se promet pas (invariant 12).

    python tests/etape1_contrats.py
"""

import copy
import dataclasses
import inspect
import sys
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


def refuse(titre, appel, doit_dire=()):
    """Le contrat exige un refus EXPLIQUÉ : un `ValueError` nu ne suffit pas,
    parce que celui qui le reçoit doit savoir quoi corriger."""
    try:
        appel()
    except ValueError as e:
        message = str(e)
        muets = [m for m in doit_dire if m.lower() not in message.lower()]
        if muets:
            return cas(titre, False,
                       detail=f"message muet sur {muets} : « {message} »")
        return cas(titre, True)
    except Exception as e:                                  # noqa: BLE001
        return cas(titre, False,
                   detail=f"{type(e).__name__} au lieu de ValueError : {e}")
    return cas(titre, False, detail="rien n'a été levé")


def accepte(titre, appel):
    try:
        appel()
        return cas(titre, True)
    except Exception as e:                                  # noqa: BLE001
        return cas(titre, False, detail=f"{type(e).__name__} : {e}")


def _ecriture_refusee(objet, champ, valeur="x"):
    try:
        setattr(objet, champ, valeur)
    except Exception:                                       # noqa: BLE001
        return True
    return False


def _instanciation_refusee(classe):
    try:
        classe()
    except TypeError:
        return True
    except Exception:                                       # noqa: BLE001
        return False
    return False


# ============================================================================
print("— A. Les genres : trois, et l'ancien nom refusé plutôt qu'aliasé —")

egal("les genres du sas sont exactement trois", set(ct.GENRES),
     {"texte", "image", "fichier"})
cas("« aucun » n'est pas un genre de pièce, seulement un genre de retour",
    ct.AUCUN not in ct.GENRES and ct.AUCUN in ct.GENRES_ET_AUCUN)
cas("un quatrième genre n'existe pas : « document » n'est plus dans la table",
    "document" not in ct.GENRES_ET_AUCUN)

refuse("une pièce de genre « document » est refusée, jamais convertie en douce",
       lambda: ct.Piece(genre="document", octets=b"x"),
       doit_dire=("document", "fichier"))
refuse("un genre inconnu est refusé, et le message dit lesquels sont attendus",
       lambda: ct.Piece(genre="tableur", octets=b"x"),
       doit_dire=("tableur",))

refuse("un outil qui déclare rendre du « document » est refusé au catalogue",
       lambda: ct.normaliser_outil({"nom": "lire", "genre_retour": "document"}),
       doit_dire=("document", "genre_retour"))
refuse("un outil qui déclare RECEVOIR du « document » est refusé aussi",
       lambda: ct.normaliser_outil({"nom": "ecrire", "genre_entrant": "document"}),
       doit_dire=("document", "genre_entrant"))
cas("l'ancien nom est documenté comme périmé, pas comme un alias en service",
    ct.GENRE_PERIME.get("document") == ct.FICHIER
    and "document" not in ct.GENRES)

# Un genre de retour illisible ne doit pas ouvrir un canal : il vaut « aucun »,
# c'est-à-dire « cet outil ne fait rien remonter » — le plus protecteur.
egal("un genre de retour illisible vaut « aucun », pas le genre le plus large",
     ct.normaliser_outil({"nom": "x", "genre_retour": "hologramme"})["genre_retour"],
     ct.AUCUN)


# ============================================================================
print()
print("— B. La pièce : les octets d'abord, le disque seulement en repli —")

img = ct.Piece(genre=ct.IMAGE, octets=b"\x89PNG", nom="ecran.png",
               origine="capture", identifiant="p1")
cas("une capture peut vivre ENTIÈREMENT en mémoire, sans fichier",
    img.octets == b"\x89PNG" and img.chemin is None)
cas("et `en_memoire` le dit", img.en_memoire)

sur_disque = ct.Piece(genre=ct.IMAGE, chemin="V:/tmp/ecran.png")
cas("le chemin reste possible — c'est le repli, pas la règle",
    sur_disque.octets is None)
cas("`en_memoire` est faux dès qu'un fichier a été écrit",
    not sur_disque.en_memoire)
cas("`en_memoire` reste vrai quand le chemin est vide : rien n'a été écrit",
    ct.Piece(genre=ct.IMAGE, octets=b"x", chemin="").en_memoire)

refuse("une pièce image sans octets NI chemin est refusée, pas tolérée vide",
       lambda: ct.Piece(genre=ct.IMAGE),
       doit_dire=("octets", "chemin"))
refuse("une pièce fichier sans octets NI chemin est refusée de même",
       lambda: ct.Piece(genre=ct.FICHIER, nom="rapport.pdf"),
       doit_dire=("octets", "chemin"))
refuse("une pièce texte sans texte est refusée : le genre porte son contenu",
       lambda: ct.Piece(genre=ct.TEXTE, octets=b"du texte"),
       doit_dire=("texte",))
accepte("un texte VIDE reste une pièce valide — vide n'est pas absent",
        lambda: ct.Piece(genre=ct.TEXTE, texte=""))

cas("l'identifiant existe, pour un verdict PAR pièce et non en bloc",
    "identifiant" in {f.name for f in dataclasses.fields(ct.Piece)}
    and ct.Piece(genre=ct.TEXTE, texte="a", identifiant="p2").identifiant == "p2")


# ============================================================================
print()
print("— C. Les deux défauts d'omission, et ils restent DEUX —")

o_catalogue = ct.normaliser_outil({"nom": "supprimer"})
o_deduit = ct.normaliser_outil({"nom": "supprimer"}, deduit=True)

egal("un outil de NOTRE catalogue sans risque vaut « destruction » — ça bloque",
     o_catalogue["risque"], ct.DESTRUCTION)
egal("un outil DÉDUIT sans risque vaut « execution » — demandé, pas muré",
     o_deduit["risque"], ct.EXECUTION)
cas("les deux défauts ne sont pas le même : les fondre retiendrait le plus "
    "permissif là où l'on en sait le plus",
    o_catalogue["risque"] != o_deduit["risque"])
cas("et aucun des deux n'est « lecture » : un inconnu ne passe pas sans regard",
    ct.LECTURE not in (o_catalogue["risque"], o_deduit["risque"]))

egal("un outil déduit n'est jamais mémorisable, même déclaré « lecture » et "
     "« memorisable » par son serveur",
     ct.normaliser_outil({"nom": "lire", "risque": ct.LECTURE,
                          "memorisable": True}, deduit=True)["memorisable"],
     False)
egal("le même outil, écrit par NOUS, garde le droit d'être mémorisé",
     ct.normaliser_outil({"nom": "lire", "risque": ct.LECTURE,
                          "memorisable": True})["memorisable"],
     True)
egal("un risque illisible au manifeste retombe sur le défaut, il ne survit pas",
     ct.normaliser_outil({"nom": "x", "risque": "tres-dangereux"})["risque"],
     ct.DESTRUCTION)
egal("une portée illisible vaut « locale », jamais « sortante »",
     ct.normaliser_outil({"nom": "x", "portee": "orbitale"})["portee"],
     ct.LOCALE)
refuse("un outil sans nom n'est pas un outil — un nom nu ne devient pas une méta",
       lambda: ct.normaliser_outil({"risque": ct.LECTURE}),
       doit_dire=("nom",))
cas("normaliser ne modifie pas le dictionnaire d'origine du module",
    (lambda d: (ct.normaliser_outil(d), "risque" not in d)[1])({"nom": "x"}))


# ============================================================================
print()
print("— D. Le blanc-seing : trois classes qui ne se mémorisent jamais —")

egal("les classes sans blanc-seing sont reseau, execution et destruction",
     set(ct.SANS_BLANC_SEING), {ct.RESEAU, ct.EXECUTION, ct.DESTRUCTION})
egal("les cinq classes de risque sont celles du § 3.3", set(ct.RISQUES),
     {"lecture", "ecriture", "reseau", "execution", "destruction"})

for r in ct.SANS_BLANC_SEING:
    egal(f"un outil « {r} » qui RÉCLAME d'être mémorisable ne l'obtient pas",
         ct.normaliser_outil({"nom": "x", "risque": r,
                              "memorisable": True})["memorisable"],
         False)
for r in (ct.LECTURE, ct.ECRITURE):
    egal(f"un outil « {r} » peut, lui, être mémorisé",
         ct.normaliser_outil({"nom": "x", "risque": r})["memorisable"], True)
egal("et il peut toujours renoncer lui-même à la mémorisation",
     ct.normaliser_outil({"nom": "x", "risque": ct.LECTURE,
                          "memorisable": False})["memorisable"], False)


# ============================================================================
print()
print("— E. composer() : la table du § 3.4, ligne par ligne —")

# La table ne rend pas le risque retenu ; c'est `memorisable` qui le trahit,
# puisqu'il découle de la classe. On s'en sert comme témoin.
egal("interdit + rien → interdit",
     ct.composer(ct.INTERDIT, None, ct.LECTURE)[0], ct.INTERDIT)
egal("interdit + n'importe quoi du module → interdit : un module ne rouvre "
     "jamais une porte fermée",
     ct.composer(ct.INTERDIT, ct.Exigence(risque=ct.LECTURE, memorisable=True,
                                          accord_humain=False),
                 ct.LECTURE)[0], ct.INTERDIT)
egal("et rien n'est mémorisable derrière un interdit",
     ct.composer(ct.INTERDIT, None, ct.LECTURE)[1], False)

egal("demander + rien → demander",
     ct.composer(ct.DEMANDER, None, ct.LECTURE)[0], ct.DEMANDER)
egal("demander + memorisable=False → demander, SANS « toujours »",
     ct.composer(ct.DEMANDER, ct.Exigence(memorisable=False), ct.LECTURE)[1],
     False)
egal("… et la question reste posée, elle n'est pas transformée en refus",
     ct.composer(ct.DEMANDER, ct.Exigence(memorisable=False), ct.LECTURE)[0],
     ct.DEMANDER)

egal("autorisé + accord_humain=True → demander : le module a relevé",
     ct.composer(ct.AUTORISE, ct.Exigence(accord_humain=True), ct.LECTURE)[0],
     ct.DEMANDER)
_d, _m, _motif = ct.composer(ct.AUTORISE, ct.Exigence(refus="rm -rf /"),
                             ct.EXECUTION)
egal("autorisé + refus=« … » → interdit", _d, ct.INTERDIT)
egal("… et le motif RESSORT, pour qu'il parte au LLM (invariant 4)",
     _motif, "rm -rf /")
egal("… et un refus ne laisse évidemment rien à mémoriser", _m, False)
egal("demander + accord_humain=True reste « demander » : relever ne veut pas "
     "dire refuser à la place de l'utilisateur",
     ct.composer(ct.DEMANDER, ct.Exigence(accord_humain=True), ct.LECTURE)[0],
     ct.DEMANDER)
egal("autorisé + rien → autorisé",
     ct.composer(ct.AUTORISE, None, ct.LECTURE)[0], ct.AUTORISE)

# --- ce que la table ne dit pas, et qui la fait tenir ----------------------
egal("un module peut RELEVER le risque : lecture déclarée, destruction exigée "
     "⇒ plus rien de mémorisable",
     ct.composer(ct.AUTORISE, ct.Exigence(risque=ct.DESTRUCTION),
                 ct.LECTURE)[1], False)
egal("un module ne peut pas l'ABAISSER : destruction déclarée, lecture exigée "
     "⇒ toujours pas mémorisable",
     ct.composer(ct.AUTORISE, ct.Exigence(risque=ct.LECTURE),
                 ct.DESTRUCTION)[1], False)
egal("un module ne rend pas mémorisable ce que sa classe interdit, même en le "
     "demandant explicitement",
     ct.composer(ct.DEMANDER, ct.Exigence(memorisable=True),
                 ct.RESEAU)[1], False)

egal("un risque EXIGÉ illisible vaut le plus grave, pas « hors classement » "
     "(invariant 1)",
     ct.composer(ct.AUTORISE, ct.Exigence(risque="rm-des-familles"),
                 ct.LECTURE)[1], False)
egal("un risque DÉCLARÉ illisible vaut le plus grave de la même façon",
     ct.composer(ct.AUTORISE, None, "bidule")[1], False)
egal("un refus du module l'emporte même quand le corps avait dit « autorisé »",
     ct.composer(ct.AUTORISE, ct.Exigence(refus="motif", accord_humain=False),
                 ct.LECTURE)[0], ct.INTERDIT)
egal("le défaut de `risque_declare` est « destruction » : composer sans rien "
     "savoir ne mémorise pas",
     ct.composer(ct.AUTORISE, None)[1], False)


# ============================================================================
print()
print("— F. decision() : lire l'ancien, sans jamais retomber sur permissif —")

egal("« deny » se lit encore", ct.decision("deny"), ct.INTERDIT)
egal("« ask » se lit encore", ct.decision("ask"), ct.DEMANDER)
egal("« allow » se lit encore", ct.decision("allow"), ct.AUTORISE)
egal("les nouveaux noms se lisent tels quels", ct.decision("autorise"),
     ct.AUTORISE)
egal("la casse et les espaces d'un fichier écrit à la main ne cassent rien",
     ct.decision("  Allow "), ct.AUTORISE)

_illisibles = (None, "", "oui", "yes", "true", "1", 1, True, 0, [], {},
               "AUTORISÉ", "peut-être", object())
for v in _illisibles:
    if ct.decision(v) == ct.AUTORISE:
        cas(f"une valeur illisible ne vaut JAMAIS « autorisé » : {v!r}", False,
            detail="autorise")
cas("aucune des valeurs illisibles éprouvées ne vaut « autorisé » "
    f"({len(_illisibles)} essais)",
    all(ct.decision(v) != ct.AUTORISE for v in _illisibles))
cas("elles retombent toutes sur « demander » — on demande, on ne refuse pas "
    "à la place de l'utilisateur",
    all(ct.decision(v) == ct.DEMANDER for v in _illisibles))
egal("le défaut déclaré de la fonction est « demander »",
     inspect.signature(ct.decision).parameters["defaut"].default, ct.DEMANDER)
cas("les anciennes valeurs sont une table de LECTURE : aucune n'a survécu "
    "dans les décisions courantes",
    not (set(ct.DECISIONS_ANCIENNES) & set(ct.DECISIONS)))


# ============================================================================
print()
print("— G. SANS_OUTIL : trois issues, pas deux —")


def _trancher(valeur):
    """Ce que le corps écrira. Les trois branches doivent être atteignables."""
    if valeur is ct.SANS_OUTIL:
        return "sans_outil"
    if valeur is None:
        return "rejet"
    return "retenu"


egal("« pas d'outil » se distingue de « rejeté »", _trancher(ct.SANS_OUTIL),
     "sans_outil")
egal("un rejet reste un rejet", _trancher(None), "rejet")
egal("un contenu vide reste un contenu retenu, pas un rejet", _trancher(""),
     "retenu")
cas("les trois issues sont bien trois, distinctes",
    len({_trancher(ct.SANS_OUTIL), _trancher(None), _trancher("texte")}) == 3)

cas("la sentinelle n'est pas None — c'est l'identité qui les sépare",
    ct.SANS_OUTIL is not None)
cas("… et elle ne lui est pas non plus ÉGALE : `== None` ne les confond pas",
    not (ct.SANS_OUTIL == None))       # noqa: E711  — c'est le propos du critère
cas("elle est FAUSSE en booléen : un `if resultat:` distrait ne la prend pas "
    "pour un contenu", not bool(ct.SANS_OUTIL))
cas("elle n'est pas égale à False non plus : faux n'est pas rejeté",
    not (ct.SANS_OUTIL == False))      # noqa: E712  — idem
egal("elle se nomme à la lecture d'un journal", repr(ct.SANS_OUTIL),
     "SANS_OUTIL")
cas("elle est unique : la reconstruire rend la MÊME, sinon l'identité ne "
    "prouverait plus rien", type(ct.SANS_OUTIL)() is ct.SANS_OUTIL)
cas("… y compris après une copie profonde d'un résultat",
    copy.deepcopy({"c": ct.SANS_OUTIL})["c"] is ct.SANS_OUTIL)


# ============================================================================
print()
print("— H. Resultat : un refus répond, et la donnée ne passe pas par `texte` —")

r = ct.Resultat.refus("le presse-papier est vide")
egal("un refus n'est pas un succès", r.ok, False)
egal("un refus DIT pourquoi (invariant 4 : on répond toujours)", r.motif,
     "le presse-papier est vide")
egal("un refus ne raconte rien dans `texte` — le motif est le porteur",
     r.texte, "")
cas("un refus ne joint évidemment rien", r.pieces == [] and r.productions == [])

r1, r2 = ct.Resultat(), ct.Resultat()
r1.pieces.append(ct.Piece(genre=ct.TEXTE, texte="a"))
cas("les pièces d'un résultat n'appartiennent qu'à lui : deux appels ne "
    "partagent pas la même liste", r2.pieces == [])

# La règle 1 du § 8.2 : toute donnée du poste remonte en `Piece`, y compris du
# texte. Le contrat doit rendre cette voie disponible et le compte rendu inutile
# comme porteur.
porteur = ct.Resultat(texte="3 messages trouvés",
                      pieces=[ct.Piece(genre=ct.TEXTE, texte="objet : facture",
                                       origine="courriel", identifiant="m1")])
cas("du texte remonté est une PIÈCE de genre texte — donc filtrable par le sas",
    porteur.pieces[0].genre == ct.TEXTE
    and porteur.pieces[0].texte == "objet : facture")
cas("… pendant que `texte` reste un compte rendu, sans le contenu",
    "facture" not in porteur.texte)
egal("un résultat par défaut ne remonte rien du tout", ct.Resultat().pieces, [])
cas("ce qui DESCEND a son propre porteur : confondre production et pièce "
    "rendrait le réglage des fichiers entrants imaginaire (invariant 7)",
    {"pieces", "productions"} <= {f.name for f in
                                  dataclasses.fields(ct.Resultat)})
egal("une production est un fichier à poser, de genre fichier par défaut",
     ct.Production(nom="rapport.txt").genre, ct.FICHIER)


# ============================================================================
print()
print("— I. Ce qui DESCEND vers le connecteur : figé, donc non réécrivable —")

appel = ct.AppelOutil(id="1", nom="capturer", arguments={})
cas("l'id d'un appel est attribué par le CONNECTEUR et ne se réécrit pas en "
    "route — sinon la correspondance id interne ↔ id de trame se perd",
    _ecriture_refusee(appel, "id"))
cas("le nom de l'outil appelé ne se réécrit pas non plus",
    _ecriture_refusee(appel, "nom"))
cas("une parole déjà découpée ne se réécrit pas après coup",
    _ecriture_refusee(ct.Parole(texte="bonjour"), "texte"))
cas("une fin porte son motif, figé", _ecriture_refusee(ct.Fin(motif="⏹"),
                                                       "motif"))
cas("les trois événements sont bien les trois du flux",
    set(ct.Evenement.__args__) == {ct.Parole, ct.AppelOutil, ct.Fin})

# ---- POURQUOI UN FLUX S'ARRÊTE : LE CODE, PAS LA PHRASE -------------------
#
# `Fin` ne portait qu'un motif en français. Il se lit à l'écran, et c'est sa
# raison d'être — mais le corps doit DÉCIDER : rejouer, se réauthentifier,
# renoncer. Décider en cherchant des mots dans une phrase, c'est router sur du
# texte : la phrase s'améliore un jour, et la décision change sans que personne
# l'ait voulu.
egal("une fin ordinaire ne porte AUCUN code : le modèle a fini de parler",
     (ct.Fin("").code, ct.Fin("").vide), ("", False))
egal("un flux vide se NOMME — c'est ce qui manquait pour qu'il cesse de "
     "ressembler à un tour ordinaire",
     ct.Fin("rien", code=ct.CODE_VIDE).vide, True)
cas("les codes sont déclarés, et ils couvrent ce qui se décide différemment : "
    "vide, tronqué, contexte plein, coupé, réseau, authentification, protocole",
    set(ct.CODES_FIN) == {ct.CODE_VIDE, ct.CODE_TRONQUE, ct.CODE_CONTEXTE,
                          ct.CODE_COUPE, ct.CODE_RESEAU, ct.CODE_AUTH,
                          ct.CODE_PROTOCOLE})
cas("AUCUN drapeau « réessayable » sur la fin : le code est un FAIT, ce qu'on "
    "en fait est une POLITIQUE — le connecteur constate, le corps décide",
    not any("essay" in f.name or "retry" in f.name
            for f in dataclasses.fields(ct.Fin)),
    detail=str([f.name for f in dataclasses.fields(ct.Fin)]))

# ---- REJOUER UN TOUR VIDE N'EST PAS TOUJOURS SANS DANGER ------------------
# Chez un cerveau local, rejouer ne coûte qu'une génération et rien n'est parti
# nulle part. Chez une console web, le message est DÉJÀ dans la conversation :
# le rejouer le retaperait, et l'utilisateur verrait sa question posée deux
# fois. Seul le connecteur sait, et le défaut refuse.
cas("`rejouable_a_vide` est FACULTATIVE, comme les autres capacités : une "
    "façade écrite avant elle reste valide",
    hasattr(ct.ConnecteurIA, "rejouable_a_vide")
    and not getattr(ct.ConnecteurIA.rejouable_a_vide,
                    "__isabstractmethod__", False))
egal("… et son défaut REFUSE : un connecteur qui ne se prononce pas ne se voit "
     "pas rejouer dans son dos",
     ct.ConnecteurIA.rejouable_a_vide(None), False)
egal("un tour part sans consigne système tant que le corps n'en pose pas",
     ct.Tour().consigne_systeme, "")
cas("… et la consigne système a son PROPRE porteur, distinct du texte de "
    "l'utilisateur et des pièces",
    {"texte", "pieces", "consigne_systeme"}
    == {f.name for f in dataclasses.fields(ct.Tour)})


# ============================================================================
print()
print("— J. Les contrats abstraits : la façade close, et les facultatifs —")

METHODES_HOTE = (
    "demander_autorisation", "arbitrer", "confidentialiser", "secret",
    # `demander_texte` est SÉPARÉE de `secret`, et la garder à part est le
    # critère : un secret ne s'affiche pas et ne se retient pas ; une adresse
    # de connexion s'affiche, se pré-remplit et se retient. Les fondre ferait
    # soit un mot de passe visible, soit un login redemandé chaque jour.
    "demander_texte",
    # ANNONCER n'est ni DEMANDER ni SONNER, et les trois restent distinctes.
    # `arbitrer` bloque le fil jusqu'à la réponse ; `sonner` réclame un tour de
    # parole et passe par la porte ; `annoncer` montre et rend la main. Les
    # fondre priverait un module du seul geste qui n'attend rien — celui qu'il
    # faut pour un nombre valable une minute.
    "annoncer",
    # `session_vivante` est SÉPARÉE d'`interrompu`, et c'est le fond du
    # correctif : le drapeau d'interruption est unique dans l'application, un
    # barge-in le lève comme un ⏹. Un travail de fond — ouvrir une console,
    # franchir une authentification — qui renonce sur `interrompu()` s'arrête
    # sur une coupure de parole. Une séance entière est tombée là-dessus.
    "session_vivante",
    "ressource", "capturer_ecran", "montrer_zone", "ecrire_presse",
    "maj_options", "maj_parametre", "journal", "interrompu", "reglage",
    "workspace", "volatil",
)

from core.porte.questions import Question as _Question           # noqa: E402


def _hote_facultatif():
    """Un hôte complet des ABSTRAITES seulement — pour éprouver les défauts
    des facultatives, qui sont là pour ce cas exact."""
    return type("HoteNu", (ct.Hote,),
                {n: (lambda self, *a, **k: None)
                 for n in ct.Hote.__abstractmethods__})()


egal("Hote porte exactement les méthodes du § 6.4 — pas une de moins",
     sorted(ct.Hote.__abstractmethods__), sorted(METHODES_HOTE))
cas("… et pas une de plus : la façade est la liste CLOSE de ce qu'un module a "
    "le droit de demander",
    not (set(ct.Hote.__abstractmethods__) - set(METHODES_HOTE)))
cas("elles sont toutes ABSTRAITES : un hôte incomplet ne s'instancie pas",
    all(getattr(getattr(ct.Hote, n), "__isabstractmethod__", False)
        for n in METHODES_HOTE))

# ---- LES FACULTATIVES : concrètes, et pour une raison précise -------------
#
# `sonner`, `autoriser_interne`, `coffre` et `retirer_annonce` sont CONCRÈTES
# plutôt qu'abstraites. Ce n'est pas de la tiédeur : une façade écrite avant
# elles — un banc, une doublure — reste valide et rend le défaut PRUDENT. Les
# rendre abstraites ferait tomber toutes ces façades au chargement,
# c'est-à-dire punir tout le monde de l'arrivée d'une capacité.
for _fac, _defaut in (("sonner", False), ("coffre", None),
                      ("retirer_annonce", None)):
    cas(f"« {_fac} » est facultative : une façade écrite avant elle reste "
        f"valide",
        hasattr(ct.Hote, _fac)
        and not getattr(getattr(ct.Hote, _fac), "__isabstractmethod__", False))
cas("… et son défaut ne fait RIEN plutôt que d'échouer : ne pas savoir "
    "retirer une annonce n'est pas une panne",
    _hote_facultatif().retirer_annonce("defi") is None)
cas("… tandis que `sonner` refuse par défaut : un corps qui ne sait pas rendre "
    "la parole ne doit pas laisser croire à un module qu'il reviendra",
    _hote_facultatif().sonner("m", "t") is False)

# UNE ANNONCE PEUT ÊTRE RETIRÉE, et c'est ce qui manquait. Elle n'attend aucune
# réponse : rien ne la ferme quand son objet disparaît. Le nombre de la double
# authentification vaut une minute, et la bulle restait après l'approbation,
# réclamant un geste déjà fait — le genre de message qui apprend à ne plus lire
# les messages.
egal("annoncer porte une CLÉ, sans quoi on ne saurait pas laquelle retirer",
     [p for p in inspect.signature(ct.Hote.annoncer).parameters
      if p != "self"], ["titre", "message", "delai", "cle"])
egal("… et la clé est facultative : une annonce qu'on ne retirera jamais n'a "
     "pas à en porter",
     inspect.signature(ct.Hote.annoncer).parameters["cle"].default, "")
cas("une Question porte la clé jusqu'à la bulle — `id` ne peut pas servir : il "
    "est attribué par la file, l'appelant ne le connaît pas au moment de poser",
    "cle" in {f.name for f in dataclasses.fields(_Question)})

_interdits = ("appeler_llm", "config_de", "dessiner", "fenetre", "llm",
              "config_globale", "acces_config")
cas("Hote n'offre ni accès au LLM, ni à la config d'un voisin, ni de dessin "
    "libre", not any(hasattr(ct.Hote, n) for n in _interdits))

_sig = inspect.signature(ct.Hote.demander_autorisation)
egal("demander_autorisation nomme le droit, l'aperçu, le motif et le délai",
     [p for p in _sig.parameters if p != "self"],
     ["droit", "apercu", "motif", "delai"])
egal("elle porte une échéance (invariant 10) : le délai est un paramètre",
     _sig.parameters["delai"].default, None)
egal("confidentialiser prend le genre ET le contenu",
     [p for p in inspect.signature(ct.Hote.confidentialiser).parameters
      if p != "self"], ["genre", "contenu"])
egal("écrire au presse-papier suppose du texte par défaut",
     inspect.signature(ct.Hote.ecrire_presse).parameters["genre"].default,
     ct.TEXTE)


def _hote_partiel(sauf=()):
    corps = {n: (lambda self, *a, **k: None)
             for n in METHODES_HOTE if n not in sauf}
    return type("HoteFactice", (ct.Hote,), corps)


accepte("un hôte qui implémente les quinze s'instancie",
        lambda: _hote_partiel()())
cas("un hôte à qui il manque `confidentialiser` ne s'instancie PAS — le sas "
    "n'est pas contournable par omission",
    _instanciation_refusee(_hote_partiel(sauf=("confidentialiser",))))
cas("… ni celui à qui il manque `demander_autorisation`",
    _instanciation_refusee(_hote_partiel(sauf=("demander_autorisation",))))


class _MCPMinimal(ct.ServiceMCP):
    """Un MCP simple : il n'écrit ni evaluer(), ni poignees()."""
    ID = "minimal"

    def outils(self):
        return [{"nom": "ping", "risque": ct.LECTURE}]

    def appeler(self, nom, arguments):
        return ct.Resultat(texte="pong")


egal("un ServiceMCP doit écrire outils() et appeler(), et rien d'autre",
     sorted(ct.ServiceMCP.__abstractmethods__), ["appeler", "outils"])
cas("evaluer() est FACULTATIF : un MCP simple s'instancie sans l'écrire",
    _MCPMinimal({}, None) is not None)
egal("… et son absence garde le risque déclaré, elle ne l'invente pas",
     _MCPMinimal({}, None).evaluer("ping", {}), None)
egal("poignees() est facultatif aussi, et vide par défaut",
     _MCPMinimal({}, None).poignees(), {})
egal("un MCP sans evaluer() compose exactement comme le corps l'avait décidé",
     ct.composer(ct.DEMANDER, _MCPMinimal({}, None).evaluer("ping", {}),
                 ct.LECTURE), (ct.DEMANDER, True, ""))


class _IAMinimale(ct.ConnecteurIA):
    def capacites_media(self):
        return {"texte": "natif"}

    def declarer_outils(self, outils):
        return True, ""

    def envoyer(self, tour):
        return iter(())

    def repondre_outils(self, resultats):
        return iter(())


egal("un ConnecteurIA doit écrire ce que le § 7.1 déclare obligatoire",
     sorted(ct.ConnecteurIA.__abstractmethods__),
     ["capacites_media", "declarer_outils", "envoyer", "repondre_outils"])
_ia = _IAMinimale({}, None)
egal("garanties() vaut « impossible » par défaut — on ne promet pas ce qu'on "
     "ne peut pas tenir (invariant 12)",
     _ia.garanties(), {"sans_trace": "impossible"})
cas("… et surtout pas True : une garantie fausse fait cesser de regarder",
    _ia.garanties().get("sans_trace") is not True)
egal("limites() est facultatif", _ia.limites(), {})
egal("OUTILS_INTERNES est vide par défaut, et se déclare au format § 3.3",
     _ia.OUTILS_INTERNES, [])
egal("risque_interne() est facultatif : sans lui, rien n'est relevé",
     _ia.risque_interne("bash", {}), None)
cas("interrompre_tour() et fermer() sont deux gestes distincts — l'un est "
    "réversible, l'autre non",
    ct.ConnecteurIA.interrompre_tour is not ct.Module.fermer
    and hasattr(_ia, "interrompre_tour") and hasattr(_ia, "fermer"))
egal("un connecteur qui ne sait pas porter de média le DIT au lieu d'échouer",
     _ia.coller_media(ct.IMAGE, b"x", "a.png")[0], False)

egal("un module part sur un paramétrage DÉCLARÉ, vide par défaut",
     ct.Module.schema_config(), [])
_conf = {"cle": "valeur"}
_mod = _MCPMinimal(_conf, None)
_conf["cle"] = "changée"
cas("la config remise au module est un INSTANTANÉ : le corps peut la modifier "
    "sans lui écrire dessus dans le dos", _mod.config["cle"] == "valeur")
egal("appliquer() accepte à chaud par défaut", _mod.appliquer("cle", 1),
     (True, ""))
egal("demarrer() réussit par défaut, et rend un motif quand il échoue",
     _mod.demarrer(), (True, ""))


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
