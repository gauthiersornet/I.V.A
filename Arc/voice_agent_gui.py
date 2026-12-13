"""
Interface graphique de l'agent vocal (voice_agent.py).

    python voice_agent_gui.py

Tout se configure ICI et se persiste dans UN SEUL fichier
(voice_agent.config.json, partagé avec le CLI). Onglets :

  💬 Principal      : échanges, ligne de prompt, dépôt de fichiers (glisser-
                      déposer ou 📎) — le fichier est copié dans le workspace
                      et signalé à Claude.
  🎧 Périphériques  : micro et sortie audio.
  🧠 Modèles        : connexion Claude (forfait Max / API), modèle, STT
                      (tailles Whisper), TTS (moteur + voix).
  ✋ Barge-in       : tous les seuils (VAD, silences, pause réflexe, duel…).
  🤖 Agentic        : outils, workspace, navigateur, journalisation, reprise,
                      interlocuteurs (ajout / auto-détection / 🔇 / ✖).
  📜 Journal        : console intégrale du moteur.

Barre du bas, toujours visible : état en direct + actions CONTEXTUELLES (un
bouton n'est actif que là où il a un sens ; survole-le pour son rôle) :
    ▶ Démarrer   F5              ⏭ Skip        Échap
    🎙️ Micro      Ctrl+Espace     ⏹ Couper      Ctrl+Entrée
    🗑 File (n)   🔁 Reconnexion   prompt        Ctrl+L, ↑/↓ pour l'historique

Les demandes d'autorisation de Claude s'affichent en BANDE au bas de la
conversation (Ctrl+Y autoriser / Ctrl+N refuser) : rien ne bloque l'interface.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, simpledialog, messagebox, filedialog

import micro_cerveau as mcer
import micro_llm as mllm
import micro_palette as mpal
import micro_pilote as mpil
import micro_socle as msoc
import voice_agent as va

try:                                    # glisser-déposer natif (optionnel)
    from tkinterdnd2 import DND_FILES, TkinterDnD
    ROOT_CLS = TkinterDnD.Tk
except ImportError:                     # pas installé → bouton 📎 seulement
    DND_FILES = None
    ROOT_CLS = tk.Tk

BG      = "#1e1f24"
BG_ALT  = "#26272e"
FG      = "#e8e8ea"
FG_DIM  = "#9a9aa5"
ACCENT  = "#4f8cff"
GREEN   = "#3ddc84"
ORANGE  = "#ffb454"
RED     = "#ff6b6b"

STATES = {
    "ready":   ("🟢", "Prêt — parle quand tu veux"),
    "listen":  ("👂", "J'écoute…"),
    "think":   ("🤔", "Claude réfléchit…"),
    "speak":   ("🔊", "L'agent parle (Échap pour passer)"),
    "pause":   ("⏸️", "En pause — je t'écoute"),
    "perm":    ("🔐", "Autorisation demandée — réponds ci-dessous"),
    "record":  ("📼", "Enregistrement d'une voix — parle !"),
    "loading": ("⏳", "Chargement des modèles…"),
    "stopped": ("⚫", "Arrêté — configure puis ▶ Démarrer (F5)"),
    "error":   ("❌", "Erreur — voir l'onglet Journal"),
}

# États dans lesquels chaque bouton a un sens (sinon : grisé).
BTN_ACTIVE_STATES = {
    # Le bouton principal sert aussi à ARRÊTER : actif dès que la session
    # tourne (seuls le chargement et l'enrôlement le neutralisent).
    "start": {"stopped", "error", "ready", "listen", "think", "speak",
              "pause", "perm"},
    "skip":  {"speak", "pause"},
    "stop":  {"think", "speak", "pause", "perm"},
    "mic":   {"ready", "listen", "think", "speak", "pause", "perm"},
    "presse":   {"ready", "listen", "think", "speak", "pause", "perm"},
    # L'écriture ne dépend pas d'une règle d'événement : le post-traitement
    # d'une réponse peut déposer une commande sans qu'on lise jamais rien.
    "presse_img": {"ready", "listen", "think", "speak", "pause", "perm"},
    "joindre":  {"ready", "listen", "think", "speak", "pause", "perm"},
    "capturer": {"ready", "listen", "think", "speak", "pause", "perm"},
    "presse_w": {"ready", "listen", "think", "speak", "pause", "perm"},
    "ecran":    {"ready", "listen", "think", "speak", "pause", "perm"},
    "reco":  {"ready", "listen", "think", "speak", "pause", "perm", "error"},
}

# Couleur de la pastille dans la zone de notification : fenêtre réduite,
# l'état de la session doit rester lisible d'un coup d'œil.
TRAY_COULEURS = {
    "ready": GREEN, "listen": GREEN, "think": ACCENT, "speak": ORANGE,
    "pause": ORANGE, "perm": ORANGE, "record": ORANGE,
    "loading": FG_DIM, "stopped": FG_DIM, "error": RED,
}

CONFIG_PATH = va.ROOT / "voice_agent.config.json"

# Champs numériques de l'onglet Barge-in : (champ Config, libellé, pas)
BARGEIN_FIELDS = [
    ("vad_threshold",           "Seuil VAD [0-1] (monte si bruit de fond)", 0.05),
    ("silence_ms",              "Silence de fin de phrase (ms)", 100),
    ("min_speech_ms",           "Parole minimale d'une phrase (ms)", 50),
    ("min_speech_hard_ms",      "Plancher bruit — zone grise Whisper (ms)", 25),
    ("eou_threshold",           "Fin de tour sémantique : seuil p(fini)", 0.005),
    ("eou_patience_ms",         "Patience si phrase incomplète (ms)", 250),
    ("bargein_pause_ms",        "Pause réflexe du TTS après (ms de parole ; 0=off)", 50),
    ("bargein_min_speech_ms",   "Coupure ferme du TTS après (ms de parole)", 250),
    ("bargein_silent_min_ms",   "Prise de parole si agent silencieux (ms)", 100),
    ("bargein_contrast_margin", "Duel : marge de doute |Δ|", 0.01),
    ("user_similarity_min",     "Similarité mini à une voix connue", 0.05),
    ("new_voice_max_similarity", "En dessous = NOUVELLE voix (sinon on "
                                 "raccroche au plus proche)", 0.01),
]

# Diarisation en ligne (onglet Agentic, sous les interlocuteurs).
DIARIZE_FIELDS = [
    ("speaker_window_ms",       "Fenêtre d'analyse du locuteur (ms)", 100),
    ("speaker_inertia",         "Prime au locuteur courant", 0.01),
    ("speaker_inertia_tau_s",   "…qui s'efface après (s de silence)", 0.25),
    ("speaker_carryover",       "Prime au locuteur du tour précédent", 0.01),
    ("speaker_switch_votes",    "Fenêtres concordantes pour changer", 1),
    ("speaker_switch_margin",   "Écart franc = bascule immédiate", 0.01),
    ("new_voice_votes",         "Fenêtres avant de supposer un INCONNU", 1),
    ("speaker_min_segment_ms",  "Tronçon minimal par locuteur (ms)", 100),
]

WHISPER_IDS = ["large-v3-turbo", "large-v3", "large-v2", "medium",
               "small", "base", "tiny"]

# Cerveaux disponibles : (clé de config, libellé affiché)
BRAINS = [
    ("none", "Aucun — transcription et identification seules"),
    ("claude", "Claude — Agent SDK (forfait Max ou clé API)"),
    ("copilot", "M365 Copilot (piloté via Edge)"),
    ("llamacpp", "LLM local embarqué (llama.cpp, GGUF)"),
    ("openai", "Serveur compatible OpenAI (llama-server, LM Studio…)"),
    ("fake", "Simulé — pour tester la chaîne audio"),
]
BRAIN_HINTS = {
    "none": "Rien ne sort du poste : la parole est transcrite, les locuteurs "
            "identifiés, les tours journalisés. Aucune synthèse vocale.",
    "claude": "Le contenu des échanges est envoyé à Anthropic. Micro, "
              "transcription et synthèse restent sur ce poste.",
    "copilot": "Les échanges passent par ta session M365 Copilot dans Edge.",
    "llamacpp": "Le modèle est chargé dans l'application. Le placement GPU/RAM "
                "est calculé selon la VRAM libre — jamais de saturation.",
    "openai": "Le modèle vit dans son propre processus. Permet un gros modèle "
              "et les placements fins de llama.cpp (--cpu-moe).",
    "fake": "Réponses toutes faites, sans aucun appel de modèle.",
}
# Transports possibles d'un micro-LLM — toujours local, jamais de cloud.
# Conservé pour la compatibilité : la liste des micro-LLM les propose
# désormais entrée par entrée (cf. _build_micro_modeles).
HELPERS = [
    ("none", "Aucun — le cerveau vocal travaille seul"),
    ("python", "GGUF embarqué (llama.cpp)"),
    ("api", "Serveur local compatible OpenAI"),
]


# ---------------------------------------------------------------------------
# Pont vers la palette du micro-LLM v2 (étage 1, § E de la doctrine)
# ---------------------------------------------------------------------------
# Les variables COMMUNES sont, pour la plupart, connues de l'interface et
# d'elle seule : ce sont les interrupteurs, le badge de la file, l'onglet
# ouvert. Le moteur, lui, sait ce qui s'est passé ; l'interface sait dans quel
# cadre. Le micro-contexte se compose donc ici.

# Les clés de `BRAINS` sont techniques ; la palette a son vocabulaire fermé
# (§ E.2). Une seule table de correspondance, pour qu'aucune valeur hors
# ensemble ne parte vers une catégorielle.
CERVEAU_PALETTE = {"none": "aucun", "claude": "claude", "copilot": "copilot",
                   "llamacpp": "local", "openai": "serveur", "fake": "simule"}

# Champs réglables depuis l'interface : identifiant de configuration → onglet
# et accesseur. C'est ce que publie `ui_instantane` (§ E.7), et ce que
# l'assistance pourra désigner par son `id` — jamais par une chaîne libre.
CHAMPS_INTERFACE = {
    "llm_backend":      ("models",  lambda g: g._brain()),
    "llm_model_path":   ("models",  lambda g: g.gguf_entry.get().strip()),
    "llm_api_base":     ("models",  lambda g: g.localapi_entry.get().strip()),
    "llm_api_model":    ("models",  lambda g: g.apimodel_entry.get().strip()),
    "claude_model_id":  ("models",  lambda g: g.model_box.get()),
    "whisper_path":     ("models",  lambda g: g.stt_box.get().strip()),
    "tts_engine":       ("models",  lambda g: g.tts_box.get()),
    "kokoro_voice":     ("models",  lambda g: g.voice_box.get()),
    "piper_voice":      ("models",  lambda g: g.piper_entry.get().strip()),
    "offline_models":   ("models",  lambda g: g.offline_var.get()),
    "input_device":     ("dev",     lambda g: g.in_box.get()),
    "output_device":    ("dev",     lambda g: g.out_box.get()),
    "use_speaker_gate": ("dev",     lambda g: not g.headset_var.get()),
    "mic_gate_db":      ("dev",     lambda g: g.gate_var.get()),
    "audio_cues":       ("dev",     lambda g: g.cues_var.get()),
    "agent_mode":       ("agentic", lambda g: g.agent_var.get()),
    "mcp_playwright":   ("agentic", lambda g: g.browser_var.get()),
    "resume":           ("agentic", lambda g: g.resume_var.get()),
    "log_conversations": ("agentic", lambda g: g.convlog_var.get()),
    "agent_workdir":    ("agentic", lambda g: g.workdir_entry.get().strip()),
    "auto_detect_speakers": ("agentic", lambda g: g.autodetect_var.get()),
    "confirm_actions":  ("agentic", lambda g: g.confirm_var.get()),
    "diarize":          ("agentic", lambda g: g.diarize_var.get()),
    "use_turn_detector": ("barge",  lambda g: g.eou_var.get()),
    "expert_mode":      ("*",       lambda g: g.expert_var.get()),
}


def _resume_autorisations(bascules: dict, mode_capture: str) -> str:
    """Ce que l'agent a le droit de percevoir, en une ligne (§ E.2, txt≤120).

    Compact à dessein : un petit modèle noyé sous le contexte arbitre moins
    bien. Une bascule dont l'état est inconnu (moteur arrêté) est dite telle,
    jamais supposée ouverte.
    """
    def dire(cle, libelle):
        etat = bascules.get(cle)
        return f"{libelle}:{'?' if etat is None else ('on' if etat else 'off')}"

    return " ".join([dire("mic", "micro"), dire("presse", "presse"),
                     dire("presse_img", "images"), dire("presse_w", "ecriture"),
                     f"ecran:{mode_capture}"])


def _resume_confidentialite(cfg) -> str:
    """Cran et régimes en vigueur (§ E.2, txt≤160)."""
    g = lambda k, d="off": getattr(cfg, k, d) or d
    return (f"cran={g('confidentiality_level', 'aucun')} "
            f"images={g('local_image_privacy')} "
            f"documents={g('local_doc_privacy')}")


class HoteGui(mpil.Hote):
    """L'interface, vue par le pilote du micro-LLM.

    C'est ici, et nulle part ailleurs, que les décisions du micro-LLM
    deviennent des gestes. Le pilote ne sait pas joindre un presse-papier ni
    taper au clavier — il sait seulement qu'il faut le faire maintenant. Un
    outil que cette table ne connaît pas est REFUSÉ, pas tenté.
    """

    def __init__(self, gui):
        self.gui = gui

    # --- perception ---------------------------------------------------------
    def variables(self):
        return self.gui._variables_interface()

    def hors_bande(self):
        """Ce qui coupe sans passer par le modèle : le ⏹ et l'arrêt de session."""
        if self.gui._stopping or self.gui.agent is None:
            return "session arrêtée"
        return None

    def poignees(self):
        agent, cfg = self.gui.agent, self.gui._cfg_vivante()
        return {"fichiers": mpal.lister_workspace(
                    getattr(cfg, "agent_workdir", "")),
                "sujets": list(msoc._sujets_aide()),
                "evenements": list(msoc.EVENEMENTS),
                "champs": [{"id": i, "options": []} for i in CHAMPS_INTERFACE]}

    def capacites_backend(self):
        """Ce que le cerveau principal sait RECEVOIR (§ F.5, facteur 4)."""
        agent = self.gui.agent
        if agent is None:
            return []
        cerveau = mcer.pour_backend(getattr(agent, "llm", None),
                                    self.gui._cfg_vivante())
        caps = set()
        if cerveau.sait("image"):
            caps.add("vlm_general")
        return sorted(caps)

    # --- action -------------------------------------------------------------
    def executer(self, outil, arguments, etat=None):
        geste = self.GESTES.get(outil)
        if geste is None:
            return False, f"« {outil} » n'est pas branché dans l'interface"
        return geste(self, dict(arguments or {}))

    def dire(self, texte):
        agent = self.gui.agent
        self.gui._chat_append("micro-LLM", texte, "system")
        if agent is not None and hasattr(agent, "say"):
            try:
                agent.say(texte)
            except Exception as e:
                logging.getLogger("gui").debug(f"annonce : {e}")

    def demander(self, texte):
        self.dire(texte)

    # --- les gestes, un par outil ------------------------------------------
    def _joindre_presse(self, args):
        agent = self.gui.agent
        if agent is None or not hasattr(agent, "joindre_presse_papier"):
            return False, "presse-papier indisponible"
        r = agent.joindre_presse_papier()
        self.gui._maj_attente()
        return True, r

    def _capturer(self, args):
        agent = self.gui.agent
        if agent is None or not hasattr(agent, "capturer_et_joindre"):
            return False, "capture indisponible"
        r = agent.capturer_et_joindre()
        self.gui._maj_attente()
        return True, r

    def _armer_dictee(debouche):
        def geste(self, args):
            d = getattr(self.gui.agent, "dictee", None)
            if d is None:
                return False, "dictée indisponible"
            return d.armer(debouche, locuteur=self.gui._locuteur_courant(),
                           etiqueter=self.gui.etiqueter_locuteur,
                           portee=args.get("portee", "jusqu_a_stop"))
        return geste

    def _transmettre(self, args):
        return True, "transmis tel quel"

    def _permission(self, args):
        return True, args.get("decision", "demander")

    def _rien(self, args):
        return True, ""

    GESTES = {
        "flux.transmettre": _transmettre,
        "flux.permission": _permission,
        "presse_papier.joindre": _joindre_presse,
        "presse_papier.joindre_image": _joindre_presse,
        "ecran.capturer": _capturer,
        "dictee.armer_presse_papier": _armer_dictee("presse_papier"),
        "dictee.armer_clavier": _armer_dictee("clavier"),
        "dictee.armer_fichier": _armer_dictee("fichier"),
        "fin": _rien,
    }


def _url_locale(url: str) -> bool:
    """L'URL désigne-t-elle cette machine ou le réseau interne ?

    Sert à ne promettre la confidentialité que quand elle est vraie : un
    « serveur compatible OpenAI » peut très bien être un service distant.
    """
    if not url:
        return False
    from urllib.parse import urlparse
    hote = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    if hote in ("localhost", "127.0.0.1", "::1", "0.0.0.0", ""):
        return True
    if hote.endswith(".local") or hote.startswith(("10.", "192.168.")):
        return True
    if hote.startswith("172."):                      # 172.16.0.0/12
        try:
            return 16 <= int(hote.split(".")[1]) <= 31
        except (IndexError, ValueError):
            return False
    return False


class Tooltip:
    """Bulle d'aide au survol — dit à quoi sert le bouton et son raccourci."""

    def __init__(self, widget, text: str):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _e=None):
        if self.tip is not None:
            return
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() - 30
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, bg="#33343c", fg=FG,
                 font=("Segoe UI", 8), padx=8, pady=3,
                 relief="flat").pack()

    def _hide(self, _e=None):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class ScrollFrame(tk.Frame):
    """Cadre à défilement vertical — garde les onglets denses utilisables
    même dans une petite fenêtre. Le contenu se place dans `.inner`."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self._canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        vsb = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self.inner = tk.Frame(self._canvas, bg=BG)
        self.inner.bind("<Configure>", lambda _e: self._canvas.configure(
            scrollregion=self._canvas.bbox("all")))
        win = self._canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self._canvas.bind("<Configure>",
                          lambda e: self._canvas.itemconfigure(win, width=e.width))
        self._canvas.configure(yscrollcommand=vsb.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        # Molette : seulement quand le pointeur est sur CE cadre.
        self.bind("<Enter>", lambda _e: self._canvas.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda _e: self._canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event):
        self._canvas.yview_scroll(int(-event.delta / 120), "units")


class QueueLogHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        try:
            self.q.put_nowait(record)
        except queue.Full:
            pass


def _audio_devices():
    import sounddevice as sd
    ins, outs = [(None, "(défaut système)")], [(None, "(défaut système)")]
    for i, d in enumerate(sd.query_devices()):
        label = f"{i}: {d['name']}"
        if d["max_input_channels"] > 0:
            ins.append((i, label))
        if d["max_output_channels"] > 0:
            outs.append((i, label))
    return ins, outs


def _whisper_choices() -> list:
    """Modèles Whisper locaux (models/whisper-fast-*) puis ids téléchargeables."""
    local = [str(d) for d in sorted((va.ROOT / "models").glob("whisper-fast-*"))
             if (d / "model.bin").exists()]
    return local + WHISPER_IDS


class VoiceAgentGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: "queue.Queue[logging.LogRecord]" = queue.Queue(maxsize=1000)
        self.agent = None
        self.agent_thread: threading.Thread | None = None
        self._assistant_open = False
        self._voice_dialog_open = False
        self.mute_vars: dict = {}
        self._pending_deposits: list[str] = []   # fichiers déposés avant démarrage
        self.cfg0 = va.Config(**va._load_config_file(None))
        self.state = "stopped"                   # pilote l'activation des boutons
        self._stopping = False                   # arrêt de session en cours
        # Permissions inline : demandes du thread SDK → bande dans le chat.
        self._perm_queue: "queue.Queue[dict]" = queue.Queue()
        self._perm_current: dict | None = None
        self._always_allow: set[str] = set()     # outils validés pour la session
        self._prompt_history: list[str] = []     # ↑/↓ dans la ligne de prompt
        self._history_idx = 0
        self._tray = None                        # icône de la zone de notification
        self._tray_averti = False                # bulle « ça tourne toujours »
        self._tray_travaux: "queue.Queue[str]" = queue.Queue()   # menu → fil Tk
        # Où part la parole transcrite, et sous quelle forme (mode GLOBAL,
        # distinct du micro-processus de dictée).
        self.sortie_vocale = "normale"
        self.etiqueter_locuteur = False
        # Le micro-LLM v2 : socle, files, processus. Créé au démarrage de la
        # session, parce qu'il dépend du cerveau choisi et des modèles affectés.
        self.pilote = None

        root.title("Agent vocal — Claude")
        root.geometry("680x400")
        root.minsize(560, 320)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", lambda: os._exit(0))
        # L'icône vit dans un fil détaché : sans ça elle reste après la fenêtre.
        root.bind("<Destroy>", self._tray_arreter, add="+")
        root.bind("<Unmap>", self._reduire_dans_tray, add="+")

        self._build_styles()
        self._build_statusbar()
        self._build_tabs()
        self._bind_shortcuts()
        self._setup_tray()
        self._apply_expert_mode()      # interface sobre par défaut
        self._watch_live_settings()    # les seuils s'appliquent sans redémarrer

        handler = QueueLogHandler(self.q)
        handler.setLevel(logging.INFO)
        logging.getLogger("voice_agent").addHandler(handler)

        self._set_state("stopped")
        root.after(80, self._poll)

    # ----------------------------------------------------------- raccourcis --
    def _bind_shortcuts(self):
        """Raccourcis globaux : les gestes fréquents sans quitter le clavier.

        Ils respectent les MÊMES conditions que les boutons (un raccourci ne
        déclenche pas une action qui serait grisée).
        """
        def guarded(key, action):
            def handler(_e=None):
                if self.state in BTN_ACTIVE_STATES[key]:
                    action()
                return "break"
            return handler

        b = self.root.bind_all
        b("<F5>", guarded("start", self._start))
        b("<Escape>", guarded("skip", self._skip_speech))
        b("<Control-space>", guarded("mic", self._toggle_mute))
        b("<Control-Shift-V>", guarded("presse", self._toggle_presse))
        b("<Control-Shift-C>", guarded("presse_w", self._toggle_presse_ecriture))
        b("<Control-Shift-E>", guarded("ecran", self._toggle_ecran))
        b("<Control-Shift-I>", guarded("presse_img", self._toggle_presse_image))
        b("<Control-Shift-J>", guarded("joindre", self._forcer_jonction))
        b("<Control-Shift-S>", guarded("capturer", self._forcer_capture))
        self.btns["joindre"].bind("<Button-3>", self._oublier_jonctions)
        b("<Control-Return>", guarded("stop", self._force_stop))
        b("<Control-y>", lambda _e: self._resolve_perm(True))
        b("<Control-n>", lambda _e: self._resolve_perm(False))
        b("<Control-l>", lambda _e: self.prompt.focus_set())
        b("<Control-Shift-M>", self._masquer)

    # -------------------------------------------- zone de notification (tray) --
    # Le menu de l'icône réutilise les CLÉS des boutons de la barre : même
    # condition d'activation, même méthode appelée. Rien ne peut donc diverger
    # entre ce qu'on peut faire fenêtre ouverte et fenêtre réduite.
    # Les bascules sont libellées à l'IMPÉRATIF : « Désactiver le micro » dit
    # ce que le clic va faire. Un simple « Micro » coché laisserait le doute
    # entre l'état affiché et l'action déclenchée — au pire moment.
    TRAY_BASCULES = [
        ("mic",        "le micro",                        "_toggle_mute"),
        ("presse",     "la lecture du presse-papier",     "_toggle_presse"),
        ("presse_img", "la lecture des images copiées",   "_toggle_presse_image"),
        ("presse_w",   "l'écriture dans le presse-papier", "_toggle_presse_ecriture"),
    ]
    # Sans pictogramme : un menu Win32 les rend en monochrome, souvent en
    # carré vide. Le texte seul reste lisible partout.
    # Mode de SORTIE de la transcription (§ dictée, mode global).
    #
    # À distinguer du micro-processus de dictée : celui-ci est ponctuel et
    # arbitré (« saisis ma prochaine phrase »), le mode global est un
    # interrupteur — tout ce qui est transcrit part au débouché, jusqu'à ce
    # qu'on le coupe. Pour une réunion de quarante minutes, on ne veut pas un
    # appel modèle par phrase.
    SORTIES_VOCALES = [
        ("normale", "Normale — la parole va au cerveau vocal"),
        ("presse_papier", "Tout vers le presse-papier"),
        ("clavier", "Tout vers la frappe clavier"),
        ("fichier", "Tout vers un fichier de séance"),
    ]

    TRAY_ACTIONS = [
        ("joindre",  "Joindre le presse-papier maintenant", "_forcer_jonction"),
        ("capturer", "Capturer l'écran maintenant",         "_forcer_capture"),
        ("skip",     "Passer la parole en cours",           "_skip_speech"),
        ("stop",     "Couper le tour en cours",             "_force_stop"),
    ]

    def _setup_tray(self):
        """Installe l'icône de la zone de notification et son menu.

        Réduire ne doit pas revenir à perdre la main : ce qu'on coupe en
        urgence — le micro d'abord — reste à un clic droit, sans rouvrir la
        fenêtre. Sans pystray, tout continue de marcher ; « réduire » redevient
        simplement une minimisation classique.
        """
        try:
            import pystray
        except ImportError:
            logging.getLogger("gui").debug(
                "pystray absent : réduction = minimisation classique")
            return

        def actif(cle):
            return lambda _i: self.state in BTN_ACTIVE_STATES[cle]

        def bascule(cle, quoi, methode):
            return pystray.MenuItem(
                lambda _i, c=cle, q=quoi: self._libelle_bascule(c, q),
                self._tray_faire(cle, methode), enabled=actif(cle))

        menu = pystray.Menu(
            pystray.MenuItem(lambda _i: self._tray_titre(),
                             self._tray_afficher, default=True),
            pystray.Menu.SEPARATOR,
            *[bascule(*b) for b in self.TRAY_BASCULES],
            pystray.MenuItem(
                lambda _i: "Capture d'écran : " + va.VoiceAgent.CAPTURE_LIBELLES.get(
                    self._mode_capture(), "désactivée"),
                self._tray_faire("ecran", "_toggle_ecran"),
                enabled=actif("ecran")),
            pystray.Menu.SEPARATOR,
            # Sous-menu : où part la transcription. Radio, parce que les
            # débouchés s'excluent — parler ne peut pas aller à deux endroits.
            pystray.MenuItem(
                lambda _i: "Sortie de la parole : " + dict(
                    self.SORTIES_VOCALES).get(self.sortie_vocale,
                                              "normale").split(" —")[0].lower(),
                pystray.Menu(*[
                    pystray.MenuItem(
                        lib, self._tray_sortie(cle),
                        checked=lambda _i, c=cle: self.sortie_vocale == c,
                        radio=True)
                    for cle, lib in self.SORTIES_VOCALES],
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem(
                        "Étiqueter avec le nom du locuteur",
                        self._tray_faire("mic", "_basculer_etiquette"),
                        checked=lambda _i: self.etiqueter_locuteur))),
            pystray.Menu.SEPARATOR,
            *[pystray.MenuItem(lib, self._tray_faire(cle, met),
                               enabled=actif(cle))
              for cle, lib, met in self.TRAY_ACTIONS],
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda _i: "Arrêter la session" if self.agent is not None
                else "Démarrer la session",
                self._tray_faire("start", "_start"), enabled=actif("start")),
            pystray.MenuItem("Quitter", self._tray_quitter),
        )
        try:
            self._tray = pystray.Icon("VocalAgent", self._tray_image(),
                                      "VocalAgent", menu)
            # `run_detached()` lancerait un fil NON démon : Python joint ces
            # fils-là AVANT les handlers d'arrêt, donc le moindre plantage du
            # fil principal laisserait le processus suspendu pour toujours,
            # icône comprise. Un fil démon meurt avec le programme ; l'arrêt
            # propre reste assuré par `_tray_arreter`.
            threading.Thread(target=self._tray.run, name="tray-vocalagent",
                             daemon=True).start()
        except Exception as e:                    # backend absent, session RDP…
            logging.getLogger("gui").debug(f"zone de notification : {e}")
            self._tray = None

    def _libelle_bascule(self, cle: str, quoi: str) -> str:
        """« Désactiver le micro » quand il est ouvert, « Activer » sinon.

        L'entrée annonce l'EFFET du clic, pas l'état courant : on ne veut pas
        que quelqu'un coupe le micro en croyant le rouvrir.
        """
        actif = self._etat_bascules().get(cle)
        verbe = "Désactiver" if actif else "Activer"
        return f"{verbe} {quoi}"

    def _mode_capture(self) -> str:
        agent = self.agent
        return getattr(getattr(agent, "cfg", None), "capture_mode", "off")

    def _etat_bascules(self) -> dict:
        """État RÉEL des interrupteurs, lisible depuis le fil de pystray.

        On interroge le moteur, pas le libellé des boutons : le menu doit dire
        ce qui est, même si l'état a changé sans passer par un clic.
        """
        agent = self.agent
        if agent is None:
            return {}
        micro = None
        try:
            if getattr(agent, "mic", None) is not None:
                micro = not agent.mic.is_muted()
        except Exception:
            micro = None
        return {"mic": micro,
                "presse": bool(getattr(agent, "presse_active", False)),
                "presse_img": bool(getattr(agent, "presse_image", False)),
                "presse_w": bool(getattr(agent, "presse_ecriture", False))}

    def _tray_titre(self) -> str:
        etat = STATES.get(self.state, ("", ""))[1]
        return f"VocalAgent — {etat}"

    def _tray_image(self):
        """Pastille colorée : l'état de la session se lit sans rouvrir.

        Micro coupé = barre rouge en travers, parce que c'est la seule chose
        qu'on veut vérifier d'un regard quand la fenêtre est réduite.
        """
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse([5, 5, 59, 59], fill=TRAY_COULEURS.get(self.state, FG_DIM))
        if self._etat_bascules().get("mic") is False:
            d.line([13, 51, 51, 13], fill=RED, width=9)
        return img

    def _tray_faire(self, cle: str, methode: str):
        """Emballe une commande du menu pour qu'elle s'exécute sur le fil Tk.

        Le menu tourne dans le fil de pystray ; toucher aux widgets depuis là
        fige ou plante. On applique au passage la même condition d'activation
        que le bouton correspondant : une entrée grisée reste cliquable sur
        certains systèmes.
        """
        def lancer(_icon=None, _item=None):
            if self.state not in BTN_ACTIVE_STATES[cle]:
                return
            self._tray_travaux.put(methode)
        return lancer

    def _tray_sortie(self, cle: str):
        """Bascule le mode global de sortie de la parole, depuis le menu."""
        def lancer(_icon=None, _item=None):
            self._tray_travaux.put(f"_sortie_{cle}")
        return lancer

    # Une méthode par débouché : `_tray_pomper` n'exécute que des noms de
    # méthode, jamais des données du menu — le menu ne peut donc pas faire
    # appeler autre chose que ces quatre-là.
    def _sortie_normale(self):      self._basculer_sortie("normale")
    def _sortie_presse_papier(self): self._basculer_sortie("presse_papier")
    def _sortie_clavier(self):      self._basculer_sortie("clavier")
    def _sortie_fichier(self):      self._basculer_sortie("fichier")

    def _basculer_sortie(self, cle: str):
        """Tout ce qui est transcrit part désormais là — ou plus nulle part.

        La frappe clavier s'arme sur la FENÊTRE au premier plan : c'est la
        même garde que le micro-processus, et pour la même raison — un
        alt-tab ne doit pas envoyer la suite ailleurs.
        """
        if cle == self.sortie_vocale:
            cle = "normale"                       # re-cliquer sur le mode actif
        agent = self.agent
        dictee = getattr(agent, "dictee", None) if agent else None
        if cle != "normale":
            if dictee is None:
                self._chat_append("système", "Le mode de sortie n'est "
                                             "pilotable qu'une fois le moteur "
                                             "démarré.", "system")
                return
            ok, motif = dictee.armer(cle, locuteur=self._locuteur_courant(),
                                     etiqueter=self.etiqueter_locuteur,
                                     portee="jusqu_a_stop")
            if not ok:
                self._chat_append("système", f"⚠️ {motif}", "system")
                return
        elif dictee is not None and dictee.actif:
            self._chat_append("système", "📝 " + dictee.desarmer(), "system")
        self.sortie_vocale = cle
        libelle = dict(self.SORTIES_VOCALES)[cle]
        self._chat_append("système", f"📝 {libelle}.", "system")
        self._tray_rafraichir()

    def _basculer_etiquette(self):
        """« [Gauthier] » devant chaque passage, ou non.

        Utile pour un compte rendu de séance, nuisible dans un presse-papier
        où l'on va coller du code — d'où le réglage plutôt qu'un défaut.
        """
        self.etiqueter_locuteur = not self.etiqueter_locuteur
        agent = self.agent
        dictee = getattr(agent, "dictee", None) if agent else None
        if dictee is not None and dictee.actif:
            dictee.etiqueter = self.etiqueter_locuteur
        self._chat_append(
            "système",
            "📝 Les passages seront étiquetés avec le nom du locuteur."
            if self.etiqueter_locuteur else
            "📝 Plus d'étiquette de locuteur.", "system")

    def _locuteur_courant(self) -> str:
        return getattr(self.agent, "_last_speaker", None) or "Inconnu"

    def _tray_pomper(self):
        """Exécute, sur le fil Tk, ce que le menu de l'icône a demandé.

        Une file plutôt qu'un `after()` : depuis un autre fil, `after()` exige
        que la boucle Tk soit déjà lancée, et lève sinon. La file, elle, est
        vraie en toutes circonstances — `_poll` la vide douze fois par seconde.
        """
        fait = False
        while True:
            try:
                methode = self._tray_travaux.get_nowait()
            except queue.Empty:
                break
            fait = True
            try:
                getattr(self, methode)()
            except Exception as e:
                logging.getLogger("gui").warning(
                    f"menu de l'icône ({methode}) : {e}")
        if fait:
            self._tray_rafraichir()

    def _tray_rafraichir(self):
        """Remet l'icône et le menu en phase avec l'état réel."""
        if self._tray is None:
            return
        try:
            self._tray.icon = self._tray_image()
            self._tray.title = self._tray_titre()
            self._tray.update_menu()
        except Exception as e:
            logging.getLogger("gui").debug(f"rafraîchissement de l'icône : {e}")

    def _tray_notifier(self, titre: str, message: str):
        if self._tray is None:
            return
        try:
            self._tray.notify(message, titre)
        except Exception:
            pass                              # les bulles sont un confort, pas un dû

    def _masquer(self, _e=None):
        """Réduit dans la zone de notification — la session, elle, continue."""
        if self._tray is None:
            self.root.iconify()               # pas d'icône : minimisation simple
            return "break"
        self.root.withdraw()                  # quitte aussi la barre des tâches
        if not self._tray_averti:
            self._tray_averti = True
            self._tray_notifier(
                "VocalAgent tourne toujours",
                "Clic sur l'icône pour rouvrir, clic droit pour le micro et "
                "les captures. « Quitter » y ferme vraiment l'application.")
        self._tray_rafraichir()
        return "break"

    def _reduire_dans_tray(self, event=None):
        """Le bouton « _ » de Windows envoie AUSSI dans la zone de notification.

        Sinon réduire laisserait une vignette dans la barre des tâches, ce qui
        est précisément ce qu'on cherche à éviter. L'icône, elle, ramène tout.
        """
        if self._tray is None or event.widget is not self.root:
            return
        if self.root.state() == "iconic":       # vraie minimisation, pas un
            self._masquer()                     # simple passage en arrière-plan

    def _tray_afficher(self, _icon=None, _item=None):
        self._tray_travaux.put("_restaurer")

    def _restaurer(self):
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def _tray_quitter(self, _icon=None, _item=None):
        self._tray_arreter()
        os._exit(0)

    def _tray_arreter(self, event=None):
        """Retire l'icône. Sans ça, elle survit à la fenêtre (fil détaché)."""
        if event is not None and event.widget is not self.root:
            return                            # <Destroy> d'un widget quelconque
        tray, self._tray = self._tray, None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass

    # ------------------------------------- micro-contexte du micro-LLM v2 --
    def _cfg_vivante(self):
        """La config qui FAIT FOI : celle du moteur s'il tourne, sinon la nôtre.

        Les deux divergent volontiers — on peut modifier un champ sans
        redémarrer. Publier la config de l'interface pendant qu'une session
        tourne décrirait un agent qui n'existe pas.
        """
        agent = self.agent
        return getattr(agent, "cfg", None) or self.cfg0

    def _ui_instantane(self) -> str:
        """L'onglet ouvert et ce qu'on peut y régler (§ E.7).

        On ne publie que les champs de l'onglet COURANT : c'est là que se
        trouve l'utilisateur, c'est de là qu'on peut le guider. Publier les
        cent réglages de l'application reviendrait à noyer la seule
        information utile — où il en est.
        """
        courant = "main"
        try:
            selection = str(self.nb.select())
            for cle, page in self.tab_pages.items():
                if str(page) == selection:
                    courant = cle
                    break
        except tk.TclError:
            pass
        titre = dict(zip(self.tab_pages, ("Principal", "Périphériques",
                                          "Modèles", "Micro-LLM", "Barge-in",
                                          "Agentic", "Journal"))).get(courant,
                                                                      courant)
        champs = []
        for ident, (onglet, lire) in CHAMPS_INTERFACE.items():
            if onglet not in (courant, "*"):
                continue
            try:
                valeur = lire(self)
            except Exception:
                continue                    # widget pas encore construit
            champs.append(f"{ident}={valeur}")
        return (f"onglet={titre}"
                + (" | " + ", ".join(champs) if champs else ""))

    def _variables_interface(self) -> dict:
        """Ce que SEULE l'interface sait, sous forme brute pour la palette.

        Rien n'est formaté ici : les bornes et les catégories sont l'affaire
        de `micro_palette`. On se contente de dire l'état vrai.
        """
        agent, cfg = self.agent, self._cfg_vivante()
        bascules = self._etat_bascules()
        try:
            attente = agent.en_attente_de_jonction() if agent else 0
        except Exception:
            attente = 0
        texte, image = self._presse_disponible()
        return {
            "locuteur": getattr(agent, "_last_speaker", None) or "Inconnu",
            "locuteur_role": self._role_locuteur(),
            "workspace": getattr(cfg, "agent_workdir", "") or "",
            "cerveau": CERVEAU_PALETTE.get(self._brain(), "aucun"),
            "etat_autorisations": _resume_autorisations(bascules,
                                                        self._mode_capture()),
            "pieces_en_attente": attente,
            "config_confidentialite": _resume_confidentialite(cfg),
            "mode_hors_ligne": bool(getattr(cfg, "offline_models", False)),
            "ui_instantane": self._ui_instantane(),
            # Publié brut : la palette en déduit `presse_papier_type_present`
            # sans jamais ouvrir le presse-papier (§ A.3-1).
            "presse_a_texte": texte,
            "presse_a_image": image,
        }

    def _role_locuteur(self) -> str:
        """Droit de parole du dernier locuteur, dans le vocabulaire fermé."""
        agent, nom = self.agent, getattr(self.agent, "_last_speaker", None)
        if agent is None or not nom or not hasattr(agent, "role_of"):
            return "inconnu"
        try:
            return {agent.ROLE_FULL: "active", agent.ROLE_PARTIAL: "partielle",
                    agent.ROLE_IGNORED: "ignoree"}.get(agent.role_of(nom),
                                                       "inconnu")
        except Exception:
            return "inconnu"

    def _presse_disponible(self):
        """(du texte ?, une image ?) — ce qui est RÉELLEMENT là, et permis.

        Deux conditions, et il faut les deux. Ce qui n'est pas dans le
        presse-papier ne peut pas être joint ; ce que l'utilisateur a interdit
        de lire ne doit pas non plus être annoncé — sinon le micro-LLM
        proposerait de joindre ce qu'il ne pourra jamais obtenir, et
        l'utilisateur entendrait parler d'un contenu qu'il croyait couvert.
        """
        agent = self.agent
        presse = getattr(agent, "presse", None)
        if presse is None or not hasattr(presse, "types_presents"):
            return False, False
        try:
            presents = presse.types_presents()
        except Exception:
            return False, False
        bascules = self._etat_bascules()
        return (("texte" in presents) and bool(bascules.get("presse")),
                ("image" in presents) and bool(bascules.get("presse_img")))

    def _contexte_micro(self, evenement: str, brut: dict = None,
                        processus: bool = False):
        """(valeurs, manquantes) — le micro-contexte fermé de cet événement.

        L'interface fournit le cadre, l'appelant fournit ce qui vient de se
        passer. Les manquantes ne sont pas rendues vides : elles remontent,
        parce qu'un prompt amputé en silence ressemble à un succès (§ E.1).
        """
        source = self._variables_interface()
        source.update(brut or {})
        valeurs, manquantes = mpal.remplir(evenement, source,
                                           processus=processus)
        if manquantes:
            logging.getLogger("gui").debug(
                "micro-contexte « %s » : %s non publiée(s)",
                evenement, ", ".join(manquantes))
        return valeurs, manquantes

    # -------------------------------------------------------------- styles --
    def _build_styles(self):
        s = ttk.Style()
        s.theme_use("clam")
        emoji = ("Segoe UI Emoji", 9)      # police qui rend les pictogrammes
        s.configure(".", background=BG, foreground=FG, fieldbackground=BG_ALT)

        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background=BG_ALT, foreground=FG_DIM,
                    padding=(10, 5), font=emoji)
        s.map("TNotebook.Tab", background=[("selected", "#33343c")],
              foreground=[("selected", FG)])

        s.configure("TCheckbutton", background=BG, foreground=FG,
                    indicatorcolor=BG_ALT)
        s.map("TCheckbutton", background=[("active", BG)],
              indicatorcolor=[("selected", ACCENT), ("pressed", ACCENT)])
        s.configure("TRadiobutton", background=BG, foreground=FG,
                    indicatorcolor=BG_ALT)
        s.map("TRadiobutton", background=[("active", BG)],
              indicatorcolor=[("selected", ACCENT), ("pressed", ACCENT)])

        # Listes déroulantes : le champ ET la sélection doivent rester lisibles
        # (par défaut ttk garde un fond clair avec notre texte clair).
        s.configure("TCombobox", fieldbackground=BG_ALT, background=BG_ALT,
                    foreground=FG, arrowcolor=FG, selectbackground=BG_ALT,
                    selectforeground=FG, bordercolor="#3a3b44", lightcolor=BG_ALT,
                    darkcolor=BG_ALT)
        s.map("TCombobox",
              fieldbackground=[("readonly", BG_ALT), ("disabled", BG)],
              foreground=[("readonly", FG), ("disabled", FG_DIM)],
              selectbackground=[("readonly", BG_ALT), ("focus", BG_ALT)],
              selectforeground=[("readonly", FG), ("focus", FG)],
              arrowcolor=[("disabled", FG_DIM)])
        # …et le menu déroulant lui-même (une Listbox Tk classique).
        self.root.option_add("*TCombobox*Listbox.background", BG_ALT)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.font", emoji)

        s.configure("Treeview", background=BG_ALT, fieldbackground=BG_ALT,
                    foreground=FG, borderwidth=0, font=emoji)
        s.configure("Treeview.Heading", background="#33343c", foreground=FG,
                    relief="flat")
        s.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", "#ffffff")])
        s.map("Treeview.Heading", background=[("active", "#3d3e48")])

        s.configure("TButton", font=emoji)
        s.configure("Start.TButton", font=("Segoe UI Emoji", 10, "bold"),
                    padding=(14, 6))
        s.configure("TScrollbar", background=BG_ALT, troughcolor=BG,
                    bordercolor=BG, arrowcolor=FG_DIM)
        s.map("TScrollbar", background=[("active", "#3d3e48")])
        s.configure("TEntry", fieldbackground=BG_ALT, foreground=FG,
                    insertcolor=FG)

    def _label(self, parent, text, **grid):
        tk.Label(parent, text=text, bg=BG, fg=FG_DIM).grid(**grid, sticky="w")

    # ---------------------------------------------------------- barre état --
    def _build_statusbar(self):
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(side="bottom", fill="x", padx=10, pady=(2, 8))
        self.status_icon = tk.Label(bar, text="⚫", bg=BG, fg=FG,
                                    font=("Segoe UI Emoji", 18))
        self.status_icon.pack(side="left", padx=(2, 6))
        self.status_lbl = tk.Label(bar, text="", bg=BG, fg=FG, font=("Segoe UI", 10))
        self.status_lbl.pack(side="left")
        self.expert_var = tk.BooleanVar(value=self.cfg0.expert_mode)
        self.expert_btn = ttk.Checkbutton(bar, text="⚙", width=3,
                                          variable=self.expert_var,
                                          command=self._apply_expert_mode)
        self.expert_btn.pack(side="left", padx=(10, 0))
        Tooltip(self.expert_btn, "Réglages avancés : affiche l'onglet Barge-in,\n"
                                 "le choix du modèle Whisper, les seuils de\n"
                                 "diarisation et le moniteur d'activité.")
        # (packés de droite à gauche) — chacun s'active selon l'état courant.
        self.btns = {}
        for key, text, cmd, tip, opts in [
            ("start", "▶ Démarrer", self._start,
             "Lance la session — puis ⏹ Arrêter pour la fermer\n"
             "proprement et retoucher les réglages  —  F5",
             {"style": "Start.TButton"}),
            ("mic", "🎙️", self._toggle_mute,
             "Micro : coupe / rétablit à la source  —  Ctrl+Espace", {"width": 3}),
            ("presse", "📋", self._toggle_presse,
             "Presse-papier — LECTURE : autorise ou non l'agent à voir ce\n"
             "que tu copies. Coupé, rien n'est lu  —  Ctrl+Maj+V", {"width": 3}),
            ("joindre", "📥", self._forcer_jonction,
             "Joindre MAINTENANT le presse-papier (texte ou image) à ta\n"
             "prochaine demande, sans passer par le micro-LLM.\n"
             "Clic droit : oublier ce qui est en attente  —  Ctrl+Maj+J",
             {"width": 3}),
            ("capturer", "📸", self._forcer_capture,
             "Capturer l'écran MAINTENANT et le joindre à ta prochaine\n"
             "demande, selon le mode et le filtre en vigueur  —  Ctrl+Maj+S",
             {"width": 3}),
            ("presse_img", "🖼", self._toggle_presse_image,
             "Presse-papier — IMAGES : autorise ou non l'agent à voir les\n"
             "images que tu copies (captures incluses)  —  Ctrl+Maj+I",
             {"width": 3}),
            ("presse_w", "✍", self._toggle_presse_ecriture,
             "Presse-papier — ÉCRITURE : autorise ou non l'agent à y\n"
             "déposer une commande ou un extrait  —  Ctrl+Maj+C", {"width": 3}),
            ("ecran", "🖥", self._toggle_ecran,
             "Écran : autorise ou non l'agent à en prendre une capture\n"
             "quand tu le lui demandes à l'oral  —  Ctrl+Maj+E", {"width": 3}),
            ("stop", "⏹", self._force_stop,
             "Couper : abandonne le tour en cours (génération, outils,\n"
             "sous-agents) et envoie la file  —  Ctrl+Entrée", {"width": 3}),
            ("skip", "⏭", self._skip_speech,
             "Skip : passe la fin de la réponse comme si tu l'avais\n"
             "écoutée — le tour continue normalement  —  Échap", {"width": 3}),
            ("queue", "🗑 0", self._clear_queue,
             "File d'attente : messages dits pendant que l'agent\n"
             "travaillait. Ce bouton les EFFACE (ils partent seuls sinon).",
             {"width": 5}),
            ("reco", "🔁", self._reconnect,
             "Reconnecte Claude sans perdre la session\n"
             "(forfait épuisé, bascule vers l'API…)", {"width": 3}),
            ("tray", "▾", self._masquer,
             "Réduire dans la zone de notification : la fenêtre quitte la\n"
             "barre des tâches, la session continue. L'icône en bas à droite\n"
             "la rouvre, et son menu garde les commandes  —  Ctrl+Maj+M",
             {"width": 3}),
        ]:
            b = ttk.Button(bar, text=text, command=cmd, **opts)
            b.pack(side="right", padx=(0, 4) if key != "start" else 0)
            Tooltip(b, tip)
            self.btns[key] = b
        # Alias historiques (utilisés ailleurs dans le code).
        self.start_btn, self.mic_btn = self.btns["start"], self.btns["mic"]
        self.stop_btn, self.skip_btn = self.btns["stop"], self.btns["skip"]
        self.queue_btn, self.reco_btn = self.btns["queue"], self.btns["reco"]

    # -------------------------------------------------------------- onglets --
    def _build_tabs(self):
        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 2))
        self.tabs, self.tab_pages = {}, {}
        # (clé, titre, défilant) — les onglets denses défilent pour rester
        # utilisables dans une petite fenêtre.
        for key, title, scroll in [("main", "💬 Principal", False),
                                   ("dev", "🎧 Périphériques", False),
                                   ("models", "🧠 Modèles", True),
                                   ("micro", "🔧 Micro-LLM", True),
                                   ("barge", "✋ Barge-in", True),
                                   ("agentic", "🤖 Agentic", True),
                                   ("log", "📜 Journal", False)]:
            if scroll:
                page = ScrollFrame(self.nb)
                self.tabs[key] = page.inner
            else:
                page = tk.Frame(self.nb, bg=BG)
                self.tabs[key] = page
            self.tab_pages[key] = page
            self.nb.add(page, text=title)
        self._build_tab_main()
        self._build_tab_devices()
        self._build_tab_models()
        self._build_tab_micro()
        self._build_tab_bargein()
        self._build_tab_agentic()
        self._build_tab_log()

    # --- 💬 Principal ---
    def _build_tab_main(self):
        t = self.tabs["main"]
        self.prompt_frame = tk.Frame(t, bg=BG)
        self.prompt_frame.pack(side="bottom", fill="x", pady=4)
        attach = ttk.Button(self.prompt_frame, text="📎", width=3,
                            command=self._attach_file)
        attach.pack(side="left", padx=(4, 4))
        Tooltip(attach, "Joindre un fichier (ou glisse-le sur la conversation)")
        self.prompt = tk.Entry(self.prompt_frame, bg=BG_ALT, fg=FG,
                               insertbackground=FG, relief="flat",
                               font=("Segoe UI", 10))
        self.prompt.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        self.prompt.bind("<Return>", lambda _e: self._send_prompt())
        self.prompt.bind("<Up>", lambda _e: self._history(-1))
        self.prompt.bind("<Down>", lambda _e: self._history(+1))
        ttk.Button(self.prompt_frame, text="Envoyer",
                   command=self._send_prompt).pack(side="right", padx=(0, 4))

        # Bande d'AUTORISATION (non modale) : s'insère au-dessus du prompt.
        self.perm_frame = tk.Frame(t, bg="#3b2f18", highlightthickness=1,
                                   highlightbackground=ORANGE)
        self.perm_label = tk.Label(self.perm_frame, text="", bg="#3b2f18", fg=FG,
                                   justify="left", anchor="w", wraplength=600,
                                   font=("Segoe UI", 9))
        self.perm_label.pack(fill="x", padx=10, pady=(7, 3))
        pb = tk.Frame(self.perm_frame, bg="#3b2f18")
        pb.pack(fill="x", padx=10, pady=(0, 7))
        ttk.Button(pb, text="✔ Autoriser  (Ctrl+Y)",
                   command=lambda: self._resolve_perm(True)).pack(side="left")
        ttk.Button(pb, text="✖ Refuser  (Ctrl+N)",
                   command=lambda: self._resolve_perm(False)).pack(side="left", padx=6)
        self.perm_always_btn = ttk.Button(
            pb, text="Toujours autoriser cet outil",
            command=lambda: self._resolve_perm(True, always=True))
        self.perm_always_btn.pack(side="left")
        Tooltip(self.perm_always_btn,
                "Pour CETTE session seulement — remis à zéro au prochain démarrage")

        self.chat = scrolledtext.ScrolledText(
            t, wrap="word", state="disabled", bg=BG_ALT, fg=FG,
            insertbackground=FG, relief="flat", font=("Segoe UI", 10),
            padx=12, pady=8)
        self.chat.pack(fill="both", expand=True, padx=4, pady=(4, 0))
        self.chat.tag_configure("user", foreground=ACCENT, spacing1=8,
                                font=("Segoe UI", 10, "bold"),
                                lmargin1=6, lmargin2=6)
        self.chat.tag_configure("assistant", foreground=FG, spacing1=4,
                                lmargin1=18, lmargin2=18)
        self.chat.tag_configure("system", foreground=FG_DIM, spacing1=4,
                                font=("Segoe UI", 9, "italic"), lmargin1=6)
        if DND_FILES is not None:       # glisser-déposer un fichier sur le chat
            self.chat.drop_target_register(DND_FILES)
            self.chat.dnd_bind("<<Drop>>", self._on_drop)

    # --- 🎧 Périphériques ---
    def _build_tab_devices(self):
        f = tk.Frame(self.tabs["dev"], bg=BG)
        f.pack(anchor="nw", padx=14, pady=14)
        try:
            ins, outs = _audio_devices()
        except Exception:
            ins, outs = [(None, "(défaut système)")], [(None, "(défaut système)")]
        self._in_devices, self._out_devices = ins, outs

        def dev_index(devs, wanted):
            return next((k for k, (i, _l) in enumerate(devs) if i == wanted), 0)

        self._label(f, "🎙️ Micro (entrée)", row=0, column=0)
        self.in_box = ttk.Combobox(f, values=[l for _i, l in ins],
                                   state="readonly", width=52)
        self.in_box.current(dev_index(ins, self.cfg0.input_device))
        self.in_box.grid(row=1, column=0, pady=(0, 12), sticky="w")

        self._label(f, "🔊 Sortie (haut-parleurs / casque)", row=2, column=0)
        self.out_box = ttk.Combobox(f, values=[l for _i, l in outs],
                                    state="readonly", width=52)
        self.out_box.current(dev_index(outs, self.cfg0.output_device))
        self.out_box.grid(row=3, column=0, pady=(0, 12), sticky="w")

        self.headset_var = tk.BooleanVar(value=not self.cfg0.use_speaker_gate)
        ttk.Checkbutton(f, text="Casque : pas de filtrage écho (SpeakerGate coupé)",
                        variable=self.headset_var).grid(row=4, column=0, sticky="w")

        self.cues_var = tk.BooleanVar(value=self.cfg0.audio_cues)
        cb_cues = ttk.Checkbutton(
            f, text="🔔 Bips de transition (requête envoyée / réponse terminée)",
            variable=self.cues_var, command=self._apply_live)
        cb_cues.grid(row=5, column=0, sticky="w", pady=(0, 14))
        Tooltip(cb_cues, "Deux petits sons repères : montant quand ta demande\n"
                         "part, descendant quand l'agent a fini de parler.\n"
                         "Effet immédiat, sans redémarrer.")

        # --- Sensibilité : sous ce niveau, le son est ignoré ---
        self._label(f, "Sensibilité du micro — en dessous, le son est ignoré",
                    row=6, column=0)
        sens = tk.Frame(f, bg=BG)
        sens.grid(row=7, column=0, sticky="w")
        self.gate_var = tk.DoubleVar(value=self.cfg0.mic_gate_db)
        self.gate_scale = tk.Scale(
            sens, from_=-75, to=-25, resolution=1, orient="horizontal",
            variable=self.gate_var, length=300, bg=BG, fg=FG,
            troughcolor=BG_ALT, highlightthickness=0, bd=0,
            activebackground=ACCENT, showvalue=False,
            command=lambda _v: self._refresh_level())
        self.gate_scale.pack(side="left")
        self.gate_lbl = tk.Label(sens, text="", bg=BG, fg=FG, width=8,
                                 font=("Consolas", 9))
        self.gate_lbl.pack(side="left", padx=6)

        # Jauge de niveau : le repère montre le seuil, la barre le son capté.
        self.level_canvas = tk.Canvas(f, height=18, width=380, bg=BG_ALT,
                                      highlightthickness=0)
        self.level_canvas.grid(row=8, column=0, sticky="w", pady=(6, 2))
        tk.Label(f, text="Parle : la barre doit dépasser le repère. Monte le "
                         "seuil si du bruit de fond passe.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic")
                 ).grid(row=9, column=0, sticky="w")
        self._refresh_level()

    # --- 🧠 Modèles ---
    def _build_tab_models(self):
        f = tk.Frame(self.tabs["models"], bg=BG)
        f.pack(anchor="nw", padx=14, pady=14)

        # --- Choix du cerveau (sections affichées en conséquence) ---
        self._label(f, "Cerveau", row=0, column=0)
        self.brain_box = ttk.Combobox(f, values=[lbl for _k, lbl in BRAINS],
                                      state="readonly", width=46)
        keys = [k for k, _l in BRAINS]
        self.brain_box.current(keys.index(self.cfg0.llm_backend)
                               if self.cfg0.llm_backend in keys else 0)
        self.brain_box.grid(row=1, column=0, sticky="w")
        self.brain_box.bind("<<ComboboxSelected>>", lambda _e: self._apply_brain())
        self.brain_hint = tk.Label(f, text="", bg=BG, fg=FG_DIM, justify="left",
                                   font=("Segoe UI", 8, "italic"), wraplength=430)
        self.brain_hint.grid(row=2, column=0, sticky="w", pady=(2, 8))

        # --- Section CLAUDE ---
        self.claude_frame = cf = tk.Frame(f, bg=BG)
        cf.grid(row=3, column=0, sticky="w")
        tk.Label(cf, text="Connexion", bg=BG, fg=FG_DIM).pack(anchor="w")
        self.auth_var = tk.StringVar(value="api" if self.cfg0.api_key else "max")
        ttk.Radiobutton(cf, text="Forfait Max (claude login)", value="max",
                        variable=self.auth_var).pack(anchor="w")
        api_row = tk.Frame(cf, bg=BG)
        api_row.pack(anchor="w")
        ttk.Radiobutton(api_row, text="API (clé sk-ant-…) :", value="api",
                        variable=self.auth_var).pack(side="left")
        self.api_entry = tk.Entry(api_row, bg=BG_ALT, fg=FG, insertbackground=FG,
                                  relief="flat", width=30, show="•")
        self.api_entry.insert(0, self.cfg0.api_key or "")
        self.api_entry.pack(side="left", padx=6)
        tk.Label(cf, text="Modèle", bg=BG, fg=FG_DIM).pack(anchor="w", pady=(8, 0))
        mrow = tk.Frame(cf, bg=BG)
        mrow.pack(anchor="w")
        self.model_box = ttk.Combobox(mrow, values=[m for m, _ in va.CLAUDE_MODELS],
                                      state="readonly", width=32)
        self.model_box.pack(side="left")
        self._select_model(self.cfg0.claude_model)
        b_refresh = ttk.Button(mrow, text="⟳", width=3,
                               command=self._refresh_models)
        b_refresh.pack(side="left", padx=4)
        Tooltip(b_refresh, "Demander la liste des modèles à Anthropic.\n"
                           "Nécessite une clé API — en forfait Max, aucun\n"
                           "jeton n'est disponible : la table intégrée sert.")

        # --- Section GGUF EMBARQUÉ (cerveau vocal « llamacpp ») ---
        self.local_frame = lf = tk.Frame(f, bg=BG)
        lf.grid(row=4, column=0, sticky="w")
        tk.Label(lf, text="Modèle GGUF (fichier ou dossier)", bg=BG,
                 fg=FG_DIM).pack(anchor="w")
        grow = tk.Frame(lf, bg=BG)
        grow.pack(anchor="w")
        self.gguf_entry = tk.Entry(grow, bg=BG_ALT, fg=FG, insertbackground=FG,
                                   relief="flat", width=44)
        self.gguf_entry.insert(0, self.cfg0.llm_model_path)
        self.gguf_entry.pack(side="left")
        ttk.Button(grow, text="…", width=3,
                   command=self._pick_gguf).pack(side="left", padx=4)

        # --- Section SERVEUR OpenAI (cerveau vocal « openai ») ---
        self.openai_frame = of = tk.Frame(f, bg=BG)
        of.grid(row=5, column=0, sticky="w")
        tk.Label(of, text="URL du serveur (llama-server, Ollama, LM Studio…)",
                 bg=BG, fg=FG_DIM).pack(anchor="w")
        self.localapi_entry = tk.Entry(of, bg=BG_ALT, fg=FG, insertbackground=FG,
                                       relief="flat", width=44)
        self.localapi_entry.insert(0, self.cfg0.llm_api_base or "")
        self.localapi_entry.pack(anchor="w")
        mrow2 = tk.Frame(of, bg=BG)
        mrow2.pack(anchor="w", pady=(4, 0))
        tk.Label(mrow2, text="Modèle :", bg=BG, fg=FG_DIM).pack(side="left")
        self.apimodel_entry = tk.Entry(mrow2, bg=BG_ALT, fg=FG,
                                       insertbackground=FG, relief="flat", width=20)
        self.apimodel_entry.insert(0, self.cfg0.llm_api_model or "local")
        self.apimodel_entry.pack(side="left", padx=6)
        tk.Label(of, text="« /v1 » est ajouté au besoin. Isole le modèle dans "
                          "son processus et permet --cpu-moe.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic"),
                 wraplength=430, justify="left").pack(anchor="w")

        # --- MICRO-LLM : la liste, puis qui fait quoi ---
        tk.Frame(f, bg=FG_DIM, height=1).grid(row=6, column=0, sticky="ew",
                                              pady=(12, 8))
        self.helper_frame = hf = tk.Frame(f, bg=BG)
        hf.grid(row=7, column=0, rowspan=3, sticky="w")
        self._build_micro_modeles(hf)

        # --- STT (toujours utile : c'est le cœur de la transcription) ---
        tk.Frame(f, bg=FG_DIM, height=1).grid(row=10, column=0, sticky="ew",
                                              pady=(12, 8))
        self.stt_lbl = tk.Label(f, text="STT — modèle Whisper (local ou "
                                        "téléchargé au 1er usage)",
                                bg=BG, fg=FG_DIM)
        self.stt_lbl.grid(row=11, column=0, sticky="w")
        choices = _whisper_choices()
        self.stt_box = ttk.Combobox(f, values=choices, width=52)
        self.stt_box.set(self.cfg0.whisper_path
                         if self.cfg0.whisper_path in choices or
                         Path(self.cfg0.whisper_path).exists()
                         else choices[0])
        self.stt_box.grid(row=12, column=0, sticky="w", pady=(0, 10))

        # --- Section TTS (inutile sans cerveau : rien à prononcer) ---
        self.tts_frame = tf = tk.Frame(f, bg=BG)
        tf.grid(row=13, column=0, sticky="w")
        tk.Label(tf, text="TTS — moteur", bg=BG, fg=FG_DIM).pack(anchor="w")
        self.tts_box = ttk.Combobox(tf, values=["kokoro", "piper", "xtts"],
                                    state="readonly", width=14)
        self.tts_box.set(self.cfg0.tts_engine)
        self.tts_box.pack(anchor="w", pady=(0, 6))
        self.tts_box.bind("<<ComboboxSelected>>", lambda _e: self._refresh_voices())
        tk.Label(tf, text="Voix Kokoro (✓ = déjà téléchargée)", bg=BG,
                 fg=FG_DIM).pack(anchor="w")
        cached = va.kokoro_cached_voices()
        self._voice_names = sorted(va.KOKORO_VOICES, key=lambda v: (v not in cached, v))
        self.voice_box = ttk.Combobox(
            tf, values=[f"{v} ✓" if v in cached else v for v in self._voice_names],
            state="readonly", width=22)
        self.voice_box.current(
            self._voice_names.index(self.cfg0.kokoro_voice)
            if self.cfg0.kokoro_voice in self._voice_names else 0)
        self.voice_box.pack(anchor="w", pady=(0, 6))
        self.piper_lbl = tk.Label(tf, text="Voix Piper (.onnx)", bg=BG, fg=FG_DIM)
        self.piper_lbl.pack(anchor="w")
        self.piper_entry = tk.Entry(tf, bg=BG_ALT, fg=FG, insertbackground=FG,
                                    relief="flat", width=52)
        self.piper_entry.insert(0, self.cfg0.piper_voice)
        self.piper_entry.pack(anchor="w")

        tk.Frame(f, bg=FG_DIM, height=1).grid(row=14, column=0, sticky="ew",
                                              pady=10)
        self.offline_var = tk.BooleanVar(value=self.cfg0.offline_models)
        cb = ttk.Checkbutton(f, text="🔒 Modèles hors ligne (aucune requête "
                                     "Hugging Face)", variable=self.offline_var)
        cb.grid(row=15, column=0, sticky="w")
        Tooltip(cb, "Les modèles doivent déjà être téléchargés dans models/.\n"
                    "La télémétrie (statistiques d'usage) est de toute façon\n"
                    "TOUJOURS coupée, mode hors ligne ou non.")
        self.privacy_lbl = tk.Label(f, text="", bg=BG, fg=FG_DIM, justify="left",
                                    font=("Segoe UI", 8, "italic"), wraplength=430)
        self.privacy_lbl.grid(row=16, column=0, sticky="w", pady=(4, 0))
        self._refresh_voices()
        self._apply_brain()

    # --- 🔧 Micro-LLM ---
    def _build_tab_micro(self):
        """Éditeur du descripteur de comportement du micro-LLM.

        Cocher une fonction écrit une règle ENTIÈREMENT explicite dans le
        descripteur : tous les champs valorisés, prompt réduit au placeholder
        pertinent. L'utilisateur lit exactement ce qui va tourner, et peut
        l'amender — le JSON n'est pas une boîte noire générée dans son dos.
        """
        f = tk.Frame(self.tabs["micro"], bg=BG)
        f.pack(anchor="nw", fill="x", padx=14, pady=12)

        # Descripteur en mémoire : le fichier n'est écrit qu'à l'enregistrement.
        self.micro_desc = mllm.charger(self.cfg0.micro_llm_path)
        self.micro_regles = {r["id"]: r for r in self.micro_desc.get("regles", [])}

        tk.Label(f, text="Le micro-LLM n'émet que des appels de fonction. Une "
                         "règle peut exactement ce que ses outils permettent.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic"),
                 wraplength=520, justify="left").pack(anchor="w", pady=(0, 8))

        # --- Les fonctions : une case = une règle explicite ---
        self._label_pack(f, "Quand le micro-LLM intervient")
        self.micro_vars: dict = {}
        for cle, modele in mllm.MODELES.items():
            ligne = tk.Frame(f, bg=BG)
            ligne.pack(anchor="w", fill="x", pady=1)
            var = tk.BooleanVar(value=cle in self.micro_regles
                                and self.micro_regles[cle].get("actif", False))
            self.micro_vars[cle] = var
            cb = ttk.Checkbutton(ligne, text=modele["titre"], variable=var,
                                 command=lambda c=cle: self._micro_bascule(c))
            cb.pack(side="left")
            evt = mllm.EVENEMENTS[modele["evenement"]]
            Tooltip(cb, f"{modele['aide']}\n\nDéclencheur : {evt['libelle']}\n"
                        f"Moment : {modele['moment']}")
            ttk.Button(ligne, text="✎", width=3,
                       command=lambda c=cle: self._micro_editer(c)
                       ).pack(side="right", padx=2)

        # --- Le catalogue d'outils ---
        tk.Frame(f, bg=FG_DIM, height=1).pack(fill="x", pady=(12, 8))
        self._label_pack(f, "Ce que le micro-LLM peut appeler")
        tk.Label(f, text="« Confirmer » demande la permission AVANT ; "
                         "« Dire » annonce l'action PENDANT.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic"),
                 wraplength=520, justify="left").pack(anchor="w", pady=(0, 4))
        entete = tk.Frame(f, bg=BG)
        entete.pack(anchor="w", fill="x")
        tk.Label(entete, text="Outil", bg=BG, fg=FG_DIM, width=30,
                 anchor="w").pack(side="left")
        tk.Label(entete, text="Confirmer", bg=BG, fg=FG_DIM, width=13,
                 anchor="w").pack(side="left")
        tk.Label(entete, text="Dire", bg=BG, fg=FG_DIM).pack(side="left")

        self.micro_outils: dict = {}
        cat = self.micro_desc.setdefault("outils", {})
        for nom, spec in mllm.OUTILS.items():
            # Les outils « flux.* » ne sont pas des capacités mais l'effet de la
            # règle sur la conversation : ils suivent la règle, pas un réglage.
            if nom.startswith("flux."):
                continue
            etat = cat.setdefault(nom, dict(spec["defauts"], actif=True))
            ligne = tk.Frame(f, bg=BG)
            ligne.pack(anchor="w", fill="x", pady=1)
            v_actif = tk.BooleanVar(value=etat.get("actif", True))
            cb = ttk.Checkbutton(ligne, text=spec["libelle"], variable=v_actif,
                                 width=28)
            cb.pack(side="left")
            Tooltip(cb, spec["description"] +
                    (f"\nRacine : {etat['racine']}" if "racine" in etat else ""))
            v_conf = ttk.Combobox(ligne, values=list(mllm.CONFIRMATIONS),
                                  state="readonly", width=11)
            v_conf.set(etat.get("confirmation", "aucune"))
            v_conf.pack(side="left", padx=(2, 8))
            v_voc = tk.BooleanVar(value=etat.get("vocaliser", False))
            ttk.Checkbutton(ligne, variable=v_voc).pack(side="left")
            self.micro_outils[nom] = (v_actif, v_conf, v_voc)

        # --- Garde-fous et JSON ---
        tk.Frame(f, bg=FG_DIM, height=1).pack(fill="x", pady=(12, 8))
        garde = tk.Frame(f, bg=BG)
        garde.pack(anchor="w", fill="x")
        self.micro_garde: dict = {}
        for champ, libelle, largeur in (("tours_max", "Tours max", 5),
                                        ("timeout_s", "Timeout (s)", 5),
                                        ("appels_max_par_minute", "Appels/min", 5)):
            tk.Label(garde, text=libelle, bg=BG, fg=FG_DIM).pack(side="left")
            var = tk.StringVar(value=str(self.micro_desc["garde_fous"][champ]))
            tk.Spinbox(garde, textvariable=var, from_=1, to=999, width=largeur,
                       bg=BG_ALT, fg=FG, insertbackground=FG, relief="flat",
                       buttonbackground=BG_ALT).pack(side="left", padx=(4, 12))
            self.micro_garde[champ] = var
        Tooltip(garde, "Sorties garanties de la boucle : elles sont testées "
                       "AVANT chaque appel au modèle,\net ne dépendent donc "
                       "jamais du bon vouloir de celui-ci.")

        bas = tk.Frame(f, bg=BG)
        bas.pack(anchor="w", fill="x", pady=(10, 0))
        ttk.Button(bas, text="Voir le JSON",
                   command=self._micro_voir_json).pack(side="left")
        ttk.Button(bas, text="Vérifier",
                   command=self._micro_verifier).pack(side="left", padx=6)
        self.micro_etat = tk.Label(bas, text="", bg=BG, fg=FG_DIM,
                                   font=("Segoe UI", 8, "italic"))
        self.micro_etat.pack(side="left", padx=8)

        self._build_moniteur(f)

    # ------------------------------------------ le micro-LLM v2 : l'hôte --
    def _demarrer_pilote(self):
        """Charge le socle v2 et met le pilote en route (§ étages 0-6).

        Appelé au démarrage de la session : le pilote dépend du cerveau choisi
        (facteur 6 de la grammaire) et des micro-LLM affectés. Un socle absent
        ou invalide n'empêche pas la session de tourner — il la laisse
        simplement sans micro-LLM, et le journal dit pourquoi.
        """
        chemin = va.ROOT / "micro_v2.json"
        if not chemin.exists():
            logging.getLogger("gui").info(
                "🔧 %s absent : session sans micro-LLM v2", chemin.name)
            return
        try:
            brut = json.loads(chemin.read_text(encoding="utf-8"))
        except Exception as e:
            self._chat_append("système", f"🔧 {chemin.name} illisible : {e}",
                              "system")
            return
        socle = msoc.construire(brut)
        for anomalie in socle.anomalies:
            logging.getLogger("gui").warning("🔧 %s", anomalie)
        self.pilote = mpil.Pilote(socle, HoteGui(self), self._micro_modele())
        self._brancher_parole()
        inertes = [r.id for r in socle.regles if r.inerte] + \
                  [p.id for p in socle.processus.values() if p.inerte]
        self._chat_append(
            "système",
            f"🔧 Micro-LLM : {len(socle.actives())} règle(s), "
            f"{len(socle.processus_actifs())} processus"
            + (f" — {len(inertes)} inerte(s) : {', '.join(inertes)}"
               if inertes else ""), "system")

    def _brancher_parole(self):
        """Fait passer CHAQUE tour transcrit par la file amont.

        Le point d'accrochage est `_avant_prompt` du moteur : c'est le
        rendez-vous unique des deux voies d'injection, donc le seul endroit où
        se brancher sans en créer un second. On l'enveloppe depuis l'interface
        plutôt que de le modifier — le moteur reste ce qu'il est.
        """
        agent = self.agent
        if agent is None or getattr(agent, "_parole_branchee", False):
            return
        suite = agent._avant_prompt
        agent._avant_prompt = lambda t: self._router_parole(t, suite)
        # L'aval : la réponse du cerveau est un événement comme un autre, et
        # c'est lui qui porte la DESCENTE (§ C-2, redéposer un extrait).
        if hasattr(agent, "_apres_reponse"):
            apres = agent._apres_reponse
            agent._apres_reponse = lambda d, r: self._router_reponse(d, r, apres)
        agent._parole_branchee = True

    def _router_reponse(self, demande: str, reponse: str, suite):
        """La réponse du principal entre par la file amont, comme le reste.

        Nature « retour_principal » : elle passe avant les capteurs de fond
        mais après la parole de l'utilisateur (§ L.3). Le post-traitement du
        moteur suit dans tous les cas — le routage v2 s'ajoute, il ne remplace
        pas encore.
        """
        if self.pilote is not None:
            try:
                self.pilote.deposer("retour_principal", "reponse_llm",
                                    user_prompt=demande, reponse_llm=reponse)
                self.pilote.tourner(maxi=4)
            except Exception as e:
                logging.getLogger("gui").warning("routage de la réponse : %s", e)
        return suite(demande, reponse)

    def _router_parole(self, texte: str, suite):
        """Un tour transcrit → sortie détournée, routage, puis le cerveau.

        Trois issues, dans cet ordre : le mode global capte tout ; sinon le
        routage peut régler le tour localement (le cerveau n'est alors pas
        sollicité du tout) ; sinon la demande descend, éventuellement précédée
        de la note laissée par un processus qui vient de se clore.
        """
        texte = (texte or "").strip()
        if self._sortie_detournee(texte) == "":
            return None                      # capté par le mode global
        if self.pilote is None:
            return suite(texte)

        ok, motif = self.pilote.deposer("parole", "prompt_utilisateur",
                                        user_prompt=texte)
        if not ok:
            # Une parole refusée n'est JAMAIS perdue en silence (§ L.3).
            self._chat_append("système", f"⚠️ {motif} — ce tour part tel quel.",
                              "system")
            return suite(texte)
        self.pilote.tourner(maxi=8)
        travail = self.pilote.file_travaux.prendre()
        if travail is None:
            logging.getLogger("gui").info(
                "🔧 tour réglé localement : le cerveau n'est pas sollicité")
            return None
        return suite(travail.prompt)

    def _sortie_detournee(self, texte: str):
        """Mode global : tout ce qui est dit part au débouché, pas au cerveau.

        Rend None si le mode est « normale » — donc si le tour doit suivre son
        chemin habituel. Le lexique d'arrêt vaut aussi ici : on ne devrait pas
        avoir à rouvrir un menu pour arrêter de dicter.
        """
        if self.sortie_vocale == "normale":
            return None
        dictee = getattr(self.agent, "dictee", None)
        if dictee is None or not dictee.actif:
            return None
        if dictee.est_fin(texte):
            self._chat_append("système", "📝 " + dictee.desarmer(), "system")
            self.sortie_vocale = "normale"
            self._tray_rafraichir()
            return None
        ok, motif = dictee.ecrire(texte)
        if not ok:
            self._chat_append("système", f"⚠️ {motif}", "system")
            self.sortie_vocale = "normale"
            self._tray_rafraichir()
        return None if not ok else ""

    def _micro_modele(self):
        """Le micro-LLM affecté à l'arbitrage, ou None (tout transmettra)."""
        biblio = getattr(self.agent, "biblio", None)
        if biblio is None:
            return None
        try:
            return biblio.pour("reactif")
        except Exception as e:
            logging.getLogger("gui").warning("🔧 aucun micro-LLM réactif : %s", e)
            return None

    # ------------------------------------------- moniteur des processus --
    def _build_moniteur(self, parent):
        """Voir où en est le micro-LLM, et pouvoir couper (§ L.1).

        Un processus qui tourne sans se montrer est indiscernable d'un
        processus bloqué. Le moniteur dit lequel tourne, à quel état, à quel
        tour, et met un ⏹ en face — une sortie hors-bande, en pur code, qui
        force l'abandon au prochain point sûr.
        """
        tk.Frame(parent, bg=FG_DIM, height=1).pack(fill="x", pady=(14, 8))
        self._label_pack(parent, "Ce qui tourne")

        cadre = tk.Frame(parent, bg=BG)
        cadre.pack(anchor="w", fill="x")
        self.moniteur_tree = ttk.Treeview(
            cadre, columns=("etat", "tour", "action"), show="tree headings",
            height=3, selectmode="browse")
        self.moniteur_tree.heading("#0", text="Processus")
        self.moniteur_tree.heading("etat", text="État")
        self.moniteur_tree.heading("tour", text="Tour")
        self.moniteur_tree.heading("action", text="Dernière action")
        self.moniteur_tree.column("#0", width=170, stretch=False)
        self.moniteur_tree.column("etat", width=130, stretch=False)
        self.moniteur_tree.column("tour", width=52, anchor="center",
                                  stretch=False)
        self.moniteur_tree.column("action", width=190)
        self.moniteur_tree.pack(side="left", fill="x", expand=True)

        cotes = tk.Frame(cadre, bg=BG)
        cotes.pack(side="left", padx=(6, 0), anchor="n")
        self.moniteur_stop = ttk.Button(cotes, text="⏹", width=3,
                                        command=self._couper_processus,
                                        state="disabled")
        self.moniteur_stop.pack()
        Tooltip(self.moniteur_stop,
                "Abandonner le processus sélectionné. La coupure est prise au\n"
                "prochain point SÛR — jamais au milieu d'un pas : une écriture\n"
                "à moitié faite est pire qu'une écriture finie.")

        self.moniteur_files = tk.Label(
            parent, text="", bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic"))
        self.moniteur_files.pack(anchor="w", pady=(6, 0))
        self._moniteur_snapshot = None

    def _processus_en_cours(self) -> list:
        """[(id, état, tour, action, executeur)] — vide si rien ne tourne.

        On interroge le PILOTE, jamais un état recopié : un moniteur qui
        affiche sa propre idée de la situation finit par mentir.
        """
        registre = getattr(self.pilote, "processus_en_cours", None) \
            if self.pilote else None
        if not registre:
            return []
        lignes = []
        for ex in list(registre.values() if isinstance(registre, dict)
                       else registre):
            journal = getattr(ex, "journal", ())
            derniere = journal[-1] if journal else None
            lignes.append((
                getattr(getattr(ex, "p", None), "id", "?"),
                getattr(ex, "_etat_en_cours", "") or "—",
                derniere.tour if derniere else 0,
                (derniere.action or derniere.type) if derniere else "—",
                ex))
        return lignes

    def _refresh_moniteur(self):
        """Rafraîchit sur CHANGEMENT seulement — appelé douze fois par seconde."""
        lignes = self._processus_en_cours()
        amont = aval = 0
        if self.pilote is not None:
            try:
                etat = self.pilote.etat()
                amont, aval = etat["amont"], etat["aval"]
            except Exception:
                amont = aval = 0
        empreinte = ([(i, e, t, a) for i, e, t, a, _x in lignes], amont, aval)
        if empreinte == self._moniteur_snapshot:
            return
        self._moniteur_snapshot = empreinte

        self._moniteur_ex = {}
        self.moniteur_tree.delete(*self.moniteur_tree.get_children())
        for ident, etat, tour, action, ex in lignes:
            self._moniteur_ex[ident] = ex
            self.moniteur_tree.insert("", "end", iid=ident, text=ident,
                                      values=(etat, tour, action))
        self.moniteur_stop.configure(
            state="normal" if lignes else "disabled")
        if lignes:
            texte = f"{len(lignes)} processus en cours"
        else:
            texte = "aucun processus en cours"
        self.moniteur_files.configure(
            text=f"{texte} · file d'événements : {amont} · "
                 f"file du principal : {aval}")

    def _couper_processus(self):
        """⏹ par processus — sortie hors-bande, en pur code (§ L.1)."""
        sel = self.moniteur_tree.selection()
        ident = sel[0] if sel else next(iter(getattr(self, "_moniteur_ex", {})),
                                        None)
        if self.pilote is None or not self.pilote.couper(ident):
            self._chat_append("système", "Aucun processus à couper.", "system")
            return
        self._chat_append(
            "système",
            f"⏹ « {ident} » : abandon demandé, il sera pris au prochain point "
            f"sûr (jamais au milieu d'un pas).", "system")

    # ------------------------------------------------ micro-LLM : la liste --
    def _build_micro_modeles(self, parent):
        """La LISTE des micro-LLM, puis l'affectation de chacun à une tâche.

        Deux blocs distincts, parce que ce sont deux décisions distinctes :
        « de quels petits modèles je dispose » et « lequel s'occupe de quoi ».
        Un même modèle affecté à deux tâches n'est chargé qu'une fois — et ça
        se lit ici, sans avoir à comparer des chemins.
        """
        import local_llm
        self._biblio_mod = {i: dict(d) for i, d in
                            (self.cfg0.micro_modeles or {}).items()}
        self._biblio_aff = dict(self.cfg0.micro_affectations or {})

        self._label_pack(parent, "Micro-LLM disponibles")
        self.mod_tree = ttk.Treeview(
            parent, columns=("transport", "quoi"), show="tree headings",
            height=4, selectmode="browse")
        self.mod_tree.heading("#0", text="Identifiant")
        self.mod_tree.heading("transport", text="Mode")
        self.mod_tree.heading("quoi", text="Modèle / serveur")
        self.mod_tree.column("#0", width=110, stretch=False)
        self.mod_tree.column("transport", width=70, stretch=False)
        self.mod_tree.column("quoi", width=270)
        self.mod_tree.pack(anchor="w", fill="x")
        self.mod_tree.bind("<Double-1>", lambda _e: self._modele_editer())

        barre = tk.Frame(parent, bg=BG)
        barre.pack(anchor="w", pady=(4, 2))
        for texte, cmd, tip in (
                ("＋", self._modele_ajouter, "Déclarer un micro-LLM"),
                ("✎", self._modele_editer, "Modifier celui qui est sélectionné"),
                ("🗑", self._modele_retirer,
                 "Retirer. Les tâches qui l'utilisaient sont libérées\n"
                 "et te sont annoncées — jamais laissées à pointer le vide.")):
            b = ttk.Button(barre, text=texte, width=3, command=cmd)
            b.pack(side="left", padx=(0, 4))
            Tooltip(b, tip)

        # --- Affectations : une tâche, un modèle ---
        tk.Label(parent, text="Qui fait quoi", bg=BG, fg=FG,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(8, 2))
        self.aff_box = {}
        for tache in local_llm.Bibliotheque.TACHES:
            ligne = tk.Frame(parent, bg=BG)
            ligne.pack(anchor="w", fill="x", pady=1)
            lbl = tk.Label(ligne, text=tache, bg=BG, fg=FG_DIM, width=13,
                           anchor="w")
            lbl.pack(side="left")
            Tooltip(lbl, local_llm.Bibliotheque.LIBELLES.get(tache, ""))
            box = ttk.Combobox(ligne, state="readonly", width=34)
            box.pack(side="left")
            box.bind("<<ComboboxSelected>>",
                     lambda _e, t=tache: self._affectation_changee(t))
            self.aff_box[tache] = box

        self.micro_mod_etat = tk.Label(parent, text="", bg=BG, fg=FG_DIM,
                                       font=("Segoe UI", 8, "italic"),
                                       wraplength=430, justify="left")
        self.micro_mod_etat.pack(anchor="w", pady=(4, 0))
        self._rafraichir_modeles()

    AUCUN = "(aucun)"

    def _rafraichir_modeles(self):
        """Remet la liste, les listes déroulantes et le diagnostic d'accord."""
        import local_llm
        self.mod_tree.delete(*self.mod_tree.get_children())
        for ident, d in self._biblio_mod.items():
            if d.get("transport") == "api":
                quoi = f"{d.get('api_base', '')} ({d.get('api_model') or '—'})"
                mode = "API"
            else:
                quoi = Path(d.get("model") or "").name or "—"
                if d.get("mmproj"):
                    quoi += "  + vision"
                mode = "GGUF"
            self.mod_tree.insert("", "end", iid=ident, text=ident,
                                 values=(mode, quoi))
        choix = [self.AUCUN] + list(self._biblio_mod)
        for tache, box in self.aff_box.items():
            box.configure(values=choix)
            actuel = self._biblio_aff.get(tache)
            box.set(actuel if actuel in self._biblio_mod else self.AUCUN)
        biblio = local_llm.Bibliotheque(self._biblio_mod, self._biblio_aff)
        pbs = biblio.anomalies()
        if pbs:
            self.micro_mod_etat.configure(text="⚠️ " + pbs[0], fg="#e06c75")
        elif not self._biblio_mod:
            self.micro_mod_etat.configure(
                text="Aucun micro-LLM : le cerveau vocal travaillera seul.",
                fg=FG_DIM)
        else:
            actives = sum(1 for t in self.aff_box
                          if self._biblio_aff.get(t) in self._biblio_mod)
            uniques = len({self._biblio_aff.get(t) for t in self.aff_box
                           if self._biblio_aff.get(t) in self._biblio_mod})
            self.micro_mod_etat.configure(
                text=f"✓ {actives} tâche(s) affectée(s), {uniques} modèle(s) "
                     f"réellement chargé(s).", fg=FG_DIM)

    def _affectation_changee(self, tache: str):
        valeur = self.aff_box[tache].get()
        self._biblio_aff[tache] = None if valeur == self.AUCUN else valeur
        self._rafraichir_modeles()

    def _modele_ajouter(self):
        self._modele_dialogue(None)

    def _modele_editer(self):
        sel = self.mod_tree.selection()
        if sel:
            self._modele_dialogue(sel[0])

    def _modele_retirer(self):
        """Retire un micro-LLM — et DIT quelles tâches s'en trouvent orphelines.

        Supprimer sans le signaler laisserait des tâches qui semblent réglées
        alors qu'elles ne tourneraient plus.
        """
        import local_llm
        sel = self.mod_tree.selection()
        if not sel:
            return
        ident = sel[0]
        concernees = [t for t, i in self._biblio_aff.items() if i == ident]
        question = f"Retirer « {ident} » ?"
        if concernees:
            question += ("\n\nCes tâches l'utilisent et resteront SANS modèle :\n"
                         + "\n".join(f"  • {t}" for t in concernees))
        if not messagebox.askyesno("Retirer un micro-LLM", question,
                                   parent=self.root):
            return
        liberees = local_llm.Bibliotheque.retirer_modele(
            self._biblio_mod, self._biblio_aff, ident)
        self._rafraichir_modeles()
        if liberees:
            self._chat_append("système", f"« {ident} » retiré — à réaffecter : "
                                         f"{', '.join(sorted(liberees))}.",
                              "system")

    def _modele_dialogue(self, ident):
        """Fiche d'un micro-LLM : embarqué (GGUF) ou serveur compatible OpenAI."""
        d = dict(self._biblio_mod.get(ident) or {"transport": "python"})
        w = tk.Toplevel(self.root)
        w.title("Micro-LLM" + (f" — {ident}" if ident else " — nouveau"))
        w.configure(bg=BG)
        w.transient(self.root)
        w.geometry("560x330")

        tk.Label(w, text="Identifiant (c'est lui qu'on affecte aux tâches)",
                 bg=BG, fg=FG_DIM).pack(anchor="w", padx=10, pady=(10, 0))
        e_id = tk.Entry(w, bg=BG_ALT, fg=FG, insertbackground=FG, relief="flat",
                        width=28)
        e_id.insert(0, ident or "")
        e_id.pack(anchor="w", padx=10)

        v_tr = tk.StringVar(value=d.get("transport", "python"))
        rang = tk.Frame(w, bg=BG)
        rang.pack(anchor="w", padx=10, pady=(8, 4))
        for val, lbl in (("python", "GGUF embarqué (llama.cpp)"),
                         ("api", "Serveur compatible OpenAI")):
            ttk.Radiobutton(rang, text=lbl, value=val, variable=v_tr,
                            command=lambda: bascule()).pack(side="left", padx=(0, 12))

        cadre_py = tk.Frame(w, bg=BG)
        cadre_api = tk.Frame(w, bg=BG)

        def champ(parent, libelle, valeur, largeur=46, secret=False):
            tk.Label(parent, text=libelle, bg=BG, fg=FG_DIM).pack(anchor="w")
            e = tk.Entry(parent, bg=BG_ALT, fg=FG, insertbackground=FG,
                         relief="flat", width=largeur,
                         show="•" if secret else "")
            e.insert(0, valeur or "")
            e.pack(anchor="w")
            return e

        lg = tk.Frame(cadre_py, bg=BG)
        lg.pack(anchor="w", fill="x")
        e_model = champ(lg, "Fichier GGUF", d.get("model"))
        ttk.Button(lg, text="…", width=3,
                   command=lambda: self._parcourir(e_model)).pack(anchor="w")
        lm = tk.Frame(cadre_py, bg=BG)
        lm.pack(anchor="w", fill="x", pady=(6, 0))
        e_mmproj = champ(lm, "Projecteur vision (mmproj) — requis pour VOIR",
                         d.get("mmproj"))
        ttk.Button(lm, text="…", width=3,
                   command=lambda: self._parcourir(e_mmproj)).pack(anchor="w")

        e_base = champ(cadre_api, "URL du serveur (…/v1 facultatif)",
                       d.get("api_base") or "http://127.0.0.1:8080")
        e_amod = champ(cadre_api, "Nom du modèle", d.get("api_model") or "local",
                       largeur=26)
        e_key = champ(cadre_api, "Clé (souvent inutile en local)",
                      d.get("api_key"), largeur=26, secret=True)

        ctx = tk.Frame(w, bg=BG)
        tk.Label(ctx, text="Fenêtre de contexte", bg=BG, fg=FG_DIM).pack(side="left")
        v_ctx = tk.StringVar(value=str(d.get("n_ctx") or 4096))
        tk.Spinbox(ctx, textvariable=v_ctx, from_=512, to=131072, increment=1024,
                   width=8, bg=BG_ALT, fg=FG, insertbackground=FG, relief="flat",
                   buttonbackground=BG_ALT).pack(side="left", padx=6)

        erreur = tk.Label(w, text="", bg=BG, fg="#e06c75", wraplength=520,
                          justify="left", font=("Segoe UI", 8))

        def bascule():
            for c in (cadre_py, cadre_api):
                c.pack_forget()
            (cadre_py if v_tr.get() == "python" else cadre_api).pack(
                anchor="w", padx=10, fill="x")
            ctx.pack_forget(); erreur.pack_forget(); barre.pack_forget()
            ctx.pack(anchor="w", padx=10, pady=(8, 0))
            erreur.pack(anchor="w", padx=10, pady=(4, 0))
            barre.pack(fill="x", padx=10, pady=8)

        barre = tk.Frame(w, bg=BG)

        def valider():
            nouveau = e_id.get().strip()
            if not nouveau:
                erreur.configure(text="Il faut un identifiant.")
                return
            if nouveau != ident and nouveau in self._biblio_mod:
                erreur.configure(text=f"« {nouveau} » existe déjà.")
                return
            d = {"transport": v_tr.get()}
            if v_tr.get() == "python":
                if not e_model.get().strip():
                    erreur.configure(text="Il faut un fichier GGUF.")
                    return
                d["model"] = e_model.get().strip()
                d["mmproj"] = e_mmproj.get().strip() or None
            else:
                if not e_base.get().strip():
                    erreur.configure(text="Il faut l'URL du serveur.")
                    return
                d["api_base"] = e_base.get().strip()
                d["api_model"] = e_amod.get().strip() or "local"
                d["api_key"] = e_key.get().strip() or None
            try:
                d["n_ctx"] = int(v_ctx.get())
            except ValueError:
                d["n_ctx"] = 4096
            # Renommer, c'est aussi renommer partout où il était affecté :
            # sinon les tâches désigneraient un identifiant disparu.
            if ident and nouveau != ident:
                self._biblio_mod.pop(ident, None)
                for t, i in self._biblio_aff.items():
                    if i == ident:
                        self._biblio_aff[t] = nouveau
            self._biblio_mod[nouveau] = d
            self._rafraichir_modeles()
            w.destroy()

        ttk.Button(barre, text="Valider", command=valider).pack(side="left")
        ttk.Button(barre, text="Annuler", command=w.destroy).pack(side="left",
                                                                  padx=6)
        bascule()
        w.focus_force()

    def _parcourir(self, entree):
        p = filedialog.askopenfilename(
            parent=self.root, title="Modèle GGUF",
            filetypes=[("Modèles GGUF", "*.gguf"), ("Tous", "*.*")],
            initialdir=entree.get() or str(va.ROOT / "models"))
        if p:
            entree.delete(0, "end")
            entree.insert(0, p)

    def _label_pack(self, parent, texte):
        tk.Label(parent, text=texte, bg=BG, fg=FG,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))

    def _micro_bascule(self, cle: str):
        """Cocher crée la règle explicite ; décocher la désactive sans l'effacer.

        On ne supprime pas : si l'utilisateur avait personnalisé les prompts,
        les perdre sur un simple décochage serait brutal. La règle reste dans le
        fichier, `actif` à false.
        """
        actif = self.micro_vars[cle].get()
        regle = self.micro_regles.get(cle)
        if regle is None:
            regle = mllm.regle_depuis_modele(cle)
            self.micro_regles[cle] = regle
            self.micro_desc.setdefault("regles", []).append(regle)
        regle["actif"] = actif
        self._micro_verifier()

    def _micro_collecte(self) -> dict:
        """Descripteur reflétant l'état de l'interface."""
        d = self.micro_desc
        for nom, (v_actif, v_conf, v_voc) in self.micro_outils.items():
            spec = d["outils"].setdefault(nom, {})
            spec["actif"] = v_actif.get()
            spec["confirmation"] = v_conf.get()
            spec["vocaliser"] = bool(v_voc.get())
        for champ, var in self.micro_garde.items():
            try:
                d["garde_fous"][champ] = int(float(var.get().replace(",", ".")))
            except ValueError:
                pass                       # champ invalide → valeur précédente
        return d

    def _micro_verifier(self):
        pbs = mllm.valider(self._micro_collecte())
        actives = sum(1 for r in self.micro_desc.get("regles", [])
                      if r.get("actif"))
        if pbs:
            self.micro_etat.configure(
                text=f"⚠️ {len(pbs)} anomalie(s) — {pbs[0][:70]}", fg="#e06c75")
        else:
            self.micro_etat.configure(
                text=f"✓ {actives} règle(s) active(s), descripteur valide",
                fg=FG_DIM)
        return pbs

    def _micro_voir_json(self):
        import tkinter.scrolledtext as st
        w = tk.Toplevel(self.root)
        w.title("Descripteur du micro-LLM")
        w.configure(bg=BG)
        w.geometry("760x520")
        zone = st.ScrolledText(w, wrap="none", bg="#141519", fg=FG,
                               insertbackground=FG, relief="flat",
                               font=("Consolas", 9))
        zone.pack(fill="both", expand=True, padx=8, pady=8)
        zone.insert("1.0", json.dumps(self._micro_collecte(), indent=2,
                                      ensure_ascii=False))
        ttk.Button(w, text="Fermer", command=w.destroy).pack(pady=(0, 8))

    def _micro_editer(self, cle: str):
        """Éditeur d'une règle : prompts, outils, et palette des variables.

        La palette est ce qui rend le format utilisable : elle montre les
        variables RÉELLEMENT disponibles pour ce déclencheur. Un placeholder
        inventé produirait un prompt amputé sans le moindre signal.
        """
        regle = self.micro_regles.get(cle) or mllm.regle_depuis_modele(cle)
        evt = regle["declencheur"]["evenement"]
        w = tk.Toplevel(self.root)
        w.title(regle["titre"])
        w.configure(bg=BG)
        w.geometry("720x560")
        w.transient(self.root)

        tk.Label(w, text=f"{mllm.EVENEMENTS[evt]['libelle']}  —  moment : "
                         f"{regle['declencheur']['moment']}",
                 bg=BG, fg=FG_DIM).pack(anchor="w", padx=10, pady=(10, 6))

        zones = {}
        for champ, titre in (("systeme", "Prompt système"), ("prompt", "Prompt")):
            tk.Label(w, text=titre, bg=BG, fg=FG,
                     font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10)
            t = tk.Text(w, height=7 if champ == "systeme" else 5, wrap="word",
                        bg=BG_ALT, fg=FG, insertbackground=FG, relief="flat",
                        font=("Consolas", 9))
            t.insert("1.0", regle[champ])
            t.pack(fill="x", padx=10, pady=(0, 6))
            zones[champ] = t

        tk.Label(w, text="Variables disponibles — clic pour insérer", bg=BG,
                 fg=FG_DIM).pack(anchor="w", padx=10)
        palette = tk.Frame(w, bg=BG)
        palette.pack(anchor="w", fill="x", padx=10, pady=(2, 8))
        propres = set(mllm.EVENEMENTS[evt].get("variables", {}))
        for nom, desc in sorted(mllm.variables_de(evt).items(),
                                key=lambda kv: (kv[0] not in propres, kv[0])):
            b = ttk.Button(palette, text=f"{{{{{nom}}}}}", width=18,
                           command=lambda n=nom: zones["prompt"].insert(
                               "insert", f"{{{{{n}}}}}"))
            b.pack(side="left", padx=1, pady=1)
            Tooltip(b, desc + ("" if nom in propres
                               else "\n(disponible pour tous les événements)"))

        tk.Label(w, text="Outils autorisés pour cette règle", bg=BG, fg=FG,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10)
        cadre = tk.Frame(w, bg=BG)
        cadre.pack(anchor="w", fill="x", padx=10)
        choix, moment = {}, regle["declencheur"]["moment"]
        for i, (nom, spec) in enumerate(mllm.OUTILS.items()):
            permis = spec.get("moments")
            if permis and moment not in permis:
                continue                  # sans objet pour ce moment-là
            v = tk.BooleanVar(value=nom in regle["outils"])
            cb = ttk.Checkbutton(cadre, text=nom, variable=v)
            cb.grid(row=i // 3, column=i % 3, sticky="w", padx=2)
            Tooltip(cb, spec["description"])
            choix[nom] = v

        erreur = tk.Label(w, text="", bg=BG, fg="#e06c75", wraplength=680,
                          justify="left", font=("Segoe UI", 8))
        erreur.pack(anchor="w", padx=10, pady=(6, 0))

        def valider():
            candidat = json.loads(json.dumps(regle))
            candidat["systeme"] = zones["systeme"].get("1.0", "end-1c")
            candidat["prompt"] = zones["prompt"].get("1.0", "end-1c")
            candidat["outils"] = [n for n, v in choix.items() if v.get()]
            # On valide AVANT d'accepter : une règle fautive ne doit pas
            # entrer dans le descripteur, elle serait ignorée en silence.
            essai = json.loads(json.dumps(self.micro_desc))
            essai["regles"] = [candidat if r["id"] == cle else r
                               for r in essai["regles"]]
            if candidat["id"] not in [r["id"] for r in essai["regles"]]:
                essai["regles"].append(candidat)
            pbs = [p for p in mllm.valider(essai) if cle in p or "règle" in p]
            if pbs:
                erreur.configure(text="\n".join(pbs[:3]))
                return
            regle.update(candidat)
            self.micro_regles[cle] = regle
            if regle not in self.micro_desc.get("regles", []):
                self.micro_desc.setdefault("regles", []).append(regle)
            self._micro_verifier()
            w.destroy()

        barre = tk.Frame(w, bg=BG)
        barre.pack(fill="x", padx=10, pady=8)
        ttk.Button(barre, text="Valider", command=valider).pack(side="left")
        ttk.Button(barre, text="Annuler", command=w.destroy).pack(side="left",
                                                                  padx=6)
        ttk.Button(barre, text="Rétablir le modèle",
                   command=lambda: (zones["systeme"].delete("1.0", "end"),
                                    zones["systeme"].insert(
                                        "1.0", mllm.MODELES[cle]["systeme"]),
                                    zones["prompt"].delete("1.0", "end"),
                                    zones["prompt"].insert(
                                        "1.0", mllm.MODELES[cle]["prompt"]))
                   ).pack(side="right")

    # --- ✋ Barge-in ---
    def _build_tab_bargein(self):
        f = tk.Frame(self.tabs["barge"], bg=BG)
        f.pack(anchor="nw", padx=14, pady=10)
        self.barge_vars: dict = {}
        defaults = va.Config()
        for row, (name, label, step) in enumerate(BARGEIN_FIELDS):
            self._label(f, label, row=row, column=0)
            var = tk.StringVar(value=str(getattr(self.cfg0, name)))
            self.barge_vars[name] = (var, type(getattr(defaults, name)))
            tk.Spinbox(f, textvariable=var, from_=0, to=99999, increment=step,
                       width=9, bg=BG_ALT, fg=FG, insertbackground=FG,
                       relief="flat", buttonbackground=BG_ALT
                       ).grid(row=row, column=1, padx=(12, 0), pady=1, sticky="w")
        self.eou_var = tk.BooleanVar(value=self.cfg0.use_turn_detector)
        ttk.Checkbutton(f, text="Fin de tour sémantique (turn-detector)",
                        variable=self.eou_var).grid(
            row=len(BARGEIN_FIELDS), column=0, sticky="w", pady=(8, 0))
        tk.Label(f, text="Ces seuils s'appliquent IMMÉDIATEMENT, sans "
                         "redémarrer la session.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic")
                 ).grid(row=len(BARGEIN_FIELDS) + 1, column=0, columnspan=2,
                        sticky="w", pady=(6, 0))

    # --- 🤖 Agentic ---
    def _build_tab_agentic(self):
        f = tk.Frame(self.tabs["agentic"], bg=BG)
        f.pack(anchor="nw", fill="x", padx=14, pady=12)

        self.agent_var = tk.BooleanVar(value=self.cfg0.agent_mode)
        self.browser_var = tk.BooleanVar(value=self.cfg0.mcp_playwright)
        self.resume_var = tk.BooleanVar(value=self.cfg0.resume)
        self.convlog_var = tk.BooleanVar(value=self.cfg0.log_conversations)
        self.confirm_var = tk.BooleanVar(value=self.cfg0.confirm_actions)
        for label, var in [
            ("Mode AGENT : outils web + scripts + navigateur", self.agent_var),
            ("Navigateur pilotable (MCP Playwright)", self.browser_var),
            ("Reprendre la dernière conversation au démarrage", self.resume_var),
            ("Journaliser les conversations (mémoire relisable)", self.convlog_var),
            ("🔐 Confirmer chaque action (Bash, écriture, navigateur, "
             "sous-agents — les lectures passent seules)", self.confirm_var),
        ]:
            ttk.Checkbutton(f, text=label, variable=var).pack(anchor="w", pady=1)

        ws = tk.Frame(f, bg=BG)
        ws.pack(anchor="w", fill="x", pady=(10, 2))
        tk.Label(ws, text="Workspace (fichiers + code de Claude) :", bg=BG,
                 fg=FG_DIM).pack(side="left")
        self.workdir_entry = tk.Entry(ws, bg=BG_ALT, fg=FG, insertbackground=FG,
                                      relief="flat", width=36)
        self.workdir_entry.insert(0, self.cfg0.agent_workdir)
        self.workdir_entry.pack(side="left", padx=6, fill="x", expand=True)
        ttk.Button(ws, text="…", width=3, command=self._pick_workdir).pack(side="left")

        sep = tk.Frame(f, bg=FG_DIM, height=1)
        sep.pack(fill="x", pady=10)

        top = tk.Frame(f, bg=BG)
        top.pack(anchor="w", fill="x")
        self.add_user_btn = ttk.Button(top, text="➕ Enregistrer une voix…",
                                       command=self._add_user)
        self.add_user_btn.pack(side="left")
        self.autodetect_var = tk.BooleanVar(value=self.cfg0.auto_detect_speakers)
        ttk.Checkbutton(top, text="Auto-détection des nouvelles voix",
                        variable=self.autodetect_var).pack(side="left", padx=12)
        tk.Label(f, text="Seules les voix ACTIVES du carnet parlent à l'agent. "
                         "Une voix inconnue est suivie (sa signature s'affine) "
                         "mais reste muette tant qu'elle n'est pas admise.",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic"),
                 justify="left").pack(anchor="w", pady=(6, 2))

        cols = ("etat", "parole", "vue", "conf")
        self.voices_tree = ttk.Treeview(f, columns=cols, show="tree headings",
                                        height=5, selectmode="browse")
        self.voices_tree.heading("#0", text="Voix")
        self.voices_tree.column("#0", width=170, anchor="w")
        for c, titre, w in [("etat", "État", 130), ("parole", "Parole", 90),
                            ("vue", "Entendue", 90), ("conf", "Confiance", 80)]:
            self.voices_tree.heading(c, text=titre)
            self.voices_tree.column(c, width=w, anchor="center")
        self.voices_tree.tag_configure("assistant", foreground=FG_DIM)
        self.voices_tree.tag_configure("off", foreground=FG_DIM)
        self.voices_tree.tag_configure("on", foreground=GREEN)
        self.voices_tree.tag_configure("partial", foreground=ACCENT)
        self.voices_tree.tag_configure("transient", foreground=ORANGE)
        self.voices_tree.pack(fill="x", pady=(2, 4))
        self.voices_tree.bind("<Double-1>", lambda _e: self._voice_action())

        vb = tk.Frame(f, bg=BG)
        vb.pack(anchor="w", fill="x")
        self.voice_toggle_btn = ttk.Button(vb, text="🔈 Droit de parole",
                                           command=self._voice_toggle)
        self.voice_toggle_btn.pack(side="left")
        Tooltip(self.voice_toggle_btn,
                "Clic = niveau suivant (choix mémorisé) :\n"
                "  🔈 active    — interpelle l'agent, l'alimente, l'interrompt\n"
                "  🗣️ partielle — comptée SEULEMENT si une voix active parle\n"
                "                dans le même envoi (sur invitation)\n"
                "  🔇 ignorée   — reconnue, jamais transmise")
        b_solo = ttk.Button(vb, text="🎧 Elle seule", command=self._voice_solo)
        b_solo.pack(side="left", padx=6)
        Tooltip(b_solo, "N'écouter QUE cette voix — désactive toutes les autres")
        b_all = ttk.Button(vb, text="Toutes", command=self._voice_all)
        b_all.pack(side="left", padx=(0, 12))
        Tooltip(b_all, "Réactiver toutes les voix du carnet")
        self.voice_add_btn = ttk.Button(vb, text="➕ Admettre au carnet…",
                                        command=self._voice_promote)
        self.voice_add_btn.pack(side="left", padx=6)
        Tooltip(self.voice_add_btn, "Donne un nom à une voix suivie : "
                                    "elle pourra alors parler à l'agent")
        ttk.Button(vb, text="✏️ Renommer",
                   command=self._voice_rename).pack(side="left", padx=(0, 6))
        ttk.Button(vb, text="✖ Retirer",
                   command=self._voice_delete).pack(side="left")
        self._voices_snapshot = None

        # --- Diarisation : qui parle, au fil de l'échange ---
        self.diar_frame = diar = tk.Frame(f, bg=BG)
        diar.pack(anchor="w", fill="x", pady=(8, 0))
        self.diarize_var = tk.BooleanVar(value=self.cfg0.diarize)
        ttk.Checkbutton(diar, text="✂️ Suivre le locuteur DANS l'échange "
                                   "(découpe l'audio quand la voix change)",
                        variable=self.diarize_var).grid(row=0, column=0,
                                                        columnspan=2, sticky="w")
        self.diar_vars: dict = {}
        defaults = va.Config()
        for i, (name, label, step) in enumerate(DIARIZE_FIELDS, start=1):
            tk.Label(diar, text=label, bg=BG, fg=FG_DIM).grid(row=i, column=0,
                                                              sticky="w")
            var = tk.StringVar(value=str(getattr(self.cfg0, name)))
            self.diar_vars[name] = (var, type(getattr(defaults, name)))
            tk.Spinbox(diar, textvariable=var, from_=0, to=99999, increment=step,
                       width=8, bg=BG_ALT, fg=FG, insertbackground=FG,
                       relief="flat", buttonbackground=BG_ALT
                       ).grid(row=i, column=1, padx=(12, 0), pady=1, sticky="w")

        self.activity_frame = act = tk.Frame(f, bg=BG)
        act.pack(fill="both", expand=True)
        tk.Frame(act, bg=FG_DIM, height=1).pack(fill="x", pady=10)
        tk.Label(act, text="Moniteur d'activité — outils & sous-agents du tour "
                           "(⏳ en cours · ✔ terminé · 🌀 poursuit en arrière-plan) :",
                 bg=BG, fg=FG_DIM, font=("Segoe UI", 8, "italic")
                 ).pack(anchor="w")
        self.activity_box = scrolledtext.ScrolledText(
            act, wrap="none", state="disabled", height=6, bg="#141519", fg=FG,
            relief="flat", font=("Consolas", 9))
        self.activity_box.pack(fill="both", expand=True, pady=(2, 0))
        self._activity_snapshot = ""

    # --- 📜 Journal ---
    def _build_tab_log(self):
        self.log = scrolledtext.ScrolledText(
            self.tabs["log"], wrap="none", state="disabled", bg="#141519",
            fg=FG_DIM, relief="flat", font=("Consolas", 8))
        self.log.pack(fill="both", expand=True, padx=4, pady=4)

    # -------------------------------------------------------------- config --
    def _gather_cfg(self) -> va.Config:
        cfg = va.Config(**va._load_config_file(None))
        # --- Cerveau vocal ---
        cfg.llm_backend = self._brain()
        cfg.llm_model_path = self.gguf_entry.get().strip()
        cfg.llm_api_base = self.localapi_entry.get().strip() or None
        cfg.llm_api_model = self.apimodel_entry.get().strip() or "local"
        # --- Micro-LLM : la liste, puis qui fait quoi ---
        cfg.micro_modeles = {i: dict(d) for i, d in self._biblio_mod.items()}
        cfg.micro_affectations = {t: i for t, i in self._biblio_aff.items() if i}
        # L'ancien réglage unique ne sert plus qu'aux configurations qui n'ont
        # pas encore de liste : dès qu'il y en a une, elle fait autorité.
        cfg.local_llm_mode = "none" if cfg.micro_modeles else cfg.local_llm_mode
        cfg.claude_model_index = self.model_box.current()
        cfg.claude_model_id = self.model_box.get()     # stable même si la liste bouge
        cfg.api_key = (self.api_entry.get().strip() or None) \
            if self.auth_var.get() == "api" else None
        cfg.whisper_path = self.stt_box.get().strip()
        cfg.tts_engine = self.tts_box.get()
        voice = self._voice_names[self.voice_box.current()]
        cfg.kokoro_voice, cfg.kokoro_lang = voice, voice[0]
        cfg.piper_voice = self.piper_entry.get().strip()
        cfg.input_device = self._in_devices[self.in_box.current()][0]
        cfg.output_device = self._out_devices[self.out_box.current()][0]
        cfg.use_speaker_gate = not self.headset_var.get()
        cfg.mic_gate_db = float(self.gate_var.get())
        cfg.audio_cues = self.cues_var.get()
        for name, (var, typ) in self.barge_vars.items():
            try:
                setattr(cfg, name, typ(float(var.get().replace(",", "."))))
            except ValueError:
                pass                      # champ invalide → valeur précédente
        cfg.use_turn_detector = self.eou_var.get()
        cfg.agent_mode = self.agent_var.get()
        cfg.mcp_playwright = self.browser_var.get()
        cfg.resume = self.resume_var.get()
        cfg.log_conversations = self.convlog_var.get()
        cfg.agent_workdir = self.workdir_entry.get().strip()
        cfg.auto_detect_speakers = self.autodetect_var.get()
        cfg.confirm_actions = self.confirm_var.get()
        cfg.offline_models = self.offline_var.get()
        cfg.expert_mode = self.expert_var.get()
        cfg.diarize = self.diarize_var.get()
        for name, (var, typ) in self.diar_vars.items():
            try:
                setattr(cfg, name, typ(float(var.get().replace(",", "."))))
            except ValueError:
                pass
        return cfg

    def _save_settings(self, cfg: va.Config):
        """LE fichier de config (partagé CLI/GUI) reflète l'interface."""
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        keys = ["llm_backend", "llm_model_path", "llm_api_base", "llm_api_model",
                "local_llm_mode", "local_model", "local_api_base",
                "micro_llm_path", "micro_modeles", "micro_affectations",
                "claude_model_index", "claude_model_id", "api_key",
                "whisper_path", "tts_engine",
                "kokoro_voice", "kokoro_lang", "piper_voice", "input_device",
                "output_device", "use_speaker_gate", "use_turn_detector",
                "agent_mode", "mcp_playwright", "resume", "log_conversations",
                "agent_workdir", "auto_detect_speakers", "confirm_actions",
                "diarize", "offline_models", "expert_mode",
                "new_voice_max_similarity", "mic_gate_db", "audio_cues"] + \
               [n for n, _l, _s in BARGEIN_FIELDS] + \
               [n for n, _l, _s in DIARIZE_FIELDS]
        # Convertit d'abord les clés d'avant la séparation des deux cerveaux,
        # sinon elles survivraient à chaque sauvegarde en pure nuisance.
        data = va.migrate_config(data)
        data.update({k: getattr(cfg, k) for k in keys})
        CONFIG_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")
        # Le comportement du micro-LLM vit dans son propre fichier : il décrit
        # un programme (règles, outils, prompts), pas des réglages.
        if getattr(self, "micro_desc", None) is not None:
            mllm.enregistrer(cfg.micro_llm_path, self._micro_collecte())

    # -------------------------------------------------------------- moteur --
    # Réglages relus en continu par le moteur : modifiables SANS redémarrer.
    # (Le modèle, le TTS et les périphériques, eux, exigent un redémarrage.)
    LIVE_FIELDS = ([n for n, _l, _s in BARGEIN_FIELDS]
                   + [n for n, _l, _s in DIARIZE_FIELDS]
                   + ["diarize", "use_turn_detector", "auto_detect_speakers",
                      "audio_cues", "mic_gate_db"])

    def _watch_live_settings(self):
        """Applique tout changement de seuil à la session en cours."""
        for name, (var, _typ) in {**self.barge_vars, **self.diar_vars}.items():
            var.trace_add("write", lambda *_a: self._apply_live())
        for var in (self.diarize_var, self.eou_var, self.autodetect_var):
            var.trace_add("write", lambda *_a: self._apply_live())

    def _apply_live(self):
        """Pousse les seuils de l'interface dans la config du moteur en cours."""
        agent = self.agent
        if agent is None:
            return
        for name, (var, typ) in {**self.barge_vars, **self.diar_vars}.items():
            try:
                setattr(agent.cfg, name, typ(float(str(var.get()).replace(",", "."))))
            except (ValueError, TypeError):
                pass                       # saisie en cours : on garde l'ancienne
        agent.cfg.diarize = self.diarize_var.get()
        agent.cfg.use_turn_detector = self.eou_var.get()
        agent.cfg.auto_detect_speakers = self.autodetect_var.get()
        agent.cfg.audio_cues = self.cues_var.get()

    # Plage affichée par la jauge de niveau (dBFS).
    LEVEL_MIN, LEVEL_MAX = -75.0, -10.0

    def _refresh_level(self):
        """Jauge : niveau capté (barre) face au seuil choisi (repère).

        Le seuil s'applique IMMÉDIATEMENT à la session en cours — c'est tout
        l'intérêt de le régler en regardant la jauge.
        """
        seuil = float(self.gate_var.get())
        self.gate_lbl.configure(text=f"{seuil:>5.0f} dB")
        if self.agent is not None:
            self.agent.cfg.mic_gate_db = seuil
            if getattr(self.agent, "vad", None) is not None:
                self.agent.vad.gate_db = seuil
        c = self.level_canvas
        w = int(c.cget("width")) or 380
        h = int(c.cget("height"))
        mic = getattr(self.agent, "mic", None) if self.agent else None
        niveau = getattr(mic, "level_db", -99.0) if mic else -99.0

        def x(db):
            r = (db - self.LEVEL_MIN) / (self.LEVEL_MAX - self.LEVEL_MIN)
            return max(0, min(1, r)) * w

        c.delete("all")
        largeur = x(niveau)
        if largeur > 1:
            c.create_rectangle(0, 3, largeur, h - 3, width=0,
                               fill=GREEN if niveau >= seuil else FG_DIM)
        c.create_line(x(seuil), 0, x(seuil), h, fill=ORANGE, width=2)
        if not mic:
            c.create_text(w / 2, h / 2, text="(démarre pour voir le niveau)",
                          fill=FG_DIM, font=("Segoe UI", 8))

    def _apply_expert_mode(self):
        """Mode simple : on ne montre que l'essentiel. Mode avancé : tout.

        Masqués en mode simple — l'onglet des seuils de barge-in, le choix du
        modèle Whisper, la voix Piper, les réglages fins de diarisation et le
        moniteur d'activité. Les valeurs restent celles du fichier de config :
        masquer n'est pas désactiver.
        """
        expert = self.expert_var.get()
        page = self.tab_pages["barge"]
        if expert:
            self.nb.add(page, text="✋ Barge-in")
        else:
            if str(self.nb.select()) == str(page):
                self.nb.select(self.tab_pages["main"])
            self.nb.hide(page)
        for w in (self.stt_lbl, self.stt_box, self.piper_lbl, self.piper_entry):
            w.grid() if expert else w.grid_remove()
        # Les deux blocs terminent l'onglet : on les repacke dans l'ordre.
        self.diar_frame.pack_forget()
        self.activity_frame.pack_forget()
        if expert:
            self.diar_frame.pack(anchor="w", fill="x", pady=(8, 0))
            self.activity_frame.pack(fill="both", expand=True)

    def _brain(self) -> str:
        """Clé du cerveau choisi dans la liste."""
        return BRAINS[self.brain_box.current()][0]

    def _apply_brain(self):
        """N'affiche que ce qui concerne le cerveau vocal retenu.

        La section des micro-LLM, elle, reste TOUJOURS visible : ils se règlent
        indépendamment du cerveau vocal, et peuvent même être les seuls
        présents (transcription enrichie sans grand modèle).
        """
        b = self._brain()
        self.brain_hint.configure(text=BRAIN_HINTS.get(b, ""))
        for frame, actif in ((self.claude_frame, b == "claude"),
                             (self.local_frame, b == "llamacpp"),
                             (self.openai_frame, b == "openai"),
                             (self.tts_frame, b != "none")):
            frame.grid() if actif else frame.grid_remove()

        # « openai » n'est pas local par nature : l'URL décide. On ne promet la
        # confidentialité que si elle désigne bien cette machine ou le réseau
        # interne — l'affirmer à tort serait le pire des messages.
        if b == "openai":
            local = _url_locale(self.localapi_entry.get().strip())
            txt = ("🔒 Serveur local : rien ne quitte le réseau." if local else
                   "⚠️ Cette URL n'est pas locale : les échanges partiront "
                   "vers ce serveur.")
        elif b in ("none", "fake", "llamacpp"):
            txt = "🔒 Aucune donnée ne quitte ce poste."
        else:
            txt = ("⚠️ Le contenu des échanges est transmis au fournisseur du "
                   "modèle. Micro, transcription, synthèse et LLM spécialisé "
                   "restent locaux.")
        self.privacy_lbl.configure(text=txt)

    def _pick_gguf(self):
        p = filedialog.askopenfilename(
            parent=self.root, title="Modèle GGUF",
            filetypes=[("Modèles GGUF", "*.gguf"), ("Tous", "*.*")],
            initialdir=self.gguf_entry.get() or str(va.ROOT / "models"))
        if p:
            self.gguf_entry.delete(0, "end")
            self.gguf_entry.insert(0, p)

            self._apply_brain()          # rafraîchit l'indice de mutualisation

    def _select_model(self, model_id: str):
        """Sélectionne un modèle par son IDENTIFIANT (l'index peut bouger)."""
        ids = [m for m, _d in va.CLAUDE_MODELS]
        self.model_box.configure(values=ids)
        self.model_box.current(ids.index(model_id) if model_id in ids
                               else va.DEFAULT_MODEL_INDEX)

    def _refresh_models(self):
        """Demande la liste des modèles à Anthropic (si une clé est fournie)."""
        courant = self.model_box.get()
        cle = (self.api_entry.get().strip() or None
               if self.auth_var.get() == "api" else None)
        avant = len(va.CLAUDE_MODELS)
        va.refresh_model_table(cle)
        self._select_model(courant)
        ajoutes = len(va.CLAUDE_MODELS) - avant
        if ajoutes:
            self._chat_append("système", f"🌐 {ajoutes} modèle(s) ajouté(s) "
                                         f"depuis l'API Anthropic.", "system")
        else:
            messagebox.showinfo(
                "Liste des modèles",
                "Rien de nouveau.\n\nCette liste vient de l'API Anthropic et "
                "demande une clé API : en forfait Max, aucun jeton n'est "
                "disponible côté application — la table intégrée est utilisée.",
                parent=self.root)

    def _refresh_voices(self):
        self.voice_box.configure(
            state="readonly" if self.tts_box.get() == "kokoro" else "disabled")

    def _pick_workdir(self):
        d = filedialog.askdirectory(parent=self.root,
                                    initialdir=self.workdir_entry.get() or str(va.ROOT))
        if d:
            self.workdir_entry.delete(0, "end")
            self.workdir_entry.insert(0, d)

    def _start(self):
        """▶ Démarrer / ⏹ Arrêter — le même bouton selon l'état."""
        if self.agent is not None or (self.agent_thread
                                      and self.agent_thread.is_alive()):
            self._stop_agent()
            return
        cfg = self._gather_cfg()
        if self.auth_var.get() == "api" and not cfg.api_key:
            messagebox.showerror("Clé manquante",
                                 "Mode API sélectionné mais aucune clé saisie.",
                                 parent=self.root)
            return
        self._save_settings(cfg)
        self._always_allow.clear()      # les autorisations valent une session
        self._set_state("loading")      # grise tout : rien n'est encore prêt
        self.nb.select(self.tab_pages["main"])
        self._chat_append("système", "Chargement des modèles (Whisper, TTS, VAD)…",
                          "system")

        def run():
            try:
                if cfg.api_key is None:
                    os.environ.pop("ANTHROPIC_API_KEY", None)   # forfait Max forcé
                self.agent = va.VoiceAgent(cfg, permission_cb=self._ask_permission,
                                           voicebook_cb=self._ask_voicebook)
                # Les modes de capture qui demandent l'avis de l'utilisateur
                # n'existent que parce que l'interface sait le lui demander.
                self.agent.ecran.selection_cb = self._selection_region
                self.agent.ecran.validation_cb = self._valider_capture
                # Le micro-LLM v2 est monté APRÈS le moteur : il a besoin du
                # cerveau chargé (facteur 6) et des modèles affectés.
                self.root.after(0, self._demarrer_pilote)
                self.agent.run()
            except Exception as e:
                logging.getLogger("voice_agent").error(f"❌ GUI : moteur arrêté : {e}")
            finally:
                self.agent, self.pilote = None, None
                self.root.after(0, self._on_agent_stopped)

        self.agent_thread = threading.Thread(target=run, daemon=True)
        self.agent_thread.start()

    def _stop_agent(self):
        """Arrête la session : le moteur ferme micro, lecture et client LLM."""
        agent = self.agent
        if agent is None:
            return
        self._stopping = True
        self._btn_snapshot = None
        self._update_buttons()
        self._chat_append("système", "⏹ Arrêt de la session…", "system")
        threading.Thread(target=agent.stop, daemon=True).start()

    def _on_agent_stopped(self):
        """Retour à l'état « arrêté » : les réglages redeviennent modifiables."""
        for w in (self.model_box, self.tts_box, self.voice_box,
                  self.in_box, self.out_box):
            w.configure(state="readonly")
        self.stt_box.configure(state="normal")
        self._refresh_voices()
        self._stopping = False
        self.mic_btn.configure(text="🎙️")
        self._voices_snapshot = None
        self._btn_snapshot = None
        self._set_state("stopped")
        self._chat_append("système", "⏹ Session arrêtée — tu peux changer les "
                                     "réglages puis redémarrer.", "system")

    # ------------------------------------------------------- autorisations --
    def _ask_permission(self, tool: str, detail: str) -> bool:
        """Confirmation d'action, appelée depuis le thread SDK.

        Non modale : la demande est mise en file et affichée dans une bande au
        bas de la conversation ; l'interface reste utilisable (tu peux lire le
        journal, le moniteur d'activité…) pendant que Claude attend. Sans
        réponse en 5 min → REFUS (l'agent ne reste pas bloqué indéfiniment).
        """
        if tool in self._always_allow:
            return True
        decision = self._permission_micro(tool, detail)
        if decision is not None:
            return decision
        req = {"tool": tool, "detail": detail or "(aucun détail)",
               "event": threading.Event(), "ok": False, "deadline": 0.0}
        self._perm_queue.put(req)
        req["event"].wait(timeout=self.PERM_TIMEOUT_S + 10)
        return bool(req["ok"])

    def _permission_micro(self, outil: str, detail: str):
        """True/False si le micro-LLM tranche, None s'il faut demander à l'humain.

        C'est le hook où le pilote gagne le plus : la table § Q.1 accorde une
        lecture locale et refuse une exécution SANS déranger l'utilisateur ni
        appeler un modèle. Ce qui remonte à la bande d'autorisation, c'est ce
        qui mérite vraiment une signature.

        « demander » ne vaut PAS refus : on rend None, et le dialogue habituel
        reprend son cours. Une défaillance quelconque fait de même — on ne
        refuse pas à la place de l'utilisateur, et on n'accorde jamais pour lui.
        """
        if self.pilote is None:
            return None
        try:
            cfg = self._cfg_vivante()
            decision, motif = self.pilote.decider_permission(
                outil, detail or "",
                user_prompt=getattr(self.agent, "_last_prompt", "") or "",
                workspace=getattr(cfg, "agent_workdir", "") or "")
        except Exception as e:
            logging.getLogger("gui").warning("arbitrage d'autorisation : %s", e)
            return None
        if decision == "accorder":
            self.root.after(0, self._chat_append, "système",
                            f"🔒 {outil} : accordé automatiquement ({motif}).",
                            "system")
            return True
        if decision == "refuser":
            self.root.after(0, self._chat_append, "système",
                            f"🔒 {outil} : refusé ({motif}).", "system")
            return False
        return None                       # « demander » → à l'utilisateur

    PERM_TIMEOUT_S = 300      # sans réponse : refus (l'agent ne bloque pas)

    def _pump_permissions(self):
        """Affiche la prochaine demande si la bande est libre (thread Tk)."""
        cur = self._perm_current
        if cur is not None:
            if time.monotonic() > cur["deadline"]:
                self._chat_append("système", f"🔐 {cur['tool']} : refusé "
                                             f"(pas de réponse)", "system")
                self._resolve_perm(False)
            return
        if self._perm_queue.empty():
            return
        try:
            req = self._perm_queue.get_nowait()
        except queue.Empty:
            return
        if req["tool"] in self._always_allow:      # validé entre-temps
            req["ok"] = True
            req["event"].set()
            return
        req["deadline"] = time.monotonic() + self.PERM_TIMEOUT_S
        self._perm_current = req
        self.perm_label.configure(
            text=f"🔐  Claude veut utiliser  « {req['tool']} »\n{req['detail']}")
        self.perm_always_btn.configure(text=f"Toujours autoriser {req['tool']}")
        self.perm_frame.pack(side="bottom", fill="x", padx=4, pady=(4, 0))
        self.nb.select(self.tab_pages["main"])          # la demande doit être VUE
        # …y compris fenêtre réduite : sans réponse la demande expire en refus,
        # et l'utilisateur ne comprendrait pas pourquoi l'agent a renoncé.
        if self.root.state() == "withdrawn":
            self._restaurer()
            self._tray_notifier("VocalAgent — autorisation",
                                f"Claude veut utiliser « {req['tool']} ».")
        self._set_state("perm")

    def _resolve_perm(self, ok: bool, always: bool = False):
        """Réponse de l'utilisateur (bouton ou raccourci) — débloque le SDK."""
        req, self._perm_current = self._perm_current, None
        if req is None:
            return
        if always and ok:
            self._always_allow.add(req["tool"])
        req["ok"] = ok
        req["event"].set()
        self.perm_frame.pack_forget()
        suffix = " (toujours autorisé pour cette session)" if always and ok else ""
        self._chat_append("système",
                          f"🔐 {req['tool']} : "
                          f"{'autorisé' if ok else 'refusé'}{suffix}", "system")
        self._set_state("think")

    def _history(self, delta: int):
        """↑/↓ dans la ligne de prompt : rappelle les messages précédents."""
        if not self._prompt_history:
            return "break"
        self._history_idx = max(0, min(len(self._prompt_history),
                                       self._history_idx + delta))
        self.prompt.delete(0, "end")
        if self._history_idx < len(self._prompt_history):
            self.prompt.insert(0, self._prompt_history[self._history_idx])
        return "break"

    def _ask_voicebook(self, micro: str, sources: list) -> str | None:
        """Micro sans carnet : proposer d'en reprendre un (thread moteur)."""
        result = {}
        done = threading.Event()

        def ask():
            try:
                if len(sources) == 1:
                    ok = messagebox.askyesno(
                        "Nouveau micro",
                        f"Aucune voix enregistrée pour « {micro} ».\n\n"
                        f"Reprendre celles du micro « {sources[0]} » ?\n"
                        f"(les empreintes seront approximatives — un "
                        f"ré-enregistrement reste préférable)",
                        parent=self.root)
                    result["r"] = sources[0] if ok else None
                else:
                    result["r"] = simpledialog.askstring(
                        "Nouveau micro",
                        f"Aucune voix pour « {micro} ».\nReprendre le carnet de "
                        f"quel micro ?\n\n" + "\n".join(f"• {s}" for s in sources)
                        + "\n\n(vide = repartir de zéro)", parent=self.root)
            finally:
                done.set()

        self.root.after(0, ask)
        done.wait(timeout=120)
        choix = (result.get("r") or "").strip() or None
        return choix if choix in sources else None

    def _reconnect(self):
        """Reconnexion du cerveau Claude (forfait épuisé…) sans perdre la session."""
        if self.agent is None:
            return
        choice = messagebox.askyesnocancel(
            "Reconnexion Claude",
            "Oui  = réessayer sur le FORFAIT Max\n"
            "Non  = basculer sur une clé API\n"
            "Annuler = ne rien faire",
            parent=self.root)
        if choice is None:
            return
        api_key = None
        if choice is False:
            api_key = simpledialog.askstring(
                "Clé API", "Clé Anthropic (sk-ant-…) :", parent=self.root,
                initialvalue=self.api_entry.get().strip(), show="•")
            if not api_key:
                return
        threading.Thread(target=lambda: self.agent.reconnect_llm(api_key=api_key),
                         daemon=True).start()
        self._chat_append("système", "🔁 Reconnexion en cours…", "system")

    def _skip_speech(self):
        """Saute la voix en cours — le tour continue comme si tout était entendu."""
        if self.agent is None:
            return
        self.agent.skip_speech()

    def _force_stop(self):
        """Coupure forcée : abandonne le tour en cours (génération + outils +
        sous-agents) et rend la main. Les messages en FILE partent aussitôt."""
        if self.agent is None:
            return
        n = self.agent.queued_count()
        self.agent.force_interrupt()
        suite = f" — les {n} message(s) en file partent maintenant" if n else ""
        self._chat_append("système", f"⏹ Coupure forcée{suite}.", "system")

    def _clear_queue(self):
        """Efface les messages en attente (paroles queued + prompts)."""
        if self.agent is None:
            return
        n = self.agent.clear_queue()
        self._chat_append("système",
                          f"🗑 File vidée ({n} message(s) abandonné(s))." if n
                          else "🗑 La file était déjà vide.", "system")

    def _toggle_mute(self):
        agent = self.agent
        if agent is None or getattr(agent, "mic", None) is None:
            self._chat_append("système", "Le micro n'est actif qu'une fois le "
                                         "moteur démarré.", "system")
            return
        if agent.mic.is_muted():
            agent.mic.unmute()
            self.mic_btn.configure(text="🎙️ Micro ON")
            self._chat_append("système", "Micro rétabli.", "system")
        else:
            agent.mic.mute()
            self.mic_btn.configure(text="🔇 Micro COUPÉ")
            self._chat_append("système", "Micro coupé — la ligne de prompt reste "
                                         "utilisable.", "system")

    def _toggle_presse(self):
        """Autorise ou non l'agent à voir ce qui est copié — comme le mute micro.

        Le libellé dit l'état RÉEL : sur une session sans règle presse-papier,
        le bouton ne doit pas laisser croire qu'il surveille quoi que ce soit.
        """
        agent = self.agent
        if agent is None or not getattr(agent, "presse_disponible", bool)():
            self._chat_append(
                "système", "Aucune règle presse-papier active — active-la dans "
                           "l'onglet 🔧 Micro-LLM, puis redémarre.", "system")
            return
        actif = agent.set_presse_active(not agent.presse_active)
        self.btns["presse"].configure(text="📋" if actif else "🚫")
        self._chat_append(
            "système",
            "Presse-papier écouté — ce que tu copies peut être exploité."
            if actif else
            "Presse-papier ignoré — rien de ce que tu copies n'est lu.",
            "system")

    def _forcer_jonction(self, _e=None):
        """Joint le presse-papier sur commande, sans interprétation."""
        agent = self.agent
        if agent is None or not hasattr(agent, "joindre_presse_papier"):
            self._chat_append("système", "Démarre le moteur d'abord.", "system")
            return
        self._chat_append("système", "📥 " + agent.joindre_presse_papier(),
                          "system")
        self._maj_attente()

    def _forcer_capture(self, _e=None):
        agent = self.agent
        if agent is None or not hasattr(agent, "capturer_et_joindre"):
            self._chat_append("système", "Démarre le moteur d'abord.", "system")
            return
        self._chat_append("système", "📸 " + agent.capturer_et_joindre(),
                          "system")
        self._maj_attente()

    def _oublier_jonctions(self, _e=None):
        agent = self.agent
        if agent is None or not hasattr(agent, "oublier_jonctions"):
            return "break"
        n = agent.oublier_jonctions()
        self._chat_append("système", f"🗑 {n} élément(s) en attente abandonné(s)."
                          if n else "Rien n'était en attente.", "system")
        self._maj_attente()
        return "break"

    def _maj_attente(self):
        """Le bouton porte le compte : ce qui part avec la demande se voit.

        Sans ce retour, l'utilisateur ne saurait pas qu'un écran ou un
        presse-papier voyage encore avec sa prochaine phrase.
        """
        agent = self.agent
        n = agent.en_attente_de_jonction() if agent is not None else 0
        self.btns["joindre"].configure(text=f"📥{n}" if n else "📥")

    def _toggle_presse_image(self):
        """Autorise ou non la lecture des IMAGES copiées, séparément du texte."""
        agent = self.agent
        if agent is None or not hasattr(agent, "set_presse_image"):
            self._chat_append("système", "Le presse-papier n'est pilotable "
                                         "qu'une fois le moteur démarré.",
                              "system")
            return
        actif = agent.set_presse_image(not agent.presse_image)
        self.btns["presse_img"].configure(text="🖼" if actif else "🚫")
        self._chat_append(
            "système",
            "Images copiées visibles par l'agent (captures comprises)."
            if actif else
            "Images copiées ignorées — seul le texte peut remonter.",
            "system")

    def _toggle_presse_ecriture(self):
        """Autorise ou non l'agent à ÉCRIRE dans le presse-papier.

        Séparé de la lecture : déposer une commande écrase ce que l'utilisateur
        gardait, et il peut vouloir l'un sans l'autre.
        """
        agent = self.agent
        if agent is None or not hasattr(agent, "set_presse_ecriture"):
            self._chat_append("système", "Le presse-papier n'est pilotable "
                                         "qu'une fois le moteur démarré.",
                              "system")
            return
        actif = agent.set_presse_ecriture(not agent.presse_ecriture)
        self.btns["presse_w"].configure(text="✍" if actif else "🚫")
        self._chat_append(
            "système",
            "L'agent peut déposer dans ton presse-papier." if actif else
            "Écriture refusée — ton presse-papier ne sera pas écrasé.",
            "system")

    # --- Capture : sélection de zone et validation, pilotées par l'interface --
    def _depuis_moteur(self, travail, delai=180.0):
        """Exécute `travail` sur le fil Tk et attend son résultat.

        Les outils du micro-LLM tournent sur d'autres fils ; toucher à Tk
        depuis là plante ou fige. On délègue donc au fil de l'interface, et on
        attend — l'appelant, lui, a le droit de bloquer.
        """
        boite, fini = {}, threading.Event()

        def executer():
            try:
                boite["r"] = travail()
            except Exception as e:
                logging.getLogger("gui").debug(f"capture : {e}")
                boite["r"] = None
            finally:
                fini.set()

        self.root.after(0, executer)
        fini.wait(delai)
        return boite.get("r")

    def _selection_region(self, chemin: str):
        """Sélection d'une zone sur la capture FIGÉE. None = annulé (Échap).

        On travaille sur l'image déjà prise, pas sur l'écran vivant : la
        fenêtre de sélection ne peut donc pas se retrouver dans le résultat, et
        rien ne bouge pendant qu'on choisit. Tk seul, donc portable.
        """
        return self._depuis_moteur(lambda: self._overlay_region(chemin))

    def _overlay_region(self, chemin: str):
        from PIL import Image, ImageTk
        img = Image.open(chemin)
        w = self.root.winfo_screenwidth()
        h = self.root.winfo_screenheight()
        # L'aperçu est ajusté à l'écran ; le facteur ramène la sélection aux
        # pixels de l'image d'origine, sinon on recadrerait au mauvais endroit.
        facteur = min(w / img.width, h / img.height, 1.0)
        vue = img.resize((max(1, int(img.width * facteur)),
                          max(1, int(img.height * facteur))))

        top = tk.Toplevel(self.root)
        top.title("Sélectionne la zone — Échap pour annuler")
        top.attributes("-topmost", True)
        top.geometry(f"{vue.width}x{vue.height}+0+0")
        top.overrideredirect(True)
        photo = ImageTk.PhotoImage(vue, master=top)
        cv = tk.Canvas(top, width=vue.width, height=vue.height,
                       highlightthickness=0, cursor="crosshair")
        cv.pack()
        cv.create_image(0, 0, anchor="nw", image=photo)
        cv.image = photo                      # sinon l'image est ramassée
        cv.create_text(vue.width // 2, 24, fill="#ffdd55",
                       font=("Segoe UI", 12, "bold"),
                       text="Glisse pour choisir la zone — Échap pour annuler")

        etat = {"x0": 0, "y0": 0, "rect": None, "region": None}

        def presse(e):
            etat["x0"], etat["y0"] = e.x, e.y
            if etat["rect"]:
                cv.delete(etat["rect"])
            etat["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y,
                                               outline="#ffdd55", width=2)

        def bouge(e):
            if etat["rect"]:
                cv.coords(etat["rect"], etat["x0"], etat["y0"], e.x, e.y)

        def lache(e):
            x1, x2 = sorted((etat["x0"], e.x))
            y1, y2 = sorted((etat["y0"], e.y))
            if x2 - x1 >= 5 and y2 - y1 >= 5:
                etat["region"] = (x1 / facteur, y1 / facteur,
                                  x2 / facteur, y2 / facteur)
            top.destroy()

        cv.bind("<ButtonPress-1>", presse)
        cv.bind("<B1-Motion>", bouge)
        cv.bind("<ButtonRelease-1>", lache)
        top.bind("<Escape>", lambda _e: top.destroy())
        top.focus_force()
        top.grab_set()
        self.root.wait_window(top)
        return etat["region"]

    def _valider_capture(self, chemin: str) -> bool:
        """Aperçu de la capture : l'utilisateur autorise, ou non, son envoi."""
        return bool(self._depuis_moteur(lambda: self._apercu_capture(chemin)))

    def _apercu_capture(self, chemin: str) -> bool:
        from PIL import Image, ImageTk
        img = Image.open(chemin)
        img.thumbnail((900, 600))
        top = tk.Toplevel(self.root)
        top.title("Cette capture va être transmise")
        top.configure(bg=BG)
        top.attributes("-topmost", True)
        photo = ImageTk.PhotoImage(img, master=top)
        tk.Label(top, image=photo, bg=BG).pack(padx=8, pady=8)
        top.photo = photo
        tk.Label(top, text="Vérifie ce qui est visible avant de l'envoyer.",
                 bg=BG, fg=FG_DIM).pack()
        reponse = {"ok": False}
        barre = tk.Frame(top, bg=BG)
        barre.pack(pady=8)
        ttk.Button(barre, text="Envoyer",
                   command=lambda: (reponse.update(ok=True), top.destroy())
                   ).pack(side="left", padx=6)
        ttk.Button(barre, text="Annuler", command=top.destroy).pack(side="left")
        top.bind("<Escape>", lambda _e: top.destroy())
        top.focus_force()
        top.grab_set()
        self.root.wait_window(top)
        return reponse["ok"]

    # Icône de chaque mode de capture — l'état se lit d'un coup d'œil.
    ECRAN_ICONES = {"off": "🚫", "plein": "🖥", "plein_valide": "🖥✓",
                    "partiel": "✂"}

    def _toggle_ecran(self):
        """Fait défiler les quatre modes de capture (désactivé → … → partiel).

        Un seul réglage, donc pas de contradiction possible entre un
        interrupteur et un mode. Le message rappelle en plus le régime de
        confidentialité : selon qu'on décrit localement ou qu'on transmet
        l'image, ce qui sort du poste n'a rien à voir.
        """
        agent = self.agent
        if agent is None or not hasattr(agent, "cfg"):
            self._chat_append("système", "L'écran n'est pilotable qu'une fois "
                                         "le moteur démarré.", "system")
            return
        modes = va.VoiceAgent.CAPTURE_MODES
        i = (modes.index(agent.cfg.capture_mode)
             if agent.cfg.capture_mode in modes else 0)
        mode = modes[(i + 1) % len(modes)]
        agent.cfg.capture_mode = mode
        self.btns["ecran"].configure(text=self.ECRAN_ICONES[mode])
        libelle = va.VoiceAgent.CAPTURE_LIBELLES[mode]
        if mode == "off":
            self._chat_append("système", "Capture d'écran désactivée.", "system")
            return
        regime = {"describe": "elle sera DÉCRITE localement, aucune image ne "
                              "sortira du poste",
                  "redact": "elle sera CAVIARDÉE localement avant transmission",
                  }.get(agent.cfg.local_image_privacy,
                        "l'image sera transmise TELLE QUELLE (aucun filtre)")
        self._chat_append("système", f"Capture : {libelle} — {regime}.",
                          "system")

    def _send_prompt(self):
        text = self.prompt.get().strip()
        if not text:
            return
        if self.agent is None:
            self._chat_append("système", "Démarre l'agent avant d'envoyer.", "system")
            return
        self.prompt.delete(0, "end")
        self._prompt_history.append(text)          # rappelable avec ↑
        self._history_idx = len(self._prompt_history)
        self.agent.inject_text(text)

    # ------------------------------------------------------ dépôt fichiers --
    def _attach_file(self):
        path = filedialog.askopenfilename(parent=self.root)
        if path:
            self._deposit_file(path)

    def _on_drop(self, event):
        # event.data : chemins séparés par espaces, {accolades} si espaces.
        for path in re.findall(r"\{([^}]*)\}|(\S+)", event.data):
            self._deposit_file(path[0] or path[1])

    def _deposit_file(self, src: str):
        """Copie le fichier dans le workspace et le signale à Claude."""
        src_p = Path(src)
        if not src_p.is_file():
            return
        workdir = Path(self.workdir_entry.get().strip() or va.Config().agent_workdir)
        depot = workdir / "depots"
        depot.mkdir(parents=True, exist_ok=True)
        dst = depot / src_p.name
        n = 1
        while dst.exists():                     # pas d'écrasement silencieux
            dst = depot / f"{src_p.stem}_{n}{src_p.suffix}"
            n += 1
        shutil.copy2(src_p, dst)
        rel = dst.relative_to(workdir)
        note = (f"[Fichier déposé] « {dst.name} » est disponible dans ton espace "
                f"de travail : {rel}. Consulte-le (Read) si utile pour la suite.")
        self._chat_append("système", f"📎 Fichier déposé : {dst}", "system")
        if self.agent is None:
            self._pending_deposits.append(note)  # signalé dès que le moteur démarre
            self._chat_append("système", "(sera signalé à Claude au démarrage)",
                              "system")
            return
        # Le dépôt passe par le micro-LLM et par le filtre documentaire : sans
        # cela, transmettre le chemin reviendrait à laisser le grand modèle
        # ouvrir lui-même un document que la confidentialité destinait à ne
        # jamais sortir du poste.
        try:
            self._chat_append("système", self.agent.sur_fichier_depose(str(dst)),
                              "system")
        except Exception as e:
            logging.getLogger("gui").error(f"dépôt : {e}")
            self.agent.inject_text(note)

    # ------------------------------------------------------ interlocuteurs --
    def _add_user(self):
        name = simpledialog.askstring("Nouvel interlocuteur", "Prénom :",
                                      parent=self.root)
        if not name:
            return
        name = name.strip()
        # Session en cours : le PROCHAIN énoncé capté devient l'empreinte.
        if self.agent is not None:
            if name in self.agent.speaker_names:
                messagebox.showinfo("Déjà connu",
                                    f"{name} est déjà au carnet — retire-le "
                                    f"d'abord pour le réenregistrer.",
                                    parent=self.root)
                return
            self.agent.enroll_next_utterance(name)
            self._chat_append("système",
                              f"🎯 {name} : fais-le parler quelques secondes — "
                              f"son prochain énoncé deviendra son empreinte "
                              f"(il ne sera pas transmis à l'agent).", "system")
            return
        cfg = va.Config(**va._load_config_file(None))
        path = os.path.join(cfg.voices_dir, f"{name}.wav")
        if os.path.exists(path):
            messagebox.showinfo("Déjà enregistré",
                                f"{name}.wav existe déjà — supprime-le d'abord.",
                                parent=self.root)
            return
        self.add_user_btn.configure(state="disabled")

        def rec():
            try:
                rec_agent = object.__new__(va.VoiceAgent)
                rec_agent.cfg = cfg
                rec_agent.mic = va.MicStream(cfg)
                rec_agent.vad = va.SileroVAD(cfg.mic_gate_db)
                va.VoiceAgent._record_voice_sample(
                    rec_agent, path,
                    f"{name}, parle naturellement quelques phrases",
                    wait_enter=False)
            except Exception as e:
                logging.getLogger("voice_agent").error(f"❌ Enregistrement : {e}")
            finally:
                self.root.after(0, lambda: self.add_user_btn.configure(state="normal"))

        threading.Thread(target=rec, daemon=True).start()
        self._set_state("record")

    @staticmethod
    def _ago(sec) -> str:
        if sec is None:
            return "—"
        if sec < 60:
            return f"il y a {sec:.0f} s"
        if sec < 3600:
            return f"il y a {sec / 60:.0f} min"
        return f"il y a {sec / 3600:.0f} h"

    def _refresh_users_panel(self):
        """Tableau des voix : Assistant, carnet (actives/ignorées), suivies."""
        agent = self.agent
        if agent is None:
            return
        try:
            rows = agent.voices_overview()
        except Exception:
            return
        snap = [(r["name"], r["state"], round(r.get("speech_s") or 0, 1),
                 int(r.get("since_s") or -1)) for r in rows]
        if snap == self._voices_snapshot:
            return
        self._voices_snapshot = snap
        keep = self.voices_tree.selection()
        self.voices_tree.delete(*self.voices_tree.get_children())
        for r in rows:
            kind, role = r["kind"], r.get("role")
            icon = ({"assistant": "🔊"}.get(kind)
                    or ("🔈" if role == "full" else "🗣️" if role == "partial"
                        else "🔇" if role == "ignored" else "❓"))
            tag = ("assistant" if kind == "assistant"
                   else "transient" if kind == "transient"
                   else "on" if role == "full"
                   else "partial" if role == "partial" else "off")
            parole = ("—" if r.get("speech_s") is None
                      else f"{r['speech_s']:.1f}/{r['need_s']:.1f}s"
                      if r.get("need_s") else f"{r['speech_s']:.1f}s")
            conf = "—" if r.get("confidence") is None else f"{r['confidence']:.2f}"
            self.voices_tree.insert(
                "", "end", iid=f"{kind}:{r['name']}", text=f"{icon}  {r['name']}",
                values=(r["state"], parole, self._ago(r.get("since_s")), conf),
                tags=(tag,))
        for iid in keep:                      # garde la sélection si possible
            if self.voices_tree.exists(iid):
                self.voices_tree.selection_set(iid)

    def _selected_voice(self):
        """(genre, nom) de la ligne sélectionnée, ou (None, None)."""
        sel = self.voices_tree.selection()
        if not sel:
            return None, None
        kind, _, name = sel[0].partition(":")
        return kind, name

    def _voice_action(self):
        """Double-clic : action naturelle selon le genre de la voix."""
        kind, _name = self._selected_voice()
        if kind == "transient":
            self._voice_promote()
        elif kind == "carnet":
            self._voice_toggle()

    def _voice_toggle(self):
        """Fait tourner le droit de parole : active → partielle → ignorée."""
        kind, name = self._selected_voice()
        if self.agent is None or kind != "carnet":
            return
        role = self.agent.cycle_voice_role(name)
        explication = {
            self.agent.ROLE_FULL:
                f"🔈 {name} : voix ACTIVE — peut interpeller l'agent, "
                f"l'alimenter et l'interrompre.",
            self.agent.ROLE_PARTIAL:
                f"🗣️ {name} : voix PARTIELLE — n'est transmise que si une voix "
                f"active parle dans le même envoi (jamais seule, jamais "
                f"pendant que l'agent travaille).",
            self.agent.ROLE_IGNORED:
                f"🔇 {name} : voix IGNORÉE — reconnue, jamais transmise.",
        }[role]
        self._chat_append("système", explication, "system")
        self._voices_snapshot = None

    def _voice_solo(self):
        """N'écouter QUE la voix sélectionnée (les autres sont désactivées)."""
        kind, name = self._selected_voice()
        if self.agent is None or kind != "carnet":
            messagebox.showinfo("Écoute exclusive",
                                "Sélectionne une voix du carnet (👤).",
                                parent=self.root)
            return
        self.agent.set_only_active([name])
        self._chat_append("système", f"🎧 Écoute exclusive : {name}.", "system")
        self._voices_snapshot = None

    def _voice_all(self):
        if self.agent is None:
            return
        self.agent.set_only_active(list(self.agent.speaker_names))
        self._chat_append("système", "🔈 Toutes les voix du carnet sont écoutées.",
                          "system")
        self._voices_snapshot = None

    def _voice_promote(self):
        """Admet une voix suivie dans le carnet, sous le nom donné."""
        kind, name = self._selected_voice()
        if self.agent is None or kind != "transient":
            messagebox.showinfo("Admission au carnet",
                                "Sélectionne une voix suivie (❓) dans la liste.",
                                parent=self.root)
            return
        new = simpledialog.askstring("Admettre au carnet",
                                     f"Prénom pour « {name} » :", parent=self.root)
        if new and new.strip():
            if self.agent.promote_voice(name, new.strip()):
                self._voices_snapshot = None
            else:
                messagebox.showinfo("Impossible",
                                    "Ce prénom est déjà pris (ou voix expirée).",
                                    parent=self.root)

    def _voice_rename(self):
        kind, name = self._selected_voice()
        if self.agent is None or kind != "carnet":
            return
        new = simpledialog.askstring("Renommer", f"Nouveau prénom pour {name} :",
                                     initialvalue=name, parent=self.root)
        if new and new.strip() and new.strip() != name:
            if self.agent.rename_speaker(name, new.strip()):
                self._voices_snapshot = None
            else:
                messagebox.showinfo("Renommage impossible",
                                    "Ce prénom est déjà utilisé.", parent=self.root)

    def _voice_delete(self):
        kind, name = self._selected_voice()
        if self.agent is None or kind != "carnet":
            return
        if messagebox.askyesno("Retirer du carnet",
                               f"Retirer définitivement la voix de {name} ?",
                               parent=self.root):
            self.agent.remove_speaker(name)
            self._voices_snapshot = None

    def _check_pending_voice(self):
        agent = self.agent
        if (agent is None or getattr(agent, "pending_new_voice", None) is None
                or self._voice_dialog_open):
            return
        self._voice_dialog_open = True
        try:
            name = simpledialog.askstring(
                "Nouvelle voix détectée",
                "Une nouvelle voix parle depuis plusieurs secondes.\n"
                "Prénom pour l'ajouter (Annuler = ignorer) :", parent=self.root)
            if name and name.strip():
                agent.confirm_new_voice(name.strip())
            else:
                agent.reject_new_voice()
        finally:
            self._voice_dialog_open = False

    # ------------------------------------------------------------ affichage --
    def _poll(self):
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self._refresh_users_panel()
        self._check_pending_voice()
        self._refresh_activity()
        self._pump_permissions()
        self._tray_pomper()
        self._refresh_moniteur()
        self._update_buttons()
        if str(self.nb.select()) == str(self.tab_pages["dev"]):
            self._refresh_level()          # jauge vivante quand l'onglet est ouvert
        self.root.after(80, self._poll)

    def _refresh_activity(self):
        """Moniteur d'activité : reflète llm.activity (outils / sous-agents)."""
        agent = self.agent
        llm = getattr(agent, "llm", None) if agent else None
        entries = list(getattr(llm, "activity", []) or [])
        text = "\n".join(f"{e['t']}  {e['status']}  {e['name']:<14} {e['detail']}"
                         for e in entries[-40:])
        if text == self._activity_snapshot:
            return
        self._activity_snapshot = text
        self.activity_box.configure(state="normal")
        self.activity_box.delete("1.0", "end")
        self.activity_box.insert("end", text + ("\n" if text else ""))
        self.activity_box.see("end")
        self.activity_box.configure(state="disabled")

    def _handle(self, record: logging.LogRecord):
        msg = record.getMessage()
        self._log_append(msg)

        m = re.search(r"(?:Claude reçoit|\(LLM simulé\) reçu) : « (.*) »", msg, re.S)
        if m:
            self._assistant_open = False
            self._chat_append("Toi", m.group(1), "user")
            self._set_state("think")
            return
        if msg.startswith("🔊 ") and record.levelno == logging.INFO:
            self._chat_append(None if self._assistant_open else "Claude",
                              msg[2:].strip(), "assistant")
            self._assistant_open = True
            self._set_state("speak")
            return
        if msg.startswith("👂"):
            self._set_state("listen")
        elif msg.startswith("⏸️"):
            self._set_state("pause")
        elif msg.startswith("▶️"):
            self._set_state("speak")
        elif msg.startswith(("🙋", "✋")):
            self._assistant_open = False
            self._chat_append("système", msg, "system")
            self._set_state("listen")
        elif msg.startswith("🟢"):
            self._set_state("ready")
            self._chat_append("système", "Agent prêt — parle !", "system")
            for note in self._pending_deposits:   # fichiers déposés avant démarrage
                self.agent.inject_text(note)
            self._pending_deposits.clear()
        elif msg.startswith(("📼", "🎙️")):
            self._set_state("record")
        elif msg.startswith(("🧩", "🔚", "🗣️", "🎭", "⏪", "🌐", "🎤", "🆕",
                             "🔇", "🗑️", "✅", "📎", "🕓", "🔐", "🔁", "💡", "⏭️")):
            self._chat_append("système", msg, "system")
        elif msg.startswith("❌") or record.levelno >= logging.ERROR:
            self._set_state("error")
            self._chat_append("système", msg, "system")

    def _set_state(self, key: str):
        self.state = key
        icon, label = STATES[key]
        self.status_icon.configure(text=icon)
        self.status_lbl.configure(
            text=label,
            fg={"ready": GREEN, "listen": GREEN, "speak": ORANGE, "pause": ORANGE,
                "perm": ORANGE, "record": ORANGE, "error": RED}.get(key, FG))
        self._update_buttons()

    def _update_buttons(self):
        """Grise ce qui n'a pas de sens ici : le bouton disponible = l'action
        possible. Évite les clics sans effet et les messages « pas démarré ».
        Appelé en boucle → ne reconfigure que si l'état a changé."""
        try:
            queued = self.agent.queued_count() if self.agent else 0
        except Exception:
            queued = 0
        en_marche = self.agent is not None
        # Les interrupteurs entrent dans l'empreinte : l'icône de la zone de
        # notification suit alors TOUT changement — bouton, raccourci, ou
        # décision du micro-LLM — sans avoir à être prévenue.
        snapshot = (self.state, queued, en_marche, self._stopping,
                    tuple(sorted(self._etat_bascules().items())),
                    self._mode_capture())
        if snapshot == getattr(self, "_btn_snapshot", None):
            return
        self._btn_snapshot = snapshot
        for key, states in BTN_ACTIVE_STATES.items():
            self.btns[key].configure(
                state="normal" if self.state in states else "disabled")
        self.btns["queue"].configure(text=f"🗑 {queued}",
                                     state="normal" if queued else "disabled")
        # Le bouton principal devient « Arrêter » une fois la session lancée.
        if self._stopping:
            self.btns["start"].configure(text="⏳ Arrêt…", state="disabled")
        else:
            self.btns["start"].configure(
                text="⏹ Arrêter" if en_marche else "▶ Démarrer")
        # L'icône suit le même rythme : elle ne se redessine qu'au changement.
        self._tray_rafraichir()

    def _chat_append(self, who: str | None, text: str, tag: str):
        self.chat.configure(state="normal")
        if who:
            self.chat.insert("end", f"\n{who}\n", tag)
        self.chat.insert("end", text + "\n",
                         "assistant" if tag == "user" else tag)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _log_append(self, msg: str):
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")


def main():
    root = ROOT_CLS()
    app = VoiceAgentGUI(root)
    try:
        root.mainloop()
    finally:
        # pystray tourne dans un fil NON démon : sans cet arrêt, le processus
        # survivrait à la fenêtre et l'icône resterait plantée là.
        app._tray_arreter()


if __name__ == "__main__":
    main()
