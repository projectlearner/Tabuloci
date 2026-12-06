import json
import time
import urllib.error
import urllib.request
from typing import Any, Iterator, cast
from openai import APITimeoutError, OpenAI, RateLimitError, Stream
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionMessageParam,
)


class LLMClient:
    def __init__(
        self,
        provider: str,
        chat_model: str,
        embed_model: str,
        api_key: str = "",
        base_url: str | None = None,
    ) -> None:
        self.provider = provider
        self.chat_model = chat_model
        self.embed_model = embed_model

        if provider == "ollama":
            resolved_url = base_url or "http://localhost:11434/v1"
            resolved_key = "ollama"
        elif provider == "gemini":
            resolved_url = (
                base_url or "https://generativelanguage.googleapis.com/v1beta/openai/"
            )
            resolved_key = api_key.strip()
        else:
            resolved_url = base_url
            resolved_key = api_key.strip()

        self.base_url = resolved_url or ""
        request_timeout = 90.0 if provider == "ollama" else 25.0
        self.client: OpenAI | None = (
            OpenAI(
                base_url=resolved_url,
                api_key=resolved_key,
                timeout=request_timeout,
                max_retries=0,
            )
            if resolved_key
            else None
        )

    def is_configured(self) -> bool:
        return self.client is not None

    def _ollama_api_base(self) -> str:
        url = self.base_url.rstrip("/")
        if url.endswith("/v1"):
            url = url[:-3]
        return url or "http://localhost:11434"

    def _to_ollama_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, list):
                text_parts: list[str] = []
                images: list[str] = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "text":
                        text_parts.append(str(part.get("text", "")))
                    elif part.get("type") == "image_url":
                        raw_url = str(part.get("image_url", {}).get("url", ""))
                        b64 = raw_url.split(",", 1)[1] if "," in raw_url else raw_url
                        if b64:
                            images.append(b64)
                entry: dict[str, Any] = {
                    "role": msg.get("role", "user"),
                    "content": "\n".join(text_parts),
                }
                if images:
                    entry["images"] = images
                converted.append(entry)
            else:
                converted.append(
                    {"role": msg.get("role", "user"), "content": str(content)}
                )
        return converted

    def _ollama_chat_stream(self, messages: list[dict[str, Any]]) -> Iterator[str]:
        chat_url = f"{self._ollama_api_base()}/api/chat"
        payload: dict[str, Any] = {
            "model": self.chat_model,
            "messages": self._to_ollama_messages(messages),
            "stream": True,
            "options": {"temperature": 0.2, "num_predict": 4096},
        }
        if "qwen3" in self.chat_model.lower():
            payload["think"] = False

        def _open_resp(body: dict[str, Any]) -> Any:
            req = urllib.request.Request(
                chat_url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            return urllib.request.urlopen(req, timeout=90.0)

        t0 = time.time()
        try:
            try:
                resp = _open_resp(payload)
            except urllib.error.HTTPError as e:
                if e.code == 400 and "think" in payload:
                    payload.pop("think", None)
                    resp = _open_resp(payload)
                else:
                    raise

            with resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    data = json.loads(line)
                    token = data.get("message", {}).get("content", "")
                    if token:
                        yield token
                    if data.get("done"):
                        break
            print(f"[本機模型] 生成耗時 {time.time() - t0:.2f} 秒", flush=True)
        except TimeoutError:
            yield "\n[本機模型回應逾時 (超過 90 秒)，建議改用較小模型如 qwen3.5:4b]"
        except Exception as e:
            yield f"\n[本機模型連線錯誤: {e}]"

    def _open_gemini_stream(
        self, messages: list[ChatCompletionMessageParam]
    ) -> Stream[ChatCompletionChunk]:
        if self.client is None:
            raise ValueError("尚未設定連線")
        if self.provider == "gemini":
            return self.client.chat.completions.create(
                model=self.chat_model,
                messages=messages,
                stream=True,
                temperature=0.2,
                max_tokens=8192,
                reasoning_effort="low",
            )
        return self.client.chat.completions.create(
            model=self.chat_model,
            messages=messages,
            stream=True,
            temperature=0.2,
            max_tokens=8192,
        )

    def _complete_gemini_once(
        self, messages: list[ChatCompletionMessageParam], max_tokens: int = 8192
    ) -> ChatCompletion:
        if self.client is None:
            raise ValueError("尚未設定連線")
        if self.provider == "gemini":
            return self.client.chat.completions.create(
                model=self.chat_model,
                messages=messages,
                stream=False,
                temperature=0.2,
                max_tokens=max_tokens,
                reasoning_effort="low",
            )
        return self.client.chat.completions.create(
            model=self.chat_model,
            messages=messages,
            stream=False,
            temperature=0.2,
            max_tokens=max_tokens,
        )

    def get_embeddings(
        self, texts: list[str], batch_size: int = 20, max_retries: int = 4
    ) -> list[list[float]]:
        if not texts:
            return []
        if self.client is None:
            raise ValueError("尚未設定金鑰，無法計算向量。")

        t0 = time.time()
        all_embeddings: list[list[float]] = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            for attempt in range(max_retries):
                try:
                    response = self.client.embeddings.create(
                        model=self.embed_model,
                        input=batch,
                    )
                    all_embeddings.extend(item.embedding for item in response.data)
                    break
                except RateLimitError:
                    if attempt == max_retries - 1:
                        raise
                    time.sleep(2 ** (attempt + 1))

        print(
            f"[向量:{self.embed_model}] {len(texts)} 段耗時 {time.time() - t0:.2f} 秒",
            flush=True,
        )
        return all_embeddings

    def chat_stream(self, messages: list[dict[str, Any]]) -> Iterator[str]:
        if self.client is None:
            yield "\n[尚未設定金鑰，請先至設定填入有效金鑰]"
            return

        if self.provider == "ollama":
            yield from self._ollama_chat_stream(messages)
            return

        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        emitted: list[str] = []
        finish_reason: str | None = None
        last_error: str | None = None

        try:
            stream = self._open_gemini_stream(typed_messages)
            for chunk in stream:
                if chunk.choices:
                    choice = chunk.choices[0]
                    if choice.delta.content:
                        emitted.append(choice.delta.content)
                        yield choice.delta.content
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
        except RateLimitError:
            yield "\n[已達免費額度每分鐘請求上限 (429)，請稍候 20 秒再試]"
            return
        except APITimeoutError:
            yield "\n[請求逾時，請稍後再試]"
            return
        except Exception as e:
            last_error = type(e).__name__

        if finish_reason == "stop":
            return

        if finish_reason == "content_filter":
            yield "\n[回答異常中斷: content_filter]"
            return

        try:
            if emitted:
                retry_messages = typed_messages + cast(
                    list[ChatCompletionMessageParam],
                    [
                        {"role": "assistant", "content": "".join(emitted)},
                        {
                            "role": "user",
                            "content": "請直接從剛才中斷處接續完成剩餘回答，不要重複已輸出的內容。",
                        },
                    ],
                )
            else:
                retry_messages = typed_messages

            fallback = self._complete_gemini_once(retry_messages, max_tokens=8192)
            extra = fallback.choices[0].message.content if fallback.choices else ""
            if extra:
                yield extra
                return
        except RateLimitError:
            yield "\n[已達免費額度每分鐘請求上限 (429)，請稍候 20 秒再試]"
            return
        except Exception as e:
            last_error = type(e).__name__

        yield f"\n[回答異常中斷: {last_error or finish_reason or '連線提前結束'}]"

    def describe_image(
        self, image_data_url: str, prompt: str, max_retries: int = 4
    ) -> str:
        if self.client is None:
            return ""

        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        ]

        if self.provider == "ollama":
            return "".join(self._ollama_chat_stream(messages)).strip()

        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        for attempt in range(max_retries):
            try:
                res = self._complete_gemini_once(typed_messages, max_tokens=1024)
                content = res.choices[0].message.content if res.choices else ""
                return (content or "").strip()
            except RateLimitError:
                if attempt == max_retries - 1:
                    return ""
                time.sleep(2 ** (attempt + 1))
            except Exception:
                return ""

        return ""