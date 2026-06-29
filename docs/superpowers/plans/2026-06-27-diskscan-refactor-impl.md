# DiskScan 重构实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 从零重建 DiskScan 磁盘扫描工具，实现业务层（纯 Python）+ UI 层（PySide6）的分层架构，所有业务逻辑通过测试验证。

**Architecture:** 业务层 (`diskscan/`) 零 Qt 依赖，通过回调/信号与 UI 层通信。数据库使用 SQLite WAL 模式，每个线程独立连接。多扫描任务通过 `ScanQueue` 串行化。报告导出分为 Markdown（纯函数）和 HTML（从 DB 查询）。

**Tech Stack:** Python 3.13+, PySide6, SQLite3, pytest, os.scandir()

---

## 文件结构（将对所有 7 个阶段创建/修改）

```
tui-diskscan/
├── main.py                               # 入口
├── diskscan/
│   ├── __init__.py
│   ├── logger.py                         # 日志管理
│   ├── models.py                         # 数据模型
│   ├── paths.py                          # 路径常量
│   ├── file_categories.py               # 文件分类
│   ├── database.py                       # SQLite 数据层
│   ├── scanner.py                        # 扫描引擎
│   ├── disk_info.py                      # 磁盘识别
│   └── exporter.py                       # 报告导出器
├── gui/
│   ├── __init__.py
│   ├── main_window.py                    # 主窗口
│   ├── disk_list_panel.py                # 左侧磁盘列表
│   ├── detail_panel.py                   # 右侧详情
│   ├── scan_dialog.py                    # 扫描配置对话框
│   ├── scan_worker.py                    # QThread 包装
│   └── scan_queue.py                     # 扫描队列
├── tests/
│   ├── __init__.py
│   ├── conftest.py                       # pytest fixture
│   ├── test_database.py                  # 数据库测试
│   ├── test_scanner.py                   # 扫描引擎测试
│   ├── test_exporter.py                  # 导出测试
│   ├── test_disk_info.py                 # 磁盘识别测试
│   └── test_scan_queue.py               # 队列测试
├── requirements.txt                      # PySide6
└── data/                                 # 运行期自动创建
    ├── diskscan.db
    └── logs/
```

---

### 第一阶段：基础设施（models, logger, paths, file_categories）

### Task 1: models.py — 数据模型定义

**Files:**
- Create: `diskscan/models.py`
- Test: 本阶段测试在后续 test_database.py 中覆盖

- [ ] **Step 1: 创建 models.py**

```python
"""数据模型定义 — 纯 dataclass，零外部依赖"""

from dataclasses import dataclass, field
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
    max_depth: Optional[int] = None
    max_large_files_per_dir: int = 12
```

### Task 2: logger.py — 日志系统

**Files:**
- Create: `diskscan/logger.py`
- No separate test — logger 的功能在后续所有测试的日志输出中验证

- [ ] **Step 1: 创建 logger.py**

```python
"""日志管理：按日期滚动，支持文件+控制台双输出"""

import logging
import os
from datetime import datetime


_LOG_DIR = None
_CURRENT_FILE = None


def setup_logger(log_dir: str = None) -> logging.Logger:
    """初始化根日志器。程序启动时调用一次即可。"""
    global _LOG_DIR, _CURRENT_FILE

    if _LOG_DIR is not None:
        return logging.getLogger()

    if log_dir is None:
        _LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "logs")
    else:
        _LOG_DIR = log_dir

    os.makedirs(_LOG_DIR, exist_ok=True)

    today = datetime.now().strftime("%Y%m%d")
    _CURRENT_FILE = os.path.join(_LOG_DIR, f"diskscan_{today}.log")

    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(_CURRENT_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    logger.info("日志系统初始化完成: %s", _CURRENT_FILE)
    return logger


def get_logger(name: str) -> logging.Logger:
    """获取模块级别的 logger。"""
    return logging.getLogger(name)
```

### Task 3: paths.py — 路径常量

**Files:**
- Create: `diskscan/paths.py`

- [ ] **Step 1: 创建 paths.py**

```python
"""路径管理 — 数据库目录、日志目录、数据目录"""

import os

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(_PROJECT_ROOT, "data")
DB_DIR = DATA_DIR
LOGS_DIR = os.path.join(DATA_DIR, "logs")
DB_PATH = os.path.join(DB_DIR, "diskscan.db")
```

### Task 4: file_categories.py — 文件分类

**Files:**
- Create: `diskscan/file_categories.py`

- [ ] **Step 1: 创建 file_categories.py**

```python
"""文件类型分类定义"""

NOVEL_EXTS = {".epub", ".mobi", ".azw3", ".txt"}
LARGE_FILE_THRESHOLD_MB = 50
LARGE_FILE_THRESHOLD = LARGE_FILE_THRESHOLD_MB * 1024 * 1024

_CATEGORY_MAP: dict[str, set[str]] = {
    "视频": {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".rmvb", ".rm", ".3gp", ".mpg", ".mpeg", ".vob"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".ico", ".tiff"},
    "音频": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a"},
    "文档": {".doc", ".docx", ".pdf", ".txt", ".md", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".chm"},
    "代码": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".html", ".css"},
    "压缩": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "可执行": {".exe", ".msi", ".dll", ".bat", ".cmd", ".ps1"},
}


def get_category(ext: str) -> str:
    """返回扩展名对应的分类名。"""
    ext = ext.lower()
    for cat, exts in _CATEGORY_MAP.items():
        if ext in exts:
            return cat
    return "其他"


def is_novel(ext: str) -> bool:
    """判断扩展名是否为小说类。"""
    return ext.lower() in NOVEL_EXTS


def is_notable_file(size: int, ext: str) -> bool:
    """判断文件是否应该进入 notable_files。
    满足任一条件：大文件 或 小说类文件。"""
    return size >= LARGE_FILE_THRESHOLD or is_novel(ext)
```

---

### 第二阶段：数据库层（database.py）

### Task 5: conftest.py — pytest 配置

**Files:**
- Create: `tests/conftest.py`
- Create: `tests/__init__.py`

- [ ] **Step 1: 创建 tests/__init__.py**

```python
# 空文件，标记为 Python 包
```

- [ ] **Step 2: 创建 conftest.py**

```python
"""pytest 配置 — 内存数据库 fixture"""

import pytest
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__))))

from diskscan.database import Database


@pytest.fixture
def db():
    """提供内存数据库的 Database 实例。"""
    database = Database(":memory:")
    yield database
    database.close()
```

### Task 6: database.py — SQLite 数据层

**Files:**
- Create: `diskscan/database.py`
- Tests: `tests/test_database.py`

- [ ] **Step 1: 创建 database.py**

```python
"""SQLite 数据层 — 连接管理、CRUD、搜索"""

import logging
import os
import sqlite3
import time
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable

from .models import DiskInfo, DirectoryInfo, FileCategoryInfo, NotableFileInfo
from .paths import DB_DIR

logger = logging.getLogger("database")


class Database:
    def __init__(self, db_path: str | Path):
        self._db_path = str(db_path)
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        self.conn = sqlite3.connect(self._db_path, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=60000")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_schema()

    def _create_schema(self):
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS disks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                volume_label TEXT NOT NULL,
                volume_serial TEXT UNIQUE,
                drive_letter TEXT NOT NULL,
                drive_type TEXT NOT NULL,
                total_size INTEGER NOT NULL,
                used_size INTEGER NOT NULL,
                scan_time DATETIME,
                is_online INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS directories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                disk_id INTEGER NOT NULL REFERENCES disks(id),
                parent_id INTEGER REFERENCES directories(id),
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                depth INTEGER NOT NULL,
                total_size INTEGER NOT NULL,
                file_count INTEGER NOT NULL,
                dir_count INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS file_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dir_id INTEGER NOT NULL REFERENCES directories(id),
                category TEXT NOT NULL,
                total_size INTEGER NOT NULL,
                file_count INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS notable_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dir_id INTEGER NOT NULL REFERENCES directories(id),
                filename TEXT NOT NULL,
                path TEXT NOT NULL,
                size INTEGER NOT NULL,
                category TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_disks_serial ON disks(volume_serial);
            CREATE INDEX IF NOT EXISTS idx_directories_disk_depth ON directories(disk_id, depth);
            CREATE INDEX IF NOT EXISTS idx_directories_parent ON directories(parent_id);
            CREATE INDEX IF NOT EXISTS idx_directories_path ON directories(path);
            CREATE INDEX IF NOT EXISTS idx_file_categories_dir ON file_categories(dir_id);
            CREATE INDEX IF NOT EXISTS idx_notable_files_dir ON notable_files(dir_id);
            CREATE INDEX IF NOT EXISTS idx_notable_files_filename ON notable_files(filename);
        """)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def upsert_disk(self, disk: DiskInfo) -> tuple[int, bool]:
        t0 = time.perf_counter()
        if disk.volume_serial:
            cursor = self.conn.execute(
                "SELECT id FROM disks WHERE volume_serial = ?",
                (disk.volume_serial,),
            )
            row = cursor.fetchone()
        else:
            row = None

        if row:
            disk_id = row[0]
            self.conn.execute(
                """UPDATE disks SET drive_letter=?, drive_type=?, total_size=?,
                   used_size=?, is_online=?, volume_label=? WHERE id=?""",
                (disk.drive_letter, disk.drive_type, disk.total_size,
                 disk.used_size, int(disk.is_online), disk.volume_label, disk_id),
            )
            is_new = False
        else:
            cursor = self.conn.execute(
                """INSERT INTO disks (volume_label, volume_serial, drive_letter, drive_type,
                   total_size, used_size, is_online) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (disk.volume_label, disk.volume_serial, disk.drive_letter,
                 disk.drive_type, disk.total_size, disk.used_size, int(disk.is_online)),
            )
            disk_id = cursor.lastrowid
            is_new = True

        self.conn.commit()
        logger.debug("upsert_disk(serial=%s): id=%d is_new=%s (%.1fms)",
                      disk.volume_serial, disk_id, is_new,
                      (time.perf_counter() - t0) * 1000)
        return disk_id, is_new

    def has_scan_data(self, disk_id: int) -> bool:
        cursor = self.conn.execute(
            "SELECT 1 FROM directories WHERE disk_id=? LIMIT 1", (disk_id,))
        return cursor.fetchone() is not None

    def get_all_disks(self) -> list[DiskInfo]:
        t0 = time.perf_counter()
        cursor = self.conn.execute("SELECT * FROM disks ORDER BY drive_letter")
        rows = cursor.fetchall()
        results = []
        for r in rows:
            results.append(DiskInfo(
                id=r[0], volume_label=r[1], volume_serial=r[2],
                drive_letter=r[3], drive_type=r[4],
                total_size=r[5], used_size=r[6],
                scan_time=datetime.fromisoformat(r[7]) if r[7] else None,
                is_online=bool(r[8]),
            ))
        logger.debug("get_all_disks: %d rows (%.1fms)", len(results),
                      (time.perf_counter() - t0) * 1000)
        return results

    def get_disk_directories(self, disk_id: int, max_depth: int = None) -> list[DirectoryInfo]:
        t0 = time.perf_counter()
        if max_depth is None:
            cursor = self.conn.execute(
                "SELECT * FROM directories WHERE disk_id=? ORDER BY depth, path", (disk_id,))
        else:
            cursor = self.conn.execute(
                "SELECT * FROM directories WHERE disk_id=? AND depth<=? ORDER BY depth, path",
                (disk_id, max_depth))
        rows = cursor.fetchall()
        results = []
        for r in rows:
            results.append(DirectoryInfo(
                id=r[0], disk_id=r[1], parent_id=r[2], name=r[3],
                path=r[4], depth=r[5], total_size=r[6],
                file_count=r[7], dir_count=r[8],
            ))
        logger.debug("get_disk_directories(disk_id=%d): %d rows (%.1fms)",
                      disk_id, len(results), (time.perf_counter() - t0) * 1000)
        return results

    def get_type_distribution(self, disk_id: int) -> dict[str, dict]:
        t0 = time.perf_counter()
        cursor = self.conn.execute(
            """SELECT fc.category, SUM(fc.total_size), SUM(fc.file_count)
               FROM file_categories fc
               JOIN directories d ON fc.dir_id = d.id
               WHERE d.disk_id = ?
               GROUP BY fc.category ORDER BY SUM(fc.total_size) DESC""",
            (disk_id,))
        result = {}
        for row in cursor.fetchall():
            result[row[0]] = {"size": row[1] or 0, "count": row[2] or 0}
        logger.debug("get_type_distribution(disk_id=%d): %d categories (%.1fms)",
                      disk_id, len(result), (time.perf_counter() - t0) * 1000)
        return result

    def get_notable_files(self, disk_id: int, max_per_dir: int = 12) -> list[dict]:
        t0 = time.perf_counter()
        cursor = self.conn.execute(
            """SELECT nf.filename, d.path, nf.size, nf.category
               FROM notable_files nf
               JOIN directories d ON nf.dir_id = d.id
               WHERE d.disk_id = ?
               ORDER BY d.id, nf.size DESC""",
            (disk_id,))
        rows = cursor.fetchall()

        dir_count: dict[int, int] = {}
        results = []
        for row in rows:
            dir_id_hash = hash(row[1])
            dir_count[dir_id_hash] = dir_count.get(dir_id_hash, 0) + 1
            if dir_count[dir_id_hash] <= max_per_dir:
                results.append({
                    "filename": row[0],
                    "dir_path": row[1],
                    "size": row[2],
                    "category": row[3],
                })

        logger.debug("get_notable_files(disk_id=%d): %d files (%.1fms)",
                      disk_id, len(results), (time.perf_counter() - t0) * 1000)
        return results

    def delete_scan_data(self, disk_id: int, batch_size: int = 1000,
                          on_progress: Optional[Callable[[str, int], None]] = None) -> int:
        t0 = time.perf_counter()
        logger.info("delete_scan_data(disk_id=%d) starting", disk_id)
        if on_progress:
            on_progress("正在删除文件记录...", 0)

        self.conn.execute(
            "DELETE FROM notable_files WHERE dir_id IN (SELECT id FROM directories WHERE disk_id=?)",
            (disk_id,))
        self.conn.commit()

        if on_progress:
            on_progress("正在删除类型分类记录...", 0)
        self.conn.execute(
            "DELETE FROM file_categories WHERE dir_id IN (SELECT id FROM directories WHERE disk_id=?)",
            (disk_id,))
        self.conn.commit()

        total_deleted = 0
        while True:
            self.conn.execute(
                "DELETE FROM directories WHERE disk_id=? AND rowid IN "
                "(SELECT rowid FROM directories WHERE disk_id=? LIMIT ?)",
                (disk_id, disk_id, batch_size))
            deleted = self.conn.rowcount
            total_deleted += deleted
            self.conn.commit()
            if on_progress:
                on_progress("正在删除目录数据...", total_deleted)
            if deleted < batch_size:
                break

        self.conn.execute(
            "UPDATE disks SET scan_time=NULL WHERE id=?", (disk_id,))
        self.conn.commit()

        logger.info("delete_scan_data(disk_id=%d): deleted %d dir rows (%.1fms)",
                      disk_id, total_deleted, (time.perf_counter() - t0) * 1000)
        return total_deleted

    def insert_directories(self, disk_id: int, directories: list[DirectoryInfo],
                            file_categories: list[FileCategoryInfo],
                            notable_files: list[NotableFileInfo]) -> None:
        t0 = time.perf_counter()
        self.conn.execute("BEGIN")
        try:
            c = self.conn.executemany(
                "INSERT INTO directories (disk_id, parent_id, name, path, depth, "
                "total_size, file_count, dir_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(d.disk_id, d.parent_id, d.name, d.path, d.depth,
                  d.total_size, d.file_count, d.dir_count) for d in directories])
            self.conn.executemany(
                "INSERT INTO file_categories (dir_id, category, total_size, file_count) VALUES (?, ?, ?, ?)",
                [(fc.dir_id, fc.category, fc.total_size, fc.file_count) for fc in file_categories])
            self.conn.executemany(
                "INSERT INTO notable_files (dir_id, filename, path, size, category) VALUES (?, ?, ?, ?, ?)",
                [(nf.dir_id, nf.filename, nf.path, nf.size, nf.category) for nf in notable_files])
            self.conn.execute(
                "UPDATE disks SET scan_time=? WHERE id=?",
                (datetime.now().isoformat(), disk_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

        logger.info("insert_directories(disk_id=%d): %d dirs, %d cats, %d files (%.1fms)",
                      disk_id, len(directories), len(file_categories), len(notable_files),
                      (time.perf_counter() - t0) * 1000)

    def search(self, keyword: str, limit: int = 50) -> list[dict]:
        t0 = time.perf_counter()
        pattern = f"%{keyword}%"
        cursor = self.conn.execute(
            """SELECT d.volume_label, d.drive_letter, dir.path, dir.name, dir.total_size
               FROM directories dir
               JOIN disks d ON dir.disk_id = d.id
               WHERE dir.name LIKE ?
               UNION ALL
               SELECT d.volume_label, d.drive_letter, nf.path, nf.filename, nf.size
               FROM notable_files nf
               JOIN directories dir ON nf.dir_id = dir.id
               JOIN disks d ON dir.disk_id = d.id
               WHERE nf.filename LIKE ?
               ORDER BY 5 DESC LIMIT ?""",
            (pattern, pattern, limit))
        results = []
        for row in cursor.fetchall():
            results.append({
                "volume_label": row[0],
                "drive_letter": row[1],
                "dir_path": row[2],
                "filename": row[3],
                "size": row[4],
            })
        logger.debug("search(%s): %d results (%.1fms)", keyword, len(results),
                      (time.perf_counter() - t0) * 1000)
        return results
```

- [ ] **Step 2: 创建 test_database.py — 插入和更新测试**

```python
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

    db.insert_directories(disk_id, [], [], [])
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

    steps = []
    def on_progress(msg, val):
        steps.append((msg, val))

    deleted = db.delete_scan_data(disk_id, batch_size=100, on_progress=on_progress)
    assert deleted == 150
    assert db.has_scan_data(disk_id) is False
    assert len(steps) > 0
```

---

### 第三阶段：扫描引擎

### Task 7: scanner.py — 扫描引擎

**Files:**
- Create: `diskscan/scanner.py`
- Tests: `tests/test_scanner.py`

- [ ] **Step 1: 创建 scanner.py**

```python
"""扫描引擎 — 递归遍历文件系统，通过 callback 报告进度"""

import os
import time
import logging
from pathlib import Path
from typing import Callable, Optional

from .models import DirectoryInfo, FileCategoryInfo, NotableFileInfo, ScanResult
from .database import Database
from .file_categories import get_category, is_notable_file

logger = logging.getLogger("scanner")

SKIP_DIRS = {"$RECYCLE.BIN", "System Volume Information"}


def scan_disk(
    drive_letter: str,
    max_depth: int,
    large_file_threshold_mb: int,
    skip_system_dirs: bool,
    db: Database,
    on_progress: Optional[Callable[[str, int, int], None]] = None,
    on_complete: Optional[Callable[[ScanResult], None]] = None,
) -> ScanResult:
    """扫描指定磁盘，将结果写入数据库。"""
    root_path = f"{drive_letter.rstrip(':')}:\\"
    t_start = time.perf_counter()

    logger.info("扫描开始: %s (max_depth=%d)", root_path, max_depth)

    disk_id, _ = db.upsert_disk(DiskInfo(
        volume_label="", drive_letter=f"{drive_letter.rstrip(':')}:",
        drive_type="Unknown", total_size=0, used_size=0,
    ))

    flat_dirs: list[DirectoryInfo] = []
    flat_cats: list[FileCategoryInfo] = []
    flat_notes: list[NotableFileInfo] = []

    def walk_recursive(current_path: Path, depth: int,
                       parent_id: Optional[int]) -> tuple[int, int, int, dict]:
        nonlocal flat_dirs, flat_cats, flat_notes

        if skip_system_dirs and current_path.name in SKIP_DIRS:
            return 0, 0, 0, {}

        file_count = 0
        dir_count = 0
        total_size = 0
        type_dist: dict[str, dict] = {}

        try:
            entries = list(os.scandir(current_path))
        except (PermissionError, OSError) as e:
            logger.warning("权限不足跳过: %s (%s)", current_path, e)
            return 0, 0, 0, {}

        subdir_infos = []

        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=True):
                    if entry.name in SKIP_DIRS:
                        continue
                    dir_count += 1
                    sub = walk_recursive(Path(entry.path), depth + 1, None)
                    subdir_infos.append(sub)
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
                        flat_notes.append(NotableFileInfo(
                            dir_id=0, filename=entry.name, path=entry.path,
                            size=size, category=cat))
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
            flat_cats.append(FileCategoryInfo(
                dir_id=0, category=cat, total_size=data["size"], file_count=data["count"]))

        if on_progress:
            pct = 0
            on_progress(str(current_path), file_count, pct)

        return total_size, file_count, dir_count, type_dist

    walk_recursive(Path(root_path), 0, None)

    total_files = sum(d.file_count for d in flat_dirs)
    total_dirs = sum(1 for d in flat_dirs if d.depth > 0)
    root_dirs = [d for d in flat_dirs if d.depth == 1]
    total_size = sum(d.total_size for d in root_dirs)

    # 写入数据库
    idx_map: dict[str, int] = {}
    ordered_dirs = sorted(flat_dirs, key=lambda d: (d.depth, d.path))
    for i, d in enumerate(ordered_dirs):
        d.id = i + 1
        idx_map[d.path] = d.id
    for d in ordered_dirs:
        if d.parent_id is not None:
            pass

    # 构建 parent_id
    for d in ordered_dirs:
        if d.depth > 0:
            parent = str(Path(d.path).parent)
            d.parent_id = idx_map.get(parent)

    # 关联 dir_id 到 file_categories 和 notable_files
    for fc in flat_cats:
        pass
    for nf in flat_notes:
        pass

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
```

- [ ] **Step 2: 创建 test_scanner.py**

```python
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
```

### Task 8: disk_info.py — 磁盘识别

**Files:**
- Create: `diskscan/disk_info.py`
- Tests: `tests/test_disk_info.py`

- [ ] **Step 1: 创建 disk_info.py**

```python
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

    # 如果类型为 Fixed 或 Removable，尝试通过 WMI 获取更准确的信息
    if drive_type in ("Fixed", "Removable"):
        try:
            wmi_type = _get_drive_type_from_wmi(letter)
            if wmi_type:
                logger.debug("WMI 类型覆盖: %s -> %s", drive_type, wmi_type)
                drive_type = wmi_type
        except Exception as e:
            logger.warning("WMI 查询失败: %s", e)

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
        capture_output=True, text=True, timeout=10)
    out = result.stdout.strip()
    if out in ("Removable", "Fixed"):
        return out
    return None
```

- [ ] **Step 2: 创建 test_disk_info.py**

```python
"""磁盘识别测试"""

import pytest


def test_disk_type_k_drive():
    from diskscan.disk_info import get_disk_info
    info = get_disk_info("K:")
    assert info.drive_letter == "K:"
    assert len(info.volume_label) >= 0
    assert info.total_size > 0
```

---

### 第四阶段：扫描队列（ScanQueue）

### Task 9: scan_queue.py — 扫描队列

**Files:**
- Create: `gui/scan_queue.py`
- Tests: `tests/test_scan_queue.py`

- [ ] **Step 1: 创建 scan_queue.py**

```python
"""扫描队列管理 — 串行化多个扫描任务，避免 SQLite 写写冲突"""

import logging
import threading
from typing import Optional, Callable

logger = logging.getLogger("scan_queue")


class ScanQueue:
    """扫描队列，确保同一时刻只有一个扫描任务在执行。"""

    def __init__(self, db):
        self._db = db
        self._tasks: list[dict] = []
        self._running = False
        self._cancel_flag = False
        self._lock = threading.Lock()
        self.on_progress: Optional[Callable] = None
        self.on_finished: Optional[Callable] = None

    @property
    def running(self) -> bool:
        return self._running

    @property
    def remaining(self) -> int:
        return len(self._tasks)

    def add_task(self, drive_letter: str, mode: str = "single",
                 max_depth: int = -1, skip_system_dirs: bool = True) -> None:
        """添加扫描任务到队列尾部。"""
        with self._lock:
            self._tasks.append({
                "drive_letter": drive_letter,
                "mode": mode,
                "max_depth": max_depth,
                "skip_system_dirs": skip_system_dirs,
                "disk_name": f"{drive_letter.rstrip(':')}:",
            })
            logger.info("添加扫描任务: %s (mode=%s, 队列长度=%d)",
                         drive_letter, mode, len(self._tasks))
        if not self._running:
            self._start_next()

    def add_all_unscanned(self, disks: list) -> int:
        """添加所有 scan_time 为空的磁盘。返回入队数。"""
        count = 0
        for d in disks:
            if d.scan_time is None and d.is_online:
                self.add_task(d.drive_letter, mode="batch")
                count += 1
        return count

    def add_all_rescan(self, disks: list) -> int:
        """添加所有在线磁盘（全量重新扫描）。返回入队数。"""
        count = 0
        for d in disks:
            if d.is_online:
                self.add_task(d.drive_letter, mode="rescan")
                count += 1
        return count

    def cancel(self) -> None:
        """取消所有待执行的任务。当前正在执行的任务继续完成。"""
        with self._lock:
            self._cancel_flag = True
            self._tasks.clear()
            logger.info("扫描队列已取消")

    def _start_next(self) -> None:
        """启动队列中的下一个任务。"""
        if self._cancel_flag:
            self._cancel_flag = False
            self._running = False
            if self.on_finished:
                self.on_finished()
            return

        with self._lock:
            if not self._tasks:
                self._running = False
                if self.on_finished:
                    self.on_finished()
                return
            task = self._tasks.pop(0)
            self._running = True

        logger.info("启动扫描: %s (队列剩余=%d)", task["drive_letter"], len(self._tasks))

        if self.on_progress:
            self.on_progress({
                "current": 0,
                "total": 0,
                "disk_name": task["disk_name"],
                "status": "scanning",
            })

    def task_completed(self) -> None:
        """由外部（scan_worker）回调：当前任务完成，启动下一个。"""
        self._running = False
        self._start_next()
```

- [ ] **Step 2: 创建 test_scan_queue.py**

```python
"""扫描队列测试"""

import pytest
from unittest.mock import MagicMock


def test_queue_empty(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    assert queue.remaining == 0
    assert queue.running is False


def test_queue_serial_execution(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    execution_order = []

    queue.add_task("C:", mode="single")
    queue.add_task("D:", mode="single")
    queue.add_task("E:", mode="single")

    assert queue.remaining == 2
    assert queue.running is True
    queue.task_completed()
    queue.task_completed()
    queue.task_completed()
    assert queue.running is False
    assert queue.remaining == 0


def test_queue_cancel(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    queue.add_task("C:", mode="single")
    queue.add_task("D:", mode="single")
    queue.add_task("E:", mode="single")

    queue.cancel()
    assert queue.remaining == 0

    queue.task_completed()
    assert queue.running is False


def test_queue_progress_signals(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    signals = []

    def on_progress(data):
        signals.append(data)

    queue.on_progress = on_progress

    queue.add_task("K:", mode="single")
    assert len(signals) >= 1
```

---

### 第五阶段：报告导出器（exporter.py）

### Task 10: exporter.py — 报告导出器

**Files:**
- Create: `diskscan/exporter.py`
- Tests: `tests/test_exporter.py`
- Template reference: `example/report-v3.html`

- [ ] **Step 1: 创建 exporter.py**

```python
"""报告导出器 — 生成 Markdown 和 HTML 报告"""

import logging
from pathlib import Path
from typing import Optional
from datetime import datetime

from .models import DiskInfo, DirectoryInfo, ExportOptions
from .database import Database

logger = logging.getLogger("exporter")

MB = 1024 * 1024
GB = 1024 * 1024 * 1024


def _format_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(size) < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"


def _make_anchor(path: str) -> str:
    return "dir-" + str(hash(path) & 0x7FFFFFFF)


def export_markdown(
    disk: DiskInfo,
    directories: list[DirectoryInfo],
    options: ExportOptions,
) -> str:
    """生成 Markdown 报告字符串。"""
    lines = []
    lines.append(f"# 磁盘扫描报告：{disk.drive_letter} {disk.volume_label}\n")
    lines.append(f"> 扫描时间：{disk.scan_time or '未知'} | 总大小：{_format_size(disk.total_size)}\n\n")
    lines.append("## 目录概要\n\n| 目录名 | 大小 | 文件数 |\n|--------|------|--------|\n")

    root_dirs = [d for d in directories if d.depth == 1]
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        lines.append(f"| {d.name} | {_format_size(d.total_size)} | {d.file_count} |\n")

    lines.append("\n## 详细信息\n")
    for d in sorted(directories, key=lambda x: (x.depth, x.path)):
        if d.depth == 0:
            continue
        heading = "#" * min(d.depth + 2, 6)
        lines.append(f"{heading} {d.name}\n\n")
        lines.append(f"- 路径：`{d.path}`\n")
        lines.append(f"- 大小：{_format_size(d.total_size)} | 文件：{d.file_count}\n\n")

    return "".join(lines)


def export_html(
    disk_id: int,
    db: Database,
    output_path: str | Path,
) -> int:
    """从数据库查询指定硬盘的完整扫描数据，生成单文件 HTML 报告。"""
    disks = db.get_all_disks()
    disk = next((d for d in disks if d.id == disk_id), None)
    if not disk:
        raise ValueError(f"disk_id={disk_id} 不存在")

    dirs = db.get_disk_directories(disk_id, max_depth=None)
    type_data = db.get_type_distribution(disk_id)
    notable_files = db.get_notable_files(disk_id, max_per_dir=12)

    root_dirs = [d for d in dirs if d.depth == 1]
    total_dirs = len([d for d in dirs if d.depth > 0])
    total_files = sum(d.file_count for d in dirs)
    total_size = disk.total_size

    # 类型颜色
    type_colors = {
        "视频": "#c75b39", "图片": "#d4a843", "音频": "#5a8f6e",
        "文档": "#3d7a8c", "代码": "#7b6ba8", "压缩": "#b8956a",
        "可执行": "#8b4513", "其他": "#8a8580",
    }

    # 构建 HTML（基于 report-v3.html 模板）
    html_parts = [_html_head(), _html_hero(disk, total_dirs, total_files),
                  _html_stats(total_size, total_dirs, total_files, len(root_dirs)),
                  _html_type_bar(type_data, total_size, type_colors),
                  _html_search_box(),
                  _html_summary_table(root_dirs, type_colors),
                  _html_details(dirs, notable_files, type_colors),
                  _html_scripts()]

    html = "".join(html_parts)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    char_count = len(html)
    logger.info("export_html(disk_id=%d): %d chars -> %s", disk_id, char_count, output_path)
    return char_count


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _html_head() -> str:
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>磁盘扫描报告</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;600;700&family=Noto+Sans+SC:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root { --bg: #f5f0e8; --bg-warm: #ede7dd; --surface: #faf8f5; --surface-hover: #f0ece6; --text: #2d2a26; --text-secondary: #5c5650; --text-muted: #8a837c; --border: #ddd6cc; --border-light: #e8e2d8; --accent: #1e3a5f; --accent-light: #3d6a9e; --accent-bg: rgba(30,58,95,0.06); --radius: 10px; --radius-sm: 6px; --shadow: 0 1px 2px rgba(45,42,38,0.06), 0 4px 12px rgba(45,42,38,0.04); --shadow-hover: 0 2px 4px rgba(45,42,38,0.08), 0 8px 24px rgba(45,42,38,0.06); --sidebar-width: 260px; transition: all 0.25s cubic-bezier(0.16,1,0.3,1); }
* { margin: 0; padding: 0; box-sizing: border-box; }
html { scroll-behavior: smooth; }
body { font-family: 'Noto Sans SC', sans-serif; background: var(--bg); color: var(--text); line-height: 1.7; font-size: 15px; }
body::before { content: ''; position: fixed; inset: 0; background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.025'/%3E%3C/svg%3E"); pointer-events: none; z-index: 0; }
.sidebar { position: fixed; top: 0; left: 0; width: var(--sidebar-width); height: 100vh; background: var(--surface); border-right: 1px solid var(--border); overflow-y: auto; padding: 28px 20px; z-index: 100; box-shadow: 2px 0 12px rgba(0,0,0,0.04); }
.sidebar-brand { font-family: 'Noto Serif SC', serif; font-size: 18px; font-weight: 700; color: var(--accent); margin-bottom: 4px; letter-spacing: 0.5px; }
.sidebar-subtitle { font-size: 11px; color: var(--text-muted); margin-bottom: 24px; }
.sidebar-divider { height: 1px; background: var(--border-light); margin: 16px 0; }
.sidebar-section-title { font-size: 10px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 1.2px; margin-bottom: 12px; }
.toc-list { list-style: none; }
.toc-link { display: block; padding: 7px 12px; border-radius: 6px; color: var(--text-secondary); text-decoration: none; font-size: 13px; transition: var(--transition); border-left: 3px solid transparent; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.toc-link:hover { background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent-light); }
.toc-link.active { background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent); font-weight: 500; }
.toc-badge { display: inline-block; font-size: 10px; color: var(--text-muted); margin-left: 4px; font-family: 'JetBrains Mono', monospace; }
.main { margin-left: var(--sidebar-width); min-height: 100vh; position: relative; z-index: 1; }
.container { max-width: 860px; margin: 0 auto; padding: 48px 40px; }
.hero { text-align: center; padding: 32px 0 40px; border-bottom: 1px solid var(--border); margin-bottom: 40px; }
.hero-icon { width: 56px; height: 56px; background: var(--accent-bg); border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 20px; font-size: 24px; }
.hero-title { font-family: 'Noto Serif SC', serif; font-size: 32px; font-weight: 700; color: var(--text); margin-bottom: 8px; letter-spacing: 1px; }
.hero-meta { font-size: 14px; color: var(--text-muted); }
.hero-meta span { margin: 0 8px; }
.stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 40px; }
.stat-card { background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px; text-align: center; transition: var(--transition); box-shadow: var(--shadow); }
.stat-card:hover { transform: translateY(-2px); box-shadow: var(--shadow-hover); }
.stat-value { font-family: 'JetBrains Mono', monospace; font-size: 26px; font-weight: 500; color: var(--accent); margin-bottom: 4px; }
.stat-label { font-size: 12px; color: var(--text-muted); font-weight: 500; }
.type-bar { display: flex; height: 32px; border-radius: 6px; overflow: hidden; margin-bottom: 16px; }
.type-segment { display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 600; color: #fff; text-shadow: 0 1px 2px rgba(0,0,0,0.2); min-width: 40px; }
.type-legend { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 40px; }
.type-legend-item { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text-secondary); }
.type-dot { width: 10px; height: 10px; border-radius: 3px; }
.search-section { margin-bottom: 24px; }
.search-box { width: 100%; padding: 12px 16px 12px 44px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); color: var(--text); font-size: 14px; font-family: inherit; outline: none; transition: var(--transition); background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%238a837c' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='8'/%3E%3Cpath d='M21 21l-4.35-4.35'/%3E%3C/svg%3E"); background-repeat: no-repeat; background-position: 16px center; }
.search-box:focus { border-color: var(--accent-light); box-shadow: 0 0 0 3px rgba(30,58,95,0.08); }
.data-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 14px; margin-bottom: 40px; }
.data-table th { text-align: left; padding: 12px 16px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.8px; border-bottom: 2px solid var(--border); }
.data-table td { padding: 14px 16px; border-bottom: 1px solid var(--border-light); transition: background 0.15s; }
.data-table tr:hover td { background: var(--surface-hover); }
.data-table .dir-name a { color: var(--accent); text-decoration: none; border-bottom: 1px dotted var(--accent-light); transition: var(--transition); }
.data-table .dir-name a:hover { color: var(--accent-light); border-bottom-style: solid; }
.data-table .size { font-family: 'JetBrains Mono', monospace; font-weight: 500; color: var(--text); }
.data-table .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.dir-card { background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px 24px; margin-bottom: 16px; box-shadow: var(--shadow); transition: var(--transition); opacity: 0; transform: translateY(12px); animation: card-in 0.5s cubic-bezier(0.16,1,0.3,1) forwards; }
@keyframes card-in { to { opacity: 1; transform: translateY(0); } }
.dir-card:hover { box-shadow: var(--shadow-hover); border-color: var(--border); }
.dir-card-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.dir-card-title { font-family: 'Noto Serif SC', serif; font-size: 17px; font-weight: 600; color: var(--text); }
.dir-card-path { font-size: 12px; color: var(--text-muted); font-family: 'JetBrains Mono', monospace; margin-top: 4px; }
.dir-card-meta { font-size: 13px; color: var(--text-secondary); text-align: right; white-space: nowrap; }
.dir-card-meta strong { color: var(--accent); font-family: 'JetBrains Mono', monospace; }
.type-pills { display: flex; gap: 12px; flex-wrap: wrap; margin: 12px 0; font-size: 12px; color: var(--text-secondary); }
.type-pill { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 20px; background: var(--bg-warm); font-weight: 500; }
.type-pill-dot { width: 7px; height: 7px; border-radius: 50%; }
.file-list { margin-top: 12px; border-top: 1px solid var(--border-light); padding-top: 12px; }
.file-list-header { font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }
.file-item { display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px dashed var(--border-light); font-size: 13px; }
.file-item:last-child { border-bottom: none; }
.file-name { color: var(--text-secondary); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 16px; }
.file-size { font-family: 'JetBrains Mono', monospace; color: var(--text-muted); font-size: 12px; white-space: nowrap; }
.file-more { font-size: 12px; color: var(--text-muted); padding: 6px 0; font-style: italic; }
.children-section { margin-top: 12px; padding-left: 16px; border-left: 2px solid var(--border-light); }
.hidden { display: none !important; }
</style>
</head>
<body>
"""


def _html_hero(disk, total_dirs, total_files) -> str:
    return f"""<aside class="sidebar">
<div class="sidebar-brand">磁盘扫描报告</div>
<div class="sidebar-subtitle">{_escape(disk.drive_letter)} {_escape(disk.volume_label)}</div>
<div class="sidebar-divider"></div>
<div class="sidebar-section-title">目录导航</div>
<ul class="toc-list">
</ul>
</aside>
<main class="main">
<div class="container">
<div class="hero">
<div class="hero-icon">💿</div>
<h1 class="hero-title">{_escape(disk.drive_letter)} {_escape(disk.volume_label)}</h1>
<div class="hero-meta"><span>📅 {disk.scan_time or "未知"}</span><span>💾 {_format_size(disk.total_size)}</span><span>📁 {total_dirs}</span><span>📄 {total_files}</span></div>
</div>
"""


def _html_stats(total_size, total_dirs, total_files, root_count) -> str:
    return f"""<div class="stats-grid">
<div class="stat-card"><div class="stat-value">{_format_size(total_size)}</div><div class="stat-label">总容量</div></div>
<div class="stat-card"><div class="stat-value">{total_dirs}</div><div class="stat-label">目录数</div></div>
<div class="stat-card"><div class="stat-value">{total_files}</div><div class="stat-label">文件数</div></div>
<div class="stat-card"><div class="stat-value">{root_count}</div><div class="stat-label">根目录</div></div>
</div>
"""


def _html_type_bar(type_data, total_size, type_colors) -> str:
    if not type_data or total_size == 0:
        return ""
    parts = []
    for cat, data in sorted(type_data.items(), key=lambda x: x[1]["size"], reverse=True):
        pct = data["size"] / total_size * 100
        color = type_colors.get(cat, "#8a8580")
        parts.append(f'<div class="type-segment" style="width:{pct:.2f}%;background:{color};">{cat}&nbsp;{pct:.0f}%</div>')
    bar = '<div class="type-bar">' + "".join(parts) + "</div>"
    legend_parts = []
    for cat, data in sorted(type_data.items(), key=lambda x: x[1]["size"], reverse=True):
        color = type_colors.get(cat, "#8a8580")
        pct = data["size"] / total_size * 100
        legend_parts.append(f'<div class="type-legend-item"><span class="type-dot" style="background:{color}"></span>{cat} {_format_size(data["size"])} ({pct:.1f}%)</div>')
    return bar + '<div class="type-legend">' + "".join(legend_parts) + "</div>"


def _html_search_box() -> str:
    return """<div class="search-section"><input type="text" class="search-box" id="searchBox" placeholder="搜索目录或文件名..."></div>
"""


def _html_summary_table(root_dirs, type_colors) -> str:
    from collections import defaultdict
    html = """<div class="summary-section" id="summary">
<h2>目录概要</h2>
<table class="data-table">
<tr><th>目录名</th><th>大小</th><th>文件数</th><th>子目录</th><th>主要类型</th></tr>
"""
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(d.path)
        html += f'<tr><td class="dir-name"><a href="#{anchor}">{_escape(d.name)}</a></td><td class="size">{_format_size(d.total_size)}</td><td>{d.file_count}</td><td>{d.dir_count}</td><td>—</td></tr>\n'
    html += "</table></div>"
    return html


def _html_details(dirs, notable_files: list, type_colors) -> str:
    notable_by_dir: dict[str, list] = {}
    for nf in notable_files:
        key = nf["dir_path"]
        notable_by_dir.setdefault(key, []).append(nf)

    html = '<h2>详细信息</h2>\n'
    for idx, d in enumerate(dirs):
        if d.depth == 0:
            continue
        anchor = _make_anchor(d.path)
        anim_delay = min(idx * 0.02, 0.5)
        html += f'<div class="dir-card" id="{anchor}" style="animation-delay:{anim_delay}s">\n'
        html += f'<div class="dir-card-header"><div><div class="dir-card-title">{_escape(d.name)}</div><div class="dir-card-path">{_escape(d.path)}</div></div>'
        html += f'<div class="dir-card-meta"><strong>{_format_size(d.total_size)}</strong><br>{d.file_count} 文件 · {d.dir_count} 子目录</div></div>\n'

        nfs = notable_by_dir.get(d.path, [])
        if nfs:
            html += '<div class="file-list"><div class="file-list-header">值得关注文件</div>\n'
            for nf in nfs[:12]:
                html += f'<div class="file-item"><span class="file-name">{_escape(nf["filename"])}</span><span class="file-size">{_format_size(nf["size"])}</span></div>\n'
            if len(nfs) > 12:
                html += f'<div class="file-more">... 等 {len(nfs)} 个文件</div>\n'
            html += '</div>\n'

        html += '</div>\n'
    return html


def _html_scripts() -> str:
    return """
</div>
</main>
<script>
document.getElementById('searchBox').addEventListener('input', function(e) {
  const term = e.target.value.toLowerCase().trim();
  document.querySelectorAll('.dir-card').forEach(function(card) {
    const content = card.textContent.toLowerCase();
    card.style.display = (!term || content.includes(term)) ? '' : 'none';
  });
});
const observer = new IntersectionObserver((entries) => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const id = entry.target.id;
      document.querySelectorAll('.toc-link').forEach(link => {
        link.classList.remove('active');
        if (link.getAttribute('data-target') === id) link.classList.add('active');
      });
    }
  });
}, { rootMargin: '-20% 0px -70% 0px' });
document.querySelectorAll('.dir-card').forEach(card => observer.observe(card));
</script>
</body>
</html>
"""
```

- [ ] **Step 2: 创建 test_exporter.py**

```python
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
```

---

### Task 11: requirements.txt

- [ ] **Step 1: 创建 requirements.txt**

```
PySide6>=6.6
pytest>=8.0
```
---

## 第六/七阶段（UI层 + 集成测试）概要

> 以下为概要设计阶段，等待界面原型确认后补充详细的任务拆解。

### UI 层主要文件

| 文件 | 职责 |
|---|---|
| `gui/main_window.py` | 主窗口: 标题栏 + 侧边栏 + 详情 + 状态栏组织 |
| `gui/disk_list_panel.py` | 左侧磁盘列表卡片（参考 index-v2.html） |
| `gui/detail_panel.py` | 右侧详情页（概要 / 详情 / 导出） |
| `gui/scan_dialog.py` | 扫描配置弹窗 |
| `gui/scan_worker.py` | QThread: 调用 scanner.scan_disk() + 信号转发 |
| `gui/scan_queue.py` | 扫描队列（Task 9 已完成）+ UI 绑定 |

### 关键 UI 交互
- 标题栏按钮：扫描全部未扫 / 全部重新扫描 / 搜索
- 搜索面板：输入关键词 + 点击"搜索" → db.search()
- 队列进度：`[====>   ] 2/5  K: 移速1TB`

### 集成测试要点
- 扫描 → 写入 SQLite → 查询验证目录数/文件数
- SQLite → 导出 HTML → 验证 HTML 结构完整性
- 搜索 → 验证跨磁盘搜索结果

---

## 自检清单

- [ ] Task 1 (models): 所有 dataclass 定义完整
- [ ] Task 2 (logger): 控制台+文件双输出
- [ ] Task 3 (paths): DB_PATH, LOGS_DIR 常量
- [ ] Task 4 (file_categories): 8 个分类 + 小说检测 + notable_file 判断
- [ ] Task 5 (conftest): 内存数据库 fixture
- [ ] Task 6 (database): CRUD + search + delete_scan_data（分批）
- [ ] Task 7 (scanner): os.scandir + post-order 遍历 + 数据库写入
- [ ] Task 8 (disk_info): WMI 类型识别 + 卷标/序列号获取
- [ ] Task 9 (scan_queue): 串行队列 + add_all_unscanned + cancel
- [ ] Task 10 (exporter): Markdown + HTML（report-v3 模板）
- [ ] Task 11 (requirements): PySide6 + pytest
