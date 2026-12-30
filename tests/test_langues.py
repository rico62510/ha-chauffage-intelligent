"""Multilingue (0.21.0) : chaque texte de l'interface et des messages existe dans toutes les langues."""
import json
from pathlib import Path

import pytest

from logique.langues import LANGUES_TRADUITES, controler, extraire, textes_du_dossier

INTEGRATION = Path(__file__).resolve().parents[1] / "custom_components" / "chauffage_intelligent"


def test_extraction():
    source = '''tr("Arrêt") + tr('l\\'eau') + n_(`Été`) + tr(`x ${y}`) + tr("A {n}", { n })'''
    assert extraire(source) == {"Arrêt", "l'eau", "Été", "A {n}"}


@pytest.mark.parametrize("langue", LANGUES_TRADUITES)
def test_catalogue_complet(langue):
    textes = textes_du_dossier(INTEGRATION)
    catalogue = json.loads((INTEGRATION / "frontend" / "langues" / f"{langue}.json").read_text(encoding="utf-8"))
    problemes = controler(textes, catalogue)
    assert not problemes, f"{langue} : {len(problemes)} problème(s)\n" + "\n".join(problemes[:40])


def test_messages_en_anglais():
    """Les messages du serveur suivent la langue choisie, puis reviennent au français."""
    from logique import textes

    racine = Path(__file__).resolve().parents[1] / "custom_components" / "chauffage_intelligent"
    catalogue = json.loads((racine / "frontend" / "langues" / "en.json").read_text(encoding="utf-8"))
    try:
        textes.definir_langue("en", catalogue)
        assert textes.tr("Mode Absent ({saison})", saison="x") == "Away mode (x)"
        assert textes.tr("Tempo indisponible (secours : pas de chauffe)").startswith("Tempo")
        assert textes.heure(390) == "06:30"
        assert textes.code_langue("pt") == "en"
    finally:
        textes.definir_langue("fr", {})
    assert textes.tr("Mode Absent ({saison})", saison="x") == "Mode Absent (x)"
