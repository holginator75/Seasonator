"""Start im Add-on: Diagnose, Optionen aus /data/options.json, Web-Oberfläche auf Port 8099.

Die Diagnose lädt jede Bibliothek mit kompiliertem Code einzeln in einem eigenen Prozess. Ein
Absturz mit „Illegal Instruction“ (Exit-Code 132, Signal SIGILL) heißt: Die Bibliothek nutzt
Prozessorbefehle, die die CPU nicht kennt (z. B. AVX auf älteren Celeron/Atom).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

NATIVE_MODULES = (
    "numpy", "pandas", "pyarrow", "sqlalchemy", "pydantic_core",
    "seasonator.app",  # zuletzt: die ganze App
)  # fmt: skip
APP = Path("/app")


def log(message: str) -> None:
    print(f"[seasonator] {message}", flush=True)


def check_imports() -> bool:
    ok = True
    for module in NATIVE_MODULES:
        result = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True)
        if result.returncode == 0:
            continue
        ok = False
        if result.returncode in (-4, 132):
            log(f"Import {module}: ABSTURZ (Illegal Instruction) – Prozessorbefehle fehlen")
        else:
            err = result.stderr.decode(errors="replace").strip().splitlines()[-1:]
            log(f"Import {module}: Fehler {result.returncode} {' '.join(err)}")
    return ok


if not check_imports():
    log("Start abgebrochen – Diagnose oben an den Entwickler schicken.")
    sys.exit(1)

options_file = Path("/data/options.json")
options = json.loads(options_file.read_text()) if options_file.exists() else {}
os.environ["LOG_LEVEL"] = str(options.get("log_level", "info")).upper()
version_file = APP / "VERSION"
if version_file.is_file():
    os.environ["SEASONATOR_VERSION"] = version_file.read_text().strip()

log("Starte Web-Oberfläche auf Port 8099")
# Ingress leitet auf diesen Port weiter; Zugriff nur über Home Assistant.
os.execvp(
    "python",
    ["python", "-m", "seasonator", "--daten", "/data", "--host", "0.0.0.0", "--port", "8099",
     "--vorbelegung", str(APP / "vorbelegung.json")],
)  # fmt: skip
