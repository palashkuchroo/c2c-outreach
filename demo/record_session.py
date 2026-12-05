"""
Runs main.py in a pseudo-terminal, types the demo answers like a person, and saves every byte of
output with its time (demo/out/session.json). The browser records itself (DEMO_VIDEO_DIR).
Usage: .venv/bin/python demo/record_session.py
"""
import fcntl, json, os, pty, re, select, struct, sys, termios, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "demo", "out")
COLS, ROWS = 104, 30
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")

# (prompt text to wait for, answer to type)
STEPS = [
    ("Select an option", "10"),
    ("Select an option", "1"),
    ("Choice", "1"),
    ("Sending mode", "test"),
    ("Daily limit", "2"),
    ("Select an option", "9"),
    ("Select an option", "0"),
]


def main():
    os.makedirs(os.path.join(OUT, "browser"), exist_ok=True)
    for f in os.listdir(os.path.join(OUT, "browser")):
        os.remove(os.path.join(OUT, "browser", f))
    env = dict(os.environ, TERM="xterm-256color", COLUMNS=str(COLS), LINES=str(ROWS), PYTHONWARNINGS="ignore",
               DEMO_VIDEO_DIR=os.path.join(OUT, "browser"), PYTHONUNBUFFERED="1")
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(ROOT)
        os.execve(os.path.join(ROOT, ".venv", "bin", "python"), ["python", "main.py"], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    t0 = time.time()
    events, buf, step = [], "", 0
    deadline = t0 + 30 * 60

    def read_some(timeout):
        nonlocal buf
        r, _, _ = select.select([fd], [], [], timeout)
        if not r:
            return True
        try:
            data = os.read(fd, 65536)
        except OSError:
            return False
        if not data:
            return False
        text = data.decode("utf-8", "replace")
        events.append([round(time.time() - t0, 3), text])
        buf += ANSI.sub("", text)
        sys.stdout.write(ANSI.sub("", text)); sys.stdout.flush()
        return True

    alive, last_out = True, time.time()
    while alive and time.time() < deadline:
        n = len(events)
        alive = read_some(0.2)
        if len(events) != n:
            last_out = time.time()
            continue
        # the prompt is on screen and the program has gone quiet: type the answer like a person
        if step < len(STEPS) and STEPS[step][0] in buf and time.time() - last_out > 1.0:
            time.sleep(0.8)
            for ch in STEPS[step][1]:
                os.write(fd, ch.encode())
                time.sleep(0.16)
                read_some(0.02)
            time.sleep(0.4)
            os.write(fd, b"\r")
            step += 1
            buf = ""
            last_out = time.time()
    while read_some(0.5):
        if time.time() > deadline:
            break
    json.dump({"cols": COLS, "rows": ROWS, "start": t0, "events": events, "steps_done": step},
              open(os.path.join(OUT, "session.json"), "w"))
    print(f"\n\n[demo] saved {len(events)} chunks, steps done {step}/{len(STEPS)}, "
          f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
