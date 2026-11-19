import sqlite3
from threading import Lock, Thread
import time

from app.ai.budget import BudgetStore, STATE_FILENAME


def test_parallel_reserves_are_not_refused_by_clock_order(tmp_path):
    subject = BudgetStore(tmp_path, 10_000, time.time)
    refusals = []
    lock = Lock()

    def reserve_and_finish(worker):
        for index in range(40):
            reserved = subject.reserve(
                f"candidate-{worker}-{index}", f"upload-{worker}-{index}", 1)
            finished = reserved.ok and subject.finish(
                reserved.reservation, f"upload-{worker}-{index}", True, "fast").ok
            if not finished:
                with lock:
                    refusals.append((worker, index))

    threads = [Thread(target=reserve_and_finish, args=(worker,)) for worker in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    connection = sqlite3.connect(tmp_path / STATE_FILENAME)
    try:
        counters = dict(connection.execute("SELECT window, calls FROM counters"))
    finally:
        connection.close()
    assert refusals == []
    assert len(counters) == 2
    assert next(calls for window, calls in counters.items() if window.startswith("d:")) == 160
    assert next(calls for window, calls in counters.items() if window.startswith("m:")) == 160


def test_clock_rollback_still_refused(tmp_path):
    now = [2_000_000_000.0]
    subject = BudgetStore(tmp_path, 100, lambda: now[0])

    assert subject.reserve("candidate-one", "upload-one", 1).ok
    now[0] -= 1

    assert not subject.reserve("candidate-two", "upload-two", 1).ok
