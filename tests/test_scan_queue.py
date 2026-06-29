"""扫描队列测试"""

import pytest
from unittest.mock import MagicMock


def test_queue_empty(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    assert queue.remaining == 0
    assert queue.running is False


def test_queue_serial_execution(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    execution_order = []

    queue.add_task("C:", mode="single")
    queue.add_task("D:", mode="single")
    queue.add_task("E:", mode="single")

    assert queue.remaining == 2
    assert queue.running is True
    queue.task_completed()
    queue.task_completed()
    queue.task_completed()
    assert queue.running is False
    assert queue.remaining == 0


def test_queue_cancel(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    queue.add_task("C:", mode="single")
    queue.add_task("D:", mode="single")
    queue.add_task("E:", mode="single")

    queue.cancel()
    assert queue.remaining == 0

    queue.task_completed()
    assert queue.running is False


def test_queue_progress_signals(db):
    from gui.scan_queue import ScanQueue

    queue = ScanQueue(db)
    signals = []

    def on_progress(data):
        signals.append(data)

    queue.on_progress = on_progress

    queue.add_task("K:", mode="single")
    assert len(signals) >= 1
