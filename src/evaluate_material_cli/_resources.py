"""Locate rubric and model YAMLs in a checkout or installed wheel."""

from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent
RESOURCE_ROOT = _PACKAGE_DIR if (_PACKAGE_DIR / "rubrics").is_dir() else _PACKAGE_DIR.parents[1]
