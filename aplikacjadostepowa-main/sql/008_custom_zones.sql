-- Keep identifiers and memberships; rename the built-in reception zone.
UPDATE dbo.access_zones SET name=N'Recepcja' WHERE id=1 AND name<>N'Recepcja';
-- Legacy duplicate assignments are left for explicit administrator resolution.
-- The application disables reception in that case and blocks new duplicates.
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.controller_zones') AND name='UX_single_reception_controller')
   AND (SELECT COUNT(*) FROM dbo.controller_zones WHERE zone_id=1)<=1
    CREATE UNIQUE INDEX UX_single_reception_controller ON dbo.controller_zones(zone_id) WHERE zone_id=1;
