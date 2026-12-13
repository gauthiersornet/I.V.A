#!/usr/bin/env python3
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

# Les quatre modes de la grille « qui valide, et comment » — § 9.2
AUTO, AUTO_VOCAL, ECRAN, VOCAL = "auto", "auto_vocal", "ecran", "vocal"
MODES_VALIDATION = (AUTO, AUTO_VOCAL, ECRAN, VOCAL)
DEMANDEURS = ("llm", "auto")
ORIGINES = ("capture", "presse", "navigation", "frappe", "fichiers",
            "commande", "agent")
# Invariant 7 : ce qui n'est pas offert ne se règle pas. L'application ne
# propose d'elle-même que ces deux origines-là.
ORIGINES_PAR_DEMANDEUR = {"llm": ORIGINES, "auto": ("capture", "presse")}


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


# ============================================================================
# Ce que le CORPS déclare — même forme qu'un `schema_config()` de module
# ============================================================================
SCHEMA_CORPS: list[dict] = [
    # ------------------------------------------------------ PÉRIPHÉRIQUES --
    # `large` : le libellé au-dessus, le widget sur toute la largeur. Un nom
    # d'appareil Windows fait cent caractères — dans une case de vingt-quatre,
    # on choisit son micro sans jamais lire lequel.
    _c("input_device_name", "choix", "🎙 Micro (entrée)", "", RECONNEXION,
       onglet=PERIPHERIQUES, groupe="Périphériques", dynamique=True,
       options=[], attente="(relevés à l'ouverture)", large=True,
       aide="Le NOM plutôt que le numéro : les index changent d'un "
            "branchement à l'autre, le nom non."),
    _c("output_device_name", "choix", "🔊 Sortie (haut-parleurs / casque)", "",
       RECONNEXION, onglet=PERIPHERIQUES, groupe="Périphériques",
       dynamique=True, options=[], attente="(relevés à l'ouverture)",
       large=True),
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

    _c("whisper_path", "dossier", "Modèle de transcription",
       "models/whisper-fast-base", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Reconnaissance de la parole"),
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

    _c("tts_engine", "choix", "Synthèse", "kokoro", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       options=["kokoro", "piper", "xtts"]),
    _c("kokoro_voice", "choix", "Voix Kokoro", "ff_siwis", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       options=["ff_siwis", "af_heart", "af_bella", "bf_emma"]),
    _c("kokoro_lang", "choix", "Langue Kokoro", "f", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole", options=["f", "a", "b"],
       avance=True),
    _c("xtts_reference", "chemin", "Voix de référence (XTTS)", "",
       REDEMARRAGE, onglet=PERIPHERIQUES, groupe="Synthèse de la parole", avance=True,
       aide="Un extrait de la voix à cloner. Laissé vide, XTTS garde sa voix "
            "d'origine."),
    _c("piper_voice", "chemin", "Voix Piper", "", REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole"),
    _c("tts_silent", "booleen", "Répondre à l'écran seulement", False, VIF,
       onglet=PERIPHERIQUES, groupe="Synthèse de la parole",
       aide="Pour une réunion ou une prise de notes silencieuse : il écrit, "
            "il se tait."),

    _c("use_speaker_gate", "booleen", "Reconnaître les voix", True,
       REDEMARRAGE, onglet=PERIPHERIQUES, groupe="Qui parle"),
    _c("diarize", "booleen", "Distinguer qui parle", True, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle"),
    _c("auto_detect_speakers", "booleen", "Accueillir une voix nouvelle",
       False, VIF, onglet=PERIPHERIQUES, groupe="Qui parle"),
    _c("voices_dir", "dossier", "Empreintes vocales", "mes_voix",
       REDEMARRAGE,
       onglet=PERIPHERIQUES, groupe="Qui parle"),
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
    _c("eou_threshold", "decimal", "Fin de tour : seuil p(fini)", 0.01, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
    _c("eou_patience_ms", "entier", "Patience si phrase incomplète (ms)", 2500,
       VIF, onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),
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
    _c("bargein_max_false_pauses", "entier",
       "Fausses alertes tolérées par tour", 2, VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True,
       aide="Au-delà, la pause réflexe est coupée pour le reste du tour. La "
            "coupure ferme, elle, reste active."),
    _c("echo_guard_s", "decimal", "Traîne d'écho après la parole (s)", 1.5,
       VIF, onglet=PERIPHERIQUES, groupe="Qui parle", avance=True,
       aide="La fenêtre où l'on soupçonne l'écho : pendant que l'assistant "
            "parle, et ce délai après. Passé ce délai, ce qu'on entend vient "
            "de quelqu'un — douter plus longtemps rendrait sourd."),
    _c("echo_veto_similarity", "decimal",
       "Ressemblance au-dessus de laquelle c'est un écho", 0.65, VIF,
       onglet=PERIPHERIQUES, groupe="Qui parle", avance=True),
    # 0,14 comme l'archive. J'avais 0,10, sans mesure — et c'est la marge qui
    # décide qu'un duel entre la voix de l'assistant et la vôtre est un DOUTE
    # plutôt qu'une interruption. La rétrécir rend le barge-in nerveux.
    _c("bargein_contrast_margin", "decimal", "Duel : marge de doute |Δ|", 0.14,
       VIF,
       onglet=PERIPHERIQUES, groupe="Écoute fine", avance=True),

    # --------------------------------------------------------------- POSTE --
    _c("politique_generale", "choix", "Politique générale", AUTORISER, VIF,
       onglet=POSTE, groupe="Confidentialité",
       options=list(POLITIQUES_GENERALES),
       aide="Ce dont HÉRITE tout ce qui est resté sur « défaut » : autoriser "
            "laisse passer tel quel, proposer offre le feutre, imposer pose la "
            "question, confidentialiser rend le feutre obligatoire. "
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
    _c("presse_ecrire", "booleen", "Autoriser l'écriture au presse-papier",
       False, VIF, onglet=POSTE, groupe="Sources",
       aide="Prime sur le droit « ecrire_presse » de MCP/poste (Règle 3)."),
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

    _c("validations", "liste", "Qui valide, et comment", None, VIF,
       onglet=POSTE, groupe="Validation",
       aide="Deux axes — demandeur × origine — et quatre modes."),
    _c("confirm_actions", "booleen", "Confirmer les actions", True, VIF,
       onglet=POSTE, groupe="Validation"),

    _c("fichiers_entrants", "choix", "Fichiers produits par le modèle",
       "proposer", VIF, onglet=POSTE, groupe="Fichiers",
       options=["workspace", "proposer", "imposer"]),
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

# Défauts structurés — trop imbriqués pour tenir dans `defaut`.
PRESSE_DEFAUT = {
    "texte":   {"ramassage": DERNIER, "mode": DEFAUT},
    "image":   {"ramassage": DERNIER, "mode": DEFAUT},
    # Un fichier copié ne part pas tout seul : on ne sait pas ce qu'il contient.
    "fichier": {"ramassage": JAMAIS,  "mode": DEFAUT},
}
VALIDATIONS_DEFAUT = {
    # Une capture sort une IMAGE du poste : on la regarde avant. Pour les deux
    # demandeurs, et c'est le seul défaut qui ne soit pas « auto ».
    "llm":  {o: (ECRAN if o == "capture" else AUTO) for o in ORIGINES},
    "auto": {"capture": ECRAN, "presse": AUTO},
}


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
        if champ["type"] == "booleen":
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
        if champ and champ["type"] in ("chemin", "dossier") and \
                isinstance(v, str) and v:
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
    for f in faits:
        logger.info("⚙️  Migration : %s", f)
    if erreurs:
        raise ConfigIllisible(f"{chemin} : " + " ; ".join(erreurs))
    return Config(arbre, racine=racine)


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
    "verifier",
    "MODES_CONFIDENTIALITE", "RAMASSAGES", "POLITIQUES_GENERALES", "CRANS",
    "ABSOLUE", "DIT_POLITIQUE", "VALEURS_MIGREES",
    "MODES_VALIDATION", "DEMANDEURS", "ORIGINES", "ORIGINES_PAR_DEMANDEUR",
    "PRESSE_DEFAUT", "VALIDATIONS_DEFAUT", "DROITS_POSTE",
    "DESACTIVE", "DEFAUT", "CONFIDENTIALISER", "IMPOSER", "PROPOSER",
    "AUTORISER", "JAMAIS", "DERNIER", "CUMUL",
    "AUTO", "AUTO_VOCAL", "ECRAN", "VOCAL",
]
