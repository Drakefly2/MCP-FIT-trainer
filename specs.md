# Spec — Coach IA cycliste (serveur MCP + Claude)

## Principe directeur

Le serveur MCP fait **uniquement le travail déterministe** : parser les `.fit`,
calculer les métriques, agréger, mettre en cache, servir du JSON compact.
Claude fait **le travail de jugement** : interprétation, tendances narratives,
génération de plans, conseils.

> Règle d'or : on ne demande jamais au serveur de « raisonner ». On lui demande
> des chiffres fiables et digestes sur lesquels Claude raisonne.

## Choix techniques structurants

- **Langage** : Python (écosystème d'analyse sportive : `fitparse`/`fitdecode`,
  `pandas`, `numpy`, `scipy`). Pas de SDK MCP en Java.
- **Transport** : `stdio`, utilisé via Claude Code en local sur le Mac.
- **Stockage `.fit`** : derrière une **abstraction « fournisseur de fichiers »**
  remplaçable (iCloud local aujourd'hui, bucket distant plus tard) — rend le
  passage en remote quasi gratuit.
- **Cache** : SQLite local, persistant entre sessions.
- **Topologie** : usage Mac-only — fichiers, serveur et cache sur la même
  machine, utilisé directement via Claude Code.

---

## A. Ingestion & gestion des données

- Scanner récursivement un dossier configurable (`.fit` prioritaire,
  `.tcx`/`.gpx` en fallback), via l'abstraction fournisseur de fichiers.
- Parser les `.fit` : métadonnées de séance + streams complets (puissance, FC,
  cadence, vitesse, altitude, position, température, timestamp).
- Gérer proprement les capteurs manquants (une sortie sans capteur de puissance
  ne casse pas l'analyse — champs marqués absents).
- Cache/index SQLite : parser un `.fit` est coûteux, on ne le refait pas à
  chaque requête. Point clé du confort d'usage.
- Détection d'incrément : ne re-parser que les nouveaux fichiers au démarrage.
- Déduplication (même sortie parfois en `.fit` et `.tcx`).
- Normalisation des unités (SI en interne, conversion à l'affichage).
- Robustesse : un fichier corrompu ne doit pas tuer le serveur.
- **Détection indoor** : basée sur le champ FIT `sport`/`sub_sport` (ex.
  `indoor_cycling`, `virtual_ride`, `trainer`) ; si absent/ambigu, fallback
  sur l'absence de flux GPS. Exposé comme champ `indoor: bool` (section B).
- **Échantillonnage non uniforme ("smart recording")** : ne jamais supposer
  un flux strictement 1 Hz. Détecter l'intervalle réel entre points à partir
  des timestamps ; ré-échantillonner par interpolation les courts trous avant
  les calculs qui en dépendent (NP, courbe de puissance) ; les trous longs
  sont traités comme des pauses et exclus du temps en mouvement, pas
  interpolés. Rend le parsing robuste indépendamment du réglage
  d'enregistrement du device et des séances déjà enregistrées dans le passé.

## B. Métriques par séance (déterministe pur)

- Basiques : distance, durée totale/en mouvement, D+, vitesse moy/max,
  `indoor: bool` (voir section A).
- Ressenti subjectif (RPE) : lu directement depuis le message session du
  `.fit` (déjà renseigné par l'utilisateur côté Garmin Connect) — pas de
  saisie manuelle ni de nouvel outil d'écriture nécessaire côté serveur.
  Absent si non renseigné pour la séance.
- Puissance : moyenne, normalisée (NP), max, courbe de puissance par durées
  standard (1s, 5s, 15s, 1min, 5min, 20min, 60min).
- Charge : Intensity Factor (IF), TSS (nécessite FTP), kilojoules. IF/TSS
  toujours calculés à la volée à partir du NP (mis en cache) et du FTP
  effectif à la date de la séance — jamais mis en cache eux-mêmes, pour éviter
  toute invalidation si le FTP historique est corrigé après coup. Si aucune
  valeur de FTP n'est connue avant la date de la séance : IF/TSS marqués
  absents (`null`), pas de fallback ni d'extrapolation.
- FC : moyenne, max, dérive cardiaque (découplage Pw:Hr sur l'endurance).
- Cadence : moyenne, distribution.
- Dynamique de pédalage (si capteur compatible, ex. Favero Assioma) :
  équilibre gauche/droite (%), efficacité de pédalage (torque effectiveness)
  G/D, fluidité de pédalage (pedal smoothness) G/D — moyennes par séance.
  Absent si le capteur ne fournit pas ces champs (marqué absent, pas
  d'erreur) ; pas de phase de puissance ni de PCO (champs propriétaires
  Garmin non supportés par ce type de capteur).
- Répartition en zones (puissance ET FC), zones configurables.
- Efforts détectés : segments d'effort max, intervalles auto-identifiés, nombres de relances et/ou sprint et 
  intensité de ceux-ci.


## C. Métriques agrégées & historique (tendances)

- Courbe de puissance record (Mean Maximal Power) sur fenêtre glissante :
  6 semaines, 3 mois, saison, all-time. **Le** graphe qui définit un cycliste.
  Performance : la courbe par séance (durées standard) est calculée une fois
  au parsing et mise en cache ; l'agrégat sur une fenêtre (y compris
  all-time) est un simple max entre les courbes déjà cachées — on ne
  retouche jamais les streams bruts après le premier parsing.
- Suivi de charge : CTL (fitness), ATL (fatigue), TSB (forme) — Performance
  Management Chart. Moyennes mobiles exponentielles de TSS.
- Monotonie et Strain (Foster) : écart-type du TSS quotidien et charge totale
  sur la semaine glissante — indicateur déterministe complémentaire au PMC
  pour repérer un risque de surcharge.
- Volume : heures/km/D+ par semaine, mois ; comparaison année sur année.
- Progression FTP estimée dans le temps.
- Profil de coureur : ratios W/kg (5s, 1min, 5min, FTP) → classification
  puncheur/sprinteur/rouleur/grimpeur. Nécessite le poids (historisable).
  Enrichissement futur envisagé : VAM (vitesse ascensionnelle) sur les
  segments de montée détectés, pour affiner la composante "grimpeur" —
  dépend de la détection de segments/efforts (section B), pas encore
  spécifiée en détail, à traiter en dernier vu sa complexité.
- Détection de records personnels (nouveaux bests par durée).
- Évolution de la dynamique de pédalage dans le temps (équilibre G/D,
  efficacité, fluidité) — utile pour repérer une dérive (fatigue, compensation
  d'une gêne) ; l'interprétation reste à Claude, le serveur fournit juste la
  série agrégée par semaine/mois.

## D. Outils MCP exposés (interface avec Claude)

Granulaires, orientés données, JSON compact.

- `list_activities(période, type, durée_min…)` → liste résumée.
- `get_activity(id, streams?: bool)` → détail séance ; streams bruts seulement
  sur demande explicite (sinon agrégé).
- `get_power_curve(période)` → MMP.
- `get_training_load(période)` → CTL/ATL/TSB.
- `get_rider_profile()` → ratios, classification, FTP courant.
- `get_power_zone_distribution(période)` → temps en zones de puissance.
- `get_hr_zone_distribution(période)` → temps en zones de FC.
- `compare_activities(id1, id2)` / `compare_periods(p1, p2)`.
- `search_activities(critères)` → ex. « sorties >250 W NP sur >2h ».
- `get_records()` → PRs.

> Principe transversal : jamais de streams bruts massifs par défaut. Claude
> reçoit du concentré, pas 10 000 points/séance.

### Outils d'écriture (seuls du serveur — tout le reste de D est lecture seule)

- `set_ftp(valeur, date_effet?)`, `set_weight(valeur, date_effet?)`,
  `set_hr_max(valeur, date_effet?)` → alimentent l'historique des métriques
  coureur (voir section F). `date_effet` par défaut = aujourd'hui.
- Sémantique **upsert simple** : une valeur déjà présente à la même
  `date_effet` est écrasée, pas d'historique des corrections (choix
  volontaire de simplicité).

## E. Responsabilités Claude (PAS dans le serveur)

À ne pas coder — c'est le rôle de Claude à l'usage :

- Interprétation narrative des tendances.
- Détection de patterns fatigue/surmenage/plateau.
- Génération de plans personnalisés (profil + charge + objectif).
- Conseils qualitatifs (structure de séance, récup, périodisation).
- Réponses aux questions libres.

## F. Configuration

- Chemin des données, FTP, poids (**historisés** dans le temps), zones perso,
  FC max, unités.
- Mise à jour FTP/poids dans le temps (les zones d'il y a un an ≠ aujourd'hui ;
  une analyse historique correcte doit en tenir compte).

### Historisation FTP / poids / FC max

- Table générique unique `rider_metrics_history(metric, date_effet, valeur,
  source)` — `metric ∈ {ftp, poids, fc_max}` — plutôt que trois tables quasi
  identiques.
- **Donnée source de vérité**, pas un cache : jamais perdue lors d'un reset du
  cache SQLite des séances.
- Chargée intégralement en mémoire au démarrage (volume négligeable — au plus
  quelques dizaines d'entrées) sous forme de liste triée par date ; recherche
  binaire (`bisect`) pour retrouver la valeur effective à la date d'une
  séance donnée (équivalent d'un `TreeMap.floorEntry` en Java).
- Deux mécanismes d'alimentation :
  1. **Import initial en masse** : fichier de config (ex. `rider_history.yaml`)
     lu une fois au premier démarrage si la table est vide — pour saisir des
     années d'historique sans les dicter une à une.
  2. **Mise à jour au fil de l'eau** : outils MCP `set_ftp`/`set_weight`/
     `set_hr_max` (voir section D).

## G. Non-fonctionnel / robustesse

- Fichiers corrompus tolérés.
- Logs.
- Performance : réponse quasi instantanée grâce au cache SQLite.
- Tests sur `.fit` réels dès le début.

## H. Extensions futures (noter, pas faire maintenant)

- Objectifs/événements cibles avec compte à rebours et périodisation.
- Export de plans vers workouts Garmin structurés (`.fit`) → montre/compteur.
- Météo historique croisée avec les sorties.
- Détection de segments récurrents (cols/parcours habituels) + suivi dessus.
- Multi-sport (course, natation).
- Passage niveau 2 (serveur remote / VPS / Raspberry Pi) : ne remet rien en
  cause grâce à l'abstraction stockage configurable.

---

## Trajectoire recommandée

1. **MVP minuscule** : `list_activities` + `get_activity` sur un dossier, en
   `stdio`, sans cache. Vérifier que Claude Code se connecte et appelle les
   outils.
2. Ajouter parsing riche (`fitparse`), métriques par séance, cache SQLite.
3. Métriques agrégées (MMP, CTL/ATL/TSB, profil).
4. Consolidation Mac-only : robustesse, tests sur `.fit` réels, logs.
5. Raffinements et extensions (section H).