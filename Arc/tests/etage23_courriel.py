#!/usr/bin/env python3
"""
Acceptation de l'ACCÈS COURRIEL — étage 23.

Quatre voies (Graph, IMAP, POP3, SMTP) et une règle qui les traverse toutes :
LE MOT DE PASSE NE S'ENREGISTRE PAS. Il est demandé au moment d'obtenir un
accès, gardé le temps de s'en servir, puis oublié ; quand le jeton expire, on
le redemande.

Ce banc ne touche AUCUN serveur. Ce qu'il éprouve, ce sont les décisions :
qui est demandé, quand, ce qui est écrit, ce qui ne l'est jamais. Un banc qui
irait vraiment sur Graph ne prouverait rien de plus et exigerait un compte.

    python tests/etage23_courriel.py
"""

import inspect
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import courriel as cour
import voice_agent as va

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


print("=" * 72)
print("ACCÈS COURRIEL — self-test (aucun serveur contacté)")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le vocabulaire fermé —")
egal("trois protocoles", len(cour.PROTOCOLES), 3)
cas("chacun a son libellé",
    all(p in cour.LIBELLES_PROTOCOLES for p in cour.PROTOCOLES))
cas("trois chiffrements, chacun libellé",
    all(c in cour.LIBELLES_CHIFFREMENTS for c in cour.CHIFFREMENTS))
cas("« en clair » est annoncé comme déconseillé",
    "déconseill" in cour.LIBELLES_CHIFFREMENTS[cour.CLAIR].lower())

# ----------------------------------------------------------------------------
print("\n— La normalisation, fail-safe ORIENTÉ —")
# Se tromper vers le chiffré coûte une erreur de connexion ; se tromper vers le
# clair coûte le mot de passe. L'asymétrie n'est pas une préférence.
egal("un chiffrement inconnu devient SSL, jamais « aucun »",
     cour.normaliser({"chiffrement": "n'importe quoi"}).chiffrement,
     cour.SSL_DIRECT)
egal("… et le sortant aussi",
     cour.normaliser({"smtp_chiffrement": "??"}).smtp_chiffrement,
     cour.SSL_DIRECT)
egal("un protocole inconnu retombe sur Graph",
     cour.normaliser({"protocole": "pigeon"}).protocole, cour.GRAPH)
egal("un port illisible vaut 0 (donc « l'usuel »)",
     cour.normaliser({"port": "abc"}).port, 0)
egal("un port négatif ne passe pas", cour.normaliser({"port": -5}).port, 0)
egal("le tenant se déduit du domaine",
     cour.normaliser({"adresse": "jean@chu-orleans.fr"}).tenant,
     "chu-orleans.fr")
egal("… mais un tenant donné n'est pas écrasé",
     cour.normaliser({"adresse": "jean@chu-orleans.fr",
                      "tenant": "autre.fr"}).tenant, "autre.fr")
egal("un identifiant d'application vide reprend celui d'Outlook",
     cour.normaliser({"client_id": ""}).client_id, cour.CLIENT_ID_OUTLOOK)
cas("un champ inconnu est ignoré, pas planté",
    cour.normaliser({"couleur": "bleu"}).protocole == cour.GRAPH)
egal("une entrée qui n'est pas un dictionnaire donne les défauts",
     cour.normaliser("nawak").protocole, cour.GRAPH)

# ----------------------------------------------------------------------------
print("\n— Les ports usuels, proposés et non imposés —")
r = cour.normaliser({"protocole": cour.IMAP, "chiffrement": cour.SSL_DIRECT})
egal("IMAP + SSL vaut 993", r.port_effectif(), 993)
r.chiffrement = cour.STARTTLS
egal("IMAP + STARTTLS vaut 143", r.port_effectif(), 143)
r.port = 1143
egal("… mais un port saisi l'emporte", r.port_effectif(), 1143)
p = cour.normaliser({"protocole": cour.POP3, "chiffrement": cour.SSL_DIRECT})
egal("POP3 + SSL vaut 995", p.port_effectif(), 995)
s = cour.normaliser({"smtp_chiffrement": cour.STARTTLS})
egal("SMTP + STARTTLS vaut 587", s.smtp_port_effectif(), 587)

# ----------------------------------------------------------------------------
print("\n— Ce qui manque est DIT avant d'essayer —")
# Un « connexion refusée » quand il manque le nom du serveur envoie chercher un
# problème de réseau ou de mot de passe qui n'existe pas.
cas("une configuration vide se plaint de l'adresse",
    any("adresse" in m for m in cour.manques(cour.normaliser({}))))
cas("une adresse sans @ est refusée",
    any("@" in m for m in cour.manques(cour.normaliser({"adresse": "jean"}))))
imap_incomplet = cour.normaliser({"protocole": cour.IMAP,
                                  "adresse": "jean@chu.fr"})
cas("IMAP sans serveur se plaint du serveur",
    any("serveur entrant" in m for m in cour.manques(imap_incomplet)))
imap_complet = cour.normaliser({"protocole": cour.IMAP, "adresse": "jean@chu.fr",
                                "serveur": "imap.chu.fr"})
egal("IMAP complet ne manque de rien", cour.manques(imap_complet), [])
smtp_incomplet = cour.normaliser({"protocole": cour.IMAP, "adresse": "j@chu.fr",
                                  "serveur": "imap.chu.fr", "smtp_actif": True})
cas("l'envoi coché sans serveur SMTP se plaint",
    any("SMTP" in m for m in cour.manques(smtp_incomplet)))
graph = cour.normaliser({"adresse": "jean@chu-orleans.fr"})
egal("Graph avec une adresse suffit", cour.manques(graph), [])

# ----------------------------------------------------------------------------
print("\n— L'identifiant de connexion —")
egal("par défaut, c'est l'adresse",
     cour.normaliser({"adresse": "jean@chu.fr"}).identifiant(), "jean@chu.fr")
egal("… sauf s'il est donné à part",
     cour.normaliser({"adresse": "jean@chu.fr",
                      "utilisateur": "CHU\\jdupont"}).identifiant(),
     "CHU\\jdupont")
egal("le SMTP reprend l'entrant par défaut",
     cour.normaliser({"adresse": "jean@chu.fr"}).smtp_identifiant(),
     "jean@chu.fr")
egal("… et accepte le sien",
     cour.normaliser({"adresse": "j@chu.fr",
                      "smtp_utilisateur": "envoi@chu.fr"}).smtp_identifiant(),
     "envoi@chu.fr")

# ----------------------------------------------------------------------------
print("\n— LE MOT DE PASSE NE S'ENREGISTRE PAS —")
# La règle du projet, éprouvée sur la STRUCTURE et pas sur la bonne volonté :
# aucun champ ne peut le recevoir, donc aucune sauvegarde ne peut l'écrire.
champs = set(cour.ReglagesCourriel().as_dict())
cas("aucun champ de réglage ne s'appelle « mot de passe »",
    not any("passe" in c or "password" in c or "secret" in c for c in champs),
    detail=str(sorted(champs)))
cas("… et la config du moteur porte le même dictionnaire, rien d'autre",
    isinstance(va.Config().courriel, dict) and not va.Config().courriel)
cas("le réglage est VIF (changer de boîte ne demande pas de redémarrer)",
    va.regime("courriel") == va.VIF)
# La session ne le range nulle part : il n'existe qu'en argument d'appel.
src_session = inspect.getsource(cour.SessionCourriel)
cas("la session n'a pas d'attribut pour le mot de passe",
    "self._mot" not in src_session and "self.password" not in src_session)
cas("… et le jette explicitement après usage", "del mot" in src_session)

# ----------------------------------------------------------------------------
print("\n— Le jeton : demandé une fois, redemandé quand il expire —")
demandes = []


def demandeur(adresse):
    demandes.append(adresse)
    return "secret"


sess = cour.SessionCourriel(graph, demander_mot_de_passe=demandeur)
cas("une session neuve n'est pas valable", not sess.valide)
egal("… et n'a rien demandé", demandes, [])

# On simule l'obtention sans réseau : c'est la GESTION du jeton qu'on éprouve.
sess._jeton, sess._expire_a = "jeton-A", time.monotonic() + 600
cas("un jeton frais est valable", sess.valide)
jeton, motif = sess.jeton()
egal("… et il est rendu sans redemander", jeton, "jeton-A")
egal("… donc le mot de passe n'a PAS été demandé", demandes, [])

sess._expire_a = time.monotonic() - 1     # il vient d'expirer
cas("un jeton expiré n'est plus valable", not sess.valide)
egal("… et le reste à courir est nul", sess.reste_s(), 0.0)

sess.oublier()
cas("oublier jette le jeton", not sess.valide)

# Renoncer N'EST PAS un échec : l'appelant doit se taire, pas annoncer une panne.
sess2 = cour.SessionCourriel(graph, demander_mot_de_passe=lambda _a: None)
jeton, motif = sess2.jeton()
egal("renoncer ne rend aucun jeton", jeton, None)
egal("… et le motif le dit comme un renoncement", motif, "renoncé")

# Sans moyen de demander, on ne bricole pas : on le dit.
sess3 = cour.SessionCourriel(graph, demander_mot_de_passe=None)
jeton, motif = sess3.jeton()
cas("sans demandeur, aucun jeton", jeton is None)
cas("… et le motif l'explique", "demander" in motif, detail=motif)

# Une configuration incomplète ne part PAS sur le réseau.
sess4 = cour.SessionCourriel(cour.normaliser({}), demander_mot_de_passe=demandeur)
avant = len(demandes)
jeton, motif = sess4.jeton()
cas("une config incomplète n'obtient rien", jeton is None)
egal("… et ne dérange pas l'utilisateur pour rien", len(demandes), avant)
cas("… le motif nomme ce qui manque", "manque" in motif, detail=motif)

# Le protocole non-Graph n'a pas de jeton du tout.
sess5 = cour.SessionCourriel(imap_complet, demander_mot_de_passe=demandeur)
jeton, motif = sess5.jeton()
cas("IMAP n'a pas de jeton Graph", jeton is None, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le test de connexion ne LIT ni n'ENVOIE rien —")
# Un test qui lirait la boîte ferait sortir du contenu avant qu'on l'ait
# demandé ; un courriel d'essai part vraiment et arrive vraiment.
src_test = inspect.getsource(cour.tester_entrant)
cas("l'entrant ouvre en lecture seule", "readonly=True" in src_test)
cas("… et referme dans tous les cas", src_test.count("finally") >= 2)
cas("POP3 raccroche par « quit », jamais en marquant", "cnx.quit()" in src_test)
src_env = inspect.getsource(cour.tester_sortant)
cas("le sortant s'authentifie sans envoyer",
    "login" in src_env and "sendmail" not in src_env and
    "send_message" not in src_env)
ok, motif = cour.tester_sortant(graph, "peu importe")
cas("en Graph, il n'y a pas de SMTP à régler", ok, detail=motif)
ok, motif = cour.tester_sortant(imap_complet, "peu importe")
cas("sans envoi configuré, le test le dit sans échouer", ok, detail=motif)
ok, motif = cour.tester_entrant(cour.normaliser({}), "x")
cas("tester une config incomplète échoue AVANT le réseau", not ok,
    detail=motif)
cas("… en nommant ce qui manque", "manque" in motif, detail=motif)

# ----------------------------------------------------------------------------
print("\n— Le résumé ne révèle rien —")
plein = cour.normaliser({"protocole": cour.IMAP, "adresse": "jean@chu.fr",
                         "serveur": "imap.chu.fr", "smtp_actif": True,
                         "smtp_serveur": "smtp.chu.fr"})
texte = cour.resume(plein)
cas("le résumé nomme la boîte et le serveur", "jean@chu.fr" in texte
    and "imap.chu.fr" in texte, detail=texte)
cas("… et ne contient aucun secret", "secret" not in texte.lower())
egal("une config vide se dit non configurée",
     cour.resume(cour.normaliser({})), "courriel non configuré")
cas("la lecture seule est annoncée comme telle",
    "lecture seule" in cour.resume(
        cour.normaliser({"protocole": cour.IMAP, "adresse": "j@chu.fr",
                         "serveur": "imap.chu.fr"})))

# ----------------------------------------------------------------------------
print("\n— L'interface expose ce que le module connaît —")
import voice_agent_gui as vag

cas("l'onglet est déclaré", "courriel" in vag.CHAMPS_INTERFACE)
egal("… et il vit dans son propre onglet",
     vag.CHAMPS_INTERFACE["courriel"][0], "courriel")
cas("le réglage a un libellé lisible", "courriel" in vag.LIBELLES_REGLAGE)
for nom in ("_build_tab_courriel", "_courriel_reglages", "_courriel_tester",
            "_courriel_mot_de_passe", "_courriel_session", "_courriel_oublier"):
    cas(f"l'interface porte « {nom} »", hasattr(vag.VoiceAgentGUI, nom))
# LA COLLECTE, qui est exactement ce qui manquait à « validations » : déclarer
# un réglage ne suffit pas, il faut aussi l'écrire dans la config.
src_gather = inspect.getsource(vag.VoiceAgentGUI._gather_cfg)
cas("le réglage est bien COLLECTÉ à l'enregistrement",
    "cfg.courriel" in src_gather)
cas("… et un onglet non construit n'écrase rien",
    "courriel_vars" in src_gather)
# Aucune case de mot de passe à l'écran : il n'a pas à pouvoir être saisi là où
# l'on enregistre.
src_tab = inspect.getsource(vag.VoiceAgentGUI._build_tab_courriel)
cas("l'onglet n'offre AUCUNE case de mot de passe",
    not any(m in src_tab.lower() for m in ("mot de passe\", 3", "passe_entry")))
cas("… et il le dit à l'utilisateur",
    "mot de passe" in src_tab.lower() and "enregistr" in src_tab.lower())
champs_ecran = {c for c, *_ in vag.VoiceAgentGUI.COURRIEL_CHAMPS}
cas("chaque case de l'écran correspond à un vrai réglage",
    champs_ecran <= set(cour.ReglagesCourriel().as_dict()),
    detail=str(champs_ecran - set(cour.ReglagesCourriel().as_dict())))
cas("le jeton est jeté quand les réglages bougent",
    "_courriel_sess" in inspect.getsource(vag.VoiceAgentGUI._apply_live))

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
