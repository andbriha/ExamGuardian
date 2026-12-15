using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class ListeningAndMultipleAnswers : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.AddColumn<bool>("MultipleAnswers", "Questions", nullable: false, defaultValue: false);
        migrationBuilder.AddColumn<string>("AudioHash", "Questions", nullable: true);
        migrationBuilder.CreateTable(
            name: "QuestionAudio",
            columns: table => new {
                QuestionId = table.Column<int>(nullable: false),
                Content = table.Column<byte[]>(nullable: false)
            },
            constraints: table => {
                table.PrimaryKey("PK_QuestionAudio", x => x.QuestionId);
                table.ForeignKey("FK_QuestionAudio_Questions_QuestionId", x => x.QuestionId,
                    "Questions", "Id", onDelete: ReferentialAction.Cascade);
            });
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropTable("QuestionAudio");
        migrationBuilder.DropColumn("AudioHash", "Questions");
        migrationBuilder.DropColumn("MultipleAnswers", "Questions");
    }
}
