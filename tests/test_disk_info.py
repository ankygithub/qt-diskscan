"""磁盘识别测试"""

import pytest


def test_disk_type_k_drive():
    from diskscan.disk_info import get_disk_info
    info = get_disk_info("K:")
    assert info.drive_letter == "K:"
    assert len(info.volume_label) >= 0
    assert info.total_size > 0
