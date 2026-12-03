using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using Xunit;

public sealed class MaintenanceApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task TechnicianRecordsFailuresAndPmAndListsThemByPeriodInUtc()
    {
        var equipmentId = await CreateEquipment("Etch");
        await SignIn(factory.Technician);
        var failures = $"/api/equipment/{equipmentId}/failures";
        var pm = $"/api/equipment/{equipmentId}/preventive-maintenance";

        var created = await client.PostAsJsonAsync(failures, new { cause = "Vacuum", startedAt = "2026-12-01T09:00:00+09:00", endedAt = "2026-12-01T11:30:00+09:00", note = " Pump trip " });
        Assert.Equal(HttpStatusCode.Created, created.StatusCode);
        var failure = (await created.Content.ReadFromJsonAsync<RecordResponse>())!;
        Assert.Equal("Failure", failure.Kind);
        Assert.Equal("Vacuum", failure.Cause);
        Assert.Equal(new DateTimeOffset(2026, 12, 1, 0, 0, 0, TimeSpan.Zero), failure.StartedAt);
        Assert.Equal(TimeSpan.Zero, failure.EndedAt.Offset);
        Assert.Equal(2.5, failure.DurationHours);
        Assert.Equal("Pump trip", failure.Note);
        Assert.Equal(factory.Technician, failure.RecordedBy);

        Assert.Equal(HttpStatusCode.Created, (await client.PostAsJsonAsync(failures, new { cause = "Mechanical", startedAt = "2026-12-03T00:00:00Z", endedAt = "2026-12-03T01:00:00Z" })).StatusCode);
        var pmResponse = await client.PostAsJsonAsync(pm, new { startedAt = "2026-12-02T00:00:00Z", endedAt = "2026-12-02T04:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, pmResponse.StatusCode);
        var pmRecord = (await pmResponse.Content.ReadFromJsonAsync<RecordResponse>())!;
        Assert.Equal("PreventiveMaintenance", pmRecord.Kind);
        Assert.Null(pmRecord.Cause);

        // 고장 목록에는 PM이 섞이지 않고, from 이상 to 미만에 시작한 기록만 나옵니다.
        var all = (await client.GetFromJsonAsync<RecordResponse[]>(failures))!;
        Assert.Equal(["Vacuum", "Mechanical"], all.Select(item => item.Cause));
        var ranged = (await client.GetFromJsonAsync<RecordResponse[]>($"{failures}?from=2026-12-01T00:00:01Z&to=2026-12-04T00:00:00Z"))!;
        Assert.Equal(["Mechanical"], ranged.Select(item => item.Cause));
        Assert.Single((await client.GetFromJsonAsync<RecordResponse[]>(pm))!);
    }

    [Theory]
    [InlineData("Vacuum", "2026-12-01T02:00:00Z", "2026-12-01T02:00:00Z")]
    [InlineData("Vacuum", "2026-12-01T02:00:00Z", "2026-12-01T01:00:00Z")]
    [InlineData("Unknown", "2026-12-01T00:00:00Z", "2026-12-01T01:00:00Z")]
    [InlineData(null, "2026-12-01T00:00:00Z", "2026-12-01T01:00:00Z")]
    [InlineData("Vacuum", null, "2026-12-01T01:00:00Z")]
    [InlineData("Vacuum", "2026-12-01T00:00:00Z", null)]
    public async Task InvalidFailureIsRejected(string? cause, string? startedAt, string? endedAt)
    {
        var equipmentId = await CreateEquipment("Etch");
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures", new { cause, startedAt, endedAt });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task OverlappingDowntimeIsAConflict()
    {
        var equipmentId = await CreateEquipment("Photo");
        await SignIn(factory.Admin);
        var pm = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/preventive-maintenance", new { startedAt = "2026-12-01T00:00:00Z", endedAt = "2026-12-01T04:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, pm.StatusCode);

        var overlap = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures", new { cause = "Electrical", startedAt = "2026-12-01T03:00:00Z", endedAt = "2026-12-01T05:00:00Z" });
        Assert.Equal(HttpStatusCode.Conflict, overlap.StatusCode);

        // 끝 시각과 다음 시작 시각이 같으면 겹치지 않습니다.
        var adjacent = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures", new { cause = "Electrical", startedAt = "2026-12-01T04:00:00Z", endedAt = "2026-12-01T05:00:00Z" });
        Assert.Equal(HttpStatusCode.Created, adjacent.StatusCode);
    }

    [Fact]
    public async Task ConcurrentOverlappingRecordsSaveExactlyOne()
    {
        var equipmentId = await CreateEquipment("Photo");
        await SignIn(factory.Admin);
        // 모두 서로 겹치는 구간을 동시에 보냅니다. 설비 잠금이 없으면 여러 요청이 겹침 검사를 함께 통과해 저장될 수 있습니다.
        var responses = await Task.WhenAll(Enumerable.Range(0, 8).Select(i =>
            client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures",
                new { cause = "Mechanical", startedAt = $"2026-12-01T00:{i:00}:00Z", endedAt = "2026-12-01T02:00:00Z" })));
        Assert.Single(responses, response => response.StatusCode == HttpStatusCode.Created);
        Assert.Equal(7, responses.Count(response => response.StatusCode == HttpStatusCode.Conflict));
        Assert.Single((await client.GetFromJsonAsync<RecordResponse[]>($"/api/equipment/{equipmentId}/failures"))!);
    }

    [Fact]
    public async Task ConcurrentOverlappingImportAndRecordSaveOnlyOne()
    {
        var equipmentId = await CreateEquipment("Etch");
        await SignIn(factory.Admin);
        var code = (await client.GetFromJsonAsync<CodeResponse>($"/api/equipment/{equipmentId}"))!.Code;
        // 앞쪽 2,000건은 겹치지 않고 마지막 기록만 한 건 API의 구간과 겹칩니다.
        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        var records = Enumerable.Range(0, 2000)
            .Select(i => new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = start.AddHours(i * 2), endedAt = start.AddHours(i * 2 + 1) })
            .Append(new { equipmentCode = code, kind = "PreventiveMaintenance", startedAt = start.AddHours(-10), endedAt = start.AddHours(-8) })
            .ToArray();
        var responses = await Task.WhenAll(
            client.PostAsJsonAsync("/api/imports/maintenance-records", new { records }),
            client.PostAsJsonAsync($"/api/equipment/{equipmentId}/preventive-maintenance", new { startedAt = start.AddHours(-9), endedAt = start.AddHours(-7) }));

        var importSaved = responses[0].StatusCode == HttpStatusCode.OK;
        var recordSaved = responses[1].StatusCode == HttpStatusCode.Created;
        Assert.True(importSaved ^ recordSaved, $"import {responses[0].StatusCode}, record {responses[1].StatusCode}");
        var saved = (await client.GetFromJsonAsync<RecordResponse[]>($"/api/equipment/{equipmentId}/preventive-maintenance"))!;
        Assert.Equal(importSaved ? 2001 : 1, saved.Length);
    }

    [Fact]
    public async Task OperatorAndProductionManagerCanReadButCannotRecord()
    {
        var equipmentId = await CreateEquipment("Clean");
        foreach (var user in new[] { factory.Operator, factory.Manager })
        {
            await SignIn(user);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync($"/api/equipment/{equipmentId}/failures")).StatusCode);
            Assert.Equal(HttpStatusCode.OK, (await client.GetAsync($"/api/equipment/{equipmentId}/reliability?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")).StatusCode);
            var failure = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/failures", new { cause = "Other", startedAt = "2026-12-01T00:00:00Z", endedAt = "2026-12-01T01:00:00Z" });
            Assert.Equal(HttpStatusCode.Forbidden, failure.StatusCode);
            var pm = await client.PostAsJsonAsync($"/api/equipment/{equipmentId}/preventive-maintenance", new { startedAt = "2026-12-01T00:00:00Z", endedAt = "2026-12-01T01:00:00Z" });
            Assert.Equal(HttpStatusCode.Forbidden, pm.StatusCode);
        }
    }

    [Fact]
    public async Task MissingEquipmentReturnsNotFound()
    {
        await SignIn(factory.Admin);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/equipment/2147483647/failures")).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/equipment/2147483647/reliability?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")).StatusCode);
        var pm = await client.PostAsJsonAsync("/api/equipment/2147483647/preventive-maintenance", new { startedAt = "2026-12-01T00:00:00Z", endedAt = "2026-12-01T01:00:00Z" });
        Assert.Equal(HttpStatusCode.NotFound, pm.StatusCode);
    }

    [Fact]
    public async Task EquipmentReliabilityFollowsTheDocumentedFormulas()
    {
        var equipmentId = await CreateEquipment("Deposition");
        await SignIn(factory.Technician);
        var failures = $"/api/equipment/{equipmentId}/failures";
        // 기간 [12-01, 12-11) = 240시간
        await Record(failures, "Process", "2026-11-30T22:00:00Z", "2026-12-01T02:00:00Z");    // 기간 전 시작: 횟수 제외, 정지 2시간만 반영
        await Record(failures, "Mechanical", "2026-12-02T00:00:00Z", "2026-12-02T04:00:00Z"); // 4시간
        await Record(failures, "Vacuum", "2026-12-05T00:00:00Z", "2026-12-05T02:00:00Z");     // 2시간
        await Record(failures, "Mechanical", "2026-12-06T00:00:00Z", "2026-12-06T06:00:00Z"); // 6시간
        await Record($"/api/equipment/{equipmentId}/preventive-maintenance", null, "2026-12-08T00:00:00Z", "2026-12-08T08:00:00Z"); // PM 8시간
        await Record(failures, "Electrical", "2026-12-10T22:00:00Z", "2026-12-11T04:00:00Z"); // 수리 6시간, 기간 안 정지 2시간

        var result = (await client.GetFromJsonAsync<ReliabilityResponse>($"/api/equipment/{equipmentId}/reliability?from=2026-12-01T00:00:00Z&to=2026-12-11T00:00:00Z"))!;
        Assert.Equal(equipmentId, result.EquipmentId);
        Assert.Equal(1, result.EquipmentCount);
        Assert.Equal(240, result.PeriodHours);
        Assert.Equal(16, result.FailureDowntimeHours);
        Assert.Equal(8, result.PmHours);
        Assert.Equal(216, result.OperatingHours);
        Assert.Equal(4, result.FailureCount);
        Assert.Equal(18, result.RepairHours);
        Assert.Equal(54, result.MtbfHours);
        Assert.Equal(4.5, result.MttrHours);
        Assert.Equal(["Mechanical", "Electrical", "Vacuum"], result.FailuresByCause.Select(item => item.Cause));
        Assert.Equal([2, 1, 1], result.FailuresByCause.Select(item => item.FailureCount));
        Assert.Equal([10.0, 6.0, 2.0], result.FailuresByCause.Select(item => item.RepairHours));
    }

    [Fact]
    public async Task ReliabilityWithoutFailuresHasNoMtbfOrMttr()
    {
        var equipmentId = await CreateEquipment("Clean");
        await SignIn(factory.Admin);
        var result = (await client.GetFromJsonAsync<ReliabilityResponse>($"/api/equipment/{equipmentId}/reliability?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z"))!;
        Assert.Equal(0, result.FailureCount);
        Assert.Equal(24, result.OperatingHours);
        Assert.Null(result.MtbfHours);
        Assert.Null(result.MttrHours);
        Assert.Empty(result.FailuresByCause);
    }

    [Fact]
    public async Task GroupReliabilityAddsUpEveryEquipmentOfTheGroup()
    {
        // 시험 DB는 다른 시험과 공유되므로, 이 시험만 쓰는 먼 미래 기간을 고릅니다.
        var from = new DateTimeOffset(2100, 1, 1, 0, 0, 0, TimeSpan.Zero).AddDays(Random.Shared.Next(0, 300_000));
        var to = from.AddDays(1);
        string At(double hours) => from.AddHours(hours).ToString("O");

        var first = await CreateEquipment("Metrology");
        var second = await CreateEquipment("Metrology");
        await SignIn(factory.Technician);
        await Record($"/api/equipment/{first}/failures", "Software", At(1), At(3));   // 2시간
        await Record($"/api/equipment/{second}/failures", "Software", At(5), At(6));  // 1시간
        await Record($"/api/equipment/{second}/preventive-maintenance", null, At(10), At(14)); // PM 4시간

        var result = (await client.GetFromJsonAsync<ReliabilityResponse>(
            $"/api/equipment/reliability?type=Metrology&from={Uri.EscapeDataString(from.ToString("O"))}&to={Uri.EscapeDataString(to.ToString("O"))}"))!;
        Assert.Null(result.EquipmentId);
        Assert.Equal("Metrology", result.Type);
        Assert.True(result.EquipmentCount >= 2);
        Assert.Equal(24.0 * result.EquipmentCount, result.PeriodHours);
        Assert.Equal(2, result.FailureCount);
        Assert.Equal(3, result.FailureDowntimeHours);
        Assert.Equal(4, result.PmHours);
        Assert.Equal(result.PeriodHours - 7, result.OperatingHours);
        Assert.Equal(result.OperatingHours / 2, result.MtbfHours);
        Assert.Equal(1.5, result.MttrHours);
    }

    [Theory]
    [InlineData("/api/equipment/reliability?type=Metrology&to=2026-12-02T00:00:00Z")]
    [InlineData("/api/equipment/reliability?type=Cnc&from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")]
    [InlineData("/api/equipment/reliability?type=Photo&from=2026-12-02T00:00:00Z&to=2026-12-01T00:00:00Z")]
    [InlineData("/api/equipment/reliability?from=2026-12-01T00:00:00Z&to=2026-12-02T00:00:00Z")]
    public async Task InvalidReliabilityQueryIsRejected(string url)
    {
        await SignIn(factory.Admin);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.GetAsync(url)).StatusCode);
    }

    private async Task Record(string url, string? cause, string startedAt, string endedAt)
    {
        var response = cause is null
            ? await client.PostAsJsonAsync(url, new { startedAt, endedAt })
            : await client.PostAsJsonAsync(url, new { cause, startedAt, endedAt });
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
    }

    private async Task<int> CreateEquipment(string type)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = $"eq-{Guid.NewGuid():N}", name = type, type, bay = "BAY-01" });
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

    private sealed record RecordResponse(long Id, int EquipmentId, string Kind, string? Cause, DateTimeOffset StartedAt, DateTimeOffset EndedAt, double DurationHours, string? Note, string RecordedBy);
    private sealed record CauseSummary(string Cause, int FailureCount, double RepairHours);
    private sealed record ReliabilityResponse(
        int? EquipmentId, string? Type, int EquipmentCount, DateTimeOffset From, DateTimeOffset To,
        double PeriodHours, double OperatingHours, double FailureDowntimeHours, double PmHours,
        int FailureCount, double RepairHours, double? MtbfHours, double? MttrHours, CauseSummary[] FailuresByCause);
    private sealed record IdResponse(int Id);
    private sealed record CodeResponse(string Code);
    private sealed record TokenResponse(string AccessToken);
}
