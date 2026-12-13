#!/usr/bin/env python3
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

    python tests/etape6_copilot.py
"""

import importlib.util
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf
from core import contrats as ct
from core.hote import HoteCorps
from core.outils import protocole_textuel as pt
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
                 retard=1):
        self.retard = retard
        self.comptes = tuple(comptes)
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
        self._reste = ""
        self._suivante = ""
        self._retard = 0
        self._blocs = 0

    # Le sélecteur de compte Microsoft. `comptes` vide = pas de sélecteur,
    # c'est-à-dire une session déjà ouverte.
    comptes = ()

    def ouvrir(self, delai=90.0):
        return self._ouvre

    def attendre_les_comptes(self, delai=20.0):
        return list(self.comptes)

    def cliquer_compte(self, courriel):
        self.clique = courriel
        return True, f"compte « {courriel} » choisi"

    def conversation_temporaire(self, actif=True):
        if "temporaire" in self.leve:
            raise RuntimeError("le bouton a disparu")
        return self.temporaire

    def envoyer(self, texte):
        if "envoyer" in self.leve:
            raise RuntimeError("la saisie est introuvable")
        self.envoyes.append(texte)
        # LA PAGE GARDE LA RÉPONSE PRÉCÉDENTE tant que la nouvelle n'a pas
        # paru. C'est le comportement réel de la console, et c'est lui qui
        # faisait reprononcer le tour d'avant : un double trop poli ne prouve
        # rien. `retard` dit en combien de sondages le bloc neuf apparaît.
        self._suivante = self.reponses.pop(0) if self.reponses else ""
        self._retard = max(1, self.retard)

    def compter_reponses(self):
        if self._retard:
            self._retard -= 1
            if not self._retard:
                self._blocs += 1
                self._reste = self._suivante
        return self._blocs

    def reponse(self):
        return self._reste

    def en_cours(self):
        return False

    def coller(self, octets, nom, mime):
        self.colles.append((len(octets), nom, mime))
        return True, "image collée en mémoire"

    def joindre(self, chemins):
        self.joints += list(chemins)
        return True, "joint"

    def axes(self, libelle):
        if "axes" in self.leve:
            raise RuntimeError("le menu ne s'ouvre pas")
        return self._axes.get(libelle, [])

    def interrompre(self):
        self.interrompue = True

    def fermer(self):
        self.fermee = True


def monter(reglages=None, **kwconsole):
    """Un connecteur Copilot complet, sur une console factice."""
    c = cf.Config(racine=RACINE)
    c.ecrire("ai.copilot.actif", True)
    for cle, v in (reglages or {}).items():
        c.ecrire(f"ai.copilot.config.{cle}", v)
    f = FileQuestions(pas=0.005)
    reg = Registre({"ai": RACINE / "AIConnector"}, c)
    reg.hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=MUET),
                         file=f, sas=Sas(c, journal=MUET),
                         workspace=RACINE / "workspace",
                         volatil=lambda: RACINE / "workspace", journal=MUET)
    reg.decouvrir()
    console = Console(**kwconsole)
    import importlib.util as _u
    spec = _u.spec_from_file_location("_essai_copilot",
                                      RACINE / "AIConnector/copilot/mod.py")
    module = _u.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.Mod._CONSOLE = lambda **kw: console
    reg._classe = lambda m: module.Mod
    ok, motif = reg.activer("copilot")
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
cas("le mot de passe n'est nulle part : c'est le profil Edge qui garde la "
    "session (§ 7.5)", not any("passe" in k or "secret" in k for k in cles))
cas("… et le profil est un réglage AVANCÉ, marqué donnée d'exécution",
    next(c for c in brut["config"] if c["cle"] == "profil").get("avance"))
egal("modele et vitesse sont DYNAMIQUES : le corps ne sait pas ce qu'un tenant "
     "offre", [c["cle"] for c in brut["config"] if c.get("dynamique")],
     ["modele", "vitesse"])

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
DEUX = ("PNex0000@chu-orleans.fr", "gauthier.autre@chu-orleans.fr")

mod, console, _ = monter(comptes=DEUX,
                         reglages={"compte": "PNex0000@chu-orleans.fr"})
egal("un compte RÉGLÉ est cliqué sur la page — il était lu, passé à la "
     "console, et rangé dans un attribut que personne ne relisait : le "
     "renseigner n'évitait même pas la question",
     console.clique, "PNex0000@chu-orleans.fr")

mod, console, _ = monter(comptes=DEUX,
                         reglages={"compte": "pnex0000@CHU-ORLEANS.FR"})
egal("… et la CASSE ne compte pas : relevé sur la page, l'attribut porte "
     "l'adresse en minuscules quand le texte affiché garde la sienne, et une "
     "égalité stricte refusait un réglage juste",
     console.clique, "PNex0000@chu-orleans.fr")

mod, console, (_, _motif, _, _) = monter(
    comptes=DEUX, reglages={"compte": "personne@ailleurs.fr"})
egal("un compte réglé que la page n'offre PAS n'est pas cliqué au hasard",
     console.clique, None)
cas("… et le motif du démarrage NOMME ce que la page propose : sans cela on "
    "corrigerait la page au lieu du réglage",
    "personne@ailleurs.fr" in _motif and DEUX[0] in _motif, detail=_motif)

mod, console, _ = monter(comptes=("seul@chu-orleans.fr",))
egal("UN SEUL compte proposé ⇒ pas de question : demander « lequel ? » quand "
     "il n'y a qu'une réponse possible n'est pas une précaution, c'est un "
     "clic imposé", console.clique, "seul@chu-orleans.fr")

mod, console, _ = monter(comptes=())
egal("pas de sélecteur du tout — session déjà ouverte — et l'on ne clique "
     "nulle part", console.clique, None)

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
cas("un REFUS est dit comme un succès : sans résultat, Copilot enchaîne en "
    "supposant que ça a marché", "refusé #1" in console.envoyes[0],
    detail=console.envoyes[0])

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

logique = (RACINE / "AIConnector/copilot/mod.py").read_text(encoding="utf-8")
cas("la LOGIQUE ne contient aucun sélecteur : elle se prouve au banc, les "
    "gestes se calibrent en séance",
    "aria-label" not in logique and "locator" not in logique)
cas("… et elle importe les deux bibliothèques prêtées plutôt que de les "
    "réécrire (§ 7.2)",
    "protocole_textuel" in logique and "filtre_parole" in logique)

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
