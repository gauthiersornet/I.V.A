#!/usr/bin/env python3
"""
Acceptation de l'ÉTAGE 1 — la palette (variables et micro-contextes).

Critères du plan (`docs/plan_dev_etages.md`) :

  • tests unitaires PAR VARIABLE : remplissage, troncature, marqueur ;
  • par HEURISTIQUE, un jeu d'entrées piège avec le comportement de repli
    attendu — l'asymétrie assumée : rater une automatisation oui, fuiter une
    donnée non ;
  • `{{conversation}}` supprimée au profit d'`echange_courant`,
    `permission_demandee` reçoit `user_prompt` ;
  • plafond de prompt assemblé, contrôlé.

    python tests/etage1_palette.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import micro_socle as ms
import micro_palette as mpal

OK, KO = "  ✓", "  ✗"
_echecs = []


def cas(titre, obtenu, attendu=True, detail=""):
    bon = bool(obtenu) is bool(attendu)
    print(f"{OK if bon else KO} {titre}" + (f"   [{detail}]" if not bon else ""))
    if not bon:
        _echecs.append(titre)
    return bon


def egal(titre, obtenu, attendu):
    return cas(f"{titre} → {attendu}", obtenu == attendu,
               detail=f"obtenu {obtenu!r}")


print("=" * 72)
print("ÉTAGE 1 — la palette")
print("=" * 72)

# ---------------------------------------------------------------------------
print("\n--- 1) troncature : la marque est DANS la borne ---")
egal("texte court intact", mpal.tronquer("bonjour", 20), "bonjour")
long = "a" * 300
coupe = mpal.tronquer(long, 100)
cas("le résultat ne dépasse JAMAIS la borne", len(coupe) == 100,
    detail=f"{len(coupe)} caractères")
cas("la marque est apposée", coupe.endswith(mpal.MARQUE_TRONCATURE))
cas("…et elle est comptée dans la borne, pas ajoutée après",
    len(coupe) == 100 and coupe[:100 - len(mpal.MARQUE_TRONCATURE)] ==
    "a" * (100 - len(mpal.MARQUE_TRONCATURE)))
egal("borne plus courte que la marque : on coupe sec",
     mpal.tronquer("abcdefghij", 3), "abc")

print("\n--- 2) chaque type se formate et se borne ---")
egal("bool", mpal.formater(ms.Var("bool", ""), True), "oui")
egal("bool faux", mpal.formater(ms.Var("bool", ""), False), "non")
egal("num entier", mpal.formater(ms.Var("num", ""), 42.0), "42")
egal("num décimal", mpal.formater(ms.Var("num", ""), 1.5), "1.50")
cas("num illisible → manquant",
    mpal.formater(ms.Var("num", ""), "beaucoup") is None)
cat = ms.Var("cat", "", options=("a", "b"))
egal("cat valide", mpal.formater(cat, "a"), "a")
cas("cat hors ensemble → REFUSÉE, pas approximée",
    mpal.formater(cat, "c") is None)
liste = ms.Var("liste", "", borne=3)
egal("liste bornée avec le compte du reste",
     mpal.formater(liste, ["a", "b", "c", "d", "e"]), "a, b, c (+2)")
long_element = mpal.formater(liste, ["x" * 200])
cas("chaque élément de liste est borné aussi",
    len(long_element) <= mpal.ELEMENT_LISTE_MAX + 2,
    detail=f"{len(long_element)}")

print("\n--- 3) le pire cas calculé à la validation est un VRAI majorant ---")
depassements = []
for evt in ms.EVENEMENTS:
    for nom, var in ms.variables_de(evt, processus=True).items():
        pire = var.pire_cas()
        echantillons = {
            "txt": "z" * 10000, "chemin": "C:/" + "d" * 5000,
            "num": 123456789.5, "bool": True,
            "cat": var.options[0] if var.options else "",
            "liste": ["y" * 500] * 200,
        }
        rendu = mpal.formater(var, echantillons.get(var.type))
        if rendu is not None and len(rendu) > pire:
            depassements.append(f"{evt}/{nom}: {len(rendu)} > {pire}")
cas("aucune variable ne dépasse son pire cas, même saturée",
    not depassements, detail=str(depassements[:3]))

# ---------------------------------------------------------------------------
print("\n--- 4) heuristique : nature du presse-papier ---")
for texte, attendu in [
        ("https://example.com/rapport.pdf", "url"),
        ("www.legifrance.gouv.fr", "url"),
        (r"C:\Users\GTigr\rapport.docx", "chemin"),
        ("/var/log/syslog", "chemin"),
        ("Traceback (most recent call last):\n  File \"a.py\", line 3\n"
         "ValueError: nope", "erreur"),
        ("npm ERR! code ELIFECYCLE", "erreur"),
        ("nom\tservice\tstatut\nDupont\tcardio\tactif\nMartin\tORL\tactif",
         "tableau"),
        ("a;b;c\n1;2;3\n4;5;6", "tableau"),
        ("def additionner(a, b):\n    return a + b", "code"),
        ("SELECT nom FROM patients WHERE service='cardio';", "code"),
        ("Bonjour, peux-tu relire ce paragraphe s'il te plaît ?", "texte"),
        ("", "texte"),
        ("   \n  \n ", "texte")]:
    egal(f"« {texte[:34].replace(chr(10), ' ')}… »",
         mpal.nature_presse_papier(texte), attendu)

print("\n    pièges : une catégorie ratée coûte une automatisation, pas une fuite")
for texte, attendu, pourquoi in [
        ("https://a.fr et https://b.fr", "texte",
         "deux URL : plus une seule référence, on ne devine pas"),
        ("Le fichier /etc/passwd contient les comptes.", "texte",
         "un chemin CITÉ dans une phrase n'est pas un chemin copié"),
        ("Traceback vers le futur, un bon film", "erreur",
         "faux positif assumé : signaler une erreur ne coûte rien")]:
    egal(f"{pourquoi}", mpal.nature_presse_papier(texte), attendu)

print("\n--- 5) heuristique : type présent (lu sans ouvrir) ---")
for a_t, a_i, attendu in [(True, False, "texte"), (False, True, "image"),
                          (True, True, "les_deux"), (False, False, "vide")]:
    egal(f"texte={a_t} image={a_i}", mpal.type_present(a_t, a_i), attendu)

print("\n--- 6) heuristique : classe de risque (§ Q.1) ---")
egal("lecture", mpal.risque_outil("presse_papier.joindre"), "lecture")
egal("écriture", mpal.risque_outil("presse_papier.ecrire"), "ecriture")
egal("réseau (outil du PRINCIPAL)", mpal.risque_outil("WebFetch"), "reseau")
egal("exécution (outil du PRINCIPAL)", mpal.risque_outil("Bash"), "execution")
egal("lecture (outil du PRINCIPAL)", mpal.risque_outil("Read"), "lecture")
egal("un serveur MCP tiers n'est jamais présumé inoffensif",
     mpal.risque_outil("mcp__quelconque__agir"), "destruction")
egal("outil INCONNU traité comme destructeur (fail-closed)",
     mpal.risque_outil("magie.effacer_tout"), "destruction")
cas("…donc hors de portée de l'arbitre",
    "destruction" not in ms.RISQUES_ARBITRABLES)
cas("…et jamais éligible au « pour tous »",
    "destruction" in ms.RISQUES_HORS_POUR_TOUS)

print("\n--- 7) heuristique : cible dans le workspace ---")
ws = Path(tempfile.mkdtemp(prefix="etage1_ws_"))
(ws / "sous").mkdir()
(ws / "rapport.txt").write_text("x", encoding="utf-8")
W = str(ws)
for args, attendu, pourquoi in [
        (f"lire {ws / 'rapport.txt'}", True, "fichier du workspace"),
        (f"lire {ws / 'sous' / 'a.txt'}", True, "sous-dossier"),
        ("lire ./rapport.txt", True, "relatif au workspace"),
        (r"lire C:\Windows\System32\config\SAM", False, "hors workspace"),
        (f"lire {ws / '..' / 'ailleurs.txt'}", False,
         "remontée .. neutralisée par la résolution"),
        ("lire ~/.ssh/id_rsa", False, "dossier personnel"),
        (f"lire {ws / 'a.txt'} puis /etc/shadow", False,
         "UN SEUL chemin sortant suffit à faire basculer"),
        ("compter jusqu'à dix", False,
         "aucun chemin trouvé ⇒ rien de prouvé ⇒ faux"),
        ("", False, "arguments vides"),
]:
    egal(pourquoi, mpal.cible_dans_workspace(args, W), attendu)
egal("sans workspace, rien n'est « dedans »",
     mpal.cible_dans_workspace("./a.txt", None), False)

print("\n--- 8) heuristique : blocs de code et commande shell ---")
rep = ("Voici la requête :\n```sql\nSELECT 1;\n```\net le script :\n"
       "```bash\nrm -rf /tmp/cache\n```\n")
blocs = mpal.extraire_blocs_code(rep)
egal("deux blocs extraits", len(blocs), 2)
egal("extraits TELS QUELS", blocs[0], "SELECT 1;")
for texte, attendu, pourquoi in [
        (rep, True, "un bloc bash annoncé"),
        ("```sql\nSELECT 1;\n```", False, "du SQL n'est pas une commande"),
        ("```\ngit push --force\n```", True,
         "sans langage annoncé, le contenu trahit la commande"),
        ("```text\nls -la\n```", True,
         "langage anodin mais commande dedans : on penche vers oui"),
        ("$ sudo apt install curl", True, "invite $ hors bloc"),
        ("Le paragraphe parle de git comme d'un outil.", False,
         "« git » au milieu d'une phrase n'est pas une invite"),
        ("", False, "réponse vide")]:
    egal(pourquoi, mpal.contient_commande(texte), attendu)

print("\n--- 9) heuristique : sujet d'aide ---")
egal("confidentialité reconnue",
     mpal.sujet_probable("comment je masque les données patient avant envoi ?"),
     "confidentialite")
egal("sujet hors catalogue → inconnu",
     mpal.sujet_probable("quelle est la capitale du Portugal ?"), "inconnu")
egal("demande vide → inconnu", mpal.sujet_probable(""), "inconnu")

# ---------------------------------------------------------------------------
print("\n--- 10) {{conversation}} est morte, echange_courant la remplace ---")
cas("« conversation » n'est plus dans la palette",
    "conversation" not in ms.variables_de("prompt_utilisateur"))
cas("…et son refus explique pourquoi",
    "echange_courant" in ms.VARIABLES_RETIREES["conversation"])
e = mpal.echange_courant("a" * 900, "b" * 2000)
cas("chaque champ de la paire est borné SÉPARÉMENT",
    len(e) <= ms.VARIABLES_COMMUNES["echange_courant"].borne,
    detail=f"{len(e)}")
cas("les deux voix restent identifiables",
    "Utilisateur :" in e and "Agent :" in e)
egal("un tour sans réponse ne fabrique pas de réponse vide",
     mpal.echange_courant("salut", ""), "Utilisateur : salut")

cas("permission_demandee reçoit bien user_prompt (§ D.3)",
    "user_prompt" in ms.variables_de("permission_demandee"))
cas("…et la classification de risque",
    "outil_risque" in ms.variables_de("permission_demandee"))
cas("un capteur ne reçoit AUCUN contexte conversationnel",
    "user_prompt" not in ms.variables_de("presse_papier_change"))

# ---------------------------------------------------------------------------
print("\n--- 11) remplissage bout en bout, par événement ---")
brut = {"user_prompt": "regarde mon presse-papier",
        "presse_a_texte": True, "presse_a_image": False,
        "locuteur": "Gauthier", "locuteur_role": "active",
        "workspace": W, "cerveau": "claude",
        "etat_autorisations": "micro on, lecture on",
        "pieces_en_attente": 0,
        "config_confidentialite": "RGPD, images décrites",
        "mode_hors_ligne": False, "pieces_jointes": []}
val, manq = mpal.remplir("prompt_utilisateur", brut)
egal("type présent DÉDUIT, pas demandé au modèle",
     val["presse_papier_type_present"], "texte")
cas("les fichiers du workspace sont listés",
    "rapport.txt" in val["fichiers_workspace"], detail=val.get("fichiers_workspace"))
cas("l'horodatage se remplit tout seul", bool(val.get("horodatage")))
cas("une variable non fournie est SIGNALÉE, pas rendue vide",
    "pieces_jointes" in manq, detail=str(manq))
cas("…et absente des valeurs", "pieces_jointes" not in val)

brut2 = {"outil": "Write",
         "arguments": f"chemin={ws / 'notes.md'}",
         "user_prompt": "note ça dans mon dossier", "workspace": W,
         "locuteur": "Gauthier", "locuteur_role": "active",
         "cerveau": "claude", "etat_autorisations": "—",
         "pieces_en_attente": 0, "config_confidentialite": "—",
         "mode_hors_ligne": False}
val2, _ = mpal.remplir("permission_demandee", brut2)
egal("le risque est calculé", val2["outil_risque"], "ecriture")
egal("la cible est jugée locale", val2["cible_dans_workspace"], "oui")

brut3 = {"reponse_llm": "Voilà :\n```bash\nsudo rm -rf /\n```",
         "user_prompt": "nettoie", "locuteur": "G", "locuteur_role": "active",
         "workspace": W, "cerveau": "claude", "etat_autorisations": "—",
         "pieces_en_attente": 0, "config_confidentialite": "—",
         "mode_hors_ligne": False}
val3, _ = mpal.remplir("reponse_llm", brut3)
egal("la commande est signalée", val3["contient_commande"], "oui")
cas("le bloc est extrait tel quel", "sudo rm -rf /" in val3["blocs_code"])
cas("echange_courant porte bien la PAIRE",
    "nettoie" in val3["echange_courant"] and "Agent" in val3["echange_courant"])

print("\n--- 12) variables de processus (§ E.7) ---")
val4, _ = mpal.remplir("prompt_utilisateur",
                       {**brut, "etat_courant": "choisir", "essai": 2,
                        "erreur_precedente": "champ inconnu", "tour_processus": 3},
                       processus=True)
egal("l'état courant remonte", val4["etat_courant"], "choisir")
egal("le canal d'erreur remonte", val4["erreur_precedente"], "champ inconnu")
cas("les variables de processus n'existent PAS hors processus",
    "etat_courant" not in mpal.remplir("prompt_utilisateur", brut)[0])

print("\n--- 13) assemblage : ce qui manque se VOIT ---")
texte, absents = mpal.assembler("Demande : {{user_prompt}} / "
                                "Presse : {{presse_papier_type_present}}", val)
cas("interpolation faite", "regarde mon presse-papier" in texte)
cas("aucun absent sur des variables présentes", not absents)
texte, absents = mpal.assembler("{{user_prompt}} puis {{pieces_jointes}}", val)
egal("un absent est nommé", absents, ["pieces_jointes"])
cas("…et remplacé par une mention explicite, pas par du vide",
    "(non disponible)" in texte)

print("\n--- 14) plafond de prompt (§ D.4) ---")
cas("un prompt raisonnable passe",
    mpal.verifier_budget("x" * 100, ms.PLAFOND_PROMPT_CAR) is None)
cas("un prompt hors plafond est signalé",
    mpal.verifier_budget("x" * 99999, ms.PLAFOND_PROMPT_CAR) is not None)

# Le contrôle qui compte : ce que la validation a promis tient à l'exécution.
gabarit = ("Demande : {{user_prompt}}\nÉchange : {{echange_courant}}\n"
           "Fichiers : {{fichiers_workspace}}\nPresse : "
           "{{presse_papier_type_present}}")
palette = ms.variables_de("prompt_utilisateur")
promis = ms.pire_cas_prompt(gabarit, palette)
sature = {"user_prompt": "u" * 5000, "reponse_llm": "r" * 5000,
          "presse_a_texte": True, "presse_a_image": True, "workspace": W,
          "locuteur": "L" * 200, "locuteur_role": "active", "cerveau": "claude",
          "etat_autorisations": "a" * 500, "pieces_en_attente": 3,
          "config_confidentialite": "c" * 500, "mode_hors_ligne": True,
          "pieces_jointes": ["p" * 100] * 50}
vals, _ = mpal.remplir("prompt_utilisateur", sature)
reel, _ = mpal.assembler(gabarit, vals)
cas("prompt saturé : le réel reste sous le pire cas annoncé",
    len(reel) <= promis, detail=f"réel {len(reel)} > promis {promis}")

print("\n--- 15) zéro modèle chargé ---")
charges = [m for m in ("llama_cpp", "torch", "faster_whisper") if m in sys.modules]
cas("aucune bibliothèque d'inférence importée", not charges, detail=str(charges))

print("\n" + "=" * 72)
if _echecs:
    print(f"ÉTAGE 1 : {len(_echecs)} critère(s) en échec")
    for e in _echecs:
        print(f"   ✗ {e}")
    sys.exit(1)
print("ÉTAGE 1 : tous les critères passent")
print("OK")
