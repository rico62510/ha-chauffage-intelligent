"""Calculs sur les plannings : validation, plage en cours, prochaine consigne.

Règles des plages (cahier des charges, section « Plannings et plages horaires ») :

* on ne saisit que l'heure de début de chaque plage, au pas de 1 minute ;
* la 1re plage commence toujours à 00h00 ;
* chaque plage se termine au début de la suivante, la dernière à 23h59 ;
* deux plages ne peuvent pas avoir la même heure.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .modeles import MINUTES_PAR_JOUR, Chauffage, Configuration, Plage, Planning
from .textes import heure, tr


def texte_heure(minutes: int) -> str:
    """Convertit des minutes depuis minuit en texte « 06h30 » (« 06:30 » hors français)."""
    return heure(minutes)


def valider_plages(plages: list[Plage]) -> list[str]:
    """Renvoie la liste des erreurs d'une journée de plages (vide si tout va bien)."""
    erreurs: list[str] = []
    if not plages:
        return [tr("La journée doit contenir au moins la plage de 00h00.")]
    if plages[0].debut != 0:
        erreurs.append(tr("La première plage doit commencer à 00h00."))
    for precedente, suivante in zip(plages, plages[1:]):
        if suivante.debut == precedente.debut:
            erreurs.append(tr("Deux plages commencent à {heure}.", heure=texte_heure(suivante.debut)))
        elif suivante.debut < precedente.debut:
            erreurs.append(
                tr("La plage de {heure} doit être après celle de {precedente}.",
                   heure=texte_heure(suivante.debut), precedente=texte_heure(precedente.debut))
            )
    for plage in plages:
        if not 0 <= plage.debut < MINUTES_PAR_JOUR:
            erreurs.append(tr("Heure invalide : {minutes} minutes.", minutes=plage.debut))
    return erreurs


def valider_planning(planning: Planning) -> list[str]:
    """Vérifie chaque jour d'application du planning."""
    erreurs: list[str] = []
    for jour in planning.jours:
        plages = planning.plages.get(jour)
        if not plages:
            erreurs.append(f"{planning.nom} : aucune plage pour le jour {jour}.")
            continue
        erreurs.extend(f"{planning.nom}, jour {jour} : {e}" for e in valider_plages(plages))
    return erreurs


@dataclass
class PlageEnCours:
    """La plage active à un instant donné."""

    planning: Planning
    index: int
    debut: int  # minutes depuis minuit
    fin: int  # minutes depuis minuit ; 1439 = 23h59
    temperature: float
    arret: bool = False  # plage d'arrêt (0.16.7)


def plage_a(planning: Planning, jour: int, minute: int) -> PlageEnCours | None:
    """Plage du planning active au jour et à la minute donnés."""
    plages = planning.plages.get(jour)
    if jour not in planning.jours or not plages:
        return None
    index = 0
    for i, plage in enumerate(plages):
        if plage.debut <= minute:
            index = i
        else:
            break
    fin = plages[index + 1].debut if index + 1 < len(plages) else MINUTES_PAR_JOUR - 1
    return PlageEnCours(planning, index, plages[index].debut, fin, plages[index].temperature,
                        plages[index].arret)


def planning_du_jour(
    config: Configuration, chauffage: Chauffage, saison: str | None, jour: int
) -> Planning | None:
    """Planning qui s'applique au chauffage pour une saison et un jour donnés.

    Renvoie ``None`` quand le chauffage n'a pas de modèle, que le modèle n'a pas
    de programme pour la saison, ou que le programme ne couvre pas ce jour.
    """
    if saison is None or chauffage.modele_id is None:
        return None
    modele = config.modeles.get(chauffage.modele_id)
    if modele is None:
        return None
    programme = config.programmes.get(modele.programmes.get(saison, ""))
    if programme is None:
        return None
    planning = config.plannings.get(programme.jours.get(jour, ""))
    if planning is None or jour not in planning.jours:
        return None
    return planning


def plage_en_cours(
    config: Configuration, chauffage: Chauffage, saison: str | None, instant: datetime
) -> PlageEnCours | None:
    """Plage active pour ce chauffage à cet instant."""
    jour = instant.weekday()
    planning = planning_du_jour(config, chauffage, saison, jour)
    if planning is None:
        return None
    return plage_a(planning, jour, instant.hour * 60 + instant.minute)


def debut_plage_suivante(
    config: Configuration, chauffage: Chauffage, saison: str | None, instant: datetime
) -> datetime | None:
    """Heure de début de la prochaine plage (sert à la fin d'une consigne manuelle)."""
    prochaine = prochaine_consigne(config, chauffage, saison, instant)
    return prochaine[0] if prochaine else None


def prochaine_consigne(
    config: Configuration,
    chauffage: Chauffage,
    saison: str | None,
    instant: datetime,
    jours_max: int = 8,
) -> tuple[datetime, float | None] | None:
    """Prochain changement de plage après ``instant`` : (heure, température).

    Température ``None`` : la plage suivante est une plage d'arrêt.

    La saison est supposée inchangée sur la période parcourue. Le passage de
    minuit vers la 1re plage du lendemain compte comme un changement de plage.
    """
    minuit = instant.replace(hour=0, minute=0, second=0, microsecond=0)
    for decalage in range(jours_max):
        jour_date = minuit + timedelta(days=decalage)
        planning = planning_du_jour(config, chauffage, saison, jour_date.weekday())
        if planning is None:
            continue
        for plage in planning.plages.get(jour_date.weekday(), []):
            moment = jour_date + timedelta(minutes=plage.debut)
            if moment > instant:
                return moment, (None if plage.arret else plage.temperature)
    return None
