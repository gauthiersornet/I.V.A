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
"""Acceptation de LA VUE EN DIRECT — étape 25.

Demandé trois fois, dans ces mots : « on ne sait pas trop ce que fait le modèle
entre deux interactions vocales », puis « j'aurais besoin d'un zoom sur ce que
fait l'agent… s'il agit, ou réfléchit, ou regarde quelque chose ».

Le fil n'écrit que ce qui est TERMINÉ — une réponse, un compte d'outils. Entre
les deux, l'application se tait dix à soixante secondes, et rien ne distingue
« il réfléchit » de « il est planté ». Or l'orchestrateur SAVAIT déjà tout cela,
à la ligne près : il ne le disait qu'au journal de séance, qui n'est pas un
écran.

Ce banc éprouve les deux moitiés — l'orchestrateur qui rapporte, et l'écran qui
montre — et surtout les deux façons de rendre la chose nuisible : coûter un
tour de conversation parce que l'afficheur a levé, et toucher un widget depuis
le fil de travail.

    python tests/etape25_vue_dynamique.py
"""

import ast
import inspect
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import orchestrateur as orc
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.sas import Sas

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


MUET = logging.getLogger("banc.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Les doubles : le strict nécessaire pour faire tourner une boucle.
# ---------------------------------------------------------------------------
def outil(nom, risque=ct.LECTURE):
    return {"nom": nom, "risque": risque, "portee": ct.LOCALE,
            "droits": ["lire"], "genre_retour": ct.AUCUN, "source": "poste",
            "description": "un outil d'essai"}


class Module:
    def appeler(self, nom, args):
        return ct.Resultat(ok=True, texte="fait")


class Registre:
    def __init__(self, catalogue):
        self._catalogue = list(catalogue)

    def outils(self, *a, **k):
        return list(self._catalogue)

    def module(self, ident):
        return Module()

    def angles_morts(self):
        return {}


class Connecteur:
    """Rend les salves d'un scénario, l'une après l'autre."""
    ID = "banc"

    def __init__(self, scenario):
        self._reste = list(scenario)

    def _suivant(self):
        return iter(self._reste.pop(0) if self._reste else [ct.Fin("")])

    def envoyer(self, tour):
        return self._suivant()

    def repondre_outils(self, resultats):
        return self._suivant()

    def rejouable_a_vide(self):
        return False


def monter(scenario, catalogue=None, sur_etape=None):
    c = cf.Config(racine=RACINE)
    c.ecrire("mcp.poste.droits.lire", ct.AUTORISE)
    c.ecrire("core.politique_generale", cf.AUTORISER)
    f = FileQuestions(pas=0.005)
    o = orc.Orchestrateur(
        Connecteur(scenario), Registre(catalogue or [outil("poste.lire")]),
        Porte(c, f, journal=MUET), Sas(c, journal=MUET),
        sur_etape=sur_etape, journal=MUET)
    return o


def appel(nom="poste.lire", **args):
    return ct.AppelOutil("1", nom, args)


# ============================================================================
print("— A. L'orchestrateur rapporte, sans instrumentation nouvelle —")
# ============================================================================
vus = []
o = monter([[ct.Parole("bonjour"), ct.Fin("")]], sur_etape=vus.append)
o.tour("salut")
egal("le tour s'ouvre sur « il réfléchit » — c'est le silence le plus long, et "
     "celui qu'on cherchait à voir", vus[0].quoi, orc.REFLECHIT)
cas("… et le détail rappelle CE QU'ON A DEMANDÉ : sans lui, trois tours "
    "d'affilée se ressemblent", "salut" in vus[0].detail, detail=vus[0].detail)
egal("le tour se ferme sur « fini »", vus[-1].quoi, orc.FINI)

vus = []
o = monter([[appel("poste.lire", file_path="notes/x.md"), ct.Fin("")],
            [ct.Fin("voilà")]],
           catalogue=[outil("poste.lire", ct.LECTURE)], sur_etape=vus.append)
o.tour("regarde ça")
quoi = [e.quoi for e in vus]
egal("un outil de classe LECTURE se dit « il regarde »",
     quoi[1], orc.REGARDE)
cas("… en nommant l'outil", "poste.lire" in vus[1].libelle,
    detail=vus[1].libelle)
egal("… et en montrant le chemin, pas un identifiant technique",
     vus[1].detail, "notes/x.md")
cas("après la salve, on repasse par « il réfléchit » — sinon l'écran reste "
    "figé sur le dernier outil pendant que le modèle rédige la suite, "
    "c'est-à-dire pendant le plus long des deux temps",
    orc.REFLECHIT in quoi[2:], detail=str(quoi))

for risque in (ct.ECRITURE, ct.EXECUTION, ct.RESEAU, ct.DESTRUCTION):
    vus = []
    o = monter([[appel("poste.lire", command="npm test"), ct.Fin("")],
                [ct.Fin("")]],
               catalogue=[outil("poste.lire", risque)], sur_etape=vus.append)
    o.tour("x")
    egal(f"un outil de classe « {risque} » se dit « il agit »",
         vus[1].quoi, orc.AGIT)

vus = []
o = monter([[appel("poste.inconnu"), ct.Fin("")], [ct.Fin("")]],
           sur_etape=vus.append)
o.tour("x")
egal("un outil ABSENT du catalogue vaut « agit » : annoncer « il regarde » "
     "sur ce qu'on ne sait pas nommer ferait croire qu'il ne touche à rien",
     vus[1].quoi, orc.AGIT)

# ============================================================================
print()
print("— B. Un afficheur ne coûte JAMAIS une conversation —")
# ============================================================================
def qui_leve(_e):
    raise RuntimeError("l'écran a explosé")


o = monter([[ct.Parole("la réponse"), ct.Fin("")]], sur_etape=qui_leve)
r = o.tour("x")
egal("un observateur qui LÈVE à chaque étape ne fait pas tomber le tour — Tk "
     "lève volontiers quand la fenêtre se ferme au mauvais moment, et perdre "
     "la conversation pour un afficheur serait le pire des échanges",
     r.texte, "la réponse")
cas("… et le tour n'est pas marqué interrompu", not r.interrompu,
    detail=r.motif_arret)

o = monter([[ct.Parole("pareil"), ct.Fin("")]])
egal("SANS observateur, le tour est identique — la vue s'ajoute, elle ne "
     "s'impose pas", o.tour("x").texte, "pareil")

# ============================================================================
print()
print("— C. L'aperçu montre ce qui parle à un humain —")
# ============================================================================
egal("une commande", orc._apercu_appel(appel(command="git status")),
     "git status")
egal("un chemin", orc._apercu_appel(appel(file_path="a/b.md")), "a/b.md")
egal("… et la commande PASSE DEVANT quand les deux sont là",
     orc._apercu_appel(appel(command="ls", file_path="z")), "ls")
egal("rien de parlant : on prend ce qu'il y a plutôt que rien",
     orc._apercu_appel(appel(bash_id="a3f")), "a3f")
egal("aucun argument : vide, et pas une exception",
     orc._apercu_appel(appel()), "")
_long = orc._apercu_appel(appel(command="x" * 500))
cas("un argument démesuré est BORNÉ — la vue tient en trois lignes, c'est ce "
    "qui permet de lever les yeux au lieu de lire", len(_long) <= 160,
    detail=str(len(_long)))

# ============================================================================
print()
print("— D. L'écran : deux vues, et jamais un widget depuis le fil —")
# ============================================================================
import core.ui.fenetre as fen

egal("« Historique » est la vue par DÉFAUT : c'est elle qui porte la "
     "conversation, donc celle qu'on veut trouver en ouvrant",
     cf.defaut_de("vue_principale") if "vue_principale" in
     {c["cle"] for c in cf.SCHEMA_CORPS} else fen.VUE_HISTORIQUE,
     fen.VUE_HISTORIQUE)
egal("… et il y a bien DEUX vues, pas plus",
     sorted({fen.VUE_HISTORIQUE, fen.VUE_DYNAMIQUE}),
     sorted(["historique", "dynamique"]))
for etat in orc.ETATS:
    cas(f"chaque état a son icône — « {etat} » : elle porte l'information "
        f"avant que la phrase soit lue", etat in fen.ICONE_ETAPE)

_src = inspect.getsource(fen.Fenetre._sur_etape)
cas("`_sur_etape` repasse par `after()` — toucher un widget depuis le fil de "
    "travail lève « main thread is not in main loop », parfois tout de suite, "
    "souvent au pire moment", "self.after(" in _src)
cas("… et ne touche AUCUN widget lui-même",
    "configure(" not in _src and "pack(" not in _src)

_bascule = inspect.getsource(fen.Fenetre._basculer_vue)
# SUR L'ARBRE, pas sur le texte : la ligne qui EXPLIQUE pourquoi on n'emploie
# pas `destroy` contient le mot, et un critère textuel rougissait dessus.
_appels_bascule = {n.func.attr for n in ast.walk(ast.parse(_bascule.strip()))
                   if isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Attribute)}
cas("la bascule emploie `pack_forget`, jamais `destroy` : on rebascule sans "
    "reconstruire, et le fil garde son défilement là où on l'avait laissé",
    "pack_forget" in _appels_bascule and "destroy" not in _appels_bascule,
    detail=str(sorted(_appels_bascule)))
cas("… et elle ne lève pas", "except Exception" in _bascule)

_ecrire = inspect.getsource(fen.Fenetre._ecrire_les_etapes)
cas("la suite des étapes est BORNÉE — un tour parti en boucle produirait des "
    "centaines de lignes, et la zone coûterait plus cher à redessiner que le "
    "tour à s'exécuter", "ETAPES_GARDEES" in _ecrire)
cas("… et elle se relit sans se modifier", 'state="disabled"' in _ecrire)

# LE SCHÉMA — « quelque chose de plus schématique du bouclage agentique ».
#
# Une liste de lignes se LIT : il faut la parcourir, retrouver la dernière,
# comprendre où l'on en est. Un schéma se REGARDE. C'est la différence entre
# savoir et devoir chercher, et c'est tout ce qu'on demande à cet écran.
_cases = [e for e, _l in fen.CASES_SCHEMA]
cas("le schéma dessine la boucle telle qu'elle TOURNE — réfléchir, appeler un "
    "outil, répondre — et pas une idée de ce qu'un agent fait",
    _cases[0] == orc.REFLECHIT and _cases[-1] == orc.FINI,
    detail=str(_cases))
cas("« regarde » et « agit » sont deux cases DISTINCTES : ce sont les deux "
    "verbes que l'utilisateur a nommés, et l'on veut voir lequel a lieu",
    orc.REGARDE in _cases and orc.AGIT in _cases)
egal("… et le repos n'est PAS une case : au repos, aucune n'est allumée, ce "
     "qui se lit tout seul", orc.REPOS in _cases, False)

_peint = inspect.getsource(fen.Fenetre._peindre_schema)
cas("l'étape courante est PLEINE et vive, les autres creuses et sourdes — un "
    "seul contraste, sinon l'œil ne sait plus lequel porte l'information",
    "th.ACCENT" in _peint and "th.BG_ALT" in _peint)
cas("la boucle de relance n'est tracée QUE lorsqu'elle sert : une flèche de "
    "retour permanente ferait croire que le modèle repasse toujours par là",
    "if relance:" in _peint)
cas("… et le dessin ne lève jamais — il tourne sur le fil de l'interface, à "
    "chaque étape", "except Exception" in _peint)
_appels_peint = {n.func.attr for n in ast.walk(ast.parse(_peint.strip()))
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
cas("il REDESSINE tout plutôt que d'allumer des widgets : un `configure` par "
    "case et par battement coûterait plus, et Tk redessine de toute façon",
    "delete" in _appels_peint and "create_rectangle" in _appels_peint,
    detail=str(sorted(_appels_peint)))
cas("le dessin suit la LARGEUR de la fenêtre — figé, il laisserait un vide à "
    "droite dès qu'on agrandit", "<Configure>" in
    inspect.getsource(fen.Fenetre._monter_vue_dynamique))

_nouveau = inspect.getsource(fen.Fenetre._nouveau_tour_dyn)
cas("un nouveau tour repart de zéro : garder les étapes du précédent ferait "
    "lire l'ancien travail comme s'il était en cours — la confusion exacte "
    "que cet écran existe pour lever", "self._etapes = []" in _nouveau)

_fen_src = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("l'orchestrateur reçoit bien l'observateur", "sur_etape=self._sur_etape"
    in _fen_src)
cas("… et le tour qui part remet la suite à zéro",
    "self._nouveau_tour_dyn()" in _fen_src)

# ÉPROUVÉ SUR L'ARBRE : l'émission ne doit rien pouvoir casser.
_arbre = ast.parse((RACINE / "core" / "orchestrateur.py").read_text(
    encoding="utf-8"))
_em = next(n for n in ast.walk(_arbre)
           if isinstance(n, ast.FunctionDef) and n.name == "_etape")
cas("l'émetteur d'étapes est TOUT ENTIER sous un `try` — c'est le seul "
    "endroit où du code d'écran s'exécute sur le fil qui porte la "
    "conversation", any(isinstance(n, ast.Try) for n in _em.body))

# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ On voit ce que fait l'agent pendant qu'il le fait — et l'écran ne "
      "peut ni ralentir la boucle, ni la faire tomber.")
