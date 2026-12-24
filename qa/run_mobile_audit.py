"""Execute every selected screen profile in both orientations; keep failures and evidence."""
import argparse, json, os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = json.loads((ROOT / "qa/mobile_devices.json").read_text())["devices"]

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--family", choices=["all","apple","samsung"], default="all")
    p.add_argument("--model", default="")
    p.add_argument("--exact", action="store_true")
    p.add_argument("--output", default="test-artifacts/mobile")
    p.add_argument("--list", action="store_true")
    args = p.parse_args()
    chosen = [d for d in INVENTORY if (args.family=="all" or d["family"]==args.family) and (args.model.casefold()==d["model"].casefold() if args.exact else args.model.casefold() in d["model"].casefold())]
    if not chosen:
        p.error("No matching device")
    if args.list:
        print(json.dumps(chosen))
        return 0
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for d in chosen:
        for orientation in ("portrait","landscape"):
            slug = re.sub(r"[^a-zA-Z0-9]+","-",d["model"]).strip("-").lower()
            folder = out / slug / orientation
            folder.mkdir(parents=True,exist_ok=True)
            env = dict(os.environ, HL_BROWSER_ENGINE=d["engine"], HL_BROWSER_PROFILE=json.dumps(d), HL_BROWSER_ORIENTATION=orientation, HL_BROWSER_ARTIFACTS=str(folder))
            with (folder/"runner.log").open("w") as log:
                try:
                    rc = subprocess.run([sys.executable,str(ROOT/"qa/navigation_browser_regression.py")],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=240).returncode
                except subprocess.TimeoutExpired:
                    rc = 124
            result = folder/"result.json"
            record = json.loads(result.read_text()) if result.exists() else {"profile":d,"orientation":orientation,"mode":"browser_emulation","status":"not_completed"}
            record["exit_code"] = rc
            if rc:
                record["status"]="failed" if result.exists() else "not_completed"
            result.write_text(json.dumps(record,indent=2))
            results.append(record)
    (out/"summary.json").write_text(json.dumps(results,indent=2))
    return int(any(x["status"]!="passed" for x in results))

if __name__=="__main__":
    sys.exit(main())
