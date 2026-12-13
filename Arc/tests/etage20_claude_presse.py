#!/usr/bin/env python3
"""
Acceptation du CANAL CLAUDE — étage 20. Aucun micro, aucun modèle, aucun réseau.

Claude était le seul cerveau à ne pas savoir recevoir de pièce jointe. Ce
n'était pas un manque de confort : le presse-papier partant désormais en
fichier, `_remettre_pieces_jointes` n'avait pour lui que deux issues, mauvaises
toutes les deux.

  • En mode agentique, il recevait le CHEMIN. Claude rouvrait alors sur le
    poste un fichier que l'application venait de filtrer — le caviardage était
    contourné par la voie la plus banale qui soit, et le préambule qui dit
    « n'ouvre pas les fichiers d'origine » se contredisait dans le même
    message.

  • Hors mode agentique, il recevait « [1 fichier n'a pas pu être transmis] ».
    Le contenu était PERDU, alors que collé dans le message il arrivait très
    bien. C'est la régression qu'avait introduite le passage au dépôt de
    fichier, et elle était silencieuse : rien ne le disait à l'utilisateur.

Les blocs de contenu règlent les deux : ce qui part, c'est le contenu déjà
filtré, et il part avec ou sans mode agentique. Mesuré en session réelle le
7 août 2026 — PNG lu (« CODE SECRET 8842 »), PDF lu (« REF 7719 »), et le tour
suivant ne remporte pas la pièce précédente.

Le second volet fige la PROFONDEUR DE RÉFLEXION. En conversation vocale elle
ne se paie pas en jetons mais en silence : entre la fin de la question et la
première syllabe, personne ne parle. C'est pourquoi elle est réglable plutôt
que figée — et pourquoi « auto » ne passe RIEN au SDK, afin que le défaut du
CLI reste le défaut.

    python tests/etage20_claude_presse.py
"""

import inspect
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice_agent as va
import voice_agent_gui as vag

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu!r}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


def cerveau(agent_mode=False, effort="auto", thinking="auto"):
    """Un ClaudeLLM SANS client SDK : on éprouve le canal, pas le réseau."""
    o = va.ClaudeLLM.__new__(va.ClaudeLLM)
    o._fichiers = []
    o._fichiers_lock = threading.Lock()
    o.agent_mode = agent_mode
    o.effort = effort
    o.thinking = thinking
    return o


TMP = Path(tempfile.mkdtemp(prefix="etage20-"))


def fichier(nom, contenu=b"", texte=None):
    p = TMP / nom
    if texte is not None:
        p.write_text(texte, encoding="utf-8")
    else:
        p.write_bytes(contenu)
    return str(p)


# ----------------------------------------------------------------------------
print("— Claude est branché sur le canal des pièces jointes —")
cas("`queue_files` existe sur ClaudeLLM",
    hasattr(va.ClaudeLLM, "queue_files"),
    detail="sans elle, _remettre_pieces_jointes ne prend pas la bonne voie")

src = inspect.getsource(va.VoiceAgent._remettre_pieces_jointes)
cas("… et c'est bien ce que teste _remettre_pieces_jointes",
    'hasattr(self.llm, "queue_files")' in src)
cas("… ainsi que _peut_lire_un_fichier",
    'hasattr(self.llm, "queue_files")'
    in inspect.getsource(va.VoiceAgent._peut_lire_un_fichier))

# ----------------------------------------------------------------------------
print("\n— Chaque type de pièce part sous la forme que Claude sait lire —")
c = cerveau()
c.queue_files([fichier("capture.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40)])
b = c._blocs_fichiers()
egal("une image devient un bloc image", b[0]["type"], "image")
egal("… en base64", b[0]["source"]["type"], "base64")
egal("… avec son type MIME", b[0]["source"]["media_type"], "image/png")

c.queue_files([fichier("dossier.pdf", b"%PDF-1.4\n" + b"0" * 40)])
b = c._blocs_fichiers()
egal("un PDF devient un bloc document", b[0]["type"], "document")
egal("… en application/pdf", b[0]["source"]["media_type"], "application/pdf")

c.queue_files([fichier("presse-papier.txt", texte="dossier 4471")])
b = c._blocs_fichiers()
egal("le presse-papier texte devient un bloc texte", b[0]["type"], "text")
cas("… avec son contenu", "dossier 4471" in b[0]["text"])
cas("… et son nom, pour qu'on sache ce qu'on lit",
    "presse-papier.txt" in b[0]["text"])

# ----------------------------------------------------------------------------
print("\n— Ce qui ne peut pas être transmis est DIT, jamais maquillé —")
c = cerveau(agent_mode=False)
c.queue_files([fichier("machin.bin", b"\xff\xfe\x00\x01binaire")])
b = c._blocs_fichiers()
egal("un binaire inconnu hors mode agentique reste un texte", b[0]["type"], "text")
cas("… qui annonce l'échec", "non transmissible" in b[0]["text"])
cas("… sans laisser fuiter le chemin du poste",
    str(TMP) not in b[0]["text"],
    detail="un chemin absolu désigne l'arborescence de l'utilisateur")

c = cerveau(agent_mode=True)
c.queue_files([fichier("machin2.bin", b"\xff\xfe\x00\x01binaire")])
b = c._blocs_fichiers()
cas("en mode agentique, le chemin reste un vrai recours",
    "machin2.bin" in b[0]["text"] and "outil de lecture" in b[0]["text"])

c = cerveau()
c.queue_files([str(TMP / "jamais-existe.txt")])
b = c._blocs_fichiers()
cas("un fichier disparu ne fait pas tomber le tour",
    len(b) == 1 and "illisible" in b[0]["text"])

gros = fichier("gros.txt", texte="x" * (va.ClaudeLLM.TAILLE_JOINTE_MAX + 10))
c.queue_files([gros])
b = c._blocs_fichiers()
cas("au-delà de la taille limite, on prévient au lieu d'étouffer l'envoi",
    "trop lourde" in b[0]["text"])

long_texte = fichier("long.txt", texte="a" * (va.ClaudeLLM.TEXTE_JOINT_MAX + 500))
c.queue_files([long_texte])
b = c._blocs_fichiers()
cas("un texte très long est tronqué, et la troncature est signalée",
    "…tronqué…" in b[0]["text"])

# ----------------------------------------------------------------------------
print("\n— La file ne repart jamais deux fois —")
c = cerveau()
c.queue_files([fichier("a.txt", texte="A")])
c._blocs_fichiers()
egal("elle est vidée par le prélèvement", c._fichiers, [])
egal("… et le tour suivant ne remporte rien", c._blocs_fichiers(), [])

egal("sans pièce, la demande reste une chaîne — chemin nominal inchangé",
     type(c._demande("bonjour")).__name__, "str")
c.queue_files([fichier("b.txt", texte="B")])
d = c._demande("regarde")
egal("avec pièce, c'est un flux de messages", type(d).__name__, "async_generator")

src = inspect.getsource(va.ClaudeLLM._demande)
cas("le texte de l'utilisateur passe EN PREMIER dans le message",
    src.index('"text": user_text') < src.index("+ blocs"),
    detail="la demande d'abord, la matière ensuite")
cas("l'envoi passe par _demande",
    "self._demande(user_text)" in inspect.getsource(va.ClaudeLLM._produce))

# ----------------------------------------------------------------------------
print("\n— Profondeur de réflexion : réglable, et « auto » ne décide rien —")
egal("effort par défaut", va.Config().claude_effort, "auto")
egal("étendue par défaut", va.Config().claude_thinking, "auto")
egal("« auto » ne passe RIEN au SDK", cerveau()._reglages_reflexion(), {})
egal("un effort choisi est transmis tel quel",
     cerveau(effort="xhigh")._reglages_reflexion(), {"effort": "xhigh"})
egal("« adaptive » prend la forme attendue par le SDK",
     cerveau(thinking="adaptive")._reglages_reflexion(),
     {"thinking": {"type": "adaptive"}})
egal("« disabled » aussi",
     cerveau(thinking="disabled")._reglages_reflexion(),
     {"thinking": {"type": "disabled"}})
egal("une valeur inconnue retombe sur le défaut du CLI, sans planter",
     cerveau(effort="turbo", thinking="beaucoup")._reglages_reflexion(), {})

src = inspect.getsource(va.ClaudeLLM._setup)
egal("les trois configurations du SDK reçoivent le réglage",
     src.count("**reflexion"), 3,
     )
cas("le réglage est calculé une fois, avant elles",
    src.index("reflexion = self._reglages_reflexion()") < src.index("**reflexion"))

for champ in ("effort", "thinking"):
    cas(f"ClaudeLLM accepte « {champ} » à la construction",
        champ in inspect.signature(va.ClaudeLLM.__init__).parameters)

src = inspect.getsource(va.VoiceAgent.reconnect_llm)
for champ in ("claude_effort", "claude_thinking"):
    cas(f"la reconnexion à chaud réapplique « {champ} »", champ in src)

# ----------------------------------------------------------------------------
print("\n— L'interface règle et retient —")
for champ in ("claude_effort", "claude_thinking"):
    cas(f"« {champ} » est un champ de l'interface",
        champ in vag.CHAMPS_INTERFACE)
    cas(f"… et existe bien sur la configuration", hasattr(va.Config(), champ))
src = inspect.getsource(vag.VoiceAgentGUI._gather_cfg)
for champ in ("claude_effort", "claude_thinking"):
    cas(f"… et « {champ} » est relu au moment d'appliquer", champ in src)

# ----------------------------------------------------------------------------
print()
print("=" * 72)
if _echecs:
    print(f"SELF-TEST : {len(_echecs)} échec(s)")
    for e in _echecs:
        print("   ✗", e)
    sys.exit(1)
print("SELF-TEST : tous les critères passent")
print("=" * 72)
