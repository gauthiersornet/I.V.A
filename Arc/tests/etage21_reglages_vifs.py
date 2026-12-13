#!/usr/bin/env python3
"""
Acceptation des RÉGLAGES À CHAUD et de la parole rendue — étage 21.

Deux sujets, liés par la même faute : quelque chose changeait à l'écran sans
rien changer dans la session, et rien ne le disait.

  • Les réglages. Sur les quarante-sept que l'interface expose, cinq
    seulement atteignaient la session en cours ; les autres attendaient le
    prochain démarrage sans que personne ne l'annonce. Deux réglages voisins
    à l'écran se comportaient donc différemment, et il fallait lire le code
    pour savoir lequel. La table des régimes tranche pour chacun, et le banc
    la vérifie EXHAUSTIVE : un réglage ajouté sans régime déclaré fait
    échouer ce fichier.

  • La parole. La réponse qui CLÔT un enchaînement d'appels n'était lue par
    personne : la boucle d'écoute lit la réponse du tour, or celle-ci arrive
    plus tard, produite par l'interface. La sourdine posée à l'entrée de la
    chaîne l'avalait, et l'utilisateur voyait s'afficher « la capture a bien
    été reçue » sans jamais l'entendre. Mesuré sur session réelle le 7 août
    2026.

  • Et sa contrepartie : ce que l'utilisateur DIT n'apparaissait pas non plus
    avec le cerveau Copilot — sa ligne « 🤖 Copilot reçoit » part d'un
    journal que le fil n'écoutait pas. Des réponses en face de questions
    invisibles.

    python tests/etage21_reglages_vifs.py
"""

import dataclasses
import inspect
import logging
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice_agent as va
import voice_agent_gui as vag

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
print("— Chaque réglage de l'interface a un régime, et un seul —")
champs = set(vag.CHAMPS_INTERFACE)
sans_regime = sorted(champs - set(va.REGIMES_REGLAGE))
cas("aucun réglage n'est laissé sans régime", not sans_regime,
    detail=str(sans_regime))
orphelins = sorted(set(va.REGIMES_REGLAGE) - champs)
cas("aucun régime ne désigne un réglage qui n'existe plus", not orphelins,
    detail=str(orphelins))
cas("les régimes se limitent aux trois connus",
    set(va.REGIMES_REGLAGE.values()) <= {va.VIF, va.RECONNEXION, va.REDEMARRAGE})
egal("un réglage inconnu retombe sur le plus prudent",
     va.regime("champ_qui_nexiste_pas"), va.REDEMARRAGE)
cas("tous les champs existent sur la configuration",
    all(hasattr(va.Config(), c) for c in va.REGIMES_REGLAGE),
    detail=str([c for c in va.REGIMES_REGLAGE if not hasattr(va.Config(), c)]))
cas("un modèle ou un périphérique n'est jamais dit « vif »",
    all(va.regime(c) != va.VIF for c in
        ("whisper_path", "tts_engine", "input_device", "output_device")),
    detail="promettre l'effet immédiat à un modèle chargé serait mentir")


# ----------------------------------------------------------------------------
print("\n— Le moteur applique, et re-dérive ce qu'il avait recopié —")

def moteur():
    """Un VoiceAgent réduit à ce que `appliquer_reglages` touche."""
    a = va.VoiceAgent.__new__(va.VoiceAgent)
    a.cfg = va.Config()
    a.stt = type("S", (), {"beam_size": 5})()
    a.conv_log = None
    a._permission_cb_brut = lambda outil, detail: True
    a._permission_cb = a._permission_cb_brut
    a.presse_active = a.presse_image = a.presse_ecriture = True
    return a


a = moteur()
egal("un réglage vif est appliqué",
     a.appliquer_reglages({"capture_mode": "ecran"}), ["capture_mode"])
egal("… et il est bien dans la config", a.cfg.capture_mode, "ecran")
egal("une valeur identique ne compte pas pour un changement",
     a.appliquer_reglages({"capture_mode": "ecran"}), [])
egal("un réglage NON vif est ignoré",
     a.appliquer_reglages({"whisper_path": "ailleurs"}), [])
egal("… et n'est surtout pas écrit dans la config en cours",
     a.cfg.whisper_path != "ailleurs", True)
egal("un champ inconnu ne casse rien",
     a.appliquer_reglages({"pas_un_champ": 1}), [])

a = moteur()
bouges = a.appliquer_reglages({"presse_arbitrage_image": "interdire"})
cas("« interdire » ferme l'interrupteur du type", not a.cfg.presse_lire_image)
cas("… jusque dans l'attribut que lisent les boutons de session",
    a.presse_image is False,
    detail="sinon l'interdit est affiché et sans effet")
cas("… et le changement dérivé est rapporté",
    "presse_lire_image" in bouges)

a = moteur()
a.appliquer_reglages({"confirm_actions": False})
egal("décocher la confirmation la coupe", a._permission_cb, None)
a.appliquer_reglages({"confirm_actions": True})
cas("… et la recocher la REND (la callback n'a pas été perdue)",
    a._permission_cb is not None)

a = moteur()
a.appliquer_reglages({"stt_beam_size": 3})
egal("la largeur de recherche atteint le moteur de transcription",
     a.stt.beam_size, 3)

a = moteur()
a.conv_log = object()
a.appliquer_reglages({"log_conversations": False})
egal("couper le journal est immédiat", a.conv_log, None)

cas("la table des régimes est ce qui décide, pas une liste parallèle",
    "regime(champ) != VIF" in inspect.getsource(va.VoiceAgent.appliquer_reglages))


# ----------------------------------------------------------------------------
print("\n— L'interface relit tout, et compare au dernier état LU —")
src = inspect.getsource(vag.VoiceAgentGUI._apply_live)
cas("elle compare à ce qu'elle a lu, pas à la config du moteur",
    "_reglages_vus" in src,
    detail="comparer à la config annulerait les bascules de session")
cas("… et le dit quand ça ne s'applique pas tout de suite",
    "RECONNEXION" in src and "REDEMARRAGE" in src)
cas("la relecture parcourt la MÊME table que la sauvegarde",
    "CHAMPS_INTERFACE" in inspect.getsource(vag.VoiceAgentGUI._lire_reglages))
cas("un battement périodique existe (tous les widgets ne se tracent pas)",
    vag.VoiceAgentGUI.PERIODE_VIFS_MS > 0
    and "after" in inspect.getsource(vag.VoiceAgentGUI._battre_vifs))
manque = [c for c in vag.CHAMPS_INTERFACE
          if va.regime(c) == va.VIF and c not in vag.VoiceAgentGUI.LIVE_FIELDS]
cas("tout réglage vif est listé comme tel par l'interface", not manque,
    detail=str(manque))


# ----------------------------------------------------------------------------
print("\n— La réponse qui clôt une chaîne d'appels est PRONONCÉE —")
cas("un tour d'appels rapporte le brut, les phrases ET le nombre d'appels",
    vag.TourMcp._fields == ("brut", "phrases", "appels"),
    detail=str(vag.TourMcp._fields))
egal("le tour vide ne compte aucun appel", vag.TOUR_MCP_VIDE.appels, 0)
src = inspect.getsource(vag.VoiceAgentGUI._traiter_appels_mcp)
cas("la sourdine n'est plus posée à l'entrée de la chaîne",
    "_sourdine(True)" not in src,
    detail="posée d'entrée, elle avalait aussi les tours sans le moindre appel")
cas("elle est posée au premier tour qui porte vraiment un appel",
    "_sourdine(True)" in inspect.getsource(vag.VoiceAgentGUI._traiter_un_tour_mcp))
cas("elle n'est rendue que si elle a été posée",
    "if self._muet_avant_chaine is not None" in src)
cas("la réponse finale est énoncée APRÈS l'avoir rendue",
    src.index("_sourdine(self._muet_avant_chaine)")
    < src.index("_enoncer_fin_de_chaine"))
cas("« plus d'appel » arrête la chaîne, distinctement d'un échec",
    "if not resultat.appels" in src)
cas("le moteur sait énoncer hors boucle", hasattr(va.VoiceAgent, "enoncer"))
cas("… avec le barge-in, pas en bloc",
    "_speak_with_bargein" in inspect.getsource(va.VoiceAgent.enoncer),
    detail="une réponse longue arrivant après un travail silencieux est "
           "précisément celle qu'on veut pouvoir couper")
cas("… et sans rien dire si la sortie audio est coupée",
    "tts_silent" in inspect.getsource(va.VoiceAgent.enoncer))


# ----------------------------------------------------------------------------
print("\n— Ce que l'utilisateur dit s'affiche, quel que soit le cerveau —")
cas("le fil écoute le journal de Copilot",
    "copilot_playwright" in vag.LOGGERS_SUIVIS,
    detail="c'est de là que part « 🤖 Copilot reçoit »")
cas("… et celui du moteur", "voice_agent" in vag.LOGGERS_SUIVIS)
cas("la racine n'est PAS branchée", "" not in vag.LOGGERS_SUIVIS,
    detail="elle ramènerait Playwright et HTTP — un fil noyé ne se lit plus")
src = inspect.getsource(vag.VoiceAgentGUI.__init__)
cas("tous les journaux suivis reçoivent le collecteur",
    "for nom in LOGGERS_SUIVIS" in src)

# CE QU'ON AFFICHE EST LA TRANSCRIPTION, PAS LE PROMPT. Pris sur le journal
# du cerveau, le texte arrivait enrichi : consigne d'ouverture au premier
# tour, préambule des pièces jointes, note du différentiel. On lisait plusieurs
# écrans de prompt à la place de sa propre phrase.
src = inspect.getsource(vag.VoiceAgentGUI._handle)
cas("le journal du cerveau ne sert plus qu'à passer en réflexion",
    "_chat_append_utilisateur" not in src,
    detail="ce que le cerveau reçoit contient la consigne d'ouverture et les "
           "pièces jointes — l'utilisateur n'a pas dit tout ça")
src = inspect.getsource(vag.VoiceAgentGUI._router_parole)
cas("la phrase s'affiche à la TRANSCRIPTION, avant enrichissement",
    "_chat_append_utilisateur" in src)
cas("… et avant que le routage ne puisse la détourner",
    src.index("_chat_append_utilisateur") < src.index("_sortie_detournee"),
    detail="un tour réglé localement reste un tour que l'utilisateur a dit")

src = inspect.getsource(vag.VoiceAgentGUI._chat_append_utilisateur)
cas("seule la frappe arme l'écho attendu", "if tape else None" in src,
    detail="sinon un « oui » dit deux fois de suite perd sa seconde occurrence")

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
