"""Role-specific event scopes and presentation on the demonstration station."""

from datetime import datetime, timezone

SERVICE_EVENTS = (
    'camera_online', 'camera_unavailable', 'camera_unverified', 'camera_obscured',
    'camera_checking_image', 'camera_quality_suspected', 'camera_night_mode',
    'camera_scan_obscured', 'service_scan_passed', 'service_scan_failed',
    'service_repair_succeeded', 'service_repair_failed',
    'service_module_disabled', 'service_module_disable_failed',
    'database_offline', 'database_offline_restored', 'sd_unavailable',
    'sd_unavailable_restored', 'sd_full', 'sd_full_restored', 'sd_cleaned',
    'offline_storage_90', 'offline_storage_90_restored', 'sd_write_failed',
    'sd_write_failed_restored', 'emergency_power', 'primary_power_restored',
    'battery_monitoring','battery_critical',
    'controller_offline', 'controller_restored', 'sql_connection_failed', 'service_pin_auth_started', 'service_console_started', 'service_console_exited', 'service_pin_cancelled',
)
SECURITY_ALERTS = ('login_start_spam', 'pin_failure_limit', 'zone_access_alert', 'reception_door_opened', 'reception_security_called', 'service_console_disabled', 'service_pin_limit')
ACCESS_RESULTS = {
    'granted': 'Dopuszczono',
    'conditional': 'Dopuszczono warunkowo',
    'denied': 'Odmówiono',
    'incomplete': 'Nie zakończono',
}


def access_result(attempt):
    decision = attempt['decision']
    if decision == 'granted':
        return 'granted' if attempt['method'] == 'face' else 'conditional'
    if decision == 'denied':
        return 'denied'
    return 'incomplete'


def local_stamp(value):
    if not value:
        return ''
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime('%Y-%m-%d %H:%M:%S')
