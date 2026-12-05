"""Small pinned-TLS protocol; deliberately has no database dependencies."""
import hashlib
import hmac
import http.client
import json
import ssl

PORT = 47863
MAX_BODY = 2_000_000


class TerminalConnection:
    def __init__(self, host, profile):
        self.host, self.profile = host, profile

    def request(self, action, data, token=''):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE  # DER pin is verified BEFORE sending secrets.
        conn = http.client.HTTPSConnection(self.host, self.profile['port'], context=context, timeout=15)
        try:
            conn.connect()
            digest = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(digest, self.profile['certificate_sha256']):
                raise ConnectionError('Certyfikat centrali nie pasuje do paczki manipulatora.')
            body = json.dumps(data).encode()
            if len(body) > MAX_BODY:
                raise ValueError('Za duże żądanie.')
            conn.request('POST', '/v1/' + action, body, {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
            response = conn.getresponse()
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise ConnectionError('Nieprawidłowa odpowiedź centrali.')
            result = json.loads(raw)
            if response.status != 200:
                raise ConnectionError(result.get('error', 'Centrala odrzuciła żądanie.'))
            return result
        finally:
            conn.close()
