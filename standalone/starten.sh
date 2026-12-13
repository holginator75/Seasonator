#!/bin/sh
# Seasonator starten (macOS und Linux). Unter macOS als „Seasonator starten.command“
# per Doppelklick, unter Linux im Terminal: sh starten.sh
cd "$(dirname "$0")" || exit 1

fail() {
  echo
  echo "$1"
  echo "Weiter mit der Eingabetaste."
  read -r _
  exit 1
}

PY=$(command -v python3 || command -v python)
[ -n "$PY" ] || fail "Python 3.11 oder neuer fehlt. Bitte von https://www.python.org/downloads/ installieren."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || fail "Python ist zu alt ($("$PY" --version)). Bitte Python 3.11 oder neuer installieren."

if [ ! -x .venv/bin/python ]; then
  echo "Erster Start: Programmbibliotheken werden eingerichtet. Das dauert ein paar Minuten ..."
  "$PY" -m venv .venv || fail "Virtuelle Umgebung konnte nicht angelegt werden (Meldung oben)."
fi
if ! cmp -s app/requirements.txt .venv/requirements.txt; then
  echo "Programmbibliotheken werden installiert ..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -r app/requirements.txt \
    || fail "Installation fehlgeschlagen. Internetverbindung prüfen und erneut starten."
  cp app/requirements.txt .venv/requirements.txt
fi

PYTHONPATH="$PWD/app" exec .venv/bin/python -m seasonator.start
