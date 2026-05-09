"""
parser.py — OCR struk belanja Indonesia
Menggunakan Tesseract + OpenCV untuk pre-processing gambar,
lalu regex untuk ekstrak item, qty, dan harga.
"""
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np
import pytesseract
from PIL import Image

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────

@dataclass
class ReceiptItem:
    name: str
    qty: int
    unit_price: float
    subtotal: float


@dataclass
class Receipt:
    store_name: Optional[str]
    date_str: Optional[str]
    items: list[ReceiptItem]
    total: Optional[float]
    raw_text: str = ""

    def to_dict(self) -> dict:
        return {
            "store_name": self.store_name,
            "date": self.date_str,
            "total": self.total,
            "items": [
                {
                    "name": it.name,
                    "qty": it.qty,
                    "unit_price": it.unit_price,
                    "subtotal": it.subtotal,
                }
                for it in self.items
            ],
        }


# ──────────────────────────────────────────────────────────────
# Parser utama
# ──────────────────────────────────────────────────────────────

class ReceiptParser:
    """
    Tahapan parse:
    1. Pre-process gambar (grayscale, denoise, threshold, deskew)
    2. OCR dengan Tesseract (bahasa Indonesia + Inggris)
    3. Split teks per baris
    4. Regex: ekstrak harga, qty, nama
    5. Filter baris non-item (total, bayar, diskon, dll)
    """

    # ── Regex ─────────────────────────────────────────────────

    # Harga Indonesia: 12.500 / 12,500 / Rp12500
    RE_PRICE = re.compile(
        r"(?:Rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+|\d{4,7})\b"
    )

    # Qty: 2x | @3 | 3 pcs | 500gr
    RE_QTY = re.compile(
        r"(\d+)\s*[xX@]|[xX@]\s*(\d+)"
        r"|(\d+)\s*(?:pcs?|buah|unit|lusin|kg|gr|g|ltr?|ml|dus|pak|bks|box)\b",
        re.IGNORECASE,
    )

    # Baris yang PASTI bukan item
    RE_SKIP = re.compile(
        r"\b(?:total|subtotal|sub\s*total|grand\s*total|jumlah|tagihan|"
        r"tunai|kembalian|kembali|bayar|ppn|pajak|tax|diskon|discount|"
        r"void|cash|change|payment|member|poin|point|bonus|promo|"
        r"kasir|operator|shift|npwp|siup|www\.|telp|no\.?\s*struk|"
        r"terima\s*kasih|thank\s*you|selamat)\b",
        re.IGNORECASE,
    )

    # Baris pemisah / dekorasi
    RE_DIVIDER = re.compile(r"^[-=_*\.]{3,}$")

    # Nama toko ternama
    RE_STORE = re.compile(
        r"\b(alfamart|indomaret|hypermart|giant|carrefour|lotte\s*mart|"
        r"transmart|superindo|hero\s*supermarket|yogya|borma|ramayana|"
        r"matahari\s*dept|lottemart)\b",
        re.IGNORECASE,
    )

    # Tanggal: DD/MM/YYYY atau D Jan YYYY
    RE_DATE_NUM  = re.compile(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})")
    RE_DATE_TEXT = re.compile(
        r"(\d{1,2})\s+"
        r"(jan(?:uari)?|feb(?:ruari)?|mar(?:et)?|apr(?:il)?|mei|"
        r"jun(?:i)?|jul(?:i)?|agu(?:stus)?|sep(?:tember)?|"
        r"okt(?:ober)?|nov(?:ember)?|des(?:ember)?)"
        r"\s+(\d{2,4})",
        re.IGNORECASE,
    )

    MONTH_MAP = {
        "jan": 1, "januari": 1, "feb": 2, "februari": 2,
        "mar": 3, "maret": 3, "apr": 4, "april": 4,
        "mei": 5, "jun": 6, "juni": 6, "jul": 7, "juli": 7,
        "agu": 8, "agustus": 8, "sep": 9, "september": 9,
        "okt": 10, "oktober": 10, "nov": 11, "november": 11,
        "des": 12, "desember": 12,
    }

    # ── Tesseract config ──────────────────────────────────────
    TESS_CONFIG = "--oem 3 --psm 6 -l ind+eng"

    # ──────────────────────────────────────────────────────────

    def parse(self, image_path: str) -> dict:
        """
        Public API. Terima path gambar, kembalikan dict:
        {
          store_name, date, total,
          items: [{name, qty, unit_price, subtotal}, ...]
        }
        """
        try:
            raw_text = self._ocr(image_path)
            logger.debug("OCR raw:\n%s", raw_text[:800])
            receipt = Receipt(
                store_name = self._extract_store(raw_text),
                date_str   = self._extract_date(raw_text),
                items      = self._extract_items(raw_text),
                total      = self._extract_total(raw_text),
                raw_text   = raw_text,
            )
            logger.info(
                "Parsed: store=%s, date=%s, items=%d, total=%s",
                receipt.store_name, receipt.date_str,
                len(receipt.items), receipt.total,
            )
            return receipt.to_dict()

        except Exception:
            logger.error("parse() failed", exc_info=True)
            return {"store_name": None, "date": None, "total": None, "items": []}

    # ──────────────────────────────────────────────────────────
    # STEP 1 — OCR
    # ──────────────────────────────────────────────────────────

    def _ocr(self, path: str) -> str:
        img = cv2.imread(path)
        if img is None:
            raise FileNotFoundError(f"Tidak bisa buka gambar: {path}")
        processed = self._preprocess(img)
        pil_img = Image.fromarray(processed)
        return pytesseract.image_to_string(pil_img, config=self.TESS_CONFIG)

    def _preprocess(self, img: np.ndarray) -> np.ndarray:
        """
        Pipeline pre-processing:
        Grayscale → Upscale → Denoise → AdaptiveThreshold → Deskew
        """
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # Upscale kalau lebar < 1000px (OCR lebih akurat)
        h, w = gray.shape
        if w < 1000:
            scale = 1000 / w
            gray = cv2.resize(
                gray, None, fx=scale, fy=scale,
                interpolation=cv2.INTER_CUBIC
            )

        # Denoise
        gray = cv2.fastNlMeansDenoising(gray, h=10, templateWindowSize=7, searchWindowSize=21)

        # Binarisasi adaptif (robust terhadap pencahayaan tidak merata)
        binary = cv2.adaptiveThreshold(
            gray, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=31,
            C=10,
        )

        # Koreksi kemiringan
        binary = self._deskew(binary)
        return binary

    def _deskew(self, img: np.ndarray) -> np.ndarray:
        """Rotate gambar agar teks lurus horizontal."""
        try:
            coords = np.column_stack(np.where(img < 127))
            if len(coords) < 100:
                return img
            angle = cv2.minAreaRect(coords)[-1]
            if angle < -45:
                angle = 90 + angle
            if abs(angle) < 0.5:
                return img
            (h, w) = img.shape
            center = (w // 2, h // 2)
            M = cv2.getRotationMatrix2D(center, angle, 1.0)
            return cv2.warpAffine(
                img, M, (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )
        except Exception:
            return img

    # ──────────────────────────────────────────────────────────
    # STEP 2 — Ekstrak metadata
    # ──────────────────────────────────────────────────────────

    def _extract_store(self, text: str) -> Optional[str]:
        m = self.RE_STORE.search(text)
        if m:
            return m.group(0).title()
        # Fallback: baris pertama yang terlihat seperti nama toko
        for line in text.splitlines()[:6]:
            line = line.strip()
            if (
                4 < len(line) < 35
                and not self.RE_SKIP.search(line)
                and not self.RE_DIVIDER.match(line)
                and not any(ch.isdigit() for ch in line[:3])
            ):
                return line.title()
        return None

    def _extract_date(self, text: str) -> Optional[str]:
        # Format numerik DD/MM/YYYY
        m = self.RE_DATE_NUM.search(text)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = y + 2000 if y < 100 else y
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{d:02d}/{mo:02d}/{y}"

        # Format teks "12 Januari 2024"
        m = self.RE_DATE_TEXT.search(text)
        if m:
            d = int(m.group(1))
            mo = self.MONTH_MAP.get(m.group(2).lower())
            y = int(m.group(3))
            y = y + 2000 if y < 100 else y
            if mo and 1 <= d <= 31:
                return f"{d:02d}/{mo:02d}/{y}"
        return None

    def _extract_total(self, text: str) -> Optional[float]:
        pattern = re.compile(
            r"(?:total|grand\s*total|jumlah|tagihan)\s*[:\-]?\s*"
            r"(?:Rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+|\d{4,})",
            re.IGNORECASE,
        )
        m = pattern.search(text)
        return self._to_float(m.group(1)) if m else None

    # ──────────────────────────────────────────────────────────
    # STEP 3 — Ekstrak item
    # ──────────────────────────────────────────────────────────

    def _extract_items(self, text: str) -> list[ReceiptItem]:
        lines = [l.strip() for l in text.splitlines()]
        items = []
        i = 0

        while i < len(lines):
            line = lines[i]
            i += 1

            if not line or len(line) < 4:
                continue
            if self.RE_DIVIDER.match(line):
                continue
            if self.RE_SKIP.search(line):
                continue

            prices = self._find_prices(line)

            # Coba gabung dengan baris berikutnya (nama di baris atas, harga di bawah)
            if not prices and i < len(lines):
                next_line = lines[i]
                if not self.RE_SKIP.search(next_line):
                    prices_next = self._find_prices(next_line)
                    if prices_next:
                        line = line + " " + next_line
                        prices = self._find_prices(line)
                        i += 1  # Lewati baris berikutnya

            if not prices:
                continue

            item = self._build_item(line, prices)
            if item:
                items.append(item)

        return self._deduplicate(items)

    def _build_item(self, line: str, prices: list[float]) -> Optional[ReceiptItem]:
        # Ambil harga terakhir di baris (biasanya subtotal)
        subtotal = prices[-1]

        qty = self._find_qty(line)
        unit_price = subtotal / qty if qty > 1 else subtotal

        # Bersihkan nama
        name = self._clean_name(line, prices)
        if not name or len(name) < 2:
            return None

        return ReceiptItem(
            name=name,
            qty=qty,
            unit_price=unit_price,
            subtotal=subtotal,
        )

    def _clean_name(self, line: str, prices: list[float]) -> str:
        """Hapus angka harga & qty dari baris, sisakan nama barang."""
        cleaned = line

        # Hapus semua pola harga
        cleaned = self.RE_PRICE.sub(" ", cleaned)

        # Hapus qty pattern
        cleaned = self.RE_QTY.sub(" ", cleaned)

        # Hapus simbol Rp, tanda baca berlebih
        cleaned = re.sub(r"Rp\.?", " ", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"[^A-Za-z0-9\s\-\/]", " ", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

        # Buang bagian yang terlalu pendek di kiri/kanan
        cleaned = re.sub(r"^\W+", "", cleaned).strip()

        return cleaned.title()

    def _find_prices(self, line: str) -> list[float]:
        results = []
        for m in self.RE_PRICE.finditer(line):
            val = self._to_float(m.group(1))
            if val is not None and val >= 100:   # Min Rp100 supaya tidak noise
                results.append(val)
        return results

    def _find_qty(self, line: str) -> int:
        m = self.RE_QTY.search(line)
        if m:
            for grp in m.groups():
                if grp:
                    try:
                        q = int(grp)
                        if 1 <= q <= 999:
                            return q
                    except ValueError:
                        pass
        return 1

    def _to_float(self, s: str) -> Optional[float]:
        """Ubah '12.500' atau '12,500' → 12500.0"""
        try:
            return float(s.replace(".", "").replace(",", ""))
        except Exception:
            return None

    def _deduplicate(self, items: list[ReceiptItem]) -> list[ReceiptItem]:
        seen = set()
        result = []
        for it in items:
            key = (it.name.lower(), it.unit_price)
            if key not in seen:
                seen.add(key)
                result.append(it)
        return result
