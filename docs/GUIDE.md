# Guide détaillé de Facto

> Retour au [README](../README.md).

## Application Windows

**Scanner un document** (version 1.3) pilote les scanners installés avec un pilote Windows WIA. Choisir vitre ou chargeur, couleur ou gris, puis scanner chaque page. L’aperçu permet de tourner, réordonner et retirer les pages. Les pages en attente sont conservées dans `.facto/scans` et reprises après redémarrage. Au premier enregistrement, l’utilisateur choisit le dossier où créer les sous-dossiers des scans, même en dehors du dossier suivi. Ce choix est mémorisé pour cet espace de données et peut être modifié avec « Changer l’emplacement ». Annuler conserve les pages. Un dossier indisponible doit être remplacé ou reconnecté. Les fichiers hors du dossier suivi ne figurent pas dans son explorateur ni sa sauvegarde. L’utilisateur saisit un numéro obligatoire (chiffres uniquement). L’enregistrement crée client-exemple suivi de ce numéro, sans espace, comme dossier et comme nom du PDF : client-exemple2598/client-exemple2598.pdf. Un suffixe identique est ajouté au dossier et au PDF en cas de collision. L’enregistrement assemble un PDF dans ce sous-dossier de l’emplacement choisi et l’indexe dans Mes documents, sans écraser les fichiers existants. Le chargeur fonctionne page par page ; le verso nécessite de retourner la feuille. Le connecteur utilise Windows PowerShell et WIA en processus STA masqué, avec arrêt et délai maximal ; aucune dépendance supplémentaire ni service distant. Les tests `tests/test_scanning.py` couvrent publication, reprise, collisions, isolation et erreurs. Le matériel réel doit disposer d’un pilote WIA et être reconnu par Windows.

La version autonome se trouve dans **output/windows/Facto/**. Double-cliquer sur **Facto.exe** ouvre la fenêtre Windows. **LANCER.cmd** donne maintenant priorité à cette version. Aucun Python n’est nécessaire sur le PC de destination ; Windows 10/11 x64 et Microsoft Edge WebView2 sont requis.

Au premier lancement, **Choisir mon dossier** ouvre le sélecteur Windows. La version livrée ne contient aucun document ni donnée d’entreprise préchargés. Le dernier dossier choisi est mémorisé dans `%LOCALAPPDATA%/Facto/preferences.json`. **Changer de dossier** est accessible dans Mes documents, la barre latérale et les informations de l’application. Annuler conserve le dossier actuel ; un dossier mémorisé indisponible ramène à l’accueil de sélection.

L’explorateur affiche les vrais fichiers et sous-dossiers, sans copier leurs octets dans l’application. Les ajouts et modifications externes sont détectés périodiquement. Les commandes de création, renommage, déplacement et suppression agissent sur les vrais fichiers ; la suppression passe par une corbeille restaurable. Chaque dossier possède son propre espace de facturation dans un sous-dossier caché `.facto` : clients, factures, devis, règlements et réglages. Changer de dossier conserve l’ancien espace. Les fichiers externes sont suivis sans déduire automatiquement de montants ou de paiements de leur nom.

Les exports PDF, CSV, originaux et sauvegardes utilisent le dialogue Windows « Enregistrer sous », avec le dossier choisi proposé par défaut. La fermeture et le changement de dossier attendent l’enregistrement des modifications. Un second lancement sur le même profil réactive la fenêtre existante. **Facto pour Windows** permet d’ouvrir le dossier suivi et de préparer une sauvegarde complète.

Pour changer de PC, copier l’application et le dossier de documents complet, y compris son sous-dossier caché `.facto`, puis sélectionner cette copie sur le nouveau PC. La sauvegarde contient `fichiers/` pour les documents et `etat/` pour le contenu à restaurer dans `.facto`. L’archive de l’application seule ne contient pas les données de l’utilisateur. Les anciennes données préchargées de la version 1.0 restent conservées hors de l’application dans une copie de sécurité locale.

Construction reproductible : installer `requirements-desktop.txt` dans un environnement privé, puis exécuter `python -m PyInstaller distribution/Facto.spec --distpath .qa/windows-dist --workpath .qa/pyinstaller`. Le fichier spec refuse d’écraser un dossier contenant Donnees. `distribution/assembler_windows.py --application <dossier Facto> --zip <archive.zip>` prépare par défaut une archive vide de données utilisateur, avec contrôle CRC et empreinte SHA-256. `--donnees` est réservé à la fabrication explicite d’une archive privée. Les tests du dossier suivi sont dans `tests/test_workspace.py`, ceux du pont Windows dans `tests/test_desktop.py`.


Ouvrir **LANCER.cmd**, puis renseigner **Mon entreprise**. L’outil est prévu pour une entreprise française avec TVA, en euros, pour les opérations nationales courantes. Il fonctionne sur cet ordinateur, sans compte et sans envoi automatique de documents ou de données à un service externe.

## Utilisation

1. Renseigner les coordonnées, le SIREN, la forme juridique, le capital si applicable et le numéro de TVA. Ajouter éventuellement un logo et les coordonnées de règlement.
2. Vérifier le format de facture **AAAAMMJJ** et régler la série des devis si nécessaire.
3. Créer un devis ou une facture et suivre les trois étapes **Le client → Les travaux → Vérifier & terminer**. Les brouillons sont enregistrés pendant la saisie.
4. Télécharger un PDF de brouillon pour le relire, puis **Émettre** et **Valider et numéroter**. Le document émis et son PDF sont figés ensemble.
5. Un devis émis peut être marqué accepté puis repris dans une facture. Une facture peut recevoir des règlements partiels ou complets. Pour la corriger intégralement, créer un **avoir total**, qui référence la facture et reprend son montant. Un avoir ne déclenche pas de remboursement bancaire.

Le code postal, le SIREN et le numéro de TVA du client sont facultatifs, dans le carnet comme dans les factures et devis. Un SIREN renseigné conserve le contrôle de format à neuf chiffres. La saisie des factures conserve uniquement la date d’émission ; la date de réalisation / livraison et l’échéance de règlement sont retirées du formulaire, de l’aperçu et des nouveaux PDF. Aucune échéance cachée n’est générée. Les devis conservent leur date de validité et leurs raccourcis de durée. Les coordonnées de l’entreprise émettrice suivent leurs contrôles existants.

Un spécimen avec données fictives permet d’explorer l’éditeur ; il ne peut jamais être émis comme document réel. Aucun document n’est envoyé au client par l’application.

**Mes documents** s’ouvre sur un explorateur de dossiers. Les boutons **Nouvelle facture**, **Nouveau devis** et **Reprendre un chantier** restent disponibles. Les nouveaux documents créés dans Facto sont accessibles dans le dossier dédié **Factures et devis créés**, qui apparaît dès qu’il contient un document. Reprendre un modèle crée un nouveau brouillon : les dates sont actualisées et les acomptes antérieurs ne sont pas repris. Le client enregistré apparaît sous forme de fiche compacte ; **Modifier** permet de consulter ou changer ses coordonnées. Le choix **Ajouter un nouveau client** vide les coordonnées du précédent client dans le brouillon.

L’étape **Les travaux** propose deux modes : **Prix global** (par défaut) pour saisir un seul montant HT et un taux de TVA pour tous les travaux, ou **Par prestation** pour attribuer un montant HT et un taux à chaque description. Aucun champ de quantité n’est affiché. Le choix est conservé dans les brouillons, chantiers, duplications et conversions de devis. Les deux présentations PDF et l’aperçu respectent ce choix. Les PDF déjà émis restent figés.

Le passage au prix global additionne les montants HT et conserve les descriptions ; il demande un taux de TVA identique sur toutes les prestations. Le passage du global au détail place le montant sur la première prestation et les suivantes à zéro, avec un message invitant à répartir les prix. Les anciens détails ne sont plus regroupés automatiquement à l’ouverture. Le prix affiché par prestation tient compte du calcul des anciennes lignes ; modifier ce montant le remplace par un forfait pour la prestation. Le mode global accepte 50 descriptions de 1 200 caractères (12 000 au total) ; le mode par prestation accepte 100 lignes.

Les champs de travaux, montant et TVA sont synchronisés pendant la frappe, au changement de valeur et à la sortie du champ. La navigation entre étapes et les actions d’enregistrement ou d’export relisent aussi les valeurs visibles du formulaire avant de poursuivre. Le contrôle `node tests/ui/check_input_commit.cjs`, sur l’instance de test isolée au port 47834, vérifie les saisies sans événement `input`, les virgules décimales et les modifications pendant l’enregistrement automatique.

### Contacts et chantiers réutilisables

Un même client peut avoir plusieurs interlocuteurs. Le champ **Interlocuteur pour ce document** reste visible lorsque la fiche client est réduite et propose les noms déjà mémorisés. Le contact choisi est propre au document. Enregistrer un chantier ajoute son interlocuteur au carnet sans remplacer le contact par défaut du client. Modifier le carnet ou un chantier ne modifie jamais un document déjà émis.

Dans l’étape **Les travaux**, **Mémoriser ce chantier** conserve la référence, le contact et les prestations avec leurs tarifs pour le client sélectionné. La sélection d’un chantier affiche son contact et son montant HT ; **Reprendre** applique ces données au brouillon. Le raccourci **Reprendre un chantier** de l’accueil prépare directement une nouvelle facture à la date du jour. Les dates d’origine, numéros de facture et acomptes ne font pas partie du modèle de chantier. Un changement de chantier est bloqué si un acompte a déjà été saisi dans le brouillon, afin de le vérifier d’abord.

Le prix global porte sur l’ensemble des travaux décrits : « Réparation de 2 câbles » pour 500 € HT produit 100 € de TVA à 20 % et 600 € TTC. Aucun nombre mentionné dans le descriptif n’est utilisé pour multiplier ce prix. Les chantiers mémorisent la liste de travaux, le mode de prix et les montants ; ils sont inclus dans la sauvegarde SQLite.

### Présentation chantier

Le modèle **Chantier - travaux et montants** reprend une présentation sobre en noir et blanc : coordonnées de l’entreprise en haut à gauche, facture et client à droite, descriptif des travaux avec référence du chantier, puis bloc de règlement et récapitulatif HT / TVA / TTC / acompte / solde. La présentation détaillée reste disponible, au choix pour chaque document et par défaut dans **Mon entreprise**.

Un interlocuteur peut être ajouté au client, ainsi que le nom de la banque et une mention d’exigibilité de TVA dans les coordonnées de l’entreprise. En mode par prestation, chaque travail affiche son montant HT et son taux de TVA ; les quantités et prix unitaires ne sont pas affichés.

Le champ **Acompte déjà reçu** représente uniquement un règlement réel antérieur à la facture. Sa référence est nécessaire avant validation. Ce montant est inclus une seule fois dans le suivi des règlements et déduit du solde, sans changer le total HT ni la TVA de la prestation. Ce champ ne crée pas une facture d’acompte. La facture déjà émise conserve son PDF initial après l’enregistrement de règlements ultérieurs.

Un modèle de présentation non émis a été préparé à partir du PDF fourni. Il ne reprend pas son numéro dans la série des documents émis ; les informations absentes du PDF restent à compléter. Le fichier source n’est pas modifié.

Les prix unitaires sont arrondis au centime, les quantités acceptent trois décimales et les remises sont appliquées ligne par ligne. Les montants HT des lignes sont arrondis au centime, puis la TVA est calculée par taux sur les bases regroupées, avec arrondi au centime. Le calcul autoritaire utilise les nombres décimaux en Python ; l’aperçu utilise des entiers.

Les factures portent leur date au format **AAAAMMJJ**, par exemple `20261029`. Les devis et avoirs conservent des séries distinctes avec préfixe. En mode automatique, une date d’émission antérieure à la dernière facture active est refusée, sauf pour réutiliser un numéro libéré par la corbeille. Le numéro est attribué dans une transaction avec le contenu et le PDF, uniquement si la validation et la génération aboutissent. Les modifications concurrentes d’un même brouillon et les tentatives d’attribuer deux fois un même numéro sont détectées.

## Données et sauvegardes

Dans l’application Windows, le fichier `.facto/facto.sqlite3` du dossier choisi contient l’entreprise, les clients, les documents, les PDF émis et les règlements. Le mode navigateur historique utilise `.data/facto.sqlite3` dans le projet. Les PDF émis restent identiques si les coordonnées de l’entreprise changent ensuite. Le SIREN de cet espace est figé après la première émission.

**Sauvegarder mes données** télécharge une archive ZIP contenant une copie cohérente de la base. Conserver régulièrement cette archive sur un autre support. Pour restaurer : arrêter Facto, conserver une copie du dossier `.data` existant, remplacer `.data/facto.sqlite3` par la base contenue dans la sauvegarde, puis relancer. L’export CSV contient les documents émis avec leur ventilation HT, TVA et TTC.

Le serveur écoute uniquement sur `127.0.0.1:47833`. Les API nécessitent un jeton de session et les en-têtes d’hôte sont contrôlés. **Arrêter Facto** coupe le serveur. Un second lancement rouvre l’instance existante.

## Périmètre et facturation électronique

Facto génère des PDF et n’est pas connecté à une plateforme agréée. Il ne transmet pas de facture électronique structurée et ne réalise pas de e-reporting. Les obligations françaises d’émission s’appliquent depuis septembre 2026 aux grandes entreprises et ETI, et à partir de septembre 2027 aux PME et micro-entreprises ; la réception concerne déjà toutes les entreprises assujetties. Les mentions propres au secteur doivent être renseignées dans le champ prévu.

Les exports ne constituent pas une signature électronique ou une preuve d’envoi au client. Les identifiants d’entreprise sont contrôlés en structure, sans vérification auprès de VIES ou du registre des entreprises. La facturation internationale, l’autoliquidation automatisée, les factures d’acompte, les avoirs partiels et les déclarations fiscales ne sont pas intégrés.

Références consultées le 24 octobre 2026 : [mentions obligatoires](https://entreprendre.service-public.gouv.fr/vosdroits/F31808), [calendrier de facturation électronique](https://www.impots.gouv.fr/professionnel/questions/partir-de-quand-suis-je-concerne-par-la-reforme-de-la-facturation), [plateformes agréées](https://www.impots.gouv.fr/facturation-electronique-et-plateformes-agreees).

## Développement et vérification

Avec Python 3.12 : installer `requirements.txt` (ou `requirements-desktop.txt` pour la fenêtre Windows), puis lancer `python facto/app.py --open-browser`. La base utilise SQLite et le serveur HTTP de la bibliothèque standard. La police Arial de Windows est intégrée aux PDF ; Helvetica est utilisée si Arial n’est pas disponible.

Tests : installer `requirements-dev.txt`, puis `python -m unittest discover -s tests -t .` depuis la racine du projet. Les exemples et rendus de contrôle se trouvent dans `.qa/`, sans modifier les données réelles de `.data/`.
## Suivi des paiements

L’onglet **Paiements** rassemble automatiquement les factures émises dans Facto et les anciennes factures saisies ou importées. Son tableau reprend l’organisation du suivi d’origine : **N° facture / Chantier et chef de chantier / Bon de commande / HT / TVA / Date / Payé le**. Le détail conserve le TTC, le solde et les versements. Une recherche et des filtres par année de facture ou de paiement permettent de retrouver une intervention. L’export CSV reprend la sélection affichée.

Cliquer dans la colonne **Bon de commande** pour renseigner ou corriger sa référence et, éventuellement, sa date de réception après l’émission de la facture. Une facture récente sans référence affiche **À recevoir** ; une ancienne facture sans référence retrouvée affiche **À renseigner**. Le filtre **Bon de commande manquant** regroupe les deux cas. Le suivi est enregistré séparément du document émis : son PDF, son numéro et ses montants sont inchangés. Les modifications concurrentes d’une référence sont détectées. Effacer la référence et sa date remet le bon en attente. Les anciens codes retrouvés dans les tableaux ont été repris uniquement lorsque le numéro, la date et les montants de facture concordent.

Le bouton **Importer un tableau** accepte un fichier ODT avec les colonnes « N° fac / chantier / HT / TVA / Date / payer le ». Un aperçu précède l’import ; les numéros déjà présents sont ignorés. Une date unique de paiement indique un règlement intégral TTC. Plusieurs dates sans montants explicites restent **À vérifier** : le texte d’origine est conservé, aucun montant reçu n’est inventé et le solde n’entre pas dans le total confirmé à encaisser. Les totaux sont calculés sur les lignes, sans importer les lignes de total du tableau.

Les anciennes factures restent des lignes de suivi : elles ne créent aucun document émis et ne modifient pas la numérotation. Elles peuvent être corrigées ou retirées du suivi. Les règlements partiels et leurs dates se renseignent dans **Modifier la ligne** ; les nouveaux règlements se saisissent avec **Régler**. Tous les montants reçus sont TTC. Le suivi est inclus dans la sauvegarde et dans l’archive de transfert.

## Suppression et corbeille

**Supprimer** est disponible dans Mes documents, l’éditeur et Paiements, pour les dossiers, fichiers, brouillons, factures, devis et avoirs. Une confirmation précise les éléments associés qui seront retirés. Supprimer une facture depuis Paiements retire aussi ses originaux liés ; une facture créée dans Facto disparaît du suivi et ses avoirs associés rejoignent la corbeille. Supprimer un emplacement de fichier dans l’explorateur conserve ses autres copies éventuelles. Une ligne historique n’est retirée automatiquement que lorsqu’aucun de ses originaux n’est encore disponible. Un dossier supprimé est restauré avec son arborescence et ses fichiers.

La **Corbeille**, accessible dans la barre latérale et dans le menu mobile, permet de tout restaurer avec les règlements, les références de bons et les fichiers. Les données et les PDF restent conservés et la corbeille fait partie de la sauvegarde. Une facture dans la corbeille ne bloque plus son numéro : il peut être attribué à une nouvelle facture. La restauration de l’ancienne facture est refusée tant qu’un document actif utilise ce numéro, sans changer aucun des documents. Le retrait d’un avoir de la liste ne modifie pas son contenu ni l’effet de l’avoir déjà émis sur la facture d’origine.


## Explorateur de documents

L’interface conserve les tons bleus avec des panneaux translucides, une navigation flottante et des contrôles arrondis, inspirés de [Liquid Glass](https://developer.apple.com/documentation/TechnologyOverviews/liquid-glass). Des transitions courtes accompagnent les changements de page, l’ouverture des dossiers, la sélection et les fenêtres. Elles respectent le réglage système **réduire les animations** ; les préférences de contraste et de transparence sont également prises en compte. Ces effets concernent l’interface et ne modifient pas les PDF émis.

Dans l’ancienne bibliothèque importée, **Mes documents** reprend l’arborescence de l’archive importée, y compris les dossiers vides et les différents emplacements des fichiers identiques. Le volet gauche, le fil d’Ariane et les boutons précédent, suivant et parent permettent de naviguer. La liste se trie par nom, date, type et taille ; les noms sont triés naturellement, par exemple 2 avant 10. La recherche porte sur le dossier courant et ses sous-dossiers, sur les noms et le texte disponible. Les accents et majuscules n’empêchent pas de retrouver une référence.

**Nouveau dossier**, **Renommer**, **Déplacer** et **Supprimer** permettent de ranger les documents. Sélectionner une ligne pour activer ces commandes ; ouvrir son nom pour afficher le dossier ou l’aperçu. Les touches Entrée, F2 et Suppr sont disponibles quand une ligne est sélectionnée au clavier. Les déplacements et noms sont mémorisés dans la sauvegarde ; l’archive importée et les octets des fichiers originaux restent intacts.

Les PDF disposent d’un aperçu portable de leur première page. **Télécharger l’original** récupère le fichier complet, avec toutes ses pages. Les raccourcis Windows sont conservés comme fichiers téléchargeables ; leur cible n’est pas suivie par l’application.

**Reprendre les travaux** prépare un nouveau brouillon avec un montant global. Les coordonnées et travaux reconnus sont proposés ; le prix et la TVA doivent être vérifiés avant émission. Les anciennes factures sans TVA proposent le taux actuel de l’entreprise lors de leur reprise. L’import historique n’émet aucun document et ne consomme aucun numéro de facture. Les dates de paiement sont rapprochées seulement quand le numéro, la date et les montants concordent ; les versements ambigus restent à confirmer. Les régularisations TVA sont gardées à part.

La sauvegarde complète inclut la base, les originaux et les aperçus. Elle se prépare sur disque pour prendre en charge un dossier volumineux ; son téléchargement est autorisé par un lien local temporaire à usage unique. L’archive de transfert inclut également les pièces référencées par la base et leurs aperçus. Les documents personnels mis à part et les fichiers de travail de l’import ne sont pas inclus.


### Suppression des clients

Dans **Mes clients**, **Supprimer** place le client dans la corbeille après un récapitulatif. Ses chantiers mémorisés sont masqués des choix proposés. Les documents, PDF émis, règlements, bons de commande et fichiers existants sont conservés avec les coordonnées propres à chaque document. Un client supprimé peut être restauré depuis **Corbeille**, ce qui rend aussi ses chantiers à nouveau disponibles. La suppression et les éléments restaurables font partie de la sauvegarde complète.


### Numéros de facture automatiques ou choisis

Par défaut, les nouvelles factures utilisent **AAAAMMJJ**, à partir de leur date d’émission : le 29/10/2026 donne **20261029**. Dans **Vérifier & terminer → Numérotation de la facture**, choisir **Choisir mon numéro** permet de saisir un numéro libre (jusqu’à 100 caractères : lettres, chiffres, espaces, points, tirets, barres obliques). Le numéro prévu apparaît avant validation. Un numéro manuel vide ne peut pas être émis. La duplication d’une facture revient au mode automatique pour éviter de recopier son numéro.

Seuls les documents actifs bloquent un numéro. Une facture, ligne historique ou original placé dans la corbeille libère son numéro. Deux documents actifs ne peuvent pas utiliser le même numéro, même lors d’émissions simultanées. La restauration est atomique et refusée si le numéro a été repris ; placer le document qui l’utilise dans la corbeille permet ensuite de restaurer l’ancien. Les PDF et paiements de chaque document restent attachés à son identifiant propre, sans fusion des factures portant le même numéro dans la corbeille.

En mode automatique, la chronologie des factures actives est conservée ; la réutilisation d’un numéro présent dans la corbeille est autorisée même si une facture plus récente existe. Un numéro manuel peut être indépendant de la date et n’avance pas les compteurs automatiques. Les factures déjà émises conservent leur numéro et leur PDF. Les devis gardent leur série DEV et les avoirs leur série avec préfixe. Les sauvegardes conservent les anciennes factures de la corbeille ainsi que les nouveaux documents utilisant leurs numéros.

### Texte sous les factures et devis

Dans **Mon entreprise → Règlement et mentions → Texte sous les factures et devis**, la ligne TVA et le paragraphe de paiement peuvent être renseignés exactement. Ils remplacent les mentions automatiques correspondantes dans les deux modèles PDF et leur aperçu : TVA en gras centrée, paragraphe en italique. Les retours à la ligne sont conservés. Les champs vides conservent les mentions habituelles. Les avoirs gardent leur présentation et les PDF déjà émis restent figés avec leur texte d’origine.

### Chantier dans le suivi des paiements

Pour les factures ayant une référence saisie sous la forme **numéro de chantier + espace + lieu**, la colonne **Chantier / chef de chantier** affiche le lieu, puis le numéro, puis le prénom du contact sur une seule ligne, séparés par des « / ». Exemple : `REF123 Exempleville` et `Mr Martin Alex` donnent **Exempleville / REF123 / Alex**. Le prénom est le dernier mot du nom saisi ; un prénom composé avec un trait d’union reste entier. Le détail et le CSV reprennent cet ordre. Le nom complet et la référence d’origine restent conservés sur la facture et recherchables dans le suivi. Les anciennes lignes sans référence structurée gardent leur libellé.

### Enregistrement automatique des factures

Avec un dossier Windows sélectionné, valider une facture enregistre automatiquement son PDF figé directement dans ce dossier : **Facture Client-Exemple 2598 Exempleville.pdf**, par exemple (numéro pour le fichier demandé à la validation). Les factures validées encore sans copie sont aussi enregistrées à l’ouverture. Les brouillons, devis et avoirs conservent leur export manuel. Un PDF identique déjà présent est réutilisé ; un nom occupé par un fichier différent reçoit un suffixe, sans écrasement. L’explorateur détecte la copie. Un message confirme son nom ou signale un échec : une nouvelle tentative automatique a lieu toutes les 30 secondes et un bouton permet de réessayer. Une copie déjà enregistrée puis déplacée ou supprimée volontairement n’est pas recréée automatiquement.

### Détail HT et TVA des paiements

Les cartes « Déjà réglé TTC » et « Reste à encaisser TTC » présentent aussi le HT et la TVA. La répartition est calculée au prorata de chaque facture, avec arrondi au centime et conservation exacte du solde. Elle respecte les filtres, les factures sans TVA, les règlements partiels et les avoirs ; les soldes à confirmer restent exclus du total à encaisser.

### Nom des nouvelles factures et alignement chantier (1.3.4)

À la validation d’une facture, la fenêtre demande un numéro pour le nom du fichier et la ville du chantier. La ville est proposée à partir de la référence chantier et reste modifiable. Exemple : `Facture Client-Exemple 2598 Exempleville.pdf`. Le numéro du fichier est indépendant du numéro comptable. Ce nom est conservé à l’émission pour la copie automatique et les téléchargements manuels. L’annulation conserve le brouillon ; aucun numéro comptable n’est consommé si les informations sont invalides. Les factures déjà émises conservent leur contenu et leurs PDF, ainsi que leurs anciennes conventions de nommage.

En prix global, le modèle chantier et son aperçu alignent le montant HT avec la dernière ligne de la dernière prestation. La référence et le titre ne portent pas le montant. En prix par prestation, chaque montant reste lié à son travail. Les longs descriptifs peuvent se poursuivre sur plusieurs pages.

### Installeur Windows personnalisé (1.3.5)

`distribution/Facto-installer.iss` crée un installeur en français pour l’utilisateur Windows courant, avec raccourcis, désinstallation et installation de Microsoft WebView2 si nécessaire. Le mode `/FACTOTEST=1` sert uniquement aux vérifications isolées : aucun raccourci, aucune entrée de désinstallation et aucun lancement automatique ; le composant WebView2 existant n’est pas modifié.

La distribution générique reste vide. Un installeur personnel peut inclure `company-preset.json`, préparé explicitement par `distribution/preparer_installeur.py`. Ce fichier contient uniquement les réglages de l’entreprise. Lors du choix d’un nouvel espace vide, la fiche est initialisée une seule fois. Une fiche déjà enregistrée ou un espace contenant des clients, chantiers, documents ou lignes historiques reste inchangé. Les données métier et les préférences de l’ordinateur de préparation ne sont pas incluses dans cet installeur. Les dossiers de documents restent indépendants du dossier d’installation et sont conservés lors d’une désinstallation.

### Accès admin à distance (1.4.0)

Un PC « admin » peut piloter le Facto du PC principal, sur **la même base** : aucune copie des factures n’est créée.

- **Réseau** : les deux PC doivent être connectés au même réseau privé Tailscale. Le PC principal n’écoute que sur son adresse Tailscale (100.64.0.0/10), port 47900, et refuse toute autre provenance. Au premier démarrage de la passerelle, Windows peut demander d’autoriser Facto dans le pare-feu.
- **PC principal** : bouton « Accès à distance » en bas du menu. On y active ou désactive l’accès, on affiche un code d’appairage (8 caractères, usage unique, 10 minutes, 5 essais) et on retire l’accès d’un PC. Ces réglages ne sont modifiables que dans la fenêtre locale, jamais depuis un PC admin. Un bandeau bleu indique quand un PC admin est connecté. Réglages : `%LOCALAPPDATA%\Facto\remote-access.json` (seule l’empreinte SHA-256 du secret de chaque PC est conservée).
- **PC admin** : lancer `Facto.exe --admin` (ou `facto/desktop.py --admin`). Au premier lancement, saisir le nom Tailscale du PC principal et le code affiché. Le secret est chiffré pour le compte Windows (DPAPI) dans `%LOCALAPPDATA%\Facto\admin\admin-connection.json`. Un bandeau rappelle quel Facto est piloté ; « Se déconnecter » oublie la connexion.
- **Travail simultané** : chaque poste signale le brouillon qu’il a ouvert ; l’autre voit un avertissement et un bouton « Recharger le document ». Si les deux enregistrent quand même, la révision la plus ancienne est refusée (aucun écrasement silencieux). Les modifications faites par l’autre poste rafraîchissent les listes Documents et Paiements.
- **Limites en mode admin** : le scanner, le changement de dossier et l’ouverture du dossier Windows restent sur le PC principal. « Fermer Facto » côté admin n’arrête jamais le PC principal. Les PDF, CSV et sauvegardes sont téléchargés depuis le PC principal et enregistrés sur le PC admin.
- **Code** : `facto/remote.py` (passerelle, appairage, relais admin), `facto/static/remote.js`, `facto/static/remote.css`, `facto/static/admin-connect.*`, tests `tests/test_remote.py`. Options de test cachées : `--remote-bind 127.0.0.1 --remote-port N`.
