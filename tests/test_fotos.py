"""Wikimedia-Fotos fuer die Detail-Karten (0.54.0, #31): nur gueltige Namen, nur Wikimedia-Hosts, nur Bilder."""
import httpx
import pytest

import fotos


@pytest.fixture(autouse=True)
def leer(monkeypatch):
    monkeypatch.setattr(fotos, "_cache", {})
    monkeypatch.setattr(fotos, "_hits", {})
    monkeypatch.setattr(fotos, "_credits", {n: {"author": "A", "license": "CC0", "license_url": ""} for n in ("A_b.jpg", "x.jpg", "y.jpg", "z.jpg")})


def _client(responses):
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return responses[str(req.url).split("?")[0]](req)
    real = httpx.Client

    def make(**kw):
        kw.pop("follow_redirects", None)
        return real(transport=httpx.MockTransport(handler), follow_redirects=False, **kw)
    return make, seen


def test_namen_pruefen():
    assert fotos.valid("Aire_de_Castellane.jpg") and fotos.valid("Burg Eltz.JPEG")
    for bad in ("../etc/passwd.jpg", "a/b.jpg", "x.svg", "x.html", "", "a#b.jpg"):
        assert not fotos.valid(bad), bad
    with pytest.raises(ValueError):
        fotos.commons("x.svg", "u")


def test_holt_vorschau_ueber_umleitung(monkeypatch):
    up = "https://upload.wikimedia.org/thumb/a.jpg"
    make, seen = _client({
        "https://commons.wikimedia.org/wiki/Special:FilePath/A_b.jpg": lambda r: httpx.Response(302, headers={"location": up}),
        up: lambda r: httpx.Response(200, content=b"\xff\xd8bild", headers={"content-type": "image/jpeg"}),
    })
    monkeypatch.setattr(fotos.httpx, "Client", make)
    assert fotos.commons("A b.jpg", "u") == (b"\xff\xd8bild", "image/jpeg")
    assert fotos.commons("A_b.jpg", "u") == (b"\xff\xd8bild", "image/jpeg")   # aus dem Speicher
    assert len(seen) == 2


def test_fremder_host_und_kein_bild(monkeypatch):
    make, _ = _client({
        "https://commons.wikimedia.org/wiki/Special:FilePath/x.jpg": lambda r: httpx.Response(302, headers={"location": "https://boese.example/x.jpg"}),
        "https://commons.wikimedia.org/wiki/Special:FilePath/y.jpg": lambda r: httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
    })
    monkeypatch.setattr(fotos.httpx, "Client", make)
    assert fotos.commons("x.jpg", "u") is None
    assert fotos.commons("y.jpg", "u") is None


def test_bremse(monkeypatch):
    monkeypatch.setattr(fotos, "PER_MIN", 2)
    make, _ = _client({"https://commons.wikimedia.org/wiki/Special:FilePath/z.jpg": lambda r: httpx.Response(404)})
    monkeypatch.setattr(fotos.httpx, "Client", make)
    fotos.commons("z.jpg", "u")
    fotos.commons("z.jpg", "u")
    with pytest.raises(fotos.TooMany):
        fotos.commons("z.jpg", "u")


def _angaben(**felder):
    return {k: {"value": v} for k, v in felder.items()}


CC = {"LicenseShortName": "CC BY-SA 4.0", "LicenseUrl": "https://creativecommons.org/licenses/by-sa/4.0"}


def test_nennung_aus_commons_angaben():
    assert fotos._nennung(_angaben(Artist='<p><a href="//x">Eva &amp; Tom</a>\n</p>', **CC)) == {
        "author": "Eva & Tom", "license": "CC BY-SA 4.0", "license_url": CC["LicenseUrl"]}
    assert fotos._nennung(_angaben(Artist="Eva", Attribution="© Eva / Verein", **CC))["author"] == "© Eva / Verein"     # Wunsch des Urhebers geht vor
    assert fotos._nennung(_angaben(LicenseShortName="Public domain"))["author"] == ""
    assert fotos._nennung(_angaben(**CC)) is None                                            # CC ohne Urheber: nicht zeigen
    assert fotos._nennung(_angaben(Artist="Eva", LicenseShortName="CC BY 4.0")) is None      # ohne Lizenz-Link: nicht zeigen
    assert fotos._nennung(_angaben(Artist="Eva", LicenseShortName="CC BY 4.0", LicenseUrl="javascript:alert(1)")) is None
    assert fotos._nennung({}) is None


def test_ohne_nennung_kein_foto(monkeypatch):
    make, seen = _client({"https://commons.wikimedia.org/w/api.php": lambda r: httpx.Response(
        200, json={"query": {"pages": [{"title": "File:q.jpg", "imageinfo": [{"extmetadata": _angaben(**CC)}]}]}})})
    monkeypatch.setattr(fotos.httpx, "Client", make)
    assert fotos.credit("q.jpg", "u") is None and fotos.commons("q.jpg", "u") is None
    assert len(seen) == 1 and "Special:FilePath" not in seen[0]      # gemerkt, Bild gar nicht erst geholt


def test_stoerung_wird_nicht_gemerkt(monkeypatch):
    make, _ = _client({"https://commons.wikimedia.org/w/api.php": lambda r: httpx.Response(503)})
    monkeypatch.setattr(fotos.httpx, "Client", make)
    assert fotos.credit("q.jpg", "u") is None and "q.jpg" not in fotos._credits
