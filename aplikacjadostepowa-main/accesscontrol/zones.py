"""Built-in zone fallback and shared labels for SQL-defined zones."""
ZONES={1:'Recepcja',2:'Biura',3:'Zaplecze techniczne'}
RECEPTION_ZONE=1


def zone_title(zone,zones=None):
    if zone is None:return 'Nieprzypisana'
    names=ZONES if zones is None else zones
    return f'{zone} — {names.get(zone,"Strefa niestandardowa")}'


def validate_zone_name(name):
    name=' '.join(name.split())
    if not name or len(name)>100:
        raise ValueError('Nazwa strefy musi mieć od 1 do 100 znaków.')
    return name
