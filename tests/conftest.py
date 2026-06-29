"""pytest 配置 — 内存数据库 fixture"""

import pytest
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__))))

from diskscan.database import Database


@pytest.fixture
def db():
    """提供内存数据库的 Database 实例。"""
    database = Database(":memory:")
    yield database
    database.close()
