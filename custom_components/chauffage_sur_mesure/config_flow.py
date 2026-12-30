"""Ajout de l'intégration depuis Paramètres → Appareils et services.

Aucun champ à remplir : toute la configuration se fait ensuite dans le
panneau de l'intégration (ou par le service d'import).
"""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, NOM


class FluxConfiguration(ConfigFlow, domain=DOMAIN):
    """Assistant d'ajout : une seule instance possible."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Étape unique : affiche la confirmation, puis crée l'entrée."""
        if user_input is not None:
            return self.async_create_entry(title=NOM, data={})
        return self.async_show_form(step_id="user")
