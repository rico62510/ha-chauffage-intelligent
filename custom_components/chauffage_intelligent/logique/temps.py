"""Comparaison des délais exprimés en minutes.

Les décisions sont recalculées à chaque minute (à hh:mm:05) et après chaque
changement d'une source. D'une minute à l'autre, l'heure de passage varie de
quelques millisecondes : un délai d'une minute mesuré entre deux passages peut
valoir 59,99 s et ne serait atteint qu'au passage suivant, soit une minute trop
tard. Une tolérance de quelques secondes évite ce décalage.
"""
from __future__ import annotations

from datetime import datetime, timedelta

TOLERANCE = timedelta(seconds=5)


def ecoule(depuis: datetime, maintenant: datetime, minutes: float) -> bool:
    """Vrai si au moins ``minutes`` se sont écoulées depuis ``depuis`` (tolérance comprise)."""
    return maintenant - depuis >= timedelta(minutes=minutes) - TOLERANCE
