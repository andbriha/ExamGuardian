using System;
using Microsoft.EntityFrameworkCore.Migrations;
using Npgsql.EntityFrameworkCore.PostgreSQL.Metadata;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class GdprPrivacyControls : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.AddColumn<DateTime>(
            name: "AnonymizedAt",
            table: "Users",
            type: "timestamp with time zone",
            nullable: true);

        migrationBuilder.AddColumn<DateTime>(
            name: "ConsentAcceptedAtUtc",
            table: "Sessions",
            type: "timestamp with time zone",
            nullable: true);

        migrationBuilder.AddColumn<string>(
            name: "ConsentPolicyVersion",
            table: "Sessions",
            type: "character varying(64)",
            maxLength: 64,
            nullable: true);

        migrationBuilder.AddColumn<string>(
            name: "ConsentSummaryJson",
            table: "Sessions",
            type: "text",
            nullable: true);

        migrationBuilder.CreateTable(
            name: "DataAccessLogs",
            columns: table => new
            {
                Id = table.Column<long>(type: "bigint", nullable: false)
                    .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityByDefaultColumn),
                OccurredAtUtc = table.Column<DateTime>(type: "timestamp with time zone", nullable: false),
                ActorUserId = table.Column<Guid>(type: "uuid", nullable: false),
                ActorRole = table.Column<string>(type: "character varying(50)", maxLength: 50, nullable: false),
                SubjectStudentId = table.Column<Guid>(type: "uuid", nullable: true),
                SessionId = table.Column<int>(type: "integer", nullable: true),
                Action = table.Column<string>(type: "character varying(64)", maxLength: 64, nullable: false),
                Resource = table.Column<string>(type: "character varying(256)", maxLength: 256, nullable: true),
                IpAddress = table.Column<string>(type: "character varying(64)", maxLength: 64, nullable: true)
            },
            constraints: table =>
            {
                table.PrimaryKey("PK_DataAccessLogs", x => x.Id);
            });

        migrationBuilder.CreateIndex(
            name: "IX_DataAccessLogs_OccurredAtUtc",
            table: "DataAccessLogs",
            column: "OccurredAtUtc");

        migrationBuilder.CreateIndex(
            name: "IX_DataAccessLogs_SubjectStudentId",
            table: "DataAccessLogs",
            column: "SubjectStudentId");

        migrationBuilder.CreateIndex(
            name: "IX_DataAccessLogs_SubjectStudentId_OccurredAtUtc",
            table: "DataAccessLogs",
            columns: new[] { "SubjectStudentId", "OccurredAtUtc" });
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropTable(
            name: "DataAccessLogs");

        migrationBuilder.DropColumn(
            name: "ConsentAcceptedAtUtc",
            table: "Sessions");

        migrationBuilder.DropColumn(
            name: "ConsentPolicyVersion",
            table: "Sessions");

        migrationBuilder.DropColumn(
            name: "ConsentSummaryJson",
            table: "Sessions");

        migrationBuilder.DropColumn(
            name: "AnonymizedAt",
            table: "Users");
    }
}
