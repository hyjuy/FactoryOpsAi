using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Equipment;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Maintenance;

// 고장·PM 기록으로 기간 [from, to)의 MTBF와 MTTR을 계산합니다. 공식은 README에 있습니다.
[ApiController]
[Route("api/equipment")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class ReliabilityController(FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet("{equipmentId:int}/reliability")]
    public async Task<ActionResult<ReliabilityResponse>> ForEquipment(
        int equipmentId, [Required] DateTimeOffset? from, [Required] DateTimeOffset? to, CancellationToken cancellationToken)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        return await Calculate([equipmentId], equipmentId, null, from!.Value, to!.Value, cancellationToken);
    }

    [HttpGet("reliability")]
    public async Task<ActionResult<ReliabilityResponse>> ForGroup(
        [Required, AllowedValues(EquipmentGroups.Clean, EquipmentGroups.Deposition, EquipmentGroups.Photo, EquipmentGroups.Etch, EquipmentGroups.Metrology)] string type,
        [Required] DateTimeOffset? from, [Required] DateTimeOffset? to, CancellationToken cancellationToken)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");

        var equipmentIds = await database.Equipment.Where(item => item.Type == type).Select(item => item.Id).ToListAsync(cancellationToken);
        return await Calculate(equipmentIds, null, type, from!.Value, to!.Value, cancellationToken);
    }

    private async Task<ReliabilityResponse> Calculate(
        List<int> equipmentIds, int? equipmentId, string? type, DateTimeOffset from, DateTimeOffset to, CancellationToken cancellationToken)
    {
        from = from.ToUniversalTime();
        to = to.ToUniversalTime();

        // 기간과 조금이라도 겹치는 기록만 읽습니다.
        var records = await database.MaintenanceRecords.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.StartedAt < to && from < item.EndedAt)
            .ToListAsync(cancellationToken);

        double Clipped(MaintenanceRecord item) =>
            ((item.EndedAt < to ? item.EndedAt : to) - (item.StartedAt > from ? item.StartedAt : from)).TotalHours;

        var periodHours = (to - from).TotalHours * equipmentIds.Count;
        var failureDowntimeHours = records.Where(item => item.Kind == MaintenanceKinds.Failure).Sum(Clipped);
        var pmHours = records.Where(item => item.Kind == MaintenanceKinds.PreventiveMaintenance).Sum(Clipped);
        var operatingHours = periodHours - failureDowntimeHours - pmHours;

        // 기간 안에 시작한 고장만 센다. 수리 시간은 기간을 넘겨도 전체 길이를 쓴다.
        var failures = records.Where(item => item.Kind == MaintenanceKinds.Failure && item.StartedAt >= from).ToList();
        var repairHours = failures.Sum(item => (item.EndedAt - item.StartedAt).TotalHours);
        var count = failures.Count;

        var causes = failures.GroupBy(item => item.Cause!)
            .Select(group => new FailureCauseSummary(group.Key, group.Count(), group.Sum(item => (item.EndedAt - item.StartedAt).TotalHours)))
            .OrderByDescending(item => item.FailureCount).ThenByDescending(item => item.RepairHours).ThenBy(item => item.Cause)
            .ToList();

        return new ReliabilityResponse(
            equipmentId, type, equipmentIds.Count, from, to,
            periodHours, operatingHours, failureDowntimeHours, pmHours,
            count, repairHours,
            count == 0 ? null : operatingHours / count,
            count == 0 ? null : repairHours / count,
            causes);
    }
}

public sealed record ReliabilityResponse(
    int? EquipmentId, string? Type, int EquipmentCount, DateTimeOffset From, DateTimeOffset To,
    double PeriodHours, double OperatingHours, double FailureDowntimeHours, double PmHours,
    int FailureCount, double RepairHours, double? MtbfHours, double? MttrHours,
    List<FailureCauseSummary> FailuresByCause);

public sealed record FailureCauseSummary(string Cause, int FailureCount, double RepairHours);
