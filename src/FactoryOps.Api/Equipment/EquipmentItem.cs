using System.ComponentModel.DataAnnotations;

namespace FactoryOps.Api.Equipment;

public sealed class EquipmentItem
{
    public int Id { get; set; }
    public required string Code { get; set; }
    public required string Name { get; set; }

    // 반도체 설비 그룹 (EquipmentGroups.All 중 하나)
    public required string Type { get; set; }

    // 설비가 놓인 베이 코드 (예: PHOTO-01)
    public required string Bay { get; set; }

    [Timestamp]
    public byte[] RowVersion { get; set; } = [];
}

public static class EquipmentGroups
{
    public const string Clean = "Clean";
    public const string Deposition = "Deposition";
    public const string Photo = "Photo";
    public const string Etch = "Etch";
    public const string Metrology = "Metrology";

    public static readonly string[] All = [Clean, Deposition, Photo, Etch, Metrology];
}
