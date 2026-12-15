# Seasonator als Home-Assistant-Add-on. Bauen übernimmt Home Assistant auf dem Gerät;
# der Ordner enthält dafür eine Kopie von src/ und pyproject.toml (scripts/build_addon.py).
ARG BUILD_FROM
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    TZ=Europe/Berlin

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

# Version und Vorbelegung (Merkliste, Strategien für eine neue Datenbank) legt
# scripts/build_addon.py bei; die Vorbelegung liegt nur lokal, nie im Repository.
COPY VERSION vorbelegung.json ./

COPY run.py /run.py
CMD ["python", "/run.py"]
