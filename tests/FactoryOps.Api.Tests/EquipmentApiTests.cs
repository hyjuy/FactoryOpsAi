using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Xunit;

public sealed class EquipmentApiTests : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client;
    private readonly ApiFactory factory;

    public EquipmentApiTests(ApiFactory factory)
    {
        this.factory = factory;
        client = factory.CreateClient();
    }

    [Fact]
    public async Task AdministratorCanRegisterUpdateAndReadEquipment()
    {
        await SignIn(factory.Admin);
        var code = NewCode();
        var created = await client.PostAsJsonAsync("/api/equipment", new { code, name = "Scanner 1", type = "Photo", bay = "photo-01" });
        Assert.Equal(HttpStatusCode.Created, created.StatusCode);
        var location = created.Headers.Location;
        Assert.NotNull(location);
        var initial = Assert.IsType<EquipmentItem>(await client.GetFromJsonAsync<EquipmentItem>(location));
        Assert.Equal(code.ToUpperInvariant(), initial.Code);
        Assert.Equal("Photo", initial.Type);
        Assert.Equal("PHOTO-01", initial.Bay);

        var updated = await client.PutAsJsonAsync(location, new { code, name = "Etcher 1", type = "Etch", bay = "ETCH-02", rowVersion = initial.RowVersion });
        Assert.Equal(HttpStatusCode.OK, updated.StatusCode);
        var saved = Assert.IsType<EquipmentItem>(await client.GetFromJsonAsync<EquipmentItem>(location));
        Assert.Equal(initial.Id, saved.Id);
        Assert.Equal("Etcher 1", saved.Name);
        Assert.Equal("Etch", saved.Type);
        Assert.Equal("ETCH-02", saved.Bay);
        var list = await client.GetFromJsonAsync<EquipmentItem[]>("/api/equipment");
        Assert.Contains(list!, item => item.Id == saved.Id);
    }

    [Theory]
    [InlineData("Clean")]
    [InlineData("Deposition")]
    [InlineData("Photo")]
    [InlineData("Etch")]
    [InlineData("Metrology")]
    public async Task EverySemiconductorGroupCanBeRegistered(string type)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = NewCode(), name = type, type, bay = "BAY-01" });
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
    }

    [Theory]
    [InlineData("Cnc", "BAY-01")]
    [InlineData("Conveyor", "BAY-01")]
    [InlineData("photo", "BAY-01")]
    [InlineData("Photo", "")]
    [InlineData("Photo", "bay 1")]
    public async Task OldTypesAndInvalidBaysAreRejected(string type, string bay)
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = NewCode(), name = "Rejected", type, bay });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task MissingBayIsRejected()
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = NewCode(), name = "No bay", type = "Etch" });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task ConcurrentRegistrationsWithTheSameCodeSaveExactlyOneRecord()
    {
        await SignIn(factory.Admin);
        var code = NewCode();
        var responses = await Task.WhenAll(
            client.PostAsJsonAsync("/api/equipment", new { code, name = "First", type = "Clean", bay = "CLEAN-01" }),
            client.PostAsJsonAsync("/api/equipment", new { code = code.ToUpperInvariant(), name = "Second", type = "Clean", bay = "CLEAN-01" }));
        Assert.Single(responses, response => response.StatusCode == HttpStatusCode.Created);
        Assert.Single(responses, response => response.StatusCode == HttpStatusCode.Conflict);
        var list = await client.GetFromJsonAsync<EquipmentItem[]>("/api/equipment");
        Assert.Single(list!, item => item.Code == code.ToUpperInvariant());
    }

    [Fact]
    public async Task InvalidInputReturnsValidationDetails()
    {
        await SignIn(factory.Admin);
        var response = await client.PostAsJsonAsync("/api/equipment", new { code = "?", name = " ", type = "Unrecognized", bay = "BAY-01" });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        Assert.Equal("application/problem+json", response.Content.Headers.ContentType?.MediaType);
    }

    [Fact]
    public async Task UpdateWithStaleRowVersionReturnsConflict()
    {
        await SignIn(factory.Admin);
        var code = NewCode();
        var created = await client.PostAsJsonAsync("/api/equipment", new { code, name = "CVD 1", type = "Deposition", bay = "DEPO-01" });
        var location = created.Headers.Location!;
        var original = (await client.GetFromJsonAsync<EquipmentItem>(location))!;

        // 첫 번째 수정은 성공하고, DB 버전이 바뀝니다.
        var first = await client.PutAsJsonAsync(location, new { code, name = "A", type = "Deposition", bay = "DEPO-01", rowVersion = original.RowVersion });
        Assert.Equal(HttpStatusCode.OK, first.StatusCode);

        // 같은 옛 버전으로 다시 수정하면 충돌입니다.
        var second = await client.PutAsJsonAsync(location, new { code, name = "B", type = "Deposition", bay = "DEPO-01", rowVersion = original.RowVersion });
        Assert.Equal(HttpStatusCode.Conflict, second.StatusCode);

        var saved = (await client.GetFromJsonAsync<EquipmentItem>(location))!;
        Assert.Equal("A", saved.Name);
    }


    [Fact]
    public async Task MissingEquipmentReturnsNotFound()
    {
        await SignIn(factory.Admin);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync("/api/equipment/2147483647")).StatusCode);
    }

    [Fact]
    public async Task AnonymousUserCannotReadEquipment()
    {
        Assert.Equal(HttpStatusCode.Unauthorized, (await client.GetAsync("/api/equipment")).StatusCode);
    }

    [Fact]
    public async Task OperatorCanReadButCannotWrite()
    {
        await SignIn(factory.Operator);
        Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/equipment")).StatusCode);
        var result = await client.PostAsJsonAsync("/api/equipment", new { code = NewCode(), name = "CVD 1", type = "Deposition", bay = "DEPO-01" });
        Assert.Equal(HttpStatusCode.Forbidden, result.StatusCode);
    }

    [Fact]
    public async Task WrongPasswordDoesNotIssueToken()
    {
        var result = await client.PostAsJsonAsync("/api/auth/login", new { userName = factory.Admin, password = "wrong" });
        Assert.Equal(HttpStatusCode.Unauthorized, result.StatusCode);
    }

    private async Task SignIn(string userName)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName, password = factory.Password });
        response.EnsureSuccessStatusCode();
        var token = Assert.IsType<TokenResponse>(await response.Content.ReadFromJsonAsync<TokenResponse>());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token.AccessToken);
    }

    private static string NewCode() => $"eq-{Guid.NewGuid():N}";

    private sealed record EquipmentItem(int Id, string Code, string Name, string Type, string Bay, byte[] RowVersion);
    private sealed record TokenResponse(string AccessToken);

    public sealed class ApiFactory : WebApplicationFactory<Program>
    {
        private readonly string suffix = Guid.NewGuid().ToString("N");
        public string Admin => $"admin-{suffix}";
        public string Operator => $"operator-{suffix}";
        public string Manager => $"manager-{suffix}";
        public string Technician => $"technician-{suffix}";
        public string Password { get; } = $"Test!a1{Guid.NewGuid():N}";

        protected override void ConfigureWebHost(IWebHostBuilder builder)
        {
            builder.UseEnvironment("Development");
            var connection = Environment.GetEnvironmentVariable("FACTORYOPS_TEST_SQL")
                ?? throw new InvalidOperationException("Set FACTORYOPS_TEST_SQL or run the Docker Compose test service.");
            builder.ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["ConnectionStrings:FactoryOps"] = connection,
                ["BootstrapUsers:0:UserName"] = Admin,
                ["BootstrapUsers:0:Password"] = Password,
                ["BootstrapUsers:0:Role"] = "SystemAdministrator",
                ["BootstrapUsers:1:UserName"] = Operator,
                ["BootstrapUsers:1:Password"] = Password,
                ["BootstrapUsers:1:Role"] = "Operator",
                ["BootstrapUsers:2:UserName"] = Manager,
                ["BootstrapUsers:2:Password"] = Password,
                ["BootstrapUsers:2:Role"] = "ProductionManager",
                ["BootstrapUsers:3:UserName"] = Technician,
                ["BootstrapUsers:3:Password"] = Password,
                ["BootstrapUsers:3:Role"] = "MaintenanceTechnician"
            }));
        }
    }
}
