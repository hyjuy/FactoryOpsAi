using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace FactoryOps.Api.Data.Migrations
{
    /// <inheritdoc />
    public partial class SemiconductorEquipmentGroups : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            // 옛 종류(Cnc, Conveyor)는 반도체 설비 그룹으로 옮길 기준이 없습니다.
            // 행을 몰래 지우거나 임의 그룹으로 바꾸지 않고, 남아 있으면 마이그레이션을 중단합니다.
            // 이 시점의 Equipment 행은 모두 옛 종류이고 Bay 값도 없으므로, 빈 테이블에서만 진행됩니다.
            migrationBuilder.Sql("""
                IF EXISTS (SELECT 1 FROM [Equipment])
                    THROW 50000, N'Equipment has rows with the old types (Cnc, Conveyor). Delete or re-register them as semiconductor groups (Clean, Deposition, Photo, Etch, Metrology) before applying SemiconductorEquipmentGroups. See README.', 1;
                """);

            migrationBuilder.DropCheckConstraint(
                name: "CK_Equipment_Type",
                table: "Equipment");

            migrationBuilder.AddColumn<string>(
                name: "Bay",
                table: "Equipment",
                type: "varchar(20)",
                unicode: false,
                maxLength: 20,
                nullable: false);

            migrationBuilder.AddCheckConstraint(
                name: "CK_Equipment_Type",
                table: "Equipment",
                sql: "[Type] IN ('Clean', 'Deposition', 'Photo', 'Etch', 'Metrology')");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            // 되돌릴 때도 새 그룹 값을 옛 종류로 바꿀 기준이 없으므로 같은 방식으로 중단합니다.
            migrationBuilder.Sql("""
                IF EXISTS (SELECT 1 FROM [Equipment])
                    THROW 50000, N'Equipment has rows with semiconductor groups. Delete them before reverting SemiconductorEquipmentGroups.', 1;
                """);

            migrationBuilder.DropCheckConstraint(
                name: "CK_Equipment_Type",
                table: "Equipment");

            migrationBuilder.DropColumn(
                name: "Bay",
                table: "Equipment");

            migrationBuilder.AddCheckConstraint(
                name: "CK_Equipment_Type",
                table: "Equipment",
                sql: "[Type] IN ('Cnc', 'Conveyor')");
        }
    }
}
