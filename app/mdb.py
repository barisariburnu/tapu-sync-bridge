from __future__ import annotations

import csv
import io
import subprocess
from dataclasses import dataclass
from typing import Iterator


@dataclass
class MdbColumn:
    name: str
    pg_type: str


@dataclass
class MdbTable:
    name: str
    columns: list[MdbColumn]


TYPE_MAP = {
    "INTEGER": "bigint",
    "LONGINT": "bigint",
    "DOUBLE": "double precision",
    "FLOAT": "double precision",
    "NUMERIC": "numeric",
    "TEXT": "text",
    "VARCHAR": "text",
    "CHAR": "text",
    "DATETIME": "timestamp",
    "BOOLEAN": "boolean",
    "BYTE": "smallint",
    "MONEY": "numeric(18,2)",
    "MEMO": "text",
    "OLE": "bytea",
}


def _run(args: list[str]) -> str:
    cp = subprocess.run(args, check=True, capture_output=True, text=True)
    return cp.stdout


def list_tables(mdb_path: str) -> list[str]:
    out = _run(["mdb-tables", "-1", mdb_path])
    return [x.strip() for x in out.splitlines() if x.strip()]


def get_table_schema(mdb_path: str, table: str) -> MdbTable:
    ddl = _run(["mdb-schema", mdb_path, "postgres", "-T", table])
    cols: list[MdbColumn] = []
    inside = False
    for line in ddl.splitlines():
        s = line.strip().rstrip(",")
        if not s:
            continue
        if s.upper().startswith("CREATE TABLE"):
            inside = True
            continue
        if inside and s.startswith(")"):
            break
        if inside:
            parts = s.split()
            if len(parts) >= 2:
                cname = parts[0].strip('"')
                ctype = TYPE_MAP.get(parts[1].upper(), "text")
                cols.append(MdbColumn(name=cname, pg_type=ctype))
    return MdbTable(name=table, columns=cols)


def iter_rows(mdb_path: str, table: str, chunk_size: int = 5000) -> Iterator[list[dict[str, str]]]:
    proc = subprocess.Popen(
        ["mdb-export", "-D", "%Y-%m-%d %H:%M:%S", "-q", '"', mdb_path, table],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    if proc.stdout is None:
        raise RuntimeError("mdb-export stdout açılamadı")

    reader = csv.DictReader(proc.stdout)
    chunk: list[dict[str, str]] = []

    try:
        for row in reader:
            chunk.append(dict(row))
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk
    finally:
        proc.stdout.close()
        code = proc.wait()
        if code != 0:
            err = ""
            if proc.stderr:
                err = proc.stderr.read()
            raise RuntimeError(f"mdb-export hata verdi: {err.strip()}")
        if proc.stderr:
            proc.stderr.close()