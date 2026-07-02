"""DiskScan 主入口"""

import os
import sys
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from gui.main_window import MainWindow


def _get_icon_path() -> str:
    """获取图标路径，兼容开发环境和 PyInstaller 打包环境。"""
    if getattr(sys, "frozen", False):
        # PyInstaller 打包后：图标在 exe 同级目录
        return os.path.join(os.path.dirname(sys.executable), "diskscan.ico")
    # 开发环境
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "assets", "icon", "diskscan.ico",
    )


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # 设置应用程序图标（任务栏 + 窗口标题栏）
    icon_path = _get_icon_path()
    if os.path.exists(icon_path):
        icon = QIcon(icon_path)
        app.setWindowIcon(icon)
    else:
        print(f"[WARN] 图标文件未找到: {icon_path}")

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
