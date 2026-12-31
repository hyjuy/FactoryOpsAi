using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Identity;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

// 로트 보류 만들기, 재측정, 기록, 승인과 이벤트 차단을 HTTP로 시험합니다.
public sealed class LotHoldApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client = factory.CreateClient();
    private readonly string run = $"hold-{Guid.NewGuid():N}";
    private readonly string parameter = $"Depth-{Guid.NewGuid():N}";
    private string code = "";
    private int next;

    [Fact]
    public async Task LimitsAreCheckedAndChangingThemDoesNotChangeAnExistingHold()
    {
        await Prepare();
        await SignIn(factory.Technician);
        object[] invalid =
        [
            Limit(43.9, 43.9), Limit(43.9, 43.5), Limit(specLower: 43.6), Limit(specUpper: 43.8), Limit(agreeWithin: -0.1),
            new { controlLower = 1, controlUpper = 2, specLower = 0, specUpper = 3 }
        ];
        foreach (var body in invalid)
            Assert.Equal(HttpStatusCode.BadRequest, (await client.PutAsJsonAsync(LimitUrl, body)).StatusCode);
        // 관리 한계와 규격이 같아도 됩니다.
        Assert.Equal(HttpStatusCode.OK, (await client.PutAsJsonAsync(LimitUrl, Limit(43.4, 44.0))).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await client.PutAsJsonAsync(LimitUrl, Limit())).StatusCode);
        foreach (var user in new[] { factory.Operator, factory.Manager })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.Forbidden, (await client.PutAsJsonAsync(LimitUrl, Limit())).StatusCode);
            var stored = Assert.Single(await client.GetFromJsonAsync<List<StoredLimit>>("/api/product-limits") ?? [], item => item.Parameter == parameter);
            Assert.Equal(new StoredLimit(parameter, 43.5, 43.9, 43.4, 44.0, 0.1, factory.Technician), stored);
        }

        var hold = await Hold("L1", 43.95);
        await SignIn(factory.Technician);
        Assert.Equal(HttpStatusCode.OK, (await client.PutAsJsonAsync(LimitUrl, Limit(42, 43, 41, 43.1, 9))).StatusCode);
        hold = await Ok(Step(hold.Id, "remeasure", new { value = 44.0 }));
        Assert.Equal((43.5, 43.9, 43.4, 44.0, 0.1, true), (hold.ControlLower, hold.ControlUpper, hold.SpecLower, hold.SpecUpper, hold.AgreeWithin, hold.JudgedInSpec));
    }

    [Fact]
    public async Task MeasurementsWithinLimitsMakeNoHoldAndInvalidOnesAreRejected()
    {
        await Prepare();
        foreach (var value in new[] { 43.5, 43.7, 43.9 })
        {
            var result = await (await Measure("L1", value)).Content.ReadFromJsonAsync<Measured>();
            Assert.Equal(new Measured(true, null), result);
        }
        object[] invalid =
        [
            Body("L1", 45, name: "NoLimit"), Body("L1", 45, equipment: "unknown"), Body("L1", null), Body(" ", 45), Body("L1", 45, at: "2026-01-01T00:00:00"),
            Body("L1", 45, name: "NoLimit" + new string('x', 64))
        ];
        foreach (var body in invalid)
            Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync("/api/lot-measurements", body)).StatusCode);
        Assert.Empty(await Holds());
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync("/api/lot-holds?status=Unknown")).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync("/api/lot-holds?page=0")).StatusCode);
    }

    [Fact]
    public async Task AHoldIsReleasedOnlyAfterRemeasurementRecordAndTheManager()
    {
        await Prepare();
        var hold = await Hold("L1", 43.95);
        Assert.Equal((run, "L1", code, parameter, 43.95, At(60), "AwaitingRemeasure", factory.Operator),
            (hold.RunId, hold.LotId, hold.EquipmentCode, hold.Parameter, hold.FirstValue, hold.MeasuredAt, hold.Status, hold.HeldBy));

        async Task AssertStatus(string user, string step, object body, HttpStatusCode expected)
        {
            await SignIn(user);
            Assert.Equal(expected, (await Step(hold.Id, step, body)).StatusCode);
        }
        object released = new { decision = "Released" }, record = new { cause = "gauge", action = "cleaned" }, value = new { value = 43.95 };

        // 단계를 건너뛸 수 없습니다.
        await AssertStatus(factory.Manager, "decide", released, HttpStatusCode.Conflict);
        await AssertStatus(factory.Technician, "record", record, HttpStatusCode.Conflict);
        await AssertStatus(factory.Manager, "remeasure", value, HttpStatusCode.Forbidden);
        await AssertStatus(factory.Operator, "remeasure", new { }, HttpStatusCode.BadRequest);
        await AssertStatus(factory.Operator, "remeasure", value, HttpStatusCode.OK);
        await AssertStatus(factory.Operator, "remeasure", value, HttpStatusCode.Conflict);
        await AssertStatus(factory.Manager, "decide", released, HttpStatusCode.Conflict);
        foreach (var user in new[] { factory.Admin, factory.Operator, factory.Manager })
            await AssertStatus(user, "record", record, HttpStatusCode.Forbidden);
        await AssertStatus(factory.Technician, "record", new { cause = " ", action = "x" }, HttpStatusCode.BadRequest);
        await AssertStatus(factory.Technician, "record", record, HttpStatusCode.OK);
        await AssertStatus(factory.Technician, "record", record, HttpStatusCode.Conflict);
        foreach (var user in new[] { factory.Admin, factory.Operator, factory.Technician })
            await AssertStatus(user, "decide", released, HttpStatusCode.Forbidden);
        await AssertStatus(factory.Manager, "decide", new { decision = "AwaitingRecord" }, HttpStatusCode.BadRequest);
        foreach (var decision in new[] { "Rework", "Scrapped" }) // 규격 안
            await AssertStatus(factory.Manager, "decide", new { decision }, HttpStatusCode.Conflict);
        Assert.Equal("AwaitingApproval", Assert.Single(await Holds()).Status);

        await AssertStatus(factory.Manager, "decide", released, HttpStatusCode.OK);
        await AssertStatus(factory.Manager, "decide", released, HttpStatusCode.Conflict);
        hold = Assert.Single(await Holds("&status=Released&lotId=L1"));
        Assert.Equal((factory.Operator, factory.Technician, factory.Manager, "gauge", "cleaned"),
            (hold.RemeasuredBy, hold.RecordedBy, hold.DecidedBy, hold.Cause, hold.Action));
        Assert.True(hold.HeldAt <= hold.RemeasuredAt && hold.RemeasuredAt <= hold.RecordedAt && hold.RecordedAt <= hold.DecidedAt);
        Assert.Empty(await Holds("&status=AwaitingApproval"));
        await AssertStatus(factory.Manager, "decide", released, HttpStatusCode.Conflict);
        Assert.Equal(HttpStatusCode.NotFound, (await Step(0, "decide", released)).StatusCode);

        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/lot-holds")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await Step(hold.Id, "decide", released)).StatusCode);
    }

    [Fact]
    public async Task OneAccountWithBothRolesCannotRecordAndDecide()
    {
        await Prepare();
        var both = $"both-{Guid.NewGuid():N}";
        using (var scope = factory.Services.CreateScope())
        {
            var users = scope.ServiceProvider.GetRequiredService<UserManager<IdentityUser>>();
            var user = new IdentityUser(both);
            Assert.True((await users.CreateAsync(user, factory.Password)).Succeeded);
            Assert.True((await users.AddToRolesAsync(user, ["MaintenanceTechnician", "ProductionManager"])).Succeeded);
        }
        var hold = await Hold("L1", 43.95);
        await SignIn(both);
        await Ok(Step(hold.Id, "remeasure", new { value = 43.95 }));
        await Ok(Step(hold.Id, "record", new { cause = "c", action = "a" }));
        Assert.Equal(HttpStatusCode.Conflict, (await Step(hold.Id, "decide", new { decision = "Released" })).StatusCode);
        await SignIn(factory.Manager);
        Assert.Equal("Released", (await Ok(Step(hold.Id, "decide", new { decision = "Released" }))).Status);
    }

    [Theory]
    [InlineData("Released", 43.95, true)]
    [InlineData("Rework", 44.5, true)]
    [InlineData("Scrapped", 44.5, false)]
    public async Task AHeldLotCannotMoveOnUntilItIsReleasedOrReworked(string decision, double value, bool passes)
    {
        await Prepare();
        var before = Event("TrackIn", 50, "L1");
        await AssertStored(1, 0, before);
        await Hold("L1", value);

        // 측정 전의 이벤트와 이미 저장된 이벤트의 재전송, 다른 로트, 다른 실행은 막지 않습니다.
        await SignIn(factory.Admin);
        await AssertStored(1, 1, before, Event("TrackOut", 55, "L1"));
        await AssertStored(2, 0, Event("TrackIn", 60, "L2"), Event("TrackIn", 61, "L1") with { RunId = run + "-other" });

        var trackIn = Event("TrackIn", 60, "l1"); // 측정과 같은 시각. 로트 이름의 대소문자는 구분하지 않습니다.
        var completed = Event("LotCompleted", 70, "L1");
        async Task AssertBlocked()
        {
            await SignIn(factory.Admin);
            var stored = await EventCount();
            foreach (var item in new[] { trackIn, completed })
                Assert.Equal(HttpStatusCode.BadRequest, (await Import(Event("LotReleased", 65, "L3"), item)).StatusCode);
            Assert.Equal(stored, await EventCount());
        }
        await AssertBlocked();
        var id = Assert.Single(await Holds()).Id;
        await SignIn(factory.Operator);
        await Ok(Step(id, "remeasure", new { value }));
        await AssertBlocked();
        await SignIn(factory.Technician);
        await Ok(Step(id, "record", new { cause = "c", action = "a" }));
        await AssertBlocked();
        await SignIn(factory.Manager);
        await Ok(Step(id, "decide", new { decision }));
        if (!passes)
        {
            await AssertBlocked();
            await AssertStored(1, 0, Event("LotScrapped", 80, "L1"));
            return;
        }
        await SignIn(factory.Admin);
        await AssertStored(2, 0, trackIn, completed);

        // 다시 멈춰도 이미 저장된 이벤트의 재전송은 중복으로 성공하고, 센서 알람 이벤트는 저장만 합니다.
        await Hold("L1", value, minute: 60);
        await SignIn(factory.Admin);
        await AssertStored(0, 2, trackIn, completed);
        await AssertStored(3, 0, Event("Alarm", 90, "L1"), Event("LotHold", 90, "L1"), Event("HoldReleased", 91, "L1"));
        Assert.Equal(2, (await Holds()).Count);
        Assert.Equal(HttpStatusCode.BadRequest, (await Import(Event("LotCompleted", 92, "L1"))).StatusCode); // HoldReleased 이벤트는 보류를 풀지 못합니다.
    }

    [Fact]
    public async Task ALotWithTwoBadParametersWaitsForBothHolds()
    {
        await Prepare();
        var second = $"Oxide-{Guid.NewGuid():N}";
        (await client.PutAsJsonAsync($"/api/product-limits/{second}", Limit())).EnsureSuccessStatusCode();
        await Hold("L1", 43.95);
        Assert.Equal(HttpStatusCode.OK, (await client.PostAsJsonAsync("/api/lot-measurements", Body("L1", 43.95, name: second))).StatusCode);
        Assert.Equal(HttpStatusCode.Conflict, (await Measure("L1", 43.95)).StatusCode);
        var holds = await Holds();
        Assert.Equal(2, holds.Count);

        var trackIn = Event("TrackIn", 70, "L1");
        foreach (var hold in holds)
        {
            await SignIn(factory.Admin);
            Assert.Equal(HttpStatusCode.BadRequest, (await Import(trackIn)).StatusCode);
            await SignIn(factory.Technician);
            await Ok(Step(hold.Id, "remeasure", new { value = 43.95 }));
            await Ok(Step(hold.Id, "record", new { cause = "c", action = "a" }));
            await SignIn(factory.Manager);
            await Ok(Step(hold.Id, "decide", new { decision = "Released" }));
        }
        await SignIn(factory.Admin);
        await AssertStored(1, 0, trackIn);
    }

    [Fact]
    public async Task SimultaneousRequestsMakeOneHoldAndOneDecision()
    {
        await Prepare();
        await SignIn(factory.Operator);
        var made = await Task.WhenAll(Enumerable.Range(0, 4).Select(_ => Measure("L1", 44.5)));
        Assert.Single(made, item => item.StatusCode == HttpStatusCode.OK);
        Assert.Equal(3, made.Count(item => item.StatusCode == HttpStatusCode.Conflict));
        var id = Assert.Single(await Holds()).Id;
        await Ok(Step(id, "remeasure", new { value = 44.5 }));
        await SignIn(factory.Technician);
        await Ok(Step(id, "record", new { cause = "c", action = "a" }));

        await SignIn(factory.Manager);
        string[] decisions = ["Rework", "Scrapped", "Rework", "Scrapped"];
        var decided = await Task.WhenAll(decisions.Select(decision => Step(id, "decide", new { decision })));
        var winner = Assert.Single(decided, item => item.StatusCode == HttpStatusCode.OK);
        Assert.Equal(3, decided.Count(item => item.StatusCode == HttpStatusCode.Conflict));
        Assert.Equal((await winner.Content.ReadFromJsonAsync<HoldRow>())!.Status, Assert.Single(await Holds()).Status);
    }

    [Fact]
    public async Task ASensorAlarmMakesNoHold()
    {
        await Prepare();
        Assert.Equal(HttpStatusCode.OK, (await client.PutAsJsonAsync($"/api/spc/limits/{code}/RfPower", new { center = 500, sigma = 10, rules = new[] { "WE1" } })).StatusCode);
        var response = await client.PostAsJsonAsync("/api/imports/sensor-readings", new
        {
            source = "Simulation", runId = run,
            records = new[] { new { equipmentCode = code, parameter = "RfPower", value = 600.0, measuredAt = At(60), lotId = "L1" } }
        });
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var alarms = await client.GetFromJsonAsync<JsonElement>($"/api/alarms?runId={run}");
        Assert.Equal("WE1", Assert.Single(alarms.GetProperty("items").EnumerateArray()).GetProperty("rule").GetString());
        Assert.Empty(await Holds());
        await AssertStored(1, 0, Event("TrackIn", 60, "L1"));
    }

    private string LimitUrl => $"/api/product-limits/{parameter}";
    private static object Limit(double controlLower = 43.5, double controlUpper = 43.9, double specLower = 43.4, double specUpper = 44.0, double agreeWithin = 0.1) =>
        new { controlLower, controlUpper, specLower, specUpper, agreeWithin };
    private static DateTimeOffset At(double minute) => new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero).AddMinutes(minute);
    private static string Text(double minute) => At(minute).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");

    private sealed record EventRow(string RunId, string EventId, string OccurredAt, string EquipmentCode, string EventType, string LotId);
    private EventRow Event(string type, double minute, string lot) =>
        new(run, $"e{++next:000}", Text(minute), type is "TrackIn" or "TrackOut" or "Alarm" or "LotHold" ? code : "", type, lot);

    // 관리자로 설비와 한계를 만듭니다.
    private async Task Prepare()
    {
        await SignIn(factory.Admin);
        code = $"HOLD-{Guid.NewGuid():N}".ToUpperInvariant();
        (await client.PostAsJsonAsync("/api/equipment", new { code, name = "Hold test", type = "Etch", bay = "ETCH" })).EnsureSuccessStatusCode();
        (await client.PutAsJsonAsync(LimitUrl, Limit())).EnsureSuccessStatusCode();
    }

    private object Body(string lotId, double? value, string? name = null, string? equipment = null, string? at = null) =>
        new { runId = run, lotId, equipmentCode = equipment ?? code, parameter = name ?? parameter, value, measuredAt = at ?? Text(60) };

    private Task<HttpResponseMessage> Measure(string lot, double value, double minute = 60) =>
        client.PostAsJsonAsync("/api/lot-measurements", Body(lot, value, at: Text(minute)));

    private async Task<HoldRow> Hold(string lot, double value, double minute = 60)
    {
        await SignIn(factory.Operator);
        var response = await Measure(lot, value, minute);
        Assert.True(response.IsSuccessStatusCode, await response.Content.ReadAsStringAsync());
        var result = (await response.Content.ReadFromJsonAsync<Measured>())!;
        Assert.False(result.InControl);
        return result.Hold!;
    }

    private Task<HttpResponseMessage> Step(long id, string step, object body) => client.PostAsJsonAsync($"/api/lot-holds/{id}/{step}", body);

    private static async Task<HoldRow> Ok(Task<HttpResponseMessage> request)
    {
        var response = await request;
        Assert.True(response.IsSuccessStatusCode, await response.Content.ReadAsStringAsync());
        return (await response.Content.ReadFromJsonAsync<HoldRow>())!;
    }

    private async Task<List<HoldRow>> Holds(string query = "") => (await client.GetFromJsonAsync<Page>($"/api/lot-holds?runId={run}{query}"))!.Items;
    private async Task<int> EventCount() => (await client.GetFromJsonAsync<JsonElement>($"/api/lot-events?runId={run}")).GetProperty("totalCount").GetInt32();
    private Task<HttpResponseMessage> Import(params EventRow[] records) => client.PostAsJsonAsync("/api/imports/lot-events", new { records });

    private async Task AssertStored(int stored, int duplicates, params EventRow[] records)
    {
        var response = await Import(records);
        Assert.True(response.IsSuccessStatusCode, await response.Content.ReadAsStringAsync());
        Assert.Equal(new Counts(stored, duplicates), await response.Content.ReadFromJsonAsync<Counts>());
    }

    private async Task SignIn(string user)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName = user, password = factory.Password });
        response.EnsureSuccessStatusCode();
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", body.RootElement.GetProperty("accessToken").GetString());
    }

    private sealed record Counts(int Stored, int Duplicates);
    private sealed record Measured(bool InControl, HoldRow? Hold);
    private sealed record Page(List<HoldRow> Items);
    private sealed record StoredLimit(string Parameter, double ControlLower, double ControlUpper, double SpecLower, double SpecUpper, double AgreeWithin, string UpdatedBy);
    private sealed record HoldRow(
        long Id, string RunId, string LotId, string EquipmentCode, string Parameter, string Status, double FirstValue, DateTimeOffset MeasuredAt,
        double ControlLower, double ControlUpper, double SpecLower, double SpecUpper, double AgreeWithin, string HeldBy, DateTimeOffset HeldAt,
        double? JudgedValue, bool? JudgedInSpec, string? RemeasuredBy, DateTimeOffset? RemeasuredAt,
        string? Cause, string? Action, string? RecordedBy, DateTimeOffset? RecordedAt, string? DecidedBy, DateTimeOffset? DecidedAt);
}
