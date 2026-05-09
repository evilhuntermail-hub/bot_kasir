"""
tests/test_parser.py
Unit test untuk ReceiptParser (tanpa OCR — langsung tes regex & ekstraksi)
Jalankan: pytest tests/
"""
import pytest
from src.parser import ReceiptParser

parser = ReceiptParser()


# ── Fixtures: sampel teks OCR struk ───────────────────────────

SAMPLE_RECEIPT = """
ALFAMART
Jl. Sudirman No. 10, Jakarta
Telp: 021-12345678

No. Struk : 0001/2024/01
Tanggal   : 15/01/2024  08:30

INDOMIE GORENG         2x  Rp 3.500
AQUA 600ML             1   Rp 4.000
SUSU ULTRA 250ML       3x  Rp 5.500
CHITATO 68GR           1   Rp 8.000
MINYAK BIMOLI 1L       1   Rp 21.500

-------------------------------
SubTotal                   Rp 56.000
Diskon Member              Rp  2.000
Total                      Rp 54.000
Tunai                      Rp 60.000
Kembali                    Rp  6.000

Terima kasih telah berbelanja!
"""

SAMPLE_RECEIPT_2 = """
INDOMARET
15-02-2024
Kasir: Siti

BERAS PANDAN 5KG    1    Rp 65.000
TELUR AYAM 10PCS    1    Rp 28.000
SABUN LIFEBUOY      2x   Rp 5.500
SAMPO PANTENE 90ML  1    Rp 18.500

Total               Rp 117.000
"""


# ── Test Ekstrak Nama Toko ─────────────────────────────────────

def test_extract_store_alfamart():
    store = parser._extract_store(SAMPLE_RECEIPT)
    assert store is not None
    assert "alfamart" in store.lower()

def test_extract_store_indomaret():
    store = parser._extract_store(SAMPLE_RECEIPT_2)
    assert store is not None
    assert "indomaret" in store.lower()


# ── Test Ekstrak Tanggal ───────────────────────────────────────

def test_extract_date_slash():
    date = parser._extract_date(SAMPLE_RECEIPT)
    assert date == "15/01/2024"

def test_extract_date_dash():
    date = parser._extract_date(SAMPLE_RECEIPT_2)
    assert date == "15/02/2024"


# ── Test Ekstrak Total ─────────────────────────────────────────

def test_extract_total():
    total = parser._extract_total(SAMPLE_RECEIPT)
    assert total == 54000.0

def test_extract_total_2():
    total = parser._extract_total(SAMPLE_RECEIPT_2)
    assert total == 117000.0


# ── Test Ekstrak Items ─────────────────────────────────────────

def test_extract_items_count():
    items = parser._extract_items(SAMPLE_RECEIPT)
    # Harus ada setidaknya 4 item (total/diskon/tunai harus difilter)
    assert len(items) >= 4

def test_extract_items_no_skip_keywords():
    items = parser._extract_items(SAMPLE_RECEIPT)
    names_lower = [it.name.lower() for it in items]
    # Baris non-item harus sudah dibuang
    for forbidden in ["total", "diskon", "tunai", "kembali", "subtotal", "terima"]:
        assert not any(forbidden in n for n in names_lower), \
            f"Keyword '{forbidden}' seharusnya sudah difilter"

def test_extract_items_prices_positive():
    items = parser._extract_items(SAMPLE_RECEIPT)
    for it in items:
        assert it.unit_price > 0, f"Harga harus > 0, dapat: {it}"

def test_extract_item_indomie():
    items = parser._extract_items(SAMPLE_RECEIPT)
    names_lower = [it.name.lower() for it in items]
    assert any("indomie" in n for n in names_lower)

def test_extract_item_aqua():
    items = parser._extract_items(SAMPLE_RECEIPT)
    names_lower = [it.name.lower() for it in items]
    assert any("aqua" in n for n in names_lower)

def test_extract_qty():
    items = parser._extract_items(SAMPLE_RECEIPT)
    indomie = next((it for it in items if "indomie" in it.name.lower()), None)
    assert indomie is not None
    assert indomie.qty == 2

def test_extract_items_receipt_2():
    items = parser._extract_items(SAMPLE_RECEIPT_2)
    names_lower = [it.name.lower() for it in items]
    assert any("beras" in n for n in names_lower)
    assert any("telur" in n for n in names_lower)


# ── Test Normalise & Parse Price ───────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("12.500", 12500.0),
    ("12,500", 12500.0),
    ("1.200.000", 1200000.0),
    ("5000", 5000.0),
])
def test_to_float(raw, expected):
    assert parser._to_float(raw) == expected

def test_to_float_invalid():
    assert parser._to_float("abc") is None


# ── Test Dedup ─────────────────────────────────────────────────

def test_dedup():
    from src.parser import ReceiptItem
    items = [
        ReceiptItem("Indomie Goreng", 2, 3500.0, 7000.0),
        ReceiptItem("Indomie Goreng", 2, 3500.0, 7000.0),  # duplikat
        ReceiptItem("Aqua 600Ml",     1, 4000.0, 4000.0),
    ]
    result = parser._deduplicate(items)
    assert len(result) == 2
