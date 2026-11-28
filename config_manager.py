"""本地 UI 配置（不含任何账号密码）。"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any


def _app_dir() -> Path:
    # PyInstaller 打包后把配置写在 exe 同目录，避免写进临时解压目录
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()
CONFIG_PATH = APP_DIR / "config.json"


def default_config() -> dict[str, Any]:
    return {
        "ui": {
            "always_on_top": True,  # 默认置顶开
            "opacity": 1.0,
            "theme": "indigo",  # 默认靛蓝色
            "refresh_interval_sec": 120,
            "compact_mode": True,
            "follow_foreground": True,  # 默认跟随前台开
            "window_x": None,
            "window_y": None,
            "last_provider": "cursor",
            "last_account_id": "cursor",
        }
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> dict[str, Any]:
    defaults = default_config()
    if not CONFIG_PATH.exists():
        save_config(defaults)
        return defaults
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        if not isinstance(user_cfg, dict):
            return defaults
        return _deep_merge(defaults, user_cfg)
    except Exception:
        return defaults


def save_config(config: dict[str, Any]) -> None:
    tmp_path = CONFIG_PATH.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, CONFIG_PATH)
