"""
config.py — Konfigurasi dari environment variables.
Jangan pernah hardcode token/credentials di kode!
"""
import os
from dotenv import load_dotenv

load_dotenv()  # Baca file .env saat development lokal

# ── Wajib ada ─────────────────────────────────────────────────
BOT_TOKEN: str = os.environ["BOT_TOKEN"]
DATABASE_URL: str = os.environ["DATABASE_URL"]
