"""serving/db_pool.py: 요청마다 연결을 빌려 쓰는 묶음. 실제 DB 없이 가짜 연결로 확인한다."""
import threading

import pytest

psycopg = pytest.importorskip("psycopg")

from rebom.serving.db_pool import ConnectionPool, PoolTimeout  # noqa: E402


class FakeConn:
    def __init__(self, n: int):
        self.n = n
        self.closed = False

    def close(self):
        self.closed = True


class Factory:
    def __init__(self):
        self.made: list[FakeConn] = []

    def __call__(self):
        c = FakeConn(len(self.made) + 1)
        self.made.append(c)
        return c


def test_reuses_idle_connection():
    f = Factory()
    pool = ConnectionPool(f, size=2)
    assert pool.run(lambda c: c.n) == 1
    assert pool.run(lambda c: c.n) == 1
    assert len(f.made) == 1 and pool.stats == {"size": 2, "opened": 1, "idle": 1}


def test_slow_query_does_not_block_others():
    """느린 질의가 연결을 잡고 있어도 다른 요청은 다른 연결로 바로 돈다(전에는 연결 하나를 차례로 썼다)."""
    f = Factory()
    pool = ConnectionPool(f, size=2)
    started, release = threading.Event(), threading.Event()

    def slow(c):
        started.set()
        assert release.wait(5)
        return c.n

    t = threading.Thread(target=lambda: pool.run(slow))
    t.start()
    assert started.wait(5)
    assert pool.run(lambda c: c.n) == 2  # 느린 질의가 끝나기 전에 돌아온다
    release.set()
    t.join(5)
    assert pool.stats["opened"] == 2 and pool.stats["idle"] == 2


def test_waits_then_times_out_when_all_busy():
    pool = ConnectionPool(Factory(), size=1, timeout=0.05)
    release = threading.Event()
    started = threading.Event()

    def hold(c):
        started.set()
        release.wait(5)

    t = threading.Thread(target=lambda: pool.run(hold))
    t.start()
    assert started.wait(5)
    with pytest.raises(PoolTimeout):
        pool.run(lambda c: c.n)
    release.set()
    t.join(5)
    assert pool.run(lambda c: c.n) == 1  # 돌려받은 연결을 다시 쓴다


def test_broken_connection_drains_idle_and_retries_once():
    f = Factory()
    pool = ConnectionPool(f, size=3)
    # 연결 2개를 만들어 쉬게 둔다
    gate = threading.Barrier(2)
    ts = [threading.Thread(target=lambda: pool.run(lambda c: gate.wait(5))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(5) for t in ts]
    assert pool.stats["idle"] == 2
    calls = []

    def flaky(c):
        calls.append(c.n)
        if len(calls) == 1:
            raise psycopg.OperationalError("server closed the connection")
        return c.n

    assert pool.run(flaky) == 3  # 쉬던 연결(RDS 재시작 뒤 같이 끊겼을 수 있음)은 버리고 새 연결로
    assert all(c.closed for c in f.made[:2])
    assert pool.stats == {"size": 3, "opened": 1, "idle": 1}


def test_second_failure_is_raised():
    pool = ConnectionPool(Factory(), size=1)

    def broken(c):
        raise psycopg.OperationalError("down")

    with pytest.raises(psycopg.OperationalError):
        pool.run(broken)
    assert pool.stats["opened"] == 0


def test_other_errors_return_connection():
    f = Factory()
    pool = ConnectionPool(f, size=1)
    with pytest.raises(ValueError):
        pool.run(lambda c: (_ for _ in ()).throw(ValueError("bad sql")))
    assert pool.run(lambda c: c.n) == 1 and len(f.made) == 1


def test_closed_idle_connection_is_replaced():
    f = Factory()
    pool = ConnectionPool(f, size=1)
    pool.run(lambda c: c.n)
    f.made[0].closed = True
    assert pool.run(lambda c: c.n) == 2


def test_connect_failure_frees_slot():
    calls = {"n": 0}

    def connect():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("secret unavailable")
        return FakeConn(calls["n"])

    pool = ConnectionPool(connect, size=1, timeout=0.05)
    with pytest.raises(RuntimeError):
        pool.run(lambda c: c.n)
    assert pool.run(lambda c: c.n) == 2  # 자리를 돌려받아 PoolTimeout 이 아니다
