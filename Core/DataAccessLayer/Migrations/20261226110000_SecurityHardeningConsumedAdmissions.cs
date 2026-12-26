using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class SecurityHardeningConsumedAdmissions : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.CreateTable(
            name: "ConsumedAdmissions",
            columns: table => new
            {
                AdmissionId = table.Column<string>(type: "character varying(128)", maxLength: 128, nullable: false),
                StudentId = table.Column<Guid>(type: "uuid", nullable: false),
                ExamId = table.Column<int>(type: "integer", nullable: false),
                ConsumedAtUtc = table.Column<DateTime>(type: "timestamp with time zone", nullable: false)
            },
            constraints: table =>
            {
                table.PrimaryKey("PK_ConsumedAdmissions", x => x.AdmissionId);
            });

        migrationBuilder.CreateIndex(
            name: "IX_ConsumedAdmissions_StudentId_ExamId",
            table: "ConsumedAdmissions",
            columns: new[] { "StudentId", "ExamId" });

        migrationBuilder.Sql(
            """
            INSERT INTO "ConsumedAdmissions" ("AdmissionId", "StudentId", "ExamId", "ConsumedAtUtc")
            SELECT DISTINCT ON ("AdmissionId") "AdmissionId", "StudentId", "ExamId", "StartTime"
            FROM "Sessions"
            WHERE "AdmissionId" IS NOT NULL AND length("AdmissionId") > 0
            ORDER BY "AdmissionId", "StartTime" ASC
            ON CONFLICT ("AdmissionId") DO NOTHING;
            """);
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropTable(
            name: "ConsumedAdmissions");
    }
}
