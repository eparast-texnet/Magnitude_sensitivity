"""HTTP application: the JSON API and the built web pages.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import hmac
import json
import shutil
import threading
import time
import traceback
from pathlib import Path

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from ..array_design import design, optimizer, sensitivity, shapefile, volume
from ..deterministic import service

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
SECRET_HEADER = "x-magsens-secret"
RESULT_TTL_SECONDS = 24 * 3600
CLEAN_EVERY_SECONDS = 600


def _json(payload, status=200):
    try:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
    except Exception as exc:
        body = json.dumps({"ok": False, "error": "Could not encode the result: " + str(exc)}).encode("utf-8")
        status = 500
    return Response(body, status_code=status, media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def _answer(work, *args):
    """Run one calculation. A problem with the inputs comes back as a readable 400."""
    try:
        return _json(work(*args))
    except Exception as exc:
        traceback.print_exc()
        return _json({"ok": False, "error": str(exc)}, 400)


class _Cleaner:
    """Removes stored runs older than the time limit."""

    def __init__(self, root):
        self.root = Path(root)
        self._last = 0.0
        self._lock = threading.Lock()

    def sweep(self, force=False):
        now = time.time()
        with self._lock:
            if not force and now - self._last < CLEAN_EVERY_SECONDS:
                return
            self._last = now
        if not self.root.is_dir():
            return
        for folder in self.root.iterdir():
            try:
                if folder.is_dir() and now - folder.stat().st_mtime > RESULT_TTL_SECONDS:
                    shutil.rmtree(folder, ignore_errors=True)
            except OSError:
                pass


def create_app(data_dir, secret=None, static_dir=STATIC_DIR):
    """Build the application.

    `data_dir` holds stored runs. `secret`, when set, must arrive in the
    X-MagSens-Secret header of every request (used when a portal proxies the tool).
    """
    results = Path(data_dir) / "results"
    results.mkdir(parents=True, exist_ok=True)
    store = service.CaseStore(results)
    cleaner = _Cleaner(results)
    cleaner.sweep(force=True)

    app = FastAPI(title="Magnitude sensitivity", docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False

    if secret:
        @app.middleware("http")
        async def require_secret(request: Request, call_next):
            given = request.headers.get(SECRET_HEADER, "")
            if not hmac.compare_digest(given.encode("utf-8"), secret.encode("utf-8")):
                return _json({"ok": False, "error": "Open this tool from the portal."}, 403)
            return await call_next(request)

    @app.get("/api/health")
    def health():
        return _json({"ok": True})

    @app.post("/api/deterministic/preview")
    def det_preview(payload: dict = Body(...)):
        return _answer(service.preview_table, payload)

    @app.post("/api/deterministic/run")
    def det_run(payload: dict = Body(...)):
        cleaner.sweep()
        return _answer(service.run_case, payload, store)

    @app.post("/api/deterministic/view")
    def det_view(payload: dict = Body(...)):
        return _answer(service.update_view, payload, store)

    @app.post("/api/deterministic/figure")
    def det_figure(payload: dict = Body(...)):
        try:
            png, filename = service.figure_png(payload, store)
        except Exception as exc:
            traceback.print_exc()
            return _json({"ok": False, "error": str(exc)}, 400)
        return Response(png, media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })

    @app.get("/api/deterministic/results/{run_id}/{name}")
    def det_result(run_id: str, name: str):
        target = store.file(run_id, name)
        if target is None:
            return _json({"ok": False, "error": "File not found."}, 404)
        kind = "text/csv" if target.suffix == ".csv" else "image/png"
        return FileResponse(target, media_type=kind, headers={"Cache-Control": "no-store"})

    @app.post("/api/array-design/run")
    def ad_run(payload: dict = Body(...)):
        return _answer(design.run_design, payload)

    @app.post("/api/array-design/shapefile")
    def ad_shapefile(payload: dict = Body(...)):
        return _answer(shapefile.read_uploaded_shapefile, payload)

    @app.post("/api/array-design/sensitivity")
    def ad_sensitivity(payload: dict = Body(...)):
        return _answer(sensitivity.run_sensitivity, payload)

    @app.post("/api/array-design/optimize")
    def ad_optimize(payload: dict = Body(...)):
        return _answer(optimizer.start_optimize, payload)

    @app.post("/api/array-design/volume")
    def ad_volume(payload: dict = Body(...)):
        return _answer(volume.run_volume, payload)

    @app.get("/api/array-design/job")
    def ad_job(id: str = ""):
        return _json(optimizer.job_snapshot(id))

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"])
    def unknown(rest: str):
        return _json({"ok": False, "error": "Unknown address."}, 404)

    if Path(static_dir).is_dir() and (Path(static_dir) / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="pages")
    else:
        @app.get("/")
        def missing_pages():
            return Response(
                "The web pages are not built. Run npm install and npm run build in the web folder.",
                status_code=503, media_type="text/plain",
            )

    return app
