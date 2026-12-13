#!/usr/bin/env python3
"""
Acceptation de l'ARBITRAGE PAR NOTIFICATION — étage 22.

Copilot pouvait proposer des solutions, mais seulement en les DISANT : la
réponse repassait par la voix, la transcription et le tour suivant — trois
occasions de perdre « la deuxième » ou « les deux premières ». Pour un choix
entre quatre options, beaucoup de chemin pour un clic.

L'outil `utilisateur.demander` pose la question dans une fenêtre, EN BAS À
DROITE DE L'ÉCRAN — pas dans l'application. Une question posée dans une
fenêtre réduite n'est pas une question, et obliger à rouvrir l'application
pour trancher ferait perdre exactement ce qu'on cherche à gagner.

Ce que le banc protège avant tout, c'est ce que l'outil ne fait PAS de
lui-même :

  • JAMAIS de champ de saisie par défaut. Le texte affiché vient d'un modèle
    distant ; un champ où l'utilisateur tape ce qu'on lui demande, dans une
    fenêtre qui a l'air d'appartenir au poste, serait un formulaire
    d'hameçonnage. Il existe bien une réponse libre — elle se DEMANDE
    (« autre »), n'apparaît que sous « radio », et s'ouvre sous une option
    « Autre… » que L'APPLICATION libelle. Copilot n'écrit donc jamais
    l'intitulé qui invite à taper ;
  • aucune façon de prendre l'écran en otage : dix options au maximum, et une
    croix qui ferme toujours ;
  • aucune confusion entre « fermé sans répondre » et « d'accord ». C'est la
    distinction qui fait tout l'intérêt de l'outil, et c'est celle qu'un
    silence interprété détruirait.

    python tests/etage22_arbitrage.py
"""

import inspect
import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_catalogue as cc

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


def executeur(reponse="Option B"):
    return cc.Executeur(arbitrer=lambda *a, **k: reponse)


def demander(**args):
    return executeur()("utilisateur.demander", args)


# ----------------------------------------------------------------------------
print("— L'outil est déclaré, et déclaré pour ce qu'il est —")
outils = {t["name"]: t for t in cc.catalogue()["result"]["tools"]}
cas("« utilisateur.demander » est au catalogue", "utilisateur.demander" in outils)
spec = outils.get("utilisateur.demander", {})
egal("son risque est « lecture »", spec.get("x-risque"), "lecture")
props = spec.get("inputSchema", {}).get("properties", {})
for champ in ("message", "titre", "type", "options", "disposition"):
    cas(f"le schéma expose « {champ} »", champ in props)
egal("seul le message est exigé",
     spec.get("inputSchema", {}).get("required"), ["message"])
egal("les quatre types sont proposés",
     tuple(props.get("type", {}).get("enum", ())), cc.Executeur.TYPES_DEMANDE)
egal("les trois dispositions aussi",
     tuple(props.get("disposition", {}).get("enum", ())),
     cc.Executeur.DISPOSITIONS)
egal("« auto » est le défaut proposé",
     props.get("disposition", {}).get("default"), "auto",
     )
cas("… parce que Copilot ne connaît pas la largeur de la fenêtre",
    "auto" in cc.Executeur.DISPOSITIONS)
cas("la description POUSSE vers les boutons",
    "PRÉFÈRE « boutons »" in spec.get("description", ""),
    detail="un seul clic, contre un clic plus une validation")
cas("… et réserve « radio » à la réponse libre",
    "autre" in spec.get("description", "").lower())
egal("le nombre d'options est borné dans le schéma",
     props.get("options", {}).get("maxItems"), cc.Executeur.OPTIONS_MAX)
cas("le schéma est fermé (rien d'autre ne passe)",
    spec.get("inputSchema", {}).get("additionalProperties") is False)
cas("le champ libre se DEMANDE, il n'est jamais offert d'office",
    props.get("autre", {}).get("default") is False,
    detail="un champ de saisie par défaut, dans une fenêtre dont le texte "
           "vient d'un modèle distant, serait un formulaire d'hameçonnage")
cas("… et il ne s'ouvre que sous une option libellée par l'application",
    isinstance(getattr(__import__("voice_agent_gui"), "VoiceAgentGUI", None)
               and __import__("voice_agent_gui").VoiceAgentGUI.LIBELLE_AUTRE,
               str),
    detail="c'est ce qui distingue « une option de plus » d'un formulaire "
           "dont le modèle écrirait l'intitulé")
cas("la description dit qu'une absence de réponse n'est pas un accord",
    "accord" in spec.get("description", "").lower())

# ----------------------------------------------------------------------------
print("\n— Il ne passe pas par une fenêtre d'autorisation —")
cas("la question est locale au poste",
    cc.Executeur().dans_workspace("utilisateur.demander", {}),
    detail="deux fenêtres pour une seule question, dont la première "
           "n'apprend rien à personne")

# ----------------------------------------------------------------------------
print("\n— Les bornes sont vérifiées, pas seulement annoncées —")
egal("sans message, on refuse en disant pourquoi",
     demander()[0], False)
cas("… et le motif est utilisable par Copilot",
    "message" in demander()[1])
egal("un type inconnu est refusé",
     demander(message="x", type="zorglub", options=["a"])[0], False)
egal("un choix sans option est refusé",
     demander(message="x", type="radio")[0], False)
cas("… en disant d'écrire les options soi-même",
    "saisie libre" in demander(message="x", type="cases")[1])
egal("au-delà de la borne, refus",
     demander(message="x", type="boutons",
              options=[f"o{i}" for i in range(cc.Executeur.OPTIONS_MAX + 1)])[0],
     False)
egal("une option trop longue est refusée",
     demander(message="x", type="boutons",
              options=["a" * (cc.Executeur.OPTION_LONGUEUR_MAX + 1)])[0], False)
egal("deux options identiques sont refusées",
     demander(message="x", type="boutons", options=["a", "a"])[0], False)
egal("un message trop long est refusé",
     demander(message="x" * (cc.Executeur.MESSAGE_LONGUEUR_MAX + 1))[0], False)
egal("une disposition inconnue retombe sur la verticale, sans refuser",
     demander(message="x", disposition="diagonale")[0], True)
egal("« ok » n'a pas besoin d'options",
     demander(message="c'est fait")[0], True)

# ----------------------------------------------------------------------------
print("\n— Trois options doivent faire trois choix, pas un seul —")
# MESURÉ le 7 août 2026 : Copilot demande trois boutons radio, l'utilisateur
# en reçoit UN portant les trois libellés concaténés. La liste était partie
# dans une seule chaîne. Le pire n'est pas l'erreur, c'est qu'elle s'affichait
# quand même : impossible de répondre ce qu'on proposait, sans savoir pourquoi.
#
# On récupère donc les formes NON AMBIGUËS, et on refuse en expliquant dès
# qu'il faudrait deviner : un arbitrage doit rendre le choix EXACT qu'on a
# offert, ou rien.
vus = {}
lu = cc.Executeur(
    arbitrer=lambda t, m, ty, o, d, a=False: vus.setdefault("o", list(o)))


def options_vues(valeur):
    vus.clear()
    ok, dit = lu("utilisateur.demander",
                 {"message": "?", "type": "radio", "options": valeur})
    return vus.get("o") if ok else ("REFUS", dit)


egal("un tableau passe tel quel", options_vues(["A", "B", "C"]), ["A", "B", "C"])
egal("un tableau JSON écrit en chaîne est récupéré",
     options_vues('["A", "B", "C"]'), ["A", "B", "C"])
egal("des retours à la ligne aussi", options_vues("A\nB\nC"), ["A", "B", "C"])
egal("des barres verticales aussi", options_vues("A|B|C"), ["A", "B", "C"])
egal("… y compris dans une entrée unique", options_vues(["A|B|C"]),
     ["A", "B", "C"])
cas("trois libellés collés par des virgules sont REFUSÉS, avec la forme "
    "attendue",
    options_vues(["Option 1, Option 2, Option 3"])[0] == "REFUS"
    and "tableau" in options_vues(["Option 1, Option 2, Option 3"])[1],
    detail="les couper inventerait des choix que personne n'a proposés")
egal("un libellé qui contient une virgule n'est PAS coupé",
     options_vues(["Oui, tout de suite", "Non"]), ["Oui, tout de suite", "Non"])
egal("… même seul, sinon le refus boucle sans issue",
     options_vues(["Oui, tout de suite"]), ["Oui, tout de suite"])
cas("un objet à la place d'un tableau est refusé en montrant la forme",
    options_vues({"a": 1})[0] == "REFUS")
cas("la description DIT que c'est un tableau, avec l'exemple",
    "[\"Robot Framework\"" in props.get("options", {}).get("description", ""),
    detail="le « type: array » du schéma n'a pas suffi — c'est la "
           "description que le modèle lit")

# ----------------------------------------------------------------------------
print("\n— Ce qui revient à Copilot dit exactement ce qui s'est passé —")
ok, dit = executeur("Playwright")("utilisateur.demander",
                                  {"message": "quelle piste ?", "type": "radio",
                                   "options": ["Robot", "Playwright"]})
cas("un choix unique revient nommé", ok and "Playwright" in dit)
ok, dit = executeur(["A", "C"])("utilisateur.demander",
                                {"message": "lesquels ?", "type": "cases",
                                 "options": ["A", "B", "C"]})
cas("un choix multiple revient en liste", ok and "A, C" in dit)
ok, dit = executeur([])("utilisateur.demander",
                        {"message": "lesquels ?", "type": "cases",
                         "options": ["A"]})
cas("aucune case cochée se dit", ok and "aucune" in dit)
ok, dit = executeur(None)("utilisateur.demander",
                          {"message": "?", "type": "boutons", "options": ["A"]})
cas("une fenêtre fermée revient comme telle", ok and "pas répondu" in dit)
cas("… et surtout PAS comme un accord", "accord" in dit,
    detail="c'est la distinction qui fait tout l'intérêt de l'outil")

ok, dit = executeur({"autre": "en fait, autre chose"})(
    "utilisateur.demander",
    {"message": "?", "type": "radio", "options": ["A"], "autre": True})
cas("une réponse LIBRE revient signalée comme telle",
    ok and "librement" in dit and "autre chose" in dit,
    detail="une phrase tapée ne se traite pas comme le choix d'une option "
           "qu'on avait proposée")
ok, dit = executeur({"autre": ""})(
    "utilisateur.demander",
    {"message": "?", "type": "radio", "options": ["A"], "autre": True})
cas("… et « Autre » sans rien écrit se dit aussi", ok and "sans rien" in dit)
ok, dit = executeur()("utilisateur.demander",
                      {"message": "?", "type": "boutons", "options": ["A"],
                       "autre": True})
cas("le champ libre est REFUSÉ hors « radio »",
    ok is False and "radio" in dit,
    detail="ailleurs il n'y a pas de moment de validation où poser un texte")

ok, dit = cc.Executeur()("utilisateur.demander", {"message": "x"})
cas("sans interface graphique, l'outil le DIT au lieu de faire semblant",
    ok is False and "interface" in dit)

# ----------------------------------------------------------------------------
print("\n— La fenêtre s'ouvre sur l'écran, pas dans l'application —")
try:
    import voice_agent_gui as vag
    app = vag.VoiceAgentGUI(vag.ROOT_CLS())
    app.root.update()
except Exception as e:                          # poste sans affichage
    print(f"  · interface non disponible ({e}) — volet graphique non joué")
else:
    src = inspect.getsource(vag.VoiceAgentGUI._arbitrer_bulle)
    cas("l'attente est BORNÉE", "ARBITRAGE_DELAI_S" in src)
    cas("… et le ⏹ comme le barge-in la coupent",
        "_stopping" in src and "_hors_bande_mcp" in src)
    cas("la fenêtre est construite par la boucle Tk, pas par le fil appelant",
        "self.root.after(" in src)

    def compter(w, genre, n=0):
        for c in w.winfo_children():
            if genre in str(type(c)):
                n += 1
            n = compter(c, genre, n)
        return n

    larg = app.root.winfo_screenwidth()
    haut = app.root.winfo_screenheight()
    attendus = {"ok": (0, 0), "boutons": (0, 0), "radio": (3, 0),
                "cases": (0, 3)}
    for mode, (radios, cases) in attendus.items():
        app._bulle_arbitrage("t", "question ?", mode, ["A", "B", "C"],
                             "vertical", queue.Queue(maxsize=1))
        app.root.update()
        b = app._bulles[-1]
        cas(f"« {mode} » : la fenêtre est en bas à droite de l'ÉCRAN",
            b.winfo_x() > larg * 0.6 and b.winfo_y() > haut * 0.5,
            detail=f"({b.winfo_x()},{b.winfo_y()}) pour {larg}x{haut}")
        egal(f"« {mode} » : boutons radio", compter(b, "Radiobutton"), radios)
        egal(f"« {mode} » : cases à cocher", compter(b, "Checkbutton"), cases)
        cas(f"« {mode} » : aucun champ de saisie",
            compter(b, "Entry") == 0 and compter(b, "Text") == 0,
            detail="un champ libre serait un formulaire d'hameçonnage")

    # La réponse remonte-t-elle vraiment au fil qui attend ?
    f = queue.Queue(maxsize=1)
    app._bulle_arbitrage("t", "question ?", "boutons", ["A", "B"], "vertical", f)
    app.root.update()
    bulle = app._bulles[-1]

    def bouton(w, txt):
        for c in w.winfo_children():
            if "Button" in str(type(c)):
                try:
                    if c.cget("text") == txt:
                        return c
                except Exception:
                    pass
            trouve = bouton(c, txt)
            if trouve is not None:
                return trouve
        return None

    bouton(bulle, "B").invoke()
    app.root.update()
    egal("le clic remonte le choix", f.get_nowait(), "B")
    cas("… et referme la fenêtre", bulle not in app._bulles)

    f2 = queue.Queue(maxsize=1)
    app._bulle_arbitrage("t", "?", "radio", ["A"], "vertical", f2)
    app.root.update()
    bulle2 = app._bulles[-1]
    bouton(bulle2, "✕").invoke()
    app.root.update()
    egal("fermer sans répondre rend « aucune réponse »", f2.get_nowait(), None)

    cas("l'exécuteur est branché sur la fenêtre",
        "arbitrer=self._arbitrer_bulle"
        in inspect.getsource(vag.VoiceAgentGUI._monter_mcp))

    # ------------------------------------------------------------------
    print("\n— L'alignement automatique, calé sur des largeurs MESURÉES —")
    auto = vag.VoiceAgentGUI._disposition_auto
    egal("deux choix courts tiennent en ligne",
         auto("boutons", ["Oui", "Non"]), "horizontal")
    egal("quatre choix courts aussi — la règle demandée",
         auto("boutons", ["Oui", "Non", "Peut-être", "Plus tard"]),
         "horizontal")
    egal("cinq passent en colonne",
         auto("boutons", ["Oui", "Non", "Peut-être", "Plus tard", "Jamais"]),
         "vertical")
    egal("trois libellés moyens tiennent encore",
         auto("boutons", ["Robot Framework", "Playwright", "Les deux"]),
         "horizontal")
    egal("quatre libellés longs déborderaient : colonne",
         auto("boutons", ["Option numéro un", "Option numéro deux",
                          "Option numéro trois", "Option numéro quatre"]),
         "vertical")
    egal("les cases à cocher se lisent en colonne",
         auto("cases", ["A", "B"]), "vertical")
    egal("un champ libre prend la ligne entière",
         auto("radio", ["Oui", "Non"], True), "vertical")
    egal("sans option, rien à aligner", auto("ok", []), "vertical")
    cas("le calcul arrondit VERS LA COLONNE",
        vag.VoiceAgentGUI._largeur_en_ligne(["Robot Framework", "Playwright",
                                             "Les deux"]) >= 274,
        detail="mesuré à 274 px sur cette machine ; sous-estimer couperait "
               "un libellé, et un choix qu'on ne lit pas n'est pas un choix")
    cas("une disposition explicite n'est PAS recalculée",
        "if disposition not in (\"vertical\", \"horizontal\")"
        in inspect.getsource(vag.VoiceAgentGUI._arbitrer_bulle))

    # ------------------------------------------------------------------
    print("\n— La réponse libre : demandée, encadrée, jamais par défaut —")
    f3 = queue.Queue(maxsize=1)
    app._bulle_arbitrage("t", "?", "radio", ["Robot", "Playwright"],
                         "vertical", f3, True)
    app.root.update()
    bulle3 = app._bulles[-1]

    def premier(w, genre):
        for c in w.winfo_children():
            if genre in str(type(c)):
                return c
            trouve = premier(c, genre)
            if trouve is not None:
                return trouve
        return None

    champ = premier(bulle3, "Entry")
    cas("le champ n'existe que si l'appel l'a demandé", champ is not None)
    egal("… et il est ÉTEINT tant que « Autre » n'est pas choisi",
         str(champ.cget("state")), "disabled")
    bouton(bulle3, "Valider").invoke()
    cas("valider sans rien choisir ne rend rien", f3.empty())
    bulle3.var_arbitrage.set(vag.VoiceAgentGUI.LIBELLE_AUTRE)
    app.root.update()
    egal("choisir « Autre » l'allume", str(champ.cget("state")), "normal")
    bouton(bulle3, "Valider").invoke()
    cas("« Autre » sans texte n'est pas une réponse", f3.empty(),
        detail="une réponse vide passerait pour un choix")
    champ.insert(0, "plutôt en anglais")
    bouton(bulle3, "Valider").invoke()
    app.root.update()
    egal("le texte remonte, marqué comme libre",
         f3.get_nowait(), {"autre": "plutôt en anglais"})

    f4 = queue.Queue(maxsize=1)
    app._bulle_arbitrage("t", "?", "radio", ["A", "B"], "vertical", f4)
    app.root.update()
    cas("sans « autre », aucun champ de saisie n'apparaît",
        premier(app._bulles[-1], "Entry") is None,
        detail="c'est l'invariant du départ : jamais de formulaire par défaut")
    app.root.destroy()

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
