-- Idempotent import receipts and independently monitored controller heartbeats.
IF OBJECT_ID('dbo.edge_records','U') IS NULL CREATE TABLE dbo.edge_records (
 record_id uniqueidentifier PRIMARY KEY, record_type varchar(16) NOT NULL,
 record_version int NOT NULL, sql_id bigint NOT NULL,
 outcome varchar(16) NULL, reason varchar(80) NULL);
IF OBJECT_ID('dbo.controller_heartbeats','U') IS NULL CREATE TABLE dbo.controller_heartbeats (
 controller_id uniqueidentifier PRIMARY KEY, name nvarchar(200) NOT NULL,
 last_seen_at datetime2(3) NOT NULL, simulated_offline bit NOT NULL DEFAULT 0,
 ip_address varchar(45) NULL,
 alert_active bit NOT NULL DEFAULT 0);
IF COL_LENGTH('dbo.controller_heartbeats','ip_address') IS NULL
 ALTER TABLE dbo.controller_heartbeats ADD ip_address varchar(45) NULL;
