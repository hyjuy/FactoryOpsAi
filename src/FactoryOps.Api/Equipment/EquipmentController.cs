using System.ComponentModel.DataAnnotations;
using FactoryOps.Api.Data;
using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Equipment;

[ApiController]
[Route("api/equipment")]
[Authorize(Roles = AccessRoles.EquipmentReaders)]
public sealed class EquipmentController(FactoryOpsDbContext database) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<List<EquipmentItem>>> List(CancellationToken cancellationToken) =>
        await database.Equipment.AsNoTracking().OrderBy(item => item.Code).ToListAsync(cancellationToken);

    [HttpGet("{id:int}")]
    public async Task<ActionResult<EquipmentItem>> Get(int id, CancellationToken cancellationToken)
    {
        var item = await database.Equipment.AsNoTracking()
            .SingleOrDefaultAsync(item => item.Id == id, cancellationToken);
        return item is null ? NotFound() : Ok(item);
    }

    [HttpPost]
    [Authorize(Roles = AccessRoles.Administrator)]
    public async Task<ActionResult<EquipmentItem>> Create(EquipmentRequest request, CancellationToken cancellationToken)
    {
        var item = new EquipmentItem
        {
            Code = request.Code.ToUpperInvariant(),
            Name = request.Name.Trim(),
            Type = request.Type,
            Bay = request.Bay.ToUpperInvariant()
        };
        database.Equipment.Add(item);

        var conflict = await SaveAsync(cancellationToken);

        return conflict is null
            ? CreatedAtAction(nameof(Get), new { id = item.Id }, item)
            : Problem(statusCode: 409, title: conflict);
    }

    [HttpPut("{id:int}")]
    [Authorize(Roles = AccessRoles.Administrator)]
    public async Task<ActionResult<EquipmentItem>> Update(int id, EquipmentRequest request, CancellationToken cancellationToken)
    {
        var item = await database.Equipment.FindAsync([id], cancellationToken);
        if (item is null)
            return NotFound();
        if (request.RowVersion is null)
            return Problem(statusCode: 400, title: "RowVersion is required to update equipment.");

        // 클라이언트가 조회할 때 받은 버전과 DB 버전을 비교하게 합니다.
        database.Entry(item).Property(x => x.RowVersion).OriginalValue = request.RowVersion;

        item.Code = request.Code.ToUpperInvariant();
        item.Name = request.Name.Trim();
        item.Type = request.Type;
        item.Bay = request.Bay.ToUpperInvariant();

        var conflict = await SaveAsync(cancellationToken);
        return conflict is null ? Ok(item) : Problem(statusCode: 409, title: conflict);
    }

    private async Task<string?> SaveAsync(CancellationToken cancellationToken)
    {
        try
        {
            await database.SaveChangesAsync(cancellationToken);
            return null;
        }
        catch (DbUpdateConcurrencyException)
        {
            return "Equipment was changed by another user. Reload it and try again.";
        }
        catch (DbUpdateException error) when (error.InnerException is SqlException { Number: 2601 or 2627 })
        {
            return "Equipment code already exists.";
        }
    }
}

public sealed record EquipmentRequest(
    [Required, StringLength(40), RegularExpression(@"\A[A-Za-z0-9][A-Za-z0-9_-]*\z")] string Code,
    [Required, StringLength(100)] string Name,
    [Required, AllowedValues(EquipmentGroups.Clean, EquipmentGroups.Deposition, EquipmentGroups.Photo, EquipmentGroups.Etch, EquipmentGroups.Metrology)] string Type,
    [Required, StringLength(20), RegularExpression(@"\A[A-Za-z0-9][A-Za-z0-9_-]*\z")] string Bay,
    byte[]? RowVersion = null);
