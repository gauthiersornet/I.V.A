#!/usr/bin/env python3
"""
Acceptation du CANAL D'APPELS — étage 16. Aucun réseau, aucun navigateur.

Une trame JSON-RPC a été LUE À VOIX HAUTE. Pas devinée, pas approchée : la
synthèse a prononcé « accolade guillemet jsonrpc deux points… », caractère par
caractère, pendant une dizaine de secondes. C'est la panne qui fait douter de
tout le reste, parce qu'elle donne à entendre la mécanique interne à la place
de la réponse. Deux mécanismes ont été ajoutés pour qu'elle ne revienne pas, et
ce banc existe pour les tenir.

Le premier est le FILTRE DE PAROLE (`_part_dicible`, `_sans_machines`,
`_fin_machine`). Sa difficulté n'est pas de retirer une trame close — c'est de
se taire pendant qu'elle s'écrit. Le texte arrive par morceaux : au moment où
l'on voit `{"jsonrpc"`, la trame n'est pas finie, et le séparateur de phrases
la découpait en miettes sur ses `:` et ses `,`. Chaque miette partait en
synthèse avant même que le bloc soit refermé. Un test sur le texte final ne
peut pas voir ça : il faut rejouer le flux caractère par caractère, exactement
comme `_do_stream`, et vérifier qu'à AUCUN instant intermédiaire un fragment de
trame n'est parti. C'est tout l'objet de la section « le flux ».

Le second est le CANAL FICHIER (`appels_de_fichier`). Il existe parce que les
deux exigences se contredisaient : dans une réponse parlée, exiger un bloc
```` ``` ```` évite de prendre un exemple cité en prose pour un ordre ; dans un
fichier `.mcp`, il n'y a pas de prose à confondre, et exiger des clôtures
refuserait le JSON nu que produit n'importe quel outil. On vérifie donc le
CONTRASTE entre les deux lecteurs — qu'ils divergent est le point du design, pas
un accident, et si l'un se mettait à ressembler à l'autre le design serait mort
sans que rien ne casse.

    python tests/etage16_canal_appels.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import copilot_mcp as cm
import copilot_playwright as cp

OK, KO = "  ✓", "  ✗"
_echecs = []

L = cp.CopilotEdgeLLM        # le filtre est fait de méthodes de classe : on
                             # l'exerce SANS navigateur, sans __init__, sans
                             # Playwright. C'est ce qui rend ce banc possible.


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def trame(nom, arguments=None, id=1) -> str:
    """Une trame telle que Copilot l'écrit : JSON compact, « jsonrpc » d'abord."""
    return json.dumps({"jsonrpc": "2.0", "id": id, "method": "tools/call",
                       "params": {"name": nom, "arguments": arguments or {}}},
                      ensure_ascii=False)


def parler(reponse: str):
    """Rejoue `_do_stream` hors ligne : la bulle grandit d'un caractère à la
    fois et on relit tout à chaque tour, comme la vraie boucle de sondage.

    Les trois lignes qui comptent sont recopiées telles quelles depuis
    `_do_stream` — préfixe dicible, phrases complètes, puis la traîne finale.
    Rendre la liste de ce qui a ÉTÉ PRONONCÉ permet d'interroger l'histoire
    entière, pas seulement l'état final.
    """
    dites, emitted, ans = [], 0, ""
    for k in range(1, len(reponse) + 1):
        ans = reponse[:k]
        propre = L._sans_machines(ans[:L._part_dicible(ans)])
        while True:
            idx = L._sentence_boundary(propre[emitted:])
            if idx is None:
                break
            phrase = L._clean_for_speech(propre[emitted:emitted + idx + 1])
            emitted += idx + 1
            if phrase and not L._is_ui_noise(phrase):
                dites.append(phrase)
    tail = L._clean_for_speech(L._sans_machines(ans)[emitted:])
    if tail and not L._is_ui_noise(tail):
        dites.append(tail)
    return dites


print("=" * 72)
print("CANAL D'APPELS — self-test (hors ligne)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le filtre s'exerce sans navigateur —")
# S'il fallait une instance (donc Edge, donc Playwright, donc un profil), le
# filtre ne serait testable qu'en session réelle — c'est-à-dire jamais.
for nom in ("_part_dicible", "_sans_machines", "_fin_machine"):
    cas(f"« {nom} » s'appelle sur la CLASSE",
        callable(getattr(L, nom, None)))
cas("les débuts machine couvrent la trame ET le bloc de code",
    "```" in L._DEBUTS_MACHINE
    and any("jsonrpc" in m for m in L._DEBUTS_MACHINE),
    detail=str(L._DEBUTS_MACHINE))

# ----------------------------------------------------------------------------
print("\n— Une trame close disparaît, la prose reste intacte —")
avant, apres = "Je consulte l'aide, un instant.\n", "\nVoilà, c'est demandé."
complete = avant + trame("appli.aide", {"sujet": "micro"}) + apres
propre = L._sans_machines(complete)
egal("la trame est retirée, et rien d'autre", propre, avant + apres)
cas("« jsonrpc » a disparu", "jsonrpc" not in propre)
cas("la prose d'avant est là, mot pour mot", avant.strip() in propre)
cas("la prose d'après aussi", apres.strip() in propre)
egal("une réponse close est dicible jusqu'au bout",
     L._part_dicible(complete), len(complete))

# ----------------------------------------------------------------------------
print("\n— Une trame INCOMPLÈTE retient la parole —")
# Le cas qui a produit la panne : la trame n'est pas finie d'être écrite.
partiel = avant + '{"jsonrpc": "2.0", "id": 1, "method": "tools'
seuil = partiel.index('{"jsonrpc"')
egal("le préfixe dicible s'arrête AU SEUIL de la trame",
     L._part_dicible(partiel), seuil)
cas("… donc rien de la trame n'est prononçable",
    "jsonrpc" not in L._sans_machines(partiel[:L._part_dicible(partiel)]))
cas("… et la prose déjà dite reste dicible",
    avant.strip() in L._sans_machines(partiel[:L._part_dicible(partiel)]))
# Fin de réponse : un bloc resté ouvert ne se refermera JAMAIS. Le taire est
# le seul choix sûr — le prononcer serait pire que le perdre.
cas("en fin de réponse, une trame jamais close est effacée quand même",
    "jsonrpc" not in L._sans_machines(partiel))
egal("… et il ne reste que la prose", L._sans_machines(partiel), avant)

# ----------------------------------------------------------------------------
print("\n— Le flux, caractère par caractère —")
dites = parler(complete)
tout = " ".join(dites)
cas("JAMAIS « jsonrpc » n'est prononcé, à aucun instant du flux",
    "jsonrpc" not in tout, detail=repr(dites))
cas("… ni « tools/call »", "tools/call" not in tout, detail=repr(dites))
cas("… ni un morceau d'accolade orpheline", "{" not in tout and "}" not in tout,
    detail=repr(dites))
cas("la prose d'avant EST prononcée", "Je consulte l'aide, un instant."
    in tout, detail=repr(dites))
cas("la prose d'après aussi", "Voilà, c'est demandé." in tout,
    detail=repr(dites))
cas("rien de vide n'est envoyé à la synthèse", all(d.strip() for d in dites),
    detail=repr(dites))

# La même réponse, mais où la trame est le DERNIER élément : la traîne finale
# de _do_stream ne doit pas la rattraper au vol.
en_queue = "Très bien, je le fais.\n" + trame("attendre", {"evenement": "x"}, 9)
dites = parler(en_queue)
cas("une trame en fin de réponse n'est pas rattrapée par la traîne",
    "jsonrpc" not in " ".join(dites), detail=repr(dites))
cas("… et la phrase qui la précède a bien été dite",
    "Très bien, je le fais." in " ".join(dites), detail=repr(dites))

# Deux blocs ouverts de natures différentes dans le même texte. La coupe doit
# tomber sur le PREMIER dans l'ordre du texte, et non sur le premier dans
# l'ordre où les marques sont déclarées — c'est la faute qu'avait la première
# version : elle rendait le seuil du ``` et laissait la trame dans la part
# « dicible ». Rien ne fuyait, parce que `_sans_machines` efface ensuite depuis
# le premier bloc ouvert ; mais la sûreté ne tenait alors qu'à la composition
# des deux, et une simplification de `_do_stream` l'aurait rompue en silence.
# On vérifie donc les deux séparément ET ensemble.
melange = 'Prose. {"jsonrpc": "2.0", "id": 1 puis ```python'
egal("la coupe s'arrête au premier bloc ouvert DANS LE TEXTE",
     L._part_dicible(melange), melange.index('{"jsonrpc"'))
egal("… la coupe seule suffit donc déjà",
     melange[:L._part_dicible(melange)], "Prose. ")
egal("… et la composition des deux ne laisse passer que la prose",
     L._sans_machines(melange[:L._part_dicible(melange)]), "Prose. ")
cas("… et rien n'en est prononcé", "jsonrpc" not in " ".join(parler(melange)),
    detail=repr(parler(melange)))

# ----------------------------------------------------------------------------
print("\n— Les blocs de code —")
# Même raisonnement, autre marque : ``` ouvre un bloc qui ne s'adresse pas à
# l'oreille. On y met « jsonrpc » exprès, pour prouver qu'aucun chemin ne le
# laisse passer.
code = 'Voici le code.\n```python\nprint("jsonrpc")\n```\nEt c\'est tout.'
egal("un bloc clos est retiré, la prose reste",
     L._sans_machines(code), "Voici le code.\n\nEt c'est tout.")
dites = parler(code)
cas("un bloc ```code``` n'est jamais prononcé",
    "print" not in " ".join(dites) and "jsonrpc" not in " ".join(dites),
    detail=repr(dites))
cas("… mais la prose qui l'entoure l'est",
    "Voici le code." in " ".join(dites) and "Et c'est tout." in " ".join(dites),
    detail=repr(dites))

ouvert = "Voici le code.\n```python\nprint(1)"
egal("un bloc ouvert jamais refermé est effacé en fin de réponse",
     L._sans_machines(ouvert), "Voici le code.\n")
egal("… et pendant le flux il retient la parole à son ouverture",
     L._part_dicible(ouvert), ouvert.index("```"))
cas("un bloc ouvert n'est jamais prononcé, même en traîne finale",
    "print" not in " ".join(parler(ouvert)), detail=repr(parler(ouvert)))

# ----------------------------------------------------------------------------
print("\n— La prose n'est PAS amputée —")
# Le risque symétrique : un filtre trop zélé qui mange la réponse. Les `:` et
# les `,` sont des frontières de phrase, les accolades ressemblent à du JSON —
# rien de tout cela ne doit déclencher le silence.
prose = ("En résumé : les accolades { et } servent en JSON, mais ici, "
         "franchement, c'est de la prose.")
egal("le texte normal traverse le filtre sans perte",
     L._sans_machines(prose), prose)
egal("… et il est dicible en entier", L._part_dicible(prose), len(prose))
dites = parler(prose)
cas("… et il est prononcé en entier",
    "".join(d for d in dites).replace(" ", "")
    == prose.replace(" ", "").replace("\n", ""),
    detail=repr(dites))

# ----------------------------------------------------------------------------
print("\n— Plusieurs trames, et l'accolade piégée —")
multi = ("D'abord ceci.\n" + trame("appli.aide", {"sujet": "micro"}, 1)
         + "\nPuis cela.\n" + trame("attendre", {"evenement": "collage"}, 2)
         + "\nEt voilà.")
propre = L._sans_machines(multi)
cas("deux trames dans la même réponse sont toutes deux retirées",
    "jsonrpc" not in propre, detail=repr(propre))
egal("… et les trois morceaux de prose survivent",
     propre, "D'abord ceci.\n\nPuis cela.\n\nEt voilà.")
cas("rien de tout cela n'est prononcé", "jsonrpc" not in " ".join(parler(multi)),
    detail=repr(parler(multi)))

# Compter les accolades naïvement ferme le bloc trop tôt : le reste de la trame
# repart alors en synthèse. Il faut ignorer ce qui est DANS une chaîne.
egal("une accolade dans une chaîne ne ferme pas le bloc",
     L._fin_machine('{"a":"}"}', 0, '{"jsonrpc"'), len('{"a":"}"}'))
egal("une accolade échappée non plus",
     L._fin_machine(r'{"a":"\"}"}', 0, '{"jsonrpc"'), len(r'{"a":"\"}"}'))
egal("un objet non clos ne rend pas d'index",
     L._fin_machine('{"a": {"b": 1}', 0, '{"jsonrpc"'), None)
egal("un bloc ``` non clos non plus",
     L._fin_machine("```python\nx", 0, "```"), None)

piege = ("Je tape le texte.\n"
         + trame("dictee.taper", {"texte": "une accolade } isolée"}, 4)
         + "\nC'est fait.")
propre = L._sans_machines(piege)
cas("une trame contenant « } » dans un argument est retirée ENTIÈREMENT",
    "jsonrpc" not in propre and "dictee.taper" not in propre,
    detail=repr(propre))
egal("… sans laisser de débris", propre, "Je tape le texte.\n\nC'est fait.")
cas("… et rien n'en est prononcé",
    "accolade" not in " ".join(parler(piege)), detail=repr(parler(piege)))

# ----------------------------------------------------------------------------
print("\n— Le canal fichier .call : le JSON nu —")
# Un FICHIER est un canal en soi : son existence dit qu'il s'agit d'un appel,
# donc son contenu peut être du JSON nu. Une RÉPONSE, non — d'où la coupure
# nette entre les deux lecteurs.
#
# C'est un renversement assumé. J'avais d'abord fait accepter la trame nue à
# `extraire_appels`, parce que la page restitue les blocs de code en éléments
# mis en forme et que le texte relu n'a plus de clôtures. Mais accepter tout
# JSON-RPC croisé dans une réponse rend un appel indiscernable d'un exemple :
# « montre-moi une trame tools/call » devenait un ordre d'exécution. Le
# délimiteur règle le vrai problème — il survit au rendu ET ne s'écrit pas par
# accident — et la trame nue redevient ce qu'elle doit être dans une réponse :
# du texte.
nu = trame("appli.aide", {"sujet": "micro"}, 7)
appels = cm.appels_de_fichier(nu)
egal("dans un FICHIER, un JSON nu est un appel", len(appels), 1)
egal("dans une RÉPONSE, le même JSON nu n'est rien",
     len(cm.extraire_appels(nu)), 0)
egal("… pas davantage avec la gouttière que la page ajoute",
     len(cm.extraire_appels("1\n" + nu)), 0)
# LE critère qui justifie tout ce détour, et celui qu'il ne faut jamais casser.
egal("on peut demander à Copilot d'EXPLIQUER une trame sans l'exécuter",
     len(cm.extraire_appels("Bien sûr. Voici un exemple de trame : %s "
                            "Voilà comment elle se présente." % nu)), 0)
egal("… même présentée en bloc de code", len(cm.extraire_appels(
    "Par exemple :\n```json\n%s\n```\nVoilà." % nu)), 0)
egal("seul le délimiteur vaut ordre",
     len(cm.extraire_appels("%s\n%s\n%s" % (cm.MARQUE_DEBUT, nu,
                                            cm.MARQUE_FIN))), 1)
egal("un délimiteur ouvert mais pas refermé n'exécute rien",
     len(cm.extraire_appels("%s\n%s" % (cm.MARQUE_DEBUT, nu))), 0)
egal("deux appels délimités sont tous deux relevés",
     len(cm.extraire_appels("\n".join(
         "%s\n%s\n%s" % (cm.MARQUE_DEBUT, t, cm.MARQUE_FIN)
         for t in (nu, trame("attendre", {"evenement": "y"}, 8))))), 2)
egal("un tableau de trames : seul le lecteur de FICHIER le comprend",
     (len(cm.appels_de_fichier("[%s]" % nu)),
      len(cm.extraire_appels("[%s]" % nu))), (1, 0))
cas("l'extension d'invocation est distincte de celle du contrat",
    ".call" in cm.EXT_APPEL and ".mcp" not in cm.EXT_APPEL)
# Et elle se termine par « .json ». Ce n'est pas une coquetterie : M365 filtre
# les extensions au dépôt, et le catalogue nommé « .mcp » tout court se faisait
# rejeter par l'interface — « fichier non pris en charge ». Le canal ne
# s'ouvrait pas du tout, sans que rien ne dise pourquoi côté application.
cas("… et reste déposable (M365 filtre les extensions)",
    cm.EXT_APPEL.endswith(".json"), detail=cm.EXT_APPEL)
cas("un « .call » nu est reconnu quand même",
    ".call" in cm.EXTS_APPEL,
    detail="mieux vaut lire un appel mal nommé que le jeter")
egal("le nom de l'outil", appels[0].nom, "appli.aide")
egal("les arguments", dict(appels[0].arguments), {"sujet": "micro"})
egal("l'id, pour corréler le résultat", appels[0].id, 7)
cas("le brut est conservé pour la trace", "appli.aide" in appels[0].brut)

lot = "[" + trame("appli.aide", {"sujet": "micro"}, 1) + "," \
      + trame("attendre", {"evenement": "collage"}, 2) + "]"
appels = cm.appels_de_fichier(lot)
egal("un tableau rend plusieurs Appels", len(appels), 2)
egal("… dans l'ordre du fichier", [a.nom for a in appels],
     ["appli.aide", "attendre"])
egal("… avec leurs id respectifs", [a.id for a in appels], [1, 2])

egal("un JSON qui n'est pas un tools/call ne rend rien",
     cm.appels_de_fichier('{"jsonrpc": "2.0", "method": "tools/list"}'), [])
egal("un JSON quelconque non plus",
     cm.appels_de_fichier('{"bonjour": "monde"}'), [])
egal("un tableau de bruit non plus", cm.appels_de_fichier('[1, 2, "trois"]'), [])
egal("un fichier vide ne rend rien", cm.appels_de_fichier("   \n  "), [])
egal("un fichier absent (None) ne fait pas lever",
     cm.appels_de_fichier(None), [])

# Un fichier peut contenir une RÉPONSE de Copilot recopiée telle quelle, avec
# de la prose autour. Plutôt que d'abandonner, on retombe sur la voie stricte —
# c'est-à-dire, depuis le retrait du bloc ```json, sur le seul délimiteur.
avec_delim = ("Je vais consulter l'aide.\n\n%s\n%s\n%s\nVoilà."
              % (cm.MARQUE_DEBUT, trame("appli.aide", {"sujet": "audio"}, 5),
                 cm.MARQUE_FIN))
appels = cm.appels_de_fichier(avec_delim)
egal("un contenu non-JSON retombe sur le délimiteur", len(appels), 1)
egal("… et l'appel y est complet", (appels[0].nom, appels[0].id),
     ("appli.aide", 5))
egal("… la même chose qu'aurait vue extraire_appels",
     [(a.nom, a.id) for a in cm.extraire_appels(avec_delim)],
     [("appli.aide", 5)])
# Et le repli ne rouvre PAS le canal qu'on vient de fermer : un fichier bourré
# de prose et de blocs ```json ne demande rien. Sinon il aurait suffi à Copilot
# de joindre sa réponse pour contourner le délimiteur.
egal("… mais le repli ne réhabilite pas le bloc ```json",
     len(cm.appels_de_fichier("Voici :\n```json\n%s\n```\nVoilà."
                              % trame("appli.aide", {}, 5))), 0)
egal("un contenu non-JSON et sans bloc ne rend rien",
     cm.appels_de_fichier("Bonjour, je n'ai rien à demander."), [])

# La sortie du canal fichier doit se brancher sur le serveur sans conversion :
# c'est ce qui permet aux deux canaux de partager la MÊME validation.
cat = cm.catalogue()
ok, motif = cm.valider(cm.appels_de_fichier(nu)[0], cat,
                       {"sujet": ["micro", "audio"]})
cas("un Appel venu du fichier passe la validation du serveur", ok, detail=motif)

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
