"""Observe real CSS/WAAPI motion for a full cycle; only invented personal data."""

import base64
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from tests.frontend.presentation_fixture import common_route


def background_contrast(page):
    """Sample rendered gradient/glass pixels, including compositing, without Pillow."""
    results = []
    for theme in ("light", "dark"):
        page.locator(f'[data-theme-choice="{theme}"]').click()
        for seconds in (0, 10, 20, 30):
            page.locator(".ambient-orb, .ambient-grid, .ambient-icon").evaluate_all(
                "(nodes,t)=>nodes.forEach(n=>n.getAnimations().forEach(a=>{a.pause();a.currentTime=t}))",
                seconds * 1000)
            nodes = page.evaluate("""() => ['#tab-dashboard .dashboard-heading p:last-child','.page-context',
              '#analytics-status','.selector-label','.sidebar-profile span','.tab-btn:not(.active)'].map(selector=>{
                const n=document.querySelector(selector), r=n.getBoundingClientRect(), color=getComputedStyle(n).color;
                n.style.visibility='hidden'; return {selector,x:r.x,y:r.y,width:r.width,height:r.height,color};
              })""")
            png = base64.b64encode(page.screenshot()).decode()
            try:
                values = page.evaluate("""async ({png,nodes})=>{
                  const image=new Image();image.src='data:image/png;base64,'+png;await image.decode();
                  const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;
                  const context=canvas.getContext('2d');context.drawImage(image,0,0);
                  const lum=rgb=>rgb.slice(0,3).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4})
                    .reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
                  return nodes.map(n=>{const foreground=lum(n.color.match(/[0-9.]+/g).map(Number));let minimum=100;
                    for(let x=n.x+2;x<n.x+n.width-2;x+=8)for(let y=n.y+2;y<n.y+n.height-2;y+=4){
                      const background=lum([...context.getImageData(Math.floor(x),Math.floor(y),1,1).data]);
                      minimum=Math.min(minimum,(Math.max(foreground,background)+.05)/(Math.min(foreground,background)+.05));
                    }return {selector:n.selector,minimum:Math.round(minimum*100)/100};
                  });
                }""", {"png": png, "nodes": nodes})
            finally:
                page.evaluate('(nodes)=>nodes.forEach(n=>document.querySelector(n.selector).style.visibility="")', nodes)
            results.extend({"theme": theme, "phase_seconds": seconds, **value} for value in values)
    assert min(row["minimum"] for row in results) >= 4.5, results
    return results


def main():
    evidence = Path("backups/frontend_motion_20261029")
    evidence.mkdir(parents=True, exist_ok=True)
    profile = {
        "subject": "synthetic-motion-only", "expires_in": 1800,
        "profile": {"name": "Sinh viên kiểm thử", "program": "Chương trình minh họa", "cohort": "79"},
        "snapshot": {"completeness": "complete", "source_summary": [
            ["Tổng tín chỉ tích lũy", "6"], ["Điểm trung bình tích lũy hệ 4", "3,25"],
        ], "unknown_rows": [],
            "attempts": [
                {"term": "HỌC KỲ 1 - 2099-2100", "code": "TEST001", "name": "Học phần minh họa A",
                 "credits": "3", "grade10": "8,5", "letter": "B+", "grade4": "3,5"},
                {"term": "HỌC KỲ 1 - 2100-2101", "code": "TEST002", "name": "Học phần minh họa B",
                 "credits": "3", "grade10": "7", "letter": "B", "grade4": "3"}]},
    }
    pending, errors, outside = [], [], []
    source_ready = False

    def intercept(route):
        parsed = urlparse(route.request.url)
        if parsed.hostname == "127.0.0.1" and common_route(route):
            return
        if parsed.hostname != "127.0.0.1":
            outside.append(parsed.hostname)
            route.abort()
        elif parsed.path == "/me/profile":
            if source_ready:
                route.fulfill(content_type="application/json", body=json.dumps(profile))
            else:
                pending.append(route)
        elif parsed.path.startswith(("/me/", "/auth/")):
            route.fulfill(content_type="application/json", body=json.dumps({
                "status": "needs_source_review", "courses": None,
                "blocking_reasons": ["program_binding_unverified"]}))
        elif parsed.path == "/" or parsed.path.startswith(("/static/", "/curricula/reference")):
            route.continue_()
        else:
            route.abort()

    audit = """(() => {
      window.motionCalls = [];
      window.animatedNumbers = new Set();
      new MutationObserver(records => records.forEach(record => {
        if (record.target.id) window.animatedNumbers.add(record.target.id);
      })).observe(document, {subtree: true, attributes: true, attributeFilter: ['data-motion-number']});
      const original = Element.prototype.animate;
      Element.prototype.animate = function(frames, options) {
        window.motionCalls.push({target: this.id || this.getAttribute('class'),
          duration: options.duration, delay: options.delay || 0, keys: Object.keys(frames[0]),
          startTransform: frames[0].transform});
        return original.call(this, frames, options);
      };
      window.constellationPaint = {dots: 0, links: 0, frames: 0};
      const isConstellation = context => context.canvas.matches('.ambient-constellation');
      const clear = CanvasRenderingContext2D.prototype.clearRect;
      const fill = CanvasRenderingContext2D.prototype.fill;
      const stroke = CanvasRenderingContext2D.prototype.stroke;
      CanvasRenderingContext2D.prototype.clearRect = function(...args) {
        if (isConstellation(this)) window.constellationPaint = {dots: 0, links: 0, frames: constellationPaint.frames + 1};
        return clear.apply(this, args);
      };
      CanvasRenderingContext2D.prototype.fill = function(...args) {
        if (isConstellation(this)) constellationPaint.dots++;
        return fill.apply(this, args);
      };
      CanvasRenderingContext2D.prototype.stroke = function(...args) {
        if (isConstellation(this)) constellationPaint.links++;
        return stroke.apply(this, args);
      };
    })();"""
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900},
            reduced_motion="no-preference", color_scheme="light",
            **({"record_video_dir": str(evidence / "recording"), "record_video_size": {"width": 1280, "height": 800}} if os.environ.get("UI_RECORD_VIDEO") == "1" else {}))
        page = context.new_page()
        page.add_init_script(audit)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", intercept)
        page.goto("http://127.0.0.1:8000/?ui=ambient-motion#dashboard", wait_until="domcontentloaded")
        assert page.locator("html").get_attribute("data-ui-revision") == "20261029-study-desk"
        assert page.locator(".ambient-background").get_attribute("aria-hidden") == "true"
        assert page.locator(".ambient-background").evaluate("n => n.inert && getComputedStyle(n).pointerEvents === 'none'")
        scenery = page.locator(".ambient-scenery")
        assert scenery.evaluate("n => getComputedStyle(n, '::before').animationName === 'backdrop-sway'")
        page.wait_for_function("getComputedStyle(document.querySelector('.dashboard-heading'), '::before').backgroundImage.includes('aurora-mesh.webp')")
        assert page.locator(".ambient-orb").count() == 3
        assert page.locator(".ambient-orb").evaluate_all(
            "nodes => nodes.every(n => n.getAnimations().length === 1 && getComputedStyle(n).animationPlayState === 'running')")
        assert page.locator(".ambient-orb").evaluate_all("""nodes => nodes.every(n => {
          const style = getComputedStyle(n), width = parseFloat(style.width);
          return width >= 400 && width <= 600 && style.width === style.height && style.opacity === '0.15' && style.filter === 'blur(90px)';
        })""")
        icons = page.locator(".ambient-icon")
        assert icons.count() == 10
        assert icons.evaluate_all("""nodes => nodes.every(n => {
          const style = getComputedStyle(n), animation = n.getAnimations()[0];
          const duration = animation.effect.getTiming().duration;
          return duration >= 12000 && duration <= 20000 && style.opacity >= .06 && style.opacity <= .12
            && animation.effect.getKeyframes()[1].transform === 'translateY(-15px) rotate(6deg)';
        })""")
        grid = page.locator(".ambient-grid")
        assert grid.evaluate("""n => {
          const style = getComputedStyle(n), animation = n.getAnimations()[0];
          const frames = animation.effect.getKeyframes();
          return style.backgroundSize === '40px 40px, 40px 40px' && animation.effect.getTiming().duration === 26000
            && frames[0].backgroundPositionX === '0px, 0px' && frames[0].backgroundPositionY === '0px, 0px'
            && frames[1].backgroundPositionX === '40px, 40px' && frames[1].backgroundPositionY === '40px, 40px';
        }""")
        page.wait_for_function("constellationPaint.dots === 27 && constellationPaint.links > 0")
        assert page.locator(".ambient-rise").first.evaluate("n => getComputedStyle(n).animationName === 'ambient-rise'")
        assert page.locator(".ambient-glide").first.evaluate("n => getComputedStyle(n).animationName === 'ambient-glide'")
        icon_box = icons.first.bounding_box()
        page.mouse.move(icon_box['x'] + icon_box['width'] / 2 + 22, icon_box['y'] + icon_box['height'] / 2)
        page.wait_for_function("parseFloat(document.querySelector('.ambient-icon').style.getPropertyValue('--repel-x')) < -4")
        assert page.locator(".workspace-sidebar").evaluate(
            "n => parseFloat(getComputedStyle(n).backdropFilter.replace(/[^0-9.]/g,'')) === 12")
        page.wait_for_function("motionCalls.some(call => call.duration === 420 && call.delay === 60)")
        page.wait_for_function("document.querySelector('.navigation-indicator').clientWidth > 0")
        source_ready = True
        for route in pending:
            route.fulfill(content_type="application/json", body=json.dumps(profile))
        page.wait_for_function("motionCalls.some(call => call.target === 'chart-trend-line' && call.duration === 900)")
        assert page.evaluate("motionCalls.some(call => call.target === 'credit-chart-bar' && call.duration === 650)")
        assert page.evaluate("motionCalls.some(call => call.target === null && call.duration === 650)")
        assert page.evaluate("motionCalls.some(call => call.target === 'analytics-kpi-card' && call.delay === 180)")
        page.wait_for_timeout(1200)
        before_hover = page.evaluate("motionCalls.length")
        page.locator(".chart-point").first.hover()
        page.wait_for_timeout(100)
        assert page.locator(".chart-point-tooltip").is_visible()
        assert page.evaluate("motionCalls.length") == before_hover
        page.mouse.move(0, 0)

        # Real wall time covers the full 26-second cycle of the shared grid.
        samples, start = [], time.monotonic()
        for frame in range(7):
            due = start + frame * 5
            page.wait_for_timeout(max(1, (due - time.monotonic()) * 1000))
            samples.append(page.locator(".ambient-orb").evaluate_all("""nodes => nodes.map(n => ({
              transform: getComputedStyle(n).transform, time: n.getAnimations()[0].currentTime,
              duration: n.getAnimations()[0].effect.getTiming().duration
            }))"""))
            page.screenshot(path=str(evidence / f"cycle-{frame * 5:02d}s.png"))
            print(f"Background observed: {frame * 5}s", flush=True)
        elapsed = time.monotonic() - start
        assert elapsed >= 30
        for index, duration in enumerate((19000, 23000, 25000)):
            assert samples[0][index]["duration"] == duration
            assert samples[-1][index]["time"] - samples[0][index]["time"] >= 29900
            assert len({sample[index]["transform"] for sample in samples}) >= 5
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        background_box = page.locator(".ambient-background").bounding_box()
        page.set_viewport_size({"width": 1440, "height": 650})
        page.evaluate("scrollTo(0,0); workspaceNavigate('portal-dialog'); workspaceNavigate('tab-dashboard')")
        assert page.locator(".analytics-grid > .analytics-distribution").evaluate("n => n.getBoundingClientRect().top >= innerHeight")
        page.locator(".analytics-grid > .analytics-distribution").evaluate("n => n.scrollIntoView({block: 'center'})")
        page.wait_for_function("motionCalls.some(call => call.target?.includes('workspace-surface analytics-distribution') && call.duration === 360)")
        page.set_viewport_size({"width": 1440, "height": 900})
        assert page.locator(".ambient-background").bounding_box() == background_box
        page.screenshot(path=str(evidence / "scrolled-background.png"))
        page.evaluate("scrollTo(0,0)")

        profile_start = page.evaluate("motionCalls.length")
        page.locator("#tab-btn-profile").click()
        assert page.locator("#tab-btn-profile").get_attribute("aria-selected") == "true"
        profile_slides = page.evaluate(
            "start => motionCalls.slice(start).filter(call => call.duration === 480)", profile_start)
        assert profile_slides[0]["target"].startswith("portal-top")
        assert profile_slides[0]["delay"] == 0
        assert profile_slides[1]["target"] == "profile-identity-strip"
        assert profile_slides[1]["delay"] == 52
        assert all(call["startTransform"] == "translate(20px, 9px)" for call in profile_slides)
        page.wait_for_function("animatedNumbers.has('portal-earned-credits')")
        assert page.locator("#portal-gpa4").text_content() == "3,25"
        assert scenery.evaluate("n => getComputedStyle(n, '::before').backgroundImage.includes('repeating-linear-gradient')")
        page.wait_for_timeout(260)
        page.wait_for_function(
            "() => { const i = document.querySelector('.navigation-indicator'), s = document.querySelector('#tab-btn-profile'); return Boolean(i && s && Math.abs(i.getBoundingClientRect().y - s.getBoundingClientRect().y) < 1); }",
            timeout=1500,
        )
        indicator = page.locator(".navigation-indicator").bounding_box()
        selected = page.locator("#tab-btn-profile").bounding_box()
        assert abs(indicator["y"] - selected["y"]) < 1
        assert "8,5" in page.locator("#portal-table").inner_text()
        button = page.locator('[data-theme-choice="light"]')
        button.hover()
        page.wait_for_timeout(240)
        assert button.evaluate("n => getComputedStyle(n).boxShadow !== 'none'")
        box = button.bounding_box()
        page.mouse.move(box["x"] + 10, box["y"] + 10)
        page.mouse.down()
        page.wait_for_timeout(200)
        assert button.evaluate("n => getComputedStyle(n).transform !== 'none'")
        page.mouse.move(0, 0)
        page.mouse.up()

        dashboard_start = page.evaluate("motionCalls.length")
        page.locator("#tab-btn-dashboard").click()
        assert page.evaluate("""start => motionCalls.slice(start).some(call =>
          call.target === 'dashboard-content' && call.duration === 480 &&
          call.startTransform === 'translate(-20px, 9px)')""", dashboard_start)
        page.wait_for_function("document.querySelector('.dashboard-heading').getAnimations().length === 0")
        page.locator("#analytics-year").select_option("2099–2100")
        assert page.locator("#analytics-kpi-attempts").get_attribute("data-motion-number") is not None
        assert page.locator("#tab-dashboard .dashboard-heading").evaluate("n => n.getAnimations().length === 0")
        page.locator("#analytics-year").select_option("")
        page.locator(".analytics-data-table summary").click()
        page.locator("#analytics-table").wait_for(state="visible")
        page.locator(".analytics-data-table summary").click()
        page.locator("#analytics-table").wait_for(state="hidden")

        page.locator(".dashboard-gpa-action").click()
        page.wait_for_function("motionCalls.some(call => call.target?.includes('gpa-motion-ghost') && call.duration === 420)")
        assert scenery.evaluate("n => getComputedStyle(n, '::before').animationName === 'backdrop-orbit'")
        page.wait_for_function("!document.querySelector('.gpa-motion-ghost')")
        page.wait_for_function("document.activeElement.id === 'gpa-heading'")
        notice = page.locator('#gpa-milestone-notice')
        page.locator('#gpa-current').fill('3,20')
        page.wait_for_function("n => !n.hidden && n.textContent.includes('Chạm mốc Giỏi')", arg=notice.element_handle())
        assert page.locator('#gpa-total').input_value() == ''
        assert notice.evaluate("n => getComputedStyle(n).pointerEvents === 'none'")
        for field, value in (("current", "2,75"), ("earned", "104"), ("total", "129"), ("target", "3,60")):
            page.locator(f"#gpa-{field}").fill(value)
        page.wait_for_function("motionCalls.some(call => call.target === 'gpa-warning' && call.keys.includes('clipPath'))")
        assert page.locator("#gpa-warning").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.wait_for_function("document.querySelector('#gpa-warning').getAnimations().length === 0")
        page.screenshot(path=str(evidence / "gpa-warning.png"))

        page.locator('[data-gpa-target="3.20"]').click()
        assert page.locator('.ambient-firework').count() == 0
        page.locator('#gpa-current').fill('3,20')
        page.wait_for_function("document.querySelector('.ambient-background').dataset.celebrating === 'good'")
        page.wait_for_function("document.querySelector('.ambient-icon').getAnimations()[0].playbackRate > 1")
        assert page.locator('.ambient-firework use[href="#ambient-cap"]').count() > 0
        page.locator('#gpa-current').fill('3,60')
        assert page.locator('.ambient-background').get_attribute('data-celebrating') == 'excellent'
        assert 'Chạm mốc Xuất sắc' in notice.text_content()

        page.locator("#tab-btn-rules").click()
        assert page.locator('.ambient-firework').count() == 0
        assert notice.is_hidden()
        assert scenery.evaluate("n => getComputedStyle(n, '::before').content === 'none'")
        assert grid.evaluate("n => getComputedStyle(n).animationName === 'ambient-grid-drift'")
        for tab, animation in (("recommend", "backdrop-orbit"), ("lookup", "backdrop-stars")):
            page.locator(f"#tab-btn-{tab}").click()
            assert scenery.evaluate("(n, name) => getComputedStyle(n, '::before').animationName === name", animation)
            page.wait_for_function("constellationPaint.dots === 44 && constellationPaint.links > 0")
            assert page.locator('[data-ambient-view~="ai"]:visible').count() == 3
        page.locator("#tab-btn-dashboard").click()

        for width in (1440, 1024, 390):
            page.set_viewport_size({"width": width, "height": 900})
            for theme in ("light", "dark"):
                page.locator(f'[data-theme-choice="{theme}"]').click()
                page.locator("#tab-btn-dashboard").click()
                page.wait_for_timeout(260)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if width == 390:
                    assert page.locator(".ambient-rose").evaluate("n => getComputedStyle(n).display === 'none'")
                    assert page.locator(".ambient-icon:visible").count() == 8
                page.evaluate("scrollTo(0,0)")
                page.screenshot(path=str(evidence / f"motion-{theme}-{width}.png"))
        page.locator(".dashboard-gpa-action").click()
        assert page.locator("#gpa-heading").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        mobile_start = page.evaluate("motionCalls.length")
        page.locator("#tab-btn-profile").click()
        assert page.evaluate("""start => motionCalls.slice(start).some(call =>
          call.duration === 340 && call.startTransform === 'translate(-7px, 6px)')""", mobile_start)
        page.locator("#tab-btn-dashboard").click()
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_timeout(50)
        assert page.locator(".ambient-orb").evaluate_all("nodes => nodes.every(n => n.getAnimations().length === 0 && getComputedStyle(n).transform === 'none')")
        assert icons.evaluate_all("nodes => nodes.every(n => n.getAnimations().length === 0)")
        assert grid.evaluate("n => n.getAnimations().length === 0")
        assert page.locator('.ambient-flyer').first.evaluate('n => n.getAnimations().length === 0')
        paused_frame = page.evaluate('constellationPaint.frames')
        page.wait_for_timeout(90)
        assert page.evaluate('constellationPaint.frames') == paused_frame
        assert page.locator(".navigation-indicator").evaluate("n => getComputedStyle(n).transitionDuration === '0s'")
        assert scenery.evaluate("n => getComputedStyle(n, '::before').animationName === 'none'")
        assert page.locator(".dashboard-heading").evaluate("n => !getComputedStyle(n, '::before').backgroundImage.includes('aurora-mesh.webp')")
        baseline = page.evaluate("motionCalls.length")
        page.locator(".dashboard-gpa-action").click()
        assert page.locator("#gpa-heading").is_visible()
        assert page.locator(".gpa-motion-ghost").count() == 0
        page.locator('#gpa-current').fill('3,19')
        page.locator('#gpa-current').fill('3,20')
        assert notice.is_visible()
        assert notice.evaluate("n => n.getAnimations({subtree: true}).length === 0")
        assert page.locator('.ambient-firework').count() == 0
        page.locator("#tab-btn-profile").click()
        assert page.locator("#portal-heading").evaluate("n => getComputedStyle(n).opacity === '1'")
        assert page.evaluate("motionCalls.length") == baseline
        page.screenshot(path=str(evidence / "reduced-motion-390.png"))
        calls = page.evaluate("motionCalls")
        video = page.video
        context.close()
        if video:
            video.save_as(str(evidence / "ambient-cycle-and-interactions.webm"))

        # If the enhancement script cannot load, the existing UI stays visible/usable.
        fallback = browser.new_page(viewport={"width": 1024, "height": 900})
        fallback.route("**/*", intercept)
        fallback.route("**/static/motion.js*", lambda route: route.abort())
        fallback.goto("http://127.0.0.1:8000/#dashboard")
        assert fallback.locator("#tab-dashboard .dashboard-heading").is_visible()
        assert fallback.locator("#tab-dashboard .dashboard-heading").evaluate("n => getComputedStyle(n).opacity === '1'")
        fallback.locator("#tab-btn-profile").click()
        assert fallback.locator("#portal-heading").is_visible()
        fallback.locator("#tab-btn-dashboard").click()
        fallback.wait_for_selector(".chart-trend-line")
        fallback.wait_for_function("document.fonts.status === 'loaded'")
        contrast = background_contrast(fallback)
        browser.close()
    assert not errors, errors
    assert not outside, outside
    (evidence / "rendered-background-contrast.json").write_text(json.dumps(contrast, indent=2), encoding="utf-8")
    (evidence / "verification.json").write_text(json.dumps({
        "real_observation_seconds": elapsed, "samples": samples, "animation_calls": calls,
        "outbound_requests": 0, "privacy": "invented records only; no VNU calls",
        "rendered_text_contrast_minimum": min(row["minimum"] for row in contrast),
        "verified": ["ambient cycle", "glass", "entrance", "navigation indicator", "buttons",
                     "SVG line/bar/donut", "no hover replay", "no filter entrance replay", "accordion",
                     "scroll continuity", "directional staggered slides", "mobile/themes", "reduced motion", "JS fallback"],
    }, indent=2), encoding="utf-8")
    print("Motion: full 30s cycle, directional slides, charts, focus, mobile, reduced motion and fallback passed")


if __name__ == "__main__":
    main()
