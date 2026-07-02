#!/usr/bin/env python
"""DiskScan 编译打包脚本

用法:
    python build_release.py

流程:
    1. 读取 version.txt 获取版本号
    2. 用 PyInstaller 编译为单文件 exe
    3. 创建 release/{version}/ 目录
    4. 初始化空数据库 + 默认配置 + logs 目录
    5. 复制 exe 到发布目录
    6. 清理构建产物
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
VERSION_FILE = os.path.join(PROJECT_ROOT, "version.txt")
RELEASE_BASE = os.path.join(PROJECT_ROOT, "release")
SPEC_FILE = os.path.join(PROJECT_ROOT, "DiskScan.spec")
ICON_FILE = os.path.join(PROJECT_ROOT, "assets", "icon", "diskscan.ico")


def read_version() -> str:
    """从 version.txt 读取版本号。"""
    if not os.path.exists(VERSION_FILE):
        print(f"[ERROR] 版本文件不存在: {VERSION_FILE}")
        print("请先创建 version.txt，内容格式: VERSION=1.0")
        sys.exit(1)
    with open(VERSION_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("VERSION="):
                return line.split("=", 1)[1].strip()
    print("[ERROR] version.txt 中未找到 VERSION= 行")
    sys.exit(1)


def build_exe() -> str:
    """用 PyInstaller 编译为单文件 exe，返回 exe 路径。"""
    print("=" * 60)
    print("  [1/3] 编译 exe ...")
    print("=" * 60)

    # 清理旧的构建产物
    for p in ["build", "DiskScan.spec"]:
        path = os.path.join(PROJECT_ROOT, p)
        if os.path.exists(path):
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)

    # 在项目根目录下运行 PyInstaller
    # --add-data: 将图标文件打包到输出目录，供运行时读取
    icon_dest = "diskscan.ico"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onedir",          # 目录模式：启动快，无需解压
        "--noconsole",
        "--name", "DiskScan",
        "--icon", ICON_FILE,
        "--add-data", f"{ICON_FILE}{os.pathsep}{icon_dest}",
        "--distpath", os.path.join(PROJECT_ROOT, "release", "_build"),
        "--workpath", os.path.join(PROJECT_ROOT, "build"),
        "--specpath", PROJECT_ROOT,
        "--collect-all", "PySide6",
        os.path.join(PROJECT_ROOT, "main.py"),
    ]

    result = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        print("[ERROR] PyInstaller 编译失败:")
        print(result.stderr[-2000:])
        sys.exit(1)

    exe_dir = os.path.join(PROJECT_ROOT, "release", "_build", "DiskScan")
    exe_path = os.path.join(exe_dir, "DiskScan.exe")
    if not os.path.exists(exe_path):
        print("[ERROR] 编译后未找到 DiskScan.exe")
        sys.exit(1)

    print(f"  [OK] 编译成功: {exe_path}")
    return exe_dir


def init_empty_database(db_path: str):
    """创建空数据库（仅表结构，无数据）。"""
    import sqlite3
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    schema = """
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
        PRAGMA journal_mode=WAL;
        PRAGMA busy_timeout=60000;
    """

    conn = sqlite3.connect(db_path)
    conn.executescript(schema)
    conn.commit()
    conn.close()
    print(f"  [OK] 空数据库已创建: {db_path}")


def init_default_config(config_path: str):
    """创建默认的 scan_ignore.json 配置。"""
    os.makedirs(os.path.dirname(config_path), exist_ok=True)

    default_names = {
        "node_modules", ".pnpm-store", ".yarn", ".yarn-cache", ".npm",
        ".m2", ".gradle", "build", "target",
        "__pycache__", ".venv", "venv", ".tox", ".pytest_cache", ".mypy_cache",
        ".git", ".svn", ".hg",
        ".idea", ".vscode", ".vs",
        ".cache", ".next", ".nuxt", ".parcel-cache", ".turbo",
        "dist", "out", "Debug", "Release",
    }

    config = {
        "version": 1,
        "rules": [
            {"name": name, "description": ""}
            for name in sorted(default_names)
        ],
    }

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    print(f"  [OK] 默认配置已创建: {config_path}")


def publish_release(exe_dir: str, version: str):
    """组织发布目录结构。"""
    print("=" * 60)
    print(f"  [2/3] 组织 release/v{version} 目录 ...")
    print("=" * 60)

    release_dir = os.path.join(RELEASE_BASE, f"v{version}")
    data_dir = os.path.join(release_dir, "data")
    logs_dir = os.path.join(data_dir, "logs")

    # 清除旧发布目录
    if os.path.exists(release_dir):
        shutil.rmtree(release_dir)

    # 创建目录结构
    os.makedirs(logs_dir, exist_ok=True)

    # 复制整个编译目录（onedir 模式：exe + 所有依赖）
    for item in os.listdir(exe_dir):
        src = os.path.join(exe_dir, item)
        dst = os.path.join(release_dir, item)
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    print(f"  [OK] 复制编译产物到: {release_dir}")

    # 确保图标文件在 exe 同级目录（运行时窗口图标读取用）
    icon_in_release = os.path.join(release_dir, "diskscan.ico")
    if not os.path.exists(icon_in_release):
        shutil.copy2(ICON_FILE, icon_in_release)
        print(f"  [OK] 复制图标到: {icon_in_release}")

    # 初始化空数据库
    init_empty_database(os.path.join(data_dir, "diskscan.db"))

    # 初始化默认配置
    init_default_config(os.path.join(data_dir, "scan_ignore.json"))

    # 在 data/logs 目录下放个占位文件
    placeholder = os.path.join(logs_dir, ".gitkeep")
    with open(placeholder, "w") as f:
        f.write("")

    print(f"\n  [OK] 发布目录已就绪:")
    print(f"       {release_dir}")
    print(f"       ├── DiskScan.exe")
    print(f"       ├── ... (依赖文件)")
    print(f"       └── data/")
    print(f"           ├── diskscan.db")
    print(f"           ├── scan_ignore.json")
    print(f"           └── logs/")

    return release_dir


def cleanup():
    """清理构建中间产物。"""
    print("=" * 60)
    print("  [3/3] 清理构建产物 ...")
    print("=" * 60)

    for p in ["build", os.path.join("release", "_build")]:
        path = os.path.join(PROJECT_ROOT, p)
        if os.path.exists(path):
            shutil.rmtree(path)
            print(f"  [OK] 清理: {p}")

    spec = os.path.join(PROJECT_ROOT, "DiskScan.spec")
    if os.path.exists(spec):
        os.remove(spec)
        print(f"  [OK] 清理: DiskScan.spec")

    print("")


def main():
    version = read_version()
    print(f"\nDiskScan 编译打包脚本 — 版本 {version}\n")

    exe_path = build_exe()
    publish_release(exe_path, version)
    cleanup()

    print("=" * 60)
    print(f"  ✅ 打包完成: release/v{version}/")
    print(f"     可直接复制该目录到任何位置运行 DiskScan.exe")
    print("=" * 60)


if __name__ == "__main__":
    main()