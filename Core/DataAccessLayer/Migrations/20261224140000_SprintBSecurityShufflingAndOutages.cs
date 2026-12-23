using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace DataAccessLayer.Migrations;

public partial class SprintBSecurityShufflingAndOutages : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.AddColumn<bool>(
            name: "ShuffleQuestions",
            table: "Exams",
            type: "boolean",
            nullable: false,
            defaultValue: false);

        migrationBuilder.AddColumn<bool>(
            name: "ShuffleOptions",
            table: "Exams",
            type: "boolean",
            nullable: false,
            defaultValue: false);

        migrationBuilder.AddColumn<int>(
            name: "MeasuredOutageSeconds",
            table: "Sessions",
            type: "integer",
            nullable: false,
            defaultValue: 0);

        migrationBuilder.AddColumn<DateTime>(
            name: "LastOutageStartedAt",
            table: "Sessions",
            type: "timestamp with time zone",
            nullable: true);

        migrationBuilder.AddColumn<int>(
            name: "LastOutageSeconds",
            table: "Sessions",
            type: "integer",
            nullable: false,
            defaultValue: 0);
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropColumn(
            name: "ShuffleQuestions",
            table: "Exams");

        migrationBuilder.DropColumn(
            name: "ShuffleOptions",
            table: "Exams");

        migrationBuilder.DropColumn(
            name: "MeasuredOutageSeconds",
            table: "Sessions");

        migrationBuilder.DropColumn(
            name: "LastOutageStartedAt",
            table: "Sessions");

        migrationBuilder.DropColumn(
            name: "LastOutageSeconds",
            table: "Sessions");
    }
}
