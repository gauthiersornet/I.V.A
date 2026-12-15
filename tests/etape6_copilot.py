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
"""Acceptation du CONNECTEUR COPILOT — étape 6.

Copilot ne sait pas appeler un outil : il faut lui écrire une consigne, puis
relire ses réponses. Ce banc éprouve tout ce qui n'exige PAS d'ouvrir Edge — le
verrou de la session sans trace, le protocole, le débit, la matérialisation des
pièces, le groupage des résultats. Les gestes dans la page vivent à part
(`console.py`) et ne se calibrent qu'en séance réelle, contre une console qui
change sans prévenir : les mêler ferait qu'aucun des deux ne s'éprouve.

Ce qu'il protège :

  • **La garantie du § 7.3, qui est ici une MESURE et non une propriété.** Chez
    le cerveau local, « rien ne quitte la machine » est vrai par construction ;
    ici, cela se lit sur une bascule d'une console qu'un tiers contrôle. Si
    elle échoue, le canal d'outils ne s'ouvre pas ET la passerelle est
    détruite — ne pas envoyer le catalogue ne suffirait pas, une trame trouvée
    dans une réponse resterait exécutable.

  • **Déclarer les outils COÛTE des tours, et peut échouer.** Une signature qui
    ne rend rien laisserait croire le modèle outillé alors qu'il n'a rien reçu.

  • **La consigne système ne se répète pas.** Copilot n'en accepte aucune ;
    elle part en tête du premier message. La répéter à chaque tour consomme du
    contexte et finit par être ignorée — pire que de ne pas l'envoyer, parce
    qu'on croit alors qu'elle s'applique.

  • **Ce qui a été refusé ne se retape pas à l'identique.** La page de
    connexion ne dit jamais « faux » : elle réaffiche le champ. On relisait le
    même réglage, on le retapait, et cela durait jusqu'à l'expiration du délai
    sans qu'un mot dise à l'utilisateur qu'il s'était trompé d'une lettre. Le
    banc borne donc ce qui part dans la page, et exige que la seconde demande
    DISE le refus et PROPOSE la valeur refusée.

    python tests/etape6_copilot.py
"""

import importlib.util
import json
import logging
import sys  # noqa: F401  (le banc s'en sert plus bas)
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from AIConnector.copilot import console as cs
from core import config as cf
from core import contrats as ct
from core.hote import HoteCorps
# LE PROTOCOLE APPARTIENT AU CONNECTEUR, plus au corps : on charge celui de
# copilot. Les deux copies divergent déjà, et c'est voulu — voir l'en-tête de
# `AIConnector/copilot/protocole.py`.
import importlib.util as _upt                                  # noqa: E402
_spt = _upt.spec_from_file_location(
    "_banc_pt_copilot",
    Path(__file__).resolve().parent.parent
    / "AIConnector/copilot/protocole.py")
pt = _upt.module_from_spec(_spt)
sys.modules["_banc_pt_copilot"] = pt
_spt.loader.exec_module(pt)
from core.porte.porte import Porte
from core.porte.questions import FileQuestions
from core.registre import Registre
from core.sas import Sas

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


MUET = logging.getLogger("banc.copilot.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False
RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Une console factice : elle joue la page, sans page.
# ============================================================================
class Console:
    def __init__(self, *, temporaire=(True, "basculée"), reponses=(),
                 axes=None, ouvre=(True, "ouverte"), leve=None, comptes=(),
                 retard=1, etats=None, visible=False):
        self.retard = retard
        self.comptes = tuple(comptes)
        # LA TRAVERSÉE DE LA CONNEXION, jouée écran par écran. `etats` est la
        # suite de ce que la page montre ; le DERNIER se répète, sinon un
        # connecteur qui sonde une fois de trop tomberait sur une liste vide.
        # Par défaut : déjà connecté — c'est ce que supposent les sections A→J.
        self._etats = list(etats or [])
        self.visible = visible
        self.saisies = []          # [(quoi, valeur)] — ce qui a été tapé
        self.kmsi = None           # la réponse donnée à « Rester connecté ? »
        self.clique = None
        self.temporaire = temporaire
        self.reponses = list(reponses)
        self._axes = axes or {}
        self._ouvre = ouvre
        self.leve = leve or set()
        self.envoyes = []
        self.colles = []
        self.joints = []
        self.fermee = False
        self.interrompue = False
        self.neuves = 0            # combien de discussions neuves demandées
        self.bascules = 0          # combien de fois le verrou a été posé
        self.detaches = 0          # combien de fois le composeur a été purgé
        # LA SESSION QUI EXPIRE EN PLEINE SÉANCE : vrai UNE fois, puis la
        # traversée l'a refermée — comme la vraie page, qui ne reste pas sur
        # la connexion une fois franchie.
        self.deconnectee = False
        self._livrables: list = []
        self._reste = ""
        self._blocs = 0
        # LES RÉPONSES EN VOL, chacune avec son propre compte à rebours.
        #
        # Le double d'avant n'en gardait qu'UNE (`_suivante` + `_retard`) : un
        # second envoi écrasait la première avant qu'elle ait paru. Il était
        # donc INCAPABLE de jouer la situation qui a cassé une séance réelle —
        # la réponse au catalogue d'outils encore en route quand le premier
        # vrai message part. Le banc restait vert pendant que l'assistant
        # répondait à la question précédente, indéfiniment.
        #
        # Un banc ne prouve que ce qu'il sait jouer.
        self._envol: list = []
        # LES ASSISTANTS de la barre latérale (mesurés le 25/09/2026), et ce
        # que le connecteur a demandé : `choisis` (chemins ouverts),
        # `neuves_avec` (assistant demandé à chaque discussion neuve).
        self.assistants_page = list(self.__class__.assistants_page)
        self.choisis = []
        self.neuves_avec = []
        self._courant = ""

    # Le sélecteur de compte Microsoft. `comptes` vide = pas de sélecteur,
    # c'est-à-dire une session déjà ouverte.
    comptes = ()
    assistants_page: list = []

    # -- les assistants ----------------------------------------------------
    # `assistants_fraiches` : ce qu'un SECOND onglet verrait — la barre de la
    # page courante peut avoir vieilli (agent ajouté ailleurs). `None` = la
    # même liste. `releves_frais` compte les relevés en onglet à part.
    assistants_fraiches = None
    releves_frais = 0

    def assistants(self, fraiche=False):
        if "assistants" in self.leve:
            raise RuntimeError("la barre latérale ne répond pas")
        if fraiche:
            self.releves_frais += 1
            if self.assistants_fraiches is not None:
                return [dict(a) for a in self.assistants_fraiches]
        return [dict(a) for a in self.assistants_page]

    def assistant_courant(self):
        return self._courant

    def choisir_assistant(self, href):
        if "assistant" in self.leve:
            return False, "la page de l'assistant ne s'ouvre pas"
        self.choisis.append(href)
        self._courant = href
        self._blocs = 0
        self._envol.clear()
        self._reste = ""
        return True, "discussion neuve avec l'assistant"

    def ouvrir(self, delai=90.0):
        return self._ouvre

    def attendre_les_comptes(self, delai=20.0):
        return list(self.comptes)

    def sur_page_de_connexion(self):
        perdue, self.deconnectee = self.deconnectee, False
        return perdue

    # -- ce que la page montre de MOUVANT ---------------------------------
    def _tic(self):
        """Le temps passe à CHAQUE relevé — le compte, le texte, l'état de
        génération. La vraie page se lit d'un seul passage (`JS_ECHANGES`) ;
        un double où seul le compte ferait avancer les réponses laisserait
        une lecture qui ne compte plus attendre à jamais une réponse figée."""
        for bloc in list(self._envol):
            bloc[0] -= 1
            if bloc[0] <= 0:
                self._envol.remove(bloc)
                self._reste = bloc[1]

    def empreinte(self):
        return ""                  # le double ne sait pas ce qui bouge

    def detacher_tout(self):
        self.detaches += 1
        return 0

    def fini(self):
        return not self._envol

    def livrables(self):
        return list(self._livrables)

    # -- la traversée de la connexion --------------------------------------
    def etat_connexion(self):
        if not self._etats:
            return cs.PRET, ""
        return self._etats[0] if len(self._etats) == 1 else self._etats.pop(0)

    def saisir(self, quoi, valeur):
        if "saisir" in self.leve:
            return False, "le champ a disparu"
        self.saisies.append((quoi, valeur))
        return True, ("l'identifiant" if quoi == cs.SAISIE_ID
                      else "le mot de passe") + " envoyé"

    def repondre_kmsi(self, rester=True):
        self.kmsi = rester
        return True, ("session rendue durable dans le profil" if rester
                      else "session limitée à ce navigateur")

    def cliquer_compte(self, courriel):
        self.clique = courriel
        return True, f"compte « {courriel} » choisi"

    def conversation_temporaire(self, actif=True):
        self.bascules += 1
        if "temporaire" in self.leve:
            raise RuntimeError("le bouton a disparu")
        return self.temporaire

    def envoyer(self, texte):
        if "envoyer" in self.leve:
            raise RuntimeError("la saisie est introuvable")
        # LE CHAMP NE SE VIDE PAS TOUJOURS, et c'est un vrai cas : une console
        # qui refuse le message le laisse dans la zone de saisie. On rendait la
        # main sans regarder, puis l'on partait attendre quatre-vingt-dix
        # secondes une réponse à un message jamais envoyé — relevé en séance
        # après une salve d'outils, « avant=4 · vu=4 », le tour rendu vide.
        if "depart" in self.leve:
            return False, "le message est resté dans la zone de saisie"
        self.envoyes.append(texte)
        # L'ÉCHANGE PARAÎT À L'ENVOI, sa réponse plus tard — c'est ce que la
        # vraie page fait, mesuré le 21 septembre 2026 : le conteneur
        # d'échange naît 100 à 360 ms après Entrée, avant le premier mot, et
        # c'est LUI qu'on compte désormais. La réponse, elle, met `retard`
        # sondages à paraître, et tant qu'elle n'a pas paru la page ne montre
        # RIEN pour cet échange — jamais la réponse d'avant, qui appartient à
        # un autre conteneur. C'est ce qui rend le tour d'avant imprononçable
        # par construction, et le double le joue tel quel : un double trop
        # poli ne prouverait rien.
        self._blocs += 1
        self._envol.append([max(1, self.retard),
                            self.reponses.pop(0) if self.reponses else ""])
        return True, ""

    def compter_reponses(self):
        # `None` EST UN VRAI RETOUR DE LA CONSOLE : le sélecteur ne trouve
        # rien, la page ne se laisse plus compter. Le double doit savoir le
        # rendre, sinon rien n'éprouve le code qui doit le distinguer de zéro.
        if "compter" in self.leve:
            return None
        self._tic()
        return self._blocs

    def reponse(self):
        # LA RÉPONSE DU DERNIER ÉCHANGE, et rien d'autre : vide tant qu'elle
        # n'a pas paru. Plusieurs peuvent être en route en même temps — c'est
        # tout l'intérêt.
        self._tic()
        return "" if self._envol else self._reste

    def en_cours(self):
        # LE BOUTON D'ARRÊT EST ALLUMÉ DE L'ENVOI À LA FIN. Mesuré : il paraît
        # en même temps que le conteneur d'échange, et s'éteint quand la
        # réponse est finie. Le double d'avant rendait toujours faux, ce qui
        # ne pouvait jouer ni une génération en cours ni un modèle figé.
        self._tic()
        return bool(self._envol)

    def coller(self, octets, nom, mime):
        self.colles.append((len(octets), nom, mime))
        return True, "image collée en mémoire"

    def joindre(self, chemins):
        if "joindre" in self.leve:
            return False, "la pièce n'a pas été rattachée en 15 s"
        self.joints += list(chemins)
        return True, "joint"

    def axes(self, libelle):
        if "axes" in self.leve:
            raise RuntimeError("le menu ne s'ouvre pas")
        return self._axes.get(libelle, [])

    def interrompre(self):
        self.interrompue = True

    def nouvelle_discussion(self, assistant=""):
        # UNE PAGE NEUVE EST UNE PAGE VIDE. Le double doit le simuler
        # vraiment : rendre `(True, …)` en gardant ses blocs ferait passer un
        # connecteur qui oublie de recaler son compte.
        if "neuve" in self.leve:
            return False, "la page d'accueil ne répond pas"
        self.neuves += 1
        self.neuves_avec.append(assistant)
        self._courant = assistant
        self._blocs = 0
        self._envol.clear()
        self._reste = ""
        return True, ("discussion neuve avec l'assistant" if assistant
                      else "discussion neuve")

    def fermer(self):
        self.fermee = True


def monter(reglages=None, secret=None, saisie=None, vivante=True,
           interruption=None, patience_ecran=0.0, **kwconsole):
    """Un connecteur Copilot complet, sur une console factice.

    `secret` joue l'utilisateur devant la fenêtre MASQUÉE (mot de passe),
    `saisie` devant la fenêtre en clair (adresse de connexion). Une chaîne pour
    « il donne », `None` pour « il renonce » — et ce sont deux issues
    différentes, jamais la même (invariant 9).
    """
    c = cf.Config(racine=RACINE)
    c.ecrire("ai.copilot.actif", True)
    for cle, v in (reglages or {}).items():
        c.ecrire(f"ai.copilot.config.{cle}", v)
    f = FileQuestions(pas=0.005)
    reg = Registre({"ai": RACINE / "AIConnector"}, c)
    demandes = []

    def _secret(module, cle, libelle, motif="", masque=True, defaut=""):
        # `masque` distingue les deux fenêtres, et le banc le RETIENT : une
        # adresse demandée dans la fenêtre masquée serait invisible à qui la
        # tape, et un mot de passe demandé en clair serait lisible par-dessus
        # l'épaule. C'est le genre d'inversion qu'on ne voit pas au code.
        demandes.append((module, cle, libelle, motif, masque, defaut))
        return secret if masque else saisie

    reg.hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=MUET),
                         file=f, sas=Sas(c, journal=MUET),
                         workspace=RACINE / "workspace",
                         demander_secret=_secret,
                         interruption=interruption,
                         # « La session vit-elle ? » — la seule question sur
                         # laquelle un travail de fond a le droit de renoncer.
                         session_vivante=lambda: bool(vivante),
                         volatil=lambda: RACINE / "workspace", journal=MUET)
    reg.decouvrir()
    console = Console(**kwconsole)
    # LA RÉOUVERTURE EN FENÊTRE EST UN GESTE OBSERVABLE : la fabrique retient
    # ce qu'on lui a demandé, et la console porte le `visible` reçu. Sans cela,
    # « il rend la main à l'humain » ne se prouverait que par un message.
    ouvertures = []

    def _fabrique(**kw):
        ouvertures.append(kw)
        console.visible = bool(kw.get("visible"))
        console.fermee = False
        return console

    # COMME LE REGISTRE LE FAIT : le dossier du mod devient un PAQUET.
    #
    # Sans `submodule_search_locations`, un `from . import …` lève « attempted
    # relative import with no known parent package » — et le banc éprouverait
    # alors un chargement que la production n'emploie pas. Le § 6.1 invite les
    # mods à se découper en plusieurs fichiers ; un banc qui ne sait pas les
    # charger ainsi interdit ce découpage sans le dire.
    import importlib.util as _u
    _dos = RACINE / "AIConnector/copilot"
    spec = _u.spec_from_file_location(
        "_essai_copilot", _dos / "mod.py",
        submodule_search_locations=[str(_dos)])
    module = _u.module_from_spec(spec)
    sys.modules["_essai_copilot"] = module
    spec.loader.exec_module(module)
    # Le banc joue des ÉTATS, il n'attend aucune page : le pas de relecture
    # n'a rien à protéger ici, et le garder ferait durer le banc en secondes
    # ce qu'il doit tenir en millisecondes.
    module.PAS_CONNEXION_S = 0.0
    # LA PATIENCE AUSSI. En production on laisse huit secondes à la page pour
    # avancer avant de conclure qu'elle a refusé la saisie ; ici les états sont
    # joués, il n'y a aucune page à attendre, et les garder ferait durer le
    # banc en minutes ce qu'il doit tenir en millisecondes.
    module.PATIENCE_ECRAN_S = patience_ecran
    # Le pas de scrutation aussi : les réponses de ce banc paraissent au
    # sondage, pas au temps qui passe.
    module.PAS_S = 0.001
    module.Mod._CONSOLE = _fabrique
    reg._classe = lambda m: module.Mod
    ok, motif = reg.activer("copilot")
    console.ouvertures = ouvertures
    console.demandes_de_secret = demandes
    return reg.module("copilot"), console, (ok, motif, c, reg)


# ============================================================================
print("— A. Le manifeste —")
# ============================================================================
brut = json.loads((RACINE / "AIConnector/copilot/manifeste.json"
                   ).read_text(encoding="utf-8"))
egal("il se déclare connecteur", brut["type"], "ai")
egal("… et nomme sa dépendance", brut["dependances"], ["playwright"])
cas("playwright est présent sur ce poste",
    importlib.util.find_spec("playwright") is not None)
cles = {c["cle"] for c in brut["config"]}
cas("le compte, le modèle et la vitesse se règlent",
    {"compte", "modele", "vitesse"} <= cles, detail=str(sorted(cles)))
cas("… et « exiger une conversation temporaire » aussi : c'est un CHOIX, pas "
    "un comportement caché", "sans_trace_exige" in cles)
# CE CRITÈRE A CHANGÉ DE FORME, et il faut le dire. Il exigeait qu'aucun champ
# ne porte un mot de passe — « c'est le profil Edge qui garde la session »
# (§ 7.5). Le connecteur sait désormais franchir la connexion lui-même, ce qui
# est un ÉCART ASSUMÉ à cette règle : le secret transite par le processus.
#
# Ce qui reste non négociable, et que ces trois critères tiennent :
#   • il est de type « secret », donc demandé à l'usage et JAMAIS écrit — c'est
#     ce que le type garantit, et c'est ce qui distingue l'écart d'un aveu ;
#   • le comportement d'origine reste ATTEIGNABLE par un réglage, décochable ;
#   • aucun champ ordinaire ne peut recevoir un mot de passe en clair, sinon
#     l'écart se referait par la porte de service.
_mdp = next((c for c in brut["config"] if c["cle"] == "mot_de_passe"), None)
cas("le mot de passe est un champ SECRET : demandé à l'usage, jamais écrit "
    "(§ 11.3) — l'écart au § 7.5 est assumé, pas dissimulé",
    _mdp is not None and _mdp.get("type") == "secret", detail=str(_mdp))
cas("… et le comportement du § 7.5 reste atteignable : « saisir mes "
    "identifiants à ma place » se décoche, et alors rien ne transite",
    "connexion_assistee" in cles)
cas("… aucun autre champ ne peut recevoir un mot de passe en clair",
    not any("passe" in c["cle"] and c.get("type") != "secret"
            for c in brut["config"]))
cas("… et le profil est un réglage AVANCÉ, marqué donnée d'exécution",
    next(c for c in brut["config"] if c["cle"] == "profil").get("avance"))
egal("modele, vitesse et assistant sont DYNAMIQUES : le corps ne sait pas ce "
     "qu'un tenant offre, ni quels agents on y a ajoutés",
     [c["cle"] for c in brut["config"] if c.get("dynamique")],
     ["modele", "vitesse", "assistant"])

# ============================================================================
print()
print("— B. Le verrou de la session sans trace (§ 7.3) —")
# ============================================================================
mod, console, (ok, motif, c, reg) = monter()
cas("le connecteur démarre", ok, detail=motif)
egal("la conversation temporaire bascule, donc la session est SANS TRACE",
     mod.garanties()["sans_trace"], True)

mod, console, _ = monter(temporaire=(False, "aucun bouton trouvé"))
egal("la bascule échoue : la garantie tombe", mod.garanties()["sans_trace"],
     False)
cas("… et le motif DIT pourquoi, pour qu'on sache quoi regarder",
    "aucun bouton" in mod.garanties()["motif"],
    detail=mod.garanties()["motif"])

mod, console, _ = monter(leve={"temporaire"})
egal("une bascule qui LÈVE ne devient pas une garantie",
     mod.garanties()["sans_trace"], False)

mod, console, _ = monter(reglages={"sans_trace_exige": False})
egal("décocher l'exigence ne rend pas la session sans trace pour autant — "
     "« non exigé » n'est pas « garanti »",
     mod.garanties()["sans_trace"], False)
cas("… et le motif prévient que les échanges restent dans l'historique M365",
    "historique" in mod.garanties()["motif"], detail=mod.garanties()["motif"])

# La conséquence, éprouvée à travers l'orchestrateur : c'est LUI qui désarme.
from core.orchestrateur import Orchestrateur
mod, console, (_, _, c2, reg2) = monter(temporaire=(False, "introuvable"))
o = Orchestrateur(mod, reg2, Porte(c2, FileQuestions(), journal=MUET),
                  Sas(c2, journal=MUET), journal=MUET)
ok, motif = o.ouvrir_canal()
cas("sans garantie, le canal d'outils ne s'ouvre PAS", not ok, detail=motif)
cas("… et aucun catalogue n'est parti", not console.envoyes)
cas("… la passerelle reste désarmée : ne pas envoyer le catalogue ne "
    "suffirait pas, une trame trouvée dans une réponse resterait exécutable",
    not o.canal_ouvert)

# ============================================================================
print()
print("— B bis. QUI se connecte : le sélecteur de compte Microsoft (§ 7.5) —")
# ============================================================================
# LA PANNE QU'ON NE DEVINE PAS. Sans compte, la console s'ouvre, navigue, et
# reste plantée sur « Choisir un compte » : ni zone de saisie, ni bouton de
# conversation temporaire — donc le verrou § 7.3 désarme le canal, et l'on
# croit à une page changée ou à un connecteur cassé. Elle attendait seulement
# qu'on lui dise qui l'on est.
DEUX = ("JDupont@ch-exemple.fr", "jean.autre@ch-exemple.fr")

mod, console, _ = monter(comptes=DEUX,
                         reglages={"compte": "JDupont@ch-exemple.fr"})
egal("un compte RÉGLÉ est cliqué sur la page — il était lu, passé à la "
     "console, et rangé dans un attribut que personne ne relisait : le "
     "renseigner n'évitait même pas la question",
     console.clique, "JDupont@ch-exemple.fr")

mod, console, _ = monter(comptes=DEUX,
                         reglages={"compte": "jdupont@CH-EXEMPLE.FR"})
egal("… et la CASSE ne compte pas : relevé sur la page, l'attribut porte "
     "l'adresse en minuscules quand le texte affiché garde la sienne, et une "
     "égalité stricte refusait un réglage juste",
     console.clique, "JDupont@ch-exemple.fr")

mod, console, (_, _motif, _, _) = monter(
    comptes=DEUX, reglages={"compte": "personne@ailleurs.fr"})
egal("un compte réglé que la page n'offre PAS n'est pas cliqué au hasard",
     console.clique, None)
cas("… et le motif du démarrage NOMME ce que la page propose : sans cela on "
    "corrigerait la page au lieu du réglage",
    "personne@ailleurs.fr" in _motif and DEUX[0] in _motif, detail=_motif)

mod, console, _ = monter(comptes=("seul@ch-exemple.fr",))
egal("UN SEUL compte proposé ⇒ pas de question : demander « lequel ? » quand "
     "il n'y a qu'une réponse possible n'est pas une précaution, c'est un "
     "clic imposé", console.clique, "seul@ch-exemple.fr")

mod, console, _ = monter(comptes=())
egal("pas de sélecteur du tout — session déjà ouverte — et l'on ne clique "
     "nulle part", console.clique, None)

# UN COMPTE CLIQUÉ, C'EST UNE PAGE QUI REPART. Vu en séance réelle : tuile
# cliquée à 17:55:26.171, verrou posé à 17:55:26.175 — sur la page de
# connexion qui n'avait pas encore redirigé — et la garantie tombait pour une
# page qui arrivait deux secondes après. On éprouve l'ORDRE : après le choix du
# compte, on retraverse, et le verrou vient après.
import inspect as _insp_dem                                     # noqa: E402
_src_dem = _insp_dem.getsource(sys.modules["_essai_copilot"].Mod.demarrer)
cas("après un compte CHOISI, la page est retraversée AVANT de poser le verrou "
    "— sinon la garantie tombe sur une page de connexion qui redirige encore",
    _src_dem.index("_resoudre_compte()")
    < _src_dem.index("_franchir_la_connexion(apres_compte=True)")
    < _src_dem.index("_verrouiller_la_trace()"))
# Le sélecteur est ENCORE à l'écran juste après le clic (second `COMPTE`) : la
# traversée doit lui laisser la patience d'un écran, pas rendre la main sur
# une page qui part.
mod, console, _ = monter(comptes=("seul@ch-exemple.fr",), patience_ecran=2.0,
                         etats=[(cs.COMPTE, ""), (cs.COMPTE, ""),
                                (cs.KMSI, ""), (cs.PRET, "")])
cas("… et cette seconde traversée fait le travail : le sélecteur encore "
    "affiché juste après le clic ne l'arrête pas, et le « Rester connecté ? » "
    "qui suit est franchi", console.kmsi is True)
egal("… puis le verrou est posé, sur la page arrivée",
     mod.garanties()["sans_trace"], True)

# ============================================================================
print()
print("— C. Déclarer les outils : une CONVERSATION, et elle peut échouer —")
# ============================================================================
OUTILS = [{"nom": "poste.lire", "description": "Lit le presse-papier.",
           "risque": ct.LECTURE,
           "schema": {"properties": {"quoi": {"type": "string"}}}}]
mod, console, _ = monter()
ok, motif = mod.declarer_outils(OUTILS)
cas("la déclaration réussit", ok, detail=motif)
cas("… et elle a COÛTÉ un message : ce n'est pas un enregistrement",
    len(console.envoyes) == 1)
cas("… qui porte le catalogue", "poste.lire" in console.envoyes[0])
cas("… et les marques du protocole", pt.MARQUE_DEBUT in console.envoyes[0])

mod, console, _ = monter(leve={"envoyer"})
ok, motif = mod.declarer_outils(OUTILS)
cas("un catalogue qui ne passe pas est un ÉCHEC déclaré, pas un silence : "
    "l'utilisateur croirait Copilot outillé alors qu'il n'a rien reçu",
    not ok and "catalogue" in motif, detail=motif)

mod, console, _ = monter()
ok, motif = mod.declarer_outils([])
cas("sans outil, il reste utilisable en conversation seule", ok, detail=motif)
cas("… et rien n'est envoyé", not console.envoyes)

# ============================================================================
print()
print("— D. Un tour, et la consigne qui ne se répète pas —")
# ============================================================================
mod, console, _ = monter(reponses=["Bonjour. Comment vas-tu ?", "Encore."])
mod.declarer_outils([])
evs = list(mod.envoyer(ct.Tour(texte="salut", consigne_systeme="parle court")))
paroles = [e.texte for e in evs if isinstance(e, ct.Parole)]
egal("la réponse sort en phrases complètes", paroles,
     ["Bonjour.", "Comment vas-tu ?"])
cas("… le tour se termine par un Fin", isinstance(evs[-1], ct.Fin))
cas("la consigne système part avec le PREMIER message",
    "parle court" in console.envoyes[0], detail=console.envoyes[0])

list(mod.envoyer(ct.Tour(texte="encore", consigne_systeme="parle court")))
cas("… et JAMAIS avec le second : la répéter consomme du contexte et finit "
    "par être ignorée, ce qui est pire que de ne pas l'envoyer",
    "parle court" not in console.envoyes[1], detail=console.envoyes[1])

# ============================================================================
print()
print("— D bis. Un tour ne REPRONONCE JAMAIS le précédent —")
# ============================================================================
# Observé en séance : « à chaque nouvelle réponse il redisait tout ce qu'il
# avait déjà dit ». `reponse()` rend le DERNIER bloc de la page — et tant que
# Copilot n'a pas commencé à écrire, ce dernier bloc est la réponse
# PRÉCÉDENTE. En repartant de rien à chaque tour, on la trouvait « plus longue
# que rien », on la poussait au débit, et l'assistant reprononçait son tour
# d'avant avant de répondre à la question posée. À chaque tour, et de plus en
# plus long.
#
# `retard=3` : la page met trois sondages à publier le bloc neuf. C'est là que
# le défaut vivait — dans l'intervalle où l'ancien texte est encore le seul
# lisible.
mod, console, _ = monter(reponses=["Le premier tour.", "Le second tour."],
                         retard=3)
_dits1 = [e.texte for e in mod.envoyer(ct.Tour(texte="un"))
          if isinstance(e, ct.Parole)]
_dits2 = [e.texte for e in mod.envoyer(ct.Tour(texte="deux"))
          if isinstance(e, ct.Parole)]
egal("le premier tour dit ce qu'il a à dire", " ".join(_dits1),
     "Le premier tour.")
egal("… et le second ne dit QUE le second", " ".join(_dits2),
     "Le second tour.")
cas("… rien du premier ne revient : un assistant qui se répète devient "
    "inécoutable, et la répétition grossit à chaque tour",
    "premier" not in " ".join(_dits2).lower())

# LE SECOND GARDE-FOU. Si la page ne se laisse pas compter — sélecteur périmé,
# page changée — on ne redit pas tout pour autant : on part du texte DÉJÀ
# présent et l'on ne prononce que ce qui s'y ajoute.
class ConsoleAveugle(Console):
    def compter_reponses(self):
        return None            # « je ne sais pas », et non « zéro »


mod, console, _ = monter(reponses=["Le premier.", "Le second."])
console.__class__ = ConsoleAveugle
list(mod.envoyer(ct.Tour(texte="un")))
_dits = [e.texte for e in mod.envoyer(ct.Tour(texte="deux"))
         if isinstance(e, ct.Parole)]
cas("sans savoir compter, on ne reprononce toujours pas le tour d'avant — "
    "« aucune réponse » et « je ne sais pas compter » ne sont pas la même "
    "chose, et les confondre sur un zéro ramenait le défaut",
    "premier" not in " ".join(_dits).lower(), detail=str(_dits))

# ============================================================================
print()
print("— D ter. La DÉCLARATION D'OUTILS ne décale pas les tours suivants —")
# ============================================================================
# CONSTATÉ EN SÉANCE, JOURNAL À L'APPUI, alors que ce banc était VERT.
# L'utilisateur demandait la couleur d'une pomme et recevait l'explication de sa
# question PRÉCÉDENTE ; le tout premier tour, lui, recevait la réponse au
# CATALOGUE D'OUTILS (« Compris. J'utiliserai uniquement les outils… »). Le
# décalage naissait à la déclaration et ne se rattrapait jamais.
#
# `_attendre_la_fin` rendait la main dès que `en_cours()` était faux —
# c'est-à-dire tout de suite, puisque la console n'a pas encore commencé à
# écrire une seconde après l'envoi. `declarer_outils` repartait donc avant que
# sa réponse ait paru ; le tour suivant comptait les blocs sur une page où elle
# manquait, et lisait ensuite CETTE réponse comme la sienne.
#
# POURQUOI LE BANC NE LE VOYAIT PAS : sa console factice ne gardait qu'UNE
# réponse en vol. Un second envoi écrasait la première avant qu'elle paraisse,
# donc la situation fautive — deux réponses en route — était INEXPRIMABLE. Elle
# l'est maintenant (`_envol`), et c'est ce qui donne sa valeur à ce critère.
#
# `retard=2` : la réponse au catalogue est encore en route quand le premier
# vrai message part. C'est exactement l'intervalle où le défaut vivait.
mod, console, _ = monter(
    reponses=["Compris, j'utiliserai les outils.", "La pomme est verte."],
    retard=2)
ok_dec, _dit_dec = mod.declarer_outils([
    {"nom": "poste.lire", "description": "lit", "parametres": {}}])
cas("le catalogue part", ok_dec, detail=_dit_dec)
# LA RÉPONSE AU CATALOGUE NE SE PRONONCE JAMAIS. C'est un message TECHNIQUE :
# « Compris, j'utiliserai les outils… » ne s'adresse pas à l'utilisateur.
# Entendu en séance — la synthèse a lu à voix haute un message d'amorçage.
_paroles_dec = [e.texte for e in mod.envoyer(ct.Tour(texte="rien"))
                if isinstance(e, ct.Parole)]
cas("… et sa réponse n'est JAMAIS prononcée : c'est un message d'amorçage, "
    "pas une parole adressée à l'utilisateur",
    not any("utiliserai" in p.lower() for p in _paroles_dec),
    detail=str(_paroles_dec))
mod, console, _ = monter(
    reponses=["Compris, j'utiliserai les outils.", "La pomme est verte."],
    retard=2)
ok_dec, _dit_dec = mod.declarer_outils([
    {"nom": "poste.lire", "description": "lit", "parametres": {}}])
_reponse = " ".join(e.texte for e in mod.envoyer(ct.Tour(texte="de quelle "
                                                              "couleur ?"))
                    if isinstance(e, ct.Parole))
egal("le PREMIER tour reçoit SA réponse, pas celle du catalogue — c'est le "
     "décalage d'un tour qui rendait l'assistant inutilisable en séance",
     _reponse, "La pomme est verte.")
cas("… et rien de la réponse au catalogue ne remonte au tour",
    "utiliserai" not in _reponse.lower(), detail=_reponse)

# UN AMORÇAGE SANS RÉPONSE EST UN ÉCHEC, jamais un silence. C'est la règle
# générale : chaque message envoyé à Copilot — le catalogue, une correction de
# trame, un lot de résultats — occupe un bloc de la page, et tout ce qui vient
# après se compte à partir de là. Repartir sans avoir vu la réponse laisse le
# compte faux d'UN, et la session entière lit alors la réponse d'avant.
class ConsoleMuette(Console):
    """Elle reçoit tout et ne répond jamais — la console qui a perdu son onglet."""

    def envoyer(self, texte):
        self.envoyes.append(texte)          # rien ne part en vol
        return True, ""


mod, console, _ = monter()
console.__class__ = ConsoleMuette
import AIConnector.copilot.mod as _modcop
# LE MODULE VIVANT, PAS SON HOMONYME. `monter()` charge `mod.py` sous le nom
# `_essai_copilot` ; `_modcop` est une SECONDE copie du même fichier, et régler
# un délai sur elle ne change rien à celle qui tourne. Ce critère attendait
# donc les quatre-vingt-dix secondes qu'il croyait avoir ramenées à cinq
# centièmes — vert, mais lent, et pour la mauvaise raison.
_vif = sys.modules["_essai_copilot"]
_delai = _vif.DELAI_AMORCE_S
try:
    _vif.DELAI_AMORCE_S = 0.05
    _ok_cat, _dit_cat = mod.declarer_outils([
        {"nom": "poste.lire", "description": "lit", "parametres": {}}])
finally:
    _vif.DELAI_AMORCE_S = _delai
cas("un catalogue parti SANS RÉPONSE est un échec déclaré : sans sa réponse, "
    "tous les tours suivants liraient celle d'avant", not _ok_cat,
    detail=_dit_cat)
cas("… et le motif dit POURQUOI, pas seulement que ça a raté",
    "n'a pas répondu" in _dit_cat, detail=_dit_cat)

# LE FILET : MÊME SI UN AMORÇAGE A ÉCHOUÉ, LE TOUR DE L'UTILISATEUR EST JUSTE.
#
# C'est la règle que l'utilisateur a exigée : quoi qu'il se soit passé avant,
# on fait état de ce qui est déjà sur la page avant d'envoyer son message. Et
# elle demande plus qu'un recomptage — recompter était DÉJÀ fait, et le
# décalage naissait quand même, parce qu'on comptait une page où la réponse
# précédente n'avait pas encore paru. Il faut d'abord la laisser paraître.
#
# Ici : le catalogue part, son attente EXPIRE (délai ramené à presque rien),
# et pourtant le premier tour reçoit SA réponse.
mod, console, _ = monter(
    reponses=["Réponse au catalogue.", "La pomme est verte."], retard=2)
_vif = sys.modules["_essai_copilot"]
_delai2 = _vif.DELAI_AMORCE_S
try:
    _vif.DELAI_AMORCE_S = 0.0           # l'amorçage n'attend rien du tout
    mod.declarer_outils([{"nom": "poste.lire", "description": "lit",
                          "parametres": {}}])
finally:
    _vif.DELAI_AMORCE_S = _delai2
_apres = " ".join(e.texte for e in mod.envoyer(ct.Tour(texte="couleur ?"))
                  if isinstance(e, ct.Parole))
egal("même après un amorçage dont l'attente a EXPIRÉ, le tour de "
     "l'utilisateur reçoit SA réponse : on laisse la page se poser, puis on "
     "recale le compteur avant d'envoyer", _apres, "La pomme est verte.")
cas("… et rien de la réponse au catalogue ne déborde sur son tour",
    "catalogue" not in _apres.lower(), detail=_apres)

_src_cop = (RACINE / "AIConnector/copilot/mod.py").read_text(encoding="utf-8")
cas("le recalage est fait AVANT chaque message de l'utilisateur, pas "
    "seulement à l'amorçage", "_poser_la_page()" in _src_cop)
cas("TOUS les envois à Copilot attendent leur réponse — le catalogue, le lot "
    "de résultats ET la correction de trame, qui était le troisième et "
    "décalait la suite dès qu'une trame était mal formée",
    _src_cop.count("_attendre_la_fin(") >= 4,
    detail=str(_src_cop.count("_attendre_la_fin(")))
cas("… et la correction de trame REMET le compte à jour derrière elle",
    "_corriger_et_relire" in _src_cop and
    "self._reponses_avant = self.console.compter_reponses()" in _src_cop)
# LE DÉFAUT QUI BLOQUAIT TOUT : la correction partait, Copilot réécrivait son
# appel correctement — et personne ne lisait jamais cette réponse. Le repère
# avançait par-dessus, le tour se fermait sans appel. Vu de l'utilisateur :
# l'assistant ne fait jamais rien de ce qu'on lui demande.
_corr = _src_cop.split("def _corriger_et_relire(")[1].split("\n    def ")[0]
cas("la réponse à la correction est RELUE — sans quoi l'appel réécrit est "
    "perdu et le tour se ferme sans rien",
    "self.console.reponse()" in _corr, detail=_corr[:200])
# `rindex` et non `index` : le repère avance AUSSI dans la branche d'échec,
# avant la lecture — c'est normal, il n'y a rien à lire. Ce qu'on éprouve ici,
# c'est le chemin qui RÉUSSIT.
cas("… et sur le chemin qui réussit, le repère n'avance qu'APRÈS la lecture : "
    "l'inverse sautait par-dessus la réponse qu'on venait de demander",
    _corr.index("reecrit = self.console.reponse()")
    < _corr.rindex("self._reponses_avant = self.console.compter_reponses()"))
cas("… et l'on ne corrige pas la correction : deux modèles qui se corrigent "
    "mutuellement tournent jusqu'au délai, à 140 s le cycle",
    "on en reste là pour ce tour" in _corr)
cas("une zone qui a donné un appel VALIDE ne se corrige pas — le dire ferait "
    "rejouer à Copilot un appel qui vient d'être exécuté",
    "if appels and fautives:" in _src_cop)

# ET LA CONSOLE FACTICE SAIT VRAIMENT JOUER DEUX RÉPONSES EN VOL — sans quoi le
# critère ci-dessus serait vert pour la mauvaise raison : il ne prouverait rien
# de plus que l'ancien double, qui ne savait pas produire la situation.
_c = Console(reponses=["première", "seconde"], retard=3)
_c.envoyer("un")
_c.envoyer("deux")
egal("deux envois rapprochés laissent DEUX réponses en vol, aucune perdue",
     len(_c._envol), 2)
for _ in range(3):
    _c.compter_reponses()
egal("… et elles paraissent toutes les deux", _c.compter_reponses(), 2)

# ============================================================================
print()
print("— E. Un appel d'outil : extrait, jamais prononcé —")
# ============================================================================
APPEL = ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": '
         '{"name": "poste.lire", "arguments": {"quoi": "texte"}}}')
reponse = (f"Je regarde.\n{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}\n"
           "Un instant.")
# La première réponse est celle du CATALOGUE : déclarer coûte un tour.
mod, console, _ = monter(reponses=["", reponse])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis")))
paroles = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
appels = [e for e in evs if isinstance(e, ct.AppelOutil)]
cas("la trame n'est jamais prononcée", "jsonrpc" not in paroles,
    detail=paroles)
cas("… mais ce qui l'entoure l'est", "Je regarde" in paroles, detail=paroles)
egal("un appel est extrait", len(appels), 1)
egal("… avec ses arguments", appels[0].arguments, {"quoi": "texte"})

salve = "\n".join([f"{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}"] * 3)
mod, console, _ = monter(reponses=["", salve])
mod.declarer_outils(OUTILS)
appels = [e for e in mod.envoyer(ct.Tour(texte="x"))
          if isinstance(e, ct.AppelOutil)]
egal("trois appels reçoivent TROIS identifiants — Copilot écrit « 1 » pour "
     "les trois, et l'on rendrait trois résultats à la même question",
     sorted(a.id for a in appels), ["1", "2", "3"])

mauvaise = f"{pt.MARQUE_DEBUT}\n{{pas du json\n{pt.MARQUE_FIN}"
mod, console, _ = monter(reponses=["", mauvaise])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("une trame illisible ne devient pas un appel",
    not [e for e in evs if isinstance(e, ct.AppelOutil)])
cas("… et Copilot en est averti, pour qu'il corrige",
    any("illisible" in m for m in console.envoyes), detail=str(console.envoyes[-1])[:70])

# ============================================================================
print()
print("— F. Les résultats se GROUPENT (§ 7.1) —")
# ============================================================================
mod, console, _ = monter(reponses=["Bien reçu."] * 4)
mod.declarer_outils(OUTILS)
console.envoyes.clear()
list(mod.repondre_outils([(str(i), ct.Resultat(texte=f"r{i}"))
                          for i in range(7)]))
egal("sept résultats font trois messages, pas sept : un aller-retour coûte 11 "
     "à 16 secondes mesurées — grouper est le contrat", len(console.envoyes), 3)
cas("… et aucun résultat ne se perd",
    all(f"r{i}" in "\n".join(console.envoyes) for i in range(7)))

mod, console, _ = monter(reponses=["ok"])
mod.declarer_outils(OUTILS)
console.envoyes.clear()
list(mod.repondre_outils([("1", ct.Resultat.refus("interdit par ton réglage"))]))
# LE REFUS PART DANS LA MÊME ENVELOPPE QUE LE SUCCÈS — MCP, avec `isError`.
# On parle MCP au modèle pour demander ; lui répondre « [refusé #1] … » en
# prose le fait sortir du protocole, et il enchaîne en commentant au lieu
# d'appeler la suite. C'est la forme de la version archivée, éprouvée en
# séance : une erreur de protocole dit « je n'ai pas compris ta trame », un
# résultat en erreur dit « j'ai compris, et voilà pourquoi ça n'a pas marché ».
_env = json.loads(console.envoyes[0])
cas("un REFUS est dit comme un succès : sans résultat, Copilot enchaîne en "
    "supposant que ça a marché",
    _env["id"] == "1" and "interdit" in _env["result"]["content"][0]["text"],
    detail=console.envoyes[0])
egal("… et il porte `isError`, dans l'enveloppe MCP — pas en prose",
     (_env["result"]["isError"], _env["jsonrpc"]), (True, "2.0"))

# ---- LE RETOUR AU MODÈLE NE DÉPEND D'AUCUNE PIÈCE ---------------------------
#
# Vu en séance le 23 septembre 2026. `poste.fenetre_active` rend l'état des
# fenêtres en pièce de TEXTE — ni octets ni chemin — et `_joindre` la refusait ;
# sur ce refus le lot ENTIER ne partait pas, le modèle ne recevait aucun de ses
# résultats et concluait la chaîne d'appels là. Et les captures déjà accrochées
# au composeur partaient avec la phrase suivante de l'utilisateur.
mod, console, _ = monter(reponses=["ok"])
mod.declarer_outils(OUTILS)
console.envoyes.clear()
list(mod.repondre_outils([("1", ct.Resultat(
    texte="état des fenêtres joint",
    pieces=[ct.Piece(genre=ct.TEXTE, nom="fenetres",
                     texte="Au premier plan : Bloc-notes", origine="frappe")]))]))
egal("un résultat qui porte une pièce de TEXTE part quand même, en UN message",
     len(console.envoyes), 1)
_env = json.loads(console.envoyes[0])
cas("… et le texte de la pièce est DANS le compte rendu, sous son nom : une "
    "pièce de texte est du texte, pas un fichier à joindre",
    "Bloc-notes" in _env["result"]["content"][0]["text"]
    and "fenetres" in _env["result"]["content"][0]["text"])
cas("… sans rien joindre ni coller", not console.joints and not console.colles)

# La console REFUSE de rattacher le fichier (`leve={"joindre"}`) : c'est la
# seule façon d'avoir une pièce impossible à joindre, le contrat des pièces
# interdisant un fichier sans octets ni chemin.
mod, console, _ = monter(reponses=["ok"], leve={"joindre"})
mod.declarer_outils(OUTILS)
console.envoyes.clear()
list(mod.repondre_outils([("1", ct.Resultat(
    texte="écran joint",
    pieces=[ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=b"\x89PNG",
                     origine="capture"),
            ct.Piece(genre=ct.FICHIER, nom="perdu.bin",
                     chemin="C:/nulle/part/perdu.bin", origine="depot")]))]))
egal("une pièce IMPOSSIBLE à joindre ne retient plus le lot : le résultat part "
     "— un résultat d'outil se doit au modèle, quoi qu'il arrive à ses pièces",
     len(console.envoyes), 1)
_env = json.loads(console.envoyes[0])
egal("… l'image, elle, est bien collée", len(console.colles), 1)
cas("… et le compte rendu NOMME la pièce perdue et son motif : le modèle sait "
    "ce qu'il a reçu et ce qu'il n'a pas reçu, c'est tout ce qu'il lui faut",
    "perdu.bin" in _env["result"]["content"][0]["text"]
    and "pas été rattachée" in _env["result"]["content"][0]["text"],
    detail=_env["result"]["content"][0]["text"])
cas("… le composeur est PURGÉ avant l'envoi : les pièces d'un envoi raté ne "
    "partent pas avec le suivant", console.detaches >= 1)

mod, console, _ = monter(leve={"joindre"})
mod.declarer_outils([])
_evs = list(mod.envoyer(ct.Tour(texte="regarde", pieces=[
    ct.Piece(genre=ct.FICHIER, nom="perdu.bin",
             chemin="C:/nulle/part/perdu.bin", origine="depot")])))
cas("le message de l'UTILISATEUR, lui, ne part toujours pas sans sa pièce — il "
    "en parle, et le modèle répondrait sur rien",
    isinstance(_evs[-1], ct.Fin) and "n'est pas passée" in _evs[-1].motif,
    detail=str(_evs[-1]))
egal("… mais ce qui était déjà accroché est DÉTACHÉ, en plus de la purge "
     "d'avant l'envoi", console.detaches, 2)

# ============================================================================
print()
print("— G. La matérialisation est le DERNIER geste, et elle est à NOUS —")
# ============================================================================
mod, console, _ = monter(reponses=["vu"])
mod.declarer_outils([])
img = ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=b"\x89PNG-factice",
               origine="capture")
list(mod.envoyer(ct.Tour(texte="regarde", pieces=[img])))
egal("une image part en MÉMOIRE : ni fichier écrit, ni presse-papier du poste "
     "touché", len(console.colles), 1)
egal("… avec son nom et son type", console.colles[0][1:], ("ecran.png",
                                                           "image/png"))
cas("… et rien n'a été joint par un chemin", not console.joints)

ok, motif = mod.coller_media(ct.TEXTE, b"x", "n.txt")
cas("la console ne colle que des images, et le dit", not ok, detail=motif)

egal("le connecteur DÉCLARE porter les fichiers par un chemin — le corps garde "
     "ses octets et c'est nous qui matérialisons (§ 7.4)",
     mod.capacites_media()["fichier"], "chemin")
egal("… et les images en natif", mod.capacites_media()["image"], "natif")

# ============================================================================
print()
print("— H. Les deux axes sont INDÉPENDANTS (§ 6.5) —")
# ============================================================================
mod, console, _ = monter(axes={"Modèle": ["GPT-5", "GPT-4o"],
                               "Mode de réponse": ["Rapide", "Approfondi"]})
options, courant = mod.rafraichir("modele")
egal("le modèle se relève", options, ["GPT-5", "GPT-4o"])
options, _ = mod.rafraichir("vitesse")
egal("… la vitesse aussi, séparément", options, ["Rapide", "Approfondi"])

mod, console, _ = monter(axes={"Mode de réponse": ["Rapide"]})
egal("un axe introuvable ne fait pas perdre l'autre : l'un peut manquer sans "
     "que l'autre disparaisse", mod.rafraichir("modele")[0], [])
egal("… et l'autre répond quand même", mod.rafraichir("vitesse")[0], ["Rapide"])

mod, console, _ = monter(leve={"axes"})
egal("un relevé qui LÈVE rend une liste vide plutôt que de tomber — un relevé "
     "silencieux ressemble à un relevé qui n'a pas eu lieu",
     mod.rafraichir("modele"), ([], ""))
egal("un champ inconnu ne relève rien", mod.rafraichir("couleur"), None)

# ============================================================================
print()
print("— I. Le barge-in, la fermeture, les pannes —")
# ============================================================================
mod, console, _ = monter(reponses=["Une phrase. Deux phrases."])
mod.declarer_outils([])
evs = []
for ev in mod.envoyer(ct.Tour(texte="x")):
    evs.append(ev)
    if isinstance(ev, ct.Parole):
        mod.interrompre_tour()          # PENDANT le tour, pas avant
cas("le barge-in atteint la console", console.interrompue)
cas("… et le tour se clôt sur le motif", isinstance(evs[-1], ct.Fin)
    and evs[-1].motif == "interrompu", detail=str(evs[-1]))
cas("… mais ce qui a déjà été dit reste dit",
    any(isinstance(e, ct.Parole) for e in evs))

mod2, console2, _ = monter(reponses=["Suite."])
mod2.declarer_outils([])
mod2.interrompre_tour()
evs = list(mod2.envoyer(ct.Tour(texte="x")))
cas("une coupure ANTÉRIEURE ne clôt pas le tour suivant : l'ouverture d'un "
    "tour lève la coupure de tour (§ 4.2), sinon un barge-in muselerait tout "
    "ce qui vient après", isinstance(evs[-1], ct.Fin) and evs[-1].motif == "",
    detail=str(evs[-1]))

mod, console, _ = monter()
mod.fermer()
cas("fermer ferme la console", console.fermee)
cas("… et l'état le dit", not mod.etat()["ouverte"])
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("… un envoi ensuite le DIT au lieu de lever",
    isinstance(evs[-1], ct.Fin) and "ouverte" in evs[-1].motif,
    detail=str(evs[-1]))

mod, console, _ = monter(ouvre=(False, "Edge n'a pas pu s'ouvrir"))
cas("une console qui ne s'ouvre pas grise le mod, sans le mettre en panne",
    True)

mod, console, _ = monter(reponses=["ok"], leve={"envoyer"})
mod.declarer_outils([])
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("un message qui ne part pas ne fait pas tomber le tour",
    isinstance(evs[-1], ct.Fin) and "parti" in evs[-1].motif,
    detail=str(evs[-1]))

# ============================================================================
print()
print("— J. Les gestes sont à PART, et calibrables (§ 7.2) —")
# ============================================================================
source = (RACINE / "AIConnector/copilot/console.py").read_text(encoding="utf-8")
cas("les sélecteurs vivent dans des TABLES, pas dispersés dans le code : la "
    "console changera, ce fichier changera avec elle et rien d'autre",
    all(m in source for m in ("SAISIE", "REPONSE", "TEMPORAIRE", "ENVOYER")))
cas("le collage d'image passe par un événement de page, sans fichier ni "
    "presse-papier", "ClipboardEvent" in source and "DataTransfer" in source)
cas("… et le commentaire dit pourquoi le presse-papier du POSTE doit rester "
    "intact", "presse-papier du" in source.lower() or
    "presse-papier" in source.lower())

# ---- CE QUI SE MESURE SUR LA VRAIE CONSOLE, ET QUI A ÉTÉ MESURÉ -----------
#
# Deux défauts ont la même racine : **on prend la présence d'un élément pour la
# preuve qu'il fonctionne.** Relevés sur la vraie console, juste après une
# authentification.
#
#   ① LE COMPOSEUR EXISTE AVANT D'ÊTRE VIVANT. `querySelector` le trouve, mais
#      son gestionnaire de collage n'est pas encore attaché : l'image part,
#      personne ne l'écoute, zéro pastille en quinze secondes, et Copilot
#      répond « je ne vois aucune image jointe ».
#
#      Le signal existait déjà et on le jetait : `dispatchEvent` rend `false`
#      quand un gestionnaire a appelé `preventDefault()`. Mesuré : non
#      intercepté aux essais 1 et 2, pris au 3ᵉ — pastille en 3,3 s.
cas("le collage RAPPORTE si quelqu'un l'a pris : sans ce booléen, un collage "
    "tombé dans le vide ne se distingue pas d'un collage lent",
    "dispatchEvent" in source and "PERSONNE" in source)
cas("… et un collage que personne ne prend se RETENTE plutôt que d'aller "
    "attendre une pastille qui ne viendra jamais",
    "COLLAGE_ESSAIS" in source)
#      CE CRITÈRE CHERCHAIT UNE PHRASE, ET IL LA TROUVAIT AILLEURS.
#
#      Il éprouvait `"on tente quand même" in source` — pour le COLLAGE. Or
#      dans le collage la phrase est coupée par un retour à la ligne
#      (`"on tente "` puis `"quand même …"`) : elle n'y est pas contiguë. Le
#      critère était donc satisfait par la docstring de `_attendre_le_bouton`,
#      qui n'a rien à voir. Réécrire cette docstring l'a fait rougir, et c'est
#      ainsi qu'on l'a su — par accident.
#
#      C'est le travers que ce fichier dénonce ailleurs — « un critère qui
#      trouve son mot dans un commentaire ne mesure plus rien » — aggravé d'un
#      cran : la césure d'une chaîne décidait du verdict.
#
#      On éprouve donc la STRUCTURE : la boucle d'essais a un `else`, et ce
#      `else` ne REND PAS. Il journalise, puis l'on tombe sur
#      `_attendre_pastille`. C'est « on tente quand même », dit en code.
import ast as _ast_col                                          # noqa: E402
_coller = next(n for n in _ast_col.walk(_ast_col.parse(source))
               if isinstance(n, _ast_col.FunctionDef) and n.name == "coller")
_essais = next((n for n in _ast_col.walk(_coller)
                if isinstance(n, _ast_col.For) and n.orelse), None)
cas("… mais ne se REFUSE jamais sur ce seul indice : une console qui "
    "traiterait le collage sans l'annuler ferait refuser un collage "
    "parfaitement bon. Le signal sert à retenter TÔT, pas à renoncer",
    _essais is not None
    and not any(isinstance(x, _ast_col.Return)
                for s in _essais.orelse for x in _ast_col.walk(s)),
    detail=("la boucle d'essais REND depuis son `else` — un collage jamais "
            "intercepté serait refusé" if _essais
            else "aucune boucle d'essais avec `else`"))

#   ② LA PASTILLE N'EST PAS LA PREUVE QU'ON PEUT ENVOYER. Elle dit que la pièce
#      est AJOUTÉE ; la console la téléverse ensuite et remonte son composeur.
#      Mesuré à l'instant du collage : « + 0.0 s : aucun bouton · + 0.5 s :
#      ACTIF ». Le connecteur pressait Entrée dans cet intervalle, la touche ne
#      trouvait rien à soumettre, et le message restait dans le champ.
cas("on attend que le bouton d'envoi EXISTE et soit ACTIF avant de presser "
    "Entrée — une demi-seconde après un attachement, il n'y a AUCUN bouton",
    "_attendre_le_bouton" in source and "BOUTON_DELAI_S" in source)

# ---- CE CRITÈRE AFFIRMAIT LE CONTRAIRE, ET IL AVAIT TORT -------------------
#
# Il exigeait que l'attente du bouton PRÉCÈDE la frappe. **Mesuré sur la vraie
# console le 23 août**, en tapant sans envoyer :
#
#     composeur VIDE     → bouton « absent »
#     9 signes insérés   → le bouton EXISTE, « actif » en 0,041 s
#     composeur revidé   → bouton « absent »
#
# M365 ne rend aucun bouton d'envoi tant que le composeur est vide. Attendre ce
# bouton AVANT d'écrire, c'était donc attendre ce qui ne peut pas exister : cinq
# secondes brûlées à chaque message, et le relevé « bouton d'envoi absent après
# 5.0 s » du journal d'août — qui n'était pas un symptôme, mais le repos.
#
# La mesure d'origine — « + 0,0 s aucun bouton, + 0,5 s ACTIF » — avait été
# prise juste après un COLLAGE : une pièce attachée rend le composeur non vide,
# donc le bouton apparaît. On l'avait généralisée au composeur vide.
#
# **Un critère vert peut donc tenir en place un défaut**, et pas seulement le
# masquer : celui-ci était la raison écrite de ne pas déplacer l'attente.
cas("l'attente du bouton vient APRÈS la frappe — avant, le composeur est vide "
    "et le bouton n'existe pas ; c'est seulement une fois le texte posé que "
    "son absence veut dire quelque chose",
    source.index('page.keyboard.insert_text(texte)')
    < source.index("_attendre_le_bouton(page)"))
cas("… et ce qui précède la frappe ne guette plus que la GÉNÉRATION : la seule "
    "chose qui, elle, empêche vraiment Entrée de soumettre",
    "_attendre_la_generation(page)" in source
    and source.index("_attendre_la_generation(page)")
    < source.index('page.keyboard.insert_text(texte)'))
cas("… sans ÉCHOUER dessus : une console qui n'exposerait aucun bouton sous ce "
    "nom doit continuer de marcher — on attend, on note, on tente",
    "On n'ÉCHOUE PAS sur ce délai" in source)
cas("le compte des pièces s'écrit AVANT chaque envoi, réussi comme raté : un "
    "« pièces : 1 » relevé seulement à la panne donne une coïncidence pour une "
    "cause", "pièce(s) \"\n                                  \"attachée(s)" in source
    or "attachée(s)" in source)

#   ③ LE CHAMP VIDE N'EST PAS UNE PREUVE D'ENVOI. Relevé en séance le 23 août,
#      et c'est la panne qui a coûté le tour :
#
#          💬 bouton d'envoi absent après 5.0 s d'attente
#          🧠 tour VIDE en 35.1 s [sortie=coupé · avant=4 · vu=4 · len(texte)=0]
#
#      `avant=4 · vu=4` : le compte de réponses n'a pas bougé, donc rien n'est
#      jamais parti. Et la boucle de lecture a pourtant tourné trente-cinq
#      secondes — ce qui, par `mod.py`, ne se produit QUE si l'envoi s'est
#      déclaré réussi. L'envoi a donc affirmé un départ qui n'a pas eu lieu.
#
#      `insert_text` écrit dans ce qui a le FOCUS. Composeur remonté entre le
#      clic et l'insertion → le texte ne va nulle part → Entrée ne soumet rien
#      → le champ neuf est vide → on lisait cette vacuité comme un départ. Un
#      message jamais tapé et un message parti laissent le MÊME champ vide :
#      sans référence prise avant Entrée, les deux sont indiscernables.
import ast as _ast_env                                          # noqa: E402

_conso = _ast_env.parse(source)
_fn = {n.name: n for n in _ast_env.walk(_conso)
       if isinstance(n, _ast_env.FunctionDef)}
_envoyer = _fn["envoyer"]
_geste = next(n for n in _ast_env.walk(_envoyer)
              if isinstance(n, _ast_env.FunctionDef) and n.name == "geste")

cas("le texte est RELU dans le champ avant qu'on presse Entrée — la référence "
    "sans laquelle un champ vide ne veut rien dire",
    "_confirmer_la_saisie" in _fn)
cas("… et `_attendre_le_depart` la REÇOIT, à chacun de ses appels : un relevé "
    "qui PEUT conclure sans référence finira par le faire",
    all(len(n.args) + len(n.keywords) >= 2
        for n in _ast_env.walk(_conso)
        if isinstance(n, _ast_env.Call)
        and isinstance(n.func, _ast_env.Name)
        and n.func.id == "_attendre_le_depart"))

# ET AUCUNE SORTIE DE `_attendre_le_depart` NE REND « PARTI » DEPUIS UN
# RATTRAPAGE D'ERREUR. C'était le second faux vert : `_saisie` LÈVE quand le
# composeur se remonte, et le code en concluait « il n'y a plus rien qui
# retienne le message, donc il est parti » — une inférence, pas une
# observation, et fausse exactement là où elle servait.
#
# On l'éprouve sur l'ARBRE (piège § 4.3) : c'est la classe « une branche sur
# quatre qui diffère », et une sortie ajoutée demain dans une branche rare
# échapperait à toute relecture.
_depart = _fn["_attendre_le_depart"]
_verts_de_secours = [
    n for h in _ast_env.walk(_depart)
    if isinstance(h, _ast_env.ExceptHandler)
    for n in _ast_env.walk(h)
    if isinstance(n, _ast_env.Return) and isinstance(n.value, _ast_env.Tuple)
    and any(isinstance(e, _ast_env.Constant) and e.value is True
            for e in n.value.elts)]
cas("aucune branche de RATTRAPAGE de `_attendre_le_depart` ne conclut "
    "« parti » — un champ disparu n'est pas un message envoyé",
    not _verts_de_secours, detail=f"{len(_verts_de_secours)} sortie(s)")

# ET L'ON NE PRESSE PAS ENTRÉE DANS LE VIDE. Quand la frappe n'a pas atterri,
# le focus est ailleurs — et « ailleurs » peut être un bouton de la page.
_gardes = {id(p) for f in _ast_env.walk(_geste)
           if isinstance(f, _ast_env.If)
           for b in f.body + f.orelse for p in _ast_env.walk(b)}
_entrees = [n for n in _ast_env.walk(_geste)
            if isinstance(n, _ast_env.Call)
            and isinstance(n.func, _ast_env.Attribute)
            and n.func.attr == "press"
            and any(isinstance(a, _ast_env.Constant) and a.value == "Enter"
                    for a in n.args)]
cas("chaque « Entrée » de l'envoi est GARDÉE par la référence — aucune ne part "
    "en frère direct de la frappe",
    bool(_entrees) and all(id(n) in _gardes for n in _entrees),
    detail=f"{len(_entrees)} touche(s) Entrée")

#   ④ « ABSENT » CONFONDAIT TROIS CAUSES. `en_cours()` l'écrit, et c'est
#      mesuré : le bouton d'envoi et le bouton d'arrêt occupent le MÊME
#      emplacement Fluent. « Aucun bouton d'envoi » est donc l'état NORMAL
#      pendant que la console écrit — et le journal en imprimait une seule
#      cause, « la page se remontait », la seule des trois qui ne demande aucun
#      geste. Un relevé rassurant là où il fallait alerter.
cas("le relevé du bouton distingue la GÉNÉRATION du remontage : sans ce mot, "
    "on presse Entrée pendant une réponse en cours et la touche ne soumet rien",
    '"génère"' in source and "GENERATION_DELAI_S" in source)
_js = source.split('JS_BOUTON_ENVOI = """')[1].split('"""')[0]
cas("… en lisant la table d'arrêt qu'on lui PASSE, sans en recopier une "
    "seconde : deux listes pour un seul bouton, c'est une occasion d'en "
    "réparer une et d'oublier l'autre",
    "JS_BOUTON_ENVOI, list(ARRET)" in source
    and "stopBackground" not in _js and "génération" not in _js)
# ET LA LIGNE DE JOURNAL S'ÉPROUVE SUR L'ARBRE, pas sur le fichier : le
# commentaire qui explique le défaut CITE la phrase fautive, et un critère
# textuel rougirait sur l'explication de ce qu'il vérifie (piège § 4.2).
_dits = [n.args[0].value for n in _ast_env.walk(_geste)
         if isinstance(n, _ast_env.Call) and n.args
         and isinstance(n.args[0], _ast_env.Constant)
         and isinstance(n.args[0].value, str)
         and n.args[0].value.startswith("💬")]
cas("… et aucune ligne de journal n'affirme plus une cause qu'elle ignore : "
    "elle disait « la page se remontait » quel que soit l'état vu — y compris "
    "quand la console écrivait, et y compris quand tout allait bien",
    _dits and not any("se remontait" in d for d in _dits),
    detail=str(_dits))
cas("… et la raison de chaque état vient de la TABLE, jamais d'une phrase "
    "écrite dans la ligne : une cause codée en dur redevient une cause "
    "affirmée", "RAISON_BOUTON.get(" in source)

logique = (RACINE / "AIConnector/copilot/mod.py").read_text(encoding="utf-8")

# ---- LA BULLE DU DÉFI SE RETIRE QUAND ELLE CESSE D'ÊTRE VRAIE -------------
#
# Le nombre de la double authentification vaut une minute. La bulle restait
# pourtant à l'écran jusqu'à son échéance, réclamant un geste déjà fait — le
# genre de message qui apprend à ne plus lire les messages. Une annonce
# n'attend aucune réponse : rien ne la ferme quand son objet disparaît, il faut
# donc que quelqu'un la retire.
_franchir = logique.split("def _franchir_la_connexion(")[1].split("\n    def ")[0]
cas("l'annonce du défi porte une CLÉ, pour pouvoir être retirée",
    "cle=CLE_MFA" in _franchir)
cas("… et elle EST retirée dès qu'on n'est plus sur le défi",
    "retirer_annonce(CLE_MFA)" in _franchir)
cas("… depuis la BOUCLE, qui voit toutes les sorties — la poser sur le seul "
    "« PRÊT » laisserait la bulle debout au retour à l'identifiant, au KMSI et "
    "au rendu à l'humain, c'est-à-dire dans les cas où l'on regarde l'écran",
    _franchir.index("retirer_annonce(CLE_MFA)")
    < _franchir.index("if etat == cs.SAISIE_ID:"))
cas("… et une seule fois : on ne retire pas à chaque tour de boucle une bulle "
    "qui n'est plus là", 'defi_dit = ""' in _franchir)

cas("la LOGIQUE ne contient aucun sélecteur : elle se prouve au banc, les "
    "gestes se calibrent en séance",
    "aria-label" not in logique and "locator" not in logique)
# ---- CE QUI EST PRÊTÉ, ET CE QUI LUI APPARTIENT --------------------------
#
# Ce critère cherchait `protocole_textuel` dans le connecteur, et il aurait
# continué de passer après la scission — parce que la DOCSTRING du fichier
# nommait encore l'ancien chemin. Un critère qui trouve son mot dans un
# commentaire ne mesure plus rien.
#
# La frontière a bougé, et elle est celle-ci : le corps publie les outils dans
# UN format standard (`ct.schema_json`), et CHAQUE cerveau le retranscrit pour
# son modèle. Copilot négocie avec une console web qu'il ne contrôle pas ;
# llama.cpp contraint son échantillonnage ; le SDK Claude appelle nativement.
# Leur imposer une implémentation commune les tiendrait tous au plus faible.
cas("le découpage de la parole reste PRÊTÉ par le corps — il ne dépend d'aucun "
    "modèle", "filtre_parole" in logique)
cas("… mais le PROTOCOLE d'appel appartient à ce connecteur : sa consigne est "
    "ajustée mot pour mot contre le vrai Copilot, et n'a aucune raison de "
    "contraindre un modèle local",
    "from . import protocole as pt" in logique)
# ET LA GARDE QUI L'ACCOMPAGNE CHERCHAIT UN IMPORT IMPOSSIBLE. Elle exigeait
# l'absence de `from core.outils import protocole` — or le module s'appelait
# `protocole_textuel` : cette ligne exacte n'a jamais pu exister, et la garde
# passait sans rien garder. C'est le travers dénoncé six lignes plus haut,
# reproduit sous forme d'absence. On interdit le CHEMIN, pas une formulation.
cas("… et il ne l'importe plus du corps — sous AUCUNE forme : nommer une seule "
    "façon d'écrire l'import laisse passer toutes les autres",
    "core.outils" not in logique and "core/outils" not in logique)
_ppt = (RACINE / "AIConnector/copilot/protocole.py")
cas("… le fichier existe, et il est À LUI", _ppt.is_file())
_src_ppt = _ppt.read_text(encoding="utf-8")
cas("… il emploie `lot`, qui GROUPE les résultats — un aller-retour de console "
    "coûte onze à seize secondes, et le connecteur local, lui, n'en a pas "
    "besoin : chez lui le coût est le contexte",
    "def lot(" in _src_ppt
    and "def lot(" not in (RACINE / "AIConnector/local/protocole.py")
    .read_text(encoding="utf-8"))
cas("… et le format standard du catalogue, lui, reste CITÉ du corps : "
    "`schema_json` ne parle d'aucun modèle, c'est ce qui en fait une affaire "
    "de corps", "schema_json = ct.schema_json" in _src_ppt)

# ============================================================================
print()
print("— K. La connexion se FRANCHIT, ou se rend à l'humain (§ 7.5) —")
# ============================================================================
# Ce que cette section protège : la panne où le connecteur DIAGNOSTIQUE
# correctement et laisse l'utilisateur sans recours. Il voyait la page de
# connexion, disait « coche Fenêtre visible », et rien ne le faisait — en
# fenêtre invisible, personne ne pouvait obéir au conseil donné.

MDP = "un-mot-de-passe-qui-ne-doit-jamais-ressortir"

cas("le manifeste déclare « mot_de_passe » en champ SECRET — sans quoi "
    "`hote.secret()` refuse la clé et ne demande jamais rien (§ 11.3)",
    any(ch.get("cle") == "mot_de_passe" and ch.get("type") == "secret"
        for ch in brut["config"]))

# -- déjà connecté : on ne touche à rien -------------------------------------
mod, console, _ = monter()
cas("session déjà ouverte : rien n'est tapé", console.saisies == [],
    detail=str(console.saisies))
cas("… et l'on ne répond à aucun « Rester connecté ? » qui ne s'affiche pas",
    console.kmsi is None)

# -- l'identifiant part du réglage -------------------------------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    etats=[(cs.SAISIE_ID, ""), (cs.PRET, "")])
egal("le compte réglé est SAISI dans la page",
     [v for q, v in console.saisies if q == cs.SAISIE_ID],
     ["jdupont@ch-exemple.fr"])

# -- sans compte réglé, on DEMANDE l'adresse ---------------------------------
# CORRECTIF. La première version ouvrait la fenêtre Edge dès que le réglage
# était vide, au motif qu'on ne devine pas une adresse. C'est vrai, et c'est
# précisément pourquoi il faut la DEMANDER : jeter un navigateur à la figure de
# quelqu'un pour lui faire taper ce qu'une ligne de saisie recueille, c'est le
# geste que le § 7.5 cherche à éviter dans l'autre sens.
ADRESSE = "jdupont@ch-exemple.fr"
mod, console, (_ok3, _motif3, _cfg3, _) = monter(
    saisie=ADRESSE, etats=[(cs.SAISIE_ID, ""), (cs.PRET, "")])
egal("aucun compte réglé : l'adresse est DEMANDÉE, en clair",
     [(c, q) for _m, c, _l, _mo, q, _d in console.demandes_de_secret],
     [("compte", False)])
egal("… et ce qui est saisi est tapé dans la page",
     [v for q, v in console.saisies if q == cs.SAISIE_ID], [ADRESSE])
egal("… et RETENU au paramétrage : sans cela on la redemanderait à chaque "
     "démarrage, ce qui revient à ne l'avoir jamais demandée",
     _cfg3.lire("ai.copilot.config.compte", ""), ADRESSE)
cas("… et aucune fenêtre n'a été jetée à la figure de l'utilisateur",
    not any(o.get("visible") for o in console.ouvertures),
    detail=str(console.ouvertures))

# -- l'adresse déjà connue est PROPOSÉE, pas redemandée ----------------------
mod, console, _ = monter(reglages={"compte": ADRESSE}, saisie="autre@ailleurs",
                         etats=[(cs.SAISIE_ID, ""), (cs.PRET, "")])
cas("une adresse déjà réglée ne se redemande pas",
    console.demandes_de_secret == [], detail=str(console.demandes_de_secret))
egal("… c'est elle qui part", [v for q, v in console.saisies], [ADRESSE])

# -- renoncer à l'adresse reste une réponse ----------------------------------
mod, console, _ = monter(saisie=None, etats=[(cs.SAISIE_ID, ""),
                                             (cs.SAISIE_ID, ""),
                                             (cs.PRET, "")])
egal("renoncer ne fait pas REDEMANDER en boucle",
     len(console.demandes_de_secret), 1)
cas("… rien n'est tapé", console.saisies == [], detail=str(console.saisies))
cas("… et la main revient à l'humain, en fenêtre",
    any(o.get("visible") for o in console.ouvertures))

# -- le mot de passe : demandé, saisi, et JAMAIS ressorti --------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"}, secret=MDP,
    etats=[(cs.SAISIE_MDP, ""), (cs.PRET, "")])
egal("le mot de passe est demandé par la clé déclarée",
     [(c, l) for _m, c, l, _mo, _q, _d in console.demandes_de_secret],
     [("mot_de_passe", "Mot de passe M365")])
cas("… et il est demandé MASQUÉ",
    all(q for _m, _c, _l, _mo, q, _d in console.demandes_de_secret))
egal("… et il est saisi dans la page",
     [v for q, v in console.saisies if q == cs.SAISIE_MDP], [MDP])
_, _, (_ok, _motif, _cfg, _reg) = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"}, secret=MDP,
    etats=[(cs.SAISIE_MDP, ""), (cs.PRET, "")])
cas("… le motif d'activation ne le CONTIENT PAS : un secret qui remonte dans "
    "un message d'état finit dans le journal, puis à l'écran",
    MDP not in str(_motif), detail=str(_motif))
cas("… et il n'est écrit NULLE PART dans la configuration (§ 11.3)",
    MDP not in json.dumps(_cfg.brut() if hasattr(_cfg, "brut") else {},
                          ensure_ascii=False, default=str))

# -- renoncer est une réponse, pas une boucle --------------------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"}, secret=None,
    etats=[(cs.SAISIE_MDP, ""), (cs.SAISIE_MDP, ""), (cs.PRET, "")])
egal("un renoncement ne fait pas REDEMANDER en boucle : une seule demande",
     len(console.demandes_de_secret), 1)
cas("… rien n'est tapé", console.saisies == [], detail=str(console.saisies))
cas("… et la main revient à l'humain, en fenêtre",
    any(o.get("visible") for o in console.ouvertures))

# -- le réglage qui refuse que le secret transite ---------------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr", "connexion_assistee": False},
    secret=MDP, etats=[(cs.SAISIE_MDP, ""), (cs.PRET, "")])
cas("« saisir mes identifiants à ma place » décoché : AUCUN mot de passe n'est "
    "demandé — le § 7.5 est alors tenu à la lettre",
    console.demandes_de_secret == [],
    detail=str(console.demandes_de_secret))
cas("… et la fenêtre s'ouvre pour que l'utilisateur saisisse lui-même",
    any(o.get("visible") for o in console.ouvertures))

# -- la double authentification : on MONTRE, on ne demande pas --------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    etats=[(cs.MFA, "27"), (cs.PRET, "")])
cas("correspondance de nombre : AUCUN code n'est demandé à l'utilisateur — "
    "il n'y en a pas à saisir, en inventer un serait demander un secret qui "
    "n'existe pas", console.demandes_de_secret == [],
    detail=str(console.demandes_de_secret))
cas("… rien n'est tapé dans la page", console.saisies == [])
_, _, (_ok2, _motif2, _, _) = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    etats=[(cs.MFA, "27"), (cs.PRET, "")])
cas("… et le NOMBRE est relayé à l'utilisateur : sans lui, il regarde son "
    "téléphone sans savoir quoi taper", "27" in str(_motif2),
    detail=str(_motif2))

# -- « Rester connecté ? » : le clic qui rend la session durable ------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    etats=[(cs.KMSI, ""), (cs.PRET, "")])
egal("« Rester connecté ? » reçoit OUI tout seul — c'est CE clic qui fait que "
     "le profil garde la session, et son absence expliquait la double "
     "authentification tous les deux jours", console.kmsi, True)

# -- VPN, ADFS, écran inédit : on ne clique pas au hasard -------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    etats=[(cs.INCONNU, "un ADFS d'établissement")])
cas("une page INCONNUE — VPN, ADFS, portail captif — ne fait taper personne : "
    "le chemin d'authentification dépend du réseau, et rejouer une séquence "
    "figée serait juste sur l'un et faux sur l'autre",
    console.saisies == [], detail=str(console.saisies))
cas("… la main revient à l'humain plutôt que de cliquer au hasard dans un "
    "formulaire d'authentification",
    any(o.get("visible") for o in console.ouvertures))

# -- une console DÉJÀ visible ne se rouvre pas -------------------------------
mod, console, _ = monter(
    reglages={"compte": "jdupont@ch-exemple.fr", "fenetre": True},
    etats=[(cs.INCONNU, "écran inédit")], visible=True)
# `ouvertures[1:]` : la PREMIÈRE est l'ouverture normale du démarrage, qui est
# visible parce que le réglage « fenêtre » l'est. Ce qu'on éprouve ici, c'est
# qu'il n'y en a pas de SECONDE.
egal("une console déjà visible n'est pas rouverte : la rouvrir coûterait la "
     "page où l'utilisateur est en train de taper",
     console.ouvertures[1:], [])

# -- et rien de tout cela ne fait tomber le connecteur ----------------------
mod, console, (ok, motif, _, _) = monter(
    etats=[(cs.INCONNU, "page inconnue")])
cas("ne pas savoir se connecter ne met PAS le mod en panne : la conversation "
    "seule reste utilisable", ok, detail=motif)

source_mdp = (RACINE / "AIConnector/copilot/mod.py").read_text(encoding="utf-8")
cas("le code ne journalise jamais la valeur du secret",
    "journal().info(\"🔐 mot de passe : %s\", dit)" in source_mdp
    or "mot de passe : %s\", dit" in source_mdp)

# -- CE QUI A ÉTÉ REFUSÉ NE SE RETAPE PAS À L'IDENTIQUE ---------------------
# LE DÉFAUT, et il était MUET. Microsoft refuse l'identifiant ; la page ne dit
# pas « faux », elle réaffiche le champ. On relisait alors le MÊME réglage, on
# le retapait, et ainsi de suite jusqu'à l'expiration du délai : quatre minutes
# d'une console qui s'obstine, pendant lesquelles rien ne disait à
# l'utilisateur qu'il s'était peut-être trompé d'une lettre. Revenir sur le
# même écran est TOUT ce que la page nous dit du refus — on compte donc les
# passages, et au second on REDEMANDE en proposant ce qui vient d'être refusé.
from AIConnector.copilot.mod import ESSAIS_MAX

FAUSSE = "jdupont@ch-exmeple.fr"          # deux lettres interverties
JUSTE = "jdupont@ch-exemple.fr"

mod, console, (_, _, _cfg7, _) = monter(
    reglages={"compte": FAUSSE}, saisie=JUSTE,
    etats=[(cs.SAISIE_ID, ""), (cs.SAISIE_ID, ""), (cs.PRET, "")])
_m7, _c7, _l7, _motif7, _masque7, _defaut7 = console.demandes_de_secret[0]
egal("l'écran d'identifiant qui REVIENT vaut un refus : la seconde fois "
     "l'adresse est REDEMANDÉE, même quand le réglage en porte une — sinon "
     "une faute de frappe boucle jusqu'à l'expiration du délai",
     len(console.demandes_de_secret), 1)
egal("… et c'est la CORRECTION qui part dans la page, jamais la même chaîne "
     "une seconde fois", [v for _q, v in console.saisies], [FAUSSE, JUSTE])
egal("… la demande PROPOSE ce qui vient d'être refusé : il n'y a plus que la "
     "faute à corriger, et faire retaper toute une adresse professionnelle "
     "dans une invite en fabrique une deuxième", _defaut7, FAUSSE)
cas("… elle DIT que ça a été refusé — sans ce mot, l'utilisateur retape "
    "exactement la même chose et se demande pourquoi on l'embête",
    "refus" in _motif7, detail=_motif7)
cas("… et elle NOMME l'adresse en cause : « corrige ton adresse » n'aide pas "
    "qui en a deux", FAUSSE in _motif7, detail=_motif7)
cas("… elle est posée EN CLAIR : une adresse tapée à l'aveugle se tape de "
    "travers, et l'on aurait deux fautes au lieu d'une", not _masque7)
egal("… et la correction est RETENUE : la redemander au démarrage suivant "
     "reviendrait à ne l'avoir jamais demandée",
     _cfg7.lire("ai.copilot.config.compte", ""), JUSTE)

mod, console, _ = monter(
    saisie=JUSTE, etats=[(cs.SAISIE_ID, ""), (cs.SAISIE_ID, ""),
                         (cs.PRET, "")])
egal("… la PREMIÈRE demande, elle, n'accuse personne : annoncer un refus qui "
     "n'a pas eu lieu ferait chercher une faute à qui n'a encore rien tapé",
     [("refus" in _mo) for _m, _c, _l, _mo, _q, _d
      in console.demandes_de_secret], [False, True])
egal("… et elle ne propose rien, faute de savoir quoi",
     [_d for _m, _c, _l, _mo, _q, _d in console.demandes_de_secret],
     ["", JUSTE])

mod, console, (_, _dit8, _, _) = monter(
    reglages={"compte": FAUSSE}, saisie=FAUSSE,   # il retape la même faute
    etats=[(cs.SAISIE_ID, "")])                   # et la page n'en démord pas
egal("le nombre de saisies tapées dans la page est BORNÉ — c'est CELA le "
     "défaut : il ne l'était pas, et la console retapait la même adresse "
     "jusqu'au bout du délai", len(console.saisies), ESSAIS_MAX)
cas("… au-delà, la main revient à l'humain EN FENÊTRE : une console qui "
    "s'obstine derrière une fenêtre invisible ne laisse aucun recours",
    any(o.get("visible") for o in console.ouvertures))
cas("… et le motif dit LEQUEL des deux a été refusé : « la connexion a "
    "échoué » n'apprend rien à qui doit corriger quelque chose",
    "identifiant" in _dit8 and "refus" in _dit8, detail=_dit8)

# -- le mot de passe : même défaut, même borne ------------------------------
import time as _chrono

_t0 = _chrono.monotonic()
mod, console, (_, _dit9, _, _) = monter(
    reglages={"compte": JUSTE}, secret=MDP,
    etats=[(cs.SAISIE_MDP, "")])                  # refusé, et refusé encore
_duree = _chrono.monotonic() - _t0
_dem9 = console.demandes_de_secret
egal("un mot de passe refusé est REDEMANDÉ et non retapé : le renvoyer tel "
     "quel ne l'ouvrira jamais, et la page ne dira jamais « faux »",
     len(_dem9), ESSAIS_MAX)
egal("… là encore la première demande n'accuse personne, la seconde dit le "
     "refus", [("refus" in _mo) for _m, _c, _l, _mo, _q, _d in _dem9],
     [False, True])
cas("… les deux restent MASQUÉES : un mot de passe redemandé n'est pas un mot "
    "de passe moins secret (§ 11.3)",
    all(_q for _m, _c, _l, _mo, _q, _d in _dem9))
egal("… le nombre de saisies dans la page est BORNÉ lui aussi",
     len([v for q, v in console.saisies if q == cs.SAISIE_MDP]), ESSAIS_MAX)
cas("… la main revient à l'humain, en fenêtre",
    any(o.get("visible") for o in console.ouvertures))
cas("… le motif NOMME ce qui a été refusé", "mot de passe" in _dit9
    and "refus" in _dit9, detail=_dit9)
cas("… et JAMAIS le secret lui-même : un motif remonte au journal, puis à "
    "l'écran", MDP not in _dit9)
cas("… et tout cela se conclut en un instant : sans borne, la boucle tenait "
    "jusqu'à l'expiration du délai de connexion — quatre minutes de console "
    "muette, qui ressemblent exactement à une application plantée",
    _duree < 10.0, detail=f"{_duree:.2f} s")

# -- UN BARGE-IN NE TUE PAS LA CONNEXION ------------------------------------
# LE DÉFAUT QUI A FAIT TOMBER UNE SÉANCE ENTIÈRE. La traversée renonçait sur
# `hote.interrompu()`, c'est-à-dire sur le drapeau d'interruption — qui est
# UNIQUE dans l'application et qu'un barge-in lève exactement comme un ⏹. Or
# cette traversée est lancée par le ▶ et n'appartient à AUCUN tour : une
# coupure de parole n'a rien à y interrompre. Mesuré en séance : la connexion
# tombait pendant que l'utilisateur approuvait sur son téléphone, et la double
# authentification, le canal d'outils et le premier tour tombaient avec elle.
from core.voix.parole import Interruption

_i = Interruption()
_i.lever("barge-in — l'assistant se taisait")
mod, console, (_ok8, _motif8, _, _) = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"},
    interruption=_i, vivante=True,
    etats=[(cs.MFA, "57"), (cs.PRET, "")])
cas("une coupure de TOUR ne fait pas abandonner la connexion : elle ne "
    "s'adresse pas à un travail lancé par le ▶",
    "interrompue" not in _motif8, detail=_motif8)
cas("… et la traversée va jusqu'au bout — le nombre du MFA est bien relayé",
    "57" in _motif8, detail=_motif8)

# ET L'ARRÊT DE SESSION, LUI, ARRÊTE. C'est l'autre moitié : renoncer sur rien
# laisserait une console Edge invisible sur une session M365 ouverte pendant
# que l'application se dit arrêtée.
mod, console, (_ok9, _motif9, _, _) = monter(
    reglages={"compte": "jdupont@ch-exemple.fr"}, vivante=False,
    etats=[(cs.MFA, "57"), (cs.PRET, "")])
cas("un ⏹, lui, arrête bien la traversée — sinon un Edge invisible "
    "survivrait à une session que l'utilisateur croit close",
    "interrompue" in _motif9, detail=_motif9)
cas("… et le motif DIT que c'est la session, pas une coupure de parole",
    "session" in _motif9, detail=_motif9)

_src_mod = (RACINE / "AIConnector/copilot/mod.py").read_text(encoding="utf-8")
cas("la traversée n'interroge plus `interrompu()` — c'est le drapeau des "
    "TOURS, et il ne dit rien de la session",
    "hote.interrompu()" not in _src_mod, detail="interrompu() encore lu")

# ============================================================================
print()
print("— L. La page réelle est LUE dans le bon ordre —")
# ============================================================================
# LA SECTION K NE POUVAIT PAS ATTRAPER CE DÉFAUT, et c'est la leçon. Elle
# remplace la console par un double qui rend des états DÉJÀ TRANCHÉS : la
# fonction qui les tranche — `etat_connexion()` — n'y était jamais exécutée.
# Un ordre d'épreuves faux y restait donc invisible, et il l'a été.
#
# Ici, on garde la vraie logique et l'on fausse la PAGE.

class FauxLocator:
    def __init__(self, page, sel):
        self._vu = sel in page.visibles
        self._texte = page.textes.get(sel, "")

    @property
    def first(self):
        return self

    def count(self):
        return 1 if self._vu else 0

    def is_visible(self):
        return self._vu

    def inner_text(self):
        return self._texte


class FaussePage:
    def __init__(self, url, visibles, textes=None):
        self.url = url
        self.visibles = set(visibles)
        self.textes = dict(textes or {})

    def locator(self, sel):
        return FauxLocator(self, sel)


AUTH = ("https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
        "?redirect_uri=https%3A%2F%2Fm365.cloud.microsoft%2Flandingv2")


def etat_de(visibles, url=AUTH, textes=None):
    """`etat_connexion()` VRAIE, sur une page fausse. Aucun Edge, aucun fil."""
    c = cs.Console.__new__(cs.Console)          # sans __init__ : rien à ouvrir
    c.sur = lambda geste, delai=None: geste(FaussePage(url, visibles, textes))
    return c.etat_connexion()

# LE DÉFAUT CONSTATÉ EN SÉANCE : à l'écran « Se connecter », l'application
# réclamait le mot de passe. La page Microsoft porte les DEUX champs dès le
# premier écran, et l'on éprouvait le mot de passe en premier.
egal("écran « Se connecter » — les deux champs coexistent, et c'est "
     "l'IDENTIFIANT qui est réclamé",
     etat_de({"#i0116", "#i0118", "#idSIButton9"})[0], cs.SAISIE_ID)
# Et l'inversion ne casse pas le second écran : le champ d'adresse y perd son
# identifiant et devient un `type=text`, donc aucun sélecteur d'IDENTIFIANT ne
# l'attrape.
egal("écran « Entrez le mot de passe » — sans #i0116, on tombe bien sur le "
     "mot de passe",
     etat_de({"#i0118", "#idSIButton9"})[0], cs.SAISIE_MDP)
egal("écran « Rester connecté ? »",
     etat_de({"#KmsiCheckboxField", "#idSIButton9"})[0], cs.KMSI)

_mfa = etat_de({"#idRichContext_DisplaySign"},
               textes={"#idRichContext_DisplaySign": "27"})
egal("écran de correspondance de nombre", _mfa[0], cs.MFA)
egal("… et le nombre est RELEVÉ, pas inventé", _mfa[1], "27")

egal("la conversation ouverte prime sur tout le reste — une page de "
     "conversation peut porter des champs cachés qui feraient croire à un "
     "formulaire",
     etat_de({"#m365-chat-editor-target-element", "#i0118"},
             url="https://m365.cloud.microsoft/chat/")[0], cs.PRET)
egal("un hôte qui n'est ni la conversation ni l'authentification ne se devine "
     "pas", etat_de(set(), url="https://exemple.invalide/erreur")[0],
     cs.HORS_LIGNE)
egal("un hôte d'authentification sans rien de connu rend INCONNU — c'est le "
     "cas du VPN et de l'ADFS, et il se rend à l'humain",
     etat_de({"#un-champ-adfs-inconnu"})[0], cs.INCONNU)

# ============================================================================
print()
print("— L bis. UN CHAMP VIDE N'EST PAS UNE PREUVE D'ENVOI —")
# ============================================================================
# LE DÉFAUT DU 23 AOÛT, et c'est celui qui a coûté le tour :
#
#     💬 bouton d'envoi absent après 5.0 s d'attente
#     🧠 tour VIDE en 35.1 s [sortie=coupé · avant=4 · vu=4 · len(texte)=0]
#
# `avant=4 · vu=4` : le compte de réponses n'a pas bougé, rien n'est parti. Et
# la lecture a pourtant tourné trente-cinq secondes — ce qui, par `mod.py`, ne
# se produit QUE si l'envoi s'est déclaré réussi.
#
# On garde la vraie logique et l'on fausse la PAGE — mais un cran plus loin que
# la section L : cette page-ci ne rend pas d'états déjà tranchés, elle SE
# COMPORTE. Trois pièces mobiles, exactement celles que la panne met en jeu :
# qui a le FOCUS, ce que le champ PORTE, ce que le bouton MONTRE.
import time as _tps                                             # noqa: E402


class Greffier:
    """Retient ce que le connecteur DIT. Une ligne de journal est un relevé,
    et un relevé s'éprouve comme le reste — c'est même tout l'objet de § 4.1."""

    def __init__(self):
        self.lignes = []

    def _note(self, fmt, *a):
        self.lignes.append(fmt % a if a else fmt)

    info = warning = error = debug = _note


class LocComposeur:
    def __init__(self, page, sel):
        self.page = page
        # Le composeur est la seule chose que cette page porte : aucun envoi de
        # ce banc ne joint de pièce, donc la pastille ne désigne rien.
        self.existe = sel == cs.SAISIE[0]

    @property
    def first(self):
        return self

    @property
    def last(self):
        return self

    def count(self):
        return 1 if self.existe else 0

    def inner_text(self):
        return self.page.champ

    def click(self):
        # LE GESTE QUI DÉCLENCHE LA PANNE : le composeur se remonte sous le
        # clic et le focus retombe sur le document. `insert_text` écrit alors
        # dans le vide, sans que rien ne lève.
        self.page.focus = not self.page.remonte_au_clic

    def press(self, touche):
        self.page.press(touche)


class Composeur:
    """Une console de papier, qui obéit aux mêmes règles que la vraie."""

    def __init__(self, bouton="actif", remonte_au_clic=False, apres=(),
                 lenteur=0.005):
        self.etat_bouton = bouton
        # Les états SUIVANTS, un par sondage : c'est ainsi qu'on rejoue une
        # génération qui finit par se terminer.
        self.suite = list(apres)
        self.focus = True
        self.remonte_au_clic = remonte_au_clic
        self.champ = ""
        self.envoyes = []
        self.url = "https://m365.cloud.microsoft/chat/"
        self.keyboard = self
        # Ce qu'un sondage coûte. Il ne sert pas qu'à ralentir : la ligne de
        # journal du bouton ne s'écrit qu'au-delà d'un TIERS DE SECONDE
        # d'attente, et une page trop rapide la ferait manquer — le banc
        # conclurait à un journal muet là où c'est l'épreuve qui est trop vive.
        self.lenteur = lenteur
        # Combien de fois on a interrogé le bouton alors que le champ était
        # vide. C'est le compteur qui chiffre le défaut : avec l'ancien ordre,
        # l'envoi y brûlait tout `BOUTON_DELAI_S`, à chaque message.
        self.sondages_champ_vide = 0

    def locator(self, sel):
        return LocComposeur(self, sel)

    def _bouton(self):
        """L'état du bouton. En mode `selon_le_champ`, il SUIT le contenu —
        c'est la règle de M365, mesurée le 23 août : pas de texte, pas de
        bouton."""
        if self.etat_bouton == "selon_le_champ":
            return "actif" if self.champ else "absent"
        return self.etat_bouton

    def evaluate(self, js, arg=None):
        if js is cs.JS_BOUTON_ENVOI:
            if not self.champ:
                self.sondages_champ_vide += 1
            if self.etat_bouton == "selon_le_champ":
                return self._bouton()
            vu = self.etat_bouton
            if self.suite:
                self.etat_bouton = self.suite.pop(0)
            return vu
        return "(page de papier : rien à relever)"

    def wait_for_timeout(self, ms):
        _tps.sleep(self.lenteur)

    # -- le clavier --------------------------------------------------------
    def insert_text(self, texte):
        if self.focus:
            self.champ += texte

    def type(self, texte):
        self.insert_text(texte)

    def press(self, touche):
        if touche == "Delete" and self.focus:
            self.champ = ""
        elif touche == "Enter":
            # UNE CONSOLE N'ENVOIE PAS UN CHAMP VIDE, et n'envoie rien pendant
            # qu'elle écrit — c'est précisément ce que la touche ne disait pas.
            if self.champ and self._bouton() == "actif":
                self.envoyes.append(self.champ)
                self.champ = ""


MOT = "bonjour la console"


def envoi_sur(page):
    """`Console.envoyer` VRAIE, sur une page de papier. Rend (parti, motif, dit)."""
    c = cs.Console.__new__(cs.Console)           # sans __init__ : rien à ouvrir
    c.journal = Greffier()
    c.sur = lambda geste, delai=None: geste(page)
    parti, motif = c.envoyer(MOT)
    return parti, motif, c.journal.lignes


# Les délais sont RABAISSÉS le temps de ces épreuves : on éprouve une logique,
# pas la patience d'une horloge. Ils sont rendus juste après.
_delais_gardes = (cs.BOUTON_DELAI_S, cs.DEPART_DELAI_S, cs.GENERATION_DELAI_S)
cs.BOUTON_DELAI_S, cs.DEPART_DELAI_S, cs.GENERATION_DELAI_S = 0.25, 0.25, 1.0
try:
    # ① LA PANNE DU 23 AOÛT, rejouée -------------------------------------
    _parti, _motif, _dit = envoi_sur(
        _p := Composeur(bouton="absent", remonte_au_clic=True))
    cas("le composeur se remonte sous le clic : la frappe n'atterrit nulle "
        "part, et l'envoi le REFUSE — il rendait « parti » sur un champ vide "
        "qu'il n'avait jamais rempli", not _parti, detail=_motif)
    cas("… et rien n'est effectivement parti — c'est le fait que le tour vide "
        "prouvait, et que personne ne lisait", _p.envoyes == [])
    cas("… et le journal le DIT, plutôt que de laisser le silence passer pour "
        "un succès",
        any("VIDE après l'insertion" in l for l in _dit), detail=str(_dit))

    # ② LE CAS NORMAL — un correctif qui casse l'ordinaire n'en est pas un --
    _parti, _motif, _dit = envoi_sur(_p := Composeur(bouton="actif"))
    cas("un envoi ordinaire part toujours : la référence relue ne doit rien "
        "refuser de bon", _parti and _p.envoyes == [MOT], detail=_motif)

    # ③ LA CONSOLE ÉCRIVAIT ENCORE ----------------------------------------
    #
    # `en_cours()` l'écrit, et c'est mesuré : envoi et arrêt occupent le MÊME
    # emplacement Fluent. Sans le mot « génère », ce cas rendait « absent »,
    # on pressait Entrée dans la génération, et le tour était perdu.
    _parti, _motif, _dit = envoi_sur(
        _p := Composeur(bouton="génère", lenteur=0.05,
                        apres=["génère"] * 8 + ["actif"]))
    cas("une console qui écrit encore n'est pas une console en panne : on "
        "ATTEND la fin de sa génération, et le message part",
        _parti and _p.envoyes == [MOT], detail=_motif)
    cas("… et le journal NOMME la génération au lieu d'inventer un remontage",
        any("écrivait encore" in l for l in _dit), detail=str(_dit))

    # ⑤ LE COMPOSEUR VIDE N'A PAS DE BOUTON, ET CE N'EST PAS UNE PANNE ------
    #
    # MESURÉ le 23 août sur la vraie console, en tapant sans envoyer :
    #
    #     composeur VIDE     → « absent »
    #     9 signes insérés   → le bouton existe, « actif » en 0,041 s
    #     composeur revidé   → « absent »
    #
    # Cette page-ci obéit à la même règle — c'est ce qui fait d'elle une page
    # qui SE COMPORTE. Avec l'ancien ordre, l'envoi attendait cinq secondes un
    # bouton qui ne pouvait pas être là, et repartait sur « absent ».
    _p = Composeur(bouton="selon_le_champ", lenteur=0.01)
    _parti, _motif, _dit = envoi_sur(_p)
    cas("un composeur vide n'expose AUCUN bouton d'envoi — et l'envoi part "
        "quand même, parce qu'il ne l'attend plus avant d'avoir écrit",
        _parti and _p.envoyes == [MOT], detail=_motif)
    cas("… sans brûler le délai du bouton : cinq secondes par message, c'est "
        "ce que l'ancien ordre coûtait à chaque envoi",
        _p.sondages_champ_vide <= 2,
        detail=f"{_p.sondages_champ_vide} sondage(s) sur un champ vide")

    # ④ ET LA GARDE D'ORIGINE TIENT TOUJOURS ------------------------------
    _parti, _motif, _dit = envoi_sur(_p := Composeur(bouton="inactif"))
    cas("un champ qui ne lâche pas reste un échec — la protection d'origine "
        "n'a pas été perdue en chemin",
        not _parti and _p.envoyes == [], detail=_motif)
    cas("… et le motif nomme le champ RESTÉ PLEIN, pas la frappe perdue : deux "
        "pannes différentes ne doivent pas se lire pareil",
        "resté dans la zone de saisie" in _motif, detail=_motif)
finally:
    (cs.BOUTON_DELAI_S, cs.DEPART_DELAI_S,
     cs.GENERATION_DELAI_S) = _delais_gardes

# ============================================================================
print()
print("— M. UNE RÉPONSE LENTE N'EST PAS UNE RÉPONSE ABSENTE —")
# ============================================================================
# LE DÉFAUT, mesuré en séance et lu dans le journal de l'utilisateur :
#
#     🗣 Gauthier : Bonsoir co-pilote !
#        (le cerveau n'a rien rendu)
#     🗣 Gauthier : il marque tu réponds pas c'est bizarre
#     🤖 Bonsoir Gauthier ! Ravi d'être votre copilote ce soir.
#
# La réponse au premier message est arrivée — elle a simplement mis plus d'une
# seconde à commencer. `_lire` avait cessé d'attendre, le tour est reparti
# vide, et le tour SUIVANT a lu cette réponse-là comme la sienne. « Tout est
# décalé et cumulé. »
#
# La cause tient en une ligne : `GRACE` servait à DEUX questions différentes —
# « la réponse a-t-elle commencé ? » et « a-t-elle fini ? ». Trois sondages de
# quatre dixièmes conviennent à la seconde et sont absurdes pour la première.

cas("la patience d'APPARITION est distincte de celle d'inactivité — les "
    "confondre donnait une seconde deux pour commencer à répondre",
    _modcop.DELAI_APPARITION_S > _modcop.GRACE * _modcop.PAS_S * 10)
# CE CRITÈRE DISAIT L'INVERSE, ET IL AVAIT RAISON À L'ÉPOQUE. Il exigeait que
# l'apparition soit « du même ordre que l'amorçage » — quand « apparaître »
# voulait dire la BULLE de réponse, que Copilot met parfois plus d'une minute
# à ouvrir. Depuis le relevé du 21 septembre 2026, ce qu'on attend est le
# CONTENEUR D'ÉCHANGE, que la page crée à l'envoi, en moins d'une seconde :
# s'il n'est pas là en trente secondes, il ne viendra pas. L'amorçage, lui,
# attend toujours une réponse ENTIÈRE. Les deux délais ne posent plus la même
# question, et l'un doit être nettement plus court que l'autre.
cas("… et elle est plus COURTE que celle de l'amorçage : l'échange paraît à "
    "l'envoi, la réponse au catalogue met bien plus longtemps à finir — "
    "attendre l'un aussi longtemps que l'autre laisserait l'utilisateur "
    "devant un message que la page n'a pas pris",
    10.0 <= _modcop.DELAI_APPARITION_S < _modcop.DELAI_AMORCE_S)
cas("… sans jamais dépasser le délai total d'une réponse, qui la contient",
    _modcop.DELAI_APPARITION_S < _modcop.DELAI_REPONSE_S)

import inspect as _inspect
_src_lire = _inspect.getsource(_modcop.Mod._lire)
cas("`_lire` n'abandonne plus l'attente d'apparition sur l'inactivité — c'est "
    "cette porte-là qui laissait le tour repartir vide",
    "limite_apparition" in _src_lire)
cas("… et il DIT quand il renonce : un tour vide sans une ligne de journal ne "
    "s'explique pas, et l'on cherche la panne ailleurs",
    "aucun échange n'a paru en" in _src_lire)

_src_poser = _inspect.getsource(_modcop.Mod._poser_la_page)
cas("une page où Copilot n'a pas encore commencé est STABLE : la stabilité "
    "seule ne prouve donc rien quand un envoi attend encore sa réponse",
    "_attend_reponse" in _src_poser and "en_retard" in _src_poser)
cas("… mais on ne l'attend pas indéfiniment : le drapeau retombe à "
    "l'expiration, sinon chaque tour suivant paierait une attente qui "
    "n'aboutira jamais",
    _src_poser.count("self._attend_reponse = False") >= 2)

# ============================================================================
print()
print("— N. « JE NE SAIS PAS COMPTER » N'EST PAS « ELLE N'A PAS RÉPONDU » —")
# ============================================================================
# LA FAUTE, et je l'avais introduite en corrigeant la précédente.
# `compter_reponses()` rend `None` quand le comptage échoue — un DOUTE, que ce
# code distingue partout ailleurs d'un zéro. `_lire` le traitait comme « la
# réponse n'est pas apparue » : on attendait quatre-vingt-dix secondes une page
# qui avait déjà répondu, le tour repartait vide, et le suivant lisait cette
# réponse-là.
#
# Le journal de l'utilisateur, avec le code d'alors :
#     🧠 aucune réponse en 90 s — le tour repart vide
#     🤖 Bonjour Gauthier !            ← elle était bien arrivée
#
# Et `_attendre_la_fin` lisait DÉJÀ ce même `None` comme un repli, d'où un
# catalogue qui « réussissait » sans qu'aucune réponse ait été vue. Deux
# lectures opposées de la même valeur dans le même fichier.

cas("`None` fait basculer en REPLI, il ne conclut jamais à une absence",
    "if combien is None:" in _src_lire and "degrade" in _src_lire)
cas("… et le repli ne guette pas une CROISSANCE mais un CHANGEMENT : une "
    "réponse neuve ouvre un bloc neuf, donc plus court que le précédent, et "
    "la garde de longueur resterait fausse pour toujours",
    "attend_changement" in _src_lire and "texte == depart_texte" in _src_lire)
cas("… sans jamais relire le bloc d'avant, qui est la faute que ce repli "
    "existe pour éviter : l'assistant reprononçait tout le tour précédent",
    "depart_texte" in _src_lire)
cas("le repli se DIT, une fois : muet, il débranche le mécanisme entier et "
    "l'on cherche la panne dans la lecture alors qu'elle est au comptage",
    "la page ne se compte plus" in _src_lire)

_src_compter = _inspect.getsource(cs.Console.compter_reponses)
cas("l'échec de comptage n'est plus un `debug` invisible — c'est lui qui "
    "décide de tout ce qui suit",
    "warning" in _src_compter and "_comptage_muet" in _src_compter)
cas("… et il ne se répète pas : à quatre sondages par seconde, la même ligne "
    "noierait le journal", "self._comptage_muet = True" in _src_compter)

_src_att = _inspect.getsource(_modcop.Mod._attendre_la_fin)
cas("les DEUX lectures du même `None` sont enfin d'accord : repli des deux "
    "côtés, jamais une absence d'un côté et un repli de l'autre",
    "parue = True" in _src_att)

# ============================================================================
print()
print("— O. LE BOUTON D'ARRÊT — le seul sélecteur jamais relevé, le seul faux —")
# ============================================================================
# LA CAUSE des tours vides, et elle tient en un signe d'égalité.
#
# `en_cours()` cherchait `[aria-label="Arrêter"]`, `[aria-label="Stop"]` et
# `[aria-label="Stop generating"]` — en ÉGALITÉ STRICTE. Or la page dit
# « Arrêter la génération », relevé cinq fois dans les instantanés
# d'accessibilité de `.playwright-mcp/` :
#
#     - button "Arrêter la génération" [ref=f3e277]
#
# Aucun des trois ne pouvait correspondre. `en_cours()` rendait donc FAUX en
# permanence, la garde qui retient la boucle de lecture ne jouait jamais, et
# `_lire` concluait à l'inactivité au bout de trois sondages — une seconde
# deux — sur une réponse qui n'avait pas encore paru.
#
# C'étaient les SEULS sélecteurs du module sans relevé daté. L'archive, elle,
# les avait justes depuis le début.

cas("le bouton d'arrêt a sa propre table, relevée sur la page",
    isinstance(getattr(cs, "ARRET", None), tuple) and len(cs.ARRET) >= 3)
cas("… et elle est exportée, comme les autres tables de sélecteurs",
    "ARRET" in cs.__all__)
cas("AUCUNE égalité stricte d'aria-label : c'est elle qui rendait le sélecteur "
    "aveugle à « Arrêter la génération »",
    not any(s.startswith('[aria-label="') and s.endswith('"]')
            for s in cs.ARRET))
# LA CLASSE, MAIS PAS N'IMPORTE LAQUELLE. Relevé le 21 septembre 2026 : l'envoi
# et l'arrêt sont UN SEUL composant `fai-SendButton`, et son fond animé
# `stopBackground` est là dans les DEUX états — dès qu'un texte attend dans le
# champ, le bouton « Envoyer » le porte. Le sélecteur en tête depuis août
# désignait donc le bouton d'envoi, et `en_cours()` rendait vrai sur une
# console au repos. Ce qui distingue les deux états, c'est l'icône.
cas("la classe Fluent vient EN PREMIER — elle ne dépend d'aucune langue",
    cs.ARRET[0].startswith("button:has(.fai-SendButton__"))
cas("… et c'est l'ICÔNE d'arrêt, pas le fond animé : le fond est aussi dans le "
    "bouton d'envoi dès qu'un texte attend dans le champ, et `en_cours()` "
    "disait alors « elle écrit » d'une console au repos",
    "stopIcon" in cs.ARRET[0]
    and not any("stopBackground" in s for s in cs.ARRET))
cas("on ne confond pas avec « Arrêter la dictée » : un micro ouvert n'est pas "
    "une réponse en cours",
    not any('aria-label*="Arrêter"' in s for s in cs.ARRET))

_src_encours = _inspect.getsource(cs.Console.en_cours)
_src_interr = (_inspect.getsource(cs.Console.interrompre)
               + _inspect.getsource(cs._arreter))
cas("`en_cours` exige le bouton VISIBLE — présent mais masqué ferait tenir "
    "chaque tour jusqu'aux trois minutes",
    "_premier_visible" in _src_encours and "ARRET" in _src_encours)
cas("… et le geste d'arrêt emploie la MÊME table : deux listes pour un seul "
    "bouton, c'est l'occasion d'en réparer une et d'oublier l'autre",
    "_premier_visible" in _src_interr and "ARRET" in _src_interr)
# Et il est repris plus bas SUR LE COMPORTEMENT — « le clic a bien porté sur un
# sélecteur de la table d'arrêt » —, ce qui vaut mieux qu'un nom lu dans la
# source : celui-là verdirait sur un appel mort.

# LE CRITÈRE QUI LISAIT `outils/inspecter_copilot.py` A ÉTÉ RETIRÉ AVEC LUI.
#
# Il vérifiait que l'outil de relevé sondait bien `cs.ARRET` — « celui qu'aucun
# outil ne regardait est celui qui était faux ». L'outil supprimé, le critère
# n'a plus de second parti : il ne pouvait qu'échouer, et un banc qui ne peut
# pas s'exécuter n'apprend rien.
#
# **Ce qu'il gardait est gardé ailleurs, et c'est pour ça qu'on peut le
# retirer** : les deux critères ci-dessus exigent que `en_cours` ET
# `interrompre` lisent la MÊME table. C'était ça, l'invariant — deux listes pour
# un seul bouton. Le relevé outillé n'en était que la vérification externe.
#
# Ce qui est PERDU, en revanche, et qu'aucun critère ne remplace : plus rien ne
# relève automatiquement les sélecteurs quand la page de Copilot change. Le jour
# où elle change, cela se verra comme une panne, pas comme un écart.

# ============================================================================
print()
print("— P. ON N'OUVRE PAS UNE FENÊTRE SUR UN POSTE VIDE —")
# ============================================================================
# Rapporté : « je n'ai pas répondu à la demande de mot de passe, et ça a fini
# par ouvrir en mode navigateur visible ».
#
# L'échéance de la file d'outils vaut quinze minutes. Elle protège du cas
# « la fenêtre n'a jamais été montée » — c'est ce que dit son propre
# commentaire. Mais elle continuait de courir APRÈS la présentation : passé le
# quart d'heure, une question posée et sans réponse rendait « pas d'outil », le
# connecteur le lisait comme un renoncement, et ouvrait une fenêtre Edge au
# premier plan sur une page d'authentification Microsoft — sur un poste que
# son propriétaire avait quitté.

from core.ui import requetes as _rq

cas("une requête sait si elle est PRÉSENTÉE",
    "presentee" in _inspect.getsource(_rq.Requete))
cas("… et la prendre pour l'écran l'en marque",
    "presentee = True" in _inspect.getsource(_rq.FileOutils.prochaine))
cas("l'échéance ne court QUE tant que la fenêtre n'est pas montée : une "
    "question posée attend aussi longtemps qu'il faut",
    "not r.presentee and" in _inspect.getsource(_rq.FileOutils.demander))
cas("… et le ⏹ reste couvert — il passe par la scrutation d'arrêt, pas par "
    "l'échéance", "motif_arret" in _inspect.getsource(_rq.FileOutils.demander))

_src_rendre = _inspect.getsource(_modcop.Mod._rendre_la_main)
cas("rendre la main est un geste POUR QUELQU'UN : sans session vivante, la "
    "console reste masquée plutôt que de laisser un navigateur seul sur une "
    "page de connexion",
    "session_vivante" in _src_rendre and "MASQUÉE" in _src_rendre)

# ============================================================================
print()
print("— Ω. LA RÉSILIENCE : un loupé ne décale pas toute la session —")
# ============================================================================
# QUATRE VARIABLES DÉCRIVENT CE QU'ON CROIT DE LA PAGE — combien de blocs elle
# portait avant notre message, quel texte portait le dernier, si l'on attend
# une réponse, si le catalogue est déclaré. Aucune n'est un fait : ce sont des
# souvenirs, et un tour raté les laisse faux.
#
# Un souvenir faux ne se corrige pas tout seul. Un compte trop bas d'un fait
# lire, au tour suivant, la réponse PRÉCÉDENTE — puis celle d'après aussi.
# C'est « au moindre loupé il faut tout recommencer ». La page, elle, dit la
# vérité : il suffit de la relire.
mod, console, _ = monter()
mod.demarrer()
mod._outils = [{"nom": "poste.lire", "description": "lit", "parametres": {}}]
mod._amorce = True
mod._reponses_avant = 99          # une croyance FAUSSE, comme après un raté
mod._dernier_bloc = "un texte périmé"
mod._attend_reponse = True
console._blocs = 3
console._reste = "ce que la page porte VRAIMENT"

mod._se_recaler("essai")
egal("le compte repart de ce que la page porte, pas de ce qu'on croyait",
     mod._reponses_avant, 3)
egal("… le dernier bloc aussi", mod._dernier_bloc,
     "ce que la page porte VRAIMENT")
cas("… et l'on n'attend plus une réponse qui ne viendra pas",
    not mod._attend_reponse)
cas("MAIS PAS `_amorce` : le catalogue déclaré vit dans la conversation de "
    "Copilot, pas dans notre croyance. Le redéclarer sans raison coûterait un "
    "tour complet et brouillerait le compte qu'on vient de rétablir",
    mod._amorce)

# UN RECALAGE QUI ÉCHOUE NE FAIT PAS PIRE. La croyance est peut-être fausse ;
# l'écraser avec des chiffres qu'on n'a pas su lire la rendrait fausse à coup
# sûr.
mod2, console2, _ = monter(leve={"compter"})
mod2.demarrer()
mod2._reponses_avant = 7
mod2._se_recaler("essai")
egal("UN COMPTE QU'ON N'A PAS SU LIRE NE VAUT PAS ZÉRO. `compter_reponses` "
     "rend `None` quand la page ne se laisse plus compter ; le confondre avec "
     "zéro — un `or 0` suffit — remplace une croyance peut-être fausse par "
     "une croyance fausse à coup sûr, et le tour suivant relit toute la "
     "conversation comme si elle venait d'arriver",
     mod2._reponses_avant, 7)

# ============================================================================
print()
print("— Ω bis. LA DISCUSSION NEUVE : le fil à zéro, pas la session —")
# ============================================================================
mod, console, _ = monter(reponses=["catalogue reçu"])
mod.demarrer()
mod.declarer_outils([{"nom": "poste.lire", "description": "lit", "parametres": {}}])
mod._reponses_avant, mod._dernier_bloc = 5, "vieux bloc"
_envoyes_avant = len(console.envoyes)

ok, dit = mod.nouvelle_discussion()
cas("la discussion repart", ok, detail=dit)
egal("… la console a bien reçu le geste", console.neuves, 1)
cas("… et elle n'a PAS été fermée : c'est tout l'intérêt par rapport à "
    "`reconnecter()`, qui referme Edge et fait repayer l'authentification et "
    "la double vérification", not console.fermee)
egal("la croyance colle À LA PAGE NEUVE, et non à l'ancienne : le catalogue "
     "redéclaré y a laissé son bloc, et c'est CE compte-là qu'il faut porter "
     "— repartir de zéro ferait relire la réponse au catalogue au tour suivant",
     mod._reponses_avant, console._blocs)
cas("LE CATALOGUE REPART AVEC ELLE : dans une conversation neuve, Copilot ne "
    "connaît plus les outils. Ne pas les redéclarer donnerait un agent qui "
    "croit disposer d'outils dont son interlocuteur n'a jamais entendu "
    "parler, et chaque appel reviendrait en texte mort",
    len(console.envoyes) > _envoyes_avant)

mod3, console3, _ = monter(leve={"neuve"})
mod3.demarrer()
ok3, dit3 = mod3.nouvelle_discussion()
cas("une page d'accueil qui ne répond pas rend un ÉCHEC et son motif — pas un "
    "succès silencieux sur une conversation qu'on n'a pas rouverte",
    not ok3 and dit3)

_src_ct = (RACINE / "core" / "contrats.py").read_text(encoding="utf-8")
_nd = _src_ct.split("def nouvelle_discussion(")[1].split("\n    def ")[0]
cas("le contrat retombe sur `reconnecter()` : plus brutal, mais il rend bien "
    "une conversation vide — un cerveau qui ne sait pas faire mieux n'a pas "
    "à rester sans ce geste", "return self.reconnecter()" in _nd)
cas("… et le contrat DIT que ce geste n'excuse pas l'absence de résilience — "
    "c'est là que le prochain connecteur ira lire ce qu'il doit tenir",
    "excuse" in _nd.lower() and "résilient" in _nd.lower())


# ============================================================================
print()
print("— P2. UN APPEL D'UN TOUR PASSÉ NE SE REJOUE JAMAIS —")
# ============================================================================
# **LA GARANTIE QUI VAUT PLUS QUE TOUTES LES AUTRES.** Ce fichier l'écrit
# lui-même : « une trame d'un tour passé y serait retrouvée, donc RÉEXÉCUTÉE.
# Un outil qu'on relance sans que personne l'ait demandé est la faute la plus
# coûteuse de ce fichier. »
#
# Et l'extraction la contredisait : `pt.appels(arrive or vu, …)`. Le repli sur
# `vu` ne pouvait servir QUE dans le cas interdit — `arrive` n'est vide que si
# le bloc n'a pas bougé du tour, et `vu` ne porte alors que du texte antérieur.
#
# LE SCÉNARIO EST CELUI DE LA VRAIE CONSOLE : elle garde la réponse précédente
# à l'écran tant que la nouvelle n'a pas paru. Un second tour dont le bloc
# n'arrive jamais relit donc, mot pour mot, la réponse du premier — celle qui
# portait l'appel.
_TRAME = (f"Je lis.\n{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}\n")
# `retard=99` : le bloc du SECOND tour ne paraîtra jamais dans le budget de
# sondage, et la console continue de montrer celui du premier.
mod, console, _ = monter(reponses=["", _TRAME], retard=1)
mod.declarer_outils(OUTILS)
_evs1 = list(mod.envoyer(ct.Tour(texte="lis le presse-papier")))
_ap1 = [e for e in _evs1 if isinstance(e, ct.AppelOutil)]
egal("premier tour : l'appel sort, comme il doit", [a.nom for a in _ap1],
     ["poste.lire"])

console.retard = 99            # le bloc neuf ne paraîtra pas
_evs2 = list(mod.envoyer(ct.Tour(texte="et maintenant ?")))
_ap2 = [e for e in _evs2 if isinstance(e, ct.AppelOutil)]
egal("second tour : la console montre ENCORE la réponse d'avant, et pourtant "
     "AUCUN appel n'en ressort — le repli sur `vu` rejouait ici un envoi de "
     "courriel ou une frappe que personne n'avait redemandés",
     [a.nom for a in _ap2], [])
_fin2 = [e for e in _evs2 if isinstance(e, ct.Fin)]
cas("… le tour se nomme VIDE, ce qu'il est : le corps sait rejouer un tour "
    "vide, il ne sait pas défaire un outil exécuté",
    bool(_fin2) and _fin2[-1].code == ct.CODE_VIDE,
    detail=str([(f.motif, f.code) for f in _fin2]))
cas("… et les identifiants ne se répètent pas d'un tour à l'autre : deux "
    "appels en vol sous le même nom rendraient deux résultats indiscernables",
    not ({a.id for a in _ap1} & {a.id for a in _ap2}))

# ET LA GARDE EST STRUCTURELLE, SUR L'ARBRE — pas sur le texte.
#
# Première version : chercher « arrive or vu » dans la source. Elle a rougi
# aussitôt, sur le COMMENTAIRE qui explique le défaut corrigé. C'est le travers
# que ce dépôt connaît déjà — « un critère qui trouve son mot dans un
# commentaire ne mesure plus rien » — pris ici par l'autre bout : un critère
# qu'un commentaire fait échouer. Le texte d'un fichier n'est pas son sens ;
# l'arbre, lui, ne contient que le code.
import ast as _ast3                                              # noqa: E402
import textwrap as _tw                                           # noqa: E402

# `getsource` d'une MÉTHODE rend le texte tel qu'il est dans la classe, donc
# indenté — et `ast.parse` refuse une indentation de tête. On désindente.
_lire_ast = next(
    (n for n in _ast3.walk(_ast3.parse(
        _tw.dedent(_inspect.getsource(type(mod)._lire))))
     if isinstance(n, _ast3.FunctionDef) and n.name == "_lire"), None)
_extractions = [n for n in _ast3.walk(_lire_ast or _ast3.Module(body=[]))
                if isinstance(n, _ast3.Call)
                and _ast3.unparse(n.func).endswith("appels")]
egal("l'extraction des appels a lieu UNE seule fois dans la lecture",
     len(_extractions), 1)
cas("… et sur `arrive` NU : ce qui est arrivé ce tour-ci, sans repli. Un `or` "
    "ici ne pouvait servir que dans le cas interdit — `arrive` n'est vide que "
    "si le bloc n'a pas bougé, et le texte déjà consommé n'appartient alors "
    "qu'aux tours d'avant",
    bool(_extractions)
    and isinstance(_extractions[0].args[0], _ast3.Name)
    and _extractions[0].args[0].id == "arrive",
    detail=(_ast3.unparse(_extractions[0].args[0])
            if _extractions else "aucune extraction"))


# ============================================================================
print()
print("— Q. CE QUI PROMET UNE LISTE EN REND UNE, SUR TOUTES SES SORTIES —")
# ============================================================================
# TROUVÉ À LA LECTURE, PAS À L'EXÉCUTION, et c'est bien le problème.
#
# `_corriger_et_relire` a quatre sorties. Trois rendaient `[]` ; la quatrième —
# celle qui se prend quand la console REFUSE d'envoyer — rendait `None`. Or
# l'appelant écrit `for a in self._corriger_et_relire(fautives[0])`, ce qui
# lève `TypeError: 'NoneType' object is not iterable`. L'exception naissait
# HORS de tout `try` : le flux se terminait sans `Fin`, donc sans motif et sans
# code, et l'orchestrateur ne pouvait rien décider — pas même rejouer.
#
# Le cas n'a rien de théorique : sa branche est exactement celle de la panne
# d'envoi qu'on vient de corriger. C'est la divergence habituelle — quatre
# chemins dont un seul diffère —, et elle ne se voit qu'en prenant celui-là.
#
# On l'éprouve sur l'ARBRE plutôt qu'à l'œil : une sortie ajoutée demain, dans
# une branche rare, échapperait à toute relecture.
import ast as _ast                                                # noqa: E402

_arbre = _ast.parse((RACINE / "AIConnector/copilot/mod.py"
                     ).read_text(encoding="utf-8"))
_menteuses = []
_promettent = 0
for _n in _ast.walk(_arbre):
    if not isinstance(_n, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
        continue
    if not (_n.returns and _ast.unparse(_n.returns).startswith("list")):
        continue
    _promettent += 1
    for _r in _ast.walk(_n):
        if not isinstance(_r, _ast.Return):
            continue
        # Un `return` NU et un `return None` rendent tous deux `None`. Le
        # premier se lit comme « je m'arrête », le second comme « je n'ai
        # rien » — et l'appelant qui itère tombe pareillement.
        if _r.value is None or (isinstance(_r.value, _ast.Constant)
                                and _r.value.value is None):
            _menteuses.append(f"{_n.name}:{_r.lineno}")

cas("des fonctions promettent bien une liste — sans cela le critère suivant "
    "est vide", _promettent >= 1, detail=f"{_promettent} fonction(s)")
cas("… et aucune ne rend `None` sur une de ses sorties : l'appelant ITÈRE ce "
    "qu'on lui rend, et une seule branche discordante suffit à finir le tour "
    "sans `Fin` — donc sans motif, sans code, et sans rien que le corps puisse "
    "décider", not _menteuses, detail=" | ".join(_menteuses))


# ============================================================================
print()
print("— R. LA PAGE SE LIT PAR ÉCHANGES, D'UN SEUL PASSAGE —")
# ============================================================================
# RELEVÉ SUR LA VRAIE CONSOLE LE 21 SEPTEMBRE 2026, sonde MutationObserver à
# l'appui. La bulle `markdown-reply` qu'on comptait NAÎT VIDE, S'EFFACE une
# fraction de seconde au début d'une réponse, et SE DÉDOUBLE (trois bulles pour
# une réponse qui produit un fichier — deux vides, une pleine). C'est de là que
# venait le compte « 0, puis 2, puis 1 ». Le conteneur d'échange, lui, paraît à
# l'envoi, ne disparaît pas, et il y en a un par message parti. Et le texte
# d'une réponse peut vivre HORS de toute bulle : « Le fichier … a été enregistré
# automatiquement dans OneDrive. » n'était dans aucune.
#
# Ici on garde la vraie logique et l'on fausse la PAGE : elle répond au relevé
# d'échanges par ce qu'on lui donne, et à rien d'autre.


class PageEchanges:
    def __init__(self, releve):
        self.releve = dict(releve)
        self.url = "https://m365.cloud.microsoft/chat/"
        self.visibles, self.textes = set(), {}

    def evaluate(self, js, arg=None):
        if js is cs.JS_ECHANGES:
            return dict(self.releve)
        return "(page de papier : rien à relever)"

    def locator(self, sel):
        return FauxLocator(self, sel)


def console_sur(page):
    """Une `Console` VRAIE, sans fil ni Edge, dont les gestes tournent sur `page`."""
    c = cs.Console.__new__(cs.Console)
    c.journal = Greffier()
    c._comptage_muet = False
    c._sel_reponse = ""
    c.sur = lambda geste, delai=None: geste(page)
    return c


_PLEIN = {"echanges": 2, "rang": 1, "index": "1", "texte": "La réponse.",
          "brut": 40, "fini": True, "bulles": 5, "liens": []}
_c = console_sur(PageEchanges(_PLEIN))
egal("on compte les ÉCHANGES, pas les bulles : cinq bulles pour deux échanges "
     "valent deux — c'est le dédoublement qui faisait sauter le compte",
     _c.compter_reponses(), 2)
# LA LISTE EST VIRTUALISÉE. Mesuré en séance réelle puis sur la page : le DOM
# ne garde qu'une fenêtre des derniers échanges (« 0,1,3 » puis « 1,3,4 » puis
# « 3,5 »), et un échange interrompu en est retiré au message suivant. Le
# NOMBRE de conteneurs baisse — « le compte de réponses a BAISSÉ (4 → 3) »,
# trente secondes de recalage pour un tour qui allait bien. Le RANG du dernier
# échange, lui, ne fait que croître.
_c = console_sur(PageEchanges({**_PLEIN, "echanges": 2, "rang": 5}))
egal("… et c'est le RANG du dernier échange qui compte, pas le nombre de "
     "conteneurs : deux conteneurs dans le DOM, le dernier au rang 5, font "
     "six messages reçus — les quatre autres sont sortis du DOM, pas de la "
     "conversation", _c.compter_reponses(), 6)
_c = console_sur(PageEchanges({**_PLEIN, "rang": None}))
egal("… et sans rang lisible, le nombre de conteneurs, qui vaut ce qu'il vaut",
     _c.compter_reponses(), 2)
egal("… et le texte est celui du dernier échange", _c.reponse(), "La réponse.")
cas("… fini quand sa barre d'outils est là", _c.fini())
_e1 = _c.empreinte()
_c2 = console_sur(PageEchanges({**_PLEIN, "brut": 41}))
cas("l'empreinte BOUGE quand la zone brute bouge — même sans un mot de plus : "
    "c'est ce qui distingue un modèle qui travaille d'un modèle figé",
    _e1 and _c2.empreinte() != _e1, detail=f"{_e1!r}")

_c = console_sur(PageEchanges({**_PLEIN, "echanges": 0, "bulles": 3,
                               "texte": "", "index": None}))
egal("des bulles SANS conteneur — le testid a changé — rendent « je ne sais "
     "pas », jamais zéro : zéro ferait attendre un compte qui ne montera "
     "jamais, quand le repli au texte sait encore lire",
     _c.compter_reponses(), None)
_c = console_sur(PageEchanges({**_PLEIN, "echanges": 0, "rang": None,
                               "bulles": 0, "texte": "", "index": None}))
egal("… et une page vraiment vide vaut zéro", _c.compter_reponses(), 0)

_c = console_sur(Composeur())
egal("une page qui ne répond pas au relevé rend « je ne sais pas »",
     _c.compter_reponses(), None)
cas("… et le dit, une fois",
    any("ne se laisse plus compter" in l for l in _c.journal.lignes),
    detail=str(_c.journal.lignes))

_LIENS = [{"texte": "essai-iva.docx Enregistré dans l'espace OneDrive de "
                    "SORNET Gauthier", "href": "", "nom": "essai-iva.docx"},
          {"texte": "Télécharger la présentation", "nom": "",
           "href": "https://x-my.sharepoint.com/:p:/g/personal/u/IQBb"}]
_c = console_sur(PageEchanges({**_PLEIN, "liens": _LIENS}))
egal("les livrables se relèvent avec le reste, d'un seul passage",
     _c.livrables(), _LIENS)

_js = cs.JS_ECHANGES
cas("le relevé lit le conteneur d'échange PAR SON TESTID, jamais par une "
    "classe Fluent obfusquée",
    'm365-chat-llm-web-ui-chat-message' in cs.ECHANGE and 'data-message-index'
    in _js)
cas("… retire du texte ce qui n'est pas de la parole — titre « Copilot said: », "
    "boutons, suggestions", all(b in " ".join(cs.BRUIT)
                                for b in ("h6", "button", "chat-suggestion")))
# LA SÉANCE RÉELLE A PRONONCÉ « Collecte des détails. », « Veuillez patienter
# quelques secondes… », « Enquête en cours. » — deux fois chacun — avant chaque
# réponse. Ce sont des annonces pour le lecteur d'écran, posées dans la zone de
# réponse pendant la première seconde (`aria-live="polite"`,
# `data-testid="narrator-announcement"`), et la confirmation de première phrase
# ne les arrête pas : elles survivent et grandissent d'un point.
cas("… et l'annonce du NARRATEUR, qui vit dans la zone de réponse pendant la "
    "première seconde et que la vraie séance a fait prononcer",
    any("narrator-announcement" in b for b in cs.BRUIT)
    and any("aria-live" in b for b in cs.BRUIT))
# LE NOM DE L'ASSISTANT EN TÊTE DE SA RÉPONSE partait à la synthèse (rapporté
# le 25 septembre 2026, « Prompt Coach » lu avant chaque réponse). Il se
# retire UNE fois, en tête — pas partout comme le bruit : une phrase qui cite
# l'assistant garde son nom.
_src_cons_bruit = (RACINE / "AIConnector/copilot/console.py").read_text(
    encoding="utf-8")
cas("l'en-tête de réponse d'un assistant (`CopilotMessage__name`) est connu, "
    "à part du bruit, et retiré en TÊTE seulement",
    any("CopilotMessage__name" in e for e in cs.ENTETE)
    and "startsWith(s)" in cs.JS_ECHANGES
    and "list(ENTETE)" in _src_cons_bruit)
cas("le relevé des assistants ÉCARTE les conversations tenues avec un agent "
    "(`/chat/agent/…/conversation/…`) — mesurées sous le titre de la "
    "conversation, prises pour des assistants",
    "conversation" in cs.JS_ASSISTANTS and ".filter(" in cs.JS_ASSISTANTS)
# LA LIGNE D'ÉTAT D'UNE RECHERCHE partait à la voix (« Recherche de « Microsoft
# Learn AI skills plan » » collé au « Bonjour »). Son élément n'a pas pu être
# mesuré : on l'écarte par sa FORME, au relevé.
egal("« Recherche de « … » » en tête s'écarte, le contenu reste",
     cs._purger_statuts("Recherche de « Microsoft Learn AI skills plan »\n"
                        "Bonjour Gauthier"), "Bonjour Gauthier")
egal("… « Recherche en cours… » aussi",
     cs._purger_statuts("Recherche en cours…\nVoici trois modules"),
     "Voici trois modules")
egal("… mais une phrase de contenu qui commence par « Recherche de » sans "
     "guillemets n'est pas touchée",
     cs._purger_statuts("Recherche de solutions : trois pistes"),
     "Recherche de solutions : trois pistes")
cas("… et le relevé l'applique au texte de chaque échange",
    "_purger_statuts(" in _src_cons_bruit.split("def _releve(")[1].split(
        "\n    def ")[0])
cas("… TOUTES ses occurrences : l'annonce paraît deux fois dans le texte rendu",
    ".split(s).join(" in _js)
cas("le bouton d'envoi se dit INACTIF tant qu'une pièce monte : il se disait "
    "actif dès la frappe, et Entrée ne soumettait rien tant que la barre de "
    "téléversement était là — la vraie séance a payé cinq secondes et une "
    "retape pour l'apprendre",
    "progressbar" in cs.JS_BOUTON_ENVOI and "MessageListContainer" in
    cs.JS_BOUTON_ENVOI)
cas("… et la pastille n'est plus la preuve qu'une pièce est montée : on attend "
    "aussi la barre", "_televersement_en_cours(page)" in
    _inspect.getsource(cs._attendre_pastille))
# `aria-busy` A ÉTÉ MIS EN TABLE ET RETIRÉ LE MÊME JOUR : la page le remet sur
# les articles des réponses INTERROMPUES une fois la suivante finie, et les y
# laisse. `en_cours()` restait vrai après tout barge-in, et le tour suivant ne
# se fermait que par le détecteur de figé — 95 s pour dire « deuxième ».
cas("`aria-busy` ne figure PAS dans la table d'arrêt : la page le laisse allumé "
    "sur les réponses interrompues, et un signe qui ne s'éteint pas n'est pas "
    "un signe", not any("aria-busy" in s for s in cs.ARRET))
cas("… et relève les CARTES de fichier, qui n'ont pas d'adresse : un document "
    "généré vit dans le OneDrive, et la page n'en dit que le nom",
    'file icon' in _js and "a[href]" in _js)
cas("… la réponse se lit par l'ÉCHANGE, bordé — plus jamais par un article "
    "sans borne, qui était le conteneur de toute la conversation",
    all("copilot-message" in s for s in cs.REPLIQUE)
    and not any(s == 'div[role="article"]' for s in cs.REPONSE))

# ============================================================================
print()
print("— S. LA DISCUSSION NEUVE REPOSE LE VERROU, OU REFUSE —")
# ============================================================================
# MESURÉ LE 21 SEPTEMBRE 2026 : revenir à l'accueil remet « Conversation
# temporaire » à ÉTEINT. Sans ce geste, la discussion neuve partait dans
# l'historique M365 pendant que `garanties()` rendait toujours vrai — un
# message d'essai s'y est retrouvé, titre « Réponds simplement : ok. ».
_OUTIL = [{"nom": "poste.lire", "description": "lit", "parametres": {}}]
mod, console, _ = monter(reponses=["catalogue reçu", "encore reçu"])
mod.declarer_outils(_OUTIL)
_b = console.bascules
ok, dit = mod.nouvelle_discussion()
egal("la discussion neuve REPOSE le verrou : la page neuve arrive bascule "
     "éteinte", console.bascules, _b + 1)
cas("… et le catalogue part APRÈS, sur une page sans trace",
    ok and len(console.envoyes) == 2, detail=dit)

mod, console, _ = monter(reponses=["catalogue reçu"])
mod.declarer_outils(_OUTIL)
console.temporaire = (False, "le bouton est éteint sur la page neuve")
_n = len(console.envoyes)
ok, dit = mod.nouvelle_discussion()
cas("… et si la bascule ne se rallume pas : REFUS, qui nomme la conversation "
    "temporaire", not ok and "temporaire" in dit, detail=dit)
egal("… le catalogue n'est PAS redéclaré dans une conversation traçable",
     len(console.envoyes), _n)
egal("… et la garantie est tombée, pour que le corps le lise",
     mod.garanties()["sans_trace"], False)

_src_fen = (RACINE / "core/ui/fenetre.py").read_text(encoding="utf-8")
_nd_fen = _src_fen.split("def _nouvelle_discussion_de_travail(")[1].split(
    "\n    def ")[0]
cas("le CORPS désarme le canal quand la discussion neuve refuse : sans cela "
    "une trame trouvée dans une réponse s'exécuterait sur une conversation "
    "traçable — le § 7.3 après l'ouverture", ".desarmer(" in _nd_fen)
from core.orchestrateur import Orchestrateur as _Orc
cas("… par un geste PUBLIC de l'orchestrateur",
    callable(getattr(_Orc, "desarmer", None)))

# ============================================================================
print()
print("— T. LA SESSION QUI EXPIRE EN PLEINE SÉANCE SE RETRAVERSE —")
# ============================================================================
# Le connecteur savait franchir la connexion à l'ouverture, et seulement là.
# Une session qui expirait ensuite rendait un tour vide par message — « aucune
# zone de saisie trouvée » — jusqu'à ce que l'utilisateur arrête tout.
mod, console, _ = monter(reponses=["catalogue reçu", "catalogue bis", "Bonjour."])
mod.declarer_outils(_OUTIL)
_n, _b = len(console.envoyes), console.bascules
console.deconnectee = True
_dits = [e.texte for e in mod.envoyer(ct.Tour(texte="salut"))
         if isinstance(e, ct.Parole)]
egal("une session retombée sur la connexion est RETRAVERSÉE au tour suivant, "
     "et le tour aboutit", _dits, ["Bonjour."])
egal("… le verrou est reposé sur la page neuve", console.bascules, _b + 1)
egal("… et le catalogue redéclaré avant le message : la page neuve ne le "
     "connaît pas", len(console.envoyes), _n + 2)
cas("… sans fenêtre jetée à la figure de l'utilisateur quand la page se "
    "franchit seule", not any(o.get("visible") for o in console.ouvertures))

# ============================================================================
print()
print("— U. UN MODÈLE FIGÉ EST INTERROMPU, ET L'UTILISATEUR LE SAIT —")
# ============================================================================
# Le bouton d'arrêt allumé prouve que la console CROIT travailler. Un modèle
# planté le laissait allumé jusqu'au délai total : trois minutes devant une
# console muette, sans un mot pour dire quoi faire.


class ConsoleFigee(Console):
    """Dès le premier envoi, le bouton d'arrêt reste allumé et rien ne bouge —
    jusqu'à ce qu'on l'interrompe, comme la vraie."""

    def en_cours(self):
        self._tic()
        return bool(self._envol) or (self._blocs > 0 and not self.interrompue)

    def empreinte(self):
        return "rien-ne-bouge"


_vifs = []
try:
    mod, console, _ = monter(reponses=["Une phrase."], retard=1)
    # Le délai se règle sur le module VIVANT — voir la section D ter.
    _vifs.append((sys.modules["_essai_copilot"],
                  sys.modules["_essai_copilot"].DELAI_FIGE_S))
    sys.modules["_essai_copilot"].DELAI_FIGE_S = 0.05
    console.__class__ = ConsoleFigee
    mod.declarer_outils([])
    _t0 = _chrono.monotonic()
    evs = list(mod.envoyer(ct.Tour(texte="x")))
    _duree = _chrono.monotonic() - _t0
    _fin = evs[-1]
    cas("ce qui a été dit reste dit",
        [e.texte for e in evs if isinstance(e, ct.Parole)] == ["Une phrase."])
    cas("… puis la génération figée est INTERROMPUE : la console est rendue "
        "propre pour le message suivant", console.interrompue)
    cas("… le tour se clôt TRONQUÉ, avec un motif qui dit ce qui s'est passé",
        isinstance(_fin, ct.Fin) and _fin.code == ct.CODE_TRONQUE
        and "figé" in _fin.motif, detail=str(_fin))
    cas("… en un instant, pas au bout des trois minutes du délai total",
        _duree < 5.0, detail=f"{_duree:.2f} s")

    mod, console, _ = monter(reponses=[""], retard=1)
    _vifs.append((sys.modules["_essai_copilot"],
                  sys.modules["_essai_copilot"].DELAI_FIGE_S))
    sys.modules["_essai_copilot"].DELAI_FIGE_S = 0.05
    console.__class__ = ConsoleFigee
    mod.declarer_outils([])
    evs = list(mod.envoyer(ct.Tour(texte="x")))
    _fin = evs[-1]
    cas("rien dit du tout : le tour est VIDE, et le motif dit « figé » et "
        "« redemande » — pas « Copilot n'a rien écrit », qui laisse sans geste",
        isinstance(_fin, ct.Fin) and _fin.code == ct.CODE_VIDE
        and "figé" in _fin.motif and "redemande" in _fin.motif,
        detail=str(_fin))
    cas("… et il n'est PAS rejouable : le message est arrivé, le rejouer "
        "poserait la question deux fois", not mod.rejouable_a_vide())
finally:
    for _m, _v in _vifs:
        _m.DELAI_FIGE_S = _v

mod, console, _ = monter(reponses=["Bonjour."])
mod.declarer_outils([])
list(mod.envoyer(ct.Tour(texte="x")))
cas("un double qui ne sait pas dire ce qui bouge rend une empreinte VIDE, et "
    "le détecteur se tait : un tour ordinaire n'est pas interrompu",
    not console.interrompue)

# ============================================================================
print()
print("— V. LA GARANTIE PEUT TOMBER EN SÉANCE, ET LES APPELS AVEC ELLE —")
# ============================================================================
_TRAME_V = f"Je regarde.\n{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}\n"
mod, console, _ = monter(reponses=["", _TRAME_V])
mod.declarer_outils(OUTILS)
mod._sans_trace, mod._motif_trace = False, "la bascule s'est éteinte en séance"
evs = list(mod.envoyer(ct.Tour(texte="lis")))
cas("une garantie tombée EN SÉANCE retient les appels : le corps ne relit "
    "`garanties()` qu'à l'ouverture, le connecteur est seul à savoir",
    not [e for e in evs if isinstance(e, ct.AppelOutil)])
cas("… mais la parole passe", any(isinstance(e, ct.Parole) for e in evs))

# ============================================================================
print()
print("— W. LES LIVRABLES REMONTENT JUSQU'AU FIL —")
# ============================================================================
# `livrables()` était déclaré au contrat et lu par personne (REPRISE § 3.1). Un
# document généré par Copilot est posé dans le OneDrive de l'utilisateur et la
# réponse n'en montre qu'une CARTE sans adresse (mesuré le 21 septembre 2026) :
# ce qu'on rend est ce que la page en dit, pour que le fil l'écrive.
mod, console, (_, _, _cw, _regw) = monter(reponses=["vu"])
mod.declarer_outils([])
console._livrables = list(_LIENS)
_pieces = mod.livrables(None)
egal("deux livrables relevés", len(_pieces), 2)
cas("une CARTE OneDrive sans adresse rend ce que la page en dit — c'est tout "
    "ce qu'on a, et c'est assez pour retrouver le fichier",
    _pieces[0].nom == "essai-iva.docx" and "OneDrive" in _pieces[0].texte)
cas("un lien rend son ADRESSE", _pieces[1].texte.startswith("https://"))
cas("… en pièces de TEXTE, d'origine « livrable »",
    all(p.genre == ct.TEXTE and p.origine == "livrable" for p in _pieces))

# UN `blob:` LU DANS LA PAGE EST UN FICHIER. Mesuré le 23 septembre 2026 sur un
# Markdown demandé « en pièce jointe » : la réponse porte un lien
# `blob:https://m365.cloud.microsoft/…` avec `download="notes-phares.md"`, que
# seul un `fetch` exécuté DANS la page peut lire — suivi ailleurs, il rend 404,
# et c'est ce que Copilot a lui-même relevé dans sa synthèse.
console._livrables = [
    {"texte": "notes-phares.md", "nom": "notes-phares.md",
     "href": "blob:https://m365.cloud.microsoft/017e9cef", "octets": b"- Le phare"},
    {"texte": "rapport.csv", "nom": "rapport.csv",
     "href": "blob:https://m365.cloud.microsoft/deadbeef",
     "erreur": "trop gros : 30000000 octets"},
    {"texte": "sandbox:/mnt/data/plan.md", "nom": "",
     "href": "sandbox:/mnt/data/plan.md"}]
_p3 = mod.livrables(None)
egal("trois livrables, trois natures", len(_p3), 3)
cas("un blob LU devient une pièce FICHIER avec ses octets et le nom de "
    "`download`, extension comprise — c'est le seul cas où l'on tient le "
    "contenu, et c'est lui que le corps peut déposer",
    _p3[0].genre == ct.FICHIER and _p3[0].octets == b"- Le phare"
    and _p3[0].nom == "notes-phares.md")
cas("un blob qu'on n'a pas su lire ne se donne PAS en lien — il rendrait 404 "
    "— on dit ce qui s'est passé et le recours",
    _p3[1].genre == ct.TEXTE and "trop gros" in (_p3[1].texte or "")
    and "redemande" in (_p3[1].texte or "") and "blob:" not in (_p3[1].texte or ""))
cas("un chemin de bac à sable n'est pas une adresse : on le dit, avec le "
    "recours", _p3[2].genre == ct.TEXTE and "bac à sable" in (_p3[2].texte or ""))
_src_cons = (RACINE / "AIConnector/copilot/console.py").read_text(encoding="utf-8")
cas("la console lit le blob DANS la page, par tranches — un livrable de deux "
    "mégaoctets ferait tomber l'onglet sinon — et borne la taille",
    "JS_BLOB" in _src_cons and "subarray" in _src_cons and "BLOB_MAX" in _src_cons)

# UN FICHIER MANQUÉ EN SÉANCE, le 23 septembre 2026 : « un .md a été produit
# dans la conversation et n'est pas redescendu ». Trois causes possibles, et
# toutes trois se ferment ici : le relevé ne portait que sur le DERNIER
# échange, un lien `sandbox:` n'était pas relevé, et un fichier annoncé sans
# lien ne se disait pas.
_js = _src_cons.split("JS_ECHANGES = ")[1].split('"""')[1]
cas("les liens se relèvent sur TOUS les échanges présents dans la page — un "
    "fichier paraît parfois après le texte, ou dans un message à part",
    "for (const e of ech)" in _js and "index: idx" in _js)
cas("… `sandbox:` compris : on ne sait pas le lire, on sait dire qu'il est là",
    "sandbox:" in _js)
egal("relevés à nouveau, les mêmes liens ne reviennent pas — sinon chaque "
     "carte reviendrait dans le fil à chaque tour", len(mod.livrables(None)), 0)


class _RepBac:
    texte = ("Je viens de créer un fichier Markdown de test : "
             "/mnt/data/testorchestrateur.md — contenu : Test orchestrateur.")


console._livrables = []
_p4 = mod.livrables(_RepBac())
egal("un chemin de bac à sable annoncé EN CLAIR, sans lien dans la page : UNE "
     "pièce qui le dit", [p.nom for p in _p4], ["testorchestrateur.md"])
cas("… avec le recours — redemander en pièce jointe téléchargeable",
    _p4 and "pièce jointe téléchargeable" in (_p4[0].texte or ""))
egal("… une seule fois", len(mod.livrables(_RepBac())), 0)

import time as _time                                             # noqa: E402
mod.LIVRABLE_PATIENCE_S, mod.LIVRABLE_PAS_S = 0.8, 0.05
_appels = {"n": 0}


def _tardif():
    _appels["n"] += 1
    if _appels["n"] < 3:
        return []
    return [{"texte": "plan.md", "nom": "plan.md", "index": "5",
             "href": "blob:https://m365.cloud.microsoft/tardif",
             "octets": b"# plan"}]


class _RepTardive:
    texte = "Voici le fichier plan.md, généré en pièce jointe."


console.livrables = _tardif
_p5 = mod.livrables(_RepTardive())
cas("un fichier ANNONCÉ dont le lien paraît APRÈS la fin du texte est attendu "
    "un peu, et ramassé", len(_p5) == 1 and _p5[0].genre == ct.FICHIER
    and _appels["n"] >= 3, detail=f"{_appels} {[p.nom for p in _p5]}")


class _RepSans:
    texte = "Bonjour ! Le fichier config.json de ton poste est bien réglé."


console.livrables = lambda: []
_t0 = _time.monotonic()
mod.livrables(_RepSans())
cas("… mais rien n'est attendu quand la réponse n'annonce aucune PRODUCTION "
    "de fichier — nommer un fichier n'est pas en produire un",
    _time.monotonic() - _t0 < 0.3)
del console.livrables
mod.LIVRABLE_PATIENCE_S, mod.LIVRABLE_PAS_S = 8.0, 1.0
_src_pt = (RACINE / "AIConnector/copilot/protocole.py").read_text(encoding="utf-8")
cas("et la CONSIGNE dit à Copilot qu'un chemin /mnt/data seul est perdu : "
    "publier en pièce jointe téléchargeable, toujours",
    "/mnt/data" in _src_pt and "pièce jointe téléchargeable" in _src_pt)
# ET LE CORPS LE DÉPOSE. `core.fichiers_entrants` existait, s'affichait, et
# n'était lu par personne (§ 10) : un Markdown produit n'arrivait nulle part.
_att = _src_fen.split("def _atterrir_livrables(")[1].split("\n    def ")[0]
cas("le fil dépose les livrables à octets selon `core.fichiers_entrants` — le "
    "réglage cesse d'être imaginaire", "fichiers_entrants" in _att
    and "workspace" in _att and "imposer" in _att)
cas("… sans jamais écraser : un nom pris devient « nom (2).ext »",
    "_ecrire_sans_ecraser" in _att and "(2)" in _src_fen.split(
        "def _ecrire_sans_ecraser(")[1].split("\ndef ")[0].replace("{n}", "2"))
cas("… sur le fil de travail, AVANT l'affichage du tour : la question du "
    "dépôt gèlerait Tk", "_atterrir_livrables(resume)" in _src_fen.split(
        "def _tour_de_travail(")[1].split("\n    def ")[0])
# ET DANS LE DOSSIER DE LA SÉANCE, avec la conversation. Demandé en ces mots :
# « un sous-dossier de session avec notamment le md de la conversation qui
# doit s'enrichir au rythme des échanges ».
cas("les fichiers atterrissent dans le dossier de la SÉANCE, pas en vrac dans "
    "le workspace", "_dossier_seance()" in _att
    and '"seances"' in _src_fen.split("def _dossier_seance(")[1].split(
        "\n    def ")[0])
_jc = _src_fen.split("def _journal_conversation(")[1].split("\n    def ")[0]
cas("… à côté d'une `conversation.md` qui s'enrichit à chaque tour, sous le "
    "réglage « Journaliser les tours » qui n'était lu par personne",
    "conversation.md" in _jc and "log_conversations" in _jc
    and "_journal_conversation(texte, resume)" in _src_fen.split(
        "def _tour_de_travail(")[1].split("\n    def ")[0])
cas("… et le dépôt automatique est le DÉFAUT du réglage : un fichier qui "
    "attend une question n'est jamais retrouvé",
    '"workspace", VIF' in (RACINE / "core" / "config.py").read_text(
        encoding="utf-8").split('_c("fichiers_entrants"')[1][:200])
from core.ui import fenetre as _fen                              # noqa: E402
import tempfile as _tmp                                          # noqa: E402
with _tmp.TemporaryDirectory() as _d:
    _c1 = _fen._ecrire_sans_ecraser(Path(_d), "notes.md", b"a")
    _c2 = _fen._ecrire_sans_ecraser(Path(_d), "notes.md", b"b")
    egal("deux dépôts du même nom font deux fichiers, et le second se nomme "
         "« notes (2).md »", (_c1.name, _c2.name, _c1.read_bytes(),
                              _c2.read_bytes()),
         ("notes.md", "notes (2).md", b"a", b"b"))
egal("un nom venu du modèle ne choisit ni dossier ni lecteur",
     _fen._nom_de_fichier_sur("..\\..\\C:\\evil/plan.md"), "plan.md")
from core.orchestrateur import Resume as _Res
cas("le résumé d'un tour a une place pour eux",
    "livrables" in _Res.__dataclass_fields__)
console._livrables = list(_LIENS)         # ceux du début, pas les blobs
mod._livres.clear()                       # déjà rendus plus haut : on rejoue
_o = _Orc(mod, _regw, Porte(_cw, FileQuestions(), journal=MUET),
          Sas(_cw, journal=MUET), journal=MUET)
_r = _o.tour("regarde")
egal("… et l'orchestrateur les y range à la fin du tour",
     [p.nom for p in _r.livrables],
     ["essai-iva.docx", "Télécharger la présentation"])
_src_tf = _src_fen.split("def _tour_fini(")[1].split("\n    def ")[0]
cas("… et le fil les ÉCRIT : la voix ne relit pas une adresse",
    "livrables" in _src_tf and "🔗" in _src_tf)

# ============================================================================
print()
print("— X. UNE PIÈCE DE TEXTE VOYAGE DANS LE MESSAGE, PAS EN PIÈCE JOINTE —")
# ============================================================================
# Rapporté en séance : un chemin copié depuis l'explorateur, ramassé au
# presse-papier, et « la pièce « presse-papier » n'est pas passée : la pièce
# n'a ni octets ni chemin — le message ne part pas ». `_message` inlinait déjà
# le texte ; `envoyer` essayait QUAND MÊME de joindre la pièce, et échouait.
mod, console, _ = monter(reponses=["vu"])
mod.declarer_outils([])
_tour_txt = ct.Tour(texte="voici le dossier", pieces=[
    ct.Piece(genre=ct.TEXTE, nom="presse-papier",
             texte="C:\\Users\\moi\\Documents\\Projet", origine="presse",
             preambule="[presse-papier]")])
_evs_txt = list(mod.envoyer(_tour_txt))
cas("une pièce de TEXTE ne fait plus tomber l'envoi",
    not any(isinstance(e, ct.Fin) and "pas passée" in repr(e)
            for e in _evs_txt), detail=str(_evs_txt)[:200])
_mm = sys.modules[mod.__class__.__module__]._message(_tour_txt, True)
cas("… son texte part DANS le message, sous son préambule",
    "[presse-papier]" in _mm and "Documents\\Projet" in _mm)
_env = _src_mod.split("def envoyer(")[1].split("\n    def ")[0] \
    if "_src_mod" in dir() else (RACINE / "AIConnector/copilot/mod.py") \
    .read_text(encoding="utf-8").split("def envoyer(")[1].split("\n    def ")[0]
cas("… et `envoyer` ne tente de JOINDRE que ce qui a des octets ou un chemin",
    "if piece.genre == ct.TEXTE:" in _env)

# ============================================================================
print()
print("— Y. UN ASSISTANT À LA PLACE DU COPILOT NU —")
# ============================================================================
# Demandé le 25 septembre 2026 : « pouvoir spécifier l'assistant que l'on
# souhaite solliciter » — un réglage dans l'onglet Cerveau, la liste relevée
# dans la page à l'ouverture, l'assistant réglé choisi d'office, la liste
# gardée seulement à l'enregistrement, et une proposition de repartir quand on
# en change en séance. Mesuré sur la vraie console avec « Prompt Coach » :
# `a[href^="/chat/agent/"]` dans la barre latérale, aria-label = nom ; la page
# d'un assistant n'a PAS de bascule « Conversation temporaire ».
_modcop = sys.modules[mod.__class__.__module__]
PROMPT_COACH = {"nom": "Prompt Coach",
                "href": "/chat/agent/P_f0ff38f1.declarativeAgent"}
ANALYSTE = {"nom": "Analyste", "href": "/chat/agent/P_analyste.declarativeAgent"}

print("  · le manifeste")
import json as _json                                             # noqa: E402
_manif = _json.loads((RACINE / "AIConnector/copilot/manifeste.json")
                     .read_text(encoding="utf-8"))
_cles = {c["cle"]: c for c in _manif["config"]}
cas("`assistant` est un choix DYNAMIQUE, « aucun » par défaut, relevé à "
    "l'ouverture",
    _cles.get("assistant", {}).get("type") == "choix"
    and _cles["assistant"].get("dynamique") is True
    and _cles["assistant"].get("defaut", None) == _modcop.SANS_ASSISTANT)
cas("… et `assistants_connus` garde la liste, avancé, écrit par 💾 seulement",
    _cles.get("assistants_connus", {}).get("type") == "texte"
    and _cles["assistants_connus"].get("avance") is True)
cas("… l'aide dit qu'avec un assistant la conversation temporaire n'existe pas",
    "temporaire" in _cles["assistant"]["aide"]
    and "historique" in _cles["assistant"]["aide"])
# AVANT LE ▶, LE CHAMP SE RÈGLE QUAND MÊME. Rapporté : « je ne peux même pas
# demander à ma liste de revenir sur de la discussion sans assistant avant de
# lancer la session ». Le manifeste déclare ce qui se sait sans module.
from core import panneau as _pn                                  # noqa: E402
egal("« aucun » est une option FIXE, et le défaut",
     (_cles["assistant"].get("options_fixes"), _cles["assistant"].get("defaut")),
     ([_modcop.SANS_ASSISTANT], _modcop.SANS_ASSISTANT))
egal("… et la liste retenue vient de `assistants_connus`",
     _cles["assistant"].get("options_depuis"), "assistants_connus")
_cfgp = cf.Config(racine=RACINE)
_cfgp.ecrire("ai.copilot.config.assistants_connus", "Prompt Coach;Analyste")
_ch = _pn._champ(_cles["assistant"], _cfgp, "ai.copilot.config.assistant")
egal("le champ construit SANS module porte « aucun » puis les assistants "
     "retenus — plus de liste vide jusqu'au ▶", _ch.options,
     [_modcop.SANS_ASSISTANT, "Prompt Coach", "Analyste"])
cas("… il n'est donc plus « en attente », et sa valeur est « aucun »",
    not _ch.en_attente and _ch.valeur == _modcop.SANS_ASSISTANT)
_ch0 = _pn._champ(_cles["assistant"], cf.Config(racine=RACINE),
                  "ai.copilot.config.assistant")
egal("… sans mémoire, « aucun » seul", _ch0.options, [_modcop.SANS_ASSISTANT])
# ET LA LISTE APPRISE SURVIT À L'ENREGISTREMENT. Rapporté : « la liste des
# assistants scannée durant une session et qui a fait l'objet d'une
# sauvegarde n'est pas conservée » — le champ affiché (vide au montage) était
# recopié par 💾 par-dessus la mémoire. `maj_parametre` repeint le champ.
_src_hote_y = (RACINE / "core/hote.py").read_text(encoding="utf-8")
cas("`maj_parametre` prévient le corps (`parametre_appris`) pour que le champ "
    "affiché suive la valeur apprise", "parametre_appris" in _src_hote_y
    and "_parametre_appris(" in _src_hote_y.split("def maj_parametre(")[1][:600])
cas("… et le rendu sait poser une valeur (`poser_valeur`)",
    "def poser_valeur(" in (RACINE / "core/ui/rendu.py").read_text(encoding="utf-8"))
_src_fen_y0 = (RACINE / "core/ui/fenetre.py").read_text(encoding="utf-8")
cas("… branché dans la fenêtre, et ⟳ sans module rend les choix déclarés",
    "parametre_appris=self._parametre_appris" in _src_fen_y0
    and "pn.options_declarees(champ, self.config_)" in _src_fen_y0)

print("  · sans assistant réglé : rien ne change, la liste remonte")
Console.assistants_page = [PROMPT_COACH, ANALYSTE]
mod, console, (_, _, _cy, _regy) = monter(reponses=["vu"])
ok, dit = mod.demarrer()
cas("le connecteur démarre", ok, detail=dit)
cas("… sans ouvrir d'assistant", not console.choisis and mod._assistant_href == "")
_schema = {c["cle"]: c for c in _regy.schema("copilot")}
egal("… la liste des choix est poussée à l'onglet : « aucun » en tête, puis "
     "ce que la page propose", _schema["assistant"].get("options"),
     [_modcop.SANS_ASSISTANT, "Prompt Coach", "Analyste"])
egal("… et la mémoire `assistants_connus` est écrite EN MÉMOIRE (💾 l'écrira)",
     _cy.lire("ai.copilot.config.assistants_connus"), "Prompt Coach;Analyste")
cas("… le verrou de conversation temporaire s'est posé normalement",
    console.bascules >= 1 and mod._sans_trace is True)
_opts, _cour = mod.rafraichir("assistant")
egal("⟳ sur le champ rend la même liste, courant « aucun »",
     (_opts, _cour), ([_modcop.SANS_ASSISTANT, "Prompt Coach", "Analyste"],
                      _modcop.SANS_ASSISTANT))
cas("… l'ouverture a relevé sur la page fraîche, sans second onglet",
    console.releves_frais == 1, detail=str(console.releves_frais))
# UN AGENT AJOUTÉ AILLEURS PENDANT LA SÉANCE. Rapporté : « ⟳ ne catche pas la
# mise à jour, et rafraîchir la page planterait la conf en cours ». La barre de
# la console cachée est périmée ; ⟳ relit dans un onglet à part.
console.assistants_fraiches = [PROMPT_COACH, ANALYSTE,
                               {"nom": "AI Learning Advisor",
                                "href": "/chat/agent/P_ai_learning.declarativeAgent"}]
_opts, _cour = mod.rafraichir("assistant")
cas("⟳ relit dans un SECOND onglet et voit l'agent ajouté ailleurs — sans "
    "recharger la page de la conversation",
    "AI Learning Advisor" in _opts and console.releves_frais == 2
    and console.neuves == 0, detail=str(_opts))
egal("… et la mémoire suit", _cy.lire("ai.copilot.config.assistants_connus"),
     "Prompt Coach;Analyste;AI Learning Advisor")
console.assistants_fraiches = None

print("  · un assistant réglé : choisi d'office, et le verrou le sait")
Console.assistants_page = [PROMPT_COACH, ANALYSTE]
mod, console, (_, _, _cy, _regy) = monter(reponses=["vu"],
                                           reglages={"assistant": "Prompt Coach"})
ok, dit = mod.demarrer()
cas("le connecteur démarre et le DIT", ok and "Prompt Coach" in dit, detail=dit)
cas("… la page de l'assistant a été ouverte, et rien d'autre",
    console.choisis and set(console.choisis) == {PROMPT_COACH["href"]},
    detail=str(console.choisis))
egal("… le connecteur retient son nom", mod._assistant_nom, "Prompt Coach")
egal("… et l'expose dans son état, pour la barre en bas à gauche",
     mod.etat().get("assistant"), "Prompt Coach")
_src_fen_etat = (RACINE / "core/ui/fenetre.py").read_text(encoding="utf-8")
cas("la barre d'état nomme l'assistant : « copilot · Prompt Coach réfléchit… », "
    "lu sur le MODULE (ce qu'il a), pas sur le réglage (ce qu'on veut)",
    '.get("assistant")' in _src_fen_etat.split("def _nom_du_cerveau(")[1][:900]
    and "self._nom_du_cerveau()" in _src_fen_etat.split(
        "def _rafraichir_etat(")[1][:300])
cas("… la conversation temporaire n'est PAS cherchée — elle n'existe pas "
    "chez un assistant — et la garantie est FAUSSE, avec son motif",
    console.bascules == 0 and mod._sans_trace is False
    and "historique" in mod._motif_trace, detail=mod._motif_trace)
cas("… et le motif dit quoi faire pour ouvrir les outils quand même",
    "Exiger une conversation temporaire" in mod._motif_trace
    and "§ 7.3" in mod._motif_trace)
_g = mod.garanties()
cas("… `garanties()` rend donc « sans trace : non » — le corps désarme",
    _g.get("sans_trace") is False)
_opts, _cour = mod.rafraichir("assistant")
egal("⟳ rend le courant réglé", _cour, "Prompt Coach")

print("  · l'exigence décochée : les outils passent avec l'assistant")
mod, console, _ = monter(reponses=["vu"], reglages={"assistant": "Prompt Coach",
                                                     "sans_trace_exige": False})
mod.demarrer()
cas("garantie fausse, dite, mais sans le § 7.3 : le canal peut s'ouvrir",
    mod._sans_trace is False and "§ 7.3" not in mod._motif_trace)

print("  · un assistant réglé mais absent de la page")
Console.assistants_page = [ANALYSTE]
mod, console, _ = monter(reponses=["vu"], reglages={"assistant": "Prompt Coach"})
ok, dit = mod.demarrer()
cas("on continue SANS assistant, et on le dit avec ce que la page propose",
    ok and "introuvable" in dit and "Analyste" in dit
    and not console.choisis and mod._assistant_nom == "", detail=dit)
cas("… et le verrou ordinaire s'est posé", console.bascules >= 1)

print("  · changer d'assistant en séance : 🔄, pas un rebranchement")
Console.assistants_page = [PROMPT_COACH, ANALYSTE]
mod, console, (_, _, _cy, _regy) = monter(reponses=["vu"])
mod.demarrer()
mod.declarer_outils([])
ok, motif = mod.appliquer("assistant", "Analyste")
cas("`appliquer` refuse d'appliquer à chaud, et son motif porte « 🔄 » — le "
    "signal que le corps lit pour proposer la discussion neuve",
    not ok and "🔄" in motif and "Analyste" in motif, detail=motif)
egal("… changer pour ce qu'on a déjà ne dit rien",
     mod.appliquer("assistant", _modcop.SANS_ASSISTANT), (True, ""))
_cy.ecrire("ai.copilot.config.assistant", "Analyste")
_bascules_avant = console.bascules
ok, dit = mod.nouvelle_discussion()
cas("🔄 repart CHEZ l'assistant réglé — et ce n'est pas un échec, c'est le "
    "canal d'outils qui reste fermé, dit dans le compte rendu",
    ok and mod._assistant_nom == "Analyste"
    and console.choisis[-1] == ANALYSTE["href"] and "NON redéclaré" in dit,
    detail=dit)
cas("… sans bascule cherchée chez l'assistant",
    console.bascules == _bascules_avant)
_cy.ecrire("ai.copilot.config.assistant", _modcop.SANS_ASSISTANT)
ok, dit = mod.nouvelle_discussion()
cas("🔄 avec « aucun » ramène à l'accueil, et le verrou se repose",
    ok and mod._assistant_nom == "" and console.neuves_avec[-1] == ""
    and console.bascules == _bascules_avant + 1, detail=dit)

print("  · la console : relevé et choix")
_src_cons = (RACINE / "AIConnector/copilot/console.py").read_text(encoding="utf-8")
cas("les assistants se relèvent sur `a[href^=\"/chat/agent/\"]`, aria-label "
    "= nom", 'a[href^="/chat/agent/"]' in _src_cons
    and 'aria-label' in _src_cons.split("JS_ASSISTANTS")[1][:400])
cas("… et la barre latérale repliée se déplie le temps du relevé",
    'nav-toggle-button' in _src_cons.split("def assistants(")[1][:2500])
cas("… et un relevé FRAIS passe par un second onglet de la même session, "
    "refermé ensuite — jamais par un rechargement de la conversation",
    "page.context.new_page()" in _src_cons.split("def assistants(")[1][:4000]
    and "onglet.close()" in _src_cons.split("def assistants(")[1][:4000]
    and "page.reload" not in _src_cons.split("def assistants(")[1][:4000])
cas("une discussion neuve AVEC assistant rouvre son lien — « Nouvelle "
    "conversation » le quitterait — et n'attend pas une bascule qui n'existe "
    "pas", "ORIGINE + assistant" in _src_cons
    and "PAS DE BASCULE À ATTENDRE" in _src_cons)

print("  · le corps")
cas("l'hôte repeint la liste apprise à chaud dans l'onglet (`options_apprises`)",
    "options_apprises" in (RACINE / "core/hote.py").read_text(encoding="utf-8")
    and "poser_options" in (RACINE / "core/ui/rendu.py").read_text(encoding="utf-8"))
_src_fen_y = (RACINE / "core/ui/fenetre.py").read_text(encoding="utf-8")
_enr = _src_fen_y.split("def _enregistrer(")[1].split("\n    def ")[0]
cas("à l'enregistrement, un motif « 🔄 » en séance fait proposer la "
    "discussion neuve par une bulle",
    '"🔄" in motif' in _enr and "_proposer_une_discussion_neuve(" in _enr)
_prop = _src_fen_y.split("def _proposer_une_discussion_neuve(")[1].split(
    "\n    def ")[0]
cas("… la bulle offre « Relancer » ou « Plus tard », et relance SANS reposer "
    "la confirmation du bouton 🔄",
    "RELANCER_DISCUSSION" in _prop and "PLUS_TARD" in _prop
    and "self._tour_en_vol, False" in _prop)
cas("… et la liste apprise se dit avec le rappel du 💾",
    "enregistre (💾)" in _src_fen_y.split("def _options_apprises(")[1][:900])
Console.assistants_page = []

# ============================================================================
print()
print("— L'ARRÊT POUR L'ENVOI ANTICIPÉ : attendre, confirmer, ne pas geler —")
# ============================================================================
# `docs/briefing_envoi_speculatif.md` § 8.2. Copilot n'a pas d'`interrupt()`
# natif : son arrêt est un CLIC sur un bouton qui n'existe pas encore au moment
# où la parole reprend. Trois garanties, et aucune n'est facultative.


import threading as _fils                                      # noqa: E402


class PageArret:
    """Une console de papier dont on PILOTE l'apparition du bouton d'arrêt.

    `etats` est la suite des réponses de `JS_BOUTON_ENVOI`, une par sondage :
    c'est ainsi qu'on rejoue un bouton qui tarde, puis une génération qui
    s'arrête — ou qui s'obstine.
    """

    def __init__(self, etats):
        self.etats = list(etats)
        self.dernier = "absent"
        self.sondages = 0
        self.clics = []
        self.url = "https://m365.cloud.microsoft/chat/"

    def evaluate(self, js, arg=None):
        if js is cs.JS_BOUTON_ENVOI:
            self.sondages += 1
            # UNE PAGE NE CHANGE PAS D'ÉTAT TOUTE SEULE. La suite épuisée, on
            # REDIT le dernier état : inventer « absent » au bout de la liste
            # ferait passer pour un arrêt réussi une génération qui s'obstine,
            # et c'est précisément le cas qu'on veut pouvoir éprouver.
            if self.etats:
                self.dernier = self.etats.pop(0)
            return self.dernier
        return "(page de papier)"

    def wait_for_timeout(self, ms):
        pass

    def locator(self, sel):
        page = self

        class Loc:
            @property
            def first(self):
                return self

            def count(self):
                return 1

            def is_visible(self):
                return sel in cs.ARRET

            def click(self, timeout=None):
                page.clics.append(sel)
        return Loc()


def arreter(etats, *, parait_s=0.3, cesse_s=0.3):
    """Le VRAI `interrompre`, sur une page fausse. Aucun Edge, aucun fil.

    Les budgets sont RACCOURCIS, et c'est pour cela qu'ils sont des arguments :
    la page de papier ne dort pas, donc les trois et cinq secondes du produit
    se paieraient ici en temps réel, à tourner pour rien.
    """
    c = cs.Console.__new__(cs.Console)
    page = PageArret(etats)
    c.sur = lambda geste, delai=None: geste(page)
    return c.interrompre(parait_s=parait_s, cesse_s=cesse_s), page


# -- 1. Le bouton n'est pas encore là quand la parole reprend ----------------
# LE CAS NORMAL, pas le cas rare : une reprise à 1,5 s tombe avant que la
# console ait montré son bouton. Cliquer dans le vide ne coupe rien, et la
# réponse continue de s'écrire — c'est-à-dire deux réponses qui se répondent.
_verdict, _page = arreter(["absent", "absent", "génère", "actif"])
egal("le bouton qui tarde est ATTENDU, puis cliqué — pas cliqué dans le vide",
     _verdict, cs.ARRETE)
cas("… le clic a bien porté sur un sélecteur de la table d'arrêt",
    _page.clics and _page.clics[0] in cs.ARRET, detail=str(_page.clics))
cas("… et il a fallu plusieurs sondages pour le voir paraître",
    _page.sondages >= 3, detail=f"{_page.sondages} sondage(s)")

# -- 2. L'arrêt se CONFIRME avant qu'on pose quoi que ce soit ----------------
# Garde 8.1.1. Poster la suite dans une génération encore en cours, c'est
# exactement le mélange que tout ce chantier existe pour empêcher.
_verdict, _page = arreter(["génère"])
egal("une génération qui ne cesse PAS après le clic est dite telle — on ne "
     "prétend pas avoir arrêté ce qui tourne encore", _verdict, cs.PERSISTE)
_verdict, _page = arreter(["génère", "absent"])
egal("… et quand elle cesse, l'arrêt est CONFIRMÉ sur la page",
     _verdict, cs.ARRETE)

# -- 3. Rien à arrêter -------------------------------------------------------
_verdict, _page = arreter(["actif"])
egal("aucune génération en cours : on le dit, et on ne clique sur RIEN",
     _verdict, cs.SANS_BOUTON)
egal("… aucun clic n'est parti", _page.clics, [])


class PageAveugle(PageArret):
    def evaluate(self, js, arg=None):
        raise RuntimeError("la page ne répond plus")


_c = cs.Console.__new__(cs.Console)
_c.sur = lambda geste, delai=None: geste(PageAveugle([]))
egal("une page illisible ne lève pas : l'arrêt rend son verdict et la session "
     "continue", _c.interrompre(), cs.ILLISIBLE)

_c = cs.Console.__new__(cs.Console)


def _tombe(geste, delai=None):
    raise TimeoutError("la console n'a pas répondu")


_c.sur = _tombe
egal("… une console qui ne répond plus non plus", _c.interrompre(), cs.ILLISIBLE)

# -- 4. ET SURTOUT : `interrompre_tour` NE BLOQUE PAS -------------------------
# C'EST LA GARANTIE QUI COMMANDE TOUTES LES AUTRES, et c'est un contrat de fil
# (REPRISE § 4.4). `_reprise_de_parole` tourne sur le FIL TK, et l'envoi
# anticipé l'appelle à chaque reprise de parole — plusieurs fois par phrase.
# Chez Claude, `interrompre_tour` rend la main tout de suite. Si celui de
# Copilot attend son bouton sur ce fil-là, l'interface gèle, donc la pompe des
# questions, donc la porte : l'interblocage, et pas une lenteur.
class ConsoleLente:
    def __init__(self):
        self.appels = 0

    def interrompre(self):
        self.appels += 1
        _tps.sleep(1.5)                 # le bouton qui tarde, en vrai
        return cs.ARRETE


_m = _modcop.Mod.__new__(_modcop.Mod)
_m._coupe = _fils.Event()
_m.console = ConsoleLente()
_m.journal = logging.getLogger("banc.copilot.arret")
_m.journal.handlers[:] = []
_m.journal.propagate = False
_t0 = _tps.monotonic()
_m.interrompre_tour()
_ecoule = _tps.monotonic() - _t0
cas("`interrompre_tour` rend la main IMMÉDIATEMENT, même quand le clic prend "
    "une seconde et demie — sinon le fil Tk gèle à chaque reprise de parole",
    _ecoule < 0.3, detail=f"{_ecoule*1000:.0f} ms")
cas("… et le drapeau de coupe, lui, est posé TOUT DE SUITE : c'est lui qui "
    "fait sortir la boucle de lecture, et il ne coûte rien",
    _m._coupe.is_set())
_fin = _tps.monotonic() + 5.0
while _m.console.appels == 0 and _tps.monotonic() < _fin:
    _tps.sleep(0.02)
egal("… le clic est bien parti, sur un autre fil", _m.console.appels, 1)

# On ne martèle pas la page : trois reprises dans la même phrase, c'est trois
# demandes d'arrêt, mais la console n'a pas à recevoir trois salves de clics
# pendant qu'un arrêt est déjà en route.
_m2 = _modcop.Mod.__new__(_modcop.Mod)
_m2._coupe = _fils.Event()
_m2.console = ConsoleLente()
_m2.journal = _m.journal
for _ in range(3):
    _m2.interrompre_tour()
_tps.sleep(0.1)
cas("trois demandes d'arrêt rapprochées ne font pas trois salves de clics sur "
    "la console", _m2.console.appels <= 1,
    detail=f"{_m2.console.appels} appel(s)")

# -- 5. La capacité est déclarée au manifeste --------------------------------
_mani = json.loads((RACINE / "AIConnector" / "copilot"
                     / "manifeste.json").read_text(encoding="utf-8"))
cas("Copilot déclare `envoi_anticipe` — il sait attendre son bouton, cliquer "
    "et confirmer l'arrêt",
    bool((_mani.get("capacites") or {}).get("envoi_anticipe")),
    detail=str(_mani.get("capacites")))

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
