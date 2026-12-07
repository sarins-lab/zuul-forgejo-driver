"""Unit tests for the Forgejo driver. Run inside a Zuul image:

    docker run --rm -v $PWD/tests:/t --entrypoint python3 \
        zuul-forgejo-scheduler:dev -m unittest discover -s /t -v
"""
import unittest
from unittest import mock

from zuul.exceptions import MergeFailure
from zuul_forgejo import forgejoconnection as fc
from zuul_forgejo import forgejomodel as fm


def pr(sha='a' * 40, state='open'):
    return {'head': {'sha': sha}, 'base': {'ref': 'main'}, 'state': state}


def review(rid, user, state, commit, **kw):
    r = {'id': rid, 'user': {'login': user}, 'state': state,
         'commit_id': commit, 'dismissed': False, 'stale': False}
    r.update(kw)
    return r


class TestApproval(unittest.TestCase):
    head = 'a' * 40

    def approved(self, reviews):
        return fc.ForgejoConnection._isApproved(pr(self.head), reviews)

    def test_no_reviews(self):
        self.assertFalse(self.approved([]))

    def test_one_approval(self):
        self.assertTrue(self.approved(
            [review(1, 'r', 'APPROVED', self.head)]))

    def test_approval_of_old_commit(self):
        self.assertFalse(self.approved(
            [review(1, 'r', 'APPROVED', 'b' * 40)]))

    def test_stale_or_dismissed_approval(self):
        self.assertFalse(self.approved(
            [review(1, 'r', 'APPROVED', self.head, stale=True)]))
        self.assertFalse(self.approved(
            [review(1, 'r', 'APPROVED', self.head, dismissed=True)]))

    def test_rejection_wins_when_later(self):
        self.assertFalse(self.approved([
            review(1, 'r', 'APPROVED', self.head),
            review(2, 'r', 'REQUEST_CHANGES', self.head)]))

    def test_later_approval_replaces_rejection(self):
        self.assertTrue(self.approved([
            review(1, 'r', 'REQUEST_CHANGES', self.head),
            review(2, 'r', 'APPROVED', self.head)]))

    def test_one_rejection_blocks_other_approval(self):
        self.assertFalse(self.approved([
            review(1, 'a', 'APPROVED', self.head),
            review(2, 'b', 'REQUEST_CHANGES', self.head)]))

    def test_plain_comment_review_ignored(self):
        self.assertFalse(self.approved(
            [review(1, 'r', 'COMMENT', self.head)]))


def connector():
    conn = mock.Mock()
    conn.connection_name = 'forgejo'
    conn.getPRUrl.side_effect = lambda p, n: 'http://f/%s/pulls/%s' % (p, n)
    ec = fc.ForgejoEventConnector.__new__(fc.ForgejoEventConnector)
    ec.connection = conn
    return ec


def payload(action, **kw):
    body = {
        'action': action,
        'repository': {'full_name': 'lab/demo'},
        'pull_request': {
            'number': 7, 'title': 't', 'merged': False,
            'head': {'sha': 'a' * 40}, 'base': {'ref': 'main'},
            'labels': [{'name': 'x'}],
            'updated_at': '2026-01-01T00:00:00Z',
            'created_at': '2026-01-01T00:00:00Z'},
    }
    body.update(kw)
    return body


class TestEvents(unittest.TestCase):
    def setUp(self):
        self.ec = connector()

    def handle(self, event_type, body):
        handler = self.ec._eventHandler(event_type)
        return handler(body) if handler else None

    def test_actions(self):
        cases = {'opened': 'opened', 'reopened': 'reopened',
                 'synchronized': 'changed', 'edited': 'changed',
                 'label_updated': 'labeled'}
        for action, expect in cases.items():
            ev = self.handle('pull_request', payload(action))
            self.assertEqual(ev.action, expect, action)
            self.assertEqual(ev.type, 'fj_pull_request')
            self.assertEqual(ev.change_number, 7)
            self.assertEqual(ev.patch_number, 'a' * 40)
            self.assertEqual(ev.ref, 'refs/pull/7/head')
            self.assertEqual(ev.project_name, 'lab/demo')

    def test_closed_and_merged(self):
        self.assertEqual(
            self.handle('pull_request', payload('closed')).action, 'closed')
        body = payload('closed')
        body['pull_request']['merged'] = True
        self.assertEqual(
            self.handle('pull_request', body).action, 'merged')

    def test_review_actions(self):
        for rtype, expect in (('pull_request_review_approved', 'approved'),
                              ('pull_request_review_rejected', 'rejected')):
            ev = self.handle('pull_request_approved', payload(
                'reviewed', review={'type': rtype}))
            self.assertEqual(ev.action, expect)
        self.assertIsNone(self.handle('pull_request_comment', payload(
            'reviewed', review={'type': 'pull_request_review_comment'})))

    def test_unknown_action_ignored(self):
        self.assertIsNone(self.handle('pull_request', payload('assigned')))

    def test_labels(self):
        ev = self.handle('pull_request', payload('label_updated'))
        self.assertEqual(ev.labels, ['x'])

    def test_conversation_comment_routing(self):
        ec = self.ec
        ec.connection.getPR.return_value = {
            'title': 't', 'head': {'sha': 'a' * 40}, 'base': {'ref': 'main'}}
        body = {'action': 'created', 'is_pull': True,
                'repository': {'full_name': 'lab/demo'},
                'issue': {'number': 7, 'pull_request': {}},
                'comment': {'body': 'recheck'}}
        for event_type in ('issue_comment', 'pull_request_comment'):
            ev = self.handle(event_type, body)
            self.assertEqual(ev.action, 'comment')
            self.assertEqual(ev.comment, 'recheck')
            self.assertEqual(ev.type, 'fj_pull_request')

    def test_comment_on_plain_issue_ignored(self):
        body = {'action': 'created', 'is_pull': False,
                'repository': {'full_name': 'lab/demo'},
                'issue': {'number': 7},
                'comment': {'body': 'recheck'}}
        self.assertIsNone(self.handle('issue_comment', body))

    def test_push(self):
        body = {'ref': 'refs/heads/main', 'before': '0' * 40,
                'after': 'b' * 40, 'repository': {'full_name': 'lab/demo'},
                'commits': [{'added': ['a'], 'modified': [], 'removed': []}]}
        ev = self.handle('push', body)
        self.assertEqual(ev.type, 'fj_push')
        self.assertEqual(ev.branch, 'main')
        self.assertEqual(ev.newrev, 'b' * 40)

    def test_unknown_event(self):
        self.assertIsNone(self.ec._eventHandler('repository'))


class FakeResponse:
    def __init__(self, code, body):
        self.status_code = code
        self._body = body
        self.text = str(body)
        self.url = 'http://f/x'

    def json(self):
        return self._body


class TestMerge(unittest.TestCase):
    def client(self, responses):
        c = fc.ForgejoAPIClient('http://f', 'tok', 60, True)
        c._makeSession = lambda: mock.Mock(post=mock.Mock(
            side_effect=responses))
        return c

    def test_refuses_without_sha(self):
        c = self.client([])
        with self.assertRaises(MergeFailure):
            c.merge_pr('lab/demo', 1, 'merge', None)

    def test_sends_tested_commit(self):
        c = self.client([FakeResponse(200, {})])
        c.merge_pr('lab/demo', 1, 'merge', 'a' * 40)
        sess = c.session
        # The session is rebuilt per call with disable_pool, so check
        # the params through a dedicated mock instead.
        post = mock.Mock(return_value=FakeResponse(200, {}))
        c._makeSession = lambda: mock.Mock(post=post)
        c.merge_pr('lab/demo', 1, 'merge', 'a' * 40)
        self.assertEqual(post.call_args.kwargs['json'],
                         {'Do': 'merge', 'head_commit_id': 'a' * 40})
        self.assertTrue(sess)

    def test_retries_while_mergeability_is_computed(self):
        post = mock.Mock(side_effect=[
            FakeResponse(405, {'message': 'Please try again later'}),
            FakeResponse(405, {'message': 'Please try again later'}),
            FakeResponse(200, {})])
        c = fc.ForgejoAPIClient('http://f', 'tok', 60, True)
        c._makeSession = lambda: mock.Mock(post=post)
        with mock.patch.object(fc, 'MERGE_RETRY_DELAY', 0):
            c.merge_pr('lab/demo', 1, 'merge', 'a' * 40)
        self.assertEqual(post.call_count, 3)

    def test_head_moved_is_a_merge_failure(self):
        post = mock.Mock(return_value=FakeResponse(
            409, {'message': 'head out of date'}))
        c = fc.ForgejoAPIClient('http://f', 'tok', 60, True)
        c._makeSession = lambda: mock.Mock(post=post)
        with self.assertRaises(MergeFailure):
            c.merge_pr('lab/demo', 1, 'merge', 'a' * 40)
        self.assertEqual(post.call_count, 1)

    def test_not_allowed_is_a_merge_failure_without_retry(self):
        post = mock.Mock(return_value=FakeResponse(
            405, {'message': 'not allowed to merge'}))
        c = fc.ForgejoAPIClient('http://f', 'tok', 60, True)
        c._makeSession = lambda: mock.Mock(post=post)
        with self.assertRaises(MergeFailure):
            c.merge_pr('lab/demo', 1, 'merge', 'a' * 40)
        self.assertEqual(post.call_count, 1)


class TestFilters(unittest.TestCase):
    def change(self, **kw):
        c = mock.Mock(open=True, is_merged=False, approved=True,
                      labels=['a', 'b'])
        for k, v in kw.items():
            setattr(c, k, v)
        return c

    def test_require(self):
        f = fm.ForgejoRefFilter('forgejo', open=True, approved=True)
        self.assertTrue(f.matches(self.change()))
        self.assertFalse(f.matches(self.change(approved=False)))
        self.assertFalse(f.matches(self.change(open=False)))

    def test_require_labels(self):
        f = fm.ForgejoRefFilter('forgejo', labels=['a'])
        self.assertTrue(f.matches(self.change()))
        f = fm.ForgejoRefFilter('forgejo', labels=['z'])
        self.assertFalse(f.matches(self.change()))

    def test_reject(self):
        f = fm.ForgejoRejectFilter('forgejo', merged=True)
        self.assertTrue(f.matches(self.change()))
        self.assertFalse(f.matches(self.change(is_merged=True)))


if __name__ == '__main__':
    unittest.main()
