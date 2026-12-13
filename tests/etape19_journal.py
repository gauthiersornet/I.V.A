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
"""Acceptation du JOURNAL DE SESSION — ce qui est parti, et les angles morts.

Ce banc éprouve une tension, pas une fonction. Pouvoir répondre à « qu'est-ce
qui est parti au modèle ? » vaut, sur un poste hospitalier, bien plus que du
confort — et le même fichier écrirait des noms de patients sur le disque.

Trois exigences, dont deux se contredisent :

  • **il doit dire assez** pour qu'on reconstitue une séance ;
  • **il ne doit pas écrire la donnée** tant qu'on ne l'a pas demandé ;
  • **il doit nommer ce qu'il ne voit pas.** L'idée d'origine — « tout ce que
    le modèle voit est journalisé » — n'est pas tenable ici : le SDK de Claude
    ajoute au contexte sans passer par le corps, Copilot lit une page entière,
    le cerveau local resoumet toute l'histoire à chaque trame. Un journal qui
    tairait ça laisserait croire à un examen complet.

    python tests/etape19_journal.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import contrats as ct
from core import journal_session as js

# ON LIT LES VRAIS MANIFESTES, pas une copie du banc. Ces phrases ont vécu
# dans le corps, indexées par identifiant de connecteur ; un mod neuf n'y
# figurait pas et sortait donc SANS angle mort, ce que le journal aurait
# présenté comme une couverture entière. Éprouver le banc sur une table écrite
# ici referait exactement l'erreur qu'on vient de retirer : il faut que ce soit
# la déclaration RÉELLE du mod qui remonte, sinon le chaînage n'est pas testé.
_MODS = Path(__file__).resolve().parent.parent / "AIConnector"
ANGLES = {d.name: json.loads((d / "manifeste.json").read_text(encoding="utf-8"))
          .get("angles_morts", [])
          for d in sorted(_MODS.iterdir()) if (d / "manifeste.json").exists()}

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


class _Horloge:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f"t{self.n:03d}"


def _monter(contenu=False):
    d = Path(tempfile.mkdtemp(prefix="banc-journal-"))
    j = js.JournalSession(d / "journal", contenu=contenu, horloge=_Horloge())
    j.ouvrir(cerveau="copilot", angles=ANGLES)
    return j


def _lignes(j):
    return [json.loads(l) for l in
            j.chemin.read_text(encoding="utf-8").splitlines() if l.strip()]


PATIENT = "Monsieur DUPONT, IPP 0123456"
PIECE = ct.Piece(genre=ct.TEXTE, nom="DUPONT_bilan.pdf", texte=PATIENT,
                 origine="depot")


# ============================================================================
print("— A. LE NOM D'UN FICHIER EST DU CONTENU —")
# ============================================================================
# C'est le point qu'on rate. « DUPONT_bilan.pdf » nomme un patient aussi
# sûrement que son dossier — et un nom de fichier ressemble tellement à une
# métadonnée qu'on l'écrit sans y penser.
_meta = js.resume_piece(PIECE)
cas("le NOM n'est pas écrit en mode métadonnées", "nom" not in _meta,
    detail=str(_meta))
cas("… ni le texte", "texte" not in _meta)
egal("… mais l'EXTENSION l'est : elle dit la nature sans dire laquelle",
     _meta["extension"], ".pdf")
egal("… et la taille", _meta["taille"], len(PATIENT))
egal("… et la provenance, qui ne nomme personne", _meta["origine"], "depot")
cas("aucun fragment du contenu ne traîne dans le résumé",
    "DUPONT" not in json.dumps(_meta, ensure_ascii=False), detail=str(_meta))

_plein = js.resume_piece(PIECE, contenu=True)
egal("sous `contenu`, le nom revient — c'est un choix qu'on prend en le "
     "sachant", _plein["nom"], "DUPONT_bilan.pdf")
egal("… et le texte aussi", _plein["texte"], PATIENT)


# ============================================================================
print()
print("— B. L'EMPREINTE REMPLACE LE CONTENU POUR CE QUI COMPTE —")
# ============================================================================
# Un audit ne demande pas de RELIRE ce qui est parti : il demande de PROUVER
# que ce qu'on présente est bien ce qui est parti. Un condensé le fait sans
# garder la donnée — c'est la seule chose qui vaille d'être écrite.
_e1 = js.resume_piece(PIECE)["empreinte"]
_e2 = js.resume_piece(ct.Piece(genre=ct.TEXTE, nom="autre.txt", texte=PATIENT,
                               origine="presse"))["empreinte"]
cas("deux pièces de même contenu portent la même empreinte — c'est ce qui "
    "permet de prouver après coup", _e1 == _e2 and bool(_e1))
cas("… un contenu différent, une empreinte différente",
    _e1 != js.resume_piece(ct.Piece(genre=ct.TEXTE, nom="x", texte="autre",
                                    origine="presse"))["empreinte"])
cas("… et l'empreinte ne laisse rien deviner du contenu",
    "DUPONT" not in _e1 and len(_e1) <= 32, detail=_e1)
# Une pièce PORTÉE PAR UN CHEMIN n'a pas ses octets sous la main : on n'invente
# pas une empreinte qu'on n'a pas calculée. Un condensé faux serait pire qu'un
# condensé absent — il prouverait le contraire de ce qu'il prétend.
egal("une pièce portée par un chemin n'a pas d'empreinte inventée",
     js.resume_piece(ct.Piece(genre=ct.IMAGE, nom="v.png",
                              chemin="captures/v.png",
                              origine="capture"))["empreinte"], "")


# ============================================================================
print()
print("— C. LES ARGUMENTS D'UN OUTIL SE RÉDUISENT À LEURS CLÉS —")
# ============================================================================
# `courriel.envoyer{a, corps}` dit ce qui a été fait. `{a: "dr.dupont@…"}` le
# dit trop.
_ap = ct.AppelOutil(id="7", nom="courriel.envoyer",
                    arguments={"a": "dr.dupont@ch-exemple.fr",
                               "corps": PATIENT})
_ra = js.resume_appel(_ap)
egal("l'outil est nommé", _ra["outil"], "courriel.envoyer")
egal("… et les clés disent ce qui a été fait", _ra["arguments"], ["a", "corps"])
cas("… sans que les valeurs partent avec",
    "dupont" not in json.dumps(_ra, ensure_ascii=False).lower(),
    detail=str(_ra))

# ET UNE VALEUR QUI SENT LE SECRET NE S'ÉCRIT SOUS AUCUN RÉGLAGE. Les secrets
# ne passent pas par là — mais ce garde-fou existe pour le jour où quelqu'un
# fera passer un mot de passe par un argument en pensant que c'est sans
# conséquence.
_sec = js.resume_appel(
    ct.AppelOutil(id="8", nom="poste.saisir",
                  arguments={"texte": "bonjour", "mot_de_passe": "Tr0ub4dor"}),
    contenu=True)
egal("sous `contenu`, une valeur ordinaire s'écrit",
     _sec["valeurs"]["texte"], "bonjour")
egal("… mais pas celle dont la clé sent le secret",
     _sec["valeurs"]["mot_de_passe"], "(masqué)")
cas("… et le secret n'apparaît nulle part dans la ligne",
    "Tr0ub4dor" not in json.dumps(_sec, ensure_ascii=False))
cas("la règle se lit toute seule, dans les deux sens",
    js.sans_secret("texte") and not js.sans_secret("MOT_DE_PASSE")
    and not js.sans_secret("api_token"))


# ============================================================================
print()
print("— D. APPEND-ONLY, ET IL NE FAIT JAMAIS TOMBER LA SÉANCE —")
# ============================================================================
# Append-only n'est pas une élégance : c'est la propriété qui fait la valeur.
# Un journal qu'on peut réécrire ne prouve rien — et il ne prouve rien
# précisément le jour où l'on aurait besoin qu'il prouve quelque chose.
_j = _monter()
_j.tracer("essai", a=1)
_j.tracer("essai", a=2)
_avant = _j.chemin.read_text(encoding="utf-8")
_j.tracer("essai", a=3)
_apres = _j.chemin.read_text(encoding="utf-8")
cas("ce qui est écrit n'est jamais réécrit : le fichier ne fait que grandir",
    _apres.startswith(_avant) and len(_apres) > len(_avant))
egal("une ligne par fait", len(_lignes(_j)), 4)   # session + trois essais
egal("… et la première dit ce qu'est la session", _lignes(_j)[0]["quoi"],
     "session")

# IL NE LÈVE JAMAIS. Un journal qui fait tomber la séance qu'il observe est une
# panne ajoutée à un outil de diagnostic — et l'on finirait par le décocher,
# ce qui est la seule façon sûre de n'avoir aucune trace.
_muet = js.JournalSession(Path("Z:/inexistant/interdit"), horloge=_Horloge())
egal("un dossier impossible ne fait pas tomber : il rend `None`",
     _muet.ouvrir("copilot"), None)
cas("… et il DIT pourquoi il sera muet — sans quoi l'absence de trace serait "
    "indiscernable d'une séance où rien ne s'est passé", bool(_muet.motif_muet),
    detail=_muet.motif_muet)
egal("… écrire dans un journal muet rend `False`, jamais une exception",
     _muet.tracer("essai"), False)


class _Increvable:
    def __repr__(self):
        raise RuntimeError("même mon repr lève")


cas("une valeur inécrivable ne perd PAS la ligne : on écrit qu'on n'a pas su "
    "écrire, parce qu'un journal qui saute une ligne en silence a l'air "
    "complet sans l'être", _j.tracer("essai", objet=_Increvable()))
cas("… et la ligne le dit",
    any(l["quoi"] == "illisible" for l in _lignes(_j)),
    detail=str(_lignes(_j)[-1]))


# ============================================================================
print()
print("— E. LES FAITS DU CORPS, NOMMÉS —")
# ============================================================================
_j = _monter()
_j.tour(ct.Tour(texte="regarde ça", pieces=[PIECE],
                consigne_systeme="poste hospitalier"), cerveau="copilot")
_j.appel(_ap)
_j.resultat("7", ct.Resultat(ok=False, motif="droit fermé"))
_j.refus("capture", "rejeté par l'utilisateur")
_l = _lignes(_j)
egal("les quatre faits sont là",
     [x["quoi"] for x in _l[1:]], ["tour", "appel", "resultat", "refus"])
_t = _l[1]
egal("le tour dit COMBIEN de signes, pas lesquels", _t["signes"], 10)
egal("… et rien du texte", _t["texte"], "")
cas("… la consigne système est un OUI/NON : sa présence est un fait, son "
    "contenu n'en est pas un ici", _t["consigne"] is True)
egal("… la pièce est résumée, pas recopiée", _t["pieces"][0]["extension"],
     ".pdf")
cas("aucun nom de patient dans tout le fichier",
    "DUPONT" not in _j.chemin.read_text(encoding="utf-8"))

# UN REFUS EST LE FAIT LE PLUS UTILE. « Pourquoi cela n'est-il pas parti » est
# la question qu'on pose après coup, bien plus souvent que l'inverse.
egal("un refus porte son motif", _l[4]["motif"], "rejeté par l'utilisateur")
egal("… et un résultat refusé aussi", _l[3]["motif"], "droit fermé")
cas("… un résultat dit s'il a réussi", _l[3]["ok"] is False)


# ============================================================================
print()
print("— F. IL NOMME CE QU'IL NE VOIT PAS —")
# ============================================================================
# L'idée d'origine — « tout ce que le modèle voit est journalisé » — N'EST PAS
# tenable ici, et le taire serait la pire des issues : un journal qui promet
# plus qu'il ne voit est pire que pas de journal.
cas("les connecteurs déclarent leurs angles morts DANS leur manifeste",
    all(ANGLES.get(c) for c in ("claude", "copilot", "local")),
    detail=str({c: len(v) for c, v in ANGLES.items()}))

_c = js.couverture("claude", ANGLES)
cas("il dit ce qu'il VOIT", any("tour" in v for v in _c["voit"]))
cas("… et ce qu'il ne voit pas", bool(_c["ne_voit_pas"]))
cas("pour Claude, il nomme les outils internes du SDK — le corps n'en voit pas "
    "un octet, et aucun journal du corps ne le pourra",
    any("SDK" in p for p in _c["ne_voit_pas"]),
    detail=str(_c["ne_voit_pas"]))
cas("pour Copilot, il nomme la PAGE : on sait ce qu'on écrit, pas ce que le "
    "modèle lit",
    any("PAGE" in p for p in js.couverture("copilot", ANGLES)["ne_voit_pas"]))
cas("pour le local, il nomme les soumissions multiples d'un seul tour",
    any("soumissions" in p
        for p in js.couverture("local", ANGLES)["ne_voit_pas"]))
cas("sans cerveau nommé, il les donne TOUS — c'est ce qu'on veut à l'écran "
    "quand personne n'est branché",
    all(f"[{c}]" in json.dumps(js.couverture("", ANGLES)["ne_voit_pas"],
                               ensure_ascii=False)
        for c in ANGLES))

# LE CAS QUI MANQUAIT — celui du connecteur qu'on n'a pas encore écrit.
_neuf = js.couverture("cerveau_neuf", ANGLES)["ne_voit_pas"]
cas("un connecteur qui ne déclare RIEN se voit imprimer qu'il n'a rien "
    "déclaré : le silence d'un mod ne doit pas se lire comme une couverture "
    "entière, c'est la faute que l'ancienne table rendait invisible",
    any("cerveau_neuf" in p and "ne déclare aucun" in p for p in _neuf),
    detail=str(_neuf))
cas("… et le corps ne nomme AUCUN connecteur pour y parvenir",
    not any(c in js.couverture("cerveau_neuf")["ne_voit_pas"][0].lower()
            for c in ("claude", "copilot", "local")))

# ET C'EST ÉCRIT DANS LE FICHIER, pas seulement dans un commentaire : qui le
# relira dans six mois n'aura pas à retrouver ce module.
_j = _monter()
egal("la couverture est écrite EN TÊTE de session, dans le fichier lui-même",
     _lignes(_j)[0]["quoi"], "session")
cas("… avec les angles morts du cerveau branché",
    any("SDK" in p or "PAGE" in p
        for p in _lignes(_j)[0]["couverture"]["ne_voit_pas"]),
    detail=str(_lignes(_j)[0].get("couverture")))
cas("… et le mode d'écriture, pour qu'on sache en relisant si le contenu y "
    "était", _lignes(_j)[0]["contenu"] is False)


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
