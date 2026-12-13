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
"""Acceptation de L'ARBITRAGE À LA VOIX — étape 26.

Demandé en séance : « j'avais dans l'outil prévu de configurer les demandes
d'arbitrage via l'oral ; il faudrait que dans ce cas ce soit l'orchestrateur
qui pose la question très très synthétique — genre "demande d'écran : OUI,
CONFIDENTIALISER ou NON ?" — et que l'utilisateur réponde via un prompt vocal
assez souple : si je détecte NON même avec des espaces ou autre, faut que ça
capte, sachant qu'on a du Whisper qui peut broder. »

Ce qui manquait, mesuré : la grille du § 9 choisissait bien le canal « vocal »,
la pompe savait aiguiller vers un présentateur vocal, et la fenêtre n'en
donnait aucun — et rendait les trois conditions fausses en dur. Trois pièces
justes qui ne se parlaient pas.

Le banc éprouve, sans Tk ni audio :

  A. la normalisation de ce que Whisper rend ;
  B. la traduction en options OFFERTES — jamais devinées ;
  C. la question courte, par genre ;
  D. l'arbitre : montrer, dire, entendre, redemander, s'effacer ;
  E. la bouche du tour : redire, et refuser une fois fermée ;
  F. le câblage dans la fenêtre et l'orchestrateur, lu dans le code.

    python tests/etape26_arbitrage_vocal.py
"""

import ast
import logging
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core.orchestrateur import Bouche
from core.porte import porte as pt
from core.porte.questions import (ARBITRAGE, AUTORISATION, EMBARQUEMENT,
                                  FileQuestions, Question, VOCAL)
from core.sas import CONFIDENTIALISER_BRANCHE, EMBARQUER, REJETER
from core.ui.pompe import Pompe
from core.voix import arbitrage as av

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


MUET = logging.getLogger("banc.arbitrage.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent
FENETRE = RACINE / "core" / "ui" / "fenetre.py"
ORCHESTRATEUR = RACINE / "core" / "orchestrateur.py"


def _corps(chemin, nom, classe=None) -> str:
    """Le CODE d'une fonction, docstring exclue — on juge le code, pas la
    prose qui l'explique."""
    src = Path(chemin).read_text(encoding="utf-8")
    arbre = ast.parse(src)
    portee = arbre
    if classe:
        portee = next((n for n in ast.walk(arbre)
                       if isinstance(n, ast.ClassDef) and n.name == classe),
                      None)
        if portee is None:
            return ""
    for n in ast.walk(portee):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.name == nom:
            corps = n.body
            if corps and isinstance(corps[0], ast.Expr) \
                    and isinstance(getattr(corps[0], "value", None),
                                   ast.Constant) \
                    and isinstance(corps[0].value.value, str):
                corps = corps[1:]
            return "\n".join(ast.get_source_segment(src, s) or ""
                             for s in corps)
    return ""


PORTE = [pt.OUI, pt.NON, pt.MASQUE, pt.TOUJOURS, pt.TOUJOURS_MASQUE]
SAS = [EMBARQUER, CONFIDENTIALISER_BRANCHE, REJETER]

# ============================================================================
print("— A. Ce que Whisper rend, ramené à une forme qu'on peut chercher —")
# ============================================================================
egal("« Non. » → non", av.normaliser("Non."), " non ")
egal("« N-O-N ! » (lettres épelées) → non", av.normaliser("N-O-N !"), " non ")
egal("« N O N » (espaces) → non", av.normaliser("N O N"), " non ")
egal("« Nooon » (traîné) → non", av.normaliser("Nooon"), " non ")
egal("« Ouiii, vas-y » → oui vas y", av.normaliser("Ouiii, vas-y"),
     " oui vas y ")
egal("les accents tombent : « confidentialisé » → confidentialise",
     av.normaliser("confidentialisé"), " confidentialise ")
egal("« d'accord » → d accord (la lettre seule reste seule)",
     av.normaliser("d'accord"), " d accord ")
egal("« j'ai vu » → j ai vu", av.normaliser("j'ai vu"), " j ai vu ")
egal("« O K » → ok", av.normaliser("O K"), " ok ")
egal("vide → vide", av.normaliser("  … "), "")
egal("« non » ne se trouve pas dans « nonobstant »",
     av.classes("nonobstant"), set())

# ============================================================================
print()
print("— B. La parole traduite en option OFFERTE, jamais devinée —")
# ============================================================================
def rep(texte, options=PORTE):
    return av.interpreter(texte, options)


print("  · la porte : Oui / Non / Oui, masqué / Toujours / Toujours masqué")
egal("« oui »", rep("oui"), pt.OUI)
egal("« Ouais ! »", rep("Ouais !"), pt.OUI)
egal("« d'accord »", rep("d'accord"), pt.OUI)
egal("« vas-y »", rep("vas-y"), pt.OUI)
egal("« ok »", rep("ok"), pt.OUI)
egal("« Non. »", rep("Non."), pt.NON)
egal("« N O N » — épelé, comme Whisper le rend parfois", rep("N O N"), pt.NON)
egal("« nom » — l'erreur de transcription la plus fréquente sur « non »",
     rep("nom"), pt.NON)
egal("« nan »", rep("nan"), pt.NON)
egal("« surtout pas »", rep("surtout pas"), pt.NON)
egal("« stop »", rep("stop"), pt.NON)
egal("« confidentialise » (sans le r)", rep("confidentialise"), pt.MASQUE)
egal("« oui, masqué »", rep("oui, masqué"), pt.MASQUE)
egal("« oui mais caviarde »", rep("oui mais caviarde"), pt.MASQUE)
egal("« toujours »", rep("toujours"), pt.TOUJOURS)
egal("« toujours masqué »", rep("toujours masqué"), pt.TOUJOURS_MASQUE)
egal("« oui, toujours »", rep("oui, toujours"), pt.TOUJOURS)
egal("« oui non » — les deux : pas tranché", rep("oui non"), None)
egal("« non, pas d'accord » — un « accord » nié n'est pas un oui",
     rep("non, pas d'accord"), pt.NON)
egal("« oui mais pas masqué » — un « masqué » nié n'est pas un masqué",
     rep("oui mais pas masqué"), pt.OUI)
egal("« non, pas toujours »", rep("non, pas toujours"), pt.NON)
egal("vide → rien", rep(""), None)
egal("« euh je sais pas » → rien", rep("euh je sais pas"), None)
egal("« nonobstant » → rien", rep("nonobstant"), None)
egal("sans option offerte → rien", rep("oui", []), None)

print("  · Oui / Non seulement")
egal("« toujours » sans « Toujours » offert vaut « Oui » — le mot dit un "
     "accord, le blanc-seing ne s'obtient pas à la voix",
     rep("toujours", [pt.OUI, pt.NON]), pt.OUI)
egal("« masqué » sans feutre offert ne vaut RIEN — on ne transforme pas une "
     "demande de protection en accord nu",
     rep("masqué", [pt.OUI, pt.NON]), None)
egal("« toujours masqué » sans feutre → rien",
     rep("toujours masqué", [pt.OUI, pt.NON]), None)
egal("« toujours masqué » avec le feutre mais sans « Toujours masqué » → "
     "« Oui, masqué »",
     rep("toujours masqué", [pt.OUI, pt.NON, pt.MASQUE]), pt.MASQUE)

print("  · le sas : Embarquer / Confidentialiser / Rejeter")
egal("« oui » → Embarquer", rep("oui", SAS), EMBARQUER)
egal("« embarque » → Embarquer", rep("embarque", SAS), EMBARQUER)
egal("« envoie » → Embarquer", rep("envoie", SAS), EMBARQUER)
egal("« non » → Rejeter", rep("non", SAS), REJETER)
egal("« rejette » → Rejeter", rep("rejette", SAS), REJETER)
egal("« confidentialise » → Confidentialiser",
     rep("confidentialise", SAS), CONFIDENTIALISER_BRANCHE)
egal("« masque » → Confidentialiser", rep("masque", SAS),
     CONFIDENTIALISER_BRANCHE)
egal("« masqué » sans la branche → rien",
     rep("masqué", [EMBARQUER, REJETER]), None)

print("  · les questions de l'application")
egal("Repartir / Annuler : « oui »", rep("oui", ["Repartir", "Annuler"]),
     "Repartir")
egal("Repartir / Annuler : « non »", rep("non", ["Repartir", "Annuler"]),
     "Annuler")
egal("Repartir / Annuler : « repars »",
     rep("repars", ["Repartir", "Annuler"]), "Repartir")
egal("Ranger au coffre / Non : « range-le »",
     rep("range-le", ["Ranger au coffre", "Non"]), "Ranger au coffre")
egal("Déposer / Rejeter : « dépose »",
     rep("dépose", ["Déposer", "Rejeter"]), "Déposer")
egal("J'ai vu : « ok »", rep("ok", ["J'ai vu"]), "J'ai vu")
egal("J'ai vu : « j'ai vu »", rep("j'ai vu", ["J'ai vu"]), "J'ai vu")
egal("Ouvrir / Fermer (hors table) : le libellé tel quel",
     rep("ouvrir", ["Ouvrir", "Fermer"]), "Ouvrir")
egal("Ouvrir / Fermer : un mot voisin ne suffit pas",
     rep("ouvre", ["Ouvrir", "Fermer"]), None)

print("  · les vocabulaires ne divergent pas")
for libelle in PORTE + SAS:
    cas(f"« {libelle} » est connu de la table", libelle in av.CLASSE_DU_LIBELLE)
src_fenetre = FENETRE.read_text(encoding="utf-8")
m = re.search(r'DEPOSER_LIVRABLE, REJETER_LIVRABLE = "([^"]+)", "([^"]+)"',
              src_fenetre)
cas("les libellés des livrables (fenêtre) sont connus de la table",
    m and m.group(1) in av.CLASSE_DU_LIBELLE
    and m.group(2) in av.CLASSE_DU_LIBELLE, detail=str(m and m.groups()))

# ============================================================================
print()
print("— C. La question, très courte —")
# ============================================================================
q = Question(genre=AUTORISATION, titre="Autoriser « voir_ecran » ?",
             message="Un long motif, un rappel du Toujours…",
             apercu="(un aperçu qui ne se dit pas)", options=list(PORTE))
egal("autorisation d'un outil connu : le sujet est dit en français, et "
     "seules oui / confidentialiser / non se prononcent",
     av.question_courte(q),
     "Demande de capture d'écran : oui, confidentialiser ou non ?")
q = Question(genre=AUTORISATION, titre="Autoriser « lire_truc » ?",
             options=[pt.OUI, pt.NON])
egal("outil inconnu : les tirets deviennent des espaces",
     av.question_courte(q), "Demande de lire truc : oui ou non ?")
q = Question(genre=EMBARQUEMENT, titre="Ce que je m'apprête à envoyer — image",
             apercu="3 image(s) de la même action — a · b · c",
             options=list(SAS))
egal("embarquement groupé : le nombre se dit",
     av.question_courte(q),
     "Envoyer 3 images : embarquer, confidentialiser ou rejeter ?")
q = Question(genre=EMBARQUEMENT, titre="Ce que je m'apprête à envoyer — texte",
             apercu="Bonjour, voici le presse-papier", options=list(SAS))
egal("embarquement d'une pièce", av.question_courte(q),
     "Envoyer texte : embarquer, confidentialiser ou rejeter ?")
q = Question(genre=ARBITRAGE, titre="Repartir de zéro ?",
             options=["Repartir", "Annuler"])
egal("arbitrage de l'application : le titre, sans son point d'interrogation",
     av.question_courte(q), "Repartir de zéro : repartir ou annuler ?")
q = Question(genre=ARBITRAGE, titre="Ranger ce mot de passe au coffre ?",
             options=["Ranger au coffre", "Non"])
egal("… et les options se disent en un mot", av.question_courte(q),
     "Ranger ce mot de passe au coffre : ranger ou non ?")
q = Question(genre=ARBITRAGE, titre="Ouvrir la porte ?",
             options=["Ouvrir", "Fermer"])
egal("options hors table : dites telles quelles", av.question_courte(q),
     "Ouvrir la porte : ouvrir ou fermer ?")
q = Question(genre=ARBITRAGE, titre="Un titre " + "vraiment " * 12 + "long ?",
             options=[pt.OUI, pt.NON])
courte = av.question_courte(q)
cas("un titre long est coupé à un mot, avec une ellipse",
    "…" in courte and len(courte) < av.SUJET_MAX + 30, detail=courte)

# ============================================================================
print()
print("— D. L'arbitre : montrer, dire, entendre —")
# ============================================================================
f = FileQuestions(pas=0.005)
dits, montres, retires, ecrans = [], [], [], []
arb = av.Arbitre(dire=dits.append,
                 montrer=lambda q, r: montres.append((q, r)),
                 retirer=lambda c: retires.append(c) or 1,
                 en_cours=f.en_cours, journal=MUET)
pompe = Pompe(f, ecran=lambda q, r: ecrans.append(q), vocal=arb.presenter,
              journal=MUET)


def poser(q, boite):
    t = threading.Thread(target=lambda: boite.update(r=f.poser(q)),
                         daemon=True)
    t.start()
    fin = time.monotonic() + 2.0
    while time.monotonic() < fin and f.en_attente() == 0:
        time.sleep(0.005)
    return t


def question(**kw):
    base = dict(genre=AUTORISATION, titre="Autoriser « voir_ecran » ?",
                options=[pt.OUI, pt.NON, pt.MASQUE], canal=VOCAL, delai=2.0)
    base.update(kw)
    return Question(**base)


print("  · l'autorité répond, épelé")
b = {}
q = question()
t = poser(q, b)
cas("la pompe a présenté par la voie VOCALE", pompe.battre() is q)
egal("… la question a été dite, courte", dits,
     ["Demande de capture d'écran : oui, confidentialiser ou non ?"])
cas("… ET montrée à l'écran en miroir (aperçu, compte à rebours, repli)",
    len(montres) == 1 and montres[0][0] is q)
cas("… pas par le présentateur écran de la pompe", not ecrans)
cas("… la bulle-miroir porte une clé, pour pouvoir la retirer",
    q.cle.startswith(av.CLE))
cas("… et l'arbitre la tient", arb.pendante is q)
e = arb.entendre("N O N !", qui="Gauthier", autorite=True)
cas("« N O N ! » de l'autorité est CONSOMMÉ — il ne part pas au modèle",
    e.consommee)
cas("… et le fil dit qui a répondu quoi",
    "Gauthier" in e.dit and "« Non »" in e.dit, detail=e.dit)
t.join(1)
egal("… la file a reçu « Non »", b.get("r"), pt.NON)
egal("… la bulle-miroir a été retirée par sa clé", retires, [q.cle])
cas("… et plus rien ne pend", arb.pendante is None)

print("  · une voix sans autorité")
b, dits[:], montres[:], retires[:] = {}, [], [], []
q = question()
t = poser(q, b)
pompe.battre()
e = arb.entendre("oui", qui="Léa", autorite=False)
cas("« oui » d'une voix sans autorité est consommé…", e.consommee)
cas("… ignoré, et dit", "n'a pas l'autorité" in e.dit and "Léa" in e.dit,
    detail=e.dit)
cas("… la question reste posée", arb.pendante is q and f.en_cours() is q)
e = arb.entendre("fais-moi un résumé de la page", qui="Léa", autorite=False)
cas("une phrase ordinaire de cette voix n'est PAS consommée — elle part au "
    "modèle comme d'habitude", not e.consommee and not e.dit)
e = arb.entendre("ouais", qui="Gauthier", autorite=True)
t.join(1)
egal("… puis l'autorité tranche « Oui »", b.get("r"), pt.OUI)

print("  · l'autorité dit autre chose")
b, dits[:], montres[:], retires[:] = {}, [], [], []
q = question()
t = poser(q, b)
pompe.battre()
e = arb.entendre("euh attends", qui="Gauthier", autorite=True)
cas("pas compris : consommé, et l'on redemande UNE fois",
    e.consommee and "redemande" in e.dit, detail=e.dit)
egal("… en ne redisant que les options", dits[-1],
     "Pas compris. oui, confidentialiser ou non ?")
e = arb.entendre("euh", qui="Gauthier", autorite=True)
cas("… la seconde fois, consommé, et l'écran reste seul",
    e.consommee and "reste à l'écran" in e.dit, detail=e.dit)
cas("… l'arbitre a lâché la question", arb.pendante is None)
cas("… mais la file la tient toujours — rien n'a été répondu à sa place",
    f.en_cours() is q)
e = arb.entendre("non", qui="Gauthier", autorite=True)
cas("… et une phrase suivante n'est plus une réponse : elle part au modèle",
    not e.consommee)
montres[-1][1](pt.NON)                      # le clic sur la bulle-miroir
t.join(1)
egal("… l'écran a répondu « Non »", b.get("r"), pt.NON)

print("  · l'écran répond le premier")
b, dits[:], montres[:], retires[:] = {}, [], [], []
q = question()
t = poser(q, b)
pompe.battre()
montres[-1][1](pt.MASQUE)
t.join(1)
egal("le clic passe", b.get("r"), pt.MASQUE)
cas("… et l'arbitre le sait sans qu'on le lui dise", arb.pendante is None)
e = arb.entendre("non", qui="Gauthier", autorite=True)
cas("… « non » dit après n'est pas une réponse", not e.consommee)

print("  · la question expire pendant qu'on attend la voix")
b, dits[:], montres[:], retires[:] = {}, [], [], []
q = question(delai=0.05)
t = poser(q, b)
pompe.battre()
t.join(1)
cas("la file a expiré", b.get("r") is None and f.en_cours() is None)
cas("… l'arbitre tenait encore la question", arb.pendante is q)
e = arb.entendre("oui", qui="Gauthier", autorite=True)
cas("… un « oui » tardif n'est PAS consommé — la question n'est plus là",
    not e.consommee and arb.pendante is None)

print("  · ⏹")
b, dits[:], montres[:], retires[:] = {}, [], [], []
q = question()
t = poser(q, b)
pompe.battre()
arb.oublier()
cas("après ⏹, l'arbitre ne tient plus rien", arb.pendante is None)
f.interrompre("banc")
t.join(1)

print("  · un présentateur qui lève ne perd pas la question")
f2 = FileQuestions(pas=0.005)
b = {}


def _dire_casse(_t):
    raise RuntimeError("pas de synthèse")


arb2 = av.Arbitre(dire=_dire_casse, montrer=lambda q, r: montres.append((q, r)),
                  en_cours=f2.en_cours, journal=MUET)
pompe2 = Pompe(f2, ecran=lambda q, r: None, vocal=arb2.presenter, journal=MUET)
q = question()
t = threading.Thread(target=lambda: b.update(r=f2.poser(q)), daemon=True)
t.start()
fin = time.monotonic() + 2.0
while time.monotonic() < fin and f2.en_attente() == 0:
    time.sleep(0.005)
pompe2.battre()
cas("la bulle-miroir est là quand même", montres and montres[-1][0] is q)
cas("… et la question attend toujours", f2.en_cours() is q)
montres[-1][1](pt.OUI)
t.join(1)
egal("… l'écran répond", b.get("r"), pt.OUI)

print("  · sans présentateur vocal, la pompe replie sur l'écran (inchangé)")
f3 = FileQuestions(pas=0.005)
ecrans3 = []
pompe3 = Pompe(f3, ecran=lambda q, r: ecrans3.append(q) or r(pt.NON),
               journal=MUET)
b = {}
q = question()
t = threading.Thread(target=lambda: b.update(r=f3.poser(q)), daemon=True)
t.start()
fin = time.monotonic() + 2.0
while time.monotonic() < fin and f3.en_attente() == 0:
    time.sleep(0.005)
pompe3.battre()
t.join(1)
cas("… la question vocale est passée à l'écran", ecrans3 == [q]
    and b.get("r") == pt.NON)

# ============================================================================
print()
print("— E. La bouche du tour : redire, et refuser une fois fermée —")
# ============================================================================
coule = []


def _dire(flux):
    for t_ in flux:
        coule.append(t_)


bo = Bouche(_dire, journal=MUET)
cas("ouverte à la naissance", bo.ouverte)
cas("une phrase se verse", bo.verser("Bonjour"))
cas("… la même ne se redit pas", not bo.verser("Bonjour"))
cas("… sauf avec `redire` — la question vocale se pose autant de fois qu'il "
    "y a de captures", bo.verser("Bonjour", redire=True))
egal("… et `redire` ne la retient pas dans ce qui a été dit",
     bo.dit.count("Bonjour"), 1)
bo.fermer()
cas("fermée : plus rien n'entre, même en redisant",
    not bo.ouverte and not bo.verser("Trop tard", redire=True))
egal("tout ce qui a été versé a coulé (frontières exclues)",
     [t_ for t_ in coule if t_], ["Bonjour", "Bonjour"])

# ============================================================================
print()
print("— F. Le câblage, lu dans le code —")
# ============================================================================
c = _corps(FENETRE, "__init__", classe="Fenetre")
cas("la fenêtre donne à la pompe un présentateur VOCAL — l'arbitre",
    "vocal=self.arbitre.presenter" in c)
c = _corps(FENETRE, "_contexte_vocal")
cas("`_contexte_vocal` lit l'autorité SUR LA CHAÎNE (plus de faux en dur)",
    "autorite()" in c)
cas("… la synthèse et le verrou ⏭ décident de « peut parler »",
    "SYNTHESE" in c and "sauter_tout" in c)
cas("… et le micro coupé ferme le canal", "coupe" in c)
c = _corps(FENETRE, "_phrase_entendue")
cas("chaque phrase entendue passe d'abord par l'arbitre",
    "arbitre.entendre" in c)
cas("… avec l'autorité de la voix, jamais d'une voix provisoire",
    "peut_accorder" in c and "provisoire" in c)
cas("… et une phrase consommée ne part pas au cerveau",
    "consommee" in c and c.index("consommee") < c.index("_partir("))
c = _corps(FENETRE, "_dire_a_la_voix")
cas("la question vocale passe par la bouche du tour, en redisant",
    "redire=True" in c and "relacher()" in c)
cas("… et par la chaîne, sur un fil, hors tour",
    "chaine.dire" in c and "Thread" in c)
c = _corps(FENETRE, "_question_embarquement")
cas("l'embarquement consulte la grille de sa provenance pour son canal",
    "vd.canal(" in c and "origine_de(provenance)" in c)
c = _corps(FENETRE, "_autorite_connue")
cas("l'onglet Validations sait si une autorité existe, session ouverte ou "
    "non", "roles_du_micro()" in c and "autorite()" in c)
from core.ui import bulles as _bulles                             # noqa: E402
egal("les bulles à l'écran portent le SIGNE de la classe — même vocabulaire "
     "que la voix : ✓ accord", _bulles.etiqueter(pt.OUI), "✓ Oui")
egal("… ✗ refus", _bulles.etiqueter(REJETER), "✗ Rejeter")
egal("… 🖍 feutre", _bulles.etiqueter(CONFIDENTIALISER_BRANCHE),
     "🖍 Confidentialiser")
egal("… 🔓 blanc-seing", _bulles.etiqueter(pt.TOUJOURS_MASQUE),
     "🔓🖍 Toujours masqué")
egal("… et un libellé inconnu reste tel quel", _bulles.etiqueter("Ouvrir"),
     "Ouvrir")
_src_bulles = (RACINE / "core" / "ui" / "bulles.py").read_text(encoding="utf-8")
cas("… et les boutons COULENT sur une rangée de plus quand la bulle est trop "
    "étroite — cinq réponses débordaient, les dernières n'étaient plus "
    "cliquables", "occupe + besoin > disponible" in _src_bulles
    and "rangee = ttk.Frame(boutons)" in _src_bulles)

c = _corps(ORCHESTRATEUR, "tour", classe="Orchestrateur")
cas("l'orchestrateur expose sa bouche le temps du tour…",
    "self.bouche = bouche" in c)
cas("… et la retire quand il l'a fermée",
    "self.bouche = None" in c and c.index("bouche.fermer()")
    < c.index("self.bouche = None"))

# ============================================================================
print()
if _echecs:
    print(f"ÉCHEC — {len(_echecs)} critère(s) :")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("Étape 26 : tout est vert.")
