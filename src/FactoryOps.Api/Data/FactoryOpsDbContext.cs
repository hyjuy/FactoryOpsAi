using FactoryOps.Api.Equipment;
using FactoryOps.Api.Imports;
using FactoryOps.Api.Maintenance;
using FactoryOps.Api.Spc;
using FactoryOps.Api.Wafers;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace FactoryOps.Api.Data;

public sealed class FactoryOpsDbContext(DbContextOptions<FactoryOpsDbContext> options)
    : IdentityDbContext<IdentityUser>(options)
{
    public DbSet<EquipmentItem> Equipment => Set<EquipmentItem>();
    public DbSet<EquipmentStateEvent> EquipmentStateEvents => Set<EquipmentStateEvent>();
    public DbSet<MaintenanceRecord> MaintenanceRecords => Set<MaintenanceRecord>();
    public DbSet<SensorReading> SensorReadings => Set<SensorReading>();
    public DbSet<SpcLimit> SpcLimits => Set<SpcLimit>();
    public DbSet<SpcAlarm> SpcAlarms => Set<SpcAlarm>();
    public DbSet<WaferResult> WaferResults => Set<WaferResult>();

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
        ConfigureSource(states.Property(item => item.Source), states.Property(item => item.RunId));
        states.ToTable("EquipmentStateEvents", table =>
        {
            table.HasCheckConstraint("CK_EquipmentStateEvents_State", SqlIn("State", EquipmentStates.All));
            table.HasCheckConstraint("CK_EquipmentStateEvents_Source", SqlIn("Source", RecordSources.All));
        });

        var maintenance = modelBuilder.Entity<MaintenanceRecord>();
        maintenance.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        maintenance.HasIndex(item => new { item.EquipmentId, item.StartedAt });
        maintenance.Property(item => item.Kind).HasMaxLength(24).IsUnicode(false);
        maintenance.Property(item => item.Cause).HasMaxLength(16).IsUnicode(false);
        maintenance.Property(item => item.Note).HasMaxLength(200);
        maintenance.Property(item => item.RecordedBy).HasMaxLength(256);
        ConfigureSource(maintenance.Property(item => item.Source), maintenance.Property(item => item.RunId));
        maintenance.ToTable("MaintenanceRecords", table =>
        {
            table.HasCheckConstraint("CK_MaintenanceRecords_Source", SqlIn("Source", RecordSources.All));
            table.HasCheckConstraint("CK_MaintenanceRecords_Period", "[EndedAt] > [StartedAt]");
            // 고장은 원인 분류가 반드시 있고, PM은 원인이 없습니다.
            // NULL IN (...)은 UNKNOWN이라 검사를 통과하므로 IS NOT NULL을 따로 적습니다.
            table.HasCheckConstraint("CK_MaintenanceRecords_KindCause",
                $"([Kind] = '{MaintenanceKinds.Failure}' AND [Cause] IS NOT NULL AND {SqlIn("Cause", FailureCauses.All)}) " +
                $"OR ([Kind] = '{MaintenanceKinds.PreventiveMaintenance}' AND [Cause] IS NULL)");
        });

        var readings = modelBuilder.Entity<SensorReading>();
        readings.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        // 설비·항목별 시간 순 조회와 SPC 판정(최근 7점 조회)에 쓰는 인덱스입니다.
        // 같은 설비·항목·시각·RunId의 값은 하나뿐입니다. EF Core는 nullable 열의 고유 인덱스에 "RunId IS NOT NULL" 필터를 붙이므로
        // 필터를 지워 RunId가 없는 값(NULL)끼리도 중복을 막습니다 (SQL Server 고유 인덱스는 NULL끼리 같은 값으로 봅니다).
        readings.HasIndex(item => new { item.EquipmentId, item.Parameter, item.MeasuredAt, item.RunId }).IsUnique().HasFilter(null);
        readings.Property(item => item.Parameter).HasMaxLength(32).IsUnicode(false);
        readings.Property(item => item.LotId).HasMaxLength(64);
        ConfigureSource(readings.Property(item => item.Source), readings.Property(item => item.RunId));
        readings.ToTable("SensorReadings", table =>
        {
            table.HasCheckConstraint("CK_SensorReadings_Parameter", SqlIn("Parameter", SensorParameters.All));
            table.HasCheckConstraint("CK_SensorReadings_Source", SqlIn("Source", RecordSources.All));
        });

        var limits = modelBuilder.Entity<SpcLimit>();
        limits.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        limits.HasIndex(item => new { item.EquipmentId, item.Parameter }).IsUnique();
        limits.Property(item => item.Parameter).HasMaxLength(32).IsUnicode(false);
        limits.Property(item => item.Rules).HasMaxLength(32).IsUnicode(false);
        limits.Property(item => item.UpdatedBy).HasMaxLength(256);
        limits.Ignore(item => item.RuleList);
        limits.ToTable("SpcLimits", table =>
        {
            table.HasCheckConstraint("CK_SpcLimits_Parameter", SqlIn("Parameter", SensorParameters.All));
            table.HasCheckConstraint("CK_SpcLimits_Sigma", "[Sigma] > 0");
        });

        var alarms = modelBuilder.Entity<SpcAlarm>();
        alarms.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        // 같은 설비·항목·규칙·RunId에 Open 알람은 하나뿐입니다. 판정은 설비 잠금 안에서 하지만 DB에서도 막습니다.
        alarms.HasIndex(item => new { item.EquipmentId, item.Parameter, item.Rule, item.RunId })
            .IsUnique().HasFilter($"[Status] = '{AlarmStatuses.Open}'");
        alarms.HasIndex(item => new { item.EquipmentId, item.MeasuredAt });
        alarms.Property(item => item.Parameter).HasMaxLength(32).IsUnicode(false);
        alarms.Property(item => item.Rule).HasMaxLength(8).IsUnicode(false);
        alarms.Property(item => item.Status).HasMaxLength(16).IsUnicode(false);
        alarms.Property(item => item.AcknowledgedBy).HasMaxLength(256);
        alarms.Property(item => item.ClosedBy).HasMaxLength(256);
        alarms.Property(item => item.Action).HasMaxLength(500);
        ConfigureSource(alarms.Property(item => item.Source), alarms.Property(item => item.RunId));
        alarms.ToTable("SpcAlarms", table =>
        {
            table.HasCheckConstraint("CK_SpcAlarms_Rule", SqlIn("Rule", WesternElectricRules.All));
            table.HasCheckConstraint("CK_SpcAlarms_Status", SqlIn("Status", AlarmStatuses.All));
            table.HasCheckConstraint("CK_SpcAlarms_Source", SqlIn("Source", RecordSources.All));
        });

        var wafers = modelBuilder.Entity<WaferResult>();
        wafers.HasOne<EquipmentItem>().WithMany().HasForeignKey(item => item.EquipmentId).OnDelete(DeleteBehavior.Restrict);
        wafers.HasIndex(item => new { item.EquipmentId, item.RunId, item.LotId, item.WaferNo, item.Parameter }).IsUnique();
        wafers.Property(item => item.RunId).HasMaxLength(64);
        wafers.Property(item => item.LotId).HasMaxLength(64);
        wafers.Property(item => item.Recipe).HasMaxLength(64);
        wafers.Property(item => item.Parameter).HasMaxLength(32).IsUnicode(false);
        wafers.Property(item => item.Source).HasMaxLength(16).IsUnicode(false);
        wafers.ToTable("WaferResults", table =>
            // 항목과 출처의 짝까지 DB에서 막습니다.
            table.HasCheckConstraint("CK_WaferResults_SourceParameter", string.Join(" OR ", WaferParameters.BySource.Select(item =>
                $"([Source] = '{item.Key}' AND {SqlIn("Parameter", item.Value)})"))));
    }

    // 출처 컬럼의 기본값을 Manual로 두어, 컬럼을 추가할 때 기존 행이 모두 Manual이 되게 합니다.
    private static void ConfigureSource(PropertyBuilder<string> source, PropertyBuilder<string?> runId)
    {
        source.HasMaxLength(16).IsUnicode(false).HasDefaultValue(RecordSources.Manual);
        runId.HasMaxLength(64);
    }

    // 허용 값 목록을 C# 상수에서 만들어 API 검증과 DB 제약이 어긋나지 않게 합니다.
    private static string SqlIn(string column, IEnumerable<string> values) =>
        $"[{column}] IN ({string.Join(", ", values.Select(value => $"'{value}'"))})";
}
