using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using FactoryOps.Api.Imports;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Spc;

[ApiController]
[Route("api/spc/limits")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class SpcLimitsController(FactoryOpsDbContext database) : ControllerBase
{
    // 설비 코드, 항목 순으로 모든 관리 한계를 돌려줍니다. equipmentCode로 설비 한 대만 볼 수 있습니다.
    [HttpGet]
    public async Task<ActionResult<List<SpcLimitResponse>>> List(string? equipmentCode, CancellationToken cancellationToken)
    {
        var query = from limit in database.SpcLimits.AsNoTracking()
                    join equipment in database.Equipment on limit.EquipmentId equals equipment.Id
                    select new { limit, equipment.Code };
        if (ImportsController.NormalizeCode(equipmentCode) is { } code)
            query = query.Where(item => item.Code == code);
        var rows = await query.OrderBy(item => item.Code).ThenBy(item => item.limit.Parameter).ToListAsync(cancellationToken);
        return rows.Select(item => ToResponse(item.limit, item.Code)).ToList();
    }

    // 관리 한계를 새로 정하거나 바꿉니다. 바꾼 한계는 다음에 수집되는 센서값부터 적용합니다(이미 만든 알람은 그대로).
    [HttpPut("{equipmentCode}/{parameter}")]
    [Authorize(Roles = AccessRoles.SpcLimitEditors)]
    public async Task<ActionResult<SpcLimitResponse>> Put(
        string equipmentCode, string parameter, SpcLimitRequest request, CancellationToken cancellationToken)
    {
        var code = ImportsController.NormalizeCode(equipmentCode);
        var equipment = await database.Equipment.AsNoTracking().SingleOrDefaultAsync(item => item.Code == code, cancellationToken);
        if (equipment is null)
            return NotFound();
        if (!SensorParameters.IsDefinedFor(equipment.Type, parameter))
            return Problem(statusCode: 400, title: $"Unknown parameter '{parameter}'. {SensorParameters.Describe(equipment.Type)}");
        if (!double.IsFinite(request.Center!.Value) || !double.IsFinite(request.Sigma!.Value) || request.Sigma <= 0)
            return Problem(statusCode: 400, title: "'center' must be a finite number and 'sigma' must be greater than 0.");
        var rules = request.Rules!;
        if (rules.Any(rule => !WesternElectricRules.All.Contains(rule)) || rules.Distinct().Count() != rules.Count)
            return Problem(statusCode: 400, title: $"'rules' must be distinct values from {string.Join(", ", WesternElectricRules.All)}.");

        var limit = await database.SpcLimits.SingleOrDefaultAsync(
            item => item.EquipmentId == equipment.Id && item.Parameter == parameter, cancellationToken);
        if (limit is null)
        {
            limit = new SpcLimit { EquipmentId = equipment.Id, Parameter = parameter, UpdatedBy = "" };
            database.SpcLimits.Add(limit);
        }
        limit.Center = request.Center.Value;
        limit.Sigma = request.Sigma.Value;
        // 저장 순서를 WE1~WE4로 맞춥니다.
        limit.Rules = string.Join(',', WesternElectricRules.All.Where(rules.Contains));
        limit.UpdatedBy = User.Identity!.Name!;
        limit.UpdatedAt = DateTimeOffset.UtcNow;
        try
        {
            await database.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            return Problem(statusCode: 409, title: "Another request set the same limit at the same time. Try again.");
        }
        return ToResponse(limit, equipment.Code);
    }

    private static SpcLimitResponse ToResponse(SpcLimit limit, string code) => new(
        limit.EquipmentId, code, limit.Parameter, limit.Center, limit.Sigma,
        limit.Center + 3 * limit.Sigma, limit.Center - 3 * limit.Sigma, limit.RuleList, limit.UpdatedBy, limit.UpdatedAt);
}

// rules는 빈 배열도 됩니다(값은 저장하지만 판정하지 않음).
public sealed record SpcLimitRequest([Required] double? Center, [Required] double? Sigma, [Required] List<string>? Rules);

public sealed record SpcLimitResponse(
    int EquipmentId, string EquipmentCode, string Parameter, double Center, double Sigma, double Ucl, double Lcl,
    string[] Rules, string UpdatedBy, DateTimeOffset UpdatedAt);
