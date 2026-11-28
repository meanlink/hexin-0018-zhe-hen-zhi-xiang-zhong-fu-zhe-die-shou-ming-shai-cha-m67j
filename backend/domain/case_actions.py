"""Disposition policy combines paired recheck evidence and reviewer identity."""
from core.errors import DomainError
from domain import box_ledger, quarantine_store, recheck, repair_book


def locked_case(conn, case_id):
    record = quarantine_store.get(conn, case_id)
    box = box_ledger.box(conn, record["box_id"], lock=True)
    case = quarantine_store.get(conn, case_id)
    if case["closed_at"] is not None:
        raise DomainError(409, "quarantine case already closed")
    return box, case


def move_to_rack(conn, case_id):
    _, case = locked_case(conn, case_id)
    return quarantine_store.place_on_rack(conn, case)


def repair(conn, case_id, changes, username):
    box, case = locked_case(conn, case_id)
    return repair_book.begin(conn, box, case, changes, username)


def pair(conn, case):
    return recheck.pair_readings(conn, case)


def close(conn, case_id, disposition, note, username):
    box, case = locked_case(conn, case_id)
    if disposition == "released":
        box_ledger.require(box, "pending_release")
        readings = pair(conn, case)
        recheck.reviewer_may_act(box, readings, username)
        passed = next((row for row in readings if row["verdict"] == "clear"), None)
        if passed is None:
            raise DomainError(409, "release requires at least one clear recheck reading")
        conn.execute(
            """
            UPDATE quarantine_cases SET review_decision = 'released',
                reviewed_by = %s, reviewed_at = now(), review_note = %s,
                recheck_review_required = false WHERE id = %s
            """,
            (username, note, case["id"]),
        )
    else:
        box_ledger.require(box, "isolated", "pending_release")
    row = quarantine_store.finish(conn, case["id"], disposition, note, username)
    box_ledger.change(conn, box["id"], "eligible" if disposition == "released" else "retired")
    return row


def return_to_isolation(conn, case_id, note, username):
    """Reviewer rejects a mixed recheck pair and sends the box back to the rack."""
    box, case = locked_case(conn, case_id)
    if not case["recheck_review_required"]:
        raise DomainError(409, "only a mixed recheck pair waits for this decision")
    readings = pair(conn, case)
    recheck.reviewer_may_act(box, readings, username)
    conn.execute(
        """
        UPDATE quarantine_cases SET recheck_review_required = false,
            review_decision = 'returned_to_isolation', reviewed_by = %s,
            reviewed_at = now(), review_note = %s WHERE id = %s
        """,
        (username, note, case["id"]),
    )
    box_ledger.change(conn, box["id"], "isolated")
    return {"case_id": case["id"], "box_id": box["id"], "box_status": "isolated"}
