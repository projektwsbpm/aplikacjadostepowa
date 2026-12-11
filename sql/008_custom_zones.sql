-- Keep identifiers and memberships; rename the built-in reception zone.
UPDATE dbo.access_zones SET name=N'Recepcja' WHERE id=1 AND name<>N'Recepcja';
DROP INDEX IF EXISTS UX_single_reception_controller ON dbo.controller_zones;
