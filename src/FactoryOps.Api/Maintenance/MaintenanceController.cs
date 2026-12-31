using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Events;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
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
            item => item.EquipmentId == equipmentId && item.StartedAt < endedAt && startedAt < item.EndedAt, cancellationToken)
            // 이벤트로 들어와 아직 끝나지 않은 정지
            || await database.LotEvents.Where(LotEvent.IsOpenDown).AnyAsync(item => item.EquipmentId == equipmentId && item.OccurredAt < endedAt, cancellationToken);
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

    [HttpGet("failures/{failureId:long}/phases")]
    public async Task<ActionResult<List<FailurePhaseResponse>>> ListPhases(int equipmentId, long failureId, CancellationToken cancellationToken)
    {
        if (await FindFailure(equipmentId, failureId, cancellationToken) is null)
            return NotFound();
        return await database.FailurePhases.AsNoTracking().Where(item => item.MaintenanceRecordId == failureId).OrderBy(item => item.StartedAt)
            .Select(item => new FailurePhaseResponse(item.Phase, item.StartedAt, item.EndedAt, item.Assumed))
            .ToListAsync(cancellationToken);
    }

    // 고장 한 건의 하위 구간 전체를 한 번에 저장합니다. 저장된 구간은 바꾸지 않습니다.
    [HttpPost("failures/{failureId:long}/phases")]
    [Authorize(Roles = AccessRoles.MaintenanceRecorders)]
    public async Task<ActionResult<List<FailurePhaseResponse>>> RecordPhases(
        int equipmentId, long failureId, FailurePhasesRequest request, CancellationToken cancellationToken)
    {
        if (await FindFailure(equipmentId, failureId, cancellationToken) is not { } failure)
            return NotFound();

        // 초 단위로 자른 경계를 앞뒤 구간이 함께 쓰므로 허용 오차 없이 이어져야 합니다. 그러면 합은 고장 시간과 항상 같습니다.
        var records = request.Phases!;
        var parsed = new List<FailurePhase>(records.Count);
        var expectedStart = failure.StartedAt;
        var lastOrder = -1;
        for (var index = 0; index < records.Count; index++)
        {
            var record = records[index];
            var order = Array.IndexOf(FailurePhases.All, record?.Phase);
            if (record is null || order < 0)
                return PhaseError(index, $"'phase' must be one of {string.Join(", ", FailurePhases.All)}.");
            if (order <= lastOrder)
                return PhaseError(index, $"Phases must appear once, in this order: {string.Join(", ", FailurePhases.All)}.");
            if (record.StartedAt is not { } startedAt || record.EndedAt is not { } endedAt || record.Assumed is not { } assumed)
                return PhaseError(index, "'startedAt', 'endedAt' and 'assumed' are required.");
            if (startedAt != expectedStart)
                return PhaseError(index, $"The phase must start at {expectedStart:O}, where the failure or the previous phase leaves off.");
            if (endedAt <= startedAt)
                return PhaseError(index, "'endedAt' must be later than 'startedAt'.");
            if (index == records.Count - 1 && endedAt != failure.EndedAt)
                return PhaseError(index, $"The last phase must end with the failure at {failure.EndedAt:O}.");
            parsed.Add(new FailurePhase
            {
                MaintenanceRecordId = failureId,
                Phase = record.Phase!,
                StartedAt = startedAt.ToUniversalTime(),
                EndedAt = endedAt.ToUniversalTime(),
                Assumed = assumed
            });
            expectedStart = endedAt;
            lastOrder = order;
        }

        // 같은 고장에 동시에 들어온 요청이 서로 다른 구간을 섞어 저장하지 못하게 설비 잠금 안에서 검사합니다.
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await MaintenanceLock.AcquireAsync(database, [equipmentId], cancellationToken);
        }
        catch (Exception error) when (MaintenanceLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Another failure or PM record of this equipment is being saved. Try again.");
        }
        if (await database.FailurePhases.AnyAsync(item => item.MaintenanceRecordId == failureId, cancellationToken))
            return Problem(statusCode: 409, title: "Phases of this failure are already recorded.");

        database.FailurePhases.AddRange(parsed);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return Created($"/api/equipment/{equipmentId}/failures/{failureId}/phases",
            parsed.Select(item => new FailurePhaseResponse(item.Phase, item.StartedAt, item.EndedAt, item.Assumed)).ToList());
    }

    private Task<MaintenanceRecord?> FindFailure(int equipmentId, long failureId, CancellationToken cancellationToken) =>
        database.MaintenanceRecords.AsNoTracking().SingleOrDefaultAsync(
            item => item.Id == failureId && item.EquipmentId == equipmentId && item.Kind == MaintenanceKinds.Failure, cancellationToken);

    private ObjectResult PhaseError(int index, string message) => ImportsController.RecordError(this, index, message);
}

public sealed record FailurePhasesRequest([Required, MinLength(1)] List<FailurePhaseRecord?>? Phases);

// Assumed는 필수입니다. 가정한 구간인지 잰 구간인지 보내는 쪽이 반드시 밝혀야 합니다.
public sealed record FailurePhaseRecord(string? Phase, DateTimeOffset? StartedAt, DateTimeOffset? EndedAt, bool? Assumed);

public sealed record FailurePhaseResponse(string Phase, DateTimeOffset StartedAt, DateTimeOffset EndedAt, bool Assumed)
{
    public double DurationHours => (EndedAt - StartedAt).TotalHours;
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
