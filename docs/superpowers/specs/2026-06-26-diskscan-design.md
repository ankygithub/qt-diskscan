# DiskScan 磁盘扫描工具 — 设计文档

> 日期：2026-06-26 | 状态：**已实现**

## 1. 项目概述

Windows 桌面工具，用于扫描磁盘目录结构，存储到 SQLite 本地数据库，并支持导出 Markdown 格式的磁盘结构报告。

### 核心目的

1. **空间占用**：知道磁盘上什么占空间
2. **内容概览**：知道磁盘上存了什么重要内容

### 关键特性

- 扫描指定磁盘，生成目录概要（目录名 + 占用空间 + 类型分布）
- 自适应展示：大文件展示明细，小文件按类型聚合
- SQLite 本地存储，替换式数据管理（同硬盘新扫描替换旧数据）
- Markdown 导出：概要表格 + 锚点链接到详细章节
- 硬盘识别：卷标 + 卷序列号，区分固定硬盘/移动硬盘（含 WMI 硬件总线识别）
- 便携式部署：exe + data/ 目录可复制到任意位置运行
- 日志系统：按日期滚动的文件日志（`data/logs/diskscan_YYYYMMDD.log`）

## 2. 技术选型

| 项 | 选择 | 理由 |
|---|---|---|
| 语言 | Python 3.10+ | 生态丰富，开发效率高 |
| GUI 框架 | PySide6 (Qt6) | 原生外观，信号槽机制适合后台任务 |
| 数据库 | SQLite3 (内置) | 零配置，单文件，适合桌面工具 |
| 打包 | PyInstaller | 成熟的 Python → exe 打包方案 |
| 磁盘类型识别 | Windows API + WMI PowerShell | GetDriveType + Win32_DiskDrive/LogicalDiskToPartition |

## 3. 项目结构

```
tui-diskscan/
├── main.py                  # 入口
├── requirements.txt         # 依赖
├── build.spec               # PyInstaller 打包配置
├── diskscan/
│   ├── __init__.py
│   ├── logger.py           # 日志管理（data/logs/ 按日期滚动）
│   ├── scanner.py           # 扫描引擎（纯 Python 逻辑，无 GUI 依赖）
│   ├── database.py          # SQLite 数据层（建表/CRUD/导出查询）
│   ├── exporter.py          # Markdown 导出器
│   ├── disk_info.py         # 硬盘识别（卷标/序列号/类型/WMI总线识别）
│   ├── file_categories.py   # 文件类型分类定义
│   ├── models.py             # 数据模型（dataclass）
│   └── paths.py              # 路径管理（数据库目录、资源目录）
├── gui/
│   ├── __init__.py
│   ├── main_window.py       # 主窗口
│   ├── disk_list_panel.py   # 左侧硬盘列表面板（QScrollArea + QVBoxLayout 分组卡片）
│   ├── detail_panel.py      # 右侧详情面板（概要/目录树/导出三个标签页）
│   ├── scan_dialog.py       # 扫描配置对话框
│   ├── scan_worker.py       # QThread 扫描工作线程（调用 diskscan.scanner）
└── resources/               # 图标等资源（打包时纳入）
```

### 路径管理（paths.py）

- **开发模式**：数据库在项目 `./data/` 目录
- **exe 模式**：数据库在 exe 所在目录的 `data/` 子目录
- 发布目录结构：
  ```
  任意目录/
  ├── diskscan.exe
  ├── data/
  │   ├── diskscan.db
  │   └── logs/
  │       └── diskscan_YYYYMMDD.log
  └── (PyInstaller 运行时文件)
  ```

## 4. 数据库设计

### 4.1 disks 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| volume_label | TEXT | NOT NULL | 卷标名 |
| volume_serial | TEXT | UNIQUE | 卷序列号（主标识，可能为空） |
| drive_letter | TEXT | NOT NULL | 盘符（如 "D:"） |
| drive_type | TEXT | NOT NULL | Fixed / Removable（由 WMI 实时更新） |
| total_size | INTEGER | NOT NULL | 总大小（字节） |
| used_size | INTEGER | NOT NULL | 已用大小（字节） |
| scan_time | DATETIME | NULLABLE | 扫描时间（NULL=未扫描） |

### 4.2 directories 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| disk_id | INTEGER | FK → disks.id | 关联硬盘 |
| parent_id | INTEGER | FK → directories.id, NULLABLE | 父目录 id（NULL=根级） |
| name | TEXT | NOT NULL | 目录名 |
| path | TEXT | NOT NULL | 完整路径 |
| depth | INTEGER | NOT NULL | 目录深度（0=根，1=根的子目录） |
| total_size | INTEGER | NOT NULL | 目录总大小（字节） |
| file_count | INTEGER | NOT NULL | 直接子文件数 |
| dir_count | INTEGER | NOT NULL | 直接子目录数 |

### 4.3 file_categories 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| dir_id | INTEGER | FK → directories.id | 关联目录 |
| category | TEXT | NOT NULL | 分类名（视频/图片/文档等） |
| total_size | INTEGER | NOT NULL | 该分类总大小（字节） |
| file_count | INTEGER | NOT NULL | 该分类文件数 |

### 4.4 large_files 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| dir_id | INTEGER | FK → directories.id | 关联目录 |
| filename | TEXT | NOT NULL | 文件名 |
| path | TEXT | NOT NULL | 完整路径 |
| size | INTEGER | NOT NULL | 文件大小（字节） |
| category | TEXT | NOT NULL | 文件分类 |

### 4.5 索引

- `disks.volume_serial` — 唯一索引，硬盘去重
- `directories.disk_id` — 按硬盘查询目录
- `directories.parent_id` — 查询子目录
- `file_categories.dir_id` — 查询目录类型分布
- `large_files.dir_id` — 查询目录下大文件

### 4.6 数据管理策略

**替换式**：对同一块硬盘（volume_serial 相同）多次扫描时，删除旧目录数据后写入新数据，保留 disks 记录。数据库中每块硬盘只保留最近一次扫描结果。

**清空策略**：清空扫描时，分批（每批 1000 条）DELETE directories，按 rowid 子查询实现（SQLite 不支持 DELETE LIMIT），每批 commit 避免长时间锁表。删除后重置 `scan_time = NULL`，表示未扫描。

### 4.7 SQLite 配置

```python
conn = sqlite3.connect(str(db_path), timeout=60)
conn.execute("PRAGMA journal_mode=WAL")       # WAL 模式提升并发性能
conn.execute("PRAGMA busy_timeout=60000")     # 60s 超时，避免 database is locked
conn.execute("PRAGMA foreign_keys=ON")        # 启用外键约束
```

**跨线程约束**：每个线程必须创建独立的数据库连接，不得跨线程共享连接。

## 5. GUI 设计

### 5.1 主窗口布局

```
┌─────────────────────────────────────────────────────────────┐
│  菜单栏：[扫描] [导出] [设置] [帮助]                          │
├──────────────────┬──────────────────────────────────────────┤
│  磁盘列表         │  详情区域                                 │
│                  │                                          │
│  [●] C: SYSTEM   │  ┌────────────────────────────────────┐ │
│    固定硬盘        │  │ [概要] [目录树] [导出]               │ │
│    ████████░░ 80% │  ├────────────────────────────────────┤ │
│    240GB / 300GB  │  │                                    │ │
│    ✓ 已扫描 06/25 │  │  概要标签页：                         │ │
│                  │  │  未扫描磁盘显示「尚未扫描」提示卡片    │ │
│  [●] K: 移速1TB   │  │                                    │ │
│    移动硬盘        │  │  目录树标签页：                       │ │
│    ██████████░ 100%│  │  可展开/收起的树形视图               │ │
│    931GB / 931GB  │  │                                    │ │
│    ✓ 已扫描 06/24 │  │  导出标签页：                        │ │
│                  │  │  导出配置 + 预览 + 导出按钮            │ │
│  [●] I: 2022-4T   │  │                                    │ │
│    移动硬盘        │  └────────────────────────────────────┘ │
│    未扫描          │                                          │
├──────────────────┴──────────────────────────────────────────┤
│  状态栏：就绪 / 扫描中 K:\照片 (45%)  [取消]  ████████░░ 45%  │
└─────────────────────────────────────────────────────────────┘
```

### 5.2 核心交互流程

1. **扫描（右键弹窗）**：右键点击硬盘 → 弹出扫描配置对话框（盘符预填，深度默认3层）→ 开始扫描 → 状态栏显示进度 → 完成
2. **浏览**：点击左侧硬盘 → 右侧显示概要/树形；未扫描显示「尚未扫描」提示卡片
3. **导出**：菜单→导出 → 配置导出选项（深度、包含大文件明细等）→ 生成 Markdown → 保存文件
4. **清空**：右键硬盘 → 清空扫描结果 → 确认对话框 → 分批删除数据

### 5.3 磁盘列表面板

使用 `QScrollArea + QVBoxLayout` 实现，分为「固定硬盘」和「移动硬盘」两个分组：

- **分组标题**：`font-size: 11px; font-weight: bold; color: #999999`
- **磁盘卡片** (`_DiskCard` widget)：
  - 最小高度 100px，圆角 8px 白色卡片
  - 头部：在线状态圆点（绿=在线，灰=离线）+ 盘符卷标 + 类型文字
  - 进度条：4px 高，>90% 红色，>70% 橙色，其余蓝色
  - 用量：已用 / 总计 (百分比)
  - 状态标签：已扫描显示时间（绿色），未扫描显示灰色
- **点击选中**：浅蓝色 2px 边框高亮

### 5.4 扫描配置对话框

- 盘符选择（下拉框，可预填指定盘符）
- 扫描深度（1-100 层，默认 3 层）
- 大文件阈值（默认 50MB）
- 跳过系统目录开关（默认开启，跳过 $RECYCLE.BIN, System Volume Information）

### 5.5 导出配置对话框

- 导出深度（默认 3）
- 是否包含大文件明细（默认开启）
- 导出文件路径

## 6. 扫描引擎

### 6.1 扫描流程

1. 用户选择盘符 → 弹出配置对话框
2. 确认后启动 QThread 后台扫描（gui/scan_worker.py）：
   - scan_worker 在子线程中创建独立的数据库连接
   - scanner 通过回调/生成器报告进度，scan_worker 限流转发为 Qt 信号（≥500ms 间隔）
   - 调用 disk_info.py 获取硬盘信息（卷标/序列号/类型/容量）
   - upsert_disk 时若已有记录：先分批删除旧目录数据，再更新 disks 记录
   - 递归遍历目录树：
     a. `is_dir() or is_symlink()` 判断（含符号链接）
     b. 对 `entry.is_dir()` 调用加 `try/except OSError` 保护，跳过 System Volume Information 等异常目录
     c. 遍历每个目录的直接子文件，按扩展名分类
     d. 大于阈值的文件记入 large_files
     e. 自底向上计算目录总大小
     f. 通过回调报告进度（当前路径、已扫描文件数、百分比）
3. 扫描完成 → 通知主窗口刷新列表并选中该硬盘

### 6.2 自适应展示策略

- **目录**：始终展示名称 + 大小 + 类型占比
- **大文件**（> 可配置阈值，默认 50MB）：原样展示文件名 + 大小
- **小文件**：按类型聚合展示（如"图片 328 个 共 1.2GB"）
- **嵌套子目录**：递归应用同规则，Markdown 导出有深度限制，GUI 中用树形可展开/收起

### 6.3 空间计算

自底向上累加：先扫描子目录得到子目录大小，再汇总到父目录。每个目录的 `total_size` = 直接子文件大小之和 + 子目录的 `total_size` 之和。

## 7. 硬盘识别

### 7.1 标识策略

- **主标识**：卷序列号（Volume Serial Number），Windows 格式化时生成，几乎 100% 可获取
- **回退方案**：若序列号获取不到，使用"盘符 + 卷标 + 总大小"组合指纹，存入 volume_serial 字段（格式如 `fallback:D:数据1000000000000`）
- **展示**：界面只展示卷标名；同卷标硬盘自动加盘符区分
- **内部**：数据库用 volume_serial 做唯一去重

### 7.2 硬盘类型识别

通过两层判断获取真实磁盘类型：

1. **基础类型**：Windows API `GetDriveTypeW`
   - `DRIVE_FIXED` (3) → 固定硬盘
   - `DRIVE_REMOVABLE` (2) → 移动硬盘/U盘

2. **WMI 总线识别**（精确识别外部硬盘）：
   通过 PowerShell 查询 `Win32_LogicalDiskToPartition` → `Win32_DiskDrive` 关联链：
   - 若 `MediaType` 含 "External" → 强制为 "Removable"
   - 若 `InterfaceType` 为 "USB" → 强制为 "Removable"
   - 若 `InterfaceType` 为 "SATA"/"IDE"/"SCSI"/"Virtual"/"SAS" → "Fixed"
   - 否则回退到基础类型

WMI 识别结果在程序启动时实时覆盖数据库中的旧类型，并 UPDATE 同步到数据库。

### 7.3 在线/离线状态

- **在线**：当前系统可访问的硬盘（`is_online=True`）
- **离线**：数据库中有记录但当前系统不存在的硬盘（`is_online=False`，灰度显示）

## 8. 文件类型分类

### 8.1 分类定义

| 分类 | 扩展名 |
|------|--------|
| 视频 | .mp4 .avi .mkv .mov .wmv .flv .webm .m4v .ts .rmvb .rm .3gp .mpg .mpeg .vob .asf .divx .f4v |
| 图片 | .jpg .jpeg .png .gif .bmp .svg .webp .ico .tiff |
| 音频 | .mp3 .wav .flac .aac .ogg .wma .m4a |
| 文档 | .doc .docx .pdf .txt .md .xls .xlsx .ppt .pptx .csv |
| 代码 | .py .js .ts .java .c .cpp .h .go .rs .html .css |
| 压缩 | .zip .rar .7z .tar .gz .bz2 .xz |
| 可执行 | .exe .msi .dll .bat .cmd .ps1 |
| 其他 | 未匹配以上分类的扩展名 |

### 8.2 匹配规则

- CATEGORIES 中扩展名全部小写定义
- `get_category()` 输入统一 `.lower()` 后匹配
- 未匹配返回"其他"

## 9. Markdown 导出格式

### 9.1 报告结构

```markdown
# 磁盘扫描报告：D: 数据

> 扫描时间：2026-06-26 14:30 | 硬盘类型：固定硬盘 | 总大小：1TB | 已用：350GB

## 概要

| 目录名 | 大小 | 文件数 | 主要类型 |
|--------|------|--------|----------|
| [项目代码](#项目代码) | 12.5 GB | 15,230 | 代码 85% / 文档 15% |
| [视频素材](#视频素材) | 280 GB | 342 | 视频 95% / 其他 5% |
| ... | ... | ... | ... |

---

## 详细信息

### 项目代码

- 路径：`D:\项目代码`
- 总大小：12.5 GB | 文件数：15,230 | 子目录数：8

**类型分布：** 代码 85% / 文档 15%

**大文件明细：**（如有）

| 文件名 | 大小 | 类型 |
|--------|------|------|
| ... | ... | ... |

**子目录：**

| 目录名 | 大小 | 文件数 | 主要类型 |
|--------|------|--------|----------|
| frontend | 4.2 GB | 5,600 | 代码 90% |
| ... | ... | ... | ... |
```

### 9.2 标题层级规则

- 根级别 heading 为 `# 磁盘扫描报告`
- 概要章节 `## 概要`，详细信息 `## 详细信息`
- 各目录章节用 `### 目录名`，对应 heading 缩进 = 目录深度 + 2

### 9.3 关键特性

- 概要表格中每行目录名是锚点链接，点击跳转到详细章节
- 详细章节递归展示子目录（深度受导出配置限制）
- 大文件在目录下有明细表格，小文件只显示聚合信息
- 锚点生成规则：目录名转为小写，空格替换为 `-`，去除特殊字符

## 10. 日志系统

### 10.1 日志文件

- 路径：`data/logs/diskscan_YYYYMMDD.log`（按日期滚动）
- 编码：UTF-8
- 级别：DEBUG（详细记录扫描过程），ERROR（记录完整 traceback）

### 10.2 记录事件

- 扫描启动：盘符、最大深度、大文件阈值、跳过系统目录
- 扫描过程：每 500ms 限流输出进度（当前路径、已扫描文件数、百分比）
- 扫描完成：最终统计（目录数、文件数、总大小）
- 错误信息：完整 traceback
- 数据库操作：WMI 总线信息、类型覆盖、合并逻辑

## 11. 错误处理

- **权限不足/OSError**：跳过无法访问的目录，继续扫描
- **磁盘不存在**：扫描前检查盘符是否存在，不存在则提示
- **数据库损坏**：启动时检查数据库完整性，损坏则提示重建
- **导出路径无效**：导出前检查路径可写性
- **database is locked**：busy_timeout=60s，高并发下重试
- **SQLite 不支持 DELETE LIMIT**：改用 `DELETE WHERE rowid IN (SELECT rowid ... LIMIT ?)` 子查询

## 12. 依赖

```
PySide6>=6.6
pyinstaller>=6.0
```

Python 标准库：sqlite3, os, pathlib, ctypes (Windows API), subprocess (WMI PowerShell)

## 13. 实施过程中的关键决策

| 问题 | 决策 |
|------|------|
| QTreeWidget 分组后子项消失 | 放弃 QTreeWidget，改用 `QScrollArea + QVBoxLayout` + 独立 `_DiskCard` widget |
| SQLite WAL 模式高并发 database is locked | `timeout=60` + `busy_timeout=60000` |
| SQLite 不支持 `DELETE ... LIMIT` | `DELETE WHERE rowid IN (SELECT rowid ... LIMIT ?)` 子查询 |
| 清空大量数据卡死主线程 | 分批 1000 条删除 + 每批 commit + 重置 scan_time 为 NULL |
| scan_time 从 SQLite 返回为字符串 | `datetime.fromisoformat()` 解析 ISO 字符串为 datetime 对象 |
| WMI 查询盘符→物理驱动器关联失败 | 用 PowerShell hashtable + `Win32_LogicalDiskToPartition` + `Win32_DiskDrive` 链式关联 |
| 合并时 WMI 类型覆盖数据库旧类型不生效 | UPDATE 后显式 `commit()` |
| 扫描根路径双冒号 `C::` | 标准化输入：`letter = drive_letter.rstrip(":\\")` 再拼接 |
| 符号链接目录被跳过 | `is_dir() or is_symlink()` 包含符号链接目录 |
| System Volume Information 扫描报错 | `try/except OSError` 保护，跳过失败的 entry |
| 进度条 4px 太细看不见 | 高度改为 16px，显示百分比文字 |
| 扫描深度从 3 开始导致报告 heading 缩进不对齐 | 扫描时 depth 从 1 开始（根的子目录 depth=1） |
