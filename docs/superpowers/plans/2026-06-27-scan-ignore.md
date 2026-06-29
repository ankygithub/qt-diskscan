# 扫描忽略机制实现计划

> **Goal:** 引入可配置目录忽略机制，遇到规则目录时停止递归、黑盒统计大小，并在 UI/报告中以特殊标识展示。

**Architecture:** 配置文件驱动 (`data/scan_ignore.json`) -> 扫描引擎 `walk_recursive` 短路 -> 数据模型标记 `is_ignored` -> 数据库 Schema 扩展 -> UI/报告差异化展示

**Tech Stack:** Python 3.13, PySide6, SQLite, pytest

---

### Task 1: 配置加载模块 `diskscan/ignore_config.py`

**Files:**
- Create: `diskscan/ignore_config.py`
- Test: `tests/test_ignore_config.py`

- [ ] **Step 1: 写测试** — 验证默认配置生成、自定义配置加载、路径解析

```python
import json
import os
import tempfile
from diskscan.ignore_config import load_ignore_config, DEFAULT_IGNORE_NAMES, ensure_default_config

def test_ensure_default_config_creates_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "scan_ignore.json")
        assert not os.path.exists(path)
        names = ensure_default_config(path)
        assert os.path.exists(path)
        assert "node_modules" in names
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["version"] == 1
        assert any(r["name"] == "node_modules" for r in data["rules"])

def test_load_custom_config():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "scan_ignore.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "rules": [{"name": "custom_dir", "description": "test"}]}, f)
        names = load_ignore_config(path)
        assert names == {"custom_dir"}
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/test_ignore_config.py -v`
Expected: ModuleNotFoundError / function not defined

- [ ] **Step 3: 实现配置模块**

```python
"""扫描忽略配置加载 — 管理 data/scan_ignore.json"""

import json
import os
from pathlib import Path
from typing import set

logger = logging.getLogger("ignore_config")

DEFAULT_IGNORE_NAMES = {
    # JS包管理
    "node_modules", ".pnpm-store", ".yarn", ".yarn-cache", ".npm",
    # Java构建
    ".m2", ".gradle", "build", "target",
    # Python
    "__pycache__", ".venv", "venv", ".tox", ".pytest_cache", ".mypy_cache",
    # 版本控制
    ".git", ".svn", ".hg",
    # IDE
    ".idea", ".vscode", ".vs",
    # 缓存/临时
    ".cache", ".next", ".nuxt", ".parcel-cache", ".turbo",
    # 通用构建输出
    "dist", "out", "Debug", "Release",
}

DEFAULT_CONFIG = {
    "version": 1,
    "rules": [
        {"name": name, "description": ""}
        for name in sorted(DEFAULT_IGNORE_NAMES)
    ],
}


def ensure_default_config(config_path: str | Path) -> set[str]:
    """如果配置文件不存在，生成默认配置并返回规则名集合。"""
    config_path = Path(config_path)
    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        logger.info("生成默认忽略配置: %s", config_path)
    return load_ignore_config(config_path)


def load_ignore_config(config_path: str | Path) -> set[str]:
    """加载配置文件，返回忽略目录名集合。"""
    config_path = Path(config_path)
    with open(config_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    names = {r["name"] for r in data.get("rules", [])}
    logger.debug("加载忽略规则: %d rules", len(names))
    return names
```

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/test_ignore_config.py -v`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add diskscan/ignore_config.py tests/test_ignore_config.py
git commit -m "feat: add scan ignore config loader"
```

---

### Task 2: 数据模型扩展 `diskscan/models.py`

**Files:**
- Modify: `diskscan/models.py`
- Test: `tests/test_scanner.py`（已有，补充 is_ignored 断言）

- [ ] **Step 1: 修改 DirectoryInfo**

在 `DirectoryInfo` 末尾增加字段：

```python
    is_ignored: bool = False
```

- [ ] **Step 2: Commit**

```bash
git add diskscan/models.py
git commit -m "feat(models): add is_ignored to DirectoryInfo"
```

---

### Task 3: 数据库层扩展 `diskscan/database.py`

**Files:**
- Modify: `diskscan/database.py`
- Test: `tests/test_database.py`, `tests/test_integration.py`

- [ ] **Step 1: Schema 迁移与兼容**

`_create_schema` 末尾增加列存在性检查和迁移：

```python
    def _migrate_schema(self):
        """兼容旧数据库：添加 is_ignored 列。"""
        cursor = self.conn.execute("PRAGMA table_info(directories)")
        columns = {row[1] for row in cursor.fetchall()}
        if "is_ignored" not in columns:
            self.conn.execute(
                "ALTER TABLE directories ADD COLUMN is_ignored INTEGER NOT NULL DEFAULT 0")
            self.conn.commit()
            logger.info("数据库迁移: directories 表增加 is_ignored 列")
```

在 `__init__` 中 `_create_schema()` 后调用 `_migrate_schema()`。

同时修改 `_create_schema` 中的 `directories` 表定义，新增 `is_ignored`：

```sql
CREATE TABLE IF NOT EXISTS directories (
    ...
    dir_count INTEGER NOT NULL,
    is_ignored INTEGER NOT NULL DEFAULT 0
);
```

- [ ] **Step 2: 插入与查询更新**

`insert_directories` 中 INSERT 语句增加 `is_ignored`：

```python
"INSERT INTO directories (disk_id, parent_id, name, path, depth, "
"total_size, file_count, dir_count, is_ignored) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
[(d.disk_id, None, d.name, d.path, d.depth,
  d.total_size, d.file_count, d.dir_count, int(d.is_ignored)) for d in directories]
```

`get_disk_directories` 的 SELECT 增加 `is_ignored` 解析：

```python
results.append(DirectoryInfo(
    id=r[0], disk_id=r[1], parent_id=r[2], name=r[3],
    path=r[4], depth=r[5], total_size=r[6],
    file_count=r[7], dir_count=r[8],
    is_ignored=bool(r[9]) if len(r) > 9 else False,
))
```

注意旧数据库查询时列数可能为 9（无 is_ignored），需要兼容。

- [ ] **Step 3: 写/更新测试**

在 `tests/test_database.py` 增加：

```python
def test_get_disk_directories_with_is_ignored():
    from diskscan.database import Database
    from diskscan.models import DiskInfo, DirectoryInfo
    db = Database(":memory:")
    disk = DiskInfo(volume_label="T", drive_letter="T:", drive_type="Fixed",
                    total_size=100, used_size=50, volume_serial="T001")
    disk_id, _ = db.upsert_disk(disk)
    dirs = [
        DirectoryInfo(disk_id=disk_id, name="root", path="T:\\root", depth=0,
                      total_size=100, file_count=1, dir_count=1, is_ignored=False),
        DirectoryInfo(disk_id=disk_id, name="node_modules", path="T:\\root\\node_modules",
                      depth=1, total_size=50, file_count=0, dir_count=0, is_ignored=True),
    ]
    db.insert_directories(disk_id, dirs, [], [])
    fetched = db.get_disk_directories(disk_id)
    assert len(fetched) == 2
    ignored = next(d for d in fetched if d.name == "node_modules")
    assert ignored.is_ignored is True
    normal = next(d for d in fetched if d.name == "root")
    assert normal.is_ignored is False
    db.close()
```

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/test_database.py tests/test_integration.py -v`
Expected: all passed

- [ ] **Step 5: Commit**

```bash
git add diskscan/database.py tests/test_database.py
git commit -m "feat(database): add is_ignored column and migration"
```

---

### Task 4: 扫描引擎集成 `diskscan/scanner.py`

**Files:**
- Modify: `diskscan/scanner.py`
- Test: `tests/test_scanner.py`, `tests/test_integration.py`

- [ ] **Step 1: 导入与加载配置**

在 `scanner.py` 顶部增加导入：

```python
from .ignore_config import load_ignore_config, ensure_default_config
from .paths import DATA_DIR
```

在 `scan_disk` 函数开头加载忽略规则：

```python
    ignore_config_path = os.path.join(DATA_DIR, "scan_ignore.json")
    ignore_names = ensure_default_config(ignore_config_path)
```

- [ ] **Step 2: walk_recursive 中增加忽略判断**

在遍历子项的 `entry.is_dir()` 分支中，先判断目录名是否在忽略规则中：

```python
                if entry.is_dir(follow_symlinks=True):
                    if entry.name in SKIP_DIRS:
                        continue
                    # 忽略目录：黑盒统计，不递归
                    if entry.name in ignore_names and depth > 0:
                        try:
                            ignored_size = entry.stat(follow_symlinks=True).st_size
                        except OSError:
                            ignored_size = 0
                        dir_info = DirectoryInfo(
                            disk_id=disk_id, parent_id=parent_id, name=entry.name,
                            path=entry.path, depth=depth + 1,
                            total_size=ignored_size, file_count=0, dir_count=0,
                            is_ignored=True,
                        )
                        flat_dirs.append(dir_info)
                        total_size += ignored_size
                        dir_count += 1
                        continue
                    dir_count += 1
                    sub = walk_recursive(Path(entry.path), depth + 1, None)
```

注意：忽略目录的 `depth` 应该是当前子目录的 depth（即 `depth + 1`），`parent_id` 是当前目录的 parent_id（后续会被 path_to_id 映射修正）。`dir_count += 1` 是因为父目录需要计数这个被忽略的子目录。

等等，这里有个问题：当前 `walk_recursive` 返回的是当前目录的统计信息（total_size, file_count, dir_count, type_dist）。如果我们在遍历 `entries` 时遇到忽略目录，需要把这个忽略目录的大小加到当前目录的 total_size，把忽略目录本身算作当前目录的一个子目录（dir_count += 1）。

但原代码中：
```python
                if entry.is_dir(follow_symlinks=True):
                    if entry.name in SKIP_DIRS:
                        continue
                    dir_count += 1
                    sub = walk_recursive(Path(entry.path), depth + 1, None)
                    total_size += sub[0]
                    file_count += sub[1]
                    dir_count += sub[2]
```

这里 `dir_count += 1` 是计数这个子目录本身。如果忽略，我们同样需要 `dir_count += 1`（计数忽略目录本身），并 `total_size += ignored_size`。

所以忽略逻辑应该替换掉原来的递归调用：

```python
                    if entry.name in ignore_names and depth > 0:
                        try:
                            ignored_size = entry.stat(follow_symlinks=True).st_size
                        except OSError:
                            ignored_size = 0
                        dir_info = DirectoryInfo(
                            disk_id=disk_id, parent_id=parent_id, name=entry.name,
                            path=entry.path, depth=depth + 1,
                            total_size=ignored_size, file_count=0, dir_count=0,
                            is_ignored=True,
                        )
                        flat_dirs.append(dir_info)
                        total_size += ignored_size
                        dir_count += 1
                        continue
```

但这里 `parent_id` 是 `walk_recursive` 的参数，对于 depth=0 的根目录，parent_id=None。对于 depth=1 的子目录，parent_id 传入的是 None（后续通过 path_to_id 修正）。所以忽略目录的 parent_id 也传 None 即可。

- [ ] **Step 3: 写测试**

在 `tests/test_scanner.py` 增加：

```python
def test_scan_ignores_configured_dirs(tmp_path):
    from diskscan.scanner import scan_disk
    from diskscan.database import Database
    from diskscan.ignore_config import ensure_default_config
    import os

    db = Database(":memory:")
    # 准备临时目录结构
    root = tmp_path / "testdisk"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("hello")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "big").mkdir()
    (root / "node_modules" / "big" / "file.bin").write_bytes(b"x" * 1000)

    # 确保配置文件包含 node_modules
    config_path = os.path.join(str(tmp_path), "scan_ignore.json")
    ensure_default_config(config_path)

    result = scan_disk(str(root), max_depth=5, large_file_threshold_mb=50,
                       skip_system_dirs=True, db=db)

    dirs = db.get_disk_directories(result.disk_id)
    names = {d.name for d in dirs}
    assert "node_modules" in names
    ignored = next(d for d in dirs if d.name == "node_modules")
    assert ignored.is_ignored is True
    assert ignored.file_count == 0
    assert ignored.dir_count == 0
    # 父目录 src 不应该把 node_modules 内部的文件算进去
    src_dir = next(d for d in dirs if d.name == "src")
    assert src_dir.file_count == 1  # 只有 main.py
    db.close()
```

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/test_scanner.py tests/test_integration.py -v`
Expected: all passed

- [ ] **Step 5: Commit**

```bash
git add diskscan/scanner.py tests/test_scanner.py
git commit -m "feat(scanner): integrate ignore config into walk_recursive"
```

---

### Task 5: 报告导出 `diskscan/exporter.py`

**Files:**
- Modify: `diskscan/exporter.py`

- [ ] **Step 1: HTML 目录树加忽略标识**

在 `_html_details_tree` 中，渲染目录项时判断 `is_ignored`：

```python
if getattr(d, "is_ignored", False):
    name_html = f'<span class="dir-name ignored-dir">{_escape(d.name)} 🚫</span>'
else:
    name_html = f'<span class="dir-name">{_escape(d.name)}</span>'
```

在 `_html_summary_table` 中也添加类似判断。

同时增加 CSS：

```css
.ignored-dir { color: #9e9e9e; font-style: italic; }
```

- [ ] **Step 2: Markdown 加忽略标识**

在 Markdown 目录树渲染处：

```python
if getattr(d, "is_ignored", False):
    name = f"{d.name} (已忽略)"
else:
    name = d.name
```

- [ ] **Step 3: Commit**

```bash
git add diskscan/exporter.py
git commit -m "feat(exporter): mark ignored dirs in HTML and Markdown reports"
```

---

### Task 6: UI 目录树 `gui/detail_panel.py`

**Files:**
- Modify: `gui/detail_panel.py`

- [ ] **Step 1: 目录树节点差异化展示**

在 `_load_detail_data` 中填充根目录时：

```python
for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
    display_name = f"📁 {d.name}"
    if getattr(d, "is_ignored", False):
        display_name += " 🚫"
    item = QTreeWidgetItem([display_name, _fmt_size(d.total_size), str(d.file_count)])
    if getattr(d, "is_ignored", False):
        item.setForeground(0, QColor("#9e9e9e"))
        item.setToolTip(0, "已忽略：仅统计总大小，未递归扫描子内容")
        # 不可展开
    else:
        placeholder = QTreeWidgetItem(["⏳ 加载中...", "", ""])
        placeholder.setData(0, Qt.UserRole, "__placeholder__")
        item.addChild(placeholder)
```

在 `_on_tree_expand` 中同样处理子目录：

```python
for d in sorted(children, key=lambda x: x.total_size, reverse=True):
    display_name = f"📁 {d.name}"
    if getattr(d, "is_ignored", False):
        display_name += " 🚫"
    child = QTreeWidgetItem([display_name, _fmt_size(d.total_size), str(d.file_count)])
    if getattr(d, "is_ignored", False):
        child.setForeground(0, QColor("#9e9e9e"))
        child.setToolTip(0, "已忽略：仅统计总大小，未递归扫描子内容")
    else:
        has_children = any(dd.parent_id == d.id for dd in dirs)
        if has_children:
            ph = QTreeWidgetItem(["⏳ 加载中...", "", ""])
            ph.setData(0, Qt.UserRole, "__placeholder__")
            child.addChild(ph)
    item.addChild(child)
```

需要导入 `QColor`：

```python
from PySide6.QtGui import QColor
```

- [ ] **Step 2: Commit**

```bash
git add gui/detail_panel.py
git commit -m "feat(ui): gray out ignored dirs with tooltip in tree"
```

---

### Task 7: 启动加载配置 `gui/main_window.py`

**Files:**
- Modify: `gui/main_window.py`

- [ ] **Step 1: 启动时确保配置文件存在**

在 `MainWindow.__init__` 中，初始化数据库后加载配置：

```python
from diskscan.ignore_config import ensure_default_config
from diskscan.paths import DATA_DIR

# ...
self._ignore_names = ensure_default_config(os.path.join(DATA_DIR, "scan_ignore.json"))
```

- [ ] **Step 2: Commit**

```bash
git add gui/main_window.py
git commit -m "feat(main_window): ensure ignore config on startup"
```

---

### Task 8: 全局测试回归

- [ ] **Step 1: 运行全部测试**

Run: `pytest tests/ -v`
Expected: all passed

- [ ] **Step 2: Commit（如测试通过）**

```bash
git commit -m "test: verify all tests pass after ignore feature"
```

---

## Self-Review Checklist

- [x] **Spec coverage:** 配置文件、扫描引擎、数据模型、数据库、UI、报告、测试均有对应 Task
- [x] **Placeholder scan:** 无 TBD/TODO，所有步骤含代码
- [x] **Type consistency:** `is_ignored` 在 models.py (bool)、database.py (int 0/1)、scanner.py (bool)、UI (bool getattr) 中一致
