namespace FactoryOps.Api.Spc;

// 설비·센서 항목별 SPC 관리 한계와 적용할 판정 규칙입니다. UCL·LCL은 center ± 3σ로 계산합니다.
public sealed class SpcLimit
{
    public int Id { get; set; }
    public int EquipmentId { get; set; }
    public required string Parameter { get; set; }
    public double Center { get; set; }
    public double Sigma { get; set; }

    // 적용할 규칙을 "WE1,WE2"처럼 쉼표로 이어 저장합니다. 빈 문자열이면 판정하지 않습니다.
    public string Rules { get; set; } = "";

    public required string UpdatedBy { get; set; }
    public DateTimeOffset UpdatedAt { get; set; }

    public string[] RuleList => Rules.Length == 0 ? [] : Rules.Split(',');
}
