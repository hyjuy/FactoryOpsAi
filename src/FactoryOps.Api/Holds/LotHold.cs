namespace FactoryOps.Api.Holds;

// 제품 측정값이 관리 한계를 벗어나 멈춘 로트 1건입니다.
// AwaitingRemeasure → AwaitingRecord → AwaitingApproval → Released / Rework / Scrapped 순서로만 바뀝니다.
public sealed class LotHold
{
    public long Id { get; set; }
    public required string RunId { get; set; }
    public required string LotId { get; set; }
    public int EquipmentId { get; set; }
    public required string Parameter { get; set; }

    public double FirstValue { get; set; }
    // 항상 UTC로 저장합니다. 이 시각부터의 TrackIn과 LotCompleted를 막습니다.
    public DateTimeOffset MeasuredAt { get; set; }

    // 보류할 때의 한계 사본. 나중에 한계를 바꿔도 지난 판단은 바뀌지 않습니다.
    public double ControlLower { get; set; }
    public double ControlUpper { get; set; }
    public double SpecLower { get; set; }
    public double SpecUpper { get; set; }
    public double AgreeWithin { get; set; }

    public required string HeldBy { get; set; }
    public DateTimeOffset HeldAt { get; set; }

    public double? RemeasuredValue { get; set; }
    public double? JudgedValue { get; set; }
    public string? RemeasuredBy { get; set; }
    public DateTimeOffset? RemeasuredAt { get; set; }

    public string? Cause { get; set; }
    public string? Action { get; set; }
    public string? RecordedBy { get; set; }
    public DateTimeOffset? RecordedAt { get; set; }

    // 결정은 Status에 남습니다.
    public string? DecidedBy { get; set; }
    public DateTimeOffset? DecidedAt { get; set; }
    public string Status { get; set; } = HoldStatuses.AwaitingRemeasure;

    public bool? JudgedInSpec => JudgedValue is { } value ? HoldRules.IsWithin(value, SpecLower, SpecUpper) : null;

    // 아래 세 단계는 할 수 없으면 아무것도 바꾸지 않고 이유를 돌려줍니다.
    public string? Remeasure(double value, string user, DateTimeOffset now)
    {
        if (Status != HoldStatuses.AwaitingRemeasure)
            return $"Only a hold in {HoldStatuses.AwaitingRemeasure} can be remeasured. This hold is {Status}.";
        (RemeasuredValue, JudgedValue) = (value, HoldRules.Judge(FirstValue, value, AgreeWithin));
        (RemeasuredBy, RemeasuredAt, Status) = (user, now, HoldStatuses.AwaitingRecord);
        return null;
    }

    public string? Record(string cause, string action, string user, DateTimeOffset now)
    {
        if (Status != HoldStatuses.AwaitingRecord)
            return $"Only a hold in {HoldStatuses.AwaitingRecord} can be recorded. This hold is {Status}.";
        (Cause, Action) = (cause, action);
        (RecordedBy, RecordedAt, Status) = (user, now, HoldStatuses.AwaitingApproval);
        return null;
    }

    public string? Decide(string decision, string user, DateTimeOffset now)
    {
        if (Status != HoldStatuses.AwaitingApproval)
            return $"Only a hold in {HoldStatuses.AwaitingApproval} can be decided. This hold is {Status}.";
        if (string.Equals(user, RecordedBy, StringComparison.OrdinalIgnoreCase))
            return "The person who recorded the cause cannot decide the same hold.";
        if (JudgedInSpec != (decision == HoldStatuses.Released))
            return JudgedInSpec == true
                ? $"The judged value is within the specification. Only {HoldStatuses.Released} is allowed."
                : $"The judged value is outside the specification. Only {HoldStatuses.Rework} or {HoldStatuses.Scrapped} is allowed.";
        (DecidedBy, DecidedAt, Status) = (user, now, decision);
        return null;
    }
}

public static class HoldStatuses
{
    public const string AwaitingRemeasure = "AwaitingRemeasure";
    public const string AwaitingRecord = "AwaitingRecord";
    public const string AwaitingApproval = "AwaitingApproval";
    public const string Released = "Released";
    public const string Rework = "Rework";
    public const string Scrapped = "Scrapped";

    public static readonly string[] Open = [AwaitingRemeasure, AwaitingRecord, AwaitingApproval];
    public static readonly string[] Decisions = [Released, Rework, Scrapped];
    public static readonly string[] All = [.. Open, .. Decisions];

    // 다음 설비에 들어가거나 완료될 수 없는 상태
    public static readonly string[] Blocking = [.. Open, Scrapped];
}
