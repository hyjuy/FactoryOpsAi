namespace FactoryOps.Api.Imports;

// 상태·고장·PM 기록의 출처. 시뮬레이션으로 만든 합성 데이터임을 밝히기 위해 씁니다.
public static class RecordSources
{
    // API로 사람이 직접 기록한 값 (기본값)
    public const string Manual = "Manual";

    // 시뮬레이션 결과를 대량 가져오기로 넣은 값
    public const string Simulation = "Simulation";

    public static readonly string[] All = [Manual, Simulation];
}
