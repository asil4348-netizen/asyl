"use strict";

const storageKey = "mektep-kabineti-v1";
const classLetters = Array.from("АӘБВГҒДЕЁЖЗИІЙКҚЛМНҢОӨПРСТУҰҮФХҺЦЧШЩЪЫЬЭЮЯ");
const excelType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const teacherCategories = ["Педагог", "Педагог-модератор", "Педагог-сарапшы", "Педагог-зерттеуші", "Педагог-шебер"];
const genders = {
  teachers: { female: "Әйел", male: "Ер" },
  students: { female: "Қыз", male: "Ұл" }
};
const pages = {
  home: { title: "Шолу", icon: "⌂" },
  kmg: { title: "ҚМЖ" },
  school: { title: "Мектеп", icon: "▦", color: "", description: "Мектептің атауы мен байланыс деректері.", fields: [
    ["name", "Мектеп атауы", "text", true],
    ["address", "Мекенжайы", "text"],
    ["director", "Директордың аты-жөні", "text"],
    ["phone", "Мектеп телефоны", "tel"],
    ["email", "Электрондық пошта", "email"]
  ] },
  teachers: { title: "Мұғалімдер", singular: "Мұғалім", icon: "♙", color: "lilac", description: "Пәндер мен мұғалімдердің байланыс деректері.", filter: "Пән", fields: [
    ["name", "Аты-жөні", "text", true],
    ["gender", "Жынысы", "select"],
    ["group", "Пән", "text", true],
    ["category", "Санаты", "select"],
    ["classes", "Сабақ беретін сыныптары", "text"],
    ["phone", "Телефон", "tel"],
    ["email", "Электрондық пошта", "email"]
  ] },
  students: { title: "Оқушылар", singular: "Оқушы", icon: "◇", color: "mint", description: "Оқушылар тізімі және сыныптары.", filter: "Сынып", fields: [
    ["name", "Аты-жөні", "text", true],
    ["gender", "Жынысы", "select"],
    ["group", "Сынып", "text", true],
    ["letter", "Литера", "text"]
  ] }
};

const content = document.querySelector("#content");
const editor = document.querySelector("#editor");
const details = document.querySelector("#details");
const form = document.querySelector("#record-form");
const notice = document.querySelector("#notice");
const formError = document.querySelector("#form-error");
const deleteError = document.querySelector("#delete-error");
const accessForm = document.querySelector("#access-form");
const accessError = document.querySelector("#access-error");
const signOut = document.querySelector("#sign-out");
const appShell = document.querySelector("#app-shell");
const demoAdminPage = ["/admin", "/admin/"].includes(location.pathname);
const invitedViewerPage = ["/view", "/view/"].includes(location.pathname);
const teacherPage = ["/teacher", "/teacher/"].includes(location.pathname);
let state;
let version;
let role;
let publicDemo = false;
let saving = false;
let currentPage;
let recordId;
let noticeTimer;
let readAssignments;

function readPreviousRecords() {
  try {
    const stored = JSON.parse(localStorage.getItem(storageKey));
    return stored?.school?.name || stored?.teachers?.length || stored?.students?.length ? stored : null;
  } catch {
    return null;
  }
}

async function writeRecords(next) {
  const response = await fetch("/api/records", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version, data: next })
  });
  if (response.status === 401) {
    const message = "Қайта кіру қажет.";
    showSignIn(message);
    throw new Error(message);
  }
  if (response.status === 409) {
    throw new Error("Деректер басқа бетте өзгертілді. Осы беттегі енгізгеніңізді көшіріп алып, бетті жаңартыңыз.");
  }
  if (!response.ok) throw new Error("Деректер сақталмады. Сервердің жұмысын тексеріңіз.");
  const result = await response.json();
  version = result.version;
  state = next;
}

async function save(next, error, action) {
  if (saving || role !== "admin") return false;
  saving = true;
  action.disabled = true;
  error.hidden = true;
  try {
    await writeRecords(next);
    return true;
  } catch (failure) {
    error.textContent = failure instanceof TypeError ?
      "Деректер сақталмады. Серверге қосылымды тексеріп, қайта сақтап көріңіз." : failure.message;
    error.hidden = false;
    return false;
  } finally {
    action.disabled = false;
    saving = false;
  }
}

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function link(page, label, className) {
  const element = node("a", className, label);
  element.href = "#" + page;
  return element;
}

function button(label, className, action) {
  const element = node("button", className, label);
  element.type = "button";
  element.addEventListener("click", action);
  return element;
}

function symbol(page) {
  const element = node("span", "symbol " + pages[page].color, pages[page].icon);
  element.setAttribute("aria-hidden", "true");
  return element;
}

function arrow() {
  const element = node("span", "arrow", "›");
  element.setAttribute("aria-hidden", "true");
  return element;
}

function heading(title, description, action) {
  const wrapper = node("div");
  wrapper.append(node("h1", "", title), node("p", "", description));
  const section = node("div", "heading");
  section.append(wrapper);
  if (action) section.append(action);
  return section;
}

function canonicalCategory(value) {
  const key = normalize(value || "").replace(/[\s\p{Dash_Punctuation}\u2212]+/gu, "-");
  return teacherCategories.find(category => normalize(category) === key) || "";
}

function studentClass(record) {
  const match = normalize(record.group).match(/^(0?[0-9]|1[01])(?!\d)(.*)$/u);
  if (!match) return null;

  const suffix = match[2].replace(/[\s"'«»“”‘’\p{Dash_Punctuation}]/gu, "");
  const parsed = suffix.match(/^(?:(\p{L})?(?:сынып)?|сынып(\p{L}))$/u);
  if (!parsed) return null;

  const grade = Number(match[1]);
  const embeddedLetter = parsed[1] || parsed[2] || "";
  const letter = normalize(record.letter || "");
  if (embeddedLetter && letter && embeddedLetter !== letter) return null;
  return { grade, key: String(grade) + (letter || embeddedLetter) };
}

function personCounts() {
  return { total: 0, female: 0, male: 0, unknown: 0 };
}

function countPerson(counts, { gender }) {
  counts.total++;
  counts[gender === "female" || gender === "male" ? gender : "unknown"]++;
}

function teacherStatistics() {
  const categories = new Map(teacherCategories.map(name => [name, personCounts()]));
  const unspecified = personCounts();
  const other = personCounts();
  const total = personCounts();
  for (const teacher of state.teachers) {
    const category = canonicalCategory(teacher.category);
    const counts = category ? categories.get(category) : (teacher.category?.trim() ? other : unspecified);
    countPerson(counts, teacher);
    countPerson(total, teacher);
  }
  if (unspecified.total) categories.set("Санаты көрсетілмеген", unspecified);
  if (other.total) categories.set("Басқа санат", other);
  return { categories, total };
}

function studentStatistics() {
  const grades = Array.from({ length: 12 }, () => ({ ...personCounts(), classes: new Set() }));
  const unspecified = personCounts();
  const total = personCounts();
  for (const student of state.students) {
    const studentGroup = studentClass(student);
    if (studentGroup) {
      const grade = grades[studentGroup.grade];
      grade.classes.add(studentGroup.key);
      countPerson(grade, student);
    } else {
      countPerson(unspecified, student);
    }
    countPerson(total, student);
  }
  return { grades, unspecified, total };
}

function statisticsTable(id, title, columns, rows, total) {
  const panel = node("section", "panel statistics-panel");
  const heading = node("h3", "", title);
  heading.id = id;
  const scroll = node("div", "statistics-scroll");
  scroll.tabIndex = 0;
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-labelledby", id);
  const table = node("table", "statistics-table");
  table.setAttribute("aria-labelledby", id);
  const header = node("tr");
  for (const title of columns) {
    const th = node("th", "", title);
    th.scope = "col";
    header.append(th);
  }

  function appendRow(section, [name, ...numbers]) {
    const row = node("tr");
    const th = node("th", "", name);
    th.scope = "row";
    row.append(th, ...numbers.map(number => node("td", "", number)));
    section.append(row);
  }

  const head = node("thead");
  head.append(header);
  const body = node("tbody");
  for (const row of rows) appendRow(body, row);
  table.append(head, body);
  if (total) {
    const foot = node("tfoot");
    appendRow(foot, total);
    table.append(foot);
  }
  scroll.append(table);
  panel.append(heading, scroll);
  return panel;
}

function countColumns(counts) {
  return [counts.total, counts.female, counts.male, counts.unknown];
}

const gradeRanges = [[0, 0], [1, 4], [5, 9], [10, 11]];

function gradeRangeLabel(first, last) {
  return first === last ? first + "-сынып" : first + "–" + last + "-сыныптар";
}

function renderStatistics(teachers, students, classCount) {
  const studentColumns = ["Сынып", "Сынып саны", "Оқушы саны", "Қыздар", "Ұлдар", "Жынысы көрсетілмеген"];
  const stages = gradeRanges.map(([first, last]) => {
    const counts = { ...personCounts(), classes: 0 };
    for (const grade of students.grades.slice(first, last + 1)) {
      counts.classes += grade.classes.size;
      for (const key of ["total", "female", "male", "unknown"]) counts[key] += grade[key];
    }
    return [gradeRangeLabel(first, last), counts.classes, ...countColumns(counts)];
  });
  if (students.unspecified.total) {
    stages.push(["Сыныбы анықталмаған", "—", ...countColumns(students.unspecified)]);
  }

  const panels = node("div", "statistics-panels");
  panels.append(
    statisticsTable("teacher-statistics", "Мұғалімдердің санаттары",
      ["Санат", "Барлығы", "Әйелдер", "Ерлер", "Жынысы көрсетілмеген"],
      Array.from(teachers.categories, ([category, counts]) => [category, ...countColumns(counts)]),
      ["Барлық мұғалім", ...countColumns(teachers.total)]),
    statisticsTable("student-stages", "Оқушылардың оқу сатылары", studentColumns, stages,
      ["Барлық оқушы", classCount, ...countColumns(students.total)]),
    statisticsTable("student-grades", "Оқушылардың сыныптары", studentColumns,
      students.grades.map((counts, grade) => [grade + "-сынып", counts.classes.size, ...countColumns(counts)]))
  );
  return panels;
}

function renderPublicSummary(summary) {
  const hero = node("section", "hero");
  hero.append(node("h1", "", "Мектеп кабинеті"), node("p", "", "Мектептің жалпы көрсеткіштері."));
  const overview = node("div", "grid");
  for (const [page, label, value] of [
    ["teachers", "Мұғалімдер", summary.teacherCount],
    ["students", "Оқушылар", summary.studentCount],
    ["school", "Сыныптар", summary.classCount]
  ]) {
    const item = node("div", "card metric");
    item.append(symbol(page), node("strong", "", value), node("small", "", label));
    overview.append(item);
  }

  const stageRows = gradeRanges.map(([first, last]) => {
    let classes = 0;
    let students = 0;
    for (const grade of summary.grades.slice(first, last + 1)) {
      classes += grade.classCount;
      students += grade.studentCount;
    }
    return [gradeRangeLabel(first, last), classes, students];
  });
  if (summary.unclassifiedStudentCount) {
    stageRows.push(["Сыныбы анықталмаған", "—", summary.unclassifiedStudentCount]);
  }
  const gradeRows = summary.grades.map(grade => [gradeRangeLabel(grade.grade, grade.grade), grade.classCount, grade.studentCount]);
  const columns = ["Сынып", "Сынып саны", "Оқушы саны"];
  const panels = node("div", "statistics-panels");
  panels.append(
    statisticsTable("student-stages", "Оқушылардың оқу сатылары", columns, stageRows,
      ["Барлық оқушы", summary.classCount, summary.studentCount]),
    statisticsTable("student-grades", "Оқушылардың сыныптары", columns, gradeRows)
  );
  content.replaceChildren(hero, node("h2", "section-title", "Жалпы көрсеткіштер"), overview, panels);
}

function renderHome() {
  const hero = node("section", "hero");
  hero.append(
    node("h1", "", state.school.name || "Мектеп кабинеті"),
    node("p", "", role === "admin" ? "Мектеп, мұғалім және оқушы деректерін бір жерден басқарыңыз." :
      "Мектеп, мұғалім және оқушы деректерін осы жерден қараңыз."),
    link("school", state.school.name ? "Мектеп профилі →" : "Мектеп деректерін енгізу →")
  );

  const overview = node("div", "grid");
  const teachers = teacherStatistics();
  const students = studentStatistics();
  const classCount = students.grades.reduce((total, grade) => total + grade.classes.size, 0);
  for (const [page, label, value] of [
    ["teachers", "Мұғалімдер", teachers.total.total],
    ["students", "Оқушылар", students.total.total],
    ["students", "Сыныптар", classCount]
  ]) {
    const item = link(page, undefined, "card metric");
    item.append(symbol(label === "Сыныптар" ? "school" : page), node("strong", "", value), node("small", "", label));
    overview.append(item);
  }

  const modules = node("div", "grid modules");
  for (const page of ["school", "teachers", "students"]) {
    const item = link(page, undefined, "card module");
    const copy = node("div");
    copy.append(node("h3", "", pages[page].title), node("p", "", pages[page].description));
    item.append(symbol(page), copy, arrow());
    modules.append(item);
  }
  content.append(hero, node("h2", "section-title", "Жалпы көрсеткіштер"), overview,
    renderStatistics(teachers, students, classCount),
    node("h2", "section-title", "Бөлімдер"), modules);
}

function fieldList(fields, record) {
  const list = node("dl");
  for (const [key, label] of fields) {
    const row = node("div");
    const value = key === "classes"
      ? [record.classes, ...(record.assignments || []).map(assignmentLabel)].filter(Boolean).join(", ")
      : key === "gender" ? genders[currentPage]?.[record.gender] : record[key];
    row.append(node("dt", "", label), node("dd", "", value || "—"));
    list.append(row);
  }
  return list;
}

function renderSchool() {
  const profile = node("section", "panel");
  if (state.school.name) {
    profile.append(fieldList(pages.school.fields, state.school));
  } else {
    const empty = node("div", "empty");
    empty.append(node("h2", "", "Мектеп профилі бос"), node("p", "", "Мектептің атауын және байланыс деректерін енгізіңіз."));
    profile.append(empty);
  }
  const action = role === "admin" ?
    button(state.school.name ? "Өңдеу" : "+ Деректерді енгізу", "primary", () => openEditor()) : null;
  content.append(heading("Мектеп", pages.school.description, action), profile);
  if (publicDemo && role === "admin") content.append(backupPanel());
}

function backupPanel() {
  const panel = node("section", "panel backup-panel");
  const actions = node("div", "directory-actions");
  const error = node("p", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  const download = button("Толық көшірмені жүктеу", "secondary", async () => {
    download.disabled = true;
    error.hidden = true;
    try {
      const response = await fetch("/api/records");
      if (!response.ok) throw new Error();
      const url = URL.createObjectURL(await response.blob());
      const file = node("a");
      file.href = url;
      file.download = "mektep-backup.json";
      file.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      error.textContent = "Сақтық көшірмені жүктеу мүмкін болмады.";
      error.hidden = false;
    } finally {
      download.disabled = false;
    }
  });
  const fileInput = node("input");
  fileInput.type = "file";
  fileInput.accept = ".json,application/json";
  fileInput.hidden = true;
  const restore = button("Көшірмеден қалпына келтіру", "secondary", () => fileInput.click());
  actions.append(download, restore, fileInput);
  panel.append(node("h2", "", "Сақтық көшірме"), actions, error);

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file || saving) return;
    error.hidden = true;
    let data;
    try {
      if (file.size > 8_000_000) throw new Error();
      ({ data } = JSON.parse(await file.text()));
      if (!data?.school || !Array.isArray(data.teachers) || !Array.isArray(data.students)) throw new Error();
    } catch {
      error.textContent = "Сақтық көшірме оқылмады. Мектеп кабинетінің JSON файлын таңдаңыз.";
      error.hidden = false;
      return;
    }
    const count = data.teachers.length + " мұғалім, " + data.students.length + " оқушы";
    if (!window.confirm("Ағымдағы деректерді сақтық көшірмемен (" + count + ") ауыстырасыз ба?")) return;
    if (await save(data, error, restore)) {
      render();
      announce("Деректер көшірмеден қалпына келтірілді.");
    }
  });
  return panel;
}

function recordGroup(record) {
  return record.group + (record.letter || "");
}

function normalize(value) {
  return value.trim().replace(/\s+/g, " ").toLocaleLowerCase("kk");
}

function excelActions(page) {
  const section = node("div", "excel-tools");
  const actions = node("div", "excel-actions");
  const endpoint = "/api/excel/" + page + "/";
  const fileInput = node("input");
  fileInput.type = "file";
  fileInput.accept = ".xlsx," + excelType;
  fileInput.hidden = true;

  const feedback = node("p", "error");
  feedback.setAttribute("role", "alert");
  feedback.hidden = true;
  const upload = button("Excel-ден жүктеу", "secondary", () => fileInput.click());
  actions.append(upload);
  for (const [route, label] of [["export", "Excel-ге экспорттау"], ["template", "Excel үлгісі"]]) {
    const download = node("a", "secondary", label);
    download.href = endpoint + route;
    download.download = page + "-" + route + ".xlsx";
    actions.append(download);
  }

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    feedback.hidden = true;
    if (saving || !/\.xlsx$/i.test(file.name) || file.size === 0 || file.size > 8_000_000) {
      feedback.textContent = saving ? "Ағымдағы сақтау аяқталған соң файлды қайта таңдаңыз." :
        "Көлемі 8 МБ-тан аспайтын .xlsx файлын таңдаңыз.";
      feedback.hidden = false;
      return;
    }

    saving = true;
    upload.disabled = true;
    upload.textContent = "Жүктелуде…";
    try {
      const response = await fetch(endpoint + "import", {
        method: "POST",
        headers: { "Content-Type": excelType },
        body: file
      });
      if (response.status === 401) {
        showSignIn("Қайта кіру қажет.");
        return;
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      version = result.version;
      state = result.data;
      render();
      let message = result.imported + " жазба қосылды.";
      if (result.updated) message += " " + result.updated + " жазбаның жынысы жаңартылды.";
      if (result.duplicates) message += " " + result.duplicates + " бірдей жазба өткізіліп жіберілді.";
      announce(message);
    } catch (failure) {
      const message = failure instanceof TypeError || failure instanceof SyntaxError ?
        "Excel файлын жүктеу мүмкін болмады. Қосылымды тексеріңіз." : failure.message;
      if (feedback.isConnected) {
        feedback.textContent = message;
        feedback.hidden = false;
      } else {
        announce(message);
      }
    } finally {
      saving = false;
      upload.disabled = false;
      upload.textContent = "Excel-ден жүктеу";
    }
  });

  const hint = page === "teachers" ?
    "Үлгідегі баған атауларын сақтаңыз. Жынысын «Әйел» немесе «Ер», сынып пен топты 5А:1 түрінде енгізіңіз." :
    "Үлгідегі баған атауларын сақтаңыз. Сынып пен литераны бөлек жазыңыз. Жынысы бағанына «Қыз» немесе «Ұл» енгізіңіз.";
  section.append(actions, node("p", "", hint), fileInput, feedback);
  return section;
}

function directorySelection(page, updateRows) {
  const selected = new Set();
  const visible = new Map();
  let active = false;
  let deleting = false;

  const toolbar = node("div", "selection-toolbar");
  toolbar.hidden = true;
  const controls = node("div", "selection-controls");
  const selectAll = node("input", "selection-check");
  selectAll.type = "checkbox";
  const selectAllLabel = node("label", "selection-all");
  selectAllLabel.append(selectAll, node("span", "", "Көрсетілгендердің бәрін таңдау"));
  const selectedCount = node("p");
  selectedCount.setAttribute("aria-live", "polite");
  const error = node("p", "error");
  error.setAttribute("role", "alert");
  error.hidden = true;

  const toggle = button("Бірнеше жазбаны таңдау", "secondary", () => {
    active = !active;
    selected.clear();
    error.hidden = true;
    toolbar.hidden = !active;
    toggle.textContent = active ? "Таңдауды тоқтату" : "Бірнеше жазбаны таңдау";
    toggle.setAttribute("aria-expanded", String(active));
    updateRows();
  });
  toggle.setAttribute("aria-expanded", "false");

  const remove = button("Таңдалғандарды жою", "danger", async () => {
    if (saving || deleting || !selected.size) return;
    const remaining = state[page].filter(record => !selected.has(record.id));
    const count = state[page].length - remaining.length;
    if (!count || !window.confirm(count + " таңдалған жазбаны жою керек пе?")) return;
    deleting = true;
    refresh();
    const saved = await save({ ...state, [page]: remaining }, error, remove);
    deleting = false;
    if (saved) {
      render();
      announce(count + " жазба жойылды.");
    } else {
      refresh();
    }
  });

  function refresh() {
    let visibleChecked = 0;
    for (const [id, checkbox] of visible) {
      checkbox.checked = selected.has(id);
      checkbox.disabled = deleting;
      if (checkbox.checked) visibleChecked++;
    }
    selectAll.checked = visible.size > 0 && visibleChecked === visible.size;
    selectAll.indeterminate = visibleChecked > 0 && visibleChecked < visible.size;
    selectAll.disabled = deleting || !visible.size;
    toggle.disabled = deleting;
    remove.disabled = deleting || !selected.size;
    selectedCount.textContent = selected.size + " жазба таңдалды";
  }

  selectAll.addEventListener("change", () => {
    for (const id of visible.keys()) {
      if (selectAll.checked) selected.add(id);
      else selected.delete(id);
    }
    refresh();
  });

  function wrapRow(record, row) {
    if (!active) return row;
    const checkbox = node("input", "selection-check");
    checkbox.type = "checkbox";
    checkbox.setAttribute("aria-label", "Таңдау: " + record.name);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selected.add(record.id);
      else selected.delete(record.id);
      refresh();
    });
    visible.set(record.id, checkbox);
    const pick = node("label", "selection-pick");
    pick.append(checkbox);
    const wrapper = node("div", "selection-row");
    wrapper.append(pick, row);
    return wrapper;
  }

  controls.append(selectAllLabel, selectedCount, remove);
  toolbar.append(controls, error);
  return { toolbar, toggle, wrapRow, refresh, clearVisible: () => visible.clear() };
}

function renderDirectory(page) {
  const config = pages[page];
  const panel = node("section", "panel");
  const toolbar = node("div", "toolbar");
  const searchLabel = node("label", "", "Іздеу");
  const search = node("input");
  search.type = "search";
  search.placeholder = "Аты-жөні бойынша";
  searchLabel.append(search);

  const filterLabel = node("label", "", config.filter);
  const filter = node("select");
  filter.append(new Option("Барлығы", ""));
  const groups = new Map(state[page].map(record => [normalize(recordGroup(record)), recordGroup(record)]));
  for (const [key, value] of [...groups].sort((a, b) => a[1].localeCompare(b[1], "kk", { numeric: true }))) {
    filter.append(new Option(value, key));
  }
  filterLabel.append(filter);
  toolbar.append(searchLabel, filterLabel);

  const count = node("p", "results");
  count.setAttribute("aria-live", "polite");
  const rows = node("div", "rows");
  const selection = role === "admin" ? directorySelection(page, updateRows) : null;
  function updateRows() {
    const query = normalize(search.value);
    const records = state[page]
      .filter(record => normalize(record.name).includes(query) && (!filter.value || normalize(recordGroup(record)) === filter.value))
      .sort((a, b) => a.name.localeCompare(b.name, "kk"));
    count.textContent = records.length + " жазба";
    rows.replaceChildren();
    selection?.clearVisible();
    for (const record of records) {
      const row = button("", "row", () => openDetails(record));
      const initials = record.name.split(/\s+/).slice(0, 2).map(part => Array.from(part)[0]).join("");
      const avatar = node("span", "avatar", initials.toLocaleUpperCase("kk"));
      avatar.setAttribute("aria-hidden", "true");
      const copy = node("span");
      copy.append(node("strong", "", record.name), node("small", "", recordGroup(record)));
      row.append(avatar, copy, arrow());
      rows.append(selection ? selection.wrapRow(record, row) : row);
    }
    if (!records.length) {
      const empty = node("div", "empty");
      empty.append(node("h3", "", state[page].length ? "Жазба табылмады" : "Тізім әзірге бос"));
      if (state[page].length) empty.append(node("p", "", "Іздеу сөзін немесе сүзгіні өзгертіңіз."));
      else if (role === "admin") empty.append(node("p", "", "Алғашқы жазбаны қосу үшін жоғарыдағы батырманы басыңыз."));
      rows.append(empty);
    }
    selection?.refresh();
  }

  search.addEventListener("input", updateRows);
  filter.addEventListener("change", updateRows);
  updateRows();
  if (role === "admin") panel.append(excelActions(page));
  panel.append(toolbar);
  let actions;
  if (selection) {
    panel.append(selection.toolbar);
    actions = node("div", "directory-actions");
    actions.append(selection.toggle, button("+ " + config.singular + " қосу", "primary", () => openEditor()));
  }
  panel.append(count, rows);
  content.append(heading(config.title, config.description, actions), panel);
}

function render() {
  if (!state) return;
  const hash = location.hash.slice(1);
  currentPage = Object.hasOwn(pages, hash) && (hash !== "kmg" || role === "admin") ? hash : "home";
  document.title = pages[currentPage].title + " · Мектеп кабинеті";
  document.querySelector("#breadcrumb").textContent = pages[currentPage].title;
  for (const item of document.querySelectorAll("[data-page]")) {
    if (item.dataset.page === currentPage) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  content.replaceChildren();
  if (currentPage === "home") renderHome();
  else if (currentPage === "school") renderSchool();
  else if (currentPage === "kmg") kmg.renderAdmin(content, state.teachers);
  else renderDirectory(currentPage);
}

function assignmentLabel(assignment) {
  const [className, team] = assignment.split(":");
  return className + " · " + team + "-топ";
}

function assignmentEditor(fields, subject, record) {
  const assignments = [...(record.assignments || [])];
  const section = node("fieldset");
  section.append(node("legend", "", "Сабақ беретін сыныптары"));
  const rows = node("div", "rows");
  const status = node("p", "results");
  status.setAttribute("aria-live", "polite");

  function selectField(title, options, placeholder) {
    const label = node("label", "", title);
    const select = node("select");
    select.append(new Option(placeholder, ""));
    for (const value of options) select.append(new Option(value, value));
    label.append(select);
    section.append(label);
    return select;
  }

  const grade = selectField("Сынып нөмірі", Array.from({ length: 12 }, (_, index) => String(index)), "Таңдаңыз");
  const letter = selectField("Литера", classLetters, "Таңдаңыз");
  const team = selectField("Топ", ["1", "2"], "Таңдаңыз");

  function pendingAssignment() {
    return grade.value + letter.value + ":" + team.value;
  }

  function groupConflicts(assignment) {
    const otherTeachers = state.teachers.filter(item => item.id !== record.id && normalize(item.group) === normalize(subject.value));
    return otherTeachers.some(item => item.assignments?.includes(assignment));
  }

  function refresh() {
    const ready = Boolean(grade.value && letter.value);
    const prior = team.value;
    let firstAvailable = "";
    for (const option of Array.from(team.options).slice(1)) {
      const assignment = grade.value + letter.value + ":" + option.value;
      option.disabled = !ready || assignments.includes(assignment) || groupConflicts(assignment);
      if (!option.disabled && !firstAvailable) firstAvailable = option.value;
    }
    team.value = prior && !team.options[Number(prior)].disabled ? prior : firstAvailable;
    team.disabled = !ready || !firstAvailable;
    add.disabled = team.disabled;
    status.textContent = ready && !firstAvailable ? "Осы пән бойынша бұл сыныптың екі тобы да тағайындалған." : "";
    rows.replaceChildren();
    for (const assignment of assignments) {
      const row = node("div", "row");
      row.append(node("span", "", assignmentLabel(assignment)), button("Алып тастау", "secondary", () => {
        assignments.splice(assignments.indexOf(assignment), 1);
        refresh();
      }));
      rows.append(row);
    }
  }

  const add = button("+ Сыныпты қосу", "secondary", () => {
    assignments.push(pendingAssignment());
    grade.value = "";
    letter.value = "";
    refresh();
  });
  for (const select of [grade, letter]) select.addEventListener("change", () => {
    team.value = "";
    refresh();
  });
  subject.addEventListener("input", refresh);
  section.append(status, add, rows);
  fields.append(section);
  refresh();

  return () => {
    if ((grade.value || letter.value) && (!grade.value || !letter.value || !team.value)) {
      throw new Error("Сынып нөмірін, литераны және бос топты таңдаңыз. Таңдауды алып тастау үшін сынып пен литераны босатыңыз.");
    }
    const result = team.value ? [...assignments, pendingAssignment()] : [...assignments];
    const conflict = result.find(groupConflicts);
    if (conflict) throw new Error("Осы пән бойынша " + assignmentLabel(conflict) + " басқа мұғалімге тағайындалған.");
    return result;
  };
}

function openEditor(record) {
  if (role !== "admin") return;
  const page = pages[currentPage];
  const school = currentPage === "school";
  const data = school ? state.school : record || {};
  recordId = record?.id;
  formError.hidden = true;
  document.querySelector("#dialog-title").textContent = school ? "Мектеп деректері" :
    page.singular + (record ? " деректерін өңдеу" : " қосу");
  document.querySelector("#dialog-description").textContent = "* белгісі бар өрістер міндетті.";
  const fields = document.querySelector("#fields");
  fields.replaceChildren();
  readAssignments = null;
  for (const [key, title, type, required] of page.fields) {
    if (key === "classes") {
      readAssignments = assignmentEditor(fields, fields.querySelector('[name="group"]'), data);
      if (!data.classes) continue;
    }
    const label = node("label", "", (key === "classes" ? "Бұрын енгізілген сыныптар" : title) + (required ? " *" : ""));
    if (type === "select") {
      const select = node("select");
      select.name = key;
      select.append(new Option("Көрсетілмеген", ""));
      if (key === "category") {
        const category = canonicalCategory(data.category) || data.category || "";
        for (const value of teacherCategories) select.append(new Option(value, value));
        if (category && !teacherCategories.includes(category)) select.append(new Option(category, category));
        select.value = category;
      } else {
        for (const [value, name] of Object.entries(genders[currentPage])) select.append(new Option(name, value));
        select.value = data[key] || "";
      }
      label.append(select);
      fields.append(label);
      continue;
    }
    const input = node("input");
    input.name = key;
    input.type = type;
    input.maxLength = 160;
    if (key === "letter") {
      input.maxLength = 1;
      input.pattern = "\\p{L}";
      input.placeholder = "Мысалы, А";
      input.title = "Бір әріп енгізіңіз";
    }
    input.required = Boolean(required);
    input.value = data[key] || "";
    input.addEventListener("input", () => input.setCustomValidity(""));
    label.append(input);
    fields.append(label);
  }
  editor.showModal();
}

function openDetails(record) {
  recordId = record.id;
  deleteError.hidden = true;
  document.querySelector("#detail-title").textContent = record.name;
  document.querySelector("#detail-fields").replaceChildren(...fieldList(pages[currentPage].fields, record).children);
  document.querySelector("#detail-actions").hidden = role !== "admin";
  details.showModal();
}

function announce(message) {
  notice.textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.textContent = ""; }, 2800);
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const entry = {};
  for (const input of form.querySelectorAll("input[name], select[name]")) {
    entry[input.name] = input.value.trim();
    if (input.name === "letter") entry.letter = entry.letter.toLocaleUpperCase("kk");
    if (input.required && !entry[input.name]) {
      input.setCustomValidity("Бұл өрісті толтырыңыз.");
      input.reportValidity();
      return;
    }
  }
  let next;
  if (readAssignments) {
    try {
      entry.assignments = readAssignments();
    } catch (error) {
      formError.textContent = error.message;
      formError.hidden = false;
      return;
    }
  }
  if (currentPage === "school") {
    next = { ...state, school: entry };
  } else {
    entry.id = recordId || crypto.getRandomValues(new Uint32Array(4)).join("-");
    const records = state[currentPage];
    next = { ...state, [currentPage]: recordId ?
      records.map(record => record.id === recordId ? entry : record) : [...records, entry] };
  }
  if (await save(next, formError, form.querySelector('[type="submit"]'))) {
    editor.close();
    render();
    announce("Деректер сақталды.");
  }
});

document.querySelector("#edit").addEventListener("click", () => {
  const record = state[currentPage].find(item => item.id === recordId);
  details.close();
  if (record) openEditor(record);
});
const removeButton = document.querySelector("#remove");
removeButton.addEventListener("click", async () => {
  if (!window.confirm("Осы жазбаны жою керек пе?")) return;
  const next = { ...state, [currentPage]: state[currentPage].filter(item => item.id !== recordId) };
  if (await save(next, deleteError, removeButton)) {
    details.close();
    render();
    announce("Жазба жойылды.");
  }
});
for (const close of document.querySelectorAll("[data-close]")) {
  close.addEventListener("click", () => close.closest("dialog").close());
}
window.addEventListener("hashchange", () => {
  for (const dialog of [editor, details]) if (dialog.open) dialog.close();
  render();
  window.scrollTo(0, 0);
});
const now = new Date();
const today = document.querySelector("#today");
const dateParts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Qyzylorda", year: "numeric", month: "2-digit", day: "2-digit"
}).formatToParts(now).map(({ type, value }) => [type, value]));
const months = ["қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым",
  "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан"];
today.textContent = Number(dateParts.day) + " " + months[Number(dateParts.month) - 1] + " " + dateParts.year;
today.dateTime = [dateParts.year, dateParts.month, dateParts.day].join("-");

function showSignIn(message = "") {
  role = null;
  state = null;
  version = undefined;
  for (const dialog of [editor, details, inviteDialog]) if (dialog.open) dialog.close();
  currentInvite = {};
  inviteUrl.value = "";
  form.reset();
  document.querySelector("#fields").replaceChildren();
  document.querySelector("#detail-title").textContent = "";
  document.querySelector("#detail-fields").replaceChildren();
  appShell.hidden = true;
  content.replaceChildren();
  notice.textContent = "";
  document.title = "Кіру · Мектеп кабинеті";
  document.querySelector("#access-loading").hidden = true;
  document.querySelector("#sign-in").hidden = false;
  document.querySelector("#access-role-field").hidden = publicDemo;
  document.querySelector("#return-to-demo").hidden = !publicDemo;
  document.querySelector("#access-description").textContent = publicDemo
    ? "Әкімші құпиясөзін енгізіңіз."
    : "Кіру рөлін таңдап, құпиясөзді енгізіңіз.";
  if (publicDemo) document.querySelector("#access-role").value = "admin";
  accessError.textContent = message;
  accessError.hidden = !message;
}

async function openWorkspace(accessRole) {
  const response = await fetch(invitedViewerPage ? "/api/viewer/records" : "/api/records");
  if (response.status === 401) {
    if (invitedViewerPage) showViewerAccessError();
    else showSignIn("Қайта кіру қажет.");
    return;
  }
  if (!response.ok) throw new Error("Деректер ашылмады. Қосылымды тексеріп, қайта кіріңіз.");
  const result = await response.json();
  role = accessRole;
  version = result.version;
  state = result.data;

  const previous = role === "admin" && version === 0 ? readPreviousRecords() : null;
  if (previous) {
    try {
      await writeRecords(previous);
      announce("Бұрынғы деректер базаға көшірілді.");
    } catch {
      if (!role) return;
      announce("Бұрынғы деректер көшірілмеді. Олар браузерде сақтаулы.");
    }
  }
  document.querySelector("#storage-status").textContent = "SQLite базасына қосылды";
  const sessionRole = document.querySelector("#session-role");
  sessionRole.textContent = role === "admin" ? "Әкімші" : "Тек көру";
  revealWorkspace(false);
  render();
}

function revealWorkspace(publicView) {
  document.querySelector("#session-role").hidden = publicView;
  signOut.hidden = publicView;
  document.querySelector("#open-viewer-invite").hidden = !publicDemo || !demoAdminPage || role !== "admin";
  document.querySelector("#access-loading").hidden = true;
  document.querySelector("#sign-in").hidden = true;
  appShell.classList.toggle("public-summary", publicView);
  appShell.classList.toggle("admin-workspace", role === "admin" && !publicView);
  document.querySelector('[data-page="kmg"]').hidden = role !== "admin" || publicView;
  appShell.hidden = false;
}

async function openPublicSummary() {
  const response = await fetch("/api/demo");
  if (!response.ok) throw new Error();
  const { summary } = await response.json();
  document.title = "Мектеп кабинеті";
  document.querySelector("#breadcrumb").textContent = "Шолу";
  renderPublicSummary(summary);
  revealWorkspace(true);
}

function showViewerAccessError(message = "Тізімді көру үшін әкімшіден жаңа көру сілтемесін алыңыз.") {
  role = null;
  state = null;
  version = undefined;
  appShell.hidden = true;
  content.replaceChildren();
  document.querySelector("#sign-in").hidden = true;
  const status = document.querySelector("#access-loading");
  status.textContent = message;
  status.hidden = false;
}

async function openInvitedViewer() {
  const params = new URLSearchParams(location.hash.slice(1));
  if (params.has("access")) {
    const token = params.get("access");
    history.replaceState(null, "", location.pathname + "#home");
    const response = await fetch("/api/viewer/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token })
    });
    if (!response.ok) {
      showViewerAccessError();
      return;
    }
  }
  await openWorkspace("viewer");
}

const inviteDialog = document.querySelector("#viewer-invite");
const inviteUrl = document.querySelector("#viewer-invite-url");
const inviteStatus = document.querySelector("#viewer-invite-status");
const inviteError = document.querySelector("#viewer-invite-error");
const inviteCreate = document.querySelector("#create-viewer-invite");
const inviteRevoke = document.querySelector("#revoke-viewer-invite");
const inviteCopy = document.querySelector("#copy-viewer-invite");
const inviteDateFormat = new Intl.DateTimeFormat("kk-KZ", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Qyzylorda"
});
let currentInvite = {};

function renderInvite(busy = false) {
  const { active, expiresAt, url } = currentInvite;
  const showLink = Boolean(url) && !busy;
  inviteUrl.value = showLink ? url : "";
  document.querySelector("#viewer-invite-url-field").hidden = !showLink;
  inviteCopy.hidden = !showLink;
  inviteRevoke.hidden = !active;
  inviteRevoke.disabled = busy;
  inviteCreate.disabled = busy;
  inviteCreate.textContent = active ? "Жаңа сілтеме жасау" : "Сілтеме жасау";
  inviteStatus.textContent = busy ? "Жүктелуде…" : active ?
    "Сілтеме " + inviteDateFormat.format(new Date(expiresAt)) + " дейін жарамды." :
    "Көру сілтемесі жасалған жоқ.";
}

async function requestInvite(method) {
  inviteError.hidden = true;
  renderInvite(true);
  try {
    const response = await fetch("/api/viewer/invite", { method });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Сілтеме баптауын ашу мүмкін болмады.");
    if (result.token) {
      const url = new URL("/view", location.origin);
      url.hash = new URLSearchParams({ access: result.token }).toString();
      currentInvite = { active: true, expiresAt: result.expiresAt, url: url.toString() };
    } else {
      const url = result.active && result.expiresAt === currentInvite.expiresAt ? currentInvite.url : "";
      currentInvite = { ...result, url };
    }
  } catch (failure) {
    currentInvite = {};
    inviteError.textContent = failure instanceof TypeError || failure instanceof SyntaxError ?
      "Серверге қосылу мүмкін болмады." : failure.message;
    inviteError.hidden = false;
  } finally {
    renderInvite();
  }
}

document.querySelector("#open-viewer-invite").addEventListener("click", () => {
  inviteDialog.showModal();
  void requestInvite("GET");
});
inviteCreate.addEventListener("click", () => {
  if (!currentInvite.active || window.confirm("Жаңа сілтеме жасағанда алдыңғы сілтеменің күші жойылады. Жалғастырасыз ба?")) {
    void requestInvite("POST");
  }
});
inviteRevoke.addEventListener("click", () => {
  if (window.confirm("Көру сілтемесінің күшін жоясыз ба?")) void requestInvite("DELETE");
});
inviteCopy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(inviteUrl.value);
    inviteStatus.textContent = "Сілтеме көшірілді.";
  } catch {
    inviteUrl.select();
    inviteStatus.textContent = "Сілтемені көшіру үшін Ctrl+C басыңыз.";
  }
});

accessForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (role) return;
  const submit = document.querySelector("#access-submit");
  if (submit.disabled) return;
  const passwordInput = document.querySelector("#access-password");
  const credentials = { role: document.querySelector("#access-role").value, password: passwordInput.value };
  passwordInput.value = "";
  submit.disabled = true;
  accessError.hidden = true;
  try {
    const response = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(credentials)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Кіру мүмкін болмады.");
    await openWorkspace(result.role);
  } catch (failure) {
    showSignIn(failure instanceof TypeError || failure instanceof SyntaxError ?
      "Серверге қосылу мүмкін болмады." : failure.message);
    passwordInput.focus();
  } finally {
    submit.disabled = false;
  }
});

signOut.addEventListener("click", async () => {
  if (saving) {
    announce("Сақтау аяқталған соң қайта басыңыз.");
    return;
  }
  signOut.disabled = true;
  try {
    const response = await fetch(invitedViewerPage ? "/api/viewer/session" : "/api/session", { method: "DELETE" });
    if (!response.ok && response.status !== 401) throw new Error();
    showSignIn();
    if (publicDemo || invitedViewerPage) {
      location.assign("/");
    } else {
      document.querySelector("#access-password").focus();
    }
  } catch {
    if (role) announce("Шығу мүмкін болмады. Қосылымды тексеріп, қайта көріңіз.");
    else showSignIn("Демо ашылмады. Қосылымды тексеріңіз.");
  } finally {
    signOut.disabled = false;
  }
});

document.querySelector("#return-to-demo").addEventListener("click", () => location.assign("/"));

async function initialize() {
  if (teacherPage) {
    await kmg.openTeacher();
    return;
  }
  try {
    if (invitedViewerPage) {
      await openInvitedViewer();
      return;
    }
    const response = await fetch("/api/session");
    if (!response.ok) throw new Error();
    const result = await response.json();
    publicDemo = result.publicDemo === true;
    if (publicDemo && !demoAdminPage) await openPublicSummary();
    else if (!result.role || publicDemo && result.role !== "admin") showSignIn();
    else await openWorkspace(result.role);
  } catch {
    if (invitedViewerPage) {
      showViewerAccessError("Көру бетін ашу мүмкін болмады. Бетті жаңартып көріңіз.");
    } else if (publicDemo && !demoAdminPage) {
      document.querySelector("#access-loading").textContent = "Көрсеткіштерді жүктеу мүмкін болмады. Бетті жаңартып көріңіз.";
    } else {
      showSignIn("Серверге қосылу мүмкін болмады.");
    }
  }
}

initialize();
