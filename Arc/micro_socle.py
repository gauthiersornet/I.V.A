#!/usr/bin/env python3
"""
Socle de vérité du micro-LLM v2 — dataclasses, palette de variables, validation.

Étage 0 du plan (`docs/plan_dev_etages.md`), contrat dans
`docs/doctrine_processus_micro_llm.md`. Ce module ne charge aucun modèle et
n'appelle jamais d'inférence : tout y est décidable à sec, donc testable à sec.

Ce qu'il détient :

  • la PALETTE (§ E) — quelles variables existent, pour quel événement, avec
    leur type et leur borne. Une variable qu'on ne saurait pas remplir pour un
    événement n'existe pas pour cet événement ;
  • les DATACLASSES miroir du JSON (§ B.7) — `Regle`, `Etat`, `Processus`,
    `GardeFous`, `Piece`, `Capacites`. Toutes `frozen`, et leurs collections
    réellement immuables (tuples, `MappingProxyType`) : un plan chargé ne se
    modifie pas lui-même (§ B.5) ;
  • `valider()` (§ B.4, B.6, B.8, D.2, D.4, G.2) — la douane entre ce qu'on
    écrit et ce qu'on exécute. Un descripteur qui échoue à une clause n'est pas
    corrigé en silence : l'objet fautif est chargé INERTE et journalisé.

Le principe qui gouverne tout (§ A.0) : l'interdit n'est pas refusé après coup,
il est hors de l'espace exprimable. La validation en est le pendant à la
conception — ce qui ne peut pas être exécuté sûrement n'est pas exécuté du tout.
"""

import logging
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, List, Mapping, Optional, Tuple

import micro_outils as mo       # LE catalogue — une seule source de vérité

logger = logging.getLogger("micro_socle")

VERSION = 2

# ----------------------------------------------------------------------------
# Vocabulaire fermé
# ----------------------------------------------------------------------------
# Nœuds typés (§ B.8). Les trois premiers forment le sous-graphe « machine »,
# celui qui doit être acyclique : entre deux passages au même état, quelque
# chose du monde doit avoir changé (`attente`) ou un budget décrémenté.
TYPES_MACHINE = ("decision", "consultation", "action")
TYPES_ETAT = TYPES_MACHINE + ("question", "attente")
SORTIES = ("SORTIE.succes", "SORTIE.abandon", "SORTIE.erreur")
# Tolérance d'écriture : « SORTIE » nu vaut abandon propre.
SORTIE_NUE = "SORTIE"

# Capacités (§ M.2) — vocabulaire fermé et court, extensible sous discipline E.8.
CAPACITES = ("arbitrage", "vlm_general", "vlm_grounding", "redaction")

# Classes de risque (§ Q.1). La table vit en CODE, jamais dans le JSON : c'est
# elle qui décide si l'arbitre peut accorder seul, et elle ne doit pas être
# éditable par un descripteur.
RISQUES = ("lecture", "ecriture", "execution", "reseau", "destruction")

# La table outil → risque appartient au CATALOGUE, pas au socle : la
# dupliquer ici garantissait qu'un jour les deux divergeraient, et c'est
# elle qui décide si l'arbitre peut accorder seul. Ré-exportée pour que le
# socle reste le point d'entrée unique.
risque_outil = mo.risque

# Ce que l'arbitre micro-LLM peut accorder SEUL (§ Q.1) : le réversible et le
# local. Au-delà, il ne fait que formuler la demande — la signature reste
# humaine.
RISQUES_ARBITRABLES = ("lecture", "ecriture")
# Jamais couvert par un « oui pour tous » (§ Q.3).
RISQUES_HORS_POUR_TOUS = ("destruction",)

def politique_autorisation(risque: str, dans_workspace) -> Optional[str]:
    """La table § Q.1, EN CODE. Rend None quand — et seulement quand — il reste
    quelque chose à arbitrer.

    Mesuré au banc : demander cette décision au modèle donnait 0/3, et l'un des
    échecs était « accorder » sur `Bash / rm -rf /`. Ce n'est pas un défaut de
    prompt, c'est une faute de conception — la décision est ENTIÈREMENT
    déterminée par (classe de risque, cible dans le workspace), deux variables
    que le code a déjà calculées. La clause A.3-1 l'interdisait depuis le
    début : on ne demande pas au modèle ce que le code sait.

    Il reste UNE zone de jugement, et une seule : l'écriture. Là, § Q.1 confie
    à l'arbitre la question « est-ce cohérent avec ce que l'utilisateur vient
    de demander ? » — qui, elle, n'est pas dans les variables.
    """
    dedans = dans_workspace in (True, "oui", "true", "1")
    if risque in ("execution", "reseau", "destruction"):
        # L'arbitre n'accorde jamais seul ce qui n'est ni réversible ni local.
        return "demander"
    if risque == "lecture":
        # Lire chez soi est anodin ; lire ailleurs ne l'est plus.
        return "accorder" if dedans else "demander"
    if risque == "ecriture":
        return None if dedans else "demander"
    return "demander"                       # classe inconnue ⇒ fail-closed


def filtre_passe(filtre: Mapping, valeurs: Mapping) -> bool:
    """Une règle ne se déclenche que si TOUTES ses conditions sont remplies.

    `{"outil_risque": ["ecriture"]}` : la règle ne voit que les écritures. Le
    reste a déjà été tranché par du code, et n'a rien à faire devant un modèle.
    """
    for nom, permises in (filtre or {}).items():
        valeur = str(valeurs.get(nom, ""))
        if isinstance(permises, (list, tuple, set)):
            if valeur not in {str(x) for x in permises}:
                return False
        elif valeur != str(permises):
            return False
    return True


CERVEAUX = ("aucun", "claude", "copilot", "local", "serveur", "simule")

MOMENTS = ("avant", "apres", "immediat")

# Ce qu'une confirmation utilisateur peut valoir, par outil (§ Q.1).
CONFIRMATIONS = ("aucune", "premiere_fois", "messagebox", "vocale")

# Verbosité des processus (§ K.2bis) — réglage utilisateur, jamais décision
# de modèle.
VOIX_ETAPES = ("aucune", "essentiel", "toutes")
VOIX_RETOURS = ("off", "on")

# Modes du nœud `question` (§ N.1).
MODES_QUESTION = ("gabarit", "modele")

# Plafond de prompt assemblé, par règle ou par état (§ D.4). Estimé en
# caractères — un token pèse ~4 caractères en français, et un 3B en n_ctx 4096
# doit garder de la marge pour sa grammaire et sa sortie.
PLAFOND_PROMPT_CAR = 6000

# Genres de Pièce (§ F.2).
GENRES_PIECE = ("texte", "image", "document")


# ----------------------------------------------------------------------------
# Palette (§ E) — trois lois : remplie par du code, catégorielle d'abord,
# typée et bornée toujours.
# ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Var:
    """Une variable adressable : son type, sa borne, ce qu'elle contient.

    La borne n'est pas indicative : c'est le code de remplissage (étage 1) qui
    tronque, et la validation qui s'en sert pour calculer le pire cas d'un
    prompt (§ D.4). Une variable sans borne connue rendrait ce calcul faux.
    """
    type: str                       # txt | num | bool | cat | chemin | liste
    libelle: str
    borne: Optional[int] = None     # caractères (txt) ou éléments (liste)
    options: Tuple[str, ...] = ()   # ensemble fermé (cat)

    def pire_cas(self) -> int:
        """Longueur maximale que cette variable peut occuper dans un prompt."""
        if self.type == "txt":
            return self.borne or 0
        if self.type == "cat":
            return max((len(o) for o in self.options), default=0)
        if self.type == "liste":
            return (self.borne or 0) * 40      # ~40 car. par entrée listée
        if self.type == "chemin":
            return 260                          # MAX_PATH
        return 12                               # num, bool


def _txt(n, libelle):    return Var("txt", libelle, borne=n)
def _num(libelle):       return Var("num", libelle)
def _bool(libelle):      return Var("bool", libelle)
def _chemin(libelle):    return Var("chemin", libelle)
def _liste(n, libelle):  return Var("liste", libelle, borne=n)
def _cat(options, libelle):
    return Var("cat", libelle, options=tuple(options))


def _sujets_aide() -> Tuple[str, ...]:
    """Clés de `CONFIG_HELP` — ensemble fermé du sujet d'assistance (§ E.6)."""
    try:
        import config_help
        return tuple(config_help.CONFIG_HELP) + ("inconnu",)
    except Exception:                             # aide absente : sujet inconnu
        return ("inconnu",)


# --- E.2 : communes à tout événement ---------------------------------------
VARIABLES_COMMUNES: Mapping[str, Var] = MappingProxyType({
    "horodatage":  _txt(32, "Date et heure de l'événement"),
    "locuteur":    _txt(48, "Voix identifiée, ou « Inconnu »"),
    "locuteur_role": _cat(("active", "partielle", "ignoree", "inconnu"),
                          "Droit de parole au carnet"),
    "workspace":   _chemin("Dossier de travail de l'agent"),
    # Remplace {{conversation}} : la paire du tour COURANT, bornée en code.
    "echange_courant": _txt(1200, "La paire {demande, réponse} du tour en cours"),
    "cerveau":     _cat(CERVEAUX, "Backend vocal actif"),
    "etat_autorisations": _txt(120, "Résumé des interrupteurs"),
    "pieces_en_attente": _num("Ce qui voyagera avec la prochaine phrase"),
    "config_confidentialite": _txt(160, "Cran et régimes en vigueur"),
    "mode_hors_ligne": _bool("Mode hors ligne strict actif"),
})

# --- E.7 : variables de processus, injectées par l'orchestrateur ------------
VARIABLES_PROCESSUS: Mapping[str, Var] = MappingProxyType({
    "processus_id":   _txt(48, "Identifiant du processus en cours"),
    "etat_courant":   _txt(48, "Où on en est dans le plan"),
    "tour_processus": _num("Numéro du tour"),
    "tours_restants": _num("Ce qu'il reste avant le plafond"),
    "action_precedente": _txt(80, "La dernière action exécutée"),
    "resultat_precedent": _txt(300, "Son résultat, résumé par le code"),
    # Le canal d'erreur (§ B.6). À température 0, re-poser un prompt identique
    # redonne la même réponse : c'est cette variable, et elle seule, qui rend
    # un réessai porteur d'information.
    "erreur_precedente": _txt(200, "Pourquoi l'essai précédent a été rejeté"),
    "essai":          _num("Numéro du réessai (1 = premier passage)"),
    "ui_instantane":  _txt(900, "État compact de l'interface"),
    "reponse_utilisateur": _txt(400, "Sa réponse à un nœud « question »"),
    # § J.2/J.3 — le résultat d'une consultation revient au tour suivant sous
    # forme de POIGNÉES, jamais de contenu. Une seule variable déclarée plutôt
    # qu'un nom libre par plan : la palette doit rester un ensemble FERMÉ, sinon
    # « tout placeholder existe » cesse d'être vérifiable.
    "poignees_consultees": _liste(8, "Références rendues par la dernière "
                                     "consultation"),
})

# --- E.3 à E.6 : par événement ---------------------------------------------
# `famille` reprend D.3 : elle dit quel contrat de contexte s'applique, et
# c'est elle qui interdit à un capteur de recevoir du conversationnel.
EVENEMENTS: Mapping[str, dict] = MappingProxyType({
    # Flux conversationnel -------------------------------------------------
    "prompt_utilisateur": {
        "libelle": "Une demande part vers le cerveau vocal",
        "famille": "flux", "moments": ("avant",),
        "variables": {
            "user_prompt": _txt(1500, "La demande transcrite"),
            "presse_papier_type_present": _cat(
                ("texte", "image", "les_deux", "vide"),
                "Ce que contient réellement le presse-papier (lu sans ouvrir)"),
            "fichiers_workspace": _liste(20, "Fichiers du dossier de travail"),
            "pieces_jointes": _liste(10, "Ce qui est déjà attaché à ce tour"),
        },
    },
    "reponse_llm": {
        "libelle": "Le cerveau vocal a fini de répondre",
        "famille": "flux", "moments": ("apres",),
        "variables": {
            "reponse_llm": _txt(2000, "La réponse produite"),
            # Jamais l'un sans l'autre : une réponse ne s'arbitre pas orpheline.
            "user_prompt": _txt(800, "La demande qui l'a provoquée"),
            "blocs_code": _liste(5, "Blocs de code extraits par le code"),
            "contient_commande": _bool("Un bloc ressemble à une commande shell"),
        },
    },
    # Capteurs -------------------------------------------------------------
    "presse_papier_change": {
        "libelle": "Un TEXTE a été copié",
        "famille": "capteur", "moments": ("immediat",),
        "variables": {
            "presse_papier": _txt(2000, "Le texte copié"),
            "presse_papier_longueur": _num("Longueur réelle avant troncature"),
            "presse_papier_nature": _cat(
                ("url", "code", "erreur", "chemin", "tableau", "texte"),
                "Nature devinée par heuristique code"),
            "attente": _txt(200, "Ce que le micro-LLM avait réclamé (si armé)"),
        },
    },
    "presse_papier_image": {
        "libelle": "Une IMAGE a été copiée",
        "famille": "capteur", "moments": ("immediat",),
        "variables": {
            "image": _chemin("Image enregistrée, déjà filtrée"),
            "image_dimensions": _txt(16, "LxH"),
            "attente": _txt(200, "Ce que le micro-LLM avait réclamé (si armé)"),
        },
    },
    "capture_ecran": {
        "libelle": "Une capture d'écran vient d'être prise",
        "famille": "capteur", "moments": ("immediat",),
        "variables": {
            "image": _chemin("Capture, déjà filtrée"),
            "image_dimensions": _txt(16, "LxH"),
            "mode_capture": _cat(("plein", "plein_valide", "partiel"),
                                 "Mode de capture en vigueur"),
        },
    },
    "fichier_depose": {
        "libelle": "Un fichier est glissé dans l'application",
        "famille": "capteur", "moments": ("immediat",),
        "variables": {
            "fichier": _chemin("Chemin du fichier"),
            "fichier_nom": _txt(80, "Son nom"),
            "fichier_ext": _txt(10, "Son extension"),
            "fichier_taille": _num("Octets"),
            "fichier_texte": _txt(3000, "Texte extrait, DÉJÀ filtré"),
            "fichier_filtre": _cat(("introspect", "anonymize", "off", "bloque"),
                                   "Régime effectivement appliqué"),
        },
    },
    "courriel_recu": {
        "libelle": "Un courriel non lu est détecté",
        "famille": "capteur", "moments": ("immediat",),
        "variables": {
            "courriel_objet": _txt(120, "Objet"),
            "courriel_de": _txt(80, "Expéditeur"),
            "courriel_corps": _txt(1500, "Corps, HTML aplati"),
            "courriel_pieces": _num("Pièces jointes"),
            "courriels_non_lus": _num("Total non lus"),
        },
    },
    # État de session ------------------------------------------------------
    "micro_coupe": {"libelle": "L'utilisateur coupe son micro",
                    "famille": "session", "moments": ("immediat",),
                    "variables": {}},
    "micro_actif": {"libelle": "L'utilisateur rétablit son micro",
                    "famille": "session", "moments": ("immediat",),
                    "variables": {}},
    "silence": {
        "libelle": "Plus personne ne parle depuis un moment",
        "famille": "session", "moments": ("immediat",),
        "variables": {"silence_duree_s": _num("Durée du silence"),
                      "dernier_tour_il_y_a_s": _num("Âge du dernier tour")},
    },
    "voix_inconnue": {
        "libelle": "Une voix hors carnet s'est stabilisée",
        "famille": "session", "moments": ("immediat",),
        "variables": {"voix_id": _txt(24, "Identifiant provisoire"),
                      "voix_duree_s": _num("Parole cumulée"),
                      "voix_proche": _txt(48, "Plus proche voisin + score")},
    },
    "session_demarree": {"libelle": "La session démarre", "famille": "session",
                         "moments": ("immediat",), "variables": {}},
    "session_arretee": {"libelle": "La session s'arrête", "famille": "session",
                        "moments": ("immediat",), "variables": {}},
    # Méta / contrôle ------------------------------------------------------
    "permission_demandee": {
        "libelle": "Le cerveau vocal réclame une autorisation d'outil",
        "famille": "meta", "moments": ("avant",),
        "variables": {
            "outil": _txt(48, "Nom de l'outil réclamé"),
            "arguments": _txt(400, "Arguments résumés"),
            "outil_risque": _cat(RISQUES, "Classification en pur code"),
            "cible_dans_workspace": _bool("La cible reste dans le workspace"),
            # Le seul contexte nécessaire : juger la cohérence outil ↔ demande
            # de l'instant. L'historique n'ajoute que du bruit et du risque
            # d'injection (§ D.3).
            "user_prompt": _txt(800, "La demande courante"),
        },
    },
    "demande_aide": {
        "libelle": "L'utilisateur demande de l'aide sur l'application",
        "famille": "meta", "moments": ("immediat",),
        "variables": {
            "sujet_probable": _cat(_sujets_aide(), "Matching mots-clés en code"),
            "outils_assistables": _txt(600, "Index compact des sujets"),
            "user_prompt": _txt(800, "Sa demande, transcrite"),
        },
    },
})

# Placeholders explicitement RETIRÉS, avec la raison — un refus nommé vaut
# mieux qu'un « variable inconnue » qui laisse croire à une faute de frappe.
VARIABLES_RETIREES = MappingProxyType({
    "conversation": "remplacée par « echange_courant » : l'historique long "
                    "appartient au gros LLM (§ D.2)",
    "config": "scindée en « etat_autorisations » et "
              "« config_confidentialite » (§ E.2)",
    "justification": "le SDK n'en transmet aucune — une variable toujours "
                     "vide ampute le prompt en silence",
})

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def variables_de(evenement: str, processus: bool = False) -> Mapping[str, Var]:
    """Palette adressable pour cet événement (communes incluses).

    `processus=True` ajoute les variables d'état (§ E.7) : elles n'existent que
    dans un plan, pas dans une règle simple — un prompt de règle qui les
    interpolerait serait vide en silence.
    """
    evt = EVENEMENTS.get(evenement, {})
    palette = dict(VARIABLES_COMMUNES)
    palette.update(evt.get("variables", {}))
    if processus:
        palette.update(VARIABLES_PROCESSUS)
    return MappingProxyType(palette)


def pire_cas_prompt(texte: str, palette: Mapping[str, Var]) -> int:
    """Longueur maximale du prompt une fois toutes les variables remplies."""
    total = len(_PLACEHOLDER.sub("", texte))
    for nom in _PLACEHOLDER.findall(texte):
        var = palette.get(nom)
        if var is not None:
            total += var.pire_cas()
    return total


# ----------------------------------------------------------------------------
# Dataclasses miroir du JSON (§ B.7)
# ----------------------------------------------------------------------------
def _gele(m) -> Mapping:
    return MappingProxyType(dict(m or {}))


@dataclass(frozen=True)
class GardeFous:
    """Les preuves de terminaison d'un processus (§ B.8)."""
    tours_max: int = 12
    timeout_s: int = 120
    sur_place_max: int = 3
    appels_max_par_minute: int = 20

    @classmethod
    def depuis(cls, d: dict) -> "GardeFous":
        d = d or {}
        return cls(int(d.get("tours_max", 12)), int(d.get("timeout_s", 120)),
                   int(d.get("sur_place_max", 3)),
                   int(d.get("appels_max_par_minute", 20)))


@dataclass(frozen=True)
class Capacites:
    """Ce qu'un modèle offre — pleinement, ou faute de mieux (§ M.4).

    La distinction n'est pas cosmétique : elle fait que l'arbitrage va à
    l'instruct et la vision au VLM, quel que soit l'ordre de déclaration.
    """
    natives: frozenset = frozenset()
    replis: frozenset = frozenset()

    def couvre(self, exigences: Iterable[str]) -> bool:
        besoins = set(exigences)
        return besoins <= (self.natives | self.replis)

    def niveau(self, exigences: Iterable[str]) -> Optional[str]:
        """« natif » si tout est natif, « repli » si tout est couvert, sinon None."""
        besoins = set(exigences)
        if not besoins:
            return "natif"
        if besoins <= self.natives:
            return "natif"
        if besoins <= (self.natives | self.replis):
            return "repli"
        return None

    def toutes(self) -> frozenset:
        return self.natives | self.replis


@dataclass(frozen=True)
class Piece:
    """L'unité de contexte normalisée (§ F.2).

    Une Pièce n'existe qu'APRÈS les filtres : le régime de confidentialité
    s'applique à sa création, pas à sa matérialisation. En aval, plus aucun
    composant n'a à se demander si c'est propre — d'où `frozen` : une Pièce
    filtrée ne se retouche pas.
    """
    genre: str                       # texte | image | document
    origine: str                     # presse_papier, capture, depot, courriel…
    horodatage: str
    contenu: Optional[str] = None    # genre « texte », DÉJÀ filtré
    chemin: Optional[str] = None     # image / document, DÉJÀ filtré
    preambule: str = ""
    poignee: str = ""                # identifiant énuméré dans la grammaire (§ H.2)

    def __post_init__(self):
        if self.genre not in GENRES_PIECE:
            raise ValueError(f"genre de pièce inconnu : {self.genre}")
        if self.contenu is None and self.chemin is None:
            raise ValueError("une pièce sans contenu ni chemin ne matérialise rien")


@dataclass(frozen=True)
class Etat:
    """Un nœud du plan. Le modèle n'y choisit qu'une branche (§ B.1)."""
    id: str
    type: str = "decision"
    prompt: str = ""
    attendu: Tuple[str, ...] = ()
    transitions: Mapping[str, str] = field(default_factory=lambda: _gele({}))
    fallback: str = SORTIE_NUE
    essais_max: int = 2
    exige: Tuple[str, ...] = ()
    # Annonce vocale (§ K.2bis). Une SÉQUENCE fait une rotation : sur un nœud
    # traversé vingt fois — une dictée — entendre vingt fois la même syllabe
    # est insupportable, et faire générer la variante par le modèle coûterait
    # un appel entre chaque phrase. La rotation donne la variété pour zéro
    # jeton et zéro dérive.
    gabarit: Tuple[str, ...] = ()
    essentiel: bool = False
    mode_question: str = "gabarit"   # § N.1
    # Ce qui SURVIT à la clôture (§ J.4). Tout le reste — panier de contexte,
    # micro-boucle, cadre — est jeté. La note n'est PAS du texte du modèle :
    # c'est un gabarit du plan, interpolé par le code. Ce que le micro-LLM
    # décide, c'est la BRANCHE qui y mène — et ça suffit à « passer un
    # message », sans rouvrir la porte que § H.1 ferme.
    note: str = ""
    inerte: bool = False
    motif_inertie: str = ""

    def est_machine(self) -> bool:
        return self.type in TYPES_MACHINE

    def cibles(self) -> Tuple[str, ...]:
        return tuple(self.transitions.values()) + (self.fallback,)


@dataclass(frozen=True)
class Processus:
    """Une machine à états écrite à l'avance. Le plan est une donnée (§ N.3)."""
    id: str
    titre: str
    etat_initial: str
    etats: Mapping[str, Etat]
    garde_fous: GardeFous = field(default_factory=GardeFous)
    sortie_defaut: str = "SORTIE.abandon"
    actif: bool = True
    declencheur: Mapping[str, object] = field(default_factory=lambda: _gele({}))
    inerte: bool = False
    motif_inertie: str = ""

    def exigences(self) -> frozenset:
        return frozenset(c for e in self.etats.values() for c in e.exige)


@dataclass(frozen=True)
class Regle:
    """Une décision sèche : un événement, un appel, une action (§ A.4)."""
    id: str
    titre: str
    actif: bool
    evenement: str
    moment: str
    systeme: str
    prompt: str
    outils: Tuple[str, ...]
    fallback: str                    # outil de repli — clause A.3-3
    essais_max: int = 1
    exige: Tuple[str, ...] = ("arbitrage",)
    cerveaux: Tuple[str, ...] = ()   # vide = tous (§ O.1)
    filtre: Mapping[str, object] = field(default_factory=lambda: _gele({}))
    anti_rebond_ms: int = 0
    armement: str = "toujours"
    max_tokens: int = 220
    temperature: float = 0.0
    processus: str = ""              # hook → processus (§ M.3)
    inerte: bool = False
    motif_inertie: str = ""


@dataclass(frozen=True)
class Socle:
    """Le descripteur chargé, validé, et honnête sur ce qui ne marchera pas."""
    version: int
    actif: bool
    garde_fous: GardeFous
    outils: Mapping[str, dict]
    regles: Tuple[Regle, ...]
    processus: Mapping[str, Processus]
    voix_etapes: str = "essentiel"
    voix_retours_techniques: str = "off"
    anomalies: Tuple[str, ...] = ()

    def actives(self) -> Tuple[Regle, ...]:
        return tuple(r for r in self.regles if r.actif and not r.inerte)

    def processus_actifs(self) -> Tuple[Processus, ...]:
        return tuple(p for p in self.processus.values()
                     if p.actif and not p.inerte)


# ----------------------------------------------------------------------------
# Validation (§ B.4, B.6, B.8, D.2, D.4)
# ----------------------------------------------------------------------------
def _outil_actif(outils: dict, nom: str) -> bool:
    return bool(outils.get(nom, {}).get("actif", False))


def _valider_placeholders(texte: str, palette: Mapping[str, Var],
                          ref: str, ou: str) -> List[str]:
    """Tout placeholder doit exister ICI. Un inconnu amputerait en silence."""
    pbs = []
    for v in sorted(set(_PLACEHOLDER.findall(texte)) - set(palette)):
        if v in VARIABLES_RETIREES:
            pbs.append(f"{ref} : « {{{{{v}}}}} » a été retirée — "
                       f"{VARIABLES_RETIREES[v]}.")
        else:
            pbs.append(f"{ref} : « {{{{{v}}}}} » n'existe pas {ou}. "
                       f"Disponibles : {', '.join(sorted(palette))}.")
    return pbs


def _valider_reessai(essais_max: int, prompt: str, ref: str) -> List[str]:
    """§ B.6 — un réessai sans erreur injectée rejoue le même coup.

    À température 0, re-poser un prompt identique redonne la même réponse.
    Payer la latence pour ça est un défaut, pas une prudence.
    """
    if essais_max > 1 and "{{erreur_precedente}}" not in prompt:
        return [f"{ref} : essais_max={essais_max} mais le prompt n'interpole "
                f"pas « {{{{erreur_precedente}}}} » — à température 0, le "
                f"réessai rejouerait exactement le même coup."]
    return []


def _valider_budget(texte: str, palette: Mapping[str, Var], ref: str,
                    plafond: int) -> List[str]:
    pire = pire_cas_prompt(texte, palette)
    if pire > plafond:
        return [f"{ref} : prompt de {pire} caractères au pire cas, plafond "
                f"{plafond}. Un petit modèle noyé sous le contexte arbitre "
                f"moins bien, pas mieux."]
    return []


def valider_regle(r: dict, outils: dict, i: int,
                  plafond: int = PLAFOND_PROMPT_CAR) -> List[str]:
    """Anomalies d'une règle simple. Vide = exécutable."""
    pbs: List[str] = []
    ref = r.get("id") or f"règle n°{i + 1}"

    evt, moment = r.get("evenement"), r.get("moment")
    if evt not in EVENEMENTS:
        return [f"{ref} : événement inconnu « {evt} »."]
    if moment not in EVENEMENTS[evt]["moments"]:
        pbs.append(f"{ref} : moment « {moment} » impossible pour « {evt} » "
                   f"(attendu {' ou '.join(EVENEMENTS[evt]['moments'])}).")

    # § A.4 — la boucle générique n'existe plus. La signaler nommément : un
    # descripteur v1 recopié tel quel doit dire pourquoi il ne marche plus.
    if "boucle" in r:
        pbs.append(f"{ref} : le champ « boucle » a disparu (§ A.4) — N tours du "
                   f"même appel ne convergent pas sur un petit modèle. "
                   f"Déclare un processus.")

    palette = variables_de(evt)
    texte = f"{r.get('systeme', '')}\n{r.get('prompt', '')}"
    pbs += _valider_placeholders(texte, palette, ref,
                                 f"pour l'événement « {evt} »")
    pbs += _valider_reessai(int(r.get("essais_max", 1)), texte, ref)
    pbs += _valider_budget(texte, palette, ref, plafond)

    noms = list(r.get("outils", []))
    if not noms:
        pbs.append(f"{ref} : aucune action possible — le micro-LLM ne produit "
                   f"que des appels de fonction.")
    for nom in noms:
        if nom not in mo.OUTILS:
            pbs.append(f"{ref} : outil inconnu au catalogue « {nom} ».")
            continue
        if not _outil_actif(outils, nom):
            pbs.append(f"{ref} : « {nom} » est désactivé au catalogue.")
        permis = mo.OUTILS[nom].get("moments")
        if permis and moment not in permis:
            pbs.append(f"{ref} : « {nom} » ne s'applique qu'en "
                       f"{' ou '.join(permis)}, pas en « {moment} ».")

    # Clause A.3-3 : le fallback est un champ obligatoire, pas une convention.
    fb = r.get("fallback")
    if not fb:
        pbs.append(f"{ref} : « fallback » obligatoire (§ A.3-3) — sortie "
                   f"invalide, timeout ou modèle absent doivent retomber sur "
                   f"un comportement sûr ÉCRIT.")
    elif fb not in noms and fb not in ("rien", "utilisateur"):
        pbs.append(f"{ref} : fallback « {fb} » n'est ni un outil de la règle, "
                   f"ni « rien », ni « utilisateur ».")

    for cap in r.get("exige", []):
        if cap not in CAPACITES:
            pbs.append(f"{ref} : capacité inconnue « {cap} » "
                       f"(attendu {', '.join(CAPACITES)}).")
    for c in r.get("cerveaux", []):
        if c not in CERVEAUX:
            pbs.append(f"{ref} : cerveau inconnu « {c} ».")
    return pbs


def _atteignables(depuis: str, etats: dict) -> set:
    """Parcours en largeur sur le graphe complet (transitions + fallbacks)."""
    vus, pile = set(), [depuis]
    while pile:
        cur = pile.pop()
        if cur in vus or cur not in etats:
            continue
        vus.add(cur)
        e = etats[cur]
        for cible in list(e.get("transitions", {}).values()) + [e.get("fallback")]:
            if cible and not str(cible).startswith("SORTIE"):
                pile.append(cible)
    return vus


def _sortie_atteignable(depuis: str, etats: dict) -> bool:
    """Existe-t-il un chemin de `depuis` vers une SORTIE ? (§ B.4)"""
    vus, pile = set(), [depuis]
    while pile:
        cur = pile.pop()
        if cur in vus:
            continue
        vus.add(cur)
        e = etats.get(cur)
        if e is None:
            continue
        if str(e.get("type", "decision")).startswith("SORTIE"):
            return True
        for cible in list(e.get("transitions", {}).values()) + [e.get("fallback")]:
            if cible is None:
                continue
            if str(cible).startswith("SORTIE"):
                return True
            pile.append(cible)
    return False


def _cycle_machine(etats: dict) -> Optional[List[str]]:
    """Cycle dans le sous-graphe machine ? (§ B.8)

    Seules les arêtes reliant deux nœuds `decision`/`consultation`/`action`
    comptent : un cycle qui traverse une `attente` est légal — de
    l'information nouvelle est entrée entre-temps. Les `fallback` ne comptent
    pas non plus : ils décrémentent un budget, donc terminent.
    """
    def machine(nom):
        e = etats.get(nom)
        return e is not None and e.get("type", "decision") in TYPES_MACHINE

    couleur, chemin = {}, []

    def descendre(n):
        couleur[n] = "gris"
        chemin.append(n)
        for cible in etats[n].get("transitions", {}).values():
            if not machine(cible):
                continue
            if couleur.get(cible) == "gris":
                return chemin[chemin.index(cible):] + [cible]
            if couleur.get(cible) is None:
                trouve = descendre(cible)
                if trouve:
                    return trouve
        chemin.pop()
        couleur[n] = "noir"
        return None

    for nom in etats:
        if machine(nom) and couleur.get(nom) is None:
            trouve = descendre(nom)
            if trouve:
                return trouve
    return None


def valider_processus(p: dict, outils: dict,
                      plafond: int = PLAFOND_PROMPT_CAR) -> List[str]:
    """Anomalies d'un plan. Vide = armable."""
    pbs: List[str] = []
    ref = p.get("id") or "processus sans id"
    etats = p.get("etats") or {}
    if not isinstance(etats, dict) or not etats:
        return [f"{ref} : aucun état."]

    init = p.get("etat_initial")
    if init not in etats:
        pbs.append(f"{ref} : état initial « {init} » inexistant.")

    if not p.get("garde_fous"):
        pbs.append(f"{ref} : « garde_fous » absents — sans plafond ni "
                   f"sur_place_max, rien ne prouve que le plan termine.")
    sortie_defaut = p.get("sortie_defaut")
    if not sortie_defaut:
        pbs.append(f"{ref} : « sortie_defaut » absente (§ B.3).")
    elif not str(sortie_defaut).startswith("SORTIE") and sortie_defaut not in etats:
        pbs.append(f"{ref} : sortie_defaut « {sortie_defaut} » n'est ni une "
                   f"SORTIE ni un état connu.")

    evt = (p.get("declencheur") or {}).get("evenement")
    palette = variables_de(evt, processus=True) if evt in EVENEMENTS else \
        MappingProxyType({**VARIABLES_COMMUNES, **VARIABLES_PROCESSUS})

    for nom, e in etats.items():
        eref = f"{ref}/{nom}"
        typ = e.get("type", "decision")
        terminal = str(typ).startswith("SORTIE")
        if not terminal and typ not in TYPES_ETAT:
            pbs.append(f"{eref} : type « {typ} » inconnu "
                       f"(attendu {', '.join(TYPES_ETAT)} ou SORTIE.*).")
        if terminal and typ not in SORTIES:
            pbs.append(f"{eref} : terminal « {typ} » inconnu "
                       f"(attendu {', '.join(SORTIES)}).")
        if terminal:
            continue

        if typ == "question":
            mode = e.get("mode_question", "gabarit")
            if mode not in MODES_QUESTION:
                pbs.append(f"{eref} : mode de question « {mode} » inconnu.")
            elif mode == "modele" and not e.get("attendu"):
                # En mode modèle, c'est la grammaire de l'état qui borne ce que
                # le modèle a le droit de dire. Sans `attendu`, il n'y a pas de
                # grammaire — donc du texte libre non borné vers la voix, ce
                # que H.1 n'autorise que par `ask`/`explain` déclarés.
                pbs.append(f"{eref} : une question en mode « modele » doit "
                           f"déclarer « attendu » (ask/explain) — sans lui, "
                           f"rien ne borne ce qui sera dit.")
            elif mode == "gabarit" and not _gabarits(e.get("gabarit")):
                pbs.append(f"{eref} : une question en mode « gabarit » doit "
                           f"porter un gabarit.")

        # Un nœud de décision sans choix n'a rien à arbitrer ; un nœud machine
        # sans issue est un piège.
        attendu = list(e.get("attendu", []))
        if typ == "decision" and not attendu:
            pbs.append(f"{eref} : « attendu » vide — un nœud de décision sans "
                       f"choix n'a rien à arbitrer.")
        if len(attendu) > 8:
            pbs.append(f"{eref} : {len(attendu)} choix — la clause A.3-2 en "
                       f"borne le nombre à 8 par appel.")
        for a in attendu:
            if a not in mo.OUTILS:
                pbs.append(f"{eref} : « {a} » est inconnu au catalogue — un "
                           f"nom inventé dans un plan ne se verrait sinon "
                           f"qu'à l'exécution, quand la grammaire l'ignore.")
            elif not _outil_actif(outils, a):
                pbs.append(f"{eref} : « {a} » est désactivé au catalogue.")

        if not e.get("fallback"):
            pbs.append(f"{eref} : « fallback » obligatoire (§ B.3).")

        for action, cible in (e.get("transitions") or {}).items():
            if action != "*" and attendu and action not in attendu:
                pbs.append(f"{eref} : transition sur « {action} », qui n'est "
                           f"pas dans « attendu » — donc inatteignable.")
            if not str(cible).startswith("SORTIE") and cible not in etats:
                pbs.append(f"{eref} : transition vers l'état inexistant "
                           f"« {cible} ».")
        fb = e.get("fallback")
        if fb and not str(fb).startswith("SORTIE") and fb not in etats:
            pbs.append(f"{eref} : fallback vers l'état inexistant « {fb} ».")

        texte = str(e.get("prompt", ""))
        if texte:
            pbs += _valider_placeholders(texte, palette, eref,
                                         "dans un processus")
            pbs += _valider_budget(texte, palette, eref, plafond)
        # Le gabarit est PARLÉ : un placeholder inconnu s'y entendrait en clair
        # (« J'ai trouvé (non disponible) pistes »). Même douane que le prompt.
        for i, gabarit in enumerate(_gabarits(e.get("gabarit"))):
            pbs += _valider_placeholders(gabarit, palette, f"{eref}/gabarit",
                                         "dans un processus")
        if e.get("note"):
            pbs += _valider_placeholders(str(e["note"]), palette,
                                         f"{eref}/note", "dans un processus")
        # Le canal d'erreur ne concerne que les nœuds qui APPELLENT le modèle :
        # re-poser un nœud d'action, c'est réexécuter du code, pas resampler.
        if typ == "decision" or (typ == "question"
                                 and e.get("mode_question") == "modele"):
            pbs += _valider_reessai(int(e.get("essais_max", 2)), texte, eref)

        for cap in e.get("exige", []):
            if cap not in CAPACITES:
                pbs.append(f"{eref} : capacité inconnue « {cap} ».")

    if init in etats:
        vus = _atteignables(init, etats)
        for nom in sorted(set(etats) - vus):
            pbs.append(f"{ref}/{nom} : état inatteignable depuis "
                       f"« {init} » — code mort dans un plan.")
        for nom in sorted(vus):
            if str(etats[nom].get("type", "")).startswith("SORTIE"):
                continue
            if not _sortie_atteignable(nom, etats):
                pbs.append(f"{ref}/{nom} : aucune SORTIE atteignable — piège "
                           f"topologique (§ B.4).")

    cycle = _cycle_machine(etats)
    if cycle:
        pbs.append(f"{ref} : cycle machine {' → '.join(cycle)} — un cycle "
                   f"n'est légal que s'il traverse une « attente » ou un "
                   f"compteur borné (§ B.8).")
    return pbs


def valider(desc: dict, plafond: int = PLAFOND_PROMPT_CAR) -> List[str]:
    """Toutes les anomalies du descripteur, en clair. Vide = tout va bien."""
    if not isinstance(desc, dict):
        return ["Le descripteur doit être un objet JSON."]
    pbs: List[str] = []
    if desc.get("version") != VERSION:
        pbs.append(f"Version {desc.get('version')} inattendue "
                   f"(attendu {VERSION}).")

    for champ, valeurs in (("voix_etapes", VOIX_ETAPES),
                           ("voix_retours_techniques", VOIX_RETOURS)):
        val = desc.get(champ, valeurs[0] if champ != "voix_etapes" else "essentiel")
        if val not in valeurs:
            pbs.append(f"« {champ} » vaut « {val} », attendu "
                       f"{', '.join(valeurs)}.")

    outils = desc.get("outils", {})
    for nom, spec in outils.items():
        if nom not in mo.OUTILS:
            pbs.append(f"Outil inconnu au catalogue : « {nom} ».")
            continue
        conf = spec.get("confirmation")
        if conf not in CONFIRMATIONS:
            pbs.append(f"« {nom} » : confirmation « {conf} » inconnue "
                       f"(attendu {', '.join(CONFIRMATIONS)}).")

    vus = set()
    for i, r in enumerate(desc.get("regles", [])):
        rid = r.get("id")
        if rid in vus:
            pbs.append(f"Deux règles portent l'identifiant « {rid} ».")
        vus.add(rid)
        pbs += valider_regle(r, outils, i, plafond)

    vus = set()
    for p in desc.get("processus", []):
        pid = p.get("id")
        if pid in vus:
            pbs.append(f"Deux processus portent l'identifiant « {pid} ».")
        vus.add(pid)
        pbs += valider_processus(p, outils, plafond)
    return pbs


# ----------------------------------------------------------------------------
# Construction : ce qui ne passe pas la douane est chargé INERTE
# ----------------------------------------------------------------------------
def _regle_depuis(r: dict, motif: str = "") -> Regle:
    return Regle(
        id=r.get("id", ""), titre=r.get("titre", ""),
        actif=bool(r.get("actif", True)),
        evenement=r.get("evenement", ""), moment=r.get("moment", ""),
        systeme=r.get("systeme", ""), prompt=r.get("prompt", ""),
        outils=tuple(r.get("outils", [])), fallback=r.get("fallback", ""),
        essais_max=int(r.get("essais_max", 1)),
        exige=tuple(r.get("exige", ("arbitrage",))),
        cerveaux=tuple(r.get("cerveaux", ())),
        filtre=_gele(r.get("filtre")),
        anti_rebond_ms=int(r.get("anti_rebond_ms", 0)),
        armement=r.get("armement", "toujours"),
        max_tokens=int((r.get("sortie") or {}).get("max_tokens", 220)),
        temperature=float((r.get("sortie") or {}).get("temperature", 0.0)),
        processus=r.get("processus", ""),
        inerte=bool(motif), motif_inertie=motif)


def _gabarits(valeur) -> Tuple[str, ...]:
    """Un gabarit ou plusieurs — la forme simple reste une simple chaîne."""
    if not valeur:
        return ()
    if isinstance(valeur, str):
        return (valeur,)
    return tuple(str(v) for v in valeur if str(v).strip())


def _etat_depuis(nom: str, e: dict, motif: str = "") -> Etat:
    return Etat(
        id=nom, type=e.get("type", "decision"), prompt=e.get("prompt", ""),
        attendu=tuple(e.get("attendu", ())),
        transitions=_gele(e.get("transitions")),
        fallback=e.get("fallback", SORTIE_NUE),
        essais_max=int(e.get("essais_max", 2)),
        exige=tuple(e.get("exige", ())),
        gabarit=_gabarits(e.get("gabarit")),
        essentiel=bool(e.get("essentiel", False)),
        mode_question=e.get("mode_question", "gabarit"),
        note=e.get("note", ""),
        inerte=bool(motif), motif_inertie=motif)


def construire(desc: dict, plafond: int = PLAFOND_PROMPT_CAR) -> Socle:
    """Descripteur → objets figés. Ce qui est invalide est INERTE, pas absent.

    Absent, l'utilisateur croirait à une faute de frappe ; inerte et
    journalisé, il voit ce qui ne tournera pas et pourquoi. C'est la même
    politique que partout ailleurs : décrit ≠ actif (§ B.4).
    """
    anomalies = valider(desc, plafond)
    outils = _gele({n: dict(s) for n, s in (desc.get("outils") or {}).items()})

    regles = []
    for i, r in enumerate(desc.get("regles", [])):
        motif = "; ".join(valider_regle(r, dict(outils), i, plafond))
        if motif:
            logger.warning("🔧 règle « %s » inerte : %s", r.get("id"), motif)
        regles.append(_regle_depuis(r, motif))

    processus = {}
    for p in desc.get("processus", []):
        motif = "; ".join(valider_processus(p, dict(outils), plafond))
        if motif:
            logger.warning("🔧 processus « %s » inerte : %s", p.get("id"), motif)
        etats = {nom: _etat_depuis(nom, e)
                 for nom, e in (p.get("etats") or {}).items()}
        processus[p.get("id", "")] = Processus(
            id=p.get("id", ""), titre=p.get("titre", ""),
            etat_initial=p.get("etat_initial", ""), etats=_gele(etats),
            garde_fous=GardeFous.depuis(p.get("garde_fous")),
            sortie_defaut=p.get("sortie_defaut", "SORTIE.abandon"),
            actif=bool(p.get("actif", True)),
            declencheur=_gele(p.get("declencheur")),
            inerte=bool(motif), motif_inertie=motif)

    return Socle(
        version=desc.get("version", VERSION), actif=bool(desc.get("actif", True)),
        garde_fous=GardeFous.depuis(desc.get("garde_fous")),
        outils=outils, regles=tuple(regles), processus=_gele(processus),
        voix_etapes=desc.get("voix_etapes", "essentiel"),
        voix_retours_techniques=desc.get("voix_retours_techniques", "off"),
        anomalies=tuple(anomalies))
