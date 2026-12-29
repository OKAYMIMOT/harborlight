"""Focused browser fixture for the voice ribbon; stubbed speech and API, no live pantry data."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
STATIC = ROOT if (ROOT / "voice_accessibility.js").exists() else ROOT.parent / "static"
MARKUP = """<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body class="is-home-view has-scenic-bg"><div class="app-shell"><div class="main-column"><main id="content"><section class="bento-home"><div class="bento-grid">
<a class="bento-tile bento-tile--hero">Households &amp; Intake</a><a class="bento-tile bento-tile--donation">Receive donation</a>
<a class="bento-tile bento-tile--distribution">Distribution</a><a class="bento-tile bento-tile--inventory">Inventory</a>
<a class="bento-tile bento-tile--volunteers">Volunteers</a><a class="bento-tile bento-tile--reports">Reports &amp; money</a>
<a class="bento-tile bento-tile--contacts">Contacts</a><a class="bento-tile bento-tile--settings">Settings</a>
</div></section><details class="simple-more home-today-details"><summary class="hl-disclosure"><span class="hl-disclosure-title">Daily Overview <span class="home-glance-badge">2 items need attention</span></span><span class="hl-disclosure-action">Show</span></summary><div class="bento-attention">Needs your attention</div></details></main></div></div><dialog id="modal"><div id="modal-content"></div></dialog></body></html>"""
MOCK = """() => {
window.calls = [];
let draft;
window.fetch = async (url, opts={}) => {
 calls.push([url,opts.method||'GET',opts.body||null]);
 const data = opts.body ? JSON.parse(opts.body) : {};
 let body = {};
 if (url.endsWith('/config')) body = {flags:{voice_enabled:true},preferences:{voice_enabled:true}};
 if (url.endsWith('/draft')) {
   draft = {draft_id:'d'+calls.filter(c=>c[0].endsWith('/draft')).length,revision:1,workflow_id:'inventory_receive',workflow_title:'Receive food',fields:{item_name:'Corn',quantity:24},field_status:{item_name:'provided',quantity:'provided'},ready_to_confirm:true,clarifications:[],candidates:[]};
   body=draft;
 }
 if (opts.method==='PATCH') { draft={...draft,revision:draft.revision+1,fields:{...draft.fields,...data.field_updates}};body=draft; }
 if (url.endsWith('/confirm')) body={ok:true};
 return {ok:true,status:200,json:async()=>body};
};
window.SpeechRecognition = class {
 start(){window.rec=this;}
 stop(){ this.onend?.(); }
 abort(){ this.onend?.(); }
};
window.emitInterim = () => { const item=[{transcript:'Received 24 cans'}];item.isFinal=false;rec.onresult({resultIndex:0,results:[item]}); };
window.emitSpeech = () => {
 const result = [{transcript:'Received 24 cans of corn'}]; result.isFinal=true;
 rec.onresult?.({resultIndex:0,results:[result]});
 const result2 = [{transcript:'best by March 2027'}]; result2.isFinal=true;
 rec.onresult?.({resultIndex:1,results:[result,result2]});
};
}"""
def setup(browser, width, height):
    page = browser.new_page(viewport={"width":width,"height":height})
    errors=[]
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("http://harborlight.test/**", lambda route: route.fulfill(body=MARKUP, content_type="text/html"))
    page.goto("http://harborlight.test/")
    for css in ("styles.css","graphite.css","voice_accessibility.css"):
        page.add_style_tag(path=str(STATIC/css))
    page.evaluate(MOCK)
    page.add_script_tag(path=str(STATIC/"voice_accessibility.js"))
    page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
    page.locator("[data-va-mic-btn]").wait_for()
    return page, errors

def main():
    with sync_playwright() as p:
        opts={"headless":True,"args":["--no-sandbox"]}
        if os.environ.get("CHROMIUM_PATH"): opts["executable_path"]=os.environ["CHROMIUM_PATH"]
        browser=p.chromium.launch(**opts)
        for width,height in [(1920,1080),(1440,900),(1280,720),(393,852),(320,740)]:
            page,errors=setup(browser,width,height)
            assert page.locator(".bento-grid > .hl-voice-home").count()==1
            assert not page.locator("[data-va-panel]").is_visible()
            assert not page.locator("[data-va-mic-action]").is_visible()
            assert page.locator("[data-va-mic-btn]").is_visible()
            assert page.locator("[data-va-mic-btn]").bounding_box()["height"]>=48
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if width >= 781:
                shell = page.locator(".bento-home").bounding_box()
                overview = page.locator(".home-today-details").bounding_box()
                assert 8 <= height - overview["y"] - overview["height"] <= 38, (width,height,shell,overview)
                assert abs(shell["x"] - (width-shell["width"])/2) <= 2
                assert abs(shell["width"]-860) <= 2
                assert overview["y"] >= shell["y"] + shell["height"]
                assert page.evaluate("""() => {
                    const shell = getComputedStyle(document.querySelector('.bento-home'));
                    const overview = getComputedStyle(document.querySelector('.home-today-details'));
                    return [shell, overview].every(s => s.backgroundColor.startsWith('rgba(') && s.backdropFilter.includes('blur('));
                }""")
                assert abs(page.locator(".bento-tile--hero").bounding_box()["height"] - page.locator(".bento-tile--donation").bounding_box()["height"]) <= 1
                page.locator(".home-today-details summary").click()
                assert page.locator(".bento-attention").is_visible()
                page.locator(".home-today-details summary").click()
            if width==1440 and os.environ.get("VOICE_SCREENSHOT"): page.screenshot(path=os.environ["VOICE_SCREENSHOT"])
            page.locator("[data-va-mic-btn]").click()
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true"
            assert page.locator("[data-va-mic-action]").inner_text() == "Tap to stop"
            assert page.locator("[data-va-panel]").is_visible()
            page.evaluate("emitInterim()")
            assert page.locator("[data-va-caption]").inner_text() == "Received 24 cans"
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/draft')).length")==0
            page.evaluate("emitSpeech()")
            assert "best by March 2027" in page.locator("[data-va-caption]").inner_text()
            page.locator("[data-va-mic-btn]").click()
            page.locator("[data-va-confirm-btn]").wait_for()
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/draft')).length")==1
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/confirm')).length")==0
            assert page.locator("[data-va-mic-label]").inner_text()=="Harborlight Assistant"
            # Save exactly the edited, validated revision.
            page.locator("[data-va-edit-field='quantity']").fill("25")
            page.locator("[data-va-confirm-btn]").click()
            page.wait_for_function("calls.filter(c=>c[0].endsWith('/confirm')).length===1")
            page.wait_for_function("document.querySelector('[data-va-mic-label]').textContent.includes('saved')")
            assert page.evaluate("JSON.parse(calls.find(c=>c[1]==='PATCH')[2]).field_updates.quantity")==25
            assert page.evaluate("JSON.parse(calls.find(c=>c[0].endsWith('/confirm'))[2]).revision")==2
            assert not page.locator("[data-va-panel]").is_visible()
            # Tapping the microphone bar while a draft is open updates the draft directly (no extra button needed).
            page.locator("[data-va-mic-btn]").click()
            page.evaluate("emitSpeech()")
            page.locator("[data-va-mic-btn]").click()
            page.locator("[data-va-confirm-btn]").wait_for()
            page.locator("[data-va-mic-btn]").click()
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed")=="true"
            page.evaluate("emitSpeech()")
            page.locator("[data-va-mic-btn]").click()
            page.wait_for_function("calls.filter(c=>c[1]==='PATCH').length>=2")
            page.locator("[data-va-confirm-btn]").wait_for()
            page.locator("[data-va-cancel-draft-btn]").click()
            assert not page.locator("[data-va-panel]").is_visible()
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/cancel')).length")==1
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/confirm')).length")==1
            # Navigation stops capture and ignores late speech callbacks.
            page.locator("[data-va-mic-btn]").click()
            page.evaluate("window.dispatchEvent(new HashChangeEvent('hashchange'))")
            page.evaluate("emitSpeech(); rec.onend?.()")
            assert page.evaluate("calls.filter(c=>c[0].endsWith('/draft')).length")==2
            # Unsupported microphones keep the manual pantry tiles available.
            page.evaluate("window.__hlVoiceController.adapter.isSupported=()=>false")
            page.locator("[data-va-mic-btn]").click()
            assert "not supported" in page.locator("[data-va-status-msg]").inner_text()
            assert page.locator(".bento-tile--hero").is_visible()
            # Main content refresh remounts exactly one ribbon.
            page.evaluate("document.querySelector('#content').innerHTML=document.querySelector('#content').innerHTML.replace(/<section class=\"hl-voice-bar[\\s\\S]*?<\\/section>/,'')")
            page.locator("[data-va-mic-btn]").wait_for()
            assert page.locator(".bento-grid > .hl-voice-home").count()==1
            # Continuous listening across speculative pre-navigation (#home -> #households) + subpage mic restart!
            page.evaluate("""() => {
                window.__hlVoiceController.adapter.isSupported = () => true;
                window.__hlVoiceController.setState('ready', '');
                window.render = () => {
                    document.querySelector('#content').innerHTML = '<div class="subpage-back-row"></div><h1 class="graphite-heading">Households &amp; Intake</h1>';
                };
            }""")
            page.locator("[data-va-mic-btn]").click()
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true"
            page.evaluate("""() => {
                const r1 = [{transcript:'new household'}]; r1.isFinal = false;
                rec.onresult?.({resultIndex:0, results:[r1]});
                // Simulate app.js rendering the new #households view on hashchange
                window.render();
                window.dispatchEvent(new HashChangeEvent('hashchange'));
            }""")
            # Mic MUST remain actively listening after speculative nav to #households!
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true"
            page.evaluate("""() => {
                const r2 = [{transcript:'we are intaking a new family name Miles Slaughter family of 4 zipcode 92315'}]; r2.isFinal = true;
                rec.onresult?.({resultIndex:0, results:[r2]});
                rec.onend?.();
            }""")
            page.locator("[data-va-confirm-btn]").wait_for()
            last_draft_body = page.evaluate("JSON.parse(calls.filter(c=>c[0].endsWith('/draft')).slice(-1)[0][2])")
            assert "Miles Slaughter" in last_draft_body.get("transcript", "")
            assert "92315" in last_draft_body.get("transcript", "")
            page.locator("[data-va-cancel-draft-btn]").click()
            # Tapping Speak to Harborlight again on #households MUST start listening immediately!
            page.locator("[data-va-mic-btn]").click()
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true"
            page.evaluate("window.__hlVoiceController.stopAllCapture(true)")
            # Settings placement, including personal comfort preferences.
            page.evaluate("location.hash='settings'; document.querySelector('#content').innerHTML='<section class=\"settings-account-actions\">Account</section>'")
            page.locator("[data-va-settings-panel] button").wait_for()
            assert page.locator("[data-va-mic-btn]").count()==0
            assert not errors, errors
            page.close()
            print(f"PASS {width}x{height}: layout, live transcript, tap stop, validated edit/save, restart, cancel, manual fallback, remount, Settings")
        browser.close()

def test_voice_ribbon_browser():
    main()

if __name__=="__main__":
    main()
