#!/usr/bin/env python3
"""Acceptation de l'ORCHESTRATEUR — étape 4.

La boucle : le modèle demande, on autorise, on exécute, on rend, on relit. Elle
ne sait rien du LLM ni des outils — c'est ce qui permet d'ajouter un cerveau
sans y toucher, et un outil sans toucher au cerveau. Ce banc l'éprouve sur un
connecteur FACTICE, comme le § 17 l'exige, et vérifie six promesses.

  • **Un appel d'outil répond TOUJOURS** (invariant 4). Refusé, coupé, inconnu,
    tombé, mal formé : il y a une trame de résultat, et elle DIT lequel des
    cinq. Sans elle, le modèle enchaîne en supposant que ça a marché — et il
    décrit alors de mémoire ce qu'il n'a jamais reçu.

  • **Le ⏹ ne s'arrête pas en silence.** Le reste de la salve reçoit une trame
    « coupé ». Un modèle qui ne reçoit rien conclut au succès.

  • **La sourdine de chaîne.** Les paroles intermédiaires — « je regarde », « un
    instant » — se journalisent et ne se prononcent pas ; c'est la réponse qui
    CLÔT la chaîne qu'on lit. L'inverse donne un agent qui commente son travail
    et se tait sur sa conclusion. Défaut mesuré en séance réelle : l'utilisateur
    voyait s'afficher « la capture a bien été reçue » sans jamais l'entendre.

  • **Le corps AMENDE le texte** quand une pièce est rejetée par le sas. Le mod
    a rendu son compte rendu AVANT que le corps ne décide du sort de la pièce.

  • **Le piétinement se dit.** Trois fois le même appel avec les mêmes
    arguments : on le lui dit plutôt que de le laisser tourner.

  • **Le canal ne s'ouvre pas sans garantie.** Pas de session sans trace ⇒ les
    outils ne sont pas déclarés ET la passerelle est désarmée. Ne pas envoyer
    le catalogue ne suffirait pas : une trame trouvée dans une réponse
    resterait exécutable.

    python tests/etape4_orchestrateur.py
"""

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
from core.orchestrateur import Orchestrateur, PIETINEMENT, Resume, TOURS_MAX
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.sas import Sas
from core.voix.parole import Interruption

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


MUET = logging.getLogger("banc.orchestrateur.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False


# ============================================================================
# Les doubles : un connecteur, un module, un registre. Rien de réel.
# ============================================================================
class Connecteur:
    """Un cerveau factice : on lui dicte ce qu'il « répond ».

    `scenario` est une liste de salves ; chaque salve est une liste
    d'événements. Il en rend une par appel — d'abord `envoyer`, puis chaque
    `repondre_outils`.
    """

    def __init__(self, scenario, sans_trace=True, declare=(True, "ok")):
        self.scenario = list(scenario)
        self.sans_trace = sans_trace
        self._declare = declare
        self.outils_recus = None
        self.repondus = []
        self.tours = []

    def garanties(self):
        return {"sans_trace": self.sans_trace}

    def declarer_outils(self, outils):
        self.outils_recus = list(outils)
        return self._declare

    def _suivant(self):
        if not self.scenario:
            return iter([ct.Fin("")])
        return iter(self.scenario.pop(0))

    def envoyer(self, tour):
        self.tours.append(tour)
        return self._suivant()

    def repondre_outils(self, resultats):
        self.repondus.append(list(resultats))
        return self._suivant()


class Module:
    """Un MCP factice. Son comportement se dicte par outil."""

    def __init__(self, reponses=None, exigences=None, leve=None):
        self.reponses = reponses or {}
        self.exigences = exigences or {}
        self.leve = leve or set()
        self.appels = []

    def outils(self):
        return []

    def evaluer(self, nom, arguments):
        e = self.exigences.get(nom)
        return e(arguments) if callable(e) else e

    def appeler(self, nom, arguments):
        self.appels.append((nom, arguments))
        if nom in self.leve:
            raise RuntimeError("le pilote a lâché")
        r = self.reponses.get(nom)
        return r(arguments) if callable(r) else (r or ct.Resultat(texte="fait"))


class Registre:
    """Juste ce dont l'orchestrateur a besoin : un catalogue et des instances."""

    def __init__(self, catalogue, modules):
        self._catalogue = list(catalogue)
        self._modules = dict(modules)

    def outils(self):
        return list(self._catalogue)

    def module(self, ident):
        return self._modules.get(ident)


def outil(nom, source="poste", **kw):
    o = {"nom": nom, "source": source, "risque": ct.LECTURE,
         "droits": ["lire"], "description": "outil d'essai",
         "memorisable": True, "genre_retour": ct.AUCUN}
    o.update(kw)
    return o


def monter(scenario, catalogue=None, modules=None, droits=None, dit=None,
           interruption=None, **kw):
    """Assemble un orchestrateur complet sur des doubles."""
    c = cf.Config()
    for cle, v in (droits or {"lire": ct.AUTORISE}).items():
        c.ecrire(f"mcp.poste.droits.{cle}", v)
    c.ecrire("core.presse.texte.mode", cf.AUTORISER)
    c.ecrire("core.presse.image.mode", cf.AUTORISER)
    f = FileQuestions(pas=0.005)
    porte = Porte(c, f, journal=MUET)
    sas = Sas(c, journal=MUET)
    conn = Connecteur(scenario, **kw)
    reg = Registre(catalogue or [outil("poste.lire")],
                   modules or {"poste": Module()})
    o = Orchestrateur(conn, reg, porte, sas, interruption=interruption,
                      dire=dit, journal=MUET)
    return o, conn, reg, c, f


# ============================================================================
print("— A. Le canal ne s'ouvre pas sans garantie (§ 7.3) —")
# ============================================================================
o, conn, _, _, _ = monter([], sans_trace=True)
ok, motif = o.ouvrir_canal()
cas("session sans trace garantie : le canal s'ouvre", ok, detail=motif)
cas("… et les outils sont déclarés au connecteur", conn.outils_recus)
cas("… l'orchestrateur le sait", o.canal_ouvert)

o, conn, _, _, _ = monter([], sans_trace=False)
ok, motif = o.ouvrir_canal()
cas("session TRACÉE : le canal ne s'ouvre pas", not ok)
cas("… les outils ne sont PAS déclarés — et ne pas les envoyer ne suffirait "
    "pas : c'est le DÉSARMEMENT qui compte", conn.outils_recus is None)
cas("… et le motif le dit", "sans trace" in motif, detail=motif)
cas("… l'orchestrateur reste désarmé", not o.canal_ouvert)

o, conn, _, _, _ = monter([], sans_trace="impossible")
cas("« impossible » n'est pas « oui »", not o.ouvrir_canal()[0])

o, conn, _, _, _ = monter([], sans_trace=True, declare=(False, "trois pièces "
                                                              "sur cinq"))
ok, motif = o.ouvrir_canal()
cas("déclarer les outils peut ÉCHOUER chez un connecteur textuel, et l'échec "
    "désarme : l'utilisateur croirait le modèle outillé alors qu'il n'a rien "
    "reçu", not ok and not o.canal_ouvert, detail=motif)


class Cassé(Connecteur):
    def garanties(self):
        raise RuntimeError("le navigateur n'est pas lancé")


o, conn, _, _, _ = monter([])
o.connecteur = Cassé([])
cas("un connecteur qui LÈVE en rendant ses garanties désarme aussi",
    not o.ouvrir_canal()[0])

# ============================================================================
print()
print("— B. Un tour sans outil : la parole finale se prononce —")
# ============================================================================
dites = []
o, conn, _, _, _ = monter([[ct.Parole("bonjour"), ct.Fin("")]],
                          dit=dites.append)
r = o.tour("salut")
egal("le texte final est rendu", r.texte, "bonjour")
egal("… et prononcé", dites, ["bonjour"])
egal("… sans aucun appel", r.appels, 0)
egal("le connecteur a bien reçu un Tour", len(conn.tours), 1)
egal("… avec le texte de l'utilisateur", conn.tours[0].texte, "salut")

o, conn, _, _, _ = monter([[ct.Parole("a"), ct.Parole("b"), ct.Fin("")]])
egal("plusieurs paroles finales se recollent", o.tour("x").texte, "a\nb")

# ============================================================================
print()
print("— C. Un appel : autoriser, exécuter, rendre —")
# ============================================================================
mod = Module({"lire": ct.Resultat(texte="j'ai lu")})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {"x": 1}), ct.Fin("")],
     [ct.Parole("voilà"), ct.Fin("")]],
    modules={"poste": mod})
r = o.tour("lis")
egal("l'appel est exécuté", mod.appels, [("lire", {"x": 1})])
egal("… le nom court arrive au module, pas le nom préfixé", mod.appels[0][0],
     "lire")
egal("un résultat est rendu au connecteur", len(conn.repondus), 1)
egal("… apparié à l'identifiant de l'appel", conn.repondus[0][0][0], "1")
egal("… et il porte le compte rendu du module",
     conn.repondus[0][0][1].texte, "j'ai lu")
egal("la parole qui CLÔT la chaîne est le texte du tour", r.texte, "voilà")
egal("le résumé compte l'appel", r.appels, 1)

# ============================================================================
print()
print("— D. Un appel répond TOUJOURS — les cinq façons d'échouer —")
# ============================================================================
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.fantome", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]])
o.tour("x")
res = conn.repondus[0][0][1]
cas("1. outil INCONNU : une trame de résultat existe quand même",
    isinstance(res, ct.Resultat))
cas("… elle dit non", not res.ok)
cas("… et le motif l'explique au modèle", "dont tu disposes" in res.motif,
    detail=res.motif)

o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    droits={"lire": ct.INTERDIT})
o.tour("x")
res = conn.repondus[0][0][1]
cas("2. outil INTERDIT : une trame existe", not res.ok and res.motif,
    detail=res.motif)

mod = Module(leve={"lire"})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o.tour("x")
res = conn.repondus[0][0][1]
cas("3. module qui LÈVE : il tombe seul, et l'appel répond",
    not res.ok and "a échoué" in res.motif, detail=res.motif)

mod = Module({"lire": "pas un Resultat"})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o.tour("x")
res = conn.repondus[0][0][1]
cas("4. module qui rend n'importe quoi : refusé proprement",
    not res.ok and "Resultat" in res.motif, detail=res.motif)

mod = Module({"lire": ct.Resultat(texte="ok")},
             exigences={"lire": ct.Exigence(refus="la cible est hors du "
                                                  "dossier de travail")})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o.tour("x")
res = conn.repondus[0][0][1]
cas("5. module qui REFUSE lui-même : son motif part au LLM (Règle 3)",
    not res.ok and "hors du dossier" in res.motif, detail=res.motif)
cas("… et il n'a pas été appelé", mod.appels == [])

# ============================================================================
print()
print("— E. Le ⏹ ne s'arrête pas en silence —")
# ============================================================================
i = Interruption()
mod = Module({"lire": ct.Resultat(texte="fait")})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {"n": 1}),
      ct.AppelOutil("2", "poste.lire", {"n": 2}),
      ct.AppelOutil("3", "poste.lire", {"n": 3}), ct.Fin("")],
     [ct.Parole("fini"), ct.Fin("")]],
    modules={"poste": mod}, interruption=i)


class ModCoupeur(Module):
    def appeler(self, nom, arguments):
        r = super().appeler(nom, arguments)
        if len(self.appels) == 1:
            i.lever("bouton ⏹")
        return r


mod = ModCoupeur({"lire": ct.Resultat(texte="fait")})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {"n": 1}),
      ct.AppelOutil("2", "poste.lire", {"n": 2}),
      ct.AppelOutil("3", "poste.lire", {"n": 3}), ct.Fin("")],
     [ct.Parole("fini"), ct.Fin("")]],
    modules={"poste": mod}, interruption=i)
i.ouvrir_tour()
r = o.tour("trois choses")
egal("un seul appel a été exécuté", len(mod.appels), 1)
trames = conn.repondus[0] if conn.repondus else []
egal("… mais les TROIS ont reçu une trame", len(trames), 3)
cas("… et les deux suivantes disent « coupé », pour que le modèle sache que "
    "sa demande n'a PAS eu lieu",
    all("coupé" in t[1].motif for t in trames[1:]),
    detail=str([t[1].motif for t in trames[1:]]))

i2 = Interruption()
i2.lever("arrêt", definitif=True)
o, conn, _, _, _ = monter([[ct.Parole("jamais"), ct.Fin("")]],
                          interruption=i2)
r = o.tour("x")
cas("un arrêt de SESSION n'ouvre même pas le tour", r.interrompu
    and not conn.tours, detail=r.motif_arret)

# ============================================================================
print()
print("— F. La sourdine de chaîne —")
# ============================================================================
dites = []
mod = Module({"lire": ct.Resultat(texte="lu")})
o, conn, _, _, _ = monter(
    [[ct.Parole("je regarde…"), ct.AppelOutil("1", "poste.lire", {}),
      ct.Fin("")],
     [ct.Parole("la capture a bien été reçue"), ct.Fin("")]],
    modules={"poste": mod}, dit=dites.append)
r = o.tour("regarde")
egal("SEULE la réponse qui clôt la chaîne est prononcée : l'inverse donne un "
     "agent qui commente son travail et se tait sur sa conclusion", dites,
     ["la capture a bien été reçue"])
egal("… et c'est bien elle qui est rendue", r.texte,
     "la capture a bien été reçue")
egal("… la parole intermédiaire n'est pas perdue pour autant, elle est "
     "journalisée", r.relances, 1)

# ============================================================================
print()
print("— G. Le corps AMENDE le texte quand une pièce est rejetée —")
# ============================================================================
piece_ok = ct.Piece(genre=ct.TEXTE, nom="presse", texte="bonjour",
                    origine="presse", identifiant="p1")
mod = Module({"lire": ct.Resultat(texte="presse-papier joint",
                                  pieces=[piece_ok])})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
r = o.tour("x")
res = conn.repondus[0][0][1]
egal("une pièce retenue passe, et le texte n'est pas amendé", res.texte,
     "presse-papier joint")
egal("… elle voyage avec la trame de résultat, pas dans la file "
     "d'embarquement (§ 8.3)", len(res.pieces), 1)
egal("… et le résumé la compte", r.pieces_retenues, 1)

piece_img = ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=b"\x89PNG",
                     origine="capture", identifiant="i1")
mod = Module({"lire": ct.Resultat(texte="capture jointe", pieces=[piece_img])})
o, conn, _, c, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
c.ecrire("core.presse.image.mode", cf.DESACTIVE)
c.ecrire("mcp.poste.politiques.image", cf.DESACTIVE)
r = o.tour("x")
res = conn.repondus[0][0][1]
cas("une pièce REJETÉE ne part pas", not res.pieces)
cas("… et le texte est AMENDÉ : le mod avait écrit « capture jointe » avant "
    "que le corps ne décide", "NON transmise" in res.texte, detail=res.texte)
cas("… l'amendement dit au modèle de ne pas raisonner dessus",
    "ne raisonne pas" in res.texte, detail=res.texte)
cas("… et il NOMME la pièce, pour qu'on sache laquelle",
    "ecran.png" in res.texte, detail=res.texte)
egal("… le résumé la compte comme rejetée", r.pieces_rejetees, 1)

# ============================================================================
print()
print("— H. Le piétinement se DIT —")
# ============================================================================
mod = Module({"lire": ct.Resultat(texte="toujours pareil")})
salves = [[ct.AppelOutil(str(k), "poste.lire", {"x": 1}), ct.Fin("")]
          for k in range(6)] + [[ct.Parole("j'abandonne"), ct.Fin("")]]
o, conn, _, _, _ = monter(salves, modules={"poste": mod})
r = o.tour("boucle")
egal(f"le même appel n'est exécuté que {PIETINEMENT} fois", len(mod.appels),
     PIETINEMENT)
dernier = conn.repondus[-1][0][1]
cas("… ensuite on le DIT au modèle plutôt que de le laisser tourner",
    not dernier.ok and "déjà demandé" in dernier.motif, detail=dernier.motif)
cas("… et on lui suggère autre chose", "Essaie autre chose" in dernier.motif)

mod = Module({"lire": ct.Resultat(texte="ok")})
salves = [[ct.AppelOutil(str(k), "poste.lire", {"x": k}), ct.Fin("")]
          for k in range(6)] + [[ct.Parole("fini"), ct.Fin("")]]
o, conn, _, _, _ = monter(salves, modules={"poste": mod})
o.tour("travail")
egal("… mais un travail RÉEL, avec des arguments qui changent, se déroule : le "
     "piétinement se compte par signature, pas par nombre de tours",
     len(mod.appels), 6)

mod = Module({"lire": ct.Resultat(texte="ok")})
salves = [[ct.AppelOutil(str(k), "poste.lire", {"x": k}), ct.Fin("")]
          for k in range(TOURS_MAX + 3)]
o, conn, _, _, _ = monter(salves, modules={"poste": mod})
r = o.tour("sans fin")
cas("une boucle qui ne converge pas s'arrête, et le dit",
    r.motif_arret and "convergé" in r.motif_arret, detail=r.motif_arret)

# ============================================================================
print()
print("— I. L'orchestrateur ne sait rien du LLM —")
# ============================================================================
# On regarde le CODE, pas la prose : ce fichier explique justement la règle en
# nommant les deux cerveaux, et un `grep` naïf trouve alors la phrase qui
# interdit ce qu'il cherche. On retire donc commentaires et docstrings avant de
# chercher — c'est la différence entre « le code ne branche pas sur Copilot » et
# « le mot Copilot n'apparaît nulle part », et seule la première a du sens.
import ast

_fichier = Path(__file__).resolve().parent.parent / "core" / "orchestrateur.py"
_arbre = ast.parse(_fichier.read_text(encoding="utf-8"))
for _n in ast.walk(_arbre):
    if isinstance(_n, (ast.Module, ast.ClassDef, ast.FunctionDef,
                       ast.AsyncFunctionDef)) and ast.get_docstring(_n):
        _n.body = _n.body[1:]
_code = ast.unparse(_arbre).lower()
cas("aucune branche « copilot » ni « claude » dans le CODE de la boucle : "
    "c'est ce qui permet d'ajouter un cerveau sans y toucher, et un outil sans "
    "toucher au cerveau",
    "copilot" not in _code and "claude" not in _code,
    detail=[l for l in _code.splitlines()
            if "copilot" in l or "claude" in l][:2])
cas("… la PROSE, elle, a le droit de les nommer : c'est là qu'on explique "
    "pourquoi ils n'y sont pas",
    "copilot" in _fichier.read_text(encoding="utf-8").lower())


class ConnecteurQuiLeve(Connecteur):
    def envoyer(self, tour):
        raise RuntimeError("le navigateur a fermé")


o, conn, _, _, _ = monter([])
o.connecteur = ConnecteurQuiLeve([])
r = o.tour("x")
cas("un connecteur qui lève ne fait pas tomber le tour : le motif remonte",
    isinstance(r, Resume) and "levé" in r.motif_arret, detail=r.motif_arret)


class FluxQuiLeve:
    def __iter__(self):
        yield ct.Parole("un début")
        raise RuntimeError("la page a changé")


o, conn, _, _, _ = monter([])
o.connecteur.envoyer = lambda tour: iter(FluxQuiLeve())
r = o.tour("x")
cas("un flux qui lève au milieu garde ce qui avait déjà été rendu",
    "un début" in r.texte or r.motif_arret, detail=f"{r.texte} / {r.motif_arret}")

o, conn, _, _, _ = monter([[ct.Fin("le modèle a coupé")]])
r = o.tour("x")
egal("un Fin porteur d'un motif arrête le tour et le dit", r.motif_arret,
     "le modèle a coupé")

o, conn, _, _, _ = monter([["un événement inconnu", ct.Parole("suite"),
                            ct.Fin("")]])
r = o.tour("x")
egal("un événement inconnu est ignoré, il n'arrête rien", r.texte, "suite")

dites = []


def dire_casse(t):
    raise RuntimeError("carte son absente")


o, conn, _, _, _ = monter([[ct.Parole("important"), ct.Fin("")]],
                          dit=dire_casse)
r = o.tour("x")
egal("ne pas savoir PRONONCER une réponse ne la fait pas perdre : elle est "
     "dans le résumé, et le fil l'affichera", r.texte, "important")

# ============================================================================
print()
print("— J. evaluer() ne desserre jamais —")
# ============================================================================
mod = Module({"lire": ct.Resultat(texte="ok")},
             exigences={"lire": ct.Exigence(accord_humain=True,
                                            motif="ce cas-ci mérite un œil")})
o, conn, _, _, f = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod}, droits={"lire": ct.AUTORISE})

import threading
boite = {}
t = threading.Thread(target=lambda: boite.update(r=o.tour("x")), daemon=True)
t.start()
import time
fin = time.monotonic() + 3
while time.monotonic() < fin and f.en_attente() == 0:
    time.sleep(0.005)
q = f.prochaine()
cas("un module qui RELÈVE fait poser la question, malgré un réglage "
    "« autorisé »", q is not None, detail=str(q))
if q:
    cas("… et le motif du module y arrive", "mérite un œil" in q.message,
        detail=q.message)
    f.repondre(q.id, "Oui")
t.join(3)
cas("… puis l'appel s'exécute", mod.appels, detail=str(mod.appels))


class ModEvaluerCasse(Module):
    def evaluer(self, nom, arguments):
        raise RuntimeError("je ne sais pas juger")


mod = ModEvaluerCasse({"lire": ct.Resultat(texte="ok")})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o.tour("x")
cas("un evaluer() qui LÈVE ne desserre rien : on continue sans son avis, et "
    "la porte applique le réglage seul", conn.repondus[0][0][1].ok)

# ============================================================================
print()
print("— K. Les productions descendent par la politique du § 10 —")
# ============================================================================
atterris = []
mod = Module({"lire": ct.Resultat(
    texte="fichier écrit",
    productions=[ct.Production(nom="rapport.md", contenu=b"# titre")])})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o._deposer = lambda prod, ident: atterris.append((prod.nom, ident)) or "workspace/rapport.md"
r = o.tour("écris")
egal("une production passe par le corps, pas par le mod : sinon "
     "`core.fichiers_entrants` ne se déclencherait jamais pour lui", atterris,
     [("rapport.md", "poste")])
egal("… et le résumé porte ce qu'elle est devenue",
     r.productions[0][1], "workspace/rapport.md")
cas("… et elle ne remonte PAS au modèle avec le résultat : elle descend",
    not conn.repondus[0][0][1].productions)

mod = Module({"lire": ct.Resultat(
    productions=[ct.Production(nom="x", contenu=b"")])})
o, conn, _, _, _ = monter(
    [[ct.AppelOutil("1", "poste.lire", {}), ct.Fin("")],
     [ct.Parole("bon"), ct.Fin("")]],
    modules={"poste": mod})
o._deposer = lambda prod, ident: (_ for _ in ()).throw(OSError("disque plein"))
r = o.tour("x")
cas("un dépôt impossible ne fait pas tomber le tour", isinstance(r, Resume))

# ============================================================================
print()
print("— G. Le corps sait DÉSIGNER son cerveau —")
# ============================================================================
# Le segment qui manquait, et il tenait à une question sans réponse : « quel
# est le cerveau ? ». `ai.actif` n'était lu que pour écrire un libellé dans la
# barre d'état. On cochait un connecteur, il démarrait, et rien ne lui était
# jamais envoyé — la boucle était entière et personne n'y entrait.
from core.registre import Registre

RACINE = Path(__file__).resolve().parent.parent
MODS = RACINE / "tests" / "mods"


def registre_ai(actif: str = "", monter: bool = False):
    c = cf.Config(racine=RACINE)
    r = Registre({"ai": MODS / "AIConnector"}, c)
    r.decouvrir()
    noms = [e.nom for e in r.entrees.values() if e.espace == "ai"]
    if monter and noms:
        c.ecrire(f"ai.{noms[0]}.actif", True)
        r.activer(next(k for k, e in r.entrees.items() if e.nom == noms[0]))
    c.ecrire("ai.actif", actif or (noms[0] if monter and noms else ""))
    return r, noms


_r, _noms = registre_ai()
_cerveau, _motif = _r.cerveau()
cas("sans cerveau choisi, on rend le MOTIF plutôt que None tout court : "
    "« aucun n'est branché », « il n'a pas démarré » et « il n'y en a aucun "
    "d'installé » ne se corrigent pas au même endroit",
    _cerveau is None and "branché" in _motif, detail=_motif)

_r, _noms = registre_ai(actif="fantome")
_cerveau, _motif = _r.cerveau()
cas("un cerveau réglé qui n'existe plus est NOMMÉ — on cherche « fantome », "
    "on ne cherche pas une panne", _cerveau is None and "fantome" in _motif,
    detail=_motif)

_r, _noms = registre_ai(actif=_noms[0] if _noms else "x")
_cerveau, _motif = _r.cerveau()
cas("choisi mais pas démarré : on le dit AUSSI, sinon on croit le canal "
    "ouvert", _cerveau is None and "démarré" in _motif, detail=_motif)

_r, _noms = registre_ai(monter=True)
_cerveau, _motif = _r.cerveau()
cas("choisi ET démarré : c'est l'INSTANCE qui revient, prête pour "
    "l'orchestrateur", _cerveau is not None and _motif == "",
    detail=f"{_cerveau!r} / {_motif}")
cas("… et c'est bien un connecteur, pas n'importe quel module actif",
    isinstance(_cerveau, ct.ConnecteurIA), detail=type(_cerveau).__name__)

# Le NOM DE CONFIGURATION, jamais la clé du registre (§ 11.1) : la clé est
# qualifiée « ai.<id> » le jour où les deux espaces portent le même nom court,
# et interroger le registre avec le nom court rendrait alors None sans un mot.
_c = cf.Config(racine=RACINE)
_r2 = Registre({"ai": MODS / "AIConnector", "mcp": MODS / "MCP"}, _c)
_r2.decouvrir()
_ai = [(k, e) for k, e in _r2.entrees.items() if e.espace == "ai"]
if _ai:
    _cle, _e = _ai[0]
    _c.ecrire(f"ai.{_e.nom}.actif", True)
    _r2.activer(_cle)
    _c.ecrire("ai.actif", _e.nom)
    cas("le cerveau se retrouve par son nom de CONFIGURATION, même quand la "
        "clé du registre est qualifiée autrement",
        _r2.cerveau()[0] is not None, detail=f"clé={_cle} nom={_e.nom}")

# ---------------------------------------------------------------------------
# UN CERVEAU S'OUVRE AVEC LA SESSION, JAMAIS AVANT.
# Un connecteur `ai` démarre un NAVIGATEUR. Activé au montage de la fenêtre, il
# ouvrait Edge avant que l'interface n'existe — et le sélecteur de compte
# Microsoft posait sa question sur le fil d'interface, c'est-à-dire sur celui
# qui devait l'afficher. L'application demandait le compte avant d'être là, et
# se figeait à l'attendre. Quelqu'un venu régler son micro n'a pas non plus à
# voir une console s'ouvrir.
_c7 = cf.Config(racine=RACINE)
_r7 = Registre({"ai": MODS / "AIConnector", "mcp": MODS / "MCP"}, _c7)
_r7.decouvrir()
for _cle7, _e7 in _r7.entrees.items():
    _c7.ecrire(f"{_e7.espace}.{_e7.nom}.actif", True)
_echecs7 = _r7.activer_les_coches(espaces=("mcp",))
_ai_ouverts = [k for k, e in _r7.entrees.items()
               if e.espace == "ai" and _r7.module(k) is not None]
egal("cochés ou non, AUCUN connecteur `ai` ne démarre quand on restreint aux "
     "MCP — c'est ce qui empêche un navigateur de s'ouvrir avant l'interface",
     _ai_ouverts, [])
_mcp_ouverts = [k for k, e in _r7.entrees.items()
                if e.espace == "mcp" and _r7.module(k) is not None]
cas("… et les MCP, eux, démarrent bien : la restriction ne doit pas tout "
     "éteindre", _mcp_ouverts != [], detail=str(_r7.etats()))
_tous = Registre({"ai": MODS / "AIConnector"}, _c7)
_tous.decouvrir()
_tous.activer_les_coches()
cas("sans restriction, le connecteur démarre — c'est ce que fait le "
    "▶ Démarrer, sur un fil de travail",
    any(_tous.module(k) is not None for k, e in _tous.entrees.items()
        if e.espace == "ai"), detail=str(_tous.etats()))

# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
