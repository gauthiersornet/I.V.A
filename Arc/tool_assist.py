#!/usr/bin/env python3
"""
Assistance sur OUTIL — framework RÉUTILISABLE piloté par le micro-LLM local.

Le micro-LLM peut assister un utilisateur (en vocal, en local) sur N'IMPORTE
QUEL outil décrit par une DOC SEMI-FORMELLE. VocalAgent lui-même n'est qu'un
outil parmi d'autres (sa doc = docs/tools/*.md).

Cycle (voir docs/assistant_config.md pour la boucle et les voies de sortie) :
  1. l'utilisateur demande de l'aide → le micro-LLM IDENTIFIE l'outil cible
     (par mots-clés, ou en CONFIRMANT avec l'utilisateur) ;
  2. bascule en MODE ASSISTANCE : la doc de l'outil contextualise le micro-LLM ;
  3. boucle agentique suivant la doc, comme un processus interactif ;
  4. ESCALADE optionnelle vers le gros LLM selon la politique déclarée.

Politique d'escalade (déclarée dans le comportement du micro-LLM) :
  - "never"     : jamais (100 % local) ;
  - "on_demand" : seulement quand le micro-LLM le requiert (il est bloqué) ;
  - "always"    : à chaque tour.

Quand on escalade, le micro-LLM PROMPTE le gros LLM avec : la demande utilisateur
+ son propre contexte + un extrait de la doc en cours ; ET la doc COMPLÈTE est
jointe en pièce pour donner au gros LLM une vue d'ensemble de la cible.
"""

import logging
import re
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger("tool_assist")

ROOT = Path(__file__).parent
TOOLS_DIR = ROOT / "docs" / "tools"     # docs semi-formelles des outils assistables

ESCALATION_MODES = ("never", "on_demand", "always")


def _parse_frontmatter(text: str):
    """Extrait un frontmatter YAML léger (name / keywords) + le corps."""
    meta, body = {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    return meta, body


def discover_tools() -> List[dict]:
    """Outils assistables : {name, keywords[], path, body, control}.

    - control="self"     : NOTRE app (doc EN DUR, hooks GUI directs) → 1er de la liste.
    - control="external" : autres apps (docs docs/tools/*.md) → pilotées plus tard
      par Playwright (web) ou pyautogui (desktop) + VLM (grounding UI-TARS).
    """
    import config_help
    out = [config_help.builtin_tool()]           # notre appli : contrôle direct
    if TOOLS_DIR.is_dir():
        for f in sorted(TOOLS_DIR.glob("*.md")):
            try:
                meta, body = _parse_frontmatter(f.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"Doc outil illisible ({f.name}) : {e}")
                continue
            kw = [k.strip() for k in meta.get("keywords", "").split(",") if k.strip()]
            out.append({"name": meta.get("name", f.stem), "keywords": kw,
                        "path": str(f), "body": body, "control": "external"})
    return out


def match_tool(request: str, tools: List[dict]) -> Optional[dict]:
    """Meilleur outil pour une demande (score sur mots-clés). None si ambigu."""
    req = request.lower()
    best, score = None, 0
    for t in tools:
        s = sum(1 for k in t["keywords"] if k.lower() in req)
        if s > score:
            best, score = t, s
    return best if score > 0 else None


def index_prompt(tools: List[dict]) -> str:
    """Index compact des outils assistables (pour router SANS charger le détail)."""
    lines = ["Outils sur lesquels tu peux assister (choisis-en un, confirme au besoin) :"]
    for t in tools:
        lines.append(f"- {t['name']} (mots-clés : {', '.join(t['keywords'][:6])})")
    return "\n".join(lines)


def assist_prompt(tool: dict, max_chars: int = 6000) -> str:
    """System prompt d'assistance CONTEXTUALISÉ sur un outil (sa doc)."""
    return ("Tu es l'ASSISTANT VOCAL sur l'outil « " + tool["name"] + " ». Tu "
            "guides l'utilisateur pas à pas en suivant la documentation ci-dessous, "
            "comme un processus interactif : une action à la fois, tu expliques à "
            "voix haute, tu poses des questions. L'utilisateur peut dire « stop » "
            "pour sortir.\n\n=== DOCUMENTATION DE L'OUTIL ===\n"
            + tool["body"][:max_chars])


def escalation_prompt(tool: dict, user_msg: str, micro_context: str,
                      doc_excerpt: str = "") -> str:
    """Message à envoyer au GROS LLM lors d'une escalade. La doc COMPLÈTE de
    l'outil est jointe séparément (voir escalation_attachment)."""
    excerpt = doc_excerpt or tool["body"][:1500]
    return (f"[Assistance sur l'outil « {tool['name']} »]\n"
            f"Demande de l'utilisateur : {user_msg}\n"
            f"Contexte de l'assistant local : {micro_context}\n"
            f"Extrait de la doc en cours :\n{excerpt}\n\n"
            "La documentation complète de l'outil est jointe pour te donner une "
            "vue d'ensemble. Aide à débloquer l'utilisateur, en une réponse "
            "actionnable que l'assistant local pourra appliquer.")


def escalation_attachment(tool: dict) -> Optional[str]:
    """Chemin de la doc COMPLÈTE à joindre au gros LLM lors d'une escalade.
    Pour l'app intégrée (doc en dur), on écrit la doc dans un fichier temporaire
    afin de pouvoir la joindre comme n'importe quel document."""
    if tool.get("path"):
        return tool["path"]
    tmp = ROOT / "agent_workspace" / "_tool_doc_courante.md"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(f"# {tool['name']}\n\n{tool['body']}", encoding="utf-8")
    return str(tmp)


# ----------------------------------------------------------------------------
# Backend de contrôle de l'application cible.
#   - self     : la GUI de VocalAgent → hooks DIRECTS (App.assist_open_tab/set/…).
#   - external : autre application → Playwright (web) / pyautogui (desktop) +
#                VLM (grounding UI-TARS) pour PERCEVOIR et AGIR. C'est là que le
#                multimodal prend tout son sens (localiser un bouton à l'écran).
# ----------------------------------------------------------------------------
class AppControl:
    """Interface commune que l'orchestrateur appelle, quel que soit l'outil."""
    def open_tab(self, name): raise NotImplementedError
    def expand(self, section): raise NotImplementedError
    def highlight(self, target): raise NotImplementedError
    def set(self, field, value): raise NotImplementedError
    def state(self) -> dict: raise NotImplementedError


class SelfAppControl(AppControl):
    """Contrôle DIRECT de notre GUI (aucun VLM) : délègue aux hooks de l'App."""
    def __init__(self, app):
        self.app = app
    def open_tab(self, name): return self.app.assist_open_tab(name)
    def expand(self, section): return self.app.assist_open_tab(section)  # coarse
    def highlight(self, target): return self.app.assist_highlight(target)
    def set(self, field, value): return self.app.assist_set(field, value)
    def state(self) -> dict: return self.app._collect()


class ExternalAppControl(AppControl):
    """Contrôle d'une AUTRE application (à venir) : Playwright/pyautogui + VLM
    (UI-TARS localise l'élément à l'écran → clic/saisie). Stub pour l'instant."""
    def __init__(self, local_llm=None, driver=None):
        self.local_llm = local_llm   # pour le grounding VLM
        self.driver = driver         # playwright page / pyautogui
    def _todo(self, *a): raise NotImplementedError(
        "Contrôle d'app externe (Playwright/pyautogui + VLM) : à implémenter.")
    open_tab = expand = highlight = set = state = _todo


if __name__ == "__main__":
    tools = discover_tools()
    print(index_prompt(tools) if tools else f"Aucune doc dans {TOOLS_DIR}")
