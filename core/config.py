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
"""La configuration — un fichier, trois espaces de noms. § 11.

Trois idées, et elles se tiennent :

  1. **Le corps déclare ses réglages comme un module déclare les siens.**
     `SCHEMA_CORPS` a exactement la forme d'un `schema_config()`. Sans cela,
     `core.*` — l'espace où le défaut historique a eu lieu — serait le seul à
     garder une interface écrite à la main, donc le seul sans garde possible.
     L'invariant « déclaré ⇒ collecté ⇒ lu » devient structurel des deux côtés.

  2. **Un réglage déclare son RÉGIME**, et la table est exhaustive. Promettre à
     tort qu'un réglage s'applique en direct, c'est le laisser croire appliqué
     alors qu'il ne l'est pas.

  3. **Un changement de forme des clés se MIGRE et se DIT.** Le fichier vivant
     compte 81 clés à plat ; sans migration le chargeur n'en reconnaîtrait
     aucune, l'application repartirait aux défauts, et le premier
     enregistrement écraserait l'original.

Et une règle qui n'est pas négociable : **un module n'écrit que dans SA
configuration**, jamais dans `actif`, `droits` ou `politiques`. Ce grain-là est
la seule frontière du document où une ambiguïté se paierait en autorisations.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any, Optional

from core import contrats as ct
from core import racine as rc
from core.manifeste import REDEMARRAGE, RECONNEXION, VIF, REGIMES

logger = logging.getLogger("core.config")

# Les six modes de confidentialité, par genre — § 4.4
DESACTIVE, DEFAUT, CONFIDENTIALISER, IMPOSER, PROPOSER, AUTORISER = (
    "desactive", "defaut", "confidentialiser", "imposer", "proposer",
    "autoriser")
MODES_CONFIDENTIALITE = (DESACTIVE, DEFAUT, CONFIDENTIALISER, IMPOSER,
                         PROPOSER, AUTORISER)

# La politique de ramassage du veilleur — § 4.5, AUTRE AXE que le précédent.
#
# `desactive` s'appelle ici `jamais`. Le mot figurait dans les DEUX tables avec
# deux sens différents — « la source ne remonte rien » et « ce type n'est pas
# lu du tout ». L'invariant 8 interdit cela : on renomme plutôt que réutiliser.
JAMAIS, DERNIER, DEMANDER_RAMASSAGE, CUMUL = ("jamais", "dernier", "demander",
                                              "cumul")
RAMASSAGES = (JAMAIS, DERNIER, DEMANDER_RAMASSAGE, CUMUL)

# LA POLITIQUE GÉNÉRALE NOMME LE MODE DONT ON HÉRITE — § 4.4.
#
# Elle valait « defaut · confidentiel · absolue », et « défaut » y faisait un
# trou : la politique générale est la RACINE de l'héritage, tout hérite d'elle,
# et elle-même n'héritait de rien. On lisait « défaut » et l'on ne pouvait pas
# dire ce que cela produisait — c'était `autoriser`, ce que rien n'annonçait.
#
# Elle emploie donc désormais les MÊMES mots que les modes, parce que c'est
# littéralement la même chose : « proposer » en politique générale veut dire
# « proposer » pour tout ce qui hérite. Ce n'est pas l'homonymie que
# l'invariant 8 interdit — c'est l'inverse, deux noms pour une seule chose,
# ramenés à un.
#
# `absolue` reste à part : ce n'est pas un mode dont on hérite, c'est un mode
# qui passe DEVANT les réglages particuliers. D'où sa place, au bout.
ABSOLUE = "absolue"
POLITIQUES_GENERALES = (AUTORISER, PROPOSER, IMPOSER, CONFIDENTIALISER,
                        ABSOLUE)
DIT_POLITIQUE = {
    AUTORISER: "tout ce qui hérite passe tel quel",
    PROPOSER: "on te propose de masquer, tu peux passer outre",
    IMPOSER: "on te pose la question, et tu tranches",
    CONFIDENTIALISER: "l'outil de caviardage, obligatoire",
    ABSOLUE: "le caviardage pour TOUT, même ce qui est réglé autrement",
}
CRANS = ("off", "rgpd", "sante")

# La grille « qui valide, et comment » — § 9.2. **REPRISE, PAS RECOPIÉE.**
#
# Ces cinq noms vivaient ici EN DOUBLE, écrits à la main à côté de ceux de
# `core.porte.validation`. Les deux copies ont tenu tant que personne ne
# touchait à la grille — puis l'origine « coffre » est arrivée, elle n'a été
# ajoutée que d'un côté, et l'écran offrait à l'application un réglage que la
# porte ne lui reconnaissait pas. Une divergence silencieuse : les deux listes
# ont l'air justes, chacune de son côté.
#
# La porte FAIT FOI — c'est elle qui tranche en séance — et la configuration la
# cite. `core.porte` n'importe rien (son `__init__` n'est qu'une docstring),
# donc aucun cycle : c'est ce qui rend la citation possible plutôt que la
# recopie.
from core.porte import validation as _vd                       # noqa: E402
from core import entete as ent
from core import politique as pol
from core.porte.validation import (                            # noqa: E402
    AUTO, AUTO_VOCAL, DEMANDEURS, ECRAN, MODES as MODES_VALIDATION,
    ORIGINES, ORIGINES_PAR_DEMANDEUR, VOCAL)


# Les ONGLETS, repris de la version archivée. L'onglet de la voix et celui des
# modèles étaient deux onglets à part, et ils avaient raison de l'être : on
# règle son micro une fois, et l'on ne veut pas le chercher au milieu des
# politiques de confidentialité.
#
# La CLÉ reste `peripheriques` — elle est écrite dans quarante déclarations de
# champ et ne désigne rien à l'écran ; le TITRE, lui, dit « Vocal », parce que
# c'est de la voix qu'on vient y régler. « Périphériques » nomme désormais le
# GROUPE qui contient vraiment des périphériques : le micro et la sortie.
PRINCIPAL, PERIPHERIQUES, POSTE, AGENTIQUE, MODELE = (
    "principal", "peripheriques", "poste", "agentique", "modele")


def _c(cle, type_, libelle, defaut=None, regime=REDEMARRAGE, *,
       onglet=POSTE, groupe="", avance=False, **kw) -> dict:
    """Un champ déclaré.

    `groupe` et `avance` ne sont pas de la présentation : ce sont deux
    décisions de LISIBILITÉ que seul l'auteur du réglage peut prendre. Un
    onglet de quarante lignes à plat ne se lit pas, et l'on finit par n'y
    toucher à rien — ce qui revient à n'avoir aucun réglage.

    `avance=True` range le champ dans un sous-repliable « réglages fins »,
    replié par défaut. L'archive avait pour cela un onglet Barge-in entier ;
    l'idée est la même, la place est meilleure : à côté de ce qu'il affine.
    """
    return dict(cle=cle, type=type_, libelle=libelle, defaut=defaut,
                regime=regime, onglet=onglet, groupe=groupe, avance=avance,
                **kw)


def porte_un_chemin(champ: Optional[dict]) -> bool:
    """Ce réglage-là CONTIENT-il un chemin — quelle que soit sa saisie ?

    Le `type` disait deux choses à la fois : ce qu'on affiche et ce qu'on écrit.
    Tant que « Modèle de transcription » se tapait à la main, `dossier`
    répondait aux deux. Le jour où il est passé en liste déroulante — les
    dossiers `models/whisper-fast-*` suivent une logique, on les relève — son
    type est devenu `choix`, et la relativisation des chemins absolus a cessé
    de le voir : `V:\\VocalAgent\\models\\whisper-fast-base` serait resté tel
    quel dans le fichier, et l'installation déplacée n'aurait plus démarré, sur
    un réglage qui se lit parfaitement bien.

    Ce qu'un champ contient ne dépend pas de la façon dont on le choisit :
    `sur_disque=True` le dit à part, une fois, à la déclaration.
    """
    if not champ:
        return False
    return champ.get("type") in ("chemin", "dossier") or \
        bool(champ.get("sur_disque"))


# ============================================================================
# Ce que le CORPS déclare — même forme qu'un `schema_config()` de module
# ============================================================================
SCHEMA_CORPS: list[dict] = [
    # ------------------------------------------------------ PÉRIPHÉRIQUES --
    # `large` : le libellé au-dessus, le widget sur toute la largeur. Un nom
    # d'appareil Windows fait cent caractères — dans une case de vingt-quatre,
    # on choisit son micro sans jamais lire lequel.
    # `essayable` : un nom juste ne dit pas que l'appareil MARCHE. Une entrée
    # muette — prise mal enfoncée, volume Windows à zéro, pilote endormi — ne
    # se voyait qu'après avoir lancé une session et parlé trente secondes pour
    # rien, et l'on cherchait alors la panne dans Whisper ou dans le seuil.
    _c("input_device_name", "choix", "🎙 Micro (entrée)", "", RECONNEXION,
       onglet=PERIPHERIQUES, groupe="Périphériques", dynamique=True,
       options=[], attente="(relevés à l'ouverture)", large=True,
       essayable=True,
       aide="Le NOM plutôt que le numéro : les index changent d'un "
            "branchement à l'autre, le nom non. ▶ écoute deux secondes, "
            "mesure, et te rejoue ce qu'il a capté."),
    _c("output_device_name", "choix", "🔊 Sortie (haut-parleurs / casque)", "",
       RECONNEXION, onglet=PERIPHERIQUES, groupe="Périphériques",
       dynamique=True, options=[], attente="(relevés à l'ouverture)",
       large=True, essayable=True,
       aide="▶ y joue deux notes. L'essai porte sur l'appareil AFFICHÉ, pas "
            "sur celui du fichier : c'est au moment où l'on vient d'en "
            "changer qu'on veut savoir."),
    # UNE JAUGE, pas un champ de saisie. Un seuil en décibels ne se devine
    # pas : il se règle en parlant et en regardant la barre passer le repère.
    # Saisi à l'aveugle, il valait « -55 » chez tout le monde et « -55 » ne
    # veut rien dire tant qu'on n'a pas vu le bruit de sa propre pièce.
    _c("mic_gate_db", "jauge", "Sensibilité du micro — en dessous, le son est "
       "ignoré", -55.0, VIF, onglet=PERIPHERIQUES, groupe="Périphériques",
       mini=-80.0, maxi=-10.0,
       aide="Parle : la barre doit dépasser le repère. Monte le seuil si le "
            "bruit de fond le dépasse tout seul."),
    _c("input_device", "entier", "Micro — index forcé", None, REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Périphériques", avance=True,
       aide="Utile quand deux appareils portent le même nom : l'index "
            "tranche."),
    _c("output_device", "entier", "Sortie — index forcé", None, REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Périphériques", avance=True),
    _c("audio_cues", "booleen", "🔔 Bips de transition (requête envoyée / "
       "réponse terminée)", False, VIF,
       onglet=PERIPHERIQUES, groupe="Périphériques"),

    # UNE LISTE, PAS UN CHEMIN À TAPER. « models/whisper-fast-bas » se lit très
    # bien à l'écran et ne désigne rien : le modèle est introuvable, et hors
    # ligne l'application refuse de démarrer sans qu'on voie où est la faute.
    # Les noms de ces dossiers suivent une logique — `core/modeles.py` la
    # relève, et ne propose que ce dont le poids est réellement arrivé.
    _c("whisper_path", "choix", "Modèle de transcription",
       "models/whisper-fast-base", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       dynamique=True, options=[], sur_disque=True, large=True,
       attente="(relevés dans models/)",
       aide="Les dossiers posés sur le poste, cache HuggingFace compris. Un "
            "modèle rangé ailleurs reste dans la liste : elle montre ce qu'on "
            "peut choisir, elle ne remplace pas ce qui est réglé."),
    _c("language", "choix", "Langue parlée", "fr", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       options=["fr", "en", "es", "de", "it", "pt", "nl"],
       aide="Transcription ET synthèse. Les modèles la lisent au chargement, "
            "d'où le redémarrage."),
    _c("turn_detector_path", "dossier", "Modèle de fin de tour",
       "models/run-detector", REDEMARRAGE, onglet=PERIPHERIQUES,
       groupe="Reconnaissance de la parole", avance=True,
       aide="Il juge si ta phrase est finie sur le SENS. Absent, on se fie au "
            "silence — ce qui coupe la parole à qui réfléchit."),
    # `streaming_stt` A ÉTÉ RETIRÉ, et il faut dire pourquoi (§ 11.4).
    #
    # Dans l'archive, cette case voulait dire « décoder au fil de la parole,
    # phrase par phrase » : on découpe aux micro-pauses et l'on transcrit
    # pendant que l'utilisateur parle encore. Elle ne touchait PAS au faisceau,
    # qui avait son propre réglage à côté — deux réglages parce que deux
    # choses. Cette découpe n'existe pas encore ici ; elle est inscrite à
    # `docs/parite.md`.
    #
    # Mon portage lui avait donné le métier du voisin : cochée, elle rabattait
    # le faisceau à 1 et ÉCRASAIT en silence la « largeur de faisceau » réglée
    # juste au-dessus. On posait 5, on obtenait 1, et rien ne le disait. Une
    # fois cet écrasement retiré, la case ne faisait plus rien du tout — et un
    # réglage déclaré que personne ne lit est ce que ce projet passe ses
    # journées à traquer. On l'ôte plutôt que de le laisser promettre.
    _c("use_turn_detector", "booleen",
       "Attendre la fin de ma phrase (petit modèle)", True,
       VIF, onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       aide="Au lieu de couper au premier silence, un petit modèle relit ce "
            "qui vient d'être dit et juge si la phrase est FINIE. Il faut "
            "donc transcrire au milieu de la phrase pour le lui donner à "
            "lire. Décoché, on se fie au seul silence — ce qui coupe la "
            "parole à qui réfléchit."),
    # UN LIBELLÉ DE CASE S'ÉNONCE À L'AFFIRMATIVE. « Ne rien télécharger »
    # décoché faisait une double négation, et l'on cochait pour obtenir le
    # contraire de ce qu'on croyait.
    _c("offline_models", "booleen", "Travailler hors ligne", True, REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       aide="Emploie les seuls modèles déjà posés sur le poste. Quand il en "
            "manque un, il le dit et donne la commande pour l'installer."),
    # MESURÉ, et le résultat contredit l'intuition — la mienne comme celle de
    # l'infobulle de l'archive. Sur ce poste (base, CPU, int8, phrase de 11 s) :
    #
    #   audio propre (synthèse)         beam 1 : 1,73 s   beam 5 : 2,20 s
    #   −22 dB + bruit (champ lointain) beam 1 : 11,36 s  beam 5 : 1,93 s
    #
    # Six fois plus lent à beam 1 sur l'audio DIFFICILE, et c'est le seul qui
    # compte : un ReSpeaker à un mètre dans un service, ce n'est pas de la
    # parole propre. La cause est le repli en TEMPÉRATURE de faster-whisper —
    # quand une passe rend un score trop bas, il recommence, jusqu'à six fois,
    # et le décodage glouton rate ce contrôle bien plus souvent. Beam 5 passe
    # du premier coup.
    #
    # « 1 = le plus rapide » n'est donc vrai qu'en laboratoire. J'ai mesuré
    # d'abord sur de la parole de synthèse, c'est-à-dire sur le cas facile, et
    # j'ai contredit l'utilisateur deux fois avec ce chiffre-là.
    _c("stt_beam_size", "entier", "Largeur de recherche (beam)", 5, VIF,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       aide="5 sur un micro de salle : plus juste, ET plus rapide qu'un "
            "faisceau étroit, qui se fait piéger par le bruit et recommence. "
            "1 ne gagne que sur de l'audio propre, casque au bord des lèvres."),
    # DÉCOCHÉ PAR DÉFAUT, et c'est la leçon du réglage d'au-dessus : les
    # chiffres qui le justifient viennent d'une voix de synthèse. Whisper
    # encode toujours 30 s ; ici la fenêtre suit la durée du son, et un passage
    # sur small tombe de 1,66 s à 0,46 s à justesse égale (7 mots faux sur
    # 164 des deux côtés). Le détail et ses garde-fous sont en tête de
    # `core/voix/moteurs/transcription.py`.
    _c("stt_fenetre_ajustee", "booleen",
       "Décoder sur une fenêtre à la mesure du son", False, VIF,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole",
       avance=True,
       aide="Whisper calcule toujours sur 30 secondes, même pour une phrase "
            "de cinq. Coché, la fenêtre suit la durée du son : trois à "
            "quatre fois plus rapide. Un texte qui se répète ou un score "
            "trop bas renvoie au décodage habituel. À éprouver sur ta voix "
            "avant de le garder."),

    # LE TOUR FINIT QUAND LE MODÈLE A FINI, PAS QUAND LA VOIX A FINI —
    # `docs/briefing_tour_decouple.md` § 3.1. Aujourd'hui une phrase dite
    # pendant qu'un tour vole attend la fin de la LECTURE de la réponse
    # précédente : sur une réponse d'une minute, c'est une minute de silence
    # après qu'on a parlé.
    #
    # DÉCOCHÉE, ET CE N'EST PAS DE LA PRUDENCE DE PRINCIPE. Découpler change
    # l'ordre des choses pour tout le reste : une bouche survit à son tour, deux
    # lectures peuvent se suivre, et le ⏹ coupe quelque chose qui n'appartient
    # plus à aucun tour. Cela se mesure en séance avant de se livrer coché.
    _c("tour_decouple", "booleen",
       "Rendre la main dès que le modèle a fini, sans attendre la voix", False,
       VIF, onglet=PERIPHERIQUES, groupe="Synthèse de la parole", avance=True,
       aide="Décoché, une phrase dite pendant que l'assistant répond attend "
            "que TOUTE la réponse ait été lue avant de partir — sur une longue "
            "réponse, cela fait un long silence. Coché, elle part dès que le "
            "modèle a fini d'écrire, pendant que la voix lit encore : la "
            "lecture va jusqu'au bout, elle ne retient plus personne. ⏹ coupe "
            "toujours tout. Pris en compte au tour suivant."),

    _c("tts_engine", "choix", "Synthèse", "kokoro", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       options=["kokoro", "piper", "xtts"]),
    # LA LISTE FIGÉE NOMMAIT QUATRE VOIX, dont trois ne sont pas sur ce poste :
    # les choisir déclenchait un téléchargement au premier mot, c'est-à-dire au
    # pire moment, et hors ligne un échec sec. On relève celles qui sont
    # réellement en cache — le moteur fait le même relevé, avec le même code.
    _c("kokoro_voice", "choix", "Voix Kokoro", "ff_siwis", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       dynamique=True, options=[], attente="(relevées dans le cache)",
       aide="Les voix déjà téléchargées, et elles seules : proposer les autres "
            "ferait choisir un réglage qui va chercher un fichier sur le "
            "réseau à la première phrase."),
    _c("kokoro_lang", "choix", "Langue Kokoro", "f", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole", options=["f", "a", "b"],
       avance=True),
    _c("xtts_reference", "choix", "Voix de référence (XTTS)", "",
       REDEMARRAGE, onglet=PERIPHERIQUES, groupe="Synthèse de la parole", avance=True,
       dynamique=True, options=[], sur_disque=True, large=True,
       attente="(relevées dans mes_voix/)",
       aide="Un extrait de la voix à cloner, pris parmi les enregistrements "
            "des empreintes. La ligne VIDE en tête de liste est un choix : "
            "XTTS garde alors sa voix d'origine."),
    _c("piper_voice", "choix", "Voix Piper", "", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       dynamique=True, options=[], sur_disque=True, large=True,
       attente="(relevées dans models/piper/)",
       aide="Un fichier .onnx par voix. Vide, Piper ne peut pas parler — il le "
            "dit, avec la commande pour en télécharger une."),
    _c("tts_silent", "booleen", "Répondre à l'écran seulement", False, VIF,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       aide="Pour une réunion ou une prise de notes silencieuse : il écrit, "
            "il se tait."),

    _c("use_speaker_gate", "booleen", "Reconnaître les voix", True,
       REDEMARRAGE, onglet=PERIPHERIQUES, groupe="Qui parle"),
    _c("diarize", "booleen", "Distinguer qui parle", True, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle"),
    # COCHÉ PAR DÉFAUT, et ce n'est pas un pari : c'est la MÊME attribution,
    # appelée une fois, seulement plus tôt. Les mêmes voix sont acceptées, les
    # mêmes refusées. Ce qui change, c'est qu'une voix sans droit de parole
    # n'est plus transcrite — ni donc écrite au journal. La case existe pour
    # pouvoir comparer, pas parce qu'on doute.
    _c("voix_avant_texte", "booleen",
       "Reconnaître la voix avant de transcrire", True, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Coché, on cherche d'abord QUI parle, et l'on ne transcrit que "
            "les voix qui ont la parole : les mots d'un passant ne sont ni "
            "décodés ni écrits au journal. Décoché, tout est transcrit, et "
            "le tri se fait après — l'ordre d'avant."),
    _c("auto_detect_speakers", "booleen", "Accueillir une voix nouvelle",
       False, VIF, onglet=PERIPHERIQUES, groupe="Qui parle"),
    _c("voices_dir", "dossier", "Empreintes vocales", "mes_voix",
       REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Qui parle",
       aide="Où l'on garde QUI PARLE. Un carnet « signatures-<micro>.npz » "
            "par microphone — les empreintes enrôlées, les rôles, ce que "
            "chaque voix a le droit de demander — plus les extraits .wav dont "
            "XTTS clone une voix, que « Voix de référence » relève ici même. "
            "Un carnet PAR APPAREIL, parce qu'une empreinte prise sur un "
            "autre micro ne se compare pas à celles-ci : le nom du fichier "
            "est celui du micro. Déplacer ce dossier sans emporter les .npz, "
            "c'est repartir sans connaître personne — les empreintes sont "
            "restées sous l'ancien chemin, intactes et introuvables."),
    _c("embedding_model", "choix", "Modèle d'empreinte vocale",
       "pyannote/wespeaker-voxceleb-resnet34-LM", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       options=["pyannote/wespeaker-voxceleb-resnet34-LM",
                "pyannote/embedding"],
       aide="Il est ESTAMPILLÉ dans le carnet : changer de modèle rend les "
            "empreintes déjà enrôlées incomparables."),
    # LES DEUX SEUILS NE FONT PAS LE MÊME MÉTIER, et les confondre coûte cher.
    # Celui-ci ne REFUSE rien : on attribue toujours à la voix la plus proche,
    # et en dessous on le signale seulement. C'est l'autre, bien plus bas, qui
    # décide qu'on a affaire à quelqu'un d'inédit.
    _c("user_similarity_min", "decimal", "Similarité mini à une voix connue",
       0.45, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="En dessous, on rattache quand même à la voix la plus proche, en "
            "signalant qu'elle est atypique. Une même personne varie beaucoup "
            "— intonation, distance au micro, fatigue."),
    # CE QU'UNE VOIX DÉLIVRE contre sa propre référence, quand on ne l'a pas
    # mesuré. Elle SE MESURE à l'enrôlement — sous-fenêtres de l'audio, décile
    # bas, un scalaire au carnet — et ce repli ne sert qu'aux voix enrôlées
    # avant qu'on sache le faire.
    #
    # Il est déterminant : c'est l'échelle sur laquelle se place la barre de
    # l'inconnu. On la calculait à mi-chemin de 1, comme si une voix
    # authentique tendait vers 1 — alors qu'à travers une vraie chaîne de
    # capture elle vit plutôt entre 0,5 et 0,75. La barre devenait
    # inatteignable, et le système muet.
    _c("generosite_defaut", "decimal",
       "Score attendu d'une voix contre elle-même, faute de mesure", 0.65,
       VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Ne sert qu'aux voix enrôlées avant que ce chiffre soit mesuré. "
            "Ré-enrôler une voix le mesure pour de bon, et coûte quelques "
            "secondes."),
    _c("new_voice_max_similarity", "decimal",
       "En dessous = NOUVELLE voix (sinon on raccroche au plus proche)",
       0.15, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="LE seuil qui refuse. Le monter fait passer pour des inconnus des "
            "gens qui sont au carnet — et un inconnu n'a aucun droit tant "
            "qu'il n'est pas enrôlé."),
    _c("new_voice_votes", "entier",
       "Fenêtres avant de supposer un INCONNU", 3, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Déclarer une voix inédite prive quelqu'un de la parole : il faut "
            "plusieurs fenêtres d'affilée sans rien de proche."),
    # LES CHIFFRES DE L'ARCHIVE, tels quels. J'avais mis 1200 / 0,20 / 3,0
    # « pour stabiliser » — sans mesure. L'inertie à 0,20 dépassait à elle
    # seule le seuil de création d'une voix (0,15) : le locuteur courant ne
    # pouvait plus JAMAIS être délogé, et la porte de l'inconnu était close
    # par un réglage qui n'avait rien à y voir. On ne s'écarte de l'archive
    # qu'avec une mesure, jamais avec une explication.
    _c("speaker_window_ms", "entier", "Fenêtre d'analyse du locuteur (ms)",
       900, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    _c("speaker_inertia", "decimal", "Prime au locuteur courant", 0.12, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Elle entre dans le score. La monter au-dessus du seuil de "
            "création d'une voix empêche tout changement de locuteur."),
    _c("speaker_inertia_tau_s", "decimal",
       "…qui s'efface après (s de silence)", 1.5, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    _c("speaker_switch_votes", "entier",
       "Fenêtres concordantes pour changer", 2, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    _c("speaker_switch_margin", "decimal",
       "Écart franc = bascule immédiate", 0.1, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    # LA MARGE N'EST PAS ABSOLUE : elle dépend de la PAIRE qu'on départage.
    # Entre deux voix déjà proches l'une de l'autre — même registre, même
    # famille — cinq centièmes d'écart ne sont pas un verdict, c'est du bruit.
    # Leur appliquer la marge des voix que tout sépare, c'était donner au bruit
    # la valeur d'une mesure là précisément où la confusion coûte le plus cher.
    _c("speaker_pair_contrast", "decimal",
       "La marge se durcit × quand deux voix se ressemblent", 2.0, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="0 = la même marge pour toutes les paires. Au-dessus, il faut un "
            "écart d'autant plus franc que les deux voix comparées sont "
            "elles-mêmes proches."),
    _c("segment_min_confidence", "decimal",
       "Part du temps de parole qu'il faut pour nommer une phrase disputée",
       0.6, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Ne sert QUE si la segmentation a trouvé plusieurs voix dans la "
            "phrase. Une seule voix, et le contraste la désigne — renoncer "
            "jetterait la parole de quelqu'un au motif que la reconnaissance "
            "a hésité."),
    _c("overlap_smoothing_s", "decimal",
       "Tranche minimale d'un tour de parole (s)", 0.15, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Le modèle hésite d'une trame ou deux aux frontières. Prendre ces "
            "hésitations pour des tours de parole hacherait la phrase."),
    _c("speaker_min_segment_ms", "entier", "Segment minimal (ms)", 700, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    _c("speaker_carryover", "decimal", "Prime au locuteur du tour précédent",
       0.1, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),

    # L'ancien onglet « Barge-in » en entier, devenu un repliable à côté de ce
    # qu'il affine. Tout y est avancé : ces valeurs se mesurent, elles ne se
    # devinent pas.
    _c("vad_threshold", "decimal", "Seuil VAD [0-1]", 0.5, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Monte-le si le bruit de fond déclenche l'écoute."),
    _c("silence_ms", "entier", "Silence de fin de phrase (ms)", 1500, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    _c("min_speech_ms", "entier", "Parole minimale (ms)", 400, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    _c("min_speech_hard_ms", "entier", "Plancher de bruit (ms)", 150, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    # ZÉRO = LE SEUIL DU MODÈLE. Il valait 0,01 en dur — un chiffre pris sur
    # l'anglais et jamais remesuré — alors que le variant multilingue publie
    # un seuil par langue, calibré sur ses propres sorties (`languages.json`).
    # Une valeur strictement positive reste le choix de l'utilisateur.
    _c("eou_threshold", "decimal", "Fin de tour : seuil p(fini)", 0.0, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="En dessous de cette probabilité, la phrase est tenue pour "
            "inachevée et l'on attend encore. 0 = le seuil que le modèle "
            "publie pour ta langue (languages.json du détecteur) ; à défaut "
            "0,01. Une valeur positive remplace celui du modèle."),
    # L'INDICE DES TOKENS FAIBLES — le deuxième des trois, entre les « … » de
    # Whisper et le détecteur. Il était prévu (`docs/flux_des_chunks.md`,
    # « seuil à mesurer ») et n'avait jamais été posé. C'est une CHUTE et non
    # un niveau : ce que les derniers jetons perdent par rapport au reste de
    # la phrase — un niveau retiendrait tout ce qui se dit dans le bruit.
    _c("chute_fin_de_phrase", "decimal",
       "Fin de phrase : chute de probabilité qui fait attendre", 0.5, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Quand tu t'arrêtes au milieu d'un groupe de mots, Whisper écrit "
            "la fin sans y croire : la probabilité de ses derniers mots "
            "tombe. Au-delà de cette chute, on attend la suite au lieu "
            "d'envoyer. Plus bas = on attend plus souvent. 0 éteint "
            "l'indice. Il ne joue qu'avec la fenêtre de décodage ajustée."),
    _c("eou_patience_ms", "entier", "Patience si phrase incomplète (ms)", 2500,
       VIF, onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    # LA PATIENCE SE RENOUVELLE, et c'est un défaut corrigé. Elle n'était
    # accordée qu'UNE fois : passé la première prolongation, on refermait sur
    # le seul silence, sans jamais redemander si la phrase était finie. Or
    # quelqu'un qui cherche ses mots s'arrête plusieurs fois — et la moitié de
    # sa phrase partait alors au modèle, le reste formant un second tour.
    _c("eou_max_prolongations", "entier",
       "Prolongations accordées à une phrase qui hésite", 3, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="La borne existe parce qu'un sens peut se tromper indéfiniment : "
            "une télévision ou notre propre écho ne finissent jamais leur "
            "phrase. Trois — on hésite deux ou trois fois, pas dix."),
    # LA BORNE DURE D'UN SEGMENT. Les deux réglages au-dessus comptent du
    # SILENCE : ils ne peuvent rien contre une phrase qui ne s'arrête jamais.
    # Mesuré en séance : Whisper a reçu 92 secondes d'un coup, retranscrites en
    # entier à chaque prolongation, le traitement a décroché de trente secondes
    # et la capture a jeté 875 trames.
    # TRENTE SECONDES, ET CE N'EST PAS UN CHIFFRE ROND CHOISI AU HASARD :
    # c'est la fenêtre native de Whisper. Au-delà, il découpe lui-même — la
    # borne cesse donc de protéger quoi que ce soit et ne fait plus que couper
    # la parole.
    #
    # Elle valait quinze secondes, et c'était trop peu. « Personne ne parle
    # quinze secondes sans une pause » : si, et régulièrement — mesuré en
    # séance, une demande s'est fermée d'office au milieu, la moitié est partie
    # au modèle et le reste a formé un second tour.
    #
    # L'incident qui avait motivé la borne portait sur QUATRE-VINGT-DOUZE
    # secondes d'un coup. Trente reste trois fois en deçà, et l'emballement se
    # traite désormais ailleurs et mieux : le filtre d'écho, la détection de
    # superposition, et le décompte qui ne compte que la PAROLE.
    _c("segment_max_ms", "entier", "Durée maximale d'un SEGMENT capté (ms)",
       30000, VIF, onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Au-delà, on ferme d'office et la parole part à la transcription. "
            "C'est la fenêtre native de Whisper : plus loin, il découpe de "
            "toute façon. Ne borne QU'UN SEGMENT — la durée totale de ce que "
            "tu dis avant l'envoi se règle juste en dessous."),
    # ------------------------------------------------------------------
    # UN SEGMENT N'EST PAS UN TOUR, et les confondre coupait la parole.
    # ------------------------------------------------------------------
    # `segment_max_ms` servait aux DEUX : la longueur d'un morceau capté, et le
    # plafond du rassembleur qui les accumule. Deux durées dont les bonnes
    # valeurs diffèrent d'un ordre de grandeur — un segment vaut la fenêtre de
    # Whisper, une quinzaine de secondes ; un tour de parole où l'on formule
    # une demande complète en vaut couramment le quintuple.
    #
    # Réglé à 15 s pour la bonne raison (le segment), le plafond du tour valait
    # 15 s aussi : au-delà, le rassembleur livrait CE QU'IL AVAIT — pendant que
    # la personne parlait encore. Elle voyait l'assistant répondre au milieu de
    # sa phrase, et la suite de son propos revenait ensuite comme un second
    # tour, sans rapport.
    #
    # Le plafond garde sa raison d'être — une télévision, un écho, une VAD
    # coincée ne doivent pas retenir un message indéfiniment — mais il se règle
    # pour un HUMAIN qui explique, pas pour un morceau d'audio.
    _c("tour_max_ms", "entier", "Au bout de combien de temps s'inquiéter (ms)",
       120000, VIF, onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Tant que tu parles, on n'envoie RIEN — aucune durée ne coupe la "
            "parole, et c'est le silence qui déclenche l'envoi. Cette borne-ci "
            "ne livre donc pas : passé ce délai sans la moindre pause, elle "
            "signale simplement qu'il se passe peut-être autre chose qu'une "
            "longue explication — une télévision, un écho, une détection de "
            "parole restée coincée. Rien n'est perdu : le tour partira à la "
            "première vraie pause."),
    # LA CAPTURE FERME SUR UN SILENCE, et un silence au milieu d'une phrase
    # ressemble exactement à un silence de fin. La différence n'est pas dans le
    # signal : elle est dans ce qui vient APRÈS. Plutôt que de rallonger la
    # borne de silence — ce qui retarde la réponse pour tout le monde — on
    # retient le tour de parole et l'on regarde si son auteur le reprend.
    # Mesuré en séance : deux moitiés de la même demande sont parties en deux
    # tours, et le modèle a répondu deux fois.
    _c("rassemblement_ms", "entier",
       "Silence à tenir avant d'envoyer au modèle (ms)", 3000, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Deux tours de parole séparés par moins que ça sont envoyés en UN "
            "seul message. Le décompte ne court pas tant que quelqu'un parle : "
            "une phrase reprise après une hésitation attend sa vraie fin. "
            "0 = chaque tour part seul, comme avant."),
    # CINQ CENTS MILLISECONDES, ET C'EST MESURÉ — pas la seconde devinée au § 3.
    #
    # Relevé sur les 44 s d'`enregistrement_16k.wav`, avec le VRAI Silero et la
    # porte micro du poste : 50 pauses internes, et une distribution qui se
    # coupe en deux. Quarante pauses tiennent sous 288 ms — ce sont les
    # respirations et les liaisons entre les mots, celles qu'il ne faut
    # SURTOUT pas prendre pour une fin de phrase. Les dix autres commencent à
    # 544 ms : les vraies hésitations.
    #
    #   seuil 300 à 500 ms → 10 pauses tirent     ← le plateau
    #   seuil 600 à 800 ms →  6 à 7 pauses
    #   seuil 1000 ms      →  4 pauses seulement
    #
    # Entre 300 et 500 ms le rendement est le même : on attrape les dix. On
    # prend donc 500, le haut du plateau — 212 ms de marge au-dessus de la plus
    # longue pause intra-mot mesurée, et la réponse commence à s'écrire deux
    # fois plus tôt qu'à une seconde. Descendre à 300 ne gagnerait pas un
    # morceau de plus et mangerait la marge.
    #
    # Réserve honnête : un seul enregistrement, une seule voix, un seul débit.
    # Le creux 288/544 peut être propre à cet extrait — c'est le réglage à
    # reprendre en premier si des morceaux partent coupés au milieu d'un mot.
    _c("speculation_ms", "entier",
       "Pause qui fait repérer une fin de phrase possible (ms)", 500, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Au bout de cette pause, et une seule fois par pause, la capture "
            "note ce qui a été dit depuis la précédente — SANS fermer la "
            "phrase, qui vit exactement comme sans ce réglage. Si « Envoyer au "
            "modèle dès la première pause » est cochée, c'est aussi le moment "
            "où ce morceau PART au modèle ; sinon il est seulement compté au "
            "journal. 0 = on ne note rien. Trop court, on coupe entre deux "
            "mots : mesuré sur ce poste, les respirations tiennent sous 300 ms "
            "et les vraies hésitations commencent vers 550. Reste plus court "
            "que le silence de fin de phrase, sinon l'annonce arrive après la "
            "fermeture."),
    # ------------------------------------------------------------------
    # L'ENVOI ANTICIPÉ — § 4.6 et § 9.3 de `briefing_envoi_speculatif.md`
    # ------------------------------------------------------------------
    # LA CASE EST DÉCOCHÉE PENDANT TOUT LE CHANTIER, et ce n'est pas la
    # décision 4 du briefing (« cochée d'origine ») : celle-là ne vaudra qu'une
    # fois les bancs verts ET la séance « après » mesurée. Une case cochée
    # pendant qu'on la construit fait de chaque séance une séance d'essai.
    #
    # ELLE EN ENTRAÎNE UNE AUTRE, et c'est assez rare pour être dit à l'écran :
    # sans le tour découplé, une suite envoyée pendant qu'une lecture dure
    # attendrait la fin de cette lecture — c'est-à-dire tout ce qu'on vient de
    # gagner, rendu. Voir `ENTRAINE`.
    _c("envoi_speculatif", "booleen",
       "Envoyer au modèle dès la première pause, sans attendre la fin", False,
       VIF, onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Au lieu d'attendre d'être sûr que tu as fini, on envoie ce que tu "
            "viens de dire dès la pause de « Pause qui fait repérer une fin de "
            "phrase possible », et la voix parle dès qu'une phrase est prête. "
            "Si tu reprends la parole, la réponse en cours est interrompue "
            "— personne ne l'avait entendue — et la suite part comme un "
            "message de plus, étiqueté. COCHÉE, ELLE ACTIVE D'OFFICE LE TOUR "
            "DÉCOUPLÉ (« Rendre la main dès que le modèle a fini ») : sans "
            "lui, une suite attendrait la fin de la lecture en cours, et il "
            "n'y aurait plus rien à gagner. Décochée, tout se passe comme "
            "aujourd'hui. Grisée si le cerveau actif ne sait pas interrompre "
            "une réponse."),
    # LE SECOND SEUIL, et c'est lui la nouveauté du § 9.3. Le premier
    # (`speculation_ms`) dit quand le morceau PART ; celui-ci dit quand la
    # réponse cesse d'être retenue.
    #
    # Pourquoi deux et non un : entre les deux, la réponse s'écrit sans que
    # personne ne l'entende et sans qu'aucun outil ne parte. C'est exactement
    # la fenêtre dans laquelle une reprise de parole ne coûte rien — ni un mot
    # prononcé à retirer, ni un geste à défaire. La rendre nulle reviendrait à
    # parler sur la première pause ; l'allonger, à ne plus rien gagner.
    #
    # MILLE CINQ CENTS, ET C'EST MESURÉ (§ 10.7). La plus longue pause INTERNE
    # relevée sur `enregistrement_16k.wav` fait 2080 ms : le seuil de 2000 du
    # § 9.3 passait donc 80 ms SOUS une pause réelle, et la voix s'y serait
    # engagée avant la fin de la phrase. Mais la pause suivante, dans l'ordre
    # décroissant, est à 1440 ms — d'où 1500 : le même risque qu'à 2000, une
    # pause sur cinquante, pour une demi-seconde de gagnée. En dessous de 1440
    # le risque quadruple d'un coup (4 pauses sur 10 dépassent à 1200 ms).
    _c("engagement_ms", "entier",
       "Silence après lequel la réponse part vraiment (ms)", 1500, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Compté en silence depuis ton dernier mot, comme le premier seuil. "
            "En dessous, la réponse s'écrit mais reste MUETTE et ses outils "
            "attendent : si tu reprends, elle est jetée sans que rien n'ait "
            "été dit ni fait. Au-delà, elle est engagée — la voix parle dès "
            "qu'une phrase est prête, et les outils partent. Plus court, on "
            "parle plus tôt mais on jette plus souvent ; plus long, l'inverse. "
            "Reste au-dessus du premier seuil : en dessous, la réponse serait "
            "engagée avant même d'être partie."),
    _c("rassemblement_inacheve_ms", "entier",
       "Silence à tenir si la phrase s'arrêtait au milieu (ms)", 8000, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Quand la dernière phrase transcrite s'arrête au milieu — Whisper "
            "la marque de points de suspension, ou le détecteur de fin de tour "
            "la juge inachevée — on n'envoie pas au bout du délai ordinaire : "
            "on espère la suite. Ce délai-ci borne cet espoir. Il ne coupe "
            "personne, puisqu'à ce moment-là plus personne ne parle ; il dit "
            "seulement combien de temps attendre une reprise avant d'envoyer "
            "ce qu'on a."),
    # LA SYNTHÈSE SE FAIT PENDANT LA LECTURE DU MORCEAU PRÉCÉDENT, et le
    # silence n'apparaît pas parce qu'un morceau est court : il apparaît quand
    # la LECTURE de l'un est plus brève que la SYNTHÈSE de l'autre. « Compris :»
    # se lit en une seconde ; la longue phrase qui suit en demande trois à
    # préparer. Découper sans rééquilibrer ne fait que déplacer le blanc.
    _c("tts_equilibre", "decimal",
       "Un morceau doit peser × du suivant, sinon il l'absorbe", 0.34, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Rien d'absolu : quatre-vingts caractères suffisent devant cent et "
            "manquent devant mille. Plus haut = des morceaux plus gros, donc "
            "moins de blancs mais un premier mot plus tardif. 0 = une phrase "
            "par morceau, sans fusion."),
    _c("bargein_pause_ms", "entier", "Pause réflexe (ms)", 700, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="La pause se lève toute seule ; la coupure ferme, non."),
    _c("bargein_min_speech_ms", "entier", "Coupure ferme (ms)", 3000, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    _c("bargein_silent_min_ms", "entier", "Coupure en silence (ms)", 1200, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    _c("bargein_pause_cooldown_ms", "entier",
       "Délai avant une nouvelle pause réflexe (ms)", 1500, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Le temps d'attente après une fausse alerte. Il rompt la boucle "
            "pause / reprise / pause quand le micro réentend la phrase "
            "rejouée."),
    # LE MÉCANISME DE L'ARCHIVE, et il manquait. Elle l'écrivait ainsi :
    # « Après avoir coupé le TTS, on marque souvent une pause (le temps de
    # formuler) AVANT de poursuivre. Tant que la parole n'a pas (re)pris, on
    # tolère ce silence d'amorçage plus long ; ensuite on repasse à
    # silence_ms. »
    _c("bargein_tail_patience_ms", "entier",
       "Silence toléré juste après une coupure (ms)", 2500, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="On coupe la synthèse d'un « attends — », puis on prend deux "
            "secondes pour formuler. Sans cette tolérance, le segment se "
            "referme sur ces deux mots : la moitié de la demande part au "
            "modèle et le reste forme un second tour."),
    _c("bargein_max_false_pauses", "entier",
       "Fausses alertes tolérées par tour", 2, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Au-delà, la pause réflexe est coupée pour le reste du tour. La "
            "coupure ferme, elle, reste active."),

    # ========================================================================
    # L'ÉCHELLE D'INTERRUPTION — § 6.2 de `docs/briefing_tour_decouple.md`
    # ========================================================================
    #
    # DÉCOCHÉE, ET CE N'EST PAS DE LA PRUDENCE DE PRINCIPE. Le barge-in
    # d'aujourd'hui est un interrupteur : 1,2 s de parole lèvent une coupure
    # FERME du tour entier, outils compris. L'échelle le remplace par quatre
    # gestes — baisser, taire, reprendre, sauter — et change donc ce que
    # produit le geste le plus courant de toute l'application. Cela se mesure
    # en séance avant de se livrer coché.
    _c("interruption_graduee", "booleen",
       "Interrompre par paliers plutôt que d'un coup", False, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Décoché, parler par-dessus la voix la coupe net, et le tour "
            "entier avec — un « ah d'accord » coûte la réponse. Coché, la "
            "voix BAISSE d'abord, se tait pour t'entendre, puis reprend la "
            "phrase qu'elle venait de dire si tu n'as rien ajouté. Elle ne "
            "saute que si tu insistes, et ce que tu as dit part alors au "
            "modèle avec la phrase où il s'est arrêté. Pris en compte à la "
            "lecture suivante."),
    _c("interruption_ecoute_ms", "entier",
       "Parole au-delà de laquelle la voix se tait (ms)", 400, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="En dessous, la voix a seulement baissé et remonte sans rien "
            "répéter. Au-dessus, elle se tait — et c'est là qu'on entend "
            "vraiment, puisqu'il n'y a plus de collision."),
    _c("interruption_cumul_ms", "entier",
       "Parole cumulée qui fait sauter la lecture (ms)", 900, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="La durée d'un « ah d'accord ». On additionne tout ce qui a été "
            "dit par-dessus cette lecture-ci ; au-delà, ce qui restait à lire "
            "est jeté et part au modèle. Le cumul s'oublie pendant que la "
            "voix lit sans être coupée."),
    _c("interruption_coupures_max", "entier",
       "Coupures d'une même lecture avant qu'elle saute", 3, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Le second critère, en plus du cumul : le premier atteint "
            "décide, et le journal dit lequel. Seules comptent les coupures "
            "qui ont fait TAIRE la voix. Avec les seuils par défaut, ce "
            "plafond ne tranche que pour des coupures de 0,42 à 0,45 s — "
            "au-delà, le cumul arrive toujours le premier. Mets 2 pour qu'il "
            "serve davantage."),
    _c("interruption_oubli_s", "decimal",
       "Lecture tranquille après laquelle on oublie (s)", 10.0, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Sans cet oubli, trois « mm » espacés sur une réponse d'une "
            "minute finiraient par la jeter : le cumul mesurerait la durée de "
            "la réponse autant que ton insistance."),
    _c("interruption_baisse", "decimal",
       "Niveau de la voix pendant une collision", 0.3, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="0 = muette, 1 = inchangée. Assez bas pour s'entendre parler "
            "par-dessus, assez haut pour qu'elle reste suivie si l'on se "
            "ravise."),
    # LES TROIS LISTES — § 6.4 point 1. « Stop », « non », « attends » sont
    # brefs et veulent dire l'inverse d'un « mm-hmm » : la durée seule les
    # ferait reprendre la lecture. La durée décide tout de suite ; ces listes
    # confirment ensuite, une fois le segment transcrit.
    #
    # ELLES NE JOUENT QUE SUR UN SEGMENT QUI NE CONTIENT RIEN D'AUTRE.
    # « Non » seul arrête ; « non, ce n'est pas ce que je voulais » est une
    # demande, et la jeter perdrait exactement ce qu'on tenait à dire.
    _c("interruption_mots_arret", "texte", "Mots qui font JETER la lecture",
       "stop, chut, silence, tais-toi, taisez-vous, arrête, arrêtez, "
       "ça suffit, non", VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True, large=True,
       aide="Séparés par des virgules. Ce qui restait à lire est jeté et RIEN "
            "ne part au modèle : l'utilisateur a demandé le silence, pas une "
            "réponse. Vider la case désarme la règle."),
    _c("interruption_mots_attente", "texte", "Mots qui font ATTENDRE",
       "attends, attendez, une seconde, deux secondes, un instant, "
       "une minute, patiente", VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True, large=True,
       aide="La voix reste tue au lieu de reprendre. Ce qui a été dit est "
            "gardé — « attends » n'est pas une demande à laquelle répondre."),
    _c("interruption_mots_ecoute", "texte", "Mots d'écoute",
       "oui, ouais, ok, mm, mmh, hmm, hum, mhm, d'accord, ah d'accord, "
       "ah oui, je vois, très bien, voilà, exact", VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True, large=True,
       aide="Ceux-là suivent la règle de la durée : la voix baisse, se tait "
            "s'ils durent, puis reprend la phrase qu'elle venait de dire."),

    _c("echo_guard_s", "decimal", "Traîne d'écho après la parole (s)", 1.5,
       VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="La fenêtre où l'on soupçonne l'écho : pendant que l'assistant "
            "parle, et ce délai après. Passé ce délai, ce qu'on entend vient "
            "de quelqu'un — douter plus longtemps rendrait sourd."),
    # 0,40 — LE CHIFFRE DE L'ARCHIVE, et je m'en étais écarté sans mesure.
    #
    # Elle écrivait, en toutes lettres : « similarité cosinus à la voix du TTS
    # EN-DESSOUS de laquelle on considère que c'est l'utilisateur (donc
    # interruption) » — `bargein_similarity_max = 0.40`. J'avais posé 0,65,
    # sans rien pour l'étayer.
    #
    # L'écart n'est pas cosmétique. Ce qu'on compare, c'est notre propre voix
    # captée À TRAVERS UNE PIÈCE — haut-parleur, réverbération, chaîne de
    # capture — contre une référence. Elle marque couramment entre 0,4 et 0,6.
    # À 0,65, elle tombait donc du mauvais côté : l'assistant se prenait pour
    # quelqu'un d'autre, se mettait en pause, puis se coupait — et la parole
    # qui l'avait coupé était ensuite jetée comme étant son propre écho. Deux
    # verdicts opposés sur le même son, à quelques lignes d'écart dans le
    # journal.
    _c("echo_veto_similarity", "decimal",
       "Ressemblance au-dessus de laquelle c'est un écho", 0.40, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Au-dessus, ce qu'on entend est notre propre voix et ne coupe "
            "rien. Le monter fait prendre l'assistant pour un inconnu — il se "
            "coupe alors lui-même ; le baisser trop fait prendre un vrai "
            "interlocuteur pour de l'écho, et il n'arrive plus à couper."),
    # LES MÊMES COEFFICIENTS NE VALENT PAS DANS LES DEUX SITUATIONS, et c'est
    # tout l'objet des trois réglages qui suivent. Pendant que la synthèse
    # parle, le micro entend un MÉLANGE : une empreinte prise là-dessus ne
    # ressemble à personne. Juger ce signal avec le seuil qu'on applique à un
    # signal propre revient à traiter une mesure incertaine comme une mesure.
    _c("echo_durcissement", "decimal",
       "Exigence × pendant que la synthèse parle", 1.3, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="1,0 = même seuil qu'au silence. Au-dessus, il faut ressembler "
            "davantage à quelqu'un de connu pour obtenir le droit de le "
            "couper — sous ce seuil on DOUTE, on ne refuse pas : la pause "
            "réflexe nettoie le mélange et la fenêtre suivante tranche."),
    _c("echo_text_overlap", "decimal",
       "Part des mots entendus qui suffit à reconnaître notre écho", 0.7, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Le filet qui ne dépend d'aucune empreinte : on SAIT ce qu'on "
            "vient de dire. Constaté en séance — l'application a transcrit sa "
            "propre réponse, l'a attribuée à l'utilisateur et l'a renvoyée au "
            "modèle, qui a répondu à sa propre phrase."),
    _c("overlap_min", "decimal",
       "Part de trames à deux voix qui vaut superposition", 0.3, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Quand la synthèse parle, deux voix veulent dire qu'on la coupe : "
            "l'une des deux est forcément la sienne. Un morceau superposé ne "
            "s'attribue JAMAIS — on ne peut pas le détricoter, donc on le "
            "jette."),
    # COMMENT LA SYNTHÈSE SORT — et c'est le réglage qui commande tout le
    # régime du barge-in, parce qu'il décide si le micro peut nous entendre.
    #
    #   • HAUT-PARLEUR — la synthèse revient au micro. Quelqu'un qui parle
    #     par-dessus produit une SUPERPOSITION, et c'est elle qui met en pause ;
    #   • CASQUE — elle n'y revient jamais. Aucune superposition ne se produira
    #     jamais, et l'attendre rendrait le barge-in impossible : la pause
    #     s'appuie alors directement sur la reconnaissance d'une voix DU
    #     CARNET portant le droit d'interrompre.
    #
    # « Auto » le constate — on entend notre propre voix pendant qu'on lit,
    # donc on est couplé. Mais la reconnaissance de notre propre voix peut se
    # tromper, et une détection fausse ferait taire le barge-in ou le rendrait
    # nerveux sans qu'on comprenne pourquoi. Les deux autres positions sont là
    # pour trancher à la main, et c'est pour cela qu'elles se VOIENT : dans une
    # liste fermée, on ne lit que ce qui est retenu, et l'on ignore qu'il y
    # avait de quoi corriger.
    # LA SURVEILLANCE DU BARGE-IN SUR SON PROPRE FIL (2026-11-19). Elle
    # partageait le fil du découpage, donc celui du décodage : gelée deux à
    # onze secondes à chaque phrase fermée. La case existe pour pouvoir
    # revenir à un seul fil si une séance réelle se comporte mal — le chemin
    # d'avant est intact derrière elle.
    _c("veille_separee", "booleen",
       "Surveiller le barge-in sur son propre fil", True, REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Périphériques", avance=True,
       aide="Coché, la surveillance du barge-in ne dépend plus du décodage : "
            "on peut couper la synthèse pendant qu'une phrase précédente se "
            "transcrit. Décoché, un seul fil fait tout, comme avant — et la "
            "surveillance est gelée le temps de chaque décodage. Pris en "
            "compte à l'ouverture de la session."),
    _c("sortie_audio", "radio", "Écoute de la synthèse", "auto", VIF,
       onglet=PERIPHERIQUES, groupe="Périphériques",
       options=["auto", "haut-parleur", "casque"],
       aide="La seule question posée : LE MICRO ENTEND-IL L'ASSISTANT ? "
            "Haut-parleur = oui, donc une personne qui parle par-dessus "
            "produit une superposition de voix, et c'est elle qui met la "
            "synthèse en pause. Casque = non, aucune superposition ne se "
            "produira jamais : la pause s'appuie alors sur la reconnaissance "
            "d'une voix du carnet autorisée à interrompre. Auto = à vérifier, "
            "et l'application le vérifie en écoutant si elle se reconnaît "
            "elle-même pendant qu'elle lit."),
    _c("echo_accumul_max_s", "decimal",
       "Fenêtre maximale quand on doute de qui parle (s)", 3.0, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Tant qu'on ne sait pas trancher, la fenêtre s'allonge au lieu "
            "d'être jetée : une demi-seconde suffit à faire une empreinte, "
            "pas à la rendre stable — une voix change de timbre sur un mot. "
            "Bornée, car une fenêtre trop large finit par mêler deux "
            "locuteurs, donc par rendre le doute qu'elle devait lever."),
    _c("echo_part_lecture", "decimal",
       "Part d'une lecture reconnue comme la nôtre pour conclure au "
       "haut-parleur", 0.5, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Ce qui distingue notre écho de quelqu'un qui coupe n'est pas la "
            "ressemblance mais la DURÉE : l'écho occupe la lecture du premier "
            "au dernier mot, une interruption n'en occupe qu'un fragment. "
            "Sans cette part, un utilisateur au casque dont la voix ressemble "
            "à la synthèse ferait conclure « haut-parleur » — et le barge-in "
            "attendrait alors une superposition qui ne viendrait jamais."),
    _c("overlap_hold_ms", "entier",
       "Parole à tenir avant d'interrompre la synthèse (ms)",
       1200, VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="Ce qu'il faut PROUVER change avec la sortie ; cette durée, non. "
            "Au haut-parleur, la preuve est une superposition de voix, et "
            "elle met en PAUSE — la pause retire notre voix du mélange, et la "
            "fenêtre suivante dit enfin qui parle. Au casque, la preuve est "
            "une voix du carnet autorisée à interrompre, et la coupure est "
            "alors DIRECTE : il n'y a aucun mélange à défaire, donc rien que "
            "la pause aurait établi. Une mesure isolée ne suffit jamais — "
            "elle se trompe parfois d'une fenêtre, et couper est "
            "irréversible."),
    _c("overlap_model", "choix", "Modèle de voix superposées",
       "pyannote/segmentation-3.0", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       options=["pyannote/segmentation-3.0"],
       aide="Il ne dit pas QUI parle, seulement COMBIEN. Absent, tout marche "
            "comme avant : on retombe sur la seule empreinte."),
    # 0,14 comme l'archive. J'avais 0,10, sans mesure — et c'est la marge qui
    # décide qu'un duel entre la voix de l'assistant et la vôtre est un DOUTE
    # plutôt qu'une interruption. La rétrécir rend le barge-in nerveux.
    _c("bargein_contrast_margin", "decimal", "Duel : marge de doute |Δ|", 0.14,
       VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),

    # --------------------------------------------------------------- POSTE --
    # ON DEMANDE, ET L'ON N'IMPOSE PAS LE FEUTRE. Le défaut livré était
    # `autoriser` — tout sortait du poste tel quel, sans qu'une seule question
    # soit posée. Ce n'est pas le bon défaut pour une application qui lit
    # l'écran et le presse-papier : il fallait déjà savoir que le réglage
    # existait pour en être protégé.
    #
    # `imposer` plutôt que `proposer` : `proposer` se valide TOUT SEUL au bout
    # de trois secondes, donc il ne demande pas vraiment. Et plutôt que
    # `confidentialiser`, qui rendrait le caviardage obligatoire : la question
    # garde ses trois branches, et « Embarquer » envoie tel quel. On veut être
    # consulté, pas censuré d'office.
    _c("politique_generale", "choix", "Politique générale", IMPOSER, VIF,
       onglet=POSTE, groupe="Confidentialité",
       options=list(POLITIQUES_GENERALES),
       aide="Ce dont HÉRITE tout ce qui est resté sur « défaut ». "
            "Autoriser : passe tel quel, aucune question. "
            "Proposer : offre le feutre, et sans réponse ça PASSE au bout de "
            "trois secondes. "
            "Imposer : pose la question et attend longtemps, mais sans "
            "réponse ça REFUSE. "
            "Confidentialiser : le feutre est obligatoire. "
            "« Absolue » est à part : elle passe devant les réglages "
            "particuliers, y compris ceux réglés à la main."),
    _c("cran", "choix", "Cran", "off", VIF,
       onglet=POSTE, groupe="Confidentialité", options=list(CRANS),
       aide="Un PLANCHER : il relève ce qui est en dessous, et laisse tel "
            "quel ce qui est déjà plus strict."),
    _c("images_ephemeres", "booleen", "Images de session volatiles", True, VIF,
       onglet=POSTE, groupe="Confidentialité",
       aide="Captures et versions caviardées vivent dans "
            "%TEMP%/vocalagent-<pid>, purgé à l'arrêt. `workspace/` reste "
            "réservé à ce que tu gardes."),
    # Une MÉMOIRE, pas un réglage. Les décisions du feutre — mode, longueur
    # conservée, toutes les occurrences, casse, chaîne unique ou différente —
    # se prennent DANS la fenêtre de caviardage, parce que le bon choix dépend
    # de ce qu'on a sous les yeux : un nom propre qui revient dix fois dans un
    # compte rendu ne se traite pas comme un identifiant isolé dans un
    # tableau. Les figer ici obligerait à sortir de la fenêtre, à les changer,
    # à revenir — c'est-à-dire à ne jamais les changer. On ne garde que le
    # dernier choix, qui devient le défaut du suivant.
    _c("caviardage_texte", "memoire", "Feutre : dernier réglage utilisé", None,
       VIF, onglet=POSTE, groupe="Confidentialité", avance=True,
       aide="Se règle dans la fenêtre de caviardage, au moment où tu masques."),

    _c("presse", "liste", "Presse-papier : ramassage et confidentialité",
       None, VIF, onglet=POSTE, groupe="Sources",
       aide="Deux axes par type : QUAND on lit, et ce qu'il advient de ce "
            "qu'on a lu."),
    # DE L'INTERRUPTEUR AU RÉGLAGE ARBITRABLE.
    #
    # C'était un booléen : ouvert ou fermé. Or entre les deux il manquait tout
    # ce qui rend un poste tenable — « demande-moi », et surtout « fais-le mais
    # dis-le-moi ». Un interrupteur binaire sur une capacité qu'on emploie
    # souvent finit toujours du même côté : on le laisse ouvert, parce que le
    # fermer coûte trop cher à l'usage.
    #
    # Il emploie le vocabulaire des DROITS (`ct.DECISIONS`), pas un vocabulaire
    # à lui. Ce fichier répète ailleurs que deux listes pour une même chose
    # finissent par diverger ; c'en aurait été une, à côté de celle que la
    # porte applique déjà à `mcp.poste.droits.ecrire_presse`.
    #
    # **IL PRIME TOUJOURS (Règle 3), et il prime maintenant DANS LES DEUX
    # SENS** : il ne peut que RESSERRER ce que le droit du module accorde,
    # jamais l'élargir. Réglé sur « autorise », il ne rouvre pas un droit
    # interdit — il cesse simplement d'ajouter une barrière.
    _c("presse_ecrire", "choix", "Écriture au presse-papier",
       ct.INTERDIT, VIF, onglet=POSTE, groupe="Sources",
       options=list(ct.DECISIONS),
       aide="Prime sur le droit « ecrire_presse » de MCP/poste (Règle 3) : il "
            "resserre, il n'élargit jamais. "
            + " · ".join(f"{v} — {d}" for v, d in ct.DIT_DECISION.items())),
    # Les quatre valeurs sont des mots de code, et le libellé ne les expliquait
    # pas : « retouche » ne dit pas qu'on ouvre un éditeur avant d'envoyer, ni
    # « plein » qu'on envoie l'écran entier sans un regard. L'aide les nomme
    # une à une — un réglage dont on ne comprend pas les options se règle une
    # fois au hasard, et l'on n'y revient plus.
    _c("capture_mode", "choix", "Ce que 📸 envoie", "retouche", VIF,
       onglet=POSTE, groupe="Sources",
       options=["plein", "plein_valide", "retouche", "fenetre"],
       aide="plein — l'écran entier part tel quel · plein_valide — l'écran "
            "entier, après ton accord · retouche — l'éditeur s'ouvre : tu "
            "recadres et tu noircis avant l'envoi · fenetre — la seule fenêtre "
            "désignée, pas tout l'écran."),

    # LE COFFRE EST AU CORPS, et ses réglages avec lui. Ils ont commencé au
    # manifeste de `MCP/poste`, et c'était l'erreur de couche en miniature :
    # le corps a besoin du coffre POUR LUI — le mot de passe de la session
    # Microsoft qu'un connecteur réclame à chaque démarrage —, et il ne va pas
    # lire la configuration d'un mod pour le trouver. Décocher `MCP/poste`
    # aurait alors fait perdre à l'application l'accès à ses propres secrets.
    #
    # Le mod, lui, ne connaît plus ni le chemin ni le maître : il demande le
    # coffre au corps, exactement comme il demande une capture d'écran.
    # ------------------------------------------------------------------
    # CE QUE LE CORPS DIT AU MODÈLE, EN PLUS DE CE QUE LE CONNECTEUR DIT
    # ------------------------------------------------------------------
    # Le porteur existait déjà — `Tour.consigne_systeme`, que les TROIS
    # connecteurs savent placer — et rien ne le remplissait : ni réglage, ni
    # appelant. Un point d'extension complet, inutilisé, et qui se lisait comme
    # vivant. Relevé, puis fermé par les deux gestes qu'il fallait : ce champ,
    # et son passage à l'orchestrateur.
    #
    # **ELLE S'AJOUTE, ELLE NE REMPLACE PAS.** Chaque connecteur garde sa propre
    # consigne — « réponds brièvement, sans markdown, ta réponse sera
    # PRONONCÉE » — et celle-ci vient en tête du message. Vide, tout se passe
    # exactement comme avant : c'est le défaut, et il ne change rien.
    #
    # `RECONNEXION` parce que l'orchestrateur naît au ▶ Démarrer et garde la
    # valeur qu'il a reçue : la changer en séance ne toucherait pas le tour en
    # cours, et prétendre `VIF` serait promettre un effet qui n'arrive pas.
    _c("consigne_systeme", "texte", "Consigne permanente au modèle", "",
       RECONNEXION, onglet=MODELE, groupe="Ce que le corps dit au modèle",
       large=True,
       aide="Ajoutée en tête de CHAQUE tour, quel que soit le cerveau. Elle "
            "s'ajoute à la consigne du connecteur, elle ne la remplace pas. "
            "Utile pour ce qui ne dépend pas du modèle : « tu travailles sur un "
            "poste hospitalier, ne répète jamais un nom de patient à voix "
            "haute ». Vide, rien n'est ajouté."),

    # ------------------------------------------------------------------
    # LE JOURNAL DE SESSION — ce qui est parti, et ce qu'on ne voit pas
    # ------------------------------------------------------------------
    # LES MÉTADONNÉES SONT ACTIVÉES, LE CONTENU NE L'EST PAS, et ce sont deux
    # réglages parce que ce sont deux risques.
    #
    # « Une image de 240 Ko venue d'une capture, à 14:32 » n'identifie personne
    # et suffit à reconstituer une séance. Le contenu, lui, EST la donnée : sur
    # ce poste, l'activer met des noms de patients au repos sur le disque. On ne
    # prend pas cette décision à la place de celui qui tient le poste, et on ne
    # la lui prend pas non plus par un défaut commode.
    _c("journal_session", "booleen",
       "📓 Journaliser ce qui part au modèle (métadonnées)", True, RECONNEXION,
       onglet=POSTE, groupe="Journal de session",
       aide="Un fichier par séance, ajouté ligne à ligne et jamais réécrit, "
            "sous workspace/journal. Il note les tours, les appels d'outils et "
            "les refus — GENRE, taille, provenance et empreinte, jamais le "
            "contenu ni le nom des fichiers. Il écrit aussi, en tête, ce qu'il "
            "NE voit pas : le SDK de Claude ajoute au contexte sans passer par "
            "le corps, et Copilot lit une page entière."),
    _c("journal_contenu", "booleen",
       "… y compris le CONTENU envoyé", False, RECONNEXION,
       onglet=POSTE, groupe="Journal de session", avance=True,
       aide="⚠ Écrit sur le disque le texte des messages, le nom des fichiers "
            "et les valeurs des arguments d'outils. C'est la donnée elle-même : "
            "sur un poste qui voit des dossiers patients, cela crée un fichier "
            "qu'il faut protéger comme eux. Sans ce réglage, l'empreinte permet "
            "quand même de PROUVER après coup qu'un document donné est bien "
            "celui qui est parti."),

    _c("coffre_fichier", "chemin", "Le coffre (fichier .kdbx)",
       "coffre.kdbx", VIF, onglet=POSTE, groupe="Coffre",
       aide="Un fichier au format KeePass : il s'ouvre aussi dans KeePassXC. "
            "Tu n'es prisonnier ni de cette application ni de son auteur — et "
            "le jour où elle disparaît, tes mots de passe sont toujours là. "
            "Vide, aucun coffre n'est employé."),
    _c("coffre_cle", "chemin", "Fichier clé du coffre (facultatif)", "", VIF,
       onglet=POSTE, groupe="Coffre",
       aide="Le second facteur de KeePass : avec lui, connaître le mot de "
            "passe maître ne suffit plus. Range-le AILLEURS que le coffre — "
            "sur la même clé USB, les deux se perdent ensemble."),
    # « DEMANDER » RESTE LE DÉFAUT. Le mode « session » ouvre le coffre à
    # quiconque exécute du code dans la session Windows ; un poste qui n'a
    # pas choisi ne doit pas s'ouvrir tout seul. Voir `core/coffre.py`.
    _c("coffre_ouverture", "choix", "Ouverture du coffre", "demander", VIF,
       onglet=POSTE, groupe="Coffre", options=["demander", "session"],
       aide="« demander » : le mot de passe maître est saisi une fois par "
            "session, jamais écrit. « session » : il est scellé par Windows "
            "(DPAPI) dans un fichier à côté du coffre, et le coffre s'ouvre "
            "sans question — mais quiconque exécute du code dans TA session "
            "Windows l'ouvre aussi, et le scellé ne suit ni un autre poste ni "
            "une réinstallation : note le maître quand il t'est montré. Sur "
            "un poste partagé, reste à « demander »."),
    _c("coffre_delai_presse", "decimal",
       "Durée du scellé du presse-papier (s)", 45.0, VIF,
       onglet=POSTE, groupe="Coffre",
       aide="Après qu'un mot de passe a été copié, l'application REFUSE toute "
            "lecture du presse-papier pendant ce temps : l'outil du modèle, le "
            "ramassage automatique et le bouton 📋. Ton Ctrl+V, lui, marche "
            "normalement — Windows te sert sans nous demander notre avis."),

    # LA POLITIQUE D'ENGENDREMENT. Elle est au CORPS et pas au mod, pour une
    # raison qui n'a rien de formel : un mod qui choisirait la longueur
    # pourrait engendrer un mot de passe de quatre signes, et rien à l'écran ne
    # le dirait avant qu'il soit trop tard. Le coffre porte la politique, le
    # mod la reçoit avec lui.
    # LA SOUS-SECTION DU COFFRE. Elle se déclare comme `presse` et
    # `validations` : un champ de type « liste », qui n'a pas de valeur propre
    # et ouvre son éditeur. Le rendu générique ne la collecte donc pas — voir
    # `Champ.structure` — et « Enregistrer » ne peut pas l'écraser par sa
    # représentation textuelle.
    _c("coffre", "liste", "Le coffre : comptes enregistrés", None, VIF,
       onglet=POSTE, groupe="Coffre",
       # LA TABLE DIT QUEL FICHIER ELLE ÉDITE. Tant qu'il n'existe pas,
       # son bouton propose de le CRÉER au lieu de promettre un réglage :
       # rapporté en séance, « si le fichier n'existe pas, je n'ai aucun
       # moyen de cliquer un bouton pour le créer ». Le geste existait,
       # derrière un bouton qui ne le disait pas.
       fichier="coffre_fichier",
       aide="Voir les comptes rangés et en ajouter. Les mots de passe ne s'y "
            "affichent jamais : pour les lire, ouvre le même fichier dans "
            "KeePassXC. Le coffre s'ouvre au premier usage et te demande alors "
            "son mot de passe maître, une seule fois par session."),
    _c("coffre_longueur", "entier", "Longueur des mots de passe engendrés",
       24, VIF, onglet=POSTE, groupe="Coffre",
       aide="Quand l'application engendre un mot de passe, elle ne le montre "
            "à personne — ni à toi, ni au modèle : elle le range et saura le "
            "taper. La longueur est donc gratuite, prends-la large."),
    _c("coffre_lettres", "booleen", "… avec des lettres", True, VIF,
       onglet=POSTE, groupe="Coffre", avance=True),
    _c("coffre_chiffres", "booleen", "… avec des chiffres", True, VIF,
       onglet=POSTE, groupe="Coffre", avance=True),
    _c("coffre_symboles", "booleen", "… avec des symboles", True, VIF,
       onglet=POSTE, groupe="Coffre", avance=True,
       aide="Les symboles usuels — * / - ? ! @ # … — ceux qui se tapent sans "
            "clavier exotique et que les formulaires acceptent en général. "
            "Décoche-le pour les services qui les refusent."),

    # LE RÉGIME DE SÉANCE. Il se règle ici ET dans la barre d'état, parce
    # qu'on en change EN COURS de travail — on verrouille avant de partager son
    # écran, on relâche quand on se retrouve seul. Un réglage qu'il faut aller
    # chercher dans un onglet au moment où quelqu'un entre dans la pièce est un
    # réglage qu'on n'emploie pas.
    #
    # « Prudent » par défaut, et ce n'est pas une timidité : un poste qui
    # s'ouvre en régime autonome est un poste dont personne n'a choisi le
    # régime.
    # DATER LES ENVOIS. Un modèle de langage n'a pas d'horloge, et rien dans
    # ce qu'on lui envoie ne dit quand on le lui envoie : il souhaite donc la
    # bonne soirée à neuf heures du matin. Ce n'est pas un travers du modèle,
    # c'est une information qu'on ne lui a pas donnée.
    #
    # DEUX CHAMPS ET NON UN. Une case pour l'allumer, un gabarit pour dire
    # quoi. Un champ unique — vide = éteint — obligerait à taper une ligne de
    # gabarit pour obtenir le comportement que tout le monde veut, et personne
    # n'active un réglage qu'il faut d'abord rédiger.
    _c("dater_envois", "booleen", "Dater chaque envoi", False, VIF,
       onglet=POSTE, groupe="Validation",
       aide="Colle une courte ligne de contexte devant CHAQUE tour envoyé au "
            "modèle : le jour, la date, l'heure, le moment de la journée. "
            "Elle se calcule au moment de l'envoi — une consigne système "
            "datée une fois au démarrage vieillit avec la séance et finit par "
            "affirmer une heure fausse, ce qui est pire que se taire. Elle "
            "n'apparaît PAS dans le fil : ta phrase se relit telle que tu "
            "l'as dite."),
    _c("entete_envoi", "texte", "Ce qu'on ajoute", ent.MODELE_DEFAUT, VIF,
       onglet=POSTE, groupe="Validation", avance=True, large=True,
       aide="Le gabarit de cette ligne. Noms disponibles : {jour}, {date}, "
            "{heure}, {moment}, {iso}, {annee}, {fuseau}. Un nom inconnu "
            "reste tel quel — une faute de frappe ici ne doit pas faire "
            "perdre la phrase que tu viens de dire. Vide, on retombe sur le "
            "gabarit par défaut : une case cochée qui ne fait rien est le "
            "pire des deux états."),
    _c("regime_seance", "choix", "Régime de séance", pol.PRUDENT, VIF,
       onglet=POSTE, groupe="Validation", options=list(pol.REGIMES),
       aide="Qui a le droit de répondre à ta place. "
            "Prudent : personne — chaque geste réglé « demander » pose sa "
            "question. "
            "Autonome : le CODE du corps, et lui seul, pour les appels qu'il "
            "sait juger sûrs — une lecture dans l'espace de travail, "
            "arguments vérifiés. Rien n'est mémorisé : l'appel suivant est "
            "jugé à neuf, et tout le reste continue de demander. "
            "Verrouillé : personne, et même pas les réglages — ce qui est "
            "réglé « autoriser » repasse par la question. Pour une démo, une "
            "séance à plusieurs, un poste prêté. "
            "Nevermind : plus aucune question, on te fiche la paix. Tes "
            "INTERDITS tiennent toujours, et le caviardage aussi — se taire "
            "n'est pas laisser passer en clair. Il ne se garde pas d'une "
            "séance à l'autre : au redémarrage on repart en « prudent »."),
    _c("validations", "liste", "Qui valide, et comment", None, VIF,
       onglet=POSTE, groupe="Validation",
       aide="Deux axes — demandeur × origine — et quatre modes."),
    _c("confirm_actions", "booleen", "Confirmer les actions", True, VIF,
       onglet=POSTE, groupe="Validation"),
    # LE TEMPS DE LIRE, PAS CELUI D'UN RÉFLEXE. Il valait douze secondes, ce
    # qui suffisait à peine à comprendre de quoi la question parlait — et une
    # même action en pose souvent DEUX à la suite : l'autorisation du droit,
    # puis la validation de ce qui remonte. On répond à la première, on lève
    # les yeux, et la seconde a expiré. Relevé en séance : autorisation
    # accordée, « 1 refusé », et Copilot informé d'un refus que personne
    # n'avait prononcé.
    #
    # L'expiration reste un refus — c'est le sens protecteur, et il ne change
    # pas. Ce qui change, c'est qu'on laisse le temps de l'éviter.
    _c("delai_question_s", "decimal",
       "Temps pour répondre à une question (s)", 120.0, VIF,
       onglet=POSTE, groupe="Validation",
       aide="Passé ce délai, la question expire et vaut REFUS — le décompte "
            "de la bulle le dit. Compte le temps de LIRE ce qu'on s'apprête à "
            "envoyer, pas celui de cliquer. 0 ou vide = le défaut."),

    # « workspace » PAR DÉFAUT depuis le 23 septembre 2026, demandé en ces
    # mots : « les md remontés doivent arriver automatiquement dans le
    # workspace de l'utilisateur et leur chemin doit remonter dans la fenêtre
    # principale ». Un fichier produit par le modèle qui attend une question
    # n'est jamais retrouvé ; déposé dans le dossier de la séance, il l'est.
    _c("fichiers_entrants", "choix", "Fichiers produits par le modèle",
       "workspace", VIF, onglet=POSTE, groupe="Fichiers",
       options=["workspace", "proposer", "imposer"],
       aide="Ce que devient un fichier produit par le modèle. « workspace » "
            "le dépose dans le dossier de la séance et le dit ; « proposer » "
            "demande, et le silence dépose ; « imposer » demande sans "
            "échéance. Jamais d'écrasement."),
    _c("workspace", "dossier", "Espace de travail", "workspace", REDEMARRAGE,
       onglet=POSTE, groupe="Fichiers",
       aide="Ce que l'utilisateur GARDE. Le volatil vit ailleurs, dans "
            "%TEMP%."),

    _c("retours_copilot", "choix", "Retours du cerveau", "les_deux", VIF,
       onglet=POSTE, groupe="Retours", options=["fil", "voix", "les_deux"]),
    _c("retours_liens", "choix", "Livrables", "presse_papier", VIF,
       onglet=POSTE, groupe="Retours",
       options=["presse_papier", "workspace", "les_deux"]),
    _c("log_conversations", "booleen", "Journaliser les tours", True, VIF,
       onglet=POSTE, groupe="Retours"),
    _c("resume", "booleen", "Reprendre la conversation précédente", False,
       REDEMARRAGE, onglet=POSTE, groupe="Retours"),
    _c("expert_mode", "booleen", "Mode expert", False, VIF,
       onglet=POSTE, groupe="Retours", avance=True),
]

SCHEMA_PAR_CLE = {c["cle"]: c for c in SCHEMA_CORPS}

# ============================================================================
# LES CASES QUI EN ENTRAÎNENT D'AUTRES
# ============================================================================
# Une seule aujourd'hui, et c'est déjà une de trop pour la laisser implicite.
#
# `envoi_speculatif` SUPPOSE `tour_decouple` : sans lui, `Orchestrateur.tour()`
# attend la fin de la lecture, donc une suite envoyée pendant qu'une réponse se
# lit encore attendrait cette lecture — c'est-à-dire la totalité de ce que
# l'envoi anticipé vient de gagner.
#
# **ON NE COCHE PAS LA CASE DE L'AUTRE DANS SON DOS.** C'est la règle qui tient
# tout le reste : un réglage qu'on modifie sans le dire ment à l'écran, et
# celui qui décoche ensuite l'envoi anticipé se retrouverait avec un tour
# découplé qu'il n'a jamais demandé. On LIT donc les deux ensemble, et la case
# entraînée reste à la valeur que son propriétaire lui a donnée.
ENTRAINE = {"envoi_speculatif": ("tour_decouple",)}


def entraine(cfg, cle: str, defaut: bool = False) -> bool:
    """La valeur EFFECTIVE d'une case, entraînements compris. Ne lève jamais.

    `cfg.lire("core.<cle>")`, sauf qu'une case cochée ailleurs peut la rendre
    vraie. C'est par ici que passe toute lecture d'une case entraînée — et
    nulle part ailleurs, sinon le jour où l'on en ajoute une seconde, le
    premier appelant oublié serait celui qu'on n'exerce qu'une fois par mois.
    """
    nom = str(cle or "").split(".")[-1]
    try:
        if bool(cfg.lire(f"core.{nom}", defaut)):
            return True
    except Exception:                                         # noqa: BLE001
        return bool(defaut)
    for meneuse, entrainees in ENTRAINE.items():
        if nom not in entrainees:
            continue
        try:
            if bool(cfg.lire(f"core.{meneuse}", False)):
                return True
        except Exception:                                     # noqa: BLE001
            continue
    return False


# ----------------------------------------------------------------------------
# LES CASES QUI DEMANDENT UNE CAPACITÉ AU CERVEAU
# ----------------------------------------------------------------------------
# {clé du réglage : capacité déclarée au manifeste}. L'écran grise la case et
# dit pourquoi ; `core/panneau.py` le fait pour toutes, en une fois.
#
# **Elle est ici et non dans l'écran** pour la même raison qu'`ENTRAINE` : la
# dépendance appartient au réglage, pas à la fenêtre qui le dessine. Le corps
# ne connaît toujours aucun connecteur par son nom — il lit une capacité, et le
# jour où Copilot saura interrompre une génération, il la déclarera et rien
# ici ne changera (§ 4.5 du briefing).
# {clé : (capacité attendue, motif à afficher quand elle manque)}.
#
# **Le motif nomme le CERVEAU, pas la capacité.** « le connecteur ne déclare pas
# `envoi_anticipe` » est vrai et illisible : celui qui lit cette ligne veut
# savoir quoi faire, et la seule chose qu'il puisse faire est changer de
# cerveau. C'est la règle de tout ce qui est grisé dans I.V.A.
CAPACITE_REQUISE = {
    "envoi_speculatif": (
        "envoi_anticipe",
        "« {cerveau} » ne sait pas interrompre une réponse en cours "
        "d'écriture : un envoi anticipé y laisserait deux réponses se "
        "répondre l'une à l'autre."),
}


def motif_sans_capacite(cle: str, cerveau: str, *, capable: bool = False) -> str:
    """Pourquoi la case est grisée — `""` quand elle ne l'est pas.

    Ne lève jamais : un réglage qu'on ne sait pas justifier reste affiché.
    """
    if capable:
        return ""
    entree = CAPACITE_REQUISE.get(str(cle or "").split(".")[-1])
    if not entree:
        return ""
    nom = str(cerveau or "ce cerveau").strip() or "ce cerveau"
    try:
        return entree[1].format(cerveau=nom)
    except Exception:                                         # noqa: BLE001
        return entree[1]


# Défauts structurés — trop imbriqués pour tenir dans `defaut`.
PRESSE_DEFAUT = {
    "texte":   {"ramassage": DERNIER, "mode": DEFAUT},
    "image":   {"ramassage": DERNIER, "mode": DEFAUT},
    # Un fichier copié ne part pas tout seul : on ne sait pas ce qu'il contient.
    "fichier": {"ramassage": JAMAIS,  "mode": DEFAUT},
}
# REPRIS DE LA PORTE, PAS RECOPIÉ — même raison qu'au-dessus, et c'est ici que
# la divergence mordait le plus fort : les défauts recopiés à la main
# n'offraient à l'application que deux origines quand la porte lui en
# reconnaissait trois. Le contrôle « ce qui est offert a un défaut » tombait, et
# une case de l'écran n'aurait eu aucune valeur derrière elle.
VALIDATIONS_DEFAUT = _vd.table_par_defaut()


def defauts_corps() -> dict:
    """Un défaut par champ déclaré — TOUS, y compris ceux qui valent `None`.

    Filtrer les `None` paraissait propre et rendait l'invariant 1 menteur :
    `input_device` et `output_device` valent légitimement « aucun », et le
    contrôle de démarrage se plaignait de leur absence à chaque lancement. Une
    alarme qui crie à tort est une alarme qu'on cesse de lire — et le jour où
    elle a raison, personne ne la regarde.

    Écrire `null` dans le fichier est donc voulu : « déclaré ⇒ collecté »
    devient structurellement vrai, et `verifier()` ne parle plus que d'une
    vraie omission.
    """
    d = {c["cle"]: c["defaut"] for c in SCHEMA_CORPS}
    d["presse"] = {g: dict(v) for g, v in PRESSE_DEFAUT.items()}
    d["validations"] = {k: dict(v) for k, v in VALIDATIONS_DEFAUT.items()}
    d["caviardage_texte"] = {}
    return d


def defaut_de(cle: str):
    """Le défaut DÉCLARÉ d'un réglage du corps.

    Un défaut recopié à la main dans le code de l'appelant est un second
    endroit où la vérité peut diverger — et l'un des deux se met à lire un
    carnet estampillé d'un autre modèle que celui qu'il croit charger.
    """
    c = SCHEMA_PAR_CLE.get(cle)
    return c.get("defaut") if c else None


def regime(cle: str) -> str:
    """Régime d'un réglage du corps. Inconnu ⇒ REDEMARRAGE.

    Le défaut est le plus PRUDENT, pas le plus pratique : promettre à tort
    qu'un réglage s'applique en direct, c'est le laisser croire appliqué alors
    qu'il ne l'est pas.
    """
    c = SCHEMA_PAR_CLE.get(cle)
    return c["regime"] if c else REDEMARRAGE


# ============================================================================
# L'objet
# ============================================================================
# Ce qui distingue « la clé valait None » de « la clé n'était pas là ».
_ABSENT = object()


class Config:
    """L'arbre {core, ai, mcp}, et les seules façons d'y toucher."""

    def __init__(self, arbre: Optional[dict] = None,
                 racine: Optional[Path] = None):
        base = {"core": defauts_corps(), "ai": {"actif": ""}, "mcp": {}}
        self.arbre = _fusionner(base, arbre or {})
        self.racine = Path(racine) if racine else Path.cwd()

    # -- lecture ------------------------------------------------------------
    def lire(self, chemin: str, defaut=None):
        """`lire("core.politique_generale")`, `lire("mcp.poste.actif")`.

        La valeur COURANTE, jamais un instantané : c'est ce qui permet à
        `Hote.reglage()` de tenir sa promesse (§ 6.3).
        """
        noeud: Any = self.arbre
        for part in chemin.split("."):
            if not isinstance(noeud, dict) or part not in noeud:
                return defaut
            noeud = noeud[part]
        return noeud

    def ecrire(self, chemin: str, valeur) -> None:
        """Écriture INTERNE au corps. Les modules passent par
        `ecrire_module()`, qui porte les trois gardes."""
        parts = chemin.split(".")
        noeud = self.arbre
        for i, part in enumerate(parts[:-1]):
            fils = noeud.get(part)
            if not isinstance(fils, dict):
                # Un nœud intermédiaire qui n'est pas un objet — `mcp.poste`
                # valant `true` dans un fichier écrit à la main, ou à demi
                # migré — faisait lever `ecrire()`. L'exception remontait de
                # `Registre.activer()`, qui promet pourtant qu'un mod tombe
                # SEUL : la session entière s'arrêtait pour un caractère de
                # trop dans le JSON d'un module. On refait la branche, et on
                # le DIT — l'ancienne valeur ne désignait aucun réglage
                # lisible, mais s'en défaire en silence serait un effacement.
                if fils is not None:
                    logger.warning(
                        "⚙️  %s valait %r, ce qui n'est pas une section de "
                        "configuration — la branche est refaite pour écrire "
                        "%s", ".".join(parts[:i + 1]), fils, chemin)
                noeud[part] = {}
            noeud = noeud[part]
        noeud[parts[-1]] = valeur

    def chemin_absolu(self, cle: str) -> Optional[Path]:
        """Résout un chemin de configuration relativement à la racine.

        **Aucun chemin de la configuration n'est absolu** (§ 11.2) : un
        exécutable déplacé doit démarrer. La migration réécrit les absolus
        existants ; ceci les résout.
        """
        v = self.lire(cle)
        if not v:
            return None
        p = Path(v)
        return p if p.is_absolute() else (self.racine / p)

    # -- modules ------------------------------------------------------------
    def actif(self, espace: str, ident: str) -> bool:
        return bool(self.lire(f"{espace}.{ident}.actif", False))

    def droit(self, espace: str, ident: str, cle: str,
              defaut: str = ct.DEMANDER) -> str:
        """La décision de l'utilisateur pour un droit.

        **L'omission vaut refus** n'est pas appliquée ici mais à l'appel : une
        clé absente vaut `defaut`, et c'est la porte qui décide ce que `defaut`
        signifie selon qu'on a su migrer la clé ou non (§ 11.2, invariant 4).
        """
        return ct.decision(self.lire(f"{espace}.{ident}.droits.{cle}"), defaut)

    def politique(self, espace: str, ident: str, genre: str) -> str:
        # Une table de politiques ILLISIBLE protège : ni couper, ni ouvrir.
        #
        # La garde ne portait que sur la VALEUR. Quand la table elle-même
        # n'était pas un objet — `politiques: "confidentiel"` écrit à la main,
        # ou une table remplacée par une chaîne à la faveur d'une fusion —
        # la traversée échouait proprement et rendait `defaut`, c'est-à-dire
        # « on s'en remet à la politique générale ». C'est un CHOIX, et il ne
        # se distinguait plus d'une table qu'on n'a pas su lire. Absente est
        # une chose, illisible en est une autre.
        table = self.lire(f"{espace}.{ident}.politiques")
        if table is None:
            return DEFAUT
        if not isinstance(table, dict):
            return CONFIDENTIALISER
        v = table.get(genre, DEFAUT)
        return v if v in MODES_CONFIDENTIALITE else CONFIDENTIALISER

    def confidentialiser_outil(self, espace: str, ident: str,
                               droit: str) -> bool:
        """Cet outil-là doit-il passer par le feutre ? — § 5.3.

        La politique par GENRE ne descend pas assez fin. `poste` produit du
        texte par deux outils : le presse-papier, qui en établissement de santé nomme volontiers
        un patient, et le titre de la fenêtre active, qui le fait rarement. Un
        réglage unique force à choisir entre laisser passer le premier et voir
        le feutre s'ouvrir sur le second à chaque appel — ce dernier cas use la
        vigilance jusqu'à ce qu'on desserre tout, ce qui est pire que les deux.

        La clé est SÉPARÉE de la table des modes, et pas rangée dedans : un
        booléen n'est pas un mode, et les mêler ferait rendre à `politique()`
        tantôt l'un tantôt l'autre selon ce qu'on aurait écrit.

        Illisible ⇒ **on protège**, comme partout ailleurs dans ce fichier :
        une table qu'on ne sait pas lire ne doit pas se lire « rien à
        caviarder ».
        """
        table = self.lire(f"{espace}.{ident}.confidentialiser_outil")
        if table is None:
            return False
        if not isinstance(table, dict):
            return True
        if droit not in table:
            return False
        # `ct.coche` et non `bool()` : toute chaîne non vide est vraie en
        # Python, donc « false » et « non » écrits à la main cocheraient la
        # case. Ici l'erreur serait dans le sens protecteur, mais l'inverse
        # arriverait le jour où l'on lirait la même table pour desserrer.
        lu = ct.coche(table[droit])
        return True if lu is None else lu

    def config_module(self, espace: str, ident: str) -> dict:
        """L'INSTANTANÉ remis au module à sa construction (§ 6.3).

        Illisible ⇒ vide, et on le dit. `dict(3)` levait un TypeError depuis la
        construction du mod : le registre le rangeait EN PANNE, c'est-à-dire
        « il a levé, corrige son code », alors que le fautif est le fichier de
        configuration. Les deux états ne se réparent pas du même côté (§ 6.1) ;
        accuser le mauvais fait chercher le remède au mauvais endroit.
        """
        v = self.lire(f"{espace}.{ident}.config", {})
        if not isinstance(v, dict):
            if v not in (None, {}):
                logger.warning("⚙️  %s.%s.config vaut %r, ce qui n'est pas un "
                               "paramétrage — le module démarre sans",
                               espace, ident, v)
            return {}
        return dict(v)

    def oublier(self, chemin: str) -> bool:
        """Retire une clé, comme si elle n'avait jamais été écrite.

        **Le pendant exact d'`ecrire`, et il manquait.** On savait poser une
        clé, jamais la dépoisser : le seul moyen de « défaire » était d'y
        remettre une valeur, ce qui n'est pas la même chose. Pour un réglage
        dont l'ABSENCE a un sens — une politique de genre absente veut dire
        « hérite du défaut » —, réécrire `None` produit une table illisible,
        que le sas interprète alors du côté le plus strict. Le retrait d'un
        blanc-seing laissait ainsi le genre masqué pour toujours.

        Rend `True` si quelque chose a été retiré. Ne lève jamais : oublier ce
        qui n'existe pas est le résultat attendu, pas une erreur.
        """
        parts = chemin.split(".")
        noeud = self.arbre
        for part in parts[:-1]:
            noeud = noeud.get(part)
            if not isinstance(noeud, dict):
                return False
        return noeud.pop(parts[-1], _ABSENT) is not _ABSENT

    def ecrire_module(self, espace: str, ident: str, cle: str, valeur,
                      schema: list[dict]) -> tuple[bool, str]:
        """Le seul chemin par lequel un module écrit. Trois gardes — § 6.4.

        1. **Il n'écrit que dans SA configuration.** Le préfixe est posé
           d'office : `<espace>.<id>.config.<cle>`. Jamais `actif`, jamais
           `droits`, jamais `politiques` — sinon un module se rouvrirait une
           porte que l'utilisateur a fermée.
        2. **Toute clé hors schéma est refusée et journalisée** comme un défaut
           du mod, exactement comme un droit non déclaré (§ 3.2).
        3. **Le libellé d'attente n'est pas une valeur.** L'enregistrer ferait
           chercher « (relevé à l'ouverture) » dans la console au démarrage
           suivant, et échouer en accusant l'utilisateur d'un choix qu'il n'a
           pas fait.
        """
        if espace not in ("mcp", "ai"):
            return False, f"espace inconnu : {espace!r}"
        if "." in cle:
            return False, (f"« {cle} » : une clé de module est plate — un "
                           "chemin pointé sortirait de sa configuration")
        champ = next((c for c in schema if c.get("cle") == cle), None)
        if champ is None:
            logger.warning("⚙️  %s.%s : clé « %s » hors schéma — refusée",
                           espace, ident, cle)
            return False, f"« {cle} » n'est pas déclarée au schéma du module"
        if champ.get("type") == "secret":
            return False, (f"« {cle} » est un secret : il ne s'écrit pas "
                           "(§ 11.3)")
        if isinstance(valeur, str) and valeur and \
                valeur == champ.get("attente"):
            return False, (f"« {cle} » : le libellé d'attente n'est pas une "
                           "valeur")
        ok, propre = _valider_valeur(champ, valeur)
        if not ok:
            return False, propre
        self.ecrire(f"{espace}.{ident}.config.{cle}", propre)
        return True, ""

    # -- sérialisation ------------------------------------------------------
    def json(self) -> str:
        return json.dumps(self.arbre, indent=2, ensure_ascii=False)


def _valider_valeur(champ: dict, valeur) -> tuple[bool, Any]:
    """Valide contre le schéma. Rend (ok, valeur_propre_ou_motif)."""
    t = champ.get("type", "texte")
    try:
        if t == "booleen":
            return True, bool(valeur)
        if t == "entier":
            return True, int(valeur)
        if t == "decimal":
            return True, float(valeur)
        if t == "choix":
            options = list(champ.get("options") or [])
            if options and valeur not in options:
                return False, (f"« {valeur} » n'est pas une option de "
                               f"« {champ['cle']} »")
            return True, valeur
        if t == "liste":
            if not isinstance(valeur, (list, dict)):
                return False, f"« {champ['cle']} » attend une liste"
            return True, valeur
        if t in ("chemin", "dossier"):
            # « Tout chemin de la configuration est relatif à la racine
            # d'installation, jamais absolu » (§ 11.2). La migration se donne
            # la peine de réécrire les absolus du corps, et cette porte-ci les
            # laissait rentrer par l'autre bout : un module écrivait
            # `C:\Windows` ou `../../..` dans SON champ, et `chemin_absolu()`
            # le rendait tel quel. Un chemin qui sort de l'installation n'est
            # plus « sa » configuration : c'est une désignation d'un ailleurs,
            # et elle appartient à l'utilisateur, pas au mod.
            texte = "" if valeur is None else str(valeur)
            if texte:
                p = Path(texte)
                if p.is_absolute() or p.drive or texte.startswith(("/", "\\")):
                    return False, (f"« {champ['cle']} » : un chemin de "
                                   "configuration est relatif à l'installation, "
                                   "jamais absolu (§ 11.2)")
                if ".." in p.parts:
                    return False, (f"« {champ['cle']} » : « .. » sort de "
                                   "l'installation — un module désigne chez "
                                   "lui, pas ailleurs")
            return True, texte
        return True, "" if valeur is None else str(valeur)
    except (TypeError, ValueError):
        return False, f"« {champ['cle']} » attend un {t}"


def _fusionner(base: dict, sur: dict) -> dict:
    out = dict(base)
    for k, v in (sur or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _fusionner(out[k], v)
        else:
            out[k] = v
    return out


# ============================================================================
# La migration — § 11.4
# ============================================================================
# Ce qui change de nom sans changer de sens.
RENOMMES_CORPS = {
    "agent_workdir": "workspace",
    "confirm_actions": "confirm_actions",
}

# Les VALEURS qui changent de nom — § 11.4. Une clé peut garder son nom et voir
# ses options renommées ; sans cette table, le fichier de quelqu'un porterait
# une valeur qui n'est plus une option, et le chargeur la refuserait au
# démarrage. Le renommage garde le SENS : « defaut » comme politique générale
# produisait `autoriser`, et « confidentiel » produisait `confidentialiser`.
# Personne ne voit son poste changer de comportement.
VALEURS_MIGREES = {
    "politique_generale": {"defaut": AUTORISER,
                           "confidentiel": CONFIDENTIALISER},
}

# LES CASES DEVENUES DES DÉCISIONS — § 11.4, mais d'un TYPE à un autre.
#
# `VALEURS_MIGREES` renomme une option en une autre : deux chaînes. Ici c'est le
# type qui change, et le fichier de quelqu'un porte encore `true` / `false` — ou
# `"false"`, la chaîne, que ce fichier a déjà appris à ne pas croire sur parole.
# Sans cette table, le chargeur refuserait la valeur au démarrage (« n'est pas
# une option »). S'arrêter est le bon réflexe devant une valeur qu'on ne
# comprend pas ; celle-ci, on la comprend exactement.
#
# Décoché → `interdit`, coché → `autorise` : très précisément ce que la case
# faisait. **On ne profite PAS de la migration pour poser `prevenir`**, si
# tentant soit-il — ce serait changer le comportement d'un poste sans que
# personne l'ait demandé, et le meilleur réglage n'est pas le nôtre à choisir.
COCHES_DEVENUES_DECISIONS = {
    "presse_ecrire": (ct.INTERDIT, ct.AUTORISE),      # (décoché, coché)
}


def _migrer_valeurs(noeud: dict, faits: list[str]) -> None:
    """Renomme les valeurs d'options et ÔTE les clés abandonnées, en place.

    L'oubli laissait dormir dans le fichier une clé que plus personne ne
    déclare : `verifier()` s'en plaignait à chaque démarrage — « écrit et
    déclaré nulle part » — sur un fichier que l'utilisateur n'avait pas
    touché, et l'alarme juste se noyait dans une alarme qui crie à tort.
    """
    for cle, table in VALEURS_MIGREES.items():
        v = noeud.get(cle)
        if isinstance(v, str) and v in table:
            noeud[cle] = table[v]
            faits.append(f"core.{cle} : « {v} » → « {table[v]} » — même "
                         f"effet, nom qui le dit")
    for cle, motif in CLES_ABANDONNEES.items():
        if cle in noeud:
            noeud.pop(cle)
            faits.append(f"core.{cle} retiré — {motif}")

# Les clés du cerveau, par connecteur.
CLES_AI = {
    "claude": {"claude_model_id": "modele", "claude_effort": "effort",
               "claude_thinking": "thinking", "claude_model_index": "index"},
    "copilot": {"copilot_account": "compte", "copilot_headed": "fenetre",
                "copilot_mode": "vitesse", "copilot_modele": "modele",
                "copilot_response_selector": "selecteur"},
    # `local_api_base` / `local_api_model` sont les noms d'AVANT-HIER de
    # `llm_api_base` / `llm_api_model` ; le fichier vivant et sa sauvegarde
    # portent encore les deux. Ils sont déclarés d'abord pour que le nom
    # récent l'emporte quand les deux sont remplis. Les ranger seulement
    # parmi les clés « connues », comme on l'a fait un temps, les faisait
    # disparaître du fichier SANS que la moindre ligne le dise : le silence
    # exact que l'invariant 4 du § 11.2 interdit.
    "local": {"local_api_base": "url", "local_api_model": "modele",
              "llm_model_path": "gguf", "llm_api_base": "url",
              "llm_api_model": "modele", "llm_n_ctx": "contexte",
              "llm_max_tokens": "max_jetons", "llm_temperature": "temperature",
              "llm_threads": "fils"},
}

# Le nom d'outil d'hier → la clé de droit d'aujourd'hui.
#
# `saisir` et `touches` ne fusionnent PAS : le fichier vivant les règle
# différemment (l'un accordé, l'autre refusé), et les confondre imposerait de
# retenir le plus strict, donc de couper en silence une capacité que
# l'utilisateur avait ouverte. Le grain d'un droit peut descendre à l'outil
# (§ 6.2) — c'est exactement le cas.
DROITS_POSTE = {
    "presse_papier_lire":   "lire_presse",
    "presse_papier_ecrire": "ecrire_presse",
    "saisir":               "taper_texte",
    "touches":              "taper_touches",
    "ecran_voir":           "voir_ecran",
    "fenetre_active":       "voir_fenetre",
}

# Les secrets qui étaient écrits et ne le seront plus (§ 11.3). Ils sont
# RETIRÉS en le disant, plutôt que laissés dormir dans un JSON migré.
SECRETS_RETIRES = ("api_key", "llm_api_key", "local_api_key")

# Le micro-LLM sort du périmètre (§ 18.1). Ses clés sont abandonnées, et
# nommées — un silence se lit comme un oubli, pas comme un rejet.
CLES_ABANDONNEES = {
    "micro_llm_path": "le micro-LLM sort du périmètre",
    "micro_modeles": "le micro-LLM sort du périmètre",
    "micro_affectations": "le micro-LLM sort du périmètre",
    "local_llm_mode": "le micro-LLM sort du périmètre",
    "local_model": "le micro-LLM sort du périmètre",
    "agent_mode": "la notion de mode disparaît : on est en agentique dès "
                  "qu'un mod est coché (§ 4.6)",
    "micro_llm": "le micro-LLM sort du périmètre",
    "streaming_stt": "la découpe au fil de la parole n'est pas encore portée "
                     "(docs/parite.md) ; la case ne touchait plus qu'au "
                     "faisceau, qui a son propre réglage",
}

_BACKEND_VERS_AI = {"copilot": "copilot", "claude": "claude",
                    "llamacpp": "local", "openai": "local", "none": ""}

# Le vocabulaire PLAT d'hier, en un seul endroit. Il sert deux fois : à savoir
# ce qu'on a su traduire, et à reconnaître un fichier qui n'est PAS encore un
# arbre. Le construire deux fois garantirait qu'un jour les deux copies
# divergent, et c'est celle-ci qui décide si l'on migre.
CLES_PLATES = (set(SCHEMA_PAR_CLE) | set(RENOMMES_CORPS) | set(SECRETS_RETIRES)
               | set(CLES_ABANDONNEES)
               | {"mcp_serveurs", "mcp_playwright", "courriel",
                  "mcp_politiques", "llm_backend"}
               | {f"presse_{a}_{g}" for a in ("politique", "arbitrage", "lire")
                  for g in ct.GENRES}
               | {a for t in CLES_AI.values() for a in t})


def _coche(v, ou: str, erreurs: list[str]) -> bool:
    """Lit une CASE (`ct.coche`). Illisible ⇒ on S'ARRÊTE — invariant 16.1.

    `bool(v)` était le raccourci évident et c'est un piège d'entonnoir : toute
    chaîne non vide est vraie en Python, donc `"false"`, `"non"` et
    `"désactivé"` cochaient la case. Un utilisateur qui avait écrit `"false"` à
    la main dans son fichier voyait le mod s'activer à la migration, et l'onglet
    le lui confirmait — la protection tombait précisément là où l'utilisateur
    croyait l'avoir posée.

    Ici l'illisible va aux `erreurs`, donc au refus de démarrer : deviner une
    case, c'est deviner une autorisation, et repartir au défaut écraserait
    l'original au premier enregistrement (§ 11.4).
    """
    lu = ct.coche(v)
    if lu is None:
        erreurs.append(f"{ou} : {v!r} n'est ni coché ni décoché — on refuse de "
                       "deviner, une case devinée est une autorisation devinée")
        return False
    return lu


def _deja_migree(plat: dict) -> bool:
    """Un arbre, ou un fichier plat qui porte par hasard le mot « core » ?

    La question n'est pas rhétorique. La détection reposait sur la seule
    PRÉSENCE d'une clé `core`, `ai` ou `mcp` : une configuration plate qui en
    portait une — un `"core": 3` oublié, une clé maison — était déclarée « déjà
    en forme », rendue telle quelle, et les quatre-vingts réglages voisins
    partaient à la poubelle sans une ligne de journal. C'est le sinistre exact
    que le § 11.4 décrit : l'application repart aux défauts, et le premier
    enregistrement écrase l'original.

    Deux conditions, donc, et il faut les deux : au moins un des trois espaces
    est un OBJET (un entier ne l'est pas), et **aucune clé du vocabulaire plat
    ne traîne au premier niveau**. Un fichier qui mêle les deux formes est
    migré : ce qui est déjà en forme y survit par la fusion, ce qui est plat y
    est traduit, et le reste est nommé.
    """
    if any(isinstance(plat.get(k), dict) for k in ("core", "ai", "mcp")):
        return not (set(plat) & CLES_PLATES)
    return False


def migrer(plat: dict, racine: Optional[Path] = None
           ) -> tuple[dict, list[str], list[str]]:
    """Traduit une configuration plate en arbre. Rend (arbre, faits, erreurs).

    **Journalisée, jamais silencieuse.** Une migration muette ressemble
    exactement à une migration qui n'a pas eu lieu — et la seconde repart aux
    défauts en écrasant l'original au premier enregistrement.
    """
    faits: list[str] = []
    erreurs: list[str] = []
    if not isinstance(plat, dict):
        return {}, [], ["la configuration doit être un objet {clé: valeur}"]

    # LES VALEURS RENOMMÉES D'ABORD, et dans les deux formes. Ici, parce que la
    # recopie ci-dessous VALIDE les choix contre leurs options : une valeur
    # d'hier y serait refusée comme illisible, et l'application refuserait de
    # démarrer sur un fichier parfaitement bon.
    plat = dict(plat)
    _migrer_valeurs(plat, faits)

    # Déjà migrée ? On ne retouche pas ce qui est en forme — sauf, justement,
    # les valeurs renommées : un arbre à jour peut porter le mot d'hier.
    if _deja_migree(plat):
        noyau = plat.get("core")
        if isinstance(noyau, dict):
            noyau = dict(noyau)
            _migrer_valeurs(noyau, faits)
            plat["core"] = noyau
        return plat, faits, []

    core: dict = {}
    ai: dict = {"actif": ""}
    mcp: dict = {}

    # -- les clés du corps qui gardent leur nom -----------------------------
    #
    # Recopiées, mais pas sans les LIRE. Une valeur recopiée telle quelle garde
    # sa forme d'hier : `presse_ecrire: "false"` — une chaîne — traversait la
    # migration, et le premier `if reglage:` la tenait pour vraie. L'interrupteur
    # ✍ que le § 4.5 dit primer sur tout se retrouvait ouvert par un fichier qui
    # disait « false ». Un booléen se lit en booléen, un choix se lit dans ses
    # options, et ce qu'on ne sait pas lire s'ARRÊTE (invariant 16.1) plutôt que
    # de repartir aux défauts en silence.
    for cle, v in plat.items():
        champ = SCHEMA_PAR_CLE.get(cle)
        if champ is None:
            continue
        if cle in COCHES_DEVENUES_DECISIONS and \
                v not in (champ.get("options") or ()):
            # Une valeur DÉJÀ à la forme neuve traverse par le chemin ordinaire
            # ci-dessous : la reprendre ici la ferait passer par `coche`, qui
            # ne connaît pas « demander » et rendrait `None` — donc une erreur
            # sur un fichier parfaitement à jour.
            ferme, ouvert = COCHES_DEVENUES_DECISIONS[cle]
            c = ct.coche(v)
            if c is None:
                erreurs.append(f"core.{cle} : {v!r} n'est ni une case ni une "
                               f"décision ("
                               f"{', '.join(str(o) for o in champ['options'])})")
                continue
            core[cle] = ouvert if c else ferme
            faits.append(f"core.{cle} : {v!r} → « {core[cle]} » — la case "
                         f"devient une décision, à effet identique")
        elif champ["type"] == "booleen":
            core[cle] = _coche(v, f"core.{cle}", erreurs)
        elif champ["type"] == "choix" and champ.get("options") and \
                v not in champ["options"]:
            erreurs.append(
                f"core.{cle} : {v!r} n'est pas une option ("
                f"{', '.join(str(o) for o in champ['options'])})")
        else:
            core[cle] = v

    # -- celles qui changent de nom -----------------------------------------
    for ancien, neuf in RENOMMES_CORPS.items():
        if ancien in plat and ancien != neuf:
            core[neuf] = plat[ancien]
            faits.append(f"{ancien} → core.{neuf}")

    # -- le presse-papier : DEUX axes là où il y avait quatre familles ------
    presse = {g: dict(v) for g, v in PRESSE_DEFAUT.items()}
    for genre in ("texte", "image", "fichier"):
        ram = plat.get(f"presse_politique_{genre}")
        if ram is not None:
            # « desactive » devient « jamais » : même sens, nom libéré pour
            # l'autre axe (invariant 8).
            if ram == "desactive":
                ram, dit = JAMAIS, f"presse_politique_{genre} « desactive » → « jamais »"
                faits.append(dit)
            if ram in RAMASSAGES:
                presse[genre]["ramassage"] = ram
            else:
                erreurs.append(f"presse_politique_{genre} : {ram!r} inconnu")
        # `presse_lire_*` disait la même chose autrement : ne pas lire du tout.
        lire = plat.get(f"presse_lire_{genre}")
        if lire is False:
            presse[genre]["ramassage"] = JAMAIS
            faits.append(f"presse_lire_{genre}=false → ramassage « jamais »")
        mode = plat.get(f"presse_arbitrage_{genre}")
        if mode is not None:
            if mode in MODES_CONFIDENTIALITE:
                presse[genre]["mode"] = mode
            else:
                erreurs.append(f"presse_arbitrage_{genre} : {mode!r} inconnu")
    core["presse"] = presse
    if any(f"presse_politique_{g}" in plat for g in ct.GENRES):
        faits.append("presse_politique_* / presse_arbitrage_* / presse_lire_* "
                     "→ core.presse.<genre>.{ramassage,mode}")

    # -- le cerveau ---------------------------------------------------------
    backend = plat.get("llm_backend", "")
    if backend:
        actif = _BACKEND_VERS_AI.get(backend)
        if actif is None:
            erreurs.append(f"llm_backend inconnu : {backend!r}")
        else:
            ai["actif"] = actif
            faits.append(f"llm_backend « {backend} » → ai.actif « {actif} »")
    for ident, table in CLES_AI.items():
        bloc = {neuf: plat[ancien] for ancien, neuf in table.items()
                if ancien in plat and plat[ancien] not in (None, "")}
        if bloc:
            ai[ident] = {"config": bloc}
            faits.append(f"{len(bloc)} réglage(s) → ai.{ident}.config")

    # -- les MCP ------------------------------------------------------------
    serveurs = plat.get("mcp_serveurs") or {}
    if not isinstance(serveurs, dict):
        erreurs.append("mcp_serveurs doit être un objet")
        serveurs = {}

    # `application` était le catalogue maison en bloc. Il est éclaté (§ 13.2),
    # et l'état d'hier vaut pour chacun de ses morceaux.
    maison = serveurs.get("application")
    if maison is not None:
        coche = _coche(maison, "mcp_serveurs.application", erreurs)
        for ident in ("navigateur", "fichiers", "assistance"):
            mcp[ident] = {"actif": coche}
        # `systeme` reste décoché : il n'était pas séparable hier, il l'est
        # aujourd'hui, et son défaut est fermé.
        mcp["systeme"] = {"actif": False}
        faits.append("mcp_serveurs.application → navigateur, fichiers, "
                     "assistance (systeme reste décoché)")

    poste = serveurs.get("poste")
    if isinstance(poste, dict):
        droits = {}
        for outil, v in poste.items():
            cle = DROITS_POSTE.get(outil)
            if cle is None:
                erreurs.append(f"mcp_serveurs.poste : outil inconnu {outil!r}")
                continue
            droits[cle] = ct.decision(v, defaut=ct.DEMANDER)
        mcp["poste"] = {"actif": True, "droits": droits}
        faits.append(f"mcp_serveurs.poste : {len(droits)} droit(s) traduits "
                     "(allow/deny/ask → autorise/interdit/demander)")
    elif poste is not None:
        mcp["poste"] = {"actif": _coche(poste, "mcp_serveurs.poste", erreurs)}

    for ancien, ident in (("courriel", "courriel"), ("playwright", "playwright")):
        v = serveurs.get(ancien)
        if v is not None:
            mcp.setdefault(ident, {})["actif"] = _coche(
                v, f"mcp_serveurs.{ancien}", erreurs)
    if plat.get("mcp_playwright") is not None:
        mcp.setdefault("playwright", {})["actif"] = _coche(
            plat["mcp_playwright"], "mcp_playwright", erreurs)

    # Un serveur qu'on n'a pas su traduire ne se coche pas — et il se DIT. Les
    # clés inconnues de `mcp_serveurs` disparaissaient sans une ligne : celui
    # qui avait coché un serveur le retrouvait décoché, et rien nulle part ne
    # le lui expliquait (§ 11.2, invariant 4). Le silence se lit comme un
    # oubli, pas comme un rejet.
    ignores = sorted(set(serveurs) - {"application", "poste", "courriel",
                                      "playwright"})
    if ignores:
        faits.append("mcp_serveurs : " + ", ".join(ignores) + " — serveur(s) "
                     "que cette version ne connaît pas : décoché(s), à "
                     "recocher dans l'onglet si le mod est présent")

    if isinstance(plat.get("courriel"), dict):
        mcp.setdefault("courriel", {})["config"] = dict(plat["courriel"])
        faits.append("courriel → mcp.courriel.config")

    if isinstance(plat.get("mcp_politiques"), dict):
        for serveur, table in plat["mcp_politiques"].items():
            if isinstance(table, dict):
                mcp.setdefault(serveur, {})["politiques"] = dict(table)
            else:
                # Une table de politiques qu'on écarte en silence laisse le
                # serveur SANS politique — donc au défaut, qui est moins
                # protecteur que ce que l'utilisateur avait posé. On s'arrête.
                erreurs.append(f"mcp_politiques.{serveur} : {table!r} n'est pas "
                               "une table {genre: mode}")
        faits.append("mcp_politiques → mcp.<serveur>.politiques")

    # -- ce qu'on retire, et qu'on DIT --------------------------------------
    #
    # `cle in plat`, et non `plat.get(cle)` : la clé DISPARAÎT du fichier, que
    # sa valeur ait été remplie ou non. Se taire quand elle était vide, c'est
    # se taire précisément dans le cas le plus fréquent — le fichier vivant
    # porte `api_key: null` — et l'utilisateur qui cherche où est passé son
    # champ ne trouve aucune ligne qui le lui dise (invariant 4 : un
    # changement de forme des clés se migre ET se dit).
    for cle in SECRETS_RETIRES:
        if cle in plat:
            faits.append(f"{cle} RETIRÉ du fichier — un secret ne s'écrit "
                         "plus (§ 11.3) ; il sera demandé à l'usage")
    for cle, motif in CLES_ABANDONNEES.items():
        if cle in plat:
            faits.append(f"{cle} abandonné — {motif}")

    # -- les chemins absolus deviennent relatifs ----------------------------
    for cle, v in list(core.items()):
        champ = SCHEMA_PAR_CLE.get(cle)
        # Par ce que le champ CONTIENT, pas par son widget : trois de ces
        # chemins se choisissent maintenant dans une liste déroulante, et un
        # contrôle par `type` les aurait laissés absolus (voir
        # `porte_un_chemin`).
        if porte_un_chemin(champ) and isinstance(v, str) and v:
            rel = _relativiser(v, racine)
            if rel != v:
                core[cle] = rel
                faits.append(f"core.{cle} : chemin absolu → « {rel} »")

    # -- ce qu'on n'a pas su traduire ---------------------------------------
    inconnues = sorted(set(plat) - CLES_PLATES)
    if inconnues:
        faits.append("non traduites, donc absentes : " + ", ".join(inconnues))

    return {"core": core, "ai": ai, "mcp": mcp}, faits, erreurs


def _relativiser(v: str, racine: Optional[Path] = None) -> str:
    """`V:\\VocalAgent\\models\\x` → `models/x`. Un exe déplacé doit démarrer.

    **Un chemin qui ne passe PAS par l'installation est rendu tel quel.**
    Le réduire à son nom de fichier — ce que faisait le repli précédent —
    transformait `D:\\modeles\\whisper-large` en `whisper-large`, donc en
    `<racine>/whisper-large`, c'est-à-dire en un modèle introuvable et un
    réglage perdu sans qu'aucune ligne ne le dise. Entre garder un absolu
    (qui fonctionne, et que `chemin_absolu()` rend inchangé) et fabriquer un
    relatif qui désigne autre chose, l'invariant 1 tranche : on garde.

    **La racine RÉELLE prime sur le nom « VocalAgent ».** Le repli par nom de
    dossier tenait `\\\\serveur\\partage\\VocalAgent\\modeles\\w` — une copie
    sur un partage réseau — pour notre installation, et le réécrivait
    `modeles/w`, c'est-à-dire un chemin qui désigne la machine locale. Le même
    piège vaut pour une sauvegarde `D:\\archive\\VocalAgent\\models\\w`. C'est
    exactement le défaut que le paragraphe précédent dit avoir corrigé, revenu
    par la porte du nom. Quand `charger()` sait où est l'installation, on
    tranche sur elle ; le repli par nom ne sert plus qu'aux migrations
    appelées hors chargement, où la racine est inconnue.
    """
    p = Path(v)
    if not p.is_absolute():
        return v.replace("\\", "/")
    if racine is not None:
        try:
            return p.relative_to(Path(racine)).as_posix()
        except ValueError:
            return v
    parts = [x for x in p.parts if x not in ("\\", "/")]
    for ancre in ("VocalAgent", "vocalagent"):
        for i, part in enumerate(parts):
            if part.lower() == ancre.lower():
                reste = parts[i + 1:]
                if reste:
                    return "/".join(reste)
    return v


# ============================================================================
# Chargement, enregistrement, vérification
# ============================================================================
class ConfigIllisible(Exception):
    """On refuse de démarrer plutôt que de repartir aux défauts.

    Repartir aux défauts, c'est perdre le réglage de l'utilisateur ET
    l'écraser au premier enregistrement. Invariant 1 : la valeur illisible
    retombe sur le plus protecteur, et le plus protecteur ici est de s'arrêter.
    """


def charger(chemin: Path, racine: Optional[Path] = None) -> Config:
    chemin = Path(chemin)
    racine = Path(racine) if racine else chemin.parent
    if not chemin.exists():
        return Config(racine=racine)
    try:
        # `utf-8-sig`, pas `utf-8` : sur Windows, un config.json rouvert au
        # Bloc-notes ou réécrit par `Out-File` gagne une marque d'ordre
        # d'octets. C'est de l'UTF-8 valide, et `utf-8` la refusait — le poste
        # ne démarrait plus, avec pour seul motif « Unexpected UTF-8 BOM ».
        # Refuser de démarrer est le bon réflexe pour un fichier corrompu ;
        # celui-ci ne l'est pas.
        brut = json.loads(chemin.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        raise ConfigIllisible(f"{chemin} : {e}") from e
    except RecursionError as e:
        # Un JSON dont l'imbrication dépasse la pile n'est pas un JSON qu'on
        # peut lire. Sans cette branche il remontait NU jusqu'au lancement, et
        # le message parlait de profondeur de récursion plutôt que du fichier
        # qui l'a causée : l'utilisateur ne savait même pas quoi ouvrir.
        raise ConfigIllisible(
            f"{chemin} : imbriqué trop profondément pour être lu ({e})") from e
    # La racine est PASSÉE à la migration : c'est le seul endroit du programme
    # qui sache où l'installation se trouve, et sans elle `_relativiser()` doit
    # deviner d'après le nom d'un dossier — au risque de prendre une copie sur
    # un partage réseau pour la nôtre.
    arbre, faits, erreurs = migrer(brut, racine)
    # LA GRILLE DE VALIDATION SE NORMALISE AU CHARGEMENT, pas seulement à
    # l'enregistrement.
    #
    # `nettoyer()` retire les couples qui ne sont plus offerts — c'est ce qui
    # arrive quand une colonne se vide, comme celle de l'application le jour où
    # l'on a mesuré qu'aucune de ses lignes ne pouvait se déclencher. Mais il ne
    # tournait qu'à l'écriture : entre-temps, le fichier gardait des clés que
    # plus rien ne lit, et `--montrer-config` les signalait à juste titre
    # comme mortes — sur un fichier que l'utilisateur n'avait pas touché.
    #
    # On les retire ici, et on le DIT : une clé qu'on ôte du fichier de
    # quelqu'un se nomme, même quand elle ne servait plus à rien.
    _val = (arbre.get("core") or {}).get("validations")
    if isinstance(_val, dict):
        _propre = _vd.nettoyer(_val)
        _perdues = sorted(f"{d}.{o}" for d, t in _val.items()
                          if isinstance(t, dict) for o in t
                          if o not in _propre.get(d, {}))
        if _perdues:
            arbre["core"]["validations"] = _propre
            faits.append("core.validations : " + ", ".join(_perdues)
                         + " retiré(s) — ces couples ne sont plus offerts, "
                           "donc plus lus par personne")
    for f in faits:
        logger.info("⚙️  Migration : %s", f)
    if erreurs:
        raise ConfigIllisible(f"{chemin} : " + " ; ".join(erreurs))
    return Config(arbre, racine=racine)


def creer_si_absent(chemin: Path,
                    racine: Optional[Path] = None) -> tuple[bool, str]:
    """Pose un `config.json` de DÉFAUTS quand il n'y en a pas. Rend (créé, motif).

    Jusqu'ici l'application partait sur ses défauts sans rien écrire, et le
    fichier n'apparaissait qu'au premier 💾. Rien ne se perdait — mais deux
    choses restaient invisibles jusqu'au moment le plus coûteux :

    ① **Savoir si l'on peut écrire.** Un exécutable ne vit plus forcément là où
    c'est permis — `Program Files`, un partage en lecture seule, un dossier
    verrouillé par stratégie. Sans cette écriture, l'application démarrait
    parfaitement, laissait régler le micro, le cerveau et les droits, et c'est
    au premier 💾 que tout échouait, **après** le travail. En posant le fichier
    au démarrage, l'empêchement se découvre à l'heure où il ne coûte qu'un
    déplacement de dossier.

    ② **Avoir quelque chose à lire.** Les défauts vivaient dans le code ; il n'y
    avait pas de fichier à ouvrir pour voir ce que l'application avait compris,
    ni à copier d'un poste à l'autre.

    **Un échec n'est jamais fatal** : on rend le motif, l'appelant le dit, et
    l'application tourne sur ses défauts comme avant. Refuser de démarrer parce
    qu'on n'a pas pu écrire un fichier dont on n'a pas besoin pour fonctionner
    serait perdre ce qui marchait.

    **Et l'on n'écrase JAMAIS.** La garde est le premier geste : ce fichier
    porte les réglages de quelqu'un, et un défaut posé par-dessus est exactement
    la perte silencieuse que tout ce module s'emploie à empêcher.
    """
    chemin = Path(chemin)
    if chemin.exists():
        return False, ""
    base = Path(racine) if racine else chemin.parent
    ok, motif = rc.peut_ecrire(base)
    if not ok:
        return False, motif
    try:
        enregistrer(Config(racine=base), chemin)
    except OSError as e:
        return False, (f"« {chemin} » n'a pas pu être créé ({e.strerror or e}) "
                       "— l'application tourne sur ses défauts, mais 💾 "
                       "Enregistrer échouera aussi")
    return True, ""


def enregistrer(cfg: Config, chemin: Path) -> None:
    """Écrit, après avoir mis l'original de côté UNE fois."""
    chemin = Path(chemin)
    bak = chemin.with_suffix(chemin.suffix + ".bak")
    if chemin.exists() and not bak.exists():
        shutil.copy2(chemin, bak)
        logger.info("⚙️  Original mis de côté : %s", bak.name)
    chemin.write_text(cfg.json(), encoding="utf-8")


def verifier(cfg: Config) -> list[str]:
    """Les invariants du § 11.2, vérifiés AU DÉMARRAGE et journalisés.

    Rend la liste des manquements. Vide = tout va bien.
    """
    plaintes: list[str] = []
    ecrit = cfg.arbre.get("core", {})
    if not isinstance(ecrit, dict):
        # `verifier()` est le contrôle de DÉMARRAGE : il doit rendre des
        # plaintes, jamais lever. Un `core` qui n'est pas un objet le faisait
        # tomber sur un TypeError, donc supprimait le seul contrôle capable de
        # dire que la configuration est perdue, au moment précis où elle l'est.
        return [f"core n'est pas une section de configuration mais un "
                f"{type(ecrit).__name__} — aucun réglage du corps n'est "
                "lisible ; le fichier a été écrit par autre chose que ce "
                "corps, ou sa migration a été sautée"]
    for c in SCHEMA_CORPS:
        # 1. Un réglage déclaré doit être COLLECTÉ.
        if c["cle"] not in ecrit:
            plaintes.append(f"core.{c['cle']} est déclaré et absent du fichier "
                            "— il marchera en séance et mourra au redémarrage")
        # 3. Un réglage déclare son régime, et la table est exhaustive.
        if c.get("regime") not in REGIMES:
            plaintes.append(f"core.{c['cle']} n'a pas de régime déclaré")
        if c["type"] == "secret":
            plaintes.append(f"core.{c['cle']} est un secret déclaré au corps — "
                            "les secrets ne s'écrivent pas (§ 11.3)")
    # 2. Un réglage présent doit être LU : tout ce qui est écrit sous `core`
    #    doit correspondre à un champ déclaré, sinon personne ne le lit.
    for cle in ecrit:
        if cle not in SCHEMA_PAR_CLE:
            plaintes.append(f"core.{cle} est écrit et n'est déclaré nulle part "
                            "— un champ que personne ne lit est pire qu'absent")
    return plaintes


__all__ = [
    "Config", "ConfigIllisible", "SCHEMA_CORPS", "SCHEMA_PAR_CLE",
    "defauts_corps", "defaut_de", "regime", "migrer", "charger", "enregistrer",
    "verifier", "porte_un_chemin",
    "MODES_CONFIDENTIALITE", "RAMASSAGES", "POLITIQUES_GENERALES", "CRANS",
    "ABSOLUE", "DIT_POLITIQUE", "VALEURS_MIGREES",
    "MODES_VALIDATION", "DEMANDEURS", "ORIGINES", "ORIGINES_PAR_DEMANDEUR",
    "PRESSE_DEFAUT", "VALIDATIONS_DEFAUT", "DROITS_POSTE",
    "DESACTIVE", "DEFAUT", "CONFIDENTIALISER", "IMPOSER", "PROPOSER",
    "AUTORISER", "JAMAIS", "DERNIER", "CUMUL",
    "AUTO", "AUTO_VOCAL", "ECRAN", "VOCAL",
]
