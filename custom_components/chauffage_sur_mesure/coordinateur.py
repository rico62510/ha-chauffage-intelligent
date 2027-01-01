"""Coordinateur : relie la logique pure aux entités et services de Home Assistant.

Rôle :
* charger et enregistrer la configuration et l'état (redémarrage compris) ;
* recalculer les décisions chaque minute et à chaque changement utile ;
* envoyer aux thermostats uniquement ce qui change ;
* repérer les réglages faits à la main (gardés jusqu'à la plage suivante) ;
* garder un journal des actions, avec leur raison.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TARGET_TEMP_STEP,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    SUN_EVENT_SUNRISE,
    SUN_EVENT_SUNSET,
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STARTED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    Context,
    CoreState,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .const import (
    CLE_RECHARGEMENT,
    CLE_CONFIGURATION,
    CLE_ETAT,
    DELAI_ENTRE_COMMANDES_S,
    DELAI_REACTION_CHANGEMENT_S,
    DELAI_REACTION_SOURCE_S,
    DELAI_RECALCUL_SOLAIRE_S,
    SIGNAL_MISE_A_JOUR,
    VERSION_STOCKAGE,
)
from .logique.conditions import (
    EvaluateurPresence,
    EvaluateurTempExt,
    MesurePersonne,
    SurveillanceChute,
    attente_cycle,
    fin_attente_cycle,
    condition_tempo,
    distance_en_km,
    normaliser_couleur,
)
from .logique.anticipation import HistoriqueRetours, SuiviRapprochement, raison_prechauffage
from .logique.decision import ConsigneManuelle, Decision, EtatThermostat, decider, retenir
from .logique.modeles import Chauffage, Configuration, actionneur_en_marche, normaliser_saison
from .logique.ouvertures import EtatCapteur, SuiviOuvertures
from .logique.solaire import Cascade, Equipement, LissageSurplus, MesureSurplus, mesurer_surplus
from .logique.modes import EFFECTIF_ABSENT, EFFECTIF_ARRET, EFFECTIF_PRESENT, ArretVerrouille, GestionnaireModes
from .logique.energie import (
    OrigineElectricite, SuiviSolaire, SuiviStock, bilan, bilan_solaire, corrections_stock, historique_couts, prix_kwh,
)
from .logique.prevision import SuiviPrevision, report_rattrapage_s, surplus_prevu
from .logique.prevision_courte import (
    SuiviPrevisionCourte,
    courbe_depuis_attribut,
    prevoir,
    puissance_ciel_clair,
)
from .logique.enregistreur import Enregistreur
from .logique.bilan import Bilan, ReleveeMaison, ReleveePiece
from .logique.forcage import Forcage
from .logique import analyse as module_analyse
from .logique import simulation as module_simulation
from .logique.vacances import Vacances, vacances_en_cours
from .logique.quota import (
    CompteurQuotidien,
    commande_cycles,
    creneau_rattrapage,
    debut_rattrapage,
    eligible_cascade,
    rattrapage_hc,
)
from .logique.tempo import (
    ETAT_OK, ETAT_PANNE, SOURCE_API, CacheTempo, heures_creuses as tempo_heures_creuses,
    lire_heure, message_alerte,
)
from .source_tempo import async_lire_service
from .logique.textes import heure as heure_texte, nombre, tr
from .logique.planning import debut_plage_suivante, prochaine_consigne, valider_planning

_LOGGER = logging.getLogger(__name__)

ETATS_INDISPONIBLES = (STATE_UNAVAILABLE, STATE_UNKNOWN)


class Coordinateur:
    """Cœur de l'intégration côté Home Assistant (une seule instance)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Prépare le stockage et l'état en mémoire (rien n'est chargé ici)."""
        self.hass = hass
        self.entry = entry
        self._store_config: Store[dict[str, Any]] = Store(hass, VERSION_STOCKAGE, CLE_CONFIGURATION)
        self._store_etat: Store[dict[str, Any]] = Store(hass, VERSION_STOCKAGE, CLE_ETAT)
        self.config = Configuration()
        self.modes = GestionnaireModes()
        self.manuelles: dict[str, ConsigneManuelle] = {}
        self.decisions: dict[str, Decision | None] = {}
        self.prochaines: dict[str, tuple[datetime, float] | None] = {}
        self.journal: deque[dict[str, str]] = deque(maxlen=200)
        # Journal conservé au redémarrage (écriture regroupée, au plus toutes les 15 s)
        self._store_journal: Store[dict[str, Any]] = Store(hass, VERSION_STOCKAGE, "chauffage_sur_mesure.journal")
        # Enregistreur d'analyse (0.14.0) : fichier séparé, écrit au plus tous les quarts d'heure
        self._store_enregistreur: Store[dict[str, Any]] = Store(
            hass, VERSION_STOCKAGE, "chauffage_sur_mesure.enregistreur"
        )
        # Bilan énergétique (0.14.1) : détail 5 min (31 jours) et bilan heures / jours / événements
        self._store_detail: Store[dict[str, Any]] = Store(hass, VERSION_STOCKAGE, "chauffage_sur_mesure.detail")
        self._store_bilan: Store[dict[str, Any]] = Store(hass, VERSION_STOCKAGE, "chauffage_sur_mesure.bilan")
        self._sauvegardes: dict[str, float] = {}  # fichier -> heure de la dernière sauvegarde
        self._a_sauver: dict[str, tuple[Store, Callable[[], Any]]] = {}  # fichiers à écrire à l'arrêt
        self._nos_contextes: deque[str] = deque(maxlen=500)
        # 0.16.9 : heure de la dernière commande envoyée à chaque thermostat (retours d'appareil)
        self._derniere_commande: dict[str, datetime] = {}
        self._desabonnements: list[Callable[[], None]] = []
        self._desabonnement_thermostats: Callable[[], None] | None = None
        self._verrou = asyncio.Lock()
        self._recalcul_differe: Callable[[], None] | None = None
        # Lot 2 : présence, conditions d'activation et stabilité des décisions
        self._evaluateur_presence = EvaluateurPresence()
        self._evaluateur_temp_ext = EvaluateurTempExt()
        self._chutes = SurveillanceChute()
        self.mesures_personnes: list[MesurePersonne] = []
        self.presence: bool | None = None
        self.tempo: tuple[str | None, bool | None] = (None, None)  # (couleur, heures creuses)
        self.cache_tempo = CacheTempo()  # 0.20.0 : source Tempo intégrée (service en ligne)
        self.en_cycle: set[str] = set()  # 0.21.0 : chauffages retenus par un cycle (carte, sans lire la raison traduite)
        self._lecture_tempo: asyncio.Task | None = None
        self.temperature_exterieure: float | None = None
        self._desabonnement_sources: Callable[[], None] | None = None
        self._desabonnement_interrupteurs: Callable[[], None] | None = None
        # Lot 3 : ouvertures, surplus solaire, anticipation du retour
        self._ouvertures = SuiviOuvertures()
        self.cascade = Cascade()
        self.lissage = LissageSurplus()  # moyenne glissante du surplus (0.13.1)
        self.mesure_surplus: MesureSurplus | None = None
        self.historique_retours = HistoriqueRetours()
        self._rapprochements = SuiviRapprochement()
        self.rapproche: dict[str, bool] = {}
        self._desabonnement_ouvertures: Callable[[], None] | None = None
        self._desabonnement_solaire: Callable[[], None] | None = None
        self._recalcul_solaire: Callable[[], None] | None = None
        self._recalcul_echeance: Callable[[], None] | None = None
        # Échéances des délais en cours, relevées pendant un recalcul (voir _programmer_echeance)
        self._echeances: list[datetime] = []
        # Durée de chauffe quotidienne des relais (cumulus), par entity_id du relais
        self.compteurs: dict[str, CompteurQuotidien] = {}
        self.suivis_stocks: dict[str, SuiviStock] = {}  # énergie : consommation des stocks
        self.suivi_solaire = SuiviSolaire()  # énergie : gains du surplus solaire, coût du rattrapage HC
        # 0.18.0 : origine de l'électricité (réseau, batterie, solaire) et prix réel du kWh
        self.origine = OrigineElectricite()
        self.suivi_prevision = SuiviPrevision()  # prévision solaire : calibration
        self.suivi_courte = SuiviPrevisionCourte()  # prévision courte +4 h et sa précision (0.14.0)
        self.prevision_courte: dict[str, Any] = {}  # dernière prévision courte calculée
        self.enregistreur = Enregistreur()  # enregistreur d'analyse (0.14.0)
        self.bilan = Bilan()  # bilan énergétique (0.14.1)
        self.consignes_prevues: dict[str, float | None] = {}  # consigne sans réglage manuel
        self.sources_consigne: dict[str, str] = {}  # planning, manuelle, absence, ouverture…
        self._stocks_minute: dict[str, float] = {}  # quantité de chaque stock depuis le relevé précédent
        self._aux_minute: dict[str, float] = {}  # électricité auxiliaire (kWh) depuis le relevé précédent
        self._aux_derniers: dict[str, tuple[datetime, float]] = {}  # dernière lecture de chaque compteur
        self._effectif: str | None = None  # mode effectif du dernier recalcul (vacances comprises)
        self.vacances: Vacances | None = None  # période de vacances en cours
        self._desabonnement_chauffe: Callable[[], None] | None = None
        # Relais en marche pour rattraper leur durée quotidienne en heures creuses
        self.rattrapages: set[str] = set()
        # 0.18.1 : début des heures creuses en cours, gardé au redémarrage (le « last_changed »
        # du capteur HC repart de l'heure du redémarrage, ce qui décalait le rattrapage)
        self._hc_debut: datetime | None = None
        self._demarre_a = dt_util.utcnow()  # heure de démarrage de l'intégration
        # 0.18.2 : créneau de rattrapage de la nuit (départ, fin) par relais, et dernier
        # contrôle du garde-fou
        self.creneaux: dict[str, tuple[datetime, datetime]] = {}
        self._controles: dict[str, datetime] = {}
        self.forcages: dict[str, Forcage] = {}  # relais forcés à la demande (0.14.3)
        self._analyses: dict[tuple, dict[str, Any]] = {}  # analyses gardées (0.16.0)

    # ----- Chargement et sauvegarde ---------------------------------------------

    async def async_charger(self) -> None:
        """Relit la configuration et l'état enregistrés."""
        self.config = Configuration.depuis_dict(await self._store_config.async_load())
        etat = await self._store_etat.async_load() or {}
        self.modes = GestionnaireModes.depuis_dict(etat.get("modes"))
        self.manuelles = {
            entity_id: ConsigneManuelle.depuis_dict(donnees)
            for entity_id, donnees in etat.get("manuelles", {}).items()
        }
        self.historique_retours = HistoriqueRetours.depuis_dict(etat.get("retours"))
        self.compteurs = {
            entity_id: CompteurQuotidien.depuis_dict(donnees)
            for entity_id, donnees in etat.get("compteurs", {}).items()
        }
        self.suivis_stocks = {
            cle: SuiviStock.depuis_dict(donnees) for cle, donnees in etat.get("stocks", {}).items()
        }
        self.suivi_solaire = SuiviSolaire.depuis_dict(etat.get("solaire"))
        self.origine = OrigineElectricite.depuis_dict(etat.get("origine"))
        self._hc_debut = dt_util.parse_datetime(etat["hc_debut"]) if etat.get("hc_debut") else None
        self.cache_tempo = CacheTempo.depuis_dict(etat.get("tempo"))
        self.creneaux = {
            e: (d, f) for e, (a, b) in (etat.get("creneaux") or {}).items()
            if (d := dt_util.parse_datetime(a)) and (f := dt_util.parse_datetime(b))
        }
        self.suivi_prevision = SuiviPrevision.depuis_dict(etat.get("prevision"))
        self.suivi_courte = SuiviPrevisionCourte.depuis_dict(etat.get("prevision_courte"))
        self.forcages = {
            e: f for e, d in (etat.get("forcages") or {}).items()
            if isinstance(d, dict) and (f := Forcage.depuis_dict(d)) is not None
        }
        self.enregistreur = Enregistreur.depuis_dict(
            await self._store_enregistreur.async_load(), max(1, self.config.enregistreur_jours)
        )
        self.bilan = Bilan.depuis_dicts(
            await self._store_detail.async_load(), await self._store_bilan.async_load()
        )
        journal = await self._store_journal.async_load() or {}
        self.journal.extend(journal.get("lignes", [])[: self.journal.maxlen])

    async def async_enregistrer_configuration(self) -> None:
        """Écrit la configuration dans le stockage de Home Assistant."""
        await self._store_config.async_save(self.config.vers_dict())

    def _donnees_etat(self) -> dict[str, Any]:
        """État repris au redémarrage : modes, réglages manuels, retours, compteurs des relais."""
        return {
            "modes": self.modes.vers_dict(),
            "manuelles": {e: m.vers_dict() for e, m in self.manuelles.items()},
            "retours": self.historique_retours.vers_dict(),
            "compteurs": {e: c.vers_dict() for e, c in self.compteurs.items()},
            "stocks": {cle: s.vers_dict() for cle, s in self.suivis_stocks.items()},
            "solaire": self.suivi_solaire.vers_dict(),
            "origine": self.origine.vers_dict(),
            "hc_debut": self._hc_debut.isoformat() if self._hc_debut else None,
            "tempo": self.cache_tempo.vers_dict(),
            "creneaux": {e: [d.isoformat(), f.isoformat()] for e, (d, f) in self.creneaux.items()},
            "prevision": self.suivi_prevision.vers_dict(),
            "prevision_courte": self.suivi_courte.vers_dict(),
            "forcages": {e: f.vers_dict() for e, f in self.forcages.items()},
        }

    async def async_enregistrer_etat(self) -> None:
        """Écrit les modes et les réglages manuels en cours (repris au redémarrage)."""
        await self._store_etat.async_save(self._donnees_etat())

    @callback
    def _compter_chauffe_relais(self, maintenant: datetime) -> None:
        """Chauffe-eau : compte le temps en marche du jour et lit l'indicateur d'eau.

        Le temps compté est celui où le relais est en position de marche. Les
        compteurs sont écrits au plus toutes les 60 s (repris au redémarrage,
        sans compter le temps d'arrêt).
        """
        modifie = False
        for relais in self.config.relais.values():
            q = relais.quotidien
            if not (q.actif or q.chauffe_eau):
                self.compteurs.pop(relais.entity_id, None)
                continue
            etat = self.hass.states.get(relais.entity_id)
            en_marche = etat is not None and etat.state == relais.valeur_marche
            depuis = etat.last_changed if etat is not None else None
            compteur = self.compteurs.setdefault(relais.entity_id, CompteurQuotidien())
            avant = (compteur.debut, int(compteur.secondes) // 60, compteur.eau_chaude)
            evenements = compteur.mettre_a_jour(q, maintenant, en_marche, depuis)
            indicateur = self.hass.states.get(q.indicateur) if q.indicateur else None
            evenements += compteur.evaluer_eau(q, indicateur.state if indicateur else None)
            for evenement in evenements:
                self._journaliser(relais.entity_id, evenement)
            if (compteur.debut, int(compteur.secondes) // 60, compteur.eau_chaude) != avant:
                modifie = True
            # Prochain début de journée : remise à zéro à l'heure exacte
            if compteur.debut is not None:
                self._echeances.append(compteur.debut + timedelta(days=1))
        if modifie:
            self._store_etat.async_delay_save(self._donnees_etat, 60)

    @callback
    def _compter_stocks(self, maintenant: datetime) -> None:
        """Énergie : consommation des stocks (pellets, fuel) par leurs consommateurs.

        Écrit au plus toutes les 60 s (reprise au redémarrage, sans compter le temps
        d'arrêt de Home Assistant).
        """
        modifie = False
        for stock in self.config.stocks.values():
            suivi = self.suivis_stocks.setdefault(stock.id, SuiviStock())
            for consommateur in stock.consommateurs:
                lectures: list[tuple[str | None, str | None]] = []
                for source in consommateur.sources():
                    etat = self.hass.states.get(source) if source else None
                    lectures.append((
                        etat.state if etat and etat.state not in ETATS_INDISPONIBLES else None,
                        etat.attributes.get("hvac_action") if etat else None,
                    ))
                premiere = lectures[0] if lectures else (None, None)
                quantite = suivi.mettre_a_jour(
                    consommateur, maintenant, premiere[0], premiere[1], lectures=lectures
                )
                if quantite > 0:  # bilan énergétique : converti en kWh à la minute suivante
                    self._stocks_minute[stock.id] = self._stocks_minute.get(stock.id, 0.0) + quantite
                modifie = modifie or quantite > 0
        for cle in [c for c in self.suivis_stocks if c not in self.config.stocks]:
            del self.suivis_stocks[cle]
        if modifie:
            self._store_etat.async_delay_save(self._donnees_etat, 60)

    def _lire_vacances(self, maintenant: datetime) -> Vacances | None:
        """Période de vacances en cours (calendrier ou périodes saisies), ou None."""
        reglages = self.config.vacances
        calendrier = None
        if reglages.actif and reglages.source == "calendrier" and reglages.entite_calendrier:
            etat = self.hass.states.get(reglages.entite_calendrier)
            calendrier = (etat.state, dict(etat.attributes)) if etat else None
        return vacances_en_cours(reglages, dt_util.as_local(maintenant), calendrier)

    @callback
    def _compter_prevision(self, maintenant: datetime) -> None:
        """Calibration : production possible mesurée et prévision du jour relevée le matin."""
        p = self.config.prevision
        if not p.actif:
            return
        self.suivi_prevision.mettre_a_jour(
            dt_util.as_local(maintenant),
            self._lire_nombre(p.entite_production_possible) if p.entite_production_possible else None,
            self._lire_nombre(p.entite_prevision_jour) if p.entite_prevision_jour else None,
        )
        self._store_etat.async_delay_save(self._donnees_etat, 300)

    def _prevoir_court_terme(self, maintenant: datetime) -> None:
        """Prévision courte (+4 h) : mesure, indice de ciel clair, courbe météo, précision."""
        pc = self.config.prevision_courte
        if not pc.actif:
            self.prevision_courte = {}
            return
        utc = dt_util.as_utc(maintenant)
        lat, lon = self.hass.config.latitude, self.hass.config.longitude
        entite = self.config.prevision.entite_production_possible or self.config.reglages.solaire.entite_production
        mesure = self._lire_nombre(entite) if entite else None
        if mesure is not None:
            if self._unite(entite) == "kW":
                mesure *= 1000
            clair = puissance_ciel_clair(lat, lon, utc, pc.inclinaison, pc.orientation, pc.puissance_crete_w)
            self.suivi_courte.ajouter_mesure(utc, max(0.0, mesure), clair, pc.puissance_crete_w)
        facteur, jours_facteur = self.suivi_courte.facteur(utc.date())
        courbe: dict[datetime, float] = {}
        for source in (pc.entite_courbe, pc.entite_courbe_demain):
            etat = self.hass.states.get(source) if source else None
            if etat is not None:
                courbe.update(courbe_depuis_attribut(etat.attributes.get("watts")))
        prevision = prevoir(
            pc, lat, lon, utc, self.suivi_courte.indice_mesure(facteur), facteur, courbe
        )
        self.suivi_courte.verifier(utc)
        self.suivi_courte.memoriser(utc, prevision)
        ecart_1h, jours_1h = self.suivi_courte.ecart(utc.date(), 1)
        ecart_4h, jours_4h = self.suivi_courte.ecart(utc.date(), 4)
        prevision.update({
            "jours_facteur": jours_facteur,
            "ecart_1h_pct": ecart_1h, "ecart_4h_pct": ecart_4h, "jours_precision": max(jours_1h, jours_4h),
            "mesure_w": None if mesure is None else round(mesure),
        })
        self.prevision_courte = prevision

    def _enregistrer_minute(self, maintenant: datetime) -> None:
        """Enregistreur d'analyse : une ligne par minute (sauvegarde au plus tous les 15 min)."""
        if self.config.enregistreur_jours <= 0:
            return
        self.enregistreur.duree_jours = self.config.enregistreur_jours
        r = self.config.reglages.solaire
        m = self.mesure_surplus
        pc = self.prevision_courte
        ajoute = self.enregistreur.ajouter(dt_util.as_local(maintenant), {
            "production_w": self._lire_nombre(r.entite_production) if r.entite_production else None,
            "consommation_w": self._lire_nombre(r.entite_consommation) if r.entite_consommation else None,
            "batterie_w": self._lire_nombre(r.entite_batterie_puissance) if r.entite_batterie_puissance else None,
            "soc_pct": self._lire_nombre(r.entite_batterie_soc) if r.entite_batterie_soc else None,
            "surplus_w": getattr(self, "mesure_instantanee", None).surplus_w if getattr(self, "mesure_instantanee", None) else None,
            "surplus_lisse_w": m.surplus_w if m else None,
            "deficit_lisse_w": m.deficit_w if m else None,
            "actifs": list(self.cascade.actifs),
            "prix_kwh": self.prix_kwh_actuel(),
            "mode": self.modes.etat(maintenant).effectif if hasattr(self, "modes") else None,
            "prevision_1h_kwh": pc.get("kwh_1h"),
            "prevision_4h_kwh": pc.get("kwh_4h"),
            "indice_ciel": pc.get("indice"),
        })
        if ajoute:
            self._sauver_differe(self._store_enregistreur, self.enregistreur.vers_dict, "enregistreur", 900)

    def _sauver_differe(self, store: Store, donnees: Callable[[], Any], cle: str, intervalle: float) -> None:
        """Sauvegarde au plus une fois par ``intervalle`` secondes ; ce qui reste en mémoire
        est écrit à l'arrêt de Home Assistant (voir ``_sauver_tout``)."""
        maintenant = dt_util.utcnow().timestamp()
        self._a_sauver[cle] = (store, donnees)
        derniere = self._sauvegardes.get(cle)
        if derniere is None or maintenant - derniere >= intervalle:
            store.async_delay_save(donnees, 5)
            self._sauvegardes[cle] = maintenant

    async def _sauver_tout(self, _event: Event | None = None) -> None:
        """Écrit tout de suite les fichiers d'analyse (arrêt de Home Assistant, déchargement)."""
        for store, donnees in list(self._a_sauver.values()):
            await store.async_save(donnees())

    def _puissance_electrique(self, entity_id: str) -> tuple[float | None, bool]:
        """(puissance électrique en W ou None si inconnue, en chauffe) d'un chauffage.

        Capteur de puissance (réglage Électricité, sinon participation solaire) ;
        sinon puissance déclarée quand il chauffe ; None pour un appareil non électrique.
        """
        etat = self.hass.states.get(entity_id)
        if etat is None or etat.state in ETATS_INDISPONIBLES:
            return None, False
        chauffage = self.config.chauffages.get(entity_id)
        appareil = next((a for a in self.config.electricite.appareils if a.entity_id == entity_id), None)
        action = etat.attributes.get("hvac_action")
        chauffe = etat.state != "off" and (action == "heating" if action is not None else True)
        actionneur = chauffage.actionneur if chauffage else None
        if chauffe and actionneur is not None and actionneur.entity_id:
            etat_act = self.hass.states.get(actionneur.entity_id)
            chauffe = etat_act is not None and etat_act.state == actionneur.valeur_marche
        capteur = (appareil.entite_puissance if appareil else "") or (
            chauffage.solaire.entite_puissance if chauffage else "")
        if capteur:
            mesure = self._lire_nombre(capteur)
            if mesure is not None:
                watts = max(0.0, mesure * (1000 if self._unite(capteur) == "kW" else 1))
                return watts, watts > 20 or chauffe
        if appareil is not None:
            return (appareil.puissance_w if chauffe else 0.0), chauffe
        return None, chauffe

    def temperature_piece(self, piece) -> float | None:
        """Température de référence d'une pièce : capteur ou thermostat choisi, sinon moyenne
        des températures lues par ses chauffages."""
        def lire(entity_id: str) -> float | None:
            etat = self.hass.states.get(entity_id)
            if etat is None:
                return None
            if entity_id.startswith("climate."):
                valeur = etat.attributes.get("current_temperature")
                return float(valeur) if isinstance(valeur, (int, float)) else None
            return self._lire_nombre(entity_id)
        if piece.temperature:
            return lire(piece.temperature)
        valeurs = [v for v in (lire(e) for e in piece.chauffages) if v is not None]
        return round(sum(valeurs) / len(valeurs), 2) if valeurs else None

    def zones_chauffages(self) -> dict[str, str | None]:
        """Zone Home Assistant de chaque chauffage géré (entité, sinon son appareil)."""
        entites = er.async_get(self.hass)
        appareils = dr.async_get(self.hass)
        zones = ar.async_get(self.hass)
        resultat: dict[str, str | None] = {}
        for entity_id, chauffage in self.config.chauffages.items():
            if chauffage.exclu:
                continue
            entree = entites.async_get(entity_id)
            zone_id = entree.area_id if entree else None
            if zone_id is None and entree is not None and entree.device_id:
                appareil = appareils.async_get(entree.device_id)
                zone_id = appareil.area_id if appareil else None
            zone = zones.async_get_area(zone_id) if zone_id else None
            resultat[entity_id] = zone.name if zone else None
        return resultat

    def _lire_auxiliaires(self, maintenant: datetime) -> float:
        """Électricité auxiliaire (prise du poêle…) : compteur en kWh (écart entre deux
        lectures) ou puissance en W (intégrée). Ajoute les kWh à la minute ; renvoie la
        puissance actuelle totale (W), retirée de l'électroménager."""
        puissance = 0.0
        for aux in self.config.bilan.auxiliaires:
            entite = aux.get("entite")
            valeur = self._lire_nombre(entite) if entite else None
            if valeur is None:
                continue
            unite = (self._unite(entite) or "").strip()
            precedent = self._aux_derniers.get(entite)
            self._aux_derniers[entite] = (maintenant, valeur)
            if precedent is None:
                continue
            duree_h = (maintenant - precedent[0]).total_seconds() / 3600
            if duree_h <= 0 or duree_h > 0.25:
                continue
            if unite in ("kWh", "Wh", "MWh"):
                echelle = {"kWh": 1.0, "Wh": 0.001, "MWh": 1000.0}[unite]
                kwh = (valeur - precedent[1]) * echelle
                if not 0 <= kwh < 5:  # remise à zéro du compteur, ou saut aberrant
                    continue
            else:  # puissance (W ou kW) : intégrée sur l'intervalle
                kwh = max(0.0, precedent[1] * (1 if unite == "kW" else 0.001)) * duree_h
            self._aux_minute[entite] = self._aux_minute.get(entite, 0.0) + kwh
            # Coûts (carte « Coûts ») : électricité auxiliaire au prix du moment (0.16.4)
            self.suivi_solaire.ajouter_energie(
                dt_util.as_local(maintenant).date(), "auxiliaire", entite, kwh, self.prix_kwh_reel()
            )
            # 0.18.0 : part venue du solaire ou de la batterie = économie
            part, gain = self._economie_origine()
            if part > 0 and gain is not None:
                self.suivi_solaire.ajouter_energie(
                    dt_util.as_local(maintenant).date(), "solaire", entite, kwh * part, gain)
            puissance += kwh * 1000 / duree_h
        return puissance

    def _electromenager_w(self, pieces: dict[str, ReleveePiece], aux_w: float) -> float | None:
        """Consommation de la maison hors chauffage, chauffe-eau et auxiliaires (W) : presque
        toute cette électricité finit en chaleur dans la maison (apports gratuits)."""
        rb = self.config.bilan
        entite = rb.entite_conso_maison or self.config.reglages.solaire.entite_consommation
        conso = self._lire_nombre(entite) if entite else None
        if conso is None:
            return None
        if self._unite(entite) == "kW":
            conso *= 1000
        chauffage = sum(p.elec_w or 0.0 for p in pieces.values())
        relais = 0.0
        for e, r in self.config.relais.items():
            etat = self.hass.states.get(e)
            if etat is not None and etat.state == r.valeur_marche:
                mesure = self._puissance_reelle(e, r.solaire)
                relais += mesure if mesure is not None else r.solaire.puissance_w
        return max(0.0, conso - chauffage - relais - aux_w)

    def _production_w(self, rb) -> float | None:
        """Production solaire (W) : indicateur d'ensoleillement pour les apports par les vitres."""
        entite = (rb.entite_production or self.config.prevision.entite_production_possible
                  or self.config.reglages.solaire.entite_production)
        valeur = self._lire_nombre(entite) if entite else None
        if valeur is None:
            return None
        return max(0.0, valeur * (1000 if self._unite(entite) == "kW" else 1))

    def _bilan_minute(self, maintenant: datetime) -> None:
        """Bilan énergétique : relevé de la minute (pièces, maison, stocks)."""
        rb = self.config.bilan
        if not rb.actif:
            self._stocks_minute = {}
            return
        pieces: dict[str, ReleveePiece] = {}
        for entity_id, chauffage in self.config.chauffages.items():
            if chauffage.exclu:
                continue
            etat = self.hass.states.get(entity_id)
            if etat is None:
                continue
            elec_w, chauffe = self._puissance_electrique(entity_id)
            # 0.18.7 : zone d'un poêle multizone. Le thermostat de chaque zone publie l'état
            # du poêle (commun aux zones) : la zone ne chauffe que pendant sa propre demande,
            # et sa demande ne compte que pendant que le poêle chauffe.
            entite_demande = rb.demandes.get(entity_id)
            demande = False
            if entite_demande:
                etat_demande = self.hass.states.get(entite_demande)
                demande = etat_demande is not None and etat_demande.state == "on" and chauffe
                chauffe = demande
            consigne = etat.attributes.get(ATTR_TEMPERATURE) if etat.state not in ("off", *ETATS_INDISPONIBLES) else None
            t_int = etat.attributes.get("current_temperature")
            pieces[entity_id] = ReleveePiece(
                t_int=float(t_int) if isinstance(t_int, (int, float)) else None,
                consigne_prevue=self.consignes_prevues.get(entity_id),
                consigne=float(consigne) if isinstance(consigne, (int, float)) else None,
                elec_w=elec_w,
                solaire=entity_id in self.cascade.actifs,
                chauffe=chauffe,
                fenetre=bool(ouverts := [
                    o for o in chauffage.ouvertures if (e := self.hass.states.get(o)) is not None and e.state == "on"
                ]),
                capteurs_ouverts=ouverts,
                source=self.sources_consigne.get(entity_id, "autre"),
                rendement=rb.rendements_chauffages.get(entity_id, 1.0),
                demande=demande,
            )
        stocks = {
            cle: (self.config.stocks[cle].energie, q)
            for cle, q in self._stocks_minute.items() if cle in self.config.stocks
        }
        aux_w = self._lire_auxiliaires(maintenant)
        maison = ReleveeMaison(
            aux_kwh=dict(self._aux_minute),
            electromenager_w=self._electromenager_w(pieces, aux_w),
            pv_w=self._production_w(rb),
            occupants=sum(1 for m in self.mesures_personnes if m.present) if self.mesures_personnes else None,
            pieces_t={piece.id: self.temperature_piece(piece) for piece in rb.pieces},
            t_ext=self.temperature_exterieure,
            mode=self._effectif,
            tempo=self.tempo[0] if self.tempo else None,
            heures_creuses=self.tempo[1] if self.tempo else None,
            prix_kwh=self.prix_kwh_reel(),
            stocks=stocks,
        )
        ferme = self.bilan.ajouter(dt_util.as_local(maintenant), maison, pieces, rb)
        if ferme["pris"]:
            self._stocks_minute = {}  # relevé pris : les quantités sont rangées
            self._aux_minute = {}
        else:
            return  # deuxième recalcul dans la même minute : rien de nouveau
        if ferme["detail"]:
            self._sauver_differe(self._store_detail, self.bilan.detail_vers_dict, "detail", 1800)
        self._sauver_differe(self._store_bilan, self.bilan.bilan_vers_dict, "bilan", 900)

    def infos_prevision(self) -> dict[str, Any]:
        """Prévision de la prochaine journée solaire : avant midi, aujourd'hui ; sinon demain."""
        p = self.config.prevision
        maintenant = dt_util.now()
        coefficient, jours = self.suivi_prevision.coefficient(maintenant.date())
        # Prochaine journée solaire : la nuit avant minuit, c'est demain ; après minuit, aujourd'hui
        entite = p.entite_prevision_jour if maintenant.hour < 12 else p.entite_prevision_demain
        prevision = self._lire_nombre(entite) if entite else None
        jour = maintenant.date() if maintenant.hour < 12 else maintenant.date() + timedelta(days=1)
        heures, source_heures = self._duree_production(jour)
        surplus = surplus_prevu(p, prevision, coefficient, heures)
        return {
            "actif": p.actif, "prevision_kwh": prevision, "coefficient": round(coefficient, 2),
            "jours_calibration": jours, "surplus_kwh": None if surplus is None else round(surplus, 2),
            "journee": "aujourd'hui" if maintenant.hour < 12 else "demain",
            "heures_production": None if heures is None else round(heures, 1),
            "source_heures": source_heures,  # mesure | soleil | None
            "conso_maison_kwh": round(p.conso_journee_kwh(heures), 2),
        }

    def _duree_production(self, jour) -> tuple[float | None, str | None]:
        """Durée de production de la journée solaire visée (heures) et sa source.

        Mesurée sur le capteur de production possible (médiane des derniers jours) ;
        sans mesure, durée du jour entre le lever et le coucher du soleil.
        """
        heures, _jours = self.suivi_prevision.duree_production(dt_util.now().date())
        if heures is not None:
            return heures, "mesure"
        lever = get_astral_event_date(self.hass, SUN_EVENT_SUNRISE, jour)
        coucher = get_astral_event_date(self.hass, SUN_EVENT_SUNSET, jour)
        if lever is None or coucher is None:
            return None, None
        return max(0.0, (coucher - lever).total_seconds() / 3600), "soleil"

    def _report_prevision_s(self, relais, compteur) -> float:
        """Secondes du rattrapage de cette nuit reportées sur le solaire prévu."""
        p = self.config.prevision
        if not p.actif or compteur is None:
            return 0.0
        infos = self.infos_prevision()
        return report_rattrapage_s(
            p, infos["surplus_kwh"], relais.solaire.puissance_w, relais.quotidien.duree_h,
            compteur.restant_s(relais.quotidien),
        )

    def prix_electricite(self):
        """Réglages de prix, avec les tarifs Tempo du service en ligne s'ils sont choisis (0.20.0)."""
        prix = self.config.electricite
        t = self.config.reglages.tempo
        if t.source == SOURCE_API and t.prix_auto and self.cache_tempo.tarifs:
            tarifs = {c: {**p, **self.cache_tempo.tarifs.get(c, {})} for c, p in prix.tarifs.items()}
            return replace(prix, tarifs=tarifs)
        return prix

    def prix_kwh_actuel(self) -> float | None:
        """Prix du kWh en ce moment : capteur de prix, grille Tempo (saisie ou du service) ou prix de base."""
        prix = self.prix_electricite()
        capteur = self.hass.states.get(prix.entite_prix) if prix.entite_prix else None
        return prix_kwh(prix, self.tempo[0], self.tempo[1], capteur.state if capteur else None)

    def _puissance_w(self, entite: str) -> float | None:
        """Puissance d'un capteur en W (convertit les kW), None si illisible."""
        if not entite:
            return None
        valeur = self._lire_nombre(entite)
        if valeur is None:
            return None
        return valeur * (1000 if self._unite(entite) == "kW" else 1)

    def _prix_defaut_batterie(self, prix: float | None) -> float | None:
        """Prix supposé de l'énergie en batterie tant qu'aucune charge n'a été suivie :
        les heures creuses de la couleur du jour (la batterie se recharge la nuit)."""
        couleur = self.tempo[0] if self.tempo else None
        hc = self.prix_electricite().tarifs.get(couleur, {}).get("hc") if couleur else None
        return hc or prix

    def _mettre_a_jour_origine(self, maintenant: datetime) -> None:
        """Origine de l'électricité en ce moment (0.18.0) : réseau, batterie, solaire."""
        el = self.config.electricite
        if not (el.entite_batterie or el.entite_pv):
            self.origine.parts = {"reseau": 1.0, "batterie": 0.0, "solaire": 0.0}
            return
        prix = self.prix_kwh_actuel()
        reseau = self._puissance_w(el.entite_reseau)
        batterie = self._puissance_w(el.entite_batterie) or 0.0
        pv = self._puissance_w(el.entite_pv) or 0.0
        if reseau is None:
            # Sans capteur réseau : la consommation non couverte par le solaire et la batterie
            # est supposée venir du réseau ; seules les parts solaire et batterie sont connues.
            reseau = 0.0
        self.origine.mettre_a_jour(maintenant, reseau, batterie, pv, prix, self._prix_defaut_batterie(prix))

    def prix_kwh_reel(self) -> float | None:
        """Prix réel du kWh consommé en ce moment (0.18.0) : réseau au prix du moment,
        batterie au prix moyen de son énergie stockée (pertes comprises), solaire gratuit."""
        prix = self.prix_kwh_actuel()
        el = self.config.electricite
        if not (el.entite_batterie or el.entite_pv):
            return prix
        return self.origine.prix_effectif(prix, el.rendement_batterie, self._prix_defaut_batterie(prix))

    def _economie_origine(self) -> tuple[float, float | None]:
        """(part de la consommation venue du solaire ou de la batterie, économie par kWh de
        cette part par rapport au prix du réseau du moment)."""
        prix = self.prix_kwh_actuel()
        reel = self.prix_kwh_reel()
        part = 1.0 - self.origine.parts.get("reseau", 1.0)
        if prix is None or reel is None or part <= 0:
            return 0.0, None
        return part, (prix - reel) / part

    def infos_origine(self) -> dict[str, Any]:
        """Origine de l'électricité et prix réel en ce moment (panneau)."""
        el = self.config.electricite
        prix = self.prix_kwh_actuel()
        return {
            "actif": bool(el.entite_batterie or el.entite_pv),
            "parts": {k: round(v, 3) for k, v in self.origine.parts.items()},
            "prix_reseau": prix,
            "prix_reel": self.prix_kwh_reel(),
            "prix_batterie": self.origine.prix_batterie(el.rendement_batterie, self._prix_defaut_batterie(prix)),
            "stock_kwh": round(self.origine.stock_kwh, 2),
        }

    @callback
    def _compter_solaire(self, maintenant: datetime) -> None:
        """Gains du surplus solaire : énergie utilisée par les équipements que la cascade a
        activés et qui chauffent vraiment, valorisée au prix du kWh du moment ; le
        rattrapage du chauffe-eau en heures creuses est compté à part, comme un coût.

        Puissance : capteur de puissance de l'équipement s'il est réglé, sinon sa
        puissance déclarée, seulement quand il chauffe (thermostat en chauffe ; relais
        en marche et eau pas encore chaude).
        """
        prix = self.prix_kwh_actuel()
        self._mettre_a_jour_origine(maintenant)
        reel = self.prix_kwh_reel()
        part, gain = self._economie_origine()
        utilisations: dict[str, Any] = {}

        def couts(watts: float, categorie: str) -> list[tuple[float, str, float | None]]:
            """Coût au prix réel (0.18.0) et, pour la part solaire ou batterie, l'économie."""
            lignes = [(watts, categorie, reel)]
            if part > 0 and gain is not None:
                lignes.append((watts * part, "solaire", gain))
            return lignes

        def puissance(participation, chauffe: bool) -> float:
            if participation.entite_puissance:
                mesure = self._lire_nombre(participation.entite_puissance)
                if mesure is not None:
                    return max(0.0, mesure * (1000 if self._unite(participation.entite_puissance) == "kW" else 1))
            return participation.puissance_w if chauffe else 0.0

        for cle in self.cascade.actifs:
            etat = self.hass.states.get(cle)
            if etat is None:
                continue
            if cle in self.config.chauffages:
                action = etat.attributes.get("hvac_action")
                chauffe = action is None or action == "heating"  # sans hvac_action : actif = chauffe
                watts = puissance(self.config.chauffages[cle].solaire, chauffe)
            elif cle in self.config.relais:
                relais = self.config.relais[cle]
                compteur = self.compteurs.get(cle)
                chauffe = etat.state == relais.valeur_marche and not (compteur and compteur.eau_chaude)
                watts = puissance(relais.solaire, chauffe)
            else:
                continue
            if watts > 0:
                utilisations[cle] = (watts, "solaire", prix)
        for cle in self.forcages:
            relais = self.config.relais.get(cle)
            etat = self.hass.states.get(cle)
            if relais is None or etat is None or cle in utilisations:
                continue
            mesure = self._puissance_reelle(cle, relais.solaire)
            watts = mesure if mesure is not None else puissance(relais.solaire, etat.state == relais.valeur_marche)
            if watts > 0:
                utilisations[cle] = couts(watts, "force")
        for cle in self.rattrapages:
            relais = self.config.relais.get(cle)
            etat = self.hass.states.get(cle)
            if relais is None or etat is None or cle in utilisations:
                continue
            watts = puissance(relais.solaire, etat.state == relais.valeur_marche)
            if watts > 0:
                utilisations[cle] = couts(watts, "hc")
        # Chauffages électriques sur le réseau (hors énergie solaire déjà comptée) : coût
        for appareil in self.config.electricite.appareils:
            cle = appareil.entity_id
            etat = self.hass.states.get(cle)
            if etat is None or cle in utilisations or etat.state in ETATS_INDISPONIBLES:
                continue
            action = etat.attributes.get("hvac_action")
            chauffe = etat.state != "off" and (action == "heating" if action is not None else True)
            chauffage = self.config.chauffages.get(cle)
            actionneur = chauffage.actionneur if chauffage else None
            if chauffe and actionneur is not None and actionneur.entity_id:
                # Fil pilote : ne chauffe que si l'actionneur est en position de marche
                etat_act = self.hass.states.get(actionneur.entity_id)
                chauffe = etat_act is not None and etat_act.state == actionneur.valeur_marche
            if appareil.entite_puissance:
                mesure = self._lire_nombre(appareil.entite_puissance)
                watts = (mesure or 0.0) * (1000 if self._unite(appareil.entite_puissance) == "kW" else 1)
            else:
                watts = appareil.puissance_w if chauffe else 0.0
            if watts > 0:
                utilisations[cle] = couts(watts, "chauffage")
        if self.suivi_solaire.mettre_a_jour(maintenant, utilisations):
            self._store_etat.async_delay_save(self._donnees_etat, 60)

    def _unite(self, entity_id: str) -> str | None:
        """Unité de mesure d'une entité."""
        etat = self.hass.states.get(entity_id)
        return etat.attributes.get("unit_of_measurement") if etat else None

    def infos_solaire(self) -> dict[str, Any]:
        """Bilan des gains du surplus solaire (panneau, carte, capteurs)."""
        noms = {e: self.nom_chauffage(c) for e, c in self.config.chauffages.items()}
        for e, r in self.config.relais.items():
            etat = self.hass.states.get(e)
            noms[e] = r.nom or (etat.name if etat else e)
        chauffe_eau = next((e for e, r in self.config.relais.items() if r.quotidien.chauffe_eau), None)
        bilan_s = bilan_solaire(self.suivi_solaire, dt_util.now().date(), noms, chauffe_eau)
        bilan_s["prix_kwh"] = self.prix_kwh_actuel()
        return bilan_s

    def historique_couts(self, periode: str) -> dict[str, Any]:
        """Coûts par jour ou par mois (vue « Coûts » de la carte)."""
        stocks = [(st, self.suivis_stocks.get(st.id, SuiviStock())) for st in self.config.stocks.values()]
        return historique_couts(self.suivi_solaire, stocks, dt_util.now().date(), periode)

    def infos_stocks(self) -> list[dict[str, Any]]:
        """Bilan de chaque stock (panneau, carte, capteurs)."""
        aujourd_hui = dt_util.now().date()
        return [
            bilan(stock, self.suivis_stocks.get(stock.id, SuiviStock()), aujourd_hui)
            for stock in self.config.stocks.values()
        ]

    def infos_quotidien(self) -> dict[str, dict[str, Any]]:
        """Durée de chauffe du jour de chaque relais concerné (panneau, carte, capteur)."""
        infos: dict[str, dict[str, Any]] = {}
        for relais in self.config.relais.values():
            q = relais.quotidien
            compteur = self.compteurs.get(relais.entity_id)
            if not (q.actif or q.chauffe_eau) or compteur is None:
                continue
            indicateur = self.hass.states.get(q.indicateur) if q.indicateur else None
            infos[relais.entity_id] = {
                "indicateur": indicateur.state if indicateur else None,
                "rattrapage_a_partir": (
                    debut.isoformat()
                    if (debut := debut_rattrapage(q, self._hc_depuis())) and q.decalage_hc_min > 0
                    else None
                ),
                "heures": round(compteur.heures(), 2),
                "duree_h": q.duree_h,
                "atteint": compteur.atteint(q),
                "eau_chaude": compteur.eau_chaude,
                "rattrapage": relais.entity_id in self.rattrapages,
                "creneau": [x.isoformat() for x in self.creneaux[relais.entity_id]]
                if relais.entity_id in self.creneaux else None,
                "debut_journee": compteur.debut.isoformat() if compteur.debut else None,
            }
        return infos

    # ----- Démarrage et arrêt ------------------------------------------------------

    async def async_demarrer(self) -> None:
        """Abonnements : chaque minute, saison, thermostats ; premier calcul."""
        self._desabonnements.append(
            async_track_time_change(self.hass, self._sur_minute, second=5)
        )
        # Analyse de nuit (0.16.0) : les 7 derniers jours, prête le matin
        self._desabonnements.append(
            async_track_time_change(self.hass, self._analyse_de_nuit, hour=3, minute=7, second=0)
        )
        self._suivre_thermostats()
        self._suivre_sources()
        # Fichiers d'analyse : écriture finale à l'arrêt de Home Assistant
        self._desabonnements.append(
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, self._sauver_tout)
        )

        if self.hass.state is CoreState.running:
            await self.async_recalculer(tr("Démarrage de l'intégration"))
        else:
            async def _au_demarrage(_event: Event) -> None:
                """Premier calcul une fois Home Assistant complètement démarré."""
                await self.async_recalculer(tr("Démarrage de Home Assistant"))

            self._desabonnements.append(
                self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _au_demarrage)
            )

    @callback
    def async_arreter(self) -> None:
        """Annule tous les abonnements et le recalcul différé (déchargement)."""
        if self._lecture_tempo is not None and not self._lecture_tempo.done():
            self._lecture_tempo.cancel()  # 0.20.0 : lecture du service Tempo en cours
        if self._recalcul_differe is not None:
            self._recalcul_differe()
            self._recalcul_differe = None
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()
        # Fichiers d'analyse : ce qui est encore en mémoire est écrit (rechargement, mise à jour)
        for store, donnees in self._a_sauver.values():
            store.async_delay_save(donnees, 0)
        for attribut in (
            "_desabonnement_thermostats",
            "_desabonnement_sources",
            "_desabonnement_interrupteurs",
            "_desabonnement_ouvertures",
            "_desabonnement_solaire",
            "_recalcul_solaire",
            "_recalcul_echeance",
        ):
            desabonner = getattr(self, attribut)
            if desabonner:
                desabonner()
                setattr(self, attribut, None)

    @callback
    def _suivre_sources(self) -> None:
        """(Re)suit la saison, Tempo, la température extérieure, la présence et les interrupteurs."""
        for attribut in (
            "_desabonnement_sources",
            "_desabonnement_interrupteurs",
            "_desabonnement_ouvertures",
            "_desabonnement_solaire",
            "_desabonnement_chauffe",
        ):
            desabonner = getattr(self, attribut)
            if desabonner:
                desabonner()
                setattr(self, attribut, None)
        r = self.config.reglages
        sources = {
            r.entite_saison, r.entite_tempo_couleur, r.entite_tempo_hc, r.entite_temp_ext,
            r.entite_heure_simulee,
        }
        for personne in r.personnes:
            sources.add(personne.entity_id)
            if personne.capteur_distance:
                sources.add(personne.capteur_distance)
        sources.discard("")
        self._desabonnement_sources = async_track_state_change_event(
            self.hass, sorted(sources), self._sur_changement_source
        )
        # Capteurs du surplus solaire : recalcul au plus toutes les 10 s
        # (voir _sur_changement_solaire), en plus de la vérification de chaque minute.
        sol = r.solaire
        capteurs_solaires = sorted(
            {
                sol.entite_reseau, sol.entite_production, sol.entite_consommation,
                sol.entite_batterie_puissance, sol.entite_batterie_soc, sol.entite_autorisation,
            }
            - {""}
        )
        if sol.actif and capteurs_solaires:
            self._desabonnement_solaire = async_track_state_change_event(
                self.hass, capteurs_solaires, self._sur_changement_solaire
            )
        # Chauffe-eau : relais lui-même (temps en marche à la seconde près) et
        # indicateur de température d'eau.
        suivis_relais = sorted(
            ({
                e
                for relais in self.config.relais.values()
                if relais.quotidien.actif or relais.quotidien.chauffe_eau
                for e in (relais.entity_id, relais.quotidien.indicateur)
            }
            | {
                e
                for stock in self.config.stocks.values()
                for c in stock.consommateurs
                for e in c.sources()
            })
            - {""}
        )
        if suivis_relais:
            self._desabonnement_chauffe = async_track_state_change_event(
                self.hass, suivis_relais, self._sur_changement_source
            )
        # Capteurs d'ouverture : recalcul 3 s après un changement (les délais
        # X et Y sont ensuite vérifiés à chaque minute).
        ouvertures = sorted({e for c in self.config.chauffages.values() for e in c.ouvertures})
        if ouvertures and r.ouvertures.actif:
            self._desabonnement_ouvertures = async_track_state_change_event(
                self.hass, ouvertures, self._sur_changement_source
            )
        interrupteurs = [i.entity_id for i in r.interrupteurs]
        if interrupteurs:
            desabonner_changements = async_track_state_change_event(
                self.hass, interrupteurs, self._sur_interrupteur
            )
            listes = [e for e in interrupteurs if e.split(".", 1)[0] in ("select", "input_select")]
            desabonner_listes = (
                async_track_state_report_event(self.hass, listes, self._sur_interrupteur_reconfirme)
                if listes
                else None
            )

            def _desabonner() -> None:
                """Retire les deux suivis des interrupteurs."""
                desabonner_changements()
                if desabonner_listes:
                    desabonner_listes()

            self._desabonnement_interrupteurs = _desabonner

    @callback
    def _suivre_thermostats(self) -> None:
        """(Re)suit les changements des thermostats configurés."""
        if self._desabonnement_thermostats:
            self._desabonnement_thermostats()
            self._desabonnement_thermostats = None
        entites = list(self.config.chauffages)
        if entites:
            self._desabonnement_thermostats = async_track_state_change_event(
                self.hass, entites, self._sur_changement_thermostat
            )

    # ----- Déclencheurs ------------------------------------------------------------

    @callback
    def _recalculer_bientot(self, delai: float = DELAI_REACTION_CHANGEMENT_S) -> None:
        """Recalcul différé après un changement extérieur.

        Thermostats : 3 s, pour laisser le thermostat finir d'appliquer la
        commande qu'il vient de recevoir. Sources (présence, Tempo, saison,
        ouvertures…) : 1 s. Plusieurs changements rapprochés ne donnent qu'un recalcul.
        """
        if self._recalcul_differe is not None:
            self._recalcul_differe()

        async def _lancer(_instant: datetime) -> None:
            """Exécute le recalcul différé."""
            self._recalcul_differe = None
            await self.async_recalculer()

        self._recalcul_differe = async_call_later(self.hass, delai, _lancer)

    @callback
    def _sur_changement_solaire(self, _event: Event[EventStateChangedData]) -> None:
        """Un capteur du surplus solaire a changé : recalcul au plus toutes les 10 secondes.

        Ces capteurs changent très souvent (chaque seconde chez Victron) : au lieu
        de repousser le recalcul à chaque changement, on en programme un seul et
        les changements suivants le rejoignent. Les délais de la cascade partent
        ainsi au plus 10 s après le vrai changement, sans attendre la minute suivante.
        """
        if self._recalcul_solaire is not None:
            return

        async def _lancer(_instant: datetime) -> None:
            """Exécute le recalcul programmé."""
            self._recalcul_solaire = None
            await self.async_recalculer()

        self._recalcul_solaire = async_call_later(self.hass, DELAI_RECALCUL_SOLAIRE_S, _lancer)

    async def _sur_minute(self, _maintenant: datetime) -> None:
        """Recalcul de chaque minute : changements de plage et échéances des modes."""
        await self.async_recalculer()

    @callback
    def _sur_changement_source(self, event: Event[EventStateChangedData]) -> None:
        """Saison, Tempo, température extérieure, présence ou ouverture ont changé : recalcul sous 1 s.

        Le léger délai regroupe les mises à jour rapprochées (positions GPS, etc.).
        """
        if event.data["entity_id"] == self.config.reglages.entite_saison:
            self._journaliser(None, tr("Changement de saison"))
        self._recalculer_bientot(DELAI_REACTION_SOURCE_S)

    @callback
    def _sur_interrupteur(self, event: Event[EventStateChangedData]) -> None:
        """Un interrupteur physique a été actionné : applique le mode associé à l'action."""
        ancien: State | None = event.data["old_state"]
        nouveau: State | None = event.data["new_state"]
        if ancien is None or nouveau is None:
            return  # création ou suppression de l'entité : pas une action
        if event.context.id in self._nos_contextes:
            return  # remise au repos faite par l'intégration (bascule à minuit) : pas un appui
        if nouveau.state in ETATS_INDISPONIBLES or ancien.state in ETATS_INDISPONIBLES:
            return  # appareil injoignable ou qui revient : pas une action
        if nouveau.domain == "event":
            valeur = nouveau.attributes.get("event_type")
        else:
            if nouveau.state == ancien.state:
                return  # seuls les attributs ont changé
            valeur = nouveau.state
        self._actionner_interrupteur(nouveau.entity_id, valeur)

    @callback
    def _sur_interrupteur_reconfirme(self, event: Event[EventStateReportedData]) -> None:
        """Une liste (select, input_select) a été re-sélectionnée sur la même option.

        Home Assistant ne signale pas de changement d'état dans ce cas, mais un
        « état confirmé ». Pour une liste utilisée comme interrupteur, choisir à
        nouveau « Présent forcé » doit redemander le mode, comme un nouvel appui.
        """
        nouveau: State = event.data["new_state"]
        if nouveau.state in ETATS_INDISPONIBLES:
            return
        self._actionner_interrupteur(nouveau.entity_id, nouveau.state)

    @callback
    def _actionner_interrupteur(self, entite: str, valeur: str | None) -> None:
        """Applique le mode associé à la valeur reçue d'un interrupteur, s'il y en a un."""
        interrupteur = next(
            (i for i in self.config.reglages.interrupteurs if i.entity_id == entite),
            None,
        )
        if interrupteur is None or valeur is None:
            return
        mode = interrupteur.actions.get(str(valeur))
        if mode is None:
            return

        async def _appliquer_mode() -> None:
            """Applique le mode ; un interrupteur ne peut jamais faire quitter le mode Arrêt."""
            try:
                await self.async_definir_mode(
                    mode,
                    utilisateur_identifie=False,
                    fin_au_retour=interrupteur.fin_au_retour,
                    source=entite,
                )
            except HomeAssistantError:
                self._journaliser(entite, tr("Interrupteur ignoré : le mode Arrêt est verrouillé"))
                async_dispatcher_send(self.hass, SIGNAL_MISE_A_JOUR)

        self._journaliser(entite, tr("Interrupteur : « {valeur} » -> {mode}", valeur=valeur, mode=mode))
        self.hass.async_create_task(_appliquer_mode())

    @callback
    def _sur_changement_thermostat(self, event: Event[EventStateChangedData]) -> None:
        """Repère un réglage fait hors de l'intégration (à la main ou par une automatisation)."""
        if event.context.id in self._nos_contextes:
            return
        ancien: State | None = event.data["old_state"]
        nouveau: State | None = event.data["new_state"]
        if ancien is None or nouveau is None or nouveau.state in ETATS_INDISPONIBLES:
            return
        if ancien.state in ETATS_INDISPONIBLES:
            # Le thermostat revient : on lui renvoie ce qu'il doit avoir.
            self._recalculer_bientot()
            return

        entity_id = nouveau.entity_id
        decision = self.decisions.get(entity_id)
        if decision is None:
            return  # chauffage exclu ou pas encore calculé : rien à surveiller

        mode_change = ancien.state != nouveau.state
        consigne_changee = ancien.attributes.get(ATTR_TEMPERATURE) != nouveau.attributes.get(
            ATTR_TEMPERATURE
        )
        if not (mode_change or consigne_changee):
            return
        consigne = nouveau.attributes.get(ATTR_TEMPERATURE)
        if nouveau.state == decision.hvac_mode and (
            decision.consigne is None
            or (consigne is not None and abs(float(consigne) - decision.consigne) <= 0.01)
        ):
            return  # le thermostat a simplement atteint ce que nous avons demandé

        # 0.16.9 : changement juste après une de nos commandes : retour de l'appareil
        # (une climatisation par le cloud renvoie son état sans notre contexte), pas un
        # réglage manuel. On réimpose la décision.
        derniere = self._derniere_commande.get(nouveau.entity_id)
        delai = self.config.reglages.delai_echo_s
        if derniere is not None and delai > 0 and (dt_util.now() - derniere).total_seconds() < delai:
            self._journaliser(nouveau.entity_id, tr("Retour de l'appareil après une commande : ignoré (pas un réglage manuel)"))
            self._recalculer_bientot()
            return

        etat = self.modes.etat(dt_util.now())
        # 0.16.7 : un arrêt du planning, de Tempo ou de la température extérieure se lève à
        # la main jusqu'à la plage suivante ; les autres arrêts (mode Arrêt, vacances,
        # ouverture, hors service) sont réimposés.
        arret_impose = decision.arret and not decision.leve_par_manuel
        if etat.effectif != EFFECTIF_PRESENT or arret_impose or etat.invite_actif:
            # Mode Arrêt, Absent, Invité, ou arrêt imposé : on réimpose.
            if self.config.reglages.reimposer_arret or not decision.arret:
                self._journaliser(entity_id, tr("Changement extérieur annulé"))
                self._recalculer_bientot()
            return

        # Mode Présent, planning en cours : réglage gardé jusqu'à la plage suivante.
        chauffage = self.config.chauffages[entity_id]
        jusqua = debut_plage_suivante(self.config, chauffage, self.saison(), self.horloge())
        if jusqua is None:
            return
        temperature = nouveau.attributes.get(ATTR_TEMPERATURE)
        self.manuelles[entity_id] = ConsigneManuelle(
            temperature=float(temperature) if temperature is not None else None,
            jusqua=jusqua,
            hvac_mode=nouveau.state if mode_change else None,
            tempo=self._periode_tempo() if chauffage.tempo_actif else None,
        )
        self._journaliser(
            entity_id, tr("Réglage manuel gardé jusqu'à {heure}", heure=heure_texte(jusqua.hour * 60 + jusqua.minute))
        )
        self.hass.async_create_task(self.async_enregistrer_etat())
        self._recalculer_bientot()

    # ----- Calcul et application ------------------------------------------------------

    def _periode_tempo(self) -> str | None:
        """Période Tempo en cours, « bleu_hc », « rouge_hp »… (None si inconnue)."""
        couleur, heures_creuses = self.tempo if self.tempo else (None, None)
        if couleur is None or heures_creuses is None:
            return None
        return f"{couleur}_{'hc' if heures_creuses else 'hp'}"

    def saison(self) -> str | None:
        """Saison en cours lue sur le capteur configuré ; None si inconnue."""
        etat = self.hass.states.get(self.config.reglages.entite_saison)
        return normaliser_saison(etat.state) if etat is not None else None

    def saison_brute(self) -> str | None:
        """Valeur telle que lue sur le capteur de saison (pour signaler une valeur non reconnue)."""
        etat = self.hass.states.get(self.config.reglages.entite_saison)
        return etat.state if etat is not None else None

    def nom_chauffage(self, chauffage: Chauffage) -> str:
        """Nom d'affichage local, sinon nom Home Assistant, sinon identifiant."""
        if chauffage.nom:
            return chauffage.nom
        etat = self.hass.states.get(chauffage.entity_id)
        if etat is not None and etat.name:
            return etat.name
        return chauffage.entity_id

    @staticmethod
    def _etat_thermostat(etat: State | None) -> EtatThermostat:
        """Traduit l'état Home Assistant d'un thermostat en EtatThermostat."""
        if etat is None or etat.state in ETATS_INDISPONIBLES:
            return EtatThermostat(disponible=False)
        attributs = etat.attributes
        return EtatThermostat(
            disponible=True,
            modes_hvac=tuple(attributs.get(ATTR_HVAC_MODES, ("heat", "off"))),
            pas=attributs.get(ATTR_TARGET_TEMP_STEP),
            temperature_min=attributs.get(ATTR_MIN_TEMP),
            temperature_max=attributs.get(ATTR_MAX_TEMP),
        )

    async def async_recalculer(self, motif: str | None = None) -> None:
        """Recalcule toutes les décisions et envoie ce qui a changé."""
        async with self._verrou:
            maintenant = dt_util.now()
            reglages = self.config.reglages
            self._echeances = []

            # Présence : absente seulement si tout le monde est hors rayon depuis le délai.
            self.mesures_personnes = self._mesurer_personnes()
            ancienne_presence = self.presence
            self.presence = (
                self._evaluateur_presence.evaluer(
                    self.mesures_personnes, maintenant, reglages.delai_absence_min
                )
                if reglages.personnes
                else None
            )
            depuis = self._evaluateur_presence.tous_absents_depuis
            if depuis is not None and self.presence:
                # Tout le monde est parti : passage en Absent à la fin du délai.
                self._echeances.append(depuis + timedelta(minutes=reglages.delai_absence_min))
            if self.presence is not None and self.presence != ancienne_presence:
                self._journaliser(
                    None,
                    tr("Présence : quelqu'un est à la maison")
                    if self.presence
                    else tr("Présence : tout le monde est absent"),
                )
            # Anticipation du retour : heures de retour et rapprochements, par personne.
            retour_enregistre = False
            for personne, mesure in zip(reglages.personnes, self.mesures_personnes):
                if self.historique_retours.mettre_a_jour(personne.entity_id, mesure.present, maintenant):
                    retour_enregistre = True
                    self._journaliser(None, tr("Retour de {nom} enregistré", nom=mesure.nom))
                self.rapproche[personne.entity_id] = (
                    personne.anticipation
                    and self._rapprochements.mettre_a_jour(personne, mesure.distance_km)
                )
            if retour_enregistre:
                self.historique_retours.nettoyer(maintenant, reglages.anticipation.historique_jours)
            fin_force = self.modes.present_force_jusqua
            source_force = self.modes.present_force_source
            if self.modes.mettre_a_jour(maintenant, self.presence) or retour_enregistre:
                await self.async_enregistrer_etat()
            if (
                fin_force is not None
                and self.modes.present_force_jusqua is None
                and maintenant >= fin_force
                and source_force
            ):
                # Fin du Présent forcé à minuit : une bascule est remise au repos.
                self.modes.present_force_source = None
                await self.async_enregistrer_etat()
                await self._remettre_interrupteur_au_repos(source_force)
            etat_modes = self.modes.etat(maintenant)
            # Vacances (calendrier ou périodes saisies) : seulement en mode Automatique
            self.vacances = self._lire_vacances(maintenant)
            if self.vacances is not None and etat_modes.mode_demande == "automatique":
                etat_modes = replace(
                    etat_modes, effectif=EFFECTIF_ABSENT,
                    vacances=tr("Vacances « {nom} » jusqu'au {date} à {heure}", nom=self.vacances.nom,
                                date=dt_util.as_local(self.vacances.fin).strftime("%d/%m"),
                                heure=dt_util.as_local(self.vacances.fin).strftime("%H:%M")),
                )
                self._echeances.append(self.vacances.fin_mode)
            elif self.vacances is not None:
                self.vacances = None  # mode manuel prioritaire
            self._effectif = etat_modes.effectif
            saison = self.saison()
            self._lancer_lecture_tempo()
            self.tempo = self._lire_tempo()
            self.temperature_exterieure = self._lire_nombre(reglages.entite_temp_ext)

            # Réglages manuels arrivés à échéance
            # Horloge du planning : l'heure réelle, ou l'heure simulée du banc d'essai.
            horloge = self.horloge(maintenant)
            # 0.16.9 : un réglage manuel d'un chauffage soumis à Tempo prend aussi fin au
            # changement de période Tempo (passage en heures pleines, nouvelle couleur).
            periode = self._periode_tempo()
            expires = [e for e, m in self.manuelles.items()
                       if horloge >= m.jusqua or (m.tempo and periode and m.tempo != periode)]
            for entity_id in expires:
                del self.manuelles[entity_id]
            if expires:
                await self.async_enregistrer_etat()

            # 1er passage : ce que chaque chauffage ferait sans le surplus solaire,
            # pour savoir lesquels peuvent entrer dans la cascade.
            entrees: dict[str, dict[str, Any]] = {}
            for entity_id, chauffage in self.config.chauffages.items():
                etat = self.hass.states.get(entity_id)
                thermostat = self._etat_thermostat(etat)
                entree = {
                    "etat": etat,
                    "thermostat": thermostat,
                    "condition": self._condition_fausse(chauffage, saison, maintenant),
                    "ouverture": self._evaluer_ouverture(chauffage, maintenant),
                    "prechauffage": (
                        self._prechauffage(chauffage, horloge)
                        if etat_modes.effectif == EFFECTIF_ABSENT
                        else None
                    ),
                }
                entrees[entity_id] = entree
                leve = chauffage.solaire.leve_conditions
                sans_surplus = decider(
                    self.config, chauffage, etat_modes, saison, horloge, thermostat,
                    self.manuelles.get(entity_id),
                    None if leve else entree["condition"],
                    entree["ouverture"], entree["prechauffage"],
                )
                entree["eligible"] = (
                    chauffage.solaire.participe
                    and sans_surplus is not None
                    and not sans_surplus.arret
                    and thermostat.disponible
                )

            # Durée de chauffe quotidienne des relais (avant la cascade : un relais
            # dont la durée est atteinte peut en sortir).
            self._compter_chauffe_relais(maintenant)
            self._compter_stocks(maintenant)

            # Surplus solaire : la cascade choisit les équipements à activer.
            await self._evaluer_cascade(etat_modes.effectif, entrees, maintenant)

            # 2e passage : décision finale de chaque chauffage, puis envoi.
            for entity_id, chauffage in self.config.chauffages.items():
                entree = entrees[entity_id]
                etat, thermostat = entree["etat"], entree["thermostat"]
                actif_solaire = entity_id in self.cascade.actifs
                decision = decider(
                    self.config, chauffage, etat_modes, saison, horloge, thermostat,
                    self.manuelles.get(entity_id),
                    None if (actif_solaire and chauffage.solaire.leve_conditions) else entree["condition"],
                    entree["ouverture"], entree["prechauffage"],
                    bonus_solaire=actif_solaire,
                )
                self.prochaines[entity_id] = prochaine_consigne(
                    self.config, chauffage, saison, horloge
                )
                # Bilan (0.14.1) : origine de la consigne et consigne prévue sans réglage manuel
                prevue = decision
                if self.manuelles.get(entity_id) is not None:
                    prevue = decider(
                        self.config, chauffage, etat_modes, saison, horloge, thermostat, None,
                        None if (actif_solaire and chauffage.solaire.leve_conditions) else entree["condition"],
                        entree["ouverture"], entree["prechauffage"], bonus_solaire=actif_solaire,
                    )
                self.consignes_prevues[entity_id] = (
                    prevue.consigne if prevue is not None and not prevue.arret and prevue.hvac_mode != "off" else None
                )
                self.sources_consigne[entity_id] = (
                    "manuelle" if entity_id in self.manuelles
                    else "autre" if decision is None
                    else "ouverture" if entree["ouverture"]
                    else "solaire" if actif_solaire
                    else "arret" if decision.arret
                    else "absence" if etat_modes.effectif == EFFECTIF_ABSENT
                    else "planning"
                )
                if decision is None or not thermostat.disponible or etat is None:
                    self.decisions[entity_id] = decision
                    continue

                # Stabilité : gel après une chute brutale, cycles de démarrage et d'arrêt.
                self.en_cycle.discard(entity_id)
                attente = self._motif_attente(
                    chauffage, decision, etat, etat_modes.effectif, maintenant
                )
                if attente:
                    self.decisions[entity_id] = retenir(
                        decision, etat.state, etat.attributes.get(ATTR_TEMPERATURE), attente
                    )
                    continue
                self.decisions[entity_id] = decision
                await self._appliquer(entity_id, decision, etat)
                if chauffage.actionneur is not None:
                    marche = actionneur_en_marche(
                        chauffage.actionneur, decision.arret, decision.hvac_mode,
                        decision.consigne, chauffage.temperature_hors_gel, actif_solaire,
                    )
                    await self._commander(
                        chauffage.actionneur.entity_id,
                        chauffage.actionneur.valeur_marche if marche else chauffage.actionneur.valeur_arret,
                    )

            # Relais : allumés par la cascade solaire ou pour rattraper leur durée
            # quotidienne en heures creuses ; toujours éteints en mode Arrêt.
            for relais in self.config.relais.values():
                q = relais.quotidien
                if not (self.config.reglages.solaire.actif or q.actif or q.chauffe_eau
                        or etat_modes.effectif == EFFECTIF_ARRET):
                    continue
                compteur = self.compteurs.get(relais.entity_id)
                hc_depuis = self._hc_depuis()
                report_s = self._report_prevision_s(relais, compteur) if q.chauffe_eau else 0.0
                rattrape = q.actif and compteur is not None and rattrapage_hc(
                    q, compteur, self.tempo[1], maintenant, hc_depuis, report_s
                ) and not (etat_modes.vacances and self.config.vacances.suspendre_chauffe_eau)
                if (q.actif and compteur is not None and self.tempo[1] is True and not rattrape
                        and not compteur.atteint(q) and q.complement_hc):
                    # Décalage après le début des heures creuses : recalcul à l'heure permise.
                    permis = debut_rattrapage(q, hc_depuis)
                    if permis is not None and permis > maintenant:
                        self._echeances.append(permis)
                eau_chaude = compteur is not None and compteur.eau_chaude
                self._suivre_creneau(relais, compteur, hc_depuis, maintenant, report_s,
                                     rattrape and not eau_chaude and etat_modes.effectif != EFFECTIF_ARRET)
                force = self._suivre_forcage(relais, eau_chaude, etat_modes.effectif, maintenant)
                allume = etat_modes.effectif != EFFECTIF_ARRET and (force or not eau_chaude and (
                    relais.entity_id in self.cascade.actifs or rattrape
                ))
                # Thermodynamique : durées minimales de marche et d'arrêt (sauf mode Arrêt).
                etat_relais = self.hass.states.get(relais.entity_id)
                if etat_relais is not None and (q.marche_min_min > 0 or q.arret_min_min > 0):
                    allume, attente = commande_cycles(
                        q, allume, etat_relais.state == relais.valeur_marche,
                        etat_relais.last_changed, maintenant,
                        force=etat_modes.effectif == EFFECTIF_ARRET,
                    )
                    if attente is not None:
                        self._echeances.append(attente)
                if rattrape and not force and relais.entity_id not in self.cascade.actifs:
                    if relais.entity_id not in self.rattrapages:
                        self._journaliser(
                            relais.entity_id,
                            tr("Rattrapage en heures creuses : {heures} h sur {duree} h, reste {minutes} min",
                               heures=nombre(compteur.heures(), 2), duree=f"{q.duree_h:g}", minutes=f"{compteur.restant_s(q) / 60:.0f}"),
                        )
                    self.rattrapages.add(relais.entity_id)
                    # Recalcul au moment où la durée sera atteinte, pour couper à l'heure.
                    self._echeances.append(maintenant + timedelta(seconds=compteur.restant_s(q)))
                elif relais.entity_id in self.rattrapages:
                    self.rattrapages.discard(relais.entity_id)
                    self._journaliser(
                        relais.entity_id,
                        tr("Fin du rattrapage : {heures} h de chauffe aujourd'hui", heures=nombre(compteur.heures(), 2))
                        if compteur is not None else tr("Fin du rattrapage"),
                    )
                await self._commander(
                    relais.entity_id, relais.valeur_marche if allume else relais.valeur_arret
                )

            # Gains du surplus solaire et coût du rattrapage en heures creuses
            self._compter_solaire(maintenant)
            self._compter_prevision(maintenant)
            self._prevoir_court_terme(maintenant)
            self._enregistrer_minute(maintenant)
            self._bilan_minute(maintenant)

            # Confirmations de température extérieure en attente
            for etat_temp in self._evaluateur_temp_ext.etats.values():
                if etat_temp.candidat_depuis is not None:
                    self._echeances.append(
                        etat_temp.candidat_depuis + timedelta(minutes=reglages.temp_ext_delai_min)
                    )
            # Fins de gel après une chute brutale, fin du mode Invité
            self._echeances.extend(self._chutes.gels.values())
            if etat_modes.invite_fin is not None:
                self._echeances.append(etat_modes.invite_fin)
            if self.modes.present_force_jusqua is not None:
                self._echeances.append(self.modes.present_force_jusqua)  # minuit
            self._programmer_echeance(maintenant)

            if motif:
                self._journaliser(None, motif)
        async_dispatcher_send(self.hass, SIGNAL_MISE_A_JOUR)

    # ----- Lecture des sources (lot 2) ---------------------------------------------------

    def _lire_nombre(self, entity_id: str) -> float | None:
        """Valeur numérique d'une entité, ou None si absente ou indisponible."""
        etat = self.hass.states.get(entity_id) if entity_id else None
        if etat is None or etat.state in ETATS_INDISPONIBLES:
            return None
        try:
            return float(etat.state)
        except ValueError:
            return None

    def _suivre_creneau(self, relais, compteur, hc_depuis, maintenant: datetime, report_s: float,
                        doit_chauffer: bool) -> None:
        """Créneau de rattrapage de la nuit et garde-fou (0.18.2).

        Créneau : départ = début des heures creuses + départ différé, fin = départ + durée
        qui manque ; calculé au premier passage en heures creuses puis figé (et enregistré)
        jusqu'à la fin des heures creuses. Garde-fou : toutes les ``controle_min`` minutes
        du créneau, si le relais doit chauffer, on vérifie qu'il est bien en marche ;
        sinon on le journalise (indisponible, ou à l'arrêt : la commande est renvoyée).
        """
        q = relais.quotidien
        eid = relais.entity_id
        if not q.chauffe_eau or compteur is None:
            return
        if self.tempo[1] is not True or hc_depuis is None:
            if (fini := self.creneaux.pop(eid, None)) is not None:
                self._controles.pop(eid, None)
                self._store_etat.async_delay_save(self._donnees_etat, 60)
                if not compteur.atteint(q) and not compteur.eau_chaude:
                    self._journaliser(eid, tr("Créneau {debut} → {fin} terminé : {heures} h sur {duree} h",
                                              debut=f"{fini[0]:%H:%M}", fin=f"{fini[1]:%H:%M}",
                                              heures=nombre(compteur.heures(), 2), duree=f"{q.duree_h:g}"))
            return
        actuel = self.creneaux.get(eid)
        depart = debut_rattrapage(q, hc_depuis) or hc_depuis
        if actuel is None or abs((actuel[0] - depart).total_seconds()) > 60:
            creneau = creneau_rattrapage(q, compteur, hc_depuis, maintenant, report_s)
            if creneau is None:
                return
            depart_l, fin_l = (dt_util.as_local(x) for x in creneau)
            self.creneaux[eid] = creneau
            self._store_etat.async_delay_save(self._donnees_etat, 5)
            self._journaliser(eid, tr("Créneau de chauffe de la nuit : {debut} → {fin}", debut=f"{depart_l:%H:%M}", fin=f"{fin_l:%H:%M}"))
            actuel = creneau
        debut, fin = actuel
        if q.controle_min <= 0 or not doit_chauffer or not debut <= maintenant < fin:
            return
        dernier = self._controles.get(eid)
        if dernier is not None and maintenant - dernier < timedelta(minutes=q.controle_min) - timedelta(seconds=5):
            self._echeances.append(dernier + timedelta(minutes=q.controle_min))
            return
        self._controles[eid] = maintenant
        self._echeances.append(maintenant + timedelta(minutes=q.controle_min))
        etat = self.hass.states.get(eid)
        if etat is None or etat.state in ETATS_INDISPONIBLES:
            self._journaliser(eid, tr("Garde-fou : chauffe-eau indisponible pendant son créneau de chauffe"))
        elif etat.state != relais.valeur_marche and dernier is not None:
            self._journaliser(eid, tr("Garde-fou : chauffe-eau à l'arrêt pendant son créneau, commande renvoyée"))

    def _hc_depuis(self) -> datetime | None:
        """Début des heures creuses en cours, sinon None.

        Le « last_changed » du capteur HC repart de l'heure du redémarrage de Home
        Assistant : un redémarrage à 1 h 34 décalait le rattrapage du chauffe-eau
        (« 4 h après le début des HC ») à 5 h 34, et il n'avait plus le temps de chauffer.
        0.18.1 : le début observé est gardé (et enregistré) tant que les heures creuses
        durent ; s'il est inconnu et que le « last_changed » date du démarrage, on retient
        le dernier passage à 22 h (heures creuses Tempo 22 h - 6 h).
        """
        r = self.config.reglages
        if r.tempo.source == SOURCE_API:
            # 0.20.0 : heures creuses connues par l'horloge (22 h - 6 h par défaut)
            maintenant = dt_util.now()
            if not tempo_heures_creuses(r.tempo, maintenant.replace(tzinfo=None)):
                return None
            debut = maintenant.replace(hour=lire_heure(r.tempo.hc_debut).hour,
                                       minute=lire_heure(r.tempo.hc_debut).minute, second=0, microsecond=0)
            return debut if debut <= maintenant else debut - timedelta(days=1)
        hc_etat = self.hass.states.get(r.entite_tempo_hc) if r.entite_tempo_hc else None
        if hc_etat is None or hc_etat.state not in ("on", "off"):
            return self._hc_debut  # capteur indisponible (démarrage) : on garde ce qu'on sait
        if hc_etat.state != "on":
            if self._hc_debut is not None:
                self._hc_debut = None
                self._store_etat.async_delay_save(self._donnees_etat, 60)
            return None
        vu = hc_etat.last_changed
        debut = self._hc_debut
        if debut is None or debut > vu or (vu - debut) > timedelta(hours=10):
            debut = vu
            if vu >= self._demarre_a - timedelta(minutes=5) and r.entite_tempo_couleur:
                # « last_changed » = heure du redémarrage : le vrai début est inconnu ; en
                # Tempo, les heures creuses commencent à 22 h.
                local = dt_util.as_local(vu)
                hier22 = local.replace(hour=22, minute=0, second=0, microsecond=0)
                if local.hour < 22:
                    hier22 -= timedelta(days=1)
                if local - hier22 <= timedelta(hours=8):
                    debut = hier22
            self._hc_debut = debut
            self._store_etat.async_delay_save(self._donnees_etat, 5)
        return debut

    # ----- Tempo (0.20.0 : source au choix) -------------------------------------------

    @callback
    def _lancer_lecture_tempo(self) -> None:
        """Source « service en ligne » : lance une lecture en tâche de fond si le cache le demande."""
        reglages = self.config.reglages.tempo
        if reglages.source != SOURCE_API or (self._lecture_tempo and not self._lecture_tempo.done()):
            return
        maintenant = dt_util.now()
        if not self.cache_tempo.a_relire(reglages, maintenant.replace(tzinfo=None)):
            return

        async def _lire() -> None:
            change = await async_lire_service(
                self.hass, reglages, self.cache_tempo, dt_util.now().replace(tzinfo=None))
            self._store_etat.async_delay_save(self._donnees_etat, 5)
            if change:
                self._journaliser(None, tr("Tempo : nouvelle couleur reçue du service en ligne"))
            self._recalculer_bientot(DELAI_REACTION_SOURCE_S)

        self._lecture_tempo = self.hass.async_create_background_task(_lire(), "chauffage_sur_mesure_tempo")

    def etat_tempo(self) -> str:
        """ok, degrade (couleur gardée en mémoire) ou panne (couleur inconnue)."""
        reglages = self.config.reglages.tempo
        if reglages.source == SOURCE_API:
            return self.cache_tempo.etat(reglages, dt_util.now().replace(tzinfo=None))
        couleur, creuses = self._lire_tempo()
        return ETAT_OK if couleur is not None and creuses is not None else ETAT_PANNE

    def infos_tempo(self) -> dict[str, Any]:
        """Tout ce qu'on sait de Tempo, pour la carte, le panneau et les capteurs."""
        r = self.config.reglages
        local = dt_util.now().replace(tzinfo=None)
        couleur, creuses = self.tempo
        etat = self.etat_tempo()
        api = r.tempo.source == SOURCE_API
        cache = self.cache_tempo
        capteur = "" if api else (r.entite_tempo_couleur or "")
        return {
            "source": r.tempo.source,
            "etat": etat,
            "couleur": couleur,
            "heures_creuses": creuses,
            "couleur_demain": cache.couleur_demain(r.tempo, local) if api else None,
            "prix_kwh": self.prix_kwh_actuel(),
            "restants": dict(cache.restants) if api else {},
            "tarifs": {c: dict(p) for c, p in cache.tarifs.items()} if api else {},
            "lu": cache.lu_jours.isoformat() if api and cache.lu_jours else None,
            "erreur": cache.erreur if api else "",
            "echec_depuis": cache.echec_depuis.isoformat() if api and cache.echec_depuis else None,
            "alerte": "" if r.ignorer_tempo else message_alerte(r.tempo.source, etat, cache if api else None, capteur),
        }

    def _lire_tempo(self) -> tuple[str | None, bool | None]:
        """(couleur normalisée, heures creuses) : service en ligne (cache) ou capteurs Tempo."""
        r = self.config.reglages
        if r.tempo.source == SOURCE_API:
            local = dt_util.now().replace(tzinfo=None)
            return self.cache_tempo.couleur(r.tempo, local), tempo_heures_creuses(r.tempo, local)
        couleur_etat = self.hass.states.get(r.entite_tempo_couleur) if r.entite_tempo_couleur else None
        hc_etat = self.hass.states.get(r.entite_tempo_hc) if r.entite_tempo_hc else None
        couleur = normaliser_couleur(couleur_etat.state) if couleur_etat else None
        heures_creuses = None
        if hc_etat is not None and hc_etat.state in ("on", "off"):
            heures_creuses = hc_etat.state == "on"
        return couleur, heures_creuses

    def _mesurer_personnes(self) -> list[MesurePersonne]:
        """Présence de chaque personne : distance au domicile, sinon état de l'entité person.

        Une « personne » peut aussi être un simple capteur de distance (pas
        d'entité person) : si la distance est indisponible, sa présence est inconnue.
        """
        mesures: list[MesurePersonne] = []
        for personne in self.config.reglages.personnes:
            etat_personne = self.hass.states.get(personne.entity_id)
            nom = personne.nom or (etat_personne.name if etat_personne else personne.entity_id)
            capteur = (
                self.hass.states.get(personne.capteur_distance)
                if personne.capteur_distance
                else None
            )
            distance = None
            if capteur is not None and capteur.state not in ETATS_INDISPONIBLES:
                try:
                    distance = distance_en_km(
                        float(capteur.state), capteur.attributes.get("unit_of_measurement")
                    )
                except ValueError:
                    distance = None
            if distance is not None:
                mesures.append(
                    MesurePersonne(nom, distance <= personne.rayon_km, round(distance, 1))
                )
            elif (
                personne.entity_id.startswith("person.")
                and etat_personne is not None
                and etat_personne.state not in ETATS_INDISPONIBLES
            ):
                # Sans distance utilisable : on se fie à l'état « à la maison » de la personne.
                mesures.append(MesurePersonne(nom, etat_personne.state == "home"))
            else:
                mesures.append(MesurePersonne(nom, None))
        return mesures

    def _condition_fausse(
        self, chauffage: Chauffage, saison: str | None, maintenant: datetime
    ) -> str | None:
        """Raison de la première condition d'activation fausse (Tempo, température extérieure)."""
        r = self.config.reglages
        couleur, heures_creuses = self.tempo
        tempo_ok, raison = condition_tempo(
            chauffage, couleur, heures_creuses, r.ignorer_tempo, r.tempo_indisponible_vrai
        )
        # La température extérieure est toujours évaluée, pour que son délai de
        # confirmation continue de courir même quand Tempo coupe déjà le chauffage.
        temp_ok, raison_temp = self._evaluateur_temp_ext.evaluer(
            chauffage,
            saison,
            self.temperature_exterieure,
            maintenant,
            r.temp_ext_hysteresis,
            r.temp_ext_delai_min,
            r.temp_ext_indisponible_vrai,
        )
        if not tempo_ok:
            return raison
        return None if temp_ok else raison_temp

    def _motif_attente(
        self,
        chauffage: Chauffage,
        decision: Decision,
        etat: State,
        effectif: str,
        maintenant: datetime,
    ) -> str | None:
        """Raison de ne rien envoyer maintenant (gel après chute, cycle en cours), ou None."""
        r = self.config.reglages
        self._chutes.ajouter(
            chauffage.entity_id,
            etat.attributes.get("current_temperature"),
            maintenant,
            r.chute_seuil,
            r.chute_gel_min,
        )
        gel = self._chutes.gel_jusqua(chauffage.entity_id, maintenant)
        if gel is not None and effectif != EFFECTIF_ARRET:
            return tr("Chute de température : aucune décision avant {heure}", heure=heure_texte(gel.hour * 60 + gel.minute))
        attente = attente_cycle(
            chauffage,
            allume=etat.state != "off",
            depuis=etat.last_changed,
            veut_allumer=decision.hvac_mode != "off",
            maintenant=maintenant,
        )
        if attente:
            self.en_cycle.add(chauffage.entity_id)
            fin = fin_attente_cycle(chauffage, etat.state != "off", etat.last_changed)
            if fin is not None:
                self._echeances.append(fin)
        return attente

    # ----- Lot 3 : ouvertures, anticipation, surplus solaire, actionneurs --------------

    def _evaluer_ouverture(self, chauffage: Chauffage, maintenant: datetime) -> str | None:
        """Raison de coupure par ouverture (« Coupé : Fenêtre salon ouvert »), ou None."""
        r = self.config.reglages.ouvertures
        if not r.actif or not chauffage.ouvertures:
            self._ouvertures.coupes.pop(chauffage.entity_id, None)
            return None
        capteurs: list[EtatCapteur] = []
        for entity_id in chauffage.ouvertures:
            etat = self.hass.states.get(entity_id)
            if etat is None:
                continue
            ouvert = None if etat.state not in ("on", "off") else etat.state == "on"
            capteurs.append(EtatCapteur(entity_id, etat.name, ouvert, etat.last_changed))
        # Échéances : coupure X min après une ouverture, reprise Y min après la dernière fermeture.
        for capteur in capteurs:
            if capteur.ouvert and chauffage.entity_id not in self._ouvertures.coupes:
                self._echeances.append(capteur.depuis + timedelta(minutes=r.delai_ouverture_min))
        if chauffage.entity_id in self._ouvertures.coupes and capteurs and not any(c.ouvert for c in capteurs):
            derniere = max(c.depuis for c in capteurs)
            self._echeances.append(derniere + timedelta(minutes=r.delai_fermeture_min))
        return self._ouvertures.evaluer(
            chauffage.entity_id, capteurs, maintenant, r.delai_ouverture_min, r.delai_fermeture_min
        )

    def _prechauffage(self, chauffage: Chauffage, maintenant: datetime) -> str | None:
        """Raison du préchauffage de ce chauffage avant un retour (mode Absent), ou None."""
        reglages = self.config.reglages
        distances = {
            p.entity_id: m.distance_km for p, m in zip(reglages.personnes, self.mesures_personnes)
        }
        return raison_prechauffage(
            reglages.personnes,
            self.historique_retours,
            self.rapproche,
            distances,
            chauffage.preavance_min,
            maintenant,
            reglages.anticipation,
        )

    async def _evaluer_cascade(
        self, effectif: str, entrees: dict[str, dict[str, Any]], maintenant: datetime
    ) -> None:
        """Mesure le surplus et fait évoluer la cascade solaire (chauffages et relais)."""
        r = self.config.reglages.solaire
        if not r.actif:
            self.mesure_surplus = None
            if self.cascade.actifs:
                self.cascade.tout_couper(maintenant)
            return
        instantanee = mesurer_surplus(
            r,
            self._lire_nombre(r.entite_reseau),
            self._lire_nombre(r.entite_production),
            self._lire_nombre(r.entite_consommation),
            self._lire_nombre(r.entite_batterie_puissance),
            self._lire_nombre(r.entite_batterie_soc),
        )
        self.mesure_instantanee = instantanee  # enregistreur d'analyse
        # Décisions sur la moyenne des dernières minutes : un nuage d'une minute ne compte pas.
        self.mesure_surplus = self.lissage.lisser(instantanee, maintenant, r.lissage_min)
        # Mode de la maison : vaut pour toute la cascade. Autorisation générale (entité) :
        # seulement pour les équipements cochés « suit l'autorisation générale ».
        autorisation = self.hass.states.get(r.entite_autorisation) if r.entite_autorisation else None
        autorise = effectif == EFFECTIF_PRESENT or (effectif == EFFECTIF_ABSENT and r.autoriser_absent)
        autorisation_ok = not r.entite_autorisation or (autorisation is not None and autorisation.state == "on")

        def permis(participation) -> bool:
            """Faux quand l'équipement suit l'autorisation générale et qu'elle est à « off »."""
            return autorisation_ok or not participation.suit_autorisation

        equipements = [
            Equipement(
                entity_id,
                self.nom_chauffage(self.config.chauffages[entity_id]),
                self.config.chauffages[entity_id].solaire.rang,
                self.config.chauffages[entity_id].solaire.puissance_w,
                entree["eligible"] and permis(self.config.chauffages[entity_id].solaire),
                self._puissance_reelle(entity_id, self.config.chauffages[entity_id].solaire),
            )
            for entity_id, entree in entrees.items()
            if self.config.chauffages[entity_id].solaire.participe
        ]
        for relais in self.config.relais.values():
            if relais.solaire.participe:
                etat = self.hass.states.get(relais.entity_id)
                compteur = self.compteurs.get(relais.entity_id)
                plafonne = compteur is not None and not eligible_cascade(relais.quotidien, compteur)
                equipements.append(
                    Equipement(
                        relais.entity_id,
                        relais.nom or (etat.name if etat else relais.entity_id),
                        relais.solaire.rang,
                        relais.solaire.puissance_w,
                        etat is not None and etat.state not in ETATS_INDISPONIBLES and not plafonne
                        and permis(relais.solaire) and relais.entity_id not in self.forcages,
                        self._puissance_reelle(relais.entity_id, relais.solaire),
                    )
                )
        avant = list(self.cascade.actifs)
        for evenement in self.cascade.evaluer(equipements, self.mesure_surplus, autorise, r, maintenant):
            self._journaliser(None, evenement)
        if self.cascade.actifs != avant:
            self.lissage.vider()  # la puissance du nouvel équipement fausserait la moyenne
        echeance = self.cascade.prochaine_echeance(r)
        if echeance is not None:
            self._echeances.append(echeance)

    def _puissance_reelle(self, entity_id: str, participation) -> float | None:
        """Consommation réelle d'un équipement de la cascade (W), ou None si inconnue.

        Capteur de puissance de l'équipement s'il est réglé ; sinon, pour un
        thermostat qui publie son action, sa puissance déclarée en chauffe et 0 en
        pause. Sert à repérer un équipement « satisfait » (cumulus chaud, pièce à
        température) et à évaluer ce qu'on libère en le délogeant.
        """
        if participation.entite_puissance:
            mesure = self._lire_nombre(participation.entite_puissance)
            if mesure is not None:
                return max(0.0, mesure * (1000 if self._unite(participation.entite_puissance) == "kW" else 1))
        if entity_id.startswith("climate."):
            etat = self.hass.states.get(entity_id)
            action = etat.attributes.get("hvac_action") if etat else None
            if action is not None:
                return participation.puissance_w if action == "heating" else 0.0
        return None

    @callback
    def _programmer_echeance(self, maintenant: datetime) -> None:
        """Programme un recalcul à la plus proche échéance d'un délai en cours.

        Délais concernés : passage en Absent, confirmation de la température
        extérieure, ouverture / fermeture, cycles des appareils, gel après une
        chute brutale, cascade solaire, fin du mode Invité. Sans cela, un délai
        n'était constaté qu'à la vérification de la minute suivante, soit jusqu'à
        une minute trop tard. Le recalcul a lieu 1 s après l'échéance.
        """
        if self._recalcul_echeance is not None:
            self._recalcul_echeance()
            self._recalcul_echeance = None
        futures = [e for e in self._echeances if e > maintenant - timedelta(seconds=1)]
        if not futures:
            return
        attente = max(1.0, (min(futures) - maintenant).total_seconds() + 1)
        if attente > 3600:
            return  # au-delà, la vérification de chaque minute suffit

        async def _lancer(_instant: datetime) -> None:
            """Exécute le recalcul à l'échéance."""
            self._recalcul_echeance = None
            await self.async_recalculer()

        self._recalcul_echeance = async_call_later(self.hass, attente, _lancer)

    def horloge(self, reel: datetime | None = None) -> datetime:
        """Heure utilisée par les plannings : l'heure réelle, ou celle du banc d'essai.

        Banc d'essai : si ``entite_heure_simulee`` (un input_datetime avec date et
        heure) est renseignée, l'horloge part de sa valeur au moment où elle a
        été réglée, puis avance au rythme réel. Seuls le planning, les réglages
        manuels jusqu'à la plage suivante et l'heure de retour prévue suivent
        cette horloge ; les délais (absence, cycles, ouvertures, cascade…)
        restent comptés en temps réel.
        """
        reel = reel or dt_util.now()
        entite = self.config.reglages.entite_heure_simulee
        etat = self.hass.states.get(entite) if entite else None
        if etat is None or etat.state in ETATS_INDISPONIBLES:
            return reel
        depart = dt_util.parse_datetime(etat.state)
        if depart is None:
            return reel
        if depart.tzinfo is None:
            depart = depart.replace(tzinfo=dt_util.get_default_time_zone())
        return depart + (reel - etat.last_changed)

    def temperature_moyenne(self) -> tuple[float | None, list[str]]:
        """Moyenne des températures actuelles des chauffages actifs, et les chauffages comptés.

        Chauffage actif : géré (non exclu), en service, et dont le thermostat
        donne une température. Définition retenue faute de précision dans le
        cahier des charges : simple moyenne arithmétique, arrondie au dixième.
        """
        valeurs: list[float] = []
        comptes: list[str] = []
        for chauffage in self.config.chauffages.values():
            if chauffage.exclu or not chauffage.zone_active:
                continue
            etat = self.hass.states.get(chauffage.entity_id)
            if etat is None or etat.state in ETATS_INDISPONIBLES:
                continue
            temperature = etat.attributes.get("current_temperature")
            if isinstance(temperature, (int, float)):
                valeurs.append(float(temperature))
                comptes.append(chauffage.entity_id)
        if not valeurs:
            return None, []
        return round(sum(valeurs) / len(valeurs), 1), comptes

    def infos_retours(self) -> dict[str, dict[str, Any]]:
        """Pour le panneau : heure de retour prévue aujourd'hui et nombre de retours connus, par personne."""
        maintenant = self.horloge()
        reglages = self.config.reglages
        infos: dict[str, dict[str, Any]] = {}
        for personne in reglages.personnes:
            prevue = self.historique_retours.heure_prevue(
                personne, maintenant.weekday(), maintenant, reglages.anticipation
            )
            infos[personne.entity_id] = {
                "prevue": prevue.minutes if prevue else None,
                "source": prevue.source if prevue else None,
                "retours": len(self.historique_retours.retours.get(personne.entity_id, [])),
                "rapproche": self.rapproche.get(personne.entity_id, False),
            }
        return infos

    async def _remettre_interrupteur_au_repos(self, entity_id: str) -> None:
        """Interrupteur à bascule : position de repos à la fin du Présent forcé (minuit).

        Possible seulement pour une entité commandable (switch, input_boolean,
        light, select, input_select). Le changement d'état qui en résulte est
        ignoré comme appui (contexte de l'intégration).
        """
        interrupteur = next(
            (i for i in self.config.reglages.interrupteurs if i.entity_id == entity_id), None
        )
        if interrupteur is None or interrupteur.type != "bascule":
            return
        domaine = entity_id.split(".", 1)[0]
        if domaine not in ("switch", "input_boolean", "light", "select", "input_select"):
            self._journaliser(
                entity_id, tr("Bascule non remise au repos : cette entité ne peut pas être commandée")
            )
            return
        self._journaliser(entity_id, tr("Fin du Présent forcé : interrupteur remis sur « {etat} »", etat=interrupteur.etat_repos))
        await self._commander(entity_id, interrupteur.etat_repos)

    async def _commander(self, entity_id: str, valeur: str) -> None:
        """Met un actionneur ou un relais sur la valeur voulue, seulement si elle diffère.

        ``select`` / ``input_select`` : option ; ``switch``, ``input_boolean``,
        ``light`` : « on » ou « off ». Une erreur est journalisée sans bloquer.
        """
        etat = self.hass.states.get(entity_id)
        if etat is None or etat.state in ETATS_INDISPONIBLES or etat.state == valeur:
            return
        domaine = entity_id.split(".", 1)[0]
        contexte = Context()
        self._nos_contextes.append(contexte.id)
        try:
            if domaine in ("select", "input_select"):
                await self.hass.services.async_call(
                    domaine, "select_option", {"entity_id": entity_id, "option": valeur},
                    blocking=True, context=contexte,
                )
            else:
                service = "turn_on" if valeur == "on" else "turn_off"
                await self.hass.services.async_call(
                    domaine, service, {"entity_id": entity_id}, blocking=True, context=contexte
                )
            self._journaliser(entity_id, tr("Actionneur : {valeur}", valeur=valeur))
        except (HomeAssistantError, ValueError) as erreur:
            self._journaliser(entity_id, tr("Échec de la commande « {valeur} » : {erreur}", valeur=valeur, erreur=erreur))

    async def _appliquer(self, entity_id: str, decision: Decision, etat: State) -> None:
        """Envoie au thermostat seulement ce qui diffère de son état actuel."""
        mode_actuel = etat.state
        consigne_actuelle = etat.attributes.get(ATTR_TEMPERATURE)
        envoyer_mode = decision.hvac_mode != mode_actuel
        envoyer_consigne = (
            decision.consigne is not None
            and decision.hvac_mode != "off"
            and (consigne_actuelle is None or abs(float(consigne_actuelle) - decision.consigne) > 0.01)
        )
        if not (envoyer_mode or envoyer_consigne):
            return

        contexte = Context()
        self._nos_contextes.append(contexte.id)
        self._derniere_commande[entity_id] = dt_util.now()
        try:
            if envoyer_mode:
                await self.hass.services.async_call(
                    CLIMATE_DOMAIN,
                    SERVICE_SET_HVAC_MODE,
                    {ATTR_ENTITY_ID: entity_id, ATTR_HVAC_MODE: decision.hvac_mode},
                    blocking=True,
                    context=contexte,
                )
                if envoyer_consigne:
                    await asyncio.sleep(DELAI_ENTRE_COMMANDES_S)
            if envoyer_consigne:
                await self.hass.services.async_call(
                    CLIMATE_DOMAIN,
                    SERVICE_SET_TEMPERATURE,
                    {ATTR_ENTITY_ID: entity_id, ATTR_TEMPERATURE: decision.consigne},
                    blocking=True,
                    context=contexte,
                )
        except (HomeAssistantError, ValueError) as erreur:
            # Un thermostat en panne (ex. Overkiz sans Internet) ne bloque pas les autres :
            # nouvelle tentative au calcul suivant.
            _LOGGER.warning("Commande refusée par %s : %s", entity_id, erreur)
            self._journaliser(entity_id, tr("Commande refusée : {erreur}", erreur=erreur))
            return

        texte = decision.hvac_mode if decision.consigne is None else (
            f"{decision.hvac_mode} {decision.consigne:g} °C"
        )
        self._journaliser(entity_id, f"{texte} — {decision.raison}")

    @callback
    def _journaliser(self, entity_id: str | None, texte: str) -> None:
        """Ajoute une ligne au journal (200 lignes gardées, la plus récente en tête)."""
        self.journal.appendleft(
            {"date": dt_util.now().isoformat(), "entite": entity_id or "", "texte": texte}
        )
        self._store_journal.async_delay_save(lambda: {"lignes": list(self.journal)}, 15)

    # ----- Actions demandées par les services et les entités ---------------------------

    async def async_definir_mode(
        self,
        mode: str,
        utilisateur_identifie: bool,
        duree_h: float | None = None,
        heure_fin: datetime | None = None,
        chauffages: list[str] | None = None,
        consigne: float | None = None,
        fin_au_retour: bool = True,
        source: str | None = None,
    ) -> None:
        """Applique un mode demandé ; refuse de quitter l'Arrêt sans utilisateur identifié.

        ``fin_au_retour`` et ``source`` servent au Présent forcé demandé par un
        interrupteur (durée jusqu'à minuit, remise au repos d'une bascule).
        """
        try:
            self.modes.demander(
                mode,
                dt_util.now(),
                utilisateur_identifie,
                duree_h=duree_h or self.config.reglages.duree_invite_h,
                heure_fin=heure_fin,
                chauffages=chauffages,
                consigne=consigne,
                fin_au_retour=fin_au_retour,
                source=source,
            )
        except ArretVerrouille as erreur:
            raise ServiceValidationError(str(erreur)) from erreur
        # Un changement de mode demandé efface les réglages manuels en cours.
        self.manuelles.clear()
        await self.async_enregistrer_etat()
        await self.async_recalculer(tr("Mode demandé : {mode}", mode=mode))

    async def async_arreter_invite(self) -> None:
        """Met fin au mode Invité puis recalcule."""
        self.modes.arreter_invite()
        await self.async_enregistrer_etat()
        await self.async_recalculer(tr("Fin du mode Invité"))

    def _suivre_forcage(self, relais, eau_chaude: bool, effectif: str, maintenant: datetime) -> bool:
        """Forçage du relais : vrai tant qu'il dure ; fin à l'échéance, eau chaude ou mode Arrêt."""
        forcage = self.forcages.get(relais.entity_id)
        if forcage is None:
            return False
        r = self.config.reglages.solaire
        if effectif == EFFECTIF_ARRET:
            motif = tr("mode Arrêt")
        else:
            puissance = (
                self._lire_nombre(relais.solaire.entite_puissance) if relais.solaire.entite_puissance else None
            )
            if puissance is not None and self._unite(relais.solaire.entite_puissance) == "kW":
                puissance *= 1000
            motif = forcage.evaluer(
                maintenant, eau_chaude=eau_chaude, puissance_w=puissance,
                puissance_nominale_w=relais.solaire.puissance_w, seuil_pct=r.seuil_satisfait_pct,
                delai_min=r.delai_satisfait_min, fin_si_chaud=relais.forcage_fin_chaude,
            )
        if motif is None:
            self._echeances.append(forcage.fin)
            return True
        del self.forcages[relais.entity_id]
        duree = (maintenant - forcage.debut).total_seconds() / 60
        self._journaliser(relais.entity_id, tr("Fin du forçage ({motif}) après {minutes} min", motif=motif, minutes=f"{duree:.0f}"))
        self._store_etat.async_delay_save(self._donnees_etat, 5)
        return False

    async def _analyse_de_nuit(self, _maintenant: datetime | None = None) -> None:
        """Prépare l'analyse des 7 derniers jours (jours entiers) pour l'ouverture de l'onglet."""
        fin = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            await self.async_analyser(fin - timedelta(days=7), fin, "precedente")
        except Exception:  # noqa: BLE001 — une analyse ratée ne doit rien bloquer
            _LOGGER.exception("Analyse de nuit impossible")

    async def async_analyser(self, debut: datetime, fin: datetime, reference: str = "precedente") -> dict[str, Any]:
        """Analyse d'une période comparée à sa référence (calcul en arrière-plan, résultat gardé).

        La sélection des heures se fait ici (rapide) ; le calcul tourne dans un fil à part,
        pour ne jamais bloquer Home Assistant. Une période passée ne change plus : elle est
        gardée tant que le bilan n'a pas de nouvelle heure qui la concerne.
        """
        debut_ref, fin_ref = module_analyse.periode_reference(debut, fin, reference)
        heures = self.bilan.heures
        dernier = heures[-1]["h"] if heures else ""
        # Une période encore en cours est recalculée à chaque nouvelle heure ; une période
        # passée est gardée telle quelle (jusqu'au prochain changement de réglages)
        en_cours = dernier[:13] < fin.strftime("%Y-%m-%dT%H")
        cle = (debut.isoformat(), fin.isoformat(), reference, dernier if en_cours else "",
               len(self.bilan.evenements) if en_cours else 0)
        if cle in self._analyses:
            return self._analyses[cle]
        heures_a = module_analyse.heures_entre(heures, debut, fin)
        heures_b = module_analyse.heures_entre(heures, debut_ref, fin_ref)
        # Apprentissage (déperditions, soleil) : les 30 jours qui finissent avec la période
        nuits = module_analyse.heures_entre(heures, min(debut, fin - timedelta(days=30)), fin)
        a_txt, b_txt = debut.strftime("%Y-%m-%dT%H"), fin.strftime("%Y-%m-%dT%H")
        ra_txt, rb_txt = debut_ref.strftime("%Y-%m-%dT%H"), fin_ref.strftime("%Y-%m-%dT%H")
        evenements = list(self.bilan.evenements)
        ev_a = [e for e in evenements if a_txt <= e["debut"][:13] < b_txt]
        ev_b = [e for e in evenements if ra_txt <= e["debut"][:13] < rb_txt]
        detail = {k: list(v) for k, v in self.bilan.detail.items()}
        reglages = self.config.bilan
        prix_stocks = {s.id: s.prix_unitaire for s in self.config.stocks.values()}
        # 0.16.6 : consommation de combustible recalée par les inventaires (périodes closes)
        corrections = {
            s.id: corrections_stock(s, self.suivis_stocks.get(s.id, SuiviStock()))
            for s in self.config.stocks.values()
        }
        resultat = await self.hass.async_add_executor_job(
            module_analyse.analyser, heures_a, heures_b, nuits, ev_a, ev_b, detail, reglages, prix_stocks,
            corrections,
        )
        resultat.update({
            "debut": debut.isoformat(), "fin": fin.isoformat(),
            "debut_reference": debut_ref.isoformat(), "fin_reference": fin_ref.isoformat(),
            "reference": reference, "calcule_le": dt_util.now().isoformat(),
        })
        if len(self._analyses) >= 20:
            self._analyses.pop(next(iter(self._analyses)))
        self._analyses[cle] = resultat
        return resultat

    async def async_simuler(self, debut: datetime, fin: datetime, ecart: float, piece: str = "") -> dict[str, Any]:
        """Simulateur de coût (0.23.0) : la période avec une consigne décalée de ``ecart`` °C.

        Coefficient de déperdition : celui de l'apprentissage s'il est fiable (30 jours qui
        finissent avec la période), sinon mesuré sur la période elle-même.
        """
        heures = self.bilan.heures
        heures_p = module_analyse.heures_entre(heures, debut, fin)
        nuits = module_analyse.heures_entre(heures, min(debut, fin - timedelta(days=30)), fin)
        reglages = self.config.bilan
        prix_stocks = {s.id: s.prix_unitaire for s in self.config.stocks.values()}
        corrections = {
            s.id: corrections_stock(s, self.suivis_stocks.get(s.id, SuiviStock()))
            for s in self.config.stocks.values()
        }

        def calculer() -> dict[str, Any]:
            surface = reglages.surface_m2 or sum(p.surface_m2 for p in reglages.pieces)
            dep = module_analyse.deperditions(
                module_analyse.corriger_combustibles(nuits, corrections), reglages, surface)
            h_appris = dep["w_par_c"] / 1000 if dep.get("statut") == "fiable" and dep.get("w_par_c") else None
            return module_simulation.simuler(heures_p, reglages, ecart, piece, prix_stocks, h_appris, corrections)

        resultat = await self.hass.async_add_executor_job(calculer)
        resultat.update({"debut": debut.isoformat(), "fin": fin.isoformat()})
        return resultat

    async def async_serie_evenement(self, evenement: dict[str, Any]) -> dict[str, Any]:
        """Courbes d'un événement (graphique de l'onglet Analyse)."""
        detail = {c: list(self.bilan.detail.get(c, [])) for c in (evenement.get("chauffages") or [evenement.get("piece")]) if c}
        piece = self.config.bilan.piece_de(next(iter(detail), "") or "")
        if piece is not None:
            detail[f"piece|{piece.id}"] = list(self.bilan.detail.get(f"piece|{piece.id}", []))
        debut = evenement["debut"][:10]
        heures = [h for h in self.bilan.heures[-24 * 40:] if h["h"][:10] >= debut[:10]][:48]
        return await self.hass.async_add_executor_job(
            module_analyse.serie_evenement, evenement, detail, heures, self.config.bilan
        )

    def infos_forcages(self, maintenant: datetime | None = None) -> dict[str, dict[str, Any]]:
        """Forçages en cours : fin et minutes restantes (panneau, entités)."""
        maintenant = maintenant or dt_util.now()
        return {
            e: {"debut": f.debut.isoformat(), "fin": f.fin.isoformat(), "restant_min": round(f.restant_min(maintenant))}
            for e, f in self.forcages.items()
        }

    async def async_forcer(self, entity_id: str, duree_min: float | None = None) -> None:
        """Force un relais (chauffe-eau) en marche pendant ``duree_min`` (durée proposée sinon)."""
        relais = self.config.relais.get(entity_id)
        if relais is None:
            raise ServiceValidationError(tr("Relais inconnu : {entite}", entite=entity_id))
        maintenant = dt_util.now()
        if self.modes.etat(maintenant).effectif == EFFECTIF_ARRET:
            raise ServiceValidationError(tr("Forçage impossible en mode Arrêt."))
        compteur = self.compteurs.get(entity_id)
        forcage = Forcage.demarrer(
            maintenant, duree_min if duree_min is not None else relais.forcage_min,
            compteur is not None and compteur.eau_chaude,
        )
        self.forcages[entity_id] = forcage
        nom = relais.nom or (self.hass.states.get(entity_id).name if self.hass.states.get(entity_id) else entity_id)
        self._journaliser(
            entity_id,
            tr("Forçage de {nom} : chauffe pendant {minutes} min, jusqu'à {heure}", nom=nom,
               minutes=f"{forcage.restant_min(maintenant):.0f}", heure=f"{dt_util.as_local(forcage.fin):%H:%M}"),
        )
        await self.async_enregistrer_etat()
        await self.async_recalculer(tr("Forçage de {nom}", nom=nom))

    async def async_annuler_forcage(self, entity_id: str) -> None:
        """Arrête le forçage d'un relais ; il reprend la cascade et les heures creuses."""
        forcage = self.forcages.pop(entity_id, None)
        if forcage is None:
            return
        duree = (dt_util.now() - forcage.debut).total_seconds() / 60
        self._journaliser(entity_id, tr("Forçage arrêté à la demande après {minutes} min", minutes=f"{duree:.0f}"))
        await self.async_enregistrer_etat()
        await self.async_recalculer(tr("Forçage arrêté : {entite}", entite=entity_id))

    async def async_annuler_manuel(self, entity_id: str) -> None:
        """Oublie le réglage manuel d'un chauffage ; il reprend son planning."""
        if self.manuelles.pop(entity_id, None) is not None:
            await self.async_enregistrer_etat()
        await self.async_recalculer(tr("Réglage manuel annulé : {entite}", entite=entity_id))

    async def async_definir_modele(self, entity_id: str, modele_id: str | None) -> None:
        """Change le modèle actif d'un chauffage et l'enregistre."""
        chauffage = self.config.chauffages.get(entity_id)
        if chauffage is None:
            raise ServiceValidationError(tr("Chauffage inconnu : {entite}", entite=entity_id))
        if modele_id is not None and modele_id not in self.config.modeles:
            raise ServiceValidationError(tr("Modèle inconnu : {modele}", modele=modele_id))
        chauffage.modele_id = modele_id
        await self.async_enregistrer_configuration()
        await self.async_recalculer(tr("Modèle changé pour {nom}", nom=self.nom_chauffage(chauffage)))

    async def async_definir_ignorer_tempo(self, ignorer: bool) -> None:
        """Interrupteur général « Ignorer Tempo » : toutes les grilles Tempo deviennent vraies."""
        self.config.reglages.ignorer_tempo = ignorer
        await self.async_enregistrer_configuration()
        await self.async_recalculer(
            tr("Tempo ignoré") if ignorer else tr("Tempo de nouveau pris en compte")
        )

    async def async_remplacer_configuration(self, donnees: dict[str, Any]) -> Configuration:
        """Valide puis remplace toute la configuration (import ou panneau)."""
        self._analyses.clear()  # les analyses gardées dépendent des réglages (pièces, zones…)
        nouvelle = Configuration.depuis_dict(donnees)
        erreurs: list[str] = []
        for planning in nouvelle.plannings.values():
            erreurs.extend(valider_planning(planning))
        for programme in nouvelle.programmes.values():
            erreurs.extend(
                tr("Programme {programme} : planning inconnu {planning}", programme=programme.nom, planning=p)
                for p in programme.jours.values()
                if p not in nouvelle.plannings
            )
        for modele in nouvelle.modeles.values():
            erreurs.extend(
                tr("Modèle {modele} : programme inconnu {programme}", modele=modele.nom, programme=p)
                for p in modele.programmes.values()
                if p not in nouvelle.programmes
            )
        if erreurs:
            raise ServiceValidationError(tr("Configuration refusée : {erreurs}", erreurs=" ; ".join(erreurs)))
        chauffages_changes = (
            set(nouvelle.chauffages) != set(self.config.chauffages)
            or set(nouvelle.stocks) != set(self.config.stocks)  # capteurs des stocks
        )
        self.config = nouvelle
        await self.async_enregistrer_configuration()
        if chauffages_changes:
            # La liste des chauffages a changé : on recharge pour créer ou retirer leurs entités.
            # 0.16.10 : le panneau reste en place pendant ce rechargement (sinon Home Assistant
            # renvoyait l'utilisateur au tableau de bord par défaut après « Enregistrer »).
            self.hass.data[CLE_RECHARGEMENT] = True
            self.hass.config_entries.async_schedule_reload(self.entry.entry_id)
            return nouvelle
        self._suivre_thermostats()
        self._suivre_sources()
        await self.async_recalculer(tr("Configuration mise à jour"))
        return nouvelle
