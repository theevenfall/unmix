// Links the page and the server must judge alike: [what was pasted, canonical
// link or null for "not a YouTube video"]. The browser harness checks
// app.js's canonicalYouTubeUrl against these, and tests/test_contract.py
// checks schemas.youtube_video_url against this same list, so the two can't
// drift apart again. Keep it valid JSON between "= " and the closing "];".
window.CONTRACT_LINKS = [
  ["https://www.youtube.com/watch?v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://youtu.be/EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["youtu.be/EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["www.youtube.com/watch?v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["youtube.com/watch?v=EvenfallW00&t=42", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["http://m.youtube.com/watch?v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://music.youtube.com/watch?v=EvenfallW00&list=RD", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://www.youtube.com/shorts/EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://youtu.be/EvenfallW00?si=abc", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["http://youtube.com/watch?v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://m.youtube.com/watch?v=EvenfallW00&t=30", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["https://www.youtube.com/watch?list=PL1&v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["HTTPS://WWW.YOUTUBE.COM/watch?v=EvenfallW00", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["  https://youtu.be/EvenfallW00  ", "https://www.youtube.com/watch?v=EvenfallW00"],
  ["", null],
  ["ytsearch5:never gonna give you up", null],
  ["javascript:alert(1)", null],
  ["ftp://youtu.be/EvenfallW00", null],
  ["file:///C:/Windows/win.ini", null],
  ["https://youtube.com.attacker.example/watch?v=EvenfallW00", null],
  ["https://attacker.example/watch?v=EvenfallW00", null],
  ["http://192.168.0.1/admin", null],
  ["ytsearch100:never gonna give you up", null],
  ["javascript:alert('EvenfallW00')", null],
  ["https://www.youtube.com/playlist?list=PL1", null],
  ["https://www.youtube.com/live/EvenfallW00", null],
  ["https://www.youtube.com/watch?v=short", null],
  ["https://youtu.be/EvenfallW00/", null],
  ["https://youtu.be/", null]
];

// Limits and ranges app.js repeats from the server, by app.js's names; the
// server's own names are mapped in tests/test_contract.py. Valid JSON.
window.CONTRACT_CONSTANTS = {
  "MAX_SONGS": 20,
  "SEMITONES_MIN": -5,
  "SEMITONES_MAX": 5,
  "TEMPO_MIN": 25,
  "TEMPO_MAX": 200,
  "TEMPO_STEP": 1,
  "GAIN_MIN_DB": -60,
  "GAIN_MAX_DB": 12,
  "STEM_RATE": 44100,
  "MIN_SECTION_SECONDS": 0.5,
  "SERVER_STEM_ORDER": ["vocals", "drums", "bass", "guitar", "piano", "other"],
  "FORMATS": ["mp3", "wav", "flac"],
  "CHORD_QUALITIES": ["maj", "min", "5"],
  "CACHE_GB_MIN": 1,
  "CACHE_GB_MAX": 1000,
  "SONG_NAME_MAX": 200,
  "TAB_CHORD_INTERVALS": {"maj": [0, 4, 7], "min": [0, 3, 7], "5": [0, 7]},
  "EXPORT_MAX_CLICKS": 20000,
  "UNPITCHED": ["drums"],
  "TAB_CHORD_NOTES": {"maj": [0, 4, 7], "min": [0, 3, 7], "5": [0, 7], "7": [0, 4, 7, 10], "min7": [0, 3, 7, 10],
                      "maj7": [0, 4, 7, 11], "sus2": [0, 2, 7], "sus4": [0, 5, 7], "dim": [0, 3, 6]},
  "ATRIL_COMMANDS": ["click", "click_db", "click_note", "count_in", "gain", "listen", "loop", "master", "mute", "next", "pause", "play", "playlist_add", "playlist_clear", "playlist_load", "playlist_move", "playlist_play", "playlist_remove", "practice", "previous", "seek", "semitones", "skip", "solo", "tempo", "toggle"],
  "PRACTICE_STEMS": ["guitar", "bass", "drums", "vocals", "piano"],
  "PLAYLIST_MAX": 200,
  "LIST_NAME_MAX": 60,
  "CLICK_NOTES": ["sixteenth", "eighth", "quarter", "half", "whole"],
  "CLICK_MODS": ["", "dotted", "triplet"]
};

// What a result is called: [settings, mode, the name after the song's title].
// app.js's resultSuffix predicts it; the server builds it (MixPlan.suffix,
// pitch.label, audio.section_label). Valid JSON between "= " and "];".
window.CONTRACT_NAMES = [
  [{"exclude": ["vocals"], "gains": {}, "semitones": 0, "tempo": 100, "section": null}, "mix", "NO VOCALS"],
  [{"exclude": ["guitar", "bass"], "gains": {}, "semitones": 0, "tempo": 100, "section": null}, "mix", "NO BASS+GUITAR"],
  [{"exclude": ["vocals", "drums", "bass", "guitar", "other"], "gains": {}, "semitones": 0, "tempo": 100, "section": null}, "mix", "SOLO PIANO"],
  [{"exclude": [], "gains": {"bass": -6}, "semitones": 0, "tempo": 100, "section": null}, "mix", "REMIX"],
  [{"exclude": ["vocals"], "gains": {"bass": 3}, "semitones": 2, "tempo": 100, "section": null}, "mix", "NO VOCALS PITCH +2"],
  [{"exclude": [], "gains": {}, "semitones": 0, "tempo": 85, "section": null}, "mix", "TEMPO 85%"],
  [{"exclude": ["vocals"], "gains": {}, "semitones": -3, "tempo": 85, "section": [65, 76.9]}, "mix", "NO VOCALS PITCH -3 TEMPO 85% LOOP 1.05-1.16"],
  [{"exclude": ["vocals"], "gains": {}, "semitones": 1, "tempo": 100, "section": null}, "stems", "STEMS PITCH +1"],
  [{"exclude": [], "gains": {}, "semitones": 0, "tempo": 100, "section": [0, 9.5]}, "stems", "STEMS LOOP 0.00-0.09"]
];

// unMIX Equalizer's curve, as eq-math.js (harness) and inserts.py (test_contract.py)
// compute it: [settings, [[Hz, dB], ...]] at 44.1 kHz, dB with OUTPUT. Valid JSON.
window.CONTRACT_EQ = [[{"hp_on": true, "hp_freq": 80, "hp_q": 0.71, "hp_slope": 24, "lp_on": false, "lp_freq": 18000, "lp_q": 0.71, "lp_slope": 24, "output": 0, "b1_on": true, "b1_type": "lowshelf", "b1_freq": 100, "b1_gain": 0, "b1_q": 0.71, "b2_on": true, "b2_type": "bell", "b2_freq": 250, "b2_gain": 0, "b2_q": 1, "b3_on": true, "b3_type": "bell", "b3_freq": 1000, "b3_gain": 6, "b3_q": 1, "b4_on": true, "b4_type": "bell", "b4_freq": 3500, "b4_gain": 0, "b4_q": 1, "b5_on": true, "b5_type": "highshelf", "b5_freq": 10000, "b5_gain": 0, "b5_q": 0.71}, [[40, -24.081634], [80, -2.933106], [200, 0.268537], [1000, 6.000134], [3000, 0.77839], [5000, 0.267505], [12000, 0.047088], [18000, 0.024886]]], [{"hp_on": false, "hp_freq": 30, "hp_q": 0.71, "hp_slope": 24, "lp_on": false, "lp_freq": 18000, "lp_q": 0.71, "lp_slope": 24, "output": 0, "b1_on": true, "b1_type": "lowshelf", "b1_freq": 100, "b1_gain": 4, "b1_q": 0.71, "b2_on": true, "b2_type": "bell", "b2_freq": 250, "b2_gain": 0, "b2_q": 1, "b3_on": true, "b3_type": "bell", "b3_freq": 1000, "b3_gain": 0, "b3_q": 1, "b4_on": true, "b4_type": "bell", "b4_freq": 3500, "b4_gain": 0, "b4_q": 1, "b5_on": true, "b5_type": "bell", "b5_freq": 12000, "b5_gain": -9, "b5_q": 2}, [[40, 3.901689], [80, 2.83158], [200, 0.234638], [1000, -0.019659], [3000, -0.193723], [5000, -0.642918], [12000, -9.000001], [18000, -2.949499]]], [{"hp_on": true, "hp_freq": 200, "hp_q": 0.71, "hp_slope": 6, "lp_on": true, "lp_freq": 5000, "lp_q": 2, "lp_slope": 48, "output": 0, "b1_on": true, "b1_type": "lowshelf", "b1_freq": 100, "b1_gain": 0, "b1_q": 0.71, "b2_on": true, "b2_type": "bell", "b2_freq": 250, "b2_gain": 0, "b2_q": 1, "b3_on": true, "b3_type": "bell", "b3_freq": 1000, "b3_gain": 0, "b3_q": 1, "b4_on": true, "b4_type": "notch", "b4_freq": 3000, "b4_gain": 0, "b4_q": 8, "b5_on": true, "b5_type": "highshelf", "b5_freq": 10000, "b5_gain": 0, "b5_q": 0.71}, [[40, -14.150251], [80, -8.603706], [200, -3.009677], [1000, -0.154244], [3000, -299.54816], [5000, 5.961509], [12000, -60.353437], [18000, -85.357346]]], [{"hp_on": true, "hp_freq": 60, "hp_q": 3, "hp_slope": 12, "lp_on": false, "lp_freq": 18000, "lp_q": 0.71, "lp_slope": 24, "output": -3, "b1_on": true, "b1_type": "lowshelf", "b1_freq": 100, "b1_gain": 0, "b1_q": 0.71, "b2_on": true, "b2_type": "bandpass", "b2_freq": 800, "b2_gain": 0, "b2_q": 1.5, "b3_on": true, "b3_type": "bell", "b3_freq": 1000, "b3_gain": 0, "b3_q": 1, "b4_on": true, "b4_type": "bell", "b4_freq": 3500, "b4_gain": 0, "b4_q": 1, "b5_on": true, "b5_type": "highshelf", "b5_freq": 10000, "b5_gain": 0, "b5_q": 0.71}, [[40, -35.108307], [80, -20.500909], [200, -17.37054], [1000, -4.600918], [3000, -17.514152], [5000, -22.260201], [12000, -29.843372], [18000, -32.615502]]]];
