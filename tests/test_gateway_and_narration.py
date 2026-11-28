"""写稿网关钥匙，以及 CosyVoice 缺失时降到 edge。"""
import json
import logging
from pathlib import Path

import autopost
from src.jobs import Job


def test_copywriter_key_reads_api_key_env(monkeypatch):
    monkeypatch.setenv("MAGPIE_KEY", "gateway-secret")
    monkeypatch.setenv("ZHIPU_API_KEY", "zhipu-secret")
    cw = {"base_url": "http://127.0.0.1:3425/v1/chat/completions",
          "api_key_env": "MAGPIE_KEY", "model": "zcode/GLM-5.3"}
    assert autopost.copywriter_api_key(cw) == "gateway-secret"


def test_copywriter_key_ignores_placeholder_and_falls_back(monkeypatch):
    monkeypatch.setenv("MAGPIE_KEY", "your_zhipu_key_here")
    cw = {"base_url": "http://127.0.0.1:3425/v1/chat/completions",
          "api_key_env": "MAGPIE_KEY"}
    assert autopost.copywriter_api_key(cw) == autopost._GATEWAY_FALLBACK_KEY


def test_copywriter_key_direct_zhipu_without_gateway(monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "zhipu-secret")
    assert autopost.copywriter_api_key({"model": "glm-4-flash"}) == "zhipu-secret"


def test_stage_script_passes_gateway_key(tmp_path, monkeypatch):
    seen = {}

    def fake_generate(api_key, topic, **kw):
        seen["key"] = api_key
        seen["base_url"] = kw.get("base_url")
        return {"title": "为什么只打了7天", "tags": ["二战"],
                "sections": [{"text": "甲" * 80, "image_query": "Kursk",
                              "stickers": [], "quote": None, "point": "p"}]}

    monkeypatch.setattr(autopost.script_mod, "generate", fake_generate)
    monkeypatch.setenv("MAGPIE_KEY", "from-env")
    job = Job.create(tmp_path, "网关写稿")
    cfg = {"video": {"sections_min": 1, "sections_max": 2,
                     "chars_per_section": [80, 130]},
           "copywriter": {"model": "zcode/GLM-5.3", "temperature": 0.7,
                          "base_url": "http://127.0.0.1:3425/v1/chat/completions",
                          "api_key_env": "MAGPIE_KEY"}}
    autopost.stage_script(job, "网关写稿", cfg, logging.getLogger("gw"))
    assert seen["key"] == "from-env"
    assert seen["base_url"].startswith("http://127.0.0.1:3425")


def test_cosy_failure_falls_back_to_edge(tmp_path, monkeypatch):
    job = Job.create(tmp_path, "配音降级")
    doc = {"title": "t", "tags": ["a"], "sections": [
        {"text": "旁白一。", "image_query": "x", "stickers": [], "quote": None},
        {"text": "旁白二。", "image_query": "y", "stickers": [], "quote": None},
    ]}
    Path(job.path("script.json")).write_text(
        json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def boom(*a, **k):
        raise RuntimeError("cosyvoice env missing")

    def synth(text, out_path, *a, **k):
        Path(out_path).write_bytes(b"mp3-bytes")
        return out_path

    monkeypatch.setattr(autopost.narrator, "_synth_cosy_batch", boom)
    monkeypatch.setattr(autopost.narrator, "synth_section", synth)
    monkeypatch.setattr(autopost.narrator, "audio_duration", lambda p: 1.5)
    cfg = {"narrator": {"backend": "edge", "voice": "v", "voices": ["v"],
                        "rate": "+0%",
                        "cosy": {"enable": True, "preset": "jimu_default"}}}
    voices = autopost.stage_narration(job, cfg, logging.getLogger("tts"))
    assert [Path(v["path"]).suffix for v in voices] == [".mp3", ".mp3"]
    assert job.stage("narration")["status"] == "done"
    assert all(Path(v["path"]).stat().st_size > 0 for v in voices)
