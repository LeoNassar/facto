<div align="center">

<img src="facto/assets/facto.png" alt="Logo Facto" width="96">

# Facto

**Factures et devis pour les artisans et petites entreprises françaises.**
Une application Windows simple, qui fonctionne entièrement sur votre PC : sans compte, sans abonnement, sans envoi de données.

![Version](https://img.shields.io/badge/version-1.4.0-2563eb)
![Python](https://img.shields.io/badge/python-3.12-3776ab)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078d4)
[![Tests](https://github.com/LeoNassar/facto/actions/workflows/tests.yml/badge.svg)](https://github.com/LeoNassar/facto/actions/workflows/tests.yml)

<img src="docs/images/editeur-facture.jpg" alt="Création d'une facture dans Facto, avec l'aperçu du PDF en direct" width="900">

</div>

---

## ✨ Ce que fait Facto

| | |
|---|---|
| 🧾 **Factures, devis, avoirs** | Création en 3 étapes (*le client → les travaux → vérifier*), aperçu du PDF en direct, enregistrement automatique des brouillons. |
| 🔢 **Numérotation fiable** | Numéros au format `AAAAMMJJ` ou choisis à la main. Un document émis et son PDF sont figés : impossible de le modifier par erreur. |
| 🎨 **Deux modèles de PDF** | Un modèle *moderne* et un modèle *chantier*, en prix global ou détaillé par prestation. |
| 👥 **Clients et chantiers** | Carnet de clients, contacts et chantiers réutilisables d'un document à l'autre. |
| 💶 **Suivi des paiements** | Règlements partiels ou complets, reste à encaisser (HT, TVA, TTC), filtres, import d'un ancien tableau et export CSV. |
| 📁 **Explorateur de documents** | Facto travaille directement dans un dossier de votre PC : les PDF des factures validées y sont enregistrés automatiquement. Corbeille restaurable. |
| 🖨️ **Scanner intégré** | Numérisation depuis les scanners Windows (WIA), avec réorganisation et rotation des pages. |
| 🌐 **Accès à distance** | Un second PC peut piloter le Facto principal à travers un réseau privé [Tailscale](https://tailscale.com/), sans dupliquer les données. |

> [!NOTE]
> Facto produit des **PDF**. Il n'est pas relié à une plateforme de facturation électronique agréée et ne gère pas la TVA internationale ni l'autoliquidation.

---

## 💡 Pourquoi Facto existe

Depuis des années, je gère l'administratif de la micro-entreprise de mon père, artisan électricien, plombier et chauffagiste, où je travaille aussi l'été sur les chantiers : factures, devis, mails, bons de commande signés, et des documents à garder en ordre en cas de contrôle fiscal.

Quand j'ai quitté la maison, l'aide s'est faite à distance, par téléphone ou en prenant la main sur son PC. Nos emplois du temps collaient rarement : les documents s'accumulaient, et chaque séance de rattrapage me prenait un après-midi ou une soirée entière.

Facto devait régler deux problèmes à la fois :

- **pour mon père**, et ma mère qui l'aide parfois : un outil assez clair pour s'en sortir seul quand je ne suis pas disponible ;
- **pour moi** : supprimer les manipulations répétitives qui rendaient chaque séance si longue.

| Le problème de départ | Ce que Facto fait |
|---|---|
| Ce sont presque toujours les mêmes clients, mais il fallait recopier leurs coordonnées à chaque document. | On choisit le client dans une liste. Ses coordonnées sont reprises automatiquement. |
| Les totaux et la TVA se calculaient à la main. | On remplit les lignes de travaux et leur prix. Facto calcule le HT, la TVA et le TTC. |
| Les paiements étaient suivis dans un tableau Excel à part, peu lisible. | Chaque facture émise rejoint toute seule le suivi des paiements : client, montants, date d'émission, date de règlement. |
| Prestataire pour une grande entreprise, il doit faire signer des bons de commande par le chef de chantier, puis les joindre aux factures pour la comptabilité. | Chaque facture garde la référence de son bon de commande et la date de réception du bon signé. Plus besoin de chercher quel bon va avec quelle facture. |
| Pour chaque bon de commande de matériel, il fallait scanner, créer un dossier au bon numéro, puis y ranger le fichier. | Facto pilote le scanner branché au PC. On tape le numéro du bon, Facto crée le dossier et y range le PDF. |

D'autres fonctions sont venues ensuite pour gagner encore du temps, comme l'explorateur intégré, qui affiche directement le contenu du dossier de travail.

## 🤖 Comment je l'ai construit avec l'IA

Je n'ai pas écrit Facto ligne par ligne : je l'ai développé avec des agents IA, besoin par besoin, en partant des situations réelles décrites ci-dessus.

- **Codex (OpenAI)** pour la première version : factures et devis, suivi des paiements, liaison avec le scanner.
- **Claude Code (Claude Opus 5.5)** pour la suite, quand je suis passé à un abonnement Claude : nouvelles fonctions, tests automatiques à chaque push et préparation du projet pour sa publication.

Le fichier [`CLAUDE.md`](CLAUDE.md) donne aux agents les règles à ne jamais casser : un document émis est figé, la numérotation reste chronologique, les montants sont calculés en centimes entiers.

### Des erreurs rattrapées en route

- **Un test qui ne passait que sur le PC de développement.** À la mise en place de la CI, un test a échoué sur une machine neuve. Il dépendait de `pywebview`, installé sur le poste de développement mais absent des dépendances de test. Le test fournit désormais lui-même ce dont il a besoin, et la CI rejoue les 136 tests à chaque push.
- **Un exécutable Windows qui embarquait un vieux module.** Une reconstruction dans un dossier de travail déjà utilisé avait gardé un module périmé. Depuis, chaque version est construite dans des dossiers neufs, et le contenu du binaire final est vérifié.
- **Un scan interrompu ne doit rien perdre.** Si la numérisation est coupée en plein milieu, Facto ne doit ni publier deux fois le même PDF ni mélanger ses pages avec celles du document suivant. Ces cas sont couverts par des tests dans [`tests/test_scanning.py`](tests/test_scanning.py).

---

## 🚀 Essayer Facto

### Option 1 : mode navigateur (le plus rapide)

Il suffit d'avoir [Python 3.12](https://www.python.org/downloads/) installé.

```powershell
git clone https://github.com/LeoNassar/facto.git
cd facto
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python facto/app.py --open-browser
```

Facto s'ouvre dans votre navigateur, à l'adresse `http://127.0.0.1:47833`. Les données de test sont enregistrées dans `facto/.data/`.

### Option 2 : application de bureau Windows

```powershell
py -3.12 -m venv .desktop-venv
.desktop-venv\Scripts\pip install -r requirements-desktop.txt
```

Double-cliquez ensuite sur **`LANCER.cmd`** : Facto s'ouvre dans sa propre fenêtre et vous demande de choisir un dossier de travail.

> [!TIP]
> Pour découvrir l'éditeur sans rien saisir, utilisez le **spécimen avec données fictives** proposé dans l'application. Il ne peut jamais être émis comme une vraie facture.

---

## 🗂️ Organisation du projet

```
facto/
├── facto/              ← le code de l'application
│   ├── app.py          serveur local et API
│   ├── desktop.py      fenêtre Windows (pywebview)
│   ├── core.py         entreprise, clients, documents
│   ├── pdf_export.py   modèle PDF « moderne »
│   ├── chantier_pdf.py modèle PDF « chantier »
│   ├── ledger.py       suivi des paiements
│   ├── ...             explorateur, scanner, corbeille, accès à distance
│   ├── static/         interface (HTML, CSS, JavaScript)
│   ├── assets/         icônes
│   └── native/         script du scanner Windows (WIA)
├── tests/              tests automatiques (unittest)
│   └── ui/             tests de l'interface (Playwright)
├── distribution/       compilation .exe, installeur et archive portable
├── docs/               guide détaillé et captures d'écran
├── .github/workflows/  tests lancés automatiquement à chaque push
├── CLAUDE.md           règles de travail pour les agents IA
├── LANCER.cmd          lanceur Windows
└── requirements*.txt   dépendances Python
```

---

## 🧪 Tests

```powershell
pip install -r requirements-dev.txt
python -m unittest discover -s tests -t .
```

Les tests de l'interface (`tests/ui/*.cjs`) utilisent [Playwright](https://playwright.dev/). Ils s'exécutent sur une instance de test lancée sur le port `47834`.

---

## 📦 Construire la version Windows

```powershell
.desktop-venv\Scripts\python -m PyInstaller distribution/Facto.spec --distpath output/windows --workpath .qa/pyinstaller
```

L'exécutable est créé dans `output/windows/Facto/Facto.exe`, et `LANCER.cmd` l'utilise en priorité. L'installeur se prépare avec [Inno Setup](https://jrsoftware.org/isinfo.php) et `distribution/Facto-installer.iss`.

---

## 🔒 Données et confidentialité

- Tout reste **sur votre PC**. Le serveur n'écoute que sur `127.0.0.1` et chaque requête est protégée par un jeton de session.
- La base SQLite se trouve dans le sous-dossier caché `.facto/` du dossier de travail choisi.
- **Sauvegarder mes données** crée une archive ZIP complète, à garder sur un autre support.

---

## 📖 Pour aller plus loin

Le **[guide détaillé](docs/GUIDE.md)** décrit chaque fonction : numérotation, modèles PDF, suivi des paiements, explorateur, scanner, installeur et accès à distance.
