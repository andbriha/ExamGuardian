using DataAccessLayer.Entities;
using Microsoft.EntityFrameworkCore;

namespace DataAccessLayer.Data
{
    public class AppDbContext(DbContextOptions<AppDbContext> options) : DbContext(options)
    {
        public DbSet<AuthSession> AuthSessions => Set<AuthSession>();
        public DbSet<ConsumedAdmission> ConsumedAdmissions => Set<ConsumedAdmission>();
        public DbSet<ExamTimeExtension> ExamTimeExtensions => Set<ExamTimeExtension>();
        public DbSet<AdmissionRequest> AdmissionRequests => Set<AdmissionRequest>();
        public DbSet<RefreshCredential> RefreshCredentials => Set<RefreshCredential>();
        public DbSet<ExaminerGroupGrant> ExaminerGroupGrants => Set<ExaminerGroupGrant>();
        public DbSet<StudentGroup> StudentGroups => Set<StudentGroup>();
        public DbSet<User> Users => Set<User>();
        public DbSet<Exam> Exams => Set<Exam>();
        public DbSet<ExamSession> Sessions => Set<ExamSession>();
        public DbSet<EnvironmentOverride> EnvironmentOverrides => Set<EnvironmentOverride>();
        public DbSet<DataAccessLog> DataAccessLogs => Set<DataAccessLog>();
        public DbSet<ViolationAlert> Violations => Set<ViolationAlert>();
        public DbSet<QuestionAudio> QuestionAudio => Set<QuestionAudio>();
        public DbSet<Question> Questions => Set<Question>();
        public DbSet<QuestionOption> QuestionOptions => Set<QuestionOption>();
        protected override void OnModelCreating(ModelBuilder modelBuilder)
        {
            base.OnModelCreating(modelBuilder);
            modelBuilder.Entity<Exam>().Property(e => e.PolicyVersion).HasDefaultValue(1);
            modelBuilder.Entity<ExamTimeExtension>().HasIndex(x => new { x.ExamId, x.OperationId }).IsUnique();
            modelBuilder.Entity<ExamTimeExtension>().HasOne<Exam>().WithMany().HasForeignKey(x => x.ExamId);
            modelBuilder.Entity<ExamSession>().HasIndex(s => s.ExamId);
            modelBuilder.Entity<QuestionAudio>().HasKey(a => a.QuestionId);
            modelBuilder.Entity<AuthSession>().HasKey(s => s.Id);
            modelBuilder.Entity<AuthSession>().HasOne(s => s.User).WithMany().HasForeignKey(s => s.UserId).OnDelete(DeleteBehavior.Cascade);
            modelBuilder.Entity<AuthSession>().Property(s => s.CredentialStamp).HasMaxLength(64);
            modelBuilder.Entity<AuthSession>().HasIndex(s => s.ExpiresAt);
            modelBuilder.Entity<ConsumedAdmission>(entity =>
            {
                entity.HasKey(a => a.AdmissionId);
                entity.Property(a => a.AdmissionId).HasMaxLength(128);
                entity.HasIndex(a => new { a.StudentId, a.ExamId });
            });
            modelBuilder.Entity<AdmissionRequest>(entity =>
            {
                entity.HasKey(r => r.Id);
                entity.Property(r => r.AuthSessionId).IsRequired().HasMaxLength(64);
                entity.Property(r => r.PromptText).IsRequired().HasMaxLength(256);
                entity.Property(r => r.VerificationCode).IsRequired().HasMaxLength(16);
                entity.Property(r => r.Status).IsRequired().HasMaxLength(32);
                entity.Property(r => r.FailureReason).HasMaxLength(500);
                entity.Property(r => r.StudentNote).HasMaxLength(500);
                entity.Property(r => r.AdmissionId).HasMaxLength(128);
                entity.Property(r => r.ReviewerNotes).HasMaxLength(1000);
                entity.HasIndex(r => new { r.ExamId, r.Status });
                entity.HasIndex(r => new { r.StudentId, r.ExamId });
                entity.HasIndex(r => r.AdmissionId).IsUnique();
                entity.HasOne(r => r.Exam).WithMany().HasForeignKey(r => r.ExamId).OnDelete(DeleteBehavior.Cascade);
                entity.HasOne(r => r.Student).WithMany().HasForeignKey(r => r.StudentId).OnDelete(DeleteBehavior.Cascade);
            });
            modelBuilder.Entity<RefreshCredential>().HasKey(s => s.Hash);
            modelBuilder.Entity<RefreshCredential>().Property(s => s.Hash).HasMaxLength(64);
            modelBuilder.Entity<RefreshCredential>().HasOne(s => s.Session).WithMany().HasForeignKey(s => s.SessionId).OnDelete(DeleteBehavior.Cascade);
            modelBuilder.Entity<ExaminerGroupGrant>().HasKey(g => new {g.ExaminerId, g.Group});
            modelBuilder.Entity<ExaminerGroupGrant>().Property(g => g.Group).HasMaxLength(100);
            modelBuilder.Entity<ExaminerGroupGrant>().HasOne<User>().WithMany().HasForeignKey(g => g.ExaminerId).OnDelete(DeleteBehavior.Cascade);
            modelBuilder.Entity<StudentGroup>().HasKey(g => g.Name);
            modelBuilder.Entity<StudentGroup>().Property(g => g.Name).HasMaxLength(100);
            modelBuilder.Entity<EnvironmentOverride>(entity =>
            {
                entity.HasKey(o => o.Id);
                entity.HasIndex(o => new { o.ExamId, o.StudentId });
                entity.Property(o => o.Reason).IsRequired().HasMaxLength(1000);
                entity.Property(o => o.ControlsJson).IsRequired();
                entity.HasOne(o => o.Exam).WithMany().HasForeignKey(o => o.ExamId).OnDelete(DeleteBehavior.Cascade);
                entity.HasOne(o => o.Student).WithMany().HasForeignKey(o => o.StudentId).OnDelete(DeleteBehavior.Restrict);
            });
            modelBuilder.Entity<DataAccessLog>(entity =>
            {
                entity.HasKey(e => e.Id);
                entity.Property(e => e.ActorRole).IsRequired().HasMaxLength(50);
                entity.Property(e => e.Action).IsRequired().HasMaxLength(64);
                entity.Property(e => e.Resource).HasMaxLength(256);
                entity.Property(e => e.IpAddress).HasMaxLength(64);
                entity.HasIndex(e => e.OccurredAtUtc);
                entity.HasIndex(e => e.SubjectStudentId);
                entity.HasIndex(e => new { e.SubjectStudentId, e.OccurredAtUtc });
            });
            modelBuilder.ApplyConfigurationsFromAssembly(typeof(AppDbContext).Assembly);
        }
    }
}
