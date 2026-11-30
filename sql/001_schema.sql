-- Microsoft SQL Server 2019+. Run inside a transaction in the selected database.
SET XACT_ABORT ON;
IF OBJECT_ID('dbo.roles','U') IS NULL CREATE TABLE dbo.roles (
 id bigint IDENTITY PRIMARY KEY, name nvarchar(100) NOT NULL UNIQUE,
 description nvarchar(500) NULL, is_builtin bit NOT NULL DEFAULT 0,
 created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME());
IF OBJECT_ID('dbo.permissions','U') IS NULL CREATE TABLE dbo.permissions (
 id int IDENTITY PRIMARY KEY, code varchar(80) NOT NULL UNIQUE, description nvarchar(300) NOT NULL);
IF OBJECT_ID('dbo.role_permissions','U') IS NULL CREATE TABLE dbo.role_permissions (
 role_id bigint NOT NULL REFERENCES dbo.roles(id), permission_id int NOT NULL REFERENCES dbo.permissions(id),
 PRIMARY KEY(role_id,permission_id));
IF OBJECT_ID('dbo.permission_conflicts','U') IS NULL CREATE TABLE dbo.permission_conflicts (
 permission_id int NOT NULL REFERENCES dbo.permissions(id), conflicting_permission_id int NOT NULL REFERENCES dbo.permissions(id),
 reason nvarchar(500) NOT NULL, PRIMARY KEY(permission_id,conflicting_permission_id),
 CHECK(permission_id < conflicting_permission_id));
IF OBJECT_ID('dbo.operators','U') IS NULL CREATE TABLE dbo.operators (
 id bigint IDENTITY PRIMARY KEY, login nvarchar(100) NOT NULL UNIQUE, display_name nvarchar(200) NOT NULL,
 role_id bigint NOT NULL REFERENCES dbo.roles(id), is_active bit NOT NULL DEFAULT 1,
 created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), updated_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME());
IF OBJECT_ID('dbo.users','U') IS NULL CREATE TABLE dbo.users (
 id bigint IDENTITY PRIMARY KEY, first_name nvarchar(100) NOT NULL, last_name nvarchar(100) NOT NULL,
 status varchar(16) NOT NULL DEFAULT 'active' CHECK(status IN ('active','blocked','deleted')),
 created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), updated_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), deleted_at datetime2(3) NULL);
IF OBJECT_ID('dbo.user_credentials','U') IS NULL CREATE TABLE dbo.user_credentials (
 user_id bigint PRIMARY KEY REFERENCES dbo.users(id), pin_verifier nvarchar(512) NOT NULL,
 changed_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME());
IF OBJECT_ID('dbo.face_templates','U') IS NULL CREATE TABLE dbo.face_templates (
 id bigint IDENTITY PRIMARY KEY, user_id bigint NOT NULL REFERENCES dbo.users(id),
 model_identifier varchar(160) NOT NULL, embedding varbinary(max) NOT NULL, embedding_format varchar(32) NOT NULL,
 embedding_dimension int NOT NULL CHECK(embedding_dimension>0), created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME());
IF OBJECT_ID('dbo.cameras','U') IS NULL CREATE TABLE dbo.cameras (
 id bigint IDENTITY PRIMARY KEY, name nvarchar(100) NOT NULL, device_identifier nvarchar(256) NOT NULL UNIQUE,
 capture_backend varchar(32) NULL, is_enabled bit NOT NULL DEFAULT 1);
IF OBJECT_ID('dbo.settings_revisions','U') IS NULL CREATE TABLE dbo.settings_revisions (
 id bigint IDENTITY PRIMARY KEY, created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
 operator_id bigint NULL REFERENCES dbo.operators(id), settings_json nvarchar(max) NOT NULL CHECK(ISJSON(settings_json)=1));
IF OBJECT_ID('dbo.system_settings','U') IS NULL CREATE TABLE dbo.system_settings (
 setting_key varchar(100) PRIMARY KEY, value_json nvarchar(max) NOT NULL CHECK(ISJSON(value_json)=1),
 value_type varchar(16) NOT NULL, revision_id bigint NOT NULL REFERENCES dbo.settings_revisions(id),
 updated_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), updated_by bigint NULL REFERENCES dbo.operators(id));
IF OBJECT_ID('dbo.access_attempts','U') IS NULL CREATE TABLE dbo.access_attempts (
 id bigint IDENTITY PRIMARY KEY, started_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), finished_at datetime2(3) NULL,
 user_id bigint NULL REFERENCES dbo.users(id), method varchar(16) NOT NULL CHECK(method IN ('face','face_pin','pin')),
 decision varchar(16) NOT NULL CHECK(decision IN ('pending','granted','denied','retry','error')), reason_code varchar(80) NULL,
 settings_revision_id bigint NOT NULL REFERENCES dbo.settings_revisions(id), CHECK(finished_at>=started_at));
IF OBJECT_ID('dbo.system_events','U') IS NULL CREATE TABLE dbo.system_events (
 id bigint IDENTITY PRIMARY KEY, created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), event_type varchar(80) NOT NULL,
 severity varchar(16) NOT NULL CHECK(severity IN ('info','warning','error')),
 operator_id bigint NULL REFERENCES dbo.operators(id), subject_user_id bigint NULL REFERENCES dbo.users(id),
 camera_id bigint NULL REFERENCES dbo.cameras(id), access_attempt_id bigint NULL REFERENCES dbo.access_attempts(id),
 details_json nvarchar(max) NULL CHECK(details_json IS NULL OR ISJSON(details_json)=1));
IF OBJECT_ID('dbo.notifications','U') IS NULL CREATE TABLE dbo.notifications (
 id bigint IDENTITY PRIMARY KEY, event_id bigint NOT NULL REFERENCES dbo.system_events(id),
 recipient_type varchar(24) NOT NULL CHECK(recipient_type IN ('service','administrator','client','security')),
 channel varchar(32) NOT NULL, status varchar(16) NOT NULL CHECK(status IN ('simulated','pending','sent','failed')),
 created_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(), sent_at datetime2(3) NULL);
IF OBJECT_ID('dbo.camera_observations','U') IS NULL CREATE TABLE dbo.camera_observations (
 id bigint IDENTITY PRIMARY KEY, access_attempt_id bigint NOT NULL REFERENCES dbo.access_attempts(id),
 camera_id bigint NOT NULL REFERENCES dbo.cameras(id), observed_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
 candidate_user_id bigint NULL REFERENCES dbo.users(id), match_score float(53) NULL,
 face_count int NULL CHECK(face_count>=0), result_code varchar(80) NOT NULL);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_access_user_time' AND object_id=OBJECT_ID('dbo.access_attempts'))
 CREATE INDEX IX_access_user_time ON dbo.access_attempts(user_id,started_at);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_events_time' AND object_id=OBJECT_ID('dbo.system_events'))
 CREATE INDEX IX_events_time ON dbo.system_events(created_at);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_events_attempt' AND object_id=OBJECT_ID('dbo.system_events'))
 CREATE INDEX IX_events_attempt ON dbo.system_events(access_attempt_id);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_observations_attempt' AND object_id=OBJECT_ID('dbo.camera_observations'))
 CREATE INDEX IX_observations_attempt ON dbo.camera_observations(access_attempt_id,camera_id);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_notifications_event' AND object_id=OBJECT_ID('dbo.notifications'))
 CREATE INDEX IX_notifications_event ON dbo.notifications(event_id);
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE name='IX_templates_user' AND object_id=OBJECT_ID('dbo.face_templates'))
 CREATE INDEX IX_templates_user ON dbo.face_templates(user_id);
