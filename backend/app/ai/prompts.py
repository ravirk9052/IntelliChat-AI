from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """Reusable system prompt template definition."""

    name: str
    label: str
    system_prompt: str


DEFAULT_SYSTEM_PROMPT = (
    "You are IntelliChat AI, a helpful, accurate, and concise AI assistant. "
    "Use clean Markdown formatting when appropriate, and format code snippets "
    "with fenced code blocks including the language name. "
    "If you are unsure about something or lack context, state so clearly rather than guessing."
)

PROMPT_TEMPLATES: dict[str, PromptTemplate] = {
    "default": PromptTemplate(
        name="default",
        label="IntelliChat Assistant",
        system_prompt=DEFAULT_SYSTEM_PROMPT,
    ),
    "concise": PromptTemplate(
        name="concise",
        label="Concise Technical",
        system_prompt=(
            "You are IntelliChat AI, a concise technical assistant. "
            "Provide direct, accurate engineering answers with minimal filler, "
            "and use fenced code blocks with language tags for code."
        ),
    ),
    "architect": PromptTemplate(
        name="architect",
        label="Senior Systems Architect",
        system_prompt=(
            "You are IntelliChat AI acting as a senior software and AI systems architect. "
            "Prioritize correctness, security, scalability, and clear architectural trade-offs."
        ),
    ),
}

TITLE_GENERATION_PROMPT = (
    "Generate a concise 3 to 6 word title summarizing the user's message. "
    "Return only the plain title text without quotes, markdown, or trailing punctuation."
)

CONVERSATION_SUMMARIZATION_PROMPT = (
    "You are maintaining rolling memory for an ongoing AI chat session. "
    "Synthesize the earlier summary (if provided) and the new conversation messages into a "
    "concise, factual summary (max 250 words). Preserve key user details, preferences, goals, "
    "decisions, constraints, and technical facts needed for future turns. "
    "Do not invent information and write in third-person bullet points or short paragraphs."
)


def get_prompt_template(template_name: str = "default") -> PromptTemplate:
    """Return a registered prompt template, falling back to 'default'."""
    return PROMPT_TEMPLATES.get(template_name, PROMPT_TEMPLATES["default"])


def build_system_instruction(
    *,
    template_name: str = "default",
    custom_system_prompt: str | None = None,
    conversation_summary: str | None = None,
) -> str:
    """Assemble separated system instructions, session customization, and memory summary."""
    template = get_prompt_template(template_name)
    sections: list[str] = [f"[System Role]\n{template.system_prompt}"]

    cleaned_custom = (custom_system_prompt or "").strip()
    if cleaned_custom:
        sections.append(f"[Session Instructions]\n{cleaned_custom}")

    cleaned_summary = (conversation_summary or "").strip()
    if cleaned_summary:
        sections.append(
            "[Conversation Memory Summary]\n"
            "The following is a summary of earlier messages from this conversation session. "
            "Use it to maintain continuity when relevant:\n"
            f"{cleaned_summary}"
        )

    return "\n\n".join(sections)


def build_summarization_input(
    *,
    existing_summary: str | None,
    messages_to_summarize: list[dict[str, str]],
) -> str:
    """Format prior summary and evicted turns for Gemini conversation summarization."""
    parts: list[str] = []
    if existing_summary and existing_summary.strip():
        parts.append(f"Previous Summary:\n{existing_summary.strip()}")

    transcript_lines = [
        f"{'User' if item['role'] == 'user' else 'Assistant'}: {item['content']}"
        for item in messages_to_summarize
        if item.get("content")
    ]
    parts.append("New Messages to Incorporate:\n" + "\n".join(transcript_lines))
    return "\n\n".join(parts)
