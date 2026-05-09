"""
database.py — PostgreSQL handler menggunakan psycopg2.

Skema tabel:
┌─────────────────┐    ┌──────────────────┐    ┌────────────────────┐
│    receipts     │    │      items       │    │   price_history    │
├─────────────────┤    ├──────────────────┤    ├────────────────────┤
│ id (PK)         │    │ id (PK)          │◄───│ item_id (FK)       │
│ user_id         │    │ user_id          │    │ receipt_id (FK)    │
│ store_name      │◄───│ store_name       │    │ user_id            │
│ receipt_date    │    │ name             │    │ price              │
│ total_amount    │    │ name_normalized  │    │ qty                │
│ scanned_at      │    │ last_price       │    │ store_name         │
└─────────────────┘    │ last_seen        │    │ recorded_at        │
                       └──────────────────┘    └────────────────────┘
"""
import logging
import re
from contextlib import contextmanager
from typing import Optional

import psycopg2
import psycopg2.extras
from psycopg2.extras import RealDictCursor

from src.config import DATABASE_URL

logger = logging.getLogger(__name__)


class Database:
    """Thread-safe PostgreSQL wrapper untuk bot struk."""

    def __init__(self):
        self._conn: Optional[psycopg2.extensions.connection] = None

    # ── Koneksi ────────────────────────────────────────────────

    def _connection(self):
        """Kembalikan koneksi; reconnect kalau sudah tertutup."""
        if self._conn is None or self._conn.closed:
            self._conn = psycopg2.connect(DATABASE_URL, sslmode="require")
        return self._conn

    @contextmanager
    def _cursor(self, dict_row=True):
        """Context manager: buka cursor, commit atau rollback otomatis."""
        conn = self._connection()
        factory = RealDictCursor if dict_row else None
        cur = conn.cursor(cursor_factory=factory)
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()

    # ── Inisialisasi ────────────────────────────────────────────

    def init_db(self):
        """Buat semua tabel jika belum ada. Dipanggil sekali saat startup."""
        with self._cursor(dict_row=False) as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS receipts (
                    id            SERIAL PRIMARY KEY,
                    user_id       BIGINT        NOT NULL,
                    store_name    TEXT,
                    receipt_date  TEXT,
                    total_amount  NUMERIC(12,2),
                    scanned_at    TIMESTAMPTZ   NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS items (
                    id               SERIAL PRIMARY KEY,
                    user_id          BIGINT        NOT NULL,
                    name             TEXT          NOT NULL,
                    name_normalized  TEXT          NOT NULL,
                    last_price       NUMERIC(12,2),
                    last_seen        TIMESTAMPTZ,
                    store_name       TEXT,
                    UNIQUE (user_id, name_normalized)
                );

                CREATE TABLE IF NOT EXISTS price_history (
                    id           SERIAL PRIMARY KEY,
                    user_id      BIGINT        NOT NULL,
                    item_id      INTEGER       NOT NULL REFERENCES items(id)  ON DELETE CASCADE,
                    receipt_id   INTEGER                REFERENCES receipts(id) ON DELETE SET NULL,
                    price        NUMERIC(12,2) NOT NULL,
                    qty          INTEGER       NOT NULL DEFAULT 1,
                    store_name   TEXT,
                    recorded_at  TIMESTAMPTZ   NOT NULL DEFAULT NOW()
                );

                CREATE INDEX IF NOT EXISTS idx_items_user_name
                    ON items (user_id, name_normalized);

                CREATE INDEX IF NOT EXISTS idx_ph_item_time
                    ON price_history (item_id, recorded_at DESC);
            """)
        logger.info("Database initialized.")

    # ── Simpan Struk ────────────────────────────────────────────

    def save_receipt(self, user_id: int, receipt: dict) -> tuple[int, dict]:
        """
        Simpan satu struk. Kembalikan:
          - jumlah item berhasil disimpan
          - dict { nama_item: pct_change } perubahan harga
            (None  = item baru, float = % perubahan vs harga sebelumnya)
        """
        saved = 0
        price_changes: dict[str, Optional[float]] = {}

        with self._cursor() as cur:
            # 1) Insert header receipt
            cur.execute("""
                INSERT INTO receipts (user_id, store_name, receipt_date, total_amount)
                VALUES (%s, %s, %s, %s)
                RETURNING id
            """, (
                user_id,
                receipt.get("store_name"),
                receipt.get("date"),
                receipt.get("total"),
            ))
            receipt_id = cur.fetchone()["id"]

            # 2) Loop item
            for item in receipt.get("items", []):
                name: str = item["name"].strip()
                if not name or len(name) < 2:
                    continue

                norm = self._normalize(name)
                price = float(item["unit_price"])
                qty   = int(item.get("qty", 1))
                store = receipt.get("store_name")

                # Cek apakah item sudah ada
                cur.execute("""
                    SELECT id, last_price FROM items
                    WHERE user_id = %s AND name_normalized = %s
                """, (user_id, norm))
                existing = cur.fetchone()

                if existing:
                    item_id    = existing["id"]
                    prev_price = float(existing["last_price"]) if existing["last_price"] else None
                    pct_change = (
                        round(((price - prev_price) / prev_price) * 100, 2)
                        if prev_price and prev_price > 0
                        else None
                    )
                    price_changes[name] = pct_change

                    cur.execute("""
                        UPDATE items
                        SET last_price = %s, last_seen = NOW(), store_name = %s
                        WHERE id = %s
                    """, (price, store, item_id))
                else:
                    # Item baru
                    price_changes[name] = None
                    cur.execute("""
                        INSERT INTO items
                            (user_id, name, name_normalized, last_price, last_seen, store_name)
                        VALUES (%s, %s, %s, %s, NOW(), %s)
                        RETURNING id
                    """, (user_id, name, norm, price, store))
                    item_id = cur.fetchone()["id"]

                # Catat ke riwayat harga
                cur.execute("""
                    INSERT INTO price_history
                        (user_id, item_id, receipt_id, price, qty, store_name)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (user_id, item_id, receipt_id, price, qty, store))

                saved += 1

        return saved, price_changes

    # ── Query ───────────────────────────────────────────────────

    def search_items(self, user_id: int, keyword: str) -> list[dict]:
        """Cari barang berdasarkan keyword (ILIKE fuzzy search)."""
        pattern = f"%{self._normalize(keyword)}%"
        with self._cursor() as cur:
            cur.execute("""
                SELECT
                    i.name,
                    i.last_price,
                    i.last_seen,
                    i.store_name,
                    (SELECT ph.price
                     FROM price_history ph
                     WHERE ph.item_id = i.id
                     ORDER BY ph.recorded_at ASC
                     LIMIT 1) AS first_price
                FROM items i
                WHERE i.user_id = %s
                  AND i.name_normalized ILIKE %s
                ORDER BY i.last_seen DESC
                LIMIT 10
            """, (user_id, pattern))
            rows = cur.fetchall()

        return [self._enrich_change(dict(r)) for r in rows]

    def get_price_history(self, user_id: int, keyword: str, limit: int = 12) -> list[dict]:
        """Ambil riwayat harga suatu item (urut dari lama ke baru)."""
        pattern = f"%{self._normalize(keyword)}%"
        with self._cursor() as cur:
            # Cari item paling relevan dulu
            cur.execute("""
                SELECT id, name FROM items
                WHERE user_id = %s AND name_normalized ILIKE %s
                ORDER BY last_seen DESC LIMIT 1
            """, (user_id, pattern))
            item = cur.fetchone()
            if not item:
                return []

            cur.execute("""
                SELECT
                    ph.price,
                    ph.qty,
                    ph.store_name,
                    ph.recorded_at,
                    i.name
                FROM price_history ph
                JOIN items i ON i.id = ph.item_id
                WHERE ph.item_id = %s AND ph.user_id = %s
                ORDER BY ph.recorded_at ASC
                LIMIT %s
            """, (item["id"], user_id, limit))
            return [dict(r) for r in cur.fetchall()]

    def get_all_items(self, user_id: int) -> list[dict]:
        """Semua item milik user, urut nama."""
        with self._cursor() as cur:
            cur.execute("""
                SELECT
                    i.name,
                    i.last_price,
                    i.last_seen,
                    i.store_name,
                    (SELECT ph.price
                     FROM price_history ph
                     WHERE ph.item_id = i.id
                     ORDER BY ph.recorded_at ASC
                     LIMIT 1) AS first_price
                FROM items i
                WHERE i.user_id = %s
                ORDER BY i.name_normalized ASC
            """, (user_id,))
            rows = cur.fetchall()
        return [self._enrich_change(dict(r)) for r in rows]

    # ── Helpers ─────────────────────────────────────────────────

    @staticmethod
    def _normalize(text: str) -> str:
        """Normalisasi nama untuk penyimpanan & pencarian case-insensitive."""
        text = text.lower().strip()
        text = re.sub(r"\s+", " ", text)
        return text

    @staticmethod
    def _enrich_change(row: dict) -> dict:
        """Hitung % perubahan harga dari first_price → last_price."""
        first = float(row.get("first_price") or 0)
        last  = float(row.get("last_price")  or 0)
        pct   = None
        if first > 0 and last > 0:
            pct = round(((last - first) / first) * 100, 2)
        row["price_change_pct"] = pct
        row["last_price"] = last
        return row
