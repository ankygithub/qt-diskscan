"""扫描工作线程 — QThread 包装 scanner.scan_disk()"""

import logging
from PySide6.QtCore import QThread, Signal

from diskscan.scanner import scan_disk
from diskscan.database import Database
from diskscan.models import ScanResult

logger = logging.getLogger("scan_worker")


class ScanWorker(QThread):
    """在独立线程中执行磁盘扫描，通过信号向 UI 报告进度。"""

    # 信号：current_path, file_count, percentage(0-100)
    progress = Signal(str, int, int)
    # 扫描完成
    completed = Signal(ScanResult)
    # 发生错误
    error = Signal(str)

    def __init__(
        self,
        drive_letter: str,
        max_depth: int,
        large_file_threshold_mb: int,
        skip_system_dirs: bool,
        db_path: str,
        disk_id: int | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.drive_letter = drive_letter
        self.max_depth = max_depth
        self.large_file_threshold_mb = large_file_threshold_mb
        self.skip_system_dirs = skip_system_dirs
        self.db_path = db_path
        self.disk_id = disk_id
        self._cancelled = False

    def cancel(self):
        """请求取消扫描。scanner 会在下一个目录检查后退出。"""
        self._cancelled = True

    def run(self):
        try:
            # 每个线程使用独立的数据库连接
            db = Database(self.db_path)
            try:
                def on_progress(path: str, count: int, pct: int):
                    if not self._cancelled:
                        self.progress.emit(path, count, pct)

                result = scan_disk(
                    drive_letter=self.drive_letter,
                    max_depth=self.max_depth,
                    large_file_threshold_mb=self.large_file_threshold_mb,
                    skip_system_dirs=self.skip_system_dirs,
                    db=db,
                    disk_id=self.disk_id,
                    on_progress=on_progress,
                )
                if not self._cancelled:
                    self.completed.emit(result)
            finally:
                db.close()
        except Exception as e:
            logger.exception("扫描线程异常")
            self.error.emit(str(e))
