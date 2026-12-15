# Installation autonome et mise à jour par HTTP(S)

> Directive reçue le **15 décembre 2026**, recopiée ici telle quelle.
> **Rien n'est construit.** Gauthier a dit « c'est pour plus tard, tout ça »
> le jour même, avant toute ligne de code. Ce fichier n'existe que pour que la
> directive ne se perde pas. Voir la file des demandes en attente, point 7.

## Objectif

Livrer un zip de quelques Mo au lieu du zip actuel de ~1,6 Go. Au premier
lancement, l'application va chercher sur un serveur du CHU (URL préconfigurée)
tout ce qui lui manque : dépendances, modèles, fichiers de l'appli. À chaque
lancement, elle fait vérifier tous ses fichiers, exécutable compris
(manquants, corrompus, obsolètes), et les fait remplacer.

Contexte : application Python sous Windows, dans `C:\IA\VocalAgent`, avec
`config.json`. Garder le mode de packaging actuel et s'adapter à lui.

## Principe : un processus de mise à jour externe

Deux exécutables :

- `VocalAgent.exe` : l'application.
- `MiseAJour.exe` : un petit processus externe, autonome, qui vérifie et met à
  jour les fichiers.

1. Au lancement, `VocalAgent.exe` démarre `MiseAJour.exe` en processus détaché,
   en lui passant son propre PID.
2. `MiseAJour.exe` vérifie tout. Si rien n'a changé, il se termine sans rien
   faire.
3. Si des fichiers doivent être remplacés :
   - **non verrouillés** (un modèle pas encore chargé) : remplacés sans fermer
     l'application ;
   - **verrouillés** (l'exe, des DLL, un modèle déjà chargé) : il ferme
     l'application, remplace, puis relance.
4. **Mise à jour croisée** : `MiseAJour.exe` ne peut pas se remplacer lui-même
   pendant qu'il tourne. C'est donc l'application qui le met à jour, quand il
   est arrêté. Chacun met à jour l'autre.

L'application doit pouvoir s'en passer : si `MiseAJour.exe` manque ou plante,
elle démarre normalement.

### Fermeture propre de l'application

1. `MiseAJour.exe` demande à l'application de se fermer (fichier signal, canal
   nommé ou message, au choix de l'implémentation).
2. L'application sauvegarde son état (session, carnet vocal, file en cours) et
   se ferme.
3. Si elle n'est pas fermée au bout de 10 secondes, il la tue
   (`taskkill /PID <pid> /F`).
4. Il attend que le PID ait disparu et que les fichiers soient libérés, en
   réessayant le déplacement plusieurs fois avec un petit délai : Windows
   libère parfois les verrous avec retard.
5. Il remplace les fichiers et relance `VocalAgent.exe`.

Avant de fermer, il prévient l'utilisateur pendant 5 secondes, avec un bouton
« Plus tard ». Personne ne doit voir l'appli se fermer au milieu d'une
réunion. Avec « Plus tard », la mise à jour se fait au prochain lancement.

## Organisation des fichiers

```
VocalAgent\
  VocalAgent.exe
  MiseAJour.exe
  config.json
  app\                  <- code et dependances de l'application
  modeles\              <- Whisper, Kokoro, pyannote...
  maj\
    index_local.json    <- chemin, taille, date de modification, sha256 verifies
    telechargements\    <- fichiers .part en cours
    sauvegarde\         <- fichiers remplaces lors de la derniere mise a jour
    maj.log
```

## Configuration

Section à ajouter à `config.json` :

```json
"deploiement": {
  "url_serveur": "https://<serveur-chu>/vocalagent/",
  "canal": "stable",
  "verifier_au_demarrage": true,
  "cle_publique": "<ed25519 base64>",
  "delai_reseau_s": 5
}
```

## Manifeste côté serveur

Le serveur est un simple dossier statique servi en HTTP(S) (IIS ou nginx). Il
ne contient aucune logique.

`<url>/<canal>/manifest.json` et sa signature `manifest.json.sig` :

```json
{
  "version": "1.5.0",
  "date_build": "2026-12-20T18:00:00Z",
  "fichiers": [
    {"chemin": "VocalAgent.exe", "taille": 0, "sha256": "..."},
    {"chemin": "MiseAJour.exe", "taille": 0, "sha256": "..."},
    {"chemin": "app/...", "taille": 0, "sha256": "..."},
    {"chemin": "modeles/whisper/model.bin", "taille": 0, "sha256": "..."}
  ]
}
```

L'URL de chaque fichier se déduit de son sha256 (`<url>/objets/<sha256>`). Ce
stockage par empreinte fait qu'un modèle inchangé n'est jamais retéléchargé.

La version et la date de build sont aussi inscrites dans `VocalAgent.exe` et
affichées dans l'appli.

## Vérification et téléchargement

1. `MiseAJour.exe` télécharge le manifeste et sa signature, puis vérifie la
   signature Ed25519. Si elle est invalide, il ne fait rien et l'application
   continue normalement.
2. Il compare le manifeste à l'index local. Il ne recalcule le sha256 que si la
   taille ou la date de modification a changé, pour ne pas rehacher 1,6 Go à
   chaque lancement. Une action « Réparer » dans l'appli force la
   revérification complète.
3. Il télécharge tout ce qui manque ou diffère dans
   `maj\telechargements\*.part`, avec reprise par en-tête `Range` en cas de
   coupure, puis vérifie le sha256. Tout est téléchargé **avant** de fermer
   l'application, pour que l'interruption ne dure que le temps du remplacement.
4. Avant de remplacer, il copie les anciens fichiers dans `maj\sauvegarde\`,
   puis les remplace par déplacement atomique (`os.replace`).
5. **Premier lancement** (zip minimal) : l'appli ne peut pas tourner sans ses
   fichiers. Elle lance donc `MiseAJour.exe` au premier plan, avec une fenêtre
   de progression (fichier, Mo, débit, temps restant), puis il la démarre une
   fois l'installation complète.
6. **Hors ligne ou serveur injoignable** : si l'installation est complète,
   l'appli démarre normalement. Sinon, message clair (« serveur du CHU
   injoignable, vérifiez le réseau »).

## Retour arrière

Si l'application relancée plante deux fois de suite dans les 30 premières
secondes, `MiseAJour.exe` restaure `maj\sauvegarde\`, le note dans le journal
et prévient l'utilisateur.

## Sécurité

C'est le point que le RSSI regardera en premier : un processus qui télécharge
du code et l'exécute.

- HTTPS uniquement. Prise en compte du proxy Windows et de l'autorité de
  certification du CHU.
- Signature Ed25519 obligatoire sur le manifeste. La clé privée reste hors du
  serveur, sur le poste de publication.
- Chaque fichier est vérifié par son sha256 avant d'être installé.
- Rejet de tout `chemin` contenant `..`, absolu, ou sortant du dossier de
  l'application.
- Interdiction de revenir à une version antérieure par le serveur (la version
  ne peut que monter).
- `MiseAJour.exe` ne tue que le PID transmis, et seulement si ce PID correspond
  bien à `VocalAgent.exe` dans ce dossier.
- Journal complet dans `maj\maj.log`.

## Outil de publication (côté Gauthier)

`publier.py <dossier_build> <version> <canal>` :

1. Calcule les sha256 et copie les nouveaux objets dans `objets\`.
2. Génère `manifest.json` et le signe avec la clé privée.
3. Pousse le tout sur le serveur.

Il faut aussi un script pour générer la paire de clés une fois, avec la clé
publique à copier dans le `config.json` livré.

## Tests à faire passer

1. Le zip minimal dézippé dans un dossier vide s'installe complètement tout
   seul.
2. Un fichier modèle corrompu (un octet modifié) est détecté et retéléchargé.
3. Un câble réseau coupé à 50 % d'un modèle reprend là où il s'était arrêté.
4. Un manifeste modifié d'un caractère est refusé, et l'appli démarre
   normalement.
5. Avec le serveur injoignable et une installation complète, l'appli démarre
   normalement.
6. Un nouvel `VocalAgent.exe` publié entraîne la fermeture propre de l'appli,
   puis son remplacement et sa relance.
7. Une appli figée est tuée après le délai, puis la mise à jour se fait.
8. Un nouveau `MiseAJour.exe` publié est remplacé par l'application.
9. Une version qui plante au démarrage déclenche le retour arrière.
10. Un clic sur « Plus tard » ne ferme rien, et la mise à jour se fait au
    lancement suivant.

## Ordre de réalisation conseillé

1. Manifeste, vérification et téléchargement avec reprise (tests 1 à 5).
2. `MiseAJour.exe`, avec fermeture, remplacement et relance (tests 6, 7, 10).
3. Mise à jour croisée et retour arrière (tests 8 et 9).
