from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from cennik.core.diagnostics import empty_metadata_summary, summarize_run
from cennik.core.models import AnalyticsSettings, Opportunity, Run
from cennik.core.availability import opportunity_clause
from .retention import rotate_results
from cennik.core.calculation import HEAVY,config_key,extended_stale,rehome,selection_matches


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(
                    run_id TEXT PRIMARY KEY,market TEXT NOT NULL,fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,started_at TEXT NOT NULL,payload TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_running ON runs(status) WHERE status='running';
                CREATE INDEX IF NOT EXISTS market_runs ON runs(market,started_at DESC);
                CREATE TABLE IF NOT EXISTS opportunities(
                    id TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES runs(run_id),market TEXT NOT NULL,
                    strategy TEXT NOT NULL,profit INTEGER NOT NULL,roi REAL NOT NULL,
                    rating REAL NOT NULL,age INTEGER NOT NULL,confidence TEXT NOT NULL,payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS run_opportunities ON opportunities(run_id,market);
                CREATE TABLE IF NOT EXISTS published(market TEXT PRIMARY KEY,run_id TEXT NOT NULL REFERENCES runs(run_id));
            """)
            if "summary" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN summary TEXT")
            if 'results_retained' not in {row['name'] for row in db.execute('PRAGMA table_info(runs)')}:
                db.execute('ALTER TABLE runs ADD COLUMN results_retained INTEGER NOT NULL DEFAULT 1')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def settings(self) -> AnalyticsSettings:
        with self.connection() as db:
            row = db.execute("SELECT payload FROM settings WHERE id=1").fetchone()
            return AnalyticsSettings.model_validate_json(row[0]) if row else AnalyticsSettings()

    def save_settings(self, value: AnalyticsSettings) -> None:
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", [value.model_dump_json()])

    def recover(self) -> None:
        with self.connection() as db:
            for row in db.execute("SELECT payload FROM runs WHERE status='running'").fetchall():
                run = Run.model_validate_json(row[0])
                run.status, run.error = "interrupted", "Расчёт прерван перезапуском; запустите вручную."
                run.finished_at = datetime.now(UTC)
                db.execute("UPDATE runs SET status=?,payload=?,summary=? WHERE run_id=?",
                           [run.status, run.model_dump_json(), summarize_run(run).model_dump_json(), run.run_id])

    def begin(self, run: Run, identity: str) -> None:
        with self.connection() as db:
            db.execute("INSERT INTO runs(run_id,market,fingerprint,status,started_at,payload,summary) VALUES(?,?,?,?,?,?,?)",
                       [run.run_id, run.market, identity, run.status, run.started_at.isoformat(),
                        run.model_dump_json(), summarize_run(run).model_dump_json()])

    def cached(self, identity: str, *, summary: bool = False) -> Run | None:
        with self.connection() as db:
            column = "run_id" if summary else "payload"
            row = db.execute(f"SELECT {column} FROM runs WHERE fingerprint=? AND status='completed' AND results_retained=1 ORDER BY started_at DESC LIMIT 1", [identity]).fetchone()
        return self.run_summary(row[0]) if summary and row else Run.model_validate_json(row[0]) if row else None

    def publish_cached(self, run: Run) -> None:
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM runs WHERE run_id=? AND status='completed' AND results_retained=1", [run.run_id]).fetchone():
                raise ValueError('Подробный результат этого расчёта уже снят с хранения; требуется новый расчёт')
            db.execute("INSERT OR REPLACE INTO published VALUES(?,?)", [run.market, run.run_id])
            rotate_results(db)

    def finish(self, run: Run, opportunities: list[Opportunity]) -> None:
        # Rows, completed run and market pointer commit together. Failure never changes
        # the last successful pointer, and partially calculated signals stay invisible.
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if run.status == "completed":
                scope=run.diagnostics.get('calculation_scope')
                if scope in {'light','extended'}:
                    previous=db.execute('SELECT coalesce(r.summary,r.payload) FROM runs r JOIN published p ON p.run_id=r.run_id WHERE p.market=?',[run.market]).fetchone()
                    old=Run.model_validate_json(previous[0]) if previous else None
                    if scope=='extended' and old:
                        run.generation=old.generation
                    carry=[]
                    if old:
                        selection=(run.diagnostics.get('extended_analysis') or {}).get('selection') or {}
                        if scope=='light':
                            previous_rows=db.execute('SELECT payload FROM opportunities WHERE run_id=? AND strategy IN (?,?)',[old.run_id,*sorted(HEAVY)])
                        else:
                            previous_rows=db.execute('SELECT payload FROM opportunities WHERE run_id=?',[old.run_id])
                        for row in previous_rows:
                            item=Opportunity.model_validate_json(row[0])
                            heavy=item.strategy_id in HEAVY
                            if item.strategy_id not in run.config.enabled_strategies:continue
                            if scope=='extended' and heavy and selection_matches(item,selection):continue
                            if scope=='extended' and not heavy and config_key(old.config)!=config_key(run.config):continue
                            if heavy and 'extended_analysis' not in item.details:
                                item.details['extended_analysis']={'generation':old.generation,'config':config_key(old.config),'computed_at':old.as_of.isoformat(),'selection':{}}
                            carry.append(rehome(item,run))
                    if scope=='light' and old and old.diagnostics.get('extended_analysis'):
                        run.diagnostics['extended_analysis']=old.diagnostics['extended_analysis']
                    elif scope=='light' and carry:
                        evidence=next((v.details.get('extended_analysis') for v in carry if v.strategy_id in HEAVY),None)
                        if evidence:run.diagnostics['extended_analysis']=evidence
                    opportunities=[*opportunities,*carry]
                    for item in opportunities:
                        if item.strategy_id in HEAVY:
                            item.details['extended_stale']=extended_stale(item,run.generation,run.config) or item.strategy_version!=run.strategy_versions.get(item.strategy_id)
                    run.signal_count=len(opportunities)
                db.executemany("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?)", (
                    (o.id, o.run_id, o.market, o.strategy_id, o.potential_profit_copper,
                     str(o.roi_percent), str(o.rating), o.data_age_seconds, o.confidence, o.model_dump_json())
                    for o in opportunities))
                db.execute("INSERT OR REPLACE INTO published VALUES(?,?)", [run.market, run.run_id])
            signals = {strategy: 0 for strategy in run.strategy_versions}
            for opportunity in opportunities:
                signals[opportunity.strategy_id] = signals.get(opportunity.strategy_id, 0) + 1
            db.execute("UPDATE runs SET status=?,payload=?,summary=? WHERE run_id=?", [run.status,
                run.model_dump_json(), summarize_run(run, signals=signals).model_dump_json(), run.run_id])
            rotate_results(db)

    def run_summary(self, identity: str) -> Run | None:
        with self.connection() as db:
            row = db.execute("SELECT summary FROM runs WHERE run_id=?", [identity]).fetchone()
            if row is None:
                return None
            if row[0] is not None:
                return Run.model_validate_json(row[0])
            # Backfill old runs without transferring/deserializing their potentially
            # huge metadata arrays in Python. Existing results need no recalculation.
            compact = db.execute("SELECT json_remove(payload,'$.diagnostics.quality.metadata','$.diagnostics.price_gaps.items') FROM runs WHERE run_id=?", [identity]).fetchone()[0]
            counts = empty_metadata_summary()
            for group in db.execute("""SELECT coalesce(json_extract(m.value,'$.dataset'),'unknown') dataset,
                coalesce(json_extract(m.value,'$.status'),'unknown') status,count(*) records,
                sum(coalesce(json_array_length(m.value,'$.warnings'),0)>0) warnings,
                sum(coalesce(json_array_length(m.value,'$.gaps'),0)>0) gaps,
                sum(coalesce(json_array_length(m.value,'$.gaps'),0)) gap_count
                FROM runs r,json_each(r.payload,'$.diagnostics.quality.metadata') m
                WHERE r.run_id=? GROUP BY dataset,status""", [identity]):
                counts["record_count"] += group["records"]
                counts["records_with_warnings"] += group["warnings"]
                counts["records_with_gaps"] += group["gaps"]
                counts["gap_count"] += group["gap_count"]
                counts["status_counts"][group["status"]] = counts["status_counts"].get(group["status"], 0) + group["records"]
                counts["dataset_counts"][group["dataset"]] = counts["dataset_counts"].get(group["dataset"], 0) + group["records"]
            run = Run.model_validate_json(compact)
            signals = {strategy: 0 for strategy in run.strategy_versions}
            signals.update({group[0]: group[1] for group in db.execute(
                "SELECT strategy,count(*) FROM opportunities WHERE run_id=? GROUP BY strategy", [identity])})
            result = summarize_run(run, metadata=counts, signals=signals)
            db.execute("UPDATE runs SET summary=? WHERE run_id=? AND summary IS NULL",
                       [result.model_dump_json(), identity])
            return result

    def latest(self, market: str | None, *, published: bool = False, summary: bool = False) -> Run | None:
        with self.connection() as db:
            if published:
                column = "r.run_id" if summary else "r.payload"
                row = db.execute(f"SELECT {column} FROM runs r JOIN published p ON p.run_id=r.run_id WHERE p.market=?", [market]).fetchone()
            else:
                column = "run_id" if summary else "payload"
                row = db.execute(f"SELECT {column} FROM runs WHERE market=? ORDER BY started_at DESC LIMIT 1", [market]).fetchone()
        return self.run_summary(row[0]) if summary and row else Run.model_validate_json(row[0]) if row else None

    def listing(self, market: str | None, *, strategy: str | None = None, min_profit: int = 0,
                min_roi: str = "0", confidence: str | None = None, sort: str = "rating",
                limit: int = 50, offset: int = 0, profession: str | None = None, item_id: int | None = None) -> dict:
        orders = {"rating": "rating DESC", "profit": "profit DESC", "roi": "roi DESC", "freshness": "age ASC"}
        if sort not in orders:
            raise ValueError("Invalid sort")
        run = self.latest(market, published=True, summary=True)
        if run is None:
            return {"items": [], "total": 0, "run_id": None, "market": market, "limit": limit, "offset": offset, "professions": []}
        clauses = ["run_id=?", "market=?", "profit>=?", "roi>=CAST(? AS REAL)", opportunity_clause()]
        params: list = [run.run_id, market, min_profit, min_roi]
        if item_id is not None:
            clauses.append("json_extract(payload,'$.item_id')=?")
            params.append(item_id)
        if strategy:
            clauses.append("strategy=?")
            params.append(strategy)
        if confidence:
            clauses.append("confidence=?")
            params.append(confidence)
        where = " AND ".join(clauses)
        craft_strategies = ("simple_craft", "craft_graph", "craft_disenchant")
        craft_clause = "strategy IN (?,?,?)"
        recipe_profession = "trim(COALESCE(json_extract(payload,'$.details.recipe.profession'),''))"
        with self.connection() as db:
            # Facets cover the full published result, before pagination and profession selection.
            professions = [row[0] for row in db.execute(
                f"SELECT DISTINCT {recipe_profession} COLLATE NOCASE AS profession FROM opportunities WHERE "
                + where + f" AND {craft_clause} AND {recipe_profession}<>'' ORDER BY profession COLLATE NOCASE",
                [*params, *craft_strategies])]
            if profession and profession.strip():
                where += f" AND {craft_clause} AND {recipe_profession}=? COLLATE NOCASE"
                params.extend([*craft_strategies, profession.strip()])
            total = db.execute("SELECT count(*) FROM opportunities WHERE " + where, params).fetchone()[0]
            rows = db.execute("SELECT payload FROM opportunities WHERE " + where + " ORDER BY " + orders[sort] + ",id LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
        return {"items": [Opportunity.model_validate_json(row[0]).model_dump(mode="json") for row in rows],
                "total": total, "run_id": run.run_id, "market": market, "limit": limit, "offset": offset,
                "professions": professions}

    def detail(self, market: str | None, identity: str) -> Opportunity | None:
        with self.connection() as db:
            row = db.execute("SELECT o.payload FROM opportunities o JOIN published p ON p.run_id=o.run_id WHERE o.id=? AND p.market=? AND o.market=?", [identity, market, market]).fetchone()
            if not row:
                return None
            # The same policy applies to planning, export and old direct links.
            allowed = db.execute("SELECT 1 FROM opportunities WHERE id=? AND " + opportunity_clause(), [identity]).fetchone()
            return Opportunity.model_validate_json(row[0]) if allowed else None
