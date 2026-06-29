"""报告导出器 — 生成 Markdown 和 HTML 报告"""

import logging
from pathlib import Path
from typing import Optional
from datetime import datetime

from .models import DiskInfo, DirectoryInfo, ExportOptions
from .database import Database

logger = logging.getLogger("exporter")

MB = 1024 * 1024
GB = 1024 * 1024 * 1024


def _format_size(size: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(size) < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"


def _make_anchor(path: str) -> str:
    return "dir-" + str(hash(path) & 0x7FFFFFFF)


def _escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def export_markdown(
    disk: DiskInfo,
    directories: list[DirectoryInfo],
    options: Optional[ExportOptions] = None,
    notable_files: Optional[list[dict]] = None,
) -> str:
    """生成 Markdown 报告字符串（精简版）。"""
    if options is None:
        options = ExportOptions()

    max_depth = options.max_depth
    lines = []
    lines.append(f"# 磁盘扫描报告：{disk.drive_letter} {disk.volume_label}\n")
    lines.append(f"> 扫描时间：{disk.scan_time or '未知'} | 总大小：{_format_size(disk.total_size)}\n\n")
    lines.append("## 目录概要\n\n| 目录名 | 大小 | 文件数 |\n|--------|------|--------|\n")

    dirs_by_id = {d.id: d for d in directories}
    tree: dict[int, list[DirectoryInfo]] = {}
    for d in directories:
        tree.setdefault(d.parent_id or 0, []).append(d)
    for children in tree.values():
        children.sort(key=lambda x: x.total_size, reverse=True)

    root_dirs = [d for d in directories if d.depth == 1]
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        name = d.name
        if getattr(d, "is_ignored", False):
            name += " (已忽略)"
        lines.append(f"| {name} | {_format_size(d.total_size)} | {d.file_count} |\n")

    lines.append("\n## 详细信息\n\n")

    # 构建 notable_files 映射
    notable_by_dir: dict[str, list[dict]] = {}
    if notable_files:
        for nf in notable_files:
            notable_by_dir.setdefault(nf.get("dir_path", nf.get("path", "")), []).append(nf)

    def _write_dir(d: DirectoryInfo, current_depth: int):
        # 跳过空目录（如果启用）
        if options.skip_empty_dirs and d.file_count == 0 and d.total_size == 0:
            return
        # 超过最大深度不展开详情
        if current_depth > max_depth:
            return

        heading = "#" * min(current_depth + 2, 6)
        name = d.name
        if getattr(d, "is_ignored", False):
            name += " (已忽略)"
        lines.append(f"{heading} {name}\n\n")
        if current_depth == 1:
            lines.append(f"- 大小：{_format_size(d.total_size)} | 文件：{d.file_count} | 子目录：{d.dir_count}\n")
        else:
            lines.append(f"- 相对路径：`{d.name}`\n")
            lines.append(f"- 大小：{_format_size(d.total_size)} | 文件：{d.file_count} | 子目录：{d.dir_count}\n")

        # 子目录汇总表格
        children = tree.get(d.id, [])
        display_children = [c for c in children if c.depth <= max_depth]
        big_children = []
        small_children = []
        if display_children:
            for c in display_children:
                if options.aggregate_small_dirs and c.total_size < options.small_dir_threshold_mb * MB and c.file_count < options.small_dir_file_threshold:
                    small_children.append(c)
                else:
                    big_children.append(c)

            if big_children or small_children:
                lines.append(f"\n| 子目录 | 大小 | 文件数 | 子目录数 |\n|--------|------|--------|----------|\n")
                for c in big_children:
                    lines.append(f"| {c.name} | {_format_size(c.total_size)} | {c.file_count} | {c.dir_count} |\n")
                if small_children:
                    total_small_size = sum(c.total_size for c in small_children)
                    total_small_files = sum(c.file_count for c in small_children)
                    lines.append(f"| 其他小目录（共 {len(small_children)} 个） | {_format_size(total_small_size)} | {total_small_files} | — |\n")
                lines.append("\n")

        # 值得关注文件
        if options.include_notable_files:
            nfs = notable_by_dir.get(d.path, [])
            if nfs:
                shown_label = f"显示前 {options.max_files_per_dir}" if len(nfs) == options.max_files_per_dir else f"共 {len(nfs)} 个"
                lines.append(f"**值得关注文件（{shown_label}）**\n\n")
                lines.append("| 文件名 | 大小 |\n|--------|------|\n")
                for nf in nfs[:options.max_files_per_dir]:
                    lines.append(f"| {nf['filename']} | {_format_size(nf['size'])} |\n")
                lines.append("\n")

        # 递归展开大子目录
        for c in big_children:
            _write_dir(c, current_depth + 1)

    for root in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        _write_dir(root, 1)

    return "".join(lines)


def export_html(
    disk_id: int,
    db: Database,
    output_path: str | Path,
    options: Optional[ExportOptions] = None,
) -> int:
    """从数据库查询指定硬盘的扫描数据，生成单文件 HTML 报告（精简版）。"""
    if options is None:
        options = ExportOptions()

    disks = db.get_all_disks()
    disk = next((d for d in disks if d.id == disk_id), None)
    if not disk:
        raise ValueError(f"disk_id={disk_id} 不存在")

    dirs = db.get_disk_directories(disk_id, max_depth=options.max_depth)
    type_data = db.get_type_distribution(disk_id)
    notable_files = db.get_notable_files(disk_id, max_per_dir=options.max_files_per_dir)

    root_dirs = [d for d in dirs if d.depth == 1]
    total_dirs = len([d for d in dirs if d.depth > 0])
    total_files = sum(d.file_count for d in dirs)
    total_size = disk.total_size

    # 构建目录树
    tree: dict[int, list[DirectoryInfo]] = {}
    for d in dirs:
        tree.setdefault(d.parent_id or 0, []).append(d)
    for children in tree.values():
        children.sort(key=lambda x: x.total_size, reverse=True)

    # 类型颜色
    type_colors = {
        "视频": "#c75b39", "图片": "#d4a843", "音频": "#5a8f6e",
        "文档": "#3d7a8c", "代码": "#7b6ba8", "压缩": "#b8956a",
        "可执行": "#8b4513", "其他": "#8a8580", "小说": "#9b59b6",
    }

    # 构建 HTML
    html_parts = [_html_head(),
                  _html_hero(disk, total_dirs, total_files, root_dirs, tree, options),
                  _html_stats(total_size, total_dirs, total_files, len(root_dirs)),
                  _html_type_bar(type_data, total_size, type_colors),
                  _html_search_box(),
                  _html_summary_table(root_dirs),
                  _html_details_tree(root_dirs, tree, notable_files, options),
                  _html_scripts()]

    html = "".join(html_parts)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")

    char_count = len(html)
    logger.info("export_html(disk_id=%d): %d chars -> %s", disk_id, char_count, output_path)
    return char_count


def _html_head() -> str:
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>磁盘扫描报告</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;600;700&family=Noto+Sans+SC:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root { --bg: #f5f0e8; --bg-warm: #ede7dd; --surface: #faf8f5; --surface-hover: #f0ece6; --text: #2d2a26; --text-secondary: #5c5650; --text-muted: #8a837c; --border: #ddd6cc; --border-light: #e8e2d8; --accent: #1e3a5f; --accent-light: #3d6a9e; --accent-bg: rgba(30,58,95,0.06); --radius: 10px; --radius-sm: 6px; --shadow: 0 1px 2px rgba(45,42,38,0.06), 0 4px 12px rgba(45,42,38,0.04); --shadow-hover: 0 2px 4px rgba(45,42,38,0.08), 0 8px 24px rgba(45,42,38,0.06); --sidebar-width: 260px; transition: all 0.25s cubic-bezier(0.16,1,0.3,1); }
* { margin: 0; padding: 0; box-sizing: border-box; }
html { scroll-behavior: smooth; }
body { font-family: 'Noto Sans SC', sans-serif; background: var(--bg); color: var(--text); line-height: 1.7; font-size: 15px; }
body::before { content: ''; position: fixed; inset: 0; background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.025'/%3E%3C/svg%3E"); pointer-events: none; z-index: 0; }
.sidebar { position: fixed; top: 0; left: 0; width: var(--sidebar-width); height: 100vh; background: var(--surface); border-right: 1px solid var(--border); overflow-y: auto; padding: 28px 20px; z-index: 100; box-shadow: 2px 0 12px rgba(0,0,0,0.04); }
.sidebar-brand { font-family: 'Noto Serif SC', serif; font-size: 18px; font-weight: 700; color: var(--accent); margin-bottom: 4px; letter-spacing: 0.5px; }
.sidebar-subtitle { font-size: 11px; color: var(--text-muted); margin-bottom: 24px; }
.sidebar-divider { height: 1px; background: var(--border-light); margin: 16px 0; }
.sidebar-section-title { font-size: 10px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 1.2px; margin-bottom: 12px; }
.toc-list { list-style: none; }
.toc-link { display: block; padding: 7px 12px; border-radius: 6px; color: var(--text-secondary); text-decoration: none; font-size: 13px; transition: var(--transition); border-left: 3px solid transparent; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.toc-link:hover { background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent-light); }
.toc-link.active { background: var(--accent-bg); color: var(--accent); border-left-color: var(--accent); font-weight: 500; }
.toc-badge { display: inline-block; font-size: 10px; color: var(--text-muted); margin-left: 4px; font-family: 'JetBrains Mono', monospace; }
.main { margin-left: var(--sidebar-width); min-height: 100vh; position: relative; z-index: 1; }
.container { max-width: 860px; margin: 0 auto; padding: 48px 40px; }
.hero { text-align: center; padding: 32px 0 40px; border-bottom: 1px solid var(--border); margin-bottom: 40px; }
.hero-icon { width: 56px; height: 56px; background: var(--accent-bg); border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 20px; font-size: 24px; }
.hero-title { font-family: 'Noto Serif SC', serif; font-size: 32px; font-weight: 700; color: var(--text); margin-bottom: 8px; letter-spacing: 1px; }
.hero-meta { font-size: 14px; color: var(--text-muted); }
.hero-meta span { margin: 0 8px; }
.stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 40px; }
.stat-card { background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px; text-align: center; transition: var(--transition); box-shadow: var(--shadow); }
.stat-card:hover { transform: translateY(-2px); box-shadow: var(--shadow-hover); }
.stat-value { font-family: 'JetBrains Mono', monospace; font-size: 26px; font-weight: 500; color: var(--accent); margin-bottom: 4px; }
.stat-label { font-size: 12px; color: var(--text-muted); font-weight: 500; }
.type-bar { display: flex; height: 32px; border-radius: 6px; overflow: hidden; margin-bottom: 16px; }
.type-segment { display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 600; color: #fff; text-shadow: 0 1px 2px rgba(0,0,0,0.2); min-width: 40px; }
.type-legend { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 40px; }
.type-legend-item { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--text-secondary); }
.type-dot { width: 10px; height: 10px; border-radius: 3px; }
.search-section { margin-bottom: 24px; }
.search-box { width: 100%; padding: 12px 16px 12px 44px; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); color: var(--text); font-size: 14px; font-family: inherit; outline: none; transition: var(--transition); background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%238a837c' stroke-width='2' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='8'/%3E%3Cpath d='M21 21l-4.35-4.35'/%3E%3C/svg%3E"); background-repeat: no-repeat; background-position: 16px center; }
.search-box:focus { border-color: var(--accent-light); box-shadow: 0 0 0 3px rgba(30,58,95,0.08); }
.data-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 14px; margin-bottom: 40px; }
.data-table th { text-align: left; padding: 12px 16px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.8px; border-bottom: 2px solid var(--border); }
.data-table td { padding: 14px 16px; border-bottom: 1px solid var(--border-light); transition: background 0.15s; }
.data-table tr:hover td { background: var(--surface-hover); }
.data-table .dir-name a { color: var(--accent); text-decoration: none; border-bottom: 1px dotted var(--accent-light); transition: var(--transition); }
.data-table .dir-name a:hover { color: var(--accent-light); border-bottom-style: solid; }
.data-table .size { font-family: 'JetBrains Mono', monospace; font-weight: 500; color: var(--text); }
.data-table .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.ignored-dir { color: #9e9e9e; font-style: italic; }
.dir-card { background: var(--surface); border: 1px solid var(--border-light); border-radius: var(--radius); padding: 20px 24px; margin-bottom: 16px; box-shadow: var(--shadow); transition: var(--transition); opacity: 0; transform: translateY(12px); animation: card-in 0.5s cubic-bezier(0.16,1,0.3,1) forwards; }
@keyframes card-in { to { opacity: 1; transform: translateY(0); } }
.dir-card:hover { box-shadow: var(--shadow-hover); border-color: var(--border); }
.dir-card-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.dir-card-title { font-family: 'Noto Serif SC', serif; font-size: 17px; font-weight: 600; color: var(--text); }
.dir-card-path { font-size: 12px; color: var(--text-muted); font-family: 'JetBrains Mono', monospace; margin-top: 4px; }
.dir-card-meta { font-size: 13px; color: var(--text-secondary); text-align: right; white-space: nowrap; }
.dir-card-meta strong { color: var(--accent); font-family: 'JetBrains Mono', monospace; }
.type-pills { display: flex; gap: 12px; flex-wrap: wrap; margin: 12px 0; font-size: 12px; color: var(--text-secondary); }
.type-pill { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 20px; background: var(--bg-warm); font-weight: 500; }
.type-pill-dot { width: 7px; height: 7px; border-radius: 50%; }
.file-list { margin-top: 12px; border-top: 1px solid var(--border-light); padding-top: 12px; }
.file-list-header { font-size: 11px; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }
.file-item { display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px dashed var(--border-light); font-size: 13px; }
.file-item:last-child { border-bottom: none; }
.file-name { color: var(--text-secondary); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: 16px; }
.file-size { font-family: 'JetBrains Mono', monospace; color: var(--text-muted); font-size: 12px; white-space: nowrap; }
.file-more { font-size: 12px; color: var(--text-muted); padding: 6px 0; font-style: italic; }
.children-section { margin-top: 12px; padding-left: 16px; border-left: 2px solid var(--border-light); }
.dir-card.depth-2 { margin-left: 28px; border-left: 3px solid #c5d9ed; padding-left: 20px; }
.dir-card.depth-3 { margin-left: 56px; border-left: 3px solid #dbeafe; padding-left: 20px; }
.children-wrapper { margin-top: 12px; }
.aggregate-note { font-size: 13px; color: var(--text-muted); padding: 8px 0; font-style: italic; }
.hidden { display: none !important; }
</style>
</head>
<body>
"""


def _html_hero(disk, total_dirs, total_files, root_dirs, tree, options) -> str:
    # 生成多级目录导航
    toc_items = ['<li class="toc-item"><a href="#summary" class="toc-link" data-target="summary">📋 目录概要</a></li>']
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(d.path)
        toc_items.append(
            f'<li class="toc-item"><a href="#{anchor}" class="toc-link" data-target="{anchor}">'
            f'{_escape(d.name)}<span class="toc-badge">{_format_size(d.total_size)}</span></a></li>'
        )
        # 添加 depth=2 的大子目录到侧边栏
        children = tree.get(d.id, [])
        big_children = []
        small_children = []
        for c in children:
            if options.aggregate_small_dirs and c.total_size < options.small_dir_threshold_mb * MB and c.file_count < options.small_dir_file_threshold:
                small_children.append(c)
            else:
                big_children.append(c)
        for c in big_children[:10]:
            child_anchor = _make_anchor(c.path)
            toc_items.append(
                f'<li class="toc-item" style="padding-left:28px;"><a href="#{child_anchor}" class="toc-link" data-target="{child_anchor}">'
                f'{_escape(c.name)}<span class="toc-badge">{_format_size(c.total_size)}</span></a></li>'
            )
    toc_html = "\n".join(toc_items)

    return f"""<aside class="sidebar">
<div class="sidebar-brand">磁盘扫描报告</div>
<div class="sidebar-subtitle">{_escape(disk.drive_letter)} {_escape(disk.volume_label)}</div>
<div class="sidebar-divider"></div>
<div class="sidebar-section-title">目录导航</div>
<ul class="toc-list">
{toc_html}
</ul>
</aside>
<main class="main">
<div class="container">
<div class="hero">
<div class="hero-icon">💿</div>
<h1 class="hero-title">{_escape(disk.drive_letter)} {_escape(disk.volume_label)}</h1>
<div class="hero-meta"><span>📅 {disk.scan_time or "未知"}</span><span>💾 {_format_size(disk.total_size)}</span><span>📁 {total_dirs}</span><span>📄 {total_files}</span></div>
</div>
"""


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


def _html_search_box() -> str:
    return """<div class="search-section"><input type="text" class="search-box" id="searchBox" placeholder="搜索目录或文件名..."></div>
"""


def _html_summary_table(root_dirs) -> str:
    html = """<div class="summary-section" id="summary">
<h2>目录概要</h2>
<table class="data-table">
<tr><th>目录名</th><th>大小</th><th>文件数</th><th>子目录</th></tr>
"""
    for d in sorted(root_dirs, key=lambda x: x.total_size, reverse=True):
        anchor = _make_anchor(d.path)
        name = _escape(d.name)
        if getattr(d, "is_ignored", False):
            name += ' 🚫'
        html += f'<tr><td class="dir-name"><a href="#{anchor}">{name}</a></td><td class="size">{_format_size(d.total_size)}</td><td>{d.file_count}</td><td>{d.dir_count}</td></tr>\n'
    html += "</table></div>"
    return html


def _html_file_list(nfs: list[dict], max_files: int) -> str:
    shown = nfs[:max_files]
    html = '<div class="file-list">\n'
    html += '<div class="file-list-header">值得关注文件</div>\n'
    for nf in shown:
        html += f'<div class="file-item"><span class="file-name">{_escape(nf["filename"])}</span><span class="file-size">{_format_size(nf["size"])}</span></div>\n'
    html += '</div>\n'
    return html


def _html_details_tree(root_dirs, tree, notable_files: list, options: ExportOptions) -> str:
    notable_by_dir: dict[str, list] = {}
    for nf in notable_files:
        key = nf.get("dir_path", nf.get("path", ""))
        notable_by_dir.setdefault(key, []).append(nf)

    def _render_dir(d: DirectoryInfo, depth: int, idx: int) -> str:
        anchor = _make_anchor(d.path)
        anim_delay = min(idx * 0.02, 0.5)
        css_depth = min(depth, 3)
        indent_class = f"depth-{css_depth}" if css_depth > 1 else "depth-1"

        name = _escape(d.name)
        if getattr(d, "is_ignored", False):
            name += ' 🚫'
        html = f'<div class="dir-card {indent_class}" id="{anchor}" style="animation-delay:{anim_delay}s">\n'
        html += f'<div class="dir-card-header"><div><div class="dir-card-title">{name}</div>'
        if depth == 1:
            html += f'<div class="dir-card-path">{_escape(d.path)}</div>'
        html += f'</div><div class="dir-card-meta"><strong>{_format_size(d.total_size)}</strong><br>{d.file_count} 文件 · {d.dir_count} 子目录</div></div>\n'

        # 文件列表
        if options.include_notable_files:
            nfs = notable_by_dir.get(d.path, [])
            if nfs:
                html += _html_file_list(nfs, options.max_files_per_dir)

        # 子目录
        children = tree.get(d.id, [])
        if children:
            big_children = []
            small_children = []
            for c in children:
                if options.aggregate_small_dirs and c.total_size < options.small_dir_threshold_mb * MB and c.file_count < options.small_dir_file_threshold:
                    small_children.append(c)
                else:
                    big_children.append(c)

            if big_children:
                html += '<div class="children-wrapper">\n'
                for i, c in enumerate(big_children):
                    html += _render_dir(c, depth + 1, idx + i + 1)
                html += '</div>\n'

            if small_children:
                total_small_size = sum(c.total_size for c in small_children)
                total_small_files = sum(c.file_count for c in small_children)
                html += f'<div class="aggregate-note">▸ 还有 {len(small_children)} 个小目录（合计 {_format_size(total_small_size)}，{total_small_files} 文件）未展开</div>\n'

        html += '</div>\n'
        return html

    html = '<h2>详细信息</h2>\n'
    for i, root in enumerate(sorted(root_dirs, key=lambda x: x.total_size, reverse=True)):
        if options.skip_empty_dirs and root.file_count == 0 and root.total_size == 0:
            continue
        html += _render_dir(root, 1, i)
    return html


def _html_scripts() -> str:
    return """
</div>
</main>
<script>
document.getElementById('searchBox').addEventListener('input', function(e) {
  const term = e.target.value.toLowerCase().trim();
  document.querySelectorAll('.dir-card').forEach(function(card) {
    const content = card.textContent.toLowerCase();
    card.style.display = (!term || content.includes(term)) ? '' : 'none';
  });
});
const observer = new IntersectionObserver((entries) => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const id = entry.target.id;
      document.querySelectorAll('.toc-link').forEach(link => {
        link.classList.remove('active');
        if (link.getAttribute('data-target') === id) link.classList.add('active');
      });
    }
  });
}, { rootMargin: '-20% 0px -70% 0px' });
document.querySelectorAll('.dir-card').forEach(card => observer.observe(card));
const summaryEl = document.getElementById('summary');
if (summaryEl) observer.observe(summaryEl);
</script>
</body>
</html>
"""
