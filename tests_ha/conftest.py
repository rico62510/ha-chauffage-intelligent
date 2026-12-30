"""Réglages communs des tests Home Assistant.

0.21.0 : les messages de l'intégration suivent la langue du système. Le Home Assistant de
test est en anglais (identifiants d'entités anglais) mais les tests historiques vérifient
les textes français : les messages sont donc forcés en français ici ; le test multilingue
choisit lui-même sa langue.
"""
from unittest.mock import patch

import pytest

from custom_components.chauffage_intelligent.logique.textes import definir_langue


@pytest.fixture(autouse=True)
def messages_en_francais():
    with patch("custom_components.chauffage_intelligent.code_langue", return_value="fr"):
        yield
    definir_langue("fr", {})
