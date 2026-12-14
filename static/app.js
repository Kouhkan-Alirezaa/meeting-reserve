for (const link of document.querySelectorAll(".bar nav a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}

const toggle = document.querySelector("[data-password-toggle]");
if (toggle) {
  toggle.addEventListener("click", () => {
    const input = document.getElementById("password");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggle.textContent = show ? "پنهان‌کردن" : "نمایش";
    toggle.setAttribute("aria-pressed", String(show));
  });
}

const login = document.querySelector("[data-login]");
if (login) {
  login.addEventListener("submit", () => {
    const button = login.querySelector("button[type=submit], .primary");
    button.disabled = true;
    button.textContent = "در حال ورود…";
  });
  window.addEventListener("pageshow", () => {
    const button = login.querySelector(".primary");
    button.disabled = false;
    button.textContent = "ورود";
  });
}

for (const calendar of document.querySelectorAll(".calendar")) {
  const scroller = calendar.querySelector(".calendar-scroll");
  const grid = calendar.querySelector(".calendar-grid");
  const picker = calendar.querySelector("[data-day-picker]");
  const hour = parseFloat(getComputedStyle(grid).getPropertyValue("--hour"));
  scroller.scrollTop = Number(scroller.dataset.scrollMinute) * hour / 60;
  function selectDay() {
    for (const column of calendar.querySelectorAll("[data-day]")) {
      column.classList.toggle("mobile-day", column.dataset.day === picker.value);
    }
  }
  grid.classList.add("daily");
  picker.closest(".mobile-picker").hidden = false;
  picker.addEventListener("change", selectDay);
  selectDay();
}

const form = document.querySelector("[data-slot-form]");
if (form) {
  const fields = form.elements;
  const preview = document.getElementById("span-preview");
  const normalize = (value) => value.replace(/[۰-۹٠-٩]/g, (digit) =>
    String(digit.charCodeAt(0) % 16));
  const dateFormat = new Intl.DateTimeFormat("en-US-u-ca-persian-nu-latn", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: "UTC"
  });
  const dayMs = 86400000;

  function parts(day) {
    const values = Object.fromEntries(dateFormat.formatToParts(day * dayMs).map(({type, value}) => [type, value]));
    return [Number(values.year), Number(values.month), Number(values.day)];
  }

  function calendarDay(text) {
    const match = normalize(text.trim()).match(/^([0-9]{4})\/([0-9]{1,2})\/([0-9]{1,2})$/);
    if (!match) return null;
    const [, year, month, day] = match.map(Number);
    if (year < 1 || year > 9377 || month < 1 || month > 12 || day < 1 || day > 31) return null;
    const target = year * 10000 + month * 100 + day;
    let low = Math.floor(Date.UTC(year + 621, 0, 1) / dayMs);
    let high = low + 740;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      const [y, m, d] = parts(middle);
      const value = y * 10000 + m * 100 + d;
      if (value === target) return middle;
      if (value < target) low = middle + 1;
      else high = middle - 1;
    }
    return null;
  }

  function minutes(text) {
    const match = normalize(text.trim()).match(/^([0-9]{1,2}):([0-9]{2})$/);
    if (!match || Number(match[1]) > 23 || Number(match[2]) > 59) return null;
    return Number(match[1]) * 60 + Number(match[2]);
  }

  function endpoint(date, time) {
    const day = calendarDay(date);
    const minute = minutes(time);
    return day === null || minute === null ? null : day * 1440 + minute;
  }

  const pad = (value) => String(value).padStart(2, "0");
  function label(value) {
    const day = Math.floor(value / 1440);
    const minute = value - day * 1440;
    const [y, m, d] = parts(day);
    return `${String(y).padStart(4, "0")}/${pad(m)}/${pad(d)} · ${pad(Math.floor(minute / 60))}:${pad(minute % 60)}`;
  }

  let previous = fields.mode.value;
  function refresh() {
    for (const group of form.querySelectorAll("[data-end-mode]")) {
      const active = group.dataset.endMode === fields.mode.value;
      group.hidden = !active;
      group.querySelector("input").disabled = !active;
    }
    const start = endpoint(fields.date.value, fields.time.value);
    if (fields.mode.value !== previous && start !== null) {
      if (fields.mode.value === "duration") {
        const end = endpoint(fields.end_date.value || fields.date.value, fields.end_time.value);
        if (end !== null && end > start) fields.duration.value = end - start;
      } else {
        const duration = Number(normalize(fields.duration.value.trim()));
        if (Number.isSafeInteger(duration) && duration > 0 && duration <= 5256000000) {
          const [date, time] = label(start + duration).split(" · ");
          fields.end_date.value = date;
          fields.end_time.value = time;
        }
      }
    }
    previous = fields.mode.value;
    const duration = Number(normalize(fields.duration.value.trim()));
    const end = previous === "duration"
      ? (Number.isSafeInteger(duration) && duration > 0 && duration <= 5256000000 ? start + duration : null)
      : endpoint(fields.end_date.value || fields.date.value, fields.end_time.value);
    preview.replaceChildren();
    if (start !== null && end !== null && end > start) {
      const a = document.createElement("bdi");
      const b = document.createElement("bdi");
      a.textContent = label(start);
      b.textContent = label(end);
      preview.append(a, " تا ", b);
    }
  }

  form.addEventListener("input", refresh);
  refresh();
}
