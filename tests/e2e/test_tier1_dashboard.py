"""Tier 1 Opaque-Box Functional E2E Tests — Editorial Web Explorer & Pages CI (Features F11–F14).

Covers:
- F11: Read-only dashboard sync (`scripts/sync_dashboard_data.py`), valid-only default metrics, gitignored outputs
- F12: Astro 5 static build, editorial visual tokens (`portales.mp.gob.bo`), `"Aire Bolivia"` brand,
       self-hosted fonts, 6-level matte ICA palette, zero shadows/neons, responsive overflow
- F13: 4 single-word Spanish routes (`Resumen`, `Territorio`, `Estaciones`, `Datos`), zero forbidden jargon,
       offline Bolivia SVG map, disambiguated stations, `/datos/` downloads & clean headers
- F14: `.github/workflows/deploy-pages.yml` & `pipeline.yml` structure, subpath `/air-quality-lapaz/` isolation
"""

from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

import pytest

from ._helpers import (
    BOLIVIA_DEPARTMENTS,
    DASHBOARD_DIST_DIR,
    DASHBOARD_PUBLIC_DATA_DIR,
    DATA_DIR,
    FORBIDDEN_NEON_HEX,
    FORBIDDEN_VISIBLE_TABLE_HEADERS_RE,
    ICA_MATTE_HEX,
    KNOWLEDGE_DIR,
    MOUNT_PREFIX,
    OUT_OF_SCOPE_TOKENS,
    PROCESSED_DIR,
    REPO_ROOT,
    ROUTES,
    SCRIPTS_DIR,
    SINGLE_WORD_ES_RE,
    VIEWPORTS,
    WORKFLOWS_DIR,
    MountedSiteServer,
    PageTelemetry,
    check_utf8_no_bom_lf,
    collect_forbidden_jargon_violations,
    collect_single_word_violations,
    find_station_select,
    goto_and_wait,
    hex_to_rgb_str,
    measure_horizontal_overflow,
    open_search_dialog,
    parse_yaml_strict,
    read_csv_rows,
    require_pyarrow,
    run_uv,
    snapshot_tree_hashes,
    walk_json_values,
)

# ===========================================================================
# Feature F11 — Read-Only Dashboard Sync (`scripts/sync_dashboard_data.py`) — 5 Tests
# ===========================================================================


def test_f11_sync_script_runs_and_exits_zero() -> None:
    """`scripts/sync_dashboard_data.py` exists, executes cleanly, and populates `dashboard/public/data/`."""
    sync_script = SCRIPTS_DIR / "sync_dashboard_data.py"
    assert sync_script.is_file(), f"Missing dashboard sync script: {sync_script}"
    proc = run_uv(["python", str(sync_script)], cwd=REPO_ROOT, timeout=120)
    assert proc.returncode == 0, (
        f"sync_dashboard_data.py exited {proc.returncode}:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )
    assert DASHBOARD_PUBLIC_DATA_DIR.is_dir() and any(
        DASHBOARD_PUBLIC_DATA_DIR.iterdir()
    ), f"Expected synced files in {DASHBOARD_PUBLIC_DATA_DIR}"


def test_f11_sync_is_strictly_read_only_on_data_and_knowledge() -> None:
    """Running `scripts/sync_dashboard_data.py` leaves every SHA-256 in `data/` and `knowledge/` untouched."""
    sync_script = SCRIPTS_DIR / "sync_dashboard_data.py"
    assert sync_script.is_file(), f"Missing dashboard sync script: {sync_script}"

    before_data = snapshot_tree_hashes(DATA_DIR)
    before_knowledge = snapshot_tree_hashes(KNOWLEDGE_DIR)
    assert before_data, "data/ snapshot unexpectedly empty before sync"

    proc = run_uv(["python", str(sync_script)], cwd=REPO_ROOT, timeout=120)
    assert proc.returncode == 0, f"sync_dashboard_data.py failed: {proc.stderr}"

    after_data = snapshot_tree_hashes(DATA_DIR)
    after_knowledge = snapshot_tree_hashes(KNOWLEDGE_DIR)
    assert after_data == before_data, (
        "sync_dashboard_data.py mutated files under data/ (must be strictly read-only!)"
    )
    assert after_knowledge == before_knowledge, (
        "sync_dashboard_data.py mutated files under knowledge/ (must be strictly read-only!)"
    )


def test_f11_sync_emits_valid_json_csv_parquet_and_is_gitignored(
    ensure_dashboard_synced: Path,
) -> None:
    """Synced `dashboard/public/data/` contains valid JSON, UTF-8 no-BOM LF CSV, Parquet, and is gitignored."""
    _, pq = require_pyarrow()

    json_files = sorted(ensure_dashboard_synced.rglob("*.json"))
    csv_files = sorted(ensure_dashboard_synced.rglob("*.csv"))
    pq_files = sorted(ensure_dashboard_synced.rglob("*.parquet"))

    assert json_files, f"No JSON files emitted in {ensure_dashboard_synced}"
    assert csv_files, f"No downloadable CSV files emitted in {ensure_dashboard_synced}"
    assert pq_files, f"No downloadable Parquet files emitted in {ensure_dashboard_synced}"

    for jf in json_files:
        parsed = json.loads(check_utf8_no_bom_lf(jf))
        assert parsed is not None, f"Empty JSON in {jf}"
    for cf in csv_files:
        _, rows = read_csv_rows(cf)
        assert len(rows) > 0, f"Empty synced CSV: {cf}"
    for pf in pq_files:
        tbl = pq.read_table(pf)
        assert tbl.num_rows > 0, f"Empty synced Parquet: {pf}"

    ign = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", "dashboard/public/data/summary.json"],
        cwd=str(REPO_ROOT),
        check=False,
    )
    assert ign.returncode == 0, "dashboard/public/data/ must be gitignored"


def test_f11_sync_json_contains_no_raw_typo_or_senamhi_contamination(
    ensure_dashboard_synced: Path,
) -> None:
    """Synced JSON files contain zero raw MMAyA typos and zero SENAMHI / San Calixto mentions."""
    typo_re = re.compile(r"Informaci[oó]n\s+Ambienta\s+y", re.I)
    json_files = sorted(ensure_dashboard_synced.rglob("*.json"))
    assert json_files, f"No JSON files found in {ensure_dashboard_synced}"

    for jf in json_files:
        obj = json.loads(check_utf8_no_bom_lf(jf))
        str_hits = walk_json_values(obj, lambda _k, v: isinstance(v, str))
        for path_str, val in str_hits:
            assert not typo_re.search(val), (
                f"Raw MMAyA typo leaked into {jf.name} at {path_str}: {val!r}"
            )
            low = val.lower()
            for tok in OUT_OF_SCOPE_TOKENS:
                assert tok not in low, (
                    f"Out-of-scope token {tok!r} leaked into {jf.name} at {path_str}: {val!r}"
                )


def test_f11_sync_valid_only_default_excludes_flagged_and_quarantined(
    ensure_dashboard_synced: Path,
) -> None:
    """Synced aggregate JSON defaults to `valid_total` (excluding the 797 insufficient-data & 9 quarantined rows)."""
    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    valid_total = int(report["accounting"]["valid_total"])
    processed_total = int(report["accounting"]["processed_total"])
    assert valid_total < processed_total

    found_valid = False
    for jf in sorted(ensure_dashboard_synced.rglob("*.json")):
        obj = json.loads(check_utf8_no_bom_lf(jf))
        int_hits = walk_json_values(
            obj,
            lambda _k, v: isinstance(v, int) and not isinstance(v, bool) and v == valid_total,
        )
        if int_hits:
            found_valid = True
            break
    assert found_valid, (
        f"Expected synced JSON in {ensure_dashboard_synced} to expose valid-only national total "
        f"({valid_total}, excluding 797 flagged + 9 quarantined rows; processed_total={processed_total})"
    )


# ===========================================================================
# Feature F12 — Astro 5 Static Build, Editorial Visual System & Shell — 6 Tests
# ===========================================================================


def test_f12_legacy_qmd_removed_and_dist_has_all_4_routes() -> None:
    """`dashboard.qmd` is deleted and `dashboard/dist/` contains all 4 static routes under `/air-quality-lapaz/`."""
    assert not (REPO_ROOT / "dashboard.qmd").exists(), "Legacy dashboard.qmd must be removed"
    expected_html = [
        DASHBOARD_DIST_DIR / "index.html",
        DASHBOARD_DIST_DIR / "territorio" / "index.html",
        DASHBOARD_DIST_DIR / "estaciones" / "index.html",
        DASHBOARD_DIST_DIR / "datos" / "index.html",
    ]
    for html_path in expected_html:
        assert html_path.is_file(), f"Missing built Astro static route: {html_path}"
        content = html_path.read_text(encoding="utf-8")
        assert len(content) > 200, f"Suspiciously tiny built HTML: {html_path}"
        assert "/air-quality-lapaz/" in content, (
            f"Built route {html_path} missing `/air-quality-lapaz/` BASE_PATH references"
        )


@pytest.mark.parametrize(
    ("title", "route_path"),
    list(ROUTES.items()),
    ids=list(ROUTES.keys()),
)
def test_f12_all_4_routes_http_200_zero_errors_and_zero_external_requests(
    title: str,
    route_path: str,
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Each of the 4 routes loads with HTTP 200, visible `<main>` & `<h1>`, and zero errors/external requests."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, f"{dashboard_server.origin}{route_path}")
    h1_text = " ".join(page.locator("h1").first.inner_text().split())
    assert h1_text == title, f"Route {route_path} expected <h1>={title!r}, got {h1_text!r}"
    telemetry.assert_clean()


def test_f12_brand_aire_bolivia_outside_nav_and_4_nav_links(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Brand `'Aire Bolivia'` sits in `<header>` outside `<nav>`, and `<nav>` lists the 4 routes with `aria-current`."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    for expected_title, route_path in ROUTES.items():
        goto_and_wait(page, f"{dashboard_server.origin}{route_path}")
        brand_links = page.locator("header a", has_text="Aire Bolivia")
        assert brand_links.count() >= 1, f"Brand 'Aire Bolivia' not found in <header> on {route_path}"
        brand = brand_links.first
        assert brand.is_visible(), f"Brand 'Aire Bolivia' not visible on {route_path}"
        outside_nav = brand.evaluate("el => !el.closest('nav')")
        assert outside_nav is True, f"Brand 'Aire Bolivia' must sit OUTSIDE <nav> on {route_path}"

        nav_items = page.evaluate(
            """() => Array.from(document.querySelectorAll('header nav a')).filter(a => {
                const style = window.getComputedStyle(a);
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
                    return false;
                }
                const rect = a.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            }).map(a => ({
                text: (a.innerText || a.textContent || '').trim(),
                href: a.getAttribute('href') || '',
                current: a.getAttribute('aria-current') || '',
            }))"""
        )
        nav_texts = [item["text"] for item in nav_items]
        assert nav_texts == ["Resumen", "Territorio", "Estaciones", "Datos"], (
            f"Expected exact 4 visible single-word nav links on {route_path}, got {nav_texts}"
        )
        active = [item["text"] for item in nav_items if item["current"] == "page"]
        assert active == [expected_title], (
            f"Expected aria-current='page' on {expected_title!r} for {route_path}, got {active}"
        )
    telemetry.assert_clean()


def test_f12_editorial_tokens_matte_6_level_ica_palette_and_no_shadows_or_neons(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Editorial visual system enforces `#FAFAF8` paper, zero shadows, `tabular-nums`, 6 matte ICA hexes, zero neons."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for(""), wait_for_svg=True)

    style_audit = page.evaluate(
        """() => {
            const bodyStyle = window.getComputedStyle(document.body);
            const mainStyle = window.getComputedStyle(document.querySelector('main'));
            const shadows = [];
            for (const el of document.querySelectorAll('body, main, main section, main article')) {
                const bs = window.getComputedStyle(el).boxShadow;
                if (bs && bs !== 'none') shadows.push({ tag: el.tagName, boxShadow: bs });
            }
            const cssTexts = [];
            for (const sheet of Array.from(document.styleSheets)) {
                try {
                    for (const rule of Array.from(sheet.cssRules || [])) {
                        cssTexts.push(rule.cssText);
                    }
                } catch (e) {}
            }
            const svgAttrs = [];
            const svgComputed = [];
            for (const node of document.querySelectorAll(
                'svg path, svg rect, svg circle, svg line, svg polygon, svg polyline, svg [fill], svg [stroke]'
            )) {
                const f = node.getAttribute('fill');
                const s = node.getAttribute('stroke');
                if (f) svgAttrs.push(f.toLowerCase());
                if (s) svgAttrs.push(s.toLowerCase());
                const cs = window.getComputedStyle(node);
                if (cs.fill && cs.fill !== 'none') svgComputed.push(cs.fill.toLowerCase());
                if (cs.stroke && cs.stroke !== 'none') svgComputed.push(cs.stroke.toLowerCase());
            }
            const tabularOk =
                (bodyStyle.fontVariantNumeric || '').includes('tabular-nums') ||
                cssTexts.join('\\n').includes('tabular-nums');
            return {
                bodyBg: bodyStyle.backgroundColor,
                mainShadow: mainStyle.boxShadow,
                shadows,
                cssBlob: cssTexts.join('\\n').toLowerCase(),
                svgAttrs,
                svgComputed,
                tabularOk,
            };
        }"""
    )

    assert style_audit["bodyBg"] == "rgb(250, 250, 248)", (
        f"Expected warm paper #FAFAF8 (rgb(250, 250, 248)) body background, got {style_audit['bodyBg']!r}"
    )
    assert not style_audit["shadows"], (
        f"Editorial design forbids drop shadows on layout/card containers: {style_audit['shadows'][:5]}"
    )
    assert style_audit["tabularOk"] is True, "Expected `tabular-nums` typography in editorial CSS"

    css_blob = style_audit["cssBlob"]
    for level, hex_color in ICA_MATTE_HEX.items():
        rgb_str = hex_to_rgb_str(hex_color)
        assert hex_color in css_blob or rgb_str in css_blob, (
            f"Matte ICA level {level} color ({hex_color} / {rgb_str}) missing from loaded CSS stylesheets"
        )

    svg_color_pool = set(style_audit["svgAttrs"]) | set(style_audit["svgComputed"])
    for neon in FORBIDDEN_NEON_HEX:
        neon_rgb = hex_to_rgb_str(neon)
        assert neon not in css_blob and neon_rgb not in css_blob, (
            f"Forbidden legacy neon color {neon} ({neon_rgb}) found in CSS"
        )
        assert neon not in svg_color_pool and neon_rgb not in svg_color_pool, (
            f"Forbidden legacy neon color {neon} ({neon_rgb}) found in SVG attributes/computed styles"
        )
    telemetry.assert_clean()


def test_f12_self_hosted_fonts_zero_google_fonts_cdn(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`Source Serif 4` and `Inter` are self-hosted locally with zero Google Fonts CDN references."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for(""))

    font_audit = page.evaluate(
        """() => {
            const html = document.documentElement.outerHTML.toLowerCase();
            const families = new Set();
            const fontFaceCss = [];
            for (const f of document.fonts) {
                families.add((f.family || '').replace(/['"]/g, '').toLowerCase());
            }
            for (const sheet of Array.from(document.styleSheets)) {
                try {
                    for (const rule of Array.from(sheet.cssRules || [])) {
                        const txt = rule.cssText.toLowerCase();
                        if (txt.includes('@font-face')) fontFaceCss.push(txt);
                    }
                } catch (e) {}
            }
            return {
                hasGoogleFontsHtml: html.includes('fonts.googleapis.com') || html.includes('fonts.gstatic.com'),
                hasGoogleFontsCss: fontFaceCss.some(t => t.includes('fonts.googleapis.com') || t.includes('fonts.gstatic.com')),
                families: Array.from(families),
                fontFaceBlob: fontFaceCss.join('\\n'),
            };
        }"""
    )

    assert not font_audit["hasGoogleFontsHtml"], "HTML references external Google Fonts CDN"
    assert not font_audit["hasGoogleFontsCss"], "CSS @font-face references external Google Fonts CDN"
    combined_fonts = " ".join(font_audit["families"]) + " " + font_audit["fontFaceBlob"]
    assert "source serif 4" in combined_fonts, (
        f"Self-hosted 'Source Serif 4' font not declared/loaded; found {font_audit['families']}"
    )
    assert "inter" in combined_fonts, (
        f"Self-hosted 'Inter' font not declared/loaded; found {font_audit['families']}"
    )
    telemetry.assert_clean()


@pytest.mark.parametrize(
    ("title", "route_path"),
    list(ROUTES.items()),
    ids=list(ROUTES.keys()),
)
@pytest.mark.parametrize(
    ("vp_name", "viewport"),
    list(VIEWPORTS.items()),
    ids=list(VIEWPORTS.keys()),
)
def test_f12_zero_horizontal_overflow_desktop_and_mobile(
    title: str,
    route_path: str,
    vp_name: str,
    viewport: dict[str, int],
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Zero horizontal overflow across all 4 routes on both 1440x900 desktop and 390x844 mobile."""
    page, telemetry = open_tracked_page(viewport=viewport)
    goto_and_wait(page, f"{dashboard_server.origin}{route_path}")
    ov = measure_horizontal_overflow(page)
    assert ov["docScrollWidth"] <= ov["docClientWidth"] + 1, (
        f"Horizontal overflow on {title} ({route_path}) at {vp_name} ({viewport}): {ov}"
    )
    telemetry.assert_clean()


# ===========================================================================
# Feature F13 — 4 Single-Word Domain Pages, Offline Bolivia SVG Map & Copy Guardrails — 6 Tests
# ===========================================================================


def test_f13_single_word_spanish_regex_on_all_routes_tabs_and_dialog(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Every visible `header nav a`, `h1`, `h2`, `h3`, `[role='tab']` matches single-word Spanish regex."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    all_violations: list[dict[str, str]] = []

    for title, route_path in ROUTES.items():
        goto_and_wait(page, f"{dashboard_server.origin}{route_path}")
        for v in collect_single_word_violations(page):
            all_violations.append({"route": title, "state": "initial", **v})

        tabs = page.locator('[role="tab"]')
        for idx in range(tabs.count()):
            tab = tabs.nth(idx)
            if tab.is_visible():
                tab.click()
                for v in collect_single_word_violations(page):
                    all_violations.append({"route": title, "state": f"tab[{idx}]", **v})

    # Also verify headings inside open search <dialog>
    goto_and_wait(page, dashboard_server.url_for(""))
    open_search_dialog(page)
    for v in collect_single_word_violations(page):
        all_violations.append({"route": "Resumen", "state": "search_dialog", **v})

    assert not all_violations, (
        f"Single-word Spanish regex ({SINGLE_WORD_ES_RE.pattern}) violations found:\n"
        + json.dumps(all_violations, indent=2, ensure_ascii=False)
    )
    telemetry.assert_clean()


def test_f13_zero_forbidden_jargon_in_innertext_all_routes(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Zero forbidden ODKN/internal/code jargon on all 4 routes (while `CSV` & `Parquet` are allowed on `/datos/`)."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    all_violations: list[dict[str, str]] = []

    for title, route_path in ROUTES.items():
        goto_and_wait(page, f"{dashboard_server.origin}{route_path}")
        for v in collect_forbidden_jargon_violations(page):
            all_violations.append({"route": title, **v})

        tabs = page.locator('[role="tab"]')
        for idx in range(tabs.count()):
            tab = tabs.nth(idx)
            if tab.is_visible():
                tab.click()
                for v in collect_forbidden_jargon_violations(page):
                    all_violations.append({"route": f"{title}:tab[{idx}]", **v})

        if title == "Datos":
            body_text = page.evaluate("() => document.body.innerText")
            assert "CSV" in body_text and "Parquet" in body_text, (
                "Expected 'CSV' and 'Parquet' download labels to be visible on /datos/"
            )

    assert not all_violations, (
        "Forbidden technical jargon found in visible page innerText:\n"
        + json.dumps(all_violations[:15], indent=2, ensure_ascii=False)
    )
    telemetry.assert_clean()


def test_f13_resumen_offline_bolivia_svg_map_and_visualizations(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/` (`Resumen`) renders an offline Bolivia SVG map (>=9 department paths), zero Leaflet tiles, and charts."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for(""), wait_for_svg=True)

    assert page.locator(".leaflet-container").count() == 0, (
        "Forbidden external Leaflet map container detected on Resumen"
    )
    svg_info = page.evaluate(
        """() => {
            const svgs = Array.from(document.querySelectorAll('main svg')).map(s => {
                const r = s.getBoundingClientRect();
                return {
                    width: r.width,
                    height: r.height,
                    pathCount: s.querySelectorAll('path').length,
                    childCount: s.querySelectorAll('path, rect, circle, line, text').length,
                };
            });
            return svgs;
        }"""
    )
    map_candidates = [
        s for s in svg_info if s["pathCount"] >= 9 and s["width"] > 100 and s["height"] > 100
    ]
    assert map_candidates, (
        f"Expected offline Bolivia SVG map with >=9 department <path> elements and size >100x100; got {svg_info}"
    )
    visible_charts = [s for s in svg_info if s["width"] > 80 and s["height"] > 40 and s["childCount"] >= 3]
    assert len(visible_charts) >= 2, (
        f"Expected Bolivia map + >=1 additional chart SVG on Resumen, found {len(visible_charts)}: {svg_info}"
    )
    telemetry.assert_clean()


def test_f13_territorio_departments_cities_tabs_and_coverage(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/territorio/` covers all 9 Bolivian departments, switches `[role='tab']` cleanly, and renders a table."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("territorio/"))

    body_text = page.evaluate("() => document.body.innerText")
    missing_deptos = [
        name for name in BOLIVIA_DEPARTMENTS.values() if name not in body_text
    ]
    assert not missing_deptos, (
        f"/territorio/ missing Bolivian departments in visible content: {missing_deptos}"
    )

    tabs = page.locator('[role="tab"]')
    assert tabs.count() >= 2, f"Expected >=2 [role='tab'] tabs on /territorio/, found {tabs.count()}"
    for idx in range(tabs.count()):
        tab = tabs.nth(idx)
        tab.click()
        assert tab.get_attribute("aria-selected") == "true", (
            f"Tab #{idx} did not set aria-selected='true' on click"
        )

    assert page.locator("main table thead th").count() >= 2, (
        "Expected semantic <table> with <thead><th> headers on /territorio/"
    )
    telemetry.assert_clean()


def test_f13_estaciones_disambiguated_stations_and_domain_sections(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/estaciones/` exposes >=14 stations including 3 disambiguated La Paz stations and domain sections."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("estaciones/"))

    # Discover station options via find_station_select, combobox/listbox, or station links/buttons
    station_select = find_station_select(page, required=False)
    if station_select is not None:
        station_labels: list[str] = station_select.evaluate(
            "el => Array.from(el.options).map(o => (o.textContent || '').trim()).filter(Boolean)"
        )
    else:
        station_labels = page.evaluate(
            """() => {
                const opts = Array.from(document.querySelectorAll('main [role="option"]'))
                    .map(el => (el.textContent || '').trim()).filter(Boolean);
                if (opts.length >= 10) return opts;
                return Array.from(document.querySelectorAll('main button, main a'))
                    .map(el => (el.textContent || '').trim()).filter(Boolean);
            }"""
        )
    assert len(station_labels) >= 14, (
        f"Expected >=14 selectable stations on /estaciones/, found {len(station_labels)}: {station_labels[:10]}"
    )

    lp_labels = [lbl for lbl in station_labels if "la paz" in lbl.lower() or "garaje" in lbl.lower() or "pinos" in lbl.lower()]
    assert len(set(lp_labels)) >= 3, (
        f"Expected 3 distinct disambiguated La Paz stations in selector, found: {lp_labels}"
    )
    joined_lp = " | ".join(lp_labels).lower()
    assert "garaje" in joined_lp, f"Missing 'Garaje Municipal' among La Paz stations: {lp_labels}"
    assert "pinos" in joined_lp, f"Missing 'Hospital Los Pinos' among La Paz stations: {lp_labels}"

    section_labels: list[str] = page.evaluate(
        """() => Array.from(document.querySelectorAll('main h2, main h3, main [role="tab"]'))
            .map(h => (h.innerText || h.textContent || '').trim())
            .filter(Boolean)"""
    )
    expected_section_roles = [
        ("Serie/Tendencia", re.compile(r"^(?:serie|series|tendencia|evoluci[oó]n)$", re.I)),
        ("Horario/Diurno", re.compile(r"^(?:horario|diurno|ciclo|horas)$", re.I)),
        ("Estacionalidad/Mensual", re.compile(r"^(?:estacionalidad|mensual|meses)$", re.I)),
    ]
    for role_name, pat in expected_section_roles:
        assert any(pat.match(lbl) for lbl in section_labels), (
            f"/estaciones/ missing single-word domain section ({role_name}); found {section_labels}"
        )
    telemetry.assert_clean()


def test_f13_datos_download_links_clean_headers_and_bounded_dom(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/datos/` exposes local `.csv` & `.parquet` downloads, clean Spanish headers, and bounded DOM rows."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("datos/"))

    csv_links = page.locator('main a[href$=".csv"], main a[href*=".csv?"]')
    pq_links = page.locator('main a[href$=".parquet"], main a[href*=".parquet?"]')
    assert csv_links.count() >= 1, "No .csv download link found on /datos/"
    assert pq_links.count() >= 1, "No .parquet download link found on /datos/"

    for loc in (csv_links.first, pq_links.first):
        href = (loc.get_attribute("href") or "").strip()
        assert href, "Download link on /datos/ has empty href"
        if href.startswith("/"):
            assert href.startswith(MOUNT_PREFIX), (
                f"Root-relative download link must start with {MOUNT_PREFIX!r}: {href!r}"
            )
        elif href.startswith(("http://", "https://")):
            assert href.startswith(dashboard_server.base_url), (
                f"Absolute download link must target mounted local origin {dashboard_server.base_url!r}: {href!r}"
            )
        else:
            resolved_href = loc.evaluate("el => el.href")
            assert resolved_href.startswith(dashboard_server.base_url), (
                f"Relative download link {href!r} resolved outside mounted base ({resolved_href!r})"
            )

    headers = page.evaluate(
        """() => Array.from(document.querySelectorAll('main table thead th'))
            .map(th => (th.innerText || th.textContent || '').trim())"""
    )
    assert len(headers) >= 3, f"Expected >=3 visible table headers on /datos/, got {headers}"
    for h in headers:
        assert not FORBIDDEN_VISIBLE_TABLE_HEADERS_RE.search(h), (
            f"Internal/audit/code column header exposed in /datos/ UI table: {h!r}"
        )
        assert not re.search(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b", h), (
            f"Raw snake_case header exposed in /datos/ UI table: {h!r}"
        )

    row_count = page.locator("main table tbody tr").count()
    assert 1 <= row_count <= 500, (
        f"Expected paginated/windowed table DOM (1..500 rows) on /datos/, got {row_count} rows"
    )
    telemetry.assert_clean()


# ===========================================================================
# Feature F14 — GitHub Pages & Pipeline CI Workflows + Subpath Isolation — 5 Tests
# ===========================================================================


def _load_workflow(filename: str) -> tuple[str, dict[str, Any]]:
    wf_path = WORKFLOWS_DIR / filename
    text = check_utf8_no_bom_lf(wf_path)
    parsed = parse_yaml_strict(text, source_label=str(wf_path))
    assert isinstance(parsed, dict), f"{filename} must parse to YAML mapping"
    return text, parsed


def test_f14_deploy_pages_yaml_valid_permissions_and_triggers() -> None:
    """`.github/workflows/deploy-pages.yml` defines Pages permissions, triggers, and concurrency."""
    _, wf = _load_workflow("deploy-pages.yml")
    triggers = wf.get("on") or wf.get(True)
    assert isinstance(triggers, dict), "deploy-pages.yml missing `on:` block"
    assert "workflow_dispatch" in triggers and "push" in triggers, (
        f"deploy-pages.yml must trigger on push + workflow_dispatch; got {list(triggers.keys())}"
    )

    perms = wf.get("permissions", {})
    assert perms.get("pages") == "write", f"deploy-pages.yml requires permissions.pages='write': {perms}"
    assert perms.get("id-token") == "write", f"deploy-pages.yml requires permissions.id-token='write': {perms}"
    assert perms.get("contents") == "read", f"deploy-pages.yml requires permissions.contents='read': {perms}"
    assert "concurrency" in wf, "deploy-pages.yml must define a concurrency group"


def test_f14_deploy_pages_yaml_sync_and_astro_build_steps() -> None:
    """`.github/workflows/deploy-pages.yml` syncs data via `uv` and builds Astro with Node 22 + `BASE_PATH`."""
    raw_text, wf = _load_workflow("deploy-pages.yml")
    jobs = wf.get("jobs", {})
    assert isinstance(jobs, dict) and jobs, "deploy-pages.yml missing jobs"

    uses_list = [
        str(step.get("uses", ""))
        for job in jobs.values()
        if isinstance(job, dict)
        for step in job.get("steps", [])
        if isinstance(step, dict)
    ]
    assert any("actions/configure-pages" in u for u in uses_list), (
        f"deploy-pages.yml missing actions/configure-pages; uses={uses_list}"
    )
    assert any("actions/setup-node" in u for u in uses_list), (
        f"deploy-pages.yml missing actions/setup-node; uses={uses_list}"
    )
    for token in ("sync_dashboard_data.py", "npm ci", "npm run build", "BASE_PATH", "SITE_URL"):
        assert token in raw_text, f"deploy-pages.yml missing required build token {token!r}"
    assert re.search(r"node-version\s*:\s*['\"]?22", raw_text), (
        "deploy-pages.yml must configure Node 22"
    )


def test_f14_deploy_pages_yaml_copies_knowledge_and_creates_nojekyll() -> None:
    """`.github/workflows/deploy-pages.yml` co-hosts `knowledge/`, writes `.nojekyll`, and deploys Pages."""
    raw_text, wf = _load_workflow("deploy-pages.yml")
    jobs = wf.get("jobs", {})
    uses_list = [
        str(step.get("uses", ""))
        for job in jobs.values()
        if isinstance(job, dict)
        for step in job.get("steps", [])
        if isinstance(step, dict)
    ]
    assert any("actions/upload-pages-artifact" in u for u in uses_list), (
        "deploy-pages.yml missing actions/upload-pages-artifact"
    )
    assert any("actions/deploy-pages" in u for u in uses_list), (
        "deploy-pages.yml missing actions/deploy-pages"
    )
    assert "dashboard/dist/knowledge" in raw_text, (
        "deploy-pages.yml must copy `knowledge/` into `dashboard/dist/knowledge`"
    )
    assert ".nojekyll" in raw_text, (
        "deploy-pages.yml must touch `dashboard/dist/.nojekyll` so `.odkn/` is served on GitHub Pages"
    )


def test_f14_pipeline_yaml_valid_self_hosted_and_kaggle_compat() -> None:
    """`.github/workflows/pipeline.yml` remains valid YAML on `self-hosted` with Kaggle compatibility."""
    raw_text, wf = _load_workflow("pipeline.yml")
    jobs = wf.get("jobs", {})
    assert any(
        isinstance(j, dict) and j.get("runs-on") == "self-hosted" for j in jobs.values()
    ), "pipeline.yml must preserve runs-on: self-hosted"
    for required in (
        "merge_datasets.py",
        "upload_kaggle.py",
        "data/consolidated",
        "sociest/calidad-aire-monica",
    ):
        assert required in raw_text, f"pipeline.yml missing {required!r}"


def test_f14_subpath_prefix_isolation_returns_404_outside_mount(
    dashboard_server: MountedSiteServer,
) -> None:
    """Requests outside `/air-quality-lapaz/` return HTTP 404 while mounted routes return HTTP 200."""

    def _status(path: str) -> int:
        req = urllib.request.Request(f"{dashboard_server.origin}{path}", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status
        except urllib.error.HTTPError as err:
            return err.code

    for bad_path in ("/index.html", "/territorio/", "/estaciones/", "/datos/", "/data/summary.json"):
        assert _status(bad_path) == 404, (
            f"Expected HTTP 404 outside mount prefix for {bad_path}, got {_status(bad_path)}"
        )

    for good_path in ROUTES.values():
        assert _status(good_path) == 200, (
            f"Expected HTTP 200 inside mount prefix for {good_path}, got {_status(good_path)}"
        )
