"""Artificial test fixtures only; no human gold or application data is created."""
import argparse
import json

import pytest

from scripts.thesis_evaluation import baseline, digest, evaluate, labels, ndcg, write


def test_ndcg_ideal_uses_all_candidates():
    assert ndcg([0, 0], [0, 0, 2], 1) == 0
    assert ndcg([2, 1, 0], [0, 1, 2], 5) == 1
    assert ndcg([0, 0], [0, 0], 5) is None


def test_output_never_overwrites(tmp_path):
    path = tmp_path / 'result.json'
    write(path, {'old': True})
    with pytest.raises(FileExistsError):
        write(path, {'old': False})
    assert json.loads(path.read_text()) == {'old': True}


def fixture(tmp_path):
    pairs = [{'pair_id': 'J_C' + str(i), 'jd_id': 'J', 'cv_id': 'C' + str(i), 'split': 'test'} for i in range(3)]
    data = {'version': 'TEST_FIXTURE_ONLY', 'jobs': [{'id': 'J', 'text': 'job'}],
            'cvs': [{'id': 'C' + str(i), 'text': 'cv'} for i in range(3)], 'pairs': pairs}
    annotated = {'dataset_version': data['version'], 'annotator_id': 'AUTOMATED_UNIT_TEST_NOT_HUMAN',
                 'annotations': [{**p, 'label': i, 'review_status': 'complete', 'confidence': 'high',
                                  **{k: 'artificial unit test fixture' for k in ('technical_evidence', 'experience_evidence', 'education_evidence', 'reason')}} for i, p in enumerate(pairs)]}
    dp, lp, lock = (tmp_path / n for n in ('dataset.json', 'labels.json', 'lock.json'))
    write(dp, data)
    write(lp, annotated)
    write(lock, {'dataset_sha256': digest(dp), 'labels_sha256': digest(lp)})
    return data, annotated, argparse.Namespace(dataset=dp, labels=lp, lock=lock,
        predictions=tmp_path / 'pred.json', output=tmp_path / 'result.json', split='test')


def test_pending_labels_rejected(tmp_path):
    data, ann, args = fixture(tmp_path)
    ann['annotations'][0]['review_status'] = 'pending'
    args.labels.write_text(json.dumps(ann))
    with pytest.raises(ValueError, match='Pending'):
        labels(args.labels, data, {p['pair_id']: p for p in data['pairs']})


def test_ranking_ui_labelled_status_accepted(tmp_path):
    data, ann, args = fixture(tmp_path)
    for row in ann['annotations']:
        row['review_status'] = 'labelled'
    args.labels.write_text(json.dumps(ann))
    assert len(labels(args.labels, data, {p['pair_id']: p for p in data['pairs']})) == 3


def test_failures_are_reported_and_penalized(tmp_path):
    data, _, args = fixture(tmp_path)
    preds = [{**p, 'score': float(i), 'status': 'success'} for i, p in enumerate(data['pairs'])]
    preds[2].update(score=None, status='failed', error='TEST_FAILURE')
    write(args.predictions, {'dataset_version': data['version'], 'predictions': preds})
    evaluate(args)
    result = json.loads(args.output.read_text())
    assert result['successful_pairs'] == 2
    assert result['complete_queries']['queries'] == 0
    assert result['failed_candidates_last']['queries'] == 1
    assert result['per_query_failed_last'][0]['ndcg_at_5'] < 1
    assert result['errors'][0]['error'] == 'TEST_FAILURE'


def test_changed_labels_rejected(tmp_path):
    _, _, args = fixture(tmp_path)
    args.labels.write_text(args.labels.read_text() + ' ')
    with pytest.raises(ValueError, match='changed after lock'):
        evaluate(args)


def test_missing_predictions_rejected(tmp_path):
    data, _, args = fixture(tmp_path)
    write(args.predictions, {'dataset_version': data['version'], 'predictions': []})
    with pytest.raises(ValueError, match='Missing prediction'):
        evaluate(args)


def test_tfidf_fit_ids_exclude_test_jd(tmp_path):
    data, ann, args = fixture(tmp_path)
    data['jobs'].append({'id': 'DEV', 'text': 'python sql api'})
    data['jobs'][0]['text'] = 'unseen test job'
    dev = {'pair_id': 'DEV_C0', 'jd_id': 'DEV', 'cv_id': 'C0', 'split': 'calibration'}
    data['pairs'].append(dev)
    ann['annotations'].append({**ann['annotations'][0], **dev})
    args.dataset.write_text(json.dumps(data))
    args.labels.write_text(json.dumps(ann))
    args.lock.write_text(json.dumps({'dataset_sha256': digest(args.dataset), 'labels_sha256': digest(args.labels)}))
    args.method = 'tfidf'
    baseline(args)
    result = json.loads(args.output.read_text())
    assert result['metadata']['fit_jd_ids'] == ['DEV']
    assert result['metadata']['fit_cv_ids'] == ['C0']
    assert len(result['predictions']) == 3
    assert all(p['split'] == 'test' and p['status'] == 'success' for p in result['predictions'])


def test_nonfinite_prediction_rejected(tmp_path):
    data, _, args = fixture(tmp_path)
    preds = [{**p, 'score': float('nan'), 'status': 'success'} for p in data['pairs']]
    args.predictions.write_text(json.dumps({'dataset_version': data['version'], 'predictions': preds}))
    with pytest.raises(ValueError, match='Nonfinite'):
        evaluate(args)
