"""Pytest fixtures for the 100% opaque-box 4-tier E2E test suite.

All third-party libraries (PyYAML, DuckDB, PyArrow, jsonschema, Playwright) are
loaded lazily via `tests/e2e/_helpers.py` so collection (`pytest --collect-only`)
and non-browser tiers run cleanly in any Python >=3.12 environment with pytest.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from ._helpers import (
    ALLOWED_FUENTE_CODIGOS,
    ALLOWED_QUARANTINE_MOTIVOS,
    BASELINE_FLOORS,
    BOLIVIA_DEPARTMENTS,
    CANONICAL_CITIES,
    CONSOLIDATED_DIR,
    DASHBOARD_DIR,
    DASHBOARD_DIST_DIR,
    DASHBOARD_PUBLIC_DATA_DIR,
    DATA_DIR,
    FORBIDDEN_JARGON_PATTERNS,
    FORBIDDEN_NEON_HEX,
    FORBIDDEN_VISIBLE_TABLE_HEADERS_RE,
    ICA_LEVEL_NAMES,
    ICA_MATTE_HEX,
    KNOWLEDGE_DIR,
    MOUNT_PREFIX,
    PROCESSED_DIR,
    RAW_DIR,
    REF_INE_DPA_DIR,
    REPO_ROOT,
    REQUIRED_CONSOLIDATED_COLS,
    REQUIRED_PROCESSED_COLS,
    REQUIRED_QUARANTINE_COLS,
    REQUIRED_STATION_COLS,
    ROUTES,
    SCRIPTS_DIR,
    SINGLE_WORD_ES_RE,
    VIEWPORTS,
    WORKFLOWS_DIR,
    MountedSiteServer,
    PageTelemetry,
    as_list,
    assert_csv_parquet_parity,
    check_utf8_no_bom_lf,
    collect_forbidden_jargon_in_text,
    collect_forbidden_jargon_violations,
    collect_single_word_violations,
    execute_computation_sql,
    extract_computation_sql,
    find_station_select,
    goto_and_wait,
    hex_to_rgb_str,
    is_allowed_local_url,
    measure_horizontal_overflow,
    normalize_es_number,
    parse_markdown_frontmatter,
    require_playwright_sync_api,
    resolve_chromium_launch_candidates,
    run_odkn_mcp_session,
    run_uv,
    sha256_file,
    start_subpath_server,
)

__all__ = [
    "ALLOWED_FUENTE_CODIGOS",
    "ALLOWED_QUARANTINE_MOTIVOS",
    "BASELINE_FLOORS",
    "BOLIVIA_DEPARTMENTS",
    "CANONICAL_CITIES",
    "CONSOLIDATED_DIR",
    "DASHBOARD_DIR",
    "DASHBOARD_DIST_DIR",
    "DASHBOARD_PUBLIC_DATA_DIR",
    "DATA_DIR",
    "FORBIDDEN_JARGON_PATTERNS",
    "FORBIDDEN_NEON_HEX",
    "FORBIDDEN_VISIBLE_TABLE_HEADERS_RE",
    "ICA_LEVEL_NAMES",
    "ICA_MATTE_HEX",
    "KNOWLEDGE_DIR",
    "MOUNT_PREFIX",
    "MountedSiteServer",
    "PROCESSED_DIR",
    "PageTelemetry",
    "RAW_DIR",
    "REF_INE_DPA_DIR",
    "REPO_ROOT",
    "REQUIRED_CONSOLIDATED_COLS",
    "REQUIRED_PROCESSED_COLS",
    "REQUIRED_QUARANTINE_COLS",
    "REQUIRED_STATION_COLS",
    "ROUTES",
    "SCRIPTS_DIR",
    "SINGLE_WORD_ES_RE",
    "VIEWPORTS",
    "WORKFLOWS_DIR",
    "as_list",
    "assert_csv_parquet_parity",
    "check_utf8_no_bom_lf",
    "collect_forbidden_jargon_in_text",
    "collect_forbidden_jargon_violations",
    "collect_single_word_violations",
    "execute_computation_sql",
    "extract_computation_sql",
    "find_station_select",
    "goto_and_wait",
    "hex_to_rgb_str",
    "is_allowed_local_url",
    "measure_horizontal_overflow",
    "normalize_es_number",
    "parse_markdown_frontmatter",
    "run_odkn_mcp_session",
    "run_uv",
    "sha256_file",
    "start_subpath_server",
]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="function")
def static_site_server_factory() -> Iterator[Callable[..., MountedSiteServer]]:
    """Factory starting ephemeral subpath-mounted servers and guaranteeing teardown."""
    started: list[MountedSiteServer] = []

    def _start(root_dir: Path, prefix: str = MOUNT_PREFIX) -> MountedSiteServer:
        srv = start_subpath_server(root_dir=root_dir, prefix=prefix)
        started.append(srv)
        return srv

    try:
        yield _start
    finally:
        for srv in reversed(started):
            srv.close()


@pytest.fixture(scope="session")
def dashboard_server() -> Iterator[MountedSiteServer]:
    """Session-scoped local HTTP server mounting `dashboard/dist/` at `/air-quality-lapaz/`."""
    index_html = DASHBOARD_DIST_DIR / "index.html"
    assert index_html.is_file(), (
        f"Built Astro site not found at {index_html}. "
        f"Run `uv run python scripts/sync_dashboard_data.py && "
        f"BASE_PATH=/air-quality-lapaz/ npm --prefix dashboard run build` first."
    )
    srv = start_subpath_server(root_dir=DASHBOARD_DIST_DIR, prefix=MOUNT_PREFIX)
    try:
        yield srv
    finally:
        srv.close()


@pytest.fixture(scope="package")
def pw_browser() -> Iterator[Any]:
    """Package-scoped headless Chromium/Chrome browser (offline-first, zero downloads)."""
    sync_playwright = require_playwright_sync_api()
    pw = sync_playwright().start()
    browser = None
    errors: list[str] = []
    for kwargs in resolve_chromium_launch_candidates():
        try:
            browser = pw.chromium.launch(**kwargs)
            break
        except Exception as exc:  # pragma: no cover - fallback chain
            errors.append(f"{kwargs.get('executable_path', '<default>')}: {exc}")
    if browser is None:
        pw.stop()
        pytest.fail(
            "Unable to launch headless Chromium/Chrome via Playwright:\n- "
            + "\n- ".join(errors)
        )
    try:
        yield browser
    finally:
        browser.close()
        pw.stop()


@pytest.fixture(scope="function")
def open_tracked_page(
    pw_browser: Any,
    request: pytest.FixtureRequest,
) -> Iterator[Callable[..., tuple[Any, PageTelemetry]]]:
    """Factory opening an isolated Playwright page with strict offline network & error telemetry."""
    contexts: list[Any] = []

    def _open(
        *,
        viewport: dict[str, int] | None = None,
        block_external: bool = True,
        allowed_ports: set[int] | None = None,
    ) -> tuple[Any, PageTelemetry]:
        vp = viewport or VIEWPORTS["desktop"]
        ports: set[int] = set(allowed_ports or set())
        if not ports and "dashboard_server" in request.fixturenames:
            srv = request.getfixturevalue("dashboard_server")
            ports.add(srv.port)

        context = pw_browser.new_context(
            viewport=vp,
            locale="es-BO",
            timezone_id="America/La_Paz",
        )
        contexts.append(context)
        telemetry = PageTelemetry(allowed_ports=set(ports))

        def _handle_route(route: Any) -> None:
            url = route.request.url
            if is_allowed_local_url(url, ports):
                route.continue_()
            else:
                if block_external:
                    route.abort("blockedbyclient")
                else:
                    route.continue_()

        if block_external:
            context.route("**/*", _handle_route)

        page = context.new_page()

        def _on_request(req: Any) -> None:
            entry = {
                "url": req.url,
                "method": req.method,
                "resource_type": req.resource_type,
            }
            telemetry.requests.append(entry)
            if not is_allowed_local_url(req.url, ports):
                telemetry.external_requests.append(entry)

        def _on_response(resp: Any) -> None:
            if resp.status >= 400:
                telemetry.failed_responses.append(
                    {
                        "url": resp.url,
                        "status": resp.status,
                        "method": resp.request.method,
                    }
                )

        def _on_request_failed(req: Any) -> None:
            telemetry.request_failures.append(
                {
                    "url": req.url,
                    "failure": str(req.failure),
                }
            )

        def _on_console(msg: Any) -> None:
            if msg.type == "error":
                telemetry.console_errors.append(msg.text)

        def _on_pageerror(exc: Any) -> None:
            telemetry.page_errors.append(str(exc))

        page.on("request", _on_request)
        page.on("response", _on_response)
        page.on("requestfailed", _on_request_failed)
        page.on("console", _on_console)
        page.on("pageerror", _on_pageerror)
        return page, telemetry

    try:
        yield _open
    finally:
        for ctx in reversed(contexts):
            ctx.close()


@pytest.fixture(scope="session")
def ensure_dashboard_synced() -> Path:
    """Ensure gitignored `dashboard/public/data/` is populated via read-only sync script."""
    sync_script = SCRIPTS_DIR / "sync_dashboard_data.py"
    assert sync_script.is_file(), f"Missing sync script: {sync_script}"
    has_json = (
        DASHBOARD_PUBLIC_DATA_DIR.is_dir()
        and any(DASHBOARD_PUBLIC_DATA_DIR.glob("*.json"))
    )
    if not has_json:
        proc = run_uv(["python", str(sync_script)], cwd=REPO_ROOT, timeout=120)
        assert proc.returncode == 0, (
            f"scripts/sync_dashboard_data.py failed (exit {proc.returncode}):\n"
            f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
        )
    assert DASHBOARD_PUBLIC_DATA_DIR.is_dir() and any(
        DASHBOARD_PUBLIC_DATA_DIR.iterdir()
    ), f"Synced data directory is empty: {DASHBOARD_PUBLIC_DATA_DIR}"
    return DASHBOARD_PUBLIC_DATA_DIR
