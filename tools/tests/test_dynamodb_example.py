"""Run the documented DynamoDB example against a loopback DynamoDB Local server."""

import concurrent.futures
import re
import socket
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest


def test_dynamodb_example():
    boto3 = pytest.importorskip("boto3")
    ClientError = pytest.importorskip("botocore.exceptions").ClientError
    Stubber = pytest.importorskip("botocore.stub").Stubber

    try:
        with socket.create_connection(("127.0.0.1", 8472), timeout=1):
            pass
    except ConnectionRefusedError:
        pytest.skip("DynamoDB Local is not running on port 8472")

    details = (
        Path(__file__).resolve().parents[2]
        / "plugins/backend-development/skills/event-store-design/references/details.md"
    )
    text = details.read_text()
    match = re.search(
        r"### Template 4: DynamoDB Event Store\b.*?```python\n(.*?)\n```",
        text,
        re.DOTALL,
    )
    if match is None:
        pytest.fail("Could not find the documented DynamoDB Python block.")

    original_resource, original_client = boto3.resource, boto3.client
    local_options = {
        "endpoint_url": "http://127.0.0.1:8472",
        "region_name": "us-east-1",
        "aws_access_key_id": "localTestKey",
        "aws_secret_access_key": "localTestSecret",
    }

    def resource(service, *positional, **options):
        assert service == "dynamodb"
        return original_resource(service, *positional, **(options | local_options))

    def client(service, *positional, **options):
        assert service == "dynamodb"
        return original_client(service, *positional, **(options | local_options))

    namespace = {}
    with patch("boto3.resource", resource), patch("boto3.client", client):
        exec(compile(match.group(1), str(details), "exec"), namespace)
        example = namespace["DynamoEventStore"]

        class DynamoExampleChecks(unittest.TestCase):
            def setUp(self):
                self.table_name = "example-check-" + uuid.uuid4().hex
                self.db = resource("dynamodb")
                self.table = self.db.create_table(
                    TableName=self.table_name,
                    KeySchema=[
                        {"AttributeName": "PK", "KeyType": "HASH"},
                        {"AttributeName": "SK", "KeyType": "RANGE"},
                    ],
                    AttributeDefinitions=[
                        {"AttributeName": "PK", "AttributeType": "S"},
                        {"AttributeName": "SK", "AttributeType": "S"},
                    ],
                    BillingMode="PAY_PER_REQUEST",
                )
                self.table.wait_until_exists()
                self.store = example(self.table_name)

            def tearDown(self):
                self.table.delete()

            def assert_conflict(self, operation):
                try:
                    operation()
                except Exception as error:
                    self.assertEqual(type(error).__name__, "ConcurrencyError")
                else:
                    self.fail("a stale/future expected version was accepted")

            def test_stale_writer_cannot_replace_an_event(self):
                first = [{"type": "Added", "data": {"writer": "first"}}]
                self.store.append_events("stale", first, expected_version=0)
                self.assert_conflict(
                    lambda: self.store.append_events(
                        "stale",
                        [{"type": "Added", "data": {"writer": "second"}}],
                        expected_version=0,
                    )
                )
                self.assertEqual(self.store.read_stream("stale")[0]["data"], first[0]["data"])

            def test_future_expected_version_does_not_create_a_gap(self):
                self.assert_conflict(
                    lambda: self.store.append_events(
                        "future", [{"type": "Added", "data": {}}], expected_version=7
                    )
                )
                self.assertEqual(self.store.read_stream("future"), [])

            def test_omitted_version_appends_after_the_current_head(self):
                self.store.append_events("auto", [{"type": "Added", "data": {"n": 1}}])
                self.store.append_events("auto", [{"type": "Added", "data": {"n": 2}}])
                self.assertEqual(
                    [event["version"] for event in self.store.read_stream("auto")], [1, 2]
                )

            def test_read_stream_follows_the_real_one_megabyte_query_boundary(self):
                events = [
                    {"type": "Large", "data": {"index": i, "blob": "x" * 150_000}} for i in range(9)
                ]
                self.store.append_events("paged", events, expected_version=0)
                result = self.store.read_stream("paged")
                self.assertEqual([event["version"] for event in result], list(range(1, 10)))
                self.assertEqual([event["data"]["index"] for event in result], list(range(9)))
                self.assertEqual(
                    [event["version"] for event in self.store.read_stream("paged", 3)],
                    list(range(3, 10)),
                )

            def test_two_racing_batches_have_one_winner_and_no_mixed_events(self):
                stores = [example(self.table_name), example(self.table_name)]
                start = threading.Barrier(2)
                read = threading.Barrier(2)
                for store in stores:
                    query = store.table.query

                    def simultaneous_query(query=query, **options):
                        result = query(**options)
                        if options.get("ScanIndexForward") is False and options.get("Limit") == 1:
                            read.wait(timeout=10)
                        return result

                    store.table.query = simultaneous_query

                def append(index):
                    start.wait(timeout=10)
                    try:
                        stores[index].append_events(
                            "racing",
                            [{"type": "Added", "data": {"writer": index}} for _ in range(2)],
                            expected_version=0,
                        )
                        return "success"
                    except Exception as error:
                        if type(error).__name__ == "ConcurrencyError":
                            return "conflict"
                        raise

                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
                    outcomes = list(workers.map(append, range(2)))
                self.assertCountEqual(outcomes, ["success", "conflict"])
                result = self.store.read_stream("racing")
                self.assertEqual([event["version"] for event in result], [1, 2])
                self.assertEqual(len({event["data"]["writer"] for event in result}), 1)

            def test_invalid_item_is_not_reported_as_a_concurrency_conflict(self):
                with self.assertRaises(ClientError) as raised:
                    self.store.append_events(
                        "oversized",
                        [
                            {"type": "Added", "data": {}},
                            {"type": "Large", "data": {"blob": "x" * 450_000}},
                        ],
                        expected_version=0,
                    )
                self.assertNotEqual(type(raised.exception).__name__, "ConcurrencyError")
                self.assertEqual(self.store.read_stream("oversized"), [])

            def test_cancellation_reasons_do_not_hide_other_failures(self):
                if not hasattr(self.store, "client"):
                    self.skipTest("The legacy batch-write template has no transaction client")
                # These are modeled SDK responses, not errors generated by Local.
                cases = [
                    (["ConditionalCheckFailed", "None"], True),
                    (["TransactionConflict", "None"], True),
                    (["ConditionalCheckFailed", "TransactionConflict"], True),
                    (["None", "ValidationError"], False),
                    (["ConditionalCheckFailed", "ValidationError"], False),
                    (["TransactionConflict", "ProvisionedThroughputExceeded"], False),
                    (["ConditionalCheckFailed", "ThrottlingError"], False),
                    (["ConditionalCheckFailed", "UnexpectedReason"], False),
                    (["ConditionalCheckFailed", None], False),
                    (None, False),
                    (["None", "None"], False),
                ]
                for codes, is_conflict in cases:
                    with self.subTest(codes=codes):
                        reasons = (
                            [{"Code": code} if code is not None else {} for code in codes]
                            if codes is not None
                            else None
                        )
                        modeled = {"CancellationReasons": reasons} if reasons is not None else {}
                        with Stubber(self.store.client) as transaction:
                            transaction.add_client_error(
                                "transact_write_items",
                                service_error_code="TransactionCanceledException",
                                service_message="Transaction cancelled",
                                modeled_fields=modeled,
                            )
                            expected = (
                                namespace["ConcurrencyError"]
                                if is_conflict
                                else self.store.client.exceptions.TransactionCanceledException
                            )
                            with self.assertRaises(Exception) as raised:
                                self.store.append_events(
                                    "cancellation",
                                    [{"type": "Added", "data": {}} for _ in range(2)],
                                    expected_version=0,
                                )
                            self.assertIsInstance(raised.exception, expected)
                            original = (
                                raised.exception.__cause__ if is_conflict else raised.exception
                            )
                            self.assertIsInstance(
                                original, self.store.client.exceptions.TransactionCanceledException
                            )
                            self.assertEqual(
                                getattr(original, "response", {}).get("CancellationReasons", []),
                                reasons or [],
                            )
                            transaction.assert_no_pending_responses()

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(DynamoExampleChecks)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        assert result.wasSuccessful()
