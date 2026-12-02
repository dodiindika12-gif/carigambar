"""Excel (.xlsx) export builders for both Beauty Catalog HD Cover Updater and CLI."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.catalog_io import (
    SYSTEM_EXPORT_COLUMNS,
    SYSTEM_PHOTO_COLUMNS,
    SimpleTable,
    style_system_products_sheet,
    write_system_guide_sheet,
)


def build_export_dataframe(rows: list[dict[str, Any]]) -> tuple[SimpleTable, int]:
    """Transform scraped product-variant rows into a flat table with dynamic image columns."""
    max_images = max((len(r.get("image_urls", [])) for r in rows), default=0)
    effective_max = max(max_images, 1)

    records: list[dict[str, str]] = []
    for row in rows:
        record: dict[str, str] = {
            "Nama Produk": str(row.get("product_name", "")).strip() or "Tanpa Nama",
            "Varian": str(row.get("variant", "")).strip() or "Default",
        }
        urls = row.get("image_urls", [])
        for idx in range(effective_max):
            col_name = f"URL Gambar {idx + 1}"
            record[col_name] = urls[idx] if idx < len(urls) else ""
        records.append(record)

    columns = ["Nama Produk", "Varian"] + [f"URL Gambar {i + 1}" for i in range(effective_max)]
    df = SimpleTable(records, columns=columns)
    return df, max_images


def _resolve_item_photo_slots(item: dict[str, Any]) -> tuple[list[str], int]:
    """Return 10 photo slots (foto_1_sampul..foto_10) and count of non-empty photos."""
    cover = str(item.get("selected_cover_url") or "").strip()
    gallery = [str(u).strip() for u in (item.get("selected_gallery_urls") or []) if str(u).strip()]
    combined: list[str] = []
    if cover:
        combined.append(cover)
    for g in gallery:
        if g not in combined:
            combined.append(g)

    if combined:
        capped = combined[: len(SYSTEM_PHOTO_COLUMNS)]
        slots = capped + [""] * (len(SYSTEM_PHOTO_COLUMNS) - len(capped))
        return slots, len(capped)

    # Preserve original store photos when skipped or not found so upload never deletes existing images.
    existing = [str(u or "").strip() for u in (item.get("existing_photos") or [])][: len(SYSTEM_PHOTO_COLUMNS)]
    if not any(existing) and str(item.get("old_image_url") or "").strip():
        existing = [str(item.get("old_image_url")).strip()]
    slots = existing + [""] * (len(SYSTEM_PHOTO_COLUMNS) - len(existing))
    non_empty = sum(1 for u in slots if u)
    return slots, non_empty


def build_catalog_export_dataframe(items: list[dict[str, Any]]) -> tuple[SimpleTable, int]:
    """
    Build table matching the store admin upload format:
    id, sku, nama, status, kategori, brand, deskripsi, kandungan, cara_pakai, foto_1_sampul .. foto_10
    """
    max_images = 0
    records: list[dict[str, str]] = []
    for item in items:
        slots, non_empty = _resolve_item_photo_slots(item)
        max_images = max(max_images, non_empty)
        if "raw_brand" in item and item.get("raw_brand") is not None:
            brand_val = str(item.get("raw_brand") or "").strip()
        else:
            brand_val = str(item.get("brand") or "").strip()

        record: dict[str, str] = {
            "id": str(item.get("id") or "").strip(),
            "sku": str(item.get("sku") or "").strip(),
            "nama": str(item.get("product_name") or item.get("nama") or "").strip(),
            "status": str(item.get("product_status") or "").strip(),
            "kategori": str(item.get("kategori") or "").strip(),
            "brand": brand_val,
            "deskripsi": str(item.get("deskripsi") or "").strip(),
            "kandungan": str(item.get("kandungan") or "").strip(),
            "cara_pakai": str(item.get("cara_pakai") or "").strip(),
        }
        for col_name, url_val in zip(SYSTEM_PHOTO_COLUMNS, slots):
            record[col_name] = url_val
        records.append(record)

    df = SimpleTable(records, columns=list(SYSTEM_EXPORT_COLUMNS))
    return df, max_images


def export_catalog_to_excel(
    output_path: str | Path,
    items: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
    logs: list[dict[str, str]] | None = None,
    sheet_name: str = "Informasi Penjualan",
    extra_sheets: list[dict[str, Any]] | None = None,
) -> Path:
    """Write catalog results in exact store upload format (.xlsx), preserving auxiliary sheets."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    df, _ = build_catalog_export_dataframe(items)
    primary_title = (sheet_name or "Informasi Penjualan").strip()[:31] or "Informasi Penjualan"

    wb = Workbook()
    ws_primary = wb.active
    ws_primary.title = primary_title
    df.write_to_worksheet(ws_primary)
    style_system_products_sheet(ws_primary, len(df))

    if extra_sheets:
        used_titles = {primary_title}
        for idx, extra in enumerate(extra_sheets, start=2):
            raw_title = str(extra.get("name") or f"Sheet{idx}").strip()[:31] or f"Sheet{idx}"
            title = raw_title
            suffix = 2
            while title in used_titles:
                tag = f"_{suffix}"
                title = f"{raw_title[: 31 - len(tag)]}{tag}"
                suffix += 1
            used_titles.add(title)
            ws = wb.create_sheet(title=title)
            for r_idx, row_vals in enumerate(extra.get("rows") or [], start=1):
                for c_idx, cell_val in enumerate(row_vals, start=1):
                    if cell_val != "":
                        ws.cell(row=r_idx, column=c_idx, value=cell_val)
    else:
        write_system_guide_sheet(wb)

    wb.save(dest)
    return dest


def export_to_excel(
    output_path: str | Path,
    rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    logs: list[dict[str, str]] | None = None,
) -> Path:
    """Write generic scraped results and a summary/log sheet to a styled .xlsx workbook."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    df, max_images = build_export_dataframe(rows)

    unique_products = len({str(r.get("product_name", "")).strip() for r in rows if r.get("product_name")})
    unique_urls = len({u for r in rows for u in r.get("image_urls", [])})

    summary_items = [
        ("Target URL", str(metadata.get("target_url", "-"))),
        ("Profil Preset", str(metadata.get("preset_id", "-"))),
        ("Mode Halaman", str(metadata.get("page_mode", "auto"))),
        ("Mode Browser", "Headless" if metadata.get("headless", True) else "Non-Headless"),
        ("Status Job", str(metadata.get("status", "completed"))),
        ("Waktu Mulai", str(metadata.get("started_at", "-"))),
        ("Waktu Selesai", str(metadata.get("finished_at", datetime.now().isoformat(timespec="seconds")))),
        ("Durasi Proses (detik)", str(metadata.get("duration_seconds", 0))),
        ("Total Baris (Produk x Varian)", len(rows)),
        ("Total Produk Unik", unique_products),
        ("Total URL Gambar Unik", unique_urls),
        ("Maksimum Gambar per Baris", max_images),
        (
            "Catatan Teknis",
            str(
                metadata.get(
                    "notes",
                    "URL diprioritaskan dari resolusi tertinggi (srcset/data-src), dideduplikasi per baris, dan disaring dari ikon/logo.",
                )
            ),
        ),
        (
            "Catatan Etika & Kepatuhan",
            "Gunakan hasil scraping secara bertanggung jawab, patuhi Terms of Service situs target, rate limiting, dan hak cipta pemilik aset gambar.",
        ),
    ]
    summary_records = [{"Parameter": k, "Nilai": v} for k, v in summary_items]
    summary_df = SimpleTable(summary_records, columns=["Parameter", "Nilai"])

    log_records = [
        {
            "Waktu": entry.get("timestamp", ""),
            "Level": entry.get("level", "INFO"),
            "Pesan": entry.get("message", ""),
        }
        for entry in (logs or [])
    ]
    logs_df = SimpleTable(log_records, columns=["Waktu", "Level", "Pesan"])

    wb = Workbook()
    ws_res = wb.active
    ws_res.title = "Hasil Gambar Produk"
    df.write_to_worksheet(ws_res)

    ws_sum = wb.create_sheet(title="Ringkasan & Log")
    summary_df.write_to_worksheet(ws_sum, startrow=0)
    log_start_row = len(summary_df) + 3
    logs_df.write_to_worksheet(ws_sum, startrow=log_start_row)

    _style_results_sheet(ws_res, len(df), len(df.columns), url_start_col=3)
    _style_summary_sheet(ws_sum, len(summary_df), log_start_row, len(logs_df))
    wb.save(dest)

    return dest


def _style_results_sheet(ws, row_count: int, col_count: int, url_start_col: int = 3) -> None:
    """Apply clean header styling, borders, freeze panes, and fitted column widths."""
    header_fill = PatternFill(start_color="9D2B48", end_color="9D2B48", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    zebra_fill = PatternFill(start_color="FAF8F6", end_color="FAF8F6", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    body_font = Font(name="Calibri", size=10, color="1C1917")
    link_font = Font(name="Calibri", size=10, color="1D4ED8", underline="single")
    thin_side = Side(style="thin", color="DDD7CE")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    ws.freeze_panes = "A2"
    if col_count >= 1:
        last_col = get_column_letter(col_count)
        ws.auto_filter.ref = f"A1:{last_col}{max(row_count + 1, 1)}"

    ws.row_dimensions[1].height = 26
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cell.border = cell_border

    for r_idx in range(2, row_count + 2):
        ws.row_dimensions[r_idx].height = 20
        fill = zebra_fill if r_idx % 2 == 1 else white_fill
        for c_idx in range(1, col_count + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.fill = fill
            cell.border = cell_border
            cell.alignment = Alignment(horizontal="left", vertical="center")
            val = str(cell.value or "")
            if c_idx >= url_start_col and val.startswith(("http://", "https://")):
                cell.hyperlink = val
                cell.font = link_font
            else:
                cell.font = body_font

    for col_idx in range(1, col_count + 1):
        col_letter = get_column_letter(col_idx)
        max_len = 0
        for r_idx in range(1, row_count + 2):
            val = ws.cell(row=r_idx, column=col_idx).value
            max_len = max(max_len, len(str(val or "")))
        min_w = 18 if col_idx < url_start_col else 34
        max_w = 48 if col_idx < url_start_col else 60
        ws.column_dimensions[col_letter].width = max(min_w, min(max_len + 4, max_w))


def _style_summary_sheet(ws, summary_rows: int, log_start_row: int, log_rows: int) -> None:
    """Style the metadata summary and execution log sheet."""
    header_fill = PatternFill(start_color="1C1917", end_color="1C1917", fill_type="solid")
    sub_fill = PatternFill(start_color="9D2B48", end_color="9D2B48", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    key_font = Font(name="Calibri", size=10, bold=True, color="1C1917")
    body_font = Font(name="Calibri", size=10, color="1C1917")
    thin_side = Side(style="thin", color="DDD7CE")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    for col_idx in (1, 2):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = border

    for r_idx in range(2, summary_rows + 2):
        c1 = ws.cell(row=r_idx, column=1)
        c2 = ws.cell(row=r_idx, column=2)
        c1.font = key_font
        c2.font = body_font
        c1.border = border
        c2.border = border
        c2.alignment = Alignment(wrap_text=True, vertical="top")

    log_header_row = log_start_row + 1
    for col_idx in (1, 2, 3):
        cell = ws.cell(row=log_header_row, column=col_idx)
        cell.fill = sub_fill
        cell.font = header_font
        cell.border = border

    for r_idx in range(log_header_row + 1, log_header_row + 1 + log_rows):
        for col_idx in (1, 2, 3):
            cell = ws.cell(row=r_idx, column=col_idx)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(wrap_text=(col_idx == 3), vertical="top")

    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 65
    ws.column_dimensions["C"].width = 75
