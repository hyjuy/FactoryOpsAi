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
