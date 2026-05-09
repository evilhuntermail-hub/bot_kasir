"""
formatter.py — Format pesan Telegram dari data struk/harga.
Semua output menggunakan MarkdownV2.
"""
import re
from typing import Optional


# ──────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────

_MD_SPECIAL = r"\_*[]()~`>#+-=|{}.!"

def esc(text) -> str:
    """Escape karakter MarkdownV2."""
    return "".join(f"\\{c}" if c in _MD_SPECIAL else c for c in str(text))

def rp(amount: float) -> str:
    """Format angka ke Rp 12.500 (escape titik untuk MD2)."""
    return esc(f"Rp {amount:,.0f}".replace(",", "."))

def trend_icon(pct: Optional[float]) -> str:
    if pct is None:       return "🆕"
    if pct > 10:          return "🔴⬆"
    if pct > 0:           return "🟠↑"
    if pct < -10:         return "🟢⬇"
    if pct < 0:           return "🟡↓"
    return "⚪→"

def trend_label(pct: Optional[float]) -> str:
    if pct is None:       return "baru"
    if pct == 0:          return "sama"
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.1f}%"


# ──────────────────────────────────────────────────────────────
# Format hasil scan struk
# ──────────────────────────────────────────────────────────────

def format_receipt_result(receipt: dict, saved: int, changes: dict) -> str:
    """
    Laporan setelah scan foto struk.
    Menampilkan daftar item beserta indikator naik/turun harga.
    """
    lines = []

    # Header
    store = receipt.get("store_name")
    date  = receipt.get("date")
    if store:
        lines.append(f"🏪 *{esc(store)}*")
    if date:
        lines.append(f"📅 {esc(date)}")
    lines.append(f"\n✅ *{saved} item berhasil disimpan*\n")

    # Item list
    for item in receipt.get("items", []):
        name      = item["name"]
        price     = item["unit_price"]
        qty       = item.get("qty", 1)
        pct       = changes.get(name)
        icon      = trend_icon(pct)
        label     = trend_label(pct)

        qty_str   = f" ×{qty}" if qty > 1 else ""
        lines.append(
            f"{icon} *{esc(name)}*{esc(qty_str)}\n"
            f"    {rp(price)}  _{esc(label)}_"
        )

    # Total
    total = receipt.get("total")
    if total:
        lines.append(f"\n💰 *Total: {rp(total)}*")

    return "\n".join(lines)


# ──────────────────────────────────────────────────────────────
# Format pencarian /cek
# ──────────────────────────────────────────────────────────────

def format_item_search(keyword: str, results: list[dict]) -> str:
    lines = [f"🔍 Hasil untuk *\"{esc(keyword)}\"*:\n"]
    for item in results:
        pct       = item.get("price_change_pct")
        icon      = trend_icon(pct)
        label     = trend_label(pct)
        store     = item.get("store_name") or "\\-"
        last_seen = item.get("last_seen")
        date_str  = last_seen.strftime("%d/%m/%Y") if last_seen else "\\-"

        lines.append(
            f"{icon} *{esc(item['name'])}*\n"
            f"    💰 {rp(item['last_price'])}  _{esc(label)}_\n"
            f"    🏪 {esc(store)}  📅 {esc(date_str)}"
        )
    return "\n\n".join(lines)


# ──────────────────────────────────────────────────────────────
# Format riwayat harga /riwayat
# ──────────────────────────────────────────────────────────────

def format_history(history: list[dict]) -> str:
    if not history:
        return "📭 Tidak ada riwayat\\."

    name = history[0]["name"]
    lines = [f"📈 *Riwayat harga: {esc(name)}*\n"]

    prev_price = None
    for row in history:
        price     = float(row["price"])
        store     = row.get("store_name") or "-"
        recorded  = row["recorded_at"]
        date_str  = recorded.strftime("%d/%m/%Y") if recorded else "-"

        if prev_price is None:
            diff_str = "📌 pertama"
        elif price > prev_price:
            diff = price - prev_price
            diff_str = f"🔴 \\+{rp(diff)}"
        elif price < prev_price:
            diff = prev_price - price
            diff_str = f"🟢 \\-{rp(diff)}"
        else:
            diff_str = "⚪ sama"

        lines.append(
            f"• {esc(date_str)} — {rp(price)}\n"
            f"    {diff_str}  🏪 {esc(store)}"
        )
        prev_price = price

    # Ringkasan total perubahan
    if len(history) > 1:
        first = float(history[0]["price"])
        last  = float(history[-1]["price"])
        if first > 0:
            total_pct = ((last - first) / first) * 100
            sign = "+" if total_pct >= 0 else ""
            lines.append(
                f"\n📊 Total perubahan: _{esc(f'{sign}{total_pct:.1f}%')}_"
            )

    return "\n".join(lines)
