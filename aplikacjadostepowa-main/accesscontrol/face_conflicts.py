"""Compare enrollment samples with other users of the same recognition model."""
import hashlib
import unicodedata
import numpy as np
from .face_score import score_percent


class FaceConflict(ValueError):
    def __init__(self, matches):
        super().__init__('Wzorzec twarzy pasuje do innej osoby.')
        self.matches = matches
        self.approval = frozenset((uid, digest) for uid, name, score, digest in matches)


class DuplicatePerson(ValueError):
    """The name and the face match the same existing account."""


def name_key(first, last):
    return tuple(' '.join(unicodedata.normalize('NFC', field).casefold().split())
                 for field in (first, last))


def check_face_conflicts(embedding, templates, threshold, approved=(), *, person_name, rename=False):
    target_name = name_key(*person_name)
    samples = np.atleast_2d(embedding)
    samples = samples / np.linalg.norm(samples, axis=1, keepdims=True)
    matches = []
    for uid, first, last, blob in templates:
        same_name = target_name == name_key(first, last)
        if rename and not same_name:
            continue
        known = np.frombuffer(blob, dtype='<f4')
        if known.size != samples.shape[1]:
            continue
        norm = np.linalg.norm(known)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError('Niepoprawny zapisany wzorzec twarzy.')
        score = score_percent(float(np.max(samples @ (known / norm))))
        if score >= threshold:
            if same_name:
                raise DuplicatePerson(f'Osoba o tym imieniu, nazwisku i pasującej twarzy już istnieje (ID {uid}).')
            matches.append((uid, f'{first} {last}', score, hashlib.sha256(blob).digest()))
    if matches:
        conflict = FaceConflict(sorted(matches, key=lambda item: -item[2]))
        if conflict.approval != frozenset(approved):
            raise conflict
    return list(dict.fromkeys(uid for uid, name, score, digest in matches))
