"""Traductions de Home Assistant (0.25.2) : assistant d'ajout, services, entités.

``strings.json`` est la source (en français). Chaque fichier ``translations/<langue>.json``
doit avoir exactement les mêmes clés et les mêmes emplacements {…} ; ``fr.json`` doit être
identique à la source. Sinon Home Assistant affiche un texte périmé ou repasse en anglais
(défaut signalé à la relecture du catalogue pour la 0.25.0).
"""
import json
import re
from pathlib import Path

import pytest

DOSSIER = Path(__file__).resolve().parent.parent / "custom_components" / "chauffage_sur_mesure"
SOURCE = json.loads((DOSSIER / "strings.json").read_text(encoding="utf-8"))
LANGUES = sorted(p.stem for p in (DOSSIER / "translations").glob("*.json"))


def _aplatir(d, prefixe=""):
    sortie = {}
    for cle, valeur in d.items():
        if isinstance(valeur, dict):
            sortie.update(_aplatir(valeur, f"{prefixe}{cle}."))
        else:
            sortie[f"{prefixe}{cle}"] = valeur
    return sortie


def test_toutes_les_langues_presentes():
    assert {"fr", "en", "de", "nl", "es", "it"} <= set(LANGUES)


@pytest.mark.parametrize("langue", LANGUES)
def test_memes_cles_et_emplacements(langue):
    source = _aplatir(SOURCE)
    cible = _aplatir(json.loads((DOSSIER / "translations" / f"{langue}.json").read_text(encoding="utf-8")))
    assert set(cible) == set(source), f"{langue} : clés manquantes {set(source) - set(cible)}, en trop {set(cible) - set(source)}"
    for cle, texte in source.items():
        assert set(re.findall(r"\{\w+\}", texte)) == set(re.findall(r"\{\w+\}", cible[cle])), f"{langue} : {cle}"


def test_francais_identique_a_la_source():
    assert json.loads((DOSSIER / "translations" / "fr.json").read_text(encoding="utf-8")) == SOURCE
