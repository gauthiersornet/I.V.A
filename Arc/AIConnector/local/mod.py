#!/usr/bin/env python3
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

**Le protocole d'outils est TEXTUEL** (`core/outils/protocole_textuel.py`),
même quand le GGUF prétend savoir appeler des fonctions. Un gabarit de
conversation qui déclare `tools` ne les gère pas toujours : selon la
quantisation et le gabarit embarqué, l'appel sort en JSON malformé, en texte
libre, ou pas du tout — et il sort en SILENCE. Le protocole textuel est plus
verbeux et il se vérifie : une trame illisible se dit (invariant 4). Le jour où
l'on mesure qu'un modèle donné fait mieux en natif, c'est un réglage à ajouter,
pas une supposition à faire.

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
from typing import Iterator, Optional

from core import contrats as ct
from core.outils import protocole_textuel as pt
from core.voix import filtre_parole as fp

logger = logging.getLogger("mod.ai.local")

DOSSIER_MODELES = "models/llm"
# Ce qu'on dit au modèle avant tout le reste. Court : un préambule de trois
# cents mots consomme du contexte sur chaque tour, et un petit modèle en
# oublie la fin.
SYSTEME = ("Tu es un assistant vocal. Réponds brièvement, en français, sans "
           "markdown ni URL — ta réponse sera PRONONCÉE.")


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
        if not self._outils:
            return True, "aucun outil — cerveau en conversation seule"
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
        corps = "\n".join(pt.resultat_texte(i, r) for i, r in resultats)
        self._histoire.append({"role": "user", "content": corps})
        yield from self._produire()

    def interrompre_tour(self) -> None:
        """Barge-in — RÉVERSIBLE. La génération s'arrête au prochain jeton."""
        self._coupe.set()

    def reconnecter(self) -> tuple[bool, str]:
        self.fermer()
        return self.demarrer()

    # ------------------------------------------------------------------
    def _produire(self) -> Iterator[ct.Evenement]:
        """Le cœur : générer, dire au fil de l'eau, extraire les appels."""
        if self._llama is None:
            yield ct.Fin("le modèle n'est pas chargé")
            return

        debit = fp.Debit(pt.MARQUES)
        brut = []
        try:
            for jeton in self._jetons():
                if self._coupe.is_set():
                    break
                brut.append(jeton)
                for phrase in debit.pousser(jeton):
                    yield ct.Parole(phrase)
        except Exception as e:                                # noqa: BLE001
            # Une panne de génération n'emporte pas le tour : ce qui a déjà
            # été dit reste dit, et le motif remonte à l'orchestrateur.
            logger.warning("🧠 génération interrompue : %s", e)
            yield ct.Fin(f"la génération a échoué : {e}")
            return

        fin_de_phrase = debit.reste()
        if fin_de_phrase:
            yield ct.Parole(fin_de_phrase)

        texte = "".join(brut)
        self._histoire.append({"role": "assistant", "content": texte})

        appels, fautives = pt.appels(texte, lambda: next(self._ids))
        for t in fautives:
            # Ce qu'on n'a pas su lire se DIT : une trame ignorée en silence
            # laisse le modèle croire que son appel a eu lieu.
            logger.info("🧠 trame illisible : %s", t.erreur)
            self._histoire.append({"role": "user",
                                   "content": pt.erreur_texte(t)})
        for a in appels:
            yield a
        yield ct.Fin("interrompu" if self._coupe.is_set() else "")

    def _jetons(self) -> Iterator[str]:
        """Le flux de jetons du moteur, quel qu'il soit."""
        flux = self._llama.create_chat_completion(
            messages=list(self._histoire), stream=True,
            temperature=float(self.hote.reglage("temperature", 0.4) or 0.4),
            max_tokens=int(self.hote.reglage("max_jetons", 1024) or 1024))
        for bloc in flux:
            try:
                delta = bloc["choices"][0].get("delta") or {}
                morceau = delta.get("content")
            except (KeyError, IndexError, TypeError):
                continue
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
