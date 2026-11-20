from sqlalchemy.orm import Session

from app.config import settings
from app.models import UsageLog


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens / 1_000_000 * settings.price_input_per_mtok
        + output_tokens / 1_000_000 * settings.price_output_per_mtok
    )


def log_usage(
    db: Session,
    user_id: int,
    document_id: int | None,
    kind: str,
    input_tokens: int,
    output_tokens: int,
) -> float:
    cost = estimate_cost(input_tokens, output_tokens)
    db.add(
        UsageLog(
            user_id=user_id,
            document_id=document_id,
            kind=kind,
            model=settings.llm_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
        )
    )
    db.commit()
    return cost
