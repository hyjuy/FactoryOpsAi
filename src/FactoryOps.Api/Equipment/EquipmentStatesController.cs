using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Equipment;

[ApiController]
[Route("api/equipment/{equipmentId:int}/states")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class EquipmentStatesController(FactoryOpsDbContext database) : ControllerBase
{
    // from 이상, to 미만인 기록을 시각 순으로 반환합니다. 둘 다 생략할 수 있습니다.
    [HttpGet]
    public async Task<ActionResult<List<EquipmentStateResponse>>> List(
        int equipmentId, DateTimeOffset? from, DateTimeOffset? to, CancellationToken cancellationToken)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        var query = database.EquipmentStateEvents.AsNoTracking().Where(item => item.EquipmentId == equipmentId);
        if (from is { } start)
            query = query.Where(item => item.StartedAt >= start);
        if (to is { } end)
            query = query.Where(item => item.StartedAt < end);

        return await query.OrderBy(item => item.StartedAt)
            .Select(item => new EquipmentStateResponse(item.Id, item.EquipmentId, item.State, item.StartedAt, item.Note, item.RecordedBy, item.Source, item.RunId))
            .ToListAsync(cancellationToken);
    }

    [HttpPost]
    [Authorize(Roles = AccessRoles.StateRecorders)]
    public async Task<ActionResult<EquipmentStateResponse>> Record(
        int equipmentId, EquipmentStateRequest request, CancellationToken cancellationToken)
    {
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        var item = new EquipmentStateEvent
        {
            EquipmentId = equipmentId,
            State = request.State,
            StartedAt = request.StartedAt!.Value.ToUniversalTime(),
            Note = string.IsNullOrWhiteSpace(request.Note) ? null : request.Note.Trim(),
            RecordedBy = User.Identity!.Name!
        };
        database.EquipmentStateEvents.Add(item);
        try
        {
            await database.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            return Problem(statusCode: 409, title: "A state change is already recorded for this equipment at the same time.");
        }

        var response = new EquipmentStateResponse(item.Id, item.EquipmentId, item.State, item.StartedAt, item.Note, item.RecordedBy, item.Source, item.RunId);
        return Created($"/api/equipment/{equipmentId}/states", response);
    }
}

public sealed record EquipmentStateRequest(
    [Required, AllowedValues(EquipmentStates.Productive, EquipmentStates.Standby, EquipmentStates.Engineering,
        EquipmentStates.ScheduledDowntime, EquipmentStates.UnscheduledDowntime, EquipmentStates.NonScheduled)] string State,
    [Required] DateTimeOffset? StartedAt,
    [StringLength(200)] string? Note = null);

// Source는 Manual 또는 Simulation, RunId는 대량 가져오기 때 지정한 묶음 이름입니다.
public sealed record EquipmentStateResponse(
    long Id, int EquipmentId, string State, DateTimeOffset StartedAt, string? Note, string RecordedBy, string Source, string? RunId);
