"""Rend le sous-paquet ``logique`` importable sans Home Assistant."""
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "custom_components" / "chauffage_intelligent"))
