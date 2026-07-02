"""左侧磁盘列表面板 — 分组卡片 + 选中高亮 + 右键菜单"""

import logging
from datetime import datetime, timedelta
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea,
    QFrame, QSizePolicy, QProgressBar, QMenu,
)
from PySide6.QtGui import QAction

from diskscan.models import DiskInfo

logger = logging.getLogger("disk_list_panel")

GROUP_COLORS = {
    "Fixed": "#005fb8",
    "Removable": "#9d5d00",
}

# SVG 图标（固定硬盘 / 移动硬盘）
ICON_FIXED = """<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10c-1.1 0-2 .9-2 2v4c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2v-4c0-1.1-.9-2-2-2H4z"/><path d="M6 10V7a3 3 0 0 1 3-3h6a3 3 0 0 1 3 3v3"/></svg>"""
ICON_REMOVABLE = """<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="3" width="8" height="13" rx="2"/><path d="M12 16v3"/><path d="M9 19h6"/></svg>"""


def _fmt_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(size) < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


class DiskCard(QFrame):
    """单个磁盘卡片，含图标、进度条、扫描状态。"""

    clicked = Signal(str)          # drive_letter
    scan_requested = Signal(str)   # drive_letter
    export_requested = Signal(str) # drive_letter
    clear_requested = Signal(str)  # drive_letter
    open_explorer = Signal(str)    # drive_letter

    def __init__(self, disk: DiskInfo, parent=None):
        super().__init__(parent)
        self.disk = disk
        self._selected = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFrameShape(QFrame.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(128)
        self._init_ui()

    def _init_ui(self):
        main = QVBoxLayout(self)
        main.setContentsMargins(12, 10, 12, 10)
        main.setSpacing(6)

        # 第1行: 图标 + 在线状态 + 磁盘名
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        # 图标容器（带在线状态圆点）
        icon_container = QFrame()
        icon_container.setFixedSize(28, 28)
        icon_container.setStyleSheet("background:transparent;")
        icon_lay = QVBoxLayout(icon_container)
        icon_lay.setContentsMargins(0, 0, 0, 0)

        is_fixed = self.disk.drive_type == "Fixed"
        icon_svg = ICON_FIXED if is_fixed else ICON_REMOVABLE
        icon_color = GROUP_COLORS.get(self.disk.drive_type, "#5c5650")
        icon_label = QLabel()
        icon_label.setFixedSize(24, 24)
        icon_label.setStyleSheet(f"color:{icon_color};")
        # 用 QTextDocument 渲染 SVG 太复杂，这里用简单字符代替图标
        icon_label.setText("💾" if is_fixed else "🔌")
        icon_label.setStyleSheet(f"font-size:18px;color:{icon_color};")
        icon_lay.addWidget(icon_label)

        # 在线状态圆点（放在图标右下角）
        online_color = "#0f7b0f" if self.disk.is_online else "#9ca3af"
        online_dot = QLabel()
        online_dot.setFixedSize(8, 8)
        online_dot.setStyleSheet(
            f"background:{online_color};border-radius:4px;border:1px solid #fff;"
        )
        row1.addWidget(online_dot)
        row1.addWidget(icon_label)

        name_text = f"{self.disk.drive_letter} {self.disk.volume_label or '未命名'}"
        name_label = QLabel(name_text)
        name_label.setStyleSheet("font-size:14px;font-weight:600;color:#1f1f1f;")
        row1.addWidget(name_label, 1)
        main.addLayout(row1)

        # 第2行: 类型标签 + 序列号
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        type_color = GROUP_COLORS.get(self.disk.drive_type, "#5c5650")
        type_text = "固定" if self.disk.drive_type == "Fixed" else "移动"
        type_label = QLabel(type_text)
        type_label.setStyleSheet(
            f"background:{type_color};color:#fff;border-radius:4px;padding:2px 8px;font-size:11px;"
        )
        row2.addWidget(type_label)

        serial_label = QLabel(self.disk.volume_serial or "—")
        serial_label.setStyleSheet("font-size:11px;color:#8a837c;font-family:'JetBrains Mono',monospace;")
        row2.addWidget(serial_label)
        row2.addStretch()
        main.addLayout(row2)

        # 第3行: 容量进度条
        used_pct = (self.disk.used_size / self.disk.total_size * 100) if self.disk.total_size > 0 else 0
        bar = QProgressBar()
        bar.setFixedHeight(6)
        bar.setTextVisible(False)
        bar.setRange(0, 100)
        bar.setValue(int(used_pct))
        if used_pct > 85:
            bar_color = "#dc2626"
        elif used_pct > 70:
            bar_color = "#f59e0b"
        else:
            bar_color = type_color
        bar.setStyleSheet(
            f"QProgressBar{{border:none;border-radius:3px;background:#e5e5e5;}}"
            f"QProgressBar::chunk{{background:{bar_color};border-radius:3px;}}"
        )
        main.addWidget(bar)

        # 使用量文字
        usage = QHBoxLayout()
        usage_text = QLabel(f"{_fmt_size(self.disk.used_size)} / {_fmt_size(self.disk.total_size)}")
        usage_text.setStyleSheet("font-size:11px;color:#5c5650;")
        pct_text = QLabel(f"{used_pct:.0f}%")
        pct_text.setStyleSheet("font-size:11px;color:#5c5650;")
        usage.addWidget(usage_text)
        usage.addStretch()
        usage.addWidget(pct_text)
        main.addLayout(usage)

        # 第4行: 扫描状态 pill
        status_label = QLabel()
        status_label.setStyleSheet("font-size:11px;border-radius:10px;padding:2px 8px;")
        status_text, status_bg, status_color = self._scan_status(self.disk)
        status_label.setText(status_text)
        status_label.setStyleSheet(
            f"font-size:11px;border-radius:10px;padding:2px 8px;"
            f"background:{status_bg};color:{status_color};"
        )
        row4 = QHBoxLayout()
        row4.addWidget(status_label)
        row4.addStretch()
        main.addLayout(row4)

        self._update_style()

    def _scan_status(self, disk: DiskInfo) -> tuple[str, str, str]:
        """返回 (文字, 背景色, 文字色)"""
        if not disk.is_online:
            return "离线", "#f3f4f6", "#8a837c"
        if disk.scan_time is None:
            return "未扫描", "#f3f4f6", "#8a837c"
        # 计算时间差
        now = datetime.now()
        diff = now - disk.scan_time
        if diff < timedelta(hours=24):
            return f"已扫描 {disk.scan_time.strftime('%m/%d')}", "#dcfce7", "#0f7b0f"
        days = int(diff.total_seconds() // 86400)
        if days < 30:
            return f"{days}天前扫描", "#fef9c3", "#92400e"
        return "旧扫描", "#fef9c3", "#92400e"

    def mousePressEvent(self, event):
        self.clicked.emit(self.disk.drive_letter)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu{background:#ffffff;border:1px solid #d0d0d0;border-radius:6px;padding:6px 0;}"
            "QMenu::item{padding:8px 20px;color:#1f1f1f;font-size:13px;}"
            "QMenu::item:selected{background:#e3f2fd;color:#000;}"
            "QMenu::separator{height:1px;background:#e5e5e5;margin:6px 12px;}"
        )
        scan_act = QAction("扫描", self)
        scan_act.triggered.connect(lambda: self.scan_requested.emit(self.disk.drive_letter))
        if not self.disk.is_online:
            scan_act.setEnabled(False)
        menu.addAction(scan_act)

        export_act = QAction("导出", self)
        export_act.triggered.connect(lambda: self.export_requested.emit(self.disk.drive_letter))
        menu.addAction(export_act)

        clear_act = QAction("清除扫描数据", self)
        clear_act.triggered.connect(lambda: self.clear_requested.emit(self.disk.drive_letter))
        menu.addAction(clear_act)

        menu.addSeparator()
        open_act = QAction("在资源管理器中打开", self)
        open_act.triggered.connect(lambda: self.open_explorer.emit(self.disk.drive_letter))
        if not self.disk.is_online:
            open_act.setEnabled(False)
        menu.addAction(open_act)
        menu.exec(event.globalPos())

    def set_selected(self, selected: bool):
        self._selected = selected
        self._update_style()

    def _update_style(self):
        if self._selected:
            self.setStyleSheet(
                "DiskCard{background:#ffffff;border:2px solid #005fb8;border-radius:8px;}"
            )
        else:
            self.setStyleSheet(
                "DiskCard{background:#ffffff;border:1px solid #e5e5e5;border-radius:8px;}"
                "DiskCard:hover{background:#f5f5f5;border-color:#d0d0d0;}"
            )


class DiskListPanel(QWidget):
    """磁盘列表面板：分组标题 + 滚动卡片列表。"""

    disk_selected = Signal(str)
    scan_requested = Signal(str)
    export_requested = Signal(str)
    clear_requested = Signal(str)
    open_explorer = Signal(str)
    refresh_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: dict[str, DiskCard] = {}
        self._current_letter: str | None = None
        self._init_ui()

    def _init_ui(self):
        self.setFixedWidth(260)
        self.setStyleSheet("background:#f8f8f8;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 面板头部
        header = QWidget()
        header.setFixedHeight(44)
        header.setStyleSheet("background:#f8f8f8;border-bottom:1px solid #e5e5e5;")
        hlay = QHBoxLayout(header)
        hlay.setContentsMargins(12, 0, 12, 0)
        hlay.setSpacing(8)
        title = QLabel("磁盘列表")
        title.setStyleSheet("font-size:14px;font-weight:600;color:#1f1f1f;")
        hlay.addWidget(title)
        hlay.addStretch()
        refresh_btn = QLabel("🔄")
        refresh_btn.setStyleSheet("font-size:14px;cursor:pointer;")
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.mousePressEvent = lambda e: self.refresh_requested.emit()
        hlay.addWidget(refresh_btn)
        layout.addWidget(header)

        # 滚动区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{border:none;background:transparent;}")

        self.container = QWidget()
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(12, 12, 12, 12)
        self.container_layout.setSpacing(10)
        self.container_layout.addStretch()

        scroll.setWidget(self.container)
        layout.addWidget(scroll)

    def show_loading(self, text: str = "正在加载..."):
        """显示加载提示（在 set_disks 之前调用）。"""
        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cards.clear()

        label = QLabel(text)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet("color:#999;font-size:13px;padding:40px 0;")
        self.container_layout.addWidget(label)
        self.container_layout.addStretch()

    def set_disks(self, disks: list[DiskInfo]):
        logger.info("刷新磁盘列表: %d 个磁盘", len(disks))
        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cards.clear()

        groups: dict[str, list[DiskInfo]] = {}
        for d in disks:
            groups.setdefault(d.drive_type, []).append(d)

        for group_name in ["Fixed", "Removable"]:
            if group_name not in groups:
                continue
            title_row = QHBoxLayout()
            title_row.setSpacing(6)
            dot_color = GROUP_COLORS.get(group_name, "#5c5650")
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{dot_color};font-size:10px;")
            title_row.addWidget(dot)
            title_label = QLabel(f"{'固定硬盘' if group_name == 'Fixed' else '移动硬盘'} ({len(groups[group_name])})")
            title_label.setStyleSheet("font-size:12px;font-weight:700;color:#5c5650;")
            title_row.addWidget(title_label)
            title_row.addStretch()
            self.container_layout.addLayout(title_row)

            for disk in groups[group_name]:
                if not disk.is_online:
                    continue
                card = DiskCard(disk)
                card.clicked.connect(self._on_card_clicked)
                card.scan_requested.connect(self.scan_requested.emit)
                card.export_requested.connect(self.export_requested.emit)
                card.clear_requested.connect(self.clear_requested.emit)
                card.open_explorer.connect(self.open_explorer.emit)
                self._cards[disk.drive_letter] = card
                self.container_layout.addWidget(card)

        # 离线硬盘组
        offline_disks = [d for d in disks if not d.is_online]
        if offline_disks:
            title_row = QHBoxLayout()
            title_row.setSpacing(6)
            dot = QLabel("●")
            dot.setStyleSheet("color:#9ca3af;font-size:10px;")
            title_row.addWidget(dot)
            title_label = QLabel(f"离线硬盘 ({len(offline_disks)})")
            title_label.setStyleSheet("font-size:12px;font-weight:700;color:#8a837c;")
            title_row.addWidget(title_label)
            title_row.addStretch()
            self.container_layout.addLayout(title_row)

            for disk in offline_disks:
                card = DiskCard(disk)
                card.clicked.connect(self._on_card_clicked)
                card.scan_requested.connect(self.scan_requested.emit)
                card.export_requested.connect(self.export_requested.emit)
                card.clear_requested.connect(self.clear_requested.emit)
                card.open_explorer.connect(self.open_explorer.emit)
                self._cards[disk.drive_letter] = card
                self.container_layout.addWidget(card)

        self.container_layout.addStretch()
        if self._current_letter and self._current_letter in self._cards:
            self._cards[self._current_letter].set_selected(True)

    def select_disk(self, drive_letter: str):
        self._on_card_clicked(drive_letter)

    def _on_card_clicked(self, drive_letter: str):
        if self._current_letter and self._current_letter in self._cards:
            self._cards[self._current_letter].set_selected(False)
        self._current_letter = drive_letter
        if drive_letter in self._cards:
            self._cards[drive_letter].set_selected(True)
        self.disk_selected.emit(drive_letter)
