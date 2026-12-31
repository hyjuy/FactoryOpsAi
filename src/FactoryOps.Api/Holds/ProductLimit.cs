namespace FactoryOps.Api.Holds;

// 제품 측정 항목 하나의 관리 한계와 규격입니다. 센서값의 한계(SpcLimit)와 다르며, 이 한계만 로트를 멈춥니다.
public sealed class ProductLimit
{
    public int Id { get; set; }
    public required string Parameter { get; set; }

    // 관리 한계: 평소 흔들리는 범위. 벗어나면 로트를 멈춥니다.
    public double ControlLower { get; set; }
    public double ControlUpper { get; set; }

    // 규격: 넘으면 불량인 선. 재작업·폐기는 이 선을 벗어났을 때만 합니다.
    public double SpecLower { get; set; }
    public double SpecUpper { get; set; }

    // 두 측정의 차이가 이 값 이하면 서로 맞는다고 봅니다.
    public double AgreeWithin { get; set; }

    public required string UpdatedBy { get; set; }
    public DateTimeOffset UpdatedAt { get; set; }
}
