using FactoryOps.Api.Data;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;
using Xunit;

// 마이그레이션 자체를 시험합니다. 다른 시험이 쓰는 FactoryOpsTests DB와 섞이지 않도록 시험마다 새 DB를 만들고 지웁니다.
public sealed class MigrationTests
{
    [Fact]
    public async Task SemiconductorEquipmentGroupsStopsWhenOldEquipmentExistsAndLeavesTheDatabaseUnchanged()
    {
        await using var database = CreateContext($"FactoryOpsMigration_{Guid.NewGuid():N}");
        var migrator = database.GetService<IMigrator>();
        try
        {
            // 5단계 직전까지 적용하고, 옛 종류(Cnc)의 설비를 하나 넣습니다.
            await migrator.MigrateAsync("AddEquipmentRowVersion");
            await database.Database.ExecuteSqlRawAsync("INSERT INTO [Equipment] ([Code], [Name], [Type]) VALUES ('CNC-001', 'Old lathe', 'Cnc')");

            var error = await Assert.ThrowsAsync<SqlException>(() => migrator.MigrateAsync());
            Assert.Contains("old types (Cnc, Conveyor)", error.Message);

            // 마이그레이션은 트랜잭션 안에서 중단되므로 이력, 스키마, 행이 모두 그대로입니다.
            var applied = await database.Database.GetAppliedMigrationsAsync();
            Assert.EndsWith("_AddEquipmentRowVersion", applied.Last());
            var remaining = await database.Database.SqlQueryRaw<string>("SELECT [Type] AS [Value] FROM [Equipment]").ToListAsync();
            Assert.Equal(["Cnc"], remaining);
            var bayColumns = await database.Database.SqlQueryRaw<int>("SELECT COUNT(*) AS [Value] FROM sys.columns WHERE [object_id] = OBJECT_ID('Equipment') AND [name] = 'Bay'").SingleAsync();
            Assert.Equal(0, bayColumns);

            // 옛 설비를 지우면 끝까지 적용됩니다.
            await database.Database.ExecuteSqlRawAsync("DELETE FROM [Equipment]");
            await migrator.MigrateAsync();
            Assert.Empty(await database.Database.GetPendingMigrationsAsync());
        }
        finally
        {
            await database.Database.EnsureDeletedAsync();
        }
    }

    private static FactoryOpsDbContext CreateContext(string databaseName)
    {
        var connection = new SqlConnectionStringBuilder(Environment.GetEnvironmentVariable("FACTORYOPS_TEST_SQL")
            ?? throw new InvalidOperationException("Set FACTORYOPS_TEST_SQL or run the Docker Compose test service."))
        {
            InitialCatalog = databaseName
        };
        if (Environment.GetEnvironmentVariable("FactoryOps__DatabasePassword") is { } password)
            connection.Password = password;
        return new FactoryOpsDbContext(new DbContextOptionsBuilder<FactoryOpsDbContext>().UseSqlServer(connection.ConnectionString).Options);
    }
}
