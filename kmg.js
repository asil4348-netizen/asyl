"use strict";

const kmg = (() => {
  const rootPath = "/api/kmg";
  const submissionStatuses = {
    submitted: "Бекітуге жіберілді",
    approved: "Бекітілді",
    changes_requested: "Түзетуге қайтарылды"
  };
  const aiStatuses = {
    pending: "Тексеруге дайын",
    checking: "Тексерілуде…",
    unavailable: "ИИ қызметі бапталмаған",
    completed: "Тексерілді",
    failed: "Тексеру сәтсіз аяқталды"
  };
  const findings = {
    ok: "Сәйкес",
    needs_review: "Нақтылау қажет",
    unclear: "Дерек жеткіліксіз"
  };
  const reviewAreas = [
    ["structure", "Құрылымы"],
    ["grade", "Сыныпқа сәйкестігі"],
    ["subject", "Пәнге сәйкестігі"]
  ];

  function element(tag, text, className) {
    const result = document.createElement(tag);
    if (text !== undefined) result.textContent = text;
    if (className) result.className = className;
    return result;
  }

  function action(text, className, onClick) {
    const result = element("button", text, className);
    result.type = onClick ? "button" : "submit";
    if (onClick) result.addEventListener("click", onClick);
    return result;
  }

  function field(title, control) {
    const label = element("label", title);
    control.setAttribute("aria-label", title);
    label.append(control);
    return label;
  }

  function input(type, attributes = {}) {
    const control = element("input");
    control.type = type;
    Object.assign(control, attributes);
    return control;
  }

  function feedback() {
    const notice = element("p", "", "error");
    notice.setAttribute("role", "alert");
    notice.hidden = true;
    return notice;
  }

  function liveStatus() {
    const result = element("p", "", "kmg-meta");
    result.setAttribute("role", "status");
    return result;
  }

  function showError(notice, message) {
    notice.textContent = message;
    notice.hidden = false;
  }

  async function request(path, method = "GET", body) {
    const options = { method, cache: "no-store" };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(rootPath + path, options);
    } catch {
      throw new Error("Сервермен байланыс үзілді. Қайта көріңіз.");
    }
    const result = await response.json().catch(() => null);
    if (!response.ok || !result) {
      throw new Error(result?.error || "ҚМЖ қызметі жауап бермеді. Қайта көріңіз.");
    }
    return result;
  }

  async function run(control, notice, work) {
    if (control.disabled) return;
    control.disabled = true;
    notice.hidden = true;
    try {
      await work();
    } catch (err) {
      showError(notice, err.message || "Әрекет орындалмады.");
    } finally {
      control.disabled = false;
    }
  }

  function fileBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.addEventListener("load", () => {
        const text = String(reader.result);
        resolve(text.slice(text.indexOf(",") + 1));
      }, { once: true });
      reader.addEventListener("error", () => reject(new Error("Файл оқылмады.")), { once: true });
      reader.readAsDataURL(file);
    });
  }

  function titleRow(title, details, trailing) {
    const header = element("div", undefined, "heading");
    const copy = element("div");
    copy.append(element("h1", title));
    if (details) copy.append(element("p", details));
    header.append(copy);
    if (trailing) header.append(trailing);
    return header;
  }

  function formatDate(date) {
    const parts = String(date || "").slice(0, 10).split("-");
    return parts.length === 3 ? [parts[2], parts[1], parts[0]].join(".") : "—";
  }

  function localChecks(structure) {
    const group = element("div", undefined, "kmg-checks");
    group.append(element("h3", "Құрылымды бастапқы тексеру"));
    if (structure?.found?.length) group.append(element("p", "Табылған бөлімдер · " + structure.found.join(", ")));
    if (structure?.missing?.length) group.append(element("p", "Нақтылау қажет · " + structure.missing.join(", ")));
    if (!structure?.found?.length && !structure?.missing?.length) {
      group.append(element("p", "Құрылым дерегі әзірге жоқ."));
    }
    return group;
  }

  function aiChecks(submission) {
    const group = element("div", undefined, "kmg-checks");
    group.append(element("h3", "ИИ қорытындысы"));
    const review = submission.aiReview;
    if (!review) {
      group.append(element("p", aiStatuses[submission.aiStatus] || "Қорытынды әзірге жоқ."));
      return group;
    }
    for (const [key, title] of reviewAreas) {
      const area = review[key];
      if (!area) continue;
      const line = element("p");
      line.append(element("strong", title + " · " + (findings[area.status] || "Нақтылау қажет")));
      if (area.comment) line.append(document.createTextNode(" — " + area.comment));
      group.append(line);
    }
    if (review.summary) group.append(element("p", review.summary));
    return group;
  }

  function submissionCard(submission, area, update) {
    const endpoint = area + "/submissions/" + encodeURIComponent(submission.id);
    const card = element("details", undefined, "panel kmg-plan");
    const summary = element("summary", undefined, "kmg-summary");
    const labels = element("div");
    labels.append(element("strong", submission.topic), element("p", [
      submission.teacherName, submission.subject, submission.className, formatDate(submission.lessonDate)
    ].filter(Boolean).join(" · "), "kmg-meta"));
    const badge = element("span", submissionStatuses[submission.status] || submission.status, "kmg-badge");
    badge.dataset.status = submission.status;
    summary.append(labels, badge);
    card.append(summary);

    const body = element("div", undefined, "kmg-stack");
    const download = element("a", "Файлды жүктеу", "secondary");
    download.href = rootPath + endpoint + "/file";
    download.download = submission.filename;
    const commands = element("div", undefined, "kmg-inline");
    const notice = feedback();
    commands.append(download);
    if (["pending", "unavailable", "failed"].includes(submission.aiStatus)) {
      const review = action(submission.aiStatus === "failed" ? "ИИ тексеруін қайталау" : "ИИ тексеруін бастау", "secondary", () => {
        void run(review, notice, async () => {
          const { submission: result } = await request(endpoint + "/review", "POST");
          update(result, true);
        });
      });
      commands.append(review);
    }
    body.append(commands, localChecks(submission.structure), aiChecks(submission), notice);
    if (submission.comment) {
      const comment = element("div", undefined, "kmg-checks");
      comment.append(element("h3", "Әкімші пікірі"), element("p", submission.comment));
      body.append(comment);
    }

    if (area === "/admin" && submission.status === "submitted") {
      const form = element("form", undefined, "kmg-fields");
      const comment = element("textarea");
      comment.name = "comment";
      comment.maxLength = 500;
      comment.rows = 3;
      const buttons = element("div", undefined, "kmg-inline");
      const approve = action("Бекіту", "primary");
      const returnPlan = action("Түзетуге қайтару", "secondary");
      approve.value = "approved";
      returnPlan.value = "changes_requested";
      buttons.append(approve, returnPlan);
      form.append(field("Әкімшінің пікірі", comment), buttons);
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const control = event.submitter || approve;
        const decision = control.value;
        const note = comment.value.trim();
        if (decision === "changes_requested" && !note) {
          showError(notice, "ҚМЖ-ны қайтару себебін жазыңыз.");
          comment.focus();
          return;
        }
        if (approve.disabled || returnPlan.disabled) return;
        const other = control === approve ? returnPlan : approve;
        other.disabled = true;
        void run(control, notice, async () => {
          const { submission: result } = await request(endpoint + "/decision", "POST", { decision, comment: note });
          update(result, true);
        }).finally(() => { other.disabled = false; });
      });
      body.append(form);
    }
    card.append(body);
    return card;
  }

  function submissionList(area) {
    const section = element("section", undefined, "kmg-stack");
    const title = element("h2", area === "/admin" ? "Жіберілген ҚМЖ" : "Менің жоспарларым");
    const cards = element("div", undefined, "rows");
    const notice = feedback();
    const state = liveStatus();
    const filter = element("select");
    filter.append(new Option("Барлық күй", ""));
    for (const [value, label] of Object.entries(submissionStatuses)) filter.append(new Option(label, value));
    const toolbar = element("div", undefined, "kmg-inline");
    const records = new Map();
    const open = new Set();
    let changes = 0;

    function draw() {
      const visible = [...records.values()]
        .filter(record => !filter.value || record.status === filter.value)
        .sort((a, b) => String(b.submittedAt).localeCompare(String(a.submittedAt)));
      const rows = visible.map((record) => {
        const card = submissionCard(record, area, update);
        card.open = open.has(record.id);
        card.addEventListener("toggle", () => {
          if (!card.isConnected) return;
          if (card.open) open.add(record.id);
          else open.delete(record.id);
        });
        return card;
      });
      cards.replaceChildren(...rows);
      state.textContent = visible.length ? visible.length + " ҚМЖ" : "Бұл күйде ҚМЖ әзірге жоқ.";
    }

    function update(record, expand = false) {
      if (!record) return;
      changes++;
      records.set(record.id, record);
      if (expand) open.add(record.id);
      draw();
    }

    async function refresh() {
      state.textContent = "ҚМЖ жүктелуде…";
      const expected = changes;
      await run(refreshButton, notice, async () => {
        const { submissions } = await request(area + "/submissions");
        if (expected === changes) {
          records.clear();
          for (const record of submissions) records.set(record.id, record);
        }
        draw();
      });
      if (!notice.hidden) state.textContent = "Тізімді жаңарту мүмкін болмады.";
    }

    const refreshButton = action("Жаңарту", "secondary", () => { void refresh(); });
    filter.addEventListener("change", draw);
    toolbar.append(field("Күйі", filter), refreshButton);
    section.append(title, toolbar, state, notice, cards);
    return { section, update, refresh };
  }

  function teacherUpload(teacher, list) {
    const section = element("section", undefined, "panel kmg-stack");
    section.append(element("h2", "ҚМЖ жүктеу"));
    if (!teacher.classes.length) {
      section.append(element("p", "ҚМЖ жіберу үшін әкімші мұғалім карточкасында сабақ беретін сыныпты белгілейді."));
      return section;
    }
    const form = element("form", undefined, "kmg-fields");
    const classroom = element("select");
    classroom.required = true;
    classroom.append(new Option("Сыныпты таңдаңыз", ""));
    for (const className of teacher.classes) classroom.append(new Option(className, className));
    const topic = input("text", { required: true, maxLength: 200 });
    const date = input("date", { required: true });
    const file = input("file", { required: true, accept: ".docx,.pdf" });
    const upload = action("ҚМЖ жіберу", "primary");
    const notice = feedback();
    const status = liveStatus();
    form.append(
      field("Сыныбы", classroom), field("Сабақтың тақырыбы", topic), field("Сабақ күні", date),
      field("ҚМЖ файлы · DOCX немесе PDF, 5 МБ", file),
      element("p", "ИИ тексеруі қосылғанда құжат мәтіні құрылымын, сынып пен пәнге сәйкестігін талдауға жіберіледі.", "kmg-note"),
      upload, status, notice
    );
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void run(upload, notice, async () => {
        const selected = file.files[0];
        if (!selected || !/\.(docx|pdf)$/i.test(selected.name) || !selected.size || selected.size > 5_000_000) {
          throw new Error("Көлемі 5 МБ-тан аспайтын DOCX немесе PDF файлын таңдаңыз.");
        }
        if (!topic.value.trim()) throw new Error("Сабақ тақырыбын жазыңыз.");
        status.textContent = "ҚМЖ жіберілуде…";
        let submission;
        try {
          ({ submission } = await request("/teacher/submissions", "POST", {
            className: classroom.value,
            topic: topic.value.trim(),
            lessonDate: date.value,
            filename: selected.name,
            contentBase64: await fileBase64(selected)
          }));
        } catch (err) {
          status.textContent = "";
          throw err;
        }
        form.reset();
        status.textContent = "ҚМЖ бекітуге жіберілді.";
        list.update(submission, true);
        if (submission?.aiStatus === "pending") {
          status.textContent = "ҚМЖ сақталды. ИИ тексеріп жатыр…";
          try {
            const result = await request("/teacher/submissions/" + encodeURIComponent(submission.id) + "/review", "POST");
            list.update(result.submission, true);
          } catch {
            status.textContent = "ҚМЖ сақталды. ИИ тексеруін жоспар карточкасынан қайталауға болады.";
            return;
          }
          status.textContent = "ҚМЖ бекітуге жіберілді.";
        }
      });
    });
    section.append(form);
    return section;
  }

  function teacherWorkspace(container, teacher) {
    container.classList.remove("access-page");
    const notice = feedback();
    const list = submissionList("/teacher");
    const logout = action("Шығу", "secondary", () => {
      void run(logout, notice, async () => {
        await request("/teacher/session", "DELETE");
        teacherAuth(container);
      });
    });
    container.replaceChildren(
      titleRow(teacher.name, teacher.subject, logout), notice,
      teacherUpload(teacher, list), list.section
    );
    void list.refresh();
  }

  function teacherAuth(container, token, message = "") {
    container.classList.add("access-page");
    const registering = Boolean(token);
    const card = element("section", undefined, "panel access-panel kmg-stack");
    const form = element("form", undefined, "kmg-fields");
    const heading = element("h1", registering ? "Мұғалімді тіркеу" : "Мұғалім кабинеті");
    const username = input("text", {
      name: "username", required: true, maxLength: 50, pattern: "[a-zA-Z0-9._\\-]{3,50}",
      title: "3–50 латын әрпі, сан немесе . _ - таңбасы", autocomplete: "username"
    });
    const password = input("password", {
      name: "password", required: true, maxLength: 256,
      autocomplete: registering ? "new-password" : "current-password"
    });
    if (registering) password.minLength = 12;
    const submit = action(registering ? "Тіркелу" : "Кіру", "primary");
    const notice = feedback();
    if (message) showError(notice, message);
    form.append(field("Логин", username), field("Құпиясөз", password));
    if (registering) {
      form.append(element("p", "Логинге 3–50 латын әрпін, сан немесе . _ - таңбасын енгізіңіз. Құпиясөз кемінде 12 таңба.", "kmg-note"));
    }
    form.append(submit, notice);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void run(submit, notice, async () => {
        const credentials = { username: username.value.trim(), password: password.value };
        if (registering) credentials.token = token;
        const path = registering ? "/teacher/register" : "/teacher/session";
        const { teacher } = await request(path, "POST", credentials);
        if (!teacher) throw new Error("Мұғалім кабинетін ашу мүмкін болмады.");
        teacherWorkspace(container, teacher);
      });
    });
    card.append(heading, form);
    container.replaceChildren(card);
  }

  async function openTeacher() {
    const container = document.querySelector("#kmg-teacher");
    document.title = "ҚМЖ · Мұғалім кабинеті";
    document.querySelector("#access-loading").hidden = true;
    container.hidden = false;
    const token = new URLSearchParams(location.hash.slice(1)).get("register");
    if (token) {
      history.replaceState(null, "", location.pathname + location.search);
      teacherAuth(container, token);
      return;
    }
    container.replaceChildren(element("p", "Кабинет ашылуда…"));
    try {
      const { teacher } = await request("/teacher/session");
      if (teacher) teacherWorkspace(container, teacher);
      else teacherAuth(container);
    } catch (err) {
      teacherAuth(container, null, err.message);
    }
  }

  function invitationPanel(teachers) {
    const section = element("section", undefined, "panel kmg-stack");
    section.append(element("h2", "Мұғалімді тіркеуге шақыру"));
    if (!teachers.length) {
      section.append(element("p", "Алдымен мұғалімдер тізіміне мұғалім қосыңыз."));
      return section;
    }
    const form = element("form", undefined, "kmg-fields");
    const select = element("select");
    select.required = true;
    select.append(new Option("Мұғалімді таңдаңыз", ""));
    const sorted = [...teachers].sort((a, b) => a.name.localeCompare(b.name, "kk"));
    for (const teacher of sorted) {
      select.append(new Option([teacher.name, teacher.group].filter(Boolean).join(" · "), teacher.id));
    }
    const create = action("Тіркелу сілтемесін жасау", "primary");
    const notice = feedback();
    const output = element("div", undefined, "kmg-stack");
    const address = input("text", { readOnly: true });
    const status = liveStatus();
    const copy = action("Көшіру", "secondary", async () => {
      try {
        await navigator.clipboard.writeText(address.value);
        status.textContent = "Сілтеме көшірілді.";
      } catch {
        address.select();
        status.textContent = "Сілтемені көшіру үшін Ctrl+C басыңыз.";
      }
    });
    output.hidden = true;
    output.append(field("Жеке тіркелу сілтемесі", address), copy, status,
      element("p", "Сілтемені осы мұғалімге беріңіз. Бір мұғалімге жаңа сілтеме жасалғанда алдыңғы шақырудың күші жойылады.", "kmg-note"));
    select.addEventListener("change", () => {
      output.hidden = true;
      address.value = "";
      notice.hidden = true;
    });
    form.append(field("Мұғалім", select), create, notice, output);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void run(create, notice, async () => {
        const teacherId = select.value;
        const result = await request("/admin/invite", "POST", { teacherId });
        if (select.value !== teacherId) return;
        const url = new URL("/teacher", location.origin);
        url.hash = new URLSearchParams({ register: result.token }).toString();
        address.value = url.toString();
        status.textContent = "Сілтеме " + formatDate(result.expiresAt) + " күніне дейін жарамды.";
        output.hidden = false;
      });
    });
    section.append(form);
    return section;
  }

  function renderAdmin(container, teachers) {
    const list = submissionList("/admin");
    container.append(
      titleRow("Қысқа мерзімді жоспарлар", "Мұғалімдерді тіркеу, жоспарларды тексеру және бекіту."),
      invitationPanel(teachers), list.section
    );
    void list.refresh();
  }

  return { openTeacher, renderAdmin };
})();
