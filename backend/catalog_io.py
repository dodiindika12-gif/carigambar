"""Catalog Excel (.xlsx) and CSV (.csv) import, template generation, and sample data."""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path
from typing import Any, Iterator

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.query_cleaner import clean_product_query


class SimpleTable:
    """Lightweight pandas-free table supporting .columns, .empty, .iloc, .iterrows(), and len()."""

    def __init__(self, records: list[dict[str, Any]] | None = None, columns: list[str] | None = None) -> None:
        self.records: list[dict[str, Any]] = records or []
        if columns is not None:
            self.columns: list[str] = list(columns)
        elif self.records:
            self.columns = list(self.records[0].keys())
        else:
            self.columns = []

    @property
    def empty(self) -> bool:
        return len(self.records) == 0

    @property
    def iloc(self) -> list[dict[str, Any]]:
        return self.records

    def __len__(self) -> int:
        return len(self.records)

    def iterrows(self) -> Iterator[tuple[int, dict[str, Any]]]:
        return enumerate(self.records)

    def write_to_worksheet(self, ws, startrow: int = 0) -> None:
        """Write header + rows directly into an openpyxl worksheet without pandas."""
        row_offset = startrow + 1
        for col_idx, col_name in enumerate(self.columns, start=1):
            ws.cell(row=row_offset, column=col_idx, value=col_name)
        for r_idx, record in enumerate(self.records, start=row_offset + 1):
            for col_idx, col_name in enumerate(self.columns, start=1):
                ws.cell(row=r_idx, column=col_idx, value=record.get(col_name, ""))

SYSTEM_PHOTO_COLUMNS: tuple[str, ...] = (
    "foto_1_sampul",
    "foto_2",
    "foto_3",
    "foto_4",
    "foto_5",
    "foto_6",
    "foto_7",
    "foto_8",
    "foto_9",
    "foto_10",
)

SYSTEM_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "sku",
    "nama",
    "status",
    "kategori",
    "brand",
    "deskripsi",
    "kandungan",
    "cara_pakai",
    *SYSTEM_PHOTO_COLUMNS,
)

SYSTEM_GRAY_COLUMNS = {"id", "sku", "nama", "status"}

SYSTEM_GUIDE_ROWS: list[list[str]] = [
    ["Cara mengisi file informasi penjualan"],
    [""],
    ["1. Ubah kolom berwarna merah muda: kategori, brand, deskripsi, kandungan, cara_pakai, dan foto."],
    ["2. Kolom abu-abu (id, sku, nama, status) hanya penanda. Mengubahnya tidak mengubah produk."],
    ["3. Kategori: salin persis dari sheet Kategori. Nama terakhir saja juga boleh kalau tidak ada yang sama."],
    ["4. Brand: salin dari sheet Brand. Kosongkan untuk produk tanpa brand."],
    ["5. Deskripsi, kandungan, dan cara_pakai yang dikosongkan ikut terhapus di toko."],
    ["6. Foto: foto_1_sampul adalah sampul (tampil pertama di toko), lalu foto_2 sampai foto_10 sesuai urutan. Maksimal 10 foto."],
    ["   Tambah foto: isi link gambar di kolom foto yang kosong. Ganti: ubah link-nya. Hapus: kosongkan selnya. Ganti sampul: tukar link-nya."],
    ["   Pakai link langsung ke gambar (.jpg, .png, .webp), bukan link halaman. Link dari luar toko disalin otomatis ke penyimpanan toko saat dicek."],
    ['   Link Google Drive boleh, asal dibagikan ke "Siapa saja yang memiliki link".'],
    ["7. Kolom yang dihapus tidak disentuh sama sekali. Baris yang tidak diubah boleh dibiarkan atau dihapus."],
    ["8. Harga dan stok tidak ada di file ini; pakai Update stok & harga."],
    ["9. Simpan sebagai .xlsx, lalu upload di Admin > Produk > Update informasi penjualan."],
]

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "system_id", "uuid"),
    "sku": ("sku", "sku / id", "sku/id", "product id", "product_id", "kode", "kode produk"),
    "product_name": ("nama", "nama produk", "product name", "product_name", "name", "judul", "title"),
    "product_status": ("status",),
    "kategori": ("kategori", "category"),
    "brand": ("brand", "merek", "merk"),
    "deskripsi": ("deskripsi", "description"),
    "kandungan": ("kandungan", "ingredients", "komposisi"),
    "cara_pakai": ("cara_pakai", "cara pakai", "how to use"),
    "variant": ("varian", "variant", "shade", "ukuran", "size", "opsi"),
    "old_image_url": (
        "foto_1_sampul",
        "foto 1 sampul",
        "url foto lama",
        "foto lama",
        "old image url",
        "old_image_url",
        "image url",
        "image_url",
        "cover url",
        "url gambar lama",
        "foto",
    ),
    "search_query": ("query pencarian", "search query", "search_query", "query"),
}

for _photo_idx, _photo_col in enumerate(SYSTEM_PHOTO_COLUMNS, start=1):
    COLUMN_ALIASES[_photo_col] = (
        (_photo_col, "foto 1 sampul") if _photo_idx == 1 else (_photo_col, f"foto {_photo_idx}")
    )

SAMPLE_CATALOG_ROWS: list[dict[str, str]] = [
    {
        "id": "00000001-0000-4000-8000-000000000001",
        "sku": "BK-001",
        "nama": "OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml / 60ml / Toner Wajah / Bengkoang / Lemon - BENGKUANG,200ml",
        "status": "aktif",
        "kategori": "Skincare / Face Care / Face Cleanser",
        "brand": "Ovale",
        "deskripsi": "",
        "kandungan": "",
        "cara_pakai": "",
        "foto_1_sampul": "https://www.beautykendari.id/wp-content/uploads/placeholder-ovale.jpg",
        **{f"foto_{i}": "" for i in range(2, 11)},
    },
    {
        "id": "00000001-0000-4000-8000-000000000002",
        "sku": "BK-002",
        "nama": "OMG Oh My Glam Matte Kiss 34 3.5g Shade 1-15 / Lip Cream Tahan Lama - 13 LATTE",
        "status": "aktif",
        "kategori": "Makeup / Lip MU / Lip Cream",
        "brand": "OMG",
        "deskripsi": "",
        "kandungan": "",
        "cara_pakai": "",
        "foto_1_sampul": "https://www.beautykendari.id/wp-content/uploads/placeholder-omg-13.jpg",
        **{f"foto_{i}": "" for i in range(2, 11)},
    },
    {
        "id": "00000001-0000-4000-8000-000000000003",
        "sku": "BK-003",
        "nama": "[BPOM] WARDAH UV Shield Essential Sunscreen Gel SPF 35 PA+++ 40ml / 80ml - 40ml",
        "status": "aktif",
        "kategori": "Skincare / Face Care / Face Sunscreen",
        "brand": "Wardah",
        "deskripsi": "",
        "kandungan": "",
        "cara_pakai": "",
        "foto_1_sampul": "https://www.beautykendari.id/wp-content/uploads/placeholder-wardah-uv.jpg",
        **{f"foto_{i}": "" for i in range(2, 11)},
    },
    {
        "id": "00000001-0000-4000-8000-000000000004",
        "sku": "BK-004",
        "nama": "SKINTIFIC 5X Ceramide Barrier Moisture Gel 30gr / 80gr Pelembab Wajah - 30gr",
        "status": "aktif",
        "kategori": "Skincare / Face Care / Face Moisturizer",
        "brand": "Skintific",
        "deskripsi": "",
        "kandungan": "",
        "cara_pakai": "",
        "foto_1_sampul": "https://www.beautykendari.id/wp-content/uploads/placeholder-skintific.jpg",
        **{f"foto_{i}": "" for i in range(2, 11)},
    },
    {
        "id": "00000001-0000-4000-8000-000000000005",
        "sku": "BK-005",
        "nama": "MAYBELLINE Superstay Vinyl Ink Liquid Lipcolor Lipstik Tahan Lama 16 Jam - 35 CHEEKY",
        "status": "aktif",
        "kategori": "Makeup / Lip MU / Lip Cream",
        "brand": "Maybelline",
        "deskripsi": "",
        "kandungan": "",
        "cara_pakai": "",
        "foto_1_sampul": "https://www.beautykendari.id/wp-content/uploads/placeholder-maybelline.jpg",
        **{f"foto_{i}": "" for i in range(2, 11)},
    },
]


def _normalize_header(header: Any) -> str:
    return " ".join(str(header or "").strip().lower().split())


def _cell_to_str(val: Any) -> str:
    """Convert an Excel cell value to string without introducing trailing '.0' on integer IDs/SKUs."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isnan(val):
            return ""
        if val.is_integer():
            return str(int(val))
        return str(val)
    return str(val).strip()


def _resolve_column_map(columns: list[Any]) -> dict[str, str]:
    """Map canonical internal field names to actual file column headers."""
    normalized_lookup = {_normalize_header(col): str(col) for col in columns}
    resolved: dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized_lookup:
                resolved[canonical] = normalized_lookup[alias]
                break
    return resolved


def _read_excel_workbook_with_openpyxl(content: bytes) -> tuple[SimpleTable, str, list[dict[str, Any]]]:
    """Read sheet 1 into a SimpleTable and preserve auxiliary sheets verbatim."""
    wb = load_workbook(io.BytesIO(content), data_only=True)
    if not wb.worksheets:
        raise ValueError("File Excel tidak memiliki sheet.")

    first_ws = wb.worksheets[0]
    sheet_name = first_ws.title or "Informasi Penjualan"
    all_rows = list(first_ws.iter_rows(values_only=True))
    if not all_rows:
        return SimpleTable(), sheet_name, []

    headers = [_cell_to_str(h) or f"col_{idx + 1}" for idx, h in enumerate(all_rows[0])]
    records: list[dict[str, str]] = []
    for row_vals in all_rows[1:]:
        row_list = list(row_vals)
        if not any(_cell_to_str(v) for v in row_list):
            continue
        record = {
            headers[idx]: _cell_to_str(row_list[idx]) if idx < len(row_list) else ""
            for idx in range(len(headers))
        }
        records.append(record)

    table = SimpleTable(records, columns=headers)

    extra_sheets: list[dict[str, Any]] = []
    for ws in wb.worksheets[1:]:
        ws_rows: list[list[str]] = []
        for r in ws.iter_rows(values_only=True):
            ws_rows.append([_cell_to_str(cell) for cell in r])
        # Trim trailing completely empty rows
        while ws_rows and not any(ws_rows[-1]):
            ws_rows.pop()
        extra_sheets.append({"name": ws.title, "rows": ws_rows})

    return table, sheet_name, extra_sheets


def _read_csv_to_table(content: bytes) -> SimpleTable:
    """Parse CSV bytes with UTF-8/BOM or Latin-1 fallback without pandas."""
    text: str | None = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Encoding CSV tidak dapat dibaca.")
    reader = csv.DictReader(io.StringIO(text))
    headers = [str(col or "").strip() for col in (reader.fieldnames or [])]
    records: list[dict[str, str]] = []
    for raw_row in reader:
        rec = {str(k or "").strip(): _cell_to_str(v) for k, v in raw_row.items() if k is not None}
        if any(rec.values()):
            records.append(rec)
    return SimpleTable(records, columns=headers)


def parse_catalog_workbook(content: bytes, filename: str) -> dict[str, Any]:
    """Parse uploaded .xlsx or .csv bytes into normalized catalog items and preserved workbook metadata."""
    lower = (filename or "").lower()
    sheet_name = "Informasi Penjualan"
    extra_sheets: list[dict[str, Any]] = []

    if lower.endswith(".csv"):
        df = _read_csv_to_table(content)
    elif lower.endswith(".xlsx"):
        df, sheet_name, extra_sheets = _read_excel_workbook_with_openpyxl(content)
    elif lower.endswith(".xls"):
        raise ValueError("Format .xls lama tidak didukung di server cloud. Simpan ulang sebagai .xlsx atau .csv.")
    else:
        raise ValueError("Format file tidak didukung. Gunakan file .xlsx atau .csv.")

    if df.empty:
        raise ValueError("File katalog kosong. Pastikan terdapat minimal satu baris produk.")

    col_map = _resolve_column_map(list(df.columns))
    if "product_name" not in col_map:
        raise ValueError(
            "Kolom 'nama' / 'Nama Produk' tidak ditemukan. Pastikan file memiliki header "
            "sesuai format sistem (id, sku, nama, status, kategori, brand, ..., foto_1_sampul)."
        )

    items: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        raw_name = _cell_to_str(row.get(col_map["product_name"], ""))
        if not raw_name:
            continue

        system_id = _cell_to_str(row.get(col_map.get("id", ""), ""))
        sku = _cell_to_str(row.get(col_map.get("sku", ""), "")) or system_id or f"SKU-{idx + 1:03d}"
        raw_brand = _cell_to_str(row.get(col_map.get("brand", ""), ""))
        product_status = _cell_to_str(row.get(col_map.get("product_status", ""), ""))
        kategori = _cell_to_str(row.get(col_map.get("kategori", ""), ""))
        deskripsi = _cell_to_str(row.get(col_map.get("deskripsi", ""), ""))
        kandungan = _cell_to_str(row.get(col_map.get("kandungan", ""), ""))
        cara_pakai = _cell_to_str(row.get(col_map.get("cara_pakai", ""), ""))
        variant = _cell_to_str(row.get(col_map.get("variant", ""), ""))
        explicit_query = _cell_to_str(row.get(col_map.get("search_query", ""), ""))

        existing_photos: list[str] = []
        has_system_photo_cols = any(col in col_map for col in SYSTEM_PHOTO_COLUMNS)
        if has_system_photo_cols:
            for p_col in SYSTEM_PHOTO_COLUMNS:
                p_val = _cell_to_str(row.get(col_map.get(p_col, ""), ""))
                existing_photos.append(p_val)
        else:
            legacy_old = _cell_to_str(row.get(col_map.get("old_image_url", ""), ""))
            existing_photos = [legacy_old, *([""] * 9)]

        old_url = existing_photos[0] or next((p for p in existing_photos if p), "")

        cleaned = clean_product_query(brand=raw_brand, product_name=raw_name, variant=variant)
        final_query = explicit_query or cleaned.query
        item_uid = system_id or f"item_{idx + 1}_{sku[:16]}"

        items.append(
            {
                "item_id": item_uid,
                "id": system_id,
                "sku": sku,
                "brand": raw_brand or cleaned.brand,
                "raw_brand": raw_brand,
                "product_name": raw_name,
                "product_status": product_status,
                "kategori": kategori,
                "deskripsi": deskripsi,
                "kandungan": kandungan,
                "cara_pakai": cara_pakai,
                "variant": variant or cleaned.variant_part or "Default",
                "old_image_url": old_url,
                "existing_photos": existing_photos,
                "search_query": final_query,
                "auto_query": cleaned.query,
            }
        )

    if not items:
        raise ValueError("Tidak ada baris produk valid yang dapat dibaca dari file.")

    return {
        "items": items,
        "sheet_name": sheet_name,
        "extra_sheets": extra_sheets,
    }


def parse_catalog_bytes(content: bytes, filename: str) -> list[dict[str, Any]]:
    """Parse uploaded .xlsx or .csv bytes into normalized catalog items with smart search queries."""
    return parse_catalog_workbook(content=content, filename=filename)["items"]


def build_sample_catalog_items() -> list[dict[str, Any]]:
    """Return built-in sample catalog items in system format pre-processed with Smart Query Cleaner."""
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(SAMPLE_CATALOG_ROWS, start=1):
        cleaned = clean_product_query(
            brand=row["brand"],
            product_name=row["nama"],
            variant="",
        )
        photos = [row.get(col, "") for col in SYSTEM_PHOTO_COLUMNS]
        items.append(
            {
                "item_id": row["id"] or f"item_{idx}_{row['sku']}",
                "id": row["id"],
                "sku": row["sku"],
                "brand": row["brand"],
                "raw_brand": row["brand"],
                "product_name": row["nama"],
                "product_status": row["status"],
                "kategori": row["kategori"],
                "deskripsi": row["deskripsi"],
                "kandungan": row["kandungan"],
                "cara_pakai": row["cara_pakai"],
                "variant": cleaned.variant_part or "Default",
                "old_image_url": row["foto_1_sampul"],
                "existing_photos": photos,
                "search_query": cleaned.query,
                "auto_query": cleaned.query,
            }
        )
    return items


def style_system_products_sheet(ws, row_count: int) -> None:
    """Style the 19-column system product sheet (gray marker cols, pink editable cols)."""
    gray_fill = PatternFill(start_color="E5E7EB", end_color="E5E7EB", fill_type="solid")
    gray_font = Font(name="Calibri", size=11, bold=True, color="1F2937")
    pink_fill = PatternFill(start_color="FCE7F3", end_color="FCE7F3", fill_type="solid")
    pink_font = Font(name="Calibri", size=11, bold=True, color="831843")
    body_font = Font(name="Calibri", size=10, color="1C1917")
    link_font = Font(name="Calibri", size=10, color="1D4ED8", underline="single")
    thin_side = Side(style="thin", color="E5E7EB")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 24
    col_count = len(SYSTEM_EXPORT_COLUMNS)
    if col_count >= 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(col_count)}{max(row_count + 1, 1)}"

    for col_idx, col_name in enumerate(SYSTEM_EXPORT_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        if col_name in SYSTEM_GRAY_COLUMNS:
            cell.fill = gray_fill
            cell.font = gray_font
        else:
            cell.fill = pink_fill
            cell.font = pink_font
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cell.border = cell_border

    for r_idx in range(2, row_count + 2):
        for c_idx in range(1, col_count + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = cell_border
            val = str(cell.value or "")
            is_text_col = c_idx in (7, 8, 9)
            if c_idx >= 10 and val.startswith(("http://", "https://")):
                cell.font = link_font
            else:
                cell.font = body_font
            cell.alignment = Alignment(
                horizontal="left",
                vertical="top" if is_text_col else "center",
                wrap_text=is_text_col,
            )

    widths = {
        "id": 38,
        "sku": 18,
        "nama": 54,
        "status": 12,
        "kategori": 34,
        "brand": 18,
        "deskripsi": 46,
        "kandungan": 46,
        "cara_pakai": 50,
    }
    for col_idx, col_name in enumerate(SYSTEM_EXPORT_COLUMNS, start=1):
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = widths.get(col_name, 46)


def write_system_guide_sheet(wb, title: str = "Panduan Pengisian") -> None:
    """Create the store upload instruction sheet on an openpyxl workbook."""
    guide_ws = wb.create_sheet(title=title[:31])
    for r_idx, row_vals in enumerate(SYSTEM_GUIDE_ROWS, start=1):
        guide_ws.cell(row=r_idx, column=1, value=row_vals[0])
    guide_ws.cell(row=1, column=1).font = Font(name="Calibri", size=12, bold=True)
    guide_ws.column_dimensions["A"].width = 110


def write_sample_catalog_excel(output_path: str | Path) -> Path:
    """Create a sample input Excel workbook (.xlsx) matching the system upload template."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    table = SimpleTable(SAMPLE_CATALOG_ROWS, columns=list(SYSTEM_EXPORT_COLUMNS))

    wb = Workbook()
    ws = wb.active
    ws.title = "Informasi Penjualan"
    table.write_to_worksheet(ws)
    style_system_products_sheet(ws, len(table))
    write_system_guide_sheet(wb)
    wb.save(dest)

    return dest
