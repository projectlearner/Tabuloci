import time
from typing import Any, Iterator, cast
from openai import APITimeoutError, OpenAI, RateLimitError
from openai.types.chat import ChatCompletionMessageParam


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

        self.client: OpenAI | None = (
            OpenAI(
                base_url=resolved_url,
                api_key=resolved_key,
                timeout=25.0,
                max_retries=0,
            )
            if resolved_key
            else None
        )

    def is_configured(self) -> bool:
        return self.client is not None

    def get_embeddings(
        self, texts: list[str], batch_size: int = 20, max_retries: int = 4
    ) -> list[list[float]]:
        if not texts:
            return []
        if self.client is None:
            raise ValueError("尚未設定 API Key，無法計算向量。")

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

        return all_embeddings

    def chat_stream(self, messages: list[dict[str, Any]]) -> Iterator[str]:
        if self.client is None:
            yield "\n[尚未設定 API Key，請先至設定填入有效金鑰]"
            return

        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        emitted: list[str] = []
        finish_reason: str | None = None
        last_error: str | None = None

        try:
            if self.provider == "gemini":
                stream = self.client.chat.completions.create(
                    model=self.chat_model,
                    messages=typed_messages,
                    stream=True,
                    temperature=0.2,
                    max_tokens=8192,
                    reasoning_effort="low",
                )
            else:
                stream = self.client.chat.completions.create(
                    model=self.chat_model,
                    messages=typed_messages,
                    stream=True,
                    temperature=0.2,
                    max_tokens=8192,
                )

            for chunk in stream:
                if chunk.choices:
                    choice = chunk.choices[0]
                    if choice.delta.content:
                        emitted.append(choice.delta.content)
                        yield choice.delta.content
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
        except RateLimitError:
            yield "\n[已達免費 API 每分鐘請求上限 (429)，請稍候 20 秒再試]"
            return
        except APITimeoutError:
            last_error = "請求逾時"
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

            if self.provider == "gemini":
                fallback = self.client.chat.completions.create(
                    model=self.chat_model,
                    messages=retry_messages,
                    stream=False,
                    temperature=0.2,
                    max_tokens=8192,
                    reasoning_effort="low",
                )
            else:
                fallback = self.client.chat.completions.create(
                    model=self.chat_model,
                    messages=retry_messages,
                    stream=False,
                    temperature=0.2,
                    max_tokens=8192,
                )

            extra = fallback.choices[0].message.content if fallback.choices else ""
            if extra:
                yield extra
                return
        except RateLimitError:
            yield "\n[已達免費 API 每分鐘請求上限 (429)，請稍候 20 秒再試]"
            return
        except Exception as e:
            last_error = type(e).__name__

        yield f"\n[回答異常中斷: {last_error or finish_reason or '連線提前結束'}]"

    def describe_image(
            self, image_data_url: str, prompt: str, max_retries: int = 4
        ) -> str:
            if self.client is None:
                return ""

            messages = cast(
                list[ChatCompletionMessageParam],
                [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": image_data_url}},
                        ],
                    }
                ],
            )

            for attempt in range(max_retries):
                try:
                    if self.provider == "gemini":
                        res = self.client.chat.completions.create(
                            model=self.chat_model,
                            messages=messages,
                            stream=False,
                            temperature=0.2,
                            max_tokens=1024,
                            reasoning_effort="low",
                        )
                    else:
                        res = self.client.chat.completions.create(
                            model=self.chat_model,
                            messages=messages,
                            stream=False,
                            temperature=0.2,
                            max_tokens=1024,
                        )
                    content = res.choices[0].message.content if res.choices else ""
                    return (content or "").strip()
                except RateLimitError:
                    if attempt == max_retries - 1:
                        return ""
                    time.sleep(2 ** (attempt + 1))
                except Exception:
                    return ""

            return ""        