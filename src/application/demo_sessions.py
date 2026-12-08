"""Persistent credentials and request quotas for the public demonstration."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
from time import time
from uuid import uuid4

from src.application.service import ApplicationService, RETRIEVAL_MODES, ROOT, TicketStore, groq_available

SESSION_SECONDS = 7 * 86400


@dataclass(frozen=True)
class DemoSettings:
    shared_secret: str
    state_dir: Path
    provider: str = "mock"
    retrieval_mode: str = "hybrid"
    timeout_seconds: float = 90
    daily_work_limit: int = 200
    public: bool = False

    @classmethod
    def from_env(cls):
        return cls(
            shared_secret=os.getenv("DEMO_PROXY_SECRET", ""),
            state_dir=Path(os.getenv("DEMO_STATE_DIR", str(ROOT / ".demo_state"))),
            provider=os.getenv("DEMO_PROVIDER", "mock"),
            retrieval_mode=os.getenv("DEMO_RETRIEVAL_MODE", "hybrid"),
            timeout_seconds=float(os.getenv("DEMO_TIMEOUT_SECONDS", "90")),
            daily_work_limit=int(os.getenv("DEMO_DAILY_WORK_LIMIT", "200")),
            public=os.getenv("DEMO_PUBLIC", "0") == "1",
        )


class QuotaExceeded(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after


class DemoSessions:
    def __init__(self, settings: DemoSettings):
        if len(settings.shared_secret) < 32 or not settings.shared_secret.isascii():
            raise ValueError("Set DEMO_PROXY_SECRET to a random ASCII secret of at least 32 characters.")
        if settings.provider not in {"mock", "groq"} or (settings.provider == "groq" and not groq_available()):
            raise ValueError("Select Mock or configure the backend Groq key before enabling Groq.")
        if (settings.retrieval_mode not in RETRIEVAL_MODES or not 0 < settings.timeout_seconds <= 105
                or settings.daily_work_limit < 1):
            raise ValueError("Invalid demo retrieval mode, timeout or daily quota.")

        state = settings.state_dir.expanduser().resolve()
        if state.is_relative_to((ROOT / ".agent_state").resolve()):
            raise ValueError("Use a separate demo state directory.")
        if settings.public and not self._is_mount(state):
            raise ValueError("Public demo state must be on a mounted persistent volume.")
        state.mkdir(parents=True, exist_ok=True)
        if any((state / name).is_symlink() for name in (
            "demo-sessions.sqlite", "demo-workspaces.sqlite", "demo-checkpoints.sqlite", "demo-tickets.sqlite"
        )):
            raise ValueError("Demo database files must reside directly in the demo state directory.")
        self.path = state / "demo-sessions.sqlite"
        self.key = settings.shared_secret.encode()
        self.daily_work_limit = settings.daily_work_limit
        self.service = ApplicationService(
            state / "demo-workspaces.sqlite", state / "demo-checkpoints.sqlite",
            ticket_path=state / "demo-tickets.sqlite", defaults=(settings.provider, settings.retrieval_mode),
        )
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS demo_sessions (
                    digest TEXT PRIMARY KEY, workspace TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS demo_quota (
                    subject TEXT NOT NULL, expires INTEGER NOT NULL, count INTEGER NOT NULL,
                    PRIMARY KEY (subject, expires)
                );
                CREATE INDEX IF NOT EXISTS demo_quota_expiry ON demo_quota (expires);
            """)

    @staticmethod
    def _is_mount(path):
        if path == path.parent:
            return False
        # Linux bind mounts can share the parent device and escape os.path.ismount.
        mountinfo = Path("/proc/self/mountinfo")
        if mountinfo.is_file():
            target = str(path).replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011").replace("\n", "\\012")
            return any(line.split()[4] == target for line in mountinfo.read_text().splitlines())
        return os.path.ismount(path)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            yield db

    def healthy(self):
        with self.connect() as db:
            db.execute("SELECT 1 FROM demo_sessions LIMIT 1").fetchone()

    def create(self):
        token = secrets.token_urlsafe(32)
        workspace = self.service.create_workspace(f"Demo {uuid4().hex}")
        # Provision a fresh copy of fictional examples in the visitor's own ticket scope.
        store = TicketStore(self.service.ticket_path)
        for index, (category, description, priority, status) in enumerate((
            ("access", "New hire cannot access the HR portal", "Medium", "Open"),
            ("network", "VPN drops during remote onboarding", "High", "In Progress"),
            ("hardware", "Loaner laptop returned to the service desk", "Low", "Resolved"),
        )):
            item = store.mutate("create_ticket", workspace, {
                "issue_type": category, "description": description, "priority": priority,
            }, f"demo-seed-create-{index}")
            if status != "Open":
                store.mutate("update_ticket", workspace, {"ticket_id": item["ticket_id"], "status": status},
                             f"demo-seed-update-{index}")
        with self.connect() as db:
            db.execute("INSERT INTO demo_sessions VALUES (?, ?, ?)",
                       (self.digest(token), workspace, int(time()) + SESSION_SECONDS))
        return token, workspace

    def digest(self, token):
        return hashlib.sha256(token.encode()).hexdigest()

    def lookup(self, token):
        if not token or len(token) != 43 or not token.isascii():
            return None
        with self.connect() as db:
            row = db.execute("SELECT workspace FROM demo_sessions WHERE digest = ? AND expires > ?",
                             (self.digest(token), int(time()))).fetchone()
        return row[0] if row else None

    def throttle(self, client_ip, category, workspace=None):
        now = int(time())
        client = hmac.digest(self.key, client_ip.encode(), "sha256").hex()
        policies = {
            "read": [(f"read:{client}", 60, 180)],
            "create": [(f"create:{client}", 3600, 12), ("create:global", 86400, 500)],
            "work": [(f"work:{workspace}", 60, 8), (f"work:{client}", 60, 20),
                     ("work:global", 86400, self.daily_work_limit)],
        }
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM demo_quota WHERE expires <= ?", (now,))
            for subject, period, ceiling in policies[category]:
                expires = now - now % period + period
                count, = db.execute("""
                    INSERT INTO demo_quota VALUES (?, ?, 1)
                    ON CONFLICT(subject, expires) DO UPDATE SET count = count + 1
                    RETURNING count
                """, (subject, expires)).fetchone()
                if count > ceiling:
                    raise QuotaExceeded(expires - now)
