from psycopg.types.json import Jsonb


SUMMARY = "id, name, run_id, version, created_at, updated_at"


def insert(conn, tray_id, name, run_id, state, actor_id):
    created = conn.execute(
        f"""INSERT INTO trays(id,name,run_id,state,created_by)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT(name) DO NOTHING RETURNING {SUMMARY}""",
        (tray_id, name, run_id, Jsonb(state), actor_id),
    ).fetchone()
    if created:
        return created, True
    return conn.execute(f"SELECT {SUMMARY} FROM trays WHERE name=%s", (name,)).fetchone(), False


def retrieve(conn, tray_id, lock=False):
    statement = "SELECT * FROM trays WHERE id=%s" + (" FOR UPDATE" if lock else "")
    return conn.execute(statement, (tray_id,)).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM trays ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def save(conn, tray_id, expected_version, state):
    return conn.execute(
        "UPDATE trays SET state=%s, version=version+1, updated_at=now() "
        "WHERE id=%s AND version=%s RETURNING version, updated_at",
        (Jsonb(state), tray_id, expected_version),
    ).fetchone()


def receipt(conn, tray_id, receipt):
    row = conn.execute(
        "SELECT action, request, result FROM tray_receipts WHERE tray_id=%s AND receipt=%s",
        (tray_id, receipt),
    ).fetchone()
    if row is None:
        return None
    return {"tray_id": tray_id, "receipt": receipt, **row}


def record_receipt(conn, tray_id, receipt, action, request, result):
    conn.execute(
        "INSERT INTO tray_receipts(tray_id,receipt,action,request,result) VALUES (%s,%s,%s,%s,%s)",
        (tray_id, receipt, action, Jsonb(request), Jsonb(result)),
    )
