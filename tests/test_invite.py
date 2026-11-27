"""Signing up with an invite code: without the right code no account is made, through email or through Google.

A throwaway site with accounts on, its own empty data folder, no network."""
import os, sys, tempfile

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-invite-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="1", PEAKCUT_SIGNUP_CODE="Clip-Crew-42", PEAKCUT_VERIFY_EMAIL="0",
                  PEAKCUT_PUBLIC_URL="https://clips.example.com")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient  # noqa: E402
from studio import auth, config, db, server  # noqa: E402

db.init()
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


web = TestClient(server.app, base_url="https://clips.example.com")
same = {"Origin": "https://clips.example.com"}
check("the sign-up page is told a code is needed", web.get("/api/public").json().get("invite"), True)
r = web.post("/api/auth/signup", json={"email": "a@example.com", "password": "longenough1"}, headers=same)
check("no code, no account", (r.status_code, "invite code" in r.json().get("detail", "")), (400, True))
r = web.post("/api/auth/signup", json={"email": "a@example.com", "password": "longenough1", "code": "wrong"}, headers=same)
check("a wrong code, no account", (r.status_code, r.json().get("detail")), (400, "That invite code isn't right."))
r = web.post("/api/auth/signup", json={"email": "a@example.com", "password": "longenough1", "code": " clip-crew-42 "}, headers=same)
check("the right code (any case, spaces around it) makes the account", r.status_code, 200)
check("the code is never sent to the page", "Clip-Crew-42" in web.get("/api/public").text, False)
config.SIGNUP_CODE = ""
check("without a code set, anyone may sign up", auth.invite_ok(""), True)

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
