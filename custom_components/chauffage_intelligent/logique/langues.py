"""Textes multilingues (0.21.0) : extraction des textes à traduire et contrôle des catalogues.

Le français est la langue source : le texte français sert de clé. Les traductions sont dans
``frontend/langues/<code>.json`` sous la forme ``{"texte français": "traduction"}`` ; un même
catalogue sert au panneau, à la carte et aux messages produits par l'intégration (raisons,
journal, avertissements).

Textes à traduire repérés dans le code :
* JavaScript : ``tr("…")`` et ``n_("…")`` (guillemets droits ou accents graves sans ``${}``) ;
* Python : ``tr("…")`` et ``n_("…")`` (guillemets simples ou doubles).

Les paramètres s'écrivent ``{nom}`` et doivent être les mêmes dans chaque traduction.
Module pur (pas de Home Assistant), utilisé par les tests et par ``textes.py``.
"""
from __future__ import annotations

from pathlib import Path
import re

LANGUES = ("fr", "en", "de", "nl", "es", "it")
LANGUES_TRADUITES = LANGUES[1:]

# tr("…") ou n_("…") : chaîne JavaScript ou Python entre " ou ', ou `…` sans interpolation
_APPEL = re.compile(
    r"""\b(?:tr|n_)\(\s*(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\$]|\\.)*)`)\s*[,)]"""
)
_PARAMETRE = re.compile(r"\{(\w+)\}")


def _decoder(brut: str) -> str:
    """Décode les échappements simples d'une chaîne du code source (\\" \\' \\n \\\\)."""
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), brut)


def extraire(texte_source: str) -> set[str]:
    """Textes à traduire d'un fichier source."""
    return {_decoder(next(g for g in m.groups() if g is not None)) for m in _APPEL.finditer(texte_source)}


def textes_du_dossier(dossier: Path) -> set[str]:
    """Textes à traduire de l'intégration (fichiers .js du dossier frontend et .py)."""
    textes: set[str] = set()
    for fichier in sorted(dossier.rglob("*")):
        if fichier.suffix in (".js", ".py") and "langues" not in fichier.parts and fichier.name != "langues.py":
            textes |= extraire(fichier.read_text(encoding="utf-8"))
    return textes


def parametres(texte: str) -> set[str]:
    """Noms des paramètres {x} d'un texte."""
    return set(_PARAMETRE.findall(texte))


def controler(textes: set[str], catalogue: dict[str, str]) -> list[str]:
    """Problèmes d'un catalogue : texte manquant ou vide, paramètres différents, clé inutile."""
    problemes = []
    for texte in sorted(textes):
        traduction = catalogue.get(texte)
        if not traduction or not traduction.strip():
            problemes.append(f"manquant : {texte!r}")
        elif parametres(traduction) != parametres(texte):
            problemes.append(f"paramètres différents : {texte!r} → {traduction!r}")
    for cle in sorted(set(catalogue) - textes):
        problemes.append(f"inutilisé : {cle!r}")
    return problemes
