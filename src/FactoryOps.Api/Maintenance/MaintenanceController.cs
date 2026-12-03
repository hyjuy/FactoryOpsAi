using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Maintenance;

[ApiController]
[Route("api/equipment/{equipmentId:int}")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class MaintenanceController(FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet("failures")]
    public Task<ActionResult<List<MaintenanceResponse>>> ListFailures(
        int equipmentId, DateTimeOffset? from, DateTimeOffset? to, CancellationToken cancellationToken) =>
        List(equipmentId, MaintenanceKinds.Failure, from, to, cancellationToken);

    [HttpPost("failures")]
    [Authorize(Roles = AccessRoles.MaintenanceRecorders)]
    public Task<ActionResult<MaintenanceResponse>> RecordFailure(
        int equipmentId, FailureRequest request, CancellationToken cancellationToken) =>
        Record(equipmentId, MaintenanceKinds.Failure, request.Cause, request.StartedAt!.Value, request.EndedAt!.Value, request.Note, "failures", cancellationToken);

    [HttpGet("preventive-maintenance")]
    public Task<ActionResult<List<MaintenanceResponse>>> ListPreventiveMaintenance(
        int equipmentId, DateTimeOffset? from, DateTimeOffset? to, CancellationToken cancellationToken) =>
        List(equipmentId, MaintenanceKinds.PreventiveMaintenance, from, to, cancellationToken);

    [HttpPost("preventive-maintenance")]
    [Authorize(Roles = AccessRoles.MaintenanceRecorders)]
    public Task<ActionResult<MaintenanceResponse>> RecordPreventiveMaintenance(
        int equipmentId, PreventiveMaintenanceRequest request, CancellationToken cancellationToken) =>
        Record(equipmentId, MaintenanceKinds.PreventiveMaintenance, null, request.StartedAt!.Value, request.EndedAt!.Value, request.Note, "preventive-maintenance", cancellationToken);

    // from 이상, to 미만에 시작한 기록을 시작 시각 순으로 반환합니다.
    private async Task<ActionResult<List<MaintenanceResponse>>> List(
        int equipmentId, string kind, DateTimeOffset? from, DateTimeOffset? to, CancellationToken cancellationToken)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        var query = database.MaintenanceRecords.AsNoTracking()
            .Where(item => item.EquipmentId == equipmentId && item.Kind == kind);
        if (from is { } start)
            query = query.Where(item => item.StartedAt >= start);
        if (to is { } end)
            query = query.Where(item => item.StartedAt < end);

        var records = await query.OrderBy(item => item.StartedAt).ToListAsync(cancellationToken);
        return records.Select(MaintenanceResponse.From).ToList();
    }

    private async Task<ActionResult<MaintenanceResponse>> Record(
        int equipmentId, string kind, string? cause, DateTimeOffset startedAt, DateTimeOffset endedAt, string? note,
        string route, CancellationToken cancellationToken)
    {
        if (endedAt <= startedAt)
            return Problem(statusCode: 400, title: "'endedAt' must be later than 'startedAt'.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        // 같은 설비의 고장·PM 시간이 겹치면 정지 시간이 두 번 계산되므로 거절합니다.
        // 검사와 저장 사이에 같은 설비의 다른 기록이 끼어들지 않도록 설비 잠금을 잡은 트랜잭션 안에서 처리합니다.
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await MaintenanceLock.AcquireAsync(database, [equipmentId], cancellationToken);
        }
        catch (Exception error) when (MaintenanceLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Another failure or PM record of this equipment is being saved. Try again.");
        }

        var overlaps = await database.MaintenanceRecords.AnyAsync(
            item => item.EquipmentId == equipmentId && item.StartedAt < endedAt && startedAt < item.EndedAt, cancellationToken);
        if (overlaps)
            return Problem(statusCode: 409, title: "The period overlaps another failure or PM record of this equipment.");

        var record = new MaintenanceRecord
        {
            EquipmentId = equipmentId,
            Kind = kind,
            Cause = cause,
            StartedAt = startedAt.ToUniversalTime(),
            EndedAt = endedAt.ToUniversalTime(),
            Note = string.IsNullOrWhiteSpace(note) ? null : note.Trim(),
            RecordedBy = User.Identity!.Name!
        };
        database.MaintenanceRecords.Add(record);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        return Created($"/api/equipment/{equipmentId}/{route}", MaintenanceResponse.From(record));
    }
}

public sealed record FailureRequest(
    [Required, AllowedValues(FailureCauses.Mechanical, FailureCauses.Electrical, FailureCauses.Vacuum, FailureCauses.Process,
        FailureCauses.Transfer, FailureCauses.Software, FailureCauses.Other)] string Cause,
    [Required] DateTimeOffset? StartedAt,
    [Required] DateTimeOffset? EndedAt,
    [StringLength(200)] string? Note = null);

public sealed record PreventiveMaintenanceRequest(
    [Required] DateTimeOffset? StartedAt,
    [Required] DateTimeOffset? EndedAt,
    [StringLength(200)] string? Note = null);

public sealed record MaintenanceResponse(
    long Id, int EquipmentId, string Kind, string? Cause, DateTimeOffset StartedAt, DateTimeOffset EndedAt,
    double DurationHours, string? Note, string RecordedBy, string Source, string? RunId)
{
    public static MaintenanceResponse From(MaintenanceRecord item) => new(
        item.Id, item.EquipmentId, item.Kind, item.Cause, item.StartedAt, item.EndedAt,
        (item.EndedAt - item.StartedAt).TotalHours, item.Note, item.RecordedBy, item.Source, item.RunId);
}
