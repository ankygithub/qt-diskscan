"""磁盘识别：卷标、序列号、类型、容量"""

import logging
import os
import subprocess
from .models import DiskInfo

logger = logging.getLogger("disk_info")

DRIVE_TYPES = {
    0: "Unknown", 1: "NoRoot", 2: "Removable", 3: "Fixed",
    4: "Network", 5: "CDROM", 6: "RAMDisk",
}


def get_disk_info(drive_letter: str) -> DiskInfo:
    """获取磁盘信息。"""
    letter = drive_letter.rstrip(":\\")
    root = f"{letter}:\\"

    drive_type_code = 0
    try:
        import ctypes
        drive_type_code = ctypes.windll.kernel32.GetDriveTypeW(root)
    except Exception:
        pass

    drive_type = DRIVE_TYPES.get(drive_type_code, "Unknown")

    # WMI 精确类型查询由调用方批量处理（get_all_drive_types_wmi），
    # 避免逐个磁盘启动 PowerShell 进程导致启动缓慢。

    volume_label = ""
    volume_serial = None
    total_size = 0
    used_size = 0

    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        volume_name_buf = ctypes.create_unicode_buffer(256)
        serial = ctypes.c_ulong()
        max_comp = ctypes.c_ulong()
        flags = ctypes.c_ulong()
        kernel32.GetVolumeInformationW(
            root, volume_name_buf, 256, ctypes.byref(serial),
            ctypes.byref(max_comp), ctypes.byref(flags), None, 0)
        volume_label = volume_name_buf.value or ""
        volume_serial = f"{serial.value:08X}" if serial.value else None
    except Exception as e:
        logger.warning("获取卷信息失败: %s", e)

    try:
        free_bytes = ctypes.c_ulonglong()
        total_bytes = ctypes.c_ulonglong()
        ctypes.windll.kernel32.GetDiskFreeSpaceExW(
            root, None, ctypes.byref(total_bytes), ctypes.byref(free_bytes))
        total_size = total_bytes.value
        used_size = total_size - free_bytes.value
    except Exception:
        pass

    return DiskInfo(
        volume_label=volume_label,
        volume_serial=volume_serial,
        drive_letter=f"{letter}:",
        drive_type=drive_type,
        total_size=total_size,
        used_size=used_size,
        is_online=total_size > 0,
    )


def _get_drive_type_from_wmi(letter: str) -> str | None:
    """通过 WMI PowerShell 查询获取真实磁盘接口类型。"""
    script = f"""
    $drive = Get-WmiObject Win32_LogicalDisk -Filter "DeviceID='{letter}:'"
    if (-not $drive) {{ exit }}
    $partition = $drive.GetRelated('Win32_LogicalDiskToPartition')
    if (-not $partition) {{ exit }}
    $diskDrive = $partition.GetRelated('Win32_DiskDrive')
    if (-not $diskDrive) {{ exit }}
    $interface = $diskDrive.InterfaceType
    if ($interface -eq 'USB' -or $interface -eq 'External') {{ Write-Output 'Removable' }}
    else {{ Write-Output 'Fixed' }}
    """
    result = subprocess.run(
        ["powershell", "-Command", script],
        capture_output=True, text=True, timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW)
    out = result.stdout.strip()
    if out in ("Removable", "Fixed"):
        return out
    return None


def get_all_drive_types_wmi() -> dict[str, str]:
    """一次性批量查询所有逻辑磁盘的接口类型，返回 {盘符: 'Fixed'/'Removable'}。

    比逐个调用 _get_drive_type_from_wmi 快得多（只启动一次 PowerShell）。
    """
    script = r"""
    $result = @{}
    Get-WmiObject Win32_LogicalDisk | Where-Object { $_.DriveType -eq 3 -or $_.DriveType -eq 2 } | ForEach-Object {
        $letter = $_.DeviceID.TrimEnd(':')
        $partition = $_.GetRelated('Win32_LogicalDiskToPartition')
        if ($partition) {
            $diskDrive = $partition.GetRelated('Win32_DiskDrive')
            if ($diskDrive) {
                $interface = $diskDrive.InterfaceType
                if ($interface -eq 'USB' -or $interface -eq 'External') {
                    $result[$letter] = 'Removable'
                } else {
                    $result[$letter] = 'Fixed'
                }
            }
        }
    }
    $result.GetEnumerator() | ForEach-Object { Write-Output "$($_.Key)=$($_.Value)" }
    """
    try:
        result = subprocess.run(
            ["powershell", "-Command", script],
            capture_output=True, text=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW)
        types: dict[str, str] = {}
        for line in result.stdout.strip().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if v in ("Removable", "Fixed"):
                    types[k.strip()] = v
        return types
    except Exception:
        return {}
