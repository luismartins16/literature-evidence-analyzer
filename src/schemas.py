from enum import Enum
from pydantic import BaseModel, ConfigDict, model_validator, Field


class Status(str, Enum):
    TEXT = 'Supported by explicit text'
    TABLE = 'Supported by a reported table'
    INFERRED = 'Inferred from evidence - review required'
    AMBIGUOUS = 'Ambiguous - review required'
    MISSING = 'Not reported'
    NA = 'Not applicable'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Evidence(Strict):
    excerpt: str
    page_index: int
    printed_page: str | None
    section: str


class Claim(Strict):
    field_id: str
    value: str
    status: Status
    evidence: list[Evidence]
    notes: str

    @model_validator(mode='after')
    def coherent(self):
        if self.status in (Status.MISSING, Status.NA) and self.value != self.status.value:
            raise ValueError('Missing/not applicable claims must use the corresponding explicit marker.')
        return self


class Extraction(Strict):
    fields: list[Claim]


class VerifiedClaim(Claim):
    verification: str = 'unchecked'
    warnings: list[str] = Field(default_factory=list)
    human_reviewed: bool = False
    original_value: str | None = None


class Record(Strict):
    fields: list[VerifiedClaim]
    document_warnings: list[str] = Field(default_factory=list)
    usage: list[dict] = Field(default_factory=list)
    provider: str = 'unknown'
    simulated: bool | None = None
    model: str = ''
    config_version: str = ''

    def values(self):
        return {f.field_id: f.value for f in self.fields}

    def concerns(self):
        return [f for f in self.fields if f.warnings or f.status in (Status.INFERRED, Status.AMBIGUOUS)]
