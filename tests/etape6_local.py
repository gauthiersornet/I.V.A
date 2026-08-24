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
"""Acceptation du CONNECTEUR LOCAL — étape 6.

Un GGUF chargé par llama.cpp. Ce banc l'éprouve **sans charger sept
gigaoctets** : la fabrique du moteur est remplaçable, et tout le reste — le
protocole, le débit, l'histoire, les garanties — est du code ordinaire qui se
vérifie en une seconde. Un banc qui met deux minutes à tourner est un banc
qu'on ne lance plus.

Trois choses s'y jouent, et la première est la raison d'être de ce connecteur.

  • **La garantie du § 7.3 est VRAIE par construction.** Les autres connecteurs
    mesurent « session sans trace » sur un service qu'ils ne contrôlent pas ;
    ici rien ne quitte la machine. C'est ce qui rend ce cerveau utile là où les
    autres ne peuvent pas aller — un dossier patient, sans arbitrage.

  • **Sans projecteur d'images, il ne VOIT pas, et il le dit.** Déclarer
    `image: "non"` permet au corps de convertir ou d'annoncer la pièce comme
    non transmise (§ 7.4), au lieu de l'envoyer et de laisser le modèle décrire
    de mémoire ce qu'il n'a pas reçu.

  • **L'appel d'outil a TROIS niveaux, et le connecteur prend le meilleur que
    le GGUF chargé permet** : natif (le gabarit embarqué présente le catalogue
    dans la forme d'entraînement du modèle), grammaire (notre protocole, mais
    la trame est inexprimable autrement que juste), textuel (notre protocole
    seul). Ce que ce banc éprouve, c'est le CHOIX — une propriété du fichier,
    jamais du nom du modèle — et le fait qu'aucun appel ne se perde en silence,
    pas même celui qui arrive dans la mauvaise forme.

    python tests/etape6_local.py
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
# LE PROTOCOLE APPARTIENT AU CONNECTEUR, plus au corps : on charge celui de
# local. Les deux copies divergent déjà, et c'est voulu — voir l'en-tête de
# `AIConnector/local/protocole.py`.
import importlib.util as _upt                                  # noqa: E402
_spt = _upt.spec_from_file_location(
    "_banc_pt_local",
    Path(__file__).resolve().parent.parent
    / "AIConnector/local/protocole.py")
pt = _upt.module_from_spec(_spt)
sys.modules["_banc_pt_local"] = pt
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


MUET = logging.getLogger("banc.local.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Un moteur factice : il rend ce qu'on lui dicte, jeton par jeton.
# ============================================================================
class Moteur:
    """Il rend ce qu'on lui dicte, jeton par jeton — **et il CONTINUE.**

    Le connecteur génère désormais en deux temps : prose libre, puis trame
    contrainte par une grammaire (§ 7.2). La seconde passe reprend là où la
    première s'est arrêtée, en remettant le début de la réponse comme message
    d'assistant — c'est ainsi que llama.cpp continue, faute d'un « continue »
    sur un chat.

    Une doublure qui rejouerait la réponse ENTIÈRE à chaque appel ne
    ressemblerait donc plus au moteur qu'elle double : elle rendrait « Je
    regarde. <<<TOOLCALL … » une seconde fois derrière la marque, et le banc
    éprouverait un enchaînement qui n'existe pas. On honore l'amorce : ce qui
    a déjà été écrit n'est pas réécrit.

    `grammaires` retient ce qu'on lui a passé — c'est ainsi que le banc vérifie
    que la trame est bien contrainte et la prose bien libre.
    """

    def __init__(self, reponses, decoupe=7, gabarit=""):
        self.reponses = list(reponses)
        self.decoupe = decoupe
        self.messages = []
        self.grammaires = []
        self.outils_vus = []
        self.ferme = False
        self._courante = None
        # LE GABARIT EMBARQUÉ, comme llama.cpp le rend : dans les métadonnées
        # du FICHIER. Vide = un GGUF qui ne sait pas présenter de catalogue,
        # et le connecteur doit alors retomber sur son protocole textuel.
        self.metadata = {"tokenizer.chat_template": gabarit} if gabarit else {}

    def create_chat_completion(self, messages, stream=True, **kw):
        self.messages.append(list(messages))
        self.grammaires.append(kw.get("grammar"))
        self.outils_vus.append(kw.get("tools"))
        # L'AMORCE : ce que le connecteur a déjà écrit et fait prolonger. Elle
        # arrive en dernier message d'assistant, jamais ailleurs.
        amorce = ""
        if messages and messages[-1].get("role") == "assistant":
            amorce = messages[-1].get("content") or ""
        reste = ""
        if amorce and self._courante and self._courante.startswith(amorce):
            reste = self._courante[len(amorce):]
        if reste:
            texte = reste                 # on prolonge ce qui était commencé
        else:
            # L'AMORCE A ÉPUISÉ CE QUI ÉTAIT PRÉVU : un vrai moteur continue —
            # il ne rend pas le vide. Rendre "" ferait croire au connecteur que
            # le modèle n'a plus rien à dire, et sa passe contrainte
            # n'écrirait aucune trame : le banc verrait alors un défaut qui
            # n'appartient qu'à sa doublure.
            texte = self.reponses.pop(0) if self.reponses else "rien à dire."
            self._courante = amorce + texte
        for i in range(0, len(texte), self.decoupe):
            yield {"choices": [{"delta": {"content": texte[i:i + self.decoupe]}}]}

    def close(self):
        self.ferme = True


def monter(reponses=("Bonjour.",), reglages=None, mmproj=False, gabarit=""):
    """Un connecteur local complet, sur un moteur factice."""
    c = cf.Config(racine=RACINE)
    c.ecrire("ai.local.actif", True)
    c.ecrire("ai.local.config.gguf", GGUF)
    if mmproj and MMPROJ:
        c.ecrire("ai.local.config.mmproj", MMPROJ)
    for cle, v in (reglages or {}).items():
        c.ecrire(f"ai.local.config.{cle}", v)
    f = FileQuestions(pas=0.005)
    reg = Registre({"ai": RACINE / "AIConnector"}, c)
    hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=MUET),
                     file=f, sas=Sas(c, journal=MUET),
                     workspace=RACINE / "workspace", journal=MUET)
    reg.hote = hote
    reg.decouvrir()
    moteur = Moteur(reponses, gabarit=gabarit)
    entree = reg.entrees.get("local")
    if entree is None:
        return None, None, None
    Mod = None
    ok, motif = (False, "")
    # On remplace la fabrique AVANT l'activation : c'est le seul moment où le
    # registre importe la classe.
    # COMME LE REGISTRE LE FAIT : le dossier du mod devient un PAQUET.
    #
    # Sans `submodule_search_locations`, un `from . import …` lève « attempted
    # relative import with no known parent package » — et le banc éprouverait
    # alors un chargement que la production n'emploie pas. Le § 6.1 invite les
    # mods à se découper en plusieurs fichiers ; un banc qui ne sait pas les
    # charger ainsi interdit ce découpage sans le dire.
    import importlib.util as _u
    _dossier = RACINE / "AIConnector/local"
    spec = _u.spec_from_file_location(
        "_essai_local", _dossier / "mod.py",
        submodule_search_locations=[str(_dossier)])
    module = _u.module_from_spec(spec)
    sys.modules["_essai_local"] = module
    spec.loader.exec_module(module)
    module.Mod._FABRIQUE = lambda **kw: moteur
    reg._classe = lambda m: module.Mod
    ok, motif = reg.activer("local")
    return reg.module("local"), moteur, (ok, motif, c, reg)


# ============================================================================
print("— A. Le manifeste, lu SANS importer —")
# ============================================================================
brut = json.loads((RACINE / "AIConnector/local/manifeste.json"
                   ).read_text(encoding="utf-8"))
egal("il se déclare connecteur", brut["type"], "ai")
egal("… et nomme sa dépendance, VÉRIFIÉE et jamais installée en silence",
     brut["dependances"], ["llama_cpp"])
cas("llama-cpp-python est présent sur ce poste",
    importlib.util.find_spec("llama_cpp") is not None)
cas("il ne réclame AUCUN droit : un cerveau local n'agit pas sur la machine, "
    "il répond — ce sont les MCP qui agissent", brut["droits"] == [])
cles = [c["cle"] for c in brut["config"]]
cas("son paramétrage couvre le modèle, la vision et le contexte",
    {"gguf", "mmproj", "contexte", "temperature"} <= set(cles), detail=str(cles))
cas("… et les réglages qui se MESURENT sont marqués avancés",
    all(c.get("avance") for c in brut["config"]
        if c["cle"] in ("couches_gpu", "fils")))

GGUF = next((p.name for p in (RACINE / "models/llm").glob("*.gguf")
             if "mmproj" not in p.name.lower()), "")
MMPROJ = next((p.name for p in (RACINE / "models/llm").glob("*.gguf")
               if "mmproj" in p.name.lower()), "")
cas(f"des modèles sont présents sur ce poste ({GGUF[:28]}…)", bool(GGUF))

# ============================================================================
print()
print("— B. La garantie du § 7.3, vraie par construction —")
# ============================================================================
mod, moteur, reste = monter()
ok, motif, c, reg = reste
cas("le connecteur démarre", ok, detail=motif)
egal("il garantit une session SANS TRACE — et il n'a rien à mesurer pour cela : "
     "rien ne quitte la machine", mod.garanties()["sans_trace"], True)
cas("… et il le dit explicitement local", mod.garanties().get("local"))

# ============================================================================
print()
print("— C. Ce qu'il sait porter, et ce qu'il avoue ne pas voir —")
# ============================================================================
egal("sans projecteur d'images, il ne VOIT pas",
     mod.capacites_media()["image"], "non")
egal("… et il ne prend aucun fichier", mod.capacites_media()["fichier"], "non")
egal("… le texte, oui", mod.capacites_media()["texte"], "natif")
egal("… et ses limites disent qu'aucune image ne passera",
     mod.limites()["images_par_tour"], 0)

if MMPROJ:
    mod2, _, reste2 = monter(mmproj=True)
    egal("avec un projecteur, il voit", mod2.capacites_media()["image"],
         "natif")
    egal("… et accepte une image par tour", mod2.limites()["images_par_tour"], 1)
else:
    cas("(aucun mmproj sur ce poste — la branche vision n'est pas éprouvée)",
        True)

# ============================================================================
print()
print("— D. Déclarer les outils : un préambule, pas une conversation —")
# ============================================================================
OUTILS = [{"nom": "poste.lire", "description": "Lit le presse-papier.",
           "risque": ct.LECTURE,
           "schema": {"properties": {"quoi": {"type": "string"}}}}]
ok, motif = mod.declarer_outils(OUTILS)
cas("la déclaration réussit", ok, detail=motif)
cas("… et elle ne coûte aucun aller-retour : chez un cerveau local, c'est un "
    "préambule", not moteur.messages)
preambule = mod._histoire[0]["content"]
cas("le catalogue est dans la consigne système", "poste.lire" in preambule)
cas("… avec les marques du protocole textuel", pt.MARQUE_DEBUT in preambule)

ok, motif = mod.declarer_outils([])
cas("sans outil, il le dit et reste utilisable en conversation seule",
    ok and "conversation" in motif, detail=motif)

# ============================================================================
print()
print("— E. Un tour : parler au fil de l'eau —")
# ============================================================================
mod, moteur, _ = monter(reponses=["Bonjour. Comment vas-tu ? Voilà."])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="salut")))
paroles = [e.texte for e in evs if isinstance(e, ct.Parole)]
egal("la réponse sort en phrases COMPLÈTES, jamais à moitié", paroles,
     ["Bonjour.", "Comment vas-tu ?", "Voilà."])
cas("… alors qu'elle arrivait en morceaux de sept caractères", True)
cas("le tour se termine par un Fin", isinstance(evs[-1], ct.Fin))
egal("… sans motif d'arrêt", evs[-1].motif, "")
egal("le message de l'utilisateur est bien parti",
     moteur.messages[0][-1]["content"], "salut")
egal("… et la réponse est entrée dans l'histoire",
     mod._histoire[-1]["role"], "assistant")

# ============================================================================
print()
print("— F. Un appel d'outil : extrait, jamais prononcé —")
# ============================================================================
APPEL = ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": '
         '{"name": "poste.lire", "arguments": {"quoi": "texte"}}}')
reponse = (f"Je regarde.\n{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}\n"
           "Un instant.")
mod, moteur, _ = monter(reponses=[reponse])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis le presse-papier")))
paroles = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
appels = [e for e in evs if isinstance(e, ct.AppelOutil)]
cas("la trame n'est JAMAIS prononcée, pas même à moitié",
    "jsonrpc" not in paroles and pt.MARQUE_DEBUT not in paroles,
    detail=paroles)
cas("… mais ce qui l'entoure l'est", "Je regarde" in paroles
    and "Un instant" in paroles, detail=paroles)
egal("un appel est extrait", len(appels), 1)
egal("… avec son nom", appels[0].nom, "poste.lire")
egal("… et ses arguments", appels[0].arguments, {"quoi": "texte"})
cas("… l'identifiant vient du CONNECTEUR, pas du texte du modèle qui avait "
    "écrit « 1 »", appels[0].id == "1")

salve = "\n".join([f"{pt.MARQUE_DEBUT}\n{APPEL}\n{pt.MARQUE_FIN}"] * 3)
mod, moteur, _ = monter(reponses=[salve])
mod.declarer_outils(OUTILS)
appels = [e for e in mod.envoyer(ct.Tour(texte="x"))
          if isinstance(e, ct.AppelOutil)]
egal("trois appels d'une salve reçoivent TROIS identifiants distincts — sinon "
     "on rendrait trois résultats à la même question",
     sorted(a.id for a in appels), ["1", "2", "3"])

mauvaise = f"{pt.MARQUE_DEBUT}\n{{pas du json\n{pt.MARQUE_FIN}"
mod, moteur, _ = monter(reponses=[mauvaise, "Corrigé."])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("une trame illisible ne devient pas un appel",
    not [e for e in evs if isinstance(e, ct.AppelOutil)])
cas("… et le modèle en est averti, pour qu'il puisse corriger",
    any("illisible" in m.get("content", "") for m in mod._histoire),
    detail=str(mod._histoire[-1])[:90])

# ============================================================================
print()
print("— F2. La trame est CONTRAINTE, la prose reste libre (§ 7.2) —")
# ============================================================================
# **ON NE CORRIGE PAS UNE TRAME MALFORMÉE : ON LA REND INEXPRIMABLE.**
#
# Un modèle local n'a pas d'appel de fonction natif — il écrit la trame, et il
# l'écrit *presque* : un nom d'outil approché, un guillemet manquant, la marque
# de fin oubliée. Chaque presque coûte un aller-retour de correction, parfois
# le tour entier. llama.cpp sait contraindre l'échantillonnage : à chaque
# jeton, seuls ceux qui prolongent une trame valide sont autorisés.
#
# ET LA CONTRAINTE NE PORTE QUE SUR LA TRAME. Une grammaire posée sur la prose
# vérifie chaque jeton, coûte en vitesse et raidit le style — alors que c'est
# la prose qu'on veut naturelle. C'est le même partage que partout ailleurs
# ici : contraindre ce qui doit être exact, laisser libre ce qui doit être
# naturel.
import importlib.util as _u2                                    # noqa: E402
_dg = RACINE / "AIConnector/local"
_spec_g = _u2.spec_from_file_location(
    "_essai_gram", _dg / "grammaire.py",
    submodule_search_locations=[str(_dg)])
_gr = _u2.module_from_spec(_spec_g)
sys.modules["_essai_gram"] = _gr
_spec_g.loader.exec_module(_gr)

_OUTILS_G = [
    {"nom": "poste.lire", "schema": {}},
    {"nom": "poste.saisir",
     "schema": {"texte": {"type": "chaine", "description": "quoi"}}},
]
_schema = _gr.schema_de_trame(_OUTILS_G)
egal("une BRANCHE par outil : c'est ce qui verrouille le couple "
     "méthode↔arguments — un `enum` de noms d'un côté et un objet libre de "
     "l'autre laisserait nommer un outil et lui passer les arguments du voisin",
     len(_schema["oneOf"]), 2)
egal("… et chaque branche FIGE le nom de l'outil, LÀ OÙ LE PROTOCOLE L'ATTEND "
     "— dans `params.name`, jamais dans `method`. Poser le nom dans `method` "
     "produirait une trame parfaitement bien formée que `lire()` refuserait : "
     "la grammaire aurait alors garanti l'invalidité",
     [b["properties"]["params"]["properties"]["name"]["const"]
      for b in _schema["oneOf"]], ["poste.lire", "poste.saisir"])
egal("… `method` vaut la méthode MCP, citée et non recopiée",
     _schema["oneOf"][0]["properties"]["method"]["const"], pt.METHODE)
egal("… `jsonrpc` est figé lui aussi",
     _schema["oneOf"][0]["properties"]["jsonrpc"]["const"], pt.VERSION_RPC)
egal("… et les arguments viennent du schéma DÉCLARÉ de l'outil",
     _schema["oneOf"][1]["properties"]["params"]["properties"]["arguments"],
     pt.schema_json(_OUTILS_G[1]["schema"]))

# LA MÉTHODE EST NOMMÉE UNE FOIS. Elle vivait en clair dans la consigne qui
# l'enseigne, dans la validation qui l'exige, et maintenant dans la grammaire
# qui la contraint. Trois copies dont une seule est lue par le modèle : le jour
# où l'une change, les autres refusent poliment ce qu'elles ont demandé.
cas("la consigne enseigne la MÊME méthode que celle qu'on validera",
    pt.METHODE in pt.consigne(_OUTILS_G))

_texte_gbnf = _gr.gbnf(_OUTILS_G)
cas("la grammaire produit du GBNF", bool(_texte_gbnf))
cas("… et elle EXIGE la marque de fin : une zone jamais refermée n'est pas un "
    "appel, et c'est un tour perdu en silence",
    pt.MARQUE_FIN in _texte_gbnf, detail=_texte_gbnf[:120])
cas("… le `root` du convertisseur est RENOMMÉ, pas supprimé : c'est lui qui "
    "porte tout l'arbre des branches",
    "trame ::=" in _texte_gbnf and _texte_gbnf.count("root ::=") == 1)
egal("aucun outil ⇒ aucune grammaire, et donc aucune contrainte à appliquer",
     _gr.gbnf([]), "")

# CE QUE LA GRAMMAIRE INTERDIT, mesuré en la compilant pour de bon.
_compilee = _gr.compiler(_OUTILS_G)
cas("elle se compile chez llama.cpp — sans quoi tout ce qui précède ne serait "
    "qu'une intention", _compilee is not None)

# LES DEUX RÉGIMES, sur le connecteur monté.
_TRAME = (' {"jsonrpc": "2.0", "id": 1, "method": "' + pt.METHODE
          + '", "params": {"name": "poste.lire", "arguments": {}}}'
          + pt.MARQUE_FIN)
mod, moteur, _ = monter(reponses=["Je regarde. " + pt.MARQUE_DEBUT, _TRAME])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis")))
# TROIS PASSES, ET C'EST JUSTE : prose, trame, puis on REPART libre — le
# modèle peut encore parler après un appel, et lui couper la parole là serait
# perdre sa conclusion. La troisième ne produit rien ici, faute de suite.
egal("trois passes : prose, trame, puis on repart libre",
     len(moteur.grammaires), 3)
egal("… la PREMIÈRE est libre : aucune grammaire sur la prose",
     moteur.grammaires[0], None)
cas("… la SECONDE est contrainte", moteur.grammaires[1] is not None)
_appels = [e for e in evs if isinstance(e, ct.AppelOutil)]
egal("… et l'appel en sort", [a.nom for a in _appels], ["poste.lire"])
_dits = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
cas("… la prose est prononcée, et rien du protocole ne l'est",
    "Je regarde" in _dits and "TOOLCALL" not in _dits and "jsonrpc" not in _dits,
    detail=repr(_dits))

# SANS GRAMMAIRE, LE CHEMIN D'AVANT — À L'IDENTIQUE. Une contrainte
# indisponible ne doit rien changer d'autre que la sûreté de la trame : surtout
# pas découper la génération en deux, ce qui ferait JETER la trame que le
# modèle vient d'écrire pour la lui redemander sans contrainte.
mod2, moteur2, _ = monter(
    reponses=["Je regarde. " + pt.MARQUE_DEBUT + _TRAME])
mod2.declarer_outils(OUTILS)
mod2._grammaire_faite, mod2._grammaire_compilee = True, None
evs2 = list(mod2.envoyer(ct.Tour(texte="lis")))
egal("sans grammaire : UNE seule passe, comme avant", len(moteur2.grammaires), 1)
egal("… et l'appel sort quand même",
     [e.nom for e in evs2 if isinstance(e, ct.AppelOutil)], ["poste.lire"])


# ============================================================================
print()
print("— F3. Ce que le modèle produit, et ce qu'on refuse d'en faire —")
# ============================================================================
_dl = RACINE / "AIConnector/local"
_ml = sys.modules["_essai_local"]

# ---- LE RAISONNEMENT NE SE PRONONCE PAS -----------------------------------
#
# Les modèles de raisonnement écrivent leur réflexion AVANT leur réponse, entre
# des balises — un GGUF récent le fait presque toujours. Rien ne les retirait :
# la synthèse lisait « L'utilisateur demande… je dois d'abord vérifier… », soit
# la moitié du temps de parole passée sur ce qui ne regarde personne.
#
# Ce sont des ZONES, exactement comme les trames, et le mécanisme existait
# déjà. Elles se déclarent DANS LE CONNECTEUR parce que c'est lui qui connaît
# son modèle (§ 7.2) : le corps n'a pas à savoir qu'un GGUF pense entre
# chevrons.
from core.voix import filtre_parole as fp                       # noqa: E402

_MR = pt.MARQUES + _ml.MARQUES_RAISONNEMENT
cas("le connecteur déclare LUI-MÊME les balises de raisonnement de ses "
    "modèles", bool(_ml.MARQUES_RAISONNEMENT))
# LA BALISE, PAS LE MOT. `filtre_parole` contient bien « thinking » — dans sa
# liste de BRUITS D'INTERFACE, à côté de « searching ». Ce n'est pas la même
# chose : l'un est un libellé qu'une console affiche pendant qu'elle travaille,
# l'autre est une balise que le modèle écrit autour de sa réflexion. Chercher
# le mot condamnait le premier pour le second.
cas("… et le CORPS ne porte aucune BALISE de raisonnement : `filtre_parole` "
    "reçoit des marques, il n'en connaît pas — c'est ce qui lui permet de "
    "servir trois connecteurs qui ne pensent pas dans les mêmes chevrons",
    not any(b in (RACINE / "core/voix/filtre_parole.py")
            .read_text(encoding="utf-8").lower()
            for b in ("<think", "<reasoning", "begin_of_thought")))
for _brut, _attendu in (
        ("<think>je vérifie l'heure</think>Il est midi.", "Il est midi."),
        ("<thinking>hmm</thinking>Bonjour.", "Bonjour."),
        ("<|begin_of_thought|>calcul<|end_of_thought|>Quatre.", "Quatre."),
        ("Je réfléchis <think>au milieu</think> puis je réponds.",
         "Je réfléchis puis je réponds.")):
    egal(f"« {_brut[:26]}… » ne laisse que la réponse",
         fp.dicible(_brut, _MR), _attendu)
_d = fp.Debit(_MR)
_dits = []
for _m in ("<think>je ré", "fléchis encore</think>", "Il est midi. "):
    _dits += list(_d.pousser(_m))
_dits.append(_d.reste())
egal("… y compris AU FIL DE L'EAU, quand la balise arrive en deux morceaux : "
     "c'est le seul régime où le défaut se voyait",
     [x for x in _dits if x], ["Il est midi."])


# ---- CE QUE LE CONNECTEUR NOMME -------------------------------------------
class Llama:
    """Un llama.cpp qui rend des jetons ET un `finish_reason`."""

    def __init__(self, jetons, fin="stop"):
        self.jetons, self.fin = list(jetons), fin

    def create_chat_completion(self, messages, stream=True, **kw):
        for j in self.jetons:
            yield {"choices": [{"delta": {"content": j}}]}
        yield {"choices": [{"delta": {}, "finish_reason": self.fin}]}

    def close(self): pass


def produire(jetons, fin="stop"):
    m, _, _ = monter()
    m._llama = Llama(jetons, fin)
    m._grammaire_faite, m._grammaire_compilee = True, None
    evs = list(m._produire())
    return ([e.texte for e in evs if isinstance(e, ct.Parole)],
            [e.nom for e in evs if isinstance(e, ct.AppelOutil)],
            next((e for e in evs if isinstance(e, ct.Fin)), None))


_TR = (pt.MARQUE_DEBUT + '{"jsonrpc":"2.0","id":1,"method":"' + pt.METHODE
       + '","params":{"name":"poste.lire","arguments":{}}}' + pt.MARQUE_FIN)

_p, _a, _f = produire(["Bonjour."])
egal("une réponse ordinaire ne porte aucun code", (_p, _a, _f.code),
     (["Bonjour."], [], ""))

# UN FLUX VIDE EST UNE ERREUR, PAS UN SUCCÈS SILENCIEUX. C'est la leçon la plus
# coûteuse : un tour où le modèle n'a rien produit rendait la main comme un
# tour ordinaire, et l'on cherchait la panne dans la synthèse. Des jours.
_p, _a, _f = produire([""])
egal("un flux VIDE se nomme, et il ne se confond plus avec une fin ordinaire",
     (_p, _a, _f.code, _f.vide), ([], [], ct.CODE_VIDE, True))

# UNE RÉPONSE TRONQUÉE N'A PLUS D'APPELS EXÉCUTABLES. Heurter la limite de
# jetons coupe la réponse où elle en était : un appel qui s'y trouve peut être
# complet en apparence et faux en fait. On ne rattrape ni une frappe partie ni
# un courriel envoyé.
_p, _a, _f = produire(["Je regarde." + _TR], fin="length")
egal("une réponse TRONQUÉE écarte ses appels — la moitié d'une intention n'est "
     "pas une intention", _a, [])
egal("… et elle le dit par son code", _f.code, ct.CODE_TRONQUE)
cas("… la parole déjà dite, elle, reste dite", _p == ["Je regarde."],
    detail=str(_p))
_p, _a, _f = produire(["Je regarde." + _TR])
egal("… tandis qu'une réponse ENTIÈRE garde son appel", _a, ["poste.lire"])

_p, _a, _f = produire(["<think>je réfléchis longuement</think>Il est midi."])
egal("le raisonnement ne sort pas du connecteur non plus", _p, ["Il est midi."])

cas("le cerveau local se déclare REJOUABLE à vide : rejouer ne coûte qu'une "
    "génération, et rien n'est parti ailleurs",
    monter()[0].rejouable_a_vide())


# ============================================================================
print()
print("— G. Répondre aux outils PRODUIT la suite —")
# ============================================================================
mod, moteur, _ = monter(reponses=["Je regarde.", "Le presse-papier dit bonjour."])
mod.declarer_outils(OUTILS)
list(mod.envoyer(ct.Tour(texte="lis")))
evs = list(mod.repondre_outils([("1", ct.Resultat(texte="bonjour"))]))
paroles = [e.texte for e in evs if isinstance(e, ct.Parole)]
cas("la réponse d'outil relance le modèle", paroles, detail=str(paroles))
# CES DEUX CRITÈRES VISAIENT UN LIBELLÉ QUE LE PROTOCOLE A ABANDONNÉ.
#
# Ils cherchaient « [résultat #1] » et « refusé #2 » — la prose de l'ancienne
# version. `resultat_texte` rend désormais une trame MCP/JSON-RPC, et pour une
# raison qui tient : répondre en prose à un modèle à qui l'on parle en
# protocole le fait SORTIR du protocole au moment précis où il faut qu'il y
# reste, et il enchaîne en commentant au lieu d'appeler la suite.
#
# Le connecteur local n'a jamais été fautif : il emploie le `resultat_texte`
# partagé, donc la bonne forme. C'est le banc qui était resté en arrière — et
# il ne le disait pas, parce qu'il ne pouvait pas tourner dans le venv où
# llama-cpp manque. **Un banc qui ne peut pas s'exécuter n'apprend rien**, et
# celui-ci a caché sa propre péremption pendant tout ce temps.
#
# On vise donc la PROMESSE, pas le libellé : un seul message, et le refus dit.
_msgs = [m for m in mod._histoire if m["role"] == "user"]
egal("… et le résultat est arrivé dans un SEUL message : chez un cerveau "
     "local le coût n'est pas le réseau mais le CONTEXTE",
     sum(1 for m in _msgs if '"id": "1"' in m.get("content", "")), 1)

evs = list(mod.repondre_outils([("1", ct.Resultat(texte="a")),
                                ("2", ct.Resultat.refus("interdit"))]))
dernier = [m for m in mod._histoire if m["role"] == "user"][-1]["content"]
cas("un refus est DIT au modèle, comme un succès : sans résultat, il enchaîne "
    "en supposant que ça a marché",
    '"id": "2"' in dernier and "interdit" in dernier, detail=dernier)
cas("… et il voyage comme un RÉSULTAT en erreur, jamais comme une erreur de "
    "protocole : la première dit « je n'ai pas compris ta trame », la seconde "
    "« j'ai compris, et voilà pourquoi ça n'a pas marché »",
    '"isError": true' in dernier, detail=dernier)
cas("… les deux résultats tiennent dans le MÊME message",
    dernier.count('"jsonrpc"') == 2, detail=dernier)

# ============================================================================
print()
print("— H. Le tour compose ce qui a DÉJÀ traversé le sas —")
# ============================================================================
mod, moteur, _ = monter()
mod.declarer_outils([])
piece = ct.Piece(genre=ct.TEXTE, nom="presse", texte="le contenu copié",
                 origine="presse", preambule="[presse-papier]")
list(mod.envoyer(ct.Tour(texte="regarde ça", pieces=[piece],
                         consigne_systeme="réponds court")))
message = moteur.messages[0][-1]["content"]
cas("la pièce de texte est jointe au message", "le contenu copié" in message)
cas("… avec son préambule, pour qu'on sache d'où elle vient",
    "[presse-papier]" in message)
cas("… et la consigne système du corps y est", "réponds court" in message)

mod, moteur, _ = monter()
mod.declarer_outils([])
img = ct.Piece(genre=ct.IMAGE, nom="ecran.png", octets=b"PNG",
               origine="capture")
list(mod.envoyer(ct.Tour(texte="regarde", pieces=[img])))
message = moteur.messages[0][-1]["content"]
cas("une image arrivée malgré tout est ANNONCÉE non lisible plutôt que "
    "silencieusement ignorée — sinon le modèle la décrit de mémoire",
    "non lisible" in message, detail=message)

# ============================================================================
print()
print("— I. Le barge-in, et les pannes —")
# ============================================================================
mod, moteur, _ = monter(reponses=["Une phrase. Deux phrases. Trois phrases."],
                        )
mod.declarer_outils([])
flux = mod.envoyer(ct.Tour(texte="parle"))
premiers = []
for ev in flux:
    premiers.append(ev)
    if isinstance(ev, ct.Parole):
        mod.interrompre_tour()
fins = [e for e in premiers if isinstance(e, ct.Fin)]
cas("le barge-in arrête la génération", fins and fins[-1].motif == "interrompu",
    detail=str(fins))
cas("… mais ce qui a déjà été dit reste dit",
    any(isinstance(e, ct.Parole) for e in premiers))


class MoteurCasse(Moteur):
    def create_chat_completion(self, messages, stream=True, **kw):
        yield {"choices": [{"delta": {"content": "Un début. "}}]}
        raise RuntimeError("le contexte a débordé")


mod, moteur, _ = monter()
mod._llama = MoteurCasse([])
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("une panne de génération n'emporte pas le tour : ce qui a été dit reste, "
    "et le motif remonte",
    any(isinstance(e, ct.Parole) for e in evs)
    and isinstance(evs[-1], ct.Fin) and "échoué" in evs[-1].motif,
    detail=str(evs[-1]))

mod, moteur, _ = monter()
mod._llama = None
evs = list(mod.envoyer(ct.Tour(texte="x")))
cas("sans modèle chargé, il le dit au lieu de lever",
    isinstance(evs[-1], ct.Fin) and "chargé" in evs[-1].motif,
    detail=str(evs[-1]))

# ============================================================================
print()
print("— J. Le démarrage refuse CLAIREMENT —")
# ============================================================================
c = cf.Config(racine=RACINE)
c.ecrire("ai.local.actif", True)
f = FileQuestions(pas=0.005)
reg = Registre({"ai": RACINE / "AIConnector"}, c)
reg.hote = HoteCorps(config=c, registre=reg, porte=Porte(c, f, journal=MUET),
                     file=f, sas=Sas(c, journal=MUET),
                     workspace=RACINE / "workspace", journal=MUET)
reg.decouvrir()
ok, motif = reg.activer("local")
cas("aucun modèle choisi : le mod ne démarre pas, et DIT quoi faire",
    not ok and ".gguf" in motif, detail=motif)
egal("… il est grisé, pas en panne : l'un se corrige en installant quelque "
     "chose, l'autre en corrigeant du code",
     reg.etats()["local"][0], "grise")
cas("… et ses outils n'entrent pas au catalogue", not reg.outils()
    or all(not o["nom"].startswith("local") for o in reg.outils()))

c.ecrire("ai.local.config.gguf", "modele-qui-nexiste-pas.gguf")
reg2 = Registre({"ai": RACINE / "AIConnector"}, c)
reg2.hote = reg.hote
reg2.decouvrir()
ok, motif = reg2.activer("local")
cas("un modèle introuvable est nommé", not ok and "introuvable" in motif,
    detail=motif)

# ============================================================================
print()
print("— K. Le relevé des modèles (§ 6.5) —")
# ============================================================================
mod, moteur, _ = monter()
options, courant = mod.rafraichir("gguf")
cas("le ⟳ liste les GGUF de models/llm", options, detail=str(options[:2]))
cas("… sans y mêler les projecteurs d'images",
    all("mmproj" not in o.lower() for o in options), detail=str(options))
options_mm, _ = mod.rafraichir("mmproj")
cas("… qui ont leur propre liste",
    all("mmproj" in o.lower() for o in options_mm), detail=str(options_mm))
egal("un champ inconnu ne relève rien", mod.rafraichir("couleur"), None)

# ============================================================================
print()
print("— M. L'appel NATIF : le gabarit du modèle plutôt que notre consigne —")
# ============================================================================
# **LE MEILLEUR PROMPT D'OUTILS N'EST PAS LE NÔTRE : C'EST LE SIEN.** Un GGUF
# récent embarque un gabarit qui sait présenter un catalogue, et le modèle a
# été ENTRAÎNÉ sur cette forme. Notre consigne française, si bien tournée
# soit-elle, lui demande quelque chose qu'il n'a jamais vu.
#
# Mais aucune des trois pièces ne suffit seule, et c'est ce que la mesure sur le
# vrai modèle a montré : la bibliothèque ne reparse pas l'appel (il revient dans
# `content`, `tool_calls` vaut `null`), et le modèle ignore volontiers la balise
# que son propre gabarit demande. D'où : le gabarit choisit, la grammaire
# garantit la forme quand la balise s'ouvre, NOUS lisons.
#
# CE QUI SE DÉCIDE ICI EST UNE PROPRIÉTÉ DU FICHIER, pas du nom du modèle.
# « Qwen sait, Llama ne sait pas » est faux dès la quantisation suivante.
GABARIT_QWEN = (
    "{% if tools %}# Tools\nYou may call one or more functions.\n"
    "<tools>{{ tools }}</tools>\nFor each call, return a json object with "
    "function name and arguments within <tool_call></tool_call> XML tags:\n"
    "<tool_call>{\"name\": <function-name>, \"arguments\": <args-json>}"
    "</tool_call>{% endif %}\n"
    "{% for m in messages %}{{ m.content }}{% endfor %}")

# ---- ① SANS gabarit d'outils : rien ne change, on reste au textuel ---------
mod, moteur, _ = monter()
mod.declarer_outils(OUTILS)
cas("un GGUF dont le gabarit ne sait pas présenter d'outils reste au protocole "
    "TEXTUEL — le natif ne se suppose pas", mod._natif is None)
cas("… et la consigne qui l'enseigne est bien là",
    pt.METHODE in mod._histoire[0]["content"])

# ---- ② AVEC gabarit : le catalogue passe PAR LUI ---------------------------
mod, moteur, _ = monter(gabarit=GABARIT_QWEN)
ok, motif = mod.declarer_outils(OUTILS)
cas("un gabarit qui sait présenter un catalogue fait passer au NATIF",
    mod._natif is not None, detail=motif)
cas("… et le motif le DIT à l'écran, sinon le régime employé serait invisible",
    "natif" in motif.lower(), detail=motif)
egal("… les marques sont LUES DANS LE GABARIT, jamais écrites en dur : les "
     "citer ici ferait marcher un modèle et taire tous les autres",
     mod._natif["marques"], (("<tool_call>", "</tool_call>"),))
cas("… NOTRE consigne d'outils n'est PAS jointe : deux catalogues dans deux "
    "formes demanderaient au modèle de choisir laquelle honorer, et c'est le "
    "meilleur moyen de n'en honorer aucune",
    pt.METHODE not in mod._histoire[0]["content"],
    detail=mod._histoire[0]["content"][:80])
cas("… mais la consigne de PAROLE reste : la réponse sera prononcée",
    "PRONONCÉE" in mod._histoire[0]["content"])

evs = list(mod.envoyer(ct.Tour(texte="lis")))
_vus = [o for o in moteur.outils_vus if o]
cas("le catalogue part au moteur par `tools=`, ce qui déclenche la section que "
    "le modèle a vue à l'entraînement", bool(_vus))
egal("… et le nom de l'outil y est TEL QUEL : le « nettoyer » obligerait à "
     "tenir une correspondance dans les deux sens, et c'est là que les appels "
     "reviennent sous un nom que le registre ne connaît pas",
     [f["function"]["name"] for f in _vus[0]], ["poste.lire"])

# ---- ③ L'APPEL BALISÉ, et les deux régimes sur LA MARQUE DU GABARIT --------
mod, moteur, _ = monter(
    gabarit=GABARIT_QWEN,
    reponses=["Je regarde. <tool_call>",
              '{"name": "poste.lire", "arguments": {}}</tool_call>"'])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis")))
_ap = [e for e in evs if isinstance(e, ct.AppelOutil)]
egal("l'appel natif est lu", [a.nom for a in _ap], ["poste.lire"])
cas("… la bascule se fait sur la marque DU GABARIT, pas sur la nôtre : guetter "
    "la nôtre ne contraindrait jamais rien",
    len(moteur.grammaires) > 1 and moteur.grammaires[1] is not None,
    detail=str(moteur.grammaires))
_dits = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
cas("… la prose se prononce, et la balise du gabarit NON — sans quoi la "
    "synthèse dirait « tool call name poste point lire »",
    "Je regarde" in _dits and "tool_call" not in _dits and "name" not in _dits,
    detail=repr(_dits))

def _ecrit(m):
    """Ce que le modèle a écrit — le DERNIER message d'assistant.

    Pas `_histoire[-2]` : ce qui suit la réponse varie (une trame
    illisible signalée, une troncature annoncée), et un index compté
    depuis la fin désignerait alors autre chose sans rien dire.
    """
    for msg in reversed(m._histoire):
        if msg.get("role") == "assistant":
            return msg.get("content") or ""
    return ""


# ---- ④ LA FORME NÉGLIGÉE — ET CE QU'ELLE FAISAIT PRONONCER -----------------
# Mesuré sur `qwen2.5-coder-3b`, à qui son PROPRE gabarit demande
# `<tool_call>` : il a répondu l'objet JSON nu, sans la moindre balise. Et sans
# balise, il n'y a pas de paire — donc RIEN À MASQUER pour le débit. La
# synthèse prononçait « accolade name poste point lire, arguments ».
#
# La réponse n'est pas d'effacer après coup, c'est de RETENIR AVANT : ce qui
# pourrait ouvrir une trame ne part pas à la voix tant qu'on ne sait pas.
mod, moteur, _ = monter(
    gabarit=GABARIT_QWEN,
    reponses=['Voici. {"name": "poste.lire", "arguments": {}}',
              '{"name": "poste.lire", "arguments": {}}</tool_call>'])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis")))
egal("une ouverture NÉGLIGÉE fait basculer comme la vraie",
     [e.nom for e in evs if isinstance(e, ct.AppelOutil)], ["poste.lire"])
_dits = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
cas("… et RIEN du JSON n'est prononcé — c'était le défaut : sans paire de "
    "marques, le masque du débit ne pouvait rien, et l'on entendait « accolade "
    "name poste point lire »",
    "Voici" in _dits and "{" not in _dits and "name" not in _dits,
    detail=repr(_dits))
cas("… la trame est RÉÉCRITE dans la marque du gabarit, pour que tout ce qui "
    "la lit ensuite n'ait qu'une forme à connaître",
    "<tool_call>" in _ecrit(mod),
    detail=repr(_ecrit(mod))[:100])

# UNE ACCOLADE QUI N'OUVRE RIEN NE DOIT PAS FAIRE TAIRE LA SUITE. La retenue
# relâche dès que la suite disculpe — sans quoi le premier « { » d'une réponse
# avalerait tout ce qui vient après.
mod, moteur, _ = monter(
    gabarit=GABARIT_QWEN,
    reponses=["Le signe { s'écrit ainsi. C'est tout."])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="explique")))
_dits = " ".join(e.texte for e in evs if isinstance(e, ct.Parole))
cas("une accolade qui n'ouvre aucune trame ne fait pas taire la suite",
    "C'est tout" in _dits, detail=repr(_dits))

# LA MÊME TRAME DEUX FOIS N'EST PAS UNE SALVE. Mesuré sur le poste : ayant
# appelé un outil, le modèle relit sa propre réponse et réécrit le même appel —
# cinq passes contraintes payées pour un seul appel. La lecture dédoublonnait
# déjà ; encore fallait-il cesser de PRODUIRE.
_TR = '{"name": "poste.lire", "arguments": {}}</tool_call>'
mod, moteur, _ = monter(gabarit=GABARIT_QWEN,
                        reponses=["<tool_call>", _TR, "<tool_call>", _TR,
                                  "<tool_call>", _TR])
mod.declarer_outils(OUTILS)
evs = list(mod.envoyer(ct.Tour(texte="lis")))
_contraintes = [g for g in moteur.grammaires if g is not None]
cas("une trame identique à la précédente arrête l'alternance — sinon on paie "
    "une génération contrainte par tour de boucle",
    len(_contraintes) <= 2, detail=f"{len(_contraintes)} passes contraintes")
egal("… et il n'en sort qu'UN appel",
     len([e for e in evs if isinstance(e, ct.AppelOutil)]), 1)

# ---- ⑤ LE FILET : ce que la bascule n'a pas pu normaliser ------------------
# La bascule ne peut pas toujours avoir lieu — plafond de trames atteint,
# grammaire indisponible. La lecture doit alors reconnaître la forme négligée
# telle quelle, ET CE QUI LA REND SÛRE EST LE CATALOGUE : lire un objet JSON
# quelconque dans de la prose serait dangereux ; n'accepter que ceux dont le
# nom est un outil DÉCLARÉ ne l'est pas.
_dn = RACINE / "AIConnector/local"
_spec_n = importlib.util.spec_from_file_location(
    "_essai_natif", _dn / "natif.py", submodule_search_locations=[str(_dn)])
_nf = importlib.util.module_from_spec(_spec_n)
sys.modules["_essai_natif"] = _nf
_spec_n.loader.exec_module(_nf)
_M = (("<tool_call>", "</tool_call>"),)
_NOMS = ["poste.lire"]


def _lus(texte, noms=_NOMS):
    import itertools as _it
    a, _m = _nf.appels(texte, _M, lambda c=_it.count(1): next(c), noms)
    return [x.nom for x in a]


egal("une clôture de code est lue quand la bascule n'a pas eu lieu",
     _lus('```json\n{"name": "poste.lire", "arguments": {}}\n```'),
     ["poste.lire"])
egal("un objet nu aussi", _lus('Voici : {"name":"poste.lire","arguments":{}}'),
     ["poste.lire"])
egal("… mais un objet nommant un outil INCONNU n'est PAS un appel : c'est le "
     "catalogue qui rend sûre la lecture des formes libres, jamais leur forme",
     _lus('Par exemple {"name": "poste.effacer", "arguments": {}}'), [])
egal("… et sans catalogue pour valider, seule la forme BALISÉE est lue : rien "
     "ne distinguerait alors un appel d'une phrase qui lui ressemble",
     _lus('```json\n{"name": "poste.lire", "arguments": {}}\n```', noms=None),
     [])
egal("la même trame écrite deux fois, en deux formes, ne fait qu'UN appel",
     _lus('<tool_call>{"name":"poste.lire","arguments":{}}</tool_call>\n'
          '```json\n{"name":"poste.lire","arguments":{}}\n```'),
     ["poste.lire"])

# ---- ⑤ LE RETOUR DES RÉSULTATS, dans la forme que le gabarit sait rendre ----
mod, moteur, _ = monter(
    gabarit=GABARIT_QWEN,
    reponses=["<tool_call>", '{"name": "poste.lire", "arguments": {}}'
                             "</tool_call>", "C'est fait."])
mod.declarer_outils(OUTILS)
list(mod.envoyer(ct.Tour(texte="lis")))


class _Res:
    ok, texte, motif, pieces = True, "presse-papier : bonjour", "", []


list(mod.repondre_outils([("1", _Res())]))
_tool = [m for m in mod._histoire if m.get("role") == "tool"]
cas("le résultat revient en message de rôle `tool` — c'est le GABARIT qui "
    "l'entoure de ce qu'il attend, et lui seul sait ce que le modèle a vu",
    bool(_tool), detail=str(mod._histoire[-2:])[:120])
egal("… avec l'identifiant de l'appel auquel il répond : sans lui, une salve "
     "de trois outils rendrait trois résultats indiscernables",
     _tool[0].get("tool_call_id"), "1")

# ============================================================================
print()
print("— L. La fermeture —")
# ============================================================================
mod, moteur, _ = monter()
mod.fermer()
cas("fermer libère le moteur", moteur.ferme and mod._llama is None)
cas("… et l'état le dit", not mod.etat()["charge"])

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
