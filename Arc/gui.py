#!/usr/bin/env python3
"""
GUI de VocalAgent (tkinter) — configuration en onglets + session.

Onglets :
  • Cerveau     : backend cloud (Copilot/Claude/fake) + interrupteur agnostique
                  « router l'agentique / les images par le LLM local ».
  • LLM local   : service local (transport Python in-process / API OpenAI-compat,
                  modèle + mmproj détectés) et ce qu'il FAIT (agentique, images).
  • Audio       : STT / TTS / écoute — sections déroulantes (accordéon).
  • Session     : journal + transcription en direct, contrôles (micro, captures,
                  fichiers).

Les listes ne proposent QUE les modèles détectés localement (model_discovery).
Le bouton « Démarrer » écrit voice_agent.config.json puis lance l'agent.

    python gui.py
"""

import json
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

import model_discovery
import local_llm
import config_help

ROOT = Path(__file__).parent
CONFIG_PATH = ROOT / "voice_agent.config.json"
NONE_LABEL = "Aucun"


class Collapsible(ttk.Frame):
    """Section déroulante (accordéon)."""
    def __init__(self, parent, title, expanded=True):
        super().__init__(parent)
        self._title = title
        self._open = expanded
        self._btn = ttk.Button(self, style="Section.TButton", command=self.toggle)
        self._btn.pack(fill="x")
        self.body = ttk.Frame(self, padding=(16, 6, 8, 10))
        if expanded:
            self.body.pack(fill="x")
        self._refresh()

    def _refresh(self):
        self._btn.config(text=("▾  " if self._open else "▸  ") + self._title)

    def toggle(self):
        self._open = not self._open
        self.body.pack(fill="x") if self._open else self.body.pack_forget()
        self._refresh()


class QueueLogHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record):
        try:
            self.q.put_nowait(self.format(record))
        except Exception:
            pass


def labeled_row(parent, label, widget):
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=3)
    ttk.Label(row, text=label, width=20).pack(side="left")
    widget.pack(side="left", fill="x", expand=True)
    return widget


class App(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=6)
        self.pack(fill="both", expand=True)
        self.models = model_discovery.discover_all()
        self.log_q: queue.Queue = queue.Queue()
        self.agent = None
        self.vars = {}
        self._style()
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill="both", expand=True)
        self._tabs = {}        # nom court -> frame (pour navigation par le LLM assistant)
        for name, builder in [("Cerveau", self._tab_brain),
                              ("LLM local", self._tab_local),
                              ("Audio", self._tab_audio),
                              ("Session", self._tab_session)]:
            f = ttk.Frame(self._nb)
            self._nb.add(f, text=f"  {name}  ")
            self._tabs[name] = f
            builder(f)
        bar = ttk.Frame(self, padding=(2, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="Enregistrer la config", command=self._save_config).pack(side="left")
        ttk.Button(bar, text="▾ Réduire dans la zone de notification",
                   command=self._hide_to_tray).pack(side="left", padx=8)
        ttk.Button(bar, text="▶  Démarrer", command=self._launch).pack(side="right")
        self._load_config()
        self.after(120, self._drain_log)
        self._tray = None
        self._setup_tray()
        # Fermer (X) = réduire dans la zone de notification (l'agent continue).
        self.master.protocol("WM_DELETE_WINDOW", self._hide_to_tray)
        # Assistance de config : flag + sortie HORS-BANDE (Échap), indépendante
        # du LLM (voir docs/assistant_config.md — on ne reste jamais piégé).
        self.assist_active = False
        self.master.bind("<Escape>", lambda e: self.assist_exit())

    def assist_exit(self):
        if self.assist_active:
            self.assist_active = False
            self._append("⏹ Assistant de configuration quitté (Échap).")

    # ---------------- Zone de notification (system tray) ----------------
    def _setup_tray(self):
        try:
            import pystray
            from PIL import Image as PImage, ImageDraw as PDraw
        except Exception:
            return                       # pas de pystray → repli = minimisation normale
        icon = PImage.new("RGB", (64, 64), "#2b6cb0")
        d = PDraw.Draw(icon)
        d.ellipse([14, 14, 50, 50], fill="white")
        menu = pystray.Menu(
            pystray.MenuItem("Afficher", self._tray_show, default=True),
            pystray.MenuItem("Quitter", self._tray_quit))
        self._tray = pystray.Icon("VocalAgent", icon, "VocalAgent", menu)
        try:
            self._tray.run_detached()
        except Exception:
            self._tray = None

    def _hide_to_tray(self):
        if self._tray is None:
            self.master.iconify()        # pas de tray dispo → simple minimisation
        else:
            self.master.withdraw()       # disparaît de la barre des tâches → tray

    def _tray_show(self, icon=None, item=None):
        self.master.after(0, self.master.deiconify)

    def _tray_quit(self, icon=None, item=None):
        if self._tray:
            self._tray.stop()
        self.master.after(0, self.master.destroy)

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("vista")
        except Exception:
            pass
        st.configure("Section.TButton", anchor="w", font=("Segoe UI", 10, "bold"), padding=(6, 5))

    # ---------------- Onglet Cerveau ----------------
    def _tab_brain(self, parent):
        v = self.vars
        p = ttk.Frame(parent, padding=12); p.pack(fill="both", expand=True)
        v["llm_backend"] = tk.StringVar(value="copilot")
        labeled_row(p, "Backend", ttk.Combobox(p, textvariable=v["llm_backend"], state="readonly",
                                                values=["copilot", "claude", "fake"]))
        v["agent_mode"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Mode agent (Claude : outils web + code local)",
                        variable=v["agent_mode"]).pack(anchor="w", pady=2)
        v["copilot_account"] = tk.StringVar()
        labeled_row(p, "Compte Copilot", ttk.Entry(p, textvariable=v["copilot_account"]))
        v["copilot_headed"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Copilot : fenêtre Edge visible (sinon headless)",
                        variable=v["copilot_headed"]).pack(anchor="w", pady=2)

        ttk.Separator(p).pack(fill="x", pady=10)
        v["use_local_llm"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            p, text="Router l'agentique / le filtrage d'images par le LLM local",
            variable=v["use_local_llm"]).pack(anchor="w", pady=2)
        ttk.Label(p, foreground="#666",
                  text="(agnostique : vaut pour Copilot comme pour Claude — "
                       "se configure dans l'onglet « LLM local »)").pack(anchor="w")

        ttk.Separator(p).pack(fill="x", pady=10)
        v["enable_email"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Connecter les courriels (Microsoft Graph, LECTURE seule)",
                        variable=v["enable_email"]).pack(anchor="w", pady=2)
        ttk.Label(p, foreground="#666",
                  text="(identifiants demandés au 1er accès ; lister/lire la boîte "
                       "de réception — pas d'envoi pour l'instant)").pack(anchor="w")

    def _scrollable(self, parent, width=630):
        """Zone défilable verticalement → renvoie le frame interne à remplir."""
        canvas = tk.Canvas(parent, highlightthickness=0)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", width=width)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return inner

    # ---------------- Onglet LLM local (sections rétractables) ----------------
    def _tab_local(self, parent):
        v = self.vars
        root = self._scrollable(parent)

        # ===== Section : Transport & modèle =====
        sec = Collapsible(root, "Transport & modèle", expanded=True); sec.pack(fill="x", pady=4)
        p = sec.body
        v["local_llm_mode"] = tk.StringVar(value="none")
        modes = ttk.Frame(p); modes.pack(fill="x", pady=2)
        for val, txt in [("none", "Aucun"), ("python", "Python (in-process, GGUF)"),
                         ("api", "API locale (OpenAI-compat)")]:
            ttk.Radiobutton(modes, text=txt, value=val, variable=v["local_llm_mode"],
                            command=self._sync_local_mode).pack(side="left", padx=(0, 12))
        self.frm_py = ttk.Frame(p)
        gguf = [m["name"] for m in self.models["gguf"]]
        v["local_model"] = tk.StringVar(value=(gguf[0] if gguf else ""))
        self.cb_model = self._row_browse(self.frm_py, "LLM (GGUF)", v["local_model"], gguf)
        self.cb_model.bind("<<ComboboxSelected>>", lambda e: self._sync_mmproj())
        mmproj = [NONE_LABEL] + [m["name"] for m in self.models["mmproj"]]
        v["local_mmproj"] = tk.StringVar(value=NONE_LABEL)
        self.cb_mmproj = self._row_browse(self.frm_py, "Vision (mmproj)", v["local_mmproj"], mmproj)
        ttk.Label(self.frm_py, foreground="#666",
                  text="(liste = détectés dans models/llm/ ; « … » = pointer ailleurs)"
                  ).pack(anchor="w", pady=(2, 0))
        self.frm_api = ttk.Frame(p)
        v["local_api_base"] = tk.StringVar(value="http://localhost:8080/v1")
        labeled_row(self.frm_api, "URL", ttk.Entry(self.frm_api, textvariable=v["local_api_base"]))
        v["local_api_model"] = tk.StringVar()
        labeled_row(self.frm_api, "Modèle", ttk.Entry(self.frm_api, textvariable=v["local_api_model"]))
        v["local_api_key"] = tk.StringVar()
        labeled_row(self.frm_api, "Clé (option.)", ttk.Entry(self.frm_api, textvariable=v["local_api_key"]))
        v["local_api_multimodal"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.frm_api, text="Multimodal activé (le serveur sert un modèle VL)",
                        variable=v["local_api_multimodal"]).pack(anchor="w", pady=2)

        # ===== Section : Fonctions =====
        sec = Collapsible(root, "Fonctions occupées par le LLM local", expanded=True); sec.pack(fill="x", pady=4)
        p = sec.body
        ttk.Label(p, foreground="#666",
                  text="(couche entre toi et le gros LLM — coche ce qu'il prend en charge)"
                  ).pack(anchor="w", pady=(0, 4))
        v["local_fn_route"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(p, text="Routage agentique — décider quoi faire de ta demande",
                        variable=v["local_fn_route"]).pack(anchor="w", pady=1)
        v["local_fn_augment"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Préciser au gros LLM le format de réponse attendu",
                        variable=v["local_fn_augment"]).pack(anchor="w", pady=1)
        v["local_fn_interpret"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(p, text="Interpréter la réponse du gros LLM & décider l'action locale",
                        variable=v["local_fn_interpret"]).pack(anchor="w", pady=1)
        v["local_fn_ground"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Grounding — localiser des éléments d'interface (auto, vision)",
                        variable=v["local_fn_ground"]).pack(anchor="w", pady=1)
        v["local_fn_notes"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Prise de notes de réunion — écouter et synthétiser "
                        "(sans parler ; pense à couper la sortie audio, onglet Audio)",
                        variable=v["local_fn_notes"]).pack(anchor="w", pady=1)
        v["local_fn_app_help"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="Assistant sur outil — guide interactif (ouvre les menus, "
                        "explique ; suit une doc semi-formelle, réutilisable par outil)",
                        variable=v["local_fn_app_help"]).pack(anchor="w", pady=1)
        esc = ttk.Frame(p); esc.pack(fill="x", padx=(24, 0), pady=(0, 2))
        ttk.Label(esc, text="Escalade vers le gros LLM :").pack(side="left")
        v["local_assist_escalation"] = tk.StringVar(value="on_demand")
        for val, txt in [("never", "jamais"), ("on_demand", "si bloqué"), ("always", "toujours")]:
            ttk.Radiobutton(esc, text=txt, value=val,
                            variable=v["local_assist_escalation"]).pack(side="left", padx=(8, 0))

        # ===== Section : Confidentialité & validation =====
        sec = Collapsible(root, "Confidentialité & validation avant envoi", expanded=False)
        sec.pack(fill="x", pady=4)
        p = sec.body
        ttk.Label(p, text="Cran de confidentialité (niveau de caviardage attendu) :",
                  font=("Segoe UI", 9, "bold")).pack(anchor="w")
        v["confidentiality_level"] = tk.StringVar(value="off")
        for val, txt in [("off", "Aucun"),
                         ("rgpd", "RGPD — données personnelles (noms, coordonnées, IDs)"),
                         ("sante", "Santé / secret — + données médicales (caviardage agressif)")]:
            ttk.Radiobutton(p, text=txt, value=val, variable=v["confidentiality_level"]).pack(anchor="w")
        ttk.Separator(p).pack(fill="x", pady=6)
        ttk.Label(p, text="Images (exclusif) :").pack(anchor="w")
        v["local_image_privacy"] = tk.StringVar(value="off")
        for val, txt in [("off", "Aucun masquage (image envoyée telle quelle)"),
                         ("describe", "Ne rien envoyer : remplacer par sa description (vision)"),
                         ("redact", "Caviarder les zones sensibles (vision)")]:
            ttk.Radiobutton(p, text=txt, value=val, variable=v["local_image_privacy"]).pack(anchor="w")
        v["local_image_annotate"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(p, text="+ Annoter les champs d'intérêt (additif, vision)",
                        variable=v["local_image_annotate"]).pack(anchor="w", pady=(2, 6))
        ttk.Label(p, text="Documents (Word/PDF/Excel/PPT) :").pack(anchor="w")
        v["local_doc_privacy"] = tk.StringVar(value="off")
        for val, txt in [("off", "Aucun traitement (document envoyé tel quel)"),
                         ("introspect", "N'envoyer qu'un résumé (introspection)"),
                         ("anonymize", "Envoyer le texte anonymisé")]:
            ttk.Radiobutton(p, text=txt, value=val, variable=v["local_doc_privacy"]).pack(anchor="w")
        v["require_send_validation"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(p, text="Exiger ma VALIDATION avant tout envoi (audit + édition manuelle)",
                        variable=v["require_send_validation"]).pack(anchor="w", pady=(6, 0))

        # ===== Section : System prompt =====
        sec = Collapsible(root, "System prompt du LLM local", expanded=False); sec.pack(fill="x", pady=4)
        p = sec.body
        head = ttk.Frame(p); head.pack(fill="x")
        ttk.Label(head, text="(généré selon les cases — personnalisable)",
                  foreground="#666").pack(side="left")
        ttk.Button(head, text="↻ Régénérer depuis les cases",
                   command=self._regen_sysprompt).pack(side="right")
        self.sysprompt = tk.Text(p, height=10, wrap="word", font=("Consolas", 9))
        self.sysprompt.pack(fill="x", pady=(4, 0))

        self._sync_local_mode(); self._sync_mmproj()

    def _current_flags(self) -> dict:
        v = self.vars
        return {k: v[k].get() for k in (
            "local_fn_route", "local_fn_augment", "local_fn_interpret",
            "local_fn_ground", "local_fn_notes", "local_fn_app_help",
            "local_image_privacy", "local_image_annotate",
            "local_doc_privacy", "confidentiality_level")
            if k in v}

    def _regen_sysprompt(self):
        self.sysprompt.delete("1.0", "end")
        self.sysprompt.insert("1.0", local_llm.build_system_prompt(self._current_flags()))

    def _sync_local_mode(self):
        mode = self.vars["local_llm_mode"].get()
        self.frm_py.pack_forget(); self.frm_api.pack_forget()
        if mode == "python":
            self.frm_py.pack(fill="x", pady=6)
        elif mode == "api":
            self.frm_api.pack(fill="x", pady=6)

    # ---------------- Onglet Audio ----------------
    def _tab_audio(self, parent):
        v = self.vars
        canvas = tk.Canvas(parent, highlightthickness=0)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw", width=620)
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        sec = Collapsible(inner, "Reconnaissance vocale (STT)", expanded=True)
        sec.pack(fill="x", pady=4)
        wh = [m["name"] for m in self.models["whisper"]]
        v["whisper"] = tk.StringVar(value=(wh[0] if wh else ""))
        labeled_row(sec.body, "Modèle Whisper", ttk.Combobox(
            sec.body, textvariable=v["whisper"], state="readonly", values=wh or ["(aucun)"]))
        v["streaming_stt"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(sec.body, text="Transcription incrémentale (streaming)",
                        variable=v["streaming_stt"]).pack(anchor="w", pady=2)

        sec = Collapsible(inner, "Synthèse vocale (TTS)", expanded=True)
        sec.pack(fill="x", pady=4)
        v["tts_engine"] = tk.StringVar(value="kokoro")
        cb = ttk.Combobox(sec.body, textvariable=v["tts_engine"], state="readonly",
                          values=["kokoro", "piper", "xtts"])
        cb.bind("<<ComboboxSelected>>", lambda e: self._sync_tts())
        labeled_row(sec.body, "Moteur", cb)
        self.frm_kokoro = ttk.Frame(sec.body)
        v["kokoro_voice"] = tk.StringVar(value="ff_siwis")
        labeled_row(self.frm_kokoro, "Voix Kokoro", ttk.Combobox(
            self.frm_kokoro, textvariable=v["kokoro_voice"], state="readonly",
            values=[m["name"] for m in self.models["kokoro"]]))
        self.frm_piper = ttk.Frame(sec.body)
        pv = [m["path"] for m in self.models["piper"]]
        v["piper_voice"] = tk.StringVar(value=(pv[0] if pv else ""))
        labeled_row(self.frm_piper, "Voix Piper", ttk.Combobox(
            self.frm_piper, textvariable=v["piper_voice"], state="readonly", values=pv or ["(aucune)"]))
        self._sync_tts()
        v["tts_silent"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(sec.body, text="Sortie audio COUPÉE — réponses à l'écran seulement "
                        "(réunion / prise de notes silencieuse)",
                        variable=v["tts_silent"]).pack(anchor="w", pady=(6, 0))

        # ===== Périphériques audio (modifiables à chaud, onglet Session) =====
        sec = Collapsible(inner, "Périphériques audio", expanded=False)
        sec.pack(fill="x", pady=4)
        ins, outs = self._audio_devices()
        v["input_device"] = tk.StringVar(value="(défaut système)")
        labeled_row(sec.body, "Micro (entrée)", ttk.Combobox(
            sec.body, textvariable=v["input_device"], state="readonly",
            values=["(défaut système)"] + ins))
        v["output_device"] = tk.StringVar(value="(défaut système)")
        labeled_row(sec.body, "Sortie (haut-parleurs)", ttk.Combobox(
            sec.body, textvariable=v["output_device"], state="readonly",
            values=["(défaut système)"] + outs))
        ttk.Label(sec.body, foreground="#666",
                  text="(applicables à chaud pendant une session : bouton dans l'onglet Session)"
                  ).pack(anchor="w", pady=(2, 0))

        sec = Collapsible(inner, "Écoute & barge-in", expanded=False)
        sec.pack(fill="x", pady=4)
        v["use_speaker_gate"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(sec.body, text="Filtrage écho / vérification locuteur (SpeakerGate)",
                        variable=v["use_speaker_gate"]).pack(anchor="w", pady=2)
        rowref = ttk.Frame(sec.body); rowref.pack(fill="x", pady=3)
        ttk.Label(rowref, text="Réf. voix utilisateur", width=20).pack(side="left")
        v["user_ref"] = tk.StringVar()
        ttk.Entry(rowref, textvariable=v["user_ref"]).pack(side="left", fill="x", expand=True)
        ttk.Button(rowref, text="…", width=3, command=lambda: self._browse(v["user_ref"])).pack(side="left", padx=4)
        v["silence_ms"] = tk.IntVar(value=900)
        labeled_row(sec.body, "Silence fin phrase (ms)",
                    ttk.Spinbox(sec.body, from_=300, to=3000, increment=100, textvariable=v["silence_ms"]))
        v["min_speech_ms"] = tk.IntVar(value=1500)
        labeled_row(sec.body, "Parole minimale (ms)",
                    ttk.Spinbox(sec.body, from_=200, to=4000, increment=100, textvariable=v["min_speech_ms"]))

        sec = Collapsible(inner, "Divers", expanded=False)
        sec.pack(fill="x", pady=4)
        v["announce_synthetic_voice"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(sec.body, text="Annoncer « voix synthétique » au démarrage",
                        variable=v["announce_synthetic_voice"]).pack(anchor="w", pady=2)
        v["audio_cues"] = tk.BooleanVar(value=True)
        ttk.Checkbutton(sec.body, text="Bips de transition", variable=v["audio_cues"]).pack(anchor="w", pady=2)

    def _sync_tts(self):
        eng = self.vars["tts_engine"].get()
        self.frm_kokoro.pack_forget(); self.frm_piper.pack_forget()
        if eng == "kokoro":
            self.frm_kokoro.pack(fill="x")
        elif eng == "piper":
            self.frm_piper.pack(fill="x")

    def _audio_devices(self):
        try:
            import sounddevice as sd
            devs = sd.query_devices()
        except Exception:
            return [], []
        ins, outs = [], []
        for i, d in enumerate(devs):
            label = f"{i}: {d['name']}"
            if d.get("max_input_channels", 0) > 0:
                ins.append(label)
            if d.get("max_output_channels", 0) > 0:
                outs.append(label)
        return ins, outs

    @staticmethod
    def _dev_index(label):
        if not label or label.startswith("("):
            return None
        try:
            return int(label.split(":", 1)[0])
        except Exception:
            return None

    def _browse(self, var):
        p = filedialog.askopenfilename()
        if p:
            var.set(p)

    def _row_browse(self, parent, label, var, values):
        """Ligne : combobox (valeurs détectées) éditable + bouton Parcourir.
        Retourne le combobox (pour binder, ex. filtrage mmproj)."""
        row = ttk.Frame(parent); row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=20).pack(side="left")
        cb = ttk.Combobox(row, textvariable=var, values=values or [""])
        cb.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="…", width=3,
                   command=lambda: self._browse_gguf(var)).pack(side="left", padx=4)
        return cb

    def _sync_mmproj(self):
        """Le menu mmproj ne propose que les mmproj compatibles du modèle choisi."""
        chosen = self.vars["local_model"].get()
        compat = []
        for m in self.models["gguf"]:
            if m["name"] == chosen:
                compat = m.get("mmproj", [])
                break
        self.cb_mmproj["values"] = [NONE_LABEL] + compat
        if self.vars["local_mmproj"].get() not in ([NONE_LABEL] + compat):
            self.vars["local_mmproj"].set(NONE_LABEL)

    def _browse_gguf(self, var):
        p = filedialog.askopenfilename(filetypes=[("GGUF", "*.gguf"), ("Tous", "*.*")])
        if p:
            var.set(p)

    # ---------------- Onglet Session ----------------
    def _tab_session(self, parent):
        top = ttk.Frame(parent, padding=6); top.pack(fill="x")
        self.status = tk.StringVar(value="⏹  Agent arrêté")
        ttk.Label(top, textvariable=self.status, font=("Segoe UI", 10, "bold")).pack(side="left")
        btns = ttk.Frame(parent, padding=(6, 0)); btns.pack(fill="x")
        self.btn_mute = ttk.Button(btns, text="🔇 Mute", command=self._toggle_mute, state="disabled")
        self.btn_mute.pack(side="left", padx=2)
        self.btn_shot = ttk.Button(btns, text="📷 Plein écran", command=lambda: self._shot(False), state="disabled")
        self.btn_shot.pack(side="left", padx=2)
        self.btn_region = ttk.Button(btns, text="🔲 Région", command=lambda: self._shot(True), state="disabled")
        self.btn_region.pack(side="left", padx=2)
        self.btn_files = ttk.Button(btns, text="📎 Fichiers", command=self._files, state="disabled")
        self.btn_files.pack(side="left", padx=2)
        self.btn_dev = ttk.Button(btns, text="🎧 Appliquer périphériques",
                                  command=self._apply_devices, state="disabled")
        self.btn_dev.pack(side="left", padx=8)
        self.log = tk.Text(parent, height=20, wrap="word", state="disabled",
                           font=("Consolas", 9), bg="#101216", fg="#d6d6d6")
        self.log.pack(fill="both", expand=True, padx=6, pady=6)

    # ---------------- Config load/save ----------------
    def _load_config(self):
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        for key, var in self.vars.items():
            if key in data and data[key] is not None:
                try:
                    var.set(data[key])
                except Exception:
                    pass
        if data.get("local_mmproj") in (None, "", "null"):
            self.vars["local_mmproj"].set(NONE_LABEL)
        # System prompt : valeur sauvée si présente, sinon auto-généré des cases.
        if data.get("local_system_prompt"):
            self.sysprompt.insert("1.0", data["local_system_prompt"])
        else:
            self._regen_sysprompt()
        self._sync_local_mode(); self._sync_tts()

    def _collect(self) -> dict:
        v = self.vars
        d = {
            "llm_backend": v["llm_backend"].get(),
            "agent_mode": v["agent_mode"].get(),
            "copilot_account": v["copilot_account"].get() or None,
            "copilot_headed": v["copilot_headed"].get(),
            "use_local_llm": v["use_local_llm"].get(),
            "enable_email": v["enable_email"].get(),
            "local_llm_mode": v["local_llm_mode"].get(),
            "local_fn_route": v["local_fn_route"].get(),
            "local_fn_augment": v["local_fn_augment"].get(),
            "local_fn_interpret": v["local_fn_interpret"].get(),
            "local_fn_ground": v["local_fn_ground"].get(),
            "local_fn_notes": v["local_fn_notes"].get(),
            "local_fn_app_help": v["local_fn_app_help"].get(),
            "local_assist_escalation": v["local_assist_escalation"].get(),
            "local_image_privacy": v["local_image_privacy"].get(),
            "local_image_annotate": v["local_image_annotate"].get(),
            "local_doc_privacy": v["local_doc_privacy"].get(),
            "confidentiality_level": v["confidentiality_level"].get(),
            "require_send_validation": v["require_send_validation"].get(),
            "local_system_prompt": self.sysprompt.get("1.0", "end").strip() or None,
            "streaming_stt": v["streaming_stt"].get(),
            "tts_engine": v["tts_engine"].get(),
            "kokoro_voice": v["kokoro_voice"].get(),
            "tts_silent": v["tts_silent"].get(),
            "input_device": self._dev_index(v["input_device"].get()),
            "output_device": self._dev_index(v["output_device"].get()),
            "use_speaker_gate": v["use_speaker_gate"].get(),
            "user_ref": v["user_ref"].get() or None,
            "silence_ms": int(v["silence_ms"].get()),
            "min_speech_ms": int(v["min_speech_ms"].get()),
            "announce_synthetic_voice": v["announce_synthetic_voice"].get(),
            "audio_cues": v["audio_cues"].get(),
        }
        wh = v["whisper"].get()
        if wh and not wh.startswith("("):
            d["whisper_path"] = str(ROOT / "models" / wh)
        if v["tts_engine"].get() == "piper" and v["piper_voice"].get():
            d["piper_voice"] = v["piper_voice"].get()
        mode = v["local_llm_mode"].get()
        if mode == "python":
            d["local_model"] = self._resolve_pick(v["local_model"].get(), self.models["gguf"])
            mm = v["local_mmproj"].get()
            if mm and mm != NONE_LABEL:
                d["local_mmproj"] = self._resolve_pick(mm, self.models["mmproj"])
        elif mode == "api":
            d["local_api_base"] = v["local_api_base"].get() or None
            d["local_api_model"] = v["local_api_model"].get() or None
            d["local_api_key"] = v["local_api_key"].get() or None
            d["local_api_multimodal"] = v["local_api_multimodal"].get()
        return d

    # ---------------- Cohérence : ne jamais laisser croire à une protection absente ----------------
    def _vision_available(self) -> bool:
        """Le LLM local a-t-il une capacité VISION réelle ?"""
        mode = self.vars["local_llm_mode"].get()
        if mode == "python":
            return self.vars["local_mmproj"].get() not in ("", NONE_LABEL)
        if mode == "api":
            return bool(self.vars["local_api_multimodal"].get())
        return False

    def _coherence_warnings(self) -> list:
        """Vérifie la cohérence ET applique le FAIL-SAFE : si une protection de
        confidentialité exige la vision mais qu'elle est indisponible, on n'ignore
        pas la protection — on ACTIVE la validation/audit manuel avant envoi."""
        v = self.vars
        w = []
        if v["use_local_llm"].get() and v["local_llm_mode"].get() == "none":
            w.append("« Router par le LLM local » est coché, mais aucun LLM local "
                     "n'est configuré (mode Aucun) → les fonctions locales ne "
                     "tourneront pas.")
        need_vision = []
        if v["local_image_privacy"].get() in ("describe", "redact"):
            need_vision.append(f"confidentialité des images ({v['local_image_privacy'].get()})")
        if v["local_image_annotate"].get():
            need_vision.append("annotation d'images")
        if v["local_fn_ground"].get():
            need_vision.append("grounding (localisation)")
        if need_vision and not self._vision_available():
            # FAIL-SAFE : la vision manque → l'audit humain avant envoi sera FORCÉ
            # au runtime (uniquement dans ce cas). On ne mute PAS la préférence de
            # l'utilisateur : si la vision redevient dispo, le forçage disparaît.
            w.append("⚠️ « " + ", ".join(need_vision) + " » exige la VISION, "
                     "indisponible sur ce modèle local (pas de mmproj / multimodal "
                     "non déclaré).\n→ FAIL-SAFE : la VALIDATION manuelle avant envoi "
                     "sera FORCÉE au démarrage (uniquement tant que la vision manque). "
                     "Tu pourras caviarder / annoter toi-même — rien ne part sans "
                     "ton contrôle.")
        return w

    @staticmethod
    def _resolve_pick(value, detected):
        """Un choix peut être un chemin absolu (Parcourir) ou un nom détecté."""
        if value and Path(value).is_file():
            return value
        for m in detected:
            if m["name"] == value:
                return m["path"]
        return value or None

    def _save_config(self):
        CONFIG_PATH.write_text(json.dumps(self._collect(), indent=2, ensure_ascii=False),
                               encoding="utf-8")
        self._append(f"⚙️  Config enregistrée → {CONFIG_PATH.name}")
        for w in self._coherence_warnings():
            self._append("⚠️  " + w.replace("\n", " "))

    # ---------------- Lancement / runtime ----------------
    def _launch(self):
        if self.agent is not None:
            self._append("Agent déjà démarré.")
            return
        # Cohérence : bloquer si une protection de confidentialité est demandée
        # mais impossible (vision absente) → jamais de faux sentiment de sécurité.
        warns = self._coherence_warnings()
        if warns:
            msg = "\n\n".join(warns) + "\n\nDémarrer quand même ?"
            if not messagebox.askokcancel("Avertissement de cohérence", msg, icon="warning"):
                return
        self._save_config()
        h = QueueLogHandler(self.log_q)
        h.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))
        logging.getLogger("voice_agent").addHandler(h)
        logging.getLogger("copilot_playwright").addHandler(h)
        self.status.set("⏳  Démarrage…")
        threading.Thread(target=self._start_agent, daemon=True).start()

    def _start_agent(self):
        try:
            import voice_agent as va
            cfg = va.Config(**va._load_config_file(str(CONFIG_PATH)))
            self.agent = va.VoiceAgent(cfg)
            for b in (self.btn_mute, self.btn_shot, self.btn_region, self.btn_files, self.btn_dev):
                b.config(state="normal")
            self.status.set("🟢  À l'écoute")
            self.agent.run()
        except Exception as e:
            self._append(f"❌ Erreur : {e}")
            self.status.set("⏹  Arrêté (erreur)")

    def _toggle_mute(self):
        if self.agent and self.agent.mic:
            if self.agent.mic.is_muted():
                self.agent.mic.unmute(); self.btn_mute.config(text="🔇 Mute")
            else:
                self.agent.mic.mute(); self.btn_mute.config(text="🎙️ Réactiver")

    def _shot(self, region):
        if self.agent:
            threading.Thread(target=lambda: self.agent._capture_screen(region), daemon=True).start()

    def _files(self):
        if self.agent:
            threading.Thread(target=self.agent._pick_and_queue_files, daemon=True).start()

    # ---------------- Hooks pilotés par l'assistant de config (LLM local) ----------------
    def assist_open_tab(self, name: str):
        """Ouvre un onglet (open_tab). Tolérant à la casse / libellé approché."""
        for k, frame in self._tabs.items():
            if name.lower() in k.lower():
                self._nb.select(frame)
                self._append(f"🧭 Ouverture de l'onglet « {k} »")
                return True
        return False

    def assist_highlight(self, field_id: str):
        """Amène l'utilisateur sur le champ : ouvre l'onglet qui le contient
        (routage via le schéma d'aide). Surlignage fin = raffinement ultérieur."""
        for topic in config_help.CONFIG_HELP.values():
            if field_id in topic.get("fields", []):
                self.assist_open_tab(topic["tab"])
                self._append(f"👉 Champ « {field_id} » (onglet {topic['tab']})")
                return True
        return False

    def assist_set(self, field_id: str, value):
        """Applique un réglage À L'ÉCRAN (apply_set) via le registre self.vars."""
        var = self.vars.get(field_id)
        if var is None:
            self._append(f"⚠️ Champ inconnu : {field_id}")
            return False
        try:
            cur = var.get()
            if isinstance(cur, bool):
                value = str(value).lower() in ("1", "true", "vrai", "oui", "on")
            var.set(value)
            self._append(f"✅ {field_id} = {var.get()}")
            return True
        except Exception as e:
            self._append(f"⚠️ {field_id} : {e}")
            return False

    def _apply_devices(self):
        """Bascule micro + sortie À CHAUD sur les périphériques choisis (onglet Audio)."""
        if not self.agent:
            return
        out_i = self._dev_index(self.vars["output_device"].get())
        self.agent.cfg.output_device = out_i        # la sortie lit cfg à chaque lecture → à chaud
        in_i = self._dev_index(self.vars["input_device"].get())
        if self.agent.mic:
            self.agent.mic.set_device(in_i)          # relance le flux micro
        self._append(f"🎧 Périphériques appliqués (entrée={in_i}, sortie={out_i}).")

    def _drain_log(self):
        try:
            while True:
                self._append(self.log_q.get_nowait())
        except queue.Empty:
            pass
        self.after(120, self._drain_log)

    def _append(self, text):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")


def main():
    root = tk.Tk()
    root.title("VocalAgent")
    root.geometry("700x660")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
