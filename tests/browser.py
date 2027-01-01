"""Optional real-browser smoke test of the static demo. No connection to a model."""
import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
PROOF = "https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html"


def run(args):
    errors, requests = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, **({"channel": args.channel} if args.channel else {}))
        p = browser.new_page(locale="zh-CN", viewport={"width": 1440, "height": 960})
        p.on("pageerror", lambda error: errors.append(str(error)))
        p.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        p.on("request", lambda r: requests.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        p.set_default_timeout(7000)
        p.goto(args.url, wait_until="load", timeout=45000)
        loc = p.locator

        def snap(name):
            if args.shots:
                args.shots.mkdir(parents=True,exist_ok=True)
                p.screenshot(path=args.shots/(name+".png"), animations="disabled")

        expect(loc(".version")).to_contain_text("1.3.1")
        expect(loc("#amount")).to_contain_text("1,971.00")
        snap("muse")
        loc("#price").fill("18.25")
        expect(loc("#amount")).to_contain_text("1,332.25")
        loc("#add").click()
        expect(loc("#review")).to_be_disabled()
        loc("#rows input").last.fill("7")
        expect(loc("#amount")).to_contain_text("1,460.00")
        loc("#review").click()
        expect(loc("#receipt")).to_contain_text("1,460.00")
        with p.expect_download() as d:
            loc("#save").click()
        downloaded = d.value.path().read_text("utf-8-sig")
        assert "1,460.00" in downloaded and "18.25" in downloaded
        loc("#edit").click()
        loc("#reset").click()
        expect(loc("#amount")).to_contain_text("1,971.00")
        expect(loc("#decision")).to_have_text("原文匹配")
        expect(loc("#examples button")).to_have_count(5)
        loc(".run-summary summary").click()
        expect(loc(".run-metrics")).to_contain_text("140 / 150")
        for i in range(5):
            loc("#examples button").nth(i).click()
            before = loc("#quotation").inner_text()
            loc('[data-index="1"]').click()
            assert before != loc("#quotation").inner_text()
            if not i:
                expect(loc("#decision")).to_have_text("需要复核")
                expect(loc("#quotation")).to_contain_text("已经过期")
        for view in ["sources","quote","approval","saved"]:
            loc(f'[data-shot="{view}"]').click()
            loc("#shot").scroll_into_view_if_needed()
            p.wait_for_function("document.querySelector('#shot').naturalWidth>0")
        loc("#zoom").click()
        expect(loc("#viewer")).to_be_visible()
        loc("#dismiss").click()
        expect(loc("#requests")).to_contain_text("3 次模型请求")
        expect(loc("#steps details")).to_have_count(3)
        expect(loc("#steps details").nth(1)).to_contain_text("程序补算")
        expect(loc("#steps details").last).to_contain_text("1863")
        expect(loc(".proof-entry").first).to_have_attribute("href",PROOF)
        expect(loc("#evidence .proof-entry")).to_have_attribute("href",PROOF+"#comparison")
        for fragment in ["","#expired","#edited","#stale","#reproduce"]:
            expect(loc(f'#verify a[href="{PROOF}{fragment}"]')).to_have_count(1)
        loc("#verify").evaluate("el=>el.scrollIntoView({behavior:'instant'})")
        snap("muse-proof")
        for w in [320,360,375,390,420,480,570,700,768,820,860,970,1024,1120,1280,1440,1920]:
            p.set_viewport_size({"width":w,"height":920})
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), w
        p.set_viewport_size({"width":390,"height":844})
        p.evaluate("window.scrollTo({top:0,behavior:'instant'})")
        snap("muse-mobile")
        if args.url.startswith("file:"):
            assert not requests, requests
        browser.close()
    assert not errors, errors[:8]
    print("Static calculator, download, five comparisons, walkthrough, trace, cross-links and 17 widths passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url",default=(ROOT/"docs/index.html").as_uri())
    parser.add_argument("--channel")
    parser.add_argument("--shots",type=Path)
    run(parser.parse_args())
