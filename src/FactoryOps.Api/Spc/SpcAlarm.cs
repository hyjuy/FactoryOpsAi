using FactoryOps.Api.Imports;

namespace FactoryOps.Api.Spc;

// SPC 규칙 위반 알람입니다. 같은 설비·항목·규칙·RunId에 Open 알람이 있으면 새로 만들지 않고 Occurrences만 늘립니다.
public sealed class SpcAlarm
{
    public long Id { get; set; }
    public int EquipmentId { get; set; }
    public required string Parameter { get; set; }
    public required string Rule { get; set; }

    // 알람을 처음 만든 위반 점의 값과 측정 시각
    public double Value { get; set; }
    public DateTimeOffset MeasuredAt { get; set; }

    // 같은 알람에 더해진 가장 최근 위반 점 (처음에는 Value, MeasuredAt과 같음)
    public double LastValue { get; set; }
    public DateTimeOffset LastMeasuredAt { get; set; }

    public int Occurrences { get; set; } = 1;
    public string Status { get; set; } = AlarmStatuses.Open;
    public DateTimeOffset CreatedAt { get; set; }

    public string? AcknowledgedBy { get; set; }
    public DateTimeOffset? AcknowledgedAt { get; set; }
    public string? ClosedBy { get; set; }
    public DateTimeOffset? ClosedAt { get; set; }

    // 닫을 때 적는 조치 내용
    public string? Action { get; set; }

    // 위반을 일으킨 센서값의 출처
    public string Source { get; set; } = RecordSources.Manual;
    public string? RunId { get; set; }
}

public static class AlarmStatuses
{
    public const string Open = "Open";
    public const string Acknowledged = "Acknowledged";
    public const string Closed = "Closed";

    public static readonly string[] All = [Open, Acknowledged, Closed];
}
