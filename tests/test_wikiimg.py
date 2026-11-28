"""Wikimedia 许可闸门：CC BY-NC / CC BY-ND 不得因前缀匹配混进成片。"""
from src import wikiimg


def _meta(name):
    return {"LicenseShortName": {"value": name}}


def test_pd_cc0_by_and_by_sa_accepted():
    for name in ("Public domain", "CC0", "CC BY 4.0", "CC BY-SA 3.0", "CC-BY-SA-4.0"):
        assert wikiimg._license_ok(_meta(name)), name


def test_nc_and_nd_rejected():
    for name in ("CC BY-NC 4.0", "CC BY-NC-SA 4.0", "CC BY-ND 2.0",
                 "CC BY-NC-ND 4.0", "cc-by-nc"):
        assert not wikiimg._license_ok(_meta(name)), name


def test_non_cc_license_not_accepted():
    assert not wikiimg._license_ok(_meta("GFDL 1.2 or later"))
    assert not wikiimg._license_ok(_meta(""))
    assert not wikiimg._license_ok({})


def test_rejected_siblings_do_not_consume_family_cap(monkeypatch):
    """同一家族前两张不合格时，第三张合格横图仍要收下。"""
    pages = {}
    specs = [
        ("File:Kursk tank 1943 portrait.jpg", "CC BY-NC 4.0", 800, 1200),
        ("File:Kursk tank 1943 square.jpg", "Public domain", 800, 800),
        ("File:Kursk tank 1943 good.jpg", "CC BY-SA 4.0", 1600, 1000),
    ]
    for i, (title, lic, w, h) in enumerate(specs):
        pages[str(i)] = {
            "title": title,
            "imageinfo": [{
                "url": f"https://upload.wikimedia.org/{i}.jpg",
                "width": w, "height": h,
                "extmetadata": {
                    "LicenseShortName": {"value": lic},
                    "Artist": {"value": "Archive"},
                },
            }],
        }
    monkeypatch.setattr(wikiimg, "_get_with_retry", lambda params: {
        "query": {"pages": pages}})
    out = wikiimg.search_images("Kursk 1943", limit=6)
    assert [item["title"] for item in out] == ["File:Kursk tank 1943 good.jpg"]
