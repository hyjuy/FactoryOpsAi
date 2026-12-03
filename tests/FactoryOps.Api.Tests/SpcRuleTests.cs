using FactoryOps.Api.Spc;
using Xunit;

// WE1~WE4 판정 계산만 시험합니다. DB가 필요 없습니다. center 0, σ 1이면 값이 곧 z입니다.
public sealed class SpcRuleTests
{
    private static readonly string[] AllRules = WesternElectricRules.All;

    private static List<string> Check(double[] values, int? index = null, double center = 0, double sigma = 1, string[]? rules = null) =>
        WesternElectricRules.Violations(values, index ?? values.Length - 1, center, sigma, rules ?? AllRules);

    [Theory]
    [InlineData(3.01, true)]
    [InlineData(-3.5, true)]
    [InlineData(3.0, false)]   // 경계값은 "밖"이 아님
    [InlineData(-2.99, false)]
    public void We1IsOnePointBeyondThreeSigma(double z, bool violated)
    {
        Assert.Equal(violated, Check([0, z], rules: [WesternElectricRules.WE1]).Contains(WesternElectricRules.WE1));
    }

    [Fact]
    public void We1UsesCenterAndSigmaOfTheLimit()
    {
        // center 100, σ 2 → UCL 106
        Assert.Equal([WesternElectricRules.WE1], Check([106.1], center: 100, sigma: 2));
        Assert.Empty(Check([106], center: 100, sigma: 2, rules: [WesternElectricRules.WE1]));
        Assert.Equal([WesternElectricRules.WE1], Check([93.9], center: 100, sigma: 2, rules: [WesternElectricRules.WE1]));
    }

    [Theory]
    [InlineData(new[] { 2.5, 0, 2.5 }, true)]
    [InlineData(new[] { -2.1, -0.5, -2.1 }, true)]
    [InlineData(new[] { 2.5, 2.5 }, true)]          // 기록 시작 직후 2점이 모두 2σ 밖
    [InlineData(new[] { 2.5, 0, -2.5 }, false)]     // 서로 다른 쪽
    [InlineData(new[] { 2.5, 0, 0, 2.5 }, false)]   // 최근 3점 중 1점뿐
    [InlineData(new[] { 2.5, 2.5, 0 }, false)]      // 새 점이 패턴에 들어가지 않음 (앞 점에서 이미 위반)
    [InlineData(new[] { 2.0, 0, 2.5 }, false)]      // 2σ 경계는 밖이 아님
    public void We2IsTwoOfThreeBeyondTwoSigmaOnTheSameSide(double[] values, bool violated)
    {
        Assert.Equal(violated, Check(values, rules: [WesternElectricRules.WE2]).Contains(WesternElectricRules.WE2));
    }

    [Theory]
    [InlineData(new[] { 1.5, 1.5, 0, 1.5, 1.5 }, true)]
    [InlineData(new[] { -1.2, -1.2, -1.2, -1.2 }, true)]
    [InlineData(new[] { 0, 0, 0, 1.5, 1.5, 0, 1.5, 1.5 }, true)]
    [InlineData(new[] { 1.5, 1.5, 0, 0, 1.5 }, false)]       // 5점 중 3점
    [InlineData(new[] { 1.5, 1.5, -1.5, -1.5, 1.5 }, false)] // 같은 쪽은 3점
    [InlineData(new[] { 1.5, 1.5, 1.5, 1.5, 0.5 }, false)]   // 새 점은 1σ 안
    [InlineData(new[] { 1.5, 0, 0, 0, 1.5, 1.5, 1.5 }, false)] // 첫 점은 5점 창 밖
    public void We3IsFourOfFiveBeyondOneSigmaOnTheSameSide(double[] values, bool violated)
    {
        Assert.Equal(violated, Check(values, rules: [WesternElectricRules.WE3]).Contains(WesternElectricRules.WE3));
    }

    [Fact]
    public void We4IsEightPointsInARowOnTheSameSideOfCenter()
    {
        var above = Enumerable.Repeat(0.1, 8).ToArray();
        Assert.Equal([WesternElectricRules.WE4], Check(above));
        Assert.Empty(Check(above, index: 6));                       // 7점까지는 위반 아님
        Assert.Equal([WesternElectricRules.WE4], Check(Enumerable.Repeat(-0.1, 9).ToArray())); // 9번째 점도 위반

        double[] brokenByCenter = [0.1, 0.1, 0.1, 0, 0.1, 0.1, 0.1, 0.1];
        Assert.Empty(Check(brokenByCenter));
        double[] brokenBySide = [0.1, 0.1, 0.1, -0.1, 0.1, 0.1, 0.1, 0.1];
        Assert.Empty(Check(brokenBySide));
    }

    [Fact]
    public void OnePointCanViolateSeveralRulesAndDisabledRulesAreSkipped()
    {
        // 마지막 점 3.5: WE1(3σ 밖), WE2(최근 3점 0.5, 2.5, 3.5 중 2점이 2σ 밖), WE3(최근 5점 중 4점이 1σ 밖), WE4(8점 모두 위쪽)
        double[] values = [0.5, 0.5, 1.5, 1.5, 2.5, 0.5, 2.5, 3.5];
        Assert.Equal(AllRules, Check(values));
        Assert.Equal([WesternElectricRules.WE1, WesternElectricRules.WE4], Check(values, rules: [WesternElectricRules.WE4, WesternElectricRules.WE1]));
        Assert.Empty(Check(values, rules: []));
    }

    [Fact]
    public void SplittingIntoBatchesGivesTheSameViolationsAsOneBatch()
    {
        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        // 위반이 여러 번 생기도록 천천히 올라가는(drift) 값과 흔들림을 섞습니다.
        var points = Enumerable.Range(0, 60)
            .Select(i => new SpcEvaluator.Point(i * 0.06 + 1.4 * Math.Sin(i * 1.7), start.AddHours(i)))
            .ToList();
        var whole = SpcEvaluator.Evaluate([], points, 0, 1, AllRules);
        Assert.Equal(60, whole.Evaluated);
        Assert.True(whole.Violations.Select(item => item.Rule).Distinct().Count() == 4, "시험 데이터가 네 규칙을 모두 위반해야 합니다.");

        // 3, 7, 1, 20, 29점으로 나눠 보내고, 요청 안의 순서는 뒤집습니다. DB의 최근 7점은 앞 요청까지의 마지막 7점입니다.
        var violations = new List<SpcEvaluator.Violation>();
        var stored = new List<SpcEvaluator.Point>();
        foreach (var size in new[] { 3, 7, 1, 20, 29 })
        {
            var batch = points.Skip(stored.Count).Take(size).Reverse().ToList();
            var tail = stored.TakeLast(WesternElectricRules.LookBack).ToList();
            var result = SpcEvaluator.Evaluate(tail, batch, 0, 1, AllRules);
            Assert.Equal(size, result.Evaluated);
            violations.AddRange(result.Violations);
            stored.AddRange(batch.OrderBy(item => item.MeasuredAt));
        }
        Assert.Equal(whole.Violations, violations);
    }

    [Fact]
    public void LateReadingsAreNotEvaluatedButNewerOnesUseTheStoredWindow()
    {
        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        var tail = Enumerable.Range(1, 7).Select(i => new SpcEvaluator.Point(0.2, start.AddHours(i))).ToList();
        var late = new SpcEvaluator.Point(10, start);                 // 가장 늦은 저장 점(7시)보다 이름: 판정 안 함
        var lateInside = new SpcEvaluator.Point(-0.2, start.AddHours(6.5)); // 저장 점 사이에 끼어든 늦은 점
        var next = new SpcEvaluator.Point(0.2, start.AddHours(8));

        var result = SpcEvaluator.Evaluate(tail, [late, next], 0, 1, AllRules);
        Assert.Equal(1, result.Evaluated);
        Assert.Equal([new SpcEvaluator.Violation(WesternElectricRules.WE4, 0.2, next.MeasuredAt)], result.Violations);

        // 7시 앞에 반대쪽 점이 끼어들면 8점 연속이 끊깁니다.
        var broken = SpcEvaluator.Evaluate(tail, [lateInside, next], 0, 1, AllRules);
        Assert.Equal(1, broken.Evaluated);
        Assert.Empty(broken.Violations);
    }
}
