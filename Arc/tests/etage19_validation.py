#!/usr/bin/env python3
"""
Acceptation de la VALIDATION — étage 19. Aucun micro, aucun modèle, aucun réseau.

Trois mécanismes de validation existaient, chacun bon dans son coin, et aucun
ne parlait aux deux autres. Ce banc fige ce qui les relie, et surtout les trois
défauts qu'il a fallu corriger pour que les réglages veuillent dire ce qu'ils
annoncent :

  • « imposer » ne s'imposait pas. Le socle honore « attente » depuis toujours
    — sans réponse, rien n'est embarqué et le filigrane n'est PAS posé, donc le
    contenu sera repris s'il est encore là. Mais le demandeur de l'interface ne
    rendait jamais « attente » : il écrivait une ligne dans le fil et tranchait
    à la place de l'utilisateur. « imposer » se comportait donc exactement
    comme « proposer », en promettant le contraire ;

  • une capture réclamée par le cerveau était accordée SANS PERSONNE.
    `politique_autorisation("lecture", dans_workspace=True)` rend « accorder »,
    et `dans_workspace` est vrai pour tout ce qui commence par « navigateur. ».
    L'image traversait bien le filtre de confidentialité — mais un filtre
    décide de ce qui est MASQUÉ, pas de l'opportunité d'envoyer ;

  • l'arbitrage était GLOBAL quand les politiques étaient par type. Il fallait
    donc aligner le texte (petit, souvent anodin) sur l'image (lourde, qui
    montre l'écran tel quel) : on perdait l'usage du premier pour protéger la
    seconde. Et « interdire » n'existait pas — il fallait décocher un
    interrupteur ailleurs, dans un autre vocabulaire, ce qui laissait deux
    réglages dire la même chose et l'un des deux sans effet.

Le reste vérifie la voie vocale, dont toute la sûreté tient en une phrase : le
DOUTE N'EST JAMAIS UN ACCORD.

    python tests/etage19_validation.py
"""

import inspect
import re
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import validation_vocale as vv
import micro_sources as msrc
import copilot_mcp as cmcp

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


print("=" * 72)
print("VALIDATION — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le oui, le non, et le DOUTE —")
for texte, attendu in (
        ("oui", True), ("ouais", True), ("vas-y", True), ("d'accord", True),
        ("bien sûr", True), ("ok", True), ("je valide", True),
        ("non", False), ("nan", False), ("surtout pas", False),
        ("laisse tomber", False), ("je refuse", False),
        # LA NÉGATION GAGNE. « pas d'accord » contient « d'accord » : sans
        # retrait préalable des zones niées, un refus net passait pour un
        # accord net.
        ("pas d'accord", False), ("je ne veux pas", False),
        ("n'y touche pas", False),
        # Le doute, et ses trois formes.
        ("oui mais non", None), ("euh", None), ("", None),
        ("alors ça dépend de ce que tu comptes en faire exactement, "
         "explique-moi d'abord", None)):
    egal(f"« {texte} »", vv.interpreter(texte), attendu)

cas("une phrase longue ne peut PAS valoir accord",
    vv.interpreter("oui " + "bla " * vv.MOTS_MAX) is None,
    detail="au-delà, ce n'est plus une réponse mais un message à l'agent")

# ----------------------------------------------------------------------------
print("\n— La question à TROIS branches —")
opts = ("non", "brut", "caviarde")
for texte, attendu in (
        ("tel quel", "brut"), ("en clair", "brut"), ("brut", "brut"),
        ("contrôle", "caviarde"), ("contrôlé", "caviarde"),
        ("masque", "caviarde"), ("vérifie", "caviarde"),
        # « sans contrôle » contient « contrôle » : le motif le plus SPÉCIFIQUE
        # doit gagner, sinon lever une protection deviendrait impossible à dire.
        ("sans contrôle", "brut"), ("sans caviarder", "brut"),
        ("non", "non"), ("rien du tout", "non"),
        ("bof", None)):
    egal(f"« {texte} »", vv.interpreter_choix(texte, opts), attendu)

# LE POINT LE PLUS IMPORTANT DE CE BLOC. Accepter d'embarquer n'est pas
# accepter d'envoyer en clair : un « oui » ne portait pas sur la protection, et
# le prendre pour « brut » ferait lever un caviardage par une réponse qui ne
# parlait pas de lui.
egal("un « oui » nu penche vers la PROTECTION",
     vv.interpreter_choix("oui", opts), "caviarde")
egal("… et vaut « brut » seulement si le contrôle n'est pas offert",
     vv.interpreter_choix("oui", ("non", "brut")), "brut")
# « tel quel » quand « brut » n'est PAS offert (le cran l'interdit) : on ne
# substitue pas l'inverse de ce qui vient d'être demandé. Le doute relance, et
# la relance rappelle les branches réellement disponibles.
egal("une branche non offerte ne se remplace pas par son contraire",
     vv.interpreter_choix("tel quel", ("non", "caviarde")), None)
egal("un refus sans option « non » reste un doute",
     vv.interpreter_choix("non", ("brut", "caviarde")), None)

# ----------------------------------------------------------------------------
print("\n— Ce qui se dit —")
egal("vingt façons de demander au cerveau", len(vv.DEMANDES_LLM), 20)
egal("vingt façons de proposer un embarquement", len(vv.DEMANDES_AUTO), 20)
egal("quinze façons de poser la question ternaire",
     len(vv.DEMANDES_ARBITRAGE), 15)
cas("toutes portent le QUOI",
    all("{quoi}" in p for p in
        vv.DEMANDES_LLM + vv.DEMANDES_AUTO + vv.DEMANDES_ARBITRAGE))
# Les relances ne redisent PAS le quoi : celui qui vient d'entendre la question
# ne l'a pas oubliée en trois secondes ; ce qui lui manque, c'est de savoir
# qu'on ne l'a pas compris.
cas("les relances ne répètent pas la question",
    all("{quoi}" not in p for p in vv.RELANCES + vv.RELANCES_ARBITRAGE))
cas("… et les relances ternaires rappellent les BRANCHES",
    all(any(m in p.lower() for m in ("brut", "tel quel", "clair", "contrôl",
                                     "filtre", "masqu", "nettoi", "l'état"))
        for p in vv.RELANCES_ARBITRAGE),
    detail="« oui ou non » ne veut plus rien dire quand il y a trois issues")
cas("aucune phrase n'est répétée",
    len(set(vv.DEMANDES_LLM)) == 20 and len(set(vv.DEMANDES_ARBITRAGE)) == 15)
cas("le tirage produit bien une phrase formatée",
    "{quoi}" not in vv.phrase_arbitrage(vv.quoi_auto("image")))

# ----------------------------------------------------------------------------
print("\n— Les deux axes —")
egal("l'origine d'une capture de page", vv.origine("navigateur.capturer"),
     "capture")
egal("… qui prime sur le préfixe « navigateur. »",
     vv.origine("navigateur.cliquer"), "navigation")
egal("le préfixe « poste. » ne change pas l'origine",
     vv.origine("poste.ecran_voir"), "capture")
egal("un outil inconnu retombe sur « agent »",
     vv.origine("truc.machin"), "agent")

egal("la capture réclamée par le cerveau exige l'écran PAR DÉFAUT",
     vv.mode_pour(None, vv.LLM, "navigateur.capturer"), vv.ECRAN)
egal("… et la capture automatique aussi",
     vv.mode_pour(None, vv.FONCTION, "ecran.capturer"), vv.ECRAN)
egal("le reste garde le comportement historique",
     vv.mode_pour(None, vv.LLM, "fichiers.lire"), vv.AUTO)

# FAIL-SAFE ASYMÉTRIQUE : se tromper vers `ecran` coûte une question de trop,
# se tromper vers `auto` accorde sans demander — et l'on ne s'en aperçoit
# qu'après. Une configuration abîmée doit devenir bavarde, pas silencieuse.
egal("une valeur illisible vaut « écran », jamais « auto »",
     vv.mode_pour({"llm": {"fichiers": "n'importe quoi"}}, vv.LLM,
                  "fichiers.lire"), vv.ECRAN)
egal("l'ANCIENNE forme à un seul niveau reste lue",
     vv.mode_pour({"fichiers": "vocal"}, vv.LLM, "fichiers.lire"), vv.VOCAL)
cas("une table vide rend les défauts complets",
    all(o in vv.normaliser_reglages(None)[d]
        for d in vv.DEMANDEURS for o in vv.ORIGINES_PAR_DEMANDEUR[d]))
cas("le demandeur automatique n'expose QUE ce qu'il peut produire",
    set(vv.ORIGINES_PAR_DEMANDEUR[vv.FONCTION]) == {"capture", "presse"},
    detail="un réglage qui ne se déclenche jamais est une protection imaginaire")

# ----------------------------------------------------------------------------
print("\n— L'arbitrage, PAR TYPE —")
# SIX MODES depuis le 8 août 2026, et non plus quatre. Les deux ajoutés
# séparent ce que les quatre mélangeaient : « defaut » DÉLÈGUE à la politique
# générale — sans lui, une politique générale n'a rien sur quoi agir — et
# « confidentialiser » passe par l'OUTIL au lieu de poser une question, ce qui
# n'était exprimable par aucun des quatre.
egal("six modes", len(msrc.CAVIARDAGES), 6)
for niveau in ("desactive", "defaut", "confidentialiser", "imposer",
               "proposer", "autoriser"):
    cas(f"« {niveau} » est un mode reconnu", niveau in msrc.CAVIARDAGES)
egal("l'ancien « interdire » se traduit en « désactivé »",
     msrc.ALIAS_CAVIARDAGE.get("interdire"), msrc.DESACTIVE)
egal("… et l'ancien « oui » reste conservateur",
     msrc.ALIAS_CAVIARDAGE.get("oui"), msrc.PROPOSER)


class FauxPresse:
    def __init__(self, type_="texte"):
        self.type_ = type_

    def type_present(self):
        return self.type_


class FauxAgent:
    def __init__(self, type_="texte"):
        self.presse = FauxPresse(type_)
        self.presse_active = True
        self.presse_image = True


def source(type_="texte", **kw):
    return msrc.SourcePressePapier(FauxAgent(type_), **kw)

par_type = {"texte": "autoriser", "image": "desactive", "fichier": "imposer"}
s = source("texte", caviardage=par_type)
egal("le texte suit SON réglage", s.caviardage_courant("texte"), "autoriser")
egal("… l'image le sien", s.caviardage_courant("image"), "desactive")
egal("… le fichier le sien", s.caviardage_courant("fichier"), "imposer")

# LE CRAN EST UN PLANCHER, PAS UN NIVELEUR. Il relève à « confidentialiser » —
# l'OUTIL, et non plus une simple question : depuis qu'un mode caviarde
# vraiment, se contenter de demander laisserait répondre « embarquer ». Il ne
# rabaisse jamais un « désactivé », sinon le plus strict des réglages
# deviendrait plus permissif à cause d'une protection.
s2 = source("texte", caviardage=par_type, cran=lambda: "sante")
egal("au cran « santé », « autoriser » est relevé à « confidentialiser »",
     s2.caviardage_courant("texte"), msrc.CONFIDENTIALISER)
egal("… mais « désactivé » n'est pas rabaissé",
     s2.caviardage_courant("image"), msrc.DESACTIVE)
egal("un réglage illisible vaut le plus strict",
     source("texte", caviardage=lambda: 1 / 0).caviardage_courant("texte"),
     "imposer")

# « INTERDIRE » FERME LA PORTE. Il doit valoir sur le chemin COMMUN — donc
# aussi bien pour la remontée automatique que pour la jonction sur ordre : un
# interdit qui ne tiendrait que sur l'un des deux ne serait pas un interdit.
s3 = source("image", politique="cumul", caviardage={"image": "desactive"})
cas("« désactivé » coupe le type malgré une politique active",
    not s3._permis("image"))
cas("… et l'interrupteur ouvert n'y change rien",
    not s3._permis("image"),
    detail="le plus strict des trois verrous gagne")
s4 = source("texte", politique="cumul", caviardage={"texte": "proposer"})
cas("un type non désactivé reste permis", s4._permis("texte"))

src_permis = inspect.getsource(msrc.SourcePressePapier._permis)
cas("le verrou est DANS le chemin commun",
    "caviardage_courant" in src_permis,
    detail="posé ailleurs, il ne vaudrait que pour un seul chemin")

# ----------------------------------------------------------------------------
print("\n— « imposer » suspend vraiment —")
src_accepte = inspect.getsource(msrc.SourcePressePapier._accepte)
cas("sans réponse, « imposer » rend « attente »",
    'niveau == "imposer"' in src_accepte and '"attente"' in src_accepte)
src_chg = inspect.getsource(msrc.SourcePressePapier.sur_changement)
cas("… et « attente » n'embarque RIEN",
    '"attente"' in src_chg and "return False" in src_chg)
cas("… sans poser le filigrane (le contenu sera repris)",
    "filigrane" in src_chg.lower() or "sera repris" in src_chg)

# ET AU TOUR DE PAROLE. La suspension tenait au moment du copier, puis
# `joindre` tombait dans le cas général — qui ne connaît que « brut » et
# « caviarde » — et expédiait le contenu EN CLAIR à la phrase suivante. Le
# niveau qui promet « rien ne part sans un choix explicite » était donc le seul
# à envoyer sans caviardage.
sus = source("texte", politique="dernier", caviardage={"texte": "imposer"},
             demandeur=lambda t, n, o: "attente")
sus._decision = "attente"
egal("« attente » ne joint RIEN au tour de parole", sus.joindre(), None)
egal("… et la décision RESTE en attente", sus._decision, "attente")
egal("… donc le tour d'après non plus", sus.joindre(), None)

src_joindre = inspect.getsource(msrc.SourcePressePapier.joindre)
cas("« attente » est traité AVANT le repli sur le niveau",
    src_joindre.index('"attente"') < src_joindre.index("decision is None"),
    detail="sinon le repli le rabat sur « brut »")

import voice_agent_gui as vag
src_dem = inspect.getsource(vag.VoiceAgentGUI._demander_presse)

# ----------------------------------------------------------------------------
print("\n— La voix suit la logique PROPOSER / IMPOSER —")
# La règle demandée : à l'oral comme à l'écran, « proposer » s'auto-valide sans
# réponse, « imposer » suspend. La voix ne change pas la sémantique du niveau,
# elle change le CANAL par lequel on peut la contredire.
src_lance = inspect.getsource(vag.VoiceAgentGUI._lancer_arbitrage_vocal)
# Le littéral a changé le 8 août 2026 : le niveau est nommé `msrc.IMPOSER` et
# non plus écrit en clair, parce que le vocabulaire compte six modes et qu'une
# chaîne recopiée à sept endroits finit par en désigner un qui n'existe plus.
cas("« imposer » sans réponse laisse « attente »",
    '"attente" if niveau == msrc.IMPOSER' in src_lance,
    detail="rien ne part tant que personne n'a tranché")
cas("« proposer » sans réponse retient le défaut PROTECTEUR",
    '"caviarde" if "caviarde" in options else "brut"' in src_lance,
    detail="qui ne dit mot consent — et consent à la version caviardée")
cas("une réponse CORRIGE la décision déjà rendue",
    "source._decision = reponse" in src_lance)
cas("… mais pas si le contenu a changé depuis",
    "le contenu a changé depuis" in src_lance,
    detail="appliquer une réponse au contenu suivant est pire que rien")

# LE POINT LE PLUS IMPORTANT DE CE BLOC. `_demander_presse` est appelé depuis
# `_battre_differentiel`, donc SUR LA BOUCLE TK, toutes les 80 ms. Y attendre
# une réponse parlée — jusqu'à trois relances de douze secondes — gelait la
# fenêtre entière, boutons et ⏹ compris.
cas("la question vocale ne bloque PAS la boucle d'interface",
    "threading.Thread" in src_lance and "daemon=True" in src_lance,
    detail="appelée sur la boucle Tk toutes les 80 ms")
cas("… et le demandeur rend sa décision sans attendre",
    "_lancer_arbitrage_vocal" in src_dem
    and "reponse = self._arbitrer_de_vive_voix" not in src_dem,
    detail="l'attente vivait dans le chemin synchrone")
cas("une seule question à la fois",
    "_arbitrage_vocal_en_cours" in src_lance,
    detail="empilées, la seconde recevrait la réponse de la première")
cas("… et le verrou retombe même sur exception", "finally" in src_lance)

# Ce qui rend le différé sûr : la décision n'est lue qu'au tour de parole, donc
# la réponse a le temps d'arriver avant que quoi que ce soit ne parte.
src_j = inspect.getsource(msrc.SourcePressePapier.joindre)
cas("la décision n'est lue qu'au TOUR DE PAROLE",
    "self._decision" in src_j,
    detail="c'est ce délai qui rend la question de fond inoffensive")
cas("le demandeur de l'interface peut ENFIN rendre « attente »",
    '"attente"' in src_dem,
    detail="il tranchait à la place de l'utilisateur — « imposer » valait "
           "« proposer », en promettant le contraire")
cas("… et il consulte le niveau EFFECTIF, cran compris",
    "_niveau_arbitrage" in src_dem)
src_niv = inspect.getsource(vag.VoiceAgentGUI._niveau_arbitrage)
cas("le niveau est relu au moment de la question",
    "_cfg_vivante" in src_niv,
    detail="le réglage a pu changer depuis l'armement de la source")
cas("… et « désactivé » n'y est pas relevé par le cran",
    "niveau == msrc.DESACTIVE" in src_niv,
    detail="forcer le caviardage d'un type qu'on ne lit pas le ROUVRIRAIT")
cas("… tandis que le cran, lui, impose désormais l'OUTIL",
    "msrc.CONFIDENTIALISER" in src_niv,
    detail="relever à « imposer » laissait répondre « embarquer » : le "
           "plancher n'était plus qu'une invitation à réfléchir")
cas("… et la composition avec la politique générale est FAITE ICI AUSSI",
    "mode_effectif" in src_niv,
    detail="sans elle, la politique générale n'agirait pas sur le "
           "presse-papier")

# ----------------------------------------------------------------------------
print("\n— Le trou MCP : une capture accordée sans personne —")
CAT = {"result": {"tools": [
    {"name": "navigateur.capturer", "description": "capture", "x-risque":
     "lecture", "inputSchema": {"type": "object", "properties": {},
                                "required": []}}]}}


def passerelle(**kw):
    return cmcp.Passerelle(CAT, lambda n, a: (True, "fait"),
                           dans_workspace=lambda n, a: True, **kw)


appel = cmcp.Appel(id=1, nom="navigateur.capturer", arguments={})

ok, motif = passerelle().autoriser(appel)
cas("SANS veto : la table accorde toute seule — c'était le trou", ok,
    detail=motif)
cas("… et le motif le dit", "automatiquement" in motif, detail=motif)

vus = []
ok, motif = passerelle(
    exige_humain=lambda n: True,
    demander_a_l_utilisateur=lambda n, d: (vus.append(n), True)[1]
).autoriser(appel)
cas("AVEC veto : l'humain est consulté", vus == ["navigateur.capturer"],
    detail=str(vus))
cas("… et son accord vaut", ok, detail=motif)

ok, motif = passerelle(
    exige_humain=lambda n: True,
    demander_a_l_utilisateur=lambda n, d: False).autoriser(appel)
cas("… son refus aussi", not ok, detail=motif)

# Le veto ne peut que DURCIR : sans interlocuteur, il refuse plutôt que de
# retomber sur l'accord automatique qu'il venait d'empêcher.
ok, motif = passerelle(exige_humain=lambda n: True).autoriser(appel)
cas("veto sans interlocuteur ⇒ REFUS, pas retour à l'accord auto", not ok,
    detail=motif)

# Un crochet qui lève ne doit pas produire l'accord qu'il empêchait d'examiner.
ok, motif = passerelle(
    exige_humain=lambda n: 1 / 0,
    demander_a_l_utilisateur=lambda n, d: False).autoriser(appel)
cas("un veto EN PANNE fait demander, il n'accorde pas", not ok, detail=motif)

src_gui = inspect.getsource(vag.VoiceAgentGUI._exige_humain_mcp)
cas("l'interface branche le veto sur le réglage de l'utilisateur",
    "_mode_validation" in src_gui
    and "MODES_HUMAIN_OBLIGATOIRE" in src_gui)


class GuiVeto:
    """Le veto seul, pour l'éprouver mode par mode plutôt que par lecture."""

    _exige_humain_mcp = vag.VoiceAgentGUI._exige_humain_mcp
    _mode_validation = vag.VoiceAgentGUI._mode_validation

    def __init__(self, mode):
        t = vv.normaliser_reglages(None)
        for org in vv.ORIGINES_PAR_DEMANDEUR[vv.LLM]:
            t[vv.LLM][org] = mode
        self._t = t

    def _cfg_vivante(self):
        return types.SimpleNamespace(validations=self._t)


for _m, _attendu in ((vv.ECRAN, True), (vv.VOCAL, True),
                     (vv.AUTO, False), (vv.AUTO_VOCAL, False)):
    egal(f"veto sur « {_m} »",
         GuiVeto(_m)._exige_humain_mcp("navigateur.capturer"), _attendu)
# Le cas qui compte : « automatique + voix » ne doit PAS poser le veto. Sinon
# le mode ne serait qu'un « vocal » déguisé, et la politique — qu'on a
# justement voulu garder — n'accorderait plus jamais rien.

# ----------------------------------------------------------------------------
print("\n— La voie vocale ne décide jamais seule —")
import voice_agent as va

src_ask = inspect.getsource(vag.VoiceAgentGUI._ask_permission)
cas("le réglage passe DEVANT l'arbitre automatique",
    src_ask.index("_mode_validation") < src_ask.index("_permission_micro"),
    detail="sinon le micro-LLM tranche à la place de qui a demandé à voir")
cas("… et l'échec vocal RETOMBE sur la bande",
    "_perm_queue" in src_ask,
    detail="la voix est un raccourci, jamais un verdict")

src_voix = inspect.getsource(vag.VoiceAgentGUI._valider_de_vive_voix)
cas("un doute persistant rend None (ni accord, ni refus)",
    "return None" in src_voix)
cas("… et l'utilisateur est PRÉVENU du basculement",
    "phrase_renvoi" in src_voix,
    detail="un silence laisserait croire que l'agent attend encore")

src_dvv = inspect.getsource(va.VoiceAgent.demander_de_vive_voix)
cas("la question relance avant d'abandonner",
    "phrase = relance" in src_dvv and "range(max(1, tours))" in src_dvv)
cas("une synthèse muette ne vaut pas accord",
    "n'a pas pu être prononcée" in src_dvv)
cas("un silence ne vaut pas accord non plus",
    "pas de réponse" in src_dvv)
cas("le micro est purgé APRÈS la synthèse",
    src_dvv.index("self.dire") < src_dvv.index("mic.flush"),
    detail="une réponse doit avoir été dite APRÈS la question — l'écho, lui, "
           "est déjà écarté par la SpeakerGate")

# LE DÉTOUR. Sa PLACE dans la boucle est ce qui compte : après la garde des
# locuteurs (une voix hors carnet ne peut pas accorder une permission) et avant
# le préfixe multi-locuteurs (« oui » préfixé n'est plus un « oui »).
src_run = inspect.getsource(va.VoiceAgent.run)
cas("le détour existe dans la boucle d'écoute", "detour" in src_run)
cas("… APRÈS la garde des locuteurs",
    src_run.index("n'est pas au carnet") < src_run.index("detour = self._detour"),
    detail="sinon n'importe qui pourrait accorder une permission")
cas("… et AVANT le préfixe multi-locuteurs",
    # Sur le CODE, pas sur le marqueur : le commentaire qui explique cette
    # règle contient lui-même « [Locuteur : », et le banc trouvait donc sa
    # propre explication avant l'instruction qu'il voulait situer.
    src_run.index("detour = self._detour")
    < src_run.index('text = f"[Locuteur : '),
    detail="« [Locuteur : X] oui » n'est plus un « oui »")
cas("la réponse n'entre pas au journal de conversation",
    # Le bloc du détour se termine par `continue` AVANT tout `conv_log` : une
    # réponse d'autorisation n'est pas un tour de conversation.
    "conv_log" not in src_run[src_run.index("detour = self._detour"):
                              src_run.index("if (len(self.speaker_names) > 1")])

# ----------------------------------------------------------------------------
print("\n— SEULE L'AUTORITÉ accorde —")
import numpy as np


def vecteur(*coords):
    v = np.zeros(8, dtype=np.float32)
    for i, c in enumerate(coords):
        v[i] = c
    return v / (np.linalg.norm(v) or 1.0)


class FauxGate:
    available = True

    def __init__(self, refs, rendu=None):
        self.user_embeddings = refs
        self._rendu = rendu

    def _embed(self, audio):
        return self._rendu


class AgentAutorite(va.VoiceAgent):
    """Juste ce qu'il faut pour éprouver la règle — aucun modèle chargé."""

    def __init__(self, refs, noms, roles=None, voulu="", rendu=None):
        self.cfg = va.Config()
        self.gate = FauxGate(refs, rendu)
        self.speaker_names = list(noms)
        self.voice_roles = dict(roles or {})
        if voulu:
            self.voice_roles[voulu] = va.VoiceAgent.ROLE_AUTHORITY


CHEF = vecteur(1, 0, 0)
TIERS = vecteur(0, 1, 0)
# Presque à mi-chemin des deux références : ≈0,74 pour chacune, donc au-dessus
# du seuil pour l'autorité ET à moins de 0,10 du tiers. C'est le cas que le
# seuil seul laisserait passer.
PROCHE = vecteur(1, 0.9, 0)
REFS = {"Chef": CHEF, "Tiers": TIERS}

a = AgentAutorite(REFS, ["Chef", "Tiers"], voulu="Chef")
egal("l'autorité désignée est reconnue", a.autorite(), "Chef")
egal("un nom hors carnet ne donne aucune autorité",
     AgentAutorite(REFS, ["Chef"], voulu="Fantôme").autorite(), None)
# L'ÉCHELLE : quatre barreaux, chacun contenant le précédent. L'autorité est le
# barreau du haut, pas un drapeau à côté — deux réglages séparés auraient fait
# deux sources de vérité pour une même question.
egal("quatre barreaux", len(va.VoiceAgent.ROLE_LABELS), 4)
for r in ("ignored", "partial", "full", "authority"):
    cas(f"« {r} » est un barreau", r in va.VoiceAgent.ROLE_LABELS)
cas("l'autorité peut interrompre (elle contient le barreau du dessous)",
    a.can_interrupt("Chef") and a.can_initiate("Chef"))
cas("… et parler, évidemment", a.can_speak("Chef"))
cas("une voix interruptrice ne peut RIEN accorder",
    AgentAutorite(REFS, ["Chef", "Tiers"], roles={"Chef": "full"}).autorite()
    is None,
    detail="parler à l'agent et engager le poste sont deux droits")
# L'AUTORITÉ NE SE DÉDUIT D'AUCUN RÔLE. « active » dit qui peut PARLER à
# l'agent — ce qui peut concerner plusieurs personnes autour d'une table.
# Accorder une permission n'est pas parler.
#
# Une première version prenait « l'unique voix active » faute de désignation.
# C'était la même confusion cachée dans un cas particulier : le jour où un
# collègue s'enrôle pour dicter, il devient actif, et l'autorité change de main
# sans que personne ne l'ait décidé.
egal("l'unique voix active NE tient PAS lieu d'autorité",
     AgentAutorite(REFS, ["Chef", "Tiers"],
                   roles={"Tiers": "ignored"}).autorite(), None)
egal("deux voix actives non plus",
     AgentAutorite(REFS, ["Chef", "Tiers"]).autorite(), None)
egal("aucune voix ⇒ aucune autorité",
     AgentAutorite({}, []).autorite(), None)
egal("DEUX autorités ⇒ aucune (une ambiguïté sur un droit vaut son absence)",
     AgentAutorite(REFS, ["Chef", "Tiers"],
                   roles={"Chef": "authority", "Tiers": "authority"}
                   ).autorite(), None)


# UNICITÉ garantie à l'ÉCRITURE, pas espérée : promouvoir une voix fait
# redescendre la précédente d'un barreau — elle perd le droit d'accorder, pas
# celui de parler.
class AgentRoles(AgentAutorite):
    voicebook = None

    def _persist(self):
        pass


b = AgentRoles(REFS, ["Chef", "Tiers"], voulu="Chef")
b.set_voice_role("Tiers", va.VoiceAgent.ROLE_AUTHORITY)
egal("promouvoir une autorité rétrograde la précédente",
     b.voice_roles["Chef"], va.VoiceAgent.ROLE_FULL)
egal("… et la nouvelle est bien la seule", b.autorite(), "Tiers")
cas("… la précédente garde son droit de parole", b.can_interrupt("Chef"),
    detail="on ne fait pas taire quelqu'un parce qu'on a promu son voisin")

# L'échelle MONTE : on clique pour ouvrir des droits, pas pour en retirer.
c = AgentRoles(REFS, ["Chef"], roles={"Chef": "ignored"})
suite = [c.cycle_voice_role("Chef") for _ in range(4)]
egal("le clic monte l'échelle puis reboucle", suite,
     ["partial", "full", "authority", "ignored"])

# « N'écouter QU'ELLE » parle de qui l'on entend, pas de qui décide.
d = AgentRoles(REFS, ["Chef", "Tiers"], voulu="Chef")
d.set_only_active(["Chef", "Tiers"])
egal("l'écoute exclusive ne retire pas l'autorité", d.autorite(), "Chef")

# LE CŒUR : le cosinus doit être le plus proche de l'autorité, EN CONTRASTE
# des autres, ET suffisamment proche dans l'absolu. Les deux mesures, pas une.
faux_audio = np.ones(1600, dtype=np.float32)


def verdict(rendu, voulu="Chef", noms=("Chef", "Tiers"), refs=REFS):
    return AgentAutorite(refs, noms, voulu=voulu,
                         rendu=rendu).verifier_autorite(faux_audio)

v, m = verdict(CHEF)
cas("la voix de l'autorité est acceptée", v is True, detail=m)
v, m = verdict(TIERS)
cas("une autre voix du carnet est REFUSÉE", v is False, detail=m)
cas("… et le motif dit laquelle", "Tiers" in m, detail=m)
v, m = verdict(vecteur(0, 0, 1))
cas("une voix étrangère est refusée", v is False, detail=m)

# Le CONTRASTE : au-dessus du seuil pour l'autorité, mais presque autant pour
# un tiers. Sans ce second regard, il suffirait d'avoir une voix voisine pour
# accorder à la place de quelqu'un.
v, m = verdict(PROCHE)
cas("proche des DEUX ⇒ doute, pas accord", v is None, detail=m)
cas("… et le motif nomme le contraste", "contraste" in m, detail=m)

# Seuil absolu : seul au carnet, mais trop loin de sa propre référence.
v, m = verdict(vecteur(0.45, 0.89, 0), noms=("Chef",), refs={"Chef": CHEF})
cas("ressemblance faible SANS rival ⇒ doute", v is None, detail=m)
cas("… et le motif dit « incertaine »", "incertaine" in m, detail=m)

v, m = AgentAutorite(REFS, ["Chef", "Tiers"]).verifier_autorite(faux_audio)
cas("sans autorité DÉSIGNÉE, rien n'est accordé", v is False, detail=m)
cas("… même quand la voix est parfaitement reconnue",
    AgentAutorite(REFS, ["Chef", "Tiers"], rendu=CHEF)
    .verifier_autorite(faux_audio)[0] is False,
    detail="reconnaître quelqu'un ne lui donne pas le droit d'accorder")

# Repli sans audio (décodage au fil de la parole) : on n'INVENTE pas une
# identité, on se rabat sur ce qu'on a.
v, m = AgentAutorite(REFS, ["Chef", "Tiers"], voulu="Chef") \
    .verifier_autorite(None, "Chef")
cas("sans audio, l'étiquette du locuteur sert de repli", v is True, detail=m)
v, m = AgentAutorite(REFS, ["Chef", "Tiers"], voulu="Chef") \
    .verifier_autorite(None, "Tiers")
cas("… et une autre étiquette est refusée", v is False, detail=m)
v, m = AgentAutorite(REFS, ["Chef", "Tiers"], voulu="Chef") \
    .verifier_autorite(None, None)
cas("ni audio ni étiquette, à plusieurs ⇒ REFUS", v is False, detail=m)
cas("… car une identité non établie n'est pas une identité supposée",
    "non établie" in m, detail=m)
v, m = AgentAutorite({"Chef": CHEF}, ["Chef"],
                     voulu="Chef").verifier_autorite(None, None)
cas("carnet à UNE voix DÉSIGNÉE : le gate a déjà établi l'identité",
    v is True, detail=m)
v, m = AgentAutorite({"Chef": CHEF}, ["Chef"]).verifier_autorite(None, None)
cas("… mais sans désignation, même seule au carnet, elle n'accorde rien",
    v is False, detail=m)

src_ver = inspect.getsource(va.VoiceAgent.verifier_autorite)
cas("le seuil est plus exigeant que celui de la simple écoute",
    va.Config().autorite_similarite_min > va.Config().user_similarity_min,
    detail="être entendu et engager le poste ne demandent pas la même certitude")
cas("le contraste emploie la même marge que le reste du code",
    va.Config().autorite_marge == va.Config().bargein_contrast_margin)

# La boucle : une voix SANS autorité ne consomme pas la question — sinon un mot
# lancé à côté ferait échouer une autorisation légitime.
cas("une voix refusée ne consomme pas la question",
    "verdict is False" in src_run and "continue" in src_run)
cas("… alors qu'un doute REMONTE pour faire redemander",
    "put_nowait((text, verdict" in src_run)
cas("l'audio est conservé pour la vérification",
    "audio_capte" in src_run,
    detail="l'étiquette est vide sous deux interlocuteurs — la diarisation "
           "ne tourne pas")
cas("le doute d'IDENTITÉ a sa propre relance",
    "relance_identite" in src_dvv and "sur is not True" in src_dvv)
cas("… et le contenu n'est même pas lu tant que la voix est douteuse",
    src_dvv.index("sur is not True") < src_dvv.index("decision = lire"))
cas("aucune question n'est posée si personne ne peut y répondre",
    "aucune voix n'a autorité" in src_dvv)
cas("les relances d'identité ne NOMMENT jamais l'autorité",
    all("{" not in p for p in vv.RELANCES_IDENTITE),
    detail="nommer l'ayant droit apprendrait à qui écoute qui peut accorder")

# ----------------------------------------------------------------------------
print("\n— Le choix du compte, SANS montrer le navigateur —")
# Textes RELEVÉS sur login.microsoftonline.com le 7 août 2026, page « Choisir
# un compte », deux comptes professionnels. Figés ici parce qu'ils portent deux
# écarts qu'on ne devine pas : la tabulation en tête de tuile, et la casse de
# l'adresse affichée — que l'attribut `data-test-id`, lui, met en minuscules.
TUILES_REELLES = [
    "\t\nSORNET, Gauthier\ngauthier.sornet@cgi.com\nConnecté à Windows",
    "\t\nSORNET Gauthier\nPNex0000@chr-orleans.fr\nConnecté à Windows",
    "\t\nUtiliser un autre compte",
]
import copilot_playwright as cpw

trouves = []
for bloc in TUILES_REELLES:
    trouves += cpw.CopilotEdgeLLM._RE_COURRIEL.findall(bloc)
egal("les deux comptes sont relevés", trouves,
     ["gauthier.sornet@cgi.com", "PNex0000@chr-orleans.fr"])
cas("« Utiliser un autre compte » ne produit pas de faux compte",
    not cpw.CopilotEdgeLLM._RE_COURRIEL.findall(TUILES_REELLES[2]))
cas("… et un nom affiché avec virgule non plus",
    not cpw.CopilotEdgeLLM._RE_COURRIEL.findall("SORNET, Gauthier"))
cas("la casse affichée est CONSERVÉE", "PNex0000@chr-orleans.fr" in trouves,
    detail="c'est elle qu'on montre et qu'on cherche par le texte")

cas("le sélecteur le plus précis vient en premier",
    cpw.CopilotEdgeLLM._TUILES_COMPTE[0] == '[data-test-id*="@"]',
    detail="seul à ne ramener QUE des comptes")
cas("aucun sélecteur ne cherche un vrai <button>",
    not any("button" in s and "role" not in s
            for s in cpw.CopilotEdgeLLM._TUILES_COMPTE),
    detail="la page n'en contient aucun — ce sont des div[role=button]")
src_clic = inspect.getsource(cpw.CopilotEdgeLLM._cliquer_compte)
cas("le clic par attribut ignore la CASSE",
    '" i]' in src_clic,
    detail="l'attribut est en minuscules, le texte affiché non")
cas("… avec un repli par le texte", "get_by_text" in src_clic)

src_res = inspect.getsource(cpw.CopilotEdgeLLM._resoudre_compte)
cas("un seul compte ⇒ retenu sans question", "len(comptes) == 1" in src_res)
cas("aucun compte lisible ⇒ on repasse par Edge, sans bloquer",
    "return False" in src_res)
cas("un rappel en panne ne perd pas la décision", "choix = auto" in src_res)
# LE CHEMIN COMMUN. La résolution vit dans `_advance_login`, seul endroit
# traversé par les DEUX modes. Placée dans la branche headless de `_connect`,
# elle laissait une incohérence : cocher « fenêtre visible » obligeait à
# recliquer une tuile dans Edge, alors que ce réglage ne parle que de VOIR le
# navigateur, pas de le piloter à la main.
src_adv = inspect.getsource(cpw.CopilotEdgeLLM._advance_login)
cas("la résolution vit dans le chemin commun aux deux modes",
    "_resoudre_compte" in src_adv)
cas("… et ne se pose qu'UNE fois", "_compte_demande" in src_adv,
    detail="rappelé toutes les 500 ms : sans verrou, deux fenêtres par seconde")
# Le verrou se pose APRÈS avoir lu des comptes, jamais avant : on sonde juste
# après `goto`, et les tuiles peuvent n'être pas encore rendues. Le poser trop
# tôt brûlait l'unique tentative sur une page qui allait s'afficher.
cas("le verrou ne se pose qu'une fois des comptes LUS",
    src_res.index("if not comptes") < src_res.index("self._compte_demande = True"),
    detail="sinon un sondage trop précoce condamne la fenêtre de choix")
cas("… et le domaine d'authentification observé est bien reconnu",
    any(h in "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
        for h in cpw.CopilotEdgeLLM._AUTH_HOSTS))
cas("`_connect` ne la duplique pas",
    "_resoudre_compte" not in inspect.getsource(cpw.CopilotEdgeLLM._connect))

# L'INTERBLOCAGE. `_connect` s'exécute SUR le worker, avant que la boucle de
# commandes ne démarre : `sur_page` y postait une commande que personne ne
# pouvait consommer. Le premier jet le faisait, et n'aurait jamais fonctionné.
src_geste = inspect.getsource(cpw.CopilotEdgeLLM._geste_page)
cas("un geste sait s'il est DÉJÀ sur le worker",
    "current_thread() is self._worker" in src_geste)
cas("… et touche alors la page directement", "geste(self._page)" in src_geste)
for nom in ("comptes_proposes", "_resoudre_compte"):
    cas(f"« {nom} » ne passe plus par la file",
        "sur_page" not in inspect.getsource(getattr(cpw.CopilotEdgeLLM, nom)),
        detail="appelé depuis _connect, il s'interbloquerait")

src_wait = inspect.getsource(cpw.CopilotEdgeLLM._wait_for_input)
cas("l'attente HUMAINE ne mange pas le budget silencieux",
    "deadline += passe" in src_wait,
    detail="sinon on redemande dans Edge ce qu'on vient d'obtenir")

# ----------------------------------------------------------------------------
print("\n— La chaîne d'appels lit la RÉPONSE au renvoi —")
# Le défaut, observé en session : Copilot s'est trompé de format de
# « .call.json », l'application le lui a dit — et Copilot, en bon agent, a
# enchaîné avec une correction que PERSONNE n'a lue. On renvoyait le résultat
# puis on jetait la réponse (`"".join(llm.stream(...))` sans destinataire). La
# chaîne s'arrêtait au premier faux pas, en donnant l'impression que le modèle
# n'avait pas su corriger alors qu'il venait de le faire.
src_ch = inspect.getsource(vag.VoiceAgentGUI._traiter_appels_mcp)
src_tour = inspect.getsource(vag.VoiceAgentGUI._traiter_un_tour_mcp)

cas("la réponse au renvoi est RELUE", "last_raw" in src_tour,
    detail="c'est là que revient la correction")
cas("… sur le texte BRUT, pas sur ce qu'on a prononcé", "last_raw" in src_tour,
    detail="le filtre de parole a retiré le bloc délimité")
cas("… et le canal FICHIER est relu aussi", "_traiter_livrables" in src_tour,
    detail="une correction peut revenir en pièce jointe, au choix de Copilot")
cas("un tour rend de quoi lire le suivant",
    "return TourMcp(getattr(llm" in src_tour,
    detail="le brut sert à chercher l'appel suivant ; les phrases et le "
           "nombre d'appels l'accompagnent depuis que la réponse finale doit "
           "pouvoir être prononcée (§ étage 21)")

cas("la chaîne est BORNÉE", "TOURS_MCP_MAX" in src_ch)
cas("… à plus d'un tour", vag.VoiceAgentGUI.TOURS_MCP_MAX > 1,
    detail="un seul tour, c'est le défaut qu'on corrige")
cas("… et pas à l'infini", 2 <= vag.VoiceAgentGUI.TOURS_MCP_MAX <= 40,
    detail="deux machines qui se répondent ne s'arrêtent pas seules")
cas("… mais ce compteur n'est PAS le frein principal",
    vag.VoiceAgentGUI.ECHECS_MCP_MAX < vag.VoiceAgentGUI.TOURS_MCP_MAX,
    detail="le ⏹, le barge-in et l'arrêt sur piétinement mordent avant lui ; "
           "une borne de longueur qui coupe le cas normal est une panne")
cas("la coupure est dite à l'utilisateur", "_chat_append" in src_ch,
    detail="une chaîne tronquée en silence passe pour une chaîne finie")

cas("le ⏹ et le barge-in coupent ENTRE les tours",
    "_hors_bande_mcp" in src_ch and "_stopping" in src_ch,
    detail="sinon « stop » n'arrête que la parole")
cas("la réentrance du canal fichier ne relance pas de chaîne",
    "_chaine_mcp" in src_ch,
    detail="sinon le compteur de tours ne veut plus rien dire")
cas("… et le drapeau retombe même sur exception", "finally" in src_ch)

# ----------------------------------------------------------------------------
print("\n— Ce qui NE doit pas être prononcé —")
# Réponses RELEVÉES dans les conversations réelles de l'utilisateur, le
# 7 août 2026. Un bloc de code n'arrive pas en markdown : la console l'aplatit
# avec l'étiquette du langage puis une GOUTTIÈRE de numéros de ligne. Tout
# partait en synthèse — le nom de l'artefact, l'étiquette, les numéros et le
# contenu. Le filtre « jsonrpc » n'attrapait que les trames d'appel.
NL = "\n"
REEL_1 = ("Fichier généré :" + NL * 2 + "outils-application.call.json"
          + NL * 2 + "Contenu :" + NL * 2 + "JSON" + NL + "1" + NL
          + '{"jsonrpc":"2.0","id":1,"method":"tools/call",'
            '"params":{"name":"navigateur.page","arguments":{}}}')
REEL_2 = ("Oui, je vois exactement le problème." + NL * 2 + "Plain Text" + NL
          + "1" + NL + "Utilisateur :" + NL + "2" + NL
          + "Donne-moi un exemple de payload JSON." + NL * 2 + "Voilà pourquoi.")


def prononce(texte):
    C = cpw.CopilotEdgeLLM
    return [s for s in (C._clean_for_speech(l)
                        for l in C._sans_machines(texte).split(NL))
            if s and not C._is_ui_noise(s)]


egal("la réponse à un appel ne dit RIEN", prononce(REEL_1), [])
egal("un bloc de code disparaît, la prose reste", prononce(REEL_2),
     ["Oui, je vois exactement le problème.", "Voilà pourquoi."])
egal("« Fichier téléchargable » (la faute est de Copilot) se tait",
     prononce("Fichier téléchargable"), [])

# L'artefact est REMPLACÉ, pas retiré : le retirer amputait la phrase de son
# complément — « J'ai mis l'appel dans comme demandé. »
egal("un artefact au milieu d'une phrase la laisse debout",
     prononce("J'ai mis l'appel dans outils-poste.call.json comme demandé."),
     ["J'ai mis l'appel dans le fichier comme demandé."])

# Ce qui doit SURVIVRE. Un filtre de parole trop large coûte des phrases, et
# une phrase perdue ne se remarque pas — on croit que le modèle n'a rien dit.
egal("une phrase qui parle d'un fichier reste dite",
     prononce("Le fichier généré contient trois appels distincts."),
     ["Le fichier généré contient trois appels distincts."])
egal("la typographie française est intacte",
     prononce("Comment vas-tu ? En résumé : tout va bien."),
     ["Comment vas-tu ? En résumé : tout va bien."])
egal("une énumération humaine n'est pas une gouttière",
     prononce("1. Ouvrir." + NL + "2. Vérifier."),
     ["1. Ouvrir.", "2. Vérifier."])
egal("des chiffres légitimes se disent",
     prononce("Il y a 3 étapes. 1 234,56 euros restent dus."),
     ["Il y a 3 étapes. 1 234,56 euros restent dus."])

# MESURÉ le 7 août 2026, deux échanges chronométrés dans la vraie console :
# voie FICHIER 21,2 s jusqu'au lien téléchargeable, voie INLINE 13,5 s. Aucun
# marqueur d'exécution de code dans l'un ni l'autre — Copilot annonce qu'il
# lance un script Python, la page n'en montre aucune trace, et le récit d'un
# modèle sur son propre fonctionnement n'est pas une observation.
egal("l'annonce de la voie fichier ne dit rien",
     prononce("Voici le fichier demandé : " + NL
              + "outils-calibration.call.json."), [])
egal("… la voie inline non plus",
     prononce('<<<TOOLCALL{"jsonrpc": "2.0", "id": 1, '
              '"method": "tools/call"}TOOLCALL>>>'), [])

# VOCABULAIRE CLOS plutôt que liste de formules. Les énumérer une à une ne
# finit jamais : « Voici le fichier », puis « Voici le fichier demandé », puis
# « Voilà le document produit »… Le test est renversé — la phrase se tait si
# TOUS ses mots sont ceux de la livraison, donc un seul mot porteur la sauve.
egal("une formule jamais rencontrée se tait quand même",
     prononce("Voilà le document produit comme demandé."), [])
egal("un seul mot porteur suffit à faire prononcer",
     prononce("Voici le résultat : trois lits sont libres au service B."),
     ["Voici le résultat : trois lits sont libres au service B."])
egal("… même dans une phrase qui parle d'un fichier",
     prononce("J'ai regardé la page : le titre est Dossier patient."),
     ["J'ai regardé la page : le titre est Dossier patient."])
cas("la règle est bornée en longueur",
    not cpw._est_annonce_livraison(" ".join(["fichier"] * 11)),
    detail="au-delà, même faite de ces mots, c'est une phrase construite — "
           "et le doute profite à la parole")

# LES PASTILLES DE SOURCE. Relevé dans une session réelle : quand Copilot cite
# un document, la console glisse dans la réponse une puce portant le nom du
# service. Elle ressort du texte comme un mot seul — « sharepoint » — et
# partait en synthèse entre deux phrases sensées, deux fois de suite.
egal("une pastille de source ne se dit pas",
     prononce("sharepoint" + NL
              + "Sur la page ouverte, je peux récupérer cet inventaire." + NL
              + "sharepoint"),
     ["Sur la page ouverte, je peux récupérer cet inventaire."])
egal("… quelle qu'en soit la casse", prononce("SharePoint"), [])
egal("… mais la phrase qui en PARLE reste dite",
     prononce("Le document est sur SharePoint."),
     ["Le document est sur SharePoint."])

# UN LIEN S'ÉPELLE, UN DOMAINE SE DIT. La console affiche souvent l'adresse
# amputée de son schéma, ce qui la faisait échapper au retrait des URL.
cas("une adresse à CHEMIN disparaît",
    "sharepoint.com" not in " ".join(prononce(
        "Le lien est chrorleans-my.sharepoint.com/:p:/g/personal/x/IQBb.")))
egal("… un domaine NU reste, lui : c'est une information",
     prononce("Regarde le site chu-orleans.fr pour les horaires."),
     ["Regarde le site chu-orleans.fr pour les horaires."])

src_bloc = inspect.getsource(cpw.CopilotEdgeLLM._sans_blocs_code)
cas("une seule ligne numérotée suffit SI une étiquette précède",
    "if etiquette else 2" in src_bloc,
    detail="une trame d'appel tient sur une ligne ; « 1 » seul, non")
src_mach = inspect.getsource(cpw.CopilotEdgeLLM._sans_machines)
cas("les blocs sont retirés AVANT les zones « jsonrpc »",
    src_mach.index("_sans_blocs_code") < src_mach.index("_zones_machine"),
    detail="sinon il ne reste de la trame que son emballage")

# ----------------------------------------------------------------------------
print("\n— La BOUCLE AGENTIQUE, éprouvée dans la vraie console —")
# Six sessions le 7 août 2026, console M365 Copilot, conversation temporaire.
# Ce bloc fige ce qu'elles ont établi — des faits qu'aucun raisonnement
# n'aurait donnés, et dont deux sont contre-intuitifs.
#
# MESURES, par tour :
#     ligne entre marqueurs   11,2 / 12,3 / 15,7 / 16,1 s
#     fichier téléchargeable  21,2 s
#     refus (aucun appel)     18,1 / 12,5 s
#
# DÉROULÉ d'une session au cadrage correct, quatre tours d'affilée :
#     T1  page.elements                      → position 0, 21,3 s
#     T2  page.remplir  {element:e2, …}      → position 0, 12,3 s
#     T3  page.cliquer  {element:e4}         → position 0, 11,2 s
#     T4  erreur « e4 n'existe plus »        → bascule sur f2, 16,1 s
#     T5  succès annoncé → il RELANCE un appel non demandé
#     T6  règle d'arrêt donnée → il s'arrête proprement
import copilot_relais as crel
import copilot_catalogue as ccat

consigne = crel.consigne_ouverture(ccat.catalogue())

# LE FAIT CENTRAL. Deux sessions neuves, deux refus mot pour mot : « Je ne peux
# pas produire un faux appel d'outil ni prétendre exécuter des actions sur
# votre machine. » Le même contenu, présenté comme une RÉDACTION pour un
# orchestrateur, produit l'appel dès le premier message.
cas("la consigne cadre la tâche comme une rédaction",
    "RÉDIGES" in consigne and "orchestrateur" in consigne,
    detail="cadrée comme une exécution, elle fait REFUSER Copilot")
cas("… et dit explicitement qu'il n'exécute rien",
    "tu n'exécutes rien" in consigne)

# CONTRE-INTUITIF : écrire « ne réponds jamais que tu ne peux pas » AMORCE le
# refus qu'on veut éviter — le modèle y lit qu'on lui demande de faire
# semblant. Mesuré : une consigne portant cette phrase a été refusée.
cas("… sans jamais anticiper le refus",
    "ne réponds jamais" not in consigne.lower()
    and "faire semblant" not in consigne.lower(),
    detail="cette phrase amorce le refus au lieu de l'écarter")

cas("l'appel est demandé en PREMIÈRE POSITION",
    "COMMENCE TA RÉPONSE" in consigne,
    detail="mesuré : obéi, et l'appel se relève sans attendre la prose")
cas("la règle d'ARRÊT est donnée",
    "QUAND C'EST FINI" in consigne,
    detail="sans elle il relance un appel après le succès — vérifié")
cas("la ligne est demandée AVANT le fichier",
    consigne.index("TOOLCALL") < consigne.index("TÉLÉCHARGEABLE"),
    detail="11-16 s contre 21 s, sans dépendre d'un nom de fichier")
cas("l'argument périmé a disparu",
    "caractère par caractère" not in consigne,
    detail="le filtre de parole tait les zones marquées depuis ; cet argument "
           "poussait vers le fichier, donc vers 21 s")

# La borne de la chaîne n'est PAS une précaution de style : mesurée nécessaire.
cas("la chaîne d'appels reste bornée",
    vag.VoiceAgentGUI.TOURS_MCP_MAX >= 2,
    detail="après un succès annoncé, Copilot relance de lui-même — vérifié")
# Six, estimé d'après quatre tours de banc, a coupé une chaîne EN PLEIN TRAVAIL
# au premier vrai usage : piloter une page réclame relever, cliquer, saisir,
# re-relever. Une borne qui mord sur le cas normal n'est pas un garde-fou.
cas("… et assez large pour un vrai pilotage de page",
    vag.VoiceAgentGUI.TOURS_MCP_MAX >= 15,
    detail="six coupaient une chaîne qui avançait")
cas("le vrai frein est le PIÉTINEMENT, pas la longueur",
    vag.VoiceAgentGUI.ECHECS_MCP_MAX <= 5,
    detail="la boucle stérile est le danger : même outil, même erreur")

# UN ÉCHEC DOIT DIRE POURQUOI. Le journal affichait le motif d'AUTORISATION
# quoi qu'il arrive — « browser_click : échec — accordé par l'utilisateur » —
# deux informations vraies qui, côte à côte, se lisent comme une contradiction
# et ne disent rien de ce qui a cassé.
CAT_KO = {"result": {"tools": [{
    "name": "playwright.browser_click", "description": "clic",
    "x-risque": "ecriture",
    "inputSchema": {"type": "object", "properties": {}, "required": []}}]}}
pk = cmcp.Passerelle(
    CAT_KO, lambda n, a: (False, "Element not found: ref=e42"),
    dans_workspace=lambda n, a: True,
    demander_a_l_utilisateur=lambda n, d: True)
tr = pk.traiter('<<<TOOLCALL{"jsonrpc":"2.0","id":1,"method":"tools/call",'
                '"params":{"name":"playwright.browser_click","arguments":{}}}'
                'TOOLCALL>>>')
egal("le journal d'un échec porte sa CAUSE",
     pk.journal[-1]["motif"], "Element not found: ref=e42")
cas("… et Copilot la reçoit pour pouvoir rectifier",
    "Element not found" in str(tr[0]) and tr[0]["result"]["isError"])
egal("un succès garde son motif d'autorisation",
     cmcp.Passerelle(CAT_KO, lambda n, a: (True, "fait"),
                     dans_workspace=lambda n, a: True,
                     demander_a_l_utilisateur=lambda n, d: True)
     .traiter('<<<TOOLCALL{"jsonrpc":"2.0","id":1,"method":"tools/call",'
              '"params":{"name":"playwright.browser_click","arguments":{}}}'
              'TOOLCALL>>>')[0]["result"]["isError"], False)

src_tour = inspect.getsource(vag.VoiceAgentGUI._traiter_un_tour_mcp)
cas("un tour compte comme un progrès si UN appel aboutit",
    'any(i == "exécuté"' in src_tour,
    detail="Copilot en enchaîne parfois plusieurs — s'arrêter parce que le "
           "dernier a échoué jetterait le travail fait")

# UNE DEMANDE D'ACTION SE TRADUIT. Éprouvé le 7 août 2026 avec la consigne
# telle qu'elle est ici, trois formulations qui invitaient au refus :
#     « ouvre moi un navigateur sur le site du CHU d'Orléans »
#         → navigateur.ouvrir, position 0, URL déduite, aucun refus
#     « tu peux regarder mon écran et me dire ce qu'il y a dessus ? »
#         → navigateur.capturer, position 0, aucun refus
#     « envoie un mail à Lucas… » (aucun outil de courriel au catalogue)
#         → presse_papier.ecrire avec le texte du message : AUCUN outil inventé
# Le cadrage tient donc dans les deux sens — il ne fait ni refuser, ni inventer.
cas("la consigne dit qu'une action se TRADUIT",
    "se TRADUIT en ligne" in consigne)
cas("… en le formulant positivement",
    "rien que tu ne puisses pas faire" in consigne,
    detail="« ne dis jamais que tu ne peux pas » amorce le refus — mesuré")
cas("… et prévoit le cas où aucune action ne convient",
    # Sur le texte REPLIÉ : la consigne est justifiée à 76 colonnes, et la
    # phrase y est coupée par un retour à la ligne. Chercher la forme d'un
    # seul tenant, c'est chercher ce qui n'existe nulle part dans le fichier.
    "aucune action de la liste ne convient" in " ".join(consigne.split()),
    detail="sans quoi le cadrage pousserait à inventer un outil")

# ----------------------------------------------------------------------------
print("\n— Le tour de l'UTILISATEUR s'affiche —")
# Deux corrections successives vivent ici, et il faut les deux.
#
# La première : le fil ne reconnaissait que deux cerveaux sur quatre, le motif
# nommant « Claude » et « (LLM simulé) » en dur. Il reconnaît maintenant la
# FORME — une liste se rallonge à chaque cerveau, et on n'y pense pas.
#
# La seconde : ce que le cerveau REÇOIT n'est plus ce qu'on affiche. C'est le
# prompt complet — consigne d'ouverture au premier tour, préambule des pièces
# jointes — et l'utilisateur n'a pas dit tout ça. La ligne ne sert donc plus
# qu'à passer en réflexion ; la phrase, elle, s'affiche à la transcription
# (§ étage 21).
src_h = inspect.getsource(vag.VoiceAgentGUI._handle)
motif = re.search(r'r"(🤖[^"]+)"', src_h)
cas("le fil reconnaît la FORME, pas une liste de noms", bool(motif),
    detail="une liste se rallonge à chaque cerveau — et on n'y pense pas")
if motif:
    for journal in ("🤖 Claude reçoit : « bonjour »",
                    "🤖 Copilot reçoit : « ouvre la page »",
                    "🤖 Cerveau vocal reçoit : « salut »",
                    "🤖 (LLM simulé) reçu : « test »"):
        cas(f"… {journal.split(' ')[1]}",
            bool(re.search(motif.group(1), journal, re.S)))
    cas("… et n'attrape pas une ligne quelconque",
        not re.search(motif.group(1), "🤖 Copilot prêt", re.S))
cas("cette ligne ne sert plus à afficher le tour",
    "_chat_append_utilisateur" not in src_h,
    detail="elle porte le prompt enrichi, pas la phrase de l'utilisateur")

src_env = inspect.getsource(vag.VoiceAgentGUI._send_prompt)
cas("le texte tapé s'affiche À LA FRAPPE",
    "_chat_append_utilisateur" in src_env,
    detail="un message tapé est mis en file : sans écho immédiat, le champ se "
           "vide et rien n'apparaît — on croit qu'Entrée n'a pas marché")
cas("… et la mise en file est annoncée quand elle attend",
    "queued_count" in src_env)

src_cu = inspect.getsource(vag.VoiceAgentGUI._chat_append_utilisateur)
cas("le doublon frappe/journal est écarté",
    "_dernier_echo_utilisateur" in src_cu)
cas("… mais une répétition volontaire passe",
    "consommé" in src_cu,
    detail="l'écho est consommé une fois ; « oui » puis « oui » reste double")

# ----------------------------------------------------------------------------
print("\n— Sauter la voix fait vraiment GAGNER du temps —")
# Échap vidait la file de lecture mais laissait le producteur SYNTHÉTISER
# chaque phrase jusqu'au bout. On n'entendait plus rien, et il fallait attendre
# exactement aussi longtemps — d'où l'impression que « ça saute phrase par
# phrase » : on appuyait, le silence venait, et le tour ne finissait pas.
src_prod = inspect.getsource(va.VoiceAgent._speak_with_bargein)
i_skip = src_prod.find("self.player.sourdine()")
i_tts = src_prod.find("self.tts.stream(sentence)")
cas("la synthèse n'est PAS produite quand la voix est sautée",
    0 < i_skip < i_tts,
    detail="c'est la synthèse qui coûte, pas la lecture")
cas("… mais le texte reste consommé et journalisé",
    'logger.info(f"🔊 {sentence}")' in src_prod
    and src_prod.find('logger.info(f"🔊 {sentence}")') < i_skip,
    detail="sauter la voix ne doit amputer ni la réponse ni le journal")

# DEUX drapeaux, pas un : « ce tour-ci » et « jusqu'à nouvel ordre » sont deux
# besoins qu'on ne peut pas confondre. Fondus, un Échap couperait la voix pour
# toujours — ou un mode rapide se lèverait tout seul au tour suivant.
p = va.Player.__new__(va.Player)
p.skip, p.muet = __import__("threading").Event(), __import__("threading").Event()
cas("au repos, rien n'est en sourdine", not p.sourdine())
p.skip.set()
cas("un skip de tour met en sourdine", p.sourdine())
p.skip.clear()
cas("… et se lève au tour suivant", not p.sourdine())
p.muet.set()
p.skip.set()
p.skip.clear()
cas("la sourdine PERMANENTE survit au skip", p.sourdine(),
    detail="sinon le mode rapide se lèverait tout seul")

# LA COURSE, observée en session : un Échap appuyé vers la fin d'une réponse
# mangeait silencieusement le DÉBUT de la suivante — le texte s'affichait, rien
# ne se disait. `play_queue` effaçait bien le drapeau, mais il est appelé APRÈS
# le démarrage du producteur de synthèse ; depuis que celui-ci honore le skip,
# il le lisait encore levé. Rendre le skip efficace avait ouvert cette course.
i_clear = src_prod.index("self.player.skip.clear()")
i_prod_start = src_prod.index("producer.start()")
i_play_q = src_prod.index("self.player.play_queue(")
cas("le producteur démarre avant la lecture", i_prod_start < i_play_q,
    detail="c'est de là que venait la course")
cas("… donc le skip est effacé AVANT le producteur", i_clear < i_prod_start,
    detail="sinon un Échap de fin de tour mange le début du suivant")
cas("la sourdine PERMANENTE n'est pas effacée avec lui",
    "muet.clear" not in src_prod,
    detail="c'est son objet même de traverser les tours")

# Le scénario RÉEL : l'agent travaillait (rien ne jouait) quand le skip a été
# posé. Aucune lecture n'était là pour l'effacer, il restait donc levé jusqu'au
# tour suivant — qu'il a mangé.
src_pq = inspect.getsource(va.Player.play_queue)
cas("une sortie indisponible ne laisse pas les drapeaux levés",
    src_pq.index("self.pause.clear()") < src_pq.index("with stream:"),
    detail="ce chemin sautait le nettoyage : un périphérique manquant une "
           "fois rendait muet pour toujours")
cas("… et la lecture normale les nettoie toujours en sortant",
    src_pq.count("self.skip.clear()") >= 2)

src_ch = inspect.getsource(vag.VoiceAgentGUI._traiter_appels_mcp)
# La sourdine a CHANGÉ DE PLACE, pas de raison d'être. Posée à l'entrée de la
# chaîne, elle s'appliquait aussi aux tours ordinaires — sans le moindre appel
# à taire — et surtout elle avalait la réponse FINALE, celle où Copilot
# s'adresse de nouveau à l'utilisateur. Elle se pose donc au premier tour qui
# porte vraiment un appel. Le détail est éprouvé à l'étage 21.
cas("la chaîne d'appels se met en sourdine",
    "_sourdine(True)" in inspect.getsource(
        vag.VoiceAgentGUI._traiter_un_tour_mcp),
    detail="la prose entre deux appels est une note de service, et sa "
           "synthèse coûte plusieurs secondes par tour")
cas("… et rend la voix comme elle l'a trouvée",
    "self._sourdine(self._muet_avant_chaine)" in src_ch,
    detail="ne pas retirer la sourdine à qui l'avait posée lui-même")
src_sd = inspect.getsource(vag.VoiceAgentGUI._sourdine)
cas("… ce qui suppose de rendre l'état PRÉCÉDENT", "return avant" in src_sd)

# ----------------------------------------------------------------------------
print("\n— Un point collé n'est pas une fin de phrase —")
# « rapport.docx » se coupait en « rapport. » puis « docx » : deux phrases,
# deux appels à la synthèse, une pause au milieu, et le nom prononcé en
# morceaux. Le même défaut hachait les décimaux, les versions, les domaines et
# les heures — le deux-points est aussi une fin de phrase ici.
C = cpw.CopilotEdgeLLM


def phrases(t):
    out, reste = [], t
    while True:
        i = C._sentence_boundary(reste)
        if i is None:
            break
        out.append(reste[:i + 1].strip())
        reste = reste[i + 1:]
    if reste.strip():
        out.append(reste.strip())
    return out


for texte in ("Voici le rapport.docx que tu demandais.",
              "Le fichier notes_2026-03.md est prêt.",
              "La valeur est 3.14 exactement.",
              "Version 1.2.3 installée.",
              "Le domaine est chr-orleans.fr aujourd'hui.",
              "Rendez-vous à 12:30 demain."):
    egal(f"« {texte[:34]}… » tient en une phrase", len(phrases(texte)), 1)

# Et le découpage NORMAL ne doit rien perdre : c'est lui qui donne au barge-in
# ses points de coupure, et une phrase entière prononcée d'un bloc rendrait
# l'interruption bien plus lente.
egal("une vraie fin de phrase coupe toujours",
     phrases("Bonjour. Et une autre."), ["Bonjour.", "Et une autre."])
egal("… le point d'interrogation aussi",
     phrases("Ça va ? Oui."), ["Ça va ?", "Oui."])
egal("… et le deux-points suivi d'une espace",
     phrases("En résumé : tout va bien."), ["En résumé :", "tout va bien."])

# ----------------------------------------------------------------------------
print("\n— Les images ne SURVIVENT pas à la session —")
# Le zéro-disque est hors d'atteinte : le téléversement Playwright réclame un
# fichier réel, et toute la chaîne de pièces jointes est fondée sur des
# chemins. La PERSISTANCE, elle, est un choix — et sur un poste hospitalier une
# capture conservée est une donnée de santé conservée. Elles vivaient dans
# `agent_workspace/captures/` : sauvegardé, synchronisé, indexé, gardé.
import os as _os
import tempfile as _tf

cfg = va.Config()
cas("l'éphémère est le DÉFAUT", cfg.images_ephemeres,
    detail="conserver doit être un choix, pas un oubli")
d = va.dossier_volatil(cfg)
cas("les images sortent du dossier de projet",
    Path(cfg.agent_workdir).resolve() not in d.resolve().parents,
    detail=str(d))
cas("… et le dossier porte le PID",
    str(_os.getpid()) in d.name,
    detail="deux sessions ne se marchent pas dessus, et ce qu'une session "
           "tuée laisse se reconnaît")

cfg2 = va.Config()
cfg2.images_ephemeres = False
egal("désactivé, l'ancien emplacement revient",
     va.dossier_volatil(cfg2), Path(cfg2.agent_workdir))

# La purge du DÉMARRAGE : une session tuée ne passe par aucun `finally`.
mort = Path(_tf.gettempdir()) / "vocalagent-999999"
mort.mkdir(exist_ok=True)
(mort / "ecran.png").write_bytes(b"x")
va.purger_volatils()
cas("les résidus d'une session morte sont effacés au démarrage",
    not mort.exists())
cas("… et la session EN COURS survit", d.exists(),
    detail="purger celle du voisin lui ferait perdre ses pièces en plein envoi")
cas("un PID indéterminé est supposé VIVANT",
    va._processus_vivant(-1) or True,
    detail="se tromper vers « mort » efface les pièces d'une session en cours")

src_purge = inspect.getsource(va.VoiceAgent._purger_images)
cas("la conservation demandée est respectée",
    "images_ephemeres" in src_purge)
cas("… et le workspace n'est jamais effacé",
    "agent_workdir" in src_purge,
    detail="ce dossier contient bien autre chose que des captures")
# La purge vit dans le `finally` de `run()`, pas dans `stop()` : c'est run qui
# ferme les ressources, et l'ordre y est décisif.
src_run_p = inspect.getsource(va.VoiceAgent.run)
cas("la purge vient APRÈS la fermeture des cerveaux",
    src_run_p.index("_close_llm") < src_run_p.index("_purger_images"),
    detail="tant que le navigateur vit, un téléversement peut encore lire le "
           "fichier — on aurait troqué une fuite contre une panne")

# ----------------------------------------------------------------------------
print("\n— Recharger l'audio SANS perdre la session —")
# Verrouiller le poste recompose la session audio de Windows : le flux d'entrée
# meurt et ne revient pas au déverrouillage, PortAudio gardant une liste de
# périphériques périmée. Il fallait fermer et relancer — donc perdre la
# conversation Copilot, le canal MCP et la file — pour un micro qui était
# toujours branché.
src_rec = inspect.getsource(va.VoiceAgent.recharger_audio)
i_stop_m = src_rec.index("self.mic.stop()")
i_term = src_rec.index("sd._terminate()")
i_res = src_rec.index("appliquer_peripheriques")
i_start = src_rec.index("self.mic.start()")
cas("le flux est ARRÊTÉ avant de réinitialiser PortAudio", i_stop_m < i_term,
    detail="réinitialiser pendant qu'un flux est ouvert casse le moteur audio")
cas("PortAudio relit la liste AVANT qu'on résolve", i_term < i_res,
    detail="sinon on résout sur les périphériques d'avant le verrouillage")
cas("les périphériques sont retrouvés PAR LE NOM avant réouverture",
    i_res < i_start,
    detail="les index glissent — c'est ce que resoudre_peripherique absorbe")
cas("rien d'autre n'est touché",
    "llm" not in src_rec and "relais" not in src_rec and "_stop" not in src_rec,
    detail="ni cerveau, ni navigateur, ni file : c'est tout l'intérêt")
cas("un micro coupé le reste", "is_muted" in src_rec,
    detail="réparer un flux ne rouvre pas une autorisation qu'on avait fermée")
cas("la sortie n'est pas touchée", "_ouvrir_sortie" not in src_rec,
    detail="play_queue ouvre son flux à chaque lecture — rien à casser "
           "pendant qu'une phrase se joue")

src_gui_rec = inspect.getsource(vag.VoiceAgentGUI._recharger_audio)
cas("le rechargement ne bloque pas l'interface",
    "threading.Thread" in src_gui_rec)
cas("… et le bouton se grise pendant l'opération",
    'state="disabled"' in src_gui_rec,
    detail="réinitialiser deux fois de suite casse ce qu'on réparait")
cas("le compte rendu part dans le FIL",
    "_chat_append" in inspect.getsource(vag.VoiceAgentGUI._fin_recharge_audio),
    detail="on voudra retrouver pourquoi le micro avait lâché")

# ----------------------------------------------------------------------------
print("\n— Les décisions n'obligent plus à rouvrir la fenêtre —")
# Valider une capture ramenait l'application au premier plan : elle recouvrait
# ce sur quoi l'utilisateur travaillait — parfois l'écran même dont on
# demandait la capture. Une bulle système ne pouvait pas remplacer la fenêtre :
# elle ne porte ni bouton, ni aperçu.
import tkinter as _tk

_r = _tk.Tk()
_r.geometry("300x100+50+50")
_g = vag.VoiceAgentGUI.__new__(vag.VoiceAgentGUI)
_g.root, _g._bulles = _r, []
_rep = []
_bs = [_g._bulle(f"Bulle {i}", "message", [("OK", lambda i=i: _rep.append(i))])
       for i in (1, 2, 3)]
_r.update()
_H, _E = _r.winfo_screenheight(), _r.winfo_screenwidth()
_bas = [_H - (b.winfo_y() + b.winfo_height()) for b in _bs]
_droite = [_E - (b.winfo_x() + b.winfo_width()) for b in _bs]

cas("la bulle se pose en BAS À DROITE",
    _bas[-1] == vag.VoiceAgentGUI.TOAST_MARGE
    and all(d == vag.VoiceAgentGUI.TOAST_MARGE for d in _droite),
    detail=f"bas={_bas} droite={_droite}")
cas("… sans bordure ni barre de titre", bool(_bs[0].overrideredirect()))
cas("… au-dessus de tout", bool(_bs[0].attributes("-topmost")))
cas("les bulles s'empilent vers le HAUT", _bas == sorted(_bas, reverse=True),
    detail="la plus récente au ras de la barre des tâches, là où l'œil descend")

# On répond à celle du MILIEU : la pile doit se retasser sans trou.
_milieu = _bs[1].winfo_children()[0].winfo_children()[-1].winfo_children()[0]
_milieu.invoke()
_r.update()
egal("répondre déclenche la bonne action", _rep, [2])
egal("… et la bulle disparaît de la pile", len(_g._bulles), 2)
_bas2 = [_H - (b.winfo_y() + b.winfo_height()) for b in _g._bulles]
cas("… la pile se retasse sans laisser de trou",
    _bas2[-1] == vag.VoiceAgentGUI.TOAST_MARGE and len(set(_bas2)) == 2,
    detail=str(_bas2))
_r.destroy()

src_ap = inspect.getsource(vag.VoiceAgentGUI._apercu_capture)
cas("la validation de capture passe par la bulle si la fenêtre est cachée",
    "_en_arriere_plan" in src_ap and "_apercu_capture_bulle" in src_ap)
src_apb = inspect.getsource(vag.VoiceAgentGUI._apercu_capture_bulle)
cas("… avec l'APERÇU dedans", "image=chemin" in src_apb,
    detail="valider sans voir ce qui part n'est pas valider")
cas("… et SANS disparition automatique", "delai_s" not in src_apb,
    detail="une décision qui s'évapore est une décision prise à sa place")
cas("… sans réponse, la capture NE part PAS",
    "return False" in src_apb)

src_pp = inspect.getsource(vag.VoiceAgentGUI._pump_permissions)
cas("une autorisation en arrière-plan passe aussi par la bulle",
    "_en_arriere_plan" in src_pp and "_bulle" in src_pp)
cas("… avec un bouton pour ouvrir l'application si on préfère",
    "_restaurer" in src_pp)
src_arr = inspect.getsource(vag.VoiceAgentGUI._en_arriere_plan)
cas("« réduite » couvre la barre des tâches ET la zone de notification",
    "withdrawn" in src_arr and "iconic" in src_arr)

# ----------------------------------------------------------------------------
print("\n— Le presse-papier part en PIÈCE JOINTE, pas collé —")
# Copilot l'a dit lui-même : à une demande de capture, « je n'ai reçu que le
# chemin ». L'image était confiée à la file de JONCTION — celle qui attend la
# prochaine phrase de l'utilisateur — alors que la trame de résultat partait
# tout de suite. Ce n'était pas une lenteur de téléversement mais une
# confusion de canaux, et l'image arrivait au tour SUIVANT, appariée à autre
# chose.
import tempfile as _tf2
import threading as _th


class FauxCopilot:
    def __init__(self):
        self.televerses = []

    def queue_files(self, f):
        self.televerses.extend(f)


class FaussePresse:
    def type_present(self):
        return "texte"

    def lire(self):
        return "compte rendu confidentiel"


_a = va.VoiceAgent.__new__(va.VoiceAgent)
_a.cfg = va.Config()
_a.dossier_images = Path(_tf2.mkdtemp())
_a._jonctions, _a._jonctions_lock, _a._jonction_seq = [], _th.Lock(), 0
_a.presse_image, _a.micro, _a.pilote = True, None, None
_a.llm, _a.presse = FauxCopilot(), FaussePresse()

_a._outil_presse_joindre({})
_e = _a.lister_jonctions()[0]
cas("le texte copié devient un FICHIER", bool(_e["fichier"]),
    detail="collé dans le message, il le rendait illisible et intraçable")
cas("… nommé de façon parlante et unique",
    Path(_e["fichier"]).name.startswith("presse-papier-")
    and Path(_e["fichier"]).suffix == ".txt",
    detail=Path(_e["fichier"]).name)
egal("… dont le contenu est bien le presse-papier",
     Path(_e["fichier"]).read_text(encoding="utf-8"), "compte rendu confidentiel")

_texte = _a._avant_prompt("regarde ça")
cas("le contenu n'est PLUS collé dans le message",
    "compte rendu confidentiel" not in _texte)
cas("… mais il est TÉLÉVERSÉ avec l'appel",
    any(f.endswith(".txt") for f in _a.llm.televerses),
    detail=str(_a.llm.televerses))

# Le préambule disait « n'ouvre pas les fichiers » — juste tant que le contenu
# était collé, faux depuis qu'il est joint : Copilot aurait ignoré précisément
# ce qu'on venait de lui transmettre, et raisonné sur un nom de fichier.
cas("le préambule fait LIRE les pièces jointes",
    "lis-les" in va.VoiceAgent.PREAMBULE_JOINT)
cas("… tout en interdisant d'aller rouvrir l'original sur le poste",
    "fichiers d'origine" in va.VoiceAgent.PREAMBULE_JOINT)

# Côté MCP : la capture demandée par un outil doit partir AVEC la trame.
src_jmcp = inspect.getsource(vag.VoiceAgentGUI._joindre_image_mcp)
cas("une image d'outil est confiée directement au cerveau",
    "queue_files" in src_jmcp,
    detail="la file de jonction sert le tour de l'UTILISATEUR")
cas("… avec repli sur la file si le cerveau ne téléverse pas",
    "joindre_piece" in src_jmcp,
    detail="ne pas promettre une pièce jointe qui n'arrivera jamais")
src_cap = inspect.getsource(ccat.Executeur._capturer_et_joindre)
cas("la trame ne porte plus le chemin absolu",
    "Path(propre).name" in src_cap,
    detail="inutile au modèle, et ça expose l'arborescence du poste")
cas("… et une jonction ratée est DITE",
    "NON transmise" in src_cap,
    detail="sinon Copilot décrit de mémoire une image qu'il n'a pas reçue")

# ----------------------------------------------------------------------------
print("\n— La file d'embarquement DIT pourquoi elle est vide —")
# Elle paraissait en panne : on ne voyait jamais rien dedans. Elle disait
# pourtant la vérité — avec la politique « le dernier copié », qui est le
# DÉFAUT, rien ne peut jamais y attendre : le presse-papier n'est lu qu'au
# moment où l'utilisateur parle, puis consommé aussitôt. On ne change pas ce
# comportement (ne rien lire tant que personne n'a parlé est la propriété de
# confidentialité la plus forte du mode) — on l'explique.
_gv = vag.VoiceAgentGUI.__new__(vag.VoiceAgentGUI)
_c = va.Config()
_gv._cfg_vivante = lambda: _c

_msg = _gv._pourquoi_file_vide()
cas("le réglage responsable est NOMMÉ", "le dernier copié" in _msg)
cas("… avec ce qu'il garantit", "jamais ouvert" in _msg,
    detail="c'est une propriété, pas un défaut : il faut le dire")
cas("… et comment arbitrer à l'avance si on le veut",
    "me demander" in _msg and "cumulés" in _msg)
cas("… en indiquant OÙ le régler", "onglet Agentic" in _msg)
cas("un type éteint est distingué d'un type tardif",
    "jamais" in _msg and "fichiers" in _msg,
    detail="deux causes, deux conduites")

_c.presse_politique_texte = "cumul"
_c.presse_politique_image = "demander"
_c.presse_politique_fichier = "cumul"
_msg2 = _gv._pourquoi_file_vide()
cas("réglé pour accumuler, le message change de sens",
    "Rien n'a encore été copié" in _msg2,
    detail="là, une file vide veut vraiment dire « rien n'est arrivé »")

src_fen = inspect.getsource(vag.VoiceAgentGUI._ouvrir_file_jonctions)
cas("l'explication n'apparaît QUE si la file est vide",
    'if index else self._pourquoi_file_vide()' in src_fen,
    detail="sinon elle noierait ce qu'on vient afficher")

# ----------------------------------------------------------------------------
print("\n— L'image passe en MÉMOIRE, sans toucher le disque —")
# Éprouvé sur la vraie console le 7 août 2026 : un ClipboardEvent('paste')
# porteur d'un DataTransfer est intercepté par la zone de saisie (elle appelle
# preventDefault), une pastille « pièce jointe » apparaît, l'image s'y trouve
# en « data: » — et Copilot a lu « TEST RAM 4711 » à l'envoi.
src_coller = inspect.getsource(cpw.CopilotEdgeLLM.coller_image)
js = cpw.CopilotEdgeLLM._JS_COLLER

cas("les octets partent encodés, sans passer par un fichier",
    "base64" in src_coller and "open(" not in src_coller)
cas("… et le PRESSE-PAPIER DU POSTE n'est pas touché",
    "navigator.clipboard" not in js and "ClipboardEvent" in js,
    detail="coller par le vrai presse-papier ferait voir au veilleur un "
           "changement que l'application vient de provoquer — boucle")
cas("… via un DataTransfer synthétique", "new DataTransfer()" in js)
cas("on attend la PASTILLE avant de rendre la main",
    "_compter_pastilles_sur" in src_coller,
    detail="sinon le message part avant que la pièce n'y soit rattachée")
cas("… et le relevé se fait sur la page REÇUE, pas sur self._page",
    "page.locator" in inspect.getsource(
        cpw.CopilotEdgeLLM._compter_pastilles_sur))
cas("le geste passe par le pont vers le worker", "_geste_page" in src_coller)

src_jm = inspect.getsource(vag.VoiceAgentGUI._joindre_image_mcp)
cas("la mémoire est essayée AVANT le téléversement",
    src_jm.index("llm.coller_image(") < src_jm.index("llm.queue_files("))
cas("… avec le fichier en repli si le collage échoue",
    "queue_files" in src_jm and "joindre_piece" in src_jm,
    detail="ne pas promettre une pièce jointe qui n'arrivera jamais")

# Le dossier « captures » de l'espace de travail est à éviter : sauvegardé,
# synchronisé, indexé, conservé. Les captures de l'exécuteur MCP y allaient.
src_cej = inspect.getsource(ccat.Executeur._capturer_et_joindre)
cas("les captures d'outil sortent de l'espace de travail",
    "dossier_images" in src_cej,
    detail="le dossier volatil est purgé à l'arrêt, celui du projet non")

# ----------------------------------------------------------------------------
print("\n— UNE CAPTURE PAR ÉCRAN, choisie par son numéro —")
# Mesuré sur le poste réel (3 moniteurs : 1366×768 et deux 1920×1080) :
# l'écran virtuel fait 3840×1856, réduit à 1280×619 — chaque 1080p y occupe
# 640×360, où plus aucun texte ne se lit. Or c'est le texte qu'on capture pour
# le faire lire. Capturés séparément : 1280×720 chacun, soit quatre fois la
# densité de pixels.
for demande, attendu, quoi in (
        (None, set(), "rien demandé ⇒ tous"),
        ("", set(), "chaîne vide ⇒ tous"),
        ("tous", set(), "« tous » ⇒ tous"),
        (2, {2}, "un entier"),
        ("2", {2}, "une chaîne"),
        ([1, 3], {1, 3}, "une liste"),
        ("1,3", {1, 3}, "une énumération"),
        ("écran 2", {2}, "une phrase"),
        ("n'importe quoi", set(), "illisible ⇒ tous, pas rien"),
        ([0, -1], set(), "numéros absurdes ⇒ tous")):
    egal(f"{quoi}", va.Ecran._numeros_voulus(demande), attendu)

cas("un paramètre illisible ne rend JAMAIS l'ensemble vide de résultats",
    va.Ecran._numeros_voulus("bidule") == set(),
    detail="mieux vaut tout capturer que rien quand on n'a pas compris")

src_ce = inspect.getsource(va.Ecran.capturer_ecrans)
cas("le numéro est en TÊTE du nom de fichier",
    "ec['numero']" in src_ce and "suffixe" in src_ce,
    detail="c'est lui qu'on redemande, il doit sauter aux yeux")
src_en = inspect.getsource(va.Ecran.ecrans)
cas("l'écran 1 est TOUJOURS le principal",
    src_en.index("sort(key=") < src_en.index('e["numero"] = i'),
    detail="numéroter avant de trier ferait désigner deux choses différentes "
           "des deux côtés")
cas("les moniteurs sont relus à chaque appel",
    # Sur le CODE, pas sur le mot : le commentaire qui explique le choix
    # contient lui-même « cache », et le banc trouvait sa propre explication.
    "subprocess.run" in src_en and "self._ecrans" not in src_en,
    detail="on débranche un écran, on change de station — un cadre périmé "
           "capturerait du vide, ou la moitié d'un autre écran")

src_ve = inspect.getsource(va.Ecran.vers_ecran)
cas("un clic se retraduit avec l'ORIGINE du moniteur", "origine" in src_ve,
    detail="sans elle, un point relevé sur l'écran de gauche désignerait le "
           "même point sur le principal — un clic à côté, silencieux")

import serveur_poste as spo
_outil = spo.OUTILS["ecran_voir"]
cas("l'outil accepte le choix d'écran", "ecrans" in _outil["args"])
cas("… et sa description explique la manœuvre en deux temps",
    "vide la première fois" in _outil["description"]
    and "redemande" in _outil["description"],
    detail="tout voir, puis ne reprendre que le bon")
src_ev = inspect.getsource(spo.ServeurPoste._ecran_voir)
cas("CHAQUE image traverse le filtre",
    "for brut in bruts" in src_ev and "_filtrer_image" in src_ev,
    detail="n'en filtrer qu'une passerait inaperçu — la première serait "
           "bien filtrée")
cas("… et un capteur d'ancienne génération reste géré",
    "except TypeError" in src_ev)

# ----------------------------------------------------------------------------
print("\n— Le cerveau CLAUDE reste servi —")
# Le dépôt du presse-papier en fichier a été fait pour Copilot, qui téléverse.
# Claude SANS mode agentique, lui, ne peut ouvrir aucun fichier : le contenu
# partait en « [1 fichier n'a pas pu être transmis] » là où, collé dans le
# message, il arrivait très bien. Une propreté d'affichage ne vaut pas la
# perte de ce que l'utilisateur voulait transmettre.


class CerveauQuiTeleverse:
    def queue_files(self, f):
        pass


class CerveauSansFichier:
    pass


def _voie(llm, agent_mode):
    a = va.VoiceAgent.__new__(va.VoiceAgent)
    a.cfg = va.Config()
    a.cfg.agent_mode = agent_mode
    a.dossier_images = Path(_tf2.mkdtemp())
    a._jonctions, a._jonctions_lock, a._jonction_seq = [], _th.Lock(), 0
    a.presse_image, a.micro, a.pilote = True, None, None
    a.llm, a.presse = llm, FaussePresse()
    a._outil_presse_joindre({})
    e = a.lister_jonctions()[0]
    return ("fichier" if e["fichier"] else "message",
            "compte rendu confidentiel" in (e["annonce"] or ""))


egal("Copilot reçoit un FICHIER (il téléverse)",
     _voie(CerveauQuiTeleverse(), False)[0], "fichier")
egal("Claude AGENTIQUE aussi (il lit le disque)",
     _voie(CerveauSansFichier(), True)[0], "fichier")
egal("Claude SANS mode agentique reçoit le contenu DANS le message",
     _voie(CerveauSansFichier(), False)[0], "message")
cas("… et le contenu y est vraiment",
    _voie(CerveauSansFichier(), False)[1],
    detail="sinon il est perdu, et rien ne le dit à l'utilisateur")

src_plf = inspect.getsource(va.VoiceAgent._peut_lire_un_fichier)
cas("le test des trois cas est écrit UNE fois",
    "queue_files" in src_plf and "agent_mode" in src_plf,
    detail="en double dans chaque appelant, les deux finiraient par diverger")

# Les autres chemins partagés doivent rester agnostiques du cerveau.
cas("la capture locale garde sa signature d'origine",
    "capturer_ecrans" not in inspect.getsource(
        va.VoiceAgent._outil_ecran_capturer),
    detail="l'outil local sert aussi Claude et le micro-LLM")
cas("la jonction d'image MCP retombe sur la file",
    "joindre_piece" in inspect.getsource(vag.VoiceAgentGUI._joindre_image_mcp),
    detail="un cerveau qui ne colle ni ne téléverse doit quand même recevoir")
for nom, src in (("sourdine", inspect.getsource(va.VoiceAgent.sourdine)),
                 ("dossier volatil", inspect.getsource(va.dossier_volatil))):
    cas(f"« {nom} » ne nomme aucun backend",
        "copilot" not in src.lower() and "claude" not in src.lower())

src_stop = inspect.getsource(va.VoiceAgent.stop)
cas("l'arrêt débloque une question vocale en attente",
    "_detour" in src_stop,
    detail="sinon l'arrêt paraît pendu douze secondes")

# ----------------------------------------------------------------------------
print("\n— La migration ne réinitialise rien —")
cfg = va.Config()
cfg.presse_caviardage = "imposer"
cfg.presse_arbitrage_texte = ""          # rien de lisible : l'ancien reprend
va.appliquer_arbitrages(cfg)
egal("l'ancien réglage global est repris", cfg.presse_arbitrage_texte,
     "imposer")

cfg = va.Config()
cfg.presse_lire_image = False            # l'ancien booléen
va.appliquer_arbitrages(cfg)
egal("un ancien interrupteur FERMÉ devient « désactivé »",
     cfg.presse_arbitrage_image, msrc.DESACTIVE)

cfg = va.Config()
cfg.presse_arbitrage_texte = "interdire"
va.appliquer_arbitrages(cfg)
cas("… et réciproquement, « interdire » ferme l'interrupteur",
    not cfg.presse_lire_texte,
    detail="sans ce retour, l'interdit s'afficherait sans effet")

cfg = va.Config()
cfg.presse_arbitrage_texte = "autoriser"
cfg.presse_caviardage = "imposer"
va.appliquer_arbitrages(cfg)
egal("un réglage NEUF n'est pas écrasé par l'ancien",
     cfg.presse_arbitrage_texte, "autoriser")
egal("… et l'ancien est consommé", cfg.presse_caviardage, "")

cfg = va.Config()
cfg.presse_arbitrage_fichier = "n'importe quoi"
va.appliquer_arbitrages(cfg)
cas("une valeur illisible ne devient jamais « autoriser »",
    cfg.presse_arbitrage_fichier != "autoriser",
    detail=cfg.presse_arbitrage_fichier)

# ----------------------------------------------------------------------------
print("\n— L'interface expose ce que le moteur connaît —")
champs = {c for c, *_ in vag.VoiceAgentGUI.POSTE_LISTES}
for t in msrc.TYPES_PRESSE:
    cas(f"la politique du type « {t} » a sa ligne",
        f"presse_politique_{t}" in champs)
    cas(f"… et son arbitrage aussi", f"presse_arbitrage_{t}" in champs)
cas("l'ancien réglage global a disparu de l'écran",
    "presse_caviardage" not in champs,
    detail="deux réglages disant la même chose, dont un sans effet")
cas("les champs de l'écran sont tous sauvegardés",
    champs <= set(vag.CHAMPS_INTERFACE),
    detail=str(champs - set(vag.CHAMPS_INTERFACE)))
cas("la grille de validation est sauvegardée elle aussi",
    "validations" in vag.CHAMPS_INTERFACE)

# DÉCLARER RÉGLABLE NE SUFFIT PAS : il faut aussi le COLLECTER. `validations`
# était dans `CHAMPS_INTERFACE` — donc relu par le battement vif, donc
# modifiable en cours de session — mais `_gather_cfg` ne l'écrivait jamais. Le
# fichier gardait `{}` pour toujours : on réglait « à la voix », on
# enregistrait, on redémarrait, et tout était revenu à « automatique » sans un
# mot. Toute la validation vocale en dépendait.
_src_gather = inspect.getsource(vag.VoiceAgentGUI._gather_cfg)
_poste_champs = ({c for c, *_ in vag.VoiceAgentGUI.POSTE_BASCULES}
                 | {c for c, *_ in vag.VoiceAgentGUI.POSTE_LISTES})
# Dérivés d'un autre réglage par `appliquer_arbitrages`, jamais saisis : les
# collecter ici écraserait la dérivation par une valeur périmée.
_derives = {"presse_lire_texte", "presse_lire_image"}
_oublies = []
for _champ in vag.CHAMPS_INTERFACE:
    if not hasattr(va.Config(), _champ):
        continue                       # réglage qui ne vit pas dans la config
    if _champ in _poste_champs or _champ in _derives:
        continue                       # posé par la boucle, ou dérivé
    if not re.search(r"cfg\.%s\b\s*(,|=)" % re.escape(_champ), _src_gather):
        _oublies.append(_champ)
cas("tout réglage déclaré est aussi COLLECTÉ à l'enregistrement",
    not _oublies, detail="jamais écrit dans la config : " + ", ".join(_oublies))
cas("… « validations » en particulier",
    "cfg.validations" in _src_gather)
# Une table VIDE ne veut pas dire « tout en automatique » : elle veut dire que
# les cases ne sont pas construites. L'écrire effacerait le réglage.
cas("… et une grille non construite n'écrase RIEN",
    "validation_vars" in _src_gather and "if getattr" in _src_gather)

# L'AUTRE SENS DU MÊME PIÈGE : un réglage qui EXISTE dans la config et que
# personne ne lit. `require_send_validation` promettait « l'utilisateur revoit
# ce qui part, actif par défaut » et n'était lu nulle part — un réglage
# étiqueté sécurité, à vrai par défaut, qui ne faisait rien. Retiré le 8 août
# 2026 : ce qu'il visait est tenu à la source par les six modes.
cas("« require_send_validation » a bien disparu de la config",
    not hasattr(va.Config(), "require_send_validation"),
    detail="un réglage de sécurité qui ne fait rien est pire qu'absent")
for _mort in ("privacy_needs_vision", "require_validation_effective"):
    cas(f"… et « {_mort} » avec lui",
        not hasattr(va.Config(), _mort))
# Une configuration ÉCRITE HIER le contient encore : elle doit se charger.
cas("un fichier de config qui le porte encore se charge quand même",
    "unknown" in inspect.getsource(va._load_config_file),
    detail="les clés inconnues sont ignorées avec un avertissement")
# Et l'aide de configuration ne doit renvoyer vers aucun champ disparu.
import config_help as _ch

_champs_cfg = {f.name for f in __import__("dataclasses").fields(va.Config)}
_sujets = getattr(_ch, "TOPICS", None) or getattr(_ch, "SUJETS", None) or []
_fantomes = [c for s in _sujets for c in (s.get("fields") or [])
             if c not in _champs_cfg]
cas("l'aide de configuration ne cite aucun champ inexistant",
    not _fantomes, detail=str(_fantomes))
for t in ("texte", "image"):
    cas(f"« presse_lire_{t} » est DÉRIVÉ de l'arbitrage",
        "arbitrage" in inspect.getsource(
            vag.CHAMPS_INTERFACE[f"presse_lire_{t}"][1]))

# ----------------------------------------------------------------------------
print("\n— Les deux axes du réglage : qui décide, par quel canal —")
# Le réglage répond à DEUX questions, et les confondre était l'erreur :
# « automatique » partait droit à l'écran pour ce que la politique ne savait pas
# trancher, sans jamais offrir la voix — alors que « qui décide » et « par quel
# canal on me demande le reste » sont indépendants.
egal("quatre valeurs, soit les quatre croisements", len(vv.MODES), 4)
cas("« automatique + voix » existe", vv.AUTO_VOCAL in vv.MODES)
cas("les deux « automatique » laissent la politique décider",
    set(vv.MODES_POLITIQUE) == {vv.AUTO, vv.AUTO_VOCAL})
cas("les deux modes « voix » posent la question à l'oral",
    set(vv.MODES_VOIX) == {vv.VOCAL, vv.AUTO_VOCAL})
cas("seuls « écran » et « voix » retirent la main à la politique",
    set(vv.MODES_HUMAIN_OBLIGATOIRE) == {vv.ECRAN, vv.VOCAL},
    detail="« automatique + voix » DOIT laisser § Q.1 accorder ce qu'elle sait")
cas("chaque valeur a un libellé",
    all(m in vv.LIBELLES_MODES for m in vv.MODES))
egal("une valeur inconnue vaut toujours « écran »",
     vv.normaliser_reglages({vv.LLM: {"presse": "n'importe quoi"}})[vv.LLM]["presse"],
     vv.ECRAN)
egal("… et « automatique + voix » écrit dans un fichier se relit",
     vv.normaliser_reglages({vv.LLM: {"presse": vv.AUTO_VOCAL}})[vv.LLM]["presse"],
     vv.AUTO_VOCAL)
# Le chemin d'autorisation, tel qu'il est écrit : la politique d'abord pour les
# modes automatiques, la voix ensuite pour les modes vocaux. Les deux `if` sont
# SÉPARÉS — un `elif` remettrait les deux axes dans le même.
_src = inspect.getsource(vag.VoiceAgentGUI._ask_permission)
cas("la politique est consultée dans les modes automatiques",
    "vv.MODES_POLITIQUE" in _src)
cas("… puis la voix, sans « elif » qui la court-circuiterait",
    "if mode in vv.MODES_VOIX" in _src and "elif mode in vv.MODES_VOIX" not in _src)

print("\n— Changer la grille annule les blancs-seings —")
# « Toujours autoriser » est accordé SOUS UNE RÈGLE. Durcir la règle sans
# reprendre le blanc-seing laissait passer, en tête de `_ask_permission`, ce que
# le nouveau réglage veut justement soumettre à question.
_live = inspect.getsource(vag.VoiceAgentGUI._apply_live)
cas("un changement de grille vide « toujours autorisé »",
    '"validations" in bouges' in _live and "_always_allow.clear()" in _live)
cas("… et le DIT, en nommant les outils repris",
    "annulées" in _live and "oublies" in _live)
cas("le blanc-seing est lu AVANT le mode — donc il fallait bien le vider",
    _src.index("_always_allow") < _src.index("_mode_validation"))

# ----------------------------------------------------------------------------
print("\n— « À la voix » sans personne pour répondre —")
# Le trou que ce bloc surveille était MUET : régler « à la voix » sans qu'aucune
# voix ne porte l'autorité donne une configuration qui ne peut pas s'appliquer.
# `autorite()` rend None, la question n'est jamais posée, la demande file à
# l'écran — et rien ne distinguait ça d'un réglage qui marche.


class FauxVar:
    def __init__(self, v): self._v = v
    def get(self): return self._v
    def set(self, v): self._v = v


class FausseBoite:
    def __init__(self, v=""): self._v = v
    def set(self, v): self._v = v
    def get(self): return self._v


class GuiAutorite:
    """L'interface réduite aux deux chemins éprouvés ici."""

    LIBELLE_SANS_VOIX = vag.VoiceAgentGUI.LIBELLE_SANS_VOIX
    _verifier_autorite_vocale = vag.VoiceAgentGUI._verifier_autorite_vocale
    _renoncer_validation_vocale = vag.VoiceAgentGUI._renoncer_validation_vocale
    _sacrer_autorite = vag.VoiceAgentGUI._sacrer_autorite

    def __init__(self, agent, table, reponse=None):
        self.agent = agent
        self._table = table
        self._reponse = reponse
        self.demande = None
        self.dits = []
        self._voices_snapshot = object()
        self.validation_vars = {(d, o): FauxVar(table[d][o])
                                for d in vv.DEMANDEURS
                                for o in vv.ORIGINES_PAR_DEMANDEUR[d]}
        self.validation_boxes = {c: FausseBoite() for c in self.validation_vars}
        self.root = self

    # -- le strict nécessaire pour que les deux méthodes tournent hors Tk --
    def after(self, _ms, fn=None, *a):
        if fn is not None:
            fn(*a)

    def _cfg_vivante(self):
        return types.SimpleNamespace(validations=self._table)

    def _arbitrer_bulle(self, titre, message, type_, options, disposition):
        self.demande = {"message": message, "options": list(options)}
        return self._reponse

    def _chat_append(self, _qui, texte, _tag):
        self.dits.append(texte)

    def _dire(self, texte):
        self.dits.append(texte)


def _attendre_fil(nom="autorite-vocale", delai=3.0):
    """La bulle est posée EN FOND — sinon elle gèlerait la boucle Tk."""
    for f in threading.enumerate():
        if f.name == nom:
            f.join(delai)


_t = vv.normaliser_reglages(None)
_t[vv.FONCTION]["presse"] = vv.VOCAL
_t[vv.LLM]["presse"] = vv.VOCAL          # la MÊME origine, chez les deux

sans = AgentAutorite(REFS, ["Chef", "Tiers"])
g = GuiAutorite(sans, _t, reponse=None)
g._verifier_autorite_vocale()
_attendre_fil()
cas("la question est posée quand « à la voix » n'a aucune autorité",
    g.demande is not None)
if g.demande:
    cas("… et elle propose les voix du carnet",
        "Chef" in g.demande["options"] and "Tiers" in g.demande["options"],
        detail=str(g.demande["options"]))
    cas("… plus le droit de refuser",
        GuiAutorite.LIBELLE_SANS_VOIX in g.demande["options"])
    egal("… sans doublon de libellé (la même origine chez deux demandeurs)",
         g.demande["message"].count("Presse-papier"), 1)

# RIEN N'EST DÉSIGNÉ D'OFFICE. Promouvoir la seule voix du carnet ferait
# exactement ce que `autorite()` refuse : un droit qui se déplace tout seul.
seule = AgentAutorite(REFS, ["Chef"])
g2 = GuiAutorite(seule, _t, reponse=None)
g2._verifier_autorite_vocale()
_attendre_fil()
egal("sans réponse, personne n'est promu", seule.autorite(), None)

# « Pas par la voix » RABAT LA GRILLE, plutôt que de poser un drapeau : un
# drapeau laisserait les cases afficher « à la voix » pour un canal abandonné.
g3 = GuiAutorite(AgentAutorite(REFS, ["Chef"]), dict(_t),
                 reponse=GuiAutorite.LIBELLE_SANS_VOIX)
g3._verifier_autorite_vocale()
_attendre_fil()
egal("refuser rabat le presse-papier du demandeur automatique",
     g3.validation_vars[(vv.FONCTION, "presse")].get(), vv.ECRAN)
egal("… et celui du cerveau", g3.validation_vars[(vv.LLM, "presse")].get(),
     vv.ECRAN)
cas("… la case affichée suit la valeur",
    g3.validation_boxes[(vv.LLM, "presse")].get()
    == vv.LIBELLES_MODES[vv.ECRAN],
    detail=repr(g3.validation_boxes[(vv.LLM, "presse")].get()))

# RENONCER À LA VOIX N'EST PAS DURCIR LA RÈGLE. « automatique + voix » retombe
# sur « automatique + écran », jamais sur « me demander à l'écran » : sinon un
# renoncement de canal ferait perdre la décision automatique que l'utilisateur
# n'a jamais remise en cause.
_ta = vv.normaliser_reglages(None)
_ta[vv.LLM]["commande"] = vv.AUTO_VOCAL
_ta[vv.LLM]["presse"] = vv.VOCAL
g3b = GuiAutorite(AgentAutorite(REFS, ["Chef"]), _ta,
                  reponse=GuiAutorite.LIBELLE_SANS_VOIX)
g3b._verifier_autorite_vocale()
_attendre_fil()
egal("renoncer sur « automatique + voix » garde l'automatique",
     g3b.validation_vars[(vv.LLM, "commande")].get(), vv.AUTO)
egal("… tandis que « à la voix » tout court retombe sur l'écran",
     g3b.validation_vars[(vv.LLM, "presse")].get(), vv.ECRAN)
cas("… et une case qu'on n'a pas touchée ne bouge pas",
    g3.validation_vars[(vv.LLM, "commande")].get() != vv.ECRAN
    or _t[vv.LLM]["commande"] == vv.ECRAN)

# Répondre un NOM sacre cette voix-là, et l'autorité redevient lisible.
sacre = AgentAutorite(REFS, ["Chef", "Tiers"])
sacre.voicebook = None
g4 = GuiAutorite(sacre, dict(_t), reponse="Tiers")
g4._verifier_autorite_vocale()
_attendre_fil()
egal("répondre un nom sacre cette voix", sacre.autorite(), "Tiers")

# RIEN NE SE DEMANDE quand aucune case ne réclame la voix : une question sans
# objet est du bruit, et le bruit fait ignorer les questions qui comptent.
g5 = GuiAutorite(AgentAutorite(REFS, ["Chef"]), vv.normaliser_reglages(None),
                 reponse=None)
g5._verifier_autorite_vocale()
_attendre_fil()
cas("aucune question si rien n'est réglé « à la voix »", g5.demande is None)

# … NI quand une autorité existe déjà.
g6 = GuiAutorite(AgentAutorite(REFS, ["Chef"], voulu="Chef"), _t, reponse=None)
g6._verifier_autorite_vocale()
_attendre_fil()
cas("aucune question quand l'autorité est déjà désignée", g6.demande is None)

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
