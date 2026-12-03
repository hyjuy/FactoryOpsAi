using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Equipment;

// 상태 기록으로 기간 [from, to)의 설비별 E10 상태 시간, 가용률, 가동률을 계산합니다. 공식은 README에 있습니다.
[ApiController]
[Route("api/equipment/state-summary")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class StateSummaryController(FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<StateSummaryResponse>> Get(
        string? type, [Required] DateTimeOffset? from, [Required] DateTimeOffset? to, string? runId, CancellationToken cancellationToken)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (type is not null && !EquipmentGroups.All.Contains(type))
            return Problem(statusCode: 400, title: $"'type' must be one of {string.Join(", ", EquipmentGroups.All)}.");

        var start = from!.Value.ToUniversalTime();
        var end = to!.Value.ToUniversalTime();
        runId = string.IsNullOrWhiteSpace(runId) ? null : runId.Trim();

        var equipmentQuery = database.Equipment.AsNoTracking();
        if (type is not null)
            equipmentQuery = equipmentQuery.Where(item => item.Type == type);
        var equipment = await equipmentQuery.OrderBy(item => item.Code)
            .Select(item => new { item.Id, item.Code, item.Type })
            .ToListAsync(cancellationToken);
        var equipmentIds = equipment.Select(item => item.Id).ToList();

        // runId를 주면 그 묶음의 기록만, 생략하면 RunId가 없는 기록(사람이 직접 기록한 값 등)만 씁니다.
        // 여러 시뮬레이션 실행이나 실제 기록이 섞여 상태 시간이 두 번 계산되지 않게 하기 위해서입니다.
        var events = database.EquipmentStateEvents.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.RunId == runId);

        // 기간 안의 기록과, 기간 시작 시점의 상태를 정하는 설비별 직전 기록 하나를 함께 읽습니다.
        var rows = await events
            .Where(item => (item.StartedAt >= start && item.StartedAt < end) ||
                item.StartedAt == events.Where(other => other.EquipmentId == item.EquipmentId && other.StartedAt < start).Max(other => (DateTimeOffset?)other.StartedAt))
            .Select(item => new { item.EquipmentId, item.State, item.StartedAt })
            .ToListAsync(cancellationToken);
        var byEquipment = rows.ToLookup(item => item.EquipmentId);

        var summaries = equipment.Select(item =>
        {
            var hours = EquipmentStates.All.ToDictionary(state => state, _ => 0.0);
            var timeline = byEquipment[item.Id].OrderBy(row => row.StartedAt).ToList();

            // 한 상태는 다음 기록 시각(없으면 to)까지 이어지고, 기간 밖 부분은 잘라냅니다.
            for (var index = 0; index < timeline.Count; index++)
            {
                var segmentStart = timeline[index].StartedAt > start ? timeline[index].StartedAt : start;
                var segmentEnd = index + 1 < timeline.Count ? timeline[index + 1].StartedAt : end;
                hours[timeline[index].State] += (segmentEnd - segmentStart).TotalHours;
            }

            var periodHours = (end - start).TotalHours;
            var recordedHours = hours.Values.Sum();
            return Summarize(item.Id, item.Code, item.Type, hours, periodHours - recordedHours);
        }).ToList();

        return new StateSummaryResponse(type, start, end, runId, summaries);
    }

    // SEMI E10 정의: 운영 시간 = 전체 시간 − 비계획 시간(NonScheduled), 가동 가능 시간(uptime) = 생산 + 대기 + 엔지니어링
    // 가용률(operational availability) = uptime ÷ 운영 시간, 가동률(operational utilization) = 생산 시간 ÷ 운영 시간
    // 기록이 없는 시간은 어느 상태인지 모르므로 전체 시간에서 뺍니다.
    private static EquipmentStateSummary Summarize(int equipmentId, string code, string type, Dictionary<string, double> hours, double noDataHours)
    {
        var operationsHours = hours.Values.Sum() - hours[EquipmentStates.NonScheduled];
        var uptimeHours = hours[EquipmentStates.Productive] + hours[EquipmentStates.Standby] + hours[EquipmentStates.Engineering];
        return new EquipmentStateSummary(
            equipmentId, code, type, hours, noDataHours, operationsHours, uptimeHours,
            operationsHours > 0 ? uptimeHours / operationsHours : null,
            operationsHours > 0 ? hours[EquipmentStates.Productive] / operationsHours : null);
    }
}

public sealed record StateSummaryResponse(string? Type, DateTimeOffset From, DateTimeOffset To, string? RunId, List<EquipmentStateSummary> Equipment);

public sealed record EquipmentStateSummary(
    int EquipmentId, string Code, string Type, Dictionary<string, double> HoursByState, double NoDataHours,
    double OperationsHours, double UptimeHours, double? Availability, double? Utilization);
