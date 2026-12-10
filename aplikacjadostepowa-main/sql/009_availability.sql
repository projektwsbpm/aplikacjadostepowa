-- Shared, backward-compatible availability policy; no existing data is removed.
IF OBJECT_ID('dbo.controller_availability','U') IS NULL
BEGIN
    CREATE TABLE dbo.controller_availability (
        controller_key varchar(36) NOT NULL PRIMARY KEY,
        policy_json nvarchar(max) NOT NULL,
        CONSTRAINT CK_controller_availability_json CHECK (ISJSON(policy_json)=1)
    );
END;
