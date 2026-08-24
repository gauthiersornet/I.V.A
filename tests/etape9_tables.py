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
"""Acceptation de l'ÉDITEUR DES TABLES — étape 9. § 4.5, § 9.

Deux tables gouvernaient déjà le comportement de l'application et **n'avaient
aucun écran** : `core.presse` (quand on lit le presse-papier, et ce qu'il
advient de ce qu'on a lu) et `core.validations` (qui valide, et comment).

Un réglage qu'on ne peut pas régler est une protection imaginaire
(invariant 7). Ce banc éprouve qu'il se règle vraiment — et surtout qu'il
s'enregistre **sans détruire la table**, ce qui est le défaut qui a coûté le
plus cher : rendues par le champ générique, ces tables partaient à la collecte
sous forme de `str()`, et « Enregistrer » écrasait la table par sa
représentation. Au rechargement, tout était revenu aux défauts, sans un mot.

Il ouvre de VRAIES fenêtres et les referme tout seul ; il ne demande rien à
personne.

    python tests/etape9_tables.py
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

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


try:
    import tkinter as tk
    # On GARDE cette racine plutôt que d'en créer une seconde : détruire une
    # racine ttk puis en poser une autre fait crier `ThemeChanged` sur la
    # première, et un banc qui bruite se lit moins bien.
    racine_tk = tk.Tk()
    racine_tk.withdraw()
except Exception as e:                                        # noqa: BLE001
    # Pas d'écran : ce n'est pas un échec du code, c'est une machine sans
    # affichage. Le dire vaut mieux que de rougir pour une raison qui n'a rien
    # à voir avec le produit.
    print(f"  — aucun affichage disponible ({e}) : banc sans objet —")
    sys.exit(0)

from core import config as cf
from core import contrats as ct
from core import panneau as pn
from core.porte import validation as vd
from core.ui import tables as tb
from core.ui import theme as th

MUET = logging.getLogger("banc.tables.muet")
MUET.addHandler(logging.NullHandler())
MUET.propagate = False

RACINE = Path(__file__).resolve().parent.parent

th.poser(racine_tk)


def config():
    return cf.Config(racine=RACINE)


def pompe(n=3):
    for _ in range(n):
        racine_tk.update()


# ============================================================================
print("— A. Les deux tables ont un éditeur, et lui seul les touche —")
# ============================================================================
egal("`core.presse`, `core.validations` et `core.coffre`, pas une de plus",
     sorted(tb.EDITEURS),
     ["core.coffre", "core.presse", "core.validations"])

c = config()
egal("une table sans éditeur rend None — elle reste telle quelle plutôt que "
     "d'être écrasée", tb.ouvrir(racine_tk, "core.inconnue", c), None)

# La garde structurelle qui a corrigé le défaut : ces champs ne sont PAS
# collectés par le rendu générique.
champs = [ch for ch in pn.SCHEMA_CORPS_CHAMPS] if hasattr(pn, "SCHEMA_CORPS_CHAMPS") \
    else [pn.Champ(cle=x["cle"], type=x["type"], libelle=x["libelle"])
          for x in cf.SCHEMA_CORPS]
tables = [ch.cle for ch in champs if ch.structure]
egal("les tables sont marquées « structure » — le rendu générique ne les "
     "collecte pas, et c'est ce qui empêche leur `str()` d'écraser la table",
     sorted(tables), ["caviardage_texte", "coffre", "presse", "validations"])
# `coffre` est une structure SANS DONNÉE : les comptes vivent dans le fichier
# .kdbx, pas dans la configuration. Il est marqué ainsi pour la même raison que
# les autres — pour que la ligne générique ne le collecte pas — mais il ne
# retient rien, et c'est ce qui le distingue. Un champ qui ne stocke rien n'est
# pas un champ vide : c'est un BOUTON.
cas("… et « coffre » en est une qui ne stocke RIEN : les comptes sont dans le "
    "fichier .kdbx, la configuration n'en garde pas la trace",
    cf.defaut_de("coffre") is None, detail=repr(cf.defaut_de("coffre")))
egal("mais le feutre n'est PAS une table à régler : c'est le SOUVENIR d'un "
     "choix pris dans la fenêtre de caviardage, où il dépend de ce qu'on a "
     "sous les yeux",
     cf.SCHEMA_PAR_CLE["caviardage_texte"]["type"], "memoire")
cas("… et il n'a donc pas d'éditeur de table, à dessein",
    "core.caviardage_texte" not in tb.EDITEURS)
cas("… l'aide dit où il se règle vraiment",
    "fenêtre de caviardage" in cf.SCHEMA_PAR_CLE["caviardage_texte"]["aide"])


# ============================================================================
print("\n— B. Le presse-papier : deux axes, et ils s'enregistrent —")
# ============================================================================
c = config()
avant = c.lire("core.presse")
egal("au départ, le défaut : on ne lit le texte qu'au moment où l'on parle",
     avant["texte"]["ramassage"], cf.DERNIER)
egal("… et un fichier copié ne part pas tout seul : on ne sait pas ce qu'il "
     "contient", avant["fichier"]["ramassage"], cf.JAMAIS)

fen = tb.ouvrir(racine_tk, "core.presse", c)
pompe()
cas("l'éditeur s'ouvre", fen is not None and fen.winfo_exists())
egal("une ligne par genre ET par axe : trois genres, deux axes",
     len(fen._vars), 6)
egal("… et le ramassage offre les quatre politiques",
     sorted(cf.RAMASSAGES),
     sorted(["cumul", "demander", "dernier", "jamais"]))

fen._vars[("texte", "ramassage")].set(cf.CUMUL)
fen._vars[("image", "mode")].set(cf.IMPOSER)
fen._valider()
pompe()

apres = c.lire("core.presse")
cas("la table reste une TABLE après enregistrement — c'est tout l'objet de "
    "cet écran", isinstance(apres, dict) and isinstance(apres["texte"], dict))
egal("… le ramassage choisi est écrit", apres["texte"]["ramassage"], cf.CUMUL)
egal("… le mode choisi aussi", apres["image"]["mode"], cf.IMPOSER)
egal("… et ce qu'on n'a pas touché n'a pas bougé",
     apres["fichier"]["ramassage"], cf.JAMAIS)
egal("les trois genres sont toujours là — aucun n'a disparu en chemin",
     sorted(apres), sorted(ct.GENRES))
cas("chaque genre garde ses DEUX axes",
    all(set(v) == {"ramassage", "mode"} for v in apres.values()))
cas("la fenêtre s'est refermée", not fen.winfo_exists())

# Annuler ne doit RIEN écrire.
fen = tb.ouvrir(racine_tk, "core.presse", c)
pompe()
fen._vars[("texte", "ramassage")].set(cf.JAMAIS)
fen.destroy()
pompe()
egal("fermer sans valider n'écrit rien — sur un écran de confidentialité, "
     "la sortie par accident doit être la sortie sans effet",
     c.lire("core.presse")["texte"]["ramassage"], cf.CUMUL)

# Une valeur abîmée ne s'affiche pas telle quelle.
c.ecrire("core.presse.texte.ramassage", "n'importe quoi")
fen = tb.ouvrir(racine_tk, "core.presse", c)
pompe()
egal("un réglage illisible s'affiche à son défaut, pas tel quel : le montrer "
     "ferait croire qu'il s'applique",
     fen._vars[("texte", "ramassage")].get(), cf.DERNIER)
fen.destroy()


# ============================================================================
print("\n— C. Qui valide, et comment —")
# ============================================================================
c = config()
fen = tb.ouvrir(racine_tk, "core.validations", c, autorite_connue=False)
pompe()
cas("l'éditeur s'ouvre", fen is not None and fen.winfo_exists())

offerts = sorted(fen._vars)
attendus = sorted((d, o) for d in vd.DEMANDEURS
                  for o in vd.ORIGINES_PAR_DEMANDEUR[d])
egal("on n'offre QUE les couples qui s'appliquent", offerts, attendus)
egal("… l'application n'offre plus AUCUNE ligne : régler ce que personne "
     "ne lit est une protection imaginaire, et `mode_pour()` n'est jamais "
     "consulté en son nom",
     sorted(o for d, o in offerts if d == "auto"), [])
# LE NOMBRE SE CITE, IL NE SE RECOPIE PAS. Écrire « 8 » ici obligeait à venir
# le corriger à chaque origine ajoutée — et jusqu'à ce qu'on le fasse, le
# banc rougissait pour une raison qui n'était pas la sienne.
egal("… le modèle, lui, peut demander TOUTES les origines",
     len([o for d, o in offerts if d == "llm"]), len(vd.ORIGINES))

egal("le défaut : une capture demandée par le modèle passe par l'écran — "
     "elle sort une image du poste", fen._vars[("llm", "capture")].get(),
     vd.ECRAN)

fen._vars[("llm", "commande")].set(vd.ECRAN)
fen._vars[("llm", "presse")].set(vd.VOCAL)
fen._valider()
pompe()

table = c.lire("core.validations")
cas("la table reste une table à deux niveaux",
    isinstance(table, dict) and isinstance(table.get("llm"), dict))
egal("… le choix est écrit", table["llm"]["commande"], vd.ECRAN)
egal("… sur une seconde ligne aussi", table["llm"]["presse"], vd.VOCAL)
egal("… et l'application n'a plus de section du tout : n'offrant rien, elle "
     "n'écrit rien — une section vide se lirait comme un réglage à "
     "compléter", "auto" in table, False)
egal("la porte relit ce qui a été écrit — c'est le seul critère qui compte "
     "vraiment", vd.mode_pour(table, "llm", "presse"), vd.VOCAL)

# Le piège vécu : un mode vocal réglé sans qu'aucune voix ait l'autorité.
fen = tb.ouvrir(racine_tk, "core.validations", c, autorite_connue=False)
pompe()
notes = [w.cget("text") for w in fen._barre.winfo_children()
         if isinstance(w, tk.ttk.Label)]
cas("sans voix d'autorité, l'éditeur PRÉVIENT : c'est le défaut qui a rendu "
    "la validation vocale inatteignable pendant des semaines",
    any("🔑" in n for n in notes), detail=str(notes))
fen.destroy()

fen = tb.ouvrir(racine_tk, "core.validations", c, autorite_connue=None)
pompe()
notes = [w.cget("text") for w in fen._barre.winfo_children()
         if isinstance(w, tk.ttk.Label)]
cas("… mais tant qu'on ne SAIT pas, on n'avertit de rien : une alarme qui "
    "crie sans raison est une alarme qu'on cesse de lire",
    not any("🔑" in n for n in notes))
fen.destroy()


# ============================================================================
print("\n— D. Chaque valeur dit ce qu'elle FAIT —")
# ============================================================================
egal("les quatre politiques de ramassage sont expliquées",
     sorted(tb.DIT_RAMASSAGE), sorted(cf.RAMASSAGES))
egal("les six modes de confidentialité aussi",
     sorted(tb.DIT_MODE), sorted(cf.MODES_CONFIDENTIALITE))
egal("les quatre modes de validation aussi",
     sorted(tb.DIT_VALIDATION), sorted(vd.MODES))
cas("… et l'explication de `dernier` dit la propriété, pas le mécanisme",
    "tant que tu n'as rien dit" in tb.DIT_RAMASSAGE[cf.DERNIER])
cas("… celle de `cumul` annonce son prix",
    "en continu" in tb.DIT_RAMASSAGE[cf.CUMUL])
cas("… `proposer` dit ce que le silence retient",
    "silence" in tb.DIT_MODE[cf.PROPOSER])
cas("… et `imposer` dit que rien ne part sans réponse",
    "rien ne part" in tb.DIT_MODE[cf.IMPOSER])
egal("les huit origines ont un nom lisible — « fichiers » ne se règle pas "
     "quand on ne sait pas ce que ça recouvre",
     sorted(tb.DIT_ORIGINE), sorted(vd.ORIGINES))


# ============================================================================
print("\n— E. Branché sur le bouton « Régler… » —")
# ============================================================================
fen_src = (RACINE / "core" / "ui" / "fenetre.py").read_text(encoding="utf-8")
cas("la fenêtre passe son éditeur au rendu — sans quoi le bouton « Régler… » "
    "ne fait rien et la table reste inaccessible",
    "sur_editer=self._editer_table" in fen_src)
cas("… et reconstruit l'onglet après, sinon le résumé affiché à côté du "
    "bouton reste périmé", "apres=self._batir" in fen_src)
cas("l'avertissement vocal n'est donné qu'à la table concernée",
    'champ.chemin == "core.validations"' in fen_src)

rendu_src = (RACINE / "core" / "ui" / "rendu.py").read_text(encoding="utf-8")
cas("le rendu générique ne collecte toujours pas les tables",
    "champ.secret or champ.structure" in
    (RACINE / "core" / "panneau.py").read_text(encoding="utf-8"))


# ============================================================================
print()
print("— LA MOLETTE NE RÈGLE RIEN AU PASSAGE —")
# ============================================================================
# Tk lie `<MouseWheel>` sur les CLASSES `TCombobox` et `TSpinbox` : survoler
# une liste déroulante en faisant défiler un panneau suffit à en changer la
# valeur. Le défaut est silencieux — on découvre le moteur ou le modèle changé
# bien plus tard, sans pouvoir le relier au geste.
import tkinter.ttk as _ttk

th.poser(racine_tk)
_combo = _ttk.Combobox(racine_tk, values=["un", "deux", "trois"],
                       state="readonly")
_combo.current(0)
_avant = _combo.get()
_combo.event_generate("<MouseWheel>", delta=-120)
racine_tk.update()
egal("la molette ne change plus la valeur d'une liste déroulante",
     _combo.get(), _avant)

# ET LE PANNEAU DOIT DÉFILER QUAND MÊME. Les étiquettes se lisent
# `widget → TCombobox → . → all`, et le défilement est posé par `bind_all`,
# donc sur `all`, EN DERNIER. Rendre « break » dans la classe couperait la
# route avant lui : la molette deviendrait morte au survol de chaque liste,
# ce qui remplacerait une surprise par une paralysie. C'est le critère qui
# distingue « neutraliser » de « avaler », et sans lui la correction paraîtrait
# bonne tout en cassant le défilement.
_atteint = []
racine_tk.bind_all("<MouseWheel>", lambda _e: _atteint.append(1))
_combo.event_generate("<MouseWheel>", delta=-120)
racine_tk.update()
cas("… mais l'événement poursuit jusqu'à `all` : le panneau défile encore",
    bool(_atteint))
racine_tk.unbind_all("<MouseWheel>")

cas("la neutralisation est posée sur la CLASSE, pas widget par widget — une "
    "liste écrite demain serait sinon la seule à redevenir sensible",
    "bind_class" in (RACINE / "core" / "ui" / "theme.py").read_text(
        encoding="utf-8"))


# ============================================================================
racine_tk.destroy()
print()
if _echecs:
    print(f"✗ {len(_echecs)} critère(s) en échec :")
    for t in _echecs:
        print(f"   – {t}")
    sys.exit(1)
print("✓ Les deux tables se règlent, s'enregistrent, et restent des tables.")
