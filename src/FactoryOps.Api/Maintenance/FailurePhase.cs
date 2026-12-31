namespace FactoryOps.Api.Maintenance;

// 고장 한 건을 나눈 하위 구간. 구간들은 빈틈·겹침 없이 이어져 고장 시간 전체를 덮습니다.
public sealed class FailurePhase
{
    public long Id { get; set; }
    public long MaintenanceRecordId { get; set; }
    public required string Phase { get; set; }

    // 항상 UTC로 저장합니다.
    public DateTimeOffset StartedAt { get; set; }
    public DateTimeOffset EndedAt { get; set; }

    // true면 잰 시각이 아니라 가정한 비율로 나눈 구간입니다.
    public bool Assumed { get; set; }
}

public static class FailurePhases
{
    // 일어나는 순서입니다.
    public static readonly string[] All = ["waiting", "diagnosis", "part_wait", "repair", "verification"];
}
