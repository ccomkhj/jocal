"""Offline inventory, including old paths and shared Hugging Face blobs."""

from harness import JocalTest


class Models(JocalTest):
    def test_empty_inventory_creates_no_config(self):
        result = self.jocal("models")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Total: 0.000 GiB", result.stdout)
        self.assertFalse(self.config.exists())

    def test_fetch_inherits_root(self):
        self.write_conf('MODELS_ROOT="$HOME/my weights"')
        result = self.jocal("fetch")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / "my weights/mlx/Qwen3.5-4B-MLX-4bit/REVISION").exists())

    def test_custom_root_and_explicit_override(self):
        self.write_conf('MODELS_ROOT="$HOME/my weights"\nMODELS_DIR=~/legacy')
        for folder in ("legacy/qwen", "my weights/mlx/ignored", "my weights/mlx-vlm/ajax"):
            path = self.home / folder
            path.mkdir(parents=True)
            (path / "model.safetensors").write_bytes(b"x")
        (path / "REVISION").write_text("org/ajax@abcdef:*.json")
        out = self.jocal("models").stdout
        self.assertIn("qwen", out)
        self.assertIn("unknown", out)
        self.assertIn("abcdef", out)
        self.assertNotIn("ignored", out)

    def test_compatibility_links_and_shared_blobs_count_once(self):
        root = self.home / "models"
        gguf = root / "gguf/four"
        gguf.mkdir(parents=True)
        weight = gguf / "model.gguf"
        weight.write_bytes(b"x" * 2**20)
        (gguf.parent / weight.name).symlink_to(weight)
        hub = root / "huggingface/hub"
        blob = hub / "blobs/one"
        blob.parent.mkdir(parents=True)
        blob.write_bytes(b"x" * 2**20)
        for rev in ("abc", "def"):
            snap = hub / "models--org--voice/snapshots" / rev
            snap.mkdir(parents=True)
            (snap / "weights").symlink_to(blob)
        alias = self.home / "cache"
        alias.symlink_to(hub)
        out = self.jocal("models", HF_HUB_CACHE=str(alias)).stdout
        self.assertIn("org/voice", out)
        self.assertIn("four", out)
        self.assertIn("Total: 0.002 GiB", out)
