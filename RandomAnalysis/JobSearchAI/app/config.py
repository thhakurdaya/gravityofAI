"""Configuration and environment loading for JobSearchAI."""

from __future__ import annotations

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
COMPANIES_PATH = BASE_DIR / "companies.json"
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
DB_PATH = DATA_DIR / "jobsearch.db"


def load_env(env_path: Path = ENV_PATH) -> None:
    """Load simple KEY=VALUE lines from .env without requiring python-dotenv."""
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(env_path, override=False)
        return
    except ImportError:
        pass

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config() -> dict:
    load_env()
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def load_companies() -> list[dict]:
    if not COMPANIES_PATH.exists():
        return []
    return json.loads(COMPANIES_PATH.read_text(encoding="utf-8"))


def save_companies(companies: list[dict]) -> None:
    COMPANIES_PATH.write_text(json.dumps(companies, indent=2), encoding="utf-8")


def load_base_resume(cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    rel_path = cfg.get("candidate", {}).get("resume_path", "resume/base_resume.md")
    resume_path = BASE_DIR / rel_path
    if not resume_path.exists():
        return ""
    return resume_path.read_text(encoding="utf-8")
