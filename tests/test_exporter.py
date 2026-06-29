"""报告导出器测试"""

import pytest
import tempfile
from pathlib import Path
from diskscan.models import DiskInfo, DirectoryInfo


def test_export_markdown_format(db):
    from diskscan.exporter import export_markdown

    disk = DiskInfo(volume_label="Test", drive_letter="T:", drive_type="Fixed",
                    total_size=10000, used_size=5000)
    dirs = [
        DirectoryInfo(disk_id=1, name="dir1", path="T:\\dir1", depth=1,
                      total_size=1000, file_count=10, dir_count=2),
        DirectoryInfo(disk_id=1, name="dir2", path="T:\\dir2", depth=1,
                      total_size=2000, file_count=20, dir_count=3),
    ]
    result = export_markdown(disk, dirs, None)
    assert "T:" in result
    assert "dir1" in result
    assert "dir2" in result


def test_export_html_structure(db):
    from diskscan.exporter import export_html
    from diskscan.models import DiskInfo

    disk = DiskInfo(volume_label="HTMLTest", drive_letter="H:", drive_type="Fixed",
                    total_size=5000, used_size=2000, volume_serial="SERIAL_HTML")
    disk_id, _ = db.upsert_disk(disk)

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.html"
        chars = export_html(disk_id, db, str(out))
        assert chars > 0
        assert out.exists()
        content = out.read_text(encoding="utf-8")
        assert "HTMLTest" in content
        assert "H:" in content
        assert "dir-card" in content or "stats-grid" in content


def test_export_offline_report(db):
    from diskscan.exporter import export_html

    disk = DiskInfo(volume_label="Offline", drive_letter="O:", drive_type="Removable",
                    total_size=5000, used_size=2000, is_online=False,
                    volume_serial="SERIAL_OFF")
    disk_id, _ = db.upsert_disk(disk)
    db.insert_directories(disk_id, [], [], [])

    with tempfile.TemporaryDirectory() as tmp:
        chars = export_html(disk_id, db, str(Path(tmp) / "offline.html"))
        assert chars > 0
