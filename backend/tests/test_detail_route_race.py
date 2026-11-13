import json
import subprocess
from pathlib import Path


SCRIPT = (Path(__file__).parents[1] / "app/web/static/app.js").read_text(encoding="utf-8")


def route_detail_source():
    start = SCRIPT.index("async function routeDetail()")
    depth = 0
    for index in range(SCRIPT.index("{", start), len(SCRIPT)):
        depth += (SCRIPT[index] == "{") - (SCRIPT[index] == "}")
        if depth == 0:
            return SCRIPT[start:index + 1]
    raise AssertionError("routeDetail function is incomplete")


def run_route_case(case):
    harness = r'''
let detailNavigationGeneration = 0;
let uploadSessionId = null;
const elements = new Map();
const byId = (id) => {
  if (!elements.has(id)) elements.set(id, {hidden: false, toggleAttribute() {}});
  return elements.get(id);
};
const document = {querySelectorAll() { return []; }};
const location = {hash: ""};
const requests = new Map();
const rendered = [];
const json = (path) => {
  const code = decodeURIComponent(path.match(/\/api\/candidates\/([^?]+)/)[1]);
  return new Promise((resolve, reject) => requests.set(code, {resolve, reject}));
};
const renderDetail = (item) => rendered.push(item.code);
const loadRulesScreen = async () => {};
'''
    report = r'''
process.stdout.write(JSON.stringify({rendered, hash: location.hash}));
'''
    result = subprocess.run(
        ["node", "-e", harness + route_detail_source() + case + report],
        text=True, capture_output=True, check=True,
    )
    return json.loads(result.stdout)


def test_stale_success_cannot_replace_newest_candidate():
    result = run_route_case(r'''
location.hash = "#candidate/A";
const routeA = routeDetail();
location.hash = "#candidate/B";
const routeB = routeDetail();
requests.get("B").resolve({code: "B"});
await routeB;
requests.get("A").resolve({code: "A"});
await routeA;
''')
    assert result == {"rendered": ["B"], "hash": "#candidate/B"}


def test_stale_failure_does_not_clear_newest_candidate():
    result = run_route_case(r'''
location.hash = "#candidate/A";
const routeA = routeDetail();
location.hash = "#candidate/B";
const routeB = routeDetail();
requests.get("B").resolve({code: "B"});
await routeB;
requests.get("A").reject(new Error("delayed failure"));
await routeA;
''')
    assert result == {"rendered": ["B"], "hash": "#candidate/B"}


def test_current_success_renders_requested_candidate():
    result = run_route_case(r'''
location.hash = "#candidate/A%20one";
const route = routeDetail();
requests.get("A one").resolve({code: "A one"});
await route;
''')
    assert result == {"rendered": ["A one"], "hash": "#candidate/A%20one"}


def test_leaving_detail_route_invalidates_pending_success():
    result = run_route_case(r'''
location.hash = "#candidate/A";
const routeA = routeDetail();
location.hash = "";
await routeDetail();
requests.get("A").resolve({code: "A"});
await routeA;
''')
    assert result == {"rendered": [], "hash": ""}
