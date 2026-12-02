-- Test access zones. Seed legacy users into zone 1 only once, on migration.
IF OBJECT_ID('dbo.access_zones','U') IS NULL BEGIN
 CREATE TABLE dbo.access_zones(id int PRIMARY KEY,name nvarchar(100) NOT NULL);
 INSERT dbo.access_zones VALUES (1,N'Wejście główne'),(2,N'Biura'),(3,N'Zaplecze techniczne');
END;
IF OBJECT_ID('dbo.user_zones','U') IS NULL BEGIN
 CREATE TABLE dbo.user_zones(user_id bigint NOT NULL REFERENCES dbo.users(id),zone_id int NOT NULL REFERENCES dbo.access_zones(id),PRIMARY KEY(user_id,zone_id));
 INSERT dbo.user_zones SELECT id,1 FROM dbo.users WHERE status<>'deleted';
END;
IF OBJECT_ID('dbo.controller_zones','U') IS NULL
 CREATE TABLE dbo.controller_zones(controller_id uniqueidentifier PRIMARY KEY,zone_id int NOT NULL REFERENCES dbo.access_zones(id));
