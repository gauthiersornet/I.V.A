#!/usr/bin/env python3
"""
Acceptation du PRESSE-PAPIER et de la CAPTURE D'ÉCRAN — étage 17.

Ce banc touche le VRAI presse-papier et le VRAI écran de la machine. C'est
délibéré, et c'est même tout son intérêt : ces deux chemins sont ceux dont on
ne peut rien prouver hors ligne. Un presse-papier simulé valide notre code
contre notre propre idée de Windows, jamais contre Windows.

Il rend donc le presse-papier tel qu'il l'a trouvé. Un banc qui fait perdre à
l'utilisateur ce qu'il venait de copier est un banc qu'on n'ose plus lancer —
et un banc qu'on n'ose plus lancer ne protège plus rien.

Ce qui est vérifié :

  • le compteur de modifications change quand le contenu change, et LUI SEUL
    est consulté en veille (il n'ouvre pas le presse-papier, donc il ne révèle
    rien tant que personne n'a parlé) ;
  • un aller-retour texte fidèle, accents compris ;
  • le type présent est correctement identifié ;
  • une capture d'écran produit un fichier PNG lisible et borné en largeur ;
  • le facteur d'échelle est mémorisé — sans lui, un clic guidé viserait un
    point de l'image réduite et non de l'écran ;
  • le caviardage s'applique au texte qui SORT, et un filtre en panne ne
    laisse rien passer.

    python tests/etage17_presse_ecran.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice_agent as va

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


print("=" * 72)
print("PRESSE-PAPIER ET CAPTURE — self-test (touche le vrai poste)")
print("=" * 72)

presse = va.Presse()

# On garde ce qui s'y trouvait. Tout le reste du banc s'exécute dans un
# `try/finally` pour que même un échec brutal le rende.
_avant = None
try:
    _avant = presse.lire()
except Exception:
    _avant = None
print(f"\n(presse-papier de l'utilisateur mis de côté : "
      f"{len(_avant) if _avant else 0} caractère(s))")

try:
    # ------------------------------------------------------------------------
    print("\n— Le compteur de modifications —")
    n0 = presse.numero()
    cas("le compteur se lit", isinstance(n0, int), detail=repr(n0))
    # Deux lectures d'affilée sans rien copier : le compteur ne bouge pas. Ce
    # qui compte ici n'est pas la valeur mais la STABILITÉ — c'est elle qui
    # permet de battre à 80 ms sans rien révéler.
    egal("… et ne bouge pas tout seul", presse.numero(), n0)

    presse.ecrire("VocalAgent — sonde 1")
    time.sleep(0.15)
    n1 = presse.numero()
    cas("il change quand le contenu change", n1 != n0,
        detail=f"{n0} → {n1}")

    # ------------------------------------------------------------------------
    print("\n— L'aller-retour texte —")
    egal("ce qui est écrit se relit", presse.lire(), "VocalAgent — sonde 1")

    accents = "Dupont Jérôme — né le 12/03/1970 à Orléans (IPP 0123456)"
    presse.ecrire(accents)
    time.sleep(0.15)
    egal("les accents survivent au passage", presse.lire(), accents)
    egal("le type présent est reconnu", presse.type_present(), "texte")
    cas("… et figure dans la liste des types",
        "texte" in (presse.types_presents() or []),
        detail=str(presse.types_presents()))

    vide = presse.lire_image(Path(va.ROOT) / "agent_workspace" / "captures")
    cas("aucune image annoncée quand il n'y a que du texte", vide is None,
        detail=repr(vide))

    # ------------------------------------------------------------------------
    print("\n— Le caviardage de ce qui SORT —")
    # Le presse-papier d'un poste hospitalier contient des identités. Le filtre
    # est mécanique (pur code, aucun modèle) : il n'attrape pas un prénom
    # isolé, et c'est dit — mais il ne dépend de l'obéissance de personne.
    try:
        from local_llm import scrub_identifiants
        propre = scrub_identifiants(accents)
        cas("la date de naissance ne sort pas telle quelle",
            "12/03/1970" not in propre, detail=propre)
        cas("… ni l'identifiant patient", "0123456" not in propre,
            detail=propre)
        cas("… et il reste quelque chose à envoyer", bool(propre.strip()),
            detail=propre)
    except ImportError as e:
        cas(f"filtre de caviardage disponible", False, detail=str(e))

    # ------------------------------------------------------------------------
    print("\n— La capture d'écran —")
    dossier = Path(va.ROOT) / "agent_workspace"
    ecran = va.Ecran(str(dossier), presse=presse)
    chemin = ecran.capturer()
    cas("une capture est produite", chemin is not None)

    if chemin is not None:
        p = Path(chemin)
        cas("… le fichier existe", p.is_file(), detail=str(p))
        cas("… et n'est pas vide", p.stat().st_size > 1000,
            detail=f"{p.stat().st_size} octets")
        egal("… c'est bien un PNG", p.suffix.lower(), ".png")
        try:
            from PIL import Image
            with Image.open(p) as img:
                l, h = img.size
            cas("… relisible par un décodeur d'image", True)
            cas(f"… bornée en largeur ({l}×{h})", l <= va.Ecran.LARGEUR_MAX,
                detail=f"{l} > {va.Ecran.LARGEUR_MAX}")
        except Exception as e:
            cas("… relisible par un décodeur d'image", False, detail=str(e))

        # Le facteur d'échelle. Sans lui, une coordonnée rendue par un modèle
        # de vision désignerait un point de l'image RÉDUITE : le clic tomberait
        # à côté, silencieusement, et d'autant plus loin que l'écran est grand.
        facteur = getattr(ecran, "echelle", None)
        cas("le facteur d'échelle est mémorisé", facteur is not None,
            detail=f"attributs : {[a for a in vars(ecran)]}")
        if facteur is not None:
            cas("… et il est exploitable (> 0)", float(facteur) > 0,
                detail=repr(facteur))

    # ------------------------------------------------------------------------
    print("\n— Une capture de région —")
    region = ecran.capturer(region=(0, 0, 320, 200))
    cas("une région se capture aussi", region is not None)
    if region is not None:
        try:
            from PIL import Image
            with Image.open(region) as img:
                cas("… et elle est plus petite que l'écran",
                    img.size[0] <= 320, detail=str(img.size))
        except Exception as e:
            cas("… région relisible", False, detail=str(e))

    # ------------------------------------------------------------------------
    print("\n— Une IMAGE dans le presse-papier —")
    # Le cas d'usage central : on fait une capture avec Win+Maj+S, elle atterrit
    # dans le presse-papier, et on demande à la voix de l'analyser. Tout le
    # mode différentiel repose sur ce chemin ; s'il ne marche pas, l'utilisateur
    # parle à un agent qui ne voit rien et ne le sait pas.
    import subprocess
    source = chemin if chemin else None
    if source is None:
        cas("une image de test est disponible", False,
            detail="la capture d'écran a échoué plus haut")
    else:
        # LE DÉPÔT PASSE PAR POWERSHELL, et c'est le seul endroit du banc qui
        # dépende d'un processus tiers. Un shell qui ne rend pas la main — session
        # sans station interactive, poste bridé, outil d'automatisation qui tient
        # le presse-papier — faisait remonter TimeoutExpired jusqu'en haut : le
        # banc mourait ici, et la section du veilleur qui suit n'était jamais
        # jouée. On ne le savait pas, parce qu'un banc mort ne dit pas ce qu'il
        # n'a pas testé. Un dépôt impossible est donc UN critère rouge, pas la
        # fin du banc.
        pose = None
        try:
            pose = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command",
                 "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                 f"$i=[System.Drawing.Image]::FromFile('{source}'); "
                 "[System.Windows.Forms.Clipboard]::SetImage($i); 'pose'"],
                capture_output=True, text=True, timeout=60)
        except (subprocess.TimeoutExpired, OSError) as e:
            cas("une image se dépose dans le presse-papier", False,
                detail=f"{type(e).__name__} — powershell n'a pas rendu la main")
        else:
            cas("une image se dépose dans le presse-papier",
                "pose" in (pose.stdout or ""), detail=(pose.stderr or "")[:120])
        time.sleep(0.4)

        egal("le type présent devient « image »", presse.type_present(), "image")
        dossier_img = Path(va.ROOT) / "agent_workspace" / "captures"
        recu = presse.lire_image(dossier_img)
        cas("l'image se relit et s'écrit sur le disque", recu is not None,
            detail=repr(recu))
        if recu is not None:
            p = Path(recu)
            cas("… le fichier existe", p.is_file(), detail=str(p))
            cas("… et n'est pas vide", p.stat().st_size > 1000,
                detail=f"{p.stat().st_size} octets")
            try:
                from PIL import Image
                with Image.open(p) as img:
                    cas(f"… relisible ({img.size[0]}×{img.size[1]})", True)
            except Exception as e:
                cas("… relisible", False, detail=str(e))
        cas("aucun texte n'est annoncé quand c'est une image",
            not (presse.lire() or "").strip(),
            detail=repr((presse.lire() or "")[:40]))

    # ------------------------------------------------------------------------
    print("\n— Le veilleur —")
    vus = []
    veilleur = va.PresseWatcher(
        presse=presse,
        ecoute=lambda t: True,
        rappel=lambda contenu, type_: vus.append((type_, contenu)),
        dossier_images=dossier / "captures")
    veilleur.start()
    time.sleep(veilleur.PERIODE_S * 2)
    presse.ecrire("VocalAgent — sonde du veilleur")
    fin = time.time() + 3.0
    while time.time() < fin and not vus:
        time.sleep(0.1)
    veilleur.stop()
    cas("un changement est vu par le veilleur", bool(vus),
        detail=f"période {veilleur.PERIODE_S}s, rien vu en 3 s")
    if vus:
        egal("… avec le bon type", vus[-1][0], "texte")
        cas("… et le bon contenu", "veilleur" in vus[-1][1],
            detail=repr(vus[-1][1][:60]))

finally:
    # RENDRE ce qu'on a emprunté, quoi qu'il soit arrivé.
    try:
        if _avant:
            presse.ecrire(_avant)
            rendu = presse.lire() == _avant
        else:
            presse.ecrire("")
            rendu = True
        print(f"\n(presse-papier rendu : {'oui' if rendu else 'ÉCHEC'})")
    except Exception as e:
        print(f"\n(presse-papier NON rendu : {e})")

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
