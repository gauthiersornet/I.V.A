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
"""Whisper — qu'est-ce qui a été dit ?

`faster-whisper`, en local. Le modèle est un DOSSIER réglé dans l'onglet
Périphériques ; s'il manque, on le dit et l'on ne télécharge rien : un poste
de soin n'installe pas un demi-gigaoctet parce qu'une application en avait
besoin.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Optional

from core.voix import moteurs as mt

logger = logging.getLogger("core.voix.moteurs.transcription")


DEFAUT = "models/whisper-fast-base"

# ============================================================================
# LA FENÊTRE AJUSTÉE — mesurée le 2026-09-29, réglage `stt_fenetre_ajustee`.
# ============================================================================
# Whisper encode TOUJOURS une fenêtre de 30 s, quelle que soit la durée du
# son : le reste est rempli, et l'encodeur calcule aussi sur le remplissage.
# Mesuré sur ce poste (int8, processeur), l'encodeur seul :
#
#     fenêtre      small     base
#       30 s      1,39 s    0,47 s
#       10 s      0,31 s    0,09 s
#        6 s      0,17 s    0,06 s
#
# Une phrase de cinq secondes paie donc trente secondes d'encodeur. Le moteur
# accepte une fenêtre plus courte — l'attention partage ses poids entre les
# positions — mais `transcribe(chunk_length=…)` n'y change RIEN (mesuré : même
# temps à 6, 10, 15 et 30 s). Il faut conduire l'encodeur et le décodeur
# soi-même, et c'est ce que fait `_passage_ajuste`.
#
# ⚠ SEULE, LA FENÊTRE AJUSTÉE BOUCLE. Sur 12 phrases et 164 mots, small :
#
#     fenêtre de 30 s                      7 mots faux   0 boucle   1,66 s
#     fenêtre ajustée, sans rien          48             3          0,50 s
#     … avec anti-répétition               7             0          0,46 s
#     … avec une borne tirée de la durée  10             0          0,38 s
#     … avec un modèle éclaireur          30             0          0,93 s
#
# Une « boucle » : le décodeur ne trouve pas la fin et réécrit la phrase. Le
# silence laissé après la parole aide (base tient dès une seconde), il ne
# suffit pas (small boucle encore à deux). L'anti-répétition règle les deux.
#
# ⚠ CES CHIFFRES VIENNENT D'UNE VOIX DE SYNTHÈSE. `config.py` le dit du
# faisceau et cela vaut ici : « j'ai mesuré d'abord sur le cas facile ». D'où
# le repli, plus bas, et un réglage DÉCOCHÉ par défaut tant qu'une vraie voix
# ne l'a pas confirmé.

# ⚠ UN MOT SEUL DANS UNE FENÊTRE À SA TAILLE FAIT INVENTER LE MODÈLE. Mesuré
# avec le vrai moteur : « Oui. » rendait « with with with », « Non. » rendait
# « I know I know » — en anglais, langue pourtant fixée, et avec un score qui
# passait tous les seuils. Pour un agent qui pose des questions à la voix,
# c'est le pire endroit où se tromper. D'où un PLANCHER.
#
# Balayé sur 12 mots courts et 10 phrases, chacun en son propre puis difficile
# (−22 dB et bruit). Réponses courtes fausses / mots faux des phrases / temps
# d'un passage sur une phrase :
#
#     plancher  marge        small                    base
#       30 s      —     8 / 28 / 1,96 s         8 / 65 / 0,63 s
#        0 s     1 s   16 / 32 / 0,59 s        16 / 85 / 0,20 s
#        6 s     1 s    8 / 32 / 0,62 s        11 / 85 / 0,21 s
#        8 s     1 s    7 / 32 / 0,70 s        10 / 61 / 0,22 s
#        8 s     2 s    7 / 38 / 0,66 s         9 / 62 / 0,23 s
#       10 s     1 s    7 / 33 / 0,74 s         9 / 68 / 0,24 s
#
# Une seconde de marge : deux font MOINS bien sur le son difficile (38 contre
# 32), et coûtent davantage. Huit secondes suffisaient à small et à base —
# mais PAS AU TURBO, dont l'encodeur est celui du grand modèle. Ses réponses
# courtes fausses, sur 24, et le temps d'une réponse :
#
#     plancher      8 s     10 s     12 s     15 s     30 s
#     fausses       15        6        6        6        4
#     temps       1,18 s   1,70 s   1,96 s   2,45 s   5,97 s
#
# DIX SECONDES, donc, pour tous : le turbo en a besoin, et small comme base
# n'y perdent que quatre centièmes. Un plancher par modèle serait un réglage
# de plus à tenir juste, pour un gain qu'on ne mesure pas.
#
# Ce que cela rend possible : le turbo en fenêtre ajustée met le temps que
# small mettait en passage ordinaire (1,5 s contre 1,8 s sur une phrase), pour
# moins de mots faux (21 contre 28 sur 168). C'était la raison de préférer
# small — la réactivité — et elle tombe.

#: Le remplissage laissé après le son, en trames de 10 ms — une seconde.
MARGE_TRAMES = 100
#: La fenêtre ne descend pas sous ce plancher — dix secondes. Le reste est
#: rempli, comme Whisper remplit jusqu'à trente.
FENETRE_MIN_TRAMES = 1000
#: Au-delà, le passage ordinaire : il sait glisser de fenêtre en fenêtre, et
#: le gain d'une fenêtre ajustée s'éteint de lui-même en approchant 30 s.
AJUSTE_MAX_S = 25.0
#: Interdit de réécrire une suite de trois jetons déjà écrite.
ANTI_REPETITION = 3
# LES SEUILS DU PASSAGE ORDINAIRE, repris TELS QUELS de faster-whisper : ce
# sont eux qui disent « douteux » là-bas, et un second jeu de seuils ferait
# deux définitions du doute pour un seul moteur.
SEUIL_COMPRESSION = 2.4
SEUIL_LOGPROB = -1.0
SEUIL_SANS_PAROLE = 0.6

# LA CHUTE EN FIN DE PHRASE — voir `Whisper._chute`.
#: Combien de jetons font « la fin ».
QUEUE_JETONS = 4
#: Combien il en faut AVANT, pour qu'il y ait un reste à quoi la comparer.
CORPS_MIN = 3


def dossier_du_modele(cfg) -> Path:
    """Le DOSSIER à ouvrir, résolu et vérifié. Lève s'il n'est pas là.

    Deux fautes tenaient dans la ligne qu'elle remplace, et elles se
    rejoignaient sur le même dégât : **charger un autre modèle que celui que
    l'écran affiche.**

    ① **Le chemin se résolvait contre le RÉPERTOIRE COURANT.** `models/
    whisper-fast-turbo` est relatif ; `Path(...).is_dir()` et `WhisperModel(...)`
    le cherchent donc là d'où l'on a lancé le programme, pas là où
    l'installation se trouve. Lancé depuis le dépôt, cela tombait juste par
    coïncidence. Depuis un raccourci — « Démarrer dans » vaut ce qu'il veut — ou
    depuis un exécutable posé ailleurs, cela ne désigne plus rien. Toute la
    configuration se résout contre la racine (`Config.chemin_absolu`, § 11.2) ;
    ce chargeur était le seul à ne pas le faire.

    ② **Un dossier introuvable ne devenait une erreur que HORS LIGNE.** La case
    décochée, la chaîne partait telle quelle à `WhisperModel`, qui n'y voit pas
    un chemin manquant mais un IDENTIFIANT DE DÉPÔT : il serait allé chercher au
    loin quelque chose portant à peu près ce nom. L'écran aurait affiché
    `models/whisper-fast-turbo`, le journal aussi, et un tout autre modèle
    aurait transcrit. « Travailler hors ligne » veut dire « ne télécharge rien »
    — jamais « accepte de charger autre chose ». La garde ne dépend donc plus
    d'elle.

    Ce que cela retire : désigner un modèle par son identifiant HuggingFace
    plutôt que par un dossier. Personne ne le faisait — la liste déroulante ne
    propose que des dossiers posés, et le défaut en est un.
    """
    brut = str(cfg.lire("core.whisper_path", DEFAUT) or DEFAUT)
    dossier = cfg.chemin_absolu("core.whisper_path") if hasattr(
        cfg, "chemin_absolu") else None
    dossier = Path(dossier) if dossier else Path(brut)
    if not dossier.is_dir():
        raise FileNotFoundError(
            f"le modèle Whisper est absent de « {dossier} » (réglé : "
            f"« {brut} »). Il se pose à la main : rien n'est téléchargé en "
            "silence, et rien d'autre n'est chargé à sa place.")
    return dossier


class Whisper(mt.Transcription):
    nom = "faster-whisper"

    # DÉCLARÉ SUR LA CLASSE, pas seulement dans `__init__`. Un avertissement
    # dit une fois est du confort ; il ne doit pas pouvoir casser une
    # transcription. Or un moteur se construit aussi sans son constructeur —
    # `object.__new__` dans les bancs, qui ne posent QUE ce que le constructeur
    # pose — et un attribut d'instance tout neuf y lève un `AttributeError`
    # dans `transcrire`, c'est-à-dire sur le chemin le plus chaud du produit.
    # Le défaut de classe rend le drapeau vrai partout, et `__init__` le
    # repose pour que chaque moteur ait le sien.
    _dit_chute_inerte = False

    def __init__(self, cfg, journal: Optional[logging.Logger] = None):
        from faster_whisper import WhisperModel
        self.journal = journal or logger
        dossier = dossier_du_modele(cfg)
        chemin = str(dossier)
        materiel, calcul = _materiel()
        self.model = WhisperModel(chemin, device=materiel, compute_type=calcul)
        self.langue = str(cfg.lire("core.language", "fr") or "fr")
        # LE FAISCEAU EST LE SIEN, et rien ne l'écrase. J'avais écrit l'inverse
        # exact de l'archive : « faisceau 1 au fil de l'eau, la latence prime ».
        #
        # Les deux réglages ne diffèrent pas par gourmandise mais par OÙ PASSE
        # LA LATENCE. Sans carte, le décodage est le goulot : on découpe la
        # parole en phrases et on décode pendant que l'utilisateur parle encore
        # — le temps de calcul se cache derrière la parole, et **comme il est
        # caché, on peut se payer un beam LARGE**, donc une transcription plus
        # juste. Le profil de l'archive dit `streaming: True, beam: 5` sur CPU
        # et `False, 1` avec une carte : le contraire de ce que je forçais.
        #
        # Cocher « décoder au fil de la parole » — ce qu'il FAUT faire sur ce
        # poste — rabattait donc le faisceau à 1 et perdait la précision que
        # l'archive déclare gratuite. Et cela écrasait en silence le réglage
        # voisin : on posait 5, on ne l'obtenait jamais (invariant 8).
        #
        # ET IL SE RELIT À CHAQUE PHRASE, parce qu'il est déclaré « vif ».
        # Recopié ici, il gardait celui du jour où la session s'est ouverte :
        # l'écran promettait « s'applique tout de suite », le réglage se posait,
        # se sauvegardait — et le décodage continuait au faisceau du démarrage.
        # C'est gratuit : `beam_size` est un paramètre de `transcribe()`, pas du
        # chargement du modèle. (La LANGUE, elle, est bien recopiée : Kokoro
        # charge son gabarit avec, d'où son régime « redémarrage ».)
        self.cfg = cfg
        # Ce que la fenêtre ajustée réemploie d'un passage à l'autre, et le
        # compte de ce qui s'est réellement passé (voir `transcrire`).
        self._tokenizer = None
        self._supprimes = None
        self.passages = {"ajuste": 0, "repli": 0, "ordinaire": 0}
        # Le doute du décodeur sur la fin de la DERNIÈRE phrase transcrite.
        self.derniere_chute: Optional[float] = None
        # Dit une seule fois qu'un réglage de chute ne peut pas agir.
        self._dit_chute_inerte = False
        # LE CHEMIN ENTIER, PAS LE NOM DU DOSSIER. « whisper-fast-turbo » ne
        # prouve rien : il y en a un dans l'installation, un autre à côté de
        # l'exécutable, un troisième dans un cache. Quand on cherche pourquoi la
        # transcription n'est pas celle qu'on attend, la seule ligne utile est
        # celle qui dit QUEL dossier a été ouvert.
        self.journal.info("🎧 Whisper chargé (%s, %s, faisceau %d)",
                          dossier, calcul, self.faisceau)

    @property
    def faisceau(self) -> int:
        """Relu à CHAQUE phrase — le réglage est déclaré « vif » (§ 6.3)."""
        try:
            return max(1, int(self.cfg.lire("core.stt_beam_size", 5) or 5))
        except (TypeError, ValueError):
            return 5

    @property
    def fenetre_ajustee(self) -> bool:
        """Relu à CHAQUE phrase — le réglage est déclaré « vif »."""
        v = self.cfg.lire("core.stt_fenetre_ajustee", False)
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "vrai", "oui", "on")
        return bool(v)

    def transcrire(self, audio, amorce: str = "") -> str:
        """La fenêtre ajustée si elle est réglée ET sûre d'elle ; sinon le
        passage ordinaire, qui reste le seul juge en cas de doute.

        `passages` compte ce qui s'est réellement passé : un repli qui
        deviendrait la règle ferait payer DEUX passages par phrase, et rien
        d'autre que ce compte ne le montrerait.

        `derniere_chute` est remise à `None` AVANT tout : elle décrit CE
        passage, et celle du précédent ne doit pas déteindre sur un texte
        qu'on n'a pas mesuré.
        """
        self.derniere_chute = None
        # LE DIRE UNE FOIS PAR SÉANCE, et seulement si les deux réglages se
        # contredisent. Le taire laissait croire à un indice actif ; le dire à
        # chaque phrase noierait le journal sous la même ligne.
        if not self._dit_chute_inerte and self.chute_inerte:
            self._dit_chute_inerte = True
            self.journal.warning(
                "🎧 « chute de fin de phrase » est réglée, mais la fenêtre "
                "ajustée est décochée : la chute n'est jamais calculée, et cet "
                "indice d'inachèvement ne peut pas agir. Coche « Décoder sur "
                "une fenêtre à la mesure du son », ou mets la chute à zéro "
                "pour ne pas la croire active.")
        if self.fenetre_ajustee:
            try:
                texte = self._passage_ajuste(audio, amorce)
            except Exception as e:                            # noqa: BLE001
                # UN DÉFAUT ICI NE FAIT PAS PERDRE UNE PAROLE. Ce chemin
                # conduit le moteur par ses entrailles ; le jour où
                # faster-whisper les déplace, on transcrit comme avant.
                self.journal.warning("🎧 fenêtre ajustée indisponible (%s) — "
                                     "passage ordinaire", e)
                texte = None
            if texte is not None:
                self.passages["ajuste"] += 1
                return texte
            self.passages["repli"] += 1
        else:
            self.passages["ordinaire"] += 1
        return self._passage_ordinaire(audio, amorce)

    def _jetons(self):
        if self._tokenizer is None:
            from faster_whisper.tokenizer import Tokenizer
            self._tokenizer = Tokenizer(
                self.model.hf_tokenizer, self.model.model.is_multilingual,
                task="transcribe", language=self.langue)
        return self._tokenizer

    def _passage_ajuste(self, audio, amorce: str = "") -> Optional[str]:
        """Un passage dont la fenêtre est à la mesure du son. Rend le texte,
        `""` si personne n'a parlé, ou `None` : « je ne me prononce pas ».

        `None` envoie au passage ordinaire. On le rend dès que quelque chose
        sort du cas mesuré — son trop long, texte qui se répète, score bas,
        rien d'écrit sur un son où la détection a vu de la parole. **Un doute
        coûte un second passage ; une phrase inventée coûte un tour de
        conversation.**

        Le filtre de parole est LE MÊME que celui du passage ordinaire
        (`vad_filter=True`, 300 ms) : c'est lui qui fait qu'une toux ressort
        vide, et la zone grise de l'écouteur compte là-dessus.
        """
        import numpy as np
        from faster_whisper.audio import pad_or_trim
        from faster_whisper.transcribe import (get_compression_ratio,
                                               get_suppressed_tokens)
        from faster_whisper.vad import (VadOptions, collect_chunks,
                                        get_speech_timestamps)

        son = np.asarray(audio, dtype="float32").reshape(-1)
        if not len(son):
            return ""
        zones = get_speech_timestamps(
            son, VadOptions(min_silence_duration_ms=300))
        if not zones:
            return ""
        morceaux = collect_chunks(son, zones)
        if isinstance(morceaux, tuple):      # (sons, repères) depuis la 1.1
            morceaux = morceaux[0]
        parole = (np.concatenate(morceaux, axis=0)
                  if isinstance(morceaux, (list, tuple)) else morceaux)
        if len(parole) / mt.SR > AJUSTE_MAX_S:
            return None

        extracteur = self.model.feature_extractor
        traits = extracteur(parole)
        # PAIRE, parce que la seconde convolution avance de deux en deux ; et
        # jamais au-delà de ce que le modèle connaît.
        trames = min(int(extracteur.nb_max_frames),
                     max(FENETRE_MIN_TRAMES,
                         int(math.ceil((traits.shape[-1] + MARGE_TRAMES) / 2)
                             * 2)))
        fenetre = pad_or_trim(traits[..., :trames], trames)

        jetons = self._jetons()
        if self._supprimes is None:
            self._supprimes = get_suppressed_tokens(jetons, [-1])
        precedents = (jetons.encode(" " + amorce.strip())
                      if (amorce or "").strip() else [])
        invite = self.model.get_prompt(jetons, precedents,
                                       without_timestamps=True)
        encode = self.model.encode(fenetre)
        rendu = self.model.model.generate(
            encode, [invite],
            beam_size=self.faisceau, patience=1, length_penalty=1,
            max_length=self.model.max_length,
            no_repeat_ngram_size=ANTI_REPETITION,
            suppress_blank=True, suppress_tokens=self._supprimes,
            return_scores=True, return_no_speech_prob=True)[0]
        ids = rendu.sequences_ids[0]
        texte = jetons.decode([i for i in ids if i < jetons.eot]).strip()
        # Le même calcul que `generate_with_fallback` : le score rendu est
        # une moyenne par jeton, la fin de texte comptée en plus.
        moyenne = rendu.scores[0] * len(ids) / (len(ids) + 1)

        motif = ""
        if not texte:
            motif = "rien d'écrit sur un son où la détection voit de la parole"
        elif moyenne < SEUIL_LOGPROB:
            motif = f"score {moyenne:.2f} sous {SEUIL_LOGPROB}"
            if rendu.no_speech_prob > SEUIL_SANS_PAROLE:
                motif += f", et « pas de parole » à {rendu.no_speech_prob:.2f}"
        elif get_compression_ratio(texte) > SEUIL_COMPRESSION:
            motif = "le texte se répète"
        if motif:
            self.journal.info("🎧 fenêtre ajustée : %s — passage ordinaire",
                              motif)
            return None
        self.derniere_chute = self._chute(
            encode, [i for i in ids if i < jetons.eot], texte,
            min(int(traits.shape[-1]), trames))
        return texte

    @property
    def chute_demandee(self) -> bool:
        """L'indice des tokens faibles est-il réglé ? Zéro l'éteint, et l'on
        ne paie alors pas l'alignement. Relu à chaque phrase."""
        try:
            return float(self.cfg.lire("core.chute_fin_de_phrase",
                                       mt.CHUTE_DEFAUT) or 0.0) > 0.0
        except (TypeError, ValueError):
            return False

    @property
    def chute_inerte(self) -> bool:
        """Le réglage de chute est-il RÉGLÉ SANS POUVOIR AGIR ? — relevé le
        2026-12-15, sur la première séance mesurée.

        `chute_fin_de_phrase` vaut 0,5 sur ce poste, et l'écran le présente
        comme le deuxième des trois indices d'inachèvement. Or la chute ne se
        calcule que dans `_passage_ajuste`, derrière `stt_fenetre_ajustee` —
        décochée. `derniere_chute` reste donc `None` à chaque phrase, et cet
        indice-là n'a **jamais tranché une seule fois**.

        C'est le défaut que ce code a déjà nommé deux fois ailleurs :
        « déclaré ⇒ collecté » était vrai, « collecté ⇒ LU » ne l'était pas.

        **On ne le corrige pas en calculant la chute sur le passage
        ordinaire.** Ce serait un alignement de plus à chaque phrase — 124 ms
        mesurées — payé par tout le monde pour un indice dont on n'a jamais vu
        un seul verdict. On le corrige en le DISANT, une fois, quand les deux
        réglages se contredisent : c'est ce que l'appelant fait de cette
        propriété.
        """
        try:
            regle = float(self.cfg.lire("core.chute_fin_de_phrase",
                                        mt.CHUTE_DEFAUT) or 0.0)
        except (TypeError, ValueError):
            return False
        return regle > 0.0 and not self.fenetre_ajustee

    def _chute(self, encode, ids, texte: str, trames: int) -> Optional[float]:
        """De combien la FIN de la phrase perd en probabilité. `None` = on ne
        sait pas.

        **C'est l'indice des tokens faibles**, prévu de longue date
        (`docs/flux_des_chunks.md`, seuil « à mesurer ») et jamais posé.
        Quelqu'un qui s'arrête au milieu d'un groupe de mots laisse une fin
        que le décodeur écrit sans y croire. Mesuré : « …du document que »
        est rendu « …du document qu'est. », et ses derniers jetons tombent à
        0,47 quand le reste de la phrase dépasse 0,95.

        **UNE CHUTE, PAS UN NIVEAU.** Un seuil absolu sur les derniers jetons
        retiendrait toute phrase dite dans le bruit, où RIEN n'est sûr. On
        mesure donc ce que la fin perd par rapport au reste — la médiane du
        corps moins le plus faible des quatre derniers jetons.

        Le faisceau ne rend pas ses scores par jeton (`return_logits_vocab`
        reste vide au-delà d'un faisceau de 1) : ils viennent de
        l'alignement, celui qui sert aux probabilités par mot. Mesuré,
        124 ms de plus par décodage.

        Trop courte pour avoir un « reste » — moins de sept jetons de mots —
        la phrase ne rend rien : un « oui » n'a pas de fin qui chute.

        Ne lève jamais : un indice qu'on n'a pas su lire ne vaut pas une
        parole perdue.
        """
        if not self.chute_demandee or not ids:
            return None
        try:
            aligne = self.model.model.align(
                encode, list(self._jetons().sot_sequence), [ids],
                [max(1, int(trames))])[0]
            probas = [float(p) for p in aligne.text_token_probs]
        except Exception as e:                                # noqa: BLE001
            self.journal.debug("🎧 chute de fin de phrase : %s", e)
            return None
        if len(probas) >= 2 and texte[-1:] in ".?!…":
            # La ponctuation que Whisper pose en fin ne dit rien de la PAROLE.
            probas = probas[:-1]
        if len(probas) < QUEUE_JETONS + CORPS_MIN:
            return None
        queue, corps = probas[-QUEUE_JETONS:], sorted(probas[:-QUEUE_JETONS])
        mediane = (corps[len(corps) // 2] if len(corps) % 2
                   else (corps[len(corps) // 2 - 1]
                         + corps[len(corps) // 2]) / 2.0)
        return max(0.0, mediane - min(queue))

    def _passage_ordinaire(self, audio, amorce: str = "") -> str:
        """Exactement l'appel de la version archivée, et rien de plus.

        J'avais coupé `vad_filter` et ajouté une normalisation de niveau, en
        expliquant que la seconde VAD jetait ce que la première avait retenu.
        Le raisonnement se tenait ; la PRÉMISSE était fausse. Whisper recevait
        du silence pour une tout autre raison — une trame empilée sans copie,
        sur un tampon que PortAudio réutilise — et l'archive, elle, marchait
        avec ce même `vad_filter=True` depuis toujours.

        **Règle retenue : là où l'archive marchait, on prend l'archive.** On ne
        s'en écarte qu'avec une mesure, jamais avec une explication.
        """
        segments, _info = self.model.transcribe(
            audio.astype("float32"), language=self.langue,
            beam_size=self.faisceau, vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=300),
            # Le contexte des segments précédents : sans lui, chaque morceau
            # est transcrit comme s'il commençait une phrase.
            initial_prompt=amorce or None)
        return " ".join(s.text.strip() for s in segments).strip()


def _materiel() -> tuple[str, str]:
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda", "float16"
    except Exception:                                         # noqa: BLE001
        pass
    return "cpu", "int8"


__all__ = ["Whisper"]
