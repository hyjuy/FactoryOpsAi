using FactoryOps.Api.Equipment;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Data;

public sealed class FactoryOpsDbContext(DbContextOptions<FactoryOpsDbContext> options)
    : IdentityDbContext<IdentityUser>(options)
{
    public DbSet<EquipmentItem> Equipment => Set<EquipmentItem>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);
        modelBuilder.Entity<IdentityUser>().ToTable("Users");
        modelBuilder.Entity<IdentityRole>().ToTable("Roles");

        var equipment = modelBuilder.Entity<EquipmentItem>();
        equipment.HasIndex(item => item.Code).IsUnique();
        equipment.Property(item => item.Code).HasMaxLength(40).IsUnicode(false);
        equipment.Property(item => item.Name).HasMaxLength(100);
        equipment.Property(item => item.Type).HasMaxLength(16).IsUnicode(false);
        equipment.Property(item => item.Bay).HasMaxLength(20).IsUnicode(false);
        equipment.ToTable("Equipment", table =>
            table.HasCheckConstraint("CK_Equipment_Type", SqlIn("Type", EquipmentGroups.All)));
    }

    // 허용 값 목록을 C# 상수에서 만들어 API 검증과 DB 제약이 어긋나지 않게 합니다.
    private static string SqlIn(string column, IEnumerable<string> values) =>
        $"[{column}] IN ({string.Join(", ", values.Select(value => $"'{value}'"))})";
}
