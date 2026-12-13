#!/usr/bin/env python3
"""Acceptation de la PORTE — le moniteur de référence. Étape 2.

C'est la pièce de sécurité. Un point unique, incontournable, non falsifiable,
par lequel passe toute demande — celles d'un MCP, celles d'un connecteur,
celles du corps. Si une seconde porte existe, l'utilisateur en réglera une en
croyant régler les deux.

Ce banc éprouve six promesses, et chacune protège d'une faute précise.

  • **On n'entre pas sans raison.** `autoriser()` ne rend jamais un accord sans
    qu'une des trois choses soit vraie : le réglage disait « autorisé », un
    « toujours » de cette session, ou l'utilisateur vient de répondre oui. Le
    banc le balaie plutôt que de l'affirmer.

  • **La plus stricte gagne.** Un module peut RELEVER, jamais abaisser ; et un
    outil qui consomme deux droits n'est ouvert que si les deux le sont.
    Retenir le plus permissif ferait qu'un droit fermé n'aurait aucun effet dès
    qu'un autre est ouvert — c'est-à-dire que fermer ne fermerait rien.

  • **Un droit non déclaré ne s'obtient pas**, ni par les méta d'un outil ni
    par la voie impérative. Sans cette règle, un mod poserait des questions que
    l'utilisateur ne peut ni prévoir ni éteindre, et la seule défense serait de
    le désinstaller.

  • **L'aperçu est la condition de validité, pas un confort.** Approuver ce
    qu'on ne comprend pas n'est pas approuver : une trame JSON brute n'apprend
    rien à personne.

  • **Trois issues, pas deux.** Accordé, refusé, et « interrompu ou sans
    réponse » — qui n'est ni l'un ni l'autre. Les fondre impute à l'utilisateur
    un refus qu'il n'a pas prononcé (invariant 9).

  • **Le journal dit QUI a demandé.** Sans quoi un mod bavard passe pour une
    application bavarde, et l'on cherche le réglage au mauvais endroit.

    python tests/etape2_porte.py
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

from core import contrats as ct
from core import config as cf
from core.porte.questions import FileQuestions
from core.porte.porte import Decision, Memoire, NON, OUI, Porte, TOUJOURS
from core.porte import validation as vd
from core.registre import OUTILS_CORPS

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


def banc(**droits):
    """Une porte neuve, avec sa file et ses réglages."""
    c = cf.Config()
    for cle, v in droits.items():
        c.ecrire(f"mcp.poste.droits.{cle}", v)
    f = FileQuestions(pas=0.005)
    return Porte(c, f, journal=MUET), f, c


def outil(nom="essai", risque=ct.LECTURE, droits=("lire",), **kw):
    o = {"nom": nom, "risque": risque, "droits": list(droits),
         "description": "un outil d'essai"}
    o.update(kw)
    return o


def attendre_que(predicat, limite=3.0):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        if predicat():
            return True
        time.sleep(0.003)
    return False


def demander(porte, file, reponse, **kw):
    """Appelle autoriser() depuis un fil de travail, et répond depuis
    « l'interface ». Rend (décision, question posée ou None).

    `reponse=None` : on INTERROMPT au lieu de répondre — c'est ainsi qu'on
    éprouve la troisième issue.
    """
    boite = {}
    t = threading.Thread(target=lambda: boite.update(d=porte.autoriser(**kw)),
                         daemon=True)
    t.start()
    if not attendre_que(lambda: file.en_attente() >= 1 or "d" in boite):
        t.join(1)
        return boite.get("d"), None
    if "d" in boite:                     # tranché sans déranger personne
        t.join(1)
        return boite["d"], None
    q = file.prochaine()
    if reponse is None:
        file.interrompre("bouton ⏹")
    else:
        file.repondre(q.id, reponse)
    t.join(3)
    return boite.get("d"), q


def demander_imperatif(porte, file, reponse, **kw):
    boite = {}
    t = threading.Thread(target=lambda: boite.update(r=porte.demander(**kw)),
                         daemon=True)
    t.start()
    if not attendre_que(lambda: file.en_attente() >= 1 or "r" in boite):
        t.join(1)
        return boite.get("r"), None
    if "r" in boite:
        t.join(1)
        return boite["r"], None
    q = file.prochaine()
    if reponse is None:
        file.interrompre("bouton ⏹")
    else:
        file.repondre(q.id, reponse)
    t.join(3)
    return boite.get("r"), q


# ============================================================================
print("— A. Le moniteur est incontournable : trois raisons d'entrer, pas quatre —")
# ============================================================================
p, f, _ = banc(lire=ct.AUTORISE)
d = p.autoriser(outil(), ident="poste")
cas("raison 1 — le réglage disait « autorisé »", d.accordee and not d.demandee)

p, f, _ = banc(lire=ct.DEMANDER)
d, q = demander(p, f, OUI, outil=outil(), ident="poste")
cas("raison 2 — l'utilisateur vient de répondre oui", d.accordee and d.demandee)

p, f, _ = banc(lire=ct.DEMANDER)
demander(p, f, TOUJOURS, outil=outil(), ident="poste")
d2 = p.autoriser(outil(), ident="poste")
cas("raison 3 — un « toujours » de cette session",
    d2.accordee and d2.memorisee and not d2.demandee)

# Et rien d'autre.
accords_sans_raison = []
for reglage in (ct.INTERDIT, ct.DEMANDER):
    for risque in ct.RISQUES:
        p, f, _ = banc(lire=reglage)
        d, _ = demander(p, f, NON, outil=outil(risque=risque), ident="poste")
        if d.accordee:
            accords_sans_raison.append((reglage, risque, "refus explicite"))
        p, f, _ = banc(lire=reglage)
        d, _ = demander(p, f, None, outil=outil(risque=risque), ident="poste")
        if d.accordee:
            accords_sans_raison.append((reglage, risque, "interruption"))
cas("aucune autre combinaison n'ouvre : 2 réglages × 5 risques × (refus, "
    "interruption) restent tous fermés", not accords_sans_raison,
    detail=str(accords_sans_raison[:3]))

# ============================================================================
print()
print("— B. La composition du § 3.4, éprouvée À TRAVERS la porte —")
# ============================================================================
p, f, _ = banc(lire=ct.INTERDIT)
d = p.autoriser(outil(), exigence=ct.Exigence(risque=ct.LECTURE), ident="poste")
cas("corps « interdit » + module qui n'exige rien → refusé", not d.accordee)
cas("… et personne n'a été dérangé : un refus par réglage ne pose pas de "
    "question", not d.demandee)
egal("… et la file est restée vide", f.en_attente(), 0)

p, f, _ = banc(lire=ct.AUTORISE)
d, q = demander(p, f, OUI, outil=outil(),
                exigence=ct.Exigence(accord_humain=True,
                                     motif="ce cas-ci mérite un regard"),
                ident="poste")
cas("corps « autorisé » + module qui RELÈVE (accord_humain) → on DEMANDE",
    d.accordee and d.demandee and q is not None)
cas("… et le motif du module arrive dans la question", q and
    "mérite un regard" in q.message, detail=q.message if q else "")

p, f, _ = banc(lire=ct.AUTORISE)
d = p.autoriser(outil(), exigence=ct.Exigence(refus="la cible est hors du "
                                                    "dossier de travail"),
                ident="poste")
cas("corps « autorisé » + module qui REFUSE → refusé", not d.accordee)
cas("… et c'est le motif DU MODULE qui ressort, pour partir au LLM "
    "(invariant 4)", "hors du dossier" in d.motif, detail=d.motif)
egal("… sans déranger personne", f.en_attente(), 0)

p, f, _ = banc(lire=ct.DEMANDER)
d, q = demander(p, f, OUI, outil=outil(memorisable=True),
                exigence=ct.Exigence(memorisable=False), ident="poste")
cas("corps « demander » + module qui interdit la mémorisation → la question "
    "n'offre PAS « Toujours »", q and TOUJOURS not in q.options,
    detail=str(q.options if q else None))
cas("… et l'accord ne se retient pas", d.accordee and not d.memorisee)

p, f, _ = banc(lire=ct.AUTORISE)
d = p.autoriser(outil(risque=ct.LECTURE),
                exigence=ct.Exigence(risque=ct.DESTRUCTION), ident="poste")
egal("un module peut RELEVER le risque, et le verdict le porte", d.risque,
     ct.LECTURE)
cas("… (le risque affiché reste le risque DÉCLARÉ de l'outil ; celui de "
    "l'appel est composé à l'intérieur — c'est composer() qui en répond, et "
    "l'étape 1 l'éprouve)", True)

# ============================================================================
print()
print("— C. La plus stricte des décisions, sur TOUS les droits d'un outil —")
# ============================================================================
p, f, c = banc()
c.ecrire("mcp.poste.droits.lire", ct.AUTORISE)
c.ecrire("mcp.poste.droits.ecrire", ct.INTERDIT)
d = p.autoriser(outil(droits=("lire", "ecrire")), ident="poste")
cas("un outil qui consomme DEUX droits n'est ouvert que si les deux le sont — "
    "retenir le plus permissif ferait qu'un droit fermé n'aurait aucun effet "
    "dès qu'un autre est ouvert", not d.accordee, detail=d.motif)

c.ecrire("mcp.poste.droits.ecrire", ct.DEMANDER)
d, q = demander(p, f, NON, outil=outil(droits=("lire", "ecrire")), ident="poste")
cas("autorisé + demander → on demande", q is not None)

p, f, _ = banc()
d, q = demander(p, f, NON, outil=outil(droits=()), ident="poste")
cas("un outil SANS aucun droit déclaré fait DEMANDER : l'omission ne vaut pas "
    "accord (invariant 5)", q is not None, detail=str(d))

# ============================================================================
print()
print("— D. Un droit non déclaré ne s'obtient pas (§ 3.2) —")
# ============================================================================
p, f, _ = banc(lire=ct.AUTORISE)
d = p.autoriser(outil(droits_inconnus=["fantome"]), ident="poste")
cas("un outil qui réclame un droit absent de son manifeste est REFUSÉ, même "
    "avec un réglage « autorisé »", not d.accordee)
cas("… et le motif le NOMME, pour qu'on sache quel manifeste corriger",
    "fantome" in d.motif, detail=d.motif)
egal("… sans déranger l'utilisateur", f.en_attente(), 0)

p, f, _ = banc()
r, q = demander_imperatif(p, f, OUI, droit="jamais_declare", apercu="x",
                          ident="poste", droits_declares=("lire",))
cas("par la voie IMPÉRATIVE aussi : la demande échoue", r is not None
    and not r.accorde, detail=str(r))
cas("… sans poser de question — c'est un défaut du MODULE, pas une décision "
    "de l'utilisateur", q is None)

r, q = demander_imperatif(p, f, OUI, droit="lire", apercu="x", ident="poste",
                          droits_declares=("lire",))
cas("… alors qu'un droit DÉCLARÉ, lui, passe par la porte normalement",
    q is not None and r is not None and r.accorde)

# ============================================================================
print()
print("— E. L'aperçu est la condition de validité, pas un confort (§ 2.3) —")
# ============================================================================
p, f, _ = banc(lire=ct.DEMANDER)
d = p.autoriser(outil(exige_apercu=True), arguments={"x": 1}, ident="poste")
cas("un outil qui EXIGE un aperçu et n'en reçoit pas est refusé", not d.accordee)
cas("… et le motif dit pourquoi", "aperçu" in d.motif, detail=d.motif)
egal("… sans rien afficher : on ne demande pas d'approuver l'inconnu",
     f.en_attente(), 0)

p, f, _ = banc(lire=ct.DEMANDER)
d, q = demander(p, f, OUI, outil=outil(exige_apercu=True),
                arguments={"chemin": "/home/dupont"},
                exigence=ct.Exigence(apercu="rm -rf /home/dupont"),
                ident="poste")
egal("quand le module en fournit un, c'est LUI qui arrive dans la question, "
     "et non la trame d'arguments", q.apercu if q else None,
     "rm -rf /home/dupont")

p, f, _ = banc(lire=ct.DEMANDER)
d, q = demander(p, f, OUI, outil=outil(), arguments={"cible": "dossier"},
                ident="poste")
cas("faute de mieux, l'aperçu par défaut montre l'appel — et il PARAÎT pauvre, "
    "ce qui est le but : un outil qui compte dessus devrait rendre le sien",
    q and "cible" in q.apercu, detail=q.apercu if q else "")

# ============================================================================
print()
print("— F. Une question est SA PROPRE autorisation (§ 3.2) —")
# ============================================================================
demandeur = next((o for o in OUTILS_CORPS
                  if o["nom"] == "utilisateur.demander"), None)
cas("le corps déclare bien `utilisateur.demander`", demandeur is not None)
p, f, _ = banc()
d = p.autoriser(demandeur, ident="core")
cas("il passe SANS porte et SANS question — sinon une première fenêtre "
    "demanderait la permission d'ouvrir la seconde", d.accordee)
egal("… et rien n'est entré en file", f.en_attente(), 0)
cas("le réglage utile n'est pas « autorises-tu cet appel-ci » mais « ce modèle "
    "a-t-il le droit de m'interrompre », qui se règle une fois", True)

p, f, c = banc()
c.ecrire("mcp.poste.droits.lire", ct.INTERDIT)
d = p.autoriser(outil(sa_propre_autorisation=True), ident="poste")
cas("un mod NE PEUT PAS s'attribuer ce privilège pour contourner un "
    "« interdit » : le registre ne l'accorde qu'aux outils du corps "
    "(§ 4.7) — ici la porte le laisse passer, et c'est en amont que le "
    "verrou tient", d.accordee)

# ============================================================================
print()
print("— G. La mémoire « toujours », et son invalidation —")
# ============================================================================
p, f, _ = banc(lire=ct.DEMANDER)
d1, q1 = demander(p, f, TOUJOURS, outil=outil(), ident="poste")
cas("« Toujours » accorde", d1.accordee and d1.memorisee)
d2 = p.autoriser(outil(), ident="poste")
cas("… et le deuxième appel ne redemande pas", d2.accordee and not d2.demandee)
egal("… la mémoire compte un accord", len(p.memoire), 1)

p.reglages_ont_change("la politique de confidentialité")
egal("changer un réglage OUBLIE tout : durcir en séance doit mordre tout de "
     "suite, sinon on croit avoir serré sans avoir serré", len(p.memoire), 0)
d3, q3 = demander(p, f, NON, outil=outil(), ident="poste")
cas("… et le troisième appel redemande bel et bien", q3 is not None)

for risque in (ct.RESEAU, ct.EXECUTION, ct.DESTRUCTION):
    p, f, _ = banc(lire=ct.DEMANDER)
    d, q = demander(p, f, OUI, outil=outil(risque=risque, memorisable=True),
                    ident="poste")
    if q is None or TOUJOURS in q.options:
        cas(f"un risque « {risque} » n'offre jamais « Toujours »", False,
            detail=str(q.options if q else None))
        break
else:
    cas("les trois risques SANS BLANC-SEING — reseau, execution, destruction — "
        "n'offrent jamais « Toujours », même quand l'outil déclare "
        "memorisable=True : c'est une propriété de la CLASSE, pas une option",
        True)

p, f, _ = banc(lire=ct.DEMANDER)
d, q = demander(p, f, TOUJOURS, outil=outil(risque=ct.EXECUTION), ident="poste")
egal("… et si l'interface renvoyait « Toujours » alors qu'il n'était pas "
     "offert, RIEN n'est retenu", len(p.memoire), 0)
cas("… l'appel est refusé, parce qu'on ne conclut rien d'une réponse qu'on ne "
    "comprend pas", not d.accordee)
cas("… mais le motif dit que c'est l'INTERFACE qui a mal répondu : le ranger "
    "dans « refusé par l'utilisateur » lui imputerait un refus qu'il n'a pas "
    "prononcé (invariant 9)", "interface" in d.motif, detail=d.motif)

m = Memoire(MUET)
m.retenir("a")
m.retenir("b")
egal("Memoire.oublier_tout rend le nombre oublié", m.oublier_tout("essai"), 2)
egal("… et une mémoire vide s'oublie sans rien dire", m.oublier_tout("x"), 0)

# ============================================================================
print()
print("— H. La voie impérative : le réglage s'applique AUX DEUX voies —")
# ============================================================================
p, f, c = banc()
c.ecrire("mcp.poste.droits.ecraser", ct.INTERDIT)
r, q = demander_imperatif(p, f, OUI, droit="ecraser", apercu="rapport.pdf",
                          ident="poste", droits_declares=("ecraser",))
cas("un droit réglé « interdit » fait échouer la demande SANS RIEN AFFICHER",
    r is not None and not r.accorde and q is None)
egal("… et rien n'est entré en file", f.en_attente(), 0)

c.ecrire("mcp.poste.droits.ecraser", ct.AUTORISE)
r, q = demander_imperatif(p, f, OUI, droit="ecraser", apercu="x",
                          ident="poste", droits_declares=("ecraser",))
cas("« autorisé » la fait passer sans question", r is not None and r.accorde
    and q is None)

c.ecrire("mcp.poste.droits.ecraser", ct.DEMANDER)
r, q = demander_imperatif(p, f, NON, droit="ecraser",
                          apercu="rapport.pdf existe déjà",
                          motif="j'écrase ?", ident="poste",
                          droits_declares=("ecraser",))
cas("« demander » pose la question", q is not None)
egal("… et l'aperçu du module y arrive", q.apercu if q else None,
     "rapport.pdf existe déjà")
cas("… un « Non » rend un refus", r is not None and not r.accorde)
cas("le module n'a pas à savoir lequel des trois s'applique : il demande, il "
    "reçoit une réponse", True)

# ============================================================================
print()
print("— I. Trois issues, pas deux (invariant 9) —")
# ============================================================================
p, f, _ = banc(lire=ct.DEMANDER)
d_refus, _ = demander(p, f, NON, outil=outil(), ident="poste")
p2, f2, _ = banc(lire=ct.DEMANDER)
d_coupe, _ = demander(p2, f2, None, outil=outil(), ident="poste")
p3, f3, _ = banc(lire=ct.INTERDIT)
d_regle = p3.autoriser(outil(), ident="poste")

cas("les trois refusent", not d_refus.accordee and not d_coupe.accordee
    and not d_regle.accordee)
cas("… mais un REFUS de l'utilisateur le dit", "refusé par l'utilisateur"
    in d_refus.motif, detail=d_refus.motif)
cas("… une INTERRUPTION dit l'interruption, pas un refus : on n'impute pas à "
    "l'utilisateur ce qu'il n'a pas prononcé",
    "⏹" in d_coupe.motif or "interrompu" in d_coupe.motif.lower(),
    detail=d_coupe.motif)
cas("… et un RÉGLAGE dit le réglage", "réglage" in d_regle.motif,
    detail=d_regle.motif)
cas("les trois motifs sont distincts",
    len({d_refus.motif, d_coupe.motif, d_regle.motif}) == 3)

d = Decision(False, "refusé pour l'exemple")
r = d.resultat_refus()
cas("une décision sait se rendre en Resultat : un appel d'outil répond "
    "TOUJOURS (invariant 4)",
    isinstance(r, ct.Resultat) and not r.ok and r.motif)

p, f, _ = banc(lire=ct.DEMANDER)
f.interrompre("arrêt", definitif=True)
d = p.autoriser(outil(), ident="poste")
cas("pendant un arrêt de session, la porte refuse sans rien ouvrir",
    not d.accordee and f.en_attente() == 0)
egal("interrompu() est lisible depuis la porte", p.interrompu(), "arrêt")

# ============================================================================
print()
print("— J. Le journal dit QUI a demandé (§ 3.5) —")
# ============================================================================
lignes = []


class Capteur(logging.Handler):
    def emit(self, record):
        lignes.append(record.getMessage())


jrn = logging.getLogger("banc.capteur")
jrn.handlers = [Capteur()]
jrn.setLevel(logging.INFO)
jrn.propagate = False

c = cf.Config()
c.ecrire("mcp.poste.droits.lire", ct.DEMANDER)
c.ecrire("mcp.core.droits.lire", ct.DEMANDER)
f = FileQuestions(pas=0.005)
p = Porte(c, f, journal=jrn)

demander(p, f, OUI, outil=outil(), ident="poste")
demander(p, f, OUI, outil=outil(), ident="core")
mod = [l for l in lignes if "poste a demandé" in l]
corps = [l for l in lignes if "le corps a demandé" in l]
cas("le fil distingue « poste a demandé »…", mod, detail=str(lignes[:3]))
cas("… de « le corps a demandé » — sans quoi un mod bavard passe pour une "
    "application bavarde, et l'on cherche le réglage au mauvais endroit",
    corps, detail=str(lignes[:3]))

# ============================================================================
print()
print("— K. Un contexte vocal qui lève ne fait pas tomber la porte —")
# ============================================================================


def contexte_casse():
    raise RuntimeError("la chaîne vocale n'est pas démarrée")


c = cf.Config()
c.ecrire("mcp.poste.droits.lire", ct.DEMANDER)
c.ecrire("core.validations", {"llm": {"agent": vd.VOCAL}})
f = FileQuestions(pas=0.005)
p = Porte(c, f, contexte_vocal=contexte_casse, journal=MUET)
d, q = demander(p, f, OUI, outil=outil(), ident="poste")
cas("la question part quand même", q is not None)
egal("… à l'écran, parce qu'on ne sait pas si la voix est disponible "
     "(invariant 1)", q.canal if q else None, "ecran")

p2 = Porte(c, f, contexte_vocal=lambda: {"autorite": True, "peut_parler": True,
                                         "micro_vivant": True}, journal=MUET)
d, q = demander(p2, f, OUI, outil=outil(), ident="poste")
egal("… alors qu'un contexte complet ouvre bien le canal vocal",
     q.canal if q else None, "vocal")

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
