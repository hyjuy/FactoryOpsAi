using System.ComponentModel.DataAnnotations;
using System.Data;
using System.Text.Json;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Spc;

// 센서 요약값을 대량으로 넣고, 넣는 즉시 SPC 규칙(WE1~WE4)으로 판정해 알람을 만듭니다.
// 요청 하나는 한 트랜잭션입니다. 한 건이라도 틀리면 아무것도 저장하지 않습니다.
// 쿼리 수는 기록 수와 관계없이 일정합니다: 설비 1, 잠금 1, 중복 검사 1, 관리 한계 1, 최근 7점 1, Open 알람 1, 그리고 묶음 저장.
[ApiController]
[Route("api/imports")]
[Authorize(Roles = AccessRoles.Administrator)]
public sealed class SensorImportsController(FactoryOpsDbContext database) : ControllerBase
{
    // 센서값 판정과 알람 확인·닫기는 같은 설비 잠금을 잡아 차례로 처리합니다.
    internal const string LockResource = "SensorReadings";

    [HttpPost("sensor-readings")]
    public async Task<ActionResult<SensorImportResponse>> Import(SensorImportRequest request, CancellationToken cancellationToken)
    {
        var records = request.Records!;
        var runId = ImportsController.CleanRunId(request.RunId);
        var codes = records.Select(item => ImportsController.NormalizeCode(item?.EquipmentCode)).OfType<string>().Distinct().ToList();
        var equipment = await database.Equipment.AsNoTracking()
            .Where(item => codes.Contains(item.Code))
            .ToDictionaryAsync(item => item.Code, item => (item.Id, item.Type), StringComparer.Ordinal, cancellationToken);

        // 1) 각 기록의 값 검사
        var parsed = new List<SensorReading>(records.Count);
        for (var index = 0; index < records.Count; index++)
        {
            var record = records[index];
            if (record is null)
                return RecordError(index, "Record is empty.");
            if (ImportsController.NormalizeCode(record.EquipmentCode) is not { } code || !equipment.TryGetValue(code, out var item))
                return RecordError(index, $"Unknown equipment code '{record.EquipmentCode}'.");
            if (!SensorParameters.IsDefinedFor(item.Type, record.Parameter))
                return RecordError(index, $"Unknown parameter '{record.Parameter}'. {SensorParameters.Describe(item.Type)}");
            if (record.Value is not { } value || !double.IsFinite(value))
                return RecordError(index, "'value' is required and must be a finite number.");
            if (record.MeasuredAt is not { } measuredAt)
                return RecordError(index, "'measuredAt' is required.");
            if (record.LotId is { Length: > 64 })
                return RecordError(index, "'lotId' must be 64 characters or fewer.");

            parsed.Add(new SensorReading
            {
                EquipmentId = item.Id,
                Parameter = record.Parameter!,
                Value = value,
                MeasuredAt = measuredAt.ToUniversalTime(),
                LotId = string.IsNullOrWhiteSpace(record.LotId) ? null : record.LotId.Trim(),
                Source = request.Source,
                RunId = runId
            });
        }

        // 같은 설비의 다른 가져오기가 같은 최근 7점을 보고 판정하지 않도록 설비 잠금을 잡습니다.
        var equipmentIds = parsed.Select(item => item.EquipmentId).Distinct().ToList();
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await EquipmentLock.AcquireAsync(database, LockResource, equipmentIds, cancellationToken);
        }
        catch (Exception error) when (EquipmentLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Sensor readings or alarms of the same equipment are being saved by another request. Try again.");
        }

        // 2) 같은 설비·항목·시각·RunId 값이 요청 안이나 DB에 이미 있는지 검사
        var first = parsed.Min(item => item.MeasuredAt);
        var last = parsed.Max(item => item.MeasuredAt);
        var stored = await database.SensorReadings.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.RunId == runId && item.MeasuredAt >= first && item.MeasuredAt <= last)
            .Select(item => new { item.EquipmentId, item.Parameter, item.MeasuredAt })
            .ToListAsync(cancellationToken);
        var existing = stored.Select(item => (item.EquipmentId, item.Parameter, item.MeasuredAt.UtcTicks)).ToHashSet();
        var seen = new Dictionary<(int, string, long), int>();
        for (var index = 0; index < parsed.Count; index++)
        {
            var key = (parsed[index].EquipmentId, parsed[index].Parameter, parsed[index].MeasuredAt.UtcTicks);
            if (existing.Contains(key))
                return RecordError(index, "A reading is already stored for this equipment, parameter, time and runId.");
            if (!seen.TryAdd(key, index))
                return RecordError(index, $"Record {seen[key]} has the same equipment, parameter and time.");
        }

        // 3) 관리 한계와 규칙이 있는 설비·항목만 판정합니다.
        var limits = (await database.SpcLimits.AsNoTracking()
                .Where(item => equipmentIds.Contains(item.EquipmentId) && item.Rules != "")
                .ToListAsync(cancellationToken))
            .ToDictionary(item => (item.EquipmentId, item.Parameter));
        var streams = parsed.Where(item => limits.ContainsKey((item.EquipmentId, item.Parameter)))
            .GroupBy(item => (item.EquipmentId, item.Parameter))
            .ToList();

        var violations = new List<(int EquipmentId, string Parameter, SpcEvaluator.Violation Violation)>();
        var evaluated = 0;
        if (streams.Count > 0)
        {
            var tails = (await LoadTailsAsync(streams.Select(group => group.Key), runId, cancellationToken))
                .ToLookup(point => (point.EquipmentId, point.Parameter), point => new SpcEvaluator.Point(point.Value, point.MeasuredAt));
            foreach (var stream in streams)
            {
                var limit = limits[stream.Key];
                var result = SpcEvaluator.Evaluate(
                    tails[stream.Key].ToList(),
                    stream.Select(item => new SpcEvaluator.Point(item.Value, item.MeasuredAt)),
                    limit.Center, limit.Sigma, limit.RuleList);
                evaluated += result.Evaluated;
                violations.AddRange(result.Violations.Select(item => (stream.Key.EquipmentId, stream.Key.Parameter, item)));
            }
        }

        // 4) 위반마다 알람을 만들거나, 같은 설비·항목·규칙·RunId의 Open 알람이 있으면 횟수만 늘립니다.
        var (created, updated) = await RaiseAlarmsAsync(violations, equipmentIds, runId, request.Source, cancellationToken);

        database.SensorReadings.AddRange(parsed);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return Ok(new SensorImportResponse(parsed.Count, evaluated, violations.Count, created, updated));
    }

    // 설비·항목마다 DB의 최근 7점을 한 번의 쿼리로 읽습니다. (EquipmentId, Parameter, MeasuredAt, RunId) 인덱스를 역순으로 읽습니다.
    private Task<List<TailPoint>> LoadTailsAsync(IEnumerable<(int EquipmentId, string Parameter)> streams, string? runId, CancellationToken cancellationToken)
    {
        var json = JsonSerializer.Serialize(streams.Select(item => new { e = item.EquipmentId, p = item.Parameter }));
        var run = new SqlParameter("@runId", SqlDbType.NVarChar, 64) { Value = (object?)runId ?? DBNull.Value };
        return database.Database.SqlQuery<TailPoint>($"""
            SELECT [t].[EquipmentId], [t].[Parameter], [t].[Value], [t].[MeasuredAt]
            FROM OPENJSON({json}) WITH ([EquipmentId] int '$.e', [Parameter] varchar(32) '$.p') AS [s]
            CROSS APPLY (
                SELECT TOP ({WesternElectricRules.LookBack}) [r].[EquipmentId], [r].[Parameter], [r].[Value], [r].[MeasuredAt]
                FROM [SensorReadings] AS [r]
                WHERE [r].[EquipmentId] = [s].[EquipmentId] AND [r].[Parameter] = [s].[Parameter]
                    AND ([r].[RunId] = {run} OR ([r].[RunId] IS NULL AND {run} IS NULL))
                ORDER BY [r].[MeasuredAt] DESC) AS [t]
            """).ToListAsync(cancellationToken);
    }

    private async Task<(int Created, int Updated)> RaiseAlarmsAsync(
        List<(int EquipmentId, string Parameter, SpcEvaluator.Violation Violation)> violations,
        List<int> equipmentIds, string? runId, string source, CancellationToken cancellationToken)
    {
        if (violations.Count == 0)
            return (0, 0);

        var open = (await database.SpcAlarms
                .Where(item => equipmentIds.Contains(item.EquipmentId) && item.RunId == runId && item.Status == AlarmStatuses.Open)
                .ToListAsync(cancellationToken))
            .ToDictionary(item => (item.EquipmentId, item.Parameter, item.Rule));
        var now = DateTimeOffset.UtcNow;
        var created = 0;
        var updated = new HashSet<long>();
        foreach (var (equipmentId, parameter, violation) in violations.OrderBy(item => item.Violation.MeasuredAt))
        {
            var key = (equipmentId, parameter, violation.Rule);
            if (open.TryGetValue(key, out var alarm))
            {
                alarm.Occurrences++;
                if (violation.MeasuredAt > alarm.LastMeasuredAt)
                {
                    alarm.LastValue = violation.Value;
                    alarm.LastMeasuredAt = violation.MeasuredAt;
                }
                if (alarm.Id != 0)
                    updated.Add(alarm.Id);
                continue;
            }

            alarm = new SpcAlarm
            {
                EquipmentId = equipmentId,
                Parameter = parameter,
                Rule = violation.Rule,
                Value = violation.Value,
                MeasuredAt = violation.MeasuredAt,
                LastValue = violation.Value,
                LastMeasuredAt = violation.MeasuredAt,
                CreatedAt = now,
                Source = source,
                RunId = runId
            };
            database.SpcAlarms.Add(alarm);
            open[key] = alarm;
            created++;
        }
        return (created, updated.Count);
    }

    private ObjectResult RecordError(int index, string message) => ImportsController.RecordError(this, index, message);

    private sealed class TailPoint
    {
        public int EquipmentId { get; set; }
        public string Parameter { get; set; } = "";
        public double Value { get; set; }
        public DateTimeOffset MeasuredAt { get; set; }
    }
}

public sealed record SensorImportRequest(
    [Required, MinLength(1), MaxLength(ImportsController.MaxRecords)] List<SensorImportRecord?>? Records,
    [AllowedValues(RecordSources.Manual, RecordSources.Simulation)] string Source = RecordSources.Manual,
    [StringLength(64)] string? RunId = null);

public sealed record SensorImportRecord(string? EquipmentCode, string? Parameter, double? Value, DateTimeOffset? MeasuredAt, string? LotId = null);

// evaluated: 판정한 점 수, violations: 규칙 위반 수(한 점이 여러 규칙을 어기면 각각 셈),
// alarmsCreated: 새로 만든 알람 수, alarmsUpdated: 횟수를 늘린 기존 Open 알람 수
public sealed record SensorImportResponse(int Imported, int Evaluated, int Violations, int AlarmsCreated, int AlarmsUpdated);
