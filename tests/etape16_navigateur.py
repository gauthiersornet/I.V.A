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
"""Acceptation de MCP/navigateur — étape 16.

Un navigateur piloté par le modèle est le mod le plus puissant de
l'application : il atteint tout le web, il agit sur des sites, et il ramène du
contenu que personne n'a choisi. Ce banc n'éprouve pas « est-ce que ça
navigue » — cela se voit en séance, et c'est mesuré ailleurs. Il éprouve les
quatre choses qui protègent, et qui se prouvent hors ligne :

  • **la liste BLANCHE de schémas.** `file://` ferait du navigateur un lecteur
    du disque, hors de tout droit du poste ; `javascript:` exécuterait du code
    dans la page. Une liste noire oublierait toujours un schéma — il en existe
    des dizaines — et il suffit d'un oubli ;
  • **le contenu remonte en PIÈCE, jamais en compte rendu.** Le `texte` d'un
    résultat ne traverse le sas que pour les outils cochés ; une page web
    passée par là serait le trou par lequel tout arrive au modèle sans filtre ;
  • **l'aperçu NOMME LE SITE.** Le même « Confirmer » achète un billet ou vide
    un panier selon l'hôte. Accorder sans savoir chez qui, c'est accorder à
    l'aveugle ;
  • **le navigateur de l'agent n'est PAS celui du cerveau.** Partager le profil
    ferait dérouter la conversation Copilot au premier `page_ouvrir` — le
    cerveau se saborderait lui-même.

Aucune page n'est ouverte : le pilote est doublé, et la page avec.

    python tests/etape16_navigateur.py
"""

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


MUET = logging.getLogger("banc.navigateur.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "MCP" / "navigateur"


def charger():
    """Comme le registre le fait : le dossier devient un PAQUET."""
    spec = importlib.util.spec_from_file_location(
        "_banc_mcp_navigateur", DOSSIER / "mod.py",
        submodule_search_locations=[str(DOSSIER)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["_banc_mcp_navigateur"] = module
    spec.loader.exec_module(module)
    return module


# ============================================================================
# Les doublures
# ============================================================================
class FauxHote(ct.Hote):
    def __init__(self, reglages=None):
        self._reglages = dict(reglages or {})

    def reglage(self, cle, defaut=None):
        return self._reglages.get(cle, defaut)

    def ressource(self, cle): return None
    def capturer_ecran(self, ecrans=""): return None
    def montrer_zone(self, *a, **k): return False, ""
    def ecrire_presse(self, *a, **k): return False, ""
    def demander_autorisation(self, *a, **k): return ct.Reponse(accorde=True)
    def arbitrer(self, *a, **k): return None
    def secret(self, *a, **k): return None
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


class FausseCible:
    def __init__(self, combien=1, page=None):
        self._combien = combien
        self._page = page
        self.clics = 0
        self.rempli = None

    def count(self): return self._combien

    @property
    def first(self): return self

    def click(self, timeout=None):
        self.clics += 1
        if self._page is not None:
            self._page.url = self._page.apres_clic

    def fill(self, valeur, timeout=None): self.rempli = valeur


class FaussePage:
    """Ce que Playwright rendrait. Rien de plus."""

    def __init__(self, url="https://exemple.fr/a", titre="Titre",
                 corps="Du texte de page.", trouve=1):
        self.url = url
        self.apres_clic = url
        self._titre = titre
        self._corps = corps
        self._trouve = trouve
        self.alle = None
        self.capture_pleine = None

    def goto(self, url, wait_until=None, timeout=None):
        self.alle = url
        self.url = url

    def title(self): return self._titre
    def inner_text(self, sel): return self._corps

    def screenshot(self, full_page=False, type="png"):
        self.capture_pleine = full_page
        return b"\x89PNG-faux"

    def locator(self, sel): return FausseCible(self._trouve, self)
    def get_by_text(self, quoi, exact=False): return FausseCible(self._trouve,
                                                                self)
    def get_by_role(self, role, name=""): return FausseCible(0, self)
    def get_by_label(self, quoi): return FausseCible(0, self)
    def get_by_placeholder(self, quoi): return FausseCible(0, self)
    def wait_for_timeout(self, ms): pass


class FauxPilote:
    def __init__(self, page=None, ouvert=True):
        self.page = page or FaussePage()
        self.ouvert = ouvert
        self.ferme = False

    def sur(self, geste, delai=None, page_neuve=False, relancer=True):
        self.demandes = getattr(self, "demandes", []) + [
            {"page_neuve": page_neuve, "relancer": relancer}]
        if getattr(self, "leve", None) is not None:
            raise self.leve
        return geste(self.page)

    def fermer(self): self.ferme = True


def monter(reglages=None, page=None, ouvert=True):
    mod = charger()
    s = mod.Mod({}, FauxHote(reglages))
    s._pilote = FauxPilote(page, ouvert)
    return mod, s


# ============================================================================
print("— A. Le manifeste et le catalogue se répondent —")
# ============================================================================
m = mf.lire(DOSSIER / "manifeste.json")
cas("le manifeste est valide", m.valide, detail=str(m.erreurs))
mod = charger()
cas("la classe d'entrée est bien un ServiceMCP",
    issubclass(mod.Mod, ct.ServiceMCP))

declares = {d.cle for d in m.droits}
service = mod.Mod({}, FauxHote())
outils = [ct.normaliser_outil(dict(o)) for o in service.outils()]
egal("six outils", len(outils), 6)

# DÉCLARÉ ⇒ EMPLOYÉ, ET RÉCIPROQUEMENT. Un droit employé mais non déclaré ne
# s'affiche nulle part : il n'a pas de ligne dans l'onglet, donc pas de réglage,
# donc il tombe au défaut sans que personne puisse le voir (§ 3.2). Un droit
# déclaré mais employé par aucun outil est un réglage imaginaire (invariant 7).
employes = {d for o in outils for d in o["droits"]}
egal("aucun outil n'emploie un droit non déclaré", employes - declares, set())
egal("aucun droit déclaré ne dort", declares - employes, set())

for o in outils:
    if o["genre_retour"] in (ct.TEXTE, ct.IMAGE):
        cas(f"« {o['nom'] } » déclare son origine — le sas range par là",
            bool(o.get("origine")), detail=repr(o.get("origine")))

agissants = [o for o in outils if o["nom"] in ("page_cliquer", "page_remplir")]
for o in agissants:
    cas(f"« {o['nom']} » n'est JAMAIS mémorisable : un blanc-seing accorderait "
        f"toutes les pages à venir en en ayant lu une seule",
        not o["memorisable"])
    cas(f"… et il EXIGE un aperçu", o["exige_apercu"])
    egal(f"… sa portée est sortante", o["portee"], ct.SORTANTE)

# ============================================================================
print()
print("— B. La liste BLANCHE de schémas —")
# ============================================================================
_, s = monter()
for url, doit_refuser in (("file:///C:/Windows/win.ini", True),
                          ("javascript:alert(1)", True),
                          ("about:blank", True),
                          ("view-source:https://x.fr", True),
                          ("edge://settings", True),
                          ("blob:https://x.fr/1234", True),
                          ("", True),
                          ("http://exemple.fr", False),
                          ("https://exemple.fr/a?b=1", False)):
    e = s.evaluer("page_ouvrir", {"url": url})
    cas(f"« {url or '(vide)'} » "
        + ("est refusé" if doit_refuser else "passe"),
        bool(e.refus) is doit_refuser, detail=repr(e.refus[:60]))

e = s.evaluer("page_ouvrir", {"url": "exemple.fr"})
cas("une adresse sans schéma se complète en https plutôt que d'être refusée — "
    "refuser apprendrait au modèle à préfixer « http:// », le mauvais réflexe",
    not e.refus and "https://exemple.fr" in e.apercu, detail=e.apercu)
cas("… et l'aperçu NOMME LE SITE, pas seulement l'adresse",
    "exemple.fr" in e.apercu and "site" in e.apercu, detail=e.apercu)

# LA GARDE SE REJUGE À L'EXÉCUTION. `evaluer()` peut être court-circuité par un
# appelant qui ne l'implémente pas : la liste blanche est alors la seule chose
# entre le modèle et le disque.
r = s.appeler("page_ouvrir", {"url": "file:///C:/Windows/win.ini"})
cas("et `appeler()` REJUGE le schéma — `evaluer()` n'est pas une garde, c'est "
    "un avis", not r.ok and "file:" in r.motif, detail=r.motif)
egal("… et rien n'a été demandé à la page", s._pilote.page.alle, None)

# ============================================================================
print()
print("— C. Le contenu remonte en PIÈCE, jamais en compte rendu —")
# ============================================================================
_, s = monter({"borne_texte": 20000},
              FaussePage(url="https://secret.fr/x", titre="Fiche",
                         corps="NUMÉRO DE DOSSIER 4417"))
r = s.appeler("page_lire", {})
cas("lire rend une pièce", r.ok and len(r.pieces) == 1, detail=str(r))
egal("… de genre texte", r.pieces[0].genre, ct.TEXTE)
egal("… d'origine « navigateur », pour que le sas sache d'où ça vient",
     r.pieces[0].origine, "navigateur")
cas("… et le CONTENU n'est PAS dans le compte rendu : `texte` dit ce qui s'est "
    "passé, la donnée passe par le sas",
    "4417" not in (r.texte or ""), detail=r.texte)

_, s = monter({"borne_texte": 10}, FaussePage(corps="a" * 500))
r = s.appeler("page_lire", {})
egal("le texte se borne — une page entière noierait le tour",
     len(r.pieces[0].texte), 10)
cas("… et le compte rendu le DIT plutôt que de tronquer en silence",
     "tronqué" in r.texte, detail=r.texte)

_, s = monter(page=FaussePage(corps="   \n  "))
r = s.appeler("page_lire", {})
cas("une page sans texte n'est pas une panne : on le dit, et l'on propose la "
    "capture", not r.ok and "page_voir" in r.motif, detail=r.motif)

_, s = monter(page=FaussePage(url="https://img.fr/p"))
r = s.appeler("page_voir", {})
egal("voir rend une pièce image", r.pieces[0].genre, ct.IMAGE)
egal("… nommée d'après le site", r.pieces[0].nom, "img.fr.png")
egal("… la page entière n'est PAS le défaut", s._pilote.page.capture_pleine,
     False)
_, s = monter(page=FaussePage())
s.appeler("page_voir", {"entiere": "oui"})
egal("… et « oui » la demande", s._pilote.page.capture_pleine, True)

# ============================================================================
print()
print("— D. Agir : on dit CHEZ QUI —")
# ============================================================================
_, s = monter(ouvert=False)
e = s.evaluer("page_cliquer", {"quoi": "Confirmer"})
cas("cliquer sans page ouverte est refusé AVANT la question, et le motif dit "
    "quoi faire", "page_ouvrir" in e.refus, detail=e.refus)

_, s = monter(page=FaussePage(url="https://banque.fr/virement"))
e = s.evaluer("page_cliquer", {"quoi": "Confirmer"})
cas("l'aperçu d'un clic nomme le SITE : le même « Confirmer » n'a pas le même "
    "effet chez deux hôtes", "banque.fr" in e.apercu, detail=e.apercu)
egal("… sans le refuser", e.refus, "")
e = s.evaluer("page_cliquer", {"quoi": "  "})
cas("un clic sans cible est refusé", bool(e.refus), detail=e.refus)

e = s.evaluer("page_remplir", {"champ": "Montant", "valeur": "9000"})
cas("l'aperçu d'un remplissage montre le champ, LA VALEUR, et le site",
    all(x in e.apercu for x in ("Montant", "9000", "banque.fr")),
    detail=e.apercu)
e = s.evaluer("page_remplir", {"champ": "", "valeur": "x"})
cas("… sans champ, refusé", bool(e.refus), detail=e.refus)
_, s2 = monter({"borne_texte": 5}, FaussePage())
e = s2.evaluer("page_remplir", {"champ": "c", "valeur": "beaucoup trop long"})
cas("… et la valeur se borne", "borne" in e.refus, detail=e.refus)

_, s = monter(page=FaussePage(url="https://a.fr/1", trouve=1))
s._pilote.page.apres_clic = "https://a.fr/2"
r = s.appeler("page_cliquer", {"quoi": "Suivant"})
cas("un clic qui change de page le DIT — sans quoi le modèle raisonne sur la "
    "page d'avant", r.ok and "a changé" in r.texte, detail=r.texte)

_, s = monter(page=FaussePage(trouve=0))
r = s.appeler("page_cliquer", {"quoi": "Absent"})
cas("un élément introuvable n'est pas une panne : on dit quoi faire",
    not r.ok and "page_lire" in r.motif, detail=r.motif)

_, s = monter(page=FaussePage(trouve=1))
r = s.appeler("page_remplir", {"champ": "Nom", "valeur": "Gauthier"})
cas("remplir ne VALIDE pas, et le compte rendu le dit — sinon le modèle croit "
    "avoir soumis", r.ok and "rien n'est validé" in r.texte, detail=r.texte)

# ============================================================================
print()
print("— E. Le navigateur de l'agent n'est PAS celui du cerveau —")
# ============================================================================
# LA RAISON D'ÊTRE DU MOD. Le connecteur Copilot tient un Edge sur une
# conversation ; partager profil ou contexte ferait dérouter cette conversation
# au premier `page_ouvrir`, et le cerveau se saborderait lui-même.
_src_pilote = (DOSSIER / "pilote.py").read_text(encoding="utf-8")
_src_mod = (DOSSIER / "mod.py").read_text(encoding="utf-8")
cas("le pilote n'importe RIEN du connecteur : une dépendance vers les "
    "entrailles d'un cerveau casserait au premier remaniement, et le registre "
    "charge d'ailleurs chaque mod isolément",
    "AIConnector" not in _src_pilote and "AIConnector" not in _src_mod)
cas("il ouvre son PROPRE profil, réglable et distinct",
    "user_data_dir" in _src_pilote and "profil" in _src_mod)
_defaut = next(c for c in m.config if c["cle"] == "profil")["defaut"]
cas("… et son défaut ne peut pas tomber sur celui du cerveau "
    "(profils_navigateur/copilot)", "copilot" not in _defaut,
    detail=_defaut)
egal("la fenêtre est VISIBLE par défaut : un agent qui pilote un navigateur "
     "invisible agit sans que rien ne se voie",
     next(c for c in m.config if c["cle"] == "visible")["defaut"], True)

# ============================================================================
print()
print("— F. Rien ne s'ouvre avant qu'on le demande —")
# ============================================================================
mod2 = charger()
s = mod2.Mod({}, FauxHote())
ok, dit = s.demarrer()
cas("démarrer n'ouvre AUCUN navigateur : Edge au lancement de chaque session, "
    "pour un mod dont on ne se servira peut-être pas, c'est plusieurs secondes "
    "et une fenêtre que personne n'a demandée",
    ok and s._pilote is None, detail=dit)
egal("… et l'état le dit sans mentir", s.etat()["ouvert"], False)
r = s.appeler("page_etat", {})
cas("« page_etat » répond sans rien ouvrir", r.ok and s._pilote is None,
    detail=r.texte)

_, s = monter()
s.fermer()
cas("fermer referme le pilote et le lâche", s._pilote is None)

r = mod2.Mod({}, FauxHote()).appeler("page_inexistante", {})
cas("un outil inconnu est refusé, avec son nom", not r.ok and
    "page_inexistante" in r.motif, detail=r.motif)


# ============================================================================
print()
print("— G. QUELQU'UN FERME LA FENÊTRE : le navigateur se rouvre —")
# ============================================================================
# CONSTATÉ le 2026-09-29 : « une fois que Playwright a été utilisé puis fermé
# par l'utilisateur, il reste bloqué, impossible de le rouvrir ». Reproduit
# sur un vrai Edge : le FIL du pilote vivait toujours, donc `ouvert` disait
# vrai, et chaque geste — y compris « ouvre cette page » — tombait sur
# « Target page, context or browser has been closed », jusqu'à la fin de la
# séance. Ici Playwright est DOUBLÉ : on éprouve ce que le pilote décide.
import types as _types                                            # noqa: E402

_pilote_mod = sys.modules[mod2.Pilote.__module__]
_FERMEE = "Target page, context or browser has been closed"


class _PageDouble:
    def __init__(self, contexte, titre="page"):
        self.contexte, self.titre, self.fermee = contexte, titre, False
        self.url = "about:blank"

    def is_closed(self):
        # COMME LE VRAI : un drapeau local, qui ne sait rien tant qu'on n'a
        # pas parlé au navigateur. Il ne dit « fermée » que pour l'onglet.
        return self.fermee

    def title(self):
        if self.fermee or self.contexte.mort:
            raise RuntimeError(f"Page.title: {_FERMEE}")
        return self.titre

    def goto(self, url, **_):
        if self.fermee or self.contexte.mort:
            raise RuntimeError(f"Page.goto: {_FERMEE}")
        self.url = self.titre = url


class _ContexteDouble:
    def __init__(self):
        self.mort = False
        self.pages = [_PageDouble(self)]
        self.fermetures = 0

    def new_page(self):
        self.pages.append(_PageDouble(self))
        return self.pages[-1]

    def close(self):
        self.fermetures += 1


class _PlaywrightDouble:
    def __init__(self):
        self.lances = []
        self.refuse = False
        self.chromium = _types.SimpleNamespace(
            launch_persistent_context=self._lancer)

    def _lancer(self, **_):
        if self.refuse:
            raise RuntimeError("Edge introuvable")
        self.lances.append(_ContexteDouble())
        return self.lances[-1]

    def start(self): return self
    def stop(self): pass


def _pilote_double():
    pw = _PlaywrightDouble()
    faux = _types.ModuleType("playwright.sync_api")
    faux.sync_playwright = lambda: pw
    paquet = _types.ModuleType("playwright")
    paquet.sync_api = faux
    sys.modules["playwright"], sys.modules["playwright.sync_api"] = paquet, faux
    p = _pilote_mod.Pilote(profil=Path(tempfile.mkdtemp()) / "profil",
                           visible=False, journal=MUET)
    return p, pw


import tempfile                                                   # noqa: E402

MUET = logging.getLogger("banc.navigateur.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
_vrais = {k: sys.modules.get(k) for k in ("playwright",
                                          "playwright.sync_api")}


def _aller(page):
    page.goto("https://a.fr")
    return page.title()


def _lire(page):
    return page.title()


def _leve(f):
    try:
        f()
    except Exception as e:                                    # noqa: BLE001
        return e
    return None


try:
    p, pw = _pilote_double()
    egal("le pilote ouvre, et va où on lui dit",
         p.sur(_aller, page_neuve=True), "https://a.fr")
    egal("… un seul navigateur lancé", len(pw.lances), 1)

    pw.lances[-1].mort = True                       # LA CROIX
    cas("juste après la croix, `is_closed()` dit encore « ouverte » : c'est "
        "pourquoi le pilote pose une vraie question à la page",
        not p.page.is_closed())
    e = _leve(lambda: p.sur(_lire, relancer=False))
    cas("demander l'état NE ROUVRE PAS — une fenêtre qu'on vient de fermer "
        "ne doit pas resurgir pour une question",
        isinstance(e, _pilote_mod.NavigateurFerme) and len(pw.lances) == 1,
        detail=f"{e!r}, {len(pw.lances)} lancé(s)")
    egal("… et `ouvert` cesse de mentir", p.ouvert, False)

    e = _leve(lambda: p.sur(_lire))
    cas("relire la page perdue : le navigateur se rouvre, et le geste dit que "
        "la page est PERDUE — lire une page vide ferait croire le site vide",
        isinstance(e, _pilote_mod.NavigateurFerme)
        and "page_ouvrir" in str(e) and len(pw.lances) == 2,
        detail=f"{e!r}, {len(pw.lances)} lancé(s)")
    egal("… il est rouvert", p.ouvert, True)
    egal("« ouvre cette page » sort du blocage", p.sur(_aller,
                                                       page_neuve=True),
         "https://a.fr")
    egal("… sans relancer une fois de plus", len(pw.lances), 2)

    pw.lances[-1].mort = True
    egal("fermé une SECONDE fois : « ouvre cette page » rouvre directement",
         p.sur(_aller, page_neuve=True), "https://a.fr")
    egal("… un troisième navigateur", len(pw.lances), 3)

    def _qui_tombe(page):
        page.contexte.mort = True
        return page.title()

    e = _leve(lambda: p.sur(_qui_tombe))
    cas("fermé PENDANT un geste : un refus lisible, pas l'erreur brute de "
        "Playwright", isinstance(e, _pilote_mod.NavigateurFerme)
        and "has been closed" not in str(e), detail=repr(e))
    egal("… et le geste suivant rouvre", p.sur(_aller, page_neuve=True),
         "https://a.fr")

    c = pw.lances[-1]
    autre = c.new_page()
    p.page.fermee = True                            # L'ONGLET SEUL
    n = len(pw.lances)
    egal("l'onglet seul est fermé, la fenêtre reste : le pilote prend "
         "l'autre onglet", p.sur(_lire), "page")
    cas("… sans relancer le navigateur",
        len(pw.lances) == n and p.page is autre)

    pw.lances[-1].mort = True
    pw.refuse = True
    e = _leve(lambda: p.sur(_aller, page_neuve=True))
    cas("un navigateur qui ne se rouvre pas : le motif le dit",
        isinstance(e, _pilote_mod.NavigateurFerme)
        and "Edge introuvable" in str(e), detail=repr(e))
    pw.refuse = False
    egal("… et le geste suivant RETENTE — le pilote ne reste pas fâché",
         p.sur(_aller, page_neuve=True), "https://a.fr")
    p.fermer()
    egal("fermer referme tout", p.ouvert, False)
finally:
    for k, v in _vrais.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v

# Le mod, par-dessus : ce que le MODÈLE reçoit.
_, s = monter()
s.appeler("page_ouvrir", {"url": "https://exemple.fr"})
egal("« page_ouvrir » se déclare sans besoin de la page d'avant",
     s._pilote.demandes[-1]["page_neuve"], True)
s.appeler("page_lire", {})
egal("… « page_lire » non : elle lit la page qui est LÀ",
     s._pilote.demandes[-1]["page_neuve"], False)
s.appeler("page_etat", {})
egal("« page_etat » demande à ne rien rouvrir",
     s._pilote.demandes[-1]["relancer"], False)
s._pilote.leve = _pilote_mod.NavigateurFerme(
    "le navigateur avait été fermé : il est rouvert, mais la page est perdue "
    "— « page_ouvrir » d'abord")
r = s.appeler("page_lire", {})
cas("une page perdue arrive au modèle comme un REFUS qui dit quoi faire",
    not r.ok and "page_ouvrir" in (r.motif or r.texte or ""),
    detail=f"{r.motif!r} / {r.texte!r}")
s._pilote.leve = _pilote_mod.NavigateurFerme("le navigateur est fermé")
r = s.appeler("page_etat", {})
cas("… et « page_etat » répond « fermé », sans échouer",
    r.ok and "fermé" in r.texte, detail=r.texte)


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
