# Manuel d'utilisation de WebShip

WebShip est un plugin d'éditeur pour Unreal Engine 5.9, pensé pour les architectes et les graphistes archviz. Il
importe une scène Twinmotion, SketchUp ou Datasmith dans Unreal, la prépare (matériaux, végétation, effets, ciel et
soleil, éclairage précalculé), puis la publie sous forme de visite interactive : une page web pour le navigateur de
bureau et le navigateur du Meta Quest, une application Quest, ou les builds Unreal classiques.

Ce manuel s'adresse à la personne qui prépare et présente la scène. Il indique où cliquer et où trouver les résultats.
Tout se fait depuis le menu **WebShip**, le **panneau WebShip** ou quelques commandes PowerShell. Les libellés de
l'interface sont en anglais : ils sont cités tels quels, avec leur sens en français entre parenthèses la première fois.

## 1. Ce que fait WebShip

WebShip est une chaîne d'étapes. Chaque étape écrit un court rapport, pour vérifier le résultat avant de continuer.

```
Twinmotion (.tm) ou SketchUp (.skp)
   │  un seul export dans Twinmotion : File ▸ Export to Datasmith file
   ▼
Nouveau projet Unreal, scène importée            (WebShip crée le projet pour vous)
   │  préparation : optimisation, matériaux, végétation, effets, ciel et soleil
   ▼
Précalcul de l'éclairage (GPU Lightmass d'abord, CPU en secours) + audit du bake
   │
   ├──► export three.js / WebXR ──► navigateur de bureau
   │                             ──► Quest Browser (ENTER VR)
   │                             ──► lien public (GitHub Pages)
   │                             ──► application Quest native (APK construit depuis le même viewer)
   │
   └──► builds Unreal (voie historique) : APK Quest, build web (WebGPU, sans VR)
```

Quelle sortie choisir :

| Sortie | Ce dont le visiteur a besoin | VR | Remarques |
| --- | --- | --- | --- |
| **Viewer three.js / WebXR** | un lien | oui, dans le Quest Browser | La voie recommandée. La lumière vient de votre bake Unreal. Quelques minutes d'export |
| **Application Quest issue du viewer** | l'APK installé sur le casque | oui, démarre en VR | La même page empaquetée en application : ni navigateur, ni internet |
| **APK Quest Unreal** | l'APK installé sur le casque | oui | Construit par Unreal. Builds plus longs |
| **Build web Unreal** | un lien | jamais | WebGPU, Chrome ou Edge sur ordinateur uniquement |

Ce qui passe depuis Twinmotion : la géométrie, les matériaux (textures, couleurs, répétitions), les caméras, les
decals, la végétation, la date et le lieu qui placent le soleil, l'image du ciel, les points d'effets (feu, fumée, eau,
pluie...). Ce qui ne passe pas : la météo, les saisons, le vent, les personnages et véhicules animés, l'étalonnage
colorimétrique de Twinmotion. WebShip ajoute son propre soleil et son propre ciel.

## 2. Installer WebShip

WebShip fonctionne sous **Windows 10 ou 11** avec **Unreal Engine 5.9**.

### Ce qu'il vous faut

| Quoi | Obligatoire ? | Pourquoi |
| --- | --- | --- |
| Unreal Engine 5.9 (Epic Games Launcher) | obligatoire | Les plugins sont compilés pour cette version |
| [Git](https://git-scm.com) | obligatoire | L'installateur et les mises à jour de la boîte à outils |
| [Node.js](https://nodejs.org) 22.12 ou plus récent (LTS) | obligatoire | L'export web : compression, traitement des lightmaps, serveur de prévisualisation local |
| [7-Zip](https://www.7-zip.org) | obligatoire une fois | Le script d'installation s'en sert pour décompresser l'outil de compression de textures |
| Carte NVIDIA RTX, 8 Go ou plus | recommandé | Bake rapide sur la carte graphique. Sans elle, WebShip calcule sur le processeur (plus lent) |
| Visual Studio 2022 avec **Game development with C++** | recommandé | Le premier bake GPU (environ 2 minutes, une seule fois), l'APK Quest Unreal, la recompilation des plugins pour une autre version du moteur |
| Google Chrome | facultatif | Captures d'écran de l'export et cartes d'imposteurs de la végétation |
| [FFmpeg](https://ffmpeg.org) | facultatif | Compresse les sons Twinmotion pour le web (environ 10 fois plus petits). Sans lui, les fichiers WAV d'origine sont livrés |
| Twinmotion **2027.1** | obligatoire | Partir d'une scène Twinmotion ou SketchUp. L'export `.tm` automatique pilote 2027.1 avec son interface en anglais ; dans une autre langue, exportez en Datasmith à la main |
| Blender 4.2 LTS ou plus récent | facultatif | Partir d'une scène `.blend` (chapitre 4 bis). L'installateur ajoute la dernière version de Blender s'il n'y en a aucune (celle qui est installée est gardée) avec le module WebShip for Blender |
| Android SDK, NDK et JDK 21 | facultatif | Uniquement pour l'APK Quest Unreal. La page web n'en a pas besoin |

**Pas encore de scène à vous ?** Téléchargez la [scène de la galerie G4](https://github.com/urbandronedesign/WebShip/releases/tag/g4-gallery-scene-1)
(Twinmotion 2027.1, 130 Mo) : une galerie et ses alentours, prête à exporter. Décompressez tout le dossier, puis ouvrez `G4_gallery.tm`.

### Installer sur une machine (une fois par PC)

**Le plus simple :** téléchargez [WebShip-Setup.cmd](https://github.com/urbandronedesign/WebShip/releases/latest/download/WebShip-Setup.cmd), double-cliquez dessus et répondez **Oui** à Windows. Une fenêtre (en
anglais) montre les anciennes installations et les projets de ce PC, supprime ceux que vous cochez et installe ou met à jour WebShip.

**Avec PowerShell :** téléchargez `Get-WebShip.ps1` depuis le dossier `Tools/install` du dépôt et lancez-le dans un
PowerShell administrateur (`powershell -ExecutionPolicy Bypass -File .\Get-WebShip.ps1`). Il télécharge la dernière boîte
à outils, la vérifie, la décompresse dans `C:\WebShip` (ou là où WebShip se trouve déjà sur ce PC) et lance l'installateur : les étapes 1 à 4 ci-dessous d'un coup. S'il est interrompu, relancez-le.
Sur un PC partagé, un compte administrateur peut installer pour les autres : ils trouvent les outils sans rien faire.

1. Téléchargez la boîte à outils, `WebShip-<version>-UE<engine>-Toolkit.zip`, depuis la page des versions (Releases) du
   dépôt WebShip. Elle contient les deux plugins (déjà compilés), le dossier `Tools` et la documentation.
2. **Débloquez le zip** avant de le décompresser : clic droit sur le zip ▸ **Propriétés** ▸ cochez **Débloquer** ▸
   **OK**. Sans cela, Windows peut refuser d'exécuter les scripts.
3. **Décompressez-le** dans un chemin court et durable, par exemple `C:\WebShip`. Chaque projet pointe vers ce dossier :
   ne le laissez pas dans Téléchargements et ne le déplacez pas ensuite.
4. **Lancez l'installateur** dans un PowerShell administrateur (il copie le plugin dans le dossier du moteur) :

   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\WebShip\Tools\install\Install-WebShip.ps1
   ```

Il affiche une ligne par vérification, `[ OK ]`, `[WARN]` (facultatif, absent), `[FAIL]` (obligatoire, absent, avec la
marche à suivre) ou `[TODO]` (à faire par vous), et se termine par `WEBSHIP_INSTALL PASS` ou `WEBSHIP_INSTALL FAIL`.
Relancez-le quand vous voulez : il saute ce qui est fait. `-CheckOnly` fait le bilan sans rien changer, `-Role BuildNode`
prépare un nœud de calcul, `-Update` remplace le plugin du moteur par une version plus récente, `-SkipWinget` n'installe
rien avec winget. `-WaitForEpic 240` attend jusqu'à 240 minutes la fin des téléchargements de l'Epic Games Launcher ;
`-UnrealInstaller <UnrealEngineInstaller.msi>` installe Unreal 5.9 sans clic (l'installateur hors ligne d'Epic, depuis
l'Epic Developer Portal).

Ce qu'il fait, dans cet ordre :

1. Vérifie Windows 11, la carte NVIDIA RTX (8 Go ou plus) et son pilote, et 100 Go d'espace disque libre.
2. Cherche **Unreal Engine 5.9** et **Twinmotion 2027.1**. Ce qui est déjà installé est gardé (toute version 5.9). Twinmotion
   **2027.1** est obligatoire : une version plus ancienne reste installée mais ne compte pas, et l'installateur échoue tant
   que 2027.1 n'est pas là. Installez-le avec le Launcher sur une machine et lancez-y l'installateur avec
   `-ShareTwinmotion` : les autres machines le reçoivent alors par copie depuis le dossier de données partagé, sans clic
   (INSTALL.md, « Twinmotion with no click »). S'il en manque un, il lance l'installateur hors ligne d'Epic si
   vous en avez fourni un ; sinon il installe et ouvre l'**Epic Games Launcher**, et la ligne dit où cliquer (le
   Launcher ne peut pas les installer sans vous). Connectez-vous, installez, ouvrez Twinmotion une fois, puis relancez
   l'installateur.
3. Installe avec winget ce qui manque : Git, Node.js LTS, 7-Zip, Google Chrome, Android platform-tools, FFmpeg, Blender
   (facultatif ; un Blender installé est gardé), puis installe le module WebShip for Blender dans chaque Blender 4.2 ou plus récent trouvé.
4. Vérifie la boîte à outils (`Tools\webship.ps1`).
5. Copie le plugin dans `Plugins\Marketplace\WebShip` du dossier du moteur et note sa version. Seule une boîte à outils
   de version (release) contient le plugin compilé. Elle copie aussi le modèle de projet **WebXR (WebShip)** dans
   `Templates\TP_WebXR_BP`, à côté du dossier du moteur (chapitre 4).
6. Lance `Tools\setup-pc.ps1` : les paquets three.js, le compresseur de textures (KTX-Software) et le débruiteur de
   lightmaps (Open Image Denoise).
7. Indique l'état du correctif GPU Lightmass (construit au premier bake GPU ; inutile depuis le correctif 5.9 du 14/12/2026).
8. Nœud de calcul seulement : vérifie Docker Desktop et affiche les étapes du compte à ouverture de session automatique
   (il ne change aucun réglage de connexion).
9. Écrit `%ProgramData%\WebShip\machine.json` (les dossiers du moteur, des projets et des données de ce PC : les scripts
   y prennent leurs valeurs par défaut), crée `C:\WebShipData` (`inbox`, `jobs`, `out`, `machines`) et le **rapport de
   machine**.

**Le rapport de machine** est `C:\WebShipData\machines\<ordinateur>.html` : versions (WebShip, Unreal, Twinmotion,
Node.js, GPU et pilote), chemins et espace libre, PASS ou FAIL par ligne. `index.html` dans le même dossier liste tous les
rapports qui s'y trouvent : un coup d'œil dit si tous les PC ont les mêmes versions.

**Sans scripts**, faites la même chose à la main, dans le même ordre : la procédure pas à pas est la section « By hand »
de `Docs/INSTALL.md` dans le dépôt. Autres téléchargements de la page des versions : `WebShip-<version>-UE<engine>.zip`
contient le plugin d'éditeur seul (les entrées d'export, de bake et de build échouent alors, car elles ont besoin du
dossier `Tools`), et `WebShipXR-<version>-UE<engine>.zip` le plugin VR de l'APK Quest Unreal (déjà inclus dans la boîte à
outils).

### Ajouter WebShip à un projet

- **Depuis une scène Twinmotion ou SketchUp :** WebShip crée le projet pour vous, plugin déjà relié (chapitre 4).
- **Un projet Unreal existant :** fermez son éditeur, puis :

```powershell
C:\WebShip\Tools\install-into-project.ps1 -Project D:\Projects\MyProject
```

Le plugin est relié au projet par un lien (tous les projets partagent une seule copie, donc une mise à jour les touche
tous) et activé pour l'éditeur seulement : il ne se retrouve jamais dans un build. Si vous transmettez le projet, son
destinataire installe WebShip lui aussi.

### Vérifier que tout fonctionne

1. Ouvrez le projet. L'**Output Log** (journal de sortie) affiche `WebShip: toolsets registered`.
2. Un menu **WebShip** apparaît dans la barre de menus de l'éditeur, et un bouton **WebShip** dans la barre d'outils du
   Level Editor.
3. **WebShip ▸ Setup ▸ Check setup (doctor)** (vérifier l'installation) liste chaque prérequis en OK, WARN ou FAIL.
   Chaque ligne FAIL dit ce qui manque. Les lignes « three.js: ... » concernent l'export web.

### Mettre à jour et désinstaller

- **Mise à jour :** fermez tous les éditeurs qui utilisent WebShip, renommez l'ancien dossier (`C:\WebShip-old`),
  décompressez la nouvelle version au même endroit, relancez `Install-WebShip.ps1 -Update`. Les projets la prennent en compte sans
  rien refaire ; leurs réglages et exports restent dans le dossier `WebShip` de chaque projet.
- **Désinstaller d'un projet :** `install-into-project.ps1 -Project <dossier> -Uninstall` (éditeur fermé). Seul le
  lien est supprimé, jamais vos fichiers.
- **Nettoyer un PC** (anciennes installations, projets) : double-cliquez sur `Tools\install\WebShip-Setup.cmd`, ou lancez `Tools\install\Clean-WebShip.ps1` dans un PowerShell administrateur. Il
  affiche ce qu'il a trouvé et ne supprime que ce que vous choisissez, définitivement.

## 3. WebShip dans l'éditeur Unreal

### Le menu WebShip

Le menu **WebShip** de la barre de menus compte sept sections. Chaque entrée a une infobulle qui explique son rôle.

| Section | Entrées |
| --- | --- |
| **three.js / WebXR** | Export for three.js / WebXR (and preview) · Preview three.js in the browser · Preview three.js on Quest (Browser, WebXR) · Preview three.js on Quest (network, no cable) · Prepare web site folder (GitHub Pages)... |
| **Light baking** (précalcul de l'éclairage) | Bake audit: what to keep out of the light bake · Apply bake audit advice · Open last bake audit report · Equalise lightmap density · Open lightmap quality report · Open bake report · Test bake (headless): copy the command · Lighting preset: (cinq préréglages) · Remove Twinmotion lighting... · Bake lighting now (in the editor) |
| **Grab and variants** (saisie et variantes) | Make selected objects grabbable · Make selected objects not grabbable · Add variant group from selection (object + materials) · Undo last grab / variant change · Edit variants.json (rename groups, options, wildcards) |
| **Setup** (configuration) | Open WebShip panel · New project from Twinmotion / SketchUp... · Import Twinmotion project into this project... · Import Datasmith file into this project... · Import Blender scene into this project... · Prepare the scene (optimize, light, bake)... · Check setup (doctor) · Rebuild panel (reset design) · Rebuild Niagara library |
| **Meta Quest 3** | Set up project for Quest... · Set up VR for this map · Build Quest APK (Development) · Build Quest APK (Shipping) · Install and launch on Quest · Check Quest connection |
| **Web** | Build web (Development) and play · Build web (Shipping) · Play last web build |
| **Help** (aide) | Open output folder · Open WebShip guide · Guide WebShip (français) · Open guide in web browser |

Les résultats courts s'affichent en notification dans un coin de l'éditeur, puis disparaissent. Les erreurs, et les
résultats qui demandent une action (une commande à coller, un redémarrage), restent affichés dans une boîte de
dialogue. Les actions longues montrent une barre de progression. Exports et builds tournent dans leur propre fenêtre de
console : vous pouvez continuer à travailler dans l'éditeur.

### Le panneau WebShip

Ouvrez-le avec le bouton **WebShip** de la barre d'outils, ou **WebShip ▸ Setup ▸ Open WebShip panel**. C'est un onglet
de l'éditeur, à ancrer où vous voulez, qui suit le thème de l'éditeur. L'action principale de chaque carte est le
bouton mis en évidence. Un bouton grisé explique pourquoi au survol. La ligne d'état, en bas, signale quand un build
tourne et quand il est terminé.

| Onglet | Ce qu'il montre | Boutons |
| --- | --- | --- |
| **Start** (démarrer) | Tout le parcours en six étapes numérotées : import, zone de meilleure qualité, préparation et bake, rendu et lumière, export web, casque. Chacune indique où elle en est (chapitre 4) | **Import Datasmith file...**, **Use selection**, **Show area**, **Automatic**, **Prepare the scene**, **Resume**, **Lighting and bake**, **Open reports**, **Export + preview**, **Preview in browser**, **Show on Quest (network)** |
| **Setup** | Le projet, sa map, s'il est configuré pour le Quest ; une ligne d'état pour l'export WebXR, le build web Unreal, l'application Quest et le casque (vert prêt, jaune avertissement, rouge bloque un build, gris facultatif et non configuré). Pour le WebXR, seule la première ligne compte | **Details**, **Check again**, **Install missing tools...** (ce qui manque à l'export WebXR sur ce PC), **Set up project for Quest...**, **Open output folder** |
| **WebXR (three.js)** | Le dernier export : taille, date, map, groupes de variantes, objets saisissables | **Export + preview**, **Preview in browser**, **Preview on Quest**, **Web site folder...** |
| **Quest APK** | Le dernier APK Quest Unreal ; un choix Development / Shipping | **Build APK**, **Install and launch**, **Check connection** |
| **Web** | Le dernier build web Unreal ; un choix Development / Shipping | **Build web**, **Play last build** |
| **VR interaction** | Si l'APK Quest contient la saisie et les variantes à jour | **Make grabbable**, **Not grabbable**, **Add variant group**, **Edit variants.json**, **Set up VR** |
| **Audits & Baking** | Cinq cartes : **Lighting** (éclairage), **Bake lighting** (avec ses **GPU Lightmass settings**), **Bake audit**, **Last bake** (dernier bake), **Test bake and lightmap quality** | **Apply lighting**, **Save settings**, **Reset to quality**, **Bake lighting**, **Run bake audit**, **Apply fixes**, **Open reports** |
| **Guide** | Ce manuel, dans l'éditeur | aucun |

L'onglet **Guide** affiche ce manuel. En haut de la page, le sélecteur **English / Français** change la langue.
Pour l'ouvrir :

- **WebShip ▸ Help ▸ Open WebShip guide** ouvre le panneau sur son onglet **Guide**, dans la langue de l'éditeur (en français si l'éditeur est en français, sinon en anglais).
- **WebShip ▸ Help ▸ Guide WebShip (français)** l'ouvre directement en français.
- **WebShip ▸ Help ▸ Open guide in web browser** (ouvrir dans le navigateur) affiche les deux langues dans votre navigateur web, une page à garder, imprimer ou envoyer (enregistrée dans le dossier `Saved/WebShip/guide` du projet).

Quand une mise à jour de WebShip ajoute des éléments au panneau (par exemple la ligne **Backdrop** ou les réglages GPU
Lightmass), un panneau construit auparavant ne les a pas encore : l'Output Log indique ce qui manque.
**WebShip ▸ Setup ▸ Rebuild panel (reset design)** (reconstruire le panneau) les ajoute. Comme cela annule les
retouches faites dans le designer UMG, une confirmation est demandée.

### Où vont les fichiers

| Dossier | Contenu |
| --- | --- |
| `<Project>\WebShip\intake.json` | Les réglages WebShip du projet (chapitre 13) |
| `<Project>\WebShip\reports\` | Un rapport par étape : import, plan, matériaux, éclairage, audit du bake, rapport de bake, qualité des lightmaps, bakes de test |
| `<Project>\WebShip\three\` | L'export web (`ExportReport.txt` liste chaque étape et son résultat) |
| `<Project>\WebShip\variants.json` | Les objets saisissables et le menu des variantes |
| `<Project>\Saved\WebShip\` | Journaux, dossier du site web, APK et builds web Unreal (**Open output folder**) |

## 4. De Twinmotion ou SketchUp à Unreal

Unreal ne lit pas les fichiers `.tm` et Twinmotion ne se pilote pas par script : vous lancez une fois l'exporteur de
Twinmotion, WebShip fait le reste.

### Créer le projet

1. Lancez l'import : **WebShip ▸ Setup ▸ New project from Twinmotion / SketchUp...** depuis n'importe quel projet
   équipé de WebShip, ou dans PowerShell :

   ```powershell
   C:\WebShip\Tools\tm-intake.ps1 -Tm "D:\Scenes\MyScene.tm" -Projects D:\Projects
   ```

   Sans `-Tm`, un sélecteur de fichier s'ouvre. `-Projects` est le dossier où créer le projet ; `-Name` lui donne un
   autre nom.
2. **Un modèle SketchUp** (`.skp`) : Twinmotion démarre vide, le chemin du modèle dans le presse-papiers. Cliquez sur
   **Import**, collez avec **Ctrl+V**, **Open**, **Import**. Une fois l'import terminé, WebShip place le dossier d'export
   dans le presse-papiers : passez à l'étape 3.
3. Twinmotion ouvre la scène, le **dossier** d'export dans le presse-papiers. Dans Twinmotion, choisissez
   **File ▸ Export to Datasmith file ▸ Optimized**. Cliquez dans la barre d'adresse, collez (**Ctrl+V**), validez avec
   Entrée (vous êtes alors dans le dossier), saisissez le nom du projet comme nom de fichier, **Save**.
4. Patientez. WebShip détecte la fin de l'export, le vérifie (fichiers manquants, maillages énormes, decals, vitrages),
   crée le projet Unreal, le compile (quelques minutes la première fois), importe la scène dans `/Game/Maps/<Name>` et
   ouvre le rapport d'import.

### Le modèle de projet WebXR

Au lieu de l'import ci-dessus, vous pouvez partir d'un projet vide déjà réglé pour WebShip.

1. Dans le navigateur de projets d'Unreal, choisissez **New Project ▸ WebShip ▸ WebXR (WebShip)** (il est aussi sous
   **Architecture**). La tuile **WebShip** apparaît une fois l'installateur passé (chapitre 2) ; redémarrez Unreal s'il
   était ouvert.
2. Le nouveau projet a déjà ce qu'il faut à un projet WebShip : l'**éclairage précalculé** (lightmaps, ni Lumen ni
   Nanite), une carte de départ avec une petite **scène de test** (un pavillon de formes simples sur un sol) sous le **ciel de
   jour** en **fond HDRI** projeté au sol (précalculez-la et exportez-la pour voir toute la chaîne marcher ; le test machine,
   `Tools\install\Test-WebShipMachine.ps1`, fait exactement cela), les outils d'import **Datasmith**, et aucun C++ (pas
   besoin de Visual Studio). **Fab y est désactivé**, car un plugin Fab mis à jour par le Launcher d'Epic Games
   séparément du moteur empêche Unreal de démarrer (chapitre 15).
3. À la première ouverture du projet, le panneau WebShip s'ouvre aussi et dit quoi faire : amenez votre scène. Il ne
   s'affiche qu'une fois ; après le premier import, il ne revient plus.
4. Amenez la scène dans **ce** projet, par **WebShip ▸ Setup** :
   - **Import Twinmotion project into this project...** choisit un fichier `.tm`. WebShip l'exporte **tout seul** depuis
     Twinmotion, dans une fenêtre de console à part, puis importe le résultat ici. Enregistrez votre scène et fermez
     Twinmotion avant, et ne touchez pas à la souris pendant qu'il clique (environ une minute). Il travaille sur une
     copie de votre `.tm`. Recommencez après une modification : la scène arrive dans une nouvelle map (`<nom>_2`),
     l'ancienne reste.
   - **Import Datasmith file into this project...** choisit un fichier `.udatasmith` déjà exporté. Gardez ses dossiers
     `_Assets` et `Content` à côté.

   Les deux font les mêmes vérifications qu'un nouveau projet créé par l'import (fichiers manquants, maillages énormes,
   decals, vitrages) et écrivent le même rapport d'import.

**Si WebShip dit que la scène est peut-être trop lourde.** Avant l'import, il compare la scène à la mémoire libre de
votre PC. Si elle risque de ne pas tenir, une fenêtre nomme les groupes les plus lourds (souvent des arbres) et demande
**Import it anyway?** (importer quand même ?). Répondez **Non**, masquez ces groupes dans Twinmotion (les objets masqués
ne sont pas exportés), enregistrez, puis exportez et importez de nouveau. La quantité est une estimation grossière. Si
vous répondez Oui et que la mémoire manque, Unreal se ferme et l'import est perdu.

**Pendant que Twinmotion exporte.** Le pilote actionne l'exporteur de Twinmotion, **File ▸ Export to Datasmith file ▸
Optimized**, à votre place : **il déplace la souris et tape au clavier**. Ne touchez ni à la souris ni au clavier
pendant quelques minutes, et n'ouvrez aucun autre programme par-dessus Twinmotion. Le `.tm` d'origine n'est jamais
ouvert : le pilote travaille sur une copie.

**Si une étape échoue** (Twinmotion affiche une fenêtre que le pilote ne connaît pas, ou l'interface a changé), le pilote
n'abandonne pas : il vous demande de cliquer **vous-même** **File ▸ Export to Datasmith file ▸ Optimized**, remplit la
boîte d'enregistrement, vérifie le résultat et poursuit l'import. Ses captures d'écran sont dans
`<Project>\WebShip\twinmotion_export\<Name>\_driver`.

La suite de la préparation est la même que pour un projet créé par l'import (section suivante).

### L'onglet Start : de l'export au casque avec des boutons

Le premier onglet du panneau WebShip contient tout le parcours, une carte par étape. Un bouton grisé dit ce qu'il attend.

1. **Import the scene** (importer la scène). Dans Twinmotion 2027.1, exportez à la main : **File ▸ Export to Datasmith
   file ▸ Optimized**, dans un dossier qui contient un dossier vide nommé `Content`. Cliquez ensuite sur **Import Datasmith
   file...** et choisissez le fichier `.udatasmith`.
2. **Best-quality area** (zone de meilleure qualité). Le détail complet, les collisions et les lightmaps nettes sont
   gardés dans cette zone ; autour, les objets sont simplifiés. Trois façons de la définir :
   - **Dans Twinmotion :** placez une **boîte** autour du bâtiment (Objets ▸ Primitives) et nommez-la `WebShip_Area_15m`.
     Le nombre est la marge en mètres que WebShip ajoute autour de la boîte ; sans nombre, la boîte est la zone.
     L'import lit la boîte, puis la retire de la scène Unreal. Gardez-la visible au moment de l'export.
   - **Dans Unreal :** sélectionnez le bâtiment, saisissez une marge, cliquez sur **Use selection**. Si la
     scène contenait une boîte Twinmotion, WebShip demande confirmation avant de remplacer sa zone.
   - **Automatic :** WebShip choisit d'après les caméras ou toute la scène.

   **Choisissez où commence la visite (conseillé).** Glissez un **Player Start** (Place Actors ▸ Basic) sur le sol à
   l'endroit où le visiteur doit apparaître, flèche bleue vers la première vue, avant de cliquer sur Prepare. WebShip
   le garde, et vous prévient s'il est hors de la zone. Sans boîte ni sélection, il aide aussi WebShip à choisir la zone.

   **Show area** la dessine dans la vue, vue de dessus. Le **reduced ring** (anneau réduit) est la distance autour de la
   zone où les objets sont gardés mais simplifiés ; au-delà, ils sont simplifiés au maximum.
3. **Prepare and bake** (préparer et précalculer). Choisissez la qualité du bake et cliquez sur **Prepare the scene**.
   WebShip enregistre votre travail, **ferme Unreal**, lance toutes les étapes ci-dessous dans sa propre fenêtre, puis
   rouvre Unreal et dit comment cela s'est passé. Si une étape a échoué, la carte donne son nom et la raison : corrigez,
   puis cliquez sur **Resume**.
4. **Look and light** (rendu et lumière). Vérifiez les matériaux, le point de départ et les lampes. Après une
   modification : **Bake lighting**, puis enregistrez la map.
5. **Web export** (export web). **Export + preview** crée la scène web et l'ouvre dans le navigateur.
6. **Headset** (casque). **Show on Quest (network)** ouvre une fenêtre avec l'adresse à saisir dans le navigateur du
   Quest. Le casque et le PC doivent être sur le même réseau. Acceptez l'avertissement de certificat (**Advanced ▸
   Proceed**), puis **ENTER VR**.

**La zone est fixée une fois la scène préparée,** car les objets situés en dehors ont été simplifiés. Pour la changer,
exportez de nouveau depuis Twinmotion sous un autre nom et importez ce fichier.

### Ce que fait Prepare

Le bouton **Prepare the scene** lance ces étapes. Pour les lancer sans le panneau, fermez l'éditeur du projet et
utilisez PowerShell (le chapitre 14 liste les étapes) :

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all
```

| Étape | Ce qu'elle fait pour vous |
| --- | --- |
| **Plan** | Détermine le type de scène (intérieur, extérieur, grand site, produit) et jusqu'où optimiser pour tenir les budgets. Lecture seule ; les raisons sont dans `plan.md` |
| **Optimize** | Zones, niveaux de détail, maillages énormes allégés, matériaux identiques fusionnés, élagage de la végétation |
| **Materials** | Les matériaux Twinmotion deviennent des matériaux WebShip légers aux mêmes textures et valeurs ; règle des vitrages ; vos réaffectations de matériaux (chapitre 5) |
| **Impostors** | La végétation lointaine devient des cartes texturées (chapitre 8) |
| **Lighting** | Ciel, soleil, exposition, volume de bake (chapitre 6) |
| **Audit** | L'audit du bake, qui corrige ce qu'il peut corriger sans risque (chapitre 7) |
| **Effects** | Feu, fumée, eau et météo placés d'après les points d'effets Twinmotion (chapitre 8) |
| **Start** | Le point de départ : le vôtre si vous en avez placé un, sinon sous une caméra Twinmotion ou à l'endroit le plus dégagé du sol |
| **VR** | Le mode de jeu Quest et la zone de téléportation |
| **Ship** | Une copie optimisée de la map pour les builds, seulement si vous travaillez avec des objets séparés (chapitre 13, `prep_stage`) |
| **Bake** et **Bake report** | Le précalcul de l'éclairage et son compte rendu (tous les types de scène) |

`all` s'arrête à la première étape en échec ; corrigez le problème puis reprenez avec `-From <étape>`. Un intérieur
demande environ 30 à 45 minutes, l'essentiel pour le bake.

**Le type de scène.** Si WebShip se trompe, fixez-le vous-même dans `intake.json` : `"profile": "interior"` et
`"profile_source": "user"`, puis relancez l'étape Plan. Tous les types de scène sont précalculés. Pour garder une scène en plein air sans
bake (soleil et ciel dynamiques), ajoutez `"exterior_mode": "dynamic"` sous `"lighting"`.

**Contrôlez le rendu** dans l'éditeur : dans l'Outliner, clic droit sur une caméra Twinmotion ▸ **Pilot**.

## 4 bis. Préparer une scène Blender

Une scène construite dans Blender suit le même chemin qu'une scène Twinmotion : la même préparation, le même bake, la même
page web et la même application Quest. Seule l'entrée change. Ce chapitre s'adresse à la personne qui construit la scène
dans Blender ; le reste du manuel commence une fois la scène dans Unreal.

### Ce que WebShip prend dans Blender

WebShip ne lit pas le `.blend` lui-même. Le module **WebShip for Blender**, qui tourne dans Blender, écrit la scène en **USD**
avec ses textures, plus un petit fichier compagnon, `webship_blender.json`, pour ce que l'USD ne transporte pas (rôles,
valeurs des lampes, sons, matériaux cuits, tailles de lightmap). WebShip importe l'USD dans Unreal en objets statiques
ordinaires, utilise les UV de lightmap faites par le module (voir UV de lightmap), convertit les lampes, et les étapes
habituelles prennent le relais.

- **Blender 4.2 LTS ou plus récent.** En 4.2, l'exporteur écrit les objets répétés (la même chaise vingt fois) comme des
  copies séparées : la scène fonctionne, mais les fichiers sont plus gros et l'import plus lent. Un Blender plus récent
  garde un seul objet placé plusieurs fois.
- Le module **n'enregistre jamais votre `.blend`** : il travaille sur une copie en mémoire et remet tout en place.
- Non repris : l'animation, le lien direct Blender-Unreal, les effets propres au rendu Blender (volumes, bloom EEVEE),
  Grease Pencil, les simulations. Les objets rigués ou en courbes sont figés (voir plus bas).

### Installer le module

`Install-WebShip.ps1` s'en charge (chapitre 2) : il installe Blender avec winget s'il manque, et place le module dans
chaque Blender 4.2 ou plus récent trouvé. Rien à faire si vous avez lancé l'installateur. Si quelqu'un d'autre l'a
lancé en administrateur sur ce PC, cochez **WebShip** une fois dans Blender : **Edit ▸ Preferences ▸ Add-ons**.

À la main, pour un Blender :

1. Construisez le paquet depuis le dossier du module dans la boîte à outils (le zip doit contenir `blender_manifest.toml`
   à sa racine) :
   `blender -b --command extension build --source-dir C:\WebShip\Tools\blender\webship_export --output-filepath webship_export.zip`
2. Dans Blender : **Edit ▸ Preferences ▸ Get Extensions**, ouvrez le menu fléché en haut à droite, **Install from Disk**,
   choisissez le zip.

### Exporter depuis Blender

Dans la vue 3D, ouvrez la barre latérale (**N**) et l'onglet **WebShip**. Choisissez un **dossier de sortie** et appuyez sur
**Export for WebShip**. Un message indique ce qui a été exporté, figé, et combien de cartes UV ont été ajoutées.

Le dossier reçoit : `<scène>.usdc`, `textures/`, `audio/` (sons des haut-parleurs), `webship_blender.json`, et
`export_report.md` / `export_report.json` (ce qui a été cuit, figé, doté d'une carte UV ou ignoré : à lire).

Sans ouvrir Blender (ce que fait le batch), le même export tourne en mode headless ; `-Y` empêche les scripts d'un `.blend`
téléchargé de s'exécuter tout seuls :

```powershell
blender -b -Y D:\Scenes\Loft.blend --python C:\WebShip\Tools\blender\export_blend.py -- --out D:\Exports\Loft
```

Options après `--` : `--scene <nom>`, `--no-bake` (pas de cuisson des matériaux), `--bake-variants N`,
`--bake-cache <dossier>`, `--bake-device AUTO|GPU|CPU`, `--lightmap-settings <interior|exterior|large_site|product ou un
profil .json>`, `--no-lightmap-uvs` (voir UV de lightmap plus bas). La dernière ligne affichée est
`WEBSHIP_BLENDER_EXPORT PASS` ou `FAIL` avec la raison.

### L'aspect de la scène sur le web

La page web montre une scène Blender **telle que Blender l'affiche** : l'export relève la gestion des couleurs de la
scène (**Propriétés du rendu ▸ Gestion des couleurs** : transformation d'affichage comme Standard, Filmic ou AgX, look,
exposition, gamma, courbes, balance des blancs) et Blender lui-même la transforme en une petite table de couleurs,
`look_lut.png`, que la visionneuse applique à chaque pixel, sur ordinateur comme dans le casque. La luminosité est
l'exposition de Blender, fixe, comme dans votre rendu : l'exposition automatique de la visionneuse est coupée pour ces
scènes. Les scènes Twinmotion et Unreal gardent leur rendu filmique habituel.

- Réglez dans Blender l'aspect voulu avant d'exporter ; rien à régler dans WebShip.
- **Le compositeur n'est pas reproduit** (glare, vignettage, nœuds d'étalonnage) : le rapport d'export liste ce qu'il a
  trouvé. Étalonnez plutôt avec la transformation d'affichage, le look et les courbes si la page web doit le montrer.
- Pour comparer avec l'ancien rendu, ajoutez `?look=aces` à l'adresse de la page ; `?autoexp=1` rétablit l'exposition
  automatique.
- Un export fait avant cette fonction n'a pas d'aspect : exportez à nouveau, ou lancez `Tools\blender\look_blend.py`
  sur le `.blend` (Tools/blender/README.md).

### Que faire dans Blender

- **Unités métriques.** Réglez le système d'unités de la scène sur Metric, échelle 1 (**Scene Properties ▸ Units**) et
  modélisez à l'échelle réelle : la taille du visiteur, les portes et la téléportation en dépendent.
- **Principled BSDF quand c'est possible.** Un Principled BSDF alimenté par des textures image part tel quel, et c'est ce que
  le viewer rend le plus fidèlement. **Tout autre matériau est cuit automatiquement** : le module le rend dans Cycles en
  textures simples (couleur, rugosité, métal, normales, émission, opacité) et exporte un matériau Principled qui les
  utilise. Inutile de reconstruire d'anciens réseaux de nœuds. À savoir :
  - Une fermeture brillante (Glossy) devient **métal seulement si sa couleur est claire** ; un plastique noir brillant reste
    du plastique, un chrome est du métal.
  - La **variation par objet** (un nœud qui utilise le Random, la Location ou la Color de l'objet, ou un attribut) est
    conservée en 4 variantes au plus par groupe d'objets identiques, chacune cuite une fois ; les collections instanciées
    reçoivent une copie par variante. Augmentez avec `--bake-variants` si quatre ne suffisent pas.
  - Les cuissons sont gardées en cache : un second export de la même scène est bien plus rapide.
  - Un matériau qui ne peut pas être cuit (pas d'UV pour cuire, un volume) retombe sur sa couleur de base et figure dans le
    rapport.
- **Cartes UV.** Un maillage qui n'en a pas en reçoit une automatiquement (smart UV project) ; la cuisson et les lightmaps
  en ont besoin. Faites les vôtres là où la disposition de la texture compte.
- **Rigs, shape keys, hooks, lattices, courbes, texte.** Ils sont **figés** à l'image courante en maillages simples (les
  armatures et lattices sont laissés de côté). L'animation n'est pas exportée : placez d'abord la scène à l'image voulue.
- **Bibliothèques liées.** Si le `.blend` lie d'autres fichiers (une bibliothèque d'assets liée) et que l'un est introuvable,
  l'export **s'arrête** avec la liste des fichiers manquants : retrouvez-les, ou **File ▸ External Data ▸ Find Missing
  Files**, puis exportez à nouveau. Rien n'est exporté à moitié.
- **Caméras.** Toutes les caméras sont exportées. La **caméra active** de la scène est le point de départ ; les autres
  deviennent des arrêts de visite. Placez-la où le visiteur doit se tenir, à hauteur d'yeux.
- **Haut-parleurs.** Les objets **Speaker** de Blender (avec un son, empaqueté ou sur disque) deviennent des sons
  d'ambiance : le fichier est copié dans le projet, joué dans le viewer web et l'application Quest, et s'éteint à la
  distance maximale du haut-parleur (15 m si elle n'est pas réglée). Un haut-parleur sans son est signalé et ignoré. Utilisez
  du WAV pour le son que vous voulez aussi entendre dans l'éditeur Unreal.
- **Objets masqués.** Les objets masqués dans la vue ou désactivés pour le rendu ne sont pas exportés.

### UV de lightmap

La lumière cuite est rangée dans une seconde carte UV sans parties qui se chevauchent : les **UV de lightmap**. Le module
la fabrique à l'export, sous le nom **wsLightmap** sur chaque maillage, et l'import de WebShip l'utilise comme canal de
lightmap dans Unreal au lieu d'en générer un. La lumière est alors cuite dans la disposition faite dans Blender (par
Lightmass aujourd'hui, par Cycles ensuite), et la même disposition arrive jusqu'à la page web.

- **Taille.** Chaque maillage reçoit une résolution de lightmap tirée de la densité de texels du profil de scène, la règle
  de l'étape d'éclairage de WebShip (intérieur : murs et sols de 2 m ou plus à 16-40 texels par mètre, objets plus petits
  à 8-20). Les parties sont tenues à **2 texels d'écart** à la plus petite taille que reçoit une copie de ce maillage, et le
  résultat est vérifié texel par texel, dans Blender puis sur l'USD exporté.
- **Les objets placés plusieurs fois partagent une seule disposition** (vingt chaises, une carte UV de lightmap).
- **Les modificateurs qui copient des faces** (Array, Mirror, Solidify, Geometry Nodes, Boolean...) empileraient les copies
  au même endroit : ces objets sont figés à l'export pour que chaque copie ait sa place. Subdivision et modificateurs de
  déformation restent ; une Subdivision Surface est exportée **appliquée à son niveau Render** (ce que Cycles rend) : un
  niveau Render élevé ajoute des triangles à la scène web, baissez-le sur les petits objets si le rapport d'import en
  montre trop.
- **Comment une disposition est faite.** Chaque maillage est essayé de plusieurs façons (un dépliage automatique, sa
  propre carte UV de texture réorganisée, un carré par face) et la disposition propre qui occupe le plus le carré
  l'emporte. Un maillage fait de centaines de petits morceaux (du texte, une feuille froissée) reçoit plus de texels
  quand ses morceaux en ont besoin.
- **Les maillages de bibliothèques liées** sont exportés depuis une copie locale (les fichiers de la bibliothèque ne sont
  pas touchés).
- Un maillage que le module ne sait pas disposer proprement ne reçoit pas de wsLightmap : Unreal génère ses UV de lightmap
  comme avant, et le rapport d'export le liste sous **Lightmap UVs**.

Pour voir ou retoucher la disposition, appuyez sur **Make lightmap UVs** dans l'onglet **WebShip** (choisissez la densité
sous **Lightmaps** : Interior, Exterior, Large site, Product) : chaque maillage reçoit wsLightmap dans le fichier ouvert, à
regarder dans l'UV Editor, ajuster et enregistrer. L'export garde une wsLightmap toujours sans chevauchement à sa taille et
refait les autres. Ne nommez pas wsLightmap votre propre carte UV de texture.

Pour s'en passer : `--no-lightmap-uvs` à l'export headless (ou à `blender_intake.py`), ou `"blender_lightmap_uvs": false`
dans le bloc `"lighting"` d'`intake.json` avant l'import (les UV wsLightmap sont alors ignorées et Unreal génère tous les
canaux de lightmap).

### Cuire l'éclairage dans Cycles

Le module sait cuire l'éclairage de la scène elle-même (vos lampes, soleil, monde et portails émissifs) avec **Cycles**
dans des lightmaps qui utilisent la même disposition wsLightmap, et l'export web peut les livrer à la place de celles
d'Unreal (voir « Les lightmaps Cycles sur la page web » plus bas).

Dans l'onglet **WebShip**, choisissez les réglages sous **Bake** et appuyez sur **Bake lighting (Cycles)**. La cuisson tourne
dans un second Blender en arrière-plan, sur une copie enregistrée du fichier : votre scène n'est pas modifiée, vous pouvez
continuer à travailler, et la barre d'état montre l'avancement. Le résultat va dans `<dossier de sortie>\cycles`.

| Bake | Échantillons | Pour |
| --- | --- | --- |
| Scene render (par défaut) | ceux de votre rendu | la cuisson livrée, faite avec vos propres Render Properties, avec la direction de la lumière (ci-dessous) |
| Preview | 64 | un coup d'œil, juger la taille des lightmaps (quelques minutes) |
| Production | 512 | une qualité fixe, avec la direction de la lumière |
| Final | 2048 | la meilleure qualité fixe, avec la direction de la lumière |

**Scene render** cuit avec ce que vous avez réglé dans **Render Properties**, comme votre rendu F12 : les échantillons,
le périphérique (GPU ou CPU, et le type de GPU choisi dans les préférences de Blender), le débruitage activé ou non, les
chemins de lumière (rebonds total, diffus, brillant, transmission et transparence), les limitations (clamp), les
caustiques et Filter Glossy. Le panneau les affiche sous le choix ; on les change dans Render Properties, pas dans le
panneau. Deux différences avec un rendu : une cuisson n'a pas d'échantillonnage adaptatif, chaque texel prend donc votre
maximum d'échantillons (le seuil de bruit et le minimum servent aux rendus caméra seulement), et le débruitage est fait
par partie de lightmap par la cuisson elle-même, pas par le débruiteur du rendu. Avec Preview, Production ou Final, les
échantillons et le débruitage viennent du préréglage ; les chemins de lumière et les clamps sont toujours ceux de la
scène.

Ce qu'elle fait : chaque placement d'un objet reçoit son propre carré dans l'atlas, même quand vingt chaises partagent un
maillage et une disposition ; Cycles cuit la lumière reçue par chaque surface (sans la couleur de la surface : les
textures restent nettes) ; le résultat est débruité, les marges autour de chaque partie sont remplies pour qu'aucun noir
n'apparaisse sur les bords, et les texels enfouis dans d'autres objets (un pied de table dans le sol) sont remplis par
leurs voisins. Le verre, les lampes et les portails ne reçoivent pas de lightmap mais éclairent et ombrent toujours la
pièce. Les normal maps sont laissées de côté dans cette cuisson.

Production et Final enregistrent aussi **d'où vient la lumière** en chaque texel : Cycles cuit la lumière trois fois de
plus avec la surface un peu tournée (45 degrés) dans trois directions, et la différence dit de quel côté la lumière
penche. Sur la page web, un mur, un sol ou un bureau à normal map prend alors plus de lumière sur les reliefs tournés
vers elle et moins sur les autres, et les surfaces mates reçoivent un reflet doux venu de cette direction. La cuisson
prend environ trois fois plus de temps que la lumière seule (la salle de classe : 85 s au lieu de 28 s) et ajoute
environ 1 Mo au téléchargement.

Chaque partie d'un objet (chaque îlot de sa disposition de lightmap) est débruitée seule : aucune partie ne prend la
lumière de sa voisine dans l'atlas.

Les très petits objets (moins de 10 cm : punaises, pieds de chaise, boulettes de papier, petite quincaillerie) n'ont pas
de carré dans l'atlas : leur lumière est mesurée dans la même cuisson et gardée comme une couleur plus la direction d'où
elle vient ; ils restent éclairés par le haut et plus sombres dessous, et l'atlas garde ses texels pour les grandes
surfaces.

Le dossier `cycles` reçoit `lightmaps\WSLM_<n>.exr` (les atlas, linéaires), `WSLM_<n>_preview.png` (une version
visible), `WSLM_<n>_mask.png` (les texels couverts par une surface), `WSLM_<n>_dir.exr` (la direction de la lumière, en
Production et Final) et `bake.json` (le carré de chaque placement, les
réglages, les temps, le périphérique, les scores de qualité et les avertissements).

Sans ouvrir Blender :

```powershell
blender -b -Y D:\Scenes\Loft.blend --python C:\WebShip\Tools\blender\bake_blend.py -- D:\Exports\Loft\bake_job.json
```

Le fichier de tâche nomme au moins le dossier de sortie : `{"out_dir": "D:\\Exports\\Loft\\cycles"}` (les réglages
de rendu de la scène) ou `{"out_dir": "...", "preset": "production"}` ; les autres clés (`atlas_max`, le plus grand côté
d'atlas, 2048 par défaut ; `texel_budget` ; `lightmaps`, le profil de densité ; `device` ; `compute_type`, le type de GPU :
un Blender en arrière-plan ne lit pas vos préférences) sont listées dans `Tools\blender\README.md`. La dernière ligne
est `WEBSHIP_BLENDER_LIGHTBAKE PASS` ou `FAIL` avec la raison. La cuisson utilise la carte graphique quand il y en a une
(OptiX, sinon CUDA) et dit laquelle ; `bake.json` note les échantillons, chemins de lumière et clamps utilisés et d'où
vient chacun.

### Les lightmaps Cycles sur la page web

Pour livrer la lumière de Cycles au lieu de celle d'Unreal, choisissez le cuiseur dans le `WebShip\intake.json` du projet
(à modifier avec un éditeur de texte qui enregistre en UTF-8 sans BOM) :

```json
"lighting": { "baker": "cycles", "cycles": { "preset": "scene" } }
```

`"scene"` (ce qu'écrit aussi un import Blender, et ce que veut dire un préréglage absent) cuit avec les réglages de rendu
que l'export du module a notés dans `webship_blender.json` ; `"preview"`, `"production"` ou `"final"` prennent ce
préréglage à la place.

La valeur par défaut reste `"lightmass"` pour l'instant. Avec `"cycles"`, l'export web gagne une étape, **cyclesmaps**,
juste après l'export de la scène éclairée : elle lance la cuisson dans Blender quand il n'y en a pas encore ou quand le
`.blend` ou les réglages `cycles` ont changé (dans `<projet>\WebShip\cycles\`), puis place les lightmaps Cycles dans la
scène exportée, au format de lightmap d'Unreal : la page web et l'app Quest les affichent sans autre changement. Il faut
le `.blend` d'origine (`source_blend`, écrit par l'import Blender, ou `"blend"` dans `"cycles"`) et Blender 4.2 ou plus
récent. Quand la scène a été exportée avec le module, la cuisson reprend les UV de lightmap de l'export et s'épargne
l'essentiel de ce travail.

Chaque objet du niveau Unreal est apparié à son carré Cycles par sa position, sa forme et ses UV de lightmap. Un objet
qui ne correspond pas (par exemple un objet dont Unreal a fait lui-même les UV de lightmap) garde sa lightmap Unreal :
rien ne reste sans lumière ; la liste et la raison de chacun sont dans `WebShip\three\cyclesmaps.json`, et la ligne de
résultat de l'étape les compte. Le verre et les objets qui ne font que briller (abat-jour) ne reçoivent pas de lumière
dans une cuisson Cycles : sur la page web ils montrent leur propre matériau de verre ou lumineux, sans lightmap. Les
objets cachés à la caméra dans Blender (le portail de lumière d'une fenêtre) ne sont pas dessinés. Avec le cuiseur
Cycles, l'audit de cuisson ne fait plus passer les petits objets en éclairage volumétrique et ne refait plus leurs UV
de lightmap (chacun a son propre carré Cycles) ; il les liste toujours. L'export d'Unreal est gardé dans
`scene_lightmass.glb` ; remettez le cuiseur à `"lightmass"` et relancez l'étape (ou tout l'export) pour revenir en arrière. Les lightmaps Cycles sont déjà débruitées :
le débruiteur de lightmaps de l'export est sauté, sauf avec `"web": {"denoise": true}`.

Pas encore : les interrupteurs de lumière. Pour comparer sans la direction de la lumière sur la page web, ajoutez
`?lmdir=0` à l'adresse de la page (`?shspec=0` n'enlève que le reflet doux qu'elle donne aux surfaces mates).

### Les reflets venus de Blender

Les surfaces brillantes (bureaux vernis, chrome, parquet ciré) reflètent des **sondes de reflets** : des points de la
scène qui enregistrent ce qu'ils voient tout autour. Pour une scène Blender, l'export web les place et, avec le cuiseur
Cycles, rend dans Cycles ce que voit chacune : les reflets montrent la pièce telle que Cycles l'éclaire, lampes, soleil
et autres surfaces brillantes compris.

- **Où.** Si la scène a des **sondes lumineuses** (Ajouter ▸ Sonde lumineuse ▸ **Sphère**), WebShip les utilise : la
  position, l'**influence** (boîte ou ellipsoïde, à l'échelle de l'objet) et, avec **Parallaxe personnalisée**, la forme
  de parallaxe. Placez-en une au milieu de chaque pièce, à hauteur des yeux, l'influence à la taille de la pièce. Sans
  aucune, WebShip trouve lui-même les pièces d'après les sols et les murs (une sonde par pièce, davantage dans une pièce
  longue ou en terrain ouvert) et corrige les reflets sur les murs de chaque pièce. Les plantes et les personnages (selon
  leur rôle) ne comptent pas comme des murs.
- **Quand.** L'étape **blenderprobes** de l'export web s'en charge après l'étape des sondes, dans un Blender en tâche de
  fond, et ne recommence que si le `.blend` a changé. Avec `"baker": "cycles"` elle rend aussi les sondes (quelques
  secondes chacune sur un GPU, environ 1,4 Mo par sonde sur la page web et 0,35 Mo sur le Quest) ; avec `"lightmass"`
  elle les place seulement et la page les dessine elle-même. Réglages dans `intake.json`
  `"lighting": {"probes": {...}}` : `"bake": true|false`, `"samples"` (256), `"place": {"spacing_m": 8, "max_probes": 32}`.
- **Vérifier.** `?bprobes=0` dans l'adresse de la page montre les reflets sans elles, `?bprobes=place` avec le
  placement seul. Une scène Twinmotion ou Unreal n'est pas concernée.

### Les rôles : dire à WebShip ce qu'est un objet

Donnez un **rôle** à un objet de deux façons : placez-le dans une collection dont le **nom contient** le mot du rôle
(`hide`, `glass`, `vegetation`, `people`, `grabbable`, `backdrop` ; la collection la plus proche l'emporte), ou ajoutez à
l'objet une propriété personnalisée **`webship_role`** dont la valeur est ce mot (`none` annule un rôle donné par la
collection). Le rôle d'une collection instanciée couvre tout ce qu'elle apporte.

| Rôle | Ce qu'il fait aujourd'hui |
| --- | --- |
| `grabbable` | L'objet peut être saisi dans le viewer web et l'application Quest (ajouté à `variants.json` ; exclu de la collision) |
| `hide` | L'objet **n'est pas importé** : échafaudage, maillage de référence, tout ce qui ne fait pas partie du spectacle |
| `glass`, `vegetation`, `people`, `backdrop` | Seulement **étiquetés** pour l'instant (`webship-role-<rôle>` sur l'acteur), pour qu'une étape ultérieure ou vous puissiez les retrouver. WebShip reconnaît déjà le verre et les plantes à leurs matériaux, et un fond à sa taille |

### Variantes : choix de matériaux et objets saisissables

Le menu du viewer web (et l'application Quest) peut faire changer une surface de matériau, et les visiteurs peuvent
prendre de petits objets en main. Pour une scène Blender, les deux se règlent dans Blender, dans l'onglet **WebShip** du
panneau latéral, section **Variants** ; ils sont enregistrés dans le `.blend` et arrivent dans
`<Project>\WebShip\variants.json` à l'import de la scène (le chapitre 8, « Saisie et variantes », explique le menu).

| Bouton | Mode d'emploi |
| --- | --- |
| **Add group from selection** | Sélectionnez l'objet et, dans ses emplacements de matériau, celui à remplacer (celui du sol, le tissu du canapé). Toutes les surfaces qui portent ce matériau changent ensemble. Le groupe prend le nom du matériau ; renommez-le dans la liste. Sa première option, **Original**, est le matériau tel quel |
| **Add** (à côté d'un sélecteur de matériau) | Ajoute le matériau choisi comme option. Il n'a pas besoin d'être sur un objet |
| **Add from selected objects** | Ajoute comme options les matériaux des objets sélectionnés |
| Flèches, **-**, coche | Réordonner, retirer, et **Set as default** : l'option affichée à l'ouverture de la scène |
| **Grabbable on / off** | Rend les objets sélectionnés saisissables en VR, ou non. Un motif générique peut aussi être tapé dans la liste (`Cup*`) |

L'éclairage précalculé reste quand un visiteur change de matériau : la lumière est cuite sur la surface, le matériau ne
change que sa couleur et sa brillance. Les matériaux procéduraux sont cuits en textures comme ceux de la scène. Un
matériau d'option posé sur aucun objet voyage quand même : l'export le porte sur un petit échantillon caché, jamais
affiché. Une scène venue d'Unreal par `from_webship.py` garde ici les groupes et les objets saisissables du projet
Unreal, prêts à être modifiés.

### Lumières et ciel

Les valeurs des lampes Blender (watts) ne sont pas celles d'Unreal. L'import convertit chaque lampe d'une seule façon
documentée, par défaut en **gardant la force de chaque lampe relative au soleil de Blender**, le soleil de Blender tombant
sur celui de WebShip : la scène garde l'équilibre que vous avez construit et un intérieur n'est pas cramé. Les types arrivent
en lumières ponctuelle, spot, rectangulaire (area) et directionnelle (soleil), avec leur couleur, leur cône et leur taille.

**Le soleil et le ciel viennent du préréglage d'éclairage de WebShip** (chapitre 6), pas de Blender : le monde et le soleil
de Blender sont retirés pour que le préréglage les pilote. Réglez ces clés dans le bloc `"lighting"` de `intake.json`
(chapitre 13) avant l'import :

| Clé | Effet |
| --- | --- |
| `"blender_light_units"` | `"sun_matched"` (défaut, ci-dessus) ; `"spec"` : watts fois 683, la lecture physique, très lumineuse (pour une scène dont le soleil est aussi conservé et l'exposition réglée à la main) ; `"scene"` : les watts pris comme lumens, des lux pour le soleil |
| `"keep_blender_sun"` : `true` | Garde le soleil de Blender au lieu de celui de WebShip |
| `"drop_blender_lights"` : `["Nom", ...]` | Retire ces lampes Blender à l'import |

**Lampes de ciel factice.** Dans Blender, un intérieur est souvent éclairé par une grande lumière area placée dehors devant la
fenêtre, qui imite le ciel. Le ciel de WebShip éclaire déjà la pièce : cette lampe compte donc deux fois et la pièce ressort
trop claire. Mettez son nom Blender dans `drop_blender_lights`. En ligne de commande, c'est `--drop-blender-light <nom>`
(répétable).

### L'amener dans Unreal

Trois voies, qui aboutissent au même projet ; Blender 4.2 ou plus récent doit être sur le PC (l'installateur s'en charge).

1. **Depuis un nouveau projet.** Créez un projet depuis **New Project ▸ WebShip ▸ WebXR (WebShip)**. À la première
   ouverture, un message vous invite à amener votre scène : choisissez **WebShip ▸ Setup ▸ Import Blender scene into this
   project...** et prenez le `.blend`. Un `.usd` / `.usdc` déjà exporté est importé tout de suite.
2. **Dans n'importe quel projet WebShip :** la même entrée de menu. Blender exporte dans sa propre fenêtre console (quelques
   minutes, davantage pour une grosse scène), puis l'éditeur importe le résultat dans une nouvelle carte et ouvre le rapport
   d'import.
3. **Depuis PowerShell**, en créant le projet pour vous (avec le Python du moteur, comme pour l'import Twinmotion) :

   ```powershell
   & "C:\Program Files\Epic Games\UE_5.9\Engine\Binaries\ThirdParty\Python3\3.13\Win64\python.exe" `
       C:\WebShip\Tools\blender_intake.py D:\Scenes\Loft.blend --name Loft --drop-blender-light exterior_fillLight
   ```

   `--help` liste les options : `--out` choisit le dossier d'export, `--blender` le Blender à utiliser, `--project` importe
   dans un projet existant (fermé), `--replace` remplace un import précédent du même nom.

Après l'import, lancez les étapes à partir de **Lighting**, comme pour toute scène (chapitre 4, « La suite ») :
`tm-step.ps1 -Project <dossier> -Step all -From lighting`. Vérifiez le rendu dans l'éditeur ; le rapport d'import liste ce qui
a été converti, étiqueté, retiré et joué.

Un projet plus ancien, créé avant la prise en charge de Blender, peut s'arrêter à l'import en disant que le plugin
**USDImporter** n'est pas activé. L'import l'active lui-même dans le `.uproject` du projet ; redémarrez l'éditeur s'il
était ouvert.

**En batch.** Mettez le `.blend` comme `tm` dans le fichier de batch (chapitre 14) : Blender exporte en headless, puis la même
chaîne s'exécute. Ajoutez `"intake": {"lighting": {"drop_blender_lights": ["Nom"]}}` au job pour une lampe de ciel factice. Un
`.blend` déposé dans le dossier `inbox` est pris seul : utilisez un fichier de job s'il lie d'autres fichiers.

### Quand quelque chose cloche

| Symptôme | Que faire |
| --- | --- |
| L'onglet **WebShip** manque dans la barre latérale de Blender | Le module n'est pas installé ou pas activé : lancez `Install-WebShip.ps1`, ou installez-le depuis le disque (ci-dessus), puis **Edit ▸ Preferences ▸ Get Extensions** et vérifiez qu'il est activé. Appuyez sur **N** dans la vue 3D |
| L'export s'arrête sur « Missing linked libraries » | Retrouvez les fichiers liés, ou **File ▸ External Data ▸ Find Missing Files**, puis exportez à nouveau |
| Blender est « introuvable » | Installez Blender 4.2+ (`winget install --id BlenderFoundation.Blender --exact`), ou réglez `blender_exe` dans `%ProgramData%\WebShip\machine.json` |
| Pas de son | Le haut-parleur n'a pas de fichier son, ou il est introuvable (voir le rapport d'export). Préférez le WAV ; vérifiez que le fichier est où le rapport le dit |
| Murs tachetés ou plats | Le matériau n'était pas un Principled BSDF et la cuisson n'a pas pu suivre un réseau de nœuds complexe : lisez la liste des matériaux du rapport ; refaites ce matériau en Principled BSDF avec des textures image et exportez à nouveau |
| La pièce est trop sombre | Les lampes sont arrivées faibles : réglez `"blender_light_units": "spec"` et réimportez, ou montez **Exposure** dans la carte Lighting (chapitre 6) |
| La pièce est trop claire | Une lampe de ciel factice : mettez son nom dans `drop_blender_lights` et réimportez |
| Des objets manquent | Ils étaient masqués dans Blender, ou ont le rôle `hide` |
| « USDImporter » non activé | Voir plus haut : projet ancien ; l'import l'active, puis redémarrez l'éditeur |
| Une grosse scène prend très longtemps | La cuisson des matériaux domine : le second export réutilise le cache ; `--no-bake` pour un essai rapide (les matériaux retombent sur leur couleur) |
| La cuisson signale « Lightmap UV are overlapping » sur un maillage Blender | Lisez **Lightmap UVs** dans le rapport d'export : un maillage listé là n'a pas reçu de wsLightmap et Unreal a généré ses UV. Appuyez sur **Make lightmap UVs**, regardez ce maillage dans l'UV Editor (parties superposées, milliers de petits morceaux), simplifiez-le ou dépliez-le vous-même dans wsLightmap, exportez à nouveau |

## 5. Matériaux et vitrages

L'étape **Materials** remplace les lourds matériaux maîtres de Twinmotion par des matériaux WebShip légers qui gardent
les mêmes textures, couleurs et répétitions. Une copie du contenu importé est d'abord conservée dans
`<Project>\Saved\WebShipBackup\`. Le rapport `reports\materials.md` liste les changements.

### Les vitrages

Twinmotion modélise les vitrages comme de simples feuilles sans épaisseur. La règle des vitrages de WebShip leur rend
l'aspect d'un vrai verre :

- **Double face si nécessaire :** une vitre faite d'une seule feuille est dessinée des deux côtés, si bien qu'une paroi
  vitrée ne disparaît plus vue de l'arrière. Un bloc de verre fermé reste simple face.
- **Transparent :** le verre clair (non teinté) est limité à 15 % d'opacité ; un verre invisible (opacité 0) est
  remonté à 5 %. Les verres teintés et l'eau gardent leur propre opacité.
- **Des reflets de verre :** une réflexion d'intensité normale, qui augmente aux angles rasants sans devenir un miroir.
- **Dans le bake :** le verre clair ne projette pas d'ombre, le verre foncé une ombre grise. Refaites le bake après un
  changement.

Le viewer web reçoit les mêmes informations : le verre y a le même aspect. Les visiteurs peuvent aussi y essayer des
teintes de verre (chapitre 11). Pour modifier la règle sur un projet, éditez `"materials": {"glass": {...}}` dans
`intake.json` (chapitre 13) : `two_sided` (`auto`, `all` ou `none`), `min_opacity`, `max_opacity`, `specular`,
`fresnel`.

### Un objet, un matériau : les préréglages de réaffectation

Un objet Twinmotion ou SketchUp arrive souvent composé de plusieurs matériaux sans rapport : l'ossature d'une serre peut
arriver en chrome miroir, en peinture carrosserie et en gris par défaut, si bien que ses montants paraissent blancs,
verts ou noirs selon l'angle. Vous le réglez une fois pour toutes dans les réglages du projet, en réaffectant les
matériaux par leur nom :

```json
"materials": {
  "assign": {
    "Silver": "white_aluminium",
    "Car_paint_Black_Matte_2": "white_aluminium",
    "Default_material": "white_aluminium"
  }
}
```

- Les **noms** à gauche sont ceux des matériaux tels qu'ils apparaissent dans le rapport Materials et dans l'export.
- Les **cibles** sont un préréglage WebShip, ou le chemin d'un de vos matériaux (`/Game/...`) :

| Préréglage | Aspect |
| --- | --- |
| `white_aluminium` | Métal laqué blanc (menuiserie, ossature) : identique sous tous les angles |
| `brushed_aluminium` | Métal brossé brut |
| `black_matte` | Noir mat |

Chaque maillage et chaque surcharge de la map qui utilise un matériau nommé est réaffecté, à chaque passage de l'étape
Materials : la correction survit donc à une nouvelle exécution. Une réimportation ramène les anciens matériaux, et le
passage suivant de Materials les réaffecte. Un préréglage mal orthographié arrête l'étape avec un message, plutôt que de
garder l'ancien matériau sans rien dire.

## 6. Éclairage : ciel, HDRI, fond projeté et soleil

### La carte Lighting

Ouvrez l'onglet **Audits & Baking** du panneau. La première carte, **Lighting**, choisit le ciel et le soleil du
prochain réglage d'éclairage :

| Ligne | Choix |
| --- | --- |
| **Sky** (ciel) | **Automatic backdrop** (fond automatique, par défaut quand la scène n'apporte pas de ciel ; son libellé indique le préréglage choisi la dernière fois) · **Engine sky** (ciel du moteur) · un préréglage d'éclairage · **Twinmotion HDRI** (l'image de ciel de la scène, s'il y en a une) · **Poly Haven...** · **Custom .hdr...** (fichier personnel) |
| **Backdrop** (fond projeté) | **Auto** · **Ground-projected** (projeté au sol) · **Plain dome** (simple dôme) |
| **Sun** (soleil) | **Twinmotion date and site** (date et lieu Twinmotion) · **Aligned to the HDRI sun** (aligné sur le soleil de l'HDRI) · **Default** (par défaut) · **Hand-set (keep)** (réglé à la main, apparaît quand vous avez fixé le soleil dans `intake.json`) |
| **Exposure (EV)** | Un nombre de -10 à 10 (plus haut = plus clair). Laissé tel quel, un nouveau ciel apporte sa propre exposition |
| **Sky rotation (deg)** | Un angle ; vide = automatique (le ciel tourne pour que son soleil corresponde à celui de la scène) |

Cliquez sur **Apply lighting**. Le réglage d'éclairage est rejoué sur la map ouverte (une seule annulation, la map est
enregistrée) et la ligne **Current** indique ce qui a été utilisé. Seule une combinaison impossible est refusée, avec
la raison (par exemple le soleil de la date quand la scène n'a ni date ni lieu). Faites ensuite le bake (chapitre 7) si
la map est précalculée. Un extérieur en éclairage dynamique montre le changement immédiatement.

### Les préréglages d'éclairage

Cinq préréglages, chacun avec une image de ciel fournie (Poly Haven, CC0), son soleil, son exposition et ses lampes.
Choisissez-en un dans la ligne **Sky**, ou via **WebShip ▸ Light baking ▸ Lighting preset: ...** :

| Préréglage | Usage |
| --- | --- |
| **Day, partly cloudy** | Jour, partiellement nuageux : la lumière du quotidien |
| **Day, clear sky** | Jour, ciel dégagé : soleil franc, ciel bleu |
| **Overcast (soft, no hard shadows)** | Ciel couvert : lumière douce et homogène |
| **Golden hour (low warm sun)** | Heure dorée : soleil bas et chaud, ombres longues |
| **Night (Twinmotion lamps on)** | Nuit : pas de soleil, les lampes Twinmotion éclairent le bake |

**Remove Twinmotion lighting...** (supprimer l'éclairage Twinmotion) efface les lampes, le soleil, la sky light, le
brouillard et les volumes de post-process apportés par l'import (tout ce que WebShip n'a pas créé), en une seule
annulation. À utiliser quand vous ne voulez que le ciel et le soleil de WebShip.

### Une HDRI Poly Haven

Choisissez **Sky ▸ Poly Haven...** puis **Apply lighting**. L'onglet **Guide** du panneau se transforme en galerie des
HDRI de Poly Haven (toutes gratuites, CC0) : vignettes, champ de recherche (nom, mot-clé, auteur), filtre par catégorie
et **Resolution** (1k, **2k** par défaut, 4k ; un fichier plus lourd donne un ciel plus net et un import plus lent).
Cliquez sur une image : WebShip la télécharge dans `<Project>\WebShip\hdri\`, la vérifie, repère son soleil, ajoute le
photographe à la page Credits du viewer, l'applique avec le soleil, l'exposition, la rotation et le fond de la carte, puis
revient à l'onglet **Audits & Baking**. La ligne Sky affiche alors **Poly Haven: <nom> (2k)**.

- Un fichier déjà téléchargé ne l'est pas une seconde fois.
- Sans réseau, rien ne change et un message le signale. La liste est conservée 12 heures : une fois vue, elle reste
  consultable hors ligne.
- Quand le panneau est fermé, la galerie s'ouvre dans votre navigateur web.
- Les images marquées **sky only** n'ont pas de sol sur la photo (les préréglages fournis sont de ce type).

### Le fond projeté

Le fond projeté (backdrop) plaque l'image du ciel sur le sol autour du bâtiment : la moitié basse de la photo devient
un sol vu en perspective depuis la hauteur des visiteurs, au lieu d'une image à l'infini.

- **Auto** (par défaut) : projeté pour une photo avec un vrai sol (la plupart des images Poly Haven, votre propre
  fichier), pas pour une image de ciel seul, un préréglage ou le ciel Twinmotion. Le fond automatique est toujours
  projeté.
- **Ground-projected :** toujours (une image de ciel seul reçoit le sol synthétique de WebShip).
- **Plain dome :** jamais.

WebShip centre la projection sur le bâtiment principal et en trouve seul le rayon et la hauteur. Ces valeurs sont
enregistrées dans `intake.json`, sous `"lighting"` ▸ `"backdrop"` ; modifiez-les là et le passage suivant garde les
vôtres. Le viewer web affiche la même projection.

### Le soleil

- **Twinmotion date and site :** le soleil est orienté d'après la date, l'heure et le lieu géographique de la scène,
  comme dans Twinmotion. Une date de nuit l'éteint. Si le fuseau horaire ou le nord sont faux, renseignez
  `utc_offset_hours` ou `north_yaw` dans `"lighting"` (chapitre 13).
- **Aligned to the HDRI sun :** le soleil suit celui qu'on voit dans l'image du ciel.
- **Default :** le soleil par défaut de WebShip, à 40 degrés de hauteur.

Le ciel tourne toujours pour placer son soleil sous celui de la scène. Pour l'orienter vous-même, saisissez un angle
dans **Sky rotation (deg)**.

## 7. Précalculer l'éclairage (bake)

Sur le web et sur le Quest, il n'y a pas de lumière indirecte en temps réel : **toute la lumière douce et les rebonds
viennent du bake**. Une map non précalculée s'exporte plate et sombre. Les lumières doivent être **Static** ou
**Stationary** ; une lumière **Movable** n'est jamais précalculée.

### Lancer le bake depuis le panneau

Dans l'onglet **Audits & Baking**, carte **Bake lighting** :

1. **Lightmass** : **Auto (GPU first)** (automatique, GPU d'abord ; par défaut), **CPU Lightmass** ou **GPU Lightmass**.
2. **Quality** (qualité) : **Preview**, **Medium**, **High** ou **Production** (Production pour le bake final).
3. Cliquez sur **Bake lighting**. La ligne au-dessus du bouton indique quel calculateur va tourner, et pourquoi.

Comment décide **Auto** : GPU Lightmass quand ce PC a une carte NVIDIA RTX (8 Go ou plus), peut construire la copie
corrigée de GPU Lightmass fournie par WebShip (Visual Studio, environ 2 minutes, une seule fois ; inutile depuis le
correctif 5.9 du 14/12/2026, dont le GPU Lightmass est déjà corrigé) et que la map tient dans
la mémoire de la carte (un contrôle de taille). Sinon, CPU Lightmass. Si un bake GPU échoue (mémoire vidéo saturée,
réinitialisation du pilote, plantage), la même map est recalculée sur le CPU à la même qualité, et le message dit
pourquoi. Un bake ne s'arrête jamais sans solution.

GPU Lightmass exige un éditeur ouvert avec lui. Si cet éditeur a été ouvert sans, **Bake lighting** propose
d'enregistrer, de fermer et de rouvrir l'éditeur avec GPU Lightmass ; cliquez de nouveau sur **Bake lighting** à son
retour. En mode **Auto**, répondre **No** lance plutôt le bake sur le CPU, ici. La première fois, les shaders Windows du
projet se recompilent une fois (plusieurs minutes). **Enregistrez la map après un bake GPU.**

**WebShip ▸ Light baking ▸ Bake lighting now (in the editor)** est la voie rapide : CPU, qualité Production, ici et
maintenant. Éditeur fermé, `tm-step.ps1 -Step bake` fait la même chose sans fenêtre, GPU d'abord.

### Les réglages GPU Lightmass

Sous les listes Lightmass et Quality, la section **GPU Lightmass settings** montre les valeurs que le prochain bake GPU
utilisera à la qualité choisie. Chaque ligne a une courte note qui dit ce qu'elle arbitre. La section est grisée quand
**CPU Lightmass** est choisi.

| Réglage | Ce qu'il arbitre | Intérieur (typique) | Extérieur (typique) |
| --- | --- | --- | --- |
| **GI samples** | Bruit de la lumière indirecte contre durée du bake | celui de la qualité (2048 et plus pour une pièce sombre et tachée) | celui de la qualité |
| **Shadow samples** | Douceur des bords d'ombre | celui de la qualité | celui de la qualité |
| **Irradiance cache** | On : rebonds plus clairs et plus rapides, léger biais | On | Off |
| **Cache quality** | Moins de taches dans les coins sombres contre durée | 256 ou plus | (cache désactivé) |
| **Cache cell size** | Plus petit : rebonds plus fins, moins de fuites, plus lent | 32 (16 pour les petites pièces) | (cache désactivé) |
| **Corner rejection** | Plus haut : moins de fuites dans les angles, plus de bruit | 1 à 2 | (cache désactivé) |
| **Leak prevention** | Empêche la lumière de fuir sous les murs ; plus de points brillants | On si la lumière fuit | Off |
| **Ray guiding** | Les pièces éclairées par les fenêtres convergent plus vite | On pour les pièces éclairées par les fenêtres | Off |
| **Denoiser** | Intel OIDN : propre ; Firefly removal only : garde le grain ; None : brut | Intel OIDN | Intel OIDN |
| **Volumetric quality** | Lumière sur les objets mobiles et la végétation | celui de la qualité | celui de la qualité |
| **Volumetric cell (cm)** | Vide : réglage du monde. Le diviser par deux peut coûter 8 fois plus de mémoire et de temps | vide | vide, ou 200 et plus sur un grand site |
| **Compress lightmaps** | Auto : choix du bake. Off : pas d'artefacts en blocs, 4 fois plus lourd sur disque | Auto | Auto |

- **Modifier une valeur la fige** (« Pinned » dans la note). Les quatre nombres d'échantillons sont figés pour la
  qualité choisie seulement : Preview reste rapide après avoir augmenté Production. Les autres réglages sont figés pour
  toutes les qualités. Ressaisir la valeur propre à la qualité la libère.
- **Save settings** (ou **Bake lighting**) les écrit dans `intake.json` ; le bake sans fenêtre lit les mêmes valeurs.
  Une valeur hors limites est refusée par un message unique qui nomme chaque case fautive, et rien n'est enregistré.
- **Reset to quality** supprime d'un coup toutes vos valeurs figées.

### L'audit du bake : vérifier avant de calculer

Un bake Production prend de 20 minutes à 2 heures. L'audit du bake trouve en quelques minutes ce qui le rendrait lent ou
laid : de l'herbe instanciée qui recevrait une lightmap par touffe, des canettes avec leur propre lightmap, des UV de
lightmap qui se chevauchent ou sont cassées, des objets en miroir qui sortent noirs, des lightmaps compressées qui
font des blocs sur le web.

- **Run bake audit** (panneau) ou **WebShip ▸ Light baking ▸ Bake audit: what to keep out of the light bake** : liste
  les problèmes, sélectionne les objets concernés et écrit `reports\bake_audit.md`. **Il ne modifie rien.**
- **Apply fixes** ou **Apply bake audit advice** : applique les corrections sans risque (avec confirmation, une seule
  annulation). Refaites ensuite le bake.
- **Open reports** ou **Open last bake audit report** : chaque constat avec sa raison et la correction conseillée.

Niveaux : `info` (bon à savoir), `warn` (rendu faux ou coût élevé ; WebShip corrige quand il le peut), `fail` (seul le
**modèle source** peut le corriger). Les lignes `fail` figurent sous **Fix in the source** (à corriger à la source) : un
objet en miroir (échelle négative), un maillage fait surtout de triangles dégénérés, des UV de lightmap qu'aucune
régénération n'a pu réparer. Corrigez-les dans Twinmotion ou SketchUp, puis réimportez.

Lancé comme étape **Audit** de `tm-step.ps1 -Step all`, l'audit applique lui-même toutes les corrections sans risque et
n'arrête la chaîne que sur « Fix in the source », avant le long bake.

**Equalise lightmap density** (égaliser la densité des lightmaps) règle la résolution de lightmap de chaque objet pour
que la vue **Lightmap Density** d'Unreal l'affiche en vert (avec confirmation, une seule annulation). À utiliser après
l'audit, avant le bake.

### Rapports et bake de test

| Rapport | Entrée de menu | Contenu |
| --- | --- | --- |
| `bake_report.md` | **Open bake report** | Résultat, durée Lightmass, tailles des lightmaps, maillages signalés par Lightmass |
| `bake_quality.md` | **Open lightmap quality report** | L'usage des lightmaps : texels perdus, zones noires, bruit, effet de blocs, par maillage. Écrit à chaque export web |
| `bake_audit.md` | **Open last bake audit report** | Les constats de l'audit |

La carte **Last bake** du panneau affiche les mêmes informations (durée Lightmass, lightmaps, taille de l'asset
BuiltData, chevauchement d'UV, avertissements restants du moteur) sans ouvrir de fichier.

**Le bake de test** permet d'essayer des réglages vite : il calcule une **copie** de votre map en qualité Preview, la
note et la conserve comme essai numéroté. Votre map n'est jamais modifiée. **WebShip ▸ Light baking ▸ Test bake
(headless): copy the command** copie la commande dans le presse-papiers ; fermez l'éditeur et collez-la dans
PowerShell. Changez un seul paramètre, refaites un bake de test, puis comparez deux essais avec
`tm-step.ps1 -Project <dossier> -Step testbake -Compare 1,2`. La carte **Test bake and lightmap quality** montre le
dernier essai. Quand les chiffres sont bons, lancez le bake Production.

Pour faire du bake de test un contrôle obligatoire avant chaque bake Production, indiquez
`"lighting": {"bake_gate": "measured"}` dans `intake.json` : `-Step all` s'arrête alors si les lightmaps Preview sont
trop noires ou trop bruitées.

## 8. Végétation, effets, interaction et interrupteurs

### La végétation

- **Les feuilles sont détourées** dans leurs cartes (d'après la transparence de la texture de couleur), côté Unreal
  comme sur le web.
- **Imposteurs :** l'étape **Impostors** donne à chaque plante de 5 000 triangles ou plus une version lointaine faite de
  trois cartes croisées, texturées avec des rendus de la plante. C'est pour les builds Unreal ; l'export web a ses
  propres imposteurs.
- Sur le web, le soleil traverse les feuilles et chaque plante prend sa lumière ambiante là où elle se trouve (plus
  sombre sous un couvert). Sur le Quest, l'herbe s'éclaircit avec la distance.
- L'audit du bake garde l'herbe et les plantes instanciées hors des lightmaps : elles sont éclairées par la lightmap
  volumétrique.

### Les effets

L'étape **Effects** lit les points d'effets Twinmotion et place un effet Niagara par point, pris dans la bibliothèque
WebShip de 13 effets : feu, bougie, fumée, vapeur, jet d'eau, fontaine, cascade, brouillard, poussière, feuilles qui
tombent, confettis, pluie, neige. Le feu et les bougies reçoivent aussi une petite lumière. Les effets sont copiés dans
votre projet (**Content ▸ WebShip ▸ FX**) : versionnez-les avec le projet.

- **Modifier un effet :** sélectionnez-le, **Details ▸ User Parameters** : `Colour`, `SpawnRate`, `Size` (mètres),
  `Speed` (m/s).
- **Votre propre système pour un type :** enregistrez-le sous `/Game/WebShip/FX/<le même nom>` (par exemple
  `/Game/WebShip/FX/NS_Fire`) et relancez l'étape Effects ; WebShip ne le remplace jamais.
- **WebShip ▸ Setup ▸ Rebuild Niagara library** reconstruit les 13 systèmes du plugin. Il refuse tant que la map
  ouverte a des modifications non enregistrées.
- Le viewer web dessine ses propres particules à partir des mêmes points.

Ces effets sont un point de départ (de simples sprites ronds) : créez les vôtres quand un effet compte pour le projet.

### Les sons

Les émetteurs de son de Twinmotion passent aussi. L'export Datasmith les perd (ils arrivent comme des repères vides) :
WebShip lit donc le **.tm** du projet pour savoir quel son est chaque repère, ainsi que son volume et sa portée. Chaque
son distinct devient un WAV dans le projet (`WebShip/audio/`), un asset son en boucle sous **Content ▸ WebShip ▸ Audio**,
et un acteur de son d'ambiance par émetteur (`WS_Sound_<nom>`) qui s'éteint à la portée de l'émetteur. L'export web joue
les mêmes fichiers depuis `effects.json`.

- **D'où vient l'audio :** du cache de bibliothèque de Twinmotion sur ce PC (`%LOCALAPPDATA%\Twinmotion\Library`). Un son n'y
  est que si vous l'avez utilisé ou téléchargé dans Twinmotion sur cette machine.
- **Un son absent de ce PC** est signalé comme manquant par l'étape Effects ; l'émetteur reste dans `effects.json` sans
  fichier et rien n'est placé pour lui. Ouvrez le projet dans Twinmotion sur ce PC, ajoutez ou écoutez le son une fois
  pour qu'il se télécharge, puis relancez l'étape Effects.
- **Sans le .tm** (un export importé depuis un `.udatasmith` seul), les émetteurs ne sont reconnus que par leur nom et
  n'ont pas d'audio. Dans un job batch, donnez le `.tm` en `source_tm` à côté du `.udatasmith`.
- Le volume et la portée sont ceux réglés dans Twinmotion ; s'ils ne peuvent pas être lus, WebShip prend un volume de 1
  et une portée de 15 à 20 m.
- Ces sons viennent de la bibliothèque de Twinmotion (Epic) : ils restent dans le dossier de votre projet et ne font pas
  partie de WebShip.

### Saisie et variantes

Les visiteurs peuvent prendre de petits objets en main et changer de matériau depuis un menu. Le viewer web et l'APK
Quest Unreal lisent le même fichier, `<Project>\WebShip\variants.json`. Réglez-le à partir de la sélection, avec
**WebShip ▸ Grab and variants** ou l'onglet **VR interaction** du panneau :

| Entrée de menu (bouton du panneau) | Mode d'emploi |
| --- | --- |
| **Make selected objects grabbable** (**Make grabbable**) | Rendre saisissable : sélectionnez des objets dans le viewport, cliquez |
| **Make selected objects not grabbable** (**Not grabbable**) | Même chose en sens inverse. Un motif générique qui couvre aussi d'autres objets est conservé et nommé dans le message : éditez-le à la main |
| **Add variant group from selection (object + materials)** (**Add variant group**) | Sélectionnez l'objet dans le viewport (le sol, un canapé) **et** les matériaux à proposer dans le Content Browser (Ctrl+clic). Si l'objet a plusieurs matériaux, sélectionnez aussi celui à remplacer. Recommencez sur la même surface pour ajouter des options |
| **Undo last grab / variant change** | Rétablit le fichier tel qu'avant la dernière modification. Une seconde fois = rétablir |
| **Edit variants.json (rename groups, options, wildcards)** (**Edit variants.json**) | Ouvre le fichier. S'il n'existe pas encore, propose un brouillon tiré de la map ouverte |

Après une modification, **rechargez la prévisualisation web** : pas besoin de réexporter, sauf après l'ajout d'une
option dont le matériau n'est utilisé nulle part dans la map : l'export web porte ces matériaux sur des échantillons
cachés, il faut donc réexporter. Pour l'APK Quest Unreal, lancez **Set up VR for this map**, puis le build. Les groupes
d'une scène Blender se font dans Blender (chapitre 4b, « Variantes »).

### Interrupteurs et ambiances lumineuses (viewer web)

Dans le viewer web, les visiteurs peuvent allumer, éteindre ou graduer des groupes de lampes (menu **Lights**) et
changer toute l'ambiance (menu **Scenes** : la même pièce à l'heure dorée ou de nuit). Il faut pour cela un bake
supplémentaire par groupe de lampes et par ambiance, réalisé sur une copie de la map après l'export :

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step bakelayers
```

- **Groupes de lampes :** nommez-les dans `intake.json`, par exemple `"lights": {"groups": {"Kitchen": ["Spot_Kitchen*"]}}`
  (motifs sur le nom des lampes). Sans groupes, chaque lampe a son interrupteur (jusqu'à 8).
- **Ambiances :** `"lighting": {"scenarios": ["golden_hour", "night"]}` (identifiants des préréglages : `day`, `clear`,
  `overcast`, `golden_hour`, `night`).
- Prévoyez du temps : un bake par groupe et par ambiance. `-Quality Preview` permet un premier essai rapide.

### Visite guidée et crédits

Les caméras Twinmotion (et les images Twinmotion qui n'ont pas de caméra dans l'export) deviennent les arrêts d'une
visite guidée dans le viewer, chacun avec l'exposition et la balance des blancs de son image. Les modèles Sketchfab
utilisés dans la scène et le ciel Poly Haven sont listés sur la page **Credits** du viewer, avec leur auteur et leur
licence.

## 9. Exporter pour le web et le Quest Browser (three.js / WebXR)

Le viewer three.js / WebXR est une page web qui fonctionne dans un navigateur de bureau **et en VR dans le Quest
Browser**, sans installation. Sa lumière est celle de votre bake Unreal.

### Avant le premier export

- La map est **précalculée** (chapitre 7) et enregistrée. Compress Lightmaps reste désactivé (l'audit du bake s'en
  charge).
- Un **PlayerStart** est placé là où le visiteur doit apparaître, orienté dans la bonne direction.
- Le plugin **GeometryScripting** est activé dans le projet (Edit ▸ Plugins), pour l'export des collisions.
- **WebShip ▸ Setup ▸ Check setup (doctor)** : les lignes « three.js: ... » sont à OK.

### Exporter et prévisualiser sur l'ordinateur

**WebShip ▸ three.js / WebXR ▸ Export for three.js / WebXR (and preview)**, ou **Export + preview** dans l'onglet
**WebXR (three.js)** du panneau. WebShip enregistre, exporte la map ouverte dans sa propre fenêtre (quelques minutes :
collisions, scène éclairée, reflets, lumières, visite, compression) et ouvre la scène dans votre navigateur.

- **Vérifiez le résultat :** `<Project>\WebShip\three\ExportReport.txt` contient une ligne par étape ; toutes doivent
  indiquer `PASS`.
- **Revoir plus tard :** **Preview three.js in the browser** (**Preview in browser**). Fermer sa fenêtre arrête le
  serveur local.
- Corrigez d'abord sur l'ordinateur : c'est bien plus rapide que dans le casque.

### Prévisualiser dans le Quest Browser

Le Quest Browser ne propose **ENTER VR** que sur une page sécurisée. Deux façons de faire :

- **Avec un câble ou adb en Wi-Fi :** **Preview three.js on Quest (Browser, WebXR)** (**Preview on Quest**). Dans le
  casque : **Browser**, allez sur `http://localhost:8960/`, puis **ENTER VR**. Le casque doit avoir accepté
  **Allow USB debugging** pour ce PC (chapitre 12).
- **Par le réseau, sans câble :** dans PowerShell,
  `C:\WebShip\Tools\three\export-all.ps1 -Project <dossier> -ServeOnly -Lan`. La fenêtre affiche une adresse du type
  `https://<adresse du PC>:8960/`. Dans le casque : **Browser**, cette adresse, la page d'avertissement ▸ **Advanced** ▸
  **Proceed**, puis **ENTER VR**. Le casque doit être sur le même réseau et avoir accès à internet. Si la page ne
  s'ouvre pas, autorisez Python dans le pare-feu Windows pour les réseaux privés.

Laissez la fenêtre ouverte pendant la présentation ; toute personne sur le même réseau peut ouvrir la scène tant qu'elle
tourne.

### Publier un lien public (GitHub Pages)

**D'abord : cette scène peut-elle être publique ?** Tout ce qui est sur le site peut être téléchargé par n'importe qui :
maillages, textures, lightmaps. Vos propres modèles ne posent pas de problème. Les packs Marketplace ou Fab, en
général, si. Pour un projet client, demandez au client.

1. **WebShip ▸ three.js / WebXR ▸ Prepare web site folder (GitHub Pages)...** (**Web site folder...**) copie le viewer
   et l'export dans `<Project>\Saved\WebShip\Three-Site` et vérifie les limites de GitHub (100 Mo par fichier, 1 Go par
   site). Rien n'est mis en ligne.
2. Placez ce dossier dans un dépôt GitHub **public** et activez **Pages** (il faut Git et l'outil GitHub `gh`) :

   ```powershell
   cd D:\Projects\MyScene\Saved\WebShip\Three-Site
   git init -b main
   git add .
   git commit -m "WebXR walkthrough"
   gh repo create <account>/<repo> --public --source . --push
   gh api -X POST "repos/<account>/<repo>/pages" -f "source[branch]=main" -f "source[path]=/"
   ```

3. Au bout d'une à deux minutes, ouvrez `https://<account>.github.io/<repo>/`. Dans le casque : **Browser**, ce lien,
   **ENTER VR**. Sur l'écran de chargement, le bouton **Open on the Quest** affiche un QR code du lien.
4. **Pour mettre à jour :** réexportez, refaites l'étape 1, puis `git add .`, `git commit -m "update"`, `git push`.

N'utilisez pas Git LFS (Pages ne le sert pas). Trop lourd ? Réexportez avec une taille de texture plus faible
(`"texture_cap"`, chapitre 13).

### Des scènes plus légères ou plus nettes

- **Niveaux de qualité :** `"web": {"tiers": true}` dans `intake.json` produit un jeu de textures plus net pour les
  ordinateurs ; casques et téléphones gardent le jeu léger.
- **Vignette :** placez un `thumb.jpg` dans `<Project>\WebShip\` pour l'afficher sur l'écran de chargement.

## 10. L'application Quest construite depuis le viewer

La page web, scène incluse, peut aussi devenir une application Quest ordinaire (APK) : ni navigateur, ni serveur, ni
avertissement de certificat, ni internet, et elle démarre directement en VR. Elle est construite avec l'outil libre
[webxr-to-native](https://github.com/Srile/webxr-to-native) et reste **identique à la version Quest Browser** : mêmes
fichiers, même code, donc même lumière, mêmes menus, même saisie et mêmes déplacements. Cette voie est
**expérimentale** : vérifiez toujours un build sur le casque avant de le distribuer.

### Ce qu'il vous faut

- Un export web terminé (chapitre 9).
- **Docker Desktop** : webxr-to-native ne construit que sous Linux, le build tourne donc dans un conteneur Linux sur
  votre PC. Sa préparation, une seule fois, télécharge plusieurs Go.
- Le Quest en mode développeur, en USB, avec **Allow USB debugging** accepté, et `adb` (les outils de plateforme
  Android).
- Internet pour le premier build (il télécharge une fois les modèles de manettes et de mains).

### Construire

1. **Créez le dossier de l'application** (Windows) :

   ```powershell
   cd C:\WebShip\Tools\three
   npm install
   node native\build.mjs --project D:\Projects\MyScene --name "My scene"
   ```

   Il écrit `<Project>\WebShip\three\native\`. Options : `--package <id>` (l'identifiant de l'application : gardez le
   même une fois installée), `--rate 90` (fréquence d'affichage), `--query "tour=auto"` (options de démarrage, comme
   sur la page web).
2. **Préparez le conteneur de build** une fois, puis **construisez l'APK** dedans : les commandes exactes sont dans la
   documentation de WebShip, `Docs\THREE_NATIVE.md`, sections 3 et 4. Vous obtenez un APK signé pour les tests, adapté
   à l'installation manuelle.

### Installer et lancer

```powershell
adb install -r -g "D:\Projects\MyScene\WebShip\three\native\myscene.apk"
```

Dans le casque, l'application se trouve dans **Library ▸ Unknown sources** (sources inconnues). Les commandes sont
celles de la page web (chapitre 11). Quitter la VR (bouton Meta ▸ Quit) ferme l'application.

### Identique à la page web

L'application répond à chaque question sur l'appareil exactement comme le Quest Browser (niveau de textures,
végétation, reflets, verre, particules). Seules restent les différences inévitables : les fichiers viennent de
l'application et non d'internet, il n'y a pas de bouton ENTER VR, quitter la VR ferme l'application, et le lien de
partage d'une photo ne s'ouvre pas hors de l'application. Pour vérifier la parité, `node native\parity.mjs <Project>`
calcule les mêmes vues avec la page web et avec le dossier de l'application et compare les images ; il échoue si elles
diffèrent.

### Sons d'ambiance

Si votre scène Twinmotion place des sons d'ambiance (une fontaine, une forêt, une foule...), le viewer les joue,
positionnés dans l'espace 3D : une fontaine s'entend de plus en plus fort quand on s'en approche, et elle s'éteint à
environ 15 mètres (la portée propre du son). L'étape `audio` de l'export s'en charge (elle tourne avec les autres ; si
ffmpeg est installé, les sons sont compressés en petits fichiers Ogg, sinon les fichiers WAV d'origine sont utilisés et
l'export le signale). Les navigateurs interdisent le son avant une interaction avec la page : les sons démarrent au
**premier clic ou à la première touche**, ou quand vous appuyez sur **ENTER VR**. Pour les couper, appuyez sur **X** sur
l'ordinateur, ou ouvrez le menu (**V**) et utilisez l'onglet **Sound**, aussi dans le casque ; le choix est mémorisé.
Ajoutez `?audio=0` au lien pour supprimer complètement le son. Une scène sans sons n'a pas d'onglet Sound.

## 11. Les commandes du viewer

### Sur l'ordinateur

Les visiteurs voient une page épurée avec un petit encadré **Controls (?)**. La touche **?** l'ouvre ou le ferme.

| Touche | Action |
| --- | --- |
| clic | Capturer la souris (mode marche) ; dans le menu, cliquer sur un bouton |
| W A S D (Z Q S D sur un clavier AZERTY), Maj, Espace | Se déplacer, courir, sauter |
| Tab | Basculer entre marche et orbite |
| E | Se téléporter là où l'on regarde |
| R | Revenir au départ |
| F | Prendre ou lâcher l'objet regardé |
| T | Remettre en place tous les objets déplacés |
| V | Ouvrir le menu : **Options** (variantes), **Tour** (visite), **Lights** (lampes), **Scenes** (ambiances), **Glass** (verre), **Photo**, **Credits** |
| X | Son activé ou coupé (scènes avec sons d'ambiance) |
| K | Photo : enregistre un PNG de la vue et affiche un lien et un QR code qui rouvrent la même vue |
| 1 à 9, N, P | Visite guidée : aller à un arrêt, suivant, précédent |
| `[` et `]` (`^` et `$` sur un clavier AZERTY) | Plus sombre, plus clair |

Sur l'écran de chargement, **Open on the Quest** affiche le lien de la page en QR code pour le casque ou un téléphone.

### Sur un téléphone ou une tablette

Le même lien fonctionne sans VR. Les commandes apparaissent d'elles-mêmes :

| Geste | Action |
| --- | --- |
| Cercle, en bas à gauche | Marcher ; le pousser plus loin pour aller plus vite |
| Glisser ailleurs sur l'écran | Regarder autour de soi (aussi en marchant, avec un second doigt) |
| Toucher le sol | Aller à cet endroit |
| Toucher un objet déplaçable | Le prendre ; **Put down** (poser) le lâche |
| **Start point** (départ) | Revenir au départ |
| **Menu** | Le même menu que sur l'ordinateur ; toucher à côté pour le fermer |

Un site créé avec une version plus ancienne doit être refait avec **Web site folder...** pour avoir ces commandes. Aucun nouvel export n'est nécessaire.

### Dans le casque

Appuyez sur **ENTER VR** (en haut à droite). Vous démarrez au point de départ, au sol.

| | Manettes | Mains |
| --- | --- | --- |
| Téléportation | Stick droit vers l'avant pour viser l'arc, relâcher pour y aller | Maintenir un pincement de la main droite (pouce contre index) pour viser, relâcher pour y aller |
| Marche | Le stick gauche avance dans la direction du regard ; l'enfoncer pour courir | (téléportation) |
| Rotation | Stick droit à gauche ou à droite : pas de 45° | Tourner le corps |
| Saisie | Gâchette latérale (grip) près de l'objet ; relâcher pour le poser | Pincer près de l'objet ; relâcher pour le poser |
| Menu (à la main gauche) | **X** (manette gauche) l'ouvre et le ferme ; visez un bouton avec la manette droite et pressez la gâchette | Tournez la paume gauche vers votre visage, puis touchez le bouton rond au poignet ; touchez un bouton avec l'index droit pour l'activer |
| Photo | Menu ▸ **Photo** ▸ **Take photo** | idem |

L'arc de téléportation refuse les plafonds, les tables et les toits. Pendant un déplacement au stick, un vignettage
sombre resserre les bords de la vue pour le confort.

### Options dans le lien

Ajoutez des options à l'adresse après `?`, reliées par `&`, par exemple `?tour=auto&glass=bronze` :

| Option | Effet |
| --- | --- |
| `tour=auto` | Joue la visite guidée en boucle (`dwell=8` secondes par arrêt) |
| `glass=bronze` | Démarre avec une teinte de verre : `clear`, `light_grey`, `bronze`, `blue_green`, `dark` |
| `scene=night` | Démarre dans une ambiance lumineuse |
| `audio=0` | Pas de sons d'ambiance |
| `lights=Kitchen:0` | Démarre avec un groupe de lampes éteint |
| `exposure=1.5` | Luminosité fixe |
| `turn=smooth` | Rotation continue en VR au lieu des pas de 45° |
| `move=teleport` | VR : téléportation seule, pas de marche au stick |
| `xrscale=0.8`, `mirrors=0` | Plus léger pour le casque si l'image saccade |
| `debug=1` | Vue développeur : images par seconde, triangles, position (aussi la touche `²` d'un clavier AZERTY, accent grave sur un clavier QWERTY) |

## 12. Les builds Unreal : APK Quest et web (voie historique)

Avant le viewer three.js, WebShip livrait les scènes sous forme de builds Unreal. Ils restent disponibles, mais
demandent plus d'outils et des builds plus longs ; préférez le viewer web et son application Quest, sauf si vous avez
besoin du moteur de rendu d'Unreal.

### Une fois par PC et par projet

- **APK Quest :** Android SDK, NDK et JDK 21 (environ une heure d'installation), le support Android du moteur (Epic
  Games Launcher ▸ Library ▸ 5.9 ▸ Options ▸ **Android**), Visual Studio 2022 avec C++. **Build web :** Emscripten.
- **WebShip ▸ Meta Quest 3 ▸ Set up project for Quest...** (panneau : **Set up project for Quest...**) : pour
  l'application Quest et le build web Unreal. WebShip enregistre, ferme Unreal, ajoute un petit module C++, les plugins
  VR, les réglages Quest et web et le contenu des modèles, compile (quelques minutes), puis rouvre Unreal et indique le
  résultat. En cas d'échec, le projet est remis dans son état d'origine. Il faut Visual Studio 2022 avec C++, et un nom
  de projet sans accents ni espaces (lettres, chiffres et _).
- Ouvrez la map sur laquelle l'application doit démarrer (ce doit être la Game Default Map du projet), réglez la
  saisie et les variantes (chapitre 8), puis **Set up VR for this map** (ajoute un NavMesh pour la téléportation).
  Relancez-le après chaque modification de `variants.json`.

### Connexion du casque

1. **Mode développeur**, une fois par casque : dans l'application mobile **Meta Horizon**, Appareils ▸ votre Quest ▸
   Paramètres du casque ▸ **Mode développeur** activé, puis redémarrez le casque.
2. Branchez un câble USB-C **de données** sur le PC, Quest Link désactivé, mettez le casque et acceptez
   **Allow USB debugging ▸ Always allow**.
3. **Check Quest connection** (panneau : **Check connection**) indique si le PC voit le casque.

### Construire, installer, lancer

| Entrée de menu (bouton du panneau) | Ce que vous obtenez |
| --- | --- |
| **Build Quest APK (Development)** / **(Shipping)** (**Build APK**) | Development a des journaux et une console ; Shipping est la version à distribuer |
| **Install and launch on Quest** (**Install and launch**) | Installe le dernier APK en USB et le lance |
| **Build web (Development) and play** / **Build web (Shipping)** (**Build web**) | La version web Unreal (WebGPU, Chrome ou Edge sur ordinateur, sans VR) |
| **Play last web build** (**Play last build**) | Sert le dernier build web en local et l'ouvre |

Les builds enregistrent d'abord votre travail et tournent dans leur propre fenêtre. Le premier build prend de 5 à
15 minutes, les suivants de 1 à 5. Chacun se termine par un rapport (tailles, contrôles). Les résultats sont dans
`<Project>\Saved\WebShip\` (**Open output folder**).

## 13. Le fichier de réglages du projet (intake.json)

Chaque projet garde ses réglages WebShip dans `<Project>\WebShip\intake.json`. L'import l'écrit, les cartes du panneau
en modifient des parties, et chaque étape le lit. Éditez-le avec un éditeur de texte quand un chapitre vous y invite ;
gardez un JSON valide (virgules, guillemets). Quand un réglage figure dans le fichier, WebShip conserve votre valeur
aux passages suivants.

### Un petit exemple

```json
{
  "name": "Greenhouse",
  "profile": "interior",
  "profile_source": "user",
  "start_camera": "Camera_Entrance",
  "lighting": {
    "preset": "golden_hour",
    "backend": "gpu",
    "bake_quality": "Production",
    "scenarios": ["night"]
  },
  "materials": {
    "assign": { "Silver": "white_aluminium" },
    "glass": { "max_opacity": 0.12 }
  },
  "lights": { "groups": { "Kitchen": ["Spot_Kitchen*", "Pendant_*"] } },
  "web": { "tiers": true, "texture_cap": 2048 }
}
```

### Les clés que vous modifierez le plus souvent

| Clé | Ce qu'elle règle |
| --- | --- |
| `name` | Le titre du projet sur l'écran de chargement du viewer |
| `profile`, `profile_source` | Le type de scène (`interior`, `exterior`, `large_site`, `product`) ; `"profile_source": "user"` fait garder votre choix |
| `start_camera` | La caméra Twinmotion sous laquelle la visite commence |
| `start_point` | Un point de départ à vous (quand le point automatique tombe dans un meuble) |
| `prep_stage` | `"edit"` : vous continuez à travailler sur une map aux objets séparés ; l'étape Ship crée la copie optimisée pour les builds. Relancez Ship après chaque modification |
| `zones` | Tailles des zones de visite, intermédiaire et lointaine (extérieurs) |
| `lighting` ▸ `preset`, `hdri`, `hdri_exposure`, `sun`, `hdri_rotation_deg` | Ciel et soleil (écrits par la carte **Lighting**) |
| `lighting` ▸ `backdrop_mode`, `backdrop` | Le fond projeté : `auto`, `on`, `off` ; son centre, son rayon et sa hauteur |
| `lighting` ▸ `utc_offset_hours`, `north_yaw` | Corriger le fuseau horaire du soleil et le nord du modèle |
| `lighting` ▸ `backend`, `bake_quality`, `gpu` | Calculateur (`cpu`, `gpu` ; absent = Auto), qualité, vos valeurs GPU Lightmass figées (écrits par la carte **Bake lighting**) |
| `lighting` ▸ `bake` | `"full"` (par défaut), `"fast"` (essai rapide : soleil et ciel seuls, qualité Medium) ou `"quest"` |
| `lighting` ▸ `bake_gate`, `test_quality`, `test_bake` | Le contrôle mesuré, la qualité et les limites du bake de test |
| `lighting` ▸ `scenarios` | Les ambiances lumineuses du viewer (chapitre 8) |
| `materials` ▸ `assign`, `glass` | Réaffectation des matériaux et règle des vitrages (chapitre 5) |
| `lights` ▸ `groups` | Les groupes de lampes des interrupteurs du viewer |
| `web` ▸ `tiers`, `texture_cap`, `near_colour_mb` | Qualité et poids de l'export web |

Les valeurs par défaut de chaque type de scène (budgets, tailles de zones, seuils du bake) viennent des profils du
dossier `Templates\Profiles` du plugin : `interior`, `exterior`, `large_site`, `product`. Une clé du même nom dans
`intake.json` les remplace pour un projet.

## 14. Ligne de commande (tm-step.ps1, export-all.ps1)

Tout ce que fait le menu peut aussi tourner sans l'éditeur, pour les travaux longs ou l'automatisation. Fermez
l'éditeur du projet avant une étape `tm-step.ps1` (elles écrivent la map) ; l'export web peut tourner éditeur ouvert.
Chaque étape écrit un rapport dans `<Project>\WebShip\reports\`.

### tm-step.ps1 : une étape de préparation, ou toutes

```powershell
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step all -From lighting
C:\WebShip\Tools\tm-step.ps1 -Project D:\Projects\MyScene -Step bake -Quality Preview
```

| Option | Valeurs |
| --- | --- |
| `-Step` | `survey`, `plan`, `optimize`, `materials`, `impostors`, `lighting`, `audit`, `density`, `effects`, `bake`, `bakereport`, `start`, `vr`, `ship`, `testbake`, `testbake_gate`, `bakelayers`, `refshots`, `gpuopen`, `all` |
| `-From` | Avec `all` : reprendre à cette étape après un échec |
| `-Quality` | `Preview`, `Medium`, `High`, `Production` (pour `bake`, `testbake`, `bakelayers`) |
| `-Compare` | Avec `testbake` : deux numéros d'essai, par exemple `1,2` (pas de bake, seulement la comparaison) |
| `-EngineDir` | Quand Unreal n'est pas dans son dossier par défaut |

`all` enchaîne plan, optimize, materials, impostors, lighting, audit, effects, start, vr, ship (seulement avec
`prep_stage` à `edit`), bake et bakereport. Hors de `all` : `survey` (rapport seul), `density`, `testbake`,
`testbake_gate` (sauf si le contrôle mesuré est activé), `bakelayers`, `refshots` et `gpuopen` (ouvre l'éditeur avec
GPU Lightmass chargé). Une seule étape à la fois par projet.

### export-all.ps1 : l'export web

```powershell
C:\WebShip\Tools\three\export-all.ps1 -Project D:\Projects\MyScene -Serve
C:\WebShip\Tools\three\export-all.ps1 -Project D:\Projects\MyScene -ServeOnly -Lan
```

| Option | Rôle |
| --- | --- |
| `-Map /Game/...` | Une autre map. Par défaut : `ship_map` dans `intake.json`, sinon `map`, sinon la Game Default Map |
| `-Only gltf,compress` | Seulement certaines étapes (`collision`, `gltf`, `denoise`, `audit`, `probes`, `lights`, `tour`, `audio`, `compress`, `impostors`, `shots`) |
| `-Serve` | Après l'export, l'ouvrir dans le navigateur |
| `-ServeOnly` | Sans export : servir le dernier |
| `-Quest` | Avec `-ServeOnly` : servir vers le casque par adb (`http://localhost:8960/`) |
| `-Lan` | Avec `-ServeOnly` : servir en HTTPS sur le réseau, sans câble |
| `-Port` | Un autre port que 8960 |

### webship-batch.ps1 : plusieurs projets, sans surveillance

Un lot (batch) prend une liste de projets Twinmotion (ou d'exports Datasmith) et les mène à travers toute la chaîne, l'un
après l'autre ou côte à côte, sans personne devant la machine, et écrit un seul rapport. Chaque étape appelle un outil
qui marche aussi seul (`tm-intake`, `tm-step.ps1`, `export-all.ps1`) : une étape en échec se relance et se lit donc à la
main.

**Le fichier de travail.** `batch.json` :

```json
{
  "batch": "week50",
  "defaults": {"profile": null, "quality": "Production", "outputs": ["web", "quest_app"]},
  "projects": [
    {"tm": "D:\\Scenes\\Serre\\Serre.tm", "name": "Serre"},
    {"tm": "D:\\Exports\\Loft\\Loft.udatasmith", "name": "Loft", "quality": "Medium"}
  ]
}
```

Ou un `batch.csv` rempli dans un tableur (seul `tm` est obligatoire ; une cellule vide prend la valeur par défaut ; un
CSV n'a pas de bloc `defaults` : passez `--defaults defaults.json`) :

```
tm,name,profile,quality,outputs
D:\Scenes\Serre\Serre.tm,Serre,,Production,web;quest_app
```

| Clé | Sens | Par défaut |
| --- | --- | --- |
| `tm` | le `.tm`, ou un `.udatasmith` (il n'y a alors pas d'étape d'export). Gardez ses dossiers `_Assets` et `Content` à côté | obligatoire |
| `name` | le nom du projet Unreal : une lettre, puis lettres, chiffres ou `_`, 20 caractères au plus ; unique dans le lot | le nom du fichier |
| `profile` | `exterior`, `interior`, `large_site`, `product` (gardé comme votre choix dans `intake.json`) ; `null` laisse l'étape plan décider | `null` |
| `quality` | qualité du bake : `Preview`, `Medium`, `High`, `Production` | celle du projet |
| `outputs` | `web` (dossier du site) et / ou `quest_app` (application Quest) | les deux |
| `intake` | tout ce qu'il faut fusionner dans l'`intake.json` du projet avant la préparation (chapitre 13) | rien |
| `timeout_min` | minutes par étape, par exemple `{"bake": 480}` | export 60, import 120, prepare 240, bake 240 (ou selon la taille de la scène), web 120, app 30, publish 30 |
| `reuse_project` | `true` autorise un dossier de projet qui existe déjà | `false` |
| `publish`, `publish_command` | `"site"` et une liste d'arguments, pour lancer votre propre commande de publication | désactivé |

Le fichier est vérifié avant tout démarrage ; une erreur nomme la ligne en cause.

**Le lancer**, dans PowerShell :

```powershell
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --dry-run
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --from bake
C:\WebShip\Tools\batch\webship-batch.ps1 run D:\Jobs\week50.json --only web
C:\WebShip\Tools\batch\webship-batch.ps1 status week50
C:\WebShip\Tools\batch\webship-batch.ps1 watch
```

`--dry-run` affiche chaque commande et ne change rien. `--from <étape>` refait cette étape et toutes les suivantes ;
`--only <étape>` refait cette seule étape. `--collect` copie les résultats terminés dans `<data_root>\out\<name>\`.
`run` se termine par le code 0 quand tous les projets sont finis, 1 sinon.

**Les étapes**, dans l'ordre :

| Étape | Ce qui tourne |
| --- | --- |
| `export` | Le pilote Twinmotion transforme le `.tm` en `.udatasmith`. Sautée quand le travail donne un `.udatasmith` |
| `import` | Vérification de la scène, nouveau projet dans `projects_root`, import sans fenêtre |
| `prepare` | Le `profile` et l'`intake` du travail vont dans `WebShip\intake.json`, puis les étapes `tm-step.ps1` jusqu'au bake (`ship` seulement avec `"prep_stage": "edit"`) |
| `bake` | Le bake et bakereport de `tm-step.ps1` ; avant, un bake de test et sa barrière quand `lighting.bake_gate` vaut `measured`. Sautée pour l'éclairage dynamique (extérieurs) |
| `web` | `export-all.ps1`, puis le dossier du site (`<Project>\Saved\WebShip\Three-Site`) |
| `app` | Le dossier de l'application Quest ; l'APK aussi là où Docker a le conteneur `w2n` (chapitre 10). Sans lui, l'étape passe avec la note « APK not packed » |
| `publish` | Désactivée. Mettre un site sur GitHub Pages reste une décision humaine ; elle lance votre `publish_command` seulement si le travail indique `"publish": "site"` |

**Le dossier de dépôt.** `watch` regarde `<data_root>\inbox` toutes les 10 secondes. Un fichier `.tm`, un fichier
`.udatasmith` (avec son dossier `_Assets`) ou un dossier d'export Twinmotion complet déposé là, et laissé tranquille 30
secondes, devient un nouveau lot dont les résultats sont copiés dans `<data_root>\out\<name>\`. `inbox\defaults.json`
(les mêmes clés qu'un bloc `defaults`) s'applique à tout ce qui est déposé. Laissez `watch` tourner dans une tâche
planifiée du poste de build.

**Où vont les fichiers.**

| Où | Quoi |
| --- | --- |
| `<data_root>\jobs\<batch>\report.html` | Le rapport en direct, réécrit après chaque étape : une ligne par projet, état et durée de chaque étape, rapport de bake, liens vers les résultats et les journaux. Ouvrez-le pendant le lot |
| `<data_root>\jobs\<batch>\<name>\logs\<stage>-<try>.log` | Tout ce qu'une étape a affiché |
| `<projects_root>\<name>\` | Le projet Unreal, avec ses `WebShip\reports\` et `WebShip\three\` comme à la main |
| `<data_root>\out\<name>\` | Avec `--collect` ou `watch` : le site, l'APK, les rapports |

**Quand un projet échoue.** Une étape en échec est retentée une fois toute seule. Si elle échoue encore, ce projet
s'arrête là, avec sa raison dans le rapport, et les autres continuent. Une étape qui dépasse son temps limite est
arrêtée et pas retentée : augmentez son `timeout_min`. **Pour reprendre, relancez la même commande** : chaque projet
repart à sa première étape non terminée (dans `prepare` et `bake`, à l'étape qui a échoué) ; les projets finis ne sont
pas touchés. **Ctrl+C** arrête les étapes en cours et les remet en attente.

**Limites de places.** Les limites valent pour tous les lots qui tournent sur la machine : un seul Twinmotion à la fois
(l'étape `export`), au plus `max_editors` éditeurs sans fenêtre en même temps (`import`, `prepare`, `web`), un bake par
GPU (`gpus`). Les deux nombres viennent du `machine.json` de la machine. Deux étapes d'un même projet ne tournent jamais
ensemble.

**Le poste de build.** L'étape `export` pilote la fenêtre de Twinmotion : la machine a besoin d'un **bureau ouvert et
déverrouillé** (ni écran de verrouillage, ni économiseur d'écran, ni veille). L'étape de l'installateur propre au poste de
build affiche comment créer un **compte à ouverture de session automatique**, local et non administrateur, pour le lot
(chapitre 2) ; connectez-vous une fois à Twinmotion avec ce compte. Toutes les autres étapes tournent sans fenêtre. Avec
un `.udatasmith` dans le travail, rien n'a besoin du bureau.

### Le pilote Twinmotion et tm_intake.py

Ils tournent avec le Python du moteur (`<Engine>\Binaries\ThirdParty\Python3\3.13\Win64\python.exe`).

- `driver.py export <fichier.tm> <dossier_sortie>` (dans `Tools\twinmotion`) : l'export sans clic, vérifié par rapport
  au `.tm`. Options : `--version 2026.2` (profil Twinmotion ; `2025.2` existe aussi), `--assisted` (vous cliquez, il
  remplit la boîte d'enregistrement), `--fallback-assisted` (assisté quand une étape échoue), `--unattended` (poste de
  build : n'attend pas votre propre activité, ferme Twinmotion en cas d'échec), `--timeout <secondes>`.
- `driver.py probe` : liste les fenêtres d'un Twinmotion ouvert, pour voir ce que voit le pilote.
- `driver.py calibrate --version <profil>` : Twinmotion ouvert, une personne enregistre les vignettes de référence d'une
  nouvelle version de Twinmotion.
- `tm_intake.py <fichier.tm> --auto` (dans `Tools`) : l'import d'un nouveau projet avec le pilote pour l'export, et le
  mode assisté quand une étape échoue. Équivalent : `tm-intake.ps1 -Tm <fichier.tm> -Auto`.
- `tm_intake.py --cpp` : un projet C++ (pour les builds Unreal Quest et web) au lieu d'un projet du modèle WebXR.
  `--no-open` : n'ouvre pas le rapport d'import à la fin. `--engine <dossier Engine>` : un autre moteur.

### Autres scripts

- `Tools\webship.ps1 -Target Quest -Project <dossier> -Config Shipping` : les builds Unreal (`-Target Web` ;
  `-InstallOnly -Launch` installe le dernier APK).
- `Tools\install-into-project.ps1`, `Tools\tm-intake.ps1`, `Tools\setup-pc.ps1` : chapitres 2 et 4.

## 15. Dépannage

| Symptôme | Que faire |
| --- | --- |
| Pas de menu **WebShip** | Lancez `install-into-project.ps1` pour le projet ; cherchez « WebShip: » dans l'Output Log. Les plugins ont peut-être été compilés pour une autre version du moteur : acceptez la recompilation (Visual Studio), ou téléchargez la version adaptée |
| « Tools/webship.ps1 not found » depuis une entrée de menu | Le plugin vient du zip « plugin seul » : installez la boîte à outils et reliez-y le projet |
| Une fenêtre de script s'ouvre et se ferme aussitôt, ou dit « not digitally signed » | Le zip n'a pas été débloqué : débloquez les fichiers du dossier WebShip et réessayez |
| Les boutons du panneau ne font rien | Fermez l'onglet du panneau et rouvrez-le par **WebShip ▸ Setup ▸ Open WebShip panel** |
| Une ligne ou un bouton décrit ici manque dans le panneau | **WebShip ▸ Setup ▸ Rebuild panel (reset design)** |
| Twinmotion : « Please select the root folder of your Unreal Engine project » | Collez le dossier que WebShip a mis dans le presse-papiers et entrez **dans** ce dossier avant d'enregistrer |
| Une étape dit « editor is open » | Fermez l'éditeur du projet ; les étapes sans fenêtre écrivent la map |
| Une étape dit « another headless step is still running » | Attendez, ou terminez `UnrealEditor-Cmd.exe` dans le Gestionnaire des tâches |
| Feuilles et herbe dessinées en rectangles | Relancez l'étape Materials, puis Impostors, puis l'export |
| Verre invisible d'un côté, ou qui fait miroir | Relancez l'étape Materials, puis le bake et l'export |
| Une ossature ou un objet montre plusieurs matériaux sans rapport | Réaffectez-les par leur nom dans `materials.assign` (chapitre 5), puis relancez Materials |
| L'audit échoue avec « Fix in the source » | Ouvrez `bake_audit.md`, section **Fix in the source**. Objet en miroir : faites une vraie symétrie dans le logiciel source. Maillage abîmé : nettoyez-le ou remodélisez-le. Réimportez, puis `-Step all -From plan` |
| Unreal s'arrête sur « Plugin Fab failed to load » | Le Launcher d'Epic Games a mis Fab à jour séparément du moteur. Dans le Launcher : Unreal Engine ▸ Bibliothèque ▸ 5.9 ▸ la flèche ▸ **Verify**, puis mettez à jour. Les projets du modèle WebXR ont Fab désactivé et s'ouvrent quand même. `Install-WebShip.ps1` signale l'écart |
| La tuile WebXR manque dans New Project | Redémarrez Unreal. Relancez `Install-WebShip.ps1` (PowerShell administrateur). Vérifiez que le dossier `<Engine>\..\Templates\TP_WebXR_BP` existe |
| L'export Twinmotion s'arrête sur une fenêtre inconnue | Ouvrez les captures du pilote dans `<out>\_driver`. `driver.py probe` liste les fenêtres que Twinmotion affiche. Passez en mode assisté : `--assisted`, ou `--fallback-assisted` (les entrées de menu d'import le font déjà), puis cliquez vous-même **File ▸ Export to Datasmith file ▸ Optimized** |
| Un projet du lot a échoué | Ouvrez le `report.html` du lot (`<data_root>\jobs\<batch>`) : il nomme l'étape et la raison ; le journal de l'étape est dans le dossier `logs` du projet. Corrigez la cause, puis relancez la même commande : elle reprend à l'étape en échec |
| Plafonds ou pièces noirs après un bake | Les lumières sont **Movable**, ou aucune lumière n'entre : passez-les en Static ou Stationary et refaites le bake |
| Noir ou taché après la régénération des UV de lightmap par l'audit | L'ancien bake ne correspond plus : refaites le bake, puis l'export |
| Intérieur tout sombre après l'étape Lighting | Ni lampe ni soleil à l'intérieur : ajoutez des lumières, ou augmentez **Exposure** dans la carte Lighting |
| Le bake GPU est passé sur le CPU | Le message dit pourquoi : pas de carte RTX, Visual Studio absent, scène trop lourde pour la carte, ou échec du bake GPU |
| Vous démarrez hors de la maison, ou dans un meuble | Relancez l'étape Start, ou renseignez `start_camera` / `start_point` dans `intake.json` |
| Impossible de sélectionner un objet isolé (un gros objet par zone) | La map a été optimisée sur place : utilisez `"prep_stage": "edit"` (chapitre 13) |
| L'export web échoue sur « gltf » | Lisez son journal dans `<Project>\Saved\WebShip\Logs\`. La map doit être précalculée |
| Scène web noire ou grise | La map n'est pas précalculée : faites le bake, puis réexportez. Ou ajoutez `?exposure=1.5` à l'adresse |
| Export web très long | Le précalcul des matériaux domine : fusionnez les matériaux identiques (`"prep": {"dedupe_materials": 1}`), puis relancez Optimize |
| La page ne s'ouvre pas dans le casque | Même réseau ? Autorisez Python dans le pare-feu Windows pour les réseaux privés |
| La page s'ouvre dans le casque mais sans ENTER VR | L'adresse commence par `http://` au lieu de `https://`, ou la page d'avertissement a été fermée au lieu d'être franchie (Advanced ▸ Proceed) |
| Chargement bloqué dans le casque | Le casque a besoin d'internet (le viewer charge three.js en ligne) |
| « port 8960 is already in use » | Une autre prévisualisation tourne encore : fermez sa fenêtre, ou utilisez `-Port 8962` |
| Un bouton de variante affiche « n/a » | Son matériau n'est pas dans le projet, ou l'option a été ajoutée après le dernier export : vérifiez le nom dans variants.json, réexportez |
| « No Quest in adb devices » | Mode développeur désactivé, câble de charge seule, ou **Allow USB debugging** non accepté dans le casque |
| L'application native reste noire | Lisez `adb logcat -s webxr-host` ; reconstruisez le dossier de l'application avec `build.mjs` |
| Application native : manettes ou mains invisibles | Le premier build s'est fait hors ligne : construisez une fois avec internet |
| Le build Quest Unreal échoue dans Gradle | Utilisez le JDK 21 (17 à 23 conviennent), pas le JDK 25 d'Android Studio. **Check setup (doctor)** |

Tous les rapports et journaux sont dans `<Project>\WebShip\reports\` et `<Project>\Saved\WebShip\Logs\` ; lisez-les
avant de changer des réglages.

## 16. Glossaire

| Terme | Sens |
| --- | --- |
| **APK** | Fichier d'application Android. Le Quest installe ses applications à partir d'APK |
| **adb** | L'outil en ligne de commande d'Android qui dialogue avec le casque en USB ou en Wi-Fi |
| **Bake** (précalcul) | Calculer à l'avance la lumière (rebonds et ombres douces compris) dans des textures, pour qu'elle ne coûte rien à l'affichage |
| **Audit du bake** | Le contrôle d'une map par WebShip avant le bake : ce qui le rendrait lent ou laid, et comment le corriger |
| **Backdrop** (fond projeté) | L'image du ciel projetée sur le sol autour du bâtiment |
| **Datasmith** | Le format d'Epic pour faire passer une scène Twinmotion ou SketchUp dans Unreal |
| **ENTER VR** | Le bouton du viewer qui lance la session VR dans le Quest Browser |
| **GPU Lightmass / CPU Lightmass** | Les calculateurs d'éclairage d'Unreal, sur la carte graphique (rapide) ou sur le processeur |
| **HDRI** | Photo à 360° d'un ciel avec de vraies valeurs de lumière, utilisée comme ciel et comme source de lumière |
| **Imposteur** | Une version plate et texturée d'une plante lointaine, bien moins coûteuse à afficher |
| **intake.json** | Le fichier de réglages WebShip du projet |
| **Lightmap** | Texture qui contient la lumière précalculée d'une surface |
| **UV de lightmap** | La façon dont une surface est dépliée sur sa lightmap ; les chevauchements donnent des taches sombres ou baveuses |
| **Niagara** | Le système de particules d'Unreal (feu, fumée, pluie) |
| **Poly Haven** | Une bibliothèque gratuite d'HDRI et de ressources sous licence CC0 |
| **Profil** | Un type de scène (intérieur, extérieur, grand site, produit) avec ses budgets et ses seuils |
| **Quest Browser** | Le navigateur web des casques Meta Quest ; il prend en charge WebXR |
| **Installation manuelle** (sideloading) | Installer soi-même un APK, hors du Horizon Store |
| **three.js** | La bibliothèque 3D JavaScript sur laquelle repose le viewer web de WebShip |
| **Bake de test** | Un bake Preview rapide sur une copie de la map, noté par des chiffres |
| **Variante** | Un matériau de rechange que le visiteur peut choisir dans le menu |
| **Lightmap volumétrique** | Lumière précalculée stockée dans une grille 3D, utilisée pour les petits objets, la végétation et ce qui bouge |
| **WebXR** | La norme web qui permet à une page de fonctionner en VR |
| **webxr-to-native** | L'outil libre qui empaquette le viewer web en application Quest native |
