"""Enregistreur d'analyse (0.14.0).

L'intégration garde elle-même, minute par minute, les mesures qui servent à ses
décisions (production possible, consommation, batterie, surplus instantané et
lissé, équipements actifs, prix, mode, prévision courte). Ainsi l'analyse et le
rejeu de la cascade ne dépendent plus de l'historique de Home Assistant, que
l'utilisateur pourra trier et raccourcir à sa guise (phase finale).

Stockage compact : une ligne par minute, valeurs dans l'ordre de ``COLONNES`` ;
14 jours ≈ 20 000 lignes ≈ 1 Mo. Export CSV (séparateur « ; », virgule décimale).

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

COLONNES = (
    "instant", "production_w", "consommation_w", "batterie_w", "soc_pct",
    "surplus_w", "surplus_lisse_w", "deficit_lisse_w", "actifs", "prix_kwh",
    "mode", "prevision_1h_kwh", "prevision_4h_kwh", "indice_ciel",
)
DUREE_DEFAUT_JOURS = 14


@dataclass
class Enregistreur:
    """Lignes minute par minute, sur une durée glissante."""

    duree_jours: int = DUREE_DEFAUT_JOURS
    lignes: list[list[Any]] = field(default_factory=list)

    def ajouter(self, instant: datetime, valeurs: dict[str, Any]) -> bool:
        """Ajoute la ligne de la minute (une seule par minute). Vrai si ajoutée."""
        cle = instant.replace(second=0, microsecond=0).isoformat()
        if self.lignes and self.lignes[-1][0] == cle:
            return False
        ligne = [cle] + [_compact(valeurs.get(c)) for c in COLONNES[1:]]
        self.lignes.append(ligne)
        self.purger(instant)
        return True

    def purger(self, maintenant: datetime) -> None:
        """Retire les lignes plus anciennes que la durée gardée."""
        limite = (maintenant - timedelta(days=self.duree_jours)).replace(second=0, microsecond=0).isoformat()
        debut = 0
        while debut < len(self.lignes) and self.lignes[debut][0] < limite:
            debut += 1
        if debut:
            del self.lignes[:debut]

    def resume(self) -> dict[str, Any]:
        """Taille et période couverte (onglet À propos)."""
        return {
            "lignes": len(self.lignes),
            "debut": self.lignes[0][0] if self.lignes else None,
            "fin": self.lignes[-1][0] if self.lignes else None,
            "duree_jours": self.duree_jours,
        }

    def csv(self, depuis: str | None = None) -> str:
        """Export CSV (« ; », virgule décimale), éventuellement à partir d'un instant ISO."""
        sortie = [";".join(COLONNES)]
        for ligne in self.lignes:
            if depuis and ligne[0] < depuis:
                continue
            sortie.append(";".join(_texte(v) for v in ligne))
        return "\n".join(sortie) + "\n"

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"colonnes": list(COLONNES), "duree_jours": self.duree_jours, "lignes": self.lignes}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None, duree_jours: int = DUREE_DEFAUT_JOURS) -> Enregistreur:
        """Reconstruit l'enregistreur ; des colonnes d'une autre version sont réalignées."""
        d = donnees or {}
        colonnes = d.get("colonnes") or list(COLONNES)
        lignes = []
        for ligne in d.get("lignes") or []:
            if not isinstance(ligne, list) or len(ligne) != len(colonnes):
                continue
            valeurs = dict(zip(colonnes, ligne))
            lignes.append([valeurs.get(c) for c in COLONNES])
        return cls(duree_jours=duree_jours, lignes=lignes)


def _compact(valeur: Any) -> Any:
    if isinstance(valeur, float):
        return round(valeur, 3) if abs(valeur) < 10 else round(valeur)
    if isinstance(valeur, (list, tuple, set)):
        return ",".join(str(v) for v in valeur)
    return valeur


def _texte(valeur: Any) -> str:
    if valeur is None:
        return ""
    if isinstance(valeur, float):
        return str(valeur).replace(".", ",")
    return str(valeur).replace(";", ",")
