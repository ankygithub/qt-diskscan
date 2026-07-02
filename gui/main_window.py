"""主窗口 — 业务层与 UI 层的桥梁"""

import logging
import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal, QThread
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSplitter,
    QMessageBox, QProgressBar, QStatusBar,
)

from diskscan.logger import setup_logger
from diskscan.paths import DB_PATH, LOGS_DIR, DATA_DIR
from diskscan.database import Database
from diskscan.disk_info import get_disk_info, get_all_drive_types_wmi
from diskscan.models import DiskInfo, ScanResult
from diskscan.ignore_config import ensure_default_config

from gui.disk_list_panel import DiskListPanel
from gui.detail_panel import DetailPanel
from gui.scan_worker import ScanWorker
from gui.scan_queue import ScanQueue

logger = logging.getLogger("main_window")


class MainWindow(QMainWindow):
    """DiskScan 主窗口。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("DiskScan 磁盘管理器")
        self.setMinimumSize(1100, 700)

        # 初始化日志
        setup_logger(str(LOGS_DIR))
        logger.info("应用启动")

        # 主数据库（UI 主线程只读）
        self._db = Database(str(DB_PATH))

        # 确保忽略配置文件存在
        import os
        ensure_default_config(os.path.join(DATA_DIR, "scan_ignore.json"))

        # 扫描队列
        self._scan_queue = ScanQueue(self._db)
        self._scan_queue.on_progress = self._on_queue_progress
        self._scan_queue.on_finished = self._on_queue_finished

        # 当前扫描 worker
        self._current_worker: ScanWorker | None = None
        # 批量扫描总任务数（用于进度显示 X/Y）
        self._total_queue_tasks: int = 0

        self._init_ui()

        # 延迟加载磁盘列表：先显示窗口，再后台检测磁盘
        # 避免 PowerShell WMI 查询阻塞 UI 初始化
        self.disk_list.show_loading("正在检测磁盘...")
        QTimer.singleShot(0, self._refresh_disk_list)

        # 定时器：状态栏刷新
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._update_status_bar)
        self._status_timer.start(2000)

        # 定时器：队列轮询
        self._queue_timer = QTimer(self)
        self._queue_timer.timeout.connect(self._process_queue)
        self._queue_timer.start(1000)

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ===== 标题栏 =====
        toolbar = QWidget()
        toolbar.setFixedHeight(48)
        toolbar.setStyleSheet("background:#ffffff;border-bottom:1px solid #e5e5e5;")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(16, 0, 16, 0)
        tb_layout.setSpacing(10)

        brand = QLabel("💿 DiskScan")
        brand.setStyleSheet("font-size:18px;font-weight:700;color:#1f1f1f;")
        tb_layout.addWidget(brand)
        tb_layout.addStretch()

        self.btn_start_scan = QPushButton("开始扫描")
        self.btn_start_scan.setFixedHeight(32)
        self.btn_start_scan.setStyleSheet(
            "QPushButton{background:#005fb8;color:#fff;border:none;border-radius:6px;padding:0 16px;font-size:13px;}"
            "QPushButton:hover{background:#004a8f;}"
        )
        self.btn_start_scan.clicked.connect(self._on_start_scan_current)
        tb_layout.addWidget(self.btn_start_scan)

        self.btn_scan_all = QPushButton("扫描全部未扫")
        self.btn_scan_all.setFixedHeight(32)
        self.btn_scan_all.setStyleSheet(
            "QPushButton{background:#f0f0f0;border:1px solid #d0d0d0;border-radius:6px;padding:0 14px;font-size:13px;}"
            "QPushButton:hover{background:#e0e0e0;}"
        )
        self.btn_scan_all.clicked.connect(self._on_scan_all_unscanned)
        tb_layout.addWidget(self.btn_scan_all)

        self.btn_rescan_all = QPushButton("全部重新扫描")
        self.btn_rescan_all.setFixedHeight(32)
        self.btn_rescan_all.setStyleSheet(
            "QPushButton{background:#f0f0f0;border:1px solid #d0d0d0;border-radius:6px;padding:0 14px;font-size:13px;}"
            "QPushButton:hover{background:#e0e0e0;}"
        )
        self.btn_rescan_all.clicked.connect(self._on_rescan_all)
        tb_layout.addWidget(self.btn_rescan_all)

        self.btn_search = QPushButton("🔍 搜索")
        self.btn_search.setFixedHeight(32)
        self.btn_search.setStyleSheet(
            "QPushButton{background:transparent;border:none;border-radius:6px;padding:0 12px;font-size:13px;}"
            "QPushButton:hover{background:#f0f0f0;}"
        )
        self.btn_search.clicked.connect(self._on_search)
        tb_layout.addWidget(self.btn_search)

        self.btn_refresh = QPushButton("🔄")
        self.btn_refresh.setFixedHeight(32)
        self.btn_refresh.setFixedWidth(32)
        self.btn_refresh.setStyleSheet(
            "QPushButton{background:transparent;border:none;border-radius:6px;font-size:14px;}"
            "QPushButton:hover{background:#f0f0f0;}"
        )
        self.btn_refresh.clicked.connect(self._refresh_disk_list)
        tb_layout.addWidget(self.btn_refresh)

        main_layout.addWidget(toolbar)

        # ===== 主内容区分栏 =====
        splitter = QSplitter(Qt.Horizontal)

        # 左侧磁盘列表
        self.disk_list = DiskListPanel()
        self.disk_list.disk_selected.connect(self._on_disk_selected)
        self.disk_list.scan_requested.connect(self._on_scan_requested)
        self.disk_list.export_requested.connect(self._on_export_requested)
        self.disk_list.clear_requested.connect(self._on_clear_requested)
        self.disk_list.open_explorer.connect(self._on_open_explorer)
        self.disk_list.refresh_requested.connect(self._refresh_disk_list)
        splitter.addWidget(self.disk_list)

        # 右侧详情
        self.detail = DetailPanel()
        self.detail.scan_requested.connect(self._on_scan_requested)
        splitter.addWidget(self.detail)
        splitter.setSizes([260, 840])

        main_layout.addWidget(splitter, 1)

        # ===== 状态栏 =====
        self.status = QStatusBar()
        self.status.setStyleSheet("QStatusBar{background:#f8f8f8;border-top:1px solid #e5e5e5;font-size:12px;}")
        self.setStatusBar(self.status)

        self.status_label = QLabel("就绪")
        self.status.addWidget(self.status_label)

        self.queue_progress = QProgressBar()
        self.queue_progress.setFixedWidth(200)
        self.queue_progress.setFixedHeight(14)
        self.queue_progress.setTextVisible(True)
        self.queue_progress.setRange(0, 1)
        self.queue_progress.setValue(0)
        self.queue_progress.hide()
        self.status.addPermanentWidget(self.queue_progress)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setFixedHeight(24)
        self.cancel_btn.setStyleSheet(
            "QPushButton{background:transparent;color:#c75b39;border:1px solid #c75b39;border-radius:4px;padding:0 8px;font-size:11px;}"
            "QPushButton:hover{background:#c75b39;color:#fff;}"
        )
        self.cancel_btn.clicked.connect(self._on_cancel)
        self.cancel_btn.hide()
        self.status.addPermanentWidget(self.cancel_btn)

    # ===== 事件处理 =====

    def _refresh_disk_list(self):
        """重新检测所有磁盘并刷新列表。

        优化点：
        1. 批量 WMI 查询（一次 PowerShell 获取所有磁盘类型）
        2. 数据库查询提前到循环外
        3. 避免阻塞 UI 主线程（由 QTimer.singleShot 调用）
        """
        logger.info("刷新磁盘列表...")
        t0 = time.time()
        import string
        import ctypes

        # 批量获取 WMI 磁盘类型（只启动一次 PowerShell）
        wmi_types = get_all_drive_types_wmi()

        # 数据库查询只执行一次
        db_disks = self._db.get_all_disks()
        db_by_serial = {d.volume_serial: d for d in db_disks if d.volume_serial}
        db_by_letter = {d.drive_letter.rstrip(":").upper(): d for d in db_disks}

        online_letters: set[str] = set()
        disks: list[DiskInfo] = []

        for letter in string.ascii_uppercase:
            drive = f"{letter}:\\"
            drive_type_code = ctypes.windll.kernel32.GetDriveTypeW(drive)
            if drive_type_code <= 1:
                continue

            # 直接用 ctypes 获取基本信息（快）
            info = get_disk_info(f"{letter}:")

            # 用批量 WMI 结果覆盖类型（避免逐个启动 PowerShell）
            wmi_type = wmi_types.get(letter)
            if wmi_type:
                info.drive_type = wmi_type

            # 与数据库合并：优先用 serial 匹配，其次用盘符
            db_match = db_by_serial.get(info.volume_serial)
            if db_match is None:
                db_match = db_by_letter.get(letter)
            if db_match:
                info.id = db_match.id
                info.scan_time = db_match.scan_time

            disks.append(info)
            online_letters.add(info.drive_letter.rstrip(":"))
            self._db.upsert_disk(info)

        # 从数据库加载已扫描过的离线磁盘
        for db_d in db_disks:
            if db_d.scan_time and db_d.drive_letter.rstrip(":").upper() not in online_letters:
                db_d.is_online = False
                self._db.upsert_disk(db_d)
                disks.append(db_d)

        self.disk_list.set_disks(disks)
        elapsed = time.time() - t0
        logger.info("磁盘列表刷新完成: %d 个磁盘（含 %d 个离线），耗时 %.2fs",
                    len(disks), sum(1 for d in disks if not d.is_online), elapsed)

    def _on_disk_selected(self, drive_letter: str):
        """用户点击磁盘卡片。"""
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == drive_letter), None)
        if disk:
            self.detail.set_disk(disk)
            logger.info("选中磁盘: %s %s", drive_letter, disk.volume_label)

    def _on_scan_requested(self, drive_letter: str, config: dict = None):
        """详情面板或右键菜单请求扫描。"""
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == drive_letter), None)
        if config is None:
            # 右键菜单触发，弹出扫描配置对话框
            from gui.scan_dialog import ScanDialog
            dlg = ScanDialog(drive_letter, self)
            if dlg.exec():
                config = dlg.get_config()
            else:
                return
        self._start_scan(drive_letter, config, disk_id=disk.id if disk else None)

    def _on_start_scan_current(self):
        """标题栏"开始扫描"按钮：扫描当前选中磁盘。"""
        if not self.disk_list._current_letter:
            QMessageBox.information(self, "提示", "请先选择一个磁盘。")
            return
        drive_letter = self.disk_list._current_letter
        from gui.scan_dialog import ScanDialog
        dlg = ScanDialog(drive_letter, self)
        if dlg.exec():
            disks = self._db.get_all_disks()
            disk = next((d for d in disks if d.drive_letter == drive_letter), None)
            self._start_scan(drive_letter, dlg.get_config(), disk_id=disk.id if disk else None)

    def _on_export_requested(self, drive_letter: str):
        """左侧卡片右键导出。"""
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == drive_letter), None)
        if disk:
            # 只切换 UI 状态，不重复发射信号
            self.disk_list.select_disk(drive_letter)
            self.detail.set_disk(disk)
            # 切到导出标签（直接调用避免 click 的信号副作用）
            self.detail._set_tab("导出")

    def _on_open_explorer(self, drive_letter: str):
        """在资源管理器中打开磁盘。"""
        import subprocess
        path = f"{drive_letter.rstrip(':/')}:\\"
        subprocess.run(["explorer", path], creationflags=subprocess.CREATE_NO_WINDOW)

    def _on_cancel(self):
        """取消当前扫描或队列。"""
        if self._current_worker and self._current_worker.isRunning():
            self._current_worker.cancel()
            self.status_label.setText("已请求取消扫描")
        self._scan_queue.cancel()
        self.cancel_btn.hide()

    def _on_clear_requested(self, drive_letter: str):
        """左侧卡片右键清除扫描数据。"""
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == drive_letter), None)
        if not disk or not disk.id:
            return
        reply = QMessageBox.question(
            self, "确认清除", f"确定要清除 {drive_letter} 的扫描数据吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        self.status_label.setText(f"清除中: {drive_letter} ...")
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        try:
            deleted = self._db.delete_scan_data(disk.id)
            self.status_label.setText(f"{drive_letter} 扫描数据已清除 ({deleted} 条记录)")
            logger.info("清除扫描数据: %s, deleted=%d", drive_letter, deleted)
        except Exception as e:
            logger.exception("清除扫描数据失败: %s", drive_letter)
            QMessageBox.critical(self, "清除失败", f"清除 {drive_letter} 数据失败:\n{str(e)}")
            self.status_label.setText(f"清除失败: {drive_letter}")
            return
        self._refresh_disk_list()
        refreshed = self._db.get_all_disks()
        disk = next((d for d in refreshed if d.drive_letter == drive_letter), None)
        if disk:
            self.detail.set_disk(disk)

    def _start_scan(self, drive_letter: str, config: dict, disk_id: int = None):
        """启动扫描任务。"""
        if self._current_worker and self._current_worker.isRunning():
            QMessageBox.warning(self, "扫描中", "当前已有扫描任务在运行，请等待完成。")
            return

        self.status_label.setText(f"正在扫描 {drive_letter}...")
        logger.info("启动扫描: %s, disk_id=%s, config=%s", drive_letter, disk_id, config)

        self._current_worker = ScanWorker(
            drive_letter=drive_letter,
            max_depth=config.get("max_depth", 2),
            large_file_threshold_mb=config.get("large_file_threshold_mb", 50),
            skip_system_dirs=config.get("skip_system_dirs", True),
            db_path=str(DB_PATH),
            disk_id=disk_id,
            parent=self,
        )
        self._current_worker.progress.connect(self._on_scan_progress)
        self._current_worker.completed.connect(self._on_scan_completed)
        self._current_worker.error.connect(self._on_scan_error)
        self._current_worker.start()

    def _on_scan_progress(self, path: str, count: int, pct: int):
        remaining = self._scan_queue.remaining
        current_idx = max(1, self._total_queue_tasks - remaining)
        if self._total_queue_tasks > 1:
            self.status_label.setText(f"[{current_idx}/{self._total_queue_tasks}] 扫描中 {path} ({count} 文件)")
        else:
            self.status_label.setText(f"扫描中: {path} ({count} 文件)")

    def _on_scan_completed(self, result: ScanResult):
        remaining = self._scan_queue.remaining
        current_idx = self._total_queue_tasks - remaining
        if self._total_queue_tasks > 1:
            self.status_label.setText(
                f"[{current_idx}/{self._total_queue_tasks}] 完成 {result.drive_letter} "
                f"({result.total_dirs} 目录, {result.total_files} 文件, {result.elapsed_seconds:.1f}s)"
            )
        else:
            self.status_label.setText(
                f"扫描完成: {result.drive_letter} ({result.total_dirs} 目录, "
                f"{result.total_files} 文件, {result.elapsed_seconds:.1f}s)"
            )
        self._current_worker = None
        self._scan_queue.task_completed()
        self._refresh_disk_list()
        # 如果当前选中的是该磁盘，刷新详情
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == result.drive_letter), None)
        if disk:
            self.detail.set_disk(disk)
        logger.info("扫描完成信号: %s, 队列剩余=%d", result.drive_letter, remaining)

    def _on_scan_error(self, msg: str):
        QMessageBox.critical(self, "扫描错误", msg)
        self.status_label.setText(f"扫描失败: {msg}")
        self._current_worker = None
        self._scan_queue.task_completed()
        logger.error("扫描错误: %s", msg)

    # ===== 批量扫描 =====

    def _on_scan_all_unscanned(self):
        from gui.scan_dialog import ScanDialog
        dlg = ScanDialog("[扫描全部未扫描磁盘]", self)
        if not dlg.exec():
            return
        config = dlg.get_config()
        disks = self._db.get_all_disks()
        count = self._scan_queue.add_all_unscanned(disks, max_depth=config["max_depth"])
        if count == 0:
            QMessageBox.information(self, "提示", "所有磁盘均已扫描，没有待扫描的磁盘。")
        else:
            self._total_queue_tasks = count
            self.status_label.setText(f"已添加 {count} 个磁盘到扫描队列 (深度={config['max_depth']}层)")
            logger.info("批量扫描未扫: %d 个磁盘, depth=%d", count, config["max_depth"])

    def _on_rescan_all(self):
        from gui.scan_dialog import ScanDialog
        dlg = ScanDialog("[全部重新扫描]", self)
        if not dlg.exec():
            return
        config = dlg.get_config()
        disks = self._db.get_all_disks()
        count = self._scan_queue.add_all_rescan(disks, max_depth=config["max_depth"])
        self._total_queue_tasks = count
        self.status_label.setText(f"已添加 {count} 个磁盘到重新扫描队列 (深度={config['max_depth']}层)")
        logger.info("批量重新扫描: %d 个磁盘, depth=%d", count, config["max_depth"])

    def _process_queue(self):
        """每秒检查队列，如果空闲且有任务则启动下一个。"""
        if self._current_worker and self._current_worker.isRunning():
            return
        task = self._scan_queue.pop_next_task()
        if task is None:
            return
        # 查找 disk_id
        disks = self._db.get_all_disks()
        disk = next((d for d in disks if d.drive_letter == task["drive_letter"]), None)
        remaining = self._scan_queue.remaining
        current_idx = self._total_queue_tasks - remaining
        self.status_label.setText(f"[{current_idx}/{self._total_queue_tasks}] 开始扫描 {task['drive_letter']}, 剩余 {remaining} 个")
        logger.info("队列启动扫描: %s, 当前=%d/%d, 队列剩余=%d", task["drive_letter"], current_idx, self._total_queue_tasks, remaining)
        self._start_scan(task["drive_letter"], {
            "max_depth": task.get("max_depth", 2),
            "large_file_threshold_mb": 50,
            "skip_system_dirs": task.get("skip_system_dirs", True),
        }, disk_id=disk.id if disk else None)

    def _on_queue_progress(self, data: dict):
        pass  # 由状态栏定时器统一更新

    def _on_queue_finished(self):
        self.queue_progress.hide()
        self.status_label.setText("扫描队列完成")
        self._total_queue_tasks = 0

    # ===== 搜索 =====

    def _on_search(self):
        from gui.search_dialog import SearchDialog
        dlg = SearchDialog(str(DB_PATH), self)
        dlg.exec()

    # ===== 状态栏 =====

    def _update_status_bar(self):
        scanning = self._current_worker and self._current_worker.isRunning()
        queueing = self._scan_queue.remaining > 0
        if scanning or queueing:
            self.cancel_btn.show()
        else:
            self.cancel_btn.hide()
        if scanning:
            return  # 扫描中，不覆盖状态
        if queueing:
            self.queue_progress.show()
            self.queue_progress.setRange(0, self._scan_queue.remaining + 1)
            self.queue_progress.setValue(1)
            self.status_label.setText(f"队列中: 剩余 {self._scan_queue.remaining} 个任务")
        else:
            self.queue_progress.hide()

    # ===== 工具 =====

    @staticmethod
    def _fmt_size(size: int) -> str:
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if abs(size) < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} PB"

    def closeEvent(self, event):
        """关闭时清理资源。"""
        logger.info("应用退出")
        if self._current_worker and self._current_worker.isRunning():
            self._current_worker.cancel()
            self._current_worker.wait(3000)
        self._db.close()
        event.accept()
