"""右侧详情面板 — Tab结构：概要/目录树/导出"""

import logging
import os
from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTabWidget,
    QTableWidget, QTableWidgetItem, QPushButton, QLineEdit,
    QFileDialog, QMessageBox, QProgressBar, QHeaderView,
    QTreeWidget, QTreeWidgetItem, QCheckBox, QSpinBox,
    QSizePolicy, QFrame, QScrollArea, QSplitter,
)

from diskscan.models import DiskInfo, DirectoryInfo, ExportOptions
from diskscan.database import Database
from diskscan.exporter import export_markdown, export_html
from diskscan.paths import DB_PATH

logger = logging.getLogger("detail_panel")

TYPE_COLORS = {
    "视频": "#c75b39", "图片": "#d4a843", "音频": "#5a8f6e",
    "文档": "#3d7a8c", "代码": "#7b6ba8", "压缩": "#b8956a",
    "可执行": "#8b4513", "其他": "#8a8580", "小说": "#9b6ba0",
}


def _fmt_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(size) < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


class DetailLoadWorker(QThread):
    """后台线程加载磁盘详情。"""
    loaded = Signal(object, list, dict, list)
    error = Signal(str)

    def __init__(self, disk_id: int, db_path: str, parent=None):
        super().__init__(parent)
        self.disk_id = disk_id
        self.db_path = db_path

    def run(self):
        try:
            db = Database(self.db_path)
            try:
                disks = db.get_all_disks()
                disk = next((d for d in disks if d.id == self.disk_id), None)
                dirs = db.get_disk_directories(self.disk_id)
                types = db.get_type_distribution(self.disk_id)
                notable = db.get_notable_files(self.disk_id)
                self.loaded.emit(disk, dirs, types, notable)
            finally:
                db.close()
        except Exception as e:
            logger.exception("详情加载失败")
            self.error.emit(str(e))


class DetailPanel(QWidget):
    """磁盘详情面板：Tab栏 + 内容头部 + 三个标签页。"""

    scan_requested = Signal(str, dict)   # drive_letter, config

    def __init__(self, parent=None):
        super().__init__(parent)
        self._disk: DiskInfo | None = None
        self._worker: DetailLoadWorker | None = None
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ===== 内容头部 =====
        self.header = QWidget()
        self.header.setFixedHeight(48)
        self.header.setStyleSheet("background:#ffffff;border-bottom:1px solid #e5e5e5;")
        hlay = QHBoxLayout(self.header)
        hlay.setContentsMargins(16, 0, 16, 0)
        hlay.setSpacing(12)

        # 自定义 Tab 按钮
        self.tab_buttons: dict[str, QPushButton] = {}
        for label in ["概要", "目录树", "导出"]:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFixedHeight(32)
            btn.setStyleSheet(
                "QPushButton{background:transparent;border:none;border-bottom:2px solid transparent;"
                "padding:0 12px;font-size:14px;font-weight:500;color:#5c5650;}"
                "QPushButton:checked{color:#005fb8;border-bottom-color:#005fb8;}"
                "QPushButton:hover{color:#1f1f1f;}"
            )
            btn.clicked.connect(lambda checked, l=label: self._switch_tab(l))
            self.tab_buttons[label] = btn
            hlay.addWidget(btn)

        self.tab_buttons["概要"].setChecked(True)
        hlay.addStretch()

        # 右侧磁盘信息
        self.header_disk_info = QLabel("")
        self.header_disk_info.setStyleSheet("font-size:13px;color:#5c5650;")
        hlay.addWidget(self.header_disk_info)
        layout.addWidget(self.header)

        # ===== Tab 内容区 =====
        self.content_stack = QWidget()
        self.content_layout = QVBoxLayout(self.content_stack)
        self.content_layout.setContentsMargins(16, 16, 16, 16)
        self.content_layout.setSpacing(12)

        # --- 概要页 ---
        self.summary_page = self._build_summary_page()
        self.content_layout.addWidget(self.summary_page)

        # --- 目录树页 ---
        self.tree_page = self._build_tree_page()
        self.tree_page.hide()
        self.content_layout.addWidget(self.tree_page)

        # --- 导出页 ---
        self.export_page = self._build_export_page()
        self.export_page.hide()
        self.content_layout.addWidget(self.export_page)

        layout.addWidget(self.content_stack, 1)

    # ===== 概要页 =====
    def _build_summary_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # 空状态
        self.empty_state = QWidget()
        es_layout = QVBoxLayout(self.empty_state)
        es_layout.setAlignment(Qt.AlignCenter)
        es_layout.setSpacing(12)
        es_icon = QLabel("📂")
        es_icon.setStyleSheet("font-size:48px;")
        es_layout.addWidget(es_icon, alignment=Qt.AlignCenter)
        es_text = QLabel("<b>尚未扫描</b><br>此磁盘还没有扫描记录")
        es_text.setAlignment(Qt.AlignCenter)
        es_text.setStyleSheet("font-size:14px;color:#8a837c;")
        es_layout.addWidget(es_text, alignment=Qt.AlignCenter)
        es_btn = QPushButton("开始扫描")
        es_btn.setFixedHeight(36)
        es_btn.setFixedWidth(120)
        es_btn.setStyleSheet(
            "QPushButton{background:#005fb8;color:#fff;border:none;border-radius:6px;font-size:13px;}"
            "QPushButton:hover{background:#004a8f;}"
        )
        es_btn.clicked.connect(self._on_empty_scan)
        es_layout.addWidget(es_btn, alignment=Qt.AlignCenter)
        layout.addWidget(self.empty_state)

        # 统计头部
        self.stats_header = QWidget()
        stats_layout = QHBoxLayout(self.stats_header)
        stats_layout.setContentsMargins(0, 0, 0, 0)
        stats_layout.setSpacing(24)
        self.stat_root_dirs = self._make_stat_widget("0", "根目录")
        self.stat_total_files = self._make_stat_widget("0", "总文件数")
        self.stat_total_size = self._make_stat_widget("0 GB", "总大小")
        stats_layout.addWidget(self.stat_root_dirs)
        stats_layout.addWidget(self.stat_total_files)
        stats_layout.addWidget(self.stat_total_size)
        stats_layout.addStretch()
        layout.addWidget(self.stats_header)

        # 数据表格
        self.summary_table = QTableWidget()
        self.summary_table.setColumnCount(4)
        self.summary_table.setHorizontalHeaderLabels(["目录", "大小", "文件数", "类型分布"])
        self.summary_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.summary_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.summary_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Interactive)
        self.summary_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Interactive)
        self.summary_table.horizontalHeader().setDefaultSectionSize(120)
        self.summary_table.setColumnWidth(0, 280)
        self.summary_table.setColumnWidth(1, 100)
        self.summary_table.setColumnWidth(2, 80)
        self.summary_table.setColumnWidth(3, 260)
        self.summary_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.summary_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.summary_table.verticalHeader().setVisible(False)
        self.summary_table.setStyleSheet(
            "QTableWidget{border:1px solid #e5e5e5;border-radius:8px;background:#fff;}"
            "QTableWidget::item{padding:12px 8px;border-bottom:1px solid #f0f0f0;}"
            "QHeaderView::section{background:#f8f8f8;padding:10px 8px;font-weight:600;border:1px solid #e5e5e5;}"
        )
        layout.addWidget(self.summary_table)
        return page

    def _make_stat_widget(self, value: str, label: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        v = QLabel(value)
        v.setStyleSheet("font-size:22px;font-weight:700;color:#1f1f1f;font-family:'JetBrains Mono',monospace;")
        lay.addWidget(v)
        l = QLabel(label)
        l.setStyleSheet("font-size:11px;color:#8a837c;")
        lay.addWidget(l)
        return w

    # ===== 目录树页 =====
    def _build_tree_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # 搜索框
        self.tree_search = QLineEdit()
        self.tree_search.setPlaceholderText("搜索目录...")
        self.tree_search.setStyleSheet(
            "QLineEdit{border:1px solid #d0d0d0;border-radius:6px;padding:8px 12px;font-size:13px;}"
            "QLineEdit:focus{border-color:#005fb8;}"
        )
        self.tree_search.textChanged.connect(self._on_tree_search)
        layout.addWidget(self.tree_search)

        # 树形控件
        self.tree_widget = QTreeWidget()
        self.tree_widget.setHeaderLabels(["目录", "大小", "文件数"])
        self.tree_widget.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree_widget.header().setSectionResizeMode(1, QHeaderView.Interactive)
        self.tree_widget.header().setSectionResizeMode(2, QHeaderView.Interactive)
        self.tree_widget.setColumnWidth(0, 380)
        self.tree_widget.setColumnWidth(1, 120)
        self.tree_widget.setColumnWidth(2, 80)
        self.tree_widget.setAlternatingRowColors(True)
        self.tree_widget.setStyleSheet(
            "QTreeWidget{border:1px solid #e5e5e5;border-radius:8px;background:#fff;padding:4px;}"
            "QTreeWidget::item{padding:5px 4px;border-radius:4px;}"
            "QTreeWidget::item:selected{background:#e3f2fd;color:#000;}"
            "QTreeWidget::item:hover{background:#f5f5f5;}"
            "QHeaderView::section{background:#f8f8f8;padding:8px 6px;font-weight:600;border:1px solid #e5e5e5;}"
        )
        self.tree_widget.itemExpanded.connect(self._on_tree_expand)
        layout.addWidget(self.tree_widget)
        return page

    # ===== 导出页 =====
    def _build_export_page(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setStyleSheet("QScrollArea{border:none;background:transparent;}")

        container = QWidget()
        container.setStyleSheet("background:#fff;border:1px solid #e5e5e5;border-radius:12px;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel("导出配置")
        title.setStyleSheet("font-size:18px;font-weight:700;color:#1f1f1f;")
        layout.addWidget(title)

        # 导出深度
        depth_row = QHBoxLayout()
        depth_label = QLabel("导出深度")
        depth_label.setStyleSheet("font-size:13px;color:#5c5650;")
        depth_row.addWidget(depth_label)
        self.export_depth = QSpinBox()
        self.export_depth.setRange(1, 20)
        self.export_depth.setValue(2)
        depth_row.addWidget(self.export_depth)
        depth_note = QLabel("目录层级深度")
        depth_note.setStyleSheet("font-size:12px;color:#8a837c;")
        depth_row.addWidget(depth_note)
        depth_row.addStretch()
        layout.addLayout(depth_row)

        # 大文件阈值
        threshold_row = QHBoxLayout()
        threshold_label = QLabel("大文件阈值")
        threshold_label.setStyleSheet("font-size:13px;color:#5c5650;")
        threshold_row.addWidget(threshold_label)
        self.export_threshold = QSpinBox()
        self.export_threshold.setRange(1, 1000)
        self.export_threshold.setValue(50)
        self.export_threshold.setSuffix(" MB")
        threshold_row.addWidget(self.export_threshold)
        threshold_note = QLabel("超过此大小单独列出")
        threshold_note.setStyleSheet("font-size:12px;color:#8a837c;")
        threshold_row.addWidget(threshold_note)
        threshold_row.addStretch()
        layout.addLayout(threshold_row)

        # Toggle 开关
        toggle_row = QHBoxLayout()
        self.export_large = QCheckBox("包含大文件详细列表")
        self.export_large.setChecked(True)
        toggle_row.addWidget(self.export_large)
        self.export_aggregate = QCheckBox("聚合小目录（<50MB）")
        self.export_aggregate.setChecked(True)
        toggle_row.addWidget(self.export_aggregate)
        toggle_row.addStretch()
        layout.addLayout(toggle_row)

        # 导出路径
        path_row = QHBoxLayout()
        self.export_path = QLineEdit()
        self.export_path.setPlaceholderText("导出路径...")
        path_row.addWidget(self.export_path, 1)
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self._on_browse_export)
        path_row.addWidget(browse_btn)
        layout.addLayout(path_row)

        # 操作按钮
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_export_md = QPushButton("📥 导出 Markdown")
        self.btn_export_md.setStyleSheet(
            "QPushButton{background:#005fb8;color:#fff;border:none;border-radius:6px;padding:8px 16px;font-size:13px;}"
        )
        self.btn_export_md.clicked.connect(self._export_md)
        btn_row.addWidget(self.btn_export_md)
        self.btn_preview = QPushButton("👁 预览报告")
        self.btn_preview.setStyleSheet(
            "QPushButton{background:transparent;color:#5c5650;border:1px solid #d0d0d0;border-radius:6px;padding:8px 16px;font-size:13px;}"
        )
        self.btn_preview.clicked.connect(self._preview_html)
        btn_row.addWidget(self.btn_preview)
        layout.addLayout(btn_row)

        layout.addStretch()
        page.setWidget(container)
        return page

    # ===== 公共方法 =====
    def set_disk(self, disk: DiskInfo):
        # 断开旧 worker 信号，防止旧数据覆盖到新磁盘
        if self._worker and self._worker.isRunning():
            try:
                self._worker.loaded.disconnect(self._on_data_loaded)
                self._worker.error.disconnect(self._on_load_error)
            except RuntimeError:
                pass
            self._worker = None

        self._disk = disk
        self.header_disk_info.setText(
            f"{disk.drive_letter} {disk.volume_label or '未命名'}  |  "
            f"{_fmt_size(disk.total_size)} 总容量  |  {_fmt_size(disk.used_size)} 已用"
        )
        self._update_visibility()
        if disk.scan_time and disk.id:
            self._worker = DetailLoadWorker(disk.id, str(DB_PATH))
            self._worker.loaded.connect(self._on_data_loaded)
            self._worker.error.connect(self._on_load_error)
            self._worker.start()

    def _update_visibility(self):
        scanned = self._disk is not None and self._disk.scan_time is not None
        self.empty_state.setVisible(not scanned)
        self.stats_header.setVisible(scanned)
        self.summary_table.setVisible(scanned)
        if not scanned:
            self.summary_table.setRowCount(0)
            self.tree_widget.clear()
            self._switch_tab("概要")

    def _switch_tab(self, label: str):
        for l, btn in self.tab_buttons.items():
            btn.setChecked(l == label)
        self.summary_page.setVisible(label == "概要")
        self.tree_page.setVisible(label == "目录树")
        self.export_page.setVisible(label == "导出")

    # ===== 数据加载回调 =====
    def _on_data_loaded(self, disk, dirs, types, notable_files):
        root_dirs = [d for d in dirs if d.depth == 1]
        total_files = sum(d.file_count for d in dirs)
        total_size = sum(d.total_size for d in root_dirs)

        # 更新统计头部
        self.stat_root_dirs.layout().itemAt(0).widget().setText(str(len(root_dirs)))
        self.stat_total_files.layout().itemAt(0).widget().setText(f"{total_files:,}")
        self.stat_total_size.layout().itemAt(0).widget().setText(_fmt_size(total_size))

        # 填充概要表格
        self.summary_table.setRowCount(len(root_dirs))
        for i, d in enumerate(sorted(root_dirs, key=lambda x: x.total_size, reverse=True)):
            # 目录列：名称 + 路径
            dir_widget = QWidget()
            dir_lay = QVBoxLayout(dir_widget)
            dir_lay.setContentsMargins(4, 4, 4, 4)
            dir_lay.setSpacing(2)
            name_lbl = QLabel(f"📁 {d.name}")
            name_lbl.setStyleSheet("font-weight:600;color:#1f1f1f;font-size:13px;")
            dir_lay.addWidget(name_lbl)
            path_lbl = QLabel(d.path)
            path_lbl.setStyleSheet("font-size:11px;color:#8a837c;")
            dir_lay.addWidget(path_lbl)
            self.summary_table.setCellWidget(i, 0, dir_widget)

            self.summary_table.setItem(i, 1, QTableWidgetItem(_fmt_size(d.total_size)))
            self.summary_table.setItem(i, 2, QTableWidgetItem(str(d.file_count)))

            # 类型分布列：取前3类
            cat_widget = self._build_type_bar(types, d.id)
            self.summary_table.setCellWidget(i, 3, cat_widget)
            self.summary_table.setRowHeight(i, 60)

        # 填充目录树（只加载 depth=1）
        self.tree_widget.clear()
        for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
            display_name = f"📁 {d.name}"
            if getattr(d, "is_ignored", False):
                display_name += " 🚫"
            item = QTreeWidgetItem([display_name, _fmt_size(d.total_size), str(d.file_count)])
            item.setData(0, Qt.UserRole, d.id)
            if getattr(d, "is_ignored", False):
                item.setForeground(0, QColor("#9e9e9e"))
                item.setToolTip(0, "已忽略：仅统计总大小，未递归扫描子内容")
            else:
                # 添加占位子项用于展开
                placeholder = QTreeWidgetItem(["⏳ 加载中...", "", ""])
                placeholder.setData(0, Qt.UserRole, "__placeholder__")
                item.addChild(placeholder)
            self.tree_widget.addTopLevelItem(item)

        # 设置默认导出路径
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if self._disk:
            default_name = f"{self._disk.drive_letter.strip(':')}_report.md"
            self.export_path.setText(os.path.join(desktop, default_name))

    def _build_type_bar(self, types: dict, dir_id: int) -> QWidget:
        """构建类型分布进度条小部件。"""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)

        # 由于 types 是整盘分布而非单个目录分布，这里简化显示整盘的前3类
        sorted_types = sorted(types.items(), key=lambda x: x[1]["size"], reverse=True)[:3]
        total = sum(t[1]["size"] for t in sorted_types) if sorted_types else 1

        for cat, data in sorted_types:
            pct = data["size"] / total * 100 if total > 0 else 0
            color = TYPE_COLORS.get(cat, "#8a8580")
            pill = QLabel(f"{cat} {pct:.0f}%")
            pill.setStyleSheet(
                f"background:{color}33;color:#333333;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:600;"
            )
            lay.addWidget(pill)

        lay.addStretch()
        return w

    def _on_load_error(self, msg: str):
        logger.error("详情加载失败: %s", msg)

    # ===== 目录树交互 =====
    def _on_tree_search(self, text: str):
        text = text.lower().strip()
        for i in range(self.tree_widget.topLevelItemCount()):
            item = self.tree_widget.topLevelItem(i)
            visible = not text or text in item.text(0).lower()
            item.setHidden(not visible)

    def _on_tree_expand(self, item: QTreeWidgetItem):
        """懒加载子目录。"""
        if item.childCount() == 1 and item.child(0).data(0, Qt.UserRole) == "__placeholder__":
            item.removeChild(item.child(0))
            dir_id = item.data(0, Qt.UserRole)
            logger.info("展开目录 id=%s disk=%s", dir_id, self._disk.id if self._disk else None)
            if dir_id is not None and self._disk:
                try:
                    db = Database(str(DB_PATH))
                    dirs = db.get_disk_directories(self._disk.id)
                    db.close()
                    children = [d for d in dirs if d.parent_id == dir_id]
                    logger.info("找到 %d 个子目录 (parent_id=%s, 总目录数=%d)", len(children), dir_id, len(dirs))
                    for d in sorted(children, key=lambda x: x.total_size, reverse=True):
                        display_name = f"📁 {d.name}"
                        if getattr(d, "is_ignored", False):
                            display_name += " 🚫"
                        child = QTreeWidgetItem([display_name, _fmt_size(d.total_size), str(d.file_count)])
                        child.setData(0, Qt.UserRole, d.id)
                        if getattr(d, "is_ignored", False):
                            child.setForeground(0, QColor("#9e9e9e"))
                            child.setToolTip(0, "已忽略：仅统计总大小，未递归扫描子内容")
                        else:
                            # 如果有孙目录，添加占位
                            has_children = any(dd.parent_id == d.id for dd in dirs)
                            if has_children:
                                ph = QTreeWidgetItem(["⏳ 加载中...", "", ""])
                                ph.setData(0, Qt.UserRole, "__placeholder__")
                                child.addChild(ph)
                        item.addChild(child)
                except Exception as e:
                    logger.exception("懒加载失败: %s", e)

    # ===== 导出页交互 =====
    def _on_browse_export(self):
        path, _ = QFileDialog.getSaveFileName(self, "选择导出路径", self.export_path.text(),
                                               "Markdown (*.md);;HTML (*.html)")
        if path:
            self.export_path.setText(path)

    def _build_export_options(self) -> ExportOptions:
        """从导出页表单构建 ExportOptions。"""
        return ExportOptions(
            max_depth=self.export_depth.value(),
            large_file_threshold_mb=self.export_threshold.value(),
            include_notable_files=self.export_large.isChecked(),
            aggregate_small_dirs=self.export_aggregate.isChecked(),
        )

    def _export_md(self):
        if not self._disk:
            return
        path = self.export_path.text()
        if not path:
            return
        try:
            db = Database(str(DB_PATH))
            dirs = db.get_disk_directories(self._disk.id, max_depth=self.export_depth.value())
            notable_files = db.get_notable_files(self._disk.id, max_per_dir=5) if self.export_large.isChecked() else []
            db.close()
            options = self._build_export_options()
            text = export_markdown(self._disk, dirs, options, notable_files=notable_files)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            QMessageBox.information(self, "导出成功", f"报告已保存到:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))

    def _preview_html(self):
        if not self._disk or not self._disk.id:
            return
        try:
            import tempfile
            db = Database(str(DB_PATH))
            tmp = os.path.join(tempfile.gettempdir(), f"diskscan_preview_{self._disk.id}.html")
            options = self._build_export_options()
            export_html(self._disk.id, db, tmp, options=options)
            db.close()
            os.startfile(tmp)
        except Exception as e:
            QMessageBox.critical(self, "预览失败", str(e))

    def _on_empty_scan(self):
        if self._disk:
            from gui.scan_dialog import ScanDialog
            dlg = ScanDialog(self._disk.drive_letter, self)
            if dlg.exec():
                self.scan_requested.emit(self._disk.drive_letter, dlg.get_config())
