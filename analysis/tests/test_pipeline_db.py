"""SQL Server에 붙는 시험. FACTORYOPS_IT_SQL=1 이고 FACTORYOPS_SQL_* 환경 변수가 있을 때만 돈다 (CI에서는 건너뜀).

analysis/sql/*.sql 이 실제 스키마(EquipmentStateEvents, MaintenanceRecords의 RunId 열)에서 실행되고
analyze_db가 기대하는 열을 돌려주는지 본다. 없는 runId로 실행하므로 DB 내용은 바꾸지 않는다.
"""
import os
from datetime import datetime, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("FACTORYOPS_IT_SQL"), reason="FACTORYOPS_IT_SQL 미설정 (DB 시험)")


@pytest.mark.parametrize("name, columns", [
    ("e10_state_hours", {"EquipmentGroup", "EquipmentCode", "ProductiveHours", "TotalHours", "Availability", "Utilization", "UtilizationOfUptime"}),
    ("reliability", {"EquipmentGroup", "EquipmentCode", "PeriodHours", "FailureCount", "MtbfHours", "MttrHours"}),
    ("downtime_pareto", {"EquipmentGroup", "Category", "EventCount", "DowntimeHours", "CumulativeShare"}),
])
def test_sql_files_run_against_schema(name, columns):
    from pipeline.analyze_db import SQL_HEADER, SQL_DIR, sql_connect

    conn = sql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(SQL_HEADER + (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8"),
                        ("no-such-run", datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat(),
                         datetime(2026, 1, 2, tzinfo=timezone.utc).isoformat()))
            assert cur.fetchall() == []
            assert columns <= {d[0] for d in cur.description}
    finally:
        conn.close()
