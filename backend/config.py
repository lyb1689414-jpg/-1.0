import json
import os
from cryptography.fernet import Fernet
from dataclasses import dataclass, field, asdict

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "data", "config.json")
KEY_FILE = os.path.join(os.path.dirname(__file__), "data", ".key")


def _get_or_create_key():
    os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE, "rb") as f:
            return f.read()
    key = Fernet.generate_key()
    with open(KEY_FILE, "wb") as f:
        f.write(key)
    return key


_fernet = Fernet(_get_or_create_key())


@dataclass
class AppConfig:
    api_key: str = ""
    api_secret: str = ""
    use_testnet: bool = True
    default_leverage: int = 10
    default_grid_profit_rate: float = 0.5
    max_loss_ratio: float = 0.3
    max_leverage: int = 20

    def encrypt(self, value: str) -> str:
        return _fernet.encrypt(value.encode()).decode()

    def decrypt(self, encrypted: str) -> str:
        return _fernet.decrypt(encrypted.encode()).decode()


def load_config():
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            data = json.load(f)
        cfg = AppConfig()
        for k, v in data.items():
            if hasattr(cfg, k):
                if k in ("api_key", "api_secret") and v:
                    try:
                        v = cfg.decrypt(v)
                    except Exception:
                        pass
                setattr(cfg, k, v)
        return cfg
    return AppConfig()


def save_config(cfg: AppConfig):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    data = asdict(cfg)
    for k in ("api_key", "api_secret"):
        if data.get(k):
            data[k] = cfg.encrypt(data[k])
    with open(CONFIG_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
