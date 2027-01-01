# Chauffage intelligent sur mesure

Chauffage intelligent sur mesure optimise le fonctionnement de vos différents systèmes de
chauffage (poêle à pellets, chaudière fuel ou gaz, pompe à chaleur, radiateurs et
convecteurs électriques…). Son objectif : faire chauffer, à chaque moment de la
journée, le système le plus économique, en particulier pour les abonnés Tempo qui
produisent leur électricité (solaire, hydroélectricité…).

> [!WARNING]
> **Avertissement — à lire avant d'installer**
>
> Cette intégration n'a pas été écrite par un développeur professionnel, mais par un
> simple passionné de Home Assistant. Je l'ai créée pour mes propres besoins : elle
> remplace chez moi de nombreuses automatisations, entrées (helpers) et capteurs, afin
> de simplifier et de personnaliser la gestion du chauffage.
>
> Elle est partagée gratuitement, **telle quelle, sans aucune garantie**. Je ne peux pas
> être tenu responsable d'un dysfonctionnement ni de ses conséquences : inconfort,
> surconsommation, facture d'énergie, matériel abîmé, gel… Vous l'installez et l'utilisez
> sous votre propre responsabilité.
>
> Quelques précautions :
> - faites une **sauvegarde** de Home Assistant avant chaque installation ou mise à jour ;
> - gardez les **sécurités propres à vos appareils** (thermostat de sécurité du poêle ou
>   de la chaudière, hors-gel, protections électriques) : l'intégration ne les remplace pas ;
> - surveillez le comportement de vos chauffages les premiers jours ;
> - en cas de doute, coupez l'intégration (mode Arrêt) et reprenez la main.
>
> **Vos retours sont précieux.** Un dysfonctionnement, un comportement inattendu, un
> appareil mal pris en charge ou une traduction maladroite (anglais, allemand, néerlandais,
> espagnol, italien) ? Signalez-le dans une *issue* GitHub, en décrivant votre matériel et
> ce que vous avez constaté. Je suis friand de ces informations : elles servent à fiabiliser
> l'outil et à l'ouvrir au plus grand nombre d'installations.

> [!WARNING]
> **Disclaimer — please read before installing**
>
> This integration was not written by a professional developer but by a Home Assistant
> enthusiast, for his own needs: it replaces many automations, helpers and sensors to
> provide simple, tailor-made heating management.
>
> It is shared free of charge, **as is, without any warranty**. The author cannot be held
> liable for any malfunction or its consequences (discomfort, energy overuse, bills,
> damaged equipment, freezing…). Install and use it at your own risk. Always make a backup
> first, keep your devices' own safety features, and watch your heaters during the first
> days.
>
> **Feedback is very welcome.** Any malfunction, unexpected behaviour, unsupported device or
> clumsy translation: please open a GitHub issue describing your hardware and what you
> observed. It helps make the tool more reliable and suitable for as many setups as possible.

![Carte du tableau de bord](https://raw.githubusercontent.com/rico62510/ha-chauffage-intelligent/main/docs/images/carte-sections.png)

## Ce qu'elle fait

- Plannings par pièce, saisons et modèles ; modes Automatique, Présent forcé, Invité, Arrêt
- Tempo : pour chaque chauffage, choix des couleurs et des heures (creuses ou pleines)
  où il peut chauffer ; prise en compte de la température extérieure
- Présence par distance, avec anticipation du retour ; coupure fenêtre ou porte ouverte
- Surplus solaire envoyé en cascade vers le chauffage, puis le chauffe-eau (cumulus,
  thermodynamique), avec un rattrapage en heures creuses
- Coût réel de chaque kWh (part solaire, batterie, réseau), stocks de pellets ou de fuel,
  analyse des écarts de consommation
- Carte de tableau de bord, panneau de réglage complet sans YAML, droits par utilisateur

## Matériel compatible

L'intégration n'est liée à **aucune marque ni à aucun matériel précis**. Elle ne dialogue
qu'avec des entités standard de Home Assistant :

- **thermostats** (`climate`) : poêle, chaudière, pompe à chaleur, climatisation,
  radiateur connecté, ou thermostat générique de Home Assistant ;
- **interrupteurs et relais** (`switch`, `input_boolean`…) : relais Shelly, Sonoff, NodOn…,
  modules fil pilote, contacteur du chauffe-eau ;
- **capteurs** (`sensor`, `binary_sensor`) : températures, puissances et énergies,
  ouvertures de portes et fenêtres, couleur Tempo ;
- **personnes** (`person`, `device_tracker`) pour la présence.

Tout appareil que Home Assistant sait piloter, quelle que soit son intégration, peut donc
être utilisé.

### Installations sur lesquelles elle tourne

Elle a été développée et testée sur deux installations bien différentes :

- **chez l'auteur** (en service depuis décembre 2026) : poêle à pellets, radiateurs
  électriques pilotés par l'intégration **Overkiz**, radiateurs commandés par **relais fil
  pilote**, **relais pour le cumulus**, production solaire et batterie suivies par
  l'intégration **Victron** ;
- **sur une seconde installation de test** : poêle à pellets piloté par **ESPHome**
  (module Micronova) et équipements **Panasonic** par leur intégration.

D'autres combinaisons devraient fonctionner de la même façon. Si votre matériel pose un
problème, ouvrez une *issue* : c'est ainsi que la liste s'allongera.

Fonctionne en local, sans abonnement. Seule exception, au choix : la couleur Tempo peut être lue
sur un service en ligne gratuit (api-couleur-tempo.fr), avec une mémoire qui couvre les coupures d'Internet.
Interface en français, anglais, allemand, néerlandais, espagnol et italien.

## Captures

La journée en un coup d'œil : chauffe réelle (rouge) sur la consigne prévue.

![Frise de la journée](https://raw.githubusercontent.com/rico62510/ha-chauffage-intelligent/main/docs/images/carte-frise.png)

Le coût réel par jour, avec l'économie due au solaire et à la batterie sous l'axe.

![Coûts sur 7 jours](https://raw.githubusercontent.com/rico62510/ha-chauffage-intelligent/main/docs/images/carte-couts.png)

La vue « automate » : chaque condition est un contact ; le premier contact ouvert
explique pourquoi un chauffage ne chauffe pas.

![Vue automate](https://raw.githubusercontent.com/rico62510/ha-chauffage-intelligent/main/docs/images/carte-automate.png)

Le panneau de réglage, ici l'onglet Plannings.

![Panneau, onglet Plannings](https://raw.githubusercontent.com/rico62510/ha-chauffage-intelligent/main/docs/images/panneau-plannings.png)

Version : **0.25.1** (en production depuis le 19/12/2026). Documentation technique : `docs/ARCHITECTURE.md`.

## Prérequis

**Obligatoire**

- Home Assistant **2026.12** ou plus récent (Marketplace intégré).
- Au moins un chauffage visible dans Home Assistant comme thermostat (entité `climate`) :
  par l'intégration de l'appareil (poêle, pompe à chaleur, thermostat connecté), ou par un
  relais ou un module fil pilote associé à une sonde de température grâce au
  **thermostat générique** (intégré à Home Assistant).

L'intégration n'installe aucune bibliothèque. Chaque fonction ci-dessous est facultative :
elle s'active dans le panneau dès que la source correspondante existe.

| Fonction | Source à installer | Type |
| --- | --- | --- |
| Tempo (couleur du jour, heures creuses) | **Rien à installer** : source « service en ligne intégré » (onglet Général), offre EDF Tempo, Octopus OctoTempo ou réglages libres. Sinon l'intégration **RTE Tempo** (Marketplace) ou tout capteur donnant la couleur et un capteur binaire « heures creuses » | Intégré / Marketplace |
| Saison | Intégration **Saison** (Season) | Intégrée |
| Température extérieure | Tout capteur de température : station météo, sonde, intégration météo | Intégrée ou matériel |
| Présence par distance | **Personnes** + **Proximité** (Proximity) ; position fournie par l'appli **Home Assistant Companion** | Intégrée |
| Ouvertures | Capteurs de porte ou de fenêtre (Zigbee, Z-Wave…) | Matériel |
| Surplus solaire, batterie, prix réel | Capteurs de puissance de l'installation : production, batterie, réseau (Victron, Enphase, Shelly EM…) | Selon l'installation |
| Prévision solaire du jour et du lendemain | Intégration **Forecast.Solar** | Intégrée |
| Prévision à 4 h (courbe au quart d'heure) | Intégration **Open-Meteo Solar Forecast** | Marketplace |
| Chauffe-eau, cascade solaire | Un interrupteur ou un relais (Shelly, Sonoff, NodOn…) | Matériel |
| Coût de l'électricité | Tarifs Tempo saisis dans le panneau, ou un capteur de prix | — |
| Stocks de pellets ou de fuel | Un capteur d'état de l'appareil (en chauffe ou non), ou sa puissance | Selon l'appareil |

## Installation

Avec le Marketplace de Home Assistant (2026.11 ou plus récent) :

[![Ouvrir dans le Marketplace de votre Home Assistant](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=rico62510&repository=ha-chauffage-intelligent&category=integration)

1. Faire une sauvegarde de Home Assistant.
2. Cliquer sur le bouton ci-dessus (ou Paramètres → Marketplace → **Ajouter depuis un lien** →
   `rico62510/ha-chauffage-intelligent`, type : Intégration). Home Assistant demande de relier un compte GitHub la
   première fois, tant que l'intégration n'est pas dans le catalogue officiel.
3. Installer « Chauffage intelligent sur mesure », puis redémarrer Home Assistant.
4. Paramètres → Appareils et services → Ajouter une intégration → « Chauffage intelligent sur mesure ».
5. Ouvrir le panneau « Chauffage » de la barre latérale pour tout régler
   (ou importer une configuration avec le service
   `chauffage_sur_mesure.importer_configuration`).

Chaque nouvelle version publiée sur GitHub est ensuite proposée dans
Paramètres → Mises à jour, avec ses notes.

Installation manuelle : copier `custom_components/chauffage_sur_mesure` dans le
dossier `config/custom_components/` de Home Assistant, puis redémarrer.

## Prise en main

1. Ouvrir **Chauffage** dans la barre latérale (le panneau de réglage).
2. Onglet **Chauffages** : ajouter les thermostats à piloter. Chacun peut rester d'abord
   **exclu de la gestion** : l'intégration l'affiche sans le commander, le temps de vérifier.
3. Onglets **Plannings**, **Saisons** et **Modèles** : créer les horaires et les consignes,
   puis affecter un modèle à chaque chauffage.
4. Onglets **Général**, **Présence et modes**, **Ouvertures**, **Surplus solaire** et
   **Énergie** : activer les fonctions facultatives dont les sources existent chez vous.
5. Ajouter la carte **Chauffage intelligent sur mesure** à un tableau de bord (elle apparaît
   dans la liste des cartes ; ses vues se règlent dans son éditeur).
6. Surveiller les premiers jours : l'onglet **Journal** et la vue « automate » de la carte
   expliquent chaque décision.

L'onglet **À propos** liste toutes les entités créées, avec leur rôle.

## Services

Tous les services sont dans le domaine `chauffage_sur_mesure` et respectent les droits des
utilisateurs (onglet Général › Droits).

| Service | Rôle |
| --- | --- |
| `definir_mode` | Change le mode de la maison (Automatique, Présent forcé, Invité, Arrêt), avec une durée ou une heure de fin facultative |
| `activer_invite` / `arreter_invite` | Mode Invité sur les chauffages choisis, avec consigne et durée ; fin anticipée |
| `quitter_arret` | Retour en Automatique ; accepté seulement d'un utilisateur identifié, jamais d'une automatisation |
| `recalculer` | Recalcule tout de suite les consignes |
| `annuler_reglage_manuel` | Le chauffage reprend aussitôt la consigne de son planning |
| `definir_modele` | Affecte un autre modèle à un chauffage |
| `forcer_chauffe` / `annuler_forcage` | Chauffe-eau en marche forcée pendant une durée ; retour à la cascade solaire |
| `importer_configuration` / `exporter_configuration` | Remplace la configuration par un JSON ; renvoie la configuration complète |

## Règles importantes

* **Mode Arrêt** : tout s'arrête (chauffages exclus compris). Seul un
  utilisateur identifié peut en sortir ; une automatisation est refusée.
* **Réglage à la main** sur un thermostat : gardé jusqu'au début de la plage
  suivante du planning, puis retour au planning.
* **Arrêt d'un chauffage** : `off`, ou `hors_gel` (chauffe à 7 °C, jamais off)
  pour les radiateurs Overkiz.
* Les consignes sont arrondies au pas de chaque thermostat (0,5 °C par défaut).
* Un thermostat indisponible ne bloque pas les autres : nouvelle tentative à
  la minute suivante.
* **Conditions** (lot 2) : non activée = vraie. Fausse = action d'arrêt du
  chauffage. Le mode Arrêt reste prioritaire sur tout.
* **Gestion d'un chauffage** : « En service » décoché = arrêt forcé (éteint ou
  hors-gel) ; « Suivre le mode Absent » décoché = planning gardé quand tout le
  monde est absent ; « Exclure de la gestion » = pilotage manuel, aucune
  commande sauf l'arrêt en mode Arrêt.
* **Surplus solaire** : un chauffage n'entre dans la cascade que s'il chaufferait
  sans elle, sauf si « quand le surplus l'active, ignorer Tempo et la température
  extérieure » est coché.
  La cascade n'agit jamais en mode Arrêt, ni en Absent sauf si c'est permis.
* **Anticipation** : seulement en mode Absent ; elle rétablit la consigne du
  planning, jamais plus.
* **Cycles** : un poêle qui démarre n'est pas éteint avant la fin de son cycle,
  un poêle qui s'arrête n'est pas rallumé avant la fin de son cycle d'arrêt.

## Sécurité et vie privée

- **100 % local** : aucune donnée ne quitte Home Assistant. Seule exception, au choix : la
  couleur Tempo peut être lue sur le service en ligne gratuit api-couleur-tempo.fr (seule la
  couleur est demandée, rien n'est envoyé).
- Rien n'est chargé depuis Internet par le panneau ni par la carte (police, scripts, images).
- **Droits** : les commandes du panneau et les services vérifient le profil de l'utilisateur
  (administrateur, gestionnaire, utilisateur) côté serveur, pas seulement dans l'affichage.
- Les textes saisis (noms, conditionnements…) et les attributs des appareils sont échappés
  avant l'affichage : ils ne sont jamais interprétés comme du code.
- L'intégration ne touche qu'aux entités que vous lui confiez. Elle ne modifie, n'arrête ni
  ne supprime aucune autre intégration ; la reprise de son ancienne version n'a lieu que sur
  votre confirmation.
- La page n'est jamais rechargée d'office : après une mise à jour, un bouton **Recharger**
  est proposé.
- Le **diagnostic** téléchargeable (voir Dépannage) masque les personnes, utilisateurs et
  droits. Relisez-le tout de même avant de le partager : le journal peut citer le nom d'un
  chauffage ou d'une personne.

## Dépannage

- **Le panneau ou la carte n'a pas changé après une mise à jour** : cliquer **Recharger** dans
  l'avis affiché, ou recharger la page du navigateur (Ctrl+F5).
- **Un chauffage ne chauffe pas** : la vue « automate » de la carte montre le premier contact
  ouvert (mode, fenêtre, Tempo, température extérieure, planning…) ; l'onglet **Journal** du
  panneau donne chaque commande envoyée et sa raison.
- **Une consigne est changée toute seule** : un réglage à la main est gardé jusqu'à la plage
  suivante du planning ; le service `annuler_reglage_manuel` rend la main au planning.
- **Journaux détaillés** : Paramètres → Appareils et services → Chauffage intelligent sur
  mesure → ⋮ → **Activer la journalisation de débogage**.
- **Signaler un problème** : Paramètres → Appareils et services → Chauffage intelligent sur
  mesure → ⋮ → **Télécharger le diagnostic**, puis ouvrir une *issue* sur GitHub en joignant
  ce fichier et en décrivant votre matériel.

## Limites connues

- Une seule installation de l'intégration par Home Assistant.
- Les chauffages doivent être des thermostats (`climate`) ; un relais seul passe par le
  thermostat générique de Home Assistant.
- Tempo : la couleur du lendemain n'est publiée qu'en cours de journée ; avant, elle est
  inconnue. Si la couleur du jour est indisponible, chaque chauffage suit le choix
  « Si la couleur Tempo est inconnue ».
- Les consommations de combustible (pellets, fuel) sont estimées d'après les taux saisis,
  corrigées par les inventaires : elles ne valent que ce que valent ces réglages.
- L'analyse, le simulateur de coût et le repère de performance sont des **estimations** à
  partir de l'historique ; le repère A à G n'est **pas un DPE**.
- Changer la langue de Home Assistant demande un redémarrage pour les messages de
  l'intégration.

## Désinstallation

1. Si besoin, garder la configuration : Outils de développement › Actions › service
   `chauffage_sur_mesure.exporter_configuration`, puis copier la réponse (JSON). Elle se
   réimporte avec `importer_configuration`.
2. Paramètres → Appareils et services → Chauffage intelligent sur mesure → ⋮ → **Supprimer**.
   Les fichiers de l'intégration (`.storage/chauffage_sur_mesure.*`) sont effacés ; les
   thermostats gardent leur dernier réglage.
3. Retirer la carte des tableaux de bord qui l'utilisent.
4. Paramètres → Marketplace → Chauffage intelligent sur mesure → **Désinstaller**, puis
   redémarrer Home Assistant.


## Tests

* Logique pure (sans Home Assistant) : `pytest` depuis la racine du dossier.
* Intégration dans un vrai Home Assistant :
  `pip install pytest-homeassistant-custom-component` puis
  `pytest tests_ha -o asyncio_mode=auto`.
* Panneau dans un navigateur simulé : `npm install jsdom` puis
  `node tests_js/test_panneau.mjs`, `node tests_js/test_carte.mjs` et
  `node tests_js/test_injection.mjs` (aucune valeur saisie ou reçue n'est interprétée comme du HTML).

## Versions

Chaque version est publiée comme « release » GitHub, étiquetée `vX.Y.Z` comme la
version du manifeste ; le Marketplace propose la dernière. Le détail de chaque
version est dans [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT — voir `LICENSE`.

