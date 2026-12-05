"""
Cuts the footage to the voiceover and renders demo/out/C2C_Outreach_Demo.mp4 (1920x1080, burned-in
English subtitles) plus C2C_Outreach_Demo.srt. Needs: terminal.mp4 + marks, browser video, assets, voice.
"""
import glob, json, os, re, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
O = os.path.join(HERE, "out")
C = os.path.join(O, "clips")
os.makedirs(C, exist_ok=True)
LEAD, TAIL = 0.35, 0.75
BG = "0x0b0f14"


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


voice = {s["id"]: s for s in json.load(open(os.path.join(O, "voice", "timing.json")))}
marks = json.load(open(os.path.join(O, "terminal_marks.json")))
TERM = os.path.join(O, "terminal.mp4")
BROWSER = max(glob.glob(os.path.join(O, "browser", "*.webm")), key=os.path.getsize)
A = os.path.join(O, "assets")


def mark(key, n=1):
    hits = [t for t, k in marks["marks"] if k == key]
    return hits[n - 1]


def length(scene_id):
    return round(voice[scene_id]["dur"] + LEAD + TAIL, 3)


ENC = ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", "30", "-an"]


def video_clip(out, src, a, b, T, max_speed=8.0, frame=False):
    """[a,b] of src fitted into T seconds: sped up when longer (up to max_speed), last frame held when shorter."""
    speed = min(max((b - a) / T, 1.0), max_speed)
    vf = f"setpts=(PTS-STARTPTS)/{speed:.4f},tpad=stop_mode=clone:stop_duration={T:.3f}"
    if frame:  # browser footage: inside a frame on the dark background
        vf += f",crop=iw:ih-66:0:66,scale=1600:818,pad=1920:1080:160:131:color={BG}"
    else:
        vf += ",scale=1920:1080"
    ff("-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, "-vf", vf + ",fps=30", "-t", f"{T:.3f}", *ENC, out)
    return speed


def still_clip(out, img, T, zoom=True):
    frames = int(T * 30)
    vf = (f"scale=3840:-2,zoompan=z='1+0.04*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=30"
          if zoom else "scale=1920:1080")
    ff("-loop", "1", "-i", img, "-vf", vf, "-t", f"{T:.3f}", *ENC, out)


def pan_clip(out, img, T):
    """Tall page: scroll from top to bottom over T seconds."""
    vf = (f"scale=1920:-2,pad=1920:max(ih\\,1080):0:0:color={BG},"
          f"crop=1920:1080:0:'min(ih-1080\\,max(0\\,(ih-1080)*(t-1)/{T - 2:.3f}))',fps=30")
    ff("-loop", "1", "-i", img, "-vf", vf, "-t", f"{T:.3f}", *ENC, out)


s_menu = mark("Select an option", 1)
s_after_validate = mark("Select an option", 2)
s_search1 = mark("Searching", 1)
s_mode = mark("Sending mode")
s_send = mark("Sending application")
s_final = mark("Final targets")
s_extract = mark("Extracting recruiter")
s_sent2 = mark("Sent to", 2)
s_report = mark("Report saved")

plan = [
    ("title", "still", os.path.join(A, "title.png")),
    ("validate", "term", (max(0, s_menu - 1.5), s_after_validate + 0.3)),
    ("pick", "term", (s_after_validate - 0.2, s_search1 + 3.0)),
    ("browser", "browser", None),
    ("extract", "term", (s_extract - 1.0, s_extract + 34.0)),
    ("send", "term", (s_final - 3.0, s_send + 1.5)),
    ("tailor", "term", (s_send + 1.5, s_sent2 + 1.2)),
    ("resume", "still", os.path.join(A, "resume.png")),
    ("email", "still", os.path.join(A, "email.png")),
    ("analytics", "pan", os.path.join(A, "analytics_full.png")),
    ("end", "still", os.path.join(A, "end.png")),
]
# browser: search + scrolling sped up, then the three-dots "Copy link to post" moments near real speed
BROWSER_FAST = (5.0, 22.0)
BROWSER_SLOW = (59.0, 69.5, 1.6)
EXTRA = {"title": 0.6, "browser": 2.5}

clips, starts, t = [], [], 0.0
for sid, kind, src in plan:
    T = length(sid) + EXTRA.get(sid, 0)
    out = os.path.join(C, f"{len(clips):02d}_{sid}.mp4")
    if kind == "still":
        still_clip(out, src, T)
        note = ""
    elif kind == "pan":
        pan_clip(out, src, T)
        note = ""
    elif kind == "term":
        note = f"speed x{video_clip(out, TERM, src[0], src[1], T):.2f}"
    else:
        a, b, sp = BROWSER_SLOW
        t_slow = (b - a) / sp
        p1, p2 = out[:-4] + "_a.mp4", out[:-4] + "_b.mp4"
        s1 = video_clip(p1, BROWSER, BROWSER_FAST[0], BROWSER_FAST[1], T - t_slow, max_speed=12, frame=True)
        video_clip(p2, BROWSER, a, b, t_slow, frame=True) if sp <= 1 else None
        if sp > 1:
            ff("-ss", f"{a}", "-to", f"{b}", "-i", BROWSER, "-vf",
               f"setpts=(PTS-STARTPTS)/{sp},crop=iw:ih-66:0:66,scale=1600:818,pad=1920:1080:160:131:color={BG},fps=30",
               "-t", f"{t_slow:.3f}", *ENC, p2)
        lst = out[:-4] + ".txt"
        open(lst, "w").write(f"file '{p1}'\nfile '{p2}'\n")
        ff("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out)
        note = f"scroll x{s1:.2f} + copy-link x{sp}"
    print(f"{sid:<10} {T:5.1f}s {kind:<7} {note}")
    clips.append(out)
    starts.append(t)
    t += T
total = t

# narration track: each scene's voice placed LEAD seconds after its start
wav_list = os.path.join(O, "audio.txt")
with open(wav_list, "w") as f:
    for (sid, _, _), clip in zip(plan, clips):
        T = length(sid) + EXTRA.get(sid, 0)
        pad = os.path.join(C, f"{sid}_pad.wav")
        ff("-i", os.path.join(O, "voice", sid + ".wav"), "-af",
           f"adelay={int(LEAD * 1000)}|{int(LEAD * 1000)},apad", "-t", f"{T:.3f}", "-ar", "48000", "-ac", "2", pad)
        f.write(f"file '{pad}'\n")
ff("-f", "concat", "-safe", "0", "-i", wav_list, "-c", "copy", os.path.join(O, "narration.wav"))

vid_list = os.path.join(O, "video.txt")
with open(vid_list, "w") as f:
    f.writelines(f"file '{c}'\n" for c in clips)
ff("-f", "concat", "-safe", "0", "-i", vid_list, "-c", "copy", os.path.join(O, "video_silent.mp4"))


# subtitles: lines of up to 7 words, broken at punctuation, timed by the voice's word boundaries
def ts_srt(x):
    h, m, s = int(x // 3600), int(x % 3600 // 60), x % 60
    return f"{h:02d}:{m:02d}:{int(s):02d},{int(round((s % 1) * 1000)) % 1000:03d}"


def ts_ass(x):
    h, m, s = int(x // 3600), int(x % 3600 // 60), x % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def aligned_tokens(text, words):
    """Narration tokens (with punctuation) each given a start/end from the voice's word boundaries."""
    toks = text.split()
    out, j = [], 0
    for a, b, w in words:
        nw = norm(w)
        if not nw:
            continue
        # the boundary may cover one token or a piece of one ("twenty" of "twenty-four")
        k = j
        while k < len(toks) and nw not in norm(toks[k]) and norm(toks[k]) not in nw:
            k += 1
        if k == len(toks):
            continue
        if out and out[-1][3] == k:          # same token again: extend its end
            out[-1][1] = b
        else:
            for m in range(j, k):            # tokens the voice skipped: glue to this one
                out.append([a, a, toks[m], m])
            out.append([a, b, toks[k], k])
        j = k + 1 if norm(toks[k]).endswith(nw) else k
    for m in range(j, len(toks)):
        if not out or out[-1][3] < m:
            out.append([words[-1][1], words[-1][1], toks[m], m])
    return out


cues = []
for (sid, _, _), st in zip(plan, starts):
    toks = aligned_tokens(voice[sid]["text"], voice[sid]["words"])
    line = []
    for i, (a, b, w, _) in enumerate(toks):
        line.append((a, b, w))
        last = i == len(toks) - 1
        if last or len(line) >= 7 or (re.search(r"[.,!?;:]$", w) and len(line) >= 3) or re.search(r"[.!?]$", w):
            cues.append([st + LEAD + line[0][0], st + LEAD + line[-1][1], " ".join(x[2] for x in line)])
            line = []
for i in range(len(cues) - 1):
    cues[i][1] = min(cues[i][1] + 0.25, cues[i + 1][0])

srt = os.path.join(O, "C2C_Outreach_Demo.srt")
with open(srt, "w") as f:
    for n, (a, b, txt) in enumerate(cues, 1):
        f.write(f"{n}\n{ts_srt(a)} --> {ts_srt(b)}\n{txt}\n\n")
ass = os.path.join(O, "subs.ass")
with open(ass, "w") as f:
    f.write("""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Helvetica Neue,50,&H00FFFFFF,&H00FFFFFF,&H00000000,&H9A000000,1,0,0,0,100,100,0,0,3,14,0,2,120,120,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""")
    for a, b, txt in cues:
        f.write(f"Dialogue: 0,{ts_ass(a)},{ts_ass(b)},Sub,,0,0,0,,{txt}\n")

final = os.path.join(O, "C2C_Outreach_Demo.mp4")
ff("-i", os.path.join(O, "video_silent.mp4"), "-i", os.path.join(O, "narration.wav"),
   "-vf", f"ass={ass}", "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p",
   "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-shortest", "-movflags", "+faststart", final)
print(f"\nfinal: {final}  ({total:.1f}s, {len(cues)} subtitle lines)")
