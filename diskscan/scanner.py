"""扫描引擎 — 递归遍历文件系统，通过 callback 报告进度"""

import os
import time
import logging
from pathlib import Path
from typing import Callable, Optional

from .models import DiskInfo, DirectoryInfo, FileCategoryInfo, NotableFileInfo, ScanResult
from .database import Database
from .file_categories import get_category, is_notable_file
from .ignore_config import ensure_default_config
from .paths import DATA_DIR

logger = logging.getLogger("scanner")

SKIP_DIRS = {"$RECYCLE.BIN", "System Volume Information"}


def scan_disk(
    drive_letter: str,
    max_depth: int,
    large_file_threshold_mb: int,
    skip_system_dirs: bool,
    db: Database,
    disk_id: int | None = None,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    on_complete: Optional[Callable[[ScanResult], None]] = None,
) -> ScanResult:
    """扫描指定磁盘，将结果写入数据库。
    如果传入 disk_id，则使用现有记录；否则通过 drive_letter 查找或创建。"""
    if len(drive_letter) > 2 and ':' in drive_letter[1:]:
        root_path = drive_letter if drive_letter.endswith('\\') else drive_letter + '\\'
    else:
        root_path = f"{drive_letter.rstrip(':')}:\\"
    t_start = time.perf_counter()

    ignore_config_path = os.path.join(DATA_DIR, "scan_ignore.json")
    ignore_names = ensure_default_config(ignore_config_path)
    logger.info("扫描开始: %s (max_depth=%d, ignore_rules=%d)", root_path, max_depth, len(ignore_names))

    # 预先读取卷序列号和卷标，用于盘符变更匹配（即使 disk_id 已知也要读卷标）
    vol_serial = None
    vol_label = ""
    try:
        import ctypes
        vol_buf = ctypes.create_unicode_buffer(256)
        serial = ctypes.c_ulong()
        if ctypes.windll.kernel32.GetVolumeInformationW(
                root_path, vol_buf, 256, ctypes.byref(serial),
                None, None, None, 0):
            vol_serial = f"{serial.value:08X}" if serial.value else None
            vol_label = vol_buf.value or ""
    except Exception:
        pass

    if disk_id is None:
        # 优先通过 volume_serial 匹配（盘符可能变化），再回退到 drive_letter
        disks = db.get_all_disks()
        existing = next((d for d in disks if d.drive_letter == f"{drive_letter.rstrip(':')}:"), None)
        if existing is None and vol_serial:
            existing = next((d for d in disks if d.volume_serial == vol_serial), None)
        if existing:
            disk_id = existing.id
            logger.info("使用现有磁盘记录: id=%d (match_by=%s)", disk_id,
                        "serial" if existing.drive_letter != f"{drive_letter.rstrip(':')}:" else "letter")
            # 盘符变了，更新数据库
            if existing.drive_letter != f"{drive_letter.rstrip(':')}:":
                db.conn.execute(
                    "UPDATE disks SET drive_letter=?, is_online=1 WHERE id=?",
                    (f"{drive_letter.rstrip(':')}:", disk_id))
                db.conn.commit()
                logger.info("磁盘 %s 盘符更新: %s -> %s", vol_serial,
                            existing.drive_letter, f"{drive_letter.rstrip(':')}:")
        else:
            disk_id, _ = db.upsert_disk(DiskInfo(
                volume_label=vol_label, drive_letter=f"{drive_letter.rstrip(':')}:",
                drive_type="Unknown", total_size=0, used_size=0,
            ))
            logger.info("创建新磁盘记录: id=%d", disk_id)

    # 补全数据库中的卷标（新建记录时可能为空）
    if vol_label:
        db.conn.execute("UPDATE disks SET volume_label=? WHERE id=? AND volume_label=''",
                        (vol_label, disk_id))
        db.conn.commit()

    # 如果该磁盘已有扫描数据，先清除旧数据（重新扫描场景）
    if db.has_scan_data(disk_id):
        logger.info("磁盘已有扫描数据，先清除旧数据: disk_id=%d", disk_id)
        db.delete_scan_data(disk_id)

    flat_dirs: list[DirectoryInfo] = []
    raw_cats: list[tuple[str, str, int, int]] = []  # (path, category, size, count)
    raw_notes: list[tuple[str, str, str, int, str]] = []  # (parent_path, filename, path, size, category)
    visited_real_paths: set[str] = set()  # 防止符号链接循环

    def walk_recursive(current_path: Path, depth: int,
                       parent_id: Optional[int]) -> tuple[int, int, int, dict]:
        nonlocal flat_dirs, raw_cats, raw_notes

        if skip_system_dirs and current_path.name in SKIP_DIRS:
            return 0, 0, 0, {}

        # 检测符号链接循环
        try:
            real_path = os.path.realpath(current_path)
        except OSError:
            real_path = str(current_path)
        if real_path in visited_real_paths:
            logger.warning("检测到循环符号链接，跳过: %s", current_path)
            return 0, 0, 0, {}
        visited_real_paths.add(real_path)

        file_count = 0
        dir_count = 0
        total_size = 0
        type_dist: dict[str, dict] = {}

        try:
            entries = list(os.scandir(current_path))
        except (PermissionError, OSError) as e:
            logger.warning("权限不足跳过: %s (%s)", current_path, e)
            return 0, 0, 0, {}

        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=True):
                    if entry.name in SKIP_DIRS:
                        continue
                    # 忽略目录：黑盒统计，不递归（根目录本身不被忽略）
                    if entry.name in ignore_names and str(current_path) != root_path:
                        try:
                            ignored_size = entry.stat(follow_symlinks=True).st_size
                        except OSError:
                            ignored_size = 0
                        dir_info = DirectoryInfo(
                            disk_id=disk_id, parent_id=parent_id, name=entry.name,
                            path=entry.path, depth=depth + 1,
                            total_size=ignored_size, file_count=0, dir_count=0,
                            is_ignored=True,
                        )
                        flat_dirs.append(dir_info)
                        total_size += ignored_size
                        dir_count += 1
                        continue
                    dir_count += 1
                    sub = walk_recursive(Path(entry.path), depth + 1, None)
                    total_size += sub[0]
                    file_count += sub[1]
                    dir_count += sub[2]
                    for cat, data in sub[3].items():
                        td = type_dist.setdefault(cat, {"count": 0, "size": 0})
                        td["count"] += data["count"]
                        td["size"] += data["size"]

                elif entry.is_file(follow_symlinks=True):
                    try:
                        size = entry.stat(follow_symlinks=True).st_size
                    except OSError:
                        size = 0
                    file_count += 1
                    total_size += size
                    ext = Path(entry.name).suffix
                    cat = get_category(ext)
                    td = type_dist.setdefault(cat, {"count": 0, "size": 0})
                    td["count"] += 1
                    td["size"] += size

                    if is_notable_file(size, ext):
                        raw_notes.append((str(current_path), entry.name, entry.path, size, cat))
            except OSError:
                continue

        # 当前目录信息
        dir_info = DirectoryInfo(
            disk_id=disk_id, parent_id=parent_id, name=current_path.name,
            path=str(current_path), depth=depth,
            total_size=total_size, file_count=file_count, dir_count=dir_count,
        )
        flat_dirs.append(dir_info)

        for cat, data in type_dist.items():
            raw_cats.append((str(current_path), cat, data["size"], data["count"]))

        if on_progress:
            on_progress(str(current_path), file_count, 0)

        return total_size, file_count, dir_count, type_dist

    walk_recursive(Path(root_path), 0, None)

    total_files = sum(d.file_count for d in flat_dirs)
    total_dirs = sum(1 for d in flat_dirs if d.depth > 0)
    root_dirs = [d for d in flat_dirs if d.depth == 1]
    total_size = sum(d.total_size for d in root_dirs)

    # 排序并构建 parent_id
    ordered_dirs = sorted(flat_dirs, key=lambda d: (d.depth, d.path))
    idx_map: dict[str, int] = {}
    for i, d in enumerate(ordered_dirs):
        d.id = i + 1
        idx_map[d.path] = d.id

    for d in ordered_dirs:
        if d.depth > 0:
            parent = str(Path(d.path).parent)
            d.parent_id = idx_map.get(parent)

    # 关联 dir_id 到 file_categories 和 notable_files
    flat_cats: list[FileCategoryInfo] = []
    for path, cat, size, count in raw_cats:
        dir_id = idx_map.get(path, 0)
        flat_cats.append(FileCategoryInfo(
            dir_id=dir_id, category=cat, total_size=size, file_count=count))

    flat_notes: list[NotableFileInfo] = []
    for parent_path, filename, path, size, cat in raw_notes:
        dir_id = idx_map.get(parent_path, 0)
        flat_notes.append(NotableFileInfo(
            dir_id=dir_id, filename=filename, path=path, size=size, category=cat))

    db.insert_directories(disk_id, ordered_dirs, flat_cats, flat_notes)

    elapsed = time.perf_counter() - t_start
    result = ScanResult(
        disk_id=disk_id, drive_letter=drive_letter,
        total_dirs=total_dirs, total_files=total_files,
        total_size=total_size, elapsed_seconds=elapsed,
    )
    logger.info("扫描完成: %s (%d dirs, %d files, %.2f GB, %.1fs)",
                 root_path, total_dirs, total_files,
                 total_size / (1024**3), elapsed)

    if on_complete:
        on_complete(result)

    return result
