using System;
using Microsoft.EntityFrameworkCore.Migrations;
using Npgsql.EntityFrameworkCore.PostgreSQL.Metadata;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class DeadlockRecoveryAndOverrides : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.AddColumn<bool>(
            name: "AcceptedWithGap",
            table: "Sessions",
            type: "boolean",
            nullable: false,
            defaultValue: false);

        migrationBuilder.CreateTable(
            name: "EnvironmentOverrides",
            columns: table => new
            {
                Id = table.Column<int>(type: "integer", nullable: false)
                    .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityByDefaultColumn),
                ExamId = table.Column<int>(type: "integer", nullable: false),
                StudentId = table.Column<Guid>(type: "uuid", nullable: false),
                GrantedBy = table.Column<Guid>(type: "uuid", nullable: false),
                GrantedAt = table.Column<DateTime>(type: "timestamp with time zone", nullable: false),
                Reason = table.Column<string>(type: "character varying(1000)", maxLength: 1000, nullable: false),
                ControlsJson = table.Column<string>(type: "text", nullable: false),
                RevokedAt = table.Column<DateTime>(type: "timestamp with time zone", nullable: true),
                RevokedBy = table.Column<Guid>(type: "uuid", nullable: true)
            },
            constraints: table =>
            {
                table.PrimaryKey("PK_EnvironmentOverrides", x => x.Id);
                table.ForeignKey(
                    name: "FK_EnvironmentOverrides_Exams_ExamId",
                    column: x => x.ExamId,
                    principalTable: "Exams",
                    principalColumn: "Id",
                    onDelete: ReferentialAction.Cascade);
                table.ForeignKey(
                    name: "FK_EnvironmentOverrides_Users_StudentId",
                    column: x => x.StudentId,
                    principalTable: "Users",
                    principalColumn: "Id",
                    onDelete: ReferentialAction.Restrict);
            });

        migrationBuilder.CreateIndex(
            name: "IX_EnvironmentOverrides_ExamId_StudentId",
            table: "EnvironmentOverrides",
            columns: new[] { "ExamId", "StudentId" });

        migrationBuilder.CreateIndex(
            name: "IX_EnvironmentOverrides_StudentId",
            table: "EnvironmentOverrides",
            column: "StudentId");
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropTable(
            name: "EnvironmentOverrides");

        migrationBuilder.DropColumn(
            name: "AcceptedWithGap",
            table: "Sessions");
    }
}
