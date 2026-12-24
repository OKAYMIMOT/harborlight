"""Read-only UI audit of the deployed public demo in WebKit mobile emulation."""
import json
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT=Path("test-artifacts/live-iphone17pro")
URL="https://harborlightpantry.com/"
OUT.mkdir(parents=True,exist_ok=True)
all_results=[]
with sync_playwright() as p:
    browser=p.webkit.launch()
    for orientation,w,h in (("portrait",402,874),("landscape",874,402)):
        folder=OUT/orientation
        folder.mkdir(exist_ok=True)
        context=browser.new_context(viewport={"width":w,"height":h},screen={"width":w,"height":h},device_scale_factor=3,is_mobile=True,has_touch=True)
        page=context.new_page()
        errors=[]
        api_failures=[]
        checks=[]
        page.on('response',lambda r: api_failures.append({'method':r.request.method,'path':urlsplit(r.url).path,'status':r.status}) if '/api/' in r.url and r.status>=400 else None)
        page.on("pageerror",lambda e:errors.append(str(e)))
        def shot(name):
            page.screenshot(path=str(folder/(name+".png")))
            m=page.evaluate("""() => ({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,smallTargets:[...document.querySelectorAll('button,a,input,summary,select')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&(r.width<44||r.height<44)}).slice(0,40).map(e=>({label:(e.innerText||e.getAttribute('aria-label')||e.name||e.tagName).trim().slice(0,80),width:Math.round(e.getBoundingClientRect().width),height:Math.round(e.getBoundingClientRect().height)}))})""")
            checks.append({"screen":name,**m,"overflow":m["scrollWidth"]>m["width"]+1})
        status="passed"
        try:
            page.goto(URL,wait_until="domcontentloaded",timeout=45000)
            page.locator("#hl-login-form").wait_for(state="visible",timeout=25000)
            shot("login")
            page.locator("#hl-switch-register").click()
            page.locator("#hl-register-form").wait_for(state="visible")
            shot("registration")
            page.locator("#hl-switch-signin").click()
            demo=page.locator("#hl-demo-login")
            if not demo.is_visible():
                status="incomplete"
                checks.append({"screen":"authenticated","status":"unavailable","reason":"Public demo not enabled"})
            else:
                demo.click()
                page.locator("#tile-new-visit").wait_for(state="visible",timeout=30000)
                shot("home")
                expected={"inventory":"Inventory","households":"Households","distribution":"Distribution","volunteers":"Volunteers","reports":"Reports","contacts":"Contacts","settings":"Settings"}
                for name in expected:
                    tile=page.locator("#tile-"+name)
                    if not tile.is_visible():
                        # The deployed version may not have the new direct household tile.
                        page.locator("a[href='#"+name+"']").filter(visible=True).first.click(timeout=5000) if page.locator("a[href='#"+name+"']").filter(visible=True).count() else page.evaluate("(name)=>location.hash='#'+name",name)
                        direct=False
                    else:
                        tile.click()
                        direct=True
                    try:
                        page.get_by_role("heading",name=expected[name],exact=False).or_(page.get_by_text("Could not load workspace",exact=False)).first.wait_for(state="visible",timeout=15000)
                        page.wait_for_timeout(400)
                        shot(name)
                        broken=page.get_by_text("Could not load workspace",exact=False).is_visible()
                        checks.append({"screen":name,"navigation":"tile" if direct else "fallback","status":"failed" if broken else "observed"})
                        if broken: status="failed"
                    except Exception as exc:
                        checks.append({"screen":name,"status":"failed","reason":str(exc)[:350]})
                        status="failed"
                    page.evaluate("location.hash='#home'")
                    page.locator("#tile-new-visit").wait_for(state="visible",timeout=15000)
                if errors or any(c.get("overflow") for c in checks) or any(x["status"]>=500 for x in api_failures):status="failed"
        except Exception as exc:
            status="failed"
            checks.append({"status":"failed","reason":repr(exc)})
            try:shot("failure")
            except Exception:pass
        finally:
            result={"target":URL,"model":"iPhone 17 Pro","mode":"browser_emulation","orientation":orientation,"engine":"webkit","browser_version":browser.version,"status":status,"checks":checks,"page_errors":errors,"api_failures":api_failures}
            (folder/"result.json").write_text(json.dumps(result,indent=2))
            all_results.append(result)
            context.close()
    browser.close()
(OUT/"summary.json").write_text(json.dumps(all_results,indent=2))
for r in all_results:
    print(r["orientation"],r["status"],"errors:",r["page_errors"])
    print("API failures:",json.dumps(r["api_failures"]))
    for c in r["checks"]:
        if c.get("status")=="failed" or c.get("overflow"):print(c)
raise SystemExit(int(any(r["status"]!="passed" for r in all_results)))
