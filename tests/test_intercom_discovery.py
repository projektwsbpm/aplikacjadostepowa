import json
from accesscontrol.intercom_discovery import packet,verified


def test_discovery_accepts_only_matching_key_and_current_nonce():
    nonce='a'*32;message=packet('shared-key','reply',nonce,47861)
    assert verified(message,'shared-key','reply',47861,nonce)==nonce
    assert verified(message,'other-key','reply',47861,nonce) is None
    assert verified(message,'shared-key','reply',47861,'b'*32) is None
    assert verified(message,'shared-key','probe',47861,nonce) is None
    assert verified(message,'shared-key','reply',47862,nonce) is None
    assert b'shared-key' not in message


def test_discovery_ignores_malformed_packets():
    for value in (b'garbage',b'[]',b'null',b'{}',b'\xff'):
        assert verified(value,'key','reply',47861) is None
    data=json.loads(packet('key','reply','a'*32,47861));data['port']=47862
    assert verified(json.dumps(data).encode(),'key','reply',47862) is None
