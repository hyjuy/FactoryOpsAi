using System.ComponentModel.DataAnnotations;

namespace FactoryOps.Api.Equipment;

public sealed class EquipmentItem
{
    public int Id { get; set; }
    public required string Code { get; set; }
    public required string Name { get; set; }
    public required string Type { get; set; }

    [Timestamp]
    public byte[] RowVersion { get; set; } = [];
}
