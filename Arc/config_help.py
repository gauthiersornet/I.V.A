#!/usr/bin/env python3
"""
Schéma d'aide à la configuration — la « doc à suivre » qu'utilise le LLM local
en mode ASSISTANCE (local_fn_app_help). Il indexe les BESOINS de l'utilisateur
vers les bons ONGLETS / SECTIONS / CHAMPS, avec une explication à vocaliser.

Le LLM n'a PAS besoin de vision : juste ce schéma + une grammaire d'actions.
Il ouvre l'appli sur le sujet demandé et guide par synthèse vocale.

Voir docs/assistant_config.md pour la boucle complète et les voies de sortie.
"""

# Une entrée par SUJET d'aide. `keywords` sert au routage (le LLM ou un simple
# matching peut choisir le sujet) ; `steps` liste les actions guidées.
CONFIG_HELP = {
    "confidentialite": {
        "titre": "Protéger les données avant envoi cloud",
        "keywords": ["confidentialité", "rgpd", "données", "patient", "santé",
                     "caviarder", "masquer", "secret", "anonymiser", "protéger"],
        "tab": "LLM local",
        "section": "Confidentialité & validation avant envoi",
        "fields": ["confidentiality_level", "local_image_privacy",
                   "local_doc_privacy", "require_send_validation"],
        "guidance": (
            "On règle ici le niveau de caviardage attendu. Choisis le cran : RGPD "
            "pour des données personnelles, Santé/secret pour des données patient "
            "(plus agressif). Ensuite, dis-moi si tu envoies surtout des images "
            "(masquage/description) ou des documents (résumé/anonymisation). Je "
            "recommande de garder la validation avant envoi pour garder le contrôle."),
    },
    "cerveau": {
        "titre": "Choisir le cerveau (Copilot / Claude)",
        "keywords": ["cerveau", "copilot", "claude", "modèle", "compte", "backend"],
        "tab": "Cerveau",
        "section": None,
        "fields": ["llm_backend", "copilot_account", "copilot_headed", "use_local_llm"],
        "guidance": (
            "Choisis le grand modèle : Copilot (données M365 de ton tenant) ou "
            "Claude. Pour Copilot, renseigne ton compte. Tu peux aussi router "
            "l'agentique par le LLM local via l'interrupteur."),
    },
    "llm_local": {
        "titre": "Configurer le LLM local",
        "keywords": ["llm local", "local", "gguf", "modèle local", "qwen",
                     "llama", "api", "lm studio", "transport"],
        "tab": "LLM local",
        "section": "Transport & modèle",
        "fields": ["local_llm_mode", "local_model", "local_mmproj",
                   "local_api_base", "local_api_model"],
        "guidance": (
            "Choisis comment tourne le LLM local : Python en direct (un fichier "
            "GGUF) ou une API locale (LM Studio, llama.cpp server). En Python, "
            "sélectionne le modèle détecté. Sans modèle, laisse « Aucun »."),
    },
    "fonctions_local": {
        "titre": "Rôles du LLM local",
        "keywords": ["fonctions", "rôle", "routage", "agentique", "notes",
                     "réunion", "assistant", "grounding"],
        "tab": "LLM local",
        "section": "Fonctions occupées par le LLM local",
        "fields": ["local_fn_route", "local_fn_interpret", "local_fn_notes",
                   "local_fn_app_help"],
        "guidance": (
            "Coche ce que le LLM local prend en charge : routage, interprétation, "
            "prise de notes de réunion, ou cette assistance. Chaque case ajoute "
            "sa ligne au system prompt du modèle."),
    },
    "voix": {
        "titre": "Reconnaissance et synthèse vocale",
        "keywords": ["voix", "micro", "whisper", "tts", "kokoro", "piper",
                     "synthèse", "audio", "silencieux", "réunion"],
        "tab": "Audio",
        "section": "Synthèse vocale (TTS)",
        "fields": ["whisper", "tts_engine", "kokoro_voice", "tts_silent"],
        "guidance": (
            "Ici tu choisis le modèle de transcription (Whisper) et la voix de "
            "synthèse. Pour une réunion, coche « sortie audio coupée » : les "
            "réponses s'affichent à l'écran sans parler."),
    },
    "peripheriques": {
        "titre": "Micro et haut-parleurs",
        "keywords": ["périphérique", "micro", "haut-parleur", "casque",
                     "entrée", "sortie", "device"],
        "tab": "Audio",
        "section": "Périphériques audio",
        "fields": ["input_device", "output_device"],
        "guidance": (
            "Sélectionne le micro et la sortie audio. Tu peux les changer à chaud "
            "pendant une session via le bouton dans l'onglet Session."),
    },
}


def builtin_doc() -> str:
    """Doc semi-formelle de NOTRE application, EN DUR dans le code (on maîtrise
    notre propre GUI → pas besoin d'un fichier externe). Générée depuis
    CONFIG_HELP pour rester synchro avec l'interface réelle."""
    lines = ["# Configuration de VocalAgent (doc intégrée)", "",
             "Carte : onglets Cerveau / LLM local / Audio / Session.", "",
             "## Sujets d'assistance"]
    for e in CONFIG_HELP.values():
        loc = f"onglet « {e['tab']} »" + (f" → section « {e['section']} »" if e["section"] else "")
        lines += [f"### {e['titre']}",
                  f"- Ouvrir : {loc}",
                  f"- Champs : {', '.join(e['fields'])}",
                  f"- Expliquer : {e['guidance']}", ""]
    lines += ["## Actions : open_tab · expand · highlight · set(champ=valeur) · "
              "ask · explain · show_config · escalate · done (une par tour, visible).",
              "## Sortie : done, « stop » vocal, ou touche Échap (hors-bande)."]
    return "\n".join(lines)


def builtin_tool() -> dict:
    """L'app elle-même comme outil assistable — contrôle DIRECT (self), doc en dur."""
    keywords = sorted({k for e in CONFIG_HELP.values() for k in e["keywords"]})
    return {"name": "Configuration de VocalAgent", "keywords": keywords,
            "path": None, "body": builtin_doc(), "control": "self"}


def topics_index() -> str:
    """Index compact (titre + mots-clés) injecté au LLM pour qu'il route vers un
    sujet SANS charger tout le détail. Le détail est fourni au sujet choisi."""
    lines = ["Sujets d'aide disponibles (choisis-en un selon le besoin) :"]
    for key, e in CONFIG_HELP.items():
        lines.append(f"- {key} : {e['titre']} (mots-clés : {', '.join(e['keywords'][:5])})")
    return "\n".join(lines)


def topic_detail(key: str) -> dict:
    """Détail d'un sujet (onglet, section, champs, guidance) une fois choisi."""
    return CONFIG_HELP.get(key, {})


def build_help_prompt(topic: str = None) -> str:
    """System prompt d'assistance : index des sujets, ou détail d'un sujet précis."""
    base = ("Tu es l'ASSISTANT DE CONFIGURATION de l'application, en mode vocal. "
            "Tu guides l'utilisateur pas à pas : tu ouvres l'onglet/section "
            "concerné, tu expliques brièvement à voix haute, tu poses des "
            "questions, et tu proposes les réglages. Une action à la fois, "
            "toujours visible à l'écran. L'utilisateur peut dire « stop » pour "
            "sortir à tout moment.\n\n")
    if topic and topic in CONFIG_HELP:
        e = CONFIG_HELP[topic]
        return (base + f"Sujet : {e['titre']}.\nOuvre l'onglet « {e['tab']} »"
                + (f" puis la section « {e['section']} »" if e["section"] else "")
                + f".\nChamps concernés : {', '.join(e['fields'])}.\n"
                f"À expliquer : {e['guidance']}")
    return base + topics_index()


if __name__ == "__main__":
    print(build_help_prompt())
    print("\n--- détail 'confidentialite' ---\n")
    print(build_help_prompt("confidentialite"))
