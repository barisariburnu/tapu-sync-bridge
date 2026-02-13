from __future__ import annotations

import os
import uuid
from dataclasses import dataclass

from psycopg import Connection

from app.config import settings
from app.db import primary_key_columns, qident, qname, source_conn, table_columns, target_conn
from app.mdb import MdbTable, get_table_schema, iter_rows, list_tables


@dataclass
class SyncStats:
    table: str
    inserted: int = 0
    updated: int = 0
    deactivated: int = 0


@dataclass
class _Col:
    name: str
    pg_type: str


def _emit(emit, event: str, **data) -> None:
    if emit:
        emit(event, data)


def _table_key_columns(conn: Connection, schema: str, table: str, columns: list[str]) -> list[str]:
    pks = primary_key_columns(conn, schema, table)
    if pks:
        return pks

    candidates = ["id", "ref", "zeminref"]
    lower_map = {c.lower(): c for c in columns}
    for c in candidates:
        if c in lower_map:
            return [lower_map[c]]

    return [columns[0]] if columns else []


def _ensure_postgis(conn: Connection) -> None:
    with conn.cursor() as cur:
        try:
            cur.execute("create extension if not exists postgis")
        except Exception:
            conn.rollback()


def ensure_target_table(conn: Connection, mdb_table: MdbTable, schema: str) -> None:
    table = mdb_table.name.lower()
    full = qname(schema, table)

    cols = [_Col(name=c.name.lower(), pg_type=c.pg_type) for c in mdb_table.columns]
    if "durum" not in [c.name for c in cols]:
        cols.append(_Col(name="durum", pg_type="smallint"))

    with conn.cursor() as cur:
        cur.execute(
            """
            select 1
            from information_schema.tables
            where table_schema = %s and table_name = %s
            """,
            (schema, table),
        )
        exists = cur.fetchone() is not None

        if not exists:
            parts = []
            for c in cols:
                default = " default 1 not null" if c.name == "durum" else ""
                parts.append(f"{qident(c.name)} {c.pg_type}{default}")
            cur.execute(f"create table {full} ({', '.join(parts)})")
        else:
            existing = set(table_columns(conn, schema, table))
            existing_lower = {x.lower() for x in existing}
            for c in cols:
                if c.name.lower() not in existing_lower:
                    default = " default 1 not null" if c.name == "durum" else ""
                    cur.execute(f"alter table {full} add column {qident(c.name)} {c.pg_type}{default}")

        if table.lower() == "zeminhisse":
            existing = set(table_columns(conn, schema, table))
            existing_lower = {x.lower() for x in existing}
            if "kadastroid" not in existing_lower:
                cur.execute(f"alter table {full} add column {qident('kadastroid')} bigint")
            if "geometry" not in existing_lower:
                cur.execute(f"alter table {full} add column {qident('geometry')} geometry(MultiPolygon, 2320)")


def _create_stage(conn: Connection, schema: str, table: str, cols: list[str]) -> str:
    stage = f"_stg_{table.lower()}_{uuid.uuid4().hex[:8]}"
    full_stage = qname(schema, stage)
    full_target = qname(schema, table)

    with conn.cursor() as cur:
        projection = ", ".join([qident(c) for c in cols])
        cur.execute(f"create table {full_stage} as select {projection} from {full_target} where false")
    return stage


def _insert_chunk(conn: Connection, schema: str, stage: str, cols: list[str], rows: list[dict[str, str]]) -> None:
    full_stage = qname(schema, stage)
    col_list = ", ".join(qident(c) for c in cols)
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"insert into {full_stage} ({col_list}) values ({placeholders})"

    payload = []
    for r in rows:
        row_l = {str(k).lower(): v for k, v in r.items()}
        rec = []
        for c in cols:
            v = row_l.get(c.lower())
            if isinstance(v, str):
                v = v.strip()
                if v == "":
                    v = None
            rec.append(v)
        payload.append(tuple(rec))

    with conn.cursor() as cur:
        cur.executemany(sql, payload)


def _merge_stage(conn: Connection, schema: str, table: str, stage: str, key_cols: list[str], cols: list[str]) -> SyncStats:
    full_target = qname(schema, table)
    full_stage = qname(schema, stage)

    non_key = [c for c in cols if c not in key_cols]
    set_expr = ", ".join([f"{qident(c)} = s.{qident(c)}" for c in non_key] + [f"{qident('durum')} = 1"])
    join_expr = " and ".join([f"t.{qident(k)} is not distinct from s.{qident(k)}" for k in key_cols])
    exists_expr = " and ".join([f"x.{qident(k)} is not distinct from t.{qident(k)}" for k in key_cols])

    stats = SyncStats(table=table)
    with conn.cursor() as cur:
        if key_cols:
            cur.execute(f"update {full_target} t set {set_expr} from {full_stage} s where {join_expr}")
            stats.updated = cur.rowcount

            tgt_cols = cols + ["durum"]
            stage_cols = [f"s.{qident(c)}" for c in cols] + ["1"]
            insert_cols = ", ".join(qident(c) for c in tgt_cols)
            select_cols = ", ".join(stage_cols)
            not_exists_expr = " and ".join([f"t.{qident(k)} is not distinct from s.{qident(k)}" for k in key_cols])

            cur.execute(
                f"""
                insert into {full_target} ({insert_cols})
                select {select_cols}
                  from {full_stage} s
                 where not exists (
                   select 1 from {full_target} t where {not_exists_expr}
                 )
                """
            )
            stats.inserted = cur.rowcount

            cur.execute(
                f"""
                update {full_target} t
                   set {qident('durum')} = 0
                 where not exists (
                   select 1 from {full_stage} x where {exists_expr}
                 )
                """
            )
            stats.deactivated = cur.rowcount
        else:
            # Anahtar bulunamazsa basit strateji: tüm stage'i yeni kabul et, mevcutları pasifleştir.
            tgt_cols = cols + ["durum"]
            stage_cols = [f"s.{qident(c)}" for c in cols] + ["1"]
            insert_cols = ", ".join(qident(c) for c in tgt_cols)
            select_cols = ", ".join(stage_cols)
            cur.execute(f"insert into {full_target} ({insert_cols}) select {select_cols} from {full_stage} s")
            stats.inserted = cur.rowcount
            cur.execute(f"update {full_target} set {qident('durum')} = 0 where ctid not in (select ctid from {full_target} order by ctid desc limit {stats.inserted})")
            stats.deactivated = cur.rowcount

    return stats


def _pick_col(columns: list[str], wanted: str) -> str | None:
    for c in columns:
        if c.lower() == wanted.lower():
            return c
    return None


def _to_int(v) -> int | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        try:
            return int(float(s))
        except ValueError:
            return None


def _enrich_zeminhisse(conn_t: Connection, conn_s: Connection, schema: str, stage: str) -> None:
    full_stage = qname(schema, stage)
    stage_cols = table_columns(conn_t, schema, stage)

    zeminref_col = _pick_col(stage_cols, "zeminref")
    kadastro_col = _pick_col(stage_cols, "kadastroid")
    geometry_col = _pick_col(stage_cols, "geometry")

    if not zeminref_col or not kadastro_col or not geometry_col:
        raise RuntimeError("ZeminHisse zenginleştirme için gerekli kolonlar bulunamadı")

    with conn_t.cursor() as cur:
        cur.execute(
            """
            create temporary table if not exists _map_parsel (
                tapuzeminref bigint,
                fid bigint,
                ewkt text
            ) on commit drop
            """
        )

    refs: list[int] = []
    with conn_t.cursor(name="stg_ref_cursor") as cur:
        cur.execute(f"select distinct {qident(zeminref_col)} from {full_stage} where {qident(zeminref_col)} is not null")
        while True:
            rows = cur.fetchmany(5000)
            if not rows:
                break
            for r in rows:
                iv = _to_int(r[0])
                if iv is not None:
                    refs.append(iv)

    for i in range(0, len(refs), 2000):
        batch = refs[i : i + 2000]
        with conn_s.cursor() as src:
            src.execute(
                f"""
                select tapuzeminref, fid, st_asewkt(geom)
                  from {qname(settings.source_schema, settings.source_parsel_table)}
                 where tapuzeminref = any(%s)
                """,
                (batch,),
            )
            mapped = src.fetchall()

        with conn_t.cursor() as trg:
            trg.execute("truncate table _map_parsel")
            if mapped:
                trg.executemany(
                    "insert into _map_parsel (tapuzeminref, fid, ewkt) values (%s, %s, %s)",
                    mapped,
                )
                trg.execute(
                    f"""
                    update {full_stage} s
                       set {qident(kadastro_col)} = m.fid,
                           {qident(geometry_col)} = st_geomfromewkt(m.ewkt)
                      from _map_parsel m
                     where s.{qident(zeminref_col)}::bigint = m.tapuzeminref
                    """
                )


def _resolve_target_cols(existing_cols: list[str], logical_cols: list[str]) -> list[str]:
    m = {c.lower(): c for c in existing_cols}
    resolved: list[str] = []
    for c in logical_cols:
        if c.lower() in m:
            resolved.append(m[c.lower()])
        else:
            resolved.append(c)
    return resolved


def run_sync(mdb_path: str, emit=None) -> list[SyncStats]:
    if not os.path.exists(mdb_path):
        raise FileNotFoundError(mdb_path)

    _emit(emit, "step", step="mdb_tables_discovery")
    tables = list_tables(mdb_path)

    stats: list[SyncStats] = []

    with target_conn() as conn_t, source_conn() as conn_s:
        _ensure_postgis(conn_t)

        for idx, table in enumerate(tables, start=1):
            _emit(emit, "step", step="table_start", table=table, index=idx, total=len(tables))
            schema = get_table_schema(mdb_path, table)
            target_table = table.lower()

            ensure_target_table(conn_t, schema, settings.target_schema)
            conn_t.commit()

            cols = [c.name.lower() for c in schema.columns]
            if target_table == "zeminhisse":
                for extra in ["kadastroid", "geometry"]:
                    if extra not in cols:
                        cols.append(extra)

            target_cols_now = table_columns(conn_t, settings.target_schema, target_table)
            cols = _resolve_target_cols(target_cols_now, cols)
            stage = _create_stage(conn_t, settings.target_schema, target_table, cols)

            inserted_rows = 0
            for chunk_idx, chunk in enumerate(iter_rows(mdb_path, table, settings.chunk_size), start=1):
                _insert_chunk(conn_t, settings.target_schema, stage, cols, chunk)
                inserted_rows += len(chunk)
                if chunk_idx % 5 == 0:
                    conn_t.commit()
                _emit(
                    emit,
                    "progress",
                    step="staging",
                    table=table,
                    staged=inserted_rows,
                    chunk=chunk_idx,
                )

            if target_table == "zeminhisse":
                _emit(emit, "step", step="zeminhisse_enrichment", table=table)
                _enrich_zeminhisse(conn_t, conn_s, settings.target_schema, stage)

            target_cols = table_columns(conn_t, settings.target_schema, target_table)
            logical_col_set = {c.lower() for c in cols}
            data_cols = [c for c in target_cols if c.lower() != "durum" and c.lower() in logical_col_set]
            key_cols = _table_key_columns(conn_t, settings.target_schema, target_table, data_cols)

            table_stat = _merge_stage(conn_t, settings.target_schema, target_table, stage, key_cols, data_cols)
            stats.append(table_stat)

            with conn_t.cursor() as cur:
                cur.execute(f"drop table if exists {qname(settings.target_schema, stage)}")

            conn_t.commit()
            _emit(
                emit,
                "table_done",
                table=table,
                inserted=table_stat.inserted,
                updated=table_stat.updated,
                deactivated=table_stat.deactivated,
            )

    _emit(emit, "done", tables=len(tables))
    return stats