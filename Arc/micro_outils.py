#!/usr/bin/env python3
"""
Catalogue des outils du micro-LLM — signatures et POIGNÉES (§ H, étage 2).

Le § F ferme le contenu (le micro-LLM référence, il ne transporte pas) ; le § H
ferme les **arguments**. Un argument de directive n'est jamais une chaîne libre :
c'est une **poignée**, un identifiant choisi parmi les données que l'algorithme
possède à l'instant de l'appel, et énuméré dans la grammaire (§ H.2). Un chemin
halluciné, un champ inexistant, une valeur hors options deviennent alors
*inexprimables au sampler*, pas rejetés après coup.

Ce module ne détient QUE le catalogue et son invariant. La construction de la
grammaire — l'intersection des cinq facteurs et l'énumération des poignées — vit
dans `micro_grammaire.py`. Le moteur de règles (étage 5) consommera les deux.

Cinq sources de poignées, fermées (§ H.2) :

    piece      → les pièces réellement en file      (pp_texte_courant, capture_1420…)
    fichier    → les fichiers candidats du workspace (« le rapport de mars »)
    champ      → les champs d'interface réglables    (+ valeur ∈ options du champ)
    sujet      → les clés de CONFIG_HELP             (sujet d'assistance)
    evenement  → les événements armables du catalogue

L'invariant H.1, vérifié par `valider_catalogue()` : un argument LIBRE (texte du
modèle) n'est permis que sur un outil à débouché VOIX (`ask`/`explain`). Partout
ailleurs, la sortie du micro-LLM est une référence, pas de la génération.
"""

from typing import Dict, List

# Les sources de poignées (§ H.2). Fermé : un type hors liste est un bug.
# « element » : un nœud interactif de la page pilotée (bouton, champ, lien),
# énuméré depuis l'arbre d'accessibilité — le copilote navigateur (§ P) s'en sert
# pour faire DÉSIGNER un élément sans jamais halluciner de sélecteur.
SOURCES_POIGNEE = ("piece", "fichier", "champ", "sujet", "evenement", "element",
                   "bloc")

# Les types d'argument reconnus par la grammaire.
#   poignee → identifiant énuméré à l'appel depuis une des SOURCES_POIGNEE
#   enum    → un ensemble fermé de valeurs, fixé au catalogue
#   libre   → texte du modèle, BORNÉ, réservé à la voix (exception H.1)
TYPES_ARG = ("poignee", "enum", "libre")

# Borne d'un argument libre : la voix n'a pas besoin de romans, et un petit
# modèle en décodage glouton part en répétition si on ne le borne pas (leçon
# des grammaires JSON permissives, cf. l'historique de micro_llm v1).
BORNE_LIBRE = 240


def _poignee(source: str, requis: bool = True) -> dict:
    assert source in SOURCES_POIGNEE, source
    return {"type": "poignee", "source": source, "requis": requis}


def _enum(valeurs, requis: bool = True) -> dict:
    return {"type": "enum", "valeurs": tuple(valeurs), "requis": requis}


def _libre(requis: bool = True, borne: int = BORNE_LIBRE) -> dict:
    return {"type": "libre", "requis": requis, "borne": borne}


# ----------------------------------------------------------------------------
# Le catalogue
# ----------------------------------------------------------------------------
# Chaque outil déclare :
#   args            : {nom → signature}
#   voix (option)   : True si son débouché est la VOIX (autorise l'arg libre)
#   couple          : "champ_valeur" pour l'outil « set » — champ ET sa valeur
#                     sont couplés (valeur ∈ options DU champ choisi), ce que la
#                     grammaire matérialise par une alternative PAR champ.
#   exige (option)  : capacités que le BACKEND doit offrir (§ F.5, facteur 4) —
#                     joindre une image ne rime à rien si le principal ne voit pas.
#   terminal        : clôt la boucle de la règle sans autre effet.
#
# Représentatif, pas définitif : le catalogue réel se fige aux étages 6-7. Ce
# qui compte ici, c'est qu'il exerce CHAQUE type de poignée et l'exception voix.
OUTILS: Dict[str, dict] = {
    # --- flux : agir sur le pipeline de conversation ---
    "flux.transmettre": {
        "libelle": "Transmettre au cerveau vocal",
        "moments": ("avant",),
        # Poignée FACULTATIVE : transmettre tel quel, ou en joignant une pièce
        # déjà en file. Jamais de texte réécrit ici — une réécriture serait du
        # contenu du modèle vers un pipeline, ce que H.1 interdit.
        "args": {"piece": _poignee("piece", requis=False)},
    },
    "flux.permission": {
        "libelle": "Trancher une autorisation",
        "moments": ("avant",),
        "args": {"decision": _enum(("accorder", "refuser", "demander"))},
    },
    # --- pièces : joindre ce qui est déjà en file (référence, pas contenu) ---
    "presse_papier.joindre": {
        "libelle": "Joindre le presse-papier en file",
        "moments": ("avant",),
        "args": {},
    },
    "presse_papier.joindre_image": {
        "libelle": "Joindre l'IMAGE en file",
        "moments": ("avant",),
        # Facteur 4 : inutile si le cerveau principal ne sait pas voir.
        "exige": ("vlm_general",),
        "args": {},
    },
    "fichiers.joindre": {
        "libelle": "Joindre un fichier cité à l'oral",
        "moments": ("avant",),
        # Poignée OBLIGATOIRE : le modèle choisit dans la liste courte des
        # candidats que l'algo a déjà appariés — il n'invente pas de nom.
        "args": {"fichier": _poignee("fichier")},
    },
    # --- interface : proposer un réglage (champ + valeur couplés) ---
    "set": {
        "libelle": "Proposer un réglage",
        "couple": "champ_valeur",
        "args": {},                      # structure produite depuis contexte.champs
    },
    "appli.aide": {
        "libelle": "Ouvrir l'aide d'un sujet",
        "args": {"sujet": _poignee("sujet")},
    },
    # --- copilote navigateur (§ P) : désigner un élément de la page ---
    "element.choisir": {
        "libelle": "Désigner l'élément visé",
        # Poignée OBLIGATOIRE : le modèle choisit dans la liste courte des
        # éléments interactifs énumérés par l'app — jamais un sélecteur inventé.
        "args": {"element": _poignee("element")},
    },
    # --- armement d'une règle dormante ---
    "attendre": {
        "libelle": "Attendre un geste de l'utilisateur",
        "args": {"evenement": _poignee("evenement")},
    },
    # --- l'exception H.1 : texte libre du modèle, débouché VOIX ---
    "ask": {
        "libelle": "Poser une question à l'utilisateur",
        "voix": True,
        # 120 et non 240 : ce qui est PARLÉ doit rester court. Un petit modèle
        # remplit tout ce qu'on lui laisse — « Bien sûr ! Je suis ravi de… »
        # est une dérive de longueur, pas une dérive de sens, et elle se borne.
        "args": {"texte": _libre(borne=120)},
    },
    "explain": {
        "libelle": "Expliquer à l'utilisateur",
        "voix": True,
        "args": {"texte": _libre()},
    },
    # --- dictée : ARMER un débouché, jamais transporter le texte ---
    #
    # Le micro-LLM ne recopie pas ce qu'il a entendu (§ F.1) : il arme un
    # canal, et l'application y écrit la transcription du tour SUIVANT, mot
    # pour mot. D'où deux phases, et d'où l'absence totale d'argument de
    # contenu ici.
    "dictee.armer_presse_papier": {
        "libelle": "Se préparer à recevoir une dictée (presse-papier)",
        "moments": ("avant",),
        # La PORTÉE se décide à l'armement, d'après la formulation :
        #   « saisis ma prochaine phrase »  → une_phrase
        #   « je te dicte… »                → jusqu'à un ordre d'arrêt
        # La décider une fois coûte moins qu'un tri à chaque tour, et
        # supprime le besoin de dire « stop » dans le cas courant.
        "args": {"portee": _enum(("une_phrase", "jusqu_a_stop"))},
        "risque": "ecriture",
    },
    "dictee.armer_clavier": {
        "libelle": "Se préparer à recevoir une dictée (frappe clavier)",
        "moments": ("avant",),
        # `execution` et non `ecriture` : taper va dans la fenêtre qui a le
        # FOCUS, ce n'est ni local ni réversible. § Q.1 — l'arbitre ne peut
        # pas l'accorder seul, et ce n'est jamais couvert par « pour tous ».
        # La PORTÉE se décide à l'armement, d'après la formulation :
        #   « saisis ma prochaine phrase »  → une_phrase
        #   « je te dicte… »                → jusqu'à un ordre d'arrêt
        # La décider une fois coûte moins qu'un tri à chaque tour, et
        # supprime le besoin de dire « stop » dans le cas courant.
        "args": {"portee": _enum(("une_phrase", "jusqu_a_stop"))},
        "risque": "execution",
    },
    "dictee.armer_fichier": {
        "libelle": "Se préparer à recevoir une dictée (fichier)",
        "moments": ("avant",),
        # La PORTÉE se décide à l'armement, d'après la formulation :
        #   « saisis ma prochaine phrase »  → une_phrase
        #   « je te dicte… »                → jusqu'à un ordre d'arrêt
        # La décider une fois coûte moins qu'un tri à chaque tour, et
        # supprime le besoin de dire « stop » dans le cas courant.
        "args": {"portee": _enum(("une_phrase", "jusqu_a_stop"))},
        "risque": "ecriture",
    },
    # Le TRI, tour par tour. Aucun argument : le modèle dit seulement « ceci
    # est de la dictée » ou « ceci met fin à la dictée ». Le texte, lui, est
    # écrit par l'application depuis la transcription — il ne repasse jamais
    # par la sortie du modèle.
    "dictee.saisir": {
        "libelle": "Écrire ce tour dans le débouché armé",
        "args": {},
        # La signature humaine a eu lieu à l'ARMEMENT, et sa portée est la
        # session de dictée plus la garde de fenêtre. Signer chaque phrase
        # rendrait la dictée inutilisable — ce qui reviendrait à ne pas
        # l'avoir.
        "risque": "ecriture",
    },
    "dictee.arreter": {
        "libelle": "Mettre fin à la dictée",
        "args": {},
        "risque": "lecture",
    },
    "dictee.arreter_et_relancer": {
        "libelle": "Mettre fin à la dictée ET réanalyser ce tour",
        # « Ok, arrête la saisie, je veux que tu fasses ceci » : un seul énoncé
        # qui clôt ET demande autre chose. Le tour est remis EN AMONT (§ L.2) —
        # pas en aval — parce qu'il doit repasser par le routage : le contexte
        # a changé entre-temps, précisément parce que la dictée vient de finir.
        "args": {},
        "risque": "lecture",
    },
    # --- descente : redéposer un extrait de la réponse (§ C-2) ---
    "presse_papier.ecrire": {
        "libelle": "Redescendre un bloc dans le presse-papier",
        "moments": ("apres",),
        # Poignée OBLIGATOIRE sur les blocs que le CODE a extraits de la
        # réponse. Le modèle DÉSIGNE lequel redescend ; il ne le recopie pas —
        # un 3B qui retranscrit 40 lignes de SQL en hallucine une partie, et
        # ici l'utilisateur collerait le résultat sans le relire.
        "args": {"bloc": _poignee("bloc")},
        "risque": "ecriture",
        "annonce": "Je le mets dans ton presse-papier.",
    },
    # --- capture d'écran : le mode vient de la config, pas du modèle ---
    "ecran.capturer": {
        "libelle": "Capturer l'écran et le joindre",
        "moments": ("avant",),
        # Aucun argument : le MODE (plein / validé / partiel) et le régime de
        # confidentialité sont des réglages utilisateur. Les exposer au modèle
        # lui permettrait de contourner une validation que l'utilisateur a
        # demandée.
        "args": {},
        "exige": ("vlm_general",),
        "risque": "lecture",
        "annonce": "Je prends une capture.",
    },
    # --- clôture ---
    "fin": {
        "libelle": "Terminer",
        "terminal": True,
        "args": {},
    },
}

# Annonces vocales GABARISÉES (§ H.1) — le modèle n'y contribue pas. Zéro
# latence ajoutée, zéro dérive possible : un micro-LLM muet par défaut, qui
# PEUT dire ce qu'il fait, jamais ce qu'il pense.
ANNONCES = {
    "flux.transmettre": "",                     # le cas nominal reste muet
    "flux.permission": "",                      # l'arbitrage se voit à l'écran
    "presse_papier.joindre": "Je joins ton presse-papier.",
    "presse_papier.joindre_image": "Je joins l'image copiée.",
    "presse_papier.ecrire": "Je le mets dans ton presse-papier.",
    "dictee.armer_presse_papier": "",     # le nœud « question » parle à la place
    "dictee.armer_clavier": "",
    "dictee.armer_fichier": "",
    "dictee.saisir": "",                  # le nœud « ecrire » a sa rotation
    "dictee.arreter": "",
    "dictee.arreter_et_relancer": "",
    "fichiers.joindre": "Je joins le fichier.",
    "ecran.capturer": "Je prends une capture.",
    "set": "Je te propose un réglage.",
    "appli.aide": "J'ouvre l'aide.",
    "element.choisir": "",
    "attendre": "J'attends ton geste.",
    "ask": "", "explain": "", "fin": "",
}

# Classe de risque par outil (§ Q.1) — en CODE, jamais dans le JSON : c'est
# elle qui décide si l'arbitre peut accorder seul, elle ne doit pas être
# éditable par un descripteur.
RISQUES = {
    "flux.transmettre": "lecture",
    "flux.permission": "ecriture",
    "presse_papier.joindre": "lecture",
    "presse_papier.joindre_image": "lecture",
    "presse_papier.ecrire": "ecriture",
    "dictee.armer_presse_papier": "ecriture",
    "dictee.armer_clavier": "execution",
    "dictee.armer_fichier": "ecriture",
    "dictee.saisir": "ecriture",
    "dictee.arreter": "lecture",
    "dictee.arreter_et_relancer": "lecture",
    "fichiers.joindre": "lecture",
    "ecran.capturer": "lecture",
    "set": "ecriture",
    "appli.aide": "lecture",
    "element.choisir": "lecture",
    "attendre": "lecture",
    "ask": "lecture", "explain": "lecture", "fin": "lecture",
}


# Les outils que réclame le CERVEAU PRINCIPAL — pas ceux du micro-LLM.
#
# Distinction facile à manquer et lourde de conséquences : la variable
# `outil_risque` de l'événement `permission_demandee` (§ E.6) classe l'outil que
# CLAUDE demande à utiliser (Bash, Write, WebFetch…), lequel n'est évidemment
# pas au catalogue du micro-LLM. Confondre les deux tables ferait tomber
# n'importe quelle demande d'autorisation en « destruction », donc en
# validation orale systématique — l'arbitrage deviendrait inutile.
RISQUES_PRINCIPAL = {
    # lecture
    "Read": "lecture", "Glob": "lecture", "Grep": "lecture",
    "NotebookRead": "lecture", "TodoWrite": "lecture", "ls": "lecture",
    # écriture
    "Write": "ecriture", "Edit": "ecriture", "MultiEdit": "ecriture",
    "NotebookEdit": "ecriture", "fichiers.ecrire": "ecriture",
    # exécution
    "Bash": "execution", "BashOutput": "execution", "KillShell": "execution",
    "Task": "execution", "Agent": "execution",
    # réseau
    "WebFetch": "reseau", "WebSearch": "reseau",
    "gros_llm.demander": "reseau", "courriel.envoyer": "destruction",
}


def annonce(nom: str) -> str:
    """La phrase FIXE de cet outil. Vide = rien à dire (§ H.1)."""
    return ANNONCES.get(nom, "")


def risque(nom: str) -> str:
    """Classe de risque d'un outil, du micro-LLM OU du cerveau principal.

    Inconnu des deux tables ⇒ « destruction » : fail-closed. Hors de portée de
    l'arbitre, jamais éligible au « pour tous », signature humaine à chaque
    fois. Un outil qu'on n'a pas classé n'est pas « probablement inoffensif ».
    """
    if nom in RISQUES:
        return RISQUES[nom]
    if nom in RISQUES_PRINCIPAL:
        return RISQUES_PRINCIPAL[nom]
    # Un serveur MCP tiers peut exposer n'importe quoi : on ne présume rien.
    return "destruction"


def valider_catalogue(catalogue: Dict[str, dict] = None) -> List[str]:
    """Anomalies du catalogue. Vide = sain. Le contrôle qui compte : H.1.

    Un argument LIBRE sur un outil qui n'est pas à débouché voix serait une
    porte ouverte à de la génération vers un pipeline — exactement le trou que
    le § F/H ferme. On le refuse ici, à froid, plutôt que de le découvrir en
    production. On vérifie aussi que chaque poignée pointe une source connue et
    que les types d'argument sont ceux que la grammaire sait rendre.
    """
    catalogue = catalogue if catalogue is not None else OUTILS
    pbs: List[str] = []
    for nom, spec in catalogue.items():
        voix = bool(spec.get("voix"))
        for arg, sig in spec.get("args", {}).items():
            t = sig.get("type")
            if t not in TYPES_ARG:
                pbs.append(f"« {nom}.{arg} » : type « {t} » inconnu "
                           f"(attendu {', '.join(TYPES_ARG)}).")
                continue
            if t == "libre" and not voix:
                pbs.append(f"« {nom}.{arg} » : argument LIBRE sur un outil sans "
                           f"débouché voix — interdit par H.1.")
            if t == "poignee" and sig.get("source") not in SOURCES_POIGNEE:
                pbs.append(f"« {nom}.{arg} » : source de poignée "
                           f"« {sig.get('source')} » inconnue.")
            if t == "enum" and not sig.get("valeurs"):
                pbs.append(f"« {nom}.{arg} » : enum sans valeurs.")
        if spec.get("couple") and spec["couple"] != "champ_valeur":
            pbs.append(f"« {nom} » : couplage « {spec['couple']} » inconnu.")
        # Les deux tables annexes doivent couvrir TOUT le catalogue : un outil
        # sans annonce serait muet sans qu'on l'ait décidé, et un outil sans
        # classe de risque tomberait en « destruction » — donc inutilisable.
        if nom not in ANNONCES:
            pbs.append(f"« {nom} » : aucune annonce vocale déclarée "
                       f"(mettre \"\" pour un outil volontairement muet).")
        if nom not in RISQUES:
            pbs.append(f"« {nom} » : aucune classe de risque déclarée (§ Q.1).")
    for nom in set(ANNONCES) | set(RISQUES):
        if nom not in catalogue:
            pbs.append(f"« {nom} » : annoncé ou classé, mais absent du catalogue.")
    return pbs


if __name__ == "__main__":
    pbs = valider_catalogue()
    print(f"Catalogue : {len(OUTILS)} outils, {len(pbs)} anomalie(s)")
    for pb in pbs:
        print("  -", pb)
