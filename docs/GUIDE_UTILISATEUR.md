# Bibliothèque : installer, sauvegarder et signaler un problème

[English version](USER_GUIDE.md)

Bibliothèque est en version bêta. Sauvegarde ta bibliothèque avant d’installer une
nouvelle version.

## Configuration requise

| Système | Exigence | Fichier à télécharger |
| --- | --- | --- |
| Windows | Windows 10 (1809 ou plus récent) ou Windows 11, Intel/AMD 64 bits | `Bibliotheque-Setup-<version>.exe` |
| macOS, Apple Silicon | macOS 14.4 ou plus récent | `Bibliotheque-macos-silicon.dmg` |
| macOS, Intel | macOS 14.4 ou plus récent | `Bibliotheque-macos-intel.dmg` |
| Linux | Aucun installateur ; exécution depuis le code source (voir le README) | |

Aucun compte, réseau ou droit d’administrateur n’est nécessaire. Prévois environ
250 Mo pour l’application, plus l’espace de tes fichiers et de l’index.

## Installer, mettre à jour, désinstaller

Les fichiers sont sur la
[page des versions](https://github.com/ZachLEws/Bibliotheque_document_reader/releases)
du projet. Ils ne sont ni signés ni notariés : Windows peut afficher « Windows a
protégé votre ordinateur » (**Informations complémentaires › Exécuter quand
même**) et macOS peut demander d’autoriser l’application dans **Réglages Système ›
Confidentialité et sécurité**. Ne télécharge qu’à partir de cette page.

- **Installer.** Windows : lance le fichier d’installation ; il installe pour ton
  compte seulement. macOS : ouvre le DMG et glisse l’application dans
  Applications.
- **Mettre à jour.** Ferme Bibliothèque, puis installe la nouvelle version
  par-dessus l’ancienne (macOS : **Remplacer**). Les bibliothèques et les réglages
  sont repris. Le retour à une version antérieure n’est pas pris en charge :
  restaure ta sauvegarde au besoin.
- **Désinstaller.** Windows : **Paramètres › Applications › Applications
  installées**. macOS : mets l’application à la corbeille. Cela retire le
  programme, ses raccourcis et, sous Windows, ses entrées du clic droit. **Tes
  bibliothèques, réglages, copies de l’éditeur et cache restent.**

Pour tout effacer après la désinstallation, supprime toi-même ce qui suit. C’est
irréversible.

| Contenu | Windows | macOS |
| --- | --- | --- |
| Bibliothèques (tes fichiers) | `Documents\Bibliotheque*` | `~/Documents/Bibliotheque*` |
| Réglages et listes | clé de registre `HKCU\Software\bibliotheque` | `~/Library/Preferences/com.bibliotheque.*.plist` |
| Copies de l’éditeur | `%APPDATA%\bibliotheque` | `~/Library/Application Support/bibliotheque` |
| Cache (reconstructible) | `%LOCALAPPDATA%\bibliotheque` | `~/Library/Caches/bibliotheque` |

`Documents` peut se trouver dans OneDrive. Une bibliothèque que tu as placée
ailleurs y reste.

## Formats pris en charge

La liste exacte pour ton ordinateur est dans **Aide › Formats et outils
facultatifs**.

- **Recherche dans le contenu et aperçu :** PDF, texte, code, Markdown, CSV, TSV,
  JSON, Word, PowerPoint, Excel, OpenDocument, RTF et EPUB. Hors des espaces
  « Utilisateur » et « Programmeur », la recherche lit seulement le contenu des
  PDF ; les autres fichiers se trouvent par leur nom.
- **Modification dans l’application :** texte et code, DOCX, ODT, RTF, XLSX, ODS,
  CSV, TSV, PPTX, ODP.
- **Lecture seule :** anciens `.doc`, `.xls`, `.ppt`, `.pps`, et les PDF.
- **Images :** aperçu ; recherche du texte visible avec Tesseract.
- **Archives :** seul le ZIP est parcouru et extrait.
- Les autres fichiers s’ouvrent avec tes applications.

## Outils facultatifs

| Outil | Ajoute | Sans lui |
| --- | --- | --- |
| [Tesseract](https://github.com/tesseract-ocr/tesseract), français et anglais | recherche dans les PDF numérisés et les images | ils se trouvent par leur nom |
| [LibreOffice](https://www.libreoffice.org/) | image de la première page, impression et export PDF des documents bureautiques | l’aperçu du texte et la recherche fonctionnent |
| Git | état des dépôts pour la programmation | la branche reste affichée |

Redémarre Bibliothèque après l’installation. Après Tesseract, utilise aussi
**Paramètres › Bibliothèque › Faire / refaire l’indexation…**.

## Sauvegarder

Une sauvegarde complète a deux parties. Ferme d’abord Bibliothèque.

1. **Bibliothèques.** Copie tous les dossiers `Bibliotheque*` de Documents, ainsi
   que toute bibliothèque ou tout dossier ajouté qui se trouve ailleurs. Copie le
   dossier entier : en plus de tes fichiers, il contient les étiquettes, les notes,
   les signets et le suivi (`*.json`).
2. **Réglages, favoris, listes et planificateur.**
   - Windows, dans PowerShell :
     `reg export HKCU\Software\bibliotheque "$HOME\bibliotheque-reglages.reg"`
   - macOS : copie `~/Library/Preferences/com.bibliotheque.*.plist`.

Le bouton **Sauvegarder mes listes** n’enregistre que les favoris, les listes, le
planificateur et les vues d’un espace. Il ne contient **pas** tes fichiers, tes
étiquettes ni tes notes.

## Récupérer

- **Après une réinstallation ou sur un autre ordinateur :** installe, ferme
  l’application, recopie les dossiers dans Documents, puis importe les réglages
  (`reg import "$HOME\bibliotheque-reglages.reg"` ; sous macOS, replace les
  fichiers `.plist` et ouvre une nouvelle session). Les réglages retiennent des
  chemins complets : si le nom du compte a changé, choisis de nouveau le dossier
  de la bibliothèque dans les Paramètres.
- **Les listes seulement :** **Restaurer une sauvegarde**, puis **Fusionner** pour
  ajouter à l’existant ou **Remplacer** pour revenir à la sauvegarde.
- **Recherche fausse ou incomplète :** **Faire / refaire l’indexation…**. On peut
  supprimer le cache sans risque.
- **Un fichier déplacé hors de l’application a perdu ses étiquettes :** **Aide ›
  Vérifier la santé de la bibliothèque**.
- **Une mauvaise modification :** **Copies de sauvegarde**, dans l’éditeur,
  garde les 10 dernières versions.
- **Fichier `.json` abîmé :** garde-en une copie, puis remplace-le par celui de ta
  sauvegarde. L’application laisse aussi des copies `*.backup-*.json` à côté de
  certains fichiers qu’elle récrit.

## Limites connues

- Version bêta : aucune mise à jour automatique.
- Les fichiers d’installation ne sont pas signés (voir plus haut).
- Les entrées du clic droit et le raccourci de recherche global n’existent que
  sous Windows.
- L’installateur Windows mêle le français et l’anglais. Son choix d’espaces ne
  vaut que pour une première installation ; ensuite, utilise « Gérer les
  espaces… ».
- Les très gros fichiers sont limités : l’application dit quand un aperçu, une
  modification ou l’index est coupé ou refusé.
- Les documents protégés par mot de passe, signés ou à macros ne sont pas
  modifiés.
- La modification conserve la structure du document sans montrer la mise en page.
- Un changement de langue s’applique au prochain démarrage.
- Un partage réseau injoignable peut figer la fenêtre jusqu’à ce que le système
  abandonne.

## Signaler un problème ou donner un avis

**Aide › Signaler un problème ou donner un avis…** prépare un texte. L’application
n’envoie rien : tu le copies, l’enregistres, ou ouvres la page de signalement du
projet pour l’y coller. Cette page est **publique** et demande un compte GitHub.

L’aperçu montre exactement ce qui sera partagé. Les informations techniques
(versions, quelques réglages, endroit d’une erreur dans le code de l’application)
ne sont ajoutées que si tu coches la case. Les chemins, noms de fichiers, courriels
et noms de compte sont masqués automatiquement, mais un nom d’élève ou une phrase
d’un document que tu écris toi-même n’est pas reconnu : relis avant d’envoyer.
