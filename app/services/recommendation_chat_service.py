"""One saved course-suggestion conversation per account and term, with optimistic versioning.

Saves are not audited: the page saves after every step, and the content is private.
"""

from sqlalchemy import text

from app.auth import repository
from app.auth.security import AuthFailure

KEY = "account_id=:account AND academic_year_start=:academic_year_start AND semester=:semester"


def _key(principal, academic_year_start, semester):
    return {"account": principal["account_id"], "academic_year_start": academic_year_start,
            "semester": semester}


def load_chat(principal, academic_year_start, semester):
    with repository.engine().begin() as conn:
        actor = repository.current(conn, principal["session_id"])
        row = conn.execute(text(f"SELECT program_id, state, version, updated_at "
                                f"FROM recommendation_chats WHERE {KEY}"),
                           _key(actor, academic_year_start, semester)).mappings().one_or_none()
    return row and {**row, "updated_at": row["updated_at"].isoformat()}


def save_chat(principal, academic_year_start, semester, program_id, state, expected_version):
    """`state` is JSON text. `expected_version` None means there must be no conversation yet."""
    with repository.engine().begin() as conn:
        # The account lock puts two saves of one account in line, a first save included.
        actor = repository.current(conn, principal["session_id"], lock=True)
        params = {**_key(actor, academic_year_start, semester), "program": program_id, "state": state}
        version = conn.execute(text(f"SELECT version FROM recommendation_chats WHERE {KEY} FOR UPDATE"),
                               params).scalar_one_or_none()
        if version != expected_version:
            raise AuthFailure("recommendation_chat_conflict", 409)
        if version is None:
            statement = """INSERT INTO recommendation_chats
                (account_id, academic_year_start, semester, program_id, state)
                VALUES (:account, :academic_year_start, :semester, :program, CAST(:state AS jsonb))
                RETURNING version, updated_at"""
        else:
            statement = f"""UPDATE recommendation_chats SET program_id=:program,
                state=CAST(:state AS jsonb), version=version+1, updated_at=now()
                WHERE {KEY} RETURNING version, updated_at"""
        row = conn.execute(text(statement), params).mappings().one()
    return {"version": row["version"], "updated_at": row["updated_at"].isoformat()}


def delete_chat(principal, academic_year_start, semester):
    with repository.engine().begin() as conn:
        actor = repository.current(conn, principal["session_id"], lock=True)
        conn.execute(text(f"DELETE FROM recommendation_chats WHERE {KEY}"),
                     _key(actor, academic_year_start, semester))
