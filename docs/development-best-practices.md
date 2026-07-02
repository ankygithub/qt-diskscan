# Windows 桌面程序开发最佳实践（DiskScan 项目经验总结）

> 基于 DiskScan（PySide6 + SQLite + PyInstaller）项目从需求讨论到最终发布的完整开发过程总结。

---

## 一、项目背景

DiskScan 是一个 Windows 磁盘空间分析桌面工具，核心技术栈：

- **GUI 框架**：PySide6（Qt for Python）
- **数据存储**：SQLite3（单文件嵌入式数据库）
- **打包工具**：PyInstaller（单文件 .exe）
- **测试框架**：pytest
- **开发环境**：Windows 10

项目从最初的需求讨论逐步迭代，经历了多轮功能开发、bug 修复和优化。以下是从中提炼的**完整开发流程**和**避坑指南**。

---

## 二、四阶段开发流程

### 阶段一：需求讨论与分析（明确问题）

#### 实践要点

1. **从真实问题出发，而非假设功能**
   - 本项目的起点是"分析日志报错和程序退出原因"，而非"我想做一个磁盘扫描工具"
   - 先解决最痛的点，再逐步扩展功能边界

2. **用具体场景验证需求**
   - 提出需求时，用**具体路径和数据**说明（如"扫描 K:\\ 到 depth=2"）
   - 讨论方案时，明确**预期行为 vs 实际行为**

3. **明确"不做"的边界**
   - 哪些场景不做？哪些情况不处理？
   - 例如：本项目中"只支持 Windows（因为依赖 GetVolumeInformationW 等 Win32 API）"

4. **先写设计文档，后写代码**
   - 对于复杂功能（如忽略机制），先出设计方案，用户确认后再编码
   - 文档包含：背景、目标、数据流、接口定义、异常处理

---

### 阶段二：架构设计与编码（谨慎实施）

#### 2.1 项目结构组织

```
project/
├── main.py                    # 入口
├── version.txt                # 版本号（供打包脚本读取）
├── requirements.txt           # 依赖
├── build_release.py           # 编译打包脚本
├── .gitignore                 # 忽略规则
├── README.md
├── diskscan/                  # 核心引擎（纯逻辑，无 UI）
│   ├── database.py            # 数据库操作
│   ├── scanner.py             # 扫描器
│   ├── models.py              # 数据模型
│   ├── exporter.py            # 报告导出
│   ├── ignore_config.py       # 配置文件管理
│   ├── logger.py              # 日志
│   ├── disk_info.py           # 磁盘信息获取
│   └── paths.py               # 路径常量
├── gui/                       # 界面层
│   ├── main_window.py         # 主窗口
│   ├── disk_list_panel.py     # 磁盘列表
│   ├── detail_panel.py        # 详情面板
│   ├── scan_dialog.py         # 扫描对话框
│   ├── search_dialog.py       # 搜索对话框
│   ├── scan_worker.py         # 扫描工作线程
│   └── scan_queue.py          # 扫描队列
├── tests/                     # 测试用例
└── example/                   # 示例和输出样例
```

**设计原则**：
- **分层隔离**：`diskscan/` 是纯逻辑层，`gui/` 是界面层，两者通过信号/接口交互
- **配置外置**：忽略规则、版本号等从文件读取，而非硬编码
- **路径兼容**：同时支持开发环境（源码运行）和打包环境（exe 运行）

#### 2.2 跨线程设计（GUI 响应不卡顿的关键）

**最佳实践**：
- 所有 I/O 操作（磁盘扫描、数据库读写）必须放在**工作线程**中
- 主线程只负责 UI 渲染和事件响应
- 工作线程通过 `QThread` + `pyqtSignal` 向主线程汇报进度
- 信号**必须节流**（如 500ms 间隔），否则大量信号会拖垮 UI

```python
# 不好的做法：每扫描一个目录都发信号
self.progress.emit(f"正在扫描: {path}")  # 太频繁

# 好的做法：按时间间隔发信号
if time.time() - self._last_emit > 0.5:
    self.progress.emit(f"正在扫描: {path}")
    self._last_emit = time.time()
```

#### 2.3 数据库设计（SQLite 注意事项）

**Schema 设计要点**：
- 外键约束显式启用：`PRAGMA foreign_keys = ON`
- 使用 WAL 模式：`PRAGMA journal_mode=WAL`，提升并发性能
- 设置 busy_timeout：`PRAGMA busy_timeout = 60000`（60秒），避免 "database is locked"
- 版本迁移：保留 `_migrate_schema()` 方法，兼容旧版本数据库

---

### 阶段三：测试验证（用真实场景检验）

#### 3.1 测试策略

| 测试类型 | 方法 | 本项目示例 |
|---------|------|----------|
| 单元测试 | pytest 测试单个函数/类 | `test_database.py` 测试 CRUD |
| 集成测试 | 模拟完整流程 | `test_integration.py` 端到端扫描 |
| 场景测试 | 用真实数据验证 | 扫描 K:\\ 盘 depth=2，验证目录结构 |
| 边界测试 | 极端输入 | 空目录、深度=0、超长路径、符号链接循环 |

#### 3.2 关键测试场景

**必须验证的场景**：
1. **符号链接循环** — 创建循环 symlink，验证不会死循环
2. **盘符变化** — 移动硬盘从 D: 换到 E:，验证数据不丢失
3. **离线磁盘** — 拔掉已扫描的移动硬盘，验证仍可查看数据
4. **忽略目录** — 扫描含 `node_modules` 的项目，验证黑盒统计正确
5. **大量文件** — 百万级文件目录，验证内存和性能

#### 3.3 调试技巧

- **日志先行**：在关键路径（扫描开始、目录插入、错误）加日志
- **每次启动清空日志**：避免新旧日志混杂
- **用具体参数复现**："扫描 K:\\ depth=2" 而非"扫描大目录"

---

### 阶段四：打包与发布（最后一公里）

#### 4.1 PyInstaller 打包流程

```python
# build_release.py 核心逻辑
# 1. 读取 version.txt
# 2. PyInstaller 编译: --onefile --noconsole --collect-all PySide6
# 3. 创建空数据库（仅 schema，无扫描数据）
# 4. 复制默认配置文件
# 5. 输出到 release/v{version}/
```

**关键参数**：
- `--noconsole`：隐藏控制台窗口（GUI 程序必备）
- `--collect-all PySide6`：确保 Qt 资源完整打包
- `sys.frozen` 检测：运行时区分源码模式和打包模式，调整路径

#### 4.2 打包后验证清单

- [ ] 双击 exe 能正常启动，无 PowerShell 弹窗
- [ ] 首次启动自动创建 data/ 目录和空数据库
- [ ] 扫描磁盘时无终端窗口闪烁
- [ ] 离线磁盘拔出后仍可正常查看数据
- [ ] 导出报告功能正常
- [ ] 搜索功能正常

---

## 三、坑点总结与避坑指南

### 🔴 数据库层（SQLite）

#### 坑 1：AUTOINCREMENT 序列不重置

**现象**：删除旧数据后重新插入，新 id 不是从 1 开始，导致手动分配的临时 id 与实际 id 不匹配。

**根因**：SQLite `AUTOINCREMENT` 的序列号在删除记录后不会重置。

**错误代码**：
```python
# 错误：用 i+1 作为临时 parent_id
for i, dir_info in enumerate(flat_dirs):
    dir_info.id = i + 1
    dir_info.parent_id = i  # 可能与实际 AUTOINCREMENT id 不一致！
```

**正确做法**：
```python
# 先插入，parent_id 设为 NULL
cursor.execute("INSERT INTO directories (name, parent_id, ...) VALUES (?, NULL, ...)")
# 插入完成后，用 path_to_id 映射 UPDATE 正确的 parent_id
cursor.execute("UPDATE directories SET parent_id=? WHERE id=?", (real_parent_id, dir_id))
```

#### 坑 2：外键约束失败

**现象**：`FOREIGN KEY constraint failed` 在 `insert_directories` 时触发。

**根因**：`directories` 表有 `parent_id INTEGER REFERENCES directories(id)` 和 `disk_id INTEGER NOT NULL REFERENCES disks(id)`。如果 parent_id 指向不存在的记录，或 disk_id 错误，就会失败。

**解决方案**：
- 插入目录前，确保磁盘记录已存在
- 使用 `path_to_id` 映射表，将临时 id 替换为真实 id
- 对于 `file_categories` 和 `notable_files`，同样需要做 id 映射替换

#### 坑 3：SQLite 不支持 `DELETE ... LIMIT`

**现象**：执行 `DELETE FROM table LIMIT 1000` 报错。

**根因**：SQLite 不支持 `DELETE` 带 `LIMIT` 子句。

**正确写法**：
```sql
DELETE FROM directories WHERE rowid IN (
    SELECT rowid FROM directories WHERE disk_id = ? LIMIT ?
)
```

#### 坑 4：数据库连接线程安全

**现象**：跨线程使用数据库连接，出现 "database is locked" 或段错误。

**根因**：SQLite 连接对象不是线程安全的，必须在**创建它的线程中使用**。

**解决方案**：
- 主线程的连接只用于 UI 查询
- 扫描线程自己创建独立的连接
- 设置 `busy_timeout = 60000` 作为兜底

---

### 🔴 扫描逻辑层

#### 坑 5：符号链接循环导致无限递归

**现象**：扫描某些目录时程序卡死或栈溢出。

**根因**：目录中存在循环的符号链接（如 A/link → B，B/link → A）。

**解决方案**：
```python
visited_real_paths = set()

def walk(path):
    real = os.path.realpath(path)
    if real in visited_real_paths:
        return  # 检测到循环，停止递归
    visited_real_paths.add(real)
    # ... 继续扫描
```

#### 坑 6：忽略目录的根目录误判

**现象**：根目录本身被当作忽略目录处理。

**根因**：最初用 `depth > 0` 判断是否可忽略，但根目录深度为 0。

**正确判断**：
```python
if entry.name in ignore_names and str(current_path) != root_path:
    # 忽略该目录，黑盒统计
```

#### 坑 7：盘符变化导致数据丢失

**现象**：移动硬盘从 D: 换到 E: 口后，之前的扫描数据不见了。

**根因**：用 drive_letter 作为磁盘唯一标识，盘符变化后匹配失败。

**解决方案**：
- 用 **volume serial number**（卷序列号）作为唯一标识
- 扫描前先读取序列号：`GetVolumeInformationW`
- 匹配时优先 serial，serial 匹配成功则自动更新 drive_letter

```python
# 优先通过 volume_serial 匹配（盘符可能变化），再回退到 drive_letter
existing = next((d for d in disks if d.volume_serial == vol_serial), None)
if existing:
    if existing.drive_letter != new_letter:
        db.conn.execute("UPDATE disks SET drive_letter=? WHERE id=?", (new_letter, existing.id))
        db.conn.commit()
```

#### 坑 8：卷标丢失

**现象**：搜索结果显示部分磁盘没有卷标。

**根因**：新建磁盘记录时 `volume_label=""`，后续没有更新。

**解决方案**：扫描时主动读取卷标并补全：
```python
if vol_label:
    db.conn.execute("UPDATE disks SET volume_label=? WHERE id=? AND volume_label=''",
                    (vol_label, disk_id))
    db.conn.commit()
```

---

### 🔴 GUI 层（PySide6）

#### 坑 9：QTreeWidget 子项不可见

**现象**：使用 QTreeWidget 显示磁盘列表时，子项（磁盘卡片）无法正确显示，展开箭头、缩进异常。

**根因**：QTreeWidget 的默认样式和布局限制，复杂自定义项容易出问题。

**解决方案**：用 `QVBoxLayout` + `QScrollArea` 替代：
```python
scroll = QScrollArea()
scroll.setWidgetResizable(True)
container = QWidget()
layout = QVBoxLayout(container)
layout.setSpacing(4)
layout.setContentsMargins(8, 8, 8, 8)
# 每个磁盘卡片作为一个 QWidget 添加到 layout
```

#### 坑 10：离线磁盘 `setEnabled(False)` 导致无法交互

**现象**：离线磁盘卡片变灰且完全无法点击，用户无法查看已扫描的数据。

**根因**：在 `_update_style` 中对整个卡片调用 `setEnabled(False)`，禁用了所有交互。

**正确做法**：
- 卡片保持可点击（用于查看详情）
- 仅在**右键菜单**中对特定操作禁用（扫描、打开资源管理器）
- 视觉区分：灰色文字 + 灰色状态标签

#### 坑 11：进度信号未节流导致 UI 卡顿

**现象**：扫描大量文件时 UI 完全卡死。

**根因**：每扫描一个文件/目录都发送进度信号，主线程被信号淹没。

**解决方案**：限制信号频率：
```python
self._last_emit = 0

def _throttled_emit(self, msg):
    now = time.time()
    if now - self._last_emit >= 0.5:
        self.progress.emit(msg)
        self._last_emit = now
```

---

### 🔴 系统交互层

#### 坑 12：subprocess 调用 PowerShell 弹出终端窗口

**现象**：运行 exe 时，每次获取磁盘信息都会闪过一个 PowerShell 黑框。

**根因**：`subprocess.run(["powershell", ...])` 没有隐藏窗口参数。

**解决方案**：
```python
subprocess.run(
    ["powershell", "-Command", "..."],
    creationflags=subprocess.CREATE_NO_WINDOW
)
```

#### 坑 13：盘符路径格式不统一

**现象**：路径中出现 `C::\`（双冒号）导致 `os.scandir` 失败。

**根因**：用户输入 `"C:"` 时直接拼接 `"C:\\"`，未去除已有冒号。

**解决方案**：统一标准化处理：
```python
drive_letter = drive_letter.rstrip(":\\") + ":"
root_path = f"{drive_letter}\\"
```

#### 坑 14：目录检测未包含符号链接

**现象**：某些符号链接指向的目录被当作文件处理。

**根因**：仅用 `entry.is_dir()` 判断，未考虑符号链接。

**解决方案**：
```python
if entry.is_dir() or entry.is_symlink():
    # 作为目录处理
```

---

### 🔴 打包发布层

#### 坑 15：PyInstaller 打包后路径错误

**现象**：exe 运行时找不到 `data/` 目录或配置文件。

**根因**：开发时路径基于 `__file__`，但打包后 `__file__` 指向临时解压目录。

**解决方案**：
```python
if getattr(sys, "frozen", False):
    _PROJECT_ROOT = os.path.dirname(sys.executable)
else:
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
```

#### 坑 16：Release 包包含开发时的扫描数据

**现象**：用户下载 release 后打开，发现已有不明磁盘数据。

**根因**：打包时直接复制了开发用的 `data/diskscan.db`。

**解决方案**：打包脚本中**创建空数据库**（仅 schema），而非复制开发数据库。

---

## 四、核心开发原则

### 1. 数据完整性优先
- 磁盘用序列号标识，而非盘符
- 外键约束必须保证引用存在
- 数据库操作失败时回滚，不留下脏数据

### 2. 用户数据永不丢失
- 删除磁盘记录前，先删除关联的目录数据（避免外键失败）
- 离线磁盘的数据保留在数据库中，随时可以查看
- 配置文件（忽略规则）不存在时自动生成默认值

### 3. 界面响应优先
- I/O 不阻塞主线程
- 信号节流
- 长时间操作提供进度反馈

### 4. 防御性编程
- 每个外部 API 调用（Win32、文件系统）都包 try/except
- 路径标准化处理
- 循环引用检测

### 5. 可维护性
- 配置外置（JSON 文件）
- 版本号独立文件
- 设计文档与代码同步

---

## 五、快速参考：Checklist

### 编码前
- [ ] 是否先写了设计文档？
- [ ] 需求边界是否明确（支持什么、不支持什么）？
- [ ] 数据模型是否考虑了异常情况和边界条件？

### 编码中
- [ ] 数据库连接是否在正确线程中使用？
- [ ] 路径处理是否统一标准化？
- [ ] 递归函数是否有终止条件和循环检测？
- [ ] 配置是否外置（非硬编码）？

### 测试时
- [ ] 是否用真实场景验证（具体磁盘、具体路径）？
- [ ] 边界条件是否覆盖（空目录、循环链接、离线磁盘）？
- [ ] 日志是否足够详细，能定位问题？

### 打包前
- [ ] 是否创建了空数据库（无开发数据）？
- [ ] 是否测试了 exe 独立运行（复制到新目录）？
- [ ] 是否验证了无终端窗口闪烁？
- [ ] 首次启动是否能自动创建必要文件？

---

## 六、版本演进记录

| 版本 | 里程碑 | 关键改进 |
|------|--------|---------|
| 初始 | 基础磁盘扫描 | 目录树、文件大小统计 |
| 迭代 | 忽略机制 | 可配置跳过 `node_modules` 等目录 |
| 迭代 | 离线磁盘 | 拔掉硬盘后仍可查看数据 |
| 迭代 | 盘符变化处理 | volume_serial 优先匹配 |
| 迭代 | 搜索与导出 | 跨磁盘搜索、HTML/Markdown 报告 |
| v1.0 | Release 发布 | PyInstaller 单文件 exe |

---

> 本文档随项目持续更新。遇到新问题、踩新坑时，应同步补充到对应章节。
