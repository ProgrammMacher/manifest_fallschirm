from app.services.load_rules import (
    RuleSeat,
    assign_aff_blocks,
    assign_instruction_blocks,
    assign_tandem_blocks,
)
from app.services.block_color_palette import BLOCK_COLOR_PALETTES


def build_tandem_blocks(load):
    """
    Liefert Block-/Single-Struktur für UI (Liste/Editor/Detail).

    Blocktypen:
    - video3: G-TD-Video + r(TD/TD-Vereins-Schirm) + Video
    - tandem2: G-TD + (TD/TD-Vereins-Schirm)
    - instruction: Lehrer + 1..n Schüler (Sitznähe), Schüler ggf. mit 2 Lehrern (Warnung)

    Rückgabeformat:
    [
      {
        "type": "block",
        "block_type": "video3|tandem2|instruction",
        "block_id": int,
        "color_index": int,
        "css_class": str,
        "entries": [LoadEntry, ...],
        "entry_ids": [int, ...],
        "warnings": [str, ...]
      },
      { "type":"single", "entry": LoadEntry, "entry_id": int }
    ]
    """

    def seat_key(e):
        return (e.seat if e.seat is not None else 10_000_000)

    entries = sorted(list(load.entries), key=seat_key)

    used_ids = set()
    result = []
    next_block_id = 1

    def is_free(e):
        return e is not None and e.id not in used_ids

    def mark_used(block_entries):
        for x in block_entries:
            used_ids.add(x.id)

    tandem_entries = [e for e in entries if e.person_id is not None and e.seat is not None]
    rule_entries = [
        RuleSeat(
            int(entry.seat),
            int(entry.person_id),
            entry.status_code or "",
            is_special_status=getattr(entry, "pricing_special_status_id", None) is not None,
        )
        for entry in tandem_entries
    ]
    by_rule_identity = {id(rule): entry for rule, entry in zip(rule_entries, tandem_entries)}
    tandem_blocks = assign_tandem_blocks(rule_entries, complete=False)
    if tandem_blocks is None:
        raise RuntimeError("Die Tandemzuordnung konnte nicht berechnet werden.")
    for block in tandem_blocks:
        block_entries = sorted((by_rule_identity[id(rule)] for rule in block), key=seat_key)
        mark_used(block_entries)
        color_index = (
            (next_block_id - 1) % BLOCK_COLOR_PALETTES["tandem"]["assignment_count"]
        ) + 1
        result.append({
            "type": "block",
            "block_type": "video3" if len(block) == 3 else "tandem2",
            "block_id": next_block_id,
            "color_index": color_index,
            "css_class": f"tandem-seat tandem-seat-{color_index}",
            "entries": block_entries,
            "entry_ids": [x.id for x in block_entries],
            "warnings": [],
        })
        next_block_id += 1

    instruction_block_index = 1
    aff_blocks = assign_aff_blocks(rule_entries)
    if aff_blocks is None:
        raise RuntimeError("Die AFF-Zuordnung konnte nicht berechnet werden.")
    for block in aff_blocks:
        block_entries = sorted((by_rule_identity[id(rule)] for rule in block), key=seat_key)
        mark_used(block_entries)
        color_index = (
            (instruction_block_index - 1)
            % BLOCK_COLOR_PALETTES["instruction"]["assignment_count"]
        ) + 1
        result.append({
            "type": "block",
            "block_type": "instruction",
            "block_id": next_block_id,
            "color_index": color_index,
            "css_class": f"instruction-seat instruction-seat-{color_index}",
            "entries": block_entries,
            "entry_ids": [x.id for x in block_entries],
            "warnings": [],
        })
        next_block_id += 1
        instruction_block_index += 1

    available_entries = [entry for entry in entries if is_free(entry)]
    instruction_rule_entries = [
        RuleSeat(
            seat=int(entry.seat) if entry.seat is not None else 0,
            person_id=entry.person_id,
            status=entry.status_code or "",
            is_special_status=getattr(entry, "pricing_special_status_id", None) is not None,
        )
        for entry in available_entries
    ]
    by_instruction_identity = {
        id(rule): entry
        for rule, entry in zip(instruction_rule_entries, available_entries)
    }
    instruction_assignment = assign_instruction_blocks(instruction_rule_entries)
    secondary_student_ids = {
        id(student) for student in instruction_assignment.secondary_students
    }
    for block in instruction_assignment.blocks:
        block_entries = sorted(
            (by_instruction_identity[id(rule)] for rule in block),
            key=seat_key,
        )
        mark_used(block_entries)

        color_index = (
            (instruction_block_index - 1)
            % BLOCK_COLOR_PALETTES["instruction"]["assignment_count"]
        ) + 1
        warnings = []
        if any(id(student) in secondary_student_ids for student in block[1:]):
            warnings.append("Achtung, zwei Lehrer für einen Schüler!")

        result.append({
            "type": "block",
            "block_type": "instruction",
            "block_id": next_block_id,
            "color_index": color_index,
            "css_class": f"instruction-seat instruction-seat-{color_index}",
            "entries": block_entries,
            "entry_ids": [x.id for x in block_entries],
            "warnings": warnings,
        })
        next_block_id += 1
        instruction_block_index += 1

    # -------------------------------
    # 4) Singles
    # -------------------------------
    for e in entries:
        if e.id in used_ids:
            continue
        used_ids.add(e.id)
        result.append({"type": "single", "entry": e, "entry_id": e.id})

    return result