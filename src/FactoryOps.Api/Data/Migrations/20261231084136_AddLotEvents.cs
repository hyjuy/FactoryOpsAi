using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddLotEvents : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "FailurePhases",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    MaintenanceRecordId = table.Column<long>(type: "bigint", nullable: false),
                    Phase = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false),
                    StartedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    EndedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    Assumed = table.Column<bool>(type: "bit", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_FailurePhases", x => x.Id);
                    table.CheckConstraint("CK_FailurePhases_Period", "[EndedAt] > [StartedAt]");
                    table.CheckConstraint("CK_FailurePhases_Phase", "[Phase] IN ('waiting', 'diagnosis', 'part_wait', 'repair', 'verification')");
                    table.ForeignKey(
                        name: "FK_FailurePhases_MaintenanceRecords_MaintenanceRecordId",
                        column: x => x.MaintenanceRecordId,
                        principalTable: "MaintenanceRecords",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "LotEvents",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false),
                    RunId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    EventId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    OccurredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    EventType = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false),
                    EquipmentId = table.Column<int>(type: "int", nullable: true),
                    LotId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true),
                    RecipeId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true),
                    MaintenanceKind = table.Column<string>(type: "varchar(24)", unicode: false, maxLength: 24, nullable: true),
                    Cause = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: true),
                    MaintenanceRecordId = table.Column<long>(type: "bigint", nullable: true),
                    RecordedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: false),
                    Source = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_LotEvents", x => x.Id);
                    table.CheckConstraint("CK_LotEvents_Fields", "([EventType] IN ('LotReleased', 'LotCompleted', 'LotScrapped', 'HoldReleased') AND [EquipmentId] IS NULL AND [LotId] IS NOT NULL AND [MaintenanceKind] IS NULL) OR ([EventType] IN ('TrackIn', 'TrackOut', 'Alarm', 'LotHold') AND [EquipmentId] IS NOT NULL AND [LotId] IS NOT NULL AND [MaintenanceKind] IS NULL) OR ([EventType] = 'EquipmentDown' AND [EquipmentId] IS NOT NULL AND [LotId] IS NULL AND [MaintenanceKind] IS NOT NULL) OR ([EventType] = 'EquipmentUp' AND [EquipmentId] IS NOT NULL AND [LotId] IS NULL AND [MaintenanceKind] IS NULL)");
                    table.CheckConstraint("CK_LotEvents_Source", "[Source] = 'Simulation'");
                    table.ForeignKey(
                        name: "FK_LotEvents_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "FK_LotEvents_MaintenanceRecords_MaintenanceRecordId",
                        column: x => x.MaintenanceRecordId,
                        principalTable: "MaintenanceRecords",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateIndex(
                name: "IX_FailurePhases_MaintenanceRecordId_Phase",
                table: "FailurePhases",
                columns: new[] { "MaintenanceRecordId", "Phase" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_LotEvents_EquipmentId",
                table: "LotEvents",
                column: "EquipmentId",
                filter: "[EventType] = 'EquipmentDown' AND [MaintenanceRecordId] IS NULL");

            migrationBuilder.CreateIndex(
                name: "IX_LotEvents_MaintenanceRecordId",
                table: "LotEvents",
                column: "MaintenanceRecordId");

            migrationBuilder.CreateIndex(
                name: "IX_LotEvents_RunId_EquipmentId_OccurredAt",
                table: "LotEvents",
                columns: new[] { "RunId", "EquipmentId", "OccurredAt" });

            migrationBuilder.CreateIndex(
                name: "IX_LotEvents_RunId_EventId",
                table: "LotEvents",
                columns: new[] { "RunId", "EventId" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_LotEvents_RunId_LotId_OccurredAt",
                table: "LotEvents",
                columns: new[] { "RunId", "LotId", "OccurredAt" });
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "FailurePhases");

            migrationBuilder.DropTable(
                name: "LotEvents");
        }
    }
}
