"""Provenance for every result: model version, hashes of the shipped data files, config hash."""
from __future__ import annotations

import hashlib
from functools import lru_cache

from . import __version__
from .atmosphere import DATA_DIR
from .cache import stable_hash
from .config import Config, SCHEMA_VERSION


@lru_cache(maxsize=1)
def data_file_hashes() -> dict[str, str]:
    """SHA-256 of every data file the model reads (the LBLRTM fit and its Phase 0 predecessor, AFGL profiles, validation set)."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(DATA_DIR.glob("*.npz"))}


def config_hash(cfg: Config) -> str:
    return stable_hash(cfg.to_dict())


def provenance(cfg: Config) -> dict:
    return dict(model="irsense", model_version=__version__, schema_version=SCHEMA_VERSION,
                data_files=data_file_hashes(), config_hash=config_hash(cfg))
