-- Historical rows have unknown zone/controller until a new attempt supplies them.
IF COL_LENGTH('dbo.access_attempts','zone_id') IS NULL
 ALTER TABLE dbo.access_attempts ADD zone_id int NULL REFERENCES dbo.access_zones(id);
IF COL_LENGTH('dbo.access_attempts','controller_id') IS NULL
 ALTER TABLE dbo.access_attempts ADD controller_id uniqueidentifier NULL;
IF OBJECT_ID('dbo.security_alert_acknowledgements','U') IS NULL
 CREATE TABLE dbo.security_alert_acknowledgements(
  event_id bigint PRIMARY KEY REFERENCES dbo.system_events(id) ON DELETE CASCADE,
  operator_id bigint NOT NULL REFERENCES dbo.operators(id),
  acknowledged_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME());
