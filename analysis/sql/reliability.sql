-- MTBF·MTTR (설비별 행 + 그룹 합계 행). README의 API 정의와 같게 계산한다.
-- 매개변수: @RunId, @From, @To (기간 [@From, @To))
-- 대상 설비: 이 run의 상태 기록이 있는 설비 (API 그룹 계산은 그 그룹에 등록된 설비 전체를 쓴다.
--           DB에 시뮬레이션 설비만 있으면 둘이 같다)
--   기간 시간     = (@To − @From) × 설비 대수
--   고장·PM 시간  = 기간과 겹친 부분만 (경계에서 자름)
--   고장 건수     = 기간 안에서 시작한 고장, 수리 시간은 그 고장의 전체 길이
--   MTBF = (기간 시간 − 고장 시간 − PM 시간) / 고장 건수,  MTTR = 수리 시간 / 고장 건수
WITH RunEquipment AS (
    SELECT DISTINCT s.EquipmentId
    FROM dbo.EquipmentStateEvents AS s
    WHERE s.RunId = @RunId
),
Records AS (
    SELECT m.EquipmentId, m.Kind, m.StartedAt,
           CAST(DATEDIFF_BIG(MILLISECOND,
                CASE WHEN m.StartedAt > @From THEN m.StartedAt ELSE @From END,
                CASE WHEN m.EndedAt < @To THEN m.EndedAt ELSE @To END) AS float) / 3600000.0 AS ClippedHours,
           CAST(DATEDIFF_BIG(MILLISECOND, m.StartedAt, m.EndedAt) AS float) / 3600000.0 AS FullHours
    FROM dbo.MaintenanceRecords AS m
    WHERE m.RunId = @RunId
      AND m.StartedAt < @To
      AND m.EndedAt > @From
),
PerEquipment AS (
    SELECT q.Type, q.Code,
           CAST(DATEDIFF_BIG(MILLISECOND, @From, @To) AS float) / 3600000.0 AS PeriodHours,
           COALESCE(SUM(CASE WHEN r.Kind = 'Failure' THEN r.ClippedHours END), 0) AS FailureDowntimeHours,
           COALESCE(SUM(CASE WHEN r.Kind = 'PreventiveMaintenance' THEN r.ClippedHours END), 0) AS PmHours,
           COUNT(CASE WHEN r.Kind = 'Failure' AND r.StartedAt >= @From THEN 1 END) AS FailureCount,
           COALESCE(SUM(CASE WHEN r.Kind = 'Failure' AND r.StartedAt >= @From THEN r.FullHours END), 0) AS RepairHours
    FROM RunEquipment AS e
    JOIN dbo.Equipment AS q ON q.Id = e.EquipmentId
    LEFT JOIN Records AS r ON r.EquipmentId = e.EquipmentId
    GROUP BY q.Type, q.Code
),
Totals AS (
    SELECT Type AS EquipmentGroup,
           Code AS EquipmentCode,               -- 그룹 합계 행에서는 NULL
           COUNT(*) AS EquipmentCount,
           SUM(PeriodHours) AS PeriodHours,
           SUM(FailureDowntimeHours) AS FailureDowntimeHours,
           SUM(PmHours) AS PmHours,
           SUM(PeriodHours) - SUM(FailureDowntimeHours) - SUM(PmHours) AS OperatingHours,
           SUM(FailureCount) AS FailureCount,
           SUM(RepairHours) AS RepairHours
    FROM PerEquipment
    GROUP BY GROUPING SETS ((Type, Code), (Type))
)
SELECT t.*,
       t.OperatingHours / NULLIF(t.FailureCount, 0) AS MtbfHours,
       t.RepairHours / NULLIF(t.FailureCount, 0) AS MttrHours
FROM Totals AS t
ORDER BY t.EquipmentGroup, CASE WHEN t.EquipmentCode IS NULL THEN 1 ELSE 0 END, t.EquipmentCode;
