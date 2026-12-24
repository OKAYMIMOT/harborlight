"""Fast static checks for manual QA configuration. Never boot devices in ordinary CI."""
import ast
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def test_mobile_inventory_and_scripts():
    data=json.loads((ROOT/"qa/mobile_devices.json").read_text())
    devices=data["devices"]
    assert len(devices)>=70
    assert len({d["model"] for d in devices})==len(devices)
    assert {"iPhone 11","iPhone 18 Pro Max","Galaxy S20","Galaxy S26 Ultra","iPad Pro 13-inch","Galaxy Tab S11 Ultra"} <= {d["model"] for d in devices}
    for d in devices:
        assert 300<=d["width"]<=1500 and 600<=d["height"]<=1600
        assert 1<=d["dpr"]<=5
        assert d["engine"]==("webkit" if d["family"]=="apple" else "chromium")
        assert d["source"].startswith("https://")
    for script in ("run_mobile_audit.py","native_mobile_audit.py","navigation_browser_regression.py"):
        ast.parse((ROOT/"qa"/script).read_text(),filename=script)
    for name in ("mobile-audit.yml","native-mobile-audit.yml","focused-browser-regression.yml"):
        workflow=(ROOT/".github/workflows"/name).read_text()
        triggers=workflow.split("on:\n",1)[1].split("permissions:",1)[0]
        assert "workflow_dispatch:" in triggers
        assert all(s not in triggers for s in ("pull_request:","push:","schedule:"))
