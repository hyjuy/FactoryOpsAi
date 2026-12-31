using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Holds;

[ApiController]
[Route("api/product-limits")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class ProductLimitsController(FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet]
    public Task<List<ProductLimit>> List(CancellationToken cancellationToken) =>
        database.ProductLimits.AsNoTracking().OrderBy(item => item.Parameter).ToListAsync(cancellationToken);

    // 한계를 새로 정하거나 바꿉니다. 바꾼 한계는 다음 측정부터 적용하고, 이미 만든 보류는 그대로입니다.
    [HttpPut("{parameter}")]
    [Authorize(Roles = AccessRoles.SpcLimitEditors)]
    public async Task<ActionResult<ProductLimit>> Put(
        [StringLength(64)] string parameter, ProductLimitRequest request, CancellationToken cancellationToken)
    {
        var name = parameter.Trim();
        if (name.Length == 0)
            return Problem(statusCode: 400, title: "'parameter' is required.");
        double[] values = [request.ControlLower!.Value, request.ControlUpper!.Value, request.SpecLower!.Value, request.SpecUpper!.Value, request.AgreeWithin!.Value];
        if (!values.All(double.IsFinite) || request.AgreeWithin < 0)
            return Problem(statusCode: 400, title: "Limits must be finite numbers and 'agreeWithin' must be 0 or greater.");
        if (request.ControlLower >= request.ControlUpper || request.SpecLower > request.ControlLower || request.ControlUpper > request.SpecUpper)
            return Problem(statusCode: 400, title: "'controlLower' must be less than 'controlUpper', and both must be within 'specLower' and 'specUpper'.");

        var limit = await database.ProductLimits.SingleOrDefaultAsync(item => item.Parameter == name, cancellationToken);
        if (limit is null)
        {
            limit = new ProductLimit { Parameter = name, UpdatedBy = "" };
            database.ProductLimits.Add(limit);
        }
        limit.ControlLower = request.ControlLower.Value;
        limit.ControlUpper = request.ControlUpper.Value;
        limit.SpecLower = request.SpecLower.Value;
        limit.SpecUpper = request.SpecUpper.Value;
        limit.AgreeWithin = request.AgreeWithin.Value;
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
        return limit;
    }
}

public sealed record ProductLimitRequest(
    [Required] double? ControlLower, [Required] double? ControlUpper, [Required] double? SpecLower, [Required] double? SpecUpper, [Required] double? AgreeWithin);
