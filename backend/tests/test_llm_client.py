import json

import httpx
import pytest
from openai import OpenAI

from app.llm.client import OpenAIClient


@pytest.mark.parametrize("finish_reason", ["stop", "length"])
def test_streaming_vision_request_rejects_incomplete_output(monkeypatch, finish_reason):
    image_url = "data:image/png;base64,iVBORw0KGgo="
    html = '<html><canvas></canvas><script>parent.postMessage("GAME_OVER", "*")</script>'

    def respond(request):
        payload = json.loads(request.content)
        assert payload["messages"][-1]["content"] == [
            {"type": "text", "text": "Draw the uploaded cat"},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
        choices = [
            {"index": 0, "delta": {"content": html}, "finish_reason": None},
            {"index": 0, "delta": {}, "finish_reason": finish_reason},
        ]
        events = ["data: " + json.dumps({"choices": [choice]}) for choice in choices]
        return httpx.Response(200, text="\n\n".join([*events, "data: [DONE]", ""]))

    with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
        monkeypatch.setattr(
            "openai.OpenAI", lambda **kwargs: OpenAI(http_client=http_client, **kwargs)
        )
        client = OpenAIClient(api_key="test", model="test", base_url="https://example.test/v1")
        if finish_reason == "length":
            with pytest.raises(ValueError, match="token limit"):
                client.generate("Implement the game", "Draw the uploaded cat", image_url=image_url)
        else:
            result = client.generate(
                "Implement the game", "Draw the uploaded cat", image_url=image_url
            )
            assert result == html
