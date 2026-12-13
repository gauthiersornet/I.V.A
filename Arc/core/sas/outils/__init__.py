#!/usr/bin/env python3
"""Les OUTILS DE CONFIDENTIALITÉ — § 5.2, § 13.2.

Le feutre pour le texte, le recadrage pour l'image, la confirmation pour le
fichier. Ils vivent dans le corps et **jamais dans un mod** : un module capable
de remplacer le feutre est un module capable de ne rien masquer.

Chacun rend TROIS issues, et les fondre produit les deux fautes symétriques :

    le contenu retenu   l'utilisateur a masqué ce qu'il fallait
    None                il a rejeté — rien ne part, et c'est une DÉCISION
    ct.SANS_OUTIL       personne n'a pu répondre — c'est une PANNE, et
                        l'appelant applique le repli de son genre
"""

from core.sas.outils import caviardage_texte, image

__all__ = ["caviardage_texte", "image"]
