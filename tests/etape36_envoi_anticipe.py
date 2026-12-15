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
"""Acceptation de L'ENVOI ANTICIPÉ — étape 36.

`docs/briefing_envoi_speculatif.md` § 4 (ce qu'il faut construire), § 8.1 (les
deux gardes), § 9.2 et § 9.3 (la voix n'attend plus la confirmation, et la
nouvelle bascule : l'engagement).

Ce banc est écrit AVANT le code, et il éprouve **le comportement**, jamais un
nom dans une source. Une seule exception, nommée comme telle en section J : la
jonction entre la capture et le modèle passe par un rappel du fil audio, qu'on
ne peut pas jouer sans carte son — elle s'éprouve sur l'ARBRE.

Ce que ce banc tient, en une phrase : **personne n'entend jamais une réponse
retenue, et aucun outil ne s'exécute avant l'engagement.** Tout le reste —
l'étiquette, la file, les compteurs — n'est là que pour que ces deux-là soient
vrais sans qu'on perde une parole en route.

    python tests/etape36_envoi_anticipe.py
"""

import ast
import logging
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import config as cf                                    # noqa: E402
from core import contrats as ct                                  # noqa: E402
from core import orchestrateur as orc                            # noqa: E402
from core import reactivite as rea                               # noqa: E402
from core.porte.porte import Porte                               # noqa: E402
from core.porte.questions import FileQuestions                   # noqa: E402
from core.sas import Sas                                         # noqa: E402

try:
    from core.voix import anticipation as an
except Exception as _e:                                          # noqa: BLE001
    an = None
    _POURQUOI_PAS = f"{type(_e).__name__} : {_e}"
else:
    _POURQUOI_PAS = ""

OK, KO = "  ✓", "  ✗"
_echecs = []
MUET = logging.getLogger("muet36")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   {detail}" if detail else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    bon = obtenu == attendu
    print(f"{OK if bon else KO} {titre}"
          + (f" → {obtenu!r}" if bon else f"   obtenu {obtenu!r}, "
                                         f"attendu {attendu!r}"))
    if not bon:
        _echecs.append(titre)
    return bon


def titre(t):
    print()
    print(f"— {t} —")


# ============================================================================
# LES DOUBLES
# ============================================================================
class Horloge:
    """Une horloge qu'on avance à la main. Aucune attente réelle dans ce banc :
    un `sleep` y mesurerait la charge de la machine, pas le code."""

    def __init__(self, t=0.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def avancer(self, s):
        self.t += float(s)


class Config:
    """Juste de quoi répondre à `lire`. Les clés arrivent préfixées `core.`."""

    def __init__(self, **reglages):
        self.r = dict(reglages)

    def lire(self, cle, defaut=None):
        return self.r.get(str(cle).split(".")[-1], defaut)

    def ecrire(self, cle, valeur):
        self.r[str(cle).split(".")[-1]] = valeur


class Connecteur:
    """Un cerveau dont ON PILOTE LE DÉBIT, comme le demande la directive.

    `pas()` libère un événement de plus. Sans appel à `pas()`, le flux ne rend
    rien : c'est ce qui permet d'éprouver une reprise « pendant que le modèle
    écrit » sans course entre deux fils.
    """

    ID = "factice"

    def __init__(self, evenements=(), *, journal=None):
        self.evenements = list(evenements)
        self.interruptions = 0
        self.envois = []
        self._porte = threading.Semaphore(0)
        self._coupe = threading.Event()
        self.rendus = []

    # -- le pilotage -----------------------------------------------------
    def pas(self, n=1):
        for _ in range(n):
            self._porte.release()

    def tout_lacher(self):
        self.pas(len(self.evenements) + 2)

    # -- le contrat ------------------------------------------------------
    def envoyer(self, tour):
        self.envois.append(tour.texte)
        self._coupe.clear()
        return self._flux()

    def _flux(self):
        """Un pas par événement, **et un pas de plus pour la clôture.**

        La clôture se pilote comme le reste, et c'est indispensable : sans
        cela, le dernier `pas()` fait aussi finir le tour, et l'on ne peut pas
        éprouver une reprise « pendant que le modèle écrit encore ». Les
        critères de la section G portent exactement là-dessus.
        """
        for e in self.evenements:
            if not self._porte.acquire(timeout=3.0):
                return
            if self._coupe.is_set():
                break
            self.rendus.append(e)
            yield e
        if self._porte.acquire(timeout=3.0) or self._coupe.is_set():
            yield ct.Fin("fini")

    def interrompre_tour(self):
        self.interruptions += 1
        self._coupe.set()
        self.pas(len(self.evenements) + 2)

    def livrables(self, _r):
        return []

    def rejouable_a_vide(self):
        return False


class Registre:
    """Le registre minimal : un seul mod, qui compte ce qu'on lui demande."""

    def __init__(self, outils=(), *, effet=False):
        self._outils = list(outils)
        self.appels = []
        self.refus = []
        self.effet = effet
        self.parti = threading.Event()
        self.rendre = threading.Event()

    def outils(self):
        return [{"nom": n, "source": "poste",
                 "risque": ct.ECRITURE if self.effet else ct.LECTURE,
                 "droits": ["lire"], "description": n,
                 "memorisable": True, "genre_retour": ct.AUCUN}
                for n in self._outils]

    def module(self, _nom):
        return self

    # Ce que l'orchestrateur demande d'un mod, et rien de plus.
    def evaluer(self, _nom, _args):
        return None

    def appeler(self, nom, args):
        self.appels.append(nom)
        # UN OUTIL À EFFET QUI PREND SON TEMPS. « Déjà parti » veut dire
        # commencé et PAS FINI : un double qui rend la main aussitôt ne peut
        # pas éprouver le cas, puisque l'outil n'est déjà plus en cours quand
        # on demande l'interruption.
        if self.effet:
            self.parti.set()
            self.rendre.wait(timeout=5.0)
        return ct.Resultat(texte="fait")


class Trace:
    def __init__(self):
        self.lignes = []
        self.tours = []

    def tracer(self, quoi, **champs):
        self.lignes.append((quoi, champs))

    def tour(self, tour, **_k):
        self.tours.append(tour.texte)

    @property
    def dernière(self):
        for quoi, champs in reversed(self.lignes):
            if quoi == rea.QUOI:
                return champs
        return {}


# ============================================================================
print("Étape 36 — l'envoi anticipé, voix comprise")

if an is None:
    cas("le module de l'anticipation existe", False, detail=_POURQUOI_PAS)
    print()
    print(f"❌ {len(_echecs)} échec(s) — rien d'autre n'a pu être éprouvé.")
    sys.exit(1)
cas("le module de l'anticipation existe", True)

# ============================================================================
# A. LES DEUX RÉGLAGES
# ============================================================================
titre("A. La case, le seuil d'engagement, et ce que la case entraîne")

_CASE = "envoi_speculatif"
_SEUIL = "engagement_ms"
for _cle, _type, _defaut in ((_CASE, "booleen", False),
                             # 1500 ms, mesuré (§ 10.7) : la plus longue pause
                             # INTERNE relevée fait 2080 ms et la suivante
                             # 1440, donc 1500 porte le même risque que les
                             # 2000 du § 9.3 pour une demi-seconde de moins.
                             (_SEUIL, "entier", 1500)):
    _champ = cf.SCHEMA_PAR_CLE.get(_cle)
    if not cas(f"« {_cle} » est déclaré au schéma", _champ is not None):
        continue
    egal(f"… de type {_type}", _champ["type"], _type)
    egal("… et son défaut est celui de la directive", _champ["defaut"],
         _defaut)
    egal("… vif : on l'allume et on l'éteint EN SÉANCE, sur la même "
         "conversation — sinon on ne compare rien",
         _champ["regime"], cf.VIF)

# LA CASE EST DÉCOCHÉE PENDANT TOUT LE CHANTIER, et c'est écrit dans la
# directive. Cochée par défaut, elle ferait de chaque séance une séance
# d'essai : la décision 4 du briefing ne vaudra qu'une fois les bancs verts et
# la séance « après » mesurée.
egal("la case est DÉCOCHÉE par défaut — le chantier n'est pas fini",
     cf.SCHEMA_PAR_CLE[_CASE]["defaut"], False)

# -- A-2. Elle entraîne le tour découplé -------------------------------------
# « Cochée, elle suppose le tour découplé : active-le d'office avec elle, et
# dis-le dans l'aide du réglage. » Sans lui, une suite envoyée pendant qu'une
# lecture dure attendrait la fin de cette lecture — c'est-à-dire tout ce qu'on
# vient de gagner, rendu.
_aide = str(cf.SCHEMA_PAR_CLE[_CASE].get("aide") or "")
cas("l'aide de la case dit qu'elle entraîne le tour découplé",
    "découplé" in _aide.lower() or "decouple" in _aide.lower())
cas("le corps sait répondre « ces deux-là vont ensemble »",
    hasattr(cf, "entraine") or hasattr(cf, "ENTRAINE"))
if hasattr(cf, "ENTRAINE"):
    egal("… et c'est la case de l'envoi anticipé qui entraîne le tour "
         "découplé, pas l'inverse",
         cf.ENTRAINE.get("envoi_speculatif"), ("tour_decouple",))

_c = Config(envoi_speculatif=True, tour_decouple=False)
if hasattr(cf, "entraine"):
    egal("cochée, le tour découplé est actif d'office même si SA case ne "
         "l'est pas", cf.entraine(_c, "tour_decouple"), True)
    _c2 = Config(envoi_speculatif=False, tour_decouple=False)
    egal("… décochée, il retrouve sa propre valeur",
         cf.entraine(_c2, "tour_decouple"), False)
    _c3 = Config(envoi_speculatif=False, tour_decouple=True)
    egal("… et une case cochée pour elle-même reste cochée",
         cf.entraine(_c3, "tour_decouple"), True)

# ============================================================================
# B. LA CAPACITÉ SE DÉCLARE AU MANIFESTE
# ============================================================================
titre("B. La capacité, et la case grisée sans elle")

# « Le corps ne connaît aucun connecteur par son nom : la capacité se déclare
# dans le manifeste et se lit, comme le reste » (§ 4.5).
import json                                                      # noqa: E402

_MANIFESTES = {p.parent.name: p for p in
               Path("AIConnector").glob("*/manifeste.json")}
cas("les trois cerveaux ont un manifeste", len(_MANIFESTES) >= 3,
    detail=str(sorted(_MANIFESTES)))
_cap = {}
for _nom, _p in sorted(_MANIFESTES.items()):
    try:
        _m = json.loads(_p.read_text(encoding="utf-8"))
    except Exception as _e:                                      # noqa: BLE001
        cas(f"le manifeste de {_nom} se lit", False, detail=str(_e))
        continue
    _cap[_nom] = bool((_m.get("capacites") or {}).get("envoi_anticipe"))

egal("Claude déclare savoir recevoir un envoi anticipé — `interrupt()` natif, "
     "et les messages restent dans la session",
     _cap.get("claude"), True)
# COPILOT LA DÉCLARE DEPUIS LE 2026-12-16 — § 10.8. Son arrêt n'est pas un
# `interrupt()` : il attend son bouton, clique, et CONFIRME que la génération a
# cessé ; et `interrompre_tour` rend la main tout de suite, sans quoi le fil Tk
# gèlerait à chaque reprise de parole. Quatorze critères dans `etape6_copilot`.
egal("Copilot déclare la capacité : son arrêt attend le bouton, clique et "
     "confirme (§ 10.8)", _cap.get("copilot"), True)
# ET IL FAUT UN CERVEAU QUI NE LA DÉCLARE PAS, sinon le grisage ne s'éprouve
# plus nulle part. C'est `local`, et ce n'est pas un choix de banc : il n'a
# aucun moyen d'arrêter une génération en cours.
egal("le cerveau local ne la déclare PAS — une capacité qu'on déclare sans "
     "l'avoir est un mensonge de plus dans une grille de réglages",
     _cap.get("local"), False)

# -- B-2. Sans la capacité, la case est grisée AVEC SON MOTIF ---------------
cas("le corps sait dire pourquoi la case est grisée",
    hasattr(an, "motif_sans_capacite"))
if hasattr(an, "motif_sans_capacite"):
    _m = an.motif_sans_capacite("local")
    cas("… et le motif nomme le cerveau plutôt que la capacité",
        "local" in _m.lower(), detail=_m)
    egal("… avec la capacité, il n'y a rien à dire",
         an.motif_sans_capacite("claude", capable=True), "")

# -- B-3. La case est RÉELLEMENT grisée dans l'écran ------------------------
# Éprouvé sur le PANNEAU CONSTRUIT, pas sur une fonction de texte : le motif le
# mieux rédigé ne grise rien tant que personne ne l'accroche à la case. C'est
# exactement le défaut qui se glisse ici — une capacité déclarée, un motif
# écrit, et une case parfaitement cliquable.
from core import panneau as pn                                    # noqa: E402
from core import registre as rg                                   # noqa: E402

cas("le réglage DÉCLARE la capacité dont il dépend, à côté de lui",
    cf.CAPACITE_REQUISE.get(_CASE, ("",))[0] == "envoi_anticipe",
    detail=repr(cf.CAPACITE_REQUISE.get(_CASE)))


def _panneau(cerveau):
    c = cf.Config()
    c.ecrire("ai.actif", cerveau)
    r = rg.Registre({"mcp": Path("MCP"), "ai": Path("AIConnector")}, c)
    r.decouvrir()
    p = pn.construire(r, c)
    return next((x for x in p.champs() if x.cle == _CASE), None)


_sans = _panneau("local")
_avec = _panneau("claude")
if cas("la case se trouve dans l'écran des réglages",
       _sans is not None and _avec is not None):
    cas("cerveau SANS la capacité : la case est grisée", _sans.grise)
    cas("… et son motif est posé sur elle, pas seulement disponible quelque "
        "part", "local" in (_sans.motif_grise or "").lower(),
        detail=_sans.motif_grise)
    cas("… le motif se lit SOUS la case, dans son aide — une case grisée sans "
        "motif est un bouton qui ne répond pas",
        _sans.motif_grise and _sans.motif_grise in _sans.aide)
    cas("… mais la case RESTE à l'écran : disparue, elle ferait chercher un "
        "réglage qui existe", _sans.chemin.endswith(_CASE))
    cas("cerveau AVEC la capacité : la case se coche", not _avec.grise)
    egal("… et il n'y a aucun motif à afficher", _avec.motif_grise, "")

# Un registre qui tousse ne doit pas griser le monde : une case cochée à tort
# se décoche, une case grisée à tort ne se coche plus.
class _RegistreMuet:
    def capacites_du_cerveau(self):
        raise RuntimeError("le registre a mal tourné")


_p = pn.Panneau()
_p.blocs.extend(pn._blocs_corps(cf.Config()))
egal("un registre qui lève ne grise RIEN — c'est le bon sens de l'erreur",
     pn.griser_sans_capacite(_p, _RegistreMuet()), [])
cas("… et la case est restée cliquable",
    not next(x for x in _p.champs() if x.cle == _CASE).grise)

# ============================================================================
# C. L'ÉTIQUETTE DE LA SUITE (§ 4.3)
# ============================================================================
titre("C. L'étiquette : « je complète, réponds à l'ensemble »")

cas("le corps sait étiqueter une suite", hasattr(an, "etiquette_suite"))
_s = an.etiquette_suite("et puis il faudrait aussi regarder le planning")
cas("l'étiquette est DEVANT le texte — un modèle lit dans l'ordre, et "
    "derrière elle se lirait comme une précision ajoutée à la phrase",
    _s.startswith("["))
cas("… elle dit que c'est une SUITE", "uite" in _s.split("]")[0])
cas("… elle demande de répondre à l'ENSEMBLE, pas au seul morceau",
    "ensemble" in _s.split("]")[0].lower())
cas("… et le texte de l'utilisateur y est entier, sans retouche",
    "et puis il faudrait aussi regarder le planning" in _s)
cas("… le début n'est PAS recopié : le modèle l'a dans son historique "
    "(décision 1 du tour découplé)", "précédent" in _s.split("]")[0])

# -- C-1 bis. Ce que l'UTILISATEUR relit n'est pas ce que le modèle reçoit ---
# `conversation.md` est le fichier fait pour être relu. Une suite s'y écrivait
# avec son étiquette entière devant — l'instrument dans la trace de la parole.
cas("le corps sait retirer l'étiquette pour la trace relue",
    hasattr(an, "sans_etiquette"))
if hasattr(an, "sans_etiquette"):
    egal("la suite se relit comme elle a été dite, sans l'étiquette",
         an.sans_etiquette(an.etiquette_suite("et puis mardi")),
         "et puis mardi")
    egal("… l'enveloppe de l'échelle d'interruption part de même",
         an.sans_etiquette("[Je t'ai coupé.]\n\nattends"), "attends")
    egal("une phrase ordinaire n'est pas touchée",
         an.sans_etiquette("regarde le planning de mardi"),
         "regarde le planning de mardi")
    egal("… et une étiquette SANS texte se garde telle quelle plutôt que de "
         "rendre une ligne muette",
         an.sans_etiquette(an.etiquette_suite("")),
         an.etiquette_suite(""))
    egal("un crochet jamais refermé ne mange pas la phrase",
         an.sans_etiquette("[et puis mardi"), "[et puis mardi")
    egal("rien ne lève sur du vide", an.sans_etiquette(None), "")

# -- C-2. L'outil à effet déjà parti ----------------------------------------
# § 9.3 : « un outil à effet déjà parti finit, et la suite le dit ». Sans
# cette phrase, le modèle relance l'outil — et un outil à effet relancé, c'est
# un courriel envoyé deux fois.
_s2 = an.etiquette_suite("laisse tomber finalement", outil="poste.ecrire")
cas("quand un outil à effet était déjà parti, l'étiquette le nomme",
    "poste.ecrire" in _s2)
cas("… et dit que son résultat reviendra, sinon le modèle le relance",
    "reviendra" in _s2 or "revient" in _s2)
cas("sans outil, l'étiquette n'en parle pas", "outil" not in _s.lower())

# -- C-3. Elle ne lève jamais -----------------------------------------------
for _mauvais in (None, "", 0, [], {"a": 1}):
    try:
        an.etiquette_suite(_mauvais)
        _leve = False
    except Exception:                                            # noqa: BLE001
        _leve = True
    if _leve:
        cas(f"l'étiquette ne lève pas sur {_mauvais!r}", False)
cas("l'étiquette ne lève sur aucune entrée absurde — une parole ne se perd "
    "pas sur un gabarit", True)

# ============================================================================
# D. LA FILE DU § 8.1 — jamais plus d'une réponse en vol
# ============================================================================
titre("D. La file : un seul message, et seulement après la clôture")

# « `interrupt()` n'est pas instantané. Si la pause tombe AVANT la clôture,
# deux tours se chevauchent dans la même session. » C'est la garde qu'on tient
# ici, et elle est la raison d'être de cette classe.
cas("le corps a une file de garde", hasattr(an, "Garde"))
_h = Horloge(100.0)
_g = an.Garde(horloge=_h, journal=MUET)
cas("au départ elle est vide", _g.vide)
cas("… et OUVERTE : rien ne vole encore, le premier morceau peut partir "
    "tout de suite — c'est tout l'intérêt du mode", _g.ouverte)

_g.fermer()                      # un tour part : il vole
_g.poser("et puis aussi")
_g.poser("le planning de mardi")
cas("deux morceaux posés pendant qu'un tour vole : elle n'est plus vide",
    not _g.vide)
cas("… et elle est fermée, donc rien ne part", not _g.ouverte)
_g.ouvrir()
cas("la clôture arrive : elle s'ouvre", _g.ouverte)
_texte, _pieces = _g.prendre()
egal("TOUT CE QUI S'EST ACCUMULÉ PART EN UN SEUL MESSAGE — le modèle "
     "répondrait à chacun séparément alors qu'on tenait un seul propos",
     _texte, "et puis aussi le planning de mardi")
cas("… et la file se vide en partant", _g.vide)
egal("… sans pièce quand on n'en a posé aucune", _pieces, [])

# -- D-2. Le délai de garde -------------------------------------------------
# « Puisque la `Fin` n'est pas promise (contrat d'adaptateur, REPRISE § 2.2),
# la file a un délai de garde : passé ce délai sans `Fin`, on le dit au journal
# et on envoie quand même. »
_h = Horloge(0.0)
_g = an.Garde(delai_s=5.0, horloge=_h, journal=MUET)
_g.fermer()
_g.poser("tu m'entends")
cas("fermée, et pas encore expirée", not _g.expiree())
_h.avancer(4.9)
cas("… à 4,9 s elle attend encore", not _g.expiree())
_h.avancer(0.2)
cas("… à 5,1 s elle a expiré : un cerveau qui ne rend jamais sa clôture ne "
    "doit pas garder une parole pour toujours", _g.expiree())
cas("… et expirer l'OUVRE, sinon la constater ne servirait à rien",
    _g.ouverte)

# -- D-3. Une file vide n'expire pas ----------------------------------------
_h = Horloge(0.0)
_g = an.Garde(delai_s=5.0, horloge=_h, journal=MUET)
_g.fermer()
_h.avancer(60.0)
cas("une file VIDE n'expire jamais — il n'y a rien à sauver, et le dire au "
    "journal une fois par minute ne ferait que le salir", not _g.expiree())

# -- D-4. Le compte des tours en vol ----------------------------------------
_g = an.Garde(horloge=Horloge(), journal=MUET)
_g.fermer()
_g.poser("un")
_g.ouvrir()
_g.prendre()
cas("après avoir pris, la file se REFERME : le tour suivant vole à son tour, "
    "et ce qui arrivera pendant devra l'attendre lui", not _g.ouverte)

# ============================================================================
# E. LA BOUCHE RETENUE — personne n'entend une réponse retenue
# ============================================================================
titre("E. La bouche retenue, et ce qu'elle jette")

_dits = []


def _dire_tout(flux):
    for t in flux:
        if t:
            _dits.append(t)


_b = orc.Bouche(_dire_tout, journal=MUET, retenue=True)
_b.verser("Bonsoir.")
_b.verser("Il est vingt et une heures.")
time.sleep(0.05)
egal("RETENUE : rien n'est sorti, et surtout aucun fil n'a été lancé — "
     "`Chaine.dire` n'est même pas appelé, donc aucun pipeline n'existe et "
     "aucun verrou de parole n'est pris", _dits, [])
cas("… la bouche se sait retenue", _b.retenue)
_b.engager()
cas("… engagée, elle ne l'est plus", not _b.retenue)
_b.fermer() if hasattr(_b, "fermer") else None
for _ in range(60):
    if len(_dits) >= 2:
        break
    time.sleep(0.02)
egal("ENGAGÉE : tout ce qu'elle tenait part, dans l'ordre", _dits,
     ["Bonsoir.", "Il est vingt et une heures."])

# -- E-2. Ce qu'elle tenait se JETTE sans un son ----------------------------
_dits2 = []


def _dire2(flux):
    for t in flux:
        if t:
            _dits2.append(t)


_b2 = orc.Bouche(_dire2, journal=MUET, retenue=True)
_b2.verser("Je commence par regarder le planning.")
_b2.verser("Mardi est libre.")
_b2.jeter("l'utilisateur a repris la parole")
_b2.engager()
time.sleep(0.08)
egal("JETÉE : rien n'a été prononcé, et l'engagement qui suit ne ressuscite "
     "rien — personne n'a rien entendu, il n'y a rien à rattraper",
     _dits2, [])
cas("… et la bouche est close : ce qui serait versé ensuite aurait l'air "
    "d'être parti sans jamais être lu", not _b2.ouverte)

# -- E-3. Sans retenue, rien ne change --------------------------------------
_dits3 = []


def _dire3(flux):
    for t in flux:
        if t:
            _dits3.append(t)


_b3 = orc.Bouche(_dire3, journal=MUET)
cas("une bouche ordinaire n'est pas retenue", not _b3.retenue)
_b3.verser("Bonsoir.")
for _ in range(60):
    if _dits3:
        break
    time.sleep(0.02)
egal("… et elle parle tout de suite, exactement comme aujourd'hui",
     _dits3, ["Bonsoir."])

# ============================================================================
# F. LES OUTILS GARÉS — aucun ne s'exécute avant l'engagement
# ============================================================================
titre("F. Les outils garés : exécutés après, refusés si interrompu")

# « Tout appel d'outil, du corps ou du SDK, attend la confirmation. AUCUN
# OUTIL NE S'EXÉCUTE AVANT, lecture comprise, pour ne pas avoir à défaire quoi
# que ce soit » (§ 4.2). C'est la garde la plus chère à rattraper : une lecture
# de fichier qu'on défait, ça se raconte ; un courriel, non.

def _monter(connecteur, registre, **kw):
    """Un orchestrateur avec une VRAIE porte et un VRAI sas.

    Des doubles pour la porte auraient suffi aux critères de cette section,
    mais pas à sa promesse : « aucun outil ne s'exécute avant l'engagement »
    doit être vrai du chemin RÉEL, autorisation comprise. Une porte factice
    accorderait là où la vraie pose une question, et l'on éprouverait un
    chemin qui n'existe pas.
    """
    c = cf.Config()
    c.ecrire("mcp.poste.droits.lire", ct.AUTORISE)
    c.ecrire("core.politique_generale", cf.AUTORISER)
    porte = Porte(c, FileQuestions(pas=0.005), journal=MUET)
    sas = Sas(c, journal=MUET)
    return orc.Orchestrateur(connecteur, registre, porte, sas,
                             journal=MUET, **kw)


def _tour_sur_fil(o, texte):
    """Lance `tour()` sur un fil et rend (fil, boîte-du-résumé)."""
    boite = {}

    def _aller():
        boite["resume"] = o.tour(texte)

    f = threading.Thread(target=_aller, daemon=True)
    f.start()
    return f, boite


_reg = Registre(["poste.lire"])
_co = Connecteur([ct.AppelOutil("1", "poste.lire", {}), ct.Parole("voilà")])
_o = _monter(_co, _reg)
cas("l'orchestrateur sait retenir une réponse", hasattr(_o, "retenir"))
cas("… et l'engager", hasattr(_o, "engager"))
cas("… et jeter ce qu'elle a produit", hasattr(_o, "jeter_la_reponse"))

_o.retenir()
_f, _boite = _tour_sur_fil(_o, "regarde le planning")
_co.pas(1)                       # le modèle demande l'outil
time.sleep(0.15)
egal("l'appel est GARÉ : rien n'a été exécuté avant l'engagement",
     _reg.appels, [])
cas("… et le fil du tour est toujours vivant, il attend", _f.is_alive())
_o.engager()
_co.tout_lacher()
_f.join(timeout=5.0)
cas("le tour se termine", not _f.is_alive())
egal("… et l'outil s'est exécuté APRÈS l'engagement, une seule fois — c'est "
     "le nom COURT qui arrive au module, le préfixe est l'affaire du corps",
     _reg.appels, ["lire"])

# -- F-2. Interrompu : l'appel est LIBÉRÉ EN REFUS --------------------------
# « Un gestionnaire abandonné bloquerait la session SDK » (§ 4.3 point 3).
_reg2 = Registre(["poste.lire"])
_co2 = Connecteur([ct.AppelOutil("1", "poste.lire", {}), ct.Parole("voilà")])
_o2 = _monter(_co2, _reg2)
_o2.retenir()
_f2, _b2 = _tour_sur_fil(_o2, "regarde le planning")
_co2.pas(1)
time.sleep(0.15)
egal("garé, là encore", _reg2.appels, [])
_o2.jeter_la_reponse("l'utilisateur a repris la parole")
_f2.join(timeout=5.0)
cas("le tour rend la main sans rester coincé sur l'appel garé",
    not _f2.is_alive())
egal("L'OUTIL N'A JAMAIS ÉTÉ EXÉCUTÉ — ni avant, ni après, ni en rattrapage",
     _reg2.appels, [])
cas("… et le cerveau a bien été interrompu", _co2.interruptions >= 1)

# ============================================================================
# G. LA REPRISE DE LA PAROLE, AUX TROIS MOMENTS (§ 9.3)
# ============================================================================
titre("G. Avant l'engagement, après l'engagement, après le premier son")

# -- G-1. Avant l'engagement : interrompue, sans trace ----------------------
_sons = []
_co3 = Connecteur([ct.Parole("je regarde"), ct.Parole("mardi est libre")])
_o3 = _monter(_co3, Registre(),
              dire=lambda flux: [_sons.append(t) for t in flux if t])
_o3.retenir()
_f3, _b3 = _tour_sur_fil(_o3, "le planning")
_co3.pas(2)
time.sleep(0.15)
egal("le modèle a écrit, et RIEN n'a été prononcé", _sons, [])
_o3.jeter_la_reponse("reprise avant l'engagement")
_f3.join(timeout=5.0)
egal("la réponse est interrompue sans qu'un son soit sorti", _sons, [])
cas("… et le cerveau a été coupé À L'INSTANT, pas à la phrase suivante : "
    "chaque jeton généré après la reprise est payé pour rien",
    _co3.interruptions >= 1)

# -- G-2. Après l'engagement mais avant le premier son ----------------------
# Même geste : personne n'a rien entendu. Mais un outil à EFFET déjà parti
# finit, et la suite le dit — c'est la seule différence des deux lignes du
# tableau du § 9.3.
_reg4 = Registre(["poste.ecrire"], effet=True)
_co4 = Connecteur([ct.AppelOutil("1", "poste.ecrire", {}), ct.Parole("fait")])
_o4 = _monter(_co4, _reg4)
_o4.retenir()
_f4, _b4 = _tour_sur_fil(_o4, "écris le courriel")
_o4.engager()                    # engagé AVANT que l'outil parte
_co4.pas(1)
cas("l'outil à effet est parti", _reg4.parti.wait(timeout=5.0))
egal("… et c'est bien lui", _reg4.appels, ["ecrire"])
_ok, _motif = _o4.interrompre_la_generation("reprise après l'engagement")
cas("on ne coupe PAS un tour dont un outil à effet est déjà parti",
    not _ok, detail=_motif)
cas("… et le motif nomme l'outil, pour que la suite puisse le dire au modèle",
    "poste.ecrire" in _motif, detail=_motif)
egal("… l'outil que l'orchestrateur tient est bien celui-là",
     _o4.outil_a_effet, "poste.ecrire")
_reg4.rendre.set()
_co4.tout_lacher()
_f4.join(timeout=5.0)
cas("… le tour finit normalement : un outil à effet va jusqu'au bout",
    not _f4.is_alive())

# -- G-3. Trois reprises dans la même phrase : jamais deux réponses ---------
_h = Horloge(0.0)
_g = an.Garde(horloge=_h, journal=MUET)
_envois = []
for _morceau in ("je voulais", "te demander", "pour mardi", "ou mercredi"):
    # LA BOUCLE DE LA FENÊTRE, en quatre lignes : on envoie si on peut, on
    # pose sinon. Rien d'autre ne décide.
    if _g.ouverte and _g.vide:
        _envois.append(_morceau)
        _g.fermer()
    else:
        _g.poser(_morceau)
egal("le premier morceau part tout de suite", _envois, ["je voulais"])
egal("… les trois suivants attendent la clôture, ensemble", _g.combien, 3)
_g.ouvrir()
_t, _ = _g.prendre()
egal("… et ils partent EN UN SEUL message : jamais deux réponses en vol, "
     "jamais trois tours pour un seul propos", _t,
     "te demander pour mardi ou mercredi")
cas("… et la file s'est refermée en partant", not _g.ouverte)

# ============================================================================
# H. LE CHRONOMÈTRE RESTE JUSTE (point 8 de la directive)
# ============================================================================
titre("H. t_envoi date le PREMIER envoi, et la ligne compte les suites")

for _c in ("suites", "reponses_interrompues"):
    cas(f"« {_c} » est un compteur déclaré", _c in rea.COMPTEURS)

_h = Horloge(0.0)
_tr = Trace()
_k = rea.Chronometre(trace=_tr, horloge=_h, journal=MUET)
_k.compter("envois_anticipes")
_k.envoi(anticipe=True)              # premier morceau : 1,0 s après le début
_h.avancer(1.5)
_k.compter("suites")
_k.compter("reponses_interrompues")
_k.envoi(anticipe=True)              # la suite
_h.avancer(1.2)
_k.compter("suites")
_k.compter("reponses_interrompues")
_k.envoi(anticipe=True)              # une autre
_k.premier_token()
_k.fini()
egal("une seule ligne pour un seul tour PARLÉ, quels que soient les morceaux "
     "envoyés — sinon chaque pause produirait une mesure, et la séance "
     "deviendrait illisible", len(_tr.lignes), 1)
_l = _tr.dernière
egal("t_envoi date le PREMIER envoi anticipé", _l.get("t_envoi"), 0)
egal("… le premier jeton se mesure depuis lui", _l.get("t_premier_token"),
     2700)
egal("… la ligne dit combien de suites sont parties", _l.get("suites"), 2)
egal("… et combien de réponses ont été jetées en route",
     _l.get("reponses_interrompues"), 2)

# -- H-2. Un envoi ORDINAIRE verse toujours la ligne précédente -------------
# Le tour découplé s'appuie dessus (« doublé ») et il ne doit pas changer.
_tr = Trace()
_k = rea.Chronometre(trace=_tr, horloge=Horloge(), journal=MUET)
_k.envoi()
_k.envoi()
egal("deux envois ORDINAIRES : le premier tour est versé sous « doublé », "
     "comme avant", len(_tr.lignes), 1)
egal("… et nommément", _tr.lignes[0][1].get("clos"), rea.CLOS_DOUBLE)

# ============================================================================
# I. LA CASE DÉCOCHÉE — à l'identique
# ============================================================================
titre("I. Décochée, c'est le comportement d'aujourd'hui")

_reg = Registre(["poste.lire"])
_co = Connecteur([ct.AppelOutil("1", "poste.lire", {}), ct.Parole("voilà")])
_sons = []
_o = _monter(_co, _reg,
             dire=lambda f: [_sons.append(t) for t in f if t])
cas("un orchestrateur neuf ne retient RIEN", not _o.retenue)
_f, _b = _tour_sur_fil(_o, "regarde")
_co.tout_lacher()
_f.join(timeout=5.0)
cas("le tour va au bout", not _f.is_alive())
egal("… l'outil s'exécute sans rien attendre", _reg.appels, ["lire"])
for _ in range(60):
    if _sons:
        break
    time.sleep(0.02)
egal("… et la réponse se prononce", _sons, ["voilà"])

# -- I-2. `engager` sur un tour non retenu ne fait rien ---------------------
_o.engager()
cas("engager une réponse qui n'était pas retenue ne casse rien",
    not _o.retenue)

# ============================================================================
# J. LA JONCTION, SUR L'ARBRE
# ============================================================================
# La seule section qui regarde le code et non le comportement, et elle est
# nommée comme telle. `Chaine._pause_reperee` vit sur le rappel de capture :
# jouer « la pause arrive → le morceau se transcrit → il part au modèle »
# demanderait un micro. Les deux moitiés sont éprouvées plus haut sur le
# comportement ; c'est le FIL entre elles qu'on vérifie ici.
titre("J. La jonction capture → morceau → modèle")


def _chemin(node):
    bouts = []
    while isinstance(node, ast.Attribute):
        bouts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        bouts.append(node.id)
    return ".".join(reversed(bouts))


def _appels_de(fichier, nom):
    """Les appels faits dans la fonction/méthode `nom`, en chemins pointés."""
    arbre = ast.parse(Path(fichier).read_text(encoding="utf-8"))
    for n in ast.walk(arbre):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and n.name == nom:
            return {_chemin(c.func) for c in ast.walk(n)
                    if isinstance(c, ast.Call)}
    return set()


_CH = "core/voix/chaine.py"
_p = _appels_de(_CH, "_pause_reperee")
cas("la pause repérée compte toujours, comme à l'étape 2",
    any("compter" in a for a in _p), detail=str(sorted(_p)))
cas("… et elle met le morceau EN FILE plutôt que de le transcrire sur place "
    "— le rappel vit dans la trame, et Whisper y prendrait des secondes",
    any(a.endswith("_segments.put") or a.endswith("put") for a in _p),
    detail=str(sorted(_p)))

_b = _appels_de(_CH, "_battre")
cas("le battement regarde si l'engagement est atteint — il est le seul "
    "endroit qui lise le silence hors du fil audio",
    any("engagement" in a for a in _b), detail=str(sorted(_b)))

# -- J-2. LE SEUIL D'ENGAGEMENT, éprouvé sur le COMPORTEMENT ----------------
# Une chaîne entière réclame les moteurs ; `_voir_l_engagement`, lui, ne lit
# que la configuration et deux drapeaux. On le monte donc comme `etape29_flux`
# monte un moteur sans poids : `object.__new__`, et on pose ce que le
# constructeur poserait. C'est du comportement, pas du texte dans la source.
from core.voix import chaine as ch                                # noqa: E402

_dits = []


def _chaine_nue(**reglages):
    c = ch.Chaine.__new__(ch.Chaine)
    valeurs = {"envoi_speculatif": True, "engagement_ms": 2000}
    valeurs.update(reglages)
    c.cfg = Config(**valeurs)
    c.journal = MUET
    c._sur_engagement = lambda: _dits.append("engagé")
    # Ce que le constructeur pose, et dont `_pause_reperee` a besoin.
    c._segments = queue.Queue()
    return c


_dits.clear()
_c = _chaine_nue()
cas("la chaîne sait dire si le mode est actif", _c.anticipe)
egal("… et à quel silence la réponse s'engage", _c.seuil_engagement_s, 2.0)
_c._pause_reperee(b"", 0, 10)            # un morceau part : il y a de quoi
_c._voir_l_engagement(1.9)
egal("à 1,9 s de silence, la réponse est encore RETENUE — rien n'est dit, "
     "rien n'est fait, et une reprise ne coûterait rien", _dits, [])
_c._voir_l_engagement(2.0)
egal("… à 2,0 s elle est ENGAGÉE", _dits, ["engagé"])
_c._voir_l_engagement(2.5)
_c._voir_l_engagement(9.0)
egal("… et une seule fois, pas vingt par seconde pendant tout le silence",
     _dits, ["engagé"])

_dits.clear()
_c = _chaine_nue()
_c._pause_reperee(b"", 0, 10)
_c.cfg.ecrire("core.envoi_speculatif", False)
_c._voir_l_engagement(9.0)
egal("case décochée : aucun engagement, quel que soit le silence — c'est le "
     "comportement d'aujourd'hui", _dits, [])

_dits.clear()
_c = _chaine_nue(engagement_ms=0)
_c._pause_reperee(b"", 0, 10)
_c._voir_l_engagement(9.0)
egal("seuil à zéro : la voix attend la confirmation du rassembleur, comme "
     "avant la case — zéro est une RÉPONSE, pas un engagement immédiat",
     _dits, [])


# -- J-3. LE DROIT DE S'ENGAGER NE S'OUVRE QU'AVEC UN MORCEAU ----------------
# LE DÉFAUT QUI A RENDU LA VOIX MUETTE, séance du 2026-12-15 23:30. Mesuré au
# journal : `t_premiere_phrase` et `t_premier_son` nuls sur TOUS les tours
# vocaux, et un outil refusé avec « la réponse n'a jamais été engagée ». Seule
# la phrase d'intro se prononçait — la seule qui ne soit pas retenue.
#
# La cause : `silence_s` vaut `inf` tant que personne n'a jamais parlé, et le
# battement tourne cinq fois par seconde dès le ▶. Le tout premier battement
# tirait donc l'engagement dans le vide, posait le drapeau « déjà dit », et le
# drapeau ne retombait qu'à une REPRISE de parole — qui n'arrive jamais sur une
# phrase dite d'un trait. Toutes les réponses retenues le restaient.
_dits.clear()
_c = _chaine_nue()
_c._voir_l_engagement(float("inf"))
egal("AU DÉMARRAGE, personne n'a parlé : un silence infini n'engage RIEN — il "
     "n'y a aucune réponse à engager", _dits, [])
cas("… parce que le droit de s'engager naît FERMÉ : il s'ouvre avec le "
    "premier morceau envoyé, pas avec le temps qui passe",
    _c._engagement_dit)
_c._pause_reperee(b"", 0, 10)
_c._voir_l_engagement(2.5)
egal("… un morceau parti, le seuil engage normalement", _dits, ["engagé"])

# Une phrase d'un seul tenant : UNE annonce, AUCUNE reprise. C'est le cas le
# plus courant, et c'est celui qui ne passait pas.
_dits.clear()
_c = _chaine_nue()
_c._voir_l_engagement(float("inf"))      # le ▶, avant toute parole
_dits.clear()                            # ce qui précède ne compte pas
_c._voir_l_engagement(0.5)               # on parle
_c._pause_reperee(b"", 0, 10)            # la pause de 1 s : le morceau part
_c._voir_l_engagement(2.1)               # 2 s de silence
egal("phrase dite d'un trait, sans la moindre reprise : la réponse S'ENGAGE — "
     "c'est le cas qui a rendu la voix muette", _dits, ["engagé"])

# -- J-4. LE SEUIL DÉJÀ FRANCHI QUAND LE MORCEAU ARRIVE ----------------------
# L'AUTRE FACE DU MÊME DÉFAUT. L'engagement est un ÉVÉNEMENT ; la retenue est
# un ÉTAT. Transcrire un morceau prend des dixièmes, parfois des secondes :
# quand le seuil tombe avant que le tour soit retenu, `engager()` ne trouve
# rien, et la retenue posée ensuite n'est plus jamais levée. La fenêtre doit
# donc LIRE l'état plutôt qu'attendre l'événement.
_c = _chaine_nue()
cas("la chaîne sait dire si le seuil d'engagement est DÉJÀ franchi",
    hasattr(_c, "engagement_atteint"))
if hasattr(_c, "engagement_atteint"):
    _c.ecouteur = type("E", (), {"silence_s": 0.5})()
    cas("… à 0,5 s de silence, non : la réponse se retient", 
        not _c.engagement_atteint)
    _c.ecouteur = type("E", (), {"silence_s": 2.4})()
    cas("… à 2,4 s, oui : un morceau qui arrive là part ENGAGÉ, sinon il "
        "attendrait un événement déjà passé", _c.engagement_atteint)
    _c2 = _chaine_nue(engagement_ms=0)
    _c2.ecouteur = type("E", (), {"silence_s": 9.0})()
    cas("… seuil à zéro : jamais franchi, la voix attend le rassembleur",
        not _c2.engagement_atteint)
    _c3 = _chaine_nue()
    _c3.ecouteur = type("E", (), {})()
    cas("… et un écouteur muet ne fait pas lever : le doute dit « retiens »",
        not _c3.engagement_atteint)

# La fenêtre lit cet état-là au moment où elle ouvre un tour retenu.
_SRC_F = Path("core/ui/fenetre.py")
cas("la fenêtre consulte l'état plutôt que d'attendre l'événement",
    any("engagement_atteint" in a
        for a in _appels_de(_SRC_F, "_soumettre")
        | {n for n in _SRC_F.read_text(encoding="utf-8").split()
           if "engagement_atteint" in n}),
    detail="`_soumettre` doit lire `chaine.engagement_atteint`")


class _CfgTordue:
    def lire(self, _cle, _defaut=None):
        raise RuntimeError("la configuration a mal tourné")


_dits.clear()
_c = _chaine_nue()
_c._pause_reperee(b"", 0, 10)
_c.cfg = _CfgTordue()
_c._voir_l_engagement(9.0)
egal("une configuration illisible ne lève pas et n'engage pas : le confort de "
     "réactivité ne coûte jamais la conversation", _dits, [])

_FE = "core/ui/fenetre.py"
_src_fe = Path(_FE).read_text(encoding="utf-8")
cas("la fenêtre reçoit les morceaux", "_morceau_entendu" in _src_fe)
cas("… et l'engagement", "_engagement" in _src_fe)

# ============================================================================
print()
if _echecs:
    print(f"❌ {len(_echecs)} échec(s) :")
    for t in _echecs:
        print(f"   • {t}")
    sys.exit(1)
print("Étape 36 : tout est vert.")
