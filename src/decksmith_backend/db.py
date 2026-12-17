import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Matches the docker compose setup in Rakiir/decksmith-db.
DEFAULT_DATABASE_URL = "postgresql://admin:admin123@localhost:5432/mydb"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


class Database:
    """Thin wrapper around a psycopg connection pool.

    The pool is opened lazily, so the card lookup routes keep working even when
    Postgres is not running.
    """

    def __init__(self, url: str | None = None):
        self.url = url or database_url()
        self.pool = self._new_pool()
        self._opened = False

    def _new_pool(self) -> ConnectionPool:
        return ConnectionPool(
            self.url,
            min_size=1,
            max_size=int(os.environ.get("DATABASE_POOL_SIZE", "4")),
            kwargs={"row_factory": dict_row},
            open=False,
        )

    def connection(self):
        """Context manager yielding a connection inside a transaction.

        Commits when the block exits normally, rolls back on an exception.
        """
        if not self._opened:
            try:
                self.pool.open(wait=True, timeout=5)
            except Exception:
                # A pool that failed to open cannot be reopened, so start over next request.
                self.pool.close()
                self.pool = self._new_pool()
                raise
            self._opened = True
        return self.pool.connection()

    def close(self):
        if self._opened:
            self.pool.close()
            self._opened = False
