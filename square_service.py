
# Shared Square helpers (each Square task adds its own function here)
from flask import current_app
from square import Square
from square.environment import SquareEnvironment
from uuid import uuid4
from square.core.api_error import ApiError
from models import OrderItemModifier


# Create a Square sandbox client using the access token in app.py
def get_square_client():
    return Square(
        token=current_app.config['SQUARE_ACCESS_TOKEN'],
        environment=SquareEnvironment.SANDBOX,
    )

def fetch_catalog():
    # Reuse the configured Square client to request only items and categories.
    client = get_square_client()
    catalog = client.catalog.list(types="ITEM,CATEGORY,IMAGE")
    categories = []
    items = []

    # Web address of each Square image, found by its image ID
    image_urls = {}

    # The Square SDK follows the next-page cursor as this loop reads entries.
    for entry in catalog:
        if entry.type == "CATEGORY":
            # Keep the Square category ID so the sync can match it later.
            categories.append({"id": entry.id, "name": entry.category_data.name})
        elif entry.type == "IMAGE":
            # Remember the image's web address so its item can use it below.
            image_urls[entry.id] = entry.image_data.url
        else:
            item = entry.item_data
            # Use the first variation's price and convert cents to dollars.
            variation = (item.variations or [None])[0]
            price = variation.item_variation_data.price_money if variation else None
            # Stop the sync if we cannot read a price for this item.
            if price is None or price.amount is None:
                raise ValueError(f"Missing Square price for {item.name}")

            # Prefer the first category in the list and fall back to the older field.
            category_id = item.categories[0].id if item.categories else item.category_id
            items.append({
                "id": entry.id,
                "name": item.name,
                "category_id": category_id,
                "price": price.amount / 100,
                "image_ids": item.image_ids or [],
            })

    # Give each item the web address of its first Square image, or None if it has no image.
    for item in items:
        item["image_url"] = None
        if item["image_ids"]:
            item["image_url"] = image_urls.get(item["image_ids"][0])

    # Return both lists for the sync route to use.
    return categories, items


# Charge a customer's card through Square Sandbox.
# Return the Square payment ID if successful, or None if payment fails.
def charge_card(source_id, amount, order_id, square_order_id=None):
    if not source_id or amount <= 0:
        return None

    try:
        client = get_square_client()

        # Square requires the payment amount in cents.
        amount_cents = int(round(amount * 100))

        # Send the card token and payment details to Square.
        result = client.payments.create(
            source_id=source_id,
            idempotency_key=str(uuid4()),
            amount_money={
                "amount": amount_cents,
                "currency": "USD"
            },
            location_id=current_app.config['SQUARE_LOCATION_ID'],
            reference_id=str(order_id),
            order_id=square_order_id,
            autocomplete=True
        )

        # Only accept a payment that Square confirms is completed.
        if result.payment and result.payment.status == 'COMPLETED':
            return result.payment.id

    except ApiError as error:
        current_app.logger.warning('Square payment rejected: %s', error)

    except Exception:
        current_app.logger.exception('Square payment request failed')

    return None

# Create a Square order using the local order and its saved items.
# Return the Square order ID if the order and total are valid.
def create_square_order(order, order_items):
    try:
        client = get_square_client()
        line_items = []

        # Convert each local order item into a Square line item.
        for order_item in order_items:
            modifiers = OrderItemModifier.query.filter_by(
                order_item_id=order_item.order_item_id
            ).all()

            line_item = {
                "name": order_item.item_name,
                "quantity": str(order_item.quantity),
                "base_price_money": {
                    "amount": int(round(order_item.unit_price * 100)),
                    "currency": "USD"
                }
            }

            # Include the selected sizes and add-ons with their prices.
            if modifiers:
                line_item["modifiers"] = [
                    {
                        "name": modifier.modifier_name,
                        "base_price_money": {
                            "amount": int(round(modifier.price_adjustment * 100)),
                            "currency": "USD"
                        }
                    }
                    for modifier in modifiers
                ]

            # Include any special instructions from the customer.
            if order_item.notes:
                line_item["note"] = order_item.notes

            line_items.append(line_item)

        # Send the order and its 6% sales tax to Square Sandbox.
        result = client.orders.create(
            idempotency_key=f"order-{order.tracking_token}",
            order={
                "location_id": current_app.config['SQUARE_LOCATION_ID'],
                "reference_id": str(order.order_id),
                "line_items": line_items,
                "taxes": [
                    {
                        "name": "Sales Tax",
                        "percentage": "6",
                        "scope": "ORDER"
                    }
                ]
            }
        )

        # Verify Square created the order and calculated the correct total.
        if result.order and result.order.total_money:
            expected_total = int(round(order.total * 100))

            if result.order.total_money.amount == expected_total:
                return result.order.id

            current_app.logger.warning(
                'Square order total mismatch: Square=%s cents, Local=%s cents',
                result.order.total_money.amount,
                expected_total
            )

    except ApiError as error:
        current_app.logger.warning('Square order rejected: %s', error)

    except Exception:
        current_app.logger.exception('Square order creation failed')

    return None