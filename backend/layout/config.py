"""
layout/config.py
----------------
Configuration settings for document layout detection and classification.
Supports environment variables (.env) with safe production defaults.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
LAYOUTS_DIR = STORAGE_DIR / "layouts"


def _str_to_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on", "t")


@dataclass(frozen=True)
class LayoutConfig:
    """Configuration parameters for layout detection and page classification."""

    # Master toggle: default FALSE as required for Phase 5 backward compatibility
    enabled: bool = field(
        default_factory=lambda: _str_to_bool(os.getenv("ENABLE_LAYOUT_DETECTION"), default=False)
    )

    # PP-DocLayout-L model settings
    model_name: str = field(
        default_factory=lambda: os.getenv("LAYOUT_MODEL_NAME", "PP-DocLayout-L")
    )
    device: str = field(
        default_factory=lambda: os.getenv("LAYOUT_DEVICE", "cpu")
    )
    confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("LAYOUT_CONFIDENCE_THRESHOLD", "0.50"))
    )
    dpi: int = field(
        default_factory=lambda: int(os.getenv("LAYOUT_DPI", "150"))
    )
    batch_size: int = field(
        default_factory=lambda: int(os.getenv("LAYOUT_BATCH_SIZE", "1"))
    )
    model_dir: str | None = field(
        default_factory=lambda: os.getenv("LAYOUT_MODEL_DIR", None)
    )
    save_annotated: bool = field(
        default_factory=lambda: _str_to_bool(os.getenv("LAYOUT_SAVE_ANNOTATED"), default=True)
    )

    # Classification threshold settings
    table_min_area_share: float = field(
        default_factory=lambda: float(os.getenv("LAYOUT_TABLE_MIN_AREA", "0.15"))
    )
    figure_min_area_share: float = field(
        default_factory=lambda: float(os.getenv("LAYOUT_FIGURE_MIN_AREA", "0.15"))
    )
    text_heavy_min_area_share: float = field(
        default_factory=lambda: float(os.getenv("LAYOUT_TEXT_HEAVY_MIN_AREA", "0.60"))
    )

    # Output directories
    layouts_dir: Path = LAYOUTS_DIR


_config_instance: LayoutConfig | None = None


def get_layout_config() -> LayoutConfig:
    """Return singleton LayoutConfig instance."""
    global _config_instance
    if _config_instance is None:
        LAYOUTS_DIR.mkdir(parents=True, exist_ok=True)
        _config_instance = LayoutConfig()
    return _config_instance
