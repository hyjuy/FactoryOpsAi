using System.ComponentModel.DataAnnotations;
using System.Globalization;
using System.Text.RegularExpressions;
using FactoryOps.Api.Data;
using FactoryOps.Api.Equipment;
using FactoryOps.Api.Holds;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using FactoryOps.Api.Maintenance;
using FactoryOps.Api.Spc;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Events;

[ApiController]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed partial class LotEventsController(FactoryOpsDbContext database) : ControllerBase
{
    // 로트 보류(LotHoldsController)도 이 잠금을 잡아, 보류와 TrackIn이 동시에 와도 차례로 처리합니다.
    internal const string LockResource = "LotEvents";

    // 요청 하나는 한 트랜잭션입니다. 이벤트와, Down/Up·TrackIn/Out에서 만든 고장·PM·상태 기록을 함께 저장하거나 함께 거부합니다.
    // 이벤트를 하나씩 순서대로 처리하므로 한 건씩 보내든 묶어 보내든 결과가 같습니다.
    [HttpPost("api/imports/lot-events")]
    [Authorize(Roles = AccessRoles.Administrator)]
    public async Task<ActionResult<LotEventImportResponse>> Import(LotEventImportRequest request, CancellationToken cancellationToken)
    {
        // 1) 각 이벤트의 값 검사
        var records = request.Records!;
        var codes = records.Select(item => ImportsController.NormalizeCode(item?.EquipmentCode)).OfType<string>().Distinct().ToList();
        var equipment = await database.Equipment.AsNoTracking().Where(item => codes.Contains(item.Code))
            .ToDictionaryAsync(item => item.Code, item => item.Id, StringComparer.Ordinal, cancellationToken);
        var parsed = new List<LotEvent>(records.Count);
        for (var index = 0; index < records.Count; index++)
        {
            var (item, error) = Parse(records[index], equipment);
            if (item is null)
                return RecordError(index, error!);
            parsed.Add(item);
        }

        // 2) 잠금. 로트만 있는 이벤트도 순서·중복을 검사하므로 이벤트 가져오기끼리는 모두 차례로 처리합니다.
        // shortcut: 이벤트 가져오기는 한 번에 요청 하나만 처리, 여러 실행을 동시에 보내야 하면 RunId별 잠금으로 바꿉니다.
        var equipmentIds = parsed.Select(item => item.EquipmentId).OfType<int>().Distinct().ToList();
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await EquipmentLock.AcquireAsync(database, LockResource, [0], cancellationToken);
            await MaintenanceLock.AcquireAsync(database, equipmentIds, cancellationToken);
        }
        catch (Exception error) when (EquipmentLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Events or maintenance records are being saved by another request. Try again.");
        }

        // 3) 이미 저장된 이벤트와 요청 안의 중복을 골라냅니다.
        var runIds = parsed.Select(item => item.RunId).Distinct().ToList();
        var eventIds = parsed.Select(item => item.EventId).Distinct().ToList();
        var known = (await database.LotEvents.AsNoTracking()
                .Where(item => runIds.Contains(item.RunId) && EF.Parameter(eventIds).Contains(item.EventId))
                .ToListAsync(cancellationToken))
            .ToDictionary(item => (Fold(item.RunId), Fold(item.EventId)));
        var added = new List<(int Index, LotEvent Item)>();
        for (var index = 0; index < parsed.Count; index++)
        {
            var item = parsed[index];
            if (known.TryAdd((Fold(item.RunId), Fold(item.EventId)), item))
                added.Add((index, item));
            else if (!SameContent(known[(Fold(item.RunId), Fold(item.EventId))], item))
                return RecordError(index, "The same runId and eventId already exists with different content.");
        }
        if (added.Count == 0)
            return Ok(new LotEventImportResponse(0, parsed.Count));

        // 4) 순서·상태·겹침 검사에 필요한 지금까지의 기록을 읽습니다.
        var lotIds = added.Select(item => item.Item.LotId).OfType<string>().Distinct().ToList();
        var lastByEquipment = await database.LotEvents
            .Where(item => runIds.Contains(item.RunId) && item.EquipmentId != null && equipmentIds.Contains(item.EquipmentId.Value))
            .GroupBy(item => new { item.RunId, item.EquipmentId })
            .Select(group => new { group.Key.RunId, EquipmentId = group.Key.EquipmentId!.Value, At = group.Max(item => item.OccurredAt) })
            .ToDictionaryAsync(item => (Fold(item.RunId), item.EquipmentId), item => item.At, cancellationToken);
        var lastByLot = await database.LotEvents
            .Where(item => runIds.Contains(item.RunId) && item.LotId != null && EF.Parameter(lotIds).Contains(item.LotId))
            .GroupBy(item => new { item.RunId, item.LotId })
            .Select(group => new { group.Key.RunId, group.Key.LotId, At = group.Max(item => item.OccurredAt) })
            .ToDictionaryAsync(item => (Fold(item.RunId), Fold(item.LotId!)), item => item.At, cancellationToken);
        // 멈췄거나 폐기된 로트와, 그 로트를 막기 시작하는 측정 시각
        var blockedLots = (await database.LotHolds
                .Where(item => runIds.Contains(item.RunId) && EF.Parameter(lotIds).Contains(item.LotId) && HoldStatuses.Blocking.Contains(item.Status))
                .Select(item => new { item.RunId, item.LotId, item.MeasuredAt })
                .ToListAsync(cancellationToken))
            .GroupBy(item => (Fold(item.RunId), Fold(item.LotId)))
            .ToDictionary(group => group.Key, group => group.Min(item => item.MeasuredAt));
        var openLots = (await database.LotEvents
                .Where(item => runIds.Contains(item.RunId) && item.EquipmentId != null && equipmentIds.Contains(item.EquipmentId.Value)
                    && (item.EventType == LotEventTypes.TrackIn || item.EventType == LotEventTypes.TrackOut))
                .GroupBy(item => new { item.RunId, item.EquipmentId, item.LotId })
                .Where(group => group.Sum(item => item.EventType == LotEventTypes.TrackIn ? 1 : -1) > 0)
                .Select(group => new { group.Key.RunId, EquipmentId = group.Key.EquipmentId!.Value, group.Key.LotId })
                .ToListAsync(cancellationToken))
            .Select(item => (Fold(item.RunId), item.EquipmentId, Fold(item.LotId!))).ToHashSet();
        // 다른 실행의 진행 중인 정지도 같은 설비의 정지 시간과 겹칠 수 있어 함께 읽습니다.
        var openDowns = await database.LotEvents.Where(LotEvent.IsOpenDown)
            .Where(item => equipmentIds.Contains(item.EquipmentId!.Value)).ToListAsync(cancellationToken);

        var first = added.Min(item => item.Item.OccurredAt);
        var last = added.Max(item => item.Item.OccurredAt);
        var firstPeriod = openDowns.Select(item => item.OccurredAt).Append(first).Min();
        var periods = (await database.MaintenanceRecords.AsNoTracking()
                .Where(item => equipmentIds.Contains(item.EquipmentId) && item.StartedAt <= last && firstPeriod < item.EndedAt)
                .Select(item => new Period(item.EquipmentId, item.StartedAt, item.EndedAt, null))
                .ToListAsync(cancellationToken));
        var states = await database.EquipmentStateEvents
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.StartedAt >= first && item.StartedAt <= last)
            .ToDictionaryAsync(item => (item.EquipmentId, item.StartedAt.UtcTicks), cancellationToken);

        // 5) 받은 순서대로 처리합니다.
        // 잠금 안에서 번호를 직접 매깁니다. DB가 매기는 번호는 한 번에 여러 건을 넣을 때 순서가 보장되지 않습니다.
        var nextId = await database.LotEvents.MaxAsync(item => (long?)item.Id, cancellationToken) ?? 0;
        foreach (var (index, item) in added)
        {
            item.Id = ++nextId;
            database.LotEvents.Add(item);
            var at = item.OccurredAt;
            var run = Fold(item.RunId);

            if (item.LotId is not null)
            {
                if (lastByLot.TryGetValue((run, Fold(item.LotId)), out var previousLot) && at < previousLot)
                    return RecordError(index, $"A later event of lot '{item.LotId}' is already stored ({previousLot:O}).");
                lastByLot[(run, Fold(item.LotId))] = at;
                if (item.EventType is LotEventTypes.TrackIn or LotEventTypes.LotCompleted
                    && blockedLots.TryGetValue((run, Fold(item.LotId)), out var blockedFrom) && at >= blockedFrom)
                    return RecordError(index, $"Lot '{item.LotId}' is on hold or scrapped since {blockedFrom:O}. {item.EventType} is not allowed.");
            }
            if (item.EquipmentId is not { } equipmentId)
                continue;

            var hasPrevious = lastByEquipment.TryGetValue((run, equipmentId), out var previous);
            if (hasPrevious && at < previous)
                return RecordError(index, $"A later event of this equipment is already stored ({previous:O}).");
            lastByEquipment[(run, equipmentId)] = at;

            var down = openDowns.Find(open => open.EquipmentId == equipmentId && Fold(open.RunId) == run);
            string? state = null; // 이 이벤트로 바뀐 E10 상태
            switch (item.EventType)
            {
                case LotEventTypes.TrackIn:
                    if (!openLots.Add((run, equipmentId, Fold(item.LotId!))))
                        return RecordError(index, "This lot is already tracked in on this equipment.");
                    // 정지 중에 온 TrackIn은 정지 시간을 자르지 않습니다. Up이 올 때 Productive가 됩니다.
                    if (down is null)
                        state = EquipmentStates.Productive;
                    break;
                case LotEventTypes.TrackOut:
                    if (!openLots.Remove((run, equipmentId, Fold(item.LotId!))))
                        return RecordError(index, "There is no open TrackIn of this lot on this equipment.");
                    if (down is null && !HasOpenLot())
                        state = EquipmentStates.Standby;
                    break;
                case LotEventTypes.EquipmentDown:
                    if (down is not null)
                        return RecordError(index, "This equipment already has an open EquipmentDown.");
                    if (Overlaps(at, at.AddTicks(1)))
                        return RecordError(index, "The equipment is already down in another failure or PM record.");
                    openDowns.Add(item);
                    state = item.MaintenanceKind == MaintenanceKinds.Failure ? EquipmentStates.UnscheduledDowntime : EquipmentStates.ScheduledDowntime;
                    break;
                case LotEventTypes.EquipmentUp:
                    if (down is null)
                        return RecordError(index, "There is no open EquipmentDown for this equipment.");
                    if (at <= down.OccurredAt)
                        return RecordError(index, "EquipmentUp must be later than its EquipmentDown.");
                    openDowns.Remove(down);
                    if (Overlaps(down.OccurredAt, at))
                        return RecordError(index, "The downtime overlaps another failure or PM record of this equipment.");
                    periods.Add(new Period(equipmentId, down.OccurredAt, at, null));
                    down.MaintenanceRecord = new MaintenanceRecord
                    {
                        EquipmentId = equipmentId,
                        Kind = down.MaintenanceKind!,
                        Cause = down.Cause,
                        StartedAt = down.OccurredAt,
                        EndedAt = at,
                        RecordedBy = item.RecordedBy,
                        Source = item.Source,
                        RunId = item.RunId
                    };
                    state = HasOpenLot() ? EquipmentStates.Productive : EquipmentStates.Standby;
                    break;
            }
            if (state is null)
                continue;

            // 같은 시각에 상태가 여러 번 바뀌면(TrackOut 직후 TrackIn) 마지막 상태만 남깁니다.
            // 그 밖에 이미 있는 같은 시각의 상태는 다른 기록이므로 덮어쓰지 않고 거부합니다.
            if (!states.TryGetValue((equipmentId, at.UtcTicks), out var row))
            {
                row = new EquipmentStateEvent
                {
                    EquipmentId = equipmentId,
                    State = state,
                    StartedAt = at,
                    RecordedBy = item.RecordedBy,
                    Source = item.Source,
                    RunId = item.RunId
                };
                states.Add((equipmentId, at.UtcTicks), row);
                database.EquipmentStateEvents.Add(row);
            }
            else if (hasPrevious && previous == at && row.Source == item.Source && Fold(row.RunId ?? "") == run)
                row.State = state;
            else
                return RecordError(index, "Another state is already recorded for this equipment at the same time.");

            bool HasOpenLot() => openLots.Any(open => open.Item1 == run && open.EquipmentId == equipmentId);
            bool Overlaps(DateTimeOffset start, DateTimeOffset end) => ImportsController.FirstOverlap(periods
                .Concat(openDowns.Select(open => new Period(open.EquipmentId!.Value, open.OccurredAt, DateTimeOffset.MaxValue, null)))
                .Where(period => period.EquipmentId == equipmentId)
                .Append(new Period(equipmentId, start, end, index))) is not null;
        }

        try
        {
            await database.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            // 검사 후 저장 전에 상태 기록 API가 같은 설비·같은 시각 상태를 먼저 저장한 경우입니다.
            return Problem(statusCode: 409, title: "Another request recorded the same equipment and time while importing. Nothing was imported.");
        }
        await transaction.CommitAsync(cancellationToken);
        return Ok(new LotEventImportResponse(added.Count, parsed.Count - added.Count));
    }

    // 시각 순, 같은 시각은 저장된 순서로 반환합니다.
    [HttpGet("api/lot-events")]
    public async Task<ActionResult<PagedResponse<LotEventResponse>>> List(
        string? runId, string? lotId, string? equipmentCode, CancellationToken cancellationToken, int page = 1, int pageSize = 1000)
    {
        if (Paging.Error(page, pageSize, SensorReadingsController.MaxPageSize) is { } pagingError)
            return Problem(statusCode: 400, title: pagingError);

        var query = database.LotEvents.AsNoTracking();
        if (runId is not null)
            query = query.Where(item => item.RunId == runId);
        if (lotId is not null)
            query = query.Where(item => item.LotId == lotId);
        if (ImportsController.NormalizeCode(equipmentCode) is { } code)
            query = query.Where(item => database.Equipment.Any(row => row.Id == item.EquipmentId && row.Code == code));

        var total = await query.CountAsync(cancellationToken);
        var items = await query.OrderBy(item => item.OccurredAt).ThenBy(item => item.Id)
            .Skip((page - 1) * pageSize).Take(pageSize)
            .Select(item => new LotEventResponse(item.RunId, item.EventId, item.OccurredAt,
                database.Equipment.Where(row => row.Id == item.EquipmentId).Select(row => row.Code).FirstOrDefault(),
                item.EventType, item.LotId, item.RecipeId, item.MaintenanceKind, item.Cause, item.MaintenanceRecordId, item.Source))
            .ToListAsync(cancellationToken);
        return new PagedResponse<LotEventResponse>(items, page, pageSize, total);
    }

    private (LotEvent? Item, string? Error) Parse(LotEventImportRecord? record, Dictionary<string, int> equipment)
    {
        if (record is null)
            return (null, "Record is empty.");
        // CSV에서 빈 칸으로 온 값은 없는 값으로 봅니다.
        static string? Clean(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();
        if (Clean(record.RunId) is not { Length: <= 64 } runId)
            return (null, "'runId' is required and must be 64 characters or fewer.");
        if (Clean(record.EventId) is not { Length: <= 64 } eventId)
            return (null, "'eventId' is required and must be 64 characters or fewer.");
        if (ParseTime(record.OccurredAt) is not { } occurredAt)
            return (null, "'occurredAt' must be an ISO 8601 time with an offset, such as 2026-01-01T00:00:00Z.");
        if (!LotEventTypes.All.Contains(record.EventType))
            return (null, $"'eventType' must be one of {string.Join(", ", LotEventTypes.All)}.");

        var type = record.EventType!;
        int? equipmentId = null;
        var code = ImportsController.NormalizeCode(record.EquipmentCode);
        if (LotEventTypes.LotOnly.Contains(type) != (code is null))
            return (null, code is null ? $"{type} needs 'equipmentCode'." : $"{type} has no 'equipmentCode'.");
        if (code is not null)
        {
            if (!equipment.TryGetValue(code, out var id))
                return (null, $"Unknown equipment code '{record.EquipmentCode}'.");
            equipmentId = id;
        }
        var lotId = Clean(record.LotId);
        if (LotEventTypes.EquipmentOnly.Contains(type) != (lotId is null))
            return (null, lotId is null ? $"{type} needs 'lotId'." : $"{type} has no 'lotId'.");
        var recipeId = Clean(record.RecipeId);
        if (lotId is { Length: > 64 } || recipeId is { Length: > 64 })
            return (null, "'lotId' and 'recipeId' must be 64 characters or fewer.");

        var kind = Clean(record.MaintenanceKind);
        var cause = Clean(record.Cause);
        if (type != LotEventTypes.EquipmentDown)
        {
            if (kind is not null || cause is not null)
                return (null, $"{type} has no 'maintenanceKind' or 'cause'.");
        }
        else if (kind is not (MaintenanceKinds.Failure or MaintenanceKinds.PreventiveMaintenance))
            return (null, $"EquipmentDown needs 'maintenanceKind', {MaintenanceKinds.Failure} or {MaintenanceKinds.PreventiveMaintenance}.");
        else if (kind == MaintenanceKinds.Failure && !FailureCauses.All.Contains(cause))
            return (null, $"A failure needs 'cause', one of {string.Join(", ", FailureCauses.All)}.");
        else if (kind == MaintenanceKinds.PreventiveMaintenance && cause is not null)
            return (null, "Preventive maintenance has no 'cause'.");

        return (new LotEvent
        {
            RunId = runId,
            EventId = eventId,
            OccurredAt = occurredAt,
            EventType = type,
            EquipmentId = equipmentId,
            LotId = lotId,
            RecipeId = recipeId,
            MaintenanceKind = kind,
            Cause = cause,
            RecordedBy = User.Identity!.Name!
        }, null);
    }

    // DateTimeOffset으로 바로 받으면 오프셋 없는 시각을 서버의 시간대로 읽으므로 글자를 직접 검사합니다. UTC로 돌려줍니다.
    internal static DateTimeOffset? ParseTime(string? text) =>
        text is not null && HasOffset().IsMatch(text)
            && DateTimeOffset.TryParseExact(text, "yyyy-MM-dd'T'HH:mm:ss.FFFFFFFK", CultureInfo.InvariantCulture, DateTimeStyles.None, out var time)
            ? time.ToUniversalTime() : null;

    // DB는 대소문자를 구분하지 않고 키를 비교하므로 코드에서도 같은 기준으로 비교합니다.
    private static string Fold(string value) => value.ToUpperInvariant();

    // 합의한 9개 값을 비교합니다. 설비 코드는 Id로, 시각은 UTC로 맞춘 뒤입니다.
    private static bool SameContent(LotEvent a, LotEvent b) =>
        (a.RunId, a.EventId, a.OccurredAt, a.EventType, a.EquipmentId, a.LotId, a.RecipeId, a.MaintenanceKind, a.Cause)
            .Equals((b.RunId, b.EventId, b.OccurredAt, b.EventType, b.EquipmentId, b.LotId, b.RecipeId, b.MaintenanceKind, b.Cause));

    [GeneratedRegex(@"(Z|[+-]\d{2}:\d{2})\z")]
    private static partial Regex HasOffset();

    private ObjectResult RecordError(int index, string message) => ImportsController.RecordError(this, index, message);
}

public sealed record LotEventImportRequest(
    [Required, MinLength(1), MaxLength(ImportsController.MaxRecords)] List<LotEventImportRecord?>? Records);

// 값은 컨트롤러에서 검사해 몇 번째 기록이 틀렸는지 알립니다.
public sealed record LotEventImportRecord(
    string? RunId, string? EventId, string? OccurredAt, string? EquipmentCode, string? EventType, string? LotId,
    string? RecipeId, string? MaintenanceKind, string? Cause);

public sealed record LotEventImportResponse(int Stored, int Duplicates);

public sealed record LotEventResponse(
    string RunId, string EventId, DateTimeOffset OccurredAt, string? EquipmentCode, string EventType, string? LotId,
    string? RecipeId, string? MaintenanceKind, string? Cause, long? MaintenanceRecordId, string Source);
