using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Spc;

// 알람 상태는 Open → Acknowledged → Closed 순서로만 바뀝니다. Open에서 바로 닫을 수도 있습니다.
[ApiController]
[Route("api/alarms")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class AlarmsController(FactoryOpsDbContext database) : ControllerBase
{
    public const int DefaultPageSize = 100;
    public const int MaxPageSize = 1000;

    // from, to는 위반 점의 측정 시각(measuredAt) 기준입니다. 최근 위반부터 돌려줍니다.
    [HttpGet]
    public async Task<ActionResult<PagedResponse<AlarmResponse>>> List(
        string? status, string? equipmentCode, DateTimeOffset? from, DateTimeOffset? to, string? runId,
        CancellationToken cancellationToken, int page = 1, int pageSize = DefaultPageSize)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (Paging.Error(page, pageSize, MaxPageSize) is { } pagingError)
            return Problem(statusCode: 400, title: pagingError);
        if (status is not null && !AlarmStatuses.All.Contains(status))
            return Problem(statusCode: 400, title: $"'status' must be one of {string.Join(", ", AlarmStatuses.All)}.");

        var query = from alarm in database.SpcAlarms.AsNoTracking()
                    join equipment in database.Equipment on alarm.EquipmentId equals equipment.Id
                    select new { alarm, equipment.Code };
        if (status is not null)
            query = query.Where(item => item.alarm.Status == status);
        if (ImportsController.NormalizeCode(equipmentCode) is { } code)
            query = query.Where(item => item.Code == code);
        if (from is { } start)
            query = query.Where(item => item.alarm.MeasuredAt >= start);
        if (to is { } end)
            query = query.Where(item => item.alarm.MeasuredAt < end);
        if (ImportsController.CleanRunId(runId) is { } run)
            query = query.Where(item => item.alarm.RunId == run);

        var total = await query.CountAsync(cancellationToken);
        var rows = await query.OrderByDescending(item => item.alarm.MeasuredAt).ThenByDescending(item => item.alarm.Id)
            .Skip((page - 1) * pageSize).Take(pageSize)
            .ToListAsync(cancellationToken);
        return new PagedResponse<AlarmResponse>(rows.Select(item => ToResponse(item.alarm, item.Code)).ToList(), page, pageSize, total);
    }

    [HttpPost("{id:long}/acknowledge")]
    [Authorize(Roles = AccessRoles.AlarmAcknowledgers)]
    public Task<ActionResult<AlarmResponse>> Acknowledge(long id, CancellationToken cancellationToken) =>
        ChangeAsync(id, alarm =>
        {
            if (alarm.Status != AlarmStatuses.Open)
                return $"Only an Open alarm can be acknowledged. This alarm is {alarm.Status}.";
            alarm.Status = AlarmStatuses.Acknowledged;
            alarm.AcknowledgedBy = User.Identity!.Name!;
            alarm.AcknowledgedAt = DateTimeOffset.UtcNow;
            return null;
        }, cancellationToken);

    [HttpPost("{id:long}/close")]
    [Authorize(Roles = AccessRoles.AlarmClosers)]
    public Task<ActionResult<AlarmResponse>> Close(long id, AlarmCloseRequest request, CancellationToken cancellationToken) =>
        ChangeAsync(id, alarm =>
        {
            if (alarm.Status == AlarmStatuses.Closed)
                return "The alarm is already closed.";
            alarm.Status = AlarmStatuses.Closed;
            alarm.ClosedBy = User.Identity!.Name!;
            alarm.ClosedAt = DateTimeOffset.UtcNow;
            alarm.Action = request.Action!.Trim();
            return null;
        }, cancellationToken);

    // 센서값 판정이 같은 Open 알람의 횟수를 늘리는 동안 상태가 바뀌지 않도록 같은 설비 잠금을 잡고 바꿉니다.
    // change가 오류 메시지를 돌려주면 409입니다.
    private async Task<ActionResult<AlarmResponse>> ChangeAsync(long id, Func<SpcAlarm, string?> change, CancellationToken cancellationToken)
    {
        var equipmentId = await database.SpcAlarms.Where(item => item.Id == id).Select(item => (int?)item.EquipmentId).SingleOrDefaultAsync(cancellationToken);
        if (equipmentId is null)
            return NotFound();

        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await EquipmentLock.AcquireAsync(database, SensorImportsController.LockResource, [equipmentId.Value], cancellationToken);
        }
        catch (Exception error) when (EquipmentLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Sensor readings of the same equipment are being imported. Try again.");
        }

        var alarm = await database.SpcAlarms.SingleAsync(item => item.Id == id, cancellationToken);
        if (change(alarm) is { } conflict)
            return Problem(statusCode: 409, title: conflict);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        var code = await database.Equipment.Where(item => item.Id == alarm.EquipmentId).Select(item => item.Code).SingleAsync(cancellationToken);
        return ToResponse(alarm, code);
    }

    private static AlarmResponse ToResponse(SpcAlarm alarm, string code) => new(
        alarm.Id, alarm.EquipmentId, code, alarm.Parameter, alarm.Rule, alarm.Value, alarm.MeasuredAt,
        alarm.LastValue, alarm.LastMeasuredAt, alarm.Occurrences, alarm.Status, alarm.CreatedAt,
        alarm.AcknowledgedBy, alarm.AcknowledgedAt, alarm.ClosedBy, alarm.ClosedAt, alarm.Action, alarm.Source, alarm.RunId);
}

public sealed record AlarmCloseRequest([Required(AllowEmptyStrings = false), StringLength(500)] string? Action);

public sealed record AlarmResponse(
    long Id, int EquipmentId, string EquipmentCode, string Parameter, string Rule, double Value, DateTimeOffset MeasuredAt,
    double LastValue, DateTimeOffset LastMeasuredAt, int Occurrences, string Status, DateTimeOffset CreatedAt,
    string? AcknowledgedBy, DateTimeOffset? AcknowledgedAt, string? ClosedBy, DateTimeOffset? ClosedAt, string? Action,
    string Source, string? RunId);
