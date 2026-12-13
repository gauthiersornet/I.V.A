#!/usr/bin/env python3
"""
Acceptation de la CAPTURE, de la RETOUCHE et de la VALIDATION VOCALE — étage 26.

Trois défauts signalés à l'usage, et qui se tenaient :

  • la capture disait passer par « l'outil Windows » alors qu'elle passait déjà
    par celui de l'application — un libellé qui ment sur le chemin emprunté
    fait chercher la panne au mauvais endroit ;
  • on pouvait recadrer OU caviarder, jamais les deux, et l'éditeur d'image du
    projet n'avait AUCUN appelant : écrit, jamais branché ;
  • une réponse vocale d'un mot (« oui ») ne pouvait pas être vérifiée par
    empreinte — il faut une demi seconde d'audio — et le code concluait
    « identité non établie », donc REFUS, donc l'énoncé était jeté sans
    consommer la question. Elle expirait ensuite en silence.

    python tests/etage26_capture_retouche.py
"""

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import image_editor as ie
import validation_vocale as vv
import voice_agent as va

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
print("CAPTURE, RETOUCHE ET VALIDATION VOCALE — self-test")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— La capture ne passe PAS par l'outil de Windows —")
# Celui-ci sert déjà au presse-papier ; deux chemins qui déposent au même
# endroit finissent par se marcher dessus — c'est ce qui produisait les
# captures en double.
for mode, libelle in va.VoiceAgent.CAPTURE_LIBELLES.items():
    cas(f"« {mode} » n'invoque pas Windows",
        "windows" not in libelle.lower(), detail=libelle)
cas("« partiel » dit que l'outil est celui de l'application",
    "application" in va.VoiceAgent.CAPTURE_LIBELLES["partiel"])
cas("le mode « retouche » existe",
    "retouche" in va.VoiceAgent.CAPTURE_MODES)
cas("… et il annonce les DEUX gestes",
    all(m in va.VoiceAgent.CAPTURE_LIBELLES["retouche"]
        for m in ("recadrer", "caviarder")))
cas("chaque mode a son libellé",
    all(m in va.VoiceAgent.CAPTURE_LIBELLES
        for m in va.VoiceAgent.CAPTURE_MODES))

# ----------------------------------------------------------------------------
print("\n— L'outil d'image : un seul, pour les trois gestes —")
egal("trois gestes", len(ie.OUTILS), 3)
for outil in (ie.RECADRER, ie.CAVIARDER, ie.ANNOTER):
    cas(f"« {outil} » est offert", outil in ie.OUTILS)
    cas(f"… avec son libellé", outil in ie.LIBELLES)
    cas(f"… et son explication", outil in ie.AIDES)
cas("le caviardage est annoncé comme DESTRUCTIF",
    "remplac" in ie.AIDES[ie.CAVIARDER].lower(),
    detail="des pixels recouverts se retirent, des pixels remplacés non")
cas("le recadrage dit que le reste ne part PAS",
    "ne partira pas" in ie.AIDES[ie.RECADRER])
src = inspect.getsource(ie.EditeurImage)
cas("le tracé revient à la PLEINE RÉSOLUTION",
    "_echelle" in src and "/ s" in src,
    detail="masquer aux coordonnées de l'aperçu masquerait à côté")
cas("Échap RENONCE, il ne valide pas",
    "<Escape>" in src and "_renoncer" in src,
    detail="sur une fenêtre de confidentialité, sortir ne doit rien envoyer")
cas("fermer la fenêtre renonce aussi", "WM_DELETE_WINDOW" in src)
cas("un geste peut être EXIGÉ", "exiger_geste" in src)
cas("… et annuler le dernier geste le redemande",
    "self._touche = False" in src)
src_ret = inspect.getsource(ie.retoucher)
cas("renoncer rend None, jamais l'original",
    "None" in src_ret and "rien ne part" in src_ret)
cas("le nom historique reste appelable", callable(ie.edit_image))

# ----------------------------------------------------------------------------
print("\n— Les modes de capture s'appliquent —")


class FauxEcran:
    def __init__(self, retouche=None, valide=None, selection=None):
        self.retouche_cb = retouche
        self.validation_cb = valide
        self.selection_cb = selection

    def capturer(self):
        return Path("capture.png")

    def recadrer(self, chemin, region):
        return chemin


def agent(mode, **kw):
    a = object.__new__(va.VoiceAgent)
    a.cfg = va.Config()
    a.cfg.capture_mode = mode
    a.ecran = FauxEcran(**kw)
    return a


chemin, refus = va.VoiceAgent._prendre_capture(agent("off"))
cas("« off » refuse", chemin is None, detail=refus)
chemin, refus = va.VoiceAgent._prendre_capture(agent("plein"))
cas("« plein » passe sans rien demander", chemin is not None, detail=refus)

vus = []
chemin, refus = va.VoiceAgent._prendre_capture(
    agent("retouche", retouche=lambda c: vus.append(c) or "retouchee.png"))
cas("« retouche » ouvre l'outil", vus, detail=str(vus))
egal("… et c'est l'image RETOUCHÉE qui part", str(chemin), "retouchee.png")

chemin, refus = va.VoiceAgent._prendre_capture(
    agent("retouche", retouche=lambda c: None))
cas("renoncer à la retouche ne transmet RIEN", chemin is None, detail=refus)
cas("… et le motif le dit", "abandonn" in refus, detail=refus)
chemin, refus = va.VoiceAgent._prendre_capture(agent("retouche"))
cas("« retouche » sans interface refuse plutôt que d'envoyer brut",
    chemin is None, detail=refus)

# ----------------------------------------------------------------------------
print("\n— Le caviardage MANUEL, sans aucun modèle —")
# « redact » exige un VLM : sur un poste sans modèle de vision affecté, il ne
# caviardait rien — il refusait tout envoi. Protecteur, mais inutilisable.
cas("le régime « manuel » est documenté",
    "manuel" in inspect.getsource(va.Config))
src_filtre = inspect.getsource(va.VoiceAgent.filtrer_image)
cas("il passe par l'outil de l'application", "retouche_cb" in src_filtre)
cas("il EXIGE un geste", "True" in src_filtre and "retoucher(str(chemin), True)"
    in src_filtre)
cas("renoncer ne transmet rien", "caviardage abandonné" in src_filtre)
cas("sans interface, il refuse", "aucune\n" in src_filtre
    or "aucune " in src_filtre)
cas("« redact » sans modèle ORIENTE vers « manuel »",
    "« manuel » caviarde sans" in src_filtre,
    detail="refuser sans dire quoi faire laisse l'utilisateur bloqué")
src_joindre = inspect.getsource(va.VoiceAgent._joindre_image)
cas("une image caviardée à la main est annoncée « caviardée »",
    '"redact", "manuel"' in src_joindre)

# ----------------------------------------------------------------------------
print("\n— UNE RÉPONSE COURTE NE PEUT PAS ÊTRE VÉRIFIÉE —")
# Le défaut central : « oui » fait ~250 ms, l'empreinte vocale en exige 500.


class FauxGate:
    available = True

    def __init__(self, refs):
        self.user_embeddings = refs

    def _embed(self, audio):
        # LA VRAIE RÈGLE de l'embedder : rien en dessous d'une demi seconde.
        if audio is None or len(audio) < va.SR // 2:
            return None
        return np.array([1.0, 0.0, 0.0])


class Agent(va.VoiceAgent):
    def __init__(self, noms, chef, refs):
        self.cfg = va.Config()
        self.speaker_names = list(noms)
        self.voice_roles = {chef: va.VoiceAgent.ROLE_AUTHORITY}
        self.gate = FauxGate(refs)


REFS = {"Chef": np.array([1.0, 0.0, 0.0]), "Tiers": np.array([0.0, 1.0, 0.0])}
a = Agent(["Chef", "Tiers"], "Chef", REFS)

court = np.zeros(va.SR // 5, np.float32)         # 200 ms — un « oui »
verdict, motif = a.verifier_autorite(court, None)
cas("une réponse trop brève donne un DOUTE, pas un refus", verdict is None,
    detail=f"{verdict} — {motif}")
cas("… et le motif dit POURQUOI", "brève" in motif and "500" in motif,
    detail=motif)
cas("… ce qui fera REPOSER la question au lieu de la laisser mourir",
    "redemande" in motif, detail=motif)

long_ = np.zeros(va.SR, np.float32)              # 1 s — vérifiable
verdict, motif = a.verifier_autorite(long_, None)
cas("une phrase entière est vérifiable", verdict is True, detail=motif)

# Rien d'audible du tout : ce n'est pas un doute, c'est une absence.
verdict, motif = a.verifier_autorite(None, None)
cas("sans audio ni étiquette, l'identité n'est pas établie", verdict is False,
    detail=motif)
verdict, motif = a.verifier_autorite(None, "Tiers")
cas("une étiquette étrangère refuse", verdict is False, detail=motif)
verdict, motif = a.verifier_autorite(None, "Chef")
cas("… et l'étiquette de l'autorité accorde", verdict is True, detail=motif)

src_boucle = inspect.getsource(va.VoiceAgent.run)
cas("ce qu'on a entendu est JOURNALISÉ, quel que soit le verdict",
    "Réponse entendue" in src_boucle,
    detail="sans trace, on ne sait pas si c'est le micro, Whisper ou l'identité")

# ----------------------------------------------------------------------------
print("\n— UNE QUESTION DOIT S'ENTENDRE COMME UNE QUESTION —")
# La synthèse vocale ne monte pas en fin de phrase : « Tu me laisses faire ? »
# sort comme une affirmation, et rien ne dit qu'on attend un accord.
import random

for graine in range(12):
    r = random.Random(graine)
    q = vv.phrase_demande(vv.LLM, "voir ton écran", r)
    if not q.endswith(vv.CONSIGNE_ACCORD):
        cas("toute demande d'autorisation porte la consigne de réponse",
            False, detail=q)
        break
else:
    cas("toute demande d'autorisation porte la consigne de réponse", True)
cas("la consigne est un IMPÉRATIF, pas une question",
    "Réponds" in vv.CONSIGNE_ACCORD, detail=vv.CONSIGNE_ACCORD)
cas("… et elle appelle une phrase, pas un mot",
    "j'autorise" in vv.CONSIGNE_ACCORD,
    detail="un mot seul est trop court pour vérifier la voix")
q = vv.phrase_demande(vv.FONCTION, "du texte", random.Random(1))
cas("l'embarquement a SA consigne, dans son vocabulaire",
    q.endswith(vv.CONSIGNE_EMBARQUEMENT), detail=q)
cas("on ne dit pas « j'autorise » à un presse-papier",
    "autorise" not in vv.CONSIGNE_EMBARQUEMENT,
    detail=vv.CONSIGNE_EMBARQUEMENT)

# La relance d'IDENTITÉ demande une phrase entière : c'est presque toujours la
# brièveté qui a bloqué, et redemander « oui ou non ? » obtiendrait le même
# « oui » invérifiable trois fois de suite.
for graine in range(8):
    p = vv.phrase_identite(random.Random(graine))
    if "phrase entière" not in p:
        cas("la relance d'identité demande une phrase entière", False,
            detail=p)
        break
else:
    cas("la relance d'identité demande une phrase entière", True)
cas("… en expliquant que c'est une question de longueur",
    "trop court" in vv.phrase_identite(random.Random(0)))

# Les formes longues sont comprises — sinon la consigne enverrait dans le mur.
for texte, attendu in ((("oui j'autorise"), True),
                       ("non je refuse", False),
                       ("oui emporte-le", True),
                       ("non laisse", False),
                       ("oui", True), ("non", False),
                       ("je ne sais pas trop", None)):
    egal(f"« {texte} »", vv.interpreter(texte), attendu)

# ----------------------------------------------------------------------------
print("\n— UN APPEL D'OUTIL RÉPOND TOUJOURS —")
import serveur_poste as sp
import voice_agent_gui as vag

src_capt = inspect.getsource(vag.VoiceAgentGUI._capturer_ecran_mcp)
cas("la capture demandée par Copilot suit la POLITIQUE de capture",
    "_prendre_capture" in src_capt,
    detail="sinon le demandeur le plus distant contourne le réglage")
cas("… et un refus rend son MOTIF", "aucune image ne t'est transmise"
    in src_capt)
src_voir = inspect.getsource(sp.ServeurPoste._ecran_voir)
cas("le serveur transmet le motif du capteur", "motif_capteur" in src_voir)
cas("… y compris quand rien n'a été capturé",
    "motif_capteur or" in src_voir)
src_tour = inspect.getsource(vag.VoiceAgentGUI._traiter_un_tour_mcp)
cas("un résultat qui ne peut pas partir est DIT à l'utilisateur",
    "n'ont PAS pu être" in src_tour,
    detail="sans canal, Copilot enchaîne comme si l'appel avait abouti")

# ----------------------------------------------------------------------------
print("\n— Les blocs de droits MCP se replient —")
for nom in ("_mcp_plier", "_mcp_afficher_pli"):
    cas(f"l'interface porte « {nom} »", hasattr(vag.VoiceAgentGUI, nom))
src_pli = inspect.getsource(vag.VoiceAgentGUI._mcp_afficher_pli)
cas("replié, le bloc annonce COMBIEN de droits il cache",
    "droit(s) à régler" in src_pli)
src_bloc = inspect.getsource(vag.VoiceAgentGUI._build_bloc_mcp)
cas("un serveur activé s'ouvre, un serveur éteint reste fermé",
    '"ouvert": bool(actif)' in src_bloc)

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
