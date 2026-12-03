using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using Xunit;

public sealed class UsersApiTests(EquipmentApiTests.ApiFactory factory) : IClassFixture<EquipmentApiTests.ApiFactory>
{
    private readonly HttpClient client = factory.CreateClient();

    [Fact]
    public async Task AdministratorCreatesUserWhoCanSignInWithTheGivenRole()
    {
        await SignIn(factory.Admin, factory.Password);
        var userName = NewUserName();
        var password = NewPassword();

        var created = await client.PostAsJsonAsync("/api/users", new { userName, password, role = "MaintenanceTechnician" });
        Assert.Equal(HttpStatusCode.Created, created.StatusCode);
        var location = created.Headers.Location;
        Assert.NotNull(location);
        var saved = Assert.IsType<UserResponse>(await client.GetFromJsonAsync<UserResponse>(location));
        Assert.Equal(userName, saved.UserName);
        Assert.Equal(["MaintenanceTechnician"], saved.Roles);

        // The new account works and has reader permissions only.
        await SignIn(userName, password);
        Assert.Equal(HttpStatusCode.OK, (await client.GetAsync("/api/equipment")).StatusCode);
        var write = await client.PostAsJsonAsync("/api/equipment", new { code = $"eq-{Guid.NewGuid():N}", name = "CVD", type = "Deposition", bay = "DEPO-01" });
        Assert.Equal(HttpStatusCode.Forbidden, write.StatusCode);
    }

    [Fact]
    public async Task DuplicateUserNameReturnsConflict()
    {
        await SignIn(factory.Admin, factory.Password);
        var userName = NewUserName();
        var first = await client.PostAsJsonAsync("/api/users", new { userName, password = NewPassword(), role = "Operator" });
        Assert.Equal(HttpStatusCode.Created, first.StatusCode);

        var second = await client.PostAsJsonAsync("/api/users", new { userName = userName.ToUpperInvariant(), password = NewPassword(), role = "Operator" });
        Assert.Equal(HttpStatusCode.Conflict, second.StatusCode);
    }

    [Fact]
    public async Task WeakPasswordReturnsValidationDetailsAndCreatesNoUser()
    {
        await SignIn(factory.Admin, factory.Password);
        var userName = NewUserName();
        var response = await client.PostAsJsonAsync("/api/users", new { userName, password = "short", role = "Operator" });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        Assert.Equal("application/problem+json", response.Content.Headers.ContentType?.MediaType);

        var login = await client.PostAsJsonAsync("/api/auth/login", new { userName, password = "short" });
        Assert.Equal(HttpStatusCode.Unauthorized, login.StatusCode);
    }

    [Fact]
    public async Task UnknownRoleIsRejected()
    {
        await SignIn(factory.Admin, factory.Password);
        var response = await client.PostAsJsonAsync("/api/users", new { userName = NewUserName(), password = NewPassword(), role = "Visitor" });
        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
    }

    [Fact]
    public async Task OperatorCannotCreateUsers()
    {
        await SignIn(factory.Operator, factory.Password);
        var response = await client.PostAsJsonAsync("/api/users", new { userName = NewUserName(), password = NewPassword(), role = "SystemAdministrator" });
        Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
    }

    private async Task SignIn(string userName, string password)
    {
        var response = await client.PostAsJsonAsync("/api/auth/login", new { userName, password });
        response.EnsureSuccessStatusCode();
        var token = Assert.IsType<TokenResponse>(await response.Content.ReadFromJsonAsync<TokenResponse>());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token.AccessToken);
    }

    private static string NewUserName() => $"user-{Guid.NewGuid():N}";
    private static string NewPassword() => $"Test!a1{Guid.NewGuid():N}";

    private sealed record UserResponse(string Id, string UserName, string[] Roles);
    private sealed record TokenResponse(string AccessToken);
}
