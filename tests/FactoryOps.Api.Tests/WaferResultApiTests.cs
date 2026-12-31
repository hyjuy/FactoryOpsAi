using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Xunit;

// 웨이퍼 실측·예측값의 저장, 거부, 재측정 안내를 HTTP로 시험합니다.
public sealed class WaferResultApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private const string ImportUrl = "/api/imports/wafer-results";
    private readonly HttpClient client = factory.CreateClient();

    private static object Row(string code, string parameter, double? value, int? wafer = 1, string? lot = "2024-07-02", string? recipe = "R1") =>
        new { equipmentCode = code, lotId = lot, waferNo = wafer, recipe, parameter, value };

    [Fact]
    public async Task ValuesKeepTheirSourceRecipeAndWaferKeyExactly()
    {
        var (id, code) = await CreateEquipment("Etch");
        Assert.Equal(HttpStatusCode.OK, (await Import("Measured", "raw", Row(code.ToLowerInvariant(), "OesEtchLogratioMedian", 3.9076075553894043, 7))).StatusCode);

        await SignIn(factory.Operator);
        var item = Assert.Single((await List(id)).Items);
        Assert.Equal(new Result("raw", "2024-07-02", 7, "R1", "OesEtchLogratioMedian", 3.9076075553894043, "Measured"), item);
        Assert.Empty((await List(id, "?runId=other")).Items);
        Assert.Empty((await List(id, "?lotId=other")).Items);
        Assert.Single((await List(id, "?parameter=OesEtchLogratioMedian")).Items);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync($"/api/equipment/{id}/wafer-results?parameter=Unknown")).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/equipment/0/wafer-results")).StatusCode);
    }

    [Fact]
    public async Task ResendingTheSameValuesIsRejectedAndTheCountDoesNotChange()
    {
        var (id, code) = await CreateEquipment("Etch");
        var rows = Enumerable.Range(1, 10).Select(wafer => Row(code, "MeasuredDepth", 43.5 + wafer, wafer)).ToArray();
        Assert.Equal(HttpStatusCode.OK, (await Import("Measured", "raw", rows)).StatusCode);
        Assert.Equal(0, await ErrorIndex(await Import("Measured", "raw", rows)));
        // 새 값 사이에 이미 있는 값이 하나 섞여도 전체를 저장하지 않습니다.
        Assert.Equal(1, await ErrorIndex(await Import("Measured", "raw", Row(code, "MeasuredDepth", 1, 11), Row(code, "MeasuredDepth", 1, 10))));
        Assert.Equal(10, (await List(id)).TotalCount);
    }

    [Fact]
    public async Task SimultaneousResendsStoreOnlyOneCopy()
    {
        var (id, code) = await CreateEquipment("Etch");
        var responses = await Task.WhenAll(Enumerable.Range(0, 4).Select(_ => Import("Measured", "raw", Row(code, "MeasuredDepth", 43.5))));
        Assert.Single(responses, response => response.StatusCode == HttpStatusCode.OK);
        Assert.Equal(3, responses.Count(response => response.StatusCode == HttpStatusCode.BadRequest));
        Assert.Equal(1, (await List(id)).TotalCount);
    }

    [Fact]
    public async Task InvalidRowsRejectTheWholeRequest()
    {
        var (id, code) = await CreateEquipment("Etch");
        var (_, photo) = await CreateEquipment("Photo");
        object[] invalid =
        [
            Row("unknown", "MeasuredDepth", 1), Row(photo, "MeasuredDepth", 1), Row(code, "ChamberPressure", 1), Row(code, "measureddepth", 1),
            Row(code, "PredictedDepth", 1), // 예측값을 실측이라고 보냄
            Row(code, "MeasuredDepth", null), Row(code, "MeasuredDepth", 1, 0), Row(code, "MeasuredDepth", 1, 26), Row(code, "MeasuredDepth", 1, null),
            Row(code, "MeasuredDepth", 1, lot: " "), Row(code, "MeasuredDepth", 1, recipe: null), Row(code, "Sf6Seconds", 2) // 요청 안의 중복
        ];
        foreach (var row in invalid)
            Assert.Equal(1, await ErrorIndex(await Import("Measured", "raw", Row(code, "Sf6Seconds", 1), row)));
        // 새 항목도 출처가 틀리면 함께 보낸 옳은 값까지 저장하지 않습니다.
        foreach (var parameter in new[] { "CorrectedDepth", "GaugeJumpPoints" })
            Assert.Equal(1, await ErrorIndex(await Import("Measured", "raw", Row(code, "FailedStrikes", 1), Row(code, parameter, 1))));
        Assert.Equal(1, await ErrorIndex(await Import("Model", "fix", Row(code, "CorrectedDepth", 1), Row(code, "FailedStrikes", 1))));
        foreach (var source in new[] { "Simulation", "Manual", null })
            Assert.Equal(HttpStatusCode.BadRequest, (await Import(source, "raw", Row(code, "MeasuredDepth", 1))).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Import("Measured", null, Row(code, "MeasuredDepth", 1))).StatusCode);
        Assert.Equal(0, (await List(id)).TotalCount);
    }

    [Fact]
    public async Task OnlyAdministratorsImportAndAnonymousUsersReadNothing()
    {
        var (id, code) = await CreateEquipment("Etch");
        await SignIn(factory.Operator);
        Assert.Equal(HttpStatusCode.Forbidden, (await Import("Measured", "raw", Row(code, "MeasuredDepth", 1))).StatusCode);
        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync($"/api/equipment/{id}/wafer-results")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync($"/api/equipment/{id}/depth-review?modelRunId=m&measuredRunId=r&goal=1&tolerance=1")).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/wafers.html")).StatusCode); // 화면 틀에는 자료가 없습니다.
    }

    [Fact]
    public async Task DepthReviewAsksToMeasureWafersOutsideToleranceOrWithUnusualProcess()
    {
        var (id, code) = await CreateEquipment("Etch");
        await Import("Model", "m1",
            Row(code, "PredictedDepth", 43.8, 1), Row(code, "PredictedDepthHalfWidth", 0.15, 1), Row(code, "UnusualProcess", 0, 1),
            Row(code, "PredictedDepth", 44.0, 2), Row(code, "PredictedDepth", 43.7, 10), Row(code, "UnusualProcess", 1, 10));
        await Import("Model", "m2", Row(code, "PredictedDepth", 10, 1));
        await Import("Measured", "raw", Row(code, "MeasuredDepth", 43.9, 1), Row(code, "MeasuredDepth", 43.6, 3));

        await SignIn(factory.Operator);
        var url = $"/api/equipment/{id}/depth-review?modelRunId=m1&measuredRunId=raw&goal=43.7";
        Assert.Equal(
            [
                new Review("2024-07-02", 1, 43.8, 0.15, 43.9, false, null),
                new Review("2024-07-02", 2, 44.0, null, null, true, "OutOfTolerance"),
                new Review("2024-07-02", 10, 43.7, null, null, true, "UnusualProcess")
            ],
            await client.GetFromJsonAsync<List<Review>>(url + "&tolerance=0.2"));
        Assert.False((await client.GetFromJsonAsync<List<Review>>(url + "&tolerance=0.5"))![1].NeedsMeasurement);
        foreach (var query in new[] { url, url + "&tolerance=0", url + "&tolerance=-1" })
            Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync(query)).StatusCode);
    }

    [Fact]
    public async Task DepthReviewShowsStrikesAndCorrectedDepthWithoutChangingTheDecision()
    {
        var (id, code) = await CreateEquipment("Etch");
        // 모델 실행에도 고친 깊이가 있지만, correctedRunId로 고른 실행의 값만 보여야 합니다.
        await Import("Model", "m1", Row(code, "PredictedDepth", 43.8, 1), Row(code, "CorrectedDepth", 1, 1), Row(code, "PredictedDepth", 44.0, 2));
        await Import("Measured", "raw", Row(code, "MeasuredDepth", 43.9, 1), Row(code, "FailedStrikes", 3, 1), Row(code, "FailedStrikes", 0, 2));
        // 3번은 예측이 없으므로 목록에 나오지 않습니다.
        await Import("Model", "fix", Row(code, "CorrectedDepth", 44.1, 1), Row(code, "GaugeJumpPoints", 37, 1), Row(code, "CorrectedDepth", 44.1, 3));

        await SignIn(factory.Operator);
        var url = $"/api/equipment/{id}/depth-review?modelRunId=m1&measuredRunId=raw&goal=43.7&tolerance=0.2";
        var second = new Review("2024-07-02", 2, 44.0, null, null, true, "OutOfTolerance", 0);
        Assert.Equal([new Review("2024-07-02", 1, 43.8, null, 43.9, false, null, 3), second], await client.GetFromJsonAsync<List<Review>>(url));
        Assert.Equal([new Review("2024-07-02", 1, 43.8, null, 43.9, false, null, 3, 44.1, 37), second],
            await client.GetFromJsonAsync<List<Review>>(url + "&correctedRunId=fix"));
    }

    private async Task<(int Id, string Code)> CreateEquipment(string type)
    {
        await SignIn(factory.Admin);
        var code = $"WAFER-{Guid.NewGuid():N}".ToUpperInvariant();
        var response = await client.PostAsJsonAsync("/api/equipment", new { code, name = "Wafer test", type, bay = "ETCH" });
        response.EnsureSuccessStatusCode();
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return (body.RootElement.GetProperty("id").GetInt32(), code);
    }

    private Task<HttpResponseMessage> Import(string? source, string? runId, params object[] records) =>
        client.PostAsJsonAsync(ImportUrl, new { source, runId, records });

    private async Task<Page> List(int id, string query = "") => (await client.GetFromJsonAsync<Page>($"/api/equipment/{id}/wafer-results{query}"))!;

    private static async Task<int> ErrorIndex(HttpResponseMessage response)
    {
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return problem.RootElement.GetProperty("index").GetInt32();
    }

    private async Task SignIn(string user)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName = user, password = factory.Password });
        response.EnsureSuccessStatusCode();
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", body.RootElement.GetProperty("accessToken").GetString());
    }

    private sealed record Page(List<Result> Items, int TotalCount);
    private sealed record Result(string RunId, string LotId, int WaferNo, string Recipe, string Parameter, double Value, string Source);
    private sealed record Review(string LotId, int WaferNo, double PredictedDepth, double? HalfWidth, double? MeasuredDepth, bool NeedsMeasurement, string? Reason,
        double? FailedStrikes = null, double? CorrectedDepth = null, double? GaugeJumpPoints = null);
}
