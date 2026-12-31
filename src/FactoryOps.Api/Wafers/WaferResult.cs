namespace FactoryOps.Api.Wafers;

// 웨이퍼 한 장에서 얻은 값 1건입니다. 공개 실측 자료에는 믿을 수 있는 처리 시각이 없어, 시각 대신 로트와 웨이퍼 번호로 구분합니다.
public sealed class WaferResult
{
    public long Id { get; set; }
    public int EquipmentId { get; set; }

    // 실측 자료의 이름이나 예측 모델의 이름
    public required string RunId { get; set; }
    public required string LotId { get; set; }

    // 로트 안 처리 순번
    public int WaferNo { get; set; }
    public required string Recipe { get; set; }
    public required string Parameter { get; set; }
    public double Value { get; set; }

    // WaferSources 중 하나. 잰 값과 모델이 만든 값을 섞지 않습니다.
    public required string Source { get; set; }
}

public static class WaferSources
{
    public const string Measured = "Measured";
    public const string Model = "Model";
    public static readonly string[] All = [Measured, Model];
}

// 허용 항목. 항목마다 출처가 하나로 정해져 있어 예측값을 실측으로 넣을 수 없습니다.
public static class WaferParameters
{
    public const string MeasuredDepth = "MeasuredDepth";                 // µm, 89점 평균
    public const string PredictedDepth = "PredictedDepth";               // µm
    public const string PredictedDepthHalfWidth = "PredictedDepthHalfWidth"; // µm, 90% 예측 범위의 반폭
    public const string UnusualProcess = "UnusualProcess";               // 1이면 장비 기록이 학습 범위를 크게 벗어남

    public const string FailedStrikes = "FailedStrikes";                 // 본식각이 시작되기 전 점화 실패 횟수
    public const string CorrectedDepth = "CorrectedDepth";               // µm, 튄 두께를 고쳐 다시 계산한 89점 평균
    public const string GaugeJumpPoints = "GaugeJumpPoints";             // 89점 중 두께가 튄 지점 수

    public static readonly IReadOnlyDictionary<string, string[]> BySource = new Dictionary<string, string[]>
    {
        // OES는 SF6(Etch)와 C4F8(Passivation) 구간의 F, C2 빛 세기와 log(F/C2)의 중앙값·사분위 범위입니다.
        [WaferSources.Measured] =
        [
            MeasuredDepth, "Sf6Seconds", FailedStrikes,
            "OesEtchFMedian", "OesEtchFIqr", "OesEtchC2Median", "OesEtchC2Iqr", "OesEtchLogratioMedian", "OesEtchLogratioIqr",
            "OesPassivationFMedian", "OesPassivationFIqr", "OesPassivationC2Median", "OesPassivationC2Iqr", "OesPassivationLogratioMedian", "OesPassivationLogratioIqr"
        ],
        [WaferSources.Model] = [PredictedDepth, PredictedDepthHalfWidth, UnusualProcess, CorrectedDepth, GaugeJumpPoints]
    };

    public static readonly string[] All = [.. BySource.Values.SelectMany(item => item)];
}
