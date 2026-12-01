"use strict";

const SEVERITY_ORDER = { ERROR: 3, WARNING: 2, INFO: 1 };
const SEVERITY_LABELS = {
  ERROR: "Fehler",
  WARNING: "Warnung",
  INFO: "Hinweis",
};
const ALERT_CLASSES = {
  ERROR: "alert-danger",
  WARNING: "alert-warning",
  INFO: "alert-info",
};
const SEVERITY_ICONS = { ERROR: "!", WARNING: "i", INFO: "i" };
const ROW_CLASSES = ["load-rule-error", "load-rule-warning", "load-rule-info"];

function severityOf(item) {
  const severity = String(item.severity || "ERROR").toUpperCase();
  if (!Object.prototype.hasOwnProperty.call(SEVERITY_ORDER, severity)) {
    throw new RangeError(`Unbekannte Load-Regel-Schwere: ${severity}`);
  }
  return severity;
}

export function resolveAffectedSeats(item, entries) {
  const seats = new Set(
    (Array.isArray(item.seat_numbers) ? item.seat_numbers : [])
      .map(Number)
      .filter((seat) => Number.isSafeInteger(seat) && seat > 0)
  );
  const personIds = new Set(
    (Array.isArray(item.person_ids) ? item.person_ids : []).map(String)
  );
  for (const entry of Array.isArray(entries) ? entries : []) {
    if (personIds.has(String(entry.personId))) {
      const seat = Number(entry.seat);
      if (Number.isSafeInteger(seat) && seat > 0) seats.add(seat);
    }
  }
  return Array.from(seats).sort((a, b) => a - b);
}

function orderedItems(items) {
  return items
    .map((item, index) => ({ item, index, severity: severityOf(item) }))
    .sort((left, right) =>
      SEVERITY_ORDER[right.severity] - SEVERITY_ORDER[left.severity]
      || left.index - right.index
    );
}

function itemTooltip(items) {
  return items.map(({ item, severity }) =>
    `${SEVERITY_LABELS[severity]}: ${item.message}`
  ).join("\n");
}

function makeIndicator(doc, severity, tooltip) {
  const indicator = doc.createElement("span");
  indicator.className = `load-rule-indicator load-rule-indicator-${severity.toLowerCase()}`;
  indicator.textContent = SEVERITY_ICONS[severity];
  indicator.title = tooltip;
  indicator.setAttribute("role", "img");
  indicator.setAttribute("aria-label", SEVERITY_LABELS[severity]);
  return indicator;
}

export function renderLoadValidationFeedback({
  document: doc,
  container,
  items,
  entries,
  highlightDurationMs = 2000,
}) {
  const normalizedItems = orderedItems(Array.isArray(items) ? items : []);
  const bySeat = new Map();
  const affectedSeats = new Set();
  for (const record of normalizedItems) {
    for (const seat of resolveAffectedSeats(record.item, entries)) {
      affectedSeats.add(seat);
      if (!bySeat.has(seat)) bySeat.set(seat, []);
      bySeat.get(seat).push(record);
    }
  }

  doc.querySelectorAll(".load-rule-diagnostic-row").forEach((row) => row.remove());
  const tableBody = doc.querySelector("#load-editor-table tbody");
  if (tableBody) {
    const existingSeats = new Set(
      Array.from(tableBody.querySelectorAll(".seat-row[data-seat]"))
        .map((row) => Number(row.dataset.seat))
    );
    for (const seat of affectedSeats) {
      if (existingSeats.has(seat)) continue;
      const row = doc.createElement("tr");
      row.className = "seat-row load-rule-diagnostic-row";
      row.dataset.seat = String(seat);
      const cell = doc.createElement("td");
      cell.colSpan = 5;
      cell.textContent = `Sitz ${seat} – außerhalb der vorhandenen Editorzeilen`;
      row.appendChild(cell);
      tableBody.appendChild(row);
    }
  }

  const editorTable = doc.querySelector("#load-editor-table");
  const rows = Array.from(
    (editorTable || doc).querySelectorAll(".seat-row[data-seat]")
  );
  const rowsBySeat = new Map();
  for (const row of rows) {
    const seat = Number(row.dataset.seat);
    rowsBySeat.set(seat, row);
    row.classList.remove(...ROW_CLASSES, "load-rule-navigation-highlight");
    delete row.dataset.loadRuleBlockIds;
    const input = row.querySelector(".person-input");
    if (input) input.classList.remove(...ROW_CLASSES);
    const hints = row.querySelector(".seat-validity-hints");
    hints?.querySelectorAll(".load-rule-indicator").forEach((el) => el.remove());
    if (input?.dataset.loadRuleOriginalTitle !== undefined) {
      input.title = input.dataset.loadRuleOriginalTitle;
      delete input.dataset.loadRuleOriginalTitle;
    }
  }

  for (const [seat, records] of bySeat) {
    const row = rowsBySeat.get(seat);
    if (!row) continue;
    const strongest = records[0].severity;
    row.classList.add(`load-rule-${strongest.toLowerCase()}`);
    const blockIds = Array.from(new Set(records.flatMap(({ item }) =>
      Array.isArray(item.block_ids) ? item.block_ids : []
    )));
    if (blockIds.length) row.dataset.loadRuleBlockIds = blockIds.join(" ");

    const tooltip = itemTooltip(records);
    const input = row.querySelector(".person-input");
    if (input) {
      input.classList.add(`load-rule-${strongest.toLowerCase()}`);
      if (input.dataset.loadRuleOriginalTitle === undefined) {
        input.dataset.loadRuleOriginalTitle = input.title;
      }
      input.title = tooltip;
    }
    const hints = row.querySelector(".seat-validity-hints");
    if (hints) hints.appendChild(makeIndicator(doc, strongest, tooltip));
  }

  if (!container) return { bySeat, rowsBySeat };
  container.innerHTML = "";
  container.classList.remove("alert-danger", "alert-warning", "alert-info");
  if (!normalizedItems.length) {
    container.classList.add("d-none", "alert-warning");
    return { bySeat, rowsBySeat };
  }

  container.classList.remove("d-none");
  const bannerSeverity = normalizedItems[0].severity;
  container.classList.add(ALERT_CLASSES[bannerSeverity]);
  const heading = doc.createElement("strong");
  heading.textContent = bannerSeverity === "ERROR" ? "Fehler:" : "Hinweise:";
  container.appendChild(heading);
  const list = doc.createElement("ul");
  for (const record of normalizedItems) {
    const li = doc.createElement("li");
    const seats = resolveAffectedSeats(record.item, entries);
    const firstSeat = seats[0];
    if (firstSeat && rowsBySeat.has(firstSeat)) {
      const button = doc.createElement("button");
      button.type = "button";
      button.className = "load-rule-feedback-link";
      button.textContent = `${SEVERITY_ICONS[record.severity]} ${record.item.message}`;
      button.title = `${SEVERITY_LABELS[record.severity]}: ${record.item.message}`;
      button.addEventListener("click", () => {
        const row = rowsBySeat.get(firstSeat);
        row.scrollIntoView({ behavior: "smooth", block: "center" });
        row.classList.add("load-rule-navigation-highlight");
        row.querySelector(".person-input")?.focus({ preventScroll: true });
        window.setTimeout(
          () => row.classList.remove("load-rule-navigation-highlight"),
          highlightDurationMs
        );
      });
      li.appendChild(button);
    } else {
      li.textContent = `${SEVERITY_ICONS[record.severity]} ${record.item.message}`;
    }
    list.appendChild(li);
  }
  container.appendChild(list);
  return { bySeat, rowsBySeat };
}
