"""Sélecteurs : mode de la maison et modèle actif de chaque chauffage."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EntreeChauffage
from .acces import async_verifier
from .const import LIBELLES_MODES
from .coordinateur import Coordinateur
from .entite import EntiteChauffage
from .logique.modeles import Chauffage
from .logique.textes import tr

AUCUN_MODELE = "Aucun"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EntreeChauffage,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le sélecteur de mode et un sélecteur de modèle par chauffage."""
    coordinateur = entry.runtime_data
    entites: list[SelectEntity] = [SelecteurMode(coordinateur)]
    entites.extend(
        SelecteurModele(coordinateur, chauffage)
        for chauffage in coordinateur.config.chauffages.values()
    )
    async_add_entities(entites)


class SelecteurMode(EntiteChauffage, SelectEntity):
    """Mode demandé : Automatique, Présent forcé, Invité ou Arrêt.

    Quitter le mode Arrêt exige une action d'un utilisateur identifié : un
    appel venant d'une automatisation est refusé.
    """

    _attr_translation_key = "mode"
    _attr_icon = "mdi:home-thermometer"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité et ses libellés."""
        super().__init__(coordinateur, "mode")
        self._libelles = {code: tr(libelle) for code, libelle in LIBELLES_MODES.items()}
        self._codes = {libelle: code for code, libelle in self._libelles.items()}
        self._attr_options = list(self._libelles.values())

    @property
    def current_option(self) -> str:
        """Option affichée actuellement."""
        etat = self.coordinateur.modes.etat(dt_util.now())
        return self._libelles[etat.mode_demande]

    async def async_select_option(self, option: str) -> None:
        """Applique l'option choisie dans le tableau de bord."""
        await async_verifier(self.hass, self._context, "modes")  # 0.19.0 : droits
        utilisateur = self._context is not None and self._context.user_id is not None
        await self.coordinateur.async_definir_mode(self._codes[option], utilisateur)


class SelecteurModele(EntiteChauffage, SelectEntity):
    """Modèle actif d'un chauffage (changeable depuis le tableau de bord)."""

    _attr_icon = "mdi:calendar-clock"
    _attr_entity_category = EntityCategory.CONFIG  # réglage (0.14.1)

    def __init__(self, coordinateur: Coordinateur, chauffage: Chauffage) -> None:
        """Prépare l'entité et ses libellés."""
        super().__init__(coordinateur, f"modele_{chauffage.entity_id}")
        self._entity_id_chauffage = chauffage.entity_id
        self._attr_name = tr("{nom} modèle", nom=coordinateur.nom_chauffage(chauffage))

    @property
    def options(self) -> list[str]:
        """Modèles proposés : « Aucun » puis les modèles par ordre alphabétique."""
        noms = sorted(m.nom for m in self.coordinateur.config.modeles.values())
        return [AUCUN_MODELE, *noms]

    @property
    def current_option(self) -> str | None:
        """Option affichée actuellement."""
        chauffage = self.coordinateur.config.chauffages.get(self._entity_id_chauffage)
        if chauffage is None or chauffage.modele_id is None:
            return AUCUN_MODELE
        modele = self.coordinateur.config.modeles.get(chauffage.modele_id)
        return modele.nom if modele else AUCUN_MODELE

    async def async_select_option(self, option: str) -> None:
        """Applique l'option choisie dans le tableau de bord."""
        await async_verifier(self.hass, self._context, "plannings")  # 0.19.0 : droits
        modele_id = next(
            (m.id for m in self.coordinateur.config.modeles.values() if m.nom == option), None
        )
        await self.coordinateur.async_definir_modele(self._entity_id_chauffage, modele_id)
