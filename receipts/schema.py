"""Typed contracts. An answer without receipts does not validate."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Status = Literal["answered", "conflict", "not_in_data_room"]


class Claim(BaseModel):
    statement: str = Field(description="One factual statement the answer relies on.")
    section_id: str = Field(description="The section this comes from, e.g. 02_lpa_key_terms#management-fee.")
    quote: str = Field(description="Exact words copied from that section that support the statement.")
    calc_id: str | None = Field(default=None, description="Id of a calculate/compute_fund_metrics result this statement uses, if any.")


class DDQAnswer(BaseModel):
    status: Status = Field(description="answered, conflict (sources disagree) or not_in_data_room.")
    answer: str = Field(description="Two or three plain sentences for an investment committee.")
    claims: list[Claim] = Field(default_factory=list)
    rationale: str = Field(description="One or two sentences on how the answer was reached.")

    @model_validator(mode="after")
    def receipts_required(self):
        if self.status != "not_in_data_room" and not self.claims:
            raise ValueError("answered or conflict answers must carry at least one claim with a quote")
        if self.status == "conflict" and len({c.section_id.split('#')[0] for c in self.claims}) < 2:
            raise ValueError("a conflict must cite both sides, from at least two documents")
        return self
