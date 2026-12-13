#!/usr/bin/env python3
"""Acceptation de MCP/poste — étape 7.

Le premier mod RÉEL. Ce qui s'éprouve ici n'est pas « est-ce que ça tape » —
cela se voit en séance, devant un vrai Windows — mais les deux choses qui
protègent l'utilisateur et qui, elles, se prouvent :

  • **l'ensemble fermé de touches.** Tout ce qui n'y figure pas est refusé.
    Une liste d'interdits seule laisserait passer ce qu'on n'a pas prévu ;
  • **la garde de fenêtre.** Une frappe destinée à une fenêtre partie au
    second plan atterrit ailleurs — un terminal, une conversation, un champ de
    mot de passe. Le banc fait changer la fenêtre EXACTEMENT au mauvais
    moment : entre la question et le geste.

Et une troisième, découverte en écrivant : **un droit peut naître fermé.** Un
outil qui exécute ne doit pas s'ouvrir à la première question posée à un
utilisateur qui n'a encore rien réglé.

Les gestes Windows sont DOUBLÉS. Aucun caractère n'est tapé pour de bon : un
banc qui frappe vraiment écrit dans la fenêtre de celui qui le lance.

    python tests/etape7_poste.py
"""

import json
import logging
import re
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core import manifeste as mf
from core import panneau as pn
from core.registre import Registre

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


MUET = logging.getLogger("banc.poste.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Les doublures
# ============================================================================
class FauxHote(ct.Hote):
    """Ce que le corps prêterait. Rien de plus, pour que le mod ne puisse pas
    s'appuyer sur ce qu'il n'aura pas en séance."""

    def __init__(self, cible=None, reglages=None, pieces_ecran=None,
                 presse_ok=(True, ""), interrompu=""):
        self._cible = cible
        self._reglages = dict(reglages or {})
        self._pieces = pieces_ecran
        self._presse_ok = presse_ok
        self._interrompu = interrompu
        self.depose = []

    def ressource(self, cle):
        return self._cible if cle == "cible" else None

    def capturer_ecran(self, ecrans=""):
        self.ecrans_demandes = ecrans
        return self._pieces

    def montrer_zone(self, x, y, largeur, hauteur, libelle="", duree=0.0):
        return False, "pas de tracé au banc"

    def ecrire_presse(self, contenu, genre=ct.TEXTE):
        self.depose.append((contenu, genre))
        return self._presse_ok

    def demander_autorisation(self, droit, apercu, motif="", delai=None):
        return ct.Reponse(accorde=True)

    def arbitrer(self, titre, message, options, type="ok", disposition="auto",
                 autre=False, defaut=None, delai=None):
        return None

    def secret(self, libelle, motif=""):
        return None

    def confidentialiser(self, piece, motif=""):
        return piece

    def maj_options(self, cle, options, courant=None):
        return None

    def deposer(self, pieces):
        return len(pieces or [])

    def volatil(self):
        return Path(".")

    def workspace(self):
        return Path(".")

    @property
    def journal(self):
        return MUET

    def interrompu(self):
        return self._interrompu

    def reglage(self, cle, defaut=None):
        return self._reglages.get(cle, defaut)

    def maj_parametre(self, cle, valeur):
        self._reglages[cle] = valeur


class FausseFenetre:
    def __init__(self, handle, titre):
        self.handle, self.titre = handle, titre

    def __str__(self):
        return self.titre


def charger():
    """Le mod, avec ses gestes Windows remplacés par des mouchards."""
    import importlib
    for nom in ("MCP.poste.clavier", "MCP.poste.presse", "MCP.poste.mod"):
        sys.modules.pop(nom, None)
    clavier = importlib.import_module("MCP.poste.clavier")
    presse = importlib.import_module("MCP.poste.presse")
    mod = importlib.import_module("MCP.poste.mod")

    trace = types.SimpleNamespace(tapes=[], frappes=[], focus=[],
                                  devant=None, presse="", suite=None)

    def _fenetre_active():
        # `suite` sert au cas qui compte : la fenêtre change ENTRE la question
        # et le geste. Un mouchard qui rendrait toujours la même chose ne
        # pourrait pas éprouver la garde.
        if trace.suite:
            return trace.suite.pop(0)
        return trace.devant

    clavier.fenetre_active = _fenetre_active
    clavier.rendre_focus = lambda c: trace.focus.append(c.handle) or True
    clavier.taper = lambda t: (trace.tapes.append(t), len(t))[1]
    clavier.frapper = lambda c: trace.frappes.append(c)
    presse.lire = lambda: trace.presse
    mod.clavier, mod.presse = clavier, presse
    return mod, clavier, trace


CIBLE = FausseFenetre(4242, "Dossier patient — GLIMS")
AUTRE = FausseFenetre(9, "Terminal administrateur")


def poste(hote=None, cible=CIBLE, **kw):
    mod, clavier, trace = charger()
    trace.devant = clavier.Fenetre(handle=CIBLE.handle, titre=CIBLE.titre)
    h = hote or FauxHote(cible=cible, **kw)
    return mod.Poste({}, h), h, clavier, trace


# ============================================================================
print("— A. Le manifeste dit vrai, et l'application le lit —")
# ============================================================================
m = mf.lire(RACINE / "MCP" / "poste" / "manifeste.json")
cas("le manifeste de MCP/poste est valide", m.valide, detail=str(m.erreurs))
egal("il s'appelle « poste »", m.id, "poste")
egal("il déclare six droits", len(m.droits), 6)
egal("… et la fenêtre désignée en ressource", tuple(m.ressources), ("cible",))

p, _, _, _ = poste()
outils = p.outils()
egal("six outils, comme dans l'archive", len(outils), 6)
egal("les mêmes noms", sorted(o["nom"] for o in outils),
     ["ecran_voir", "fenetre_active", "presse_papier_ecrire",
      "presse_papier_lire", "saisir", "touches"])

declares = {d.cle for d in m.droits}
reclames = {d for o in outils for d in o["droits"]}
egal("aucun outil ne réclame un droit absent du manifeste — sinon la porte "
     "refuse en séance et personne ne sait pourquoi",
     sorted(reclames - declares), [])
egal("… et aucun droit déclaré ne dort sans outil : un droit qu'on affiche et "
     "que rien ne consomme fait croire à une protection qui ne mord pas",
     sorted(declares - reclames), [])

egal("« touches » porte le risque execution",
     next(o for o in outils if o["nom"] == "touches")["risque"], ct.EXECUTION)
normalises = [ct.normaliser_outil(o) for o in outils]
egal("… donc il n'est JAMAIS mémorisable : pas de « toujours autoriser » sur "
     "une capacité d'exécution, quel que soit le réglage",
     next(o for o in normalises if o["nom"] == "touches")["memorisable"], False)
cas("les trois outils qui AGISSENT exigent un aperçu — approuver sans lire "
    "n'est pas approuver",
    all(o["exige_apercu"] for o in normalises
        if o["nom"] in ("saisir", "touches", "presse_papier_ecrire")))

egal("le titre de fenêtre remonte en TEXTE, pas en compte rendu : au CHU un "
     "titre nomme volontiers ce qui est ouvert, il passe le sas",
     next(o for o in normalises if o["nom"] == "fenetre_active")["genre_retour"],
     ct.TEXTE)
egal("… et le droit correspondant le déclare aussi",
     m.droit("voir_fenetre").genre, ct.TEXTE)


# ============================================================================
print("\n— B. Un droit peut naître FERMÉ —")
# ============================================================================
egal("faute de mention, un droit naît « demander » — l'omission ne s'ouvre "
     "jamais toute seule",
     mf.Droit(cle="x", libelle="x").defaut, ct.DEMANDER)

brut = {"id": "essai", "nom": "Essai", "version": "1.0.0", "type": "mcp",
        "droits": [{"cle": "lancer", "libelle": "Lancer une commande",
                    "risque": "execution", "defaut": "interdit"}]}
d = mf._construire(brut, RACINE / "MCP").droit("lancer")
egal("un droit peut se déclarer « interdit » : une capacité qui exécute ne "
     "s'ouvre pas à la première question", d.defaut, ct.INTERDIT)

brut["droits"][0]["defaut"] = "autorise"
mm = mf._construire(brut, RACINE / "MCP")
egal("… mais PAS « autorise » quand il exécute — un mod ne s'ouvre pas de "
     "lui-même une porte que sa classe de risque dit qu'il faut demander",
     mm.droit("lancer").defaut, ct.DEMANDER)
cas("… et il le DIT, plutôt que de corriger en silence",
    any("autorise" in e for e in mm.erreurs), detail=str(mm.erreurs))

brut["droits"][0].update({"risque": "lecture", "defaut": "autorise"})
egal("un droit de LECTURE, lui, peut naître ouvert",
     mf._construire(brut, RACINE / "MCP").droit("lancer").defaut, ct.AUTORISE)

brut["droits"][0]["defaut"] = "peut-etre"
mm = mf._construire(brut, RACINE / "MCP")
egal("un défaut illisible retombe sur « demander »",
     mm.droit("lancer").defaut, ct.DEMANDER)
cas("… en le disant", any("défaut inconnu" in e for e in mm.erreurs))

# Et l'écran doit montrer ce que la PORTE applique, pas autre chose.
c = cf.Config(racine=RACINE)
ligne = pn._ligne_droit(mf.Droit(cle="lancer", libelle="Lancer",
                                 risque=ct.EXECUTION, defaut=ct.INTERDIT),
                        c, "mcp", "systeme")
egal("l'écran affiche « interdit » pour un droit né interdit — l'afficher "
     "« demander » ferait attendre une question qui ne viendra pas",
     ligne.valeur, ct.INTERDIT)


# ============================================================================
print("\n— C. L'ensemble des touches est FERMÉ —")
# ============================================================================
p, h, clavier, trace = poste()

for interdite in ("alt+f4", "alt+tab", "win+r", "ctrl+alt+suppr", "win+l"):
    e = p.evaluer("touches", {"combinaison": interdite})
    cas(f"« {interdite} » est refusée par le mod lui-même",
        e is not None and bool(e.refus))

egal("« Alt-Tab » est la même chose qu'« alt+tab » — normaliser AVANT de "
     "comparer, sinon la liste d'interdits ne sert à rien",
     clavier.normaliser("Alt-Tab"), "alt+tab")
cas("… et elle est refusée sous cette forme aussi",
    bool(p.evaluer("touches", {"combinaison": " Alt - TAB "}).refus))

for inconnue in ("f5", "ctrl+w", "ctrl+alt+t", "ctrl+shift+p", "printscreen"):
    e = p.evaluer("touches", {"combinaison": inconnue})
    cas(f"« {inconnue} » n'est pas dans l'ensemble permis, donc refusée",
        e is not None and bool(e.refus))
cas("… et le refus dit quoi faire : demander à l'utilisateur de le faire "
    "lui-même",
    "lui-même" in p.evaluer("touches", {"combinaison": "f5"}).refus)

for permise in ("tab", "entree", "ctrl+a", "ctrl+s", "shift+tab"):
    e = p.evaluer("touches", {"combinaison": permise})
    cas(f"« {permise} » passe", e is not None and not e.refus)

cas("aucune touche permise n'est aussi interdite — une table qui se "
    "contredirait ferait dépendre le verdict de l'ordre des tests",
    not (clavier.PERMISES & clavier.INTERDITES))
manquants = [t for c in clavier.PERMISES for t in c.split("+")
             if t not in clavier._CODES]
egal("chaque touche permise a son code — une permise sans code lèverait au "
     "moment de la frappe, après l'accord de l'utilisateur",
     sorted(set(manquants)), [])

# Le rejugement à l'appel : `evaluer` peut ne pas être appelé.
r = p.appeler("touches", {"combinaison": "alt+f4"})
cas("« alt+f4 » est REJUGÉE à l'appel — l'ensemble fermé est la seule "
    "protection entre le modèle et la fermeture d'une session", not r.ok)
egal("… et rien n'a été frappé", trace.frappes, [])


# ============================================================================
print("\n— D. La garde de fenêtre —")
# ============================================================================
p, h, clavier, trace = poste(cible=None)
e = p.evaluer("saisir", {"texte": "bonjour"})
cas("sans savoir où l'utilisateur travaille, le mod refuse AVANT de le "
    "déranger", e is not None and bool(e.refus))
cas("… et le motif dit le geste à faire, pas seulement « refusé » : il n'y a "
    "plus de fenêtre à désigner, il suffit de CLIQUER dans la bonne",
    "cliquer" in e.refus.lower())
r = p.appeler("saisir", {"texte": "bonjour"})
cas("… et l'appel refuse aussi, si on l'atteint quand même", not r.ok)
egal("… rien n'a été tapé", trace.tapes, [])

p, h, clavier, trace = poste()
r = p.appeler("saisir", {"texte": "bonjour"})
cas("fenêtre désignée et au premier plan : la frappe part", r.ok)
egal("… le texte exact", trace.tapes, ["bonjour"])

# LE cas. L'utilisateur a changé de fenêtre pendant la question.
p, h, clavier, trace = poste()
trace.devant = clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre)
trace.suite = [clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre)] * 60
h._reglages["delai_focus"] = 0.05
r = p.appeler("saisir", {"texte": "mot de passe"})
cas("la fenêtre a changé entre la question et le geste : REFUS", not r.ok)
egal("… et surtout, rien n'a été tapé — c'est tout l'objet de la garde",
     trace.tapes, [])
cas("… le refus nomme la fenêtre qui est devant, pour que l'utilisateur "
    "comprenne", "Terminal administrateur" in r.motif)
cas("… on a bien TENTÉ de rendre le focus avant de renoncer", trace.focus)

# Elle revient : ce doit marcher, sinon la garde refuserait le cas normal.
p, h, clavier, trace = poste()
h._reglages["delai_focus"] = 1.0
trace.devant = clavier.Fenetre(handle=CIBLE.handle, titre=CIBLE.titre)
trace.suite = [clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre),
               clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre),
               clavier.Fenetre(handle=CIBLE.handle, titre=CIBLE.titre),
               clavier.Fenetre(handle=CIBLE.handle, titre=CIBLE.titre)]
r = p.appeler("touches", {"combinaison": "ctrl+s"})
cas("le focus revient pendant le délai : la frappe part — vérifier tout de "
    "suite refuserait une frappe légitime", r.ok, detail=r.motif)
egal("… la combinaison normalisée", trace.frappes, ["ctrl+s"])

# Le titre ne suffit pas : deux documents du même éditeur.
p, h, clavier, trace = poste()
trace.devant = clavier.Fenetre(handle=77, titre=CIBLE.titre)
trace.suite = [clavier.Fenetre(handle=77, titre=CIBLE.titre)] * 60
h._reglages["delai_focus"] = 0.05
r = p.appeler("saisir", {"texte": "x"})
cas("même TITRE, autre poignée : refus. Changer de document ne doit pas "
    "suffire à tromper la garde", not r.ok)
egal("… rien n'a été tapé", trace.tapes, [])

# On ne sait pas.
p, h, clavier, trace = poste()
trace.devant = None
trace.suite = [None] * 60
h._reglages["delai_focus"] = 0.05
r = p.appeler("touches", {"combinaison": "entree"})
cas("premier plan illisible : refus. « Je ne sais pas » n'est pas « c'est la "
    "bonne »", not r.ok)
egal("… rien n'a été frappé", trace.frappes, [])


# ============================================================================
print("\n— E. Le barge-in interrompt la frappe —")
# ============================================================================
p, h, clavier, trace = poste(interrompu="stop")
r = p.appeler("saisir", {"texte": "long texte"})
cas("un ⏹ pendant l'attente du focus arrête tout", not r.ok)
egal("… et rien n'a été tapé", trace.tapes, [])
cas("… le motif dit que c'est une interruption, pas un refus de l'utilisateur",
    "interrompu" in r.motif)

p, h, clavier, trace = poste()
trace.devant = clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre)
trace.suite = [clavier.Fenetre(handle=AUTRE.handle, titre=AUTRE.titre)] * 60
h._reglages["delai_focus"] = 30.0        # une éternité, volontairement
h._interrompu = "stop"
import time as _t
_debut = _t.monotonic()
p.appeler("touches", {"combinaison": "tab"})
cas("l'attente du focus est INTERRUPTIBLE — elle ne tient pas les 30 s",
    _t.monotonic() - _debut < 2.0,
    detail=f"{_t.monotonic() - _debut:.1f} s")


# ============================================================================
print("\n— F. Ce qui remonte passe par le sas, jamais par le compte rendu —")
# ============================================================================
p, h, clavier, trace = poste()
trace.presse = "identifiant : DUPONT / mot de passe : 4242"
r = p.appeler("presse_papier_lire", {})
cas("le presse-papier remonte", r.ok)
egal("… en PIÈCE, pas dans le texte : `Resultat.texte` est un compte rendu, "
     "et c'est par lui que le contenu remontait sans filtre",
     r.texte, "presse-papier joint")
egal("… la pièce porte le contenu", r.pieces[0].texte, trace.presse)
egal("… de genre texte, donc filtrable", r.pieces[0].genre, ct.TEXTE)
egal("… et d'origine « presse », pour que la grille de validation s'applique",
     r.pieces[0].origine, "presse")

trace.presse = "x" * 50
h._reglages["borne_presse"] = 10
r = p.appeler("presse_papier_lire", {})
egal("un presse-papier trop long est tronqué", len(r.pieces[0].texte), 10)
cas("… et le compte rendu le DIT, sinon le modèle croit avoir tout lu",
    "tronqué" in r.texte)

trace.presse = ""
r = p.appeler("presse_papier_lire", {})
cas("un presse-papier vide n'est pas une panne", r.ok)
egal("… et ne fabrique aucune pièce", r.pieces, [])

p, h, clavier, trace = poste()
r = p.appeler("fenetre_active", {})
egal("le titre de la fenêtre remonte en pièce lui aussi",
     r.pieces[0].genre, ct.TEXTE)
cas("… il nomme la fenêtre au premier plan", CIBLE.titre in r.pieces[0].texte)

p, h, clavier, trace = poste(cible=None)
r = p.appeler("fenetre_active", {})
cas("quand on ne sait pas où il travaille, il le dit au modèle plutôt que de "
    "le laisser essayer",
    "ne sait pas où l'utilisateur travaille" in r.pieces[0].texte)


# ============================================================================
print("\n— G. L'écran et le presse-papier passent par le corps —")
# ============================================================================
image = ct.Piece(genre=ct.IMAGE, nom="ecran-1", octets=b"PNG", origine="capture")
p, h, clavier, trace = poste(pieces_ecran=[image])
r = p.appeler("ecran_voir", {"ecrans": " 2 "})
cas("la capture remonte", r.ok)
egal("… le mod ne capture PAS lui-même : il demande au corps, qui filtre",
     h.ecrans_demandes, "2")
egal("… et il joint ce que le sas a laissé passer", r.pieces, [image])

p, h, clavier, trace = poste(pieces_ecran=None)
r = p.appeler("ecran_voir", {})
cas("capture refusée par le sas : refus, et rien de joint", not r.ok)
egal("… aucune pièce", r.pieces, [])

p, h, clavier, trace = poste(pieces_ecran=[])
r = p.appeler("ecran_voir", {})
cas("rien à capturer n'est pas un refus", r.ok)

p, h, clavier, trace = poste()
r = p.appeler("presse_papier_ecrire", {"texte": "SELECT * FROM patients"})
cas("le dépôt passe par le corps — c'est LUI qui marque l'écriture", r.ok)
egal("… le texte exact lui est remis",
     h.depose, [("SELECT * FROM patients", ct.TEXTE)])
cas("le mod n'écrit JAMAIS au presse-papier lui-même : sans marquage, le "
    "collage du modèle lui reviendrait au tour suivant comme s'il venait de "
    "l'utilisateur",
    not hasattr(sys.modules["MCP.poste.presse"], "ecrire"))

p, h, clavier, trace = poste(presse_ok=(False, "coupé par l'interrupteur ✍"))
r = p.appeler("presse_papier_ecrire", {"texte": "x"})
cas("l'interrupteur ✍ du poste prime sur le droit du module", not r.ok)
cas("… et le motif du corps remonte au modèle", "✍" in r.motif)


# ============================================================================
print("\n— H. Les bornes, et l'aperçu qu'on peut LIRE —")
# ============================================================================
p, h, clavier, trace = poste(reglages={"borne_saisie": 20})
e = p.evaluer("saisir", {"texte": "x" * 21})
cas("au-delà de la borne, refus", e is not None and bool(e.refus))
cas("… le motif dit de découper, et pourquoi : une frappe interminable ne "
    "s'interrompt pas", "découpe" in e.refus)

e = p.evaluer("saisir", {"texte": "x" * 20})
cas("à la borne exactement, ça passe", e is not None and not e.refus)

egal("un texte vide ne se tape pas",
     bool(p.evaluer("saisir", {"texte": ""}).refus), True)
egal("… ni ne se dépose",
     bool(p.evaluer("presse_papier_ecrire", {"texte": ""}).refus), True)

p, h, clavier, trace = poste()
e = p.evaluer("saisir", {"texte": "code postal 45000"})
cas("l'aperçu montre ce qui sera tapé", "code postal 45000" in e.apercu)
cas("… ET dans quelle fenêtre — sans elle, l'utilisateur approuve un texte "
    "sans savoir où il ira", CIBLE.titre in e.apercu)

# Sous la borne de frappe — sinon c'est le refus qui répond, et le critère
# passerait sur un aperçu VIDE, c'est-à-dire sans rien éprouver.
e = p.evaluer("saisir", {"texte": "z" * 1500})
cas("l'appel est bien accepté, c'est l'APERÇU qu'on éprouve ici",
    not e.refus, detail=e.refus)
cas("un aperçu de mille cinq cents caractères est écourté : au-delà, on ne "
    "lit plus, on clique", 0 < len(e.apercu) < 600, detail=str(len(e.apercu)))
cas("… et l'écourtement se voit", "[…]" in e.apercu)


# ============================================================================
print("\n— I. Le mod se charge comme n'importe quel autre —")
# ============================================================================
c = cf.Config(racine=RACINE)
c.ecrire("mcp.poste.actif", True)
r = Registre({"mcp": RACINE / "MCP", "ai": RACINE / "AIConnector"}, c)
r.decouvrir()
cas("MCP/poste est découvert sans être importé", "poste" in r.entrees)
ok, motif = r.activer("poste")
cas("… et s'active", ok, detail=motif)

cles = {ch["cle"] for ch in r.schema("poste")}
egal("ses réglages déclarés au MANIFESTE sont collectés — un champ déclaré "
     "d'un côté et lu de l'autre s'affiche, s'enregistre, et n'agit pas",
     sorted(cles), ["borne_presse", "borne_saisie", "delai_focus"])

cat = r.outils()
noms = {o["nom"] for o in cat}
cas("les outils sont préfixés par l'id du mod", "poste.saisir" in noms)
touches = next(o for o in cat if o["nom"] == "poste.touches")
egal("le catalogue porte le DÉFAUT déclaré de chaque droit, sinon la porte "
     "retomberait sur « demander » pour tout",
     touches["droits_defaut"], {"taper_touches": ct.DEMANDER})
egal("aucun droit inconnu", touches.get("droits_inconnus") or [], [])

bloc = next(b for b in pn.construire(r, c).blocs if b.id == "poste")
egal("l'onglet Agentique montre une ligne par droit, réglable une par une — "
     "« bien qu'un MCP soit activé, on peut couper telle ou telle fonction »",
     sorted(l.cle for l in bloc.droits),
     ["ecrire_presse", "lire_presse", "taper_texte", "taper_touches",
      "voir_ecran", "voir_fenetre"])
cas("… et chacune offre les trois décisions",
    all(sorted(l.choix) == sorted(ct.DECISIONS) for l in bloc.droits))

c.ecrire("mcp.poste.droits.taper_touches", ct.INTERDIT)
egal("couper un droit se lit tout de suite",
     c.droit("mcp", "poste", "taper_touches"), ct.INTERDIT)


# ============================================================================
print("\n— J. Ce que le mod NE fait pas —")
# ============================================================================
import ast

source = (RACINE / "MCP" / "poste" / "mod.py").read_text(encoding="utf-8")
arbre = ast.parse(source)

# Le CODE seul, jamais les commentaires ni les docstrings. Un critère écrit à
# la grep trouvait ces mots-là dans ma propre prose qui explique pourquoi ils
# ne sont pas là — il rougissait sur son explication. Et « cran » se cache
# dans « écran », ce qui suffit à rendre un critère de ce genre inutilisable
# tel quel.
# Les NOMS que le code emploie — pas les commentaires, pas les docstrings, et
# pas non plus les descriptions destinées au modèle : celles-là parlent
# légitimement d'écran et de filtre de confidentialité. Un critère écrit à la
# grep trouvait ces mots-là dans ma propre prose qui explique pourquoi ils ne
# sont pas là, et rougissait sur son explication.
noms = set()
for n in ast.walk(arbre):
    if isinstance(n, ast.Name):
        noms.add(n.id)
    elif isinstance(n, ast.Attribute):
        noms.add(n.attr)
    elif isinstance(n, ast.keyword) and n.arg:
        noms.add(n.arg)
    elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        noms.add(n.name)
corpus = " ".join(sorted(noms))

for interdit, pourquoi in (
        ("politique", "les politiques sont au corps, en un seul endroit"),
        ("caviard", "le caviardage est au sas"),
        # « cran » se cache dans « écran ». Sans la frontière de mot, le
        # critère refuserait `capturer_ecran`, c'est-à-dire exactement ce que
        # le mod DOIT faire.
        ("cran", "le cran est au corps"),
        ("filtrer", "filtrer est le métier du sas, pas du mod"),
        ("messagebox", "un mod n'ouvre pas de fenêtre")):
    cas(f"le mod ne fait rien qui parle de « {interdit} » — {pourquoi}",
        not re.search(r"" + interdit, corpus, re.IGNORECASE))
cas("… et ces critères MORDENT : sans frontière de mot, « cran » attraperait "
    "`capturer_ecran`, c'est-à-dire ce que le mod doit faire",
    re.search(r"cran", corpus) and not re.search(r"cran", corpus))

# La façade est étroite, et le banc dit LAQUELLE. Le jour où quelqu'un ajoute
# un appel, le critère rougit et l'on décide s'il a sa place — plutôt que de
# le découvrir en séance.
via_hote = {n.func.attr for n in ast.walk(arbre)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Attribute)
            and n.func.value.attr == "hote"}
egal("il ne demande au corps QUE ces cinq choses", sorted(via_hote),
     ["capturer_ecran", "ecrire_presse", "interrompu", "reglage",
      "ressource"])

appels = {n.func.attr for n in ast.walk(arbre)
          if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
cas("il ne construit aucun chemin de fichier : les captures restent en RAM",
    not ({"mkdir", "write_bytes", "write_text", "open"} & appels))

manif = json.loads((RACINE / "MCP" / "poste" / "manifeste.json")
                   .read_text(encoding="utf-8"))
egal("il ne se déclare que sur Windows — ailleurs il est grisé et le dit, "
     "plutôt que d'échouer à la première frappe",
     manif["plateformes"], ["win32"])


# ============================================================================
print("\n— K. C'est le FOCUS qui désigne où l'agent tape —")
# ============================================================================
# Il fallait désigner la fenêtre dans une liste avant chaque séquence. Le geste
# coûtait plus que la frappe ne faisait gagner, et un outil qu'on n'emploie pas
# ne protège personne. L'agent tape LÀ OÙ L'UTILISATEUR TRAVAILLAIT.
#
# Mais ce n'est PAS « la fenêtre au premier plan », et c'est tout l'objet de ce
# bloc : au moment de la frappe, la fenêtre devant est presque toujours la
# NÔTRE — la porte vient d'afficher sa question. Prendre le premier plan à cet
# instant ferait taper dans l'application qui commande la frappe, à tous les
# coups. C'est le défaut que l'archive avait fini par corriger, et il survit au
# changement de méthode.
from core import cible as cb

NOUS = cb.Fenetre(handle=7, titre="VocalAgent")
AILLEURS = cb.Fenetre(handle=4242, titre="Dossier patient — GLIMS")
AUTRE = cb.Fenetre(handle=99, titre="Bloc-notes")

c = cb.Cible(journal=MUET, est_a_nous=lambda f: "VocalAgent" in (f.titre or ""))
cas("au départ, on ne sait pas où l'utilisateur travaille", not c.posee)
egal("… et la ressource prêtée au mod est vide", c(), None)

_vrai = cb.fenetre_au_premier_plan
try:
    cb.fenetre_au_premier_plan = lambda: AILLEURS
    c.observer()
    egal("la fenêtre où l'on travaille est retenue", c(), AILLEURS)

    # LE CRITÈRE QUI COMPTE. Notre bulle passe devant pour poser la question,
    # et la cible ne doit PAS la suivre.
    cb.fenetre_au_premier_plan = lambda: NOUS
    for _ in range(5):
        c.observer()
    egal("notre propre fenêtre ne remplace JAMAIS la cible — sinon l'agent "
         "taperait dans l'application qui lui commande de taper, chaque fois "
         "que la porte pose sa question", c(), AILLEURS)

    cb.fenetre_au_premier_plan = lambda: AUTRE
    c.observer()
    egal("… et l'utilisateur qui change de fenêtre, lui, est suivi", c(), AUTRE)

    cb.fenetre_au_premier_plan = lambda: None
    c.observer()
    egal("un premier plan illisible ne fait pas perdre la cible : ne pas "
         "savoir n'est pas savoir qu'il n'y a rien", c(), AUTRE)

    cb.fenetre_au_premier_plan = lambda: cb.Fenetre(handle=5, titre="")
    c.observer()
    egal("… une fenêtre SANS TITRE non plus — c'est un artefact du bureau, "
         "pas un endroit où quelqu'un travaille", c(), AUTRE)
finally:
    cb.fenetre_au_premier_plan = _vrai

cas("le mod ne peut pas choisir : ce qu'on lui prête n'a ni `observer` ni "
    "`oublier`",
    not hasattr(c(), "observer") and not hasattr(c(), "oublier"))
egal("l'arrêt de session oublie la cible — sinon on taperait demain dans une "
     "fenêtre relevée la veille", (c.oublier(), c()), (str(AUTRE), None))

# Déclarée, prêtée, et BRANCHÉE. Une ressource déclarée au manifeste que le
# corps n'offre jamais rend `hote.ressource("cible")` éternellement vide : le
# mod refuserait toute frappe, poliment, pour toujours.
fen = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre construit la cible", "cb.Cible(" in fen)
cas("… et la prête sous le nom que le manifeste déclare",
    'ressources={"cible": self.cible}' in fen)
cas("… elle lui apprend à reconnaître LES NÔTRES : sans ce rappel on ne filtre "
    "rien, et la cible finit sur notre propre fenêtre",
    "est_a_nous=self._nos_fenetres" in fen)
cas("… et le focus est suivi PAR LA POMPE : relevé au seul moment de la "
    "frappe, il ne dirait plus que notre bulle est devant",
    "_suivre_le_focus()" in fen)
cas("plus rien à désigner : le bouton et sa liste ont disparu",
    "_designer_fenetre" not in fen and "_choix_fenetre" not in fen)

# LA SEULE PROTECTION QUI RESTE. Tant qu'il fallait désigner, la désignation
# était la garde ; maintenant c'est la question de la porte, et elle ne vaut
# que si elle DIT où le texte va partir.
mod_src = (RACINE / "MCP" / "poste" / "mod.py").read_text(encoding="utf-8")
cas("l'aperçu soumis à la porte NOMME la fenêtre visée — accorder sans lire "
    "où, ce serait accorder à l'aveugle, et la fenêtre d'à côté est le "
    "dossier de quelqu'un d'autre",
    "à écrire dans « {cible} »" in mod_src)


# ============================================================================
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ MCP/poste : la garde tient, l'ensemble est fermé, rien ne fuit par "
      "le compte rendu.")
