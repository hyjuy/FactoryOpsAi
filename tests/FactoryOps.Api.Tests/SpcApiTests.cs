using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using FactoryOps.Api.Spc;
using Xunit;

// 센서값 수집, SPC 관리 한계, 알람 API를 HTTP로 시험합니다. 테스트마다 새 설비를 만들어 서로 섞이지 않게 합니다.
public sealed class SpcApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private const string ImportUrl = "/api/imports/sensor-readings";
    private static readonly DateTimeOffset Start = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task ReadingsAreStoredWithSourceAndRunIdAndPaged()
    {
        var (id, code) = await CreateEquipment("Etch");
        await SignIn(factory.Admin);
        var records = Enumerable.Range(0, 25)
            .Select(i => new { equipmentCode = code.ToLowerInvariant(), parameter = i % 2 == 0 ? "RfPower" : "ChamberPressure", value = 100.0 + i, measuredAt = Start.AddMinutes(i), lotId = $"LOT-{i:000}" })
            .Reverse() // 요청 안의 순서는 시각 순이 아니어도 됩니다.
            .ToArray();
        var response = await Import(records, runId: "sensor-run-1");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var imported = (await response.Content.ReadFromJsonAsync<ImportResult>())!;
        Assert.Equal(25, imported.Imported);
        Assert.Equal(0, imported.Evaluated); // 관리 한계가 없으면 판정하지 않음

        await SignIn(factory.Operator);
        var url = $"/api/equipment/{id}/sensor-readings";
        var page3 = await GetPage<Reading>($"{url}?pageSize=10&page=3");
        Assert.Equal(25, page3.TotalCount);
        Assert.Equal([120.0, 121, 122, 123, 124], page3.Items.Select(item => item.Value));
        var first = (await GetPage<Reading>($"{url}?pageSize=1")).Items.Single();
        Assert.Equal(("RfPower", 100.0, Start, "LOT-000", "Simulation", "sensor-run-1"), (first.Parameter, first.Value, first.MeasuredAt, first.LotId, first.Source, first.RunId));

        var filtered = await GetPage<Reading>($"{url}?parameter=RfPower&from={Escape(Start.AddMinutes(4))}&to={Escape(Start.AddMinutes(10))}&runId=sensor-run-1");
        Assert.Equal([104.0, 106, 108], filtered.Items.Select(item => item.Value));
        Assert.Equal(0, (await GetPage<Reading>($"{url}?runId=other-run")).TotalCount);

        foreach (var query in new[] { "pageSize=0", "pageSize=5001", "page=0", "parameter=Unknown", $"from={Escape(Start)}&to={Escape(Start)}" })
            Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync($"{url}?{query}")).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/equipment/0/sensor-readings")).StatusCode);
    }

    [Theory]
    [InlineData("unknown-code", "RfPower", 1.0, "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "HeaterTemperature", 1.0, "2026-01-01T03:00:00Z")] // Deposition 항목을 Etch 설비에
    [InlineData("{code}", "rfpower", 1.0, "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "RfPower", null, "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "RfPower", 1.0, null)]
    [InlineData("{code}", "RfPower", 1.0, "2026-01-01T01:00:00Z")] // 요청 안의 0번 기록과 같은 시각
    [InlineData("{code}", "RfPower", 1.0, "2026-01-01T00:00:00Z")] // DB에 이미 있는 값
    public async Task InvalidReadingRejectsTheWholeBatchAndReportsItsIndex(string code, string parameter, double? value, string? measuredAt)
    {
        var (id, equipmentCode) = await CreateEquipment("Etch");
        await SignIn(factory.Admin);
        Assert.Equal(HttpStatusCode.OK, (await Import([new { equipmentCode, parameter = "RfPower", value = 1.0, measuredAt = Start }], runId: "dup")).StatusCode);

        var response = await Import(
        [
            new { equipmentCode, parameter = "RfPower", value = 1.0, measuredAt = (DateTimeOffset?)Start.AddHours(1) },
            new { equipmentCode, parameter = "ChamberPressure", value = 1.0, measuredAt = (DateTimeOffset?)Start.AddHours(1) },
            new { equipmentCode = code.Replace("{code}", equipmentCode), parameter, value, measuredAt = measuredAt is null ? (DateTimeOffset?)null : DateTimeOffset.Parse(measuredAt) }
        ], runId: "dup");
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Equal(2, problem.RootElement.GetProperty("index").GetInt32());
        Assert.Equal(1, (await GetPage<Reading>($"/api/equipment/{id}/sensor-readings")).TotalCount);
    }

    [Fact]
    public async Task SameTimeIsAllowedInAnotherRunAndRunsAreEvaluatedSeparately()
    {
        var (_, code) = await CreateEquipment("Deposition");
        await SetLimit(code, "GasFlow", 100, 2, ["WE4"]);
        await SignIn(factory.Admin);
        var high = Points(code, "GasFlow", Enumerable.Repeat(101.0, 8));
        Assert.Equal(1, (await (await Import(high, runId: "run-a")).Content.ReadFromJsonAsync<ImportResult>())!.AlarmsCreated);
        // 같은 시각이라도 다른 RunId는 다른 흐름이므로, run-b는 아직 7점뿐이라 알람이 없습니다.
        var result = (await (await Import(high.Take(7).ToArray(), runId: "run-b")).Content.ReadFromJsonAsync<ImportResult>())!;
        Assert.Equal((7, 7, 0), (result.Imported, result.Evaluated, result.AlarmsCreated));

        var alarm = Assert.Single(await Alarms($"equipmentCode={code}"));
        Assert.Equal(("WE4", "run-a", "Simulation", 1), (alarm.Rule, alarm.RunId, alarm.Source, alarm.Occurrences));
    }

    [Fact]
    public async Task RulesAreEvaluatedAcrossBatchesAndOpenAlarmsCountOccurrences()
    {
        var (equipmentId, code) = await CreateEquipment("Etch");
        await SetLimit(code, "EscTemperature", 60, 0.5, ["WE1", "WE4"]);
        await SignIn(factory.Admin);

        // 1) 7점이 모두 center 위: 아직 WE4 아님
        var first = await ImportOk(Points(code, "EscTemperature", Enumerable.Repeat(60.2, 7)));
        Assert.Equal((7, 0, 0), (first.Evaluated, first.Violations, first.AlarmsCreated));

        // 2) 다음 요청의 1점이 8점째: 요청을 넘어 WE4 위반
        var second = await ImportOk(Points(code, "EscTemperature", [60.3], startIndex: 7));
        Assert.Equal((1, 1, 1, 0), (second.Evaluated, second.Violations, second.AlarmsCreated, second.AlarmsUpdated));
        var alarm = Assert.Single(await Alarms($"equipmentCode={code}"));
        Assert.Equal((equipmentId, code, "EscTemperature", "WE4", 60.3, Start.AddHours(7), "Open", 1),
            (alarm.EquipmentId, alarm.EquipmentCode, alarm.Parameter, alarm.Rule, alarm.Value, alarm.MeasuredAt, alarm.Status, alarm.Occurrences));

        // 3) 9·10점째도 위반이지만 Open 알람이 있으므로 횟수만 늘어납니다. 10점째는 WE1도 위반해 새 알람입니다.
        var third = await ImportOk(Points(code, "EscTemperature", [60.1, 61.6], startIndex: 8));
        Assert.Equal((3, 1, 1), (third.Violations, third.AlarmsCreated, third.AlarmsUpdated));
        var alarms = await Alarms($"equipmentCode={code}&status=Open");
        var we4 = alarms.Single(item => item.Rule == "WE4");
        Assert.Equal((3, 61.6, Start.AddHours(9), 60.3), (we4.Occurrences, we4.LastValue, we4.LastMeasuredAt, we4.Value));
        Assert.Equal(61.6, alarms.Single(item => item.Rule == "WE1").Value);

        // 4) 이미 판정한 시각보다 이른 값은 저장만 하고 판정하지 않습니다 (3σ 밖이어도 알람 없음).
        var late = await ImportOk([new { equipmentCode = code, parameter = "EscTemperature", value = 70.0, measuredAt = Start.AddHours(-1) }]);
        Assert.Equal((1, 0, 0), (late.Imported, late.Evaluated, late.Violations));

        // 5) 확인 처리 후에는 Open 알람이 없으므로 다음 위반은 새 알람이 됩니다.
        await SignIn(factory.Operator);
        var acknowledged = await Post<Alarm>($"/api/alarms/{we4.Id}/acknowledge", null);
        Assert.Equal(("Acknowledged", factory.Operator), (acknowledged.Status, acknowledged.AcknowledgedBy));
        Assert.NotNull(acknowledged.AcknowledgedAt);
        await SignIn(factory.Admin);
        var next = await ImportOk(Points(code, "EscTemperature", [60.2], startIndex: 10));
        Assert.Equal((1, 0), (next.AlarmsCreated, next.AlarmsUpdated));
        Assert.Equal(2, (await Alarms($"equipmentCode={code}&status=Open")).Length);
        Assert.Single(await Alarms($"equipmentCode={code}&status=Acknowledged"));
    }

    [Fact]
    public async Task AlarmLifecycleAndPermissions()
    {
        var (_, code) = await CreateEquipment("Etch");
        await SetLimit(code, "RfPower", 500, 10, ["WE1"]);
        await SignIn(factory.Admin);
        await ImportOk(Points(code, "RfPower", [540]));
        var lifecycle = Assert.Single(await Alarms($"equipmentCode={code}"));

        // 생산관리자는 조회만 합니다.
        await SignIn(factory.Manager);
        Assert.Single(await Alarms($"equipmentCode={code}"));
        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsync($"/api/alarms/{lifecycle.Id}/acknowledge", null)).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsJsonAsync($"/api/alarms/{lifecycle.Id}/close", new { action = "x" })).StatusCode);

        // 작업자는 확인만 하고 닫지 못합니다. 두 번 확인하면 409입니다.
        await SignIn(factory.Operator);
        Assert.Equal(HttpStatusCode.OK, (await client.PostAsync($"/api/alarms/{lifecycle.Id}/acknowledge", null)).StatusCode);
        Assert.Equal(HttpStatusCode.Conflict, (await client.PostAsync($"/api/alarms/{lifecycle.Id}/acknowledge", null)).StatusCode);
        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsJsonAsync($"/api/alarms/{lifecycle.Id}/close", new { action = "x" })).StatusCode);

        // 확인된 알람만 있으므로 다음 위반은 새 Open 알람입니다. 목록은 최근 위반부터입니다.
        await SignIn(factory.Admin);
        await ImportOk(Points(code, "RfPower", [500, 455], startIndex: 1));
        var alarms = await Alarms($"equipmentCode={code}");
        Assert.Equal([Start.AddHours(2), Start], alarms.Select(item => item.MeasuredAt));
        Assert.Equal(["Open", "Acknowledged"], alarms.Select(item => item.Status));
        var closeDirect = alarms[0];

        // 정비 담당자가 조치 내용을 적고 닫습니다. 조치 내용이 없으면 400, 닫힌 알람은 다시 닫거나 확인할 수 없습니다.
        await SignIn(factory.Technician);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync($"/api/alarms/{lifecycle.Id}/close", new { action = " " })).StatusCode);
        var closed = await Post<Alarm>($"/api/alarms/{lifecycle.Id}/close", new { action = "RF 매칭 박스 점검" });
        Assert.Equal(("Closed", factory.Technician, "RF 매칭 박스 점검", factory.Operator), (closed.Status, closed.ClosedBy, closed.Action, closed.AcknowledgedBy));
        Assert.Equal(HttpStatusCode.Conflict, (await client.PostAsJsonAsync($"/api/alarms/{lifecycle.Id}/close", new { action = "again" })).StatusCode);
        Assert.Equal(HttpStatusCode.Conflict, (await client.PostAsync($"/api/alarms/{lifecycle.Id}/acknowledge", null)).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.PostAsync("/api/alarms/0/acknowledge", null)).StatusCode);

        // Open 알람은 확인 없이 바로 닫을 수 있습니다 (관리자).
        await SignIn(factory.Admin);
        var direct = await Post<Alarm>($"/api/alarms/{closeDirect.Id}/close", new { action = "센서 교정" });
        Assert.Equal(("Closed", (string?)null), (direct.Status, direct.AcknowledgedBy));

        Assert.Equal(2, (await Alarms($"equipmentCode={code}&status=Closed")).Length);
        Assert.Empty(await Alarms($"equipmentCode={code}&status=Open"));
        Assert.Single(await Alarms($"equipmentCode={code}&from={Escape(Start.AddHours(1))}&to={Escape(Start.AddHours(3))}"));
        foreach (var query in new[] { "status=open", "pageSize=0", $"from={Escape(Start)}&to={Escape(Start)}" })
            Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync($"/api/alarms?{query}")).StatusCode);
    }

    [Fact]
    public async Task LimitsAreSetByAdministratorOrTechnicianAndValidated()
    {
        var (equipmentId, code) = await CreateEquipment("Deposition");
        await SignIn(factory.Technician);
        var limit = await Put<Limit>($"/api/spc/limits/{code.ToLowerInvariant()}/HeaterTemperature", new { center = 400.0, sigma = 1.5, rules = new[] { "WE4", "WE1" } });
        Assert.Equal((equipmentId, code, 404.5, 395.5, factory.Technician), (limit.EquipmentId, limit.EquipmentCode, limit.Ucl, limit.Lcl, limit.UpdatedBy));
        Assert.Equal(["WE1", "WE4"], limit.Rules);

        // 다시 PUT하면 같은 한계를 바꿉니다.
        await SignIn(factory.Admin);
        await Put<Limit>($"/api/spc/limits/{code}/HeaterTemperature", new { center = 401.0, sigma = 2.0, rules = Array.Empty<string>() });
        await SignIn(factory.Manager);
        var listed = Assert.Single((await client.GetFromJsonAsync<Limit[]>($"/api/spc/limits?equipmentCode={code}"))!);
        Assert.Equal((401.0, 2.0, 0), (listed.Center, listed.Sigma, listed.Rules.Length));

        foreach (var user in new[] { factory.Manager, factory.Operator })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.Forbidden, (await client.PutAsJsonAsync($"/api/spc/limits/{code}/GasFlow", new { center = 1.0, sigma = 1.0, rules = new[] { "WE1" } })).StatusCode);
        }

        await SignIn(factory.Admin);
        object[] invalid =
        [
            new { center = 1.0, sigma = 0.0, rules = new[] { "WE1" } },
            new { center = 1.0, sigma = -1.0, rules = new[] { "WE1" } },
            new { center = 1.0, sigma = 1.0, rules = new[] { "WE5" } },
            new { center = 1.0, sigma = 1.0, rules = new[] { "WE1", "WE1" } },
            new { center = 1.0, sigma = 1.0 },
            new { sigma = 1.0, rules = new[] { "WE1" } }
        ];
        foreach (var body in invalid)
            Assert.Equal(HttpStatusCode.BadRequest, (await client.PutAsJsonAsync($"/api/spc/limits/{code}/GasFlow", body)).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PutAsJsonAsync($"/api/spc/limits/{code}/RfPower", new { center = 1.0, sigma = 1.0, rules = new[] { "WE1" } })).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.PutAsJsonAsync("/api/spc/limits/NO-SUCH-TOOL/GasFlow", new { center = 1.0, sigma = 1.0, rules = new[] { "WE1" } })).StatusCode);
    }

    [Fact]
    public async Task OnlyAdministratorImportsAndEveryRoleReads()
    {
        var (id, code) = await CreateEquipment("Etch");
        foreach (var user in new[] { factory.Operator, factory.Technician, factory.Manager })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.Forbidden, (await Import(Points(code, "RfPower", [1.0]))).StatusCode);
        }
        foreach (var user in new[] { factory.Admin, factory.Operator, factory.Technician, factory.Manager })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync($"/api/equipment/{id}/sensor-readings")).StatusCode);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/spc/limits")).StatusCode);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/alarms?pageSize=1")).StatusCode);
        }
        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/alarms")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Import(Points(code, "RfPower", [1.0]))).StatusCode);
    }

    [Fact]
    public async Task TenThousandReadingsInTwoChunksGiveTheSameAlarmsAsTheRuleMath()
    {
        // 설비 4대 × 항목 1개 × 2,500점을 5,000건씩 두 번에 보냅니다. 두 번째 요청은 앞 요청의 최근 7점으로 창을 잇습니다.
        var equipment = new List<string>();
        for (var i = 0; i < 4; i++)
            equipment.Add((await CreateEquipment("Etch")).Code);
        foreach (var code in equipment)
            await SetLimit(code, "ChamberPressure", 0, 1, ["WE1", "WE2", "WE3", "WE4"]);
        await SignIn(factory.Admin);

        var values = Enumerable.Range(0, 2500).Select(i => 1.2 * Math.Sin(i * 0.37) + 0.9 * Math.Sin(i * 2.3)).ToList();
        var expected = Enumerable.Range(0, values.Count).Sum(i => WesternElectricRules.Violations(values, i, 0, 1, WesternElectricRules.All).Count);
        Assert.True(expected > 0);
        var records = equipment
            .SelectMany(code => values.Select((value, i) => new { equipmentCode = code, parameter = "ChamberPressure", value, measuredAt = Start.AddMinutes(i) }))
            .ToList();
        // 시각으로 나누면 설비마다 두 요청에 걸칩니다.
        var chunks = records.OrderBy(item => item.measuredAt).Chunk(5000).ToList();
        Assert.Equal(2, chunks.Count);

        var total = 0;
        foreach (var chunk in chunks)
        {
            var result = await ImportOk(chunk);
            Assert.Equal(5000, result.Evaluated);
            total += result.Violations;
        }
        Assert.Equal(expected * 4, total);
        // 규칙마다 Open 알람 하나에 모든 위반이 모입니다.
        var alarms = await Alarms($"equipmentCode={equipment[0]}&pageSize=1000");
        Assert.Equal(expected, alarms.Sum(item => item.Occurrences));
        Assert.Equal(alarms.Length, alarms.Select(item => item.Rule).Distinct().Count());
    }

    private static object[] Points(string code, string parameter, IEnumerable<double> values, int startIndex = 0) =>
        values.Select((value, i) => (object)new { equipmentCode = code, parameter, value, measuredAt = Start.AddHours(startIndex + i) }).ToArray();

    private Task<HttpResponseMessage> Import(IEnumerable<object> records, string runId = "spc-test") =>
        client.PostAsJsonAsync(ImportUrl, new { source = "Simulation", runId, records });

    private async Task<ImportResult> ImportOk(IEnumerable<object> records)
    {
        var response = await Import(records);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<ImportResult>())!;
    }

    private async Task<Alarm[]> Alarms(string query) => (await GetPage<Alarm>($"/api/alarms?{query}")).Items;

    private async Task<Paged<T>> GetPage<T>(string url)
    {
        var response = await client.GetAsync(url);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<Paged<T>>())!;
    }

    private async Task<T> Post<T>(string url, object? body)
    {
        var response = body is null ? await client.PostAsync(url, null) : await client.PostAsJsonAsync(url, body);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<T>())!;
    }

    private async Task<T> Put<T>(string url, object body)
    {
        var response = await client.PutAsJsonAsync(url, body);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<T>())!;
    }

    private async Task SetLimit(string code, string parameter, double center, double sigma, string[] rules)
    {
        await SignIn(factory.Technician);
        await Put<Limit>($"/api/spc/limits/{code}/{parameter}", new { center, sigma, rules });
    }

    private async Task<(int Id, string Code)> CreateEquipment(string type)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = $"spc-{Guid.NewGuid():N}", name = type, type, bay = "BAY-01" });
        response.EnsureSuccessStatusCode();
        var item = (await response.Content.ReadFromJsonAsync<EquipmentResponse>())!;
        return (item.Id, item.Code);
    }

    private async Task SignIn(string userName)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName, password = factory.Password });
        response.EnsureSuccessStatusCode();
        var token = Assert.IsType<TokenResponse>(await response.Content.ReadFromJsonAsync<TokenResponse>());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token.AccessToken);
    }

    private static string Escape(DateTimeOffset value) => Uri.EscapeDataString(value.ToString("O"));

    private sealed record ImportResult(int Imported, int Evaluated, int Violations, int AlarmsCreated, int AlarmsUpdated);
    private sealed record Paged<T>(T[] Items, int Page, int PageSize, int TotalCount);
    private sealed record Reading(long Id, int EquipmentId, string Parameter, double Value, DateTimeOffset MeasuredAt, string? LotId, string Source, string? RunId);
    private sealed record Limit(int EquipmentId, string EquipmentCode, string Parameter, double Center, double Sigma, double Ucl, double Lcl, string[] Rules, string UpdatedBy);
    private sealed record Alarm(
        long Id, int EquipmentId, string EquipmentCode, string Parameter, string Rule, double Value, DateTimeOffset MeasuredAt,
        double LastValue, DateTimeOffset LastMeasuredAt, int Occurrences, string Status,
        string? AcknowledgedBy, DateTimeOffset? AcknowledgedAt, string? ClosedBy, string? Action, string Source, string? RunId);
    private sealed record EquipmentResponse(int Id, string Code);
    private sealed record TokenResponse(string AccessToken);
}
