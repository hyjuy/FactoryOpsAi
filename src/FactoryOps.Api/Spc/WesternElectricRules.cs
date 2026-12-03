namespace FactoryOps.Api.Spc;

// Western Electric 규칙 WE1~WE4 판정입니다. 값은 z = (x − center) ÷ σ로 바꿔 구역을 나눕니다.
// 판정은 "index번째 점이 패턴을 완성하는가"만 봅니다. 즉 그 점 자체가 패턴에 들어가야 위반입니다.
// 이렇게 하면 같은 패턴을 이미 지난 점이 다시 위반으로 세어지지 않고, 패턴이 이어지는 동안에는 점마다 한 번씩 셉니다.
public static class WesternElectricRules
{
    public const string WE1 = "WE1"; // 1점이 ±3σ 밖
    public const string WE2 = "WE2"; // 연속 3점 중 2점이 같은 쪽 2σ 밖
    public const string WE3 = "WE3"; // 연속 5점 중 4점이 같은 쪽 1σ 밖
    public const string WE4 = "WE4"; // 연속 8점이 center의 같은 쪽

    public static readonly string[] All = [WE1, WE2, WE3, WE4];

    // 새 점을 판정할 때 필요한 이전 점 수 (WE4의 8점 창 − 1)
    public const int LookBack = 7;

    // values는 한 설비·항목의 시간 순 값입니다. index번째 점이 위반한 규칙을 All 순서로 돌려줍니다.
    public static List<string> Violations(IReadOnlyList<double> values, int index, double center, double sigma, IReadOnlyCollection<string> rules)
    {
        double Z(int i) => (values[i] - center) / sigma;
        var z = Z(index);
        var violated = new List<string>();

        if (rules.Contains(WE1) && Math.Abs(z) > 3)
            violated.Add(WE1);
        if (rules.Contains(WE2) && BeyondInWindow(Z, index, window: 3, needed: 2, limit: 2))
            violated.Add(WE2);
        if (rules.Contains(WE3) && BeyondInWindow(Z, index, window: 5, needed: 4, limit: 1))
            violated.Add(WE3);
        if (rules.Contains(WE4) && index >= 7)
        {
            var side = Math.Sign(z);
            var sameSide = side != 0;
            for (var i = index - 7; sameSide && i < index; i++)
                sameSide = Math.Sign(Z(i)) == side;
            if (sameSide)
                violated.Add(WE4);
        }
        return violated;
    }

    // index번째 점이 limit σ 밖이고, 그 점으로 끝나는 최근 window점 안에 같은 쪽 limit σ 밖 점이 needed개 이상인가.
    // 기록 시작 직후처럼 점이 window개보다 적으면 있는 점만 봅니다 (2점이 모두 2σ 밖이면 WE2 위반).
    private static bool BeyondInWindow(Func<int, double> z, int index, int window, int needed, double limit)
    {
        var current = z(index);
        if (Math.Abs(current) <= limit)
            return false;
        var side = Math.Sign(current);
        var count = 0;
        for (var i = Math.Max(0, index - window + 1); i <= index; i++)
        {
            if (z(i) * side > limit)
                count++;
        }
        return count >= needed;
    }
}
