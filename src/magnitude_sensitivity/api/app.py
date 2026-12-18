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

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from ..array_design import design, optimizer, sensitivity, shapefile, volume
from ..deterministic import service, texnet
from . import models
from .models import as_payload

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
SECRET_HEADER = "x-magsens-secret"
RESULT_TTL_SECONDS = 24 * 3600
CLEAN_EVERY_SECONDS = 600
SERVER_ERROR = "Something went wrong on the server. The details are in the server log."


def _json(payload, status=200):
    try:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
    except Exception as exc:
        body = json.dumps({"ok": False, "error": "Could not encode the result: " + str(exc)}).encode("utf-8")
        status = 500
    return Response(body, status_code=status, media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def _answer(work, *args):
    """Run one calculation.

    The services report a problem with the inputs as ValueError, which comes back
    as a readable 400. Anything else is a fault in the server: a 500 whose details
    go to the server log, not to the page.
    """
    try:
        return _json(work(*args))
    except ValueError as exc:
        return _json({"ok": False, "error": str(exc)}, 400)
    except Exception:
        traceback.print_exc()
        return _json({"ok": False, "error": SERVER_ERROR}, 500)


def _validation_message(exc):
    """First problem of a request that does not have the documented shape, in words."""
    errors = exc.errors()
    if not errors:
        return "The request is not valid."
    first = errors[0]
    where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    what = str(first.get("msg") or "is not valid")
    if where:
        return f"The request is not valid: {where}: {what}."
    return f"The request is not valid: {what}."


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


def create_app(data_dir, secret=None, static_dir=STATIC_DIR, docs=None):
    """Build the application.

    `data_dir` holds stored runs. `secret`, when set, must arrive in the
    X-MagSens-Secret header of every request (used when a portal proxies the tool).
    `docs` serves the API reference at /docs and /openapi.json; by default only
    when the tool runs on its own (no secret), never behind the portal.
    """
    if docs is None:
        docs = not secret
    results = Path(data_dir) / "results"
    results.mkdir(parents=True, exist_ok=True)
    store = service.CaseStore(results)
    cleaner = _Cleaner(results)
    cleaner.sweep(force=True)

    app = FastAPI(
        title="Magnitude sensitivity",
        description="JSON API of the magnitude-sensitivity map and array-design tools. "
                    "Errors come back as {\"ok\": false, \"error\": \"...\"}: 400 for a problem "
                    "with the inputs, 500 for a fault in the server.",
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.router.redirect_slashes = False

    @app.exception_handler(RequestValidationError)
    async def bad_request(_request: Request, exc: RequestValidationError):
        return _json({"ok": False, "error": _validation_message(exc)}, 400)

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
    def det_preview(body: models.DetPreview):
        return _answer(service.preview_table, as_payload(body))

    @app.post("/api/deterministic/run")
    def det_run(body: models.DetRun):
        payload = as_payload(body)
        cleaner.sweep()
        return _answer(service.run_case, payload, store)

    @app.post("/api/deterministic/view")
    def det_view(body: models.DetView):
        return _answer(service.update_view, as_payload(body), store)

    @app.post("/api/deterministic/figure")
    def det_figure(body: models.DetFigure):
        try:
            png, filename = service.figure_png(as_payload(body), store)
        except ValueError as exc:
            return _json({"ok": False, "error": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            return _json({"ok": False, "error": SERVER_ERROR}, 500)
        return Response(png, media_type="image/png", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })

    @app.post("/api/deterministic/layer")
    def det_layer(body: models.DetLayer):
        return _answer(service.shapefile_layer, as_payload(body))

    @app.post("/api/deterministic/catalog")
    def det_catalog(body: models.DetCatalog):
        return _answer(texnet.import_catalog, as_payload(body))

    @app.get("/api/deterministic/results/{run_id}/{name}")
    def det_result(run_id: str, name: str):
        target = store.file(run_id, name)
        if target is None:
            return _json({"ok": False, "error": "File not found."}, 404)
        kind = "text/csv" if target.suffix == ".csv" else "image/png"
        return FileResponse(target, media_type=kind, headers={"Cache-Control": "no-store"})

    @app.post("/api/array-design/run")
    def ad_run(body: models.AdRun):
        return _answer(design.run_design, as_payload(body))

    @app.post("/api/array-design/shapefile")
    def ad_shapefile(body: models.AdShapefile):
        return _answer(shapefile.read_uploaded_shapefile, as_payload(body))

    @app.post("/api/array-design/sensitivity")
    def ad_sensitivity(body: models.AdSensitivity):
        return _answer(sensitivity.run_sensitivity, as_payload(body))

    @app.post("/api/array-design/optimize")
    def ad_optimize(body: models.AdOptimize):
        return _answer(optimizer.start_optimize, as_payload(body))

    @app.post("/api/array-design/volume")
    def ad_volume(body: models.AdVolume):
        return _answer(volume.run_volume, as_payload(body))

    @app.get("/api/array-design/job")
    def ad_job(id: str = ""):
        return _json(optimizer.job_snapshot(id))

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    def unknown(rest: str):
        return _json({"ok": False, "error": "Unknown address."}, 404)

    if Path(static_dir).is_dir() and (Path(static_dir) / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="pages")
    else:
        @app.get("/", include_in_schema=False)
        def missing_pages():
            return Response(
                "The web pages are not built. Run npm install and npm run build in the web folder.",
                status_code=503, media_type="text/plain",
            )

    return app
