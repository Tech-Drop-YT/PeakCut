"""A live recording's ffmpeg stops when PeakCut stops, and one an earlier PeakCut left running is found by its
ffmpeg.pid. Runs with a stand-in for ffmpeg (sleep) and its own empty data folder."""
import os, subprocess, sys, tempfile, time
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-capture-")
os.environ["PEAKCUT_RECORDER"] = "0"
sys.path.insert(0, ".")
from studio import capture, config  # noqa: E402

fails = []


def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}"))
    ok or fails.append(n)


rec = config.DATA_DIR / "users" / "u1" / "creators" / "c1" / "live" / "j1"
(rec / "buffer").mkdir(parents=True)
cap = capture.Local(["sleep", "60"], rec / "buffer")
check("the recording's ffmpeg is written down", (rec / capture.PID_FILE).read_text().strip(), str(cap.proc.pid))
capture.stop_all()
check("it stops when PeakCut stops", cap.alive(), False)
check("...and the note of it goes", (rec / capture.PID_FILE).exists(), False)

if os.name != "nt":
    # one left behind by an earlier PeakCut: no longer anyone's child. A stand-in named ffmpeg is made with exec -a.
    out = subprocess.run(["sh", "-c", "(exec -a ffmpeg sleep 60) >/dev/null 2>&1 & echo $!"], capture_output=True, text=True).stdout
    pid = int(out.strip())
    (rec / capture.PID_FILE).write_text(str(pid))
    time.sleep(0.5)
    n = capture.stop_strays()
    time.sleep(0.5)
    gone = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip() in ("", "Z")
    check("one left running by an earlier PeakCut is stopped at start", (n, gone), (1, True))
    other = subprocess.Popen(["sleep", "60"])
    (rec / capture.PID_FILE).write_text(str(other.pid))
    check("a process that isn't a left-behind ffmpeg is never touched", (capture.stop_strays(), other.poll()), (0, None))
    other.kill()

print("ALL PASSED" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
