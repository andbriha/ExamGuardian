using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations
{
    /// <inheritdoc />
    public partial class QuestionActivity : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(
                name: "AnswerReceiptsJson",
                table: "Sessions",
                type: "text",
                nullable: true);

            migrationBuilder.AddColumn<bool>(
                name: "RecordQuestionActivity",
                table: "Exams",
                type: "boolean",
                nullable: false,
                defaultValue: false);
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropColumn(
                name: "AnswerReceiptsJson",
                table: "Sessions");

            migrationBuilder.DropColumn(
                name: "RecordQuestionActivity",
                table: "Exams");
        }
    }
}
