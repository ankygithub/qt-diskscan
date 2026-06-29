"""扫描配置对话框"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox,
    QCheckBox, QPushButton, QDialogButtonBox, QFormLayout,
)


class ScanDialog(QDialog):
    """弹出对话框，收集扫描参数。"""

    def __init__(self, drive_letter: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"扫描 {drive_letter}")
        self.setMinimumWidth(320)
        self.drive_letter = drive_letter

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        # 说明文字
        if drive_letter.startswith("["):
            info = QLabel(f"<b>{drive_letter}</b>，请配置扫描选项：")
        else:
            info = QLabel(f"即将扫描磁盘 <b>{drive_letter}</b>，请配置扫描选项：")
        info.setWordWrap(True)
        layout.addWidget(info)

        # 表单
        form = QFormLayout()
        form.setSpacing(12)

        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(1, 20)
        self.depth_spin.setValue(5)
        self.depth_spin.setSuffix(" 层")
        form.addRow("扫描深度：", self.depth_spin)

        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(1, 1000)
        self.threshold_spin.setValue(50)
        self.threshold_spin.setSuffix(" MB")
        form.addRow("大文件阈值：", self.threshold_spin)

        self.skip_check = QCheckBox("跳过系统目录（$RECYCLE.BIN 等）")
        self.skip_check.setChecked(True)
        form.addRow(self.skip_check)

        layout.addLayout(form)
        layout.addStretch()

        # 按钮
        btns = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_config(self) -> dict:
        """返回用户选择的配置。"""
        return {
            "max_depth": self.depth_spin.value(),
            "large_file_threshold_mb": self.threshold_spin.value(),
            "skip_system_dirs": self.skip_check.isChecked(),
        }
