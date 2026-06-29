"""路径管理 — 数据库目录、日志目录、数据目录

在 PyInstaller 打包后，数据目录相对于 exe 文件所在位置。
"""

import os
import sys

if getattr(sys, "frozen", False):
    # PyInstaller 打包后，以 exe 所在目录为根
    _PROJECT_ROOT = os.path.dirname(sys.executable)
else:
    # 开发模式下，以项目根目录为根
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(_PROJECT_ROOT, "data")
DB_DIR = DATA_DIR
LOGS_DIR = os.path.join(DATA_DIR, "logs")
DB_PATH = os.path.join(DB_DIR, "diskscan.db")