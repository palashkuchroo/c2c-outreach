"""Makes the voiceover: one mp3 + word timings per scene (demo/out/voice). Microsoft neural voice via edge-tts."""
import asyncio, json, os, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
V = os.path.join(HERE, "out", "voice")
VOICE = os.getenv("VOICE", "en-US-AndrewNeural")


async def one(scene):
    words, audio = [], bytearray()
    import edge_tts
    com = edge_tts.Communicate(scene["text"], VOICE, rate="+3%", boundary="WordBoundary")
    async for ch in com.stream():
        if ch["type"] == "audio":
            audio += ch["data"]
        elif ch["type"] == "WordBoundary":
            words.append([ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7, ch["text"]])
    mp3 = os.path.join(V, scene["id"] + ".mp3")
    open(mp3, "wb").write(audio)
    wav = mp3[:-4] + ".wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-ar", "48000", "-ac", "2", wav], check=True)
    dur = (os.path.getsize(wav) - 44) / (48000 * 2 * 2)
    return {"id": scene["id"], "text": scene["text"], "dur": round(dur, 3), "words": words}


async def main():
    os.makedirs(V, exist_ok=True)
    scenes = json.load(open(os.path.join(HERE, "narration.json")))
    out = [await one(s) for s in scenes]
    json.dump(out, open(os.path.join(V, "timing.json"), "w"), indent=1)
    for s in out:
        print(f"{s['id']:<10} {s['dur']:5.1f}s  {len(s['words'])} words")
    print(f"total voice {sum(s['dur'] for s in out):.1f}s")

asyncio.run(main())
