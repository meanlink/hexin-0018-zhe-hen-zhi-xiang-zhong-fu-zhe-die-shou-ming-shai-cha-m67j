"""Paired post-repair rechecks: two operators, one fold, two verdicts."""
from core.errors import DomainError
from domain import box_ledger, station_limits


def pair_readings(conn, case):
    """Both readings of the fold the current repair round is measured at."""
    cycle = case["recheck_cycle"]
    if cycle is None:
        return []
    return conn.execute(
        """
        SELECT * FROM fold_readings
        WHERE box_id = %s AND case_id = %s AND cycle_no = %s
        ORDER BY pair_slot, id
        """,
        (case["box_id"], case["id"], cycle),
    ).fetchall()


def complete(pair):
    return len(pair) == 2 and all(row["verdict"] is not None for row in pair)


def measured_exceeded(format_code, reading):
    return bool(station_limits.measure_flags(format_code, reading))


def outlier(reading):
    return "shape_outlier" in reading["flags"]


def settle(conn, box, case, pair):
    """Decide a box once both readings of the same fold have been graded.

    Returns the resulting box status and whether a reviewer must explicitly
    inspect the pair. Any measured limit breach, or a fold both models call
    outlying, sends the box back to isolation. A pair with one good and one
    anomalous model verdict waits for the reviewer (review required). Two
    passing readings wait for a plain sign-off.
    """
    breached = any(measured_exceeded(box["format"], row) for row in pair)
    both_outlying = all(outlier(row) for row in pair)
    if breached or both_outlying:
        box_ledger.change(conn, box["id"], "isolated")
        _review(conn, case["id"], False)
        return "isolated", False
    both_clear = all(row["verdict"] == "clear" for row in pair)
    box_ledger.change(conn, box["id"], "pending_release")
    _review(conn, case["id"], not both_clear)
    return "pending_release", not both_clear


def _review(conn, case_id, required):
    conn.execute(
        "UPDATE quarantine_cases SET recheck_review_required = %s WHERE id = %s",
        (required, case_id),
    )


def reviewer_may_act(box, pair, username):
    if len(pair) != 2:
        raise DomainError(409, "both recheck readings must be registered before a decision")
    if any(row["verdict"] is None for row in pair):
        raise DomainError(409, "both recheck readings must be graded before a decision")
    if any(row["recorded_by"] == username for row in pair):
        raise DomainError(409, "a second staff member must review the recheck readings")
    box_ledger.require(box, "pending_release")
