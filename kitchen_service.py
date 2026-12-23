"""Build the simple dictionaries used by the kitchen queue and ticket pages."""
from eastern_time import eastern_now
from models import Customer, MenuItem, OrderItem, OrderItemModifier, Payment

# Each active kitchen status moves to the status shown on its main action button.
NEXT_STATUS = {'Received': 'In Prep', 'In Prep': 'Ready', 'Ready': 'Completed'}
# Each status staff can undo moves back one step with the Move back button.
PREVIOUS_STATUS = {'In Prep': 'Received', 'Ready': 'In Prep'}


def kitchen_orders(records):
    """Convert Order records into dictionaries that the kitchen templates display."""
    # An empty database result gives the template an empty list to loop over.
    if not records:
        return []

    result = []
    now = eastern_now()

    # Build one display dictionary for each Order record supplied by the route.
    for order in records:
        # Look up the customer name, or show Guest when the order has no customer.
        customer_name = 'Guest'
        if order.customer_id is not None:
            customer = Customer.query.filter_by(customer_id=order.customer_id).first()
            if customer is not None and customer.cName:
                customer_name = customer.cName

        # Read every saved drink line for this order in the order it was created.
        order_items = (OrderItem.query.filter_by(order_id=order.order_id)
                       .order_by(OrderItem.order_item_id).all())
        item_list = []
        for order_item in order_items:
            # Prefer the name copied at checkout; use the menu name only as a fallback.
            item_name = order_item.item_name
            if not item_name and order_item.menu_item_id is not None:
                menu_item = MenuItem.query.filter_by(menu_item_id=order_item.menu_item_id).first()
                if menu_item is not None:
                    item_name = menu_item.name
            if not item_name:
                item_name = 'Item'

            # Read the milk, size, and other options saved for this drink line.
            modifier_rows = (OrderItemModifier.query.filter_by(order_item_id=order_item.order_item_id)
                             .order_by(OrderItemModifier.modifier_id).all())
            modifier_names = []
            for modifier in modifier_rows:
                modifier_names.append(modifier.modifier_name)

            # Store the fields used by the item loops on both kitchen pages.
            item_list.append({
                'name': f'{order_item.quantity}× {item_name}',
                'modifiers': modifier_names,
                'notes': order_item.notes,
            })

        # Use the most recent payment row, or display a clear fallback message.
        payment = (Payment.query.filter_by(order_id=order.order_id)
                   .order_by(Payment.payment_id.desc()).first())
        payment_status = 'No payment recorded'
        if payment is not None:
            payment_status = payment.status

        # Format the placed and estimated pickup times for the printed ticket.
        placed = 'Not placed'
        pickup = 'Not available'
        if order.placed_at is not None:
            placed = order.placed_at.strftime('%I:%M %p').lstrip('0')
        if order.estimated_ready_at is not None:
            pickup = order.estimated_ready_at.strftime('%I:%M %p').lstrip('0')

        # Calculate the queue badge text and its color category.
        time_text = 'Time unavailable'
        time_class = 'ok'
        if order.status == 'Ready':
            time_text = 'Ready'
            time_class = 'ready'
        elif order.placed_at is not None:
            elapsed_seconds = (now - order.placed_at).total_seconds()
            minutes = max(0, int(elapsed_seconds // 60))
            time_text = 'Just in' if minutes == 0 else f'{minutes} min'
            if minutes >= 9:
                time_class = 'late'
            elif minutes >= 5:
                time_class = 'waiting'

        # The template accesses these keys as order.id, order.items, and similar names.
        result.append({
            'id': order.order_id,
            'status': order.status,
            'customer': customer_name,
            'items': item_list,
            'time': time_text,
            'time_class': time_class,
            'action': NEXT_STATUS.get(order.status),
            'back_action': PREVIOUS_STATUS.get(order.status),
            'placed': placed,
            'pickup': pickup,
            'payment': payment_status,
        })

    # Return all prepared dictionaries to the queue or ticket route.
    return result
