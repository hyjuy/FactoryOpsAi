using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddLotHolds : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "LotHolds",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    RunId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    LotId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    EquipmentId = table.Column<int>(type: "int", nullable: false),
                    Parameter = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    FirstValue = table.Column<double>(type: "float", nullable: false),
                    MeasuredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    ControlLower = table.Column<double>(type: "float", nullable: false),
                    ControlUpper = table.Column<double>(type: "float", nullable: false),
                    SpecLower = table.Column<double>(type: "float", nullable: false),
                    SpecUpper = table.Column<double>(type: "float", nullable: false),
                    AgreeWithin = table.Column<double>(type: "float", nullable: false),
                    HeldBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: false),
                    HeldAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    RemeasuredValue = table.Column<double>(type: "float", nullable: true),
                    JudgedValue = table.Column<double>(type: "float", nullable: true),
                    RemeasuredBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: true),
                    RemeasuredAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: true),
                    Cause = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    Action = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: true),
                    RecordedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: true),
                    RecordedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: true),
                    DecidedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: true),
                    DecidedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: true),
                    Status = table.Column<string>(type: "varchar(24)", unicode: false, maxLength: 24, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_LotHolds", x => x.Id);
                    table.CheckConstraint("CK_LotHolds_Limits", "[ControlLower] < [ControlUpper] AND [SpecLower] <= [ControlLower] AND [ControlUpper] <= [SpecUpper] AND [AgreeWithin] >= 0");
                    table.CheckConstraint("CK_LotHolds_Steps", "[Status] = 'AwaitingRemeasure' OR ([RemeasuredValue] IS NOT NULL AND [JudgedValue] IS NOT NULL AND [RemeasuredBy] IS NOT NULL AND ([Status] = 'AwaitingRecord' OR ([Cause] IS NOT NULL AND [Action] IS NOT NULL AND [RecordedBy] IS NOT NULL AND ([Status] = 'AwaitingApproval' OR ([Status] IN ('Released', 'Rework', 'Scrapped') AND [DecidedBy] IS NOT NULL AND [DecidedBy] <> [RecordedBy])))))");
                    table.ForeignKey(
                        name: "FK_LotHolds_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateTable(
                name: "ProductLimits",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    Parameter = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    ControlLower = table.Column<double>(type: "float", nullable: false),
                    ControlUpper = table.Column<double>(type: "float", nullable: false),
                    SpecLower = table.Column<double>(type: "float", nullable: false),
                    SpecUpper = table.Column<double>(type: "float", nullable: false),
                    AgreeWithin = table.Column<double>(type: "float", nullable: false),
                    UpdatedBy = table.Column<string>(type: "nvarchar(256)", maxLength: 256, nullable: false),
                    UpdatedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_ProductLimits", x => x.Id);
                    table.CheckConstraint("CK_ProductLimits_Order", "[ControlLower] < [ControlUpper] AND [SpecLower] <= [ControlLower] AND [ControlUpper] <= [SpecUpper] AND [AgreeWithin] >= 0");
                });

            migrationBuilder.CreateIndex(
                name: "IX_LotHolds_EquipmentId",
                table: "LotHolds",
                column: "EquipmentId");

            migrationBuilder.CreateIndex(
                name: "IX_LotHolds_RunId_LotId_Parameter",
                table: "LotHolds",
                columns: new[] { "RunId", "LotId", "Parameter" },
                unique: true,
                filter: "[Status] IN ('AwaitingRemeasure', 'AwaitingRecord', 'AwaitingApproval')");

            migrationBuilder.CreateIndex(
                name: "IX_ProductLimits_Parameter",
                table: "ProductLimits",
                column: "Parameter",
                unique: true);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "LotHolds");

            migrationBuilder.DropTable(
                name: "ProductLimits");
        }
    }
}
