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
"""Acceptation de MCP/courriel — étape 17.

Deux outils de ce mod remontent de la donnée, comme le presse-papier. Le
troisième est d'une autre nature, et ce banc lui consacre l'essentiel de sa
place : **un courriel parti ne se rattrape pas**, il porte l'adresse de
l'utilisateur, et son destinataire n'a aucun moyen de savoir qu'une machine l'a
écrit. C'est le geste le plus lourd de conséquence de toute l'application.

Ce qui s'éprouve ici, hors ligne, sans toucher à aucune boîte :

  • **l'envoi n'est jamais mémorisable.** Un « Toujours autoriser » accorderait
    tous les envois à venir en en ayant lu un seul ;
  • **l'aperçu porte le message ENTIER.** C'est le seul outil de l'application
    où l'on ne tronque pas : on ne signe pas un extrait (§ 2.3) ;
  • **les adresses sont jugées AVANT la question.** Échouer après l'accord est
    le pire des deux mondes : l'utilisateur a approuvé, rien n'est parti, et il
    croit le contraire ;
  • **rien ne supprime, ne déplace ni ne marque.** Effacer est irréversible et
    invisible — une boîte qui se vide ne le montre nulle part ;
  • **un réglage absent se NOMME.** « Connexion refusée » sur un serveur vide
    envoie chercher la panne du côté du réseau.

Et le décodage, qui n'est pas un détail : un expéditeur affiché
« =?utf-8?B?…?= » dans un aperçu ne peut pas être approuvé en conscience.

    python tests/etape17_courriel.py
"""

import email as _email
import importlib.util
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import contrats as ct
from core import manifeste as mf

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


MUET = logging.getLogger("banc.courriel.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "MCP" / "courriel"


def charger():
    spec = importlib.util.spec_from_file_location(
        "_banc_mcp_courriel", DOSSIER / "mod.py",
        submodule_search_locations=[str(DOSSIER)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["_banc_mcp_courriel"] = module
    spec.loader.exec_module(module)
    return module


COMPLET = {"transport": "imap", "adresse": "moi@exemple.fr",
           "serveur_lecture": "imap.exemple.fr", "port_lecture": 993,
           "serveur_envoi": "smtp.exemple.fr", "port_envoi": 587,
           "borne_recents": 10, "dossier": "INBOX"}


class FauxHote(ct.Hote):
    def __init__(self, reglages=None, secrets=None):
        self._reglages = dict(reglages if reglages is not None else COMPLET)
        self._secrets = dict(secrets or {})
        self.demandes = []

    def reglage(self, cle, defaut=None):
        return self._reglages.get(cle, defaut)

    def secret(self, cle, motif=""):
        self.demandes.append((cle, motif))
        return self._secrets.get(cle)

    def ressource(self, cle): return None
    def capturer_ecran(self, ecrans=""): return None
    def montrer_zone(self, *a, **k): return False, ""
    def ecrire_presse(self, *a, **k): return False, ""
    def demander_autorisation(self, *a, **k): return ct.Reponse(accorde=True)
    def arbitrer(self, *a, **k): return None
    def demander_texte(self, *a, **k): return None
    def annoncer(self, *a, **k): pass
    def session_vivante(self): return True
    def confidentialiser(self, piece, motif=""): return piece
    def maj_options(self, *a, **k): pass
    def maj_parametre(self, *a, **k): pass
    def volatil(self): return RACINE
    def workspace(self): return RACINE
    def journal(self): return MUET
    def interrompu(self): return ""


class FausseBoite:
    def __init__(self, fiches=None):
        self._fiches = fiches or []
        self.demande = None

    def recents(self, combien):
        self.demande = combien
        return self._fiches[:combien]

    def lire(self, ident):
        return next((f for f in self._fiches if f["id"] == ident), None)


def monter(reglages=None, secrets=None, fiches=None):
    mod = charger()
    s = mod.Mod({}, FauxHote(reglages, secrets))
    if fiches is not None:
        boite = FausseBoite(fiches)
        s._boite = lambda: boite
        return mod, s, boite
    return mod, s, None


FICHES = [
    {"id": "12", "de": "Jérôme <j@x.fr>", "a": "moi@exemple.fr",
     "sujet": "Devis n°12", "date": "lun. 18 août",
     "corps": "Bonjour, voici le devis. NUMÉRO DE DOSSIER 4417."},
    {"id": "11", "de": "Paie <paie@x.fr>", "a": "moi@exemple.fr",
     "sujet": "Bulletin", "date": "dim. 17 août", "corps": "Ci-joint."},
]


# ============================================================================
print("— A. Le manifeste et le catalogue se répondent —")
# ============================================================================
m = mf.lire(DOSSIER / "manifeste.json")
cas("le manifeste est valide", m.valide, detail=str(m.erreurs))
mod = charger()
cas("la classe d'entrée est bien un ServiceMCP",
    issubclass(mod.Mod, ct.ServiceMCP))

declares = {d.cle for d in m.droits}
outils = [ct.normaliser_outil(dict(o))
          for o in mod.Mod({}, FauxHote()).outils()]
egal("trois outils", len(outils), 3)
employes = {d for o in outils for d in o["droits"]}
egal("aucun outil n'emploie un droit non déclaré", employes - declares, set())
egal("aucun droit déclaré ne dort", declares - employes, set())

envoi = next(o for o in outils if o["nom"] == "courriel_envoyer")
cas("ENVOYER n'est JAMAIS mémorisable — un blanc-seing accorderait tous les "
    "envois à venir en en ayant lu un seul", not envoi["memorisable"])
cas("… il EXIGE un aperçu", envoi["exige_apercu"])
egal("… sa portée est sortante", envoi["portee"], ct.SORTANTE)
egal("… et son risque est réseau, pas écriture", envoi["risque"], ct.RESEAU)

for o in outils:
    if o["genre_retour"] == ct.TEXTE:
        egal(f"« {o['nom']} » range ses pièces sous « courriel »",
             o.get("origine"), "courriel")

# ON NE SUPPRIME PAS, ON NE DÉPLACE PAS, ON NE MARQUE PAS. Trois verbes
# absents, et leur absence est une PROMESSE : effacer est irréversible et
# invisible — la boîte se vide sans que rien à l'écran ne le montre.
_src = "\n".join((DOSSIER / f).read_text(encoding="utf-8")
                 for f in ("mod.py", "boites.py"))
for verbe in ("STORE", "\\Deleted", "dele(", "delete", "move("):
    cas(f"aucune trace de « {verbe} » : ce mod lit et écrit, il n'élague pas",
        verbe not in _src)
egal("… et aucun outil ne porte un risque de destruction",
     [o["nom"] for o in outils if o["risque"] == ct.DESTRUCTION], [])

# ============================================================================
print()
print("— B. Un réglage absent se NOMME —")
# ============================================================================
_, s, _ = monter({})
for nom in ("courriels_recents", "courriel_lire", "courriel_envoyer"):
    e = s.evaluer(nom, {"id": "1", "a": "x@y.fr", "sujet": "s", "corps": "c"})
    cas(f"« {nom} » sans adresse réglée : refusé, et le motif NOMME le champ",
        e is not None and "adresse" in e.refus, detail=getattr(e, "refus", ""))

_, s, _ = monter(dict(COMPLET, serveur_envoi=""))
e = s.evaluer("courriel_envoyer", {"a": "x@y.fr", "sujet": "s", "corps": "c"})
cas("sans serveur d'envoi, l'envoi est refusé — et l'on dit que rien ne peut "
    "partir", "SMTP" in e.refus, detail=e.refus)
e = s.evaluer("courriels_recents", {})
egal("… mais la LECTURE, elle, n'en a pas besoin : deux protocoles, deux "
     "moitiés", e, None)

_, s, _ = monter(dict(COMPLET, serveur_lecture=""))
e = s.evaluer("courriels_recents", {})
cas("sans serveur de lecture, lire est refusé", "lecture" in e.refus,
    detail=e.refus)

_, s, _ = monter(dict(COMPLET, transport="graph", adresse="",
                      serveur_lecture="", serveur_envoi=""))
egal("en transport « graph », ni serveur ni adresse ne sont exigés : c'est un "
     "jeton qui ouvre, et il se demande au moment venu",
     s.evaluer("courriels_recents", {}), None)

# ============================================================================
print()
print("— C. L'ENVOI : ce qu'on approuve, on l'a lu en entier —")
# ============================================================================
_, s, _ = monter()
for cible, doit_refuser in (("pas une adresse", True), ("x@y", True),
                            ("a@b.fr, mauvais", True), ("", True),
                            ("   ", True), ("a@b.fr", False),
                            ("a@b.fr ; c@d.fr", False),
                            ("a@b.fr, c@d.fr", False)):
    e = s.evaluer("courriel_envoyer",
                  {"a": cible, "sujet": "s", "corps": "bonjour"})
    cas(f"destinataire « {cible or '(vide)'} » "
        + ("refusé AVANT la question" if doit_refuser else "accepté"),
        bool(e.refus) is doit_refuser, detail=repr(e.refus))

e = s.evaluer("courriel_envoyer", {"a": "a@b.fr", "sujet": "s", "corps": "  "})
cas("un message vide est refusé — on n'envoie pas du silence en son nom",
    bool(e.refus), detail=e.refus)

LONG = "Bonjour,\n" + ("Ceci est une phrase du message. " * 60) + "\nCordialement"
e = s.evaluer("courriel_envoyer",
              {"a": "a@b.fr, c@d.fr", "sujet": "Devis", "corps": LONG})
cas("l'aperçu porte le message ENTIER, sans troncature : c'est le seul outil "
    "où l'on ne coupe pas, parce qu'on ne signe pas un extrait",
    LONG in e.apercu and "[…]" not in e.apercu, detail=f"{len(e.apercu)} signes")
for attendu in ("a@b.fr", "c@d.fr", "moi@exemple.fr", "Devis"):
    cas(f"… et il montre « {attendu} »", attendu in e.apercu)

e = s.evaluer("courriel_envoyer", {"a": "a@b.fr", "sujet": "", "corps": "x"})
cas("un objet vide devient « (sans objet) » dans l'aperçu plutôt qu'un blanc "
    "qu'on ne remarque pas", "(sans objet)" in e.apercu, detail=e.apercu)

# LA GARDE SE REJUGE À L'EXÉCUTION : `evaluer()` est un avis, pas une garde.
r = s.appeler("courriel_envoyer", {"a": "zz", "sujet": "s", "corps": "x"})
cas("`appeler()` REJUGE les adresses", not r.ok and "mal formée" in r.motif,
    detail=r.motif)
egal("… et aucun secret n'a été demandé : rien n'a même été tenté",
     s.hote.demandes, [])

# ============================================================================
print()
print("— D. La donnée remonte en PIÈCE —")
# ============================================================================
_, s, boite = monter(fiches=FICHES)
r = s.appeler("courriels_recents", {})
cas("relever rend une pièce", r.ok and len(r.pieces) == 1, detail=str(r))
egal("… de genre texte, d'origine courriel",
     (r.pieces[0].genre, r.pieces[0].origine), (ct.TEXTE, "courriel"))
cas("… et le CONTENU n'est pas dans le compte rendu : `texte` dit combien, le "
    "sas voit le reste", "4417" not in (r.texte or ""), detail=r.texte)
cas("… la liste porte les identifiants, sans quoi « courriel_lire » n'a rien "
    "à viser", "[12]" in r.pieces[0].texte)

_, s, boite = monter(dict(COMPLET, borne_recents=2), fiches=FICHES)
s.appeler("courriels_recents", {"combien": 500})
egal("le réglage BORNE la demande du modèle — au-delà ce n'est plus une "
     "consultation, et l'on répondrait sans lire", boite.demande, 2)

_, s, _ = monter(fiches=FICHES)
r = s.appeler("courriel_lire", {"id": "12"})
cas("lire un message rend une pièce avec ses en-têtes",
    r.ok and "Devis n°12" in r.pieces[0].texte, detail=str(r.pieces[:1]))
r = s.appeler("courriel_lire", {"id": "999"})
cas("un identifiant inconnu n'est pas une panne, et le motif prévient que les "
    "identifiants POP3 bougent",
    not r.ok and "courriels_recents" in r.motif, detail=r.motif)

_, s, _ = monter(fiches=[])
r = s.appeler("courriels_recents", {})
cas("une boîte vide se dit, et ne joint rien", r.ok and not r.pieces,
    detail=r.texte)

r = mod.Mod({}, FauxHote()).appeler("courriel_effacer", {})
cas("un outil inconnu est refusé, avec son nom",
    not r.ok and "courriel_effacer" in r.motif, detail=r.motif)

# ============================================================================
print()
print("— E. Décoder, sinon l'aperçu est illisible —")
# ============================================================================
sys.path.insert(0, str(DOSSIER.parent))
_spec = importlib.util.spec_from_file_location("_banc_boites",
                                               DOSSIER / "boites.py")
bt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bt)

BRUT = (b"From: =?utf-8?B?SsOpcsO0bWU=?= <j@x.fr>\r\n"
        b"Subject: =?utf-8?Q?Devis_n=C2=B012?=\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b"<html><body><p>Bonjour</p><script>alert(1)</script>"
        b"<p>&amp; merci</p></body></html>")
f = bt._fiche(_email.message_from_bytes(BRUT), "1")
egal("l'expéditeur se décode — « =?utf-8?B?…?= » dans un aperçu ne peut pas "
     "être approuvé en conscience", f["de"], "Jérôme <j@x.fr>")
egal("l'objet aussi", f["sujet"], "Devis n°12")
cas("le HTML devient du texte", "Bonjour" in f["corps"] and "&" in f["corps"],
    detail=repr(f["corps"]))
cas("… et le script en est RETIRÉ, pas seulement dépouillé de ses chevrons",
    "alert" not in f["corps"], detail=repr(f["corps"]))

MULTI = (b"From: a@b.fr\r\nSubject: Deux formes\r\n"
         b'Content-Type: multipart/alternative; boundary="X"\r\n\r\n'
         b"--X\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
         b"<p>version HTML</p>\r\n"
         b"--X\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
         b"version texte\r\n--X--\r\n")
f = bt._fiche(_email.message_from_bytes(MULTI), "2")
cas("`text/plain` gagne sur le HTML même quand il vient APRÈS — préférer le "
    "HTML ferait lire des styles là où l'expéditeur a écrit trois phrases",
    "version texte" in f["corps"] and "HTML" not in f["corps"],
    detail=repr(f["corps"]))

JOINTE = (b"From: a@b.fr\r\nSubject: Avec piece\r\n"
          b'Content-Type: multipart/mixed; boundary="Y"\r\n\r\n'
          b"--Y\r\nContent-Type: text/plain\r\n\r\nle corps\r\n"
          b"--Y\r\nContent-Type: text/plain\r\n"
          b'Content-Disposition: attachment; filename="notes.txt"\r\n\r\n'
          b"le fichier\r\n--Y--\r\n")
f = bt._fiche(_email.message_from_bytes(JOINTE), "3")
cas("une pièce jointe n'est pas le corps", f["corps"].strip() == "le corps",
    detail=repr(f["corps"]))

f = bt._fiche(_email.message_from_bytes(b"From: a@b.fr\r\n\r\ncorps"), "4")
egal("un message sans objet en porte un lisible", f["sujet"], "(sans objet)")

_geant = (b"From: a@b.fr\r\nSubject: g\r\n\r\n" + b"z" * (bt.BORNE_CORPS + 5000))
f = bt._fiche(_email.message_from_bytes(_geant), "5")
egal("un corps géant se borne — une pièce jointe encodée noierait le tour",
     len(f["corps"]), bt.BORNE_CORPS)


# ============================================================================
print()
print("=" * 72)
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
