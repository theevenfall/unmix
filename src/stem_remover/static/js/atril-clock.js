// The Atril's clock (docs/atril.md "The clock"): this page's offset to the server's.
//
// Positions cross the Wi-Fi as server times: the computer's page says when the song's
// start is heard, in server ms, and the tablet works out the position from its own
// clock plus its offset. Each side asks the server its time (Socket.IO "clock") and
// keeps, of its last samples, the one with the shortest round trip: half of it is
// the most it can be off by (Cristian's algorithm). Loaded by index.html and atril.html.

'use strict';

const ATRIL_CLOCK_SAMPLES = 8;     // kept, the best one used
const ATRIL_CLOCK_BURST = 5;       // asked at once on connecting
const ATRIL_CLOCK_EVERY_MS = 10000;
const ATRIL_CLOCK_TIMEOUT_MS = 2000;

class AtrilClock {
    constructor(socket) {
        this.socket = socket;
        this.samples = [];   // { offset, rtt } in ms
        this.timer = null;
    }

    // This page's clock, in ms: monotonic, on the same scale as Date.now().
    static local() {
        return performance.timeOrigin + performance.now();
    }

    // The server's time now, by the best sample; null before the first answer.
    now() {
        const best = this.best();
        return best ? AtrilClock.local() + best.offset : null;
    }

    // The local time of a server time.
    toLocal(serverMs) {
        const best = this.best();
        return best ? serverMs - best.offset : null;
    }

    best() {
        let best = null;
        for (const sample of this.samples) {
            if (!best || sample.rtt < best.rtt) best = sample;
        }
        return best;
    }

    // How far off it may be, in ms (half the best round trip), or null.
    uncertainty() {
        const best = this.best();
        return best ? best.rtt / 2 : null;
    }

    ask() {
        const sent = AtrilClock.local();
        this.socket.timeout(ATRIL_CLOCK_TIMEOUT_MS).emit('clock', (error, answer) => {
            const back = AtrilClock.local();
            if (error || !answer || !Number.isFinite(answer.server)) return;
            const rtt = back - sent;
            this.samples.push({ offset: answer.server - (sent + back) / 2, rtt });
            if (this.samples.length > ATRIL_CLOCK_SAMPLES) this.samples.shift();
        });
    }

    // On every (re)connection: a burst, then one now and then (clocks drift apart).
    start() {
        this.stop();
        this.samples = [];
        for (let i = 0; i < ATRIL_CLOCK_BURST; i++) setTimeout(() => this.ask(), i * 150);
        this.timer = setInterval(() => this.ask(), ATRIL_CLOCK_EVERY_MS);
    }

    stop() {
        clearInterval(this.timer);
        this.timer = null;
    }
}

// The song position heard at a server time, from a transport the computer sent
// (the same arithmetic as preview.js positionAt, over server time).
function atrilPositionAt(transport, serverMs) {
    if (!transport) return 0;
    const duration = Number(transport.duration) || 0;
    if (!transport.playing || !Number.isFinite(transport.origin)) {
        return Math.min(duration, Math.max(0, Number(transport.offset) || 0));
    }
    let position = Math.max(transport.play_from, (serverMs - transport.origin) / 1000 * transport.rate);
    const loop = transport.loop;
    if (loop && position >= loop.end && loop.end > loop.start) {
        position = loop.start + (position - loop.start) % (loop.end - loop.start);
    }
    return Math.min(duration, position);
}
