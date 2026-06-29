# DiskScan 重构设计文档 v2

> 日期：2026-06-27 | 状态：设计阶段 | 重构范围：全量重写

## 1. 重构动机

旧代码的核心问题不是功能缺失，而是**验证方式错误**：

- **错误循环**：写代码 → 启动 UI → 人工点击 → 发现问题 → 修改代码 → 越改越乱
- **根本原因**：业务逻辑与 UI 强耦合，无法在没有 UI 的情况下验证业务逻辑是否正确
- **结果**：界面反复修改仍不符合预期，性能问题（切换磁盘卡死、扫描无实时反馈）无法定位

**新循环**：

```
明确目的 → 实现业务逻辑（纯Python） → 写测试验证 → 测试通过 → 做UI层
```

所有业务逻辑的正确性，**必须在无UI环境下通过测试和日志验证**。UI 只是业务逻辑的触发器和展示器。

## 2. 核心目的

### 2.1 移动硬盘内容索引

用户有大量移动硬盘，不经常接入电脑。需要：

1. **扫描并持久化**：接入时扫描，将目录结构、大小、类型分布保存到本地数据库
2. **离线浏览**：硬盘拔出后，仍能在工具中查看历史扫描结果（卷标、扫描时间、目录概要）
3. **硬盘区分**：同盘符（如 K:）可能对应不同物理硬盘（"红色硬盘" vs "蓝色硬盘"），通过**卷标 + 卷序列号**唯一标识，不互相覆盖

### 2.2 同步扫描当前主机

顺便扫描当前主机的固定硬盘，与移动硬盘统一管理。

### 2.3 文件粒度控制

- **小文件不关注细节**：代码文件、索引文件等小文件数量庞大（可能数千万），只需按类型聚合（"代码 1,200个 共 50MB"）
- **大文件关注详情**：小说等大文本文件通常有有意义的中文名，大于阈值（默认 50MB）的文件需要展示详细文件名和大小

## 3. 架构设计

### 3.1 分层原则

| 层级 | 职责 | 依赖 |
|---|---|---|
| **业务层** (`diskscan/`) | 扫描、数据库、导出、磁盘识别 | 只依赖 Python 标准库 |
| **UI 层** (`gui/`) | 界面展示、用户交互 | 依赖 PySide6 + 业务层 |
| **测试层** (`tests/`) | 验证业务逻辑 | 只依赖业务层 |

**铁律**：业务层代码中不得出现任何 `PySide6`、`Qt` 相关导入。

### 3.2 项目结构

```
tui-diskscan/
├── main.py                      # 入口：初始化日志、数据库、启动主窗口
├── diskscan/                    # 业务层（纯Python，零Qt依赖）
│   ├── __init__.py
│   ├── logger.py               # 日志管理：按日期滚动，支持文件+控制台双输出
│   ├── scanner.py              # 扫描引擎：递归遍历，callback报告进度
│   ├── database.py             # SQLite数据层：连接管理、CRUD、批量删除
│   ├── exporter.py             # 报告导出器（HTML/Markdown双输出）
│   ├── disk_info.py            # 磁盘识别：卷标、序列号、类型（WMI）
│   ├── file_categories.py      # 文件类型分类定义
│   ├── models.py               # 数据模型（dataclass）：DiskInfo、DirectoryInfo等
│   └── paths.py                # 路径管理：数据库目录、日志目录
├── gui/                         # UI层（PySide6）
│   ├── __init__.py
│   ├── main_window.py          # 主窗口：菜单、状态栏、左右分栏
│   ├── disk_list_panel.py      # 左侧磁盘列表：分组卡片（固定/移动）
│   ├── detail_panel.py         # 右侧详情：概要/目录树/导出 标签页
│   ├── scan_dialog.py          # 扫描配置对话框
│   ├── scan_worker.py          # QThread包装：调用scanner + 转发信号到UI
│   ├── scan_queue.py           # 扫描队列管理：串行化多个扫描任务
│   └── search_dialog.py        # 跨磁盘搜索弹窗（QThread + 结果表格）
├── tests/                       # 自动化测试
│   ├── __init__.py
│   ├── conftest.py             # pytest配置：内存数据库fixture
│   ├── test_scanner.py         # 扫描引擎测试
│   ├── test_database.py        # 数据库CRUD测试
│   ├── test_exporter.py        # Markdown导出格式验证
│   ├── test_disk_info.py       # 磁盘识别测试
│   ├── test_scan_queue.py      # 扫描队列测试
│   └── test_integration.py     # 端到端集成测试
├── fix_parent_ids.py           # 历史数据修复脚本（修复parent_id与AUTOINCREMENT不一致）
└── requirements.txt
```

### 3.3 模块接口设计

#### scanner.py

```python
def scan_disk(
    drive_letter: str,
    max_depth: int,
    large_file_threshold_mb: int,
    skip_system_dirs: bool,
    db: Database,
    on_progress: Callable[[str, int, int], None],  # (current_path, file_count, percentage)
    on_complete: Callable[[ScanResult], None],
) -> ScanResult:
    """
    扫描指定磁盘，将结果写入数据库。
    每扫描一个目录调用 on_progress 报告进度。
    完成时调用 on_complete 返回结果。
    """
```

**设计要点**：
- `db` 由调用方传入，测试时可传入内存数据库
- `on_progress` 每进入一个目录就调用一次，不做限流（限流由 UI 层处理）
- 日志记录：每个目录的扫描结果（entry数、总大小、耗时）写入 DEBUG 日志
- **扫描过程中同步写入 notable_files**：对于符合条件（大文件阈值 50MB 或小说类文件）的条目，先暂存在内存中，目录扫描完成后退栈，确保 `dir_id` 已分配后再批量写入
- **扫描完成后再写入 directories 表**：使用 post-order 遍历，先在内存中构建完整的目录树，最后一次性批量 `insert_directories`
- **`on_progress` 的 percentage 参数当前始终传 0**，完整的百分比计算尚未实现（需要预先统计总目录数或文件数）

#### database.py

```python
class Database:
    def __init__(self, db_path: str | Path):
        """创建连接，配置WAL模式、busy_timeout=60s、外键约束"""

    def upsert_disk(self, disk_info: DiskInfo) -> tuple[int, bool]:
        """插入或更新硬盘记录，返回 (disk_id, is_new)
        is_new=True 表示新插入的记录，False 表示已有记录被更新。
        调用方由此判断是否需要删除旧扫描数据。"""

    def get_all_disks(self) -> list[DiskInfo]:
        """获取所有硬盘（含离线），scan_time解析为datetime对象"""

    def get_disk_directories(self, disk_id: int, max_depth: int = None) -> list[DirectoryInfo]:
        """获取指定硬盘的目录列表。max_depth=None 时返回所有层级"""

    def get_type_distribution(self, disk_id: int) -> dict[str, dict]:
        """
        获取指定硬盘的全局类型分布。
        返回 { category: {"count": int, "size": int} }
        通过 file_categories 表聚合，按 size 降序排列。
        """

    def get_notable_files(self, disk_id: int, max_per_dir: int = 12) -> list[dict]:
        """
        获取指定硬盘所有值得关注的文件（从 notable_files 表查询）。
        每个条目含：filename, dir_path, size, category
        按 size 降序排列。每目录最多返回 max_per_dir 条。
        """

    def delete_scan_data(self, disk_id: int, batch_size: int = 1000) -> int:
        """
        分批删除扫描数据。
        删除顺序：notable_files → file_categories → directories（分批，按 depth DESC 先删子目录）→ 重置 scan_time
        返回删除的目录总行数。
        注：早期版本有 on_progress 回调，为避免 UI 卡死已移除，由调用方自行处理进度展示。
        """

    def insert_directories(self, disk_id: int, directories: list[DirectoryInfo]) -> None:
        """批量插入目录数据（事务包裹）"""

    def search(self, keyword: str, limit: int = 50) -> list[dict]:
        """
        跨磁盘搜索文件名和目录名。
        keyword 为模糊匹配关键词（SQL LIKE %keyword%）。
        返回每条记录含：volume_label, drive_letter, dir_path, filename/size, file_size
        搜索范围包括 directories 表的路径名和 notable_files 表的文件名。
        结果按 file_size 降序排列，最多返回 limit 条。
        """
```

**设计要点**：
- 连接参数：`timeout=60`, `PRAGMA busy_timeout=60000`, `journal_mode=WAL`
- `delete_scan_data` 删除顺序：notable_files → file_categories → directories（分批，按 `depth DESC`）→ 重置 scan_time
- `delete_scan_data` 的分批删除使用 `DELETE WHERE rowid IN (SELECT rowid ... LIMIT ?)` 子查询
- `get_notable_files` 的 `max_per_dir` 限制当前在 Python 层通过 `hash(path)` 计数实现，**未使用数据库窗口函数**（SQLite 3.25+ 支持 `ROW_NUMBER()`，可后续优化）
- **删除性能优化**：“
  - 使用事务包裹整个删除过程（减少 WAL 文件增长和 fsync 次数）
  - `DELETE FROM notable_files WHERE dir_id IN (SELECT id FROM directories WHERE disk_id = ?)` — 单条 SQL 全量删除子表，不分批（子表数据量通常远小于 directories 表）
  - `DELETE FROM file_categories WHERE dir_id IN (SELECT id FROM directories WHERE disk_id = ?)` — 同上
  - `directories` 表采用分批删除：`DELETE FROM directories WHERE disk_id = ? AND rowid IN (SELECT rowid FROM directories WHERE disk_id = ? LIMIT ?)`，每次删除 `batch_size` 行，删除完成后 `RELEASE savepoint`
  - 删除期间每进行一步（或每删除一批）通过 `on_progress` 回调报告进度
- **重新扫描时删除 vs 截断 TRUNCATE 的权衡**：SQLite 不支持 `TRUNCATE`，且 `DELETE FROM xxx WHERE disk_id = ?` 在数据量大（数万行）时比 DROP+重建表更快，因为有索引可以利用。因此使用 DELETE + 分批策略。
- 所有 datetime 字段在入库时转为 ISO 字符串，取出时用 `datetime.fromisoformat()` 解析
- 每个公共方法记录 DEBUG 日志：入参、出参概要、执行耗时
- **新增 `get_type_distribution`、`get_notable_files` 两个接口是为 exporter 服务的**：查询量级大（数万条），必须在 exporter 内部一次性拉取后聚合，避免逐条查询
- `get_notable_files` 在数据库层做 `max_per_dir` 限制（使用窗口函数或子查询），减少传输层数据量
- **`search` 方法**的 SQL 实现：
  - 从 `directories` 表搜索 `path` 列（目录名匹配）
  - 从 `notable_files` 表搜索 `filename` 列（文件名匹配）
  - 两部分通过 UNION ALL 合并，关联 `disks` 表获取卷标和盘符
  - 使用 `LIMIT ?` 限制返回条数，避免大结果集
  - 每个关键词搜索记录 DEBUG 日志：关键词、匹配条数、耗时

#### file_categories.py

文件类型分类定义，返回对应的分类名。扩展名匹配规则如下：

| 分类 | 扩展名 |
|---|---|
| 视频 | .mp4 .avi .mkv .mov .wmv .flv .webm .m4v .ts .rmvb .rm .3gp .mpg .mpeg .vob |
| 图片 | .jpg .jpeg .png .gif .bmp .svg .webp .ico .tiff |
| 音频 | .mp3 .wav .flac .aac .ogg .wma .m4a |
| 文档 | .doc .docx .pdf .txt .md .xls .xlsx .ppt .pptx .csv .chm |
| **小说** | **.epub .mobi .azw3 .txt**（无论大小，都进入 notable_files） |
| 代码 | .py .js .ts .java .c .cpp .h .go .rs .html .css |
| 压缩 | .zip .rar .7z .tar .gz .bz2 .xz |
| 可执行 | .exe .msi .dll .bat .cmd .ps1 |

> 注意：`.txt` 同时属于"文档"和"小说"两个分类。当文件属于小说类时，优先将其标记为"小说"以便在报告的特殊规则中展示，但类型统计中仍然计入"文档"分类（因为小说本质上是文档的子集）。

#### disk_info.py

```python
def get_disk_info(drive_letter: str) -> DiskInfo:
    """
    获取磁盘信息：卷标、序列号、类型、容量。
    类型识别：GetDriveType + WMI PowerShell 关联查询。
    """
```

#### exporter.py（报告导出器）

```python
# Markdown 导出 —— 纯函数，无副作用
def export_markdown(
    disk: DiskInfo,
    directories: list[DirectoryInfo],
    options: ExportOptions,
) -> str:
    """生成 Markdown 报告字符串。测试时直接断言返回的字符串内容。"""

# HTML 导出 —— 从数据库查询数据后生成单文件 HTML
def export_html(
    disk_id: int,
    db: Database,
    output_path: str | Path,
) -> int:
    """
    从数据库查询指定硬盘的完整扫描数据，生成单文件 HTML 报告。
    返回生成的 HTML 内容的字符数（用于日志记录）。
    
    数据来源（全部从数据库查询）：
      - dirs_data = db.get_disk_directories(disk_id, max_depth=None)
        → 所有目录的列表（含 depth, total_size, file_count, dir_count, path）
      - type_data = db.get_type_distribution(disk_id)
        → 按磁盘聚合的 {category: {count, size}}
      - notable_files = db.get_notable_files(disk_id)
        → 值得关注的文件（大文件+小说文件）
    
    HTML 结构设计（基于验证过的 report-v3.html）：
      1. Hero 区域：盘符、卷标、总大小、目录数、文件数
      2. 统计卡片：总容量 / 目录数 / 文件数 / 根目录数
      3. 类型分布：彩色进度条 + 图例表格
      4. 目录概要：根级子目录表格，目录名含锚点链接
      5. 详细信息：每目录一张卡片，含类型Pill、值得关注文件列表、子目录列表
      6. 左侧固定侧边栏：目录锚点导航 + 滚动高亮
      7. 搜索框：实时过滤目录和文件名
      8. 子目录折叠按钮：默认展开，depth<=3 的目录可切换折叠
      9. 卡片渐入动画（staggered animation-delay）
    
    设计要点：
      - 所有目录、类型、文件数据都从数据库查询，不传入内存中的对象列表
      - HTML 为单文件自包含，CSS/JS 全部内嵌，不依赖外部资源
      - 空目录（< 1MB, depth>=2 且无子目录且无文件）自动过滤
      - 值得关注文件列表：每个目录最多显示 12 个，超出截断并提示"…等 N 个"
      - 全局类型分布百分比精确到 0.1%
    """
```

## 4. 数据库设计

### 4.1 disks 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| volume_label | TEXT | NOT NULL | 卷标名（展示用） |
| volume_serial | TEXT | UNIQUE | 卷序列号（主标识，可能为空） |
| drive_letter | TEXT | NOT NULL | 当前盘符（如 "K:") |
| drive_type | TEXT | NOT NULL | Fixed / Removable |
| total_size | INTEGER | NOT NULL | 总大小（字节） |
| used_size | INTEGER | NOT NULL | 已用大小（字节） |
| scan_time | DATETIME | NULLABLE | 扫描时间（NULL=未扫描） |
| is_online | INTEGER | NOT NULL DEFAULT 1 | 1=在线，0=离线 |

**硬盘区分逻辑**：`volume_serial` 为主键。若序列号获取不到，使用 `fallback:盘符:卷标:总大小` 作为合成标识。

### 4.2 directories 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| disk_id | INTEGER | FK → disks.id | 关联硬盘 |
| parent_id | INTEGER | FK → directories.id, NULLABLE | 父目录 id |
| name | TEXT | NOT NULL | 目录名 |
| path | TEXT | NOT NULL | 完整路径 |
| depth | INTEGER | NOT NULL | 目录深度（1=根的直接子目录） |
| total_size | INTEGER | NOT NULL | 目录总大小（字节） |
| file_count | INTEGER | NOT NULL | 直接子文件数 |
| dir_count | INTEGER | NOT NULL | 直接子目录数 |

### 4.3 file_categories 表

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| dir_id | INTEGER | FK → directories.id | 关联目录 |
| category | TEXT | NOT NULL | 分类名 |
| total_size | INTEGER | NOT NULL | 该分类总大小 |
| file_count | INTEGER | NOT NULL | 该分类文件数 |

### 4.4 notable_files 表（值得关注的文件）

符合以下任一条件的文件会进入此表：
1. **大文件**：文件大小 ≥ 大文件阈值（默认 50MB）
2. **小说类文件**：扩展名为 `.epub` `.mobi` `.azw3` `.txt` 的文件，无论大小

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK AUTOINCREMENT | 自增主键 |
| dir_id | INTEGER | FK → directories.id | 关联目录 |
| filename | TEXT | NOT NULL | 文件名（含中文名） |
| path | TEXT | NOT NULL | 完整路径 |
| size | INTEGER | NOT NULL | 文件大小 |
| category | TEXT | NOT NULL | 文件分类 |

> 注：`.zip` `.rar` 等压缩文件暂时不自动展开识别，因为无法确定是"小说压缩包"还是"普通压缩包"。

### 4.5 索引

- `disks.volume_serial` — 唯一索引
- `directories.disk_id + depth` — 按硬盘和深度查询
- `directories.parent_id` — 查询子目录
- `file_categories.dir_id` — 查询目录类型分布
- `notable_files.dir_id` — 查询目录下值得关注的文件

### 4.6 SQLite 并发与连接模型

**WAL 模式下的读写并发**：
- SQLite WAL 模式下，允许多个读事务与一个写事务同时进行（读不阻塞写，写不阻塞读）
- 但 WAL 模式下仍然**只允许一个写者**（single writer）。多个线程同时写入会导致 `SQLITE_BUSY` 错误

**本项目的连接策略**：

| 场景 | 连接 | 操作 |
|---|---|---|
| 主线程（UI） | 独立连接（只读） | 查询磁盘列表、详情、搜索 |
| 扫描线程 | 独立连接（读写） | 写入扫描结果、删除旧数据 |
| 导出线程 | 独立连接（只读） | 从数据库查询数据生成报告 |

- 每个线程创建自己的独立 SQLite 连接，连接参数全部使用 `timeout=60`, `PRAGMA busy_timeout=60000`
- 各连接共享同一个 `.db` 文件，利用 WAL 模式实现读写并行
- **写写冲突的解决方案**：通过 `ScanQueue` 将多个扫描任务串行化（参见 6.5 扫描队列），确保同一时刻只有一个线程在写入
- 读操作的连接（UI 查询、搜索）不受扫描写入的影响，可以随时读取最新已提交的数据

## 5. 测试策略

### 5.1 测试原则

- **测试只调用业务层**，不启动 UI
- **每个测试有明确的验证点**，验证是否达到核心目的
- **测试输出详细日志**，用于人工核对

### 5.2 测试用例清单

#### test_scanner.py

| 用例 | 验证点 | 日志检查 |
|---|---|---|
| `test_scan_k_drive_depth2` | 扫描 K:\ depth=2，数据库中目录数、文件数、总大小正确 | 每个目录的扫描结果、entry数、耗时 |
| `test_scan_skip_system_dirs` | 跳过 $RECYCLE.BIN 等系统目录 | 被跳过的目录名 |
| `test_scan_symlinks` | 符号链接目录被包含在扫描中 | 发现的符号链接路径 |
| `test_scan_progress_callback` | on_progress 被正确调用（每目录至少一次） | 回调参数值 |

#### test_database.py

| 用例 | 验证点 | 日志检查 |
|---|---|---|
| `test_upsert_disk_new` | 新硬盘插入成功，返回 disk_id | 插入的字段值 |
| `test_upsert_disk_existing` | 同 volume_serial 更新而非插入 | 更新前后的对比 |
| `test_delete_scan_data_batch` | 大批量数据分批删除，无锁表 | 每批删除的行数 |
| `test_get_disk_offline` | 离线硬盘（is_online=0）能正常读取历史数据 | 读取到的目录数 |

#### test_exporter.py

| 用例 | 验证点 | 日志检查 |
|---|---|---|
| `test_export_markdown_format` | Markdown 含标题、概要表格、详细章节 | 生成的字符串片段 |
| `test_export_heading_indent` | 目录深度=1 → `###`，深度=2 → `####` | heading层级 |
| `test_export_large_files` | 大文件显示明细表格，小文件只显示聚合 | 大文件名是否出现 |
| `test_export_html_structure` | HTML 含 Hero、统计卡片、类型分布、目录卡片 | 生成的 HTML 字符数 |
| `test_export_html_anchors` | 根目录子目录的名称为可点击链接，点击跳转到对应锚点 | 锚点 id 列表 |
| `test_export_html_notable_files` | 小说文件（epub/mobi/azw3/txt）无论大小都出现在值得关注文件列表中 | 小说文件名 |
| `test_export_html_empty_dirs` | 空目录（<1MB, depth>=2）被过滤，不在 HTML 中出现 | 过滤掉的目录路径 |
| `test_export_offline_report` | 查询离线硬盘的数据库，仍能生成完整的 HTML 报告 | 磁盘名+扫描时间 |

#### test_database.py 新增

| 用例 | 验证点 |
|---|---|
| `test_get_type_distribution` | 聚合结果正确，各分类 size 和 count 与 raw data 一致 |
| `test_get_notable_files_max_per_dir` | 每目录最多返回 max_per_dir 条记录 |
| `test_search_by_filename` | 搜索文件名"三体"，返回记录中包含 epub 文件 |
| `test_search_by_dirname` | 搜索目录名"课程"，返回匹配的目录记录 |
| `test_search_limit` | 搜索"a"，返回不超过 50 条 |
| `test_search_empty` | 搜索不存在的关键词，返回空列表 |

#### test_disk_info.py

| 用例 | 验证点 | 日志检查 |
|---|---|---|
| `test_get_disk_info_k` | 获取 K: 盘信息，类型=Removable | WMI查询结果 |
| `test_disk_type_wmi_override` | WMI 识别 External/USB 为 Removable | 覆盖前后的类型 |

#### test_scan_queue.py（新增）

| 用例 | 验证点 |
|---|---|
| `test_queue_serial_execution` | 添加 3 个任务，验证它们按序执行，不会并行 |
| `test_queue_progress_signals` | 队列执行过程中，queue_progress 信号正确报告 current_index 和 status |
| `test_queue_cancel` | 队列执行中调用 cancel()，当前任务停止，后续任务不再执行 |
| `test_queue_empty` | 空队列不启动任何 worker |
| `test_queue_scan_all_unscanned` | 数据库中存在 scan_time=NULL 的磁盘，add_all_unscanned() 将它们全部入队 |
| `test_queue_rescan_all` | add_all_rescan() 将所有磁盘入队，每盘先删除旧数据 |

### 5.3 测试执行

```bash
# 全部测试
pytest tests/ -v --tb=short

# 单个测试（带详细日志）
pytest tests/test_scanner.py::test_scan_k_drive_depth2 -v -s

# 日志输出到文件
pytest tests/ -v --log-file=data/logs/test_20260627.log
```

### 5.4 测试通过标准

每个测试必须通过以下断言：

1. **数据正确性**：扫描结果与文件系统实际数据一致（目录数、文件数、大小）
2. **持久化正确性**：数据库能正确读写，离线后仍能查询
3. **格式正确性**：Markdown 报告包含预期的标题、表格、大文件名；HTML 报告包含预期结构（Hero、类型分布、目录卡片、搜索框、侧边栏导航、锚点链接）
4. **日志完整性**：日志文件包含关键步骤的 DEBUG 记录，无 ERROR

## 6. 核心流程

### 6.1 扫描流程（含重新扫描）

**首次扫描与重新扫描的判断逻辑**：
```
db.upsert_disk(disk_info) → 返回 disk_id 和 is_new（是否新插入）
       ↓
if not is_new:
    - 该硬盘已有历史扫描数据
    - 在扫描前先清除旧数据（参见下方删除性能优化）
```

> ⚠️ **实现状态**：重新扫描自动删除旧数据的逻辑**尚未实现**。当前代码中 `main_window._start_scan()` 和 `ScanQueue` 均未在重新扫描前调用 `delete_scan_data()`，这会导致重复扫描时数据重复。需要补充：在 `ScanWorker.run()` 或 `main_window._start_scan()` 中，根据 `mode="rescan"` 或 `disk.scan_time is not None` 判断是否先删除旧数据。

**完整流程**：
```
用户点击"扫描" → scan_dialog 收集配置
       ↓
gui/scan_worker (QThread) 启动
       ↓
创建独立数据库连接
       ↓
disk_info.get_disk_info(drive_letter) → 获取卷标/序列号/类型/容量
       ↓
db.upsert_disk(disk_info) → 获取 disk_id
       ↓
┌─ 判断：该 disk_id 是否已有扫描数据？（TODO：当前未实现）
│  - 是（重新扫描）→ db.delete_scan_data(disk_id, ...) 清除旧数据
│  - 否（首次扫描）→ 跳过删除步骤
       ↓
scanner.scan_disk(...) → 递归遍历
       ↓
  每进入一个目录：
    - 记录 DEBUG 日志（路径、entry数）
    - 调用 on_progress（current_path, file_count, percentage）
    - scan_worker 转发信号到 UI
       ↓
扫描完成 → db.insert_directories(...) 批量写入
       ↓
on_complete(ScanResult) → UI 刷新磁盘列表
```

**性能优化点**：
- `on_progress` 不限流，每目录都回调，保证 UI 能实时更新（但 percentage 暂为 0）
- 数据库写入批量包裹在事务中，减少 commit 次数
- 目录遍历使用 `os.scandir()`（比 `os.listdir()` 快 3-5 倍）

### 6.2 切换磁盘（解决卡死问题）

```
用户点击磁盘卡片
       ↓
UI 立即显示加载状态（"正在加载..."）
       ↓
启动 DetailLoadWorker (QThread)
       ↓
在线程中执行 db.get_disk_directories(disk_id)
       ↓
查询完成 → 信号发送数据到主线程
       ↓
主线程更新 detail_panel（表格/树形视图）
```

**关键**：数据库查询**必须在子线程**，不能阻塞主线程事件循环。

### 6.3 离线浏览

```
程序启动 → disk_info 检测当前在线磁盘
       ↓
db.get_all_disks() → 获取所有记录（含离线）
       ↓
在线磁盘：is_online=1，正常显示
离线磁盘：is_online=0，灰度显示，但仍可点击查看历史扫描结果
       ↓
点击离线磁盘 → detail_panel 从数据库读取历史数据，显示"离线 - 历史扫描结果"
```

### 6.4 报告生成流程

```
用户点击"导出报告" → 选择导出路径
       ↓
调用 export_html(disk_id, db, output_path)
       ↓
  exporter 内部：
  1. db.get_disk_directories(disk_id, max_depth=None)
     → 获取硬盘所有目录（含 depth, total_size, file_count, dir_count, path）
  2. db.get_type_distribution(disk_id)
     → 获取全局类型分布（从 file_categories 表聚合）
  3. db.get_notable_files(disk_id, max_per_dir=12)
     → 获取值得关注的文件（大文件 + 小说文件）
       ↓
  4. 构建 HTML：
     - 统计卡片：总容量、目录数、文件数、根目录数
     - 类型分布进度条 + 图例
     - 根级子目录概要表格（目录名含锚点链接）
     - 每目录一张卡片（类型Pill、文件列表、子目录列表）
     - 左侧侧边栏导航 + 搜索框 + 折叠功能
       ↓
  5. 写入 output_path（单文件自包含 HTML）
       ↓
  记录 DEBUG 日志：文件体积、目录数、文件数、耗时
       ↓
  返回字符数（测试时断言）
```

**关键**：导出器不直接操作文件系统扫描，所有数据从数据库查询。这也意味着**离线硬盘也能导出报告**——只要数据库中有历史扫描数据。

### 6.5 扫描队列（ScanQueue）

**问题**：SQLite WAL 模式只允许一个写者。如果用户同时发起多个磁盘扫描（如"扫描所有未扫描的硬盘"），多个扫描线程同时写入会导致 `SQLITE_BUSY`。

**解决方案**：引入 `ScanQueue` 类，将所有扫描任务串行化执行。

**ScanQueue 设计**：

> ⚠️ **实现状态**：`ScanQueue` 当前是纯 Python 类（非 QObject），**没有 Qt 信号**，使用 Python callback 机制。UI 层通过 `QTimer` 每秒轮询队列状态，而非信号驱动。这是设计文档与实现的主要差异。

```
scan_queue = ScanQueue(db)  # 管理一个扫描任务队列
       ↓
┌─────────────────────────────────────┐
│  add_task(drive_letter, mode)       │  ← 丢入队列尾部
│  add_task(drive_letter, mode)       │
│  ...                                │
└──────────┬──────────────────────────┘
           ↓ 自动触发（队列非空 + 无正在执行的任务）
┌─────────────────────────────────────┐
│  pop task → start scan_worker       │
│  执行完 → task_completed()          │
│  触发下一个 task                     │
└─────────────────────────────────────┘
```

**回调接口**（Python callback，非 Qt 信号）：
```python
scan_queue.on_progress: Callable[[dict], None]  # {"current": int, "total": int, "disk_name": str, "status": str}
scan_queue.on_finished: Callable[[], None]      # 队列全部执行完毕
```

**队列管理的三种模式**：
- **单盘扫描**：`add_task(drive_letter, mode="single")` — 队列中只有这个任务，执行完即止
- **扫描所有未扫描的硬盘**：`add_all_unscanned(disks, max_depth)` 遍历所有 `scan_time IS NULL` 且在线的磁盘，批量入队
- **全部重新扫描**：`add_all_rescan(disks, max_depth)` 遍历所有在线磁盘，批量入队。⚠️ **当前不会自动删除旧数据**

**并发安全性**：
- `ScanQueue` 内部维护一个 `_running: bool` 标志，确保同一时间只有一个 worker 在执行
- 所有写操作（删除旧数据 + 写入扫描结果）都发生在同一个独立的 SQLite 连接中
- UI 的读查询使用另一个连接，不受扫描写入的影响
- 用户点击"取消"时，worker 收到终止信号，当前磁盘扫描停止后队列清空，不再启动下一个

**QThread 与队列的关系**：
```
┌─────────────┐    ┌──────────────┐    ┌─────────────┐
│ UI 主线程    │───→│ ScanQueue    │───→│ scan_worker │
│ (触发任务)   │    │ (串行队列)    │    │ (QThread)   │
│             │←───│              │←───│            │
│ (定时轮询)   │    │ (callback)   │    │ (信号发射)  │
└─────────────┘    └──────────────┘    └─────────────┘
```

- 每个 `scan_worker`（QThread）在执行完当前任务后自动退出
- `main_window` 通过 `_queue_timer`（每秒触发）检查队列状态，空闲时调用 `_process_queue()` 启动下一个任务
- 这样避免了单个 QThread 长时间运行导致的资源泄漏

### 6.6 扫描写入与报告生成的关系

```
阶段一：扫描写入
  文件系统 → scanner.scan_disk() → db.insert_directories() → SQLite

阶段二：报告生成
  SQLite → db.get_*() → exporter.export_html() → report.html
```

两个阶段完全解耦：
- 扫描时无需考虑报告格式
- 报告生成时无需访问文件系统
- 扫描可在 GUI 中触发，也可通过 `python -c "from diskscan.scanner import scan_disk; scan_disk(...)"` 在命令行执行

## 7. 日志规范

### 7.1 日志文件

- 路径：`data/logs/diskscan_YYYYMMDD.log`
- 编码：UTF-8
- 格式：`[时间] [级别] [模块名] 消息`

### 7.2 日志级别使用

| 级别 | 使用场景 |
|---|---|
| DEBUG | 详细执行步骤：进入目录X、发现文件Y、写入数据库Z条、SQL执行耗时 |
| INFO | 关键节点：扫描启动/完成、导出完成、磁盘列表刷新 |
| WARNING | 可恢复异常：目录权限不足（跳过）、WMI查询失败（回退到基础类型） |
| ERROR | 严重错误：数据库连接失败、磁盘不存在、完整 traceback |

### 7.3 各模块日志要求

- **scanner.py**：每进入一个目录，DEBUG 记录 `path`, `entry_count`, `elapsed_ms`
- **database.py**：每个 SQL 执行，DEBUG 记录 SQL 概要、参数、返回行数、耗时
- **disk_info.py**：DEBUG 记录 WMI 查询结果、类型覆盖逻辑
- **exporter.py**：DEBUG 记录生成的 HTML/Markdown 字符数、目录数、值得关注文件数、耗时

## 8. UI 层设计（基于 index-v2.html 原型细化）

### 8.0 整体布局

主窗口采用左右分栏布局（QSplitter），比例约 260:840。

```
+---------------------------------------------------------------+
| [icon] DiskScan        [搜索] [开始扫描] [扫描全部未扫] [全部重扫] [刷新] |
+----------+----------------------------------------------------+
| 磁盘列表  |  [概要] [目录树] [导出]          C: 系统 | 500GB | 390GB已用 |
|          |  ------------------------------------------------- |
| 固定硬盘  |  目录概要                              6  48,522  390GB |
| [卡片1]   |  ------------------------------------------------- |
| [卡片2]   |  | 目录      | 大小    | 文件数 | 类型分布        | |
|          |  | 项目代码   | 12.5 GB | 15,230 | [代码85%文档15%]| |
| 移动硬盘  |  | 视频素材   | 280.3GB | 342    | [视频95%其他5%] | |
| [卡片3]   |  | ...       | ...     | ...    | ...             | |
+----------+----------------------------------------------------+
| 就绪  |  [====>    ] 2/5  K: 移速1TB                      [取消] |
+---------------------------------------------------------------+
```

### 8.1 标题栏 (Title Bar)

**高度**：48px，白色背景，底部 1px 边框 #e5e5e5。

**从左到右元素**：
1. **品牌区**：Fluent Design 风格图标（SVG）+ "DiskScan" 文字，18px，font-weight 700
2. **弹性空白**
3. **搜索按钮**：带 🔍 图标，点击后弹出 SearchDialog
4. **"开始扫描" 主按钮**：蓝色（#005fb8），用于扫描当前选中磁盘
5. **"扫描全部未扫" 按钮**：灰色背景
6. **"全部重新扫描" 按钮**：灰色背景
7. **刷新按钮**：循环箭头图标，重新检测所有磁盘

### 8.2 左侧磁盘列表面板 (DiskListPanel)

**宽度**：固定 260px，背景 #f8f8f8。

**面板头部**："磁盘列表" 文字 + 右侧刷新按钮。

**分组标题**：
- "固定硬盘 (n)" / "移动硬盘 (n)"
- 分组前有一个彩色圆点（固定=蓝色，移动=橙色）

#### 8.2.1 磁盘卡片 (DiskCard)

每个卡片是一个 QFrame，固定高度 128px，白色背景，圆角 8px，hover 时有阴影。

**卡片从上到下结构**：

1. **第一行**（图标区 + 在线状态）：
   - 左侧：磁盘图标。设计文档要求 SVG（24px），**实际使用 emoji（💾/🔌，18px）**
   - 在线状态圆点（8px，在线=绿色 #0f7b0f，离线=灰色 #9ca3af）
   - 右侧：磁盘名称 "C: 系统"，14px，font-weight 600

2. **第二行**（标签 + 序列号）：
   - 类型标签 pill："固定"（蓝色背景 #005fb8）/ "移动"（橙色背景 #9d5d00），白色文字，圆角 4px，padding 2px 8px
   - 序列号：灰色小字，如 "A8B2-C3D4"

3. **第三行**（容量进度条）：
   - 进度条高度 6px，圆角 3px，背景色 #e5e5e5
   - 填充色根据使用率变化：
     - < 70%：蓝色 #005fb8
     - 70-85%：橙色 #f59e0b
     - > 85%：红色 #dc2626
   - 下方文字："390 GB / 500 GB"（左对齐）+ "78%"（右对齐），12px，灰色

4. **第四行**（扫描状态 pill）：
   - 根据 scan_time 显示不同颜色：
     - 已扫描（24h内）：绿色背景 #dcfce7，文字 "已扫描 MM/DD"
     - 旧扫描（>24h）：黄色背景 #fef9c3，文字 "N天前扫描"
     - 扫描中：蓝色背景 #dbeafe，文字 "扫描中"（⚠️ **未显示实时百分比**）
     - 未扫描：灰色背景 #f3f4f6，文字 "未扫描"
     - 离线：灰色背景，文字 "离线"

**选中状态**：卡片边框变为 2px 蓝色 #005fb8。

**离线状态**：设计文档要求 opacity 0.5，**实际使用 `setEnabled(False)`**（效果比 opacity 更激进，文字也变灰）。

**右键菜单**：扫描、导出、清除扫描数据、在资源管理器中打开。菜单样式已定制（背景白、圆角 6px、选中项浅蓝背景 #e3f2fd）。

### 8.3 右侧内容区 (DetailPanel)

> ⚠️ **实现状态**：未使用 QTabWidget，而是采用**自定义 QPushButton 作为 Tab 按钮** + 手动 `setVisible()` 切换内容页。三个标签页共用同一个内容区，通过 `_switch_tab(label)` 方法控制显隐。

**内容头部**（Tab 栏右侧）：
- 盘符名称（如 "C: 系统"）
- 总容量（如 "500 GB 总容量"）
- 已用容量（如 "390 GB 已用"）

#### 8.3.1 概要标签页 (Summary Tab)

**头部区域**：
- 三个统计数字水平排列（无 "目录概要" 标题）：
  - 根目录数（如 "6"）+ 标签 "根目录"
  - 总文件数（如 "48,522"）+ 标签 "总文件数"
  - 总大小（如 "390 GB"）+ 标签 "总大小"

**数据表格**（4列）：

| 列 | 宽度 | 内容 |
|---|---|---|
| 目录 | 280px | 文件夹图标 + 目录名（粗体）+ 路径（灰色小字） |
| 大小 | 100px | 格式化大小，右对齐，monospace 字体 |
| 文件数 | 80px | 数字，右对齐 |
| 类型分布 | 260px | 彩色 pill 标签（如 "代码 85%"），取全局前3类 |

表格行高 **60px**（设计文档 56px），hover 背景 #fafafa，底部分割线。

**空状态**：当磁盘 scan_time 为 None 时，显示 "尚未扫描" 提示卡片（居中，大图标 📂 + 文字 + 扫描按钮）。切换未扫描磁盘时，`_update_visibility()` 会强制切回"概要"页并清空 `tree_widget`。

#### 8.3.2 目录树标签页 (Tree Tab)

**搜索框**：顶部搜索输入框，placeholder "搜索目录..."，**即时过滤（无 300ms 防抖）**。输入时实时隐藏/显示顶层节点。

**树形结构**：使用 QTreeWidget，每行包含：
- 展开/折叠箭头（有子目录时显示）
- 文件夹图标（📁）
- 目录名
- 右侧对齐：大小 + 文件数（灰色小字）

**交互**：
- 点击箭头展开/折叠子目录
- 展开时从数据库**懒加载**子目录（避免一次性加载全部）
- 懒加载实现：顶层节点添加占位项 `QTreeWidgetItem(["⏳ 加载中..."])`，并设置 `setData(0, Qt.UserRole, "__placeholder__")`。展开时检测到占位项即触发数据库查询
- ⚠️ **空目录无 "空文件夹" 提示**，仅不显示子项

#### 8.3.3 导出标签页 (Export Tab)

**整体结构**：白色卡片容器，圆角 12px，padding 24px，外层包 QScrollArea。

**表单内容**（从上到下）：

1. **标题**："导出配置"，18px，font-weight 700

2. **导出深度**：数字输入框（范围 1-20，默认 3），标签 "目录层级深度"

3. **大文件阈值**：数字输入框（范围 1-1000，默认 50），单位 "MB"，说明文字 "超过此大小单独列出"

4. **Toggle 开关**（标准 QCheckBox，无自定义 pill 样式）：
   - "包含大文件详细列表"（默认开启）
   - "跳过系统目录（$RECYCLE.BIN 等）"（默认开启）

5. **导出路径**：输入框 + "浏览"按钮，默认填充桌面路径 + `{盘符}_report.md`

6. **操作按钮**：
   - "📥 导出 Markdown"（蓝色主按钮）
   - "👁 预览报告"（灰色边框按钮，调用系统浏览器打开临时 HTML）

> ⚠️ **设计文档中的"选择磁盘"多选 chip 组未实现**，当前导出只针对右侧正在展示的磁盘。

### 8.4 状态栏 (Status Bar)

**高度**：32px，背景 #f8f8f8，顶部 1px 边框。

**左侧**：状态文字（如 "就绪"、"正在扫描 K: ..."）

**右侧**：
- 进度条：水平进度条，显示当前扫描百分比
- 取消按钮：当扫描或队列运行时显示

### 8.5 跨磁盘搜索弹窗 (SearchDialog)

**触发方式**：标题栏搜索按钮（🔍），点击后弹出独立窗口（QDialog）。

**窗口尺寸**：最小 800x500，可调整大小。

**内容**：
- 顶部：搜索输入框 + 搜索按钮
- 结果提示："找到 N 个结果"
- 结果表格：5列（卷标、盘符、路径、文件名、大小）
- 表格支持拖拽和复制（ExtendedSelection + DragEnabled）
- 底部：关闭按钮

**业务逻辑**（在数据库线程中执行）：
```
用户输入关键词
       ↓
点击"搜索"按钮（或按回车）
       ↓
QThread 中调用 db.search(keyword, limit=100)
       ↓
SQL 跨表查询（directories 表 + notable_files 表 UNION ALL）
       ↓
Python 层用 (drive_letter, path, name) 元组去重
       ↓
信号发送到主线程
       ↓
UI 更新搜索结果表格（替换旧结果，非追加）
```

**输出表格**：

| 列名 | 数据来源 | 说明 |
|---|---|---|
| 卷标 | disks.volume_label (COALESCE 处理 NULL) | 硬盘卷标名 |
| 盘符 | disks.drive_letter | 如 "K:" |
| 路径 | directories.path / notable_files.path | 匹配的目录路径或文件所在目录 |
| 文件名 | directories.name / notable_files.filename | 目录名或文件名 |
| 大小 | directories.total_size / notable_files.size | 文件大小或目录总大小，右对齐 |

**交互细节**：
- 关键词为空时点击搜索直接返回（无禁用逻辑）
- 搜索结果按大小降序排列，最多 **100 条**（设计文档原要求 50 条）
- ⚠️ **无截断提示**、**无文本高亮**、**无点击跳转**到硬盘详情功能
- 搜索过程中结果显示 "搜索 'xxx' 中..."，按钮禁用防止重复触发

**测试用例**：
- `test_search_by_filename`：搜索文件名"三体"，返回记录中包含 epub/mobi 等文件
- `test_search_by_dirname`：搜索目录名"课程"，返回匹配的目录记录
- `test_search_limit`：搜索"a"，返回不超过 100 条（实际 limit=100）
- `test_search_empty`：搜索不存在的关键词，返回空列表
- `test_search_cross_disk`：存在多个硬盘的扫描数据，搜索能跨磁盘返回结果

## 9. 与旧设计的差异

| 方面 | 旧设计 | 新设计 |
|---|---|---|
| 架构 | 业务与UI混合 | 严格分层，业务层零Qt依赖 |
| 验证方式 | 启动UI人工点击 | 测试脚本直接调用业务函数 |
| 性能（切换磁盘） | 主线程同步查询数据库 | QThread异步查询 |
| 进度反馈 | 500ms限流信号 | 每目录都回调，UI层聚合显示 |
| 日志 | 简单记录 | 详细DEBUG记录每个步骤，用于测试核对 |
| 扫描入口 | 递归os.walk() | os.scandir()，性能更优 |
| 删除数据 | 旧代码有外键约束bug | 先删子表（file_categories/notable_files）再删directories |
| 报告格式 | 仅 Markdown | HTML（主）+ Markdown（可选备份） |
| 文件表名 | large_files（仅大文件） | notable_files（大文件+小说文件） |
| 小说识别 | 无 | 新增小说分类（epub/mobi/azw3/txt） |
| 报告数据来源 | 传入目录列表对象 | 内部通过 disk_id 从数据库查询 |
| 根目录区分 | 无 | disks 添加 is_online 字段
| 跨磁盘搜索 | 无 | db.search() 跨 directories + notable_files 搜索，点击按钮触发 |
| 搜索交互 | 原型实时搜索 | 输入关键词后点击"搜索"按钮发起查询 |
| UI原型参考 | 无 | ui-design/index-v2.html（Fluent Design Light） |
| 扫描并发控制 | 无（可能多个线程同时写入导致锁表） | ScanQueue 串行队列，同一时刻只有一个写入者 |
| 批量扫描 | 无 | 新增"扫描全部未扫"和"全部重新扫描"按钮 |

## 10. 实施顺序

1. **第一阶段**：基础设施（models, logger, paths, file_categories）
2. **第二阶段**：数据库层（database.py，含 schema 创建、CRUD、search 方法）+ 测试验证
3. **第三阶段**：扫描引擎（scanner, disk_info）+ 写入数据库 + 测试验证
4. **第四阶段**：扫描队列（ScanQueue）设计 + 测试验证（队列串行、取消、进度信号）
5. **第五阶段**：报告导出器（exporter.py，HTML + Markdown 双输出）+ 测试验证
6. **第六阶段**：跨磁盘搜索 UI + UI层（gui/*）绑定业务层 + 批量扫描按钮
7. **第七阶段**：集成测试（端到端扫描→写入→导出HTML→搜索，不启动GUI）

每个阶段完成后，**必须先跑通测试再进入下一阶段**。

## 11. 代码实现中已出现但设计文档未记录的关键细节

本节记录代码中已稳定运行、但前期设计文档未提及的重要实现细节，供后续维护和迭代参考。

### 11.1 切换磁盘时的数据竞争防护

`DetailPanel.set_disk()` 在切换磁盘时，会**主动断开旧 `DetailLoadWorker` 的信号连接**（`loaded` / `error`），防止上一个磁盘的异步查询数据回来后覆盖新磁盘的 UI 状态。

```python
if self._worker and self._worker.isRunning():
    self._worker.loaded.disconnect(self._on_data_loaded)
    self._worker.error.disconnect(self._on_load_error)
```

同时，`_update_visibility()` 在检测到未扫描磁盘时，会：
1. 强制调用 `_switch_tab("概要")` 切回概要页
2. 清空 `tree_widget.clear()`
3. 隐藏统计表格和目录树

### 11.2 目录树懒加载的占位项机制

目录树不使用一次性加载全部数据，而是：
- 首次加载只填充 depth=1 的根目录
- 每个有潜在子目录的节点添加一个占位项：`QTreeWidgetItem(["⏳ 加载中..."])`
- 占位项通过 `setData(0, Qt.UserRole, "__placeholder__")` 标记
- `itemExpanded` 信号触发时，检查 `child(0).data(0, Qt.UserRole) == "__placeholder__"`，如果是则删除占位项并从数据库查询子目录

这种机制避免了文本匹配误判（早期版本用字符串匹配 "加载中..."，修改占位文本后导致展开逻辑失效）。

### 11.3 搜索去重与 NULL 处理

`Database.search()` 使用 `UNION ALL` 合并 directories 和 notable_files 的查询结果，然后在 Python 层用 `(drive_letter, path, name)` 元组去重（`seen = set()`）。同时用 `COALESCE(d.volume_label, '')` 处理 NULL 卷标，避免 `None` 导致的结果列缺失。

### 11.4 清除数据防卡死

`main_window._on_clear_requested()` 在删除扫描数据时：
1. 先调用 `QApplication.processEvents()` 让 UI 更新状态文字
2. `delete_scan_data()` 内部使用单条事务包裹全部删除操作（notable_files → file_categories → directories 分批），减少 WAL fsync 次数
3. 早期版本有 `on_progress` 回调，因频繁回调导致 Qt 事件循环阻塞，已移除

### 11.5 批量扫描深度配置

点击"扫描全部未扫"或"全部重新扫描"按钮时，会弹出 `ScanDialog` 询问扫描深度（默认 5 层），与单盘扫描共用同一对话框组件。

### 11.6 磁盘列表刷新与数据库合并

`main_window._refresh_disk_list()` 的逻辑：
1. 遍历 A-Z 盘符，用 `GetDriveTypeW` 检测在线磁盘
2. 对每个在线磁盘调用 `get_disk_info()` 获取 WMI 信息
3. 与数据库中 `volume_serial` 匹配，若匹配则继承 `id` 和 `scan_time`
4. 调用 `db.upsert_disk(info)` 更新在线状态、容量等字段
5. 最后调用 `self.disk_list.set_disks(disks)` 刷新 UI

这意味着：**即使硬盘当前未接入，只要数据库中有历史记录，就会显示在列表中**（`is_online=False`）。

### 11.7 parent_id 修复机制

`scanner.py` 早期版本使用 `d.id = i + 1` 手动分配 id，与 SQLite AUTOINCREMENT 实际分配的 id 不一致（多次 upsert 后 id 会递增）。修复方案：
1. `insert_directories()` 插入后查询 `path_to_id` 映射
2. 用实际 id 更新所有 `parent_id`
3. 历史错误数据通过 `fix_parent_ids.py` 脚本修复：遍历每个 disk_id，重建 path→id 映射，批量 UPDATE

### 11.8 标题栏按钮顺序

实际 UI 中标题栏按钮从左到右顺序为：
1. 品牌 "💿 DiskScan"
2. 弹性空白
3. "开始扫描"（蓝色主按钮）
4. "扫描全部未扫"（灰色）
5. "全部重新扫描"（灰色）
6. "🔍 搜索"
7. "🔄" 刷新

这与早期设计文档中"搜索在扫描按钮左侧"的设想不同。
