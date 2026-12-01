(async () => {
  const readyDeadline = Date.now() + 10000;
  while (!window.__loadReference && Date.now() < readyDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  if (!window.__loadReference) throw new Error("load_editor did not finish loading its block module");
  window.alert = () => {};
  const t = window.__loadReference;
  const results = {};
  const person = (extra = {}) => ({
    id: 1, is_teacher: false, is_student: false, is_aff_teacher: false,
    is_aff_student: false, is_tandem_guest: false, is_tandemmaster: false,
    is_video: false, is_member: false, is_partner_verein: false,
    teacher_license_valid: true, liability_waiver_valid: true, ...extra
  });
  const entries = [
    { seat: 1, personId: "1", status: "G-TD-Video" },
    { seat: 2, personId: "2", status: "TD" },
    { seat: 3, personId: "2", status: "Video" }
  ];
  results.tandem = t.computeTandemBlocks(entries);

  const instruction = [
    { seat: 1, personId: "1", status: "Schüler" },
    { seat: 2, personId: "2", status: "Lehrer" },
    { seat: 3, personId: "3", status: "Lehrer" },
    { seat: 4, personId: "4", status: "Lehrer" },
    { seat: 9, personId: "9", status: "Lehrer" },
    { seat: 10, personId: "10", status: "Schüler" }
  ];
  results.instruction = t.computeInstructionBlocks(instruction, new Set()).blocks;

  // AFF-Personenregeln (Parität zu load_rules.assign_aff_blocks)
  const affSharedTeacher = [
    { seat: 1, personId: "1", status: "SCHUELER-AFF-1" },
    { seat: 2, personId: "9", status: "AFF-LEHRER" },
    { seat: 3, personId: "2", status: "SCHUELER-AFF-1" },
    { seat: 4, personId: "9", status: "AFF-LEHRER" }
  ];
  results.affSharedTeacher = t.computeInstructionBlocks(affSharedTeacher, new Set()).blocks;
  const aff2SamePerson = [
    { seat: 1, personId: "1", status: "Schueler-AFF-2" },
    { seat: 2, personId: "9", status: "AFF-LEHRER" },
    { seat: 3, personId: "9", status: "AFF-LEHRER" }
  ];
  results.aff2SamePerson = t.computeInstructionBlocks(aff2SamePerson, new Set()).blocks;

  const statuses = ["Lehrer", "Schüler"].map(code => ({ code, label: code }));
  const both = person({ is_teacher: true, is_student: true });
  results.bothRoles = t.allowedStatusesForPerson(both, statuses);
  window.fetch = async (url) => {
    results.bothRolesStatusUrl = url;
    return { ok: true, json: async () => statuses };
  };
  await t.loadSeatStatusList(1, "123", both);
  const missingLicense = person({ is_teacher: true, teacher_license_valid: undefined });
  results.licenseMissing = {
    dropdown: t.allowedStatusesForPerson(missingLicense, statuses),
    paste: t.personAllowedForStatus(missingLicense, "Lehrer")
  };
  results.licenseExpired = t.allowedStatusesForPerson(
    person({ is_teacher: true, teacher_license_valid: false }), statuses
  );
  results.waiverMissing = t.personAllowedForStatus(
    person({ liability_waiver_valid: false }), "Gast"
  );
  results.deleted = t.allowedStatusesForPerson(person({ deleted_at: "2026-01-01" }), statuses);
  results.aff = [
    t.isAffStudentStatus("SCHUELER-AFF-1"),
    t.isAffStudentStatus("Schueler_AFF_1")
  ];

  document.body.insertAdjacentHTML("beforeend", `
    <select name="aircraft_id"><option selected>Cessna (2 Sitze)</option></select>
    <input id="extra_seats_ui">
    <select id="load_height_m"><option value="3000">3000</option><option value="4000">4000</option></select>
    <table><tbody>
      <tr class="seat-row" data-seat="1">
        <input id="seat_1_person" value="1">
        <select id="seat_1_status_code" class="status-select"><option value="Lehrer" selected>Lehrer</option></select>
        <select id="seat_1_height_m" class="seat-height"><option value="3000">3000</option><option value="4000" selected>4000</option></select>
      </tr>
      <tr class="seat-row" data-seat="2">
        <input id="seat_2_person" value="2">
        <select id="seat_2_status_code" class="status-select"><option value="" selected></option></select>
      </tr>
    </tbody></table>
  `);
  results.fillerIntermediate = t.isAuffuellerAllowedForSeat(2);
  results.capacity = t.getBaseSeatCount();
  t.setExtraSeatsUiCount(9);
  results.extraSeats = t.getExtraSeatsUiCount();
  t.setLoadHeightValue(3000);
  results.seatHeight = document.querySelector("#seat_1_height_m").value;

  const select = document.createElement("select");
  select.innerHTML = '<option value="Alter-Status" selected>Alter-Status</option>';
  t.populateStatusSelect(select, [], []);
  results.legacyStatus = select.value;
  const legacyTd = document.createElement("select");
  legacyTd.innerHTML = '<option value="TD-Vereins-Schirm" selected>TD-Vereins-Schirm</option>';
  t.populateStatusSelect(legacyTd, null, [{ code: "TD-Vereins-Schirm", label: "TD-Vereins-Schirm" }]);
  results.legacyTd = legacyTd.value;
  t.setPayloadState(95, 50);
  results.payloadWarnings = t.computeWarnings([]);
  results.tandemWarnings = t.computeWarnings(entries);
  document.querySelector("#seat_2_person").value = "1";
  results.duplicateWarnings = t.computeWarnings([]);
  const rows = document.querySelector("tbody");
  for (let seat = 3; seat <= 6; seat++) {
    rows.insertAdjacentHTML("beforeend", `<tr class="seat-row" data-seat="${seat}"></tr>`);
  }
  document.querySelector('select[name="aircraft_id"] option').textContent = "Cessna";
  results.capacityFallback = t.getBaseSeatCount();

  const definitions = [
    [21, "G-TD"], [22, "Lehrer"], [23, "Verein"], [24, "TD"],
    [25, "Schüler"], [26, "Mitflieger"], [27, "G-TD-Video"],
    [28, "Video"], [29, "TD"], [30, "Lehrer"], [31, "Schüler"]
  ];
  const blockEntries = definitions.map(([seat, status]) => {
    const row = document.createElement("tr");
    row.className = "seat-row";
    row.dataset.seat = String(seat);
    rows.appendChild(row);
    return { seat, personId: String(seat), status, row };
  });
  const colorClasses = (row) => Array.from(row.classList)
    .filter((name) => /^(tandem|instruction)-seat-\d+$/.test(name));
  t.applySeatBlockHighlights([blockEntries[4]]);
  results.singleStudentColor = colorClasses(blockEntries[4].row);
  results.interruptedTandem = t.computeTandemBlocks(blockEntries);
  const tandemSeats = new Set(results.interruptedTandem.flat());
  results.interruptedInstruction = t.computeInstructionBlocks(blockEntries, tandemSeats).blocks;
  t.applySeatBlockHighlights(blockEntries);
  results.interruptedColors = Object.fromEntries(
    blockEntries.map(({ seat, row }) => [seat, colorClasses(row)])
  );

  const viewScope = document.createElement("div");
  viewScope.dataset.blockScope = "load";
  const viewEntries = [
    [1, "1", "SCHUELER-AFF-1"],
    [2, "9", "AFF-LEHRER"],
    [3, "2", "SCHUELER-AFF-1"],
    [4, "9", "AFF-LEHRER"]
  ].map(([seat, personId, status]) => {
    const el = document.createElement("div");
    el.dataset.blockEntry = "1";
    el.dataset.seat = seat;
    el.dataset.personId = personId;
    el.dataset.status = status;
    viewScope.appendChild(el);
    return { seat, el };
  });
  document.body.appendChild(viewScope);
  const viewScript = document.createElement("script");
  viewScript.src = "load_blocks_view.js";
  document.body.appendChild(viewScript);
  const viewDeadline = Date.now() + 10000;
  while (!viewEntries[0].el.classList.contains("instruction-seat-1") && Date.now() < viewDeadline) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  results.viewSharedAffColors = Object.fromEntries(
    viewEntries.map(({ seat, el }) => [seat, colorClasses(el)])
  );

  const feedbackHost = document.createElement("div");
  feedbackHost.innerHTML = `
    <div id="feedback-banner" class="alert alert-warning d-none"></div>
    <table><tbody>
      ${[1, 2, 3, 4].map((seat) => `
        <tr class="seat-row" data-seat="${seat}">
          <td></td><td><input class="person-input"><div class="seat-validity-hints"></div></td>
        </tr>
      `).join("")}
    </tbody></table>
  `;
  document.body.appendChild(feedbackHost);
  const feedbackRows = Array.from(feedbackHost.querySelectorAll(".seat-row"));
  feedbackRows.forEach((row) => {
    const seat = Number(row.dataset.seat);
    row.scrollIntoView = () => { results.scrolledSeat = seat; };
    row.querySelector(".person-input").focus = () => { results.focusedSeat = seat; };
  });
  const feedbackEntries = [
    { seat: 1, personId: "101" },
    { seat: 2, personId: "102" },
    { seat: 3, personId: "103" },
    { seat: 4, personId: "104" }
  ];
  const errorFeedback = {
    severity: "ERROR", message: "Tandemzuordnung fehlerhaft.",
    seat_numbers: [1], person_ids: [102], block_ids: ["tandem:1-2"]
  };
  const feedbackItems = [
    errorFeedback,
    {
      severity: "WARNING", message: "Person mehrfach manifestiert.",
      seat_numbers: [1], person_ids: [101]
    },
    {
      severity: "WARNING", message: "Doppelmanifestierung zulässig.",
      seat_numbers: [3], person_ids: [103]
    },
    {
      severity: "INFO", message: "Nur zur Information.",
      seat_numbers: [4], person_ids: [104]
    }
  ];
  const feedbackBanner = feedbackHost.querySelector("#feedback-banner");
  const feedbackResult = t.renderLoadValidationFeedback({
    document,
    container: feedbackBanner,
    items: feedbackItems,
    entries: feedbackEntries
  });
  results.feedbackSeatMap = t.resolveAffectedSeats(errorFeedback, feedbackEntries);
  results.errorPlusWarningPriority = {
    error: feedbackRows[0].classList.contains("load-rule-error"),
    warning: feedbackRows[0].classList.contains("load-rule-warning"),
    tooltip: feedbackRows[0].querySelector(".load-rule-indicator").title
  };
  results.personIdTarget = feedbackRows[1].classList.contains("load-rule-error");
  results.duplicateWarning = feedbackRows[2].classList.contains("load-rule-warning");
  results.duplicateWarningIcon = feedbackRows[2].querySelector(".load-rule-indicator").textContent;
  results.information = feedbackRows[3].classList.contains("load-rule-info");
  results.blockIds = feedbackRows[0].dataset.loadRuleBlockIds;
  results.bannerFirstSeverity = feedbackBanner.classList.contains("alert-danger");
  feedbackBanner.querySelector("li button").click();
  results.navigationHighlight = feedbackRows[0].classList.contains("load-rule-navigation-highlight");
  await new Promise(resolve => setTimeout(resolve, 2050));
  results.navigationHighlightCleared = !feedbackRows[0].classList.contains("load-rule-navigation-highlight");
  results.feedbackBySeat = Array.from(feedbackResult.bySeat.keys());

  document.querySelector("#result").textContent = JSON.stringify(results);
})();
