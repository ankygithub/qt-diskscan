"""日志管理：按日期滚动，支持文件+控制台双输出"""

import logging
import os
from datetime import datetime


_LOG_DIR = None
_CURRENT_FILE = None


def setup_logger(log_dir: str = None) -> logging.Logger:
    """初始化根日志器。程序启动时调用一次即可。"""
    global _LOG_DIR, _CURRENT_FILE

    if _LOG_DIR is not None:
        return logging.getLogger()

    if log_dir is None:
        _LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "logs")
    else:
        _LOG_DIR = log_dir

    os.makedirs(_LOG_DIR, exist_ok=True)

    today = datetime.now().strftime("%Y%m%d")
    _CURRENT_FILE = os.path.join(_LOG_DIR, f"diskscan_{today}.log")

    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(_CURRENT_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    logger.info("日志系统初始化完成: %s", _CURRENT_FILE)
    return logger


def get_logger(name: str) -> logging.Logger:
    """获取模块级别的 logger。"""
    return logging.getLogger(name)
