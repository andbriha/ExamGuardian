using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class IndexReportAttempts : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.CreateIndex(
            name: "IX_Sessions_Archive",
            table: "Sessions",
            columns: new[] { "ExamId", "StudentId", "StartTime", "Id" },
            descending: new[] { false, false, true, true });
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropIndex(name: "IX_Sessions_Archive", table: "Sessions");
    }
}
