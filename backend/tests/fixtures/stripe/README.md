# Stripe event fixtures

Hand-built for the tests in `backend/tests/test_webhook.py`. They are not
captures from a Stripe account: every field was written from the Stripe API
reference (Event, Subscription, Invoice and Checkout Session objects, API
version `2026-11-18.endive`, the version `backend/billing.py` pins), with
made-up ids. No real customer data; the e-mail address is Stripe's own
documentation example.

What they model:

| File | Story |
|---|---|
| `customer.subscription.created.json` | Checkout made the subscription before the first payment went through, so the payload still says `incomplete` (the API says `active` a moment later). |
| `customer.subscription.updated.json` | Cancelled in the customer portal: still `active`, `cancel_at_period_end` true, `cancel_at` = period end. |
| `customer.subscription.deleted.json` | The period ended: `canceled`, with `ended_at`. |
| `invoice.paid.json` | First invoice (`billing_reason` `subscription_create`), subscription id under `parent.subscription_details`, the paid period on the line item. |
| `invoice.payment_failed.json` | A renewal (`subscription_cycle`) whose payment failed (`open`). |
| `checkout.session.completed.json` | A Managed Payments checkout in subscription mode; the tests add our signed `metadata` and `client_reference_id`. |

All share one subscription (`sub_1QcleoFixture0001`), customer and price
(`price_pro_1`, the Pro price in `conftest.PRICES`). `livemode` is true
because the test deployment runs on a live-shaped dummy key
(`conftest.STRIPE_KEY`); a sandbox deployment ignores them.

Regenerate or extend them by hand: the tests only rely on the fields named
above, plus `id`, `type`, `livemode` and `data.object`.
