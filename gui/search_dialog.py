"""搜索弹窗 — 跨磁盘搜索已扫描的数据库"""

import logging
import os
import tempfile
from html import escape as _escape

from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QApplication,
)

from diskscan.database import Database

logger = logging.getLogger("search_dialog")

MB = 1024 * 1024
GB = 1024 * 1024 * 1024


class SearchWorker(QThread):
    """后台搜索线程。"""
    results_ready = Signal(list)
    error = Signal(str)

    def __init__(self, keyword: str, db_path: str, parent=None):
        super().__init__(parent)
        self.keyword = keyword
        self.db_path = db_path

    def run(self):
        try:
            db = Database(self.db_path)
            try:
                results = db.search(self.keyword, limit=100)
                self.results_ready.emit(results)
            finally:
                db.close()
        except Exception as e:
            logger.exception("搜索异常")
            self.error.emit(str(e))


class SearchExportWorker(QThread):
    finished = Signal(str)  # 返回临时文件路径
    error = Signal(str)

    def __init__(self, db_path: str, keyword: str, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.keyword = keyword

    def run(self):
        try:
            db = Database(self.db_path)
            try:
                results = db.search(self.keyword, limit=1000)
                html_path = self._build_html(results)
                self.finished.emit(html_path)
            finally:
                db.close()
        except Exception as e:
            logger.exception("搜索导出异常")
            self.error.emit(str(e))

    def _build_html(self, results: list[dict]) -> str:
        rows = []
        for idx, r in enumerate(results, 1):
            size_str = self._fmt_size(r.get("size", 0))
            rows.append(
                f"<tr>"
                f"<td>{idx}</td>"
                f"<td>{_escape(str(r.get('volume_label', '')))}</td>"
                f"<td>{_escape(str(r.get('drive_letter', '')))}</td>"
                f"<td>{_escape(str(r.get('dir_path', '')))}</td>"
                f"<td>{_escape(str(r.get('filename', '')))}</td>"
                f"<td style='text-align:right;white-space:nowrap;'>{size_str}</td>"
                f"</tr>"
            )
        html = (
            "<!DOCTYPE html><html><head>"
            '<meta charset="utf-8">'
            f"<title>搜索结果 — {_escape(self.keyword)}</title>"
            "<style>"
            "body{font-family:system-ui,-apple-system,sans-serif;margin:24px;background:#f5f6fa;color:#333;}"
            "h1{font-size:20px;margin-bottom:16px;}"
            "table{width:100%;border-collapse:collapse;background:#fff;border-radius:8px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,.06);}"
            "th{background:#f0f4f8;color:#555;font-size:13px;font-weight:600;padding:12px;text-align:left;border-bottom:1px solid #e2e8f0;}"
            "td{padding:10px 12px;font-size:13px;border-bottom:1px solid #f1f5f9;}"
            "tr:hover{background:#f8fafc;}"
            "td:nth-child(4){color:#666;font-size:12px;}"
            ".meta{color:#888;font-size:13px;margin-bottom:12px;}"
            "</style></head><body>"
            f"<h1>🔍 搜索结果：{_escape(self.keyword)}</h1>"
            f"<div class='meta'>共找到 {len(results)} 条结果（最多展示 1000 条）</div>"
            "<table><thead><tr>"
            "<th style='width:40px;'>#</th>"
            "<th>卷标</th><th>盘符</th><th>路径</th><th>文件名</th><th style='text-align:right;'>大小</th>"
            "</tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></body></html>"
        )
        fd, path = tempfile.mkstemp(suffix=".html", prefix="search_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(html)
        return path

    @staticmethod
    def _fmt_size(size: int) -> str:
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if abs(size) < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} PB"


class SearchDialog(QDialog):
    """搜索弹窗：输入关键词，点击搜索，结果展示在可拖拽复制的表格中。"""

    def __init__(self, db_path: str, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.setWindowTitle("跨磁盘搜索")
        self.setMinimumSize(800, 500)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # 搜索输入区
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入关键词搜索已扫描的目录或文件...")
        self.search_edit.setStyleSheet(
            "QLineEdit{border:1px solid #d0d0d0;border-radius:6px;padding:6px 10px;font-size:13px;}"
            "QLineEdit:focus{border-color:#005fb8;}"
        )
        self.search_edit.returnPressed.connect(self._do_search)
        search_row.addWidget(self.search_edit, 1)

        self.btn_search = QPushButton("搜索")
        self.btn_search.setFixedHeight(32)
        self.btn_search.setStyleSheet(
            "QPushButton{background:#005fb8;color:#fff;border:none;border-radius:6px;padding:0 18px;font-size:13px;}"
            "QPushButton:hover{background:#004a8f;}"
        )
        self.btn_search.clicked.connect(self._do_search)
        search_row.addWidget(self.btn_search)

        self.btn_preview = QPushButton("预览导出")
        self.btn_preview.setFixedHeight(32)
        self.btn_preview.setStyleSheet(
            "QPushButton{background:#28a745;color:#fff;border:none;border-radius:6px;padding:0 18px;font-size:13px;}"
            "QPushButton:hover{background:#218838;}"
        )
        self.btn_preview.clicked.connect(self._do_export_preview)
        self.btn_preview.setEnabled(False)
        search_row.addWidget(self.btn_preview)
        layout.addLayout(search_row)

        # 结果提示
        self.result_label = QLabel("输入关键词后点击搜索")
        self.result_label.setStyleSheet("font-size:13px;color:#5c5650;")
        layout.addWidget(self.result_label)

        # 结果表格
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["卷标", "盘符", "路径", "文件名", "大小"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setDragEnabled(True)           # 支持拖拽
        self.table.setDragDropMode(QTableWidget.DragOnly)
        self.table.setStyleSheet(
            "QTableWidget{border:1px solid #e5e5e5;border-radius:6px;font-size:13px;}"
            "QHeaderView::section{background:#f5f5f5;padding:8px;font-weight:600;border:1px solid #e5e5e5;}"
        )
        layout.addWidget(self.table)

        # 关闭按钮
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.setFixedHeight(32)
        close_btn.setStyleSheet(
            "QPushButton{background:#f0f0f0;border:1px solid #d0d0d0;border-radius:6px;padding:0 18px;font-size:13px;}"
        )
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._worker: SearchWorker | None = None
        self._export_worker: SearchExportWorker | None = None
        self._last_keyword: str = ""

    def _do_search(self):
        keyword = self.search_edit.text().strip()
        if not keyword:
            return
        self._last_keyword = keyword

        self.result_label.setText(f"搜索 '{keyword}' 中...")
        self.table.setRowCount(0)
        self.btn_search.setEnabled(False)
        self.btn_preview.setEnabled(False)

        self._worker = SearchWorker(keyword, self.db_path, self)
        self._worker.results_ready.connect(self._on_results)
        self._worker.error.connect(self._on_error)
        self._worker.finished.connect(lambda: self.btn_search.setEnabled(True))
        self._worker.start()

    def _do_export_preview(self):
        keyword = self.search_edit.text().strip() or self._last_keyword
        if not keyword:
            return

        self.result_label.setText(f"正在生成预览: '{keyword}' ...")
        self.btn_preview.setEnabled(False)

        self._export_worker = SearchExportWorker(self.db_path, keyword, self)
        self._export_worker.finished.connect(self._on_export_finished)
        self._export_worker.error.connect(self._on_export_error)
        self._export_worker.finished.connect(lambda: self.btn_preview.setEnabled(True))
        self._export_worker.error.connect(lambda: self.btn_preview.setEnabled(True))
        self._export_worker.start()

    def _on_results(self, results: list):
        self.result_label.setText(f"找到 {len(results)} 个结果")
        self.table.setRowCount(len(results))
        for i, r in enumerate(results):
            self.table.setItem(i, 0, QTableWidgetItem(r.get("volume_label", "")))
            self.table.setItem(i, 1, QTableWidgetItem(r.get("drive_letter", "")))
            self.table.setItem(i, 2, QTableWidgetItem(r.get("dir_path", "")))
            self.table.setItem(i, 3, QTableWidgetItem(r.get("filename", "")))
            size = r.get("size", 0)
            self.table.setItem(i, 4, QTableWidgetItem(self._fmt_size(size)))
        self.btn_preview.setEnabled(True)

    def _on_error(self, msg: str):
        self.result_label.setText(f"搜索失败: {msg}")
        QMessageBox.critical(self, "搜索错误", msg)

    def _on_export_finished(self, path: str):
        self.result_label.setText(f"预览已生成，正在打开浏览器...")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _on_export_error(self, msg: str):
        self.result_label.setText(f"预览导出失败: {msg}")
        QMessageBox.critical(self, "导出错误", msg)

    @staticmethod
    def _fmt_size(size: int) -> str:
        for unit in ["B", "KB", "MB", "GB", "TB"]:
            if abs(size) < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} PB"
