"""YouTube live chat: read, put on the stream's clock, and noticed when it jumps.

YouTube hands chat over in batches a few seconds late. Each message has to land on the second it was sent, the
history YouTube sends on joining must not count, and the jump watcher must not mistake "not arrived yet" for
"quiet". Runs against the code directly, with its own empty data folder. No recording, no network."""
import json, os, sys, tempfile, time

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-ytchat-")
sys.path.insert(0, ".")
from studio import live  # noqa: E402

fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


def line(kind, who, sent, text="hi"):
    r = {"timestampUsec": str(int(sent * 1e6)), "authorExternalChannelId": who,
         "authorName": {"simpleText": "@" + who}, "message": {"runs": [{"text": text}]}}
    return json.dumps({"replayChatItemAction": {"actions": [{"addChatItemAction": {"item": {kind: r}}}]},
                       "isLive": True}).encode()


def session():
    d = tempfile.mkdtemp(prefix="pc-ytchat-live-")
    return live.Session({"title": "a stream", "uploader": "someone", "dir": d, "creator": "", "ai": {}, "clips": [],
                         "source": {"url": "https://www.youtube.com/watch?v=abc", "name": "a stream"}},
                        {"sleep": 0, "buffer_min": 10})


# ---- reading the lines yt-dlp writes
now = time.time()
got = live.yt_chat_lines(line("liveChatTextMessageRenderer", "UCa", now))
check("a chat message is read with its time and sender", got, lambda g: len(g) == 1 and g[0][1] == "uca" and abs(g[0][0] - now) < 0.01)
check("a paid message counts as a person reacting", len(live.yt_chat_lines(line("liveChatPaidMessageRenderer", "UCb", now))), 1)
check("a pinned banner or poll does not count", live.yt_chat_lines(line("liveChatBannerRenderer", "UCc", now)), [])
check("a half-written line is skipped", live.yt_chat_lines(b'{"replayChatItemAction": {"act'), [])
check("an empty line is skipped", live.yt_chat_lines(b""), [])

# ---- putting messages on the stream's clock
s = session()
s.samples = 300 * live.SR                     # five minutes recorded
t = time.time()
since = t - 100
s._yt_take([(t - 200, "old1"), (t - 150, "old2")], since)
check("chat history from before reading started is left out", s.chat_total, 0)
s._yt_take([(t - 10, "u1"), (t - 10, "u2"), (t - 4, "u3")], since)
check("each message lands on the second it was sent, not when its batch came", sorted(s.chat), [290, 296])
check("different people are counted per second", len(s.chat_users[290]), 2)
check("the delay of the batches is measured", s.chat_lag, lambda v: 10 <= v <= 14)

# ---- the jump watcher
def watched(burst_people, lag, arrived_up_to):
    """200 s of stream, flat sound, 1 person a second in chat. `burst_people` talk at once around second 180."""
    s = session()
    n = 200
    s.samples = n * live.SR
    s.db = [-30.0] * n
    s.chat_on = True
    s.chat_lag = lag
    for sec in range(arrived_up_to):
        s.chat[sec] += 1
        s.chat_total += 1
        s.chat_users.setdefault(sec, set()).add(f"regular{sec % 7}")
    for sec in range(176, 184):
        for p in range(burst_people):
            s.chat[sec] += 1
            s.chat_users.setdefault(sec, set()).add(f"fan{p}")
    s._watch_spikes()
    return s


q = watched(0, lag=12, arrived_up_to=188)
check("chat that has not arrived yet is not taken for a quiet stretch", q.spike, None)
check("the usual chat level is measured from arrived seconds only", q.base.get("chat"), lambda v: v is not None and 0.9 <= v <= 1.1)
b = watched(6, lag=12, arrived_up_to=188)
check("a crowd suddenly talking is a jump", b.spike, lambda v: v is not None and "chat" in v["why"])
check("the jump points at the moment people reacted to, not the newest second", (b.spike or {}).get("t"), lambda v: v is not None and 175 <= v <= 186)
check("loudness did not trigger it", (b.spike or {}).get("why", ""), lambda v: "loudness" not in v)
tw = watched(6, lag=0, arrived_up_to=200)
check("Twitch chat (no delay) is watched as before", tw.spike, lambda v: v is None or "chat" in v["why"])

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
