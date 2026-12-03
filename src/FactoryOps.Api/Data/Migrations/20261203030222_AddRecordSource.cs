using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddRecordSource : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            // Source 기본값이 'Manual'이므로 기존 상태·고장·PM 기록은 모두 직접 기록한 값(Manual)이 됩니다.
            migrationBuilder.AddColumn<string>(
                name: "RunId",
                table: "MaintenanceRecords",
                type: "nvarchar(64)",
                maxLength: 64,
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "Source",
                table: "MaintenanceRecords",
                type: "varchar(16)",
                unicode: false,
                maxLength: 16,
                nullable: false,
                defaultValue: "Manual");

            migrationBuilder.AddColumn<string>(
                name: "RunId",
                table: "EquipmentStateEvents",
                type: "nvarchar(64)",
                maxLength: 64,
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "Source",
                table: "EquipmentStateEvents",
                type: "varchar(16)",
                unicode: false,
                maxLength: 16,
                nullable: false,
                defaultValue: "Manual");

            migrationBuilder.AddCheckConstraint(
                name: "CK_MaintenanceRecords_Source",
                table: "MaintenanceRecords",
                sql: "[Source] IN ('Manual', 'Simulation')");

            migrationBuilder.AddCheckConstraint(
                name: "CK_EquipmentStateEvents_Source",
                table: "EquipmentStateEvents",
                sql: "[Source] IN ('Manual', 'Simulation')");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropCheckConstraint(
                name: "CK_MaintenanceRecords_Source",
                table: "MaintenanceRecords");

            migrationBuilder.DropCheckConstraint(
                name: "CK_EquipmentStateEvents_Source",
                table: "EquipmentStateEvents");

            migrationBuilder.DropColumn(
                name: "RunId",
                table: "MaintenanceRecords");

            migrationBuilder.DropColumn(
                name: "Source",
                table: "MaintenanceRecords");

            migrationBuilder.DropColumn(
                name: "RunId",
                table: "EquipmentStateEvents");

            migrationBuilder.DropColumn(
                name: "Source",
                table: "EquipmentStateEvents");
        }
    }
}
