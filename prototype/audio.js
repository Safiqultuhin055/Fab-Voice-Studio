/* Audio engine for the prototype: decodes the pre-rendered clips, applies speed, pitch and loudness,
   joins paragraphs, and writes WAV, MP3, SRT and VTT. No server involved. */
{
  const RATE = 24000, off = new OfflineAudioContext(1, 1, RATE), cache = new Map();

  function decode(lang, voice, i) {
    const k = voice + i;
    if (!cache.has(k)) cache.set(k, off.decodeAudioData(Uint8Array.from(atob(FabClips[lang][voice][i].a), c => c.charCodeAt(0)).buffer).then(b => b.getChannelData(0)));
    return cache.get(k);
  }

  function resample(x, r) { // r > 1 raises pitch and shortens
    const y = new Float32Array(Math.floor(x.length / r));
    for (let i = 0; i < y.length; i++) { const p = i * r, a = p | 0, f = p - a; y[i] = x[a] * (1 - f) + (x[a + 1] || 0) * f; }
    return y;
  }

  function stretch(x, a) { // WSOLA: changes length by a, keeps pitch
    const N = 720, H = N / 2, S = 200, L = Math.floor(x.length * a), y = new Float32Array(L + N), last = Math.max(0, x.length - N - 1);
    const w = Float32Array.from({ length: N }, (_, i) => .5 - .5 * Math.cos(2 * Math.PI * i / N));
    let prev = 0;
    for (let o = 0; o < L; o += H) {
      let at = Math.min(last, Math.round(o / a));
      if (o) {
        let top = -Infinity, pick = at;
        for (let q = Math.max(0, at - S); q <= Math.min(last, at + S); q += 2) {
          let s = 0, e = 1e-6;
          for (let i = 0; i < H; i += 3) { const v = x[q + i]; s += v * (x[prev + H + i] || 0); e += v * v; }
          s /= Math.sqrt(e); if (s > top) { top = s; pick = q; }
        }
        at = pick;
      }
      for (let i = 0; i < N; i++) y[o + i] += (x[at + i] || 0) * w[i];
      prev = at;
    }
    return y.subarray(0, L);
  }

  // One paragraph in one voice. opt = {speed, ratio, lufs|null}. Word times come back in the new time base.
  async function render(lang, voice, i, { speed = 1, ratio = 1, lufs = null } = {}) {
    const c = FabClips[lang][voice][i], x = await decode(lang, voice, i);
    const t0 = Math.max(0, c.w[0][0] - .06), t1 = Math.min(x.length / RATE, c.w.at(-1)[1] + .12);
    let y = x.slice(t0 * RATE | 0, t1 * RATE | 0);
    if (Math.abs(ratio - 1) > .002) y = resample(y, ratio);
    if (Math.abs(ratio / speed - 1) > .004) y = stretch(y, ratio / speed);
    const g = lufs == null ? 1 : 10 ** ((lufs - c.lufs) / 20);
    const pcm = y.map(v => { v *= g; const a = Math.abs(v); return a < .85 ? v : Math.sign(v) * (.85 + .13 * Math.tanh((a - .85) / .13)); });
    return { pcm, dur: pcm.length / RATE, sync: c.sync, words: c.w.map(([a, b]) => [Math.max(0, a - t0) / speed, (b - t0) / speed]) };
  }

  function join(parts) { // parts: [{id, text, voice, take, pause}] -> one track with a timeline
    let n = 0; const line = [];
    for (const p of parts) { line.push({ id: p.id, text: p.text, voice: p.take.voice, sync: p.take.sync, s: n / RATE, e: n / RATE + p.take.dur, words: p.take.words.map(([a, b]) => [a + n / RATE, b + n / RATE]) }); p.at = n; n += p.take.pcm.length + Math.round(p.pause * RATE); }
    const lp = parts.at(-1); if (lp) n -= Math.round(lp.pause * RATE);
    const pcm = new Float32Array(Math.max(1, n));
    for (const p of parts) pcm.set(p.take.pcm, p.at);
    return { pcm, line, dur: n / RATE };
  }

  const i16 = f => Int16Array.from(f, v => Math.max(-1, Math.min(1, v)) * 32767);
  function wav(pcm) {
    const d = i16(pcm), h = new DataView(new ArrayBuffer(44)), s = (o, t) => [...t].forEach((c, i) => h.setUint8(o + i, c.charCodeAt(0)));
    s(0, 'RIFF'); h.setUint32(4, 36 + d.byteLength, true); s(8, 'WAVEfmt '); h.setUint32(16, 16, true); h.setUint16(20, 1, true); h.setUint16(22, 1, true);
    h.setUint32(24, RATE, true); h.setUint32(28, RATE * 2, true); h.setUint16(32, 2, true); h.setUint16(34, 16, true); s(36, 'data'); h.setUint32(40, d.byteLength, true);
    return new Blob([h, d], { type: 'audio/wav' });
  }
  async function mp3(pcm) {
    if (!window.lamejs) await new Promise((ok, no) => { const s = document.createElement('script'); s.src = 'https://cdnjs.cloudflare.com/ajax/libs/lamejs/1.2.1/lame.min.js'; s.onload = ok; s.onerror = () => no(new Error('The MP3 encoder needs internet. WAV works offline.')); document.head.append(s); });
    const enc = new lamejs.Mp3Encoder(1, RATE, 128), d = i16(pcm), out = [];
    for (let i = 0; i < d.length; i += 1152) { const b = enc.encodeBuffer(d.subarray(i, i + 1152)); if (b.length) out.push(b); }
    out.push(enc.flush()); return new Blob(out, { type: 'audio/mpeg' });
  }

  const seen = new Intl.Segmenter('bn', { granularity: 'grapheme' }), width = t => [...seen.segment(t)].length; // letters as the eye counts them
  function cues(line) { // one caption per sentence; long sentences split into even parts of at most 42 letters or 5 seconds
    const out = [];
    for (const p of line) {
      const raw = p.text.trim().split(/\s+/).map((t, i) => ({ t, s: p.words[i][0], e: p.words[i][1] })), sents = [[]];
      for (const w of raw) { sents.at(-1).push(w); if (/[।.?!][”"’']?$/.test(w.t)) sents.push([]); }
      for (const q of sents) {
        if (!q.length) continue;
        const text = l => l.map(w => w.t).join(' '), full = width(text(q)), n = p.sync === 'sentence' ? 1 : Math.max(Math.ceil(full / 42), Math.ceil((q.at(-1).e - q[0].s) / 5));
        let from = 0, got = 0, part = 0;
        q.forEach((w, i) => { got += width(w.t) + 1; const k = Math.floor(got / (full + 1) * n + 1e-9); if (k > part || i === q.length - 1) { const c = q.slice(from, i + 1); out.push({ s: c[0].s, e: w.e, text: text(c) }); from = i + 1; part = k; } });
      }
    }
    return out;
  }
  const stamp = (t, sep) => { const ms = Math.round(t * 1000), p = (n, l = 2) => String(n).padStart(l, '0'); return `${p(ms / 36e5 | 0)}:${p((ms / 6e4 | 0) % 60)}:${p((ms / 1e3 | 0) % 60)}${sep}${p(ms % 1000, 3)}`; };
  const srt = line => cues(line).map((c, i) => `${i + 1}\n${stamp(c.s, ',')} --> ${stamp(c.e, ',')}\n${c.text}\n`).join('\n');
  const vtt = line => 'WEBVTT\n\n' + cues(line).map(c => `${stamp(c.s, '.')} --> ${stamp(c.e, '.')}\n${c.text}\n`).join('\n');

  /* Playback: one source at a time, shared by the main track and voice previews. */
  let ctx, vol, src, started = 0, from = 0, token = 0; const P = { track: null, pos: 0, playing: false, preview: null, volume: .9, onchange() {} };
  function out() { if (!ctx) { ctx = new AudioContext(); vol = ctx.createGain(); vol.connect(ctx.destination); } vol.gain.value = P.volume; ctx.resume(); return ctx; }
  function start(pcm, at, done) {
    const c = out(), b = c.createBuffer(1, pcm.length, RATE); b.copyToChannel(pcm, 0);
    halt(); src = c.createBufferSource(); src.buffer = b; src.connect(vol); src.start(0, at); started = c.currentTime; from = at;
    const me = src; src.onended = () => { if (src === me) { src = null; done(); } };
  }
  function halt() { if (src) { const s = src; src = null; s.onended = null; try { s.stop(); } catch { } } }
  P.time = () => P.playing && src ? Math.min(P.track.dur, from + ctx.currentTime - started) : P.pos;
  P.load = t => { P.pause(); P.track = t; P.pos = 0; P.onchange(); };
  P.play = () => { if (!P.track) return; token++; P.preview = null; if (P.pos >= P.track.dur - .05) P.pos = 0; P.playing = true; start(P.track.pcm, P.pos, () => { P.playing = false; P.pos = 0; P.onchange(); }); P.onchange(); };
  P.pause = () => { token++; if (P.playing) P.pos = P.time(); P.playing = false; P.preview = null; halt(); P.onchange(); };
  P.seek = t => { if (!P.track) return; const on = P.playing; if (on) P.pause(); P.pos = Math.max(0, Math.min(P.track.dur, t)); on ? P.play() : P.onchange(); };
  P.setVolume = v => { P.volume = v; if (vol) vol.gain.value = v; };
  P.previews = async (ids, lang) => { // plays the same line in each voice, one after another
    P.pause(); out(); const my = token;
    for (const id of ids) {
      const r = await render(lang, id, 0, { lufs: -18 }); if (my !== token) return;
      P.preview = id; P.onchange();
      await new Promise(ok => start(r.pcm, 0, ok)); if (my !== token) return;
    }
    P.preview = null; P.onchange();
  };
  window.FabAudio = { RATE, render, join, wav, mp3, srt, vtt, cues, player: P, _dsp: { resample, stretch } };
}
