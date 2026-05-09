"""
Bot Telegram: Pencatat Harga Struk Belanja
Entry point utama
"""
import logging
import os
import tempfile

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from src.config import BOT_TOKEN
from src.database import Database
from src.parser import ReceiptParser
from src.formatter import format_receipt_result, format_item_search, format_history

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

db = Database()
parser = ReceiptParser()


# ──────────────────────────────────────────────────────────────
# COMMAND HANDLERS
# ──────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"👋 Halo *{name}*\\! Saya bot pencatat harga struk belanja\\.\n\n"
        "📋 *Cara pakai:*\n"
        "• Kirim 📷 *foto struk* → saya parse otomatis\n"
        "• `/cek indomie` → cek harga terakhir\n"
        "• `/riwayat indomie` → lihat histori harga\n"
        "• `/daftar` → semua barang tercatat\n"
        "• `/bantuan` → panduan lengkap",
        parse_mode="MarkdownV2",
    )


async def cmd_bantuan(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 *PANDUAN BOT STRUK*\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📷 *Kirim Foto Struk*\n"
        "Bot otomatis:\n"
        "  \\- Baca item, qty, harga\n"
        "  \\- Simpan ke database\n"
        "  \\- Deteksi naik/turun harga\n\n"
        "━━━━━━━━━━━━━━━\n"
        "🔍 *Cari Harga*\n"
        "`/cek indomie goreng`\n"
        "`/cek minyak`\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📈 *Riwayat Harga*\n"
        "`/riwayat susu ultra`\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📦 *Semua Barang*\n"
        "`/daftar` — list barang tersimpan",
        parse_mode="MarkdownV2",
    )


async def cmd_cek(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Cek harga terakhir sebuah barang: /cek <nama>"""
    if not ctx.args:
        await update.message.reply_text(
            "❌ Contoh penggunaan:\n`/cek indomie goreng`",
            parse_mode="Markdown",
        )
        return

    keyword = " ".join(ctx.args).strip()
    user_id = update.effective_user.id
    results = db.search_items(user_id, keyword)

    if not results:
        await update.message.reply_text(
            f"🔍 Barang *\"{keyword}\"* belum pernah dicatat\\.\n"
            "Coba kirim foto struk yang mengandung barang ini\\!",
            parse_mode="MarkdownV2",
        )
        return

    await update.message.reply_text(
        format_item_search(keyword, results),
        parse_mode="MarkdownV2",
    )


async def cmd_riwayat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Histori harga sebuah barang: /riwayat <nama>"""
    if not ctx.args:
        await update.message.reply_text(
            "❌ Contoh: `/riwayat indomie goreng`", parse_mode="Markdown"
        )
        return

    keyword = " ".join(ctx.args).strip()
    user_id = update.effective_user.id
    history = db.get_price_history(user_id, keyword)

    if not history:
        await update.message.reply_text(
            f"📭 Belum ada riwayat untuk *\"{keyword}\"*\\.",
            parse_mode="MarkdownV2",
        )
        return

    await update.message.reply_text(
        format_history(history),
        parse_mode="MarkdownV2",
    )


async def cmd_daftar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Tampilkan semua barang yang pernah dicatat"""
    user_id = update.effective_user.id
    items = db.get_all_items(user_id)

    if not items:
        await update.message.reply_text(
            "📭 Belum ada barang tercatat\\.\nKirim foto struk untuk mulai\\!",
            parse_mode="MarkdownV2",
        )
        return

    lines = [f"📦 *Daftar Barang \\({len(items)} item\\)*\n"]
    for i, item in enumerate(items, 1):
        trend = _trend_emoji(item["price_change_pct"])
        price_fmt = f"{item['last_price']:,.0f}".replace(",", "\\.")
        lines.append(f"{i}\\. {escape_md(item['name'])} {trend} — Rp {price_fmt}")

    text = "\n".join(lines)
    # Kirim dalam potongan jika terlalu panjang
    for chunk in _split_chunks(text, 4000):
        await update.message.reply_text(chunk, parse_mode="MarkdownV2")


# ──────────────────────────────────────────────────────────────
# PHOTO HANDLER — Inti bot
# ──────────────────────────────────────────────────────────────

async def handle_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Terima foto struk, jalankan OCR, simpan, laporkan hasilnya."""
    status_msg = await update.message.reply_text(
        "⏳ Memproses struk\\.\\.\\. mohon tunggu sebentar\\.",
        parse_mode="MarkdownV2",
    )

    try:
        # 1) Download foto terbaik (resolusi tertinggi)
        photo_file = await update.message.photo[-1].get_file()
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            await photo_file.download_to_drive(tmp.name)
            tmp_path = tmp.name

        # 2) OCR + Parse
        receipt = parser.parse(tmp_path)
        os.unlink(tmp_path)

        if not receipt["items"]:
            await status_msg.edit_text(
                "❌ *Gagal membaca struk\\.*\n\n"
                "Tips foto yang baik:\n"
                "• Cahaya cukup terang\n"
                "• Struk tidak terlipat\n"
                "• Foto dari atas, tidak miring\n"
                "• Resolusi cukup tinggi",
                parse_mode="MarkdownV2",
            )
            return

        # 3) Simpan ke DB, dapatkan perubahan harga
        user_id = update.effective_user.id
        saved_count, price_changes = db.save_receipt(user_id, receipt)

        # 4) Format & kirim hasil
        response = format_receipt_result(receipt, saved_count, price_changes)
        await status_msg.edit_text(response, parse_mode="MarkdownV2")

    except Exception as e:
        logger.error("handle_photo error", exc_info=True)
        await status_msg.edit_text(
            "❌ Terjadi kesalahan teknis\\. Coba lagi ya\\!",
            parse_mode="MarkdownV2",
        )


# ──────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────

def _trend_emoji(pct):
    if pct is None:
        return "🆕"
    if pct > 10:
        return "🔴⬆"
    if pct > 0:
        return "🟠↑"
    if pct < -10:
        return "🟢⬇"
    if pct < 0:
        return "🟡↓"
    return "⚪→"

def escape_md(text: str) -> str:
    """Escape karakter khusus MarkdownV2."""
    special = r"\_*[]()~`>#+-=|{}.!"
    return "".join(f"\\{c}" if c in special else c for c in str(text))

def _split_chunks(text: str, max_len: int):
    chunks = []
    while len(text) > max_len:
        cut = text.rfind("\n", 0, max_len)
        if cut == -1:
            cut = max_len
        chunks.append(text[:cut])
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


# ──────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────

def main():
    db.init_db()  # Buat tabel jika belum ada

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("bantuan",  cmd_bantuan))
    app.add_handler(CommandHandler("help",     cmd_bantuan))
    app.add_handler(CommandHandler("cek",      cmd_cek))
    app.add_handler(CommandHandler("riwayat",  cmd_riwayat))
    app.add_handler(CommandHandler("daftar",   cmd_daftar))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))

    logger.info("Bot mulai polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
