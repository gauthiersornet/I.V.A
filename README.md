<p align="center">
  <img src="docs/logo/iva-logo.svg" width="140" alt="I.V.A.">
</p>

<h1 align="center">I.V.A.</h1>

<p align="center"><strong>Intelligence Vocale Agentique</strong></p>

<p align="center">
  Un assistant vocal agentique qui tourne <strong>sur le poste</strong>,<br>
  et qui dit ce qu'il ne voit pas.
</p>

<p align="center">
  <a href="LICENSE"><img alt="Licence" src="https://img.shields.io/badge/licence-BUSL--1.1-1C2027"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-2F6F8F">
  <img alt="Bancs" src="https://img.shields.io/badge/bancs-3241%20verts-2E7D5B">
</p>

---

## Ce que c'est

On parle, il écoute, il agit sur le poste, il répond à voix haute. Entre les
deux : une **porte** qui décide de ce qui est permis, et un **sas** qui filtre
ce qui remonte au modèle. Le tout marche avec un modèle distant, un Copilot
d'entreprise, ou un modèle local — au choix, sans changer une ligne.

Il a été écrit pour un poste **hospitalier**, ce qui explique presque toutes
ses décisions de conception : sur un tel poste, un presse-papier contient un
nom de patient, un titre de fenêtre aussi, et « envoyer ça à un modèle » n'est
jamais anodin.

**Trois idées portent le reste :**

- **Un mod ne s'installe pas, il se dépose.** On copie un dossier dans
  `MCP/` ou `AIConnector/`, il apparaît dans l'interface. Le manifeste est lu
  *sans rien importer* : compatibilité, dépendances et droits se jugent avant
  d'exécuter la moindre ligne.
- **Le corps ne connaît aucun connecteur par son nom.** Ce qu'un mod sait de
  lui-même — ses droits, ses réglages, et jusqu'à ce qu'on ne verra pas de lui
  — est déclaré dans son `manifeste.json`. Le corps ne fait que le lire.
- **Un journal qui promet plus qu'il ne voit est pire que pas de journal.**
  Chaque session écrit en tête ce qu'elle *ne peut pas* observer. Un connecteur
  qui ne déclare aucun angle mort se voit imprimer qu'il n'en a déclaré aucun :
  le silence ne se lit jamais comme une garantie.

---

## Démarrer

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r core/requirements.txt
.\venv\Scripts\python.exe -m playwright install msedge   # si connecteur Copilot
.\venv\Scripts\python.exe -m core.ui.fenetre
```

**Rien n'est indispensable.** Sans un seul mod installé, l'application reste
utilisable : on parle, on copie, on embarque, on relit. Ce qui manque **grise**
le moteur concerné *avec son motif* — jamais un plantage, jamais un silence.

Aucun fichier de configuration à écrire : au premier lancement, l'application
part sur ses défauts. On choisit son cerveau dans l'onglet *Agentique*, on fait
**💾 Enregistrer**, et le `config.json` se crée.

Pour comprendre un démarrage qui ne donne pas ce qu'on attend :

```powershell
.\venv\Scripts\python.exe -m core.ui.fenetre --montrer-config
```

Il imprime l'arbre réellement composé — chaque mod, son état, et **pourquoi**
il est grisé. C'est le même montage que l'application, pas un montage parallèle.

📦 Les **modèles** (Whisper, Kokoro, pyannote, …) ne sont pas dans le dépôt.
Où les récupérer : [`models/README.md`](models/README.md).

---

## L'architecture en un écran

```
core/                le CORPS — l'application moins les mods
  ui/                  la fenêtre, le rendu, les tables
  voix/                micro, VAD, transcription, synthèse, barge-in, diarisation
  porte/               ce qui est permis, et qui le décide
  sas/                 ce qui remonte au modèle, et ce qu'on en retire
  orchestrateur.py     le tour de parole
  registre.py          découvrir, charger, activer, isoler les mods

AIConnector/         les CERVEAUX — un seul parle à la fois
  claude/              Claude par le Claude Agent SDK
  copilot/             Copilot M365, piloté dans une console Edge
  local/               GGUF servi par llama.cpp, dans le processus

MCP/                 les SERVICES — outils exposés au modèle
  poste/               presse-papier, frappe, capture, coffre
  navigateur/          ouvrir, lire, cliquer
  courriel/            lire, chercher, rédiger
```

Le détail, avec le raisonnement derrière chaque frontière :
[`docs/architecture_modulaire.md`](docs/architecture_modulaire.md).

---

## Les bancs

Ils ne testent pas des fonctions : ils **éprouvent des tensions**, et chaque
critère porte la phrase qui dit son enjeu.

```powershell
# Le tour complet — compter une dizaine de minutes
Get-ChildItem tests\etape*.py | ForEach-Object { & .\venv\Scripts\python.exe $_.FullName }

# Un domaine seulement
.\venv\Scripts\python.exe tests\lots.py reco

# La liste des lots
.\venv\Scripts\python.exe tests\lots.py
```

**4485 critères.** Un seul banc ne passe pas sur un poste neuf —
`etape6_local`, qui exige `llama-cpp-python` : le cerveau local n'est pas une
dépendance que l'installation pose en silence, et le banc le dit plutôt que de
se taire.

---

## Licence — à lire avant d'intégrer

**I.V.A. n'est pas open source au sens de l'OSI. Il est *source-available*.**
Le code est lisible, modifiable et redistribuable, mais son usage en production
est restreint — voir [`LICENSE`](LICENSE).

| Vous êtes… | |
|---|---|
| Un **établissement de santé**, pour votre propre fonctionnement | ✅ Usage libre et gratuit |
| Un particulier, un chercheur, un enseignant | ✅ Usage libre |
| Une **ESN**, un intégrateur, un éditeur | 🔴 Licence commerciale requise |

Le 2030-08-24, cette version bascule automatiquement sous **AGPL-3.0**. La
bascule vaut version par version.

Pour une licence commerciale, un partenariat ou une intégration :
**gauthier.sornet@gmail.com**

⚠️ Deux dépendances de synthèse vocale sont sous **GPL-3.0** et volontairement
absentes de `core/requirements.txt` ; les poids **XTTS-v2** sont non
commerciaux. Le paquet exécutable qu'un établissement construit avec
`IVA.spec` pour ses propres postes embarque `espeak-ng` (le français de
Kokoro en dépend) : il est fait pour rester dans l'établissement. Ce qui est
permis et ce qui ne l'est pas :
[`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).

---

## Contribuer

Les contributions passent par un **accord de cession** — sans lui, le projet
cesse d'être cessible et licenciable. Le pourquoi, le comment, et le style de
code attendu : [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

<p align="center">
  <sub>© 2026 Gauthier Sornet · Business Source License 1.1</sub>
</p>
