using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddEquipmentFindings : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropCheckConstraint(
                name: "CK_WaferResults_SourceParameter",
                table: "WaferResults");

            migrationBuilder.AddCheckConstraint(
                name: "CK_WaferResults_SourceParameter",
                table: "WaferResults",
                sql: "([Source] = 'Measured' AND [Parameter] IN ('MeasuredDepth', 'Sf6Seconds', 'FailedStrikes', 'OesEtchFMedian', 'OesEtchFIqr', 'OesEtchC2Median', 'OesEtchC2Iqr', 'OesEtchLogratioMedian', 'OesEtchLogratioIqr', 'OesPassivationFMedian', 'OesPassivationFIqr', 'OesPassivationC2Median', 'OesPassivationC2Iqr', 'OesPassivationLogratioMedian', 'OesPassivationLogratioIqr')) OR ([Source] = 'Model' AND [Parameter] IN ('PredictedDepth', 'PredictedDepthHalfWidth', 'UnusualProcess', 'CorrectedDepth', 'GaugeJumpPoints'))");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropCheckConstraint(
                name: "CK_WaferResults_SourceParameter",
                table: "WaferResults");

            migrationBuilder.AddCheckConstraint(
                name: "CK_WaferResults_SourceParameter",
                table: "WaferResults",
                sql: "([Source] = 'Measured' AND [Parameter] IN ('MeasuredDepth', 'Sf6Seconds', 'OesEtchFMedian', 'OesEtchFIqr', 'OesEtchC2Median', 'OesEtchC2Iqr', 'OesEtchLogratioMedian', 'OesEtchLogratioIqr', 'OesPassivationFMedian', 'OesPassivationFIqr', 'OesPassivationC2Median', 'OesPassivationC2Iqr', 'OesPassivationLogratioMedian', 'OesPassivationLogratioIqr')) OR ([Source] = 'Model' AND [Parameter] IN ('PredictedDepth', 'PredictedDepthHalfWidth', 'UnusualProcess'))");
        }
    }
}
