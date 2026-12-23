"""What has to be set at Stripe for the contracts to be true, kept that way
through the API instead of by hand (CHANGE; design 7.6).

The customer portal: customers see their invoices, change their card and
can cancel there; they can't change the plan (that is an order, on our
page) nor the billing address (countries where Link takes no tax over are
only kept out at the purchase).
"""
from __future__ import annotations


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py), once an hour and after a start:
    is the portal's configuration (STRIPE_PORTAL_CONFIGURATION, else the
    default one) as it must be? Written only when it differs. A key
    without the right to: one ERROR line and the case portal_open.

    TODO (CHANGE): GET /v1/billing_portal/configurations (is_default,
    active), POST …/{id} with features[subscription_update][enabled]=false,
    features[customer_update][allowed_updates] without "address",
    features[subscription_cancel][mode]=at_period_end. Also the case
    price_wrong when a price turns out not to be sellable
    (billing.price_problem) while plans are on sale."""
    return 0
