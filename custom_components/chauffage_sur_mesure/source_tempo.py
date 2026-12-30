"""Lecture du service Tempo en ligne (0.20.0), avec la session HTTP de Home Assistant.

Le coordinateur appelle :func:`async_lire_service` quand le cache le demande
(``CacheTempo.a_relire``) ; la lecture se fait en tâche de fond, jamais pendant un calcul.
Une erreur (Internet coupé, service en panne, réponse illisible) n'efface rien : le cache
garde les couleurs connues et note l'erreur pour l'avertissement de la carte.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .logique.tempo import CacheTempo, ReglagesTempo
from .logique.textes import tr

_LOGGER = logging.getLogger(__name__)
DELAI_S = 15  # délai maximal d'une requête


async def _lire_json(session: aiohttp.ClientSession, url: str) -> Any:
    """GET ``url`` → JSON ; lève une exception explicite en cas d'erreur."""
    async with asyncio.timeout(DELAI_S):
        async with session.get(url, headers={"Accept": "application/json"}) as reponse:
            if reponse.status != 200:
                raise ValueError(tr("réponse HTTP {code}", code=reponse.status))
            return await reponse.json(content_type=None)


async def async_lire_service(hass: HomeAssistant, reglages: ReglagesTempo, cache: CacheTempo,
                             maintenant: datetime) -> bool:
    """Lit les couleurs du jour et du lendemain, puis les tarifs et les jours restants.

    Renvoie True si une couleur a changé (le coordinateur recalcule alors aussitôt).
    """
    session = async_get_clientsession(hass)
    avant = dict(cache.jours)
    base = reglages.url.rstrip("/")
    try:
        for chemin in ("jourTempo/today", "jourTempo/tomorrow"):
            cache.integrer_jour(await _lire_json(session, f"{base}/{chemin}"))
        if not cache.jours:
            raise ValueError(tr("aucune couleur dans la réponse"))
    except (aiohttp.ClientError, TimeoutError, ValueError) as erreur:
        message = tr("délai dépassé") if isinstance(erreur, TimeoutError) else str(erreur) or type(erreur).__name__
        if cache.erreur != message:
            _LOGGER.warning("Service Tempo injoignable (%s) : la couleur en mémoire reste utilisée", message)
        cache.noter_echec(maintenant, message)
        return False
    # Tarifs et jours restants : facultatifs, une erreur ici ne compte pas comme une panne
    extras = True
    for chemin, integrer in (("tarifs", cache.integrer_tarifs), ("stats", cache.integrer_stats)):
        try:
            integrer(await _lire_json(session, f"{base}/{chemin}"))
        except (aiohttp.ClientError, TimeoutError, ValueError) as erreur:
            extras = False
            _LOGGER.debug("Service Tempo : %s illisible (%s)", chemin, erreur)
    if cache.erreur:
        _LOGGER.info("Service Tempo de nouveau joignable")
    cache.noter_reussite(maintenant, extras=extras)
    return cache.jours != avant
