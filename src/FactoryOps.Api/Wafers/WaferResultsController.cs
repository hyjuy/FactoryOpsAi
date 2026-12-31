using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Equipment;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using FactoryOps.Api.Spc;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Wafers;

[ApiController]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class WaferResultsController(FactoryOpsDbContext database) : ControllerBase
{
    private const int MaxWaferNo = 25;

    // 요청 하나는 한 트랜잭션입니다. 한 건이라도 틀리거나 이미 있으면 아무것도 저장하지 않습니다.
    [HttpPost("api/imports/wafer-results")]
    [Authorize(Roles = AccessRoles.Administrator)]
    public async Task<ActionResult<WaferImportResponse>> Import(WaferImportRequest request, CancellationToken cancellationToken)
    {
        var records = request.Records!;
        var runId = request.RunId!.Trim();
        var allowed = WaferParameters.BySource[request.Source!];
        var codes = records.Select(item => ImportsController.NormalizeCode(item?.EquipmentCode)).OfType<string>().Distinct().ToList();
        var equipment = await database.Equipment.AsNoTracking()
            .Where(item => codes.Contains(item.Code) && item.Type == EquipmentGroups.Etch)
            .ToDictionaryAsync(item => item.Code, item => item.Id, StringComparer.Ordinal, cancellationToken);

        var parsed = new List<WaferResult>(records.Count);
        for (var index = 0; index < records.Count; index++)
        {
            var record = records[index];
            if (record is null)
                return RecordError(index, "Record is empty.");
            if (ImportsController.NormalizeCode(record.EquipmentCode) is not { } code || !equipment.TryGetValue(code, out var equipmentId))
                return RecordError(index, $"Unknown Etch equipment code '{record.EquipmentCode}'.");
            if (string.IsNullOrWhiteSpace(record.LotId) || record.LotId.Length > 64)
                return RecordError(index, "'lotId' is required and must be 64 characters or fewer.");
            if (record.WaferNo is not (>= 1 and <= MaxWaferNo))
                return RecordError(index, $"'waferNo' must be between 1 and {MaxWaferNo}.");
            if (string.IsNullOrWhiteSpace(record.Recipe) || record.Recipe.Length > 64)
                return RecordError(index, "'recipe' is required and must be 64 characters or fewer.");
            if (!allowed.Contains(record.Parameter))
                return RecordError(index, $"Parameter '{record.Parameter}' is not allowed for source {request.Source}. Allowed: {string.Join(", ", allowed)}.");
            if (record.Value is not { } value || !double.IsFinite(value))
                return RecordError(index, "'value' is required and must be a finite number.");

            parsed.Add(new WaferResult
            {
                EquipmentId = equipmentId,
                RunId = runId,
                LotId = record.LotId.Trim(),
                WaferNo = record.WaferNo.Value,
                Recipe = record.Recipe.Trim(),
                Parameter = record.Parameter!,
                Value = value,
                Source = request.Source!
            });
        }

        var equipmentIds = parsed.Select(item => item.EquipmentId).Distinct().ToList();
        await using var transaction = await database.Database.BeginTransactionAsync(cancellationToken);
        try
        {
            await EquipmentLock.AcquireAsync(database, "WaferResults", equipmentIds, cancellationToken);
        }
        catch (Exception error) when (EquipmentLock.IsTimeout(error))
        {
            return Problem(statusCode: 503, title: "Wafer results of the same equipment are being saved by another request. Try again.");
        }

        // DB는 대소문자를 구분하지 않고 비교하므로 요청 안에서도 같은 기준으로 중복을 찾습니다.
        static (int, string, int, string) Key(int equipmentId, string lotId, int waferNo, string parameter) =>
            (equipmentId, lotId.ToUpperInvariant(), waferNo, parameter);
        var stored = await database.WaferResults.AsNoTracking()
            .Where(item => equipmentIds.Contains(item.EquipmentId) && item.RunId == runId)
            .Select(item => new { item.EquipmentId, item.LotId, item.WaferNo, item.Parameter })
            .ToListAsync(cancellationToken);
        var existing = stored.Select(item => Key(item.EquipmentId, item.LotId, item.WaferNo, item.Parameter)).ToHashSet();
        for (var index = 0; index < parsed.Count; index++)
        {
            var item = parsed[index];
            if (!existing.Add(Key(item.EquipmentId, item.LotId, item.WaferNo, item.Parameter)))
                return RecordError(index, "The same equipment, runId, lot, wafer and parameter is already stored or repeated in this request.");
        }

        database.WaferResults.AddRange(parsed);
        await database.SaveChangesAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return Ok(new WaferImportResponse(parsed.Count));
    }

    [HttpGet("api/equipment/{equipmentId:int}/wafer-results")]
    public async Task<ActionResult<PagedResponse<WaferResultResponse>>> List(
        int equipmentId, string? runId, string? lotId, string? parameter, CancellationToken cancellationToken, int page = 1, int pageSize = 1000)
    {
        if (Paging.Error(page, pageSize, SensorReadingsController.MaxPageSize) is { } pagingError)
            return Problem(statusCode: 400, title: pagingError);
        if (parameter is not null && !WaferParameters.All.Contains(parameter))
            return Problem(statusCode: 400, title: $"'parameter' must be one of {string.Join(", ", WaferParameters.All)}.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        var query = database.WaferResults.AsNoTracking().Where(item => item.EquipmentId == equipmentId);
        if (runId is not null)
            query = query.Where(item => item.RunId == runId);
        if (lotId is not null)
            query = query.Where(item => item.LotId == lotId);
        if (parameter is not null)
            query = query.Where(item => item.Parameter == parameter);

        var total = await query.CountAsync(cancellationToken);
        var items = await query.OrderBy(item => item.LotId).ThenBy(item => item.WaferNo).ThenBy(item => item.Parameter).ThenBy(item => item.Id)
            .Skip((page - 1) * pageSize).Take(pageSize)
            .Select(item => new WaferResultResponse(item.RunId, item.LotId, item.WaferNo, item.Recipe, item.Parameter, item.Value, item.Source))
            .ToListAsync(cancellationToken);
        return new PagedResponse<WaferResultResponse>(items, page, pageSize, total);
    }

    // 예측 깊이가 goal ± tolerance를 벗어나거나 공정이 이상하면 직접 재라고 알려 줍니다.
    // 목표와 허용 폭은 자료에 없는 값이므로 요청하는 쪽이 정합니다.
    // 점화 실패와 고친 깊이(correctedRunId)는 참고 정보라 판단에 쓰지 않습니다.
    [HttpGet("api/equipment/{equipmentId:int}/depth-review")]
    public async Task<ActionResult<List<DepthReviewItem>>> ReviewDepth(
        int equipmentId, [Required] string modelRunId, [Required] string measuredRunId, [Required] double? goal, [Required] double? tolerance,
        string? correctedRunId, CancellationToken cancellationToken)
    {
        if (!double.IsFinite(goal!.Value) || !double.IsFinite(tolerance!.Value) || tolerance <= 0)
            return Problem(statusCode: 400, title: "'goal' must be finite and 'tolerance' must be greater than 0.");
        if (!await database.Equipment.AnyAsync(item => item.Id == equipmentId, cancellationToken))
            return NotFound();

        // 실행마다 읽을 항목을 정해 두어, 한 웨이퍼에 같은 항목이 두 번 나오지 않게 합니다.
        string[] modelParameters = [WaferParameters.PredictedDepth, WaferParameters.PredictedDepthHalfWidth, WaferParameters.UnusualProcess];
        string[] measuredParameters = [WaferParameters.MeasuredDepth, WaferParameters.FailedStrikes];
        string[] correctedParameters = [WaferParameters.CorrectedDepth, WaferParameters.GaugeJumpPoints];
        var rows = await database.WaferResults.AsNoTracking()
            .Where(item => item.EquipmentId == equipmentId
                && ((item.RunId == modelRunId && modelParameters.Contains(item.Parameter))
                    || (item.RunId == measuredRunId && measuredParameters.Contains(item.Parameter))
                    || (item.RunId == correctedRunId && correctedParameters.Contains(item.Parameter))))
            .ToListAsync(cancellationToken);
        return rows.GroupBy(item => (item.LotId, item.WaferNo))
            .Select(group => (group.Key, Values: group.ToDictionary(item => item.Parameter, item => item.Value)))
            .Where(item => item.Values.ContainsKey(WaferParameters.PredictedDepth))
            .OrderBy(item => item.Key.LotId, StringComparer.Ordinal).ThenBy(item => item.Key.WaferNo)
            .Select(item =>
            {
                double? Value(string parameter) => item.Values.TryGetValue(parameter, out var value) ? value : null;
                var predicted = item.Values[WaferParameters.PredictedDepth];
                var reason = Value(WaferParameters.UnusualProcess) is { } flag && flag != 0 ? DepthReviewItem.UnusualProcess
                    : Math.Abs(predicted - goal.Value) > tolerance.Value ? DepthReviewItem.OutOfTolerance
                    : null;
                return new DepthReviewItem(item.Key.LotId, item.Key.WaferNo, predicted, Value(WaferParameters.PredictedDepthHalfWidth),
                    Value(WaferParameters.MeasuredDepth), reason is not null, reason,
                    Value(WaferParameters.FailedStrikes), Value(WaferParameters.CorrectedDepth), Value(WaferParameters.GaugeJumpPoints));
            })
            .ToList();
    }

    private ObjectResult RecordError(int index, string message) => ImportsController.RecordError(this, index, message);
}

public sealed record WaferImportRequest(
    [Required, MinLength(1), MaxLength(ImportsController.MaxRecords)] List<WaferImportRecord?>? Records,
    [Required, AllowedValues(WaferSources.Measured, WaferSources.Model)] string? Source,
    [Required, StringLength(64)] string? RunId);

public sealed record WaferImportRecord(string? EquipmentCode, string? LotId, int? WaferNo, string? Recipe, string? Parameter, double? Value);

public sealed record WaferImportResponse(int Imported);

public sealed record WaferResultResponse(string RunId, string LotId, int WaferNo, string Recipe, string Parameter, double Value, string Source);

public sealed record DepthReviewItem(
    string LotId, int WaferNo, double PredictedDepth, double? HalfWidth, double? MeasuredDepth, bool NeedsMeasurement, string? Reason,
    double? FailedStrikes, double? CorrectedDepth, double? GaugeJumpPoints)
{
    public const string OutOfTolerance = "OutOfTolerance";
    public const string UnusualProcess = "UnusualProcess";
}
