# MCP-FIT-trainer

Serveur MCP (Model Context Protocol) de coaching cycliste. Parse les fichiers `.fit` Garmin, calcule des métriques d'entraînement, et expose des outils pour que Claude puisse raisonner sur les données.

## Architecture

```
Claude Code <--stdio--> Serveur MCP Python <--> SQLite (cache + rider_metrics_history)
                              |
                              v
                        Dossier .fit (iCloud local)
```

**Principe directeur** : le serveur fait le travail déterministe (parsing, métriques, cache), Claude fait le jugement (interprétation, conseils, plans).

## Stack technique

- **Python 3.11+** avec `fitparse` ou `fitdecode` pour le parsing
- **Transport** : stdio (usage local via Claude Code)
- **Cache** : SQLite local, persistant entre sessions
- **Dépendances clés** : `mcp`, `fitparse`, `pandas`, `numpy`, `sqlite3`

## Structure du projet

```
src/
  server.py          # Point d'entrée MCP, définition des outils
  parsing/           # Parsing .fit, gestion smart recording
  metrics/           # Calculs par séance (NP, TSS, zones, etc.)
  aggregates/        # Métriques agrégées (MMP, CTL/ATL/TSB, profil)
  storage/           # Abstraction fichiers + cache SQLite
  config.py          # Chemins, zones, unités
tests/
  fit_samples/       # Fichiers .fit réels pour les tests
```

## Commandes

```bash
# Installation (nécessite Python 3.10+)
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Lancer le serveur (stdio)
FIT_DATA_DIR=~/Documents/fit_files python -m mcp_fit_trainer.server

# Tests
pytest tests/ -v

# Lint
ruff check src/
```

## Configuration Claude Code

Ajouter dans `~/.claude/settings.json` ou project settings :

```json
{
  "mcpServers": {
    "mcp-fit-trainer": {
      "command": "/chemin/vers/.venv/bin/python",
      "args": ["-m", "mcp_fit_trainer.server"],
      "env": {
        "FIT_DATA_DIR": "/chemin/vers/fichiers/fit"
      }
    }
  }
}
```

## Outils MCP exposés

Lecture seule (JSON compact, jamais de streams bruts par défaut) :
- `list_activities`, `get_activity`, `search_activities`
- `get_power_curve`, `get_training_load`, `get_rider_profile`
- `get_power_zone_distribution`, `get_hr_zone_distribution`
- `compare_activities`, `compare_periods`, `get_records`
- `get_garmin_metrics` (VO2max, statut d'entraînement, etc. — voir ci-dessous)

Écriture :
- `set_ftp`, `set_weight`, `set_hr_max` (avec date_effet optionnelle)
- `set_garmin_metric` : snapshot historisé d'une métrique calculée par Garmin
  Connect et non reproductible par parsing `.fit` (`vo2max`, `niveau_cyclisme`,
  `statut_entrainement`, `training_effect_aerobic`, `training_effect_anaerobic`).
  Stockée à part de `rider_metrics_history` (table `garmin_connect_metrics`,
  valeur en TEXT pour couvrir aussi bien les métriques numériques que les
  labels catégoriels comme le statut d'entraînement).

## Base SQLite

Trois usages distincts :
1. **Cache séances** : métriques pré-calculées, peut être reset
2. **rider_metrics_history** : source de vérité pour FTP/poids/FC max historisés, jamais perdue
3. **garmin_connect_metrics** : snapshots des métriques calculées par Garmin
   (VO2max, statut d'entraînement, etc.), historisées mais pas source de
   vérité au même titre — ce sont des imports externes, pas des valeurs
   corrigées par le coureur

Table `rider_metrics_history(metric, date_effet, valeur, source)` — chargée en mémoire au démarrage pour lookup rapide par date.
Table `garmin_connect_metrics(metric, date_effet, valeur, source)` — même mécanique (index trié + bisect), fichier SQLite séparé.

## Conventions

- Unités SI en interne, conversion à l'affichage
- Champs absents = `null`, jamais d'erreur ni de fallback inventé
- IF/TSS calculés à la volée (pas cachés) pour éviter l'invalidation si FTP corrigé
- Smart recording : ne jamais supposer 1 Hz, interpoler les courts trous, exclure les longs (pauses)

## Specs complètes

Voir `specs.md` pour le détail exhaustif des métriques, outils, et extensions futures.
