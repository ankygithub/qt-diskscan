# DiskScan — 磁盘空间分析工具

DiskScan 是一个 Windows 桌面工具，用于扫描和分析磁盘空间使用情况。支持多磁盘管理、目录树浏览、文件搜索、类型分布统计，以及 HTML/Markdown 报告导出。

## 功能

- **磁盘管理** — 自动检测在线磁盘，区分固定硬盘和移动硬盘；拔掉的硬盘自动归入离线组，已扫描数据仍可查看
- **目录扫描** — 递归扫描目录结构，统计每个目录的总大小、文件数、子目录数
- **文件类型分布** — 按文件后缀分类统计（文档、图片、视频、音频、压缩包等），以标签块可视化展示
- **可配置忽略规则** — 自动跳过 `node_modules`、`.git`、`__pycache__` 等开发依赖目录，仅黑盒统计总大小，不递归展开
- **多磁盘排队扫描** — 批量扫描或全部重新扫描，队列串行执行，实时进度反馈
- **跨磁盘搜索** — 按文件名模糊搜索所有已扫描磁盘，可预览导出为 HTML 表格
- **HTML / Markdown 报告** — 按目录层级生成结构化报告，支持快速导航跳转
- **离线数据可读** — 移动硬盘拔掉后，已扫描的数据不受影响，仍可查看和导出

## 快速上手

### 下载发布版

从 [Releases](../../releases) 下载最新版本，解压后直接运行 `DiskScan.exe`。

首次启动会自动在 `data/` 目录下创建空数据库和默认忽略规则配置文件。

### 从源码运行

```bash
# 克隆仓库
git clone https://github.com/yourname/tui-diskscan.git
cd tui-diskscan

# 安装依赖
pip install PySide6

# 运行
python main.py
```

### 运行测试

```bash
python -m pytest tests/ -v
```

## 项目结构

```
tui-diskscan/
├── main.py                      # 程序入口
├── version.txt                  # 版本号
├── build_release.py             # 编译打包脚本
├── diskscan/
│   ├── database.py              # SQLite 数据库层
│   ├── scanner.py               # 扫描引擎
│   ├── exporter.py              # HTML/Markdown 报告导出
│   ├── ignore_config.py         # 忽略规则配置
│   ├── disk_info.py             # 磁盘信息获取
│   ├── file_categories.py       # 文件分类逻辑
│   ├── models.py                # 数据模型
│   └── paths.py                 # 路径管理
├── gui/
│   ├── main_window.py           # 主窗口
│   ├── disk_list_panel.py       # 磁盘列表面板
│   ├── detail_panel.py          # 磁盘详情面板
│   ├── scan_queue.py            # 扫描队列
│   ├── scan_dialog.py           # 扫描配置弹窗
│   ├── search_dialog.py         # 搜索弹窗
│   └── scan_worker.py           # 扫描后台线程
├── tests/                       # 测试
├── data/                        # 运行时数据目录
│   ├── diskscan.db              # SQLite 数据库
│   ├── scan_ignore.json         # 忽略规则配置
│   └── logs/                    # 日志
└── release/                     # 发布版本输出目录
```

## 生成 Release

### 前置条件

- Windows 10+
- Python 3.12+
- PySide6
- PyInstaller

### 打包命令

```bash
# 1. 修改版本号（可选）
echo VERSION=1.0 > version.txt

# 2. 运行打包脚本
python build_release.py
```

脚本会依次：
1. 用 PyInstaller 编译为单文件 exe
2. 创建 `release/v{版本号}/` 目录
3. 初始化空 SQLite 数据库
4. 生成默认忽略规则配置
5. 复制 exe 到发布目录
6. 清理构建中间产物

打包完成后，`release/v1.0/` 目录可直接复制到任意位置运行。

### 忽略规则配置

`data/scan_ignore.json` 控制扫描时跳过哪些目录（不递归展开，仅黑盒统计总大小）。默认包含 30+ 条规则：

- JS：`node_modules`、`.pnpm-store`、`.yarn`、`.npm`
- Java：`.m2`、`.gradle`、`build`、`target`
- Python：`__pycache__`、`.venv`、`venv`、`.tox`
- 版本控制：`.git`、`.svn`、`.hg`
- IDE：`.idea`、`.vscode`、`.vs`
- 缓存/构建：`.cache`、`.next`、`dist`、`Debug`、`Release`

可自行编辑增减规则，程序启动时自动读取。

## 技术栈

- **Python 3.13** — 开发语言
- **PySide6** — Qt GUI 框架
- **SQLite** — 嵌入式数据库
- **PyInstaller** — 打包为独立 exe
- **pytest** — 测试框架

## License

MIT