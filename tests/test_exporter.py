"""Unit tests for dynamic Excel (.xlsx) workbook export."""

from pathlib import Path

from openpyxl import load_workbook

from backend.exporter import build_export_dataframe, export_to_excel


def test_build_export_dataframe_dynamic_columns():
    rows = [
        {
            "product_name": "Lip Velvet",
            "variant": "01 Rose",
            "image_urls": ["https://img.test/1.jpg", "https://img.test/2.jpg"],
        },
        {
            "product_name": "Lip Velvet",
            "variant": "02 Coral",
            "image_urls": [
                "https://img.test/3.jpg",
                "https://img.test/4.jpg",
                "https://img.test/5.jpg",
            ],
        },
    ]
    df, max_imgs = build_export_dataframe(rows)
    assert max_imgs == 3
    assert list(df.columns) == ["Nama Produk", "Varian", "URL Gambar 1", "URL Gambar 2", "URL Gambar 3"]
    assert df.iloc[0]["URL Gambar 3"] == ""
    assert df.iloc[1]["URL Gambar 3"] == "https://img.test/5.jpg"


def test_export_to_excel_creates_both_sheets(tmp_path: Path):
    out_file = tmp_path / "sample_export.xlsx"
    rows = [
        {
            "product_name": "Serum Glow",
            "variant": "Default",
            "image_urls": ["https://img.test/serum-1.jpg", "https://img.test/serum-2.jpg"],
        }
    ]
    logs = [{"timestamp": "10:00:00", "level": "INFO", "message": "Ekstraksi selesai"}]
    export_to_excel(
        output_path=out_file,
        rows=rows,
        metadata={
            "target_url": "https://www.sociolla.com/",
            "preset_id": "sociolla",
            "page_mode": "product",
            "headless": True,
            "status": "completed",
            "duration_seconds": 1.25,
        },
        logs=logs,
    )

    wb = load_workbook(out_file)
    assert wb.sheetnames == ["Hasil Gambar Produk", "Ringkasan & Log"]

    ws_res = wb["Hasil Gambar Produk"]
    headers = [ws_res.cell(row=1, column=c).value for c in range(1, 5)]
    assert headers == ["Nama Produk", "Varian", "URL Gambar 1", "URL Gambar 2"]
    assert ws_res.cell(row=2, column=1).value == "Serum Glow"
    assert ws_res.cell(row=2, column=3).value == "https://img.test/serum-1.jpg"

    ws_sum = wb["Ringkasan & Log"]
    assert ws_sum.cell(row=2, column=1).value == "Target URL"
    assert ws_sum.cell(row=2, column=2).value == "https://www.sociolla.com/"
