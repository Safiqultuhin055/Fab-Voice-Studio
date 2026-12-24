/* Fab Voice Studio prototype: views and state. Audio lives in audio.js, Bangla reading rules in normalize.js. */
{
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const A = FabAudio, P = A.player, V = Object.fromEntries(FabVoices.map(v => [v.id, v]));
  const time = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
  const uid = () => 'p' + Math.random().toString(36).slice(2, 9);
  const PATH = {
    studio: 'M5 4h9l5 5v11H5zM9 12h7M9 16h5', voices: 'M4 10v4M8 6v12M12 9v6M16 4v16M20 10v4', library: 'M4 5h16M4 12h16M4 19h10', words: 'M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2zM9 9h6M9 13h4',
    settings: 'M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4', play: 'M7 4.5v15l12-7.5z', pause: 'M7 5h3v14H7zM14 5h3v14h-3z', prev: 'M18 6l-8 6 8 6zM6 6v12', next: 'M6 6l8 6-8 6zM18 6v12',
    vol: 'M4 9.5v5h3.5L12 18V6L7.5 9.5zM16 9a4 4 0 0 1 0 6', again: 'M19 12a7 7 0 1 1-2.2-5.1M19 4v4h-4', bin: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13', heart: 'M12 20C5 15 3 12 3 8.8A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 9 1.8C21 12 19 15 12 20z',
    left: 'M14 6l-6 6 6 6', right: 'M10 6l6 6-6 6', x: 'M6 6l12 12M18 6L6 18', plus: 'M12 5v14M5 12h14', minus: 'M5 12h14', stop: 'M7 7h10v10H7z', save: 'M12 4v11M7 11l5 5 5-5M5 20h14'
  };
  const ic = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${PATH[n]}"/></svg>`;
  const vp = v => { const n = 9, w = Math.floor(v.print.length / n), h = Array.from({ length: n }, (_, i) => Math.max(...v.print.slice(i * w, i * w + w))); return `<svg viewBox="0 0 44 44" class="vp ${v.hz < 145 ? 'low' : v.hz < 200 ? 'mid' : 'high'}" aria-hidden="true"><path d="M6 10h32"/><path d="${h.map((k, i) => `M${8 + i * 3.5} 10v${2 + k * .24}`).join('')}"/></svg>`; };

  /* What each engine can really do. The settings panel is drawn from this table and nothing else. */
  const ENG = {
    edge: { name: 'Edge TTS', model: 'Microsoft neural voices', net: true, langs: ['bn', 'en'], speed: [.5, 1.5], pitch: 40 },
    piper: { name: 'Piper', model: 'Piper 1.9, on this PC', net: false, langs: ['bn', 'en'], speed: [.6, 1.6], pitch: 0 },
    eleven: { name: 'ElevenLabs', net: true }
  };
  const MODELS = {
    eleven_v4: { name: 'Eleven v4', bn: true, ctl: ['stability', 'similarity'], no: 'Speed and Style sliders are not offered by this model. Use delivery tags such as [whispers] or [sighs] in the script.' },
    eleven_multilingual_v2: { name: 'Eleven Multilingual v2', bn: false, ctl: ['stability', 'similarity', 'style', 'speed'], no: 'No Bangla in this model, so it is blocked for Bangla scripts.' },
    eleven_flash_v2_5: { name: 'Eleven Flash v2.5', bn: false, ctl: ['stability', 'similarity', 'speed'], no: 'No Bangla in this model, so it is blocked for Bangla scripts.' }
  };
  const PRESETS = {
    Documentary: { speed: .94, hz: -6, gap: .9 }, News: { speed: 1.06, hz: 0, gap: .4 }, Storyteller: { speed: .88, hz: 0, gap: 1.2 }, Corporate: { speed: 1, hz: 0, gap: .6 },
    Teacher: { speed: .92, hz: 4, gap: .8 }, 'Social media': { speed: 1.15, hz: 6, gap: .3 }, Advertisement: { speed: 1.1, hz: 3, gap: .3 }
  };
  const TARGETS = { '-14': 'YouTube, −14 LUFS', '-16': 'Podcast, −16 LUFS', '-23': 'Broadcast, −23 LUFS', off: 'Off, leave as rendered' };

  const doc = l => ({ title: FabSamples[l].title, blocks: FabSamples[l].paras.map(text => ({ id: uid(), text, voice: null, gap: .9 })) });
  const fresh = () => ({
    view: 'studio', lang: 'bn', docs: { bn: doc('bn'), en: doc('en') }, voice: { bn: 'bn-BD-PradeepNeural', en: 'en-US-ChristopherNeural' }, preset: 'Documentary', speed: .94, hz: -6, target: '-16',
    mode: 'hybrid', down: false, rule: 'ask', reads: true, mine: {}, fav: ['bn-BD-PradeepNeural'], dict: [['AI', 'এআই'], ['BRTC', 'বিআরটিসি'], ['DBL', 'ডিবিএল']], tryit: 'মো. রহমান ১৬/১২/১৯৭১ তারিখে জন্ম নেন। টিকিটের দাম ৳১,২৫০, ছাড় ১৫%। AI ব্যবহার করেছেন ৩.৫ লাখ মানুষ।',
    theme: 'system', eleven: { model: 'eleven_v4', stability: 50, similarity: 75, style: 0, speed: 1 }
  });
  const KEY = 'fab-voice-studio-2', S = fresh(), UI = { eleven: false, tab: 'voice', q: '', lang: '', gender: '', engine: '', sort: 'name', cmp: [], busy: false, stop: false, lq: '', ll: '', hist: [], pick: null };
  const dehydrate = () => JSON.parse(JSON.stringify(S, (k, v) => k === 'takes' || k === 'take' || k === 'pin' ? undefined : v));
  const hydrate = o => { if (o?.docs?.bn?.blocks?.length && o.docs.en?.blocks?.length) for (const k in S) if (k in o) S[k] = o[k]; if (!V[S.voice.bn] || !V[S.voice.en]) S.voice = fresh().voice; };
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(dehydrate())); } catch { } };

  const D = () => S.docs[S.lang], vid = b => b.voice || S.voice[S.lang], cur = () => V[S.voice[S.lang]];
  const usable = v => v.engine === 'piper' ? S.mode !== 'online' : S.mode !== 'offline' && !S.down;
  const why = v => usable(v) ? '' : v.engine === 'piper' ? 'Mode is set to online only.' : S.mode === 'offline' ? 'Mode is set to offline only.' : 'Edge TTS can’t be reached.';
  const nearest = (v, ok = usable) => FabVoices.filter(x => x.lang === v.lang && x.id !== v.id && ok(x)).sort((a, b) => Math.abs(a.hz - v.hz) - Math.abs(b.hz - v.hz))[0];
  const dict = () => Object.fromEntries(S.dict.filter(d => d[0] && d[1]));
  const toks = (t, l = S.lang) => FabNormalize.tokens(t, dict(), l);
  const clip = b => FabSamples[S.lang].paras.findIndex(p => p.normalize('NFC') === b.text.trim().normalize('NFC')) + 1;
  const opts = v => ({ speed: S.speed, hz: ENG[v.engine].pitch ? S.hz : 0, lufs: S.target === 'off' ? null : +S.target });
  const key = b => JSON.stringify([b.text.trim(), vid(b), opts(V[vid(b)])]);
  const take = b => b.takes?.[b.take], fits = b => take(b)?.text === b.text.trim(), stale = b => !fits(b) || (!b.pin && take(b).key !== key(b));
  const paint = () => new Promise(r => { const id = setTimeout(r, 60); requestAnimationFrame(() => { clearTimeout(id); setTimeout(r); }); });

  let tt; function toast(msg, label, fn) { const t = $('#toast'); t.innerHTML = `<span>${esc(msg)}</span>${label ? `<button>${esc(label)}</button>` : ''}`; if (fn) $('button', t).onclick = () => { t.innerHTML = ''; fn(); }; clearTimeout(tt); tt = setTimeout(() => t.innerHTML = '', label ? 8000 : 4500); }

  /* ---------- Studio ---------- */
  function blockMeta(b) {
    const t = take(b), v = V[vid(b)], n = b.takes?.length || 0, noclip = b.text.trim() && !clip(b);
    const st = b.making ? ['', 'Generating…'] : !b.text.trim() ? ['', 'Empty'] : noclip ? ['old', 'No recorded audio for this text'] : !t ? ['', 'Not generated'] : !fits(b) ? ['old', 'Text changed, needs a new take'] : stale(b) ? ['old', 'Settings changed, needs a new take'] : ['ok', `Ready, ${time(t.dur)}`];
    return `<span>${esc((fits(b) && !stale(b) ? V[t.voice] : v).name)}</span><span class="st ${st[0]}">${st[1]}</span>
      ${n > 1 ? `<span class="take"><button class="ib" data-a="take" data-d="-1" aria-label="Earlier take" ${b.take ? '' : 'disabled'}>${ic('left')}</button>Take ${b.take + 1} of ${n}<button class="ib" data-a="take" data-d="1" aria-label="Later take" ${b.take < n - 1 ? '' : 'disabled'}>${ic('right')}</button></span>` : ''}
      ${noclip ? `<button class="btn sm" data-a="browser">Hear a browser voice</button>` : ''}
      <span class="r"><button class="ib" data-a="regen" aria-label="New take of this paragraph" title="New take">${ic('again')}</button><button class="ib" data-a="del" aria-label="Delete paragraph" title="Delete">${ic('bin')}</button></span>`;
  }
  const reads = b => { const x = toks(b.text).filter(t => t.rule); return x.length && S.reads ? x.map(t => `<span>${esc(t.raw.replace(/[।,;]+$/, ''))} is read as <b lang="${S.lang}">${esc(t.spoken.replace(/[।,;]+$/, ''))}</b></span>`).join('') : ''; };
  const mirror = b => { let i = 0; return b.text.trim().split(/(\s+)/).map(w => /^\s*$/.test(w) ? w : `<span data-w="${i++}">${esc(w)}</span>`).join(''); };
  const blockHTML = (b, i) => `<article class="block" data-id="${b.id}">
      <button class="vp" data-a="who" aria-label="Voice for paragraph ${i + 1}: ${esc(V[vid(b)].name)}. Change" title="Change voice for this paragraph">${vp(V[vid(b)])}</button>
      <div><div class="txt"><textarea id="t-${b.id}" rows="1" lang="${S.lang}" aria-label="Paragraph ${i + 1}" placeholder="${S.lang === 'bn' ? 'এখানে লিখুন' : 'Write here'}">${esc(b.text)}</textarea><div class="mirror" lang="${S.lang}" aria-hidden="true">${mirror(b)}</div></div>
      <div class="reads">${reads(b)}</div><div class="meta">${blockMeta(b)}</div></div></article>
      ${i < D().blocks.length - 1 ? `<div class="gap" data-id="${b.id}"><button class="ib" data-a="gap" data-d="-1" aria-label="Shorter pause">${ic('minus')}</button><span>${b.gap.toFixed(1)} s pause</span><button class="ib" data-a="gap" data-d="1" aria-label="Longer pause">${ic('plus')}</button></div>` : ''}`;

  function banner() {
    const bad = [...new Set(D().blocks.map(vid))].map(i => V[i]).find(v => !usable(v)); if (!bad) return '';
    const alt = S.rule === 'ask' ? nearest(bad) : null;
    return `<div class="note" role="alert"><p><b>${esc(bad.name)} can’t speak right now.</b> ${why(bad)} ${alt ? `${esc(alt.name)} is the closest voice available (${alt.hz} Hz against ${bad.hz} Hz), but it will sound like a different person.` : ''}</p>${alt ? `<button class="btn sm go" data-a="swap" data-from="${bad.id}" data-to="${alt.id}">Use ${esc(alt.name)}</button>` : ''}<button class="btn sm" data-a="gomode">${S.mode === 'hybrid' ? 'Turn the internet back on' : 'Go back to Hybrid'}</button></div>`;
  }
  function footer() {
    const bl = D().blocks.filter(b => b.text.trim()), todo = bl.filter(b => stale(b) && clip(b)), chars = bl.reduce((n, b) => n + [...b.text].length, 0), est = bl.reduce((n, b) => n + (fits(b) ? take(b).dur : [...b.text].length / 13 / S.speed) + b.gap, 0);
    const block = UI.eleven ? 'Connect ElevenLabs first' : bl.some(b => !usable(V[vid(b)])) ? 'Voice not available' : '';
    const label = UI.busy ? 'Stop' : block || (!todo.length ? 'Up to date' : todo.length === bl.length ? 'Generate speech' : `Generate ${todo.length} changed`);
    return `<div class="n"><b>${chars.toLocaleString('en')}</b> characters, about <b>${time(est)}</b> of audio</div>
      <label class="chk"><input type="checkbox" id="reads" ${S.reads ? 'checked' : ''}>Show how numbers are read</label>
      <button class="btn" data-a="add">${ic('plus')}Paragraph</button>
      <button class="btn go" data-a="gen" title="Ctrl + Enter" ${!UI.busy && (block || !todo.length) ? 'disabled' : ''}>${UI.busy ? ic('stop') : ''}${label}</button>`;
  }
  const slider = (id, label, val, min, max, step, show, note = '') => `<div class="f"><label for="${id}">${label}<output id="${id}-o">${show}</output></label><input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${val}">${note ? `<small>${note}</small>` : ''}</div>`;
  const hzs = n => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n) + ' Hz';

  function side() {
    const v = cur(), e = UI.eleven ? 'eleven' : v.engine, C = ENG[e], all = { ...PRESETS, ...S.mine };
    const tabs = `<div class="seg" role="tablist"><button role="tab" aria-selected="${UI.tab === 'voice'}" data-a="tab" data-t="voice">Voice</button><button role="tab" aria-selected="${UI.tab === 'hist'}" data-a="tab" data-t="hist">History</button></div>`;
    if (UI.tab === 'hist') return tabs + (UI.hist.length ? UI.hist.map(h => `<button class="vcard" data-a="hload" data-id="${h.id}">${vp(V[h.track.line[0].voice])}<span><b lang="${h.lang}">${esc(h.name)}</b><span class="quiet">${esc(h.voices)}<br>${time(h.track.dur)}, ${h.at}</span></span></button>`).join('') : '<p class="quiet">Generated audio shows up here.</p>');
    const seg = `<div class="f"><span>Engine</span><div class="seg">${Object.entries(ENG).map(([k, x]) => `<button data-a="engine" data-e="${k}" aria-pressed="${k === e}">${x.name}</button>`).join('')}</div></div>`;
    if (UI.eleven) {
      const x = S.eleven, m = MODELS[x.model], sl = { stability: ['Stability', 0, 100, 1, n => n + '%'], similarity: ['Similarity', 0, 100, 1, n => n + '%'], style: ['Style', 0, 100, 1, n => n + '%'], speed: ['Speed', .7, 1.2, .01, n => (+n).toFixed(2) + '×'] };
      return tabs + seg + `<div class="note" style="margin:0"><p>Not connected. The app lists your own ElevenLabs voices after you add an API key. This prototype never asks for one.</p></div>
        <div class="f"><label for="em">Model</label><select id="em">${Object.entries(MODELS).map(([k, y]) => `<option value="${k}" ${k === x.model ? 'selected' : ''}>${y.name}${y.bn ? '' : ' (no Bangla)'}</option>`).join('')}</select></div>
        ${m.ctl.map(k => slider('e-' + k, sl[k][0], x[k], sl[k][1], sl[k][2], sl[k][3], sl[k][4](x[k]))).join('')}<p class="quiet">${m.no}</p>`;
    }
    return tabs + `<button class="vcard" data-a="pick">${vp(v)}<span><b>${esc(v.name)}</b><span class="quiet">${esc([v.region, v.gender].filter(Boolean).join(', ') || 'Region and gender not stated')}<br>${v.hz} Hz, ${C.net ? 'online' : 'offline'}</span></span>${ic('right')}</button>` + seg +
      `<div class="f"><label for="preset">Preset</label><div class="row"><select id="preset">${Object.keys(all).map(k => `<option ${k === S.preset ? 'selected' : ''}>${esc(k)}</option>`).join('')}<option value="" ${S.preset ? '' : 'selected'}>Custom</option></select>${S.preset ? '' : '<button class="btn" data-a="savepreset">Save</button>'}</div></div>` +
      slider('speed', 'Speed', S.speed, C.speed[0], C.speed[1], .01, S.speed.toFixed(2) + '×') +
      (C.pitch ? slider('hz', 'Pitch', S.hz, -C.pitch, C.pitch, 1, hzs(S.hz)) : `<p class="quiet">Piper has no pitch control. Pick a voice with the pitch you want: each one shows its measured pitch.</p>`) +
      `<div class="f"><label for="target">Loudness</label><select id="target">${Object.entries(TARGETS).map(([k, x]) => `<option value="${k}" ${k === S.target ? 'selected' : ''}>${x}</option>`).join('')}</select><small>${S.target === 'off' ? 'Raw clips differ by up to 10 LUFS, so mixed voices will jump in volume.' : 'Every voice is levelled to the same target.'}</small></div>
      <p class="quiet">${esc(v.rights)}</p>`;
  }
  function studio() {
    return `<div class="studio"><header class="top"><input class="title" type="text" id="title" aria-label="Script name" lang="${S.lang}" value="${esc(D().title)}">
      <div class="seg" role="group" aria-label="Script language"><button data-a="lang" data-l="bn" lang="bn" aria-pressed="${S.lang === 'bn'}">বাংলা</button><button data-a="lang" data-l="en" aria-pressed="${S.lang === 'en'}">English</button></div>
      <label class="mode"><i class="${S.down && S.mode !== 'offline' ? 'down' : ''}"></i><span class="sr">Mode</span><select id="mode">${[['hybrid', 'Hybrid'], ['online', 'Online only'], ['offline', 'Offline only']].map(([k, n]) => `<option value="${k}" ${k === S.mode ? 'selected' : ''}>${n}</option>`).join('')}</select></label></header>
      <section class="edit"><div class="sheet"><div id="banner">${banner()}</div><div id="blocks">${D().blocks.map(blockHTML).join('')}</div></div><footer class="foot">${footer()}</footer></section>
      <aside class="side" aria-label="Voice settings">${side()}</aside></div>`;
  }
  const grow = t => { t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; };
  const $b = id => $(`.block[data-id="${id}"]`);
  function soft() { // refresh everything around the text without touching the textareas
    if (S.view !== 'studio') return;
    $('#banner').innerHTML = banner(); $('.foot').innerHTML = footer();
    D().blocks.forEach(b => { const e = $b(b.id); if (!e) return; $('.meta', e).innerHTML = blockMeta(b); $('.reads', e).innerHTML = reads(b); $('.vp', e).innerHTML = vp(V[vid(b)]); e.classList.toggle('making', !!b.making); });
  }
  const panel = () => { const s = $('.side'); if (s) { const y = s.scrollTop; s.innerHTML = side(); s.scrollTop = y; } };
  const change = () => { soft(); save(); };

  /* ---------- Generation ---------- */
  function build(quiet) {
    const parts = D().blocks.filter(fits).map(b => ({ id: b.id, text: b.text.trim(), voice: take(b).voice, take: take(b), pause: b.gap }));
    if (!parts.length) { P.load(null); return null; }
    const t = A.join(parts); t.name = D().title; t.lang = S.lang; t.missing = D().blocks.filter(b => b.text.trim() && !fits(b)).length; if (!quiet) P.load(t); return t;
  }
  function log(t) { const names = [...new Set(t.line.map(l => V[l.voice].name))]; UI.hist.unshift({ id: uid(), name: t.name, lang: t.lang, track: t, voices: names.join(', '), at: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), day: new Date().toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' }), preset: S.preset || 'Custom', blocks: D().blocks.map(b => ({ text: b.text, voice: b.voice || S.voice[S.lang], gap: b.gap })) }); }
  async function make(b) {
    const i = clip(b), v = V[vid(b)]; if (!i) return false; const o = opts(v), k = key(b);
    const r = await A.render(S.lang, v.id, i, { speed: o.speed, ratio: (v.hz + o.hz) / v.hz, lufs: o.lufs });
    (b.takes ??= []).push({ ...r, voice: v.id, key: k, text: b.text.trim() }); b.take = b.takes.length - 1; b.pin = false; return true;
  }
  async function generate(list) {
    if (UI.busy) { UI.stop = true; return; }
    const lang = S.lang, todo = list.filter(b => b.text.trim() && usable(V[vid(b)])); if (!todo.length || UI.eleven) return;
    UI.busy = true; UI.stop = false; P.pause(); let made = 0, skip = 0;
    for (const b of todo) { if (UI.stop || S.lang !== lang) break; b.making = true; soft(); await paint(); try { (await make(b)) ? made++ : skip++; } catch (e) { toast('Could not generate a paragraph: ' + e.message); } b.making = false; }
    const stopped = UI.stop; UI.busy = false; if (S.lang !== lang) return render();
    if (made) { log(build()); panel(); }
    soft(); if (stopped) toast(`Stopped. ${made} paragraph${made === 1 ? '' : 's'} kept.`); else if (skip) toast('The prototype has recorded audio for the sample text only. The app will generate any text.'); else if (made) P.play();
  }
  function browserVoice(b) {
    const s = window.speechSynthesis; if (!s) return toast('This browser has no built-in voices.');
    const go = () => { const v = s.getVoices().find(x => x.lang.toLowerCase().startsWith(S.lang)); if (!v) return toast(S.lang === 'bn' ? 'This browser has no Bangla voice. Microsoft Edge has one built in.' : 'This browser has no English voice.'); P.pause(); s.cancel(); const u = new SpeechSynthesisUtterance(toks(b.text).map(t => t.spoken).join(' ')); u.voice = v; u.lang = v.lang; u.rate = S.speed; s.speak(u); toast(`Speaking with ${v.name}, a stand-in for your chosen voice.`); };
    s.getVoices().length ? go() : (s.onvoiceschanged = () => { s.onvoiceschanged = null; go(); }, s.getVoices(), setTimeout(() => { if (s.onvoiceschanged) { s.onvoiceschanged = null; go(); } }, 700));
  }

  /* ---------- Voices ---------- */
  function vrows(picking) {
    const q = UI.q.trim().toLowerCase(), lang = picking ? S.lang : UI.lang;
    const l = FabVoices.filter(v => (!lang || v.lang === lang) && (!UI.gender || (UI.gender === '?' ? !v.gender : v.gender === UI.gender)) && (!UI.engine || (UI.engine === 'fav' ? S.fav.includes(v.id) : v.engine === UI.engine)) && (!q || [v.name, v.region, v.gender, v.about, v.lang === 'bn' ? 'bangla bengali বাংলা' : 'english', ENG[v.engine].name].join(' ').toLowerCase().includes(q)));
    l.sort((a, b) => UI.sort === 'low' ? a.hz - b.hz : UI.sort === 'high' ? b.hz - a.hz : a.lang.localeCompare(b.lang) || a.engine.localeCompare(b.engine) || a.name.localeCompare(b.name));
    return l.length ? l.map(v => { const on = P.preview === v.id, u = picking && UI.pick !== '*' ? vid(D().blocks.find(b => b.id === UI.pick) || {}) === v.id : S.voice[v.lang] === v.id;
      return `<div class="v ${usable(v) ? '' : 'off'} ${on ? 'playing' : ''}" data-v="${v.id}">${vp(v)}<div><b>${esc(v.name)}</b> ${u ? '<span class="badge in">In use</span>' : ''}<div class="x">${v.lang === 'bn' ? 'Bangla' : 'English'}, ${esc([v.region, v.gender].filter(Boolean).join(', ') || 'region and gender not stated')}<br>${esc(v.about)}</div></div>
      <div class="x"><span class="badge">${ENG[v.engine].name}, ${ENG[v.engine].net ? 'online' : 'offline'}</span> ${v.hz} Hz<br>${esc(why(v) || v.rights)}</div>
      <div class="a"><button class="ib" data-a="hear" aria-label="${on ? 'Stop' : 'Hear'} ${esc(v.name)}">${ic(on ? 'stop' : 'play')}</button><button class="ib" data-a="fav" aria-pressed="${S.fav.includes(v.id)}" aria-label="Favourite ${esc(v.name)}">${ic('heart')}</button>
      ${picking ? '' : `<label class="chk" title="Compare"><input type="checkbox" data-a="cmp" id="c-${v.id}" ${UI.cmp.includes(v.id) ? 'checked' : ''}>Compare</label>`}<button class="btn sm ${u ? '' : 'go'}" data-a="use" ${u || !usable(v) ? 'disabled' : ''}>Use</button></div></div>`; }).join('') : `<p class="empty">No voice matches. <button class="btn sm" data-a="clearf">Clear filters</button></p>`;
  }
  const sel = (id, label, val, o) => `<label><span class="sr">${label}</span><select id="${id}" aria-label="${label}">${o.map(([k, n]) => `<option value="${k}" ${k === val ? 'selected' : ''}>${n}</option>`).join('')}</select></label>`;
  const filters = picking => `<div class="filters"><input type="search" id="vq" placeholder="Search by name, country or style" aria-label="Search voices" value="${esc(UI.q)}">
    ${picking ? '' : sel('vlang', 'Language', UI.lang, [['', 'All languages'], ['bn', 'Bangla'], ['en', 'English']])}${sel('vgen', 'Gender', UI.gender, [['', 'Any gender'], ['Female', 'Female'], ['Male', 'Male'], ['?', 'Not stated']])}
    ${sel('veng', 'Engine', UI.engine, [['', 'All engines'], ['edge', 'Edge TTS, online'], ['piper', 'Piper, offline'], ['fav', 'Favourites']])}${sel('vsort', 'Sort', UI.sort, [['name', 'By language'], ['low', 'Lowest pitch first'], ['high', 'Highest pitch first']])}</div>`;
  const tray = () => { const c = UI.cmp; if (!c.length) return ''; const l = V[c[0]].lang; return `<div class="tray"><p>${c.map(i => esc(V[i].name)).join(', ')}<br><span lang="${l}">${esc(FabSamples[l].preview)}</span></p><button class="btn sm" data-a="cmpplay" ${c.length < 2 ? 'disabled' : ''}>${ic('play')}${c.length < 2 ? 'Pick one more' : 'Play one after another'}</button><button class="btn sm" data-a="cmpclear">Clear</button></div>`; };
  const voices = () => `<div class="page"><div class="head"><div><h1>Voices</h1><p>Every voice here exists in its engine’s catalog and plays a real clip. Colour shows measured pitch. The app loads the full live list: 309 Edge voices on 24 Dec 2026, 4 of them Bangla.</p></div></div>${filters()}<div class="vlist" id="vlist">${vrows()}</div><div id="tray">${tray()}</div></div>`;
  const relist = () => { const l = $('#vlist'); if (l) l.innerHTML = vrows($('#dlg').contains(l)); const t = $('#tray'); if (t) t.innerHTML = tray(); };

  /* ---------- Library, words, settings ---------- */
  const lrows = () => { const q = UI.lq.toLowerCase(), l = UI.hist.filter(h => (!UI.ll || h.lang === UI.ll) && (!q || (h.name + h.voices + h.blocks.map(b => b.text).join(' ')).toLowerCase().includes(q)));
    return l.length ? l.map(h => `<div class="v" data-h="${h.id}">${vp(V[h.track.line[0].voice])}<div><input type="text" id="n-${h.id}" data-a="rename" aria-label="Name" lang="${h.lang}" value="${esc(h.name)}"><div class="x">${esc(h.voices)}</div></div><div class="x">${h.lang === 'bn' ? 'Bangla' : 'English'}, ${time(h.track.dur)}, ${esc(h.preset)}<br>${h.day}, ${h.at}</div>
      <div class="a"><button class="ib" data-a="hplay" aria-label="Play">${ic(P.playing && P.track === h.track ? 'pause' : 'play')}</button><button class="ib" data-a="hexp" aria-label="Export">${ic('save')}</button><button class="btn sm" data-a="reuse">Reuse script</button><button class="ib" data-a="hdel" aria-label="Delete">${ic('bin')}</button></div></div>`).join('') : `<p class="empty">${UI.hist.length ? 'Nothing matches.' : 'No audio yet. Generate something in Studio and it will be kept here.'}</p>`; };
  const library = () => `<div class="page lib"><div class="head"><div><h1>Library</h1><p>Every generation keeps its script, voices and settings, so you can reopen it later. In this prototype the list lasts until you reload.</p></div></div><div class="filters"><input type="search" id="lq" placeholder="Search names and scripts" aria-label="Search library" value="${esc(UI.lq)}">${sel('ll', 'Language', UI.ll, [['', 'All languages'], ['bn', 'Bangla'], ['en', 'English']])}</div><div class="vlist" id="llist">${lrows()}</div></div>`;

  const heard = () => toks(S.tryit, 'bn').map(t => t.rule ? `<mark title="${t.rule}: ${esc(t.raw)}">${esc(t.spoken)}</mark>` : esc(t.spoken)).join(' ');
  const words = () => `<div class="page"><div class="head"><div><h1>Pronunciation</h1><p>Voices stumble on digits, short forms and brand names. Studio rewrites them into words before any engine sees the script.</p></div></div>
    <div class="two"><section class="stack"><h2>Try a line</h2><textarea class="area" id="tryit" rows="4" lang="bn" aria-label="Text to test">${esc(S.tryit)}</textarea><h2>What the voice is given</h2><p class="said" id="heard" lang="bn">${heard()}</p></section>
    <section class="stack"><h2>Your words</h2><div class="stack" id="dict">${S.dict.map((d, i) => `<div class="dict"><input type="text" id="dw-${i}" data-i="${i}" data-c="0" aria-label="Written" value="${esc(d[0])}" placeholder="Written"><input type="text" id="ds-${i}" data-i="${i}" data-c="1" aria-label="Spoken" lang="bn" value="${esc(d[1])}" placeholder="Spoken"><button class="ib" data-a="dictdel" data-i="${i}" aria-label="Remove word">${ic('x')}</button></div>`).join('')}</div><div><button class="btn" data-a="dictadd">${ic('plus')}Add a word</button></div></section></div></div>`;

  const settings = () => { const net = S.down ? ['down', 'Can’t be reached'] : ['', 'Working']; const radio = (n, v, t, d) => `<label class="opt"><input type="radio" name="${n}" id="${n}-${v}" value="${v}" ${S[n] === v ? 'checked' : ''}><span>${t}<small>${d}</small></span></label>`;
    return `<div class="page"><h1>Settings</h1><div class="two"><section><h2 style="margin-bottom:10px">Engines</h2>
      <div class="eng"><b>Edge TTS</b><span class="state ${net[0]}">${net[1]}</span><p>Online, no key. 4 Bangla voices. Speed, pitch, word timings, MP3. It is an unofficial route to Microsoft’s service, so plan on Azure Speech before selling the app.</p></div>
      <div class="eng"><b>Piper</b><span class="state">2 models installed</span><p>Offline. bn_BD-google-medium, 77 MB, 16 speakers. en_GB-cori-high, 114 MB. Speed only; timings per sentence.</p></div>
      <div class="eng"><b>ElevenLabs</b><span class="state no">No key</span><p>Online, paid by characters. Eleven v4 lists Bangla as supported. In the app, the key goes into Windows Credential Manager and never into a file or a log.</p></div></section>
      <section class="stack"><div><h2>When a voice can’t be reached</h2>${radio('rule', 'ask', 'Ask me first', 'Shows the closest offline voice and waits.')}${radio('rule', 'never', 'Stop and tell me', 'Never offers another voice.')}</div>
      <div><h2>Try it in this prototype</h2><label class="opt"><input type="checkbox" id="down" ${S.down ? 'checked' : ''}><span>Pretend the internet is down<small>Then go back to Studio to see how Hybrid mode reacts.</small></span></label></div>
      <div class="f"><label for="theme">Theme</label><select id="theme">${[['system', 'Same as system'], ['light', 'Light'], ['dark', 'Dark']].map(([k, n]) => `<option value="${k}" ${k === S.theme ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      <div class="f"><span>Keyboard</span><ul class="none"><li>Ctrl + Enter: generate</li><li>Ctrl + K: choose a voice</li><li>Space: play or pause, outside text</li><li>Enter: new paragraph. Shift + Enter: new line</li></ul></div>
      <div><button class="btn" data-a="reset">Restore the sample scripts</button></div></section></div></div>`; };

  /* ---------- Dialogs ---------- */
  const dlg = $('#dlg'), head = t => `<div class="dh"><h2>${t}</h2><button class="ib" data-a="close" aria-label="Close">${ic('x')}</button></div>`;
  function picker(target) { UI.pick = target; UI.q = ''; UI.lang = ''; const n = D().blocks.findIndex(b => b.id === target); dlg.className = ''; dlg.innerHTML = head(target === '*' ? `Voice for the whole script` : `Voice for paragraph ${n + 1}`) + `<div class="db">${filters(true)}<div class="vlist" id="vlist">${vrows(true)}</div></div>`; if (!dlg.open) dlg.showModal(); }
  let xp = null; const safe = s => s.normalize('NFC').replace(/[<>:"/\\|?*\u0000-\u001f]/g, '').replace(/\s+/g, ' ').replace(/[. ]+$/, '').slice(0, 80) || 'audio';
  const FM = { mp3: ['MP3', '128 kbps, for sharing'], wav: ['WAV', '16-bit, for editing'], srt: ['SRT', 'Subtitles for YouTube and editors'], vtt: ['VTT', 'Subtitles for web video'] };
  function exporter(t) { if (!t) return toast('Generate speech first.'); xp = { t, f: xp?.f || 'mp3' }; dlg.className = 'small'; dlg.innerHTML = head('Export') + `<div class="db" id="xb"></div>`; xbody(); if (!dlg.open) dlg.showModal(); }
  function xbody() { const { t, f } = xp, sub = f === 'srt' || f === 'vtt'; $('#xb').innerHTML = `<div class="formats">${Object.entries(FM).map(([k, [n, d]]) => `<label><input type="radio" name="fmt" id="fmt-${k}" value="${k}" ${k === f ? 'checked' : ''}><span>${n}<small>${d}</small></span></label>`).join('')}</div>
    <p class="quiet" lang="${t.lang}">${esc(safe(t.name))}.${f}, ${time(t.dur)}${t.missing ? `. ${t.missing} paragraph${t.missing > 1 ? 's have' : ' has'} no audio and will be left out` : ''}</p>${sub ? `<pre lang="${t.lang}" id="subs">${esc(A[f](t.line))}</pre>` : ''}<div class="row" style="justify-content:flex-end">${sub ? '<button class="btn" data-a="copysubs">Copy</button>' : ''}<button class="btn go" data-a="dosave">Save ${FM[f][0]}</button></div>`; $(`#fmt-${f}`).focus(); }
  const dl = Promise.resolve(window.claude?.use?.('downloads')).catch(() => null);
  async function saveFile(btn) {
    const { t, f } = xp; btn.disabled = true; btn.textContent = 'Preparing…'; await paint();
    try {
      const blob = f === 'wav' ? A.wav(t.pcm) : f === 'mp3' ? await A.mp3(t.pcm) : new Blob([A[f](t.line)], { type: 'text/plain;charset=utf-8' }), name = `${safe(t.name)}.${f}`;
      if (window.claude?.use) { const d = await dl; if (!d) throw new Error('Saving is not available in this view.'); await d.save({ filename: name, data: blob }); }
      else { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 3e4); }
      dlg.close(); toast(`${name}, ${blob.size > 1e6 ? (blob.size / 1e6).toFixed(1) + ' MB' : Math.ceil(blob.size / 1e3) + ' KB'}`);
    } catch (e) { toast(e?.message || 'The file was not saved.'); xbody(); }
  }

  /* ---------- Shell and player ---------- */
  const NAV = { studio: 'Studio', voices: 'Voices', library: 'Library', words: 'Pronunciation', settings: 'Settings' }, VIEW = { studio, voices, library, words, settings };
  function render() {
    $('#nav').innerHTML = Object.entries(NAV).map(([k, n]) => `<button data-a="nav" data-v="${k}" title="${n}" ${k === S.view ? 'aria-current="page"' : ''}>${ic(k)}<span>${n}</span></button>`).join('');
    $('#main').innerHTML = VIEW[S.view](); $$('.txt textarea').forEach(grow); sync();
  }
  const go = v => { S.view = v; save(); render(); $('#main').scrollTop = 0; };
  function theme() { const r = document.documentElement; S.theme === 'system' ? (theme.host ? r.dataset.theme = theme.host : delete r.dataset.theme) : r.dataset.theme = S.theme; draw(); }
  theme.host = document.documentElement.dataset.theme;

  const cv = $('#wave'); let peaks = null, pk = '';
  function draw() {
    const w = cv.clientWidth, h = cv.clientHeight, r = devicePixelRatio || 1; if (!w) return; if (cv.width !== Math.round(w * r)) { cv.width = Math.round(w * r); cv.height = Math.round(h * r); }
    const g = cv.getContext('2d'), c = getComputedStyle(cv), col = n => { cv.style.color = `var(--${n})`; const v = c.color; cv.style.color = ''; return v; }, t = P.track; g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, h); g.lineCap = 'round';
    const base = col('mute'), done = col('brandink'), hot = col('hot');
    if (!t) { g.strokeStyle = col('line'); g.lineWidth = 3; g.beginPath(); g.moveTo(2, 8); g.lineTo(w - 2, 8); g.stroke(); return; }
    const n = Math.floor(w / 5), id = n + ':' + t.dur + ':' + t.line.length; if (pk !== id || peaks?.t !== t) { const s = t.pcm.length / n; peaks = Array.from({ length: n }, (_, i) => { let m = 0; for (let k = i * s | 0; k < (i + 1) * s; k += 4) m = Math.max(m, Math.abs(t.pcm[k])); return m; }); const mx = Math.max(...peaks, .01); peaks = peaks.map(p => p / mx); peaks.t = t; pk = id; }
    const now = P.time(), x = s => 2 + s / t.dur * (w - 4), live = t.line.find(l => now >= l.s && now < l.e);
    for (const l of t.line) { // each paragraph is one word on the line
      g.lineWidth = 3.4; g.strokeStyle = l === live && P.playing ? hot : now >= l.e ? done : base; g.beginPath(); g.moveTo(x(l.s) + 2, 6); g.lineTo(Math.max(x(l.s) + 3, x(l.e) - 2), 6); g.stroke();
      g.lineWidth = 2.4; for (let i = 0; i < n; i++) { const at = (i + .5) / n * t.dur; if (at < l.s || at > l.e || peaks[i] < .04) continue; g.strokeStyle = at < now ? done : base; g.beginPath(); g.moveTo(x(at), 6); g.lineTo(x(at), 8 + peaks[i] * (h - 12)); g.stroke(); }
    }
    if (now > 0) { g.strokeStyle = hot; g.lineWidth = 2.4; g.beginPath(); g.moveTo(x(now), 2); g.lineTo(x(now), h - 2); g.stroke(); }
  }
  let lit = '';
  function follow() {
    const t = P.track, now = P.time(), l = t && P.playing && t.line.find(q => now >= q.s && now <= q.e), i = l ? l.words.findLastIndex(q => now >= q[0]) : -1, k = l ? l.id + i + l.s : ''; if (k === lit) return; lit = k;
    $$('.block').forEach(e => { const b = D().blocks.find(q => q.id === e.dataset.id), on = !!l && b?.id === l.id && b.text.trim() === l.text; if (on && !e.classList.contains('live')) { $('.mirror', e).innerHTML = mirror(b); const r = e.getBoundingClientRect(), s = $('.sheet').getBoundingClientRect(); if (r.bottom > s.bottom || r.top < s.top) e.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth' }); }
      e.classList.toggle('live', on); if (on) $$('[data-w]', e).forEach((w, n) => { const q = l.words[n], h = q && q[0] === l.words[i]?.[0]; w.className = h ? 'on' : q && now > q[1] ? 'said' : ''; }); });
    $('#nowvoice').textContent = t ? V[(l || t.line.findLast(q => now >= q.s) || t.line[0]).voice].name : '';
  }
  function tick() { const t = P.track; $('#clock').textContent = `${time(P.time())} / ${time(t?.dur || 0)}`; cv.setAttribute('aria-valuenow', P.time().toFixed(1)); follow(); draw(); if (P.playing) requestAnimationFrame(tick); }
  function sync() {
    const t = P.track; $('#play').innerHTML = ic(P.playing ? 'pause' : 'play'); $('#play').setAttribute('aria-label', P.playing ? 'Pause' : 'Play'); for (const i of ['play', 'prev', 'next', 'export']) $('#' + i).disabled = !t;
    $('#nowname').textContent = t ? t.name : 'Nothing generated yet'; $('#nowname').lang = t?.lang || 'en'; cv.setAttribute('aria-valuemax', (t?.dur || 0).toFixed(1)); lit = '-'; tick();
  }
  P.onchange = () => { sync(); relist(); const l = $('#llist'); if (l && !l.contains(document.activeElement?.closest('input'))) l.innerHTML = lrows(); };
  $('#prev').innerHTML = ic('prev'); $('#next').innerHTML = ic('next'); $('.vol i').outerHTML = ic('vol');
  $('#play').onclick = () => { window.speechSynthesis?.cancel(); P.playing ? P.pause() : P.play(); };
  const hop = d => { const t = P.track, now = P.time(); if (!t) return; const i = Math.max(0, t.line.findLastIndex(l => now >= l.s - .01)); P.seek(d > 0 ? t.line[i + 1]?.s ?? t.line[i].s : now - t.line[i].s > 1.5 ? t.line[i].s : t.line[Math.max(0, i - 1)].s); };
  $('#prev').onclick = () => hop(-1); $('#next').onclick = () => hop(1); $('#export').onclick = () => exporter(P.track); $('#vol').oninput = e => P.setVolume(+e.target.value);
  const at = e => { const r = cv.getBoundingClientRect(); P.seek((e.clientX - r.left - 2) / (r.width - 4) * (P.track?.dur || 0)); };
  let was = false; cv.onpointerdown = e => { if (!P.track) return; was = P.playing; P.pause(); cv.setPointerCapture(e.pointerId); at(e); cv.onpointermove = at; }; cv.onpointerup = cv.onpointercancel = () => { if (!cv.onpointermove) return; cv.onpointermove = null; if (was) P.play(); };
  cv.onkeydown = e => { const d = { ArrowLeft: -2, ArrowRight: 2 }[e.key]; if (d) { e.preventDefault(); P.seek(P.time() + d); } };

  /* ---------- Events ---------- */
  const setPreset = n => { const p = { ...PRESETS, ...S.mine }[n]; S.preset = n; if (!p) return; S.speed = p.speed; S.hz = p.hz; D().blocks.forEach(b => b.gap = p.gap); };
  const setVoice = (id, target) => { const v = V[id]; if (target && target !== '*') { const b = D().blocks.find(x => x.id === target); b.voice = id === S.voice[S.lang] ? null : id; b.pin = false; } else { S.voice[v.lang] = id; S.docs[v.lang].blocks.forEach(b => { b.pin = false; if (target === '*') b.voice = null; }); } UI.eleven = false; };
  const split = (b, texts) => { const bl = D().blocks, i = bl.indexOf(b); b.text = texts[0]; const add = texts.slice(1).map(text => ({ id: uid(), text, voice: b.voice, gap: b.gap })); bl.splice(i + 1, 0, ...add); return add; };
  const redo = id => { render(); const t = id && $('#t-' + id); if (t) { t.focus(); t.setSelectionRange(0, 0); } save(); };
  const H = el => UI.hist.find(h => h.id === (el.dataset.id || el.closest('[data-h]')?.dataset.h));

  const act = {
    nav: e => go(e.dataset.v), close: () => dlg.close(), tab: e => { UI.tab = e.dataset.t; panel(); },
    lang: e => { if (UI.busy) return; P.pause(); S.lang = e.dataset.l; save(); render(); build(); },
    gen: () => UI.busy ? generate([]) : generate(D().blocks.filter(b => stale(b) && clip(b))),
    regen: (e, b) => { if (!UI.busy) { b.pin = false; if (!clip(b)) return browserVoice(b); if (!usable(V[vid(b)])) return toast(why(V[vid(b)])); if (UI.eleven) UI.eleven = false, panel(); generate([b]); } },
    take: (e, b) => { b.take += +e.dataset.d; b.pin = true; build(); change(); }, browser: (e, b) => browserVoice(b),
    del: (e, b) => { const bl = D().blocks, i = bl.indexOf(b), l = S.lang; if (bl.length === 1) { b.text = ''; } else bl.splice(i, 1); const old = b.text; build(); redo(); toast('Paragraph deleted.', 'Undo', () => { if (!S.docs[l].blocks.includes(b)) S.docs[l].blocks.splice(i, 0, b); else b.text = old; build(); redo(); }); },
    gap: (e, b) => { b.gap = Math.round(Math.min(5, Math.max(0, b.gap + e.dataset.d * .1)) * 10) / 10; e.parentNode.children[1].textContent = b.gap.toFixed(1) + ' s pause'; if (P.track) { const p = P.time(); build(); P.pos = Math.min(p, P.track?.dur || 0); sync(); } change(); },
    add: () => { const b = { id: uid(), text: '', voice: null, gap: D().blocks.at(-1).gap }; D().blocks.push(b); redo(b.id); },
    who: (e, b) => picker(b.id), pick: () => picker('*'), hear: e => { const v = V[e.closest('[data-v]').dataset.v]; P.preview === v.id ? P.pause() : P.previews([v.id], v.lang); },
    fav: e => { const id = e.closest('[data-v]').dataset.v; S.fav = S.fav.includes(id) ? S.fav.filter(x => x !== id) : [...S.fav, id]; save(); relist(); },
    use: e => { const id = e.closest('[data-v]').dataset.v, v = V[id]; P.pause(); if (dlg.open) { setVoice(id, UI.pick); dlg.close(); panel(); change(); } else { setVoice(id); S.lang = v.lang; go('studio'); build(); } },
    cmp: e => { const id = e.closest('[data-v]').dataset.v; if (!e.checked) UI.cmp = UI.cmp.filter(x => x !== id); else { if (UI.cmp.length && V[UI.cmp[0]].lang !== V[id].lang) UI.cmp = []; UI.cmp = [...UI.cmp, id].slice(-3); } relist(); $('#c-' + CSS.escape(id))?.focus(); },
    cmpplay: () => P.previews(UI.cmp, V[UI.cmp[0]].lang), cmpclear: () => { UI.cmp = []; relist(); }, clearf: () => { UI.q = UI.lang = UI.gender = UI.engine = ''; dlg.open ? picker(UI.pick) : render(); },
    engine: e => { const k = e.dataset.e; UI.eleven = k === 'eleven'; if (!UI.eleven && cur().engine !== k) { const v = nearest(cur(), x => x.engine === k); setVoice(v.id); S.speed = Math.min(ENG[k].speed[1], Math.max(ENG[k].speed[0], S.speed)); } panel(); change(); },
    savepreset: () => { const n = 'My preset ' + (Object.keys(S.mine).length + 1); S.mine[n] = { speed: S.speed, hz: S.hz, gap: D().blocks[0].gap }; S.preset = n; panel(); change(); toast(`Saved as ${n}.`); },
    swap: e => { const { from, to } = e.dataset; if (S.voice[S.lang] === from) S.voice[S.lang] = to; D().blocks.forEach(b => { if (b.voice === from) b.voice = to; b.pin = false; }); panel(); change(); }, gomode: () => { S.mode = 'hybrid'; S.down = false; save(); render(); },
    hload: e => { P.load(H(e).track); P.play(); }, hplay: e => { const h = H(e); if (P.track === h.track) return P.playing ? P.pause() : P.play(); P.load(h.track); P.play(); }, hexp: e => exporter(H(e).track),
    hdel: e => { const h = H(e), i = UI.hist.indexOf(h); UI.hist.splice(i, 1); if (P.track === h.track) P.load(null); $('#llist').innerHTML = lrows(); toast('Deleted from the library.', 'Undo', () => { UI.hist.splice(i, 0, h); if (S.view === 'library') render(); else panel(); }); },
    reuse: e => { const h = H(e); S.lang = h.lang; S.docs[h.lang] = { title: h.name, blocks: h.blocks.map(b => ({ id: uid(), text: b.text, voice: b.voice === S.voice[h.lang] ? null : b.voice, gap: b.gap })) }; go('studio'); P.load(h.track); },
    dictadd: () => { S.dict.push(['', '']); render(); $(`#dw-${S.dict.length - 1}`).focus(); }, dictdel: e => { S.dict.splice(+e.dataset.i, 1); save(); render(); },
    reset: () => { const t = S.theme; Object.assign(S, fresh(), { theme: t }); UI.eleven = false; save(); render(); boot(); toast('Sample scripts restored.'); },
    dosave: e => saveFile(e), copysubs: () => navigator.clipboard.writeText($('#subs').textContent).then(() => toast('Copied.'), () => { getSelection().selectAllChildren($('#subs')); toast('Selected. Press Ctrl + C to copy.'); })
  };
  document.addEventListener('click', e => {
    if (e.target === dlg) return dlg.close(); const w = e.target.closest('.live [data-w]');
    if (w) { const l = P.track.line.find(x => x.id === w.closest('.block').dataset.id); return P.seek(l.words[+w.dataset.w][0] - .02); }
    const el = e.target.closest('[data-a]'); if (!el || el.disabled || el.dataset.a === 'rename') return; const id = el.closest('.block,.gap')?.dataset.id; act[el.dataset.a](el, id && D().blocks.find(b => b.id === id));
  });
  dlg.addEventListener('close', () => { if (P.preview) P.pause(); dlg.innerHTML = ''; });
  document.addEventListener('input', e => {
    const t = e.target, id = t.id, v = t.value;
    if (id.startsWith('t-')) { const b = D().blocks.find(x => x.id === id.slice(2)); if (P.playing) P.pause(); const parts = v.split(/\n\s*\n/).map(s => s.trim()); if (parts.length > 1 && parts.filter(Boolean).length > 1) { const add = split(b, parts.filter(Boolean)); return redo(add.at(-1).id); } b.text = v; grow(t); return change(); }
    if (id === 'title') { D().title = v; if (P.track && P.track === UI.hist[0]?.track && P.track.lang === S.lang) { P.track.name = UI.hist[0].name = v; $('#nowname').textContent = v; } return save(); }
    if (id === 'speed' || id === 'hz') { S[id] = +v; $(`#${id}-o`).textContent = id === 'speed' ? S.speed.toFixed(2) + '×' : hzs(S.hz); S.preset = ''; $('#preset').value = ''; if (!$('[data-a=savepreset]')) $('#preset').insertAdjacentHTML('afterend', '<button class="btn" data-a="savepreset">Save</button>'); return change(); }
    if (id.startsWith('e-')) { const k = id.slice(2); S.eleven[k] = +v; $(`#${id}-o`).textContent = k === 'speed' ? (+v).toFixed(2) + '×' : v + '%'; return save(); }
    if (id === 'vq') { UI.q = v; return relist(); } if (id === 'lq') { UI.lq = v; $('#llist').innerHTML = lrows(); return; }
    if (id === 'tryit') { S.tryit = v; $('#heard').innerHTML = heard(); return save(); }
    if (t.dataset.c) { S.dict[t.dataset.i][t.dataset.c] = v.trim(); $('#heard').innerHTML = heard(); return save(); }
    if (t.dataset.a === 'rename') { const h = H(t); h.name = h.track.name = v; if (P.track === h.track) $('#nowname').textContent = v; }
  });
  document.addEventListener('change', e => {
    const t = e.target, v = t.value;
    const m = { mode: () => { S.mode = v; render(); save(); }, preset: () => { setPreset(v); render(); build(); save(); }, target: () => { S.target = v; panel(); change(); }, em: () => { S.eleven.model = v; panel(); save(); }, reads: () => { S.reads = t.checked; change(); }, down: () => { S.down = t.checked; save(); render(); }, theme: () => { S.theme = v; save(); theme(); }, vlang: () => { UI.lang = v; relist(); }, vgen: () => { UI.gender = v; relist(); }, veng: () => { UI.engine = v; relist(); }, vsort: () => { UI.sort = v; relist(); }, ll: () => { UI.ll = v; $('#llist').innerHTML = lrows(); } };
    if (Object.hasOwn(m, t.id)) m[t.id](); else if (t.name === 'rule') { S.rule = v; save(); } else if (t.name === 'fmt') { xp.f = v; xbody(); }
  });
  document.addEventListener('keydown', e => {
    const t = e.target, typing = t.matches?.('input,textarea,select,button,canvas');
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && S.view === 'studio') { e.preventDefault(); const b = $('.foot [data-a=gen]'); if (!b.disabled) act.gen(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); if (S.view !== 'studio') go('studio'); return picker('*'); }
    if (e.key === ' ' && !typing && P.track) { e.preventDefault(); return $('#play').click(); }
    if (!t.id?.startsWith('t-') || e.isComposing) return; const b = D().blocks.find(x => x.id === t.id.slice(2)), i = D().blocks.indexOf(b);
    if (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey) { e.preventDefault(); const add = split(b, [t.value.slice(0, t.selectionStart).trimEnd(), t.value.slice(t.selectionEnd).trimStart()]); redo(add[0].id); }
    if (e.key === 'Backspace' && i && !t.selectionStart && !t.selectionEnd) { e.preventDefault(); const p = D().blocks[i - 1], n = p.text.length, j = b.text ? 1 : 0; p.text += (j ? ' ' : '') + b.text; D().blocks.splice(i, 1); redo(p.id); $('#t-' + p.id).setSelectionRange(n + j, n + j); }
  });
  new ResizeObserver(() => { draw(); $$('.txt textarea').forEach(grow); }).observe(document.body);
  document.fonts?.ready.then(() => $$('.txt textarea').forEach(grow));

  /* ---------- Start: open with real, playable audio ---------- */
  async function boot() {
    for (const l of [S.lang === 'bn' ? 'en' : 'bn', S.lang]) { const keep = S.lang; S.lang = l; const bl = D().blocks.filter(b => clip(b) && usable(V[vid(b)])); try { for (const b of bl) if (!take(b)) await make(b); } finally { S.lang = keep; } if (bl.length && !UI.hist.some(h => h.lang === l)) { S.lang = l; const t = build(true); if (t) log(t); S.lang = keep; } }
    build(); soft(); panel();
  }
  try { hydrate(JSON.parse(localStorage.getItem(KEY))); } catch { }
  const start = d => { if (d?.docs) hydrate(d); theme(); render(); boot().catch(e => toast('Audio could not start: ' + e.message)); };
  const hot = window.claude?.hot; hot?.snapshot?.(dehydrate); hot?.ready ? hot.ready(start) : start(hot?.data);
}
