-- SEMI E10 상태별 시간과 가용률·가동률 (설비별 행 + 그룹 합계 행)
-- 매개변수: @RunId (시뮬레이션 run), @From, @To (datetimeoffset, 기간 [@From, @To))
--   SSMS에서 직접 실행할 때는 맨 위에 DECLARE @RunId varchar(64) = '...', @From datetimeoffset = '...', @To datetimeoffset = '...'; 를 붙인다.
-- 상태 기록은 "이 시각부터 이 상태"이므로, 다음 기록 시각(LEAD)까지를 한 구간으로 보고 기간 경계에서 자른다.
-- 마지막 기록은 @To까지 이어진다고 본다 (시뮬레이션 run의 끝을 @To로 준다).
-- SEMI E10 (state-summary API와 같은 정의): 운영 시간 = 전체 − NonScheduled
--   가용률 Availability = (Productive + Standby + Engineering) / 운영 시간, 가동률 Utilization = Productive / 운영 시간
--   UtilizationOfUptime = Productive / (Productive + Standby): analysis/sim.py의 "가동률" (가용 시간 대비)
WITH Events AS (
    SELECT s.EquipmentId, s.State, s.StartedAt,
           LEAD(s.StartedAt) OVER (PARTITION BY s.EquipmentId ORDER BY s.StartedAt) AS NextAt
    FROM dbo.EquipmentStateEvents AS s
    WHERE s.RunId = @RunId
      AND s.StartedAt < @To
),
Segments AS (
    SELECT e.EquipmentId, e.State,
           CASE WHEN e.StartedAt > @From THEN e.StartedAt ELSE @From END AS SegStart,
           CASE WHEN e.NextAt IS NULL OR e.NextAt > @To THEN @To ELSE e.NextAt END AS SegEnd
    FROM Events AS e
),
Hours AS (
    SELECT q.Type, q.Code, g.State,
           SUM(CAST(DATEDIFF_BIG(MILLISECOND, g.SegStart, g.SegEnd) AS float)) / 3600000.0 AS Hours
    FROM Segments AS g
    JOIN dbo.Equipment AS q ON q.Id = g.EquipmentId
    WHERE g.SegEnd > g.SegStart
    GROUP BY q.Type, q.Code, g.State
),
Pivoted AS (
    SELECT h.Type AS EquipmentGroup,
           h.Code AS EquipmentCode,            -- 그룹 합계 행에서는 NULL
           COUNT(DISTINCT h.Code) AS EquipmentCount,
           SUM(CASE WHEN h.State = 'Productive' THEN h.Hours ELSE 0 END) AS ProductiveHours,
           SUM(CASE WHEN h.State = 'Standby' THEN h.Hours ELSE 0 END) AS StandbyHours,
           SUM(CASE WHEN h.State = 'Engineering' THEN h.Hours ELSE 0 END) AS EngineeringHours,
           SUM(CASE WHEN h.State = 'ScheduledDowntime' THEN h.Hours ELSE 0 END) AS ScheduledDowntimeHours,
           SUM(CASE WHEN h.State = 'UnscheduledDowntime' THEN h.Hours ELSE 0 END) AS UnscheduledDowntimeHours,
           SUM(CASE WHEN h.State = 'NonScheduled' THEN h.Hours ELSE 0 END) AS NonScheduledHours,
           SUM(h.Hours) AS TotalHours
    FROM Hours AS h
    GROUP BY GROUPING SETS ((h.Type, h.Code), (h.Type))
)
SELECT p.*,
       (p.ProductiveHours + p.StandbyHours + p.EngineeringHours) / NULLIF(p.TotalHours - p.NonScheduledHours, 0) AS Availability,
       p.ProductiveHours / NULLIF(p.TotalHours - p.NonScheduledHours, 0) AS Utilization,
       p.ProductiveHours / NULLIF(p.ProductiveHours + p.StandbyHours, 0) AS UtilizationOfUptime
FROM Pivoted AS p
ORDER BY p.EquipmentGroup, CASE WHEN p.EquipmentCode IS NULL THEN 1 ELSE 0 END, p.EquipmentCode;
