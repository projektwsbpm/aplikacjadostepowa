from types import SimpleNamespace
import numpy as np
import pytest

from accesscontrol.cameras import FaceEngine
from accesscontrol.config import DEFAULT_SETTINGS
from accesscontrol.enrollment_scan import EnrollmentScan, smile_classifier
from accesscontrol.face_conflicts import DuplicatePerson, FaceConflict, check_face_conflicts


def vector(angle):
    radians=np.deg2rad(angle)
    return np.array([np.cos(radians),np.sin(radians)],dtype=np.float32)


def collect_sample(scan,stamp,sharpness,angle,smile_width=0):
    scan.add(dict(count=1,model='test',embedding=vector(angle),
                  frame_timestamp=stamp,sharpness=sharpness,smile_width=smile_width))


def test_enrollment_selects_three_neutrals_and_two_smile_moments():
    scan=EnrollmentScan(100)
    collect_sample(scan,100.1,120,0,40)
    collect_sample(scan,100.2,80,10)
    collect_sample(scan,100.4,999,90)
    collect_sample(scan,100.7,100,0)
    collect_sample(scan,101.2,90,-10)
    collect_sample(scan,101.7,130,0)  # Keep the sharper duplicate.
    collect_sample(scan,101.8,120,18)  # Too close in time to the best neutral.
    scan.begin_smile(103)
    collect_sample(scan,103.1,500,0,30)
    collect_sample(scan,103.2,400,24,30)  # Early smile.
    collect_sample(scan,103.4,300,30,35)
    collect_sample(scan,103.9,200,40,50)  # Wider sustained smile.
    collect_sample(scan,104.0,300,32,37)
    collect_sample(scan,104.1,900,90,90)  # Different subject.
    model,vectors=scan.result()
    assert model=='test'
    np.testing.assert_allclose(vectors,[vector(a) for a in (0,-10,10,24,40)])


def test_second_smile_is_not_copied_from_the_early_burst():
    scan=EnrollmentScan(100)
    collect_sample(scan,101,80,0)
    scan.begin_smile(103)
    collect_sample(scan,103.1,90,20,30)
    collect_sample(scan,103.2,80,30,40)
    collect_sample(scan,103.9,100,20,42)
    _,vectors=scan.result()
    np.testing.assert_allclose(vectors,[vector(0),vector(20)])


def test_opencv_smile_classifier_available():
    classifier=smile_classifier()
    assert classifier is not None and not classifier.empty()


def test_recognition_groups_templates_by_distinct_account():
    engine=SimpleNamespace(extract_details=lambda _: (1,np.array([1,0]),[(0,0,100,100)]))
    rows=[dict(user_id=uid,status='active',embedding=np.array(vector,dtype='<f4').tobytes())
          for uid,vector in [(1,[1,0]),(1,[.8,.6]),(2,[.8,.6]),(2,[.6,.8])]]
    observation=FaceEngine.observe(engine,None,1,rows,DEFAULT_SETTINGS)
    assert observation['user_id']==1 and observation['alternative_ids']==[2]
    single=FaceEngine.observe(engine,None,1,rows[:2],DEFAULT_SETTINGS)
    assert single['alternative_ids']==[] and not single['ambiguous']


def test_conflict_checks_smile_samples_against_all_existing_templates():
    vectors=np.array([[1,0],[.6,.8]])
    existing=[(2,'Existing','Person',np.array(v,dtype='<f4').tobytes())
              for v in ([0,1],[.28,.96])]
    with pytest.raises(FaceConflict) as captured:
        check_face_conflicts(vectors,existing,80,person_name=('New','Person'))
    assert len(captured.value.approval)==2
    assert check_face_conflicts(vectors,existing,80,captured.value.approval,person_name=('New','Person'))==[2]
    with pytest.raises(DuplicatePerson):
        check_face_conflicts(vectors,existing,80,captured.value.approval,person_name=('Existing','Person'))
