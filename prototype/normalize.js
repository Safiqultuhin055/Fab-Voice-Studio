/* Bangla text normaliser: turns written forms (digits, years, money, dates, abbreviations)
   into the words a voice should say. Plain script, also loadable from Node for tests.
   FabNormalize.tokens(text, dict, lang) -> [{raw, spoken, rule}] ; one entry per written word. */
(function (root) {
  const nfc = s => s.normalize('NFC');
  const U = nfc(`শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ
    বিশ একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ
    চল্লিশ একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট
    ষাট একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি
    আশি একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি অষ্টাশি ঊননব্বই নব্বই একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই`).split(/\s+/);
  const MONTHS = nfc('জানুয়ারি ফেব্রুয়ারি মার্চ এপ্রিল মে জুন জুলাই আগস্ট সেপ্টেম্বর অক্টোবর নভেম্বর ডিসেম্বর').split(' ');
  const ORD = { '১ম': 'প্রথম', '২য়': 'দ্বিতীয়', '৩য়': 'তৃতীয়', '৪র্থ': 'চতুর্থ', '৫ম': 'পঞ্চম', '৬ষ্ঠ': 'ষষ্ঠ', '৭ম': 'সপ্তম', '৮ম': 'অষ্টম', '৯ম': 'নবম', '১০ম': 'দশম' };
  const ABBR = { 'ডা.': 'ডাক্তার', 'ড.': 'ডক্টর', 'মো.': 'মোহাম্মদ', 'মোঃ': 'মোহাম্মদ', 'লি.': 'লিমিটেড', 'কি.মি.': 'কিলোমিটার', 'কিমি': 'কিলোমিটার', 'কেজি': 'কিলোগ্রাম', 'সে.মি.': 'সেন্টিমিটার' };
  const own = (o, k) => { for (const x in o) if (nfc(x) === k) return nfc(o[x]); };
  const latin = s => s.replace(/[০-৯]/g, d => '০১২৩৪৫৬৭৮৯'.indexOf(d));

  function number(n) {
    if (n < 100) return U[n];
    const out = [], part = (size, word) => { const q = Math.floor(n / size); if (q) { out.push(number(q) + ' ' + word); n %= size; } };
    part(1e7, 'কোটি'); part(1e5, 'লাখ'); part(1e3, 'হাজার');
    if (n >= 100) { out.push(U[Math.floor(n / 100)] + 'শো'); n %= 100; }
    if (n) out.push(U[n]);
    return out.join(' ');
  }
  const year = n => n >= 1100 && n < 2000 ? U[Math.floor(n / 100)] + 'শো' + (n % 100 ? ' ' + U[n % 100] : '') : number(n);
  const digits = s => [...s].map(d => U[+d]).join(' ');
  const amount = s => { const [a, b] = s.replace(/,/g, '').split('.'); return number(+a) + (b ? ' দশমিক ' + digits(b) : ''); };

  function word(core, next) {
    let m, a = latin(core);
    const ord = own(ORD, core); if (ord) return [ord, 'ordinal'];
    if (m = a.match(/^(\d{1,2})[\/-](\d{1,2})[\/-](\d{4})$/)) if (+m[2] >= 1 && +m[2] <= 12 && +m[1] <= 31) return [`${number(+m[1])} ${MONTHS[m[2] - 1]} ${year(+m[3])}`, 'date'];
    if (m = a.match(/^(\d{1,2}):(\d{2})$/)) if (+m[1] < 25 && +m[2] < 60) return [number(+m[1]) + 'টা' + (+m[2] ? ` ${number(+m[2])} মিনিট` : ''), 'time'];
    if (/^(\+?88)?01\d{9}$/.test(a)) return [digits(a.replace('+', '')), 'phone'];
    if (m = a.match(/^৳(\d[\d,]*(?:\.\d+)?)$/)) return [amount(m[1]) + ' টাকা', 'money'];
    if (m = a.match(/^(\d[\d,]*(?:\.\d+)?)%$/)) return [amount(m[1]) + ' শতাংশ', 'percent'];
    if (m = a.match(/^(\d{4})$/)) if (/^সাল|^খ্রিস্টাব্দ/.test(next || '')) return [year(+m[1]), 'year'];
    if (m = a.match(/^(\d[\d,]*(?:\.\d+)?)([\u0980-\u09E5]*)$/)) if (m[1].replace(/\D/g, '').length <= 11) return [amount(m[1]) + m[2].replace(/^শে$/, 'ে'), 'number'];
    return null;
  }

  function tokens(text, dict = {}, lang = 'bn') {
    const parts = nfc(text).split(/\s+/).filter(Boolean);
    return parts.map((raw, i) => {
      const ab = lang === 'bn' && own(ABBR, raw); if (ab) return { raw, spoken: ab, rule: 'abbreviation' };
      const [, pre, core, post] = raw.match(/^([“"'‘(\[]*)(.*?)([।,.!?;:’'”")\]…—-]*)$/s) || [, '', raw, ''];
      const d = own(dict, core); if (d) return { raw, spoken: pre + d + post, rule: 'dictionary' };
      const w = lang === 'bn' && word(core, parts[i + 1]);
      return w ? { raw, spoken: pre + w[0] + post, rule: w[1] } : { raw, spoken: raw, rule: null };
    });
  }
  root.FabNormalize = { tokens, number, year, spoken: (t, d, l) => tokens(t, d, l).map(x => x.spoken).join(' ') };
})(typeof window === 'undefined' ? globalThis : window);
