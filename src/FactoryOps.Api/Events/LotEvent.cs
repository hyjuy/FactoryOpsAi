using FactoryOps.Api.Imports;
using System.Linq.Expressions;
using FactoryOps.Api.Maintenance;

namespace FactoryOps.Api.Events;

// 모의실험이 보낸 로트·설비 이벤트 1건입니다. (RunId, EventId)가 고유 키입니다.
public sealed class LotEvent
{
    // 저장된 순서입니다. 같은 시각의 이벤트도 받은 순서대로 읽을 수 있게 저장할 때 직접 매깁니다.
    public long Id { get; set; }
    public required string RunId { get; set; }
    public required string EventId { get; set; }

    // 항상 UTC로 저장합니다.
    public DateTimeOffset OccurredAt { get; set; }
    public required string EventType { get; set; }
    public int? EquipmentId { get; set; }
    public string? LotId { get; set; }
    public string? RecipeId { get; set; }

    // EquipmentDown에만 있습니다.
    public string? MaintenanceKind { get; set; }
    public string? Cause { get; set; }

    // EquipmentDown이 만든 고장·PM 기록입니다. Down인데 비어 있으면 아직 진행 중인 정지입니다.
    public long? MaintenanceRecordId { get; set; }
    public MaintenanceRecord? MaintenanceRecord { get; set; }

    // 아직 Up이 오지 않은 정지
    public static readonly Expression<Func<LotEvent, bool>> IsOpenDown =
        item => item.EventType == LotEventTypes.EquipmentDown && item.MaintenanceRecordId == null;

    public required string RecordedBy { get; set; }
    public string Source { get; set; } = RecordSources.Simulation;
}

public static class LotEventTypes
{
    public const string LotReleased = "LotReleased";
    public const string TrackIn = "TrackIn";
    public const string TrackOut = "TrackOut";
    public const string LotCompleted = "LotCompleted";
    public const string LotScrapped = "LotScrapped";
    public const string EquipmentDown = "EquipmentDown";
    public const string EquipmentUp = "EquipmentUp";
    public const string Alarm = "Alarm";
    public const string LotHold = "LotHold";
    public const string HoldReleased = "HoldReleased";

    // 설비만, 로트만, 둘 다 있어야 하는 종류. 나머지 칸은 비어 있어야 합니다.
    public static readonly string[] EquipmentOnly = [EquipmentDown, EquipmentUp];
    public static readonly string[] LotOnly = [LotReleased, LotCompleted, LotScrapped, HoldReleased];
    public static readonly string[] LotAndEquipment = [TrackIn, TrackOut, Alarm, LotHold];
    public static readonly string[] All = [.. LotOnly, .. LotAndEquipment, .. EquipmentOnly];
}
