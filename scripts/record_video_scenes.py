"""Record the screen clips for the Phase 2 video, one clip per scene of docs/phase2/video_script_ar.md.

This drives the REAL system (backend + simulator) in a browser and records it. It does not fake anything:
every number on screen comes from the running backend. A visible mouse pointer is drawn so viewers can
follow the clicks. The voiceover is recorded separately by a team member.

    APPROVAL_TIMEOUT_S=90 python scripts/run_demo.py --fresh     # terminal 1, then wait ~4 minutes
    python scripts/record_video_scenes.py                         # terminal 2

Clips (.webm, 1920x1080; the phone clip is 390x844) are written to video_clips/.
"""

import argparse
import json
import shutil
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
W, H = 1920, 1080

# A drawn mouse pointer (headless browsers do not show the real one in recordings).
CURSOR_JS = """
window.addEventListener('DOMContentLoaded', () => {
  const c = document.createElement('div');
  c.id = '__cursor';
  c.style.cssText = 'position:fixed;left:0;top:0;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;' +
    'background:rgba(201,100,66,.35);border:3px solid #C96442;z-index:2147483647;pointer-events:none;' +
    'transition:transform .12s;transform:translate(-100px,-100px)';
  document.body.appendChild(c);
  let x = -100, y = -100;
  document.addEventListener('mousemove', e => { x = e.clientX; y = e.clientY; c.style.transform = `translate(${x}px,${y}px)`; });
  document.addEventListener('mousedown', () => { c.style.transform = `translate(${x}px,${y}px) scale(.7)`; });
  document.addEventListener('mouseup', () => { c.style.transform = `translate(${x}px,${y}px)`; });
});
"""


def api(url, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def wait_pending(url, site="home", seconds=40):
    for _ in range(seconds * 2):
        if api(url, f"/api/sites/{site}/state").get("pending"):
            return True
        time.sleep(0.5)
    print("  (no approval card appeared)")
    return False


class Driver:
    """Slow, human-looking mouse moves and clicks on one page."""

    def __init__(self, page):
        self.p = page
        self.x, self.y = W // 2, H // 2

    def pause(self, s):
        self.p.wait_for_timeout(int(s * 1000))

    def move(self, x, y, steps=30):
        self.p.mouse.move(x, y, steps=steps)
        self.x, self.y = x, y

    def to(self, locator, click=False, wait=0.6):
        loc = locator.first
        try:
            loc.scroll_into_view_if_needed(timeout=800)
        except Exception:
            pass                                  # the 3D page never "settles"; its labels are on screen anyway
        try:
            box = loc.bounding_box(timeout=3000)
        except Exception as e:
            print("  (locate failed)", str(e).splitlines()[0])
            box = None
        if not box:
            print("  (not visible, skipped)")
            return False
        self.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.pause(wait)
        if click:
            self.p.mouse.down()
            self.p.mouse.up()
        return True

    def click(self, locator, wait=0.6):
        return self.to(locator, click=True, wait=wait)

    def drag(self, dx, dy, steps=60):
        self.p.mouse.down()
        self.move(self.x + dx, self.y + dy, steps=steps)
        self.p.mouse.up()

    def wheel(self, dy, times=1, gap=0.4):
        for _ in range(times):
            self.p.mouse.wheel(0, dy)
            self.pause(gap)

    def text(self, t):
        return self.p.get_by_text(t, exact=False)

    def ctl(self, t):
        """A clickable control (button, link, menu item) whose label contains t."""
        return self.p.locator("button, summary, a, select, [data-act], [role=button]").filter(has_text=t).filter(visible=True)


def new_page(browser, out, name, w=W, h=H, scale=1):
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale,
                              record_video_dir=str(out / f"_{name}"), record_video_size={"width": w, "height": h})
    ctx.add_init_script(CURSOR_JS)
    return ctx, ctx.new_page()


def save(ctx, page, out, name):
    path = Path(page.video.path())
    ctx.close()
    final = out / f"{name}.webm"
    shutil.move(str(path), final)
    shutil.rmtree(out / f"_{name}", ignore_errors=True)
    print("  saved", final.name)


def tour_next(d):
    d.click(d.p.locator(".tour-btns button").last)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default=str(ROOT / "video_clips"))
    ap.add_argument("--only", default="", help="house, safety or offices (default: all)")
    args = ap.parse_args()
    url, out = args.url, Path(args.out)
    out.mkdir(exist_ok=True)

    api(url, "/api/sites/home/scenario", {"name": "normal"})

    with sync_playwright() as pw:
        b = pw.chromium.launch()

        only = args.only
        if not only or only == "house":
            # ---- Scenes 2 to 5 on the interactive house: one continuous take, no cuts. ----
            print("scenes 2-5 (house, one take) + phone")
            ctx, p = new_page(b, out, "scene2-5_house")
            d = Driver(p)
            p.goto(f"{url}/house.html")
            d.pause(4)
            # Scene 2: look around the house (the guided tour moves the 3D camera by itself).
            d.move(W * 0.55, H * 0.5)
            d.pause(3)
            d.to(d.text("العدّاد الرئيسي"), wait=2.5)
            d.click(d.text("الصالون").last)
            d.pause(3)
            d.to(d.text("الثلاجة"), wait=2.5)
            d.click(d.ctl("كيف يعمل؟"))
            d.pause(5)
            # Scene 3: the goal and the plan.
            tour_next(d)
            d.pause(3)
            if not d.click(d.ctl("أعطِ الوكيل الهدف")):
                api(url, "/api/sites/home/goal", {"text": "خفّض استهلاك البيت ١٥٪ هذا الأسبوع دون تجاوز حدود الراحة"})
            d.pause(3)
            for t in ["قراءة العدّاد", "تعلّم بصمة", "كشف الهدر", "التخطيط", "انتظار موافقة", "التنفيذ", "التحقق بالعدّاد"]:
                d.to(d.text(t), wait=1.0)
            d.pause(1.5)
            tour_next(d)
            d.pause(5)
            tour_next(d)
            d.pause(5)
            # Scene 4: create waste in the bedroom (the tour is now on step 4).
            d.pause(2)
            if not d.click(d.ctl("اصنع هدرًا")):
                api(url, "/api/sites/home/scenario", {"name": "bedroom_empty_window"})
            d.pause(12)
            d.click(d.text("غرفة النوم").last)
            d.pause(4)
            # Scene 5: the approval card. It is approved from the phone (separate clip, same moment).
            tour_next(d)
            wait_pending(url)
            d.pause(4)
            d.to(d.text("بانتظار موافقتك").first, wait=3) or d.to(d.text("الموافقة"), wait=3)

            pctx, pp = new_page(b, out, "scene5_phone", 390, 844, 2)
            pd = Driver(pp)
            pp.goto(f"{url}/app.html?site=home")
            pd.pause(5)
            pd.to(pp.get_by_text("نحتاج موافقتك"), wait=4)
            pd.click(pp.locator('[data-act="approve"]'))
            pd.pause(8)
            save(pctx, pp, out, "scene5_phone")

            d.pause(8)
            tour_next(d)
            d.pause(6)
            d.click(d.ctl("لوحة التحكم"))
            d.pause(4)
            d.to(d.text("سجل القرارات"), wait=4)
            d.to(d.text("التوفير المُقاس").first, wait=4)
            save(ctx, p, out, "scene2-5_house")

        if not only or only == "safety":
            # ---- Scene 6: safety on the dashboard. ----
            print("scene 6 (safety)")
            ctx, p = new_page(b, out, "scene6_safety")
            d = Driver(p)
            p.goto(f"{url}/index.html?site=home")
            d.pause(4)
            d.click(d.ctl("المزيد"))
            d.click(d.ctl("العودة إلى الوضع الطبيعي"))
            d.pause(4)
            d.click(d.ctl("المزيد"))
            d.click(d.ctl("١ · غرفة النوم فارغة والشباك مفتوح"))
            wait_pending(url)
            d.pause(3)
            d.to(d.text("بانتظار موافقتك"), wait=3)
            d.click(p.locator('[data-act="reject"]'))
            d.pause(4)
            d.to(d.text("سجل القرارات"), wait=4)
            d.click(d.ctl("غيّر الهدف"))
            d.pause(1)
            box = p.locator("textarea, input[type=text]").first
            d.click(box)
            box.fill("")
            p.keyboard.type("طفّي الثلاجة", delay=140)
            d.pause(1)
            d.click(d.ctl("اعتمد")) or d.click(d.ctl("ابدأ"))
            d.pause(3)
            d.to(d.text("ممنوعة برمجيًا"), wait=5)
            d.click(d.ctl("إيقاف طوارئ"))
            d.pause(6)
            save(ctx, p, out, "scene6_safety")
            api(url, "/api/sites/home/goal", {"text": "خفّض استهلاك البيت ١٥٪ هذا الأسبوع دون تجاوز حدود الراحة"})

        if not only or only == "offices":
            # ---- Scene 7: companies (office building) and the savings report. ----
            print("scene 7 (offices + report)")
            ctx, p = new_page(b, out, "scene7_offices")
            d = Driver(p)
            p.goto(f"{url}/index.html?site=building")
            d.pause(4)
            d.to(d.text("مبنى مكاتب صغير"), wait=3)
            for t in ["الاستقبال", "مكتب ١", "غرفة الاجتماعات", "قاعة التدريب", "غرفة السيرفر"]:
                d.to(d.text(t).last, wait=1.4)
            d.wheel(-2000)
            d.pause(1)
            box = p.locator("textarea, input[type=text]").first
            d.click(box)
            p.keyboard.type("خفّض استهلاك المبنى ١٥٪ هذا الأسبوع بعد الدوام دون المساس بالراحة", delay=60)
            d.click(d.ctl("ابدأ"))
            d.pause(3)
            d.click(d.ctl("المزيد"))
            d.click(d.ctl("١ · غرفة الاجتماعات فارغة والشباك مفتوح"))
            wait_pending(url, site="building")
            d.pause(3)
            d.to(d.text("بانتظار موافقتك"), wait=4)
            d.click(p.locator('[data-act="reject"]'))
            d.pause(3)
            p.goto(f"{url}/api/sites/home/report")
            d.pause(4)
            d.move(W / 2, H / 2)
            d.wheel(500, times=6, gap=1.5)
            d.pause(2)
            save(ctx, p, out, "scene7_offices")

        b.close()
    print("Done. Clips are in", out)


if __name__ == "__main__":
    main()
