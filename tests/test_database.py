"""数据库 CRUD 测试"""

import pytest
from diskscan.models import DiskInfo, DirectoryInfo, FileCategoryInfo, NotableFileInfo


def test_upsert_disk_new(db):
    disk = DiskInfo(volume_label="TestDisk", drive_letter="X:", drive_type="Removable",
                    total_size=1000000000, used_size=500000000, volume_serial="SERIAL001")
    disk_id, is_new = db.upsert_disk(disk)
    assert disk_id > 0
    assert is_new is True

    disks = db.get_all_disks()
    assert len(disks) == 1
    assert disks[0].volume_label == "TestDisk"
    assert disks[0].scan_time is None


def test_upsert_disk_existing(db):
    disk = DiskInfo(volume_label="DiskA", drive_letter="X:", drive_type="Fixed",
                    total_size=1000000000, used_size=500000000, volume_serial="SERIAL002")
    disk_id, is_new = db.upsert_disk(disk)
    assert is_new is True

    updated = DiskInfo(volume_label="DiskA-Updated", drive_letter="Y:", drive_type="Fixed",
                       total_size=2000000000, used_size=1000000000, volume_serial="SERIAL002")
    same_id, is_new_again = db.upsert_disk(updated)
    assert same_id == disk_id
    assert is_new_again is False

    disks = db.get_all_disks()
    assert disks[0].drive_letter == "Y:"
    assert disks[0].total_size == 2000000000


def test_has_scan_data(db):
    disk = DiskInfo(volume_label="Test", drive_letter="Z:", drive_type="Fixed",
                    total_size=1000, used_size=500, volume_serial="SERIAL003")
    disk_id, _ = db.upsert_disk(disk)
    assert db.has_scan_data(disk_id) is False

    dirs = [DirectoryInfo(disk_id=disk_id, parent_id=None, name="root",
                          path="Z:\\root", depth=1, total_size=100, file_count=1, dir_count=0)]
    db.insert_directories(disk_id, dirs, [], [])
    assert db.has_scan_data(disk_id) is True


def test_get_disk_offline(db):
    disk = DiskInfo(volume_label="OfflineDisk", drive_letter="O:", drive_type="Removable",
                    total_size=1000, used_size=500, is_online=True, volume_serial="SERIAL004")
    disk_id, _ = db.upsert_disk(disk)
    disks = db.get_all_disks()
    assert disks[0].is_online is True
    assert disks[0].scan_time is None


def test_search_empty(db):
    results = db.search("non_existent_keyword")
    assert len(results) == 0


def test_search_limit(db):
    disk = DiskInfo(volume_label="Test", drive_letter="T:", drive_type="Fixed",
                    total_size=10000, used_size=5000, volume_serial="SERIAL005")
    disk_id, _ = db.upsert_disk(disk)

    dirs = [DirectoryInfo(disk_id=disk_id, parent_id=None, name=f"dir{i}",
                          path=f"T:\\dir{i}", depth=1, total_size=100, file_count=1, dir_count=0)
            for i in range(60)]
    db.insert_directories(disk_id, dirs, [], [])

    results = db.search("dir", limit=50)
    assert len(results) <= 50


def test_delete_scan_data_batch(db):
    disk = DiskInfo(volume_label="DelTest", drive_letter="D:", drive_type="Fixed",
                    total_size=100000, used_size=50000, volume_serial="SERIAL006")
    disk_id, _ = db.upsert_disk(disk)

    dirs = [DirectoryInfo(disk_id=disk_id, parent_id=None, name=f"batch{i}",
                          path=f"D:\\batch{i}", depth=1, total_size=100, file_count=1, dir_count=0)
            for i in range(150)]
    db.insert_directories(disk_id, dirs, [], [])

    deleted = db.delete_scan_data(disk_id, batch_size=100)
    assert deleted == 150
    assert db.has_scan_data(disk_id) is False


def test_get_disk_directories_with_is_ignored(db):
    disk = DiskInfo(volume_label="T", drive_letter="T:", drive_type="Fixed",
                    total_size=100, used_size=50, volume_serial="T001")
    disk_id, _ = db.upsert_disk(disk)
    dirs = [
        DirectoryInfo(disk_id=disk_id, name="root", path="T:\\root", depth=0,
                      total_size=100, file_count=1, dir_count=1, is_ignored=False),
        DirectoryInfo(disk_id=disk_id, name="node_modules", path="T:\\root\\node_modules",
                      depth=1, total_size=50, file_count=0, dir_count=0, is_ignored=True),
    ]
    db.insert_directories(disk_id, dirs, [], [])
    fetched = db.get_disk_directories(disk_id)
    assert len(fetched) == 2
    ignored = next(d for d in fetched if d.name == "node_modules")
    assert ignored.is_ignored is True
    normal = next(d for d in fetched if d.name == "root")
    assert normal.is_ignored is False
