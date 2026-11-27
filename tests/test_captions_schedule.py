"""Caption language (as spoken, Roman Urdu, English) and posting at a time the person picks.

Runs against the code directly, with its own empty data folder. No network: the AI is stood in for."""
import os, sys, tempfile, time

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-capsched-")
sys.path.insert(0, ".")
from studio import accounts, auth, brain, creators, ctx, db, jobs, posting  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


uid = auth.local_user().id
with ctx.as_user(uid):
    # ---- the caption language choice
    check("Roman Urdu is a caption language", jobs.clean_options({"caption_lang": "roman"}), {"caption_lang": "roman"})
    check("nonsense becomes 'as spoken'", jobs.clean_options({"caption_lang": "klingon"}), {"caption_lang": "auto"})
    c = creators.create({"name": "Urdu streamer", "caption_lang": "roman"}) if hasattr(creators, "create") else None
    cid = c["id"] if c else None
    if c:
        check("a creator keeps their caption language", creators.get(cid)["caption_lang"], "roman")
        check("a live recording uses the creator's", jobs.caption_lang({"creator": cid, "options": {}}), "roman")
    check("a video's own choice comes first", jobs.caption_lang({"creator": cid, "options": {"caption_lang": "en"}}), "en")

    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate("bye and veyar nah he much ay".split())]
    clip = {"id": "c1", "start": 0.0, "end": 4.0}
    heard = [{"w": "nahi", "s": 0.0, "e": 0.5}, {"w": "yaar", "s": 0.5, "e": 1.0}]
    jobs._clip_audio = lambda src, a, b: b"x" * 2000
    brain.roman_from_audio = lambda mp3, at, title="": heard
    brain.fix_caption_words = lambda ws, title="", lang="": [dict(w, w="fixed-" + w["w"]) for w in ws]
    job = {"creator": None, "options": {"caption_lang": "roman"}, "lang": "en", "title": "t"}
    got = jobs._caption_words(job, dict(clip), words, 0.0, src="/clip.ts")
    check("Roman Urdu from the sound when the words came in English letters", [w["w"] for w in got], ["nahi", "yaar"])
    job_hi = {"creator": None, "options": {"caption_lang": "roman"}, "lang": "hi", "title": "t"}
    hi = [{"w": "नहीं", "s": 0, "e": 1}, {"w": "यार", "s": 1, "e": 2}, {"w": "भाई", "s": 2, "e": 3}]
    got = jobs._caption_words(job_hi, dict(clip), hi, 0.0, src="/clip.ts")
    check("Hindi or Urdu words are spelled in Roman letters, not heard again", got[0]["w"], lambda w: w.startswith("fixed-"))
    brain.roman_from_audio = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("AI busy"))
    got = jobs._caption_words(job, dict(clip), words, 0.0, src="/clip.ts")
    check("with no listening AI, captions still come out", len(got), len(words))
    translated = []
    brain.translate_caption_words = lambda ws, lang="", title="": translated.append(lang) or [{"w": "hello", "s": 0, "e": 1}]
    job_en = {"creator": None, "options": {"caption_lang": "en"}, "lang": "hi", "title": "t"}
    got = jobs._caption_words(job_en, dict(clip), hi, 0.0)
    check("English captions translate Hindi and Urdu", (translated, got[0]["w"]), (["hi"], "hello"))

    # ---- posting at a chosen time
    soon = time.time() + 3 * 3600
    check("a time in the future is taken", posting.check_time(soon), soon)
    for bad, why in ((time.time() - 3600, "past"), (time.time() + 400 * 86400, "too far ahead"), ("tomorrow", "not a time")):
        try:
            posting.check_time(bad)
            check(f"a time {why} is refused", False)
        except ValueError:
            check(f"a time {why} is refused", True)
    accounts._put({"id": "yt_1", "platform": "youtube", "name": "My channel", "added": time.time()})
    j = {"id": "job1", "creator": None, "clips": []}
    posting.jobs.get = lambda jid: None
    made = posting.enqueue(j, {"id": "c1", "title": "Clip"}, ["yt_1"], at=soon)
    check("a clip is scheduled for the time picked", made and made[0]["due_at"], soon)
    later = soon + 86400
    posting.reschedule(made[0]["id"], later)
    check("and can be moved to another time", next(p for p in posting._mine() if p["id"] == made[0]["id"])["due_at"], later)
    made2 = posting.enqueue(j, {"id": "c2", "title": "Clip 2"}, ["yt_1"])
    check("without a time it takes the next free slot", made2 and made2[0]["due_at"], lambda t: t >= time.time() - 5)

# ---- a busy AI: the backup model answers, and missing post text is written later
from studio import ai, config, hashtags  # noqa: E402
ai.provider = lambda: "gemini"
ai.models = lambda: ["gemini-3.1-flash-lite"]
config.ai_ready = lambda: True
asked = []


def busy_call(model, prompt, schema, timeout=None):
    asked.append(model)
    if model == "gemini-3.1-flash-lite":
        raise RuntimeError('HTTP 503 {"message": "This model is currently experiencing high demand."}')
    return [{"title": "Speed meets aliens", "description": "He did not expect this.", "hashtags": ["aliens"]}], 5, 5


ai.call = busy_call
brain.time.sleep = lambda s: None
brain.usage.record = lambda *a, **k: None
out, model, _t = brain.ask_ai("hi", purpose="test")
check("when the chosen model is busy, the backup model answers", model, ai.HEAR_BACKUP)
asked.clear()


def broken_call(model, prompt, schema, timeout=None):
    asked.append(model)
    raise RuntimeError("HTTP 400 API key not valid")


ai.call = broken_call
try:
    brain.ask_ai("hi")
except RuntimeError:
    pass
check("a wrong key is not hidden by trying the backup", ai.HEAR_BACKUP in asked, False)

ai.call = busy_call
jobs.FILL_WAITS = (0,)
jobs.spoken_in = lambda job, clip: "speed sees a ufo and screams oh my god what is that thing"
brain.post_text = lambda text, title="", uploader="", game=None: {"title": "Speed meets aliens", "description": "He did not expect this.", "hashtags": ["aliens", "ishowspeed"]}
with ctx.as_user(uid):
    d = tempfile.mkdtemp()
    os.makedirs(d + "/clips")
    jb = {"id": "jfill", "user": uid, "creator": None, "dir": d, "title": "t", "clips": []}
    jobs.save = lambda job: None
    cl = {"id": "clip01", "status": "done", "title": "Loud moment", "description": "", "hashtags": [], "start": 0, "end": 30,
          "text_pending": True}
    jobs.fill_text_later(jb, cl)
    for _ in range(50):
        if not cl.get("text_pending"):
            break
        time.sleep(0.05)
    check("a clip made while the AI was busy gets its real title later", cl["title"], "Speed meets aliens")
    check("and its description", cl["description"], lambda t: t.startswith("He did not expect this."))
    mine = {"id": "clip02", "status": "done", "title": "My own title", "description": "", "hashtags": [], "start": 0, "end": 30}
    jobs.fill_text_later(jb, mine)
    time.sleep(0.2)
    check("text the person wrote is never written over", mine["title"], "My own title")

check("chatter said twice does not become a hashtag",
      hashtags.keywords("please burn it please burn it wheres the car wheres it", "IShowSpeed plays GTA 6"), [])
check("a word said again and again does", hashtags.keywords("aliens aliens aliens aliens everywhere", "GTA 6"), ["aliens"])

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
