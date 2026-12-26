"""The judge's instruction per metric. No imports, so the CLI can list the metrics cheaply."""

JUDGE_PROMPTS = {
    "faithfulness": """Break the answer into atomic claims. For each claim, pass is true only when the context supports it. Do not give a holistic score.

Context:
{context}

Answer:
{answer}

Return JSON with "verdicts" (statement, pass) and "explanation".""",
    "answer_relevance": """List what the question asks for. For each part, pass is true only when the answer addresses it.

Question:
{question}

Answer:
{answer}

Return JSON with "verdicts" (statement, pass) and "explanation".""",
    "context_precision": """Each block below is one retrieved chunk. Return one verdict per block, in order. pass is true only when that chunk helps answer the question.

Question:
{question}

Chunks:
{chunks}

Return JSON with "verdicts" (statement, pass) and "explanation".""",
    "context_recall": """Break the ground-truth answer into facts. For each fact, pass is true only when the context contains it.

Context:
{context}

Question:
{question}

Ground-truth answer:
{expected_answer}

Return JSON with "verdicts" (statement, pass) and "explanation".""",
    "answer_correctness": """Break the ground-truth answer into facts. For each fact, pass is true only when the model answer states it without contradiction.

Question:
{question}

Model answer:
{answer}

Ground-truth answer:
{expected_answer}

Return JSON with "verdicts" (statement, pass) and "explanation".""",
}
