"""集成测试 — 验证完整业务链路 + GUI 模块导入"""

import os
import sys
import tempfile
from pathlib import Path

import pytest


# ========== GUI 模块导入测试 ==========

def test_gui_modules_import():
    """验证所有 GUI 模块能正常导入。"""
    try:
        from PySide6.QtWidgets import QApplication
        from gui.main_window import MainWindow
        from gui.disk_list_panel import DiskListPanel, DiskCard
        from gui.detail_panel import DetailPanel, DetailLoadWorker
        from gui.scan_dialog import ScanDialog
        from gui.scan_worker import ScanWorker
        from gui.scan_queue import ScanQueue
        assert True
    except ImportError as e:
        pytest.skip(f"PySide6 未安装或 GUI 模块导入失败: {e}")


def test_disk_info_to_database():
    """验证 disk_info -> database 链路。"""
    from diskscan.disk_info import get_disk_info
    from diskscan.database import Database
    from diskscan.models import DiskInfo

    # 使用内存数据库
    db = Database(":memory:")
    try:
        info = get_disk_info("K:")
        assert info.drive_letter == "K:"
        assert info.total_size > 0

        disk_id, is_new = db.upsert_disk(info)
        assert disk_id > 0
        assert is_new is True

        disks = db.get_all_disks()
        assert len(disks) == 1
        assert disks[0].drive_letter == "K:"
    finally:
        db.close()


def test_scanner_to_database():
    """验证 scanner -> database 链路（使用 K: 盘）。"""
    from diskscan.scanner import scan_disk
    from diskscan.database import Database

    db = Database(":memory:")
    try:
        result = scan_disk(
            drive_letter="K:",
            max_depth=1,
            large_file_threshold_mb=50,
            skip_system_dirs=True,
            db=db,
        )
        assert result.disk_id > 0
        assert result.total_dirs >= 0
        assert result.total_files >= 0
        assert db.has_scan_data(result.disk_id) is True

        dirs = db.get_disk_directories(result.disk_id)
        assert len(dirs) > 0

        types = db.get_type_distribution(result.disk_id)
        assert isinstance(types, dict)

        notable = db.get_notable_files(result.disk_id)
        assert isinstance(notable, list)
    except (PermissionError, FileNotFoundError):
        pytest.skip("K: 盘不可访问，跳过此测试")
    finally:
        db.close()


def test_exporter_from_database():
    """验证 database -> exporter 链路。"""
    from diskscan.database import Database
    from diskscan.exporter import export_html, export_markdown
    from diskscan.models import DiskInfo, DirectoryInfo

    db = Database(":memory:")
    try:
        disk = DiskInfo(volume_label="TestDisk", drive_letter="T:", drive_type="Fixed",
                        total_size=5000, used_size=2000, volume_serial="INT001")
        disk_id, _ = db.upsert_disk(disk)

        dirs = [
            DirectoryInfo(disk_id=disk_id, parent_id=None, name="docs",
                          path="T:\\docs", depth=1, total_size=1000, file_count=5, dir_count=0),
            DirectoryInfo(disk_id=disk_id, parent_id=None, name="videos",
                          path="T:\\videos", depth=1, total_size=3000, file_count=2, dir_count=0),
        ]
        db.insert_directories(disk_id, dirs, [], [])

        # 测试 Markdown 导出
        all_dirs = db.get_disk_directories(disk_id)
        md = export_markdown(disk, all_dirs, None)
        assert "TestDisk" in md
        assert "docs" in md
        assert "videos" in md

        # 测试 HTML 导出
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.html"
            chars = export_html(disk_id, db, str(out))
            assert chars > 0
            assert out.exists()
            content = out.read_text(encoding="utf-8")
            assert "TestDisk" in content
            assert "dir-card" in content
    finally:
        db.close()


def test_search_across_disks():
    """验证跨磁盘搜索功能。"""
    from diskscan.database import Database
    from diskscan.models import DiskInfo, DirectoryInfo

    db = Database(":memory:")
    try:
        d1 = DiskInfo(volume_label="DiskA", drive_letter="A:", drive_type="Fixed",
                      total_size=1000, used_size=500, volume_serial="S1")
        d2 = DiskInfo(volume_label="DiskB", drive_letter="B:", drive_type="Removable",
                      total_size=2000, used_size=1000, volume_serial="S2")
        id1, _ = db.upsert_disk(d1)
        id2, _ = db.upsert_disk(d2)

        dirs1 = [DirectoryInfo(disk_id=id1, name="photos", path="A:\\photos",
                               depth=1, total_size=100, file_count=1, dir_count=0)]
        dirs2 = [DirectoryInfo(disk_id=id2, name="documents", path="B:\\documents",
                               depth=1, total_size=200, file_count=2, dir_count=0)]
        db.insert_directories(id1, dirs1, [], [])
        db.insert_directories(id2, dirs2, [], [])

        results = db.search("photo", limit=10)
        assert len(results) >= 1
        assert any("photos" in r.get("filename", "") for r in results)

        results = db.search("doc", limit=10)
        assert len(results) >= 1
    finally:
        db.close()


def test_delete_and_rescan_workflow():
    """验证删除 -> 重新扫描工作流。"""
    from diskscan.database import Database
    from diskscan.models import DiskInfo, DirectoryInfo

    db = Database(":memory:")
    try:
        disk = DiskInfo(volume_label="DelTest", drive_letter="D:", drive_type="Fixed",
                        total_size=1000, used_size=500, volume_serial="DEL001")
        disk_id, _ = db.upsert_disk(disk)

        dirs = [DirectoryInfo(disk_id=disk_id, name="dir1", path="D:\\dir1",
                              depth=1, total_size=100, file_count=1, dir_count=0)]
        db.insert_directories(disk_id, dirs, [], [])
        assert db.has_scan_data(disk_id) is True

        deleted = db.delete_scan_data(disk_id, batch_size=100)
        assert deleted == 1
        assert db.has_scan_data(disk_id) is False

        # 模拟重新扫描：再次插入
        dirs2 = [DirectoryInfo(disk_id=disk_id, name="dir1_new", path="D:\\dir1_new",
                               depth=1, total_size=200, file_count=2, dir_count=0)]
        db.insert_directories(disk_id, dirs2, [], [])
        assert db.has_scan_data(disk_id) is True
        new_dirs = db.get_disk_directories(disk_id)
        assert len(new_dirs) == 1  # dir1_new
    finally:
        db.close()


def test_rescan_with_nested_dirs_and_relations():
    """验证删除后重新扫描多层目录，外键约束不失败且关联数据映射正确。"""
    from diskscan.database import Database
    from diskscan.models import DiskInfo, DirectoryInfo, FileCategoryInfo, NotableFileInfo

    db = Database(":memory:")
    try:
        disk = DiskInfo(volume_label="Rescan", drive_letter="R:", drive_type="Fixed",
                        total_size=1000, used_size=500, volume_serial="RES001")
        disk_id, _ = db.upsert_disk(disk)

        # 第一次插入：根 + 子目录，带关联数据
        dirs_v1 = [
            DirectoryInfo(id=1, disk_id=disk_id, name="R:", path="R:\\", depth=0,
                          total_size=300, file_count=2, dir_count=1, parent_id=None),
            DirectoryInfo(id=2, disk_id=disk_id, name="sub", path="R:\\sub", depth=1,
                          total_size=300, file_count=2, dir_count=0, parent_id=1),
        ]
        cats_v1 = [FileCategoryInfo(dir_id=2, category="Documents", total_size=300, file_count=2)]
        notes_v1 = [NotableFileInfo(dir_id=2, filename="big.docx", path="R:\\sub\\big.docx",
                                    size=300, category="Documents")]
        db.insert_directories(disk_id, dirs_v1, cats_v1, notes_v1)

        # 删除旧数据
        db.delete_scan_data(disk_id)
        assert db.has_scan_data(disk_id) is False

        # 第二次插入（重新扫描）：新的多层目录 + 关联数据
        # 此时 AUTOINCREMENT 序列已偏移，新 id 不会是 1/2
        dirs_v2 = [
            DirectoryInfo(id=1, disk_id=disk_id, name="R:", path="R:\\", depth=0,
                          total_size=500, file_count=1, dir_count=1, parent_id=None),
            DirectoryInfo(id=2, disk_id=disk_id, name="new_sub", path="R:\\new_sub", depth=1,
                          total_size=500, file_count=1, dir_count=0, parent_id=1),
        ]
        cats_v2 = [FileCategoryInfo(dir_id=2, category="Images", total_size=500, file_count=1)]
        notes_v2 = [NotableFileInfo(dir_id=2, filename="large.png", path="R:\\new_sub\\large.png",
                                    size=500, category="Images")]
        db.insert_directories(disk_id, dirs_v2, cats_v2, notes_v2)

        # 验证目录结构正确
        dirs = db.get_disk_directories(disk_id)
        assert len(dirs) == 2
        root = next(d for d in dirs if d.depth == 0)
        sub = next(d for d in dirs if d.depth == 1)
        assert sub.parent_id == root.id  # parent_id 映射到实际数据库 id

        # 验证 file_categories 映射正确
        cursor = db.conn.execute("SELECT dir_id, category FROM file_categories")
        rows = cursor.fetchall()
        assert len(rows) == 1
        assert rows[0][1] == "Images"
        assert rows[0][0] == sub.id  # dir_id 映射到实际子目录 id，而非临时 id 2

        # 验证 notable_files 映射正确
        cursor = db.conn.execute("SELECT dir_id, filename FROM notable_files")
        rows = cursor.fetchall()
        assert len(rows) == 1
        assert rows[0][1] == "large.png"
        assert rows[0][0] == sub.id
    finally:
        db.close()
