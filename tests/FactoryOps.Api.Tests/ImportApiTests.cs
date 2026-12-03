using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Xunit;

public sealed class ImportApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private const string StatesUrl = "/api/imports/equipment-states";
    private const string MaintenanceUrl = "/api/imports/maintenance-records";
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task AdministratorImportsSimulationStatesAndTheyAreMarkedWithSourceAndRunId()
    {
        var (photoId, photoCode) = await CreateEquipment("Photo");
        var (etchId, etchCode) = await CreateEquipment("Etch");
        await SignIn(factory.Admin);

        // 설비 코드는 소문자로 보내도 대문자 코드와 맞춰집니다 (시뮬레이션 tool_id 그대로).
        var response = await client.PostAsJsonAsync(StatesUrl, new
        {
            source = "Simulation",
            runId = "baseline-seed1",
            records = new object[]
            {
                new { equipmentCode = photoCode.ToLowerInvariant(), state = "Standby", startedAt = "2026-01-01T00:00:00Z" },
                new { equipmentCode = photoCode, state = "Productive", startedAt = "2026-01-01T09:30:00+09:00", note = " lot 1 " },
                new { equipmentCode = etchCode, state = "Productive", startedAt = "2026-01-01T00:00:00Z" }
            }
        });
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal(3, (await response.Content.ReadFromJsonAsync<ImportResponse>())!.Imported);

        var photo = (await client.GetFromJsonAsync<StateResponse[]>($"/api/equipment/{photoId}/states"))!;
        Assert.Equal(["Standby", "Productive"], photo.Select(item => item.State));
        Assert.Equal(new DateTimeOffset(2026, 1, 1, 0, 30, 0, TimeSpan.Zero), photo[1].StartedAt);
        Assert.Equal("lot 1", photo[1].Note);
        Assert.All(photo, item =>
        {
            Assert.Equal("Simulation", item.Source);
            Assert.Equal("baseline-seed1", item.RunId);
            Assert.Equal(factory.Admin, item.RecordedBy);
        });
        Assert.Single((await client.GetFromJsonAsync<StateResponse[]>($"/api/equipment/{etchId}/states"))!);

        // 한 건씩 기록한 상태는 Manual이고 RunId가 없습니다.
        var manual = await client.PostAsJsonAsync($"/api/equipment/{photoId}/states", new { state = "Standby", startedAt = "2026-01-02T00:00:00Z" });
        var manualState = (await manual.Content.ReadFromJsonAsync<StateResponse>())!;
        Assert.Equal("Manual", manualState.Source);
        Assert.Null(manualState.RunId);
    }

    [Fact]
    public async Task SourceDefaultsToManual()
    {
        var (equipmentId, code) = await CreateEquipment("Clean");
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync(StatesUrl, new { records = new[] { new { equipmentCode = code, state = "Standby", startedAt = "2026-01-01T00:00:00Z" } } });
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var saved = Assert.Single((await client.GetFromJsonAsync<StateResponse[]>($"/api/equipment/{equipmentId}/states"))!);
        Assert.Equal("Manual", saved.Source);
        Assert.Null(saved.RunId);
    }

    [Fact]
    public async Task OnlyAdministratorCanImport()
    {
        var (_, code) = await CreateEquipment("Clean");
        foreach (var user in new[] { factory.Operator, factory.Technician, factory.Manager })
        {
            await SignIn(user);
            var states = await client.PostAsJsonAsync(StatesUrl, new { records = new[] { new { equipmentCode = code, state = "Standby", startedAt = "2026-01-01T00:00:00Z" } } });
            Assert.Equal(HttpStatusCode.Forbidden, states.StatusCode);
            var maintenance = await client.PostAsJsonAsync(MaintenanceUrl, new { records = new[] { new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = "2026-01-01T00:00:00Z", endedAt = "2026-01-01T01:00:00Z" } } });
            Assert.Equal(HttpStatusCode.Forbidden, maintenance.StatusCode);
        }

        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.PostAsJsonAsync(StatesUrl, new { records = Array.Empty<object>() })).StatusCode);
    }

    [Theory]
    [InlineData("unknown-code", "Standby", "2026-01-01T03:00:00Z")]
    [InlineData(null, "Standby", "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "standby", "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "Running", "2026-01-01T03:00:00Z")]
    [InlineData("{code}", "Standby", null)]
    [InlineData("{code}", "Standby", "2026-01-01T01:00:00Z")] // 요청 안의 1번 기록과 같은 시각
    [InlineData("{code}", "Standby", "2026-01-01T00:00:00Z")] // DB에 이미 있는 시각
    public async Task InvalidStateRecordRejectsTheWholeBatchAndReportsItsIndex(string? equipmentCode, string? state, string? startedAt)
    {
        var (equipmentId, code) = await CreateEquipment("Deposition");
        await SignIn(factory.Admin);
        var existing = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/states", new { state = "Productive", startedAt = "2026-01-01T00:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, existing.StatusCode);

        var response = await client.PostAsJsonAsync(StatesUrl, new
        {
            source = "Simulation",
            records = new object?[]
            {
                new { equipmentCode = code, state = "Standby", startedAt = "2026-01-01T01:00:00Z" },
                new { equipmentCode = code, state = "Productive", startedAt = "2026-01-01T02:00:00Z" },
                new { equipmentCode = equipmentCode?.Replace("{code}", code), state, startedAt }
            }
        });
        await AssertRecordError(response, 2);

        // 앞의 올바른 두 건도 저장되지 않습니다.
        var saved = (await client.GetFromJsonAsync<StateResponse[]>($"/api/equipment/{equipmentId}/states"))!;
        Assert.Equal(["Manual"], saved.Select(item => item.Source));
    }

    [Theory]
    [InlineData("""{ "records": [] }""")]
    [InlineData("""{ "source": "Imported", "records": [ { "equipmentCode": "X", "state": "Standby", "startedAt": "2026-01-01T00:00:00Z" } ] }""")]
    [InlineData("""{ "source": null, "records": [ { "equipmentCode": "X", "state": "Standby", "startedAt": "2026-01-01T00:00:00Z" } ] }""")]
    [InlineData("""{ "source": "Simulation" }""")]
    public async Task InvalidImportRequestIsRejected(string body)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsync(StatesUrl, new StringContent(body, System.Text.Encoding.UTF8, "application/json"));
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task MoreThan5000RecordsAreRejected()
    {
        var (_, code) = await CreateEquipment("Clean");
        await SignIn(factory.Admin);
        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        var records = Enumerable.Range(0, 5001).Select(i => new { equipmentCode = code, state = "Standby", startedAt = start.AddMinutes(i) }).ToArray();
        var response = await client.PostAsJsonAsync(StatesUrl, new { records });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task FiveThousandStatesAcrossSeveralEquipmentAreImportedInOneRequest()
    {
        var equipment = new List<(int Id, string Code)>();
        for (var i = 0; i < 5; i++)
            equipment.Add(await CreateEquipment("Photo"));
        await SignIn(factory.Admin);

        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        string[] cycle = ["Productive", "Standby", "UnscheduledDowntime", "Productive", "ScheduledDowntime"];
        var records = Enumerable.Range(0, 5000)
            .Select(i => new { equipmentCode = equipment[i % 5].Code, state = cycle[i / 5 % cycle.Length], startedAt = start.AddMinutes(i / 5 * 10) })
            .ToArray();
        var response = await client.PostAsJsonAsync(StatesUrl, new { source = "Simulation", runId = "load", records });
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal(5000, (await response.Content.ReadFromJsonAsync<ImportResponse>())!.Imported);
        Assert.Equal(1000, (await client.GetFromJsonAsync<StateResponse[]>($"/api/equipment/{equipment[0].Id}/states"))!.Length);
    }

    [Fact]
    public async Task AdministratorImportsFailuresAndPmAndReliabilityUsesThem()
    {
        var (equipmentId, code) = await CreateEquipment("Etch");
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync(MaintenanceUrl, new
        {
            source = "Simulation",
            runId = "baseline-seed1",
            records = new object[]
            {
                new { equipmentCode = code, kind = "Failure", cause = "Vacuum", startedAt = "2026-01-01T02:00:00Z", endedAt = "2026-01-01T04:00:00Z" },
                // CSV의 빈 칸처럼 원인이 ""인 PM은 원인 없음으로 저장합니다.
                new { equipmentCode = code, kind = "PreventiveMaintenance", cause = "", startedAt = "2026-01-01T04:00:00Z", endedAt = "2026-01-01T08:00:00Z", note = "weekly" },
                new { equipmentCode = code, kind = "Failure", cause = "Mechanical", startedAt = "2026-01-01T10:00:00Z", endedAt = "2026-01-01T11:00:00Z" }
            }
        });
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal(3, (await response.Content.ReadFromJsonAsync<ImportResponse>())!.Imported);

        var failures = (await client.GetFromJsonAsync<RecordResponse[]>($"/api/equipment/{equipmentId}/failures"))!;
        Assert.Equal(["Vacuum", "Mechanical"], failures.Select(item => item.Cause));
        var pm = Assert.Single((await client.GetFromJsonAsync<RecordResponse[]>($"/api/equipment/{equipmentId}/preventive-maintenance"))!);
        Assert.Null(pm.Cause);
        Assert.Equal("weekly", pm.Note);
        Assert.All(failures.Append(pm), item =>
        {
            Assert.Equal("Simulation", item.Source);
            Assert.Equal("baseline-seed1", item.RunId);
        });

        var reliability = (await client.GetFromJsonAsync<ReliabilityResponse>($"/api/equipment/{equipmentId}/reliability?from=2026-01-01T00:00:00Z&to=2026-01-02T00:00:00Z"))!;
        Assert.Equal(2, reliability.FailureCount);
        Assert.Equal(3, reliability.FailureDowntimeHours);
        Assert.Equal(4, reliability.PmHours);

        // 한 건씩 기록한 고장은 Manual입니다.
        var manual = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures", new { cause = "Other", startedAt = "2026-01-03T00:00:00Z", endedAt = "2026-01-03T01:00:00Z" });
        Assert.Equal("Manual", (await manual.Content.ReadFromJsonAsync<RecordResponse>())!.Source);
    }

    [Theory]
    [InlineData("Failure", null, "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z")]
    [InlineData("Failure", "Unknown", "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z")]
    [InlineData("PreventiveMaintenance", "Vacuum", "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z")]
    [InlineData("Repair", null, "2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z")]
    [InlineData("Failure", "Other", "2026-01-01T11:00:00Z", "2026-01-01T11:00:00Z")]
    [InlineData("Failure", "Other", "2026-01-01T10:00:00Z", null)]
    [InlineData("Failure", "Other", "2026-01-01T03:00:00Z", "2026-01-01T05:00:00Z")]  // 요청 안의 0번 기록과 겹침
    [InlineData("Failure", "Other", "2026-01-01T00:30:00Z", "2026-01-01T01:30:00Z")]  // DB의 기존 PM과 겹침
    [InlineData("Failure", "Other", "2025-12-31T00:00:00Z", "2026-01-02T00:00:00Z")]  // 기존 기록과 요청 기록을 모두 덮음
    public async Task InvalidMaintenanceRecordRejectsTheWholeBatchAndReportsItsIndex(string kind, string? cause, string? startedAt, string? endedAt)
    {
        var (equipmentId, code) = await CreateEquipment("Metrology");
        await SignIn(factory.Admin);
        var existing = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/preventive-maintenance", new { startedAt = "2026-01-01T00:00:00Z", endedAt = "2026-01-01T01:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, existing.StatusCode);

        var response = await client.PostAsJsonAsync(MaintenanceUrl, new
        {
            records = new object[]
            {
                new { equipmentCode = code, kind = "Failure", cause = "Vacuum", startedAt = "2026-01-01T02:00:00Z", endedAt = "2026-01-01T04:00:00Z" },
                // 기존 PM이 끝난 시각에 시작하므로 겹침이 아닙니다.
                new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = "2026-01-01T01:00:00Z", endedAt = "2026-01-01T02:00:00Z" },
                new { equipmentCode = code, kind, cause, startedAt, endedAt }
            }
        });
        await AssertRecordError(response, 2);
        Assert.Empty((await client.GetFromJsonAsync<RecordResponse[]>($"/api/equipment/{equipmentId}/failures"))!);
    }

    [Fact]
    public async Task OverlapWithinTheBatchReportsTheLaterRecordEvenWhenItStartsEarlier()
    {
        var (_, code) = await CreateEquipment("Clean");
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync(MaintenanceUrl, new
        {
            records = new object[]
            {
                new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = "2026-01-01T05:00:00Z", endedAt = "2026-01-01T06:00:00Z" },
                new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = "2026-01-01T00:00:00Z", endedAt = "2026-01-01T01:00:00Z" },
                new { equipmentCode = code, kind = "Failure", cause = "Software", startedAt = "2026-01-01T04:00:00Z", endedAt = "2026-01-01T05:30:00Z" }
            }
        });
        await AssertRecordError(response, 2);
    }

    private static async Task AssertRecordError(HttpResponseMessage response, int index)
    {
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        Assert.Equal("application/problem+json", response.Content.Headers.ContentType?.MediaType);
        using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Equal(index, problem.RootElement.GetProperty("index").GetInt32());
    }

    private async Task<(int Id, string Code)> CreateEquipment(string type)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = $"imp-{Guid.NewGuid():N}", name = type, type, bay = "BAY-01" });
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

    private sealed record ImportResponse(int Imported);
    private sealed record StateResponse(long Id, int EquipmentId, string State, DateTimeOffset StartedAt, string? Note, string RecordedBy, string Source, string? RunId);
    private sealed record RecordResponse(long Id, int EquipmentId, string Kind, string? Cause, DateTimeOffset StartedAt, DateTimeOffset EndedAt, double DurationHours, string? Note, string RecordedBy, string Source, string? RunId);
    private sealed record ReliabilityResponse(int FailureCount, double FailureDowntimeHours, double PmHours);
    private sealed record EquipmentResponse(int Id, string Code);
    private sealed record TokenResponse(string AccessToken);
}
