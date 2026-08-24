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
"""Acceptation de la REPRISE d'un « toujours autoriser » — étape 11. § 3.5.

Le blanc-seing existait ; le moyen d'y revenir, non. Or c'est PENDANT la
session qu'on change d'avis : on accorde un « toujours » pour enchaîner vingt
manipulations sans être interrompu, puis la séquence est finie et l'on veut la
question systématique. Il fallait redémarrer l'application — c'est-à-dire
perdre la conversation, le contexte et les mods chargés. Personne ne le fait,
donc le blanc-seing restait ouvert jusqu'à la fin de la journée.

Ce banc éprouve quatre choses :

  • **on retire UN accord**, et les autres restent. Tout reprendre parce qu'on
    a changé d'avis sur un outil ferait renoncer à retirer quoi que ce soit ;
  • **le retrait MORD tout de suite** — la question revient au prochain appel,
    sans redémarrage ;
  • **le compte se voit**, et il compte les EMPLOIS : « accordé une fois,
    employé trente-sept fois » est ce qui fait cliquer sur « Retirer » ;
  • **les trois autres règles tiennent toujours** : pas de survie à la
    session, jamais de blanc-seing sur un risque qui l'interdit, et tout
    changement de réglage invalide.

    python tests/etape11_accords.py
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
from core.porte.porte import Accord, Memoire, NON, OUI, Porte, TOUJOURS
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


MUET = logging.getLogger("banc.accords.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


def outil(nom="poste.saisir", risque=ct.ECRITURE, **kw):
    return ct.normaliser_outil(
        {"nom": nom, "description": "un outil", "risque": risque,
         "droits": ["taper_texte"], **kw})


class Repondeur:
    """Un utilisateur qui répond toujours la même chose."""

    def __init__(self, reponse):
        self.reponse, self.questions = reponse, []

    def __call__(self, file):
        q = file.prochaine()
        if q is None:
            return False
        self.questions.append(q)
        # On ne répond QUE ce qui est offert. Cliquer « Toujours » là où il
        # n'existe pas est un défaut d'interface, et le banc ne doit pas en
        # fabriquer un pour éprouver autre chose.
        reponse = self.reponse if self.reponse in q.options else OUI
        file.repondre(q.id, reponse)
        return True


def porte(reponse=TOUJOURS, memoire=None, **reglages):
    c = cf.Config(racine=RACINE)
    for cle, v in reglages.items():
        c.ecrire(cle, v)
    c.ecrire("mcp.poste.droits.taper_texte", ct.DEMANDER)
    f = FileQuestions()
    m = memoire if memoire is not None else Memoire(MUET)
    p = Porte(c, f, memoire=m, journal=MUET)
    rep = Repondeur(reponse)

    import threading

    def repondre_en_boucle():
        import time
        fin = time.monotonic() + 3.0
        while time.monotonic() < fin:
            if rep(f):
                return
            time.sleep(0.01)

    def autoriser(o=None, **kw):
        o = o or outil()
        t = threading.Thread(target=repondre_en_boucle, daemon=True)
        t.start()
        d = p.autoriser(o, espace="mcp", ident="poste", **kw)
        t.join(timeout=3.0)
        return d

    return p, autoriser, rep, c


# ============================================================================
print("— A. La mémoire sait dire CE QU'ELLE tient —")
# ============================================================================
avis = []
m = Memoire(MUET, sur_changement=lambda e, a: avis.append((e, a)),
            horloge=lambda: len(avis) * 1.0)
egal("vide au départ", len(m), 0)
egal("… et rien à montrer", m.accords(), [])

m.retenir("mcp.poste.poste.saisir", par="poste", outil="poste.saisir")
m.retenir("mcp.poste.poste.touches", par="poste", outil="poste.touches")
egal("deux blancs-seings", len(m), 2)
egal("… et l'on peut les nommer",
     [a.libelle for a in m.accords()], ["poste.saisir", "poste.touches"])
egal("l'avis dit CE QUI a changé, pas seulement « quelque chose »",
     [e for e, _a in avis], ["retenu", "retenu"])

egal("aucun emploi encore", m.accords()[0].usages, 0)
m.connait("mcp.poste.poste.saisir")
m.connait("mcp.poste.poste.saisir")
egal("chaque emploi est compté — c'est ce chiffre qui rend le blanc-seing "
     "lisible quand on ouvre la liste", m.accords()[0].usages, 2)
egal("… et l'emploi ne se dit pas comme une pose : l'écran n'a pas à bavarder "
     "à chaque appel", [e for e, _a in avis][-1], "usage")

cas("`accords()` rend une COPIE", m.accords() is not m.accords())
egal("… triée du plus ancien au plus récent",
     [a.libelle for a in m.accords()], ["poste.saisir", "poste.touches"])


# ============================================================================
print("\n— B. On retire UN accord, les autres restent —")
# ============================================================================
a = m.oublier("mcp.poste.poste.saisir")
cas("le retrait rend l'accord retiré", isinstance(a, Accord))
egal("… il n'en reste qu'un", len(m), 1)
egal("… et c'est l'AUTRE : tout reprendre parce qu'on a changé d'avis sur un "
     "outil ferait renoncer à retirer quoi que ce soit",
     [x.libelle for x in m.accords()], ["poste.touches"])
egal("… l'avis le dit", avis[-1][0], "retire")
egal("retirer ce qui n'existe pas ne casse rien", m.oublier("inconnu"), None)
egal("… et n'invente pas d'avis", avis[-1][0], "retire")

egal("tout retirer dit combien", m.oublier_tout("banc"), 1)
egal("… il ne reste rien", len(m), 0)
egal("tout retirer sur une mémoire vide ne dit rien", m.oublier_tout("banc"), 0)


# ============================================================================
print("\n— C. Le retrait MORD tout de suite —")
# ============================================================================
m = Memoire(MUET)
p, autoriser, rep, c = porte(TOUJOURS, memoire=m)

d = autoriser()
cas("premier appel : on demande", d.demandee)
cas("… accordé", d.accordee)
egal("… et retenu", len(m), 1)

d = autoriser()
cas("deuxième appel : plus de question", not d.demandee)
cas("… accordé par le « toujours »", d.accordee and d.memorisee)
egal("… l'emploi est compté", m.accords()[0].usages, 1)

cle = m.accords()[0].cle
m.oublier(cle)
d = autoriser()
cas("après retrait : LA QUESTION REVIENT, sans redémarrage — c'est tout "
    "l'objet de cet écran", d.demandee)
egal("… et elle a bien été posée deux fois en tout, pas trois : le deuxième "
     "appel, lui, n'a dérangé personne", len(rep.questions), 2)


# ============================================================================
print("\n— D. Les trois règles d'avant tiennent toujours —")
# ============================================================================
m = Memoire(MUET)
p, autoriser, rep, c = porte(TOUJOURS, memoire=m)

# 1. jamais de blanc-seing sur un risque qui l'interdit.
rep.questions.clear()
d = autoriser(outil("systeme.commande", risque=ct.EXECUTION,
                    droits=["taper_texte"]))
cas("un outil d'exécution est accordé une fois", d.accordee)
egal("… mais RIEN n'est retenu : la classe de risque l'emporte sur le clic",
     len(m), 0)
cas("… et « Toujours » ne lui a même pas été offert",
    TOUJOURS not in rep.questions[-1].options)
_p, _a, rep_ecr, _c = porte(NON)
_a()
cas("… alors qu'il EST offert pour une écriture ordinaire",
    TOUJOURS in rep_ecr.questions[-1].options)

# Le piège qui a coûté le plus longtemps ici : une mémoire VIDE est falsy.
temoin = Memoire(MUET)
p_t = Porte(cf.Config(racine=RACINE), FileQuestions(), memoire=temoin,
            journal=MUET)
cas("une mémoire VIDE passée à la porte est bien CELLE qu'elle emploie — "
    "`memoire or Memoire()` la remplaçait en silence, parce que `__len__` "
    "vaut zéro au démarrage, c'est-à-dire toujours au premier accord",
    p_t.memoire is temoin)

# 2. changer un réglage invalide.
m2 = Memoire(MUET)
p2, autoriser2, rep2, c2 = porte(TOUJOURS, memoire=m2)
autoriser2()
egal("un accord est en place", len(m2), 1)
p2.reglages_ont_change("un réglage")
egal("changer un réglage l'invalide — durcir sa politique doit mordre tout de "
     "suite", len(m2), 0)

# 3. la question dit qu'on pourra revenir dessus.
rep3 = porte(NON)
_p3, autoriser3, rep3, _c3 = rep3
autoriser3()
# CE QUE LA QUESTION PROMET A CHANGÉ, et il faut le dire. Elle annonçait
# « ne vaut que pour cette session » : c'était vrai d'un blanc-seing rangé à
# part, ça ne l'est plus d'un réglage que « Enregistrer » peut écrire sur le
# disque. Promettre MOINS que ce qu'on fait est la seule faute qu'un
# utilisateur ne peut pas rattraper — d'où trois critères au lieu de deux.
_msg = rep3.questions[-1].message
cas("la question ANNONCE que « Toujours » se retire — écrit dans une aide ou "
    "un onglet, personne ne le lirait",
    "retirer" in _msg or "remettre" in _msg, detail=_msg)
cas("… elle dit qu'il BASCULE le réglage, ce qu'il fait vraiment depuis qu'il "
    "ne se contente plus d'un blanc-seing invisible",
    "autoriser" in _msg and "réglage" in _msg, detail=_msg)
cas("… et elle dit à quelle condition cela part sur le DISQUE : c'est la "
    "seule chose que l'utilisateur ne pourrait pas défaire tout seul",
    "Enregistrer" in _msg, detail=_msg)

_p4, autoriser4, rep4, _c4 = porte(NON)
autoriser4(outil("systeme.commande", risque=ct.EXECUTION,
                 droits=["taper_texte"]))
cas("… mais on ne le promet PAS quand « Toujours » n'est pas offert : "
    "annoncer un choix qui n'existe pas le ferait chercher",
    "retirer à tout moment" not in rep4.questions[-1].message)


# ============================================================================
print("\n— E. Ce que l'écran en montre —")
# ============================================================================
from core.ui import accords as ac

m = Memoire(MUET)
egal("aucun accord : l'indicateur se tait — « 0 » occupe la place sans rien "
     "apprendre", ac.compte(m), "")
m.retenir("a", outil="poste.saisir")
cas("un accord : il s'affiche", "1" in ac.compte(m) and "🔓" in ac.compte(m))
m.retenir("b", outil="poste.touches")
cas("… et il compte", "2" in ac.compte(m))

fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre branche la mémoire sur son indicateur",
    "Memoire(sur_changement=self._maj_accords" in fen)
cas("… et sur la CONFIGURATION : sans elle, un « Toujours » ne peut pas "
    "basculer le réglage, et l'onglet continue d'annoncer « demander » "
    "pendant que la porte accorde sans demander",
    "cfg=self.config_" in fen)
cas("… l'indicateur est cliquable", "_ouvrir_accords" in fen)
cas("… et le repeint passe par `after(0, …)` : la mémoire prévient depuis "
    "n'importe quel fil, et toucher un widget hors du fil d'interface marche "
    "mille fois puis casse une fois",
    "self.after(0, self._peindre_accords)" in fen)
cas("un raccourci l'ouvre sans lâcher le clavier — c'est souvent en pleine "
    "séquence qu'on décide qu'elle est finie",
    "<Control-Shift-T>" in fen)
cas("la pose d'un blanc-seing est DITE là où l'on vient de cliquer",
    'evenement == "retenu"' in fen)

src = (RACINE / "core" / "ui" / "accords.py").read_text(encoding="utf-8")
cas("l'écran offre le retrait fin ET le retrait global",
    "_retirer" in src and "_tout_retirer" in src)
cas("… il montre le nombre d'emplois, qui est le vrai argument",
    "usages" in src)
cas("… et il se ferme quand il n'y a plus rien à montrer : rester ouvert sur "
    "une liste vide ferait chercher ce qu'on vient de retirer",
    "if not len(self.memoire)" in src)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Un « toujours » se retire un par un, mord tout de suite, et se voit.")
