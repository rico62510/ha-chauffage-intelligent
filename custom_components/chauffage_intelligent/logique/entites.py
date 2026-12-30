"""Catalogue des entités créées par l'intégration (0.19.1), pour l'onglet « À propos ».

Chaque entité a un identifiant unique ``chauffage_intelligent_<clé>`` (voir ``entite.py``).
:func:`decrire` retrouve, à partir de la clé, le groupe et le commentaire affichés à côté
de l'entité. Les entités d'un chauffage, d'un stock ou d'un relais ont une clé qui
commence par un préfixe (``consigne_``, ``stock_``, ``forcage_``…).

Module pur (pas de Home Assistant). Une entité inconnue du catalogue est quand même listée,
avec un commentaire par défaut : la liste reste exacte même si le catalogue prend du retard.
"""
from __future__ import annotations

from dataclasses import dataclass

GROUPES: tuple[str, ...] = ("Maison", "Tempo", "Chauffages", "Solaire et prévision", "Chauffe-eau et relais", "Stocks", "Autres")


@dataclass(frozen=True)
class Description:
    """Groupe et commentaire d'une entité."""

    groupe: str
    commentaire: str


# Entités uniques, par clé exacte
EXACTES: dict[str, Description] = {
    "mode": Description("Maison", "Mode demandé : Automatique, Présent forcé, Invité ou Arrêt. Modifiable depuis un tableau de bord ou une automatisation."),
    "mode_effectif": Description("Maison", "Mode réellement appliqué (Arrêt, Absent, Présent…), avec sa raison et ses échéances en attributs."),
    "personnes_presentes": Description("Maison", "Nombre de personnes dans leur rayon de présence ; détail par personne en attributs."),
    "presence_globale": Description("Maison", "Allumé quand au moins une personne est présente, après le délai d'absence."),
    "periode_tempo": Description("Tempo", "Période Tempo telle que l'intégration la comprend (ex. « bleu HC ») ; température extérieure, source et état de la source en attributs."),
    "tempo_couleur_aujourdhui": Description("Tempo", "Couleur Tempo du jour (bleu, blanc, rouge), de 6 h à 6 h. Utilisable à la place de l'intégration RTE Tempo."),
    "tempo_couleur_demain": Description("Tempo", "Couleur du lendemain, publiée vers 11 h (source « service en ligne » seulement)."),
    "tempo_heures_creuses": Description("Tempo", "Allumé pendant les heures creuses (22 h - 6 h par défaut, réglables dans l'onglet Général)."),
    "tempo_prix_kwh": Description("Tempo", "Prix du kWh en ce moment selon la couleur et la période ; grille du service en attribut."),
    "tempo_jours_bleu": Description("Tempo", "Jours bleus restants dans la saison Tempo (service en ligne)."),
    "tempo_jours_blanc": Description("Tempo", "Jours blancs restants dans la saison Tempo (service en ligne)."),
    "tempo_jours_rouge": Description("Tempo", "Jours rouges restants dans la saison Tempo (service en ligne)."),
    "tempo_probleme": Description("Tempo", "Allumé si la source Tempo ne répond pas (Internet, service ou capteur) : l'intégration applique alors la couleur en mémoire puis le réglage de secours. Idéal pour une notification."),
    "ignorer_tempo": Description("Maison", "Allumé : la couleur Tempo est ignorée pour tous les chauffages."),
    "temperature_moyenne": Description("Maison", "Moyenne des températures des chauffages actifs ; liste des chauffages pris en compte en attribut."),
    "fin_invite": Description("Maison", "Heure de fin du mode Invité en cours (vide hors mode Invité)."),
    "surplus_solaire": Description("Solaire et prévision", "Surplus solaire mesuré en ce moment (W) ; batterie, déficit et équipements allumés par la cascade en attributs."),
    "surplus_prevu": Description("Solaire et prévision", "Surplus prévu pour la prochaine journée de soleil (kWh), d'après la prévision recalée ; prévision brute et coefficient de recalage en attributs."),
    "prevision_4h": Description("Solaire et prévision", "Production attendue dans les 4 prochaines heures (kWh) ; valeurs à 1 h et 2 h, indice de ciel clair et source en attributs."),
    "precision_prevision": Description("Solaire et prévision", "Écart moyen entre la prévision à +1 h et la production mesurée, sur 7 jours (%) ; écart à +4 h en attribut."),
    "solaire_energie_totale": Description("Solaire et prévision", "Énergie solaire utilisée par la cascade depuis le début (kWh) ; utilisable dans le tableau de bord Énergie."),
    "solaire_energie_jour": Description("Solaire et prévision", "Énergie solaire utilisée aujourd'hui par la cascade (kWh)."),
    "solaire_gain_jour": Description("Solaire et prévision", "Économie due au solaire aujourd'hui (€) ; détail par équipement en attributs."),
    "solaire_gain_mois": Description("Solaire et prévision", "Économie due au solaire ce mois-ci (€)."),
    "solaire_gain_annee": Description("Solaire et prévision", "Économie due au solaire cette année (€)."),
    "rattrapage_hc_cout_mois": Description("Chauffe-eau et relais", "Coût du rattrapage du chauffe-eau en heures creuses ce mois-ci (€)."),
}

# Entités multiples : préfixe de la clé -> description
PREFIXES: tuple[tuple[str, Description], ...] = (
    ("consigne_", Description("Chauffages", "Consigne appliquée en ce moment à ce chauffage ; raison et échéances en attributs.")),
    ("prochaine_", Description("Chauffages", "Prochaine consigne du planning de ce chauffage et son heure.")),
    ("modele_", Description("Chauffages", "Modèle actif de ce chauffage ; modifiable depuis un tableau de bord.")),
    ("forcage_", Description("Chauffe-eau et relais", "Forçage de ce relais (chauffe-eau) pendant la durée proposée ; fin prévue en attribut.")),
)

# Capteurs d'un stock : suffixe de la clé stock_<id>_<suffixe>
STOCKS: dict[str, str] = {
    "restant": "Stock restant (kg, L…) ; tout le bilan en attributs : en sacs, moyenne, date d'épuisement, alerte.",
    "autonomie": "Jours avant que le stock soit vide, à la consommation moyenne.",
    "a_commander": "Quantité à commander pour finir la saison (en sacs s'il y a un conditionnement).",
    "consommation_jour": "Consommation du jour, remise à zéro à minuit.",
    "cout_saison": "Coût de la saison : consommation × prix unitaire.",
}

DEFAUT = Description("Autres", "Entité de l'intégration.")


def decrire(cle: str) -> Description:
    """Groupe et commentaire d'une entité, d'après sa clé (identifiant unique sans le préfixe du domaine)."""
    if cle in EXACTES:
        return EXACTES[cle]
    for prefixe, description in PREFIXES:
        if cle.startswith(prefixe):
            return description
    if cle.startswith("stock_"):
        for suffixe, commentaire in STOCKS.items():
            if cle.endswith(f"_{suffixe}"):
                return Description("Stocks", commentaire)
    return DEFAUT
