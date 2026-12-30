/* Poker Trainer front-end: renders server state, sends actions, shows reviews/stats. */
(() => {
  const $ = (s) => document.querySelector(s);
  const SUIT = { s: "♠", h: "♥", d: "♦", c: "♣" };
  let S = null;             // current state
  let busy = false;
  let autoTimer = null;
  let sizingBB = 0;         // current raise-to amount (bb)
  let presets = [];
  let statsDirty = true;

  // ------------------------------------------------------------ helpers
  const bb = (chips) => chips / (S ? S.bb : 100);
  const fmt = (x, d = 1) => (Math.round(x * 10 ** d) / 10 ** d || 0).toLocaleString("de-DE", { maximumFractionDigits: d });
  const sign = (x) => (x > 0 ? "+" : "") + fmt(x, 1);
  const num = (v) => (v === null || v === undefined ? "–" : typeof v === "number" ? fmt(v, 2) : v);
  // the same condition as the phone layout in style.css: upright, or a phone held sideways
  const isPhone = () => window.matchMedia("(max-width:600px), (orientation:landscape) and (max-height:500px) and (pointer:coarse)").matches;

  const RANK_WORD = { A: "Ass", K: "König", Q: "Dame", J: "Bube", T: "10" };
  const RANK_PLURAL = { A: "Asse", K: "Könige", Q: "Damen", J: "Buben", T: "Zehnen", 9: "Neunen", 8: "Achten", 7: "Siebenen", 6: "Sechsen", 5: "Fünfen", 4: "Vieren", 3: "Dreien", 2: "Zweien" };
  const handWords = (h) => h.length === 2 ? `zwei ${RANK_PLURAL[h[0]]}` : `${RANK_WORD[h[0]] || h[0]} und ${RANK_WORD[h[1]] || h[1]}, ${h[2] === "s" ? "gleiche Farbe" : "verschiedene Farben"}`;
  let hintTimer = null;
  function hint(text) {
    const h = $("#hint"); h.textContent = text; h.classList.remove("hidden");
    clearTimeout(hintTimer); hintTimer = setTimeout(() => h.classList.add("hidden"), 4500);
  }
  // after the screen changed, a second tap of a double tap must not hit what just appeared
  let lockUntil = 0;
  const lock = () => { lockUntil = Date.now() + 450; };
  document.addEventListener("click", (e) => {
    if (Date.now() < lockUntil && e.target.closest("#playbar, #panel")) { e.stopPropagation(); e.preventDefault(); return; }
    // opponents' seats explain the player; a position badge (and your own seat) explains the position
    const seat = e.target.closest("#seats .seat:not(.hero)");
    if (seat && seat.dataset.free) return seatPlayer(+seat.dataset.idx);
    if (seat && !e.target.closest(".pos")) return showPlayer(+seat.dataset.idx);
    const t = e.target.closest("[data-pos]");
    if (t && $("#t-" + t.dataset.pos.replace("+", ""))) showTerm("t-" + t.dataset.pos.replace("+", ""));
  }, true);
  async function seatPlayer(idx) {
    if (replay || busy || Date.now() < lockUntil) return;
    if (!S.over) return hint("Ein neuer Spieler kommt zwischen zwei Händen dazu.");
    busy = true;
    try {
      const st = await api("/api/seat", { idx });
      if (st.error) hint(st.error); else render(st);
    } finally { busy = false; }
  }
  function showPlayer(idx) {
    const st = replay ? frameState() : S, s = st && st.seats[idx], info = S && s && S.styles[s.style];
    if (!info) return;
    const bot = S.cfg.bots[idx - 1];
    const tuned = bot && Object.keys(bot.params || {}).length;
    $("#sheet").classList.remove("full");
    $("#sheet-title").textContent = s.name.startsWith(info.label) ? s.name : `${s.name}: ${info.label}`;
    $("#sheet-body").innerHTML = `<p class="c-exp">${esc(info.desc)}</p><h3>So spielt er</h3><ul>${info.acts.map(a => `<li>${esc(a)}</li>`).join("")}</ul><h3>So spielst du gegen ihn</h3><p class="c-exp">${esc(info.exploit)}</p>
      <p class="muted">${tuned ? "Diesen Platz hast du in den Einstellungen verändert, er kann davon abweichen. " : ""}Alle Gegner passen sich mit der Zeit etwas an deine Spielweise an.</p>`;
    $("#sheet").classList.remove("hidden");
    $("#sheet .box").scrollTop = 0;
    lock();
  }
  function showTerm(id) {
    showTab("terms");
    const el = $("#" + id), tab = $("#tab-terms");
    tab.querySelectorAll(".term.on").forEach(x => x.classList.remove("on"));
    if (!el) return;
    el.classList.add("on");
    tab.scrollTop += el.getBoundingClientRect().top - tab.getBoundingClientRect().top - 50;
  }
  const api = async (path, body) => {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json();
    if (j.error) { logLine("⚠ " + j.error); }
    return j;
  };
  const cardEl = (c, small) => {
    const d = document.createElement("div");
    if (!c || c === "??") { d.className = "card back" + (small ? " sm" : ""); d.textContent = "?"; return d; }
    const suit = c[1];
    d.className = "card " + suit + (small ? " sm" : "");
    d.innerHTML = `<span>${c[0] === "T" ? "10" : c[0]}${SUIT[suit]}</span>`;
    return d;
  };
  const mini = (cards) => `<span class="minicards">${(cards || []).map(c => `<span class="mc ${c[1]}">${c[0] === "T" ? "10" : c[0]}${SUIT[c[1]]}</span>`).join("")}</span>`;
  const cardsFromInts = (ints) => ints.map(i => "23456789TJQKA"[i >> 2] + "cdhs"[i & 3]);
  const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const download = (blob, name) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000); };
  const logLine = (html) => { const l = $("#log"); l.insertAdjacentHTML("beforeend", `<div>${html}</div>`); l.scrollTop = l.scrollHeight; };

  // ------------------------------------------------------------ render
  const buyinText = (ss) => (ss.buyins > 1 || ss.topups ? `(${ss.buyins}× eingekauft${ss.topups ? `, ${ss.topups}× aufgefüllt` : ""})` : "");
  let appliedCfg = "";
  function render(st) {
    if (replay) endReplay();
    S = st;
    appliedCfg = JSON.stringify(st.cfg);
    closeSheet();
    lock();
    $("#handno").textContent = st.hand_no;
    const sn = $("#sess-net"); sn.textContent = sign(st.session.net_bb); sn.className = "num " + (st.session.net_bb >= 0 ? "pos" : "neg");
    const ss = st.session;
    $("#stackinfo").classList.toggle("hidden", ss.mode !== "cash");
    if (ss.mode === "cash") {
      $("#stack").textContent = fmt(bb(st.seats[0].stack), 1) + " bb";
      $("#buyins").textContent = buyinText(ss);
    }
    $("#btn-topup").classList.toggle("hidden", !(ss.mode === "cash" && ss.can_topup));

    drawTable(st);
    renderControls(st);
    // rebuys and top-ups change the stack: say so on screen (the log is hidden on phones)
    const note = (st.notices || []).join(" · "), key = st.hand_no + note;
    if (note && key !== noted) hint(note);
    noted = key;
  }
  let noted = "";

  // board, pot and seats: used by the live game and by the replay of a finished hand
  function drawTable(st) {
    const styles = st.styles || (S && S.styles);
    // board + pot
    const board = $("#board"); board.innerHTML = "";
    // after a showdown the winner's five cards stand out and the rest steps back
    const best = st.over && st.best && st.best.length ? new Set(st.best) : null;
    const mark = (el, c, owner) => { if (best) el.classList.add(owner && best.has(c) ? "hl" : "dim"); return el; };
    st.board.forEach(c => board.appendChild(mark(cardEl(c), c, true)));
    const runout = st.runout || [];
    runout.forEach(c => { const el = cardEl(c); el.classList.add("rest"); board.appendChild(el); });
    for (let i = st.board.length + runout.length; i < 5; i++) { const ph = document.createElement("div"); ph.className = "card"; ph.style.opacity = ".08"; board.appendChild(ph); }
    const line = st.over && st.line;
    $("#pot").textContent = line || `Pot ${fmt(bb(st.pot), 1)} bb`;
    $("#pot").classList.toggle("result", !!line);

    // seats
    const n = st.seats.length;
    const wrap = $("#seats"); wrap.innerHTML = "";
    const W = $("#table").clientWidth || 800, H = $("#table").clientHeight || 400;
    // phones lay the seats out as a grid (style.css), so nothing is scaled down there
    const phone = isPhone();
    const scale = phone ? 1 : Math.max(0.6, Math.min(1, W / 760));
    const halfW = ((n >= 7 ? 56 : 66) + 4) * scale, halfH = 72 * scale;
    const xr = Math.min(41, (W / 2 - halfW) / W * 100), yr = Math.min(36, (H / 2 - halfH) / H * 100 + 8);
    st.seats.forEach((s, i) => {
      const ang = Math.PI / 2 + (2 * Math.PI * i) / n;
      const x = 50 + xr * Math.cos(ang), y = 50 + yr * Math.sin(ang);
      const el = document.createElement("div");
      el.className = "seat" + (n >= 7 ? " compact" : "") + (s.is_hero ? " hero" : "") + (s.folded ? " folded" : "") + (st.over || st.replay ? " shown" : "") + (st.to_act === i && !st.over ? " toact" : "") + (st.over && st.winners.includes(i) ? " winner" : "");
      if (!phone) { el.style.left = x + "%"; el.style.top = y + "%"; }
      if (scale < 1) el.style.transform = `translate(-50%,-50%) scale(${scale.toFixed(2)})`;
      const net = st.over ? (s.won - s.invested) : 0;
      // narrow seats: the yellow badge marks the dealer, "D ·" only where the position does not already say it
      const pos = `<span class="pos ${i === st.button ? "btn" : ""}">${i !== st.button ? "" : !phone ? "D · " : s.position === "BTN" ? "" : "D "}${s.position}</span>`;
      const chip = !st.over && s.street_invested > 0 ? `<span class="bet">${fmt(bb(s.street_invested), 1)}</span>` : "";
      const res = net ? `<span class="res ${net > 0 ? "won" : "lost"}">${sign(bb(net))}</span>` : "";
      el.dataset.pos = s.position;
      el.dataset.idx = i;
      // without chips: out of this hand, or bust at its end (his last cards stay on screen then)
      const gone = !s.is_hero && (s.free || (s.out && !(s.stack > 0)));
      const empty = gone && !(s.cards || []).length;
      const add = gone && s.free && !st.replay ? '<span class="addp">+ Neuer Spieler</span>' : "";
      if (gone) { el.classList.add("free"); el.dataset.free = "1"; }
      if (empty) el.classList.add("empty");
      const info = s.is_hero || gone ? "" : `<i class="info" aria-label="Wer ist das?">i</i>`;
      if (empty) {
        el.innerHTML = `<div class="box"><div class="name">Platz frei</div><div class="gap">${add ? '<span class="addp">+ Neuer<br>Spieler</span>' : ""}</div></div>`;
      } else if (phone) {
        // every seat has the same fixed lines, so nothing moves when bets, names and results come and go
        const stack = s.allin && !st.over ? "All-in" : !s.is_hero && st.over && s.hand_name ? s.hand_name : `${fmt(bb(s.stack), 1)} bb`;
        const hn = s.is_hero && s.hand_name ? `<span class="hn">${s.hand_name}</span>` : "";
        // opponents: the position shares the stack line, so it never covers a name; a shown hand takes the line
        const line = s.is_hero || (st.over && s.hand_name) ? stack : `${s.position ? pos : "neu · "}${stack}`;
        el.innerHTML = `<div class="box">${s.is_hero ? pos : ""}<div class="name">${s.name}${info}</div><div class="stack">${line}</div><div class="cards"></div><div class="slot">${add || `${hn}${res || chip}`}</div></div>`;
      } else {
        el.innerHTML = `<div class="box">${s.position ? pos : ""}
        ${net ? `<span class="net ${net > 0 ? "pos" : "neg"}">${sign(bb(net))}</span>` : ""}
        <div class="name">${s.name}${info}</div>
        <div class="style">${styles && styles[s.style] ? styles[s.style].label : ""}</div>
        <div class="stack">${fmt(bb(s.stack), 1)} bb${s.allin && !st.over ? " · All-in" : ""}</div>
        <div class="cards"></div>
        <div class="handname">${add || s.hand_name || ""}</div></div>`;
      }
      const cs = el.querySelector(".cards");
      (s.cards || []).forEach(c => cs.appendChild(mark(cardEl(c, true), c, st.winners.includes(i))));
      wrap.appendChild(el);
      if (!phone && chip) {
        const b = document.createElement("div");
        b.className = "bet";
        b.style.left = (50 + 24 * Math.cos(ang)) + "%"; b.style.top = (50 + 17 * Math.sin(ang)) + "%";
        b.textContent = fmt(bb(s.street_invested), 1);
        wrap.appendChild(b);
      }
    });
  }

  function renderControls(st) {
    // actions
    const legal = st.legal;
    const over = st.over;
    $("#btn-fold").disabled = over || !legal;
    $("#btn-check").disabled = over || !legal;
    $("#btn-raise").disabled = over || !legal || !legal.raise;
    ["#btn-next", "#btn-review", "#banner"].forEach(id => $(id).classList.toggle("hidden", !over));
    ["#btn-fold", "#btn-check", "#btn-raise", "#sizing"].forEach(id => $(id).classList.toggle("hidden", over));
    $("#btn-fold").classList.toggle("free", !over && !!legal && legal.check);
    $("#sizing").classList.remove("custom");
    $("#sizing").style.visibility = (over || !legal || !legal.raise) ? "hidden" : "visible";
    if (legal && !over) {
      $("#btn-check").innerHTML = legal.call ? `Mitgehen ${fmt(bb(legal.call_amount), 1)} <kbd>C</kbd>` : `Checken <kbd>C</kbd>`;
      if (legal.raise) setupSizing(legal);
      else $("#raise-label").textContent = "Erhöhen";
    }

    // result
    if (over && st.result) {
      const r = st.result;
      const hero = r.seats[0];
      // who won and why is the line at the table; here only the money
      $("#banner").innerHTML = `<b class="num ${hero.net_bb >= 0 ? "pos" : "neg"}">${sign(hero.net_bb)} bb</b><span>${st.need_player ? "Alle Gegner sind raus.<br>Tippe auf einen freien Platz." : `Pot ${fmt(bb(st.pot), 1)} bb${(st.runout || []).length ? "<br>Blasse Karten: nicht mehr ausgeteilt" : ""}`}</span>`;
    }

    renderCoach(st.coach);

    // log
    renderLog(st);
    if (over && st.review) { renderReview(st.review, st.hand_id, "", st.seats[0].cards, st.board, st.runout); statsDirty = true; if ($("#tab-stats").classList.contains("on")) loadStats(); if ($("#tab-history").classList.contains("on")) loadHistory(); }
    scheduleDeal();
  }

  // auto-deal waits while something is open to read
  const reading = () => !!replay || !$("#sheet").classList.contains("hidden") || document.body.classList.contains("panel");
  function scheduleDeal() {
    clearTimeout(autoTimer);
    if (S && S.over && !S.need_player && $("#autodeal").checked) autoTimer = setTimeout(() => (reading() ? scheduleDeal() : next()), Math.max(300, parseInt($("#delay").value || "0", 10)));
  }

  let lastLogged = { hand: -1, n: 0, street: null };
  const logStack = [];  // the log as it was before each of my actions, for undo
  function renderLog(st) {
    if (st.hand_no !== lastLogged.hand) {
      $("#log").innerHTML = ""; lastLogged = { hand: st.hand_no, n: 0, street: null };
      (st.notices || []).forEach(t => logLine(`<span class="notice">${esc(t)}</span>`));
      logLine(`<span class="st">— Runde #${st.hand_no} · du sitzt ${st.seats[0].position} · ${(st.seats[0].cards || []).map(c => (c[0] === "T" ? "10" : c[0]) + SUIT[c[1]]).join(" ")}${st.session.mode === "cash" ? ` · Stapel ${fmt(bb(st.seats[0].stack), 1)} bb` : ""} —</span>`);
    }
    const acts = st.last_actions.filter(a => a.n >= lastLogged.n);
    acts.forEach(a => {
      if (a.street !== lastLogged.street && a.n > 0 && a.street !== "preflop") { logLine(`<span class="st">${STREET[a.street]}: ${show(st.board.slice(0, a.street === "flop" ? 3 : a.street === "turn" ? 4 : 5)).join(" ")}</span>`); }
      lastLogged.street = a.street;
      if (a.forced) { lastLogged.n = a.n + 1; return; }
      const me = a.seat === 0;
      logLine(`${me ? "<b>Du</b>" : esc(a.name)} ${actText(a, me, bb(a.amount), bb(a.to))}`);
      lastLogged.n = a.n + 1;
    });
  }

  function actText(a, me, amount, to) {
    if (a.type === "call") return `${me ? "gehst" : "geht"} mit (${fmt(amount, 1)})`;
    if (a.type === "bet") return `setzt ${fmt(to, 1)}`;
    if (a.type === "raise") return `${me ? "erhöhst" : "erhöht"} auf ${fmt(to, 1)}`;
    if (a.type === "fold") return "passt";
    if (a.type === "check") return me ? "checkst" : "checkt";
    return `setzt den ${a.type === "sb" ? "Small" : "Big"} Blind (${fmt(amount, 1)})`;
  }

  // ------------------------------------------------------------ sizing
  function setupSizing(legal) {
    const hero = S.seats[0];
    const pot = S.pot, tc = legal.call_amount;
    const lo = bb(legal.min_raise_to), hi = bb(legal.max_raise_to);
    const inv = bb(hero.street_invested);
    const potAfterCall = bb(pot + tc);
    const toFor = (frac) => inv + bb(tc) + frac * potAfterCall;
    if (S.street === "preflop") {
      const limpers = S.last_actions.filter(a => a.street === "preflop" && a.type === "call" && !a.forced).length;
      if (S.current_bet <= S.bb) {
        presets = [["Klein", 2], ["Normal", 2.5 + limpers], ["Größer", 3 + limpers], ["Groß", 4 + limpers]];
        sizingBB = hero.position === "SB" ? 3 : 2.5 + limpers;
      } else {
        const cb = bb(S.current_bet);
        const oop = hero.position === "SB" || hero.position === "BB";
        presets = [["Klein", cb * 2.5], ["Normal", cb * 3], ["Größer", cb * 3.5], ["Groß", cb * 4]];
        sizingBB = cb * (oop ? 3.5 : 3);
      }
    } else if (tc === 0) {
      presets = [["⅓ Pot", toFor(0.33)], ["½ Pot", toFor(0.5)], ["⅔ Pot", toFor(0.66)], ["Pot", toFor(1)]];
      sizingBB = toFor(0.66);
    } else {
      const cb = bb(S.current_bet);
      presets = [["Klein", cb * 2.2], ["Normal", cb * 2.7], ["Pot", toFor(1)], ["1,5 Pot", toFor(1.5)]];
      sizingBB = cb * 2.7;
    }
    // one button per amount; what reaches the whole stack is "All-in"
    presets = [...presets, ["All-in", hi]].map(([k, v]) => [k, clampSize(v, lo, hi)]);
    presets = presets.filter(([k, v], i) => k === "All-in" || (v < hi && presets.findIndex(q => q[1] === v) === i));
    sizingBB = clampSize(sizingBB, lo, hi);
    const p = $("#presets"); p.innerHTML = "";
    presets.forEach(([k, v]) => { const b = document.createElement("button"); b.innerHTML = `<small>${k}</small><b>${fmt(v, 1)}</b>`; b.onclick = () => setSize(v); p.appendChild(b); });
    const other = document.createElement("button");
    other.innerHTML = "<small>Andere</small><b>…</b>"; other.onclick = () => { $("#sizing").classList.toggle("custom"); lock(); };
    p.appendChild(other);
    const sl = $("#slider"); sl.min = lo; sl.max = hi; sl.step = 0.5;
    setSize(sizingBB);
  }
  const clampSize = (v, lo, hi) => Math.min(hi, Math.max(lo, Math.round(v * 2) / 2));
  function setSize(v) {
    if (!S || !S.legal || !S.legal.raise) return;
    const lo = bb(S.legal.min_raise_to), hi = bb(S.legal.max_raise_to);
    sizingBB = clampSize(v, lo, hi);
    $("#slider").value = sizingBB; $("#amount").value = String(sizingBB).replace(".", ",");
    $("#raise-label").textContent = (sizingBB >= hi ? "All-in " : S.current_bet === 0 ? "Setzen " : "Erhöhen auf ") + fmt(sizingBB, 1) + "\u00a0bb";
    [...$("#presets").children].forEach((b, i) => b.classList.toggle("on", !!presets[i] && Math.abs(presets[i][1] - sizingBB) < 0.01));
  }
  // the buttons stay usable under an open explanation, which closes when one of them is used
  $("#actions .row").addEventListener("click", () => $("#sheet").classList.add("hidden"));
  $("#presets").addEventListener("click", e => { const b = e.target.closest("button"); if (b && b !== b.parentNode.lastChild) $("#sizing").classList.remove("custom"); });
  $("#btn-presets").onclick = () => { $("#sizing").classList.remove("custom"); lock(); };
  $("#slider").oninput = (e) => setSize(parseFloat(e.target.value));
  $("#amount").onchange = (e) => { const v = parseFloat(e.target.value.replace(",", ".")); setSize(Number.isFinite(v) ? v : sizingBB); };

  // ------------------------------------------------------------ actions
  async function act(kind, to) {
    if (replay || busy || !S || S.over || !S.legal) return;
    busy = true;
    logStack.push({ html: $("#log").innerHTML, at: { ...lastLogged } });
    try { render(await api("/api/act", { action: kind, to: Math.round((to || 0) * S.bb) })); } finally { busy = false; }
  }
  const fold = () => (S && !S.over && S.legal && S.legal.check && !replay ? hint("Checken kostet nichts, passen musst du hier nicht. Tipp auf „Checken“.") : act("fold"));
  const check = () => act(S && S.legal && S.legal.call ? "call" : "check");
  const raise = () => act("raise", sizingBB);
  // ------------------------------------------------------------ one finished hand: explain, replay, copy
  const handCache = {};  // id -> /api/hand/<id> (analysis and replay frames included)
  const forgetHands = () => Object.keys(handCache).forEach(k => delete handCache[k]);
  const loadHand = async (id) => {
    if (handCache[id]) return handCache[id];
    const h = await api("/api/hand/" + id);
    if (!h.error) handCache[id] = h;
    return h;
  };
  const show = (cards) => (cards || []).map(x => (x[0] === "T" ? "10" : x[0]) + (SUIT[x[1]] || x[1]));
  const pct = (v) => (v === null ? "–" : v + " %");
  const chanceRows = (s) => s.opponents === 0 ? [["Gewinnchance", "Alle Gegner hatten schon aufgegeben"]]
    : [...s.chances, ["Gegen ihre echten Karten (hinterher gesehen)", pct(s.chance_real)]];

  function handForAI(id, h) {
    const raw = h.raw, chips = (x) => Math.round(x / raw.bb * 10) / 10;
    const hero = raw.seats.find(s => s.is_hero);
    return {
      runde: id,
      meine_position: hero.position,
      meine_karten: show(cardsFromInts(hero.cards)),
      tischkarten: show(cardsFromInts(raw.board)),
      nicht_mehr_ausgeteilt: raw.runout && raw.runout.length ? show(cardsFromInts(raw.runout)) : undefined,
      spieler: raw.seats.filter(s => !s.out).map(s => ({ name: s.name, position: s.position, karten: show(cardsFromInts(s.cards)), blatt: s.hand_name || undefined, gepasst: s.folded, ergebnis_bb: chips(s.net) })),
      phasen: h.analysis.streets.map(s => ({
        phase: s.label, tisch: show(s.board), ausgeteilt: s.dealt, nach_meinem_ausstieg: s.after_exit, verlauf: s.actions, mein_blatt: s.made,
        gewinnchance_geschaetzt: s.chances.length ? Object.fromEntries(s.chances) : undefined, gewinnchance_mit_echten_karten: s.chance_real === null ? undefined : pct(s.chance_real),
        meine_zuege: h.review.decisions.filter(d => d.street === s.street).map(d => ({ aktion: d.simple.act || ACT[d.chosen], urteil: WORD[d.verdict], warum: d.simple.why, erklaerung: d.simple.explain, merkmale: d.simple.tags, laut_tabelle: d.simple.chart, besser: d.simple.best || undefined, zahlen: Object.fromEntries(d.simple.facts) })),
      })),
      ende: h.analysis.end,
      fazit: h.analysis.takeaway,
    };
  }
  function analysisHTML(h) {
    const streets = h.analysis.streets.map(s => {
      const tags = (s.dealt ? "" : '<span class="tagx">nicht mehr ausgeteilt</span>') + (s.after_exit ? '<span class="tagx">nach deinem Ausstieg</span>' : "");
      return `<section class="street${s.after_exit || !s.dealt ? " after" : ""}"><h3>${s.label} ${s.board.length ? mini(s.board) : ""} ${tags}</h3>
        ${s.actions.length ? `<div class="actlog">${s.actions.map(a => `<div>${esc(a)}</div>`).join("")}</div>` : ""}
        <p class="made">${s.after_exit || !s.dealt ? "Du hättest gehabt" : "Du hattest"}: <b>${esc(s.made)}</b></p>
        ${factsHTML(chanceRows(s))}
        ${h.review.decisions.filter(d => d.street === s.street).map(d => decisionHTML(d, true)).join("")}</section>`;
    }).join("");
    return `<p class="muted">Die geschätzte Chance beruht nur auf dem, was die Gegner bis dahin getan haben. „Hinterher gesehen“ rechnet mit ihren echten Karten; die kanntest du beim Spielen nicht.</p>
      ${streets}<section class="street"><h3>Ende</h3><p>${esc(h.analysis.end)}</p><h3>Was du mitnimmst</h3><div class="summary">${esc(h.analysis.takeaway)}</div></section>`;
  }
  async function explainHand(id, btn) {
    const box = $("#rv-analysis"), list = $("#rv-list");
    if (box.innerHTML) {  // second tap closes it again
      const open = box.classList.toggle("hidden");
      list.classList.toggle("hidden", !open); btn.textContent = open ? "Alles erklären" : "Kurz zeigen";
      return;
    }
    btn.disabled = true; btn.textContent = "Rechne …";
    const h = await loadHand(id);
    btn.disabled = false;
    if (h.error) { btn.textContent = "Alles erklären"; return; }
    box.innerHTML = analysisHTML(h); list.classList.add("hidden"); btn.textContent = "Kurz zeigen";
  }
  async function copyHand(id, btn) {
    const h = await loadHand(id);
    if (h.error) return;
    const data = { frage: "Erkläre mir diese Texas-Hold'em-Runde auf Deutsch in einfachen Worten, Phase für Phase: Was war gut, was schlecht, was wäre besser gewesen und was lerne ich daraus? Alle Beträge in Big Blinds. Die Gegnerkarten habe ich erst nach der Hand gesehen.", ...handForAI(id, h) };
    if (await toClipboard(JSON.stringify(data, null, 1))) btn.textContent = "Kopiert ✓";
  }

  let replay = null;  // { frames, i, y } while a finished hand is being shown; the live state S stays untouched
  const frameState = () => replay.frames[replay.i].state;
  function showFrame() {
    const f = replay.frames[replay.i];
    $("#rp-caption").innerHTML = `<div class="muted">Runde ${replay.id} · ${replay.i + 1}/${replay.frames.length}</div><div class="rp-what">${esc(f.caption)}</div>${f.verdict ? `<div class="rp-verdict"><span class="badge ${f.verdict.verdict}">${WORD[f.verdict.verdict]}</span> ${esc(f.verdict.why)}</div>` : ""}`;
    $("#rp-back").disabled = replay.i === 0;
    $("#rp-fwd").disabled = $("#rp-end").disabled = replay.i === replay.frames.length - 1;
    drawTable(frameState());
  }
  function stepReplay(d) { replay.i = Math.max(0, Math.min(replay.frames.length - 1, replay.i + d)); showFrame(); }
  async function watchHand(id) {
    const h = await loadHand(id);
    if (h.error || busy) return;
    clearTimeout(autoTimer);
    replay = { id, i: 0, y: window.scrollY, panel: document.body.classList.contains("panel"), top: $("#tab-review").scrollTop, frames: h.replay.map(f => ({ caption: f.caption, verdict: f.verdict, state: { ...f.state, replay: true } })) };
    document.body.classList.remove("panel");
    document.body.classList.add("replay");
    $("#replaybar").classList.remove("hidden");
    showFrame();
    window.scrollTo(0, 0);
  }
  function endReplay() {
    const { y, panel, top } = replay;
    replay = null;
    document.body.classList.remove("replay");
    $("#replaybar").classList.add("hidden");
    drawTable(S);
    if (panel) { document.body.classList.add("panel"); $("#tab-review").scrollTop = top; }
    window.scrollTo(0, y);
    lock();
    scheduleDeal();
  }
  $("#rp-back").onclick = () => stepReplay(-1); $("#rp-fwd").onclick = () => stepReplay(1);
  $("#rp-end").onclick = () => stepReplay(1e9); $("#rp-leave").onclick = () => endReplay();

  async function toClipboard(text) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      const ok = document.execCommand("copy"); t.remove();
      if (!ok) { alert("Der Browser hat das Kopieren nicht erlaubt."); return false; }
    }
    return true;
  }
  // the verdict on screen with its situation; mid-hand the opponents' cards stay out (the page does not have them)
  async function copyVerdict(c, btn) {
    const show = (cards) => (cards || []).map(x => (x[0] === "T" ? "10" : x[0]) + (SUIT[x[1]] || x[1]));
    const data = {
      frage: "Erkläre mir in einfachen Worten, warum diese Bewertung meines Pokerzugs (Texas Hold'em) richtig oder falsch ist und was ich daraus lernen soll. Alle Beträge in Big Blinds.",
      meine_karten: show(S.seats[0].cards), meine_position: S.seats[0].position, tisch_beim_zug: show(c.tisch), pot_beim_zug: c.pot,
      bewertet: { phase: STREET[c.street], meine_aktion: c.act || ACT[c.chosen], urteil: WORD[c.verdict], warum: c.why, besser: c.best || undefined, erklaerung: c.explain, merkmale: c.tags, laut_tabelle: c.chart, zahlen: Object.fromEntries(c.facts || []) },
      verlauf_bis_zum_zug: c.verlauf,
    };
    if (S.over && S.hand_id) data.was_danach_kam_ganze_hand = handForAI(S.hand_id, await loadHand(S.hand_id));
    if (await toClipboard(JSON.stringify(data, null, 1))) btn.textContent = "Kopiert ✓";
  }

  // a tab left open keeps running the old page: offer a reload once a newer one is published
  async function checkVersion() {
    if (!window.PT_BUILD || $("#newver")) return;
    try {
      const r = await fetch("version.txt?t=" + Date.now(), { cache: "no-store" });
      const v = r.ok ? (await r.text()).trim() : "";
      if (!v || v === window.PT_BUILD) return;
      const b = document.createElement("button");
      b.id = "newver"; b.textContent = "Neue Version da: hier neu laden";
      b.onclick = () => location.replace(location.pathname + "?v=" + v);
      document.body.appendChild(b);
    } catch (e) { /* offline: keep playing */ }
  }
  async function undo() {
    if (replay || busy || !S || !S.can_undo) return;
    clearTimeout(autoTimer);
    busy = true;
    try { const st = await api("/api/undo", {}); if (!st.error) {
      const l = logStack.pop(); if (l) { $("#log").innerHTML = l.html; lastLogged = l.at; }
      // the finished hand is gone again: no solution, result or analysis of this deal may stay on screen
      lastVerdict = null; forgetHands(); statsDirty = true;
      $("#tab-review").innerHTML = '<p class="muted">Nach der Hand stehen hier alle deine Züge.</p>';
      render(st);
    } } finally { busy = false; }
  }
  async function next() {
    checkVersion();
    clearTimeout(autoTimer);
    if (replay || busy || !S || !S.over) return;
    if (S.need_player) return hint("Alle Gegner sind raus. Tippe auf einen freien Platz, dann kommt ein neuer Spieler.");
    busy = true;
    try { render(await api("/api/next", {})); } finally { busy = false; }
  }
  async function topup() {
    if (replay || busy || !S || !S.over || !S.session.can_topup) return;
    busy = true;
    try { const st = await api("/api/topup", {}); (st.notices || []).forEach(t => logLine(`<span class="notice">${esc(t)}</span>`)); render(st); } finally { busy = false; }
  }
  $("#btn-fold").onclick = fold; $("#btn-check").onclick = check; $("#btn-raise").onclick = raise; $("#btn-next").onclick = next; $("#btn-review").onclick = () => showTab("review"); $("#banner").onclick = () => showTab("review"); $("#btn-topup").onclick = topup;
  $("#autodeal").onchange = () => scheduleDeal();

  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") { if (e.key === "Enter") { e.target.blur(); raise(); } return; }
    const k = e.key.toLowerCase();
    if (replay) { if (k === "arrowleft") stepReplay(-1); else if (k === "arrowright" || k === " ") { e.preventDefault(); stepReplay(1); } else if (k === "escape") endReplay(); return; }
    if (k === "f") fold();
    else if (k === "c") check();
    else if (k === "r" || k === "enter") raise();
    else if (k === " " || k === "n") { e.preventDefault(); next(); }
    else if (k === "a") { $("#autodeal").checked = !$("#autodeal").checked; $("#autodeal").onchange(); }
    else if (k === "t") topup();
    else if (/^[1-5]$/.test(k)) { const p = presets[parseInt(k, 10) - 1]; if (p && S && !S.over) setSize(p[1]); }
    else if (k === "m") setSize(S && S.legal ? bb(S.legal.min_raise_to) : 0);
    else if (k === "p") setSize(S && S.legal ? bb(S.seats[0].street_invested + S.legal.call_amount) + bb(S.pot + S.legal.call_amount) : 0);
    else if (k === "i") setSize(1e9);
    else if (k === "arrowup") { e.preventDefault(); setSize(sizingBB + 1); }
    else if (k === "arrowdown") { e.preventDefault(); setSize(sizingBB - 1); }
    else if (k === "s") showTab("stats"); else if (k === "h") showTab("history"); else if (k === "v") showTab("review");
    else if (k === "?") showTab("terms");
  });
  $("#btn-help").onclick = () => showTab("terms");
  document.querySelectorAll("#tab-terms [data-jump]").forEach(b => b.onclick = () => showTerm(b.dataset.jump));
  // phones: the tabs are their own screen over the table
  function closePanel() { document.body.classList.remove("panel"); lock(); }
  $("#btn-totable").onclick = closePanel;
  $("#btn-menu").onclick = () => showTab($("#tabs button.on").dataset.tab);
  const closeSheet = () => $("#sheet").classList.add("hidden");
  $("#sheet-close").onclick = () => { closeSheet(); lock(); };
  $("#sheet").onclick = (e) => { if (e.target.id === "sheet") { closeSheet(); lock(); } };

  // ------------------------------------------------------------ Android back closes what is on top, not the page
  const layers = [  // topmost first
    [() => !$("#sheet").classList.contains("hidden"), () => { closeSheet(); lock(); }],
    [() => !!replay, () => endReplay()],
    [() => document.body.classList.contains("panel"), () => closePanel()],
  ];
  let guard = false, ownBack = false;  // one extra history entry exists while any layer is open
  function syncHistory() {
    if (ownBack) return;
    const open = layers.some(([isOpen]) => isOpen());
    if (open && !guard) { history.pushState({ layer: 1 }, ""); guard = true; }
    else if (!open && guard) { guard = false; ownBack = true; history.back(); }
  }
  window.addEventListener("popstate", () => {
    if (ownBack) { ownBack = false; syncHistory(); return; }
    guard = false;
    const top = layers.find(([isOpen]) => isOpen());
    if (top) top[1]();
    syncHistory();
  });
  const watcher = new MutationObserver(syncHistory);
  [document.body, $("#sheet")].forEach(el => watcher.observe(el, { attributes: true, attributeFilter: ["class"] }));

  // ------------------------------------------------------------ tabs
  function showTab(name) {
    if (isPhone() && !document.body.classList.contains("panel")) { document.body.classList.add("panel"); lock(); }
    closeSheet();
    document.querySelectorAll("#tabs button[data-tab]").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
    document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + name));
    if (name === "stats") loadStats();
    if (name === "history") loadHistory();
    if (name === "settings") renderSettings();
  }
  document.querySelectorAll("#tabs button[data-tab]").forEach(b => b.onclick = () => showTab(b.dataset.tab));

  // ------------------------------------------------------------ instant verdict
  // the standard rules, always the same words so they stick; trainer/basics.py says which one fits
  function rulesHTML(r) {
    const on = (id) => (r && r.hit === id ? ' class="on"' : "");
    const top = r ? `<p class="r-seat">Du sitzt: ${esc(r.seat)}</p>${r.note ? `<p class="r-note">${esc(r.note)}</p>` : ""}` : "";
    return `<div class="rules"><h3>Merkregeln</h3>${top}
      <p><b>Vor dem Flop, wenn noch niemand erhöht hat:</b></p>
      <ol><li${on("r1")}>Immer erhöhen: ein Paar ab 7; Ass mit König, Dame oder Bube; König mit Dame.</li>
      <li${on("r2")}>Ab der Mitte auch: Ass mit 10; König mit Bube.</li>
      <li${on("r3")}>Spät dran und alle vor dir haben gepasst: auch Ass mit 8 oder höher.</li>
      <li${on("r4")}>Alles andere: passen. (Nicht nur mitgehen.)</li></ol>
      <p${on("vs")}><b>Hat schon jemand erhöht:</b> nur mit Paar ab Bube oder Ass mit König weiterspielen.</p>
      <p><b>Nach dem Flop:</b> <span${on("bet")}>hohes Paar oder besser → setzen.</span> <span${on("nothing")}>Nichts → checken, bei einem Einsatz passen.</span></p>
      <p class="r-places"><b>Plätze:</b> Früh = die ersten zwei nach den beiden Pflichtzahlern. Mitte = die nächsten zwei. Spät = der Geber und der davor (auch der Small Blind, wenn alle gepasst haben).</p></div>`;
  }
  // "UTG: …" reads "Früh (UTG): …" in the sheet
  function plainSeats(facts, r) {
    if (!r || !facts) return facts;
    // already in brackets: "(Small Blind, SB)" rather than brackets in brackets
    const plain = (v) => String(v).replace(/(\()?(UTG\+1|UTG|MP|HJ|CO|BTN|SB|BB)(?![\w+])(\))?/g,
      (all, open, p, close) => !r.words[p] ? all : open && close ? `(${r.words[p].split(" (")[0]}, ${p})` : `${open || ""}${r.words[p]}${close || ""}`);
    return Array.isArray(facts) ? facts.map(([k, v]) => [k, k === "Lage" ? plain(v) : v])
      : Object.fromEntries(Object.entries(facts).map(([k, v]) => [k, k === "Lage" ? plain(v) : v]));
  }
  const WORD = { ok: "Gut", note: "Okay", minor: "Geht besser", major: "Fehler", close: "Knapp, beides in Ordnung" };
  const ACT = { fold: "Passen", check: "Checken", call: "Mitgehen", raise: "Erhöhen" };
  const STREET = { preflop: "Vor dem Flop", flop: "Flop", turn: "Turn", river: "River" };
  const STREET_SHORT = { ...STREET, preflop: "Vor Flop" };
  const factsHTML = (f) => `<table class="facts">${f.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>`;
  const explainHTML = (e, tags) => (e || []).map(t => `<p class="c-exp">${esc(t)}</p>`).join("") + (tags && tags.length ? `<p class="chips">${tags.map(t => `<span>${esc(t)}</span>`).join("")}</p>` : "");
  let lastVerdict = null;  // { c, hand }: stays readable until the first move of the next hand
  function renderCoach(c) {
    const box = $("#coachbox");
    if (c) lastVerdict = { c, hand: S.hand_no };
    const old = !c && lastVerdict && lastVerdict.hand !== S.hand_no;
    if (old) c = lastVerdict.c;
    if (!c) { box.className = "empty"; box.innerHTML = "Nach jedem Zug steht hier, ob er gut war."; return; }
    box.className = old ? "old" : c.verdict;
    // the box is narrow: its first line of text already says "Beides ist in Ordnung"
    const word = c.verdict === "close" ? "Knapp" : WORD[c.verdict];
    const title = old ? `<span>Letzte Runde: ${word}</span>` : `<b>${word}</b><span>${c.act || ACT[c.chosen]} · ${STREET_SHORT[c.street]}</span>`;
    box.innerHTML = `<div class="c-head"><div class="c-title">${title}</div>${!old && S.can_undo ? '<button id="c-undo" class="mini">↩ Nochmal</button>' : ""}<button id="c-more" class="mini">Warum?</button></div>
      ${old ? "" : `<div class="c-why">${esc(c.why)}</div>${c.best ? `<div class="c-best">Besser: <b>${esc(c.best)}</b></div>` : ""}`}`;
    if ($("#c-undo")) $("#c-undo").onclick = undo;
    $("#c-more").onclick = () => openVerdict(c, old);
  }
  function openVerdict(c, old) {
    $("#sheet-title").textContent = `${WORD[c.verdict]} · ${c.act || ACT[c.chosen]} · ${STREET[c.street]}`;
    $("#sheet").classList.add("full");
    $("#sheet-body").innerHTML = `<p class="c-exp">${esc(c.why)}</p>${c.best ? `<p class="c-exp">Besser: <b>${esc(c.best)}</b></p>` : ""}${explainHTML(c.explain, c.tags)}${factsHTML(plainSeats(c.facts, c.rules))}${rulesHTML(c.rules)}${old ? "" : '<button id="c-copy">Für KI kopieren</button>'}`;
    if ($("#c-copy")) $("#c-copy").onclick = (e) => copyVerdict(c, e.currentTarget);
    $("#sheet").classList.remove("hidden");
    $("#sheet .box").scrollTop = 0;
    lock();
  }

  // ------------------------------------------------------------ review
  const summaryText = (n) => n ? `${n} grobe${n === 1 ? "r" : ""} Fehler` : "Keine groben Fehler";
  function decisionHTML(d, inStreet, nth) {
    const s = d.simple;
    if (!s) return `<div class="dec ${d.verdict}"><b>${STREET[d.street]}</b>: ${esc(d.text)}</div>`;
    return `<div class="dec ${d.verdict}">
      <div class="top"><span>${inStreet === true ? "<b>Dein Zug</b>" : `<b>${STREET[d.street]}${nth ? `, ${nth}. Zug` : ""}</b> ${d.board ? mini(d.board.split(" ")) : ""}`}</span><span>${s.act || ACT[d.chosen]}</span></div>
      <div class="choice"><span class="badge ${d.verdict}">${WORD[d.verdict]}</span> ${esc(s.why)}</div>
      ${s.best ? `<div class="text">Besser: <b>${esc(s.best)}</b></div>` : ""}
      <details><summary>Warum?</summary>${explainHTML(s.explain, s.tags)}${factsHTML(s.facts)}</details></div>`;
  }
  function renderReview(rv, handId, extra, cards, board, rest) {
    const net = rv.net_bb;
    $("#tab-review").innerHTML = `
      <div class="rv-head"><span class="hand">${handWords(rv.hand)} <span class="muted rv-pos" data-pos="${rv.position}">Platz: ${rv.position}</span></span><span class="num ${net >= 0 ? "pos" : "neg"}" style="font-size:18px;font-weight:700;white-space:nowrap">${sign(net)} bb</span></div>
      <div class="rv-cards">${mini(cards)}${(board && board.length) || (rest && rest.length) ? `<span class="muted">Tisch</span>${mini(board)}${rest && rest.length ? `<span class="rest">${mini(rest)}</span>` : ""}` : ""}</div>
      ${handId ? '<div class="rv-buttons"><button id="rv-explain">Alles erklären</button><button id="rv-watch">Runde ansehen</button><button id="rv-copy">Runde kopieren</button></div>' : ""}
      <div class="summary ${rv.n_mistakes ? "bad" : "good"}">${handId ? `<span class="muted">Runde ${handId} · </span>` : ""}${summaryText(rv.n_mistakes)}${rv.n_minor ? ` <span class="muted">· ${rv.n_minor} Kleinigkeit${rv.n_minor > 1 ? "en" : ""}</span>` : ""}</div>
      ${rv.result ? `<p class="rv-result">${esc(rv.result)}</p>` : ""}
      <div id="rv-analysis"></div>
      <div id="rv-list">
      ${rv.decisions.length ? rv.decisions.map((d, i) => { const same = rv.decisions.filter(o => o.street === d.street); return decisionHTML(d, false, same.length > 1 ? same.indexOf(d) + 1 : 0); }).join("") : '<p class="muted">Du musstest nichts entscheiden.</p>'}
      ${extra || ""}</div>
      `;
    $("#tab-review").scrollTop = 0;
    if (!handId) return;
    $("#rv-explain").onclick = (e) => explainHand(handId, e.currentTarget);
    $("#rv-watch").onclick = () => watchHand(handId);
    $("#rv-copy").onclick = (e) => copyHand(handId, e.currentTarget);
  }
  // ------------------------------------------------------------ stats
  const LABELS = {
    bb_per_100: ["Gewinn je 100 Hände (bb)", "Über null gewinnst du."],
    vpip: ["Hände gespielt %", "Wie oft du vor dem Flop freiwillig Geld setzt."],
    pfr: ["Vor dem Flop erhöht %", "Wie oft du dabei selbst erhöhst."],
    three_bet: ["Nachgesteigert %", "Jemand erhöht, du erhöhst noch einmal."],
    fold_to_3bet: ["Nach Nachsteigern gepasst %", "Deine Erhöhung wird überboten und du gibst auf."],
    ats: ["Blinds angegriffen %", "Alle haben gepasst, du erhöhst von hinten."],
    cbet: ["Flop weitergesetzt %", "Du hast am Anfang erhöht und setzt nach den ersten drei offenen Karten gleich wieder."],
    fold_to_cbet: ["Gegen Weitersetzen gepasst %", "Der Erhöher setzt nach und du gibst auf."],
    af: ["Angriffslust", "Wie oft du setzt oder erhöhst, je einmal Mitgehen."],
    wtsd: ["Bis zum Aufdecken %", "Wie oft du nach dem Flop bis zum Schluss bleibst."],
    wsd: ["Beim Aufdecken gewonnen %", "Wie oft deine Hand dann die beste ist."],
    wwsf: ["Nach Flop gewonnen %", "Wie oft du den Pot holst, wenn du den Flop siehst."],
  };
  async function loadStats() {
    if (!statsDirty && $("#tab-stats").innerHTML) return;
    const s = await api("/api/stats");
    statsDirty = false;
    if (!s.hands) { $("#tab-stats").innerHTML = '<p class="muted">Noch keine Hände.</p>'; return; }
    const T = s.targets || {};
    const TARGETS = Object.fromEntries(Object.entries(T).filter(([k, v]) => Array.isArray(v)).map(([k, v]) => [k, `${fmt(v[0], 1)}–${fmt(v[1], 1)}`]));
    const tiles = Object.entries(LABELS).map(([k, [label, what]]) =>
      `<div class="tile"><div class="k">${label}</div><div class="v ${k === "bb_per_100" ? (s[k] >= 0 ? "num pos" : "num neg") : ""}">${num(s[k])}</div>${TARGETS[k] ? `<div class="t">Ziel ${TARGETS[k]}</div>` : ""}<div class="t">${what}</div></div>`).join("");
    const main = s.leaks.slice(0, 3).map(l => `<div class="leak ${l.level}">${l.text}${l.stat ? `<div class="muted">${l.stat}: ${num(l.value)} (Ziel ${l.target})</div>` : ""}</div>`).join("");
    const rest = s.leaks.slice(3).map(l => `<div class="leak ${l.level}">${l.text}${l.stat ? `<div class="muted">${l.stat}: ${num(l.value)} (Ziel ${l.target})</div>` : ""}</div>`).join("");
    const pos = Object.entries(s.positions).map(([p, v]) => `<tr data-pos="${p}"><td>${p}</td><td>${v.hands}</td><td>${num(v.vpip)}</td><td>${num(v.pfr)}</td><td class="num ${v.net_bb >= 0 ? "pos" : "neg"}">${sign(v.net_bb)}</td><td>${num(v.bb_per_100)}</td></tr>`).join("");
    const mistakes = s.top_mistakes.length ? s.top_mistakes.map(([t, c]) => `<tr><td>${t}</td><td>${c}</td></tr>`).join("") : "<tr><td class='muted'>keine</td><td></td></tr>";
    const hands = (arr) => arr.map(([h, n, net]) => `<tr><td>${handWords(h)}</td><td>${n}</td><td class="num ${net >= 0 ? "pos" : "neg"}">${sign(net)}</td></tr>`).join("");
    const cash = S.session.mode === "cash" ? ` ${buyinText(S.session)}` : "";
    const c = s.coach;
    $("#tab-stats").innerHTML = `
      <p class="st-head"><b>${s.hands} Hände</b>, davon heute ${S.session.hands}. Ergebnis: <b class="num ${s.net_bb >= 0 ? "pos" : "neg"}">${sign(s.net_bb)} bb</b>${cash}</p>
      <button id="st-copy">Für KI kopieren</button>
      <h3>Das Wichtigste</h3>${main || '<p class="muted">Keine große Schwachstelle in den Zahlen.</p>'}
      ${chartSVG(s.cumulative)}
      <details class="guide"><summary>Ausführliche Analyse</summary>
      ${rest}
      ${c ? `<div class="coach">${c.profile ? `<div class="prof">Du spielst wie: <b>${esc(c.profile)}</b></div>` : ""}
        ${c.vs_you.map(t => `<div class="vs">${esc(t)}</div>`).join("")}
        ${c.fixes.length ? `<div class="fixh">Das solltest du ändern, in dieser Reihenfolge</div>${c.fixes.map((t, i) => `<div class="fix"><b>${i + 1}.</b> ${esc(t)}</div>`).join("")}` : ""}</div>` : ""}
      <h3>Kennzahlen (Ziele: ${T.label || ""})</h3><div class="grid">${tiles}</div>
      <p class="muted">Grobe Fehler je 100 Hände: ${num(s.mistakes_per_100)}</p>
      <h3>Nach Sitzplatz</h3><table class="t"><tr><th>Platz</th><th>Hände</th><th>gespielt %</th><th>erhöht %</th><th>bb</th><th>je 100</th></tr>${pos}</table>
      <h3>Häufigste Fehler</h3><table class="t"><tr><th>Fehler</th><th>Anzahl</th></tr>${mistakes}</table>
      <div class="grid" style="grid-template-columns:1fr 1fr;margin-top:12px">
        <div><h3>Beste Hände</h3><table class="t"><tr><th>Hand</th><th>Mal</th><th>bb</th></tr>${hands(s.best_hands)}</table></div>
        <div><h3>Schlechteste Hände</h3><table class="t"><tr><th>Hand</th><th>Mal</th><th>bb</th></tr>${hands(s.worst_hands)}</table></div>
      </div></details>`;
    $("#st-copy").onclick = (e) => copyReport(e.currentTarget);
  }
  // one text over all hands for an AI coach. Building it can take longer than the browser lets a tap
  // write the clipboard: then the button keeps the text and the next tap copies it.
  async function copyReport(btn) {
    if (!btn.report) {
      btn.disabled = true; btn.textContent = "Wird erstellt …";
      for (;;) {
        const r = await api("/api/coachreport", {});
        if (r.error) { btn.disabled = false; btn.textContent = "Für KI kopieren"; return; }
        if (r.text) { btn.report = r.text; break; }
        btn.textContent = `Wird erstellt … ${r.done} von ${r.total} Händen`;
        await new Promise(res => setTimeout(res, 30));
      }
      btn.disabled = false;
    }
    let ok = false;
    try { await navigator.clipboard.writeText(btn.report); ok = true; }
    catch (e) {
      const t = document.createElement("textarea"); t.value = btn.report; t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select(); ok = document.execCommand("copy"); t.remove();
    }
    if (ok) { btn.textContent = "Kopiert ✓ Jetzt in den KI-Chat einfügen"; btn.report = null; }
    else if (!btn.tried) { btn.tried = true; btn.textContent = "Fertig. Tippe noch einmal zum Kopieren"; }
    else if (!$("#st-text")) {  // no clipboard at all: show the text to copy by hand
      const t = document.createElement("textarea"); t.id = "st-text"; t.readOnly = true; t.value = btn.report; t.rows = 10;
      btn.after(t); t.select(); btn.textContent = "Bitte den Text unten markieren und kopieren";
    }
  }
  function chartSVG(cum) {
    if (!cum || cum.length < 2) return "";
    const W = 390, H = 120, pad = 6;
    const min = Math.min(0, ...cum), max = Math.max(0, ...cum);
    const x = (i) => pad + (i / (cum.length - 1)) * (W - 2 * pad);
    const y = (v) => H - pad - ((v - min) / (max - min || 1)) * (H - 2 * pad);
    const pts = cum.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const last = cum[cum.length - 1];
    return `<svg class="chart" viewBox="0 0 ${W} ${H}"><line x1="${pad}" y1="${y(0)}" x2="${W - pad}" y2="${y(0)}" stroke="#2a3040"/><polyline fill="none" stroke="${last >= 0 ? "#3ccf74" : "#f05d5d"}" stroke-width="2" points="${pts}"/><text x="${W - pad}" y="${y(last) - 4}" fill="#cfd6e4" font-size="11" text-anchor="end">${sign(last)} bb</text></svg>`;
  }

  // ------------------------------------------------------------ history
  async function loadHistory() {
    const hs = await api("/api/hands?limit=200");
    if (!hs.length) { $("#tab-history").innerHTML = '<p class="muted">Noch keine Hände.</p>'; return; }
    $("#tab-history").innerHTML = `<div class="hrow" style="cursor:default;color:var(--muted);font-size:11px"><span>#</span><span>Hand</span><span>Bewertung</span><span style="text-align:right">bb</span><span></span></div>` +
      hs.map(h => `<div class="hrow" data-id="${h.id}"><span class="muted">${h.id}</span><span>${mini(h.hero_cards.split(" "))}</span><span><span class="pos">${h.hero_position}</span> <span class="sum">${summaryText(h.mistakes)}</span></span><span class="num ${h.net_bb >= 0 ? "pos" : "neg"}" style="text-align:right">${sign(h.net_bb)}</span><span class="dot ${h.mistakes ? "bad" : ""}"></span></div>`).join("");
    document.querySelectorAll("#tab-history .hrow[data-id]").forEach(r => r.onclick = () => openHand(parseInt(r.dataset.id, 10)));
  }
  async function openHand(id) {
    const h = await loadHand(id);
    if (h.error) return;
    const raw = h.raw;
    const board = cardsFromInts(raw.board);
    let log = "", street = null;
    raw.actions.forEach(a => {
      if (a.street !== street) { street = a.street; const nb = street === "flop" ? 3 : street === "turn" ? 4 : street === "river" ? 5 : 0; log += `<div class="st">${STREET[street]} ${show(board.slice(0, nb)).join(" ")}</div>`; }
      const seat = raw.seats[a.seat];
      const who = seat.is_hero ? `<span class="me">Du</span>` : esc(seat.name);
      log += `<div>${who} (${seat.position}) ${actText(a, seat.is_hero, a.amount / raw.bb, a.to / raw.bb)}</div>`;
    });
    const seats = raw.seats.filter(s => !s.out).map(s => `<tr><td>${s.is_hero ? "<b>Du</b>" : esc(s.name)} <span class="muted">${s.position}</span></td><td>${mini(cardsFromInts(s.cards))}</td><td>${s.folded ? '<span class="muted">gepasst</span>' : (s.hand_name || "")}</td><td class="num ${s.net >= 0 ? "pos" : "neg"}">${sign(s.net / raw.bb)}</td></tr>`).join("");
    const extra = `<details class="guide"><summary>Alle Karten und Verlauf</summary><table class="t"><tr><th>Spieler</th><th>Karten</th><th>Blatt</th><th>bb</th></tr>${seats}</table><div class="actlog">${log}</div></details>`;
    renderReview(h.review, id, extra, cardsFromInts(raw.seats.find(s => s.is_hero).cards), board, cardsFromInts(raw.runout || []));
    showTab("review");
    if (window.matchMedia("(max-width:600px)").matches) $("#panel").scrollIntoView();
  }

  // ------------------------------------------------------------ my hands (single-file build: encrypted snapshot of the owner's hands)
  function myHandsHTML() {
    const PT = window.PT || {}, snap = PT.snapshot;
    if (!snap) return "";
    const status = PT.hasKey && PT.hasKey() ? `<div>Schlüssel ist auf diesem Gerät gespeichert. ${PT.lastSync ? esc(PT.lastSync) : "Abgeglichen."}</div><div class="set" style="margin-top:6px"><button id="mh-sync" class="mini">Noch einmal abgleichen</button><button id="mh-forget" class="mini">Schlüssel auf diesem Gerät vergessen</button></div>`
      : `<div>Mit dem Schlüssel des Besitzers holst du sie in diesen Browser (sie kommen zu den vorhandenen dazu).</div><div class="set" style="margin-top:6px"><input type="text" id="mh-key" placeholder="Schlüssel" autocomplete="off" style="width:200px;font:inherit;background:#0f1218;color:var(--text);border:1px solid var(--line);border-radius:6px;padding:5px 8px"><button id="mh-unlock" class="mini">Öffnen</button></div>`;
    return `<div>Mit dieser Seite veröffentlicht: <b>${snap.hands} Hände</b>, Stand ${esc((snap.built || "").slice(0, 16).replace("T", " "))}.</div>${status}${PT.lastError ? `<div style="color:var(--major);margin-top:4px">${esc(PT.lastError)}</div>` : ""}`;
  }
  function wireMyHands() {
    const PT = window.PT || {};
    const refresh = async () => { statsDirty = true; forgetHands(); render(await api("/api/state")); renderSettings(); };
    const un = $("#mh-unlock"); if (un) un.onclick = async () => { un.disabled = true; try { const r = await PT.unlock($("#mh-key").value.trim()); logLine(`<span class="notice">${r.added} deiner Hände übernommen.</span>`); } catch (e) { PT.lastError = e.message; } await refresh(); };
    const sy = $("#mh-sync"); if (sy) sy.onclick = async () => { sy.disabled = true; try { const r = await PT.sync(true); logLine(`<span class="notice">Abgleich: ${r.added} Hände dazugekommen.</span>`); } catch (e) { PT.lastError = e.message; } await refresh(); };
    const fg = $("#mh-forget"); if (fg) fg.onclick = async () => { PT.forgetKey(); await refresh(); };
  }

  // ------------------------------------------------------------ settings
  const openKnobs = {};
  let lastPreset = null;
  const clampStack = () => {
    const el = $("#cfg-stack"), v = parseInt(el.value, 10), ok = Math.max(10, Math.min(500, Number.isFinite(v) ? v : S.cfg.stack_bb));
    if (ok !== v) hint("Der Stapel geht von 10 bis 500 bb.");
    el.value = ok;
  };
  const fmtKnob = (v) => fmt(v, 2);
  function renderSettings() {
    const cfg = S.cfg, styles = S.styles, knobs = S.knobs || [], defaults = S.style_defaults || {}, tpresets = S.table_presets || {};
    const botCfg = (i) => { const b = S.cfg.bots[i - 1]; return typeof b === "string" ? { style: b, params: {} } : (b || { style: "tag", params: {} }); };  // reads S.cfg live: sliders update it without re-rendering
    const opt = (sel) => Object.entries(styles).map(([k, v]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${v.label}</option>`).join("");
    const bots = [];
    for (let i = 1; i < cfg.players; i++) {
      const b = botCfg(i), d = defaults[b.style] || {}, tuned = Object.keys(b.params || {}).length;
      const sliders = knobs.map(k => { const v = b.params && b.params[k.key] !== undefined ? b.params[k.key] : d[k.key]; return `<div class="knob" title="${esc(k.hint)}"><label>${k.label}</label><input type="range" data-seat="${i}" data-key="${k.key}" min="${k.min}" max="${k.max}" step="${k.step}" value="${v}"><span class="kv">${fmtKnob(v)}</span></div>`; }).join("");
      bots.push(`<div class="set"><label>Platz ${i}</label><select class="bot" data-seat="${i}">${opt(b.style)}</select><button class="mini knobtoggle" data-seat="${i}">${openKnobs[i] ? "▾" : "▸"} Feinheiten${tuned ? " •" : ""}</button><span class="muted" style="font-size:11px">${esc(styles[b.style].desc.split(":")[0].split(".")[0])}</span></div>
        ${openKnobs[i] ? `<div class="knobs" data-seat="${i}">${sliders}<button class="mini knobreset" data-seat="${i}">zurück auf ${styles[b.style].label}</button></div>` : ""}`);
    }
    const seated = JSON.stringify(Array.from({ length: cfg.players - 1 }, (_, j) => [botCfg(j + 1).style, Object.keys(botCfg(j + 1).params || {}).length]));
    const selected = (p) => JSON.stringify(p.bots.slice(0, cfg.players - 1).map(st => [st, 0])) === seated;
    const fitting = Object.keys(tpresets).filter(k => selected(tpresets[k]));  // short tables: several share their first seats
    const chosen = fitting.includes(lastPreset) ? lastPreset : fitting[0];
    const presetBtns = Object.entries(tpresets).map(([k, p]) => `<button class="mini tpreset${k === chosen ? " on" : ""}" data-k="${k}" title="${esc(p.desc || "")}">${esc(p.label)}</button>`).join("");
    const guide = `<details class="guide"><summary>Spielertypen: was sie tun und wie du sie schlägst</summary>${Object.entries(styles).map(([k, v]) => `<div class="gt"><b>${esc(v.label)}</b> · ${esc(v.desc)}<div class="ex">So schlägst du ihn: ${esc(v.exploit)}</div></div>`).join("")}</details>`;
    const scrolled = $("#tab-settings").scrollTop;
    $("#tab-settings").innerHTML = `
      <h3>Ablauf</h3>
      <div class="set"><label>Auto-Austeilen</label><input type="checkbox" id="set-autodeal" ${$("#autodeal").checked ? "checked" : ""}></div>
      <div class="set"><label>Pause (ms)</label><input type="number" id="set-delay" value="${$("#delay").value}" min="0" max="5000" step="100"></div>
      <h3>Tisch</h3>
      <div class="set"><label>Spieler</label><select id="cfg-players">${[2, 3, 4, 5, 6, 7, 8].map(n => `<option ${n === cfg.players ? "selected" : ""}>${n}</option>`).join("")}</select></div>
      <div class="set"><label>Modus</label><select id="cfg-mode" style="width:auto">
        <option value="cash" ${cfg.mode === "cash" ? "selected" : ""}>Cashgame – Stapel bleiben</option>
        <option value="practice" ${cfg.mode === "practice" ? "selected" : ""}>Üben – jede Hand mit vollem Stapel</option></select></div>
      <div class="set"><label>${cfg.mode === "cash" ? "Einkauf (bb)" : "Stapel (bb)"}</label><input type="number" id="cfg-stack" value="${cfg.stack_bb}" min="10" max="500"></div>
      ${cfg.mode === "cash" ? '<p class="muted" style="font-size:12px;margin:-4px 0 10px">Alle Stapel bleiben von Hand zu Hand. Bist du pleite, kaufst du automatisch neu ein, und zwischen zwei Händen kannst du <b>auffüllen</b>. Ein Gegner ohne Chips ist raus: Tippe auf seinen freien Platz, dann kommt ein neuer Spieler.</p>' : ""}
      <div class="set"><label>Am Ende alle Karten zeigen</label><input type="checkbox" id="cfg-reveal" ${cfg.reveal_all ? "checked" : ""}></div>
      <h3>Gegner</h3>
      <div class="presets-row">${presetBtns}</div>
      <div id="bots">${bots.join("")}</div>
      <p class="muted" style="font-size:12px">„Feinheiten“ öffnet Regler für diesen Platz. Der Punkt markiert einen veränderten Gegner.</p>
      ${guide}
      <h3>Was der Tisch über dich gemerkt hat</h3>
      <div class="read">${(S.read && S.read.labels ? S.read.labels : []).map(t => `<div>· ${esc(t)}</div>`).join("")}
        ${S.read && S.read.hands >= 8 ? `<div class="muted" style="margin-top:4px">${S.read.hands} Hände beobachtet · gespielt ${Math.round(S.read.vpip * 100)} % · erhöht ${Math.round(S.read.pfr * 100)} % · nachgesteigert ${Math.round(S.read.three_bet * 100)} % · nach drei offenen Karten gleich gepasst ${Math.round(S.read.fold_cbet * 100)} % · bis zum Aufdecken ${Math.round(S.read.wtsd * 100)} %</div>` : ""}</div>
      <p class="muted" style="font-size:12px">Die Gegner passen sich an: Wer oft passt, wird öfter geblufft, wer oft mitgeht, bekommt mehr Einsätze. An einem neuen Tisch beginnt das von vorn.</p>
      ${window.PT_STANDALONE && window.PT.snapshot ? `<h3>Meine Hände (nur Besitzer)</h3><div class="read" id="myhands">${myHandsHTML()}</div>` : ""}
      ${S.lan_urls && S.lan_urls.length ? `<h3>Am Handy spielen</h3><p class="muted" style="font-size:12px">Im selben WLAN ${S.lan_urls.map(u => `<b style="color:var(--text)">${esc(u)}</b>`).join(" oder ")} im Browser des Handys öffnen. Gleicher Tisch, gleiche Hände wie hier.</p>` : ""}
      <h3>Daten</h3>
      <div class="set"><button id="cfg-export">Alle Hände als Datei speichern (JSON)</button><button id="cfg-clear" class="danger">Alle gespeicherten Hände löschen</button></div>
      ${window.PT_STANDALONE ? `<p class="muted" style="font-size:12px">Deine Hände liegen ${window.PT.persistent ? "im Speicher dieses Browsers" : "<b>nur bis zum Schließen dieses Tabs</b> (der Browser-Speicher ist hier nicht verfügbar)"}. Mit der Datenbankdatei kannst du sie sichern oder auf ein anderes Gerät mitnehmen.</p>
      <div class="set"><button id="cfg-savedb">Datenbankdatei speichern</button><button id="cfg-loaddb">Datenbankdatei laden …</button><input type="file" id="cfg-loadfile" accept=".sqlite,.sqlite3,.db" class="hidden"></div>` : ""}
      <div class="apply"><span id="cfg-pending" class="hidden">Änderungen am Tisch noch nicht übernommen</span><button id="cfg-apply">Neuen Tisch starten</button></div>`;
    $("#tab-settings").scrollTop = scrolled;
    const readTable = () => ({ ...S.cfg, stack_bb: parseInt($("#cfg-stack").value, 10) || S.cfg.stack_bb, reveal_all: $("#cfg-reveal").checked });
    const markPending = () => {
      const pending = JSON.stringify(S.cfg) !== appliedCfg;
      $("#cfg-pending").classList.toggle("hidden", !pending);
      $("#cfg-apply").classList.toggle("primary", pending);
    };
    ["#cfg-stack", "#cfg-reveal"].forEach(id => $(id).onchange = () => { clampStack(); S.cfg = readTable(); markPending(); });
    $("#set-autodeal").onchange = (e) => { $("#autodeal").checked = e.target.checked; scheduleDeal(); };
    $("#set-delay").onchange = (e) => { $("#delay").value = e.target.value; };
    markPending();
    $("#cfg-players").onchange = () => { const n = parseInt($("#cfg-players").value, 10); S.cfg = { ...S.cfg, players: n }; renderSettings(); };
    const setBot = (i, b) => { const list = [...S.cfg.bots]; while (list.length < i) list.push({ style: "tag", params: {} }); list[i - 1] = b; S.cfg = { ...S.cfg, bots: list }; };
    document.querySelectorAll("#bots select.bot").forEach(sel => sel.onchange = () => { setBot(+sel.dataset.seat, { style: sel.value, params: {} }); renderSettings(); });
    document.querySelectorAll("#bots .knobtoggle").forEach(b => b.onclick = () => { openKnobs[b.dataset.seat] = !openKnobs[b.dataset.seat]; renderSettings(); });
    document.querySelectorAll("#bots .knobreset").forEach(b => b.onclick = () => { const i = +b.dataset.seat; setBot(i, { style: botCfg(i).style, params: {} }); renderSettings(); });
    document.querySelectorAll("#bots .knobs input[type=range]").forEach(r => r.oninput = () => { const i = +r.dataset.seat, b = botCfg(i); const params = { ...(b.params || {}) }; params[r.dataset.key] = parseFloat(r.value); setBot(i, { style: b.style, params }); r.nextElementSibling.textContent = fmtKnob(parseFloat(r.value)); markPending(); });
    document.querySelectorAll(".tpreset").forEach(b => b.onclick = () => { const p = tpresets[b.dataset.k]; lastPreset = b.dataset.k; S.cfg = { ...S.cfg, players: 8, bots: p.bots.map(st => ({ style: st, params: {} })) }; renderSettings(); });
    $("#cfg-mode").onchange = () => { S.cfg = { ...S.cfg, mode: $("#cfg-mode").value, stack_bb: parseInt($("#cfg-stack").value, 10) || S.cfg.stack_bb }; renderSettings(); };
    $("#cfg-apply").onclick = async () => {
      clampStack();
      const players = parseInt($("#cfg-players").value, 10);
      const body = { players, stack_bb: parseInt($("#cfg-stack").value, 10), mode: $("#cfg-mode").value, reveal_all: $("#cfg-reveal").checked, bots: Array.from({ length: players - 1 }, (_, j) => botCfg(j + 1)) };
      const st = await api("/api/new_table", body);
      lastVerdict = null; lastLogged.hand = -1; logStack.length = 0;
      $("#tab-review").innerHTML = '<p class="muted">Nach der Hand stehen hier alle deine Züge.</p>';
      showTab("review");
      render(st);
      closePanel();
      window.scrollTo(0, 0);
    };
    $("#cfg-clear").onclick = async () => { if (confirm("Wirklich ALLE gespeicherten Hände löschen? Das lässt sich nicht rückgängig machen.")) { await api("/api/clear", {}); forgetHands(); statsDirty = true; render(await api("/api/state")); } };
    $("#cfg-export").onclick = async () => { const r = await fetch("/api/export"); download(await r.blob(), "poker_hands.json"); };
    if (window.PT_STANDALONE) {
      $("#cfg-savedb").onclick = async () => download(await window.PT.saveDB(), "poker_hands.sqlite");
      $("#cfg-loaddb").onclick = () => $("#cfg-loadfile").click();
      wireMyHands();
      $("#cfg-loadfile").onchange = async (e) => {
        const f = e.target.files[0]; e.target.value = "";
        if (!f || !confirm(`Die gespeicherten Hände durch „${f.name}“ ersetzen? Ohne vorheriges Speichern gehen die jetzigen verloren.`)) return;
        try { await window.PT.loadDB(await f.arrayBuffer()); forgetHands(); statsDirty = true; const st = await api("/api/state"); render(st); renderSettings(); logLine(`<span class="notice">${esc(f.name)} geladen: ${st.session.total_hands} Hände. Neuer Tisch gestartet.</span>`); }
        catch (err) { alert("Laden fehlgeschlagen: " + err.message); }
      };
    }
  }

  // ------------------------------------------------------------ boot
  window.addEventListener("resize", () => { if (!isPhone()) document.body.classList.remove("panel"); if (S) drawTable(replay ? frameState() : S); });
  api("/api/state").then(render);
})();
