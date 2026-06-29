# 扫描忽略机制设计文档

## 1. 背景与目标

扫描磁盘时，大量开发依赖目录（如 `node_modules`、`.gradle`）会拖慢扫描速度且对分析磁盘使用意义不大。本设计引入**可配置忽略机制**：

- 遇到忽略目录时，**停止递归**，仅记录该目录本身的路径和总占用空间（通过 `os.stat()`）
- 不收集其内部的子目录、文件、类型分布、大文件等信息
- 在 UI 和报告中以**特殊标识**提示用户该目录被忽略

## 2. 配置文件

### 2.1 路径与格式

- **路径**：`data/scan_ignore.json`
- **格式**：JSON，启动时读取；若不存在则自动生成默认配置
- **结构**：

```json
{
  "version": 1,
  "rules": [
    {"name": "node_modules", "description": "JS依赖目录"},
    {"name": ".pnpm-store", "description": "pnpm存储目录"},
    {"name": ".git", "description": "Git仓库"}
  ]
}
```

### 2.2 默认规则

| 类别 | 规则名 | 说明 |
|------|--------|------|
| JS包管理 | `node_modules` | npm/yarn依赖 |
| | `.pnpm-store` | pnpm存储 |
| | `.yarn` | yarn配置/缓存 |
| | `.yarn-cache` | yarn缓存 |
| | `.npm` | npm缓存 |
| Java构建 | `.m2` | Maven本地仓库 |
| | `.gradle` | Gradle缓存 |
| | `build` | Gradle构建输出 |
| | `target` | Maven构建输出 |
| Python | `__pycache__` | 字节码缓存 |
| | `.venv` | 虚拟环境 |
| | `venv` | 虚拟环境 |
| | `.tox` | tox测试环境 |
| | `.pytest_cache` | pytest缓存 |
| | `.mypy_cache` | mypy缓存 |
| 版本控制 | `.git` | Git仓库 |
| | `.svn` | SVN仓库 |
| | `.hg` | Mercurial仓库 |
| IDE/编辑器 | `.idea` | JetBrains配置 |
| | `.vscode` | VS Code配置 |
| | `.vs` | Visual Studio配置 |
| 缓存/临时 | `.cache` | 通用缓存 |
| | `.next` | Next.js构建输出 |
| | `.nuxt` | Nuxt构建输出 |
| | `.parcel-cache` | Parcel缓存 |
| | `.turbo` | Turborepo缓存 |
| 通用构建输出 | `dist` | 构建产物 |
| | `out` | 构建产物 |
| | `Debug` | 调试构建 |
| | `Release` | 发布构建 |

### 2.3 加载逻辑

1. 启动时检查 `data/scan_ignore.json` 是否存在
2. 不存在：写入默认配置后加载
3. 存在：直接加载，以用户修改后的内容为准
4. 解析 `rules` 列表，提取所有 `name` 字段，去重后转为 `set` 用于 O(1) 匹配
5. 规则按**目录名精确匹配**（如 `node_modules` 匹配任何层级的 `node_modules`）

## 3. 扫描引擎修改

### 3.1 核心逻辑

在 `scanner.py` 的 `walk_recursive` 中，进入目录后、遍历子项前，判断当前目录名是否在忽略规则中：

```python
if entry.name in ignore_names:
    # 黑盒统计：获取目录总大小，但不递归
    try:
        total_size = os.stat(entry.path, follow_symlinks=True).st_size
    except OSError:
        total_size = 0
    dir_info = DirectoryInfo(
        disk_id=disk_id, parent_id=parent_id, name=entry.name,
        path=entry.path, depth=depth, total_size=total_size,
        file_count=0, dir_count=0, is_ignored=True,
    )
    flat_dirs.append(dir_info)
    return total_size, 0, 0, {}
```

### 3.2 边界处理

- **根目录不被忽略**：即使根目录名匹配规则（如某盘根目录叫 `build`），也不触发忽略，确保扫描能进行
- **符号链接**：忽略判断在 `os.scandir` 循环中进行，对已解析真实路径的目录同样生效
- **与 `SKIP_DIRS` 的关系**：`SKIP_DIRS`（`$RECYCLE.BIN` 等）是系统级完全跳过（不记录）；忽略机制是用户级记录但不展开。两者独立并存

## 4. 数据模型与数据库

### 4.1 DirectoryInfo 扩展

```python
@dataclass
class DirectoryInfo:
    disk_id: int
    name: str
    path: str
    depth: int
    total_size: int
    file_count: int
    dir_count: int
    parent_id: Optional[int] = None
    id: Optional[int] = None
    is_ignored: bool = False  # 新增
```

### 4.2 数据库 Schema 变更

`directories` 表增加字段：

```sql
ALTER TABLE directories ADD COLUMN is_ignored INTEGER NOT NULL DEFAULT 0;
```

所有查询接口默认返回该字段。

## 5. UI 展示

### 5.1 目录树节点

- **文字颜色**：灰色（`#9e9e9e`）
- **图标**：左侧增加 🚫 SVG 图标（16x16），与文件夹图标并列
- **Tooltip**：`已忽略：仅统计总大小，未递归扫描子内容`
- **展开行为**：忽略目录无子节点，不可展开（或展开后显示空）

### 5.2 详情页概览

- 磁盘空间统计中，`total_size` 包含忽略目录的大小（黑盒统计已计入）
- 文件总数、目录总数**不包含**忽略目录内部的文件/目录（因为未展开）
- 类型分布列表中不显示忽略目录的子内容分类

### 5.3 磁盘卡片

无变更，保持原有设计。

## 6. 报告导出

### 6.1 HTML 报告

忽略目录名称后追加 🚫 图标，可通过 CSS class `.ignored-dir` 统一控制样式：

```html
<li class="dir-item">
  <span class="dir-name ignored-dir">node_modules 🚫</span>
  <span class="dir-size">1.2 GB</span>
</li>
```

底部增加脚注：
> 🚫 标记的目录未递归扫描，仅记录总占用空间。如需展开，请从忽略配置中移除对应规则。

### 6.2 Markdown 报告

忽略目录名称后追加 `(已忽略)` 标记：

```markdown
- 📁 node_modules (已忽略) — 1.2 GB
```

## 7. 修改范围

| 文件 | 修改内容 |
|------|---------|
| `diskscan/models.py` | `DirectoryInfo` 增加 `is_ignored` 字段 |
| `diskscan/database.py` | Schema 增加 `is_ignored`；所有涉及 `directories` 的查询和插入更新 |
| `diskscan/scanner.py` | 加载忽略配置；`walk_recursive` 增加忽略判断逻辑 |
| `diskscan/exporter.py` | HTML/Markdown 中忽略目录的标识展示 |
| `gui/detail_panel.py` | 目录树中忽略目录的灰色文字、🚫 图标、Tooltip |
| `data/scan_ignore.json` | 新增配置文件（首次启动自动生成） |

## 8. 测试要点

1. **默认配置生成**：删除配置文件后重启，验证自动生成默认规则
2. **忽略扫描**：构造含 `node_modules` 的临时目录树，验证未递归进入，仅记录该目录且 `is_ignored=True`
3. **大小统计**：验证忽略目录的 `total_size` 被正确计入父目录和磁盘总计
4. **数据库兼容**：验证旧数据库（无 `is_ignored` 字段）自动迁移，默认值为 0
5. **UI 展示**：验证忽略目录在目录树中有 🚫 图标和灰色文字
