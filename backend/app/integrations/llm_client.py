# This file basically handles the integration with the LLM (Large Language Model),
#  including sending messages and processing responses.
#  It provides functions to get the chat model, generate responses, and handle errors.
#  It defines the LLMResult and LLMError classes, and provides utility functions for text extraction and response generation.
#  It also handles logging and error reporting for LLM interactions.

import logging
from dataclasses import dataclass

from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessage
from app.core.config import settings

logger = logging.getLogger("app.llm")

# LLMResult class represents the result of an LLM call, including the generated text,
# the number of input and output tokens, and the model used.
@dataclass # This decorator automatically generates special methods like __init__() and __repr__() for the class.
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    message: AIMessage | None = None
    # True when the answer stopped because it reached the output token limit
    cut_off: bool = False


# LLMError class represents an error that occurs during an LLM call.
class LLMError(Exception):
    pass


# get_chat_model function returns an instance of the ChatOpenAI model configured with settings from the application config.
def get_chat_model(max_tokens: int | None = None) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        # the caller's limit when it gives one, the normal limit otherwise
        max_tokens=max_tokens or settings.llm_max_output_tokens,
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
    )


# extract_text function extracts and concatenates text from a given content structure, which can be a string or a list of text blocks.
def extract_text(content) -> str:
    if isinstance(content, str):
        return content

    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts)


# generate function sends a list of messages to the chat model and returns the result as an LLMResult instance.
# this functions is responsible for sending messages to the chat model and returning the processed result.
# 6. Send messages (and optional tools) to the LLM, return the answer and token counts
def generate(
    messages: list, tools: list | None = None, max_tokens: int | None = None
) -> LLMResult:
    chat_model = get_chat_model(max_tokens)
    if tools:
        chat_model = chat_model.bind_tools(tools)

    try:
        response = chat_model.invoke(messages)
    except Exception as error:
        logger.exception("llm call failed")
        raise LLMError() from error

    usage = response.usage_metadata or {}
    # "length" means the model ran into the output token limit and was stopped
    finish_reason = response.response_metadata.get("finish_reason")
    return LLMResult(
        text=extract_text(response.content),
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        model=settings.openai_model,
        message=response,
        cut_off=finish_reason == "length",
    )