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
| `charge.refunded.json` | The first payment refunded in full (`refunded` true, `amount_refunded` = `amount`), e.g. a "cooling off period" refund through Link support. The charge carries no `invoice` on this API version, only its `payment_intent` (`pi_QcleoFixture0001`). |
| `charge.refunded.partial.json` | The same charge, refunded in part (500 of 1900): access stays. |
| `charge.dispute.closed.json` | A dispute on that charge closed as `lost`. |
| `charge.dispute.closed.won.json` | The same dispute closed as `won`: access stays. |

All share one subscription (`sub_1QcleoFixture0001`), customer and price
(`price_pro_1`, the Pro price in `conftest.PRICES`); the charge fixtures
reach the subscription through the invoice that `FakeStripe.invoice(...,
payment_intent="pi_QcleoFixture0001")` registers. `livemode` is true
because the test deployment runs on a live-shaped dummy key
(`conftest.STRIPE_KEY`); a sandbox deployment ignores them.

Regenerate or extend them by hand: the tests only rely on the fields named
above, plus `id`, `type`, `livemode` and `data.object`. A fixture whose
name has a third part (`.partial`, `.won`) is one the backend acknowledges
without a change.
