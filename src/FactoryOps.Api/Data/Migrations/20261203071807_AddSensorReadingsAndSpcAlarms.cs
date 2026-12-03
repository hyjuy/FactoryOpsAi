using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddSensorReadingsAndSpcAlarms : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "SensorReadings",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    EquipmentId = table.Column<int>(type: "int", nullable: false),
                    Parameter = table.Column<string>(type: "varchar(32)", unicode: false, maxLength: 32, nullable: false),
                    Value = table.Column<double>(type: "float", nullable: false),
                    MeasuredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    LotId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true),
                    Source = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false, defaultValue: "Manual"),
                    RunId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_SensorReadings", x => x.Id);
                    table.CheckConstraint("CK_SensorReadings_Parameter", "[Parameter] IN ('ChamberPressure', 'RfPower', 'EscTemperature', 'HeaterTemperature', 'GasFlow')");
                    table.CheckConstraint("CK_SensorReadings_Source", "[Source] IN ('Manual', 'Simulation')");
                    table.ForeignKey(
                        name: "FK_SensorReadings_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "SpcAlarms",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    EquipmentId = table.Column<int>(type: "int", nullable: false),
                    Parameter = table.Column<string>(type: "varchar(32)", unicode: false, maxLength: 32, nullable: false),
                    Rule = table.Column<string>(type: "varchar(8)", unicode: false, maxLength: 8, nullable: false),
                    Value = table.Column<double>(type: "float", nullable: false),
                    MeasuredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    LastValue = table.Column<double>(type: "float", nullable: false),
                    LastMeasuredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    Occurrences = table.Column<int>(type: "int", nullable: false),
                    Status = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false),
                    CreatedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    AcknowledgedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: true),
                    AcknowledgedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: true),
                    ClosedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: true),
                    ClosedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: true),
                    Action = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    Source = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false, defaultValue: "Manual"),
                    RunId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_SpcAlarms", x => x.Id);
                    table.CheckConstraint("CK_SpcAlarms_Rule", "[Rule] IN ('WE1', 'WE2', 'WE3', 'WE4')");
                    table.CheckConstraint("CK_SpcAlarms_Source", "[Source] IN ('Manual', 'Simulation')");
                    table.CheckConstraint("CK_SpcAlarms_Status", "[Status] IN ('Open', 'Acknowledged', 'Closed')");
                    table.ForeignKey(
                        name: "FK_SpcAlarms_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "SpcLimits",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    EquipmentId = table.Column<int>(type: "int", nullable: false),
                    Parameter = table.Column<string>(type: "varchar(32)", unicode: false, maxLength: 32, nullable: false),
                    Center = table.Column<double>(type: "float", nullable: false),
                    Sigma = table.Column<double>(type: "float", nullable: false),
                    Rules = table.Column<string>(type: "varchar(32)", unicode: false, maxLength: 32, nullable: false),
                    UpdatedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: false),
                    UpdatedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_SpcLimits", x => x.Id);
                    table.CheckConstraint("CK_SpcLimits_Parameter", "[Parameter] IN ('ChamberPressure', 'RfPower', 'EscTemperature', 'HeaterTemperature', 'GasFlow')");
                    table.CheckConstraint("CK_SpcLimits_Sigma", "[Sigma] > 0");
                    table.ForeignKey(
                        name: "FK_SpcLimits_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateIndex(
                name: "IX_SensorReadings_EquipmentId_Parameter_MeasuredAt_RunId",
                table: "SensorReadings",
                columns: new[] { "EquipmentId", "Parameter", "MeasuredAt", "RunId" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_SpcAlarms_EquipmentId_MeasuredAt",
                table: "SpcAlarms",
                columns: new[] { "EquipmentId", "MeasuredAt" });

            migrationBuilder.CreateIndex(
                name: "IX_SpcAlarms_EquipmentId_Parameter_Rule_RunId",
                table: "SpcAlarms",
                columns: new[] { "EquipmentId", "Parameter", "Rule", "RunId" },
                unique: true,
                filter: "[Status] = 'Open'");

            migrationBuilder.CreateIndex(
                name: "IX_SpcLimits_EquipmentId_Parameter",
                table: "SpcLimits",
                columns: new[] { "EquipmentId", "Parameter" },
                unique: true);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "SensorReadings");

            migrationBuilder.DropTable(
                name: "SpcAlarms");

            migrationBuilder.DropTable(
                name: "SpcLimits");
        }
    }
}
