"""0.19.0 : droits des utilisateurs (profils) appliqués aux commandes, services et entités."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.chauffage_intelligent.const import DOMAIN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .test_integration import configuration_test, demarrer


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def _envoyer(client, message: dict) -> dict:
    await client.send_json_auto_id(message)
    return await client.receive_json()


async def test_profils_appliques(hass: HomeAssistant, hass_storage, hass_ws_client,
                                 hass_read_only_user, hass_read_only_access_token):
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage)
    coordinateur = entree.runtime_data
    panneaux = hass.data["frontend_panels"]
    assert panneaux["chauffage-intelligent"].require_admin  # défaut : panneau réservé aux admins

    admin = await hass_ws_client(hass)
    invite = await hass_ws_client(hass, hass_read_only_access_token)
    uid = hass_read_only_user.id

    # Profil par défaut « Utilisateur » : carte et coûts, pas de panneau
    carte = await _envoyer(invite, {"type": f"{DOMAIN}/carte"})
    assert carte["success"] and carte["result"]["droits"]["modes"] and not carte["result"]["droits"]["panneau"]
    assert (await _envoyer(invite, {"type": f"{DOMAIN}/couts", "periode": "7j"}))["success"]
    refus = await _envoyer(invite, {"type": f"{DOMAIN}/lire"})
    assert not refus["success"] and refus["error"]["code"] == "unauthorized"
    assert "Utilisateur" in refus["error"]["message"]
    # L'administrateur voit ses droits complets dans le panneau
    lu = await _envoyer(admin, {"type": f"{DOMAIN}/lire"})
    assert lu["result"]["droits"]["reglages"] and ["gestionnaire", "Gestionnaire"] in lu["result"]["profils"]

    # Service appelé par cet utilisateur : autorisé (modes) ; import : refusé
    await hass.services.async_call(DOMAIN, "definir_mode", {"mode": "invite"}, blocking=True,
                                   context=Context(user_id=uid))
    with pytest.raises(HomeAssistantError, match="Droit insuffisant"):
        await hass.services.async_call(DOMAIN, "importer_configuration", {"configuration": {}},
                                       blocking=True, context=Context(user_id=uid))

    # Profil « Lecture » : plus de modes ni de coûts (service, sélecteur, commande)
    config = configuration_test()
    config["droits"] = {"defaut": "utilisateur", "utilisateurs": {uid: "lecture"}}
    assert (await _envoyer(admin, {"type": f"{DOMAIN}/enregistrer", "configuration": config}))["success"]
    with pytest.raises(HomeAssistantError, match="Lecture"):
        await hass.services.async_call(DOMAIN, "definir_mode", {"mode": "automatique"}, blocking=True,
                                       context=Context(user_id=uid))
    selecteur = next(e for e in hass.states.async_entity_ids("select") if "mode" in e)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("select", "select_option",
                                       {"entity_id": selecteur, "option": "Automatique"},
                                       blocking=True, context=Context(user_id=uid))
    assert not (await _envoyer(invite, {"type": f"{DOMAIN}/couts", "periode": "7j"}))["success"]
    carte = await _envoyer(invite, {"type": f"{DOMAIN}/carte"})
    assert "solaire_eur" not in carte["result"]["gains_solaires"]
    # Une automatisation (sans utilisateur) n'est jamais limitée
    await hass.services.async_call(DOMAIN, "definir_mode", {"mode": "automatique"}, blocking=True)

    # Profil « Gestionnaire » : panneau visible des non-admins, seuls les plannings sont enregistrés
    config["droits"]["utilisateurs"][uid] = "gestionnaire"
    assert (await _envoyer(admin, {"type": f"{DOMAIN}/enregistrer", "configuration": config}))["success"]
    assert not panneaux["chauffage-intelligent"].require_admin
    lu = await _envoyer(invite, {"type": f"{DOMAIN}/lire"})
    assert lu["success"] and lu["result"]["droits"]["plannings"] and not lu["result"]["droits"]["reglages"]
    proposee = lu["result"]["configuration"]
    proposee["plannings"][0]["nom"] = "Renommé par le gestionnaire"
    proposee["reglages"]["consigne_invite"] = 25  # réglage : ignoré
    proposee["droits"]["utilisateurs"][uid] = "administrateur"  # élévation : ignorée
    reponse = await _envoyer(invite, {"type": f"{DOMAIN}/enregistrer", "configuration": proposee})
    assert reponse["success"] and reponse["result"]["partiel"]
    assert coordinateur.config.plannings["tous"].nom == "Renommé par le gestionnaire"
    assert coordinateur.config.reglages.consigne_invite != 25
    assert coordinateur.config.droits.utilisateurs[uid] == "gestionnaire"
    assert not (await _envoyer(invite, {"type": f"{DOMAIN}/modifier", "chemin": "reglages",
                                        "valeurs": {"consigne_invite": 25}}))["success"]

    # Retour au défaut : le panneau redevient réservé aux administrateurs, sans être retiré
    config["droits"] = {"defaut": "utilisateur", "utilisateurs": {}}
    assert (await _envoyer(admin, {"type": f"{DOMAIN}/enregistrer", "configuration": config}))["success"]
    assert panneaux["chauffage-intelligent"].require_admin
