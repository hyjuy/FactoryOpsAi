using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Spc;

[ApiController]
[Route("api/equipment/{equipmentId:int}/sensor-readings")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class SensorReadingsController(FactoryOpsDbContext database) : ControllerBase
{
    public const int DefaultPageSize = 1000;
    public const int MaxPageSize = 5000;

    // 측정 시각이 from 이상, to 미만인 값을 시각 순으로 페이지를 나눠 돌려줍니다.
    // parameter, runId를 생략하면 모든 항목, 모든 출처의 값을 돌려줍니다.
    [HttpGet]
    public async Task<ActionResult<PagedResponse<SensorReadingResponse>>> List(
        int equipmentId, string? parameter, DateTimeOffset? from, DateTimeOffset? to, string? runId,
        CancellationToken cancellationToken, int page = 1, int pageSize = DefaultPageSize)
    {
        if (from >= to)
            return Problem(statusCode: 400, title: "'from' must be earlier than 'to'.");
        if (Paging.Error(page, pageSize, MaxPageSize) is { } pagingError)
            return Problem(statusCode: 400, title: pagingError);
        if (parameter is not null && !SensorParameters.All.Contains(parameter))
            return Problem(statusCode: 400, title: $"'parameter' must be one of {string.Join(", ", SensorParameters.All)}.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        var query = database.SensorReadings.AsNoTracking().Where(item => item.EquipmentId == equipmentId);
        if (parameter is not null)
            query = query.Where(item => item.Parameter == parameter);
        if (from is { } start)
            query = query.Where(item => item.MeasuredAt >= start);
        if (to is { } end)
            query = query.Where(item => item.MeasuredAt < end);
        if (ImportsController.CleanRunId(runId) is { } run)
            query = query.Where(item => item.RunId == run);

        var total = await query.CountAsync(cancellationToken);
        var items = await query.OrderBy(item => item.MeasuredAt).ThenBy(item => item.Parameter).ThenBy(item => item.Id)
            .Skip((page - 1) * pageSize).Take(pageSize)
            .Select(item => new SensorReadingResponse(item.Id, item.EquipmentId, item.Parameter, item.Value, item.MeasuredAt, item.LotId, item.Source, item.RunId))
            .ToListAsync(cancellationToken);
        return new PagedResponse<SensorReadingResponse>(items, page, pageSize, total);
    }
}

public sealed record SensorReadingResponse(
    long Id, int EquipmentId, string Parameter, double Value, DateTimeOffset MeasuredAt, string? LotId, string Source, string? RunId);

// page는 1부터 셉니다. totalCount는 조건에 맞는 전체 건수입니다.
public sealed record PagedResponse<T>(List<T> Items, int Page, int PageSize, int TotalCount);

internal static class Paging
{
    public static string? Error(int page, int pageSize, int maxPageSize) =>
        page < 1 ? "'page' must be 1 or greater."
        : pageSize < 1 || pageSize > maxPageSize ? $"'pageSize' must be between 1 and {maxPageSize}."
        : null;
}
