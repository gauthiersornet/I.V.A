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
"""Les MODÈLES posés sur le disque — les relever pour qu'on les CHOISISSE. § 6.5.

Pendant de `core/peripheriques.py`, pour ce qui ne se débranche pas. Le geste
est le même — offrir une liste plutôt qu'une saisie — et le motif aussi : un
chemin tapé à la main a l'air juste et ne désigne rien. `models/whisper-fast-
bas`, une lettre en moins, et l'application démarre en cherchant un dossier
absent ; hors ligne, elle ne démarre plus du tout, et le seul indice est un nom
qui se lit correctement à l'écran. Les noms de ces dossiers suivent une
logique, et une logique se relève.

**Ce qui est relevé est ce qui sera écrit.** On rend le chemin RELATIF à
l'installation, jamais un libellé décoré. `peripheriques.lister()` a tranché
pareil pour les micros — le nom seul, jamais « 1 · ReSpeaker » — parce
qu'autrement il faut redécouper une chaîne au chargement, et un jour quelqu'un
mettra un tiret dans le nom d'un dossier. Un chemin qui sort de l'installation
est rendu tel quel : le raccourcir fabriquerait un relatif qui désigne autre
chose, ce que `_relativiser()` de `core/config.py` a déjà payé une fois.

**Rien de ce qui est relevé n'est obligatoire.** Un poste sans `models/` rend
des listes vides, le champ le dit, et le reste de l'application tourne —
exactement comme `peripheriques` sans `sounddevice`. Aucune fonction d'ici ne
lève : une liste vide, jamais une exception, parce qu'un écran de réglages qui
refuse de s'ouvrir est le plus sûr moyen de ne pas pouvoir corriger le réglage
qui l'a fait tomber.

**La liste ne fait pas la loi.** Un modèle rangé ailleurs — `D:\\modeles\\
whisper-large` — ne figure dans aucun relevé. Ce n'est pas d'ici qu'on le
protège : on ne sait pas ce qui est réglé. C'est l'appelant qui réinjecte la
valeur courante (`panneau.injecter_valeur_courante`), et la raison est écrite
là-bas.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("core.modeles")

# Le rangement du dépôt (`docs/architecture_modulaire.md`) : les modèles sous
# `models/`, les extraits de voix sous le dossier des empreintes.
MODELES, VOIX = "models", "mes_voix"


def racine_installation() -> Path:
    """La racine, déduite de la place de ce fichier — `core/` en est le fils.

    Le relevé sert aussi AVANT qu'une configuration existe (premier démarrage,
    banc lancé à sec) ; exiger un `Config` pour lister un dossier ferait
    dépendre l'écran de réglages de ce qu'il est justement en train de régler.
    Quand un `Config` est là, c'est SA racine qui prime : elle sait où
    l'installation se trouve, y compris lancée depuis un autre répertoire.
    """
    return Path(__file__).resolve().parents[1]


def _racine(cfg=None) -> Path:
    r = getattr(cfg, "racine", None)
    return Path(r) if r else racine_installation()


def _sous(racine: Path, chemin: Path) -> str:
    """Le chemin tel qu'il sera ÉCRIT : relatif à l'installation, en « / ».

    **Sans résoudre d'abord.** Un `models/whisper-fast-turbo` qui serait un lien
    vers un autre disque se serait vu écrire sous son ADRESSE RÉELLE : le
    réglage désignerait alors le disque plutôt que l'installation, et déplacer
    celle-ci ne suffirait plus. On garde le chemin tel qu'on l'a parcouru, et
    l'on ne résout que pour rattraper une racine écrite autrement (casse,
    nom court Windows).
    """
    for base, p in ((racine, chemin), (racine.resolve(), chemin.resolve())):
        try:
            return p.relative_to(base).as_posix()
        except (ValueError, OSError):
            continue
    # Hors de l'installation — un `models/` sur un autre disque, un partage.
    # On rend l'absolu tel quel : il FONCTIONNE, là où un relatif fabriqué
    # désignerait un dossier qui n'existe pas (§ 11.2).
    return str(chemin)


def _entrees(dossier: Path, motif: str, *, dossiers: bool) -> list[Path]:
    """Ce que `dossier` contient, trié — et RIEN quand il n'existe pas.

    Le premier démarrage n'a pas de `models/`, et une exception ici empêcherait
    l'écran de réglages de s'ouvrir : c'est-à-dire d'aller désigner les modèles
    qu'on vient d'installer ailleurs.
    """
    try:
        return sorted(p for p in dossier.glob(motif)
                      if (p.is_dir() if dossiers else p.is_file()))
    except OSError as e:                                      # noqa: BLE001
        logger.info("📦 %s illisible (%s) — rien de relevé", dossier, e)
        return []


def transcription(racine: Path) -> list[str]:
    """Les dossiers Whisper RÉELLEMENT chargeables.

    Deux rangements coexistent, comme dans l'archive : `models/whisper-fast-*`,
    déposé à la main, et le cache HuggingFace, rempli par un téléchargement.

    **On exige `model.bin`, et ce n'est pas une précaution théorique.** Le cache
    garde volontiers les métadonnées d'un modèle dont le poids n'est jamais
    arrivé — et c'est le cas sur ce poste : les deux
    `models--Systran--faster-whisper-*` du cache n'ont pas leur `model.bin`.
    Les proposer, c'est promettre un modèle qui échouera au chargement ; en
    mode hors ligne, qui échouera définitivement. Le contrôle en écarte donc
    deux ici, et n'en laisse passer aucun de faux.
    """
    trouves, vus = [], set()

    def _ajouter(dossier: Path) -> None:
        if not (dossier / "model.bin").is_file():
            return
        # Le même modèle peut être atteint par deux chemins (un lien dans
        # `models/`, la source dans le cache) ; le proposer deux fois ferait
        # choisir entre deux lignes identiques.
        cle = str(dossier.resolve()).lower()
        if cle in vus:
            return
        vus.add(cle)
        trouves.append(_sous(racine, dossier))

    for d in _entrees(racine / MODELES, "whisper-fast-*", dossiers=True):
        _ajouter(d)
    cache = racine / MODELES / "huggingface" / "hub"
    for d in _entrees(cache, "models--*--faster-whisper-*", dossiers=True):
        for instantane in _entrees(d / "snapshots", "*", dossiers=True):
            _ajouter(instantane)
    return trouves


def voix_piper(racine: Path) -> list[str]:
    """Les voix Piper posées — un fichier `.onnx` par voix.

    `rglob` plutôt que `glob` : `python -m piper.download_voices --data-dir
    models/piper` dépose à plat, mais une voix rangée à la main l'est souvent
    dans un sous-dossier à son nom, et ne pas la voir ferait croire qu'elle
    n'est pas installée.
    """
    return [_sous(racine, f)
            for f in _entrees(racine / MODELES / "piper", "**/*.onnx",
                              dossiers=False)]


def references(racine: Path, dossier: str = VOIX) -> list[str]:
    """Les extraits de voix à cloner — les `.wav` du dossier des empreintes.

    C'est le même dossier que les signatures (`core.voices_dir`), et c'est
    voulu : on clone la voix de quelqu'un qu'on a déjà enrôlé. Les `.npz` du
    carnet n'y sont pas — ce sont des vecteurs, pas du son.
    """
    return [_sous(racine, f)
            for f in _entrees(racine / (dossier or VOIX), "*.wav",
                              dossiers=False)]


def voix_kokoro(racine: Path) -> list[str]:
    """Les voix Kokoro en cache — relevé PARTAGÉ avec le moteur.

    Le moteur a déjà ce relevé (`SyntheseKokoro.voix()`), et il doit rester le
    même des deux côtés : deux relevés qui divergent, et l'on choisit à l'écran
    une voix que le moteur ne trouvera pas au premier mot.

    L'import est protégé comme `_sd()` chez les périphériques : le paquet de
    synthèse n'est pas une dépendance de l'écran de réglages, et son absence
    donne une liste vide, pas une panne.
    """
    try:
        from core.voix.moteurs.synthese import voix_kokoro_en_cache
    except Exception as e:                                    # noqa: BLE001
        logger.info("📦 pas de moteur de synthèse (%s) — aucune voix Kokoro "
                    "listée", e)
        return []
    return voix_kokoro_en_cache(racine)


def _avec_aucune(trouvees: list[str]) -> list[str]:
    """Une ligne VIDE en tête, pour les deux champs où vide veut dire quelque
    chose.

    « Aucune voix de référence » est un CHOIX : XTTS garde alors sa voix
    d'origine, et Piper dit clairement qu'il n'a rien à charger. Sans cette
    ligne, une liste en lecture seule n'offrirait plus aucun moyen d'y REVENIR
    une fois qu'on en a choisi une — on aurait remplacé une saisie libre par
    une porte à sens unique.

    Rien de trouvé ⇒ rien du tout, pas une liste d'une seule ligne blanche :
    le champ reste alors « en attente », donc saisissable, et c'est la porte de
    sortie de qui range ses voix ailleurs.
    """
    return [""] + trouvees if trouvees else []


def rafraichir(cle: str, cfg=None) -> Optional[tuple[list, str]]:
    """Ce que le montage et le bouton ⟳ appellent pour les champs de MODÈLE.

    `None` pour toute autre clé : c'est l'aiguillage qui dit « ce n'est pas à
    moi », et il laisse `peripheriques` répondre pour les siens. Rendre une
    liste vide à la place ferait passer « je ne m'occupe pas de ce champ » pour
    « il n'y a rien sur ce poste », et le champ afficherait une liste morte.

    **Le second membre — la valeur par défaut — est toujours vide, et c'est
    délibéré.** Chez les périphériques il vaut « ce que le système utiliserait »
    ; ici, il n'existe pas d'équivalent. Proposer d'office `mes_voix/*.wav` à
    `xtts_reference` mettrait le CLONAGE DE VOIX en route sans que personne ne
    l'ait demandé : le champ vide veut dire « XTTS garde sa voix d'origine », et
    c'est un choix, pas un oubli. Un relevé ne doit jamais changer un réglage,
    seulement montrer ce qu'on peut choisir.
    """
    racine = _racine(cfg)
    if cle == "whisper_path":
        return transcription(racine), ""
    if cle == "piper_voice":
        return _avec_aucune(voix_piper(racine)), ""
    if cle == "xtts_reference":
        dossier = VOIX
        if cfg is not None:
            try:
                dossier = str(cfg.lire("core.voices_dir", VOIX) or VOIX)
            except Exception:                                 # noqa: BLE001
                dossier = VOIX
        return _avec_aucune(references(racine, dossier)), ""
    if cle == "kokoro_voice":
        return voix_kokoro(racine), ""
    return None


__all__ = ["rafraichir", "transcription", "voix_piper", "references",
           "voix_kokoro", "racine_installation", "MODELES", "VOIX"]
