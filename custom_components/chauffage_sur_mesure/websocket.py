"""API WebSocket utilisée par le panneau de configuration (étape suivante du lot 1)."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.const import __version__ as VERSION_HA
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .acces import exiger, profil_connexion
from .const import DOMAIN
from .panneau import async_enregistrer_panneau
from .logique.entites import GROUPES, decrire
from .logique.textes import tr
from .logique.droits import NOMS_PROFILS, PROFILS, droits_du_profil, fusionner_plannings
from .logique.planning import plage_en_cours, planning_du_jour


@callback
def async_enregistrer_websocket(hass: HomeAssistant) -> None:
    """Déclare les commandes WebSocket du panneau."""
    websocket_api.async_register_command(hass, ws_lire)
    websocket_api.async_register_command(hass, ws_enregistrer)
    websocket_api.async_register_command(hass, ws_modifier)
    websocket_api.async_register_command(hass, ws_carte)
    websocket_api.async_register_command(hass, ws_a_propos)
    websocket_api.async_register_command(hass, ws_couts)
    websocket_api.async_register_command(hass, ws_exporter)
    websocket_api.async_register_command(hass, ws_bilan)
    websocket_api.async_register_command(hass, ws_forcer)
    websocket_api.async_register_command(hass, ws_analyse)
    websocket_api.async_register_command(hass, ws_analyse_evenement)
    websocket_api.async_register_command(hass, ws_simuler)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/lire"})
@exiger("panneau")
@callback
def ws_lire(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Renvoie la configuration, l'état des modes, les décisions et le journal."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_configure", tr("Intégration non configurée"))
        return
    etat = coordinateur.modes.etat(dt_util.now())
    connection.send_result(
        msg["id"],
        {
            "configuration": coordinateur.config.vers_dict(),
            # 0.19.0 : droits de l'utilisateur du panneau, et liste des profils
            "droits": droits_du_profil(profil_connexion(hass, connection)),
            "profils": [[p, NOMS_PROFILS[p]] for p in PROFILS],
            "stocks": coordinateur.infos_stocks(),  # énergie : bilan de chaque stock
            "gains_solaires": coordinateur.infos_solaire(),  # énergie : gains du surplus solaire
            "prevision": coordinateur.infos_prevision(),  # prévision solaire calibrée
            "prevision_courte": coordinateur.prevision_courte,  # prévision +4 h (0.14.0)
            "enregistreur": coordinateur.enregistreur.resume(),  # enregistreur d'analyse (0.14.0)
            "bilan": coordinateur.bilan.resume(),  # bilan énergétique (0.14.1)
            "forcages": coordinateur.infos_forcages(),  # chauffe-eau forcés (0.14.3)
            "origine": coordinateur.infos_origine(),  # origine de l'électricité, prix réel (0.18.0)
            "zones": coordinateur.zones_chauffages(),  # zone HA de chaque chauffage : pièces proposées (0.14.2)
            "temperatures_pieces": {
                p.id: coordinateur.temperature_piece(p) for p in coordinateur.config.bilan.pieces
            },
            "vacances": _vacances(coordinateur),  # période de vacances en cours
            "saison": coordinateur.saison(),
            "saison_brute": coordinateur.saison_brute(),
            "horloge": coordinateur.horloge().isoformat(),
            # Lot 2 : ce que l'intégration lit en ce moment (affiché dans le panneau)
            "presence": {
                "maison": coordinateur.presence,
                "personnes": [
                    {"nom": m.nom, "present": m.present, "distance_km": m.distance_km}
                    for m in coordinateur.mesures_personnes
                ],
            },
            "tempo": coordinateur.infos_tempo(),  # 0.20.0 : source, état, alerte, lendemain
            "temperature_exterieure": coordinateur.temperature_exterieure,
            # Lot 3 : surplus solaire et anticipation du retour
            "solaire": {
                "surplus_w": coordinateur.mesure_surplus.surplus_w if coordinateur.mesure_surplus else None,
                "deficit_w": coordinateur.mesure_surplus.deficit_w if coordinateur.mesure_surplus else None,
                "detail": coordinateur.mesure_surplus.detail if coordinateur.mesure_surplus else None,
                "actifs": list(coordinateur.cascade.actifs),
                "satisfaits": sorted(coordinateur.cascade.satisfaits),
                "retour_vers": coordinateur.cascade.retour_cle,
            },
            "retours": coordinateur.infos_retours(),
            "quotidien": coordinateur.infos_quotidien(),
            "modes": {
                "effectif": etat.effectif,
                "demande": etat.mode_demande,
                "present_force": etat.present_force,
                "invite_fin": etat.invite_fin.isoformat() if etat.invite_fin else None,
            },
            "decisions": {
                entity_id: (
                    None
                    if d is None
                    else {"hvac_mode": d.hvac_mode, "consigne": d.consigne, "raison": d.raison}
                )
                for entity_id, d in coordinateur.decisions.items()
            },
            "journal": list(coordinateur.journal),  # 200 lignes, conservées au redémarrage
        },
    )


def _vacances(coordinateur) -> dict[str, Any] | None:
    """Période de vacances en cours (nom, fin, fin du mode), ou None."""
    v = coordinateur.vacances
    if v is None:
        return None
    return {"nom": v.nom, "fin": v.fin.isoformat(), "fin_mode": v.fin_mode.isoformat()}


def _nom_entite(hass: HomeAssistant, entity_id: str) -> str:
    """Nom d'une entité dans Home Assistant (friendly_name), sinon son identifiant."""
    etat = hass.states.get(entity_id)
    return (etat.attributes.get("friendly_name") if etat else None) or entity_id


def _plages_jour(coordinateur, chauffage, instant) -> list[list[float]] | None:
    """Plages du planning pour le jour de ``instant`` : [[début en minutes, consigne], ...].

    ``None`` : pas de planning ce jour-là (pas de modèle, saison sans programme,
    ou modèle à l'arrêt pour la saison). Ce sont les consignes PRÉVUES par le
    planning, sans le mode Absent, Tempo ni le surplus solaire.
    """
    saison = coordinateur.saison()
    modele = coordinateur.config.modeles.get(chauffage.modele_id or "")
    if modele is None or modele.mode_hvac(saison) == "off":
        return None
    jour = instant.weekday()
    planning = planning_du_jour(coordinateur.config, chauffage, saison, jour)
    if planning is None:
        return None
    # Plage d'arrêt (0.16.7) : consigne None (affichée « arrêt » par la carte)
    return [[p.debut, None if p.arret else p.temperature] for p in planning.plages.get(jour, [])]


def _planning_en_cours(config: Any, chauffage: Any, saison: str | None, horloge: Any) -> str | None:
    """Identifiant du planning qui s'applique en ce moment au chauffage (lien du panneau)."""
    if saison is None:
        return None
    plage = plage_en_cours(config, chauffage, saison, horloge)
    return plage.planning.id if plage else None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/carte"})
@exiger("carte")
@callback
def ws_carte(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Données de la carte du tableau de bord (lot 4), ouvertes à tout utilisateur connecté.

    Lecture seule et sans la configuration complète : la carte peut être
    affichée à des utilisateurs non administrateurs (famille, tablette).
    """
    droits = droits_du_profil(profil_connexion(hass, connection))  # 0.19.0
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_configure", tr("Intégration non configurée"))
        return
    maintenant = dt_util.now()
    horloge = coordinateur.horloge(maintenant)
    etat = coordinateur.modes.etat(maintenant)
    moyenne, _comptes = coordinateur.temperature_moyenne()
    config = coordinateur.config
    chauffages = []
    hors_service = []  # 0.17.0 : montrés seulement par la vue « automate » (contact Service ouvert)
    saison = coordinateur.saison()
    for entity_id, chauffage in config.chauffages.items():
        if chauffage.exclu:
            continue
        if not chauffage.zone_active:
            thermostat = hass.states.get(entity_id)
            decision = coordinateur.decisions.get(entity_id)
            hors_service.append({
                "entity_id": entity_id,
                "nom": chauffage.nom or (thermostat.attributes.get("friendly_name") if thermostat else None) or entity_id,
                "raison": decision.raison if decision else "Hors service",
                "etape": "service", "arret": True, "leve_par_manuel": False,
                "hvac_mode": decision.hvac_mode if decision else None,
                "consigne": decision.consigne if decision else None,
                "modele_id": chauffage.modele_id,
            })
            continue  # les autres vues ne montrent que les chauffages en service
        thermostat = hass.states.get(entity_id)
        decision = coordinateur.decisions.get(entity_id)
        prochaine = coordinateur.prochaines.get(entity_id)
        modele = config.modeles.get(chauffage.modele_id) if chauffage.modele_id else None
        chauffages.append(
            {
                "entity_id": entity_id,
                "nom": chauffage.nom
                or (thermostat.attributes.get("friendly_name") if thermostat else None)
                or entity_id,
                "temperature": thermostat.attributes.get("current_temperature") if thermostat else None,
                "consigne": decision.consigne if decision else None,
                "hvac_mode": decision.hvac_mode if decision else None,
                "raison": decision.raison if decision else None,
                "prochaine": (
                    {"heure": prochaine[0].isoformat(), "consigne": prochaine[1]} if prochaine else None
                ),
                "modele": modele.nom if modele else None,
                # 0.17.0 : vue « automate » — étape de la chaîne et liens vers le panneau
                "etape": decision.etape if decision else "",
                "cycle": entity_id in coordinateur.en_cycle,  # 0.21.0
                "arret": decision.arret if decision else False,
                "leve_par_manuel": decision.leve_par_manuel if decision else False,
                "modele_id": chauffage.modele_id,
                "planning_id": _planning_en_cours(config, chauffage, saison, horloge),
                # Lot carte v2 : action en cours et plannings du jour et du lendemain (frise)
                "hvac_action": thermostat.attributes.get("hvac_action") if thermostat else None,
                # 0.18.7 : zone d'un poêle multizone — le thermostat publie l'état du poêle
                # (commun aux zones) ; la zone ne chauffe que si son capteur de demande est actif.
                "demande_entite": config.bilan.demandes.get(entity_id) or None,
                "demande": (
                    (d := hass.states.get(config.bilan.demandes[entity_id])) is not None and d.state == "on"
                ) if config.bilan.demandes.get(entity_id) else None,
                "plages": {
                    "aujourdhui": _plages_jour(coordinateur, chauffage, horloge),
                    "demain": _plages_jour(coordinateur, chauffage, horloge + timedelta(days=1)),
                },
            }
        )
    connection.send_result(
        msg["id"],
        {
            "modes": {
                "effectif": etat.effectif,
                "demande": etat.mode_demande,
                "present_force": etat.present_force,
                "invite_fin": etat.invite_fin.isoformat() if etat.invite_fin else None,
            },
            "tempo": coordinateur.infos_tempo(),  # 0.20.0 : source, état, alerte, lendemain
            "version": hass.data.get(f"{DOMAIN}_version"),  # 0.20.3 : carte restée en cache ?
            "saison": coordinateur.saison(),
            "temperature_exterieure": coordinateur.temperature_exterieure,
            "personnes_presentes": [m.nom for m in coordinateur.mesures_personnes if m.present],
            "vacances": _vacances(coordinateur),
            # Détail : présent = dans le rayon de présence, pas forcément à la maison
            "personnes": [
                {"nom": m.nom, "present": m.present, "distance_km": m.distance_km}
                for m in coordinateur.mesures_personnes
            ],
            "personnes_suivies": len(coordinateur.mesures_personnes),
            "temperature_moyenne": moyenne,
            "chauffages": chauffages,
            "chauffages_hors_service": hors_service,
            "quotidien": [
                {"entity_id": e, "nom": (coordinateur.config.relais[e].nom or _nom_entite(hass, e)), **infos}
                for e, infos in coordinateur.infos_quotidien().items()
            ],
            "stocks": coordinateur.infos_stocks(),
            # 0.19.0 : l'économie en euros n'est donnée qu'aux profils qui voient les coûts
            "gains_solaires": {
                cle: coordinateur.infos_solaire()["jour"][cle] for cle in ("solaire_kwh", "solaire_eur")
                if cle != "solaire_eur" or droits["couts"]
            },
            "droits": droits,
        },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/enregistrer", vol.Required("configuration"): dict}
)
@exiger("plannings")
@websocket_api.async_response
async def ws_enregistrer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remplace la configuration.

    Administrateur : toute la configuration. Gestionnaire (0.19.0) : seules les parties
    plannings, programmes (saisons) et modèles sont reprises ; le reste est conservé tel
    qu'il est enregistré, quoi que le panneau envoie.
    """
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_configure", tr("Intégration non configurée"))
        return
    configuration = msg["configuration"]
    partiel = not droits_du_profil(profil_connexion(hass, connection))["reglages"]
    if partiel:
        configuration = fusionner_plannings(coordinateur.config.vers_dict(), configuration)
    try:
        await coordinateur.async_remplacer_configuration(configuration)
    except HomeAssistantError as erreur:
        connection.send_error(msg["id"], "configuration_refusee", str(erreur))
        return
    # Les droits ont pu changer : le panneau devient visible (ou non) des non-administrateurs
    await async_enregistrer_panneau(hass)
    connection.send_result(msg["id"], {"ok": True, "partiel": partiel})


# Langages comptés dans l'onglet « À propos » (extension -> nom affiché)
LANGAGES = {".py": "Python", ".js": "JavaScript", ".json": "JSON", ".yaml": "YAML"}


def compter_code(dossier: Path) -> dict[str, Any]:
    """Compte les fichiers et les lignes de l'intégration installée, par langage.

    ``lignes`` : toutes les lignes ; ``code`` : lignes non vides. Les caches
    Python (__pycache__) ne sont pas comptés. Appelé hors de la boucle d'événements.
    """
    langages: dict[str, dict[str, int]] = {}
    for fichier in sorted(dossier.rglob("*")):
        if not fichier.is_file() or "__pycache__" in fichier.parts or fichier.suffix not in LANGAGES:
            continue
        lignes = fichier.read_text(encoding="utf-8", errors="replace").splitlines()
        stats = langages.setdefault(LANGAGES[fichier.suffix], {"fichiers": 0, "lignes": 0, "code": 0})
        stats["fichiers"] += 1
        stats["lignes"] += len(lignes)
        stats["code"] += sum(1 for ligne in lignes if ligne.strip())
    total = {cle: sum(v[cle] for v in langages.values()) for cle in ("fichiers", "lignes", "code")}
    manifeste = json.loads((dossier / "manifest.json").read_text(encoding="utf-8"))
    return {"langages": langages, "total": total, "version": manifeste.get("version")}


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/a_propos"})
@exiger("panneau")  # 0.25.1 : comme les autres lectures du panneau
@websocket_api.async_response
async def ws_a_propos(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Onglet « À propos » : version, lignes de code, versions et taille de l'installation."""
    code = await hass.async_add_executor_job(compter_code, Path(__file__).parent)
    coordinateur = hass.data.get(DOMAIN)
    installation: dict[str, Any] = {}
    if coordinateur is not None:
        config = coordinateur.config
        installation = {
            "chauffages": len(config.chauffages),
            "chauffages_geres": sum(1 for c in config.chauffages.values() if not c.exclu),
            "relais": len(config.relais),
            "plannings": len(config.plannings),
            "programmes": len(config.programmes),
            "modeles": len(config.modeles),
            "personnes": len(config.reglages.personnes),
            "entrees_journal": len(coordinateur.journal),
            "enregistreur_lignes": len(coordinateur.enregistreur.lignes),
            "bilan_heures": len(coordinateur.bilan.heures),
            "bilan_evenements": len(coordinateur.bilan.evenements),
        }
    connection.send_result(
        msg["id"], {**code, "version_home_assistant": VERSION_HA, "installation": installation,
                    "entites": _inventaire_entites(hass)}
    )


def _inventaire_entites(hass: HomeAssistant) -> list[dict[str, Any]]:
    """0.19.1 : toutes les entités créées par l'intégration (registre des entités), avec
    leur état actuel, leur groupe et un commentaire (``logique/entites.py``)."""
    registre = er.async_get(hass)
    prefixe = f"{DOMAIN}_"
    resultat = []
    for entree in hass.config_entries.async_entries(DOMAIN):
        for e in er.async_entries_for_config_entry(registre, entree.entry_id):
            cle = e.unique_id[len(prefixe):] if e.unique_id.startswith(prefixe) else e.unique_id
            description = decrire(cle)
            etat = hass.states.get(e.entity_id)
            resultat.append({
                "entity_id": e.entity_id,
                "nom": (etat.attributes.get("friendly_name") if etat else None) or e.name or e.original_name or e.entity_id,
                "domaine": e.domain,
                "etat": etat.state if etat else None,
                "unite": (etat.attributes.get("unit_of_measurement") if etat else None) or e.unit_of_measurement,
                "groupe": description.groupe,
                "commentaire": description.commentaire,
                "desactivee": e.disabled_by is not None,
            })
    ordre = {g: i for i, g in enumerate(GROUPES)}
    resultat.sort(key=lambda x: (ordre.get(x["groupe"], len(ordre)), x["domaine"], x["nom"].casefold()))
    return resultat


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/exporter", vol.Optional("jours", default=14): vol.All(int, vol.Range(min=1, max=60))}
)
@exiger("panneau")
@callback
def ws_exporter(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Enregistreur d'analyse : export CSV des derniers jours (téléchargé par le panneau)."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    depuis = (dt_util.now() - timedelta(days=msg["jours"])).replace(tzinfo=None, second=0, microsecond=0)
    csv = coordinateur.enregistreur.csv(depuis.isoformat())
    connection.send_result(msg["id"], {"csv": csv, "lignes": csv.count("\n") - 1})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/analyse",
        vol.Required("debut"): str,
        vol.Required("fin"): str,
        vol.Optional("reference", default="precedente"): vol.In(["precedente", "annee"]),
    }
)
@exiger("panneau")
@websocket_api.async_response
async def ws_analyse(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Onglet Analyse (0.16.0) : écart d'une période avec sa référence, par cause.

    Dates locales ISO (« 2026-12-18T00:00 ») ; calcul à la demande en arrière-plan.
    """
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    debut, fin = dt_util.parse_datetime(msg["debut"]), dt_util.parse_datetime(msg["fin"])
    if debut is None or fin is None or fin <= debut:
        connection.send_error(msg["id"], "periode", tr("Période invalide"))
        return
    if debut.tzinfo is None:
        debut, fin = debut.replace(tzinfo=dt_util.get_default_time_zone()), fin.replace(tzinfo=dt_util.get_default_time_zone())
    connection.send_result(msg["id"], await coordinateur.async_analyser(debut, fin, msg["reference"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/simuler",
        vol.Required("debut"): str,
        vol.Required("fin"): str,
        vol.Required("ecart"): vol.All(vol.Coerce(float), vol.Range(min=-5, max=5)),
        vol.Optional("piece", default=""): str,
    }
)
@exiger("panneau")
@websocket_api.async_response
async def ws_simuler(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Simulateur de coût (0.23.0) : la période avec une consigne décalée (°C)."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    debut, fin = dt_util.parse_datetime(msg["debut"]), dt_util.parse_datetime(msg["fin"])
    if debut is None or fin is None or fin <= debut:
        connection.send_error(msg["id"], "periode", tr("Période invalide"))
        return
    if debut.tzinfo is None:
        debut, fin = debut.replace(tzinfo=dt_util.get_default_time_zone()), fin.replace(tzinfo=dt_util.get_default_time_zone())
    connection.send_result(msg["id"], await coordinateur.async_simuler(debut, fin, msg["ecart"], msg["piece"]))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/analyse_evenement", vol.Required("evenement"): dict}
)
@exiger("panneau")
@websocket_api.async_response
async def ws_analyse_evenement(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Courbes d'un événement de l'analyse (graphique ouvert au clic)."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    evenement = msg["evenement"]
    if not isinstance(evenement.get("debut"), str):
        connection.send_error(msg["id"], "evenement", tr("Événement invalide"))
        return
    connection.send_result(msg["id"], await coordinateur.async_serie_evenement(evenement))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/forcer",
        vol.Required("entity_id"): str,
        vol.Optional("duree"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=5, max=720))),
        vol.Optional("arreter", default=False): bool,
    }
)
@exiger("modes")
@websocket_api.async_response
async def ws_forcer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Forçage d'un chauffe-eau depuis le panneau (0.14.3) : lancer ou arrêter."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    try:
        if msg["arreter"]:
            await coordinateur.async_annuler_forcage(msg["entity_id"])
        else:
            await coordinateur.async_forcer(msg["entity_id"], msg.get("duree"))
    except HomeAssistantError as erreur:
        connection.send_error(msg["id"], "refuse", str(erreur))
        return
    connection.send_result(msg["id"], {"forcages": coordinateur.infos_forcages()})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/bilan", vol.Optional("jours", default=7): vol.All(int, vol.Range(min=1, max=3660))}
)
@exiger("panneau")
@callback
def ws_bilan(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Bilan énergétique (0.14.1) : journées et événements des derniers jours (base de l'onglet Analyse)."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    bilan = coordinateur.bilan
    depuis = (dt_util.now() - timedelta(days=msg["jours"])).date().isoformat()
    connection.send_result(msg["id"], {
        "jours": [j for j in bilan.jours if j["j"] >= depuis],
        "evenements": [e for e in bilan.evenements if e["debut"][:10] >= depuis],
        "en_cours": list((bilan.en_cours.get("evenements") or {}).values()),
    })


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/couts", vol.Optional("periode", default="7j"): vol.In(["7j", "31j", "12m"])}
)
@exiger("couts")
@callback
def ws_couts(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Vue « Coûts » de la carte : coûts par jour (7 ou 31 jours) ou par mois (12 mois)."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_charge", tr("Intégration non chargée"))
        return
    connection.send_result(msg["id"], coordinateur.historique_couts(msg["periode"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/modifier",
        vol.Required("chemin"): str,
        vol.Required("valeurs"): dict,
    }
)
@exiger("reglages")
@websocket_api.async_response
async def ws_modifier(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Modifie une partie de la configuration sans la renvoyer entière (administrateurs).

    ``chemin`` désigne un dictionnaire de la configuration, clés séparées par des points
    (ex. « reglages.solaire », « prevision ») ; ``valeurs`` y est fusionné. 0.18.4 : dans
    une liste, un élément se désigne par son ``id``, son ``entity_id`` ou son rang
    (ex. « stocks.pellets.consommateurs.sensor.etat_du_poele.etats » — les points d'un
    entity_id sont reconnus). Le reste de
    la configuration est conservé tel quel, puis l'ensemble est validé et enregistré
    comme avec « enregistrer ». Renvoie la partie modifiée, telle qu'enregistrée.
    """
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        connection.send_error(msg["id"], "non_configure", tr("Intégration non configurée"))
        return
    configuration = coordinateur.config.vers_dict()
    cible = _descendre(configuration, msg["chemin"])
    if not isinstance(cible, dict):
        connection.send_error(msg["id"], "chemin_inconnu", f"Chemin inconnu : {msg['chemin']}")
        return
    inconnues = sorted(set(msg["valeurs"]) - set(cible))
    if inconnues:
        connection.send_error(msg["id"], "cle_inconnue", tr("Clé(s) inconnue(s) : {cles}", cles=", ".join(inconnues)))
        return
    cible.update(msg["valeurs"])
    try:
        await coordinateur.async_remplacer_configuration(configuration)
    except HomeAssistantError as erreur:
        connection.send_error(msg["id"], "configuration_refusee", str(erreur))
        return
    connection.send_result(msg["id"], _descendre(coordinateur.config.vers_dict(), msg["chemin"]))


def _descendre(racine: Any, chemin: str) -> Any:
    """Suit un chemin « a.b.c » dans la configuration ; None si introuvable.

    Dans une liste, un segment désigne l'élément d'``id`` ou d'``entity_id`` égal, ou son
    rang ; un entity_id contenant un point est reconnu en essayant deux segments à la fois.
    """
    segments = chemin.split(".")
    cible = racine
    i = 0
    while i < len(segments):
        cle = segments[i]
        if isinstance(cible, dict):
            if cle not in cible:
                return None
            cible = cible[cle]
            i += 1
        elif isinstance(cible, list):
            for largeur in (2, 1):
                nom = ".".join(segments[i:i + largeur])
                trouve = next((e for e in cible if isinstance(e, dict)
                               and nom in (e.get("id"), e.get("entity_id"))), None)
                if trouve is not None:
                    cible, i = trouve, i + largeur
                    break
            else:
                if not cle.isdigit() or int(cle) >= len(cible):
                    return None
                cible, i = cible[int(cle)], i + 1
        else:
            return None
    return cible
