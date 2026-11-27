"""Live clip alerts (bell, email) and finding the streamer's webcam for the gameplay layout.

Runs against the code directly, with its own empty data folder. No network: the AI and the mail sender are
stood in for."""
import os, sys, tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-alerts-")
for k in ("PEAKCUT_SMTP_HOST", "PEAKCUT_SMTP_USER", "PEAKCUT_SMTP_PASSWORD", "PEAKCUT_SMTP_PASSWORD_FILE", "PEAKCUT_MAIL_FROM"):
    os.environ[k] = ""
sys.path.insert(0, ".")
from studio import accounts, ai, alerts, auth, brain, ctx, db, facecam, jobs, live, mailer, notices  # noqa: E402

db.init()

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


uid = auth.local_user().id

# ---- what the AI says about one frame
answers = []
ai.see = lambda prompt, jpeg, timeout=None: (answers.pop(0), 10, 2)
brain.usage.record = lambda *a, **k: None
answers[:] = ["CAM x=6% y=40% w=23% h=25%"]
check("a box in percents is read", brain.look_for_facecam(b"x")["box"], lambda b: b and abs(b[1] - 0.40) < 1e-6)
answers[:] = ["CAM x=6% y=398% w=231% h=248%"]
check("a box on Gemini's 0-1000 scale is read, not thrown away", brain.look_for_facecam(b"x")["box"],
      lambda b: b and abs(b[0] - 0.006) < 1e-6 and abs(b[1] - 0.398) < 1e-6 and abs(b[2] - 0.231) < 1e-6)
answers[:] = ["NO CAM"]
check("no webcam is understood", brain.look_for_facecam(b"x"), {"looked": True, "box": None})
calls = {"n": 0}


def busy(prompt, jpeg, timeout=None):
    calls["n"] += 1
    if calls["n"] < 2:
        raise RuntimeError("HTTP 503 busy")
    return "CAM x=10% y=10% w=20% h=20%", 1, 1


ai.see = busy
brain.time.sleep = lambda s: None
check("a busy AI service is asked again", brain.look_for_facecam(b"x")["looked"], True)

# ---- the webcam is looked for again on later clips until it is found
found = iter([None, None, {"x": 10, "y": 20, "w": 300, "h": 200, "conf": "high"}])
looked = []
facecam.detect = lambda path, ask=None: (looked.append(str(path)), next(found))[1]
job = {"id": "j", "clips": [], "dir": tempfile.mkdtemp()}
for i in range(4):
    clip = {"id": f"c{i}", "layout": "gameplay", "src": f"/piece{i}.ts", "start": 0, "end": 30}
    jobs._clip_facecam(job, clip, f"/piece{i}.ts", 0)
    if i == 2:
        check("found on the third clip", clip.get("facecam"), [10, 20, 300, 200])
check("one missed clip does not stop the search", len(looked), 3)
check("once found, later clips use it without looking again", clip.get("facecam"), [10, 20, 300, 200])
job2 = {"id": "k", "clips": [], "dir": tempfile.mkdtemp()}
facecam.detect = lambda path, ask=None: looked.append(1)
looked.clear()
for i in range(10):
    jobs._clip_facecam(job2, {"id": f"c{i}", "layout": "gameplay", "src": "/p.ts", "start": 0, "end": 30}, "/p.ts", 0)
check("a stream with no webcam is only looked at a few times", len(looked), jobs.FACECAM_TRIES)
looked.clear()
jobs._clip_facecam({"id": "m"}, {"id": "c", "layout": "blur", "src": "/p.ts", "start": 0, "end": 30}, "/p.ts", 0)
check("other layouts never look", looked, [])

# ---- the alert email address
with ctx.as_user(uid):
    try:
        accounts.save_settings({"alert_email": "not an address"})
        check("a wrong address is refused", False)
    except ValueError:
        check("a wrong address is refused", True)
    try:
        accounts.save_settings({"alert_email": "a@b.com, c@d.com"})
        check("two addresses are refused", False)
    except ValueError:
        check("two addresses are refused", True)
    accounts.save_settings({"alert_email": "me@example.com"})
    check("an address is saved", accounts.settings()["alert_email"], "me@example.com")

    # ---- each new live clip: the bell and an email
    sent = []
    mailer.ready = lambda: True
    mailer.send = lambda to, subject, *a, **k: sent.append((to, subject)) or True
    j = {"id": "live1", "kind": "live", "creator": "someone", "source": {"name": "someone live"}, "clips": []}
    live._clip_alert(j, {"id": "clip001", "title": "Huge clutch", "start": 100, "end": 170, "score": 88})
    check("a new live clip is emailed", sent, [("me@example.com", "New clip from someone live: Huge clutch")])
    items = notices.mine()["items"]
    check("and shows in the bell", items[0]["title"], lambda t: "Huge clutch" in t and "70 s" in t)
    check("with a link to the creator's clips", items[0]["link"], "/app/creators/someone")
    sent.clear()
    live._clip_alert({**j, "kind": "video"}, {"id": "clip002", "title": "x", "start": 0, "end": 60, "score": 1})
    check("clips of an ordinary video are not emailed one by one", sent, [])
    accounts.save_settings({"alert_email": ""})
    live._clip_alert(j, {"id": "clip003", "title": "y", "start": 0, "end": 60, "score": 1})
    check("no address, no email", sent, [])

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
