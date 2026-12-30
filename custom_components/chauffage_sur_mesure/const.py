"""Constantes de Chauffage intelligent sur mesure."""
from __future__ import annotations
from .logique.textes import n_

DOMAIN = "chauffage_sur_mesure"
# Rechargement demandé par l'intégration elle-même : le panneau reste en place (0.16.10)
CLE_RECHARGEMENT = f"{DOMAIN}_rechargement"
NOM = "Chauffage intelligent sur mesure"
# Nom de l'appareil (préfixe des entités : sensor.chauffage_sur_mesure_…) — 0.22.0
NOM_APPAREIL = "Chauffage sur mesure"
# Ancien nom technique (jusqu'à 0.21.0), repris par la migration automatique
ANCIEN_DOMAINE = "chauffage_intelligent"

# Stockage interne de Home Assistant (dossier .storage, inclus dans les sauvegardes)
CLE_CONFIGURATION = f"{DOMAIN}.configuration"
CLE_ETAT = f"{DOMAIN}.etat"
VERSION_STOCKAGE = 1

PLATEFORMES = ["binary_sensor", "select", "sensor", "switch"]

# Signal envoyé aux entités quand les décisions ont été recalculées
SIGNAL_MISE_A_JOUR = f"{DOMAIN}_mise_a_jour"

# Délai entre le changement de mode et l'envoi de la consigne (certains
# thermostats ignorent une consigne reçue juste après un changement de mode)
DELAI_ENTRE_COMMANDES_S = 2

# Attente avant de réagir à un changement fait hors de l'intégration (laisse le
# thermostat terminer la commande en cours avant de lui en envoyer une autre)
DELAI_REACTION_CHANGEMENT_S = 3
# Recalcul 1 s après un changement de présence, Tempo, saison, ouverture…
DELAI_REACTION_SOURCE_S = 1
# Recalcul au plus toutes les 10 s quand un capteur du surplus solaire change
DELAI_RECALCUL_SOLAIRE_S = 10

# Libellés du sélecteur de mode (tableau de bord)
# 0.21.0 : traduits avec tr() à la création des entités (langue du système Home Assistant ;
# en français, les libellés restent identiques pour ne pas casser les automatisations)
LIBELLES_MODES = {
    "automatique": n_("Automatique"),
    "present_force": n_("Présent forcé"),
    "invite": n_("Invité"),
    "arret": n_("Arrêt"),
}
LIBELLES_EFFECTIFS = {"arret": n_("Arrêt"), "absent": n_("Absent"), "present": n_("Présent")}

# Services
SERVICE_DEFINIR_MODE = "definir_mode"
SERVICE_ARRETER_INVITE = "arreter_invite"
SERVICE_RECALCULER = "recalculer"
SERVICE_IMPORTER = "importer_configuration"
SERVICE_EXPORTER = "exporter_configuration"
SERVICE_ANNULER_MANUEL = "annuler_reglage_manuel"
SERVICE_DEFINIR_MODELE = "definir_modele"
SERVICE_ACTIVER_INVITE = "activer_invite"
SERVICE_QUITTER_ARRET = "quitter_arret"
SERVICE_FORCER = "forcer_chauffe"  # 0.14.3
SERVICE_ANNULER_FORCAGE = "annuler_forcage"
