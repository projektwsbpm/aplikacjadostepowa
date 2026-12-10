-- Remove the unused optional status and sound field. No user statuses are changed.
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID('dbo.users') AND name='CK_users_status_non_grata')
BEGIN
    ALTER TABLE dbo.users DROP CONSTRAINT CK_users_status_non_grata;
    ALTER TABLE dbo.users WITH CHECK ADD CONSTRAINT CK_users_status CHECK (status IN ('active','blocked','deleted'));
END;
IF COL_LENGTH('dbo.users','audible') IS NOT NULL
BEGIN
    DECLARE @remove_default nvarchar(max)=N'';
    SELECT @remove_default=N'ALTER TABLE dbo.users DROP CONSTRAINT '+QUOTENAME(d.name)+N';'
    FROM sys.default_constraints d JOIN sys.columns c ON c.object_id=d.parent_object_id AND c.column_id=d.parent_column_id
    WHERE d.parent_object_id=OBJECT_ID('dbo.users') AND c.name='audible';
    IF @remove_default<>N'' EXEC sp_executesql @remove_default;
    EXEC sp_executesql N'ALTER TABLE dbo.users DROP COLUMN audible;';
END;
