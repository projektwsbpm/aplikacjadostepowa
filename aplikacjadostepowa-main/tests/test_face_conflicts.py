import unittest
import numpy as np
from accesscontrol.face_conflicts import DuplicatePerson, FaceConflict, check_face_conflicts
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.rules import decide_face


class FaceConflictTests(unittest.TestCase):
    def test_approval_only_covers_displayed_templates(self):
        sample = np.array([1, 0], dtype='<f4')
        first = (1, 'Test', 'A', sample.tobytes())
        second = (2, 'Test', 'B', sample.tobytes())
        with self.assertRaises(FaceConflict) as caught:
            check_face_conflicts(sample, [first], 80, person_name=("Other", "Name"))
        approval = caught.exception.approval
        self.assertEqual(check_face_conflicts(sample, [first], 80, approval, person_name=("Other", "Name")), [1])
        with self.assertRaises(FaceConflict):
            check_face_conflicts(sample, [first, second], 80, approval, person_name=("Other", "Name"))
        self.assertEqual(check_face_conflicts(sample[::-1], [first], 80, person_name=("Other", "Name")), [])

    def test_duplicate_name_and_face_cannot_be_approved(self):
        sample = np.array([1, 0], dtype='<f4')
        templates = [(5, 'Anna Maria', 'Żak', sample.tobytes())]
        with self.assertRaises(FaceConflict) as caught:
            check_face_conflicts(sample, templates, 80, person_name=('Anna', 'Kowalska'))
        for rename in (False, True):
            with self.assertRaises(DuplicatePerson):
                check_face_conflicts(sample, templates, 80, caught.exception.approval,
                                     person_name=(' ANNA   MARIA ', 'Z\u0307AK'), rename=rename)
        self.assertEqual(check_face_conflicts(sample[::-1], templates, 80, person_name=('Anna Maria', 'Żak')), [])

    def test_ambiguous_pin_uses_common_candidates(self):
        def observation(uid, alternatives):
            return dict(result='face', user_id=uid, score=90, status='active', alternative_ids=alternatives)
        a, b = observation(1, [2]), observation(2, [1])
        result = decide_face([a, b], DEFAULT_SETTINGS)
        self.assertEqual((result.outcome, result.candidate_ids, result.user_id), ('pending', (1, 2), None))
        self.assertEqual(decide_face([a, observation(3, [])], DEFAULT_SETTINGS).outcome, 'retry')
        self.assertEqual(decide_face([a, dict(result='multiple_faces')], DEFAULT_SETTINGS).outcome, 'retry')
