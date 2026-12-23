---
name: paypal-integration
description: Integrate PayPal payment processing with support for express checkout, subscriptions, and refund management. Use when implementing PayPal payments, processing online transactions, or building e-commerce checkout flows.
---

# PayPal Integration

Master PayPal payment integration including Express Checkout, IPN handling, recurring billing, and refund workflows.

## When to Use This Skill

- Integrating PayPal as a payment option
- Implementing express checkout flows
- Setting up recurring billing with PayPal
- Processing refunds and payment disputes
- Handling PayPal webhooks (IPN)
- Supporting international payments
- Implementing PayPal subscriptions

## Core Concepts

### 1. Payment Products

**PayPal Checkout**

- One-time payments
- Express checkout experience
- Guest and PayPal account payments

**PayPal Subscriptions**

- Recurring billing
- Subscription plans
- Automatic renewals

**PayPal Payouts**

- Send money to multiple recipients
- Marketplace and platform payments

### 2. Integration Methods

**Client-Side (JavaScript SDK)**

- Smart Payment Buttons
- Hosted payment flow
- Minimal backend code

**Server-Side (REST API)**

- Full control over payment flow
- Custom checkout UI
- Advanced features

### 3. IPN (Instant Payment Notification)

- Webhook-like payment notifications
- Asynchronous payment updates
- Verification required

## Quick Start

Create and capture the order on your server. The buyer can change anything that the browser sends, so the browser must never set the price.

```javascript
// Frontend - PayPal Smart Buttons
<div id="paypal-button-container"></div>

<script src="https://www.paypal.com/sdk/js?client-id=YOUR_CLIENT_ID&currency=USD"></script>
<script>
  paypal.Buttons({
    createOrder: async function() {
      // Send what the buyer wants, not what it costs
      const response = await fetch('/api/paypal/orders', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({productId: 'YOUR_PRODUCT_ID'})
      });
      const order = await response.json();
      return order.id;
    },
    onApprove: async function(data, actions) {
      const response = await fetch('/api/paypal/capture', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({orderID: data.orderID})
      });
      const result = await response.json();
      // The payment method was declined, so let the buyer pick another one
      if (result.error?.details?.[0]?.issue === 'INSTRUMENT_DECLINED') {
        return actions.restart();
      }
      console.log('Payment ' + result.status);
    }
  }).render('#paypal-button-container');
</script>
```

```python
# Backend - Create the order, then capture and check it
# PayPalClient is in references/details.md
from decimal import Decimal

client = PayPalClient("YOUR_CLIENT_ID", "YOUR_CLIENT_SECRET", mode="sandbox")

def create_paypal_order(product_id):
    """Create a PayPal order with the price from your database."""
    price = get_product_price(product_id)  # Decimal, e.g., Decimal("25.00")
    order = client.create_order(price, currency="USD")
    save_pending_order(order["id"], product_id, price)
    return {"id": order["id"]}

def capture_paypal_order(order_id):
    """Capture a PayPal order and check what was paid."""
    pending = get_pending_order(order_id)
    if pending is None:
        return {"status": "failed", "error": "Unknown order"}

    order = client.capture_order(order_id)
    if order.get("status") != "COMPLETED":
        return {"status": "failed", "error": order}

    capture = order["purchase_units"][0]["payments"]["captures"][0]
    paid = capture["amount"]
    if (
        capture["status"] != "COMPLETED"
        or paid["currency_code"] != "USD"
        or Decimal(paid["value"]) != pending.price
    ):
        return {"status": "failed", "error": "Payment is incomplete or doesn't match the order"}

    # Deliver the product you saved, not one that the browser names
    return {
        "status": "success",
        "transaction_id": capture["id"],
        "product_id": pending.product_id,
        "amount": paid["value"],
    }
```

## Detailed patterns and worked examples

Detailed pattern documentation lives in `references/details.md`. Read that file when the navigation tier above is insufficient.

## Testing

```python
# Use sandbox credentials
SANDBOX_CLIENT_ID = "..."
SANDBOX_SECRET = "..."

# Test accounts
# Create test buyer and seller accounts at developer.paypal.com

def test_payment_flow():
    """Test complete payment flow."""
    client = PayPalClient(SANDBOX_CLIENT_ID, SANDBOX_SECRET, mode='sandbox')

    # Create order
    order = client.create_order(10.00)
    assert 'id' in order

    # Get approval URL
    approval_url = next((link['href'] for link in order['links'] if link['rel'] == 'approve'), None)
    assert approval_url is not None

    # After approval (manual step with test account)
    # Capture order
    # captured = client.capture_order(order['id'])
    # assert captured['status'] == 'COMPLETED'
```
