"""Strategie aus einem eingefügten Link öffnen."""

from urllib.parse import quote

import pytest

from seasonator.seasonal_link import parse_link

QUERY = "k=p&n=&p=&w=SXR8&v=1.11.&b=30.4.&a=100&kapital=55.000"


@pytest.mark.parametrize(
    "text",
    [
        f"http://127.0.0.1:8765/saison/strategie?{QUERY}",
        f"https://xyz.ui.nabu.casa/api/hassio_ingress/TOKEN/saison/strategie/?{QUERY}#unten",
        f"  saison/strategie?{QUERY.replace('&', '&amp;')}  ",  # aus HTML kopiert
        f"?{QUERY}",
        QUERY,
    ],
)
def test_accepts_links_from_all_versions(text):
    assert parse_link(text).query == QUERY


def test_drops_hints_and_keeps_name():
    linked = parse_link(f"http://x/saison/strategie?{QUERY}&gespeichert=Mein+Plan"
                        "&uebernommen=SXR8&aus_link=1")  # fmt: skip
    assert linked.query == QUERY and linked.name == "Mein Plan"
    assert parse_link(f"?{QUERY}&vorlage=Winter").name == "Winter"
    assert parse_link(QUERY).name is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("   ", "Bitte einen Link"),
        ("http://x/saison/strategie", "fehlt der Teil nach dem"),
        ("http://x/saison?symbol=SXR8&von=01.11.", "Werte analysieren"),
        ("http://x/journal/trades?w=SXR8", "nicht zu einer Strategie"),
        ("http://x/saison/strategie?kapital=55.000&w=", "keine Positionen"),
    ],
)
def test_explains_unusable_links(text, message):
    with pytest.raises(ValueError, match=message):
        parse_link(text)


def test_open_link_page_flow(client_factory):
    client = client_factory()
    page = client.get("/saison/gespeichert")
    assert "Strategie aus Link öffnen" in page.text
    link = f"http://ha/api/hassio_ingress/T/saison/strategie?{QUERY}&gespeichert=Winter"
    r = client.post(
        "/saison/strategie/aus-link",
        content=f"link={quote(link)}",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "X-Ingress-Path": "/api/hassio_ingress/neu"},
        follow_redirects=False,
    )  # fmt: skip
    assert r.status_code == 303
    target = r.headers["location"]
    assert target.startswith("/api/hassio_ingress/neu/saison/strategie?k=p")
    assert "aus_link=1" in target and "vorlage=Winter" in target
    opened = client.get(target.removeprefix("/api/hassio_ingress/neu"))
    assert "Aus einem Link geöffnet" in opened.text and "noch nicht gespeichert" in opened.text
    assert 'value="Winter"' in opened.text  # Name zum Speichern vorgeschlagen
    # Speichern direkt im Hinweis oben, nicht erst ganz unten auf der Seite
    head = opened.text.split("Aus einem Link geöffnet", 1)[1].split("</div>", 1)[0]
    assert "Strategie speichern</button>" in head and 'name="query"' in head
    saved = client.post(
        "/saison/strategie/speichern",
        content=f"name=Winter&query={quote(QUERY)}",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert "Gespeichert als <strong>Winter</strong>" in saved.text
    again = client.get(f"/saison/strategie?{QUERY}&aus_link=1&vorlage=Winter").text
    assert "gibt es schon" in again
    broken = client.get("/saison/strategie?k=p&w=SXR8&v=99.99.&b=30.4.&a=100&aus_link=1").text
    assert "Speichern geht erst" in broken and "Strategie speichern</button>" not in broken
    bad = client.post(
        "/saison/strategie/aus-link",
        content="link=http%3A%2F%2Fx%2Fsaison%3Fsymbol%3DSXR8",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert bad.status_code == 200 and "Werte analysieren" in bad.text
    assert 'aria-invalid="true"' in bad.text and "saison?symbol=SXR8" in bad.text
