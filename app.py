"""
app.py — DataForge FastAPI application
"""
import io
import csv
import json
import threading
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request

from database import init_db, create_job, update_job, get_job, list_jobs, get_stats
from processor import DataProcessor, TEMPLATES

# ── Init ──────────────────────────────────────────────────────────────────────
init_db()
processor = DataProcessor()

app = FastAPI(title="DataForge", version="1.0.0", docs_url="/api/docs")
templates = Jinja2Templates(directory="templates")


# ── Background job runner ──────────────────────────────────────────────────────
def run_job(job_id: str, items: list[str], template_key: str):
    def progress(n):
        update_job(job_id, "processing", processed_items=n)

    update_job(job_id, "processing")
    try:
        results = processor.process_batch(items, template_key, progress_cb=progress)
        update_job(job_id, "completed",
                   processed_items=len(results), results=results)
    except Exception as e:
        update_job(job_id, "failed", error=str(e))


# ── Dashboard ─────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})


# ── API ───────────────────────────────────────────────────────────────────────
@app.post("/api/process")
async def process_data(
    file: UploadFile = File(...),
    template: str = Form(...),
    text_column: Optional[str] = Form(None),
):
    if template not in TEMPLATES:
        raise HTTPException(400, f"Unknown template. Choose from: {list(TEMPLATES.keys())}")

    content = await file.read()
    filename = file.filename or "upload"

    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(content))
            if text_column and text_column in df.columns:
                col = text_column
            else:
                # Auto-detect: pick first string column
                col = next((c for c in df.columns if df[c].dtype == object), df.columns[0])
            items = df[col].astype(str).tolist()
        elif filename.endswith(".json"):
            data = json.loads(content)
            if isinstance(data, list):
                if data and isinstance(data[0], dict):
                    col = text_column or next(iter(data[0]))
                    items = [str(row.get(col, row)) for row in data]
                else:
                    items = [str(x) for x in data]
            else:
                items = [str(data)]
        else:  # plain text
            items = [line for line in content.decode("utf-8", errors="replace").splitlines() if line.strip()]
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")

    if not items:
        raise HTTPException(400, "No data items found in file")
    if len(items) > 500:
        items = items[:500]

    job_id = create_job(template, filename, len(items))
    thread = threading.Thread(target=run_job, args=(job_id, items, template), daemon=True)
    thread.start()

    return {"job_id": job_id, "items": len(items), "template": template}


@app.get("/api/jobs")
async def get_jobs(limit: int = 50):
    jobs = list_jobs(limit)
    # Strip results from list view for performance
    for j in jobs:
        j.pop("results", None)
    return jobs


@app.get("/api/jobs/{job_id}")
async def get_job_detail(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/jobs/{job_id}/download")
async def download_results(job_id: str, fmt: str = "csv"):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job["status"] != "completed":
        raise HTTPException(400, "Job not completed yet")

    results = job.get("results") or []

    if fmt == "json":
        return StreamingResponse(
            io.BytesIO(json.dumps(results, indent=2).encode()),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename=dataforge_{job_id[:8]}.json"}
        )

    # CSV: flatten output dict
    rows = []
    for r in results:
        out = r.get("output", {})
        row = {"input": r.get("input", "")}
        if isinstance(out, dict):
            row.update(out)
        else:
            row["output"] = str(out)
        rows.append(row)

    if rows:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
        content = buf.getvalue().encode()
    else:
        content = b"input,output\n"

    return StreamingResponse(
        io.BytesIO(content),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=dataforge_{job_id[:8]}.csv"}
    )


@app.get("/api/stats")
async def statistics():
    return get_stats()


@app.get("/api/templates")
async def get_templates():
    return {k: {"name": v["name"], "description": v["description"], "input_hint": v["input_hint"]}
            for k, v in TEMPLATES.items()}
