import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from scout.server import App, make_handler


@pytest.fixture(scope="module")
def base(store):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(store)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        body = r.read().decode()
        return r.status, (json.loads(body) if r.headers.get_content_type() == "application/json" else body)


def test_meta_marks_synthetic(base):
    s, m = get(base + "/api/meta")
    assert s == 200 and m["source"] == "synthetic" and m["our_team"] == "t-c9"
    assert any(t["name"].endswith("(synthetic)") for t in m["teams"])


def test_utility_and_operator_endpoints(base):
    s, u = get(base + "/api/utility?team=t-alpha&map=proving-grounds&cls=placeable&side=defender")
    assert s == 200 and u["zones"] and u["sample"]["rounds"] > 0
    s, o = get(base + "/api/operator?team=t-alpha&map=proving-grounds")
    assert s == 200 and "kills" not in o and o["engagements"]


def test_insights_requires_single_map(base):
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/api/insights?team=t-alpha")
    assert e.value.code == 400


def test_report_and_static(base):
    s, html = get(base + "/report?team=t-alpha&map=proving-grounds")
    assert s == 200 and "SYNTHETIC" in html and "Opponent Alpha" in html
    s, page = get(base + "/")
    assert "Tactical Scout" in page


def test_static_path_traversal_blocked(base):
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/../scout/config.py")
    assert e.value.code == 404


def test_igl_options_and_ask(base):
    s, o = get(base + "/api/igl/options?team=t-alpha&map=proving-grounds")
    assert s == 200 and o["sites"] == ["Site 1", "Site 2"] and o["counts"]["defender"]["rounds"] > 0
    body = json.dumps({"team": "t-alpha", "map": "proving-grounds", "question": "", "side": "defender", "llm": False}).encode()
    req = urllib.request.Request(base + "/api/igl/ask", data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        a = json.loads(r.read())
    assert a["engine"] == "deterministic" and a["answer"].startswith("CALL:") and a["scene"]["utility"]
    bad = urllib.request.Request(base + "/api/igl/ask", data=b"{not json", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(bad, timeout=10)
    assert e.value.code == 400
