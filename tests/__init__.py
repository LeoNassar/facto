"""Tests de Facto : rend importables le dossier facto/ et les tests entre eux."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / 'facto'):
    sys.path.insert(0, str(folder))
