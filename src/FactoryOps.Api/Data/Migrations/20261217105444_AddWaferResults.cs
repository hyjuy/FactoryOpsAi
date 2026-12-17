using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddWaferResults : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "WaferResults",
                columns: table => new
                {
                    Id = table.Column<long>(type: "bigint", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    EquipmentId = table.Column<int>(type: "int", nullable: false),
                    RunId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    LotId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    WaferNo = table.Column<int>(type: "int", nullable: false),
                    Recipe = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    Parameter = table.Column<string>(type: "varchar(32)", unicode: false, maxLength: 32, nullable: false),
                    Value = table.Column<double>(type: "float", nullable: false),
                    Source = table.Column<string>(type: "varchar(16)", unicode: false, maxLength: 16, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_WaferResults", x => x.Id);
                    table.CheckConstraint("CK_WaferResults_SourceParameter", "([Source] = 'Measured' AND [Parameter] IN ('MeasuredDepth', 'Sf6Seconds', 'OesEtchFMedian', 'OesEtchFIqr', 'OesEtchC2Median', 'OesEtchC2Iqr', 'OesEtchLogratioMedian', 'OesEtchLogratioIqr', 'OesPassivationFMedian', 'OesPassivationFIqr', 'OesPassivationC2Median', 'OesPassivationC2Iqr', 'OesPassivationLogratioMedian', 'OesPassivationLogratioIqr')) OR ([Source] = 'Model' AND [Parameter] IN ('PredictedDepth', 'PredictedDepthHalfWidth', 'UnusualProcess'))");
                    table.ForeignKey(
                        name: "FK_WaferResults_Equipment_EquipmentId",
                        column: x => x.EquipmentId,
                        principalTable: "Equipment",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                });

            migrationBuilder.CreateIndex(
                name: "IX_WaferResults_EquipmentId_RunId_LotId_WaferNo_Parameter",
                table: "WaferResults",
                columns: new[] { "EquipmentId", "RunId", "LotId", "WaferNo", "Parameter" },
                unique: true);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "WaferResults");
        }
    }
}
