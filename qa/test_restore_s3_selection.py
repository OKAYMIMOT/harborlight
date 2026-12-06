from datetime import datetime, timezone
import unittest

from scripts.restore_s3_backup import select_latest_backup


class FakePaginator:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        self.kwargs = kwargs
        return iter(self.pages)


class FakeS3:
    def __init__(self, pages):
        self.paginator = FakePaginator(pages)

    def get_paginator(self, name):
        if name != "list_object_versions":
            raise AssertionError(f"Unexpected paginator: {name}")
        return self.paginator


class RestoreBackupSelectionTests(unittest.TestCase):
    def test_selects_newest_valid_latest_version(self):
        old = datetime(2026, 12, 1, tzinfo=timezone.utc)
        new = datetime(2026, 12, 2, tzinfo=timezone.utc)
        s3 = FakeS3([{
            "Versions": [
                {
                    "Key": "harborlight/database/harborlight-20261201T030000000000Z-aaaaaaaa.enc",
                    "VersionId": "old-version",
                    "IsLatest": True,
                    "LastModified": old,
                },
                {
                    "Key": "harborlight/database/harborlight-20261202T030000000000Z-bbbbbbbb.enc",
                    "VersionId": "new-version",
                    "IsLatest": True,
                    "LastModified": new,
                },
                {
                    "Key": "harborlight/database/harborlight-20261203T030000000000Z-cccccccc.enc",
                    "VersionId": "not-latest",
                    "IsLatest": False,
                    "LastModified": datetime(2026, 12, 3, tzinfo=timezone.utc),
                },
            ]
        }])

        result = select_latest_backup(s3, "test-bucket", "harborlight/database")

        self.assertEqual(
            result,
            (
                "harborlight/database/harborlight-20261202T030000000000Z-bbbbbbbb.enc",
                "new-version",
            ),
        )
        self.assertEqual(
            s3.paginator.kwargs,
            {"Bucket": "test-bucket", "Prefix": "harborlight/database/"},
        )

    def test_ignores_untrusted_object_names(self):
        s3 = FakeS3([{
            "Versions": [
                {
                    "Key": "harborlight/database/$(touch /tmp/pwned).enc",
                    "VersionId": "malicious",
                    "IsLatest": True,
                    "LastModified": datetime(2026, 12, 4, tzinfo=timezone.utc),
                },
                {
                    "Key": "harborlight/database/harborlight-20261203T030000000000Z-dddddddd.enc",
                    "VersionId": "valid",
                    "IsLatest": True,
                    "LastModified": datetime(2026, 12, 3, tzinfo=timezone.utc),
                },
            ]
        }])

        key, version = select_latest_backup(s3, "test-bucket", "harborlight/database")

        self.assertEqual(version, "valid")
        self.assertNotIn("$(", key)

    def test_rejects_missing_or_invalid_version_ids(self):
        s3 = FakeS3([{
            "Versions": [
                {
                    "Key": "harborlight/database/harborlight-20261203T030000000000Z-eeeeeeee.enc",
                    "VersionId": "null",
                    "IsLatest": True,
                    "LastModified": datetime(2026, 12, 3, tzinfo=timezone.utc),
                }
            ]
        }])

        with self.assertRaisesRegex(RuntimeError, "No valid versioned Harborlight backup"):
            select_latest_backup(s3, "test-bucket", "harborlight/database")

    def test_rejects_empty_backup_prefix_contents(self):
        s3 = FakeS3([{"Versions": []}])

        with self.assertRaisesRegex(RuntimeError, "No valid versioned Harborlight backup"):
            select_latest_backup(s3, "test-bucket", "harborlight/database")


if __name__ == "__main__":
    unittest.main()
