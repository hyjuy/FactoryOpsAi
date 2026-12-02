using FactoryOps.Api.Identity;
using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Data;

internal static class DevelopmentDatabase
{
    public static async Task InitializeAsync(IServiceProvider services, IConfiguration configuration)
    {
        await using var scope = services.CreateAsyncScope();
        var database = scope.ServiceProvider.GetRequiredService<FactoryOpsDbContext>();
        // Apply pending EF Core migrations so schema changes keep existing data.
        await database.Database.MigrateAsync();

        var roles = scope.ServiceProvider.GetRequiredService<RoleManager<IdentityRole>>();
        foreach (var role in AccessRoles.EquipmentReaders.Split(','))
        {
            if (!await roles.RoleExistsAsync(role))
                Check(await roles.CreateAsync(new IdentityRole(role)));
        }

        var users = scope.ServiceProvider.GetRequiredService<UserManager<IdentityUser>>();
        foreach (var account in configuration.GetSection("BootstrapUsers").GetChildren())
        {
            var name = account["UserName"];
            var password = account["Password"];
            var role = account["Role"];
            if (string.IsNullOrWhiteSpace(name) && string.IsNullOrEmpty(password))
                continue;

            if (string.IsNullOrWhiteSpace(name) || string.IsNullOrEmpty(password) || role is null || !await roles.RoleExistsAsync(role))
                throw new InvalidOperationException("Each bootstrap user requires a username, password and valid role.");

            // Bootstrap new accounts only. Existing account privileges are kept in the database.
            if (await users.FindByNameAsync(name) is not null)
                continue;

            await using var transaction = await database.Database.BeginTransactionAsync();
            var user = new IdentityUser(name);
            Check(await users.CreateAsync(user, password));
            Check(await users.AddToRoleAsync(user, role));
            await transaction.CommitAsync();
        }
    }

    private static void Check(IdentityResult result)
    {
        if (!result.Succeeded)
            throw new InvalidOperationException($"Development identity setup failed ({string.Join(", ", result.Errors.Select(error => error.Code))}).");
    }
}
