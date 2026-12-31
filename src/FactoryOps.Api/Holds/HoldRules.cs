namespace FactoryOps.Api.Holds;

// 보류 판정 계산입니다. DB를 쓰지 않습니다.
public static class HoldRules
{
    // 1.1 - 1.0이 0.1보다 아주 조금 크게 계산되는 것처럼, 이진수 소수의 오차로 경계값이 밖이 되는 것을 막습니다.
    private const double RoundingError = 1e-12;

    // 한계와 같은 값은 안쪽입니다.
    public static bool IsWithin(double value, double lower, double upper)
    {
        var slack = RoundingError * Math.Abs(value);
        return value >= lower - slack && value <= upper + slack;
    }

    // 두 측정이 서로 맞으면 평균, 어긋나면 다시 잰 값으로 판정합니다.
    public static double Judge(double first, double remeasured, double agreeWithin) =>
        Math.Abs(first - remeasured) <= agreeWithin + RoundingError * Math.Max(Math.Abs(first), Math.Abs(remeasured))
            ? first / 2 + remeasured / 2
            : remeasured;
}
