"""설정 파일 읽기와 저장.

config/app.yaml(기본값, git에 있음) 위에 config/app.local.yaml(이 PC만의 값, git 제외)을 덮어쓴다.
설정 화면에서 바꾼 값은 app.local.yaml에만 저장한다.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def default_config_dir() -> Path:
    env = os.environ.get("ROOTTECH_CONFIG_DIR")
    return Path(env) if env else REPO_ROOT / "config"


def deep_merge(base: dict, over: dict) -> dict:
    """base에 over를 재귀적으로 덮어쓴 새 dict를 돌려준다."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def read_yaml(path: Path) -> Any:
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def write_yaml(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    os.replace(tmp, path)


class AppConfig:
    """합쳐진 설정. cfg["plc"]["host"]처럼 읽는다."""

    def __init__(self, config_dir: Path | None = None):
        self.dir = Path(config_dir) if config_dir else default_config_dir()
        self.base_path = self.dir / "app.yaml"
        self.local_path = self.dir / "app.local.yaml"
        self.reload()

    def reload(self) -> None:
        base = read_yaml(self.base_path) or {}
        self.local = read_yaml(self.local_path) or {}
        self.data = deep_merge(base, self.local)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def save_local(self, section: str, values: dict) -> None:
        """한 섹션의 값을 app.local.yaml에 저장하고 다시 읽는다."""
        local = read_yaml(self.local_path) or {}
        local[section] = deep_merge(local.get(section) or {}, values)
        write_yaml(self.local_path, local)
        self.reload()

    def resolve_path(self, p: str) -> Path:
        """설정의 경로 값: ~ 확장, 상대 경로는 레포 기준."""
        path = Path(os.path.expanduser(p))
        return path if path.is_absolute() else REPO_ROOT / path

    @property
    def data_dir(self) -> Path:
        d = Path(os.path.expanduser(self.data["data_dir"]))
        d.mkdir(parents=True, exist_ok=True)
        return d
