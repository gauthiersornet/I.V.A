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
"""Le cerveau LOCAL — un GGUF chargé par llama.cpp. § 7, § 18.1.

C'est le connecteur qui remplace, en partie, ce que le micro-LLM faisait : pas
le même objet — l'arbitre local décidait AVANT le sas, celui-ci est un cerveau
comme les autres, DERRIÈRE lui — mais la même idée de ne pas dépendre du réseau.

**Il est le seul à pouvoir tenir la garantie du § 7.3 sans réserve.** Une
session sans trace, chez Copilot, se mesure à une bascule dans une console
qu'un tiers contrôle ; ici, rien ne quitte la machine, et la promesse est vraie
par construction. C'est aussi le seul cas où l'on peut travailler sur un
dossier patient sans arbitrage — et c'est ce qui rend ce connecteur précieux
sur un poste hospitalier, bien plus que sa vitesse.

Deux décisions valent d'être écrites, parce qu'elles ne vont pas de soi.

**TROIS NIVEAUX D'APPEL D'OUTIL, ET L'ON PREND LE MEILLEUR DISPONIBLE.** Le
choix se fait à la déclaration du catalogue, sur ce que le GGUF chargé sait
faire — jamais sur son nom.

① **NATIF** (`natif.py`) — le gabarit embarqué présente le catalogue dans la
forme sur laquelle le modèle a été ENTRAÎNÉ. Aucune consigne de notre main ne
vaut ça : la nôtre lui demande une forme qu'il n'a jamais vue.
② **GRAMMAIRE** (`grammaire.py`) — notre protocole textuel, mais la trame est
inexprimable autrement que juste.
③ **TEXTUEL** (`protocole.py`) — notre protocole seul, le repli du repli.

**Ce que la mesure a montré, et pourquoi le natif ne se résume pas à passer
`tools=`.** Sur le poste, avec `tools=`, le gabarit présente bien le catalogue
et le modèle écrit un appel correct — mais dans `content`, en texte, et
`tool_calls` reste `null` : *la bibliothèque ne reparse pas*. Et dans le sens
inverse, le modèle ignore volontiers la balise que son propre gabarit demande,
répondant une clôture de code. Aucune des trois pièces ne suffit donc seule :
le gabarit choisit, la grammaire garantit la forme quand la balise s'ouvre,
et c'est NOTRE lecture — validée contre le catalogue — qui rattrape le reste.

Ce qui n'a pas changé : ce qu'on n'a pas su lire se DIT (invariant 4). Un appel
perdu en silence laisse le modèle attendre un résultat qui ne viendra pas.

**Le modèle ne se charge PAS à la construction**, mais à `demarrer()`. Charger
sept gigaoctets pendant qu'on construit un objet ferait tomber le registre sur
un délai, et un mod qui met deux minutes à démarrer serait indiscernable d'un
mod en panne (§ 6.3).
"""

from __future__ import annotations

import itertools
import logging
import threading
from pathlib import Path
from typing import Iterator, Optional, Sequence

from core import contrats as ct
# LE PROTOCOLE EST À CE CONNECTEUR — voir `protocole.py`. Ici il rétrécira
# à mesure que la grammaire prend le relais ; celui de Copilot, non.
from . import protocole as pt
from core.voix import filtre_parole as fp

from . import grammaire as gr
from . import natif as nf

logger = logging.getLogger("mod.ai.local")

DOSSIER_MODELES = "models/llm"
# Ce qu'on dit au modèle avant tout le reste. Court : un préambule de trois
# cents mots consomme du contexte sur chaque tour, et un petit modèle en
# oublie la fin.
SYSTEME = ("Tu es un assistant vocal. Réponds brièvement, en français, sans "
           "markdown ni URL — ta réponse sera PRONONCÉE.")

# ============================================================================
# LE RAISONNEMENT NE SE PRONONCE PAS
# ============================================================================
# Les modèles de raisonnement écrivent leur réflexion AVANT leur réponse, entre
# des balises, et un GGUF récent le fait presque toujours — Qwen, DeepSeek-R1,
# les Hermes. Rien ne les retirait : la synthèse lisait à voix haute « L'
# utilisateur demande… je dois d'abord vérifier… », c'est-à-dire la moitié du
# temps de parole passé sur ce qui ne le regarde pas.
#
# Ce sont des ZONES, exactement comme les trames de protocole, et le mécanisme
# existe déjà (`filtre_parole.sans_zones`). Elles se déclarent ICI parce que
# c'est le connecteur qui connaît son modèle (§ 7.2) — le corps n'a pas à
# savoir qu'un GGUF pense entre chevrons.
#
# Plusieurs conventions cohabitent selon les familles ; on les prend toutes,
# une marque absente ne coûte rien.
MARQUES_RAISONNEMENT = (
    ("<think>", "</think>"),
    ("<thinking>", "</thinking>"),
    ("<reasoning>", "</reasoning>"),
    ("<|begin_of_thought|>", "<|end_of_thought|>"),
)


def _ouverture(texte: str, depuis: int, ouvrants: Sequence[str]) -> int:
    """L'index de la PREMIÈRE ouverture de trame à partir de `depuis`, ou -1.

    `depuis` avance derrière chaque trame déjà traitée. Compter les occurrences,
    comme on le faisait, revenait au même tant qu'il n'y avait qu'une marque
    possible ; avec plusieurs, un compte ne dit plus LAQUELLE vient d'ouvrir,
    et l'on tronquerait au mauvais endroit.
    """
    trouve = -1
    for o in ouvrants:
        if not o:
            continue
        i = texte.find(o, depuis)
        if i >= 0 and (trouve < 0 or i < trouve):
            trouve = i
    return trouve


def _retenue(texte: str, pousse: int, ouvrants: Sequence[str]) -> int:
    """Jusqu'où l'on peut prononcer sans risquer d'entamer une trame.

    **On retient TOUTES les ouvertures, pas seulement les négligées**, et c'est
    une mesure qui l'a imposé. Se reposer sur le masque du débit pour la marque
    de protocole marchait tant qu'on lui poussait la marque ENTIÈRE ; dès qu'on
    s'arrête juste avant, il ne lui reste qu'un fragment — « <<<TOOLCA » — qui
    ne correspond à aucune paire qu'il connaisse, et il le prononce. Un fait,
    une règle : ce qui pourrait ouvrir une trame ne part pas à la synthèse.

    **Et l'on relâche dès que la suite disculpe.** Une accolade suivie d'autre
    chose qu'un guillemet n'ouvre aucune trame connue, un `<th` n'est pas un
    `<tool_call>` — les garder ferait taire tout le reste de la réponse.
    """
    if not ouvrants:
        return len(texte)
    i = max(pousse, 0)
    while i < len(texte):
        reste = texte[i:]
        for o in ouvrants:
            if not o or o[0] != texte[i]:
                continue
            if o.startswith(reste) or reste.startswith(o):
                return i
        i += 1
    return len(texte)


class Mod(ct.ConnecteurIA):
    ID = "local"

    # Le banc remplace la fabrique pour éprouver toute la mécanique sans
    # charger sept gigaoctets. Ce n'est pas un contournement : c'est la seule
    # façon d'avoir des critères qui tournent en une seconde.
    _FABRIQUE = None

    def __init__(self, config, hote):
        super().__init__(config, hote)
        self._llama = None
        self._ids = itertools.count(1)
        self._coupe = threading.Event()
        self._histoire: list[dict] = []
        self._outils: list[dict] = []
        # La grammaire est COMPILÉE UNE FOIS par catalogue : la construire à
        # chaque trame coûterait une conversion de schéma et une compilation
        # par appel d'outil, sur le fil qui fait attendre l'utilisateur.
        # `_faite` distingue « pas encore essayé » de « essayé, et il n'y en a
        # pas » — sans quoi on retenterait à chaque trame une compilation dont
        # on sait déjà qu'elle échoue.
        self._grammaire_compilee = None
        self._grammaire_faite = False
        # Le montage NATIF, quand le gabarit du GGUF sait présenter un
        # catalogue. `None` = on retombe sur le protocole textuel.
        self._natif = None
        # Pourquoi la dernière génération s'est arrêtée, et combien de
        # raisonnement elle a écrit. Relevés au passage : `finish_reason`
        # n'arrive que sur le dernier bloc et ne se redemande pas.
        self._derniere_fin = ""
        self._raisonne = 0
        self.motif_absence = ""

    # ------------------------------------------------------------------
    @classmethod
    def schema_config(cls):
        # Le manifeste porte déjà le schéma : le répéter ici garantirait qu'un
        # jour les deux ne disent plus la même chose (invariant 8, appliqué au
        # code). Le registre lit le manifeste quand la classe n'en déclare pas.
        return []

    def rafraichir(self, cle: str):
        """Les GGUF présents. Un relevé qui ne trouve rien le DIT (§ 6.5)."""
        if cle not in ("gguf", "mmproj"):
            return None
        dossier = self._racine() / DOSSIER_MODELES
        if not dossier.is_dir():
            return [], ""
        noms = sorted(p.name for p in dossier.glob("*.gguf"))
        if cle == "mmproj":
            noms = [n for n in noms if "mmproj" in n.lower()]
        else:
            noms = [n for n in noms if "mmproj" not in n.lower()]
        return noms, (noms[0] if noms else "")

    def _racine(self) -> Path:
        try:
            return Path(self.hote.workspace()).parent
        except Exception:                                     # noqa: BLE001
            return Path.cwd()

    # ------------------------------------------------------------------
    def demarrer(self) -> tuple[bool, str]:
        """Charge le modèle. **Un échec est un refus clair, pas une panne.**"""
        nom = str(self.hote.reglage("gguf", "") or "")
        if not nom:
            return False, ("aucun modèle choisi — dépose un .gguf dans "
                           f"{DOSSIER_MODELES} et relève la liste (⟳)")
        chemin = self._racine() / DOSSIER_MODELES / nom
        if not chemin.is_file():
            return False, f"« {nom} » est introuvable dans {DOSSIER_MODELES}"

        # Par la CLASSE, jamais par l'instance : `self._FABRIQUE` lierait la
        # fonction en méthode et lui passerait `self` en premier argument — un
        # piège de Python qui ne se voit qu'à l'appel.
        fabrique = self.__class__._FABRIQUE or _charger_llama
        try:
            self._llama = fabrique(
                chemin=str(chemin),
                mmproj=self._chemin_mmproj(),
                contexte=int(self.hote.reglage("contexte", 8192) or 8192),
                couches_gpu=int(self.hote.reglage("couches_gpu", -1) or -1),
                fils=int(self.hote.reglage("fils", 0) or 0))
        except ImportError as e:
            return False, (f"llama-cpp-python n'est pas installé ({e}) — la "
                           "dépendance est VÉRIFIÉE, jamais installée en "
                           "silence")
        except Exception as e:                                # noqa: BLE001
            return False, f"le modèle n'a pas pu être chargé : {e}"
        self._histoire = [{"role": "system", "content": SYSTEME}]
        return True, f"« {nom} » chargé"

    def _chemin_mmproj(self) -> Optional[str]:
        nom = str(self.hote.reglage("mmproj", "") or "")
        if not nom:
            return None
        p = self._racine() / DOSSIER_MODELES / nom
        return str(p) if p.is_file() else None

    def fermer(self) -> None:
        self._coupe.set()
        moteur, self._llama = self._llama, None
        if moteur is not None and hasattr(moteur, "close"):
            try:
                moteur.close()
            except Exception:                                 # noqa: BLE001
                pass

    def etat(self) -> dict:
        return {"charge": self._llama is not None,
                "tours": len(self._histoire)}

    # ------------------------------------------------------------------
    def garanties(self) -> dict:
        """**Vrai par construction** : rien ne quitte la machine.

        Les autres connecteurs mesurent cette garantie sur un service qu'ils ne
        contrôlent pas. Celui-ci n'a rien à mesurer — et c'est précisément ce
        qui le rend utile là où les autres ne peuvent pas aller.
        """
        return {"sans_trace": True, "local": True}

    def capacites_media(self) -> dict:
        """Sans projecteur d'images, ce cerveau ne VOIT pas.

        Le déclarer permet au corps de convertir (image → description) ou
        d'annoncer la pièce comme non transmise (§ 7.4) — au lieu de l'envoyer
        et de laisser le modèle décrire de mémoire ce qu'il n'a pas reçu.
        """
        return {"texte": "natif",
                "image": "natif" if self._chemin_mmproj() else "non",
                "fichier": "non"}

    def limites(self) -> dict:
        return {"contexte": int(self.hote.reglage("contexte", 8192) or 8192),
                "images_par_tour": 1 if self._chemin_mmproj() else 0}

    # ------------------------------------------------------------------
    def declarer_outils(self, outils: list[dict]) -> tuple[bool, str]:
        """Chez un cerveau local, déclarer ne coûte RIEN — c'est un préambule.

        Pas de conversation à mener, pas de fichier à téléverser : on garde la
        liste et on la cadre à chaque tour. L'échec n'est donc pas un état
        transitoire mais une impossibilité franche.
        """
        if self._llama is None:
            return False, "le modèle n'est pas chargé"
        self._outils = list(outils or [])
        # LA GRAMMAIRE SE RECOMPILE AVEC LE CATALOGUE, et se jette avec lui.
        # La garder d'un catalogue à l'autre contraindrait les appels aux
        # outils d'hier : un outil décoché resterait exprimable, un outil neuf
        # deviendrait impossible à nommer — et rien à l'écran ne le dirait.
        self._grammaire_compilee = None
        self._grammaire_faite = False
        self._natif = None
        if not self._outils:
            return True, "aucun outil — cerveau en conversation seule"

        # ---- TROIS NIVEAUX, DU MEILLEUR AU PIRE, ET ON PREND LE PREMIER ----
        #
        # ① NATIF : le gabarit embarqué du GGUF présente le catalogue dans la
        #    forme sur laquelle le modèle a été ENTRAÎNÉ. Aucune consigne de
        #    notre main ne vaut ça — la nôtre lui demande quelque chose qu'il
        #    n'a jamais vu. On ne l'active que si le gabarit sait le faire ET
        #    si la grammaire compile : le natif SANS grammaire ne vaudrait
        #    rien, puisque la bibliothèque ne reparse pas la réponse (mesuré).
        # ② GRAMMAIRE : notre protocole textuel, mais la trame est
        #    inexprimable autrement que juste.
        # ③ TEXTUEL : notre protocole seul. Le repli du repli.
        gab = nf.gabarit(self._llama)
        mrq = nf.marques(gab) if nf.sait_appeler(gab) else ()
        gram = nf.compiler(self._outils, mrq[0][1]) if mrq else None
        if mrq and gram is not None:
            # PAS DE CONSIGNE TEXTUELLE EN NATIF. La poser en plus du gabarit
            # ferait voir au modèle DEUX catalogues dans deux formes, et lui
            # demanderait de choisir laquelle honorer — c'est le meilleur moyen
            # de n'en honorer aucune correctement.
            self._natif = {"marques": mrq, "grammaire": gram,
                           "outils": nf.outils_json(self._outils),
                           "noms": [o.get("nom") for o in self._outils]}
            self._histoire = [{"role": "system", "content": SYSTEME}]
            return True, (f"{len(self._outils)} outil(s) déclarés au GABARIT "
                          f"du modèle — appel natif, marques {mrq[0][0]}")
        self._histoire = [{"role": "system",
                           "content": SYSTEME + "\n\n" + pt.consigne(self._outils)}]
        return True, f"{len(self._outils)} outil(s) déclarés en préambule"

    def envoyer(self, tour: ct.Tour) -> Iterator[ct.Evenement]:
        self._coupe.clear()
        self._histoire.append({"role": "user",
                               "content": _message(tour)})
        yield from self._produire()

    def repondre_outils(self, resultats) -> Iterator[ct.Evenement]:
        """Renvoyer un résultat PRODUIT la suite (§ 7.1).

        Les résultats sont groupés en un seul message : chez un cerveau local le
        coût n'est pas le réseau mais le CONTEXTE, et trois messages de service
        en consomment trois fois plus qu'un.
        """
        if self._natif:
            # UN MESSAGE DE RÔLE `tool` PAR RÉSULTAT : le gabarit l'entoure
            # lui-même de ce qu'il attend — `<tool_response>` chez Qwen. On
            # ne fabrique pas cette enveloppe : c'est LUI qui sait ce que le
            # modèle a vu à l'entraînement.
            self._histoire.extend(nf.message_resultat(resultats))
        else:
            corps = "\n".join(pt.resultat_texte(i, r) for i, r in resultats)
            self._histoire.append({"role": "user", "content": corps})
        yield from self._produire()

    def rejouable_a_vide(self) -> bool:
        """OUI. Rejouer ne coûte qu'une génération, et rien n'est parti
        ailleurs : l'histoire est en mémoire, aucun message n'a quitté la
        machine. C'est exactement le cas où le rejeu est gratuit."""
        return True

    def interrompre_tour(self) -> None:
        """Barge-in — RÉVERSIBLE. La génération s'arrête au prochain jeton."""
        self._coupe.set()

    def reconnecter(self) -> tuple[bool, str]:
        self.fermer()
        return self.demarrer()

    # ------------------------------------------------------------------
    # Combien de trames contraintes on accepte de produire dans un même tour.
    # Une salve d'outils en compte plusieurs ; au-delà, ce n'est plus une
    # salve, c'est une boucle — et chaque passe coûte une génération.
    TRAMES_MAX = 6

    def _produire(self) -> Iterator[ct.Evenement]:
        """Le cœur : générer, dire au fil de l'eau, extraire les appels.

        **DEUX RÉGIMES, ET C'EST LE POINT.** La prose se génère LIBREMENT :
        aucune grammaire, donc aucune perte de fluidité ni de vitesse, et le
        débit continue de rendre des phrases complètes au fil de l'eau. Dès que
        le modèle ouvre une trame, on bascule sur une génération CONTRAINTE
        (`grammaire.py`) qui rend l'appel malformé inexprimable, puis on repart
        libre.

        Ce que ça retire, sur un modèle local : le nom d'outil approché, le
        guillemet manquant, la marque de fin oubliée. Chacun coûtait un
        aller-retour de correction, parfois le tour entier — et sur un petit
        modèle, ces presque-réussites sont la règle plutôt que l'exception.
        """
        if self._llama is None:
            yield ct.Fin("le modèle n'est pas chargé")
            return

        # LE DÉBIT MASQUE LES DEUX SORTES DE ZONES : les trames de protocole,
        # et le RAISONNEMENT du modèle. Les secondes ne se prononcent pas — un
        # modèle de raisonnement écrit sa réflexion avant sa réponse, et la
        # synthèse la lisait à voix haute.
        # EN NATIF, LES MARQUES SONT CELLES DU GABARIT — lues dans le modèle,
        # pas écrites par nous. Masquer les nôtres laisserait prononcer les
        # siennes : la synthèse dirait « tool call name poste point écran ».
        nat = self._natif
        marques = tuple(nat["marques"]) if nat else pt.MARQUES
        debit = fp.Debit(marques + MARQUES_RAISONNEMENT)
        self._derniere_fin, self._raisonne = "", 0
        # LA GRAMMAIRE SE DEMANDE UNE FOIS, AVANT DE COMMENCER, et elle décide
        # du régime. Sans elle, on reprend EXACTEMENT le chemin d'avant : une
        # seule passe libre, de bout en bout. Une contrainte indisponible ne
        # doit rien changer d'autre que la sûreté de la trame — surtout pas
        # découper la génération en deux, ce qui ferait jeter la trame que le
        # modèle vient d'écrire pour la lui redemander sans contrainte.
        grammaire = nat["grammaire"] if nat else self._grammaire()
        texte = ""
        try:
            if grammaire is None:
                flux = self._jetons()
                try:
                    for jeton in flux:
                        if self._coupe.is_set():
                            break
                        texte += jeton
                        for phrase in debit.pousser(jeton):
                            yield ct.Parole(phrase)
                finally:
                    flux.close()
            else:
                # `ecrit` est le porteur du texte produit : un générateur ne
                # peut pas RENDRE une valeur en plus de ce qu'il émet, et
                # mêler l'état aux événements ferait un flux dont chaque
                # consommateur devrait trier les deux.
                ecrit: list[str] = []
                yield from self._deux_regimes(
                    debit, grammaire, ecrit, marques[0][0], marques[0][1],
                    nf.OUVERTURES_NEGLIGEES if nat else ())
                texte = "".join(ecrit)
        except Exception as e:                                # noqa: BLE001
            # Une panne de génération n'emporte pas le tour : ce qui a déjà
            # été dit reste dit, et le motif remonte à l'orchestrateur.
            logger.warning("🧠 génération interrompue : %s", e)
            yield ct.Fin(f"la génération a échoué : {e}", code=ct.CODE_RESEAU)
            return

        fin_de_phrase = debit.reste()
        if fin_de_phrase:
            yield ct.Parole(fin_de_phrase)

        self._histoire.append({"role": "assistant", "content": texte})
        if self._raisonne:
            logger.info("🧠 %d signes de raisonnement écartés — ils ne se "
                        "prononcent pas", self._raisonne)

        if nat:
            # LE CATALOGUE SERT DE FILTRE, et c'est lui qui rend sûre la
            # lecture des formes négligées — la clôture de code, l'objet nu.
            # Mesuré : à qui son gabarit demande une balise, un petit modèle
            # répond « ```json { … } ``` ». Perdre l'appel pour l'habillage
            # serait le punir d'une faute de forme qu'il ne saurait pas voir.
            appels, motifs = nf.appels(texte, marques,
                                       lambda: next(self._ids), nat["noms"])
        else:
            appels, fautives = pt.appels(texte, lambda: next(self._ids))
            motifs = [pt.erreur_texte(t) for t in fautives]

        # ---- UNE RÉPONSE TRONQUÉE N'A PLUS D'APPELS EXÉCUTABLES ------------
        #
        # Heurter la limite de jetons coupe la réponse OÙ ELLE EN ÉTAIT. Un
        # appel d'outil qui s'y trouve peut être complet en apparence et faux
        # en fait — un argument amputé, une liste refermée par la grammaire
        # plutôt que par l'intention. On ne l'exécute pas : la moitié d'une
        # intention n'est pas une intention, et on ne rattrape pas une frappe
        # partie ni un courriel envoyé.
        #
        # On le DIT au modèle plutôt que de laisser croire à un refus : il
        # redemandera, plus court.
        if self._derniere_fin == "length" and appels:
            logger.warning("🧠 réponse TRONQUÉE — %d appel(s) écarté(s) : un "
                           "appel coupé peut être complet en apparence et faux "
                           "en fait", len(appels))
            self._histoire.append({"role": "user", "content": (
                "[réponse tronquée] Elle a heurté la limite de jetons, et les "
                "appels d'outils qu'elle contenait n'ont PAS été exécutés — "
                "un appel coupé n'est pas exécutable sans danger. Reprends "
                "plus court.")})
            appels = []

        for m in motifs:
            # Ce qu'on n'a pas su lire se DIT : une trame ignorée en silence
            # laisse le modèle croire que son appel a eu lieu.
            logger.info("🧠 trame illisible : %s", m)
            self._histoire.append({"role": "user", "content": m})
        for a in appels:
            yield a

        # ---- ET UN FLUX VIDE SE NOMME ------------------------------------
        #
        # Rien de prononcé, aucun appel : le modèle n'a rien produit. C'était
        # rendu comme une fin ordinaire, et le tour paraissait avoir eu lieu.
        # Le nommer permet au corps de décider — ici, de rejouer.
        if self._coupe.is_set():
            yield ct.Fin("interrompu", code=ct.CODE_COUPE)
        elif self._derniere_fin == "length":
            yield ct.Fin("réponse tronquée sur la limite de jetons",
                         code=ct.CODE_TRONQUE)
        elif not texte.strip() and not appels:
            yield ct.Fin("le modèle n'a rien produit", code=ct.CODE_VIDE)
        else:
            yield ct.Fin("")

    def _deux_regimes(self, debit, grammaire, ecrit: list,
                      ouvrant: str = "", fermant: str = "",
                      negliges: Sequence[str] = ()) -> Iterator:
        """Prose LIBRE, trame CONTRAINTE, et l'on alterne. § 7.2.

        N'est employé que lorsqu'une grammaire existe : sans elle, le
        connecteur reste sur son unique passe libre — voir `_produire`.

        Le texte produit s'accumule dans `ecrit`, que l'appelant relit à la
        fin. Un générateur ne peut pas rendre une valeur en plus de ce qu'il
        émet, et mêler l'état aux événements ferait un flux dont chaque
        consommateur devrait trier les deux.

        `ouvrant` est la marque qui fait basculer : la nôtre en protocole
        textuel, CELLE DU GABARIT en natif. Elle se passe en argument parce
        que le régime ne dépend pas du protocole mais du modèle chargé — et
        la citer en dur ici ferait guetter une marque que le modèle n'écrit
        pas, donc ne jamais contraindre.

        **ET LE MODÈLE N'OUVRE PAS TOUJOURS LA MARQUE.** Mesuré sur le poste :
        à qui son propre gabarit demande `<tool_call>`, un petit modèle répond
        un objet JSON nu. `negliges` sont ces ouvertures-là — elles font
        basculer exactement comme la vraie, et l'on RÉÉCRIT la marque du
        gabarit à leur place, pour que tout ce qui suit soit du terrain connu.

        **CE QUI POURRAIT DEVENIR UNE TRAME NE SE PRONONCE PAS AVANT D'ÊTRE
        FIXÉ.** Sans cette retenue, le premier jeton d'un objet nu part à la
        synthèse avant que la seconde le révèle : mesuré, on entendait
        « accolade name poste point écran ». Le masque du débit ne peut rien
        pour ça — il efface entre deux marques, et il n'y en a pas. On retient
        donc à partir du premier signe qui pourrait ouvrir une trame, et on ne
        relâche que lorsqu'il est prouvé innocent.
        """
        ouvrant = ouvrant or pt.MARQUE_DEBUT
        fermant = fermant or pt.MARQUE_FIN
        ouvrants = (ouvrant,) + tuple(negliges or ())
        texte, zones, depuis, pousse = "", 0, 0, 0
        derniere = ""
        while True:
            # ---- ① LA PROSE, LIBRE, jusqu'à la marque d'ouverture ---------
            #
            # ON DÉTECTE LA MARQUE DANS LE TEXTE, pas par `stop`. Un `stop`
            # rend la main exactement comme une fin de réponse — les deux
            # donnent `finish_reason: "stop"` — et l'on ne saurait pas lequel
            # des deux vient d'arriver. Le texte, lui, ne ment pas.
            trouve = -1
            flux = self._jetons(amorce=texte)
            try:
                for jeton in flux:
                    if self._coupe.is_set():
                        break
                    texte += jeton
                    trouve = _ouverture(texte, depuis, ouvrants)
                    if trouve >= 0:
                        break
                    sur = _retenue(texte, pousse, ouvrants)
                    if sur > pousse:
                        for phrase in debit.pousser(texte[pousse:sur]):
                            yield ct.Parole(phrase)
                        pousse = sur
            finally:
                # Un générateur de llama.cpp abandonné en cours garde son
                # état ; on le referme plutôt que d'attendre le ramasse-
                # miettes, qui le ferait à un moment qu'on ne choisit pas.
                flux.close()
            # CE QUI ÉTAIT RETENU ET QUI N'ÉTAIT RIEN se dit quand même : la
            # réponse est finie, l'accolade gardée en réserve n'ouvrait aucune
            # trame, et la garder serait avaler une fin de phrase.
            if trouve < 0 and pousse < len(texte) and not self._coupe.is_set():
                for phrase in debit.pousser(texte[pousse:]):
                    yield ct.Parole(phrase)
                pousse = len(texte)
            if trouve < 0 or self._coupe.is_set():
                break
            if pousse < trouve:
                for phrase in debit.pousser(texte[pousse:trouve]):
                    yield ct.Parole(phrase)
                pousse = trouve
            if zones >= self.TRAMES_MAX:
                logger.info("🧠 %d trames dans un seul tour — on s'arrête là",
                            self.TRAMES_MAX)
                break

            # ---- ② LA TRAME, CONTRAINTE ----------------------------------
            #
            # ON TRONQUE JUSTE APRÈS LA MARQUE. Un jeton peut déborder —
            # « <<<TOOLCALL {"js » d'un seul coup — et la grammaire, elle,
            # repart de sa RACINE : reprise sur un JSON déjà commencé, elle
            # exigerait une seconde trame complète à la suite, et l'on
            # obtiendrait deux appels là où le modèle en voulait un.
            #
            # Le débordement jeté sera réécrit par la passe contrainte.
            #
            # ET L'OUVERTURE NÉGLIGÉE EST REMPLACÉE PAR CELLE DU GABARIT. Le
            # modèle a écrit `{"` ; on écrit `<tool_call>` à la place, et la
            # grammaire — qui exige la marque de FERMETURE — refermera
            # proprement. Sans cette normalisation, la trame vivrait dans une
            # forme qui n'a ni début ni fin repérables, et tout ce qui la lit
            # ensuite devrait connaître les deux.
            texte = texte[:trouve] + ouvrant
            depuis = len(texte)
            pousse = max(pousse, len(texte))
            zones += 1

            # RIEN DE LA TRAME NE VA AU DÉBIT. Le masque saurait l'effacer
            # quand elle est balisée ; il ne saurait pas pour une forme
            # négligée, et deux règles pour un seul fait finissent toujours par
            # diverger. On ne lui donne donc pas ce qui ne se prononce pas.
            flux = self._jetons(grammaire=grammaire, amorce=texte)
            try:
                for jeton in flux:
                    if self._coupe.is_set():
                        break
                    texte += jeton
            finally:
                flux.close()
            # ON NE REPREND LA PAROLE QU'APRÈS LA FERMETURE. Une grammaire
            # bien faite s'arrête à la marque de fin, et rien ne suit ; mais
            # « rien ne suit » est une croyance sur le moteur, pas un fait
            # observé. Si quelque chose suit, c'est de la prose — et la taire
            # ferait perdre la conclusion du tour.
            j = texte.find(fermant, depuis) if fermant else -1
            trame = texte[depuis:(j + len(fermant)) if j >= 0 else len(texte)]
            depuis = pousse = (j + len(fermant)) if j >= 0 else len(texte)

            # LA MÊME TRAME DEUX FOIS N'EST PAS UNE SALVE, C'EST UNE BOUCLE.
            # Mesuré sur le poste : ayant appelé un outil, un petit modèle
            # relit sa propre réponse et réécrit le même appel — cinq passes
            # contraintes payées pour un seul appel, et autant de secondes
            # d'attente. `TRAMES_MAX` finissait par l'arrêter, mais bien trop
            # tard. La lecture dédoublonne déjà ; ici on cesse de PRODUIRE.
            if trame and trame == derniere:
                logger.info("🧠 trame identique à la précédente — c'est une "
                            "boucle, pas une salve : on s'arrête là")
                break
            derniere = trame
            logger.info("🧠 trame %d contrainte — malformée était impossible",
                        zones)
            if self._coupe.is_set():
                break
        ecrit.append(texte)

    def _grammaire(self):
        """La grammaire des trames, compilée une fois. `None` = sans contrainte.

        `None` n'est pas une panne : c'est « on générera librement », ce que le
        connecteur a toujours su faire. Une contrainte indisponible — llama.cpp
        d'une version plus ancienne, un schéma qu'il refuse — ne doit pas
        coûter la capacité d'appeler un outil. Elle rend l'appel sûr ; elle ne
        le permet pas.
        """
        if not self._grammaire_faite:
            self._grammaire_faite = True
            self._grammaire_compilee = gr.compiler(self._outils)
            logger.info("🧠 grammaire des trames : %s",
                        "compilée" if self._grammaire_compilee is not None
                        else "indisponible — appels non contraints")
        return self._grammaire_compilee

    def _jetons(self, *, grammaire=None, arret: Optional[list] = None,
                amorce: str = "") -> Iterator[str]:
        """Le flux de jetons du moteur. **Deux usages, un seul chemin.**

        `grammaire` contraint l'échantillonnage — voir `grammaire.py` : seuls
        les jetons qui peuvent prolonger une trame valide sont autorisés.
        `arret` interrompt la génération sur une chaîne, ce qui sert à
        s'arrêter PILE sur la marque d'ouverture.

        `amorce` est ce qu'on a déjà écrit et qu'il faut prolonger : llama.cpp
        n'a pas de « continue » sur un chat, on remet donc le début de la
        réponse comme message d'assistant. Le cache de contexte fait le reste,
        et la reprise ne coûte pas un second calcul du prompt.
        """
        messages = list(self._histoire)
        if amorce:
            messages.append({"role": "assistant", "content": amorce})
        kw = {}
        # LE CATALOGUE PART PAR LE GABARIT, pas par une consigne. C'est
        # `tools=` qui déclenche la section « # Tools » du gabarit embarqué,
        # celle que le modèle a vue à l'entraînement.
        if self._natif:
            kw["tools"] = self._natif["outils"]
            kw["tool_choice"] = "auto"
        if grammaire is not None:
            kw["grammar"] = grammaire
        if arret:
            kw["stop"] = list(arret)
        flux = self._llama.create_chat_completion(
            messages=messages, stream=True,
            temperature=float(self.hote.reglage("temperature", 0.4) or 0.4),
            max_tokens=int(self.hote.reglage("max_jetons", 1024) or 1024),
            **kw)
        for bloc in flux:
            try:
                choix = bloc["choices"][0]
                delta = choix.get("delta") or {}
                morceau = delta.get("content")
            except (KeyError, IndexError, TypeError):
                continue
            # POURQUOI ÇA S'ARRÊTE, RELEVÉ AU PASSAGE. `finish_reason` n'arrive
            # que sur le dernier bloc et ne se redemande pas : ne pas le lire
            # ici, c'est ne plus jamais pouvoir distinguer « le modèle a fini »
            # de « on a heurté la limite de jetons » — et un appel d'outil
            # tronqué reste alors exécutable.
            fin = choix.get("finish_reason") if isinstance(choix, dict) else None
            if fin:
                self._derniere_fin = str(fin)
            # LE RAISONNEMENT PEUT ARRIVER PAR UN CHAMP À PART, selon le
            # gabarit : `reasoning_content` plutôt qu'entre balises. On le
            # relève pour le journal et on ne l'émet PAS — il ne se prononce
            # pas, et le débit n'a pas à le filtrer s'il ne le reçoit jamais.
            pensee = delta.get("reasoning_content") if isinstance(delta, dict) \
                else None
            if pensee:
                self._raisonne += len(pensee)
            if morceau:
                yield morceau


def _message(tour: ct.Tour) -> str:
    """Le tour, en un message. Les pièces sont DÉJÀ passées au sas (§ 7.1)."""
    morceaux = []
    if tour.consigne_systeme:
        morceaux.append(tour.consigne_systeme)
    for p in tour.pieces or ():
        if p.genre == ct.TEXTE and p.texte:
            entete = p.preambule or f"[{p.origine or 'pièce'}]"
            morceaux.append(f"{entete}\n{p.texte}")
        else:
            # Une image sans projecteur n'aurait pas dû arriver jusqu'ici : le
            # corps interroge `capacites_media()` avant (§ 7.4). Si elle est
            # là quand même, on le DIT plutôt que de faire semblant.
            morceaux.append(f"[{p.genre} « {p.nom} » — non lisible par ce "
                            "cerveau]")
    if tour.texte:
        morceaux.append(tour.texte)
    return "\n\n".join(m for m in morceaux if m)


def _charger_llama(*, chemin: str, mmproj: Optional[str], contexte: int,
                   couches_gpu: int, fils: int):
    """Le vrai chargement. Isolé pour que le banc puisse s'en passer."""
    from llama_cpp import Llama

    kw = dict(model_path=chemin, n_ctx=contexte, n_gpu_layers=couches_gpu,
              verbose=False)
    if fils:
        kw["n_threads"] = fils
    if mmproj:
        # La vision passe par un gestionnaire de chat dédié : sans lui, le
        # mmproj est chargé et jamais consulté — un réglage qui s'affiche et
        # n'agit pas (§ 11.2, invariant 2).
        from llama_cpp.llama_chat_format import Llava15ChatHandler
        kw["chat_handler"] = Llava15ChatHandler(clip_model_path=mmproj,
                                                verbose=False)
    return Llama(**kw)
