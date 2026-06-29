"""数据模型定义 — 纯 dataclass，零外部依赖"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class DiskInfo:
    volume_label: str
    drive_letter: str
    drive_type: str  # "Fixed" | "Removable"
    total_size: int  # bytes
    used_size: int   # bytes
    is_online: bool = True
    scan_time: Optional[datetime] = None
    volume_serial: Optional[str] = None
    id: Optional[int] = None


@dataclass
class DirectoryInfo:
    disk_id: int
    name: str
    path: str
    depth: int
    total_size: int
    file_count: int
    dir_count: int
    parent_id: Optional[int] = None
    id: Optional[int] = None
    is_ignored: bool = False


@dataclass
class FileCategoryInfo:
    dir_id: int
    category: str
    total_size: int
    file_count: int
    id: Optional[int] = None


@dataclass
class NotableFileInfo:
    dir_id: int
    filename: str
    path: str
    size: int
    category: str
    id: Optional[int] = None


@dataclass
class ScanResult:
    disk_id: int
    drive_letter: str
    total_dirs: int
    total_files: int
    total_size: int
    elapsed_seconds: float


@dataclass
class ExportOptions:
    large_file_threshold_mb: int = 50
    max_depth: int = 2
    max_files_per_dir: int = 5
    max_dirs_in_summary: int = 50
    skip_empty_dirs: bool = True
    aggregate_small_dirs: bool = True
    small_dir_threshold_mb: int = 50
    small_dir_file_threshold: int = 10
    include_notable_files: bool = True
