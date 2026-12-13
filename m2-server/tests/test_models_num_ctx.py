from m2agent.models import OllamaModel


def test_ollama_num_ctx_option(monkeypatch):
    captured = {}

    class Response:
        status_code = 200

        def json(self):
            return {"message": {"content": "{}"}}

    def fake_post(url, json=None, timeout=None):
        captured.update(json or {})
        return Response()

    import sys, types
    requests = types.ModuleType("requests")
    requests.post = fake_post
    monkeypatch.setitem(sys.modules, "requests", requests)
    model = OllamaModel("http://localhost:11434", "qwen2.5-coder:14b", num_ctx=16384)
    assert model.generate([{"role": "user", "content": "x"}]) == "{}"
    assert captured["options"]["num_ctx"] == 16384
