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
