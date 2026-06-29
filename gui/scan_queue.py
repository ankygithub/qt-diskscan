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

    def add_all_unscanned(self, disks: list, max_depth: int = 5) -> int:
        """添加所有 scan_time 为空的磁盘。返回入队数。按 drive_letter 去重。"""
        seen = set()
        count = 0
        for d in disks:
            key = d.drive_letter.upper().rstrip("\\/:")
            if key in seen:
                continue
            seen.add(key)
            if d.scan_time is None and d.is_online:
                self.add_task(d.drive_letter, mode="batch", max_depth=max_depth)
                count += 1
        return count

    def add_all_rescan(self, disks: list, max_depth: int = 5) -> int:
        """添加所有在线磁盘（全量重新扫描）。返回入队数。按 drive_letter 去重。"""
        seen = set()
        count = 0
        for d in disks:
            key = d.drive_letter.upper().rstrip("\\/:")
            if key in seen:
                continue
            seen.add(key)
            if d.is_online:
                self.add_task(d.drive_letter, mode="rescan", max_depth=max_depth)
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

    def pop_next_task(self) -> dict | None:
        """取出队列中的下一个任务并标记为运行中。如果没有任务则返回 None。"""
        with self._lock:
            if not self._tasks:
                self._running = False
                return None
            task = self._tasks.pop(0)
            self._running = True
            return task

    def task_completed(self) -> None:
        """由外部（scan_worker）回调：当前任务完成，启动下一个。"""
        self._running = False
        self._start_next()
