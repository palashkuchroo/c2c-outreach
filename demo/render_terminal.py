"""
Replays demo/out/session.json in xterm.js and writes demo/out/terminal.mp4 (1920x1080, 30 fps).
Long waits are shortened to MAX_GAP seconds; typing keeps its real speed.
Also writes demo/out/terminal_marks.json: replay time of each menu answer, for the edit.
"""
import json, os, re, subprocess, sys
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
FRAMES = os.path.join(OUT, "frames")
MAX_GAP = float(os.getenv("MAX_GAP", "1.4"))
FS = int(os.getenv("FS", "25"))

s = json.load(open(os.path.join(OUT, "session.json")))
events = s["events"]
# compressed timeline
times, t, prev = [], 0.6, None
for ts, _ in events:
    if prev is not None:
        t += min(ts - prev, MAX_GAP)
    times.append(t)
    prev = ts
end = t + 2.0

os.makedirs(FRAMES, exist_ok=True)
for f in os.listdir(FRAMES):
    os.remove(os.path.join(FRAMES, f))
ansi = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
marks, shots = [], []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1920, "height": 1080})
    pg.goto(f"file://{HERE}/term.html?cols={s['cols']}&rows={s['rows']}&fs={FS}")
    pg.wait_for_timeout(500)
    pg.screenshot(path=os.path.join(FRAMES, "f00000.png"))
    shots.append(0.0)
    i, n = 0, 0
    frame = 1 / 30
    while i < len(events):
        # every event that falls inside this frame slot goes in together
        slot = times[i]
        chunk = ""
        while i < len(events) and times[i] < slot + frame:
            chunk += events[i][1]
            text = ansi.sub("", events[i][1])
            for key in ("Select an option", "Choice", "Sending mode", "Daily limit", "Searching", "Initializing Gmail",
                        "Report saved", "Setup Check", "Tailored with", "Sent to", "Extracting recruiter",
                        "Sending application", "Final targets", "Starting pipeline"):
                if key in text:
                    marks.append([round(times[i], 2), key])
            i += 1
        pg.evaluate("s => put(s)", chunk)
        n += 1
        pg.screenshot(path=os.path.join(FRAMES, f"f{n:05d}.png"))
        shots.append(slot)
    b.close()

lst = os.path.join(OUT, "frames.txt")
with open(lst, "w") as f:
    for k, st in enumerate(shots):
        nxt = shots[k + 1] if k + 1 < len(shots) else end
        f.write(f"file 'frames/f{k:05d}.png'\nduration {max(nxt - st, 1/30):.4f}\n")
    f.write(f"file 'frames/f{len(shots)-1:05d}.png'\n")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-vf", "fps=30,format=yuv420p",
                "-c:v", "libx264", "-crf", "18", "-preset", "medium", os.path.join(OUT, "terminal.mp4")], check=True, cwd=OUT)
json.dump({"duration": end, "marks": marks}, open(os.path.join(OUT, "terminal_marks.json"), "w"), indent=1)
print(f"terminal.mp4: {end:.1f}s from {len(events)} chunks, {len(shots)} frames")
