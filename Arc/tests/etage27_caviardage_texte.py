#!/usr/bin/env python3
"""
Acceptation du CAVIARDAGE DE TEXTE et de la POLITIQUE — étage 27.

Le feutre, d'abord : on désigne des MOTS, pas des caractères, parce que c'est
l'unité qu'on lit et donc celle qu'on juge sensible. Quatre décisions
indépendantes en règlent l'effet, et c'est leur COMBINAISON qui fait l'outil.

La politique, ensuite. Elle a trois états et non deux, précisément parce que
« confidentiel » ne s'applique qu'à ce qui est réglé « défaut » — un type qui
porte son propre mode garde le sien, et l'on ne s'en aperçoit qu'après. D'où
« confidentialité absolue », qui passe devant tout.

    python tests/etage27_caviardage_texte.py
"""

import inspect
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import caviardage_texte as ct
import copilot_relais as crel
import micro_sources as msrc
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


PHRASE = "Toto va à la pêche mais toto n'aime pas le poisson"


def rendu(**kw):
    r = ct.Reglages(**kw)
    return ct.appliquer(PHRASE, ["Toto"], r, random.Random(7))[0]


print("=" * 72)
print("CAVIARDAGE DE TEXTE ET POLITIQUE — self-test")
print("=" * 72)

# ----------------------------------------------------------------------------
print("\n— Le découpage en mots —")
egal("un mot simple", [m for _d, _f, m in ct.mots("bonjour")], ["bonjour"])
cas("un nom composé reste ENTIER",
    "Marie-Claire" in [m for _d, _f, m in ct.mots("Marie-Claire Dupont")],
    detail="le couper laisserait la moitié du nom en clair")
cas("un identifiant à point aussi",
    "p.dupont" in [m for _d, _f, m in ct.mots("compte p.dupont actif")])
cas("un IPP numérique est un mot",
    "0123456" in [m for _d, _f, m in ct.mots("IPP 0123456")])
# L'ÉLISION FAIT EXCEPTION : « l'IEP » n'est pas un mot composé, et le garder
# collé casserait l'appariement avec « IEP » ailleurs dans le texte.
noms = [m for _d, _f, m in ct.mots("l'IEP et d'Orléans")]
cas("l'élision est détachée", "IEP" in noms and "l" in noms, detail=str(noms))
cas("… pour les deux particules", "Orléans" in noms, detail=str(noms))
# Les bornes doivent rester EXACTES après découpe, sinon le remplacement
# tomberait à côté.
t = "l'IEP 12345"
cas("les bornes désignent bien le mot",
    all(t[d:f] == m for d, f, m in ct.mots(t)))

# ----------------------------------------------------------------------------
print("\n— Les quatre décisions —")
sortie = rendu(garder_longueur=False, toutes_occurrences=True,
               ignorer_casse=True, meme_chaine=True)
mots_sortie = sortie.split()
egal("même chaîne : les deux occurrences sont identiques",
     mots_sortie[0], mots_sortie[6])
cas("… et ce n'est plus « Toto »", "toto" not in sortie.lower(),
    detail=sortie)
cas("… le reste de la phrase est intact", "pêche" in sortie and
    "poisson" in sortie, detail=sortie)

sortie = rendu(garder_longueur=False, toutes_occurrences=True,
               ignorer_casse=True, meme_chaine=False)
mots_sortie = sortie.split()
cas("chaînes différentes : les deux occurrences diffèrent",
    mots_sortie[0] != mots_sortie[6], detail=sortie)
cas("… et aucune n'est le mot d'origine", "toto" not in sortie.lower())

sortie = rendu(garder_longueur=True, toutes_occurrences=True,
               ignorer_casse=True, meme_chaine=True)
egal("longueur conservée", len(sortie.split()[0]), len("Toto"))

sortie = rendu(garder_longueur=False, toutes_occurrences=True,
               ignorer_casse=False, meme_chaine=True)
cas("casse respectée : « toto » minuscule survit",
    " toto " in sortie, detail=sortie)

sortie = rendu(toutes_occurrences=False)
cas("sans extension, seule la forme touchée est masquée",
    " toto " in sortie, detail=sortie)

# Sans longueur conservée, la chaîne reste dans des bornes lisibles.
r = ct.Reglages(garder_longueur=False)
for graine in range(20):
    c = ct.remplacement("x", r, random.Random(graine))
    if not (ct.LONGUEUR_MIN <= len(c) <= ct.LONGUEUR_MAX):
        cas("la chaîne de remplacement est bornée", False, detail=c)
        break
else:
    cas("la chaîne de remplacement est bornée", True)
cas("… et ne contient que des majuscules",
    all(c in ct.ALPHABET
        for c in ct.remplacement("x", r, random.Random(1))),
    detail="un caviardage doit SE VOIR, jamais se lire comme un mot")

# Rien de choisi ⇒ rien ne change. Une évidence qui, fausse, masquerait tout.
egal("aucun mot choisi ne change rien",
     ct.appliquer(PHRASE, [], ct.Reglages())[0], PHRASE)

# Le remplacement part de la FIN : sinon le second décalerait de la longueur
# du premier, et d'autant plus loin qu'il y en a.
long_ = "aaa bbb aaa bbb aaa"
sortie, _t = ct.appliquer(long_, ["aaa"], ct.Reglages(garder_longueur=False,
                                                     meme_chaine=True),
                          random.Random(1))
cas("plusieurs remplacements ne se décalent pas",
    sortie.count("bbb") == 2 and "aaa" not in sortie, detail=sortie)

# ----------------------------------------------------------------------------
print("\n— Les habitudes se retiennent —")
egal("les réglages ont un défaut protecteur",
     (ct.Reglages().toutes_occurrences, ct.Reglages().ignorer_casse),
     (True, True))
egal("un mode illisible retombe sur le feutre",
     ct.normaliser({"mode": "n'importe quoi"}).mode, ct.MOTS)
egal("une entrée qui n'est pas un dictionnaire donne les défauts",
     ct.normaliser("nawak").mode, ct.MOTS)
egal("l'aller-retour par dictionnaire conserve tout",
     ct.normaliser(ct.Reglages(garder_longueur=True,
                               meme_chaine=False).as_dict()).as_dict(),
     ct.Reglages(garder_longueur=True, meme_chaine=False).as_dict())
cas("le réglage vit dans la configuration",
    isinstance(va.Config().caviardage_texte, dict))
cas("… et il est SAUVEGARDÉ", "cfg.caviardage_texte" in inspect.getsource(
    __import__("voice_agent_gui").VoiceAgentGUI._gather_cfg))

# Le résumé sert à l'utilisateur SEUL : il porte les mots retirés.
_s, table = ct.appliquer(PHRASE, ["Toto"], ct.Reglages(), random.Random(1))
cas("le résumé compte les occurrences", "2" in ct.resume(table),
    detail=ct.resume(table))
egal("… et il le dit quand il n'y a rien", ct.resume({}),
     "rien n'a été masqué")

# ----------------------------------------------------------------------------
print("\n— Les six modes, et la politique —")
egal("six modes", len(msrc.CAVIARDAGES), 6)
for m in ("desactive", "defaut", "confidentialiser", "imposer", "proposer",
          "autoriser"):
    cas(f"« {m} » existe", m in msrc.CAVIARDAGES)
egal("trois branches à la question notifiée", len(msrc.BRANCHES), 3)
cas("… et chacune a son libellé",
    all(b in msrc.LIBELLES_BRANCHES for b in msrc.BRANCHES))
egal("« proposer » se valide tout seul après un délai court",
     msrc.DELAI_PROPOSER_S, 3.0)

egal("trois politiques générales", len(msrc.POLITIQUES_GENERALES), 3)
# LE PIÈGE, éprouvé : « confidentiel » NE touche PAS un type réglé finement.
egal("« confidentiel » n'agit que sur ce qui est en « défaut »",
     msrc.mode_effectif(msrc.DEFAUT, msrc.POL_CONFIDENTIEL),
     msrc.CONFIDENTIALISER)
egal("… et laisse « autoriser » tel quel",
     msrc.mode_effectif(msrc.AUTORISER, msrc.POL_CONFIDENTIEL),
     msrc.AUTORISER)
egal("« absolue » passe DEVANT « autoriser »",
     msrc.mode_effectif(msrc.AUTORISER, msrc.POL_ABSOLUE),
     msrc.CONFIDENTIALISER)
egal("… et devant « proposer »",
     msrc.mode_effectif(msrc.PROPOSER, msrc.POL_ABSOLUE),
     msrc.CONFIDENTIALISER)
# « désactivé » est PLUS strict qu'« absolue » : forcer le caviardage d'un type
# qu'on ne lit pas reviendrait à le rouvrir au nom de la confidentialité.
egal("« absolue » ne ROUVRE pas un type désactivé",
     msrc.mode_effectif(msrc.DESACTIVE, msrc.POL_ABSOLUE), msrc.DESACTIVE)
egal("un mode illisible DÉLÈGUE, il n'ouvre pas",
     msrc.mode_effectif("nawak", msrc.POL_CONFIDENTIEL),
     msrc.CONFIDENTIALISER)
egal("une politique illisible protège",
     msrc.mode_effectif(msrc.DEFAUT, "nawak"), msrc.CONFIDENTIALISER)
egal("l'ancien « interdire » devient « désactivé »",
     msrc.ALIAS_CAVIARDAGE["interdire"], msrc.DESACTIVE)

# L'AVERTISSEMENT : dire lesquels échapperont, sans quoi on promet une
# protection qui n'aura pas lieu.
hors = msrc.types_hors_politique({"texte": "defaut", "image": "autoriser",
                                  "fichier": "imposer"})
cas("les types qui échappent sont nommés",
    set(hors) == {"image", "fichier"}, detail=str(hors))
egal("… et « défaut » n'en fait pas partie",
     msrc.types_hors_politique({"texte": "defaut"}), [])
egal("… ni « désactivé », qui est plus strict",
     msrc.types_hors_politique({"texte": "desactive"}), [])

cas("la politique vit dans la configuration",
    va.Config().politique_generale in msrc.POLITIQUES_GENERALES)
import voice_agent_gui as vag

cas("… elle est réglable à l'écran",
    "politique_generale" in {c for c, *_ in vag.VoiceAgentGUI.POSTE_LISTES})
cas("… et SAUVEGARDÉE", "politique_generale" in vag.CHAMPS_INTERFACE)
aide = next(a for c, _t, _v, _l, a in vag.VoiceAgentGUI.POSTE_LISTES
            if c == "politique_generale")
cas("l'écran AVERTIT que « confidentiel » ne suffit pas",
    "défaut" in aide and "piège" in aide,
    detail="sans cet avertissement, on croit avoir tout durci d'un geste")
cas("… et oriente vers « absolue »", "ABSOLUE" in aide)

# ----------------------------------------------------------------------------
print("\n— L'aiguillage par type —")
src = inspect.getsource(vag.VoiceAgentGUI._confidentialiser)
cas("le texte va au feutre", "_caviarder_texte" in src)
cas("l'image va au recadrage-caviardage", "_retoucher_image" in src)
cas("… avec un geste EXIGÉ", "exiger_geste=True" in src)
cas("le fichier ne reçoit qu'une confirmation", "_confirmer_fichier" in src)
src_f = inspect.getsource(vag.VoiceAgentGUI._confirmer_fichier)
cas("… et on DIT que personne n'a relu le contenu",
    "n'a été relu par" in src_f,
    detail="proposer de caviarder un binaire promettrait l'impossible")
cas("il partira ENTIER, et c'est écrit", "ENTIER" in src_f)
src_t = inspect.getsource(vag.VoiceAgentGUI._ouvrir_feutre)
cas("le feutre relit les habitudes de la configuration",
    "caviardage_texte" in src_t)
cas("… et les retient pour la suite", "_caviardage_reglages = retenus"
    in src_t)
cas("les trois issues sont dites à l'utilisateur",
    all(m in src_t for m in ("envoi", "brut", "rejet")))

import caviardage_texte_ui as ctui

src_ui = inspect.getsource(ctui.FenetreCaviardage)
cas("fermer la fenêtre REJETTE", "WM_DELETE_WINDOW" in src_ui
    and "_rejeter" in src_ui,
    detail="sur un outil de confidentialité, la sortie ne peut pas être l'envoi")
cas("Échap rejette aussi", "<Escape>" in src_ui)
cas("le glissé AJOUTE au lieu de basculer", "_survoles" in src_ui,
    detail="basculer en glissant effacerait les mots repassés")
cas("« envoyer tel quel » n'existe que s'il est permis",
    "brut_permis" in src_ui)
cas("l'édition part du texte DÉJÀ caviardé",
    "ct.appliquer(self.original" in src_ui,
    detail="sinon basculer en édition perdrait le travail au feutre")

# LE SURVOL RÉVÈLE. Il allume tous les jumeaux du mot pointé, TOUJOURS sans
# tenir compte de la casse — volontairement plus large que ce que le clic
# fera : on voit qu'il y en a cinq, on clique, une seule noircit, et le
# réglage se comprend sans avoir été lu.
cas("le survol allume les jumeaux", "_survoler" in src_ui)
cas("… toujours sans tenir compte de la casse",
    "_pliant(m) == forme" in src_ui,
    detail="c'est ce qui révèle que « Toto » et « toto » sont le même nom")
cas("… en disant COMBIEN il y en a", "apparaît" in src_ui)
cas("… et en avertissant quand l'extension est décochée",
    "seul celui que tu cliques" in src_ui,
    detail="masquer un nom en croyant l'avoir masqué partout est la pire "
           "erreur de caviardage")
cas("le feutre reste visible sous le survol", "tag_raise" in src_ui,
    detail="un mot déjà masqué qu'on repasse ne doit pas sembler démasqué")

# ----------------------------------------------------------------------------
print("\n— LA JONCTION : « confidentialiser » ouvre vraiment l'outil —")
# C'est le morceau qui manquait : le vocabulaire et les outils existaient, mais
# rien ne les reliait. « caviarder » voulait encore dire « passe un filtre
# mécanique approximatif », ce qui n'est pas ce que le réglage annonce.
import threading


class FaussePresse:
    def lire(self):
        return "Toto DUPONT, IPP 0123456"

    def type_present(self):
        return "texte"


class FauxAgent:
    ECHEC_CONFIDENTIALITE = va.VoiceAgent.ECHEC_CONFIDENTIALITE
    _outil_presse_joindre = va.VoiceAgent._outil_presse_joindre
    _par_outil_confidentialite = va.VoiceAgent._par_outil_confidentialite

    def __init__(self, outil):
        self.cfg = va.Config()
        self.presse = FaussePresse()
        self._jonctions = []
        self._jonctions_lock = threading.RLock()
        self.confidentialiser_cb = outil

    def _peut_lire_un_fichier(self):
        return False

    def _mettre_en_file(self, texte, fichier=None, origine=""):
        self._jonctions.append({"annonce": texte, "texte": texte,
                                "fichier": fichier, "origine": origine})


vus = []
a = FauxAgent(lambda g, c: vus.append((g, c)) or "[CAVIARDÉ]")
rendu_ = a._outil_presse_joindre({"caviarder": True})
cas("le texte passe par l'OUTIL, pas par le filtre mécanique",
    vus and vus[0][0] == "texte", detail=str(vus))
cas("… et c'est le texte de l'outil qui est mis en file",
    a._jonctions and "[CAVIARDÉ]" in a._jonctions[0]["annonce"],
    detail=str(a._jonctions))
cas("… l'original ne fuit pas",
    a._jonctions and "DUPONT" not in a._jonctions[0]["annonce"])

b = FauxAgent(lambda g, c: None)
rendu_ = b._outil_presse_joindre({"caviarder": True})
cas("rejeter dans l'outil ne joint RIEN", not b._jonctions, detail=rendu_)
cas("… et c'est annoncé comme un refus", "rejeté" in rendu_, detail=rendu_)

c = FauxAgent(None)
rendu_ = c._outil_presse_joindre({"caviarder": True})
cas("sans outil branché, on retombe sur le filtre mécanique",
    bool(c._jonctions), detail=rendu_)


def _casse(_g, _c):
    raise RuntimeError("boum")


d = FauxAgent(_casse)
rendu_ = d._outil_presse_joindre({"caviarder": True})
cas("un outil qui TOMBE ne laisse rien passer", not d._jonctions,
    detail=rendu_)
# LA PANNE N'EST PAS UN REFUS : l'une se répare, l'autre se respecte. Les
# confondre ferait chercher une décision humaine là où il y a un bug — et
# dirait à Copilot que réessayer est inutile.
cas("… et ce n'est PAS présenté comme un refus",
    "pas un refus" in rendu_ and "rejeté" not in rendu_, detail=rendu_)

src_src = inspect.getsource(msrc.SourcePressePapier.joindre) \
    if hasattr(msrc.SourcePressePapier, "joindre") else ""
src_obs = inspect.getsource(msrc.SourcePressePapier)
cas("la source résout le mode par « mode_effectif »",
    "mode_effectif(" in src_obs,
    detail="une seconde composition à la main finirait par diverger")
cas("« confidentialiser » ne pose AUCUNE question à côté",
    'self._decision = "caviarde"' in src_obs)
cas("… et « désactivé » coupe avant tout", "== DESACTIVE" in src_obs)
cas("la politique générale est relue à chaud",
    "def politique_generale" in src_obs)

src_dem = inspect.getsource(vag.VoiceAgentGUI._demander_presse)
cas("l'interface annonce le passage par l'outil",
    "outil de\n" in src_dem or "outil de " in src_dem)
cas("… et « autoriser » le dit aussi", "sans question" in src_dem)
egal("les trois branches portent les mots demandés",
     sorted(vag.VoiceAgentGUI.LIBELLES_ARBITRAGE.values()),
     ["Confidentialiser", "Embarquer", "Rejeter"])
src_bulle = inspect.getsource(vag.VoiceAgentGUI._lancer_arbitrage_ecran)
cas("« proposer » se valide après un délai COURT",
    "DELAI_PROPOSER_S" in src_bulle,
    detail="trois minutes en auraient fait un « imposer » lent")
cas("… et le délai est annoncé dans la question", "Sans réponse dans"
    in src_bulle)
cas("l'outil est branché au démarrage de session",
    "confidentialiser_cb = self._confidentialiser" in inspect.getsource(
        vag.VoiceAgentGUI._start))

# ----------------------------------------------------------------------------
print("\n— La politique des MCP : par GENRE, pas par outil —")
# Une politique par outil aurait été plus précise et inutilisable : quatorze
# cases pour dire deux choses. Ce qu'on protège ne dépend pas de l'outil qui
# l'a produit mais de ce qu'il EST.
genres = vag.VoiceAgentGUI.MCP_GENRES
cas("chaque serveur déclare ce qu'il fait remonter",
    set(genres) >= {c for c, _t, _a in vag.VoiceAgentGUI.MCP_SERVEURS},
    detail=str(set(genres) ^ {c for c, _t, _a in
                              vag.VoiceAgentGUI.MCP_SERVEURS}))
egal("le courriel ne remonte que du texte", genres["courriel"], ("texte",))
cas("… donc une seule ligne à régler pour lui", len(genres["courriel"]) == 1,
    detail="proposer une politique d'image à qui n'en produit pas serait "
           "une protection imaginaire")
cas("le poste remonte texte ET image",
    set(genres["poste"]) == {"texte", "image"})
cas("tous les genres déclarés ont un libellé",
    all(g in vag.VoiceAgentGUI.LIBELLES_GENRES
        for gs in genres.values() for g in gs))
cas("les six modes ont un libellé français",
    set(vag.VoiceAgentGUI.LIBELLES_CAVIARDAGE) == set(msrc.CAVIARDAGES))
cas("la politique MCP vit dans la configuration",
    isinstance(va.Config().mcp_politiques, dict))
cas("… elle est COLLECTÉE", "cfg.mcp_politiques" in inspect.getsource(
    vag.VoiceAgentGUI._gather_cfg))
cas("… et déclarée réglable", "mcp_politiques" in vag.CHAMPS_INTERFACE)
cas("… et relue à chaud", va.regime("mcp_politiques") == va.VIF)
src_pol = inspect.getsource(vag.VoiceAgentGUI._mcp_politiques_du)
cas("un genre absent n'affiche aucune ligne", "if not genres" in src_pol)
cas("un mode illisible DÉLÈGUE, il n'ouvre pas",
    "lu = msrc.DEFAUT" in src_pol)
cas("la politique vit DANS le bloc repliable du serveur",
    "_mcp_politiques_du(pf, cle)" in inspect.getsource(
        vag.VoiceAgentGUI._build_bloc_mcp),
    detail="accessible seulement si le serveur est coché")

# ----------------------------------------------------------------------------
print("\n— … et les serveurs la CONSOMMENT vraiment —")
# Régler ne suffit pas. La table était sauvegardée et relue à chaud, mais les
# serveurs lisaient encore un `caviardage` unique : un réglage qu'on croit
# avoir posé et qui n'atteint jamais son destinataire.
import serveur_courriel as sc
import serveur_poste as sp

egal("le poste déclare le genre de chacun de ses outils",
     {sp.GENRES[n] for n in sp.EXPOSENT}, {"texte", "image"})
egal("le courriel ne remonte que du texte",
     set(sc.GENRES.values()), {"texte"})
cas("… et il déclare TOUS ses outils exposants",
    set(sc.GENRES) == set(sc.EXPOSENT),
    detail="un outil sans genre échapperait à la politique")

poste = sp.ServeurPoste(politiques={"texte": msrc.AUTORISER,
                                    "image": msrc.CONFIDENTIALISER},
                        politique_generale=msrc.POL_DEFAUT, cran=lambda: "off")
egal("le TEXTE suit sa ligne",
     poste._niveau_caviardage("presse_papier_lire"), msrc.AUTORISER)
egal("… et l'IMAGE la sienne",
     poste._niveau_caviardage("ecran_voir"), msrc.CONFIDENTIALISER)
# C'est tout l'intérêt du par-genre : protéger l'un sans se priver de l'autre.
absolue = sp.ServeurPoste(politiques={"texte": msrc.AUTORISER},
                          politique_generale=msrc.POL_ABSOLUE,
                          cran=lambda: "off")
egal("« absolue » passe devant la ligne du serveur",
     absolue._niveau_caviardage("presse_papier_lire"), msrc.CONFIDENTIALISER)
sante = sp.ServeurPoste(politiques={"texte": msrc.AUTORISER},
                        politique_generale=msrc.POL_DEFAUT,
                        cran=lambda: "sante")
egal("le cran « santé » aussi",
     sante._niveau_caviardage("presse_papier_lire"), msrc.CONFIDENTIALISER)
# UNE TABLE ILLISIBLE PROTÈGE, elle ne coupe pas et n'ouvre pas. Retomber sur
# le réglage unique pourrait rendre « autoriser » ; couper ferait taire le
# serveur entier sur une faute de frappe, ce que personne ne relierait au
# réglage.
casse = sp.ServeurPoste(politiques=lambda: 1 / 0,
                        politique_generale=msrc.POL_DEFAUT, cran=lambda: "off")
egal("une table illisible protège", casse._niveau_caviardage("ecran_voir"),
     msrc.CONFIDENTIALISER)
casse_c = sc.ServeurCourriel(politiques=lambda: 1 / 0,
                             politique_generale=msrc.POL_DEFAUT)
egal("… des deux côtés", casse_c._niveau_caviardage("courriel_lire"),
     msrc.CONFIDENTIALISER)


class _Presse:
    def lire(self):
        return "Dupont Jean"


coupe = sp.ServeurPoste(actifs={"ecran_voir": "allow",
                                "presse_papier_lire": "allow"},
                        politiques={"image": msrc.DESACTIVE,
                                    "texte": msrc.AUTORISER},
                        politique_generale=msrc.POL_DEFAUT, cran=lambda: "off",
                        filtrer_texte=lambda t, c=False: t, presse=_Presse())
coupe.demarrer()
ok_, motif_ = coupe.appeler("ecran_voir", {})
cas("« désactivé » sur un genre COUPE cet outil-là", not ok_, detail=motif_)
cas("… comme une décision, pas comme une panne",
    "pas une panne" in motif_ and "ne changera rien" in motif_, detail=motif_)
ok_, _c = coupe.appeler("presse_papier_lire", {})
cas("… et l'autre genre reste ouvert", ok_,
    detail="c'est exactement ce que le par-genre doit permettre")

# Le relais transmet la table, et il la transmet VIVE.
src_rel = inspect.getsource(crel._politiques_de)
cas("le relais rend un CALLABLE, pas une copie", "def lire" in src_rel,
    detail="une copie serait celle du jour où le canal s'est ouvert")
cas("… nommée par serveur", "get(nom, {})" in src_rel,
    detail="une clé commune donnerait au courriel les droits du poste")
src_fab = inspect.getsource(crel._fabriquer)
cas("les deux serveurs la reçoivent",
    src_fab.count("politiques=_politiques_de") == 2)
cas("… avec la politique générale", src_fab.count("politique_generale=") == 2)

# LE PIÈGE DU VOCABULAIRE : « desactive » voulait dire « pas de caviardage »
# (permissif) et veut maintenant dire « ne rien remonter » (le plus strict).
# Le défaut des serveurs devait donc changer, sinon un serveur construit sans
# réglage se serait tu entièrement.
for _mod in (sp.ServeurPoste, sc.ServeurCourriel):
    _defauts = inspect.signature(_mod.__init__).parameters["caviardage"].default
    egal(f"« {_mod.__name__} » délègue par défaut", _defauts, msrc.DEFAUT)

# L'interface fait passer le texte et l'image par l'OUTIL, pas par le scrub.
src_ft = inspect.getsource(vag.VoiceAgentGUI._filtrer_texte_mcp)
cas("un texte remonté passe par l'outil", "_confidentialiser(\"texte\"" in src_ft)
cas("… et le scrub ne sert plus que de secours",
    src_ft.index("_confidentialiser") < src_ft.index("scrub_identifiants"))
src_fi = inspect.getsource(vag.VoiceAgentGUI._filtrer_image_mcp)
cas("une image remontée passe par l'outil",
    "_confidentialiser(\"image\"" in src_fi,
    detail="« redact » exige un VLM : sans lui, l'image était refusée, "
           "jamais caviardée")

# ----------------------------------------------------------------------------
print("\n— La garde COMMUNE, pour les serveurs qui n'ont pas la leur —")
# « application » et « playwright » n'appliquent aucune politique eux-mêmes :
# leurs lignes de réglage étaient visibles, enregistrées, relues à chaud… et
# sans le moindre effet.


class _FauxRelais:
    def __init__(self, connus):
        self.connus = connus

    def sait_faire(self, nom):
        return nom.split(".", 1)[0] in self.connus

    def executer(self, nom, _args):
        return True, f"relayé {nom}"


_vus = []
_ex = crel.executeur_compose(
    _FauxRelais({"playwright", "poste", "courriel"}),
    maison=lambda n, _a: (True, f"maison {n}"),
    garde=lambda s, g, t: _vus.append((s, g)) or t)
for _n in ("playwright.browser_snapshot", "navigateur.page", "fichiers.lire",
           "assistance.documentation", "poste.presse_papier_lire",
           "courriel.boite_lister"):
    _ex(_n, {})
egal("un outil relayé est attribué à SON serveur", _vus[0][0], "playwright")
# LE SERVEUR SE DÉDUIT DE QUI A RÉPONDU. Les outils maison portent un préfixe
# de DOMAINE (« navigateur. », « fichiers. ») et non de serveur : les lire
# comme des noms de serveurs faisait chercher la politique de « navigateur »,
# qui n'existe pas.
egal("… et tous les outils maison à « application »",
     [s for s, _g in _vus].count("application"), 3)
cas("les serveurs qui ont DÉJÀ leur politique sont épargnés",
    "poste" not in [s for s, _g in _vus]
    and "courriel" not in [s for s, _g in _vus],
    detail="deux caviardages feraient s'ouvrir l'outil deux fois pour une "
           "seule décision")
egal("… et ils sont nommés", sorted(crel.SERVEURS_AUTONOMES),
     ["courriel", "poste"])

_refus = crel.executeur_compose(_FauxRelais(set()),
                                maison=lambda n, _a: (True, "X"),
                                garde=lambda s, g, t: None)
_ok, _motif = _refus("navigateur.page", {})
cas("la garde peut TOUT retenir", not _ok, detail=_motif)
cas("… et ce n'est pas présenté comme une panne",
    "pas une erreur technique" in _motif, detail=_motif)
_sans = crel.executeur_compose(_FauxRelais(set()),
                               maison=lambda n, _a: (True, "X"))
egal("sans garde, rien ne change", _sans("navigateur.page", {}), (True, "X"))
_echoue = crel.executeur_compose(_FauxRelais(set()),
                                 maison=lambda n, _a: (False, "raté"),
                                 garde=lambda s, g, t: None)
egal("un appel qui ÉCHOUE n'est pas repassé à la garde",
     _echoue("navigateur.page", {}), (False, "raté"))

src_garde = inspect.getsource(vag.VoiceAgentGUI._garde_remontee)
cas("la garde compose avec la politique générale",
    "mode_effectif" in src_garde)
cas("… et le cran reste un plancher",
    "CRANS_IMPOSANT_CAVIARDAGE" in src_garde)
cas("« confidentialiser » y ouvre l'outil",
    "_confidentialiser(genre" in src_garde)
cas("« désactivé » y retient tout", "return None" in src_garde)
# Playwright ne remonte QUE du texte : le relais ne garde que les blocs
# `type: "text"`. Lui offrir une politique d'image serait promettre un réglage
# qui ne peut pas se déclencher.
egal("playwright n'annonce que le texte",
     vag.VoiceAgentGUI.MCP_GENRES["playwright"], ("texte",))
src_stdio = inspect.getsource(crel.ServeurStdio.appeler)
cas("… et c'est vérifiable dans le relais",
    'b.get("type") == "text"' in src_stdio,
    detail="une capture prise par ce serveur n'arrive jamais jusqu'ici")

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
