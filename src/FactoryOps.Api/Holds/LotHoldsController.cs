using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Events;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using FactoryOps.Api.Spc;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Holds;

[ApiController]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class LotHoldsController(FactoryOpsDbContext database) : ControllerBase
{
    // 첫 측정값을 판정합니다. 관리 한계 안이면 저장하지 않고 결과만 돌려주고, 벗어나면 로트를 멈춥니다.
    [HttpPost("api/lot-measurements")]
    [Authorize(Roles = AccessRoles.StateRecorders)]
    public async Task<ActionResult<LotMeasurementResponse>> Measure(LotMeasurementRequest request, CancellationToken cancellationToken)
    {
        if (!double.IsFinite(request.Value!.Value))
            return Problem(statusCode: 400, title: "'value' must be a finite number.");
        if (LotEventsController.ParseTime(request.MeasuredAt) is not { } measuredAt)
            return Problem(statusCode: 400, title: "'measuredAt' must be an ISO 8601 time with an offset, such as 2026-01-01T00:00:00Z.");
        var code = ImportsController.NormalizeCode(request.EquipmentCode);
        var equipmentId = await database.Equipment.Where(item => item.Code == code).Select(item => (int?)item.Id).SingleOrDefaultAsync(cancellationToken);
        if (equipmentId is null)
            return Problem(statusCode: 400, title: $"Unknown equipment code '{request.EquipmentCode}'.");
        var parameter = request.Parameter!.Trim();
        var limit = await database.ProductLimits.AsNoTracking().SingleOrDefaultAsync(item => item.Parameter == parameter, cancellationToken);
        if (limit is null)
            return Problem(statusCode: 400, title: $"No product limit is set for parameter '{request.Parameter}'.");
        if (HoldRules.IsWithin(request.Value.Value, limit.ControlLower, limit.ControlUpper))
            return new LotMeasurementResponse(true, null);

        var hold = new LotHold
        {
            RunId = request.RunId!.Trim(),
            LotId = request.LotId!.Trim(),
            EquipmentId = equipmentId.Value,
            Parameter = limit.Parameter,
            FirstValue = request.Value.Value,
            MeasuredAt = measuredAt,
            ControlLower = limit.ControlLower,
            ControlUpper = limit.ControlUpper,
            SpecLower = limit.SpecLower,
            SpecUpper = limit.SpecUpper,
            AgreeWithin = limit.AgreeWithin,
            HeldBy = User.Identity!.Name!,
            HeldAt = DateTimeOffset.UtcNow
        };
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        if (await LockAsync(cancellationToken) is { } busy)
            return busy;
        var openId = await database.LotHolds
            .Where(item => item.RunId == hold.RunId && item.LotId == hold.LotId && item.Parameter == hold.Parameter && HoldStatuses.Open.Contains(item.Status))
            .Select(item => (long?)item.Id).SingleOrDefaultAsync(cancellationToken);
        if (openId is not null)
            return Problem(statusCode: 409, title: $"This lot already has an open hold ({openId}) for the same parameter. This measurement was not saved. Send it again after that hold is decided.");
        database.LotHolds.Add(hold);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return new LotMeasurementResponse(false, ToResponse(hold, code!));
    }

    // 최근 보류부터 돌려줍니다.
    [HttpGet("api/lot-holds")]
    public async Task<ActionResult<PagedResponse<LotHoldResponse>>> List(
        string? status, string? runId, string? lotId, CancellationToken cancellationToken, int page = 1, int pageSize = AlarmsController.DefaultPageSize)
    {
        if (Paging.Error(page, pageSize, AlarmsController.MaxPageSize) is { } pagingError)
            return Problem(statusCode: 400, title: pagingError);
        if (status is not null && !HoldStatuses.All.Contains(status))
            return Problem(statusCode: 400, title: $"'status' must be one of {string.Join(", ", HoldStatuses.All)}.");

        var query = from hold in database.LotHolds.AsNoTracking()
                    join equipment in database.Equipment on hold.EquipmentId equals equipment.Id
                    select new { hold, equipment.Code };
        if (status is not null)
            query = query.Where(item => item.hold.Status == status);
        if (runId is not null)
            query = query.Where(item => item.hold.RunId == runId);
        if (lotId is not null)
            query = query.Where(item => item.hold.LotId == lotId);

        var total = await query.CountAsync(cancellationToken);
        var rows = await query.OrderByDescending(item => item.hold.Id).Skip((page - 1) * pageSize).Take(pageSize).ToListAsync(cancellationToken);
        return new PagedResponse<LotHoldResponse>(rows.Select(item => ToResponse(item.hold, item.Code)).ToList(), page, pageSize, total);
    }

    [HttpPost("api/lot-holds/{id:long}/remeasure")]
    [Authorize(Roles = AccessRoles.StateRecorders)]
    public async Task<ActionResult<LotHoldResponse>> Remeasure(long id, RemeasureRequest request, CancellationToken cancellationToken)
    {
        if (!double.IsFinite(request.Value!.Value))
            return Problem(statusCode: 400, title: "'value' must be a finite number.");
        return await ChangeAsync(id, hold => hold.Remeasure(request.Value.Value, User.Identity!.Name!, DateTimeOffset.UtcNow), cancellationToken);
    }

    [HttpPost("api/lot-holds/{id:long}/record")]
    [Authorize(Roles = AccessRoles.MaintenanceTechnician)]
    public Task<ActionResult<LotHoldResponse>> Record(long id, HoldRecordRequest request, CancellationToken cancellationToken) =>
        ChangeAsync(id, hold => hold.Record(request.Cause!.Trim(), request.Action!.Trim(), User.Identity!.Name!, DateTimeOffset.UtcNow), cancellationToken);

    [HttpPost("api/lot-holds/{id:long}/decide")]
    [Authorize(Roles = AccessRoles.ProductionManager)]
    public Task<ActionResult<LotHoldResponse>> Decide(long id, HoldDecisionRequest request, CancellationToken cancellationToken) =>
        ChangeAsync(id, hold => hold.Decide(request.Decision!, User.Identity!.Name!, DateTimeOffset.UtcNow), cancellationToken);

    // change가 이유를 돌려주면 409입니다.
    private async Task<ActionResult<LotHoldResponse>> ChangeAsync(long id, Func<LotHold, string?> change, CancellationToken cancellationToken)
    {
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        if (await LockAsync(cancellationToken) is { } busy)
            return busy;
        var hold = await database.LotHolds.SingleOrDefaultAsync(item => item.Id == id, cancellationToken);
        if (hold is null)
            return NotFound();
        if (change(hold) is { } conflict)
            return Problem(statusCode: 409, title: conflict);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        var code = await database.Equipment.Where(item => item.Id == hold.EquipmentId).Select(item => item.Code).SingleAsync(cancellationToken);
        return ToResponse(hold, code);
    }

    // 이벤트 가져오기와 같은 잠금입니다. 보류를 만드는 동안 같은 로트의 TrackIn이 빠져나가지 못합니다.
    private async Task<ObjectResult?> LockAsync(CancellationToken cancellationToken)
    {
        try
        {
            await EquipmentLock.AcquireAsync(database, LotEventsController.LockResource, [0], cancellationToken);
            return null;
        }
        catch (Exception error) when (EquipmentLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Lot events or holds are being saved by another request. Try again.");
        }
    }

    private static LotHoldResponse ToResponse(LotHold hold, string code) => new(
        hold.Id, hold.RunId, hold.LotId, code, hold.Parameter, hold.Status, hold.FirstValue, hold.MeasuredAt,
        hold.ControlLower, hold.ControlUpper, hold.SpecLower, hold.SpecUpper, hold.AgreeWithin, hold.HeldBy, hold.HeldAt,
        hold.RemeasuredValue, hold.JudgedValue, hold.JudgedInSpec, hold.RemeasuredBy, hold.RemeasuredAt,
        hold.Cause, hold.Action, hold.RecordedBy, hold.RecordedAt, hold.DecidedBy, hold.DecidedAt);
}

// measuredAt은 이벤트처럼 글자로 받아 시간대가 없는 시각을 거부합니다.
public sealed record LotMeasurementRequest(
    [Required, StringLength(64)] string? RunId, [Required, StringLength(64)] string? LotId, [Required] string? EquipmentCode,
    [Required, StringLength(64)] string? Parameter, [Required] double? Value, [Required] string? MeasuredAt);

public sealed record LotMeasurementResponse(bool InControl, LotHoldResponse? Hold);

public sealed record RemeasureRequest([Required] double? Value);

public sealed record HoldRecordRequest([Required, StringLength(500)] string? Cause, [Required, StringLength(500)] string? Action);

public sealed record HoldDecisionRequest(
    [Required, AllowedValues(HoldStatuses.Released, HoldStatuses.Rework, HoldStatuses.Scrapped)] string? Decision);

public sealed record LotHoldResponse(
    long Id, string RunId, string LotId, string EquipmentCode, string Parameter, string Status, double FirstValue, DateTimeOffset MeasuredAt,
    double ControlLower, double ControlUpper, double SpecLower, double SpecUpper, double AgreeWithin, string HeldBy, DateTimeOffset HeldAt,
    double? RemeasuredValue, double? JudgedValue, bool? JudgedInSpec, string? RemeasuredBy, DateTimeOffset? RemeasuredAt,
    string? Cause, string? Action, string? RecordedBy, DateTimeOffset? RecordedAt, string? DecidedBy, DateTimeOffset? DecidedAt);
