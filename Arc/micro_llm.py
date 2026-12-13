#!/usr/bin/env python3
"""
Descripteur de comportement du MICRO-LLM — catalogue, génération, validation.

Le micro-LLM (second cerveau, cf. local_llm.py) n'a pas de comportement codé en
dur : il est piloté par un document JSON qui dit QUAND il intervient, QUOI lui
demander, et CE QU'IL PEUT APPELER. Ce module détient la source de vérité de ce
format — l'interface s'en sert pour proposer des cases à cocher, le moteur pour
exécuter, et les deux pour valider.

Trois notions et rien d'autre (voir docs/micro_llm.md) :
  • ÉVÉNEMENT : ce qui vient de se produire, et les variables qu'il publie ;
  • RÈGLE     : « à tel événement, demande ceci, avec ces outils autorisés » ;
  • OUTIL     : une capacité que l'APPLICATION exécute pour le modèle.

Le micro-LLM n'émet jamais de texte libre : sa sortie est toujours un appel de
fonction, contraint par une grammaire GBNF construite à partir des seuls outils
autorisés par la règle en cours. Un outil interdit n'est pas « refusé » — il est
inatteignable, le sampler en masque les tokens.
"""

import collections
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, List, Optional

logger = logging.getLogger("micro_llm")
ROOT = Path(__file__).parent

VERSION = 1

# ----------------------------------------------------------------------------
# Variables — ce que le prompt peut interpoler
# ----------------------------------------------------------------------------
# Disponibles quel que soit le déclencheur.
VARIABLES_COMMUNES = {
    "horodatage":   "Date et heure de l'événement",
    "locuteur":     "Nom de la voix identifiée, ou « Inconnu »",
    "workspace":    "Chemin du dossier de travail de l'agent",
    "conversation": "Les derniers tours de la conversation",
    "config":       "Résumé des réglages courants de l'application",
}

# ----------------------------------------------------------------------------
# Événements — quand une règle peut se déclencher, et ce qu'elle reçoit
# ----------------------------------------------------------------------------
EVENEMENTS = {
    "prompt_utilisateur": {
        "libelle": "Une demande part vers le cerveau vocal",
        "moments": ("avant",),
        "variables": {"user_prompt": "La demande de l'utilisateur, transcrite"},
    },
    "reponse_llm": {
        "libelle": "Le cerveau vocal a fini de répondre",
        "moments": ("apres",),
        "variables": {"reponse_llm": "La réponse produite",
                      "user_prompt": "La demande qui l'a provoquée"},
    },
    "permission_demandee": {
        "libelle": "Le cerveau vocal réclame une autorisation d'outil",
        "moments": ("avant",),
        # Pas de « justification » : le SDK n'en transmet aucune. Déclarer une
        # variable toujours vide reviendrait à amputer le prompt en silence.
        # Le contexte utile vient de {{conversation}}, qui est commun.
        "variables": {"outil": "Nom de l'outil demandé",
                      "arguments": "Arguments de l'appel, résumés"},
    },
    "presse_papier_change": {
        "libelle": "Un TEXTE a été copié",
        "moments": ("immediat",),
        "variables": {"presse_papier": "Le texte copié",
                      "presse_papier_type": "toujours « texte » ici",
                      "attente": "Ce que le micro-LLM avait réclamé (si armé)"},
    },
    "presse_papier_image": {
        "libelle": "Une IMAGE a été copiée (capture d'écran, illustration)",
        "moments": ("immediat",),
        # Événement distinct du texte, et autorisé séparément : une capture
        # d'écran copiée n'expose pas du tout la même chose qu'un mot.
        "variables": {"image": "Chemin de l'image enregistrée",
                      "attente": "Ce que le micro-LLM avait réclamé (si armé)"},
    },
    "capture_ecran": {
        "libelle": "Une capture d'écran vient d'être prise",
        "moments": ("immediat",),
        # Pas de « ecran_texte » : il n'y a pas d'OCR dans ce projet. Déclarer
        # une variable qu'on ne saurait pas remplir la rendrait vide en
        # silence — c'est un modèle de vision qui lit le texte, depuis l'image.
        "variables": {"image": "Chemin de la capture (exige un mmproj)"},
    },
    "fichier_depose": {
        "libelle": "Un fichier est glissé dans l'application",
        "moments": ("immediat",),
        "variables": {"fichier": "Chemin du fichier",
                      "fichier_ext": "Son extension",
                      "fichier_texte": "Son texte extrait (documents)"},
    },
    "courriel_recu": {
        "libelle": "Un courriel non lu est détecté",
        "moments": ("immediat",),
        "variables": {"courriel_objet": "Objet", "courriel_de": "Expéditeur",
                      "courriel_corps": "Corps du message"},
    },
    "micro_coupe": {
        "libelle": "L'utilisateur coupe son micro",
        "moments": ("immediat",), "variables": {},
    },
    "micro_actif": {
        "libelle": "L'utilisateur rétablit son micro",
        "moments": ("immediat",), "variables": {},
    },
    "voix_inconnue": {
        "libelle": "Une voix hors carnet s'est stabilisée",
        "moments": ("immediat",),
        "variables": {"voix_id": "Identifiant provisoire de la voix",
                      "voix_duree_s": "Durée de parole cumulée"},
    },
    "silence": {
        "libelle": "Plus personne ne parle depuis un moment",
        "moments": ("immediat",), "variables": {},
    },
    "demande_aide": {
        "libelle": "L'utilisateur demande de l'aide sur l'application",
        "moments": ("immediat",),
        "variables": {"user_prompt": "Sa demande, transcrite"},
    },
    "session_demarree": {
        "libelle": "La session démarre",
        "moments": ("immediat",), "variables": {},
    },
    "session_arretee": {
        "libelle": "La session s'arrête",
        "moments": ("immediat",), "variables": {},
    },
}

# ----------------------------------------------------------------------------
# Outils — ce que le micro-LLM peut appeler, et l'application exécuter
# ----------------------------------------------------------------------------
# `arguments` porte la SIGNATURE : elle contraint la grammaire, donc le modèle
# ne peut pas inventer un champ ni en oublier un obligatoire.
# `moments` (facultatif) restreint les outils qui agissent sur le pipeline.
OUTILS = {
    # --- presse-papier ---
    "presse_papier.lire": {
        "libelle": "Lire le presse-papier",
        "description": "Renvoie le contenu actuel du presse-papier.",
        "arguments": {},
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "presse_papier.ecrire": {
        "libelle": "Écrire dans le presse-papier",
        "description": "Place un texte COURT dans le presse-papier (une "
                       "commande, une valeur, une adresse). Pour un bloc de "
                       "code entier, préférer « presse_papier.copier_bloc » : "
                       "recopier fidèlement est fragile.",
        "arguments": {"texte": {"type": "string", "requis": True,
                                "description": "Le texte à placer"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True,
                    "annonce": "Je place le résultat dans le presse-papier."},
    },
    "presse_papier.joindre": {
        "libelle": "Joindre le presse-papier à la demande",
        "description": "Remonte le contenu du presse-papier vers le grand "
                       "modèle, JOINT à la demande en cours. À utiliser quand "
                       "l'utilisateur y fait référence (« regarde mon "
                       "presse-papier »). Le contenu est attaché par "
                       "l'application : tu n'as rien à recopier.",
        "arguments": {"pourquoi_joindre": {
            "type": "string", "requis": False, "court": True,
            "description": "Ce qu'il faut en faire, en une phrase"}},
        "moments": ("avant",),
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "Je joins ton presse-papier."},
    },
    "presse_papier.joindre_image": {
        "libelle": "Joindre l'IMAGE du presse-papier",
        "description": "Remonte l'IMAGE copiée (capture d'écran, illustration) "
                       "vers le grand modèle, après le filtre de "
                       "confidentialité. À utiliser quand l'utilisateur parle "
                       "de sa CAPTURE ou de son IMAGE — et non de son texte "
                       "copié, qui relève de « presse_papier.joindre ».",
        "arguments": {},
        "moments": ("avant",),
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "Je regarde l'image que tu as copiée."},
    },
    "presse_papier.copier_bloc": {
        "libelle": "Copier un bloc de la réponse",
        "description": "Place dans le presse-papier le N-ième bloc de code de "
                       "la réponse du grand modèle (1 = le premier). "
                       "L'application le prélève telle quelle — aucun risque "
                       "de recopie approximative.",
        "arguments": {"index": {"type": "number", "requis": False,
                                "description": "Numéro du bloc, 1 par défaut"}},
        "moments": ("apres",),
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "Je te le mets dans le presse-papier."},
    },
    # --- écran ---
    "ecran.capturer": {
        "libelle": "Capturer l'écran et le joindre",
        "description": "Prend une capture de l'écran, la fait passer par la "
                       "confidentialité configurée (description locale ou "
                       "caviardage), puis la joint à la demande en cours. "
                       "L'application s'occupe de tout : rien à recopier.",
        "arguments": {},
        "moments": ("avant", "immediat"),
        "defauts": {"confirmation": "messagebox", "vocaliser": True,
                    "annonce": "Je regarde ton écran."},
    },
    "ecran.localiser": {
        "libelle": "Localiser un élément à l'écran",
        "description": "Renvoie les coordonnées de clic d'un élément décrit en "
                       "langage naturel. Exige un modèle de vision.",
        "arguments": {"cible": {"type": "string", "requis": True,
                                "description": "L'élément cherché, en clair"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True,
                    "annonce": "Je cherche « {{cible}} » à l'écran."},
    },
    # --- fichiers du workspace ---
    "fichiers.lister": {
        "libelle": "Lister les fichiers",
        "description": "Liste les fichiers d'un dossier, sous la racine autorisée.",
        "arguments": {"dossier": {"type": "string", "requis": False,
                                  "description": "Sous-dossier, vide = racine"}},
        "defauts": {"confirmation": "aucune", "vocaliser": False,
                    "racine": "workspace"},
    },
    "fichiers.joindre": {
        "libelle": "Joindre un fichier cité à l'oral",
        "description": "Retrouve dans le dossier de travail le fichier dont "
                       "l'utilisateur vient de parler, et le joint à sa "
                       "demande après le filtre de confidentialité. Donne le "
                       "nom tel qu'il l'a prononcé — la recherche est "
                       "tolérante aux approximations de la transcription.",
        "arguments": {"nom": {"type": "string", "requis": True, "court": True,
                              "description": "Le nom entendu, même approximatif"}},
        "moments": ("avant", "immediat"),
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "Je vais chercher {{nom}}."},
    },
    "fichiers.lire": {
        "libelle": "Lire un fichier",
        "description": "Renvoie le texte d'un fichier, sous la racine autorisée.",
        "arguments": {"chemin": {"type": "string", "requis": True,
                                 "description": "Chemin relatif à la racine"}},
        "defauts": {"confirmation": "aucune", "vocaliser": False,
                    "racine": "workspace"},
    },
    "fichiers.ecrire": {
        "libelle": "Écrire un fichier",
        "description": "Crée ou remplace un fichier, sous la racine autorisée.",
        "arguments": {"chemin": {"type": "string", "requis": True,
                                 "description": "Chemin relatif à la racine"},
                      "contenu": {"type": "string", "requis": True,
                                  "description": "Le contenu à écrire"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True,
                    "racine": "workspace", "annonce": "J'écris dans {{chemin}}."},
    },
    # --- courriel ---
    "courriel.lister": {
        "libelle": "Lister les courriels",
        "description": "Liste les courriels récents ou non lus.",
        "arguments": {"non_lus": {"type": "boolean", "requis": False,
                                  "description": "Se limiter aux non lus"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True},
    },
    "courriel.lire": {
        "libelle": "Lire un courriel",
        "description": "Renvoie le corps d'un courriel identifié.",
        "arguments": {"id": {"type": "string", "requis": True,
                             "description": "Identifiant du message"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True},
    },
    # --- les autres cerveaux, et la voix ---
    "gros_llm.demander": {
        "libelle": "Passer la main au cerveau vocal",
        "description": "Transmet une question au grand modèle, qui répondra à "
                       "voix haute par le tour normal. Le micro-LLM ne reçoit "
                       "PAS la réponse : il passe le relais et s'arrête là.",
        "arguments": {"question": {"type": "string", "requis": True,
                                   "description": "Ce qu'il faut faire ; la "
                                   "matière (texte collé, document) est "
                                   "jointe par l'application"}},
        # Terminal : la main est passée, insister n'apporterait rien et
        # remplirait la file des tours de questions redondantes.
        "terminal": True,
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "Je demande au grand modèle."},
    },
    "voix.dire": {
        "libelle": "Parler à l'utilisateur",
        "description": "Fait prononcer un texte par la synthèse vocale.",
        "arguments": {"texte": {"type": "string", "requis": True,
                                "description": "Ce qu'il faut dire"}},
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    # --- l'application elle-même ---
    "appli.aide": {
        "libelle": "Guider dans l'application",
        "description": "Ouvre l'onglet d'un sujet de configuration et le met en "
                       "évidence (cf. config_help.py).",
        "arguments": {"sujet": {"type": "string", "requis": True,
                                "description": "Clé du sujet d'aide"}},
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "appli.regler": {
        "libelle": "Proposer un réglage",
        "description": "Propose une valeur pour un champ de configuration. "
                       "L'utilisateur valide — jamais imposé.",
        "arguments": {"champ": {"type": "string", "requis": True,
                                "description": "Nom du paramètre"},
                      "valeur": {"type": "string", "requis": True,
                                 "description": "Valeur proposée"}},
        "defauts": {"confirmation": "messagebox", "vocaliser": True,
                    "annonce": "Je propose de régler {{champ}} sur {{valeur}}."},
    },
    # --- armement d'une règle dormante ---
    "attendre": {
        "libelle": "Attendre un geste de l'utilisateur",
        "description": "Arme une règle « sur_invitation » : le prochain "
                       "événement de ce type reviendra avec le contexte de "
                       "cette demande.",
        "arguments": {"evenement": {"type": "string", "requis": True,
                                    "description": "L'événement attendu"},
                      "quoi": {"type": "string", "requis": True,
                               "description": "Ce que l'on attend, en clair"},
                      "delai_s": {"type": "number", "requis": False,
                                  "description": "Durée de l'armement"}},
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "{{quoi}}"},
    },
    "escalader": {
        "libelle": "Passer la main à un micro-LLM plus capable",
        "description": "À appeler quand la demande te dépasse : la MÊME règle "
                       "est rejouée par le modèle de planification, avec ce "
                       "que tu as déjà appris. Reste local. N'appelle pas ceci "
                       "pour une tâche que tu sais faire — c'est plus lent.",
        "arguments": {"pourquoi": {"type": "string", "requis": True,
                                   "court": True,
                                   "description": "Ce qui te bloque, en bref"}},
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    # --- famille flux.* : agir sur le pipeline de conversation ---
    "flux.transmettre": {
        "libelle": "Transmettre au cerveau vocal",
        "description": "Laisse passer la demande, éventuellement réécrite.",
        # BORNÉ : une réécriture de demande parlée tient en une phrase. Laissé
        # libre, ce champ partait en génération sans fin — le modèle n'émettait
        # jamais le guillemet fermant, la sortie était coupée à max_tokens, et
        # toute la règle avortait. Une chaîne non bornée dans une grammaire est
        # un piège dès que le modèle est petit.
        "arguments": {"texte": {"type": "string", "requis": False, "court": True,
                                "description": "Réécriture COURTE, vide = inchangé"}},
        "moments": ("avant",),
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "flux.enrichir": {
        "libelle": "Enrichir la demande",
        "description": "Ajoute du contexte à la demande sans la remplacer. En "
                       "« immediat », l'ajout est mis de côté et rejoindra la "
                       "PROCHAINE demande — c'est le cas d'un fichier déposé "
                       "avant que l'utilisateur ne parle.",
        "arguments": {"ajout": {"type": "string", "requis": True,
                                "description": "Ce qu'on ajoute"}},
        "moments": ("avant", "immediat"),
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "flux.repondre": {
        "libelle": "Répondre sans le cerveau vocal",
        "description": "Court-circuite le grand modèle et répond directement.",
        "arguments": {"texte": {"type": "string", "requis": True,
                                "description": "La réponse"}},
        "moments": ("avant",),
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "flux.remplacer_reponse": {
        "libelle": "Remplacer la réponse",
        "description": "Substitue la réponse du cerveau vocal avant vocalisation.",
        "arguments": {"texte": {"type": "string", "requis": True,
                                "description": "La nouvelle réponse"}},
        "moments": ("apres",),
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "flux.annoter": {
        "libelle": "Annoter sans parler",
        "description": "Affiche une note à côté de l'échange, sans rien dire.",
        "arguments": {"note": {"type": "string", "requis": True,
                               "description": "La note à afficher"}},
        "moments": ("apres",),
        "defauts": {"confirmation": "aucune", "vocaliser": False},
    },
    "flux.permission": {
        "libelle": "Trancher une autorisation",
        "description": "Accorde, refuse, ou renvoie la décision à l'utilisateur.",
        "arguments": {"decision": {"type": "enum", "requis": True,
                                   "valeurs": ["accorder", "refuser", "demander"],
                                   "description": "La décision"}},
        "moments": ("avant",),
        "defauts": {"confirmation": "aucune", "vocaliser": True,
                    "annonce": "{{pourquoi}}"},
    },
}

# Toujours disponible : c'est la seule façon de terminer proprement.
OUTIL_FIN = {
    "libelle": "Terminer",
    "description": "Clôt la règle (ou la boucle) en résumant le résultat.",
    "arguments": {"resultat": {"type": "string", "requis": False,
                               "description": "Ce qui a été fait"}},
    "defauts": {"confirmation": "aucune", "vocaliser": False},
}

CONFIRMATIONS = ("aucune", "premiere_fois", "messagebox", "vocale")
MOMENTS = ("avant", "apres", "immediat")
# Tâches auxquelles une règle peut être confiée. Elles désignent un RÔLE, pas
# un modèle : c'est la configuration qui dit lequel s'en charge.
TACHES = ("reactif", "vision", "planification")


# ----------------------------------------------------------------------------
# Modèles de règles — ce que produit une case à cocher
# ----------------------------------------------------------------------------
# Chaque modèle génère une règle ENTIÈREMENT explicite : tous les champs sont
# valorisés, et le prompt se réduit au placeholder pertinent. L'utilisateur voit
# donc exactement ce qui va tourner, et peut l'amender sans rien deviner.
MODELES = {
    "router_avant_gros_llm": {
        "titre": "Router la demande avant le gros LLM",
        "aide": "Décide si la demande vaut le grand modèle, ou si une réponse "
                "immédiate suffit. Réduit les allers-retours inutiles.",
        "evenement": "prompt_utilisateur",
        "moment": "avant",
        "systeme": "Tu es un routeur local. Tu reçois la demande d'un "
                   "utilisateur et tu la fais suivre, SANS y répondre toi-même : "
                   "appelle « flux.transmettre » si elle demande du "
                   "raisonnement, de la rédaction ou des connaissances. Appelle "
                   "« flux.repondre » UNIQUEMENT pour une évidence factuelle "
                   "immédiate. Dans le doute, transmets.",
        "prompt": "{{user_prompt}}",
        "outils": ["flux.transmettre", "flux.repondre"],
        "boucle": False, "tours_max": 6, "max_tokens": 200, "temperature": 0.0,
    },
    "valider_permissions": {
        "titre": "Filtrer les autorisations demandées par le gros LLM",
        "aide": "Le micro-LLM juge si l'outil demandé est anodin. Tu n'es "
                "sollicité que pour ce qui le mérite vraiment.",
        "evenement": "permission_demandee",
        "moment": "avant",
        "systeme": "Le grand modèle demande l'autorisation d'utiliser un outil. "
                   "Juge si c'est ANODIN (lecture d'un fichier du workspace, "
                   "recherche web, consultation) ou SENSIBLE (écriture, "
                   "suppression, exécution de code, envoi vers l'extérieur, "
                   "accès aux courriels). Anodin → « accorder ». Sensible → "
                   "« demander », et l'utilisateur tranchera. Dans le doute, "
                   "demande.",
        "prompt": "Ce que fait l'utilisateur :\n{{conversation}}\n\n"
                  "Outil demandé : {{outil}}\nArguments : {{arguments}}",
        "outils": ["flux.permission"],
        "boucle": False, "tours_max": 6, "max_tokens": 150, "temperature": 0.0,
    },
    "collage_attendu": {
        "titre": "Analyser un collage qu'il avait réclamé",
        "aide": "Règle DORMANTE : elle ne se déclenche qu'après un « attendre ». "
                "Le micro-LLM demande une copie, puis l'analyse en se souvenant "
                "de sa propre demande.",
        "evenement": "presse_papier_change",
        "moment": "immediat",
        "armement": "sur_invitation",
        "filtre": {"types": ["texte"], "taille_min": 40},
        "anti_rebond_ms": 1500,
        "systeme": "Le texte ci-dessous vient d'être COLLÉ par l'utilisateur, "
                   "à ta demande. Tu l'as donc déjà sous les yeux : ne le lui "
                   "redemande jamais. Analyse-le au regard de ce que tu "
                   "attendais, puis UNE SEULE action. Si tu peux conclure "
                   "seul, appelle « voix.dire ». Sinon, appelle "
                   "« gros_llm.demander » en formulant CE QU'IL FAUT FAIRE du "
                   "texte collé — celui-ci sera joint automatiquement, ne le "
                   "recopie pas. Si rien n'est à faire, appelle « fin ».",
        "prompt": "Ce que tu attendais : {{attente}}\n\n"
                  "Contenu collé :\n{{presse_papier}}",
        "outils": ["gros_llm.demander", "voix.dire", "fichiers.lire",
                   "presse_papier.ecrire", "attendre"],
        "boucle": True, "tours_max": 6, "max_tokens": 300, "temperature": 0.0,
    },
    "presse_papier_vers_prompt": {
        "titre": "Remonter le presse-papier quand tu en parles",
        "aide": "Tu dis « regarde mon presse-papier » (texte) ou « regarde ma "
                "capture » (image) : le micro-LLM déduit lequel des deux tu "
                "vises et le joint à ta demande. C'est l'application qui "
                "l'attache, rien n'est recopié ni déformé.",
        "evenement": "prompt_utilisateur",
        "moment": "avant",
        # Pré-filtre en pur code : sans lui, le micro-LLM serait consulté avant
        # CHAQUE demande (3-4 s de latence à chaque tour) alors que la quasi-
        # totalité ne parle pas du presse-papier. Le modèle n'intervient que
        # lorsque les mots de l'utilisateur peuvent le concerner.
        "filtre": {"contient": r"presse[- ]?papi|press[- ]?papi|copi|coll[ée]|"
                               r"ctrl[- ]?c|ce que je viens de|capture|"
                               r"screenshot|image"},
        "systeme": "Tu prépares la demande d'un utilisateur avant de l'envoyer "
                   "au grand modèle. Il a peut-être quelque chose dans son "
                   "presse-papier, et ses MOTS disent lequel :\n"
                   "— il parle d'une CAPTURE, d'une IMAGE, d'un écran "
                   "photographié → appelle « presse_papier.joindre_image » ;\n"
                   "— il parle de son PRESSE-PAPIER, de son COPIER-COLLER, "
                   "d'un texte copié → appelle « presse_papier.joindre » ;\n"
                   "— il ne fait référence à rien de tel → appelle "
                   "« flux.transmettre » sans rien changer.\n"
                   "Ne joins jamais les deux : choisis d'après ce qu'il a dit.",
        "prompt": "{{user_prompt}}",
        "outils": ["presse_papier.joindre", "presse_papier.joindre_image",
                   "flux.transmettre"],
        # Deux tours : joindre, puis transmettre — sinon la règle se termine
        # sur un plafond atteint, ce qui masquerait un vrai emballement.
        # max_tokens généreux : chaque outil supplémentaire allonge la sortie,
        # et une génération coupée fait avorter toute la règle.
        "boucle": True, "tours_max": 3, "max_tokens": 300, "temperature": 0.0,
    },
    "ecran_vers_prompt": {
        "titre": "Regarder l'écran quand tu en parles",
        "aide": "Tu dis « regarde mon écran » : la capture est prise, passée "
                "par la confidentialité configurée, puis jointe à ta demande. "
                "Le grand modèle reçoit d'un bloc ce que tu as dit et ce que "
                "tu as sous les yeux.",
        "evenement": "prompt_utilisateur",
        "moment": "avant",
        # Pré-filtre en pur code : sans lui, le micro-LLM serait consulté avant
        # chaque prise de parole. Une capture d'écran est trop intrusive pour
        # dépendre d'une interprétation quand les mots ne s'y prêtent pas.
        "filtre": {"contient": r"[ée]cran|capture|screenshot|screen|"
                               r"ce que je vois|sous les yeux|affich"},
        "systeme": "Tu prépares la demande d'un utilisateur avant de "
                   "l'envoyer au grand modèle. S'il demande de REGARDER son "
                   "écran, ou parle de ce qui y est affiché, appelle "
                   "« ecran.capturer » : la capture sera prise et jointe par "
                   "l'application, avec le filtre de confidentialité en "
                   "vigueur. Sinon, appelle « flux.transmettre » sans rien "
                   "changer — une capture d'écran ne se prend pas au hasard.",
        "prompt": "{{user_prompt}}",
        "outils": ["ecran.capturer", "flux.transmettre"],
        "boucle": True, "tours_max": 3, "max_tokens": 250, "temperature": 0.0,
    },
    "fichier_cite_vers_prompt": {
        "titre": "Aller chercher un fichier que tu cites",
        "aide": "Tu dis « regarde le rapport de mars » : le micro-LLM retrouve "
                "le fichier dans ton dossier de travail, le passe par le "
                "filtre documentaire, et le joint à ta demande. Manuel ou "
                "automatique, c'est la même injection.",
        "evenement": "prompt_utilisateur",
        "moment": "avant",
        "filtre": {"contient": r"fichier|document|rapport|compte[- ]rendu|"
                               r"tableau|classeur|\.(docx?|pdf|xlsx?|pptx?|txt|csv)"},
        "systeme": "Tu prépares la demande d'un utilisateur avant de l'envoyer "
                   "au grand modèle. S'il désigne un FICHIER de son dossier de "
                   "travail — par son nom, son type ou son sujet — appelle "
                   "« fichiers.joindre » avec le nom tel qu'il l'a prononcé : "
                   "l'application le retrouvera et le joindra. S'il ne désigne "
                   "aucun fichier précis, appelle « flux.transmettre » sans "
                   "rien changer. N'invente jamais un nom de fichier.",
        "prompt": "{{user_prompt}}",
        "outils": ["fichiers.joindre", "flux.transmettre"],
        "boucle": True, "tours_max": 3, "max_tokens": 250, "temperature": 0.0,
    },
    "reponse_vers_presse_papier": {
        "titre": "Redescendre une valeur de la réponse vers le presse-papier",
        "aide": "Le grand modèle donne une commande, un extrait de code, une "
                "adresse : le micro-LLM la place dans ton presse-papier et te "
                "le dit. Tu n'as plus qu'à coller.",
        "evenement": "reponse_llm",
        "moment": "apres",
        "systeme": "Tu viens de lire la réponse du grand modèle. Si elle "
                   "contient un élément que l'utilisateur va manifestement "
                   "COLLER quelque part — une commande, un extrait de code, "
                   "une adresse, un identifiant — mets-le à sa disposition : "
                   "« presse_papier.copier_bloc » pour un bloc de code entier "
                   "(l'application le prélève tel quel), "
                   "« presse_papier.ecrire » pour une valeur courte. Sinon, "
                   "appelle « fin » : n'encombre pas son presse-papier.",
        "prompt": "Sa demande :\n{{user_prompt}}\n\nLa réponse :\n{{reponse_llm}}",
        "outils": ["presse_papier.copier_bloc", "presse_papier.ecrire",
                   "flux.annoter"],
        "boucle": False, "tours_max": 3, "max_tokens": 250, "temperature": 0.0,
    },
    "collage_direct": {
        "titre": "Traiter toute copie sur-le-champ",
        "aide": "ATTENTION : lit le presse-papier EN CONTINU. Chaque copie est "
                "soumise au micro-LLM, qui agit tout de suite — pas de mise en "
                "réserve. Sur données sensibles, préférer la règle « sur "
                "invitation », qui n'ouvre le presse-papier que sur demande.",
        "evenement": "presse_papier_change",
        "moment": "immediat",
        "filtre": {"types": ["texte"], "taille_min": 20},
        "anti_rebond_ms": 1000,
        # Seule règle qui fait LIRE le presse-papier en permanence : elle reste
        # éteinte tant que l'utilisateur ne la réclame pas explicitement.
        "defaut_actif": False,
        "systeme": "L'utilisateur vient de copier quelque chose. Agis "
                   "immédiatement, ou pas du tout — rien n'est mis en "
                   "réserve. Si cela appelle une réponse du grand modèle, "
                   "appelle « gros_llm.demander » en disant CE QU'IL FAUT EN "
                   "FAIRE : le contenu sera joint par l'application, ne le "
                   "recopie pas. Si tu peux répondre seul et que c'est utile, "
                   "appelle « voix.dire ». Sinon appelle « fin » : la plupart "
                   "des copies ne concernent pas l'agent, et interrompre pour "
                   "rien est pire que se taire.",
        "prompt": "Contenu copié :\n{{presse_papier}}",
        "outils": ["gros_llm.demander", "voix.dire", "presse_papier.ecrire"],
        "boucle": True, "tours_max": 4, "max_tokens": 250, "temperature": 0.0,
    },
    "document_depose": {
        "titre": "Résumer un document avant tout envoi",
        "aide": "Le document brut ne quitte jamais le poste : seul un résumé "
                "sans donnée nominative rejoint la demande.",
        "evenement": "fichier_depose",
        "moment": "immediat",
        "filtre": {"extensions": [".docx", ".pdf", ".xlsx", ".pptx"]},
        "systeme": "Tu reçois un document déposé par l'utilisateur. Appelle "
                   "« flux.enrichir » avec un résumé factuel exploitable par un "
                   "grand modèle, SANS reproduire de donnée personnelle ni de "
                   "santé : ni nom, ni identifiant, ni date de naissance, ni "
                   "élément médical nominatif. Le document brut ne doit jamais "
                   "quitter le poste.",
        "prompt": "Fichier : {{fichier}} ({{fichier_ext}})\n\n{{fichier_texte}}",
        "outils": ["flux.enrichir"],
        "boucle": False, "tours_max": 6, "max_tokens": 800, "temperature": 0.2,
    },
    "assistance_application": {
        "titre": "Assistant de configuration de l'application",
        "aide": "Guide vocal pour régler l'application : ouvre l'onglet, "
                "surligne le champ, explique, propose une valeur.",
        "evenement": "demande_aide",
        "moment": "immediat",
        "systeme": "Tu es l'assistant de cette application. Tu guides "
                   "l'utilisateur dans sa configuration : ouvre l'onglet "
                   "concerné, mets le champ en évidence, explique, puis "
                   "PROPOSE une valeur — jamais tu ne l'imposes. Un appel par "
                   "tour, chacun visible à l'écran. Termine par « fin » dès que "
                   "le besoin est satisfait.",
        "prompt": "{{user_prompt}}",
        "outils": ["appli.aide", "appli.regler", "voix.dire"],
        "boucle": True, "tours_max": 20, "max_tokens": 250, "temperature": 0.0,
    },
    "notes_de_reunion": {
        "titre": "Prendre des notes sans intervenir",
        "aide": "À chaque échange, le micro-LLM note décisions et actions. Il "
                "ne parle jamais à voix haute.",
        "evenement": "reponse_llm",
        "moment": "apres",
        "systeme": "Tu tiens le compte rendu de la réunion en cours. Appelle "
                   "« flux.annoter » avec UNIQUEMENT les points nouveaux : "
                   "décisions, actions à mener avec leur porteur, points en "
                   "suspens. Pas de reformulation de ce qui a déjà été noté. Tu "
                   "ne parles jamais à voix haute.",
        "prompt": "Locuteur : {{locuteur}}\nÉchange :\n{{user_prompt}}\n\n"
                  "{{reponse_llm}}",
        "outils": ["flux.annoter"],
        "boucle": False, "tours_max": 6, "max_tokens": 400, "temperature": 0.2,
    },
}


def regle_depuis_modele(cle: str) -> dict:
    """Règle ENTIÈREMENT explicite, telle qu'une case cochée la produit.

    Aucun champ n'est laissé implicite : ce que l'utilisateur lit dans le JSON
    est exactement ce qui sera exécuté. C'est ce qui rend le fichier éditable
    à la main sans avoir à connaître les valeurs par défaut du moteur.
    """
    m = MODELES[cle]
    return {
        "id": cle,
        "titre": m["titre"],
        "actif": m.get("defaut_actif", True),
        "declencheur": {
            "evenement": m["evenement"],
            "moment": m["moment"],
            "filtre": dict(m.get("filtre", {})),
            "anti_rebond_ms": m.get("anti_rebond_ms", 0),
            "armement": m.get("armement", "toujours"),
        },
        "systeme": m["systeme"],
        "prompt": m["prompt"],
        "sortie": {"max_tokens": m["max_tokens"],
                   "temperature": m["temperature"]},
        "outils": list(m["outils"]),
        "boucle": {"actif": m["boucle"], "tours_max": m["tours_max"]},
    }


def descripteur_defaut(regles: Optional[Iterable[str]] = None) -> dict:
    """Descripteur complet : garde-fous, catalogue d'outils, règles choisies."""
    return {
        "version": VERSION,
        "actif": True,
        "garde_fous": {"tours_max": 12, "timeout_s": 60,
                       "appels_max_par_minute": 20, "journal": True},
        "vocalisation": {"defaut": False, "prefixe": ""},
        "outils": {nom: dict(spec["defauts"], actif=True)
                   for nom, spec in OUTILS.items()},
        "regles": [regle_depuis_modele(c)
                   for c in (regles if regles is not None else MODELES)],
    }


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def variables_de(evenement: str) -> dict:
    """Variables interpolables pour cet événement (communes incluses)."""
    evt = EVENEMENTS.get(evenement, {})
    return {**VARIABLES_COMMUNES, **evt.get("variables", {})}


def valider(desc: dict) -> List[str]:
    """Liste les anomalies du descripteur, en clair. Vide = tout va bien.

    On valide DUR ce qui échouerait en silence à l'exécution — un placeholder
    inconnu donnerait un prompt amputé sans rien signaler, ce qui est le pire
    mode de défaillance : ça ressemble à un succès.
    """
    pbs: List[str] = []
    if not isinstance(desc, dict):
        return ["Le descripteur doit être un objet JSON."]
    if desc.get("version") != VERSION:
        pbs.append(f"Version {desc.get('version')} inattendue (attendu {VERSION}).")

    outils = desc.get("outils", {})
    for nom, spec in outils.items():
        if nom not in OUTILS:
            pbs.append(f"Outil inconnu au catalogue : « {nom} ».")
            continue
        conf = spec.get("confirmation")
        if conf not in CONFIRMATIONS:
            pbs.append(f"« {nom} » : confirmation « {conf} » inconnue "
                       f"(attendu {', '.join(CONFIRMATIONS)}).")

    vus = set()
    for i, r in enumerate(desc.get("regles", [])):
        ref = r.get("id") or f"règle n°{i + 1}"
        if r.get("id") in vus:
            pbs.append(f"Deux règles portent l'identifiant « {r['id']} ».")
        vus.add(r.get("id"))

        d = r.get("declencheur", {})
        evt, moment = d.get("evenement"), d.get("moment")
        if evt not in EVENEMENTS:
            pbs.append(f"{ref} : événement inconnu « {evt} ».")
            continue
        if moment not in EVENEMENTS[evt]["moments"]:
            pbs.append(f"{ref} : moment « {moment} » impossible pour "
                       f"« {evt} » (attendu "
                       f"{' ou '.join(EVENEMENTS[evt]['moments'])}).")

        # Le contrôle qui compte : tout placeholder doit exister ICI.
        dispo = variables_de(evt)
        utilises = set(_PLACEHOLDER.findall(f"{r.get('systeme', '')}"
                                            f"{r.get('prompt', '')}"))
        for v in sorted(utilises - set(dispo)):
            pbs.append(f"{ref} : « {{{{{v}}}}} » n'existe pas pour l'événement "
                       f"« {evt} ». Disponibles : "
                       f"{', '.join(sorted(dispo))}.")

        for nom in r.get("outils", []):
            if nom not in OUTILS:
                pbs.append(f"{ref} : outil inconnu « {nom} ».")
                continue
            if not outils.get(nom, {}).get("actif", False):
                pbs.append(f"{ref} : « {nom} » est désactivé au catalogue.")
            permis = OUTILS[nom].get("moments")
            if permis and moment not in permis:
                pbs.append(f"{ref} : « {nom} » ne s'applique qu'en "
                           f"{' ou '.join(permis)}, pas en « {moment} ».")
        if not r.get("outils"):
            pbs.append(f"{ref} : aucune action possible — le micro-LLM ne "
                       f"produit que des appels de fonction, une règle sans "
                       f"outil ne peut rien faire.")
        # La tâche désigne QUEL micro-LLM exécute la règle (cf. Bibliotheque).
        for champ in ("modele", "escalade"):
            valeur = r.get(champ)
            if valeur and valeur not in TACHES:
                pbs.append(f"{ref} : « {champ} » vaut « {valeur} », qui n'est "
                           f"pas une tâche connue ({', '.join(TACHES)}).")
        if "escalader" in r.get("outils", []) and not r.get("boucle", {}).get("actif"):
            pbs.append(f"{ref} : « escalader » exige une boucle active — "
                       f"sans elle, la main est passée mais rien ne rejoue.")
    return pbs


# ----------------------------------------------------------------------------
# Grammaire — la sortie ne peut pas sortir du cadre
# ----------------------------------------------------------------------------
_CAR = (r'[^"\\\x7F\x00-\x1F] | "\\" (["\\bfnrt/] | "u" '
        r'[0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])')
_STRING = f'string ::= "\\"" ( {_CAR} )* "\\""'
# Le champ « pourquoi » est une justification, pas une réponse : BORNÉ dans la
# grammaire elle-même. Un modèle bavard y consommait tout le budget de jetons,
# la sortie était coupée en plein JSON, et la règle avortait — panne silencieuse
# d'autant plus vicieuse qu'elle n'apparaît qu'en ajoutant un outil à la règle.
# 80 caractères, pas 180 : en décodage glouton un petit modèle part parfois en
# répétition (« ééééé… ») ; le plafond doit être assez bas pour que même ce
# dérapage tienne dans le budget de la règle.
_MOTIF = f'motif ::= "\\"" ( {_CAR} ){{0,80}} "\\""'
_NUM = r'num ::= "-"? [0-9]+ ( "." [0-9]+ )?'
_BOOL = r'bool ::= "true" | "false"'
# BORNÉ, et ce n'est pas cosmétique : « [ \t\n]* » autorise une suite infinie
# d'espaces et de retours à la ligne. Un petit modèle s'y enferme, n'écrit
# jamais la suite, et la génération est coupée à max_tokens — la règle avorte
# alors sans que la moindre chaîne soit en cause. C'est le piège classique des
# grammaires JSON permissives.
_WS = r'ws ::= [ \t\n]{0,4}'


_APPEL_TRONQUE = re.compile(
    r'"outil"\s*:\s*"([^"]+)"\s*,\s*"arguments"\s*:\s*(\{[^{}]*\})', re.S)
_REPETITION = re.compile(r"(.)\1{3,}")


def nettoyer_motif(texte: str) -> str:
    """Réduit les emballements de répétition dans un champ DESCRIPTIF.

    En décodage glouton, un petit modèle part parfois en boucle sur un
    caractère (« ééééé… »). Sur un champ qui ne sert qu'à expliquer, cette
    bouillie n'apporte rien et se retrouverait telle quelle dans ce qu'on
    transmet au grand modèle. On l'écrase donc — jamais sur un champ qui porte
    de la matière (un texte à écrire, une question), où la répétition pourrait
    être voulue.
    """
    return _REPETITION.sub(r"\1\1\1", texte or "").strip()


def rattraper_appel(brut: str) -> Optional[dict]:
    """Récupère l'appel d'une sortie COUPÉE, quand c'est encore possible.

    La grammaire écrit « outil » et « arguments » AVANT « pourquoi » : une
    troncature en fin de génération n'ampute donc que la justification, pas la
    décision. Plutôt que de jeter un tour entier — et de laisser l'utilisateur
    devant une fonctionnalité muette — on relit le début et on repart avec.

    Renvoie None si même le début est inexploitable : là, il n'y a rien à
    sauver et il vaut mieux le dire.
    """
    m = _APPEL_TRONQUE.search(brut or "")
    if not m:
        return None
    try:
        arguments = json.loads(m.group(2))
    except ValueError:
        return None
    return {"outil": m.group(1), "arguments": arguments,
            "pourquoi": "(justification tronquée)"}


def _regle_gbnf(nom: str) -> str:
    """Nom d'outil → identifiant de règle GBNF.

    GBNF n'admet que lettres, chiffres et TIRETS dans un nom de règle :
    l'underscore coupe le nom en deux et produit une grammaire invalide.
    """
    return "appel-" + re.sub(r"[^a-zA-Z0-9-]+", "-", nom)


_NOM_REGLE = re.compile(r"^[a-zA-Z0-9-]+$")


def verifier_gbnf(texte: str):
    """Contrôle la grammaire AVANT de la confier à llama.cpp.

    Indispensable : `LlamaGrammar.from_string` ne fait que mémoriser la chaîne.
    L'analyse a lieu plus tard côté C, qui se contente d'écrire l'erreur sur la
    sortie d'erreur et rend une grammaire vide — le plantage arrive alors au
    moment de l'échantillonnage, sous forme de violation d'accès, donc
    impossible à rattraper. Mieux vaut une exception ici.
    """
    definies, referencees = set(), set()
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if not ligne or "::=" not in ligne:
            continue
        gauche, droite = ligne.split("::=", 1)
        nom = gauche.strip()
        if not _NOM_REGLE.match(nom):
            raise ValueError(f"Nom de règle GBNF invalide : « {nom} » "
                             f"(lettres, chiffres et tirets seulement).")
        definies.add(nom)
        # Les littéraux et classes de caractères ne référencent rien : on les
        # retire avant de chercher les noms de règles.
        sans = re.sub(r'"(?:\\.|[^"\\])*"', " ", droite)
        sans = re.sub(r"\[(?:\\.|[^\]\\])*\]", " ", sans)
        referencees |= set(re.findall(r"[a-zA-Z][a-zA-Z0-9-]*", sans))
    if "root" not in definies:
        raise ValueError("Grammaire GBNF sans règle « root ».")
    manquantes = referencees - definies
    if manquantes:
        raise ValueError("Règles GBNF référencées mais non définies : "
                         + ", ".join(sorted(manquantes)))


def _valeur_gbnf(spec: dict) -> str:
    t = spec.get("type", "string")
    if t == "number":
        return "num"
    if t == "boolean":
        return "bool"
    if t == "enum":
        return "(" + " | ".join(f'"\\"{v}\\""' for v in spec["valeurs"]) + ")"
    # « court » : un argument purement descriptif, borné comme « pourquoi ».
    # Ce qui porte de la MATIÈRE (un texte à écrire, une question) reste libre.
    return "motif" if spec.get("court") else "string"


def grammaire_pour(noms: Iterable[str]) -> str:
    """Grammaire GBNF autorisant EXACTEMENT ces outils, et leurs arguments.

    Deux garanties que ne donne aucune consigne en langage naturel :
      • le nom de l'outil est une alternance fermée sur les outils permis ;
      • les arguments suivent la signature de l'outil CHOISI — champs
        obligatoires présents, champs inventés impossibles.
    """
    noms = list(dict.fromkeys(list(noms) + ["fin"]))
    alternatives, sous_regles = [], []
    for nom in noms:
        spec = OUTIL_FIN if nom == "fin" else OUTILS.get(nom)
        if spec is None:
            raise KeyError(f"Outil inconnu : {nom}")
        rgl = _regle_gbnf(nom)
        alternatives.append(rgl)
        # Les arguments obligatoires d'abord, dans un ordre FIXE : la grammaire
        # reste déterministe et la sortie facile à relire.
        obligatoires = [(k, v) for k, v in spec["arguments"].items()
                        if v.get("requis")]
        optionnels = [(k, v) for k, v in spec["arguments"].items()
                      if not v.get("requis")]

        def champ(kv):
            k, v = kv
            return f'"\\"{k}\\"" ws ":" ws {_valeur_gbnf(v)}'

        # Les facultatifs s'emboîtent : « (a (, b)?)? » plutôt que « (a)? (, b)? »
        # — sinon omettre le premier tout en gardant le second produirait une
        # virgule en tête d'objet, donc un JSON invalide.
        queue = ""
        for k, v in reversed(optionnels):
            queue = f' ( ws "," ws {champ((k, v))}{queue} )?'
        if optionnels and not obligatoires:
            # Rien devant : le premier facultatif ne porte pas de virgule.
            premier, reste = optionnels[0], optionnels[1:]
            queue = ""
            for k, v in reversed(reste):
                queue = f' ( ws "," ws {champ((k, v))}{queue} )?'
            queue = f' ( {champ(premier)}{queue} )?'

        corps = ' ws "," ws '.join(champ(kv) for kv in obligatoires)
        corps = f" {corps}{queue} " if corps else f"{queue} " if queue else " "
        sous_regles.append(
            f'{rgl} ::= "\\"outil\\"" ws ":" ws "\\"{nom}\\"" ws "," ws '
            f'"\\"arguments\\"" ws ":" ws "{{"{corps}ws "}}"')

    lignes = [
        'root ::= "{" ws appel ws "," ws "\\"pourquoi\\"" ws ":" ws motif ws "}"',
        "appel ::= " + " | ".join(alternatives),
        *sous_regles, _STRING, _MOTIF, _NUM, _BOOL, _WS,
    ]
    texte = "\n".join(lignes) + "\n"
    verifier_gbnf(texte)
    return texte


# ----------------------------------------------------------------------------
# Lecture / écriture
# ----------------------------------------------------------------------------
def completer(desc: dict) -> dict:
    """Ajoute ce que le descripteur ne connaît pas encore, à l'ARRÊT.

    Les modèles de règles et le catalogue d'outils évoluent avec l'application.
    Sans cette complétion, une nouveauté serait tout simplement INVISIBLE dans
    l'interface — l'utilisateur ne pourrait pas la cocher puisqu'elle
    n'existerait pas dans son fichier. On l'ajoute donc désactivée : la liste
    montre tout, et lui seul décide de ce qui tourne.
    """
    connues = {r.get("id") for r in desc.get("regles", [])}
    ajoutees = []
    for cle in MODELES:
        if cle not in connues:
            regle = regle_depuis_modele(cle)
            regle["actif"] = False          # rien ne s'active dans son dos
            desc.setdefault("regles", []).append(regle)
            ajoutees.append(cle)
    outils = desc.setdefault("outils", {})
    for nom, spec in OUTILS.items():
        if nom not in outils:
            outils[nom] = dict(spec["defauts"], actif=True)
    for cle, defaut in (("garde_fous", {"tours_max": 12, "timeout_s": 60,
                                        "appels_max_par_minute": 20,
                                        "journal": True}),
                        ("vocalisation", {"defaut": False, "prefixe": ""})):
        desc.setdefault(cle, defaut)
    if ajoutees:
        logger.info(f"🔧 Nouvelles règles disponibles (décochées) : "
                    f"{', '.join(ajoutees)}")
    return desc


def charger(chemin) -> dict:
    """Descripteur du fichier, complété — ou tout neuf s'il n'y a rien d'exploitable.

    « Rien d'exploitable » couvre l'absence de fichier, un fichier vide, un
    JSON illisible et un objet sans règles : dans tous ces cas on repart d'un
    descripteur complet plutôt que de démarrer avec un micro-LLM inerte dont
    l'utilisateur ne comprendrait pas le silence.
    """
    p = Path(chemin)
    desc = None
    if p.exists():
        try:
            brut = p.read_text(encoding="utf-8").strip()
            desc = json.loads(brut) if brut else None
        except (OSError, ValueError) as e:
            logger.error(f"🔧 {p.name} illisible ({e}) → descripteur par défaut.")
            desc = None
    if not isinstance(desc, dict) or not desc.get("regles"):
        logger.info(f"🔧 Aucun descripteur exploitable en {p.name} → "
                    f"comportement par défaut.")
        return descripteur_defaut()
    desc = completer(desc)
    pbs = valider(desc)
    for pb in pbs:
        logger.error(f"🔧 Descripteur : {pb}")
    if pbs:
        logger.error(f"🔧 {len(pbs)} anomalie(s) dans {p.name} — les règles "
                     f"fautives seront ignorées.")
    return desc


def enregistrer(chemin, desc: dict):
    Path(chemin).write_text(
        json.dumps(desc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def regles_valides(desc: dict) -> List[dict]:
    """Les règles actives et saines — celles que le moteur peut exécuter."""
    fautives = set()
    for pb in valider(desc):
        for r in desc.get("regles", []):
            if r.get("id") and r["id"] in pb:
                fautives.add(r["id"])
    return [r for r in desc.get("regles", [])
            if r.get("actif") and r.get("id") not in fautives]


# ----------------------------------------------------------------------------
# Moteur — exécute les règles avec le LLM spécialisé
# ----------------------------------------------------------------------------
class Runtime:
    """Fait tourner les règles du descripteur.

    Un événement survient → les règles qui l'écoutent sont évaluées dans
    l'ordre ; la première qui produit un appel « flux.* » l'emporte et cet appel
    est RENDU à l'appelant (c'est lui qui sait quoi en faire : autoriser un
    outil, réécrire un prompt, annoter). Les autres outils sont exécutés par le
    registre fourni à la construction, et leur résultat repart au tour suivant.

    Toutes les sorties de boucle sont testées AVANT d'appeler le modèle : bouton
    d'arrêt, plafond de tours, délai, budget d'appels. Aucune ne dépend du bon
    vouloir du modèle — une boucle emballée monopoliserait le GPU que le cerveau
    vocal lui prête (cf. le verrou de LlamaPool).
    """

    def __init__(self, desc: dict, aide, executeur: Optional[dict] = None,
                 journal: Optional[Callable[[str], None]] = None):
        self.desc = desc
        # `aide` est SOIT un modèle unique, SOIT une bibliothèque qui sait
        # rendre un modèle par tâche (méthode `pour`). Les deux formes sont
        # acceptées : une configuration qui n'a qu'un petit modèle n'a pas à
        # déclarer une bibliothèque pour autant.
        self.aide = aide
        self.executeur = executeur or {}      # nom d'outil -> callable(args)->str
        self.journal = journal or (lambda m: logger.info(f"🔧 {m}"))
        self.arret = threading.Event()
        self._appels = collections.deque(maxlen=240)   # horodatages, pour le débit
        self._armes: dict = {}                # evenement -> (expiration, quoi)
        self._dernier: dict = {}              # id de règle -> dernier déclenchement
        self.contexte: dict = {}              # variables de l'événement en cours

    # ------------------------------------------------------------- contrôle --
    def interrompre(self):
        """Coupe la boucle en cours (bouton ⏹). Effet immédiat au tour suivant."""
        self.arret.set()

    def modele(self, tache: Optional[str] = None):
        """Le modèle à employer pour cette tâche.

        Avec une bibliothèque, chaque règle peut désigner sa tâche (« vision »
        pour ce qui regarde une image, « planification » pour ce qui demande de
        la réflexion). Sans bibliothèque, il n'y a qu'un modèle et la question
        ne se pose pas.
        """
        if hasattr(self.aide, "pour"):
            return self.aide.pour(tache)
        return self.aide

    def disponible(self) -> bool:
        if not self.desc.get("actif"):
            return False
        return getattr(self.modele(), "available", False)

    def armer(self, evenement: str, quoi: str, delai_s: float = 120.0):
        """Réveille les règles « sur_invitation » de cet événement.

        C'est ce qui permet au micro-LLM de réclamer un geste (« copie-moi
        l'erreur ») et de retrouver le contexte de sa demande quand le geste
        arrive — au lieu d'analyser à l'aveugle tout ce qui passe.
        """
        self._armes[evenement] = (time.monotonic() + max(delai_s, 1.0), quoi)
        self.journal(f"en attente : {quoi} ({evenement}, {delai_s:.0f}s)")

    def attente(self, evenement: str) -> str:
        """Ce qui est attendu pour cet événement, « » si rien ne l'est."""
        echeance, quoi = self._armes.get(evenement, (0.0, ""))
        return quoi if time.monotonic() <= echeance else ""

    def desarmer(self, evenement: str):
        self._armes.pop(evenement, None)

    def ecoute(self, evenement: str) -> bool:
        """Une règle consommerait-elle cet événement MAINTENANT ?

        Sert à ne pas collecter une donnée que personne n'utilisera : le
        surveillant du presse-papier s'en sert pour n'ouvrir le presse-papier
        que si le micro-LLM attend vraiment un collage. Ce qui n'est pas lu ne
        risque pas de fuir.
        """
        if not self.disponible():
            return False
        for r in regles_valides(self.desc):
            d = r.get("declencheur", {})
            if d.get("evenement") != evenement:
                continue
            if d.get("armement") == "sur_invitation" and not self.attente(evenement):
                continue
            return True
        return False

    # -------------------------------------------------------------- filtres --
    def _budget_ok(self) -> bool:
        limite = self.desc.get("garde_fous", {}).get("appels_max_par_minute", 20)
        maintenant = time.monotonic()
        while self._appels and maintenant - self._appels[0] > 60.0:
            self._appels.popleft()
        return len(self._appels) < limite

    def _filtre_ok(self, filtre: dict, variables: dict,
                   evenement: str = "") -> bool:
        ext = filtre.get("extensions")
        if ext and str(variables.get("fichier_ext", "")).lower() not in \
                {e.lower() for e in ext}:
            return False
        taille = filtre.get("taille_min")
        if taille:
            corps = (variables.get("presse_papier")
                     or variables.get("fichier_texte") or "")
            if len(str(corps)) < taille:
                return False
        types = filtre.get("types")
        if types and variables.get("presse_papier_type") not in types:
            return False
        motif = filtre.get("contient")
        if motif:
            # On cherche dans les variables PROPRES à l'événement, pas dans les
            # communes : « conversation » contient l'historique, et un mot
            # prononcé dix minutes plus tôt ferait déclencher la règle à
            # chaque tour. Un filtre doit porter sur ce qui vient d'arriver.
            propres = EVENEMENTS.get(evenement, {}).get("variables", {})
            botte = " ".join(str(variables.get(k, "")) for k in propres) \
                if propres else " ".join(str(v) for v in variables.values())
            if not re.search(motif, botte, re.I):
                return False
        locuteurs = filtre.get("locuteurs")
        if locuteurs and variables.get("locuteur") not in locuteurs:
            return False
        return True

    def regles_pour(self, evenement: str, variables: dict) -> List[dict]:
        """Règles actives, saines et applicables à cet événement, ici et maintenant."""
        retenues = []
        for r in regles_valides(self.desc):
            d = r.get("declencheur", {})
            if d.get("evenement") != evenement:
                continue
            if d.get("armement") == "sur_invitation":
                echeance, _quoi = self._armes.get(evenement, (0.0, ""))
                if time.monotonic() > echeance:
                    continue              # dormante : personne ne l'a réveillée
            rebond = d.get("anti_rebond_ms", 0)
            if rebond:
                depuis = time.monotonic() - self._dernier.get(r["id"], -1e9)
                if depuis * 1000 < rebond:
                    continue
            if not self._filtre_ok(d.get("filtre", {}), variables, evenement):
                continue
            retenues.append(r)
        return retenues

    # ---------------------------------------------------------------- rendu --
    @staticmethod
    def rendre(gabarit: str, variables: dict) -> str:
        """Remplace les {{placeholders}} par les valeurs de l'événement.

        Une variable déclarée mais absente à l'exécution devient une chaîne
        vide — c'est légitime (« attente » quand rien n'est armé) — mais on le
        signale, pour que ça ne passe jamais totalement inaperçu.
        """
        manquantes = []

        def remplacer(m):
            nom = m.group(1)
            if nom not in variables:
                manquantes.append(nom)
                return ""
            v = variables[nom]
            return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)

        sortie = _PLACEHOLDER.sub(remplacer, gabarit)
        if manquantes:
            logger.debug(f"🔧 variables sans valeur : {', '.join(manquantes)}")
        return sortie

    # ------------------------------------------------------------ exécution --
    def declencher(self, evenement: str, variables: dict) -> Optional[dict]:
        """Évalue les règles de cet événement. Renvoie l'appel « flux.* » retenu.

        None signifie « le micro-LLM n'a rien à dire » : l'appelant poursuit son
        cours normal. C'est le cas quand aucune règle n'écoute, quand le modèle
        est indisponible, ou quand un garde-fou a coupé — jamais un échec
        silencieux, chaque cas est journalisé.
        """
        if not self.disponible():
            return None
        for regle in self.regles_pour(evenement, variables):
            self._dernier[regle["id"]] = time.monotonic()
            # Une invitation ne vaut qu'une fois : sans ce désarmement, le
            # collage SUIVANT retomberait dans la même règle avec un contexte
            # d'attente périmé.
            if regle["declencheur"].get("armement") == "sur_invitation":
                self.desarmer(evenement)
            resultat = self._executer(regle, variables)
            if resultat is not None:
                return resultat
        return None

    def _executer(self, regle: dict, variables: dict) -> Optional[dict]:
        self.arret.clear()
        # Exposé aux implémentations d'outils : elles disposent ainsi de la
        # matière de l'événement (le texte collé, le document…) sans que le
        # modèle ait à la recopier dans ses arguments.
        self.contexte = variables
        gardes = self.desc.get("garde_fous", {})
        boucle = regle.get("boucle", {})
        tours_max = (min(boucle.get("tours_max", 1), gardes.get("tours_max", 12))
                     if boucle.get("actif") else 1)
        limite_temps = time.monotonic() + gardes.get("timeout_s", 60)

        try:
            gbnf = grammaire_pour(regle["outils"])
        except (KeyError, ValueError) as e:
            logger.error(f"🔧 {regle['id']} : grammaire inutilisable ({e}) "
                         f"→ règle ignorée.")
            return None

        systeme = self.rendre(regle["systeme"], variables)
        prompt = self.rendre(regle["prompt"], variables)
        sortie = regle.get("sortie", {})
        # Quelle TÂCHE — donc quel modèle. Une règle qui manipule des images
        # doit tourner sur le VLM, pas sur le petit modèle réactif ; l'inverse
        # produirait une description de ce qu'il n'a pas vu.
        tache = regle.get("modele") or (
            "vision" if any(o.startswith("ecran.") for o in regle["outils"])
            else self.desc.get("tache_defaut", "reactif"))
        escalade = regle.get("escalade")

        for tour in range(tours_max):
            # --- sorties, TOUTES testées avant de solliciter le modèle ---
            if self.arret.is_set():
                self.journal(f"{regle['id']} : interrompu par l'utilisateur.")
                return None
            if time.monotonic() > limite_temps:
                self.journal(f"{regle['id']} : délai dépassé au tour {tour + 1}.")
                return None
            if not self._budget_ok():
                self.journal(f"{regle['id']} : budget d'appels épuisé "
                             f"({gardes.get('appels_max_par_minute')}/min).")
                return None

            self._appels.append(time.monotonic())
            modele = self.modele(tache)
            if modele is None:
                self.journal(f"{regle['id']} : aucun micro-LLM affecté à la "
                             f"tâche « {tache} » — règle ignorée.")
                return None
            try:
                brut = modele.appeler(
                    systeme, prompt, gbnf=gbnf,
                    max_tokens=sortie.get("max_tokens", 256),
                    temperature=sortie.get("temperature", 0.0),
                    arret=self.arret)
                if self.arret.is_set():
                    self.journal(f"{regle['id']} : interrompu en pleine génération.")
                    return None
                appel = json.loads(brut)
            except Exception as e:
                # Une grammaire garantit une génération COMPLÈTE : coupée par
                # max_tokens, elle n'est plus du JSON. La décision, elle, est
                # écrite en premier — on tente donc de la récupérer avant de
                # renoncer, sinon un simple bavardage ferait perdre le tour.
                appel = rattraper_appel(brut)
                if appel is None:
                    coupe = getattr(modele, "last_finish", None) == "length"
                    logger.error(
                        f"🔧 {regle['id']} : sortie tronquée à max_tokens="
                        f"{sortie.get('max_tokens', 256)} et irrécupérable."
                        if coupe else
                        f"🔧 {regle['id']} : appel inexploitable ({e}).")
                    return None
                logger.warning(f"🔧 {regle['id']} : sortie tronquée, mais "
                               f"l'appel « {appel['outil']} » a été récupéré.")

            nom = appel.get("outil")
            args = appel.get("arguments", {}) or {}
            # Les champs déclarés « court » sont descriptifs : on y écrase les
            # emballements de répétition avant qu'ils ne se propagent (entête
            # d'un enrichissement, annonce vocale, journal).
            signature = (OUTIL_FIN if nom == "fin" else OUTILS.get(nom, {})
                         ).get("arguments", {})
            for cle, spec in signature.items():
                if spec.get("court") and isinstance(args.get(cle), str):
                    args[cle] = nettoyer_motif(args[cle])
            appel["pourquoi"] = nettoyer_motif(appel.get("pourquoi", ""))
            self.journal(f"{regle['id']} · {nom} — {appel['pourquoi']}")

            if nom == "fin":
                return None
            if nom == "escalader":
                # Une seule escalade par exécution : sans ce plafond, deux
                # modèles pourraient se renvoyer la demande indéfiniment.
                if tache == (escalade or "planification"):
                    self.journal(f"{regle['id']} : déjà escaladé, on s'arrête.")
                    return None
                tache = escalade or "planification"
                motif = args.get("pourquoi", "")
                self.journal(f"{regle['id']} : escalade vers « {tache} » — {motif}")
                prompt += (f"\n\n[Le modèle réactif a passé la main : {motif}]"
                           f"\nReprends la demande depuis le début.")
                continue
            if nom.startswith("flux."):
                return appel                  # l'appelant tranche
            resultat = self._appeler_outil(nom, args)
            if resultat is None:              # refusé, ou outil absent
                return None
            if OUTILS.get(nom, {}).get("terminal"):
                self.journal(f"{regle['id']} : terminé sur « {nom} ».")
                return None
            prompt += (f"\n\n[{nom} → {resultat}]"
                       f"\nQue fais-tu ensuite ? Termine par « fin » si c'est fait.")

        # Une règle mono-coup qui a fait son action est ARRIVÉE AU BOUT : parler
        # de plafond ferait passer un fonctionnement normal pour un emballement,
        # et masquerait les vrais.
        if boucle.get("actif"):
            self.journal(f"{regle['id']} : plafond de {tours_max} tour(s) atteint.")
        return None

    def _appeler_outil(self, nom: str, args: dict) -> Optional[str]:
        """Exécute un outil, confirmation comprise. None = on s'arrête là."""
        etat = self.desc.get("outils", {}).get(nom, {})
        if not etat.get("actif", False):
            logger.warning(f"🔧 « {nom} » appelé alors qu'il est désactivé.")
            return None
        impl = self.executeur.get(nom)
        if impl is None:
            logger.warning(f"🔧 « {nom} » n'est pas branché dans cette session.")
            return None
        confirmation = self.executeur.get("__confirmer__")
        mode = etat.get("confirmation", "aucune")
        if mode != "aucune" and confirmation is not None:
            if not confirmation(nom, args, mode):
                self.journal(f"{nom} : refusé par l'utilisateur.")
                return None
        annonce = self.executeur.get("__dire__")
        if etat.get("vocaliser") and annonce is not None:
            texte = self.rendre(etat.get("annonce", ""), args) or nom
            annonce(self.desc.get("vocalisation", {}).get("prefixe", "") + texte)
        try:
            return str(impl(args))
        except Exception as e:
            logger.error(f"🔧 « {nom} » a échoué : {e}")
            return f"échec : {e}"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    d = descripteur_defaut()
    pbs = valider(d)
    print(f"Descripteur par défaut : {len(d['regles'])} règles, "
          f"{len(d['outils'])} outils, {len(pbs)} anomalie(s)")
    for pb in pbs:
        print("  -", pb)
    print("\nGrammaire d'une règle de routage :\n")
    print(grammaire_pour(["flux.transmettre", "flux.repondre"]))
