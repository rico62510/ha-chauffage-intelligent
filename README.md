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

Version : **0.25.0** (en production depuis le 19/12/2026). Documentation technique : `docs/ARCHITECTURE.md`.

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

## Contenu du lot 1

| Élément | Rôle |
| --- | --- |
| `logique/` | Cœur de l'intégration, sans dépendance à Home Assistant : modèle de données, plages, modes, algorithme de décision |
| `coordinateur.py` | Recalcul chaque minute et à chaque changement utile, envoi aux thermostats de ce qui change, réglages manuels, journal |
| `select.py` | `select.chauffage_sur_mesure_mode` (Automatique, Présent forcé, Invité, Arrêt) et un sélecteur de modèle par chauffage |
| `sensor.py` | Mode effectif, consigne prévue (avec sa raison) et prochaine consigne de chaque chauffage |
| `services.py` | `definir_mode`, `arreter_invite`, `recalculer`, `annuler_reglage_manuel`, `definir_modele`, `importer_configuration`, `exporter_configuration` |
| `websocket.py` | API du panneau de configuration |
| `panneau.py`, `frontend/panneau.js` | Panneau « Chauffage » dans la barre latérale (administrateurs) : onglets Général, Plannings, Saisons, Modèles, Chauffages, Journal |

## Contenu du lot 2

| Élément | Rôle |
| --- | --- |
| `logique/conditions.py` | Présence (rayon par personne, délai avant Absent), Tempo (grille par chauffage), température extérieure (hystérésis + confirmation), cycles des appareils, chute brutale |
| `switch.py` | `switch.chauffage_sur_mesure_ignorer_tempo` |
| `sensor.py` | + personnes présentes, période Tempo |
| Panneau | onglet Présence et modes (personnes, délai, interrupteurs physiques), sources Tempo / température extérieure / chute dans Général, conditions et cycles dans chaque chauffage |

## Banc d'essai

Réglage « Heure simulée des plannings » (onglet Général) : un `input_datetime`
avec date et heure. Les plannings partent de son heure au moment où elle est
réglée, puis avancent au rythme réel ; les délais (absence, cycles,
ouvertures, cascade) restent en temps réel. À laisser vide en production.
Un tableau de bord de test peut regrouper les capteurs simulés.

## Contenu du lot 3

| Élément | Rôle |
| --- | --- |
| `logique/ouvertures.py` | Fenêtre ou porte ouverte depuis X min → chauffage éteint (ou hors-gel) ; reprise Y min après fermeture |
| `logique/solaire.py` | Mesure du surplus (injection réseau, ou production estimée − consommation) et cascade par rang : activation après confirmation, coupure des derniers sur déficit ou batterie basse, repos |
| `logique/anticipation.py` | Heures de retour habituelles (médiane, 21 jours), heure manuelle par jour, préchauffage avant le retour, rapprochement sous un seuil |
| Actionneurs | Module fil pilote (select / switch) associé à un chauffage : marche ou arrêt selon la décision |
| Relais | Équipements marche/arrêt de la cascade solaire (chauffe-eau, radiateur sur prise), toujours éteints en mode Arrêt |
| `sensor.py` | + surplus solaire (W), équipements activés en attributs |
| Panneau | onglets Ouvertures et Surplus solaire ; anticipation par personne ; actionneur et préavance par chauffage |

La configuration peut aussi être importée en JSON avec le service
`chauffage_sur_mesure.importer_configuration` (exemple : `tests_js/configuration_exemple.json`).

## Contenu du lot 4

| Élément | Rôle |
| --- | --- |
| `sensor.…_temperature_moyenne` | moyenne des températures actuelles des chauffages gérés et en service |
| `binary_sensor.…_presence_globale` | présence de la maison vue par l'intégration (après le délai d'absence) |
| `sensor.…_fin_du_mode_invite` | heure de fin du mode Invité (vide sinon) |
| Service `activer_invite` | mode Invité sur des chauffages choisis, avec consigne et durée (ou heure de fin) |
| Service `quitter_arret` | retour en Automatique, seulement par un utilisateur identifié |
| Journal | 200 dernières lignes conservées au redémarrage, filtre par chauffage dans le panneau |
| Carte `custom:chauffage-sur-mesure-carte` (v2) | chargée automatiquement, éditeur visuel (crayon) : trois vues (sections de tuiles, frise de la journée type Gantt, liste compacte), entête configurable (dégradé selon le mode, sobre ou absent ; éléments au choix), sections avec titre, moyenne et repli, chauffages renommés et ordonnés, flamme quand le thermostat chauffe (`hvac_action`), cumulus, bouton Arrêt / Sortir d'Arrêt avec confirmation |
| Panneau | chaque chauffage signale ce qui manque pour être entièrement configuré (pastille sur l'onglet Chauffages) |
| Panneau (0.7.0) | présentation des maquettes : palette sombre fixe et police Inter (police système sans Internet), onglets dans l'entête avec saison · Tempo · mode, jour du planning en grand avec l'heure actuelle et plages en cartes, chauffages groupés par pièce Home Assistant (pièce de l'entité, sinon de son appareil), conditions en cartes, grille Tempo en boutons Actif / Coupé |
| Listes avec recherche (0.7.1) | toute liste déroulante de 8 choix ou plus s'ouvre sur une zone « Rechercher… » intégrée (filtre sans accents ni majuscules, sur le nom et l'identifiant ; flèches, Entrée, Échap) |
| Actionneur fil pilote (0.7.2) | réglage « Mettre en marche » : par défaut seulement quand la consigne décidée dépasse le hors-gel (une plage à 7 °C laisse le fil pilote en hors-gel, le surplus solaire le passe en confort) ; ou seulement pendant le surplus solaire ; ou dès que le chauffage n'est pas à l'arrêt (ancien comportement) |
| Listes effaçables (0.8.0) | les listes d'entités facultatives ont un ✕ pour effacer un choix fait par erreur (retour à « — Aucun — ») |
| Interrupteur général par équipement (0.8.1) | chaque ligne de la cascade a une coche « commandé par « entité d'autorisation » » (cochée par défaut) : l'entité à « off » arrête seulement les équipements cochés, les autres continuent (ex. radiateurs arrêtés l'été, chauffe-eau toujours sur le surplus) |
| Onglet « À propos » (0.8.2) | synthèse des fonctionnalités, auteur (Eric, avec son assistant Claude), version, lignes de code par langage comptées sur les fichiers installés (commande `chauffage_sur_mesure/a_propos`), taille de l'installation et version de Home Assistant |

Carte, exemple (tout est aussi réglable avec l'éditeur visuel) :

```yaml
type: custom:chauffage-sur-mesure-carte
titre: Chauffage
vue: sections               # sections | frise | liste
entete:
  style: degrade            # degrade | sobre | aucun
  elements: [mode, resume, moyenne, exterieur, tempo, saison, presence, solaire, cumulus, arret]
tuile: { flamme: true, consigne: true, prochaine: true, raison: false, jauge: true }
frise: { periode: aujourdhui }   # aujourdhui | 24h | demain
autres: true                # section « Autres » pour les chauffages non placés
sections:
  - titre: Rez-de-chaussée
    moyenne: true           # température moyenne de la section
    replie: false           # section repliée à l'ouverture
    chauffages:
      - climate.poele_salon
      - entity: climate.radiateur_salon_1
        nom: Radiateur salon  # nom affiché dans la carte seulement
```

La frise montre pour chaque chauffage les consignes prévues (teinte selon la
température, hachures pour le hors-gel ou l'absence de planning), la chauffe
réelle lue dans l'historique de Home Assistant (`hvac_action = heating` des
thermostats, état des relais) et le total de chauffe sur la période. Les
anciennes options `chauffages`, `afficher_raison` et `afficher_prochaine`
restent acceptées.

Décisions de recette du 17/12 :

* **Fenêtre ouverte** depuis plus de X min → thermostat en **hors-gel** (réglage
  « Action à l'ouverture », ou action d'arrêt du chauffage) ; fermée depuis plus
  de Y min → planning actif, ou mode Arrêt s'il est actif.
* **Poêle en marche** : aucun rôle dans l'intégration ; le poêle se gère seul
  selon la consigne de son thermostat (ou le mode Arrêt).
* **Interrupteurs** : *impulsion* → Présent forcé jusqu'à minuit ; *bascule* →
  Présent forcé jusqu'à minuit, puis l'intégration remet l'interrupteur sur sa
  position de repos (« off »). Option : fin aussi au retour d'une personne.
  Le Présent forcé choisi au tableau de bord dure lui aussi jusqu'à minuit
  (ou au retour d'une personne).

## Chauffe-eau (cumulus électrique ou thermodynamique) — version 0.8.0

Section **Chauffe-eau** en bas de l'onglet Surplus solaire :

- **Interrupteur du chauffe-eau** : l'utilisateur choisit le switch qui l'alimente
  (un seul chauffe-eau) ; il entre dans la cascade solaire avec sa **puissance** ;
- **Type** : électrique (résistance) ou thermodynamique (pompe à chaleur : durées
  minimales de marche et d'arrêt, 30 et 15 min proposées, sauf en mode Arrêt) ;
- **Durée de chauffe par jour** (ex. 2,5 h), comptée en temps où le relais est en
  marche, à partir d'une heure réglable (06:00 par défaut). Le surplus solaire la
  remplit d'abord ; une fois atteinte, le chauffe-eau peut sortir de la cascade ;
- **Rattrapage en heures creuses** du temps manquant, avec un **décalage** réglable
  après le début des HC (ex. 90 min) pour ne pas démarrer en même temps que tous
  les autres consommateurs ;
- **Indicateur de température d'eau** (facultatif) : contact sec on/off (on choisit
  l'état qui veut dire « eau chaude ») ou sonde de température avec une
  **température maximale** (et une hystérésis pour se remettre à chauffer). Tant que
  l'eau est chaude, le chauffe-eau est arrêté (solaire et HC) et sa durée du jour
  est tenue pour atteinte.

Reprise des versions précédentes : un relais avec une durée quotidienne devient
le chauffe-eau ; l'ancien « capteur de chauffe » n'est pas repris (sens différent).
Le compteur est conservé au redémarrage ; la carte et le panneau l'affichent.

## Énergie et coûts — étape 1 : stocks de combustible (version 0.9.0)

Onglet **Énergie** : un ou plusieurs stocks (pellets en kg, fuel en litres), avec
conditionnement (sacs de 15 kg), stock de départ et sa date, fin de saison, prix,
alerte de stock bas et **livraisons** datées. Chaque stock a ses **consommateurs**
(par exemple le poêle, même s'il chauffe 3 zones), mesurés au choix :

- **taux horaire** (ex. 1,6 kg/h) × temps de fonctionnement, signalé par le
  thermostat en chauffe, une entité à « on » ou une puissance au-dessus d'un seuil ;
- **état d'un capteur** de l'appareil (ex. `sensor.etat_du_poele`), avec un taux
  par état (« chauffe » 1,6 kg/h, « modulation » 0,8 kg/h ; un état non listé ne
  consomme rien) ;
- **l'un de plusieurs thermostats** en chauffe : un appareil qui chauffe plusieurs
  zones n'est compté qu'une fois (0.9.1) ;
- **compteur** cumulé existant (kg, L), dont on additionne les hausses.

Un consommateur = un appareil. Le panneau avertit quand plusieurs consommateurs
comptent chacun leur thermostat (risque de compter le même poêle plusieurs fois).

Bilan : stock restant (kg et sacs), consommation du jour et de la saison, moyenne
des 7 derniers jours complets (moyenne de départ saisie tant qu'il y a moins de
3 jours mesurés), autonomie et date où le stock sera vide, quantité à commander
pour finir la saison, coût de la saison. Capteurs créés par stock :
`sensor.chauffage_sur_mesure_<stock>_restant` (bilan complet en attributs),
`…_autonomie`, `…_a_commander`, `…_consommation_du_jour`, `…_cout_de_la_saison`.
La carte affiche le stock dans son entête (élément « stock »).

« Reprendre mes réglages pellets actuels » importe une fois les aides existantes
(`input_number.poele_stock_initial_sacs`, dates de saison, kg/h, consommation de
la saison et moyenne par jour) et crée un seul consommateur « Poêle » lu sur
`sensor.etat_du_poele` (état « chauffe ») s'il existe, sinon sur l'un des
thermostats des poêles ; le suivi repart de la consommation reprise.

Étapes suivantes : coûts de tous les chauffages (énergies, prix, électricité Tempo
saisie ou capteur de prix), puis gains du surplus solaire et coût du cumulus en HC.

## Énergie et coûts — gains du surplus solaire (version 0.10.0)

Onglet **Énergie**, section « Gains du surplus solaire » :

- **Prix du kWh** : capteur de prix (prioritaire, facultatif), sinon grille Tempo
  saisie (bleu, blanc, rouge × heures creuses / pleines), sinon prix de base ;
- **énergie solaire utilisée** par chaque équipement activé par la cascade, seulement
  quand il chauffe vraiment (thermostat en chauffe ; chauffe-eau en marche et eau pas
  encore chaude) : puissance déclarée, ou capteur de puissance réel par équipement ;
- **gain** = cette énergie × prix du kWh du moment (électricité réseau évitée sur le
  moment ; la part qui aurait chargé la batterie n'est pas déduite) ;
- **rattrapage du chauffe-eau en heures creuses** compté à part, comme un coût ;
  couverture solaire du chauffe-eau (part solaire du mois).

Capteurs : énergie solaire utilisée (total, compatible avec le tableau de bord
Énergie ; aujourd'hui), gain du jour, du mois et de l'année (détail par équipement
en attributs), coût du rattrapage en heures creuses du mois. La carte affiche
« Solaire aujourd'hui x kWh · y € » (élément « gain »).

## Énergie et coûts — chauffages électriques et vue « Coûts » (version 0.11.0)

- **Chauffages électriques** (onglet Énergie) : chaque chauffage coché compte son
  coût = puissance déclarée (reprise de la cascade) ou capteur de puissance réel ×
  temps où il chauffe vraiment (thermostat en chauffe et, pour un fil pilote,
  actionneur en marche) × prix du kWh du moment. Le temps chauffé par le surplus
  solaire n'y est pas compté (il est dans les gains). Les appareils d'un stock
  (poêle) ne sont pas proposés.
- **Vue « Coûts »** de la carte (`vue: couts`, `couts: { periode: 7j | 31j | 12m }`) :
  histogramme empilé par poste (électricité des chauffages, chaque stock, chauffe-eau
  en heures creuses), gain solaire en vert sous l'axe, coût net de la période,
  écart avec la période précédente. Commande `chauffage_sur_mesure/couts`.

## Prévision solaire calibrée et mode vacances (version 0.12.0)

**Prévision solaire** (onglet Surplus solaire) : prévision du jour et du lendemain
(Forecast.Solar, en kWh), **calibrée** chaque jour par la production *possible*
mesurée (capteur d'irradiance Victron, insensible au bridage de la batterie pleine) :
coefficient = médiane des 14 derniers rapports « possible / prévu ». Surplus prévu =
prévision × coefficient − consommation de la maison pendant la production − charge de
la batterie. La nuit, après déduction d'une marge de sécurité, l'excédent au-delà de
la durée du chauffe-eau du lendemain **réduit le rattrapage en heures creuses**, voire
le supprime. Capteur : « Surplus solaire prévu » (kWh, détail en attributs).

**Mode vacances** (onglet Présence et modes) : périodes lues dans un calendrier Home
Assistant (local, Google Agenda…, filtre facultatif par mot-clé) ou saisies dans le
panneau. Pendant une période (mode Automatique) : action d'arrêt de chaque chauffage
(hors-gel), maison considérée absente, rattrapage du chauffe-eau en heures creuses
suspendu (réglable). Le mode se termine x heures avant la fin de la période pour une
maison chaude au retour. Présent forcé, Invité et Arrêt restent prioritaires. La carte
affiche « Vacances « nom » · retour le … ».

**Consommation de la maison suivant les saisons (0.12.1)** : la consommation de la
maison pendant la production se règle en **puissance de fond** (W, ≈ 600 W ici,
mesurée les jours couverts) multipliée par la **durée de production** de la journée.
Cette durée est mesurée chaque jour sur le capteur de production possible (heures
au-dessus de 50 W, médiane des 7 derniers jours) ; en attendant les mesures, c'est
la durée du jour entre le lever et le coucher du soleil. ≈ 8 h en décembre, ≈ 15 h
en juin : la consommation déduite du surplus suit les saisons. Le réglage en kWh fixes
par journée reste disponible (choix « Quantité fixe par journée »). Les configurations
antérieures gardent leur valeur en kWh jusqu'à changement du mode.

**Onglet Énergie en sous-onglets (0.12.2)** : Synthèse (chiffres clés : gains solaires,
couverture du chauffe-eau, rattrapage HC, chauffages électriques, prix du kWh,
combustibles), Gains solaires, Chauffages électriques, Stocks de combustible, Prix de
l'électricité (capteur de prix, grille Tempo, prix de base — sortis de la section des
gains). L'onglet s'ouvre sur la synthèse.

**Montants sur l'histogramme des coûts (0.12.3)** : le total de chaque barre est écrit
au-dessus (coût du jour ou du mois), le gain solaire en dessous de sa barre verte. En
vue 31 jours, les montants sont compacts (sans « € ») et seul le total est affiché ;
le détail reste dans les info-bulles.

**Cascade : priorité avec saut et retour (0.13.0)** — mode par défaut, réglable
(« Ordre strict des rangs » garde l'ancien fonctionnement) :

* *saut* : si le prioritaire ne tient pas dans le surplus (ex. cumulus 2 500 W + 300 W
  de marge avec 2 082 W disponibles), le premier équipement suivant qui tient démarre
  (radiateur 1 500 W) ;
* *retour* : quand surplus mesuré + puissance des moins prioritaires en marche couvre
  le prioritaire pendant le **délai de retour** (5 min), ils sont délogés, du rang le
  plus bas vers le haut, et le prioritaire démarre dans le même tour ;
* anti-yoyo : **marche minimale avant d'être délogé** (10 min), délai de retour plus
  long que le délai d'activation, temps de repos après délogement ;
* déficit : le moins prioritaire est toujours coupé en premier ;
* *satisfait* : un équipement en marche qui consomme moins de 10 % de sa puissance
  pendant 5 min (cumulus chaud, thermostat en pause — capteur de puissance ou action
  du thermostat) ne compte plus pour sa puissance nominale.

Le journal trace chaque décision (« Radiateur salon activé … — Cumulus sauté (2082 W <
2800 W) », « Radiateur salon délogé au profit de Cumulus (surplus possible 2900 W ≥
2800 W) »).

**Surplus lissé et batterie tampon (0.13.1)** :

* décisions sur la **moyenne des 3 dernières minutes** du surplus (réglable, 0 =
  instantané) : un nuage d'une minute ne démarre ni ne coupe rien ; la moyenne repart
  de zéro à chaque changement de la cascade ;
* **batterie tampon** : au-dessus de 85 % de charge (réglable, 0 = désactivé), un
  déficit jusqu'à 1 500 W est pris sur la batterie pendant au plus 15 min d'affilée
  au lieu de couper un équipement ; sous le seuil « Rien sous » tout reste coupé ;
* commande WebSocket ``chauffage_sur_mesure/modifier`` (``chemin`` + ``valeurs``) :
  modifie une partie de la configuration sans la renvoyer entière.

Rejeu des relevés du 22/12 (11 h 40 → 12 h 15, ciel très changeant) : en 0.12, le
cumulus faisait 2 cycles de 1 et 4 min ; en 0.13.1, le radiateur du salon tourne
32 min d'affilée pour ≈ 0,19 kWh pris sur la batterie.

## Écritures dans l'historique (version 0.13.2)

Inventaire du 22/12/2026 (69 entités, 24 h) : trois capteurs faisaient ≈ 6 100
écritures par jour, les 66 autres moins de 200 au total.

| Entité | Avant | Cause | Correction 0.13.2 |
|---|---|---|---|
| Surplus solaire | 3 850 | valeur au watt + attribut « detail » (texte) changé à chaque calcul | valeur et déficit à 10 W près ; « detail » retiré des attributs (reste dans le panneau) |
| Pellets consommation du jour | 1 576 | publiée au centième de kg | publiée à 0,1 kg près |
| Pellets coût de la saison | 722 | publié au centime | publié à 0,10 € près |
| Pellets restant | 157 | attributs : consommation et coût du jour | publié à 0,1 kg ; ces attributs retirés (capteurs dédiés) |
| Gains solaires mois / année | 160 | — | inchangé |
| Consignes prévues / prochaines (×36) | 16 à 24 | — | inchangé |

Les calculs internes gardent toute leur précision : seule la valeur publiée est
arrondie.

**Phase finale (à faire)** : trier les données de l'intégration réellement utiles et
décider de leur durée de conservation (exclusion du recorder des entités de
diagnostic, statistiques long terme pour les coûts et gains, purge).

## Corrections du 22/12 après-midi (version 0.13.3)

Analyse du 22/12 (13 h 20 → 22 h 15) : la cascade « activait » les radiateurs mais
aucun n'a chauffé (fil pilote resté en hors-gel, 0 W sur les modules NodOn), et à
22 h 10 la recharge de la batterie depuis le réseau (heures creuses) a été prise pour
du surplus.

* **Consigne pendant le surplus** : « consigne fixe » (ex. 22 °C, jamais sous le
  planning) ou « planning + bonus » (ancien fonctionnement). Un radiateur dédié au
  surplus (planning à 7 °C) doit être en consigne fixe : avec un bonus de 0 °C il
  garde 7 °C. Le panneau signale un bonus à 0 °C.
* **Activation sans effet** : un équipement activé qui n'a jamais consommé depuis
  son activation (capteur de puissance ou action du thermostat) n'est plus pris pour
  « satisfait » : il est retiré de la cascade et écarté 60 min, avec un message au
  journal (« vérifier sa consigne pendant le surplus ou son module »).
* **Charge de la batterie** : comptée comme surplus seulement à hauteur de la
  production solaire (la charge depuis le réseau n'est plus du surplus).

## Prévision courte et enregistreur d'analyse (version 0.14.0)

**Prévision courte (+1 à +4 h)** — onglet Surplus solaire, carte « Prévision courte ».
Toutes les minutes : production de ciel clair des panneaux (position du soleil calculée,
inclinaison, orientation, puissance crête) × facteur de l'installation (95e centile des
rapports mesuré / théorie sur 14 jours, 0,85 par défaut) × indice de ciel mesuré sur les
30 dernières minutes. Plus l'horizon s'éloigne, plus la courbe météo (attribut `watts`
d'Open-Meteo Solar Forecast) prend le relais (poids de la mesure : 1 − h/8).
Chaque prévision à +1 h et +4 h est comparée à l'énergie réellement produite :
l'écart moyen sur 7 jours est publié. Pour l'instant **observée seulement** ; elle servira
à l'emprunt à la batterie (0.15) si l'écart est faible.

Réglages de l'installation : 45°, 235°, 10 000 W ; courbes
`sensor.maison_energy_production_today` et `sensor.maison_energy_production_tomorrow`.

Nouveaux capteurs : « Prévision solaire 4 h » (kWh ; attributs 1 h, 2 h, indice, source,
courbe 15 min non historisée) et « Précision prévision solaire » (%, diagnostic).

**Enregistreur d'analyse** — onglet À propos. Une ligne par minute : production, consommation,
batterie W et %, surplus instantané et lissé, déficit lissé, équipements actifs, prix du kWh,
mode, prévision 1 h / 4 h, indice de ciel. Fichier séparé `.storage/chauffage_sur_mesure.enregistreur`,
écrit au plus tous les 15 min, 14 jours par défaut (0 = arrêté, 60 max), ≈ 1 Mo.
Export CSV (« ; », virgule décimale) par le bouton du panneau ou la commande websocket
`chauffage_sur_mesure/exporter` (administrateur).

## Corrections demandées à la relecture du catalogue (version 0.25.0)

- **Reprise de l'ancienne version, seulement sur demande** : elle n'est plus jamais faite au
  démarrage. L'assistant d'ajout la propose uniquement quand l'ancienne version de *cette*
  intégration est reconnue (appareil, identifiants des entités, structure des réglages), montre
  l'entrée concernée et attend votre choix. Une autre intégration qui utilise le même nom
  technique `chauffage_intelligent` n'est jamais proposée, arrêtée ni modifiée.
- **Plus de rechargement automatique de la page** : quand une nouvelle version est installée,
  la carte et le panneau affichent un avis avec un bouton **Recharger** ; la page n'est
  rechargée que si vous cliquez dessus.
- **Sécurité** : les textes libres (nom du conditionnement d'un stock) et les attributs des
  thermostats sont échappés avant l'affichage.
- **100 % local** : le panneau utilise la police de Home Assistant ; plus rien n'est chargé
  depuis Internet (sauf la couleur Tempo).

## Listes plus lisibles (version 0.24.1)

- « Si la couleur Tempo est inconnue » (onglet Chauffages) : choix renommés (« Comme le réglage général : chauffer », « Chauffer quand même », « Ne pas chauffer ») avec une explication et un conseil.
- Les listes déroulantes affichent leur texte en entier (sur deux lignes si besoin) et ne montrent plus les valeurs internes (« oui », « non »).

## Repère de performance (version 0.24.0)

L'onglet Analyse situe la maison sur une **échelle de A à G**, du vert au rouge, comme l'étiquette énergie du DPE :

- la chaleur et l'énergie achetée de la période choisie sont projetées sur une saison de chauffe normale grâce aux degrés-jours (base 18), puis rapportées au m² ;
- l'énergie primaire suit la convention du DPE : électricité achetée × coefficient réglementaire (1,9 en 2026, 1,7 à partir du 1er janvier 2027, appliqué automatiquement), combustible × 1 ;
- tout est réglable dans Énergie › Maison et bilan : degrés-jours d'une saison normale chez soi (2 300 par défaut, nord de la France), coefficients, seuils des classes.

C'est un repère indicatif, pas un DPE : chauffage seul, usage réel. Plus la période est longue et froide, plus il est juste.

## kWh/m² par jour (version 0.23.1)

Dans l'onglet Analyse, la répartition par pièce affiche maintenant le ratio en **kWh/m² par jour en moyenne** : on peut comparer une journée, une semaine ou un mois. Le total sur la période reste indiqué dans le texte et au survol de chaque valeur.

## Simulateur de coût (version 0.23.0)

Onglet **Analyse**, carte **Simulateur de coût** : « et si la consigne avait été de 1 °C de
moins ? ». Choisissez la période (celle de l'analyse : hier, 7 jours, 30 jours, dates…), le
décalage de consigne (−3 à +3 °C) et la pièce (ou toute la maison), puis **Simuler**.

Le simulateur reprend l'historique réel, heure par heure, et indique ce que la période aurait
coûté : écart en euros (et en % du coût réel), en kWh de chaleur, en kWh d'électricité achetée
et en kg de pellets (ou litres de fuel), puis le détail par pièce.

Comment il calcule :
- la maison perd une quantité de chaleur proportionnelle à l'écart intérieur–extérieur
  (déperditions, en W/°C) : la valeur apprise sur 30 jours si elle est fiable, sinon celle
  mesurée sur la période ;
- chaque pièce réellement chauffée porte une part des déperditions selon sa surface ;
- seule une pièce tenue à sa consigne suit le décalage (jugé sur la journée : un poêle tient
  sa consigne par cycles, avec dépassement puis arrêt) : une pièce qui
  n'atteignait pas sa consigne ne chauffera pas plus en la montant, une pièce chauffée par
  ailleurs au-dessus de sa consigne ne consommera pas moins en la baissant ; la consigne
  d'une pièce est la plus haute de ses chauffages en marche (au salon, le poêle mène, pas
  les radiateurs d'appoint réglés plus bas) ;
- une pièce non chauffée n'économise rien, et une baisse ne peut pas économiser plus que la
  chaleur réellement reçue ce jour-là ;
- la chaleur en plus ou en moins est payée au mélange réel de chaque chauffage
  (électricité au prix réel, solaire compris ; combustible au prix du stock).

C'est un ordre de grandeur : la remise en température (inertie) n'est pas simulée, et le
résultat est d'autant plus juste que la période est longue.

## Catalogue du Marketplace (version 0.22.2)

Aucun changement de fonctionnement : cette version est publiée après le passage des contrôles
automatiques du Marketplace (HACS et hassfest), condition pour demander l'entrée de
l'intégration dans le catalogue officiel, visible par tous les utilisateurs de Home Assistant.

## Corrections (version 0.22.1)

- Reprise de l'ancienne intégration plus robuste : si l'ancienne refuse de s'arrêter, elle est
  désactivée (et la reprise s'annule proprement si elle tourne encore) ; une entité en échec
  ne bloque plus les autres ; chaque erreur est consignée dans le journal.
- Recherche de l'ancien appareil compatible avec les prochaines versions de Home Assistant.
- Manifeste : catégories de l'intégration (chauffage, prix de l'énergie, solaire) ; contrôles
  automatiques du Marketplace (HACS et hassfest) à chaque publication.

## Nouveau nom : Chauffage intelligent sur mesure (version 0.22.0)

D'autres intégrations publiées s'appellent déjà « Chauffage intelligent » et utilisent le même
nom technique (`chauffage_intelligent`) : installées ensemble, l'une écraserait l'autre.
L'intégration s'appelle donc désormais **Chauffage intelligent sur mesure**, nom technique
**`chauffage_sur_mesure`**.

Si vous utilisiez la version 0.21.0 ou antérieure :

1. Faites une sauvegarde de Home Assistant.
2. Le Marketplace refuse cette mise à jour (« changed its domain… uninstall it and install it
   again ») tant que l'ancienne intégration est configurée. Installez donc la nouvelle à côté :
   copiez le dossier `custom_components/chauffage_sur_mesure` du dépôt (bouton *Code → Download
   ZIP*) dans le dossier `custom_components` de Home Assistant (Samba, SSH, Studio Code Server…),
   sans toucher à l'ancien, puis redémarrez.
3. Paramètres → Appareils et services → **Ajouter une intégration** →
   « Chauffage intelligent sur mesure ». L'assistant reconnaît votre ancienne version, montre
   l'entrée concernée et propose de la reprendre : choisissez-la et validez (depuis 0.25.0,
   rien n'est repris sans ce choix).
4. Dans le Marketplace, désinstallez l'ancienne « Chauffage intelligent » (possible maintenant
   qu'elle n'est plus configurée), puis installez « Chauffage intelligent sur mesure » v0.22.0 :
   les mises à jour suivantes arriveront de nouveau par le Marketplace.

Une fois confirmée, la reprise fait le reste : l'ancienne intégration est arrêtée, ses réglages, son journal et
ses historiques sont copiés, ses entités passent à la nouvelle **en gardant leurs identifiants**
(`sensor.chauffage_intelligent_…`) — historique, statistiques, cartes et automatisations
continuent de fonctionner —, l'appareil garde sa pièce, puis l'ancienne entrée est supprimée.
Une notification résume l'opération. Les anciens fichiers restent dans `.storage` comme copie
de secours.

Deux choses restent à faire à la main :
- dans vos automatisations et scripts, remplacer les actions `chauffage_intelligent.…` par
  `chauffage_sur_mesure.…` (par exemple `chauffage_sur_mesure.definir_mode`) ;
- supprimer l'ancien dossier `custom_components/chauffage_intelligent` s'il est encore présent
  après l'étape 4 (il ne sert plus à rien).

L'ancienne carte (`custom:chauffage-intelligent-carte`) reste reconnue ; la nouvelle s'appelle
`custom:chauffage-sur-mesure-carte`. Le panneau de la barre latérale est maintenant à
l'adresse `/chauffage-sur-mesure`. Sur une nouvelle installation, les entités commencent par
`chauffage_sur_mesure_` (par exemple `select.chauffage_sur_mesure_mode`).

## Multilingue (version 0.21.0)

L'intégration parle désormais six langues : **français, anglais, allemand, néerlandais, espagnol et italien**.

- **Panneau et carte** : ils suivent la langue de l'utilisateur dans Home Assistant (profil). Une langue non prise en charge bascule sur l'anglais.
- **Messages du serveur** (raisons des consignes, journal, avertissements Tempo, noms et descriptions des entités) : ils suivent la langue du système de Home Assistant (Paramètres > Système > Général). Après un changement de langue, redémarrez Home Assistant.
- Les identifiants d'entités ne changent pas avec la langue : les automatisations existantes continuent de fonctionner.
- Les traductions sont regroupées dans `frontend/langues/*.json` (le texte français sert de clé). Une traduction maladroite ? Signalez-la dans une *issue* GitHub en citant la phrase et la correction proposée.
- Un test vérifie à chaque publication que toutes les langues sont complètes.

## Rechargement automatique après une mise à jour (version 0.20.3)

* La carte et le panneau comparent leur version à la version installée : après une mise à jour
  et le redémarrage de Home Assistant, la page se recharge seule (une fois par version), plus
  besoin de Ctrl+F5. Le panneau ne se recharge jamais avec des modifications non enregistrées :
  il affiche alors un bandeau.

## Icône de l'intégration (version 0.20.2)

* Icône et logo propres (dossier `brand/`, Home Assistant 2026.3 ou plus récent) : fini
  « icon not available » dans Paramètres et Appareils et services. Source : `docs/images/icone.svg`.

## Offres Tempo (version 0.20.1)

* Choix de l'offre dans l'onglet Général : EDF Tempo (heures creuses 22 h - 6 h, tarifs du
  service), Octopus Energy OctoTempo (heures creuses 21 h - 7 h, prix saisis dans l'onglet
  Énergie) ou autre offre (réglages libres). Les jours de couleur sont ceux de RTE pour toutes.
* Nouveau réglage « Début du jour Tempo » (6 h) : la couleur change à 6 h même si les heures
  creuses de l'offre finissent plus tard.

## Tempo intégré (version 0.20.0)

* Nouvelle source Tempo au choix dans l'onglet Général : « capteurs Home Assistant » (comme
  avant) ou « service en ligne intégré » (api-couleur-tempo.fr, données RTE, sans clé). Adresse,
  heures creuses (22 h - 6 h), heure de publication du lendemain (11 h), fréquence de relecture
  et de nouvel essai, tarifs automatiques : tout est réglable.
* Mémoire des couleurs : la couleur du lendemain est lue la veille, donc une coupure d'Internet
  ou du service ne change rien tant que la couleur du jour est connue ; elle est gardée au
  redémarrage.
* Nouveaux capteurs, pour se passer de l'intégration RTE Tempo : couleur aujourd'hui, couleur
  demain, heures creuses, prix du kWh, jours bleus / blancs / rouges restants, et « Tempo source
  en défaut » (problème) pour une notification.
* Chauffage de secours : chaque chauffage a son réglage « Si Tempo est indisponible »
  (réglage général, chauffer, ne pas chauffer).
* Carte : avertissement quand Tempo ne répond pas (couleur en mémoire ou secours appliqué),
  avec la mention « ce n'est pas une panne de l'intégration » ; couleur du lendemain en info-bulle.

## Présentation et captures (version 0.19.2)

* README : présentation de l'intégration (but, fonctions, matériel compatible) et
  captures de la carte et du panneau (`docs/images`, données d'exemple).
* Vue automate : le bac final de la machine à billes ne chevauche plus le bac « Plage ».

## Liste des entités dans « À propos » (version 0.19.1)

* L'onglet **À propos** liste toutes les entités créées par l'intégration (capteurs,
  capteur binaire, sélecteurs, interrupteurs), groupées (Maison, Chauffages, Solaire et
  prévision, Chauffe-eau et relais, Stocks), avec leur état actuel et un commentaire sur
  leur rôle. Un clic sur le nom ouvre la fiche de l'entité.
* La liste est lue dans le registre des entités : elle suit l'installation (un chauffage
  ou un stock ajouté y apparaît). Les commentaires sont dans `logique/entites.py`.

## Droits des utilisateurs (version 0.19.0)

Chaque utilisateur de Home Assistant reçoit un profil (onglet **Général › Droits des
utilisateurs**). Chaque profil ajoute des droits au précédent :

| Profil | Droits |
|---|---|
| Lecture | voir la carte du tableau de bord (sans coûts ni boutons) |
| Utilisateur | + changer le mode (Automatique, Présent forcé, Invité, Arrêt), forcer le chauffe-eau, voir les coûts |
| Superviseur | + ouvrir le panneau en lecture seule (analyse, énergie, journal) |
| Gestionnaire | + modifier les plannings, les saisons et les modèles (plages et consignes) |
| Administrateur | tout, y compris les réglages et les droits |

* Les administrateurs de Home Assistant sont toujours Administrateur. Les utilisateurs non
  listés prennent le profil par défaut (Utilisateur : comportement d'avant la 0.19.0).
* Les droits sont vérifiés par l'intégration à chaque commande du panneau et de la carte,
  à chaque service (`chauffage_sur_mesure.definir_mode`…) et sur les sélecteurs et
  interrupteurs de l'intégration. Un gestionnaire qui enregistre ne change que les
  plannings, saisons et modèles, quoi que le navigateur envoie.
* Une automatisation ou un script (appel sans utilisateur) n'est jamais limité.
* Un réglage fait directement sur un thermostat (appli, thermostat mural) n'est pas
  concerné : il reste respecté jusqu'à la plage suivante.
* Le panneau reste réservé aux administrateurs tant qu'aucun utilisateur n'est Superviseur
  ou Gestionnaire. Ensuite l'entrée « Chauffage » apparaît pour tous les utilisateurs ;
  ceux qui n'y ont pas droit y lisent « Accès non autorisé ».

## Poêle multizone : chauffe de chaque zone (version 0.18.7)

* Les thermostats des zones d'un poêle (salon, couloir, chambre) publient l'état du poêle,
  commun aux trois : la frise leur donnait la même durée de chauffe. Quand un capteur de
  demande de chaleur est réglé pour la zone (Bilan › zones du combustible), la zone ne
  chauffe plus que lorsque le poêle chauffe **et** que sa demande est active : frise,
  durée du jour, nombre de chauffages en chauffe, bilan horaire (minutes de chauffe).
* Les minutes de demande ne comptent plus que pendant que le poêle chauffe : la chaleur
  des pellets est mieux répartie entre les pièces (kWh/m²). Les heures déjà enregistrées
  ne sont pas recalculées.

## Vue automate : température sous les cadrans (version 0.18.6)

* Sous chaque cadran : la température mesurée de la pièce, puis la consigne en doré
  (« 20,5° → 21° », « 20° → hors-gel », ou « arrêt » quand le chauffage est éteint).

## Vue automate : taille du texte (version 0.18.5)

* Le dessin de l'armoire suit la largeur réelle de la carte (il était dessiné sur 680 de
  large puis agrandi, ce qui grossissait le texte) : les libellés gardent la taille des
  autres cartes (12 à 14 px), et le dessin se refait quand la carte change de largeur.

## Commande « modifier » : éléments de liste (version 0.18.4)

* La commande websocket `chauffage_sur_mesure/modifier` accepte, dans son chemin, un
  élément de liste désigné par son `id`, son `entity_id` ou son rang, par exemple
  `stocks.pellets.consommateurs.sensor.etat_du_poele` : un réglage d'un stock, d'un
  chauffage ou d'un relais se change sans renvoyer toute la configuration.

## Heures de début et de fin du rattrapage affichées (version 0.18.3)

* Sous le garde-fou, la carte Chauffe-eau affiche le début et la fin du rattrapage :
  ceux de la nuit en cours (figés) pendant les heures creuses, sinon ceux prévus pour la
  nuit qui vient (22 h + départ différé, et la durée qui manque à ce moment ; le soleil
  peut encore la réduire).

## Créneau de chauffe de la nuit et garde-fou du chauffe-eau (version 0.18.2)

* « Démarrer le rattrapage » devient **« Départ différé »** (minutes après le début des
  heures creuses).
* **Créneau de la nuit** : départ = début des heures creuses + départ différé ; fin =
  départ + durée de chauffe qui manque (moins le report éventuel sur le solaire prévu).
  Il est calculé au passage en heures creuses, figé, enregistré (repris après un
  redémarrage) et affiché dans la carte Chauffe-eau ; le journal note le créneau et, s'il
  n'a pas suffi, la durée réellement faite à la fin des heures creuses.
* **Garde-fou** (« contrôle toutes les x min », 5 par défaut, 0 = aucun) : pendant le
  créneau, si le chauffe-eau doit chauffer, l'intégration vérifie qu'il est en marche ;
  sinon elle renvoie la commande et le note au journal (« Garde-fou : … »), ou signale
  qu'il est indisponible.

## Rattrapage du chauffe-eau après un redémarrage (version 0.18.1)

* Le rattrapage en heures creuses part « x min après le début des heures creuses ». Ce
  début était lu sur le « last_changed » du capteur HC, qui repart de l'heure du
  redémarrage de Home Assistant : après un redémarrage à 1 h 34 avec un décalage de 4 h,
  le rattrapage ne partait qu'à 5 h 34 et le cumulus n'avait plus le temps de chauffer.
* Le début des heures creuses observé est maintenant gardé et enregistré ; s'il est
  inconnu au démarrage, l'intégration retient 22 h (heures creuses Tempo).

## Prix réel de l'électricité avec batterie et solaire (version 0.18.0)

* Énergie › Prix de l'électricité › « Origine de l'électricité » : production solaire
  réelle, puissance de la batterie (charge > 0), puissance prise au réseau, rendement
  aller-retour de la batterie (85 % par défaut).
* Chaque minute, la consommation est répartie entre solaire (gratuit), batterie et réseau
  (prix du moment). La batterie est suivie comme un stock : son prix moyen mélange le prix
  du réseau au moment de chaque charge (heures creuses de la nuit) et 0 pour le soleil ;
  l'énergie rendue coûte ce prix divisé par le rendement.
* Les chauffages électriques, l'électricité auxiliaire (poêle), le chauffe-eau forcé ou en
  heures creuses et le bilan horaire sont comptés au **prix réel** ; l'écart avec le prix
  du réseau est compté comme **économie solaire et batterie** (carte « Coûts » : « sans
  l'installation »). Sans ces capteurs, rien ne change (prix du réseau).
* Le panneau affiche en direct les parts solaire / batterie / réseau et le prix réel.

## Chauffages masqués sur la carte (version 0.17.1)

* Éditeur de la carte › « Chauffages masqués sur cette carte » : un chauffage (ou le
  chauffe-eau) coché n'apparaît dans aucune vue de cette carte (tuiles, liste, frise,
  automate). L'intégration continue de le piloter. Option YAML équivalente : `exclus`.

## Carte « automate » : armoire à relais et liens vers le panneau (version 0.17.0)

* Nouvelle vue de la carte (éditeur › Vue › « Automate (armoire à relais) »). Chaque
  chauffage est une ligne de courant qui part d'un rail de cuivre et traverse, dans l'ordre
  des priorités de la décision, un contact par condition : Mode, Fenêtre, Service, Planning,
  Tempo, Extérieur, Saison, Plage. Le premier contact ouvert coupe la ligne (lame rouge
  levée) ; sinon l'aiguillage (Invité, Absent, Manuel, Planning) alimente le cadran.
  Voyant : rouge = arrêt imposé, orange = arrêt levable à la main, ambre = manuel,
  bleu = invité ou absent, vert = planning. Les chauffages hors service ont leur armoire.
* **Chaque contact est un lien** (administrateurs) vers son réglage dans le panneau : Tempo
  ou Extérieur → fiche du chauffage, rubrique mise en évidence ; Service → Gestion ;
  Planning et Saison → modèle du chauffage ; Plage → planning en cours, jour du jour ;
  Mode, Invité, Absent → Présence et modes ; Fenêtre → Ouvertures ; Manuel → Journal.
  Le cadran ouvre la fiche Home Assistant du thermostat.
* **Machine à billes** sous l'armoire : la bille du chauffage choisi (clic sur son nom)
  roule jusqu'au portillon de la condition qui coupe, puis tombe dans son bac. Les
  animations s'arrêtent si l'appareil demande de réduire les animations.
* Le panneau accepte les liens directs : `/chauffage-sur-mesure?onglet=chauffages&chauffage=climate.x&rubrique=tempo`.
* Chaque décision indique l'étape de la chaîne qui l'a donnée (`etape`).

## Couleur de l'électricité du chauffage (version 0.16.11)

* Carte « Coût du chauffage » : l'électricité du chauffage passe de l'orange au framboise,
  l'orange se confondait avec le brun des pellets dans les barres empilées.

## Panneau gardé pendant un rechargement (version 0.16.10)

* Enregistrer une configuration qui ajoute ou retire un chauffage (ou un stock) recharge
  l'intégration pour créer ou retirer ses entités. Le panneau était retiré puis remis
  pendant ce rechargement, et Home Assistant renvoyait l'utilisateur au tableau de bord
  par défaut. Le panneau reste désormais en place ; il n'est retiré qu'à la suppression
  ou la désactivation de l'intégration.

## Retours d'appareil et fin des réglages manuels à Tempo (version 0.16.9)

* **Retour de l'appareil** : un changement du thermostat dans les 120 s (réglable,
  Général › Consignes) qui suivent une commande de l'intégration n'est plus pris pour un
  réglage manuel. Certaines climatisations pilotées par le cloud renvoient leur état
  (souvent 16 °C ou « chauffe ») après une commande d'arrêt : ce retour levait à tort la
  plage d'arrêt ou la coupure Tempo. La décision est réimposée et le journal l'indique.
* **Tempo** : un réglage manuel d'un chauffage soumis à Tempo prend fin au changement de
  période Tempo (passage en heures pleines, nouvelle couleur), en plus du début de la
  plage suivante : une période coupée remet bien le chauffage à l'arrêt.

## Correctif des clics perdus dans le panneau (version 0.16.8)

* Le panneau se redessinait à chaque changement d'un capteur de l'intégration (surplus,
  puissances : plusieurs fois par minute). Un clic dont le bouton était remplacé entre
  l'appui et le relâchement était perdu (✕ d'une plage, case « Arrêt »…). Le redessin
  est désormais reporté tant que le bouton de la souris (ou le doigt) est enfoncé.
* La case « Arrêt sur cette plage » a sa propre ligne dans la carte de la plage.

## Plage d'arrêt et réglage manuel prioritaire (version 0.16.7)

* **Plage d'arrêt** (onglet Plannings) : chaque plage peut être cochée « Arrêt ». Le
  chauffage reçoit alors son action d'arrêt (éteint, ou hors-gel s'il est réglé ainsi)
  au lieu d'une consigne : utile pour une climatisation ou un poêle qu'on veut éteindre
  sur un créneau. La température de la plage est gardée pour le jour où on décoche.
  La frise affiche « Arrêt » (gris) ; la carte affiche « arrêt à hh:mm » comme prochaine
  consigne ; le capteur « prochaine consigne » est alors vide.
* **Réglage manuel** : un changement fait sur le thermostat (marche, arrêt, température)
  en mode Présent est gardé jusqu'au début de la plage suivante, **même quand le
  chauffage était arrêté** par une plage d'arrêt, une condition Tempo ou température
  extérieure, ou le mode « arrêt » du modèle pour la saison. Restent prioritaires (le
  changement est annulé) : mode Arrêt, Absent, Invité, vacances, fenêtre ouverte,
  chauffage hors service.

## Inventaires du stock et déperdition (version 0.16.6)

* **Inventaires** (Énergie › Combustibles, carte du stock) : saisissez le stock compté
  (par exemple chaque mois, toujours juste après le remplissage du réservoir). Le restant
  repart de ce chiffre ; la consommation de la saison devient départ + livraisons − restant.
* Pour la période écoulée depuis l'inventaire précédent (ou le départ), l'écart entre la
  consommation estimée (taux horaire × temps de marche) et la consommation réelle donne
  un **facteur de correction**, affiché dans la carte du stock. L'onglet Analyse l'applique
  aux kWh, à la chaleur et aux euros du combustible de cette période seulement ; le
  comptage en direct n'est pas modifié (1,6 kg/h reste la valeur de réglage).
* **Déperdition** : un jour où la température intérieure varie de plus de 0,5 °C entre le
  début et la fin de la journée est écarté (chaleur stockée ou rendue par les murs).
  Seuil réglable dans Énergie › Maison et bilan.

## Sous-onglets du Surplus solaire (version 0.16.5)

Comme l'onglet Énergie, l'onglet Surplus solaire est découpé en rubriques :
**En ce moment** (surplus et déficit lissés, équipements activés / satisfaits / forcés,
gain du jour, production prévue à 1 h et 4 h, surplus prévu de la journée, liens vers
chaque rubrique), **Source et réglages** (source du surplus, réglages de la cascade),
**Équipements** (ordre de la cascade, ajout d'un relais), **Chauffe-eau** (durée
quotidienne, forçage) et **Prévisions** (prévision de la journée, prévision courte).

## Relecture Énergie et Analyse (version 0.16.4)

* **Coûts (carte)** : le total est le **coût réel** payé. Le gain solaire n'est plus retranché
  du coût : l'énergie d'un équipement alimenté par le surplus n'est jamais dans les postes
  de coût, la retrancher la comptait deux fois. Nouveau `sans_solaire` (coût réel + gain).
* **Électricité auxiliaire** (prise du poêle) comptée aussi dans les coûts : poste
  « Électricité auxiliaire (poêle…) ».
* **Analyse** : coût réel = électricité + combustible (quantité × prix unitaire du stock).
* Ouvertures de moins de 5 min : surcroît « négligeable » (les cycles normaux du radiateur
  dans l'heure suivante ne leur sont plus attribués).
* Comparaison « l'an passé » depuis un 29 février : plus d'erreur.

Limites connues (non corrigées, par choix) : toute la consommation d'un équipement activé
par la cascade est comptée solaire (la cascade ne l'active que si le surplus la couvre) ;
l'électroménager n'est juste que si chaque radiateur a sa puissance (mesurée ou déclarée).

## Événements de l'analyse (version 0.16.3)

* Une ouverture vue par plusieurs chauffages (capteur de porte d'entrée rattaché à l'entrée
  et au couloir) ne fait plus qu'**un seul événement**, avec toutes les pièces concernées.
* Le bilan note désormais les **capteurs** ouverts ; leur nom est affiché.
* Surcroît « **non chiffré** » (au lieu de 0,00 kWh) quand aucun radiateur électrique ne
  chauffait (radiateur à l'arrêt, pièce chauffée au poêle).
* Ouverture de 3 h ou plus signalée « capteur resté ouvert ? ».
* Libellé « Ouverture » (fenêtre ou porte).

## Correctifs analyse (version 0.16.2)

* **Chaleur par pièce** : la chaleur du poêle est partagée entre ses zones au prorata de la
  **surface** de leur pièce × leurs minutes de **demande de chaleur** (sans capteur : la
  surface seule). Avant : à parts égales, car les trois zones d'un même poêle ont le même
  temps de chauffe — le couloir (8 m²) recevait autant que le salon (75 m²).
  Avertissement quand plus de 20 % de la chaleur n'est rangée dans aucune pièce.
* **Déperditions** : mesurées sur des **journées entières** peu ensoleillées, et non plus de
  0 h à 6 h : un poêle arrêté la nuit donnait 0 W/°C. Sur 24 h la chaleur stockée le soir est
  rendue la nuit. « Fiable » à partir de 10 jours.
* Les analyses gardées sont effacées à chaque changement de réglages ; une période passée
  n'est plus recalculée à chaque nouvelle heure.

## Apports gratuits, électricité auxiliaire, chaleur par pièce (version 0.16.1)

Réglages : Énergie › « Maison et bilan ».

* **Électricité auxiliaire** : compteur (kWh, écart entre deux lectures) ou puissance (W,
  intégrée) d'un appareil lié au chauffage — prise du poêle (allumage, ventilateurs, vis).
  Comptée en électricité achetée (avec son coût) et en chaleur fournie.
* **Zones d'un combustible** : chauffages (zones) qu'alimente le poêle, avec un capteur
  facultatif de « demande de chaleur » par zone ; la chaleur du poêle est partagée selon
  les minutes de demande (sinon de chauffe, sinon à parts égales). Nouvelle colonne
  horaire `demande_min` (bilans des versions précédentes repris).
* **Apports gratuits**, enregistrés chaque heure : électroménager (consommation de la
  maison − chauffage − chauffe-eau − auxiliaires, × part restituée, 80 % par défaut),
  occupants (personnes présentes × 80 W), production solaire (indicateur d'ensoleillement).
* **Analyse** : modèle chaleur = H × degrés-heures − apports gratuits ; nouvelle cause
  « Apports gratuits ». Le coefficient du soleil (kWh de chaleur gratuite par kWh produit)
  est appris sur au moins 5 jours ensoleillés des 30 derniers jours.
* **Déperditions** : apports internes compris, affichées « en apprentissage » tant qu'il
  n'y a pas 10 nuits et une fourchette à ±25 %.
* **Chaleur par pièce** (indicatif) : kWh, part en %, kWh/m², et total maison par m².

## Onglet Analyse (version 0.16.0)

Compare une période (aujourd'hui, hier, 7 jours, 30 jours, dates au choix) à sa référence
(période précédente de même durée, ou même période l'an passé) et explique l'écart.
Calcul **à la demande**, dans un fil à part (Home Assistant n'est jamais bloqué), résultat
gardé ; les 7 derniers jours sont préparés **chaque nuit à 3 h 07**. Le bouton est animé
et désactivé pendant le calcul.

* **En résumé** : chaleur fournie, énergie achetée (dont combustibles), euros d'électricité,
  degrés-jours, kWh par degré-jour (corrigé du climat), températures moyennes ; écart en %.
* **Pourquoi cet écart** (`logique/analyse.py`) — modèle de déperdition : coefficient H
  (kWh par degré-heure) mesuré sur la référence ; ce qu'aurait consommé la période avec le
  comportement de la référence ; puis répartition en kWh de chaleur : climat, réglages
  manuels (degrés-heures au-dessus du planning, pondérés par la surface des pièces), planning
  et présence (reste de l'écart d'intérieur), fenêtres (surcroît estimé des radiateurs
  électriques), non expliqué. Côté achat : la part solaire ; côté euros : le prix moyen.
  Cascade (axe tronqué) + phrases classées par importance.
* **Jour par jour** : chaleur fournie et degrés-jours.
* **Déperditions** : W/°C mesurés la nuit (0 h – 6 h, sans soleil), médiane et fourchette
  des nuits, ramenés au m².
* **Événements** : fenêtres ouvertes, réglages manuels, changements de mode, regroupés par
  pièce ; un clic ouvre les courbes du moment (température de la pièce, consigne, extérieur,
  puissance des chauffages, zone ombrée de l'ouverture), tirées du détail 5 min (31 jours).

Commandes websocket (administrateur) : `chauffage_sur_mesure/analyse` (`debut`, `fin` en
heure locale, `reference`) et `chauffage_sur_mesure/analyse_evenement` (`evenement`).

Limites connues : le poêle n'a pas de mesure de puissance (ses ouvertures ne sont pas
chiffrées, sa chaleur vient du stock de pellets) ; le modèle ignore les apports gratuits,
qui tombent dans « non expliqué » ; les euros ne couvrent que l'électricité.

## Correctif prévision courte (version 0.14.4)

Le facteur de l'installation n'est plus appris que sur les **jours où le soleil s'est
montré** (au moins 20 mesures, 95e centile ≥ 0,6) : médiane de ces jours sur 14 jours,
0,85 tant qu'aucun. Avant, deux jours couverts (23 et 24 décembre) l'avaient fait tomber
à son minimum (0,4), ce qui faussait l'indice de ciel et la prévision.

## Forçage du chauffe-eau (version 0.14.3)

Lance la chauffe **tout de suite**, pour une durée choisie, sans attendre le surplus solaire
ni les heures creuses (onglet Surplus solaire › Chauffe-eau › Forçage).

* Durée proposée réglable (5 min à 12 h, 60 min par défaut).
* Fin : durée écoulée, ou plus tôt si l'eau est chaude (option, cochée par défaut) —
  l'indicateur d'eau chaude passe à chaud pendant le forçage, ou le capteur de puissance
  reste sous le seuil « satisfait » de la cascade pendant son délai (après 5 min de chauffe) ;
  arrêt à la demande ; mode Arrêt.
* Pendant le forçage, la cascade ne touche pas au chauffe-eau ; sa consommation est retirée
  du surplus des autres équipements. Le forçage est repris après un redémarrage.
* Énergie comptée à part dans les coûts : poste « Chauffe-eau forcé ».
* Commandes : bouton du panneau (animé pendant l'appel), interrupteur « Forçage <nom> »
  par relais (allumer = durée proposée ; attributs `fin`, `restant_min`), actions
  `chauffage_sur_mesure.forcer_chauffe` (`entity_id`, `duree` en min) et
  `chauffage_sur_mesure.annuler_forcage`.

## Pièces (version 0.14.2)

Une **pièce** regroupe un ou plusieurs chauffages (salon : poêle + deux radiateurs ; couloir :
poêle, radiateur du couloir et de l'entrée). Chaque pièce a un nom, une surface et une
**température de référence** : un capteur, le thermostat d'un de ses chauffages, ou la
moyenne de ses chauffages. Un chauffage n'appartient qu'à une pièce.

Énergie › « Maison et bilan » : pièces proposées d'après les **zones Home Assistant** des
chauffages (bouton), puis renommer, régler la surface et la référence, ranger un chauffage
dans une autre pièce (regrouper = ranger les chauffages puis retirer la pièce vide).

Le bilan garde **chaque chauffage à part** ; le regroupement par pièce s'applique à
l'analyse et peut changer sans rien perdre. En plus : température de référence de chaque
pièce dans le bilan horaire (`pieces_t`) et le détail 5 min (`piece|<id>`) ; la température
intérieure du jour est la moyenne des pièces pondérée par leur surface.

## Bilan énergétique (version 0.14.1)

Base de l'onglet Analyse (0.16) et du simulateur de consignes (0.17). Enregistré chaque
minute **sans calcul lourd** ; l'analyse se fera à la demande et la nuit.

Unité de base : le **kWh** (stable), les euros n'en sont que la traduction au prix du moment.
Deux sortes de kWh : *achetés* (électricité du réseau hors solaire, combustibles) et
*chaleur fournie* (× rendement du poêle ou de la chaudière, × COP d'une clim).

| Niveau | Contenu | Durée | Fichier |
|---|---|---|---|
| Détail 5 min par pièce | température, consigne appliquée, puissance électrique, fenêtre, source de la consigne | 31 jours | `.storage/chauffage_sur_mesure.detail` |
| Bilan horaire | par pièce : températures, consigne prévue et appliquée, kWh électriques, solaires, achetés, chaleur, minutes de chauffe / fenêtre / réglage manuel, € ; maison : extérieur, mode, Tempo, heures creuses, combustibles en kWh | 5 ans | `.storage/chauffage_sur_mesure.bilan` |
| Bilan journalier | totaux, degrés-jours (base 18 °C), température intérieure pondérée par la surface | 5 ans | idem |
| Événements | fenêtres ouvertes (températures début / fin), réglages manuels (consigne et consigne prévue), changements de mode | 5 ans | idem |

Source de la consigne : planning, manuelle, absence, ouverture, solaire, arrêt.
Réglages : onglet Énergie › « Maison et bilan » (surface habitable, surface et rendement
de chaque pièce, énergie et rendement des pellets et du fuel, durées gardées).
Écriture des fichiers au plus tous les quarts d'heure (détail : 30 min), et à l'arrêt de
Home Assistant. Commande websocket `chauffage_sur_mesure/bilan` (administrateur).

**Calcul à la demande** : les boutons d'action longue sont désactivés et animés (roue,
libellé d'attente) jusqu'à la réponse ; un second clic est ignoré.

**Entités allégées** : consigne prévue et prochaine consigne en diagnostic, sélecteurs de
modèle en configuration ; attributs qui changent sans cesse non historisés (heure du
planning, distances des personnes, raison de la consigne, détail des équipements actifs).


## Règles importantes

* **Mode Arrêt** : tout s'arrête (chauffages exclus compris). Seul un
  utilisateur identifié peut en sortir ; une automatisation est refusée.
* **Réglage à la main** sur un thermostat : gardé jusqu'au début de la plage
  suivante du planning, puis retour au planning (comme Velair).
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


## Tests

* Logique pure (sans Home Assistant) : `pytest` depuis la racine du dossier.
* Intégration dans un vrai Home Assistant :
  `pip install pytest-homeassistant-custom-component` puis
  `pytest tests_ha -o asyncio_mode=auto`.
* Panneau dans un navigateur simulé : `npm install jsdom` puis
  `node tests_js/test_panneau.mjs` et `node tests_js/test_carte.mjs`.

## Versions

Chaque version est publiée comme « release » GitHub, étiquetée `vX.Y.Z` comme la
version du manifeste ; le Marketplace propose la dernière. Le détail de chaque
version est dans les sections ci-dessus.

## Licence

MIT — voir `LICENSE`.

