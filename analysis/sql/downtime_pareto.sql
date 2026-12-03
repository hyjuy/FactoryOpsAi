-- 정지 원인 파레토: 고장은 원인(Cause)별, PM은 'PM' 한 항목. 그룹별 행 + 전체('ALL') 행.
-- 매개변수: @RunId, @From, @To (기간 [@From, @To))
-- 건수와 시간은 기간 안에서 시작한 기록의 전체 길이로 센다 (API failuresByCause와 같은 기준).
-- 누적 비율은 정지 시간이 큰 순서로 쌓는다.
WITH Records AS (
    SELECT q.Type,
           CASE WHEN m.Kind = 'Failure' THEN m.Cause ELSE 'PM' END AS Category,
           CAST(DATEDIFF_BIG(MILLISECOND, m.StartedAt, m.EndedAt) AS float) / 3600000.0 AS Hours
    FROM dbo.MaintenanceRecords AS m
    JOIN dbo.Equipment AS q ON q.Id = m.EquipmentId
    WHERE m.RunId = @RunId
      AND m.StartedAt >= @From
      AND m.StartedAt < @To
),
ByCategory AS (
    SELECT COALESCE(r.Type, 'ALL') AS EquipmentGroup,
           r.Category,
           COUNT(*) AS EventCount,
           SUM(r.Hours) AS DowntimeHours
    FROM Records AS r
    GROUP BY GROUPING SETS ((r.Type, r.Category), (r.Category))
)
SELECT b.EquipmentGroup, b.Category, b.EventCount, b.DowntimeHours,
       b.DowntimeHours / SUM(b.DowntimeHours) OVER (PARTITION BY b.EquipmentGroup) AS Share,
       SUM(b.DowntimeHours) OVER (PARTITION BY b.EquipmentGroup ORDER BY b.DowntimeHours DESC, b.Category
                                  ROWS UNBOUNDED PRECEDING)
         / SUM(b.DowntimeHours) OVER (PARTITION BY b.EquipmentGroup) AS CumulativeShare
FROM ByCategory AS b
ORDER BY CASE WHEN b.EquipmentGroup = 'ALL' THEN 0 ELSE 1 END, b.EquipmentGroup, b.DowntimeHours DESC, b.Category;
