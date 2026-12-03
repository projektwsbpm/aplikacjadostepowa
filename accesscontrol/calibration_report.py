"""Read the threshold proposal from the companion's JSON report."""
import json
from pathlib import Path
from .face_score import score_percent

REPORT_FORMAT = 'face-access-calibration-v1'


def load_threshold_proposal(path, expected_model):
    try:
        report = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('Nie można odczytać raportu kalibracji JSON.') from exc
    if not isinstance(report, dict) or report.get('format') != REPORT_FORMAT:
        raise ValueError('Wybierz raport JSON z aplikacji kalibracji twarzy.')
    if report.get('model_identifier') != expected_model:
        raise ValueError('Raport pochodzi z innego modelu SFace.')
    summary = report.get('summary')
    if not isinstance(summary, dict) or summary.get('proposed_threshold') is None:
        raise ValueError('Raport nie zawiera propozycji progu. Potrzeba minimum 20 przyjętych próbek.')
    raw = summary['proposed_threshold']
    if (type(raw) not in (int, float) or not 0 <= raw <= 100
            or type(summary.get('accepted')) is not int or summary['accepted'] < 20):
        raise ValueError('Raport zawiera niepoprawne dane propozycji progu.')
    return raw, round(score_percent(raw / 100), 2)
