from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from psycopg import Connection, connect

from app.config import settings


@contextmanager
def target_conn() -> Iterator[Connection]:
    conn = connect(settings.target_pg_dsn, autocommit=False)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def source_conn() -> Iterator[Connection]:
    conn = connect(settings.source_pg_dsn, autocommit=False)
    try:
        yield conn
    finally:
        conn.close()


def qident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qname(schema: str, table: str) -> str:
    return f"{qident(schema)}.{qident(table)}"


def table_columns(conn: Connection, schema: str, table: str) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            select column_name
            from information_schema.columns
            where table_schema = %s and table_name = %s
            order by ordinal_position
            """,
            (schema, table),
        )
        return [r[0] for r in cur.fetchall()]


def primary_key_columns(conn: Connection, schema: str, table: str) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            select kcu.column_name
            from information_schema.table_constraints tc
            join information_schema.key_column_usage kcu
              on tc.constraint_name = kcu.constraint_name
             and tc.table_schema = kcu.table_schema
            where tc.table_schema = %s
              and tc.table_name = %s
              and tc.constraint_type = 'PRIMARY KEY'
            order by kcu.ordinal_position
            """,
            (schema, table),
        )
        return [r[0] for r in cur.fetchall()]