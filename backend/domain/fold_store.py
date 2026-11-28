"""Fold readings key each observation to a physical box and monotone counter."""
from core.errors import DomainError


def readings(conn, box_id, limit=100):
    return conn.execute(
        """
        SELECT * FROM fold_readings WHERE box_id = %s ORDER BY cycle_no DESC, id DESC LIMIT %s
        """,
        (box_id, limit),
    ).fetchall()


def get(conn, reading_id):
    row = conn.execute("SELECT * FROM fold_readings WHERE id = %s", (reading_id,)).fetchone()
    if row is None:
        raise DomainError(404, "fold reading does not exist")
    return row


def peers(conn, box_id, cycle_no):
    """Readings already recorded for one physical fold, in submission order."""
    return conn.execute(
        """
        SELECT * FROM fold_readings WHERE box_id = %s AND cycle_no = %s ORDER BY id
        """,
        (box_id, cycle_no),
    ).fetchall()


def add(conn, box, case_id, submitted, username, baseline_codes=None, pair_slot=None):
    """Record one operator's reading of a fold.

    A recheck fold is measured twice on the same cycle; only the first reading
    (slot 1) advances the physical counter, the peer reading (slot 2) records
    the same cycle without advancing it again.
    """
    advancing = pair_slot != 2
    if advancing:
        if submitted["cycle_no"] <= box["fold_count"]:
            raise DomainError(409, "new bench reading must advance the physical fold count")
    elif submitted["cycle_no"] != box["fold_count"]:
        raise DomainError(409, "a second recheck reading must measure the same fold count")
    row = conn.execute(
        """
        INSERT INTO fold_readings(box_id, case_id, cycle_no, left_set_mm, right_set_mm,
            grip_drift_mm, closure_force_n, crease_crack_mm, bench, recorded_by, baseline_codes,
            pair_slot)
        VALUES (%(box_id)s, %(case_id)s, %(cycle_no)s, %(left_set_mm)s, %(right_set_mm)s,
            %(grip_drift_mm)s, %(closure_force_n)s, %(crease_crack_mm)s, %(bench)s, %(username)s,
            %(baseline_codes)s, %(pair_slot)s)
        RETURNING *
        """,
        {**submitted, "box_id": box["id"], "case_id": case_id, "username": username,
         "baseline_codes": baseline_codes, "pair_slot": pair_slot},
    ).fetchone()
    if advancing:
        conn.execute(
            "UPDATE loop_boxes SET fold_count = %s WHERE id = %s", (row["cycle_no"], box["id"])
        )
    return row


def bind_job(conn, reading_id, job_id):
    return conn.execute(
        "UPDATE fold_readings SET job_id = %s WHERE id = %s RETURNING *",
        (job_id, reading_id),
    ).fetchone()


def grade(conn, reading_id, score, flags, signature, rows):
    return conn.execute(
        """
        UPDATE fold_readings SET score = %s, flags = %s, baseline_digest = %s,
            baseline_rows = %s, verdict = %s WHERE id = %s RETURNING *
        """,
        (score, flags, signature, rows, "anomalous" if flags else "clear", reading_id),
    ).fetchone()


def clear_in_cycle(conn, box_id, cycle_no):
    """The passing reading of a cycle, for dispatch after a reviewed release."""
    return conn.execute(
        """
        SELECT * FROM fold_readings
        WHERE box_id = %s AND cycle_no = %s AND verdict = 'clear'
        ORDER BY id DESC LIMIT 1
        """,
        (box_id, cycle_no),
    ).fetchone()
