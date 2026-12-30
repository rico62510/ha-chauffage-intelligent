"""Capteurs : mode effectif, consigne prévue et prochaine consigne de chaque chauffage."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EntreeChauffage
from .const import LIBELLES_EFFECTIFS
from .coordinateur import Coordinateur
from .entite import EntiteChauffage
from .logique.energie import Stock
from .logique.modeles import Chauffage
from .logique.textes import n_, tr


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EntreeChauffage,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le capteur de mode effectif et deux capteurs par chauffage."""
    coordinateur = entry.runtime_data
    entites: list[SensorEntity] = [
        CapteurModeEffectif(coordinateur),
        CapteurPresence(coordinateur),
        CapteurTempo(coordinateur),
        # 0.20.0 : capteurs Tempo pour se passer d'une autre intégration
        CapteurTempoCouleur(coordinateur, demain=False),
        CapteurTempoCouleur(coordinateur, demain=True),
        CapteurTempoPrix(coordinateur),
        *(CapteurTempoJoursRestants(coordinateur, c) for c in ("bleu", "blanc", "rouge")),
        CapteurSurplus(coordinateur),
        CapteurTemperatureMoyenne(coordinateur),
        CapteurFinInvite(coordinateur),
    ]
    for chauffage in coordinateur.config.chauffages.values():
        entites.append(CapteurConsignePrevue(coordinateur, chauffage))
        entites.append(CapteurProchaineConsigne(coordinateur, chauffage))
    # Énergie : gains du surplus solaire
    entites.extend(classe(coordinateur) for classe in CAPTEURS_SOLAIRE)
    # Énergie : cinq capteurs par stock de combustible
    for stock in coordinateur.config.stocks.values():
        entites.extend(classe(coordinateur, stock) for classe in CAPTEURS_STOCK)
    async_add_entities(entites)


# Pas de publication des valeurs qui bougent sans cesse (0.13.2) : Home Assistant écrit
# une ligne dans l'historique à chaque changement d'état ou d'attribut ; les calculs
# internes gardent toute leur précision, seule la valeur publiée est arrondie.
PAS_SURPLUS_W = 10
PAS_STOCK = 0.1  # kg ou L
PAS_EUROS = 0.1


def arrondir_au_pas(valeur: float | None, pas: float) -> float | None:
    """Arrondit au multiple de ``pas`` le plus proche (None reste None)."""
    if valeur is None:
        return None
    resultat = round(round(valeur / pas) * pas, 6)
    return int(resultat) if float(pas).is_integer() else resultat


class CapteurModeEffectif(EntiteChauffage, SensorEntity):
    """Mode réellement appliqué à la maison : Arrêt, Absent ou Présent."""

    _attr_translation_key = "mode_effectif"
    _attr_device_class = SensorDeviceClass.ENUM
    # 0.14.1 : l'heure du planning change chaque minute, la présence à chaque mesure
    _unrecorded_attributes = frozenset({"horloge_planning", "presence", "invite_chauffages"})
    _attr_icon = "mdi:home-account"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité et son nom (nom d'affichage local du chauffage)."""
        super().__init__(coordinateur, "mode_effectif")
        self._attr_options = [tr(libelle) for libelle in LIBELLES_EFFECTIFS.values()]  # 0.21.0

    @property
    def native_value(self) -> str:
        """Valeur affichée par le capteur."""
        return tr(LIBELLES_EFFECTIFS[self.coordinateur.modes.etat(dt_util.now()).effectif])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Attributs complémentaires (raison, heure, échéances)."""
        etat = self.coordinateur.modes.etat(dt_util.now())
        return {
            "present_force": etat.present_force,
            "invite_actif": etat.invite_actif,
            "invite_fin": etat.invite_fin.isoformat() if etat.invite_fin else None,
            "invite_chauffages": etat.invite_chauffages,
            "saison": self.coordinateur.saison(),
            "presence": self.coordinateur.presence,
            # Banc d'essai : heure suivie par les plannings (différente de l'heure réelle si simulée)
            "horloge_planning": self.coordinateur.horloge().strftime("%d/%m %H:%M"),
        }


class CapteurPresence(EntiteChauffage, SensorEntity):
    """Présence calculée : nombre de personnes à la maison, détail par personne en attributs."""

    _attr_translation_key = "personnes_presentes"
    _unrecorded_attributes = frozenset({"personnes"})  # distances : changent à chaque position (0.14.1)
    _attr_icon = "mdi:account-group"
    _attr_native_unit_of_measurement = "personnes"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "personnes_presentes")

    @property
    def native_value(self) -> int | None:
        """Nombre de personnes dans leur rayon de présence (None si aucune personne suivie)."""
        mesures = self.coordinateur.mesures_personnes
        if not mesures:
            return None
        return sum(1 for m in mesures if m.present)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Détail par personne et début de l'absence générale en cours."""
        evaluateur = self.coordinateur._evaluateur_presence  # noqa: SLF001 (lecture seule)
        depuis = evaluateur.tous_absents_depuis
        return {
            "personnes": [
                {"nom": m.nom, "present": m.present, "distance_km": m.distance_km}
                for m in self.coordinateur.mesures_personnes
            ],
            "tous_absents_depuis": depuis.isoformat() if depuis else None,
            "delai_absence_min": self.coordinateur.config.reglages.delai_absence_min,
        }


class CapteurTempo(EntiteChauffage, SensorEntity):
    """Période Tempo telle que l'intégration la comprend (ex. « rouge HP »)."""

    _attr_translation_key = "periode_tempo"
    _attr_icon = "mdi:flash"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "periode_tempo")

    @property
    def native_value(self) -> str | None:
        """Couleur et période, ou None si les capteurs Tempo sont indisponibles."""
        couleur, heures_creuses = self.coordinateur.tempo
        if couleur is None or heures_creuses is None:
            return None
        return f"{couleur} {'HC' if heures_creuses else 'HP'}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Température extérieure, « Ignorer Tempo », source et état de la source Tempo."""
        infos = self.coordinateur.infos_tempo()
        return {
            "ignorer_tempo": self.coordinateur.config.reglages.ignorer_tempo,
            "temperature_exterieure": self.coordinateur.temperature_exterieure,
            "source": infos["source"],
            "etat_source": infos["etat"],
        }


class CapteurTempoCouleur(EntiteChauffage, SensorEntity):
    """Couleur Tempo du jour (de 6 h à 6 h) ou du lendemain : bleu, blanc ou rouge.

    Avec la source « service en ligne », la couleur du lendemain est connue vers 11 h ;
    avec la source « capteurs », seule la couleur du jour est connue (lendemain : inconnu).
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["bleu", "blanc", "rouge"]

    def __init__(self, coordinateur: Coordinateur, demain: bool) -> None:
        """Prépare l'entité (aujourd'hui ou demain)."""
        cle = "tempo_couleur_demain" if demain else "tempo_couleur_aujourdhui"
        super().__init__(coordinateur, cle)
        self._attr_translation_key = cle
        self._demain = demain

    @property
    def native_value(self) -> str | None:
        """Couleur, ou None si inconnue."""
        infos = self.coordinateur.infos_tempo()
        return infos["couleur_demain"] if self._demain else infos["couleur"]

    @property
    def icon(self) -> str:
        """Pastille de couleur."""
        return {"bleu": "mdi:circle-slice-8", "blanc": "mdi:circle-outline", "rouge": "mdi:alert-circle"}.get(
            self.native_value or "", "mdi:help-circle-outline")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Source, état de la source et dernière lecture réussie."""
        infos = self.coordinateur.infos_tempo()
        return {"source": infos["source"], "etat_source": infos["etat"], "derniere_lecture": infos["lu"]}


class CapteurTempoPrix(EntiteChauffage, SensorEntity):
    """Prix du kWh en ce moment, selon la couleur et la période (HC/HP)."""

    _attr_translation_key = "tempo_prix_kwh"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR/kWh"
    _attr_suggested_display_precision = 4
    _attr_icon = "mdi:cash"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "tempo_prix_kwh")

    @property
    def native_value(self) -> float | None:
        """Prix du kWh (capteur de prix, tarifs du service ou grille saisie)."""
        return self.coordinateur.infos_tempo()["prix_kwh"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Grille des tarifs lue sur le service en ligne (vide avec la source capteurs)."""
        return {"tarifs": self.coordinateur.infos_tempo()["tarifs"]}


class CapteurTempoJoursRestants(EntiteChauffage, SensorEntity):
    """Jours restants d'une couleur dans la saison Tempo (source « service en ligne »)."""

    _attr_native_unit_of_measurement = "j"
    _attr_icon = "mdi:calendar-range"

    def __init__(self, coordinateur: Coordinateur, couleur: str) -> None:
        """Prépare l'entité pour une couleur."""
        super().__init__(coordinateur, f"tempo_jours_{couleur}")
        self._attr_translation_key = f"tempo_jours_{couleur}"
        self._couleur = couleur

    @property
    def native_value(self) -> int | None:
        """Nombre de jours restants, ou None si inconnu."""
        return self.coordinateur.infos_tempo()["restants"].get(self._couleur)


class _CapteurDeChauffage(EntiteChauffage, SensorEntity):
    """Base des capteurs de température rattachés à un chauffage."""
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    # 0.14.1 : capteurs de contrôle (diagnostic) ; la raison, texte changeant, n'est pas historisée
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"raison", "reglage_manuel_jusqua"})

    def __init__(self, coordinateur: Coordinateur, chauffage: Chauffage, cle: str, libelle: str) -> None:
        """Prépare l'entité et son nom (nom d'affichage local du chauffage)."""
        super().__init__(coordinateur, f"{cle}_{chauffage.entity_id}")
        self._entity_id_chauffage = chauffage.entity_id
        self._attr_name = f"{coordinateur.nom_chauffage(chauffage)} {libelle}"


class CapteurConsignePrevue(_CapteurDeChauffage):
    """Consigne que l'intégration applique en ce moment, avec sa raison."""

    _attr_icon = "mdi:thermostat"

    def __init__(self, coordinateur: Coordinateur, chauffage: Chauffage) -> None:
        """Prépare l'entité et son nom (nom d'affichage local du chauffage)."""
        super().__init__(coordinateur, chauffage, "consigne", tr("consigne prévue"))

    @property
    def native_value(self) -> float | None:
        """Valeur affichée par le capteur."""
        decision = self.coordinateur.decisions.get(self._entity_id_chauffage)
        return decision.consigne if decision else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Attributs complémentaires (raison, heure, échéances)."""
        decision = self.coordinateur.decisions.get(self._entity_id_chauffage)
        manuelle = self.coordinateur.manuelles.get(self._entity_id_chauffage)
        return {
            "mode_hvac": decision.hvac_mode if decision else None,
            "raison": decision.raison if decision else "Exclu de la gestion",
            "reglage_manuel_jusqua": manuelle.jusqua.isoformat() if manuelle else None,
        }


class CapteurProchaineConsigne(_CapteurDeChauffage):
    """Prochaine consigne du planning et son heure."""

    _attr_icon = "mdi:clock-end"

    def __init__(self, coordinateur: Coordinateur, chauffage: Chauffage) -> None:
        """Prépare l'entité et son nom (nom d'affichage local du chauffage)."""
        super().__init__(coordinateur, chauffage, "prochaine", tr("prochaine consigne"))

    @property
    def native_value(self) -> float | None:
        """Valeur affichée par le capteur."""
        prochaine = self.coordinateur.prochaines.get(self._entity_id_chauffage)
        return prochaine[1] if prochaine else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Attributs complémentaires (raison, heure, échéances)."""
        prochaine = self.coordinateur.prochaines.get(self._entity_id_chauffage)
        return {"heure": prochaine[0].isoformat() if prochaine else None}


class CapteurSurplus(EntiteChauffage, SensorEntity):
    """Surplus solaire mesuré (W) ; équipements activés par la cascade en attributs."""

    _attr_translation_key = "surplus_solaire"
    _unrecorded_attributes = frozenset({"equipements_actifs", "actifs_detail", "puissance_active_w"})
    _attr_icon = "mdi:solar-power-variant"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = "W"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "surplus_solaire")

    @property
    def native_value(self) -> float | None:
        """Surplus en W, ou None si la cascade est désactivée."""
        mesure = self.coordinateur.mesure_surplus
        return arrondir_au_pas(mesure.surplus_w, PAS_SURPLUS_W) if mesure else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Déficit, batterie, détail du calcul et équipements actifs (dans l'ordre d'activation)."""
        mesure = self.coordinateur.mesure_surplus
        config = self.coordinateur.config
        noms = []
        detail = []
        puissance = 0.0
        for cle in self.coordinateur.cascade.actifs:
            if cle in config.chauffages:
                noms.append(self.coordinateur.nom_chauffage(config.chauffages[cle]))
                watts = config.chauffages[cle].solaire.puissance_w
            elif cle in config.relais:
                noms.append(config.relais[cle].nom or cle)
                watts = config.relais[cle].solaire.puissance_w
            else:
                continue
            puissance += watts
            detail.append({"entity_id": cle, "puissance_w": round(watts)})
        # Le détail du calcul (texte qui change à chaque mesure) n'est plus un attribut
        # depuis 0.13.2 : il est dans le panneau et le journal, sans écrire l'historique.
        return {
            "deficit_w": arrondir_au_pas(mesure.deficit_w, PAS_SURPLUS_W) if mesure else None,
            "batterie_ok": mesure.soc_ok if mesure else None,
            "equipements_actifs": noms,
            # Puissance nominale des équipements activés (sert aussi au banc d'essai)
            "puissance_active_w": round(puissance),
            # Détail par équipement (entité, puissance nominale) : le banc d'essai
            # n'ajoute à la consommation simulée que ceux qui chauffent vraiment.
            "actifs_detail": detail,
        }


class CapteurTemperatureMoyenne(EntiteChauffage, SensorEntity):
    """Moyenne des températures actuelles des chauffages actifs (lot 4)."""

    _attr_translation_key = "temperature_moyenne"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "temperature_moyenne")

    @property
    def native_value(self) -> float | None:
        """Moyenne, ou None si aucun thermostat actif ne donne de température."""
        return self.coordinateur.temperature_moyenne()[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Chauffages pris en compte dans la moyenne."""
        return {"chauffages": self.coordinateur.temperature_moyenne()[1]}


class CapteurFinInvite(EntiteChauffage, SensorEntity):
    """Heure de fin du mode Invité en cours (vide hors mode Invité) (lot 4)."""

    _attr_translation_key = "fin_invite"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:account-clock"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "fin_invite")

    @property
    def native_value(self):
        """Fin du mode Invité, ou None."""
        return self.coordinateur.modes.etat(dt_util.now()).invite_fin


class _CapteurStock(EntiteChauffage, SensorEntity):
    """Base des capteurs d'un stock de combustible (pellets, fuel)."""

    _champ = ""  # clé du bilan publiée comme état
    _suffixe = ""

    def __init__(self, coordinateur: Coordinateur, stock: Stock) -> None:
        """Prépare l'entité du stock."""
        super().__init__(coordinateur, f"stock_{stock.id}_{self._suffixe}")
        self._stock_id = stock.id
        self._attr_name = f"{stock.nom} {tr(self._libelle)}"
        self._attr_icon = "mdi:barrel" if stock.energie == "fuel" else "mdi:sack"

    _libelle = ""

    def _bilan(self) -> dict[str, Any] | None:
        """Bilan actuel du stock, ou None s'il n'existe plus."""
        return next((b for b in self.coordinateur.infos_stocks() if b["id"] == self._stock_id), None)

    @property
    def native_value(self) -> Any:
        """Valeur publiée."""
        bilan = self._bilan()
        return bilan.get(self._champ) if bilan else None


class CapteurStockRestant(_CapteurStock):
    """Stock restant (kg, L) ; tout le bilan en attributs."""

    _champ, _suffixe, _libelle = "restant", "restant", n_("restant")
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinateur: Coordinateur, stock: Stock) -> None:
        """Unité du stock."""
        super().__init__(coordinateur, stock)
        self._attr_native_unit_of_measurement = stock.unite

    @property
    def native_value(self) -> Any:
        """Stock restant au pas de publication."""
        bilan = self._bilan()
        return arrondir_au_pas(bilan.get("restant"), PAS_STOCK) if bilan else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Bilan : en sacs, moyenne, autonomie, date d'épuisement, alerte…

        Sans les valeurs qui bougent à chaque calcul (consommation du jour et de la
        saison, coût) : elles ont leurs propres capteurs.
        """
        bilan = dict(self._bilan() or {})
        for cle in ("restant", "consomme_jour", "consomme_saison", "cout_saison"):
            bilan.pop(cle, None)
        return bilan


class CapteurStockAutonomie(_CapteurStock):
    """Jours avant que le stock soit vide, à la consommation moyenne."""

    _champ, _suffixe, _libelle = "autonomie_jours", "autonomie", n_("autonomie")
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = "d"


class CapteurStockACommander(_CapteurStock):
    """Quantité à commander pour finir la saison (en conditionnements s'il y en a)."""

    _suffixe, _libelle = "a_commander", n_("à commander")

    def __init__(self, coordinateur: Coordinateur, stock: Stock) -> None:
        """Unité : le conditionnement (sacs) ou l'unité du stock."""
        super().__init__(coordinateur, stock)
        par_cond = stock.conditionnement_qte > 0 and bool(stock.conditionnement)
        self._champ = "a_commander_cond" if par_cond else "a_commander"
        self._attr_native_unit_of_measurement = f"{stock.conditionnement}s" if par_cond else stock.unite


class CapteurStockConsoJour(_CapteurStock):
    """Consommation du jour (remise à zéro à minuit)."""

    _champ, _suffixe, _libelle = "consomme_jour", "consommation_jour", n_("consommation du jour")
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    @property
    def native_value(self) -> Any:
        """Consommation du jour au pas de publication."""
        bilan = self._bilan()
        return arrondir_au_pas(bilan.get("consomme_jour"), PAS_STOCK) if bilan else None

    def __init__(self, coordinateur: Coordinateur, stock: Stock) -> None:
        """Unité du stock."""
        super().__init__(coordinateur, stock)
        self._attr_native_unit_of_measurement = stock.unite


class CapteurStockCoutSaison(_CapteurStock):
    """Coût de la saison : consommation × prix unitaire."""

    _champ, _suffixe, _libelle = "cout_saison", "cout_saison", n_("coût de la saison")
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"

    @property
    def native_value(self) -> Any:
        """Coût de la saison au pas de publication."""
        bilan = self._bilan()
        return arrondir_au_pas(bilan.get("cout_saison"), PAS_EUROS) if bilan else None


CAPTEURS_STOCK = (
    CapteurStockRestant, CapteurStockAutonomie, CapteurStockACommander,
    CapteurStockConsoJour, CapteurStockCoutSaison,
)


class _CapteurGainSolaire(EntiteChauffage, SensorEntity):
    """Base des capteurs de gains du surplus solaire (valeur lue dans le bilan)."""

    _periode = "jour"
    _champ = "solaire_eur"
    _cle = ""
    _attr_icon = "mdi:solar-power-variant-outline"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, self._cle)

    @property
    def native_value(self) -> float | None:
        """Valeur de la période."""
        return self.coordinateur.infos_solaire()[self._periode][self._champ]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Détail par équipement de la période."""
        bloc = self.coordinateur.infos_solaire()[self._periode]
        prefixe = self._champ.split("_")[0]
        return {"equipements": bloc[f"{prefixe}_equipements"]}


class CapteurSolaireEnergieTotale(_CapteurGainSolaire):
    """Énergie solaire utilisée par la cascade depuis le début (pour le tableau de bord Énergie)."""

    _cle, _attr_translation_key = "solaire_energie_totale", "solaire_energie_totale"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = "kWh"

    @property
    def native_value(self) -> float:
        """kWh cumulés."""
        return self.coordinateur.infos_solaire()["total_kwh"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Prix du kWh en ce moment et couverture solaire du chauffe-eau sur le mois."""
        bilan = self.coordinateur.infos_solaire()
        return {"prix_kwh": bilan.get("prix_kwh"), "couverture_chauffe_eau": bilan.get("couverture_chauffe_eau")}


class CapteurSolaireEnergieJour(_CapteurGainSolaire):
    """Énergie solaire utilisée aujourd'hui (kWh)."""

    _cle, _attr_translation_key, _champ = "solaire_energie_jour", "solaire_energie_jour", "solaire_kwh"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = "kWh"


class CapteurSolaireGainJour(_CapteurGainSolaire):
    """Gain du surplus solaire aujourd'hui (€)."""

    _cle, _attr_translation_key = "solaire_gain_jour", "solaire_gain_jour"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"


class CapteurSolaireGainMois(_CapteurGainSolaire):
    """Gain du surplus solaire ce mois-ci (€)."""

    _cle, _attr_translation_key, _periode = "solaire_gain_mois", "solaire_gain_mois", "mois"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"


class CapteurSolaireGainAnnee(_CapteurGainSolaire):
    """Gain du surplus solaire cette année (€)."""

    _cle, _attr_translation_key, _periode = "solaire_gain_annee", "solaire_gain_annee", "annee"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"


class CapteurCoutRattrapageMois(_CapteurGainSolaire):
    """Coût du rattrapage du chauffe-eau en heures creuses ce mois-ci (€)."""

    _cle, _attr_translation_key, _periode, _champ = "rattrapage_hc_cout_mois", "rattrapage_hc_cout_mois", "mois", "hc_eur"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"
    _attr_icon = "mdi:water-boiler"


class CapteurSurplusPrevu(_CapteurGainSolaire):
    """Surplus solaire prévu pour la prochaine journée solaire (prévision calibrée)."""

    _cle, _attr_translation_key = "surplus_prevu", "surplus_prevu"
    _unrecorded_attributes = frozenset({"heures_production", "source_heures", "conso_maison_kwh"})
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = "kWh"
    _attr_icon = "mdi:weather-sunny-alert"

    @property
    def native_value(self) -> float | None:
        """kWh prévus disponibles pour la cascade."""
        return self.coordinateur.infos_prevision()["surplus_kwh"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Prévision brute, coefficient de calibration, journée concernée."""
        return self.coordinateur.infos_prevision()


class CapteurPrevisionCourte(EntiteChauffage, SensorEntity):
    """Prévision solaire des 4 prochaines heures (0.14.0) ; la courbe n'est pas historisée."""

    _attr_translation_key = "prevision_4h"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = "kWh"
    _attr_icon = "mdi:sun-clock"
    # La courbe 15 min change à chaque minute : visible dans l'état, jamais écrite dans l'historique
    _unrecorded_attributes = frozenset({"courbe", "mesure_w", "facteur", "jours_facteur"})

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "prevision_4h")

    @property
    def native_value(self) -> float | None:
        """kWh attendus dans les 4 prochaines heures (pas de 0,1 kWh)."""
        return arrondir_au_pas(self.coordinateur.prevision_courte.get("kwh_4h"), 0.1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Détail : 1 h, 2 h, indice de ciel, source, courbe."""
        p = self.coordinateur.prevision_courte
        return {
            "kwh_1h": arrondir_au_pas(p.get("kwh_1h"), 0.1),
            "kwh_2h": arrondir_au_pas(p.get("kwh_2h"), 0.1),
            "indice_ciel": arrondir_au_pas(p.get("indice"), 0.05),
            "source": p.get("source"),
            "facteur": p.get("facteur"),
            "jours_facteur": p.get("jours_facteur"),
            "mesure_w": p.get("mesure_w"),
            "courbe": p.get("courbe"),
        }


class CapteurPrecisionPrevision(EntiteChauffage, SensorEntity):
    """Écart moyen de la prévision à +1 h sur 7 jours (0.14.0), en %."""

    _attr_translation_key = "precision_prevision"
    _attr_native_unit_of_measurement = "%"
    _attr_icon = "mdi:target"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "precision_prevision")

    @property
    def native_value(self) -> float | None:
        """Écart moyen (%) entre prévu à +1 h et mesuré."""
        v = self.coordinateur.prevision_courte.get("ecart_1h_pct")
        return None if v is None else round(v)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Écart à +4 h et nombre de jours observés."""
        p = self.coordinateur.prevision_courte
        v4 = p.get("ecart_4h_pct")
        return {"ecart_4h_pct": None if v4 is None else round(v4), "jours": p.get("jours_precision")}


CAPTEURS_SOLAIRE = (
    CapteurSurplusPrevu, CapteurPrevisionCourte, CapteurPrecisionPrevision,
    CapteurSolaireEnergieTotale, CapteurSolaireEnergieJour, CapteurSolaireGainJour,
    CapteurSolaireGainMois, CapteurSolaireGainAnnee, CapteurCoutRattrapageMois,
)

