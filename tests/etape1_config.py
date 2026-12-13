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
"""La CONFIGURATION — étape 1, sur `core/config.py`.

C'est le banc où un défaut coûte le réglage de l'utilisateur. Les autres
fichiers de l'étape 1 protègent des contrats ; celui-ci protège une mémoire —
la seule chose de l'application qui survive à l'arrêt du programme. Un contrat
qui glisse se rattrape à la relecture suivante ; un réglage perdu ne se
rattrape pas, parce que personne ne se souvient de ce qu'il avait coché.

Les familles, et le défaut réel que chacune empêche de revenir :

  • **Déclaré ⇒ collecté** (invariant 1). Un champ offert à l'écran et jamais
    écrit dans le fichier marche en séance et meurt au redémarrage. C'est
    exactement ce qui a rendu la validation vocale inatteignable pendant des
    semaines : le réglage existait, on le cochait, il ne revenait jamais. La
    garde ne peut donc pas être « on a pensé à tout écrire » — elle doit être
    structurelle : un champ déclaré au schéma produit un défaut, et
    `verifier()` crie quand il n'en produit pas. On éprouve les deux sens :
    la configuration neuve ne fait rien dire à `verifier()`, et il suffit de
    retirer une clé pour qu'il la nomme.

  • **Présent ⇒ lu** (invariant 2). La faute symétrique, et la plus sournoise :
    un champ écrit que plus personne ne lit. On se croit protégé par un
    réglage qui ne commande rien. `verifier()` doit donc aussi regarder dans
    l'autre sens — ce qui est sous `core` et n'est déclaré nulle part.

  • **Le régime, et la table EXHAUSTIVE** (invariant 3). Promettre l'effet
    immédiat à un réglage qui attend le redémarrage, c'est le laisser croire
    appliqué. Le défaut d'un régime inconnu est donc `redemarrage`, le plus
    prudent, jamais `vif`, le plus agréable. Et le banc nomme les cinq
    réglages qu'il est le plus tentant de dire vifs — le modèle Whisper, la
    synthèse, les deux périphériques, la reconnaissance des voix : un modèle
    chargé et une carte son ouverte ne se rechargent pas parce qu'on a bougé
    une liste déroulante. À l'inverse les politiques de confidentialité sont
    vives par contrat : durcir un réglage en séance doit mordre tout de suite.

  • **Aucun secret au corps** (§ 11.3). Sur un poste hospitalier, un secret
    rangé dans un JSON est un secret qui finit ailleurs. Le critère est
    structurel : aucun champ de `SCHEMA_CORPS` n'est de type `secret`, et
    `verifier()` le dirait si l'un s'y glissait un jour.

  • **Les trois gardes de `ecrire_module()`** (§ 6.4). C'est le seul grain du
    document où une ambiguïté se paierait en AUTORISATIONS. Un module qui
    atteindrait `actif`, `droits` ou `politiques` se rouvrirait une porte que
    l'utilisateur a fermée. Le préfixe posé d'office est donc éprouvé à
    l'attaque — `droits.taper_texte`, `../poste/actif` — mais aussi par le
    cas retors : un mod qui déclarerait honnêtement un champ nommé `actif`
    écrit dans SA configuration, et la case de l'onglet ne bouge pas. Et le
    libellé d'attente n'est pas une valeur : l'enregistrer ferait chercher
    « (relevée à l'ouverture) » dans la liste des fenêtres au démarrage
    suivant, et échouer en accusant l'utilisateur d'un choix qu'il n'a pas
    fait.

  • **La migration, sur le VRAI fichier** (§ 11.4). Pas sur un jeu d'essai :
    `archive/voice_agent.config.json`, celui qui porte le réglage réellement
    en place. Une migration muette ressemble exactement à une migration qui
    n'a pas eu lieu, et la seconde repart aux défauts en écrasant l'original
    au premier enregistrement. Deux points s'y jouent plus que les autres :
    `saisir` et `touches` ne fusionnent pas — l'un est accordé, l'autre
    refusé, et les confondre couperait en silence une capacité ouverte — et
    `presse_politique_image: "desactive"` doit devenir `jamais`, parce que le
    mot disait deux choses opposées dans les deux tables (invariant 8).

  • **Ce qu'on abandonne se NOMME.** Un silence se lit comme un oubli, pas
    comme un rejet. Le micro-LLM sort du périmètre, la notion de mode
    disparaît, les clés d'API ne sont plus écrites : le banc exige que chacune
    de ces disparitions figure dans les « faits », y compris — surtout — quand
    la valeur était vide, parce que c'est le cas où l'on est le plus tenté de
    se taire.

  • **Refuser de démarrer plutôt que repartir aux défauts** (invariant 16.1).
    Un JSON illisible ou une migration en erreur doit arrêter l'application.
    Repartir aux défauts perd le réglage ET l'écrase au premier
    enregistrement : la panne se transforme en perte définitive.

  • **La sauvegarde `.bak`, une seule fois.** Si le second enregistrement
    écrasait la sauvegarde du premier, la copie de sûreté ne contiendrait plus
    l'original mais l'avant-dernier état — c'est-à-dire rien d'utile le jour
    où l'on en a besoin.

  • **Les tables qui protègent quand on ne comprend pas.** Une politique
    illisible rend `confidentialiser` : ni couper (on perdrait la source), ni
    ouvrir (on laisserait partir). Et la grille du § 9 n'offre au demandeur
    `auto` que ce que l'application propose vraiment d'elle-même — un réglage
    qui ne peut pas se déclencher est une protection imaginaire (invariant 7).

  • **Déclaré ⇒ LU**, la réciproque du miroir précédent — et c'est le sens qui
    ment à l'utilisateur. Un réglage déclaré, collecté, écrit, et lu par
    personne : on le coche, on le décoche, rien ne change, et l'on cherche la
    panne partout ailleurs. Quatre l'ont fait ensemble sur l'onglet
    Périphériques. Le banc balaie les CHAÎNES du code de `core/` — jamais la
    prose, jamais les noms du programme — et nomme tout réglage sans lecteur.

  • **Un modèle se CHOISIT, et la liste ne perd rien.** Quatre réglages de
    modèle se tapaient à la main — un chemin saisi se lit très bien à l'écran
    et ne désigne rien ; hors ligne, l'application ne démarre plus. Ils se
    relèvent désormais sur le disque. Mais une liste déroulante en lecture
    seule ne montre que ce qu'elle contient : un modèle rangé ailleurs
    n'apparaîtrait nulle part, le champ s'afficherait vide, et « Enregistrer »
    écrirait "". C'est la perte silencieuse que la migration des chemins
    absolus documente déjà, refaite par l'autre bout — la valeur courante est
    donc toujours réinjectée dans sa liste, y compris pour un micro débranché.

  • **Les défauts contre l'ARCHIVE.** L'archive fait foi : on s'en écarte avec
    une mesure, jamais avec une explication. Trois défauts avaient dérivé en
    silence, et celui du milieu — l'inertie du locuteur à 0,20 — dépassait à
    lui seul le seuil de création d'une voix : le locuteur courant ne pouvait
    plus jamais être délogé. Chaque écart doit désormais s'inscrire, avec sa
    mesure, dans une table qui rougit quand elle n'a plus lieu d'être.

    python tests/etape1_config.py
"""

import json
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
from core.manifeste import REDEMARRAGE, RECONNEXION, VIF, REGIMES

RACINE = Path(__file__).resolve().parent.parent
# LE PROTOTYPE A ÉTÉ RASSEMBLÉ SOUS `Arc/` : les configurations historiques ont
# suivi. Le banc les cherchait encore à la racine et rougissait pour une raison
# qui n'avait rien à voir avec la config — un rouge sans cause use le garde-fou
# plus sûrement qu'une absence de banc.
FICHIER_VIVANT = RACINE / "Arc" / "archive" / "voice_agent.config.json"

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


def nomme(titre, textes, fragment):
    """Un fait doit être DIT : on cherche le fragment dans la liste rendue."""
    trouve = any(fragment in t for t in textes)
    return cas(titre, trouve, detail=f"« {fragment} » ne figure nulle part")


def plainte_sur(plaintes, cle):
    return [p for p in plaintes if cle in p]


# ===========================================================================
print("— invariant 1 : un réglage déclaré doit être COLLECTÉ —")

_neuve = cf.Config()
_plaintes_neuve = cf.verifier(_neuve)

cas("une configuration neuve ne laisse aucun réglage déclaré sans valeur",
    _plaintes_neuve == [], detail=f"{_plaintes_neuve}")

_defauts = cf.defauts_corps()
_manquants = [c["cle"] for c in cf.SCHEMA_CORPS if c["cle"] not in _defauts]
cas("chaque champ du schéma du corps produit un défaut — la garde est "
    "structurelle, pas une liste tenue à la main",
    _manquants == [], detail=f"sans défaut : {_manquants}")

cas("un défaut qui vaut « aucun » est écrit quand même : input_device absent "
    "ferait crier verifier() à chaque démarrage, et une alarme qui crie à "
    "tort cesse d'être lue",
    "input_device" in _defauts and _defauts["input_device"] is None)

_ampute = cf.Config()
del _ampute.arbre["core"]["validations"]
cas("retirer « validations » du fichier est signalé — c'est le défaut exact "
    "qui a rendu la validation vocale inatteignable pendant des semaines",
    plainte_sur(cf.verifier(_ampute), "core.validations"))

_ampute2 = cf.Config()
del _ampute2.arbre["core"]["politique_generale"]
cas("retirer la politique générale est signalé aussi — la garde vaut pour "
    "tout champ déclaré, pas pour une poignée surveillée",
    plainte_sur(cf.verifier(_ampute2), "core.politique_generale"))

# « ses deux demandeurs » n'est plus vrai, et c'est voulu : un demandeur
# qui n'offre aucune ligne n'a pas de défaut à fournir. Ce qu'on exige,
# c'est que le défaut couvre EXACTEMENT ce qui se règle — ni case orpheline,
# ni réglage sans valeur.
cas("les défauts structurés sont fournis entiers : presse porte ses trois "
    "genres, et la grille exactement les demandeurs qui ont quelque chose "
    "à régler",
    set(_defauts["presse"]) == set(ct.GENRES)
    and set(_defauts["validations"]) == {
        d for d in cf.DEMANDEURS if cf.ORIGINES_PAR_DEMANDEUR.get(d)})

cas("le défaut d'un genre n'est pas partagé entre configurations : deux "
    "Config qui se marcheraient dessus perdraient un réglage sans le dire",
    cf.Config().arbre["core"]["presse"]["texte"]
    is not cf.Config().arbre["core"]["presse"]["texte"])

egal("un fichier copié ne part pas tout seul : presse.fichier.ramassage",
     _defauts["presse"]["fichier"]["ramassage"], cf.JAMAIS)

# ===========================================================================
print()
print("— invariant 2 : un réglage présent doit être LU —")

_intrus = cf.Config()
_intrus.arbre["core"]["reglage_fantome"] = True
cas("une clé écrite sous core que personne ne déclare est signalée — un "
    "champ que personne ne lit est pire qu'absent : on se croit protégé",
    plainte_sur(cf.verifier(_intrus), "core.reglage_fantome"))

_ancien = cf.Config()
_ancien.arbre["core"]["presse_politique_image"] = "desactive"
cas("une clé de l'ANCIENNE forme oubliée sous core est signalée — sinon un "
    "réglage d'hier resterait visible dans le fichier sans rien commander",
    plainte_sur(cf.verifier(_ancien), "presse_politique_image"))

# ===========================================================================
print()
print("— invariant 3 : le régime est déclaré, et la table est exhaustive —")

_sans_regime = [c["cle"] for c in cf.SCHEMA_CORPS
                if c.get("regime") not in REGIMES]
cas("tout champ du corps déclare un régime parmi les trois — un réglage "
    "ajouté sans régime fait échouer ce fichier",
    _sans_regime == [], detail=f"sans régime : {_sans_regime}")

egal("un réglage inconnu retombe sur le régime le plus PRUDENT",
     cf.regime("un_reglage_qui_nexiste_pas"), REDEMARRAGE)

cas("le défaut prudent n'est pas « vif » — promettre l'effet immédiat à un "
    "réglage qui attend le redémarrage le laisse croire appliqué",
    cf.regime("un_reglage_qui_nexiste_pas") != VIF)

for _cle in ("whisper_path", "tts_engine", "input_device", "output_device",
             "use_speaker_gate"):
    cas(f"« {_cle} » n'est PAS dit vif : un modèle chargé et une carte son "
        f"ouverte ne se rechargent pas parce qu'on a bougé une liste",
        cf.regime(_cle) != VIF, detail=f"régime {cf.regime(_cle)!r}")

for _cle in ("politique_generale", "cran", "presse", "caviardage_texte"):
    egal(f"durcir « {_cle} » en séance mord tout de suite", cf.regime(_cle),
         VIF)

cas("les trois régimes du § 11.2 sont exactement ceux que le corps connaît",
    set(REGIMES) == {VIF, RECONNEXION, REDEMARRAGE})

# ===========================================================================
print()
print("— invariant 5 : aucun secret n'est déclaré au corps (§ 11.3) —")

_secrets = [c["cle"] for c in cf.SCHEMA_CORPS if c["type"] == "secret"]
cas("aucun champ du corps n'est de type « secret » — sur un poste "
    "hospitalier, un secret rangé dans un JSON est un secret qui finit "
    "ailleurs",
    _secrets == [], detail=f"secrets déclarés : {_secrets}")

_faux = cf.Config()
_faux.arbre["core"]["jeton"] = "s3cr3t"
cas("un secret qui se glisserait au corps serait signalé par verifier()",
    plainte_sur(cf.verifier(_faux), "jeton"))

# ===========================================================================
print()
print("— § 6.4 garde 1 : un module n'écrit que dans SA configuration —")

SCHEMA_POSTE = [
    {"cle": "borne_saisie", "type": "entier", "libelle": "Longueur maximale",
     "defaut": 2000, "regime": "vif"},
    {"cle": "fenetre", "type": "choix", "libelle": "Fenêtre désignée",
     "dynamique": True, "options": [], "regime": "vif",
     "attente": "(relevée à l'ouverture)"},
    {"cle": "jeton", "type": "secret", "libelle": "Jeton d'accès",
     "regime": "reconnexion"},
]
# Un mod HONNÊTE qui déclarerait des champs portant ces noms-là : le préfixe
# doit les envoyer dans `config`, pas sur les tables d'autorisation.
SCHEMA_HOMONYMES = [
    {"cle": "actif", "type": "booleen", "libelle": "Un champ nommé actif"},
    {"cle": "droits", "type": "texte", "libelle": "Un champ nommé droits"},
    {"cle": "politiques", "type": "texte", "libelle": "Un champ nommé "
                                                      "politiques"},
]

_c1 = cf.Config()
_c1.ecrire("mcp.poste.actif", True)
_c1.ecrire("mcp.poste.droits.taper_texte", ct.AUTORISE)
_c1.ecrire("mcp.poste.politiques.image", cf.CONFIDENTIALISER)

_ok, _motif = _c1.ecrire_module("mcp", "poste", "droits.taper_texte",
                                ct.AUTORISE, SCHEMA_POSTE)
cas("un module ne peut pas viser « droits.taper_texte » — il se rouvrirait "
    "une porte que l'utilisateur a fermée", not _ok, detail=_motif)
egal("et le droit fermé n'a pas bougé", _c1.droit("mcp", "poste",
                                                  "taper_texte"),
     ct.AUTORISE)

_ok, _motif = _c1.ecrire_module("mcp", "poste", "../poste/actif", False,
                                SCHEMA_POSTE)
cas("un module ne peut pas remonter d'un cran par « ../poste/actif »",
    not _ok, detail=_motif)

_ok, _motif = _c1.ecrire_module("mcp", "poste", "politiques.image",
                                cf.AUTORISER, SCHEMA_POSTE)
cas("un module ne peut pas desserrer sa propre politique de confidentialité",
    not _ok, detail=_motif)
egal("et la politique posée par l'utilisateur tient",
     _c1.politique("mcp", "poste", "image"), cf.CONFIDENTIALISER)

_ok, _motif = _c1.ecrire_module("core", "presse", "presse_ecrire", True,
                                cf.SCHEMA_CORPS)
cas("aucun module n'écrit dans l'espace du corps", not _ok, detail=_motif)

_c2 = cf.Config()
_c2.ecrire("mcp.poste.actif", False)
_c2.ecrire("mcp.poste.droits.taper_texte", ct.INTERDIT)
_c2.ecrire("mcp.poste.politiques.texte", cf.DESACTIVE)
_r = [_c2.ecrire_module("mcp", "poste", c["cle"], v, SCHEMA_HOMONYMES)
      for c, v in zip(SCHEMA_HOMONYMES, (True, "ouvert", "ouvert"))]
cas("un mod qui déclare HONNÊTEMENT des champs nommés actif, droits et "
    "politiques est servi — le refus porte sur le chemin, pas sur le mot",
    all(ok for ok, _ in _r), detail=f"{_r}")
cas("…et le préfixe posé d'office les a envoyés dans SA configuration",
    _c2.config_module("mcp", "poste") == {"actif": True, "droits": "ouvert",
                                          "politiques": "ouvert"},
    detail=f"{_c2.config_module('mcp', 'poste')}")
cas("…pendant que la case de l'onglet, le droit et la politique de "
    "l'utilisateur sont restés exactement où il les avait mis",
    _c2.actif("mcp", "poste") is False
    and _c2.droit("mcp", "poste", "taper_texte") == ct.INTERDIT
    and _c2.politique("mcp", "poste", "texte") == cf.DESACTIVE)

# ===========================================================================
print()
print("— § 6.4 garde 2 : toute clé hors schéma est refusée —")

_c3 = cf.Config()
_ok, _motif = _c3.ecrire_module("mcp", "poste", "reglage_non_declare", 1,
                                SCHEMA_POSTE)
cas("une clé absente du schéma du module est refusée — c'est un défaut du "
    "mod, exactement comme un droit non déclaré (§ 3.2)", not _ok,
    detail=_motif)
cas("…et rien n'a été écrit : un refus ne laisse pas de trace à moitié",
    _c3.config_module("mcp", "poste") == {})

_ok, _ = _c3.ecrire_module("nulle_part", "poste", "borne_saisie", 10,
                           SCHEMA_POSTE)
cas("un espace de noms inconnu est refusé", not _ok)

# ===========================================================================
print()
print("— § 6.4 garde 3 : le secret, et le libellé d'attente —")

_ok, _motif = _c3.ecrire_module("mcp", "poste", "jeton", "s3cr3t",
                                SCHEMA_POSTE)
cas("un champ « secret » ne s'écrit pas, même déclaré au schéma du module",
    not _ok, detail=_motif)
cas("…et il n'a rien laissé derrière lui dans la configuration",
    "jeton" not in _c3.config_module("mcp", "poste"))

_ok, _motif = _c3.ecrire_module("mcp", "poste", "fenetre",
                                "(relevée à l'ouverture)", SCHEMA_POSTE)
cas("le libellé d'attente n'est pas une valeur : l'enregistrer ferait "
    "chercher « (relevée à l'ouverture) » dans la liste des fenêtres au "
    "démarrage suivant", not _ok, detail=_motif)

_ok, _motif = _c3.ecrire_module("mcp", "poste", "fenetre", "Bloc-notes",
                                SCHEMA_POSTE)
cas("un champ dynamique accepte en revanche une vraie valeur relevée à "
    "l'ouverture, options encore vides", _ok, detail=_motif)

# ===========================================================================
print()
print("— § 6.4 : la valeur est validée contre le schéma —")

_ok, _motif = _c3.ecrire_module("mcp", "poste", "borne_saisie", "beaucoup",
                                SCHEMA_POSTE)
cas("un entier attendu, une chaîne donnée : refus", not _ok, detail=_motif)
egal("…et la borne précédente n'a pas été remplacée par une valeur bancale",
     _c3.config_module("mcp", "poste").get("borne_saisie"), None)

SCHEMA_CHOIX = [{"cle": "vitesse", "type": "choix", "libelle": "Vitesse",
                 "options": ["rapide", "reflechi"], "defaut": "rapide"}]
_ok, _motif = _c3.ecrire_module("ai", "factice", "vitesse", "instantane",
                                SCHEMA_CHOIX)
cas("un choix hors des options déclarées est refusé", not _ok, detail=_motif)
_ok, _ = _c3.ecrire_module("ai", "factice", "vitesse", "reflechi",
                           SCHEMA_CHOIX)
cas("…et une option déclarée passe", _ok)
egal("…au bon endroit : ai.factice.config.vitesse",
     _c3.lire("ai.factice.config.vitesse"), "reflechi")

_ok, _ = _c3.ecrire_module("mcp", "poste", "borne_saisie", "4000",
                           SCHEMA_POSTE)
egal("un entier donné en chaîne est converti, pas rangé tel quel — sinon la "
     "borne se comparerait comme du texte au prochain usage",
     _c3.config_module("mcp", "poste").get("borne_saisie"), 4000)

# ===========================================================================
print()
print("— § 11.4 la migration du VRAI fichier —")

cas(f"le fichier vivant est là : {FICHIER_VIVANT.name}",
    FICHIER_VIVANT.exists())

_plat = json.loads(FICHIER_VIVANT.read_text(encoding="utf-8"))
_arbre, _faits, _erreurs = cf.migrer(_plat)

cas("la migration du fichier réellement en place ne produit AUCUNE erreur — "
    "sinon l'application refuserait de démarrer chez son utilisateur",
    _erreurs == [], detail=f"{_erreurs}")
cas("elle n'est pas muette : une migration silencieuse ressemble exactement "
    "à une migration qui n'a pas eu lieu", len(_faits) > 0)

_mig = cf.Config(_arbre, racine=RACINE)

# -- le cerveau
egal("llm_backend « copilot » → ai.actif", _mig.lire("ai.actif"), "copilot")
nomme("…et le déplacement est DIT", _faits, "llm_backend")

# -- les droits du poste : le point qui coûte une capacité
egal("saisir: allow → mcp.poste.droits.taper_texte",
     _mig.droit("mcp", "poste", "taper_texte"), ct.AUTORISE)
egal("touches: deny → mcp.poste.droits.taper_touches",
     _mig.droit("mcp", "poste", "taper_touches"), ct.INTERDIT)
cas("saisir et touches NE FUSIONNENT PAS : les confondre imposerait de "
    "retenir le plus strict, donc de couper en silence une capacité que "
    "l'utilisateur avait ouverte",
    _mig.droit("mcp", "poste", "taper_texte")
    != _mig.droit("mcp", "poste", "taper_touches"))
egal("presse_papier_lire → lire_presse", _mig.droit("mcp", "poste",
                                                    "lire_presse"),
     ct.AUTORISE)
egal("presse_papier_ecrire → ecrire_presse",
     _mig.droit("mcp", "poste", "ecrire_presse"), ct.AUTORISE)
egal("ecran_voir → voir_ecran", _mig.droit("mcp", "poste", "voir_ecran"),
     ct.AUTORISE)
egal("fenetre_active → voir_fenetre", _mig.droit("mcp", "poste",
                                                 "voir_fenetre"),
     ct.AUTORISE)
cas("aucun droit ne reste indexé par son ancien nom d'outil — sinon "
    "l'utilisateur retrouve un poste muet et aucune règle ne le lui explique",
    not (set(_mig.lire("mcp.poste.droits", {})) & set(cf.DROITS_POSTE)))
nomme("la traduction allow/deny/ask est DITE", _faits,
      "allow/deny/ask → autorise/interdit/demander")

# -- le catalogue maison éclaté
for _ident in ("navigateur", "fichiers", "assistance"):
    cas(f"mcp_serveurs.application=true → « {_ident} » reste coché",
        _mig.actif("mcp", _ident))
cas("…mais « systeme » reste DÉCOCHÉ : il n'était pas séparable hier, il "
    "l'est aujourd'hui, et son défaut est fermé",
    _mig.actif("mcp", "systeme") is False)
nomme("…et l'éclatement est DIT", _faits, "mcp_serveurs.application")

# -- le presse-papier : deux axes
egal("presse_politique_texte « cumul » → ramassage",
     _mig.lire("core.presse.texte.ramassage"), cf.CUMUL)
egal("presse_arbitrage_texte « autoriser » → mode",
     _mig.lire("core.presse.texte.mode"), cf.AUTORISER)
egal("presse_politique_image « desactive » → « jamais » : le mot disait "
     "deux choses opposées dans les deux tables (invariant 8)",
     _mig.lire("core.presse.image.ramassage"), cf.JAMAIS)
cas("…et il ne survit surtout pas sous son ancien nom, qui veut dire autre "
    "chose sur l'autre axe",
    _mig.lire("core.presse.image.ramassage") != cf.DESACTIVE)
egal("presse_arbitrage_image « proposer » → mode",
     _mig.lire("core.presse.image.mode"), cf.PROPOSER)
egal("presse_politique_fichier « demander » → ramassage",
     _mig.lire("core.presse.fichier.ramassage"), cf.DEMANDER_RAMASSAGE)
egal("presse_arbitrage_fichier « imposer » → mode",
     _mig.lire("core.presse.fichier.mode"), cf.IMPOSER)
cas("les deux axes sont portés pour les TROIS genres — perdre le premier "
    "axe, c'est perdre « dernier », la propriété de confidentialité la plus "
    "forte de l'application",
    all(set(_mig.lire(f"core.presse.{g}", {})) == {"ramassage", "mode"}
        for g in ct.GENRES))
nomme("…et la bascule « desactive » → « jamais » est DITE", _faits,
      "« desactive » → « jamais »")

_platb = dict(_plat)
_platb["presse_lire_texte"] = False
_ab, _fb, _eb = cf.migrer(_platb)
egal("presse_lire_texte=false disait la même chose autrement : ramassage "
     "« jamais »", _ab["core"]["presse"]["texte"]["ramassage"], cf.JAMAIS)

# -- le workspace et les chemins
egal("agent_workdir → core.workspace", _mig.lire("core.workspace"),
     "agent_workspace")
cas("…et le chemin ABSOLU est devenu relatif : un exécutable déplacé doit "
    "démarrer", not Path(_mig.lire("core.workspace")).is_absolute())
# Par ce que le champ CONTIENT, pas par son widget. Trois de ces chemins se
# choisissent maintenant dans une liste déroulante, donc leur `type` vaut
# « choix » : un contrôle par type les aurait laissés sortir du balayage sans
# rien dire, et ce critère serait resté vert en ne regardant plus qu'eux.
_absolus = [c["cle"] for c in cf.SCHEMA_CORPS
            if cf.porte_un_chemin(c)
            and isinstance(_arbre["core"].get(c["cle"]), str)
            and Path(_arbre["core"][c["cle"]]).is_absolute()]
cas("aucun chemin du corps ne reste absolu après migration",
    _absolus == [], detail=f"{_absolus}")
egal("…et il se relit à la racine d'installation",
     _mig.chemin_absolu("core.workspace"), RACINE / "agent_workspace")
egal("whisper_path absolu → relatif", _mig.lire("core.whisper_path"),
     "models/whisper-fast-base")

_hors = cf.migrer({"whisper_path": "D:\\modeles\\whisper-large-v3"})[0]
egal("un chemin absolu HORS de l'installation est CONSERVÉ : le réduire à "
     "son nom de fichier ferait chercher le modèle à la racine du projet, "
     "et le réglage serait perdu sans que rien ne le dise",
     _hors["core"]["whisper_path"], "D:\\modeles\\whisper-large-v3")

# -- les secrets retirés, et ce qu'on abandonne
cas("api_key ne survit nulle part dans l'arbre migré (§ 11.3)",
    "api_key" not in json.dumps(_arbre))
nomme("…et son retrait figure dans les faits, MÊME vide dans le fichier — "
      "c'est le cas où l'on est le plus tenté de se taire", _faits, "api_key")
for _cle in ("micro_llm_path", "micro_modeles", "micro_affectations",
             "local_llm_mode", "agent_mode"):
    nomme(f"« {_cle} » est abandonné ET NOMMÉ — un silence se lit comme un "
          f"oubli, pas comme un rejet", _faits, _cle)
    cas(f"…et « {_cle} » ne traîne plus dans l'arbre",
        _cle not in json.dumps(_arbre))

_inconnues = [f for f in _faits if f.startswith("non traduites")]
cas("aucune clé du fichier vivant n'échappe à la table — et celles qui "
    "échapperaient seraient nommées, pas jetées en silence",
    _inconnues == [], detail=f"{_inconnues}")

# -- idempotence
_re, _refaits, _reerr = cf.migrer(_arbre)
cas("migrer un arbre déjà migré ne le retouche pas : au deuxième "
    "démarrage la migration ne doit plus rien trouver à faire",
    _re == _arbre and _refaits == [] and _reerr == [])
_re2, _, _ = cf.migrer(_re)
cas("…et c'est stable au troisième passage", _re2 == _arbre)

_vide, _, _errv = cf.migrer("pas un objet")
cas("une configuration qui n'est pas un objet est une erreur, pas un arbre "
    "vide accepté en silence", _errv != [])

# ===========================================================================
print()
print("— verifier() APRÈS migration du vrai fichier —")

_apres = cf.verifier(_mig)
cas("le fichier vivant migré ne laisse aucun manquement — c'est l'invariant "
    "1 mesuré sur le vrai réglage, pas sur un jeu d'essai",
    _apres == [], detail=f"{_apres}")

cas("la migration seule ne produit PAS tous les champs déclarés — elle ne "
    "traduit que ce qui était écrit",
    "politique_generale" not in _arbre["core"])
egal("…et c'est Config qui referme l'invariant : absent du fichier ⇒ le "
     "défaut du SCHÉMA s'applique, jamais « rien »",
     _mig.lire("core.politique_generale"),
     cf.defaut_de("politique_generale"))
_trous = [c["cle"] for c in cf.SCHEMA_CORPS
          if c["cle"] not in _mig.arbre["core"]]
cas("…pour TOUS les champs déclarés, pas seulement celui-là",
    _trous == [], detail=f"{_trous}")

# ===========================================================================
print()
print("— charger() : refuser de démarrer plutôt que repartir aux défauts —")

_tmp = Path(tempfile.mkdtemp(prefix="etape1_config_"))

_casse = _tmp / "casse.json"
_casse.write_text('{"capture_mode": "plein",,}', encoding="utf-8")
try:
    cf.charger(_casse)
    cas("un JSON illisible lève ConfigIllisible — repartir aux défauts perd "
        "le réglage ET l'écrase au premier enregistrement", False,
        detail="aucune exception")
except cf.ConfigIllisible:
    cas("un JSON illisible lève ConfigIllisible — repartir aux défauts perd "
        "le réglage ET l'écrase au premier enregistrement", True)
except Exception as e:  # noqa: BLE001
    cas("un JSON illisible lève ConfigIllisible", False,
        detail=f"{type(e).__name__}")

_fautif = _tmp / "fautif.json"
_fautif.write_text(json.dumps({"presse_politique_texte": "n_importe_quoi"}),
                   encoding="utf-8")
try:
    cf.charger(_fautif)
    cas("une migration EN ERREUR arrête aussi le démarrage — un réglage "
        "qu'on n'a pas su traduire ne se remplace pas par un défaut", False,
        detail="aucune exception")
except cf.ConfigIllisible:
    cas("une migration EN ERREUR arrête aussi le démarrage — un réglage "
        "qu'on n'a pas su traduire ne se remplace pas par un défaut", True)

_absent = _tmp / "jamais_ecrit.json"
_neuf = cf.charger(_absent)
cas("un fichier ABSENT, en revanche, n'est pas une panne : c'est un premier "
    "démarrage, et il part aux défauts",
    isinstance(_neuf, cf.Config) and cf.verifier(_neuf) == [])

_vrai = cf.charger(FICHIER_VIVANT, racine=RACINE)
egal("charger() migre au passage : le fichier vivant rend ai.actif",
     _vrai.lire("ai.actif"), "copilot")
egal("…et le droit que l'utilisateur avait refusé le reste",
     _vrai.droit("mcp", "poste", "taper_touches"), ct.INTERDIT)

# ===========================================================================
print()
print("— enregistrer() : l'original mis de côté UNE SEULE FOIS —")

_cible = _tmp / "config.json"
_ORIGINAL = json.dumps({"capture_mode": "fenetre", "presse_ecrire": True},
                       ensure_ascii=False)
_cible.write_text(_ORIGINAL, encoding="utf-8")
_bak = _cible.with_suffix(_cible.suffix + ".bak")

_c = cf.charger(_cible)
egal("le réglage de l'utilisateur a bien été relu avant réécriture",
     _c.lire("core.capture_mode"), "fenetre")
cf.enregistrer(_c, _cible)
cas("le premier enregistrement met l'original de côté", _bak.exists())
egal("…et la sauvegarde contient bien l'ORIGINAL",
     _bak.read_text(encoding="utf-8"), _ORIGINAL)

_c.ecrire("core.capture_mode", "plein")
cf.enregistrer(_c, _cible)
egal("un second enregistrement N'ÉCRASE PAS la sauvegarde : sinon le .bak "
     "ne contiendrait plus l'original mais l'avant-dernier état, c'est-à-"
     "dire rien d'utile le jour où l'on en a besoin",
     _bak.read_text(encoding="utf-8"), _ORIGINAL)

_relu = json.loads(_cible.read_text(encoding="utf-8"))
egal("…et le nouveau réglage, lui, est bien sur le disque",
     _relu["core"]["capture_mode"], "plein")
_absents = [c["cle"] for c in cf.SCHEMA_CORPS if c["cle"] not in
            _relu["core"]]
cas("le fichier ÉCRIT porte tous les champs déclarés — « déclaré ⇒ "
    "collecté » devient vrai sur le disque, pas seulement en mémoire",
    _absents == [], detail=f"{_absents}")
cas("…et les trois espaces de noms y sont",
    set(_relu) == {"core", "ai", "mcp"}, detail=f"{sorted(_relu)}")

_relu_c = cf.Config(_relu)
cas("un aller-retour disque ne fait rien dire à verifier()",
    cf.verifier(_relu_c) == [])

# ===========================================================================
print()
print("— politique() : une table illisible PROTÈGE —")

_p = cf.Config()
_p.ecrire("mcp.poste.politiques.image", "quelque_chose_dinconnu")
egal("une valeur inconnue rend « confidentialiser » : ni couper, ni ouvrir",
     _p.politique("mcp", "poste", "image"), cf.CONFIDENTIALISER)
cas("…surtout pas « autoriser » : on laisserait partir ce qu'on n'a pas su "
    "lire", _p.politique("mcp", "poste", "image") != cf.AUTORISER)
cas("…et surtout pas « desactive » : on perdrait la source sans le dire",
     _p.politique("mcp", "poste", "image") != cf.DESACTIVE)

_p.ecrire("mcp.poste.politiques.texte", None)
egal("une valeur nulle protège pareillement",
     _p.politique("mcp", "poste", "texte"), cf.CONFIDENTIALISER)

egal("une politique jamais réglée vaut « defaut » : elle s'en remet à la "
     "politique générale, ce qui est un choix, pas une lacune",
     _p.politique("mcp", "inconnu", "texte"), cf.DEFAUT)

for _v in cf.MODES_CONFIDENTIALITE:
    _p.ecrire("mcp.poste.politiques.fichier", _v)
    egal(f"le mode « {_v} », lui, est rendu tel quel",
         _p.politique("mcp", "poste", "fichier"), _v)

egal("l'omission d'un droit vaut DEMANDER, jamais autorisé (invariant 16.5)",
     cf.Config().droit("mcp", "poste", "taper_texte"), ct.DEMANDER)

# ===========================================================================
print()
print("— § 9 : qui valide, et comment —")

egal("les demandeurs sont exactement deux", set(cf.ORIGINES_PAR_DEMANDEUR),
     set(cf.DEMANDEURS))
egal("le demandeur « llm » se règle sur TOUTES les origines",
     set(cf.ORIGINES_PAR_DEMANDEUR["llm"]), set(cf.ORIGINES))
# ET CELUI DE L'APPLICATION N'EN OFFRE AUCUNE — mesuré, pas décidé :
# `mode_pour()` n'a qu'un appelant dans tout le corps, et il passe `LLM` en
# dur. Ses trois lignes se réglaient sans pouvoir se déclencher.
egal("le demandeur « auto » n'offre plus rien : un réglage qui ne peut pas "
     "se déclencher est une protection imaginaire (invariant 7)",
     set(cf.ORIGINES_PAR_DEMANDEUR["auto"]), set())

for _d in (d for d in cf.DEMANDEURS if cf.ORIGINES_PAR_DEMANDEUR.get(d)):
    egal(f"« {_d} » : ce qui est offert est exactement ce qui a un défaut — "
         f"ni case orpheline, ni réglage sans valeur",
         set(cf.VALIDATIONS_DEFAUT[_d]),
         set(cf.ORIGINES_PAR_DEMANDEUR[_d]))
    egal(f"« {_d} » : une capture sort une IMAGE du poste, on la regarde "
         f"avant", cf.VALIDATIONS_DEFAUT[_d]["capture"], cf.ECRAN)

_hors_modes = [(d, o, m) for d, t in cf.VALIDATIONS_DEFAUT.items()
               for o, m in t.items() if m not in cf.MODES_VALIDATION]
cas("tous les défauts de la grille sont des modes déclarés",
    _hors_modes == [], detail=f"{_hors_modes}")

_pas_auto = [o for o, m in cf.VALIDATIONS_DEFAUT["llm"].items()
             if m != cf.AUTO]
# DEUX ORIGINES SORTENT DU LOT, et pour la même raison : ce qui s'y joue se
# REGARDE avant de partir. Une capture sort une image du poste ; le coffre
# livre ou range un secret, et l'on ne valide pas cela d'un « oui » lancé à la
# cantonade. Toutes les autres retombent sur `auto` — la politique décide.
# TROIS, depuis que le courrier a sa ligne. Ce qui sort du poste est alors le
# CONTENU d'une boîte aux lettres — sur ce poste-là il porte des noms de
# patients — et cela se regarde, exactement comme une capture.
egal("capture, coffre et courriel sont les SEULS défauts du demandeur llm "
     "qui ne soient pas « auto » : ce sont les trois qui se regardent avant "
     "de partir",
     sorted(_pas_auto), ["capture", "coffre", "courriel"])

cas("« auto » et « à la voix » restent sur deux axes distincts : auto_vocal "
    "existe, sinon « la politique décide » se lirait « on ne me demande "
    "rien »", cf.AUTO_VOCAL in cf.MODES_VALIDATION
    and cf.AUTO_VOCAL != cf.AUTO)

egal("les origines du § 9.1 sont celles du vocabulaire du § 9.5 — dont "
     "« courriel », ajoutée le jour où l'on a mesuré qu'un MCP entier "
     "tombait sur le REPLI `agent` faute d'avoir sa propre ligne",
     set(cf.ORIGINES), {"capture", "presse", "navigation", "frappe",
                        "fichiers", "commande", "coffre", "courriel",
                        "agent"})
# ET LA CONFIGURATION NE LES RECOPIE PLUS : elle CITE la porte. Les deux listes
# ont vécu côte à côte, écrites à la main, et ont divergé au premier ajout —
# l'origine « coffre » n'a été posée que d'un côté. Chacune avait l'air juste.
from core.porte import validation as vd                        # noqa: E402
cas("… et ce sont LES MÊMES objets que ceux de la porte : la porte fait foi, "
    "la configuration la cite, et une divergence n'est plus exprimable",
    cf.ORIGINES is vd.ORIGINES
    and cf.ORIGINES_PAR_DEMANDEUR is vd.ORIGINES_PAR_DEMANDEUR)
cas("« presse » est UNE origine pour les trois genres du veilleur — "
    "l'archive projetait texte, image et fichier sur trois, et le pont se "
    "faisait tout seul et mal",
    "presse" in cf.ORIGINES
    and not (set(ct.GENRES) & set(cf.ORIGINES)))

cas("le ramassage et la confidentialité ne partagent aucun mot : « jamais » "
    "d'un côté, « desactive » de l'autre (invariant 8)",
    not (set(cf.RAMASSAGES) & set(cf.MODES_CONFIDENTIALITE)))

# ===========================================================================
print("\n— Z. LU ⇒ DÉCLARÉ — le miroir du piège qui a coûté des semaines —")
# ===========================================================================
# « Déclaré ⇒ collecté ⇒ lu » a un revers, et il est aussi coûteux : un réglage
# LU par le code et jamais DÉCLARÉ au schéma n'a aucun écran, aucun défaut, et
# ne peut donc jamais être réglé. Il a l'air de marcher — il prend la valeur
# passée en secours à `lire()` — jusqu'au jour où quelqu'un le cherche.
#
# C'est ainsi que le détecteur de fin de tour est resté introuvable : le code
# lisait `core.turn_detector_path`, personne ne l'avait déclaré, et le dossier
# réel ne portait pas le nom que le secours supposait.
import ast as _ast

_declarees = {c["cle"] for c in cf.SCHEMA_CORPS}
_lues = {}
for _f in (RACINE / "core").rglob("*.py"):
    for _n in _ast.walk(_ast.parse(_f.read_text(encoding="utf-8"))):
        # `<quelque chose>.lire("core.X", …)` — et RIEN d'autre. Chercher la
        # chaîne « core. » à la grep attraperait les noms de journaux, qui
        # s'appellent tous ainsi.
        if not (isinstance(_n, _ast.Call)
                and isinstance(_n.func, _ast.Attribute)
                and _n.func.attr == "lire" and _n.args):
            continue
        _a = _n.args[0]
        # Les tables se lisent par un chemin CALCULÉ — `f"core.presse.{genre}.
        # ramassage"`. On prend le morceau littéral de tête : sans lui, les
        # trois tables échapperaient au contrôle, et ce sont justement elles
        # qui portent les protections.
        if isinstance(_a, _ast.JoinedStr) and _a.values                 and isinstance(_a.values[0], _ast.Constant):
            _tete = str(_a.values[0].value)
        elif isinstance(_a, _ast.Constant) and isinstance(_a.value, str):
            _tete = _a.value
        else:
            continue
        if not _tete.startswith("core."):
            continue
        _bouts = _tete.split(".")
        # `_bouts[1]` vide, c'est `f"core.{cle}"` : la clé est calculée et
        # ce contrôle ne peut rien en dire. On passe plutôt que de deviner.
        if len(_bouts) > 1 and _bouts[1]:
            _lues.setdefault(_bouts[1], set()).add(_f.name)

# L'IDIOME DES AIDES, qui échappait au contrôle précédent : `_decimal(cfg,
# "echo_guard_s", 1.5)` construit sa clé par `f"core.{cle}"`, dont la tête
# littérale est « core. » et ne dit rien. Toute la couche vocale lit ainsi,
# et quatre de ses réglages n'étaient déclarés nulle part — dont la traîne
# d'écho, qui valait donc `None` à l'écran. Un garde-fou aveugle sur une
# famille entière est pire qu'aucun : il rassure.
for _f in (RACINE / "core").rglob("*.py"):
    for _n in _ast.walk(_ast.parse(_f.read_text(encoding="utf-8"))):
        if isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Name)                 and _n.func.id in ("_entier", "_decimal", "_texte")                 and len(_n.args) >= 2                 and isinstance(_n.args[1], _ast.Constant)                 and isinstance(_n.args[1].value, str):
            _lues.setdefault(_n.args[1].value, set()).add(_f.name)

# Les tables structurées se lisent par un chemin profond — `core.presse.texte.
# mode` — et c'est leur RACINE qui est déclarée.
egal("aucun réglage n'est lu sans être déclaré — sinon il n'a ni écran, ni "
     "défaut, et il a l'air de marcher jusqu'au jour où on le cherche",
     sorted(k for k in _lues if k not in _declarees), [])
cas("… et le critère MORD : il trouve bien les clés réellement lues",
    len(_lues) > 15, detail=f"{len(_lues)} clés lues")
cas("… dont les tables, par leur racine", "presse" in _lues)
cas("… ET celles que les aides `_entier` / `_decimal` vont chercher : c'est "
    "toute la couche vocale, et elle échappait au contrôle",
    "echo_guard_s" in _lues and "bargein_pause_ms" in _lues)


# ===========================================================================
print("\n— Z bis. DÉCLARÉ ⇒ LU — la réciproque, et elle a coûté la journée —")
# ===========================================================================
# La section précédente prend le piège par un bout ; celui-ci le prend par
# l'autre, et c'est le bout qui MENT À L'UTILISATEUR. Un réglage déclaré au
# schéma, collecté par l'écran, écrit dans `config.json` — et lu par personne :
# on le coche, on le décoche, on enregistre, rien ne change. L'écran affirme
# une commande qui n'est branchée nulle part, et l'on cherche la panne partout
# ailleurs.
#
# Quatre l'ont fait ensemble : `use_turn_detector`, `use_speaker_gate`,
# `diarize`, `auto_detect_speakers`. Quatre cases sur l'onglet Périphériques,
# quatre promesses, aucun lecteur.
#
# Comment on repère une lecture. Les idiomes du dépôt sont `cfg.lire(
# "core.<cle>")` et les aides locales `_entier(cfg, "<cle>", …)` / `_decimal`
# / `_coche` de `micro.py`, `diarisation.py`, `moteurs/__init__.py` — toutes
# nomment la clé par une CHAÎNE. On balaie donc `core/**/*.py` en cherchant le
# nom de la clé, et l'on ne regarde QUE les chaînes du code : le piège s'est
# refermé quatre fois sur ce projet en trouvant la clé dans la prose qui
# explique justement son absence, et une fois de plus en la trouvant parmi les
# NOMS du programme — `resume`, le réglage, passait pour lu à cause de deux
# fonctions `resume` qui n'ont rien à voir avec lui.
from tests.lecture_code import chaines_du_code as _chaines_du_code

# LES EXEMPTIONS, et la raison de chacune écrite à côté. Une exemption muette
# ne se distingue plus d'un oubli : personne ne saura si elle protège quelque
# chose ou si elle couvre le défaut qu'on traque. Elle est donc NOMMÉE, courte,
# et le dernier critère de la section la fait rougir dès qu'elle ne correspond
# plus à rien — une exemption périmée est un trou qui s'élargit.
LUES_AILLEURS: dict[str, str] = {}

# CE QUI EST DÉCLARÉ ET PAS ENCORE BRANCHÉ, nommé un par un. Ce n'est pas une
# liste d'exemptions : c'est un CLIQUET. Le critère exige que l'ensemble des
# orphelins soit EXACTEMENT celui-ci — donc un réglage nouveau qu'on oublierait
# de brancher rougit, et un réglage qu'on vient de brancher rougit aussi tant
# qu'on ne l'a pas retiré d'ici. La liste ne peut que rétrécir, et l'on ne peut
# pas la laisser grossir sans le vouloir.
#
# Chacun est un réglage que l'utilisateur voit, coche, enregistre — et qui ne
# commande rien. Tant qu'il est là, l'écran promet une protection ou un
# comportement qui n'existe pas. Ils sont aussi inscrits à `docs/parite.md`.
PAS_ENCORE_BRANCHES: dict[str, str] = {
    "capture_mode": "📸 capture toujours l'écran entier : « retouche », "
                    "« plein_valide » et « fenetre » ne se déclenchent pas — "
                    "c'est une promesse de CONFIDENTIALITÉ qui n'est pas tenue",
    "images_ephemeres": "`core/volatil.py` sait le faire, personne ne l'appelle",
    # `fichiers_entrants` RAYÉ le 23 septembre 2026 : `fenetre._atterrir_livrables`
    # le lit — un Markdown produit par Copilot atterrit enfin.
    "confirm_actions": "double la porte ; à trancher plutôt qu'à câbler",
    "audio_cues": "les bips de transition ne sont pas portés",
    # `log_conversations` RAYÉ le 23 septembre 2026 : `fenetre._journal_conversation`
    # écrit `conversation.md` dans le dossier de la séance.
    "resume": "la reprise de conversation n'est pas portée",
    "expert_mode": "le mode simple/expert n'est pas porté — les réglages fins "
                   "sont repliés à la place",
    "retours_liens": "les liens des réponses ne sont pas encore relevés",
    "speaker_min_segment_ms": "le tronçonnage fin par locuteur n'est pas porté",
}

# Le lieu de la DÉCLARATION sort du balayage. Sans cela chaque clé se
# trouverait elle-même — `_c("diarize", …)` porte le nom en toutes lettres —
# et le critère serait vert quoi qu'il arrive : c'est-à-dire inutile.
_LIEU_DECLARATION = (RACINE / "core" / "config.py").resolve()
_code_du_corps = {}
for _f in (RACINE / "core").rglob("*.py"):
    if _f.resolve() == _LIEU_DECLARATION:
        continue
    # Le chemin ENTIER, jamais le seul nom de fichier : `core/` porte neuf
    # `__init__.py`, et une table indexée par nom n'en garde qu'un. Le premier
    # jet de ce critère perdait ainsi la lecture de `core.cran`, faite dans
    # `sas/__init__.py`, et accusait un réglage parfaitement branché.
    _code_du_corps[_f.relative_to(RACINE).as_posix()] = _chaines_du_code(_f)


def _nomme(chaine: str, cle: str) -> bool:
    """Cette chaîne littérale désigne-t-elle ce réglage ?"""
    # La clé toute seule — `_coche(cfg, "diarize", True)` — ou un MORCEAU de
    # chemin pointé : `cfg.lire("core.cran")`, et jusqu'aux chemins profonds
    # des tables, `core.presse.texte.ramassage`, dont c'est la racine qui est
    # déclarée. On découpe sur le point plutôt que de chercher le mot dedans :
    # `presse` ne doit pas se croire lu parce que `presse_ecrire` existe —
    # deux réglages voisins, deux métiers, et l'un couvrirait l'absence de
    # l'autre.
    return chaine == cle or cle in chaine.split(".")


def _lecteurs(cle: str) -> list[str]:
    """Les fichiers de `core/` dont une chaîne du CODE nomme cette clé."""
    return sorted(n for n, chaines in _code_du_corps.items()
                  if any(_nomme(s, cle) for s in chaines))


cas("le lieu de la DÉCLARATION est hors du balayage — sinon chaque clé se "
    "trouverait elle-même, et ce critère serait vert quoi qu'il arrive",
    "core/config.py" not in _code_du_corps)
cas("… et le balayage garde les neuf `__init__.py` distincts : indexés par "
    "leur seul nom ils s'écrasaient, et des lectures bien réelles "
    "disparaissaient", len(_code_du_corps) > 30,
    detail=f"{len(_code_du_corps)} fichiers balayés")

_orphelins = sorted(c["cle"] for c in cf.SCHEMA_CORPS
                    if c["cle"] not in LUES_AILLEURS and not _lecteurs(c["cle"]))
egal("les réglages que RIEN ne lit sont exactement ceux qu'on a nommés — un "
     "de plus, et l'écran offre en silence une case qui ne commande rien ; un "
     "de moins qu'on oublie de rayer, et la liste devient une excuse au lieu "
     "d'un cliquet",
     _orphelins, sorted(PAS_ENCORE_BRANCHES))
cas(f"… il en reste {len(_orphelins)} à brancher, et chacun porte la raison "
    f"de son sursis — un silence se lit comme un oubli, pas comme un choix",
    all(PAS_ENCORE_BRANCHES.get(c, "").strip() for c in _orphelins))
_fantomes = sorted(k for k in PAS_ENCORE_BRANCHES
                   if k not in {c["cle"] for c in cf.SCHEMA_CORPS})
egal("… et aucun de la liste n'a disparu du schéma : le sursis suivrait le "
     "nom, et couvrirait le prochain réglage qui le portera", _fantomes, [])

cas("… et le critère MORD : une clé que personne ne lit ne trouve aucun "
    "lecteur", _lecteurs("reglage_que_personne_n_ecrira_jamais") == [])
cas("… sans rougir à tort : `silence_ms` est bien lu par le micro",
    "core/voix/micro.py" in _lecteurs("silence_ms"))
cas("… et il voit les tables par leur RACINE : `core.presse.texte.ramassage` "
    "est bien une lecture de `presse`", _lecteurs("presse") != [],
    detail="aucune lecture trouvée")
cas("… sans qu'un réglage voisin lui serve de couverture : `presse_ecrire` "
    "n'est pas une lecture de `presse`",
    not _nomme("core.presse_ecrire", "presse"))

for _cle_du_jour, _ou in (("use_turn_detector", "core/voix/micro.py"),
                          ("use_speaker_gate", "core/voix/diarisation.py"),
                          ("diarize", "core/voix/diarisation.py"),
                          ("auto_detect_speakers",
                           "core/voix/diarisation.py")):
    cas(f"« {_cle_du_jour} » a retrouvé son lecteur ({_ou}) — c'est l'une des "
        f"quatre cases qu'on cochait sans que rien ne change",
        _ou in _lecteurs(_cle_du_jour),
        detail=f"lu par {_lecteurs(_cle_du_jour)}")

_exemptions_perimees = sorted(
    k for k in LUES_AILLEURS
    if k not in {c["cle"] for c in cf.SCHEMA_CORPS} or _lecteurs(k))
egal("aucune exemption n'est périmée — une clé rentrée dans le rang, ou "
     "disparue du schéma, doit sortir de la table : sinon l'exemption couvre "
     "en silence le prochain réglage qui portera ce nom",
     _exemptions_perimees, [])


# ===========================================================================
print("\n— Z ter. LES DÉFAUTS CONTRE L'ARCHIVE — on ne s'en écarte qu'avec "
      "une MESURE —")
# ===========================================================================
# La règle de reprise du projet (`docs/architecture_modulaire.md`) : l'archive
# fait foi. On s'en écarte avec une mesure, jamais avec une explication. Trois
# défauts avaient pourtant dérivé en silence, « pour stabiliser » :
# `speaker_window_ms` 1200 au lieu de 900, `speaker_inertia` 0,20 au lieu de
# 0,12, `speaker_inertia_tau_s` 3,0 au lieu de 1,5.
#
# Celui du milieu ne coûtait pas du confort, il coûtait une FONCTION : l'inertie
# entre dans le score d'attribution du locuteur, et à 0,20 elle dépassait à elle
# seule le seuil de création d'une voix (0,15). Le locuteur courant ne pouvait
# donc plus JAMAIS être délogé, et la porte de l'inconnu restait close par un
# réglage qui n'avait rien à y voir. Aucun banc ne l'a vu : les trois valeurs
# étaient cohérentes entre elles, elles n'étaient simplement pas celles qui
# avaient été éprouvées.
#
# On compare donc les DÉFAUTS EFFECTIFS — ceux de `defauts_corps()`, c'est-à-
# dire ce qu'une configuration neuve écrit vraiment sur le disque, tables
# comprises — au fichier de l'archive, qui est plat comme nos clés.

# LES ÉCARTS ASSUMÉS : la clé, et la mesure (ou la raison) qui autorise à
# s'écarter. Vide au départ, et il faut que ce soit coûteux de l'agrandir :
# c'est ici, et nulle part ailleurs, qu'un écart cesse d'être un accident.
#
# **Et l'on n'y met QUE des réglages.** `archive/voice_agent.config.json` est
# un fichier VIVANT, pas une table de défauts : il porte aussi l'index du micro
# de ce poste-là, le nom de son ReSpeaker et des chemins absolus vers `V:\`.
# Comparer nos défauts à ces valeurs-là n'apprend rien — sauf qu'on a changé de
# machine. Elles sont donc écartées en le disant, chacune par sa raison, plutôt
# que par un filtre malin qui devinerait « ça ressemble à un chemin ».
ECARTS_ASSUMES: dict[str, str] = {
    "input_device": "valeur de POSTE : l'index du micro de la machine "
                    "d'origine. Un défaut d'index forcé est « aucun ».",
    "input_device_name": "valeur de POSTE : le ReSpeaker de la machine "
                         "d'origine. Vide veut dire « celui du système ».",
    "output_device_name": "valeur de POSTE, et l'archive y porte `null`.",
    "piper_voice": "chemin ABSOLU vers V:\\ — aucun chemin de la "
                   "configuration n'est absolu (§ 11.2).",
    "voices_dir": "même raison : l'archive porte l'absolu, nous le relatif.",
    "whisper_path": "même raison.",
    # Les trois qui suivent sont des CHOIX de l'utilisateur, faits dans un
    # fichier vivant — pas des valeurs éprouvées. Les reprendre comme défauts
    # imposerait à tout le monde le réglage d'un poste.
    "capture_mode": "choix d'utilisateur. Notre défaut « retouche » est plus "
                    "protecteur que « plein_valide » : on recadre et l'on "
                    "noircit avant d'envoyer.",
    "presse_ecrire": "choix d'utilisateur. Il naît FERMÉ ici : écrire au "
                     "presse-papier écrase ce que quelqu'un y gardait.",
    "validations": "choix d'utilisateur — l'archive a les sept origines en "
                   "« vocal ». Le défaut vocal sans autorité désignée bascule "
                   "à l'écran en silence : c'est le piège qui a coûté des "
                   "semaines, on ne l'installe pas par défaut.",
    # MESURÉ le 2026-09-23 sur le variant multilingue du détecteur : il
    # publie un seuil PAR LANGUE (`languages.json` — fr 0,0078, en 0,011,
    # it 0,0037), calibré sur ses propres sorties. Le 0,01 de l'archive était
    # pris sur l'anglais d'origine et jamais remesuré. Zéro veut dire « celui
    # du modèle » (`Ecouteur.seuil_fin_de_tour`) ; à défaut, le repli reste
    # 0,01 — la valeur de l'archive, donc, quand le modèle n'en publie pas.
    "eou_threshold": "0 = le seuil que le modèle publie pour la langue ; "
                     "l'archive figeait celui de l'anglais.",
}

_archive = json.loads(FICHIER_VIVANT.read_text(encoding="utf-8"))
_defauts_effectifs = cf.defauts_corps()
_communes = sorted(set(_archive) & set(_defauts_effectifs))


def _meme_valeur(a, b) -> bool:
    """Les nombres à la tolérance près, le reste à l'identique."""
    # Un booléen EST un entier en Python : sans ce premier test, `True` et `1`
    # passeraient pour la même valeur, et une dérive de type — celle qui fait
    # écrire `1` là où l'écran attend une case — traverserait le contrôle.
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-9
    return a == b


def _court(v) -> str:
    """La valeur, coupée : une table entière rendrait la plainte illisible."""
    t = repr(v)
    return t if len(t) <= 60 else t[:57] + "…"


_ecarts = [f"{k} : schéma {_court(_defauts_effectifs[k])} ≠ archive "
           f"{_court(_archive[k])}"
           for k in _communes
           if k not in ECARTS_ASSUMES
           and not _meme_valeur(_defauts_effectifs[k], _archive[k])]

cas("le critère MORD : il compare vraiment une quarantaine de réglages, pas "
    "trois — une comparaison qui ne trouve rien à comparer est verte pour la "
    "mauvaise raison", len(_communes) > 30, detail=f"{len(_communes)} clés")

egal("aucun défaut ne s'écarte de l'archive sans être assumé — un écart muet "
     "ressemble exactement à un réglage éprouvé, et se paie en fonction "
     "perdue, pas en confort",
     _ecarts, [])

cas("les trois qui avaient dérivé sont revenus à la valeur éprouvée — "
    "l'inertie surtout : au-dessus du seuil de création d'une voix (0,15) "
    "elle interdit à elle seule tout changement de locuteur",
    all(_meme_valeur(_defauts_effectifs[_k], _archive[_k])
        for _k in ("speaker_window_ms", "speaker_inertia",
                   "speaker_inertia_tau_s")),
    detail=f"{[(_k, _defauts_effectifs[_k], _archive.get(_k)) for _k in ('speaker_window_ms', 'speaker_inertia', 'speaker_inertia_tau_s')]}")
cas("… et l'inertie reste SOUS le seuil de création d'une voix : c'est la "
    "condition qui rendait la dérive grave, et elle se vérifie sans l'archive",
    _defauts_effectifs["speaker_inertia"]
    < _defauts_effectifs["new_voice_max_similarity"])

cas("la comparaison tolère le flottant — 0,1 relu d'un JSON n'est pas une "
    "dérive", _meme_valeur(0.1, 0.1 + 1e-12))
cas("… mais voit une vraie dérive (0,12 contre 0,20)",
    not _meme_valeur(0.12, 0.20))
cas("… et ne confond pas une case cochée avec le nombre 1",
    not _meme_valeur(True, 1))

_ecarts_perimes = sorted(
    k for k in ECARTS_ASSUMES
    if k not in _communes or _meme_valeur(_defauts_effectifs[k], _archive[k]))
egal("aucun écart assumé n'est périmé — une valeur rentrée dans le rang doit "
     "sortir de la table, sinon elle y couvrira la dérive suivante sans que "
     "personne ne l'ait décidé",
     _ecarts_perimes, [])


# ===========================================================================
print("\n— Z quater. LES MODÈLES SE CHOISISSENT DANS UNE LISTE — et la liste "
      "NE PERD RIEN —")
# ===========================================================================
# Quatre réglages de modèle se tapaient à la main : le dossier Whisper, la voix
# Piper, l'extrait de référence XTTS, et — figée à quatre noms dont trois ne
# sont pas sur ce poste — la voix Kokoro. Un chemin saisi se lit très bien à
# l'écran et ne désigne rien : « models/whisper-fast-bas » démarre en cherchant
# un dossier absent, et hors ligne l'application ne démarre plus du tout.
# Les noms de ces dossiers suivent une logique ; `core/modeles.py` la relève,
# comme `core/peripheriques.py` relève les micros.
#
# LE PIÈGE EST À L'AUTRE BOUT, et il coûte le réglage de quelqu'un. Une liste
# déroulante en lecture seule ne montre que ce qu'elle contient : un modèle
# rangé hors de l'installation — `D:\modeles\whisper-large` — n'est dans aucun
# relevé, le champ s'afficherait vide, « Enregistrer » écrirait "", et le
# réglage disparaîtrait sans qu'une ligne le dise. C'est la faute que la
# migration documente déjà pour les chemins absolus (§ 11.2), refaite par
# l'autre bout. La valeur courante est donc toujours réinjectée dans sa liste.
from core import modeles as md                                # noqa: E402
from core import panneau as pn                                # noqa: E402

MODELES_RELEVES = ("whisper_path", "piper_voice", "xtts_reference",
                   "kokoro_voice")


class _SansMod:
    """Un registre vide : ce chapitre n'éprouve que les champs du CORPS."""
    entrees: dict = {}


# La RACINE réelle, pas le répertoire courant : c'est elle qui dit où sont
# `models/` et `mes_voix/`, et un banc lancé d'ailleurs ne relèverait rien.
_cfg_poste = cf.Config(racine=RACINE)

for _cle in MODELES_RELEVES:
    _champ_declare = cf.SCHEMA_PAR_CLE[_cle]
    cas(f"« {_cle} » se choisit dans une LISTE, il ne se tape plus — un chemin "
        f"saisi a l'air juste et ne désigne rien",
        _champ_declare["type"] == "choix"
        and _champ_declare.get("dynamique")
        and _champ_declare.get("attente"),
        detail=f"{_champ_declare['type']} / "
               f"{_champ_declare.get('dynamique')} / "
               f"{_champ_declare.get('attente')!r}")
    _releve = md.rafraichir(_cle, _cfg_poste)
    cas(f"… et le relevé RÉPOND pour « {_cle} », sur ce poste, sans liste vide "
        f"— une liste vide ramènerait la saisie libre par la porte de derrière",
        _releve is not None and len(_releve[0]) > 0,
        detail=f"{_releve}")

egal("le relevé ne répond QUE pour ce qui est à lui — rendre une liste vide "
     "pour un champ étranger ferait passer « ce n'est pas moi » pour « il n'y "
     "a rien sur ce poste »",
     md.rafraichir("input_device_name"), None)
egal("… et il ne connaît pas les clés inventées", md.rafraichir("pas_une_cle"),
     None)

cas("le relevé ne change JAMAIS un réglage : sa valeur par défaut est vide. "
    "Proposer d'office un `mes_voix/*.wav` à xtts_reference mettrait le "
    "clonage de voix en route sans que personne ne l'ait demandé",
    all((md.rafraichir(c, _cfg_poste) or ([], "x"))[1] == ""
        for c in MODELES_RELEVES))

cas("« vide » reste atteignable là où il VEUT DIRE quelque chose : sans la "
    "ligne blanche, une liste en lecture seule n'offrirait plus aucun moyen "
    "de revenir à « XTTS garde sa voix d'origine »",
    all("" in (md.rafraichir(c, _cfg_poste) or ([], ""))[0]
        for c in ("xtts_reference", "piper_voice")))

# -- ce que le montage de l'écran en fait, et le piège de la valeur perdue --
_p_poste = pn.construire(_SansMod(), _cfg_poste)
_champs_poste = {ch.cle: ch for ch in _p_poste.champs()}
for _cle in MODELES_RELEVES:
    cas(f"… « {_cle} » arrive à l'écran DÉJÀ rempli : on ne clique pas sur un "
        f"⟳ dont on ignore qu'il faut le cliquer",
        bool(_champs_poste[_cle].options),
        detail=f"{_champs_poste[_cle].options}")

# « AILLEURS » VEUT DIRE QUELQUE PART, et la distinction manquait.
#
# Ce banc éprouvait le cas avec `D:\modeles\whisper-large` — un chemin qui
# n'existe sur aucun poste. Il prouvait donc l'injection, pas le scénario : un
# modèle rangé ailleurs est un modèle qui EXISTE, simplement hors des dossiers
# relevés. Mesuré sur le premier paquet, l'autre moitié du cas fait du dégât :
# `models/whisper-fast-turbo` réglé, jamais posé, et la liste déroulante
# l'offrait comme les autres — alors que le moteur refuse au chargement.
_AILLEURS = str(Path(tempfile.gettempdir()) / "iva-modeles-hors-installation")
Path(_AILLEURS).mkdir(exist_ok=True)
_ailleurs = cf.Config({"core": {"whisper_path": _AILLEURS}}, racine=RACINE)
_p_ailleurs = pn.construire(_SansMod(), _ailleurs)
_whisper = next(ch for ch in _p_ailleurs.champs() if ch.cle == "whisper_path")
cas("UN MODÈLE RANGÉ AILLEURS MAIS BIEN POSÉ RESTE DANS SA LISTE — il n'est "
    "dans aucun relevé, et on peut pourtant le choisir : il est là",
    _AILLEURS in _whisper.options, detail=f"{_whisper.options}")

_ABSENT = "models/whisper-fast-turbo"           # réglé sur le poste, pas posé
_nulle_part = cf.Config({"core": {"whisper_path": _ABSENT}}, racine=RACINE / "x")
_p_absent = pn.construire(_SansMod(), _nulle_part)
_w_absent = next(ch for ch in _p_absent.champs() if ch.cle == "whisper_path")
cas("… mais celui qui n'est NULLE PART n'est pas offert : une liste montre ce "
    "qu'on peut CHOISIR, et proposer un dossier absent promet ce que le "
    "chargement refusera — « le modèle Whisper est absent de … »",
    _ABSENT not in _w_absent.options, detail=f"{_w_absent.options}")
cas("… et l'écran le DIT au lieu de le taire : sans le motif, un déroulé qui "
    "ne contient plus sa valeur se lit comme un relevé incomplet",
    pn.MARQUE_INTROUVABLE in _w_absent.aide, detail=_w_absent.aide[-120:])
cas("… la valeur reste AFFICHÉE dans le champ : la retirer du choix ne doit "
    "pas la retirer du réglage", _w_absent.valeur == _ABSENT,
    detail=f"{_w_absent.valeur!r}")
cas("… et le champ PORTE la marque, pour que l'écran la colle à la valeur : "
    "un déroulé fermé montre sinon un modèle qui n'existe pas, exactement "
    "comme s'il était en place", _w_absent.absent)

# UN DOSSIER QUI EXISTE N'EST PAS UN MODÈLE — et c'était le trou.
#
# La garde jugeait sur `exists()`. Or `modeles.transcription()` n'offre un
# dossier que s'il contient un `model.bin` : une copie interrompue, un dossier
# créé à la main, et l'on obtient un `models/whisper-fast-x` parfaitement
# existant que la liste refuse à juste titre — sans que rien n'explique l'écart.
#
# La règle qui remplace : sous l'installation, c'est le RELEVÉ qui fait foi (il
# a balayé la totalité) ; hors d'elle, on ne peut que constater l'existence.
_vide = Path(tempfile.mkdtemp()) / "poste"
(_vide / "models" / "whisper-fast-x").mkdir(parents=True)
_ch_vide = pn.Champ(cle="whisper_path", type="choix", libelle="",
                    valeur="models/whisper-fast-x",
                    chemin="core.whisper_path")
cas("un dossier qui EXISTE mais que le relevé refuse est signalé absent : "
    "sinon la ligne se lit comme un modèle en place",
    pn.dire_si_introuvable(_ch_vide, [], _vide))
_ch_ailleurs = pn.Champ(cle="whisper_path", type="choix", libelle="",
                        valeur=str(_vide / "models" / "whisper-fast-x"),
                        chemin="core.whisper_path")
cas("… mais un chemin HORS de l'installation n'est pas jugé par le relevé, qui "
    "ne balaie pas là-bas : son existence est tout ce qu'on peut vérifier",
    not pn.dire_si_introuvable(_ch_ailleurs, [], _vide))


def _comme_un_deroule_en_lecture_seule(panneau) -> dict:
    """Ce qu'un déroulé en LECTURE SEULE rend — **mesuré, plus supposé.**

    Ce banc modélisait la perte ainsi : « une valeur qui ne figure pas dans la
    liste ne peut plus être désignée, donc plus être réenregistrée », et
    blanchissait toute valeur hors options. Mesuré sur un vrai widget :

        values           = ('models/whisper-fast-base',)
        StringVar.get()  = 'models/whisper-fast-turbo'
        combo.get()      = 'models/whisper-fast-turbo'   ← hors liste, et rendu
        … conservé après un changement de `values`, ce que fait `postcommand`

    Un `Combobox` en lecture seule AFFICHE et REND ce que porte sa variable ; la
    liste ne contraint que ce qu'on peut PRENDRE. Le modèle pessimiste inventait
    donc une perte — et il interdisait la seule correction juste : n'offrir que
    ce qui est posé.

    Ce qui reste vrai, et que ce banc garde : ce qu'on n'offre pas ne peut plus
    être RECHOISI après en avoir changé. C'est un inconfort, pas une disparition
    silencieuse — et pour un dossier absent, c'est le bon inconfort.
    """
    return {ch.chemin: ch.valeur for ch in panneau.champs()}


_sortie, _ = pn.collecter(_p_ailleurs,
                          _comme_un_deroule_en_lecture_seule(_p_ailleurs))
egal("… et il ressort INTACT d'un « Enregistrer » : c'est là que la perte "
     "avait lieu, et elle ne laissait aucune trace",
     _sortie.get("core.whisper_path"), _AILLEURS)

_sortie_absent, _ = pn.collecter(
    _p_absent, _comme_un_deroule_en_lecture_seule(_p_absent))
egal("… Y COMPRIS le dossier absent, qu'on vient de retirer de la liste : on "
     "le retire du CHOIX, jamais du FICHIER — sinon ouvrir l'onglet pour "
     "corriger un chemin suffirait à l'effacer",
     _sortie_absent.get("core.whisper_path"), _ABSENT)

cas("un micro DÉBRANCHÉ est protégé par la même règle — son nom n'est plus "
    "énuméré, et c'est pourtant lui qu'il faut retrouver au rebranchement, "
    "sous peine de chercher le carnet de voix dans un fichier qui n'existe pas",
    "Un micro parti en réunion" in pn.injecter_valeur_courante(
        pn.Champ(cle="input_device_name", type="choix", libelle="",
                 valeur="Un micro parti en réunion"), ["Realtek", "USB"]))

egal("… mais un relevé qui n'a RIEN trouvé ne devient pas une liste d'un seul "
     "élément : le champ reste « en attente », donc saisissable — la seule "
     "porte de sortie de qui range ses modèles ailleurs",
     pn.injecter_valeur_courante(
         pn.Champ(cle="whisper_path", type="choix", libelle="",
                  valeur="D:\\modeles\\whisper-large"), []), [])
egal("… et une valeur VIDE n'est pas injectée : elle ne dit pas « ceci », elle "
     "dit « rien de réglé », et une ligne blanche de plus ne se lit pas",
     pn.injecter_valeur_courante(
         pn.Champ(cle="piper_voice", type="choix", libelle="", valeur=""),
         ["a", "b"]), ["a", "b"])
egal("… ni le LIBELLÉ D'ATTENTE, qui n'est pas une valeur : l'injecter le "
     "ferait chercher « (relevés dans models/) » sur le disque",
     pn.injecter_valeur_courante(
         pn.Champ(cle="whisper_path", type="choix", libelle="",
                  valeur="(relevés dans models/)",
                  attente="(relevés dans models/)"), ["a"]), ["a"])
egal("… et la valeur déjà relevée n'y figure pas deux fois : deux lignes "
     "identiques dans un déroulé ne se distinguent pas",
     pn.injecter_valeur_courante(
         pn.Champ(cle="whisper_path", type="choix", libelle="",
                  valeur="models/whisper-fast-base"),
         ["models/whisper-fast-base"]), ["models/whisper-fast-base"])

# -- ce que le changement de widget aurait pu emporter avec lui -------------
for _cle in ("whisper_path", "piper_voice", "xtts_reference"):
    cas(f"« {_cle} » CONTIENT toujours un chemin, même s'il se choisit "
        f"maintenant dans une liste — sans quoi la migration cesserait de "
        f"relativiser ses absolus, et l'installation déplacée ne démarrerait "
        f"plus sur un réglage qui se lit très bien",
        cf.porte_un_chemin(cf.SCHEMA_PAR_CLE[_cle]))
egal("… et le contrôle MORD : un champ qui ne porte pas de chemin n'en porte "
     "pas", cf.porte_un_chemin(cf.SCHEMA_PAR_CLE["diarize"]), False)
egal("… ni un champ absent du schéma", cf.porte_un_chemin(None), False)
egal("piper_voice absolu → relatif, comme avant le passage en liste",
     cf.migrer({"piper_voice": str(RACINE / "models" / "piper" / "v.onnx")},
               RACINE)[0]["core"]["piper_voice"], "models/piper/v.onnx")


# ===========================================================================
print("\n— Z quinquies. SANS AUCUN FICHIER, on DEMANDE — et l'on n'impose "
      "pas le feutre —")
# ===========================================================================
# LE DÉFAUT LIVRÉ EST CE QUI PROTÈGE CEUX QUI N'ONT RIEN RÉGLÉ, et c'est
# précisément eux qu'il faut protéger : il fallait déjà savoir que le réglage
# existait pour en bénéficier. `politique_generale` valait `autoriser` — tout
# sortait du poste tel quel, sans qu'une question soit posée, sur une
# application qui lit l'écran et le presse-papier.
#
# Ces critères portent sur une configuration VIERGE, sans fichier : c'est le
# seul état où l'on mesure vraiment un défaut. Avec un `config.json` sous la
# main, on ne mesure que ce que quelqu'un a réglé un jour.
import tempfile as _tf

_vierge = cf.Config(racine=Path(_tf.mkdtemp()))
egal("sans fichier, la politique générale POSE LA QUESTION et attend — "
     "`proposer` se validerait seul au bout de trois secondes, donc il ne "
     "demande pas ; `confidentialiser` rendrait le caviardage obligatoire, "
     "alors qu'on veut être consulté, pas censuré d'office",
     _vierge.lire("core.politique_generale"), cf.IMPOSER)
_ouverts = [d for d in ("voir_ecran", "lire_presse", "taper_touches",
                        "taper_texte", "ecrire_presse", "voir_fenetre")
            if _vierge.droit("mcp", "poste", d, ct.DEMANDER) != ct.DEMANDER]
egal("… et AUCUN droit du poste n'est ouvert d'avance", _ouverts, [])
egal("un droit qu'aucun manifeste ne déclare se demande aussi : l'inconnu "
     "n'ouvre pas de porte",
     _vierge.droit("mcp", "inconnu", "n_importe_quoi", ct.DEMANDER),
     ct.DEMANDER)
egal("une valeur ILLISIBLE retombe sur « demander » et jamais sur "
     "« autorise » — invariant 1 : un réglage abîmé ne doit pas élargir",
     ct.decision("n'importe quoi"), ct.DEMANDER)
egal("… ni une valeur absente", ct.decision(None), ct.DEMANDER)


# ===========================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
