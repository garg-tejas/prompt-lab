import json
from typing import List
from uuid import UUID

from openai import AsyncOpenAI
from sqlalchemy import select

from app.core.crypto import decrypt_secret
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.model import ModelEndpoint
from app.models.user import User
from app.core.url_guard import check_model_url
from app.services.file_parser import clean_text
from app.services.model_service import get_model_endpoint


SYNTHETIC_PROMPT = """Given the following context/document, generate {num_pairs} question-answer pairs that could be used to evaluate a retrieval-augmented generation system.

Context:
{context}

For each pair, the question should require information from the context to answer correctly. Return a JSON array with objects containing:
- "question": the question string
- "context": a relevant excerpt from the context (1-3 sentences)
- "expected_answer": the correct answer

Return ONLY the JSON array, no other text."""


async def generate_qa_pairs(
    db: AsyncSession,
    context: str,
    num_pairs: int,
    model_id: UUID | None,
    user: User,
) -> List[dict]:
    if model_id:
        model = await get_model_endpoint(db, model_id)
        if not model or model.created_by != user.id:
            raise LookupError("Model not found")
    else:
        result = await db.execute(
            select(ModelEndpoint)
            .where(ModelEndpoint.is_judge.is_(True), ModelEndpoint.created_by == user.id)
            .limit(1)
        )
        model = result.scalar_one_or_none()
        if not model:
            raise LookupError("No judge model available. Register one first.")

    prompt = SYNTHETIC_PROMPT.format(context=context, num_pairs=num_pairs)
    await check_model_url(model.base_url)
    async with AsyncOpenAI(
        base_url=model.base_url, api_key=decrypt_secret(model.api_key), timeout=60.0
    ) as client:
        response = await client.chat.completions.create(
            model=model.model_name,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
        )

    content = response.choices[0].message.content or "[]"
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("[")
        end = content.rfind("]")
        if start != -1 and end != -1:
            data = json.loads(content[start : end + 1])
        else:
            raise ValueError("Failed to parse synthetic generation response")

    if not isinstance(data, list):
        raise ValueError("Expected JSON array from model")

    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        question, excerpt = clean_text(item.get("question")), clean_text(item.get("context"))
        if question and excerpt:
            rows.append({
                "question": question,
                "context": excerpt,
                "expected_answer": clean_text(item.get("expected_answer")) or None,
            })
    if not rows:
        raise ValueError("Model returned no usable question-answer pairs")

    return rows
