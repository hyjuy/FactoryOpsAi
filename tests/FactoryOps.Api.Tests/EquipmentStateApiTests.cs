using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using Xunit;

public sealed class EquipmentStateApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task OperatorRecordsStateChangesAndHistoryIsReturnedInTimeOrderAsUtc()
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Operator);
        var states = $"/api/equipment/{equipmentId}/states";

        // 시각 순서와 다르게 등록해도 조회는 시각 순입니다. +09:00 시각은 UTC로 바뀝니다.
        var second = await client.PostAsJsonAsync(states, new { state = "UnscheduledDowntime", startedAt = "2026-12-01T10:00:00+09:00", note = "  Vacuum alarm  " });
        Assert.Equal(HttpStatusCode.Created, second.StatusCode);
        var saved = Assert.IsType<StateResponse>(await second.Content.ReadFromJsonAsync<StateResponse>());
        Assert.Equal(TimeSpan.Zero, saved.StartedAt.Offset);
        Assert.Equal(new DateTimeOffset(2026, 12, 1, 1, 0, 0, TimeSpan.Zero), saved.StartedAt);
        Assert.Equal("Vacuum alarm", saved.Note);
        Assert.Equal(factory.Operator, saved.RecordedBy);

        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync(states, new { state = "Productive", startedAt = "2026-12-01T00:00:00Z" })).StatusCode);
        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync(states, new { state = "Standby", startedAt = "2026-12-01T03:00:00Z" })).StatusCode);

        var history = (await client.GetFromJsonAsync<StateResponse[]>(states))!;
        Assert.Equal(["Productive", "UnscheduledDowntime", "Standby"], history.Select(item => item.State));
        Assert.All(history, item => Assert.Equal(TimeSpan.Zero, item.StartedAt.Offset));
    }

    [Fact]
    public async Task HistoryIsFilteredByHalfOpenTimeRange()
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Admin);
        var states = $"/api/equipment/{equipmentId}/states";
        string[] times = ["2026-12-01T00:00:00Z", "2026-12-01T06:00:00Z", "2026-12-01T12:00:00Z", "2026-12-01T18:00:00Z"];
        foreach (var time in times)
            Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync(states, new { state = "Productive", startedAt = time })).StatusCode);

        // from 포함, to 제외
        var range = (await client.GetFromJsonAsync<StateResponse[]>($"{states}?from=2026-12-01T06:00:00Z&to=2026-12-01T18:00:00Z"))!;
        Assert.Equal([times[1], times[2]], range.Select(item => item.StartedAt.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")));

        var fromOnly = (await client.GetFromJsonAsync<StateResponse[]>($"{states}?from=2026-12-01T12:00:00Z"))!;
        Assert.Equal(2, fromOnly.Length);

        var inverted = await client.GetAsync($"{states}?from=2026-12-02T00:00:00Z&to=2026-12-01T00:00:00Z");
        Assert.Equal(HttpStatusCode.BadRequest, inverted.StatusCode);
    }

    [Theory]
    [InlineData("Productive")]
    [InlineData("Standby")]
    [InlineData("Engineering")]
    [InlineData("ScheduledDowntime")]
    [InlineData("UnscheduledDowntime")]
    [InlineData("NonScheduled")]
    public async Task AllSixE10StatesAreAccepted(string state)
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Technician);
        var response = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/states", new { state, startedAt = "2026-12-01T00:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
    }

    [Theory]
    [InlineData("Down", "2026-12-01T00:00:00Z")]
    [InlineData("productive", "2026-12-01T00:00:00Z")]
    [InlineData("Productive", null)]
    public async Task UnknownStateOrMissingTimeIsRejected(string state, string? startedAt)
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/states", new { state, startedAt });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task SameStartTimeForTheSameEquipmentIsAConflict()
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Admin);
        var states = $"/api/equipment/{equipmentId}/states";
        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync(states, new { state = "Productive", startedAt = "2026-12-01T00:00:00Z" })).StatusCode);
        // 오프셋만 다른 같은 순간도 같은 시각입니다.
        var duplicate = await client.PostAsJsonAsync(states, new { state = "Standby", startedAt = "2026-12-01T09:00:00+09:00" });
        Assert.Equal(HttpStatusCode.Conflict, duplicate.StatusCode);
        Assert.Single((await client.GetFromJsonAsync<StateResponse[]>(states))!);
    }

    [Fact]
    public async Task ProductionManagerCanReadButCannotRecord()
    {
        var equipmentId = await CreateEquipment();
        await SignIn(factory.Manager);
        var states = $"/api/equipment/{equipmentId}/states";
        Assert.Equal(HttpStatusCode.OK, (await client.GetAsync(states)).StatusCode);
        var response = await client.PostAsJsonAsync(states, new { state = "Productive", startedAt = "2026-12-01T00:00:00Z" });
        Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
    }

    [Fact]
    public async Task AnonymousUserCannotReadHistory()
    {
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/equipment/1/states")).StatusCode);
    }

    [Fact]
    public async Task MissingEquipmentReturnsNotFound()
    {
        await SignIn(factory.Admin);
        var states = "/api/equipment/2147483647/states";
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync(states)).StatusCode);
        var response = await client.PostAsJsonAsync(states, new { state = "Productive", startedAt = "2026-12-01T00:00:00Z" });
        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    private async Task<int> CreateEquipment()
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = $"eq-{Guid.NewGuid():N}", name = "Etcher", type = "Etch", bay = "ETCH-01" });
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<IdResponse>())!.Id;
    }

    private async Task SignIn(string userName)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName, password = factory.Password });
        response.EnsureSuccessStatusCode();
        var token = Assert.IsType<TokenResponse>(await response.Content.ReadFromJsonAsync<TokenResponse>());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token.AccessToken);
    }

    private sealed record StateResponse(long Id, int EquipmentId, string State, DateTimeOffset StartedAt, string? Note, string RecordedBy);
    private sealed record IdResponse(int Id);
    private sealed record TokenResponse(string AccessToken);
}
