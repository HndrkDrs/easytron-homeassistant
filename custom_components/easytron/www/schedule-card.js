/* Dashboard card that edits the weekly schedule of an EASYTRON room. */

const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const MAX_PHASES = 3;
const STEP = 10; // minutes, like the heatapp app
const END = 24 * 60;

const TEXTS = {
  en: {
    title: "Schedule",
    day: "Day",
    day2: "Day 2",
    night: "Night",
    add: "Add time",
    remove: "Remove time",
    from: "From",
    to: "To",
    nightOnly: "Night temperature all day.",
    allDay: "Day temperature all day. A target set by hand stays until you undo it.",
    copyDays: "Same times on",
    all: "All",
    copyRooms: "Also save for",
    copyRoomsHint: "Replaces the whole week there.",
    discard: "Discard",
    save: "Save",
    loading: "Loading …",
    saving: "Saving …",
    saved: "Saved",
    retry: "Try again",
    empty: "The week needs at least one time with the day temperature.",
    missing: "Select a thermostat of the EASYTRON integration.",
  },
  de: {
    title: "Schaltzeiten",
    day: "Tag",
    day2: "Tag 2",
    night: "Nacht",
    add: "Tagphase hinzufügen",
    remove: "Tagphase löschen",
    from: "Von",
    to: "Bis",
    nightOnly: "Den ganzen Tag Nachttemperatur.",
    allDay: "Den ganzen Tag Tagtemperatur. Von Hand geänderte Werte bleiben, bis du sie zurückstellst.",
    copyDays: "Gleiche Zeiten auch am",
    all: "Alle",
    copyRooms: "Auch speichern für",
    copyRoomsHint: "Ersetzt dort die ganze Woche.",
    discard: "Verwerfen",
    save: "Speichern",
    loading: "Wird geladen …",
    saving: "Wird gespeichert …",
    saved: "Gespeichert",
    retry: "Erneut versuchen",
    empty: "Die Woche braucht mindestens eine Tagphase.",
    missing: "Wähle ein Thermostat der EASYTRON-Integration aus.",
  },
};

const STYLE = `
  :host { display: block; --easytron-line: color-mix(in srgb, var(--primary-text-color) 35%, transparent); }
  ha-card { padding: 16px; color: var(--primary-text-color); }
  h2 { margin: 0; font-size: 16px; font-weight: 500; line-height: 24px; }
  h3 { margin: 0; font-size: 14px; font-weight: 500; line-height: 20px; }
  button, select { font: inherit; color: inherit; }
  button { cursor: pointer; }
  button:disabled { cursor: default; opacity: 0.45; }
  button:focus-visible, select:focus-visible {
    outline: 2px solid var(--primary-color); outline-offset: 2px;
  }
  .muted { color: var(--secondary-text-color); font-size: 14px; line-height: 20px; }
  .legend { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 4px 0 12px; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .legend i { width: 14px; height: 10px; border-radius: 3px; }
  .day-color { background: var(--state-climate-heat-color, #ff8100); }
  .day2-color { background: var(--state-climate-heat-color, #ff8100); opacity: 0.55; }
  .night-color { background: var(--disabled-color, #bdbdbd); opacity: 0.45; }
  .axis { position: relative; height: 16px; margin: 0 8px 0 44px; font-size: 12px; }
  .axis span { position: absolute; transform: translateX(-50%); line-height: 16px; }
  .axis span:first-child { transform: none; }
  .axis span:last-child { transform: translateX(-100%); }
  .weekday {
    display: flex; align-items: center; width: 100%; min-height: 44px; padding: 0 8px 0 0;
    border: 0; border-radius: 8px; background: none; text-align: start;
  }
  .weekday[aria-pressed="true"] { background: var(--secondary-background-color); font-weight: 500; }
  .weekday b { flex: none; width: 44px; box-sizing: border-box; padding-inline-start: 10px; font-weight: inherit; }
  .bar { position: relative; flex: 1; height: 20px; border-radius: 5px; overflow: hidden; }
  .bar i { position: absolute; top: 0; bottom: 0; }
  .bar i.night-color { left: 0; right: 0; }
  .bar i.gap { background: var(--ha-card-background, var(--card-background-color, #fff)); opacity: 1; }
  .editor { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--divider-color); }
  .phase { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
  .phase label { flex: 1; min-width: 0; }
  .phase label span { display: block; }
  select {
    width: 100%; height: 44px; padding: 0 8px; border-radius: 8px;
    border: 1px solid var(--easytron-line); font-size: 16px;
    background: var(--ha-card-background, var(--card-background-color, #fff));
  }
  .icon { flex: none; align-self: flex-end; width: 44px; height: 44px; padding: 10px; border: 0; border-radius: 22px; background: none; }
  .icon svg { display: block; width: 24px; height: 24px; fill: currentColor; }
  .add {
    width: 100%; min-height: 44px; margin-top: 8px; border-radius: 8px; background: none;
    border: 1px dashed var(--easytron-line);
  }
  .group { margin-top: 16px; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
  .chip {
    min-width: 44px; min-height: 44px; padding: 0 12px; border-radius: 22px; background: none;
    border: 1px solid var(--easytron-line);
  }
  .days { gap: 4px; }
  .days .chip { padding: 0 8px; }
  .chip[aria-pressed="true"] {
    border-color: var(--primary-color);
    background: color-mix(in srgb, var(--primary-color) 25%, transparent);
  }
  .actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  .actions .status { flex: 1; min-width: 0; }
  .actions button { min-height: 44px; padding: 0 16px; border: 0; border-radius: 22px; background: none; color: var(--primary-color); font-weight: 500; }
  .actions .save { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .error { color: var(--error-color, #db4437); }
`;

const escapeHtml = (text) =>
  String(text).replace(
    /[&<>"']/g,
    (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char],
  );
const toMinutes = (text) => {
  const [hours, minutes] = text.split(":").map(Number);
  return hours * 60 + minutes;
};
const toText = (minutes) =>
  `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const roomName = (hass, id) => hass.states[id].attributes.friendly_name || id;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** Turn the answer of easytron.get_schedule into minutes, one list per weekday. */
const fromSchedule = (schedule) =>
  DAYS.map((day) =>
    schedule[day].map((phase) => ({
      from: toMinutes(phase.from),
      to: toMinutes(phase.to),
      type: phase.type || "H",
    })),
  );
const toPhases = (day) =>
  day.map((phase) => ({ from: toText(phase.from), to: toText(phase.to), type: phase.type }));

/** Return the times to choose from, always including the current one. */
const choices = (first, last, current) => {
  const times = new Set([current]);
  for (let time = Math.ceil(first / STEP) * STEP; time <= last; time += STEP) times.add(time);
  return [...times].sort((a, b) => a - b);
};

/** Suggest a new phase in the middle of the longest gap, or null if there is no room. */
const suggestPhase = (day) => {
  if (day.length >= MAX_PHASES) return null;
  if (!day.length) return { from: 6 * 60, to: 22 * 60, type: "H" };
  let best = { from: 0, length: 0 };
  let from = 0;
  for (const next of [...day.map((phase) => [phase.from, phase.to]), [END, END]]) {
    if (next[0] - from > best.length) best = { from, length: next[0] - from };
    from = next[1];
  }
  const length = Math.min(120, Math.floor(best.length / STEP) * STEP);
  if (!length) return null;
  const start = best.from + Math.floor((best.length - length) / 2 / STEP) * STEP;
  return { from: start, to: start + length, type: "H" };
};

class EasytronScheduleCard extends HTMLElement {
  static getStubConfig(hass) {
    return { entity: EasytronScheduleCard.rooms(hass)[0] || "" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { domain: "climate", integration: "easytron" } },
        },
        { name: "title", selector: { text: {} } },
      ],
    };
  }

  static rooms(hass) {
    return Object.values(hass.entities || {})
      .filter((entry) => entry.platform === "easytron" && entry.entity_id.startsWith("climate."))
      .map((entry) => entry.entity_id)
      .filter((id) => hass.states[id])
      .sort((a, b) => roomName(hass, a).localeCompare(roomName(hass, b)));
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.addEventListener("click", (event) => this._click(event));
    this.shadowRoot.addEventListener("change", (event) => this._change(event));
    this._reset();
  }

  setConfig(config) {
    if (config.entity && !config.entity.startsWith("climate.")) {
      throw new Error("The entity has to be a thermostat (climate).");
    }
    const changed = config.entity !== this._config?.entity;
    this._config = config;
    if (changed) this._reset();
    if (this._hass) this._start();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    // Only a few values matter. Rendering more often would close an open list.
    const state = hass.states[this._config?.entity];
    const shown = JSON.stringify([
      state?.attributes.friendly_name,
      state?.attributes.day_temperature,
      state?.attributes.night_temperature,
      hass.language,
      EasytronScheduleCard.rooms(hass),
    ]);
    if (first) {
      this._shown = shown;
      this._start();
    } else if (shown !== this._shown) {
      this._shown = shown;
      this._render();
    }
  }

  connectedCallback() {
    // The schedule may have been changed in the app since the page was last open.
    if (this._hass && !this._dirty && !this._busy) this._start();
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  get _text() {
    return TEXTS[this._hass?.language?.split("-")[0]] || TEXTS.en;
  }

  get _dirty() {
    return Boolean(this._week) && (!same(this._week, this._saved) || this._targets.size > 0);
  }

  _reset() {
    this._week = null; // what is shown
    this._saved = null; // what the base station has
    this._selected = null;
    this._targets = new Set();
    this._busy = false;
    this._message = null;
    this._error = null;
  }

  _start() {
    if (this._config?.entity && !this._busy) this._load();
    else this._render();
  }

  async _load() {
    const entity = this._config.entity;
    this._error = null;
    this._message = this._text.loading;
    this._busy = true;
    this._render();
    try {
      const answer = await this._hass.callService(
        "easytron",
        "get_schedule",
        {},
        { entity_id: entity },
        false,
        true,
      );
      if (entity !== this._config.entity) return;
      this._saved = fromSchedule(answer.response[entity]);
      this._week = structuredClone(this._saved);
      this._targets.clear();
    } catch (error) {
      if (entity !== this._config.entity) return;
      this._error = error.message || String(error);
    }
    this._message = null;
    this._busy = false;
    this._render();
  }

  async _save() {
    const entity = this._config.entity;
    const week = structuredClone(this._week);
    // Other rooms get the whole week. This one keeps days that were not touched.
    const everything = this._targets.size > 0;
    const days = {};
    DAYS.forEach((day, index) => {
      if (everything || !same(week[index], this._saved[index])) days[day] = toPhases(week[index]);
    });
    this._error = null;
    this._message = this._text.saving;
    this._busy = true;
    this._render();
    try {
      await this._hass.callService(
        "easytron",
        "set_schedule",
        days,
        { entity_id: [entity, ...this._targets] },
        false,
      );
      if (entity !== this._config.entity) return;
      this._saved = week;
      this._targets.clear();
      this._message = this._text.saved;
    } catch (error) {
      if (entity !== this._config.entity) return;
      this._message = null;
      this._error = error.message || String(error);
    }
    this._busy = false;
    this._render();
  }

  _click(event) {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    const { action, value } = button.dataset;
    const day = this._week?.[this._selected];
    this._message = null;
    if (action === "select") {
      this._selected = this._selected === Number(value) ? null : Number(value);
    } else if (action === "add") {
      day.push(suggestPhase(day));
      day.sort((a, b) => a.from - b.from);
    } else if (action === "remove") {
      day.splice(Number(value), 1);
    } else if (action === "copy") {
      const targets = value === "all" ? DAYS.keys() : [Number(value)];
      for (const target of targets) this._week[target] = structuredClone(day);
    } else if (action === "room") {
      if (!this._targets.delete(value)) this._targets.add(value);
    } else if (action === "save") {
      this._save();
      return;
    } else {
      // Discard or try again: show what the base station has now.
      this._load();
      return;
    }
    this._render();
  }

  _change(event) {
    const { index, edge } = event.target.dataset;
    if (!edge) return;
    this._message = null;
    this._week[this._selected][Number(index)][edge] = Number(event.target.value);
    this._render();
  }

  _weekday(index, style) {
    // 2024-01-01 was a Monday.
    const format = { weekday: style, timeZone: "UTC" };
    return new Intl.DateTimeFormat(this._hass.language, format)
      .format(new Date(Date.UTC(2024, 0, 1 + index)))
      .replace(".", "");
  }

  _temperature(value) {
    if (typeof value !== "number") return "";
    const number = new Intl.NumberFormat(this._hass.language, { minimumFractionDigits: 1 });
    return ` ${number.format(value)} °C`;
  }

  _render() {
    const text = this._text;
    const state = this._hass?.states[this._config?.entity];
    const title = this._config?.title || text.title;
    const content = state
      ? this._renderLegend(state) + (this._week ? this._renderWeek() : "") + this._renderActions()
      : `<div class="muted">${text.missing}</div>`;
    const focused = this.shadowRoot.activeElement?.id;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <ha-card><h2>${escapeHtml(title)}</h2>${content}</ha-card>`;
    if (focused) this.shadowRoot.getElementById(focused)?.focus();
  }

  _renderLegend(state) {
    const text = this._text;
    const second = this._week?.flat().some((phase) => phase.type === "L");
    return `<div class="legend muted">
      <span><i class="day-color"></i>${text.day}${this._temperature(state.attributes.day_temperature)}</span>
      ${second ? `<span><i class="day2-color"></i>${text.day2}</span>` : ""}
      <span><i class="night-color"></i>${text.night}${this._temperature(state.attributes.night_temperature)}</span>
    </div>`;
  }

  _renderWeek() {
    const place = (from, to) => `left:${(from / END) * 100}%;width:${((to - from) / END) * 100}%`;
    const rows = this._week.map((day, index) => {
      const phases = day.map(
        (phase) => `<i class="gap" style="${place(phase.from, phase.to)}"></i>
          <i class="${phase.type === "L" ? "day2-color" : "day-color"}" style="${place(phase.from, phase.to)}"></i>`,
      );
      const times = day.map((phase) => `${toText(phase.from)}–${toText(phase.to)}`).join(", ");
      const label = `${this._weekday(index, "long")}: ${times || this._text.nightOnly}`;
      return `<button id="day${index}" class="weekday" data-action="select" data-value="${index}"
          aria-pressed="${index === this._selected}" aria-label="${escapeHtml(label)}" title="${escapeHtml(times)}">
          <b>${this._weekday(index, "short")}</b>
          <span class="bar"><i class="night-color"></i>${phases.join("")}</span></button>`;
    });
    const axis = [0, 6, 12, 18, 24].map((hour) => `<span style="left:${(hour / 24) * 100}%">${hour}</span>`);
    return `<div class="axis muted" aria-hidden="true">${axis.join("")}</div>${rows.join("")}
      ${this._selected === null ? "" : this._renderEditor()}`;
  }

  _renderEditor() {
    const text = this._text;
    const day = this._week[this._selected];
    const busy = this._busy ? "disabled" : "";
    const phases = day.map((phase, index) => {
      const earliest = index ? day[index - 1].to : 0;
      const latest = index + 1 < day.length ? day[index + 1].from : END;
      const list = (edge, times) => `<label><span class="muted">${text[edge]}</span>
        <select id="${edge}${index}" data-index="${index}" data-edge="${edge}" ${busy}>${times
          .map((time) => `<option value="${time}" ${time === phase[edge] ? "selected" : ""}>${toText(time)}</option>`)
          .join("")}</select></label>`;
      return `<div class="phase">
        ${list("from", choices(earliest, phase.to - STEP, phase.from))}
        ${list("to", choices(phase.from + STEP, latest, phase.to))}
        <button id="remove${index}" class="icon" data-action="remove" data-value="${index}" ${busy}
          aria-label="${text.remove}" title="${text.remove}"><svg viewBox="0 0 24 24" aria-hidden="true"><path
          d="M9 3v1H4v2h1v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6h1V4h-5V3zM7 6h10v13H7zm2 2v9h2V8zm4 0v9h2V8z"/></svg></button>
      </div>`;
    });
    const full = day.length === 1 && day[0].from === 0 && day[0].to === END;
    const hint = day.length ? (full ? text.allDay : "") : text.nightOnly;
    const chip = (value, label, pressed) => `<button id="copy${value}" class="chip" data-action="copy"
      data-value="${value}" aria-pressed="${pressed}" ${busy}>${label}</button>`;
    const others = DAYS.map((_, index) => index).filter((index) => index !== this._selected);
    const equal = (index) => same(this._week[index], day);
    const rooms = EasytronScheduleCard.rooms(this._hass).filter((id) => id !== this._config.entity);
    return `<div class="editor"><h3>${this._weekday(this._selected, "long")}</h3>
      ${hint ? `<div class="muted">${hint}</div>` : ""}${phases.join("")}
      <button id="add" class="add" data-action="add" ${busy || suggestPhase(day) ? busy : "disabled"}>+ ${text.add}</button>
      <div class="group"><div class="muted">${text.copyDays}</div><div class="chips days">
        ${others.map((index) => chip(index, this._weekday(index, "short"), equal(index))).join("")}
        ${chip("all", text.all, others.every(equal))}</div></div>
      ${rooms.length ? this._renderRooms(rooms, busy) : ""}</div>`;
  }

  _renderRooms(rooms, busy) {
    const chips = rooms.map(
      (id) => `<button id="room-${escapeHtml(id)}" class="chip" data-action="room" data-value="${escapeHtml(id)}"
        aria-pressed="${this._targets.has(id)}" ${busy}>${escapeHtml(roomName(this._hass, id))}</button>`,
    );
    return `<div class="group"><div class="muted">${this._text.copyRooms}</div>
      <div class="chips">${chips.join("")}</div>
      ${this._targets.size ? `<div class="muted" style="margin-top:6px">${this._text.copyRoomsHint}</div>` : ""}</div>`;
  }

  _renderActions() {
    const text = this._text;
    const empty = this._week && !this._week.some((day) => day.length);
    const problem = this._error || (empty && this._dirty ? text.empty : null);
    if (!problem && !this._message && !this._dirty) return "";
    const status = problem
      ? `<span class="status error" role="alert">${escapeHtml(problem)}</span>`
      : `<span class="status muted" role="status">${this._message || ""}</span>`;
    let buttons = "";
    if (!this._week && this._error) {
      buttons = `<button id="retry" data-action="retry">${text.retry}</button>`;
    } else if (this._dirty) {
      const busy = this._busy ? "disabled" : "";
      buttons = `<button id="discard" data-action="discard" ${busy}>${text.discard}</button>
        <button id="save" class="save" data-action="save" ${empty ? "disabled" : busy}>${text.save}</button>`;
    }
    return `<div class="actions">${status}${buttons}</div>`;
  }
}

if (!customElements.get("easytron-schedule-card")) {
  customElements.define("easytron-schedule-card", EasytronScheduleCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "easytron-schedule-card",
    name: "EASYTRON",
    description: "Shows and edits the weekly schedule of a room.",
    documentationURL: "https://github.com/HndrkDrs/easytron-homeassistant#dashboard-card",
  });
}
