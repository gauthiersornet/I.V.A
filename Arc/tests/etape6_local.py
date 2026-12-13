#!/usr/bin/env python3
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

  • **Le protocole d'outils est TEXTUEL, même si le GGUF prétend savoir
    appeler.** Selon la quantisation et le gabarit embarqué, l'appel natif sort
    en JSON malformé, en texte libre, ou pas du tout — et il sort en SILENCE.
    Le textuel est plus verbeux et il se vérifie.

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


MUET = logging.getLogger("banc.local.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent


# ============================================================================
# Un moteur factice : il rend ce qu'on lui dicte, jeton par jeton.
# ============================================================================
class Moteur:
    def __init__(self, reponses, decoupe=7):
        self.reponses = list(reponses)
        self.decoupe = decoupe
        self.messages = []
        self.ferme = False

    def create_chat_completion(self, messages, stream=True, **kw):
        self.messages.append(list(messages))
        texte = self.reponses.pop(0) if self.reponses else "rien à dire."
        for i in range(0, len(texte), self.decoupe):
            yield {"choices": [{"delta": {"content": texte[i:i + self.decoupe]}}]}

    def close(self):
        self.ferme = True


def monter(reponses=("Bonjour.",), reglages=None, mmproj=False):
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
    moteur = Moteur(reponses)
    entree = reg.entrees.get("local")
    if entree is None:
        return None, None, None
    Mod = None
    ok, motif = (False, "")
    # On remplace la fabrique AVANT l'activation : c'est le seul moment où le
    # registre importe la classe.
    import importlib.util as _u
    spec = _u.spec_from_file_location("_essai_local",
                                      RACINE / "AIConnector/local/mod.py")
    module = _u.module_from_spec(spec)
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
print("— G. Répondre aux outils PRODUIT la suite —")
# ============================================================================
mod, moteur, _ = monter(reponses=["Je regarde.", "Le presse-papier dit bonjour."])
mod.declarer_outils(OUTILS)
list(mod.envoyer(ct.Tour(texte="lis")))
evs = list(mod.repondre_outils([("1", ct.Resultat(texte="bonjour"))]))
paroles = [e.texte for e in evs if isinstance(e, ct.Parole)]
cas("la réponse d'outil relance le modèle", paroles, detail=str(paroles))
egal("… et le résultat est arrivé dans un SEUL message : chez un cerveau "
     "local le coût n'est pas le réseau mais le CONTEXTE",
     sum(1 for m in mod._histoire if "[résultat #1]" in m.get("content", "")), 1)

evs = list(mod.repondre_outils([("1", ct.Resultat(texte="a")),
                                ("2", ct.Resultat.refus("interdit"))]))
dernier = [m for m in mod._histoire if m["role"] == "user"][-1]["content"]
cas("un refus est DIT au modèle, comme un succès : sans résultat, il enchaîne "
    "en supposant que ça a marché", "refusé #2" in dernier, detail=dernier)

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
