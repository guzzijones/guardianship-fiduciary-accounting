"""The last mile: rendering a filed report, and checking the artifacts.

``App.render`` writes the workbook and the document and then verifies them against
the snapshot they came from. These need the ``render-python`` extra, so they skip
without it.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from guardianship_fiduciary_accounting.app import App
from guardianship_fiduciary_accounting.render import OutputExistsError
from guardianship_fiduciary_accounting.verify import check_render

pytest.importorskip("docx")
pytest.importorskip("odf")

CASE = dict(case_number="C-00-FM-00-000000", court="Example County, MD",
            subject_name="Jordan Example", filer_name="Alex Example")


def _period(app) -> str:
    period = app.add_period(**CASE, start_date=date(2026, 1, 1),
                            end_date=date(2026, 12, 31))
    app.add_asset_value(period.id, category="Cash — x0101",
                        beginning=Decimal(0), ending=Decimal(0))
    # these tests are about rendering, not about Part II; a report is filable only
    # once the section is answered.
    app.confirm_no_liabilities(period.id)
    return period.id


def test_render_writes_both_artifacts_and_checks_them(any_store, tmp_path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        snapshot = app.report(period_id)
        outcome = app.render(period_id, out_dir=tmp_path / "out")

        assert outcome.ok, outcome.failures
        assert outcome.snapshot.id == snapshot.id
        assert outcome.result.backend == "python"
        assert outcome.result.workbook.exists()
        assert outcome.result.document.exists()
        assert {check.name for check in outcome.checks} == {
            "the workbook carries every figure unchanged",
            "the document carries every figure unchanged"}

        with app.backend.unit_of_work() as uow:
            entries = [entry for entry in uow.audit.list()
                       if entry.action == "render"]
        assert entries and entries[-1].detail["ok"] is True


def test_the_document_header_comes_from_the_period(any_store, tmp_path) -> None:
    from docx import Document

    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        app.report(period_id)
        outcome = app.render(period_id, out_dir=tmp_path)

    text = "\n".join(p.text for p in Document(str(outcome.result.document)).paragraphs)
    assert CASE["case_number"] in text
    assert CASE["filer_name"] in text


def test_an_extra_field_can_be_added_or_overridden(any_store, tmp_path) -> None:
    from docx import Document

    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        app.report(period_id)
        outcome = app.render(period_id, out_dir=tmp_path,
                             identity={"FILER": "Someone Else",
                                       "NOTE": "amended"})

    text = "\n".join(p.text for p in Document(str(outcome.result.document)).paragraphs)
    assert "Someone Else" in text and CASE["filer_name"] not in text
    assert "amended" in text


def test_a_case_can_name_the_files_it_writes(any_store, tmp_path) -> None:
    """The name is a base name: ``<name>.ods`` and ``<name>.docx``, not ``all_data``."""
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        app.set_out_name(period_id, "guardianship2026.ods")   # a stray suffix is dropped
        app.report(period_id)
        outcome = app.render(period_id, out_dir=tmp_path)

        assert outcome.result.workbook.name == "guardianship2026.ods"
        assert outcome.result.document.name == "guardianship2026.docx"
        assert outcome.ok


def test_the_name_must_be_a_bare_name_not_a_path(any_store) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        with pytest.raises(ValueError) as excinfo:
            app.set_out_name(period_id, "reports/thing")
        assert "bare name" in str(excinfo.value)
        assert app.out_name_for(period_id) is None            # nothing was stored


def test_a_render_refuses_to_replace_a_file_it_did_not_write(any_store,
                                                              tmp_path) -> None:
    """The 2026 reference workbook was lost exactly this way; now it is refused."""
    provider, settings = any_store
    out = tmp_path / "out"
    out.mkdir()
    mine = out / "report.docx"
    mine.write_text("a file the case did not write", encoding="utf-8")

    with App(settings) as app:
        period_id = _period(app)
        app.report(period_id)
        with pytest.raises(OutputExistsError) as excinfo:
            app.render(period_id, out_dir=out)
        assert excinfo.value.path == mine
        # a refusal writes nothing: the file is exactly as it was
        assert mine.read_text(encoding="utf-8") == "a file the case did not write"

        # told to, it replaces it (the document is a real .docx now, so compare bytes)
        app.render(period_id, out_dir=out, overwrite=True)
        assert mine.read_bytes() != b"a file the case did not write"


def test_rendering_needs_a_filed_report(any_store, tmp_path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        with pytest.raises(ValueError) as excinfo:
            app.render(period_id, out_dir=tmp_path)
        assert "no report is filed" in str(excinfo.value)


def test_an_unknown_backend_is_rejected(any_store, tmp_path) -> None:
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        app.report(period_id)
        with pytest.raises(ValueError) as excinfo:
            app.render(period_id, out_dir=tmp_path, backend="uno")
        assert "unknown render backend" in str(excinfo.value)


def test_the_check_catches_an_artifact_that_no_longer_matches(any_store,
                                                              tmp_path) -> None:
    """Artifacts rendered from one filing are caught against a later one."""
    provider, settings = any_store
    with App(settings) as app:
        period_id = _period(app)
        app.report(period_id)
        earlier = app.render(period_id, out_dir=tmp_path / "earlier")

        # a later filing, with a different Part I value
        app.add_asset_value(period_id, category="Cash — x0202",
                            beginning=Decimal(0), ending=Decimal("100.00"))
        later = app.report(period_id)

    checks = check_render(later, earlier.result)
    assert not all(check.ok for check in checks)
    details = " ".join(check.detail for check in checks if not check.ok)
    assert "missing" in details and "part_i.l1" in details
