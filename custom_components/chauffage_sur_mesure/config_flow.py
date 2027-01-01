"""Ajout de l'intégration depuis Paramètres → Appareils et services.

Aucun champ à remplir : toute la configuration se fait ensuite dans le
panneau de l'intégration (ou par le service d'import).

0.25.0 : si l'ancienne version de cette intégration (« Chauffage intelligent », 0.21.0 ou
antérieure) est reconnue, l'assistant propose de la reprendre et montre l'entrée concernée.
Rien n'est repris sans ce choix explicite ; les autres entrées du domaine
``chauffage_intelligent`` (une autre intégration du même nom) ne sont jamais proposées.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .const import DOMAIN, NOM
from .migration import CLE_REPRISE, async_reconnaitre

# Choix « ne rien reprendre » dans l'étape de reprise
SANS_REPRISE = "aucune"


class FluxConfiguration(ConfigFlow, domain=DOMAIN):
    """Assistant d'ajout : une seule instance possible."""

    VERSION = 1

    def __init__(self) -> None:
        self._anciennes: list[dict[str, Any]] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirmation ; si une ancienne version est reconnue, passe à l'étape de reprise."""
        if user_input is not None:
            self._anciennes = await async_reconnaitre(self.hass)
            if self._anciennes:
                return await self.async_step_reprise()
            return self.async_create_entry(title=NOM, data={})
        return self.async_show_form(step_id="user")

    async def async_step_reprise(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Reprendre (ou non) l'ancienne version reconnue : choix explicite de l'utilisateur."""
        if user_input is not None:
            choix = user_input.get(CLE_REPRISE, SANS_REPRISE)
            valides = {a["entry_id"] for a in self._anciennes}
            data = {CLE_REPRISE: choix} if choix in valides else {}
            return self.async_create_entry(title=NOM, data=data)
        options = [
            SelectOptionDict(value=a["entry_id"], label=f"{a['titre']} · {a['entry_id']}")
            for a in self._anciennes
        ] + [SelectOptionDict(value=SANS_REPRISE, label="—")]
        schema = vol.Schema({
            vol.Required(CLE_REPRISE, default=self._anciennes[0]["entry_id"]): SelectSelector(
                SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST, translation_key=CLE_REPRISE)
            ),
        })
        liste = "\n".join(f"- {a['titre']} · `{a['entry_id']}` · {a['entites']}" for a in self._anciennes)
        return self.async_show_form(step_id="reprise", data_schema=schema, description_placeholders={"anciennes": liste})
