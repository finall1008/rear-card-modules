import base64
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location("publisher", Path(__file__).with_name("publish-module.py"))
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
REPO = "finall1008/xiaomi-backscreen-ai-token"


class PublishModuleTest(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(Path(__file__).parents[1].joinpath("modules.json").read_text())
        self.original = copy.deepcopy(self.catalog)
        self.target_idx = next(i for i, m in enumerate(self.catalog["modules"]) if m["repository"] == f"https://github.com/{REPO}")
        self.other_idx = next(i for i in range(len(self.catalog["modules"])) if i != self.target_idx)
        target = self.catalog["modules"][self.target_idx]
        self.module = {k: target[k] for k in publisher.FIELDS}
        self.module["id"] = target["id"]
        self.module["versionCode"] += 1
        self.module["version"] = "0.2.4"
        self.tag = "v0.2.4"
        self.filename = "ai-usage-0.2.4.zip"

    def update(self, repository=REPO, tag=None):
        return publisher.update_entry(self.catalog, self.module, repository, tag or self.tag, self.filename)

    def test_update_preserves_other_module_and_shop_fields(self):
        self.assertTrue(self.update())
        changed = self.catalog["modules"][self.target_idx]
        self.assertEqual(changed["version"], "0.2.4")
        self.assertEqual(changed["downloadUrl"], f"https://github.com/{REPO}/releases/download/{self.tag}/{self.filename}")
        for key in ("tags", "previews"):
            self.assertEqual(changed[key], self.original["modules"][self.target_idx][key])
        self.assertEqual(
            [m for i, m in enumerate(self.catalog["modules"]) if i != self.target_idx],
            [m for i, m in enumerate(self.original["modules"]) if i != self.target_idx],
        )

    def test_repeat_and_older_release_do_not_commit(self):
        self.update()
        self.assertFalse(self.update())
        self.module["versionCode"] -= 1
        self.assertFalse(self.update())

    def test_wrong_tag_or_repository_is_rejected(self):
        with self.assertRaises(ValueError):
            self.update(tag="v0.2.3")
        with self.assertRaises(ValueError):
            self.update(repository="finall1008/xiaomi-backscreen-maimai-profile")

    def test_tag_prefix_matches_prefixed_release_tag(self):
        t3 = {
            "id": "dev.example.prefixed",
            "name": "T3 Code 用量",
            "version": "0.1.0",
            "versionCode": 1,
            "apiVersion": 2,
            "description": "从本机 T3 Code 同步各 AI 订阅额度并显示在背屏。",
            "author": "finall1008",
            "capabilities": ["storage", "provider"],
        }
        self.catalog["modules"].append({
            **t3,
            "repository": f"https://github.com/{REPO}",
            "releaseUrl": f"https://github.com/{REPO}/releases/tag/t3code-v0.0.1",
            "downloadUrl": f"https://github.com/{REPO}/releases/download/t3code-v0.0.1/t3code-usage-0.0.1.zip",
            "version": "0.0.1",
            "versionCode": 0,
        })
        with self.assertRaises(ValueError):
            publisher.update_entry(self.catalog, t3, REPO, "v0.1.0", "t3code-usage-0.1.0.zip", tag_prefix="t3code-")
        self.assertTrue(publisher.update_entry(
            self.catalog, t3, REPO, "t3code-v0.1.0", "t3code-usage-0.1.0.zip", tag_prefix="t3code-"
        ))
        changed = self.catalog["modules"][-1]
        self.assertEqual(changed["releaseUrl"], f"https://github.com/{REPO}/releases/tag/t3code-v0.1.0")
        self.assertEqual(
            changed["downloadUrl"],
            f"https://github.com/{REPO}/releases/download/t3code-v0.1.0/t3code-usage-0.1.0.zip",
        )

    def test_version_change_requires_higher_version_code(self):
        self.module["versionCode"] = self.original["modules"][self.target_idx]["versionCode"]
        with self.assertRaises(ValueError):
            self.update()

    def test_concurrent_release_refetches_and_preserves_other_update(self):
        newer = copy.deepcopy(self.original)
        newer["modules"][self.other_idx]["versionCode"] += 1
        newer["modules"][self.other_idx]["version"] = "1.0.5"

        def response(catalog, sha):
            return {"sha": sha, "content": base64.b64encode(json.dumps(catalog).encode()).decode()}

        calls = [response(self.original, "before"), HTTPError(publisher.API, 409, "Conflict", {}, None),
                 response(newer, "after"), {"commit": {"html_url": "https://github.com/example/commit/test"}}]
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / self.filename
            with ZipFile(archive, "w") as package:
                package.writestr("module.json", json.dumps(self.module))
            with patch.object(publisher, "request_json", side_effect=calls) as request:
                publisher.publish(archive, REPO, self.tag, "test-token")
        payload = request.call_args_list[-1].args[3]
        published = json.loads(base64.b64decode(payload["content"]))
        self.assertEqual(payload["sha"], "after")
        self.assertEqual(published["modules"][self.other_idx], newer["modules"][self.other_idx])
        self.assertEqual(published["modules"][self.target_idx]["version"], "0.2.4")


if __name__ == "__main__":
    unittest.main()
