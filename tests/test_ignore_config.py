import json
import os
import tempfile

from diskscan.ignore_config import load_ignore_config, DEFAULT_IGNORE_NAMES, ensure_default_config


def test_ensure_default_config_creates_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "scan_ignore.json")
        assert not os.path.exists(path)
        names = ensure_default_config(path)
        assert os.path.exists(path)
        assert "node_modules" in names
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["version"] == 1
        assert any(r["name"] == "node_modules" for r in data["rules"])


def test_load_custom_config():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "scan_ignore.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "rules": [{"name": "custom_dir", "description": "test"}]}, f)
        names = load_ignore_config(path)
        assert names == {"custom_dir"}


def test_default_ignore_names_contains_common_dirs():
    assert "node_modules" in DEFAULT_IGNORE_NAMES
    assert ".git" in DEFAULT_IGNORE_NAMES
    assert "__pycache__" in DEFAULT_IGNORE_NAMES
    assert ".gradle" in DEFAULT_IGNORE_NAMES
