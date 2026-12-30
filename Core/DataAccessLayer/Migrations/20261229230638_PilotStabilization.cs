using System;
using Microsoft.EntityFrameworkCore.Migrations;
using Npgsql.EntityFrameworkCore.PostgreSQL.Metadata;

#nullable disable

namespace DataAccessLayer.Migrations
{
    /// <inheritdoc />
    public partial class PilotStabilization : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string[]>(
                name: "PreviousAdmissionIds",
                table: "Sessions",
                type: "text[]",
                nullable: false,
                defaultValue: new string[0]);

            migrationBuilder.AddColumn<bool>(
                name: "IsDraft",
                table: "Exams",
                type: "boolean",
                nullable: false,
                defaultValue: false);

            migrationBuilder.AddColumn<int>(
                name: "PolicyVersion",
                table: "Exams",
                type: "integer",
                nullable: false,
                defaultValue: 1);

            migrationBuilder.AddColumn<DateTime>(
                name: "ChallengeAtUtc",
                table: "AdmissionRequests",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<int>(
                name: "ExamPolicyVersion",
                table: "AdmissionRequests",
                type: "integer",
                nullable: false,
                defaultValue: 0);

            migrationBuilder.AddColumn<DateTime>(
                name: "LivePhotoViewedAtUtc",
                table: "AdmissionRequests",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "OpenChallenge",
                table: "AdmissionRequests",
                type: "text",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "ReferenceDigest",
                table: "AdmissionRequests",
                type: "text",
                nullable: true);

            migrationBuilder.AddColumn<DateTime>(
                name: "ReferencePhotoViewedAtUtc",
                table: "AdmissionRequests",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "VerificationBasis",
                table: "AdmissionRequests",
                type: "text",
                nullable: true);

            migrationBuilder.CreateTable(
                name: "ExamTimeExtensions",
                columns: table => new
                {
                    Id = table.Column<int>(type: "integer", nullable: false)
                        .Annotation("Npgsql:ValueGenerationStrategy", NpgsqlValueGenerationStrategy.IdentityByDefaultColumn),
                    ExamId = table.Column<int>(type: "integer", nullable: false),
                    OperationId = table.Column<Guid>(type: "uuid", nullable: false),
                    ReviewerId = table.Column<Guid>(type: "uuid", nullable: false),
                    Minutes = table.Column<int>(type: "integer", nullable: false),
                    Reason = table.Column<string>(type: "text", nullable: false),
                    AppliedAtUtc = table.Column<DateTime>(type: "timestamp with time zone", nullable: false),
                    ResultJson = table.Column<string>(type: "text", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_ExamTimeExtensions", x => x.Id);
                    table.ForeignKey(
                        name: "FK_ExamTimeExtensions_Exams_ExamId",
                        column: x => x.ExamId,
                        principalTable: "Exams",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateIndex(
                name: "IX_ExamTimeExtensions_ExamId_OperationId",
                table: "ExamTimeExtensions",
                columns: new[] { "ExamId", "OperationId" },
                unique: true);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "ExamTimeExtensions");

            migrationBuilder.DropColumn(
                name: "PreviousAdmissionIds",
                table: "Sessions");

            migrationBuilder.DropColumn(
                name: "IsDraft",
                table: "Exams");

            migrationBuilder.DropColumn(
                name: "PolicyVersion",
                table: "Exams");

            migrationBuilder.DropColumn(
                name: "ChallengeAtUtc",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "ExamPolicyVersion",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "LivePhotoViewedAtUtc",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "OpenChallenge",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "ReferenceDigest",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "ReferencePhotoViewedAtUtc",
                table: "AdmissionRequests");

            migrationBuilder.DropColumn(
                name: "VerificationBasis",
                table: "AdmissionRequests");
        }
    }
}
