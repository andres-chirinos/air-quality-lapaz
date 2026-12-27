"""End-to-end Playwright verification suite for the Aire Bolivia editorial explorer.

Serves built ``dashboard/dist/`` mounted under ``/air-quality-lapaz/`` on an ephemeral
local port and runs headless Chromium checks across desktop (1440x900) and mobile
(390x844) viewports.
"""

from __future__ import annotations

import functools
import http.server
import os
import re
import socketserver
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Iterator

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dashboard" / "dist"
MOUNT_PREFIX = "/air-quality-lapaz"

ROUTES = [
    f"{MOUNT_PREFIX}/",
    f"{MOUNT_PREFIX}/territorio/",
    f"{MOUNT_PREFIX}/estaciones/",
    f"{MOUNT_PREFIX}/datos/",
]

SINGLE_WORD_ES_RE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+$")

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ODKN/standards jargon",
        re.compile(
            r"\b(?:ODKN|OKF|ODCS|XKOS|DuckDB|SQL|RFC[- ]?4180|SHA-?256|SHA256|JSON-LD|Frictionless|OpenAPI)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Plane/Tier/TLP/did",
        re.compile(
            r"\b(?:Plane\s*[012]|Tier\s*[12](?:/[12])?|TLP:(?:CLEAR|GREEN|AMBER|RED)|st/v1|did:web)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ODKN metadata nouns",
        re.compile(
            r"\b(?:Drift|Crosswalk|cuarentena|quarantine|ine-dpa|datapackage(?:\.json|\.yaml)?|tableschema|llms\.txt)\b",
            re.IGNORECASE,
        ),
    ),
    ("ISO/ratio jargon", re.compile(r"\b(?:BO-[BCHLNOPST]|1:0)\b", re.IGNORECASE)),
    (
        "Air-quality raw codes",
        re.compile(
            r"\b(?:ica50|zone_id|id_parametro|all_varchar|fue_reparado|calidad_bandera|fuente_cruda|"
            r"lugar_nombre|valor_ica|fecha_hora_registro|fecha_hora_calculo|codigo_ine|esquema_taxonomico)\b",
            re.IGNORECASE,
        ),
    ),
    ("Raw typo source label", re.compile(r"Informaci[oó]n Ambienta\s+y", re.IGNORECASE)),
    ("Raw snake_case identifier", re.compile(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b")),
]


class SubpathStaticHandler(http.server.SimpleHTTPRequestHandler):
    """Serves ``DIST_DIR`` strictly under ``/air-quality-lapaz/``."""

    def translate_path(self, path: str) -> str:
        parsed = urllib.parse.urlsplit(path)
        clean_path = urllib.parse.unquote(parsed.path)
        if clean_path == MOUNT_PREFIX:
            clean_path = f"{MOUNT_PREFIX}/"
        if not clean_path.startswith(f"{MOUNT_PREFIX}/"):
            # Return a guaranteed non-existent path so SimpleHTTPRequestHandler responds 404
            return str(DIST_DIR / "__not_mounted_404__")
        rel = clean_path[len(MOUNT_PREFIX) :]
        return super().translate_path(rel)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    assert DIST_DIR.is_dir(), f"Missing built dashboard at {DIST_DIR}. Run npm run build first."
    handler = functools.partial(SubpathStaticHandler, directory=str(DIST_DIR))
    server = ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    chrome_path = Path("/usr/bin/google-chrome")
    with sync_playwright() as p:
        launch_kwargs: dict[str, object] = {"headless": True}
        if chrome_path.is_file() and os.access(chrome_path, os.X_OK):
            launch_kwargs["executable_path"] = str(chrome_path)
        br = p.chromium.launch(**launch_kwargs)
        try:
            yield br
        finally:
            br.close()


def _attach_watchers(page: Page, allowed_origin: str) -> tuple[list[str], list[str], list[str], list[str]]:
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_responses: list[str] = []
    external_requests: list[str] = []

    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "response",
        lambda res: failed_responses.append(f"{res.status} {res.url}")
        if res.status >= 400
        else None,
    )

    def on_request(req) -> None:
        url = req.url
        if url.startswith(("data:", "blob:", "about:")):
            return
        if not url.startswith(allowed_origin):
            external_requests.append(url)

    page.on("request", on_request)
    return console_errors, page_errors, failed_responses, external_requests


def _assert_single_word_headings(page: Page, context_label: str) -> None:
    items = page.evaluate(
        """() => {
            const sels = 'header nav a, h1, h2, h3, [role="tab"]';
            return Array.from(document.querySelectorAll(sels)).map(el => ({
                tag: el.tagName.toLowerCase(),
                role: el.getAttribute('role') || '',
                text: (el.textContent || '').trim(),
            }));
        }"""
    )
    assert len(items) > 0, f"No headings/nav/tabs found on {context_label}"
    for item in items:
        text = item["text"]
        assert SINGLE_WORD_ES_RE.match(text), (
            f"Non-single-word label on {context_label}: <{item['tag']} role={item['role']!r}> -> {text!r}"
        )


def _assert_zero_forbidden_jargon(page: Page, context_label: str) -> None:
    body_text = page.evaluate("() => document.body.innerText || ''")
    for label, pattern in FORBIDDEN_PATTERNS:
        m = pattern.search(body_text)
        assert m is None, f"Forbidden jargon ({label}: {m.group(0)!r}) detected on {context_label}"


def _assert_no_horizontal_overflow(page: Page, context_label: str) -> None:
    metrics = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth })"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (
        f"Horizontal overflow on {context_label}: scrollWidth={metrics['scrollWidth']} > clientWidth={metrics['clientWidth']}"
    )


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)], ids=["desktop", "mobile"])
@pytest.mark.parametrize("route", ROUTES)
def test_routes_core_gates(browser: Browser, base_url: str, route: str, viewport: tuple[int, int]) -> None:
    """Verify HTTP 200, 0 console/page/external errors, single-word titles, 0 jargon, 0 overflow."""
    context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        response = page.goto(f"{base_url}{route}", wait_until="networkidle")
        assert response is not None and response.status == 200, f"Expected 200 on {route}"
        page.wait_for_selector("main h1")

        # Wait briefly for async JSON payloads & Observable charts to hydrate
        page.wait_for_timeout(450)

        label = f"{route}@{viewport[0]}x{viewport[1]}"
        assert console_errors == [], f"Console errors on {label}: {console_errors}"
        assert page_errors == [], f"Page errors on {label}: {page_errors}"
        assert failed_responses == [], f"Failed responses on {label}: {failed_responses}"
        assert external_requests == [], f"External requests on {label}: {external_requests}"

        # Brand exists outside <nav>
        brand_text = page.locator("header > .header-inner > a.site-brand").inner_text().strip()
        assert brand_text == "Aire Bolivia"

        _assert_single_word_headings(page, label)
        _assert_zero_forbidden_jargon(page, label)
        _assert_no_horizontal_overflow(page, label)
    finally:
        context.close()


def test_resumen_map_and_search_dialog(browser: Browser, base_url: str) -> None:
    """Verify offline Bolivia SVG renders 9 depts + 16 station dots, map click navigates, and search dialog works."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
        page.wait_for_selector("#resumen-map svg path[data-depto]")

        dept_count = page.locator("#resumen-map svg path[data-depto]").count()
        station_count = page.locator("#resumen-map svg circle[data-estacion]").count()
        assert dept_count == 9, f"Expected 9 Bolivia departments in SVG, got {dept_count}"
        assert station_count == 16, f"Expected 16 station dots in SVG, got {station_count}"

        # Verify valid KPI count rendered (32.029 in es-BO)
        kpi_valid = page.locator("#kpi-validos").inner_text().strip()
        assert "32" in kpi_valid and "029" in kpi_valid, f"Unexpected valid KPI count: {kpi_valid}"

        # Open native search <dialog>, verify single-word h2 & 0 jargon, filter live, and close
        page.locator(".search-trigger").click()
        dialog = page.locator("#buscar-dialog")
        dialog.wait_for(state="visible")
        _assert_single_word_headings(page, "search-dialog-open")
        _assert_zero_forbidden_jargon(page, "search-dialog-open")

        page.locator("#buscar-input").fill("Potosí")
        page.wait_for_timeout(150)
        results_count = page.locator("#buscar-results li").count()
        assert results_count >= 2, f"Expected Potosí search matches, got {results_count}"

        page.locator('#buscar-dialog button:has-text("Cerrar")').click()
        dialog.wait_for(state="hidden")

        # Click department '02' (La Paz) on Bolivia SVG and verify navigation to /territorio/?depto=02
        page.locator('#resumen-map svg path[data-depto="02"]').click()
        page.wait_for_url(re.compile(r"/air-quality-lapaz/territorio/\?depto=02"))
        page.wait_for_selector("#territorio-scope-label")
        page.wait_for_timeout(300)
        assert "La Paz" in page.locator("#territorio-scope-label").inner_text()

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_territorio_tabs_guarded_sort_and_fallback(browser: Browser, base_url: str) -> None:
    """Verify Territorio tabs, guarded command=--sort (no double-sort!), and unknown ?depto= fallback."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        # Unknown ?depto=99 must gracefully fall back to national view without errors
        page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/?depto=99", wait_until="networkidle")
        page.wait_for_selector("#tbody-departamentos tr")
        assert "Bolivia" in page.locator("#territorio-scope-label").inner_text()
        assert page.locator("#tbody-departamentos tr").count() == 9

        # Sort by Promedio (ascending then descending) and verify order actually changes (no Chrome double-sort)
        prom_btn = page.locator('#tabla-departamentos thead th button:has-text("Promedio")')
        prom_btn.click()
        page.wait_for_timeout(100)
        asc_first = page.locator("#tbody-departamentos tr").first.locator("th").inner_text().strip()
        assert (
            page.locator('#tabla-departamentos thead th:has-text("Promedio")').get_attribute("aria-sort")
            == "ascending"
        )

        prom_btn.click()
        page.wait_for_timeout(100)
        desc_first = page.locator("#tbody-departamentos tr").first.locator("th").inner_text().strip()
        assert (
            page.locator('#tabla-departamentos thead th:has-text("Promedio")').get_attribute("aria-sort")
            == "descending"
        )
        assert asc_first != desc_first, f"Sort did not change row order ({asc_first} vs {desc_first})"

        # Switch to Ciudades tab and verify single-word headings + 0 jargon + 12 cities
        page.locator("#tab-ciudades").click()
        page.wait_for_timeout(200)
        assert page.locator("#tbody-ciudades tr").count() == 12
        _assert_single_word_headings(page, "territorio-tab-ciudades")
        _assert_zero_forbidden_jargon(page, "territorio-tab-ciudades")

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_estaciones_hourly_vs_daily_and_fallback(browser: Browser, base_url: str) -> None:
    """Verify 24h diurnal cycle for GAMLP La Paz vs clean editorial notice for daily-only stations + unknown param fallback."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        # Unknown ?estacion=inexistente falls back safely
        page.goto(f"{base_url}{MOUNT_PREFIX}/estaciones/?estacion=inexistente", wait_until="networkidle")
        page.wait_for_selector("#est-series-chart svg")
        assert page.locator("#est-station-select option").count() == 16

        # Explicitly select hourly GAMLP La Paz station -> 24h diurnal chart visible, notice hidden
        page.locator("#est-station-select").select_option("lpz_garaje_municipal")
        page.wait_for_timeout(250)
        assert page.locator("#est-diurnal-notice").is_hidden()
        assert page.locator("#est-diurnal-chart svg").count() >= 1
        assert page.locator("#est-seasonality-chart svg").count() >= 1

        # Select daily-only Potosí station -> editorial notice visible, diurnal figure hidden
        page.locator("#est-station-select").select_option("potosi_uatf")
        page.wait_for_timeout(250)
        assert page.locator("#est-diurnal-notice").is_visible()
        assert "valor diario consolidado" in page.locator("#est-diurnal-notice").inner_text()
        assert page.locator("#est-diurnal-figure").is_hidden()
        assert page.locator("#est-seasonality-chart svg").count() >= 1

        _assert_single_word_headings(page, "estaciones-potosi")
        _assert_zero_forbidden_jargon(page, "estaciones-potosi")

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_datos_filter_sort_pagination_and_downloads(browser: Browser, base_url: str) -> None:
    """Verify /datos/ search, filter, sort, pagination, tabs, and HTTP 200 CSV + Parquet downloads."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        page.goto(f"{base_url}{MOUNT_PREFIX}/datos/", wait_until="networkidle")
        page.wait_for_selector("#tbody-mediciones tr")
        page.wait_for_selector('#datos-downloads a[data-download-format="csv"]')

        # Default pagination shows 50 rows
        assert page.locator("#tbody-mediciones tr").count() == 50
        page1_first = page.locator("#tbody-mediciones tr").first.inner_text()

        # Click Siguiente -> page 2 changes rows
        page.locator("#med-next").click()
        page.wait_for_timeout(100)
        page2_first = page.locator("#tbody-mediciones tr").first.inner_text()
        assert page1_first != page2_first, "Pagination Siguiente did not advance rows"

        # Return to page 1 via Anterior
        page.locator("#med-prev").click()
        page.wait_for_timeout(100)

        # Filter by Departamento = Potosí & search
        page.locator("#med-depto").select_option("Potosí")
        page.wait_for_timeout(150)
        first_dep = page.locator("#tbody-mediciones tr").first.locator("td").first.inner_text().strip()
        assert first_dep == "Potosí"

        # Sort by ICA descending -> high values first
        ica_btn = page.locator('#tabla-mediciones thead th button:has-text("ICA")')
        ica_btn.click()  # ascending
        page.wait_for_timeout(150)
        low_ica = float(
            page.locator("#tbody-mediciones tr").first.locator("td.num").inner_text().replace(",", ".")
        )
        ica_btn.click()  # descending
        page.wait_for_timeout(150)
        high_ica = float(
            page.locator("#tbody-mediciones tr").first.locator("td.num").inner_text().replace(",", ".")
        )
        assert high_ica > low_ica, f"Expected ICA descending ({high_ica}) > ascending ({low_ica})"

        # Switch tabs Estaciones & Departamentos and verify zero jargon + single-word headings
        page.locator("#tab-estaciones").click()
        page.wait_for_timeout(150)
        assert page.locator("#tbody-datos-estaciones tr").count() == 16
        _assert_single_word_headings(page, "datos-tab-estaciones")
        _assert_zero_forbidden_jargon(page, "datos-tab-estaciones")

        page.locator("#tab-departamentos").click()
        page.wait_for_timeout(150)
        assert page.locator("#tbody-datos-deptos tr").count() == 9
        _assert_single_word_headings(page, "datos-tab-departamentos")
        _assert_zero_forbidden_jargon(page, "datos-tab-departamentos")

        # Verify ALL CSV & Parquet download links return HTTP 200 with valid non-empty content
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('#datos-downloads a[href]')).map(a => ({
                href: a.href,
                format: a.dataset.downloadFormat,
                text: (a.textContent || '').trim(),
            }))"""
        )
        csv_links = [l for l in links if l["format"] == "csv"]
        parquet_links = [l for l in links if l["format"] == "parquet"]
        assert len(csv_links) >= 2, f"Expected >=2 CSV downloads, got {csv_links}"
        assert len(parquet_links) >= 2, f"Expected >=2 Parquet downloads, got {parquet_links}"

        for item in csv_links:
            with urllib.request.urlopen(item["href"]) as resp:
                assert resp.status == 200
                body = resp.read(2048)
                assert len(body) > 100
                assert not body.startswith(b"\xef\xbb\xbf"), "CSV must be UTF-8 without BOM"
                assert b"," in body.splitlines()[0]

        for item in parquet_links:
            with urllib.request.urlopen(item["href"]) as resp:
                assert resp.status == 200
                body = resp.read()
                assert len(body) > 1000
                assert body[:4] == b"PAR1" and body[-4:] == b"PAR1", "Invalid Parquet magic header/footer"

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_focusgroup_keyboard_tab_navigation(browser: Browser, base_url: str) -> None:
    """Regression: Chrome 158 native focusgroup tabs MUST allow ArrowRight/ArrowLeft + Enter navigation."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        # 1) /territorio/ tabs
        page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
        page.wait_for_selector("#tbody-departamentos tr")

        page.locator("#tab-departamentos").focus()
        assert page.evaluate("() => document.activeElement?.id") == "tab-departamentos"
        page.keyboard.press("ArrowRight")
        assert page.evaluate("() => document.activeElement?.id") == "tab-ciudades", (
            "ArrowRight did not move keyboard focus to #tab-ciudades under Chrome focusgroup"
        )
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        assert page.locator("#tab-ciudades").get_attribute("aria-selected") == "true"
        assert page.locator("#tab-departamentos").get_attribute("aria-selected") == "false"
        assert page.locator("#tbody-ciudades tr").count() == 12

        page.keyboard.press("ArrowLeft")
        assert page.evaluate("() => document.activeElement?.id") == "tab-departamentos"
        page.keyboard.press("Enter")
        page.wait_for_timeout(100)
        assert page.locator("#tab-departamentos").get_attribute("aria-selected") == "true"

        # 2) /datos/ tabs
        page.goto(f"{base_url}{MOUNT_PREFIX}/datos/", wait_until="networkidle")
        page.wait_for_selector("#tbody-mediciones tr")

        page.locator("#tab-mediciones").focus()
        assert page.evaluate("() => document.activeElement?.id") == "tab-mediciones"
        page.keyboard.press("ArrowRight")
        assert page.evaluate("() => document.activeElement?.id") == "tab-estaciones", (
            "ArrowRight did not move keyboard focus to #tab-estaciones under Chrome focusgroup"
        )
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        assert page.locator("#tab-estaciones").get_attribute("aria-selected") == "true"
        assert page.locator("#tbody-datos-estaciones tr").count() == 16

        page.keyboard.press("ArrowRight")
        assert page.evaluate("() => document.activeElement?.id") == "tab-departamentos"
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        assert page.locator("#tab-departamentos").get_attribute("aria-selected") == "true"
        assert page.locator("#tbody-datos-deptos tr").count() == 9

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_territorio_aria_sort_cleared_on_filter_and_reset(browser: Browser, base_url: str) -> None:
    """Regression: filtering or clicking #depto-reset MUST clear stale aria-sort on /territorio/ tables."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
        page.wait_for_selector("#tbody-departamentos tr")

        # Sort Departamentos by Promedio -> filter to La Paz -> reset to Bolivia
        page.locator('#tabla-departamentos thead th button:has-text("Promedio")').click()
        page.wait_for_timeout(100)
        assert page.locator("#tabla-departamentos thead th[aria-sort]").count() == 1

        page.locator("#depto-select").select_option("02")
        page.wait_for_timeout(150)
        assert page.locator("#tabla-departamentos thead th[aria-sort]").count() == 0

        # Re-sort while filtered and then click #depto-reset -> aria-sort must be cleared
        page.locator('#tabla-departamentos thead th button:has-text("Promedio")').click()
        page.wait_for_timeout(100)
        assert page.locator("#tabla-departamentos thead th[aria-sort]").count() == 1
        page.locator("#depto-reset").click()
        page.wait_for_timeout(150)
        assert page.locator("#tabla-departamentos thead th[aria-sort]").count() == 0

        # Switch to Ciudades, sort by Promedio, then filter -> stale aria-sort must be cleared
        page.locator("#tab-ciudades").click()
        page.wait_for_timeout(150)
        page.locator('#tabla-ciudades thead th button:has-text("Promedio")').click()
        page.wait_for_timeout(100)
        assert page.locator("#tabla-ciudades thead th[aria-sort]").count() == 1

        page.locator("#depto-select").select_option("02")
        page.wait_for_timeout(150)
        assert page.locator("#tabla-ciudades thead th[aria-sort]").count() == 0

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_territorio_map_keyboard_focus_preserved(browser: Browser, base_url: str) -> None:
    """Regression: pressing Enter on a /territorio/ Bolivia map polygon MUST restore focus to that polygon."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
        page.wait_for_selector('#ter-map svg path[data-depto="03"]')

        poly = page.locator('#ter-map svg path[data-depto="03"]')
        poly.focus()
        assert page.evaluate("() => document.activeElement?.getAttribute('data-depto')") == "03"

        # Press Enter to select Cochabamba (03)
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        assert "Cochabamba" in page.locator("#territorio-scope-label").inner_text()
        active_info = page.evaluate(
            "() => ({ tag: document.activeElement?.tagName, depto: document.activeElement?.getAttribute('data-depto') })"
        )
        assert active_info["tag"] != "BODY" and active_info["depto"] == "03", (
            f"Focus dropped after map keyboard activation: {active_info}"
        )

        # Press Enter again to deselect back to national view -> focus still preserved on 03
        page.keyboard.press("Enter")
        page.wait_for_timeout(250)
        assert "Bolivia" in page.locator("#territorio-scope-label").inner_text()
        active_info2 = page.evaluate(
            "() => ({ tag: document.activeElement?.tagName, depto: document.activeElement?.getAttribute('data-depto') })"
        )
        assert active_info2["tag"] != "BODY" and active_info2["depto"] == "03", (
            f"Focus dropped after map keyboard toggle-off: {active_info2}"
        )

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_bolivia_map_fill_opacity_wcag_aa(browser: Browser, base_url: str) -> None:
    """Regression: non-dimmed Bolivia map polygons MUST use fill-opacity=1 to preserve WCAG 2.1 AA contrast."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        # 1) Resumen national map: all 9 polygons must have fill-opacity="1"
        page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
        page.wait_for_selector("#resumen-map svg path[data-depto]")
        resumen_opacities = page.evaluate(
            """() => Array.from(document.querySelectorAll('#resumen-map svg path[data-depto]'))
                .map(p => ({ depto: p.getAttribute('data-depto'), opacity: p.getAttribute('fill-opacity') }))"""
        )
        assert len(resumen_opacities) == 9
        for item in resumen_opacities:
            assert item["opacity"] == "1", f"Resumen map polygon degraded opacity: {item}"

        # 2) Territorio filtered map (?depto=02): selected polygon must have fill-opacity="1", others "0.38"
        page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/?depto=02", wait_until="networkidle")
        page.wait_for_selector('#ter-map svg path[data-depto="02"]')
        ter_opacities = page.evaluate(
            """() => Array.from(document.querySelectorAll('#ter-map svg path[data-depto]'))
                .map(p => ({ depto: p.getAttribute('data-depto'), opacity: p.getAttribute('fill-opacity') }))"""
        )
        assert len(ter_opacities) == 9
        for item in ter_opacities:
            expected = "1" if item["depto"] == "02" else "0.38"
            assert item["opacity"] == expected, f"Territorio map polygon opacity mismatch: {item}"

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


def test_search_dialog_single_escape_closes_with_query(browser: Browser, base_url: str) -> None:
    """Regression: pressing Escape once while #buscar-input has text MUST immediately close #buscar-dialog."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    console_errors, page_errors, failed_responses, external_requests = _attach_watchers(page, base_url)
    try:
        page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
        page.locator(".search-trigger").click()
        dialog = page.locator("#buscar-dialog")
        dialog.wait_for(state="visible")

        search_input = page.locator("#buscar-input")
        search_input.fill("ZZZ_INEXISTENTE_99999")
        page.wait_for_timeout(150)
        assert page.evaluate("() => document.getElementById('buscar-dialog')?.open") is True

        # Single Escape press must dismiss the modal dialog immediately (not just clear input[type="search"])
        search_input.focus()
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden", timeout=3000)
        assert page.evaluate("() => document.getElementById('buscar-dialog')?.open") is False

        # Reopen and verify Cerrar button still closes cleanly
        page.locator(".search-trigger").click()
        dialog.wait_for(state="visible")
        page.locator('#buscar-dialog button:has-text("Cerrar")').click()
        dialog.wait_for(state="hidden", timeout=3000)

        assert console_errors == []
        assert page_errors == []
        assert failed_responses == []
        assert external_requests == []
    finally:
        context.close()


