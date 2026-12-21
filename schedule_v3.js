(function () {
  if (window.__scheduleV3Loaded) return;
  window.__scheduleV3Loaded = true;

  let cached = null;
  let active = false;

  const normCls = (s) => (s || "").toLowerCase().replace(/["'«»“”`\-_\s]|сынып/g, "").trim();
  const normTxt = (s) => (s || "").toLowerCase().replace(/ё/g, "е").replace(/[^a-zа-яәіңғүұқөһ0-9\s]/gi, " ").replace(/\s+/g, " ").trim();

  async function loadSchedule() {
    if (cached) return cached;
    for (const u of ["/schedule_data.json", "/api/schedule"]) {
      try {
        const r = await fetch(u + (u.includes("?") ? "&" : "?") + "v=" + Date.now());
        if (r.ok) {
          const j = await r.json();
          cached = Array.isArray(j.entries) ? j.entries : (Array.isArray(j.rows) ? j.rows : []);
          return cached;
        }
      } catch (_) {}
    }
    throw new Error("schedule_data.json табылмады");
  }

  function getHost() {
    const els = ["#content", ".content", "main .content", "main"].map(s => document.querySelector(s)).filter(Boolean);
    for (const el of els) {
      const b = el.getBoundingClientRect();
      if (b.width > 200 && b.height > 120) return el;
    }
    return els[0] || document.body;
  }

  function getProfile() {
    const st = (typeof state !== "undefined" && state) || {};
    const u = st.user || st.session || st.currentUser || window.__currentUser || {};
    const r = String((typeof role !== "undefined" && role) || u.role || "").toLowerCase();
    const g = u.grade || u.classNum || "";
    const l = u.liter || u.letter || "";
    const raw = u.className || u.class_name || u.class || (g ? `${g}${l}` : "");
    const classes = Array.isArray(u.classes) ? u.classes.map(x => typeof x === "string" ? x : (x && (x.name || x.className || ""))).filter(Boolean) : [];
    if (raw) classes.push(raw);
    return {
      isAdmin: r === "admin" || r === "әкімші",
      classes: [...new Set(classes)],
      group: String(u.group || u.subgroup || "").trim(),
      subject: String(u.subject || u.discipline || "").trim()
    };
  }

  function matchProfile(e, p) {
    if (p.classes.length) {
      const ek = normCls(e.class_name);
      if (!p.classes.some(c => normCls(c) && ek.includes(normCls(c)))) return false;
    }
    if (p.group) {
      const gk = normTxt(p.group).replace(/топ/g, "").trim();
      const eg = normTxt(e.group || "");
      if (gk && eg && !eg.includes(gk)) return false;
    }
    if (p.subject) {
      const sk = normTxt(p.subject).split(" ")[0];
      if (sk.length >= 3 && !normTxt(e.subject).includes(sk)) return false;
    }
    return true;
  }

  const safeProfile = () => {
    try {
      const prof = typeof getProfile === "function" ? getProfile() : null;
      return {
        isAdmin: Boolean(prof && prof.isAdmin),
        classes: Array.isArray(prof && prof.classes) ? prof.classes : [],
        subject: (prof && prof.subject) || "",
      };
    } catch (_) {
      return { isAdmin: false, classes: [], subject: "" };
    }
  };

  async function render() {
    active = true;
    const host = getHost();
    if (!host) return;
    const p = safeProfile();
    const hasProf = p.classes.length > 0 || Boolean(p.subject);

    host.innerHTML = `
      <section class="schedule-page">
        <div class="schedule-header">
          <h2>Сабақ кестесі (2026–27)</h2>
          <p>1-ауысым және 2-ауысым • кабинеттік жүйе</p>
        </div>
        <div class="schedule-controls">
          <label class="sch-check"><input id="sch-mine" type="checkbox" ${!p.isAdmin && hasProf ? "checked" : ""}/><span>Менің кестем</span></label>
          <div class="sch-controls">
          <div class="sch-group" id="sch-shift-btns">
            <span class="sch-lbl">Ауысым:</span>
            <button type="button" class="sch-pill active" data-shift="all">Барлығы</button>
            <button type="button" class="sch-pill" data-shift="1">1-ауысым</button>
            <button type="button" class="sch-pill" data-shift="2">2-ауысым</button>
          </div>
          <div class="sch-group" id="sch-day-btns">
            <span class="sch-lbl">Күн:</span>
            <button type="button" class="sch-pill active" data-day="all">Барлығы</button>
            <button type="button" class="sch-pill" data-day="Дүйсенбі">Дүйсенбі</button>
            <button type="button" class="sch-pill" data-day="Сейсенбі">Сейсенбі</button>
            <button type="button" class="sch-pill" data-day="Сәрсенбі">Сәрсенбі</button>
            <button type="button" class="sch-pill" data-day="Бейсенбі">Бейсенбі</button>
            <button type="button" class="sch-pill" data-day="Жұма">Жұма</button>
          </div>
          <div class="sch-group" id="sch-grade-btns">
            <span class="sch-lbl">Сынып:</span>
            <button type="button" class="sch-pill active" data-grade="all">Барлығы</button>
            <button type="button" class="sch-pill" data-grade="1">1</button>
            <button type="button" class="sch-pill" data-grade="2">2</button>
            <button type="button" class="sch-pill" data-grade="3">3</button>
            <button type="button" class="sch-pill" data-grade="4">4</button>
            <button type="button" class="sch-pill" data-grade="5">5</button>
            <button type="button" class="sch-pill" data-grade="6">6</button>
            <button type="button" class="sch-pill" data-grade="7">7</button>
            <button type="button" class="sch-pill" data-grade="8">8</button>
            <button type="button" class="sch-pill" data-grade="9">9</button>
            <button type="button" class="sch-pill" data-grade="10">10</button>
            <button type="button" class="sch-pill" data-grade="11">11</button>
          </div>
          <input id="sch-q" type="search" placeholder="Пән, кабинет, литера (7Ә)..."/>
        </div>
        </div>
        <div id="sch-body" class="schedule-table-wrap"><p>Жүктелуде...</p></div>
      </section>`;

    const body = host.querySelector("#sch-body");
      const schState = { shift: "all", day: "all", grade: "all" };
      const BAD_CLS = new Set(["№", "пәні", "мүғалімніңаты-жөні", "мұғалімніңаты-жөні"]);
      function readActive(containerId, attr, fallback) {
        const wrap = host.querySelector(containerId);
        if (!wrap) return fallback;
        const active = wrap.querySelector(".sch-pill.active");
        return (active && active.dataset && active.dataset[attr]) || fallback;
      }
      function syncState() {
        schState.shift = readActive("#sch-shift-btns", "shift", "all");
        schState.day   = readActive("#sch-day-btns", "day", "all");
        schState.grade = readActive("#sch-grade-btns", "grade", "all");
      }
    try {
      const entries = await loadSchedule();
      const chk = host.querySelector("#sch-mine");
      let curShift = "all";
      let curDay = "all";
      let curGrade = "all";
      const q = host.querySelector("#sch-q");

        const draw = () => {
          const qRaw = (q && q.value ? q.value : "").trim();
          const qT = normTxt(qRaw);
          const qC = normCls(qRaw);
          const rows = entries.filter(e => {
            const cls = String(e.class_name || "").trim();
            if (BAD_CLS.has(cls)) return false;
            if (curShift !== "all" && String(e.shift) !== curShift) return false;
            if (curDay !== "all" && String(e.day || "").trim() !== curDay) return false;
            if (curGrade !== "all") {
              const m = cls.match(/^(\d{1,2})/);
              if (!m || m[1] !== curGrade) return false;
            }
            if (chk && chk.checked && hasProf && !matchProfile(e, p)) return false;
            if (qRaw) {
              const hay = normTxt([e.class_name, e.subject, e.room, e.day, e.group || ""].join(" "));
              if (!hay.includes(qT) && !(qC && normCls(e.class_name).includes(qC))) return false;
            }
            return true;
          });
          if (!rows.length) {
            body.innerHTML = "<p>Сәйкес сабақ табылмады.</p>";
            return;
          }

          const normTime = (t) => String(t || "").replace(/\s+/g, "").replace(/[–—]/g, "-");
          const times = [...new Set(rows.map(r => normTime(r.time)).filter(Boolean))].sort();
          const classes = [...new Set(
            rows.map(r => String(r.class_name || "").trim()).filter(Boolean)
          )].sort((a, b) => a.localeCompare(b, "kk"));

          const shiftLabel = curShift !== "all" ? `${curShift}-ауысым` : (rows[0] && rows[0].shift ? `${rows[0].shift}-ауысым` : "Ауысым");
          const dayLabel = curDay !== "all" ? curDay : (rows[0] && rows[0].day ? rows[0].day : "КҮН");
          const headTitle = curGrade !== "all" ? `${curGrade}-${dayLabel.toUpperCase()}` : dayLabel.toUpperCase();

          const map = new Map();
          for (const r of rows) {
            const tKey = normTime(r.time);
            const idx = Math.max(0, times.indexOf(tKey));
            const lessonNum = Number(r.lesson || r.period || (idx + 1));
            const cls = String(r.class_name || "").trim();
            map.set(`${lessonNum}|${cls}`, r);
          }

          const headCells = classes.map(c => `<th class="sch-cls-th">${c}</th><th class="sch-cab-th">каб</th>`).join("");
          const bodyRows = Array.from({ length: 7 }, (_, i) => {
            const n = i + 1;
            const tm = times[i] || "";
            const shiftCell = i === 0
              ? `<td class="sch-shift-merge" rowspan="7"><div class="sch-shift-vert">${shiftLabel}</div></td>`
              : "";
            const cells = classes.map(c => {
              const item = map.get(`${n}|${c}`);
              if (!item) return `<td></td><td class="sch-cab-td"></td>`;
              return `<td class="sch-subj-td">${item.subject || ""}</td><td class="sch-cab-td">${item.room || ""}</td>`;
            }).join("");
            return `<tr>
              ${shiftCell}
              <td class="sch-lesson-td"><div>${n}-сабақ</div>${tm ? `<small>${tm}</small>` : ""}</td>
              ${cells}
            </tr>`;
          }).join("");

          body.innerHTML = `
            <div class="schedule-count">Табылған сабақтар: <strong>${rows.length}</strong></div>
            <div class="sch-sheet-wrap">
              <table class="sch-sheet">
                <thead>
                  <tr>
                    <th class="sch-corner-th">Ауысым</th>
                    <th class="sch-day-th">${headTitle}</th>
                    ${headCells}
                  </tr>
                </thead>
                <tbody>${bodyRows}</tbody>
              </table>
            </div>`;
        };
      [chk, q].filter(Boolean).forEach(el => el.addEventListener(el.type === "search" ? "input" : "change", draw));
      ["#sch-shift-btns", "#sch-day-btns", "#sch-grade-btns"].forEach(sel => {
        const wrap = host.querySelector(sel);
        if (!wrap || wrap.dataset.schBound === "1") return;
        wrap.dataset.schBound = "1";
        wrap.addEventListener("click", ev => {
          const btn = ev.target.closest(".sch-pill");
          if (!btn) return;
          wrap.querySelectorAll(".sch-pill").forEach(b => b.classList.remove("active"));
          btn.classList.add("active");
          const val = (btn.dataset && (btn.dataset.shift ?? btn.dataset.day ?? btn.dataset.grade)) || "all";
          if (sel === "#sch-shift-btns") curShift = String(val);
          if (sel === "#sch-day-btns")   curDay   = String(val);
          if (sel === "#sch-grade-btns") curGrade = String(val);
          syncState();
          if (typeof draw === "function") draw();
        });
      });
    }
    catch (err) {
    console.error("schedule_v3 render error:", err);
    const body = getHost().querySelector("#sch-body");
    if (body) {
      body.innerHTML = `<p style="color:#b91c1c;">Қате: ${err && err.message ? err.message : err}</p>`;
    }
  }

  }

  function ensureGuestButton() {
    if (document.getElementById("sch-guest-btn")) return;
    const headerRight = document.querySelector("header .flex, header > div:last-child, header");
    const loginBtn = Array.from(document.querySelectorAll("button, a")).find(el =>
      /Кіру|Тіркелу/i.test((el.textContent || "").trim())
    );
    const host = (loginBtn && loginBtn.parentElement) || headerRight;
    if (!host) return;
    const b = document.createElement("button");
    b.id = "sch-guest-btn";
    b.type = "button";
    b.textContent = "Сабақ кестесі";
    b.style.cssText = "margin-right:8px;padding:8px 14px;border-radius:8px;border:1px solid #cbd5e1;background:#fff;color:#0f172a;font-weight:600;cursor:pointer;";
    b.addEventListener("click", (ev) => {
      ev.preventDefault();
      location.hash = "#schedule";
      if (typeof render === "function") render();
    });
    if (loginBtn) host.insertBefore(b, loginBtn);
    else host.appendChild(b);
  }
  function ensureFloatingGuestButton() {
    if (document.getElementById("sch-guest-btn")) return;
    const b = document.createElement("button");
    b.id = "sch-guest-btn";
    b.type = "button";
    b.textContent = "Сабақ кестесі";
    b.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:9999;padding:10px 16px;border-radius:10px;border:1px solid #1d4ed8;background:#1d4ed8;color:#fff;font-weight:600;cursor:pointer;box-shadow:0 6px 18px rgba(15,23,42,.18);";
    b.addEventListener("click", (ev) => {
      ev.preventDefault();
      location.hash = "#schedule";
      if (typeof render === "function") render();
    });
    document.body.appendChild(b);
  }

  function bind() {
    ensureGuestButton();
    const nav = document.querySelector("aside nav, nav");
    if (!nav) return;
    let btn = nav.querySelector(".nav-schedule-btn");
    if (!btn) {
      btn = document.createElement("a");
      btn.dataset.public = "1";
      btn.href = "#schedule";
      btn.className = "nav-schedule-btn";
      btn.innerHTML = `<span>📅</span><span>Сабақ кестесі</span>`;
      nav.appendChild(btn);
    }
    if (!btn.dataset.b) {
      btn.dataset.b = "1";
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        history.replaceState(null, "", "#schedule");
        nav.querySelectorAll("a,button").forEach(x => x.classList.remove("active"));
        btn.classList.add("active");
        render();
      });
    }
    nav.querySelectorAll("a:not(.nav-schedule-btn),button:not(.nav-schedule-btn)").forEach(el => {
      if (el.dataset.r) return;
      el.dataset.r = "1";
      el.addEventListener("click", () => { active = false; btn.classList.remove("active"); });
    });
  }

  window.addEventListener("hashchange", () => { if (location.hash === "#schedule") render(); else active = false; });
  new MutationObserver(() => { bind(); if (active && !getHost().querySelector(".schedule-page")) render(); }).observe(document.documentElement, { childList: true, subtree: true });
  ensureGuestButton();
  setTimeout(() => { ensureGuestButton(); if (!document.getElementById("sch-guest-btn")) ensureFloatingGuestButton(); }, 400);
  bind();
  if (location.hash === "#schedule") render();
})();

(function() {
  const st = document.createElement("style");
  st.textContent = `
    .schedule-page button:empty,
    .schedule-page .my-schedule-btn:empty,
    .schedule-page [class*="badge"]:empty { display: none !important; }
  `;
  document.head.appendChild(st);
})();

(function() {
  if (document.getElementById("sch-pill-style")) return;
  const st = document.createElement("style");
  st.id = "sch-pill-style";
  st.textContent = `
    .sch-controls { display: flex; flex-direction: column; gap: 10px; margin: 12px 0 16px; }
    .sch-group { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
    .sch-lbl { font-weight: 600; min-width: 72px; color: #334155; }
    .sch-pill { border: 1px solid #cbd5e1; background: #fff; color: #0f172a; padding: 6px 12px; border-radius: 999px; cursor: pointer; font-size: 13px; }
    .sch-pill.active { background: #1d4ed8; color: #fff; border-color: #1d4ed8; }
    
      .sch-sheet-wrap { overflow-x: auto; background: #fff; padding: 4px; }
      .sch-sheet { border-collapse: collapse; width: 100%; font-size: 13px; color: #0f172a; }
      .sch-sheet th, .sch-sheet td { border: 1.5px solid #1e293b; padding: 6px 8px; vertical-align: middle; }
      .sch-sheet thead th { background: #f8fafc; font-weight: 700; text-align: center; white-space: nowrap; }
      .sch-corner-th { width: 46px; }
      .sch-day-th { min-width: 110px; text-align: left !important; }
      .sch-cls-th { min-width: 125px; }
      .sch-cab-th { width: 58px; font-weight: 600 !important; }
      .sch-shift-merge { text-align: center; background: #f8fafc; width: 46px; }
      .sch-shift-vert { writing-mode: vertical-rl; transform: rotate(180deg); font-weight: 700; letter-spacing: 0.5px; margin: auto; }
      .sch-lesson-td { font-weight: 600; white-space: nowrap; background: #fcfcfd; }
      .sch-lesson-td small { display: block; font-size: 10px; font-weight: 400; color: #64748b; }
      .sch-subj-td { min-width: 125px; }
      .sch-cab-td { text-align: center; white-space: nowrap; color: #334155; }

      #sch-q { max-width: 360px; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 8px; }
  `;
  document.head.appendChild(st);
})();

/* SCH_GUEST_FORCE_V1 */
(function () {
  function openGuestSchedule() {
    try {
      if (location.hash !== "#schedule") location.hash = "#schedule";
    } catch (_) {}
    let host = document.querySelector("#sch-host, #schedule-host, [data-schedule-host]");
    if (!host) {
      const main = document.querySelector("main, #app, .content") || document.body;
      host = document.createElement("section");
      host.id = "sch-host";
      host.style.cssText = "margin:16px auto;max-width:1280px;padding:16px;background:#fff;border-radius:12px;box-shadow:0 4px 16px rgba(15,23,42,.08);";
      main.appendChild(host);
    }
    host.style.display = "block";
    if (typeof render === "function") {
      Promise.resolve(render()).catch(err => console.error("guest schedule render:", err));
    }
  }

  function mountButton() {
    if (document.getElementById("sch-guest-btn")) return;
    const btn = document.createElement("button");
    btn.id = "sch-guest-btn";
    btn.type = "button";
    btn.textContent = "Сабақ кестесі";
    btn.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:99999;padding:10px 16px;border-radius:10px;border:0;background:#1d4ed8;color:#fff;font-weight:700;cursor:pointer;box-shadow:0 8px 20px rgba(29,78,216,.3);";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      openGuestSchedule();
    });
    (document.body || document.documentElement).appendChild(btn);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountButton, { once: true });
  } else {
    mountButton();
  }
  window.addEventListener("hashchange", () => {
    if (location.hash === "#schedule") openGuestSchedule();
  });
  if (location.hash === "#schedule") {
    setTimeout(openGuestSchedule, 200);
  }
})();

/* SCH_GUEST_OPEN_V2 */
(function () {
  async function loadJson() {
    for (const u of ["/schedule_data.json", "https://kaliev.kz/schedule_data.json"]) {
      try {
        const r = await fetch(u, { cache: "no-store" });
        if (r.ok) return await r.json();
      } catch (_) {}
    }
    return null;
  }

  function renderFallbackMatrix(host, data) {
    const rows = Array.isArray(data) ? data : (data?.rows || data?.items || data?.schedule || []);
    const classes = [...new Set(rows.map(x => x.class || x.cls || x.grade).filter(Boolean))];
    const days = [...new Set(rows.map(x => x.day || x.slot || x.time).filter(Boolean))];
    const headCols = classes.map(c => `<th class="sch-cls-th" colspan="2">${c}</th>`).join("");
    const subCols = classes.map(() => `<th class="sch-cab-th">каб</th>`).join("");
    const body = days.length ? days.map((d, idx) => {
      const shiftCell = idx === 0 ? `<td class="sch-shift-merge" rowspan="${days.length}"><div class="sch-shift-vert">1-ауысым</div></td>` : "";
      const cells = classes.map(c => {
        const hit = rows.find(x => (x.day || x.slot || x.time) === d && (x.class || x.cls || x.grade) === c);
        const subj = hit?.subject || hit?.subj || "—";
        const cab = hit?.room || hit?.cab || "";
        return `<td class="sch-subj-td">${subj}</td><td class="sch-cab-td">${cab}</td>`;
      }).join("");
      return `<tr>${shiftCell}<td class="sch-lesson-td">${d}</td>${cells}</tr>`;
    }).join("") : `<tr><td colspan="3">schedule_data.json ішіндегі кесте жазбалары табылмады</td></tr>`;

    host.innerHTML = `
      <div class="sch-sheet-wrap">
        <table class="sch-sheet">
          <thead>
            <tr><th class="sch-corner-th"></th><th class="sch-day-th">Күн / Уақыт</th>${headCols}</tr>
            <tr><th></th><th></th>${subCols}</tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  window.openGuestSchedule = async function () {
    let host = document.querySelector("#sch-host, #schedule-host, [data-schedule-host]");
    if (!host) {
      const main = document.querySelector("main, #app, .content") || document.body;
      host = document.createElement("section");
      host.id = "sch-host";
      host.style.cssText = "margin:16px auto;max-width:1280px;padding:16px;background:#fff;border-radius:12px;box-shadow:0 4px 16px rgba(15,23,42,.08);";
      main.appendChild(host);
    }
    host.style.display = "block";
    if (typeof window.render === "function") {
      try { await window.render(); if (host.innerHTML.trim()) return; } catch (_) {}
    }
    const data = await loadJson();
    renderFallbackMatrix(host, data);
    host.scrollIntoView({ behavior: "smooth" });
  };

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("#sch-guest-btn, [href='#schedule']");
    if (!btn) return;
    e.preventDefault();
    location.hash = "#schedule";
    window.openGuestSchedule();
  });
})();
