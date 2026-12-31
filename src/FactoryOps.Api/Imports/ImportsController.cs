using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Equipment;
using FactoryOps.Api.Events;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Maintenance;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Imports;

// 시뮬레이션 결과처럼 많은 기록을 한 번에 넣는 API입니다.
// 요청 하나는 한 번의 SaveChanges(한 트랜잭션)로 저장되므로, 한 건이라도 틀리면 아무것도 저장하지 않습니다.
// 검사 규칙은 한 건씩 기록하는 API와 같고, 쿼리 수는 기록 수와 관계없이 일정합니다(설비 조회 1번, 기존 기록 조회 1번).
[ApiController]
[Route("api/imports")]
[Authorize(Roles = AccessRoles.Administrator)]
public sealed class ImportsController(FactoryOpsDbContext database) : ControllerBase
{
    public const int MaxRecords = 5000;

    [HttpPost("equipment-states")]
    public async Task<ActionResult<ImportResponse>> ImportStates(StateImportRequest request, CancellationToken cancellationToken)
    {
        var records = request.Records!;
        var equipment = await LoadEquipmentAsync(records.Select(item => item?.EquipmentCode), cancellationToken);

        // 1) 각 기록의 값 검사
        var parsed = new List<EquipmentStateEvent>(records.Count);
        for (var index = 0; index < records.Count; index++)
        {
            var record = records[index];
            if (record is null)
                return RecordError(index, "Record is empty.");
            if (FindEquipment(equipment, record.EquipmentCode) is not { } equipmentId)
                return RecordError(index, $"Unknown equipment code '{record.EquipmentCode}'.");
            if (record.State is null || !EquipmentStates.All.Contains(record.State))
                return RecordError(index, $"'state' must be one of {string.Join(", ", EquipmentStates.All)}.");
            if (record.StartedAt is not { } startedAt)
                return RecordError(index, "'startedAt' is required.");
            if (NoteError(record.Note) is { } noteError)
                return RecordError(index, noteError);

            parsed.Add(new EquipmentStateEvent
            {
                EquipmentId = equipmentId,
                State = record.State,
                StartedAt = startedAt.ToUniversalTime(),
                Note = CleanNote(record.Note),
                RecordedBy = User.Identity!.Name!,
                Source = request.Source,
                RunId = CleanRunId(request.RunId)
            });
        }

        // 2) 같은 설비·같은 시각 기록이 요청 안이나 DB에 이미 있는지 검사
        var equipmentIds = parsed.Select(item => item.EquipmentId).Distinct().ToList();
        var first = parsed.Min(item => item.StartedAt);
        var last = parsed.Max(item => item.StartedAt);
        var stored = await database.EquipmentStateEvents.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.StartedAt >= first && item.StartedAt <= last)
            .Select(item => new { item.EquipmentId, item.StartedAt })
            .ToListAsync(cancellationToken);
        var existing = stored.Select(item => (item.EquipmentId, item.StartedAt.UtcTicks)).ToHashSet();

        var seen = new Dictionary<(int, long), int>();
        for (var index = 0; index < parsed.Count; index++)
        {
            var key = (parsed[index].EquipmentId, parsed[index].StartedAt.UtcTicks);
            if (existing.Contains(key))
                return RecordError(index, "A state change is already recorded for this equipment at the same time.");
            if (!seen.TryAdd(key, index))
                return RecordError(index, $"Record {seen[key]} has the same equipment and time.");
        }

        return await SaveAsync(parsed, cancellationToken);
    }

    [HttpPost("maintenance-records")]
    public async Task<ActionResult<ImportResponse>> ImportMaintenance(MaintenanceImportRequest request, CancellationToken cancellationToken)
    {
        var records = request.Records!;
        var equipment = await LoadEquipmentAsync(records.Select(item => item?.EquipmentCode), cancellationToken);

        // 1) 각 기록의 값 검사
        var parsed = new List<MaintenanceRecord>(records.Count);
        for (var index = 0; index < records.Count; index++)
        {
            var record = records[index];
            if (record is null)
                return RecordError(index, "Record is empty.");
            if (FindEquipment(equipment, record.EquipmentCode) is not { } equipmentId)
                return RecordError(index, $"Unknown equipment code '{record.EquipmentCode}'.");

            // CSV에서 빈 칸으로 온 원인은 원인 없음으로 봅니다.
            var cause = string.IsNullOrWhiteSpace(record.Cause) ? null : record.Cause;
            if (record.Kind == MaintenanceKinds.Failure)
            {
                if (cause is null || !FailureCauses.All.Contains(cause))
                    return RecordError(index, $"A failure needs 'cause', one of {string.Join(", ", FailureCauses.All)}.");
            }
            else if (record.Kind == MaintenanceKinds.PreventiveMaintenance)
            {
                if (cause is not null)
                    return RecordError(index, "Preventive maintenance has no 'cause'.");
            }
            else
            {
                return RecordError(index, $"'kind' must be {MaintenanceKinds.Failure} or {MaintenanceKinds.PreventiveMaintenance}.");
            }

            if (record.StartedAt is not { } startedAt || record.EndedAt is not { } endedAt)
                return RecordError(index, "'startedAt' and 'endedAt' are required.");
            if (endedAt <= startedAt)
                return RecordError(index, "'endedAt' must be later than 'startedAt'.");
            if (NoteError(record.Note) is { } noteError)
                return RecordError(index, noteError);

            parsed.Add(new MaintenanceRecord
            {
                EquipmentId = equipmentId,
                Kind = record.Kind,
                Cause = cause,
                StartedAt = startedAt.ToUniversalTime(),
                EndedAt = endedAt.ToUniversalTime(),
                Note = CleanNote(record.Note),
                RecordedBy = User.Identity!.Name!,
                Source = request.Source,
                RunId = CleanRunId(request.RunId)
            });
        }

        // 2) 같은 설비의 고장·PM 구간이 요청 안에서, 또는 DB의 기존 기록과 겹치는지 검사
        // 한 건 API와 같이 설비 잠금을 잡은 트랜잭션 안에서 검사하고 저장합니다.
        var equipmentIds = parsed.Select(item => item.EquipmentId).Distinct().ToList();
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await MaintenanceLock.AcquireAsync(database, equipmentIds, cancellationToken);
        }
        catch (Exception error) when (MaintenanceLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Failure or PM records of the same equipment are being saved by another request. Try again.");
        }

        var first = parsed.Min(item => item.StartedAt);
        var last = parsed.Max(item => item.EndedAt);
        var stored = await database.MaintenanceRecords.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.StartedAt < last && first < item.EndedAt)
            .Select(item => new { item.EquipmentId, item.StartedAt, item.EndedAt })
            .ToListAsync(cancellationToken);
        // 이벤트로 들어와 아직 끝나지 않은 정지와도 겹치면 안 됩니다. 겹치면 나중에 올 EquipmentUp을 저장할 수 없습니다.
        var openDowns = await database.LotEvents.AsNoTracking().Where(LotEvent.IsOpenDown)
            .Where(item => equipmentIds.Contains(item.EquipmentId!.Value) && item.OccurredAt < last)
            .Select(item => new Period(item.EquipmentId!.Value, item.OccurredAt, DateTimeOffset.MaxValue, null))
            .ToListAsync(cancellationToken);

        var periods = parsed.Select((item, index) => new Period(item.EquipmentId, item.StartedAt, item.EndedAt, index))
            .Concat(stored.Select(item => new Period(item.EquipmentId, item.StartedAt, item.EndedAt, null)))
            .Concat(openDowns);
        if (FirstOverlap(periods) is { } overlap)
        {
            return RecordError(overlap.Index, overlap.Other is { } other
                ? $"The period overlaps record {other} of the same equipment."
                : "The period overlaps another failure or PM record of this equipment.");
        }

        var result = await SaveAsync(parsed, cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return result;
    }

    // 구간을 설비별로 시작 시각 순으로 정렬해, 앞 구간들의 가장 늦은 끝 시각보다 일찍 시작하면 겹침으로 봅니다.
    // 끝 시각과 다음 시작 시각이 같은 것은 겹침이 아닙니다. 여러 겹침이 있으면 요청에서 가장 앞의 기록을 알립니다.
    internal static (int Index, int? Other)? FirstOverlap(IEnumerable<Period> periods)
    {
        (int Index, int? Other)? found = null;
        foreach (var group in periods.GroupBy(item => item.EquipmentId))
        {
            Period? latest = null;
            foreach (var current in group.OrderBy(item => item.StartedAt).ThenBy(item => item.EndedAt))
            {
                // 기존 기록끼리 겹친 경우(둘 다 Index 없음)는 이번 요청의 잘못이 아니므로 넘어갑니다.
                if (latest is { } previous && current.StartedAt < previous.EndedAt && (current.Index ?? previous.Index) is not null)
                {
                    // 둘 다 요청의 기록이면 요청에서 뒤에 있는 쪽을 틀린 기록으로 봅니다.
                    (int Index, int? Other) candidate = current.Index is { } a && previous.Index is { } b
                        ? (Math.Max(a, b), Math.Min(a, b))
                        : ((current.Index ?? previous.Index)!.Value, null);
                    if (found is null || candidate.Index < found.Value.Index)
                        found = candidate;
                }
                if (latest is null || current.EndedAt > latest.EndedAt)
                    latest = current;
            }
        }
        return found;
    }

    private async Task<Dictionary<string, int>> LoadEquipmentAsync(IEnumerable<string?> codes, CancellationToken cancellationToken)
    {
        var normalized = codes.Select(NormalizeCode).OfType<string>().Distinct().ToList();
        return await database.Equipment.AsNoTracking()
            .Where(item => normalized.Contains(item.Code))
            .ToDictionaryAsync(item => item.Code, item => item.Id, StringComparer.Ordinal, cancellationToken);
    }

    private static int? FindEquipment(Dictionary<string, int> equipment, string? code) =>
        NormalizeCode(code) is { } key && equipment.TryGetValue(key, out var id) ? id : null;

    // 설비 등록 API와 같이 코드는 대문자로 저장되어 있습니다 (시뮬레이션의 Photo-01 → PHOTO-01).
    internal static string? NormalizeCode(string? code) =>
        string.IsNullOrWhiteSpace(code) ? null : code.Trim().ToUpperInvariant();

    private static string? NoteError(string? note) =>
        note is { Length: > 200 } ? "'note' must be 200 characters or fewer." : null;

    private static string? CleanNote(string? note) => string.IsNullOrWhiteSpace(note) ? null : note.Trim();

    internal static string? CleanRunId(string? runId) => string.IsNullOrWhiteSpace(runId) ? null : runId.Trim();

    private async Task<ActionResult<ImportResponse>> SaveAsync<T>(List<T> items, CancellationToken cancellationToken) where T : class
    {
        // 수천 건을 추적할 때 변경 감지를 반복하지 않도록 끕니다. AddRange 후 한 번만 저장합니다.
        database.ChangeTracker.AutoDetectChangesEnabled = false;
        database.Set<T>().AddRange(items);
        try
        {
            await database.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            // 검사 후 저장 전에 다른 요청이 같은 설비·같은 시각 상태를 먼저 저장한 경우입니다.
            return Problem(statusCode: 409, title: "Another request recorded the same equipment and time while importing. Nothing was imported.");
        }
        return Ok(new ImportResponse(items.Count));
    }

    // 몇 번째 기록(0부터 셈)이 틀렸는지 ProblemDetails의 index로 알립니다.
    private ObjectResult RecordError(int index, string message) => RecordError(this, index, message);

    internal static ObjectResult RecordError(ControllerBase controller, int index, string message)
    {
        var problem = controller.ProblemDetailsFactory.CreateProblemDetails(controller.HttpContext, 400, $"Record {index} is invalid. Nothing was imported.", detail: message);
        problem.Extensions["index"] = index;
        return new ObjectResult(problem) { StatusCode = 400, ContentTypes = { "application/problem+json" } };
    }

}

// Index는 요청 안의 위치이고, 이미 저장된 구간이면 비어 있습니다.
internal sealed record Period(int EquipmentId, DateTimeOffset StartedAt, DateTimeOffset EndedAt, int? Index);

// 각 기록의 값은 컨트롤러에서 검사해 몇 번째 기록이 틀렸는지 알립니다.
public sealed record StateImportRequest(
    [Required, MinLength(1), MaxLength(ImportsController.MaxRecords)] List<StateImportRecord?>? Records,
    [AllowedValues(RecordSources.Manual, RecordSources.Simulation)] string Source = RecordSources.Manual,
    [StringLength(64)] string? RunId = null);

public sealed record StateImportRecord(string? EquipmentCode, string? State, DateTimeOffset? StartedAt, string? Note = null);

public sealed record MaintenanceImportRequest(
    [Required, MinLength(1), MaxLength(ImportsController.MaxRecords)] List<MaintenanceImportRecord?>? Records,
    [AllowedValues(RecordSources.Manual, RecordSources.Simulation)] string Source = RecordSources.Manual,
    [StringLength(64)] string? RunId = null);

public sealed record MaintenanceImportRecord(
    string? EquipmentCode, string? Kind, string? Cause, DateTimeOffset? StartedAt, DateTimeOffset? EndedAt, string? Note = null);

public sealed record ImportResponse(int Imported);
