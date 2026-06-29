"""扫描引擎测试"""

import pytest


def test_scan_progress_callback(db):
    """验证 on_progress 被正确调用。"""
    from diskscan.scanner import scan_disk

    progress_calls = []

    def on_progress(path, count, pct):
        progress_calls.append((path, count))

    try:
        scan_disk(
            drive_letter="K:",
            max_depth=2,
            large_file_threshold_mb=50,
            skip_system_dirs=True,
            db=db,
            on_progress=on_progress,
        )
        assert len(progress_calls) > 0
    except (PermissionError, FileNotFoundError):
        pytest.skip("K: 盘不可访问，跳过此测试")


def test_scan_skip_system_dirs(db):
    from diskscan.scanner import scan_disk, SKIP_DIRS

    try:
        result = scan_disk(
            drive_letter="K:",
            max_depth=2,
            large_file_threshold_mb=50,
            skip_system_dirs=True,
            db=db,
        )
        assert result.total_dirs > 0
    except (PermissionError, FileNotFoundError):
        pytest.skip("K: 盘不可访问，跳过此测试")


def test_scan_ignores_configured_dirs(tmp_path):
    """验证忽略目录被记录但不递归展开。"""
    import os
    from diskscan.scanner import scan_disk
    from diskscan.database import Database
    from diskscan.ignore_config import ensure_default_config

    db = Database(":memory:")
    try:
        # 准备临时目录结构
        root = tmp_path / "testdisk"
        root.mkdir()
        (root / "src").mkdir()
        (root / "src" / "main.py").write_text("hello")
        (root / "node_modules").mkdir()
        (root / "node_modules" / "big").mkdir()
        (root / "node_modules" / "big" / "file.bin").write_bytes(b"x" * 1000)

        # 确保配置文件包含 node_modules
        config_path = os.path.join(str(tmp_path), "scan_ignore.json")
        ensure_default_config(config_path)

        result = scan_disk(str(root), max_depth=5, large_file_threshold_mb=50,
                           skip_system_dirs=True, db=db)

        dirs = db.get_disk_directories(result.disk_id)
        names = {d.name for d in dirs}
        assert "node_modules" in names
        ignored = next(d for d in dirs if d.name == "node_modules")
        assert ignored.is_ignored is True
        assert ignored.file_count == 0
        assert ignored.dir_count == 0
        # 父目录 testdisk 不应该把 node_modules 内部的文件算进去
        testdisk = next(d for d in dirs if d.name == "testdisk")
        assert testdisk.file_count == 1  # 只有 main.py
    finally:
        db.close()
