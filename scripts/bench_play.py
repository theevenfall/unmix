#!/usr/bin/env python3
"""Manual benchmark: from the click on a library song to its first sound.

Start a server on a throwaway copy of a library first (never the real one:
playing a song touches its LRU time), then run from the repository root:

    STEM_REMOVER_PORT=5001 STEM_REMOVER_WORK_DIR=... uv run stem-remover
    uv run python -m scripts.bench_play "creep" [--url http://localhost:5001]

SONG is part of a title, or the start of a cache key. Headless Chrome opens
the page (driven over the DevTools protocol, with the websocket client that
Flask-SocketIO already brings) and plays the song as a double click would
(`openPreview`). The page marks each stage (`markPreview` in preview.js):

    audio     the AudioContext and the six Stretch worklets are there
    answer    /api/preview answered
    fetched   the stems' bytes arrived (the ones the first sound waits for)
    decoded   ... and are decoded
    loaded    ... and are inside the worklets
    sound     the context time the song was scheduled to start at
    heard     samples over -80 dBFS seen at the master (polled: a few ms late)
    complete  the whole song is loaded (the waveform can be drawn)

Three cases, each in its own browser profile so nothing is cached unasked:

    cold    the first song played after the page loads
    warm    a song not opened before, after another one played
    again   a song opened before in this page

--sync plays the song with its drums in every stem's place and records the
six strips: identical samples mean the stems start and stay together. It
then renders a Stretch node offline, fed one buffer and fed the first seconds
plus the rest: the same samples mean the rest of a song joins without a trace.
--heads checks, for every song, that the first seconds decoded alone are
the samples the whole file decodes to (what starting early relies on).

Not run in CI: it needs Chrome, a library and real time. Compare runs on the
same song and machine; quote the table in perf commits.
"""

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from simple_websocket import Client

from tests.test_frontend import BROWSER

STAGES = [
    "audio",
    "answer",
    "fetched",
    "decoded",
    "loaded",
    "sound",
    "heard",
    "complete",
]

# Runs in the page: play `key`, give each mark's milliseconds after the click.
PLAY = """
(async (key, timeout) => {
    performance.clearMarks();
    let heard = null;
    let analyser = null;
    const samples = new Float32Array(256);
    const poll = setInterval(() => {
        if (!analyser && player.nodes) {
            analyser = player.context.createAnalyser();
            analyser.fftSize = 256;
            player.nodes.master.connect(analyser);
        }
        if (analyser && heard === null) {
            analyser.getFloatTimeDomainData(samples);
            if (samples.some(v => Math.abs(v) > 1e-4)) heard = performance.now();
        }
    }, 1);
    // The song before may still ring out: wait for 200 ms of silence.
    if (player.nodes) {
        for (let quiet = 0; quiet < 40;) {
            await new Promise(r => setTimeout(r, 5));
            quiet = heard === null ? quiet + 1 : 0;
            heard = null;
        }
    }
    const started = performance.now();
    openPreview(key);
    const mark = (name) => performance.getEntriesByName('preview:' + name).pop();
    try {
        for (;;) {
            await new Promise(r => setTimeout(r, 5));
            const now = performance.now();
            if (playerStatus.classList.contains('is-error')) throw new Error(playerStatus.textContent);
            if (now - started > timeout) throw new Error('timed out');
            const sound = mark('sound');
            // A song that opens with silence is never "heard": two seconds are enough.
            const listened = heard !== null || (sound && now > sound.startTime + 2000);
            if (sound && listened && player.peaks && player.key === key) break;
        }
    } finally {
        clearInterval(poll);
        if (analyser) player.nodes.master.disconnect(analyser);
    }
    const click = mark('click').startTime;
    const out = { complete: performance.now() - click };
    if (heard !== null) out.heard = heard - click;
    for (const entry of performance.getEntriesByType('mark')) {
        if (entry.name.startsWith('preview:')) out[entry.name.slice(8)] = entry.startTime - click;
    }
    if (mark('complete')) out.complete = mark('complete').startTime - click;
    pause();
    return out;
})(%s, 120000)
"""

# Runs in the page: the drums in every stem's place, the six strips recorded.
SYNC = r"""
(async (key, seconds) => {
    const real = window.fetch;
    window.fetch = (url, options) => real(
        typeof url === 'string' ? url.replace(/\/(vocals|bass|guitar|piano|other)\.(mp3|flac)$/, '/drums.$2') : url,
        options);
    // The recorder runs on the page's thread: drawing a tab would make it miss blocks.
    const realLoadTab = window.loadTab;
    window.loadTab = async () => {};
    try {
        ensureAudio();
        await player.shifterReady;
        if (!player.shifter) throw new Error('no live shifter in this browser');
        const context = player.context;
        const merger = context.createChannelMerger(STEMS.length);
        // Each stem's node itself: before its fader and its mute.
        STEMS.forEach((stem, k) => player.shifter[stem.id].connect(merger, 0, k));
        const recorder = context.createScriptProcessor(16384, STEMS.length, 1);
        const blocks = STEMS.map(() => []);
        recorder.onaudioprocess = (event) => {
            STEMS.forEach((_, k) => blocks[k].push(event.inputBuffer.getChannelData(k).slice()));
        };
        merger.connect(recorder);
        recorder.connect(context.destination);
        openPreview(key);
        const started = performance.now();
        while (!performance.getEntriesByName('preview:sound').length || !player.peaks) {
            if (performance.now() - started > 120000) throw new Error('timed out');
            await new Promise(r => setTimeout(r, 20));
        }
        await new Promise(r => setTimeout(r, seconds * 1000));
        pause();
        recorder.disconnect();
        STEMS.forEach((stem, k) => player.shifter[stem.id].disconnect(merger, 0, k));
        const first = blocks[0];
        let peak = 0;
        const onsets = [];
        const apart = [];
        STEMS.forEach((stem, k) => {
            let onset = -1;
            let worst = 0;
            blocks[k].forEach((block, b) => {
                for (let i = 0; i < block.length; i++) {
                    const v = Math.abs(block[i]);
                    if (k === 0 && v > peak) peak = v;
                    if (onset < 0 && v > 1e-4) onset = b * block.length + i;
                    const d = Math.abs(block[i] - first[b][i]);
                    if (d > worst) worst = d;
                }
            });
            onsets.push(onset);
            apart.push(worst);
        });

        // The join, rendered offline (no clock, the same samples every run):
        // the drums through a Stretch node as one buffer, and as their first
        // seconds plus the rest, the way a song now reaches the nodes.
        const answer = await postApi('/api/preview', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key, semitones: 0, tempo: 100 }),
        });
        const drums = await context.decodeAudioData(
            await (await real((await answer.json()).stems.drums)).arrayBuffer());
        const rate = context.sampleRate;
        const split = Math.round(PREVIEW_HEAD_BYTES * 8 / 320000 * rate) - PREVIEW_HEAD_SPARE;
        const frames = split + 6 * rate;
        const render = async (parts, semitones, tempo) => {
            const offline = new OfflineAudioContext(2, frames, rate);
            const node = await SignalsmithStretch(offline);
            node.connect(offline.destination);
            for (let p = 0; p + 1 < parts.length; p++) {
                await node.addBuffers([0, 1].map(c => drums.getChannelData(c).slice(parts[p], parts[p + 1])));
            }
            await node.schedule({ active: true, input: 0, output: 0.2, rate: tempo, semitones, formantCompensation: true });
            return (await offline.startRendering()).getChannelData(0);
        };
        const joins = [];
        for (const [semitones, tempo] of [[0, 1], [3, 0.8], [-2, 1.25]]) {
            const end = Math.min(drums.length, Math.ceil(frames * tempo) + 2 * rate);
            const one = await render([0, end], semitones, tempo);
            const two = await render([0, split, end], semitones, tempo);
            let worst = 0;
            let loudest = 0;
            for (let i = 0; i < one.length; i++) {
                worst = Math.max(worst, Math.abs(one[i] - two[i]));
                loudest = Math.max(loudest, Math.abs(one[i]));
            }
            joins.push({ semitones, tempo: tempo * 100, worst, loudest });
        }
        return { stems: STEMS.map(s => s.id), onsets, apart, peak, frames: first.length * 16384,
            rate, played: currentPosition() || player.offset, joins, split: split / rate };
    } finally {
        window.fetch = real;
        window.loadTab = realLoadTab;
    }
})(%s, %s)
"""

# Runs in the page: is the head of each stem, decoded alone, the whole file's start?
HEADS = """
(async (bytes) => {
    ensureAudio();
    const context = player.context;
    const rows = [];
    for (const song of songs.filter(s => s.key)) {
        const answer = await postApi('/api/preview', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key: song.key, semitones: 0, tempo: 100 }),
        });
        if (!answer.ok) continue;
        const data = await answer.json();
        const row = { title: song.title, same: 0, of: 0, seconds: Infinity, worst: 0 };
        for (const stem of STEMS) {
            const url = data.stems[stem.id];
            const whole = await context.decodeAudioData(await (await fetch(url)).arrayBuffer());
            let head;
            try {
                const part = await fetch(url, { headers: { Range: `bytes=0-${bytes - 1}` } });
                head = await context.decodeAudioData(await part.arrayBuffer());
            } catch {
                row.of += 1;
                row.seconds = 0;
                continue;
            }
            // The last frames of a cut file may be short of bits: they are not used.
            const length = Math.min(whole.length, head.length - 4608);
            let worst = 0;
            for (let c = 0; c < whole.numberOfChannels; c++) {
                const a = whole.getChannelData(c);
                const b = head.getChannelData(c);
                for (let i = 0; i < length; i++) worst = Math.max(worst, Math.abs(a[i] - b[i]));
            }
            row.of += 1;
            if (worst === 0 && length > 0) row.same += 1;
            row.worst = Math.max(row.worst, worst);
            row.seconds = Math.min(row.seconds, Math.max(0, length) / whole.sampleRate);
        }
        rows.push(row);
    }
    return rows;
})(%s)
"""


class Page:
    """A headless Chrome tab driven over the DevTools protocol."""

    def __init__(self, url):
        self.profile = tempfile.TemporaryDirectory(
            prefix="bench-play-", ignore_cleanup_errors=True
        )
        self.process = subprocess.Popen(
            [
                BROWSER, "--headless=new", "--remote-debugging-port=0",
                "--remote-allow-origins=*", f"--user-data-dir={self.profile.name}",
                "--no-first-run", "--disable-gpu", "--mute-audio",
                "--autoplay-policy=no-user-gesture-required", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        port_file = Path(self.profile.name) / "DevToolsActivePort"
        for _ in range(200):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.05)
        port = port_file.read_text().split()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list") as answer:
            targets = json.load(answer)
        target = next(t for t in targets if t["type"] == "page")
        self.socket = Client.connect(target["webSocketDebuggerUrl"])
        self.sent = 0
        self.call("Page.enable")
        self.call("Page.navigate", url=url)
        for _ in range(400):
            if self.run("typeof songs !== 'undefined' && songs.some(s => s.key)"):
                return
            time.sleep(0.05)
        raise SystemExit(f"No separated songs listed at {url}")

    def call(self, method, **params):
        self.sent += 1
        self.socket.send(
            json.dumps({"id": self.sent, "method": method, "params": params})
        )
        while True:
            message = json.loads(self.socket.receive())
            if message.get("id") == self.sent:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message["result"]

    def run(self, expression):
        result = self.call(
            "Runtime.evaluate",
            expression=expression,
            awaitPromise=True,
            returnByValue=True,
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise RuntimeError(
                details.get("exception", {}).get("description") or details["text"]
            )
        return result["result"].get("value")

    def play(self, key):
        return self.run(PLAY % json.dumps(key))

    def close(self):
        try:
            self.socket.close()
        finally:
            self.process.kill()
            self.process.wait()
            self.profile.cleanup()


def find_songs(page, wanted, other):
    listed = page.run("songs.filter(s => s.key).map(s => [s.key, s.title])")

    def pick(text):
        text = text.lower()
        found = [s for s in listed if s[0].startswith(text) or text in s[1].lower()]
        if not found:
            raise SystemExit(f"No song matches {text!r}")
        return found[0]

    song = pick(wanted)
    if other:
        return song, pick(other)
    # Any other real song: synthetic test songs last a few seconds.
    rest = [s for s in listed if s[0] != song[0]]
    if not rest:
        raise SystemExit("The warm case needs a second song in the library")
    return song, max(rest, key=lambda s: s[0].startswith("y"))


def table(cases):
    print(f"{'ms after the click':<20}" + "".join(f"{name:>22}" for name in cases))
    for stage in STAGES:
        cells = []
        for runs in cases.values():
            values = [run[stage] for run in runs if stage in run]
            if not values:
                cells.append(f"{'-':>22}")
                continue
            spread = f"({min(values):.0f}-{max(values):.0f})"
            cells.append(f"{statistics.median(values):>10.0f} {spread:<11}")
        print(f"{stage:<20}" + "".join(cells))


def bench(url, wanted, other, runs):
    page = Page(url)
    song, another = find_songs(page, wanted, other)
    page.close()
    print(f"Song: {song[1]}   (other: {another[1]})   {runs} runs, median (range)")
    cases = {"cold": [], "warm": [], "again": []}
    for n in range(runs):
        print(f"  run {n + 1}/{runs}...", file=sys.stderr, flush=True)
        page = Page(url)
        cases["cold"].append(page.play(song[0]))
        page.close()
        page = Page(url)
        page.play(another[0])
        cases["warm"].append(page.play(song[0]))
        page.play(another[0])
        cases["again"].append(page.play(song[0]))
        page.close()
    table(cases)


def sync(url, wanted, seconds):
    page = Page(url)
    song, _ = find_songs(page, wanted, wanted)
    found = page.run(SYNC % (json.dumps(song[0]), seconds))
    page.close()
    recorded = found["frames"] / found["rate"]
    print(f"Song: {song[1]}, its drums in all six strips, {recorded:.1f} s recorded")
    print(f"  played to {found['played']:.1f} s; peak {found['peak']:.3f}")
    reference = found["onsets"][0]
    for stem, onset, apart in zip(
        found["stems"], found["onsets"], found["apart"], strict=True
    ):
        print(
            f"  {stem:<8} starts {onset - reference:+d} samples from {found['stems'][0]}; "
            f"largest difference {apart:.2e}"
        )
    together = (
        len(set(found["onsets"])) == 1 and max(found["apart"]) == 0 and reference >= 0
    )
    print("  the six strips are identical" if together else "  THE STRIPS DIFFER")
    print(
        f"  rendered offline, one buffer against two joined at {found['split']:.1f} s:"
    )
    for join in found["joins"]:
        print(
            f"    {join['semitones']:+d} semitones, {join['tempo']:.0f}% tempo: "
            f"largest difference {join['worst']:.2e} (peak {join['loudest']:.3f})"
        )
    joined = all(join["worst"] == 0 and join["loudest"] > 0 for join in found["joins"])
    print("  the join leaves no trace" if joined else "  THE JOIN IS HEARD")
    return 0 if together and joined else 1


def heads(url, size):
    page = Page(url)
    rows = page.run(HEADS % size)
    page.close()
    same = sum(row["same"] for row in rows)
    total = sum(row["of"] for row in rows)
    for row in rows:
        flag = (
            "" if row["same"] == row["of"] else f"   DIFFERS (up to {row['worst']:.2e})"
        )
        print(
            f"  {row['same']}/{row['of']} stems, {row['seconds']:5.1f} s usable  {row['title'][:50]}{flag}"
        )
    print(
        f"{same}/{total} stems: the first {size >> 10} KB decoded alone match the whole file"
    )
    return 0 if same == total else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "song", nargs="?", default="", help="part of a title, or the start of a key"
    )
    parser.add_argument("--url", default="http://localhost:5001")
    parser.add_argument(
        "--other", help="the song played before the warm case (default: any)"
    )
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument(
        "--sync", action="store_true", help="check the six stems play together"
    )
    parser.add_argument(
        "--seconds", type=float, default=16, help="how long --sync records"
    )
    parser.add_argument(
        "--heads", action="store_true", help="check every stem's head decodes alike"
    )
    parser.add_argument("--head-bytes", type=int, default=512 << 10)
    args = parser.parse_args()
    if not BROWSER:
        raise SystemExit("No Chrome or Edge found (set STEM_REMOVER_TEST_BROWSER)")
    if args.heads:
        return heads(args.url, args.head_bytes)
    if not args.song:
        parser.error("which song?")
    if args.sync:
        return sync(args.url, args.song, args.seconds)
    return bench(args.url, args.song, args.other, args.runs)


if __name__ == "__main__":
    sys.exit(main())
