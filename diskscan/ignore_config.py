"""扫描忽略配置加载 — 管理 data/scan_ignore.json"""

import json
import logging
from pathlib import Path

logger = logging.getLogger("ignore_config")

DEFAULT_IGNORE_NAMES = {
    # JS包管理
    "node_modules",
    ".pnpm-store",
    ".yarn",
    ".yarn-cache",
    ".npm",
    # Java构建
    ".m2",
    ".gradle",
    "build",
    "target",
    # Python
    "__pycache__",
    ".venv",
    "venv",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    # 版本控制
    ".git",
    ".svn",
    ".hg",
    # IDE
    ".idea",
    ".vscode",
    ".vs",
    # 缓存/临时
    ".cache",
    ".next",
    ".nuxt",
    ".parcel-cache",
    ".turbo",
    # 通用构建输出
    "dist",
    "out",
    "Debug",
    "Release",
}

DEFAULT_CONFIG = {
    "version": 1,
    "rules": [
        {"name": name, "description": ""}
        for name in sorted(DEFAULT_IGNORE_NAMES)
    ],
}


def ensure_default_config(config_path: str | Path) -> set[str]:
    """如果配置文件不存在，生成默认配置并返回规则名集合。"""
    config_path = Path(config_path)
    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        logger.info("生成默认忽略配置: %s", config_path)
    return load_ignore_config(config_path)


def load_ignore_config(config_path: str | Path) -> set[str]:
    """加载配置文件，返回忽略目录名集合。"""
    config_path = Path(config_path)
    with open(config_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    names = {r["name"] for r in data.get("rules", [])}
    logger.debug("加载忽略规则: %d rules", len(names))
    return names
