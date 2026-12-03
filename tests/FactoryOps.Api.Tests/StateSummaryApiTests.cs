using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using Xunit;

public sealed class StateSummaryApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task SummaryFollowsTheDocumentedE10Formulas()
    {
        // 시험 DB는 다른 시험과 공유되므로, 이 시험만 쓰는 먼 미래 기간을 고릅니다.
        var from = FarFuture();
        string At(double hours) => from.AddHours(hours).ToString("O");

        var full = await CreateEquipment("Photo");
        var empty = await CreateEquipment("Photo");
        var late = await CreateEquipment("Photo");
        var otherGroup = await CreateEquipment("Etch");
        await SignIn(factory.Operator);
        // 기간 [from, from + 24h)
        await RecordState(full.Id, "Productive", At(-4));            // 기간 전 시작: 0~6시 6시간만 반영
        await RecordState(full.Id, "Standby", At(6));                 // 4시간
        await RecordState(full.Id, "UnscheduledDowntime", At(10));    // 2시간
        await RecordState(full.Id, "ScheduledDowntime", At(12));      // 2시간
        await RecordState(full.Id, "Engineering", At(14));            // 2시간
        await RecordState(full.Id, "NonScheduled", At(16));           // 4시간
        await RecordState(full.Id, "Productive", At(20));             // 기간 끝까지 4시간
        await RecordState(full.Id, "Standby", At(26));                // 기간 뒤: 무시
        await RecordState(late.Id, "Standby", At(12));                // 앞 12시간은 기록 없음
        await RecordState(otherGroup.Id, "Productive", At(0));

        var summary = await GetSummary($"type=Photo&from={Escape(from)}&to={Escape(from.AddHours(24))}");
        Assert.Equal("Photo", summary.Type);
        Assert.Null(summary.RunId);
        Assert.DoesNotContain(summary.Equipment, item => item.EquipmentId == otherGroup.Id);

        var a = summary.Equipment.Single(item => item.EquipmentId == full.Id);
        Assert.Equal(full.Code, a.Code);
        Assert.Equal(10, a.HoursByState["Productive"]);
        Assert.Equal(4, a.HoursByState["Standby"]);
        Assert.Equal(2, a.HoursByState["Engineering"]);
        Assert.Equal(2, a.HoursByState["ScheduledDowntime"]);
        Assert.Equal(2, a.HoursByState["UnscheduledDowntime"]);
        Assert.Equal(4, a.HoursByState["NonScheduled"]);
        Assert.Equal(0, a.NoDataHours);
        Assert.Equal(20, a.OperationsHours);
        Assert.Equal(16, a.UptimeHours);
        Assert.Equal(0.8, a.Availability);
        Assert.Equal(0.5, a.Utilization);

        var b = summary.Equipment.Single(item => item.EquipmentId == empty.Id);
        Assert.Equal(24, b.NoDataHours);
        Assert.All(b.HoursByState.Values, value => Assert.Equal(0, value));
        Assert.Null(b.Availability);
        Assert.Null(b.Utilization);

        var c = summary.Equipment.Single(item => item.EquipmentId == late.Id);
        Assert.Equal(12, c.NoDataHours);
        Assert.Equal(12, c.HoursByState["Standby"]);
        Assert.Equal(1, c.Availability);
        Assert.Equal(0, c.Utilization);
    }

    [Fact]
    public async Task RunIdSelectsOneImportAndOmittingItUsesRecordsWithoutRunId()
    {
        var from = FarFuture();
        var equipment = await CreateEquipment("Clean");
        await SignIn(factory.Admin);
        await RecordState(equipment.Id, "Standby", from.ToString("O"));
        var runId = $"run-{Guid.NewGuid():N}";
        var imported = await client.PostAsJsonAsync("/api/imports/equipment-states", new
        {
            source = "Simulation",
            runId,
            records = new object[]
            {
                new { equipmentCode = equipment.Code, state = "Productive", startedAt = from.AddHours(1) },
                new { equipmentCode = equipment.Code, state = "UnscheduledDowntime", startedAt = from.AddHours(7) }
            }
        });
        Assert.Equal(HttpStatusCode.OK, imported.StatusCode);
        var period = $"from={Escape(from)}&to={Escape(from.AddHours(10))}";

        var simulated = (await GetSummary($"{period}&runId={runId}")).Equipment.Single(item => item.EquipmentId == equipment.Id);
        Assert.Equal(1, simulated.NoDataHours);
        Assert.Equal(6, simulated.HoursByState["Productive"]);
        Assert.Equal(3, simulated.HoursByState["UnscheduledDowntime"]);
        Assert.Equal(0, simulated.HoursByState["Standby"]);
        Assert.Equal(6.0 / 9, simulated.Utilization!.Value, 10);

        var manual = (await GetSummary(period)).Equipment.Single(item => item.EquipmentId == equipment.Id);
        Assert.Equal(10, manual.HoursByState["Standby"]);
        Assert.Equal(0, manual.HoursByState["Productive"]);
    }

    [Theory]
    [InlineData("to=2026-12-02T00:00:00Z")]
    [InlineData("from=2026-12-01T00:00:00Z")]
    [InlineData("type=Cnc&from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")]
    [InlineData("from=2026-12-02T00:00:00Z&to=2026-12-01T00:00:00Z")]
    public async Task InvalidSummaryQueryIsRejected(string query)
    {
        await SignIn(factory.Manager);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync($"/api/equipment/state-summary?{query}")).StatusCode);
    }

    [Fact]
    public async Task EveryBusinessRoleCanReadTheSummary()
    {
        foreach (var user in new[] { factory.Admin, factory.Manager, factory.Operator, factory.Technician })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/equipment/state-summary?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")).StatusCode);
        }
        client.DefaultRequestHeaders.Authorization = null;
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/equipment/state-summary?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")).StatusCode);
    }

    private static DateTimeOffset FarFuture() =>
        new DateTimeOffset(2100, 1, 1, 0, 0, 0, TimeSpan.Zero).AddDays(Random.Shared.Next(0, 300_000));

    private static string Escape(DateTimeOffset value) => Uri.EscapeDataString(value.ToString("O"));

    private async Task<SummaryResponse> GetSummary(string query)
    {
        var response = await client.GetAsync($"/api/equipment/state-summary?{query}");
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return (await response.Content.ReadFromJsonAsync<SummaryResponse>())!;
    }

    private async Task RecordState(int equipmentId, string state, string startedAt)
    {
        var response = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/states", new { state, startedAt });
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
    }

    private async Task<EquipmentResponse> CreateEquipment(string type)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = $"sum-{Guid.NewGuid():N}", name = type, type, bay = "BAY-01" });
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<EquipmentResponse>())!;
    }

    private async Task SignIn(string userName)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName, password = factory.Password });
        response.EnsureSuccessStatusCode();
        var token = Assert.IsType<TokenResponse>(await response.Content.ReadFromJsonAsync<TokenResponse>());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token.AccessToken);
    }

    private sealed record SummaryResponse(string? Type, DateTimeOffset From, DateTimeOffset To, string? RunId, EquipmentSummary[] Equipment);
    private sealed record EquipmentSummary(
        int EquipmentId, string Code, string Type, Dictionary<string, double> HoursByState, double NoDataHours,
        double OperationsHours, double UptimeHours, double? Availability, double? Utilization);
    private sealed record EquipmentResponse(int Id, string Code);
    private sealed record TokenResponse(string AccessToken);
}
