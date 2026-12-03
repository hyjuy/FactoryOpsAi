using FactoryOps.Api.Equipment;
using FactoryOps.Api.Imports;

namespace FactoryOps.Api.Spc;

// 설비가 로트 하나를 처리할 때 센서 항목별로 남기는 요약값(FDC summary) 1건입니다.
public sealed class SensorReading
{
    public long Id { get; set; }
    public int EquipmentId { get; set; }

    // SensorParameters.All 중 하나
    public required string Parameter { get; set; }

    public double Value { get; set; }

    // 로트 처리가 끝난 시각. 항상 UTC로 저장합니다.
    public DateTimeOffset MeasuredAt { get; set; }

    public string? LotId { get; set; }

    public string Source { get; set; } = RecordSources.Manual;
    public string? RunId { get; set; }
}

// 설비 그룹별 센서 항목 (이슈 #22 규약). 단위는 그룹마다 다를 수 있어 README에 적습니다.
public static class SensorParameters
{
    public const string ChamberPressure = "ChamberPressure";
    public const string RfPower = "RfPower";
    public const string EscTemperature = "EscTemperature";
    public const string HeaterTemperature = "HeaterTemperature";
    public const string GasFlow = "GasFlow";

    public static readonly IReadOnlyDictionary<string, string[]> ByGroup = new Dictionary<string, string[]>
    {
        [EquipmentGroups.Etch] = [ChamberPressure, RfPower, EscTemperature],
        [EquipmentGroups.Deposition] = [ChamberPressure, HeaterTemperature, GasFlow]
    };

    public static readonly string[] All = [ChamberPressure, RfPower, EscTemperature, HeaterTemperature, GasFlow];

    public static bool IsDefinedFor(string group, string? parameter) =>
        parameter is not null && ByGroup.TryGetValue(group, out var parameters) && parameters.Contains(parameter);

    public static string Describe(string group) =>
        ByGroup.TryGetValue(group, out var parameters)
            ? $"Equipment group {group} has sensor parameters {string.Join(", ", parameters)}."
            : $"Equipment group {group} has no sensor parameters.";
}
