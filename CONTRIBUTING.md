# Contribuer à I.V.A.

## Avant tout : pourquoi il y a un accord de contribution

I.V.A. est publié sous **Business Source License 1.1** (voir [LICENSE](LICENSE)),
et son auteur en conserve l'intégralité des droits patrimoniaux. C'est cette
titularité unique qui rend possibles trois choses :

- accorder une **licence commerciale** à qui veut l'exploiter hors du cadre
  gratuit ;
- **céder** le logiciel dans le cadre d'un rachat ou d'un partenariat ;
- **changer la licence** des versions futures si le besoin évolue.

Le jour où un contributeur externe apporte du code en conservant son droit
d'auteur, ces trois possibilités disparaissent : plus rien ne peut être
relicencié ni cédé sans son accord individuel. C'est la raison numéro un pour
laquelle des rachats de projets ouverts échouent, et cela se découvre toujours
trop tard.

D'où l'accord ci-dessous. Il n'est pas une formalité : il est la condition qui
garde le projet cessible.

---

## Accord de contribution (CLA)

En proposant une contribution — *pull request*, correctif, documentation,
traduction — vous déclarez et acceptez ce qui suit :

1. **Titularité.** Vous êtes l'auteur de la contribution, ou vous détenez les
   droits nécessaires pour la soumettre.

2. **Absence de droits de tiers.** Votre contribution n'a pas été produite dans
   l'exercice de fonctions salariées ou d'une mission qui en attribuerait les
   droits à un employeur ou à un client. Si c'est le cas, vous devez fournir une
   autorisation écrite de leur part avant toute fusion.

3. **Cession.** Vous cédez à **Gauthier Sornet**, à titre gratuit, exclusif et
   pour la durée légale de protection, l'ensemble des droits patrimoniaux sur
   votre contribution — reproduction, adaptation, distribution, traduction —
   pour le monde entier et sur tout support.

4. **Droit de relicencier.** Cette cession emporte le droit, pour le
   cessionnaire, de distribuer votre contribution sous toute licence de son
   choix, y compris une licence commerciale ou propriétaire.

5. **Droit moral.** Votre droit moral d'auteur est incessible en droit français
   et vous demeure acquis. Vous serez crédité dans l'historique du dépôt.

6. **Garantie.** Vous garantissez que votre contribution ne porte atteinte à
   aucun droit de propriété intellectuelle d'un tiers, et qu'elle ne contient
   aucun code soumis à une licence incompatible.

7. **Absence de garantie de fusion.** Rien n'oblige le mainteneur à intégrer
   une contribution.

**Comment l'accepter.** Ajoutez cette ligne, signée de votre nom, au corps de
votre *pull request* :

```
Je déclare avoir lu et accepté le CLA décrit dans CONTRIBUTING.md.
Signé : Prénom NOM <adresse@exemple.fr>
```

Une contribution sans cette mention ne sera pas fusionnée.

---

## Ce qui aide vraiment

**Le style de ce dépôt n'est pas négociable, et il est inhabituel.** Les
commentaires n'y disent pas *ce que* fait le code — ils disent **pourquoi il est
ainsi**, et le plus souvent quel défaut observé a imposé cette forme. Un
commentaire qui paraphrase la ligne suivante sera refusé ; un commentaire qui
raconte la mesure qui a tranché sera gardé même s'il fait dix lignes. Lisez
[core/journal_session.py](core/journal_session.py) ou
[core/contrats.py](core/contrats.py) avant d'écrire.

**Les bancs d'essai sont la documentation exécutable.** Toute correction
s'accompagne d'un critère qui rougit *avant* et verdit *après*. Un critère porte
une phrase qui explique l'enjeu, pas un nom de fonction.

```powershell
# Le tour complet — compter une dizaine de minutes
Get-ChildItem tests\etape*.py | ForEach-Object { & .\venv\Scripts\python.exe $_.FullName }

# Un domaine seulement
python tests\lots.py reco parole

# La liste des lots
python tests\lots.py
```

Les 4423 critères doivent rester verts — à la réserve près d'`etape6_local`,
qui réclame `llama-cpp-python` et ne s'éprouve que sur un poste qui le porte.
**Un rouge sans cause use le garde-fou plus sûrement qu'une absence de banc :**
si un critère rougit pour un chemin déplacé, un retour à la ligne ou le réglage
personnel d'un poste, c'est le critère qu'il faut corriger, et son commentaire
doit dire pourquoi il avait cessé d'être vrai.

Un banc qui prend six minutes n'est pas
cassé — `etape6_copilot` en est là, et c'est le prix d'une console éprouvée par
une page qui se comporte plutôt que par une page simulée.

**Un connecteur ou un MCP neuf déclare ce qu'on ne verra pas de lui.** La clé
`angles_morts` de son `manifeste.json` nomme ce qui échappe au journal de
session. Un mod qui n'en déclare aucun se verra imprimer qu'il n'a rien
déclaré — le silence n'est pas une garantie de couverture.

**Le corps ne connaît aucun connecteur par son nom.** Si votre correctif
conduit `core/` à tester un identifiant de mod, c'est le signe que
l'information appartient au manifeste.
