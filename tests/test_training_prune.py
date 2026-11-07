"""_prune_old_versions keeps the newest three versions and never touches the
live adapter.

Up to 1.20.0 it listed ``{manifest_prefix}/`` recursively and took every
``.json`` for a version manifest, including the ``adapter_config.json`` and
tokenizer JSON that ``save_pretrained`` writes inside each adapter folder.
Those have no ``adapter_prefix``, so they were deleted outright: after the
fourth training, the live adapter had lost ``adapter_config.json`` and could
no longer be loaded.
"""

import json

import pytest

pytest.importorskip("temporalio")

from ondemand.worker.training import activities as act  # noqa: E402

BASE = "adapters/gse/empresa-1"
# What save_pretrained (adapter + tokenizer) leaves in each adapter folder.
ADAPTER_FILES = [
    "README.md",
    "adapter_config.json",
    "adapter_model.safetensors",
    "added_tokens.json",
    "merges.txt",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "_SUCCESS",
]


class FakeR2:
    """The four R2 calls the prune makes, over a dict, with a publish clock."""

    def __init__(self):
        self.store = {}
        self.clock = 0

    def put(self, key, body="{}"):
        self.clock += 1
        self.store[key] = (self.clock, body)

    def get_json(self, key):
        return json.loads(self.store[key][1])

    def list_objects(self, prefix):
        return [
            {"key": k, "last_modified": t}
            for k, (t, _) in self.store.items()
            if k.startswith(prefix)
        ]

    def delete_prefix(self, prefix):
        doomed = [k for k in self.store if k.startswith(prefix)]
        for k in doomed:
            del self.store[k]
        return len(doomed)

    def delete(self, key):
        self.store.pop(key, None)

    def under(self, prefix):
        return sorted(k[len(prefix):] for k in self.store if k.startswith(prefix))


class Input:
    manifest_prefix = BASE


def _train_and_publish(r2, workflow_id, adapter_prefix=None):
    """What run_training_job leaves in R2: the pod's files, then both manifests."""
    adapter_prefix = adapter_prefix or f"{BASE}/{workflow_id}"
    for name in ADAPTER_FILES:
        r2.put(f"{adapter_prefix}/{name}", "" if name == "_SUCCESS" else "{}")
    manifest = json.dumps({"adapter_prefix": adapter_prefix, "workflow_id": workflow_id})
    r2.put(f"{BASE}/{workflow_id}.json", manifest)
    r2.put(f"{BASE}/latest.json", manifest)
    act._prune_old_versions(r2, Input())


def test_live_adapter_keeps_every_file_after_many_trainings():
    r2 = FakeR2()
    for n in range(1, 7):
        _train_and_publish(r2, f"wf{n}")

    # Newest three versions survive, each complete.
    for wf in ("wf4", "wf5", "wf6"):
        assert r2.under(f"{BASE}/{wf}/") == sorted(ADAPTER_FILES), wf
        assert f"{BASE}/{wf}.json" in r2.store
    # Older ones are gone, manifest and folder.
    for wf in ("wf1", "wf2", "wf3"):
        assert r2.under(f"{BASE}/{wf}") == [], wf
    assert r2.get_json(f"{BASE}/latest.json")["adapter_prefix"] == f"{BASE}/wf6"


def test_fewer_than_keep_versions_deletes_nothing():
    r2 = FakeR2()
    _train_and_publish(r2, "wf1")
    _train_and_publish(r2, "wf2")
    before = dict(r2.store)
    act._prune_old_versions(r2, Input())
    assert r2.store == before


def test_latest_is_protected_even_when_it_sorts_out_of_the_window():
    r2 = FakeR2()
    for n in range(1, 5):
        _train_and_publish(r2, f"wf{n}")
    # latest rolled back to wf1 (whose files are gone already), then wf2 is
    # pointed at while three newer versions exist: clock skew or a manual
    # rollback. Its files must survive the next prune.
    for name in ADAPTER_FILES:
        r2.put(f"{BASE}/wf2/{name}")
    r2.put(f"{BASE}/wf2.json", json.dumps({"adapter_prefix": f"{BASE}/wf2"}))
    for wf in ("wf3", "wf4", "wf5"):
        r2.put(f"{BASE}/{wf}.json", json.dumps({"adapter_prefix": f"{BASE}/{wf}"}))
    r2.store[f"{BASE}/latest.json"] = (r2.clock + 1, json.dumps({"adapter_prefix": f"{BASE}/wf2"}))
    # wf2.json is older than the three newest manifests.
    r2.store[f"{BASE}/wf2.json"] = (0, r2.store[f"{BASE}/wf2.json"][1])

    act._prune_old_versions(r2, Input())

    assert r2.under(f"{BASE}/wf2/") == sorted(ADAPTER_FILES)


def test_manifest_pointing_at_the_whole_prefix_deletes_nothing_of_it():
    r2 = FakeR2()
    for n in range(1, 4):
        _train_and_publish(r2, f"wf{n}")
    # A malformed old manifest whose adapter_prefix is the company folder.
    r2.store[f"{BASE}/broken.json"] = (0, json.dumps({"adapter_prefix": BASE}))
    before = {k for k in r2.store if k != f"{BASE}/broken.json"}

    act._prune_old_versions(r2, Input())

    assert before <= set(r2.store)


def test_version_manifest_matching():
    assert act._is_version_manifest(f"{BASE}/wf1.json", BASE)
    assert not act._is_version_manifest(f"{BASE}/latest.json", BASE)
    assert not act._is_version_manifest(f"{BASE}/wf1/adapter_config.json", BASE)
    assert not act._is_version_manifest(f"{BASE}/wf1/tokenizer.json", BASE)
    assert not act._is_version_manifest(f"{BASE}/.json", BASE)
    assert not act._is_version_manifest(f"{BASE}/wf1/_SUCCESS", BASE)
    assert not act._is_version_manifest("adapters/gse/other/wf1.json", BASE)
