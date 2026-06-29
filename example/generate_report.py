"""模拟报告生成程序 — 从 diskscan.db 读取 K 盘数据，按精简方案生成 HTML + Markdown"""

import sqlite3
import sys
from pathlib import Path
from datetime import datetime

# 确保能导入 diskscan 模块
sys.path.insert(0, str(Path(__file__).parent.parent))
from diskscan.models import DiskInfo, DirectoryInfo
from diskscan.exporter import _format_size, _make_anchor, _escape

DB_PATH = Path(__file__).parent.parent / "data" / "diskscan.db"
OUTPUT_DIR = Path(__file__).parent
DISK_ID = 9  # K: 移速1TB

# 精简参数
MAX_DEPTH = 2
MAX_FILES_PER_DIR = 5
AGGREGATE_SMALL_DIRS = True
SMALL_DIR_THRESHOLD_MB = 50
SMALL_DIR_FILE_THRESHOLD = 10


def get_disk(conn: sqlite3.Connection, disk_id: int) -> DiskInfo:
    row = conn.execute(
        "SELECT id, drive_letter, volume_label, volume_serial, drive_type, total_size, used_size, scan_time, is_online FROM disks WHERE id=?",
        (disk_id,),
    ).fetchone()
    return DiskInfo(
        id=row[0],
        drive_letter=row[1],
        volume_label=row[2],
        volume_serial=row[3],
        drive_type=row[4],
        total_size=row[5] or 0,
        used_size=row[6] or 0,
        scan_time=datetime.fromisoformat(row[7]) if row[7] else None,
        is_online=bool(row[8]),
    )


def get_directories(conn: sqlite3.Connection, disk_id: int) -> list[DirectoryInfo]:
    rows = conn.execute(
        "SELECT id, path, name, parent_id, depth, total_size, file_count, dir_count FROM directories WHERE disk_id=? ORDER BY depth, path",
        (disk_id,),
    ).fetchall()
    result = []
    for r in rows:
        result.append(DirectoryInfo(
            disk_id=disk_id,
            id=r[0],
            name=r[2],
            path=r[1],
            depth=r[4],
            total_size=r[5] or 0,
            file_count=r[6] or 0,
            dir_count=r[7] or 0,
            parent_id=r[3],
        ))
    return result


def get_type_distribution(conn: sqlite3.Connection, disk_id: int) -> dict:
    rows = conn.execute(
        "SELECT category, SUM(total_size), SUM(file_count) FROM file_categories WHERE dir_id IN (SELECT id FROM directories WHERE disk_id=?) GROUP BY category",
        (disk_id,),
    ).fetchall()
    return {r[0]: {"size": r[1] or 0, "count": r[2] or 0} for r in rows}


def get_notable_files(conn: sqlite3.Connection, disk_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT nf.filename, d.path, nf.size, nf.category
           FROM notable_files nf
           JOIN directories d ON nf.dir_id = d.id
           WHERE d.disk_id = ?
           ORDER BY d.id, nf.size DESC""",
        (disk_id,),
    ).fetchall()
    dir_count: dict[str, int] = {}
    results = []
    for row in rows:
        dp = row[1]
        dir_count[dp] = dir_count.get(dp, 0) + 1
        if dir_count[dp] <= MAX_FILES_PER_DIR:
            results.append({"filename": row[0], "dir_path": dp, "size": row[2], "category": row[3]})
    return results


def build_dir_tree(dirs: list[DirectoryInfo]) -> dict:
    """构建 parent_id -> children 映射"""
    tree: dict[int, list[DirectoryInfo]] = {}
    for d in dirs:
        tree.setdefault(d.parent_id or 0, []).append(d)
    for children in tree.values():
        children.sort(key=lambda x: x.total_size, reverse=True)
    return tree


def generate_markdown(disk: DiskInfo, dirs: list[DirectoryInfo], tree: dict, notable_by_dir: dict) -> str:
    lines = []
    lines.append(f"# 磁盘扫描报告：{disk.drive_letter} {disk.volume_label or ''}\n")
    lines.append(f"> 扫描时间：{disk.scan_time or '未知'} | 总大小：{_format_size(disk.total_size)}\n\n")

    # 目录概要
    root_dirs = [d for d in dirs if d.depth == 1]
    lines.append("## 目录概要\n\n| 目录名 | 大小 | 文件数 |\n|--------|------|--------|\n")
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        lines.append(f"| {d.name} | {_format_size(d.total_size)} | {d.file_count} |\n")
    lines.append("\n")

    # 详细信息 — 只展开 depth <= MAX_DEPTH
    lines.append("## 详细信息\n\n")

    # 先处理根目录
    for root in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        lines.append(f"### {root.name}\n\n")
        lines.append(f"- 大小：{_format_size(root.total_size)} | 文件：{root.file_count} | 子目录：{root.dir_count}\n")

        # 子目录汇总表格
        children = tree.get(root.id, [])
        if children:
            # 分离大目录和小目录
            big_children = []
            small_children = []
            for c in children:
                if c.depth > MAX_DEPTH:
                    continue  # 不展示超深目录
                if AGGREGATE_SMALL_DIRS and c.total_size < SMALL_DIR_THRESHOLD_MB * 1024 * 1024 and c.file_count < SMALL_DIR_FILE_THRESHOLD:
                    small_children.append(c)
                else:
                    big_children.append(c)

            if big_children or small_children:
                lines.append("\n| 子目录 | 大小 | 文件数 | 子目录数 |\n|--------|------|--------|----------|\n")
                for c in big_children:
                    lines.append(f"| {c.name} | {_format_size(c.total_size)} | {c.file_count} | {c.dir_count} |\n")
                if small_children:
                    total_small_size = sum(c.total_size for c in small_children)
                    total_small_files = sum(c.file_count for c in small_children)
                    lines.append(f"| 其他小目录（共 {len(small_children)} 个） | {_format_size(total_small_size)} | {total_small_files} | — |\n")
                lines.append("\n")

            # 展开大目录（depth=2）
            for c in big_children:
                lines.append(f"#### {c.name}\n\n")
                lines.append(f"- 相对路径：`{c.name}`\n")
                lines.append(f"- 大小：{_format_size(c.total_size)} | 文件：{c.file_count} | 子目录：{c.dir_count}\n")

                # 值得关注文件
                nfs = notable_by_dir.get(c.path, [])
                if nfs:
                    # 由于 get_notable_files 已经截断，nfs 中最多只有 MAX_FILES_PER_DIR 个
                    # 但我们不知道原始总数，所以简化为"显示前 N"
                    shown_label = f"显示前 {MAX_FILES_PER_DIR}" if len(nfs) == MAX_FILES_PER_DIR else f"共 {len(nfs)} 个"
                    lines.append(f"**值得关注文件（{shown_label}）**\n\n")
                    lines.append("| 文件名 | 大小 |\n|--------|------|\n")
                    for nf in nfs[:MAX_FILES_PER_DIR]:
                        lines.append(f"| {nf['filename']} | {_format_size(nf['size'])} |\n")
                    lines.append("\n")

        # 根目录的值得关注文件
        nfs = notable_by_dir.get(root.path, [])
        if nfs:
            shown_label = f"显示前 {MAX_FILES_PER_DIR}" if len(nfs) == MAX_FILES_PER_DIR else f"共 {len(nfs)} 个"
            lines.append(f"**根目录值得关注文件（{shown_label}）**\n\n")
            lines.append("| 文件名 | 大小 |\n|--------|------|\n")
            for nf in nfs[:MAX_FILES_PER_DIR]:
                lines.append(f"| {nf['filename']} | {_format_size(nf['size'])} |\n")
            lines.append("\n")

    return "".join(lines)


# 用于 markdown 统计总文件数的辅助函数
def get_all_notable_for_dir(dir_path: str) -> list:
    # 这个函数只在 markdown 生成中用于统计，实际不调用数据库
    return []


def generate_html(disk: DiskInfo, dirs: list[DirectoryInfo], tree: dict, notable_by_dir: dict, type_data: dict) -> str:
    root_dirs = [d for d in dirs if d.depth == 1]
    total_dirs = len([d for d in dirs if d.depth > 0])
    total_files = sum(d.file_count for d in dirs)

    type_colors = {
        "视频": "#c75b39", "图片": "#d4a843", "音频": "#5a8f6e",
        "文档": "#3d7a8c", "代码": "#7b6ba8", "压缩": "#b8956a",
        "可执行": "#8b4513", "其他": "#8a8580", "小说": "#9b59b6",
    }

    # 收集需要展示的目录（depth <= MAX_DEPTH）
    display_dirs = [d for d in dirs if d.depth <= MAX_DEPTH and d.depth > 0]

    # 构建侧边栏导航（两级）
    toc_items = ['<li class="toc-item"><a href="#summary" class="toc-link" data-target="summary">📋 目录概要</a></li>']
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(d.path)
        toc_items.append(
            f'<li class="toc-item"><a href="#{anchor}" class="toc-link" data-target="{anchor}">'
            f'{_escape(d.name)}<span class="toc-badge">{_format_size(d.total_size)}</span></a></li>'
        )
        # 添加 depth=2 的子项
        children = tree.get(d.id, [])
        big_children = [c for c in children if c.depth <= MAX_DEPTH and not (
            AGGREGATE_SMALL_DIRS and c.total_size < SMALL_DIR_THRESHOLD_MB * 1024 * 1024 and c.file_count < SMALL_DIR_FILE_THRESHOLD
        )]
        for c in big_children[:10]:  # 侧边栏最多显示 10 个子项
            child_anchor = _make_anchor(c.path)
            toc_items.append(
                f'<li class="toc-item" style="padding-left:28px;"><a href="#{child_anchor}" class="toc-link" data-target="{child_anchor}">'
                f'{_escape(c.name)}<span class="toc-badge">{_format_size(c.total_size)}</span></a></li>'
            )

    toc_html = "\n".join(toc_items)

    # CSS 新增：树形缩进、折叠、文件列表截断样式
    extra_css = """
.dir-card { position: relative; }
.dir-card.depth-1 { margin-left: 0; }
.dir-card.depth-2 { margin-left: 28px; border-left: 3px solid #c5d9ed; padding-left: 20px; }
.dir-card.depth-3 { margin-left: 56px; border-left: 3px solid #dbeafe; padding-left: 20px; }
.toggle-btn { cursor: pointer; user-select: none; margin-right: 8px; font-size: 12px; color: var(--text-muted); }
.toggle-btn:hover { color: var(--accent); }
.children-wrapper.collapsed { display: none; }
.file-list.collapsed { display: none; }
.file-toggle { cursor: pointer; color: var(--accent-light); font-size: 12px; margin-top: 6px; }
.file-toggle:hover { text-decoration: underline; }
"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>磁盘扫描报告</title>
<style>
:root {{ --bg: #f5f0e8; --bg-warm: #ede7dd; --surface: #faf8f5; --surface-hover: #f0ece6; --text: #2d2a26; --text-secondary: #5c5650; --text-muted: #8a837c; --border: #ddd6cc; --border-light: #e8e2d8; --accent: #1e3a5f; --accent-light: #3d6a9e; --accent-bg: rgba(30,58,95,0.06); --radius: 10px; --radius-sm: 6px; --shadow: 0 1px 2px rgba(45,42,38,0.06), 0 4px 12px rgba(45,42,38,0.04); --shadow-hover: 0 2px 4px rgba(45,42,38,0.08), 0 8px 24px rgba(45,42,38,0.06); --sidebar-width: 260px; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{ font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif; background: var(--bg); color: var(--text); line-height: 1.7; font-size: 15px; }}
.sidebar {{ position: fixed; top: 0; left: 0; width: var(--sidebar-width); height: 100vh; background: var(--surface); border-right: 1px solid var(--border); overflow-y: auto; padding: 28px 20px; z-index: 100; box-shadow: 2px 0 12px rgba(0,0,0,0.04); }}
.sidebar-brand {{ font-size: 18px; font-weight: 700; color: var(--accent); margin-bottom: 4px; }}
.sidebar-subtitle {{ font-size: 11px; color: var(--text-muted); margin-bottom: 24px; }}
.sidebar-divider {{ height: 1px; background: var(--border-light); margin: 16px 0; }}
.sidebar-section-title {{ font-size: 10px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 1.2px; margin-bottom: 12px; }}
.toc-list {{ list-style: none; }}
.toc-link {{ display: block; padding: 6px 10px; border-radius: 6px; color: var(--text-secondary); text-decoration: none; font-size: 13px; transition: all 0.2s; border-left: 3px solid transparent; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.toc-link:hover {{ background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent-light); }}
.toc-link.active {{ background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent); font-weight: 500; }}
.toc-badge {{ display: inline-block; font-size: 10px; color: var(--text-muted); margin-left: 4px; font-family: monospace; }}
.main {{ margin-left: var(--sidebar-width); min-height: 100vh; position: relative; z-index: 1; }}
.container {{ max-width: 860px; margin: 0 auto; padding: 48px 40px; }}
.hero {{ text-align: center; padding: 32px 0 40px; border-bottom: 1px solid var(--border); margin-bottom: 40px; }}
.hero-title {{ font-size: 32px; font-weight: 700; color: var(--text); margin-bottom: 8px; }}
.hero-meta {{ font-size: 14px; color: var(--text-muted); }}
.hero-meta span {{ margin: 0 8px; }}
.stats-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 40px; }}
.stat-card {{ background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px; text-align: center; box-shadow: var(--shadow); }}
.stat-value {{ font-family: monospace; font-size: 26px; font-weight: 500; color: var(--accent); margin-bottom: 4px; }}
.stat-label {{ font-size: 12px; color: var(--text-muted); font-weight: 500; }}
.type-bar {{ display: flex; height: 32px; border-radius: 6px; overflow: hidden; margin-bottom: 16px; }}
.type-segment {{ display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 600; color: #fff; text-shadow: 0 1px 2px rgba(0,0,0,0.2); min-width: 40px; }}
.type-legend {{ display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 40px; }}
.type-legend-item {{ display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text-secondary); }}
.type-dot {{ width: 10px; height: 10px; border-radius: 3px; }}
.search-section {{ margin-bottom: 24px; }}
.search-box {{ width: 100%; padding: 12px 16px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); color: var(--text); font-size: 14px; outline: none; }}
.data-table {{ width: 100%; border-collapse: separate; border-spacing: 0; font-size: 14px; margin-bottom: 40px; }}
.data-table th {{ text-align: left; padding: 12px 16px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.8px; border-bottom: 2px solid var(--border); }}
.data-table td {{ padding: 14px 16px; border-bottom: 1px solid var(--border-light); }}
.data-table tr:hover td {{ background: var(--surface-hover); }}
.data-table .size {{ font-family: monospace; font-weight: 500; }}
.dir-card {{ background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px 24px; margin-bottom: 16px; box-shadow: var(--shadow); }}
.dir-card.depth-2 {{ margin-left: 28px; border-left: 3px solid #c5d9ed; }}
.dir-card-header {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }}
.dir-card-title {{ font-size: 17px; font-weight: 600; color: var(--text); }}
.dir-card-path {{ font-size: 12px; color: var(--text-muted); font-family: monospace; margin-top: 4px; }}
.dir-card-meta {{ font-size: 13px; color: var(--text-secondary); text-align: right; white-space: nowrap; }}
.dir-card-meta strong {{ color: var(--accent); font-family: monospace; }}
.file-list {{ margin-top: 12px; border-top: 1px solid var(--border-light); padding-top: 12px; }}
.file-list-header {{ font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }}
.file-item {{ display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px dashed var(--border-light); font-size: 13px; }}
.file-name {{ color: var(--text-secondary); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 16px; }}
.file-size {{ font-family: monospace; color: var(--text-muted); font-size: 12px; white-space: nowrap; }}
.file-toggle {{ cursor: pointer; color: var(--accent-light); font-size: 12px; margin-top: 6px; }}
.file-toggle:hover {{ text-decoration: underline; }}
.children-wrapper {{ margin-top: 12px; }}
.children-wrapper.collapsed {{ display: none; }}
.toggle-btn {{ cursor: pointer; user-select: none; margin-right: 8px; font-size: 12px; color: var(--text-muted); display: inline-block; width: 16px; text-align: center; }}
.aggregate-note {{ font-size: 13px; color: var(--text-muted); padding: 8px 0; font-style: italic; }}
</style>
</head>
<body>
<aside class="sidebar">
<div class="sidebar-brand">磁盘扫描报告</div>
<div class="sidebar-subtitle">{_escape(disk.drive_letter)} {_escape(disk.volume_label or '')}</div>
<div class="sidebar-divider"></div>
<div class="sidebar-section-title">目录导航</div>
<ul class="toc-list">
{toc_html}
</ul>
</aside>
<main class="main">
<div class="container">
<div class="hero">
<h1 class="hero-title">{_escape(disk.drive_letter)} {_escape(disk.volume_label or '')}</h1>
<div class="hero-meta"><span>📅 {disk.scan_time or '未知'}</span><span>💾 {_format_size(disk.total_size)}</span><span>📁 {total_dirs}</span><span>📄 {total_files}</span></div>
</div>
{_html_stats(disk.total_size, total_dirs, total_files, len(root_dirs))}
{_html_type_bar(type_data, disk.total_size, type_colors)}
<div class="search-section"><input type="text" class="search-box" id="searchBox" placeholder="搜索目录或文件名..."></div>
{_html_summary_table(root_dirs)}
<h2>详细信息</h2>
{_html_details_tree(root_dirs, tree, notable_by_dir)}
</div>
</main>
<script>
document.getElementById('searchBox').addEventListener('input', function(e) {{
  const term = e.target.value.toLowerCase().trim();
  document.querySelectorAll('.dir-card').forEach(function(card) {{
    const content = card.textContent.toLowerCase();
    card.style.display = (!term || content.includes(term)) ? '' : 'none';
  }});
}});
// 折叠按钮事件委托
document.addEventListener('click', function(e) {{
  if (e.target.classList.contains('toggle-btn')) {{
    const wrapper = e.target.closest('.dir-card').querySelector('.children-wrapper');
    if (wrapper) {{
      wrapper.classList.toggle('collapsed');
      e.target.textContent = wrapper.classList.contains('collapsed') ? '▶' : '▼';
    }}
  }}
  if (e.target.classList.contains('file-toggle')) {{
    const list = e.target.previousElementSibling;
    if (list && list.classList.contains('file-list')) {{
      list.classList.toggle('collapsed');
      e.target.textContent = list.classList.contains('collapsed')
        ? '▶ 展开 ' + e.target.dataset.remaining + ' 个文件'
        : '▼ 收起 (' + e.target.dataset.shown + '/' + e.target.dataset.total + ')';
    }}
  }}
}});
const observer = new IntersectionObserver((entries) => {{
  entries.forEach(entry => {{
    if (entry.isIntersecting) {{
      const id = entry.target.id;
      document.querySelectorAll('.toc-link').forEach(link => {{
        link.classList.remove('active');
        if (link.getAttribute('data-target') === id) link.classList.add('active');
      }});
    }}
  }});
}}, {{ rootMargin: '-20% 0px -70% 0px' }});
document.querySelectorAll('.dir-card').forEach(card => observer.observe(card));
</script>
</body>
</html>
"""
    return html


def _html_stats(total_size, total_dirs, total_files, root_count) -> str:
    return f"""<div class="stats-grid">
<div class="stat-card"><div class="stat-value">{_format_size(total_size)}</div><div class="stat-label">总容量</div></div>
<div class="stat-card"><div class="stat-value">{total_dirs}</div><div class="stat-label">目录数</div></div>
<div class="stat-card"><div class="stat-value">{total_files}</div><div class="stat-label">文件数</div></div>
<div class="stat-card"><div class="stat-value">{root_count}</div><div class="stat-label">根目录</div></div>
</div>
"""


def _html_type_bar(type_data, total_size, type_colors) -> str:
    if not type_data or total_size == 0:
        return ""
    parts = []
    for cat, data in sorted(type_data.items(), key=lambda x: x[1]["size"], reverse=True):
        pct = data["size"] / total_size * 100
        color = type_colors.get(cat, "#8a8580")
        parts.append(f'<div class="type-segment" style="width:{pct:.2f}%;background:{color};">{cat}&nbsp;{pct:.0f}%</div>')
    bar = '<div class="type-bar">' + "".join(parts) + "</div>"
    legend_parts = []
    for cat, data in sorted(type_data.items(), key=lambda x: x[1]["size"], reverse=True):
        color = type_colors.get(cat, "#8a8580")
        pct = data["size"] / total_size * 100
        legend_parts.append(f'<div class="type-legend-item"><span class="type-dot" style="background:{color}"></span>{cat} {_format_size(data["size"])} ({pct:.1f}%)</div>')
    return bar + '<div class="type-legend">' + "".join(legend_parts) + "</div>"


def _html_summary_table(root_dirs) -> str:
    html = """<div class="summary-section" id="summary">
<h2>目录概要</h2>
<table class="data-table">
<tr><th>目录名</th><th>大小</th><th>文件数</th><th>子目录</th></tr>
"""
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(d.path)
        html += f'<tr><td><a href="#{anchor}">{_escape(d.name)}</a></td><td class="size">{_format_size(d.total_size)}</td><td>{d.file_count}</td><td>{d.dir_count}</td></tr>\n'
    html += "</table></div>"
    return html


def _html_details_tree(root_dirs, tree, notable_by_dir) -> str:
    html = ""
    for root in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(root.path)
        html += f'<div class="dir-card depth-1" id="{anchor}">\n'
        html += f'<div class="dir-card-header"><div><div class="dir-card-title">{_escape(root.name)}</div><div class="dir-card-path">{_escape(root.path)}</div></div>'
        html += f'<div class="dir-card-meta"><strong>{_format_size(root.total_size)}</strong><br>{root.file_count} 文件 · {root.dir_count} 子目录</div></div>\n'

        # 根目录的值得关注文件
        nfs = notable_by_dir.get(root.path, [])
        if nfs:
            html += _html_file_list(nfs, root.path)

        # 子目录
        children = tree.get(root.id, [])
        if children:
            # 分离大目录和小目录
            big_children = []
            small_children = []
            for c in children:
                if c.depth > MAX_DEPTH:
                    continue
                if AGGREGATE_SMALL_DIRS and c.total_size < SMALL_DIR_THRESHOLD_MB * 1024 * 1024 and c.file_count < SMALL_DIR_FILE_THRESHOLD:
                    small_children.append(c)
                else:
                    big_children.append(c)

            if big_children:
                html += '<div class="children-wrapper">\n'
                for c in big_children:
                    child_anchor = _make_anchor(c.path)
                    html += f'<div class="dir-card depth-2" id="{child_anchor}">\n'
                    html += f'<div class="dir-card-header"><div><div class="dir-card-title">{_escape(c.name)}</div><div class="dir-card-path">{_escape(c.name)}</div></div>'
                    html += f'<div class="dir-card-meta"><strong>{_format_size(c.total_size)}</strong><br>{c.file_count} 文件 · {c.dir_count} 子目录</div></div>\n'
                    nfs = notable_by_dir.get(c.path, [])
                    if nfs:
                        html += _html_file_list(nfs, c.path)
                    html += '</div>\n'
                html += '</div>\n'

            if small_children:
                total_small_size = sum(c.total_size for c in small_children)
                total_small_files = sum(c.file_count for c in small_children)
                html += f'<div class="aggregate-note">▸ 还有 {len(small_children)} 个小目录（合计 {_format_size(total_small_size)}，{total_small_files} 文件）未展开</div>\n'

        html += '</div>\n'
    return html


def _html_file_list(nfs: list[dict], dir_path: str) -> str:
    shown = nfs[:MAX_FILES_PER_DIR]
    remaining = len(nfs) - len(shown)
    html = '<div class="file-list">\n'
    html += '<div class="file-list-header">值得关注文件</div>\n'
    for nf in shown:
        html += f'<div class="file-item"><span class="file-name">{_escape(nf["filename"])}</span><span class="file-size">{_format_size(nf["size"])}</span></div>\n'
    html += '</div>\n'
    if remaining > 0:
        html += f'<div class="file-toggle" data-shown="{len(shown)}" data-total="{len(nfs)}" data-remaining="{remaining}">▼ 收起 ({len(shown)}/{len(nfs)})</div>\n'
    return html


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    disk = get_disk(conn, DISK_ID)
    dirs = get_directories(conn, DISK_ID)
    tree = build_dir_tree(dirs)
    type_data = get_type_distribution(conn, DISK_ID)
    notable_files = get_notable_files(conn, DISK_ID)

    notable_by_dir: dict[str, list[dict]] = {}
    for nf in notable_files:
        notable_by_dir.setdefault(nf["dir_path"], []).append(nf)

    # 生成 Markdown
    md = generate_markdown(disk, dirs, tree, notable_by_dir)
    md_path = OUTPUT_DIR / "K_report_v2.md"
    md_path.write_text(md, encoding="utf-8")
    print(f"Markdown 生成完成: {md_path} ({len(md)} 字符, {len(md.encode('utf-8')) / 1024:.1f} KB)")

    # 生成 HTML
    html = generate_html(disk, dirs, tree, notable_by_dir, type_data)
    html_path = OUTPUT_DIR / "diskscan_preview_v2.html"
    html_path.write_text(html, encoding="utf-8")
    print(f"HTML 生成完成: {html_path} ({len(html)} 字符, {len(html.encode('utf-8')) / 1024:.1f} KB)")

    conn.close()


if __name__ == "__main__":
    main()
