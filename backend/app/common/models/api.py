import uuid
from datetime import datetime
from typing import Any, List, Optional, Literal

import jwt
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictInt

from app.common.config import MAX_MESSAGE_CHARS
from app.common.models.conversation import MessageRole, MessageStatus
from app.common.models.token import GrantKind, TokenVersion

class Usage(BaseModel):
    used: int
    remaining: int
    max: int

class Record(BaseModel):
    file: str          # relative path, e.g. "experience/company-a.md"
    type: str          # free-form: "experience", "project", "case", "bio", ...
    title: str         # e.g. "Senior Engineer @ Acme Corp"
    tags: List[str] = []
    dates: Optional[str] = None
    summary: Optional[str] = None  # 1-liner shown in search results before full fetch
    skill_notes: dict[str, str] = {}  # optional {tag: "scope/caveat note"}, e.g.
                            # {"kubernetes": "Deployed existing services; did not design cluster architecture."}

class ChatRequest(BaseModel):
    # The question being asked, and only it: see MAX_MESSAGE_CHARS for why it is
    # short. The history below is not held to it — replies are as long as they
    # need to be — and is trusted only when signed.
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    # Parameterised so the shape is stated rather than implied: after pydantic
    # has parsed the request body these really are dicts, whatever the client sent.
    history: list[dict[str, Any]] = []  # [{"role": "user"/"assistant"/"tool", ...}]
    # The signature the server put on that history when it handed it back
    # (services/chat/history.py). A non-empty history without a valid one is
    # dropped, and the turn starts a new conversation.
    history_signature: str | None = Field(default=None, max_length=128)
    # Echoed back by the server so a client can keep appending to one thread.
    # Unverifiable client input: the server checks it belongs to the bearer's
    # token and silently starts a new conversation if it doesn't.
    conversation_id: uuid.UUID | None = None

class IssueTokenRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    company: str = Field(min_length=1, max_length=255)
    # 60s minimum (anything shorter is basically useless) up to 90 days.
    expires_in_seconds: int = Field(default=60 * 60 * 24 * 7, ge=60, le=60 * 60 * 24 * 90)
    max_queries: int = Field(default=20, ge=1, le=1000)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=255)
    type: Literal["token", "qr"] = "token"
    # V1 mints the ?token= access JWT as before; V2 mints a ?claim= link the
    # hirer exchanges for a refresh/access pair. Defaults to V1 so an existing
    # caller that never heard of versions keeps getting exactly what it got before.
    version: TokenVersion = TokenVersion.V1

class ChatMessageOut(BaseModel):
    id: uuid.UUID
    request_id: str
    role: MessageRole
    content: str | None = None
    content_chars: int | None = None
    truncated: int = 0
    endpoint: str
    status: MessageStatus
    finish_reason: str | None = None
    tool_calls_count: int = 0
    tool_names: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    error: str | None = None
    redacted_at: datetime | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationSummary(BaseModel):
    id: uuid.UUID
    subject: str
    company: str | None = None
    job_title: str | None = None
    message_count: int
    created_at: datetime
    last_message_at: datetime | None = None
    redacted_at: datetime | None = None
    # The opening question, and how the agent last replied — enough to spot a
    # wrong answer from the list without opening every conversation.
    preview: str | None = None
    reply_preview: str | None = None


class ConversationDetail(BaseModel):
    id: uuid.UUID
    subject: str
    company: str | None = None
    job_title: str | None = None
    message_count: int
    created_at: datetime
    last_message_at: datetime | None = None
    redacted_at: datetime | None = None
    messages: list[ChatMessageOut]

class GrantRevoked(BaseModel):
    """What the kill switch reports. `already_revoked` is what makes it
    idempotent rather than a 409: revoking twice is a legitimate thing for an
    operator to do, and the second call says so instead of failing."""
    token_id: uuid.UUID
    already_revoked: bool
    sessions_cut: int

class ConversationRedacted(BaseModel):
    conversation_id: uuid.UUID
    messages_redacted: int

class TokenContext(BaseModel):
    sub: str
    jti: str
    max_queries: int
    used_queries: int
    remaining_queries: int
    # Which token flow the caller arrived on: the long-lived ?token= JWT, or an
    # access token minted from a claim. Carried so handlers and logs can tell
    # the two apart; the chat path deliberately treats them identically.
    version: TokenVersion = TokenVersion.V1
    # v2 only: the refresh-token row the access token was minted from, i.e. which
    # of the hirer's devices this request came from.
    session_id: str | None = None
    # When the grant itself lapses — not the access token, which is far shorter
    # lived and reissued on demand. This is the date after which no amount of
    # refreshing helps, which is the one a client can usefully display.
    expires_at: datetime
    # Issued to someone as a link, or opened by a visitor as a trial — which
    # decides, for instance, how much tool output a turn may resend.
    kind: GrantKind = "link"

class JWT(BaseModel):
    """
    Every token this service mints, v1 and v2 alike.

    v1 tokens carry no `ver`, and that absence is the version signal — the tokens
    already handed out cannot be reissued, so the decoder has to read an unmarked
    token as version 1 forever. `generate` drops None fields for the same reason:
    a v1 token minted today must be claim-for-claim what one minted last month
    was, not the same thing plus a row of nulls.
    """
    sub: str # Freetext: currently used as identifier by the chatbot
    iat: int
    exp: int
    # default_factory so each instance gets its own jti; using
    # `str(uuid.uuid4())` as a bare default fires once at class-definition
    # time and every JWT() would share that same id.
    jti: str = Field(default_factory=lambda: str(uuid.uuid4()))
    max_queries: int | None = 20
    # --- v2 claims (all None on a v1 token) ---
    ver: int | None = None
    typ: Literal["claim", "refresh", "access"] | None = None
    # The grant. In v1 `jti` served as both the token id and the grant id; v2
    # separates them, because a grant now mints many tokens and each needs its
    # own id while still consuming the one shared quota.
    tid: str | None = None
    # The refresh-token row this access token came from. Only set on typ="access".
    sid: str | None = None
    # The grant's kind, on an access token: "link" or "trial". Lets the client
    # word things for a guest — "that's all the questions on this trial" rather
    # than "on this link" — without a second request to ask.
    knd: Literal["link", "trial"] | None = None

    def generate(self, secret_key: str, algorithm: str) -> str:
        return jwt.encode(self.model_dump(exclude_none=True), secret_key, algorithm=algorithm)


class TokenClaims(BaseModel):
    """
    A decoded token's claims, as read rather than as minted.

    Deliberately not `JWT`, which is the minting model and wrong in three ways
    on the way in. Its `max_queries` defaults to 20, so a token carrying no
    quota would parse as one carrying twenty. Its `typ` is a `Literal`, so an
    unrecognised type would become a parse failure where the auth service wants
    to answer "not an access token" — a refusal a client can act on. And its
    `ver` is a lax `int`, which pydantic coerces from `True`.

    Every field is optional because a v1 token carries none of the v2 claims,
    and because what the claims *mean* is the auth service's decision, not this
    model's. It validates the shape and nothing else.
    """

    model_config = ConfigDict(extra="ignore")

    sub: str | None = None
    iat: int | None = None
    exp: int | None = None
    jti: str | None = None
    # --- v2 claims (absent on a v1 token) ---
    # StrictInt, so `ver: true` cannot arrive here as 1: `True` is an `int` in
    # Python and a lax field would coerce it, which would read a boolean as the
    # version of the tokens that predate the claim.
    ver: StrictInt | None = None
    # Not the Literal `JWT` uses: an unknown type has to reach the auth service
    # so it can say which token was expected, rather than failing to parse.
    typ: str | None = None
    tid: str | None = None
    sid: str | None = None

    @property
    def version(self) -> int:
        """No `ver` means v1. The tokens in the wild predate the claim and can
        never grow one, so their silence has to keep meaning version 1."""
        return self.ver if self.ver is not None else 1


class TokenPair(BaseModel):
    """
    Internal result of a claim or a rotation. Not a response model: the refresh
    token leaves the process in a Set-Cookie header, never in a body, so that
    script running on the page cannot read it.
    """
    access_token: str
    refresh_token: str
    # Seconds until access_token expires, so a client can schedule a refresh
    # instead of waiting to be told 401. Clamped to the grant's own expiry.
    expires_in: int
    refresh_expires_in: int


class SessionOut(BaseModel):
    """What /v2/auth/claim and /v2/auth/refresh actually return. Deliberately
    missing the refresh token — see TokenPair."""
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    refresh_expires_in: int


class SessionInfo(BaseModel):
    """
    What GET /session reports: who the session belongs to and what is left of it.

    Exists so the quota is knowable *before* the first question rather than only
    as a side effect of asking one. Reading it spends nothing.
    """
    subject: str
    version: TokenVersion
    usage: Usage
    expires_at: datetime
    session_id: str | None = None


class ClaimRequest(BaseModel):
    claim_token: str = Field(min_length=1, max_length=4096)


class TrialRequest(BaseModel):
    """A solved proof-of-work, as the browser sends it back: base64 of the
    challenge it was given plus the number it found (services/trial/pow.py)."""
    solution: str = Field(min_length=1, max_length=4096)


class RefreshRequest(BaseModel):
    # Optional because the cookie is the normal carrier. A non-browser client
    # (curl, a test, a future mobile app) can still put it in the body.
    refresh_token: str | None = Field(default=None, min_length=1, max_length=4096)

