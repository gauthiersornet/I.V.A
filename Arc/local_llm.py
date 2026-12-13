#!/usr/bin/env python3
"""
Moteur IA locale (llama.cpp / GGUF ou API OpenAI-compatible) — service
MUTUALISÉ, branchable sur n'importe quel backend (Copilot, Claude, ou pur local).

Deux rôles :
  • traducteur AGENTIQUE : ré-interprète les échanges cloud en actions locales,
    avec DÉCODAGE CONTRAINT PAR GRAMMAIRE (GBNF → automate qui force les tokens) ;
  • filtre d'IMAGES : décrit ou caviarde une image AVANT tout envoi cloud (vision).

Deux transports :
  • "python" : llama-cpp-python charge un GGUF en process (GBNF natif) ;
  • "api"    : endpoint OpenAI-compatible local (llama.cpp server, LM Studio…).

Principe « manquant → on désactive proprement » : si llama-cpp-python ou le
modèle est absent, LocalLLM.available == False et l'agentique locale se coupe
sans planter (le reste — Copilot + récup de fichiers — continue).
"""

import json
import logging
import re
import threading
from pathlib import Path
from typing import List, Optional

import model_discovery

logger = logging.getLogger("local_llm")
ROOT = Path(__file__).parent

# Détection (déléguée à model_discovery, source unique de vérité)
discover_gguf = model_discovery.discover_gguf
discover_mmproj = model_discovery.discover_mmproj


# ----------------------------------------------------------------------------
# Mutualisation des poids llama.cpp
# ----------------------------------------------------------------------------
class LlamaPool:
    """Modèles llama.cpp partagés entre tous ceux qui demandent le MÊME fichier.

    L'application a deux cerveaux configurables séparément — celui qui parle à
    l'interlocuteur, et le petit spécialisé qui pré/post-traite autour de lui.
    Rien n'empêche de les pointer vers le même GGUF : ce serait alors deux fois
    le même poids en mémoire pour rien. Le pool le charge une seule fois et le
    prête aux deux, avec un compteur de références pour ne le libérer qu'au
    dernier rendu.

    Un objet Llama n'est PAS réentrant : deux générations simultanées sur la
    même instance corrompent le cache de contexte. Chaque prêt s'accompagne
    donc d'un verrou, que l'emprunteur doit tenir pendant toute son inférence
    (`with pret:`). Chacun garde en propre son prompt système et son historique
    — seuls les poids sont communs.
    """

    _prets: dict = {}                 # clé -> Pret
    _garde = threading.Lock()         # protège le dictionnaire lui-même

    class Pret:
        """Un modèle partagé et son verrou d'inférence."""

        def __init__(self, cle, model, n_ctx: int, vision: bool, chemin: str):
            self.cle, self.model = cle, model
            self.n_ctx, self.vision, self.chemin = n_ctx, vision, chemin
            self.verrou = threading.RLock()
            self.refs = 0

        def __enter__(self):
            self.verrou.acquire()
            return self.model

        def __exit__(self, *_exc):
            self.verrou.release()
            return False

    @staticmethod
    def _cle(model_path: str, mmproj: Optional[str]):
        # La vision change l'objet chargé (chat handler multimodal) : deux
        # demandes qui ne s'accordent pas dessus ne peuvent pas se partager.
        return (str(Path(model_path).resolve()).lower(),
                str(Path(mmproj).resolve()).lower() if mmproj else "")

    @classmethod
    def acquire(cls, model_path: str, n_ctx: int = 4096, n_gpu_layers: int = 0,
                n_threads: Optional[int] = None, mmproj: Optional[str] = None,
                chat_handler=None, etiquette: str = "LLM") -> "LlamaPool.Pret":
        """Emprunte le modèle, en le chargeant seulement s'il n'est pas déjà là.

        Le prêt existant est réutilisé tant que sa fenêtre de contexte couvre
        le besoin. Si l'appelant en réclame une plus grande, le partage est
        refusé et une seconde instance est chargée — mieux vaut de la mémoire
        en double qu'un contexte tronqué à l'insu de l'emprunteur.
        """
        from llama_cpp import Llama
        cle = cls._cle(model_path, mmproj)
        with cls._garde:
            pret = cls._prets.get(cle)
            if pret is not None:
                if pret.n_ctx >= n_ctx:
                    pret.refs += 1
                    logger.info(
                        f"♻️  {etiquette} : {Path(model_path).name} déjà chargé "
                        f"→ poids mutualisés ({pret.refs} emprunteurs, "
                        f"n_ctx={pret.n_ctx}).")
                    return pret
                logger.warning(
                    f"⚠️  {etiquette} : {Path(model_path).name} est chargé avec "
                    f"n_ctx={pret.n_ctx}, or {n_ctx} est demandé → seconde "
                    f"instance (pas de mutualisation possible).")

            kwargs = dict(model_path=str(model_path), n_ctx=n_ctx,
                          n_gpu_layers=n_gpu_layers, verbose=False)
            if n_threads:
                kwargs["n_threads"] = n_threads
            if chat_handler is not None:
                kwargs["chat_handler"] = chat_handler
            try:
                model = Llama(**kwargs)
            except Exception as e:
                # llama.cpp ne remonte pas la cause : VRAM saturée, fichier
                # illisible et pilote absent donnent le même message. On
                # retente donc en RAM système avant de renoncer.
                if not n_gpu_layers:
                    raise
                logger.warning(f"⚠️  {etiquette} : chargement GPU refusé ({e}) "
                               f"→ nouvelle tentative en RAM système.")
                kwargs["n_gpu_layers"] = 0
                model = Llama(**kwargs)

            pret = cls.Pret(cle, model, n_ctx, chat_handler is not None,
                            str(model_path))
            pret.refs = 1
            # Une clé déjà prise (contexte trop court) garde son prêt d'origine :
            # la nouvelle instance vit hors du pool, sans référencement.
            if cle not in cls._prets:
                cls._prets[cle] = pret
            return pret

    @classmethod
    def release(cls, pret: Optional["LlamaPool.Pret"]):
        """Rend le prêt ; le modèle n'est libéré qu'au dernier emprunteur."""
        if pret is None:
            return
        with cls._garde:
            pret.refs -= 1
            if pret.refs > 0:
                return
            if cls._prets.get(pret.cle) is pret:
                del cls._prets[pret.cle]
        pret.model = None


# ----------------------------------------------------------------------------
# Caviardage MÉCANIQUE — ce qui ne dépend d'aucun modèle
# ----------------------------------------------------------------------------
# Mesuré : même avec une consigne impérative, un 7B recopie le nom et la date de
# naissance du document qu'on lui demande de résumer « sans donnée
# personnelle ». Un modèle n'est pas un dispositif de sécurité. Ces motifs sont
# donc appliqués APRÈS lui, en pur code : ils n'attrapent pas tout, mais ce
# qu'ils attrapent est attrapé à coup sûr.
_MOTIFS_IDENTIFIANTS = [
    (re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"), "[date]"),
    (re.compile(r"\b\d{1,2}(?:er)?\s+(?:janvier|février|fevrier|mars|avril|mai|"
                r"juin|juillet|août|aout|septembre|octobre|novembre|décembre|"
                r"decembre)\s+\d{4}\b", re.I), "[date]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[courriel]"),
    (re.compile(r"(?<!\w)(?:\+33|0)\s?[1-9](?:[\s.-]?\d{2}){4}(?!\w)"), "[téléphone]"),
    (re.compile(r"\b\d{5,}\b"), "[identifiant]"),
    # Patronyme en capitales : convention constante des comptes rendus.
    (re.compile(r"\b[A-ZÀ-Ý]{3,}(?:[ -][A-ZÀ-Ý]{2,})*\b"), "[nom]"),
]
_MOTS_CAPITALES_COURANTS = {
    "IPP", "RGPD", "CHU", "SAMU", "IRM", "ECG", "VIH", "OK", "PDF", "SQL",
    "SELECT", "FROM", "WHERE", "NOTE", "OBJET", "PATIENT", "MEDECIN",
}


def scrub_identifiants(texte: str) -> str:
    """Caviarde les identifiants repérables SANS modèle : dates, numéros, noms.

    Filet de sécurité déterministe, appliqué après toute production d'un
    modèle censée être anonyme. Il ne prétend pas à l'exhaustivité — un prénom
    isolé (« Jean ») lui échappe — mais il ne dépend d'aucune obéissance.
    """
    if not texte:
        return texte

    def _nom(m):
        mot = m.group(0)
        return mot if mot in _MOTS_CAPITALES_COURANTS else "[nom]"

    for motif, remplacement in _MOTIFS_IDENTIFIANTS:
        texte = motif.sub(_nom if remplacement == "[nom]" else remplacement, texte)
    return texte


# ----------------------------------------------------------------------------
# Bibliothèque de modèles — un modèle par RÔLE, chargé à la demande
# ----------------------------------------------------------------------------
class Bibliotheque:
    """Les micro-modèles disponibles, rangés par RÔLE, chargés paresseusement.

    Un seul petit modèle ne peut pas tout faire : voir une capture d'écran
    demande un VLM, émettre des appels de fonction irréprochables demande un
    modèle de code, planifier demande de la taille. On déclare donc un modèle
    PAR RÔLE, et l'appelant demande simplement « donne-moi celui de la vision ».

    Deux mutualisations, sans lesquelles la configuration coûterait cher :

    - **par rôle** : deux rôles qui désignent le même modèle (même fichier, même
      projecteur, même transport) partagent la MÊME instance — pas seulement les
      mêmes poids. Rien n'est chargé deux fois ;
    - **par poids** : sous l'instance, `LlamaPool` partage encore les poids avec
      le cerveau vocal s'il vise le même fichier.

    Le transport (GGUF embarqué ou serveur compatible OpenAI) est invisible à
    l'appelant : il obtient un objet au même contrat dans les deux cas.
    """

    # Tâches auxquelles on peut affecter un modèle. « reactif » est le défaut :
    # c'est lui qui tourne à chaque tour de parole, d'où l'exigence de vitesse.
    TACHES = ("reactif", "vision", "planification")
    LIBELLES = {
        "reactif": "Détection et enrichissement — sollicité à chaque tour, "
                   "doit être petit et très rapide",
        "vision": "Tout ce qui regarde une image : écran, capture, caviardage, "
                  "repérage. Exige un VLM",
        "planification": "Raisonnement plus long, escalade du réactif quand il "
                         "bloque",
    }

    def __init__(self, modeles: dict, affectations: dict, planner=None,
                 defaut: str = "reactif", couches_gpu=None):
        # DEUX niveaux, et c'est ce qui rend la configuration lisible :
        #   modeles      : « voici les micro-LLM dont je dispose » (id -> déf.)
        #   affectations : « voici qui fait quoi »                 (tâche -> id)
        # Deux tâches sur le même identifiant, c'est le même modèle — la
        # mutualisation se lit dans la config, elle ne se devine pas.
        self.modeles = {i: dict(d) for i, d in (modeles or {}).items() if d}
        self.affectations = dict(affectations or {})
        self.planner = planner
        self.defaut = defaut
        # Rappel fourni par l'application : combien de couches d'un GGUF de
        # cette taille peuvent aller sur le GPU. La bibliothèque ne connaît pas
        # la VRAM, ce n'est pas son métier.
        self.couches_gpu = couches_gpu or (lambda chemin: 0)
        self._instances: dict = {}        # identifiant de modèle -> LocalLLM
        self._materiel: dict = {}         # clé matérielle -> LocalLLM
        self._par_tache: dict = {}        # tâche -> LocalLLM (ou None)
        self._garde = threading.Lock()

    # ------------------------------------------------------------- lecture --
    def taches(self) -> List[str]:
        return [t for t in self.TACHES if self.affectations.get(t)]

    def modele_de(self, tache: str) -> Optional[str]:
        """Identifiant du modèle affecté à cette tâche."""
        return self.affectations.get(tache)

    def decrit(self, tache: str) -> str:
        """Ce qui est affecté à cette tâche, en clair (journal, interface)."""
        ident = self.affectations.get(tache)
        e = self.modeles.get(ident or "")
        if not e:
            return "non affecté"
        if e.get("transport") == "api":
            return (f"{ident} → API {e.get('api_base')} "
                    f"({e.get('api_model') or 'modèle par défaut'})")
        nom = Path(e.get("model") or "?").name
        return f"{ident} → {nom}" + (" + vision" if e.get("mmproj") else "")

    @staticmethod
    def _cle(e: dict) -> tuple:
        """Ce qui distingue matériellement deux modèles. Même clé = même objet."""
        if e.get("transport") == "api":
            return ("api", (e.get("api_base") or "").rstrip("/"),
                    e.get("api_model") or "")
        return ("python", str(Path(e["model"]).resolve()).lower() if e.get("model") else "",
                str(Path(e["mmproj"]).resolve()).lower() if e.get("mmproj") else "")

    # ------------------------------------------------------------ obtention --
    def pour(self, tache: Optional[str] = None):
        """Le modèle affecté à cette tâche, chargé si besoin. None sinon.

        Le repli sur la tâche par défaut est VOLONTAIREMENT limité : une tâche
        sans affectation y retombe, SAUF la vision. Servir un modèle sans yeux
        à une tâche visuelle ne donnerait pas une réponse dégradée mais une
        réponse inventée — mieux vaut dire qu'on ne peut pas.
        """
        tache = tache or self.defaut
        with self._garde:
            return self._pour(tache)

    def _pour(self, tache: str, profondeur: int = 0):
        if tache in self._par_tache:
            return self._par_tache[tache]
        ident = self.affectations.get(tache)
        if ident and ident not in self.modeles:
            # Référence ORPHELINE : le modèle a été retiré de la liste alors
            # qu'un outillage le désignait encore. On le DIT — retomber en
            # silence sur un autre modèle ferait tourner la tâche avec un
            # modèle que l'utilisateur n'a jamais choisi pour elle.
            logger.warning(f"🔧 « {tache} » désigne « {ident} », qui n'existe "
                           f"plus dans la liste des micro-LLM.")
        if not ident or ident not in self.modeles:
            if tache == "vision":
                logger.info("🔧 Aucun modèle affecté à la VISION : les tâches "
                            "visuelles seront refusées, pas devinées.")
                self._par_tache[tache] = None
                return None
            if tache != self.defaut and profondeur == 0:
                logger.info(f"🔧 Tâche « {tache} » non affectée → repli sur "
                            f"« {self.defaut} ».")
                inst = self._pour(self.defaut, profondeur + 1)
                self._par_tache[tache] = inst
                return inst
            self._par_tache[tache] = None
            return None
        inst = self._charger(tache, ident)
        self._par_tache[tache] = inst
        return inst

    def _charger(self, tache: str, ident: str):
        # 1) même identifiant déjà chargé : c'est littéralement le même modèle.
        partage = self._instances.get(ident)
        if partage is not None:
            logger.info(f"♻️  « {tache} » utilise « {ident} », déjà chargé.")
            return partage
        entree = self.modeles[ident]
        # 2) identifiants différents mais même fichier : on partage quand même.
        #    Deux entrées peuvent décrire le même modèle sans qu'on l'ait voulu.
        cle = self._cle(entree)
        jumeau = self._materiel.get(cle)
        if jumeau is not None:
            logger.info(f"♻️  « {ident} » désigne le même modèle qu'une entrée "
                        f"déjà chargée → instance partagée.")
            self._instances[ident] = jumeau
            return jumeau

        transport = entree.get("transport", "python")
        couches = 0
        if transport == "python":
            chemin = resolve_local_model(entree.get("model"))
            if not chemin:
                logger.warning(f"🔧 « {ident} » : aucun GGUF trouvé "
                               f"({entree.get('model')}).")
                return None
            entree["model"] = chemin
            couches = self.couches_gpu(chemin)
        inst = LocalLLM(
            mode="api" if transport == "api" else "python",
            model_path=entree.get("model"), mmproj_path=entree.get("mmproj"),
            api_base=entree.get("api_base"), api_model=entree.get("api_model"),
            api_key=entree.get("api_key"),
            multimodal=bool(entree.get("multimodal")),
            n_ctx=entree.get("n_ctx") or 4096, n_gpu_layers=couches,
            etiquette=f"micro-LLM « {ident} »")
        if not inst.available:
            logger.warning(f"🔧 « {ident} » indisponible ({self.decrit(tache)}).")
            return None
        logger.info(f"🔧 « {tache} » ← {self.decrit(tache)}"
                    + (" [vision]" if inst.vision else ""))
        self._instances[ident] = inst
        self._materiel[cle] = inst
        return inst

    def vision_disponible(self) -> bool:
        """Y a-t-il un modèle qui voit VRAIMENT affecté à la vision ?

        Un modèle texte affecté par erreur à la vision doit être détecté ici,
        pas au moment où l'on attend une description d'écran.
        """
        inst = self.pour("vision")
        return bool(inst is not None and getattr(inst, "vision", False))

    def anomalies(self) -> List[str]:
        """Incohérences de configuration, en clair — avant de s'en apercevoir
        à l'usage."""
        pbs = []
        for tache, ident in self.affectations.items():
            if not ident:
                continue
            if tache not in self.TACHES:
                pbs.append(f"Tâche inconnue : « {tache} ».")
            if ident not in self.modeles:
                pbs.append(f"« {tache} » est affectée à « {ident} », qui n'est "
                           f"pas défini.")
        for ident, e in self.modeles.items():
            if e.get("transport", "python") == "python" and not e.get("model"):
                pbs.append(f"« {ident} » : aucun fichier de modèle.")
            if e.get("transport") == "api" and not e.get("api_base"):
                pbs.append(f"« {ident} » : aucune URL de serveur.")
        vision = self.affectations.get("vision")
        if vision and vision in self.modeles:
            e = self.modeles[vision]
            if e.get("transport") != "api" and not e.get("mmproj"):
                pbs.append(f"« {vision} » est affecté à la VISION mais n'a pas "
                           f"de projecteur (mmproj) : il ne verra rien.")
        return pbs

    @staticmethod
    def retirer_modele(modeles: dict, affectations: dict, ident: str) -> List[str]:
        """Retire un micro-LLM et LIBÈRE les tâches qui le désignaient.

        Supprimer un modèle sans toucher aux affectations laisserait des
        renvois vers le vide : la tâche semblerait configurée alors qu'elle ne
        tournerait plus. On rend la liste des tâches ainsi libérées, pour que
        l'interface puisse le dire à l'utilisateur au lieu de le lui faire
        découvrir en pleine session.
        """
        modeles.pop(ident, None)
        orphelines = [t for t, i in affectations.items() if i == ident]
        for t in orphelines:
            affectations[t] = None
        return orphelines

    def close(self):
        with self._garde:
            for inst in set(filter(None, self._instances.values())):
                try:
                    inst.close()
                except Exception as e:
                    logger.debug(f"fermeture d'un micro-modèle : {e}")
            self._instances.clear()
            self._materiel.clear()
            self._par_tache.clear()


def build_system_prompt(flags) -> str:
    """Assemble le system prompt du LLM local selon les fonctions activées.

    `flags` : objet Config ou dict avec local_fn_route / local_fn_augment /
    local_fn_interpret / local_fn_ground / local_image_privacy /
    local_image_annotate. Sert à VISUALISER (et éditer) le prompt dans la GUI.
    """
    def g(k, d=None):
        return flags.get(k, d) if isinstance(flags, dict) else getattr(flags, k, d)

    parts = ["Tu es un assistant LOCAL qui s'intercale entre l'utilisateur et un "
             "grand modèle distant (le « gros LLM »). Tu es concis et tu réponds "
             "STRICTEMENT au format demandé (une grammaire peut contraindre ta sortie)."]
    roles = []
    if g("local_fn_route"):
        roles.append("- Router la demande : décider s'il faut la transmettre au gros "
                     "LLM, la traiter en local, ou répondre directement.")
    if g("local_fn_augment"):
        roles.append("- Préciser au gros LLM le FORMAT de réponse attendu pour la "
                     "rendre exploitable et parsable.")
    if g("local_fn_interpret"):
        roles.append("- Interpréter la réponse du gros LLM et décider l'action locale "
                     "(vocaliser, exécuter, récupérer un fichier).")
    if g("local_fn_ground"):
        roles.append("- Localiser précisément des éléments d'interface à l'écran "
                     "(grounding) pour l'automatisation.")
    if g("local_fn_notes"):
        roles.append("- Prendre des NOTES de réunion : écouter, synthétiser en "
                     "points clés, décisions et actions, sans intervenir à voix haute.")
    if g("local_fn_app_help"):
        roles.append("- ASSISTANT DE L'APPLICATION : guider l'utilisateur dans la "
                     "configuration. Quand il demande de l'aide sur un réglage, tu "
                     "peux OUVRIR l'onglet concerné (action open_tab: Cerveau / "
                     "« LLM local » / Audio / Session) puis EXPLIQUER, comme un "
                     "manuel interactif. N'agis QUE sur demande d'aide explicite.")
    priv = g("local_image_privacy", "off")
    if priv == "describe":
        roles.append("- Confidentialité : décrire les images en texte ; AUCUNE image "
                     "ne doit être transmise au cloud.")
    elif priv == "redact":
        roles.append("- Confidentialité : repérer et caviarder les zones sensibles "
                     "(données personnelles) AVANT tout envoi cloud.")
    if g("local_image_annotate"):
        roles.append("- Mettre en évidence / annoter les champs d'intérêt sur les images.")
    doc = g("local_doc_privacy", "off")
    if doc == "introspect":
        roles.append("- Documents : n'en transmettre qu'un RÉSUMÉ ; le document brut "
                     "ne doit pas partir au cloud.")
    elif doc == "anonymize":
        roles.append("- Documents : anonymiser le texte (masquer les données "
                     "sensibles) AVANT tout envoi cloud.")
    if roles:
        parts.append("Tes fonctions :")
        parts.extend(roles)
    lvl = g("confidentiality_level", "off")
    if lvl == "rgpd":
        parts.append("Cran de confidentialité : RGPD — masque les données personnelles.")
    elif lvl == "sante":
        parts.append("Cran de confidentialité : SANTÉ / SECRET — masque les données "
                     "personnelles ET de santé ; en cas de doute, masque (agressif).")
    return "\n".join(parts)


def resolve_local_model(configured: Optional[str] = None) -> Optional[str]:
    """Chemin du GGUF à utiliser : configuré s'il existe, sinon le plus gros local."""
    if configured and Path(configured).is_file():
        return configured
    found = discover_gguf()
    return found[0]["path"] if found else None


# Règle de CHAÎNE commune à toutes les grammaires JSON ci-dessous.
# Une chaîne JSON n'admet AUCUN caractère de contrôle brut : un retour à la
# ligne ou une tabulation doivent être échappés. Une règle trop permissive
# (« [^"\\] ») laisse le modèle produire un texte conforme à la grammaire mais
# refusé par json.loads — l'échec est alors silencieux (complete_json renvoie
# {}). On reprend donc la règle de référence de llama.cpp (json.gbnf).
_STRING_GBNF = r'''
string ::= "\"" ( [^"\\\x7F\x00-\x1F] | "\\" (["\\bfnrt/] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F]) )* "\""
'''

# Grammaire GBNF d'exemple : force une décision d'action parsable (le « routeur »).
ACTION_GBNF = r'''
root   ::= "{" ws "\"action\"" ws ":" ws action ws "," ws "\"arg\"" ws ":" ws string ws "}"
action ::= "\"forward\"" | "\"local\"" | "\"answer\"" | "\"execute\"" | "\"catch\"" | "\"speak\""
ws     ::= [ \t\n]*
''' + _STRING_GBNF

# Grammaire de GROUNDING : force un point de localisation {found, x, y}.
# C'est le cœur d'UI-TARS — localiser un élément d'interface décrit en NL.
GROUND_GBNF = r'''
root ::= "{" ws "\"found\"" ws ":" ws bool ws "," ws "\"x\"" ws ":" ws num ws "," ws "\"y\"" ws ":" ws num ws "}"
bool ::= "true" | "false"
num  ::= "-"? [0-9]+ ( "." [0-9]+ )?
ws   ::= [ \t\n]*
'''

# Grammaire d'anonymisation : force une LISTE de {value, kind} (spans sensibles).
ANONYMIZE_GBNF = r'''
root ::= "[" ws ( item ( ws "," ws item )* )? ws "]"
item ::= "{" ws "\"value\"" ws ":" ws string ws "," ws "\"kind\"" ws ":" ws string ws "}"
ws   ::= [ \t\n]*
''' + _STRING_GBNF

# Grammaire de caviardage : force une LISTE de rectangles {x,y,w,h,why}.
REDACT_GBNF = r'''
root ::= "[" ws ( box ( ws "," ws box )* )? ws "]"
box  ::= "{" ws "\"x\"" ws ":" ws num ws "," ws "\"y\"" ws ":" ws num ws "," ws "\"w\"" ws ":" ws num ws "," ws "\"h\"" ws ":" ws num ( ws "," ws "\"why\"" ws ":" ws string )? ws "}"
num  ::= "-"? [0-9]+ ( "." [0-9]+ )?
ws   ::= [ \t\n]*
''' + _STRING_GBNF


# ----------------------------------------------------------------------------
# Échantillonnage OPTIMISTE sous grammaire
# ----------------------------------------------------------------------------
# Mesuré sur ce projet : le sampler de grammaire coûte ~16 ms PAR JETON, quel
# que soit le modèle, tant que le vocabulaire fait ~152 k. C'est dix fois le
# prix du modèle lui-même. La cause n'est ni le masquage à -inf ni le softmax
# (des microsecondes) : pour CHAQUE entrée du vocabulaire, il faut décoder ses
# octets et faire avancer l'automate dessus.
#
# La parade est celle de llama.cpp (`common/sampling.cpp`, `grammar_first=false`),
# que `llama-cpp-python` n'applique pas : échantillonner SANS grammaire, puis
# tester le SEUL jeton retenu — un candidat, pas 152 000. S'il est légal, on n'a
# rien balayé. Mesuré : ×1,9, sortie identique au caractère près.
_OPTIMISTE = True                 # mettre à False pour revenir au comportement d'origine
_optimiste_pose = False


class _SamplerOptimiste:
    """Deux automates de grammaire tenus en phase, une stratégie inversée.

    L'un TESTE un jeton, l'autre ÉCHANTILLONNE quand le test échoue. Ils
    reçoivent les mêmes `accept`, donc décrivent le même état — un automate est
    déterministe. Piège à connaître : `llama_sampler_sample` accepte le jeton
    dans la chaîne où on l'appelle, et seulement là ; les automates de grammaire
    doivent donc être avancés À LA MAIN, sinon ils restent à l'état initial et
    rejettent tout dès le deuxième jeton.
    """

    def __init__(self, modele, grammaire):
        from llama_cpp import _internals as internals
        self.test = internals.LlamaSampler()
        self.test.add_grammar(modele, grammaire)
        self.complet = internals.LlamaSampler()
        self.complet.add_grammar(modele, grammaire)
        self.complet.add_greedy()
        self.rapide = internals.LlamaSampler()
        self.rapide.add_greedy()
        self.jetons = self.rejets = 0

    def sample(self, ctx, idx: int = -1) -> int:
        jeton = self.rapide.sample(ctx, idx)
        self.jetons += 1
        if self._legal(jeton):
            self.test.accept(jeton)
            self.complet.accept(jeton)
            return jeton
        self.rejets += 1
        jeton = self.complet.sample(ctx, idx)     # accepte dans `complet`
        self.test.accept(jeton)
        return jeton

    def _legal(self, jeton: int) -> bool:
        """Un tableau de candidats à UN élément — c'est là qu'est tout le gain."""
        import ctypes
        import llama_cpp
        donnee = (llama_cpp.llama_token_data * 1)(
            llama_cpp.llama_token_data(id=jeton, logit=1.0, p=0.0))
        tableau = llama_cpp.llama_token_data_array(
            data=donnee, size=1, selected=-1, sorted=False)
        llama_cpp.llama_sampler_apply(self.test.sampler, ctypes.byref(tableau))
        return donnee[0].logit != float("-inf")

    def accept(self, jeton: int):
        self.test.accept(jeton)
        self.complet.accept(jeton)

    def reset(self):
        for s in (self.test, self.complet, self.rapide):
            s.reset()

    def close(self):
        for s in (self.test, self.complet, self.rapide):
            s.close()


def _poser_optimiste():
    """Installe la stratégie sur `Llama._init_sampler`, une seule fois.

    Prudence assumée : on ne dévie QUE dans le cas mesuré — grammaire présente
    et décodage glouton (température ≤ 0), qui est celui de toutes les règles du
    micro-LLM. Tout le reste retombe sur la chaîne d'origine.
    """
    global _optimiste_pose
    if _optimiste_pose or not _OPTIMISTE:
        return
    try:
        import llama_cpp
    except ImportError:
        return
    origine = llama_cpp.Llama._init_sampler

    def _init(self, **kw):
        grammaire = kw.get("grammar")
        if grammaire is None or kw.get("temp", 0.0) > 0.0:
            return origine(self, **kw)
        try:
            return _SamplerOptimiste(self._model, grammaire)
        except Exception as e:                      # API qui bouge : on se range
            logger.warning("échantillonnage optimiste indisponible (%s) — "
                           "retour au comportement d'origine", e)
            return origine(self, **kw)

    llama_cpp.Llama._init_sampler = _init
    _optimiste_pose = True
    logger.info("⚡ échantillonnage optimiste sous grammaire activé")


class LocalLLM:
    """IA locale unifiée. Instancier via from_config(cfg) de préférence."""

    def __init__(self, mode: str = "none",
                 model_path: Optional[str] = None, mmproj_path: Optional[str] = None,
                 api_base: Optional[str] = None, api_model: Optional[str] = None,
                 api_key: Optional[str] = None, multimodal: bool = False,
                 system_prompt: Optional[str] = None, n_ctx: int = 8192,
                 n_gpu_layers: int = 0, etiquette: str = "LLM spécialisé"):
        self.mode = mode
        self.model_path = model_path
        self.mmproj_path = mmproj_path
        self.api_base = api_base
        self.api_model = api_model
        self.api_key = api_key
        self.system_prompt = system_prompt or ""   # pilote le comportement du LLM local
        self.confidentiality_level = "off"          # cran de caviardage (voir _sensitive)
        self.n_ctx = n_ctx
        self.n_gpu_layers = n_gpu_layers
        self.etiquette = etiquette
        self.available = False
        self.vision = False
        self.last_finish = None       # « length » = génération coupée
        self._llm = None
        self._pret = None             # prêt du pool (poids éventuellement partagés)
        self._grammars = {}
        if mode == "python":
            self._init_python()
        elif mode == "api":
            self._init_api(multimodal)
        else:
            logger.info("LLM local : désactivé (mode none).")

    @classmethod
    def from_config(cls, cfg, n_gpu_layers: int = 0) -> "LocalLLM":
        """Construit depuis un objet Config (voice_agent)."""
        inst = cls._build_from_config(cfg, n_gpu_layers=n_gpu_layers)
        inst.confidentiality_level = getattr(cfg, "confidentiality_level", "off")
        return inst

    @classmethod
    def _build_from_config(cls, cfg, n_gpu_layers: int = 0) -> "LocalLLM":
        return cls(
            mode=getattr(cfg, "local_llm_mode", "none"),
            model_path=resolve_local_model(getattr(cfg, "local_model", None)),
            mmproj_path=getattr(cfg, "local_mmproj", None),
            api_base=getattr(cfg, "local_api_base", None),
            api_model=getattr(cfg, "local_api_model", None),
            api_key=getattr(cfg, "local_api_key", None),
            multimodal=getattr(cfg, "local_api_multimodal", False),
            system_prompt=getattr(cfg, "local_system_prompt", None),
            n_ctx=getattr(cfg, "local_n_ctx", None) or 8192,
            n_gpu_layers=n_gpu_layers,
        )

    # ---- crans de confidentialité (niveau de caviardage attendu) ----
    _SENSITIVE = {
        "off": "",
        "rgpd": ("données personnelles au sens RGPD : noms, prénoms, emails, "
                 "téléphones, adresses postales, identifiants, dates de naissance, "
                 "numéros (sécurité sociale, client, dossier)"),
        "sante": ("données personnelles ET données de santé / niveau SECRET : "
                  "identifiant patient (IPP), numéro de dossier, diagnostics, "
                  "pathologies, traitements, résultats d'examens, toute donnée "
                  "médicale ou marquée confidentielle. En cas de DOUTE, masque "
                  "(caviardage plus agressif)"),
    }

    def _sensitive(self) -> str:
        return self._SENSITIVE.get(self.confidentiality_level, self._SENSITIVE["rgpd"])

    # ---- init transport python (llama.cpp) ----
    def _init_python(self):
        if not self.model_path or not Path(self.model_path).is_file():
            logger.warning("LLM local (python) : aucun GGUF trouvé → désactivé.")
            return
        try:
            import llama_cpp                              # noqa: F401
        except ImportError:
            logger.warning("LLM local : llama-cpp-python non installé "
                           "(`pip install llama-cpp-python`) → désactivé.")
            return
        _poser_optimiste()
        # Vision : mmproj → chat handler multimodal. UI-TARS-1.5 = Qwen2.5-VL, il
        # faut le handler Qwen2.5-VL (PAS LLaVA). On essaie les handlers connus du
        # plus spécifique au plus générique ; si aucun ne charge, on reste en texte.
        handler = None
        if self.mmproj_path and Path(self.mmproj_path).is_file():
            handler = self._make_vision_handler(self.mmproj_path)
            self.vision = handler is not None
        try:
            # Par le pool : si le cerveau vocal a déjà chargé ce même GGUF, on
            # emprunte ses poids au lieu d'en charger une seconde copie.
            self._pret = LlamaPool.acquire(
                self.model_path, n_ctx=self.n_ctx,
                n_gpu_layers=self.n_gpu_layers, mmproj=self.mmproj_path,
                chat_handler=handler, etiquette=self.etiquette)
            self._llm = self._pret.model
            self.available = True
            logger.info(f"✅ LLM local (python) chargé : {Path(self.model_path).name}"
                        + (" + vision" if self.vision else " (texte seul)"))
        except Exception as e:
            logger.error(f"❌ LLM local (python) : chargement échoué ({e}) → désactivé.")

    def _emprunt(self):
        """Verrou d'inférence du modèle (partagé ⇒ appels sérialisés)."""
        if self._pret is not None:
            return self._pret
        import contextlib
        return contextlib.nullcontext()

    @staticmethod
    def _make_vision_handler(mmproj_path: str):
        """Instancie le chat handler multimodal adapté (Qwen2.5-VL en priorité
        pour UI-TARS). Retourne None si aucun handler compatible n'est dispo."""
        try:
            from llama_cpp import llama_chat_format as fmt
        except Exception as e:
            logger.warning(f"LLM local : chat handlers indisponibles ({e}) → texte seul.")
            return None
        # Ordre : Qwen2.5-VL, Qwen2-VL, puis replis génériques.
        for name in ("Qwen25VLChatHandler", "Qwen2VLChatHandler",
                     "Llava16ChatHandler", "Llava15ChatHandler"):
            cls = getattr(fmt, name, None)
            if cls is None:
                continue
            try:
                h = cls(clip_model_path=mmproj_path, verbose=False)
                logger.info(f"👁️  Handler vision : {name}")
                return h
            except Exception as e:
                logger.debug(f"handler {name} KO ({e})")
        logger.warning("LLM local : aucun handler vision compatible (mets à jour "
                       "llama-cpp-python pour Qwen2.5-VL) → texte seul.")
        return None

    # ---- init transport api (OpenAI-compat) ----
    def _init_api(self, multimodal: bool):
        if not self.api_base or not self.api_model:
            logger.warning("LLM local (api) : URL/modèle manquant → désactivé.")
            return
        try:
            import requests  # noqa: F401
        except ImportError:
            logger.warning("LLM local (api) : 'requests' non installé → désactivé.")
            return
        self.vision = bool(multimodal)   # déclaré à la main (pas de détection distante)
        self.available = True
        logger.info(f"✅ LLM local (api) : {self.api_base} ({self.api_model})"
                    + (" + vision déclarée" if self.vision else ""))

    # ---- format chat + grammaire (helpers communs texte / vision) ----
    def _messages(self, user_content, extra_system: Optional[str] = None):
        """Construit les messages avec le system prompt (custom + éventuel ajout)."""
        sys = " ".join(s for s in (self.system_prompt, extra_system) if s).strip()
        msgs = []
        if sys:
            msgs.append({"role": "system", "content": sys})
        msgs.append({"role": "user", "content": user_content})
        return msgs

    def _grammar(self, gbnf):
        from llama_cpp import LlamaGrammar
        g = self._grammars.get(gbnf)
        if g is None:
            g = self._grammars[gbnf] = LlamaGrammar.from_string(gbnf)
        return g

    def _chat(self, messages, gbnf, max_tokens, temperature) -> str:
        # Pourquoi la génération s'est arrêtée : « length » signale une sortie
        # COUPÉE, cas où même une grammaire ne garantit plus rien (cf. complete_json).
        self.last_finish = None
        if self.mode == "python":
            with self._emprunt():           # un Llama partagé n'est pas réentrant
                out = self._llm.create_chat_completion(
                    messages=messages, grammar=self._grammar(gbnf) if gbnf else None,
                    max_tokens=max_tokens, temperature=temperature)
            self.last_finish = out["choices"][0].get("finish_reason")
            return out["choices"][0]["message"]["content"].strip()
        import requests
        payload = {"model": self.api_model, "messages": messages,
                   "temperature": temperature, "max_tokens": max_tokens}
        if gbnf:
            payload["grammar"] = gbnf   # extension llama.cpp server / LM Studio
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        r = requests.post(self.api_base.rstrip("/") + "/chat/completions",
                          json=payload, headers=headers, timeout=180)
        r.raise_for_status()
        choix = r.json()["choices"][0]
        self.last_finish = choix.get("finish_reason")
        return choix["message"]["content"].strip()

    # ---- inférence texte (contrainte GBNF optionnelle, system prompt custom) ----
    def complete(self, prompt: str, gbnf: Optional[str] = None,
                 max_tokens: int = 256, temperature: float = 0.0) -> str:
        if not self.available:
            raise RuntimeError("LocalLLM indisponible.")
        return self._chat(self._messages(prompt), gbnf, max_tokens, temperature)

    def appeler(self, systeme: str, prompt: str, gbnf: Optional[str] = None,
                max_tokens: int = 256, temperature: float = 0.0,
                arret=None) -> str:
        """Un appel avec un prompt système PROPRE à cet appel, interruptible.

        `complete()` ajoute le prompt système de l'instance ; ici on le
        REMPLACE, parce que chaque règle du descripteur apporte le sien et ne
        doit pas hériter du rôle générique du modèle.

        La génération est TIRÉE jeton par jeton pour que `arret` la coupe pour
        de bon. C'est la seule voie : `stopping_criteria` est bien accepté par
        create_chat_completion, mais le gestionnaire de chat l'écrase par le
        sien — le passer ne ferait rien du tout. Sans ça, un bouton d'arrêt ne
        prendrait effet qu'entre deux tours de boucle.
        """
        if not self.available:
            raise RuntimeError("LocalLLM indisponible.")
        msgs = ([{"role": "system", "content": systeme}] if systeme else []) \
            + [{"role": "user", "content": prompt}]
        self.last_finish = None
        if self.mode != "python":
            return self._chat(msgs, gbnf, max_tokens, temperature)
        morceaux = []
        with self._emprunt():          # un Llama partagé n'est pas réentrant
            for part in self._llm.create_chat_completion(
                    messages=msgs, grammar=self._grammar(gbnf) if gbnf else None,
                    max_tokens=max_tokens, temperature=temperature, stream=True):
                if arret is not None and arret.is_set():
                    self.last_finish = "interrompu"
                    break
                choix = part["choices"][0]
                self.last_finish = choix.get("finish_reason") or self.last_finish
                morceaux.append(choix.get("delta", {}).get("content") or "")
        return "".join(morceaux).strip()

    def complete_json(self, prompt: str, gbnf: str, **kw) -> dict:
        """complete() + parsing JSON (la grammaire garantit la structure).

        Une grammaire contraint la génération COMPLÈTE, pas une génération
        interrompue : si max_tokens tombe au milieu d'une chaîne, le texte
        produit reste un préfixe valide de la grammaire mais n'est plus du JSON.
        C'est le seul échec réaliste ici, et il se corrige en relevant
        max_tokens — d'où un message qui le dit, au lieu d'accuser la grammaire.
        """
        txt = self.complete(prompt, gbnf=gbnf, **kw)
        try:
            return json.loads(txt)
        except Exception:
            if getattr(self, "last_finish", None) == "length":
                logger.error(
                    f"LLM local : sortie TRONQUÉE à max_tokens="
                    f"{kw.get('max_tokens', 256)} — la grammaire ne garantit "
                    f"rien sur une génération coupée. Relève max_tokens.")
            else:
                logger.error(f"LLM local : sortie non-JSON malgré grammaire : {txt!r}")
            return {}

    # ---- vision : analyse d'image (filtre AVANT envoi cloud) ----
    def look(self, image_path: str, prompt: str, gbnf: Optional[str] = None,
             max_tokens: int = 512, temperature: float = 0.0) -> str:
        """Analyse une image avec un prompt. Nécessite un modèle vision.

        - API : image en base64 dans le message (format vision OpenAI). Le mmproj
          est côté serveur (llama-server --mmproj), rien à faire ici.
        - Python : via le chat handler multimodal (expérimental).
        """
        if not self.available or not self.vision:
            raise RuntimeError("Vision indisponible (modèle VL / multimodal requis).")
        import base64
        b64 = base64.b64encode(Path(image_path).read_bytes()).decode()
        content = [{"type": "text", "text": prompt},
                   {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]
        return self._chat(self._messages(content), gbnf, max_tokens, temperature)

    def annotate(self, image_path: str, targets, out_path: Optional[str] = None) -> str:
        """ADDITIF (non exclusif du masquage) : met en évidence des champs
        d'intérêt. Pour chaque cible (langage naturel), grounding → rectangle +
        libellé dessinés sur l'image. Renvoie le chemin de l'image annotée."""
        from PIL import Image, ImageDraw
        if isinstance(targets, str):
            targets = [targets]
        img = Image.open(image_path).convert("RGB")
        draw = ImageDraw.Draw(img)
        for t in targets:
            pt = self.locate(image_path, t)
            if pt.get("found"):
                x, y = pt.get("x", 0), pt.get("y", 0)
                draw.rectangle([x - 40, y - 15, x + 40, y + 15], outline="red", width=3)
                draw.text((x - 40, y - 30), t[:24], fill="red")
        out = out_path or str(Path(image_path).with_name(Path(image_path).stem + "_annotated.png"))
        img.save(out)
        logger.info(f"🖍️  Image annotée ({len(targets)} cible(s)) → {out}")
        return out

    def locate(self, image_path: str, target: str) -> dict:
        """GROUNDING (spécialité d'UI-TARS) : localise un élément d'interface
        décrit en langage naturel → renvoie {found, x, y} (point de clic).

        Cœur de l'automatisation de processus métier : « clique sur Valider »
        → coordonnées → clic réel, ou génération d'un sélecteur robuste.

        ⚠️ Convention de coordonnées à CALIBRER (UI-TARS : pixels de l'image vs
        espace normalisé 0-1000 selon la version) — à valider sur ta machine.
        """
        prompt = (f"Dans cette capture d'écran, localise précisément l'élément "
                  f"d'interface suivant : « {target} ». Donne le point de clic "
                  f"(coordonnées x,y en pixels). Mets found=false s'il est absent.")
        txt = self.look(image_path, prompt, gbnf=GROUND_GBNF, max_tokens=128)
        try:
            return json.loads(txt)
        except Exception:
            logger.error(f"locate : sortie illisible : {txt!r}")
            return {"found": False, "x": 0, "y": 0}

    def describe(self, image_path: str) -> str:
        """Décrit une image en texte (mode image 'describe' : on remplace l'image
        par cette description avant l'envoi cloud → aucune donnée visuelle ne sort)."""
        return self.look(image_path,
                         "Décris précisément et factuellement le contenu de cette "
                         "image (texte visible, éléments d'interface, structure), "
                         "en français, sans interprétation.")

    def redact(self, image_path: str, out_path: Optional[str] = None) -> str:
        """Caviarde les zones sensibles (noms, identifiants, dates de naissance…)
        AVANT envoi cloud. Le VL renvoie des boîtes (grammaire), on les noircit.

        ⚠️ Convention de coordonnées à CALIBRER selon le modèle (pixels vs
        normalisées) — ébauche fonctionnelle, à valider avec un vrai VL.
        """
        from PIL import Image, ImageDraw
        boxes_txt = self.look(
            image_path,
            f"Repère toutes les zones contenant des {self._sensitive()}. "
            "Donne leurs rectangles en PIXELS de cette image.",
            gbnf=REDACT_GBNF, max_tokens=1024)
        try:
            boxes = json.loads(boxes_txt)
        except Exception:
            logger.error(f"redact : sortie boîtes illisible : {boxes_txt!r}")
            boxes = []
        img = Image.open(image_path).convert("RGB")
        draw = ImageDraw.Draw(img)
        for b in boxes:
            x, y, w, h = b.get("x", 0), b.get("y", 0), b.get("w", 0), b.get("h", 0)
            draw.rectangle([x, y, x + w, y + h], fill="black")
        out = out_path or str(Path(image_path).with_name(Path(image_path).stem + "_redacted.png"))
        img.save(out)
        logger.info(f"🖊️  Image caviardée ({len(boxes)} zone(s)) → {out}")
        return out

    # ---- documents : introspection & anonymisation (avant envoi cloud) ----
    def anonymize_text(self, text: str, max_chars: int = 12000):
        """Détecte les données sensibles (LLM local, sortie contrainte) et les
        masque. Retourne (texte_anonymisé, remplacements) — la liste
        {value, kind} sert à l'AUDIT par l'utilisateur avant envoi."""
        prompt = (f"Repère dans ce texte TOUTES les {self._sensitive()}. Rends la "
                  "liste des valeurs exactes trouvées.\n\n" + text[:max_chars])
        items = self.complete_json(prompt, ANONYMIZE_GBNF, max_tokens=2048)
        if not isinstance(items, list):
            items = []
        anonymized = text
        for it in items:
            val = it.get("value")
            kind = (it.get("kind") or "MASQUÉ").upper()
            if val:
                anonymized = anonymized.replace(val, f"[{kind}]")
        return anonymized, items

    def anonymize_document(self, path: str) -> dict:
        """Extrait le texte d'un doc (Word/PDF/Excel/PPT) et l'anonymise.
        Retourne {path, original, anonymized, replacements} pour l'audit."""
        import documents
        original = documents.extract_text(path)
        if original is None:
            raise RuntimeError(f"Extraction impossible : {path}")
        anon, repl = self.anonymize_text(original)
        # Même filet qu'en introspection : l'extraction des spans sensibles est
        # produite par un modèle, donc faillible. Le passage mécanique rattrape
        # ce qu'il a laissé — dates, numéros, patronymes en capitales.
        return {"path": path, "original": original,
                "anonymized": scrub_identifiants(anon), "replacements": repl}

    def introspect_document(self, path: str, question: str = None) -> str:
        """Lit un document et le résume / répond à une question (introspection).

        Le résumé est le SEUL contenu qui remontera : il doit donc respecter le
        cran de confidentialité, sinon le mode « n'envoyer qu'un résumé »
        protégerait le document tout en recopiant l'identité qu'il contient —
        une garantie de façade, pire que pas de garantie du tout.
        """
        import documents
        text = documents.extract_text(path)
        if text is None:
            raise RuntimeError(f"Extraction impossible : {path}")
        q = question or ("Résume factuellement le contenu de ce document en "
                         "quelques phrases.")
        consigne = self._sensitive()
        if consigne:
            q += (f"\n\nIMPÉRATIF : ton résumé ne doit contenir AUCUNE des "
                  f"informations suivantes — {consigne}. Désigne les personnes "
                  f"par leur rôle (« le patient », « le médecin »), jamais par "
                  f"leur nom, et n'écris aucune date de naissance ni aucun "
                  f"identifiant. En cas de doute, omets.")
        resume = self.complete(q + "\n\n" + text[:12000], max_tokens=512)
        # Le modèle désobéit : mesuré, il recopie nom et date de naissance
        # malgré la consigne. On repasse donc derrière lui, mécaniquement.
        return scrub_identifiants(resume) if consigne else resume

    def close(self):
        # On rend le prêt : les poids ne sont libérés que si plus personne ne
        # les emprunte (le cerveau vocal peut encore s'en servir).
        LlamaPool.release(self._pret)
        self._pret = None
        self._llm = None
        self.available = False


# ----------------------------------------------------------------------------
# Auto-test : prouve la contrainte GBNF si un modèle local est présent.
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    path = resolve_local_model()
    if not path:
        print("Aucun GGUF dans models/llm/ — dépose un modèle pour tester la contrainte.")
        raise SystemExit(0)
    llm = LocalLLM(mode="python", model_path=path)
    if not llm.available:
        raise SystemExit(1)
    print("\n--- Test contrainte GBNF (le modèle DOIT répondre une action valide) ---")
    prompt = ("L'utilisateur dit : « ouvre-moi le fichier rapport.pdf ». "
              "Réponds avec l'action à effectuer.\n")
    print("Sortie contrainte :", llm.complete_json(prompt, ACTION_GBNF))
