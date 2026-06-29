"""文件类型分类定义"""

NOVEL_EXTS = {".epub", ".mobi", ".azw3", ".txt"}
LARGE_FILE_THRESHOLD_MB = 50
LARGE_FILE_THRESHOLD = LARGE_FILE_THRESHOLD_MB * 1024 * 1024

_CATEGORY_MAP: dict[str, set[str]] = {
    "视频": {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".rmvb", ".rm", ".3gp", ".mpg", ".mpeg", ".vob"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp", ".ico", ".tiff"},
    "音频": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a"},
    "文档": {".doc", ".docx", ".pdf", ".txt", ".md", ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".chm"},
    "代码": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".html", ".css"},
    "压缩": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "可执行": {".exe", ".msi", ".dll", ".bat", ".cmd", ".ps1"},
}


def get_category(ext: str) -> str:
    """返回扩展名对应的分类名。"""
    ext = ext.lower()
    for cat, exts in _CATEGORY_MAP.items():
        if ext in exts:
            return cat
    return "其他"


def is_novel(ext: str) -> bool:
    """判断扩展名是否为小说类。"""
    return ext.lower() in NOVEL_EXTS


def is_notable_file(size: int, ext: str) -> bool:
    """判断文件是否应该进入 notable_files。
    满足任一条件：大文件 或 小说类文件。"""
    return size >= LARGE_FILE_THRESHOLD or is_novel(ext)
