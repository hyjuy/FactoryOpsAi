using FactoryOps.Api.Equipment;
using FactoryOps.Api.Maintenance;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;

namespace FactoryOps.Api.Data;

public sealed class FactoryOpsDbContext(DbContextOptions<FactoryOpsDbContext> options)
    : IdentityDbContext<IdentityUser>(options)
{
    public DbSet<EquipmentItem> Equipment => Set<EquipmentItem>();
    public DbSet<EquipmentStateEvent> EquipmentStateEvents => Set<EquipmentStateEvent>();
    public DbSet<MaintenanceRecord> MaintenanceRecords => Set<MaintenanceRecord>();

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

        var states = modelBuilder.Entity<EquipmentStateEvent>();
        states.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        // 같은 설비에 같은 시각의 상태 변경은 하나뿐입니다. 이 인덱스는 기간 조회에도 쓰입니다.
        states.HasIndex(item => new { item.EquipmentId, item.StartedAt }).IsUnique();
        states.Property(item => item.State).HasMaxLength(24).IsUnicode(false);
        states.Property(item => item.Note).HasMaxLength(200);
        states.Property(item => item.RecordedBy).HasMaxLength(256);
        states.ToTable("EquipmentStateEvents", table =>
            table.HasCheckConstraint("CK_EquipmentStateEvents_State", SqlIn("State", EquipmentStates.All)));

        var maintenance = modelBuilder.Entity<MaintenanceRecord>();
        maintenance.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        maintenance.HasIndex(item => new { item.EquipmentId, item.StartedAt });
        maintenance.Property(item => item.Kind).HasMaxLength(24).IsUnicode(false);
        maintenance.Property(item => item.Cause).HasMaxLength(16).IsUnicode(false);
        maintenance.Property(item => item.Note).HasMaxLength(200);
        maintenance.Property(item => item.RecordedBy).HasMaxLength(256);
        maintenance.ToTable("MaintenanceRecords", table =>
        {
            table.HasCheckConstraint("CK_MaintenanceRecords_Period", "[EndedAt] > [StartedAt]");
            // 고장은 원인 분류가 반드시 있고, PM은 원인이 없습니다.
            // NULL IN (...)은 UNKNOWN이라 검사를 통과하므로 IS NOT NULL을 따로 적습니다.
            table.HasCheckConstraint("CK_MaintenanceRecords_KindCause",
                $"([Kind] = '{MaintenanceKinds.Failure}' AND [Cause] IS NOT NULL AND {SqlIn("Cause", FailureCauses.All)}) " +
                $"OR ([Kind] = '{MaintenanceKinds.PreventiveMaintenance}' AND [Cause] IS NULL)");
        });
    }

    // 허용 값 목록을 C# 상수에서 만들어 API 검증과 DB 제약이 어긋나지 않게 합니다.
    private static string SqlIn(string column, IEnumerable<string> values) =>
        $"[{column}] IN ({string.Join(", ", values.Select(value => $"'{value}'"))})";
}
