using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations
{
    /// <inheritdoc />
    public partial class EyewearPolicy : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<bool>(
                name: "CorrectiveGlassesAllowed",
                table: "Sessions",
                type: "boolean",
                nullable: true);

            migrationBuilder.AddColumn<Guid[]>(
                name: "GlassesStudentIds",
                table: "Exams",
                type: "uuid[]",
                nullable: false,
                defaultValue: new Guid[0]);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropColumn(
                name: "CorrectiveGlassesAllowed",
                table: "Sessions");

            migrationBuilder.DropColumn(
                name: "GlassesStudentIds",
                table: "Exams");
        }
    }
}
