# Chauffage intelligent — documentation technique

Ce document explique comment le code est organisé et comment il fonctionne.
Il complète le cahier des charges (le « quoi ») par le « comment ». Il est mis
à jour à chaque lot.

## Règles de documentation

* Chaque fichier commence par un texte qui explique son rôle.
* Chaque classe, fonction et méthode a une description en français
  (docstring), y compris les fonctions internes.
* Les règles métier reprises du cahier des charges citent la section
  concernée (ex. « section Algorithme de décision »).
* Les décisions non évidentes ont un commentaire qui explique le « pourquoi ».
* Ce document et le README sont mis à jour à chaque lot.

## Vue d'ensemble

```
Home Assistant
 ├─ thermostats (climate.*), saison, Tempo, température
 │  extérieure, personnes, distances, interrupteurs      ← lus
 └─ custom_components/chauffage_intelligent
     ├─ logique/            cœur, sans Home Assistant (testable seul)
     │   ├─ modeles.py      données : Plage, Planning, Programme, Modele, Chauffage, Reglages
     │   ├─ planning.py     plages : validation, plage en cours, prochaine consigne
     │   ├─ modes.py        Arrêt / Absent / Présent / Invité / Présent forcé, échéances
     │   ├─ conditions.py   présence, Tempo, température extérieure, cycles, chute brutale
     │   ├─ temps.py        délais en minutes, avec tolérance de 5 s
     │   ├─ ouvertures.py   fenêtres et portes ouvertes (lot 3)
     │   ├─ solaire.py      mesure du surplus et cascade (lot 3)
     │   ├─ anticipation.py heures de retour, préchauffage, rapprochement (lot 3)
     │   └─ decision.py     algorithme de décision par chauffage
     ├─ coordinateur.py     relie la logique à Home Assistant (calcul, envoi, journal)
     ├─ select.py, sensor.py, switch.py  entités exposées
     ├─ services.py         services (automatisations, scripts)
     ├─ websocket.py        API du panneau
     ├─ panneau.py          enregistrement du panneau dans la barre latérale
     └─ frontend/panneau.js panneau de configuration (composant web)
```

## Modèle de données

`Chauffage → Modèle → (saison) Programme saisonnier → (jour) Planning → Plages`

| Objet | Contenu |
| --- | --- |
| Planning | nom, jours d'application, plages (heure de début en minutes, température) par jour |
| Programme saisonnier | nom, saison, un planning par jour de la semaine |
| Modèle | nom, un programme et un mode HVAC (heat / cool / off) par saison |
| Chauffage | entité climate, nom d'affichage local, modèle, exclu, zone active, action d'arrêt (off ou hors-gel), limites, mode Invité ; lot 2 : `tempo_actif` + `tempo_grille` (couleur → hc/hp → chauffe ?), `temp_ext` (saison → critère, seuil, seuil2), cycles en minutes (`duree_demarrage`, `duree_arret`, `marche_min`, `arret_min`) |
| Personne | entité person (ou capteur de distance seul), nom, capteur de distance au domicile, rayon en km ; lot 3 : anticipation, seuil de rapprochement, heures de retour manuelles par jour, préférence pour l'heure manuelle |
| Chauffage (lot 3) | `suit_absence` (suivre le mode Absent, sinon planning gardé), `ouvertures` (capteurs), `actionneur` (entité, valeur de marche, valeur d'arrêt), `solaire` (participe, rang, puissance, bonus, consigne max / min, ignore Tempo et température extérieure quand le surplus l'active), `preavance_min` |
| Relais (lot 3) | entité, nom, valeurs de marche et d'arrêt, participation solaire |
| Interrupteur | entité (event, sensor, select, input_select, switch, binary_sensor, input_boolean) et actions valeur → mode (jamais Arrêt) |
| Réglages | consignes d'absence par saison, consigne et durée Invité, pas, capteur de saison, réimposition de l'Arrêt ; lot 2 : personnes, délai d'absence, interrupteurs, capteurs Tempo, « Ignorer Tempo », capteur de température extérieure, hystérésis, délai de confirmation, comportement si indisponible, seuil et durée du gel après chute brutale |

Les jours sont numérotés comme `datetime.weekday()` : 0 = lundi, 6 = dimanche.
Les heures sont des minutes depuis minuit (0 à 1439).

## Cycle de calcul

1. **Déclencheurs** : chaque minute (à hh:mm:05), changement d'une source
   (saison, Tempo, température extérieure, personne, distance : recalcul 3 s
   plus tard), changement d'un thermostat, interrupteur physique, demande de
   mode, modification de configuration.
2. **Présence** : `EvaluateurPresence` — une personne est présente si sa
   distance (convertie en km selon l'unité du capteur) est dans son rayon, ou à
   défaut si son entité person est « home ». Maison absente quand toutes les
   personnes connues sont absentes depuis le délai ; présente dès qu'une revient.
3. **Modes** : `GestionnaireModes.mettre_a_jour()` fait expirer le Présent
   forcé (minuit, ou retour d'une personne sauf interrupteur réglé « jusqu'à minuit ») et le mode Invité (échéance).
4. **Conditions** : `condition_tempo()` (grille du chauffage, « Ignorer
   Tempo », valeur si indisponible) puis `EvaluateurTempExt` (critère de la
   saison, hystérésis, délai de confirmation ; toujours évalué pour que le délai
   coure). Une condition fausse donne l'action d'arrêt avec la raison « Coupé : … ».
5. **Décision** : `decider()` applique l'ordre du cahier des charges pour
   chaque chauffage et renvoie mode HVAC, consigne et raison.
5 bis. **Lot 3, en deux passages** : un premier calcul de chaque chauffage
   sans surplus (conditions ignorées si l'option est cochée) dit s'il peut
   entrer dans la cascade ; `Cascade.evaluer()` choisit les équipements
   actifs ; le second calcul applique le bonus (et la levée des conditions)
   aux chauffages actifs. Les ouvertures (`SuiviOuvertures`) passent avant le
   planning ; le préchauffage (`raison_prechauffage`) remplace la consigne z
   en mode Absent. Les relais et les actionneurs sont commandés par
   `Coordinateur._commander()`, seulement si leur état diffère. Les capteurs
   solaires déclenchent un recalcul au plus toutes les 10 s.
9. **Échéances** : chaque recalcul relève la fin des délais en cours (passage
   en Absent, confirmation de la température extérieure, ouverture / fermeture,
   cycles, gel après chute, cascade solaire, fin du mode Invité) et programme un
   recalcul 1 s après la plus proche (`_programmer_echeance`). Les délais sont
   ainsi respectés à la seconde près, sans attendre la vérification de la minute.
6. **Stabilité** : `SurveillanceChute` (chute ≥ seuil en 5 min → aucune
   commande pendant l'attente, sauf mode Arrêt) et `attente_cycle()` (pas
   d'arrêt pendant le cycle de démarrage ou la marche minimale, pas de
   redémarrage pendant le cycle d'arrêt ou l'arrêt minimal, d'après
   `last_changed` du thermostat). Pendant l'attente, `retenir()` garde l'état
   actuel et la raison indique ce qui sera fait ensuite.
7. **Envoi** : `Coordinateur._appliquer()` compare à l'état du thermostat et
   n'envoie que ce qui change (mode, puis consigne 2 s plus tard). Une erreur
   est journalisée sans bloquer les autres chauffages.
8. **Publication** : signal `chauffage_intelligent_mise_a_jour` → les entités
   se mettent à jour.

## Réglages faits à la main

Chaque commande envoyée porte un contexte mémorisé. Un changement d'état dont
le contexte n'est pas le nôtre vient d'ailleurs (main, application, autre
automatisation) :

* mode Présent avec planning : le réglage est gardé jusqu'au début de la plage
  suivante (`ConsigneManuelle`), puis le planning reprend ;
* mode Arrêt, Absent ou Invité : le changement est annulé, 3 s plus tard pour
  laisser le thermostat finir sa commande en cours.

Un changement de mode demandé efface les réglages manuels.

## Stockage

Deux fichiers dans le stockage interne de Home Assistant (inclus dans les
sauvegardes) :

* `chauffage_intelligent.configuration` : configuration complète ;
* `chauffage_intelligent.etat` : modes en cours, réglages manuels et heures
  de retour enregistrées (anticipation), repris au redémarrage ;
* `chauffage_intelligent.journal` : 200 dernières lignes du journal (lot 4),
  écrites au plus toutes les 15 s (`async_delay_save`).

## Entités, services et API

| Type | Identifiant | Rôle |
| --- | --- | --- |
| select | `select.chauffage_intelligent_mode` | Automatique, Présent forcé, Invité, Arrêt |
| select | `select.chauffage_intelligent_<chauffage>_modele` | modèle actif |
| sensor | `sensor.chauffage_intelligent_mode_effectif` | Arrêt, Absent ou Présent |
| sensor | `…_consigne_prevue` / `…_prochaine_consigne` | par chauffage |
| sensor | `sensor.chauffage_intelligent_personnes_presentes` | nombre de personnes dans leur rayon, détail en attributs |
| sensor | `sensor.chauffage_intelligent_periode_tempo` | « rouge HP »… tel que compris par l'intégration |
| switch | `switch.chauffage_intelligent_ignorer_tempo` | ignore Tempo pour tous les chauffages |
| sensor | `sensor.chauffage_intelligent_surplus_solaire` | surplus en W, déficit, détail, équipements activés |
| service | `chauffage_intelligent.definir_mode`, etc. | voir `services.yaml` |
| sensor | `sensor.chauffage_intelligent_temperature_moyenne` | moyenne (arrondie au dixième) des chauffages gérés, en service, donnant une température |
| sensor | `sensor.chauffage_intelligent_fin_du_mode_invite` | horodatage de fin du mode Invité |
| binary_sensor | `binary_sensor.chauffage_intelligent_presence_globale` | présence de la maison, présents en attributs |
| WebSocket | `chauffage_intelligent/lire`, `/enregistrer` | panneau (enregistrer : administrateurs) |
| WebSocket | `chauffage_intelligent/carte` | carte du tableau de bord, lecture seule, tout utilisateur connecté |

Mode Invité par service (`activer_invite`) : la consigne passée est gardée
dans l'état des modes (`invite_consigne`) et prime sur la consigne Invité du
chauffage et des réglages, jusqu'à la fin du mode Invité.

Le mode Arrêt ne peut être quitté que par un appel portant un utilisateur
identifié (`context.user_id`) : une automatisation ne le peut pas, un
interrupteur physique non plus.

Interrupteurs : pour une entité `event`, la valeur comparée est l'attribut
`event_type` ; pour les autres, le nouvel état. Un passage par « indisponible »
n'est pas une action.

## Panneau de configuration

`frontend/panneau.js` est un composant web sans dépendance ni compilation. Il
garde une copie de la configuration en mémoire, la modifie à chaque saisie,
et ne l'envoie qu'au clic sur « Enregistrer ». Le serveur revalide tout
(plages, références entre objets) avant d'enregistrer. Si la liste des
chauffages change, l'intégration se recharge pour créer ou retirer leurs
entités.

## Durée quotidienne des relais (0.5.0)

`logique/quota.py` (pur) : `ReglagesDureeQuotidienne` (dans `Relais.quotidien`),
`CompteurQuotidien` (comptage à partir de `last_changed` du capteur, exact même si
la mise à jour arrive en retard ; remise à zéro au début de journée ; « eau
chaude »), `rattrapage_hc` et `eligible_cascade`. Le coordinateur compte avant
la cascade (`_compter_chauffe_relais`), retire le relais plafonné de la cascade,
le met en marche pendant les heures creuses tant que la durée n'est pas atteinte,
programme un recalcul à l'heure où elle le sera, et conserve les compteurs dans
`chauffage_intelligent.etat` (`compteurs`, écriture regroupée toutes les 60 s).

## Carte du tableau de bord

`frontend/carte.js` (composant `chauffage-intelligent-carte`) est ajouté à
tous les tableaux de bord par `frontend.add_extra_js_url` (adresse avec la
version, pour éviter le cache). Elle lit `chauffage_intelligent/carte` au
chargement, 0,5 s après tout changement d'une entité de l'intégration ou d'un
thermostat affiché, et toutes les 30 s (minuteur Invité). Ses actions
appellent les services avec l'utilisateur connecté. Couleurs : variables du
thème Home Assistant (clair et sombre).

Version 2 (0.6.0) : `normaliserConfig()` complète la configuration (valeurs
par défaut, anciennes options) ; `_elements()` rassemble chauffages et relais à
durée quotidienne ; `_sections()` applique sections, noms et ordre, puis ajoute
« Autres ». La commande `carte` fournit pour chaque chauffage `hvac_action` et
`plages` (`aujourdhui` / `demain` : liste `[minute de début, consigne]`, ou
`null` sans planning, calculée par `planning_du_jour`). La vue frise lit
`history/history_during_period` (au plus toutes les 5 min) et reconstruit les
périodes de chauffe. L'éditeur `chauffage-intelligent-carte-editeur` émet
`config-changed`.

## Tests

| Dossier | Contenu | Lancement |
| --- | --- | --- |
| `tests/` | logique pure, scénarios de recette | `pytest` |
| `tests_ha/` | intégration dans un vrai Home Assistant | `pytest tests_ha -o asyncio_mode=auto` (avec `pytest-homeassistant-custom-component`) |
