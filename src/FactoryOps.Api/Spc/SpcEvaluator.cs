namespace FactoryOps.Api.Spc;

// 한 설비·항목(같은 RunId)의 점들을 시간 순으로 판정합니다. DB에 접근하지 않으므로 단위 시험으로 검사합니다.
//
// 순서 가정:
// - 판정 대상은 이번 요청의 점 중 DB에 이미 있는 가장 늦은 점보다 늦은 점입니다. 요청 안의 순서는 상관없이 시각 순으로 정렬합니다.
// - 그보다 이르거나 같은 시각의 점(늦게 도착한 과거 값)은 저장만 하고 판정하지 않습니다. 이미 판정한 과거 구간에 알람을 소급해 만들지 않기 위해서입니다.
//   저장된 늦은 점도 이후 판정의 창(이전 7점)에는 시각 순서대로 들어갑니다.
// - 창은 요청을 넘어 이어집니다. DB의 최근 7점(storedTail)과 이번 요청의 점을 합쳐 정렬한 뒤 판정하므로,
//   5,000건씩 나눠 보내도 한 번에 보낸 것과 같은 결과가 나옵니다.
// - storedTail보다 이른 과거 점이 요청에 있더라도, 판정 대상 점의 창(이전 7점)은 storedTail 안에서 끝나므로 결과에 영향이 없습니다.
public static class SpcEvaluator
{
    public readonly record struct Point(double Value, DateTimeOffset MeasuredAt);

    public readonly record struct Violation(string Rule, double Value, DateTimeOffset MeasuredAt);

    public sealed record Result(List<Violation> Violations, int Evaluated);

    public static Result Evaluate(
        IReadOnlyCollection<Point> storedTail, IEnumerable<Point> batch, double center, double sigma, IReadOnlyCollection<string> rules)
    {
        DateTimeOffset? latestStored = storedTail.Count == 0 ? null : storedTail.Max(point => point.MeasuredAt);
        var points = storedTail.Select(point => (Point: point, IsNew: false))
            .Concat(batch.Select(point => (Point: point, IsNew: true)))
            .OrderBy(item => item.Point.MeasuredAt)
            .ToList();
        var values = points.Select(item => item.Point.Value).ToList();

        var violations = new List<Violation>();
        var evaluated = 0;
        for (var index = 0; index < points.Count; index++)
        {
            var (point, isNew) = points[index];
            if (!isNew || point.MeasuredAt <= latestStored)
                continue;
            evaluated++;
            foreach (var rule in WesternElectricRules.Violations(values, index, center, sigma, rules))
                violations.Add(new Violation(rule, point.Value, point.MeasuredAt));
        }
        return new Result(violations, evaluated);
    }
}
