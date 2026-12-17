using FactoryOps.Api.Data;
using Microsoft.AspNetCore.Identity;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddControllers();
builder.Services.AddProblemDetails();
builder.Services.AddOpenApi();
builder.Services.AddDbContext<FactoryOpsDbContext>((services, options) =>
{
    var configuration = services.GetRequiredService<IConfiguration>();
    var connectionString = configuration.GetConnectionString("FactoryOps")
        ?? throw new InvalidOperationException("Configure ConnectionStrings:FactoryOps before starting the API.");
    var sql = new SqlConnectionStringBuilder(connectionString);
    if (configuration["FactoryOps:DatabasePassword"] is { } password)
        sql.Password = password;

    options.UseSqlServer(sql.ConnectionString);
});
builder.Services.AddAuthentication(IdentityConstants.BearerScheme)
    .AddBearerToken(IdentityConstants.BearerScheme, options => options.BearerTokenExpiration = TimeSpan.FromMinutes(30));
builder.Services.AddAuthorization();
builder.Services.AddIdentityCore<IdentityUser>()
    .AddRoles<IdentityRole>()
    .AddEntityFrameworkStores<FactoryOpsDbContext>()
    .AddSignInManager();

var app = builder.Build();
app.UseExceptionHandler();
app.UseStatusCodePages();
app.UseStaticFiles();   // 화면(wwwroot). 자료는 로그인한 뒤 API로만 읽습니다.
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();

if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
    await DevelopmentDatabase.InitializeAsync(app.Services, app.Configuration);
}

app.Run();

public partial class Program { }
