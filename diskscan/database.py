"""SQLite 数据层 — 连接管理、CRUD、搜索"""

import logging
import os
import sqlite3
import time
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable

from .models import DiskInfo, DirectoryInfo, FileCategoryInfo, NotableFileInfo

logger = logging.getLogger("database")


class Database:
    def __init__(self, db_path: str | Path):
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        self.conn = sqlite3.connect(self._db_path, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=60000")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_schema()
        self._migrate_schema()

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
                dir_count INTEGER NOT NULL,
                is_ignored INTEGER NOT NULL DEFAULT 0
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

    def _migrate_schema(self):
        """兼容旧数据库：添加 is_ignored 列。"""
        cursor = self.conn.execute("PRAGMA table_info(directories)")
        columns = {row[1] for row in cursor.fetchall()}
        if "is_ignored" not in columns:
            self.conn.execute(
                "ALTER TABLE directories ADD COLUMN is_ignored INTEGER NOT NULL DEFAULT 0")
            self.conn.commit()
            logger.info("数据库迁移: directories 表增加 is_ignored 列")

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
                is_ignored=bool(r[9]) if len(r) > 9 else False,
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

    def delete_scan_data(self, disk_id: int, batch_size: int = 1000) -> int:
        t0 = time.perf_counter()
        logger.info("delete_scan_data(disk_id=%d) starting", disk_id)

        self.conn.execute(
            "DELETE FROM notable_files WHERE dir_id IN (SELECT id FROM directories WHERE disk_id=?)",
            (disk_id,))

        self.conn.execute(
            "DELETE FROM file_categories WHERE dir_id IN (SELECT id FROM directories WHERE disk_id=?)",
            (disk_id,))

        total_deleted = 0
        while True:
            # 按 depth DESC 先删子目录，避免外键约束失败
            cursor = self.conn.execute(
                "DELETE FROM directories WHERE disk_id=? AND rowid IN "
                "(SELECT rowid FROM directories WHERE disk_id=? ORDER BY depth DESC LIMIT ?)",
                (disk_id, disk_id, batch_size))
            deleted = cursor.rowcount
            total_deleted += deleted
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
            # 先插入所有目录，parent_id 暂设为 NULL，避免外键约束失败
            self.conn.executemany(
                "INSERT INTO directories (disk_id, parent_id, name, path, depth, "
                "total_size, file_count, dir_count, is_ignored) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(d.disk_id, None, d.name, d.path, d.depth,
                  d.total_size, d.file_count, d.dir_count, int(d.is_ignored)) for d in directories])

            # 获取 path -> 实际 id 映射
            cursor = self.conn.execute(
                "SELECT path, id FROM directories WHERE disk_id=?", (disk_id,))
            path_to_id = {row[0]: row[1] for row in cursor.fetchall()}

            # 建立 scanner 临时 id -> 数据库实际 id 的映射
            temp_id_to_real_id = {}
            for d in directories:
                if d.id is not None:
                    temp_id_to_real_id[d.id] = path_to_id.get(d.path)

            # 更新 parent_id 为数据库实际分配的 id
            for d in directories:
                if d.depth > 0:
                    parent_path = str(Path(d.path).parent)
                    parent_id = path_to_id.get(parent_path)
                    if parent_id:
                        self.conn.execute(
                            "UPDATE directories SET parent_id=? WHERE id=?",
                            (parent_id, path_to_id[d.path]))

            # 关联 file_categories（将临时 dir_id 替换为实际 id）
            for fc in file_categories:
                fc.dir_id = temp_id_to_real_id.get(fc.dir_id, fc.dir_id)

            # 关联 notable_files（将临时 dir_id 替换为实际 id）
            for nf in notable_files:
                nf.dir_id = temp_id_to_real_id.get(nf.dir_id, nf.dir_id)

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
            """SELECT COALESCE(d.volume_label, '') as volume_label, d.drive_letter, dir.path, dir.name, dir.total_size as size
               FROM directories dir
               JOIN disks d ON dir.disk_id = d.id
               WHERE dir.name LIKE ?
               UNION ALL
               SELECT COALESCE(d.volume_label, '') as volume_label, d.drive_letter, nf.path, nf.filename, nf.size as size
               FROM notable_files nf
               JOIN directories dir ON nf.dir_id = dir.id
               JOIN disks d ON dir.disk_id = d.id
               WHERE nf.filename LIKE ?
               ORDER BY size DESC LIMIT ?""",
            (pattern, pattern, limit))
        seen = set()
        results = []
        for row in cursor.fetchall():
            key = (row[1], row[2], row[3])  # (drive_letter, path, name/filename)
            if key in seen:
                continue
            seen.add(key)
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
