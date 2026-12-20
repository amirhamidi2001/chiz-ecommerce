"""
Referral codes and the referrer's reward.

A code is "REF" + the referrer's user id, zero-padded to at least 6 digits
(Profile.referral_code) — deterministic, so nothing is stored or generated.
"""

import logging
import re

from django.contrib.auth import get_user_model
from django.db import transaction

from promotions.services import issue_referral_reward_coupon

logger = logging.getLogger(__name__)

# 6 or more digits: the code is zero-padded to a MINIMUM of 6, so ids above
# 999999 produce longer codes that must still parse.
_CODE_RE = re.compile(r"^REF(\d{6,})$")


def normalize_referral_code(value: str) -> str:
    return (value or "").strip().upper()


def find_referrer(code: str):
    """The active user a referral code belongs to, or None (malformed / unknown)."""
    match = _CODE_RE.match(normalize_referral_code(code))
    if not match:
        return None
    return (
        get_user_model().objects.filter(id=int(match.group(1)), is_active=True).first()
    )


def process_referrer_reward(referral):
    """
    Issue the referrer's reward coupon, at most once per referral.

    Returns the new coupon, or None when nothing was issued — because it was
    already issued, or because no referral reward template is configured (the
    flag then stays False so the reward can still go out once an admin sets the
    template up and this is re-run).

    The row is locked for the check-and-issue, so two overlapping calls cannot
    both see `referrer_reward_issued=False` and each issue a coupon.
    """
    from accounts.models import Referral

    with transaction.atomic():
        locked = Referral.objects.select_for_update().get(pk=referral.pk)
        if locked.referrer_reward_issued:
            return None
        coupon = issue_referral_reward_coupon(locked.referrer)
        if coupon is None:
            return None
        locked.referrer_reward_issued = True
        locked.save(update_fields=["referrer_reward_issued"])
    referral.referrer_reward_issued = True
    return coupon
