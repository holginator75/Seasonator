import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from seasonator import start

BLOCKED = ImportError(
    "DLL load failed while importing _collections_cy: Eine Anwendungssteuerungsrichtlinie hat "
    "diese Datei blockiert."
)


def test_strip_only_compiled_modules_with_python_fallback(tmp_path):
    pkg = tmp_path / "sqlalchemy" / "util"
    pkg.mkdir(parents=True)
    (pkg / "_collections_cy.py").write_text("x = 1")
    (pkg / "_collections_cy.cp312-win_amd64.pyd").write_bytes(b"MZ")
    (pkg / "_ohne_fallback_cy.cp312-win_amd64.pyd").write_bytes(b"MZ")
    removed = start.strip_sqlalchemy_extensions(tmp_path / "sqlalchemy")
    assert [p.name for p in removed] == ["_collections_cy.cp312-win_amd64.pyd"]
    assert (pkg / "_ohne_fallback_cy.cp312-win_amd64.pyd").exists()
    assert (pkg / "_collections_cy.py").exists()


def test_blocked_detection_and_message():
    assert start.is_blocked(BLOCKED)
    assert not start.is_blocked(ImportError("No module named 'pandas'"))
    assert start.blocked_file(BLOCKED) == "_collections_cy"
    text = start.message("sqlalchemy", "_collections_cy")
    assert "Smart App Control" in text and "_collections_cy" in text and "NICHT" in text


def test_check_native_reports_blocked_library(monkeypatch):
    def fake_import(name):
        if name == "pyarrow":
            raise BLOCKED
        return None

    monkeypatch.setattr(start.importlib, "import_module", fake_import)
    assert "Bibliothek: pyarrow" in start.check_native()
    monkeypatch.setattr(start.importlib, "import_module", lambda name: None)
    assert start.check_native() is None


def test_check_native_reraises_other_import_errors(monkeypatch):
    def fake_import(name):
        raise ImportError("No module named 'pandas'")

    monkeypatch.setattr(start.importlib, "import_module", fake_import)
    with pytest.raises(ImportError):
        start.check_native()


def test_sqlalchemy_works_without_compiled_extensions(tmp_path):
    """Kopie von SQLAlchemy ohne .pyd: reine Python-Fassung, Datenbank funktioniert."""
    import sqlalchemy

    source = Path(sqlalchemy.__file__).parent
    copy = tmp_path / "site" / "sqlalchemy"
    shutil.copytree(source, copy, ignore=shutil.ignore_patterns("__pycache__"))
    start.strip_sqlalchemy_extensions(copy)
    assert not list(copy.rglob("*.pyd"))
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "import sqlalchemy as sa;"
        "assert sa.__file__.startswith(sys.argv[1]), sa.__file__;"
        "from sqlalchemy.util._has_cython import HAS_CYEXTENSION; assert not HAS_CYEXTENSION;"
        "e = sa.create_engine('sqlite://');"
        "m = sa.MetaData(); t = sa.Table('t', m, sa.Column('id', sa.Integer, primary_key=True),"
        " sa.Column('name', sa.String)); m.create_all(e);"
        "c = e.connect(); c.execute(t.insert(), [{'name': 'a'}, {'name': 'b'}]);"
        "print(c.execute(sa.select(t.c.name).order_by(t.c.id)).scalars().all())"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "site")],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    assert out.stdout.strip() == "['a', 'b']"
