"use strict";

let STATUS_GROUPS = null;

export function configureStatusGroups(groups) {
  STATUS_GROUPS = groups;
}

export function configureStatusGroupsFromDocument() {
  const cfg = document.getElementById("status-registry-config");
  if (!cfg) throw new Error("Statusregistry-Konfiguration fehlt");
  configureStatusGroups(JSON.parse(cfg.getAttribute("data-status-groups")));
}

function group(name) {
  if (!STATUS_GROUPS) throw new Error("Statusgruppen wurden nicht konfiguriert");
  return STATUS_GROUPS[name] || [];
}

function safeStr(value) {
  return String(value ?? "").trim();
}

function isAffTeacherStatus(code) {
  return group("aff_teacher").includes(safeStr(code));
}

function isAffStudentStatus(code) {
  return group("aff_student").includes(safeStr(code));
}

function isVideoStatus(code) {
  return group("video").includes(safeStr(code));
}

export function computeTandemBlocks(entries) {
  entries = entries.filter((entry) => !entry.isSpecialStatus);
  const guestsVideo = entries.filter((e) => e.status === "G-TD-Video").sort((a, b) => a.seat - b.seat);
  const guests = entries.filter((e) => e.status === "G-TD").sort((a, b) => a.seat - b.seat);
  const tds = entries.filter((e) => group("tandem_pilot").includes(e.status)).sort((a, b) => a.seat - b.seat);
  const vids = entries.filter((e) => isVideoStatus(e.status)).sort((a, b) => a.seat - b.seat);
  const allGuests = [...guestsVideo, ...guests];
  const memo = new Map();
  function assign(index, usedTds, usedVids) {
    if (index === allGuests.length) return [];
    const key = `${index}:${[...usedTds].sort((a, b) => a - b)}:${[...usedVids].sort((a, b) => a - b)}`;
    if (memo.has(key)) return memo.get(key);
    const guest = allGuests[index];
    const byDistance = (a, b) => Math.abs(a.seat - guest.seat) - Math.abs(b.seat - guest.seat) || a.seat - b.seat;
    const availableTds = tds.filter((e) => !usedTds.has(e.seat) && String(e.personId) !== String(guest.personId)).sort(byDistance);
    let best = [];
    for (const td of availableTds) {
      const availableVids = guest.status === "G-TD-Video"
        ? vids.filter((e) => !usedVids.has(e.seat) && String(e.personId) !== String(guest.personId) && String(e.personId) !== String(td.personId)).sort(byDistance)
        : [null];
      for (const vid of availableVids) {
        const nextTds = new Set(usedTds);
        const nextVids = new Set(usedVids);
        nextTds.add(td.seat);
        if (vid) nextVids.add(vid.seat);
        const block = vid ? [guest.seat, td.seat, vid.seat] : [guest.seat, td.seat];
        const result = [block, ...assign(index + 1, nextTds, nextVids)];
        if (result.length > best.length) best = result;
        if (best.length === allGuests.length - index) {
          memo.set(key, best);
          return best;
        }
      }
    }
    const skipped = assign(index + 1, usedTds, usedVids);
    if (skipped.length > best.length) best = skipped;
    memo.set(key, best);
    return best;
  }
  return assign(0, new Set(), new Set());
}

export function computeInstructionBlocks(entries, tandemSeats) {
  entries = entries.filter((entry) => !entry.isSpecialStatus);
  const teachers = entries
    .filter((e) => safeStr(e.status) === "Lehrer" && !tandemSeats.has(e.seat))
    .sort((a, b) => a.seat - b.seat);
  const students = entries
    .filter((e) => group("instruction_student").includes(safeStr(e.status)) && !tandemSeats.has(e.seat))
    .sort((a, b) => a.seat - b.seat);

  const blocks = [];
  const affStudents = entries
    .filter((e) => isAffStudentStatus(e.status) && !tandemSeats.has(e.seat))
    .sort((a, b) => a.seat - b.seat);
  let affTeachers = entries
    .filter((e) => isAffTeacherStatus(e.status) && !tandemSeats.has(e.seat));
  const affTeacherOwner = Object.create(null);
  for (const student of affStudents) {
    const level = group("aff_student_2").includes(safeStr(student.status)) ? 2 : 1;
    const candidates = affTeachers.slice()
      .sort((a, b) => Math.abs(a.seat - student.seat) - Math.abs(b.seat - student.seat) || a.seat - b.seat);
    const selected = [];
    const selectedPersons = new Set();
    for (const teacher of candidates) {
      if (selected.length >= level) break;
      const pid = String(teacher.personId);
      if (affTeacherOwner[pid] !== undefined) continue;
      if (selectedPersons.has(pid)) continue;
      selected.push(teacher);
      selectedPersons.add(pid);
    }
    if (selected.length) {
      blocks.push([student.seat, ...selected.map((e) => e.seat)]);
      const selectedSeats = new Set(selected.map((e) => e.seat));
      affTeachers = affTeachers.filter((e) => !selectedSeats.has(e.seat));
      for (const teacher of selected) {
        affTeacherOwner[String(teacher.personId)] = student.seat;
      }
    }
  }
  const studentSeats = [...students, ...affStudents].map((s) => s.seat);
  if (!teachers.length || !students.length) {
    return { blocks, studentSeats };
  }

  const studentPrimary = new Map();
  const studentToTeachers = new Map();
  const teacherToStudents = new Map();
  teachers.forEach((t) => teacherToStudents.set(t.seat, []));
  students.forEach((s) => studentToTeachers.set(s.seat, []));

  for (const s of students) {
    let bestT = null;
    let bestD = null;
    for (const t of teachers) {
      if (String(t.personId) === String(s.personId)) continue;
      const d = Math.abs(s.seat - t.seat);
      if (bestT === null || d < bestD || (d === bestD && t.seat < bestT.seat)) {
        bestT = t;
        bestD = d;
      }
    }
    if (bestT) {
      studentPrimary.set(s.seat, bestT.seat);
      studentToTeachers.set(s.seat, [bestT.seat]);
      teacherToStudents.get(bestT.seat).push(s.seat);
    }
  }

  for (const t of teachers) {
    const assigned = teacherToStudents.get(t.seat) || [];
    if (assigned.length > 0) continue;

    let bestStudentSeat = null;
    let bestD = null;
    for (const s of students) {
      const oldT = studentPrimary.get(s.seat);
      if (oldT == null) continue;
      const oldList = teacherToStudents.get(oldT) || [];
      if (oldList.length <= 1) continue;
      const d = Math.abs(s.seat - t.seat);
      if (bestStudentSeat === null || d < bestD) {
        bestStudentSeat = s.seat;
        bestD = d;
      }
    }

    if (bestStudentSeat !== null) {
      const oldT = studentPrimary.get(bestStudentSeat);
      if (oldT != null) {
        teacherToStudents.set(oldT, (teacherToStudents.get(oldT) || []).filter((x) => x !== bestStudentSeat));
      }
      studentPrimary.set(bestStudentSeat, t.seat);
      studentToTeachers.set(bestStudentSeat, [t.seat]);
      teacherToStudents.get(t.seat).push(bestStudentSeat);
      continue;
    }

    let secondarySeat = null;
    let secondaryD = null;
    for (const s of students) {
      if (String(t.personId) === String(s.personId)) continue;
      const assignedTeachers = studentToTeachers.get(s.seat) || [];
      if (assignedTeachers.includes(t.seat)) continue;
      if (assignedTeachers.length >= 2) continue;
      const d = Math.abs(s.seat - t.seat);
      if (secondarySeat === null || d < secondaryD) {
        secondarySeat = s.seat;
        secondaryD = d;
      }
    }
    if (secondarySeat !== null) {
      const assignedTeachers = studentToTeachers.get(secondarySeat) || [];
      studentToTeachers.set(secondarySeat, [...assignedTeachers, t.seat]);
      teacherToStudents.get(t.seat).push(secondarySeat);
    }
  }

  for (const t of teachers) {
    const sts = Array.from(new Set((teacherToStudents.get(t.seat) || []).slice().sort((a, b) => a - b)));
    if (!sts.length) continue;
    blocks.push([t.seat, ...sts]);
  }

  return { blocks, studentSeats };
}
