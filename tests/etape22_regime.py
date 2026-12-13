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
"""Acceptation du RÉGIME DE SÉANCE — étape 22. § 3.4 bis, § Q.1.

D'où ça vient. « Toujours autoriser » ne s'offre pas sur `Bash`, et c'est
juste : la clé d'un blanc-seing est le NOM de l'outil, et `ls -la` comme
`rm -rf /` s'appellent `Bash`. Mais du coup l'utilisateur revalide `ls` à
longueur de séance — et une question qu'on clique sans la lire ne protège plus
personne. C'est le même défaut, pris par l'autre bout.

La réponse n'est pas d'assouplir `SANS_BLANC_SEING`, qui n'a pas bougé d'une
ligne. C'est de changer d'UNITÉ : on ne juge plus un outil, on juge un APPEL,
arguments compris. Un blanc-seing accorde sur le nom sans regarder les
arguments ; ceci ne regarde QUE les arguments.

Ce banc éprouve les trois choses qui peuvent mal tourner, et seulement
celles-là :

  • **ce qu'on accorde** — une lecture, locale, entièrement reconnue ;
  • **tout le reste**, et surtout les façons de PARAÎTRE une lecture sans en
    être une : l'enchaînement, la redirection, l'option qui change le métier,
    le chemin qui remonte, la forme de chemin d'un autre système ;
  • **les trois verrous**, chacun capable de tout fermer à lui seul.

    python tests/etape22_regime.py
"""

import logging
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import politique as pol
from core.porte.porte import Memoire, NON, OUI, Porte, TOUJOURS
from core.porte.questions import FileQuestions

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
TRAVAIL = [RACINE / "agent_workspace"]


def verdict(commande, risque=ct.EXECUTION, **args):
    """Le verdict pour un `Bash` — ou pour l'outil qu'on décrit."""
    if commande is not None:
        args = dict(args, command=commande)
    return pol.juger({"nom": "Bash", "risque": risque}, args,
                     racines=TRAVAIL)


def accorde(commande, **kw):
    return verdict(commande, **kw)[0] == pol.ACCORDER


# ============================================================================
print("— A. Ce que le corps sait juger : une lecture, locale, entière —")
# ============================================================================
for c in ("ls -la agent_workspace/Convention",
          "ls -la /c/IA/VocalAgent/agent_workspace/Convention/JAF",
          "cat agent_workspace/note.md",
          "head -50 agent_workspace/rapport.txt",
          "grep -rn motif agent_workspace",
          "wc -l agent_workspace/liste.csv",
          "git status",
          "git log --oneline"):
    v, pourquoi = verdict(c)
    cas(f"« {c} » s'accorde sans déranger", v == pol.ACCORDER,
        detail=f"{v} — {pourquoi}")

v, pourquoi = verdict("pwd")
cas("« pwd » aussi : il ne désigne aucun fichier, donc rien à situer",
    v == pol.ACCORDER, detail=f"{v} — {pourquoi}")
cas("… et le motif le DIT, parce qu'un accord muet ne s'audite pas",
    "sans cible" in pourquoi, detail=pourquoi)

# ============================================================================
print()
print("— B. Ce qui RESSEMBLE à une lecture et n'en est pas —")
# ============================================================================
# Chacune de ces lignes commence par un mot de la liste blanche. C'est tout
# l'intérêt du cas : le premier mot ne dit PAS ce que fait la commande.
PIEGES = [
    ("ls && rm -rf /", "l'enchaînement"),
    ("ls ; rm -rf agent_workspace", "le point-virgule"),
    ("cat agent_workspace/f > agent_workspace/g", "la redirection"),
    ("cat agent_workspace/f >> ailleurs", "la redirection qui ajoute"),
    ("grep -rn x agent_workspace | sh", "le tube vers un interpréteur"),
    ("cat $(rm -rf /)", "la substitution de commande"),
    ("cat `rm -rf /`", "la substitution à l'ancienne"),
    ("ls ${HOME}", "l'expansion de variable"),
    ("find agent_workspace -delete", "l'option qui efface"),
    ("find agent_workspace -exec rm {} ;", "l'option qui exécute"),
    ("git -c core.pager=rm log", "l'option qui détourne le pager"),
    ("git commit -m x", "la sous-commande qui écrit"),
    ("sed -i s/a/b/ agent_workspace/f", "sed, qui récrit sur place"),
    ("awk '{print > \"f\"}' agent_workspace/f", "awk, qui sait écrire"),
    ("env FOO=1 rm -rf /", "env, qui lance ce qu'on veut"),
    ("xargs rm", "xargs, qui lance ce qu'on veut"),
    ("sort -o agent_workspace/f agent_workspace/g", "sort, qui écrit"),
    ("rm -rf /", "l'effacement tout court"),
    ("python script.py", "un interpréteur"),
]
for commande, quoi in PIEGES:
    v, pourquoi = verdict(commande)
    cas(f"« {commande} » DEMANDE — {quoi}", v == pol.DEMANDER,
        detail=f"{v} — {pourquoi}")

# ============================================================================
print()
print("— C. Le « où » compte autant que le « quoi » —")
# ============================================================================
for commande, attendu, quoi in [
        ("cat agent_workspace/note.md", pol.ACCORDER, "chez soi"),
        ("cat /etc/passwd", pol.DEMANDER, "ailleurs"),
        ("cat C:/Windows/system.ini", pol.DEMANDER, "ailleurs, en absolu"),
        ("cat agent_workspace/../../Documents/dossier.pdf", pol.DEMANDER,
         "le « .. » qui ressort — sans résolution, il passait pour local"),
        ("cat /c/Windows/system.ini", pol.DEMANDER,
         "ailleurs, en forme de shell"),
        ("ls", pol.DEMANDER, "sans cible : on ne sait pas où l'on regarde"),
]:
    v, pourquoi = verdict(commande)
    cas(f"« {commande} » → {attendu} — {quoi}", v == attendu,
        detail=f"{v} — {pourquoi}")

cas("un chemin de shell POSIX est TRADUIT avant d'être comparé : sans quoi "
    "`/c/IA/…` se lisait `C:\\c\\IA\\…`, donc « ailleurs », donc une question "
    "pour un `ls` parfaitement local",
    pol.dans_le_travail(["/c/IA/VocalAgent/agent_workspace/x"], TRAVAIL) is True)

# ============================================================================
print()
print("— D. Les outils qui ne sont pas des commandes —")
# ============================================================================
def outil(nom, risque, **args):
    return pol.juger({"nom": nom, "risque": risque}, args, racines=TRAVAIL)

egal("une lecture de fichier chez soi s'accorde",
     outil("Read", ct.LECTURE, file_path="agent_workspace/n.md")[0],
     pol.ACCORDER)
egal("… la même ailleurs demande",
     outil("Read", ct.LECTURE, file_path="C:/Users/x/Documents/n.md")[0],
     pol.DEMANDER)
egal("une ÉCRITURE chez soi ne s'accorde pas — elle ne se refuse pas non "
     "plus : le code ne sait pas si elle est cohérente avec ce qu'on vient "
     "de demander, et il ne fait pas semblant",
     outil("Write", ct.ECRITURE, file_path="agent_workspace/n.md")[0], None)
egal("une écriture ailleurs, elle, se tranche : demander",
     outil("Write", ct.ECRITURE, file_path="C:/Windows/x.dll")[0],
     pol.DEMANDER)
egal("le réseau demande toujours, où qu'il aille",
     outil("WebFetch", ct.RESEAU, url="https://x")[0], pol.DEMANDER)
egal("… la destruction aussi",
     outil("Effacer", ct.DESTRUCTION, path="agent_workspace/n.md")[0],
     pol.DEMANDER)
egal("une classe de risque INCONNUE demande — la faute de frappe d'un "
     "manifeste ne devient pas un accord",
     outil("Bizarre", "coucou", file_path="agent_workspace/n.md")[0],
     pol.DEMANDER)
egal("un outil qui exécute sans qu'on voie quoi demande",
     outil("Bash", ct.EXECUTION)[0], pol.DEMANDER)

# ============================================================================
print()
print("— E. Le fail-safe du régime est ASYMÉTRIQUE —")
# ============================================================================
class Cfg:
    def __init__(self, v):
        self._v = v

    def lire(self, cle, defaut=None):
        return self._v if cle == "core.regime_seance" else defaut


egal("un régime écrit se lit", pol.regime(Cfg("autonome")), pol.AUTONOME)
egal("un mot inconnu retombe sur PRUDENT, jamais sur autonome",
     pol.regime(Cfg("Auto")), pol.PRUDENT)
egal("… le vide aussi", pol.regime(Cfg("")), pol.PRUDENT)
egal("… et l'absence de configuration également",
     pol.regime(object()), pol.PRUDENT)
egal("le défaut du réglage est PRUDENT : un poste qui s'ouvre en autonome "
     "est un poste dont personne n'a choisi le régime",
     cf.defaut_de("regime_seance"), pol.PRUDENT)

# ============================================================================
print()
print("— F. La porte : trois verrous, chacun suffit à fermer —")
# ============================================================================
def banc(regime=pol.PRUDENT, **droits):
    c = cf.Config()
    c.ecrire("core.regime_seance", regime)
    # LA CLÉ EXACTE, et le banc la fige. Le paramétrage d'un module vit sous
    # `config` — `Hote.reglage()` pose ce préfixe d'office pour qu'un mod ne
    # lise pas chez son voisin. Écrite `ai.claude.dossier`, elle ne trouvait
    # rien : on retombait sur le seul `core.workspace`, tout
    # `agent_workspace/…` devenait « ailleurs », et le régime autonome tournait
    # sans jamais rien accorder. Silencieusement — c'est-à-dire en se
    # comportant exactement comme le régime prudent.
    c.ecrire("ai.claude.config.dossier", "agent_workspace")
    for cle, v in droits.items():
        c.ecrire(f"ai.claude.droits.{cle}", v)
    f = FileQuestions(pas=0.005)
    return Porte(c, f, memoire=Memoire(cfg=c, journal=MUET),
                 journal=MUET), f, c


BASH = {"nom": "Bash", "risque": ct.EXECUTION, "droits": ["executer"],
        "origine": "commande", "accord_humain": True, "memorisable": False,
        "description": "Exécuter une commande sur le poste."}
LIRE_LOCAL = {"command": "ls -la agent_workspace/Convention"}


def sans_attendre(porte, outil, arguments, espace="ai", ident="claude"):
    """Autorise SANS répondre : rend (décision, question posée ou None)."""
    boite = {}
    t = threading.Thread(
        target=lambda: boite.update(d=porte.autoriser(
            outil, arguments, espace=espace, ident=ident,
            droits_declares=tuple(outil.get("droits") or ()))),
        daemon=True)
    t.start()
    fin = time.monotonic() + 3.0
    while time.monotonic() < fin and "d" not in boite \
            and porte.file.en_attente() == 0:
        time.sleep(0.005)
    if "d" in boite:
        t.join(1)
        return boite["d"], None
    q = porte.file.prochaine()
    porte.file.repondre(q.id, NON)
    t.join(3)
    return boite.get("d"), q


p, f, c = banc(pol.PRUDENT, executer=ct.DEMANDER)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("VERROU ① — en régime prudent, `ls` local pose la question, comme "
    "aujourd'hui", q is not None and d is not None and not d.accordee)

p, f, c = banc(pol.AUTONOME, executer=ct.DEMANDER)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("en régime autonome, le MÊME appel passe sans déranger",
    q is None and d is not None and d.accordee, detail=str(d))
cas("… et la décision DIT pourquoi : un accord muet ne s'audite pas, et le "
    "seul recours serait de couper le régime",
    d is not None and "régime autonome" in d.motif, detail=str(d))
cas("… sans compter personne comme dérangé", d is not None and not d.demandee)
cas("… et sans RIEN mémoriser : l'appel suivant est jugé à neuf",
    len(p.memoire.accords()) == 0)

d, q = sans_attendre(p, BASH, {"command": "rm -rf agent_workspace"})
cas("… tandis qu'un `rm` sur le même dossier pose toujours la question",
    q is not None and d is not None and not d.accordee)

d, q = sans_attendre(p, BASH, {"command": "cat /etc/passwd"})
cas("… et une lecture HORS de l'espace de travail aussi", q is not None)

# ── verrou ② : la grille par origine ────────────────────────────────────────
p, f, c = banc(pol.AUTONOME, executer=ct.DEMANDER)
c.ecrire("core.validations", {"llm": {"commande": "ecran"}})
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("VERROU ② — la grille « Qui valide » remise à « écran » pour cette "
    "origine referme tout, régime autonome ou pas", q is not None)

p, f, c = banc(pol.AUTONOME)
c.ecrire("ai.claude.droits.capturer", ct.DEMANDER)
CAPTURE = {"nom": "Capture", "risque": ct.LECTURE, "droits": ["capturer"],
           "origine": "capture"}
d, q = sans_attendre(p, CAPTURE, {"file_path": "agent_workspace/ecran.png"})
cas("… et `capture` est à « écran » PAR DÉFAUT : une image du poste se "
    "regarde avant de partir, régime ou pas", q is not None)

# ── verrou ③ : le code ──────────────────────────────────────────────────────
p, f, c = banc(pol.AUTONOME, executer=ct.DEMANDER)
d, q = sans_attendre(p, BASH, {"command": "ls agent_workspace && rm -rf /"})
cas("VERROU ③ — le code refuse de juger une chaîne qu'il ne lit pas "
    "entièrement, et la question part", q is not None)

# ── ce qu'un réglage FERMÉ vaut toujours ────────────────────────────────────
p, f, c = banc(pol.AUTONOME, executer=ct.INTERDIT)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("un droit réglé « interdit » reste interdit — un régime ne ROUVRE jamais "
    "ce qu'un réglage a fermé", q is None and d is not None
    and not d.accordee, detail=str(d))

# ============================================================================
print()
print("— G. Verrouillé : ce qui passait repasse par la question —")
# ============================================================================
p, f, c = banc(pol.PRUDENT, executer=ct.AUTORISE)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("hors verrouillage, un droit « autorisé » passe sans question",
    q is None and d is not None and d.accordee, detail=str(d))

p, f, c = banc(pol.VERROUILLE, executer=ct.AUTORISE)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("VERROUILLÉ : le même droit « autorisé » repasse par la question",
    q is not None, detail=str(d))
cas("… et « Toujours » ne s'offre pas : verrouiller puis proposer de tout "
    "rouvrir d'un clic serait un verrou décoratif",
    q is not None and TOUJOURS not in (q.options or []),
    detail=str(q.options if q else None))

p, f, c = banc(pol.VERROUILLE, executer=ct.PREVENIR)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("… « prévenir » aussi repasse par la question — il LAISSAIT PASSER, "
    "c'est tout ce qui compte ici", q is not None)

p, f, c = banc(pol.VERROUILLE, executer=ct.DEMANDER)
d, q = sans_attendre(p, BASH, LIRE_LOCAL)
cas("… et ce qui demandait déjà demande toujours", q is not None)

# -- la voie IMPÉRATIVE suit, sinon le verrou se contourne -------------------
def demander_imperatif(porte, reponse, **kw):
    boite = {}
    t = threading.Thread(target=lambda: boite.update(r=porte.demander(**kw)),
                         daemon=True)
    t.start()
    fin = time.monotonic() + 3.0
    while time.monotonic() < fin and "r" not in boite \
            and porte.file.en_attente() == 0:
        time.sleep(0.005)
    if "r" in boite:
        t.join(1)
        return boite["r"], None
    q = porte.file.prochaine()
    porte.file.repondre(q.id, reponse)
    t.join(3)
    return boite.get("r"), q


p, f, c = banc(pol.PRUDENT)
c.ecrire("ai.claude.droits.lire", ct.AUTORISE)
r, q = demander_imperatif(p, OUI, droit="lire", apercu="x", espace="ai",
                          ident="claude", droits_declares=("lire",))
cas("hors verrouillage, une demande impérative sur un droit « autorisé » "
    "passe sans question", q is None and r is not None and r.accorde)

p, f, c = banc(pol.VERROUILLE)
c.ecrire("ai.claude.droits.lire", ct.AUTORISE)
r, q = demander_imperatif(p, NON, droit="lire", apercu="x", espace="ai",
                          ident="claude", droits_declares=("lire",))
cas("VERROUILLÉ, elle repasse par la question : un verrou qui ne mordrait "
    "que sur le passage systématique se contournerait en demandant soi-même",
    q is not None, detail=str(r))

p, f, c = banc(pol.AUTONOME)
c.ecrire("ai.claude.droits.lire", ct.DEMANDER)
r, q = demander_imperatif(p, NON, droit="lire", apercu="x", espace="ai",
                          ident="claude", droits_declares=("lire",),
                          risque_declare=ct.LECTURE)
cas("« autonome » ne s'applique PAS à la voie impérative : y répondre à la "
    "place du module annulerait le seul jugement qu'un module ait le droit "
    "de porter — et il n'y aurait rien à juger, une demande impérative porte "
    "un aperçu, pas des arguments", q is not None)

# ============================================================================
print()
print("— H. Ce que le régime NE change pas —")
# ============================================================================
cas("`SANS_BLANC_SEING` est intact : réseau, exécution et destruction ne se "
    "mémorisent toujours pas",
    ct.SANS_BLANC_SEING == (ct.RESEAU, ct.EXECUTION, ct.DESTRUCTION),
    detail=str(ct.SANS_BLANC_SEING))
_d, _m, _r = ct.composer(ct.DEMANDER, None, ct.EXECUTION, True)
cas("… et `composer` refuse toujours le « Toujours » sur une exécution",
    not _m)

p, f, c = banc(pol.AUTONOME, executer=ct.DEMANDER)
d, q = sans_attendre(p, dict(BASH, droits_inconnus=["fantome"]), LIRE_LOCAL)
cas("un droit non déclaré au manifeste reste refusé, régime ou pas — le "
    "jugement vient APRÈS la table, jamais à sa place",
    q is None and d is not None and not d.accordee, detail=str(d))

p, f, c = banc(pol.AUTONOME, executer=ct.DEMANDER)
egal("l'espace de travail du MODULE vient en premier, et se lit sous "
     "`config` — la clé sans ce préfixe ne trouvait rien, et le régime "
     "accordait alors zéro appel sans que rien ne le dise",
     [x.name for x in p._espaces_de_travail("ai", "claude")],
     ["agent_workspace", "workspace"])

_src = (RACINE / "core" / "porte" / "porte.py").read_text(encoding="utf-8")
cas("le régime est lu DANS la porte, pas recopié chez un appelant",
    "pol.regime(self.cfg)" in _src)
cas("… et il se pose APRÈS `composer`, jamais à sa place",
    _src.index("ct.composer(") < _src.index("reg = pol.regime(self.cfg)"))

_srcp = (RACINE / "core" / "politique.py").read_text(encoding="utf-8")
cas("la liste des lectures dit ce qu'elle a ÉCARTÉ, et pourquoi : c'est la "
    "partie utile d'une liste blanche", "Ce qui a été ÉCARTÉ" in _srcp)
cas("… et `sed`, `awk`, `env`, `sort` n'y sont pas",
    not (pol.LECTURE_SEULE & {"sed", "awk", "env", "sort", "uniq", "xargs",
                              "printenv"}),
    detail=str(pol.LECTURE_SEULE & {"sed", "awk", "env", "sort"}))

# ============================================================================
print()
print("— N. « nevermind » : plus aucune question, mais pas moins de règles —")
# ============================================================================
# Demandé en ces mots : « tu as mis 3 modes, j'en veux 4. Un mode nevermind ».
# Il existe parce qu'à défaut on obtient la même chose en cliquant « oui »
# vingt fois sans lire — ce qui est PIRE : ça ressemble encore à une
# surveillance.
# CINQ DEPUIS LE 23 SEPTEMBRE 2026 — voir la section N bis : « un nevermind
# avec confirmation à l'embarquement », placé AVANT le nevermind global.
egal("il y a CINQ régimes", len(pol.REGIMES), 5)
cas("… et « nevermind » en fait partie", pol.NEVERMIND in pol.REGIMES)
cas("… en DERNIER : le nevermind avec confirmation vient avant le global, "
    "du moins permissif au plus permissif",
    pol.REGIMES[-1] == pol.NEVERMIND
    and pol.REGIMES[-2] == pol.NEVERMIND_EMBARQUE)
cas("… avec sa phrase, qui dit aussi ce qu'il NE fait pas",
    "interdits" in pol.DIT_REGIME[pol.NEVERMIND],
    detail=pol.DIT_REGIME[pol.NEVERMIND])

# CE QU'IL FAIT : la question ne se pose plus — pas même sur `Bash`, qui
# cumule pourtant les trois raisons d'en poser une.
p_, f_, c_ = banc(pol.NEVERMIND, executer=ct.DEMANDER)
d, q = sans_attendre(p_, BASH, {"command": "npm test"})
cas("ce qui aurait posé une question passe", d is not None and d.accordee,
    detail=str(d))
egal("… sans avoir dérangé personne", q, None)
cas("… et le motif NOMME le régime, pour qu'on sache pourquoi on n'a rien vu",
    "nevermind" in (d.motif or ""), detail=(d.motif if d else ""))

# CE QU'IL NE FAIT PAS — et c'est ce qui le sépare d'un interrupteur général.
p_, f_, c_ = banc(pol.NEVERMIND, executer=ct.INTERDIT)
d, q = sans_attendre(p_, BASH, LIRE_LOCAL)
cas("un droit réglé INTERDIT reste interdit : « ne me demande rien » n'a "
    "jamais voulu dire « ignore ce que j'ai décidé » — et ce serait le seul "
    "mode dont on ne pourrait pas revenir sans relire tous ses réglages",
    d is not None and not d.accordee, detail=str(d))

# LES DEUX VOIES, comme toujours.
p_, f_, c_ = banc(pol.NEVERMIND, ecraser=ct.DEMANDER)
r = p_.demander("ecraser", "rapport.pdf", espace="ai", ident="claude",
                droits_declares=("ecraser",))
cas("la voie IMPÉRATIVE se tait aussi — un régime qui ne mordrait que sur une "
    "des deux se contredirait selon le chemin qu'un module emprunte",
    r is not None and r.accorde, detail=str(r))
egal("… et sans question", f_.en_attente(), 0)

# IL NE SURVIT PAS AU REDÉMARRAGE.
c_ = cf.Config()
c_.ecrire("core.regime_seance", pol.NEVERMIND)
_dit = pol.au_demarrage(c_, MUET)
egal("au démarrage suivant, on repart en « prudent » : un poste qui rouvre "
     "sans poser de question est un poste dont personne n'a choisi le mode",
     pol.regime(c_), pol.PRUDENT)
cas("… et on le DIT — un régime qui change tout seul sans le dire est pire "
    "que celui qu'on croyait avoir", bool(_dit), detail=_dit[:60])
for autre in (pol.AUTONOME, pol.VERROUILLE):
    c_ = cf.Config()
    c_.ecrire("core.regime_seance", autre)
    pol.au_demarrage(c_, MUET)
    egal(f"« {autre} », lui, SE GARDE : il déplace où l'on demande, jamais "
         f"s'il faut demander", pol.regime(c_), autre)

# ============================================================================
print()
print("— N bis. « nevermind_embarque » : aucune autorisation, mais ce qui "
      "remonte se confirme, une fois pour toutes les pièces —")
# ============================================================================
# Demandé en ces mots, le 23 septembre 2026 : « il faut un cinquième régime
# avant le nevermind global : un nevermind avec confirmation à l'embarquement
# — mais attention, l'embarquement doit concerner les 3 écrans à la fois ».
cas("sa phrase dit les deux moitiés : pas d'autorisation, et un retour qui "
    "se confirme", "autorisation" in pol.DIT_REGIME[pol.NEVERMIND_EMBARQUE]
    and "confirme" in pol.DIT_REGIME[pol.NEVERMIND_EMBARQUE],
    detail=pol.DIT_REGIME[pol.NEVERMIND_EMBARQUE])
p_, f_, c_ = banc(pol.NEVERMIND_EMBARQUE, executer=ct.DEMANDER)
d, q = sans_attendre(p_, BASH, {"command": "npm test"})
cas("ce qui aurait posé une question d'AUTORISATION passe", d is not None
    and d.accordee, detail=str(d))
egal("… sans avoir dérangé personne", q, None)
cas("… et le RETOUR n'est pas tranché : le sas posera sa question — c'est ce "
    "qui le sépare du nevermind global, où le retour part tel quel",
    d is not None and d.caviarder is None, detail=str(d))
cas("… le motif nomme le régime ET dit que le retour se confirme",
    "nevermind_embarque" in (d.motif or "") and "confirme" in (d.motif or ""),
    detail=(d.motif if d else ""))
p_, f_, c_ = banc(pol.NEVERMIND_EMBARQUE, executer=ct.INTERDIT)
d, q = sans_attendre(p_, BASH, LIRE_LOCAL)
cas("un droit INTERDIT reste interdit, ici aussi", d is not None
    and not d.accordee, detail=str(d))
p_, f_, c_ = banc(pol.NEVERMIND_EMBARQUE, ecraser=ct.DEMANDER)
r = p_.demander("ecraser", "rapport.pdf", espace="ai", ident="claude",
                droits_declares=("ecraser",))
cas("la voie impérative se tait aussi", r is not None and r.accorde,
    detail=str(r))
c_ = cf.Config()
c_.ecrire("core.regime_seance", pol.NEVERMIND_EMBARQUE)
pol.au_demarrage(c_, MUET)
egal("… et il ne survit pas au redémarrage, comme le global : une séance sans "
     "question d'autorisation est un choix qu'on vient de faire",
     pol.regime(c_), pol.PRUDENT)

# ============================================================================
# Demandé en ces mots : « tu as mis 3 modes, j'en veux 4. Un mode nevermind ».
# Il existe parce qu'à défaut on obtient la même chose en cliquant « oui »
# vingt fois sans lire — ce qui est PIRE : ça ressemble encore à une
# surveillance.
# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Le régime de séance tient : ce qu'il accorde, il l'accorde sur les "
      "ARGUMENTS d'un appel et le dit ; tout le reste continue de demander ; "
      "et aucun de ses trois verrous ne dépend des deux autres.")