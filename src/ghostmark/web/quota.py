"""Daily quota for free cleanings (files and pasted text), kept in signed cookies.

Nothing is stored on the server and nothing identifies the visitor: no IP
address, no account, no database row. The browser carries two small cookies,
both HMAC-signed with ``GHOSTMARK_QUOTA_SECRET`` so they cannot be forged or
edited (they can of course be deleted -- the quota is per browser, by design):

- ``gm_q``  = ``YYYYMMDD.count.tag.signature``: the UTC day, how many free
  cleanings that day, and a short hash of the last counted session id. The
  cookie is set on the successful ``POST /api/clean`` response; re-cleaning or
  reprocessing the *same* session costs no further credit (the app also
  remembers that per session), and downloads are never limited.
- ``gm_p``  = ``payment_id.expiry.signature``: "this browser holds a paid lot",
  issued only after the server checked the lot in its own commerce DB.
  ``payment_id`` is the row number of the payment (not the Stripe session id),
  ``expiry`` the end of its window (GHOSTMARK_LOT_HOURS, default 24 h). The pass
  grants nothing by itself: the number of cleanings left is kept server side
  (commerce DB, per Stripe session) and checked on every cleaning.
  ``/batch/recover?session_id=...`` re-issues it from another browser (see
  ghostmark.web.batch).

The feature is off (limit 0, no secret, or no batch offer to point to) unless
everything it needs is present; the free tool then behaves exactly as before.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Request, Response

log = logging.getLogger("ghostmark.web.quota")

QUOTA_COOKIE = "gm_q"
PASS_COOKIE = "gm_p"
_QUOTA_COOKIE_MAX_AGE = 2 * 24 * 60 * 60  # a day boundary can fall anywhere; the date inside decides
# The pass outlives its lot by this much, so the site can still tell the customer
# "your lot has expired" (the server, not the cookie, decides what is valid).
_PASS_GRACE_SECONDS = 2 * 24 * 60 * 60


@dataclass(frozen=True)
class Decision:
    allowed: bool
    # Cookie to set on the response when the download is allowed and counted.
    new_cookie_value: str | None = None
    # Set when the cleaning is covered by a paid lot's credit (already reserved
    # server side under ``lot_tag``): the route must give it back on failure.
    lot_payment_id: int | None = None
    lot_tag: str | None = None
    lot_reserved: bool = False


class FreeQuota:
    def __init__(
        self,
        *,
        limit: int,
        secret: str,
        checkout_url: str,
        price_cents: int,
        credits: int,
        lot_hours: int,
        secure: bool,
        cookie_path: str = "/",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.limit = limit
        self._key = secret.encode("utf-8")
        self.checkout_url = checkout_url
        self.price_cents = price_cents
        self.credits = credits
        self.lot_hours = lot_hours
        self._secure = secure
        self._path = cookie_path
        self._now = clock

    # -- signing ---------------------------------------------------------------------

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    def _pack(self, payload: str) -> str:
        return f"{payload}.{self._sign(payload)}"

    def _unpack(self, value: str | None) -> str | None:
        if not value or len(value) > 200 or "." not in value:
            return None
        payload, _, sig = value.rpartition(".")
        return payload if hmac.compare_digest(sig, self._sign(payload)) else None

    @staticmethod
    def _tag(session_id: str) -> str:
        return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:8]

    def _today(self) -> str:
        return datetime.fromtimestamp(self._now(), UTC).strftime("%Y%m%d")

    # -- reading the cookies -----------------------------------------------------------

    def read_pass(self, request: Request) -> int | None:
        """Payment row number held by the ``gm_p`` cookie (signature checked), else None."""

        payload = self._unpack(request.cookies.get(PASS_COOKIE))
        if not payload:
            return None
        head, _, expiry = payload.partition(".")
        return int(head) if head.isdigit() and expiry.isdigit() else None

    @staticmethod
    def lot_tag(session_id: str) -> str:
        return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]

    def _read_counter(self, request: Request) -> tuple[int, str]:
        payload = self._unpack(request.cookies.get(QUOTA_COOKIE))
        if payload:
            parts = payload.split(".")
            if len(parts) == 3 and parts[0] == self._today() and parts[1].isdigit():
                return int(parts[1]), parts[2]
        return 0, ""  # absent, forged, or from a previous UTC day

    # -- decisions -----------------------------------------------------------------------

    def check(self, request: Request, session_id: str) -> Decision:
        """Would this download be allowed, and with which counter cookie?"""

        count, last_tag = self._read_counter(request)
        tag = self._tag(session_id)
        if tag == last_tag:
            return Decision(True)  # same session already counted today
        if count < self.limit:
            return Decision(True, self._pack(f"{self._today()}.{count + 1}.{tag}"))
        return Decision(False)

    def would_allow(self, request: Request, session_id: str) -> bool:
        return self.check(request, session_id).allowed

    # -- setting the cookies -------------------------------------------------------------

    def _set(self, response: Response, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, path=self._path, httponly=True, samesite="lax", secure=self._secure
        )

    def commit(self, response: Response, decision: Decision) -> None:
        if decision.new_cookie_value:
            self._set(response, QUOTA_COOKIE, decision.new_cookie_value, _QUOTA_COOKIE_MAX_AGE)

    def grant_pass(self, response: Response, payment_id: int, until: float) -> None:
        max_age = int(until - self._now()) + _PASS_GRACE_SECONDS
        self._set(response, PASS_COOKIE, self._pack(f"{payment_id}.{until:.0f}"), max_age)

    # -- payloads --------------------------------------------------------------------------

    def exhausted_payload(self, lot: dict[str, object] | None = None) -> dict[str, object]:
        """Body of the HTTP 402. Without ``lot``: today's free clean is used. With
        ``lot`` (the browser holds a paid lot that is "exhausted" or "expired"):
        the code says which, and the counts/end time let the page word it."""

        state = lot.get("state") if lot else None
        code = {"exhausted": "lot_exhausted", "expired": "lot_expired"}.get(str(state), "free_quota_used")
        detail = {
            "lot_exhausted": f"Your lot of {self.credits} cleanings is used up.",
            "lot_expired": f"Your lot of {self.credits} cleanings has expired.",
        }.get(code, "Today's free clean has been used. "
              f"The paid lot gives {self.credits} cleanings for {self.lot_hours} hours.")
        payload: dict[str, object] = {
            "code": code,
            "detail": detail,
            "checkout_url": self.checkout_url,
            "price_cents": self.price_cents,
            "currency": "eur",
            "credits": self.credits,
            "lot_hours": self.lot_hours,
        }
        if lot:
            payload["lot"] = {k: lot[k] for k in ("credits_total", "cleanings_left", "valid_until") if k in lot}
        return payload
