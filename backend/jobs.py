"""Background job orchestrators for Beauty Catalog HD Cover Updater and legacy CLI scraper."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import (
    CatalogItemInput,
    CatalogJobConfig,
    ScrapeConfig,
    SourceConfig,
    is_vercel_runtime,
    load_sources,
)
from backend.exporter import export_catalog_to_excel, export_to_excel

TMP_EXPORTS_DIR = Path("/tmp/beauty_catalog_exports")
EXPORTS_DIR = TMP_EXPORTS_DIR if is_vercel_runtime() else (Path(__file__).resolve().parent.parent / "exports")


def _ensure_writable_exports_dir(exports_dir: Path) -> Path:
    try:
        exports_dir.mkdir(parents=True, exist_ok=True)
        return exports_dir
    except OSError:
        TMP_EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        return TMP_EXPORTS_DIR


@dataclass
class CatalogJob:
    """Represents a multi-source catalog HD cover lookup job with Pause/Resume & visual review state."""

    job_id: str
    config: CatalogJobConfig
    sources: list[SourceConfig]
    status: str = "queued"  # queued | running | paused | completed | cancelled | failed
    stage: str = "Menunggu antrean"
    progress_current: int = 0
    progress_total: int = 1
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float = 0.0
    items: list[dict[str, Any]] = field(default_factory=list)
    logs: list[dict[str, str]] = field(default_factory=list)
    excel_path: Path | None = None
    error_message: str | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    resume_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[dict[str, Any]]] = field(default_factory=list)
    task: asyncio.Task[None] | None = None

    def __post_init__(self) -> None:
        self.resume_event.set()
        self.progress_total = max(len(self.config.items), 1)

    def to_dict(self, include_items: bool = True, include_logs: bool = True) -> dict[str, Any]:
        covered_count = sum(1 for item in self.items if str(item.get("selected_cover_url") or "").strip())
        total_candidates = sum(len(item.get("candidates") or []) for item in self.items)
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "status": self.status,
            "stage": self.stage,
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 2),
            "total_catalog": len(self.config.items),
            "processed_items": len(self.items),
            "covered_items": covered_count,
            "total_candidates": total_candidates,
            "excel_ready": bool(self.excel_path and self.excel_path.exists()),
            "excel_filename": self.excel_path.name if self.excel_path else None,
            "error_message": self.error_message,
            "search_mode": self.config.search_mode,
        }
        if include_items:
            payload["items"] = self.items
        if include_logs:
            payload["logs"] = self.logs
        return payload


class CatalogJobManager:
    """Manages Beauty Catalog HD Cover Updater jobs, pause/resume, selection updates, and SSE."""

    def __init__(self, exports_dir: Path = EXPORTS_DIR) -> None:
        self.exports_dir = _ensure_writable_exports_dir(exports_dir)
        self.jobs: dict[str, CatalogJob] = {}

    def get_job(self, job_id: str) -> CatalogJob | None:
        return self.jobs.get(job_id)

    def list_jobs(self) -> list[dict[str, Any]]:
        ordered = sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)
        return [j.to_dict(include_items=False, include_logs=False) for j in ordered[:20]]

    async def start_job(self, config: CatalogJobConfig) -> CatalogJob:
        job_id = uuid.uuid4().hex[:10]
        sources = load_sources()
        job = CatalogJob(job_id=job_id, config=config, sources=sources)
        self.jobs[job_id] = job
        job.task = asyncio.create_task(self._run_job(job))
        return job

    async def pause_job(self, job_id: str) -> CatalogJob | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        if job.status == "running":
            job.resume_event.clear()
            job.status = "paused"
            job.stage = "Dijeda oleh pengguna"
            await self._append_log(job, "WARNING", "Job dijeda sementara oleh pengguna.")
            await self._publish(job, "status", job.to_dict(include_items=False, include_logs=False))
        return job

    async def resume_job(self, job_id: str) -> CatalogJob | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        if job.status == "paused":
            job.status = "running"
            job.stage = "Melanjutkan pencarian HD..."
            job.resume_event.set()
            await self._append_log(job, "INFO", "Job dilanjutkan kembali.")
            await self._publish(job, "status", job.to_dict(include_items=False, include_logs=False))
        return job

    async def cancel_job(self, job_id: str) -> CatalogJob | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        if job.status in ("queued", "running", "paused"):
            job.cancel_event.set()
            job.resume_event.set()
            job.stage = "Menghentikan proses..."
            await self._publish(job, "status", job.to_dict(include_items=False, include_logs=False))
        return job

    def update_item_selection(
        self,
        job_id: str,
        item_id: str,
        selected_cover_url: str | None = None,
        selected_gallery_urls: list[str] | None = None,
        selected_source_name: str | None = None,
        search_query: str | None = None,
    ) -> dict[str, Any] | None:
        """Persist user visual review choices on a job item."""
        job = self.jobs.get(job_id)
        if not job:
            return None
        for item in job.items:
            if item.get("item_id") == item_id:
                if selected_cover_url is not None:
                    item["selected_cover_url"] = selected_cover_url
                    # Ensure cover is not duplicated inside gallery list and total <= 10 photos
                    max_gal = 9 if selected_cover_url else 10
                    item["selected_gallery_urls"] = [
                        u for u in (item.get("selected_gallery_urls") or []) if u != selected_cover_url
                    ][:max_gal]
                if selected_gallery_urls is not None:
                    cover = item.get("selected_cover_url") or ""
                    max_gal = 9 if cover else 10
                    dedup_gal: list[str] = []
                    for u in selected_gallery_urls:
                        if u and u != cover and u not in dedup_gal:
                            dedup_gal.append(u)
                            if len(dedup_gal) >= max_gal:
                                break
                    item["selected_gallery_urls"] = dedup_gal

                if selected_source_name is not None:
                    item["selected_source_name"] = selected_source_name
                elif selected_cover_url is not None or selected_gallery_urls is not None:
                    active_cover = str(item.get("selected_cover_url") or "").strip()
                    active_gallery = [u for u in (item.get("selected_gallery_urls") or []) if str(u).strip()]
                    ref_url = active_cover or (active_gallery[0] if active_gallery else "")
                    if ref_url:
                        match = next((c for c in item.get("candidates", []) if c["url"] == ref_url), None)
                        if match:
                            item["selected_source_name"] = match["source_name"]
                    else:
                        item["selected_source_name"] = "-"

                if search_query is not None:
                    item["search_query"] = search_query
                self._refresh_excel(job)
                return item
        return None

    async def rescrape_item(
        self,
        job_id: str,
        item_id: str,
        new_query: str,
        search_mode: str | None = None,
    ) -> dict[str, Any] | None:
        """Re-run multi-source HD lookup for a single item with an edited search query."""
        job = self.jobs.get(job_id)
        if not job:
            return None

        target_idx = -1
        existing: dict[str, Any] | None = None
        for idx, it in enumerate(job.items):
            if it.get("item_id") == item_id:
                target_idx = idx
                existing = it
                break
        if existing is None:
            return None

        cfg_copy = job.config.model_copy(
            update={
                "search_mode": search_mode or job.config.search_mode,
                "items": [
                    CatalogItemInput(
                        item_id=existing["item_id"],
                        id=existing.get("id", ""),
                        sku=existing["sku"],
                        brand=existing.get("brand", ""),
                        raw_brand=existing.get("raw_brand"),
                        product_name=existing["product_name"],
                        product_status=existing.get("product_status", ""),
                        kategori=existing.get("kategori", ""),
                        deskripsi=existing.get("deskripsi", ""),
                        kandungan=existing.get("kandungan", ""),
                        cara_pakai=existing.get("cara_pakai", ""),
                        variant=existing.get("variant", "Default"),
                        old_image_url=existing.get("old_image_url", ""),
                        existing_photos=list(existing.get("existing_photos") or []),
                        search_query=new_query.strip(),
                    )
                ],
            }
        )

        async def on_log(lvl: str, msg: str) -> None:
            await self._append_log(job, lvl, f"[Cari Ulang] {msg}")

        from backend.multi_scraper import MultiSourceCatalogScraper

        scraper = MultiSourceCatalogScraper(
            config=cfg_copy,
            sources=load_sources(),
            on_log=on_log,
        )
        updated = await scraper.run_single_item(cfg_copy.items[0])
        job.items[target_idx] = updated
        self._refresh_excel(job)
        await self._publish(job, "item_updated", updated)
        return updated

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]] | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        job.subscribers.append(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        job = self.jobs.get(job_id)
        if job and q in job.subscribers:
            job.subscribers.remove(q)

    async def _publish(self, job: CatalogJob, event_type: str, data: Any) -> None:
        event = {"type": event_type, "data": data}
        for q in list(job.subscribers):
            await q.put(event)

    async def _append_log(self, job: CatalogJob, level: str, message: str) -> None:
        entry = {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "level": level,
            "message": message,
        }
        job.logs.append(entry)
        await self._publish(job, "log", entry)

    def _refresh_excel(self, job: CatalogJob) -> Path:
        if not job.excel_path:
            timestamp_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
            job.excel_path = self.exports_dir / f"beauty_cover_update_{timestamp_tag}_{job.job_id}.xlsx"
        sources_label = ", ".join(s.name for s in job.sources if s.enabled)
        return export_catalog_to_excel(
            output_path=job.excel_path,
            items=job.items,
            metadata={
                "search_mode": job.config.search_mode,
                "sources_label": sources_label,
                "status": job.status,
                "started_at": job.started_at,
                "finished_at": job.finished_at,
                "duration_seconds": round(job.duration_seconds, 2),
            },
            logs=job.logs,
            sheet_name=job.config.sheet_name,
            extra_sheets=[s.model_dump() for s in job.config.extra_sheets],
        )

    async def _run_job(self, job: CatalogJob) -> None:
        t0 = time.monotonic()
        job.status = "running"
        job.started_at = datetime.now().isoformat(timespec="seconds")
        job.stage = "Menyiapkan browser Playwright..."
        await self._publish(job, "status", job.to_dict(include_items=False, include_logs=False))

        async def on_log(level: str, message: str) -> None:
            await self._append_log(job, level, message)

        async def on_progress(current: int, total: int, stage: str) -> None:
            job.progress_current = current
            job.progress_total = max(total, 1)
            job.stage = stage
            await self._publish(
                job,
                "progress",
                {
                    "progress_current": job.progress_current,
                    "progress_total": job.progress_total,
                    "stage": job.stage,
                    "processed_items": len(job.items),
                    "covered_items": sum(1 for it in job.items if it.get("selected_cover_url")),
                },
            )

        async def on_item(item_res: dict[str, Any]) -> None:
            job.items.append(item_res)
            await self._publish(job, "item", item_res)

        from backend.multi_scraper import MultiSourceCatalogScraper

        scraper = MultiSourceCatalogScraper(
            config=job.config,
            sources=job.sources,
            on_log=on_log,
            on_progress=on_progress,
            on_item=on_item,
            cancel_event=job.cancel_event,
            resume_event=job.resume_event,
        )

        try:
            await scraper.run()
            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.stage = "Dihentikan oleh pengguna"
            else:
                job.status = "completed"
                job.stage = "Pencarian multi-sumber selesai. Siap direview & diekspor."

            job.finished_at = datetime.now().isoformat(timespec="seconds")
            job.duration_seconds = time.monotonic() - t0
            self._refresh_excel(job)
            await on_log("INFO", f"File Excel hasil siap diunduh: {job.excel_path.name if job.excel_path else '-'}")
        except Exception as exc:
            job.status = "failed"
            job.error_message = str(exc)
            job.stage = "Gagal menjalankan job"
            job.finished_at = datetime.now().isoformat(timespec="seconds")
            job.duration_seconds = time.monotonic() - t0
            await on_log("ERROR", f"Eksekusi job gagal: {exc}")

        await self._publish(job, "done", job.to_dict(include_items=True, include_logs=False))


# Legacy single-URL JobManager (kept intact for CLI/compatibility)
@dataclass
class ScrapeJob:
    job_id: str
    config: ScrapeConfig
    status: str = "queued"
    stage: str = "Menunggu antrean"
    progress_current: int = 0
    progress_total: int = 1
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float = 0.0
    visited_products: int = 0
    pages_crawled: int = 0
    rows: list[dict[str, Any]] = field(default_factory=list)
    logs: list[dict[str, str]] = field(default_factory=list)
    excel_path: Path | None = None
    error_message: str | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[dict[str, Any]]] = field(default_factory=list)
    task: asyncio.Task[None] | None = None

    def max_images(self) -> int:
        return max((len(r.get("image_urls", [])) for r in self.rows), default=0)

    def to_dict(self, include_rows: bool = True, include_logs: bool = True) -> dict[str, Any]:
        unique_products = len({r.get("product_name", "") for r in self.rows if r.get("product_name")})
        unique_urls = len({u for r in self.rows for u in r.get("image_urls", [])})
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "status": self.status,
            "stage": self.stage,
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 2),
            "visited_products": self.visited_products,
            "pages_crawled": self.pages_crawled,
            "total_rows": len(self.rows),
            "unique_products": unique_products,
            "unique_image_urls": unique_urls,
            "max_images_per_row": self.max_images(),
            "excel_ready": bool(self.excel_path and self.excel_path.exists()),
            "excel_filename": self.excel_path.name if self.excel_path else None,
            "error_message": self.error_message,
            "config": self.config.model_dump(),
        }
        if include_rows:
            payload["rows"] = self.rows
        if include_logs:
            payload["logs"] = self.logs
        return payload


class JobManager:
    def __init__(self, exports_dir: Path = EXPORTS_DIR) -> None:
        self.exports_dir = _ensure_writable_exports_dir(exports_dir)
        self.jobs: dict[str, ScrapeJob] = {}

    def get_job(self, job_id: str) -> ScrapeJob | None:
        return self.jobs.get(job_id)

    async def start_job(self, config: ScrapeConfig) -> ScrapeJob:
        job_id = uuid.uuid4().hex[:10]
        job = ScrapeJob(job_id=job_id, config=config)
        self.jobs[job_id] = job
        job.task = asyncio.create_task(self._run_job(job))
        return job

    async def _run_job(self, job: ScrapeJob) -> None:
        t0 = time.monotonic()
        job.status = "running"
        job.started_at = datetime.now().isoformat(timespec="seconds")
        from backend.scraper import ProductImageScraper

        scraper = ProductImageScraper(config=job.config, cancel_event=job.cancel_event)
        try:
            result = await scraper.run()
            job.visited_products = result.visited_products
            job.pages_crawled = result.pages_crawled
            job.rows = result.rows
            job.status = "completed"
            job.finished_at = datetime.now().isoformat(timespec="seconds")
            job.duration_seconds = time.monotonic() - t0
            out_path = self.exports_dir / f"scrape_{job.config.preset_id}_{job.job_id}.xlsx"
            export_to_excel(out_path, job.rows, {"target_url": job.config.target_url}, job.logs)
            job.excel_path = out_path
        except Exception as exc:
            job.status = "failed"
            job.error_message = str(exc)


catalog_job_manager = CatalogJobManager()
job_manager = JobManager()
