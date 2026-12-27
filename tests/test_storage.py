import json

from assistant_bot.storage import JSONStore


class TestJSONStore:
    def test_creates_file_on_init_if_missing(self, tmp_path):
        path = tmp_path / "state.json"
        assert not path.exists()
        JSONStore(str(path))
        assert path.exists()
        assert json.loads(path.read_text()) == {}

    def test_get_missing_key_returns_default(self, tmp_path):
        store = JSONStore(str(tmp_path / "state.json"))
        assert store.get("nope") is None
        assert store.get("nope", "fallback") == "fallback"

    def test_set_then_get_roundtrip(self, tmp_path):
        store = JSONStore(str(tmp_path / "state.json"))
        store.set("calendar_sent", ["evt1:24", "evt1:1"])
        assert store.get("calendar_sent") == ["evt1:24", "evt1:1"]

    def test_set_persists_to_disk(self, tmp_path):
        path = tmp_path / "state.json"
        store = JSONStore(str(path))
        store.set("key", {"nested": True})
        on_disk = json.loads(path.read_text())
        assert on_disk == {"key": {"nested": True}}

    def test_separate_instances_share_same_file(self, tmp_path):
        path = str(tmp_path / "state.json")
        writer = JSONStore(path)
        writer.set("shared_key", "shared_value")

        reader = JSONStore(path)  # a second instance pointed at the same file
        assert reader.get("shared_key") == "shared_value"

    def test_all_returns_full_snapshot(self, tmp_path):
        store = JSONStore(str(tmp_path / "state.json"))
        store.set("a", 1)
        store.set("b", 2)
        assert store.all() == {"a": 1, "b": 2}

    def test_existing_file_is_not_wiped_on_reinit(self, tmp_path):
        path = tmp_path / "state.json"
        path.write_text(json.dumps({"preexisting": "data"}))
        store = JSONStore(str(path))
        assert store.get("preexisting") == "data"
