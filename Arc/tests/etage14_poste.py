#!/usr/bin/env python3
"""
Acceptation du serveur POSTE — étage 14. Aucune frappe réelle.

C'est la brique la plus dangereuse de l'ensemble : elle donne le clavier et le
presse-papier d'un poste hospitalier à un modèle distant. Son banc ne mesure
donc presque que des REFUS — parce que la description d'un outil oriente le
modèle mais ne le contraint pas, et que seul ce qui est en dur limite.

Quatre gardes, et le banc les prend une par une :

  • DÉSACTIVÉ PAR DÉFAUT — l'omission dans la configuration vaut refus ;
  • ARMEMENT PAR L'UTILISATEUR — aucun outil ne permet de choisir la cible ;
  • GARDE DE FENÊTRE — la fenêtre a changé, rien n'est tapé ;
  • ENSEMBLE FERMÉ de combinaisons — et le filtre sur ce qui remonte : texte
    comme image, il s'applique TOUJOURS, il ne se court-circuite pas, et le
    cran de l'application est un plancher que le réglage ne peut pas baisser.

    python tests/etage14_poste.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import serveur_poste as sp
sp.DELAI_FOCUS_S = 0.0          # le banc n'attend pas le focus
import copilot_relais as cr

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


class FausseCible:
    def __init__(self, handle, titre): self.handle, self.titre = handle, titre
    def __str__(self): return self.titre


class FaussePresse:
    def __init__(self, contenu=""): self.contenu, self.ecrits = contenu, []
    def lire(self): return self.contenu
    def ecrire(self, t): self.ecrits.append(t); return True


def sans_frappe(monkey_texte=None):
    """Neutralise la frappe réelle — le banc ne tape jamais pour de vrai."""
    import micro_dictee
    frappes = []
    micro_dictee.taper = lambda t: (frappes.append(t), len(t))[1]
    return frappes


print("=" * 72)
print("SERVEUR POSTE — self-test (aucune frappe réelle)")
print("=" * 72)

frappes = sans_frappe()
import micro_dictee
import micro_sources as msrc_mod

# ----------------------------------------------------------------------------
print("\n— Le toolset —")
noms = {t["name"] for t in sp.outils()}
egal("six outils", len(noms), 6)
cas("le presse-papier et le clavier sont là",
    {"presse_papier_lire", "presse_papier_ecrire", "saisir", "touches"} <= noms)
cas("AUCUN outil ne permet de choisir la fenêtre",
    not any("armer" in n or "cible" in n or "fenetre_choisir" in n
            for n in noms), detail=str(noms))
egal("lire le presse-papier est une lecture",
     sp.OUTILS["presse_papier_lire"]["risque"], "lecture")
egal("écrire dedans est une écriture",
     sp.OUTILS["presse_papier_ecrire"]["risque"], "ecriture")
egal("saisir est une écriture", sp.OUTILS["saisir"]["risque"], "ecriture")
egal("une combinaison de touches est de l'EXÉCUTION",
     sp.OUTILS["touches"]["risque"], "execution")
cas("la saisie annonce la garde de fenêtre",
    "désignée" in sp.OUTILS["saisir"]["description"])

# ----------------------------------------------------------------------------
print("\n— Désactivé par défaut —")
import voice_agent as va
reglages = va.Config().mcp_serveurs
poste = reglages.get("poste") or {}
cas("taper au clavier DEMANDE par défaut", poste.get("saisir") == "ask",
    detail=str(poste))
cas("les combinaisons de touches sont refusées", poste.get("touches") == "deny")
cas("LIRE le presse-papier aussi — c'est lui qui fait sortir du contenu",
    poste.get("presse_papier_lire") == "ask")
cas("y ÉCRIRE est ouvert — ça livre, ça n'expose rien",
    poste.get("presse_papier_ecrire") == "allow")
cas("« playwright » est faux par défaut",
    reglages.get("playwright") is False)

relais, dits = cr.monter({"poste": False, "playwright": False})
egal("rien n'est branché si rien n'est activé", relais.outils(), [])

relais, dits = cr.monter({"poste": True}, presse=FaussePresse(),
                         filtrer_texte=lambda t: t)
cas("activé, il se branche", any("poste" in d for d in dits), detail=str(dits))
cas("… et ses outils sont relayés préfixés",
    any(t["name"].startswith("poste.") for t in relais.outils()))
relais.fermer_tout()

relais, _ = cr.monter({"inexistant": True})
egal("un serveur inconnu ne casse rien", relais.outils(), [])

# ----------------------------------------------------------------------------
print("\n— L'armement est un geste de l'UTILISATEUR —")
presse = FaussePresse("SELECT * FROM patients")
# « poste: true » ne vaut PLUS blanc-seing (un booléen écrit à la main dans
# la config donnait la frappe clavier sans une seule question). Les bancs qui
# exercent la mécanique déclarent donc leurs droits, comme le fait la GUI.
TOUT_PERMIS = {n: sp.ALLOW for n in sp.OUTILS}

s = sp.ServeurPoste(actifs=TOUT_PERMIS, filtrer_texte=lambda t: t, presse=presse)
s.demarrer()

cas("il démarre non armé", not s.arme)
ok, motif = s.appeler("saisir", {"texte": "bonjour"})
cas("sans cible désignée, RIEN n'est tapé", not ok, detail=motif)
cas("… et le motif dit d'armer", "armer" in motif, detail=motif)
egal("… rien n'est parti au clavier", frappes, [])

micro_dictee.fenetre_active = lambda: FausseCible(101, "AGIRH — saisie")
ok, motif = s.armer()
cas("l'utilisateur arme depuis l'application", ok, detail=motif)
cas("la cible est retenue", s.arme)

# ----------------------------------------------------------------------------
print("\n— La garde de fenêtre —")
ok, motif = s.appeler("saisir", {"texte": "12345"})
cas("sur la bonne fenêtre, la frappe passe", ok, detail=motif)
egal("… et le texte est celui demandé", frappes, ["12345"])

micro_dictee.fenetre_active = lambda: FausseCible(999, "Terminal")
frappes.clear()
ok, motif = s.appeler("saisir", {"texte": "rm -rf /"})
cas("la fenêtre a CHANGÉ ⇒ rien n'est tapé", not ok)
egal("… absolument rien", frappes, [])
cas("… et le motif nomme les deux fenêtres",
    "Terminal" in motif and "AGIRH" in motif, detail=motif)

micro_dictee.fenetre_active = lambda: None
ok, motif = s.appeler("saisir", {"texte": "x"})
cas("fenêtre introuvable ⇒ rien n'est tapé", not ok, detail=motif)
egal("… toujours rien", frappes, [])

micro_dictee.fenetre_active = lambda: FausseCible(101, "AGIRH — saisie")
ok, motif = s.appeler("saisir", {"texte": ""})
cas("un texte vide est refusé", not ok, detail=motif)
ok, motif = s.appeler("saisir", {"texte": "x" * (sp.BORNE_SAISIE + 1)})
cas("un texte trop long est refusé", not ok, detail=motif)

s.desarmer()
ok, _ = s.appeler("saisir", {"texte": "x"})
cas("désarmé, plus rien ne passe", not ok)
s.armer()

# ----------------------------------------------------------------------------
print("\n— Les combinaisons : ensemble fermé —")
envoyees = []
sp._frapper = lambda c: envoyees.append(c)

ok, motif = s.appeler("touches", {"combinaison": "ctrl+a"})
cas("une combinaison permise passe", ok, detail=motif)
egal("… et part", envoyees, ["ctrl+a"])

for interdite in ("alt+tab", "ctrl+alt+suppr", "win+r", "alt+f4"):
    envoyees.clear()
    ok, motif = s.appeler("touches", {"combinaison": interdite})
    cas(f"« {interdite} » est refusée", not ok, detail=motif)
    egal(f"… et rien n'est envoyé", envoyees, [])

envoyees.clear()
ok, motif = s.appeler("touches", {"combinaison": "ctrl+shift+p"})
cas("une combinaison NON prévue est refusée aussi", not ok, detail=motif)
egal("… ensemble fermé, pas liste noire", envoyees, [])

ok, _ = s.appeler("touches", {"combinaison": "CTRL + A"})
cas("la casse et les espaces ne contournent rien", ok)
ok, motif = s.appeler("touches", {"combinaison": "ALT-TAB"})
cas("… ni les tirets", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le cran de confidentialité, dans le sens montant —")
nu = sp.ServeurPoste(actifs=TOUT_PERMIS, presse=FaussePresse("Dupont Jean 12/03/1970"),
                     caviardage="imposer")
nu.demarrer()
ok, motif = nu.appeler("presse_papier_lire", {})
cas("filtre ABSENT ⇒ rien ne remonte", not ok, detail=motif)

bloque = sp.ServeurPoste(actifs=TOUT_PERMIS, caviardage="imposer", filtrer_texte=lambda t: None,
                         presse=FaussePresse("Dupont Jean"))
bloque.demarrer()
ok, motif = bloque.appeler("presse_papier_lire", {})
cas("filtre inapplicable ⇒ rien ne remonte", not ok, detail=motif)
cas("… et le contenu n'apparaît pas dans le motif",
    "Dupont" not in motif, detail=motif)

casse = sp.ServeurPoste(actifs=TOUT_PERMIS, caviardage="imposer", filtrer_texte=lambda t: 1 / 0,
                        presse=FaussePresse("Dupont Jean"))
casse.demarrer()
ok, motif = casse.appeler("presse_papier_lire", {})
cas("filtre qui lève ⇒ rien ne remonte", not ok)

filtre = sp.ServeurPoste(actifs=TOUT_PERMIS, caviardage="imposer",
                         filtrer_texte=lambda t: t.replace("Dupont", "[nom]"),
                         presse=FaussePresse("Dupont Jean"))
filtre.demarrer()
ok, contenu = filtre.appeler("presse_papier_lire", {})
cas("filtre appliqué ⇒ c'est la version CAVIARDÉE qui remonte",
    ok and "[nom]" in contenu and "Dupont" not in contenu, detail=contenu)

nu2 = sp.ServeurPoste(actifs=TOUT_PERMIS, caviardage="desactive", cran="off",
                      presse=FaussePresse("Dupont Jean 12/03/1970"))
nu2.demarrer()
ok, motif = nu2.appeler("presse_papier_lire", {})
cas("filtre ABSENT ⇒ rien ne remonte, MÊME caviardage désactivé", not ok,
    detail=motif)
cas("… (un filtre qu'on a oublié de brancher n'est pas un filtre éteint — "
    "c'est la règle du chemin image, le texte ne peut pas en avoir une autre)",
    "Dupont" not in motif, detail=motif)

vide = sp.ServeurPoste(actifs=TOUT_PERMIS, filtrer_texte=lambda t: t, presse=FaussePresse(""))
vide.demarrer()
ok, motif = vide.appeler("presse_papier_lire", {})
cas("un presse-papier vide se dit sans déranger le filtre", ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Livrer un contenu à l'utilisateur —")
ok, motif = s.appeler("presse_papier_ecrire", {"texte": "SELECT 1"})
cas("l'écriture passe", ok, detail=motif)
egal("… et dépose bien", presse.ecrits[-1], "SELECT 1")

# ----------------------------------------------------------------------------
print("\n— Trois états par outil —")
reglage = {"presse_papier_ecrire": "allow", "saisir": "ask",
           "presse_papier_lire": "deny"}
t3 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs=lambda: reglage)
t3.demarrer()
egal("« allow »", t3.etat("presse_papier_ecrire"), sp.ALLOW)
egal("« ask »", t3.etat("saisir"), sp.ASK)
egal("« deny »", t3.etat("presse_papier_lire"), sp.DENY)
egal("une clé ABSENTE vaut deny", t3.etat("touches"), sp.DENY)

ok, motif = t3.appeler("presse_papier_lire", {})
cas("un outil interdit est refusé", not ok)
cas("… en disant que c'est une INTERDICTION, pas une panne",
    "INTERDIT" in motif and "réessayer ne changera rien" in motif,
    detail=motif)
cas("… et en disant quoi faire", "demande-lui de l'activer" in motif)

# Le catalogue, lui, annonce TOUT — sinon activer un outil en cours de session
# resterait sans effet, le catalogue étant parti à l'ouverture.
noms_cat = {t["name"] for t in t3.outils()}
egal("tout le toolset est annoncé", len(noms_cat), 6)
desactive = next(t for t in t3.outils() if t["name"] == "presse_papier_lire")
cas("… mais l'outil fermé est signalé comme tel",
    "DÉSACTIVÉ" in desactive["description"])

print("\n— Demander, et « toujours autoriser » —")
demandes, memorises = [], []


def dialogue(nom, apercu):
    demandes.append((nom, apercu))
    return True


t4 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"saisir": "ask"}, demander=dialogue,
                     sur_toujours=memorises.append)
t4.demarrer()
micro_dictee.fenetre_active = lambda: FausseCible(101, "AGIRH — saisie")
t4.armer()
frappes.clear()
ok, motif = t4.appeler("saisir", {"texte": "abc"})
cas("accordé ⇒ la frappe a lieu", ok, detail=motif)
egal("… et l'utilisateur a vu ce qui allait être tapé",
     "abc" in demandes[-1][1], True)

t5 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"saisir": "ask"},
                     demander=lambda n, a: False)
t5.demarrer(); t5.armer()
frappes.clear()
ok, motif = t5.appeler("saisir", {"texte": "abc"})
cas("refusé ⇒ rien n'est tapé", not ok and not frappes, detail=motif)

t6 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"presse_papier_ecrire": "ask"},
                     demander=lambda n, a: "toujours",
                     sur_toujours=memorises.append)
t6.demarrer()
ok, _ = t6.appeler("presse_papier_ecrire", {"texte": "x"})
cas("« toujours » accorde", ok)
egal("… et se mémorise", memorises, ["presse_papier_ecrire"])

t7 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"saisir": "ask"})
t7.demarrer(); t7.armer()
ok, motif = t7.appeler("saisir", {"texte": "x"})
cas("« ask » SANS dialogue ⇒ refusé", not ok, detail=motif)

print("\n— Le dialogue ne doit pas voler le focus —")
# Le piège : le dialogue prend le focus, donc la fenêtre armée n'est plus au
# premier plan et la garde refuserait ce qui vient d'être approuvé.
focus = {"ou": 101}
micro_dictee.fenetre_active = lambda: FausseCible(focus["ou"], "F")


def dialogue_qui_vole(nom, apercu):
    focus["ou"] = 555            # la boîte passe devant
    return True


t8 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"saisir": "ask"}, demander=dialogue_qui_vole)
t8.demarrer()
focus["ou"] = 101
t8.armer()
import ctypes
rendus = []
# LE VRAI `windll` EST MIS DE CÔTÉ, pas seulement une de ses fonctions. Ce banc
# le remplace en entier pour éprouver la restitution du focus, et ne le
# rendait jamais : tout ce qui touchait à Windows PLUS BAS dans le fichier
# retombait alors sur la doublure et rendait « rien » en silence — donc des
# critères qui ne s'exécutaient pas tout en ayant l'air de passer.
try:
    _windll_vrai = ctypes.windll
except Exception:
    _windll_vrai = None
try:
    _vrai = ctypes.windll.user32.SetForegroundWindow
except Exception:
    _vrai = None


class FauxU32:
    def SetForegroundWindow(self, h):
        rendus.append(h)
        focus["ou"] = h          # le système rend le focus
        return 1


class FauxWindll:
    user32 = FauxU32()


ctypes.windll = FauxWindll()
frappes.clear()
ok, motif = t8.appeler("saisir", {"texte": "ok"})
cas("le focus est RENDU avant de taper", rendus == [101], detail=str(rendus))
cas("… et la frappe a bien lieu", ok and frappes == ["ok"], detail=motif)


class U32Impuissant:
    def SetForegroundWindow(self, h):
        return 0                 # le système refuse — focus non rendu


class WindllImpuissant:
    user32 = U32Impuissant()


ctypes.windll = WindllImpuissant()
focus["ou"] = 101
t9 = sp.ServeurPoste(filtrer_texte=lambda x: x, presse=presse,
                     actifs={"saisir": "ask"}, demander=dialogue_qui_vole)
t9.demarrer(); t9.armer()
frappes.clear()
ok, motif = t9.appeler("saisir", {"texte": "danger"})
cas("focus NON rendu ⇒ on refuse plutôt que de taper à l'aveugle", not ok)
egal("… absolument rien n'est tapé", frappes, [])
cas("… et le motif l'explique", "focus" in motif, detail=motif)

# WINDOWS REVIENT. Tout ce qui suit interroge le vrai poste.
if _windll_vrai is not None:
    ctypes.windll = _windll_vrai

print("\n— Serveur désactivé en cours de route —")
coupe = sp.ServeurPoste(actifs=TOUT_PERMIS, filtrer_texte=lambda t: t, presse=presse,
                        actif_si=lambda: False)
coupe.demarrer()
ok, motif = coupe.appeler("presse_papier_ecrire", {"texte": "x"})
cas("désactivé ⇒ tout appel est refusé", not ok, detail=motif)

ok, motif = s.appeler("outil_inexistant", {})
cas("un outil inconnu est refusé", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Deux axes : permission ET confidentialité —")
# « allow » ne veut PAS dire « brut » : le cran s'applique quand même.
a1 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="imposer",
                     filtrer_texte=lambda t: t.replace("Dupont", "[nom]"),
                     presse=FaussePresse("Dupont Jean"))
a1.demarrer()
ok, contenu = a1.appeler("presse_papier_lire", {})
cas("allow + imposer ⇒ caviardé SANS rien demander",
    ok and "[nom]" in contenu, detail=contenu)

# Le contenu traverse le filtre MÊME quand le caviardage est désactivé, et
# c'est le filtre qui décide de ce que « brut » veut dire. Court-circuiter le
# filtre sur ce seul réglage était le défaut : plus rien ne s'appliquait au
# contenu qui sort du poste, cran de l'application compris.
vus = []
# « desactive » A CHANGÉ DE SENS le 8 août 2026, et c'est un piège qu'il faut
# nommer : il voulait dire « pas de caviardage » (permissif) et veut désormais
# dire « ce genre ne remonte pas du tout » (le plus strict). Le mode qui
# transmet sans caviarder s'appelle maintenant « autoriser ».
a2 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="autoriser", cran="off",
                     filtrer_texte=lambda t, cav=False: (vus.append(cav), t)[1],
                     presse=FaussePresse("Dupont Jean"))
a2.demarrer()
ok, contenu = a2.appeler("presse_papier_lire", {})
egal("allow + desactive ⇒ le filtre est TOUT DE MÊME sollicité", vus, [False])
cas("… et c'est LUI qui honore « brut », pas un court-circuit",
    ok and contenu == "Dupont Jean", detail=contenu)

poses = []
a3 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="proposer", cran="off",
                     demander=lambda n, a: (poses.append(a), "brut")[1],
                     filtrer_texte=lambda t, cav=False: "[caviardé]" if cav else t,
                     presse=FaussePresse("Dupont Jean"))
a3.demarrer()
ok, contenu = a3.appeler("presse_papier_lire", {})
cas("allow + proposer ⇒ on pose la SEULE question qui reste", len(poses) == 1,
    detail=str(poses))
cas("… celle du caviardage, pas de la permission",
    "caviarder" in poses[0], detail=str(poses))
cas("… et « brut » est honoré", ok and contenu == "Dupont Jean", detail=contenu)

a4 = sp.ServeurPoste(actifs={"presse_papier_lire": "ask"},
                     caviardage="proposer",
                     demander=lambda n, a: "caviarder",
                     filtrer_texte=lambda t: "[caviardé]",
                     presse=FaussePresse("Dupont Jean"))
a4.demarrer()
ok, contenu = a4.appeler("presse_papier_lire", {})
cas("ask + « caviarder » ⇒ une seule question pour les deux axes",
    ok and contenu == "[caviardé]", detail=contenu)

# Un outil qui n'expose rien n'est pas concerné par le cran.
a5 = sp.ServeurPoste(actifs={"presse_papier_ecrire": "allow"},
                     caviardage="imposer", presse=presse)
a5.demarrer()
ok, _ = a5.appeler("presse_papier_ecrire", {"texte": "x"})
cas("écrire ne transmet rien ⇒ rien à caviarder", ok)

# ----------------------------------------------------------------------------
print("\n— Le cran de l'application est un PLANCHER —")
# Le défaut corrigé : le serveur lisait le seul réglage « caviardage » et
# ignorait le cran. Un poste réglé « sante » avec la case décochée envoyait
# donc un dossier patient EN CLAIR vers un modèle distant. La règle est celle
# de `micro_sources.caviardage_courant` — et ce serveur ne peut pas en avoir
# une autre : même presse-papier, même poste, même destinataire.
import micro_sources as _msrc
egal("la table des crans est celle de micro_sources, pas une copie",
     sp._crans_imposant(), tuple(_msrc.CRANS_IMPOSANT_CAVIARDAGE))

demandes_cran = []
c1 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="desactive", cran="sante",
                     demander=lambda n, a: (demandes_cran.append(a), True)[1],
                     filtrer_texte=lambda t, cav=False: "[nom] Jean" if cav else t,
                     presse=FaussePresse("Dupont Jean"))
c1.demarrer()
ok, contenu = c1.appeler("presse_papier_lire", {})
cas("cran « sante » + caviardage DÉSACTIVÉ ⇒ caviardé quand même",
    ok and "Dupont" not in contenu, detail=contenu)
egal("… et sans rien demander : un plancher ne se négocie pas",
     demandes_cran, [])
# Le cran relève à « confidentialiser », plus à « imposer » : poser la
# question laissait répondre « embarquer », donc le plancher n'était qu'une
# invitation à réfléchir.
egal("… le niveau en vigueur le dit", c1._niveau_caviardage(),
     msrc_mod.CONFIDENTIALISER)

c2 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="proposer", cran="sante",
                     demander=lambda n, a: "brut",
                     filtrer_texte=lambda t, cav=False: "[nom]" if cav else t,
                     presse=FaussePresse("Dupont Jean"))
c2.demarrer()
ok, contenu = c2.appeler("presse_papier_lire", {})
cas("… et « brut » n'est plus honoré à ce cran", ok and contenu == "[nom]",
    detail=contenu)

c3 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="autoriser", cran=lambda: 1 / 0,
                     presse=FaussePresse("Dupont Jean"))
egal("un cran illisible vaut le plus strict", c3._niveau_caviardage(),
     msrc_mod.CONFIDENTIALISER)

c4 = sp.ServeurPoste(actifs={"presse_papier_lire": "allow"},
                     caviardage="desactive", cran="off",
                     presse=FaussePresse("Dupont Jean"))
egal("hors des crans qui imposent, le réglage décide à nouveau",
     c4._niveau_caviardage(), "desactive")

# L'écran suit le même plancher — sinon il suffirait de faire une capture du
# dossier plutôt que de le copier.
vus_img = []
c5 = sp.ServeurPoste(actifs={"ecran_voir": "allow"}, caviardage="desactive",
                     cran="sante", capturer_ecran=lambda: "/tmp/e.png",
                     filtrer_image=lambda c, cav=False: (vus_img.append(cav),
                                                         c + ".ok")[1])
c5.demarrer()
ok, motif = c5.appeler("ecran_voir", {})
egal("l'écran suit le même plancher", vus_img, [True])

print("\n— L'écran —")
ecrans = []
e1 = sp.ServeurPoste(actifs={"ecran_voir": "allow"}, caviardage="imposer",
                     capturer_ecran=lambda: "/tmp/ecran.png",
                     filtrer_image=lambda c, cav=False: c + ".ok",
                     joindre_fichier=ecrans.append)
e1.demarrer()
ok, motif = e1.appeler("ecran_voir", {})
cas("l'écran part filtré", ok and ecrans == ["/tmp/ecran.png.ok"], detail=motif)

e2 = sp.ServeurPoste(actifs={"ecran_voir": "allow"},
                     capturer_ecran=lambda: "/tmp/e.png")
e2.demarrer()
ok, motif = e2.appeler("ecran_voir", {})
cas("filtre absent ⇒ aucune image", not ok, detail=motif)

e3 = sp.ServeurPoste(actifs={"ecran_voir": "allow"},
                     capturer_ecran=lambda: "/tmp/e.png",
                     filtrer_image=lambda c, cav=False: None)
e3.demarrer()
ok, motif = e3.appeler("ecran_voir", {})
cas("filtre inapplicable ⇒ aucune image", not ok, detail=motif)

e4 = sp.ServeurPoste(actifs={"ecran_voir": "deny"})
e4.demarrer()
ok, motif = e4.appeler("ecran_voir", {})
cas("« deny » sur l'écran ⇒ interdit", not ok and "INTERDIT" in motif)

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

# ---------------------------------------------------------------------------
print("\n— « poste: true » n'est pas un blanc-seing —")
# Un booléen écrit à la main dans la config veut dire « active ce serveur »,
# pas « accorde tout ». L'interpréter comme un ALLOW général donnait la frappe
# clavier et la lecture du presse-papier sans une seule question — l'exact
# contraire du réglage par outil que ce serveur existe pour offrir.
brut = sp.ServeurPoste(filtrer_texte=lambda t: t, presse=FaussePresse("x"),
                       actifs=True)
egal("ce qui est arbitrable DEMANDE", brut.etat("presse_papier_lire"), sp.ASK)
egal("… y compris la frappe au clavier", brut.etat("saisir"), sp.ASK)
egal("ce qui exécute est REFUSÉ", brut.etat("touches"), sp.DENY)
cas("aucun outil ne passe en « allow » tout seul",
    all(brut.etat(n) != sp.ALLOW for n in sp.OUTILS),
    detail=str({n: brut.etat(n) for n in sp.OUTILS}))
egal("un outil hors table est refusé", brut.etat("inconnu"), sp.DENY)

print("\n— Le risque DÉCLARÉ voyage avec l'outil —")
# Sans lui, le relais le redevinait par motifs anglais sur des noms français :
# « saisir » (taper au clavier) était classé lecture à cause de « info » dans
# « informé ». Un outil qui frappe au clavier passé pour une lecture, c'est la
# porte d'autorisation qui s'ouvre toute seule.
par_nom = {o["name"]: o for o in sp.outils()}
cas("chaque outil publie son risque",
    all("x-risque" in o for o in par_nom.values()))
egal("… et c'est bien celui déclaré", par_nom["saisir"]["x-risque"], "ecriture")
egal("… pas celui que devineraient les motifs",
    par_nom["touches"]["x-risque"], "execution")

print("\n— Le geste qui manquait : désigner la fenêtre —")
# `armer()` était écrit, éprouvé, documenté… et n'avait AUCUN appelant. Toute
# la chaîne côté serveur — garde de fenêtre, restitution du focus après le
# dialogue d'autorisation — attendait un geste que rien ne pouvait poser.
# `poste.saisir` refusait donc à tous les coups, sans que ce soit un bug
# visible : le refus était exact, c'est la cause qui était introuvable.
import inspect
import copilot_relais as crel
import micro_dictee as md
import voice_agent_gui as vag_p

for nom in ("_designer_fenetre", "_desarmer_fenetre", "_serveur_poste"):
    cas(f"l'interface porte « {nom} »", hasattr(vag_p.VoiceAgentGUI, nom))
src_des = inspect.getsource(vag_p.VoiceAgentGUI._designer_fenetre)
cas("… et il appelle bien l'armement",
    "armer(" in inspect.getsource(vag_p.VoiceAgentGUI._fenetre_choix))
# UNE LISTE, PAS « la fenêtre au premier plan » : cliquer le bouton met NOTRE
# fenêtre devant, donc armer sur l'active armerait sur nous-mêmes à tous coups.
cas("la désignation passe par une liste de fenêtres",
    "fenetres_visibles" in src_des)
cas("… et s'exclut elle-même", "VocalAgent" in src_des)
cas("le relais sait rendre un serveur branché",
    hasattr(crel.Relais, "serveur"))

# L'énumération : elle ne rend que du désignable. Sur une plateforme qui ne
# sait pas répondre, une liste vide — jamais une liste inventée.
fen = md.fenetres_visibles()
# NON VIDE, et c'est un critère à part entière : une liste vide ferait sauter
# en silence tout ce qui suit — le piège que ce banc vient justement de se
# tendre à lui-même en remplaçant `ctypes.windll` sans le rendre.
cas("l'énumération trouve des fenêtres sur ce poste", bool(fen),
    detail="liste vide — Windows est-il bien rendu au banc ?")
cas("l'énumération rend une liste", isinstance(fen, list))
cas("… dont chaque entrée porte un titre",
    all(f.titre.strip() for f in fen), detail=f"{len(fen)} fenêtre(s)")
cas("… et un handle exploitable",
    all(isinstance(f.handle, int) and f.handle for f in fen))
if fen:
    cas("… et l'exclusion par handle est honorée",
        all(f.handle != fen[0].handle
            for f in md.fenetres_visibles(exclure=[fen[0].handle])))

    sd = sp.ServeurPoste()
    cas("un poste neuf n'est pas armé", not sd.arme)
    ok, motif = sd.armer(fen[0])
    cas("armer sur une fenêtre choisie réussit", ok, detail=motif)
    cas("… et le poste se déclare armé", sd.arme)
    rendu = sd.desarmer()
    egal("désarmer rend le titre qu'on retire", rendu, str(fen[0]))
    cas("… et le poste ne l'est plus", not sd.arme)
    ok, motif = sd._verifier_cible()
    cas("… la garde redevient bloquante", not ok, detail=motif)

print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
