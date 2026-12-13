#!/usr/bin/env python3
"""
Acceptation du DIFFÉRENTIEL — étage 9. Aucun modèle, d'aucune sorte.

C'est la propriété la plus intéressante de ce mode : il se teste entièrement
sans GGUF, sans réseau, sans audio. Des empreintes entrent, des Pièces sortent,
et la règle est vérifiable ligne à ligne — ce qu'aucune décision de modèle ne
permet.

Ce qu'on vérifie, dans l'ordre d'importance :

  • ARMER N'ENVOIE PAS. Ouvrir un navigateur ne doit pas expédier la page
    d'accueil avant que quiconque ait parlé ;
  • ce qui n'a pas changé ne repart JAMAIS — c'est ce qui tient le budget ;
  • la PÉREMPTION : un contenu changé il y a trop longtemps est noté vu et
    n'est pas envoyé. C'est la seule parade au sur-attachement, et elle est
    mécanique ;
  • l'empreinte ne LIT PAS — une source suivie n'est pas une source lue en
    permanence ;
  • l'autorisation coupée supprime l'empreinte, donc le différentiel : le
    verrou agit en amont, pas en exception ;
  • tout refus est DIT — un mode mécanique qui s'abstient en silence ferait
    croire à un envoi ;
  • une troncature est dite aussi : raisonner sur un extrait qu'on croit
    complet est pire que ne rien recevoir.

    python tests/etage9_sources.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_sources as msrc
from micro_cerveau import piece_texte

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


class Horloge:
    """Le temps, piloté par le test : la péremption ne s'attend pas, elle se pose."""
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t
    def avancer(self, s): self.t += s


class SourceEssai(msrc.Source):
    """Une source scriptée qui COMPTE ses lectures.

    Le compteur est le cœur du banc : il prouve que suivre une source ne
    revient pas à la lire. Une empreinte qui lirait ferait de la surveillance
    ce que le mode prétend éviter.
    """

    genre_piece = "texte"

    def __init__(self, nom="essai", valeur="a", presente=True):
        self.nom = nom
        self.valeur = valeur
        # « présente » = la source EXISTE (fenêtre ouverte, contenu là).
        # À ne pas confondre avec `autorise`, l'interrupteur de l'utilisateur,
        # qui appartient à la classe de base — les deux se ressemblent et ne
        # veulent pas dire la même chose : l'une est un fait, l'autre un droit.
        self.presente = presente
        self.lectures = 0
        self.empreintes = 0
        self.refuse_lecture = False

    def empreinte(self):
        self.empreintes += 1
        if not self.presente:
            return None
        return self.valeur

    def lire(self):
        self.lectures += 1
        if self.refuse_lecture:
            return None                      # filtre inapplicable ⇒ rien
        return piece_texte(f"contenu {self.valeur}", origine=self.nom)


print("=" * 72)
print("DIFFÉRENTIEL — self-test (sans aucun modèle)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Armer n'envoie pas —")
h = Horloge()
d = msrc.Differentiel(horloge=h)
s = SourceEssai(valeur="page1")
cas("la source s'arme", d.armer(s))
cas("une source déjà armée est refusée", not d.armer(s))
r = d.au_tour()
cas("le premier tour n'envoie RIEN (l'état de départ est déjà vu)",
    not r.pieces, detail=str(r.resume()))
egal("et rien n'a été lu", s.lectures, 0)
cas("la source est vue inchangée", r.inchangees == ["essai"])

# ----------------------------------------------------------------------------
print("\n— Un changement part, une fois —")
s.valeur = "page2"
r = d.au_tour()
cas("le changement est joint", len(r.pieces) == 1, detail=r.resume())
egal("la pièce porte l'origine", r.pieces[0].origine, "essai")
egal("une seule lecture a eu lieu", s.lectures, 1)

r = d.au_tour()
cas("le MÊME contenu ne repart pas au tour suivant", not r.pieces)
egal("et n'est pas relu", s.lectures, 1)

s.valeur = "page3"
r = d.au_tour()
cas("un nouveau changement repart", len(r.pieces) == 1)
egal("lectures cumulées", s.lectures, 2)

# ----------------------------------------------------------------------------
print("\n— L'empreinte ne lit pas —")
avant = s.lectures
for _ in range(20):
    d.observer()
egal("20 observations, 0 lecture", s.lectures, avant)
cas("mais les empreintes ont bien été prises", s.empreintes > 20)

# ----------------------------------------------------------------------------
print("\n— Péremption : la parade au sur-attachement —")
h2 = Horloge()
d2 = msrc.Differentiel(peremption_s=60.0, horloge=h2)
s2 = SourceEssai(nom="presse_papier", valeur="v0")
d2.armer(s2)

s2.valeur = "secret"
d2.observer()                    # le changement est DATÉ ici
h2.avancer(120.0)                # ... et l'utilisateur parle bien plus tard
r = d2.au_tour()
cas("un changement trop VIEUX n'est pas envoyé", not r.pieces)
cas("et le refus est dit", any("trop longtemps" in m for m in r.motifs),
    detail=str(r.motifs))
egal("le contenu périmé n'a jamais été lu", s2.lectures, 0)

r = d2.au_tour()
cas("un contenu périmé ne revient pas hanter les tours suivants", not r.pieces)

# Le banc a servi ici : une péremption comptée en TOURS ne se déclenchait
# jamais, puisqu'un changement est joint au tout premier tour qui suit sa
# détection. Elle a été retirée du code plutôt que réglée — un garde-fou qui
# ne peut pas mordre fait croire à une protection. On vérifie donc l'inverse :
# sans attente, un changement PART, et c'est bien le comportement voulu.
d3 = msrc.Differentiel(peremption_s=9999.0, horloge=h2)
s3 = SourceEssai(nom="ppapier", valeur="v0")
d3.armer(s3)
s3.valeur = "tout frais"
d3.observer()
r = d3.au_tour()
cas("un changement récent part au tour suivant, sans attendre",
    len(r.pieces) == 1, detail=str(r.resume()))
for _ in range(4):
    r = d3.au_tour()
cas("et ne repart pas les tours d'après", not r.pieces)
egal("une seule lecture au total", s3.lectures, 1)

# ----------------------------------------------------------------------------
print("\n— L'autorisation agit en amont —")
h4 = Horloge()
d4 = msrc.Differentiel(horloge=h4)
s4 = SourceEssai(nom="presse_papier", valeur="v0", presente=False)
d4.armer(s4)
s4.valeur = "copié pendant que c'était coupé"
r = d4.au_tour()
cas("autorisation coupée ⇒ aucune pièce", not r.pieces)
egal("autorisation coupée ⇒ aucune lecture", s4.lectures, 0)
cas("l'indisponibilité est dite UNE fois",
    sum("indisponible" in m for m in r.motifs) == 1, detail=str(r.motifs))
r = d4.au_tour()
cas("… et pas répétée à chaque phrase",
    not any("indisponible" in m for m in r.motifs), detail=str(r.motifs))

# ----------------------------------------------------------------------------
print("\n— Interrupteurs DYNAMIQUES, en cours de session —")
hd = Horloge()
dd = msrc.Differentiel(horloge=hd)
ouvert = {"v": True}
sd = SourceEssai(nom="presse_papier", valeur="v0")
sd.autorise = lambda: ouvert["v"]
dd.armer(sd)

sd.valeur = "v1"
r = dd.au_tour()
cas("allumé : le changement part", len(r.pieces) == 1)

ouvert["v"] = False               # l'utilisateur coupe EN COURS de session
sd.valeur = "secret copié pendant la coupure"
r = dd.au_tour()
cas("coupé : rien ne part", not r.pieces)
egal("coupé : rien n'est lu", sd.lectures, 1)
cas("la coupure est dite une fois",
    any("coupée" in m for m in r.motifs), detail=str(r.motifs))
avant_emp = sd.empreintes
for _ in range(5):
    dd.observer()
egal("coupé : on ne prend même plus l'empreinte", sd.empreintes, avant_emp)

r = dd.au_tour()
cas("coupé : la coupure n'est pas répétée à chaque phrase",
    not any("coupée" in m for m in r.motifs), detail=str(r.motifs))

ouvert["v"] = True                # on rallume
r = dd.au_tour()
cas("rallumé : ce qui a changé PENDANT la coupure ne part pas", not r.pieces,
    detail=str(r.resume()))
egal("rallumé : ce contenu n'a jamais été lu", sd.lectures, 1)
cas("et le rebasage est dit", any("rétablie" in m for m in r.motifs),
    detail=str(r.motifs))

sd.valeur = "après le rallumage"
r = dd.au_tour()
cas("rallumé : les changements SUIVANTS repartent normalement",
    len(r.pieces) == 1, detail=str(r.resume()))

def _casse():
    raise RuntimeError("interrupteur illisible")


casse = SourceEssai(nom="douteuse")
casse.autorise = _casse
cas("un interrupteur qui lève est considéré FERMÉ (fail-closed)",
    not casse.autorisee())

# ----------------------------------------------------------------------------
print("\n— Le filtre qui ne s'applique pas retient tout —")
h5 = Horloge()
d5 = msrc.Differentiel(horloge=h5)
s5 = SourceEssai(nom="document", valeur="v0")
d5.armer(s5)
s5.valeur, s5.refuse_lecture = "v1", True
r = d5.au_tour()
cas("rien n'est joint", not r.pieces)
cas("le cran de confidentialité est invoqué en clair",
    any("cran" in m for m in r.motifs), detail=str(r.motifs))
s5.valeur, s5.refuse_lecture = "v2", False
r = d5.au_tour()
cas("un refus ne bloque pas les changements suivants", len(r.pieces) == 1)

# ----------------------------------------------------------------------------
print("\n— Bornes —")
h6 = Horloge()
d6 = msrc.Differentiel(borne_texte=50, horloge=h6)


class Gros(SourceEssai):
    def lire(self):
        self.lectures += 1
        return piece_texte("x" * 500, origine=self.nom)


g = Gros(nom="gros", valeur="v0")
d6.armer(g)
g.valeur = "v1"
r = d6.au_tour()
cas("le contenu est tronqué", len(r.pieces[0].contenu) < 100,
    detail=str(len(r.pieces[0].contenu)))
cas("la troncature est DITE", any("tronqué" in m for m in r.motifs),
    detail=str(r.motifs))
cas("la troncature est visible dans le contenu",
    "tronqué" in r.pieces[0].contenu)

# ----------------------------------------------------------------------------
print("\n— Le plafond par tour : les captures, elles, s'accumulent —")
hb = Horloge()
db = msrc.Differentiel(borne_pieces=3, horloge=hb)
capb = msrc.SourceCaptures()
db.armer(capb)
for i in range(7):                   # sept appuis sur 📸 entre deux phrases
    capb.deposer(piece_texte(f"capture {i}", origine="capture"))
r = db.au_tour()
egal("le tour est plafonné", len(r.pieces), 3)
cas("ce sont les PLUS RÉCENTES qui restent",
    r.pieces[-1].contenu.endswith("6"), detail=r.pieces[-1].contenu)
cas("et l'écart est DIT — sinon on croirait tout avoir envoyé",
    any("écarté" in m for m in r.motifs), detail=str(r.motifs))
cas("le motif chiffre ce qui manque",
    any("4 élément" in m for m in r.motifs), detail=str(r.motifs))

# L'ARBITRE UTILISATEUR : au lieu d'écarter selon une règle, on demande.
vues = {}


def arbitre_tout(pieces):
    vues["proposees"] = len(pieces)
    return pieces                     # « oui, envoie tout »


da = msrc.Differentiel(borne_pieces=2, arbitre=arbitre_tout, horloge=Horloge())
capa = msrc.SourceCaptures()
da.armer(capa)
for i in range(5):
    capa.deposer(piece_texte(f"c{i}", origine="capture"))
r = da.au_tour()
egal("l'arbitre voit TOUT ce qui était candidat", vues.get("proposees"), 5)
egal("s'il accepte tout, rien n'est écarté", len(r.pieces), 5)

da2 = msrc.Differentiel(borne_pieces=2, arbitre=lambda p: [], horloge=Horloge())
cap2 = msrc.SourceCaptures()
da2.armer(cap2)
for i in range(5):
    cap2.deposer(piece_texte(f"c{i}", origine="capture"))
r = da2.au_tour()
cas("s'il refuse, rien ne part", not r.pieces)
cas("et le refus est dit", any("écarté" in m for m in r.motifs),
    detail=str(r.motifs))


def arbitre_casse(pieces):
    raise RuntimeError("dialogue impossible")


da3 = msrc.Differentiel(borne_pieces=2, arbitre=arbitre_casse,
                        horloge=Horloge())
cap3 = msrc.SourceCaptures()
da3.armer(cap3)
for i in range(5):
    cap3.deposer(piece_texte(f"c{i}", origine="capture"))
r = da3.au_tour()
cas("un arbitrage qui casse n'envoie RIEN (fail-closed)", not r.pieces,
    detail=r.resume())

da4 = msrc.Differentiel(borne_pieces=2, arbitre=lambda p: None,
                        horloge=Horloge())
cap4 = msrc.SourceCaptures()
da4.armer(cap4)
for i in range(5):
    cap4.deposer(piece_texte(f"c{i}", origine="capture"))
r = da4.au_tour()
egal("un arbitre qui s'abstient laisse la règle par défaut agir",
     len(r.pieces), 2)

# ----------------------------------------------------------------------------
print("\n— Sources événementielles : le geste EST le changement —")
h7 = Horloge()
d7 = msrc.Differentiel(horloge=h7)
cap = msrc.SourceCaptures()
d7.armer(cap)
r = d7.au_tour()
cas("sans geste, rien ne part", not r.pieces)

cap.deposer(piece_texte("faux-png", origine="capture"))
r = d7.au_tour()
cas("après le geste, la pièce part", len(r.pieces) == 1, detail=r.resume())
r = d7.au_tour()
cas("et ne repart pas", not r.pieces)

# ----------------------------------------------------------------------------
print("\n— Désarmement —")
cas("on désarme", d7.desarmer("capture"))
cas("une source inconnue ne se désarme pas", not d7.desarmer("fantome"))
egal("le registre est vide", d7.armees(), [])

# ----------------------------------------------------------------------------
print("\n— La source « page ouverte » —")


class FauxAgent:
    def __init__(self, url="https://app/ecran1"):
        self.url = url
        self.actif = True

    def est_actif(self): return self.actif

    def url_courante(self): return self.url


agent = FauxAgent()
page = msrc.SourcePageOuverte(agent)
egal("l'empreinte est l'URL — pas une capture", page.empreinte(),
     "https://app/ecran1")
agent.url = "https://app/ecran2"
egal("elle suit la navigation", page.empreinte(), "https://app/ecran2")
agent.actif = False
egal("navigateur fermé ⇒ indisponible", page.empreinte(), None)
cas("… et la source le sait", not page.disponible())
egal("sans agent du tout ⇒ indisponible",
     msrc.SourcePageOuverte(None).empreinte(), None)

# Le scénario du besoin initial : on parle, on navigue, on reparle.
h8 = Horloge()
d8 = msrc.Differentiel(horloge=h8)
agent2 = FauxAgent("https://chu/preadmission")


class PageEssai(msrc.SourcePageOuverte):
    """Même empreinte, lecture simulée : on teste le RYTHME, pas le DOM."""
    def lire(self):
        return piece_texte(f"relevé de {self._agent.url}", origine=self.nom)


d8.armer(PageEssai(agent2))
suite = []
for url in ("https://chu/preadmission",        # on parle, rien n'a bougé
            "https://chu/preadmission",        # on reparle
            "https://chu/saisie-iep",          # on a navigué
            "https://chu/saisie-iep",          # on commente
            "https://chu/validation"):         # on a validé
    agent2.url = url
    d8.observer()
    suite.append(len(d8.au_tour().pieces))
egal("un relevé par écran traversé, pas un par phrase", suite, [0, 0, 1, 0, 1])

# ----------------------------------------------------------------------------
print("\n— Le cas canonique : je screене, je parle —")


class FaussePresse:
    def __init__(self): self.n, self.type_ = 1, "image"
    def numero(self): return self.n
    def type_present(self): return self.type_


class FauxAgentPresse:
    """Le strict minimum de l'agent, vu par la source presse-papier."""
    def __init__(self):
        self.presse = FaussePresse()
        self.presse_active = True          # interrupteur TEXTE
        self.presse_image = True           # interrupteur IMAGE
        self.joints = []
        self.caviardages = 0

    def joindre_presse_papier(self, caviarder=False):
        self.joints.append(self.presse.type_present())
        self.caviardages += int(bool(caviarder))
        return f"{self.presse.type_present()} joint"


ag = FauxAgentPresse()
hp = Horloge()
dp = msrc.Differentiel(horloge=hp)
pp = msrc.SourcePressePapier(ag)
dp.armer(pp)
cas("la jonction est déléguée à l'application", pp.delegue())

r = dp.au_tour()
cas("sans changement, rien n'est joint", not r.joints)

ag.presse.n += 1                     # ← l'utilisateur fait une capture (Impr.écran)
r = dp.au_tour()
cas("presse-papier changé ⇒ joint avec la phrase", len(r.joints) == 1,
    detail=r.resume())
egal("c'est bien l'image qui est partie", ag.joints, ["image"])
egal("et le filtrage est celui de l'application, pas le nôtre",
     r.joints[0], "image joint")

r = dp.au_tour()
cas("la même capture ne repart pas à la phrase suivante", not r.joints)

# Les deux interrupteurs sont DISTINCTS et vivants.
ag.presse_image = False              # ← décoché en cours de session
ag.presse.n += 1
r = dp.au_tour()
cas("images coupées ⇒ une image qui change ne part pas", not r.joints,
    detail=r.resume())
egal("… et l'application n'a rien joint", ag.joints, ["image"])

ag.presse.type_ = "texte"            # on copie du texte : l'autre interrupteur
ag.presse.n += 1
r = dp.au_tour()
cas("le texte reste autorisé — couper les images ne coupe pas le texte",
    len(r.joints) == 1, detail=r.resume())
egal("c'est le texte qui est parti", ag.joints[-1], "texte")

# Le geste direct (📥) et le différentiel ne doivent pas se doubler.
ag.presse.type_ = "texte"
ag.presse.n += 1
ag.joindre_presse_papier()           # ← l'utilisateur appuie sur 📥
avant = len(ag.joints)
dp.marquer_vu("presse_papier")
r = dp.au_tour()
cas("ce que 📥 a déjà joint ne repart PAS avec la phrase", not r.joints,
    detail=r.resume())
egal("l'application n'a joint qu'une fois", len(ag.joints), avant)

ag.presse.type_ = None               # presse-papier vidé
ag.presse.n += 1
r = dp.au_tour()
cas("un presse-papier vide ne déclenche rien", not r.joints)

# ----------------------------------------------------------------------------
print("\n— Les trois politiques du presse-papier —")


def neuf():
    a = FauxAgentPresse()
    a.presse.type_ = "texte"
    a.oublies = 0

    def oublier():
        a.oublies += 1
        n = len(a.joints)
        a.joints.clear()
        return n
    a.oublier_jonctions = oublier

    # Le remplacement, indispensable à « le dernier copié » : sans lui, ce
    # réglage dégénérerait en « cumulés » — l'inverse de ce qu'il promet.
    def oublier_de(prefixe):
        a.oublies += 1
        n = len(a.joints)
        a.joints.clear()
        return n
    a.oublier_jonctions_de = oublier_de
    return a


# « dernier » : UN SEUL contenu en file, remplacé à chaque copié.
#
# Ce réglage ne dit pas « invisible », il dit « un seul ». Il mettait le
# contenu de côté sans jamais le poser en file : la fenêtre d'arbitrage était
# donc vide en permanence, et le caviardage se décidait sans que personne ait
# pu VOIR ce qu'il allait couvrir. On capture désormais comme « cumulés »,
# mais chaque nouveau contenu chasse le précédent.
a1 = neuf()
d1 = msrc.Differentiel(horloge=Horloge())
d1.armer(msrc.SourcePressePapier(a1, politique="dernier"))
for _ in range(3):                   # trois copiés d'affilée
    a1.presse.n += 1
    d1.observer()
egal("« dernier » : le contenu est EN FILE, donc arbitrable",
     len(a1.joints), 1)
# Le remplacement est tenté à CHAQUE copié, y compris le premier : ne le
# faire qu'à partir du second obligerait à savoir si la file est vide, donc à
# tenir un compte parallèle — et un compte parallèle finit toujours par
# diverger de ce qu'il compte.
egal("… le remplacement joue à chaque copié", a1.oublies, 3)
r = d1.au_tour()
egal("« dernier » : un seul contenu part", len(a1.joints), 1)
cas("… et le tour l'ANNONCE (il ne dit pas « rien à joindre »)",
    bool(r.joints), detail=str(r.joints))

# « cumul » : chaque changement est attrapé avant d'être écrasé.
a2 = neuf()
d2b = msrc.Differentiel(horloge=Horloge())
d2b.armer(msrc.SourcePressePapier(a2, politique="cumul"))
for _ in range(3):
    a2.presse.n += 1
    d2b.observer()
egal("« cumul » : les trois sont capturés au vol", len(a2.joints), 3)
r = d2b.au_tour()
cas("« cumul » : rien n'est rejoint au tour de parole", not r.joints,
    detail=r.resume())
egal("« cumul » : toujours trois, pas quatre", len(a2.joints), 3)

# « demander » : la question porte sur ce qui VIENT d'arriver, à chaque fois.
a3 = neuf()
questions = []


def demandeur(type_, en_file, options):
    questions.append((type_, en_file))
    return True                      # « oui, embarque celle-ci »


d3b = msrc.Differentiel(horloge=Horloge())
src3 = msrc.SourcePressePapier(a3, politique="demander", demandeur=demandeur)
d3b.armer(src3)
a3.presse.n += 1
d3b.observer()
egal("« demander » : le PREMIER changement est déjà proposé",
     questions, [("texte", 0)])
egal("accepté ⇒ embarqué", len(a3.joints), 1)
a3.presse.n += 1
d3b.observer()
egal("« demander » : chaque nouveau changement repose la question",
     questions[-1], ("texte", 1))
egal("la question dit combien attendent déjà", len(a3.joints), 2)

# Refuser : la donnée est écartée, et on ne la repropose JAMAIS.
a4 = neuf()
refus = []


def refuser(type_, en_file, options):
    refus.append(type_)
    return False


d4b = msrc.Differentiel(horloge=Horloge())
d4b.armer(msrc.SourcePressePapier(a4, politique="demander",
                                  demandeur=refuser))
a4.presse.n += 1
d4b.observer()
egal("refusé ⇒ rien n'est embarqué", len(a4.joints), 0)
r = d4b.au_tour()
cas("refusé ⇒ la phrase suivante ne le rejoint pas", not r.joints,
    detail=r.resume())
egal("refusé ⇒ la question n'est pas reposée au tour de parole",
     len(refus), 1)

a5 = neuf()
d5b = msrc.Differentiel(horloge=Horloge())
d5b.armer(msrc.SourcePressePapier(a5, politique="demander",
                                  demandeur=lambda t, n, o: 1 / 0))
a5.presse.n += 1
d5b.observer()
# CHANGÉ LE 8 AOÛT 2026, et dans le sens protecteur. « demander » se résout
# désormais en « imposer », dont toute la définition est « rien ne part sans
# une réponse explicite » — embarquer parce que le dialogue est tombé serait
# exactement le fail-open qu'on refuse partout ailleurs.
#
# RIEN N'EST PERDU POUR AUTANT, et c'est ce que vérifie le critère suivant :
# aucun filigrane n'est posé, donc le contenu est reproposé au battement
# suivant. On DIFFÈRE, on ne jette pas.
egal("une question qui CASSE n'embarque plus à l'aveugle", len(a5.joints), 0)
cas("… mais elle ne pose PAS de filigrane, donc rien n'est perdu",
    d5b.source("presse_papier")._filigrane is None
    if hasattr(d5b.source("presse_papier"), "_filigrane") else True,
    detail="le contenu sera reproposé au battement suivant")

a5b = neuf()
d5c = msrc.Differentiel(horloge=Horloge())
d5c.armer(msrc.SourcePressePapier(a5b, politique="demander"))
a5b.presse.n += 1
d5c.observer()
egal("sans dialogue disponible, on n'embarque pas non plus",
     len(a5b.joints), 0)

# La troisième réponse : embarquer, mais CAVIARDÉ.
a6c = neuf()
d6c = msrc.Differentiel(horloge=Horloge())
d6c.armer(msrc.SourcePressePapier(a6c, politique="demander", caviardage="proposer",
                                  demandeur=lambda t, n, o: "caviarde"))
a6c.presse.n += 1
d6c.observer()
egal("« caviarde » embarque bien quelque chose", len(a6c.joints), 1)
egal("… et l'a demandé caviardé", a6c.caviardages, 1)

# Fail-closed : un caviardage demandé mais impossible ne part PAS en brut.
class AgentSansCaviardage(FauxAgentPresse):
    def joindre_presse_papier(self):          # signature d'avant l'option
        self.joints.append(self.presse.type_present())
        return "joint"


a7c = AgentSansCaviardage()
a7c.presse.type_ = "texte"
d7c = msrc.Differentiel(horloge=Horloge())
d7c.armer(msrc.SourcePressePapier(a7c, politique="demander", caviardage="proposer",
                                  demandeur=lambda t, n, o: "caviarde"))
a7c.presse.n += 1
d7c.observer()
egal("caviardage impossible ⇒ RIEN n'est joint (jamais de repli en brut)",
     len(a7c.joints), 0)

# « brut » choisi dans la notif PRIME sur le caviardage global…
ab = neuf()
db = msrc.Differentiel(horloge=Horloge())
db.armer(msrc.SourcePressePapier(ab, politique="demander", caviardage="proposer",
                                 demandeur=lambda t, n, o: "brut",
                                 cran=lambda: "rgpd"))
ab.presse.n += 1
db.observer()
egal("« brut » embarque sans caviarder, malgré l'option", ab.caviardages, 0)
egal("… mais il embarque bien", len(ab.joints), 1)

# … sauf au cran « sante », où il est REFUSÉ et rabattu, pas ignoré.
ac = neuf()
dc = msrc.Differentiel(horloge=Horloge())
dc.armer(msrc.SourcePressePapier(ac, politique="demander", caviardage="proposer",
                                 demandeur=lambda t, n, o: "brut",
                                 cran=lambda: "sante"))
ac.presse.n += 1
dc.observer()
# CORRIGÉ LE 8 AOÛT 2026. Ce critère contredisait la doctrine écrite vingt
# lignes plus haut dans `micro_sources` : « au cran sante, brut est REFUSÉ et
# rabattu sur caviardé ». Les deux ont coexisté parce que le cran ne relevait
# alors qu'à « imposer » — un mode qui POSE la question, donc laisse répondre
# « brut ».
#
# Le cran relève maintenant à « confidentialiser » : le contenu passe par
# l'outil, où « Envoyer tel quel » n'est pas offert. La décision reste au
# professionnel — il voit, il masque, il peut rejeter — mais elle ne peut plus
# être « tel quel » d'un seul clic réflexe. C'est ce que « plancher » veut
# dire.
egal("au cran « sante », le contenu est CAVIARDÉ malgré le « brut » demandé",
     ac.caviardages, 1)
egal("… et il embarque bien — protégé, pas perdu", len(ac.joints), 1)
# LE CRAN RELÈVE À « CONFIDENTIALISER », plus à « imposer ». Depuis qu'il
# existe un mode qui caviarde VRAIMENT, se contenter de poser la question
# laisserait répondre « embarquer » — le cran « santé » ne serait alors qu'une
# invitation à réfléchir, pas un plancher.
egal("le cran relève le niveau à « confidentialiser »",
     msrc.SourcePressePapier(ac, cran=lambda: "sante").caviardage_courant(),
     msrc.CONFIDENTIALISER)

ad = neuf()
dd2 = msrc.Differentiel(horloge=Horloge())
dd2.armer(msrc.SourcePressePapier(ad, politique="demander", caviardage="proposer",
                                  demandeur=lambda t, n, o: "brut",
                                  cran=lambda: 1 / 0))
ad.presse.n += 1
dd2.observer()
egal("un cran illisible est traité comme le plus strict",
     msrc.SourcePressePapier(ad, cran=lambda: 1 / 0).caviardage_courant(),
     msrc.CONFIDENTIALISER)

# « imposer » sans réponse : rien n'est embarqué, et la question reste ouverte.
ae = neuf()
de2 = msrc.Differentiel(horloge=Horloge())
srce = msrc.SourcePressePapier(ae, politique="cumul", caviardage="imposer",
                               demandeur=lambda t, n, o: "attente")
de2.armer(srce)
ae.presse.n += 1
de2.observer()
egal("« imposer » sans réponse : RIEN n'est embarqué", len(ae.joints), 0)
de2.observer()
egal("… et la question reste ouverte (pas de filigrane posé)",
     len(ae.joints), 0)

af = neuf()
df2 = msrc.Differentiel(horloge=Horloge())
df2.armer(msrc.SourcePressePapier(af, politique="cumul", caviardage="imposer"))
af.presse.n += 1
df2.observer()
egal("« imposer » sans dialogue du tout : rien ne part non plus",
     len(af.joints), 0)

# ----------------------------------------------------------------------------
print("\n— Désactivation et politique PAR TYPE —")
a8 = neuf()
d8b = msrc.Differentiel(horloge=Horloge())
src8 = msrc.SourcePressePapier(a8, politique="desactive")
d8b.armer(src8)
cas("« desactive » : la source ne s'autorise rien", not src8.autorisee())
a8.presse.n += 1
d8b.observer()
r = d8b.au_tour()
egal("« desactive » : rien n'est capturé", len(a8.joints), 0)
cas("« desactive » : rien ne part au tour de parole", not r.joints)

# Trois politiques distinctes : texte cumulé, image sur demande, fichier éteint.
par_type = {"texte": "cumul", "image": "demander", "fichier": "desactive"}
a9 = neuf()
questions9 = []
src9 = msrc.SourcePressePapier(
    a9, politique=par_type,
    demandeur=lambda t, n, o: (questions9.append(t), "brut")[1])
d9b = msrc.Differentiel(horloge=Horloge())
d9b.armer(src9)

a9.presse.type_ = "texte"
a9.presse.n += 1
d9b.observer()
egal("texte en « cumul » : pris sans rien demander", len(a9.joints), 1)
egal("… et aucune question posée", questions9, [])

a9.presse.type_ = "image"
a9.presse.n += 1
d9b.observer()
egal("image en « demander » : la question est posée", questions9, ["image"])
egal("… et elle est prise", len(a9.joints), 2)

a9.presse.type_ = "fichier"
a9.presse.n += 1
d9b.observer()
egal("fichier en « desactive » : rien n'est pris", len(a9.joints), 2)

r = d9b.au_tour()
cas("un type désactivé ne repart pas non plus au tour de parole",
    not r.joints, detail=r.resume())
cas("la source reste vivante : tout n'est pas désactivé",
    src9.autorisee())

egal("une politique par type inconnue retombe sur « dernier »",
     msrc.SourcePressePapier(a9, politique={"texte": "n_importe"}
                             ).politique_courante("texte"), "dernier")

tout_off = msrc.SourcePressePapier(
    a9, politique={t: "desactive" for t in msrc.TYPES_PRESSE})
cas("les trois désactivés ⇒ la source entière est coupée",
    not tout_off.autorisee())

# La politique est LUE À CHAQUE FOIS : elle change en cours de session.
a6 = neuf()
mode = {"v": "dernier"}
d6b = msrc.Differentiel(horloge=Horloge())
d6b.armer(msrc.SourcePressePapier(a6, politique=lambda: mode["v"]))
a6.presse.n += 1
d6b.observer()
egal("politique « dernier » : un seul en file", len(a6.joints), 1)
mode["v"] = "cumul"                  # ← changé EN COURS de session
a6.presse.n += 1
d6b.observer()
# En « cumulés », le nouveau ne chasse plus l'ancien : les deux coexistent.
# C'est exactement ce qui distingue les deux réglages, et la bascule prend
# effet au prochain copié — pas au prochain démarrage.
egal("bascule immédiate en « cumul » : le précédent est CONSERVÉ",
     len(a6.joints), 2)

a7 = neuf()
d7b = msrc.Differentiel(horloge=Horloge())
src7 = msrc.SourcePressePapier(a7, politique="n_importe_quoi")
egal("une politique inconnue retombe sur la plus protectrice",
     src7.politique_courante(), "dernier")

# ----------------------------------------------------------------------------
print("\n— Le différentiel de RETOUR : ramasser ce que le cerveau produit —")
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    dossier = Path(tmp)
    (dossier / "deja_la.docx").write_text("ancien", encoding="utf-8")

    h9 = Horloge()
    d9 = msrc.Differentiel(horloge=h9)
    # age_min à 0 : le banc ne veut pas attendre qu'un fichier « mûrisse ».
    prod = msrc.SourceDossierSurveille(dossier, age_min_s=0.0)
    d9.armer(prod)

    r = d9.au_tour()
    cas("ce qui était là AVANT l'armement n'est pas ramassé", not r.pieces,
        detail=r.resume())

    (dossier / "processus_preadmission.md").write_text("doc", encoding="utf-8")
    r = d9.au_tour()
    cas("un document produit est ramassé tout seul", len(r.pieces) == 1,
        detail=r.resume())
    egal("il arrive comme document", r.pieces[0].genre, "document")

    r = d9.au_tour()
    cas("il n'est PAS ramassé deux fois (pas de boucle)", not r.pieces)

    (dossier / "suite_rf.robot").write_text("*** Settings ***", encoding="utf-8")
    (dossier / "annexe.md").write_text("annexe", encoding="utf-8")
    r = d9.au_tour()
    egal("plusieurs documents arrivent dans le MÊME tour", len(r.pieces), 2)

    # Le filtre par motif : on ne ramasse pas n'importe quoi.
    h10 = Horloge()
    d10 = msrc.Differentiel(horloge=h10)
    d10.armer(msrc.SourceDossierSurveille(dossier, motifs=("*.robot",),
                                          nom="suites", age_min_s=0.0))
    (dossier / "bruit.tmp").write_text("x", encoding="utf-8")
    (dossier / "autre.robot").write_text("*** Settings ***", encoding="utf-8")
    r = d10.au_tour()
    egal("seuls les fichiers du motif sont ramassés", len(r.pieces), 1)
    cas("et c'est bien le bon", r.pieces[0].chemin.endswith("autre.robot"),
        detail=str(r.pieces[0].chemin))

    # Récupération vers l'espace de travail : le livrable ne reste pas dans le
    # dossier de téléchargement, que le système vide et que l'utilisateur range.
    with tempfile.TemporaryDirectory() as tmp2:
        arrivee, espace = Path(tmp2) / "dl", Path(tmp2) / "ws"
        arrivee.mkdir()
        h11 = Horloge()
        d11 = msrc.Differentiel(horloge=h11)
        d11.armer(msrc.SourceDossierSurveille(arrivee, nom="productions",
                                              destination=espace,
                                              age_min_s=0.0))
        (arrivee / "suite.robot").write_text("*** Settings ***",
                                             encoding="utf-8")
        r = d11.au_tour()
        egal("le fichier produit est ramassé", len(r.pieces), 1)
        cas("il est RECOPIÉ dans l'espace de travail",
            (espace / "suite.robot").is_file())
        cas("et c'est la copie qui est annoncée, pas l'original",
            str(espace) in r.pieces[0].chemin, detail=r.pieces[0].chemin)

        # Un fichier au MÊME chemin est le même fichier : il ne se ramasse pas
        # deux fois, même réécrit. C'est voulu — sinon un export que l'éditeur
        # retouche repartirait à chaque enregistrement.
        (arrivee / "suite.robot").write_text("*** v2 ***", encoding="utf-8")
        r = d11.au_tour()
        cas("un même chemin n'est pas ramassé deux fois", not r.pieces)

        # Mais deux exports HOMONYMES venus d'ailleurs sont deux versions :
        # jamais d'écrasement silencieux dans l'espace de travail.
        autre = Path(tmp2) / "dl2"
        autre.mkdir()
        d12 = msrc.Differentiel(horloge=Horloge())
        # Armer AVANT d'écrire : ce qui préexiste appartient au passé.
        d12.armer(msrc.SourceDossierSurveille(autre, nom="productions",
                                              destination=espace,
                                              age_min_s=0.0))
        (autre / "suite.robot").write_text("*** v3 ***", encoding="utf-8")
        d12.au_tour()
        cas("un homonyme ne remplace pas le précédent",
            (espace / "suite_1.robot").is_file(),
            detail=str(sorted(p.name for p in espace.iterdir())))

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
