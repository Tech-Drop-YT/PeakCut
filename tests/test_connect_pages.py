"""Connecting posting accounts: TikTok's PKCE sign-in, TikTok drafts for an unreviewed app, and Facebook Pages.

Runs against the code directly, with its own empty data folder. No network: the platforms are stood in for."""
import hashlib, os, sys, tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-connect-")
os.environ["PEAKCUT_TIKTOK_CLIENT_KEY"], os.environ["PEAKCUT_TIKTOK_CLIENT_SECRET"] = "sbtestkey123", "s3cret"
os.environ["PEAKCUT_FB_APP_ID"], os.environ["PEAKCUT_FB_APP_SECRET"] = "1234567890", "fbsecret"
os.environ.update(PEAKCUT_PUBLIC_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_FB_CONFIG_ID="")   # this computer's own .env must not leak in
sys.path.insert(0, ".")
from studio import accounts, auth, ctx, db  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


class R:
    def __init__(self, data, code=200):
        self.data, self.status_code, self.text = data, code, str(data)

    def json(self):
        return self.data


calls = []
uid = auth.local_user().id
with ctx.as_user(uid):
    # ---- TikTok sign-in carries a PKCE fingerprint, and the secret goes back with the code
    url = accounts.connect_url("tiktok")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    check("the TikTok sign-in asks with a code challenge", q.get("code_challenge_method"), "S256")
    check("it asks for drafts as well as posting", q["scope"], lambda s: "video.upload" in s and "video.publish" in s)
    verifier = accounts._verifiers[q["state"]]
    check("the challenge is the secret's fingerprint, in hex as TikTok wants", q["code_challenge"],
          hashlib.sha256(verifier.encode()).hexdigest())

    def tt_post(url, data=None, json=None, headers=None, timeout=None, **k):
        calls.append((url, data or json))
        if url.endswith("/oauth/token/"):
            return R({"open_id": "abc", "access_token": "at", "refresh_token": "rt", "expires_in": 3600,
                      "scope": "user.info.basic,video.upload"})
        if url.endswith("/creator_info/query/"):
            return R({"data": {}, "error": {"code": "scope_not_authorized", "message": "no"}}, 401)
        if url.endswith("/inbox/video/init/"):
            return R({"data": {"publish_id": "p1", "upload_url": "https://up/1"}, "error": {"code": "ok"}})
        if url.endswith("/status/fetch/"):
            return R({"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}})
        return R({"data": {}, "error": {"code": "ok"}})

    accounts.httpx.post = tt_post
    accounts.httpx.put = lambda *a, **k: R({}, 201)
    acc = accounts.connect_finish("tiktok", "thecode", q["state"])
    sent = next(d for u, d in calls if u.endswith("/oauth/token/"))
    check("the code is swapped with the PKCE secret", sent.get("code_verifier"), verifier)
    check("an account that only allowed drafts is still connected", acc["platform"], "tiktok")
    clip = Path(tempfile.mkdtemp()) / "c.mp4"
    clip.write_bytes(b"0" * 5000)
    rid, link = accounts.tiktok_upload(accounts.get(acc["id"]), clip, "a caption")
    check("its clips go to TikTok drafts", any(u.endswith("/inbox/video/init/") for u, _ in calls), True)
    check("and it says so on the account", accounts.get(acc["id"]).get("detail"), accounts.TT_DRAFTS)

    # ---- Facebook: a plain address must say localhost, and each Page becomes an account
    check("Facebook's return address says localhost", accounts.redirect_for("facebook"),
          lambda u: "://localhost:" in u or u.startswith("https://"))
    url = accounts.connect_url("facebook")
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    check("the Facebook sign-in asks to post on Pages", q["scope"], lambda s: "pages_manage_posts" in s)
    accounts.save_app("facebook", *accounts.app_keys("facebook"), config_id="5550001112223334")
    q2 = {k: v[0] for k, v in parse_qs(urlparse(accounts.connect_url("facebook")).query).items()}
    check("a Login for Business app names its configuration instead of listing permissions",
          ("scope" in q2, q2.get("config_id")), (False, "5550001112223334"))
    check("its configuration ID shows as saved", accounts.apps_public()["facebook"]["facebook"], True)
    q = {**q2, "state": q2["state"]}

    def fb_get(url, params=None, **k):
        if url.endswith("/oauth/access_token"):
            return R({"access_token": "long" if params.get("grant_type") else "short"})
        if url.endswith("/me/accounts"):
            return R({"data": [{"id": "111", "name": "My Page", "access_token": "pt"},
                               {"id": "222", "name": "Other Page", "access_token": "pt2"}]})
        if "/vid9" in url:
            return R({"status": {"video_status": "ready"}})
        return R({})

    granted = ["pages_show_list", "business_management"]       # what a configuration without the posting permissions gives

    def fb_get_perm(url, params=None, **k):
        if url.endswith("/me/permissions"):
            return R({"data": [{"permission": x, "status": "granted"} for x in granted]})
        return fb_get(url, params, **k)

    accounts.httpx.get = fb_get_perm
    try:
        accounts.connect_finish("facebook", "fbcode", q["state"])
        check("a Page without permission to post is not connected", False)
    except ValueError as e:
        check("a Page without permission to post is not connected, and it says what is missing",
              "pages_manage_posts" in str(e) and "Configurations" in str(e), True)
    check("...nothing was added", [a for a in accounts.list_accounts() if a["platform"] == "facebook"], [])
    granted += ["pages_read_engagement", "pages_manage_posts"]
    q = {k: v[0] for k, v in parse_qs(urlparse(accounts.connect_url("facebook")).query).items()}
    accounts.connect_finish("facebook", "fbcode", q["state"])
    pages = [a for a in accounts.list_accounts() if a["platform"] == "facebook"]
    check("every Page chosen is connected", sorted(a["name"] for a in pages), ["My Page", "Other Page"])
    calls.clear()

    def fb_post(url, data=None, content=None, headers=None, **k):
        calls.append((url, data))
        if url.endswith("/video_reels") and data.get("upload_phase") == "start":
            return R({"video_id": "vid9", "upload_url": "https://rupload/vid9"})
        return R({"success": True})

    accounts.httpx.post = fb_post
    rid, link = accounts.facebook_upload(accounts.get("fb_111"), clip, "hello")
    check("a clip is posted as a Reel on the Page", (rid, link), ("vid9", "https://www.facebook.com/reel/vid9"))
    fin = [d for u, d in calls if d and d.get("upload_phase") == "finish"]
    check("published with its text", fin and fin[0]["video_state"] == "PUBLISHED" and fin[0]["description"] == "hello", True)

# ---- the temporary https address: only the sign-in return goes through, and only onward to PeakCut itself
from starlette.testclient import TestClient  # noqa: E402
from studio import config, server, tunnel  # noqa: E402

tunnel.url = lambda: "https://some-words.trycloudflare.com"
with ctx.as_user(uid):
    check("TikTok is sent back to the https address", accounts.redirect_for("tiktok"),
          "https://some-words.trycloudflare.com/oauth/tiktok/callback")
    check("YouTube keeps the computer's own address", accounts.redirect_for("youtube"), lambda u: "trycloudflare" not in u)
web = TestClient(server.app, base_url="https://some-words.trycloudflare.com")
r = web.get("/oauth/tiktok/callback?code=abc&state=xyz", follow_redirects=False)
check("the sign-in return is passed on to PeakCut's own address", (r.status_code, r.headers.get("location")),
      (303, f"{config.PUBLIC_URL}/oauth/tiktok/callback?code=abc&state=xyz"))
for path in ("/app", "/api/settings", "/api/jobs", "/oauth/youtube/callback?code=1", "/"):
    check(f"nothing else opens through it: {path}", web.get(path, follow_redirects=False).status_code, 404)
check("nor can anything be sent through it", web.post("/api/settings", json={}).status_code, 404)

from studio import posting  # noqa: E402
check("a clip sent to TikTok drafts is not called posted", posting._draft({"platform": "tiktok", "remote_id": "v_inbox_file~v2.1"}), True)
check("a clip TikTok published is", posting._draft({"platform": "tiktok", "remote_id": "7712345"}), False)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
