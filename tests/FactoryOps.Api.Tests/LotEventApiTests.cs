using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Xunit;

// 로트·설비 이벤트의 저장, 중복, 순서, 거부와 이벤트에서 만든 고장·PM·상태 기록을 HTTP로 시험합니다.
public sealed class LotEventApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private const string ImportUrl = "/api/imports/lot-events";
    private readonly HttpClient client = factory.CreateClient();
    private readonly string run = $"run-{Guid.NewGuid():N}";
    private int next;

    private sealed record Event(
        string? RunId, string? EventId, string? OccurredAt, string? EquipmentCode, string? EventType, string? LotId = "",
        string? RecipeId = "", string? MaintenanceKind = "", string? Cause = "");

    // 2026-01-01 00:00 UTC에서 minute분 뒤의 이벤트. 이벤트 번호는 만들 때마다 늘어납니다.
    private Event New(string type, double minute, string code = "", string lot = "", string kind = "", string cause = "") =>
        new(run, $"e{++next:000}", At(minute), code, type, lot, lot == "" ? "" : "R1", kind, cause);

    private Event Down(double minute, string code, string cause = "Vacuum") => New("EquipmentDown", minute, code, kind: "Failure", cause: cause);
    private Event Pm(double minute, string code) => New("EquipmentDown", minute, code, kind: "PreventiveMaintenance");
    private Event Up(double minute, string code) => New("EquipmentUp", minute, code);

    private static DateTimeOffset Time(double minute) => new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero).AddMinutes(minute);
    private static string At(double minute) => Time(minute).ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");

    [Fact]
    public async Task OneLotRunIsStoredInOrderAndResendingStoresNothing()
    {
        var (id, code) = await CreateEquipment();
        Event[] events =
        [
            New("LotReleased", 0, lot: "L1"), New("LotReleased", 0, lot: "L2"),
            New("TrackIn", 10, code.ToLowerInvariant(), "L1"), Down(20, code), Up(50, code),
            New("Alarm", 55, code, "L1"), New("TrackOut", 60, code, "L1"), New("LotHold", 60, code, "L1"),
            New("TrackIn", 60, code, "L2"), New("HoldReleased", 70, lot: "L1"), New("LotCompleted", 70, lot: "L1"),
            New("TrackOut", 80, code, "L2"), New("LotScrapped", 80, lot: "L2"), Pm(80, code), Up(90, code)
        ];
        await AssertStored(events.Length, 0, events);
        // 설비 코드의 대소문자와 시각의 오프셋 표기만 다르면 같은 내용입니다.
        events[2] = events[2] with { EquipmentCode = $" {code} ", OccurredAt = "2026-01-01T09:10:00+09:00" };
        await AssertStored(0, events.Length, events);

        await SignIn(factory.Operator);
        var page = await List($"runId={run}");
        Assert.Equal(events.Length, page.TotalCount);
        Assert.Equal(events.Select(item => item.EventId), page.Items.Select(item => item.EventId)); // 같은 시각은 보낸 순서
        Assert.All(page.Items, item => Assert.Equal("Simulation", item.Source));
        Assert.Equal((code, Time(10), "TrackIn", "L1", "R1"), (page.Items[2].EquipmentCode, page.Items[2].OccurredAt, page.Items[2].EventType, page.Items[2].LotId, page.Items[2].RecipeId));
        Assert.Equal(["e001", "e003", "e006", "e007", "e008", "e010", "e011"], (await List($"runId={run}&lotId=L1")).Items.Select(item => item.EventId));
        Assert.Equal(10, (await List($"runId={run}&equipmentCode={code.ToLowerInvariant()}")).TotalCount);
        Assert.Equal(["e003", "e004"], (await List($"runId={run}&page=2&pageSize=2")).Items.Select(item => item.EventId));
        Assert.Equal(0, (await List("runId=no-such-run")).TotalCount);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync("/api/lot-events?page=0")).StatusCode);

        // 정지는 고장·PM 기록 1건씩이 되고, Down 이벤트가 그 기록을 가리킵니다.
        var failure = Assert.Single(await Records(id, "failures"));
        Assert.Equal(("Vacuum", Time(20), Time(50), "Simulation", run), (failure.Cause, failure.StartedAt, failure.EndedAt, failure.Source, failure.RunId));
        Assert.Equal(failure.Id, page.Items[3].MaintenanceRecordId);
        var pm = Assert.Single(await Records(id, "preventive-maintenance"));
        Assert.Equal((null, Time(80), Time(90)), (pm.Cause, pm.StartedAt, pm.EndedAt));
        // 60분: TrackOut 뒤 바로 TrackIn → 생산. 80분: TrackOut 뒤 바로 PM → 계획 정지. 상태는 시각마다 하나입니다.
        Assert.Equal(
            [("Productive", 10), ("UnscheduledDowntime", 20), ("Productive", 50), ("Productive", 60), ("ScheduledDowntime", 80), ("Standby", 90)],
            await States(id));
    }

    [Fact]
    public async Task SendingOneByOneGivesTheSameRecordsAsOneRequest()
    {
        var (batchId, batchCode) = await CreateEquipment();
        var (singleId, singleCode) = await CreateEquipment();
        Event[] Scenario(string code) =>
        [
            New("TrackIn", 0, code, "L1"), New("TrackIn", 0, code, "L2"), New("TrackOut", 10, code, "L1"), New("TrackOut", 10, code, "L2"),
            New("TrackIn", 10, code, "L3"), Down(10, code), New("TrackIn", 15, code, "L4"), Up(20, code), New("TrackOut", 30, code, "L3"),
            Pm(40, code), New("TrackOut", 45, code, "L4"), Up(50, code), Down(50, code), Up(60, code)
        ];
        await AssertStored(14, 0, Scenario(batchCode));
        // 앞의 L1~L4와 순서가 섞이지 않도록 다른 실행 이름을 씁니다.
        foreach (var item in Scenario(singleCode))
            await AssertStored(1, 0, item with { RunId = run + "-single" });

        (string, double)[] expected =
            [("Productive", 0), ("UnscheduledDowntime", 10), ("Productive", 20), ("ScheduledDowntime", 40), ("UnscheduledDowntime", 50), ("Standby", 60)];
        Assert.Equal(expected, await States(batchId));
        Assert.Equal(expected, await States(singleId));
        Assert.Equal([Time(10), Time(50)], (await Records(batchId, "failures")).Select(item => item.StartedAt));
        Assert.Equal([Time(10), Time(50)], (await Records(singleId, "failures")).Select(item => item.StartedAt));
        Assert.Single(await Records(singleId, "preventive-maintenance"));

        // 상태 요약의 정지시간도 고장·PM 기록과 같습니다.
        var summary = await client.GetFromJsonAsync<JsonElement>($"/api/equipment/state-summary?type=Etch&from={At(0)}&to={At(60)}&runId={run}-single");
        var hours = summary.GetProperty("equipment").EnumerateArray().Single(item => item.GetProperty("equipmentId").GetInt32() == singleId).GetProperty("hoursByState");
        Assert.Equal(20 / 60.0, hours.GetProperty("UnscheduledDowntime").GetDouble(), 9);
        Assert.Equal(10 / 60.0, hours.GetProperty("ScheduledDowntime").GetDouble(), 9);
        Assert.Equal(30 / 60.0, hours.GetProperty("Productive").GetDouble(), 9);
    }

    [Fact]
    public async Task ADownStaysOpenUntilItsUpArrivesInALaterRequest()
    {
        var (id, code) = await CreateEquipment();
        var down = Down(10, code);
        await AssertStored(1, 0, down);
        Assert.Empty(await Records(id, "failures"));
        Assert.Equal([("UnscheduledDowntime", 10)], await States(id));
        Assert.Null(Assert.Single((await List($"runId={run}")).Items).MaintenanceRecordId);
        await AssertStored(0, 1, down);

        await AssertRejected(0, Down(20, code));
        await AssertRejected(0, Up(10, code)); // 길이가 0인 정지
        await AssertRejected(0, Down(20, code) with { RunId = run + "-other" }); // 다른 실행이라도 같은 설비는 이미 멈춰 있습니다.
        // 진행 중인 정지와 겹치는 고장을 직접 기록하면 Up을 저장할 수 없게 되므로 거절합니다. 앞 시간은 됩니다.
        object Period(double start, double end) => new { cause = "Other", startedAt = At(start), endedAt = At(end) };
        Assert.Equal(HttpStatusCode.Conflict, (await client.PostAsJsonAsync($"/api/equipment/{id}/failures", Period(5, 15))).StatusCode);
        Assert.Equal(0, await ErrorIndex(await client.PostAsJsonAsync("/api/imports/maintenance-records",
            new { records = new[] { new { equipmentCode = code, kind = "Failure", cause = "Other", startedAt = At(20), endedAt = At(25) } } })));
        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync($"/api/equipment/{id}/failures", Period(5, 10))).StatusCode);

        await AssertStored(1, 0, Up(30, code));
        Assert.Equal([(Time(5), Time(10)), (Time(10), Time(30))], (await Records(id, "failures")).Select(item => (item.StartedAt, item.EndedAt)));
        await AssertRejected(0, Up(40, code)); // 짝 없는 Up
    }

    [Fact]
    public async Task DowntimeThatOverlapsAnExistingRecordIsRejectedWithTheWholeRequest()
    {
        var (id, code) = await CreateEquipment();
        var recorded = await client.PostAsJsonAsync($"/api/equipment/{id}/preventive-maintenance", new { startedAt = At(100), endedAt = At(200) });
        Assert.Equal(HttpStatusCode.Created, recorded.StatusCode);
        await AssertRejected(1, New("LotReleased", 0, lot: "L1"), Down(150, code));       // 정지 중에 시작
        await AssertRejected(2, New("LotReleased", 0, lot: "L1"), Down(50, code), Up(250, code)); // 기존 기록을 감쌈
        Assert.Equal(0, (await List($"runId={run}")).TotalCount);
        Assert.Empty(await Records(id, "failures"));
        Assert.Empty(await States(id));
        await AssertStored(4, 0, Down(50, code), Up(100, code), Down(200, code), Up(201, code)); // 맞닿은 시각은 겹침이 아닙니다.
    }

    [Fact]
    public async Task AStateRecordedByAnotherSourceIsNotOverwritten()
    {
        var (id, code) = await CreateEquipment();
        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync($"/api/equipment/{id}/states", new { state = "Engineering", startedAt = At(10) })).StatusCode);
        await AssertRejected(1, New("LotReleased", 0, lot: "L1"), New("TrackIn", 10, code, "L1"));
        Assert.Equal([("Engineering", 10)], await States(id));
        Assert.Equal(0, (await List($"runId={run}")).TotalCount);
    }

    [Fact]
    public async Task TheSameKeyIsADuplicateOnlyWhenAllNineValuesMatch()
    {
        var (_, code) = await CreateEquipment();
        var (_, other) = await CreateEquipment();
        var release = New("LotReleased", 0, lot: "L1");
        var trackIn = New("TrackIn", 10, code, "L1");
        var down = Down(20, code);
        await AssertStored(3, 1, release, trackIn, down, trackIn); // 요청 안의 중복
        Event[] changed =
        [
            release with { LotId = "L2" }, release with { OccurredAt = At(1) }, release with { EventType = "LotCompleted" }, release with { RecipeId = "R9" },
            trackIn with { EquipmentCode = other }, down with { Cause = "Other" }, down with { MaintenanceKind = "PreventiveMaintenance", Cause = "" },
            release with { EventId = release.EventId!.ToUpperInvariant() } // DB는 대소문자만 다른 키를 같은 키로 봅니다.
        ];
        foreach (var item in changed)
            await AssertRejected(1, New("LotReleased", 30, lot: "NEW"), item);
        var fresh = New("LotReleased", 30, lot: "L3");
        await AssertRejected(1, fresh, fresh with { LotId = "L4" }); // 요청 안에서 같은 키, 다른 내용
        Assert.Equal(3, (await List($"runId={run}")).TotalCount);
        await AssertStored(1, 0, release with { RunId = run + "-other" }); // 실행이 다르면 다른 이벤트
    }

    [Fact]
    public async Task EarlierNewEventsOfTheSameEquipmentOrLotAreRejected()
    {
        var (_, code) = await CreateEquipment();
        var (_, other) = await CreateEquipment();
        Event[] stored = [New("LotReleased", 10, lot: "L1"), New("TrackIn", 20, code, "L1")];
        await AssertStored(2, 0, stored);
        await AssertRejected(0, New("TrackIn", 19, code, "L2"));  // 같은 설비
        await AssertRejected(0, New("TrackIn", 19, other, "L1")); // 같은 로트
        await AssertRejected(1, New("TrackIn", 30, code, "L2"), New("TrackOut", 29, code, "L1")); // 요청 안의 역순
        await AssertStored(1, 2, [.. stored, New("LotReleased", 5, lot: "L2")]); // 재전송은 역순이어도 중복, 관계없는 로트는 앞서도 됩니다.
        await AssertStored(1, 0, New("TrackIn", 20, code, "L2")); // 같은 시각은 허용
        await AssertStored(1, 0, New("TrackIn", 1, code, "L1") with { RunId = run + "-other" }); // 다른 실행의 순서는 따로 봅니다.
    }

    [Fact]
    public async Task TrackInAndTrackOutMustPairUp()
    {
        var (_, code) = await CreateEquipment();
        await AssertRejected(0, New("TrackOut", 10, code, "L1"));
        await AssertRejected(1, New("TrackIn", 10, code, "L1"), New("TrackIn", 11, code, "L1"));
        await AssertStored(1, 0, New("TrackIn", 10, code, "L1"));
        await AssertRejected(0, New("TrackIn", 11, code, "L1"));
        await AssertStored(3, 0, New("TrackOut", 12, code, "L1"), New("TrackIn", 13, code, "L1"), New("TrackOut", 14, code, "L1")); // 같은 설비 재방문
    }

    [Fact]
    public async Task FieldRulesRejectTheWholeRequestWithTheIndex()
    {
        var (_, code) = await CreateEquipment();
        var valid = New("LotReleased", 0, lot: "L0");
        var release = New("LotReleased", 10, lot: "L1");
        var trackIn = New("TrackIn", 10, code, "L1");
        var down = Down(10, code);
        var longText = new string('x', 65);
        List<Event?> invalid =
        [
            null,
            release with { RunId = "" }, release with { RunId = null }, release with { RunId = longText },
            release with { EventId = " " }, release with { EventId = longText },
            release with { OccurredAt = null }, release with { OccurredAt = "" }, release with { OccurredAt = "2026-01-01T00:00:00" },
            release with { OccurredAt = "2026-01-01" }, release with { OccurredAt = "2026-02-30T00:00:00Z" }, release with { OccurredAt = "01/01/2026 00:00:00Z" },
            release with { EventType = "" }, release with { EventType = "lotreleased" }, release with { EventType = "LotShipped" },
            release with { LotId = longText }, release with { RecipeId = longText },
            trackIn with { EquipmentCode = "UNKNOWN-01" },
            down with { MaintenanceKind = "" }, down with { MaintenanceKind = "failure" }, down with { Cause = "" }, down with { Cause = "vacuum" },
            down with { MaintenanceKind = "PreventiveMaintenance" }
        ];
        foreach (var type in new[] { "LotReleased", "LotCompleted", "LotScrapped", "HoldReleased" })
        {
            invalid.Add(release with { EventType = type, LotId = "" });
            invalid.Add(release with { EventType = type, EquipmentCode = code });
            invalid.Add(release with { EventType = type, Cause = "Other" });
        }
        foreach (var type in new[] { "TrackIn", "TrackOut", "Alarm", "LotHold" })
        {
            invalid.Add(trackIn with { EventType = type, LotId = null });
            invalid.Add(trackIn with { EventType = type, EquipmentCode = null });
            invalid.Add(trackIn with { EventType = type, MaintenanceKind = "Failure" });
        }
        foreach (var item in new[] { down, Up(10, code) })
        {
            invalid.Add(item with { LotId = "L1" });
            invalid.Add(item with { EquipmentCode = "" });
        }
        invalid.Add(Up(10, code) with { MaintenanceKind = "Failure", Cause = "Other" });
        foreach (var item in invalid)
            await AssertRejected(1, valid, item);
        Assert.Equal(HttpStatusCode.BadRequest, (await Import()).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await Import([.. Enumerable.Repeat(valid, 5001)])).StatusCode);
        Assert.Equal(0, (await List($"runId={run}")).TotalCount);
    }

    [Fact]
    public async Task SimultaneousResendsStoreOnlyOneCopy()
    {
        var (id, code) = await CreateEquipment();
        Event[] events = [New("LotReleased", 0, lot: "L1"), New("TrackIn", 10, code, "L1"), Down(20, code), Up(30, code)];
        var responses = await Task.WhenAll(Enumerable.Range(0, 4).Select(_ => Import(events)));
        var counts = new List<Counts>();
        foreach (var response in responses)
        {
            Assert.Equal(HttpStatusCode.OK, response.StatusCode);
            counts.Add((await response.Content.ReadFromJsonAsync<Counts>())!);
        }
        Assert.Equal((4, 12), (counts.Sum(item => item.Stored), counts.Sum(item => item.Duplicates)));
        Assert.Single(counts, item => item.Stored == 4);
        Assert.Equal(4, (await List($"runId={run}")).TotalCount);
        Assert.Single(await Records(id, "failures"));
    }

    // analysis/output/a03/phases_sample.csv의 F01-0078 (부품 대기 포함)
    [Fact]
    public async Task FailurePhasesMustCoverTheFailureWithoutGapsAndKeepTheAssumedMark()
    {
        var (id, code) = await CreateEquipment();
        var (otherId, _) = await CreateEquipment();
        string[] edges = ["11:29:16", "11:54:02", "12:12:36", "14:16:26", "15:18:21", "15:36:56"];
        string[] names = ["waiting", "diagnosis", "part_wait", "repair", "verification"];
        Phase[] phases = [.. names.Select((name, index) => new Phase(name, $"2026-02-05T{edges[index]}Z", $"2026-02-05T{edges[index + 1]}Z", true))];
        await AssertStored(4, 0,
            Down(0, code) with { OccurredAt = phases[0].StartedAt }, Up(0, code) with { OccurredAt = phases[^1].EndedAt },
            Pm(0, code) with { OccurredAt = "2026-02-06T00:00:00Z" }, Up(0, code) with { OccurredAt = "2026-02-06T01:00:00Z" });
        var failure = Assert.Single(await Records(id, "failures"));
        var url = $"/api/equipment/{id}/failures/{failure.Id}/phases";
        Task<HttpResponseMessage> Send(params Phase?[] items) => client.PostAsJsonAsync(url, new { phases = items });

        (int Index, Phase?[] Items)[] invalid =
        [
            (0, phases[1..]),                                                           // 처음이 빠짐
            (3, phases[..4]),                                                           // 끝이 빠짐
            (2, [.. phases[..2], .. phases[3..]]),                                      // 가운데 빈틈
            (1, [phases[0], phases[1] with { StartedAt = "2026-02-05T11:54:01Z" }, .. phases[2..]]), // 1초 겹침
            (4, [.. phases[..4], phases[4] with { EndedAt = "2026-02-05T15:36:57Z" }]), // 고장보다 1초 김
            (1, [phases[0], phases[1] with { EndedAt = phases[1].StartedAt }, .. phases[2..]]), // 길이 0
            (1, [phases[0], phases[1] with { Name = "waiting" }, .. phases[2..]]),       // 같은 구간 두 번
            (0, [phases[0] with { Name = "unknown" }, .. phases[1..]]),
            (2, [.. phases[..2], phases[2] with { Assumed = null }, .. phases[3..]]),    // 가정값인지 밝히지 않음
            (4, [.. phases[..4], null])
        ];
        foreach (var (index, items) in invalid)
            Assert.Equal(index, await ErrorIndex(await Send(items)));
        Assert.Equal(HttpStatusCode.BadRequest, (await Send()).StatusCode);
        Assert.Empty((await client.GetFromJsonAsync<List<StoredPhase>>(url))!);

        await SignIn(factory.Operator);
        Assert.Equal(HttpStatusCode.Forbidden, (await Send(phases)).StatusCode);
        await SignIn(factory.Technician);
        Assert.Equal(HttpStatusCode.Created, (await Send(phases)).StatusCode);
        Assert.Equal(HttpStatusCode.Conflict, (await Send(phases)).StatusCode);
        await SignIn(factory.Operator);
        var stored = (await client.GetFromJsonAsync<List<StoredPhase>>(url))!;
        Assert.Equal(names, stored.Select(item => item.Phase));
        Assert.All(stored, item => Assert.True(item.Assumed));
        Assert.Equal(failure.DurationHours, stored.Sum(item => item.DurationHours), 9);

        // 다른 설비나 PM에는 붙일 수 없습니다.
        await SignIn(factory.Admin);
        var pm = Assert.Single(await Records(id, "preventive-maintenance"));
        foreach (var path in new[] { $"/api/equipment/{otherId}/failures/{failure.Id}/phases", $"/api/equipment/{id}/failures/{pm.Id}/phases" })
        {
            Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync(path)).StatusCode);
            Assert.Equal(HttpStatusCode.NotFound, (await client.PostAsJsonAsync(path, new { phases })).StatusCode);
        }
    }

    [Fact]
    public async Task OnlyAdministratorsImportAndAnonymousUsersReadNothing()
    {
        foreach (var user in new[] { factory.Operator, factory.Manager, factory.Technician })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.Forbidden, (await Import(New("LotReleased", 0, lot: "L1"))).StatusCode);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/lot-events")).StatusCode);
        }
        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await Import(New("LotReleased", 0, lot: "L1"))).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/lot-events")).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/equipment/1/failures/1/phases")).StatusCode);
    }

    private async Task<(int Id, string Code)> CreateEquipment()
    {
        await SignIn(factory.Admin);
        var code = $"EVENT-{Guid.NewGuid():N}".ToUpperInvariant();
        var response = await client.PostAsJsonAsync("/api/equipment", new { code, name = "Event test", type = "Etch", bay = "ETCH" });
        response.EnsureSuccessStatusCode();
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return (body.RootElement.GetProperty("id").GetInt32(), code);
    }

    private Task<HttpResponseMessage> Import(params Event?[] records) => client.PostAsJsonAsync(ImportUrl, new { records });

    private async Task AssertStored(int stored, int duplicates, params Event?[] records)
    {
        var response = await Import(records);
        Assert.True(response.IsSuccessStatusCode, await response.Content.ReadAsStringAsync());
        Assert.Equal(new Counts(stored, duplicates), await response.Content.ReadFromJsonAsync<Counts>());
    }

    private async Task AssertRejected(int index, params Event?[] records)
    {
        var response = await Import(records);
        Assert.True(response.StatusCode == HttpStatusCode.BadRequest, $"{response.StatusCode}: {records[index]}");
        Assert.Equal(index, await ErrorIndex(response));
    }

    private static async Task<int> ErrorIndex(HttpResponseMessage response)
    {
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return problem.RootElement.GetProperty("index").GetInt32();
    }

    private async Task<Page> List(string query) => (await client.GetFromJsonAsync<Page>($"/api/lot-events?{query}"))!;

    private async Task<List<Record>> Records(int id, string kind) => (await client.GetFromJsonAsync<List<Record>>($"/api/equipment/{id}/{kind}"))!;

    private async Task<List<(string, double)>> States(int id) =>
        [.. (await client.GetFromJsonAsync<List<State>>($"/api/equipment/{id}/states"))!.Select(item => (item.Name, (item.StartedAt - Time(0)).TotalMinutes))];

    private async Task SignIn(string user)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName = user, password = factory.Password });
        response.EnsureSuccessStatusCode();
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", body.RootElement.GetProperty("accessToken").GetString());
    }

    private sealed record Counts(int Stored, int Duplicates);
    private sealed record Page(List<Stored> Items, int TotalCount);
    private sealed record Stored(string RunId, string EventId, DateTimeOffset OccurredAt, string? EquipmentCode, string EventType, string? LotId,
        string? RecipeId, long? MaintenanceRecordId, string Source);
    private sealed record Record(long Id, string? Cause, DateTimeOffset StartedAt, DateTimeOffset EndedAt, double DurationHours, string Source, string? RunId);
    private sealed record State([property: System.Text.Json.Serialization.JsonPropertyName("state")] string Name, DateTimeOffset StartedAt);
    private sealed record Phase([property: System.Text.Json.Serialization.JsonPropertyName("phase")] string Name, string StartedAt, string EndedAt, bool? Assumed);
    private sealed record StoredPhase(string Phase, DateTimeOffset StartedAt, DateTimeOffset EndedAt, bool Assumed, double DurationHours);
}
