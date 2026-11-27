"""Live clip alerts (bell, email), a backup AI model when Gemini is overloaded, and hashtags that matter.

Runs against the code directly, with its own empty data folder. No network: the AI and the mail sender are
stood in for."""
import os, sys, tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-alerts-")
for k in ("PEAKCUT_SMTP_HOST", "PEAKCUT_SMTP_USER", "PEAKCUT_SMTP_PASSWORD", "PEAKCUT_SMTP_PASSWORD_FILE", "PEAKCUT_MAIL_FROM"):
    os.environ[k] = ""
sys.path.insert(0, ".")
from studio import accounts, ai, auth, brain, config, ctx, db, hashtags, live, mailer, notices  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


uid = auth.local_user().id

# ---- the alert email address
with ctx.as_user(uid):
    for bad in ("not an address", "a@b.com, c@d.com"):
        try:
            accounts.save_settings({"alert_email": bad})
            check(f"refused: {bad}", False)
        except ValueError:
            check(f"refused: {bad}", True)
    accounts.save_settings({"alert_email": "me@example.com"})
    check("an address is saved", accounts.settings()["alert_email"], "me@example.com")

    # ---- each new live clip: the bell and an email
    sent = []
    mailer.ready = lambda: True
    mailer.send = lambda to, subject, *a, **k: sent.append((to, subject, k.get("foot"))) or True
    j = {"id": "live1", "kind": "live", "creator": "someone", "source": {"name": "someone live"}, "clips": []}
    live._clip_alert(j, {"id": "clip001", "title": "Huge clutch", "start": 100, "end": 170, "score": 88})
    check("a new live clip is emailed", [s[:2] for s in sent], [("me@example.com", "New clip from someone live: Huge clutch")])
    check("the email says why it came", sent and sent[0][2], mailer.FOOT_ALERT)
    items = notices.mine()["items"]
    check("and shows in the bell", items[0]["title"], lambda t: "Huge clutch" in t and "70 s" in t)
    check("with a link to the creator's clips", items[0]["link"], "/app/creators/someone")
    sent.clear()
    live._clip_alert({**j, "kind": "video"}, {"id": "clip002", "title": "x", "start": 0, "end": 60, "score": 1})
    check("clips of an ordinary video are not emailed one by one", sent, [])
    accounts.save_settings({"alert_email": ""})
    live._clip_alert(j, {"id": "clip003", "title": "y", "start": 0, "end": 60, "score": 1})
    check("no address, no email", sent, [])

# ---- a Gmail app password is read whole, spaces and all
pw = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
pw.write("abcd efgh ijkl mnop\n")
pw.close()
os.environ["PEAKCUT_SMTP_PASSWORD_FILE"] = pw.name
config._kept.clear() if hasattr(config, "_kept") else None
check("a Gmail app password is read whole", config.smtp_password(), "abcdefghijklmnop")

# ---- a busy Gemini model: the backup model answers, and a real problem is not hidden
ai.provider = lambda: "gemini"
ai.models = lambda: ["gemini-3.1-flash-lite"]
config.ai_ready = lambda: True
asked = []


def busy_call(model, prompt, schema, *a, **k):
    asked.append(model)
    if model == "gemini-3.1-flash-lite":
        raise RuntimeError('HTTP 503 {"message": "This model is currently experiencing high demand."}')
    return [{"title": "ok"}], 5, 5


ai.call = busy_call
brain.time.sleep = lambda s: None
brain.usage.record = lambda *a, **k: None
with ctx.as_user(uid):
    out, model, _t = brain.ask_ai("hi", purpose="test")
check("when the chosen model is busy, the backup model answers", model, ai.BACKUP_MODEL)
asked.clear()


def broken_call(model, prompt, schema, *a, **k):
    asked.append(model)
    raise RuntimeError("HTTP 400 API key not valid")


ai.call = broken_call
with ctx.as_user(uid):
    try:
        brain.ask_ai("hi")
    except RuntimeError:
        pass
check("a wrong key is not hidden by trying the backup", ai.BACKUP_MODEL in asked, False)
ai.provider = lambda: "openai"
check("no backup is added for other AI services", ai.with_backup(["gpt-x"]), ["gpt-x"])

# ---- hashtags: chatter said twice is not a topic
check("chatter said twice does not become a hashtag",
      hashtags.keywords("please burn it please burn it wheres the car wheres it", "IShowSpeed plays GTA 6"), [])
check("a word said again and again does", hashtags.keywords("aliens aliens aliens aliens everywhere", "GTA 6"), ["aliens"])

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
