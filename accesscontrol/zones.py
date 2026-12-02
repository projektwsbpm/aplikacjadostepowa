"""Shared test-zone names for access forms."""
ZONES={1:'Wejście główne',2:'Biura',3:'Zaplecze techniczne'}

def zone_title(zone):
    return f'{zone} — {ZONES[zone]}'
