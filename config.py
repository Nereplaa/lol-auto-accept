import json
import os

CONFIG_PATH = "config.json"

DEFAULT_CONFIG = {
    "delay": 5,
    "topmost": False,
    "auto_ban_enabled": True,
    "auto_pick_enabled": True,
    "pick_priority": [],
    "ban_priority": [],
    "ban_delay_seconds": 5,
    "pick_delay_seconds": 2,
    "smart_ban_enabled": True,
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        cfg = DEFAULT_CONFIG.copy()
        save_config(cfg)
        return cfg
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for key, val in DEFAULT_CONFIG.items():
            if key not in cfg:
                cfg[key] = val
        return cfg
    except Exception:
        return DEFAULT_CONFIG.copy()


def save_config(cfg: dict) -> None:
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
