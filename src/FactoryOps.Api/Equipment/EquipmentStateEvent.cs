using FactoryOps.Api.Imports;

namespace FactoryOps.Api.Equipment;

// 설비가 StartedAt 시각부터 State 상태가 되었다는 기록입니다.
// 상태는 같은 설비의 다음 기록 시각까지 이어집니다.
public sealed class EquipmentStateEvent
{
    public long Id { get; set; }
    public int EquipmentId { get; set; }
    public required string State { get; set; }

    // 항상 UTC(오프셋 +00:00)로 저장합니다.
    public DateTimeOffset StartedAt { get; set; }

    public string? Note { get; set; }
    public required string RecordedBy { get; set; }

    // 데이터 출처 (RecordSources.All 중 하나). 시뮬레이션으로 만든 합성 데이터를 실제 기록과 구분합니다.
    public string Source { get; set; } = RecordSources.Manual;

    // 시뮬레이션 실행 등 한 번에 가져온 묶음의 이름 (선택)
    public string? RunId { get; set; }
}

// SEMI E10의 여섯 가지 기본 설비 상태
public static class EquipmentStates
{
    public const string Productive = "Productive";
    public const string Standby = "Standby";
    public const string Engineering = "Engineering";
    public const string ScheduledDowntime = "ScheduledDowntime";
    public const string UnscheduledDowntime = "UnscheduledDowntime";
    public const string NonScheduled = "NonScheduled";

    public static readonly string[] All = [Productive, Standby, Engineering, ScheduledDowntime, UnscheduledDowntime, NonScheduled];
}
