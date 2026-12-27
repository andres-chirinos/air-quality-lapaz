"""Regression tests for the three in-scope air-quality extraction scripts.

Verifies pandas 3.x mixed-precision ISO datetime parsing, dynamic year range
in MONICA SIARH, LF-only CSV hygiene, zero silent drops of null-date rows in
GAMLP La Paz, and Potosí --data-dir / ica50 mapping without hitting external APIs.
"""

from __future__ import annotations

import datetime
import inspect
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import lapaz_air_quality_extract as lp_mod  # noqa: E402
import monica_siarh_extract as monica_mod  # noqa: E402
import potosi_air_quality_extract as potosi_mod  # noqa: E402


def test_lapaz_transform_handles_mixed_iso_precision_and_preserves_null_dates() -> None:
    """GAMLP mixed fractional/whole-second ISO timestamps parse cleanly on pandas 3.x."""
    payload = [
        {
            "id_parametro": 1,
            "valor_medido": 15.2,
            "valor_ica": 42,
            "fecha_hora_registro": "2026-06-25T04:35:00.114000+00:00",
            "fecha_hora_calculo": "2026-06-25T04:35:00+00:00",
            "observaciones": "OK",
        },
        {
            "id_parametro": 1,
            "valor_medido": 18.0,
            "valor_ica": 55,
            "fecha_hora_registro": "2026-06-25T05:00:00+00:00",
            "fecha_hora_calculo": "2026-06-25T05:00:00+00:00",
            "observaciones": "",
        },
        {
            "id_parametro": 1,
            "valor_medido": 20.0,
            "valor_ica": 60,
            "fecha_hora_registro": None,
            "fecha_hora_calculo": "2026-06-25T06:00:00+00:00",
            "observaciones": "fallback",
        },
        {
            "id_parametro": 1,
            "valor_medido": 25.0,
            "valor_ica": 70,
            "fecha_hora_registro": None,
            "fecha_hora_calculo": None,
            "observaciones": "null_date_for_quarantine",
        },
    ]

    df = lp_mod.transform_dataset(payload, {}, "nuevo", add_metadata=False)

    assert len(df) == 4, "Must preserve null-date rows for downstream quarantine (zero silent drops)"
    assert df.loc[0, "fecha_hora_registro"] == "2026-06-25T04:35:00.114000+00:00"
    assert df.loc[1, "fecha_hora_registro"] == "2026-06-25T05:00:00+00:00"
    assert df.loc[2, "fecha_hora_registro"] == "2026-06-25T06:00:00+00:00"
    assert pd.isna(df.loc[3, "fecha_hora_registro"])
    assert (df["lugar_nombre"] == "LA PAZ - GARAJE MUNICIPAL").all()


def test_monica_siarh_uses_dynamic_current_year_not_hardcoded_2026() -> None:
    """MONICA SIARH historical year loop must not stop at a hardcoded 2026 ceiling."""
    source = inspect.getsource(monica_mod.process_historical_endpoints)
    assert "2026 + 1" not in source
    assert "datetime.date.today().year" in source
    assert 'format="mixed"' in source


def test_monica_siarh_process_historical_mixed_dates_and_lf_csv(tmp_path: Path) -> None:
    """MONICA SIARH transforms mixed ISO dates cleanly and writes UTF-8 LF CSV + Parquet."""

    def fake_fetch(url: str, method: str = "GET", retries: int = 5, base_delay: float = 2.0):
        if url.endswith("/municipality/"):
            return {"results": [{"id": 1, "name": "COCHABAMBA", "latitude": -17.446, "longitude": -66.166}]}, {}
        if f"year={datetime.date.today().year}" in url:
            return [{"reading_date": "2026-06-24"}, {"reading_date": "2026-06-25T00:00:00"}], {}
        if "ica_by_day/?date=2026-06-24" in url:
            return [{"name": "COCHABAMBA", "ica": 45.0, "observaciones": "OK"}], {}
        if "ica_by_day/?date=2026-06-25T00:00:00" in url:
            return [{"name": "COCHABAMBA", "ica": 52.0, "observaciones": "OK"}], {}
        return [], {}

    with patch.object(monica_mod, "fetch_data", side_effect=fake_fetch):
        monica_mod.process_historical_endpoints(
            base_filename="monica_api_historical",
            data_dir=str(tmp_path),
            execution_id="",
            output_formats=["csv", "parquet"],
            add_metadata=False,
        )

    csv_path = tmp_path / "monica_api_historical.csv"
    pq_path = tmp_path / "monica_api_historical.parquet"
    assert csv_path.is_file() and pq_path.is_file()
    raw_bytes = csv_path.read_bytes()
    assert b"\r" not in raw_bytes
    df = pd.read_csv(csv_path)
    assert len(df) == 2
    assert sorted(df["fecha_hora_registro"].tolist()) == [
        "2026-06-24T00:00:00",
        "2026-06-25T00:00:00",
    ]


def test_potosi_extract_mixed_dates_ica50_and_lf_csv(tmp_path: Path) -> None:
    """Potosí extractor maps ica50, handles naive + tz-aware ISO dates, and writes LF CSV + Parquet."""
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = [
        {"date": "2014-03-19", "concentration": "94.9", "ica50": "189.8", "zone_id": 3, "simulated_ica": 189.8},
        {"date": "2025-12-18T00:00:00+00:00", "concentration": "31.59", "ica50": "63.18", "zone_id": 3, "simulated_ica": 63.18},
    ]

    with patch.object(potosi_mod.requests, "get", return_value=fake_resp):
        potosi_mod.extract_potosi_data(str(tmp_path), ["csv", "parquet"])

    csv_path = tmp_path / "potosi_api_historical.csv"
    pq_path = tmp_path / "potosi_api_historical.parquet"
    assert csv_path.is_file() and pq_path.is_file()
    assert b"\r" not in csv_path.read_bytes()

    df = pd.read_csv(csv_path)
    assert len(df) == 2
    assert df["valor_ica"].tolist() == [189.8, 63.18]
    assert df["fecha_hora_registro"].tolist() == [
        "2014-03-19T00:00:00+00:00",
        "2025-12-18T00:00:00+00:00",
    ]
    assert (df["lugar_nombre"] == "POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS").all()
