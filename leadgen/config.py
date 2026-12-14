"""Loads config.yaml and .env from the project root."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("LEADGEN_DATA_DIR", ROOT / "data"))

load_dotenv(ROOT / ".env")


@lru_cache
def settings() -> dict:
    path = Path(os.environ.get("LEADGEN_CONFIG", ROOT / "config.yaml"))
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None
