using FactoryOps.Api.Imports;

namespace FactoryOps.Api.Maintenance;

// 고장 또는 PM(예방 정비) 한 건. 설비가 StartedAt부터 EndedAt까지 멈춰 있었다는 기록입니다.
public sealed class MaintenanceRecord
{
    public long Id { get; set; }
    public int EquipmentId { get; set; }
    public required string Kind { get; set; }

    // 고장 원인 분류. PM이면 null입니다.
    public string? Cause { get; set; }

    // 항상 UTC로 저장합니다.
    public DateTimeOffset StartedAt { get; set; }
    public DateTimeOffset EndedAt { get; set; }

    public string? Note { get; set; }
    public required string RecordedBy { get; set; }

    // 데이터 출처 (RecordSources.All 중 하나)와 가져온 묶음의 이름 (선택)
    public string Source { get; set; } = RecordSources.Manual;
    public string? RunId { get; set; }
}

public static class MaintenanceKinds
{
    public const string Failure = "Failure";
    public const string PreventiveMaintenance = "PreventiveMaintenance";
}

// 파레토 분석용 고장 원인 분류
public static class FailureCauses
{
    public const string Mechanical = "Mechanical";
    public const string Electrical = "Electrical";
    public const string Vacuum = "Vacuum";
    public const string Process = "Process";
    public const string Transfer = "Transfer";
    public const string Software = "Software";
    public const string Other = "Other";

    public static readonly string[] All = [Mechanical, Electrical, Vacuum, Process, Transfer, Software, Other];
}
