"""Start des weitergegebenen Pakets mit Vorbereitung für Windows Smart App Control.

Smart App Control blockiert unsignierte kompilierte Bibliotheken (`.pyd`), die Microsoft nicht als
vertrauenswürdig kennt – zuerst aufgefallen bei den Cython-Beschleunigern von SQLAlchemy 2.1
(`_collections_cy…pyd`, Meldung „Eine Anwendungssteuerungsrichtlinie hat diese Datei blockiert“).

Darum vor dem eigentlichen Start (`app.main`):
1. Die beschleunigten SQLAlchemy-Module entfernen. SQLAlchemy bringt dieselben Module als reines
   Python mit (`*_cy.py`) und nimmt diese, wenn die `.pyd` fehlen – für die kleine Datenbank von
   Seasonator ohne spürbaren Unterschied.
2. Die übrigen kompilierten Bibliotheken einzeln laden. Blockiert Windows eine davon, gibt es eine
   verständliche Meldung mit dem Dateinamen statt eines Tracebacks.

Nur für die Startskripte des Pakets (`scripts/build.py`): `python -m seasonator.start`. In der
Entwicklung `python -m seasonator` nehmen – das lässt die installierten Bibliotheken unverändert.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import sys
from pathlib import Path

# Bibliotheken mit kompiliertem Code, die das Programm braucht (Reihenfolge = Ladereihenfolge)
NATIVE = ("numpy", "pandas", "pyarrow", "pydantic_core", "sqlalchemy")
BLOCKED_EXIT = 3  # Rückgabewert für die Startskripte: Bibliothek blockiert
BLOCK_MARKERS = ("Anwendungssteuerungsrichtlinie", "Application Control policy", "4551")


def strip_sqlalchemy_extensions(root: Path | None = None) -> list[Path]:
    """Kompilierte SQLAlchemy-Beschleuniger (`*_cy.*.pyd`) löschen, wenn es die reine
    Python-Fassung daneben gibt. Liefert die gelöschten Dateien."""
    if root is None:
        spec = importlib.util.find_spec("sqlalchemy")
        if spec is None or not spec.submodule_search_locations:
            return []
        root = Path(next(iter(spec.submodule_search_locations)))
    removed = []
    for pyd in root.rglob("*_cy.*.pyd"):
        fallback = pyd.with_name(pyd.name.split(".", 1)[0] + ".py")
        if not fallback.exists():
            continue
        try:
            pyd.unlink()
            removed.append(pyd)
        except OSError:
            pass  # z. B. gerade in Benutzung: dann bleibt es bei der kompilierten Fassung
    return removed


def is_blocked(exc: BaseException) -> bool:
    """Wurde eine Bibliothek von Windows (Smart App Control / App Control) blockiert?"""
    return any(m in str(exc) for m in BLOCK_MARKERS)


def blocked_file(exc: BaseException) -> str:
    """Name des blockierten Moduls aus der Fehlermeldung („… while importing _x: …“)."""
    match = re.search(r"while importing (\S+?):", str(exc))
    return match.group(1) if match else str(exc).split(":")[0]


def check_native() -> str | None:
    """Kompilierte Bibliotheken laden; Meldung, falls Windows eine blockiert, sonst None."""
    for name in NATIVE:
        try:
            importlib.import_module(name)
        except ImportError as exc:
            if not is_blocked(exc):
                raise
            return message(name, blocked_file(exc))
    return None


def message(library: str, module: str) -> str:
    return (
        "\nWindows hat eine Programmbibliothek blockiert (Smart App Control).\n"
        f"Bibliothek: {library}, Datei: {module}\n\n"
        "Das liegt nicht an einer Einstellung von dir: Smart App Control lässt nur Dateien zu,\n"
        "die Microsoft kennt oder die digital signiert sind. Bitte diese Meldung (oder ein Foto)\n"
        "an den Absender des Programms schicken – er kann das mit einer neuen Version beheben.\n"
        "Smart App Control bitte NICHT ausschalten.\n"
    )


def main(argv: list[str] | None = None) -> None:
    strip_sqlalchemy_extensions()
    problem = check_native()
    if problem:
        print(problem, file=sys.stderr)
        sys.exit(BLOCKED_EXIT)
    from seasonator import app

    app.main(argv)


if __name__ == "__main__":
    main()
