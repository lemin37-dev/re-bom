"""검색 API 의 RDS 연결 묶음(pool). 요청마다 연결 하나를 빌려 쓰고 돌려준다.

전에는 연결 하나를 모든 요청이 나눠 써서(psycopg 연결은 문장을 차례로 돌린다) 느린 사진 검색 하나가 다른 요청을
모두 기다리게 했다. 연결은 처음 필요할 때 만들고 최대 size 개까지 둔다. 끊긴 연결(OperationalError)은 버리고,
그때 쉬고 있던 연결도 같이 끊겼을 수 있으므로(RDS 재시작·유지보수) 모두 닫은 뒤 새 연결로 한 번 더 시도한다.
연결은 autocommit 이라 문장 사이에 트랜잭션이 남지 않는다.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, TypeVar

T = TypeVar("T")

DEFAULT_SIZE = 4  # RDS db.t4g.small 2 vCPU. 벡터 전체 비교를 이보다 많이 동시에 돌려도 빨라지지 않는다
DEFAULT_TIMEOUT = 30.0


class PoolTimeout(RuntimeError):
    """timeout 초 안에 빌릴 연결이 없었다."""


class ConnectionPool:
    def __init__(self, connect: Callable[[], Any], size: int = DEFAULT_SIZE, timeout: float = DEFAULT_TIMEOUT):
        if size < 1:
            raise ValueError("size 는 1 이상")
        self._connect = connect
        self._size = size
        self._timeout = timeout
        self._idle: list[Any] = []
        self._opened = 0  # 빌려 준 것 + 쉬는 것
        self._cond = threading.Condition()

    def run(self, fn: Callable[[Any], T]) -> T:
        """연결 하나를 빌려 fn(conn) 을 부르고 돌려준다. 연결이 끊겼으면 새 연결로 한 번 더."""
        import psycopg

        for attempt in (1, 2):
            conn = self._take()
            try:
                out = fn(conn)
            except psycopg.OperationalError:
                self._drop(conn, drain=True)
                if attempt == 2:
                    raise
                continue
            except BaseException:
                self._give_back(conn)
                raise
            self._give_back(conn)
            return out
        raise AssertionError("unreachable")

    def close(self) -> None:
        with self._cond:
            idle, self._idle = self._idle, []
            self._opened -= len(idle)
            self._cond.notify_all()
        for c in idle:
            _close(c)

    @property
    def stats(self) -> dict[str, int]:
        with self._cond:
            return {"size": self._size, "opened": self._opened, "idle": len(self._idle)}

    def _take(self) -> Any:
        deadline = time.monotonic() + self._timeout
        with self._cond:
            while True:
                while self._idle:
                    conn = self._idle.pop()
                    if not getattr(conn, "closed", False):
                        return conn
                    self._opened -= 1
                if self._opened < self._size:
                    self._opened += 1
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    raise PoolTimeout(f"DB 연결 {self._size}개가 모두 쓰이는 중 ({self._timeout:.0f}초 기다림)")
                self._cond.wait(left)
        try:
            return self._connect()
        except BaseException:
            with self._cond:
                self._opened -= 1
                self._cond.notify()
            raise

    def _give_back(self, conn: Any) -> None:
        with self._cond:
            if getattr(conn, "closed", False):
                self._opened -= 1
            else:
                self._idle.append(conn)
            self._cond.notify()

    def _drop(self, conn: Any, drain: bool = False) -> None:
        with self._cond:
            dropped = [conn]
            if drain:
                dropped += self._idle
                self._idle = []
            self._opened -= len(dropped)
            self._cond.notify_all()
        for c in dropped:
            _close(c)


def _close(conn: Any) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 - 이미 끊긴 연결
        pass
