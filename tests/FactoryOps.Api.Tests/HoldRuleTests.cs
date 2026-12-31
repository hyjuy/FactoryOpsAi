using FactoryOps.Api.Holds;
using Xunit;

// 보류 판정과 단계 순서만 시험합니다. DB가 필요 없습니다.
public sealed class HoldRuleTests
{
    private static readonly DateTimeOffset Now = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    // 관리 한계 43.5~43.9, 규격 43.4~44.0, 두 측정이 맞다고 보는 차이 0.1
    private static LotHold Hold(double first) => new()
    {
        RunId = "run", LotId = "L1", Parameter = "Depth", HeldBy = "operator", FirstValue = first,
        ControlLower = 43.5, ControlUpper = 43.9, SpecLower = 43.4, SpecUpper = 44.0, AgreeWithin = 0.1
    };

    private static LotHold AwaitingApproval(double first, double second)
    {
        var hold = Hold(first);
        Assert.Null(hold.Remeasure(second, "operator", Now));
        Assert.Null(hold.Record("gauge", "checked", "technician", Now));
        return hold;
    }

    [Theory]
    [InlineData(43.5, true)]   // 한계와 같은 값은 안쪽
    [InlineData(43.9, true)]
    [InlineData(43.7, true)]
    [InlineData(43.499999, false)]
    [InlineData(43.900001, false)]
    public void ValuesEqualToALimitAreInside(double value, bool inside) => Assert.Equal(inside, HoldRules.IsWithin(value, 43.5, 43.9));

    [Theory]
    [InlineData(1.0, 1.1, 0.1, 1.05)]      // 차이가 기준과 같으면 맞음 (1.1 - 1.0은 0.1보다 아주 조금 크게 계산됨)
    [InlineData(1.1, 1.0, 0.1, 1.05)]
    [InlineData(-1.0, -1.1, 0.1, -1.05)]
    [InlineData(1.0, 1.100001, 0.1, 1.100001)] // 어긋나면 다시 잰 값
    [InlineData(44.5, 43.7, 0.1, 43.7)]
    [InlineData(2.0, 2.0, 0.0, 2.0)]
    [InlineData(2.0, 2.000001, 0.0, 2.000001)]
    [InlineData(10000.0, 10000.1, 0.1, 10000.05)]
    public void AgreeingMeasurementsAreAveragedAndOthersUseTheSecond(double first, double second, double agreeWithin, double judged) =>
        Assert.Equal(judged, HoldRules.Judge(first, second, agreeWithin), 9);

    [Theory]
    [InlineData(43.95, 43.95, true)]  // 관리 한계 밖, 규격 안
    [InlineData(43.95, 44.05, true)]  // 평균 44.0은 규격과 같으므로 안쪽
    [InlineData(44.5, 44.0, true)]    // 어긋남 → 44.0
    [InlineData(43.95, 44.06, false)] // 어긋남 → 44.06
    [InlineData(43.3, 43.38, false)]
    [InlineData(44.5, 43.7, true)]    // 첫 측정이 튄 경우
    public void OnlyTheDecisionThatMatchesTheSpecificationIsAccepted(double first, double second, bool inSpec)
    {
        foreach (var decision in HoldStatuses.Decisions)
        {
            var hold = AwaitingApproval(first, second);
            Assert.Equal(inSpec, hold.JudgedInSpec);
            var allowed = inSpec == (decision == HoldStatuses.Released);
            Assert.Equal(allowed, hold.Decide(decision, "manager", Now) is null);
            Assert.Equal(allowed ? decision : HoldStatuses.AwaitingApproval, hold.Status);
            Assert.Equal(allowed ? "manager" : null, hold.DecidedBy);
        }
    }

    [Theory]
    [InlineData(43.95, HoldStatuses.Released)]
    [InlineData(44.5, HoldStatuses.Rework)]
    [InlineData(44.5, HoldStatuses.Scrapped)]
    public void NoStepCanBeSkippedOrRepeated(double value, string decision)
    {
        // 실제 순서로 진행하면서, 단계마다 지금 할 수 있는 일 하나만 성공하고 나머지는 아무것도 바꾸지 않는지 봅니다.
        var hold = Hold(value);
        (string Status, Func<string?> Step)[] steps =
        [
            (HoldStatuses.AwaitingRemeasure, () => hold.Remeasure(value, "operator", Now)),
            (HoldStatuses.AwaitingRecord, () => hold.Record("cause", "action", "technician", Now)),
            (HoldStatuses.AwaitingApproval, () => hold.Decide(decision, "manager", Now)),
            (decision, () => "done")
        ];
        foreach (var (status, step) in steps)
        {
            Assert.Equal(status, hold.Status);
            foreach (var other in steps.Where(item => item.Status != status))
            {
                Assert.NotNull(other.Step());
                Assert.Equal(status, hold.Status);
            }
            Assert.Equal(status == decision, step() is not null);
        }
    }

    [Fact]
    public void TheRecorderCannotDecide()
    {
        var hold = AwaitingApproval(43.95, 43.95);
        Assert.NotNull(hold.Decide(HoldStatuses.Released, "Technician", Now)); // 계정 이름은 대소문자를 구분하지 않습니다.
        Assert.Equal(HoldStatuses.AwaitingApproval, hold.Status);
        Assert.Null(hold.Decide(HoldStatuses.Released, "manager", Now));
    }
}
