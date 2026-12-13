#!/usr/bin/env python3
"""
Acceptation du SERVEUR MCP COURRIEL — étage 24.

Une boîte professionnelle de CHU est le contenu le plus dense de tout ce que
cet ensemble manipule. Ce banc éprouve les trois règles qui en découlent :

  • TOUT CE QUI SORT TRAVERSE LE FILTRE — absent, inapplicable ou qui lève,
    rien ne part ;
  • AUCUN ENVOI — le serveur rédige des brouillons, jamais n'expédie ;
  • RIEN NE SE DÉTRUIT — ni suppression, ni déplacement, ni « marquer comme
    lu ».

Aucun serveur de courrier n'est contacté : les dos techniques sont doublés.
Ce qu'on éprouve, ce sont les DÉCISIONS.

    python tests/etage24_mcp_courriel.py
"""

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import courriel as cour
import copilot_relais as crel
import serveur_courriel as sc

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


REGLAGES = cour.normaliser({"adresse": "jean@chu-orleans.fr"})


class FausseSession:
    """Un jeton toujours valable — ce n'est pas ça qu'on éprouve ici."""

    def __init__(self, reglages=REGLAGES, jeton="jeton"):
        self.reglages = reglages
        self._j = jeton
        self.oublis = 0

    def jeton(self):
        return (self._j, "connecté") if self._j else (None, "renoncé")

    def oublier(self):
        self.oublis += 1


class FauxClient:
    """Le dos Graph, doublé. Enregistre TOUT ce qu'on lui demande."""

    def __init__(self):
        self.appels = []

    def dossiers(self):
        self.appels.append(("dossiers", {}))
        return [{"nom": "Boîte de réception", "non_lus": 3},
                {"nom": "Dupont — dossier", "non_lus": 0}]

    def lister(self, dossier, non_lus, nombre):
        self.appels.append(("lister", {"dossier": dossier, "non_lus": non_lus,
                                       "nombre": nombre}))
        return [{"id": "AAA", "sujet": "Congés de M. Dupont",
                 "de": "drh@chu-orleans.fr", "date": "2026-08-07 09:12",
                 "lu": False, "pieces": True, "apercu": "Bonjour, ci-joint…"}]

    def chercher(self, **kw):
        self.appels.append(("chercher", kw))
        return []

    def lire(self, ident):
        self.appels.append(("lire", {"id": ident}))
        if ident != "AAA":
            return None
        return {"de": "drh@chu-orleans.fr", "a": "jean@chu-orleans.fr",
                "date": "2026-08-07", "sujet": "Congés",
                "corps": "Le dossier de M. Dupont, né le 12/03/1970."}

    def brouillons(self, nombre):
        self.appels.append(("brouillons", {"nombre": nombre}))
        return []

    def creer_brouillon(self, dest, copie, sujet, corps, repondre_a):
        self.appels.append(("creer", {"dest": dest, "copie": copie,
                                      "sujet": sujet, "corps": corps,
                                      "repondre_a": repondre_a}))
        return "BROUILLON-1"

    def modifier_brouillon(self, ident, champs):
        self.appels.append(("modifier", {"id": ident, "champs": dict(champs)}))
        return True


def serveur(actifs=True, filtre=lambda t, caviarder=False: t,
            demander=None, session=None, client=True, **kw):
    s = sc.ServeurCourriel(session=session or FausseSession(),
                           filtrer_texte=filtre, actifs=actifs,
                           demander=demander, **kw)
    s.demarrer()
    if client:
        faux = FauxClient()
        s._acces = lambda: (faux, "connecté")
        s.faux = faux
    return s


TOUT = {o: "allow" for o in sc.OUTILS}

print("=" * 72)
print("SERVEUR MCP COURRIEL — self-test (aucun serveur contacté)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le toolset —")
noms = {o["name"] for o in sc.outils()}
egal("sept outils", len(noms), 7)
cas("aucun outil n'envoie de courriel",
    not any("envoy" in n or "send" in n or "expedi" in n for n in noms),
    detail=str(sorted(noms)))
cas("… ni ne supprime, déplace ou marque",
    not any(m in n for n in noms
            for m in ("supprim", "delete", "deplac", "marqu", "lu_")),
    detail=str(sorted(noms)))
cas("chaque outil publie son risque DÉCLARÉ",
    all("x-risque" in o for o in sc.outils()))
egal("créer un brouillon est une ÉCRITURE",
     {o["name"]: o["x-risque"] for o in sc.outils()}["brouillon_creer"],
     "ecriture")
egal("lire un message est une LECTURE",
     {o["name"]: o["x-risque"] for o in sc.outils()}["courriel_lire"],
     "lecture")
cas("aucun argument n'est requis (sinon le modèle en invente)",
    all(o["inputSchema"]["required"] == [] for o in sc.outils()))
cas("les descriptions d'écriture DISENT que rien n'est envoyé",
    all("PAS envoyé" in o["description"] or "n'est PAS envoyé" in
        o["description"] or "sans envoi" in o["description"].lower()
        for o in sc.outils() if o["x-risque"] == "ecriture"))

# ----------------------------------------------------------------------------
print("\n— La porte : l'omission vaut refus —")
egal("un serveur sans réglage retombe sur le risque déclaré",
     serveur(actifs=True).etat("courriel_lire"), sc.ASK)
egal("… y compris pour l'écriture",
     serveur(actifs=True).etat("brouillon_creer"), sc.ASK)
egal("un outil absent du dictionnaire est REFUSÉ",
     serveur(actifs={"boite_lister": "allow"}).etat("courriel_lire"), sc.DENY)
egal("un réglage illisible ferme tout",
     serveur(actifs=lambda: 1 / 0).etat("boite_lister"), sc.DENY)
egal("un droit inconnu vaut refus",
     serveur(actifs={"boite_lister": "peut-être"}).etat("boite_lister"),
     sc.DENY)
ok, motif = serveur(actifs={"courriel_lire": "deny"}).appeler("courriel_lire",
                                                              {"id": "AAA"})
cas("un outil interdit dit que c'est une INTERDICTION, pas une panne",
    not ok and "INTERDIT" in motif, detail=motif)
cas("… et que réessayer ne changera rien", "réessayer" in motif, detail=motif)
ok, motif = serveur(actifs=TOUT).appeler("inconnu", {})
cas("un outil hors table n'existe pas", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— TOUT CE QUI SORT TRAVERSE LE FILTRE —")
# La doctrine du projet, appliquée au contenu le plus dense qu'il manipule.
s = serveur(actifs=TOUT, filtre=None)
ok, motif = s.appeler("boite_lister", {})
cas("sans filtre branché, RIEN ne sort", not ok, detail=motif)
cas("… et le motif le dit", "filtre" in motif, detail=motif)
# Le refus tombe AVANT le dialogue : inutile d'obtenir un accord pour ne rien
# pouvoir en faire.
demandes = []
s = serveur(actifs={"boite_lister": "ask"}, filtre=None,
            demander=lambda n, a: demandes.append((n, a)) or True)
s.appeler("boite_lister", {})
egal("… sans même déranger l'utilisateur", demandes, [])


def filtre_en_panne(texte, caviarder=False):
    raise RuntimeError("le filtre est cassé")


s = serveur(actifs=TOUT, filtre=filtre_en_panne)
ok, motif = s.appeler("courriel_lire", {"id": "AAA"})
cas("un filtre qui LÈVE ne laisse rien passer", not ok, detail=motif)
s = serveur(actifs=TOUT, filtre=lambda t, caviarder=False: None)
ok, motif = s.appeler("courriel_lire", {"id": "AAA"})
cas("un filtre INAPPLICABLE ne laisse rien passer", not ok, detail=motif)

vus = []
s = serveur(actifs=TOUT, filtre=lambda t, caviarder=False: vus.append(t) or "[filtré]")
ok, sortie = s.appeler("courriel_lire", {"id": "AAA"})
cas("le corps du message passe par le filtre", ok and vus, detail=sortie)
cas("… et c'est le texte FILTRÉ qui sort", sortie == "[filtré]", detail=sortie)
cas("… l'original ne fuit pas", "Dupont" not in sortie, detail=sortie)
vus.clear()
s = serveur(actifs=TOUT, filtre=lambda t, caviarder=False: vus.append(t) or "[f]")
s.appeler("dossiers_lister", {})
cas("les NOMS DE DOSSIERS passent aussi par le filtre", vus,
    detail="« Dupont — dossier » est une donnée personnelle")

# ----------------------------------------------------------------------------
print("\n— Les critères voyagent jusqu'à l'autorisation —")
# Accorder « les messages de la DRH depuis lundi » n'est pas accorder « tout ».
apercus = []
s = serveur(actifs={"courriel_chercher": "ask"},
            demander=lambda n, a: apercus.append(a) or True)
s.appeler("courriel_chercher", {"expediteur": "drh@chu-orleans.fr",
                                "depuis": "2026-08-03"})
cas("l'expéditeur demandé est montré",
    apercus and "drh@chu-orleans.fr" in apercus[0], detail=str(apercus))
cas("… et la période aussi", apercus and "2026-08-03" in apercus[0],
    detail=str(apercus))
apercus.clear()
s = serveur(actifs={"courriel_chercher": "ask"},
            demander=lambda n, a: apercus.append(a) or True)
s.appeler("courriel_chercher", {})
cas("une recherche SANS critère est annoncée comme telle",
    apercus and "toute la boîte" in apercus[0], detail=str(apercus))

s = serveur(actifs={"courriel_lire": "ask"}, demander=lambda n, a: False)
ok, motif = s.appeler("courriel_lire", {"id": "AAA"})
cas("un refus de l'utilisateur refuse", not ok, detail=motif)
s = serveur(actifs={"courriel_lire": "ask"}, demander=None)
ok, motif = s.appeler("courriel_lire", {"id": "AAA"})
cas("sans personne pour accorder, on refuse", not ok, detail=motif)
s = serveur(actifs={"courriel_lire": "ask"},
            demander=lambda n, a: 1 / 0)
ok, motif = s.appeler("courriel_lire", {"id": "AAA"})
cas("un dialogue EN PANNE refuse, il n'accorde pas", not ok, detail=motif)

memos = []
s = serveur(actifs={"boite_lister": "ask"},
            demander=lambda n, a: "toujours",
            sur_toujours=memos.append)
ok, _ = s.appeler("boite_lister", {})
cas("« toujours » est mémorisé", ok and memos == ["boite_lister"],
    detail=str(memos))

# ----------------------------------------------------------------------------
print("\n— Le caviardage, et son PLANCHER —")
caviardages = []
s = serveur(actifs={"courriel_lire": "ask"},
            filtre=lambda t, caviarder=False: caviardages.append(caviarder) or "x",
            demander=lambda n, a: "caviarder")
s.appeler("courriel_lire", {"id": "AAA"})
egal("répondre « caviarder » caviarde", caviardages, [True])
caviardages.clear()
s = serveur(actifs={"courriel_lire": "allow"},
            filtre=lambda t, caviarder=False: caviardages.append(caviarder) or "x",
            caviardage="desactive", cran=lambda: "sante")
s.appeler("courriel_lire", {"id": "AAA"})
egal("le cran « santé » impose le caviardage malgré « désactivé »",
     caviardages, [True])
caviardages.clear()
s = serveur(actifs={"courriel_lire": "allow"},
            filtre=lambda t, caviarder=False: caviardages.append(caviarder) or "x",
            caviardage="desactive", cran=lambda: 1 / 0)
s.appeler("courriel_lire", {"id": "AAA"})
egal("un cran ILLISIBLE ne relâche rien", caviardages, [True])

# ----------------------------------------------------------------------------
print("\n— Les brouillons : on rédige, on n'envoie pas —")
s = serveur(actifs=TOUT)
ok, motif = s.appeler("brouillon_creer",
                      {"destinataires": "a@chu.fr, b@chu.fr",
                       "sujet": "Congés", "corps": "Bonjour,"})
cas("un brouillon se crée", ok, detail=motif)
cas("… et le compte rendu RAPPELLE qu'il n'est pas envoyé",
    "PAS ENVOYÉ" in motif, detail=motif)
egal("… avec les deux destinataires",
     s.faux.appels[-1][1]["dest"], ["a@chu.fr", "b@chu.fr"])
ok, motif = s.appeler("brouillon_creer", {"destinataires": "a@chu.fr",
                                          "corps": "   "})
cas("un brouillon vide est refusé", not ok, detail=motif)
ok, motif = s.appeler("brouillon_creer", {"corps": "Bonjour"})
cas("un brouillon sans destinataire ni réponse est refusé", not ok,
    detail=motif)
s = serveur(actifs=TOUT)
ok, motif = s.appeler("brouillon_creer", {"corps": "ok", "repondre_a": "AAA"})
cas("… sauf si c'est une réponse à un message", ok, detail=motif)
s = serveur(actifs=TOUT)
ok, motif = s.appeler("brouillon_creer",
                      {"destinataires": ",".join(f"x{i}@chu.fr"
                                                 for i in range(50)),
                       "corps": "ok"})
egal("le nombre de destinataires est BORNÉ",
     len(s.faux.appels[-1][1]["dest"]), sc.DESTINATAIRES_MAX)
ok, motif = s.appeler("brouillon_modifier", {"id": "B1"})
cas("modifier sans rien à changer est refusé", not ok, detail=motif)
ok, motif = s.appeler("brouillon_modifier", {"sujet": "Hop"})
cas("modifier sans identifiant est refusé", not ok, detail=motif)
s = serveur(actifs=TOUT)
ok, motif = s.appeler("brouillon_modifier", {"id": "B1", "corps": "Nouveau"})
cas("modifier un brouillon marche", ok, detail=motif)
cas("… et rappelle encore que rien n'est envoyé",
    "PAS envoyé" in motif, detail=motif)
egal("… en ne touchant QUE le champ donné",
     list(s.faux.appels[-1][1]["champs"]), ["corps"])

# Le dos technique lui-même ne peut pas envoyer.
src_client = inspect.getsource(sc._ClientGraph)
cas("le client Graph n'appelle jamais « send »",
    "/send" not in src_client and "sendMail" not in src_client)
cas("… ni ne supprime ou déplace",
    "delete(" not in src_client and "/move" not in src_client)
cas("… ni ne marque comme lu", "isRead\":" not in src_client
    and "'isRead'" not in src_client)

# ----------------------------------------------------------------------------
print("\n— Les bornes et les dates —")
egal("un nombre absurde est ramené au maximum",
     sc._borner(9999), sc.NOMBRE_MAX)
egal("… et un nombre nul au minimum", sc._borner(0), 1)
egal("… un nombre illisible vaut le défaut",
     sc._borner("beaucoup"), sc.NOMBRE_DEFAUT)
egal("une date valide passe", sc._date_iso("2026-08-07"), "2026-08-07")
egal("une date fausse ne passe pas", sc._date_iso("07/08/2026"), None)
# UNE DATE FAUSSE ÉLARGIRAIT la recherche sans le dire : on refuse.
s = serveur(actifs=TOUT)
ok, motif = s.appeler("courriel_chercher", {"depuis": "hier"})
cas("une date mal formée fait REFUSER la recherche", not ok, detail=motif)
cas("… en expliquant qu'elle porterait sur toute la boîte",
    "toute la boîte" in motif, detail=motif)

# ----------------------------------------------------------------------------
print("\n— POP3 : ce qu'il ne sait pas faire est DIT —")
pop = cour.normaliser({"protocole": cour.POP3, "adresse": "j@chu.fr",
                       "serveur": "pop.chu.fr"})
s = serveur(actifs=TOUT, session=FausseSession(pop))
ok, motif = s.appeler("courriel_chercher", {"texte": "congés"})
cas("chercher en POP3 est refusé", not ok, detail=motif)
cas("… comme une impossibilité, pas comme une panne",
    "ne changera rien" in motif, detail=motif)
cas("le catalogue le signale aussi",
    any("INDISPONIBLE" in o["description"] for o in s.outils()))

# ----------------------------------------------------------------------------
print("\n— L'arrêt hors-bande, et la fin de session —")
s = serveur(actifs=TOUT, hors_bande=lambda: "barge-in")
ok, motif = s.appeler("boite_lister", {})
cas("le ⏹ coupe avant tout", not ok, detail=motif)
cas("… en disant que rien n'a été fait", "rien n'a été fait" in motif,
    detail=motif)
s = serveur(actifs=TOUT, hors_bande=lambda: 1 / 0)
ok, _ = s.appeler("boite_lister", {})
cas("un capteur d'arrêt cassé n'empêche PAS de travailler", ok)
sess = FausseSession()
s = serveur(actifs=TOUT, session=sess)
s.fermer()
egal("fermer le serveur jette le jeton", sess.oublis, 1)
ok, motif = s.appeler("boite_lister", {})
cas("… et le serveur fermé ne répond plus", not ok, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Sans accès configuré, rien ne se branche —")
s2 = sc.ServeurCourriel(session=None, filtrer_texte=lambda t, caviarder=False: t,
                        actifs=TOUT)
s2.demarrer()
ok, motif = s2.appeler("boite_lister", {})
cas("sans session, l'appel échoue proprement", not ok, detail=motif)
sess_vide = FausseSession(cour.normaliser({}))
s3 = serveur(actifs=TOUT, session=sess_vide, client=False)
ok, motif = s3.appeler("boite_lister", {})
cas("une configuration incomplète le dit", not ok, detail=motif)
cas("… en nommant ce qui manque", "manque" in motif, detail=motif)
s4 = serveur(actifs=TOUT, session=FausseSession(jeton=None), client=False)
ok, motif = s4.appeler("boite_lister", {})
cas("un renoncement au mot de passe n'est pas une panne",
    not ok and "mot de passe" in motif, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le branchement au relais —")
src_fab = inspect.getsource(crel._fabriquer)
cas("le relais sait fabriquer le serveur courriel", "courriel" in src_fab)
cas("… et refuse de le brancher sans session",
    "session_courriel" in src_fab)
src_monter = inspect.getsource(crel.monter)
cas("les droits par outil sont NOMMÉS par serveur",
    "actifs_{nom}" in src_monter or 'f"actifs_' in src_monter,
    detail="une clé commune donnerait au courriel les droits du poste")
import voice_agent_gui as vag
cas("l'interface règle le courriel outil par outil",
    "courriel" in vag.VoiceAgentGUI.MCP_PAR_OUTIL)
egal("… avec les sept outils",
     len(vag.VoiceAgentGUI.MCP_PAR_OUTIL["courriel"]), 7)
cas("… et chacun existe vraiment",
    {o for o, _l in vag.VoiceAgentGUI.MCP_PAR_OUTIL["courriel"]} == set(sc.OUTILS),
    detail=str({o for o, _l in vag.VoiceAgentGUI.MCP_PAR_OUTIL["courriel"]}
               ^ set(sc.OUTILS)))
cas("les variables de droits sont préfixées par leur serveur",
    "(cle, outil)" in inspect.getsource(vag.VoiceAgentGUI._build_bloc_mcp),
    detail="deux serveurs aux outils homonymes s'écraseraient")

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
