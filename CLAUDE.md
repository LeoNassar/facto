# CLAUDE.md : règles de travail pour les agents IA sur Facto

Ce fichier donne le contexte à un agent IA (Claude Code, Cursor, Copilot…) avant qu'il touche au code.
Il décrit ce qui ne doit **jamais** casser : Facto produit des factures, et une erreur de numéro ou de montant a des conséquences réelles pour un artisan.

## Le projet en bref

- Application de factures, devis et avoirs pour artisans, **100 % locale** (Windows 10/11).
- Python 3.12, bibliothèque standard d'abord : serveur `http.server`, base `sqlite3`, PDF avec ReportLab.
- Interface en HTML, CSS et JavaScript sans framework, dans `facto/static/`.
- Application de bureau : pywebview (`facto/desktop.py`), compilée avec PyInstaller.

| Fichier | Rôle |
|---|---|
| `facto/app.py` | serveur local, routes de l'API, jeton de session |
| `facto/core.py` | `Store` : entreprise, clients, chantiers, documents, émission, paiements |
| `facto/numbering.py` | unicité des numéros et migration |
| `facto/ledger.py` | suivi des paiements, import et export CSV |
| `facto/pdf_export.py`, `facto/chantier_pdf.py` | les deux modèles de PDF |
| `facto/workspace.py`, `facto/explorer.py`, `facto/trash.py` | dossier de travail, explorateur, corbeille |
| `facto/remote.py` | accès admin à distance (Tailscale) |
| `facto/scanning.py`, `facto/native/` | scanner Windows (WIA) |

## Commandes

```powershell
pip install -r requirements-dev.txt
python -m unittest discover -s tests -t .      # tous les tests : doivent rester verts
python -m unittest tests.test_ledger            # un seul fichier
python facto/app.py --open-browser              # lancer en mode navigateur
```

Les tests d'interface (`tests/ui/*.cjs`, Playwright) tournent sur une instance isolée, port `47834`.
La CI (`.github/workflows/tests.yml`) lance les tests unitaires sur Windows à chaque push.

## Règles métier à ne jamais casser

1. **Un document émis est figé.** `Store.save()` refuse tout document qui n'est plus `draft`. Pour corriger une facture émise, on crée un **avoir**, jamais une modification.
2. **La numérotation est unique et chronologique.** Un numéro n'est attribué qu'à l'émission, dans une transaction `BEGIN IMMEDIATE`. Une date antérieure au dernier document de la série est refusée. Ne jamais attribuer un numéro ailleurs que dans `Store.issue()`.
3. **Émettre deux fois ne crée pas deux numéros.** Rejouer `issue()` sur un document déjà émis renvoie le document tel quel.
4. **L'argent est en centimes entiers** (`cents()`), calculé avec `Decimal` et `ROUND_HALF_UP`. Jamais de `float` pour un montant.
5. **Révisions** : chaque écriture vérifie `revision` pour ne pas écraser une modification faite dans une autre fenêtre ou depuis un autre PC.
6. **Un spécimen (`demo`) ne peut jamais être émis.**
7. **La corbeille ne supprime pas** : un élément supprimé va dans `trash_items` et reste restaurable. Les requêtes doivent exclure les éléments en corbeille.

## Sécurité

- Le serveur écoute **uniquement sur `127.0.0.1`**. Ne jamais l'ouvrir sur `0.0.0.0`.
- Chaque requête de l'API vérifie l'en-tête `Host` et le jeton `X-Facto-Token` (comparaison avec `secrets.compare_digest`).
- Toujours des requêtes SQL paramétrées (`?`), jamais de f-string avec une valeur saisie.
- Les saisies passent par les fonctions de validation de `core.py` (`text()`, `decimal()`, `date_value()`…).
- Aucune donnée ne sort du PC : pas d'appel réseau, de télémétrie ni de service en ligne ajouté.

## Style du code

- Suivre le style du fichier modifié, même s'il est compact.
- Messages d'erreur pour l'utilisateur : en **français**, en tutoyant, et en disant quoi faire (`ValueError('… Crée un avoir ou un nouveau brouillon.')`).
- Pas de nouvelle dépendance sans raison forte : chaque bibliothèque alourdit l'exécutable Windows.
- Les tests ne dépendent pas de l'interface graphique : pywebview est remplacé par un faux module quand un test en a besoin.

## Façon de travailler attendue

1. **Lire avant d'écrire** : ouvrir le code concerné et ses tests avant de proposer un changement.
2. **Petites étapes** : une tâche = un changement ciblé, pas de refonte non demandée.
3. **Tester d'abord les cas limites** : montants à zéro ou énormes, dates hors ordre, document déjà émis, double clic, données vides.
4. **Ajouter ou mettre à jour un test** pour chaque correction de bug ou nouvelle règle.
5. **Lancer toute la suite** avant de dire qu'une tâche est finie, et donner le résultat réel.
6. En cas de doute sur une règle métier (TVA, mentions légales, numérotation) : **demander**, ne pas deviner.
