"""Daily per-teacher quotas. Queue reservations share the caller's transaction."""
import os
import sqlite3
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

SHANGHAI = timezone(timedelta(hours=8))


class QuotaExceededError(Exception):
    def __init__(self, kind, limit, used):
        self.kind, self.limit, self.used = kind, limit, used
        label = {"ai_grade": " AI 批改", "ocr": "图片识别"}[kind]
        self.message = f"今日{label}次数已达上限（{limit} 次），如需提高配额请联系平台管理员。"
        super().__init__(self.message)


def migrate(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS daily_usage_quota(
        owner_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
        PRIMARY KEY(owner_id, day, kind))""")


def get_limits():
    def limit(key):
        try:
            return max(0, int(os.getenv(key, '0')))
        except ValueError:
            return 0
    return dict(ai_grade=limit('DAILY_AI_GRADE_LIMIT'), ocr=limit('DAILY_OCR_LIMIT'))


def check_and_consume(db, owner_id, kind, amount=1):
    limit = get_limits()[kind]
    if not limit or owner_id is None or amount == 0:
        return
    if type(amount) is not int or amount < 0:
        raise ValueError('配额用量须为正整数')
    if isinstance(db, sqlite3.Connection):
        context = nullcontext(db) if db.in_transaction else db
    else:
        context = db()
    with context as conn:
        if not conn.in_transaction:
            conn.execute('BEGIN IMMEDIATE')
        now = datetime.now(SHANGHAI)
        key = (owner_id, now.date().isoformat(), kind)
        row = conn.execute('SELECT count FROM daily_usage_quota WHERE owner_id=? AND day=? AND kind=?', key).fetchone()
        used = row[0] if row else 0
        if used + amount > limit:
            raise QuotaExceededError(kind, limit, used)
        conn.execute("""INSERT INTO daily_usage_quota(owner_id,day,kind,count,updated_at)
            VALUES(?,?,?,?,?) ON CONFLICT(owner_id,day,kind) DO UPDATE SET
            count=count+excluded.count, updated_at=excluded.updated_at""", (*key, amount, now.isoformat()))


def get_today_usage_by_owner(conn):
    day = datetime.now(SHANGHAI).date().isoformat()
    usage = {}
    for owner, kind, count in conn.execute('SELECT owner_id,kind,count FROM daily_usage_quota WHERE day=?', (day,)):
        usage.setdefault(owner, dict(ai_grade=0, ocr=0))[kind] = count
    return usage
